/*
 * SPDX-FileCopyrightText: 2010-2022 Espressif Systems (Shanghai) CO LTD
 *
 * SPDX-License-Identifier: CC0-1.0
 */

#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>

#include "esp_err.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"

#include "activity_summary.h"
#include "ai_trigger.h"
#include "edge_ai_task.h"
#include "model_store.h"
#include "espnow_link.h"
#include "fall_detector.h"
#include "mpu6050.h"
#include "power_button.h"
#include "sos.h"
#include "checkin.h"
#include "buzzer.h"
#include "status_led.h"
#include "telemetry.h"
#include "window_capture.h"

#define SAMPLE_PERIOD_MS 10       /* ~100Hz, matches CONFIG_FREERTOS_HZ=100 */
#define TELEMETRY_DECIMATION 10   /* print/emit "sample" telemetry at ~10Hz */

/* The sampling loop must win over the edge-AI task (edge_ai_task.c), which
 * runs at idle+1 and takes tens of ms per window. */
#define MAIN_LOOP_PRIORITY (tskIDLE_PRIORITY + 3)

/* Second-trigger window that started (window_capture_trigger_started) and still needs the edge AI:
 * retried every loop while it is the last window (the edge AI task may be busy with another one). */
static bool s_trigger_ai_pending;
static uint32_t s_trigger_ai_ts;

/*
 * Single source of truth for the wear/pause toggle: the physical button and
 * a remote GL_CMD_SET_ACTIVE (see espnow_link.h) both just call this rather
 * than duplicating the wake/sleep + baseline-reset + LED + status-broadcast
 * sequence.
 */
static void set_active(bool new_active)
{
    if (new_active) {
        mpu6050_wake();
        fall_detector_init(NULL); /* fresh warmup: new wearing position/orientation */
        edge_ai_task_cancel();    /* a result for a pre-pause impact no longer applies */
        window_capture_init(espnow_link_send_window_frag); /* the ring held pre-sleep samples */
        ai_trigger_reset();       /* same fresh start for the second trigger */
        s_trigger_ai_pending = false;
        status_led_set_mode(STATUS_LED_MODE_AWAKE);
    } else {
        mpu6050_sleep();
        status_led_set_mode(STATUS_LED_MODE_STANDBY);
    }
    telemetry_send_status(new_active);
    espnow_link_send_status(new_active);
}

/*
 * Per-minute activity summary (activity_summary.h): closes minutes from the loop (also while paused:
 * those minutes go out with coverage 0), prints each one on the cable and sends them 15 at a time.
 */
static gl_activity_t s_activity;
static uint16_t s_activity_seq;

static void activity_service(uint32_t now_ms)
{
    as_minute_t m;
    while (activity_summary_tick(now_ms, &m)) {
        uint32_t end_s = now_ms / 1000u;
        telemetry_send_activity_minute(&m, end_s);
        gl_activity_min_t *dst = &s_activity.min[s_activity.count++];
        dst->activity_mg = m.activity_mg;
        dst->steps = m.steps;
        dst->still_s = m.still_s;
        dst->posture = m.posture;
        dst->lying_s = m.lying_s;
        dst->std_min_mg = m.std_min_mg;
        dst->coverage_s = m.coverage_s;
        if (s_activity.count == GL_ACTIVITY_MAX_MIN) {
            s_activity.seq = s_activity_seq++;
            s_activity.end_uptime_s = end_s;
            s_activity.flags = activity_summary_up_learned() ? GL_ACTIVITY_FLAG_UP_LEARNED : 0u;
            espnow_link_send_activity(&s_activity);
            s_activity.count = 0;
        }
    }
}

/* SOS events go out on both channels, like fall-detector events. */
static void send_sos_event(const fall_event_t *event)
{
    telemetry_send_event(event);
    espnow_link_send_event(event);
}

/*
 * On-pendant AI (edge_ai.c): the state machine rejected this impact, but the
 * model trained with MindSpore says it was a fall. The pendant raises the
 * alarm by itself, no Internet needed: it latches FALL_CONFIRMED (LED + reset
 * flow unchanged) and sends an ai_fall event with the rejected impact's data.
 */
static void raise_ai_fall(const fall_event_t *rejected)
{
    checkin_cancel(); /* an alert is latched now: no question pending */
    if (fall_detector_get_state() == FALL_STATE_FALL_CONFIRMED) {
        return; /* an alert is already latched */
    }
    fall_detector_latch_confirmed();
    /* If the state machine was confirming an impact, that impact will never be resolved now: forget it,
     * or the second trigger would stay blocked behind it (audit A2, finding 1). */
    window_capture_abort_pending();
    fall_event_t ev = *rejected;
    ev.type = FALL_EVENT_AI_FALL;
    ev.state_after = FALL_STATE_FALL_CONFIRMED;
    telemetry_send_event(&ev);
    espnow_link_send_event(&ev);
}

/*
 * Doubtful AI falls (EDGE_AI_THRESHOLD <= p < CHECKIN_URGENT_PROBABILITY) ask
 * the wearer first when a buzzer is fitted (checkin.h): it beeps and a short
 * press means "I'm OK". Without a buzzer, or p >= urgent, the alert is raised
 * at once, as before.
 */
static fall_event_t s_checkin_impact; /* the rejected impact the wearer is being asked about */


static void handle_edge_ai(const edge_ai_task_result_t *ai, const fall_event_t *rejected, uint32_t now_ms)
{
    telemetry_send_edge_ai(ai->result.probability, ai->result.fall, ai->impact_ts_ms, ai->elapsed_us);
    if (fall_detector_get_state() == FALL_STATE_FALL_CONFIRMED) {
        return; /* an alert is already latched */
    }
    if (ai->source == EDGE_AI_SRC_TRIGGER) {
        /* Second-trigger window: alert only with p >= AI_TRIGGER_PROB_THRESHOLD, never ask first. */
        if (ai->result.probability >= AI_TRIGGER_PROB_THRESHOLD) {
            printf("second trigger: AI fall (p=%.2f)\n", (double)ai->result.probability);
            fall_event_t impact = { .type = FALL_EVENT_FALSE_ALARM_NOT_STILL,
                                    .state_after = fall_detector_get_state(), .ts_ms = ai->impact_ts_ms };
            raise_ai_fall(&impact);
        }
        return;
    }
    switch (checkin_on_ai(ai->result.fall, ai->result.probability, now_ms)) {
    case CHECKIN_IGNORE:
        break;
    case CHECKIN_ALERT_NOW:
        raise_ai_fall(rejected);
        break;
    case CHECKIN_ASK:
        s_checkin_impact = *rejected;
        printf("doubtful fall (p=%.2f): asking the wearer for %d s\n", (double)ai->result.probability,
               CONFIG_NICECATCH_CHECKIN_S);
        break;
    }
}

static void send_checkin_ok(void)
{
    fall_event_t ev = s_checkin_impact;
    ev.type = FALL_EVENT_CHECKIN_OK;
    ev.state_after = fall_detector_get_state();
    telemetry_send_event(&ev);
    espnow_link_send_event(&ev);
}

void app_main(void)
{
    vTaskPrioritySet(NULL, MAIN_LOOP_PRIORITY);
    ESP_ERROR_CHECK(status_led_init());
    ESP_ERROR_CHECK(power_button_init());
    ESP_ERROR_CHECK(buzzer_init());
    checkin_init(buzzer_present() ? (uint32_t)CONFIG_NICECATCH_CHECKIN_S * 1000u : 0u);

    /*
     * Keep retrying instead of ESP_ERROR_CHECK-aborting: an abort here
     * reboots straight back into the same not-yet-ready/disconnected
     * sensor and loops forever. Blink "recovering" while we wait so it's
     * visible on the device instead of just in the serial log.
     */
    esp_err_t init_err;
    while ((init_err = mpu6050_init()) != ESP_OK) {
        printf("MPU-6050 init failed: %s, retrying...\n", esp_err_to_name(init_err));
        status_led_set_mode(STATUS_LED_MODE_RECOVERING);
        vTaskDelay(pdMS_TO_TICKS(500));
    }

    ESP_ERROR_CHECK(fall_detector_init(NULL));
    activity_summary_init(NULL); /* +X up (current mount); re-learned on the first walk */
    ESP_ERROR_CHECK(telemetry_init());
    ESP_ERROR_CHECK(espnow_link_init());
    window_capture_init(espnow_link_send_window_frag);
    sos_init(send_sos_event);
    model_store_load(); /* signed newer model in flash, if any; otherwise the built-in v1 */
    if (edge_ai_task_init() != ESP_OK) {
        printf("edge AI task could not start: falls are decided by the state machine only\n");
    }

    /*
     * Start paused ("not worn yet") -- the wearer (or the master, remotely)
     * arms detection with a press/command once the pendant is actually on.
     */
    bool active = false;
    bool debug_mode = false; /* GL_CMD_SET_DEBUG_MODE: stream every sample over ESP-NOW */
    set_active(false);

    uint32_t seq = 0;
    uint32_t espnow_seq = 0;
    uint32_t loop_count = 0;
    mpu6050_data_t data;
    fall_event_t last_rejected = { 0 }; /* impact handed to the edge AI */
    TickType_t last_wake = xTaskGetTickCount();

    while (1) {
        uint32_t now_ms = (uint32_t)(esp_timer_get_time() / 1000);
        button_event_t button = power_button_poll(now_ms);
        bool asking = checkin_active(); /* while asking, a short press means "I'm OK", not "pause" */
        /* ...and for 60 s after: a late "I'm OK" must not pause fall detection */
        /* ...and never while an alert or an SOS is latched: pausing would leave the wearer unprotected */
        bool latched = fall_detector_get_state() == FALL_STATE_FALL_CONFIRMED || sos_active();
        if (button == BUTTON_EVENT_SHORT && !checkin_owns_button(now_ms) && !latched) {
            active = !active;
            set_active(active);
        } else if (button == BUTTON_EVENT_LONG) {
            sos_trigger(now_ms, fall_detector_get_state()); /* works even while paused */
        }
        sos_service(now_ms); /* repeats of an active SOS */
        switch (checkin_service(now_ms, asking && button == BUTTON_EVENT_SHORT)) {
        case CHECKIN_WEARER_OK:
            send_checkin_ok();
            break;
        case CHECKIN_NO_ANSWER:
            raise_ai_fall(&s_checkin_impact);
            break;
        case CHECKIN_PENDING:
            break;
        }
        buzzer_set(checkin_buzzer_on(now_ms));

        gl_espnow_packet_t cmd;
        if (espnow_link_poll_command(&cmd)) {
            switch ((gl_cmd_type_t)cmd.body.cmd.cmd) {
            case GL_CMD_SET_ACTIVE:
                active = (cmd.body.cmd.bool_arg != 0);
                set_active(active);
                break;
            case GL_CMD_SET_DEBUG_MODE:
                debug_mode = (cmd.body.cmd.bool_arg != 0);
                break;
            case GL_CMD_RESET_ALERT:
                fall_detector_reset();
                window_capture_abort_pending(); /* an impact being confirmed won't be resolved now */
                sos_clear();
                break;
            }
        }

        if (!active) {
            activity_service(now_ms); /* minutes keep closing, with coverage 0 */
            /* Paused, but an SOS still shows on the LED until it's reset. */
            status_led_set_mode(sos_active() ? STATUS_LED_MODE_FALL_ALERT : STATUS_LED_MODE_STANDBY);
            vTaskDelayUntil(&last_wake, pdMS_TO_TICKS(SAMPLE_PERIOD_MS));
            continue;
        }

        esp_err_t err = mpu6050_read(&data);

        if (err == ESP_OK) {
            uint32_t ts_ms = (uint32_t)(esp_timer_get_time() / 1000);
            /* Before fall_detector_update(): the impact sample must already be
             * in the ring when IMPACT_DETECTED fires (see window_capture.h). */
            window_capture_push(&data);
            activity_summary_push(data.accel_x_g, data.accel_y_g, data.accel_z_g, ts_ms);
            uint32_t trig_impact;
            float svm = sqrtf(data.accel_x_g * data.accel_x_g + data.accel_y_g * data.accel_y_g +
                              data.accel_z_g * data.accel_z_g);
            float gyr = sqrtf(data.gyro_x_dps * data.gyro_x_dps + data.gyro_y_dps * data.gyro_y_dps +
                              data.gyro_z_dps * data.gyro_z_dps);
            bool trig = ai_trigger_push(svm, gyr, &trig_impact);
            fall_event_t event;
            if (fall_detector_update(&data, ts_ms, &event)) {
                if (event.type == FALL_EVENT_IMPACT_DETECTED) {
                    ai_trigger_on_base_impact(ai_trigger_count() - 1u);
                }
                telemetry_send_event(&event);
                espnow_link_send_event(&event);
                window_capture_on_event(&event); /* on resolution, starts sending the window */
                if (event.type == FALL_EVENT_FALSE_ALARM_NOT_STILL) {
                    last_rejected = event;
                    if (!edge_ai_task_request(EDGE_AI_SRC_MACHINE)) {
                        printf("edge AI busy or window lost: impact %" PRIu32 " left to the cloud\n", event.ts_ms);
                    }
                }
            }
            if (trig) {
                /* Second trigger: a window for the AI only (the state machine saw no impact there). */
                uint32_t ago = ai_trigger_count() - 1u - trig_impact;
                uint32_t its = ts_ms - ago * SAMPLE_PERIOD_MS;
                /* Starts now, or waits until the state machine's window is out (window_capture.h). */
                if (!window_capture_on_ai_trigger(ago, its)) {
                    printf("second trigger: window at %" PRIu32 " dropped (%" PRIu32 " so far)\n", its,
                           window_capture_trigger_dropped());
                }
            }

            loop_count++;
            bool telemetry_tick = (loop_count % TELEMETRY_DECIMATION == 0);
            if (telemetry_tick) {
                telemetry_send_sample(seq++, &data, fall_detector_get_state());
            }
            /* debug_mode streams every sample over ESP-NOW regardless of the
             * UART decimation above; espnow_seq is its own counter since it
             * advances at a different (possibly 100Hz) rate. */
            if (telemetry_tick || debug_mode) {
                espnow_link_send_sample(espnow_seq++, &data, fall_detector_get_state());
            }
        } else if (err == ESP_ERR_INVALID_STATE) {
            /* Sensor was asleep/reset; mpu6050_read() already re-woke it. */
            printf("MPU-6050 was asleep, re-woken. Retrying...\n");
        } else {
            printf("MPU-6050 read failed: %s\n", esp_err_to_name(err));
        }

        edge_ai_task_result_t ai;
        if (edge_ai_task_poll(&ai)) {
            handle_edge_ai(&ai, &last_rejected, (uint32_t)(esp_timer_get_time() / 1000));
        }

        activity_service((uint32_t)(esp_timer_get_time() / 1000));

        /* At most one window fragment per 10 ms loop: ~220 ms per window,
         * never blocking the sampling. */
        window_capture_service();

        /* A second-trigger window just started (now or after waiting for the radio): hand it to the edge
         * AI. If the task is busy, retry next loop while it is still the last window. */
        uint32_t started_ts;
        if (window_capture_trigger_started(&started_ts)) {
            s_trigger_ai_pending = true;
            s_trigger_ai_ts = started_ts;
        }
        if (s_trigger_ai_pending) {
            if (!window_capture_last_is_trigger(s_trigger_ai_ts)) {
                s_trigger_ai_pending = false; /* replaced by a newer window: left to the cloud */
                printf("second trigger: window at %" PRIu32 " left to the cloud\n", s_trigger_ai_ts);
            } else if (edge_ai_task_request(EDGE_AI_SRC_TRIGGER)) {
                s_trigger_ai_pending = false;
            }
        }

        /*
         * A confirmed fall stays visually latched regardless of this cycle's
         * I2C outcome -- a transient hiccup right after a fall shouldn't
         * visually downgrade the alert back to "recovering".
         */
        if (fall_detector_get_state() == FALL_STATE_FALL_CONFIRMED || sos_active()) {
            status_led_set_mode(STATUS_LED_MODE_FALL_ALERT);
        } else if (err == ESP_OK) {
            status_led_set_mode(STATUS_LED_MODE_AWAKE);
        } else {
            status_led_set_mode(STATUS_LED_MODE_RECOVERING);
        }

        vTaskDelayUntil(&last_wake, pdMS_TO_TICKS(SAMPLE_PERIOD_MS));
    }
}

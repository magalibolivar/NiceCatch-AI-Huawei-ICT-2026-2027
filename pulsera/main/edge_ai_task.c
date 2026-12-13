/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See edge_ai_task.h.
 */
#include "edge_ai_task.h"

#include <string.h>

#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "espnow_protocol.h"
#include "window_capture.h"

/* Below the main loop (see hello_world_main.c), above idle. */
#define EDGE_AI_TASK_PRIORITY (tskIDLE_PRIORITY + 1)
#define EDGE_AI_TASK_STACK 4096

static TaskHandle_t s_task;
static int16_t s_window[GL_WINDOW_TOTAL_SAMPLES][6];
static uint16_t s_n, s_pre;
static uint32_t s_impact_ts;
static edge_ai_source_t s_source;

/* Hand-off flags between the main loop and the task (single-core ESP32-C3;
 * each flag has exactly one writer). */
static volatile bool s_busy;        /* set by request, cleared by the task */
static volatile bool s_done;        /* set by the task, cleared by poll */
static volatile uint32_t s_generation; /* bumped by cancel: stale results are dropped */
static uint32_t s_job_generation;
static edge_ai_task_result_t s_result; /* only touched inside s_lock */
/* Publishing a result (task) and cancelling (main loop) must not interleave: checking the generation and
 * setting s_done happen inside the same critical section as the bump in edge_ai_task_cancel(). */
static portMUX_TYPE s_lock = portMUX_INITIALIZER_UNLOCKED;

static void edge_ai_task(void *arg)
{
    (void)arg;
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        uint32_t generation = s_job_generation;
        int64_t t0 = esp_timer_get_time();
        edge_ai_result_t r;
        bool ok = edge_ai_classify((const int16_t(*)[6])s_window, s_n, s_pre,
                                   (float)WINDOW_CAPTURE_ACCEL_LSB_PER_G,
                                   (float)WINDOW_CAPTURE_GYRO_LSB_PER_DPS_X10 / 10.0f, &r);
        uint32_t elapsed = (uint32_t)(esp_timer_get_time() - t0);
        taskENTER_CRITICAL(&s_lock);
        if (ok && generation == s_generation) {
            s_result.result = r;
            s_result.impact_ts_ms = s_impact_ts;
            s_result.elapsed_us = elapsed;
            s_result.source = s_source;
            s_done = true;
        }
        s_busy = false;
        taskEXIT_CRITICAL(&s_lock);
    }
}

esp_err_t edge_ai_task_init(void)
{
    if (s_task != NULL) {
        return ESP_OK;
    }
    BaseType_t ok = xTaskCreate(edge_ai_task, "edge_ai", EDGE_AI_TASK_STACK, NULL, EDGE_AI_TASK_PRIORITY, &s_task);
    return ok == pdPASS ? ESP_OK : ESP_ERR_NO_MEM;
}

bool edge_ai_task_request(edge_ai_source_t source)
{
    if (s_task == NULL || s_busy) {
        return false;
    }
    if (!window_capture_copy_last(s_window, &s_n, &s_pre, &s_impact_ts)) {
        return false;
    }
    s_source = source;
    s_job_generation = s_generation;
    s_busy = true;
    xTaskNotifyGive(s_task);
    return true;
}

bool edge_ai_task_poll(edge_ai_task_result_t *out)
{
    taskENTER_CRITICAL(&s_lock);
    bool done = s_done;
    if (done && out) {
        out->result = s_result.result;
        out->impact_ts_ms = s_result.impact_ts_ms;
        out->elapsed_us = s_result.elapsed_us;
        out->source = s_result.source;
    }
    s_done = false;
    taskEXIT_CRITICAL(&s_lock);
    return done;
}

void edge_ai_task_cancel(void)
{
    taskENTER_CRITICAL(&s_lock);
    s_generation++;
    s_done = false;
    taskEXIT_CRITICAL(&s_lock);
}

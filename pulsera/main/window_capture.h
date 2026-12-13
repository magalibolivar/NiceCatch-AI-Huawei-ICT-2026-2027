/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Signal window capture for NiceCatch (ESP-NOW protocol v2).
 *
 * Keeps the last few seconds of samples in a ring buffer. When the fall
 * detector resolves an impact (confirmed or rejected), it sends the window
 * around that impact -- GL_WINDOW_PRE_SAMPLES before, the rest after -- to
 * the master as GL_MSG_WINDOW_FRAG packets, so the cloud model can decide on
 * every impact instead of only on the ones the state machine confirms.
 *
 * Sending is paced: at most one fragment per call to window_capture_service(),
 * which the 100 Hz main loop calls once per iteration. A full window (22
 * fragments) goes out in ~220 ms without ever blocking the sampling loop.
 *
 * Hardware-free on purpose (no ESP-IDF includes beyond the protocol header):
 * the sender is injected, so this file also builds and is unit-tested on a
 * PC (see test/test_window_capture.c).
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "espnow_protocol.h"
#include "fall_detector.h"
#include "mpu6050.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Must cover the whole window plus the samples that arrive while it's being
 * sent (~22 at one fragment per 10 ms loop), and leave room for a second-trigger
 * window to wait until a state-machine window is resolved and sent (up to ~3 s).
 * 1024 x 12 bytes = 12 KB. */
#define WINDOW_CAPTURE_RING_SAMPLES 1024u

/* Second-trigger windows that can wait for the radio at the same time. */
#define WINDOW_CAPTURE_TRIGGER_QUEUE 4u

/* Raw-count scale of the MPU-6050 configuration in mpu6050.c (+/-8 g, +/-500 dps). */
#define WINDOW_CAPTURE_ACCEL_LSB_PER_G      4096u
#define WINDOW_CAPTURE_GYRO_LSB_PER_DPS_X10 655u

/* Queues one fragment for the master. Returns false if it can't right now
 * (no master known yet, queue full): the same fragment is retried later. */
typedef bool (*window_capture_send_fn)(const gl_window_frag_t *frag);

/** @brief Forget everything (call on startup and whenever detection is re-armed). */
void window_capture_init(window_capture_send_fn send);

/** @brief Store one sample. Call for every successful sensor read, BEFORE fall_detector_update(). */
void window_capture_push(const mpu6050_data_t *sample);

/** @brief Feed every fall_detector event (marks impacts, starts sending on resolution). */
void window_capture_on_event(const fall_event_t *event);

/**
 * @brief Second trigger (ai_trigger.h): send the window around a sample the state machine did not treat
 *        as an impact, marked GL_WINDOW_OUTCOME_AI_TRIGGER (only for the AI).
 *
 * State-machine windows go first: if one is pending or being sent, the trigger window waits in a queue
 * (WINDOW_CAPTURE_TRIGGER_QUEUE) and starts from window_capture_service() once the radio is free, if its
 * samples are still in the ring. window_capture_trigger_started() tells when it actually started, so the
 * on-pendant AI can copy it.
 *
 * @param samples_ago  how many samples before the last pushed one the impact was (>= 249: its 2.5 s after are in).
 * @return true if the window started or is waiting; false if it was dropped (samples gone or queue full),
 *         counted in window_capture_trigger_dropped().
 */
bool window_capture_on_ai_trigger(uint32_t samples_ago, uint32_t impact_ts_ms);

/** @brief True once each time a second-trigger window starts; gives its impact timestamp. */
bool window_capture_trigger_started(uint32_t *impact_ts_ms);

/** @brief True if the last window (the one window_capture_copy_last() would copy) is this trigger window. */
bool window_capture_last_is_trigger(uint32_t impact_ts_ms);

/** @brief Second-trigger windows dropped since init (samples gone or queue full). */
uint32_t window_capture_trigger_dropped(void);

/**
 * @brief Forget the state-machine impact waiting for its resolution. Call when the fall detector is latched
 *        or reset from outside (raise_ai_fall, GL_CMD_RESET_ALERT): that impact will never be resolved, and
 *        while it looks pending no second-trigger window could start.
 */
void window_capture_abort_pending(void);

/** @brief Send at most one pending fragment. Call once per main-loop iteration. */
void window_capture_service(void);

/** @brief True while a window is waiting to be sent or being sent. */
bool window_capture_busy(void);

/**
 * @brief Copy the last resolved window (the one window_capture_on_event() just
 *        queued for sending) so the on-pendant model can classify it.
 *
 * Call it right after window_capture_on_event() reports a resolution: the
 * samples are still in the ring. Returns false if there is no window or its
 * samples were already overwritten.
 *
 * @param dst      at least GL_WINDOW_TOTAL_SAMPLES rows.
 * @param n_out    samples copied.
 * @param pre_out  impact position inside the copy.
 * @param impact_ts_ms_out  pendant uptime at the impact sample.
 */
bool window_capture_copy_last(int16_t (*dst)[6], uint16_t *n_out, uint16_t *pre_out, uint32_t *impact_ts_ms_out);

#ifdef __cplusplus
}
#endif

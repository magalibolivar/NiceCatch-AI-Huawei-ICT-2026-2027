/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * ESP-NOW slave transport: searches the master across WiFi channels (v3:
 * ANNOUNCE on each channel until a verified GL_MSG_ACK, then stays while
 * the master's heartbeat keeps coming -- see ESPNOW_PROTOCOL.md section 3),
 * sends telemetry to it and hands back the commands it sends. With
 * PMK/LMK provisioned (Kconfig or NVS) unicast traffic is encrypted.
 * Mirrors telemetry.c's queue+task decoupling so radio I/O never stalls
 * the 100Hz sensor loop. Pin-free -- WiFi/ESP-NOW use no GPIOs, so this
 * isn't in PINOUT.md.
 */
#pragma once

#include <stdbool.h>

#include "esp_err.h"

#include "espnow_protocol.h"
#include "fall_detector.h"
#include "mpu6050.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Bring up WiFi (station mode, not associated to any AP) + ESP-NOW,
 *        and start the background send/search task. Safe to call once,
 *        at startup, alongside the other *_init() calls.
 */
esp_err_t espnow_link_init(void);

/**
 * @brief true while a master is known (verified ACK, heartbeat not timed out).
 */
bool espnow_link_is_paired(void);

/**
 * @brief Queue a sample for the currently-known master (silently dropped
 *        if no master has been discovered yet -- same lossy-telemetry
 *        philosophy as telemetry_send_sample()).
 */
void espnow_link_send_sample(uint32_t seq, const mpu6050_data_t *data, fall_state_t fall_state);

/**
 * @brief Queue a fall_detector event for the currently-known master.
 *        Critical events (fall_confirmed, sos, ai_fall) are not dropped
 *        when there's no master or it doesn't ack them: up to 4 wait and go
 *        out as soon as the pendant pairs again.
 */
void espnow_link_send_event(const fall_event_t *event);

/**
 * @brief Queue an active/inactive status change for the currently-known
 *        master.
 */
void espnow_link_send_status(bool active);

/**
 * @brief Queue a batch of per-minute activity summaries (GL_MSG_ACTIVITY, activity_summary.h).
 *        Not critical: dropped if there's no master yet, like samples.
 */
void espnow_link_send_activity(const gl_activity_t *batch);

/**
 * @brief Queue one fragment of a signal window (protocol v2, see
 *        window_capture.h). Non-blocking.
 * @return false if there's no master yet or the queue is full -- the caller
 *         keeps the fragment and retries on its next loop iteration.
 */
bool espnow_link_send_window_frag(const gl_window_frag_t *frag);

/**
 * @brief Poll for a command received from the master. Non-blocking, same
 *        polling style as power_button_poll() -- call once per
 *        main-loop iteration.
 *
 * @param cmd_out Filled in iff this call returns true. Only the header
 *                (type == GL_MSG_CMD) and body.cmd fields are meaningful.
 * @return true iff a command was waiting.
 */
bool espnow_link_poll_command(gl_espnow_packet_t *cmd_out);

#ifdef __cplusplus
}
#endif

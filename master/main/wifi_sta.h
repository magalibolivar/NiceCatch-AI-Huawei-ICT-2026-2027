/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * WiFi station for the MQTT uplink: joins the home router, reconnects with
 * backoff, starts SNTP once there's an IP. Power save is turned off: with
 * modem sleep the radio would miss the pendant's ESP-NOW packets. The
 * router decides the channel, so ESP-NOW follows it (the pendant searches
 * it, ESPNOW_PROTOCOL.md section 3).
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"
#include "master_config.h"

#ifdef __cplusplus
extern "C" {
#endif

/* esp_wifi_init() + esp_wifi_set_mode(STA) + default STA netif must exist;
 * call before esp_wifi_start(). */
esp_err_t wifi_sta_setup(const master_config_t *cfg);

/* After esp_wifi_start(). */
esp_err_t wifi_sta_connect(void);

bool wifi_sta_is_connected(void);

/* Waits up to timeout_ms for SNTP; true if the clock is set. */
bool wifi_sta_wait_time(uint32_t timeout_ms);

#ifdef __cplusplus
}
#endif

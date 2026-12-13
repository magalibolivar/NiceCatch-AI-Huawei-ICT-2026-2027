/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Master settings: Kconfig defaults (idf.py menuconfig, kept in sdkconfig,
 * which is not committed) overridden by NVS (namespace "nicecatch"), which
 * can be written over USB without rebuilding:
 *   {"cmd":"set_config","key":"wifi_ssid","value":"MiCasa"}  then  {"cmd":"reboot"}
 * Keys: see gl_config_key_valid() in uplink_msg.c and master/README.md.
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"
#include "iotda_proto.h"
#include "uplink_msg.h"

#ifdef __cplusplus
extern "C" {
#endif

#define MASTER_KEY_LEN 16 /* ESP_NOW_KEY_LEN */

typedef struct {
    char wifi_ssid[33];
    char wifi_pass[65];
    char iotda_host[128];
    uint16_t iotda_port;
    char device_id[IOTDA_DEVICE_ID_MAX + 1];
    char device_secret[129];
    gl_uplink_mode_t uplink;  /* effective mode (falls back to USB if MQTT isn't configured) */
    uint8_t espnow_channel;   /* used only in USB mode (no router to follow) */
    bool espnow_encrypt;      /* PMK and LMK both provisioned */
    uint8_t pmk[MASTER_KEY_LEN];
    uint8_t lmk[MASTER_KEY_LEN];
} master_config_t;

/* nvs_flash_init() must have run. Never logs secrets. */
void master_config_load(master_config_t *cfg);

/* Validates and stores one key in NVS ("" erases it: back to Kconfig). */
esp_err_t master_config_set(const char *key, const char *value);

static inline bool master_config_uses_mqtt(const master_config_t *cfg)
{
    return cfg->uplink == GL_UPLINK_MODE_MQTT || cfg->uplink == GL_UPLINK_MODE_BOTH;
}

static inline bool master_config_uses_usb(const master_config_t *cfg)
{
    return cfg->uplink == GL_UPLINK_MODE_USB || cfg->uplink == GL_UPLINK_MODE_BOTH;
}

#ifdef __cplusplus
}
#endif

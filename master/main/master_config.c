/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See master_config.h.
 */
#include "master_config.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "esp_log.h"
#include "nvs.h"
#include "sdkconfig.h"

#include "gl_hmac_sha256.h"

#define NVS_NAMESPACE "nicecatch"

#if defined(CONFIG_NICECATCH_UPLINK_MQTT)
#define KCONFIG_UPLINK GL_UPLINK_MODE_MQTT
#elif defined(CONFIG_NICECATCH_UPLINK_BOTH)
#define KCONFIG_UPLINK GL_UPLINK_MODE_BOTH
#else
#define KCONFIG_UPLINK GL_UPLINK_MODE_USB
#endif

static const char *TAG = "master_config";

static void get_str(nvs_handle_t h, bool have_nvs, const char *key, const char *def, char *out, size_t cap)
{
    size_t len = cap;
    if (have_nvs && nvs_get_str(h, key, out, &len) == ESP_OK && out[0] != '\0') {
        return;
    }
    snprintf(out, cap, "%s", def);
}

static bool get_key(nvs_handle_t h, bool have_nvs, const char *key, const char *def, uint8_t out[MASTER_KEY_LEN])
{
    char hex[2 * MASTER_KEY_LEN + 1];
    get_str(h, have_nvs, key, def, hex, sizeof(hex));
    if (hex[0] == '\0') {
        return false;
    }
    if (!gl_hex_decode(hex, out, MASTER_KEY_LEN)) {
        ESP_LOGE(TAG, "%s is not 32 hex chars, ignored", key);
        return false;
    }
    return true;
}

void master_config_load(master_config_t *cfg)
{
    memset(cfg, 0, sizeof(*cfg));
    nvs_handle_t h = 0;
    bool have_nvs = nvs_open(NVS_NAMESPACE, NVS_READONLY, &h) == ESP_OK;

    get_str(h, have_nvs, "wifi_ssid", CONFIG_NICECATCH_WIFI_SSID, cfg->wifi_ssid, sizeof(cfg->wifi_ssid));
    get_str(h, have_nvs, "wifi_pass", CONFIG_NICECATCH_WIFI_PASSWORD, cfg->wifi_pass, sizeof(cfg->wifi_pass));
    get_str(h, have_nvs, "iotda_host", CONFIG_NICECATCH_IOTDA_HOST, cfg->iotda_host, sizeof(cfg->iotda_host));
    get_str(h, have_nvs, "device_id", CONFIG_NICECATCH_IOTDA_DEVICE_ID, cfg->device_id, sizeof(cfg->device_id));
    get_str(h, have_nvs, "device_secret", CONFIG_NICECATCH_IOTDA_DEVICE_SECRET, cfg->device_secret,
            sizeof(cfg->device_secret));

    char def[8], num[8];
    snprintf(def, sizeof(def), "%d", CONFIG_NICECATCH_IOTDA_PORT);
    get_str(h, have_nvs, "iotda_port", def, num, sizeof(num));
    cfg->iotda_port = (uint16_t)atoi(num);

    snprintf(def, sizeof(def), "%d", CONFIG_NICECATCH_MASTER_ESPNOW_CHANNEL);
    get_str(h, have_nvs, "espnow_channel", def, num, sizeof(num));
    cfg->espnow_channel = (uint8_t)atoi(num);
    if (cfg->espnow_channel < 1 || cfg->espnow_channel > 14) {
        cfg->espnow_channel = 1;
    }

    char mode[8];
    get_str(h, have_nvs, "uplink", "", mode, sizeof(mode));
    int m = gl_parse_uplink_mode(mode);
    cfg->uplink = (m >= 0) ? (gl_uplink_mode_t)m : KCONFIG_UPLINK;

    bool pmk = get_key(h, have_nvs, "espnow_pmk", CONFIG_NICECATCH_ESPNOW_PMK, cfg->pmk);
    bool lmk = get_key(h, have_nvs, "espnow_lmk", CONFIG_NICECATCH_ESPNOW_LMK, cfg->lmk);
    cfg->espnow_encrypt = pmk && lmk;

    if (have_nvs) {
        nvs_close(h);
    }

    if (master_config_uses_mqtt(cfg) && (cfg->wifi_ssid[0] == '\0' || cfg->iotda_host[0] == '\0' ||
                                         cfg->device_id[0] == '\0' || cfg->device_secret[0] == '\0')) {
        ESP_LOGW(TAG, "uplink needs MQTT but WiFi/IoTDA isn't configured (wifi_ssid, iotda_host, device_id, "
                      "device_secret): USB only");
        cfg->uplink = GL_UPLINK_MODE_USB;
    }
    ESP_LOGI(TAG, "uplink=%s wifi=\"%s\" iotda=%s:%u device_id=%s espnow_encryption=%s",
             cfg->uplink == GL_UPLINK_MODE_USB ? "usb" : (cfg->uplink == GL_UPLINK_MODE_MQTT ? "mqtt" : "both"),
             cfg->wifi_ssid, cfg->iotda_host[0] ? cfg->iotda_host : "-", (unsigned)cfg->iotda_port,
             cfg->device_id[0] ? cfg->device_id : "-", cfg->espnow_encrypt ? "on" : "OFF");
}

esp_err_t master_config_set(const char *key, const char *value)
{
    if (!gl_config_value_valid(key, value)) {
        return ESP_ERR_INVALID_ARG;
    }
    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_NAMESPACE, NVS_READWRITE, &h);
    if (err != ESP_OK) {
        return err;
    }
    if (value[0] == '\0') {
        err = nvs_erase_key(h, key);
        if (err == ESP_ERR_NVS_NOT_FOUND) {
            err = ESP_OK;
        }
    } else {
        err = nvs_set_str(h, key, value);
    }
    if (err == ESP_OK) {
        err = nvs_commit(h);
    }
    nvs_close(h);
    return err;
}

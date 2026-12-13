/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See wifi_sta.h.
 */
#include "wifi_sta.h"

#include <string.h>
#include <time.h>

#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_netif_sntp.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "sdkconfig.h"

#define BIT_CONNECTED BIT0
#define BACKOFF_MIN_MS 1000u
#define BACKOFF_MAX_MS 30000u
#define TIME_VALID_AFTER 1700000000 /* 2023-11: anything earlier means "not synced" */

static const char *TAG = "wifi_sta";
static EventGroupHandle_t s_events;
static esp_timer_handle_t s_retry_timer;
static uint32_t s_backoff_ms = BACKOFF_MIN_MS;
static bool s_sntp_started;

static void retry_cb(void *arg)
{
    (void)arg;
    esp_wifi_connect();
}

static void on_wifi_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        const wifi_event_sta_disconnected_t *d = (const wifi_event_sta_disconnected_t *)data;
        xEventGroupClearBits(s_events, BIT_CONNECTED);
        ESP_LOGW(TAG, "disconnected (reason %d), retrying in %u ms", d ? d->reason : -1, (unsigned)s_backoff_ms);
        esp_timer_stop(s_retry_timer);
        esp_timer_start_once(s_retry_timer, (uint64_t)s_backoff_ms * 1000u);
        s_backoff_ms = (s_backoff_ms * 2u > BACKOFF_MAX_MS) ? BACKOFF_MAX_MS : s_backoff_ms * 2u;
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_CONNECTED) {
        const wifi_event_sta_connected_t *c = (const wifi_event_sta_connected_t *)data;
        ESP_LOGI(TAG, "associated, channel %u (ESP-NOW follows it)", c ? c->channel : 0);
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        s_backoff_ms = BACKOFF_MIN_MS;
        xEventGroupSetBits(s_events, BIT_CONNECTED);
        ESP_LOGI(TAG, "got IP");
        if (!s_sntp_started) {
            esp_sntp_config_t sntp = ESP_NETIF_SNTP_DEFAULT_CONFIG(CONFIG_NICECATCH_SNTP_SERVER);
            if (esp_netif_sntp_init(&sntp) == ESP_OK) {
                s_sntp_started = true;
            }
        }
    }
}

esp_err_t wifi_sta_setup(const master_config_t *cfg)
{
    s_events = xEventGroupCreate();
    if (s_events == NULL) {
        return ESP_ERR_NO_MEM;
    }
    const esp_timer_create_args_t targs = { .callback = retry_cb, .name = "wifi_retry" };
    esp_err_t err = esp_timer_create(&targs, &s_retry_timer);
    if (err != ESP_OK) {
        return err;
    }
    err = esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_wifi_event, NULL, NULL);
    if (err == ESP_OK) {
        err = esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_wifi_event, NULL, NULL);
    }
    if (err != ESP_OK) {
        return err;
    }

    wifi_config_t wc = { 0 };
    memcpy(wc.sta.ssid, cfg->wifi_ssid, strnlen(cfg->wifi_ssid, sizeof(wc.sta.ssid)));
    memcpy(wc.sta.password, cfg->wifi_pass, strnlen(cfg->wifi_pass, sizeof(wc.sta.password)));
    wc.sta.threshold.authmode = cfg->wifi_pass[0] ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;
    wc.sta.pmf_cfg.capable = true;
    err = esp_wifi_set_config(WIFI_IF_STA, &wc);
    if (err != ESP_OK) {
        return err;
    }
    /* Modem sleep would make the radio deaf to ESP-NOW between beacons. */
    return esp_wifi_set_ps(WIFI_PS_NONE);
}

esp_err_t wifi_sta_connect(void)
{
    return esp_wifi_connect();
}

bool wifi_sta_is_connected(void)
{
    return s_events != NULL && (xEventGroupGetBits(s_events) & BIT_CONNECTED) != 0;
}

bool wifi_sta_wait_time(uint32_t timeout_ms)
{
    if (time(NULL) > TIME_VALID_AFTER) {
        return true;
    }
    if (s_sntp_started) {
        esp_netif_sntp_sync_wait(pdMS_TO_TICKS(timeout_ms));
    }
    return time(NULL) > TIME_VALID_AFTER;
}

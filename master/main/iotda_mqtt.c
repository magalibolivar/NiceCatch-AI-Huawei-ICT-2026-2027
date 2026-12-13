/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See iotda_mqtt.h.
 */
#include "iotda_mqtt.h"

#include <stdio.h>
#include <string.h>
#include <time.h>

#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "mqtt_client.h"
#include "sdkconfig.h"
#if CONFIG_NICECATCH_IOTDA_CA_EMBED
extern const char iotda_ca_pem_start[] asm("_binary_iotda_ca_pem_start");
#else
#include "esp_crt_bundle.h"
#endif

#include "iotda_proto.h"
#include "offline_queue.h"
#include "wifi_sta.h"

#define SMALL_MSG_MAX 384u       /* wrapped event/status/link/window_incomplete */
#define TIME_WAIT_MS 15000u      /* SNTP; with signature type 0 IoTDA doesn't check the time anyway */
#define DRAIN_PERIOD_MS 200u

static const char *TAG = "iotda";

static master_config_t s_cfg;
static iotda_cmd_cb_t s_on_command;
static esp_mqtt_client_handle_t s_client;
static TaskHandle_t s_task;
static SemaphoreHandle_t s_lock;
static volatile bool s_connected;
static char s_topic_up[IOTDA_TOPIC_MAX];

/* Never call esp-mqtt while holding s_lock: its event handler (below) takes
 * s_lock from the MQTT task. */
static glq_t s_queue;
static char s_wrap[GLQ_BULK_MAX_LEN];  /* wrapping a window (rx task) */
static char s_drain[GLQ_BULK_MAX_LEN]; /* copy handed to esp-mqtt (uplink task) */
static uint32_t s_dropped_offline;

static uint32_t now_ms(void)
{
    return (uint32_t)(esp_timer_get_time() / 1000);
}

bool iotda_mqtt_is_connected(void)
{
    return s_connected;
}

void iotda_mqtt_publish_line(const char *line, size_t len)
{
    if (s_lock == NULL) {
        return; /* uplink not started (USB mode) */
    }
    gl_line_info_t info;
    gl_classify_line(line, len, &info);
    if (info.cls == GL_UPLINK_DROP) {
        return;
    }
    if (info.cls == GL_UPLINK_NORMAL) {
        if (!s_connected) {
            s_dropped_offline++; /* status/link/other events: only worth it live */
            return;
        }
        char buf[SMALL_MSG_MAX];
        int n = iotda_wrap_message(info.type, line, len, buf, sizeof(buf));
        if (n > 0) {
            esp_mqtt_client_enqueue(s_client, s_topic_up, buf, n, 1, 0, true);
        }
        return;
    }

    bool pushed = false;
    if (info.cls == GL_UPLINK_CRITICAL) {
        char buf[SMALL_MSG_MAX];
        int n = iotda_wrap_message(info.type, line, len, buf, sizeof(buf));
        if (n > 0) {
            xSemaphoreTake(s_lock, portMAX_DELAY);
            pushed = glq_push(&s_queue, GLQ_CRITICAL, buf, (size_t)n);
            xSemaphoreGive(s_lock);
        }
    } else {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        int n = iotda_wrap_message(info.type, line, len, s_wrap, sizeof(s_wrap));
        pushed = n > 0 && glq_push(&s_queue, GLQ_BULK, s_wrap, (size_t)n);
        xSemaphoreGive(s_lock);
    }
    if (!pushed) {
        ESP_LOGW(TAG, "%s too big for the offline queue, not sent", info.type);
    }
    if (s_task != NULL) {
        xTaskNotifyGive(s_task); /* drain now */
    }
}

static void drain_one(void)
{
    if (!s_connected) {
        return;
    }
    size_t len = 0;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    const char *msg = glq_next(&s_queue, now_ms(), &len);
    if (msg != NULL) {
        memcpy(s_drain, msg, len);
    }
    xSemaphoreGive(s_lock);
    if (msg == NULL) {
        return;
    }
    /* enqueue: non-blocking, esp-mqtt copies it to its outbox and sends it
     * from its own task. A PUBACK that beats glq_mark_sent() is missed and
     * the message is re-sent after GLQ_INFLIGHT_TIMEOUT_MS: harmless, the
     * cloud deduplicates. */
    int msg_id = esp_mqtt_client_enqueue(s_client, s_topic_up, s_drain, (int)len, 1, 0, true);
    xSemaphoreTake(s_lock, portMAX_DELAY);
    glq_mark_sent(&s_queue, msg_id, now_ms());
    xSemaphoreGive(s_lock);
}

static void handle_command(const char *topic, int topic_len, const char *data, int data_len)
{
    iotda_topic_kind_t kind = iotda_topic_kind(s_cfg.device_id, topic, (size_t)topic_len);
    if (kind == IOTDA_TOPIC_OTHER) {
        return;
    }
    gl_inbound_t cmd;
    bool parsed = gl_parse_inbound(data, (size_t)data_len, &cmd);
    bool ok = false;
    const char *result = "unknown_command";
    if (parsed && (cmd.cmd == GL_IN_SET_CONFIG || cmd.cmd == GL_IN_REBOOT)) {
        result = "usb_only"; /* WiFi/keys can't be changed from the cloud */
    } else if (parsed) {
        ok = s_on_command != NULL && s_on_command(&cmd);
        result = ok ? "sent_to_collar" : "collar_not_paired";
    }
    ESP_LOGI(TAG, "cloud %s: %s -> %s", kind == IOTDA_TOPIC_COMMAND ? "command" : "message",
             parsed ? cmd.name : "?", result);
    if (kind != IOTDA_TOPIC_COMMAND) {
        return; /* down messages have no response */
    }
    char rtopic[IOTDA_TOPIC_MAX + 64];
    char body[160];
    if (iotda_command_response_topic(s_cfg.device_id, topic, (size_t)topic_len, rtopic, sizeof(rtopic)) > 0 &&
        iotda_command_response(ok ? 0 : 1, parsed ? cmd.name : "unknown", result, body, sizeof(body)) > 0) {
        esp_mqtt_client_enqueue(s_client, rtopic, body, 0, 0, 0, true);
    }
}

static void on_mqtt_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    (void)base;
    esp_mqtt_event_handle_t ev = (esp_mqtt_event_handle_t)data;
    switch ((esp_mqtt_event_id_t)id) {
    case MQTT_EVENT_CONNECTED: {
        char t[IOTDA_TOPIC_MAX];
        if (iotda_topic_commands_sub(s_cfg.device_id, t, sizeof(t)) > 0) {
            esp_mqtt_client_subscribe(s_client, t, 1);
        }
        if (iotda_topic_messages_down(s_cfg.device_id, t, sizeof(t)) > 0) {
            esp_mqtt_client_subscribe(s_client, t, 0);
        }
        s_connected = true;
        ESP_LOGI(TAG, "connected to IoTDA (%u critical, %u windows queued)",
                 (unsigned)glq_count(&s_queue, GLQ_CRITICAL), (unsigned)glq_count(&s_queue, GLQ_BULK));
        if (s_task != NULL) {
            xTaskNotifyGive(s_task);
        }
        break;
    }
    case MQTT_EVENT_DISCONNECTED:
        if (s_connected) {
            ESP_LOGW(TAG, "disconnected from IoTDA, queuing falls/SOS/windows");
        }
        s_connected = false;
        xSemaphoreTake(s_lock, portMAX_DELAY);
        glq_on_disconnect(&s_queue);
        xSemaphoreGive(s_lock);
        break;
    case MQTT_EVENT_PUBLISHED: {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        bool acked = glq_on_ack(&s_queue, ev->msg_id);
        xSemaphoreGive(s_lock);
        if (acked && s_task != NULL) {
            xTaskNotifyGive(s_task); /* next one */
        }
        break;
    }
    case MQTT_EVENT_DATA:
        /* Commands are small: ignore anything that came fragmented. */
        if (ev->current_data_offset == 0 && ev->data_len == ev->total_data_len) {
            handle_command(ev->topic, ev->topic_len, ev->data, ev->data_len);
        }
        break;
    case MQTT_EVENT_ERROR:
        if (ev->error_handle != NULL && ev->error_handle->error_type == MQTT_ERROR_TYPE_CONNECTION_REFUSED) {
            ESP_LOGE(TAG, "IoTDA refused the connection (code %d): check device_id/device_secret",
                     (int)ev->error_handle->connect_return_code);
        }
        break;
    default:
        break;
    }
}

static void uplink_task(void *arg)
{
    (void)arg;
    while (!wifi_sta_is_connected()) {
        vTaskDelay(pdMS_TO_TICKS(500));
    }
    if (!wifi_sta_wait_time(TIME_WAIT_MS)) {
        /* Signature type 0: IoTDA doesn't check the timestamp, it only has
         * to match the one used for the password. */
        ESP_LOGW(TAG, "no SNTP time yet, using the uptime clock for the credentials");
    }
    iotda_creds_t creds;
    if (!iotda_build_credentials(s_cfg.device_id, s_cfg.device_secret, (int64_t)time(NULL), &creds)) {
        ESP_LOGE(TAG, "bad device_id/device_secret, MQTT uplink disabled");
        vTaskDelete(NULL);
        return;
    }
    static char uri[160];
    snprintf(uri, sizeof(uri), "%s://%s:%u", s_cfg.iotda_port == 1883 ? "mqtt" : "mqtts", s_cfg.iotda_host,
             (unsigned)s_cfg.iotda_port);

    esp_mqtt_client_config_t mc = { 0 };
    mc.broker.address.uri = uri;
#if CONFIG_NICECATCH_IOTDA_CA_EMBED
    mc.broker.verification.certificate = iotda_ca_pem_start;
#else
    mc.broker.verification.crt_bundle_attach = esp_crt_bundle_attach;
#endif
    mc.credentials.client_id = creds.client_id;
    mc.credentials.username = creds.username;
    mc.credentials.authentication.password = creds.password;
    mc.session.keepalive = 120; /* same as serial_bridge.py */
    mc.network.reconnect_timeout_ms = 5000;
    mc.buffer.size = 2048;
    mc.buffer.out_size = 2048;
    mc.task.stack_size = 6144;

    s_client = esp_mqtt_client_init(&mc); /* copies the strings */
    memset(&creds, 0, sizeof(creds));
    if (s_client == NULL) {
        ESP_LOGE(TAG, "esp_mqtt_client_init failed");
        vTaskDelete(NULL);
        return;
    }
    esp_mqtt_client_register_event(s_client, MQTT_EVENT_ANY, on_mqtt_event, NULL);
    esp_mqtt_client_start(s_client);
    ESP_LOGI(TAG, "connecting to %s as %s", uri, s_cfg.device_id);

    while (1) {
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(DRAIN_PERIOD_MS));
        drain_one();
    }
}

esp_err_t iotda_mqtt_start(const master_config_t *cfg, iotda_cmd_cb_t on_command)
{
    s_cfg = *cfg;
    s_on_command = on_command;
    glq_init(&s_queue);
    if (iotda_topic_messages_up(s_cfg.device_id, s_topic_up, sizeof(s_topic_up)) < 0) {
        return ESP_ERR_INVALID_ARG;
    }
    s_lock = xSemaphoreCreateMutex();
    if (s_lock == NULL) {
        return ESP_ERR_NO_MEM;
    }
    return xTaskCreate(uplink_task, "iotda", 6144, NULL, tskIDLE_PRIORITY + 2, &s_task) == pdPASS ? ESP_OK
                                                                                                 : ESP_FAIL;
}

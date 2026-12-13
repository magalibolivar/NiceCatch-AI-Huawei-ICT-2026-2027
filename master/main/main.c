/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * NiceCatch master: ESP-NOW receiver of the pendant, with two uplinks
 * (master/README.md):
 *   - USB: one JSON line per message, read by the webapp or by
 *     nube/puente/serial_bridge.py (unchanged format);
 *   - MQTT: the same lines published straight to Huawei Cloud IoTDA over
 *     the home WiFi (iotda_mqtt.c), with an offline queue.
 * Mode usb / mqtt / both via Kconfig or NVS (master_config.h).
 *
 * ESP-NOW protocol v3 (pulsera/ESPNOW_PROTOCOL.md): answers each ANNOUNCE
 * with a broadcast GL_MSG_ACK carrying its channel (the router's, in MQTT
 * mode) and sends a unicast ACK heartbeat; unicast is encrypted with
 * PMK/LMK when provisioned.
 */
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_now.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "nvs_flash.h"

#include "espnow_protocol.h"
#include "gl_hmac_sha256.h"
#include "iotda_mqtt.h"
#include "master_config.h"
#include "uplink_msg.h"
#include "wifi_sta.h"
#include "window_reassembly.h"

#define PENDANT_TIMEOUT_MS 5000 /* nothing from the pendant for this long => consider it lost */
#define LINE_MAX_LEN 7168       /* a window line is ~6.6 KB */

static const char *TAG = "master";
static const uint8_t s_broadcast_mac[ESP_NOW_ETH_ALEN] = { 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF };

static master_config_t s_cfg;
static QueueHandle_t s_rx_queue;
static uint8_t s_own_mac[ESP_NOW_ETH_ALEN];

static uint8_t s_pendant_mac[ESP_NOW_ETH_ALEN];
static volatile bool s_pendant_mac_valid = false; /* heartbeat target, survives the timeout */
static volatile bool s_pendant_known = false;     /* "paired" as reported on {"type":"link"} */
static volatile int64_t s_last_rx_us = 0;
static uint32_t s_pendant_nonce = 0;
static volatile bool s_heartbeat_pending = false;

typedef struct {
    uint8_t mac[ESP_NOW_ETH_ALEN];
    gl_espnow_packet_t pkt;
} rx_item_t;

/* ---- uplink: USB and/or IoTDA ------------------------------------------- */

static void emit_line(const char *line, size_t len)
{
    if (master_config_uses_usb(&s_cfg)) {
        fwrite(line, 1, len, stdout);
        fflush(stdout);
    }
    if (master_config_uses_mqtt(&s_cfg)) {
        iotda_mqtt_publish_line(line, len);
    }
}

/* Window lines arrive from window_reassembly in chunks: rebuild the line. */
static char s_line[LINE_MAX_LEN];
static size_t s_line_len;
static bool s_line_overflow;

static void line_sink(void *ctx, const char *data, size_t len)
{
    (void)ctx;
    for (size_t i = 0; i < len; i++) {
        if (s_line_len < sizeof(s_line)) {
            s_line[s_line_len++] = data[i];
        } else {
            s_line_overflow = true;
        }
        if (data[i] == '\n') {
            if (!s_line_overflow) {
                emit_line(s_line, s_line_len);
            } else {
                ESP_LOGE(TAG, "window line longer than %d bytes, dropped", LINE_MAX_LEN);
            }
            s_line_len = 0;
            s_line_overflow = false;
        }
    }
}

static void emit_link(bool paired)
{
    char buf[48];
    int n = gl_json_link(paired, buf, sizeof(buf));
    if (n > 0) {
        emit_line(buf, (size_t)n);
    }
}

/* ---- ESP-NOW ------------------------------------------------------------- */

static uint8_t current_channel(void)
{
    uint8_t primary = 0;
    wifi_second_chan_t second;
    esp_wifi_get_channel(&primary, &second);
    return primary;
}

/* Broadcast for the answer to an ANNOUNCE (the pendant can't decrypt yet),
 * unicast (encrypted when keys are set) for the heartbeat. */
static void send_ack(const uint8_t pendant_mac[ESP_NOW_ETH_ALEN], uint32_t nonce, bool broadcast)
{
    gl_espnow_packet_t pkt = { 0 };
    pkt.magic = GL_ESPNOW_MAGIC;
    pkt.version = GL_ESPNOW_VERSION;
    pkt.type = GL_MSG_ACK;
    gl_ack_t *ack = &pkt.body.ack;
    memcpy(ack->pendant_mac, pendant_mac, ESP_NOW_ETH_ALEN);
    ack->channel = current_channel();
    ack->nonce = nonce;
    if (s_cfg.espnow_encrypt) {
        ack->flags = GL_ACK_FLAG_ENCRYPTED;
        uint8_t input[GL_ACK_TAG_INPUT_LEN];
        uint8_t mac[GL_SHA256_LEN];
        gl_ack_tag_input(input, s_own_mac, pendant_mac, ack->channel, ack->flags, nonce);
        gl_hmac_sha256(s_cfg.lmk, sizeof(s_cfg.lmk), input, sizeof(input), mac);
        memcpy(ack->tag, mac, GL_ACK_TAG_LEN);
    }
    if (!broadcast) {
        s_heartbeat_pending = true;
    }
    esp_err_t err = esp_now_send(broadcast ? s_broadcast_mac : pendant_mac, (const uint8_t *)&pkt,
                                 gl_packet_size(pkt.type));
    if (err != ESP_OK) {
        s_heartbeat_pending = false;
        ESP_LOGD(TAG, "ACK send failed: %s", esp_err_to_name(err));
    }
}

static void pendant_seen(void)
{
    s_last_rx_us = esp_timer_get_time();
    if (!s_pendant_known) {
        s_pendant_known = true;
        emit_link(true);
    }
}

static void handle_packet(const uint8_t *src_mac, const gl_espnow_packet_t *pkt)
{
    char buf[320];
    int n = -1;
    bool from_pendant = s_pendant_mac_valid && memcmp(src_mac, s_pendant_mac, ESP_NOW_ETH_ALEN) == 0;

    switch ((gl_msg_type_t)pkt->type) {
    case GL_MSG_ANNOUNCE: {
        /* v3: the latest pendant that announces is "the" pendant. */
        if (s_pendant_mac_valid && !from_pendant && esp_now_is_peer_exist(s_pendant_mac)) {
            esp_now_del_peer(s_pendant_mac);
        }
        if (!esp_now_is_peer_exist(src_mac)) {
            esp_now_peer_info_t peer = { 0 };
            memcpy(peer.peer_addr, src_mac, ESP_NOW_ETH_ALEN);
            peer.channel = 0; /* current channel: the router's in MQTT mode */
            peer.ifidx = WIFI_IF_STA;
            peer.encrypt = s_cfg.espnow_encrypt;
            if (peer.encrypt) {
                memcpy(peer.lmk, s_cfg.lmk, ESP_NOW_KEY_LEN);
            }
            esp_err_t err = esp_now_add_peer(&peer);
            if (err != ESP_OK) {
                ESP_LOGW(TAG, "esp_now_add_peer failed: %s", esp_err_to_name(err));
                return;
            }
        }
        memcpy(s_pendant_mac, src_mac, ESP_NOW_ETH_ALEN);
        s_pendant_nonce = pkt->body.announce.nonce;
        s_pendant_mac_valid = true;
        send_ack(src_mac, s_pendant_nonce, true);
        ESP_LOGI(TAG, "ANNOUNCE from " MACSTR " on channel %u, ACK sent", MAC2STR(src_mac),
                 pkt->body.announce.channel);
        pendant_seen();
        return;
    }
    case GL_MSG_SAMPLE:
        n = gl_json_sample(&pkt->body.sample, buf, sizeof(buf));
        break;
    case GL_MSG_EVENT:
        n = gl_json_event(&pkt->body.event, buf, sizeof(buf));
        break;
    case GL_MSG_STATUS:
        n = gl_json_status(&pkt->body.status, buf, sizeof(buf));
        break;
    case GL_MSG_WINDOW_FRAG:
        /* v2: fragments of the signal window around an impact; one
         * {"type":"window",...} line once all of them arrive. */
        if (from_pendant) {
            pendant_seen();
            window_reassembly_add_to(&pkt->body.window_frag, (uint32_t)(esp_timer_get_time() / 1000), line_sink,
                                     NULL);
        }
        return;
    case GL_MSG_ACTIVITY: {
        /* 15 per-minute summaries (every 15 min): stamped with our clock, longer than buf. */
        if (!from_pendant) {
            return;
        }
        pendant_seen();
        static char abuf[GL_JSON_ACTIVITY_MAX];
        int an = gl_json_activity(&pkt->body.activity, (int64_t)time(NULL), abuf, sizeof(abuf));
        if (an > 0) {
            emit_line(abuf, (size_t)an);
        }
        return;
    }
    case GL_MSG_CMD:
    case GL_MSG_ACK:
        return; /* master -> pendant only */
    case GL_MSG_MODEL_BEGIN:
    case GL_MSG_MODEL_CHUNK:
    case GL_MSG_MODEL_END:
    case GL_MSG_MODEL_ACK:
        return; /* model update (model_tx.c): not wired into this loop yet; listed so -Wswitch stays quiet */
    }
    if (!from_pendant) {
        return; /* telemetry from a pendant that never announced: unpaired */
    }
    pendant_seen();
    if (n > 0) {
        emit_line(buf, (size_t)n);
    }
}

static void recv_cb(const esp_now_recv_info_t *info, const uint8_t *data, int len)
{
    /* Checks magic, version, type and that len is that type's real size. */
    if (info == NULL || !gl_packet_is_valid(data, len)) {
        return;
    }
    rx_item_t item;
    memset(&item, 0, sizeof(item));
    memcpy(item.mac, info->src_addr, ESP_NOW_ETH_ALEN);
    memcpy(&item.pkt, data, (size_t)len); /* only len bytes are on the wire */
    xQueueSend(s_rx_queue, &item, 0);     /* WiFi task context -- stay non-blocking */
}

static void send_cb(const esp_now_send_info_t *tx_info, esp_now_send_status_t status)
{
    (void)tx_info;
    /* A heartbeat the pendant acked at MAC level means it's alive even if it
     * sends nothing (paused pendants don't stream samples). */
    if (s_heartbeat_pending) {
        s_heartbeat_pending = false;
        if (status == ESP_NOW_SEND_SUCCESS) {
            s_last_rx_us = esp_timer_get_time();
        }
    }
}

static void rx_task(void *arg)
{
    (void)arg;
    rx_item_t item;
    int64_t last_heartbeat_us = 0;
    while (1) {
        if (xQueueReceive(s_rx_queue, &item, pdMS_TO_TICKS(100)) == pdTRUE) {
            handle_packet(item.mac, &item.pkt);
        }
        int64_t now = esp_timer_get_time();
        window_reassembly_tick_to((uint32_t)(now / 1000), line_sink, NULL);
        if (s_pendant_mac_valid && now - last_heartbeat_us >= (int64_t)GL_HEARTBEAT_MS * 1000) {
            last_heartbeat_us = now;
            send_ack(s_pendant_mac, s_pendant_nonce, false);
        }
        if (s_pendant_known && (now - s_last_rx_us) > (int64_t)PENDANT_TIMEOUT_MS * 1000) {
            s_pendant_known = false;
            emit_link(false);
        }
    }
}

static bool send_cmd_to_pendant(gl_cmd_type_t cmd, uint8_t bool_arg)
{
    if (!s_pendant_known) {
        ESP_LOGW(TAG, "no pendant known yet, dropping command");
        return false;
    }
    gl_espnow_packet_t pkt = { 0 };
    pkt.magic = GL_ESPNOW_MAGIC;
    pkt.version = GL_ESPNOW_VERSION;
    pkt.type = GL_MSG_CMD;
    pkt.body.cmd.cmd = (uint8_t)cmd;
    pkt.body.cmd.bool_arg = bool_arg;
    esp_err_t err = esp_now_send(s_pendant_mac, (const uint8_t *)&pkt, gl_packet_size(pkt.type));
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "esp_now_send failed: %s", esp_err_to_name(err));
        return false;
    }
    return true;
}

/* Pendant commands, from USB or from the cloud. */
static bool forward_command(const gl_inbound_t *in)
{
    switch (in->cmd) {
    case GL_IN_RESET_ALERT:
        return send_cmd_to_pendant(GL_CMD_RESET_ALERT, 0);
    case GL_IN_SET_ACTIVE:
        return send_cmd_to_pendant(GL_CMD_SET_ACTIVE, in->value ? 1 : 0);
    case GL_IN_SET_DEBUG_MODE:
        return send_cmd_to_pendant(GL_CMD_SET_DEBUG_MODE, in->value ? 1 : 0);
    default:
        return false;
    }
}

/*
 * Reads line-by-line from stdin, which ESP-IDF's default console routes to
 * the USB/UART0 the webapp or the bridge write to. Vocabulary: the webapp's
 * {"cmd":"reset_alert"|"set_active"|"set_debug_mode",...} plus, USB only,
 * {"cmd":"set_config","key":...,"value":...} and {"cmd":"reboot"}.
 */
static void serial_cmd_task(void *arg)
{
    (void)arg;
    char line[384];
    while (1) {
        if (fgets(line, sizeof(line), stdin) == NULL) {
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }
        gl_inbound_t in;
        if (!gl_parse_inbound(line, strlen(line), &in)) {
            continue;
        }
        if (in.cmd == GL_IN_SET_CONFIG) {
            esp_err_t err = master_config_set(in.key, in.str);
            /* printf, not the uplink: a local answer, never sent to the cloud */
            printf("{\"type\":\"config\",\"key\":\"%s\",\"ok\":%s,\"value\":\"%s\",\"note\":\"%s\"}\n", in.key,
                   err == ESP_OK ? "true" : "false", gl_config_key_secret(in.key) ? "***" : in.str,
                   err == ESP_OK ? "applies after reboot" : esp_err_to_name(err));
            memset(&in, 0, sizeof(in));
        } else if (in.cmd == GL_IN_REBOOT) {
            printf("{\"type\":\"config\",\"rebooting\":true}\n");
            fflush(stdout);
            vTaskDelay(pdMS_TO_TICKS(200));
            esp_restart();
        } else {
            forward_command(&in);
        }
    }
}

static void wifi_bring_up(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);
    master_config_load(&s_cfg);

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM)); /* credentials live in our own NVS keys */
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    if (master_config_uses_mqtt(&s_cfg)) {
        ESP_ERROR_CHECK(wifi_sta_setup(&s_cfg));
    }
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_STA, s_own_mac));

    if (master_config_uses_mqtt(&s_cfg)) {
        /* The router fixes the channel; the pendant finds it by searching. */
        ESP_ERROR_CHECK(wifi_sta_connect());
    } else {
        /* USB only: no AP, fixed channel (where the pendant starts searching). */
        ESP_ERROR_CHECK(esp_wifi_set_channel(s_cfg.espnow_channel, WIFI_SECOND_CHAN_NONE));
    }
}

static void espnow_bring_up(void)
{
    ESP_ERROR_CHECK(esp_now_init());
    if (s_cfg.espnow_encrypt) {
        ESP_ERROR_CHECK(esp_now_set_pmk(s_cfg.pmk));
    } else {
        ESP_LOGW(TAG, "ESP-NOW encryption OFF (no PMK+LMK provisioned, see master/README.md)");
    }
    ESP_ERROR_CHECK(esp_now_register_recv_cb(recv_cb));
    ESP_ERROR_CHECK(esp_now_register_send_cb(send_cb));
    esp_now_peer_info_t bcast = { 0 };
    memcpy(bcast.peer_addr, s_broadcast_mac, ESP_NOW_ETH_ALEN);
    bcast.channel = 0;
    bcast.ifidx = WIFI_IF_STA;
    bcast.encrypt = false; /* broadcast can't be encrypted */
    ESP_ERROR_CHECK(esp_now_add_peer(&bcast));
}

void app_main(void)
{
    s_rx_queue = xQueueCreate(32, sizeof(rx_item_t)); /* a window is 22 fragments in ~220 ms */
    window_reassembly_init();
    wifi_bring_up();
    if (master_config_uses_mqtt(&s_cfg)) {
        ESP_ERROR_CHECK(iotda_mqtt_start(&s_cfg, forward_command));
    }
    espnow_bring_up();
    memset(s_cfg.device_secret, 0, sizeof(s_cfg.device_secret)); /* iotda_mqtt keeps its own copy */
    emit_link(false); /* nothing paired yet at boot */

    xTaskCreate(rx_task, "rx_task", 6144, NULL, tskIDLE_PRIORITY + 1, NULL);
    xTaskCreate(serial_cmd_task, "serial_cmd_task", 4096, NULL, tskIDLE_PRIORITY + 1, NULL);
}

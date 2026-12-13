/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See espnow_link.h. Wire format, discovery (v3 channel search) and
 * encryption documented in ESPNOW_PROTOCOL.md.
 */
#include "espnow_link.h"

#include <string.h>

#include "esp_check.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_now.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "sdkconfig.h"

#include "gl_hmac_sha256.h" /* master/main/, shared: see CMakeLists.txt */

#define ESPNOW_TX_QUEUE_DEPTH 20
#define ESPNOW_SEND_RETRIES 3 /* esp_now_send() can return NO_MEM when its own buffer is full */
#define ESPNOW_RX_QUEUE_DEPTH 10
#define ESPNOW_ACK_QUEUE_DEPTH 4
#define ESPNOW_PENDING_DEPTH 4       /* critical events waiting for a master */
#define LINK_TICK_MS 20              /* scan/heartbeat bookkeeping period */
#define CRITICAL_SEND_ATTEMPTS 3
#define CRITICAL_STATUS_WAIT_MS 100  /* wait for the MAC-level ack of a critical event */
#define LINK_FAIL_STREAK_LOST 20     /* consecutive failed unicasts => search again now */

#define NVS_NAMESPACE "nicecatch"
#define NVS_KEY_LAST_CH "espnow_last_ch"

#ifndef CONFIG_NICECATCH_ESPNOW_PMK
#define CONFIG_NICECATCH_ESPNOW_PMK ""
#endif
#ifndef CONFIG_NICECATCH_ESPNOW_LMK
#define CONFIG_NICECATCH_ESPNOW_LMK ""
#endif
#ifndef CONFIG_NICECATCH_ESPNOW_MAX_CHANNEL
#define CONFIG_NICECATCH_ESPNOW_MAX_CHANNEL 13
#endif

static const char *TAG = "espnow_link";
static const uint8_t s_broadcast_mac[ESP_NOW_ETH_ALEN] = { 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF };

typedef struct {
    uint8_t mac[ESP_NOW_ETH_ALEN];
    gl_ack_t ack;
} ack_item_t;

static QueueHandle_t s_tx_queue = NULL;
static QueueHandle_t s_rx_queue = NULL;
static QueueHandle_t s_ack_queue = NULL;
static QueueHandle_t s_pending_queue = NULL;
static TaskHandle_t s_link_task = NULL;

static volatile bool s_master_known = false;
static uint8_t s_master_mac[ESP_NOW_ETH_ALEN];
static uint8_t s_own_mac[ESP_NOW_ETH_ALEN];
static volatile bool s_last_active = false; /* mirrors app_main's active flag, for ANNOUNCE */
static volatile uint32_t s_heard_ms = 0;     /* last CMD from the known master (recv_cb) */
static volatile bool s_heard = false;
static volatile int s_fail_streak = 0;
static volatile bool s_waiting_status = false;
static volatile bool s_last_send_ok = false;

static gl_chan_scan_t s_scan; /* link_task only */
static uint32_t s_nonce;
static uint8_t s_radio_channel;

static bool s_encrypt = false;
static uint8_t s_pmk[ESP_NOW_KEY_LEN];
static uint8_t s_lmk[ESP_NOW_KEY_LEN];

static uint32_t now_ms(void)
{
    return (uint32_t)(esp_timer_get_time() / 1000);
}

static void fill_header(gl_espnow_packet_t *pkt, gl_msg_type_t type)
{
    memset(pkt, 0, sizeof(*pkt));
    pkt->magic = GL_ESPNOW_MAGIC;
    pkt->version = GL_ESPNOW_VERSION;
    pkt->type = (uint8_t)type;
}

static bool is_critical_event(const gl_espnow_packet_t *pkt)
{
    /* 4 = fall_confirmed, 5 = sos, 6 = ai_fall, 7 = checkin_ok (ESPNOW_PROTOCOL.md section 2).
     * checkin_ok is critical too: if it is lost, the cloud alerts the contacts. */
    return pkt->type == GL_MSG_EVENT && pkt->body.event.event >= 4 && pkt->body.event.event <= 7;
}

static void keep_pending(const gl_espnow_packet_t *pkt)
{
    if (s_pending_queue == NULL) {
        return;
    }
    if (xQueueSend(s_pending_queue, pkt, 0) != pdTRUE) {
        gl_espnow_packet_t oldest;
        xQueueReceive(s_pending_queue, &oldest, 0); /* full: the oldest one goes */
        xQueueSend(s_pending_queue, pkt, 0);
    }
}

static void enqueue_tx(const gl_espnow_packet_t *pkt, TickType_t wait)
{
    if (!s_master_known) {
        /* Nowhere to send it yet. Samples/status are lossy by design (same
         * philosophy as telemetry.c), but a fall/SOS waits for the master. */
        if (is_critical_event(pkt)) {
            keep_pending(pkt);
        }
        return;
    }
    if (xQueueSend(s_tx_queue, pkt, wait) != pdTRUE && is_critical_event(pkt)) {
        keep_pending(pkt);
    }
}

void espnow_link_send_sample(uint32_t seq, const mpu6050_data_t *data, fall_state_t fall_state)
{
    gl_espnow_packet_t pkt;
    fill_header(&pkt, GL_MSG_SAMPLE);
    pkt.body.sample.seq = seq;
    pkt.body.sample.ax = data->accel_x_g;
    pkt.body.sample.ay = data->accel_y_g;
    pkt.body.sample.az = data->accel_z_g;
    pkt.body.sample.gx = data->gyro_x_dps;
    pkt.body.sample.gy = data->gyro_y_dps;
    pkt.body.sample.gz = data->gyro_z_dps;
    pkt.body.sample.temp = data->temp_c;
    pkt.body.sample.fall_state = (uint8_t)fall_state;
    enqueue_tx(&pkt, 0); /* non-blocking; decimated/full-rate samples are lossy by design */
}

void espnow_link_send_event(const fall_event_t *event)
{
    gl_espnow_packet_t pkt;
    fill_header(&pkt, GL_MSG_EVENT);
    pkt.body.event.event = (uint8_t)event->type;
    pkt.body.event.state_after = (uint8_t)event->state_after;
    pkt.body.event.ts_ms = event->ts_ms;
    pkt.body.event.svm_g = event->svm_g;
    pkt.body.event.peak_impact_svm_g = event->peak_impact_svm_g;
    pkt.body.event.peak_gyro_dps = event->peak_gyro_dps;
    pkt.body.event.tilt_change_deg = event->tilt_change_deg;
    enqueue_tx(&pkt, pdMS_TO_TICKS(20)); /* events are rare and matter, same as telemetry_send_event() */
}

void espnow_link_send_status(bool active)
{
    s_last_active = active;

    gl_espnow_packet_t pkt;
    fill_header(&pkt, GL_MSG_STATUS);
    pkt.body.status.active = active ? 1 : 0;
    enqueue_tx(&pkt, pdMS_TO_TICKS(20));
}

void espnow_link_send_activity(const gl_activity_t *batch)
{
    gl_espnow_packet_t pkt;
    fill_header(&pkt, GL_MSG_ACTIVITY);
    pkt.body.activity = *batch;
    enqueue_tx(&pkt, pdMS_TO_TICKS(20)); /* one every 15 min; lost if there's no master (seq shows the gap) */
}

bool espnow_link_send_window_frag(const gl_window_frag_t *frag)
{
    if (!s_master_known || !s_tx_queue) {
        return false;
    }
    gl_espnow_packet_t pkt;
    fill_header(&pkt, GL_MSG_WINDOW_FRAG);
    pkt.body.window_frag = *frag;
    return xQueueSend(s_tx_queue, &pkt, 0) == pdTRUE;
}

bool espnow_link_poll_command(gl_espnow_packet_t *cmd_out)
{
    if (!s_rx_queue) {
        return false;
    }
    return xQueueReceive(s_rx_queue, cmd_out, 0) == pdTRUE;
}

bool espnow_link_is_paired(void)
{
    return s_master_known;
}

static void recv_cb(const esp_now_recv_info_t *info, const uint8_t *data, int len)
{
    /* Checks magic, version, type and that len matches that type's real size. */
    if (info == NULL || !gl_packet_is_valid(data, len)) {
        return; /* not one of ours, or an incompatible version -- ignore */
    }
    const gl_espnow_packet_t *pkt = (const gl_espnow_packet_t *)data;

    if (pkt->type == GL_MSG_ACK) {
        /* Verified in link_task (HMAC, nonce): keep the WiFi task short. */
        ack_item_t item;
        memcpy(item.mac, info->src_addr, ESP_NOW_ETH_ALEN);
        memcpy(&item.ack, &pkt->body.ack, sizeof(item.ack));
        xQueueSend(s_ack_queue, &item, 0);
        return;
    }
    if (pkt->type != GL_MSG_CMD) {
        return; /* the slave only expects ACKs and commands inbound */
    }
    /* v3: commands are accepted only from the master learned through a
     * verified ACK (and, with encryption on, they arrive CCMP-encrypted). */
    if (!s_master_known || memcmp(info->src_addr, s_master_mac, ESP_NOW_ETH_ALEN) != 0) {
        return;
    }
    s_heard_ms = now_ms();
    s_heard = true;

    gl_espnow_packet_t copy;
    memset(&copy, 0, sizeof(copy));
    memcpy(&copy, data, (size_t)len); /* only len bytes are on the wire */
    if (xQueueSend(s_rx_queue, &copy, 0) != pdTRUE) {
        ESP_LOGW(TAG, "command queue full, dropped one");
    }
}

static void send_cb(const esp_now_send_info_t *tx_info, esp_now_send_status_t status)
{
    (void)tx_info;
    bool ok = (status == ESP_NOW_SEND_SUCCESS);
    if (ok) {
        s_fail_streak = 0;
    } else if (s_master_known) {
        s_fail_streak = s_fail_streak + 1;
    }
    if (s_waiting_status && s_link_task != NULL) {
        s_last_send_ok = ok;
        xTaskNotifyGive(s_link_task);
    }
}

static esp_err_t send_raw(const uint8_t *mac, const gl_espnow_packet_t *pkt)
{
    esp_err_t err = ESP_FAIL;
    for (int attempt = 0; attempt < ESPNOW_SEND_RETRIES; attempt++) {
        err = esp_now_send(mac, (const uint8_t *)pkt, gl_packet_size(pkt->type)); /* v2+: real size */
        if (err != ESP_ERR_ESPNOW_NO_MEM) {
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(2)); /* let the driver drain its buffer */
    }
    return err;
}

/* Sends and waits for the MAC-level ack (send_cb). Only for rare packets. */
static bool send_confirmed(const gl_espnow_packet_t *pkt)
{
    vTaskDelay(pdMS_TO_TICKS(5));  /* let callbacks of earlier sends arrive first */
    ulTaskNotifyTake(pdTRUE, 0);   /* and forget them */
    s_waiting_status = true;
    bool ok = false;
    if (send_raw(s_master_mac, pkt) == ESP_OK &&
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(CRITICAL_STATUS_WAIT_MS)) > 0) {
        ok = s_last_send_ok;
    }
    s_waiting_status = false;
    return ok;
}

static void send_to_master(const gl_espnow_packet_t *pkt)
{
    if (!is_critical_event(pkt)) {
        esp_err_t err = send_raw(s_master_mac, pkt);
        if (err != ESP_OK) {
            ESP_LOGD(TAG, "esp_now_send to master failed: %s", esp_err_to_name(err));
        }
        return;
    }
    for (int i = 0; i < CRITICAL_SEND_ATTEMPTS; i++) {
        if (send_confirmed(pkt)) {
            return;
        }
    }
    ESP_LOGW(TAG, "critical event not acked by the master, kept for the next pairing");
    keep_pending(pkt);
}

static void set_radio_channel(uint8_t ch)
{
    if (ch == s_radio_channel) {
        return;
    }
    esp_err_t err = esp_wifi_set_channel(ch, WIFI_SECOND_CHAN_NONE);
    if (err == ESP_OK) {
        s_radio_channel = ch;
    } else {
        ESP_LOGW(TAG, "esp_wifi_set_channel(%u) failed: %s", ch, esp_err_to_name(err));
    }
}

static void broadcast_announce(void)
{
    gl_espnow_packet_t announce;
    fill_header(&announce, GL_MSG_ANNOUNCE);
    announce.body.announce.active = s_last_active ? 1 : 0;
    announce.body.announce.debug_mode = 0; /* can only be set by a master we don't have yet */
    announce.body.announce.channel = s_radio_channel;
    announce.body.announce.nonce = s_nonce;
    esp_err_t err = esp_now_send(s_broadcast_mac, (const uint8_t *)&announce, gl_packet_size(announce.type));
    if (err != ESP_OK) {
        ESP_LOGD(TAG, "broadcast ANNOUNCE failed: %s", esp_err_to_name(err));
    }
}

static bool ack_tag_ok(const uint8_t master_mac[ESP_NOW_ETH_ALEN], const gl_ack_t *ack)
{
    uint8_t input[GL_ACK_TAG_INPUT_LEN];
    uint8_t mac[GL_SHA256_LEN];
    gl_ack_tag_input(input, master_mac, s_own_mac, ack->channel, ack->flags, ack->nonce);
    gl_hmac_sha256(s_lmk, sizeof(s_lmk), input, sizeof(input), mac);
    uint8_t diff = 0;
    for (size_t i = 0; i < GL_ACK_TAG_LEN; i++) {
        diff |= (uint8_t)(mac[i] ^ ack->tag[i]); /* constant time */
    }
    return diff == 0;
}

static void save_last_channel(uint8_t ch)
{
    nvs_handle_t h;
    if (nvs_open(NVS_NAMESPACE, NVS_READWRITE, &h) != ESP_OK) {
        return;
    }
    uint8_t old = 0;
    if (nvs_get_u8(h, NVS_KEY_LAST_CH, &old) != ESP_OK || old != ch) {
        nvs_set_u8(h, NVS_KEY_LAST_CH, ch);
        nvs_commit(h);
    }
    nvs_close(h);
}

static void handle_ack(const ack_item_t *item)
{
    const gl_ack_t *ack = &item->ack;
    if (memcmp(ack->pendant_mac, s_own_mac, ESP_NOW_ETH_ALEN) != 0 || ack->nonce != s_nonce) {
        return; /* for another pendant, or an answer to an older search */
    }
    bool master_encrypts = (ack->flags & GL_ACK_FLAG_ENCRYPTED) != 0;
    if (master_encrypts != s_encrypt) {
        ESP_LOGW(TAG, "ACK ignored: the master %s ESP-NOW encryption and this pendant %s (check the keys)",
                 master_encrypts ? "uses" : "doesn't use", s_encrypt ? "does" : "doesn't");
        return;
    }
    if (s_encrypt && !ack_tag_ok(item->mac, ack)) {
        ESP_LOGW(TAG, "ACK ignored: bad tag (different LMK, or a forged ACK)");
        return;
    }

    bool new_master = !s_master_known || memcmp(item->mac, s_master_mac, ESP_NOW_ETH_ALEN) != 0;
    if (new_master) {
        if (s_master_known && esp_now_is_peer_exist(s_master_mac)) {
            esp_now_del_peer(s_master_mac);
        }
        if (!esp_now_is_peer_exist(item->mac)) {
            esp_now_peer_info_t peer = { 0 };
            memcpy(peer.peer_addr, item->mac, ESP_NOW_ETH_ALEN);
            peer.channel = 0; /* whatever channel the radio is on */
            peer.ifidx = WIFI_IF_STA;
            peer.encrypt = s_encrypt;
            if (s_encrypt) {
                memcpy(peer.lmk, s_lmk, ESP_NOW_KEY_LEN);
            }
            esp_err_t err = esp_now_add_peer(&peer);
            if (err != ESP_OK) {
                ESP_LOGW(TAG, "esp_now_add_peer failed: %s", esp_err_to_name(err));
                return;
            }
        }
        memcpy(s_master_mac, item->mac, ESP_NOW_ETH_ALEN);
    }

    bool was_locked = (s_scan.state == GL_SCAN_LOCKED);
    if (gl_chan_scan_on_ack(&s_scan, ack->channel, now_ms())) {
        set_radio_channel(s_scan.channel);
    }
    s_fail_streak = 0;
    s_master_known = true;
    if (!was_locked || new_master) {
        ESP_LOGI(TAG, "paired with master " MACSTR " on channel %u%s", MAC2STR(item->mac), s_scan.channel,
                 s_encrypt ? " (encrypted)" : " (NOT encrypted)");
        save_last_channel(s_scan.channel);
    }
}

static void link_task(void *arg)
{
    (void)arg;
    gl_espnow_packet_t pkt;
    ack_item_t ack;
    while (1) {
        while (xQueueReceive(s_ack_queue, &ack, 0) == pdTRUE) {
            handle_ack(&ack);
        }
        if (s_heard) {
            s_heard = false;
            gl_chan_scan_on_heard(&s_scan, s_heard_ms);
        }
        uint32_t now = now_ms();
        if (s_master_known && s_fail_streak >= LINK_FAIL_STREAK_LOST) {
            /* The master stopped acking our unicasts: don't wait for the
             * heartbeat timeout, make the next tick declare the link lost. */
            s_fail_streak = 0;
            s_scan.last_heard_ms = now - GL_LINK_TIMEOUT_MS - 1u;
        }
        switch (gl_chan_scan_tick(&s_scan, now)) {
        case GL_SCAN_ACT_LOST:
            s_master_known = false;
            s_nonce = esp_random();
            ESP_LOGW(TAG, "master lost, searching from channel %u", s_scan.channel);
            break;
        case GL_SCAN_ACT_ANNOUNCE:
            set_radio_channel(s_scan.channel);
            broadcast_announce();
            break;
        case GL_SCAN_ACT_NONE:
            break;
        }

        if (s_master_known && xQueueReceive(s_pending_queue, &pkt, 0) == pdTRUE) {
            send_to_master(&pkt); /* a fall/SOS that waited for a master */
            continue;
        }
        if (xQueueReceive(s_tx_queue, &pkt, pdMS_TO_TICKS(LINK_TICK_MS)) == pdTRUE) {
            if (!s_master_known) {
                if (is_critical_event(&pkt)) {
                    keep_pending(&pkt);
                }
                continue; /* master lost between enqueue and send */
            }
            send_to_master(&pkt);
        }
    }
}

/* NVS ("nicecatch": espnow_pmk / espnow_lmk, 32 hex chars) overrides Kconfig. */
static bool load_key(nvs_handle_t h, bool have_nvs, const char *nvs_key, const char *kconfig_hex,
                     uint8_t out[ESP_NOW_KEY_LEN])
{
    char hex[2 * ESP_NOW_KEY_LEN + 1] = { 0 };
    size_t len = sizeof(hex);
    if (have_nvs && nvs_get_str(h, nvs_key, hex, &len) == ESP_OK && hex[0] != '\0') {
        if (gl_hex_decode(hex, out, ESP_NOW_KEY_LEN)) {
            return true;
        }
        ESP_LOGE(TAG, "NVS %s is not 32 hex chars, ignored", nvs_key);
    }
    if (kconfig_hex[0] != '\0') {
        if (gl_hex_decode(kconfig_hex, out, ESP_NOW_KEY_LEN)) {
            return true;
        }
        ESP_LOGE(TAG, "Kconfig key for %s is not 32 hex chars, ignored", nvs_key);
    }
    return false;
}

static uint8_t load_settings(void)
{
    nvs_handle_t h;
    bool have_nvs = nvs_open(NVS_NAMESPACE, NVS_READONLY, &h) == ESP_OK;
    bool pmk = load_key(h, have_nvs, "espnow_pmk", CONFIG_NICECATCH_ESPNOW_PMK, s_pmk);
    bool lmk = load_key(h, have_nvs, "espnow_lmk", CONFIG_NICECATCH_ESPNOW_LMK, s_lmk);
    uint8_t ch = CONFIG_NICECATCH_ESPNOW_CHANNEL;
    if (have_nvs) {
        uint8_t saved = 0;
        if (nvs_get_u8(h, NVS_KEY_LAST_CH, &saved) == ESP_OK) {
            ch = saved; /* where the master was last time: usually found at once */
        }
        nvs_close(h);
    }
    s_encrypt = pmk && lmk;
    if (!s_encrypt) {
        ESP_LOGW(TAG, "ESP-NOW encryption OFF (no PMK+LMK provisioned, see ESPNOW_PROTOCOL.md section 6)");
    }
    return ch;
}

static esp_err_t wifi_bring_up(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_RETURN_ON_ERROR(nvs_flash_erase(), TAG, "nvs_flash_erase failed");
        err = nvs_flash_init();
    }
    if (err != ESP_OK) {
        return err;
    }

    ESP_RETURN_ON_ERROR(esp_netif_init(), TAG, "esp_netif_init failed");
    ESP_RETURN_ON_ERROR(esp_event_loop_create_default(), TAG, "esp_event_loop_create_default failed");

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_RETURN_ON_ERROR(esp_wifi_init(&cfg), TAG, "esp_wifi_init failed");
    ESP_RETURN_ON_ERROR(esp_wifi_set_mode(WIFI_MODE_STA), TAG, "esp_wifi_set_mode failed");
    ESP_RETURN_ON_ERROR(esp_wifi_start(), TAG, "esp_wifi_start failed");
    /* Station mode, never esp_wifi_connect()'d: no AP association, so the
     * pendant is free to hop channels while it searches for the master. */
    return esp_wifi_get_mac(WIFI_IF_STA, s_own_mac);
}

esp_err_t espnow_link_init(void)
{
    ESP_RETURN_ON_ERROR(wifi_bring_up(), TAG, "wifi_bring_up failed");
    uint8_t start_channel = load_settings();

    /* Queues first: recv_cb may fire as soon as it's registered. */
    s_tx_queue = xQueueCreate(ESPNOW_TX_QUEUE_DEPTH, sizeof(gl_espnow_packet_t));
    s_rx_queue = xQueueCreate(ESPNOW_RX_QUEUE_DEPTH, sizeof(gl_espnow_packet_t));
    s_ack_queue = xQueueCreate(ESPNOW_ACK_QUEUE_DEPTH, sizeof(ack_item_t));
    s_pending_queue = xQueueCreate(ESPNOW_PENDING_DEPTH, sizeof(gl_espnow_packet_t));
    if (!s_tx_queue || !s_rx_queue || !s_ack_queue || !s_pending_queue) {
        return ESP_ERR_NO_MEM;
    }

    ESP_RETURN_ON_ERROR(esp_now_init(), TAG, "esp_now_init failed");
    if (s_encrypt) {
        ESP_RETURN_ON_ERROR(esp_now_set_pmk(s_pmk), TAG, "esp_now_set_pmk failed");
    }
    ESP_RETURN_ON_ERROR(esp_now_register_send_cb(send_cb), TAG, "esp_now_register_send_cb failed");
    ESP_RETURN_ON_ERROR(esp_now_register_recv_cb(recv_cb), TAG, "esp_now_register_recv_cb failed");

    esp_now_peer_info_t broadcast_peer = { 0 };
    memcpy(broadcast_peer.peer_addr, s_broadcast_mac, ESP_NOW_ETH_ALEN);
    broadcast_peer.channel = 0; /* current channel: it changes while searching */
    broadcast_peer.ifidx = WIFI_IF_STA;
    broadcast_peer.encrypt = false; /* broadcast can't be encrypted */
    ESP_RETURN_ON_ERROR(esp_now_add_peer(&broadcast_peer), TAG, "esp_now_add_peer(broadcast) failed");

    s_nonce = esp_random();
    s_radio_channel = 0; /* unknown: forces the first esp_wifi_set_channel() */
    gl_chan_scan_init(&s_scan, start_channel, CONFIG_NICECATCH_ESPNOW_MAX_CHANNEL, now_ms());

    BaseType_t created = xTaskCreate(link_task, "espnow_link", 4096, NULL, tskIDLE_PRIORITY + 1, &s_link_task);
    return (created == pdPASS) ? ESP_OK : ESP_FAIL;
}

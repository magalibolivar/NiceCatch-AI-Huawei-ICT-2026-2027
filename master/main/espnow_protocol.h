/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * NiceCatch ESP-NOW wire format. This header is the contract between the
 * pendant (pulsera/, the ESP-NOW "slave") and the master (master/) -- keep it
 * self-contained (no dependency on other headers of either project): the
 * copy in master/main/ must stay byte-identical to pulsera/main/. Full
 * protocol writeup, including the discovery sequence and what each
 * message/command means, lives in pulsera/ESPNOW_PROTOCOL.md.
 *
 * Both ends of this link are assumed to be ESP32 running ESP-IDF with the
 * same struct packing (#pragma pack(1) below) and the same (little-endian)
 * byte order -- the packet is sent as a raw memory image, not serialized
 * field-by-field. Don't reuse this header for a link to non-ESP32 hardware
 * without adding real (de)serialization.
 */
#pragma once
/* Classic guard too: the pendant and master copies of this file are
 * different paths, and #pragma once alone treats them as different headers. */
#ifndef GL_ESPNOW_PROTOCOL_H
#define GL_ESPNOW_PROTOCOL_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define GL_ESPNOW_MAGIC   0x474Cu /* "GL" */
#define GL_ESPNOW_VERSION 3u /* v2: variable-length packets + GL_MSG_WINDOW_FRAG.
                                  v3: channel discovery (ANNOUNCE nonce/channel +
                                  GL_MSG_ACK) and PMK/LMK-encrypted unicast.
                                  Versions don't interoperate: reflash both ends. */

typedef enum {
    GL_MSG_ANNOUNCE = 0, /* slave -> broadcast: "I exist, here's my current state" */
    GL_MSG_SAMPLE,       /* slave -> master: one sensor sample */
    GL_MSG_EVENT,        /* slave -> master: a fall_detector phase transition */
    GL_MSG_STATUS,       /* slave -> master: active/inactive toggled */
    GL_MSG_CMD,          /* master -> slave: a command */
    GL_MSG_WINDOW_FRAG,  /* slave -> master: one fragment of a signal window (v2) */
    GL_MSG_ACK,          /* master -> slave: answer to ANNOUNCE (broadcast) and heartbeat (unicast) (v3) */
    GL_MSG_MODEL_BEGIN,  /* master -> slave: a signed model package is coming (model_tx.h / model_rx.h) */
    GL_MSG_MODEL_CHUNK,  /* master -> slave: one piece of it */
    GL_MSG_MODEL_END,    /* master -> slave: all sent, verify it */
    GL_MSG_MODEL_ACK,    /* slave -> master: next offset expected, or the verification result */
    GL_MSG_ACTIVITY,     /* slave -> master: 15 per-minute activity summaries (activity_summary.h) */
} gl_msg_type_t;

/*
 * Activity summaries (appended type, v3 kept: an older master drops it as unknown). The pendant
 * closes one gl_activity_min_t per minute (activity_summary.h) and sends them 15 at a time, i.e.
 * one packet every 15 min. Not critical: lost if there is no master at that moment (the cloud sees
 * the gap in seq). The master stamps its own clock (rx_unix) on the line it forwards.
 */
#define GL_ACTIVITY_MAX_MIN 15u
#define GL_ACTIVITY_FLAG_UP_LEARNED 0x01u /* "up" reference learned while walking */

typedef enum {
    GL_POSTURE_UPRIGHT = 0,
    GL_POSTURE_RECLINED,
    GL_POSTURE_LYING,
    GL_POSTURE_NONE, /* no samples that minute (paused, sensor error) */
} gl_posture_t;

/*
 * Model update (appended types: a pendant without them drops them as unknown, so v3 is kept).
 * Unicast and encrypted like everything after pairing; the package itself is ECDSA-signed and the
 * pendant verifies it (pulsera/MODELO_FIRMADO.md), so the radio and the master are not trusted.
 */
#define GL_MODEL_CHUNK_MAX 200u

typedef enum {
    GL_MODEL_ACK_NEXT = 0,    /* next_offset = what to send next */
    GL_MODEL_ACK_INSTALLED,   /* END: verified, written to the free slot and in use */
    GL_MODEL_ACK_REFUSED,     /* BEGIN: too big, or version not newer than the minimum (anti-rollback) */
    GL_MODEL_ACK_BAD_HASH,    /* END: bytes received != sha256 announced */
    GL_MODEL_ACK_BAD_PACKAGE, /* END: signature / format / values rejected (pkg_result says which) */
    GL_MODEL_ACK_FLASH_ERROR, /* END: valid, but writing the slot failed (the model in use is untouched) */
} gl_model_ack_t;

/*
 * Signal window (v2). Every time the fall detector resolves an impact
 * (IMPACT_CONFIRM -> FALL_CONFIRMED or FALSE_ALARM_NOT_STILL), the pendant
 * sends the raw signal around that impact so the master/cloud can run the
 * fall-classification model on it. 1.5 s before + 2.5 s after the impact at
 * 100 Hz = 400 samples x 6 axes as int16 = 4800 bytes, split in 22 fragments.
 * Samples are raw sensor counts: divide by accel_lsb_per_g / (gyro_lsb_per_dps_x10 / 10).
 */
#define GL_WINDOW_PRE_SAMPLES      150u
#define GL_WINDOW_TOTAL_SAMPLES    400u
#define GL_WINDOW_SAMPLES_PER_FRAG 19u
#define GL_WINDOW_FRAG_COUNT \
    ((GL_WINDOW_TOTAL_SAMPLES + GL_WINDOW_SAMPLES_PER_FRAG - 1u) / GL_WINDOW_SAMPLES_PER_FRAG)

typedef enum {
    GL_WINDOW_OUTCOME_FALSE_ALARM = 0, /* the state machine rejected it (false_alarm_not_still) */
    GL_WINDOW_OUTCOME_FALL_CONFIRMED,  /* the state machine confirmed it */
    GL_WINDOW_OUTCOME_AI_TRIGGER,      /* no state-machine impact: the second trigger (ai_trigger.h) sent it
                                          for the AI only; alert only if p >= 0.9 */
} gl_window_outcome_t;

typedef enum {
    GL_CMD_SET_ACTIVE = 0,  /* body.cmd.bool_arg: 1 = arm detection, 0 = pause it */
    GL_CMD_SET_DEBUG_MODE,  /* body.cmd.bool_arg: 1 = stream every sample, 0 = decimated */
    GL_CMD_RESET_ALERT,     /* no argument: clear a latched FALL_CONFIRMED */
} gl_cmd_type_t;

/*
 * fall_state (gl_sample_t.fall_state, gl_event_t.state_after) mirrors
 * fall_state_t in main/fall_detector.h byte-for-byte -- duplicated here
 * (not #included) to keep this header portable:
 *   0=warmup  1=idle  2=free_fall  3=impact_confirm  4=fall_confirmed
 *
 * event (gl_event_t.event) mirrors fall_event_type_t the same way:
 *   0=free_fall_suspected  1=impact_detected  2=false_alarm_freefall_timeout
 *   3=false_alarm_not_still  4=fall_confirmed  5=sos (SOS button; repeated
 *   3 times with the same ts_ms -- deduplicate by it)  6=ai_fall (the
 *   on-pendant model saw a fall in an impact the state machine rejected;
 *   same fields and ts_ms as that false_alarm_not_still, latches like 4)
 *   7=checkin_ok (wearer check-in, checkin.h: the AI saw a doubtful fall, the
 *   pendant beeped and the wearer pressed "I'm OK"; same ts_ms as that
 *   false_alarm_not_still; nothing latched)
 */

#pragma pack(push, 1)

typedef struct {
    uint8_t active;      /* 0/1 */
    uint8_t debug_mode;  /* 0/1 */
    uint8_t channel;     /* v3: WiFi channel this ANNOUNCE was sent on */
    uint32_t nonce;      /* v3: random, new on every search; GL_MSG_ACK echoes it */
} gl_announce_t;

typedef struct {
    uint32_t seq;
    float ax, ay, az;    /* g */
    float gx, gy, gz;    /* deg/s */
    float temp;          /* C */
    uint8_t fall_state;
} gl_sample_t;

typedef struct {
    uint8_t event;
    uint8_t state_after;
    uint32_t ts_ms;
    float svm_g;
    float peak_impact_svm_g;
    float peak_gyro_dps;
    float tilt_change_deg;
} gl_event_t;

typedef struct {
    uint8_t active; /* 0/1 */
} gl_status_t;

typedef struct {
    uint8_t cmd;      /* gl_cmd_type_t */
    uint8_t bool_arg; /* meaning depends on cmd, see gl_cmd_type_t above */
} gl_cmd_t;

typedef struct {
    uint16_t window_id;            /* increments per window; all fragments of one window share it */
    uint32_t impact_ts_ms;         /* pendant uptime at the impact sample */
    uint16_t total_samples;        /* samples in the whole window (<= GL_WINDOW_TOTAL_SAMPLES) */
    uint16_t pre_samples;          /* index of the impact sample inside the window */
    uint16_t first_sample;         /* index (inside the window) of samples[0] of this fragment */
    uint8_t sample_count;          /* valid rows in samples[] (<= GL_WINDOW_SAMPLES_PER_FRAG) */
    uint8_t outcome;               /* gl_window_outcome_t */
    uint16_t accel_lsb_per_g;      /* 4096 at +/-8 g */
    uint16_t gyro_lsb_per_dps_x10; /* 655 at +/-500 dps (65.5 LSB per deg/s) */
    int16_t samples[GL_WINDOW_SAMPLES_PER_FRAG][6]; /* ax, ay, az, gx, gy, gz (raw counts) */
} gl_window_frag_t;

/*
 * v3 discovery. The master's channel is not fixed any more: when it joins
 * the home router (to publish to the cloud over WiFi) the router decides it.
 * So the pendant searches: it broadcasts ANNOUNCE on one channel, waits
 * GL_SCAN_DWELL_MS for a GL_MSG_ACK, moves to the next channel (1..13).
 * The master answers every ANNOUNCE with a broadcast ACK addressed to that
 * pendant (pendant_mac) and then sends a unicast ACK every GL_HEARTBEAT_MS.
 * The pendant stays on the channel while it hears the master (ACK or CMD);
 * after GL_LINK_TIMEOUT_MS of silence it searches again.
 *
 * ACKs are plaintext (broadcast can't be encrypted, and the pendant can't
 * decrypt before it knows the master), so when ESP-NOW encryption is on
 * they carry tag = first 8 bytes of HMAC-SHA256(LMK, gl_ack_tag_input()):
 * a forged ACK can't hijack the pendant. Everything else after pairing
 * travels unicast and encrypted by ESP-NOW itself (CCMP, PMK + LMK).
 */
#define GL_SCAN_DWELL_MS    200u
#define GL_HEARTBEAT_MS     2000u
#define GL_LINK_TIMEOUT_MS  7000u
#define GL_SCAN_MIN_CHANNEL 1u
#define GL_SCAN_MAX_CHANNEL 13u

#define GL_ACK_FLAG_ENCRYPTED 0x01u /* the master uses PMK/LMK; tag is valid */
#define GL_ACK_TAG_LEN        8u
#define GL_ACK_TAG_INPUT_LEN  24u

typedef struct {
    uint8_t pendant_mac[6]; /* who this ACK is for (it may travel as broadcast) */
    uint8_t channel;        /* the master's current WiFi channel */
    uint8_t flags;          /* GL_ACK_FLAG_* */
    uint32_t nonce;         /* the pendant's ANNOUNCE nonce, echoed */
    uint8_t tag[GL_ACK_TAG_LEN]; /* zeros when not encrypted */
} gl_ack_t;

typedef struct {
    uint32_t version;   /* package version (the N of vN) */
    uint32_t total;     /* package length in bytes */
    uint8_t sha256[32]; /* of the whole package, as IoTDA announced it */
} gl_model_begin_t;

typedef struct {
    uint32_t version;
    uint32_t offset;
    uint8_t len;        /* valid bytes in data[] */
    uint8_t data[GL_MODEL_CHUNK_MAX];
} gl_model_chunk_t;

typedef struct {
    uint32_t version;
} gl_model_end_t;

typedef struct {
    uint32_t version;
    int32_t next_offset; /* GL_MODEL_ACK_NEXT: what to send next */
    uint8_t result;      /* gl_model_ack_t */
    uint8_t pkg_result;  /* mpkg_result_t when result is GL_MODEL_ACK_BAD_PACKAGE */
} gl_model_ack_msg_t;

typedef struct {
    uint16_t activity_mg; /* mean dynamic acceleration, mg */
    uint8_t steps;
    uint8_t still_s;
    uint8_t posture;      /* low nibble: gl_posture_t (dominant); high nibble: get-ups from lying */
    uint8_t lying_s;
    uint8_t std_min_mg;   /* lowest 1 s std of |a|: near the sensor floor for long = probably not worn */
    uint8_t coverage_s;   /* seconds with samples, 0..60 */
} gl_activity_min_t;

typedef struct {
    uint16_t seq;          /* +1 per packet: a gap = lost minutes */
    uint32_t end_uptime_s; /* pendant uptime when the last minute closed */
    uint8_t count;         /* valid entries in min[] (<= GL_ACTIVITY_MAX_MIN), oldest first */
    uint8_t flags;         /* GL_ACTIVITY_FLAG_* */
    gl_activity_min_t min[GL_ACTIVITY_MAX_MIN];
} gl_activity_t;

typedef struct {
    uint16_t magic;   /* GL_ESPNOW_MAGIC -- reject anything else outright */
    uint8_t version;  /* GL_ESPNOW_VERSION */
    uint8_t type;     /* gl_msg_type_t */
    union {
        gl_announce_t announce;
        gl_sample_t sample;
        gl_event_t event;
        gl_status_t status;
        gl_cmd_t cmd;
        gl_window_frag_t window_frag;
        gl_ack_t ack;
        gl_model_begin_t model_begin;
        gl_model_chunk_t model_chunk;
        gl_model_end_t model_end;
        gl_model_ack_msg_t model_ack;
        gl_activity_t activity;
    } body;
} gl_espnow_packet_t;

#pragma pack(pop)

#define GL_PACKET_HEADER_SIZE offsetof(gl_espnow_packet_t, body)

/*
 * v2: packets go on the air with their real size (header + that type's
 * body), not sizeof(gl_espnow_packet_t) -- otherwise every 100 Hz sample
 * would be padded to the size of a window fragment. Senders pass this to
 * esp_now_send(); receivers check len == gl_packet_size(pkt->type).
 * Returns 0 for an unknown type (receivers must drop it).
 */
static inline size_t gl_packet_size(uint8_t type)
{
    switch (type) {
    case GL_MSG_ANNOUNCE:    return GL_PACKET_HEADER_SIZE + sizeof(gl_announce_t);
    case GL_MSG_SAMPLE:      return GL_PACKET_HEADER_SIZE + sizeof(gl_sample_t);
    case GL_MSG_EVENT:       return GL_PACKET_HEADER_SIZE + sizeof(gl_event_t);
    case GL_MSG_STATUS:      return GL_PACKET_HEADER_SIZE + sizeof(gl_status_t);
    case GL_MSG_CMD:         return GL_PACKET_HEADER_SIZE + sizeof(gl_cmd_t);
    case GL_MSG_WINDOW_FRAG: return GL_PACKET_HEADER_SIZE + sizeof(gl_window_frag_t);
    case GL_MSG_ACK:         return GL_PACKET_HEADER_SIZE + sizeof(gl_ack_t);
    case GL_MSG_MODEL_BEGIN: return GL_PACKET_HEADER_SIZE + sizeof(gl_model_begin_t);
    case GL_MSG_MODEL_CHUNK: return GL_PACKET_HEADER_SIZE + sizeof(gl_model_chunk_t);
    case GL_MSG_MODEL_END:   return GL_PACKET_HEADER_SIZE + sizeof(gl_model_end_t);
    case GL_MSG_MODEL_ACK:   return GL_PACKET_HEADER_SIZE + sizeof(gl_model_ack_msg_t);
    case GL_MSG_ACTIVITY:    return GL_PACKET_HEADER_SIZE + sizeof(gl_activity_t);
    default:                 return 0;
    }
}

/* Validates magic, version, type and length in one place for both ends. */
static inline int gl_packet_is_valid(const uint8_t *data, int len)
{
    if (data == NULL || len < (int)GL_PACKET_HEADER_SIZE) {
        return 0;
    }
    const gl_espnow_packet_t *pkt = (const gl_espnow_packet_t *)data;
    if (pkt->magic != GL_ESPNOW_MAGIC || pkt->version != GL_ESPNOW_VERSION) {
        return 0;
    }
    size_t expected = gl_packet_size(pkt->type);
    return expected != 0 && (size_t)len == expected;
}

/*
 * Bytes covered by the ACK tag: "GLACK3" | master MAC | pendant MAC |
 * channel | flags | nonce (little-endian). Both ends build it with this.
 */
static inline void gl_ack_tag_input(uint8_t out[GL_ACK_TAG_INPUT_LEN], const uint8_t master_mac[6],
                                    const uint8_t pendant_mac[6], uint8_t channel, uint8_t flags, uint32_t nonce)
{
    static const uint8_t label[6] = { 'G', 'L', 'A', 'C', 'K', '3' };
    size_t k = 0;
    for (size_t i = 0; i < 6; i++) out[k++] = label[i];
    for (size_t i = 0; i < 6; i++) out[k++] = master_mac[i];
    for (size_t i = 0; i < 6; i++) out[k++] = pendant_mac[i];
    out[k++] = channel;
    out[k++] = flags;
    for (size_t i = 0; i < 4; i++) out[k++] = (uint8_t)(nonce >> (8 * i));
}

/*
 * Pendant-side channel search, hardware-free (tests_host/test_master_chan_scan.c).
 * Call gl_chan_scan_tick() often (every <= 50 ms); on GL_SCAN_ACT_ANNOUNCE
 * switch the radio to s->channel and broadcast an ANNOUNCE; on
 * GL_SCAN_ACT_LOST forget the master (the next tick announces again).
 */
typedef enum { GL_SCAN_SEARCHING = 0, GL_SCAN_LOCKED } gl_scan_state_t;
typedef enum { GL_SCAN_ACT_NONE = 0, GL_SCAN_ACT_ANNOUNCE, GL_SCAN_ACT_LOST } gl_scan_action_t;

typedef struct {
    uint8_t state;        /* gl_scan_state_t */
    uint8_t channel;      /* current channel */
    uint8_t max_channel;  /* highest channel to try (13 for most of the world) */
    uint8_t announce_due; /* announce on the next tick without waiting for the dwell */
    uint32_t dwell_start_ms;
    uint32_t last_heard_ms;
    uint32_t sweeps;      /* full rounds without an ACK, for logs */
} gl_chan_scan_t;

static inline uint8_t gl_chan_scan_clamp(uint8_t ch, uint8_t max_channel)
{
    return (ch < GL_SCAN_MIN_CHANNEL || ch > max_channel) ? (uint8_t)GL_SCAN_MIN_CHANNEL : ch;
}

static inline void gl_chan_scan_init(gl_chan_scan_t *s, uint8_t start_channel, uint8_t max_channel, uint32_t now_ms)
{
    if (max_channel < GL_SCAN_MIN_CHANNEL || max_channel > 14u) {
        max_channel = GL_SCAN_MAX_CHANNEL;
    }
    s->state = GL_SCAN_SEARCHING;
    s->max_channel = max_channel;
    s->channel = gl_chan_scan_clamp(start_channel, max_channel);
    s->announce_due = 1;
    s->dwell_start_ms = now_ms;
    s->last_heard_ms = now_ms;
    s->sweeps = 0;
}

static inline gl_scan_action_t gl_chan_scan_tick(gl_chan_scan_t *s, uint32_t now_ms)
{
    if (s->state == GL_SCAN_LOCKED) {
        if ((uint32_t)(now_ms - s->last_heard_ms) <= GL_LINK_TIMEOUT_MS) {
            return GL_SCAN_ACT_NONE;
        }
        s->state = GL_SCAN_SEARCHING; /* start again from the last good channel */
        s->announce_due = 1;
        s->dwell_start_ms = now_ms;
        return GL_SCAN_ACT_LOST;
    }
    if (s->announce_due) {
        s->announce_due = 0;
        s->dwell_start_ms = now_ms;
        return GL_SCAN_ACT_ANNOUNCE;
    }
    if ((uint32_t)(now_ms - s->dwell_start_ms) < GL_SCAN_DWELL_MS) {
        return GL_SCAN_ACT_NONE;
    }
    s->channel = (uint8_t)(s->channel >= s->max_channel ? GL_SCAN_MIN_CHANNEL : s->channel + 1u);
    if (s->channel == GL_SCAN_MIN_CHANNEL) {
        s->sweeps++;
    }
    s->dwell_start_ms = now_ms;
    return GL_SCAN_ACT_ANNOUNCE;
}

/* A valid ACK arrived (tag already checked). Returns 1 if the radio must
 * move to s->channel (the ACK says the master is on another one). */
static inline int gl_chan_scan_on_ack(gl_chan_scan_t *s, uint8_t ack_channel, uint32_t now_ms)
{
    int moved = 0;
    if (ack_channel >= GL_SCAN_MIN_CHANNEL && ack_channel <= s->max_channel && ack_channel != s->channel) {
        s->channel = ack_channel;
        moved = 1;
    }
    s->state = GL_SCAN_LOCKED;
    s->announce_due = 0;
    s->last_heard_ms = now_ms;
    s->sweeps = 0;
    return moved;
}

/* Any other valid packet from the known master (a CMD) also keeps the link. */
static inline void gl_chan_scan_on_heard(gl_chan_scan_t *s, uint32_t now_ms)
{
    if (s->state == GL_SCAN_LOCKED) {
        s->last_heard_ms = now_ms;
    }
}

/* ESP-NOW v1 caps a payload at 250 bytes (ESP_NOW_MAX_DATA_LEN). */
#ifdef __cplusplus
static_assert(sizeof(gl_espnow_packet_t) <= 250, "ESP-NOW payload is limited to 250 bytes");
#else
_Static_assert(sizeof(gl_espnow_packet_t) <= 250, "ESP-NOW payload is limited to 250 bytes");
#endif

#ifdef __cplusplus
}
#endif

#endif /* GL_ESPNOW_PROTOCOL_H */

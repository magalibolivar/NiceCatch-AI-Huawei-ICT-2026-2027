/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Bounded store-and-forward queue for the IoTDA uplink, hardware-free
 * (tests_host/test_master_queue.c). Two rings with static storage:
 *   - critical: small messages (fall_confirmed / ai_fall / sos / checkin_ok events);
 *   - bulk: signal windows (~6.6 KB each).
 * Critical messages always go out first. When a ring is full the oldest
 * message of that ring is dropped (and counted).
 *
 * Delivery is confirmed by the MQTT PUBACK: glq_next() hands out one message
 * at a time, glq_mark_sent() records the MQTT msg_id, glq_on_ack() removes
 * it. A disconnect (glq_on_disconnect) or GLQ_INFLIGHT_TIMEOUT_MS without
 * PUBACK makes it eligible again: at-least-once, the cloud deduplicates
 * (sos by ts_ms, falls by incident key).
 *
 * Not thread-safe: the caller holds a mutex.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#ifndef GLQ_CRIT_SLOTS
#define GLQ_CRIT_SLOTS 16u
#endif
#ifndef GLQ_CRIT_MAX_LEN
#define GLQ_CRIT_MAX_LEN 384u
#endif
#ifndef GLQ_BULK_SLOTS
#define GLQ_BULK_SLOTS 3u
#endif
#ifndef GLQ_BULK_MAX_LEN
#define GLQ_BULK_MAX_LEN 7168u
#endif
#define GLQ_INFLIGHT_TIMEOUT_MS 10000u

typedef enum { GLQ_CRITICAL = 0, GLQ_BULK = 1 } glq_class_t;

typedef struct {
    uint16_t len;
    char data[GLQ_CRIT_MAX_LEN];
} glq_crit_slot_t;

typedef struct {
    uint16_t len;
    char data[GLQ_BULK_MAX_LEN];
} glq_bulk_slot_t;

typedef struct {
    glq_crit_slot_t crit[GLQ_CRIT_SLOTS];
    glq_bulk_slot_t bulk[GLQ_BULK_SLOTS];
    uint8_t crit_head, crit_count;
    uint8_t bulk_head, bulk_count;
    /* the message handed out by glq_next(), waiting for its PUBACK */
    bool inflight;
    glq_class_t inflight_cls;
    int inflight_msg_id;
    uint32_t inflight_since_ms;
    bool inflight_sent;
    uint32_t dropped_crit, dropped_bulk, too_big;
} glq_t;

void glq_init(glq_t *q);

/* Copies payload into the queue. false if it's larger than the slot of its
 * class (counted in too_big); a full ring drops its oldest instead. */
bool glq_push(glq_t *q, glq_class_t cls, const char *payload, size_t len);

/* Next message to publish (critical first), or NULL if there's none or one
 * is still waiting for its PUBACK (and hasn't timed out). The pointer stays
 * valid until the next glq_push/glq_on_ack. */
const char *glq_next(glq_t *q, uint32_t now_ms, size_t *len_out);

/* The message returned by the last glq_next() was handed to MQTT with this
 * msg_id. A msg_id < 0 means publish failed: it'll be returned again. */
void glq_mark_sent(glq_t *q, int msg_id, uint32_t now_ms);

/* PUBACK for msg_id: removes the in-flight message if it matches. */
bool glq_on_ack(glq_t *q, int msg_id);

/* Connection lost: the in-flight message goes back to pending. */
void glq_on_disconnect(glq_t *q);

size_t glq_count(const glq_t *q, glq_class_t cls);

#ifdef __cplusplus
}
#endif

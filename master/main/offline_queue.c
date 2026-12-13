/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See offline_queue.h.
 */
#include "offline_queue.h"

#include <string.h>

void glq_init(glq_t *q)
{
    memset(q, 0, sizeof(*q));
}

static void drop_head(glq_t *q, glq_class_t cls)
{
    if (q->inflight && q->inflight_cls == cls) {
        q->inflight = false; /* its PUBACK, if it ever comes, no longer matches */
    }
    if (cls == GLQ_CRITICAL) {
        q->crit_head = (uint8_t)((q->crit_head + 1u) % GLQ_CRIT_SLOTS);
        q->crit_count--;
    } else {
        q->bulk_head = (uint8_t)((q->bulk_head + 1u) % GLQ_BULK_SLOTS);
        q->bulk_count--;
    }
}

bool glq_push(glq_t *q, glq_class_t cls, const char *payload, size_t len)
{
    if (cls == GLQ_CRITICAL) {
        if (len > GLQ_CRIT_MAX_LEN) {
            q->too_big++;
            return false;
        }
        if (q->crit_count == GLQ_CRIT_SLOTS) {
            drop_head(q, GLQ_CRITICAL);
            q->dropped_crit++;
        }
        glq_crit_slot_t *s = &q->crit[(q->crit_head + q->crit_count) % GLQ_CRIT_SLOTS];
        memcpy(s->data, payload, len);
        s->len = (uint16_t)len;
        q->crit_count++;
        return true;
    }
    if (len > GLQ_BULK_MAX_LEN) {
        q->too_big++;
        return false;
    }
    if (q->bulk_count == GLQ_BULK_SLOTS) {
        drop_head(q, GLQ_BULK);
        q->dropped_bulk++;
    }
    glq_bulk_slot_t *s = &q->bulk[(q->bulk_head + q->bulk_count) % GLQ_BULK_SLOTS];
    memcpy(s->data, payload, len);
    s->len = (uint16_t)len;
    q->bulk_count++;
    return true;
}

const char *glq_next(glq_t *q, uint32_t now_ms, size_t *len_out)
{
    if (q->inflight) {
        bool timed_out = q->inflight_sent && (uint32_t)(now_ms - q->inflight_since_ms) >= GLQ_INFLIGHT_TIMEOUT_MS;
        if (!timed_out) {
            return NULL;
        }
        q->inflight = false; /* no PUBACK in time: hand the same one out again */
    }
    if (q->crit_count > 0) {
        const glq_crit_slot_t *s = &q->crit[q->crit_head];
        q->inflight = true;
        q->inflight_cls = GLQ_CRITICAL;
        q->inflight_sent = false;
        q->inflight_msg_id = -1;
        *len_out = s->len;
        return s->data;
    }
    if (q->bulk_count > 0) {
        const glq_bulk_slot_t *s = &q->bulk[q->bulk_head];
        q->inflight = true;
        q->inflight_cls = GLQ_BULK;
        q->inflight_sent = false;
        q->inflight_msg_id = -1;
        *len_out = s->len;
        return s->data;
    }
    return NULL;
}

void glq_mark_sent(glq_t *q, int msg_id, uint32_t now_ms)
{
    if (!q->inflight) {
        return;
    }
    if (msg_id < 0) {
        q->inflight = false; /* publish failed: stays at the head, retried later */
        return;
    }
    q->inflight_msg_id = msg_id;
    q->inflight_since_ms = now_ms;
    q->inflight_sent = true;
}

bool glq_on_ack(glq_t *q, int msg_id)
{
    if (!q->inflight || !q->inflight_sent || q->inflight_msg_id != msg_id) {
        return false;
    }
    drop_head(q, q->inflight_cls);
    return true;
}

void glq_on_disconnect(glq_t *q)
{
    q->inflight = false;
}

size_t glq_count(const glq_t *q, glq_class_t cls)
{
    return cls == GLQ_CRITICAL ? q->crit_count : q->bulk_count;
}

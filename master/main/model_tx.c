/*
 * SPDX-License-Identifier: CC0-1.0
 * Model package sender: see model_tx.h.
 */
#include "model_tx.h"

#include <string.h>

#include "mbedtls/sha256.h"

bool mtx_start(mtx_t *t, const uint8_t *pkg, uint32_t len, uint32_t version, const uint8_t expected_sha[32])
{
    memset(t, 0, sizeof *t);
    uint8_t h[32];
    if (pkg == NULL || len == 0u || mbedtls_sha256(pkg, len, h, 0) != 0 || memcmp(h, expected_sha, 32) != 0) {
        t->state = MTX_FAILED;
        return false;
    }
    t->pkg = pkg;
    t->len = len;
    t->version = version;
    memcpy(t->sha, h, 32);
    t->state = MTX_SEND_BEGIN;
    return true;
}

mtx_state_t mtx_next(const mtx_t *t, uint32_t *offset, uint32_t *len)
{
    if (t->state == MTX_SEND_CHUNK) {
        *offset = t->next;
        uint32_t left = t->len - t->next;
        *len = left < MTX_CHUNK ? left : MTX_CHUNK;
    }
    return t->state;
}

static void tried(mtx_t *t)
{
    if (++t->tries >= MTX_MAX_TRIES) {
        t->state = MTX_FAILED;
    }
}

static void restarted(mtx_t *t)
{
    if (++t->restarts > MTX_MAX_RESTARTS) {
        t->state = MTX_FAILED;
    }
}

/* Counts one exchange; true if the transfer just ran out of exchanges (now FAILED). */
static bool exchanged(mtx_t *t)
{
    if (++t->exchanges > MTX_MAX_EXCHANGES(t->len)) {
        t->state = MTX_FAILED;
        return true;
    }
    return false;
}

void mtx_on_ack(mtx_t *t, int32_t next)
{
    if (t->state == MTX_DONE || t->state == MTX_FAILED || exchanged(t)) {
        return;
    }
    if (next < 0) {
        if (t->state == MTX_SEND_BEGIN) {
            t->state = MTX_FAILED;  /* the pendant refused it (too big, version too old) */
        } else {
            t->state = MTX_SEND_BEGIN;  /* it lost the transfer (rebooted): announce again; it resumes or restarts */
            tried(t);
            if (t->state != MTX_FAILED) {
                restarted(t);
            }
        }
        return;
    }
    if ((uint32_t)next > t->len) {
        tried(t);
        return;
    }
    if ((uint32_t)next > t->next || t->state == MTX_SEND_BEGIN) {
        t->tries = 0;
    } else {
        tried(t);  /* no progress */
    }
    if ((uint32_t)next < t->next) {
        restarted(t);  /* backwards: the pendant rebooted and starts over */
    }
    t->next = (uint32_t)next;
    if (t->state != MTX_FAILED) {
        t->state = t->next == t->len ? MTX_SEND_END : MTX_SEND_CHUNK;
    }
}

void mtx_on_end(mtx_t *t, bool ok)
{
    t->state = ok ? MTX_DONE : MTX_FAILED;
}

void mtx_on_timeout(mtx_t *t)
{
    if (t->state != MTX_DONE && t->state != MTX_FAILED && !exchanged(t)) {
        tried(t);
    }
}

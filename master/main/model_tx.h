/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Sending a signed model package to the pendant over ESP-NOW (master side). The package arrives from
 * IoTDA (OTA, iotda_ota.h) or from the PC; the master does NOT verify the signature (the pendant does,
 * with its own key) but checks the announced sha256 before sending anything.
 *
 * The sender is driven by the pendant's answers (next offset expected), so lost or duplicated packets
 * and a pendant reboot in the middle (it answers 0) are handled the same way: send what it asks for.
 * Hardware-free; tests_host/test_model_ota.c drives it against pulsera/main/model_rx.c.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define MTX_CHUNK 200u
#define MTX_MAX_TRIES 8u  /* answers that don't move "next" forward before giving up */
#define MTX_MAX_RESTARTS 8u /* times the pendant may lose the transfer (next goes back to 0 or it refuses a chunk) */
/* Hard cap on answers + timeouts for one transfer: a pendant that keeps losing its state can't keep the
 * Master busy forever (audit A2, finding 5). Enough for every chunk to need ~6 tries. */
#define MTX_MAX_EXCHANGES(len) (8u * ((len) / MTX_CHUNK + 2u) + 64u)

typedef enum { MTX_SEND_BEGIN, MTX_SEND_CHUNK, MTX_SEND_END, MTX_DONE, MTX_FAILED } mtx_state_t;

typedef struct {
    const uint8_t *pkg;
    uint32_t len, version, next;
    uint8_t sha[32];
    mtx_state_t state;
    uint32_t tries;
    uint32_t restarts;   /* times the pendant lost the transfer */
    uint32_t exchanges;  /* answers + timeouts so far */
} mtx_t;

/** false if sha256(pkg) != expected_sha (download corrupted): nothing will be sent. */
bool mtx_start(mtx_t *t, const uint8_t *pkg, uint32_t len, uint32_t version, const uint8_t expected_sha[32]);
/** What to send now: kind (BEGIN/CHUNK/END), and for CHUNK the offset and length. */
mtx_state_t mtx_next(const mtx_t *t, uint32_t *offset, uint32_t *len);
/** The pendant answered "next offset = next" (or -1 = refused). */
void mtx_on_ack(mtx_t *t, int32_t next);
/** The pendant answered END: ok or not. */
void mtx_on_end(mtx_t *t, bool ok);
/** No answer within the timeout: counts as a try. */
void mtx_on_timeout(mtx_t *t);

#ifdef __cplusplus
}
#endif

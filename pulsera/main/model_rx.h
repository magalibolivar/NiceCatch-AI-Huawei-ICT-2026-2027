/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Receiving a signed model package from the master over ESP-NOW, in chunks (pendant side).
 *
 *   BEGIN(version, total, sha256 of the whole package)
 *       -> next offset expected (0, or where it left off if the same package was already half received)
 *   CHUNK(offset, bytes)  -> next offset expected (a duplicate or out-of-order chunk just repeats it)
 *   END                   -> sha256 of the received bytes == the one announced, then mpkg_verify()
 *
 * Nothing here touches the model in use: the bytes stay in a RAM buffer until END verifies them; only
 * then the caller writes them to the free slot (model_slots.h) and switches edge_ai (mpkg_apply).
 * Hardware-free; tests_host/test_model_ota.c drives it together with master/main/model_tx.c.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "model_update.h"

#ifdef __cplusplus
extern "C" {
#endif

#define MRX_MAX_CHUNK 200u

typedef struct {
    bool active;
    uint32_t version, total, next;
    uint8_t sha[32];
    uint8_t buf[MPKG_LEN];
    /* Last package installed (kept by mrx_init): a repeated BEGIN/END for it, because the Master lost the
     * INSTALLED answer, is answered as installed instead of as an error (audit A2, finding 4). */
    bool has_installed;
    uint32_t installed_version;
    uint8_t installed_sha[32];
} mrx_t;

typedef enum {
    MRX_OK = 0,
    MRX_ERR_SIZE,
    MRX_ERR_STATE,
    MRX_ERR_HASH,
    MRX_ERR_PACKAGE,
    MRX_ALREADY_INSTALLED, /* END repeated for the package just installed: answer INSTALLED, write nothing */
} mrx_status_t;

void mrx_init(mrx_t *m);
/** Returns the next offset expected, or -1 if the package can't be received (too big / version too old). */
int32_t mrx_begin(mrx_t *m, uint32_t version, uint32_t total, const uint8_t sha[32], uint32_t min_version);
/** Returns the next offset expected (-1 if no transfer is active). A chunk of another version (late, from an
 *  earlier transfer) is ignored. */
int32_t mrx_chunk(mrx_t *m, uint32_t version, uint32_t offset, const uint8_t *data, size_t len);
/** Verify the complete package. On MRX_OK, pkg/len point to it (valid until the next mrx_begin); call
 *  mrx_installed() once it is written. MRX_ALREADY_INSTALLED: it was installed before, nothing to write. */
mrx_status_t mrx_end(mrx_t *m, uint32_t version, const uint8_t *pubkey_der, size_t pubkey_len, uint32_t min_version,
                     mpkg_result_t *pkg_result, const uint8_t **pkg, uint32_t *len);
/** Record that the package from the last MRX_OK was written and applied. */
void mrx_installed(mrx_t *m);

#ifdef __cplusplus
}
#endif

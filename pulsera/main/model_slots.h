/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Two-slot storage for signed model packages (model_update.h), so an interrupted update never breaks
 * the model in use:
 *   - partition "ncmodel" = 2 slots of slot_size bytes; slot = [u32 len][package bytes];
 *   - a new package goes to the slot NOT in use: erase, write the bytes, and only then write len
 *     (the commit mark). Power lost before that -> the slot reads as empty (len 0xFFFFFFFF) or fails
 *     verification, and the other slot (or the built-in v1) keeps working;
 *   - at boot, both slots are verified (signature, hash, anti-rollback) and the highest valid version wins.
 *
 * Flash access goes through callbacks: esp_partition_* on the pendant, a RAM array in tests_host/.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "model_update.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    int (*read)(void *ctx, uint32_t off, void *buf, size_t len);   /* 0 = ok */
    int (*erase)(void *ctx, uint32_t off, size_t len);
    int (*write)(void *ctx, uint32_t off, const void *buf, size_t len);
    void *ctx;
    uint32_t slot_size;  /* >= 4 + MPKG_LEN, multiple of the flash sector (4096) */
} mslots_flash_t;

typedef struct {
    int slot;              /* -1 = none valid */
    mpkg_info_t info;
    mpkg_result_t result[2];
} mslots_choice_t;

/** Verify both slots and pick the highest valid version (>= min_version). buf: MPKG_LEN bytes scratch.
 *  weights_out (EDGE_AI_PKG_FLOATS) receives the chosen package's weights. */
mslots_choice_t mslots_select(const mslots_flash_t *f, const uint8_t *pubkey_der, size_t pubkey_len,
                              uint32_t min_version, uint8_t *buf, float *weights_out);

/** Write a package to a slot (erase, data, then the length as commit mark). 0 = ok.
 *  The caller must have verified the package (mpkg_verify) before. */
int mslots_write(const mslots_flash_t *f, int slot, const uint8_t *pkg, uint32_t len);

/** The slot to write next: the one not holding the chosen (in-use) package. */
static inline int mslots_target(int in_use)
{
    return in_use == 0 ? 1 : 0;
}

#ifdef __cplusplus
}
#endif

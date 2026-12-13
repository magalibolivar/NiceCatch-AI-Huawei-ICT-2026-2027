/*
 * SPDX-License-Identifier: CC0-1.0
 * Two-slot storage for signed model packages: see model_slots.h.
 */
#include "model_slots.h"

#include <string.h>

static float s_tmp[EDGE_AI_PKG_FLOATS];

static mpkg_result_t check_slot(const mslots_flash_t *f, int slot, const uint8_t *key, size_t key_len,
                                uint32_t min_version, uint8_t *buf, mpkg_info_t *info, float *w)
{
    uint32_t base = (uint32_t)slot * f->slot_size;
    uint32_t len = 0;
    if (f->read(f->ctx, base, &len, 4) != 0 || len == 0xFFFFFFFFu || len == 0u) {
        return MPKG_ERR_SIZE;  /* empty or never committed */
    }
    if (len > MPKG_LEN || len + 4u > f->slot_size || f->read(f->ctx, base + 4u, buf, len) != 0) {
        return MPKG_ERR_SIZE;
    }
    return mpkg_verify(buf, len, key, key_len, min_version, info, w);
}

mslots_choice_t mslots_select(const mslots_flash_t *f, const uint8_t *pubkey_der, size_t pubkey_len,
                              uint32_t min_version, uint8_t *buf, float *weights_out)
{
    mslots_choice_t c = {.slot = -1, .info = {0, 0}, .result = {MPKG_ERR_SIZE, MPKG_ERR_SIZE}};
    for (int s = 0; s < 2; s++) {
        mpkg_info_t info;
        c.result[s] = check_slot(f, s, pubkey_der, pubkey_len, min_version, buf, &info, s_tmp);
        if (c.result[s] == MPKG_OK && (c.slot < 0 || info.version > c.info.version)) {
            c.slot = s;
            c.info = info;
            memcpy(weights_out, s_tmp, sizeof s_tmp);
        }
    }
    return c;
}

int mslots_write(const mslots_flash_t *f, int slot, const uint8_t *pkg, uint32_t len)
{
    if (slot < 0 || slot > 1 || len == 0u || f->slot_size < 4u || len > f->slot_size - 4u) {
        return -1;
    }
    uint32_t base = (uint32_t)slot * f->slot_size;
    if (f->erase(f->ctx, base, f->slot_size) != 0) {
        return -2;
    }
    if (f->write(f->ctx, base + 4u, pkg, len) != 0) {
        return -3;  /* slot stays uncommitted (len = 0xFFFFFFFF after erase) */
    }
    return f->write(f->ctx, base, &len, 4) == 0 ? 0 : -4;  /* commit mark last */
}

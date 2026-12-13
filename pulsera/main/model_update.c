/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Signed model packages: see model_update.h.
 */
#include "model_update.h"

#include <math.h>
#include <string.h>

#include "mbedtls/md.h"
#include "mbedtls/pk.h"
#include "mbedtls/sha256.h"

static uint16_t rd16(const uint8_t *p)
{
    return (uint16_t)(p[0] | (p[1] << 8));
}

static uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static float rdf(const uint8_t *p)
{
    uint32_t u = rd32(p);
    float f;
    memcpy(&f, &u, sizeof f);
    return f;
}

const char *mpkg_result_name(mpkg_result_t r)
{
    switch (r) {
    case MPKG_OK: return "ok";
    case MPKG_ERR_ARGS: return "args";
    case MPKG_ERR_SIZE: return "size";
    case MPKG_ERR_MAGIC: return "magic";
    case MPKG_ERR_FORMAT: return "format";
    case MPKG_ERR_HASH: return "hash";
    case MPKG_ERR_SIGNATURE: return "signature";
    case MPKG_ERR_ROLLBACK: return "rollback";
    case MPKG_ERR_VALUES: return "values";
    case MPKG_ERR_KEY: return "key";
    }
    return "?";
}

mpkg_result_t mpkg_verify(const uint8_t *pkg, size_t len, const uint8_t *pubkey_der, size_t pubkey_len,
                          uint32_t min_version, mpkg_info_t *info, float *weights_out)
{
    const size_t payload_len = (size_t)EDGE_AI_PKG_FLOATS * 4u;
    if (pkg == NULL || pubkey_der == NULL || weights_out == NULL) {
        return MPKG_ERR_ARGS;
    }
    if (len < MPKG_HEADER_LEN + payload_len + 2u) {
        return MPKG_ERR_SIZE;
    }
    if (memcmp(pkg, "NCM1", 4) != 0) {
        return MPKG_ERR_MAGIC;
    }
    if (rd16(pkg + 4) != MPKG_HEADER_LEN || rd16(pkg + 6) != 1u || rd32(pkg + 12) != EDGE_AI_PKG_FLOATS ||
        rd32(pkg + 16) != payload_len) {
        return MPKG_ERR_FORMAT;
    }
    size_t signed_len = MPKG_HEADER_LEN + payload_len;
    uint16_t sig_len = rd16(pkg + signed_len);
    if (sig_len == 0u || sig_len > MPKG_MAX_SIG_LEN || len != signed_len + 2u + sig_len) {
        return MPKG_ERR_SIZE;
    }
    const uint8_t *payload = pkg + MPKG_HEADER_LEN;

    uint8_t h[32];
    if (mbedtls_sha256(payload, payload_len, h, 0) != 0 || memcmp(h, pkg + 20, 32) != 0) {
        return MPKG_ERR_HASH;
    }

    /* signature over header + payload, with the approval key compiled into the firmware */
    if (mbedtls_sha256(pkg, signed_len, h, 0) != 0) {
        return MPKG_ERR_HASH;
    }
    mbedtls_pk_context pk;
    mbedtls_pk_init(&pk);
    if (mbedtls_pk_parse_public_key(&pk, pubkey_der, pubkey_len) != 0 ||
        !mbedtls_pk_can_do(&pk, MBEDTLS_PK_ECKEY)) {
        mbedtls_pk_free(&pk);
        return MPKG_ERR_KEY;
    }
    int rc = mbedtls_pk_verify(&pk, MBEDTLS_MD_SHA256, h, sizeof h, pkg + signed_len + 2u, sig_len);
    mbedtls_pk_free(&pk);
    if (rc != 0) {
        return MPKG_ERR_SIGNATURE;
    }

    /* only after the signature: anti-rollback and values */
    uint32_t version = rd32(pkg + 8);
    if (version <= 1u || version < min_version) {
        return MPKG_ERR_ROLLBACK;
    }
    for (uint32_t i = 0; i < EDGE_AI_PKG_FLOATS; i++) {
        float v = rdf(payload + 4u * i);
        if (!isfinite(v) || fabsf(v) > MPKG_MAX_ABS || (i >= 4u && i < 8u && v <= 0.0f)) {
            return MPKG_ERR_VALUES;   /* weights_out untouched */
        }
    }
    for (uint32_t i = 0; i < EDGE_AI_PKG_FLOATS; i++) {
        weights_out[i] = rdf(payload + 4u * i);
    }
    if (info) {
        info->version = version;
        info->created_unix = rd32(pkg + 52);
    }
    return MPKG_OK;
}

/* Two buffers: the one in use is never overwritten while a new package is being checked. */
static float s_buf[2][EDGE_AI_PKG_FLOATS];
static edge_ai_weights_t s_view[2];
static int s_active = -1;

mpkg_result_t mpkg_apply(const uint8_t *pkg, size_t len, const uint8_t *pubkey_der, size_t pubkey_len,
                         uint32_t min_version, mpkg_info_t *info)
{
    int slot = s_active == 0 ? 1 : 0;
    mpkg_info_t tmp;
    mpkg_result_t r = mpkg_verify(pkg, len, pubkey_der, pubkey_len, min_version, &tmp, s_buf[slot]);
    if (r != MPKG_OK) {
        return r;
    }
    edge_ai_weights_from_flat(s_buf[slot], &s_view[slot]);
    edge_ai_set_weights(&s_view[slot], tmp.version);
    s_active = slot;
    if (info) {
        *info = tmp;
    }
    return MPKG_OK;
}

/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Signed model packages for the pendant's network (edge_ai.c).
 *
 * A new version trained on Huawei Cloud (ModelArts) only reaches the pendant as a package
 * that a person approved and signed (nube/entrenamiento/aprobar_version.py). The pendant checks,
 * before using a single weight:
 *   - format and sizes (it must be exactly this network: EDGE_AI_PKG_FLOATS floats),
 *   - SHA-256 of the weights,
 *   - ECDSA P-256 signature over header + weights with the public key compiled into the firmware,
 *   - anti-rollback: version >= the last version it accepted (and > 1, the built-in one),
 *   - every value finite and bounded, normalisation std > 0.
 * Anything wrong -> the package is ignored and the pendant keeps the weights it had (at worst the
 * compiled-in v1). The same package is what a future IoTDA OTA will deliver.
 *
 * Package (little-endian):
 *   header 64 B: "NCM1" | u16 header_len=64 | u16 format=1 | u32 version | u32 n_floats |
 *                u32 payload_len | u8 sha256(payload)[32] | u32 created_unix | 8 B zero
 *   payload:     n_floats float32 in edge_ai_weights_from_flat() order
 *   trailer:     u16 sig_len | DER ECDSA signature (SHA-256 over header+payload)
 *
 * Hardware-free (mbedtls only): builds on a PC; tests_host/test_model_update.c checks it.
 */
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "edge_ai.h"

#ifdef __cplusplus
extern "C" {
#endif

#define MPKG_HEADER_LEN 64u
#define MPKG_MAX_SIG_LEN 80u
#define MPKG_LEN (MPKG_HEADER_LEN + EDGE_AI_PKG_FLOATS * 4u + 2u + MPKG_MAX_SIG_LEN) /* upper bound */
#define MPKG_MAX_ABS 1.0e4f

typedef enum {
    MPKG_OK = 0,
    MPKG_ERR_ARGS,
    MPKG_ERR_SIZE,
    MPKG_ERR_MAGIC,
    MPKG_ERR_FORMAT,
    MPKG_ERR_HASH,
    MPKG_ERR_SIGNATURE,
    MPKG_ERR_ROLLBACK,
    MPKG_ERR_VALUES,
    MPKG_ERR_KEY,
} mpkg_result_t;

typedef struct {
    uint32_t version;
    uint32_t created_unix;
} mpkg_info_t;

/**
 * @brief Verify a package and copy its weights.
 *
 * @param pkg, len       the package bytes.
 * @param pubkey_der, pubkey_len  SubjectPublicKeyInfo (DER) of the approval key.
 * @param min_version    lowest version accepted (anti-rollback); use the last accepted one.
 * @param info           filled on success (may be NULL).
 * @param weights_out    EDGE_AI_PKG_FLOATS floats, written ONLY on success.
 */
mpkg_result_t mpkg_verify(const uint8_t *pkg, size_t len, const uint8_t *pubkey_der, size_t pubkey_len,
                          uint32_t min_version, mpkg_info_t *info, float *weights_out);

/**
 * @brief Verify and, if valid, switch edge_ai to the package's weights (kept in a static buffer).
 * On any error edge_ai keeps the weights it had.
 */
mpkg_result_t mpkg_apply(const uint8_t *pkg, size_t len, const uint8_t *pubkey_der, size_t pubkey_len,
                         uint32_t min_version, mpkg_info_t *info);

const char *mpkg_result_name(mpkg_result_t r);

#ifdef __cplusplus
}
#endif

/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Self-contained SHA-256 / HMAC-SHA256 (FIPS 180-4, RFC 2104) plus hex
 * helpers. Used for the IoTDA MQTT password (master) and for the ESP-NOW
 * discovery ACK tag (master and pendant: pulsera/main/CMakeLists.txt
 * compiles this same file). Plain C, no ESP-IDF/mbedTLS dependency, so the
 * exact code that runs on the board is the one tested on the PC
 * (tests_host/test_master_iotda.c, test_master_iotda_auth.py).
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define GL_SHA256_LEN 32u

typedef struct {
    uint32_t h[8];
    uint64_t total_len;
    uint8_t block[64];
    size_t block_len;
} gl_sha256_ctx_t;

void gl_sha256_init(gl_sha256_ctx_t *c);
void gl_sha256_update(gl_sha256_ctx_t *c, const void *data, size_t len);
void gl_sha256_final(gl_sha256_ctx_t *c, uint8_t out[GL_SHA256_LEN]);
void gl_sha256(const void *data, size_t len, uint8_t out[GL_SHA256_LEN]);

void gl_hmac_sha256(const void *key, size_t key_len, const void *msg, size_t msg_len,
                    uint8_t out[GL_SHA256_LEN]);

/* Lowercase hex; out must hold 2 * len + 1 chars. */
void gl_hex_encode(const uint8_t *in, size_t len, char *out);

/* Parses exactly 2 * out_len hex digits (either case, nothing else).
 * Returns false on wrong length or a non-hex char (out is then undefined). */
bool gl_hex_decode(const char *hex, uint8_t *out, size_t out_len);

#ifdef __cplusplus
}
#endif

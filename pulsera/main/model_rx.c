/*
 * SPDX-License-Identifier: CC0-1.0
 * Chunked reception of a signed model package: see model_rx.h.
 */
#include "model_rx.h"

#include <string.h>

#include "mbedtls/sha256.h"

static float s_scratch[EDGE_AI_PKG_FLOATS];

void mrx_init(mrx_t *m)
{
    memset(m, 0, offsetof(mrx_t, buf));
}

int32_t mrx_begin(mrx_t *m, uint32_t version, uint32_t total, const uint8_t sha[32], uint32_t min_version)
{
    if (m->has_installed && !m->active && version == m->installed_version &&
        memcmp(sha, m->installed_sha, 32) == 0) {
        return (int32_t)total;  /* already installed: the Master goes straight to END */
    }
    if (total == 0u || total > MPKG_LEN || version <= 1u || version < min_version) {
        mrx_init(m);
        return -1;
    }
    if (m->active && m->version == version && m->total == total && memcmp(m->sha, sha, 32) == 0) {
        return (int32_t)m->next;  /* same package: resume */
    }
    m->active = true;
    m->version = version;
    m->total = total;
    m->next = 0u;
    memcpy(m->sha, sha, 32);
    return 0;
}

int32_t mrx_chunk(mrx_t *m, uint32_t version, uint32_t offset, const uint8_t *data, size_t len)
{
    if (!m->active) {
        return -1;
    }
    if (version != m->version) {
        return (int32_t)m->next;  /* late chunk of another transfer: ignore it */
    }
    if (offset != m->next || len == 0u || len > MRX_MAX_CHUNK || offset + len > m->total) {
        return (int32_t)m->next;  /* duplicate, gap or bad size: ask again for what's missing */
    }
    memcpy(m->buf + offset, data, len);
    m->next += (uint32_t)len;
    return (int32_t)m->next;
}

mrx_status_t mrx_end(mrx_t *m, uint32_t version, const uint8_t *pubkey_der, size_t pubkey_len, uint32_t min_version,
                     mpkg_result_t *pkg_result, const uint8_t **pkg, uint32_t *len)
{
    if (!m->active && m->has_installed && version == m->installed_version) {
        return MRX_ALREADY_INSTALLED;
    }
    if (!m->active || version != m->version || m->next != m->total) {
        return MRX_ERR_STATE;
    }
    uint8_t h[32];
    if (mbedtls_sha256(m->buf, m->total, h, 0) != 0 || memcmp(h, m->sha, 32) != 0) {
        mrx_init(m);
        return MRX_ERR_HASH;
    }
    mpkg_info_t info;
    mpkg_result_t r = mpkg_verify(m->buf, m->total, pubkey_der, pubkey_len, min_version, &info, s_scratch);
    if (pkg_result) {
        *pkg_result = r;
    }
    if (r != MPKG_OK || info.version != m->version) {
        mrx_init(m);
        return MRX_ERR_PACKAGE;
    }
    m->active = false;
    *pkg = m->buf;
    *len = m->total;
    return MRX_OK;
}

void mrx_installed(mrx_t *m)
{
    m->has_installed = true;
    m->installed_version = m->version;
    memcpy(m->installed_sha, m->sha, 32);
}

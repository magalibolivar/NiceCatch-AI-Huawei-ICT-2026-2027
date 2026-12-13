/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * At boot: load a signed model package from the "ncmodel" flash partition, if there is one.
 *
 * - No partition / empty / any check fails -> the pendant keeps the compiled-in v1 and says why.
 * - Valid -> edge_ai switches to the package's weights and the version is stored in NVS
 *   ("ncmodel"/"min_ver"), so an older package can never be loaded again (anti-rollback).
 *
 * How a package gets there today (USB):  parttool.py write_partition --partition-name ncmodel \
 *   --input paquete_v3.ncm   (partition table: see pulsera/MODELO_FIRMADO.md).
 * Later the master will receive the same file from IoTDA (OTA) and forward it over ESP-NOW.
 *
 * ESP-IDF glue: NOT compiled or tested on hardware yet. The verification itself (model_update.c)
 * is tested on a PC (tests_host/test_model_update.py).
 */
#include "model_store.h"

#include <string.h>

#include "edge_ai.h"
#include "esp_log.h"
#include "esp_partition.h"
#include "model_pubkey.h"
#include "model_slots.h"
#include "model_update.h"
#include "nvs.h"
#include "nvs_flash.h"

static const char *TAG = "model_store";
static uint8_t s_pkg[MPKG_LEN];

static uint32_t read_min_version(void)
{
    nvs_handle_t h;
    uint32_t v = 1u;
    if (nvs_open("ncmodel", NVS_READONLY, &h) == ESP_OK) {
        nvs_get_u32(h, "min_ver", &v);
        nvs_close(h);
    }
    return v;
}

static void store_min_version(uint32_t v)
{
    nvs_handle_t h;
    if (nvs_open("ncmodel", NVS_READWRITE, &h) == ESP_OK) {
        if (nvs_set_u32(h, "min_ver", v) == ESP_OK) {
            nvs_commit(h);
        }
        nvs_close(h);
    }
}

static const esp_partition_t *s_part;

static int f_read(void *ctx, uint32_t off, void *buf, size_t len)
{
    (void)ctx;
    return esp_partition_read(s_part, off, buf, len) == ESP_OK ? 0 : -1;
}

static int f_erase(void *ctx, uint32_t off, size_t len)
{
    (void)ctx;
    return esp_partition_erase_range(s_part, off, len) == ESP_OK ? 0 : -1;
}

static int f_write(void *ctx, uint32_t off, const void *buf, size_t len)
{
    (void)ctx;
    return esp_partition_write(s_part, off, buf, len) == ESP_OK ? 0 : -1;
}

/* Each slot is half the partition, rounded down to whole 4 KB sectors: esp_partition_erase_range() only
 * erases whole sectors (audit A2, finding 9: with 0x7000 or 0x9000 every OTA would fail). */
static uint32_t slot_size_of(const esp_partition_t *p)
{
    return (uint32_t)(p->size / 2u) & ~0xFFFu;
}

static bool has_slots(const esp_partition_t *p)
{
    return slot_size_of(p) >= 4u + MPKG_LEN;
}

static mslots_flash_t flash_of(const esp_partition_t *p)
{
    mslots_flash_t f = {f_read, f_erase, f_write, NULL, slot_size_of(p)};
    return f;
}

static int s_slot_in_use = -1;
static float s_w[EDGE_AI_PKG_FLOATS];

/* Legacy single-package layout written by USB (parttool write_partition of a bare .ncm at offset 0). */
static esp_err_t load_legacy(const esp_partition_t *p, uint32_t min_v)
{
    size_t signed_len = MPKG_HEADER_LEN + (size_t)EDGE_AI_PKG_FLOATS * 4u;
    uint8_t sl[2];
    if (esp_partition_read(p, 0, s_pkg, MPKG_HEADER_LEN) != ESP_OK || memcmp(s_pkg, "NCM1", 4) != 0 ||
        signed_len + 2u > p->size || esp_partition_read(p, signed_len, sl, 2) != ESP_OK) {
        return ESP_ERR_NOT_FOUND;
    }
    size_t len = signed_len + 2u + (size_t)(sl[0] | (sl[1] << 8));
    if (len > sizeof s_pkg || len > p->size || esp_partition_read(p, 0, s_pkg, len) != ESP_OK) {
        return ESP_ERR_INVALID_SIZE;
    }
    mpkg_info_t info;
    mpkg_result_t r = mpkg_apply(s_pkg, len, MODEL_PUBKEY_DER, sizeof MODEL_PUBKEY_DER, min_v, &info);
    if (r != MPKG_OK) {
        ESP_LOGW(TAG, "model package rejected (%s): keeping v%u", mpkg_result_name(r),
                 (unsigned)edge_ai_weights_version());
        return ESP_FAIL;
    }
    if (info.version > min_v) {
        store_min_version(info.version);
    }
    /* The USB package lives at offset 0, inside slot 0: an OTA must write slot 1 and leave it alone, or a
     * power cut during the OTA would leave no valid package (audit A2, finding 2). */
    s_slot_in_use = 0;
    ESP_LOGI(TAG, "edge AI now runs signed model v%u (USB layout)", (unsigned)info.version);
    return ESP_OK;
}

esp_err_t model_store_load(void)
{
    esp_err_t err = nvs_flash_init();
    if (err != ESP_OK && err != ESP_ERR_NVS_NO_FREE_PAGES && err != ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_LOGW(TAG, "nvs: %s", esp_err_to_name(err));
    }
    s_part = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, "ncmodel");
    if (s_part == NULL) {
        ESP_LOGI(TAG, "no ncmodel partition: using built-in v1");
        return ESP_ERR_NOT_FOUND;
    }
    uint32_t min_v = read_min_version();
    /* Two slots (OTA, model_slots.h): the highest valid version wins; a half-written slot never does. */
    if (has_slots(s_part)) {
        mslots_flash_t f = flash_of(s_part);
        mslots_choice_t c = mslots_select(&f, MODEL_PUBKEY_DER, sizeof MODEL_PUBKEY_DER, min_v, s_pkg, s_w);
        if (c.slot >= 0) {
            uint32_t len = 0;
            f_read(NULL, (uint32_t)c.slot * f.slot_size, &len, 4);
            f_read(NULL, (uint32_t)c.slot * f.slot_size + 4u, s_pkg, len);
            mpkg_info_t info;
            if (mpkg_apply(s_pkg, len, MODEL_PUBKEY_DER, sizeof MODEL_PUBKEY_DER, min_v, &info) == MPKG_OK) {
                s_slot_in_use = c.slot;
                if (info.version > min_v) {
                    store_min_version(info.version);
                }
                ESP_LOGI(TAG, "edge AI now runs signed model v%u (slot %d)", (unsigned)info.version, c.slot);
                return ESP_OK;
            }
        }
        ESP_LOGI(TAG, "ncmodel slots: %s / %s", mpkg_result_name(c.result[0]), mpkg_result_name(c.result[1]));
    }
    esp_err_t legacy = load_legacy(s_part, min_v);
    if (legacy == ESP_ERR_NOT_FOUND) {
        ESP_LOGI(TAG, "ncmodel is empty: using built-in v1");
    }
    return legacy;
}

esp_err_t model_store_install(const uint8_t *pkg, uint32_t len)
{
    if (s_part == NULL || !has_slots(s_part)) {
        return ESP_ERR_NOT_FOUND;
    }
    uint32_t min_v = read_min_version();
    mpkg_info_t info;
    mpkg_result_t r = mpkg_verify(pkg, len, MODEL_PUBKEY_DER, sizeof MODEL_PUBKEY_DER, min_v, &info, s_w);
    if (r != MPKG_OK) {
        ESP_LOGW(TAG, "OTA package rejected (%s)", mpkg_result_name(r));
        return ESP_FAIL;
    }
    mslots_flash_t f = flash_of(s_part);
    int slot = mslots_target(s_slot_in_use);
    if (mslots_write(&f, slot, pkg, len) != 0) {
        ESP_LOGW(TAG, "writing slot %d failed: the model in use is untouched", slot);
        return ESP_FAIL;
    }
    if (mpkg_apply(pkg, len, MODEL_PUBKEY_DER, sizeof MODEL_PUBKEY_DER, min_v, &info) != MPKG_OK) {
        return ESP_FAIL;
    }
    s_slot_in_use = slot;
    store_min_version(info.version); /* anti-rollback only once it is written and running */
    ESP_LOGI(TAG, "OTA: edge AI now runs signed model v%u (slot %d)", (unsigned)info.version, slot);
    return ESP_OK;
}

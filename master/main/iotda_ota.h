/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * IoTDA OTA (software upgrade) messages, hardware-free. The model package (model_update.h) is published
 * in IoTDA as a "software" package (version vN); the master:
 *   1. reports the version the pendant runs:      $oc/devices/{id}/sys/events/up  event_type "version_report"
 *   2. receives the upgrade notice:               $oc/devices/{id}/sys/events/down event_type "software_upgrade"
 *      paras: version, url, file_size, access_token, expires, sign (sha256 hex of the file)
 *   3. downloads it (HTTPS, header Authorization: Bearer {access_token}), checks size and sha256,
 *      sends it to the pendant (model_tx.h), and reports progress/result: event_type "upgrade_progress_report".
 * The signature is checked by the pendant itself: IoTDA, the network and the master are not trusted.
 *
 * Tested in tests_host/test_model_ota.c. The HTTPS download (esp_http_client) is ESP-IDF glue, not here.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    char version[32];
    char url[512];
    char token[512];
    uint32_t file_size;
    uint8_t sha256[32];
    bool software;  /* "software_upgrade" (the model) vs "firmware_upgrade" (not handled: ignored) */
} iotda_ota_notice_t;

/** Parse a $oc/devices/{id}/sys/events/down payload. false if it isn't a complete software_upgrade notice. */
bool iotda_ota_parse(const char *json, size_t len, iotda_ota_notice_t *out);

/** "vN" -> N (0 if not of that form). */
uint32_t iotda_ota_version_number(const char *version);

/* builders: length written or -1 if it doesn't fit */
int iotda_ota_version_report(const char *device_id, const char *sw_version, const char *event_time, char *out,
                             size_t cap);
/* result_code: 0 ok; IoTDA codes 1 busy, 2 signal, 3 latest, 4 low battery, 5 no space, 6 download timeout,
 * 7 verify failed, 8 unsupported type, 9 out of memory, 10 install failed, 255 internal */
int iotda_ota_progress_report(const char *device_id, const char *version, int result_code, int progress,
                              const char *description, const char *event_time, char *out, size_t cap);

#ifdef __cplusplus
}
#endif

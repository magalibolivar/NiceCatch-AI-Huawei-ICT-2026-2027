/*
 * SPDX-License-Identifier: CC0-1.0
 * IoTDA OTA messages: see iotda_ota.h. A tiny field extractor instead of a JSON library: the notice is
 * flat ("paras" holds strings and numbers) and anything that doesn't parse is rejected.
 */
#include "iotda_ota.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Finds "key" : and returns a pointer just after the colon (skipping spaces), inside [json, end). */
static const char *find_key(const char *json, const char *end, const char *key)
{
    size_t kl = strlen(key);
    for (const char *p = json; p + kl + 2 < end; p++) {
        if (*p == '"' && (size_t)(end - p) > kl + 1 && strncmp(p + 1, key, kl) == 0 && p[kl + 1] == '"') {
            const char *q = p + kl + 2;
            while (q < end && (*q == ' ' || *q == '\t' || *q == '\n' || *q == '\r')) {
                q++;
            }
            if (q < end && *q == ':') {
                q++;
                while (q < end && (*q == ' ' || *q == '\t' || *q == '\n' || *q == '\r')) {
                    q++;
                }
                return q;
            }
        }
    }
    return NULL;
}

/* Copies a JSON string value (no escapes allowed except \/ and \" ) into out. */
static bool get_string(const char *json, const char *end, const char *key, char *out, size_t cap)
{
    const char *p = find_key(json, end, key);
    if (!p || p >= end || *p != '"') {
        return false;
    }
    p++;
    size_t n = 0;
    while (p < end && *p != '"') {
        char c = *p++;
        if (c == '\\') {
            if (p >= end || (*p != '/' && *p != '"')) {
                return false;
            }
            c = *p++;
        }
        if (n + 1 >= cap) {
            return false;
        }
        out[n++] = c;
    }
    if (p >= end) {
        return false;
    }
    out[n] = '\0';
    return n > 0;
}

static bool get_uint(const char *json, const char *end, const char *key, uint32_t *v)
{
    const char *p = find_key(json, end, key);
    if (!p || p >= end || *p < '0' || *p > '9') {
        return false;
    }
    unsigned long long x = 0;
    while (p < end && *p >= '0' && *p <= '9') {
        x = x * 10u + (unsigned)(*p++ - '0');
        if (x > 0xFFFFFFFFull) {
            return false;
        }
    }
    *v = (uint32_t)x;
    return true;
}

static int hexval(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

bool iotda_ota_parse(const char *json, size_t len, iotda_ota_notice_t *out)
{
    const char *end = json + len;
    char ev[40], sign[80];
    memset(out, 0, sizeof *out);
    if (!get_string(json, end, "event_type", ev, sizeof ev)) {
        return false;
    }
    out->software = strcmp(ev, "software_upgrade") == 0;
    if (!out->software) {
        return false;
    }
    const char *paras = find_key(json, end, "paras");
    if (!paras || paras >= end || *paras != '{') {  /* truncated after "paras": (audit A2, finding 6) */
        return false;
    }
    if (!get_string(paras, end, "version", out->version, sizeof out->version) ||
        !get_string(paras, end, "url", out->url, sizeof out->url) ||
        !get_string(paras, end, "access_token", out->token, sizeof out->token) ||
        !get_uint(paras, end, "file_size", &out->file_size) ||
        !get_string(paras, end, "sign", sign, sizeof sign) || strlen(sign) != 64) {
        return false;
    }
    if (strncmp(out->url, "https://", 8) != 0 || out->file_size == 0u) {
        return false;  /* only HTTPS, and a real size */
    }
    for (int i = 0; i < 32; i++) {
        int hi = hexval(sign[2 * i]), lo = hexval(sign[2 * i + 1]);
        if (hi < 0 || lo < 0) {
            return false;
        }
        out->sha256[i] = (uint8_t)(hi * 16 + lo);
    }
    return iotda_ota_version_number(out->version) > 1u;
}

uint32_t iotda_ota_version_number(const char *v)
{
    if (!v || (v[0] != 'v' && v[0] != 'V') || v[1] < '0' || v[1] > '9') {
        return 0u;
    }
    char *e = NULL;
    unsigned long n = strtoul(v + 1, &e, 10);
    return (e && *e == '\0' && n < 1000000ul) ? (uint32_t)n : 0u;
}

static int fit(int n, size_t cap)
{
    return (n < 0 || (size_t)n >= cap) ? -1 : n;
}

int iotda_ota_version_report(const char *device_id, const char *sw_version, const char *event_time, char *out,
                             size_t cap)
{
    return fit(snprintf(out, cap,
                        "{\"object_device_id\":\"%s\",\"services\":[{\"service_id\":\"$ota\","
                        "\"event_type\":\"version_report\",\"event_time\":\"%s\","
                        "\"paras\":{\"sw_version\":\"%s\",\"fw_version\":\"nicecatch-master\"}}]}",
                        device_id, event_time, sw_version), cap);
}

int iotda_ota_progress_report(const char *device_id, const char *version, int result_code, int progress,
                              const char *description, const char *event_time, char *out, size_t cap)
{
    return fit(snprintf(out, cap,
                        "{\"object_device_id\":\"%s\",\"services\":[{\"service_id\":\"$ota\","
                        "\"event_type\":\"upgrade_progress_report\",\"event_time\":\"%s\","
                        "\"paras\":{\"result_code\":%d,\"progress\":%d,\"version\":\"%s\","
                        "\"description\":\"%s\"}}]}",
                        device_id, event_time, result_code, progress, version, description), cap);
}

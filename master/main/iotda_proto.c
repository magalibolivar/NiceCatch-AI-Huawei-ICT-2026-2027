/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See iotda_proto.h.
 */
#include "iotda_proto.h"

#include <stdio.h>
#include <string.h>

#include "gl_hmac_sha256.h"

static int checked(int n, size_t cap)
{
    return (n < 0 || (size_t)n >= cap) ? -1 : n;
}

/* Days since 1970-01-01 -> civil date (H. Hinnant's algorithm, proleptic Gregorian). */
static void civil_from_days(int64_t z, int64_t *y, unsigned *m, unsigned *d)
{
    z += 719468;
    int64_t era = (z >= 0 ? z : z - 146096) / 146097;
    unsigned doe = (unsigned)(z - era * 146097);
    unsigned yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    unsigned doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    unsigned mp = (5 * doy + 2) / 153;
    *d = doy - (153 * mp + 2) / 5 + 1;
    *m = mp < 10 ? mp + 3 : mp - 9;
    *y = (int64_t)yoe + era * 400 + (*m <= 2);
}

void iotda_format_timestamp(int64_t unix_s, char out[IOTDA_TS_LEN + 1])
{
    int64_t days = unix_s / 86400;
    int64_t rem = unix_s % 86400;
    if (rem < 0) {
        rem += 86400;
        days--;
    }
    int64_t y;
    unsigned m, d;
    civil_from_days(days, &y, &m, &d);
    if (y < 0 || y > 9999) {
        y = 1970; /* keep the fixed width; never happens with a sane clock */
    }
    unsigned v[4] = { (unsigned)y, m, d, (unsigned)(rem / 3600) };
    unsigned width[4] = { 4, 2, 2, 2 };
    size_t k = 0;
    for (int f = 0; f < 4; f++) { /* digit by digit: fixed width, no snprintf truncation games */
        for (unsigned i = width[f]; i > 0; i--) {
            unsigned div = 1;
            for (unsigned j = 1; j < i; j++) {
                div *= 10;
            }
            out[k++] = (char)('0' + (v[f] / div) % 10);
        }
    }
    out[k] = '\0';
}

bool iotda_build_credentials(const char *device_id, const char *secret, int64_t unix_s, iotda_creds_t *out)
{
    if (device_id == NULL || secret == NULL || out == NULL || device_id[0] == '\0' || secret[0] == '\0' ||
        strlen(device_id) > IOTDA_DEVICE_ID_MAX) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    iotda_format_timestamp(unix_s, out->timestamp);
    snprintf(out->client_id, sizeof(out->client_id), "%s_0_0_%s", device_id, out->timestamp);
    snprintf(out->username, sizeof(out->username), "%s", device_id);
    uint8_t mac[GL_SHA256_LEN];
    gl_hmac_sha256(out->timestamp, IOTDA_TS_LEN, secret, strlen(secret), mac);
    gl_hex_encode(mac, sizeof(mac), out->password);
    return true;
}

int iotda_topic_messages_up(const char *device_id, char *out, size_t cap)
{
    return checked(snprintf(out, cap, "$oc/devices/%s/sys/messages/up", device_id), cap);
}

int iotda_topic_commands_sub(const char *device_id, char *out, size_t cap)
{
    return checked(snprintf(out, cap, "$oc/devices/%s/sys/commands/#", device_id), cap);
}

int iotda_topic_messages_down(const char *device_id, char *out, size_t cap)
{
    return checked(snprintf(out, cap, "$oc/devices/%s/sys/messages/down", device_id), cap);
}

/* Length of "$oc/devices/{id}/sys/" if topic starts with it, else 0. */
static size_t device_prefix_len(const char *device_id, const char *topic, size_t topic_len)
{
    static const char A[] = "$oc/devices/";
    static const char B[] = "/sys/";
    size_t id_len = strlen(device_id);
    size_t need = (sizeof(A) - 1) + id_len + (sizeof(B) - 1);
    if (topic_len < need || memcmp(topic, A, sizeof(A) - 1) != 0 ||
        memcmp(topic + sizeof(A) - 1, device_id, id_len) != 0 ||
        memcmp(topic + sizeof(A) - 1 + id_len, B, sizeof(B) - 1) != 0) {
        return 0;
    }
    return need;
}

static const char CMD_PREFIX[] = "commands/request_id=";

iotda_topic_kind_t iotda_topic_kind(const char *device_id, const char *topic, size_t topic_len)
{
    size_t p = device_prefix_len(device_id, topic, topic_len);
    if (p == 0) {
        return IOTDA_TOPIC_OTHER;
    }
    const char *rest = topic + p;
    size_t rest_len = topic_len - p;
    if (rest_len > sizeof(CMD_PREFIX) - 1 && memcmp(rest, CMD_PREFIX, sizeof(CMD_PREFIX) - 1) == 0) {
        return IOTDA_TOPIC_COMMAND;
    }
    if (rest_len == 13 && memcmp(rest, "messages/down", 13) == 0) {
        return IOTDA_TOPIC_MESSAGE_DOWN;
    }
    return IOTDA_TOPIC_OTHER;
}

int iotda_command_response_topic(const char *device_id, const char *topic, size_t topic_len, char *out,
                                 size_t cap)
{
    if (iotda_topic_kind(device_id, topic, topic_len) != IOTDA_TOPIC_COMMAND) {
        return -1;
    }
    size_t p = device_prefix_len(device_id, topic, topic_len) + sizeof(CMD_PREFIX) - 1;
    const char *rid = topic + p;
    size_t rid_len = topic_len - p;
    if (memchr(rid, '/', rid_len) != NULL) {
        return -1;
    }
    return checked(snprintf(out, cap, "$oc/devices/%s/sys/commands/response/request_id=%.*s", device_id,
                            (int)rid_len, rid),
                   cap);
}

int iotda_wrap_message(const char *name, const char *line, size_t line_len, char *out, size_t cap)
{
    while (line_len > 0 && (line[line_len - 1] == '\n' || line[line_len - 1] == '\r')) {
        line_len--;
    }
    return checked(snprintf(out, cap, "{\"name\":\"%s\",\"content\":%.*s}", name, (int)line_len, line), cap);
}

int iotda_command_response(int result_code, const char *response_name, const char *result, char *out,
                           size_t cap)
{
    return checked(snprintf(out, cap, "{\"result_code\":%d,\"response_name\":\"%s\",\"paras\":{\"result\":\"%s\"}}",
                            result_code, response_name, result),
                   cap);
}

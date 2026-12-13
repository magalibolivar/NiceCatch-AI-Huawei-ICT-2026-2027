/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See uplink_msg.h.
 */
#include "uplink_msg.h"

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int checked(int n, size_t cap)
{
    return (n < 0 || (size_t)n >= cap) ? -1 : n;
}

/* Mirrors the mapping documented in ESPNOW_PROTOCOL.md section 2 -- keep in
 * sync with fall_state_t / fall_event_type_t on the pendant side. */
const char *gl_fall_state_name(uint8_t s)
{
    switch (s) {
    case 0: return "warmup";
    case 1: return "idle";
    case 2: return "free_fall";
    case 3: return "impact_confirm";
    case 4: return "fall_confirmed";
    default: return "unknown";
    }
}

const char *gl_event_name(uint8_t e)
{
    switch (e) {
    case 0: return "free_fall_suspected";
    case 1: return "impact_detected";
    case 2: return "false_alarm_freefall_timeout";
    case 3: return "false_alarm_not_still";
    case 4: return "fall_confirmed";
    case 5: return "sos";
    case 6: return "ai_fall";
    case 7: return "checkin_ok";
    default: return "unknown";
    }
}

int gl_json_link(bool paired, char *out, size_t cap)
{
    return checked(snprintf(out, cap, "{\"type\":\"link\",\"paired\":%s}\n", paired ? "true" : "false"), cap);
}

/* NOTE: unlike the pendant's own telemetry.c (a different field set per
 * event type to keep the cable JSON terse), this always prints every field
 * the ESP-NOW struct carries. The webapp and the cloud only read the fields
 * they care about per type. */
int gl_json_sample(const gl_sample_t *s, char *out, size_t cap)
{
    return checked(snprintf(out, cap,
                            "{\"type\":\"sample\",\"seq\":%" PRIu32 ",\"ax\":%.2f,\"ay\":%.2f,\"az\":%.2f,"
                            "\"gx\":%.1f,\"gy\":%.1f,\"gz\":%.1f,\"temp\":%.1f,\"fall_state\":\"%s\"}\n",
                            s->seq, (double)s->ax, (double)s->ay, (double)s->az, (double)s->gx, (double)s->gy,
                            (double)s->gz, (double)s->temp, gl_fall_state_name(s->fall_state)),
                   cap);
}

int gl_json_event(const gl_event_t *e, char *out, size_t cap)
{
    return checked(snprintf(out, cap,
                            "{\"type\":\"event\",\"event\":\"%s\",\"state\":\"%s\",\"ts_ms\":%" PRIu32
                            ",\"svm_g\":%.2f,\"peak_impact_svm_g\":%.2f,\"peak_gyro_dps\":%.1f,"
                            "\"tilt_change_deg\":%.1f}\n",
                            gl_event_name(e->event), gl_fall_state_name(e->state_after), e->ts_ms,
                            (double)e->svm_g, (double)e->peak_impact_svm_g, (double)e->peak_gyro_dps,
                            (double)e->tilt_change_deg),
                   cap);
}

int gl_json_status(const gl_status_t *s, char *out, size_t cap)
{
    return checked(snprintf(out, cap, "{\"type\":\"status\",\"active\":%s}\n", s->active ? "true" : "false"), cap);
}

/* Copies the string value of "key":"..." (first occurrence) into out. */
/* {"type":"activity","seq":N,"end_uptime_s":S,"rx_unix":T,"up_learned":0|1,
 *  "min":[[activity_mg,steps,still_s,posture,rises,lying_s,std_min_mg,coverage_s],...]}  oldest first.
 * rx_unix: the master's clock when the packet arrived (0 if not synced yet), so the cloud places each
 * minute in time without trusting the IoTDA arrival time. */
int gl_json_activity(const gl_activity_t *a, int64_t rx_unix, char *out, size_t cap)
{
    size_t k = 0;
    int n = snprintf(out, cap,
                     "{\"type\":\"activity\",\"seq\":%u,\"end_uptime_s\":%" PRIu32 ",\"rx_unix\":%lld,"
                     "\"up_learned\":%u,\"min\":[",
                     a->seq, a->end_uptime_s, (long long)(rx_unix > 0 ? rx_unix : 0),
                     (a->flags & GL_ACTIVITY_FLAG_UP_LEARNED) ? 1u : 0u);
    if (checked(n, cap) < 0) {
        return -1;
    }
    k = (size_t)n;
    unsigned count = a->count > GL_ACTIVITY_MAX_MIN ? GL_ACTIVITY_MAX_MIN : a->count;
    for (unsigned i = 0; i < count; i++) {
        const gl_activity_min_t *m = &a->min[i];
        n = snprintf(out + k, cap - k, "%s[%u,%u,%u,%u,%u,%u,%u,%u]", i ? "," : "", m->activity_mg, m->steps,
                     m->still_s, m->posture & 0x0fu, m->posture >> 4, m->lying_s, m->std_min_mg, m->coverage_s);
        if (checked(n, cap - k) < 0) {
            return -1;
        }
        k += (size_t)n;
    }
    n = snprintf(out + k, cap - k, "]}\n");
    if (checked(n, cap - k) < 0) {
        return -1;
    }
    return (int)(k + (size_t)n);
}

static bool find_str(const char *text, size_t len, const char *key, char *out, size_t cap)
{
    char pat[32];
    int n = snprintf(pat, sizeof(pat), "\"%s\":\"", key);
    if (n <= 0 || (size_t)n >= sizeof(pat) || cap == 0) {
        return false;
    }
    size_t plen = (size_t)n;
    for (size_t i = 0; i + plen <= len; i++) {
        if (memcmp(text + i, pat, plen) != 0) {
            continue;
        }
        size_t j = i + plen;
        size_t k = 0;
        while (j < len && text[j] != '"') {
            if (k + 1 >= cap) {
                return false; /* too long */
            }
            out[k++] = text[j++];
        }
        if (j >= len) {
            return false; /* unterminated */
        }
        out[k] = '\0';
        return true;
    }
    return false;
}

static bool contains(const char *text, size_t len, const char *needle)
{
    size_t n = strlen(needle);
    for (size_t i = 0; i + n <= len; i++) {
        if (memcmp(text + i, needle, n) == 0) {
            return true;
        }
    }
    return false;
}

void gl_classify_line(const char *line, size_t len, gl_line_info_t *out)
{
    memset(out, 0, sizeof(*out));
    out->cls = GL_UPLINK_DROP;
    if (len == 0 || line[0] != '{' || !find_str(line, len, "type", out->type, sizeof(out->type))) {
        out->type[0] = '\0';
        return;
    }
    const char *t = out->type;
    if (strcmp(t, "window") == 0) {
        out->cls = GL_UPLINK_BULK;
    } else if (strcmp(t, "event") == 0) {
        char ev[32];
        bool critical = find_str(line, len, "event", ev, sizeof(ev)) &&
                        (strcmp(ev, "fall_confirmed") == 0 || strcmp(ev, "ai_fall") == 0 || strcmp(ev, "sos") == 0 ||
                         strcmp(ev, "checkin_ok") == 0);
        out->cls = critical ? GL_UPLINK_CRITICAL : GL_UPLINK_NORMAL;
    } else if (strcmp(t, "status") == 0 || strcmp(t, "link") == 0 || strcmp(t, "window_incomplete") == 0 ||
               strcmp(t, "activity") == 0) {
        /* activity: not queued while offline -- the 3 bulk slots are for signal windows, which matter
         * more; the cloud sees the lost minutes as a gap in seq. */
        out->cls = GL_UPLINK_NORMAL;
    }
    /* "sample" and anything else stay GL_UPLINK_DROP, as in serial_bridge.py */
}

int gl_parse_uplink_mode(const char *s)
{
    if (s == NULL) {
        return -1;
    }
    if (strcmp(s, "usb") == 0) {
        return GL_UPLINK_MODE_USB;
    }
    if (strcmp(s, "mqtt") == 0) {
        return GL_UPLINK_MODE_MQTT;
    }
    if (strcmp(s, "both") == 0) {
        return GL_UPLINK_MODE_BOTH;
    }
    return -1;
}

/* Drops backslashes (unescapes a JSON string nested in "content") and
 * whitespace around JSON punctuation, so '"value": true' and
 * '\"value\":true' both become '"value":true'. Spaces between words
 * ("my wifi") are kept. Returns the normalized length. */
static bool is_ws(char c)
{
    return c == ' ' || c == '\t' || c == '\r' || c == '\n';
}

static size_t normalize(const char *in, size_t len, char *out, size_t cap)
{
    size_t k = 0;
    for (size_t i = 0; i < len && k + 1 < cap; i++) {
        char c = in[i];
        if (c == '\\') {
            continue;
        }
        if (is_ws(c)) {
            char prev = k > 0 ? out[k - 1] : '{';
            size_t j = i;
            while (j < len && (is_ws(in[j]) || in[j] == '\\')) {
                j++;
            }
            char next = j < len ? in[j] : '}';
            if (strchr(":,{[", prev) != NULL || strchr(":,}]", next) != NULL) {
                continue;
            }
        }
        out[k++] = c;
    }
    out[k] = '\0';
    return k;
}

static bool parse_bool_value(const char *t, size_t len)
{
    return contains(t, len, "\"value\":true") || contains(t, len, "\"value\":1") ||
           contains(t, len, "\"value\":\"true\"") || contains(t, len, "\"value\":\"1\"");
}

bool gl_parse_inbound(const char *text, size_t len, gl_inbound_t *out)
{
    memset(out, 0, sizeof(*out));
    if (text == NULL || len == 0) {
        return false;
    }
    char buf[512];
    size_t n = normalize(text, len, buf, sizeof(buf));

    char name[sizeof(out->name)] = { 0 };
    if (!find_str(buf, n, "cmd", name, sizeof(name)) && !find_str(buf, n, "command_name", name, sizeof(name))) {
        /* Legacy USB matching: the command name anywhere in the line. */
        if (contains(buf, n, "\"reset_alert\"")) {
            strcpy(name, "reset_alert");
        } else if (contains(buf, n, "\"set_active\"")) {
            strcpy(name, "set_active");
        } else if (contains(buf, n, "\"set_debug_mode\"")) {
            strcpy(name, "set_debug_mode");
        } else {
            return false;
        }
    }
    snprintf(out->name, sizeof(out->name), "%s", name);

    if (strcmp(name, "reset_alert") == 0) {
        out->cmd = GL_IN_RESET_ALERT;
    } else if (strcmp(name, "set_active") == 0) {
        out->cmd = GL_IN_SET_ACTIVE;
        out->value = parse_bool_value(buf, n);
    } else if (strcmp(name, "set_debug_mode") == 0) {
        out->cmd = GL_IN_SET_DEBUG_MODE;
        out->value = parse_bool_value(buf, n);
    } else if (strcmp(name, "reboot") == 0) {
        out->cmd = GL_IN_REBOOT;
    } else if (strcmp(name, "set_config") == 0) {
        /* The value is taken from the raw text: normalize() would drop a '\'
         * that belongs to a password. Only keys with plain values are expected. */
        if (!find_str(buf, n, "key", out->key, sizeof(out->key)) ||
            !(find_str(text, len, "value", out->str, sizeof(out->str)) ||
              find_str(buf, n, "value", out->str, sizeof(out->str))) ||
            !gl_config_key_valid(out->key)) {
            out->cmd = GL_IN_NONE;
            return false;
        }
        out->cmd = GL_IN_SET_CONFIG;
    } else {
        out->cmd = GL_IN_NONE;
        return false;
    }
    return true;
}

static const char *const CONFIG_KEYS[] = {
    "wifi_ssid", "wifi_pass", "iotda_host", "iotda_port", "device_id", "device_secret", "uplink",
    "espnow_pmk", "espnow_lmk", "espnow_channel",
};

bool gl_config_key_valid(const char *key)
{
    for (size_t i = 0; i < sizeof(CONFIG_KEYS) / sizeof(CONFIG_KEYS[0]); i++) {
        if (strcmp(key, CONFIG_KEYS[i]) == 0) {
            return true;
        }
    }
    return false;
}

static bool is_uint_in(const char *v, long lo, long hi)
{
    if (v == NULL || v[0] == '\0') {
        return false;
    }
    char *end = NULL;
    long x = strtol(v, &end, 10);
    return *end == '\0' && x >= lo && x <= hi;
}

static bool is_hex_n(const char *v, size_t n)
{
    if (strlen(v) != n) {
        return false;
    }
    for (size_t i = 0; i < n; i++) {
        char c = v[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))) {
            return false;
        }
    }
    return true;
}

bool gl_config_value_valid(const char *key, const char *value)
{
    if (!gl_config_key_valid(key) || value == NULL) {
        return false;
    }
    if (strcmp(key, "iotda_port") == 0) {
        return is_uint_in(value, 1, 65535);
    }
    if (strcmp(key, "espnow_channel") == 0) {
        return is_uint_in(value, 1, 14);
    }
    if (strcmp(key, "uplink") == 0) {
        return gl_parse_uplink_mode(value) >= 0;
    }
    if (strcmp(key, "espnow_pmk") == 0 || strcmp(key, "espnow_lmk") == 0) {
        return value[0] == '\0' || is_hex_n(value, 32); /* "" = back to the Kconfig value */
    }
    if (strcmp(key, "device_id") == 0) {
        return strlen(value) <= 128;
    }
    return true;
}

bool gl_config_key_secret(const char *key)
{
    return strcmp(key, "wifi_pass") == 0 || strcmp(key, "device_secret") == 0 || strcmp(key, "espnow_pmk") == 0 ||
           strcmp(key, "espnow_lmk") == 0;
}

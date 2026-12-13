/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Hardware-free message logic of the master (tested in tests_host/):
 *  - the JSON lines it prints on USB for each ESP-NOW packet (same format as
 *    before this module existed, see ESPNOW_PROTOCOL.md section 2);
 *  - which of those lines go to IoTDA and with which priority when offline
 *    (same set serial_bridge.py forwards: FORWARDED_TYPES);
 *  - parsing of inbound commands, from the USB serial line
 *    ({"cmd":"reset_alert"}), an IoTDA command ({"command_name":"reset_alert",
 *    "paras":{...}}) or an IoTDA down message (raw or system format, where
 *    the same JSON travels as an escaped string in "content").
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "espnow_protocol.h"

#ifdef __cplusplus
extern "C" {
#endif

const char *gl_fall_state_name(uint8_t s);
const char *gl_event_name(uint8_t e);

/* Each returns the line length (with its trailing '\n'), or -1 if it doesn't fit. */
int gl_json_link(bool paired, char *out, size_t cap);
int gl_json_sample(const gl_sample_t *s, char *out, size_t cap);
int gl_json_event(const gl_event_t *e, char *out, size_t cap);
int gl_json_status(const gl_status_t *s, char *out, size_t cap);
/* Activity batch (GL_MSG_ACTIVITY); needs ~GL_JSON_ACTIVITY_MAX bytes. */
#define GL_JSON_ACTIVITY_MAX 720u
int gl_json_activity(const gl_activity_t *a, int64_t rx_unix, char *out, size_t cap);

typedef enum {
    GL_UPLINK_DROP = 0, /* not sent to the cloud (samples, unknown lines) */
    GL_UPLINK_NORMAL,   /* sent if online, dropped if offline (status, link, activity, other events...) */
    GL_UPLINK_CRITICAL, /* queued while offline, sent first: fall_confirmed, ai_fall, sos, checkin_ok */
    GL_UPLINK_BULK,     /* queued while offline after the critical ones: window */
} gl_uplink_class_t;

typedef struct {
    gl_uplink_class_t cls;
    char type[24]; /* value of "type" -- the IoTDA message "name" */
} gl_line_info_t;

void gl_classify_line(const char *line, size_t len, gl_line_info_t *out);

typedef enum {
    GL_UPLINK_MODE_USB = 0,
    GL_UPLINK_MODE_MQTT,
    GL_UPLINK_MODE_BOTH,
} gl_uplink_mode_t;

/* "usb" / "mqtt" / "both" -> mode; -1 if unknown. */
int gl_parse_uplink_mode(const char *s);

typedef enum {
    GL_IN_NONE = 0,
    GL_IN_RESET_ALERT,
    GL_IN_SET_ACTIVE,
    GL_IN_SET_DEBUG_MODE,
    GL_IN_SET_CONFIG, /* USB only: {"cmd":"set_config","key":"wifi_ssid","value":"..."} */
    GL_IN_REBOOT,     /* USB only: {"cmd":"reboot"} */
} gl_inbound_cmd_t;

#define GL_CFG_KEY_MAX 16u
#define GL_CFG_VALUE_MAX 160u

typedef struct {
    gl_inbound_cmd_t cmd;
    bool value;                    /* set_active / set_debug_mode */
    char key[GL_CFG_KEY_MAX];      /* set_config */
    char str[GL_CFG_VALUE_MAX];    /* set_config */
    char name[24];                 /* command name as received, for the IoTDA response */
} gl_inbound_t;

/* Returns true if text holds a command this master understands. */
bool gl_parse_inbound(const char *text, size_t len, gl_inbound_t *out);

/* set_config keys (also the NVS keys, namespace "nicecatch"). */
bool gl_config_key_valid(const char *key);
/* Value checks for the keys that have a format (port, uplink, ESP-NOW keys). */
bool gl_config_value_valid(const char *key, const char *value);
/* Keys whose value must never be echoed back on USB/logs. */
bool gl_config_key_secret(const char *key);

#ifdef __cplusplus
}
#endif

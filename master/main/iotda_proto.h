/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Huawei Cloud IoTDA MQTT details, hardware-free (tested in tests_host/):
 * secret-based credentials, topics, and the message/command-response
 * payloads. Byte-compatible with nube/puente/serial_bridge.py
 * (iotda_credentials / iotda_topic / iotda_payload), so
 * nube/functiongraph/index.py works unchanged whichever of the two publishes.
 *
 * Credentials (IoTDA "MQTT CONNECT" device-side API):
 *   ClientId = {device_id}_0_0_{YYYYMMDDHH}  (UTC; type 0 = device id;
 *              signature type 0 = the platform does not check the timestamp)
 *   Username = device_id
 *   Password = hex(HMAC-SHA256(key = "YYYYMMDDHH", message = device secret))
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define IOTDA_DEVICE_ID_MAX 128u /* IoTDA allows 256; 128 keeps the buffers small */
#define IOTDA_TS_LEN 10u         /* YYYYMMDDHH */
#define IOTDA_PASSWORD_HEX_LEN 64u
#define IOTDA_TOPIC_MAX (IOTDA_DEVICE_ID_MAX + 96u)

typedef struct {
    char timestamp[IOTDA_TS_LEN + 1];
    char client_id[IOTDA_DEVICE_ID_MAX + 16];
    char username[IOTDA_DEVICE_ID_MAX + 1];
    char password[IOTDA_PASSWORD_HEX_LEN + 1];
} iotda_creds_t;

typedef enum {
    IOTDA_TOPIC_OTHER = 0,
    IOTDA_TOPIC_COMMAND,      /* $oc/devices/{id}/sys/commands/request_id={rid} */
    IOTDA_TOPIC_MESSAGE_DOWN, /* $oc/devices/{id}/sys/messages/down */
} iotda_topic_kind_t;

/* unix_s (seconds since 1970, UTC) -> "YYYYMMDDHH". No libc time zone code. */
void iotda_format_timestamp(int64_t unix_s, char out[IOTDA_TS_LEN + 1]);

/* false if device_id is empty/too long or secret is empty. */
bool iotda_build_credentials(const char *device_id, const char *secret, int64_t unix_s, iotda_creds_t *out);

/* The builders below return the length written (without the '\0'), or -1 if
 * it doesn't fit in cap (out is then not a valid string). */
int iotda_topic_messages_up(const char *device_id, char *out, size_t cap);
int iotda_topic_commands_sub(const char *device_id, char *out, size_t cap); /* .../sys/commands/# */
int iotda_topic_messages_down(const char *device_id, char *out, size_t cap);

iotda_topic_kind_t iotda_topic_kind(const char *device_id, const char *topic, size_t topic_len);

/* Response topic for a received command topic (echoes its request_id).
 * -1 if topic is not a command topic of this device. */
int iotda_command_response_topic(const char *device_id, const char *topic, size_t topic_len, char *out,
                                 size_t cap);

/* {"name":"<name>","content":<line>} -- same shape as serial_bridge.py's
 * iotda_payload(). line is one JSON object as printed on USB (trailing
 * '\n' / '\r' are dropped). */
int iotda_wrap_message(const char *name, const char *line, size_t line_len, char *out, size_t cap);

/* {"result_code":N,"response_name":"<name>","paras":{"result":"<result>"}} */
int iotda_command_response(int result_code, const char *response_name, const char *result, char *out,
                           size_t cap);

#ifdef __cplusplus
}
#endif

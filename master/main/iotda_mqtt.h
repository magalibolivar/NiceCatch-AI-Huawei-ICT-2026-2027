/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * MQTT/TLS uplink to Huawei Cloud IoTDA (esp-mqtt), the on-board
 * replacement of nube/puente/serial_bridge.py --iotda:
 *  - publishes the same lines the master prints on USB, wrapped as
 *    {"name":<type>,"content":<line>} on $oc/devices/{id}/sys/messages/up
 *    (iotda_proto.h), only the types the bridge forwards (uplink_msg.h);
 *  - falls, SOS and windows go through offline_queue.h: kept while WiFi or
 *    MQTT are down, sent on reconnection (critical first), removed on PUBACK;
 *  - receives commands ($oc/devices/{id}/sys/commands/#, answered on the
 *    response topic) and down messages, e.g. reset_alert from FunctionGraph.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>

#include "esp_err.h"
#include "master_config.h"
#include "uplink_msg.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Called from the MQTT task for each cloud command. Return true if it was
 * forwarded to the pendant (result_code 0), false otherwise (result_code 1). */
typedef bool (*iotda_cmd_cb_t)(const gl_inbound_t *cmd);

/* Starts the uplink task: waits for WiFi + SNTP, then connects. */
esp_err_t iotda_mqtt_start(const master_config_t *cfg, iotda_cmd_cb_t on_command);

/* One JSON line as printed on USB. Thread-safe, never blocks on the network. */
void iotda_mqtt_publish_line(const char *line, size_t len);

bool iotda_mqtt_is_connected(void);

#ifdef __cplusplus
}
#endif

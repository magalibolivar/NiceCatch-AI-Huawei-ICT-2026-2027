/*
 * Host test of the master's message logic (no hardware, no ESP-IDF):
 * uplink_msg.c (JSON lines, what goes to IoTDA and with which priority,
 * inbound commands from USB / IoTDA commands / IoTDA down messages, config
 * keys) and the sink output of window_reassembly.c (must equal its FILE*
 * output, which is what the USB uplink prints).
 *
 *   gcc -std=c11 -Wall -Wextra -Werror -Imaster/main \
 *       tests_host/test_master_msg.c master/main/uplink_msg.c master/main/window_reassembly.c \
 *       -o /tmp/test_master_msg && /tmp/test_master_msg
 */
#define _POSIX_C_SOURCE 200809L /* open_memstream */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "uplink_msg.h"
#include "window_reassembly.h"

static int failures;
#define CHECK(cond, ...)                                  \
    do {                                                  \
        if (!(cond)) {                                    \
            failures++;                                   \
            printf("FAIL %s:%d: ", __FILE__, __LINE__);   \
            printf(__VA_ARGS__);                          \
            printf("\n");                                 \
        }                                                 \
    } while (0)

static void test_json_lines(void)
{
    char buf[320];
    int n = gl_json_link(true, buf, sizeof(buf));
    CHECK(n > 0 && strcmp(buf, "{\"type\":\"link\",\"paired\":true}\n") == 0, "link: %s", buf);

    gl_sample_t s = { .seq = 7, .ax = 0.01f, .ay = -0.5f, .az = 1.0f, .gx = 1.25f, .gy = 0, .gz = -3.0f,
                      .temp = 31.04f, .fall_state = 1 };
    n = gl_json_sample(&s, buf, sizeof(buf));
    CHECK(n > 0 && strcmp(buf, "{\"type\":\"sample\",\"seq\":7,\"ax\":0.01,\"ay\":-0.50,\"az\":1.00,\"gx\":1.2,"
                               "\"gy\":0.0,\"gz\":-3.0,\"temp\":31.0,\"fall_state\":\"idle\"}\n") == 0,
          "sample: %s", buf);

    gl_event_t e = { .event = 5, .state_after = 1, .ts_ms = 123456, .svm_g = 1.0f };
    n = gl_json_event(&e, buf, sizeof(buf));
    CHECK(n > 0 && strcmp(buf, "{\"type\":\"event\",\"event\":\"sos\",\"state\":\"idle\",\"ts_ms\":123456,"
                               "\"svm_g\":1.00,\"peak_impact_svm_g\":0.00,\"peak_gyro_dps\":0.0,"
                               "\"tilt_change_deg\":0.0}\n") == 0,
          "event: %s", buf);
    CHECK(gl_json_event(&e, buf, 30) == -1, "overflow not reported");

    gl_status_t st = { .active = 0 };
    n = gl_json_status(&st, buf, sizeof(buf));
    CHECK(n > 0 && strcmp(buf, "{\"type\":\"status\",\"active\":false}\n") == 0, "status: %s", buf);

    CHECK(strcmp(gl_event_name(6), "ai_fall") == 0 && strcmp(gl_event_name(7), "checkin_ok") == 0 &&
          strcmp(gl_event_name(99), "unknown") == 0, "event names");
    CHECK(strcmp(gl_fall_state_name(4), "fall_confirmed") == 0, "state names");
}

static void test_activity_line(void)
{
    gl_activity_t a = { .seq = 3, .end_uptime_s = 5400, .count = 2, .flags = GL_ACTIVITY_FLAG_UP_LEARNED };
    a.min[0] = (gl_activity_min_t){ .activity_mg = 172, .steps = 104, .still_s = 0, .posture = 0,
                                    .lying_s = 0, .std_min_mg = 150, .coverage_s = 60 };
    a.min[1] = (gl_activity_min_t){ .activity_mg = 3, .steps = 0, .still_s = 58, .posture = 0x12,
                                    .lying_s = 41, .std_min_mg = 2, .coverage_s = 60 };
    char buf[GL_JSON_ACTIVITY_MAX];
    int n = gl_json_activity(&a, 1765584000, buf, sizeof(buf));
    CHECK(n > 0 && strcmp(buf, "{\"type\":\"activity\",\"seq\":3,\"end_uptime_s\":5400,\"rx_unix\":1765584000,"
                               "\"up_learned\":1,\"min\":[[172,104,0,0,0,0,150,60],[3,0,58,2,1,41,2,60]]}\n") == 0,
          "activity: %s", buf);
    /* Worst case: 15 minutes with every field at its maximum fits the buffer. */
    gl_activity_t big = { .seq = 65535, .end_uptime_s = 4294967295u, .count = GL_ACTIVITY_MAX_MIN, .flags = 1 };
    for (unsigned i = 0; i < GL_ACTIVITY_MAX_MIN; i++) {
        big.min[i] = (gl_activity_min_t){ 65535, 255, 255, 0xff, 255, 255, 255 };
    }
    n = gl_json_activity(&big, 9999999999LL, buf, sizeof(buf));
    CHECK(n > 0 && (size_t)n < sizeof(buf) && buf[n - 1] == '\n', "activity worst case %d bytes", n);
    CHECK(gl_json_activity(&big, 0, buf, 100) == -1, "activity: too small a buffer is refused");
    big.count = 200; /* corrupt count: clamped to 15 */
    n = gl_json_activity(&big, 0, buf, sizeof(buf));
    CHECK(n > 0, "activity: count clamped");
    gl_line_info_t info;
    gl_classify_line(buf, (size_t)n, &info);
    CHECK(info.cls == GL_UPLINK_NORMAL && strcmp(info.type, "activity") == 0,
          "activity goes up when online, not queued (the bulk slots are for windows)");
    CHECK(gl_packet_size(GL_MSG_ACTIVITY) <= 250u, "activity packet fits ESP-NOW (%zu)", gl_packet_size(GL_MSG_ACTIVITY));
}

static gl_uplink_class_t cls_of(const char *line, char *type_out)
{
    gl_line_info_t info;
    gl_classify_line(line, strlen(line), &info);
    if (type_out) {
        strcpy(type_out, info.type);
    }
    return info.cls;
}

static void test_classify(void)
{
    char type[24];
    /* Critical: the three that alert. */
    for (int ev = 0; ev <= 6; ev++) {
        char line[320];
        gl_event_t e = { .event = (uint8_t)ev, .state_after = 1, .ts_ms = 1 };
        gl_json_event(&e, line, sizeof(line));
        gl_uplink_class_t want = (ev == 4 || ev == 5 || ev == 6) ? GL_UPLINK_CRITICAL : GL_UPLINK_NORMAL;
        CHECK(cls_of(line, type) == want && strcmp(type, "event") == 0, "event %d class", ev);
    }
    CHECK(cls_of("{\"type\":\"window\",\"id\":1,\"data\":\"AAAA\"}\n", type) == GL_UPLINK_BULK &&
              strcmp(type, "window") == 0,
          "window");
    CHECK(cls_of("{\"type\":\"window_incomplete\",\"id\":1}\n", type) == GL_UPLINK_NORMAL &&
              strcmp(type, "window_incomplete") == 0,
          "window_incomplete");
    CHECK(cls_of("{\"type\":\"link\",\"paired\":true}\n", NULL) == GL_UPLINK_NORMAL, "link");
    CHECK(cls_of("{\"type\":\"status\",\"active\":true}\n", NULL) == GL_UPLINK_NORMAL, "status");
    /* Not forwarded, as in serial_bridge.py FORWARDED_TYPES. */
    CHECK(cls_of("{\"type\":\"sample\",\"seq\":1}\n", NULL) == GL_UPLINK_DROP, "sample");
    CHECK(cls_of("{\"type\":\"config\",\"key\":\"wifi_pass\"}\n", NULL) == GL_UPLINK_DROP, "config");
    CHECK(cls_of("I (123) master: log line\n", NULL) == GL_UPLINK_DROP, "log line");
    CHECK(cls_of("", NULL) == GL_UPLINK_DROP, "empty");
}

static gl_inbound_t parse(const char *s)
{
    gl_inbound_t in;
    gl_parse_inbound(s, strlen(s), &in);
    return in;
}

static void test_inbound(void)
{
    gl_inbound_t in;
    /* USB, as serial_bridge.py / the webapp write them */
    in = parse("{\"cmd\":\"reset_alert\"}\n");
    CHECK(in.cmd == GL_IN_RESET_ALERT && strcmp(in.name, "reset_alert") == 0, "usb reset_alert");
    in = parse("{\"cmd\":\"set_active\",\"value\":true}\n");
    CHECK(in.cmd == GL_IN_SET_ACTIVE && in.value, "usb set_active true");
    in = parse("{\"cmd\":\"set_active\",\"value\":false}\n");
    CHECK(in.cmd == GL_IN_SET_ACTIVE && !in.value, "usb set_active false");
    in = parse("{\"cmd\": \"set_debug_mode\", \"value\": true}\r\n");
    CHECK(in.cmd == GL_IN_SET_DEBUG_MODE && in.value, "usb with spaces");
    in = parse("{\"type\":\"x\",\"action\":\"reset_alert\"}");
    CHECK(in.cmd == GL_IN_RESET_ALERT, "legacy: name anywhere in the line");

    /* IoTDA command (product model: command_name + paras) */
    in = parse("{\"object_device_id\":\"d1\",\"service_id\":\"NiceCatch\",\"command_name\":\"set_active\","
               "\"paras\":{\"value\":true}}");
    CHECK(in.cmd == GL_IN_SET_ACTIVE && in.value && strcmp(in.name, "set_active") == 0, "iotda command");
    in = parse("{\"command_name\":\"reset_alert\",\"paras\":{}}");
    CHECK(in.cmd == GL_IN_RESET_ALERT, "iotda reset_alert");
    in = parse("{\"command_name\":\"set_debug_mode\",\"paras\":{\"value\":1}}");
    CHECK(in.cmd == GL_IN_SET_DEBUG_MODE && in.value, "iotda value 1");
    in = parse("{\"command_name\":\"set_debug_mode\",\"paras\":{\"value\":\"true\"}}");
    CHECK(in.cmd == GL_IN_SET_DEBUG_MODE && in.value, "iotda value \"true\"");

    /* IoTDA down message: raw, and system format (escaped JSON in "content") */
    in = parse("{\"cmd\":\"reset_alert\"}");
    CHECK(in.cmd == GL_IN_RESET_ALERT, "down raw");
    in = parse("{\"name\":\"cmd\",\"id\":\"1\",\"content\":\"{\\\"cmd\\\":\\\"set_active\\\",\\\"value\\\": true}\"}");
    CHECK(in.cmd == GL_IN_SET_ACTIVE && in.value, "down system format");

    /* Unknown / garbage */
    CHECK(!gl_parse_inbound("{\"cmd\":\"format_flash\"}", 21, &in) && in.cmd == GL_IN_NONE, "unknown cmd");
    CHECK(!gl_parse_inbound("hello", 5, &in), "garbage");
    CHECK(!gl_parse_inbound("", 0, &in), "empty");

    /* USB provisioning */
    in = parse("{\"cmd\":\"set_config\",\"key\":\"wifi_ssid\",\"value\":\"Casa de Ana 2.4\"}\n");
    CHECK(in.cmd == GL_IN_SET_CONFIG && strcmp(in.key, "wifi_ssid") == 0 && strcmp(in.str, "Casa de Ana 2.4") == 0,
          "set_config ssid with spaces: '%s'", in.str);
    in = parse("{\"cmd\":\"set_config\",\"key\":\"wifi_pass\",\"value\":\"a\\b c\"}\n");
    CHECK(in.cmd == GL_IN_SET_CONFIG && strcmp(in.str, "a\\b c") == 0, "password keeps backslash: '%s'", in.str);
    in = parse("{\"cmd\": \"set_config\", \"key\": \"uplink\", \"value\": \"mqtt\"}");
    CHECK(in.cmd == GL_IN_SET_CONFIG && strcmp(in.str, "mqtt") == 0, "set_config with spaces: '%s'", in.str);
    in = parse("{\"cmd\":\"set_config\",\"key\":\"wifi_pass\",\"value\":\"\"}");
    CHECK(in.cmd == GL_IN_SET_CONFIG && in.str[0] == '\0', "set_config empty value (erase)");
    in = parse("{\"cmd\":\"set_config\",\"key\":\"evil\",\"value\":\"x\"}");
    CHECK(in.cmd == GL_IN_NONE, "unknown config key accepted");
    in = parse("{\"cmd\":\"reboot\"}");
    CHECK(in.cmd == GL_IN_REBOOT, "reboot");
}

static void test_config(void)
{
    CHECK(gl_parse_uplink_mode("usb") == GL_UPLINK_MODE_USB && gl_parse_uplink_mode("mqtt") == GL_UPLINK_MODE_MQTT &&
              gl_parse_uplink_mode("both") == GL_UPLINK_MODE_BOTH && gl_parse_uplink_mode("wifi") == -1 &&
              gl_parse_uplink_mode("") == -1 && gl_parse_uplink_mode(NULL) == -1,
          "uplink modes");
    CHECK(gl_config_value_valid("iotda_port", "8883") && !gl_config_value_valid("iotda_port", "0") &&
              !gl_config_value_valid("iotda_port", "70000") && !gl_config_value_valid("iotda_port", "88a"),
          "port");
    CHECK(gl_config_value_valid("espnow_channel", "11") && !gl_config_value_valid("espnow_channel", "15"), "channel");
    CHECK(gl_config_value_valid("uplink", "both") && !gl_config_value_valid("uplink", "x"), "uplink value");
    CHECK(gl_config_value_valid("espnow_lmk", "00112233445566778899aabbccddeeff") &&
              gl_config_value_valid("espnow_lmk", "") && !gl_config_value_valid("espnow_lmk", "0011") &&
              !gl_config_value_valid("espnow_pmk", "0011223344556677889900aabbccddgg"),
          "keys");
    CHECK(gl_config_value_valid("wifi_ssid", "x") && !gl_config_value_valid("nope", "x"), "generic");
    CHECK(gl_config_key_secret("wifi_pass") && gl_config_key_secret("device_secret") &&
              gl_config_key_secret("espnow_lmk") && !gl_config_key_secret("wifi_ssid"),
          "secret keys");
}

/* window_reassembly: sink output == FILE output, byte for byte. */
typedef struct {
    char *buf;
    size_t len, cap;
    int lines;
} sink_t;

static void sink_cb(void *ctx, const char *data, size_t len)
{
    sink_t *s = (sink_t *)ctx;
    if (s->len + len > s->cap) {
        s->cap = (s->len + len) * 2;
        s->buf = realloc(s->buf, s->cap);
    }
    memcpy(s->buf + s->len, data, len);
    s->len += len;
    for (size_t i = 0; i < len; i++) {
        s->lines += data[i] == '\n';
    }
}

static void feed_window(uint16_t id, int drop_frag, uint32_t t0, FILE *out, sink_t *sink)
{
    for (uint16_t first = 0; first < GL_WINDOW_TOTAL_SAMPLES; first += GL_WINDOW_SAMPLES_PER_FRAG) {
        if ((int)(first / GL_WINDOW_SAMPLES_PER_FRAG) == drop_frag) {
            continue;
        }
        gl_window_frag_t f;
        memset(&f, 0, sizeof(f));
        f.window_id = id;
        f.impact_ts_ms = 99000 + id;
        f.total_samples = GL_WINDOW_TOTAL_SAMPLES;
        f.pre_samples = GL_WINDOW_PRE_SAMPLES;
        f.first_sample = first;
        f.sample_count = (uint8_t)((GL_WINDOW_TOTAL_SAMPLES - first) < GL_WINDOW_SAMPLES_PER_FRAG
                                       ? GL_WINDOW_TOTAL_SAMPLES - first
                                       : GL_WINDOW_SAMPLES_PER_FRAG);
        f.outcome = GL_WINDOW_OUTCOME_FALL_CONFIRMED;
        f.accel_lsb_per_g = 4096;
        f.gyro_lsb_per_dps_x10 = 655;
        for (int r = 0; r < f.sample_count; r++) {
            for (int a = 0; a < 6; a++) {
                f.samples[r][a] = (int16_t)((first + r) * 37 - a * 1000 + id);
            }
        }
        if (out) {
            window_reassembly_add(&f, t0, out);
        } else {
            window_reassembly_add_to(&f, t0, sink_cb, sink);
        }
    }
}

static void test_window_sink(void)
{
    char *mem = NULL;
    size_t mem_len = 0;
    FILE *f = open_memstream(&mem, &mem_len);
    sink_t sink = { 0 };

    window_reassembly_init();
    feed_window(1, -1, 1000, f, NULL);
    feed_window(2, 5, 2000, f, NULL);
    window_reassembly_tick(9000, f);
    fclose(f);

    window_reassembly_init();
    feed_window(1, -1, 1000, NULL, &sink);
    feed_window(2, 5, 2000, NULL, &sink);
    window_reassembly_tick_to(9000, sink_cb, &sink);

    CHECK(sink.len == mem_len && memcmp(sink.buf, mem, mem_len) == 0, "sink output differs from FILE output");
    CHECK(sink.lines == 2, "lines %d (want window + window_incomplete)", sink.lines);
    CHECK(strstr(mem, "\"type\":\"window\",\"id\":1,") != NULL &&
              strstr(mem, "{\"type\":\"window_incomplete\",\"id\":2,\"received\":21,\"expected\":22}") != NULL,
          "content");
    gl_line_info_t info;
    gl_classify_line(sink.buf, strchr(sink.buf, '\n') - sink.buf + 1, &info);
    CHECK(info.cls == GL_UPLINK_BULK, "window class");
    CHECK(mem_len > 6400 && mem_len < 7168, "window line size %zu must fit LINE_MAX_LEN / GLQ_BULK_MAX_LEN",
          mem_len);
    free(mem);
    free(sink.buf);
}

int main(void)
{
    test_json_lines();
    test_classify();
    test_activity_line();
    test_inbound();
    test_config();
    test_window_sink();
    if (failures) {
        printf("test_master_msg: %d FAILURES\n", failures);
        return 1;
    }
    printf("test_master_msg: OK (JSON lines, IoTDA classes, activity batch, inbound commands, config keys, window sink)\n");
    return 0;
}

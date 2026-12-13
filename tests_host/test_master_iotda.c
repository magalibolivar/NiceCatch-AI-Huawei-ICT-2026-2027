/*
 * Host test of the master's IoTDA logic (no hardware, no ESP-IDF):
 * gl_hmac_sha256.c (SHA-256 / HMAC vectors, Huawei's documented password
 * example) and iotda_proto.c (UTC timestamp, credentials, topics, payloads).
 *
 *   gcc -std=c11 -Wall -Wextra -Werror -Imaster/main \
 *       tests_host/test_master_iotda.c master/main/gl_hmac_sha256.c master/main/iotda_proto.c \
 *       -o /tmp/test_master_iotda && /tmp/test_master_iotda
 */
#include <stdio.h>
#include <string.h>

#include "gl_hmac_sha256.h"
#include "iotda_proto.h"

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

static void check_hex(const uint8_t *digest, const char *expected, const char *what)
{
    char hex[2 * GL_SHA256_LEN + 1];
    gl_hex_encode(digest, GL_SHA256_LEN, hex);
    CHECK(strcmp(hex, expected) == 0, "%s: got %s want %s", what, hex, expected);
}

static void test_sha256(void)
{
    uint8_t d[GL_SHA256_LEN];
    gl_sha256("", 0, d);
    check_hex(d, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", "sha256('')");
    gl_sha256("abc", 3, d);
    check_hex(d, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", "sha256('abc')");
    const char *two = "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"; /* 56 bytes: 2 blocks */
    gl_sha256(two, strlen(two), d);
    check_hex(d, "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1", "sha256(56 bytes)");

    /* Streaming in odd-sized pieces = one shot (1,000,000 x 'a'). */
    gl_sha256_ctx_t c;
    gl_sha256_init(&c);
    char a[997];
    memset(a, 'a', sizeof(a));
    size_t left = 1000000;
    while (left > 0) {
        size_t n = left < sizeof(a) ? left : sizeof(a);
        gl_sha256_update(&c, a, n);
        left -= n;
    }
    gl_sha256_final(&c, d);
    check_hex(d, "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0", "sha256(1M a)");
}

static void test_hmac(void)
{
    uint8_t d[GL_SHA256_LEN];
    /* RFC 4231 test case 1 */
    uint8_t key1[20];
    memset(key1, 0x0b, sizeof(key1));
    gl_hmac_sha256(key1, sizeof(key1), "Hi There", 8, d);
    check_hex(d, "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7", "RFC4231 #1");
    /* RFC 4231 test case 2 */
    gl_hmac_sha256("Jefe", 4, "what do ya want for nothing?", 28, d);
    check_hex(d, "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843", "RFC4231 #2");
    /* RFC 4231 test case 6: key longer than a block (131 x 0xaa) */
    uint8_t key6[131];
    memset(key6, 0xaa, sizeof(key6));
    const char *m6 = "Test Using Larger Than Block-Size Key - Hash Key First";
    gl_hmac_sha256(key6, sizeof(key6), m6, strlen(m6), d);
    check_hex(d, "60e431591ee0b67f0d8a26aacbf5b77f8e0bc6213728c5140546040f0ee37f54", "RFC4231 #6");
}

static void test_hex_decode(void)
{
    uint8_t k[16];
    CHECK(gl_hex_decode("00112233445566778899AABBCCDDEEFF", k, 16) && k[0] == 0x00 && k[10] == 0xAA &&
              k[15] == 0xFF,
          "hex decode");
    CHECK(!gl_hex_decode("0011", k, 16), "short hex accepted");
    CHECK(!gl_hex_decode("0011223344556677889900aabbccddzz", k, 16), "non-hex accepted");
    CHECK(!gl_hex_decode(NULL, k, 16), "NULL accepted");
}

static void test_timestamp(void)
{
    struct {
        long long t;
        const char *want;
    } cases[] = {
        { 0, "1970010100" },
        { 1532454980, "2018072417" },  /* Huawei's example: 2018-07-24 17:56:20 UTC */
        { 1744592400, "2025041401" },  /* 2025-04-14 01:00:00 UTC */
        { 1709251199, "2024022923" },  /* 2024-02-29 23:59:59 (leap day) */
        { 1709251200, "2024030100" },
        { 951868800, "2000030100" },   /* 2000-03-01 (400-year leap rule) */
        { 1798761599, "2026123123" },  /* 2026-12-31 23:59:59 */
        { 4102444800LL, "2100010100" },
    };
    for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        char ts[IOTDA_TS_LEN + 1];
        iotda_format_timestamp(cases[i].t, ts);
        CHECK(strcmp(ts, cases[i].want) == 0, "ts(%lld) = %s want %s", cases[i].t, ts, cases[i].want);
    }
}

static void test_credentials(void)
{
    iotda_creds_t c;
    /* Huawei's documented example: secret 12345678, timestamp 2025041401. */
    CHECK(iotda_build_credentials("6620f1a2_nicecatch01", "12345678", 1744592400, &c), "build");
    CHECK(strcmp(c.timestamp, "2025041401") == 0, "timestamp %s", c.timestamp);
    CHECK(strcmp(c.client_id, "6620f1a2_nicecatch01_0_0_2025041401") == 0, "client_id %s", c.client_id);
    CHECK(strcmp(c.username, "6620f1a2_nicecatch01") == 0, "username %s", c.username);
    CHECK(strcmp(c.password, "c75150e6cb841417396819e4d2ee4358a416344a03a083e3a8567074ddec820a") == 0,
          "password %s (Huawei doc example)", c.password);
    /* Same hour = same password; next hour = different. */
    iotda_creds_t c2;
    iotda_build_credentials("6620f1a2_nicecatch01", "12345678", 1744592400 + 3599, &c2);
    CHECK(strcmp(c.password, c2.password) == 0, "same hour, different password");
    iotda_build_credentials("6620f1a2_nicecatch01", "12345678", 1744592400 + 3600, &c2);
    CHECK(strcmp(c.password, c2.password) != 0, "next hour, same password");

    CHECK(!iotda_build_credentials("", "x", 0, &c), "empty device id accepted");
    CHECK(!iotda_build_credentials("dev", "", 0, &c), "empty secret accepted");
    char long_id[IOTDA_DEVICE_ID_MAX + 2];
    memset(long_id, 'x', sizeof(long_id) - 1);
    long_id[sizeof(long_id) - 1] = '\0';
    CHECK(!iotda_build_credentials(long_id, "x", 0, &c), "too long device id accepted");
}

static void test_topics(void)
{
    const char *id = "prod_dev1";
    char t[IOTDA_TOPIC_MAX + 64];
    CHECK(iotda_topic_messages_up(id, t, sizeof(t)) > 0 && strcmp(t, "$oc/devices/prod_dev1/sys/messages/up") == 0,
          "up %s", t);
    CHECK(iotda_topic_commands_sub(id, t, sizeof(t)) > 0 && strcmp(t, "$oc/devices/prod_dev1/sys/commands/#") == 0,
          "cmd sub %s", t);
    CHECK(iotda_topic_messages_down(id, t, sizeof(t)) > 0 &&
              strcmp(t, "$oc/devices/prod_dev1/sys/messages/down") == 0,
          "down %s", t);
    char tiny[10];
    CHECK(iotda_topic_messages_up(id, tiny, sizeof(tiny)) == -1, "overflow not reported");

    const char *cmd = "$oc/devices/prod_dev1/sys/commands/request_id=abc-123";
    CHECK(iotda_topic_kind(id, cmd, strlen(cmd)) == IOTDA_TOPIC_COMMAND, "kind command");
    const char *down = "$oc/devices/prod_dev1/sys/messages/down";
    CHECK(iotda_topic_kind(id, down, strlen(down)) == IOTDA_TOPIC_MESSAGE_DOWN, "kind down");
    const char *other_dev = "$oc/devices/prod_dev2/sys/commands/request_id=abc";
    CHECK(iotda_topic_kind(id, other_dev, strlen(other_dev)) == IOTDA_TOPIC_OTHER, "other device accepted");
    const char *prefix_dev = "$oc/devices/prod_dev10/sys/messages/down";
    CHECK(iotda_topic_kind(id, prefix_dev, strlen(prefix_dev)) == IOTDA_TOPIC_OTHER, "id prefix accepted");
    const char *no_rid = "$oc/devices/prod_dev1/sys/commands/request_id=";
    CHECK(iotda_topic_kind(id, no_rid, strlen(no_rid)) == IOTDA_TOPIC_OTHER, "empty request_id accepted");

    CHECK(iotda_command_response_topic(id, cmd, strlen(cmd), t, sizeof(t)) > 0 &&
              strcmp(t, "$oc/devices/prod_dev1/sys/commands/response/request_id=abc-123") == 0,
          "response topic %s", t);
    CHECK(iotda_command_response_topic(id, down, strlen(down), t, sizeof(t)) == -1, "response for down msg");
    /* esp-mqtt topics are not NUL-terminated: only topic_len counts. */
    char unterminated[80];
    memcpy(unterminated, cmd, strlen(cmd));
    memcpy(unterminated + strlen(cmd), "XYZ", 4);
    CHECK(iotda_command_response_topic(id, unterminated, strlen(cmd), t, sizeof(t)) > 0 &&
              strcmp(t, "$oc/devices/prod_dev1/sys/commands/response/request_id=abc-123") == 0,
          "topic_len ignored: %s", t);
}

static void test_payloads(void)
{
    char out[512];
    const char *line = "{\"type\":\"event\",\"event\":\"sos\",\"ts_ms\":42}\n";
    int n = iotda_wrap_message("event", line, strlen(line), out, sizeof(out));
    const char *want = "{\"name\":\"event\",\"content\":{\"type\":\"event\",\"event\":\"sos\",\"ts_ms\":42}}";
    CHECK(n == (int)strlen(want) && strcmp(out, want) == 0, "wrap: %s", out);
    CHECK(iotda_wrap_message("event", line, strlen(line), out, 20) == -1, "wrap overflow not reported");

    n = iotda_command_response(0, "reset_alert", "sent_to_collar", out, sizeof(out));
    CHECK(n > 0 && strcmp(out, "{\"result_code\":0,\"response_name\":\"reset_alert\",\"paras\":{\"result\":"
                               "\"sent_to_collar\"}}") == 0,
          "response: %s", out);
}

int main(void)
{
    test_sha256();
    test_hmac();
    test_hex_decode();
    test_timestamp();
    test_credentials();
    test_topics();
    test_payloads();
    if (failures) {
        printf("test_master_iotda: %d FAILURES\n", failures);
        return 1;
    }
    printf("test_master_iotda: OK (SHA-256/HMAC vectors, Huawei password example, timestamps, topics, payloads)\n");
    return 0;
}

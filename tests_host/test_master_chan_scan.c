/*
 * Host test of ESP-NOW protocol v3 discovery (espnow_protocol.h, same code
 * on both ends): the pendant's channel search (gl_chan_scan_*) against a
 * simulated master that sits on the router's channel, and the ACK tag
 * (HMAC-SHA256 with the LMK, gl_hmac_sha256.c) that stops forged ACKs.
 *
 *   gcc -std=c11 -Wall -Wextra -Werror -Ipulsera/main -Imaster/main \
 *       tests_host/test_master_chan_scan.c master/main/gl_hmac_sha256.c \
 *       -o /tmp/test_master_chan_scan && /tmp/test_master_chan_scan
 */
#include <stdio.h>
#include <string.h>

#include "espnow_protocol.h"
#include "gl_hmac_sha256.h"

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

#define TICK_MS 20u /* espnow_link.c's LINK_TICK_MS */

/* --- a tiny radio world -------------------------------------------------- */
typedef struct {
    gl_chan_scan_t scan;
    uint8_t radio_ch;    /* where the pendant's radio is */
    uint8_t master_ch;   /* 0 = master off */
    uint32_t now;
    uint32_t last_hb;
    int announces, losts, locks;
} world_t;

static void world_init(world_t *w, uint8_t start, uint8_t max_ch, uint8_t master_ch, uint32_t t0)
{
    memset(w, 0, sizeof(*w));
    w->now = t0;
    w->last_hb = t0;
    w->master_ch = master_ch;
    gl_chan_scan_init(&w->scan, start, max_ch, t0);
}

/* Runs the pendant loop for ms; the master answers ANNOUNCEs on its channel
 * and sends a heartbeat every GL_HEARTBEAT_MS (heard only on its channel). */
static void run(world_t *w, uint32_t ms)
{
    for (uint32_t el = 0; el < ms; el += TICK_MS, w->now += TICK_MS) {
        switch (gl_chan_scan_tick(&w->scan, w->now)) {
        case GL_SCAN_ACT_ANNOUNCE:
            w->radio_ch = w->scan.channel;
            w->announces++;
            if (w->master_ch != 0 && w->master_ch == w->radio_ch) {
                bool was = w->scan.state == GL_SCAN_LOCKED;
                if (gl_chan_scan_on_ack(&w->scan, w->master_ch, w->now)) {
                    w->radio_ch = w->scan.channel;
                }
                w->locks += !was;
            }
            break;
        case GL_SCAN_ACT_LOST:
            w->losts++;
            break;
        case GL_SCAN_ACT_NONE:
            break;
        }
        if (w->master_ch != 0 && (uint32_t)(w->now - w->last_hb) >= GL_HEARTBEAT_MS) {
            w->last_hb = w->now;
            if (w->scan.state == GL_SCAN_LOCKED && w->radio_ch == w->master_ch) {
                gl_chan_scan_on_ack(&w->scan, w->master_ch, w->now);
            }
        }
    }
}

static uint32_t time_to_lock(world_t *w, uint32_t limit_ms)
{
    uint32_t t0 = w->now;
    while (w->scan.state != GL_SCAN_LOCKED && (uint32_t)(w->now - t0) < limit_ms) {
        run(w, TICK_MS);
    }
    return w->now - t0;
}

static void test_scan(void)
{
    world_t w;
    const uint32_t sweep_ms = GL_SCAN_MAX_CHANNEL * GL_SCAN_DWELL_MS;

    /* 1. Boot: pendant starts on 1, the router put the master on 6. */
    world_init(&w, 1, GL_SCAN_MAX_CHANNEL, 6, 1000);
    uint32_t t = time_to_lock(&w, 10000);
    CHECK(w.scan.state == GL_SCAN_LOCKED && w.radio_ch == 6, "boot: not locked on 6 (ch %u)", w.radio_ch);
    CHECK(t <= 5 * GL_SCAN_DWELL_MS + TICK_MS, "boot: %u ms to find channel 6", t);

    /* 2. Stays put while the heartbeat keeps coming. */
    int announces = w.announces;
    run(&w, 60000);
    CHECK(w.losts == 0 && w.announces == announces && w.radio_ch == 6, "locked link dropped/hopped");

    /* 3. The router moves to 11: lost after the timeout, found again within a sweep. */
    w.master_ch = 11;
    uint32_t t_move = w.now;
    while (w.losts == 0 && w.now - t_move < 20000) {
        run(&w, TICK_MS);
    }
    uint32_t lost_after = w.now - t_move;
    CHECK(w.losts == 1 && lost_after > GL_LINK_TIMEOUT_MS - GL_HEARTBEAT_MS &&
              lost_after <= GL_LINK_TIMEOUT_MS + 2 * TICK_MS,
          "lost after %u ms", lost_after);
    t = time_to_lock(&w, 20000);
    CHECK(w.scan.state == GL_SCAN_LOCKED && w.radio_ch == 11 && t <= sweep_ms + TICK_MS,
          "router change: ch %u after %u ms", w.radio_ch, t);

    /* 4. Master off for 20 s: keeps sweeping (and counting), finds it on 3 when it's back. */
    w.master_ch = 0;
    run(&w, GL_LINK_TIMEOUT_MS + 20000);
    CHECK(w.scan.state == GL_SCAN_SEARCHING && w.scan.sweeps >= 5, "sweeps %u", (unsigned)w.scan.sweeps);
    w.master_ch = 3;
    w.last_hb = w.now;
    t = time_to_lock(&w, 20000);
    CHECK(w.scan.state == GL_SCAN_LOCKED && w.radio_ch == 3 && w.scan.sweeps == 0 && t <= sweep_ms + TICK_MS,
          "master back: ch %u after %u ms", w.radio_ch, t);

    /* 5. Bad start channel clamps to 1; a US setup (max 11) wraps 11 -> 1. */
    world_init(&w, 0, 11, 0, 0);
    CHECK(w.scan.channel == 1, "start 0 -> %u", w.scan.channel);
    world_init(&w, 20, 11, 0, 0);
    CHECK(w.scan.channel == 1, "start 20 -> %u", w.scan.channel);
    world_init(&w, 11, 11, 0, 0);
    run(&w, GL_SCAN_DWELL_MS + TICK_MS);
    CHECK(w.scan.channel == 1 && w.radio_ch == 1, "11 -> %u", w.scan.channel);
    world_init(&w, 1, 99, 0, 0);
    CHECK(w.scan.max_channel == GL_SCAN_MAX_CHANNEL, "max 99 -> %u", w.scan.max_channel);

    /* 6. An ACK naming another channel moves the radio; an out-of-range one doesn't. */
    gl_chan_scan_t s;
    gl_chan_scan_init(&s, 4, 13, 0);
    CHECK(gl_chan_scan_on_ack(&s, 9, 10) == 1 && s.channel == 9 && s.state == GL_SCAN_LOCKED, "move to 9");
    CHECK(gl_chan_scan_on_ack(&s, 9, 20) == 0, "no move when equal");
    CHECK(gl_chan_scan_on_ack(&s, 14, 30) == 0 && s.channel == 9, "out of range moved");
    gl_chan_scan_on_heard(&s, 30 + GL_LINK_TIMEOUT_MS);
    CHECK(gl_chan_scan_tick(&s, 30 + 2 * GL_LINK_TIMEOUT_MS) == GL_SCAN_ACT_NONE, "CMD didn't keep the link");

    /* 7. ms clock wrapping (uint32 uptime, ~49 days). */
    world_init(&w, 1, 13, 6, 0xFFFFFF00u);
    time_to_lock(&w, 10000);
    run(&w, 30000);
    CHECK(w.scan.state == GL_SCAN_LOCKED && w.losts == 0, "wrap: state %u losts %d", w.scan.state, w.losts);
}

static void make_tag(const uint8_t lmk[16], const uint8_t master[6], const uint8_t pendant[6], uint8_t ch,
                     uint8_t flags, uint32_t nonce, uint8_t tag[GL_ACK_TAG_LEN])
{
    uint8_t in[GL_ACK_TAG_INPUT_LEN];
    uint8_t mac[GL_SHA256_LEN];
    gl_ack_tag_input(in, master, pendant, ch, flags, nonce);
    gl_hmac_sha256(lmk, 16, in, sizeof(in), mac);
    memcpy(tag, mac, GL_ACK_TAG_LEN);
}

static void test_ack_tag(void)
{
    const uint8_t master[6] = { 0x24, 0x6F, 0x28, 0x01, 0x02, 0x03 };
    const uint8_t pendant[6] = { 0x34, 0x85, 0x18, 0xAA, 0xBB, 0xCC };
    const uint8_t other[6] = { 0x34, 0x85, 0x18, 0xAA, 0xBB, 0xCD };
    uint8_t lmk[16], lmk2[16];
    gl_hex_decode("00112233445566778899aabbccddeeff", lmk, 16);
    gl_hex_decode("00112233445566778899aabbccddeefe", lmk2, 16);

    uint8_t in[GL_ACK_TAG_INPUT_LEN];
    gl_ack_tag_input(in, master, pendant, 6, GL_ACK_FLAG_ENCRYPTED, 0x11223344u);
    const uint8_t want[GL_ACK_TAG_INPUT_LEN] = { 'G', 'L', 'A', 'C', 'K', '3', 0x24, 0x6F, 0x28, 0x01, 0x02, 0x03,
                                                 0x34, 0x85, 0x18, 0xAA, 0xBB, 0xCC, 6, 1, 0x44, 0x33, 0x22, 0x11 };
    CHECK(memcmp(in, want, sizeof(want)) == 0, "tag input layout");

    uint8_t tag[GL_ACK_TAG_LEN], t2[GL_ACK_TAG_LEN];
    make_tag(lmk, master, pendant, 6, 1, 0x11223344u, tag);
    make_tag(lmk, master, pendant, 6, 1, 0x11223344u, t2);
    CHECK(memcmp(tag, t2, GL_ACK_TAG_LEN) == 0, "same inputs, different tag");
    make_tag(lmk2, master, pendant, 6, 1, 0x11223344u, t2);
    CHECK(memcmp(tag, t2, GL_ACK_TAG_LEN) != 0, "other LMK, same tag");
    make_tag(lmk, master, other, 6, 1, 0x11223344u, t2);
    CHECK(memcmp(tag, t2, GL_ACK_TAG_LEN) != 0, "other pendant, same tag");
    make_tag(lmk, master, pendant, 7, 1, 0x11223344u, t2);
    CHECK(memcmp(tag, t2, GL_ACK_TAG_LEN) != 0, "other channel, same tag");
    make_tag(lmk, master, pendant, 6, 1, 0x11223345u, t2);
    CHECK(memcmp(tag, t2, GL_ACK_TAG_LEN) != 0, "replayed old nonce, same tag");
    make_tag(lmk, other, pendant, 6, 1, 0x11223344u, t2);
    CHECK(memcmp(tag, t2, GL_ACK_TAG_LEN) != 0, "spoofed master MAC, same tag");
}

static void test_packets(void)
{
    CHECK(sizeof(gl_announce_t) == 7 && gl_packet_size(GL_MSG_ANNOUNCE) == 11, "announce size");
    CHECK(sizeof(gl_ack_t) == 20 && gl_packet_size(GL_MSG_ACK) == 24, "ack size");
    CHECK(gl_packet_size(GL_MSG_WINDOW_FRAG) == 250, "window frag size %zu", gl_packet_size(GL_MSG_WINDOW_FRAG));
    CHECK(gl_packet_size(GL_MSG_MODEL_ACK + 1) == 0, "unknown type has a size");
    CHECK(gl_packet_size(GL_MSG_MODEL_CHUNK) == 4 + 209 && gl_packet_size(GL_MSG_MODEL_BEGIN) == 4 + 40 &&
              gl_packet_size(GL_MSG_MODEL_END) == 4 + 4 && gl_packet_size(GL_MSG_MODEL_ACK) == 4 + 10,
          "model transfer sizes");

    gl_espnow_packet_t p;
    memset(&p, 0, sizeof(p));
    p.magic = GL_ESPNOW_MAGIC;
    p.version = GL_ESPNOW_VERSION;
    p.type = GL_MSG_ACK;
    CHECK(gl_packet_is_valid((const uint8_t *)&p, 24), "valid ACK rejected");
    CHECK(!gl_packet_is_valid((const uint8_t *)&p, 23), "short ACK accepted");
    p.version = 2;
    CHECK(!gl_packet_is_valid((const uint8_t *)&p, 24), "v2 accepted by v3");
    p.version = GL_ESPNOW_VERSION;
    p.type = GL_MSG_ANNOUNCE;
    CHECK(!gl_packet_is_valid((const uint8_t *)&p, 6), "v2-sized ANNOUNCE accepted");
}

int main(void)
{
    test_scan();
    test_ack_tag();
    test_packets();
    if (failures) {
        printf("test_master_chan_scan: %d FAILURES\n", failures);
        return 1;
    }
    printf("test_master_chan_scan: OK (channel search, router change, master off, wrap, ACK tag, v3 sizes)\n");
    return 0;
}

/*
 * Host test of the master's offline queue (offline_queue.c): critical
 * first, bounded rings that drop the oldest, one message in flight until
 * its PUBACK, re-sent after a disconnect or a PUBACK timeout. Includes a
 * simulated outage: falls and windows produced while offline all go out,
 * critical ones first, once the connection comes back.
 *
 *   gcc -std=c11 -Wall -Wextra -Werror -Imaster/main \
 *       tests_host/test_master_queue.c master/main/offline_queue.c \
 *       -o /tmp/test_master_queue && /tmp/test_master_queue
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "offline_queue.h"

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

static glq_t q; /* ~28 KB: static, like on the board */

static void push_str(glq_class_t cls, const char *s)
{
    CHECK(glq_push(&q, cls, s, strlen(s)), "push %s", s);
}

/* Takes the next message, "publishes" it with msg_id and acks it. */
static int send_and_ack(uint32_t now, int msg_id, char *out, size_t cap)
{
    size_t len = 0;
    const char *m = glq_next(&q, now, &len);
    if (m == NULL) {
        return 0;
    }
    snprintf(out, cap, "%.*s", (int)len, m);
    glq_mark_sent(&q, msg_id, now);
    CHECK(glq_on_ack(&q, msg_id), "ack %d", msg_id);
    return 1;
}

static void test_priority_and_order(void)
{
    glq_init(&q);
    push_str(GLQ_BULK, "W1");
    push_str(GLQ_CRITICAL, "C1");
    push_str(GLQ_BULK, "W2");
    push_str(GLQ_CRITICAL, "C2");
    const char *want[] = { "C1", "C2", "W1", "W2" };
    char got[32];
    for (int i = 0; i < 4; i++) {
        CHECK(send_and_ack(0, 100 + i, got, sizeof(got)) && strcmp(got, want[i]) == 0, "order[%d] = %s", i, got);
    }
    size_t len;
    CHECK(glq_next(&q, 0, &len) == NULL, "queue not empty");
}

static void test_one_in_flight(void)
{
    glq_init(&q);
    push_str(GLQ_CRITICAL, "C1");
    push_str(GLQ_CRITICAL, "C2");
    size_t len;
    const char *m = glq_next(&q, 0, &len);
    CHECK(m != NULL && len == 2 && memcmp(m, "C1", 2) == 0, "first");
    glq_mark_sent(&q, 7, 0);
    CHECK(glq_next(&q, 100, &len) == NULL, "second handed out before PUBACK");
    CHECK(!glq_on_ack(&q, 8), "wrong msg_id acked");
    CHECK(glq_on_ack(&q, 7), "right msg_id not acked");
    m = glq_next(&q, 200, &len);
    CHECK(m != NULL && memcmp(m, "C2", 2) == 0, "second after PUBACK");

    /* A critical one arriving while a window is in flight waits for it. */
    glq_init(&q);
    push_str(GLQ_BULK, "W1");
    m = glq_next(&q, 0, &len);
    glq_mark_sent(&q, 1, 0);
    push_str(GLQ_CRITICAL, "C9");
    CHECK(glq_next(&q, 10, &len) == NULL, "jumped the in-flight window");
    glq_on_ack(&q, 1);
    m = glq_next(&q, 20, &len);
    CHECK(m != NULL && memcmp(m, "C9", 2) == 0, "critical after the window");
}

static void test_failures_and_retries(void)
{
    size_t len;
    glq_init(&q);
    push_str(GLQ_CRITICAL, "C1");

    /* publish failed (esp-mqtt returned -1): handed out again at once */
    glq_next(&q, 0, &len);
    glq_mark_sent(&q, -1, 0);
    const char *m = glq_next(&q, 1, &len);
    CHECK(m != NULL && memcmp(m, "C1", 2) == 0, "not retried after publish failure");

    /* disconnect while waiting for the PUBACK: back to pending */
    glq_mark_sent(&q, 5, 1);
    glq_on_disconnect(&q);
    m = glq_next(&q, 2, &len);
    CHECK(m != NULL && memcmp(m, "C1", 2) == 0, "not retried after disconnect");
    glq_mark_sent(&q, 6, 2);
    CHECK(!glq_on_ack(&q, 5), "stale PUBACK accepted");

    /* no PUBACK for GLQ_INFLIGHT_TIMEOUT_MS: re-sent (wrapping uint32 clock) */
    glq_init(&q);
    push_str(GLQ_CRITICAL, "C2");
    uint32_t t0 = 0xFFFFF000u;
    glq_next(&q, t0, &len);
    glq_mark_sent(&q, 9, t0);
    CHECK(glq_next(&q, t0 + GLQ_INFLIGHT_TIMEOUT_MS - 1, &len) == NULL, "re-sent before the timeout");
    m = glq_next(&q, t0 + GLQ_INFLIGHT_TIMEOUT_MS, &len);
    CHECK(m != NULL && memcmp(m, "C2", 2) == 0, "not re-sent after the timeout");
    glq_mark_sent(&q, 10, t0 + GLQ_INFLIGHT_TIMEOUT_MS);
    CHECK(!glq_on_ack(&q, 9) && glq_on_ack(&q, 10), "only the latest msg_id counts");
}

static void test_bounds(void)
{
    glq_init(&q);
    char s[32];
    for (unsigned i = 0; i < GLQ_CRIT_SLOTS + 3; i++) {
        snprintf(s, sizeof(s), "C%u", i);
        push_str(GLQ_CRITICAL, s);
    }
    CHECK(glq_count(&q, GLQ_CRITICAL) == GLQ_CRIT_SLOTS && q.dropped_crit == 3, "crit bound");
    char got[32];
    send_and_ack(0, 1, got, sizeof(got));
    CHECK(strcmp(got, "C3") == 0, "oldest not dropped first: %s", got);

    static char big[GLQ_BULK_MAX_LEN + 1];
    memset(big, 'x', sizeof(big));
    CHECK(!glq_push(&q, GLQ_BULK, big, sizeof(big)) && q.too_big == 1, "oversized window accepted");
    CHECK(!glq_push(&q, GLQ_CRITICAL, big, GLQ_CRIT_MAX_LEN + 1) && q.too_big == 2, "oversized event accepted");
    CHECK(glq_push(&q, GLQ_BULK, big, GLQ_BULK_MAX_LEN), "max-size window rejected");

    /* Dropping the message that is in flight: its late PUBACK must not remove another one. */
    glq_init(&q);
    for (unsigned i = 0; i < GLQ_BULK_SLOTS; i++) {
        snprintf(s, sizeof(s), "W%u", i);
        push_str(GLQ_BULK, s);
    }
    size_t len;
    glq_next(&q, 0, &len); /* W0 in flight */
    glq_mark_sent(&q, 50, 0);
    push_str(GLQ_BULK, "W_new"); /* full: W0 dropped */
    CHECK(!glq_on_ack(&q, 50), "PUBACK of a dropped message removed another one");
    CHECK(glq_count(&q, GLQ_BULK) == GLQ_BULK_SLOTS, "count %zu", glq_count(&q, GLQ_BULK));
    send_and_ack(1, 51, got, sizeof(got));
    CHECK(strcmp(got, "W1") == 0, "after drop: %s", got);
}

/* 10 minutes offline: 3 SOS repeats, 2 falls, 5 windows, then reconnection. */
static void test_outage(void)
{
    glq_init(&q);
    const char *events[] = { "sos#1", "sos#2", "sos#3", "fall#1", "fall#2" };
    for (int i = 0; i < 5; i++) {
        char w[16];
        snprintf(w, sizeof(w), "win#%d", i);
        push_str(GLQ_BULK, w);
        push_str(GLQ_CRITICAL, events[i]);
    }
    char got[32];
    int msg_id = 1, sent = 0, crit_seen = 0;
    bool window_before_critical = false;
    while (send_and_ack(600000, msg_id++, got, sizeof(got))) {
        sent++;
        if (strncmp(got, "win", 3) == 0 && crit_seen < 5) {
            window_before_critical = true;
        } else if (strncmp(got, "win", 3) != 0) {
            crit_seen++;
        }
    }
    CHECK(crit_seen == 5, "critical delivered %d/5", crit_seen);
    CHECK(!window_before_critical, "a window went before a critical event");
    CHECK(sent == 5 + (int)GLQ_BULK_SLOTS && q.dropped_bulk == 5 - GLQ_BULK_SLOTS,
          "sent %d, dropped windows %u (ring of %u)", sent, (unsigned)q.dropped_bulk, (unsigned)GLQ_BULK_SLOTS);
}

int main(void)
{
    test_priority_and_order();
    test_one_in_flight();
    test_failures_and_retries();
    test_bounds();
    test_outage();
    if (failures) {
        printf("test_master_queue: %d FAILURES\n", failures);
        return 1;
    }
    printf("test_master_queue: OK (priority, in-flight/PUBACK, retries, bounds, offline outage, %zu bytes RAM)\n",
           sizeof(glq_t));
    return 0;
}

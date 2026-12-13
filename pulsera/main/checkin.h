/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Wearer confirmation ("are you OK?") for doubtful falls seen only by the AI.
 *
 * When the state machine rejected an impact but the on-pendant model says it
 * was a fall with a probability between EDGE_AI_THRESHOLD and the urgent
 * threshold, the pendant does not alert straight away: it beeps for
 * CHECKIN_WINDOW_MS and a short press means "I'm OK" (a checkin_ok event goes
 * out and nothing is latched). No answer -> the alert is raised as before
 * (ai_fall, latched). Same rule in the cloud (NICECATCH_CHECKIN_S).
 *
 * Safety invariants (tested in tests_host/test_checkin.c):
 *   - a fall the state machine confirmed and the SOS never go through here;
 *   - probability >= urgent threshold alerts at once;
 *   - without a buzzer (CONFIG_NICECATCH_BUZZER_GPIO < 0) there is no check-in:
 *     nobody would hear the question, so the AI alert is raised at once;
 *   - only a short press during the window cancels; silence always alerts.
 *
 * Pure logic, no ESP-IDF: the buzzer pin is driven by buzzer.c from
 * checkin_buzzer_on().
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define CHECKIN_URGENT_PROBABILITY 0.95f /* same as NICECATCH_UMBRAL_URGENTE in the cloud */
#define CHECKIN_BEEP_ON_MS 200u
#define CHECKIN_BEEP_PERIOD_MS 1000u
/* After a check-in ends, short presses are ignored for this long: a late "I'm OK"
 * must not pause fall detection (the short press is also the wear toggle). */
#define CHECKIN_GUARD_MS 60000u

typedef enum {
    CHECKIN_IGNORE = 0, /* not a fall for the AI: nothing to do */
    CHECKIN_ALERT_NOW,  /* urgent, or check-in disabled/busy: latch and send ai_fall now */
    CHECKIN_ASK,        /* check-in started: beep and wait for the wearer */
} checkin_start_t;

typedef enum {
    CHECKIN_PENDING = 0, /* nothing new (or no check-in running) */
    CHECKIN_WEARER_OK,   /* short press during the window: send checkin_ok, no alert */
    CHECKIN_NO_ANSWER,   /* window over: latch and send ai_fall */
} checkin_result_t;

/* window_ms == 0 disables the check-in (no buzzer). */
void checkin_init(uint32_t window_ms);

checkin_start_t checkin_on_ai(bool fall, float probability, uint32_t now_ms);

/* Call every loop. short_press: the button produced a short press this loop
 * (the caller must not also use it as the wear toggle while checkin_active()). */
checkin_result_t checkin_service(uint32_t now_ms, bool short_press);

bool checkin_active(void);

/* True while asking or within CHECKIN_GUARD_MS after it ended: the caller must not
 * use a short press as the wear toggle then. */
bool checkin_owns_button(uint32_t now_ms);

/* Abort without a result (a real fall or a reset arrived meanwhile). */
void checkin_cancel(void);

bool checkin_buzzer_on(uint32_t now_ms);

#ifdef __cplusplus
}
#endif

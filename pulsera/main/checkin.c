/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See checkin.h.
 */
#include "checkin.h"

static uint32_t s_window_ms;
static bool s_active;
static uint32_t s_start_ms;
static bool s_guard;
static uint32_t s_end_ms;
static uint32_t s_last_ms; /* last time seen, so a cancel can arm the guard */

static void finish(uint32_t now_ms)
{
    s_active = false;
    s_guard = true;
    s_end_ms = now_ms;
}

void checkin_init(uint32_t window_ms)
{
    s_window_ms = window_ms;
    s_active = false;
    s_guard = false;
}

checkin_start_t checkin_on_ai(bool fall, float probability, uint32_t now_ms)
{
    s_last_ms = now_ms;
    if (!fall) {
        return CHECKIN_IGNORE;
    }
    if (probability >= CHECKIN_URGENT_PROBABILITY || s_window_ms == 0 || s_active) {
        return CHECKIN_ALERT_NOW; /* urgent, nobody can hear the question, or already asking */
    }
    s_active = true;
    s_start_ms = now_ms;
    return CHECKIN_ASK;
}

checkin_result_t checkin_service(uint32_t now_ms, bool short_press)
{
    s_last_ms = now_ms;
    if (!s_active) {
        return CHECKIN_PENDING;
    }
    if (short_press) {
        finish(now_ms);
        return CHECKIN_WEARER_OK;
    }
    if ((uint32_t)(now_ms - s_start_ms) >= s_window_ms) { /* wraps fine at 2^32 ms */
        finish(now_ms);
        return CHECKIN_NO_ANSWER;
    }
    return CHECKIN_PENDING;
}

bool checkin_active(void)
{
    return s_active;
}

void checkin_cancel(void)
{
    if (s_active) {
        /* the wearer may still answer the question that was cancelled: that late short press
         * must not be taken as "pause detection" either */
        finish(s_last_ms);
    }
    s_active = false;
}

bool checkin_owns_button(uint32_t now_ms)
{
    if (s_active) {
        return true;
    }
    if (s_guard && (uint32_t)(now_ms - s_end_ms) < CHECKIN_GUARD_MS) {
        return true;
    }
    s_guard = false;
    return false;
}

bool checkin_buzzer_on(uint32_t now_ms)
{
    return s_active && ((uint32_t)(now_ms - s_start_ms) % CHECKIN_BEEP_PERIOD_MS) < CHECKIN_BEEP_ON_MS;
}

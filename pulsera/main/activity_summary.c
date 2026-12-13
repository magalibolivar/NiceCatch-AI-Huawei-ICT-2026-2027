/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See activity_summary.h. Plain C99 + libm, no ESP-IDF.
 *
 * Signals (100 Hz):
 *   svm     = |a| in g
 *   mean1s  = low-pass of svm, ~1 s           (what |a| is "around")
 *   fast    = low-pass of svm, ~30 ms          (svm without sensor noise)
 *   dyn     = |svm - mean1s|                    -> activity_mg (minute mean)
 *   grav    = low-pass of a, ~0.5 s             -> posture vs. the "up" reference
 * Steps: peaks of (fast - mean1s) >= AS_STEP_MIN_MG, at least 0.3 s apart, counted only
 * inside a bout of >= AS_BOUT_MIN_STEPS peaks with steady intervals (0.3-1.5 s, each
 * within 0.6x-1.4x of the previous one). That leaves out single bumps, gestures and
 * the irregular shaking of a bus. On a neck pendant one step = one vertical peak.
 */
#include "activity_summary.h"

#include <math.h>
#include <string.h>

#define FS_HZ          100.0f
#define A_MEAN1S       0.01f  /* ~1 s at 100 Hz */
#define A_FAST         0.30f  /* ~30 ms */
#define A_GRAV         0.02f  /* ~0.5 s */
#define A_UP_LEARN     0.02f  /* per counted step */
#ifndef STEP_MIN_MS
#define STEP_MIN_MS    300u
#endif
#ifndef STEP_MAX_MS
#define STEP_MAX_MS    1500u
#endif
#ifndef REG_HI_X10
#define REG_HI_X10     14u /* next interval at most 1.4x the previous */
#endif
#ifndef REG_LO_X10
#define REG_LO_X10     6u  /* ... and at least 0.6x */
#endif
#define SEC_MIN_SAMPLES 50u   /* a second counts if at least half of it was sampled */
#define COS_UPRIGHT    0.81915204f /* cos 35 deg */
#define COS_RECLINED   0.5f        /* cos 60 deg */

typedef struct {
    bool started;
    /* filters */
    float mean1s, fast, grav[3];
    float up[3];
    bool up_learned;
    /* peak detection */
    float sig_prev, sig_prev2;
    uint32_t ts_prev;
    uint32_t last_peak_ms;
    bool have_peak;
    uint32_t last_int_ms;
    uint32_t bout_n;
    uint32_t total_steps;
    /* current second */
    uint32_t sec_idx;
    uint32_t sec_n;
    double sec_sum, sec_sumsq;
    /* posture state machine (per second) */
    uint8_t posture_now;
    uint32_t lying_run, upright_run;
    bool in_bed;
    /* current minute */
    uint32_t min_end_ms;
    bool min_set;
    double dyn_sum_mg;
    uint32_t n;
    uint32_t steps;
    uint32_t still_s, lying_s, cover_s, rises;
    uint32_t post_count[3];
    float std_min_mg;
} as_state_t;

static as_state_t s;

static void norm3(float v[3])
{
    float m = sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
    if (m > 1e-6f) {
        v[0] /= m;
        v[1] /= m;
        v[2] /= m;
    }
}

static void reset_minute(void)
{
    s.dyn_sum_mg = 0.0;
    s.n = 0;
    s.steps = 0;
    s.still_s = s.lying_s = s.cover_s = s.rises = 0;
    s.post_count[0] = s.post_count[1] = s.post_count[2] = 0;
    s.std_min_mg = 1e9f;
}

void activity_summary_init(const float up_ref[3])
{
    memset(&s, 0, sizeof(s));
    if (up_ref != NULL) {
        s.up[0] = up_ref[0];
        s.up[1] = up_ref[1];
        s.up[2] = up_ref[2];
    } else {
        s.up[0] = 1.0f;
    }
    norm3(s.up);
    s.posture_now = AS_POSTURE_NONE;
    reset_minute();
}

static uint8_t posture_of_grav(void)
{
    float g[3] = { s.grav[0], s.grav[1], s.grav[2] };
    norm3(g);
    float c = g[0] * s.up[0] + g[1] * s.up[1] + g[2] * s.up[2];
    if (c >= COS_UPRIGHT) {
        return AS_POSTURE_UPRIGHT;
    }
    return c >= COS_RECLINED ? AS_POSTURE_RECLINED : AS_POSTURE_LYING;
}

/* Closes the second in progress (it belongs to the current minute). */
static void close_second(void)
{
    if (s.sec_n >= SEC_MIN_SAMPLES) {
        double mean = s.sec_sum / s.sec_n;
        double var = s.sec_sumsq / s.sec_n - mean * mean;
        float std_mg = (float)(sqrt(var > 0.0 ? var : 0.0) * 1000.0);
        s.cover_s++;
        if (std_mg < AS_STILL_STD_MG) {
            s.still_s++;
        }
        if (std_mg < s.std_min_mg) {
            s.std_min_mg = std_mg;
        }
        uint8_t p = posture_of_grav();
        s.posture_now = p;
        s.post_count[p]++;
        if (p == AS_POSTURE_LYING) {
            s.lying_s++;
            s.upright_run = 0;
            if (++s.lying_run >= AS_IN_BED_S) {
                s.in_bed = true;
            }
        } else if (p == AS_POSTURE_UPRIGHT) {
            s.lying_run = 0;
            if (++s.upright_run >= AS_GOT_UP_S && s.in_bed) {
                s.rises++;
                s.in_bed = false;
            }
        } else {
            s.upright_run = 0; /* reclined: neither down nor up */
        }
    }
    s.sec_n = 0;
    s.sec_sum = s.sec_sumsq = 0.0;
}

static void add_steps(uint32_t k)
{
    s.steps += k;
    s.total_steps += k;
    /* Walking means upright: refine "up" with the current gravity direction. The first confirmed
     * bout takes it as is (the default axis may be wrong for this mount); later ones only nudge it. */
    float g[3] = { s.grav[0], s.grav[1], s.grav[2] };
    norm3(g);
    if (!s.up_learned) {
        s.up[0] = g[0];
        s.up[1] = g[1];
        s.up[2] = g[2];
        s.up_learned = true;
        return;
    }
    for (uint32_t j = 0; j < k; j++) {
        for (int i = 0; i < 3; i++) {
            s.up[i] += A_UP_LEARN * (g[i] - s.up[i]);
        }
    }
    norm3(s.up);
    s.up_learned = true;
}

static void on_peak(float value_g, uint32_t t_ms)
{
    if (value_g * 1000.0f < AS_STEP_MIN_MG) {
        return;
    }
    if (s.up_learned && s.posture_now == AS_POSTURE_LYING) {
        /* Nobody walks lying down: turning in bed is not steps. Only once "up" was learned while
         * walking -- with a wrong default (other mount) walking would look like lying, and a
         * regular bout is itself the evidence that the wearer is upright. */
        s.have_peak = false;
        return;
    }
    if (!s.have_peak) {
        s.have_peak = true;
        s.last_peak_ms = t_ms;
        s.bout_n = 1;
        s.last_int_ms = 0;
        return;
    }
    uint32_t dt = t_ms - s.last_peak_ms;
    if (dt < STEP_MIN_MS) {
        return; /* too close: same step (double bump) */
    }
    s.last_peak_ms = t_ms;
    if (dt > STEP_MAX_MS) {
        s.bout_n = 1; /* pause: a new bout starts here */
        s.last_int_ms = 0;
        return;
    }
    if (s.last_int_ms != 0 && (dt * 10u > s.last_int_ms * REG_HI_X10 || dt * 10u < s.last_int_ms * REG_LO_X10)) {
        s.bout_n = 2; /* irregular: restart the bout from the previous peak */
        s.last_int_ms = dt;
        return;
    }
    s.last_int_ms = dt;
    s.bout_n++;
    if (s.bout_n == AS_BOUT_MIN_STEPS) {
        add_steps(AS_BOUT_MIN_STEPS); /* the bout is real: its first steps count too */
    } else if (s.bout_n > AS_BOUT_MIN_STEPS) {
        add_steps(1);
    }
}

void activity_summary_push(float ax_g, float ay_g, float az_g, uint32_t ts_ms)
{
    float svm = sqrtf(ax_g * ax_g + ay_g * ay_g + az_g * az_g);
    if (!s.started) {
        s.started = true;
        s.mean1s = s.fast = svm;
        s.grav[0] = ax_g;
        s.grav[1] = ay_g;
        s.grav[2] = az_g;
        s.sec_idx = ts_ms / 1000u;
        s.sig_prev = s.sig_prev2 = 0.0f;
        s.ts_prev = ts_ms;
    }
    if (!s.min_set) {
        s.min_end_ms = (ts_ms / 60000u + 1u) * 60000u;
        s.min_set = true;
    }
    if (ts_ms / 1000u != s.sec_idx) {
        close_second();
        s.sec_idx = ts_ms / 1000u;
    }

    s.mean1s += A_MEAN1S * (svm - s.mean1s);
    s.fast += A_FAST * (svm - s.fast);
    s.grav[0] += A_GRAV * (ax_g - s.grav[0]);
    s.grav[1] += A_GRAV * (ay_g - s.grav[1]);
    s.grav[2] += A_GRAV * (az_g - s.grav[2]);

    s.dyn_sum_mg += fabsf(svm - s.mean1s) * 1000.0f;
    s.n++;
    s.sec_n++;
    s.sec_sum += svm;
    s.sec_sumsq += (double)svm * svm;

    float sig = s.fast - s.mean1s;
    if (s.sig_prev > s.sig_prev2 && s.sig_prev >= sig) {
        on_peak(s.sig_prev, s.ts_prev);
    }
    s.sig_prev2 = s.sig_prev;
    s.sig_prev = sig;
    s.ts_prev = ts_ms;
}

bool activity_summary_tick(uint32_t ts_ms, as_minute_t *out)
{
    if (!s.min_set) {
        s.min_end_ms = (ts_ms / 60000u + 1u) * 60000u;
        s.min_set = true;
        return false;
    }
    if (ts_ms < s.min_end_ms) {
        return false;
    }
    /* The open second belongs to this minute if it started before its end. */
    if (s.sec_n > 0 && s.sec_idx * 1000u < s.min_end_ms) {
        close_second();
    }
    memset(out, 0, sizeof(*out));
    double act = s.n ? s.dyn_sum_mg / s.n : 0.0;
    out->activity_mg = (uint16_t)(act > 65535.0 ? 65535.0 : act + 0.5);
    out->steps = (uint8_t)(s.steps > 255u ? 255u : s.steps);
    out->still_s = (uint8_t)(s.still_s > 60u ? 60u : s.still_s);
    out->lying_s = (uint8_t)(s.lying_s > 60u ? 60u : s.lying_s);
    out->coverage_s = (uint8_t)(s.cover_s > 60u ? 60u : s.cover_s);
    out->std_min_mg = s.cover_s ? (uint8_t)(s.std_min_mg > 255.0f ? 255.0f : s.std_min_mg + 0.5f) : 0u;
    uint8_t dom = AS_POSTURE_NONE;
    uint32_t best = 0;
    for (uint8_t p = 0; p < 3; p++) {
        if (s.post_count[p] > best) {
            best = s.post_count[p];
            dom = p;
        }
    }
    uint32_t r = s.rises > 15u ? 15u : s.rises;
    out->posture = (uint8_t)(dom | (r << 4));
    reset_minute();
    s.min_end_ms += 60000u;
    return true;
}

uint32_t activity_summary_total_steps(void)
{
    return s.total_steps;
}

uint8_t activity_summary_current_posture(void)
{
    return s.posture_now;
}

bool activity_summary_up_learned(void)
{
    return s.up_learned;
}

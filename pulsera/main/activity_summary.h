/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Per-minute activity summary (the "Oura-like" metrics phase 1, IMU only).
 *
 * The pendant already reads the MPU-6050 at 100 Hz for the fall detector. This
 * module turns those same samples into one small record per minute -- how much
 * the wearer moved, steps, how long they were still, posture and getting up
 * from lying -- so the cloud can build daily metrics (activity, rest at night,
 * night get-ups, walking cadence) and compare each person with their own
 * last 14 days. Nothing here is a medical measurement.
 *
 * Hardware-free (no ESP-IDF headers): tests_host/activity_summary_runner.c runs
 * it on FallAllD neck recordings, tests_host/test_activity_summary.py checks it.
 *
 * Usage, from the 100 Hz loop:
 *   activity_summary_init(NULL);                       once (and when re-armed)
 *   activity_summary_push(ax, ay, az, ts_ms);          every sample read (g)
 *   while (activity_summary_tick(ts_ms, &m)) { ... }   every loop, also while paused
 * A minute with no samples (paused / sensor error) still closes, with coverage_s = 0.
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define AS_POSTURE_UPRIGHT  0u /* within 35 deg of the "up" reference */
#define AS_POSTURE_RECLINED 1u /* 35..60 deg */
#define AS_POSTURE_LYING    2u /* more than 60 deg */
#define AS_POSTURE_NONE     3u /* no samples this minute */

/* Thresholds, chosen on FallAllD neck (young adults, docs/experimentos/metricas_actividad.md);
 * to re-tune with our own recordings (dataset/PROTOCOLO_GRABACION.md, F8). */
#ifndef AS_STILL_STD_MG
#define AS_STILL_STD_MG   15.0f /* a second is "still" if the std of |a| is below this */
#endif
#ifndef AS_STEP_MIN_MG
#define AS_STEP_MIN_MG    80.0f /* a step peak must rise at least this much over the 1 s mean */
#endif
#ifndef AS_BOUT_MIN_STEPS
#define AS_BOUT_MIN_STEPS 6u    /* steps only count inside a regular bout of at least 6 */
#endif
#ifndef AS_IN_BED_S
#define AS_IN_BED_S       30u /* lying this long = "in bed" */
#endif
#ifndef AS_GOT_UP_S
#define AS_GOT_UP_S       10u /* upright this long after "in bed" = one get-up */
#endif

typedef struct {
    uint16_t activity_mg; /* mean |(|a| - 1 s mean of |a|)| in mg: 0 still, ~100-300 walking */
    uint8_t steps;        /* steps closed this minute (capped at 255) */
    uint8_t still_s;      /* seconds with std(|a|) < AS_STILL_STD_MG */
    uint8_t posture;      /* low nibble: dominant AS_POSTURE_*; high nibble: get-ups (0..15) */
    uint8_t lying_s;      /* seconds lying */
    uint8_t std_min_mg;   /* lowest 1 s std of |a| this minute, mg (capped at 255): very low for
                             a long time and no posture change = probably not worn */
    uint8_t coverage_s;   /* seconds with samples (60 = full minute) */
} as_minute_t;

/* up_ref: gravity direction (any length) when the wearer stands, in sensor axes. NULL = +X
 * (FallAllD neck and the current pendant mount). Re-learned while walking. */
void activity_summary_init(const float up_ref[3]);

void activity_summary_push(float ax_g, float ay_g, float az_g, uint32_t ts_ms);

/* Closes the current minute once ts_ms reaches its end. Returns true and fills *out for
 * each closed minute (call in a loop: a long gap closes several). */
bool activity_summary_tick(uint32_t ts_ms, as_minute_t *out);

/* For tests and the per-window runner. */
uint32_t activity_summary_total_steps(void);
uint8_t activity_summary_current_posture(void); /* posture of the last full second */
bool activity_summary_up_learned(void);         /* the "up" reference was refined while walking */

#ifdef __cplusplus
}
#endif

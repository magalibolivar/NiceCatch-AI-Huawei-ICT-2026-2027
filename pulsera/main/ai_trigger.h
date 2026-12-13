/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Second window trigger for the AI (hardware-free; reference: modelo/disparador_ia.py, same results
 * sample by sample — tests_host/test_ai_trigger.py).
 *
 * The fall state machine misses falls with no clear free fall, a late impact or a small peak: no window,
 * so the AI never sees them (99 of 733 FallAllD falls). This trigger only adds WINDOWS for the AI; it never
 * alarms by itself. The pendant (and the cloud) alert on those windows only if the CNN gives p >= 0.9.
 *
 *   A) shadow state machine: free fall < 0.7 g (3 samples), then up to 2 s for an impact >= 2.2 g,
 *      then busy 2.5 s (like the real machine);
 *   B) impact >= 2.5 g with rotation >= 150 dps within +-0.5 s, no free fall required; the impact is the
 *      peak of the next 0.2 s; then ignores 2.5 s.
 *   Any candidate within 1 s of a real-machine impact (it already has a window) or of a previous candidate
 *   is dropped (without this, B alone would make ~7x more windows).
 *
 * A candidate is reported 2.5 s after its impact (when sample impact+249 arrives), when its window (1.5 s before + 2.5 s after) is complete.
 * Out of sample on FallAllD (leave-one-person-out, t2 = 0.9 fixed): recall 82.8 % -> 93.7 %,
 * false alarms 29 -> 36 ADL trials, +14.7 windows/h of ADL (docs/experimentos/segundo_disparador.md).
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define AI_TRIGGER_PROB_THRESHOLD 0.9f /* alert threshold for windows from this trigger */

/** Restart (detection activated / boot). The next sample pushed is index 0. */
void ai_trigger_reset(void);

/** The real state machine detected an impact at sample abs_index (as counted by ai_trigger_push). */
void ai_trigger_on_base_impact(uint32_t abs_index);

/** Push one sample (|accel| in g, |gyro| in dps). Returns true when a candidate's window is complete:
 *  *impact_index = its impact sample (the last 250 samples are after it). At most one per call. */
bool ai_trigger_push(float svm_g, float gyro_dps, uint32_t *impact_index);

/** Samples pushed so far (absolute index of the next one). */
uint32_t ai_trigger_count(void);

#ifdef __cplusplus
}
#endif

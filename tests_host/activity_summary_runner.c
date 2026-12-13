/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Runs pulsera/main/activity_summary.c on signals read from stdin and prints what it saw.
 *
 * Input (little-endian), repeated until EOF:
 *   uint32 n_samples, uint8 mode, then n_samples x 3 float32 (ax, ay, az in g, 100 Hz)
 * mode 0 ("window"): fresh state, ts from 0; at the end the partial minute is closed and one line is
 *   printed:  W steps posture_end lying_s still_s coverage_s activity_mg std_min_mg up_learned
 * mode 1 ("stream"): fresh state, ts from 0, one line per closed minute (the last partial one too):
 *   M activity_mg steps still_s posture rises lying_s std_min_mg coverage_s
 *   A gap is a run of samples with ax = ay = az = NaN: they are not pushed (pendant paused).
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "activity_summary.h"

static void print_min(const as_minute_t *m)
{
    printf("M %u %u %u %u %u %u %u %u\n", m->activity_mg, m->steps, m->still_s, m->posture & 0x0f,
           m->posture >> 4, m->lying_s, m->std_min_mg, m->coverage_s);
}

int main(void)
{
    uint32_t n;
    uint8_t mode;
    while (fread(&n, 4, 1, stdin) == 1 && fread(&mode, 1, 1, stdin) == 1) {
        float *x = malloc((size_t)n * 3 * sizeof(float));
        if (x == NULL || fread(x, sizeof(float), (size_t)n * 3, stdin) != (size_t)n * 3) {
            fprintf(stderr, "short input\n");
            return 1;
        }
        activity_summary_init(NULL);
        as_minute_t m;
        uint32_t ts = 0;
        for (uint32_t i = 0; i < n; i++, ts += 10) {
            if (!isnan(x[3 * i])) {
                activity_summary_push(x[3 * i], x[3 * i + 1], x[3 * i + 2], ts);
            }
            while (activity_summary_tick(ts, &m)) {
                if (mode == 1) {
                    print_min(&m);
                }
            }
        }
        uint8_t post_end = activity_summary_current_posture();
        uint32_t last = n ? ts - 10u : 0u; /* ts of the last sample */
        uint32_t end = (last / 60000u + 1u) * 60000u;
        while (activity_summary_tick(end, &m)) {
            if (mode == 1) {
                print_min(&m);
            } else {
                printf("W %u %u %u %u %u %u %u %d\n", activity_summary_total_steps(), post_end, m.lying_s, m.still_s,
                       m.coverage_s, m.activity_mg, m.std_min_mg, activity_summary_up_learned() ? 1 : 0);
            }
        }
        fflush(stdout);
        free(x);
    }
    return 0;
}

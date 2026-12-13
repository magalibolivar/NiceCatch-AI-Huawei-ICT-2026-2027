/*
 * Runs pulsera/main/ai_trigger.c over trials read from stdin (binary):
 *   per trial: u32 n, u32 nbase, u32 base[nbase], float svm[n], float gyro[n]
 * and prints one line per trial: the candidate impact indices it reports.
 * The real machine's impacts are fed at their sample, as the firmware does (after pushing that sample).
 */
#include <stdio.h>
#include <stdlib.h>

#include "ai_trigger.h"

static int rd(void *p, size_t sz, size_t n)
{
    return fread(p, sz, n, stdin) == n;
}

int main(void)
{
    uint32_t n, nb;
    while (rd(&n, 4, 1) && rd(&nb, 4, 1)) {
        uint32_t *base = malloc((nb + 1) * 4);
        float *svm = malloc(n * 4), *gyro = malloc(n * 4);
        if (!rd(base, 4, nb) || !rd(svm, 4, n) || !rd(gyro, 4, n)) {
            return 2;
        }
        ai_trigger_reset();
        uint32_t bi = 0;
        int first = 1;
        for (uint32_t k = 0; k < n; k++) {
            uint32_t j;
            int got = ai_trigger_push(svm[k], gyro[k], &j);
            while (bi < nb && base[bi] == k) { /* the machine reports its impact at that sample */
                ai_trigger_on_base_impact(base[bi++]);
            }
            if (got) {
                printf(first ? "%u" : " %u", j);
                first = 0;
            }
        }
        printf("\n");
        free(base);
        free(svm);
        free(gyro);
    }
    return 0;
}

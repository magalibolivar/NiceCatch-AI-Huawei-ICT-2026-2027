/*
 * SPDX-License-Identifier: CC0-1.0
 * Second window trigger for the AI: see ai_trigger.h. Constants mirror modelo/disparador_ia.py.
 */
#include "ai_trigger.h"

#include <string.h>

#define WARMUP 200u
#define FF_G 0.7f
#define FF_MIN 3
#define WATCH 200u
#define IMPACT_G 2.2f
#define BUSY 250u
#define B_IMPACT_G 2.5f
#define B_GYRO_DPS 150.0f
#define B_GYRO_HALF 50u
#define B_PEAK 20u
#define B_START 200u
#define SUPPRESS 100u
#define POST 250u

#define RING 512u /* > B_GYRO_HALF * 2 + B_PEAK; power of two */
#define MAXC 8u   /* pending candidates / remembered impacts */

typedef enum { A_WARM, A_IDLE, A_FF, A_BUSY } a_state_t;

static float s_svm[RING], s_gyro[RING];
static uint32_t s_k; /* samples pushed */

static a_state_t s_a;
static int s_ff;
static uint32_t s_deadline, s_busy_until;

static uint32_t s_b_next; /* next index rule B will look at */

static uint32_t s_pend[MAXC];
static unsigned s_npend;
static uint32_t s_base[MAXC];
static unsigned s_nbase;
static uint32_t s_out[MAXC];
static unsigned s_nout;

static uint32_t dist(uint32_t a, uint32_t b)
{
    return a > b ? a - b : b - a;
}

static void remember(uint32_t *arr, unsigned *n, uint32_t v)
{
    if (*n < MAXC) {
        arr[(*n)++] = v;
    } else {
        memmove(arr, arr + 1, (MAXC - 1) * sizeof arr[0]);
        arr[MAXC - 1] = v;
    }
}

static void add_pending(uint32_t j)
{
    if (s_npend < MAXC) {
        s_pend[s_npend++] = j;
    }
}

void ai_trigger_reset(void)
{
    s_k = 0;
    s_a = A_WARM;
    s_ff = 0;
    s_b_next = B_START;
    s_npend = s_nbase = s_nout = 0;
}

uint32_t ai_trigger_count(void)
{
    return s_k;
}

void ai_trigger_on_base_impact(uint32_t abs_index)
{
    remember(s_base, &s_nbase, abs_index);
}

static void step_a(uint32_t i, float s)
{
    switch (s_a) {
    case A_WARM: /* the machine reaches IDLE at sample 200 and looks from 201 */
        if (i == WARMUP) {
            s_a = A_IDLE;
        }
        return;
    case A_BUSY:
        if (i == s_busy_until) {
            s_a = A_IDLE;
        }
        return;
    case A_IDLE:
        s_ff = (s < FF_G) ? s_ff + 1 : 0;
        if (s_ff >= FF_MIN) {
            s_ff = 0;
            s_a = A_FF;
            s_deadline = i + WATCH;
        }
        return;
    case A_FF:
        if (s >= IMPACT_G) {
            add_pending(i);
            s_a = A_BUSY;
            s_busy_until = i + BUSY;
        } else if (i >= s_deadline) {
            s_a = A_IDLE;
        }
        return;
    }
}

/* Rule B for index s_b_next, once samples up to s_b_next + 49 exist. */
static void step_b(void)
{
    while (s_b_next + B_GYRO_HALF <= s_k) {
        uint32_t i = s_b_next;
        bool hit = false;
        if (s_svm[i % RING] >= B_IMPACT_G) {
            uint32_t lo = i >= B_GYRO_HALF ? i - B_GYRO_HALF : 0;
            for (uint32_t t = lo; t < i + B_GYRO_HALF; t++) {
                if (s_gyro[t % RING] >= B_GYRO_DPS) {
                    hit = true;
                    break;
                }
            }
        }
        if (!hit) {
            s_b_next++;
            continue;
        }
        uint32_t j = i;
        float best = s_svm[i % RING];
        for (uint32_t t = i + 1; t < i + B_PEAK; t++) {
            if (s_svm[t % RING] > best) { /* first maximum, like numpy.argmax */
                best = s_svm[t % RING];
                j = t;
            }
        }
        add_pending(j);
        s_b_next = j + BUSY;
    }
}

bool ai_trigger_push(float svm_g, float gyro_dps, uint32_t *impact_index)
{
    uint32_t i = s_k;
    s_svm[i % RING] = svm_g;
    s_gyro[i % RING] = gyro_dps;
    s_k++;
    step_a(i, svm_g);
    step_b();

    /* The smallest pending impact whose window is now complete (samples up to j + 249). */
    int best = -1;
    for (unsigned p = 0; p < s_npend; p++) {
        if (s_k >= s_pend[p] + POST && (best < 0 || s_pend[p] < s_pend[best])) {
            best = (int)p;
        }
    }
    if (best < 0) {
        return false;
    }
    uint32_t j = s_pend[best];
    s_pend[best] = s_pend[--s_npend];
    for (unsigned b = 0; b < s_nbase; b++) {
        if (dist(j, s_base[b]) <= SUPPRESS) {
            return false;
        }
    }
    for (unsigned o = 0; o < s_nout; o++) {
        if (dist(j, s_out[o]) <= SUPPRESS) {
            return false;
        }
    }
    remember(s_out, &s_nout, j);
    if (impact_index) {
        *impact_index = j;
    }
    return true;
}

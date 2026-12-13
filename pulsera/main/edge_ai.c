/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See edge_ai.h. C port of nube/nicecatch/cnn.py (channels() + forward()).
 * Any change here or there must keep tests_host/test_edge_ai.py passing.
 *
 *   conv(4->8, k7) ReLU maxpool2 -> conv(8->16, k5) ReLU maxpool2 -> conv(16->16, k5) ReLU
 *   -> [mean, max] over time (32) -> dense 32->16 ReLU -> dense 16->1 -> sigmoid
 */
#include "edge_ai.h"

#include <math.h>
#include <stddef.h>

#include "edge_ai_weights.h"

static const edge_ai_weights_t s_builtin = {
    EDGE_AI_NORM_MEAN, EDGE_AI_NORM_STD, EDGE_AI_CONV1_W, EDGE_AI_CONV1_B, EDGE_AI_CONV2_W, EDGE_AI_CONV2_B,
    EDGE_AI_CONV3_W, EDGE_AI_CONV3_B, EDGE_AI_FC1_W, EDGE_AI_FC1_B, EDGE_AI_FC2_W, EDGE_AI_FC2_B,
};
static const edge_ai_weights_t *s_w = &s_builtin;
static uint32_t s_version = 1u;

const edge_ai_weights_t *edge_ai_builtin_weights(void)
{
    return &s_builtin;
}

void edge_ai_set_weights(const edge_ai_weights_t *w, uint32_t version)
{
    s_w = w ? w : &s_builtin;
    s_version = w ? version : 1u;
}

uint32_t edge_ai_weights_version(void)
{
    return s_version;
}

void edge_ai_weights_from_flat(const float *f, edge_ai_weights_t *w)
{
    w->norm_mean = f;        f += 4;
    w->norm_std = f;         f += 4;
    w->conv1_w = f;          f += 8u * 4u * 7u;
    w->conv1_b = f;          f += 8u;
    w->conv2_w = f;          f += 16u * 8u * 5u;
    w->conv2_b = f;          f += 16u;
    w->conv3_w = f;          f += 16u * 16u * 5u;
    w->conv3_b = f;          f += 16u;
    w->fc1_w = f;            f += 16u * 32u;
    w->fc1_b = f;            f += 16u;
    w->fc2_w = f;            f += 16u;
    w->fc2_b = f;
}

#define BASELINE_SAMPLES 50u /* first 0.5 s: the posture before the fall */
#define DOWNSAMPLE 2u

#define C1 8u
#define K1 7u
#define C2 16u
#define K2 5u
#define C3 16u
#define K3 5u
#define L1 EDGE_AI_STEPS        /* 200 */
#define L2 (EDGE_AI_STEPS / 2u) /* 100 after the first pool */
#define L3 (EDGE_AI_STEPS / 4u) /* 50 after the second pool */
#define FC1 16u

static float s_x[EDGE_AI_CHANNELS][L1]; /* normalized input */
static float s_h1[C1][L2];              /* conv1 + ReLU + pool */
static float s_h2[C2][L3];              /* conv2 + ReLU + pool */
static float s_h3[C3][L3];              /* conv3 + ReLU */

static float relu(float v)
{
    return v > 0.0f ? v : 0.0f;
}

/* Window row for position i of the aligned 400-sample window (impact at 150),
 * repeating the edges when the window is shorter (same as cnn.align_window). */
static const int16_t *aligned_row(const int16_t (*w)[6], uint16_t n, uint16_t pre, uint32_t i)
{
    int32_t idx = (int32_t)i + (int32_t)pre - (int32_t)EDGE_AI_PRE_SAMPLES;
    if (idx < 0) {
        idx = 0;
    }
    if (idx > (int32_t)n - 1) {
        idx = (int32_t)n - 1;
    }
    return w[idx];
}

/* channels(): svm [g], gyro magnitude [dps], tilt vs. the pre-fall posture [deg],
 * acceleration along the pre-fall posture [g]; averaged in pairs (100 -> 50 Hz)
 * and normalized with the training mean/std. */
static void build_input(const edge_ai_weights_t *wt, const int16_t (*w)[6], uint16_t n, uint16_t pre, float a_lsb,
                        float g_lsb)
{
    float base[3] = { 0.0f, 0.0f, 0.0f };
    for (uint32_t i = 0; i < BASELINE_SAMPLES; i++) {
        const int16_t *r = aligned_row(w, n, pre, i);
        for (int k = 0; k < 3; k++) {
            base[k] += (float)r[k] / a_lsb;
        }
    }
    float bnorm = 0.0f;
    for (int k = 0; k < 3; k++) {
        base[k] /= (float)BASELINE_SAMPLES;
        bnorm += base[k] * base[k];
    }
    bnorm = sqrtf(bnorm);
    if (bnorm < 1e-6f) {
        bnorm = 1e-6f;
    }
    for (int k = 0; k < 3; k++) {
        base[k] /= bnorm;
    }

    for (uint32_t t = 0; t < L1; t++) {
        float acc_ch[EDGE_AI_CHANNELS] = { 0.0f, 0.0f, 0.0f, 0.0f };
        for (uint32_t d = 0; d < DOWNSAMPLE; d++) {
            const int16_t *r = aligned_row(w, n, pre, t * DOWNSAMPLE + d);
            float ax = (float)r[0] / a_lsb, ay = (float)r[1] / a_lsb, az = (float)r[2] / a_lsb;
            float gx = (float)r[3] / g_lsb, gy = (float)r[4] / g_lsb, gz = (float)r[5] / g_lsb;
            float svm = sqrtf(ax * ax + ay * ay + az * az);
            float gm = sqrtf(gx * gx + gy * gy + gz * gz);
            float vert = ax * base[0] + ay * base[1] + az * base[2];
            float c = vert / (svm > 1e-6f ? svm : 1e-6f);
            if (c > 1.0f) {
                c = 1.0f;
            } else if (c < -1.0f) {
                c = -1.0f;
            }
            float tilt = acosf(c) * (180.0f / 3.14159265358979f);
            acc_ch[0] += svm;
            acc_ch[1] += gm;
            acc_ch[2] += tilt;
            acc_ch[3] += vert;
        }
        for (uint32_t ch = 0; ch < EDGE_AI_CHANNELS; ch++) {
            float v = acc_ch[ch] / (float)DOWNSAMPLE;
            s_x[ch][t] = (v - wt->norm_mean[ch]) / wt->norm_std[ch];
        }
    }
}

/* One output value of a "same"-padded 1D correlation (zeros outside), like
 * MindSpore/PyTorch Conv1d with padding k//2. w is (out, in, k) row-major. */
static float conv_at(const float *in, uint32_t in_ch, uint32_t len, const float *w, uint32_t k, uint32_t o,
                     uint32_t t)
{
    int32_t p = (int32_t)(k / 2u);
    float s = 0.0f;
    for (uint32_t c = 0; c < in_ch; c++) {
        const float *row = in + c * len;
        const float *wk = w + (o * in_ch + c) * k;
        for (uint32_t j = 0; j < k; j++) {
            int32_t x = (int32_t)t + (int32_t)j - p;
            if (x >= 0 && x < (int32_t)len) {
                s += wk[j] * row[x];
            }
        }
    }
    return s;
}

/* conv -> ReLU -> max-pool 2 in one pass (no full-resolution buffer). */
static void conv_relu_pool(const float *in, uint32_t in_ch, uint32_t len, const float *w, const float *b,
                           uint32_t out_ch, uint32_t k, float *out)
{
    uint32_t half = len / 2u;
    for (uint32_t o = 0; o < out_ch; o++) {
        for (uint32_t t = 0; t < half; t++) {
            float a = relu(conv_at(in, in_ch, len, w, k, o, 2u * t) + b[o]);
            float c = relu(conv_at(in, in_ch, len, w, k, o, 2u * t + 1u) + b[o]);
            out[o * half + t] = a > c ? a : c;
        }
    }
}

bool edge_ai_classify(const int16_t (*window)[6], uint16_t n, uint16_t pre, float accel_lsb_per_g,
                      float gyro_lsb_per_dps, edge_ai_result_t *out)
{
    if (window == NULL || out == NULL || n == 0 || pre >= n || accel_lsb_per_g <= 0.0f ||
        gyro_lsb_per_dps <= 0.0f) {
        return false;
    }
    /* one weights set for the whole window, even if a new package is applied meanwhile */
    const edge_ai_weights_t *w = s_w;
    build_input(w, window, n, pre, accel_lsb_per_g, gyro_lsb_per_dps);

    conv_relu_pool(&s_x[0][0], EDGE_AI_CHANNELS, L1, w->conv1_w, w->conv1_b, C1, K1, &s_h1[0][0]);
    conv_relu_pool(&s_h1[0][0], C1, L2, w->conv2_w, w->conv2_b, C2, K2, &s_h2[0][0]);
    for (uint32_t o = 0; o < C3; o++) {
        for (uint32_t t = 0; t < L3; t++) {
            s_h3[o][t] = relu(conv_at(&s_h2[0][0], C2, L3, w->conv3_w, K3, o, t) + w->conv3_b[o]);
        }
    }

    /* Global pooling: the 16 means first, then the 16 maxima (as cnn.py concatenates them). */
    float z[2u * C3];
    for (uint32_t o = 0; o < C3; o++) {
        float sum = 0.0f, mx = s_h3[o][0];
        for (uint32_t t = 0; t < L3; t++) {
            sum += s_h3[o][t];
            if (s_h3[o][t] > mx) {
                mx = s_h3[o][t];
            }
        }
        z[o] = sum / (float)L3;
        z[C3 + o] = mx;
    }

    float h[FC1];
    for (uint32_t i = 0; i < FC1; i++) {
        float s = w->fc1_b[i];
        for (uint32_t j = 0; j < 2u * C3; j++) {
            s += w->fc1_w[i * 2u * C3 + j] * z[j];
        }
        h[i] = relu(s);
    }
    float logit = w->fc2_b[0];
    for (uint32_t i = 0; i < FC1; i++) {
        logit += w->fc2_w[i] * h[i];
    }

    out->logit = logit;
    out->probability = 1.0f / (1.0f + expf(-logit));
    out->fall = out->probability >= EDGE_AI_THRESHOLD;
    return true;
}

uint32_t edge_ai_macs(void)
{
    return C1 * EDGE_AI_CHANNELS * K1 * L1 + C2 * C1 * K2 * L2 + C3 * C2 * K3 * L3 + FC1 * 2u * C3 + FC1;
}

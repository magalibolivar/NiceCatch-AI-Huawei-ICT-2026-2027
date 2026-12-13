/*
 * Prueba en la PC de las ventanas del segundo disparador en window_capture.c (arreglos de la auditoría A2):
 *
 *  1. Sin nada pendiente, la ventana del disparador arranca enseguida y se avisa una sola vez.
 *  2. Con un impacto de la máquina pendiente, la ventana espera en la cola y arranca cuando la ventana de
 *     la máquina terminó de salir, con las muestras correctas (antes se descartaba: hallazgo 3).
 *  3. Si la máquina se traba (latch o reset desde afuera con un impacto en confirmación),
 *     window_capture_abort_pending() destraba el disparador (antes quedaba apagado sin log: hallazgo 1).
 *  4. Si espera demasiado y el anillo ya pisó sus muestras, se descarta y se cuenta.
 *  5. Cola llena: se descarta y se cuenta.
 *  6. window_capture_last_is_trigger() solo es verdadero mientras la última ventana es la del disparador.
 *
 * gcc -std=c11 -Wall -Wextra -Werror -Itests_host/stubs -Ipulsera/main \
 *     tests_host/test_trigger_capture.c pulsera/main/window_capture.c -lm -o /tmp/ttc && /tmp/ttc
 */
#include <stdio.h>
#include <string.h>

#include "window_capture.h"

static int s_fails;
#define CHECK(c)                                                    \
    do {                                                            \
        if (!(c)) {                                                 \
            printf("FALLA línea %d: %s\n", __LINE__, #c);           \
            s_fails++;                                              \
        }                                                           \
    } while (0)

static gl_window_frag_t s_last;
static int s_frags;

static bool fake_send(const gl_window_frag_t *f)
{
    s_last = *f;
    s_frags++;
    return true;
}

static uint32_t s_i; /* próxima muestra */

static void push_one(void)
{
    mpu6050_data_t d = { 0 };
    d.accel_x_g = (float)(s_i % 97) / 100.0f; /* cada muestra distinta: se puede comprobar la posición */
    d.accel_z_g = 1.0f;
    window_capture_push(&d);
    s_i++;
}

/* Una vuelta del lazo del collar: muestra, (evento), servicio de la radio. */
static void loop_n(uint32_t n)
{
    for (uint32_t k = 0; k < n; k++) {
        push_one();
        window_capture_service();
    }
}

static void event(fall_event_type_t t, uint32_t ts)
{
    fall_event_t ev = { 0 };
    ev.type = t;
    ev.ts_ms = ts;
    window_capture_on_event(&ev);
}

static void drain(void)
{
    for (int k = 0; k < 200 && window_capture_busy(); k++) {
        loop_n(1);
    }
}

/* Muestra esperada (en cuentas) para el índice absoluto i. */
static int16_t expected_ax(uint32_t i)
{
    return (int16_t)((float)(i % 97) / 100.0f * 4096.0f + ((i % 97) * 4096 % 100 >= 50 ? 0.5f : 0.0f));
}

static int16_t s_copy[GL_WINDOW_TOTAL_SAMPLES][6];

int main(void)
{
    uint32_t ts = 0;

    /* 1. arranque inmediato */
    window_capture_init(fake_send);
    s_i = 0;
    loop_n(600);
    CHECK(window_capture_on_ai_trigger(249, 5000));   /* impacto en la muestra 350 */
    CHECK(window_capture_trigger_started(&ts) && ts == 5000);
    CHECK(!window_capture_trigger_started(&ts));       /* se avisa una sola vez */
    CHECK(window_capture_last_is_trigger(5000));
    uint16_t n = 0, pre = 0;
    uint32_t its = 0;
    CHECK(window_capture_copy_last(s_copy, &n, &pre, &its));
    CHECK(n == GL_WINDOW_TOTAL_SAMPLES && pre == GL_WINDOW_PRE_SAMPLES && its == 5000);
    CHECK(s_copy[GL_WINDOW_PRE_SAMPLES][0] == expected_ax(350));
    drain();
    CHECK(s_last.outcome == GL_WINDOW_OUTCOME_AI_TRIGGER);

    /* 2. espera detrás de un impacto de la máquina */
    window_capture_init(fake_send);
    s_i = 0;
    loop_n(400);
    event(FALL_EVENT_IMPACT_DETECTED, 3990);           /* impacto de la máquina en la muestra 399 */
    loop_n(100);
    CHECK(window_capture_on_ai_trigger(249, 2500));    /* candidato en la muestra 250: queda en cola */
    CHECK(!window_capture_trigger_started(&ts));
    loop_n(150);
    event(FALL_EVENT_FALSE_ALARM_NOT_STILL, 6490);     /* la máquina resuelve: sale su ventana primero */
    CHECK(!window_capture_trigger_started(&ts));
    for (int k = 0; k < 200 && !window_capture_trigger_started(&ts); k++) {
        loop_n(1);
    }
    CHECK(ts == 2500);
    CHECK(window_capture_last_is_trigger(2500));
    CHECK(window_capture_copy_last(s_copy, &n, &pre, &its));
    CHECK(its == 2500 && pre == GL_WINDOW_PRE_SAMPLES && n == GL_WINDOW_TOTAL_SAMPLES);
    CHECK(s_copy[GL_WINDOW_PRE_SAMPLES][0] == expected_ax(250));
    CHECK(s_copy[0][0] == expected_ax(100));
    drain();
    CHECK(s_last.outcome == GL_WINDOW_OUTCOME_AI_TRIGGER && s_last.impact_ts_ms == 2500);
    CHECK(window_capture_trigger_dropped() == 0);

    /* 3. la máquina se traba con un impacto en confirmación: abort_pending destraba el disparador */
    window_capture_init(fake_send);
    s_i = 0;
    loop_n(400);
    event(FALL_EVENT_IMPACT_DETECTED, 3990);           /* y nunca llega la resolución (latch o reset) */
    loop_n(300);
    CHECK(window_capture_on_ai_trigger(249, 4500));    /* queda esperando */
    loop_n(50);
    CHECK(!window_capture_trigger_started(&ts));       /* trabado */
    window_capture_abort_pending();                    /* lo que hacen raise_ai_fall y RESET_ALERT */
    loop_n(1);
    CHECK(window_capture_trigger_started(&ts) && ts == 4500);

    /* 4. espera tanto que el anillo pisa sus muestras: se descarta y se cuenta */
    window_capture_init(fake_send);
    s_i = 0;
    loop_n(400);
    event(FALL_EVENT_IMPACT_DETECTED, 3990);
    loop_n(260);
    CHECK(window_capture_on_ai_trigger(249, 4100));
    loop_n(WINDOW_CAPTURE_RING_SAMPLES);               /* la máquina tarda muchísimo (no pasa con la real) */
    event(FALL_EVENT_FALSE_ALARM_NOT_STILL, 9000);
    drain();
    loop_n(5);
    CHECK(!window_capture_trigger_started(&ts));
    CHECK(window_capture_trigger_dropped() == 1);

    /* 5. cola llena */
    window_capture_init(fake_send);
    s_i = 0;
    loop_n(600);
    event(FALL_EVENT_IMPACT_DETECTED, 5990);
    loop_n(1);
    for (uint32_t q = 0; q < WINDOW_CAPTURE_TRIGGER_QUEUE; q++) {
        CHECK(window_capture_on_ai_trigger(249 + q, 1000 + q));
    }
    CHECK(!window_capture_on_ai_trigger(260, 999));
    CHECK(window_capture_trigger_dropped() == 1);

    /* 6. una ventana nueva de la máquina reemplaza a la del disparador como «última» */
    window_capture_init(fake_send);
    s_i = 0;
    loop_n(600);
    CHECK(window_capture_on_ai_trigger(249, 7000));
    CHECK(window_capture_last_is_trigger(7000));
    event(FALL_EVENT_IMPACT_DETECTED, 6000);
    loop_n(250);
    event(FALL_EVENT_FALSE_ALARM_NOT_STILL, 8500);
    CHECK(!window_capture_last_is_trigger(7000));

    /* 7. muestras que ya no están en el anillo: no se encola */
    CHECK(!window_capture_on_ai_trigger(WINDOW_CAPTURE_RING_SAMPLES, 1));

    printf(s_fails ? "FALLA (%d)\n" : "OK: ventanas del segundo disparador en la captura (%d fallas)\n", s_fails);
    return s_fails ? 1 : 0;
}

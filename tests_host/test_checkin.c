/*
 * Pruebas de la confirmación del portador (pulsera/main/checkin.c), sin hardware.
 *
 *   gcc -std=c11 -Wall -Wextra -Werror -Itests_host/stubs -Ipulsera/main \
 *       tests_host/test_checkin.c pulsera/main/checkin.c -o test_checkin && ./test_checkin
 */
#include <stdio.h>

#include "checkin.h"

static int s_ok, s_fail;
#define CHECK(cond, msg)                                         \
    do {                                                         \
        if (cond) {                                              \
            s_ok++;                                              \
            printf("[OK] %s\n", msg);                            \
        } else {                                                 \
            s_fail++;                                            \
            printf("[FALLA] %s (line %d)\n", msg, __LINE__);     \
        }                                                        \
    } while (0)

int main(void)
{
    /* sin buzzer: nunca pregunta, avisa al instante */
    checkin_init(0);
    CHECK(checkin_on_ai(false, 0.2f, 0) == CHECKIN_IGNORE, "sin buzzer: no es caída para la IA -> nada");
    CHECK(checkin_on_ai(true, 0.6f, 0) == CHECKIN_ALERT_NOW, "sin buzzer: caída dudosa -> alerta ya");
    CHECK(!checkin_active() && !checkin_buzzer_on(100), "sin buzzer: no queda preguntando ni suena");

    checkin_init(30000);
    CHECK(checkin_on_ai(true, 0.97f, 1000) == CHECKIN_ALERT_NOW, "probabilidad >= 0,95 -> alerta ya (urgente)");
    CHECK(checkin_on_ai(true, CHECKIN_URGENT_PROBABILITY, 1000) == CHECKIN_ALERT_NOW, "justo 0,95 -> urgente");
    CHECK(checkin_on_ai(false, 0.4f, 1000) == CHECKIN_IGNORE, "debajo del umbral -> nada");

    /* caída dudosa: pregunta; el silencio avisa */
    CHECK(checkin_on_ai(true, 0.7f, 1000) == CHECKIN_ASK && checkin_active(), "caída dudosa -> pregunta");
    CHECK(checkin_buzzer_on(1000) && checkin_buzzer_on(1199) && !checkin_buzzer_on(1200) && checkin_buzzer_on(2000),
          "buzzer: 200 ms cada 1 s");
    CHECK(checkin_service(30999, false) == CHECKIN_PENDING, "antes de 30 s sigue esperando");
    CHECK(checkin_on_ai(true, 0.6f, 5000) == CHECKIN_ALERT_NOW, "otra caída dudosa mientras pregunta -> alerta ya");
    CHECK(checkin_service(31000, false) == CHECKIN_NO_ANSWER, "a los 30 s sin respuesta -> alerta");
    CHECK(!checkin_active() && !checkin_buzzer_on(31000), "después de avisar deja de sonar");
    CHECK(checkin_service(40000, true) == CHECKIN_PENDING, "un botón sin pregunta activa no hace nada");

    /* la persona responde */
    CHECK(checkin_on_ai(true, 0.8f, 50000) == CHECKIN_ASK, "otra caída dudosa -> pregunta");
    CHECK(checkin_service(55000, true) == CHECKIN_WEARER_OK && !checkin_active(), "botón corto -> «estoy bien»");
    CHECK(checkin_service(90000, false) == CHECKIN_PENDING, "después de «estoy bien» no avisa");

    /* un «estoy bien» tarde no pausa la detección */
    CHECK(checkin_owns_button(55000) && checkin_owns_button(114999), "60 s después: el botón sigue siendo del check-in");
    CHECK(!checkin_owns_button(115000), "pasados 60 s: el toque corto vuelve a pausar/activar");
    CHECK(checkin_on_ai(true, 0.8f, 120000) == CHECKIN_ASK && checkin_owns_button(120000), "preguntando: el botón es del check-in");
    CHECK(checkin_service(150000, false) == CHECKIN_NO_ANSWER && checkin_owns_button(170000),
          "sin respuesta: también protege 60 s (un toque tarde no pausa)");
    CHECK(!checkin_owns_button(210001), "después vuelve al uso normal");

    /* cancelar (otra alerta quedó trabada) */
    CHECK(checkin_on_ai(true, 0.8f, 100000) == CHECKIN_ASK, "pregunta");
    checkin_cancel();
    CHECK(checkin_service(200000, false) == CHECKIN_PENDING && !checkin_active(), "cancelada: sin resultado");
    /* hallazgo de auditoría: la cancelación también arma la guarda (el «estoy bien» tardío no pausa) */
    checkin_init(30000);
    CHECK(checkin_on_ai(true, 0.7f, 1000) == CHECKIN_ASK, "pregunta (auditoría)");
    CHECK(checkin_on_ai(true, 0.6f, 5000) == CHECKIN_ALERT_NOW, "otra caída dudosa -> alerta ya");
    checkin_cancel();
    CHECK(checkin_owns_button(7000) && checkin_owns_button(64999), "cancelada: el toque corto 2 s después sigue siendo del check-in");
    CHECK(!checkin_owns_button(65001), "pasados 60 s de la cancelación vuelve al uso normal");

    /* cruce del contador de ms (2^32) */
    CHECK(checkin_on_ai(true, 0.8f, 0xFFFFF000u) == CHECKIN_ASK, "pregunta cerca del cruce");
    CHECK(checkin_service(0x00001000u, false) == CHECKIN_PENDING, "8 s después del cruce: sigue");
    CHECK(checkin_service(0xFFFFF000u + 30000u, false) == CHECKIN_NO_ANSWER, "30 s después del cruce: avisa");

    printf("\nRESULTADO: %s (%d/%d)\n", s_fail ? "HAY FALLAS" : "OK", s_ok, s_ok + s_fail);
    return s_fail ? 1 : 0;
}

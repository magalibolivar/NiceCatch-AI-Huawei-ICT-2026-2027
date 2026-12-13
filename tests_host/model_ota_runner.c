/*
 * Cadena de actualización del modelo, en la PC con el mismo C del firmware:
 *   aviso OTA de IoTDA (Master) -> transferencia por ESP-NOW (Master model_tx <-> collar model_rx,
 *   con pérdidas, duplicados, cortes y reinicios) -> verificación -> ranura libre -> arranque.
 *
 * Uso: model_ota_runner pub.der v3.ncm v4.ncm otra_clave.ncm v2_vieja.ncm otra_red.ncm
 * Imprime "[OK] ..." / "[FALLA] ..." y "RESULTADO: OK (n/m)".
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "edge_ai.h"
#include "espnow_protocol.h"
#include "iotda_ota.h"
#include "mbedtls/sha256.h"
#include "model_rx.h"
#include "model_slots.h"
#include "model_tx.h"
#include "model_update.h"

static int s_ok, s_n;
#define CHECK(cond, msg)                                         \
    do {                                                         \
        s_n++;                                                   \
        if (cond) {                                              \
            s_ok++;                                              \
            printf("[OK] %s\n", msg);                            \
        } else {                                                 \
            printf("[FALLA] %s (%s:%d)\n", msg, __FILE__, __LINE__); \
        }                                                        \
    } while (0)

typedef struct {
    uint8_t *data;
    size_t len;
} blob_t;

static blob_t load(const char *path)
{
    blob_t b = {0};
    FILE *f = fopen(path, "rb");
    if (!f) {
        perror(path);
        exit(2);
    }
    b.data = malloc(MPKG_LEN + 64);
    b.len = fread(b.data, 1, MPKG_LEN + 64, f);
    fclose(f);
    return b;
}

/* ------------------------------------------------------------- flash simulada con fallas */
#define SLOT 0x4000u
static uint8_t s_flash[2 * SLOT];
static long s_fail_after = -1; /* bytes escritos antes de "cortarse la luz" (-1 = nunca) */
static long s_written;

static int fr(void *c, uint32_t off, void *buf, size_t len)
{
    (void)c;
    if (off + len > sizeof s_flash) return -1;
    memcpy(buf, s_flash + off, len);
    return 0;
}
static int fe(void *c, uint32_t off, size_t len)
{
    (void)c;
    memset(s_flash + off, 0xFF, len);
    return 0;
}
static int fw(void *c, uint32_t off, const void *buf, size_t len)
{
    (void)c;
    for (size_t i = 0; i < len; i++) {
        if (s_fail_after >= 0 && s_written >= s_fail_after) return -1;
        s_flash[off + i] &= ((const uint8_t *)buf)[i]; /* como NOR: solo 1 -> 0 */
        s_written++;
    }
    return 0;
}
static const mslots_flash_t FLASH = {fr, fe, fw, NULL, SLOT};

/* ------------------------------------------------------------- enlace ESP-NOW simulado */
static unsigned s_seed = 12345u;
static unsigned rnd(void)
{
    s_seed = s_seed * 1103515245u + 12345u;
    return (s_seed >> 16) & 0x7FFF;
}

typedef struct {
    int loss_pct, dup_pct, flip_at; /* flip_at: offset de un byte que llega alterado (-1 = ninguno) */
    int reboot_at;                   /* offset en el que el collar se reinicia (-1 = nunca) */
    int stop_at;                     /* offset en el que el Master se corta (-1 = nunca) */
    int lose_end_ack;                /* 1: se pierde la respuesta INSTALADO del primer END */
    int reboot_every;                /* el collar se reinicia cada tantos trozos (0 = nunca) */
} link_t;

/* Reinicio real del collar: se pierde toda la RAM (también lo último instalado). */
static void reboot_rx(mrx_t *m) { memset(m, 0, sizeof *m); }

static mrx_t s_rx;

/* Corre la transferencia; devuelve 1 si END ok, 0 si falla, 2 si el Master se cortó. Deja el paquete
 * verificado en pkg/len si ok. */
static int transfer(const blob_t *b, uint32_t version, const uint8_t *key, size_t key_len, uint32_t min_v,
                    link_t L, const uint8_t **pkg, uint32_t *len, mpkg_result_t *pres, int *steps)
{
    uint8_t sha[32];
    mbedtls_sha256(b->data, b->len, sha, 0);
    mtx_t t;
    if (!mtx_start(&t, b->data, (uint32_t)b->len, version, sha)) return 0;
    *steps = 0;
    int chunks = 0;
    while (*steps < 200000) {
        (*steps)++;
        uint32_t off = 0, n = 0;
        mtx_state_t st = mtx_next(&t, &off, &n);
        if (st == MTX_DONE) return 1;
        if (st == MTX_FAILED) return 0;
        if (L.stop_at >= 0 && st == MTX_SEND_CHUNK && (int)off >= L.stop_at) return 2;
        if ((int)(rnd() % 100) < L.loss_pct) { mtx_on_timeout(&t); continue; } /* se perdió el envío */
        if (st == MTX_SEND_BEGIN) {
            int32_t nx = mrx_begin(&s_rx, version, (uint32_t)b->len, sha, min_v);
            mtx_on_ack(&t, nx);
        } else if (st == MTX_SEND_CHUNK) {
            uint8_t chunk[MTX_CHUNK];
            memcpy(chunk, b->data + off, n);
            if (L.flip_at >= 0 && L.flip_at >= (int)off && L.flip_at < (int)(off + n)) {
                chunk[L.flip_at - off] ^= 0x40; L.flip_at = -1;
            }
            if (L.reboot_at >= 0 && (int)off >= L.reboot_at) { reboot_rx(&s_rx); L.reboot_at = -1; }
            if (L.reboot_every > 0 && ++chunks % L.reboot_every == 0) reboot_rx(&s_rx);
            int32_t nx = mrx_chunk(&s_rx, version, off, chunk, n);
            if ((int)(rnd() % 100) < L.dup_pct) nx = mrx_chunk(&s_rx, version, off, chunk, n); /* llegó dos veces */
            if ((int)(rnd() % 100) < L.loss_pct) { mtx_on_timeout(&t); continue; } /* se perdió la respuesta */
            mtx_on_ack(&t, nx);
        } else if (st == MTX_SEND_END) {
            mrx_status_t r = mrx_end(&s_rx, version, key, key_len, min_v, pres, pkg, len);
            if (r == MRX_OK) mrx_installed(&s_rx);  /* escrito y aplicado */
            if (r == MRX_OK && L.lose_end_ack) { L.lose_end_ack = 0; mtx_on_timeout(&t); continue; } /* se perdió INSTALADO */
            mtx_on_end(&t, r == MRX_OK || r == MRX_ALREADY_INSTALLED);
        }
    }
    return 0;
}

_Static_assert(MTX_CHUNK == GL_MODEL_CHUNK_MAX && MRX_MAX_CHUNK == GL_MODEL_CHUNK_MAX, "chunk size");

static float s_w[EDGE_AI_PKG_FLOATS];
static uint8_t s_scratch[MPKG_LEN];

int main(int argc, char **argv)
{
    if (argc < 7) {
        fprintf(stderr, "uso: %s pub.der v3.ncm v4.ncm otra_clave.ncm v2.ncm otra_red.ncm\n", argv[0]);
        return 2;
    }
    blob_t key = load(argv[1]), v3 = load(argv[2]), v4 = load(argv[3]), other = load(argv[4]), v2 = load(argv[5]),
           badfmt = load(argv[6]);
    const uint8_t *pkg; uint32_t len; mpkg_result_t pres; int steps;
    link_t clean = {0, 0, -1, -1, -1, 0, 0};

    /* ---- aviso OTA de IoTDA */
    char sha_hex[65];
    { uint8_t h[32]; mbedtls_sha256(v4.data, v4.len, h, 0); for (int i = 0; i < 32; i++) sprintf(sha_hex + 2 * i, "%02x", h[i]); }
    char notice[1200];
    snprintf(notice, sizeof notice,
             "{\"object_device_id\":\"master-1\",\"services\":[{\"service_id\":\"$ota\",\"event_type\":\"software_upgrade\","
             "\"event_time\":\"20261209T170000Z\",\"paras\":{\"version\":\"v4\",\"url\":\"https://obs.example/paquete_v4.ncm\","
             "\"file_size\":%u,\"access_token\":\"tok123\",\"expires\":86400,\"sign\":\"%s\"}}]}", (unsigned)v4.len, sha_hex);
    iotda_ota_notice_t n;
    CHECK(iotda_ota_parse(notice, strlen(notice), &n) && n.file_size == v4.len && iotda_ota_version_number(n.version) == 4
          && strcmp(n.token, "tok123") == 0, "IoTDA: aviso software_upgrade leído (versión, URL, tamaño, sha256)");
    char bad[1200];
    snprintf(bad, sizeof bad, "%s", notice);
    char *u = strstr(bad, "https://"); memcpy(u, "http:/", 6);
    CHECK(!iotda_ota_parse(bad, strlen(bad), &n), "IoTDA: URL sin HTTPS -> rechazado");
    CHECK(!iotda_ota_parse("{\"services\":[{\"event_type\":\"firmware_upgrade\"}]}", 50, &n), "IoTDA: firmware_upgrade no es el modelo -> ignorado");
    {
        /* aviso cortado justo después de "paras": (sin '\0': se copia a un buffer del largo exacto) */
        const char *cut = strstr(notice, "\"paras\":") + 8;
        size_t cl = (size_t)(cut - notice);
        char *exact = malloc(cl);
        memcpy(exact, notice, cl);
        CHECK(!iotda_ota_parse(exact, cl, &n), "IoTDA: aviso cortado después de \"paras\": rechazado sin leer fuera del buffer");
        free(exact);
    }
    char rep[600];
    CHECK(iotda_ota_version_report("master-1", "v3", "20261209T170000Z", rep, sizeof rep) > 0 && strstr(rep, "\"sw_version\":\"v3\""),
          "IoTDA: version_report");
    CHECK(iotda_ota_progress_report("master-1", "v4", 7, 0, "firma invalida", "20261209T170000Z", rep, sizeof rep) > 0 &&
          strstr(rep, "\"result_code\":7"), "IoTDA: upgrade_progress_report (verify failed = 7)");

    /* ---- mensajes ESP-NOW */
    {
        gl_espnow_packet_t pk;
        memset(&pk, 0, sizeof pk);
        pk.magic = GL_ESPNOW_MAGIC; pk.version = GL_ESPNOW_VERSION; pk.type = GL_MSG_MODEL_CHUNK;
        size_t sz = gl_packet_size(GL_MSG_MODEL_CHUNK);
        int ok = sz <= 250 && gl_packet_is_valid((const uint8_t *)&pk, (int)sz) &&
                 !gl_packet_is_valid((const uint8_t *)&pk, (int)sz - 1);
        pk.type = GL_MSG_MODEL_ACK;
        ok = ok && gl_packet_is_valid((const uint8_t *)&pk, (int)gl_packet_size(GL_MSG_MODEL_ACK));
        pk.type = 99;
        ok = ok && !gl_packet_is_valid((const uint8_t *)&pk, (int)sz);
        printf("   (CHUNK %zu B, BEGIN %zu B, ACK %zu B)\n", sz, gl_packet_size(GL_MSG_MODEL_BEGIN), gl_packet_size(GL_MSG_MODEL_ACK));
        CHECK(ok, "ESP-NOW: mensajes MODEL_* entran en 250 B y se validan por tipo y largo");
    }

    /* ---- Master: descarga corrupta no se manda */
    mtx_t t; uint8_t wrong[32] = {0};
    CHECK(!mtx_start(&t, v4.data, (uint32_t)v4.len, 4, wrong) && t.state == MTX_FAILED,
          "Master: descarga que no coincide con el sha256 de IoTDA -> no se manda nada");

    /* ---- transferencia limpia v3 y arranque */
    reboot_rx(&s_rx);  /* collar recién arrancado: no recuerda instalaciones anteriores */
    int r = transfer(&v3, 3, key.data, key.len, 1, clean, &pkg, &len, &pres, &steps);
    CHECK(r == 1, "transferencia limpia de v3 verificada en el collar");
    memset(s_flash, 0xFF, sizeof s_flash);
    CHECK(mslots_write(&FLASH, mslots_target(-1), pkg, len) == 0, "v3 escrita en la ranura libre");
    mslots_choice_t c = mslots_select(&FLASH, key.data, key.len, 1, s_scratch, s_w);
    printf("   (ranuras: %s / %s)\n", mpkg_result_name(c.result[0]), mpkg_result_name(c.result[1]));
    CHECK(c.slot == 0 && c.info.version == 3, "al arrancar elige v3");

    /* ---- v4 con 30 % de pérdidas y 20 % de duplicados */
    reboot_rx(&s_rx);  /* collar recién arrancado: no recuerda instalaciones anteriores */
    link_t lossy = {30, 20, -1, -1, -1, 0, 0};
    r = transfer(&v4, 4, key.data, key.len, 3, lossy, &pkg, &len, &pres, &steps);
    CHECK(r == 1, "v4 llega con 30 % de pérdidas y 20 % de duplicados");
    printf("   (%d intercambios)\n", steps);
    CHECK(mslots_write(&FLASH, mslots_target(c.slot), pkg, len) == 0, "v4 escrita en la otra ranura (v3 intacta)");
    c = mslots_select(&FLASH, key.data, key.len, 3, s_scratch, s_w);
    CHECK(c.slot == 1 && c.info.version == 4, "al arrancar elige v4 (la mayor válida)");

    /* ---- corte del Master a mitad y reanudación */
    reboot_rx(&s_rx);  /* collar recién arrancado: no recuerda instalaciones anteriores */
    link_t stop = {0, 0, -1, -1, 5000, 0, 0};
    r = transfer(&v4, 4, key.data, key.len, 3, stop, &pkg, &len, &pres, &steps);
    uint32_t got = s_rx.next;
    CHECK(r == 2 && got >= 5000, "Master cortado a mitad (~5 KB recibidos)");
    int32_t resume = mrx_begin(&s_rx, 4, (uint32_t)v4.len, s_rx.sha, 3);
    CHECK(resume == (int32_t)got, "nuevo BEGIN del mismo paquete: reanuda donde quedó, no desde 0");
    r = transfer(&v4, 4, key.data, key.len, 3, clean, &pkg, &len, &pres, &steps);
    CHECK(r == 1, "y termina bien");

    /* ---- se pierde la respuesta INSTALADO del END (auditoría A2, hallazgo 4) */
    reboot_rx(&s_rx);  /* collar recién arrancado: no recuerda instalaciones anteriores */
    link_t lose_end = {0, 0, -1, -1, -1, 1, 0};
    r = transfer(&v4, 4, key.data, key.len, 3, lose_end, &pkg, &len, &pres, &steps);
    CHECK(r == 1, "respuesta del END perdida: el collar contesta INSTALADO al END repetido y el Master termina bien");

    /* ---- trozo atrasado de otra transferencia (hallazgo 7) */
    {
        uint8_t sha4[32];
        mbedtls_sha256(v4.data, v4.len, sha4, 0);
        reboot_rx(&s_rx);
        mrx_begin(&s_rx, 4, (uint32_t)v4.len, sha4, 3);
        mrx_chunk(&s_rx, 4, 0, v4.data, 200);
        int32_t nx = mrx_chunk(&s_rx, 5, 200, v4.data + 200, 200);  /* dice ser de v5 */
        CHECK(nx == 200 && s_rx.next == 200, "trozo de otra versión: se ignora y no arruina la transferencia");
    }

    /* ---- collar que se reinicia cada 40 trozos: el Master no puede quedar trabado (hallazgo 5) */
    reboot_rx(&s_rx);  /* collar recién arrancado: no recuerda instalaciones anteriores */
    link_t flaky = {0, 0, -1, -1, -1, 0, 40};
    r = transfer(&v4, 4, key.data, key.len, 3, flaky, &pkg, &len, &pres, &steps);
    printf("   (%d intercambios hasta dar falla)\n", steps);
    CHECK(r == 0 && steps < 5000, "collar que pierde la transferencia una y otra vez: el Master da falla (no sigue para siempre)");

    /* ---- el collar se reinicia a mitad */
    reboot_rx(&s_rx);  /* collar recién arrancado: no recuerda instalaciones anteriores */
    link_t reboot = {0, 0, -1, 3000, -1, 0, 0};
    r = transfer(&v4, 4, key.data, key.len, 3, reboot, &pkg, &len, &pres, &steps);
    CHECK(r == 1, "collar reiniciado a mitad: el Master vuelve a anunciar y termina");

    /* ---- un byte alterado en el aire */
    reboot_rx(&s_rx);  /* collar recién arrancado: no recuerda instalaciones anteriores */
    link_t flip = {0, 0, 4321, -1, -1, 0, 0};
    uint8_t before[2 * SLOT]; memcpy(before, s_flash, sizeof before);
    r = transfer(&v4, 4, key.data, key.len, 3, flip, &pkg, &len, &pres, &steps);
    CHECK(r == 0 && memcmp(before, s_flash, sizeof before) == 0, "byte alterado en el aire: sha256 no coincide, nada se escribe");

    /* ---- paquetes inválidos aunque lleguen enteros */
    reboot_rx(&s_rx);  /* collar recién arrancado: no recuerda instalaciones anteriores */
    r = transfer(&other, 5, key.data, key.len, 3, clean, &pkg, &len, &pres, &steps);
    CHECK(r == 0 && pres == MPKG_ERR_SIGNATURE, "firmado con otra clave: rechazado (firma)");
    reboot_rx(&s_rx);  /* collar recién arrancado: no recuerda instalaciones anteriores */
    r = transfer(&v2, 2, key.data, key.len, 4, clean, &pkg, &len, &pres, &steps);
    CHECK(r == 0, "versión vieja (v2 con mínimo 4): el collar la rechaza en el BEGIN (anti-rollback)");
    reboot_rx(&s_rx);  /* collar recién arrancado: no recuerda instalaciones anteriores */
    r = transfer(&badfmt, 6, key.data, key.len, 3, clean, &pkg, &len, &pres, &steps);
    CHECK(r == 0 && (pres == MPKG_ERR_FORMAT || pres == MPKG_ERR_SIGNATURE), "paquete de otra red (formato incompatible): rechazado");
    c = mslots_select(&FLASH, key.data, key.len, 3, s_scratch, s_w);
    CHECK(c.slot == 1 && c.info.version == 4, "después de todo eso sigue v4");

    /* ---- corte de luz mientras se escribe la ranura */
    int cuts = 0, cuts_ok = 0;
    for (long cut = 0; cut <= (long)v4.len + 4; cut += 97) {
        cuts++;
        memcpy(s_flash, before, sizeof s_flash);  /* v3 en ranura 0, v4 en ranura 1 */
        s_written = 0; s_fail_after = cut;
        mslots_write(&FLASH, 0, v4.data, (uint32_t)v4.len);  /* reescribe la ranura 0 (v3) y se corta */
        s_fail_after = -1;
        c = mslots_select(&FLASH, key.data, key.len, 3, s_scratch, s_w);
        if (c.info.version == 4 && c.slot >= 0) cuts_ok++;
    }
    printf("   (%d puntos de corte probados)\n", cuts);
    CHECK(cuts_ok == cuts, "corte de luz en cualquier punto de la escritura: arranca con una ranura válida (v4)");
    /* la marca de commit va última: cortado antes de terminar, la ranura queda sin marcar (hallazgo 8) */
    int marks_ok = 1;
    for (long cut = 0; cut < (long)v4.len; cut += 97) {
        memcpy(s_flash, before, sizeof s_flash);
        s_written = 0; s_fail_after = cut;
        mslots_write(&FLASH, 0, v4.data, (uint32_t)v4.len);
        s_fail_after = -1;
        uint32_t mark; memcpy(&mark, s_flash, 4);
        if (mark != 0xFFFFFFFFu) marks_ok = 0;
    }
    CHECK(marks_ok, "corte antes de terminar los datos: la ranura queda sin la marca de commit");
    memcpy(s_flash, before, sizeof s_flash);
    s_flash[SLOT + 4 + 100] ^= 0x01;  /* ranura 1 (v4) dañada */
    c = mslots_select(&FLASH, key.data, key.len, 3, s_scratch, s_w);
    CHECK(c.slot == 0 && c.info.version == 3, "ranura de v4 dañada: vuelve a v3 (la otra ranura)");
    c = mslots_select(&FLASH, key.data, key.len, 4, s_scratch, s_w);
    CHECK(c.slot == -1, "y si el mínimo ya es 4 (anti-rollback), ninguna ranura vale: v1 de fábrica");

    printf("\nRESULTADO: %s (%d/%d)\n", s_ok == s_n ? "OK" : "FALLA", s_ok, s_n);
    return s_ok == s_n ? 0 : 1;
}

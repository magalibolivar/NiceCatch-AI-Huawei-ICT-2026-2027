/*
 * Prueba en la PC de la actualización firmada de la red del collar (pulsera/main/model_update.c).
 *
 * Uso: model_update_runner <clave_publica.der> <ventanas.dat> <min_version> <paquete> [<paquete> ...]
 * Aplica los paquetes en orden (como si llegaran uno tras otro) y después de cada uno imprime:
 *   "PKG <i> <resultado> <versión en uso>"
 * y las probabilidades de la red con los pesos que quedaron en uso:
 *   "P <ventana> <probabilidad>"
 * El anti-rollback usa la última versión aceptada (como la guardaría el collar en NVS).
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "edge_ai.h"
#include "model_update.h"

static uint8_t s_pkg[MPKG_LEN + 64];
static int16_t s_win[4096][6];

static size_t read_file(const char *path, uint8_t *buf, size_t cap)
{
    FILE *f = fopen(path, "rb");
    if (!f) {
        perror(path);
        exit(2);
    }
    size_t n = fread(buf, 1, cap, f);
    fclose(f);
    return n;
}

static void classify_all(const char *dat)
{
    FILE *f = fopen(dat, "rb");
    char magic[4];
    uint32_t count;
    if (!f || fread(magic, 1, 4, f) != 4 || memcmp(magic, "GLW1", 4) != 0 || fread(&count, 4, 1, f) != 1) {
        fprintf(stderr, "ventanas inválidas\n");
        exit(2);
    }
    for (uint32_t i = 0; i < count; i++) {
        uint16_t n, pre;
        float a, g;
        if (fread(&n, 2, 1, f) != 1 || fread(&pre, 2, 1, f) != 1 || fread(&a, 4, 1, f) != 1 ||
            fread(&g, 4, 1, f) != 1 || n > 4096 || fread(s_win, 12, n, f) != n) {
            exit(2);
        }
        edge_ai_result_t r;
        if (!edge_ai_classify((const int16_t(*)[6])s_win, n, pre, a, g, &r)) {
            exit(3);
        }
        printf("P %u %.7g\n", i, r.probability);
    }
    fclose(f);
}

int main(int argc, char **argv)
{
    if (argc < 5) {
        fprintf(stderr, "uso: %s clave.der ventanas.dat min_version paquete...\n", argv[0]);
        return 2;
    }
    static uint8_t key[512];
    size_t key_len = read_file(argv[1], key, sizeof key);
    uint32_t min_version = (uint32_t)strtoul(argv[3], NULL, 10);
    for (int i = 4; i < argc; i++) {
        size_t len = read_file(argv[i], s_pkg, sizeof s_pkg);
        mpkg_info_t info;
        mpkg_result_t r = mpkg_apply(s_pkg, len, key, key_len, min_version, &info);
        if (r == MPKG_OK && info.version > min_version) {
            min_version = info.version;
        }
        printf("PKG %d %s %u\n", i - 4, mpkg_result_name(r), edge_ai_weights_version());
        classify_all(argv[2]);
    }
    return 0;
}

/*
 * Arnés para correr pulsera/main/model_store.c en la PC (auditoría A2, hallazgos 2, 8 y 9).
 * La partición "ncmodel" y la NVS viven en archivos (flash.bin, nvs.bin) en la carpeta actual, así cada
 * proceso es un arranque del collar. Corte de luz: el proceso termina después de N bytes escritos.
 *
 *   harness reset                    borra flash y NVS
 *   harness usb <paquete.ncm>        como parttool write_partition: borra la partición y escribe el .ncm en 0
 *   harness boot                     arranca (model_store_load) e imprime "MODELO vN MIN m"
 *   harness ota <paquete.ncm> [N]    arranca e instala por OTA (model_store_install); corte tras N bytes
 * Tamaño de la partición: variable PART_SIZE (por defecto 0x8000). Lo usa tests_host/test_model_store.py.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "edge_ai.h"
#include "esp_partition.h"
#include "model_store.h"
#include "nvs_flash.h"

static esp_partition_t s_p;
static uint8_t *s_fl;
static uint32_t s_minver;
static uint32_t s_has_min;
static long s_cut = -1, s_wr;

static void report(void)
{
    printf("MODELO v%u MIN %u\n", (unsigned)edge_ai_weights_version(), (unsigned)(s_has_min ? s_minver : 0));
}

static void save(void)
{
    FILE *f = fopen("flash.bin", "wb");
    fwrite(s_fl, 1, s_p.size, f);
    fclose(f);
    f = fopen("nvs.bin", "wb");
    fwrite(&s_has_min, 4, 1, f);
    fwrite(&s_minver, 4, 1, f);
    fclose(f);
}

static void load_state(uint32_t size)
{
    s_p.size = size;
    s_fl = malloc(size);
    memset(s_fl, 0xFF, size);
    FILE *f = fopen("flash.bin", "rb");
    if (f) {
        if (fread(s_fl, 1, size, f) != size) { /* partición nueva o de otro tamaño: queda borrada */ }
        fclose(f);
    }
    f = fopen("nvs.bin", "rb");
    if (f) {
        if (fread(&s_has_min, 4, 1, f) != 1 || fread(&s_minver, 4, 1, f) != 1) {
            s_has_min = 0;
        }
        fclose(f);
    }
}

const esp_partition_t *esp_partition_find_first(int t, int st, const char *l)
{
    (void)t; (void)st; (void)l;
    return &s_p;
}
esp_err_t esp_partition_read(const esp_partition_t *p, size_t off, void *d, size_t n)
{
    if (off + n > p->size) return ESP_ERR_INVALID_SIZE;
    memcpy(d, s_fl + off, n);
    return ESP_OK;
}
esp_err_t esp_partition_erase_range(const esp_partition_t *p, size_t off, size_t n)
{
    if (off % 4096 || n % 4096) return ESP_ERR_INVALID_ARG; /* como ESP-IDF: sectores enteros */
    if (off + n > p->size) return ESP_ERR_INVALID_SIZE;
    memset(s_fl + off, 0xFF, n);
    return ESP_OK;
}
esp_err_t esp_partition_write(const esp_partition_t *p, size_t off, const void *src, size_t n)
{
    if (off + n > p->size) return ESP_ERR_INVALID_SIZE;
    for (size_t i = 0; i < n; i++) {
        if (s_cut >= 0 && s_wr >= s_cut) {
            printf("CORTE %ld\n", s_wr);
            save();
            exit(0);
        }
        s_fl[off + i] &= ((const uint8_t *)src)[i]; /* la flash solo pasa bits de 1 a 0 */
        s_wr++;
    }
    return ESP_OK;
}
esp_err_t nvs_flash_init(void) { return ESP_OK; }
esp_err_t nvs_open(const char *ns, int m, nvs_handle_t *h) { (void)ns; (void)m; *h = 1; return ESP_OK; }
esp_err_t nvs_get_u32(nvs_handle_t h, const char *k, uint32_t *v)
{
    (void)h; (void)k;
    if (!s_has_min) return ESP_ERR_NOT_FOUND;
    *v = s_minver;
    return ESP_OK;
}
esp_err_t nvs_set_u32(nvs_handle_t h, const char *k, uint32_t v) { (void)h; (void)k; s_has_min = 1; s_minver = v; return ESP_OK; }
esp_err_t nvs_commit(nvs_handle_t h) { (void)h; return ESP_OK; }
void nvs_close(nvs_handle_t h) { (void)h; }

static uint8_t *readfile(const char *p, long *n)
{
    FILE *f = fopen(p, "rb");
    if (!f) { perror(p); exit(2); }
    fseek(f, 0, SEEK_END);
    *n = ftell(f);
    rewind(f);
    uint8_t *b = malloc((size_t)*n);
    if (fread(b, 1, (size_t)*n, f) != (size_t)*n) { exit(2); }
    fclose(f);
    return b;
}

int main(int argc, char **argv)
{
    if (argc < 2) return 2;
    uint32_t size = (uint32_t)strtoul(getenv("PART_SIZE") ? getenv("PART_SIZE") : "0x8000", NULL, 0);
    const char *mode = argv[1];
    if (strcmp(mode, "reset") == 0) {
        remove("flash.bin");
        remove("nvs.bin");
        return 0;
    }
    load_state(size);
    if (strcmp(mode, "usb") == 0 && argc > 2) {
        long n;
        uint8_t *b = readfile(argv[2], &n);
        memset(s_fl, 0xFF, size);
        memcpy(s_fl, b, (size_t)n);
    } else if (strcmp(mode, "boot") == 0) {
        model_store_load();
        report();
    } else if (strcmp(mode, "ota") == 0 && argc > 2) {
        model_store_load();
        long n;
        uint8_t *b = readfile(argv[2], &n);
        s_cut = argc > 3 ? atol(argv[3]) : -1;
        s_wr = 0;
        esp_err_t e = model_store_install(b, (uint32_t)n);
        printf("INSTALL %d\n", e);
        report();
    } else {
        return 2;
    }
    save();
    return 0;
}

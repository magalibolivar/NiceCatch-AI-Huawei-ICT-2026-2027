#pragma once
#include <stdio.h>
#include "esp_err.h"
#define ESP_LOGI(tag, fmt, ...) printf("   I %s: " fmt "\n", tag, ##__VA_ARGS__)
#define ESP_LOGW(tag, fmt, ...) printf("   W %s: " fmt "\n", tag, ##__VA_ARGS__)

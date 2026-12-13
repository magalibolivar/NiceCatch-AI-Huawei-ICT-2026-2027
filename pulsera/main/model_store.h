/*
 * SPDX-License-Identifier: CC0-1.0
 * Load a signed model package from the "ncmodel" partition at boot (see model_store.c).
 */
#pragma once

#include <stdint.h>

#include "esp_err.h"

/** @brief Call once at boot, before edge_ai_task_init(). Never fatal: on any problem v1 stays. */
esp_err_t model_store_load(void);

/** @brief OTA (model_rx.h finished): verify, write to the slot not in use, then switch the edge AI to it.
 *  On any failure the model in use is untouched. */
esp_err_t model_store_install(const uint8_t *pkg, uint32_t len);

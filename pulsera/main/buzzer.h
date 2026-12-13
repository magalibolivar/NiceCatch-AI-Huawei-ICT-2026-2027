/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * Active buzzer on CONFIG_NICECATCH_BUZZER_GPIO (-1 = not fitted). Only used by
 * the wearer check-in (checkin.h). NOT TESTED ON HARDWARE YET: the prototype
 * has no buzzer; pin and wiring in PINOUT.md.
 */
#pragma once

#include <stdbool.h>

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/* false if no buzzer is configured. */
bool buzzer_present(void);
esp_err_t buzzer_init(void);
void buzzer_set(bool on);

#ifdef __cplusplus
}
#endif

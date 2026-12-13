/*
 * SPDX-License-Identifier: CC0-1.0
 *
 * See buzzer.h. Active buzzer (it has its own oscillator): the pin just
 * switches it on and off through a transistor, no PWM needed.
 */
#include "buzzer.h"

#include "sdkconfig.h"

#if CONFIG_NICECATCH_BUZZER_GPIO >= 0
#include "driver/gpio.h"

bool buzzer_present(void)
{
    return true;
}

esp_err_t buzzer_init(void)
{
    gpio_config_t cfg = {
        .pin_bit_mask = 1ULL << CONFIG_NICECATCH_BUZZER_GPIO,
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    esp_err_t err = gpio_config(&cfg);
    if (err == ESP_OK) {
        gpio_set_level(CONFIG_NICECATCH_BUZZER_GPIO, 0);
    }
    return err;
}

void buzzer_set(bool on)
{
    gpio_set_level(CONFIG_NICECATCH_BUZZER_GPIO, on ? 1 : 0);
}

#else /* no buzzer fitted: no check-in (checkin_init(0)) */

bool buzzer_present(void)
{
    return false;
}

esp_err_t buzzer_init(void)
{
    return ESP_OK;
}

void buzzer_set(bool on)
{
    (void)on;
}

#endif

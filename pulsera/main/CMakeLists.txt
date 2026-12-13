# gl_hmac_sha256.c lives in master/main/ and is shared with the master: it
# verifies the ESP-NOW discovery ACK tag (ESPNOW_PROTOCOL.md section 6).
idf_component_register(SRCS "hello_world_main.c" "mpu6050.c" "status_led.c"
                             "fall_detector.c" "telemetry.c" "power_button.c"
                             "espnow_link.c" "window_capture.c" "button_logic.c" "sos.c"
                             "edge_ai.c" "edge_ai_task.c" "ai_trigger.c" "checkin.c" "buzzer.c"
                             "model_update.c" "model_store.c" "model_slots.c" "model_rx.c"
                             "activity_summary.c"
                             "../../master/main/gl_hmac_sha256.c"
                       PRIV_REQUIRES esp_driver_i2c esp_driver_gpio esp_timer
                                     esp_wifi esp_event esp_netif nvs_flash
                                     mbedtls esp_partition
                       INCLUDE_DIRS ""
                       PRIV_INCLUDE_DIRS "../../master/main")

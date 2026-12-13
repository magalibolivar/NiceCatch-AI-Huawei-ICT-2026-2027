set(srcs "main.c" "window_reassembly.c" "uplink_msg.c" "offline_queue.c"
         "iotda_proto.c" "gl_hmac_sha256.c" "master_config.c" "wifi_sta.c" "iotda_mqtt.c")

# IoTDA CA: by default the ESP-IDF certificate bundle; with
# NICECATCH_IOTDA_CA_EMBED, the PEM downloaded from the IoTDA console.
set(embed "")
if(CONFIG_NICECATCH_IOTDA_CA_EMBED)
    set(embed "certs/iotda_ca.pem")
endif()

idf_component_register(SRCS ${srcs}
                       PRIV_REQUIRES esp_wifi esp_event esp_netif nvs_flash esp_timer mqtt mbedtls
                       INCLUDE_DIRS "."
                       EMBED_TXTFILES ${embed})

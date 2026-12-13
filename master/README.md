# Master NiceCatch (ESP32)

Recibe al collar por ESP-NOW y manda sus datos por dos caminos, combinables:

| Modo | Qué hace | Para qué |
|---|---|---|
| `usb` | Imprime una línea JSON por mensaje por el USB (igual que siempre) | webapp, o `nube/puente/serial_bridge.py` en una PC |
| `mqtt` | Publica directo en Huawei Cloud IoTDA por el WiFi de la casa (MQTT/TLS) | sin PC: Master enchufado a un cargador |
| `both` (default) | Las dos cosas | demo: la webapp muestra y la nube decide |

`mqtt`/`both` sin WiFi o IoTDA configurados caen a `usb` (con un aviso en el log).

## Compilar y flashear

Necesita ESP-IDF 5.x (probado solo en sintaxis, ver "Qué no está verificado").

```
cd master
idf.py set-target esp32c3        # o esp32, cualquier placa sirve
idf.py menuconfig                # "NiceCatch master" (ver abajo)
idf.py build flash monitor
```

`sdkconfig.defaults` agranda la partición de la app (WiFi + TLS + MQTT no entran en 1 MB) y no
tiene ningún secreto. Lo que se carga en menuconfig queda en `sdkconfig`, que está en `.gitignore`:
**no lo subas** ni copies claves a `sdkconfig.defaults`.

## Configuración

Dos lugares; NVS gana sobre Kconfig:

| Kconfig (`menuconfig`) | Clave NVS (`nicecatch`) | Qué es |
|---|---|---|
| `NICECATCH_UPLINK_*` | `uplink` | `usb`, `mqtt` o `both` |
| `NICECATCH_WIFI_SSID` / `_PASSWORD` | `wifi_ssid` / `wifi_pass` | WiFi de la casa (2,4 GHz) |
| `NICECATCH_IOTDA_HOST` / `_PORT` | `iotda_host` / `iotda_port` | Dirección MQTTS de acceso de dispositivos de IoTDA (consola > Overview > Access Details), puerto 8883 |
| `NICECATCH_IOTDA_DEVICE_ID` / `_SECRET` | `device_id` / `device_secret` | Del dispositivo registrado en IoTDA (autenticación por secreto) |
| `NICECATCH_ESPNOW_PMK` / `_LMK` | `espnow_pmk` / `espnow_lmk` | Claves ESP-NOW, 32 hex cada una, **iguales en el collar** |
| `NICECATCH_MASTER_ESPNOW_CHANNEL` | `espnow_channel` | Canal en modo `usb` (con WiFi manda el router) |
| `NICECATCH_IOTDA_CA_EMBED` | — | Usar `main/certs/iotda_ca.pem` en vez del paquete de CAs de ESP-IDF |

**Sin recompilar, por USB** (cualquier terminal serie a 115200, o `idf.py monitor`): una línea JSON
por clave y después reiniciar. La respuesta no repite contraseñas ni claves.

```
{"cmd":"set_config","key":"wifi_ssid","value":"MiCasa"}
{"cmd":"set_config","key":"wifi_pass","value":"..."}
{"cmd":"set_config","key":"iotda_host","value":"xxxx.st1.iotda-device.sa-brazil-1.myhuaweicloud.com"}
{"cmd":"set_config","key":"device_id","value":"..."}
{"cmd":"set_config","key":"device_secret","value":"..."}
{"cmd":"set_config","key":"uplink","value":"both"}
{"cmd":"reboot"}
```

`"value":""` borra la clave (vuelve al valor de Kconfig). Los valores no pueden tener `"`.
`set_config` y `reboot` solo se aceptan por USB, nunca desde la nube.

## IoTDA

Lo que publica el Master es **lo mismo que publica el puente** (`serial_bridge.py --iotda`), así que
FunctionGraph (`nube/functiongraph/index.py`) no cambia:

- **Conexión**: `clientId = {device_id}_0_0_{AAAAMMDDHH UTC}`, usuario = `device_id`, contraseña =
  HMAC-SHA256 con el timestamp como **clave** y el secreto como **mensaje**, en hex. Verificado
  contra la documentación de Huawei (su ejemplo: secreto `12345678`, hora `2025041401` →
  `c75150e6…820a`) y contra el puente. La hora sale de SNTP; con tipo de firma `0` IoTDA no la
  controla, así que si SNTP tarda igual conecta.
- **Subida**: tópico `$oc/devices/{device_id}/sys/messages/up`, QoS 1, cuerpo
  `{"name":"<type>","content":<la misma línea JSON del USB>}`. Solo los tipos que reenvía el puente:
  `event`, `window`, `window_incomplete`, `status`, `link` (las muestras no).
- **Comandos desde la nube**: se suscribe a `$oc/devices/{device_id}/sys/commands/#` y contesta en
  `.../sys/commands/response/request_id={id}` con `{"result_code":0|1,"response_name":...,"paras":{"result":...}}`.
  Comandos: `reset_alert`, `set_active`, `set_debug_mode` (`paras: {"value": true|false}`); con
  `result_code` 1 si el collar no está emparejado. También acepta mensajes en
  `.../sys/messages/down` con el JSON del USB (`{"cmd":"reset_alert"}`), crudo o en formato de
  sistema. Con esto FunctionGraph puede apagar la alerta del collar al tocar "Resuelto" (hoy no lo
  hace: falta llamar a la API de comandos de IoTDA desde `nube/`).
- **TLS**: por defecto valida el certificado de IoTDA con el paquete de CAs de ESP-IDF. Si la
  conexión falla por certificado, bajar el CA desde la consola de IoTDA, guardarlo como
  `main/certs/iotda_ca.pem` y activar `NICECATCH_IOTDA_CA_EMBED`.

### Sin Internet

Si se cae el WiFi o IoTDA, el Master sigue recibiendo al collar e imprimiendo por USB, y guarda en
RAM lo crítico: hasta 16 eventos `fall_confirmed` / `ai_fall` / `sos` y las últimas 3 ventanas.
Al volver la conexión los manda **primero los eventos**, después las ventanas, de a uno, y borra
cada uno recién cuando IoTDA confirma (PUBACK). Puede llegar alguno repetido: la nube ya deduplica
(SOS por `ts_ms`, caídas por incidente). `status`, `link` y los demás eventos se pierden si no hay
conexión. Si el Master se reinicia, la cola se pierde (está en RAM).

## ESP-NOW (protocolo v3)

Detalle en `pulsera/ESPNOW_PROTOCOL.md`. Lo importante:

- **Canal**: cuando el Master se conecta al router, el canal lo elige el router. El collar ya no
  usa un canal fijo: **lo busca** (manda `ANNOUNCE` en cada canal, 1 a 13, hasta que el Master le
  contesta con un `ACK` que dice su canal; ~2,6 s la vuelta completa). Si el Master deja de mandar
  su latido (cada 2 s) durante 7 s, el collar busca de nuevo: sirve si el router cambia de canal o
  el Master se reinicia. Mientras busca, las caídas y SOS esperan en el collar (hasta 4).
- **Cifrado**: con PMK y LMK cargadas en los dos, todo lo unicast va cifrado por ESP-NOW (CCMP) y el
  `ACK` lleva una firma HMAC con la LMK, así nadie puede hacerse pasar por el Master. Sin claves
  funciona igual, sin cifrar (aviso en el log). Si las claves no coinciden, no se emparejan y el
  collar lo dice en su log.

Claves nuevas (las mismas en Master y collar):

```
python -c "import secrets; print(secrets.token_hex(16)); print(secrets.token_hex(16))"
```

En el Master: menuconfig o `set_config` (`espnow_pmk`, `espnow_lmk`). En el collar: menuconfig
(*NiceCatch (collar) > ESP-NOW link*) o una imagen de NVS:

```
# claves_collar.csv (NO subir al repo)
key,type,encoding,value
nicecatch,namespace,,
espnow_pmk,data,string,<32 hex>
espnow_lmk,data,string,<32 hex>

python $IDF_PATH/components/nvs_flash/nvs_partition_generator/nvs_partition_gen.py generate claves_collar.csv nvs.bin 0x6000
esptool.py --chip esp32c3 write_flash 0x9000 nvs.bin    # partición nvs de la tabla por defecto
```

## Archivos

| Archivo | Qué hace | Probado en la PC |
|---|---|---|
| `main.c` | ESP-NOW (ACK, latido, cifrado), reparto USB/MQTT, comandos por USB | sintaxis |
| `iotda_mqtt.c` | Cliente esp-mqtt: conexión, subida, cola offline, comandos | sintaxis |
| `wifi_sta.c` | WiFi con reconexión, SNTP, sin ahorro de energía (si no, no oye ESP-NOW) | sintaxis |
| `master_config.c` | Kconfig + NVS | sintaxis |
| `iotda_proto.c` | clientId/contraseña, tópicos, cuerpos | `test_master_iotda.c`, `test_master_iotda_auth.py` |
| `gl_hmac_sha256.c` | SHA-256/HMAC propio (también lo compila el collar) | ídem |
| `uplink_msg.c` | Líneas JSON, prioridades, parser de comandos | `test_master_msg.c` |
| `offline_queue.c` | Cola offline | `test_master_queue.c` |
| `window_reassembly.c` | Rearma la ventana (ahora también a un callback) | `test_master_msg.c`, `window_pipeline.c` |
| `espnow_protocol.h` | Copia idéntica del de `pulsera/main/` (incluye la búsqueda de canal) | `test_master_chan_scan.c` |

Pruebas (desde la raíz del repo):

```
gcc -std=c11 -Wall -Wextra -Werror -Imaster/main tests_host/test_master_iotda.c \
    master/main/gl_hmac_sha256.c master/main/iotda_proto.c -o /tmp/t1 && /tmp/t1
gcc -std=c11 -Wall -Wextra -Werror -Imaster/main tests_host/test_master_msg.c \
    master/main/uplink_msg.c master/main/window_reassembly.c -o /tmp/t2 && /tmp/t2
gcc -std=c11 -Wall -Wextra -Werror -Imaster/main tests_host/test_master_queue.c \
    master/main/offline_queue.c -o /tmp/t3 && /tmp/t3
gcc -std=c11 -Wall -Wextra -Werror -Ipulsera/main -Imaster/main tests_host/test_master_chan_scan.c \
    master/main/gl_hmac_sha256.c -o /tmp/t4 && /tmp/t4
python tests_host/test_master_iotda_auth.py
```

## Qué no está verificado

- No se compiló con ESP-IDF (no estaba instalado): los archivos con hardware se revisaron con
  `gcc -fsyntax-only` contra headers falsos mínimos. Primer `idf.py build` puede pedir ajustes
  chicos de API según la versión de ESP-IDF.
- No se probó con un router ni con IoTDA reales: falta confirmar el CA (paquete de ESP-IDF vs.
  certificado de la consola), que el collar encuentre al Master en el canal del router y la
  recepción ESP-NOW mientras el WiFi reconecta.
- `MASTER_COMPANION.md` es la especificación original (v2, solo USB); este README la reemplaza.

# Modelo firmado en el collar (actualización por USB hoy, OTA de IoTDA después)

Estado (09/12/2026): verificación probada en PC con el mismo C del firmware
(`tests_host/test_model_update.py`, 15/15) y cadena OTA completa (`tests_host/test_model_ota.py`, 25/25). Integración con ESP-IDF (`model_store.c`) **escrita, sin
compilar ni probar en el collar** (falta `mpu6050.c`/`status_led.c` en el repo para compilar).

## Qué hace el collar al arrancar
1. Busca la partición `ncmodel`. Si no está o está vacía, usa la v1 compilada.
2. Verifica el paquete: formato, SHA-256 de los pesos, firma ECDSA P-256 con la clave pública compilada
   (`main/model_pubkey.h`), anti-rollback (versión >= la última aceptada, guardada en NVS) y valores finitos.
3. Si todo está bien, la red usa esos pesos; si no, sigue con los que tenía y lo informa por log.

## Tabla de particiones (agregar al `partitions.csv` del proyecto)
```
# Name,   Type, SubType, Offset,  Size
ncmodel,  data, 0x40,    ,        0x8000
```
(Dos ranuras de 16 KB para la OTA; el paquete ocupa ~11,1 KB. Con 0x4000 funciona solo la carga por USB.) En `sdkconfig`: `CONFIG_PARTITION_TABLE_CUSTOM=y`.

## Cargar un paquete por USB
```
parttool.py --port COMx write_partition --partition-name ncmodel --input paquete_v3.ncm
```
El paquete lo genera `nube/entrenamiento/aprobar_version.py` (lo corre quien aprueba, con su clave privada).

## Clave de aprobación
`main/model_pubkey.h` hoy tiene una **clave de desarrollo**. Antes de cargar pesos en un collar real,
quien aprueba corre en su computadora `python nube/entrenamiento/aprobar_version.py --nueva-clave <ruta fuera del repo>`:
eso regenera `model_pubkey.h` y `nube/nicecatch/aprobacion_pub.der` (públicas). La privada no se sube a ningún lado.

## OTA (implementado y probado en PC; falta el pegamento de ESP-IDF, tarea M7)
1. IoTDA avisa al Master con un evento `software_upgrade` (`master/main/iotda_ota.h`). Ese evento trae versión,
   URL HTTPS, tamaño y sha256.
2. El Master baja el archivo y compara el sha256. Si coincide, se lo manda al collar por ESP-NOW en trozos de
   200 B (`GL_MSG_MODEL_*`, `master/main/model_tx.h`), guiado por el "próximo offset" que pide el collar. Así,
   las pérdidas, los duplicados y los reinicios se resuelven solos, y un corte del Master se retoma donde quedó.
3. El collar arma el paquete en RAM (`pulsera/main/model_rx.h`). Verifica el sha256 y después la firma, el
   formato, el anti-rollback y los valores. Recién entonces lo escribe en la ranura **que no está en uso**
   (`model_slots.h`, `model_store_install()`). La longitud se escribe al final, como marca de que la ranura está
   completa.
4. Al arrancar se elige la mayor versión válida de las dos ranuras. Si una ranura quedó a medio escribir, no
   cuenta, y sigue la otra. Si no hay ninguna válida, queda la v1 compilada.
5. El Master informa el progreso y el resultado a IoTDA con `upgrade_progress_report`.

La firma la verifica el collar con su propia clave: ni IoTDA, ni la red, ni el Master pueden colar un modelo.

### Cosas a respetar al escribir el pegamento (M7), de la auditoría A2

- **Collar cargado por USB:** el paquete en uso vive dentro de la ranura 0, así que la primera OTA escribe en
  la ranura 1. `model_store.c` ya lo hace. Probado con cortes de luz en `tests_host/test_model_store.py`.
- **Después de escribir y aplicar el paquete,** llamar a `mrx_installed()`. Si el Master repite el END porque
  se perdió la respuesta, `mrx_end()` devuelve `MRX_ALREADY_INSTALLED`: hay que contestar INSTALADO sin
  escribir nada.
- **`mrx_chunk()` y `mrx_end()` reciben la versión** del mensaje. Los trozos atrasados de otra transferencia
  se ignoran.
- **El Master tiene topes:** 8 intentos sin avance, 8 reinicios del collar y un máximo de intercambios por
  transferencia (`MTX_MAX_EXCHANGES`). Al llegar a cualquiera, informa la falla a IoTDA.
- **Antes de descargar,** el Master tiene que chequear `file_size ≤ MPKG_LEN`.
- **En el collar, no verificar la firma ECDSA dentro del callback de ESP-NOW,** que corre en la tarea de WiFi.
  Hay que pasarla a la tarea principal.
- **No reusar el buffer de `mrx_t`** mientras `model_store_install()` escribe la flash.
- **Ranuras:** se redondean a sectores de 4 KB, así que una partición de tamaño impar (0x9000) también
  funciona.

# Backlog al 11/12/2026: tareas por persona y de los agentes

**Qué ya está:**
- Detección y alertas graduadas.
- Segundo disparador de ventanas para la IA (`docs/experimentos/segundo_disparador.md`).
- Ciclo completo de mejora del modelo: exportar etiquetas → entrenar en ModelArts → compuerta pareada →
  registro → sombra → aprobación firmada → promoción o vuelta atrás. Validado en Huawei Cloud
  (`docs/evidencias/functiongraph_v11_validacion.md`).
- Actualización firmada del modelo del collar: dos ranuras, transferencia por ESP-NOW, avisos OTA de IoTDA.
  Probada en PC: 25/25 casos.
- Pantalla de demo (`demo/`): 5 casos reales, entre ellos una caída que el collar no ve y que el segundo
  disparador rescata; la red v1 corre en el navegador (igual a la nube); modo presentación con la historia en
  4 pasos; cronómetro de 5 min; modo en vivo con el Master por USB. Pruebas: 24/24.

Todo lo que sigue necesita el collar real o una decisión del equipo.

**Personalización:** no se presenta como capacidad demostrada. Se vuelve a evaluar con datos propios
(tarea F6), con el diseño de `docs/experimentos/` y la crítica de los agentes.

**Seguridad:** ningún adulto mayor hace caídas. Solo hacen movimientos cotidianos. Las caídas simuladas las
hace alguien del equipo, sobre colchón y con otra persona cuidando.

## Reparto (decidido el 11/12/2026)

El calendario con fechas y estados está en el Drive del equipo: «Plan de trabajo hasta la entrega (12-12 al 10-01)».
Esta página tiene el detalle técnico de cada tarea.

- **Matías: todo lo físico.** Compras, armado y buzzer, cargar el collar y probarlo puesto, tiempo y consumo,
  y la OTA en el dispositivo.
- **Florencia: compilación, tomas y análisis.** Deja el collar compilando en su compu (M1, M2). No necesita el
  hardware, así ya no depende todo de que Mati sepa compilar. Después graba las tomas y las analiza el mismo
  día con `modelo/analizar_tomas.py`.
- **Magalí: competencia, aprobaciones y coordinación.** Organización, inscripción de los 4, grupos de Telegram,
  clave de aprobación, video y ensayos.
- **Para que Florencia pueda hacer M1,** Matías tiene que subir antes al repo `mpu6050.c` y `status_led.c` (hoy
  no están en `pulsera/main/`).
- **Los IDs no cambian** (M1, F1, …), así las referencias de otros documentos siguen valiendo.

## Matías (lo físico: compras, armado, collar puesto), antes del 20/12

| # | Tarea | Instrucciones | Componentes | Aceptación | Evidencia |
|---|---|---|---|---|---|
| F1 | Comprar lo que falta | guardar los tickets | buzzer pasivo 3,3 V, LiPo 500 mAh, botón, interruptor, cordón | lista con precio real (corrige el costo del Template) | fotos de tickets |
| F2 | Buzzer en GPIO4 | ver `pulsera/PINOUT.md`; `CONFIG_NICECATCH_BUZZER_GPIO=4` | buzzer, cables | ante una caída dudosa suena 200 ms cada 1 s, durante 30 s | video |
| M3 | Primer arranque | `idf.py flash monitor` | cable USB-C de datos | log «no ncmodel partition» o «ncmodel is empty: using built-in v1» | log |
| M4 | Segundo disparador en el collar | collar puesto, 10 min de actividad normal + 5 golpes secos sobre la mesa | collar montado | cada ventana del disparador sale con outcome `ai_trigger`; nunca alarma con p < 0,9; casi nunca aparece el log «second trigger: window … dropped» | log + recuento de ventanas por hora |
| M5 | Paquete firmado por USB | `parttool.py write_partition --partition-name ncmodel --input paquete_v4.ncm` (cuando v4 esté aprobada) | — | log «edge AI now runs signed model v4» | log + video corto |
| M6 | Rechazo de un paquete alterado | cambiar 1 byte del `.ncm` y cargarlo | — | log «rejected (hash)» y sigue el modelo anterior | log |
| M7 | Pegamento de la OTA (ESP-IDF) | Master: bajar el paquete con `esp_http_client` (HTTPS + `Authorization: Bearer`) según `iotda_ota.h` y mandarlo con `model_tx.h`; collar: atender `GL_MSG_MODEL_*` con `model_rx.h` y escribir con `model_slots.h` | Master + collar | actualización por aire de v1 a v4; si se corta la luz a mitad, el collar arranca con el modelo anterior | video + log de ambos |
| M8 | Tiempo de la red en el collar | timestamp antes y después de `edge_ai_classify` | — | p95 < 500 ms y el muestreo a 100 Hz no se corta | tabla de 20 medidas |
| M9 | Consumo | multímetro en serie con la batería: reposo, ESP-NOW, ventana, CNN | multímetro | valores en mA | foto + tabla |
| M10 | Resumen por minuto (métricas de actividad) | con el firmware que incluye `activity_summary.c`: `idf.py flash monitor`, collar puesto 20 min (caminar, sentarse, acostarse 2 min y levantarse) | collar + Master conectado a Internet | una línea `{"type":"activity_min",...}` por minuto en el USB del collar; cada 15 min un mensaje `activity` en IoTDA (Mensajes del dispositivo); al caminar `steps` > 0 y al acostarse `posture` 2 | log USB + captura de IoTDA |

## Florencia (compilación, tomas y análisis): M1–M2 antes del 18/12, tomas antes del 27/12

| # | Tarea | Instrucciones | Componentes | Aceptación | Evidencia |
|---|---|---|---|---|---|
| M1 | Compilar el collar completo | subir `mpu6050.c` y `status_led.c` a `pulsera/main/`; `idf.py build` | ESP32-C3, ESP-IDF 5.x | compila sin warnings nuevos; incluye `ai_trigger.c`, `model_update.c`, `model_store.c` | log de compilación |
| M2 | Tabla de particiones del modelo | `partitions.csv` con `ncmodel, data, 0x40, , 0x8000` (2 ranuras de 16 KB, `model_slots.h`) y `CONFIG_PARTITION_TABLE_CUSTOM=y` | — | `idf.py partition-table` muestra `ncmodel` de 32 KB | captura |
| F3 | Tomas de actividad segura | `dataset/PROTOCOLO_GRABACION.md`: sentarse fuerte, agacharse rápido, collar soltado o golpeado, caminar, escaleras | collar + Master + notebook | ≥ 3 personas, ≥ 5 repeticiones por actividad | archivos en `dataset/` (no van al repo) |
| F4 | Caídas simuladas (solo el equipo) | protocolo de grabación, con colchón y otra persona cuidando | colchón | ≥ 20 caídas de 4 tipos; anotar el segundo de cada impacto | archivos + video |
| F5 | Tiempo de aviso de punta a punta | cronómetro desde el impacto hasta que llega el Telegram al teléfono | teléfono | 20 medidas; p95 < 10 s | planilla |
| F6 | **Caídas sin ventana con nuestro collar** | con las tomas de F4: `python modelo/analizar_tomas.py dataset/convertido/propio_100hz.npz` (cuenta cuántas caídas no generan ventana de la máquina y cuántas recupera el segundo disparador) | — | tabla por tipo de caída | CSV + resumen |
| F8 | **Calibrar las métricas de actividad** | grupo «Métricas» del grabador: `pasos_50`, `pasos_50_lento`, `levantarse_cama`, `acostada_quieta`, `sin_puesto` (detalle en `dataset/PROTOCOLO_GRABACION.md`); después `python modelo/calibrar_metricas.py dataset/convertido/propio_100hz.npz` | collar + notebook | 3 tomas por etiqueta y por persona (3 personas); error de pasos y umbral sugerido en `modelo/resultados_metricas/resumen.md` | resumen + `tomas.csv` |
| F7 | **Ventanas y falsas alarmas por día** | 3 personas usan el collar 4 h en su rutina normal, grabando con la etiqueta `uso_diario` en tomas de 30 min; después el mismo `analizar_tomas.py` | collar cargado | ventanas por hora, alertas por día, consumo | planilla |

## Magalí (aprobación, nube y competencia)

| # | Tarea | Instrucciones | Componentes | Aceptación | Evidencia |
|---|---|---|---|---|---|
| G1 | Crear la clave de aprobación (una sola vez) | `herramientas/aprobacion/LEEME.md`: `python generar_clave.py` en su computadora. La privada queda en `%USERPROFILE%\NiceCatch-clave\` | Python 3 + `cryptography` | pasa solo la **pública** (base64): se configura `NICECATCH_APPROVAL_PUBKEY` y se regenera `model_pubkey.h` | captura de la clave pública (nunca la privada) |
| G2 | Aprobar v4 | solo si v4 pasa la compuerta vigente en ModelArts: `python aprobar.py` con la carpeta `registro/v4` | — | `aprobacion.json`, `.sig` y `paquete_v4.ncm` en `modelarts/registro/v4/`; la nube activa v4 | archivos en OBS + respuesta de FunctionGraph |
| G3 | Etiquetar alertas de prueba en Telegram | mandar ventanas de demo (`{"accion":"demo_ventana"}` **sin** `solo_registrar`) y responder «No fue caída» o «Fue caída» | teléfono con el bot | `{"accion":"exportar_etiquetas"}` exporta ≥ 2 ventanas | `informe.json` en `modelarts/etiquetas/` |
| G4 | Preguntar a la organización | las bases ya responden la inscripción (cada uno se registra; Néstor necesita su «Instructor Account» antes) y los cambios de integrantes (no se puede); queda el formato y la duración del video: mail enviado a Armando el 12/12, esperando respuesta | — | respuesta por escrito | mail |
| G5 | Consentimiento | actualizar `dataset/CONSENTIMIENTO.md`: datos en Brasil (LA-Sao Paulo1), retención de 90 días | — | firmado por cada participante de F3, F4 y F7 | PDF firmado (no va al repo) |
| G6 | Foto del equipo y video de la demo | guion como historia corta: la persona se cae, el collar no la confirma, el segundo disparador manda la ventana, la IA la rescata y llega el aviso. Usar `demo/index.html#presentacion` (los 4 pasos) y, con el collar, el botón «En vivo (USB)» | teléfono | foto ≤ 2 MB; video ≤ 5 min | archivos |
| G7 | Grupo de Telegram "familia" para la demo | grupo aparte (no el del equipo) con el bot de NiceCatch; todos los miembros aceptan recibir alertas de prueba; agregar su chat_id a `NICECATCH_CONTACTS` | teléfonos | en la demo, el aviso aparece en vivo en el grupo | hecho el 12/12: grupo «Familia de prueba NiceCatch» primero en `NICECATCH_CONTACTS`, aviso de prueba recibido (`docs/evidencias/capturas/14_telegram_grupo_familia_aviso.jpg`) |
| G8 | Ensayo con cronómetro | dos ensayos completos de la presentación de 5 min con el cronómetro de la demo (tecla C), y alguien que corta al llegar a 5:00 | cronómetro | termina en ≤ 4:45 | video del ensayo |
| G9 | Grupo de Telegram del equipo con Néstor | propuesta de Matías, para coordinar | — | grupo creado | hecho el 12/12: «NiceCatch · Huawei ICT», con los links del Drive fijados |
| G10 | Métricas en la nube | subir FunctionGraph v13 (incluye `nicecatch/metricas.py`), configurar `NICECATCH_RESUMEN_HORA` (por ejemplo 8) y decidir `NICECATCH_INACTIVIDAD_H` (0 = sin aviso) | consola de Huawei Cloud | el resumen de la mañana trae «Movimiento del …» del día anterior | captura del Telegram |

## Agentes (software, sin hardware)

| # | Tarea | Estado |
|---|---|---|
| A1 | Comparar v1–v4 con la misma metodología y generar los gráficos automáticamente | cuando termine el trabajo v4 de ModelArts |
| A2 | Auditoría independiente de la cadena OTA y del segundo disparador en firmware | hecha el 11/12: nada crítico; 5 importantes y 4 menores, todos arreglados y con prueba (`docs/auditorias/A2_ota_y_disparador.md`). Con la cola nueva, el firmware mantiene el 93,7 % |
| A6 | Desplegar FunctionGraph v12: el aviso dice «el segundo disparador mandó la ventana» y no redondea 99,7 % a 100 % | hecho el 11/12: desplegada y validada sin mandar avisos (`docs/evidencias/functiongraph_v12_despliegue.md`) |
| A7 | Demo con tomas propias | cuando estén F3/F4: `python demo/exportar_demo.py --fallalld … --propio …` | pendiente de datos |
| A3 | Herramientas para grabar, etiquetar y analizar las señales del collar (F3, F4, F6, F7) | hecho: `modelo/analizar_tomas.py` (tablas de F6 y F7; prueba 8/8) y la etiqueta `uso_diario` en el grabador para F7 (tomas de 30 min) |
| A4 | Monitor de deriva del sensor (gravedad en reposo) en telemetría y FunctionGraph | propuesto por el análisis de diferenciales; implementar después de A1 |
| A5 | Template v10.1 | solo con resultados medidos; la personalización va como hipótesis pendiente |
| A8 | Métricas de actividad tipo anillo, fase 1 (solo acelerómetro) | hecho el 12/12: resumen por minuto en el collar (`activity_summary.c`), métricas diarias con base de 14 días y avisos en la nube (`nicecatch/metricas.py`), herramienta `actividad` del agente; validado con FallAllD (`docs/experimentos/metricas_actividad.md`). Falta: F8, M10, G10 |

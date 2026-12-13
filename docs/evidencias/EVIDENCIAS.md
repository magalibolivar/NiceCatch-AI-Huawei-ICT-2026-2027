# Evidencias NiceCatch (2026-12-12 23:43:09 -0300)

Generado por `docs/evidencias/generar_evidencias.py`. Pruebas automáticas: **610/610** verificaciones.

| Suite | Tipo | Qué prueba | Resultado |
|---|---|---|---|
| nube/escalation | unitaria + integración | alertas, escalamiento, niveles, «estoy bien», etiquetas, FunctionGraph local | 92/92 |
| nube/politica | unitaria | quién decide (collar nunca silenciado) | 13/13 |
| nube/red | unitaria | red en numpy, invariancia a la rotación | 10/10 |
| nube/agente | integración | agente y servidor MCP | 44/44 |
| nube/recordatorios | integración | recordatorios y clima | 53/53 |
| nube/despliegue | integración | configuración y scripts de despliegue | 74/74 |
| nube/exportar | integración | exportación de ventanas etiquetadas | 16/16 |
| nube/ciclo | integración | compuerta, sombra, aprobación firmada, promoción y rollback | 15/15 |
| nube/resiliencia | integración | el aviso sale aunque falle OBS; temporizador; webhook | 6/6 |
| nube/metricas | unitaria + integración | métricas diarias (pasos, noche, levantadas), su base de 14 días, desvíos, resumen y aviso de inactividad | 34/34 |
| nube/panel | unitaria + integración | Panel web: permisos por persona, link de un solo uso, sesiones, datos reales sin ceros falsos, alertas y registro de accesos | 58/58 |
| nube/ajustes | unitaria + integración | /ajustes: la titular elige por Telegram la hora y las partes del resumen de la mañana; nadie más puede | 19/19 |
| nube/conexion | unitaria + integración | Aviso de desconexión: collar sin receptor o receptor sin nube, un aviso por episodio y la vuelta | 26/26 |
| nube/web | integración (servidor local) | Landing: archivos completos, sin restos del lienzo; servidor con CSP, videos con Range y nada fuera de web/ | 23/23 |
| collar/red_en_C | compilación + unitaria (PC) | la red en C del collar = numpy | OK |
| collar/modelo_firmado | compilación + unitaria (PC) | paquete firmado: acepta válido, rechaza alterado/otra clave/rollback/NaN | 15/15 |
| collar/segundo_disparador | compilación + equivalencia (PC) | disparador en C = referencia Python en los 2292 ensayos de FallAllD + casos sintéticos | 6/6 |
| collar/almacen_modelo | compilación + integración (PC) | model_store.c real: USB + OTA con cortes de luz, anti-rollback desde NVS, particiones de tamaño impar | 11/11 |
| ota/cadena_completa | compilación + integración (PC) | aviso IoTDA -> ESP-NOW con pérdidas/cortes/reinicios -> verificación -> 2 ranuras -> cortes de luz | 30/30 |
| collar/resumen_actividad | compilación + validación (PC) | resumen por minuto en C: sintéticos + 2292 ventanas de FallAllD cuello (pasos, postura, levantadas) | 16/16 |
| modelo/analisis_tomas | integración | F6/F7 sobre tomas armadas con FallAllD: rescate del caso e, reposo sin ventanas, cuentas que cierran | OK |
| modelo/calibrar_metricas | integración | F8: pasos contados, levantadas, acostada quieta vs. collar en la mesa, sugerencia de umbrales | 8/8 |
| demo/pantalla | integración + navegador | 5 casos reales (incluido el rescate del segundo disparador), red v1 en el navegador = nube, presentación, cronómetro y ventana en vivo del Master | 11/11 |
| collar/checkin | compilación + unitaria (PC) | consulta al portador y guarda del botón | 30/30 |
| collar/sos | compilación + unitaria (PC) | botón y SOS | OK |
| collar/ventanas_disparador | compilación + unitaria (PC) | cola del segundo disparador detrás de la máquina, destrabe tras latch/reset, anillo y cola llenos | OK |

## Artefactos (sha256)

- `nube/dist/functiongraph.zip`: `8851cf342f9cca74f7a3d598578e86ced82028142b0eafb52c96e4f741b36b9b`
- `nube/nicecatch/cnn.json`: `3e6dad139bda4454e47606981119225affec9c61e754b0d26c171a7be88d4984`
- `pulsera/main/edge_ai_weights.h`: `16adcaf432ba4101d69aeb426b369e913c4f378e748c8133ae6887990e4511fd`
- `pulsera/main/model_pubkey.h`: `b5df9ce996d099ad9824f8331800e4bd95c068ea8dad99b1d462f1cd3145097d`

## Huawei Cloud

- Trabajos de ModelArts: modelarts_v2_rechazada.txt, modelarts_v3_aprobada.txt, modelarts_v4_compuerta_rechazada.txt
- Manifiestos del registro: registro_v2_manifest_extracto.json
- Capturas: 01_modelarts_trabajos_v2_v3.jpg, 02_modelarts_v2_detalle.jpg, 03_modelarts_v2_compuerta_rechazada.png, 04_modelarts_v3_detalle.jpg, 05_modelarts_v3_compuerta_aprobada.png, 06_modelarts_trabajos_v2_v3_v4.jpg, 07_modelarts_v4_detalle.jpg, 08_modelarts_v4_compuerta_rechazada.jpg, 09_functiongraph_v11_prueba_sombra_v3.jpg, 10_functiongraph_variables_v1_sombra_v3.jpg, 11_demo_presentacion_segundo_disparador.png, 12_functiongraph_v12_prueba_ventana_maquina.jpg, 13_functiongraph_v12_codigo_desplegado.jpg, 14_telegram_grupo_familia_aviso.jpg, LEEME.md

## Sin evidencia todavía (necesita el collar)

- firmware completo compilado con ESP-IDF
- red y paquete firmado en el collar real
- tiempo de aviso de punta a punta con el collar
- tomas propias
- pruebas con adultos mayores

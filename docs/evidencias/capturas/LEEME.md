# Capturas de la consola de Huawei Cloud (LA-Sao Paulo1)

| # | Archivo | Qué muestra |
|---|---|---|
| 01 | 01_modelarts_trabajos_v2_v3.jpg | Lista de trabajos de ModelArts con v2 y v3 completados (08/12) |
| 02 | 02_modelarts_v2_detalle.jpg | Detalle del trabajo v2 |
| 03 | 03_modelarts_v2_compuerta_rechazada.png | Log de v2: la compuerta no lo aprueba |
| 04 | 04_modelarts_v3_detalle.jpg | Detalle del trabajo v3 |
| 05 | 05_modelarts_v3_compuerta_aprobada.png | Log de v3: la compuerta lo aprueba |
| 06 | 06_modelarts_trabajos_v2_v3_v4.jpg | Lista de trabajos con v2, v3 y v4 completados (10/12) |
| 07 | 07_modelarts_v4_detalle.jpg | Detalle del trabajo v4 (32 min, imagen PyTorch + MindSpore) |
| 08 | 08_modelarts_v4_compuerta_rechazada.jpg | Log de v4: sensibilidad 0.8390, pero 33 falsas alarmas (> 29) → compuerta NO aprobada |
| 09 | 09_functiongraph_v11_prueba_sombra_v3.jpg | FunctionGraph `nicecatch`: prueba `demo_ventana` con `solo_registrar` (no avisa); responde modelo v1 y la sombra v3 calcula en paralelo |
| 11 | 11_demo_presentacion_segundo_disparador.png | Pantalla de demo en modo presentación: la historia en 4 pasos con la caída que rescata el segundo disparador (FallAllD, persona 14) y el cronómetro |
| 12 | 12_functiongraph_v12_prueba_ventana_maquina.jpg | FunctionGraph v12: prueba `demo-caida-rescatada` (solo registrar, no avisa); el motivo ya dice 99.8% y no 100% |
| 13 | 13_functiongraph_v12_codigo_desplegado.jpg | FunctionGraph v12 desplegada: 200,92 KB, modificada el 11/12/2026 23:26:52 (ver `functiongraph_v12_despliegue.md`) |
| 10 | 10_functiongraph_variables_v1_sombra_v3.jpg | Variables de entorno: modelo v1 en producción, sombra v3, clave pública de aprobación; el token del bot aparece enmascarado |
| 14 | 14_telegram_grupo_familia_aviso.jpg | Grupo «Familia de prueba NiceCatch» (G7, 12/12): `NICECATCH_CONTACTS` con el grupo primero y Magalí segunda; aviso real de una ventana de demo (`caida_rescatada_ia`, collar-demo): «Posible caída (la detectó la IA; el collar no la confirmó)», 99,8 %, con «Lo atiendo» y «Resuelto». 1,3 s en FunctionGraph |
| 15 | 15_ecs_nexent_topologia.jpg | ECS `nicecatch-nexent` (13/12) para el agente en ModelEngine Nexent: 4 vCPU / 8 GiB por uso, Ubuntu 22.04, grupo de seguridad propio (solo el puerto 3000 desde una IP), EIP por tráfico, borrado programado el 20/12 |
| 16 | 16_functiongraph_v17_prueba_panel_200.jpg | FunctionGraph v17 (con /ajustes) desplegada: evento «panel-pagina» → «Execution successful», statusCode 200 y cabeceras de seguridad |
| 17 | 17_telegram_ajustes_resumen.jpg | Bot en producción (FunctionGraph v17, 12/12 23:27): la titular manda `/ajustes` y ve la hora y las partes del resumen de la mañana con botones (−1 h / +1 h, recordatorios, clima, movimiento, noche, apagar) |
| 18 | 18_nexent_herramientas_mcp_nicecatch.jpg | Nexent v2.9.2 en el ECS (13/12): el MCP `nicecatch` en solo lectura con sus 8 herramientas seleccionadas para el agente |
| 19 | 19_nexent_agente_que_paso_hoy.jpg | «Asistente NiceCatch» (DeepSeek V4.1 Flash + MCP) responde «¿Qué pasó hoy con mamá?» llamando a 5 herramientas en paralelo. **Datos de prueba**, no alertas reales |
| 20 | 20_nexent_agente_limites.jpg | Mismo agente: no da consejos de medicación y no puede pausar el collar (solo lectura; remite al bot de Telegram) |
| 21 | 21_nexent_agente_publicado.jpg | Agente publicado (v1) con su enlace y el acceso por API de Nexent |
| 22 | 22_nexent_chat_resumen_semana.jpg | Chat del agente publicado: «¿Cómo estuvo mamá esta semana?» → 3 impactos (2 descartados por collar e IA), una caída con aviso a Hija atendida en 45 s, un SOS que escaló a Vecino (2 min 30 s) y quedó sin cerrar, un corte de enlace. **Datos de prueba** |
| 23 | 23_telegram_asistente_deepseek_datos_reales.jpg | Bot de Telegram en producción (13/12 02:00) con el asistente activo (FunctionGraph + DeepSeek V4.1 Flash): «¿Qué pasó esta semana con el collar?» → resumen con los **datos reales de OBS** de las pruebas (2 alertas resueltas, 16 impactos analizados, 3 pausas; detección en pausa) |
| 24 | 24_functiongraph_v18_conexion_prueba_200.jpg | FunctionGraph v18 (aviso de desconexión, B1) en producción, 13/12 02:11: prueba «panel-pagina» → «Execution successful», 200; en el árbol aparece `conexion.py` |
| 25 | 25_functiongraph_v18_estado_dispositivo.jpg | FunctionGraph v18: prueba «estado-dispositivo» (IoTDA `device.status`, ONLINE) → `type: device.status`, `conectado: true`, sin avisos |

Copia en Drive: 04 Resultados / Capturas de la nube (ModelArts y FunctionGraph).

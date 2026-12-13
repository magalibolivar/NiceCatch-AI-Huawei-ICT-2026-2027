# FunctionGraph v18 — aviso de desconexión del collar y del receptor (B1, 13-12-2026)

**Estado (13/12 02:11): desplegada en producción.** Falta solo la regla de IoTDA, que se crea el día que se
contrate IoTDA (todavía no hay instancia: la unidad gratis está agotada en Sao Paulo y la paga se contrata
cuando el collar esté armado, ver `nube/despliegue/DESPLIEGUE_2026-12-08.md`).

## Por qué

La Planificación Estratégica (estrategia DA, debilidad D3) marca que sin este aviso NiceCatch no puede decir
«avisa» con honestidad: si el collar se queda sin batería o el receptor pierde el WiFi, una caída no llega a
nadie y nadie se entera.

## Qué hace

| Señal | De dónde sale | Aviso |
| --- | --- | --- |
| El collar no se conecta con el receptor | El receptor ya manda `{"type":"link","paired":false}` cuando deja de recibir el latido ESP-NOW del collar (cada 2 s) | 🔌 a los 30 min: «puede haberse quedado sin batería, estar fuera de alcance o habérselo sacado» |
| El receptor quedó sin conexión | IoTDA marca el dispositivo OFFLINE (MQTT con keepalive de 120 s) y una regla de reenvío de «estado del dispositivo» se lo pasa a FunctionGraph | 📡 a los 10 min: «puede ser un corte de luz o de WiFi» |
| Volvió | `link` con `paired:true`, estado ONLINE o cualquier resumen de actividad del collar | ✅ «volvió a conectarse», solo si antes se avisó |

- Se avisa a quienes reciben alertas (según los permisos del panel), una sola vez por episodio.
- No es una alerta de caída: no escala, no lleva botones y lo dice en el texto.
- El hardware no mide la batería: el aviso dice que *puede* haberse quedado sin batería, no lo afirma.
- Si el receptor está cortado, del collar no se sabe nada: se avisa solo lo del receptor.
- `NICECATCH_DESCONEXION_MIN`: sin configurar, 30 min el collar y 10 el receptor; «30» para las dos;
  «collar=30,receptor=10» por parte; «0» no avisa.

## Cómo se probó

- `nube/tests/test_conexion.py`: 26/26 (módulo y FunctionGraph local: minutos, un aviso por episodio, vuelta,
  receptor que tapa al collar, IoTDA ONLINE/OFFLINE, sin alerta de caída, «0» apagado).
- Suite completa (`docs/evidencias/generar_evidencias.py`): 610/610.
- Falta: probarlo con el receptor real (apagarlo y esperar el aviso) cuando esté armado (M3).

## Despliegue

1. Subir `functiongraph_v18.zip` a OBS `nicecatch-uai-2026/despliegue/` y cargarlo en FunctionGraph
   (Code → Upload → OBS ZIP).
2. IoTDA → Reglas → Reenvío de datos → regla nueva «estado-a-functiongraph»: fuente de datos
   **Estado del dispositivo** (device.status, update), destino **FunctionGraph** → función `nicecatch`.
   Sin esta regla, el aviso del receptor no llega (el del collar sí).
3. No hace falta variable nueva.
4. Validar: evento de prueba con
   `{"resource":"device.status","event":"update","notify_data":{"header":{"device_id":"prueba"},"body":{"status":"ONLINE"}}}`
   → responde `"type": "device.status"`.

## Despliegue en producción (13/12/2026)

- Se cargó `functiongraph_v18.zip` desde la PC (Code → Upload → Local ZIP). Antes se comprobó que el ZIP es
  idéntico, archivo por archivo, al paquete que genera hoy `nube/make_packages.py` (27 archivos).
  Última actualización de la función: 13/12/2026 02:11:09.
- Prueba `panel-pagina` → «Execution successful», statusCode 200 (captura 24).
- Prueba nueva `estado-dispositivo` (`device.status`, ONLINE, dispositivo `prueba-b1`) →
  `{"device_id": "prueba-b1", "type": "device.status", "conectado": true, "aviso": []}` (captura 25).
  Se usó ONLINE y no OFFLINE a propósito: con OFFLINE, a los 10 min el temporizador habría mandado un aviso
  real 📡 por Telegram por un dispositivo de prueba.
- El bot siguió respondiendo después del cambio (asistente con DeepSeek y comandos).
- Pendiente: regla de IoTDA «estado del dispositivo → FunctionGraph» cuando exista la instancia de IoTDA, y
  la prueba con el receptor real (apagarlo y esperar el aviso).

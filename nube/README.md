# NiceCatch en Huawei Cloud

Todo lo que corre fuera del collar y del Master: el modelo, la decisión, el
puente a la nube y el despliegue en IoTDA, FunctionGraph y ModelArts.

```
Collar --ESP-NOW--> Master --USB--> puente/serial_bridge.py --MQTT/TLS--> IoTDA
                                                                         |
                                            regla de reenvío (mensaje de dispositivo)
                                                                         v
                         Telegram <-- FunctionGraph (functiongraph/index.py) --> ModelArts (modelarts/)
                            ^  |                 |
              cuidadores ---+  +-- agente --> LLM de MaaS (deepseek-v3.2)
                                     |
                                historial + incidentes <-- servidor MCP (mcp_server/) <-- Nexent u otro cliente MCP
```

Por cada impacto, el collar manda una ventana de señal de 4 s (protocolo ESP-NOW v2,
ver `pulsera/ESPNOW_PROTOCOL.md`).

**Quién decide** (`nicecatch/policy.py` y `alerts.py`): lo que confirma el collar no se
silencia; la IA suma las caídas que el collar deja pasar.

| Collar | IA | Qué pasa |
| --- | --- | --- |
| Confirmó la caída | — | Alerta **al instante** (evento `fall_confirmed`), sin esperar a la IA |
| Confirmó la caída | Probabilidad ≥ 0,5 | La misma alerta recibe la nota «la IA coincide» |
| Confirmó la caída | Probabilidad < 0,5 | Nota «la IA la ve dudosa»; la alerta sigue abierta |
| Confirmó la caída | No responde | Nota «la IA no pudo analizarla» |
| La descartó, pero **la IA del collar** ve una caída | — | Alerta **al instante** desde el collar (evento `ai_fall`), sin esperar a la nube ni a Internet |
| La descartó y avisó su IA | Lo que diga la nube | La misma alerta recibe la nota de la IA de la nube; aunque la vea dudosa, no se apaga |
| La descartó | Probabilidad ≥ 0,5 | Alerta propia de la IA («la detectó la IA») |
| La descartó | Probabilidad < 0,5 o no responde | Sin alerta; queda registrado |
| SOS (botón) | — | Siempre alerta |

**IA en el collar** (`pulsera/main/edge_ai.c`): la misma red de MindSpore corre dentro del
ESP32-C3 (2.729 parámetros, 11 KB de flash, 173.328 multiplicaciones por ventana, en una tarea de
baja prioridad para no frenar el muestreo). Revisa cada impacto que las reglas descartan; si ve
una caída, el collar se traba en alerta y manda `ai_fall`. Da la misma probabilidad que la red
de la nube (diferencia máxima 4·10⁻⁷ en las 1.732 ventanas de FallAllD, `tests_host/test_edge_ai.py`).
En el collar decide la red sola, así que su resultado es la fila «Collar o red» de la tabla de
abajo (82,3 % de recall, 26 falsas alarmas), **también sin Internet**. La nube usa el promedio
de los dos modelos. El tiempo real en el ESP32-C3 sale en la línea `edge_ai` del USB
(`elapsed_ms`); falta medirlo en el collar.

Sin Internet en la casa, el collar detecta igual y su LED queda en alerta, pero el aviso no
puede salir: el puente lo deja pendiente, lo reintenta cada 30 s y, al volver la conexión,
lo manda aclarando a qué hora ocurrió (el escalamiento arranca desde ahí). Si la PC del
puente está apagada, no sale nada de la casa: hoy el collar no tiene alarma sonora.

## Qué hay acá

| Carpeta | Qué es |
| --- | --- |
| `nicecatch/` | El paquete: variables de la ventana, modelo (`model.json`), política, aviso por Telegram, escalamiento, historial, herramientas y agente. Solo necesita numpy. |
| `entrenamiento/train_model.py` | Entrena los árboles, valida dejando una persona afuera por vez y exporta `model.json`. |
| `entrenamiento/train_cnn_mindspore.py` | Entrena la red 1D con MindSpore (en la PC o en ModelArts) y exporta `cnn.json` y `cnn.mindir`. |
| `functiongraph/index.py` | La función que dispara IoTDA. |
| `modelarts/` | `customize_service.py` y `config.json` para publicar el modelo como servicio en tiempo real. |
| `puente/serial_bridge.py` | Lee el Master por USB y publica en IoTDA, o decide localmente (`--local`). En local también atiende Telegram (botones y agente). |
| `mcp_server/server.py` | Servidor MCP con las herramientas del agente (stdio o HTTP). |
| `tests/` | `test_nube.py` (de punta a punta), `test_politica.py` (quién decide), `test_escalation.py` (SOS, escalamiento, flujo de alertas, niveles, «estoy bien», etiquetas, sin Internet), `test_agente.py` (agente y MCP), `test_recordatorios.py` (recordatorios y clima), `test_red.py` (red de MindSpore). Ninguna necesita cuenta de Huawei Cloud. |
| `make_packages.py` | Arma `dist/functiongraph.zip`, `dist/modelarts/model/` y `dist/modelarts_entrenamiento/`. |

## Modelo

Dos modelos sobre la misma ventana. **Desde el 08/12 decide uno solo: la red de MindSpore**
(la misma que corre en el collar); los árboles y el promedio quedan como línea de base
(`NICECATCH_MODEL=arboles|red|promedio`). Con la política del sistema (alerta si el collar
confirma **o** si la IA ve una caída):

| Variante | Caídas detectadas | Recall | Falsas alarmas | Precisión | F1 |
| --- | --- | --- | --- | --- | --- |
| Collar solo | 434 de 733 | 59,2 % | 9 | 98,0 % | 0,738 |
| Collar o árboles | 609 | 83,1 % | 39 | 94,0 % | 0,882 |
| **Collar o red (MindSpore, por defecto)** | **603** | **82,3 %** | **26** | **95,9 %** | **0,885** |
| Collar o promedio | 612 | 83,5 % | 30 | 95,3 % | 0,890 |

Lo que mejora es la **detección**: 178 caídas más de las 733. Las falsas alarmas **suben**
de 9 a 30 en 1.559 actividades cotidianas (de 0,6 % a 1,9 % de las tomas). Entre los
modelos, la red es la que menos falsas alarmas suma.

Datos: todas las tomas de FallAllD con el sensor del cuello que traen acelerómetro y
giroscopio (2.292 tomas: 733 caídas y 1.559 actividades cotidianas, de 14 de las 15
personas del dataset), con el giroscopio recortado a ±500 °/s como el del collar. Caídas
simuladas por voluntarios adultos en laboratorio: **no** son pruebas con nuestro collar ni
con adultos mayores en uso real. Cada persona se evalúa con modelos que no la vieron al
entrenar; una toma cuenta como detectada si da alguna alerta. Las diferencias entre modelos
son de pocas tomas y la red varía entre corridas (recall sola: 82,0 % y 82,7 % en dos
corridas). Detalle en `modelo/results_cnn.json`.

### Niveles de alerta, confirmación del portador y etiquetas (08/12)

| Qué pasó | Nivel | Qué hace |
| --- | --- | --- |
| El collar confirmó la caída (reglas o IA del collar con p ≥ 0,95), o SOS | urgente | Avisa ya. La IA de la nube solo suma una nota; nunca la apaga ni la demora. |
| Solo la IA la vio, p ≥ 0,95 (`NICECATCH_UMBRAL_URGENTE`) | urgente | Avisa ya. |
| Solo la IA la vio, 0,5 ≤ p < 0,95 | check | Con buzzer: el collar suena `CONFIG_NICECATCH_CHECKIN_S` (30 s) y un toque corto es «estoy bien» (evento `checkin_ok`, no se avisa). Sin respuesta, se avisa. En la nube la alerta queda en espera `NICECATCH_CHECKIN_S` y al vencer se avisa igual. **Sin buzzer (hoy) está desactivado: se avisa ya.** |
| p < 0,5 | — | Sin alerta; queda en el historial. |

Por qué 0,95: en la validación por persona (FallAllD), de las 186 alertas que la red agrega
sobre el collar, las de p ≥ 0,95 son 139 caídas y 5 falsas alarmas; entre 0,5 y 0,95 son
30 caídas y 12 falsas alarmas. Son caídas simuladas en laboratorio: el corte se revisa con
datos propios.

Tres cosas separadas en cada incidente:

- **Estado del incidente** (`state`): `held` (esperando al portador), `open`, `acknowledged`,
  `resolved`, `unanswered`, `closed_wearer_ok`. Solo lo cambian «Lo atiendo», «Resuelto», el
  vencimiento de la espera y el «estoy bien» del portador.
- **Respuesta del portador** (`wearer`): `asked`, `response` = `ok` | `no_answer`. «Estoy bien»
  cierra sin escalar y avisa al primer contacto, pero **no** significa «no fue caída».
- **Clasificación del evento** (`classification`, la última etiqueta): **Fue caída / No fue
  caída / No sé**. Los botones aparecen en el aviso y al resolver; **etiquetar no cierra la
  alerta** y se puede cambiar. No se etiqueta mientras está en espera.

Todo queda en `feedback` (tipos `label`, `wearer_response`, `missed_fall`) con la ventana y la
probabilidad. `/no_detectada HH:MM qué pasó` (o la herramienta MCP `reportar_caida_no_detectada`)
registra una caída que NiceCatch no avisó, para aprender también de los falsos negativos.
Tiempos por separado en cada incidente: detección en el collar, respuesta del portador, llegada
a la nube → primer aviso, primer aviso → «Lo atiendo», primer aviso → cierre.

Las etiquetas son **candidatas** para el próximo entrenamiento: **no cambian el modelo que
decide**. Ver «Ciclo de aprendizaje seguro».

### Ciclo de aprendizaje seguro (08/12)

1. Entrenar en ModelArts (`entrenamiento/arranque_modelarts.py`, ver más abajo) con
   `--version vN`: escribe en `obs://nicecatch-uai-2026/modelarts/registro/vN/` `cnn.json`,
   `cnn.mindir`, `report_cnn.json` y `manifest.json` (SHA-256 de modelo, datos y código;
   métricas; resultado de la compuerta).
2. **Compuerta** (`nicecatch/ciclo.py`, reglas fijas antes de entrenar): sensibilidad ≥ línea
   base − 0,005; falsas alarmas ≤ línea base + 3; ninguna persona con ≥ 5 caídas pierde más de
   10 puntos; numpy = MindSpore (diferencia ≤ 1e-4 y 0 decisiones distintas). La línea base es
   v1 (`entrenamiento/linea_base_v1.npz`, sus probabilidades fuera de muestra).
3. **Sombra**: `NICECATCH_SHADOW_VERSION=vN` en FunctionGraph calcula la probabilidad de la
   candidata en cada ventana y la guarda en el historial; **nunca decide**.
4. **Promoción manual**: `NICECATCH_MODEL_VERSION=vN` (solo si su manifiesto dice que pasó la
   compuerta y el SHA-256 coincide). **Rollback**: borrar la variable → vuelve a v1, que viaja
   en el paquete.
5. El collar sigue con v1 hasta regenerar `edge_ai_weights.h` y reflashear (OTA: pendiente).

Umbrales: la validación anidada (`--nested-folds 3`, umbrales elegidos sin la persona evaluada)
da 613 caídas / 31 falsas alarmas contra 611 / 29 con los fijos 0,5 y 0,95: se mantienen los fijos.

Restricciones de la región LA-Sao Paulo1 (dic 2026): no hay flavors GPU/NPU para la imagen de
MindSpore; el trabajo usa la imagen PyTorch 1.12.1 (py3.9) en CPU `modelarts.vm.cpu.2u` y
`arranque_modelarts.py` instala `mindspore==2.0.0` del mirror interno. MindSpore 2.0 inicializa
`Conv1d`/`Dense` con normal(0; 0,01) y la red no aprende: `build_net` fija HeUniform (lo que usa
≥ 2.3). El primer trabajo (v2) salió con ese defecto y la compuerta lo rechazó. MaaS no está en
esta región (sí en AP-Hong Kong).

- **Las dos entradas no dependen de cómo esté montado el sensor**: los árboles usan módulos y
  ángulos; la red, cuatro canales (módulo de la aceleración, módulo del giro, ángulo y
  componente respecto del reposo previo). Rotar la ventana no cambia el resultado (está en las
  pruebas). Por eso lo aprendido con el sensor de FallAllD sirve para el collar.
- **Sin dependencias pesadas en la nube**: `model.json` (árboles) y `cnn.json` (pesos de la red)
  se evalúan con numpy (`predictor.py`, `cnn.py`). Al entrenar se verifica que den lo mismo que
  scikit-learn y que MindSpore (diferencia < 1e-6). `modelarts/cnn.mindir` es la red exportada
  por MindSpore, para servirla con su motor si hace falta.
- Son datos de otro sensor, con caídas simuladas por gente joven. Hay que reentrenar sumando
  tomas propias (ver `dataset/README.md`).

Reentrenar los árboles (desde la raíz del repo):

```
pip install -r nube/requirements-dev.txt
python nube/entrenamiento/train_model.py dataset/convertido/fallalld_neck_full_100hz.npz \
    --state-machine modelo [--propio dataset/convertido/propio_100hz.npz]
```

Reentrenar la red con MindSpore (en la PC, Python 3.9 a 3.11, unos 15 min en CPU con la validación):

```
pip install mindspore "numpy<2" scikit-learn
python nube/entrenamiento/train_cnn_mindspore.py --data_url dataset/convertido --train_url salida/
# copiar salida/cnn.json a nube/nicecatch/ y salida/cnn.mindir a nube/modelarts/
python nube/entrenamiento/export_cnn_c.py      # y los pesos al collar (pulsera/main/edge_ai_weights.h)
python tests_host/test_edge_ai.py dataset/convertido/fallalld_neck_full_100hz.npz
```

O como **trabajo de entrenamiento en ModelArts** (así el entrenamiento también corre en Huawei Cloud):

1. `python nube/make_packages.py` arma `nube/dist/modelarts_entrenamiento/`: subir esa carpeta a
   OBS como código.
2. Subir a otra carpeta de OBS `fallalld_neck_full_100hz.npz` (y `propio_100hz.npz` si hay).
3. Crear el trabajo: algoritmo personalizado con **imagen predefinida de MindSpore** (CPU),
   archivo de arranque `entrenamiento/train_cnn_mindspore.py`, entrada `data_url` = la carpeta de
   los datos, salida `train_url` = una carpeta para el resultado. Ahí quedan `cnn.json`,
   `cnn.mindir` y `report_cnn.json` con la validación.
4. Bajar `cnn.json` a `nube/nicecatch/` y volver a armar los paquetes.

El script usa APIs de MindSpore 2.x. Si la imagen no trae scikit-learn, se saltea la
comparación con los árboles y la red se entrena igual.

## 1. Probar sin nube (para la demo, hoy)

Con el Master conectado por USB:

```
pip install -r nube/puente/requirements.txt
python nube/puente/serial_bridge.py --port COM5 --local
```

Cada vez que el collar detecta un impacto, imprime la decisión. Si además definís
`TELEGRAM_BOT_TOKEN` y los contactos (ver "SOS y escalamiento"), la alerta llega al celular.
Ojo: el puerto serie lo usa el puente **o** la webapp, no los dos a la vez.

## SOS y escalamiento

**SOS:** mantener apretado el botón del collar 3 s. Es alerta siempre (no pasa por el
modelo), funciona aunque la detección esté en pausa y el LED queda en alerta hasta que se
resetea. El collar lo manda 3 veces con el mismo `ts_ms`; el puente y FunctionGraph cuentan uno.

**Escalamiento** (`nicecatch/escalation.py`): cada alerta (caída, caída sin verificar o SOS)
abre un incidente.

1. Aviso al primer contacto con dos botones: **Lo atiendo** y **Resuelto**.
2. Si nadie toca "Lo atiendo" en `ESCALATE_AFTER_S` (120 s), aviso al siguiente, y así.
3. Si el último tampoco responde: "nadie confirmó" a todos.
4. "Lo atiendo" frena el escalamiento y avisa a los demás quién va. "Resuelto" cierra el
   incidente y, en el puente, le manda `{"cmd":"reset_alert"}` al Master (apaga la alerta
   del collar).

Solo cuentan los botones que vienen de los chats de la lista.

```
# PowerShell
$env:TELEGRAM_BOT_TOKEN="123:ABC"
$env:NICECATCH_CONTACTS='[{"name":"Hija","chat_id":"111"},{"name":"Vecino","chat_id":"222"}]'
python nube/puente/serial_bridge.py --port COM5 --local --escalate-after 60 --state incidentes.json
```

En modo `--local` el puente lee los botones con `getUpdates` (no tiene que haber webhook
configurado en el bot). Con `--iotda` y la nube andando, el escalamiento lo hace FunctionGraph.

## Agente para cuidadores y servidor MCP

Los contactos le escriben al mismo bot de Telegram que manda las alertas («¿cómo estuvo esta
semana?», «¿por qué sonó ayer?», «pausá la detección que se va a bañar») y contesta un agente
con un modelo de lenguaje de Huawei Cloud (ModelArts Studio / MaaS, API compatible con OpenAI).

- **Historial** (`nicecatch/history.py`): cada evento del collar, SOS, cambio de estado,
  corte de enlace y decisión del modelo. Sin la señal cruda.
- **Herramientas** (`nicecatch/tools.py`): `listar_nodos`, `eventos_recientes`,
  `detalle_evento`, `incidentes`, `reporte_incidente`, `resumen`, `reconocer_alerta`,
  `cerrar_alerta`, `pausar_nodo`, `activar_nodo`. Los números y horarios los calculan ellas;
  el modelo de lenguaje solo redacta.
- **Agente** (`nicecatch/agent.py`): usa esas herramientas. Lo que impone el código, no solo
  el prompt:
  - el agente nunca decide si se manda una alerta (ese camino no pasa por él);
  - quien atiende o cierra una alerta es siempre el contacto que escribe;
  - pausar la detección exige que el cuidador confirme en un mensaje aparte;
  - solo contesta a los chats de la lista de contactos.
- **Día a día** (idea de Flor): el agente también carga **recordatorios** de turnos médicos y
  medicación (`nicecatch/reminders.py`) y responde el **clima** (`nicecatch/weather.py`,
  Open-Meteo, gratis y sin clave). Herramientas `crear_recordatorio`, `listar_recordatorios`,
  `borrar_recordatorio` y `clima`. El mismo temporizador de cada minuto los manda a todos los
  contactos: un turno avisa el día anterior y 2 h antes; la medicación, a la hora (puede repetirse
  todos los días). Con `NICECATCH_RESUMEN_HORA=8`, a las 8 llega un resumen con los recordatorios
  de hoy, el clima y el movimiento y la noche de ayer. **La titular lo ajusta desde Telegram**
  (`/ajustes`, por chat privado): cambia la hora, lo apaga o elige qué partes trae (recordatorios,
  clima, movimiento, noche), con botones o con órdenes como `/ajustes hora 9` o
  `/ajustes sin clima` (`nicecatch/ajustes.py`, se guarda en `nicecatch/config/resumen.json` de
  OBS; la variable queda como valor por defecto). Nadie más puede cambiarlo y apagarlo no toca
  las alertas. Los recordatorios repiten lo que cargó la familia: el agente no sugiere dosis
  ni horarios. Viven en su propio objeto de OBS (`nicecatch/reminders.json`) y un error ahí nunca
  frena el escalamiento de una alerta.
- **Aviso de desconexión** (`nicecatch/conexion.py`): si el collar deja de conectarse con el receptor
  (el receptor manda `link` con `paired:false`) o el receptor queda sin conexión (regla de IoTDA de
  «estado del dispositivo» hacia FunctionGraph), después de `NICECATCH_DESCONEXION_MIN` minutos (30 el
  collar, 10 el receptor) se avisa una vez a quienes reciben alertas, y otra vez cuando vuelve. El
  hardware no mide la batería: el aviso dice que *puede* haberse quedado sin batería. No es una alerta de
  caída: no escala ni lleva botones.
- **Sin LLM** andan `/estado`, `/alertas`, `/resumen`, `/recordatorios`, `/clima`, `/ajustes` y
  `/recordar AAAA-MM-DD HH:MM texto` (para la demo o si no hay créditos).
- **Servidor MCP** (`mcp_server/server.py`): las mismas 14 herramientas para Nexent, la
  plataforma de agentes de Huawei Cloud o cualquier cliente MCP. Lee el historial y los
  incidentes del puente; los pedidos al collar quedan en una cola que el puente le manda al
  Master.

En la PC, con el Master conectado:

```
# PowerShell
$env:TELEGRAM_BOT_TOKEN="123:ABC"
$env:NICECATCH_CONTACTS='[{"name":"Hija","chat_id":"111"},{"name":"Vecino","chat_id":"222"}]'
$env:MAAS_API_KEY="<API key de MaaS>"          # opcional: sin esto solo andan los comandos
$env:NICECATCH_PERSONA="mi mamá, Ana"
python nube/puente/serial_bridge.py --port COM5 --local --state incidentes.json `
    --history historial.jsonl --commands comandos.json
```

Servidor MCP (otra consola, mismas variables):

```
pip install -r nube/mcp_server/requirements.txt
$env:NICECATCH_HISTORY="historial.jsonl"; $env:NICECATCH_STATE="incidentes.json"; $env:NICECATCH_COMMANDS="comandos.json"
python nube/mcp_server/server.py --http --port 8765     # http://127.0.0.1:8765/mcp
```

LLM: `MAAS_BASE_URL` (por defecto `https://api-ap-southeast-1.modelarts-maas.com/openai/v1`,
CN-Hong Kong) y `MAAS_MODEL` (por defecto `deepseek-v3.2`). La API key se crea en la consola de
MaaS y hay que activar el modelo en "servicios predefinidos". Cualquier endpoint compatible con
OpenAI y con *function calling* sirve.

## 2. IoTDA

1. En la consola de IoTDA: crear un **producto** con protocolo MQTT.
2. Registrar un **dispositivo** (por ejemplo `nicecatch-master-001`) con autenticación por
   secreto. Guardar el device ID y el secreto.
3. En la página de la instancia, copiar la dirección de acceso **MQTTS** (puerto 8883) y bajar
   el certificado CA.
4. Correr el puente:

```
python nube/puente/serial_bridge.py --port COM5 --iotda \
    --host <dirección MQTTS> --device-id <device ID> --secret <secreto> --ca <certificado.pem>
```

El puente publica cada mensaje del Master en `$oc/devices/{device_id}/sys/messages/up`, en el
formato de sistema de IoTDA: `{"name": "window", "content": {...}}`. Si se corta la conexión y
el collar confirma una caída, avisa igual desde la PC.

## 3. FunctionGraph

1. `python nube/make_packages.py` → `nube/dist/functiongraph.zip`.
2. Crear una función Python 3, subir el zip y poner como handler `index.handler`.
3. Necesita **numpy**: si el runtime no lo trae, agregalo como dependencia de la función.
4. Variables de entorno: `TELEGRAM_BOT_TOKEN`, `NICECATCH_CONTACTS` (o `TELEGRAM_CHAT_ID` para
   uno solo), `ESCALATE_AFTER_S`, `OBS_BUCKET` + `OBS_SERVER` (estado de los incidentes) y,
   si se usa ModelArts, `MODELARTS_URL` (ver el paso 4).
5. En IoTDA, crear una **regla de reenvío**: fuente "mensaje de dispositivo reportado",
   destino esta función. También se puede crear un disparador IoTDA desde FunctionGraph.
6. **Disparador de temporizador** cada 1 minuto: escala las alertas que nadie atendió.
   Para el agente: `MAAS_API_KEY`, `NICECATCH_PERSONA` y tiempo de espera de la función en 30 s
   (el LLM puede tardar). El historial va a OBS (`OBS_HISTORY_PREFIX`, por defecto
   `nicecatch/history`).
7. **Disparador APIG** (POST, sin autenticación de APIG) para los botones de Telegram, y
   apuntar el bot ahí con un secreto:
   `https://api.telegram.org/bot<token>/setWebhook?url=<URL de APIG>&secret_token=<secreto>`
   y en la función `TELEGRAM_WEBHOOK_SECRET=<secreto>`. Sin el secreto correcto responde 403.
8. Darle a la agencia de la función permiso de lectura/escritura en el bucket de OBS. El
   estado se guarda en `OBS_KEY` (por defecto `nicecatch/incidents.json`). Necesita el paquete
   `esdk-obs-python` como dependencia. Sin `OBS_BUCKET` usa `/tmp`, que solo sirve para probar:
   cada instancia tiene el suyo.

Si falla ModelArts, la función usa el modelo que trae adentro.

## 4. ModelArts (servicio en tiempo real)

Es la pieza que muestra el uso de la plataforma de IA de Huawei.

1. Subir la carpeta `nube/dist/modelarts/model/` a un bucket de OBS.
2. En ModelArts, crear un modelo (aplicación de IA) importándolo desde esa carpeta de OBS.
   Usa motor Scikit_Learn y `customize_service.py`. Si el runtime `python3.6` de
   `config.json` no está disponible en la región, elegí el runtime de Scikit_Learn que ofrezca
   la consola (Python 3.7 o más): el código solo necesita numpy. Corre los dos modelos (árboles
   y red); con la variable `NICECATCH_MODEL` del servicio se elige cuál decide.
3. Desplegarlo como **servicio en tiempo real** (CPU alcanza) y copiar la URL de la API.
4. En FunctionGraph: `MODELARTS_URL=<URL>`. Para autenticarse, la función usa el token de su
   agencia (darle permiso de ModelArts) o `MODELARTS_TOKEN`.

Pedido al servicio: `{"window": {<línea "window" del Master>}}`. Respuesta:
`{"probability": 0.97, "threshold": 0.5, "decision": {...}}`.

## 5. Telegram

Crear un bot con @BotFather (te da el token), escribirle un mensaje desde el celular de cada
contacto y sacar los chat ID de `https://api.telegram.org/bot<token>/getUpdates` (con el
webhook puesto, `getUpdates` no anda: sacarlo con `deleteWebhook` para esto).

## Pruebas

```
python nube/tests/test_nube.py
python nube/tests/test_escalation.py
python nube/tests/test_agente.py
python nube/tests/test_red.py
python nube/tests/test_politica.py
```

`test_agente.py` arma una semana simulada (impactos descartados, una caída atendida, un SOS
que escaló al segundo contacto, un corte de enlace) y prueba las herramientas, el agente con un
LLM falso que sigue un guion (incluido intentar pausar sin confirmación o atender en nombre de
otro), el cliente contra un servidor con formato OpenAI, el puente, FunctionGraph y el servidor
MCP real por stdio (si está instalado `mcp`).

`test_escalation.py` no necesita el dataset: prueba el SOS repetido, el escalamiento por
tiempo, "nadie confirmó", los botones (incluidos chats ajenos), el estado en archivo, el
`reset_alert` del puente y FunctionGraph (SOS por IoTDA, temporizador y webhook con secreto).

Genera ventanas con el código C real del collar y del Master, y prueba:
- el puente en modo local;
- FunctionGraph con un evento como el de IoTDA;
- ModelArts, incluido qué pasa si no responde;
- la publicación MQTT contra un broker local;
- el respaldo sin conexión.

Último resultado: 16 de 16, 9 de 9, 58 de 58, 44 de 44, 10 de 10 y 74 de 74 (despliegue).

## Pendiente

- **"Resuelto" desde la nube no apaga el collar.** Habría que mandarle un comando al Master
  por IoTDA (mensaje hacia el dispositivo) y que el puente lo pase por USB. Hoy lo hace solo
  el puente en modo `--local`.
- **`ObsStore` y `ObsHistory` sin probar** contra OBS real (las pruebas usan archivos).
- **MQTT directo desde el Master.** Hoy el puente corre en una PC (o una Raspberry). Pasarlo al
  Master requiere conectarlo al WiFi de la casa, y eso cambia el canal de ESP-NOW: primero hay
  que resolver el descubrimiento de canal.
- **Reentrenar con tomas propias** y repetir la validación.
- **Agente con un LLM real**: probado con un LLM falso y un servidor con formato OpenAI; falta
  una API key de MaaS para probarlo de verdad y ajustar el prompt con preguntas reales.
- **Nexent**: conectar el servidor MCP (HTTP) y armar ahí el agente, si el equipo elige esa
  plataforma.
- **Memoria del agente en FunctionGraph**: cada mensaje es una invocación nueva, así que no
  recuerda la charla anterior (en el puente sí).

## Despliegue en Huawei Cloud

`nube/despliegue/` tiene todo para desplegar en una tarde: `desplegar.py` crea o actualiza OBS, LTS,
FunctionGraph (función, dependencia del SDK de OBS, temporizador y, opcional, APIG), IoTDA (producto,
dispositivo, regla de reenvío) y ModelArts (trabajo de entrenamiento MindSpore y servicio opcional) con el
SDK oficial; `--dry-run` muestra cada llamada sin credenciales. Las credenciales van solo por variables de
entorno. Región recomendada: LA-Sao Paulo1 (`sa-brazil-1`) para IoT y CN-Hong Kong solo para MaaS. Sin
APIG (que se cobra por hora), `TELEGRAM_POLLING=1` hace que el temporizador lea los botones de Telegram.
Guía paso a paso, prueba de humo, control de costos y evidencias para el jurado en
`nube/despliegue/GUIA_DESPLIEGUE.md`. Pruebas: `python nube/tests/test_despliegue.py`.

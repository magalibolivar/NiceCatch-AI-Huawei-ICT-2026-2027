# Guía de despliegue de NiceCatch en Huawei Cloud

Todo lo necesario para dejar NiceCatch andando en Huawei Cloud en una tarde, con la cuenta
del equipo (chica y barata) hasta que lleguen los créditos de la etapa regional.

```
Collar --ESP-NOW--> Master --USB--> puente (PC)  --MQTT/TLS--> IoTDA --regla de reenvío--> FunctionGraph
                      \--------------WiFi (Master con MQTT)------^                            |   |   |
                                                                       OBS (incidentes, historial) |   |
                                                                       LTS (log de cada decisión)  |   |
                                    Telegram <---------------------------------------------------+   |
                                    (webhook por APIG, opcional)        MaaS (LLM del agente) <--------+
                                    ModelArts: trabajo de entrenamiento (MindSpore) y, opcional, servicio en tiempo real
```

| Archivo | Qué es |
| --- | --- |
| `desplegar.py` | Crea o actualiza todo con el SDK oficial de Python. `--dry-run` muestra cada llamada sin credenciales. |
| `build_dependencias.py` | Arma el zip de la dependencia de FunctionGraph con el SDK de OBS para Python 3.10. |
| `config/despliegue.json` | Región, bucket, rutas en OBS, nombres. |
| `config/iotda_producto.json` | Modelo de producto de IoTDA (propiedades y comandos del Master). |
| `config/iotda_dispositivo.json` | Registro del dispositivo (el secreto sale de una variable de entorno). |
| `config/iotda_reglas.json` | Regla de reenvío: mensajes de dispositivo → FunctionGraph (y, opcional, → OBS). |
| `config/iotda_mensajes.json` | Catálogo de lo que sube y baja por IoTDA, igual al firmware y al puente. |
| `config/functiongraph.json` | Función: runtime, memoria, timeout, handler, variables de entorno (sin valores), disparadores, agencia. |
| `config/modelarts_entrenamiento.json` | Trabajo de entrenamiento (imagen predefinida de MindSpore, rutas de OBS, hiperparámetros). |
| `config/modelarts_servicio.json` | Modelo y servicio en tiempo real de ModelArts (opcional). |
| `smoke/` | Mensajes simulados del Master y `publicar_iotda.py` para la prueba de humo sin collar. |
| `eventos_prueba/` | Eventos como los recibe la función (IoTDA, temporizador, APIG), para el botón «Probar» de la consola. |
| `requirements.txt` | SDK de Huawei Cloud y de OBS (solo para desplegar de verdad). |

Las pruebas están en `nube/tests/test_despliegue.py` (no necesitan cuenta ni red).

---

## 1. Región

**Elegimos LA-Sao Paulo1 (`sa-brazil-1`) para todo el camino de IoT** (IoTDA, FunctionGraph,
OBS, LTS y, si se usa, APIG), y **CN-Hong Kong (`ap-southeast-1`) solo para el LLM** (MaaS).

Por qué:

- **IoTDA**: el servicio figura en CN-Hong Kong, AP-Singapore, AP-Jakarta, AP-Bangkok,
  LA-Santiago, LA-Mexico City2, LA-Sao Paulo1, ME-Riyadh y AF-Johannesburg
  ([FAQ de regiones de IoTDA](https://support.huaweicloud.com/intl/en-us/iothub_faq/iot_faq_00006.html)),
  pero las **instancias estándar** (las únicas pay-per-use, con la unidad gratuita) se listan solo en
  AP-Bangkok, AP-Singapore, AF-Johannesburg, **LA-Sao Paulo1** y CN-Hong Kong
  ([Instancias de IoTDA](https://support.huaweicloud.com/intl/en-us/usermanual-iothub/iot_01_0078.html)).
  LA-Santiago aparece en la primera lista y no en la segunda: puede funcionar, pero no está confirmado.
- **FunctionGraph**: IoTDA **no invoca funciones de otra región**
  ([Data Forwarding](https://support.huaweicloud.com/intl/en-us/usermanual-iothub/iot_01_0024.html)),
  así que la función va en la misma región que IoTDA. FunctionGraph tiene precios publicados para
  LA-Sao Paulo1 ([aviso de precios, 2025](https://www.huaweicloud.com/intl/en-us/notice/20250701114952430.html)).
- **Latencia y datos**: São Paulo está mucho más cerca de Buenos Aires que Hong Kong, y los datos
  de salud de los usuarios quedan en Latinoamérica (buen argumento para el jurado).
- **MaaS (DeepSeek)**: la API compatible con OpenAI «solo está soportada en CN-Hong Kong», con
  `base_url` `https://api-ap-southeast-1.modelarts-maas.com/openai/v1`
  ([OpenAI-compatible APIs](https://support.huaweicloud.com/intl/en-us/model-call-maas/model-call-021.html)).
  Se llama por Internet con la API key, así que funciona desde una función en São Paulo.
- **ModelArts**: el SDK tiene endpoint en `sa-brazil-1`, `la-south-2` y `ap-southeast-1`. Lo que
  puede faltar en São Paulo es la imagen de MindSpore para CPU: `desplegar.py --entrenar` la busca
  y, si no está, avisa. En ese caso, entrenar en Hong Kong (`NICECATCH_MODELARTS_REGION=ap-southeast-1`
  con un bucket de esa región en `NICECATCH_MODELARTS_BUCKET`).
- La región **LA-Buenos Aires** existe en el sitio internacional
  ([regiones](https://support.huaweicloud.com/intl/en-us/intl_faq/en-us_topic_0115884695.html)),
  pero el SDK de Python no tiene endpoints de IoTDA, FunctionGraph ni ModelArts ahí.

**Plan B (si algo no aparece en la consola de São Paulo): todo en CN-Hong Kong.** Es la región con
más servicios (incluido MaaS); la latencia (~300 ms) no importa para un aviso por Telegram. Se
cambia con `NICECATCH_REGION=ap-southeast-1` y nada más.

| Servicio | sa-brazil-1 (São Paulo) | la-south-2 (Santiago) | ap-southeast-1 (Hong Kong) |
| --- | --- | --- | --- |
| IoTDA instancia estándar + unidad gratis | Sí (doc.) | No listada | Sí (doc.) |
| FunctionGraph | Sí | Sí (SDK) | Sí |
| OBS, LTS, APIG | Sí (SDK) | Sí (SDK) | Sí (SDK) |
| ModelArts (entrenamiento / servicio) | Endpoint sí; imagen MindSpore CPU a confirmar | Endpoint sí | Sí |
| MaaS (DeepSeek) | No | No | **Solo acá** |
| SMN (SMS, opcional) | A confirmar en la consola | A confirmar | A confirmar |

«SDK» = el SDK oficial de Python (`huaweicloudsdk*` 3.1.224) trae el endpoint de esa región;
no garantiza que la consola ofrezca todas las funciones.

---

## 2. Costos de un piloto (1 collar)

| Servicio | Gratis | Consumo esperado del piloto | Costo estimado |
| --- | --- | --- | --- |
| IoTDA | Unidad SUF: 10.000 mensajes/día, 10 TPS, 1.000 dispositivos ([especificaciones](https://support.huaweicloud.com/intl/en-us/productdesc-iothub/iot_04_0014.html)) | Por impacto: 1 ventana (~6,6 KB, cuenta como 2 mensajes de 4 KB) + 2-3 eventos. Decenas a cientos por día | 0 |
| FunctionGraph | 1.000.000 de invocaciones y 400.000 GB-s por mes ([facturación](https://support.huaweicloud.com/intl/en-us/price-functiongraph/functiongraph_00_0010.html)) | Temporizador: 43.200 invocaciones/mes × 256 MB × ~0,3 s ≈ 3.300 GB-s; más los mensajes | 0 |
| OBS | — | Pocos MB; un GET por minuto (temporizador) + escrituras del historial | Centavos |
| LTS | 500 MB/mes ([FAQ de LTS](https://support.huaweicloud.com/intl/en-us/lts_faq/lts_faq_0053.html)) | ~10 MB/mes | 0 |
| MaaS | — | Por tokens, solo cuando un cuidador le escribe al bot | Centavos |
| ModelArts entrenamiento | — | Un trabajo de CPU de 20-40 min cada vez que se reentrena | Bajo, por hora de CPU |
| ModelArts servicio en tiempo real | — | Se cobra por hora **mientras está prendido** | Prenderlo solo para la demo (se apaga solo a la hora) |
| **APIG dedicado** (webhook de Telegram) | — | Se cobra **por hora aunque no reciba nada**. Ejemplo oficial: edición Professional USD 3,46/h ([precios APIG](https://support.huaweicloud.com/intl/en-us/price-apig/apig_08_0005.html)); la Basic es más barata pero también por hora | **Lo más caro**: crearlo solo para la demo o con créditos |

Los precios exactos están en la calculadora de precios de Huawei Cloud; acá solo hay órdenes de
magnitud. El gateway compartido de APIG, que cobraba por llamada, «fue removido y solo está
disponible para usuarios existentes» ([facturación APIG](https://support.huaweicloud.com/intl/en-us/price-apig/apig_08_0003.html)),
y las funciones HTTP de FunctionGraph también necesitan APIG
([HTTP Functions](https://support.huaweicloud.com/intl/en-us/ally-visitor-1-usermanual-functiongraph/functiongraph_01_0203_0.html)).

---

## 3. Antes de empezar (una vez)

1. **Cuenta** en el sitio internacional (huaweicloud.com/intl) con medio de pago y verificación.
2. **Usuario IAM** para desplegar (no usar la cuenta raíz): IAM > Usuarios > Crear, acceso
   programático. Bajar la **AK/SK** (se ve una sola vez). Copiar el **project ID** de
   `sa-brazil-1` en *Mis credenciales > Proyectos*.
3. **Bot de Telegram** con @BotFather (token) y los `chat_id` de los contactos (ver
   `nube/README.md`, sección Telegram).
4. **API key de MaaS** (sección 6).
5. En la PC: Python 3.10+ y `pip install -r nube/despliegue/requirements.txt`.

**Nunca** guardes AK/SK, tokens o secretos en el repo: van en variables de entorno de tu consola.

---

## 4. Paso a paso

### 4.1 Armar los paquetes

```
python nube/make_packages.py                 # dist/functiongraph.zip, dist/modelarts/model, dist/modelarts_entrenamiento
python nube/despliegue/build_dependencias.py # dist/dependencias/esdk-obs-python310.zip (SDK de OBS para Python 3.10)
python nube/despliegue/smoke/generar_mensajes.py   # (ya están generados; solo si cambiás algo)
```

numpy no se empaqueta: viene con el runtime Python3.10 de FunctionGraph (1.24.2)
([dependencias](https://support.huaweicloud.com/intl/en-us/usermanual-functiongraph/functiongraph_01_0502.html)).
El SDK de OBS sí (`from obs import ObsClient`). El zip se arma con ruedas para Linux x86_64 /
CPython 3.10; ya lo probamos importando `obs` en un Python 3.10 limpio.

### 4.2 Variables de entorno

PowerShell (bash: `export NOMBRE=valor`):

```
$env:HUAWEICLOUD_SDK_AK="<AK>"; $env:HUAWEICLOUD_SDK_SK="<SK>"; $env:HUAWEICLOUD_SDK_PROJECT_ID="<project id de sa-brazil-1>"
$env:NICECATCH_REGION="sa-brazil-1"
$env:NICECATCH_OBS_BUCKET="nicecatch-<algo-único>"
$env:IOTDA_INSTANCE_ID="<id de la instancia>"; $env:IOTDA_ENDPOINT="<xxxx>.st1.iotda-app.sa-brazil-1.myhuaweicloud.com"
$env:IOTDA_DEVICE_SECRET="<secreto de 8+ caracteres>"
$env:TELEGRAM_BOT_TOKEN="<token>"
$env:NICECATCH_CONTACTS='[{"name":"Hija","chat_id":"111"},{"name":"Vecino","chat_id":"222"}]'
$env:MAAS_API_KEY="<api key>"          # opcional
$env:NICECATCH_PERSONA="mi mamá, Ana"  # opcional
```

Todas las variables de la función, con su descripción, están en `config/functiongraph.json`.
`desplegar.py` copia a la función las que estén definidas: las secretas (`TELEGRAM_BOT_TOKEN`,
`TELEGRAM_WEBHOOK_SECRET`, `MAAS_API_KEY`, `MODELARTS_TOKEN`) como variables **cifradas**.
`OBS_BUCKET` y `OBS_SERVER` las completa solo.

### 4.3 Ver el plan

```
python nube/despliegue/desplegar.py --dry-run            # camino principal
python nube/despliegue/desplegar.py --dry-run --todo -v  # todo, con los cuerpos de cada llamada (sin secretos)
```

### 4.4 Lo que se hace a mano en la consola (el script no lo crea)

1. **Instancia de IoTDA**: consola de IoTDA (región LA-Sao Paulo1) > *Instances* > *Buy Instance* >
   **Standard** > especificación con la **unidad gratuita** (SUF) > *Buy*. Una instancia estándar por
   región y usuario. En *Overview > Access Details* copiar:
   - acceso de **aplicaciones** HTTPS → `IOTDA_ENDPOINT` (lo usa el script);
   - acceso de **dispositivos** MQTTS (puerto 8883) → `IOTDA_HOST` (lo usan el puente y el Master),
     y bajar el certificado CA.
2. **Agencia de FunctionGraph**: IAM > *Agencies* > *Create* > tipo *Cloud service* > **FunctionGraph**,
   nombre `nicecatch-functiongraph`, permisos **OBS OperateAccess** (mejor una política propia
   limitada al bucket) y, si se usa ModelArts desde la función, **ModelArts CommonOperations**.
   La función usa sus credenciales temporales para OBS: no hay AK/SK fijas en la función.
3. **Autorizar a IoTDA** a invocar FunctionGraph: la primera vez que se crea una regla con destino
   FunctionGraph la consola pide la autorización de acceso al servicio; aceptarla. Si el script falla
   en «reenviar a functiongraph» por permisos, crear esa acción una vez desde la consola.
4. **APIG** (solo si se usa el webhook, ver sección 5): *API Gateway > Gateways > Buy Gateway*
   (edición Basic, acceso público), crear un **grupo de APIs** y anotar `APIG_INSTANCE_ID`,
   `APIG_GROUP_ID` y el id del entorno RELEASE (`APIG_ENV_ID`).

### 4.5 Desplegar

```
python nube/despliegue/desplegar.py
```

Hace, en orden (y si algo ya existe lo reutiliza o actualiza):

1. **OBS**: crea el bucket (privado) y sube `functiongraph.zip` y la dependencia.
2. **LTS**: grupo `nicecatch`, flujo `functiongraph-decisiones` (7 días).
3. **FunctionGraph**: versión de la dependencia `nicecatch-esdk-obs`; función `nicecatch`
   (Python3.10, `index.handler`, 256 MB, **60 s**, código desde OBS, agencia, variables, logs a LTS);
   **máximo 1 instancia**; disparador **temporizador** cada 1 minuto.
4. **IoTDA**: producto `NiceCatch Master` (modelo de `config/iotda_producto.json`), dispositivo
   `nicecatch-master-001` con secreto, regla `nicecatch-mensajes-a-functiongraph`
   (fuente: mensajes de dispositivo) con acción FunctionGraph, y la activa.
5. **Telegram**: imprime cómo apuntar el webhook (no llama a Telegram).

Opcionales: `--con-apig` (disparador APIG), `--archivar-obs` (IoTDA también guarda cada mensaje
crudo en `iotda/archivo/` para reentrenar con tomas propias; cuenta como un reenvío más),
`--entrenar`, `--servicio-modelarts`. Para actualizar solo el código: `make_packages.py` y
`desplegar.py --solo obs,functiongraph`.

**Por qué máximo 1 instancia**: el estado de los incidentes (`incidents.json`) y el historial están
en OBS sin bloqueo. El collar manda el SOS 3 veces seguidas: con varias instancias en paralelo
podrían abrirse dos incidentes o perderse una actualización. Con una sola, las invocaciones se
encolan. El costo: si el agente tarda (LLM), un mensaje de IoTDA espera unos segundos.

### 4.6 Lo mismo por consola (si el script falla o para entenderlo)

> Probado el 08/12/2026 en LA-Sao Paulo1:
> - **La dependencia es opcional.** El runtime Python 3.10 de FunctionGraph ya trae el cliente de OBS
>   (`from obs import ObsClient` funciona sin agregar nada). Alcanza con subir `functiongraph.zip`.
> - **Credenciales de la agencia:** `index.py` usa `getSecurityAccessKey` / `getSecuritySecretKey` junto
>   con `getSecurityToken`. Con `getAccessKey` / `getSecretKey` (los métodos viejos), OBS responde
>   `403 The security token is invalid`.
> - Sin APIG, poner `TELEGRAM_POLLING=1`: el temporizador lee los botones y los mensajes del bot.

- **OBS**: *Object Storage Service > Create Bucket* (región sa-brazil-1, privado, estándar). Subir
  `nube/dist/functiongraph.zip` a `despliegue/` y el zip de la dependencia a `despliegue/dependencias/`.
- **FunctionGraph**:
  1. *Dependencies > Create*: nombre `nicecatch-esdk-obs`, runtime Python 3.10, subir el zip.
  2. *Functions > Create Function* > *Create from scratch*: `nicecatch`, Python 3.10, agencia
     `nicecatch-functiongraph`.
  3. *Code > Upload > Upload from OBS* con la URL del zip; handler `index.handler`;
     *Add Dependency* > `nicecatch-esdk-obs`.
  4. *Configuration > Basic Settings*: memoria 256 MB, timeout 60 s. *Concurrency*: máximo 1
     instancia. *Environment Variables*: las de `config/functiongraph.json`, marcando
     **Encrypted** las secretas. *Logs*: grupo/flujo de LTS (o el automático `functiongraph`).
  5. *Triggers > Create Trigger > Timer*: `nicecatch-escalar`, Rate, 1 minuto, evento `escalar`.
  6. *Test*: crear un evento de prueba pegando `eventos_prueba/iotda_fall_confirmed.json` y probar
     ([cómo probar con IoTDA](https://support.huaweicloud.com/intl/en-us/bestpractice-functiongraph/functiongraph_05_1047.html)).
- **IoTDA**:
  1. *Products > Create Product*: nombre `NiceCatch Master`, protocolo **MQTT**, formato **JSON**.
     En *Model Definition > Custom Model*: servicio `NiceCatch` con las propiedades y los comandos
     de `config/iotda_producto.json` (`reset_alert`; `set_active` y `set_debug_mode` con `value` booleano).
  2. *Devices > All Devices > Register Device*: producto anterior, node ID y device ID
     `nicecatch-master-001`, autenticación por **secreto**.
  3. *Rules > Data Forwarding > Create Rule*: fuente **Device message**, evento *Report*
     → *Set Forwarding Target* > **FunctionGraph** > función `nicecatch` → **Enable Rule**.
- **LTS**: no hace falta nada: FunctionGraph crea solo un grupo que empieza con `functiongraph`
  y un flujo por función ([logs de funciones](https://support.huaweicloud.com/intl/en-us/usermanual-functiongraph/functiongraph_01_1834.html)).

### 4.7 Conectar el Master

Con el puente en la PC:

```
$env:IOTDA_HOST="<xxxx>.st1.iotda-device.sa-brazil-1.myhuaweicloud.com"
$env:IOTDA_DEVICE_ID="nicecatch-master-001"; $env:IOTDA_SECRET="<el mismo IOTDA_DEVICE_SECRET>"
python nube/puente/serial_bridge.py --port COM5 --iotda --ca <certificado.pem>
```

Con el Master por WiFi, cargar los mismos datos por USB con el comando `set_config` (claves
`iotda_host`, `device_id`, `device_secret`, `wifi_ssid`, `wifi_pass`; ver la documentación de
`master/`). El formato del mensaje es el mismo que el del puente.

---

## 5. Telegram: botones y agente

Los botones «Lo atiendo» / «Resuelto» y los mensajes al agente llegan por **webhook**. Telegram
necesita una URL HTTPS pública, y en FunctionGraph eso es un **disparador APIG con gateway
dedicado** ([APIG trigger](https://support.huaweicloud.com/intl/en-us/usermanual-functiongraph/functiongraph_01_0204.html)),
que se cobra por hora (sección 2).

**Con APIG** (demo o con créditos):

```
$env:TELEGRAM_WEBHOOK_SECRET="<texto largo al azar>"
$env:APIG_INSTANCE_ID="..."; $env:APIG_GROUP_ID="..."; $env:APIG_ENV_ID="..."
python nube/despliegue/desplegar.py --solo functiongraph --con-apig
# copiar la URL del API (consola de APIG o pestaña Triggers de la función) y:
curl "https://api.telegram.org/bot<TOKEN>/setWebhook?url=<URL>&secret_token=<TELEGRAM_WEBHOOK_SECRET>"
```

El disparador es POST, sin autenticación de APIG (la valida la función con el `secret_token`:
sin él responde 403), timeout 60 s. Después de la demo: `deleteWebhook` y **borrar el gateway**.

**Sin APIG** (lo barato, hasta que haya créditos): las alertas salen igual y escalan solas (el
temporizador), pero **los botones no llegan a la nube**, así que el escalamiento sigue hasta el
último contacto aunque alguien toque «Lo atiendo». Para la demo diaria se puede usar el puente en
modo `--local`, que lee los botones con `getUpdates`. Hay un cambio propuesto (leer `getUpdates`
desde el temporizador) que resuelve esto sin APIG: ver «Pendiente».

---

## 6. MaaS (LLM del agente)

1. Consola de **ModelArts Studio (MaaS)**, región **CN-Hong Kong**.
2. *Model Square / Real-Time Inference*: activar el servicio predefinido del modelo.
3. *API Keys > Create API Key*: se ve una sola vez y tarda unos minutos en activarse
   ([guía](https://support.huaweicloud.com/intl/en-us/usermanual-maas-modelarts/maas-modelarts-0011.html)).
4. `MAAS_API_KEY=<key>` (cifrada en la función). `MAAS_BASE_URL` ya apunta a
   `https://api-ap-southeast-1.modelarts-maas.com/openai/v1`.
5. **Ojo con el nombre del modelo**: el código usa por defecto `deepseek-v3.2`, pero la lista
   actual de la documentación muestra `deepseek-v4.1-flash`, `deepseek-v4.1-flash-1017`, `glm-5.3`
   y `glm-5.2` ([modelos](https://support.huaweicloud.com/intl/en-us/model-call-maas/model-call-022.html)).
   Mirá qué ofrece la consola y poné `MAAS_MODEL` con ese valor. Probar con `/resumen` y con una
   pregunta libre al bot.

Se cobra por tokens. Sin API key, el bot igual contesta `/estado`, `/alertas` y `/resumen`.

---

## 7. LTS: ver las decisiones

Cada invocación imprime una línea JSON con la decisión (`action`, `probability`, `incident`,
`latency_ms`, `model_source`…), que queda en el flujo `functiongraph-decisiones`. En LTS >
*Log Search*, buscar por ejemplo:

- `alert_collar_live` / `alert_collar_ai_live`: caídas confirmadas por el collar;
- `"action": "alert_ai"`: caídas que solo vio la IA de la nube;
- `"trigger": "timer"` con `escalations` no vacío: escalamientos;
- `ModelArts no respondió`: la función usó el modelo local.

---

## 8. ModelArts

### Entrenamiento (para mostrar MindSpore en Huawei Cloud)

```
python nube/despliegue/desplegar.py --entrenar --solo obs,entrenamiento
```

Sube el código (`dist/modelarts_entrenamiento/`) a `entrenamiento/codigo/` y el dataset a
`entrenamiento/datos/`, elige la imagen predefinida de **MindSpore** para CPU y el flavor de CPU más
chico del pool público, y crea el trabajo con archivo de arranque
`entrenamiento/train_cnn_mindspore.py`, entrada `data_url` y salida `train_url`
([trabajos de entrenamiento](https://support.huaweicloud.com/intl/en-us/develop-modelarts/develop-modelarts-0022.html)).
Por consola: *ModelArts > Model Training > Training Jobs > Create*: *Custom algorithm*, *Preset
image* MindSpore, *Code directory* `obs://<bucket>/entrenamiento/codigo/`, *Boot file*
`.../entrenamiento/train_cnn_mindspore.py`, entrada `data_url`, salida `train_url`, hiperparámetro
`epochs=30`, pool público CPU. Resultado en `entrenamiento/salida/<fecha>/`: `cnn.json`,
`cnn.mindir`, `report_cnn.json`. Copiar `cnn.json` a `nube/nicecatch/` y redesplegar.

### Servicio en tiempo real (opcional)

**En producción no hace falta**: el mismo modelo corre dentro de FunctionGraph (numpy) y la red
corre en el collar. Sirve para mostrar ModelArts Inference en la demo.

```
python nube/despliegue/desplegar.py --servicio-modelarts --solo obs,servicio
```

Importa `dist/modelarts/model/` como modelo y lo despliega en CPU con **apagado automático a la
hora** ([servicio en tiempo real](https://support.huaweicloud.com/intl/en-us/usermanual-standard-modelarts/inference-modelarts-0018.html)).
Copiar la URL de la API (pestaña *Usage Guides*) en `MODELARTS_URL` de la función, en la misma
región, para que use el token de su agencia.

**Motor**: `nube/modelarts/config.json` usa el motor PyTorch con Python 3.7
(`pytorch_1.8.0-cuda_10.2-py_3.7-ubuntu_18.04-x86_64`) solo como entorno: el modelo es
`nicecatch` con numpy. Antes pedía `Scikit_Learn` con `python3.6`, que ModelArts marca como
«unavailable soon» ([motores](https://support.huaweicloud.com/intl/en-us/usermanual-standard-modelarts/inference-modelarts-0003.html))
y donde `nicecatch` no importa. Verificar en la consola que ese runtime exista en la región; si
no, elegir otro motor con Python 3.7 o más.

---

## 9. Prueba de humo (checklist)

Sin collar, desde la PC, con las variables del puente (`IOTDA_HOST`, `IOTDA_DEVICE_ID`,
`IOTDA_SECRET`, `IOTDA_CA`):

- [ ] `python nube/tests/test_despliegue.py` da `RESULTADO: OK`.
- [ ] En FunctionGraph, *Test* con `eventos_prueba/iotda_fall_confirmed.json`: responde
      `"action": "alert_collar_live"` y llega la alerta con botones al primer contacto.
- [ ] *Test* con `eventos_prueba/timer.json`: `"trigger": "timer"`.
- [ ] `python nube/despliegue/smoke/publicar_iotda.py nube/despliegue/smoke/caida_simulada.jsonl`
      → `6/6 mensajes publicados`.
- [ ] En IoTDA, el dispositivo figura **online** y en *Message Trace* se ven los mensajes.
- [ ] En Telegram llega «Posible caída: el collar la confirmó» y, unos segundos después, la nota
      de la IA («la IA coincide»).
- [ ] Sin tocar nada, a los `ESCALATE_AFTER_S` (120 s) avisa al segundo contacto (temporizador).
- [ ] Con APIG: «Lo atiendo» frena el escalamiento y avisa a los demás; «Resuelto» cierra.
- [ ] `smoke/caida_solo_ia.jsonl`: alerta «la detectó la IA» (el collar la había descartado).
- [ ] `smoke/sos.jsonl` (3 envíos iguales): **una** alerta SOS.
- [ ] En OBS aparecen `nicecatch/incidents.json` y `nicecatch/history/<fecha>/`.
- [ ] En LTS se ven las líneas de decisión.
- [ ] Con `MAAS_API_KEY`: preguntarle al bot «¿qué pasó hoy?» y que conteste con la caída simulada.
- [ ] `/recordar <hoy> <en 3 minutos> prueba`: a esa hora llega «🔔 Recordatorio» a todos los
      contactos y en OBS aparece `nicecatch/reminders.json`.
- [ ] `/clima`: contesta con la temperatura y la humedad de `NICECATCH_UBICACION` (confirma que la
      función sale a api.open-meteo.com).

---

## 10. Control de costos

- **Presupuesto con alerta** antes de desplegar: *Cost Center > Budgets > Create Budget* > *Cost
  budget*, por ejemplo USD 10/mes con alertas al 50 % y 80 % por mail y SMS
  ([presupuestos](https://support.huaweicloud.com/intl/en-us/qs-cost/billing_qs_0000003_01.html)).
- **APIG**: crearlo solo para la demo y borrarlo después (se cobra por segundo mientras existe).
- **Servicio de ModelArts**: dejar el apagado automático en 1 h; detenerlo al terminar.
- **Trabajos de entrenamiento**: CPU, un nodo; borrar las salidas viejas de OBS.
- **IoTDA**: quedarse en la unidad gratuita; no mandar `sample` (el puente y el Master ya no lo hacen).
- **OBS**: regla de ciclo de vida que borre `nicecatch/history/` y `iotda/archivo/` después de 30-90 días.
- **LTS**: retención de 7 días.
- **Para apagar todo**: borrar el disparador temporizador (es lo único que corre solo), la regla de
  IoTDA, el servicio de ModelArts y el gateway de APIG.

---

## 11. Evidencias para el jurado

Capturas (con fecha y región visibles) que prueban el uso real de Huawei Cloud:

1. **IoTDA**: instancia (región, unidad), producto con su modelo, dispositivo **online**, *Message
   Trace* con una ventana y un evento, regla de reenvío activa con destino FunctionGraph.
2. **FunctionGraph**: función con runtime, triggers (temporizador y APIG), *Monitoring* con
   invocaciones y duración, un log de una invocación con la decisión.
3. **LTS**: búsqueda de `alert_collar_live` mostrando varias decisiones.
4. **OBS**: bucket con `incidents.json`, historial y archivo de mensajes.
5. **ModelArts**: trabajo de entrenamiento **completado** con la imagen MindSpore, su log (métricas
   de validación) y la carpeta de salida con `cnn.mindir`; si se usó, el servicio en tiempo real
   *Running* y una predicción de prueba.
6. **MaaS**: modelo activado, la API key creada (sin mostrarla) y el uso de tokens.
7. **Telegram**: la alerta, el escalamiento al segundo contacto y una respuesta del agente,
   junto con la captura de la invocación correspondiente en FunctionGraph.
8. **Facturación**: el detalle de consumo por servicio (muestra que se usaron de verdad).
9. Un video corto: se cae el muñeco con el collar → mensaje en IoTDA → log en FunctionGraph →
   alerta en el celular.

---

## 12. Qué está verificado y qué no

**Verificado sin cuenta** (`nube/tests/test_despliegue.py`):
- los archivos coinciden con el firmware (mensajes, eventos, estados, comandos), con el puente y
  con la función (variables y valores por defecto, disparadores);
- `index.handler`, cargado desde el `functiongraph.zip` que arma `make_packages.py`, procesa los
  eventos con el formato de reenvío de IoTDA, el temporizador y APIG;
- la dependencia de OBS importa en Python 3.10, y `test_red`, `test_agente`, `test_escalation` y
  `test_politica` pasan con Python 3.10 + numpy 1.24.2 (lo que trae el runtime de FunctionGraph);
- `--dry-run` y una ejecución con clientes falsos del SDK (las llamadas y sus cuerpos).

**No verificado (no hay cuenta todavía)**: que la consola de São Paulo ofrezca cada función (en
especial la imagen MindSpore de CPU), los permisos exactos de la agencia, el formato real que
IoTDA entrega a la función (ver «Pendiente»), los nombres de campo del disparador APIG dedicado y
de la API v1 de ModelArts, y que `getUserData`/`os.environ` devuelvan las variables cifradas.
El clima se probó con respuestas simuladas de Open-Meteo (desde el entorno de desarrollo no hay
salida a esa API): falta verlo contra el servicio real.

---

## 13. Pendiente (cambios de código propuestos)

Ya aplicados: motor de ModelArts con Python 3.7, `isBase64Encoded` en la respuesta de
FunctionGraph, mensaje de IoTDA envuelto dos veces, Telegram sin APIG (`TELEGRAM_POLLING=1`: el
temporizador lee los botones con `getUpdates`; no puede haber un webhook activo a la vez) y el
puente que espera los publish pendientes al salir de `--replay`.

Queda:

1. **«Resuelto» desde la nube**: el Master con WiFi ya acepta comandos de IoTDA
   (`reset_alert`, `set_active`). FunctionGraph podría mandar `reset_alert` con la API de comandos
   de IoTDA al cerrar el incidente (necesita `IOTDA_INSTANCE_ID` y permiso de IoTDA en la agencia).

---

## Fuentes

- IoTDA: [regiones](https://support.huaweicloud.com/intl/en-us/iothub_faq/iot_faq_00006.html),
  [instancias](https://support.huaweicloud.com/intl/en-us/usermanual-iothub/iot_01_0078.html),
  [especificaciones y unidad gratuita](https://support.huaweicloud.com/intl/en-us/productdesc-iothub/iot_04_0014.html),
  [facturación](https://support.huaweicloud.com/intl/en-us/price-iothub/iot_price_00020.html),
  [reenvío de datos](https://support.huaweicloud.com/intl/en-us/usermanual-iothub/iot_01_0024.html),
  [formato del mensaje reenviado](https://support.huaweicloud.com/intl/en-us/api-iothub/iot_06_v5_01205.html),
  [reporte de mensajes del dispositivo](https://support.huaweicloud.com/intl/en-us/api-iothub/iot_06_v5_3016.html),
  [límites de mensajes](https://support.huaweicloud.com/intl/en-us/usermanual-iothub/iot_01_0322.html).
- FunctionGraph: [facturación](https://support.huaweicloud.com/intl/en-us/price-functiongraph/functiongraph_00_0010.html),
  [aviso de precios 2025](https://www.huaweicloud.com/intl/en-us/notice/20250701114952430.html),
  [runtimes](https://support.huaweicloud.com/intl/en-us/devg-functiongraph/functiongraph_02_0101.html),
  [bibliotecas incluidas](https://support.huaweicloud.com/intl/en-us/functiongraph_faq/functiongraph_03_0886.html),
  [dependencias](https://support.huaweicloud.com/intl/en-us/usermanual-functiongraph/functiongraph_01_0502.html),
  [crear una dependencia Python](https://support.huaweicloud.com/intl/en-us/devg-functiongraph/functiongraph_02_0616.html),
  [disparador APIG](https://support.huaweicloud.com/intl/en-us/usermanual-functiongraph/functiongraph_01_0204.html),
  [funciones HTTP](https://support.huaweicloud.com/intl/en-us/ally-visitor-1-usermanual-functiongraph/functiongraph_01_0203_0.html),
  [logs](https://support.huaweicloud.com/intl/en-us/usermanual-functiongraph/functiongraph_01_1834.html),
  [IoTDA → FunctionGraph](https://support.huaweicloud.com/intl/en-us/bestpractice-functiongraph/functiongraph_05_1047.html).
- APIG: [modos de facturación](https://support.huaweicloud.com/intl/en-us/price-apig/apig_08_0003.html),
  [ejemplos de precio](https://support.huaweicloud.com/intl/en-us/price-apig/apig_08_0005.html).
- MaaS: [API compatible con OpenAI](https://support.huaweicloud.com/intl/en-us/model-call-maas/model-call-021.html),
  [modelos](https://support.huaweicloud.com/intl/en-us/model-call-maas/model-call-022.html),
  [API keys](https://support.huaweicloud.com/intl/en-us/usermanual-maas-modelarts/maas-modelarts-0011.html).
- ModelArts: [trabajo de entrenamiento](https://support.huaweicloud.com/intl/en-us/develop-modelarts/develop-modelarts-0022.html),
  [servicio en tiempo real](https://support.huaweicloud.com/intl/en-us/usermanual-standard-modelarts/inference-modelarts-0018.html),
  [motores para importar modelos](https://support.huaweicloud.com/intl/en-us/usermanual-standard-modelarts/inference-modelarts-0003.html).
- LTS: [precios y cuota gratuita](https://support.huaweicloud.com/intl/en-us/lts_faq/lts_faq_0053.html).
- Costos: [presupuestos y alertas](https://support.huaweicloud.com/intl/en-us/qs-cost/billing_qs_0000003_01.html).
- Regiones del sitio internacional: [lista](https://support.huaweicloud.com/intl/en-us/intl_faq/en-us_topic_0115884695.html).

Consultadas el 2 de diciembre de 2026.

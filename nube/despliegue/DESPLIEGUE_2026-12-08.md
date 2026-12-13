# Despliegue en Huawei Cloud: paso a paso de lo que hicimos el 08/12/2026

Cómo quedó NiceCatch andando en Huawei Cloud y en Telegram: qué se creó, en qué orden, qué falló y cómo se arregló, y qué falta.

- **Fecha:** 08/12/2026 · Región LA-Sao Paulo1 (sa-brazil-1)
- **Versión del código:** Repositorio v7 (v6 + arreglo de credenciales de la agencia)
- **Uso:** Documento interno del equipo NiceCatch. No tiene claves: el token del bot y las credenciales están solo en la consola de Huawei Cloud

## Resumen

- **NiceCatch ya corre en Huawei Cloud.** La función `nicecatch` de FunctionGraph recibe los eventos del collar, guarda todo en OBS y avisa por Telegram con el bot `@nicecatch_alertas_bot`.
- **Se probó de punta a punta sin el collar**, con un SOS simulado. A las 14:12 llegó la alerta con los botones; a los 2 minutos sin respuesta llegó «Nadie confirmó la alerta»; y el botón «Resuelto» cerró el incidente.
- **Falta IoTDA**, que es lo que conecta el collar a la nube. La unidad gratis está agotada en Sao Paulo y la paga cuesta USD 1,61 por día: se contrata el día que tengamos el collar para probar, y se borra después.
- **Costo actual:** prácticamente cero. FunctionGraph entra en la cuota gratis y OBS cobra centavos por los pocos KB guardados. La alerta de presupuesto de USD 20 por mes sigue activa.

## Qué quedó creado

| Servicio | Nombre | Para qué |
|---|---|---|
| IAM | usuario `nicecatch-deploy` y su grupo | Usuario para desplegar por script. Hoy no se usó (ver «Problemas») |
| IAM | agencia `nicecatch-functiongraph` | Le da a la función permiso para OBS (OBS OperateAccess) y LTS (LTS FullAccess), sin claves fijas en el código |
| Costos | alerta `NiceCatch-limite-20USD` | Avisa por mail al 85 % y al 100 % de USD 20 por mes. Avisa, no corta el gasto |
| OBS | bucket `nicecatch-uai-2026` | Privado, Standard, una sola zona. Guarda el código (`despliegue/functiongraph.zip`), los incidentes, el historial y los recordatorios |
| FunctionGraph | función `nicecatch` | Python 3.10, 256 MB, 60 s, máximo 1 instancia, agencia `nicecatch-functiongraph` |
| FunctionGraph | disparador `nicecatch-escalar` | Temporizador cada 1 minuto: escala alertas, manda recordatorios y lee los botones de Telegram |
| Telegram | bot `@nicecatch_alertas_bot` | Manda las alertas a los contactos. Hoy el único contacto es Magali |

## Paso a paso

### 0. Lo que ya estaba hecho

1. Cuenta de Huawei Cloud de Magali, con la región **LA-Sao Paulo1**.
2. Alerta de presupuesto `NiceCatch-limite-20USD` en *Billing Center > Budgets*.
3. En IAM: usuario `nicecatch-deploy` con su grupo, y la agencia `nicecatch-functiongraph` para el servicio FunctionGraph, con las políticas **OBS OperateAccess** y **LTS FullAccess**.

### 1. Bucket de OBS

1. *Object Storage Service > Create Bucket*.
2. Región **LA-Sao Paulo1**, nombre `nicecatch-uai-2026`.
3. **Single-AZ storage**, clase **Standard**, política **Private**, sin cifrado ni WORM. La consola muestra «Price: Free»: solo se paga lo que se guarda.
4. *Create Now* y aceptar el aviso de facturación por uso.
5. Dentro del bucket, *Create Folder* > `despliegue`.

![Creación del bucket: región LA-Sao Paulo1, una sola zona, privado. La consola marca «Price: Free».](capturas/00_crear_bucket.jpg)

### 2. Subir el código

1. En la PC: `python nube/despliegue/make_packages.py` arma `nube/dist/functiongraph.zip` (unos 150 KB).
2. En la carpeta `despliegue/` del bucket: *Upload Object*, arrastrar `functiongraph.zip` y *OK*.

![Ventana «Upload Object» dentro de la carpeta despliegue.](capturas/00_subir_zip.jpg)

![El zip del código ya en el bucket.](capturas/01_obs_bucket.jpg)

> **Importante:** No hace falta subir `esdk-obs-python310.zip`: el runtime Python 3.10 de FunctionGraph ya trae el cliente de OBS (`from obs import ObsClient` funciona sin agregar dependencias).

### 3. Bot de Telegram

1. En Telegram, abrir **@BotFather** (el verificado, con tilde azul) y mandar `/newbot`.
2. Nombre: `NiceCatch`. Usuario: `nicecatch_alertas_bot`.
3. BotFather responde con el **token** del bot. Se guarda solo en la consola de Huawei Cloud (paso 6), nunca en el repo ni en Drive.
4. Cada contacto tiene que abrir el bot y escribirle algo (por ejemplo «hola»). Sin eso, el bot no le puede escribir.
5. Para saber el `chat_id` de cada contacto: abrir en el navegador `https://api.telegram.org/bot<TOKEN>/getUpdates` y buscar `"chat":{"id": ...}` en el mensaje que mandó.

### 4. Crear la función

1. *FunctionGraph > Functions > Create Function > Create from scratch*.
2. **Event Function**, región LA-Sao Paulo1, nombre `nicecatch`.
3. Agency: `nicecatch-functiongraph`. Runtime: **Python 3.10**.
4. *Create Function* (crear la función es gratis; se paga por ejecución).

![Crear la función: nombre nicecatch, agencia nicecatch-functiongraph (con OBS y LTS) y Python 3.10.](capturas/00_crear_funcion.jpg)

### 5. Cargar el código desde OBS

1. En la pestaña *Code*: *Upload > OBS ZIP*.
2. URL: `https://nicecatch-uai-2026.obs.sa-brazil-1.myhuaweicloud.com/despliegue/functiongraph.zip`.
3. *OK*. La consola muestra «Code updated» y la función queda en estado *Deployed*. El handler es `index.handler` (viene por defecto).

![Cargar el código desde la URL de OBS.](capturas/00_codigo_obs.jpg)

![El código de NiceCatch ya cargado en el editor de la consola.](capturas/03_codigo.jpg)

### 6. Configuración

1. *Configuration > Basic Settings*: **Execution Timeout 60 s** y **Memory 256 MB**. *Save*.
2. *Configuration > Concurrency*: **Max. Instances per Function = 1**. *Save*. Con una sola instancia, el SOS que el collar manda tres veces seguidas no abre dos incidentes.
3. *Configuration > Environment Variables > Edit Environment Variable*, en modo **JSON**. Las claves que empiezan con `_encrypt_` se guardan cifradas y la consola las muestra como `*****`.

| Variable | Valor |
|---|---|
| `_encrypt_TELEGRAM_BOT_TOKEN` | El token que dio BotFather (queda cifrado como `TELEGRAM_BOT_TOKEN`) |
| `NICECATCH_CONTACTS` | `[{"name":"Magali","chat_id":"<chat_id>"}]`, en el orden en que se escala |
| `OBS_BUCKET` | `nicecatch-uai-2026` |
| `OBS_SERVER` | `https://obs.sa-brazil-1.myhuaweicloud.com` |
| `TELEGRAM_POLLING` | `1`: sin API Gateway, el temporizador lee los botones y los mensajes del bot |
| `NICECATCH_TZ` | `America/Argentina/Buenos_Aires` |

![Variables de entorno: el token del bot queda cifrado (*****). El chat_id está difuminado en la captura.](capturas/05_variables.jpg)

![Concurrencia: máximo 1 instancia. Arriba se ve el disparador Timer conectado a la función.](capturas/06_concurrencia.jpg)

### 7. Probar con un SOS simulado

1. En *Code*: *Test > Create new test event*, plantilla en blanco, nombre `prueba-sos`.
2. Contenido (es lo que manda IoTDA cuando el collar pide ayuda):

```json
{"resource":"device.message","event":"report","notify_data":{"header":{"device_id":"collar-demo"},"body":{"topic":"prueba","content":{"type":"event","event":"sos","ts_ms":1}}}}
```

3. *Create* y después *Test*. El resultado esperado es `"action": "alert"` con un número de incidente, y en Telegram el mensaje «SOS: pidió ayuda con el botón del collar» con los botones «Lo atiendo» y «Resuelto».

Para probar sin mandar alertas, sirve un evento de estado del collar: guarda el dato en OBS y no avisa a nadie.

![Evento de prueba «prueba-estado» (batería y WiFi del collar).](capturas/08_evento_prueba.jpg)

![Resultado: «Execution successful» y "stored": true, o sea que la función escribió en OBS con los permisos de la agencia.](capturas/09_resultado_prueba.jpg)

### 8. Disparador de cada minuto

1. *Configuration > Triggers > Create Trigger*, tipo **Timer**.
2. Nombre `nicecatch-escalar`, **Fixed rate 1 minuto**, habilitado, *Additional Information* `escalar`.
3. *OK*.

![Formulario del temporizador: cada 1 minuto, con «escalar» como información adicional.](capturas/00_disparador_form.jpg)

![El disparador nicecatch-escalar habilitado.](capturas/07_disparador.jpg)

### 9. Resultado de la prueba completa

| Hora | Qué pasó |
|---|---|
| 14:12 | Llegó la alerta de SOS a Telegram, con los botones |
| 14:14 | El bot contestó un mensaje de texto (avisa que falta la clave del agente; las alertas siguen) |
| 14:15 | Nadie tocó «Lo atiendo» en 2 minutos: llegó «Nadie confirmó la alerta de collar-demo» |
| 14:16 | Se tocó «Resuelto» y el bot avisó «Magali Bolivar marcó como resuelta la alerta» |

![La prueba completa en Telegram: alerta de SOS, «Nadie confirmó» a los 2 minutos y cierre con «Resuelto».](capturas/10_telegram.jpg)

## Problemas y cómo se resolvieron

| Problema | Qué hicimos |
|---|---|
| El script `desplegar.py` no pudo conectarse a Huawei Cloud | El entorno donde trabaja Claude no tiene salida a `myhuaweicloud.com`. Se hizo todo por la consola web. Las claves AK/SK de `nicecatch-deploy` se borraron de ese entorno al ver que no servían |
| Subir archivos a OBS | La ventana para elegir archivos solo la puede usar una persona. Magali arrastró el zip; el resto lo hizo Claude |
| OBS respondía `403 The security token is invalid` | La función tomaba las claves de la agencia con los métodos viejos (`getAccessKey`, `getSecretKey`), que no corresponden al token temporal. Se cambió a `getSecurityAccessKey` y `getSecuritySecretKey` (con el viejo como respaldo). Arreglado en la consola y en el repo (v7), con las pruebas pasando |
| El zip de dependencias pesaba 4,4 MB | No hacía falta: FunctionGraph ya trae el cliente de OBS |
| IoTDA gratis agotado | La unidad gratis (SUF) no está disponible ni en Sao Paulo ni en Santiago. La paga (SU1) cuesta USD 1,61 por día por uso. No se contrató |

## Lo que falta

1. **IoTDA**, el día que tengamos el collar: contratar SU1 por uso, crear el producto y el dispositivo (`nube/despliegue/config/iotda_*.json`), la regla que reenvía los mensajes a la función, probar y borrar la instancia.
2. **El agente del bot:** crear una API key en ModelArts Studio (MaaS) y cargarla como `_encrypt_MAAS_API_KEY`. Hoy el bot responde que falta la clave; las alertas funcionan igual.
3. **Contactos:** sumar a Flor, Matías u otros. Cada uno le escribe al bot, se busca su `chat_id` y se agrega a `NICECATCH_CONTACTS`.
4. **Logs en LTS (opcional):** hace falta crear antes un grupo y un flujo de logs. Mientras tanto, el resultado de cada prueba se ve en la consola.
5. **Claves de `nicecatch-deploy`:** siguen activas en IAM y no las usamos. Conviene desactivarlas o borrarlas en *IAM > Users > nicecatch-deploy > Security Settings*.

## Cómo apagar todo

Por si hay que cortar gastos o empezar de cero:

1. *FunctionGraph > nicecatch > Configuration > Triggers*: deshabilitar o borrar `nicecatch-escalar` (sin él, la función solo corre cuando la llaman).
2. *FunctionGraph > nicecatch > Delete Function*.
3. *OBS > nicecatch-uai-2026*: borrar los objetos y después el bucket.
4. En Telegram, con @BotFather: `/revoke` cambia el token y `/deletebot` borra el bot.

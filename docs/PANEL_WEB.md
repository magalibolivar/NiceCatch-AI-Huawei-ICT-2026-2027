# Web de NiceCatch: landing y panel

La web tiene dos partes que se publican juntas, en el mismo dominio y con el mismo servidor:

- **Landing** (`/`): la página pública (qué es NiceCatch, videos, cómo funciona, privacidad, preguntas). Es estática: no usa datos ni backend. Está en la carpeta `web/`.
- **Panel** (`/panel`): lo que ve cada persona con los datos reales del collar. Usa el backend.

## Panel

El panel muestra los datos reales del collar que ya guarda la nube: alertas, actividad, noches y recordatorios. Cada persona ve solo lo que la titular le permitió. No hay contraseñas: se entra con un link de un solo uso que manda el bot de Telegram.

Estado al 12-12-2026: el código y las pruebas están hechos (`nube/tests/test_panel.py` y `nube/tests/test_web.py`; suite completa en `docs/evidencias/EVIDENCIAS.md`). El backend ya corre en FunctionGraph v15 y la titular está cargada. **Falta publicar la web** (landing y panel) con el dominio de Mati.

## Qué hay en el repo

| Archivo | Qué hace |
|---|---|
| `nube/nicecatch/panel.py` | Personas y permisos, link de un solo uso, sesiones, registro de accesos y la API de datos |
| `nube/nicecatch/panel_web/index.html` | La página: inicio, alertas, actividad, noches, recordatorios, permisos, «quién miró», sesiones |
| `nube/functiongraph/index.py` | Rutas `/panel` (página y API) y el comando `/panel` del bot |
| `nube/panel_servidor.py` | Servidor chico para publicar la web en un ECS (o cualquier máquina): la landing en `/` y el panel en `/panel`, con el mismo código que la función |
| `web/index.html`, `web/app.js`, `web/en.js`, `web/assets/` | La landing: la página, el código que la dibuja (idioma, pasos, perfiles, preguntas, videos) y las imágenes y videos |
| `nube/tests/test_panel.py`, `nube/tests/test_web.py` | Pruebas del panel y de la landing con el servidor |

## Cómo funciona

1. **Permisos por persona.** La titular (quien usa el collar) se configura en `NICECATCH_TITULAR`. Los contactos privados de `NICECATCH_CONTACTS` entran con **alertas** y **sin rutina**. Los grupos de Telegram no pueden entrar al panel. La titular cambia los permisos desde «Personas y permisos»; el cambio corre en la consulta siguiente, aunque haya una sesión abierta.
2. **Entrar.** En el chat **privado** con el bot se escribe `/panel`. El bot responde con `https://<dominio>/panel/entrar#<token>`. El token va en el «#», así que no llega a los registros del servidor. Sirve una sola vez y vence a los 15 minutos. Al abrirlo, la página lo cambia por una cookie `HttpOnly; Secure; SameSite=Strict` que dura 7 días.
3. **Datos.** La API lee lo mismo que la función:
   - incidentes de `incidents.json`;
   - minutos por día de `nicecatch/metricas`;
   - recordatorios de `reminders.json`.
   
   Los días sin datos vuelven como `null`, nunca como 0. El rango habitual es la mitad central (p25–p75) de los últimos 14 días completos. No hay semáforos ni puntajes.
4. **Registro.** Cada consulta queda en «Quién miró tus datos», que solo ve la titular. Tokens y sesiones se guardan solo como hash, en `nicecatch/panel/estado.json` de OBS.

### API (todas bajo `/panel/api/`, con la cookie de sesión)

| Ruta | Permiso |
|---|---|
| `POST canjear` `{token}` | — (crea la sesión) |
| `POST salir` | — |
| `GET yo` | cualquiera con sesión |
| `GET resumen` | cualquiera (cada parte según el permiso) |
| `GET alertas`, `POST alertas/{id}/atender · resolver {confirmo:true} · clasificar {valor: si/no/nose}` | alertas |
| `GET actividad?periodo=semana o mes`, `GET noches`, `GET recordatorios` | rutina |
| `GET permisos`, `PUT permisos/{tg_id}` `{alertas, rutina}`, `GET accesos` | titular |
| `GET sesiones`, `POST sesiones/{id o todas}/cerrar` | propias (la titular, todas) |

## Publicar la web (lo hace Mati, con su dominio)

Se publica todo junto: la landing en `https://<dominio>/` y el panel en `https://<dominio>/panel`. Para probar en una compu antes de subir nada: `python nube/panel_servidor.py` y abrir `http://127.0.0.1:8080/` (la landing anda sin claves; el panel necesita las variables de OBS).

Para el panel, OBS sola no alcanza. OBS no publica sitios con su dominio por defecto, y el panel necesita la API. En Huawei Cloud, el API Gateway compartido ya no se ofrece a cuentas nuevas y el dedicado se cobra por hora. Hay dos caminos:

### Camino A (recomendado): un ECS chico + Caddy

1. **Antes de comprar:** ver el precio del ECS más chico (Linux, pago por uso) en la región LA-Sao Paulo1 con la calculadora de precios de Huawei Cloud. Confirmar con Maga que entra en el presupuesto (USD 20–24). Agregarle una IP elástica con ancho de banda chico, pagado por tráfico.
2. **Grupo de seguridad:** abrir 80 y 443 desde cualquier origen y 22 solo desde la IP de Mati.
3. **DNS** (en el proveedor del dominio de Mati): crear un registro `A` para el dominio (o un subdominio, por ejemplo `nicecatch.<dominio>`) apuntando a la IP elástica.
4. **Usuario IAM para OBS:** crear uno con permiso solo sobre el bucket `nicecatch-uai-2026` y sus claves de acceso (AK/SK). Las claves van en el servidor, nunca en el repo ni en el chat.
5. **En el servidor** (Ubuntu o similar):
   ```bash
   sudo apt install -y python3 python3-pip caddy git
   git clone <repo> nicecatch && cd nicecatch
   pip install esdk-obs-python crcmod pycryptodome numpy
   ```
6. **Servicio** (`/etc/systemd/system/nicecatch-panel.service`):
   ```ini
   [Unit]
   Description=Panel NiceCatch
   After=network-online.target
   [Service]
   WorkingDirectory=/home/ubuntu/nicecatch
   EnvironmentFile=/etc/nicecatch-panel.env
   ExecStart=/usr/bin/python3 nube/panel_servidor.py
   Restart=always
   User=ubuntu
   [Install]
   WantedBy=multi-user.target
   ```
   `/etc/nicecatch-panel.env`, con permisos `600`:
   ```
   OBS_BUCKET=nicecatch-uai-2026
   OBS_SERVER=https://obs.sa-brazil-1.myhuaweicloud.com
   OBS_AK=...
   OBS_SK=...
   NICECATCH_TZ=America/Argentina/Buenos_Aires
   NICECATCH_CONTACTS=<el mismo valor que en FunctionGraph>
   NICECATCH_TITULAR={"nombre":"...","tg_id":"..."}
   NICECATCH_PERSONA=...
   ```
   Después: `sudo systemctl enable --now nicecatch-panel`.
7. **Caddy** (`/etc/caddy/Caddyfile`). Saca el certificado HTTPS solo. El panel va al servidor de Python y la landing la sirve Caddy directo (más rápido para los videos):
   ```
   <dominio> {
       encode gzip
       handle /panel* {
           reverse_proxy 127.0.0.1:8080
       }
       handle {
           root * /home/ubuntu/nicecatch/web
           file_server
       }
   }
   ```
   Después: `sudo systemctl reload caddy`. (Si se prefiere, todo puede ir a `reverse_proxy 127.0.0.1:8080`: el servidor de Python también sirve la landing.)
8. **En FunctionGraph** (Configuración > Variables de entorno): cargar `NICECATCH_PANEL_URL=https://<dominio>/panel`. `NICECATCH_TITULAR` ya está cargada (Magalí) y la función ya tiene el código del panel (v15).
9. **Probar:**
   - Abrir `https://<dominio>/`: tiene que verse la landing con los videos; el botón «Entrar al panel» lleva a `/panel/`.
   - Escribirle `/panel` al bot por chat privado, abrir el link y revisar que se vea el inicio con los datos del collar. Después, el mismo link tiene que decir «Este link ya no sirve».
10. **Para actualizar la web más adelante:** `cd nicecatch && git pull && sudo systemctl restart nicecatch-panel`.

### Camino B: API Gateway dedicado + FunctionGraph

Se crea un disparador «API Gateway (Dedicated)» en la función, con la ruta `/panel` y `/panel/{proxy+}`, y se vincula el dominio de Mati al grupo de APIs. Es lo más «todo Huawei», pero el gateway dedicado se cobra por hora. Hay que ver el precio antes; probablemente no entre en el presupuesto.

## Límites conocidos

- **Alertas y permisos unificados (desde v16):** el orden de escalamiento sale de `NICECATCH_CONTACTS`, pero a quien la titular le saca «alertas» en el panel no le llega la alerta (si el filtro dejara a nadie, avisa a todos). Lo de rutina (resumen de la mañana con movimiento y noche, recordatorios y aviso de inactividad) va solo por chat privado a quienes tienen «rutina»; nunca a un grupo. Mientras nadie haya entrado al panel, la rutina le llega solo a la titular. En un grupo, el asistente pide que le escriban por privado; sin permisos, no responde con datos. Agregar personas nuevas como contactos de alerta todavía se hace en `NICECATCH_CONTACTS`.
- **Escrituras simultáneas:** el estado del panel es un JSON en OBS sin bloqueo. Si la función y el servidor escriben en el mismo instante, se puede perder un registro de acceso o un link. Para el prototipo alcanza; si crece, conviene una base de datos.
- **Sin vista de demo:** el panel no muestra datos ficticios. Si el collar no mandó datos, lo dice.
- **La landing** sale del diseño de Claude Design (tablero «Landing»). Si se cambia el diseño, hay que volver a exportarla a `web/`. La versión en inglés está completa: los textos del componente están en `T.en` de `app.js` y el resto en `web/en.js`, que se genera con `python web/en_textos.py`. Si se cambia un texto en español, hay que agregar su traducción ahí.
- **Contacto:** los botones «Escribirnos» y «Contacto» escriben a contacto.nicecatch@gmail.com, la cuenta del equipo.
- **La titular** entra igual que todos, con `/panel` en su chat privado. Si no usa Telegram, alguien de confianza la ayuda desde su celular.

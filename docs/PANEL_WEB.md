# Panel web de NiceCatch

El panel muestra los datos reales del collar que ya guarda la nube: alertas, actividad, noches y recordatorios. Cada persona ve solo lo que la titular le permitió. No hay contraseñas: se entra con un link de un solo uso que manda el bot de Telegram.

Estado al 12-12-2026: el código y las pruebas están hechos (`nube/tests/test_panel.py`, 47/47; suite completa 529/529). **Falta publicarlo** con el dominio de Mati.

## Qué hay en el repo

| Archivo | Qué hace |
|---|---|
| `nube/nicecatch/panel.py` | Personas y permisos, link de un solo uso, sesiones, registro de accesos y la API de datos |
| `nube/nicecatch/panel_web/index.html` | La página: inicio, alertas, actividad, noches, recordatorios, permisos, «quién miró», sesiones |
| `nube/functiongraph/index.py` | Rutas `/panel` (página y API) y el comando `/panel` del bot |
| `nube/panel_servidor.py` | Servidor chico para publicar el panel en un ECS (o cualquier máquina) con el mismo código |
| `nube/tests/test_panel.py` | Pruebas |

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
| `GET actividad?periodo=semana\|mes`, `GET noches`, `GET recordatorios` | rutina |
| `GET permisos`, `PUT permisos/{tg_id}` `{alertas, rutina}`, `GET accesos` | titular |
| `GET sesiones`, `POST sesiones/{id\|todas}/cerrar` | propias (la titular, todas) |

## Publicarlo (lo hace Mati, con su dominio)

Para el panel, OBS sola no alcanza. OBS no publica sitios con su dominio por defecto, y el panel necesita la API. En Huawei Cloud, el API Gateway compartido ya no se ofrece a cuentas nuevas y el dedicado se cobra por hora. Hay dos caminos:

### Camino A (recomendado): un ECS chico + Caddy

1. **Antes de comprar:** ver el precio del ECS más chico (Linux, pago por uso) en la región LA-Sao Paulo1 con la calculadora de precios de Huawei Cloud. Confirmar con Maga que entra en el presupuesto (USD 20–24). Agregarle una IP elástica con ancho de banda chico, pagado por tráfico.
2. **Grupo de seguridad:** abrir 80 y 443 desde cualquier origen y 22 solo desde la IP de Mati.
3. **DNS** (en el proveedor del dominio de Mati): crear un registro `A` para, por ejemplo, `panel.<dominio>` apuntando a la IP elástica.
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
7. **Caddy** (`/etc/caddy/Caddyfile`). Saca el certificado HTTPS solo:
   ```
   panel.<dominio> {
       reverse_proxy 127.0.0.1:8080
   }
   ```
   Después: `sudo systemctl reload caddy`.
8. **En FunctionGraph** (Configuración > Variables de entorno):
   - `NICECATCH_PANEL_URL=https://panel.<dominio>/panel`
   - `NICECATCH_TITULAR`, con el mismo valor que en el servidor.
   
   Subir el `functiongraph.zip` nuevo. Desde ese zip el bot entiende `/panel`.
9. **Probar:** escribirle `/panel` al bot por chat privado, abrir el link y revisar que se vea el inicio con los datos del collar. Después, el mismo link tiene que decir «Este link ya no sirve».

### Camino B: API Gateway dedicado + FunctionGraph

Se crea un disparador «API Gateway (Dedicated)» en la función, con la ruta `/panel` y `/panel/{proxy+}`, y se vincula el dominio de Mati al grupo de APIs. Es lo más «todo Huawei», pero el gateway dedicado se cobra por hora. Hay que ver el precio antes; probablemente no entre en el presupuesto.

## Límites conocidos

- **Quién recibe las alertas por Telegram** sigue saliendo de `NICECATCH_CONTACTS`. Los permisos del panel controlan qué ve cada persona en la web, no a quién avisa el bot. Unificarlos es el paso siguiente.
- **Escrituras simultáneas:** el estado del panel es un JSON en OBS sin bloqueo. Si la función y el servidor escriben en el mismo instante, se puede perder un registro de acceso o un link. Para el prototipo alcanza; si crece, conviene una base de datos.
- **Sin vista de demo:** el panel no muestra datos ficticios. Si el collar no mandó datos, lo dice.
- **La titular** entra igual que todos, con `/panel` en su chat privado. Si no usa Telegram, alguien de confianza la ayuda desde su celular.

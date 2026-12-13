# FunctionGraph v14 y v15: despliegue y validación (12/12/2026)

## Qué cambia respecto de v12

**v14**
- Métricas de actividad: la función guarda los mensajes `activity` del collar (resumen por minuto) y el
  resumen de la mañana suma el movimiento y la noche del día anterior, comparados con sus 14 días.
- Panel web con datos reales (`nube/nicecatch/panel.py` y `panel_web/index.html`): rutas `/panel` y
  `/panel/api/*`, permisos por persona definidos por la titular, sesiones y registro de accesos.
- Comando `/panel` del bot: por chat privado manda un link de un solo uso (15 min); en un grupo no.

**v15**
- Resumen de la mañana: sale solo entre la hora configurada y 2 h después. Antes, si ese día no había
  salido, se mandaba a cualquier hora (el 12/12 llegó un «Buen día» a las 22:20 al cargar la hora).
- Mensajes del bot con emojis y en varias líneas: resumen, clima, movimiento del día, aviso de
  inactividad y link del panel. Las alertas de caída y SOS no cambian.

No cambia ninguna decisión de detección: mismo modelo (v1), misma sombra (v3), mismos umbrales.
Pruebas en PC: 531/531 (ver `EVIDENCIAS.md`).

## Paquetes

| | v14 | v15 |
|---|---|---|
| Archivo | `nube/dist/functiongraph.zip` (`python nube/make_packages.py`) | ídem |
| Tamaño | 232 262 bytes (la consola muestra 226,82 KB) | — |
| SHA-256 | `6230db2a9e6de96651a191f0ff27b2a1b11f75bf7e0c3e79b8bdf60e23ca888a` | `c35dba8824fd45d6c456899ad19bf8f919115e1b8a0183649bdbbd76ce84bdd8` |
| En OBS | `despliegue/functiongraph_v14.zip` | `despliegue/functiongraph_v15.zip` |

## Pasos

1. Subida de cada ZIP a OBS desde la consola (Objetos → `despliegue/` → Cargar objeto). El archivo lo
   eligió Magalí en el selector de su computadora.
2. FunctionGraph → `nicecatch` → Code → Upload → OBS ZIP, con la URL
   `https://nicecatch-uai-2026.obs.sa-brazil-1.myhuaweicloud.com/despliegue/functiongraph_v15.zip`
   (antes, la de la v14). Resultado: «Code updated».
3. Variables de entorno agregadas (Configuración → Variables de entorno):
   - `NICECATCH_TITULAR` = `{"nombre":"Magalí","tg_id":"…"}`: titular del panel para la demo (Magalí).
   - `NICECATCH_RESUMEN_HORA` = `8`.
   - `NICECATCH_INACTIVIDAD_H` no se cargó: el aviso de inactividad queda apagado hasta tener tomas reales.
   - `NICECATCH_PANEL_URL` falta: se carga cuando se publique el panel con el dominio (tarea M11).
   - Las demás variables, incluido `TELEGRAM_BOT_TOKEN` (cifrado), no se tocaron.

## Validación

| Prueba | Entrada | Resultado |
|---|---|---|
| Página del panel (v14 y v15) | evento de prueba `panel-pagina`: `{"httpMethod":"GET","path":"/panel/"}` | `statusCode` 200, HTML «NiceCatch · Panel» con los encabezados de seguridad (CSP, `X-Frame-Options: DENY`, `no-store`) |
| Función en marcha | métricas de la última hora | 0 errores |
| Código cargado | editor de la consola | `index.py` de la v15 (texto del aviso de inactividad con 🪑) |

La prueba de la página no toca OBS ni manda mensajes. No se probó `/panel/api/*` desde la consola para
no crear el registro de personas antes de cargar la titular.

## Volver atrás

Repetir el paso 2 con la URL de la v12:
`https://nicecatch-uai-2026.obs.sa-brazil-1.myhuaweicloud.com/despliegue/functiongraph_v12.zip`.

# FunctionGraph v11 en la nube real: despliegue, sombra, rechazo de promoción y vuelta atrás

Fecha: 09/12/2026, 14:40–14:50 (hora de Buenos Aires). Región LA-Sao Paulo1, función `nicecatch` (Python 3.10).
Invocaciones hechas desde la consola, con el endpoint `invocations` de FunctionGraph. Todas las ventanas
de prueba usan `"solo_registrar": true`: quedan en el historial pero no se manda ningún aviso.

## 1. Despliegue
- Paquete `despliegue/functiongraph.zip` en OBS: 205 168 B, sha256 `ebcd8cfbc3df83261ce44315e45f69766362c65cf6c3f6b460f7b2c41e9e1b4c`.
- Se cargó con Code → Upload → OBS ZIP. El `index.py` desplegado tiene las acciones nuevas `demo_ventana` y
  `exportar_etiquetas`, que la versión anterior no tenía.

## 2. Camino completo con ventanas reales de FallAllD (`demo_ventana`)
| muestra | resultado del collar | p (v1) | acción |
|---|---|---|---|
| caida_confirmada_collar | fall_confirmed | 0,972 | alerta (urgente) |
| caida_rescatada_ia | false_alarm_not_still | 0,998 | alerta de la IA |
| falsa_alarma_ia | false_alarm_not_still | 0,973 | alerta de la IA (es un error conocido de v1) |
| actividad_normal | false_alarm_not_still | 0,0001 | sin alerta |

Latencia: entre 50 y 243 ms. Fuente: el modelo local. Versión: v1.

## 3. Exportación de ventanas etiquetadas (`exportar_etiquetas`)
- Escribió `obs://nicecatch-uai-2026/modelarts/etiquetas/20261209-174210/ventanas_etiquetadas.npz` y `informe.json`.
- Leyó 4 registros. Exportó 0 ventanas y 0 etiquetas, porque todavía no hay etiquetas de contactos. Es lo esperado:
  la exportación no inventa etiquetas.

## 4. Modo sombra (`NICECATCH_SHADOW_VERSION=v3`)
La v3 se lee del registro en OBS (`modelarts/registro/v3`) y corre en paralelo, sin decidir nada:

| muestra | decide v1 | sombra v3 |
|---|---|---|
| caida_rescatada_ia | alerta (p 0,998) | alerta (p 0,999) |
| falsa_alarma_ia | alerta (p 0,973) | alerta (p 0,989) |
| desacuerdo_v1_candidata | alerta (p 0,896) | **sin alerta (p 0,383)**: el desacuerdo queda registrado |

## 5. Promoción rechazada (`NICECATCH_MODEL_VERSION=v3`)
- La función sigue decidiendo con v1 y lo informa en cada respuesta:
  `"v1 (no se pudo activar v3: no hay clave pública de aprobación configurada: no se promueve ninguna versión)"`.
- La verificación falla cerrada: sin una clave de aprobación del equipo no se promueve ninguna versión.
- Aunque hubiera clave, v3 tampoco pasaría: se evaluó con la compuerta anterior y le faltan los chequeos
  `caidas_nuevas_perdidas` y `sin_colapso`. Ese caso está probado localmente en `nube/tests/test_ciclo.py`.

## 6. Vuelta atrás (`NICECATCH_MODEL_VERSION=v1`)
- Se guardó el cambio y la invocación siguiente decidió con `model_version: "v1"`, sin error. La sombra v3 sigue registrando.
- Estado en que quedó la función: `NICECATCH_MODEL_VERSION=v1` (decide la línea base empaquetada) y
  `NICECATCH_SHADOW_VERSION=v3`. Para apagar la sombra alcanza con borrar esa variable.

## 7. Clave de aprobación del equipo y rechazo por compuerta (15:15)
- Se generó la clave del equipo en la computadora de quien aprueba (`generar_clave.py`). La privada quedó solo
  en `Descargas\NiceCatch-clave\`; no se leyó ni se copió. La pública se cargó en `NICECATCH_APPROVAL_PUBKEY` y
  en `pulsera/main/model_pubkey.h`, que reemplaza la clave de desarrollo.
- Con clave configurada, `NICECATCH_MODEL_VERSION=v3` se rechaza por la compuerta:
  `"v1 (no se pudo activar v3: v3 no fue evaluada con la compuerta vigente (faltan: caidas_nuevas_perdidas, sin_colapso))"`.
- Vuelta atrás a `v1`: la invocación siguiente decidió con `model_version: "v1"`.

## Pendiente
- Aprobar v4 con `aprobar.py` si pasa la compuerta en ModelArts, y activarla en la nube.

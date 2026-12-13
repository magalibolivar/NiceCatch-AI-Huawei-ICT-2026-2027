# FunctionGraph v17 — resumen de la mañana configurable por la titular (12-12-2026)

## Qué cambia

- Comando nuevo **`/ajustes`** en Telegram. Solo la titular (`NICECATCH_TITULAR` o la persona con rol
  «titular» del panel) y solo por chat privado. A otra persona se le contesta que lo configura quien usa
  el collar; en un grupo se pide el chat privado; a un desconocido no se le contesta.
- Muestra la hora y las partes del resumen con botones: −1 h / +1 h, una casilla por parte
  (🗓️ recordatorios, 🌦️ clima, 🚶 movimiento, 🛏️ noche) y apagar/prender.
- También acepta texto: `/ajustes hora 9`, `/ajustes sin clima`, `/ajustes con noche`, `/ajustes apagado`,
  `/ajustes prendido` (vuelve a la hora que tenía).
- Se guarda en OBS (`OBS_AJUSTES_KEY`, por defecto `nicecatch/config/resumen.json`).
  `NICECATCH_RESUMEN_HORA` pasa a ser el valor por defecto mientras la titular no cambie nada.
- El resumen sale a la hora elegida y sin las partes apagadas. Apagarlo no afecta alertas, avisos de
  recordatorios a su hora ni el aviso de inactividad.

## Cómo se probó

- `nube/tests/test_ajustes.py`: 19/19 (órdenes, botones, permisos, grupo, hora elegida, partes apagadas,
  resumen apagado).
- Suite completa (`docs/evidencias/generar_evidencias.py`): 584/584.

## Despliegue

1. Subir `functiongraph_v17.zip` a OBS `nicecatch-uai-2026/despliegue/`.
2. FunctionGraph `nicecatch` → Code → Upload → OBS ZIP con la URL de ese archivo.
3. No hace falta variable nueva (`OBS_AJUSTES_KEY` es opcional).
4. Validar: evento de prueba «panel-pagina» → 200; mandar `/ajustes` al bot desde el Telegram de la titular.

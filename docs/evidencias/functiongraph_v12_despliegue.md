# FunctionGraph v12: despliegue y validación (11/12/2026)

## Qué cambia respecto de v11

Solo el texto del aviso, en `nube/nicecatch/policy.py`:

- Cuando la ventana viene del segundo disparador (`collar_outcome = ai_trigger`), el motivo dice
  «las reglas del collar no la vieron; el segundo disparador mandó la ventana y la IA la clasifica como
  caída (…)». Antes decía «el collar no la confirmó…», que no era exacto: el collar ni siquiera había
  generado ventana.
- Las probabilidades entre 99,5 % y 100 % se muestran con un decimal (99,8 %) y no se redondean a «100 %».
  La IA nunca está segura del todo.

No cambia ninguna decisión: mismo modelo (v1), misma sombra (v3), mismos umbrales (50 %; 90 % para el
segundo disparador). Pruebas en PC: todas las suites pasan (ver `EVIDENCIAS.md`).

## Paquete

| | |
|---|---|
| Archivo | `nube/dist/functiongraph.zip`, armado con `python nube/make_packages.py` |
| Tamaño | 205 740 bytes (la consola muestra 200,92 KB) |
| SHA-256 | `04b5d3847b690c1c77fa61c6a22d0f9f7d41f09912066b6c6574a1272ce5d0b2` |
| En OBS | `obs://nicecatch-uai-2026/despliegue/functiongraph_v12.zip` (la v11 sigue en `despliegue/functiongraph.zip`) |

## Pasos

1. Subida del ZIP a OBS desde la consola: Objetos → `despliegue/` → Cargar objeto. El archivo lo eligió
   una persona del equipo en el selector de su computadora (la consola no permite otra forma).
   Resultado: «Finalizó sin error», 200,92 KB.
2. FunctionGraph → `nicecatch` → Code → Upload → OBS ZIP, con la URL
   `https://nicecatch-uai-2026.obs.sa-brazil-1.myhuaweicloud.com/despliegue/functiongraph_v12.zip`.
   Resultado: «Code updated» y «Deployed». Atributos del código: 200,92 KB, última modificación
   11/12/2026 23:26:52 (GMT-3). Captura 13.
3. No se tocaron las variables de entorno (siguen `NICECATCH_MODEL_VERSION=v1` y
   `NICECATCH_SHADOW_VERSION=v3`; captura 10).

## Validación

Las dos pruebas usan `solo_registrar: true`: se registran pero **no mandan avisos** a nadie.

| Prueba | Entrada | Resultado |
|---|---|---|
| Ventana del segundo disparador | ventana real de FallAllD (`caida_rescatada_ia`) con `outcome: ai_trigger`, invocada por la API de la función | `alert_ai`, p = 0,998, motivo: «las reglas del collar no la vieron; el segundo disparador mandó la ventana y la IA la clasifica como caída (99.8%)»; sombra v3: `alert_ai`, 0,999; 266 ms |
| Ventana de la máquina de estados | evento de prueba `demo-caida-rescatada` (outcome `false_alarm_not_still`) desde la consola | `alert_ai`, p = 0,998, motivo: «el collar no la confirmó, pero la IA la clasifica como caída (99.8%)». Antes, la v11 decía «(100%)». Captura 12 |

## Volver atrás

Si hiciera falta, repetir el paso 2 con la URL de la v11:
`https://nicecatch-uai-2026.obs.sa-brazil-1.myhuaweicloud.com/despliegue/functiongraph.zip`.

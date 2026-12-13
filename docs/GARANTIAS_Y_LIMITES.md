# Qué garantiza el software y qué depende de la estadística del modelo

Actualizado: 08/12/2026, después de la auditoría independiente de código y de las correcciones P0.
Regla para el Template y la demo: una **garantía** se puede afirmar solo si la impone el código y hay una
prueba automática que la verifica; todo lo que depende del modelo se afirma como **resultado medido**, con
dataset, partición y límites.

## Garantías del software (deterministas, con prueba)

| Garantía | Dónde | Prueba |
|---|---|---|
| Lo que confirma el collar (reglas o su IA) siempre genera alerta urgente; la nube nunca lo silencia ni lo baja de nivel | `nicecatch/policy.py`, `alerts.py` | test_politica, test_escalation |
| El SOS alerta siempre, también con la detección en pausa | `pulsera/main/sos.c`, `index.py` | test_sos (C), test_escalation |
| El aviso sale aunque falle OBS (estado o historial): se avisa primero y se guarda después; si el estado no está disponible, aviso directo a todos | `functiongraph/index.py` | test_resiliencia |
| Un error de OBS (403/503) no se toma como «sin incidentes» (no se borran alertas ni etiquetas) | `escalation.py` `ObsStore.load` | test_resiliencia |
| Si el primer contacto bloqueó al bot (Telegram 400/403), se pasa al siguiente; sin red, se reintenta | `escalation.py` `tick` | test_escalation |
| El temporizador escala antes de atender al agente (un LLM lento no frena el escalamiento) | `index.py` `_timer` | test_resiliencia |
| Etiquetar nunca cierra una alerta; «estoy bien» no cuenta como «no fue caída» | `escalation.py` | test_escalation, test_exportar |
| Un toque corto tardío (después de la consulta o de su cancelación) o con una alerta trabada no pausa la detección | `checkin.c`, `hello_world_main.c` | test_checkin (C) |
| Solo cuentan los botones de contactos registrados; el webhook sin secret no acepta nada | `escalation.py`, `index.py` | test_escalation, test_resiliencia |
| La versión en sombra nunca decide | `nicecatch/__init__.py` | test_ciclo |
| Ninguna versión se activa en la nube sin: compuerta aprobada, sha256 de manifiesto y pesos, y **aprobación firmada por una persona** (ECDSA P-256); ante cualquier falla sigue v1 (falla cerrado) | `ciclo.py`, `paquete.py`, `__init__.py` | test_ciclo |
| Rollback: borrar `NICECATCH_MODEL_VERSION` vuelve a v1, que viaja dentro de la función | `__init__.py` | test_ciclo |
| El collar solo carga pesos firmados con la clave de aprobación, íntegros, de versión no anterior (anti-rollback) y con valores finitos; si no, sigue con los que tenía (al menos la v1 compilada) | `pulsera/main/model_update.c` | test_model_update (C, mismo código del collar) |
| Una inferencia usa un solo juego de pesos aunque se cargue otro en el medio | `edge_ai.c` | revisión de código (test de concurrencia pendiente) |

## Lo que NO es garantía: propiedades estadísticas del modelo

| Afirmación | Qué la respalda | Límite |
|---|---|---|
| La IA suma caídas que las reglas pierden (59,2 % → 82,3 % con v1) | validación dejando una persona afuera en FallAllD (14 personas, caídas simuladas en laboratorio) | no son adultos mayores ni nuestro collar; IC no reportado todavía |
| v3 (ModelArts) ≈ v1 | 608/28 vs 603/26 en la misma validación | es un corrimiento del punto de trabajo, no una mejora: a igual cantidad de falsas alarmas dan lo mismo |
| La compuerta «no deja pasar versiones que empeoran» | reglas fijas antes de entrenar | tolera −0,5 puntos globales (≈3 caídas) y −10 puntos por persona (solo personas con ≥ 5 caídas); no certifica 0 pérdidas; no cubre el ruido entre corridas (local 611/29 vs nube 608/28) |
| Personalización | experimento prerregistrado v2 | ver `docs/experimentos/` (no se afirma hasta que cumpla A1–A5) |
| Umbral urgente 0,95 | precisión de las alertas solo-IA en FallAllD | con pocas alertas la cota inferior es baja (10/10 → 69 %) |

## Brechas conocidas (no se afirman como resueltas)

- «Resuelto» no resetea la alerta del collar desde la nube (falta comando de IoTDA hacia el Master).
- Estado de alertas en un solo objeto de OBS sin escritura condicional (riesgo con escritores concurrentes).
- Hora real de la caída en alertas que salen después de un corte: el collar no tiene reloj sincronizado.
- La compuerta evalúa los modelos de la validación, no exactamente el `cnn.json` final entrenado con todo.
- OTA por IoTDA: diseñada, no implementada. Hoy la actualización del collar es por USB.

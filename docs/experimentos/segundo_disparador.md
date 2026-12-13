# Segundo disparador de ventanas para la IA

**Estado:** medido fuera de muestra en FallAllD, auditado por un agente independiente e implementado en el collar
(`pulsera/main/ai_trigger.c`) y en la nube. No está probado en hardware.

## El problema
La IA solo ve los impactos para los que la máquina de estados del collar genera una ventana. En FallAllD
(cuello, 14 personas), 99 de las 733 caídas no generan ventana de caída. Las causas:
- 49 no tienen caída libre;
- en 40 el impacto llega a más de 1,2 s de la caída libre;
- en 8 la máquina estaba ocupada;
- en 2 el pico es menor de 2,2 g.

Ninguna IA puede rescatar esas caídas. Los diagnósticos de personalización también muestran que este es el
principal techo del sistema.

## La solución
Es un segundo disparador que **solo agrega ventanas para la IA** y nunca alarma por reglas. Tiene dos reglas:
- **Regla A:** una sombra de la máquina con caída libre < 0,7 g y hasta 2 s de espera hasta el impacto.
- **Regla B:** un impacto ≥ 2,5 g con giro ≥ 150 °/s en ±0,5 s, sin exigir caída libre.

Se suprime todo candidato a ≤ 1 s de un impacto de la máquina o de otro candidato. Las ventanas de este
disparador alertan solo si la CNN da **p ≥ 0,9**. El resto usa 0,5, igual que antes.

## Resultados (fuera de muestra, un modelo por persona excluida)

| | caídas detectadas | falsas alarmas (tomas ADL) | ventanas ADL/h |
|---|---|---|---|
| línea base (máquina + IA, reproducción) | 607/733 = 82,8 % | 29 (v1 oficial: 26) | 106,6 |
| **con el segundo disparador, versión del firmware** | **687/733 = 93,7 %** | **36** | +14,7 |

- **Ganancia de recall:** +10,9 pp, IC 95 % [9,2; 12,7], con bootstrap por persona.
- **Falsas alarmas:** +7, IC [3; 12].
- **McNemar en caídas:** 80 caídas que solo detecta el sistema nuevo, contra 0 que solo detecta la base.
- **t2 = 0,9 quedó fijo de antemano.** Con t2 = 0,8 da 94,5 % con 42 falsas alarmas.

La versión del firmware descarta ventanas casi duplicadas (a ≤ 1 s de otra). Por eso da algo menos que la
versión que se auditó (94,0 % con 42 falsas alarmas), con menos ventanas: 297 extra. Los resultados están en
`segundo_disparador_firmware.json`.

## Auditoría independiente (`/home/claude/auditoria/out2/auditoria_disparador/informe.md`)
- **Selección anidada completa** (variante, t y t2 elegidos sin la persona evaluada): 94,0 %, IC por persona
  87,9–97,6 %. Los 14 pliegues eligen la misma variante.
- **La mejora no se concentra en pocas personas:** la que más aporta explica el 13 %; sin las dos que más
  aportan quedan +10,5 pp.
- **Sin la supresión de 1 s,** el disparador B genera unas 101 ventanas ADL/h, 7 veces más. La supresión está
  implementada.

## Equivalencia C = Python
`tests_host/test_ai_trigger.py`: el C del collar da los mismos candidatos que `modelo/disparador_ia.py` en los
2292 ensayos de FallAllD (297 ventanas) y en 5 casos sintéticos.

## Límites y lo que falta medir con nuestro collar
- **Datos:** las caídas de FallAllD son simuladas por adultos jóvenes, y las ADL son de laboratorio, que
  sobreestiman las ventanas por hora.
- **Hay que medir:**
  - falsas alarmas por día y ventanas por hora en uso real (tarea E5 del backlog);
  - consumo de la CNN en el collar;
  - cuántas caídas propias no generan ventana.
- **Prioridad:** si llegan al mismo tiempo, una ventana de la máquina va antes que una del segundo disparador.
  Desde el 11/12, la del disparador espera en una cola y sale cuando se libera la radio (ver abajo).

## Integración con el firmware (auditoría A2, 11/12/2026)

La auditoría independiente A2 (`docs/auditorias/A2_ota_y_disparador.md`) encontró que el 93,7 % se había medido
con la referencia Python, sin modelar cómo el firmware comparte la radio con la máquina de estados. El firmware
**descartaba** la ventana del disparador si la máquina tenía un impacto en confirmación o estaba mandando su
ventana: 69 de 297 ventanas (23 %). Además, un latch o un reset desde afuera con un impacto en confirmación
dejaba el disparador apagado sin ningún log.

**Arreglos en el firmware** (`pulsera/main/window_capture.c`, `hello_world_main.c`):

- La ventana del disparador espera en una cola de 4 y sale cuando la radio se libera, si sus muestras siguen en
  el anillo. El anillo pasó de 512 a 1024 muestras (12 KB).
- La IA del collar evalúa la ventana del disparador cuando arranca de verdad. Si la tarea está ocupada, se
  reintenta en cada vuelta. El origen viaja con el trabajo, así que no hay una marca global que se pueda pisar.
- `raise_ai_fall` y `GL_CMD_RESET_ALERT` llaman a `window_capture_abort_pending()`.
- Cada ventana descartada deja un log y se cuenta.

**Medido con la integración simulada muestra por muestra** (`modelo/simular_disparador_firmware.py`, mismas
redes por persona que la tabla de arriba; `segundo_disparador_integracion.json`):

| Versión | Ventanas del disparador que llegan a la IA | Caídas detectadas | Falsas alarmas (ensayos ADL) |
|---|---|---|---|
| Sin segundo disparador | — | 607/733 (82,8 %) | 29 |
| Referencia Python (la cifra publicada) | 297/297 | 687/733 (93,7 %) | 36 |
| Firmware hasta el 11/12 (descarte) | 228/297 | 686/733 (93,6 %) | 36 |
| **Firmware desde el 11/12 (cola)** | **292/297** | **687/733 (93,7 %)** | **36** |

Con la cola, el firmware alcanza la cifra publicada: 93,7 % de caídas y 36 falsas alarmas. El descarte costaba
una caída (ensayo 809, persona 5); el resto las detectaba igual la máquina. Las 5 ventanas que todavía se
pierden quedaron demasiado atrás en el anillo. Pruebas: `tests_host/test_trigger_capture.c` (cola, destrabe,
anillo y cola llenos).


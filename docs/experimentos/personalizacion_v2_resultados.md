# Personalización v2: resultados (08/12/2026)

Diseño y criterios: `personalizacion_v2_prerregistro.md` (fijados antes de correr). Datos crudos:
`v2_a.json`, `v2_b.json`; análisis: `personalizacion_v2_analisis.json`; tabla completa: `personalizacion_v2_tabla.md`.
Script: `nube/entrenamiento/personalizacion_v2.py` (MindSpore 2.0, CPU, 2 procesos, ~18 min).

Base: FallAllD cuello, 14 personas, 2 pliegues × 2 particiones; en cada partición cada toma se evalúa una vez.
M0 (modelo global, umbral 0,5): 1218 de 1466 caídas evaluadas detectadas, 56 falsas alarmas (sumando particiones).

## Conclusión según el prerregistro

**No se demuestra que NiceCatch aprenda de sus errores en FallAllD, y la compuerta v1 no alcanza contra etiquetas
envenenadas.** Criterios: A1 seguridad ✗, A2 compuerta ✗ (frenó 23 de 27 candidatas dañinas, se pedía ≥ 90 %),
A3 beneficio ✗, A4 ✗, A5 placebo ✓.

## Lo que muestran los datos (partición por repeticiones; actividades nuevas da lo mismo en dirección)

| Método (sin compuerta) | Etiquetas limpias | Ruidosas (30 % reportes, 15 % caídas mal etiquetadas) | Envenenadas |
|---|---|---|---|
| M1 umbral por persona | +6 caídas, −2; +3 / −2 falsas | −9 caídas | −18 caídas |
| M2 ajuste fino con alertas etiquetadas | +3 / −1 caídas; +3 / −1 falsas | sin cambio neto | −20 caídas |
| M3 solo negativos difíciles | **−23 caídas**, −5 falsas | −26 caídas | −35 caídas |
| M4 = M2 + caídas no avisadas | **+13 caídas, 0 perdidas** (IC95 neto [1, 34]); +7 / −1 falsas | sin cambio neto | −20 caídas |
| M5 solo positivos (exploratorio, NO prerregistrado) | +23 / −1 caídas; **+23 falsas** | +16 / −1; +17 falsas | +7 / −1; +6 falsas |
| Placebo (ajuste sin datos de la persona) | +2 / −3 caídas; +4 / −1 falsas | — | — |

Ruido entre corridas del modelo global (misma persona, otra semilla): hasta **19 caídas** distintas en la persona 5
(la más difícil); 0–2 en las demás.

Lectura:
1. Aprender de las falsas alarmas (M3) es peligroso: baja algunas falsas alarmas a costa de muchas caídas. La
   compuerta frenó todas esas candidatas.
2. Aprender de las caídas no avisadas (M4, M5) recupera caídas, pero en FallAllD lo paga con falsas alarmas casi
   1 a 1: **mueve el punto de trabajo, no mejora el modelo** (igual que v3 respecto de v1).
3. Con etiquetas realistas (pocos reportes, algunas mal puestas) el beneficio desaparece.
4. La compuerta v1 se apoya en las mismas etiquetas de la casa: si están envenenadas, no protege a esa persona
   (M4 envenenado con compuerta: −18 caídas en una persona).
5. FallAllD tiene muy pocas falsas alarmas por persona (0–5) y ninguna diferencia de sensor entre personas:
   no hay mucho que personalizar. El caso realista (nuestro collar, otra gente, otra forma de llevarlo) no se
   puede medir sin tomas propias.

## Qué cambió en el código por estos resultados
- Compuerta: regla pareada (caídas que la línea base detectaba y la candidata pierde: máx. 2 en total y 1 por
  persona) y regla anticolapso (desvío de probabilidades > 0,05; v2 tenía 0,0005). `nicecatch/ciclo.py`, test_ciclo.
- La personalización por casa NO se habilita. El ciclo productivo queda: etiquetas y caídas no avisadas de todas
  las casas → reentrenamiento global en ModelArts → compuerta pareada → sombra → aprobación firmada.

## Qué NO se puede afirmar
- «Aprende de sus errores y mejora en cada persona.»
- «La compuerta garantiza que nadie pierde caídas.»

## Qué sí se puede afirmar (con evidencia)
- El ciclo frena versiones dañinas: v2 (defecto real de entrenamiento en ModelArts) rechazada; en el experimento,
  todas las candidatas M3 dañinas rechazadas.
- Ninguna versión llega a la nube ni al collar sin compuerta, hashes y aprobación humana firmada.
- Aprender de las caídas no avisadas recupera caídas (+13 sin perder ninguna, etiquetas limpias), con un costo en
  falsas alarmas que hay que decidir explícitamente.

# Métricas de actividad tipo «anillo de salud» — fase 1 (solo acelerómetro)

**Estado al 12/12/2026.** El código está hecho y probado en la PC. No corrió todavía en el collar real
ni con datos nuestros: eso son las tareas F8 (tomas propias) y la prueba en el hardware (M-tareas de Mati).

## Qué es y qué no es

Un Oura Ring mide pulso (PPG), temperatura de la piel y movimiento en el dedo. El collar de NiceCatch
tiene **solo el MPU‑6050 en el cuello**. Con eso armamos las métricas que salen del movimiento. Las que
necesitan pulso o temperatura quedan para una fase 2 con otro sensor y **no se presentan como hechas**.

| Métrica | Fase 1 (hoy, MPU‑6050) | Cómo |
|---|---|---|
| Pasos, minutos en movimiento, cadencia al caminar | Sí | Picos regulares de \|a\| (ver abajo) |
| Primer movimiento del día, racha quieta más larga | Sí | Minutos con pasos / quietos |
| Noche: acostarse, levantarse, tiempo en cama | Sí | Postura «acostada» respecto del «arriba» aprendido al caminar |
| Levantadas de noche | Sí | Acostada ≥ 30 s y después erguida ≥ 10 s = 1 levantada |
| Minutos inquietos en cama, descanso estimado | Sí, aproximado | Quietud por segundo (std de \|a\| < 15 mg) |
| Etapas de sueño (REM, profundo) | **No** | Hace falta pulso/HRV |
| Pulso en reposo, HRV, SpO2, respiración | **No** (fase 2) | Sensor PPG (p. ej. MAX30102), mejor en muñeca/dedo |
| Temperatura de la piel | **No** (fase 2) | Sensor de piel; en el cuello la afecta el ambiente |
| Distinguir parado de sentado | **No** | En el cuello los dos son «erguido» |

**Nada de esto es una medición médica.** Son patrones de movimiento de cada persona comparados con su
propia rutina, para que la familia note cambios (se levantó más veces, camina menos o más lento).

## Cómo funciona

1. **Collar** (`pulsera/main/activity_summary.c`, C puro): con las mismas muestras de 100 Hz que usa el
   detector de caídas arma **un resumen por minuto** de 8 bytes (movimiento medio, pasos, segundos quieto,
   postura dominante, levantadas, segundos acostada, la menor std de \|a\| del minuto, segundos con datos).
   Cada 15 minutos manda los 15 juntos por ESP‑NOW (`GL_MSG_ACTIVITY`, 132 bytes).
2. **Master**: los reenvía a IoTDA como `{"type":"activity",...}` con su hora (`rx_unix`). Sin Internet
   no los encola (las 3 ranuras grandes son para las ventanas de caída): el hueco se ve en `seq`.
3. **FunctionGraph** (`nube/nicecatch/metricas.py`): guarda los minutos por día en OBS (un objeto por
   collar y por día) y calcula las métricas del día y de la noche, la **mediana de sus últimos 14 días**
   (hacen falta 7 con datos) y los **desvíos** con reglas simples (sin «puntaje»):
   - se levantó ≥ 3 veces y 2 más que lo habitual;
   - caminó menos de la mitad de lo habitual; camina un 10 % más lento; empezó a moverse 2 h más tarde;
   - estuvo en cama 2 h más o menos que lo habitual; estuvo ≥ 3 h seguidas quieta de día.
4. **Familia**: el resumen de la mañana por Telegram suma «Movimiento de ayer» y «Para tener en cuenta».
   El agente responde «¿cómo durmió?» con la herramienta `actividad`. Opcional: aviso si de día, con el
   collar puesto, lleva N horas sin caminar (`NICECATCH_INACTIVIDAD_H`; no es una alerta de caída).

**Pasos.** Picos de \|a\| suavizado sobre su media de 1 s, de al menos 80 mg y separados 0,3–1,5 s, que
cuentan solo dentro de una racha de 6 o más con intervalos parecidos (cada uno entre 0,6× y 1,4× del
anterior). Una vez aprendido el «arriba», acostada no se cuentan pasos (girar en la cama).

**Postura.** Ángulo entre la gravedad (filtrada 0,5 s) y el «arriba». El «arriba» arranca en +X (montaje
actual) y se toma de la primera caminata, así que funciona aunque el collar quede montado en otro eje.

## Validación con FallAllD (cuello, 2292 ventanas de 20 s, 14 personas)

Mismo código C del collar, compilado en la PC (`tests_host/test_activity_summary.py`; tabla completa en
`metricas_actividad.json`). **FallAllD no trae pasos contados**: esto mide plausibilidad, no exactitud.

| Qué | Resultado |
|---|---|
| Caminar (lento y rápido, 100 ventanas) | mediana 37,5 pasos en 20 s (~112 por minuto); 96 % de las ventanas con 15 o más |
| Sin caminar (girar en la cama, ascensor, colectivo; 254 ventanas) | 0,89 pasos de más por ventana en promedio; 13 % con alguno |
| Girar acostado / acostarse | 85 % / 88 % los ve acostados al final |
| Levantarse de la cama | 88 % termina erguido |
| Caídas | 64 % termina acostado (el resto queda sentado o apoyado) |

Los umbrales (80 mg, racha de 6, 0,6×–1,4×) salieron de una búsqueda en estas mismas ventanas: caminar
contra «no camina» (colectivo, ascensor, girar acostado). Con 40 mg y racha de 4 el colectivo sumaba
~20 pasos cada 20 s.

**Limitación importante:** FallAllD son adultos jóvenes. Una persona mayor camina más suave y más lento,
y con 80 mg el collar podría **contar de menos**. Por eso la tarea F8 incluye `pasos_50_lento`, y
`modelo/calibrar_metricas.py` sugiere bajar el umbral si hace falta.

## Pruebas

| Suite | Qué prueba |
|---|---|
| `tests_host/test_activity_summary.py` (16) | Sintéticos (quieto, caminar 108 pasos, golpes sueltos, acostada → 1 levantada, pausa, montaje en otro eje) y FallAllD con mínimos |
| `tests_host/test_master_msg.c` | Línea JSON del Master, peor caso entra en el buffer, clase de subida, paquete ≤ 250 bytes |
| `nube/tests/test_metricas.py` (34) | 15 días sintéticos: métricas, base de 14 días, desvíos, texto, aprendiendo, datos incompletos, aviso de inactividad, FunctionGraph de punta a punta, herramienta del agente |
| `modelo/test_calibrar_metricas.py` (8) | El análisis de F8 con tomas sintéticas |

## Costo

Collar: unos cálculos por muestra y ~200 bytes de RAM. Radio: 1 paquete de 132 bytes cada 15 min.
IoTDA: 96 mensajes por día por collar. OBS: un objeto de ~60 KB por día; una lectura/escritura cada
15 min y ~17 lecturas una vez por día para el resumen. Dentro del presupuesto.

## Pendiente

- **F8 (Flor):** tomas del grupo «Métricas» y `python modelo/calibrar_metricas.py`. Con eso se ajustan
  los umbrales y se decide si «collar sin puesto» se puede separar de «duerme quieta».
- **En el collar (Mati):** compilar y flashear; ver las líneas `activity_min` por USB y un paquete
  `activity` en IoTDA. El firmware nuevo no se compiló con ESP‑IDF todavía (acá no hay ESP‑IDF).
- **Nube:** subir la versión de FunctionGraph con `metricas.py` (v13) y configurar
  `NICECATCH_RESUMEN_HORA` (y, si se quiere, `NICECATCH_INACTIVIDAD_H`).
- **Una semana de uso real** para que la base de 14 días tenga sentido (antes dice «aprendiendo su rutina»).
- **Fase 2 (después del 10/01):** PPG y temperatura; ahí sí pulso en reposo, HRV, SpO2.

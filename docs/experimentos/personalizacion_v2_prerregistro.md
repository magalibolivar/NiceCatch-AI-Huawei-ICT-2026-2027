# Experimento de personalización v2 — prerregistro (08/12/2026, antes de correrlo)

Pregunta: ¿NiceCatch aprende de los errores de una persona (etiquetas de alertas y caídas no avisadas)
y mejora en esa persona **sin empeorar**, con la compuerta adentro del ciclo?

Correcciones respecto del piloto (v1), por la auditoría metodológica:
- Validación cruzada de 2 pliegues por persona (adaptar en A, evaluar en B, y al revés): cada toma se evalúa
  una vez; nada de semillas solapadas.
- Dos particiones: **repeticiones** (el mismo hábito se repite) y **actividades nuevas** (lo que se evalúa no se vio).
- Condiciones de etiquetas: **limpias** (100 % de caídas no avisadas reportadas), **ruidosas y asimétricas**
  (10 % «no sé» descartadas; 15 % de las caídas con alerta etiquetadas «no fue caída»; 30 % de caídas no avisadas
  reportadas) y **envenenadas** (etiquetas al revés: control de que la compuerta frena).
- Control placebo: ajuste fino sin etiquetas de la persona (solo repaso de datos globales).
- Compuerta del ciclo con solo datos disponibles en producción (nunca B):
  G1 global: sobre ventanas de otras personas que no se usaron en el repaso, la candidata no pierde más de 1
     caída que el modelo actual detectaba (pareado) ni suma más de 1 falsa alarma;
  G2 la persona: no pierde ninguna caída etiquetada/reportada de A que el modelo actual detectaba;
  G3 sanidad: la candidata no colapsa (desvío de sus probabilidades en A > 0,05).
  Si no pasa, se queda el modelo actual (M0). «Ingenuo» = desplegar siempre.
- Ruido entre corridas: el modelo global se entrena con 2 semillas para 4 personas; la diferencia pareada entre
  semillas es el piso de ruido.

Métodos: M0 global (umbral 0,5) · M1 umbral por persona elegido en A · M2 ajuste fino con alertas etiquetadas +
negativas implícitas · M3 solo falsas alarmas (negativos difíciles) · M4 = M2 + caídas no avisadas reportadas ·
P placebo. Regla del sistema siempre: collar O IA.

Métrica en B (por ensayo): caídas perdidas nuevas y falsas alarmas nuevas respecto de M0 (pareado), y netos;
IC 95 % por bootstrap de personas.

Criterios de aceptación (fijados antes de correr):
- **A1 seguridad**: con compuerta, en todas las condiciones, ninguna persona pierde más de 1 caída de B que M0
  detectaba, y el total de caídas perdidas nuevas no supera el piso de ruido entre corridas.
- **A2 la compuerta sirve**: con etiquetas envenenadas, la compuerta frena al menos el 90 % de las candidatas que
  en B pierden 1 caída o más.
- **A3 beneficio**: algún método con compuerta mejora a M0 en B (menos falsas alarmas o más caídas detectadas,
  neto) con IC 95 % que excluye 0, con etiquetas limpias y en la partición por repeticiones.
- **A4 robustez**: el beneficio de A3 se mantiene (mismo signo) con etiquetas ruidosas.
- **A5 placebo**: el placebo no mejora (si mejora, el beneficio no viene de las etiquetas).

Qué se puede afirmar según el resultado:
- A1+A2+A3+A4+A5: «aprende de los errores de cada persona sin empeorar» (en FallAllD, caídas simuladas).
- A1+A2 sin A3: «no empeora y frena etiquetas malas»; NO «aprende de sus errores».
- Falla A1: la compuerta no alcanza; no se habilita la personalización.
EOF
echo ok
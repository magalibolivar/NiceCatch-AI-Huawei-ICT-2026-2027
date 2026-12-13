"""
Segundo disparador de ventanas para la IA (referencia en Python de pulsera/main/ai_trigger.c).

Problema: 99 de 733 caídas de FallAllD no generan ventana de caída con la máquina de estados del collar
(sin caída libre clara, impacto a más de 1,2 s, pico chico). Sin ventana, la IA no puede verlas.

Este disparador NO alarma por reglas: solo agrega ventanas que la IA evalúa con un umbral más alto (0,9).
Dos reglas, a 100 Hz, causales salvo una espera fija de 0,7 s (el collar igual espera 2,5 s de ventana):
  A) sombra de la máquina de estados con caída libre < 0,7 g (3 muestras) y 2 s de espera hasta el impacto
     (>= 2,2 g); tras un impacto queda ocupada 2,5 s, igual que la máquina real;
  B) impacto >= 2,5 g con giro >= 150 °/s en +-0,5 s, sin exigir caída libre; el impacto es el pico de los
     0,2 s siguientes; después ignora 2,5 s.
Se descarta todo candidato a <= 1 s (100 muestras) de un impacto de la máquina real (ya tiene ventana) o
de otro candidato ya emitido. Sin esa supresión el disparador B genera ~7 veces más ventanas.

Evaluación (auditoría independiente, selección anidada por persona, FallAllD cuello, 14 personas):
recall 82,8 % -> 94,0 % (+11,2 pp [9,4; 13,0]); falsas alarmas 26 (v1) -> 42 tomas ADL; +15 ventanas/h ADL.
Ver docs/experimentos/segundo_disparador.md.
"""
from __future__ import annotations

import numpy as np

HZ = 100
WARMUP = 200            # muestras (2 s), como la máquina real
FF_G, FF_MIN = 0.7, 3
WATCH = 200             # 2 s de espera tras la caída libre
IMPACT_G = 2.2
BUSY = 250              # 2,5 s de confirmación
B_IMPACT_G, B_GYRO_DPS = 2.5, 150.0
B_GYRO_HALF = 50        # +-0,5 s
B_PEAK = 20             # el pico de los 0,2 s siguientes
B_START = 200
SUPPRESS = 100          # 1 s
DELAY = B_GYRO_HALF + B_PEAK  # espera antes de poder decidir la regla B


def candidates(svm: np.ndarray, gyro: np.ndarray, base_idx) -> list[int]:
    """Índices de impacto de las ventanas extra, en el orden en que el collar los emitiría.
    svm: módulo de la aceleración [g]; gyro: módulo del giro [°/s]; base_idx: impactos de la máquina real."""
    n = len(svm)
    out: list[int] = []
    base = sorted(int(b) for b in base_idx)
    # A) sombra de la máquina
    a: list[int] = []
    state, ff, deadline, busy_until = "warm", 0, 0, 0
    for i in range(n):
        s = svm[i]
        if state == "warm":          # la máquina pasa a IDLE en la muestra 200 y mira desde la 201
            if i == WARMUP:
                state = "idle"
            continue
        if state == "busy":          # se resuelve en la muestra impacto+250 y mira desde la siguiente
            if i == busy_until:
                state = "idle"
            continue
        if state == "idle":
            ff = ff + 1 if s < FF_G else 0
            if ff >= FF_MIN:
                ff, state, deadline = 0, "ff", i + WATCH
        elif state == "ff":
            if s >= IMPACT_G:
                a.append(i)
                state, busy_until = "busy", i + BUSY
            elif i >= deadline:
                state = "idle"
    # B) impacto fuerte con giro
    b: list[int] = []
    i = B_START
    while i < n:
        lo, hi = max(0, i - B_GYRO_HALF), min(n, i + B_GYRO_HALF)
        if svm[i] >= B_IMPACT_G and gyro[lo:hi].max() >= B_GYRO_DPS:
            j = i + int(np.argmax(svm[i:min(n, i + B_PEAK)]))
            b.append(j)
            i = j + BUSY
        else:
            i += 1
    # Supresión de 1 s, en orden de impacto (A antes que B si coinciden)
    for j in sorted(a + b):
        if any(abs(j - x) <= SUPPRESS for x in base):
            continue
        if any(abs(j - x) <= SUPPRESS for x in out):
            continue
        out.append(j)
    return out


def from_signal(sig: np.ndarray, base_idx) -> list[int]:
    """sig: (n, 6) ax, ay, az [g], gx, gy, gz [°/s]."""
    svm = np.sqrt((sig[:, :3].astype(np.float64) ** 2).sum(axis=1))
    gyro = np.sqrt((sig[:, 3:].astype(np.float64) ** 2).sum(axis=1))
    return candidates(svm, gyro, base_idx)

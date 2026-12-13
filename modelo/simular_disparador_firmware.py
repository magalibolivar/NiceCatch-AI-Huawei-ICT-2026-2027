"""
Simula, muestra por muestra, cómo el firmware del collar integra el segundo disparador con la máquina de estados
y la captura de ventanas, y mide sobre FallAllD cuántas ventanas del disparador llegan de verdad a la IA.

Por qué existe: la auditoría A2 (11/12/2026) encontró que el firmware descartaba la ventana del disparador si la
máquina tenía un impacto pendiente o estaba mandando su ventana. El 93,7 % de caídas detectadas se había medido
con la referencia Python, sin ese descarte. Este script mide las dos versiones del firmware:

  descarte   firmware hasta el 11/12: window_capture_on_ai_trigger() devuelve false si la radio está ocupada.
  cola       firmware desde el 11/12: el candidato espera en una cola (WINDOW_CAPTURE_TRIGGER_QUEUE) y sale cuando
             se libera la radio, si sus muestras siguen en el anillo (WINDOW_CAPTURE_RING_SAMPLES).

Modelo del lazo (pulsera/main/hello_world_main.c), en cada muestra k:
  1. la máquina de estados: IMPACT_DETECTED en c.impact_idx marca un impacto pendiente; la resolución en
     c.resolved_idx arranca la ventana de la máquina (reemplaza a la que se esté mandando);
  2. el disparador emite el candidato j en k = j + 249;
  3. window_capture_service(): un fragmento por vuelta; una ventana tarda SEND vueltas.
Cuenta como entregada toda ventana del disparador que arranca (la IA del collar la copia al arrancar).

Métricas (las mismas que docs/experimentos/segundo_disparador_firmware.json): una caída se detecta si el collar
la confirmó, si alguna ventana de la máquina tiene p >= 0,5 o si alguna ventana del disparador entregada tiene p >= 0,9 (red entrenada sin
esa persona, demo/data/cnn_pliegues_fallalld.npz; con --base loso, las de la máquina salen de
demo/data/loso_probs_fallalld.npz). Falsas alarmas: ensayos de actividad cotidiana con alguna alerta.

Uso: python modelo/simular_disparador_firmware.py [npz de FallAllD] [--json salida.json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (HERE, ROOT / "nube", ROOT / "nube" / "entrenamiento", ROOT / "demo"):
    sys.path.insert(0, str(p))

import disparador_ia as DIS  # noqa: E402
import state_machine as SM  # noqa: E402
from exportar_demo import cargar_pliegues, prob_pliegue  # noqa: E402
from train_model import FALL_CENTER, FALL_TOL, POST, PRE, as_collar_window, load_npz_parts  # noqa: E402

SEND = 22          # vueltas que tarda en salir una ventana (22 fragmentos, uno por vuelta)
WIN_PRE = 150      # GL_WINDOW_PRE_SAMPLES
MARGIN = 32        # muestras de margen para que el anillo no se pise mientras se manda (window_capture.c)


def leer_cfg_firmware() -> tuple[int, int]:
    """Anillo y cola tal como están en pulsera/main/window_capture.h."""
    h = (ROOT / "pulsera" / "main" / "window_capture.h").read_text(encoding="utf-8")
    import re
    ring = int(re.search(r"#define WINDOW_CAPTURE_RING_SAMPLES (\d+)u", h).group(1))
    m = re.search(r"#define WINDOW_CAPTURE_TRIGGER_QUEUE (\d+)u", h)
    return ring, int(m.group(1)) if m else 0


def simular(n: int, cands, trig: list[int], modo: str, ring: int, cola_max: int) -> set[int]:
    """Devuelve los j del disparador cuya ventana arrancó."""
    imp = {c.impact_idx: c for c in cands}
    res = {c.resolved_idx: c for c in cands if c.resolved_idx >= 0}
    emit = {j + 249: j for j in trig}
    pending = False
    send_until = -1           # la radio manda hasta esta vuelta inclusive
    cola: list[int] = []
    entregadas: set[int] = set()
    for k in range(n):
        if k in imp:
            pending = True
        if k in res:
            if pending:
                send_until = k + SEND - 1
            pending = False
        if k in emit:
            j = emit[k]
            libre = not pending and k > send_until
            if modo == "descarte":
                if libre:
                    entregadas.add(j)
                    send_until = k + SEND - 1
            else:
                if len(cola) < cola_max:
                    cola.append(j)
        if modo == "cola" and cola and not pending and k > send_until:
            j = cola.pop(0)
            written = k + 1
            if written - (j - WIN_PRE) + MARGIN <= ring:
                entregadas.add(j)
                send_until = k + SEND   # arranca en esta vuelta; el primer fragmento sale en la próxima
            # si no, las muestras ya no están: se pierde (el firmware lo cuenta y lo registra)
    return entregadas


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("npz", nargs="?", type=Path, default=Path(os.environ.get(
        "NICECATCH_FALLALLD", ROOT / "dataset" / "convertido" / "fallalld_neck_full_100hz.npz")))
    ap.add_argument("--json", type=Path, default=ROOT / "docs" / "experimentos" / "segundo_disparador_integracion.json")
    ap.add_argument("--base", choices=["pliegues", "loso"], default="pliegues",
                    help="probabilidades de las ventanas de la máquina: redes por persona (como el 93,7 %%) o LOSO")
    a = ap.parse_args(argv)
    ring, cola_max = leer_cfg_firmware()
    d = load_npz_parts(a.npz)
    sig_all = d["sig"].copy()
    sig_all[:, :, 3:] = np.clip(sig_all[:, :, 3:], -500, 500)
    subj, act = d["subject"], d["activity"]
    z = np.load(ROOT / "demo" / "data" / "loso_probs_fallalld.npz")
    pl = cargar_pliegues(ROOT / "demo" / "data" / "cnn_pliegues_fallalld.npz")
    prob_by_t: dict[int, list[float]] = {}
    for t, p in zip(z["t"], z["prob_cnn"]):
        prob_by_t.setdefault(int(t), []).append(float(p))

    modos = {"python": None, "descarte": "descarte", "cola": "cola"}
    out = {m: {"tp": 0, "fn": 0, "fp": 0, "ventanas": 0} for m in modos}
    base = {"tp": 0, "fn": 0, "fp": 0}
    total_trig = 0
    for t, s in enumerate(sig_all):
        n = len(s)
        cands = SM.run(s, 100, stop_on_confirm=False).candidates
        es_caida = 101 <= act[t] <= 135
        # base: la máquina confirma, o la IA ve caída en alguna ventana de la máquina (umbral 0,5)
        if a.base == "pliegues":
            probs = []
            for c in cands:
                w, pre = as_collar_window(s, c.impact_idx)
                if len(w) < PRE + POST:
                    w = np.concatenate([w, np.repeat(w[-1:], PRE + POST - len(w), 0)])
                probs.append(prob_pliegue(pl[int(subj[t])], w, pre))
        else:
            probs = prob_by_t.get(t, [])
        base_alerta = any(c.confirmed for c in cands) or any(p >= 0.5 for p in probs)
        s64 = s.astype(np.float64)
        svm = np.sqrt((s64[:, :3] ** 2).sum(1))
        gyro = np.sqrt((s64[:, 3:] ** 2).sum(1))
        trig = [j for j in DIS.candidates(svm, gyro, [c.impact_idx for c in cands]) if j + 250 <= n]
        total_trig += len(trig)
        p_trig = {}
        for j in trig:
            w, pre = as_collar_window(s, j)
            if len(w) < PRE + POST or int(subj[t]) not in pl:
                continue
            p_trig[j] = prob_pliegue(pl[int(subj[t])], w, pre)
        for m, modo in modos.items():
            ent = set(trig) if modo is None else simular(n, cands, trig, modo, ring, cola_max)
            out[m]["ventanas"] += len(ent)
            alerta = base_alerta or any(p_trig.get(j, 0.0) >= 0.9 for j in ent)
            if es_caida:
                out[m]["tp" if alerta else "fn"] += 1
            else:
                out[m]["fp"] += int(alerta)
        if es_caida:
            base["tp" if base_alerta else "fn"] += 1
        else:
            base["fp"] += int(base_alerta)
    for m in list(out) + ["base"]:
        r = out.get(m, base)
        r["recall"] = round(r["tp"] / (r["tp"] + r["fn"]), 4)
    res = {"anillo_muestras": ring, "cola": cola_max, "ventanas_disparador": total_trig,
           "base_sin_disparador": base, "con_disparador": out,
           "nota": "python = referencia sin integración (la cifra de segundo_disparador_firmware.json); "
                   "descarte = firmware hasta el 11/12; cola = firmware desde el 11/12"}
    a.json.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

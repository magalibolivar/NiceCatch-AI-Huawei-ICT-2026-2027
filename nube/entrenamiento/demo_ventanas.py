"""
Arma nicecatch/demo_ventanas.json: unas pocas ventanas reales de FallAllD (dataset público) en el mismo
formato que manda el Master, para probar en Huawei Cloud el camino completo sin collar
(evento de prueba {"accion": "demo_ventana", "muestra": "<nombre>"}).

Cada muestra guarda de dónde sale (persona, actividad, repetición, muestra del impacto) y qué
decide el modelo empaquetado (v1) y, si se pasa --candidata, una versión candidata (para la sombra).

Uso: python nube/entrenamiento/demo_ventanas.py --data <carpeta con fallalld_neck_full_100hz*.npz> [--candidata cnn.json]
"""
import argparse
import base64
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
NUBE = HERE.parent
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE.parent / "modelo"))
sys.path.insert(0, str(HERE))

import state_machine as SM  # noqa: E402
from nicecatch.cnn import CnnModel  # noqa: E402
from train_model import FALL_CENTER, FALL_TOL, HZ, as_collar_window, load_npz_parts  # noqa: E402

ACC, GYR = 4096, 65.5


def message(w: np.ndarray, pre: int, confirmed: bool) -> dict:
    counts = np.concatenate([np.round(w[:, :3] * ACC), np.round(w[:, 3:] * GYR)], 1)
    counts = np.clip(counts, -32768, 32767).astype("<i2")
    return {"type": "window", "id": 1, "outcome": "fall_confirmed" if confirmed else "false_alarm_not_still",
            "hz": HZ, "pre": int(pre), "n": int(len(w)), "accel_lsb_per_g": ACC, "gyro_lsb_per_dps": GYR,
            "data": base64.b64encode(counts.tobytes()).decode()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--candidata", type=Path)
    ap.add_argument("--out", type=Path, default=NUBE / "nicecatch" / "demo_ventanas.json")
    a = ap.parse_args()
    d = load_npz_parts(a.data / "fallalld_neck_full_100hz.npz")
    sig_all = d["sig"].copy()
    sig_all[:, :, 3:] = np.clip(sig_all[:, :, 3:], -500, 500)
    v1 = CnnModel()
    cand = CnnModel(a.candidata) if a.candidata else None
    pool = []
    for t, s in enumerate(sig_all):
        is_fall_trial = 101 <= d["activity"][t] <= 135
        for c in SM.run(s, HZ, stop_on_confirm=False).candidates:
            w, pre = as_collar_window(s, c.impact_idx)
            if len(w) < 400 or pre < 60:
                continue
            msg = message(w, pre, c.confirmed)
            fall = bool(is_fall_trial and abs(c.impact_idx - FALL_CENTER) <= FALL_TOL)
            p1 = float(v1.predict_window(w, pre))
            pc = float(cand.predict_window(w, pre)) if cand else None
            pool.append(dict(t=t, fall=fall, confirmed=bool(c.confirmed), p_v1=p1, p_cand=pc, mensaje=msg,
                             origen={"dataset": "FallAllD (cuello)", "persona": int(d["subject"][t]),
                                     "actividad": int(d["activity"][t]), "repeticion": int(d["trial"][t]),
                                     "impacto_muestra": int(c.impact_idx)}))
    rng = np.random.default_rng(0)

    def pick(name, cond, desc, key=None):
        xs = [x for x in pool if cond(x)]
        if not xs:
            print(f"(sin muestra para {name})")
            return None
        x = max(xs, key=key) if key else xs[int(rng.integers(len(xs)))]
        return name, {**{k: x[k] for k in ("fall", "confirmed", "p_v1", "p_cand", "origen", "mensaje")}, "que_muestra": desc}

    chosen = [
        pick("caida_confirmada_collar", lambda x: x["fall"] and x["confirmed"], "caída que confirman las reglas del collar"),
        pick("caida_rescatada_ia", lambda x: x["fall"] and not x["confirmed"] and x["p_v1"] >= 0.95,
             "caída que las reglas descartan y la IA ve con p >= 0,95 (urgente)"),
        pick("caida_dudosa_ia", lambda x: x["fall"] and not x["confirmed"] and 0.5 <= x["p_v1"] < 0.95,
             "caída que solo ve la IA con 0,5 <= p < 0,95 (a verificar)"),
        pick("caida_no_detectada", lambda x: x["fall"] and not x["confirmed"] and x["p_v1"] < 0.2,
             "caída que ni las reglas ni la IA avisan (para reportar con /no_detectada)"),
        pick("falsa_alarma_ia", lambda x: not x["fall"] and not x["confirmed"] and x["p_v1"] >= 0.5,
             "actividad normal que la IA confunde con caída (para etiquetar «No fue caída»)"),
        pick("actividad_normal", lambda x: not x["fall"] and not x["confirmed"] and x["p_v1"] < 0.05,
             "actividad normal sin alerta"),
    ]
    if cand:
        chosen.append(pick("desacuerdo_v1_candidata", lambda x: (x["p_v1"] >= 0.5) != (x["p_cand"] >= 0.5),
                           "ventana donde v1 y la candidata deciden distinto (para ver la sombra)",
                           key=lambda x: abs(x["p_v1"] - x["p_cand"])))
    out = {"nota": "Ventanas reales del dataset público FallAllD (sensor en el cuello) cuantizadas como el collar. "
                   "Solo para demostraciones y pruebas sin hardware.",
           "ventanas": dict(c for c in chosen if c)}
    a.out.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    for k, v in out["ventanas"].items():
        print(f"{k:26s} caída={v['fall']!s:5s} collar={v['confirmed']!s:5s} v1={v['p_v1']:.3f} "
              f"cand={v['p_cand'] if v['p_cand'] is None else round(v['p_cand'], 3)}  {v['origen']}")
    print(f"{a.out} ({a.out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()

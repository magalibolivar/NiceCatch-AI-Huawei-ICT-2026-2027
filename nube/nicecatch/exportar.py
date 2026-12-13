"""
Exportación de eventos etiquetados para reentrenar (paso 4 del ciclo de aprendizaje).

Junta lo que pasó en las casas (historial de decisiones con su señal cruda) con lo que dijeron las
personas (etiquetas de los contactos y caídas no detectadas) y arma el conjunto que lee
`entrenamiento/train_cnn_mindspore.py` (ventanas_etiquetadas.npz: W, y, g) más un informe.

Reglas (conservadoras: ante la duda, la ventana NO se usa):
- «Fue caída» -> 1, «No fue caída» -> 0, «No sé» -> no se usa. Vale la última etiqueta de cada incidente.
- La ventana de un incidente es la decisión del modelo que lo abrió (ref) o la que se le sumó como nota
  (ai_ref). Un incidente sin ventana (SOS, collar sin ventana) no aporta datos: se cuenta aparte.
- «Estoy bien» del portador NO es «no fue caída»: no se usa como etiqueta.
- Caída no detectada: se toma la ventana candidata (o del mismo dispositivo) más cercana a la hora
  reportada, dentro de `missed_window_s`; si no hay ninguna, es una caída sin ventana (no se puede
  aprender de ella con este modelo; se cuenta para el informe).
- Si una misma ventana queda con etiquetas opuestas (p. ej. «no fue caída» y después reportada como
  caída no detectada), se descarta y se cuenta como conflicto.
- Negativas implícitas (ventanas sin alerta y sin reporte) solo si se piden y si tienen más de
  `implicit_after_s` de antigüedad (para dar tiempo a que alguien reporte una caída).

No toca el modelo: el resultado entra a un entrenamiento en ModelArts que pasa por la compuerta.
"""

from __future__ import annotations

import io
import json

import numpy as np

from .cnn import align_window
from .window import decode_window

LABEL_VALUE = {"fall": 1, "not_fall": 0}


def _window_array(rec: dict) -> np.ndarray | None:
    s = rec.get("senal") or {}
    if not s.get("data"):
        return None
    msg = {"type": "window", **s}
    try:
        w = decode_window(msg)
    except (ValueError, KeyError, TypeError):
        return None
    return align_window(w["signal"], int(s.get("pre", 150)))


def export_labeled(records: list[dict], state: dict, *, missed_window_s: float = 300.0,
                   implicit_negatives: bool = False, implicit_after_s: float = 7 * 86400,
                   now: float | None = None) -> dict:
    """records: historial (dicts); state: estado del escalador (incidents + feedback).
    Devuelve {"W", "y", "g", "meta", "report"}."""
    decisions = {r["id"]: r for r in records if r.get("type") == "decision"}
    incidents = state.get("incidents", {})
    feedback = sorted(state.get("feedback", []), key=lambda f: f.get("t", 0))
    report = {"etiquetas": 0, "etiquetas_no_se": 0, "incidentes_sin_ventana": 0, "ventana_ilegible": 0,
              "respuestas_portador_no_usadas": 0, "no_detectadas": 0, "no_detectadas_sin_ventana": 0,
              "conflictos": 0, "negativas_implicitas": 0}
    labels: dict[str, tuple[int, str, dict]] = {}   # window record id -> (y, fuente, detalle)
    conflicts: set[str] = set()

    def put(rid: str, yv: int, source: str, info: dict):
        if rid in conflicts:
            return
        if rid in labels and labels[rid][0] != yv:
            conflicts.add(rid)
            labels.pop(rid)
            return
        labels[rid] = (yv, source, info)

    # 1) etiquetas de contactos: la última por incidente
    last_label: dict[str, dict] = {}
    for fb in feedback:
        if fb.get("type") == "label" and fb.get("incident"):
            last_label[fb["incident"]] = fb
        elif fb.get("type") == "wearer_response":
            report["respuestas_portador_no_usadas"] += 1
    for inc_id, fb in last_label.items():
        report["etiquetas"] += 1
        if fb.get("value") not in LABEL_VALUE:
            report["etiquetas_no_se"] += 1
            continue
        inc = incidents.get(inc_id, {})
        rid = next((r for r in (fb.get("ai_ref"), inc.get("ai_ref"), fb.get("ref"), inc.get("ref"))
                    if r in decisions), None)
        if rid is None:
            report["incidentes_sin_ventana"] += 1
            continue
        put(rid, LABEL_VALUE[fb["value"]], "etiqueta",
            {"incident": inc_id, "by": fb.get("by"), "t": fb.get("t"), "kind": inc.get("kind")})

    # 2) caídas no detectadas
    for fb in feedback:
        if fb.get("type") != "missed_fall":
            continue
        report["no_detectadas"] += 1
        t0 = fb.get("t_approx")
        cands = [decisions[c] for c in fb.get("candidates", []) if c in decisions]
        if not cands and t0 is not None:
            cands = [r for r in decisions.values() if r.get("device") == fb.get("device")]
        cands = [r for r in cands if t0 is not None and abs(r["t"] - t0) <= missed_window_s and r.get("senal")]
        if not cands:
            report["no_detectadas_sin_ventana"] += 1
            continue
        best = min(cands, key=lambda r: abs(r["t"] - t0))
        put(best["id"], 1, "no_detectada", {"by": fb.get("by"), "t_approx": t0, "note": fb.get("note", "")})

    report["conflictos"] = len(conflicts)

    # 3) negativas implícitas (opcional)
    if implicit_negatives and now is not None:
        reported_devices_t = [(f.get("device"), f.get("t_approx")) for f in feedback if f.get("type") == "missed_fall"]
        for rid, r in decisions.items():
            if rid in labels or rid in conflicts or not r.get("senal"):
                continue
            if r.get("action") != "no_alert" or now - r["t"] < implicit_after_s:
                continue
            if any(d == r.get("device") and t is not None and abs(r["t"] - t) <= 6 * 3600 for d, t in reported_devices_t):
                continue
            labels[rid] = (0, "implicita", {})
            report["negativas_implicitas"] += 1

    W, y, g, meta = [], [], [], []
    for rid, (yv, source, info) in sorted(labels.items(), key=lambda kv: decisions[kv[0]]["t"]):
        r = decisions[rid]
        w = _window_array(r)
        if w is None:
            report["ventana_ilegible"] += 1
            continue
        W.append(w); y.append(yv); g.append(f"propio:{r.get('device')}")
        meta.append({"record": rid, "t": r["t"], "device": r.get("device"), "y": yv, "fuente": source,
                     "probabilidad": r.get("probability"), "modelo": r.get("model_version"), **info})
    report["ventanas"] = len(W)
    report["caidas"] = int(sum(y))
    return {"W": np.asarray(W, np.float32).reshape(-1, 400, 6), "y": np.asarray(y, int), "g": np.asarray(g),
            "meta": meta, "report": report}


def to_npz_bytes(exp: dict) -> bytes:
    buf = io.BytesIO()
    np.savez_compressed(buf, W=exp["W"], y=exp["y"], g=exp["g"],
                        meta=np.array(json.dumps(exp["meta"], ensure_ascii=False)))
    return buf.getvalue()

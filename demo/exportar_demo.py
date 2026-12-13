"""
Arma los ejemplos de la demo sin hardware (demo/index.html) a partir de señales reales.

Por cada ejemplo escribe demo/data/ejemplo_<fuente>_<caso>.json con:
  - la ventana de 4 s tal como la manda el collar (400 muestras a 100 Hz, 6 ejes, impacto en la 150);
  - las derivadas que se grafican (módulo de la aceleración, módulo del giro, inclinación) y los
    4 canales que ve la red (a 50 Hz);
  - qué decidió la máquina de estados (modelo/state_machine.py) y por qué (cada regla);
  - las probabilidades de la IA (árboles, red de MindSpore, promedio) y de dónde salen
    (validación dejando a la persona afuera = held-out, o modelo desplegado);
  - opcional: la probabilidad del modelo ajustado (ver --ajustado);
  - la decisión de la política (nube/nicecatch/policy.py decide()).
Y además demo/data/indice.json y demo/data/ejemplos.js (el mismo contenido en una variable
global, para que index.html ande abriéndolo con doble clic: file:// no deja usar fetch).

Casos que busca:
  a  caída que las reglas descartan y la IA detecta
  b  actividad cotidiana que la IA actual marca como caída (falsa alarma)
  c  caída que las reglas confirman (y la IA coincide)
  d  actividad cotidiana con impacto, sin alerta
  e  caída para la que el collar no genera ventana y que el segundo disparador rescata (la red la ve
     con p >= 0,9 sin haber visto a esa persona: modelos por persona de data/cnn_pliegues_fallalld.npz)
La IA que decide es la red de MindSpore (v1, la que usa la nube); los árboles quedan como línea base.
Si un caso no aparece en los datos, se saltea y se avisa.

Uso (desde la raíz del repo):
  python demo/exportar_demo.py --fallalld dataset/convertido/fallalld_neck_full_100hz.npz
  python demo/exportar_demo.py --propio dataset/convertido/propio_100hz.npz        # tomas propias
  python demo/exportar_demo.py --fallalld ... --propio ...                          # las dos
Opciones: --loso (probabilidades held-out de FallAllD, por defecto demo/data/loso_probs_fallalld.npz),
--calcular-loso (si no hay archivo: árboles por LOSO con scikit-learn, unos 4 min; la red queda
desplegada), --ajustado (salida de modelo/comparar_versiones.py), --out (carpeta, por defecto demo/data).
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (ROOT / "nube", ROOT / "nube" / "entrenamiento", ROOT / "modelo", ROOT / "dataset"):
    sys.path.insert(0, str(p))

import disparador_ia as DIS  # noqa: E402
import state_machine as SM  # noqa: E402
from nicecatch.cnn import BASELINE, CHANNELS, CnnModel, align_window, channels, forward  # noqa: E402
from nicecatch.policy import AI_TRIGGER, AI_TRIGGER_THRESHOLD, ALERT_ACTIONS, decide  # noqa: E402
from nicecatch.predictor import FallModel  # noqa: E402
from train_model import (FALL_CENTER, FALL_TOL, HZ, POST, PRE, THRESHOLD, as_collar_window,  # noqa: E402
                         pad_warmup)

SCHEMA = "nicecatch-demo-ejemplo-v1"
DEFAULT_LOSO = HERE / "data" / "loso_probs_fallalld.npz"
DEFAULT_PLIEGUES = HERE / "data" / "cnn_pliegues_fallalld.npz"
DECIDE = "red"   # la IA que decide en la nube (NICECATCH_MODEL=red, v1); los árboles son la línea base
FUENTE_FALLALLD = "FallAllD, dataset público — todavía no es nuestro collar"
FUENTE_PROPIO = "Tomas propias con el collar NiceCatch (ESP32-C3 + MPU-6050)"

CASOS = {
    "a": "Caída que las reglas no reconocen y la IA sí",
    "b": "Movimiento cotidiano que engaña a la IA actual",
    "c": "Caída clara: las reglas y la IA coinciden",
    "d": "Movimiento brusco cotidiano: nadie avisa",
    "e": "Caída que el collar no ve: el segundo disparador la rescata",
}

# ---------------------------------------------------------------- actividades de FallAllD en castellano
ADL_ES = {
    1: "Empezar a aplaudir", 2: "Aplaudir", 3: "Dejar de aplaudir", 4: "Aplaudir (otra toma)",
    5: "Empezar a saludar con la mano", 6: "Saludar con la mano", 7: "Dejar de saludar", 8: "Levantar la mano",
    9: "Bajar la mano", 10: "Mano de arriba hacia abajo", 11: "Dar la mano", 12: "Golpear una mesa",
    13: "Sentarse", 14: "Pararse", 15: "Intentar pararse y no poder", 16: "Acostarse",
    17: "Darse vuelta acostado", 18: "Levantarse de la cama", 19: "Empezar a caminar", 20: "Caminar despacio",
    21: "Dejar de caminar", 22: "Caminar rápido", 23: "Tropezar (sin caerse)", 24: "Trotar despacio",
    25: "Trotar rápido", 26: "Saltar suave", 27: "Saltar fuerte", 28: "Agacharse",
    29: "Empezar a subir escaleras", 30: "Subir escaleras", 31: "Terminar de subir escaleras",
    32: "Empezar a bajar escaleras", 33: "Bajar escaleras", 34: "Terminar de bajar escaleras",
    35: "Subir escaleras rápido", 36: "Bajar escaleras rápido", 37: "Ascensor: arranca a subir",
    38: "Ascensor: frena al subir", 39: "Ascensor: arranca a bajar", 40: "Ascensor: frena al bajar",
    41: "Parado en un colectivo en marcha", 42: "Sentado en un colectivo en marcha", 43: "Empezar a trotar",
    44: "Dejar de trotar",
}
FALL_EN = {
    101: "Fall F, walking, trip", 102: "Fall F, walking, trip, rec.", 103: "Fall F, walking, slip",
    104: "Fall F, walking, slip, rec.", 105: "Fall F, walking, slip, rot.", 106: "Fall F, walking, slip, rot., rec.",
    107: "Fall B, walking, slip", 108: "Fall B, walking, slip, rec.", 109: "Fall B, walking, slip, rot.",
    110: "Fall B, walking, slip rot., rec.", 111: "Fall F, walking, syncope", 112: "Fall B, walking, syncope",
    113: "Fall L, walking, syncope", 114: "Fall, syncope, table", 115: "Fall F, try sit",
    116: "Fall F, try sit, rec.", 117: "Fall B, try sit", 118: "Fall B, try sit, rec.", 119: "Fall L, try sit",
    120: "Fall L, try sit, rec.", 121: "Fall F, jog, trip", 122: "Fall F, jog, trip, rec.", 123: "Fall F, jog, slip",
    124: "Fall F, jog, slip, rev.", 125: "Fall F, jog, slip, rot.", 126: "Fall F, jog, slip, rot., rec.",
    127: "Fall L, bed", 128: "Fall L, bed, rec.", 129: "Fall F, chair, syncope", 130: "Fall B, chair, syncope",
    131: "Fall L, chair, syncope", 132: "Fall F, syncope", 133: "Fall B, syncope", 134: "Fall L, syncope",
    135: "Fall, syncope, slide over a wall",
}
_DIR = {"F": "hacia adelante", "B": "hacia atrás", "L": "lateral"}
_PARTES = [("walking", "caminando"), ("jog", "trotando"), ("try sit", "al intentar sentarse"),
           ("bed", "desde la cama"), ("chair", "desde una silla"), ("table", "contra una mesa"),
           ("slide over a wall", "deslizándose por una pared"), ("trip", "por un tropiezo"),
           ("slip", "por un resbalón"), ("syncope", "por un desmayo"), ("rot.", "con giro"), ("rev.", "con giro"),
           ("rec.", "y se recupera")]
# Para el caso d se prefieren actividades fáciles de reconocer (orden de preferencia)
ADL_PREFERIDAS_D = [33, 36, 22, 15, 23, 24, 25, 27, 26]


def actividad_es(code: int) -> str:
    if code in ADL_ES:
        return ADL_ES[code]
    en = FALL_EN.get(code)
    if not en:
        return f"Actividad {code}"
    head, *rest = [x.strip() for x in en.split(",")]
    txt = "Caída " + _DIR.get(head.split()[-1], "") if len(head.split()) > 1 else "Caída"
    tail = ", ".join(rest)
    extras = [es for en_w, es in _PARTES if en_w in tail]
    return " ".join([txt.strip()] + extras)


def es_recuperacion(code: int) -> bool:
    return "rec." in FALL_EN.get(code, "")


# ---------------------------------------------------------------- reglas de la máquina
def reglas(c) -> list[dict]:
    cfg = SM.Config()
    return [
        {"clave": "quietud", "nombre": "Quietud después del impacto", "valor": round(c.still_fraction, 3),
         "umbral": cfg.still_min_fraction, "unidad": "fracción", "cumple": c.still_fraction >= cfg.still_min_fraction,
         "texto": f"quieta el {c.still_fraction:.0%} del tiempo (pide ≥ {cfg.still_min_fraction:.0%})"},
        {"clave": "inclinacion", "nombre": "Cambio de inclinación", "valor": round(c.tilt_change_deg, 1),
         "umbral": cfg.tilt_change_threshold_deg, "unidad": "°",
         "cumple": c.tilt_change_deg >= cfg.tilt_change_threshold_deg,
         "texto": f"se inclinó {c.tilt_change_deg:.0f}° (pide ≥ {cfg.tilt_change_threshold_deg:.0f}°)"},
        {"clave": "giro", "nombre": "Giro durante la caída", "valor": round(c.peak_gyro_dps, 1),
         "umbral": cfg.min_impact_gyro_dps, "unidad": "°/s", "cumple": c.peak_gyro_dps >= cfg.min_impact_gyro_dps,
         "texto": f"giro máximo {c.peak_gyro_dps:.0f} °/s (pide ≥ {cfg.min_impact_gyro_dps:.0f} °/s)"},
    ]


def margen_reglas(c) -> float:
    """Margen normalizado de la regla más justa (negativo si alguna falla)."""
    cfg = SM.Config()
    return min((c.still_fraction - cfg.still_min_fraction) / (1 - cfg.still_min_fraction),
               (c.tilt_change_deg - cfg.tilt_change_threshold_deg) / cfg.tilt_change_threshold_deg,
               (c.peak_gyro_dps - cfg.min_impact_gyro_dps) / cfg.min_impact_gyro_dps)


# ---------------------------------------------------------------- ventanas
def ventanas_fallalld(npz: Path) -> tuple[list[dict], np.ndarray]:
    """Las mismas ventanas y en el mismo orden que train_model.windows_fallalld (así se alinean
    con las probabilidades LOSO), pero guardando el candidato de la máquina de cada una."""
    d = np.load(npz)
    sig_all = d["sig"].copy()
    sig_all[:, :, 3:] = np.clip(sig_all[:, :, 3:], -500, 500)   # MPU-6050 a ±500 °/s
    subj, act = d["subject"], d["activity"]
    trial_no = d["trial"] if "trial" in d.files else np.zeros(len(subj), int)
    y_trial = ((act >= 101) & (act <= 135)).astype(int)
    rows, collar = [], np.zeros(len(sig_all), int)
    for t, s in enumerate(sig_all):
        cands = SM.run(s, HZ, stop_on_confirm=False).candidates
        collar[t] = int(any(c.confirmed for c in cands))
        for c in cands:
            w, pre = as_collar_window(s, c.impact_idx)
            if len(w) < PRE + POST or pre < 60:
                continue
            rows.append({
                "t": t, "cand": c, "w": w, "pre": pre, "n_cands": len(cands),
                "y": int(y_trial[t] == 1 and abs(c.impact_idx - FALL_CENTER) <= FALL_TOL),
                "es_caida": bool(y_trial[t]), "fuente": "fallalld",
                "meta": {"sujeto": int(subj[t]), "actividad": int(act[t]), "ensayo_n": int(trial_no[t]),
                         "indice_ensayo": int(t), "impacto_muestra": int(c.impact_idx)},
            })
    for r in rows:
        r["collar_trial"] = int(collar[r["t"]])
    return rows, collar


def ventanas_propio(npz: Path) -> list[dict]:
    """Igual que train_model.windows_propio, guardando el candidato y los metadatos de la toma."""
    from propio_to_nicecatch import load

    rows = []
    for t, tk in enumerate(load(npz)):
        s, pad = pad_warmup(tk["sig"])
        cs = SM.run(s, HZ, stop_on_confirm=False).candidates
        collar = int(any(c.confirmed for c in cs))
        main_idx = max(range(len(cs)), key=lambda i: cs[i].peak_impact_svm_g) if cs and tk["is_fall"] else -1
        for i, c in enumerate(cs):
            w, pre = as_collar_window(s, c.impact_idx)
            if len(w) < PRE + POST:
                w = np.concatenate([w, np.repeat(w[-1:], PRE + POST - len(w), 0)])
            rows.append({
                "t": t, "cand": c, "w": w, "pre": pre, "n_cands": len(cs), "y": int(i == main_idx),
                "es_caida": bool(tk["is_fall"]), "fuente": "propio", "collar_trial": collar,
                "meta": {"toma": str(tk["take_id"]), "participante": str(tk["participant"]),
                         "etiqueta": str(tk["label"]), "grupo": str(tk.get("group", "")),
                         "impacto_muestra": int(c.impact_idx - pad),
                         "firmware_confirmo": bool(tk.get("firmware_confirmed", 0)),
                         "firmware_ia_aviso": bool(tk.get("firmware_ai_fall", 0))},
            })
    return rows


# ---------------------------------------------------------------- modelo ajustado (opcional)
# Formato (ver demo/README.md). Un JSON con, entre otras cosas que se ignoran:
#   "ventanas": [{"toma": "P01-golpe_mesa-003", "impacto": 812, "prob_ajustado": 0.12, "esquema": "persona"},
#                {"ensayo": 690, "impacto": 973, "prob_ajustado": 0.08}, ...]
#      toma = take_id de las tomas propias; ensayo = índice del ensayo en el npz de FallAllD;
#      impacto = muestra del impacto dentro de la toma/ensayo (sin el reposo agregado al principio).
#   "verdict": {"activate": true/false, "summary": "..."}   (el de modelo/comparar_versiones.py)
#   "ajustado": {"nombre": "...", "held_out": true}         (opcional)
# o, solo para FallAllD, un arreglo alineado con las 1.732 ventanas: "prob_por_ventana": [...]
# (json o npz). Si el archivo no trae probabilidades por ventana, la demo sigue sin la versión ajustada.
_LIST_KEYS = ("ventanas", "windows", "por_ventana")
_ARRAY_KEYS = ("prob_por_ventana", "prob_ajustado", "prob_adjusted")
_IMPACT_KEYS = ("impacto", "impacto_muestra", "impact_idx")
_PROB_KEYS = ("prob_ajustado", "prob_adjusted", "ajustado", "prob", "p")


def _first(d: dict, keys):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return None


def clave(r: dict) -> tuple:
    if r["fuente"] == "propio":
        return ("toma", r["meta"]["toma"], r["meta"]["impacto_muestra"])
    return ("ensayo", r["t"], r["meta"]["impacto_muestra"])


def _clave_item(it: dict) -> tuple | None:
    imp = _first(it, _IMPACT_KEYS)
    if it.get("toma") is not None:
        return ("toma", str(it["toma"]), None if imp is None else int(imp))
    t = _first(it, ("ensayo", "indice_ensayo", "trial"))
    if t is not None:
        return ("ensayo", int(t), None if imp is None else int(imp))
    return None


def cargar_ajustado(path: Path | None, rows: list[dict], fuente: str) -> tuple[np.ndarray, dict | None]:
    """Probabilidad del modelo ajustado por ventana (NaN donde no hay) y sus metadatos (o None)."""
    prob = np.full(len(rows), np.nan)
    if path is None:
        return prob, None
    meta = {"archivo": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)}
    try:
        if path.suffix == ".npz":
            z = np.load(path)
            src = {k: z[k] for k in z.files}
        else:
            src = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(src, dict):
            raise ValueError("se esperaba un objeto JSON")
        info = src.get("ajustado")
        if isinstance(info, dict):
            meta.update({k: info[k] for k in ("nombre", "descripcion", "held_out") if k in info})
        v = src.get("verdict")
        if isinstance(v, dict) and "activate" in v:
            meta["activada"] = bool(v["activate"])
            meta["veredicto"] = str(v.get("summary", ""))
        arr = next((np.asarray(src[k], float) for k in _ARRAY_KEYS
                    if k in src and np.ndim(src[k]) == 1 and len(src[k]) == len(rows)), None)
        if arr is not None and fuente == "fallalld":
            prob[:] = arr
        items = _first(src, _LIST_KEYS)
        if isinstance(items, list):
            idx = {clave(r): i for i, r in enumerate(rows)}
            solo: dict[tuple, list[int]] = {}
            for i, r in enumerate(rows):
                solo.setdefault(clave(r)[:2], []).append(i)
            # si hay varios cortes, vale el de personas no vistas (se procesa último)
            items = sorted((it for it in items if isinstance(it, dict)), key=lambda it: it.get("esquema") == "persona")
            for it in items:
                k, p = _clave_item(it), _first(it, _PROB_KEYS)
                if k is None or p is None:
                    continue
                if k[2] is not None and k in idx:
                    prob[idx[k]] = float(p)
                elif k[2] is None and len(solo.get(k[:2], [])) == 1:
                    prob[solo[k[:2]][0]] = float(p)
        n = int(np.isfinite(prob).sum())
        if n == 0:
            print(f"aviso: {path} no trae probabilidades del modelo ajustado para las ventanas de {fuente}",
                  file=sys.stderr)
            return prob, None
        meta["ventanas_con_prob"] = n
        return prob, meta
    except Exception as exc:  # la demo sigue sin la versión ajustada
        print(f"aviso: no pude leer el modelo ajustado de {path}: {exc}", file=sys.stderr)
        return np.full(len(rows), np.nan), None


def buscar_ajustado() -> Path | None:
    """Si no se pasó --ajustado, busca la salida de modelo/comparar_versiones.py."""
    for pat in ("modelo/results_comparacion*.json", "modelo/comparar_versiones*.json", "modelo/*versiones*.json"):
        hits = sorted(glob.glob(str(ROOT / pat)))
        if hits:
            return Path(hits[0])
    return None


# ---------------------------------------------------------------- probabilidades
class Probs:
    """Probabilidades de cada ventana: held-out si hay, y las del modelo desplegado (a demanda)."""

    def __init__(self, rows, loso: dict | None, ajustado: np.ndarray, ajustado_meta: dict | None):
        self.rows = rows
        self.loso = loso
        self.adj = ajustado
        self.adj_meta = ajustado_meta
        self._trees, self._cnn, self._dep = FallModel(), CnnModel(), {}
        td = self._trees.spec.get("training_data", "")
        self.deployed_saw_propio = "propia" in td or "propio" in td

    def desplegado(self, i: int) -> dict:
        if i not in self._dep:
            r = self.rows[i]
            pa = self._trees.predict_window(r["w"], r["pre"])
            pr = self._cnn.predict_window(r["w"], r["pre"])
            self._dep[i] = {"arboles": pa, "red": pr, "promedio": (pa + pr) / 2}
        return self._dep[i]

    def principal(self, i: int) -> dict:
        """Las que se muestran: held-out donde haya, si no las del modelo desplegado."""
        dep = None
        out, origen = {}, {}
        for k in ("arboles", "red"):
            v = self.loso.get(k)[i] if self.loso and self.loso.get(k) is not None else np.nan
            if np.isfinite(v):
                out[k], origen[k] = float(v), "loso"
            else:
                dep = dep or self.desplegado(i)
                out[k] = dep[k]
                origen[k] = "desplegado_sin_ver" if self.rows[i]["fuente"] == "propio" and not \
                    self.deployed_saw_propio else "desplegado"
        out["promedio"] = (out["arboles"] + out["red"]) / 2
        return {"p": out, "origen": origen}

    def ajustado(self, i: int) -> float | None:
        v = self.adj[i]
        return float(v) if np.isfinite(v) else None


# ---------------------------------------------------------------- selección de casos
def elegir(rows, probs: Probs, caso: str, usados: set) -> int | None:
    n_win = {}
    for r in rows:
        n_win[(r["fuente"], r["t"])] = n_win.get((r["fuente"], r["t"]), 0) + 1

    def uno(i):
        return n_win[(rows[i]["fuente"], rows[i]["t"])] == 1

    def P(i):
        return probs.principal(i)["p"]

    def D(i):
        return probs.desplegado(i)

    act = lambda i: rows[i]["meta"].get("actividad", -1)  # noqa: E731
    conf = lambda i: rows[i]["cand"].confirmed  # noqa: E731
    fallas = lambda i: sum(not x["cumple"] for x in reglas(rows[i]["cand"]))  # noqa: E731
    adj_ok = lambda i: probs.ajustado(i) is not None and probs.ajustado(i) < THRESHOLD  # noqa: E731
    # «solo si las pruebas lo confirman»: si comparar_versiones.py no la activó, no se busca un caso a favor
    hay_adj = probs.adj_meta is not None and probs.adj_meta.get("activada", True)

    if caso == "a":
        base = [i for i, r in enumerate(rows) if r["y"] == 1 and r["collar_trial"] == 0 and not conf(i)]
        tiers = [
            lambda i: uno(i) and min(P(i)["arboles"], P(i)["red"]) >= 0.9 and D(i)["red"] >= 0.5
            and D(i)[DECIDE] >= 0.5 and fallas(i) == 1 and not es_recuperacion(act(i)),
            lambda i: min(P(i)["arboles"], P(i)["red"]) >= 0.5 and D(i)[DECIDE] >= 0.5,
            lambda i: P(i)[DECIDE] >= THRESHOLD,
        ]
        # la que las reglas descartan con más margen (no un caso al límite del umbral)
        score = lambda i: (margen_reglas(rows[i]["cand"]), -min(P(i)["arboles"], P(i)["red"]), rows[i]["t"])  # noqa
    elif caso == "b":
        base = [i for i, r in enumerate(rows) if not r["es_caida"] and r["collar_trial"] == 0 and not conf(i)
                and P(i)[DECIDE] >= THRESHOLD]
        tiers = ([lambda i: adj_ok(i) and uno(i), lambda i: adj_ok(i)] if hay_adj else []) + [
            lambda i: uno(i) and min(P(i)["arboles"], P(i)["red"]) >= 0.5 and D(i)["red"] >= 0.5,
            lambda i: True,
        ]
        score = lambda i: (-min(P(i)["arboles"], P(i)["red"], D(i)["red"]), rows[i]["t"])  # noqa: E731
    elif caso == "c":
        base = [i for i, r in enumerate(rows) if r["y"] == 1 and conf(i)]
        tiers = [
            lambda i: uno(i) and min(P(i)["arboles"], P(i)["red"]) >= 0.9 and D(i)[DECIDE] >= 0.5
            and not es_recuperacion(act(i)),
            lambda i: P(i)[DECIDE] >= THRESHOLD,
            lambda i: True,
        ]
        score = lambda i: (-margen_reglas(rows[i]["cand"]), -P(i)[DECIDE], rows[i]["t"])  # noqa: E731
    elif caso == "d":
        base = [i for i, r in enumerate(rows) if not r["es_caida"] and not conf(i) and r["collar_trial"] == 0
                and P(i)[DECIDE] < THRESHOLD]
        tiers = [
            lambda i: uno(i) and max(P(i)["arboles"], P(i)["red"]) < 0.05 and D(i)[DECIDE] < 0.05,
            lambda i: max(P(i)["arboles"], P(i)["red"]) < THRESHOLD,
            lambda i: True,
        ]

        def score(i):
            a = act(i)
            pref = ADL_PREFERIDAS_D.index(a) if a in ADL_PREFERIDAS_D else len(ADL_PREFERIDAS_D)
            return (pref, P(i)[DECIDE], rows[i]["t"])
    else:
        raise ValueError(caso)

    base = [i for i in base if (rows[i]["fuente"], rows[i]["t"]) not in usados]
    for tier in tiers:
        cands = [i for i in base if tier(i)]
        if cands:
            return min(cands, key=score)
    return None


# ---------------------------------------------------------------- armado del JSON
def _json_default(o):
    if isinstance(o, np.generic):
        return o.item()
    raise TypeError(f"{type(o).__name__} no es serializable")


def dumps(obj, **kw) -> str:
    return json.dumps(obj, ensure_ascii=False, default=_json_default, **kw)


def r4(a, nd):
    return np.round(np.asarray(a, float), nd).tolist()


def derivadas(w400: np.ndarray) -> dict:
    """Las mismas cuentas que nicecatch/cnn.channels, pero a 100 Hz (para graficar)."""
    acc, gyr = w400[:, :3], w400[:, 3:]
    svm = np.sqrt((acc ** 2).sum(1))
    gm = np.sqrt((gyr ** 2).sum(1))
    base = acc[:BASELINE].mean(0)
    bn = base / max(float(np.linalg.norm(base)), 1e-6)
    vert = acc @ bn
    tilt = np.degrees(np.arccos(np.clip(vert / np.maximum(svm, 1e-6), -1, 1)))
    return {"hz": HZ, "svm_g": r4(svm, 3), "giro_dps": r4(gm, 1), "inclinacion_deg": r4(tilt, 1),
            "vertical_g": r4(vert, 3)}


def decision_dict(prob: float | None, outcome: str, es_caida: bool) -> dict:
    d = decide(prob, outcome, THRESHOLD).to_dict()
    d["alerta"] = d["action"] in ALERT_ACTIONS
    d["acierta"] = d["alerta"] == es_caida
    return d


ORIGEN_TXT = {
    "loso": "validación dejando a la persona afuera (el modelo no vio a esta persona al entrenar)",
    "desplegado": "modelo desplegado (entrenado con todo FallAllD, incluida esta persona: no es held-out)",
    "desplegado_sin_ver": "modelo desplegado (entrenado solo con FallAllD: no vio estas tomas)",
    "pliegue": "red entrenada sin esta persona (la misma validación que mide el segundo disparador)",
}


def armar(caso: str, i: int, rows, probs: Probs, fuente_txt: str) -> dict:
    r = rows[i]
    c = r["cand"]
    w400 = align_window(r["w"], r["pre"]).astype(np.float64)
    outcome = "fall_confirmed" if c.confirmed else "false_alarm_not_still"
    pr = probs.principal(i)
    p = pr["p"]
    dep = probs.desplegado(i)
    adj = probs.ajustado(i)
    es_caida = bool(r["y"] == 1) if r["es_caida"] else False
    regs = reglas(c)
    fallidas = [x for x in regs if not x["cumple"]]

    m = dict(r["meta"])
    if r["fuente"] == "fallalld":
        m.update({"actividad_es": actividad_es(m["actividad"]), "actividad_en": FALL_EN.get(m["actividad"])})
        quien = f"Persona {m['sujeto']} de FallAllD"
        que = m["actividad_es"]
    else:
        quien = f"Participante {m['participante']}"
        que = m["etiqueta"].replace("_", " ")
    titulo = CASOS[caso]
    activada = (probs.adj_meta or {}).get("activada", True)
    if caso == "b" and adj is not None:
        if adj >= THRESHOLD:
            titulo += " (el modelo ajustado tampoco la corrige)"
        elif activada:
            titulo += " y no al modelo ajustado"
        else:
            titulo += " (el ajustado la corrige, pero no pasó la regla de activación)"

    reglas_txt = ("las reglas la confirmaron: " + "; ".join(x["texto"] for x in regs)) if c.confirmed else \
        ("las reglas la descartaron: " + "; ".join(x["texto"] for x in fallidas))
    resumen = f"{quien}: {que.lower() if que else ''}. El collar detectó caída libre + impacto y {reglas_txt}."

    decisiones = {
        "reglas": {"alerta": bool(c.confirmed), "acierta": bool(c.confirmed) == es_caida,
                   "resultado": outcome, "texto": reglas_txt},
        "ia_actual": {"alerta": p[DECIDE] >= THRESHOLD, "acierta": (p[DECIDE] >= THRESHOLD) == es_caida,
                      "prob": round(p[DECIDE], 4), "umbral": THRESHOLD},
        "ia_ajustada": None if adj is None else {"alerta": adj >= THRESHOLD,
                                                  "acierta": (adj >= THRESHOLD) == es_caida, "prob": round(adj, 4)},
        "politica_final": decision_dict(p[DECIDE], outcome, es_caida),
        "politica_ajustada": None if adj is None else decision_dict(adj, outcome, es_caida),
        # el collar solo, sin Internet: reglas o su propia red (edge_ai.c, misma red que la nube)
        "collar_sin_internet": {"alerta": bool(c.confirmed or p["red"] >= THRESHOLD),
                                "acierta": bool(c.confirmed or p["red"] >= THRESHOLD) == es_caida},
    }
    return {
        "schema": SCHEMA,
        "id": f"{r['fuente']}_{caso}",
        "caso": caso,
        "titulo": titulo,
        "resumen": resumen,
        "fuente": {"tipo": r["fuente"], "texto": fuente_txt, **m},
        "verdad": {"es_caida": es_caida,
                   "texto": ("Caída (simulada en laboratorio)" if r["fuente"] == "fallalld" else "Caída (actuada)")
                   if es_caida else "Actividad cotidiana, no es caída"},
        "senal": {"hz": HZ, "n": int(len(w400)), "pre": PRE, "ejes": ["ax", "ay", "az", "gx", "gy", "gz"],
                  "unidades": ["g", "g", "g", "°/s", "°/s", "°/s"],
                  "muestras": np.concatenate([np.round(w400[:, :3], 4), np.round(w400[:, 3:], 2)], 1).tolist()},
        "derivadas": derivadas(w400),
        "canales_red": {"hz": HZ // 2, "nombres": CHANNELS,
                        "valores": [r4(ch, 3) for ch in channels(w400)]},
        "maquina_estados": {
            "resultado": outcome, "confirmada": bool(c.confirmed), "reglas": regs,
            "svm_max_g": round(c.peak_impact_svm_g, 2), "giro_max_dps": round(c.peak_gyro_dps, 1),
            "inclinacion_deg": round(c.tilt_change_deg, 1), "quietud": round(c.still_fraction, 3),
            "impactos_en_la_toma": int(r["n_cands"]),
            "caida_libre_g": SM.Config().freefall_svm_threshold_g, "impacto_g": SM.Config().impact_svm_threshold_g,
            "ventana_confirmacion_s": SM.Config().confirm_window_ms / 1000,
        },
        "disparador": None,
        "ia": {
            "umbral": THRESHOLD, "decide": DECIDE,
            "arboles": round(p["arboles"], 4), "red": round(p["red"], 4), "promedio": round(p["promedio"], 4),
            "origen": pr["origen"],
            "held_out": all(o in ("loso", "desplegado_sin_ver") for o in pr["origen"].values()),
            "origen_texto": {k: ORIGEN_TXT[o] for k, o in pr["origen"].items()},
            "desplegado": {k: round(v, 4) for k, v in dep.items()},
            "ajustado": None if adj is None else {"prob": round(adj, 4), **(probs.adj_meta or {})},
        },
        "decisiones": decisiones,
    }


def cargar_loso(path: Path | None, rows, calcular: bool) -> tuple[dict | None, str]:
    n = len(rows)
    if path is not None and path.exists():
        z = np.load(path)
        if len(z["y"]) != n or not np.array_equal(z["t"], [r["t"] for r in rows]) \
                or not np.array_equal(z["y"], [r["y"] for r in rows]):
            sys.exit(f"{path} no corresponde a estas ventanas (¿otro npz o cambió la máquina de estados?)")
        rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        return {"arboles": z["prob_gbm"], "red": z["prob_cnn"]}, f"{rel}"
    if calcular:
        return None, "calcular"
    return None, "sin LOSO"


# ---------------------------------------------------------------- caso e: segundo disparador
def cargar_pliegues(path: Path | None) -> dict | None:
    """Redes entrenadas dejando afuera a cada persona (la validación del segundo disparador)."""
    if path is None or not path.exists():
        return None
    z = np.load(path)
    out: dict[int, dict] = {}
    for k in z.files:
        s, name = k.split("__", 1)
        out.setdefault(int(s[1:]), {})[name] = z[k].astype(np.float32)
    return out


def prob_pliegue(P: dict, w: np.ndarray, pre: int) -> float:
    ch = (channels(align_window(w, pre)) - P["mean"][:, None]) / P["std"][:, None]
    return float(1.0 / (1.0 + np.exp(-forward(P, ch))))


def es_num(v: float, nd: int = 1) -> str:
    return f"{v:.{nd}f}".replace(".", ",")


def regla_disparador(svm: np.ndarray, j: int) -> str:
    """A si hubo caída libre (< 0,7 g, 3 muestras) en los 2 s previos; si no, B (impacto con giro)."""
    lo = max(0, j - DIS.WATCH)
    run = 0
    for v in svm[lo:j]:
        run = run + 1 if v < DIS.FF_G else 0
        if run >= DIS.FF_MIN:
            return "A"
    return "B"


def ventanas_disparador(npz: Path, pliegues: dict) -> list[dict]:
    """Caídas de FallAllD sin ventana de la máquina cerca del momento de la caída, con ventana del segundo
    disparador ahí. Guarda la probabilidad de la red que no vio a esa persona y la del modelo desplegado."""
    d = np.load(npz)
    sig_all = d["sig"].copy()
    sig_all[:, :, 3:] = np.clip(sig_all[:, :, 3:], -500, 500)
    subj, act = d["subject"], d["activity"]
    trial_no = d["trial"] if "trial" in d.files else np.zeros(len(subj), int)
    cnn = CnnModel()
    rows = []
    for t, s in enumerate(sig_all):
        if not 101 <= act[t] <= 135 or int(subj[t]) not in pliegues:
            continue
        cands = SM.run(s, HZ, stop_on_confirm=False).candidates
        if any(abs(c.impact_idx - FALL_CENTER) <= FALL_TOL for c in cands):
            continue   # la máquina ya le da ventana: no es lo que rescata el disparador
        svm = np.sqrt((s[:, :3].astype(np.float64) ** 2).sum(1))
        gyro = np.sqrt((s[:, 3:].astype(np.float64) ** 2).sum(1))
        for j in DIS.candidates(svm, gyro, [c.impact_idx for c in cands]):
            if abs(j - FALL_CENTER) > FALL_TOL:
                continue
            w, pre = as_collar_window(s, j)
            if len(w) < PRE + POST or pre < 60:
                continue
            lo = max(0, j - PRE)
            rows.append({
                "t": t, "j": j, "w": w, "pre": pre, "n_cands": len(cands), "regla": regla_disparador(svm, j),
                "p_ho": prob_pliegue(pliegues[int(subj[t])], w, pre),
                "p_dep": float(cnn.predict_window(w, pre)),
                "svm_min_pre": float(svm[lo:j].min()), "svm_pico": float(svm[j]),
                "giro_pico": float(gyro[max(0, j - DIS.B_GYRO_HALF):j + DIS.B_GYRO_HALF].max()),
                "meta": {"sujeto": int(subj[t]), "actividad": int(act[t]), "ensayo_n": int(trial_no[t]),
                         "indice_ensayo": int(t), "impacto_muestra": int(j)},
            })
    return rows


def elegir_disparador(rows: list[dict], usados: set) -> int | None:
    """La caída rescatada más clara: held-out y desplegado >= 0,9, sin recuperación, preferentemente
    regla B (sin caída libre: lo que la máquina no puede ver)."""
    base = [i for i, r in enumerate(rows) if ("fallalld", r["t"]) not in usados]
    tiers = [
        lambda r: r["p_ho"] >= AI_TRIGGER_THRESHOLD and r["p_dep"] >= AI_TRIGGER_THRESHOLD
        and not es_recuperacion(r["meta"]["actividad"]) and r["regla"] == "B",
        lambda r: r["p_ho"] >= AI_TRIGGER_THRESHOLD and r["p_dep"] >= AI_TRIGGER_THRESHOLD,
        lambda r: r["p_ho"] >= AI_TRIGGER_THRESHOLD,
    ]
    for tier in tiers:
        c = [i for i in base if tier(rows[i])]
        if c:
            return min(c, key=lambda i: (-min(rows[i]["p_ho"], rows[i]["p_dep"]), rows[i]["t"]))
    return None


def armar_disparador(i: int, rows: list[dict], fuente_txt: str) -> dict:
    r = rows[i]
    w400 = align_window(r["w"], r["pre"]).astype(np.float64)
    m = dict(r["meta"])
    m.update({"actividad_es": actividad_es(m["actividad"]), "actividad_en": FALL_EN.get(m["actividad"])})
    cfg = SM.Config()
    if r["regla"] == "B":
        porque = (f"no hubo caída libre (la aceleración no bajó de {es_num(cfg.freefall_svm_threshold_g)} g: mínimo "
                  f"{es_num(r['svm_min_pre'], 2)} g), así que la máquina de estados ni empezó a mirar")
        regla_txt = (f"regla B: impacto de {es_num(r['svm_pico'])} g (pide ≥ {es_num(DIS.B_IMPACT_G)} g) con giro de "
                     f"{r['giro_pico']:.0f} °/s (pide ≥ {DIS.B_GYRO_DPS:.0f} °/s), sin exigir caída libre")
    else:
        porque = (f"la caída libre y el impacto no encajaron en las reglas de la máquina "
                  f"(caída libre < {es_num(cfg.freefall_svm_threshold_g)} g e impacto ≥ "
                  f"{es_num(cfg.impact_svm_threshold_g)} g dentro de su espera)")
        regla_txt = (f"regla A: caída libre < {es_num(DIS.FF_G)} g y un impacto de {es_num(r['svm_pico'])} g "
                     f"dentro de los {DIS.WATCH / HZ:.0f} s siguientes")
    p, pd = r["p_ho"], r["p_dep"]
    es_caida = True
    reglas_txt = "el collar no generó ninguna ventana para este impacto: " + porque
    resumen = (f"Persona {m['sujeto']} de FallAllD: {m['actividad_es'].lower()}. Sin el segundo disparador esta "
               f"caída no llega a la IA: {porque}. El segundo disparador manda la ventana ({regla_txt}) y la "
               f"red la ve con {es_num(p * 100)} % (alerta desde 90 %).")
    pol = decision_dict(p, AI_TRIGGER, es_caida)
    return {
        "schema": SCHEMA, "id": "fallalld_e", "caso": "e", "titulo": CASOS["e"], "resumen": resumen,
        "fuente": {"tipo": "fallalld", "texto": FUENTE_FALLALLD, **m},
        "verdad": {"es_caida": True, "texto": "Caída (simulada en laboratorio)"},
        "senal": {"hz": HZ, "n": int(len(w400)), "pre": PRE, "ejes": ["ax", "ay", "az", "gx", "gy", "gz"],
                  "unidades": ["g", "g", "g", "°/s", "°/s", "°/s"],
                  "muestras": np.concatenate([np.round(w400[:, :3], 4), np.round(w400[:, 3:], 2)], 1).tolist()},
        "derivadas": derivadas(w400),
        "canales_red": {"hz": HZ // 2, "nombres": CHANNELS, "valores": [r4(ch, 3) for ch in channels(w400)]},
        "maquina_estados": {
            "resultado": "sin_ventana", "confirmada": False, "reglas": [], "motivo": porque,
            "svm_max_g": round(r["svm_pico"], 2), "giro_max_dps": round(r["giro_pico"], 1),
            "inclinacion_deg": None, "quietud": None, "impactos_en_la_toma": int(r["n_cands"]),
            "caida_libre_g": cfg.freefall_svm_threshold_g, "impacto_g": cfg.impact_svm_threshold_g,
            "ventana_confirmacion_s": cfg.confirm_window_ms / 1000,
        },
        "disparador": {"regla": r["regla"], "texto": regla_txt, "umbral": AI_TRIGGER_THRESHOLD,
                       "resultado": AI_TRIGGER},
        "ia": {
            "umbral": AI_TRIGGER_THRESHOLD, "decide": DECIDE, "arboles": None, "red": round(p, 4), "promedio": None,
            "origen": {"red": "pliegue"}, "held_out": True,
            "origen_texto": {"red": ORIGEN_TXT["pliegue"]},
            "desplegado": {"red": round(pd, 4)}, "ajustado": None,
        },
        "decisiones": {
            "reglas": {"alerta": False, "acierta": False, "resultado": "sin_ventana", "texto": reglas_txt},
            "ia_actual": {"alerta": p >= AI_TRIGGER_THRESHOLD, "acierta": p >= AI_TRIGGER_THRESHOLD,
                          "prob": round(p, 4), "umbral": AI_TRIGGER_THRESHOLD},
            "ia_ajustada": None, "politica_final": pol, "politica_ajustada": None,
            "collar_sin_internet": {"alerta": bool(pd >= AI_TRIGGER_THRESHOLD),
                                    "acierta": bool(pd >= AI_TRIGGER_THRESHOLD)},
        },
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fallalld", type=Path, help="npz de FallAllD (dataset/fallalld_to_nicecatch.py)")
    ap.add_argument("--propio", type=Path, help="npz de tomas propias (dataset/propio_to_nicecatch.py)")
    ap.add_argument("--loso", type=Path, default=DEFAULT_LOSO,
                    help="probabilidades LOSO de FallAllD (loso_probs.npz de train_cnn_mindspore.py)")
    ap.add_argument("--calcular-loso", action="store_true",
                    help="sin archivo LOSO: calcular la de los árboles con scikit-learn (la red queda desplegada)")
    ap.add_argument("--ajustado", type=Path, help="salida de modelo/comparar_versiones.py (json o npz)")
    ap.add_argument("--sin-ajustado", action="store_true", help="no buscar el modelo ajustado")
    ap.add_argument("--pliegues", type=Path, default=DEFAULT_PLIEGUES,
                    help="redes por persona excluida (caso e, segundo disparador); 'no' para saltearlo")
    ap.add_argument("--out", type=Path, default=HERE / "data")
    args = ap.parse_args(argv)
    if not args.fallalld and not args.propio:
        default = ROOT / "dataset" / "convertido" / "fallalld_neck_full_100hz.npz"
        if not default.exists():
            ap.error("pasá --fallalld y/o --propio")
        args.fallalld = default

    adj_path = None if args.sin_ajustado else (args.ajustado or buscar_ajustado())
    ejemplos, notas = [], []
    for fuente in ("fallalld", "propio"):
        npz = getattr(args, fuente)
        if not npz:
            continue
        print(f"Armando ventanas de {npz}…")
        if fuente == "fallalld":
            rows, _ = ventanas_fallalld(npz)
            loso, loso_src = cargar_loso(args.loso, rows, args.calcular_loso)
            if loso_src == "calcular":
                print("Calculando la validación LOSO de los árboles (unos 4 minutos)…")
                from train_model import loso_prob
                from nicecatch.features import window_features
                X = np.array([window_features(r["w"], r["pre"]) for r in rows])
                loso = {"arboles": loso_prob(X, np.array([r["y"] for r in rows]),
                                             np.array([f"fallalld:{r['meta']['sujeto']}" for r in rows])),
                        "red": None}
                loso_src = "calculada ahora (solo árboles; la red es la desplegada)"
            notas.append(f"FallAllD: probabilidades held-out de {loso_src}" if loso else
                         "FallAllD: SIN validación LOSO, se usan los modelos desplegados (vieron a estas personas)")
            fuente_txt = FUENTE_FALLALLD
        else:
            rows = ventanas_propio(npz)
            loso, fuente_txt = None, FUENTE_PROPIO
        adj, adj_meta = cargar_ajustado(adj_path, rows, fuente)
        probs = Probs(rows, loso, adj, adj_meta)
        print(f"  {len(rows)} ventanas")
        usados = set()
        for caso in "abcd":
            i = elegir(rows, probs, caso, usados)
            if i is None:
                print(f"  caso {caso} ({CASOS[caso]}): no hay ninguno en {fuente}", file=sys.stderr)
                continue
            usados.add((rows[i]["fuente"], rows[i]["t"]))
            e = armar(caso, i, rows, probs, fuente_txt)
            ejemplos.append(e)
            ia = e["ia"]
            print(f"  {e['id']}: {e['resumen'][:90]}… IA árboles {ia['arboles']:.2f} red {ia['red']:.2f} "
                  f"({'held-out' if ia['held_out'] else 'desplegado'}) → {e['decisiones']['politica_final']['action']}")
        if fuente == "fallalld":
            pl = None if str(args.pliegues) == "no" else cargar_pliegues(args.pliegues)
            if pl is None:
                print("  caso e: sin redes por persona (--pliegues), se saltea", file=sys.stderr)
            else:
                rd = ventanas_disparador(npz, pl)
                i = elegir_disparador(rd, usados)
                if i is None:
                    print("  caso e: ninguna caída rescatada con p >= 0,9", file=sys.stderr)
                else:
                    e = armar_disparador(i, rd, fuente_txt)
                    ejemplos.append(e)
                    notas.append(f"Caso e: red entrenada sin la persona evaluada ({args.pliegues.name}); "
                                 f"{len(rd)} caídas sin ventana de la máquina tienen ventana del segundo disparador")
                    print(f"  {e['id']}: {e['resumen'][:120]}… → {e['decisiones']['politica_final']['action']}")

    if not ejemplos:
        sys.exit("no se armó ningún ejemplo")
    args.out.mkdir(parents=True, exist_ok=True)
    for old in args.out.glob("ejemplo_*.json"):
        old.unlink()
    for e in ejemplos:
        (args.out / f"ejemplo_{e['id']}.json").write_text(dumps(e), encoding="utf-8")
    indice = {
        "schema": "nicecatch-demo-indice-v1",
        "generado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "umbral": THRESHOLD,
        "notas": notas,
        "ajustado": None if adj_path is None else str(adj_path),
        "ejemplos": [{"id": e["id"], "caso": e["caso"], "titulo": e["titulo"], "archivo": f"ejemplo_{e['id']}.json"}
                     for e in ejemplos],
    }
    (args.out / "indice.json").write_text(dumps(indice, indent=1), encoding="utf-8")
    js = ("// Generado por demo/exportar_demo.py: no editar a mano.\n"
          "// Los mismos datos que los .json de esta carpeta, en una variable global para que\n"
          "// index.html funcione abierto con doble clic (file:// no permite fetch).\n"
          "window.NICECATCH_DEMO = " + dumps({**indice, "ejemplos": ejemplos}) + ";\n")
    (args.out / "ejemplos.js").write_text(js, encoding="utf-8")
    # la red v1 para el navegador (modo en vivo y verificación de los ejemplos): copia de cnn.json
    spec = json.loads((ROOT / "nube" / "nicecatch" / "cnn.json").read_text(encoding="utf-8"))
    (args.out / "cnn_v1.js").write_text(
        "// Generado por demo/exportar_demo.py desde nube/nicecatch/cnn.json: no editar a mano.\n"
        "window.NICECATCH_CNN = " + json.dumps(spec, separators=(",", ":")) + ";\n", encoding="utf-8")
    print(f"Listo: {len(ejemplos)} ejemplos en {args.out} (abrí demo/index.html)")
    for n in notas:
        print("  " + n)
    return ejemplos


if __name__ == "__main__":
    main()

"""
NiceCatch: modelo de verificación de caídas y política de decisión.

Uso típico (FunctionGraph, ModelArts o el puente en modo local):

    from nicecatch import analyze_window_message
    result = analyze_window_message(linea_json_del_master)
    result["decision"]["action"]  # "alert" | "alert_collar" | "alert_ai" | "alert_unverified" | "no_alert"
"""

from __future__ import annotations

import os
from pathlib import Path

from .policy import (ALERT, ALERT_ACTIONS, ALERT_AI, ALERT_COLLAR, ALERT_UNVERIFIED, NO_ALERT, Decision,
                     alert_text, decide)
from .predictor import FallModel
from .window import decode_window

_MODEL = None
_SHADOW = None          # (versión, modelo) o None
_MODEL_VERSION = None   # versión del modelo que decide (v1 = línea base empaquetada)
_FETCH = None           # función clave_de_OBS -> bytes, para bajar versiones del registro

# Qué modelo decide (variable NICECATCH_MODEL):
#   arboles   gradient boosting sobre 17 variables (model.json)
#   red       red convolucional 1D entrenada con MindSpore (cnn.json, inferencia en numpy)
#   promedio  promedio de las dos probabilidades
# Por defecto la red: es la misma que corre en el collar (edge_ai.c) y ordena las ventanas igual que el
# promedio (AUC 0,991 las dos en la validación por persona); los árboles quedan como línea de base.
MODEL_KINDS = ("arboles", "red", "promedio")
DEFAULT_MODEL_KIND = "red"


def set_registry_fetch(fetch) -> None:
    """FunctionGraph pasa cómo leer de OBS; sin esto solo existe la línea base v1 empaquetada."""
    global _FETCH, _MODEL, _SHADOW, _MODEL_VERSION
    _FETCH = fetch
    _MODEL = _SHADOW = _MODEL_VERSION = None  # se vuelven a cargar con el registro


def approval_public_key() -> bytes | None:
    """Clave pública (DER) con la que se verifican las aprobaciones: NICECATCH_APPROVAL_PUBKEY (base64)
    o nicecatch/aprobacion_pub.der. Sin clave no se puede promover nada (falla cerrado)."""
    import base64

    env = (os.environ.get("NICECATCH_APPROVAL_PUBKEY") or "").strip()
    if env:
        return base64.b64decode(env)
    f = Path(__file__).with_name("aprobacion_pub.der")
    return f.read_bytes() if f.exists() else None


def _registry_model(version: str, need_gate: bool, need_approval: bool = False):
    from .ciclo import fetch_version
    from .cnn import CnnModel

    if _FETCH is None:
        raise ValueError("sin acceso al registro de modelos (OBS)")
    key = None
    if need_approval:
        key = approval_public_key()
        if key is None:
            raise ValueError("no hay clave pública de aprobación configurada: no se promueve ninguna versión")
    return CnnModel(fetch_version(version, _FETCH, need_gate=need_gate, approval_key=key) / "cnn.json")


def get_model():
    """El modelo que decide. NICECATCH_MODEL_VERSION=vN activa una versión promovida del registro
    (con compuerta aprobada y hashes verificados); si falta, falla o es v1, la línea base empaquetada."""
    global _MODEL, _MODEL_VERSION
    if _MODEL is None:
        from .ciclo import BASELINE_VERSION

        wanted = (os.environ.get("NICECATCH_MODEL_VERSION") or BASELINE_VERSION).strip()
        kind = os.environ.get("NICECATCH_MODEL", DEFAULT_MODEL_KIND)
        if wanted != BASELINE_VERSION and kind.strip().lower() == "red":
            try:
                _MODEL, _MODEL_VERSION = _registry_model(wanted, need_gate=True, need_approval=True), wanted
            except Exception as exc:  # cualquier problema: sigue la línea base, y queda dicho
                _MODEL = load_model(kind)
                _MODEL_VERSION = f"{BASELINE_VERSION} (no se pudo activar {wanted}: {exc})"
        else:
            _MODEL, _MODEL_VERSION = load_model(kind), BASELINE_VERSION if kind == "red" else kind
    return _MODEL


def model_version() -> str:
    get_model()
    return _MODEL_VERSION


def get_shadow():
    """La versión en sombra (NICECATCH_SHADOW_VERSION): corre en paralelo y no decide nada."""
    global _SHADOW
    wanted = (os.environ.get("NICECATCH_SHADOW_VERSION") or "").strip()
    if not wanted:
        return None
    if _SHADOW is None or _SHADOW[0] != wanted:
        try:
            _SHADOW = (wanted, _registry_model(wanted, need_gate=False), None)
        except Exception as exc:
            _SHADOW = (wanted, None, str(exc))
    return _SHADOW


def load_model(kind: str):
    from .cnn import DEFAULT_CNN, CnnModel, EnsembleModel

    kind = (kind or DEFAULT_MODEL_KIND).strip().lower()
    if kind not in MODEL_KINDS:
        raise ValueError(f"NICECATCH_MODEL tiene que ser uno de {MODEL_KINDS}, no {kind!r}")
    if kind == "arboles":
        return FallModel()
    if not DEFAULT_CNN.exists():
        raise FileNotFoundError("falta nicecatch/cnn.json: entrenar la red (train_cnn_mindspore.py)")
    if kind == "red":
        return CnnModel()
    return EnsembleModel([FallModel(), CnnModel()])


def urgent_threshold() -> float:
    """Desde qué probabilidad una alerta que solo vio la IA es urgente (NICECATCH_UMBRAL_URGENTE, 0,95)."""
    try:
        return float(os.environ.get("NICECATCH_UMBRAL_URGENTE", "0.95"))
    except ValueError:
        return 0.95


def analyze_window_message(msg, probability_override: float | None = None, use_model: bool = True) -> dict:
    """Decodifica la ventana, corre el modelo y aplica la política.

    probability_override: probabilidad que ya calculó otro servicio (por ejemplo
    ModelArts); si se pasa, no se corre el modelo local.
    """
    w = decode_window(msg)
    model = get_model()
    prob = probability_override
    error = None
    if prob is None and use_model:
        try:
            prob = model.predict_window(w["signal"], int(w["pre"]))
        except Exception as exc:  # ventana rara: decide el collar
            error = str(exc)
            prob = None
    decision = decide(prob, w.get("outcome", ""), model.threshold, urgent_threshold())
    shadow = None
    sh = get_shadow()
    if sh is not None and w.get("signal") is not None:
        version, smodel, err = sh
        if smodel is None:
            shadow = {"version": version, "error": err}
        else:
            try:
                sp = smodel.predict_window(w["signal"], int(w["pre"]))
                sd = decide(sp, w.get("outcome", ""), smodel.threshold, urgent_threshold())
                shadow = {"version": version, "probability": sp, "action": sd.action, "level": sd.level}
            except Exception as exc:  # la sombra nunca afecta la decisión
                shadow = {"version": version, "error": str(exc)}
    return {
        "model_version": model_version(),
        "shadow": shadow,
        "window_id": w.get("id"),
        "impact_ts_ms": w.get("impact_ts_ms"),
        "n": w.get("n"),
        "decision": decision.to_dict(),
        "notify": decision.notify,
        "error": error,
    }


__all__ = ["set_registry_fetch", "model_version", "get_shadow", "analyze_window_message", "decode_window", "FallModel", "decide", "alert_text", "get_model",
           "load_model", "MODEL_KINDS",
           "urgent_threshold", "Decision", "ALERT", "ALERT_COLLAR", "ALERT_AI", "ALERT_UNVERIFIED", "ALERT_ACTIONS", "NO_ALERT"]

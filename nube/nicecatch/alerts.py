"""
Cuándo se avisa, igual en el puente y en FunctionGraph (ver policy.py para la regla).

  1. El collar confirma una caída (evento fall_confirmed): se avisa YA, sin esperar a la
     IA. Así lo que confirma el collar nunca depende de la nube ni de que llegue la ventana.
  2. Llega la ventana de ese impacto (unos 0,3 s después): la IA no abre otra alerta,
     le suma una nota a la que ya salió («la IA coincide» o «la IA la ve dudosa»).
  3. Ventana de un impacto que el collar descartó: si la IA ve una caída, abre su propia
     alerta («la detectó la IA»).
  4. El SOS se maneja aparte: siempre es alerta.
  5. La IA del collar (edge_ai.c, la misma red de MindSpore) ve una caída en un impacto que
     sus reglas descartaron (evento ai_fall): se avisa YA, como en 1. Cuando llega la
     ventana, la IA de la nube suma su nota a esa alerta; aunque la vea dudosa, no la apaga.
  6. Nivel "check" (solo la IA la vio, probabilidad intermedia) y confirmación del portador
     activada (hold_s > 0): la alerta queda en espera mientras el collar le pregunta a la
     persona. Evento checkin_ok (apretó el botón: «estoy bien») -> se cierra sin avisar y queda
     la etiqueta. Evento ai_fall (no respondió) o fin de la espera -> se avisa.
"""

from __future__ import annotations

from .escalation import Escalator, kind_for_decision, window_key
from .policy import ALERT, ALERT_AI, ALERT_COLLAR, ALERT_UNVERIFIED, CHECK, COLLAR_CONFIRMED, Decision

NO_RESPONSE = "La persona no respondió al aviso del collar."

PENDING_AI = "El collar confirmó la caída. La IA la está analizando."
PENDING_EDGE = ("Las reglas del collar descartaron el impacto, pero la IA del collar lo ve como caída. "
                "La IA de la nube lo está revisando.")
# evento del collar -> (tipo de alerta, texto mientras llega la ventana)
COLLAR_ALERT_EVENTS = {"fall_confirmed": ("fall_collar_live", PENDING_AI),
                       "ai_fall": ("fall_ai_edge", PENDING_EDGE)}


def collar_key(device: str, ev: dict) -> str:
    return f"{device}:fall:{ev.get('ts_ms')}"


def on_collar_fall(esc: Escalator, device: str, ev: dict, ref: str | None = None) -> dict:
    """fall_confirmed (reglas del collar) o ai_fall (IA del collar): se avisa al instante."""
    if ev.get("event") == "ai_fall":
        held = esc.find_held(device, ev.get("ts_ms"))
        if held is not None:  # el collar preguntó y la persona no respondió: se avisa la alerta en espera
            esc.release(held["id"], NO_RESPONSE)
            return {"incident": held["id"], "duplicate": False, "alert": "collar_ai", "released": True}
    kind, detail = COLLAR_ALERT_EVENTS.get(ev.get("event"), COLLAR_ALERT_EVENTS["fall_confirmed"])
    inc = esc.open_incident(kind, device, collar_key(device, ev), detail, ref=ref,
                            extra={"collar_ts_ms": ev.get("ts_ms")})
    return {"incident": inc["id"] if inc else None, "duplicate": inc is None,
            "alert": "collar_ai" if kind == "fall_ai_edge" else "collar"}


def on_wearer_ok(esc: Escalator, device: str, ev: dict) -> dict:
    """Evento checkin_ok: la persona apretó el botón cuando el collar le preguntó."""
    held = esc.find_held(device, ev.get("ts_ms"))
    inc = esc.wearer_ok(held["id"]) if held is not None else None
    return {"incident": inc["id"] if inc else None, "cancelled": inc is not None}


def ai_note(decision: Decision) -> str:
    p = "" if decision.probability is None else f" ({decision.probability:.0%})"
    return {
        ALERT: f"🧠 La IA coincide: es una caída{p}.",
        ALERT_COLLAR: f"🧠 La IA la ve dudosa{p}: puede ser una falsa alarma (collar golpeado o soltado). "
                      "Igual confirmalo.",
        ALERT_UNVERIFIED: "🧠 La IA no pudo analizarla: vale lo que decidió el collar.",
    }.get(decision.action, decision.reason)


def edge_note(decision: Decision) -> str:
    """Nota de la IA de la nube sobre una alerta que ya dio la IA del collar."""
    p = "" if decision.probability is None else f" ({decision.probability:.0%})"
    if decision.action == ALERT_AI:
        return f"🧠 La IA de la nube coincide con la del collar: es una caída{p}."
    if decision.probability is None:
        return "🧠 La IA de la nube no pudo analizarla: vale lo que decidió el collar."
    return (f"🧠 La IA de la nube la ve dudosa{p}: puede ser una falsa alarma (collar golpeado o soltado). "
            "Igual confirmalo.")


def on_window_decision(esc: Escalator, device: str, msg: dict, decision: Decision, window_id,
                       ref: str | None = None, hold_s: float = 0.0) -> dict:
    if decision.collar_outcome != COLLAR_CONFIRMED:
        # ¿ya avisó la IA del collar por este impacto? la nube suma su nota, nunca la apaga
        inc = esc.find_collar_incident(device, msg.get("impact_ts_ms"), kinds=("fall_ai_edge",))
        if inc is not None:
            esc.annotate(inc["id"], edge_note(decision),
                         {"ai_action": decision.action, "ai_probability": decision.probability, "ai_ref": ref})
            return {"incident": inc["id"], "annotated": True}
    if decision.collar_outcome == COLLAR_CONFIRMED:
        inc = esc.find_collar_incident(device, msg.get("impact_ts_ms"), kinds=("fall_collar_live",))
        if inc is not None:
            esc.annotate(inc["id"], ai_note(decision),
                         {"ai_action": decision.action, "ai_probability": decision.probability, "ai_ref": ref})
            return {"incident": inc["id"], "annotated": True}
        # no llegó el evento del collar: la ventana abre la alerta (sigue sin silenciarse)
    if not decision.notify:
        return {"incident": None}
    detail = f"Ventana: {window_id}\n{decision.reason}"
    # solo espera lo que vio únicamente la IA con probabilidad intermedia; nunca lo del collar
    hold = hold_s if decision.level == CHECK and decision.collar_outcome != COLLAR_CONFIRMED else 0.0
    inc = esc.open_incident(kind_for_decision(decision.action), device, window_key(device, msg), detail, ref=ref,
                            extra={"ai_action": decision.action, "ai_probability": decision.probability,
                                   "ai_ref": ref, "impact_ts_ms": msg.get("impact_ts_ms"), "alert_level": decision.level},
                            hold_s=hold)
    return {"incident": inc["id"] if inc else None, "duplicate": inc is None, "held": bool(inc) and hold > 0}

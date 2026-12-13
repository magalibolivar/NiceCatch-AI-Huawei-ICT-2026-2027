"""
Política de decisión de NiceCatch: quién tiene la última palabra.

Regla: lo que el collar confirma no se silencia; la IA suma las caídas que el
collar deja pasar. Por cada ventana (un impacto que detectó el collar):

  collar confirmó   IA >= umbral   -> ALERT            (coinciden)
  collar confirmó   IA <  umbral   -> ALERT_COLLAR     (avisa igual; la IA la ve dudosa)
  collar confirmó   IA no responde -> ALERT_UNVERIFIED (avisa con lo que decidió el collar)
  collar descartó   IA >= umbral   -> ALERT_AI         (la IA rescata una caída dudosa)
  collar descartó   IA <  umbral   -> NO_ALERT         (queda registrado)
  collar descartó   IA no responde -> NO_ALERT
  segundo disparador (outcome "ai_trigger": la máquina no vio impacto; la ventana es solo para la IA)
                    IA >= max(umbral, 0,9) -> ALERT_AI;  si no, NO_ALERT (nunca alarma sin la IA)

El SOS no pasa por acá: siempre es alerta. Este camino es determinista y no
depende del agente: el agente solo informa.

Nivel de cada alerta (level):
  urgent  se avisa ya: todo lo que confirmó el collar y lo que la IA ve con
          probabilidad >= urgent_threshold (0,95 por defecto)
  check   solo la IA la vio, con probabilidad entre threshold y urgent_threshold:
          si está activada la confirmación del portador, primero suena el collar y
          se espera unos segundos a que la persona diga «estoy bien»; si no responde,
          se avisa igual. La IA nunca baja de nivel una alerta del collar.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

ALERT = "alert"
ALERT_COLLAR = "alert_collar"
ALERT_AI = "alert_ai"
ALERT_UNVERIFIED = "alert_unverified"
NO_ALERT = "no_alert"
ALERT_ACTIONS = (ALERT, ALERT_COLLAR, ALERT_AI, ALERT_UNVERIFIED)
COLLAR_CONFIRMED = "fall_confirmed"
AI_TRIGGER = "ai_trigger"
AI_TRIGGER_THRESHOLD = 0.9  # igual que AI_TRIGGER_PROB_THRESHOLD en pulsera/main/ai_trigger.h
URGENT = "urgent"
CHECK = "check"
NONE = "none"


@dataclass
class Decision:
    action: str                 # una de ALERT_ACTIONS o NO_ALERT
    probability: float | None   # salida del modelo (None si no se pudo usar)
    collar_outcome: str         # lo que decidió la máquina del collar
    reason: str
    level: str = URGENT         # URGENT, CHECK o NONE (sin alerta)

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def notify(self) -> bool:
        return self.action in ALERT_ACTIONS


def decide(probability: float | None, collar_outcome: str, threshold: float,
           urgent_threshold: float | None = None) -> Decision:
    confirmed = collar_outcome == COLLAR_CONFIRMED
    if collar_outcome == AI_TRIGGER:  # ventanas del segundo disparador: umbral más alto
        threshold = max(threshold, AI_TRIGGER_THRESHOLD)
    if probability is None:
        if confirmed:
            return Decision(ALERT_UNVERIFIED, None, collar_outcome,
                            "el collar confirmó la caída; la IA no respondió")
        return Decision(NO_ALERT, None, collar_outcome, "el collar la descartó; la IA no respondió", NONE)
    # 99,7 % no se redondea a «100 %»: la IA nunca está segura del todo
    p = f"{probability:.1%}" if 0.995 <= probability < 1 else f"{probability:.0%}"
    if confirmed and probability >= threshold:
        return Decision(ALERT, probability, collar_outcome, f"el collar y la IA coinciden: caída ({p})")
    if confirmed:
        return Decision(ALERT_COLLAR, probability, collar_outcome,
                        f"el collar confirmó la caída; la IA la ve dudosa ({p})")
    if probability >= threshold:
        level = URGENT if urgent_threshold is None or probability >= urgent_threshold else CHECK
        why = ("las reglas del collar no la vieron; el segundo disparador mandó la ventana y la IA la clasifica "
               f"como caída ({p})") if collar_outcome == AI_TRIGGER else \
            f"el collar no la confirmó, pero la IA la clasifica como caída ({p})"
        return Decision(ALERT_AI, probability, collar_outcome, why, level)
    return Decision(NO_ALERT, probability, collar_outcome,
                    f"el collar la descartó y la IA también ({p} < {threshold:.0%})", NONE)


def alert_text(decision: Decision, device: str, window_id) -> str:
    head = {
        ALERT: "🚨 Caída detectada",
        ALERT_COLLAR: "🚨 Posible caída (la confirmó el collar)",
        ALERT_AI: "🚨 Posible caída (la detectó la IA)",
        ALERT_UNVERIFIED: "🚨 Posible caída (sin verificar por la IA)",
    }.get(decision.action, "Impacto registrado, sin alerta")
    return f"{head}\nDispositivo: {device}\nVentana: {window_id}\n{decision.reason}"


def alert_trial(collar_confirmed: bool, probs, threshold: float) -> bool:
    """Para evaluar por toma: hay alerta si el collar confirmó o si alguna ventana supera el umbral."""
    return bool(collar_confirmed) or any(p is not None and p == p and p >= threshold for p in probs)

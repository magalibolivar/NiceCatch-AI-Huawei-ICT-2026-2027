"""
Escalamiento de alertas de NiceCatch.

Cuando hay que avisar (caída confirmada por la IA, caída sin verificar o SOS
del botón), se abre un *incidente*:

  1. se avisa al primer contacto, con dos botones: "Lo atiendo" y "Resuelto";
  2. si nadie toca "Lo atiendo" en `escalate_after_s` segundos, se avisa al
     siguiente contacto de la lista (y así hasta el último);
  3. si el último tampoco responde, se manda a todos "nadie confirmó";
  4. "Lo atiendo" frena el escalamiento y les avisa a los demás quién lo atiende;
     "Resuelto" cierra el incidente (el puente además resetea la alerta del collar).

Sin conexión: si un aviso no sale (sin Internet, Telegram caído), el incidente
queda "pendiente" y se reintenta cada `retry_s`; mientras está pendiente no
corre el tiempo para escalar (nadie lo vio todavía). Cuando vuelve la
conexión, el aviso sale aclarando a qué hora ocurrió.

Es determinista y no depende del modelo: el SOS siempre abre un incidente.
El estado vive en un `store` (memoria, archivo JSON u OBS) para que lo pueda
retomar otra invocación de FunctionGraph (disparador de tiempo).

Los botones mandan `ack:<id>` / `res:<id>` (Telegram limita callback_data a 64
bytes), donde <id> es un hash corto de la clave del incidente.

Tres cosas distintas que no se mezclan:
  - estado del INCIDENTE (state): held -> open -> acknowledged -> resolved | unanswered,
    o closed_wearer_ok. Solo «Resuelto» (o «estoy bien» de una alerta en espera) lo cierra.
  - respuesta del PORTADOR (wearer): ok | no_answer. «Estoy bien» dice cómo está la persona,
    no si hubo una caída.
  - CLASIFICACIÓN del evento (feedback tipo "label"): fall | not_fall | unsure, que ponen los
    contactos con los botones. Etiquetar NO cierra la alerta y se puede corregir (vale la última).

Alertas en espera (nivel "check", ver policy.py): una caída que solo vio la IA, con
probabilidad intermedia, puede abrirse "en espera" (`hold_s`) mientras el collar le pregunta
a la persona. «Estoy bien» (evento checkin_ok) -> no se escala; se manda un aviso
informativo al primer contacto (sin escalamiento) para que pueda etiquetarlo. Sin
respuesta, o al vencer la espera -> se avisa como cualquier alerta. Lo que confirma el
collar y el SOS no esperan nunca.

Retroalimentación (`feedback`): etiquetas de contactos, respuestas del portador y caídas
no detectadas que reporta un contacto (falsos negativos). Son candidatas para el próximo
entrenamiento en ModelArts: NO cambian el modelo que decide (ver nicecatch/ciclo.py).

Tiempos (`timing`): recibido en la nube, inicio de la espera, respuesta del portador,
primer aviso enviado, «Lo atiendo» y cierre; más los ms del collar (impacto y decisión).
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

OPEN = "open"
ACKNOWLEDGED = "acknowledged"
RESOLVED = "resolved"
UNANSWERED = "unanswered"
HELD = "held"                      # en espera de que la persona responda al collar (nivel "check")
CLOSED_WEARER_OK = "closed_wearer_ok"  # cerrado sin escalar: la persona respondió «estoy bien»

# botón -> clasificación que se guarda (no cierra la alerta)
LABEL_BUTTONS = {"tf": "fall", "fp": "not_fall", "uk": "unsure"}
LABEL_TOAST = {"fall": "Guardado: fue una caída. La alerta sigue abierta hasta «Resuelto».",
               "not_fall": "Guardado: no fue una caída. La alerta sigue abierta hasta «Resuelto».",
               "unsure": "Guardado: no se sabe. La alerta sigue abierta hasta «Resuelto»."}
MISSED_FALL = "missed_fall"
MAX_FEEDBACK = 1000
INFORM_WEARER_OK = True  # avisar (sin escalar) cuando la persona dijo «estoy bien»

KIND_TITLES = {
    "fall_collar_live": "🚨 Posible caída: el collar la confirmó",
    "fall_ai_edge": "🚨 Posible caída: la detectó la IA del collar (sin esperar a la nube)",
    "fall": "🚨 Caída detectada (el collar y la IA coinciden)",
    "fall_collar": "🚨 Posible caída (la confirmó el collar; la IA tiene dudas)",
    "fall_ai": "🚨 Posible caída (la detectó la IA; el collar no la confirmó)",
    "fall_unverified": "🚨 Posible caída (sin verificar por la IA)",
    "sos": "🆘 SOS: pidió ayuda con el botón del collar",
}

# send(chat_id, text, buttons) -> dict; buttons = [(etiqueta, callback_data), ...] o None
SendFn = Callable[[str, str, "list[tuple[str, str]] | None"], dict]


# Los ts_ms del collar son "ms desde que prendió": tras un reinicio se pueden
# repetir. La clave solo deduplica dentro de esta ventana.
DEDUPE_WINDOW_S = 600


def window_key(device: str, msg: dict) -> str:
    return f"{device}:window:{msg.get('impact_ts_ms')}:{msg.get('id')}"


def sos_key(device: str, msg: dict) -> str:
    return f"{device}:sos:{msg.get('ts_ms')}"


def kind_for_decision(action: str) -> str:
    return {"alert_unverified": "fall_unverified", "alert_collar": "fall_collar", "alert_ai": "fall_ai"}.get(action,
                                                                                                         "fall")


def incident_id(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]


def parse_contacts(raw) -> list[dict]:
    """Contactos en orden de escalamiento: [{"name": "Hija", "chat_id": "123"}, ...].

    Acepta la lista, un JSON con la lista o un solo chat_id (texto)."""
    if not raw:
        return []
    if isinstance(raw, str):
        raw = raw.strip()
        if raw.startswith("["):
            raw = json.loads(raw)
        else:
            return [{"name": "Contacto", "chat_id": raw}]
    contacts = []
    for i, c in enumerate(raw):
        if isinstance(c, dict) and c.get("chat_id"):
            contacts.append({"name": str(c.get("name") or f"Contacto {i + 1}"), "chat_id": str(c["chat_id"])})
    return contacts


def _hhmm(t: float) -> str:
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(os.environ.get("NICECATCH_TZ", "America/Argentina/Buenos_Aires"))
    except Exception:
        tz = timezone.utc
    return datetime.fromtimestamp(t, tz).strftime("%H:%M")


# --- Dónde se guarda el estado ---------------------------------------------------

class MemoryStore:
    def __init__(self):
        self._data: dict = {}

    def load(self) -> dict:
        return json.loads(json.dumps(self._data))

    def save(self, data: dict) -> None:
        self._data = json.loads(json.dumps(data))


class JsonFileStore:
    def __init__(self, path):
        self.path = Path(path)

    def load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def save(self, data: dict) -> None:
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)


PERMANENT_SEND_ERRORS = (400, 403)  # Telegram: chat inexistente / bot bloqueado por el contacto


class ObsStore:
    """Estado en un objeto de OBS, para FunctionGraph (que no guarda nada entre invocaciones).

    Necesita esdk-obs-python (`pip install esdk-obs-python`) y credenciales (las
    temporales de la agencia de la función sirven). SIN PROBAR contra OBS real.
    """

    def __init__(self, bucket: str, key: str, server: str, ak: str, sk: str, token: str | None = None):
        from obs import ObsClient  # esdk-obs-python

        self.bucket, self.key = bucket, key
        self.client = ObsClient(access_key_id=ak, secret_access_key=sk, security_token=token, server=server)

    def load(self) -> dict:
        resp = self.client.getObject(self.bucket, self.key, loadStreamInMemory=True)
        if resp.status == 404:  # todavía no hay estado
            return {}
        if resp.status >= 300:
            # 403/500/503: NO tomarlo como estado vacío (el save siguiente borraría incidentes y etiquetas)
            raise RuntimeError(f"OBS getObject {resp.status}: {getattr(resp, 'errorMessage', '')}")
        return json.loads(resp.body.buffer.decode("utf-8"))

    def save(self, data: dict) -> None:
        resp = self.client.putContent(self.bucket, self.key, json.dumps(data, ensure_ascii=False))
        if resp.status >= 300:
            raise RuntimeError(f"OBS putContent {resp.status}: {resp.errorMessage}")


# --- Escalador -----------------------------------------------------------------------

class Escalator:
    def __init__(self, contacts, send: SendFn, store=None, escalate_after_s: float = 120.0,
                 clock: Callable[[], float] = time.time, retry_s: float = 30.0):
        self.contacts = parse_contacts(contacts)
        self.send = send
        self.store = store or MemoryStore()
        self.escalate_after_s = float(escalate_after_s)
        self.retry_s = float(retry_s)
        self.clock = clock
        self._lock = threading.Lock()  # el puente lo usa desde dos hilos

    # -- helpers --
    def _notify(self, idx: int, text: str, buttons=None) -> dict:
        c = self.contacts[idx]
        try:
            res = self.send(c["chat_id"], text, buttons)
        except Exception as exc:  # un aviso que falla no frena el escalamiento
            res = {"sent": False, "reason": str(exc)}
        return {"to": c["name"], "chat_id": c["chat_id"], **(res or {})}

    @staticmethod
    def _buttons(inc_id: str):
        return [("✅ Lo atiendo", f"ack:{inc_id}"), ("🏁 Resuelto", f"res:{inc_id}")]

    @staticmethod
    def _label_row(inc_id: str):
        return [("🩹 Fue caída", f"tf:{inc_id}"), ("❌ No fue caída", f"fp:{inc_id}"), ("🤷 No sé", f"uk:{inc_id}")]

    def _ack_buttons(self, inc_id: str):
        """Dos filas: cerrar y, aparte, clasificar (clasificar no cierra)."""
        return [[("🏁 Resuelto", f"res:{inc_id}")], self._label_row(inc_id)]

    def _contact_name(self, chat_id) -> str | None:
        for c in self.contacts:
            if c["chat_id"] == str(chat_id):
                return c["name"]
        return None

    def _alert_text(self, inc: dict) -> str:
        title = KIND_TITLES.get(inc["kind"], "🚨 Alerta")
        lines = [title, f"Dispositivo: {inc['device']}"]
        if inc.get("detail"):
            lines.append(inc["detail"])
        if inc["level"] > 0:
            prev = ", ".join(self.contacts[i]["name"] for i in range(inc["level"]))
            lines.append(f"(Escalada: no respondió {prev})")
        if self.clock() - inc["created"] >= 60:
            lines.append(f"⏱️ Ocurrió a las {_hhmm(inc['created'])}: el aviso se demoró por falta de conexión.")
        lines.append("Tocá «Lo atiendo» si vas a ayudar.")
        return "\n".join(lines)

    def _send_alert(self, inc: dict, now: float, action: str) -> dict:
        """Avisa al contacto del nivel actual y marca si quedó pendiente."""
        h = {"t": now, "action": action, **self._notify(inc["level"], self._alert_text(inc), self._buttons(inc["id"]))}
        inc["history"].append(h)
        inc["last_attempt"] = now
        if h.get("sent") is False:
            if not inc.get("pending"):
                inc["pending_since"] = now
            inc["pending"] = True
        else:
            inc["pending"] = False
            inc["last_notified"] = now
            inc.setdefault("timing", {}).setdefault("first_notified_at", now)
        return h

    # -- API --
    def open_incident(self, kind: str, device: str, key: str, detail: str = "", ref: str | None = None,
                      extra: dict | None = None, hold_s: float = 0.0) -> dict | None:
        """Abre un incidente y avisa al primer contacto. Si la clave ya existe
        (por ejemplo el SOS repetido 3 veces con el mismo ts_ms), no hace nada.

        ref: id del registro del historial que lo originó (evento del collar, decisión del modelo o SOS).
        extra: campos que se guardan con el incidente (por ejemplo collar_ts_ms).
        hold_s: > 0 deja la alerta en espera ese tiempo (solo para alertas de nivel "check":
        el collar le pregunta a la persona); al vencer, tick() avisa."""
        if not self.contacts:
            return None
        with self._lock:
            data = self.store.load()
            incidents = data.setdefault("incidents", {})
            now = self.clock()
            inc_id = incident_id(key)
            if inc_id in incidents:
                if now - incidents[inc_id]["created"] < DEDUPE_WINDOW_S:
                    return None  # repetición del mismo aviso
                key = f"{key}@{int(now)}"  # misma clave después de un reinicio: es otro
                inc_id = incident_id(key)
            inc = {"id": inc_id, "key": key, "kind": kind, "device": device, "detail": detail, "ref": ref,
                   "state": OPEN, "level": 0, "created": now, "last_notified": now,
                   "acknowledged_by": None, "history": [], "timing": {"received_at": now}, **(extra or {})}
            if hold_s > 0:
                inc["state"] = HELD
                inc["hold_until"] = now + float(hold_s)
                inc["timing"]["hold_started_at"] = now
                inc["wearer"] = {"asked": True, "response": None}
                inc["history"].append({"t": now, "action": "hold", "until": inc["hold_until"]})
            else:
                self._send_alert(inc, now, "notify")
            incidents[inc_id] = inc
            self.store.save(data)
            return inc

    def tick(self) -> list[dict]:
        """Escala los incidentes abiertos que nadie atendió. Llamar seguido (puente)
        o con un disparador de tiempo (FunctionGraph, cada 1 min)."""
        actions = []
        with self._lock:
            data = self.store.load()
            now = self.clock()
            changed = False
            for inc in data.get("incidents", {}).values():
                if inc["state"] == HELD:
                    if now >= inc["hold_until"]:  # la persona no respondió al collar: se avisa
                        changed = True
                        self._release(inc, now, "La persona no respondió al aviso del collar.")
                        actions.append({"id": inc["id"], **inc["history"][-1]})
                    continue
                if inc["state"] != OPEN:
                    continue
                if inc.get("pending"):
                    # el aviso no salió. Si Telegram respondió que ESE contacto no se puede usar (400 chat
                    # inexistente, 403 bot bloqueado), reintentar no sirve: se pasa al siguiente. Sin red
                    # (no hubo respuesta), se reintenta y no escala: nadie lo vio todavía.
                    last = next((h for h in reversed(inc["history"]) if "sent" in h), {})
                    permanent = last.get("sent") is False and last.get("status") in PERMANENT_SEND_ERRORS
                    if permanent and inc["level"] + 1 < len(self.contacts):
                        changed = True
                        inc["level"] += 1
                        inc["pending"] = False
                        actions.append({"id": inc["id"], **self._send_alert(inc, now, "escalate_undelivered")})
                        continue
                    if now - inc.get("last_attempt", inc["created"]) >= self.retry_s:
                        changed = True
                        actions.append({"id": inc["id"], **self._send_alert(inc, now, "retry")})
                    continue
                if now - inc["last_notified"] < self.escalate_after_s:
                    continue
                changed = True
                if inc["level"] + 1 < len(self.contacts):
                    inc["level"] += 1
                    actions.append({"id": inc["id"], **self._send_alert(inc, now, "escalate")})
                else:
                    inc["state"] = UNANSWERED
                    text = (f"⚠️ Nadie confirmó la alerta de {inc['device']} "
                            f"({KIND_TITLES.get(inc['kind'], 'alerta')}). Llamen o vayan a verla.")
                    for i in range(len(self.contacts)):
                        h = {"t": now, "action": "unanswered", **self._notify(i, text, self._buttons(inc["id"]))}
                        inc["history"].append(h)
                        actions.append({"id": inc["id"], **h})
            if changed:
                self.store.save(data)
        return actions

    def acknowledge(self, inc_id: str, by: str) -> dict | None:
        return self._update(inc_id, by, ACKNOWLEDGED, "✅ {by} atiende la alerta de {device}.")

    def resolve(self, inc_id: str, by: str) -> dict | None:
        return self._update(inc_id, by, RESOLVED, "🏁 {by} marcó como resuelta la alerta de {device}.")

    def _release(self, inc: dict, now: float, why: str) -> None:
        inc.setdefault("wearer", {"asked": True})["response"] = "no_answer"
        inc["timing"]["wearer_response_at"] = now
        inc["state"] = OPEN
        inc["level"] = 0
        inc["detail"] = f"{inc.get('detail', '')}\n{why}".strip()
        inc["history"].append({"t": now, "action": "release", "why": why})
        self._send_alert(inc, now, "notify")

    def release(self, inc_id: str, why: str) -> dict | None:
        """Avisa ya una alerta en espera (por ejemplo: el collar avisó que la persona no respondió)."""
        with self._lock:
            data = self.store.load()
            inc = data.get("incidents", {}).get(inc_id)
            if inc is None or inc["state"] != HELD:
                return None
            self._release(inc, self.clock(), why)
            self.store.save(data)
            return inc

    def wearer_ok(self, inc_id: str) -> dict | None:
        """La persona dijo «estoy bien» desde el collar. Solo vale para alertas en espera
        (una ya avisada, una del collar o un SOS no se cierran así). Cierra el INCIDENTE sin
        escalar y registra la RESPUESTA del portador; la CLASIFICACIÓN queda sin definir
        (puede haber sido una caída de la que se levantó). Si INFORM_WEARER_OK, el primer
        contacto recibe un aviso informativo, sin escalamiento, para que pueda etiquetarlo."""
        with self._lock:
            data = self.store.load()
            inc = data.get("incidents", {}).get(inc_id)
            if inc is None or inc["state"] != HELD:
                return None
            now = self.clock()
            inc["state"] = CLOSED_WEARER_OK
            inc["wearer"] = {"asked": True, "response": "ok"}
            inc["timing"]["wearer_response_at"] = now
            inc["timing"]["closed_at"] = now
            inc["history"].append({"t": now, "action": "wearer_ok"})
            self._add_feedback(data, inc, "wearer_response", "ok", "portador", "collar", now)
            if INFORM_WEARER_OK and self.contacts:
                text = (f"ℹ️ Posible golpe en {inc['device']} a las {_hhmm(inc['created'])}. El collar le preguntó "
                        "y la persona respondió «estoy bien». No hace falta hacer nada.\n"
                        "Si sabés qué pasó, marcalo (ayuda a mejorar la detección):")
                inc["history"].append({"t": now, "action": "inform_wearer_ok",
                                       **self._notify(0, text, self._label_row(inc_id))})
            self.store.save(data)
            return inc

    def find_held(self, device: str, impact_ts_ms, max_delay_ms: int = 8000) -> dict | None:
        """La alerta en espera de ese impacto (la abrió la ventana; el collar avisa después)."""
        if impact_ts_ms is None:
            return None
        for inc in self.store.load().get("incidents", {}).values():
            ts = inc.get("impact_ts_ms")
            if (inc["device"] == device and inc["state"] == HELD and ts is not None
                    and abs(int(impact_ts_ms) - int(ts)) <= max_delay_ms):
                return inc
        return None

    @staticmethod
    def _add_feedback(data: dict, inc: dict | None, ftype: str, value: str, by: str, source: str, now: float,
                      extra: dict | None = None) -> dict:
        """Guarda una retroalimentación candidata. No toca el modelo: la usa el próximo entrenamiento."""
        fb = {"t": now, "type": ftype, "value": value, "by": by, "source": source}
        if inc is not None:
            fb.update({"incident": inc["id"], "device": inc["device"], "kind": inc["kind"], "ref": inc.get("ref"),
                       "ai_ref": inc.get("ai_ref"), "ai_probability": inc.get("ai_probability"),
                       "impact_ts_ms": inc.get("impact_ts_ms"), "collar_ts_ms": inc.get("collar_ts_ms")})
        fb.update(extra or {})
        items = data.setdefault("feedback", [])
        items.append(fb)
        del items[:-MAX_FEEDBACK]
        return fb

    def label(self, inc_id: str, label: str, by: str) -> dict | None:
        """Clasificación de un contacto («Fue caída», «No fue caída», «No sé»). No cierra la alerta
        ni avisa a nadie; se puede corregir (vale la última de cada evento)."""
        with self._lock:
            data = self.store.load()
            inc = data.get("incidents", {}).get(inc_id)
            if inc is None or inc["state"] == HELD:
                return None
            now = self.clock()
            self._add_feedback(data, inc, "label", label, by, "contacto", now)
            inc["classification"] = {"value": label, "by": by, "t": now}
            inc["history"].append({"t": now, "action": "label", "label": label, "by": by})
            self.store.save(data)
            return inc

    def report_missed_fall(self, device: str, t_approx: float, by: str, note: str = "",
                           candidates: list | None = None) -> dict:
        """Un contacto avisa de una caída que NiceCatch no detectó (falso negativo).
        candidates: ids de ventanas analizadas cerca de esa hora (si el collar registró algún impacto)."""
        with self._lock:
            data = self.store.load()
            fb = self._add_feedback(data, None, MISSED_FALL, "fall", by, "contacto", self.clock(),
                                    {"device": device, "t_approx": t_approx, "note": note,
                                     "candidates": list(candidates or [])})
            self.store.save(data)
            return fb

    def feedback(self, ftype: str | None = None) -> list[dict]:
        items = self.store.load().get("feedback", [])
        return [f for f in items if ftype is None or f["type"] == ftype]

    def find_collar_incident(self, device: str, impact_ts_ms, max_delay_ms: int = 8000,
                             kinds: tuple[str, ...] | None = None) -> dict | None:
        """La alerta que abrió el collar (evento fall_confirmed, o ai_fall si la detectó su IA),
        para sumarle lo que dice la IA de la nube cuando llega la ventana de ese impacto."""
        if impact_ts_ms is None:
            return None
        now = self.clock()
        for inc in self.store.load().get("incidents", {}).values():
            ts = inc.get("collar_ts_ms")
            if (inc["device"] == device and ts is not None and 0 <= ts - impact_ts_ms <= max_delay_ms
                    and (kinds is None or inc["kind"] in kinds)
                    and now - inc["created"] < DEDUPE_WINDOW_S):
                return inc
        return None

    def annotate(self, inc_id: str, note: str, fields: dict | None = None) -> dict | None:
        """Suma una nota a una alerta abierta y se la manda a quienes ya la recibieron."""
        with self._lock:
            data = self.store.load()
            inc = data.get("incidents", {}).get(inc_id)
            if inc is None:
                return None
            now = self.clock()
            inc.update(fields or {})
            inc.setdefault("notes", []).append({"t": now, "text": note})
            inc["history"].append({"t": now, "action": "note", "text": note})
            if inc["state"] != RESOLVED:
                reached = {h.get("to") for h in inc["history"]
                           if h["action"] in ("notify", "escalate", "retry", "unanswered") and h.get("sent") is not False}
                for i, c in enumerate(self.contacts):
                    if c["name"] in reached:
                        inc["history"].append({"t": now, "action": "notify_note",
                                               **self._notify(i, f"{note}\n(Alerta de {inc['device']})")})
            self.store.save(data)
            return inc

    def _update(self, inc_id, by, new_state, template) -> dict | None:
        with self._lock:
            data = self.store.load()
            inc = data.get("incidents", {}).get(inc_id)
            if inc is None or inc["state"] in (RESOLVED, HELD, CLOSED_WEARER_OK):
                return None
            if new_state == ACKNOWLEDGED and inc["state"] == ACKNOWLEDGED:
                return None  # ya lo atiende alguien
            now = self.clock()
            prev_state = inc["state"]
            inc["state"] = new_state
            if new_state == ACKNOWLEDGED:
                inc["acknowledged_by"] = by
                inc.setdefault("timing", {})["acknowledged_at"] = now
            else:
                inc.setdefault("timing", {})["closed_at"] = now
            text = template.format(by=by, device=inc["device"])
            # avisa a todos los que ya recibieron la alerta (o a todos, si ya se mandó "nadie confirmó")
            last = len(self.contacts) - 1 if prev_state == UNANSWERED else inc["level"]
            if new_state == ACKNOWLEDGED:
                buttons = self._ack_buttons(inc_id)
            elif "classification" not in inc:  # cerrada sin clasificar: se ofrece clasificarla
                buttons = [self._label_row(inc_id)]
            else:
                buttons = None
            inc["history"].append({"t": now, "action": new_state, "by": by})
            for i in range(last + 1):
                inc["history"].append({"t": now, "action": f"notify_{new_state}", **self._notify(i, text, buttons)})
            self.store.save(data)
            return inc

    def handle_callback(self, data: str, chat_id, from_name: str | None = None) -> dict:
        """Botón de Telegram. Solo cuenta si viene de un chat de la lista de contactos."""
        name = self._contact_name(chat_id)
        if name is None:
            return {"ok": False, "reason": "chat no autorizado"}
        action, _, inc_id = (data or "").partition(":")
        who = from_name or name
        if action == "ack":
            inc = self.acknowledge(inc_id, who)
        elif action == "res":
            inc = self.resolve(inc_id, who)
        elif action in LABEL_BUTTONS:
            inc = self.label(inc_id, LABEL_BUTTONS[action], who)
        else:
            return {"ok": False, "reason": "botón desconocido"}
        if inc is None:
            return {"ok": False, "reason": "el incidente ya estaba atendido o cerrado"}
        out = {"ok": True, "action": action, "incident": inc}
        if action in LABEL_BUTTONS:
            out["toast"] = LABEL_TOAST[LABEL_BUTTONS[action]]
        return out

    def get(self, inc_id: str) -> dict | None:
        return self.store.load().get("incidents", {}).get(inc_id)

    def incidents(self) -> list[dict]:
        return list(self.store.load().get("incidents", {}).values())

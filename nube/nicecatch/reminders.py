"""
Recordatorios de turnos médicos y medicación (idea de Flor).

El cuidador los carga por Telegram («recordale el turno con la cardióloga el 10/12 a las 15:30»)
y el mismo temporizador de FunctionGraph que escala las alertas (cada 1 min) los manda
a todos los contactos:

  turno        el día anterior (24 h antes) y 2 h antes
  medicacion   a la hora (se puede repetir todos los días)
  otro         a la hora

Además, si NICECATCH_RESUMEN_HORA está configurada (por ejemplo 8), a esa hora manda
un resumen del día: los recordatorios de hoy y el clima.

El estado va en su propio objeto de OBS (nicecatch/reminders.json), separado de los
incidentes, así un recordatorio nunca pisa el estado de una alerta.

Límites: solo repite el texto que cargó la familia, no interpreta dosis ni da
indicaciones médicas, y no tiene nada que ver con la detección de caídas.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Callable

TYPES = {"turno": (24 * 3600, 2 * 3600), "medicacion": (0,), "otro": (0,)}
REPEAT = {"no": None, "diario": timedelta(days=1), "semanal": timedelta(days=7)}
GRACE_S = 6 * 3600  # si la función estuvo caída, un aviso atrasado más de esto ya no se manda
DIGEST_VENTANA_H = 2  # el resumen sale entre la hora configurada y 2 h después
KEEP_AFTER_S = 3600  # un recordatorio que no se repite se borra 1 h después de su hora
MAX_ITEMS = 100
DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def guess_type(text: str) -> str:
    t = (text or "").lower()
    if any(w in t for w in ("turno", "médic", "medic", "doctor", "doctora", "consulta", "estudio", "análisis",
                            "analisis", "kinesi", "odont", "dentista", "cardi")) and not any(
            w in t for w in ("pastilla", "comprimido", "gotas", "tomar ", "medicación", "medicacion", "remedio")):
        return "turno"
    if any(w in t for w in ("pastilla", "comprimido", "gotas", "remedio", "medicación", "medicacion", "tomar ")):
        return "medicacion"
    return "otro"


class Reminders:
    def __init__(self, store, tz=None, clock: Callable[[], float] | None = None):
        self.store = store
        self.tz = tz or timezone.utc
        self.clock = clock or (lambda: time.time())

    # ------------------------------------------------------------------ fechas
    def parse_when(self, text: str) -> float:
        """'YYYY-MM-DD HH:MM' (hora local). También acepta 'DD/MM HH:MM' y 'DD/MM/YYYY HH:MM'."""
        s = (text or "").strip().replace("T", " ")
        now = datetime.fromtimestamp(self.clock(), self.tz)
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m %H:%M"):
            try:
                dt = datetime.strptime(s, fmt)
            except ValueError:
                continue
            if fmt == "%d/%m %H:%M":
                dt = dt.replace(year=now.year)
                if dt.replace(tzinfo=self.tz) < now - timedelta(days=1):
                    dt = dt.replace(year=now.year + 1)
            return dt.replace(tzinfo=self.tz).timestamp()
        raise ValueError(f"no entiendo la fecha «{text}» (usá AAAA-MM-DD HH:MM, por ejemplo 2026-12-10 15:30)")

    def fmt(self, t: float) -> str:
        dt = datetime.fromtimestamp(t, self.tz)
        return f"{DIAS[dt.weekday()]} {dt:%d/%m} a las {dt:%H:%M}"

    def _local_date(self, t: float) -> str:
        return datetime.fromtimestamp(t, self.tz).strftime("%Y-%m-%d")

    # ------------------------------------------------------------------ ABM
    def _load(self) -> dict:
        data = self.store.load() or {}
        data.setdefault("reminders", [])
        data.setdefault("seq", 0)
        return data

    def create(self, texto: str, cuando: float, tipo: str = "otro", repetir: str = "no",
               quien: str | None = None) -> dict:
        texto = " ".join((texto or "").split())[:200]
        if not texto:
            raise ValueError("falta el texto del recordatorio")
        tipo = tipo if tipo in TYPES else guess_type(texto)
        if repetir not in REPEAT:
            raise ValueError("repetir tiene que ser no, diario o semanal")
        now = self.clock()
        if cuando <= now:
            raise ValueError(f"la fecha ya pasó ({self.fmt(cuando)})")
        data = self._load()
        if len(data["reminders"]) >= MAX_ITEMS:
            raise ValueError(f"hay {MAX_ITEMS} recordatorios cargados; borrá alguno")
        data["seq"] += 1
        r = {"id": f"r{data['seq']}", "texto": texto, "cuando": cuando, "tipo": tipo, "repetir": repetir,
             "creado_por": quien, "creado": now,
             # los avisos que ya habían pasado al crearlo no se mandan (un turno cargado hoy para mañana
             # a la mañana no avisa "mañana tenés turno" a destiempo)
             "enviados": [off for off in TYPES[tipo] if off and cuando - off <= now]}
        data["reminders"].append(r)
        self.store.save(data)
        return r

    def list(self, dias: float | None = None) -> list[dict]:
        items = sorted(self._load()["reminders"], key=lambda r: r["cuando"])
        if dias is not None:
            until = self.clock() + float(dias) * 86400
            items = [r for r in items if r["cuando"] <= until or r["repetir"] != "no"]
        return items

    def delete(self, id: str) -> dict | None:
        data = self._load()
        for r in data["reminders"]:
            if r["id"] == id:
                data["reminders"].remove(r)
                self.store.save(data)
                return r
        return None

    def brief(self, r: dict) -> dict:
        out = {"id": r["id"], "texto": r["texto"], "tipo": r["tipo"], "cuando": self.fmt(r["cuando"])}
        if r["repetir"] != "no":
            out["repite"] = r["repetir"]
        if r.get("creado_por"):
            out["cargado_por"] = r["creado_por"]
        return out

    # ------------------------------------------------------------------ avisos
    def _message(self, r: dict, off: int) -> str:
        hora = datetime.fromtimestamp(r["cuando"], self.tz).strftime("%H:%M")
        if r["tipo"] == "turno" and off >= 12 * 3600:
            return f"📅 Mañana ({self.fmt(r['cuando'])}): {r['texto']}."
        if r["tipo"] == "turno":
            return f"📅 En {off // 3600} h, a las {hora}: {r['texto']}."
        if r["tipo"] == "medicacion":
            return f"💊 Son las {hora}: {r['texto']}."
        return f"🔔 Recordatorio ({hora}): {r['texto']}."

    def due(self) -> list[dict]:
        """Avisos que tocan ahora. Los marca como enviados, avanza los que se repiten y borra los vencidos."""
        now = self.clock()
        data = self._load()
        out, keep, changed = [], [], False
        for r in data["reminders"]:
            for off in TYPES.get(r["tipo"], (0,)):
                if off in r["enviados"] or now < r["cuando"] - off:
                    continue
                r["enviados"].append(off)
                changed = True
                if now - (r["cuando"] - off) <= GRACE_S:
                    out.append({"id": r["id"], "texto": self._message(r, off)})
            if now >= r["cuando"] and len(r["enviados"]) == len(TYPES.get(r["tipo"], (0,))):
                step = REPEAT.get(r["repetir"])
                if step:
                    nxt = datetime.fromtimestamp(r["cuando"], self.tz)
                    while nxt.timestamp() <= now:
                        nxt += step  # en hora local: sigue a las 8:00 aunque cambie el horario
                    r["cuando"], r["enviados"] = nxt.timestamp(), []
                    changed = True
                elif now - r["cuando"] > KEEP_AFTER_S:
                    changed = True
                    continue
            keep.append(r)
        if changed:
            data["reminders"] = keep
            self.store.save(data)
        return out

    def daily_digest(self, hour: int | None, weather_line: Callable[[], str] | None = None,
                     recordatorios: bool = True) -> str | None:
        """Resumen de la mañana, una vez por día entre `hour` y `hour` + DIGEST_VENTANA_H (hora local).
        Fuera de esa ventana no sale: si la función estuvo caída o se configuró tarde, no llega un
        «Buen día» a la noche; se manda al día siguiente."""
        if hour is None:
            return None
        now = self.clock()
        local = datetime.fromtimestamp(now, self.tz)
        if not hour <= local.hour < hour + DIGEST_VENTANA_H:
            return None
        data = self._load()
        today = self._local_date(now)
        if data.get("digest_date") == today:
            return None
        data["digest_date"] = today
        self.store.save(data)
        todays = [r for r in self.list() if self._local_date(r["cuando"]) == today]
        lines = [f"☀️ ¡Buen día! Hoy es {DIAS[local.weekday()]} {local:%d/%m}", ""]
        if not recordatorios:
            lines.pop()
        elif todays:
            lines.append("🗓️ Para hoy:")
            lines += [f"• {datetime.fromtimestamp(r['cuando'], self.tz):%H:%M} {r['texto']}" for r in todays]
        else:
            lines.append("🗓️ Sin turnos ni recordatorios cargados para hoy.")
        if weather_line:
            try:
                lines += ["", weather_line()]
            except Exception:
                pass
        return "\n".join(lines)


def deliver(items: list[dict] | list[str], contacts: list[dict], send: Callable[[str, str], dict]) -> list[dict]:
    """Manda cada aviso a todos los contactos. send(chat_id, texto) -> {"sent": bool, ...}."""
    out = []
    for item in items:
        text = item["texto"] if isinstance(item, dict) else item
        sent = [c["name"] for c in contacts if (send(c["chat_id"], text) or {}).get("sent")]
        out.append({"id": item.get("id") if isinstance(item, dict) else "resumen", "enviado_a": sent})
    return out

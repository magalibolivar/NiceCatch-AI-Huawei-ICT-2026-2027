"""
Herramientas de NiceCatch para el agente (las mismas que expone el servidor MCP).

Leen el historial (history.py) y los incidentes (escalation.py) y devuelven
datos ya calculados: el modelo de lenguaje no hace cuentas ni inventa horarios,
solo redacta a partir de esto.

Límite de diseño: ninguna herramienta decide si se manda una alerta. Las que
actúan (reconocer, cerrar, pausar, activar) solo hacen lo que pide el cuidador,
y pausar la detección exige confirmación explícita.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone, timedelta
from typing import Callable

from .escalation import ACKNOWLEDGED, HELD, OPEN, RESOLVED, UNANSWERED, CLOSED_WEARER_OK, Escalator, KIND_TITLES

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

# Eventos del collar que le importan al cuidador (los intermedios de la máquina de estados no)
MAIN_EVENTS = {"fall_confirmed", "ai_fall", "sos"}
ACTION_TEXT = {"alert": "alerta: el collar y la IA coinciden en que fue una caída",
               "alert_collar": "alerta: la confirmó el collar (la IA la veía dudosa)",
               "alert_ai": "alerta: la detectó la IA (el collar no la había confirmado)",
               "alert_unverified": "alerta sin verificar (la IA no respondió, decidió el collar)",
               "no_alert": "sin alerta (el collar y la IA la descartaron)"}
STATE_TEXT = {OPEN: "abierta, nadie la atendió todavía", ACKNOWLEDGED: "alguien la está atendiendo",
              RESOLVED: "resuelta", UNANSWERED: "nadie respondió",
              HELD: "en espera: el collar le está preguntando a la persona si está bien",
              CLOSED_WEARER_OK: "cerrada sin avisar: la persona respondió «estoy bien» en el collar"}


def _count_labels(incs) -> dict:
    """Clasificación final (la última) de cada evento etiquetado por los contactos."""
    out: dict[str, int] = {}
    for i in incs:
        c = (i.get("classification") or {}).get("value")
        if c:
            out[c] = out.get(c, 0) + 1
    return out


def _secs(a, b):
    return round(b - a, 1) if a is not None and b is not None else None


def _tz():
    name = os.environ.get("NICECATCH_TZ", "America/Argentina/Buenos_Aires")
    try:
        return ZoneInfo(name) if ZoneInfo else timezone.utc
    except Exception:
        return timezone.utc


def fmt_time(t: float | None) -> str | None:
    if t is None:
        return None
    return datetime.fromtimestamp(t, _tz()).strftime("%Y-%m-%d %H:%M:%S")


def fmt_duration(s: float | None) -> str | None:
    if s is None:
        return None
    s = int(round(s))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60} s"
    return f"{s // 3600} h {(s % 3600) // 60} min"


class NiceCatchTools:
    def __init__(self, history, escalator: Escalator | None = None,
                 send_command: Callable[[dict], bool] | None = None, clock: Callable[[], float] = time.time,
                 reminders=None, weather=None, metricas=None):
        """send_command(cmd) manda un comando al Master ({"cmd": "reset_alert"}, ...) y
        devuelve si se pudo; None si este entorno no puede (por ahora, la nube).
        reminders (reminders.Reminders), weather (weather.Weather) y metricas
        (metricas.MinutosPorDia) son opcionales."""
        self.history = history
        self.escalator = escalator
        self.send_command = send_command
        self.clock = clock
        self.reminders = reminders
        self.weather = weather
        self.metricas = metricas

    # ------------------------------------------------------------------ helpers
    def _incidents(self) -> list[dict]:
        return self.escalator.incidents() if self.escalator else []

    def _incident_for_ref(self, ref: str) -> dict | None:
        for inc in self._incidents():
            if ref in (inc.get("ref"), inc.get("ai_ref")):
                return inc
        return None

    @staticmethod
    def _response(inc: dict) -> dict:
        ack = next((h for h in inc["history"] if h["action"] == ACKNOWLEDGED), None)
        res = next((h for h in inc["history"] if h["action"] == RESOLVED), None)
        notified = []
        for h in inc["history"]:
            if (h["action"] in ("notify", "escalate", "retry") and h.get("sent") is not False
                    and h.get("to") not in notified):
                notified.append(h.get("to"))
        tm = inc.get("timing") or {}
        first = tm.get("first_notified_at")
        coll, imp = inc.get("collar_ts_ms"), inc.get("impact_ts_ms")
        return {
            "atendio": ack.get("by") if ack else None,
            # «Lo atiendo» se mide desde el primer aviso que salió (no desde que llegó a la nube)
            "tiempo_hasta_atender": fmt_duration(ack["t"] - (first or inc["created"])) if ack else None,
            "segundos_hasta_atender": round(ack["t"] - (first or inc["created"]), 1) if ack else None,
            "tiempos_s": {
                # en el reloj del collar: impacto -> decisión del collar (solo si llegaron evento y ventana)
                "deteccion_en_el_collar": round((coll - imp) / 1000, 2) if coll is not None and imp is not None
                and 0 <= coll - imp <= 10000 else None,
                "confirmacion_del_portador": _secs(tm.get("hold_started_at"), tm.get("wearer_response_at")),
                "llegada_a_la_nube_hasta_primer_aviso": _secs(tm.get("received_at"), first),
                "primer_aviso_hasta_lo_atiendo": _secs(first, tm.get("acknowledged_at")),
                "primer_aviso_hasta_cierre": _secs(first, tm.get("closed_at")),
            },
            "portador": (inc.get("wearer") or {}).get("response"),
            "clasificacion": (inc.get("classification") or {}).get("value"),
            "resolvio": res.get("by") if res else None,
            "resuelta_a_las": fmt_time(res["t"]) if res else None,
            "avisados_en_orden": notified,
            "nadie_confirmo": any(h["action"] == "unanswered" for h in inc["history"]),
            "avisos_fallidos": sum(1 for h in inc["history"] if h.get("sent") is False),
            "demora_primer_aviso": next((fmt_duration(h["t"] - inc["created"]) for h in inc["history"]
                                         if h["action"] in ("notify", "retry") and h.get("sent") is not False), None),
        }

    def _brief_incident(self, inc: dict) -> dict:
        ai = None
        if inc.get("ai_action"):
            ai = ACTION_TEXT.get(inc["ai_action"], inc["ai_action"])
            if inc.get("ai_probability") is not None:
                ai += f" (probabilidad {inc['ai_probability']:.0%})"
        elif inc["kind"] == "fall_collar_live":
            ai = "todavía sin análisis de la IA (no llegó la ventana)"
        elif inc["kind"] == "fall_ai_edge":
            ai = "la detectó la IA del collar; la de la nube todavía no la revisó"
        return {"id": inc["id"], "tipo": KIND_TITLES.get(inc["kind"], inc["kind"]), "dispositivo": inc["device"],
                "creada": fmt_time(inc["created"]), "estado": STATE_TEXT.get(inc["state"], inc["state"]),
                **({"ia": ai} if ai else {}),
                **{k: v for k, v in self._response(inc).items() if k in ("atendio", "tiempo_hasta_atender")}}

    @staticmethod
    def _brief(r: dict) -> dict:
        out = {"id": r["id"], "hora": fmt_time(r["t"]), "dispositivo": r.get("device")}
        if r["type"] == "decision":
            out.update(tipo="impacto analizado", resultado=ACTION_TEXT.get(r["action"], r["action"]),
                       probabilidad_caida=r.get("probability"))
        elif r["type"] == "event" and r.get("event") == "sos":
            out.update(tipo="SOS (botón del collar)")
        elif r["type"] == "event" and r.get("event") == "fall_confirmed":
            out.update(tipo="el collar confirmó una caída (máquina de estados, antes de la IA)")
        elif r["type"] == "event" and r.get("event") == "ai_fall":
            out.update(tipo="la IA del collar detectó una caída que sus reglas habían descartado")
        elif r["type"] == "event" and r.get("event") == "checkin_ok":
            out.update(tipo="el collar preguntó y la persona respondió «estoy bien» con el botón")
        elif r["type"] == "event":
            out.update(tipo=f"evento del collar: {r.get('event')}")
        elif r["type"] == "link":
            out.update(tipo="enlace recuperado" if r.get("paired") else "se perdió el enlace con el collar")
        elif r["type"] == "status":
            out.update(tipo="detección activada" if r.get("active") else "detección en pausa")
        elif r["type"] == "window_incomplete":
            out.update(tipo="ventana de señal incompleta (se perdió un fragmento por radio)")
        return out

    def _since(self, horas: float) -> float:
        return self.clock() - float(horas) * 3600

    # ------------------------------------------------------------------ consultas
    def listar_nodos(self) -> dict:
        """Dispositivos conocidos: último contacto, si el enlace está bien y si la detección está activa."""
        nodes: dict[str, dict] = {}
        for r in self.history.query():
            n = nodes.setdefault(r["device"], {"dispositivo": r["device"], "tipo": "collar (vía Master)",
                                               "ultimo_contacto": None, "enlace": "desconocido",
                                               "deteccion": "desconocido", "_t": 0})
            n["_t"] = max(n["_t"], r["t"])
            if r["type"] == "link":
                n["enlace"] = "conectado" if r.get("paired") else "sin enlace"
            elif r["type"] == "status":
                n["deteccion"] = "activa" if r.get("active") else "en pausa"
            elif r["type"] in ("event", "decision"):
                n["enlace"] = "conectado" if n["enlace"] == "desconocido" else n["enlace"]
        open_incs = [i for i in self._incidents() if i["state"] in (OPEN, UNANSWERED)]
        out = []
        for n in nodes.values():
            n["ultimo_contacto"] = fmt_time(n.pop("_t"))
            n["alertas_sin_atender"] = sum(1 for i in open_incs if i["device"] == n["dispositivo"])
            out.append(n)
        return {"ahora": fmt_time(self.clock()), "nodos": out}

    def eventos_recientes(self, horas: float = 24, incluir_todo: bool = False) -> dict:
        """Lo que pasó en las últimas `horas`. Por defecto: impactos analizados, SOS, enlace y pausas.
        incluir_todo=True suma los pasos intermedios de la máquina de estados del collar."""
        recs = self.history.query(since=self._since(horas))
        if not incluir_todo:
            recs = [r for r in recs if r["type"] != "event" or r.get("event") in MAIN_EVENTS]
        items = [self._brief(r) for r in recs][-50:]
        return {"desde": fmt_time(self._since(horas)), "hasta": fmt_time(self.clock()),
                "cantidad": len(items), "eventos": items}

    def detalle_evento(self, id: str) -> dict:
        """Un registro con sus valores (impacto, giro, inclinación), la probabilidad del modelo y la alerta asociada."""
        r = self.history.get(id)
        if r is None:
            return {"error": f"no existe el evento {id}"}
        out = {**self._brief(r), "registro": {k: v for k, v in r.items() if k not in ("id", "senal")}}
        if r["type"] == "decision" and r.get("impact_ts_ms") is not None:
            t0 = r["impact_ts_ms"]
            rel = [e for e in self.history.query(since=r["t"] - 120, until=r["t"] + 120, device=r["device"],
                                                 types={"event"})
                   if isinstance(e.get("ts_ms"), (int, float)) and t0 <= e["ts_ms"] <= t0 + 15000]
            out["eventos_del_collar"] = [{"evento": e.get("event"), "ts_ms": e.get("ts_ms"),
                                          "pico_impacto_g": e.get("peak_impact_svm_g"),
                                          "pico_giro_dps": e.get("peak_gyro_dps"),
                                          "cambio_inclinacion_grados": e.get("tilt_change_deg")} for e in rel]
        inc = self._incident_for_ref(r["id"])
        if inc:
            out["alerta"] = self._brief_incident(inc)
        return out

    def incidentes(self, horas: float = 168, solo_abiertos: bool = False) -> dict:
        """Alertas enviadas a los contactos (caídas y SOS) y quién las atendió."""
        since = self._since(horas)
        incs = [i for i in self._incidents() if i["created"] >= since]
        if solo_abiertos:
            incs = [i for i in incs if i["state"] in (OPEN, UNANSWERED)]
        incs.sort(key=lambda i: i["created"])
        return {"desde": fmt_time(since), "cantidad": len(incs), "incidentes": [self._brief_incident(i) for i in incs]}

    def reporte_incidente(self, id: str) -> dict:
        """Reporte de una alerta: qué la disparó, confianza del modelo, a quién se avisó, cuánto tardaron en responder
        y si el collar perdió señal cerca de ese momento."""
        inc = self.escalator.get(id) if self.escalator else None
        if inc is None:
            return {"error": f"no existe la alerta {id}"}
        out = {**self._brief_incident(inc), "detalle": inc.get("detail"), **self._response(inc)}
        origin = self.history.get(inc["ref"]) if inc.get("ref") else None
        if origin is not None:
            out["origen"] = self.detalle_evento(origin["id"])
        timeline = []
        for h in inc["history"]:
            line = {"hora": fmt_time(h["t"]), "accion": h["action"]}
            if h.get("to"):
                line["a"] = h["to"]
            if h.get("by"):
                line["por"] = h["by"]
            if h.get("sent") is False:
                line["no_se_pudo_enviar"] = h.get("reason")
            timeline.append(line)
        out["linea_de_tiempo"] = timeline
        links = self.history.query(since=inc["created"] - 600, until=inc["created"] + 600, device=inc["device"],
                                   types={"link"})
        out["cortes_de_enlace_cerca"] = [fmt_time(r["t"]) for r in links if not r.get("paired")]
        return out

    def resumen(self, dias: float = 7) -> dict:
        """Números de un período: impactos, alertas, falsas alarmas descartadas, SOS, cortes de enlace,
        pausas y tiempos de respuesta de los contactos."""
        since = self._since(dias * 24)
        recs = self.history.query(since=since)
        dec = [r for r in recs if r["type"] == "decision"]
        all_incs = [i for i in self._incidents() if i["created"] >= since]
        incs = [i for i in all_incs if i["state"] not in (HELD, CLOSED_WEARER_OK)]  # solo las que se avisaron
        resp = [self._response(i)["segundos_hasta_atender"] for i in incs]
        resp = [x for x in resp if x is not None]
        by_kind: dict[str, int] = {}
        for i in incs:
            by_kind[i["kind"]] = by_kind.get(i["kind"], 0) + 1
        return {
            "desde": fmt_time(since), "hasta": fmt_time(self.clock()),
            "impactos_analizados": len(dec),
            "alertas_collar_e_ia": sum(1 for r in dec if r["action"] == "alert"),
            "alertas_solo_collar": sum(1 for r in dec if r["action"] == "alert_collar"),
            "alertas_solo_ia": sum(1 for r in dec if r["action"] == "alert_ai"),
            "alertas_sin_verificar": sum(1 for r in dec if r["action"] == "alert_unverified"),
            "impactos_sin_alerta": sum(1 for r in dec if r["action"] == "no_alert"),
            "alertas_de_la_ia_del_collar": sum(1 for r in recs if r["type"] == "event" and r.get("event") == "ai_fall"),
            "sos": sum(1 for r in recs if r["type"] == "event" and r.get("event") == "sos"),
            "respondio_estoy_bien": sum(1 for r in recs if r["type"] == "event" and r.get("event") == "checkin_ok"),
            "cortes_de_enlace": sum(1 for r in recs if r["type"] == "link" and not r.get("paired")),
            "pausas_de_deteccion": sum(1 for r in recs if r["type"] == "status" and not r.get("active")),
            "alertas_a_contactos": len(incs),
            "cerradas_por_la_persona": sum(1 for i in all_incs if i["state"] == CLOSED_WEARER_OK),
            "etiquetas_de_contactos": _count_labels(all_incs),
            "alertas_por_tipo": {KIND_TITLES.get(k, k): v for k, v in by_kind.items()},
            "alertas_que_nadie_atendio": sum(1 for i in incs if self._response(i)["atendio"] is None
                                             and i["state"] != RESOLVED),
            "respuesta_promedio": fmt_duration(sum(resp) / len(resp)) if resp else None,
            "respuesta_mas_lenta": fmt_duration(max(resp)) if resp else None,
        }

    # ------------------------------------------------------------------ acciones
    def reportar_caida_no_detectada(self, hora: str, quien: str, detalle: str = "", dispositivo: str = "") -> dict:
        """Registra una caída que NiceCatch NO detectó (sin alerta), contada por un contacto. Sirve para
        medir y aprender de los falsos negativos. hora: HH:MM de hoy o AAAA-MM-DD HH:MM (hora local,
        aproximada). No cambia el modelo ni abre una alerta."""
        if not self.escalator:
            return {"ok": False, "error": "no hay contactos configurados"}
        t = _parse_local(hora, self.clock())
        if t is None:
            return {"ok": False, "error": "hora no válida: usar HH:MM o AAAA-MM-DD HH:MM"}
        if t > self.clock() + 60:
            return {"ok": False, "error": "la hora está en el futuro"}
        near = [r for r in self.history.query(since=t - 900, until=t + 900) if r["type"] == "decision"]
        dev = dispositivo or (near[0].get("device") if near else None) or "collar"
        fb = self.escalator.report_missed_fall(dev, t, quien, detalle, [r["id"] for r in near])
        return {"ok": True, "registrada": fmt_time(t), "dispositivo": dev,
                "impactos_registrados_cerca": len(near),
                "nota": ("El collar registró impactos cerca de esa hora: se van a revisar con esa etiqueta."
                         if near else "El collar no registró ningún impacto cerca de esa hora: "
                         "la caída no pasó el primer filtro (caída libre + impacto).")}

    def reconocer_alerta(self, id: str, quien: str) -> dict:
        """Marca una alerta como atendida por `quien` (frena el escalamiento)."""
        if not self.escalator:
            return {"ok": False, "error": "no hay contactos configurados"}
        inc = self.escalator.acknowledge(id, quien)
        return {"ok": inc is not None, "alerta": self._brief_incident(inc) if inc else None,
                "error": None if inc else "no existe, ya la atiende alguien o ya está resuelta"}

    def cerrar_alerta(self, id: str, quien: str) -> dict:
        """Marca una alerta como resuelta y apaga la alerta del collar (reset_alert)."""
        if not self.escalator:
            return {"ok": False, "error": "no hay contactos configurados"}
        inc = self.escalator.resolve(id, quien)
        if inc is None:
            return {"ok": False, "error": "no existe o ya estaba resuelta"}
        return {"ok": True, "alerta": self._brief_incident(inc), "collar_reseteado": self._cmd({"cmd": "reset_alert"})}

    def pausar_nodo(self, confirmar: bool = False) -> dict:
        """Pausa la detección de caídas del collar. Mientras está en pausa NO detecta caídas (el SOS sigue andando).
        Sin confirmar=True no hace nada: devuelve la advertencia para mostrarle al cuidador."""
        if not confirmar:
            return {"ok": False, "necesita_confirmacion": True,
                    "advertencia": "Con la detección en pausa el collar no avisa si hay una caída. "
                                   "El botón SOS sigue funcionando. ¿Confirmás que la pause?"}
        return {"ok": self._cmd({"cmd": "set_active", "value": False}) is True, "deteccion": "en pausa (pedido)"}

    def activar_nodo(self) -> dict:
        """Activa la detección de caídas del collar."""
        return {"ok": self._cmd({"cmd": "set_active", "value": True}) is True, "deteccion": "activa (pedido)"}

    # ------------------------------------------------------------------ día a día (recordatorios y clima)
    def crear_recordatorio(self, texto: str, fecha_hora: str, tipo: str = "", repetir: str = "no",
                           quien: str | None = None) -> dict:
        """Carga un recordatorio que el bot manda a todos los contactos. fecha_hora en hora local,
        'AAAA-MM-DD HH:MM'. tipo: turno (avisa el día anterior y 2 h antes), medicacion u otro (avisan a la hora).
        repetir: no, diario o semanal. Solo si el cuidador lo pide."""
        if self.reminders is None:
            return {"ok": False, "error": "los recordatorios no están configurados"}
        try:
            when = self.reminders.parse_when(fecha_hora)
            r = self.reminders.create(texto, when, tipo or "", repetir or "no", quien)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        avisos = {"turno": "el día anterior y 2 h antes", "medicacion": "a la hora", "otro": "a la hora"}[r["tipo"]]
        return {"ok": True, "recordatorio": self.reminders.brief(r), "avisa": avisos,
                "a_quien": [c["name"] for c in self.escalator.contacts] if self.escalator else []}

    def listar_recordatorios(self, dias: float = 30) -> dict:
        """Recordatorios cargados para los próximos `dias` (los que se repiten aparecen siempre)."""
        if self.reminders is None:
            return {"error": "los recordatorios no están configurados"}
        items = [self.reminders.brief(r) for r in self.reminders.list(dias)]
        return {"ahora": fmt_time(self.clock()), "cantidad": len(items), "recordatorios": items}

    def borrar_recordatorio(self, id: str) -> dict:
        """Borra un recordatorio por id (ver listar_recordatorios). Solo si el cuidador lo pide."""
        if self.reminders is None:
            return {"ok": False, "error": "los recordatorios no están configurados"}
        r = self.reminders.delete(id)
        return {"ok": r is not None, "borrado": self.reminders.brief(r) if r else None,
                "error": None if r else f"no existe el recordatorio {id}"}

    def clima(self, dias: int = 1) -> dict:
        """Clima donde vive la persona: ahora (temperatura, sensación, humedad, viento) y pronóstico de `dias` (1 a 7)."""
        if self.weather is None:
            return {"error": "el clima no está configurado"}
        return self.weather.forecast(dias)

    def actividad(self, fecha: str = "hoy") -> dict:
        """Movimiento y descanso medidos por el collar en un día (fecha: "hoy", "ayer" o AAAA-MM-DD): pasos,
        tiempo en movimiento, cadencia al caminar, primer movimiento, racha quieta más larga, y la noche que
        terminó esa mañana (hora de acostarse y levantarse, tiempo en cama, levantadas, minutos inquietos);
        más qué cambió respecto de sus últimos 14 días. Son patrones de movimiento, no mediciones médicas:
        no hay pulso, oxígeno ni etapas de sueño."""
        if self.metricas is None:
            return {"error": "las métricas de actividad no están configuradas"}
        from . import metricas as MET
        tz = _tz()
        hoy = datetime.fromtimestamp(self.clock(), tz)
        f = (fecha or "hoy").strip().lower()
        if f in ("hoy", ""):
            dia = hoy
        elif f == "ayer":
            dia = hoy - timedelta(days=1)
        else:
            try:
                dia = datetime.strptime(f, "%Y-%m-%d")
            except ValueError:
                return {"error": "fecha: usá hoy, ayer o AAAA-MM-DD"}
        inf = MET.informe(self.metricas, dia.strftime("%Y-%m-%d"), tz)
        h = {k: v for k, v in inf["hoy"].items() if not k.endswith("_t") and not k.endswith("_h")}
        if dia.date() == hoy.date():
            h["nota"] = "el día de hoy está en curso: los números son hasta ahora"
        base = {k: v for k, v in inf["base"].items() if v is not None and not k.endswith("_h")}
        return {"dia": h, "su_promedio_14_dias": base, "cambios": inf["desvios"],
                "aprendiendo_su_rutina": inf["aprendiendo"],
                "aclaracion": "movimiento medido por el collar, no es una medición médica"}

    def _cmd(self, cmd: dict):
        if self.send_command is None:
            return "no disponible desde acá todavía (hace falta el puente conectado al Master)"
        try:
            return bool(self.send_command(cmd))
        except Exception as exc:
            return f"falló: {exc}"


# Esquemas para el modelo de lenguaje (formato "tools" de chat completions, OpenAI-compatible)
def _parse_local(text: str, now: float) -> float | None:
    """HH:MM (hoy) o AAAA-MM-DD HH:MM, en la zona horaria de NICECATCH_TZ."""
    from datetime import datetime
    text = (text or "").strip()
    tz = _tz()
    try:
        if len(text) <= 5:
            hh, mm = (int(x) for x in text.split(":"))
            today = datetime.fromtimestamp(now, tz)
            return today.replace(hour=hh, minute=mm, second=0, microsecond=0).timestamp()
        return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=tz).timestamp()
    except (ValueError, TypeError):
        return None


def _fn(name, desc, props=None, required=None):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props or {}, "required": required or []}}}


TOOL_SCHEMAS = [
    _fn("listar_nodos", NiceCatchTools.listar_nodos.__doc__),
    _fn("eventos_recientes", NiceCatchTools.eventos_recientes.__doc__,
        {"horas": {"type": "number", "description": "cuántas horas hacia atrás (24 por defecto)"},
         "incluir_todo": {"type": "boolean"}}),
    _fn("detalle_evento", NiceCatchTools.detalle_evento.__doc__, {"id": {"type": "string"}}, ["id"]),
    _fn("incidentes", NiceCatchTools.incidentes.__doc__,
        {"horas": {"type": "number", "description": "168 = una semana"}, "solo_abiertos": {"type": "boolean"}}),
    _fn("reporte_incidente", NiceCatchTools.reporte_incidente.__doc__, {"id": {"type": "string"}}, ["id"]),
    _fn("resumen", NiceCatchTools.resumen.__doc__, {"dias": {"type": "number", "description": "7 por defecto"}}),
    _fn("reconocer_alerta", NiceCatchTools.reconocer_alerta.__doc__,
        {"id": {"type": "string"}, "quien": {"type": "string"}}, ["id", "quien"]),
    _fn("cerrar_alerta", NiceCatchTools.cerrar_alerta.__doc__,
        {"id": {"type": "string"}, "quien": {"type": "string"}}, ["id", "quien"]),
    _fn("reportar_caida_no_detectada", NiceCatchTools.reportar_caida_no_detectada.__doc__,
        {"hora": {"type": "string", "description": "HH:MM de hoy o AAAA-MM-DD HH:MM"},
         "quien": {"type": "string"}, "detalle": {"type": "string"}}, ["hora", "quien"]),
    _fn("pausar_nodo", NiceCatchTools.pausar_nodo.__doc__, {"confirmar": {"type": "boolean"}}),
    _fn("activar_nodo", NiceCatchTools.activar_nodo.__doc__),
    _fn("crear_recordatorio", NiceCatchTools.crear_recordatorio.__doc__,
        {"texto": {"type": "string", "description": "qué recordar, como lo dijo el cuidador"},
         "fecha_hora": {"type": "string", "description": "AAAA-MM-DD HH:MM, hora local"},
         "tipo": {"type": "string", "enum": ["turno", "medicacion", "otro"]},
         "repetir": {"type": "string", "enum": ["no", "diario", "semanal"]}}, ["texto", "fecha_hora"]),
    _fn("listar_recordatorios", NiceCatchTools.listar_recordatorios.__doc__,
        {"dias": {"type": "number", "description": "30 por defecto"}}),
    _fn("borrar_recordatorio", NiceCatchTools.borrar_recordatorio.__doc__, {"id": {"type": "string"}}, ["id"]),
    _fn("clima", NiceCatchTools.clima.__doc__, {"dias": {"type": "integer", "description": "1 a 7"}}),
    _fn("actividad", NiceCatchTools.actividad.__doc__,
        {"fecha": {"type": "string", "description": "hoy, ayer o AAAA-MM-DD"}}),
]
TOOL_NAMES = [s["function"]["name"] for s in TOOL_SCHEMAS]


class CommandQueue:
    """Cola de comandos para el Master cuando quien los pide no tiene el puerto serie
    (por ejemplo el servidor MCP corriendo aparte). El puente la vacía y los manda."""

    def __init__(self, store):
        self.store = store

    def push(self, cmd: dict) -> bool:
        data = self.store.load()
        data.setdefault("pending", []).append(cmd)
        self.store.save(data)
        return True

    def pop_all(self) -> list[dict]:
        data = self.store.load()
        cmds = data.get("pending", [])
        if cmds:
            data["pending"] = []
            self.store.save(data)
        return cmds

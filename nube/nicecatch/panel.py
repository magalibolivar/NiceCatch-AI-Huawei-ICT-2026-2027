"""
Panel web de NiceCatch: permisos por persona, acceso sin contraseña y API de datos.

Principios (auditoría de diseño responsable, 12-12-2026):
  * Quien usa el collar es la titular de sus datos. Cada persona tiene dos permisos separados:
    «alertas» (caídas, SOS y su atención) y «rutina» (actividad, noches, recordatorios, asistente).
    La rutina viene apagada por defecto: la enciende la titular.
  * Se identifica a las personas por su usuario de Telegram, nunca por un chat o un grupo.
    Los grupos no pueden entrar al panel.
  * Sin contraseñas: el bot manda por chat privado un link de un solo uso que vence a los 15 min
    (/panel). El token viaja en el fragmento «#» y se canjea por una cookie de sesión.
    Tokens y sesiones se guardan solo como hash.
  * Cada consulta revisa el permiso vigente (una revocación corta en la consulta siguiente) y queda
    en el registro de accesos, que la titular puede ver.
  * Los datos que faltan son null (no 0), y se informa cuántas horas hay con datos.

Estado en un solo JSON (store con load()/save(), el mismo que usan los incidentes):
  {"personas": {...}, "tokens": {...}, "sesiones": {...}, "accesos": [...]}
"""
from __future__ import annotations

import hashlib
import json
import secrets
import statistics
import time
from datetime import datetime, timedelta
from typing import Callable

from .escalation import ACKNOWLEDGED, CLOSED_WEARER_OK, HELD, OPEN, RESOLVED, UNANSWERED, parse_contacts
from . import metricas as MET

LINK_TTL_S = 15 * 60
SESION_TTL_S = 7 * 24 * 3600
MAX_ACCESOS = 500
MAX_SESIONES = 50
ABIERTAS = (OPEN, ACKNOWLEDGED, UNANSWERED, HELD)
CLASIF = {"si": "fall", "no": "not_fall", "nose": "unsure"}
CLASIF_TXT = {"fall": "Fue caída", "not_fall": "No fue caída", "unsure": "No se sabe"}
ESTADO_TXT = {OPEN: "Sin atender", ACKNOWLEDGED: "La están atendiendo", RESOLVED: "Resuelta",
              UNANSWERED: "Nadie respondió", HELD: "Esperando que responda al collar",
              CLOSED_WEARER_OK: "Cerrada: dijo «estoy bien» en el collar"}
ACCION_TXT = {"notify": "Aviso a {to}", "escalate": "Pasó a {to} (siguiente en la lista)", "retry": "Nuevo aviso a {to}",
              ACKNOWLEDGED: "{by}: «Lo atiendo»", RESOLVED: "{by}: «Resuelto»", "unanswered": "Nadie respondió todavía",
              "hold": "El collar le preguntó si estaba bien", "wearer_ok": "Respondió «estoy bien» en el collar"}


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _nuevo_token() -> str:
    return secrets.token_urlsafe(32)


class Prohibido(Exception):
    """403: la persona no tiene ese permiso."""


class NoEncontrado(Exception):
    """404."""


class Panel:
    def __init__(self, store, escalator=None, metricas=None, reminders=None, tz=None,
                 persona: str = "", clock: Callable[[], float] = time.time):
        self.store = store
        self.esc = escalator
        self.met = metricas
        self.rem = reminders
        self.tz = tz
        self.persona = persona or "quien usa el collar"
        self.clock = clock

    # ------------------------------------------------------------------ estado
    def _load(self) -> dict:
        d = self.store.load() or {}
        for k, v in (("personas", {}), ("tokens", {}), ("sesiones", {}), ("accesos", [])):
            d.setdefault(k, v)
        return d

    def _purgar(self, d: dict) -> None:
        now = self.clock()
        d["tokens"] = {k: v for k, v in d["tokens"].items() if v["vence"] > now and not v.get("usado")}
        d["sesiones"] = {k: v for k, v in d["sesiones"].items() if v["vence"] > now}

    # ------------------------------------------------------------------ personas y permisos
    def configurar(self, titular: dict | None, contactos_raw=None) -> dict:
        """Siembra las personas si todavía no hay ninguna (no pisa lo que la titular ya decidió).
        titular: {"nombre", "tg_id"}. Contactos privados (chat_id > 0) entran con alertas y sin rutina;
        los grupos (chat_id < 0) quedan como «grupo»: sin acceso al panel."""
        d = self._load()
        if d["personas"]:
            return d["personas"]
        personas = {}
        if titular and titular.get("tg_id"):
            personas[str(titular["tg_id"])] = {"nombre": titular.get("nombre") or "Titular", "rol": "titular",
                                               "alertas": True, "rutina": True}
        for c in parse_contacts(contactos_raw) if contactos_raw else []:
            cid = str(c["chat_id"])
            if cid in personas:
                continue
            grupo = cid.startswith("-")
            personas[cid] = {"nombre": c.get("name") or cid, "rol": "grupo" if grupo else "contacto",
                             "alertas": True, "rutina": False}
        d["personas"] = personas
        self.store.save(d)
        return personas

    def persona_de(self, tg_id: str) -> dict | None:
        p = self._load()["personas"].get(str(tg_id))
        return dict(p, tg_id=str(tg_id)) if p else None

    # ------------------------------------------------------------------ acceso sin contraseña
    def crear_link(self, tg_id: str, chat_type: str | None = "private") -> dict:
        """Para /panel. Solo por chat privado y para personas con algún permiso (nunca un grupo)."""
        if chat_type not in (None, "private"):
            return {"ok": False, "motivo": "grupo"}
        d = self._load()
        p = d["personas"].get(str(tg_id))
        if not p or p.get("rol") == "grupo" or not (p.get("alertas") or p.get("rutina")):
            return {"ok": False, "motivo": "sin_permiso"}
        self._purgar(d)
        tok = _nuevo_token()
        d["tokens"][_h(tok)] = {"tg_id": str(tg_id), "vence": self.clock() + LINK_TTL_S}
        self.store.save(d)
        return {"ok": True, "token": tok, "vence_min": LINK_TTL_S // 60, "nombre": p["nombre"]}

    def canjear(self, token: str, agente: str = "") -> dict:
        """Cambia un token de link por una sesión. Un solo uso; vence a los 15 minutos."""
        d = self._load()
        now = self.clock()
        t = d["tokens"].get(_h(token or ""))
        if not t or t.get("usado") or t["vence"] <= now:
            self._purgar(d)
            self.store.save(d)
            return {"ok": False, "motivo": "vencido"}
        t["usado"] = True
        p = d["personas"].get(t["tg_id"])
        if not p or p.get("rol") == "grupo":
            self.store.save(d)
            return {"ok": False, "motivo": "sin_permiso"}
        ses = _nuevo_token()
        sid = secrets.token_hex(6)
        d["sesiones"][_h(ses)] = {"id": sid, "tg_id": t["tg_id"], "creada": now, "vence": now + SESION_TTL_S,
                                  "agente": (agente or "")[:120], "visto": now}
        mias = sorted((v for v in d["sesiones"].values() if v["tg_id"] == t["tg_id"]), key=lambda v: v["creada"])
        for v in mias[:-MAX_SESIONES]:
            d["sesiones"] = {k: x for k, x in d["sesiones"].items() if x is not v}
        self._registrar(d, t["tg_id"], "entró al panel")
        self._purgar(d)
        self.store.save(d)
        return {"ok": True, "sesion": ses, "id": sid, "nombre": p["nombre"], "tg_id": t["tg_id"],
                "max_age": SESION_TTL_S}

    def quien(self, sesion: str | None) -> dict | None:
        """La persona de una sesión válida, con sus permisos ACTUALES (o None)."""
        if not sesion:
            return None
        d = self._load()
        s = d["sesiones"].get(_h(sesion))
        if not s or s["vence"] <= self.clock():
            return None
        p = d["personas"].get(s["tg_id"])
        if not p or p.get("rol") == "grupo" or not (p.get("alertas") or p.get("rutina")):
            return None
        return dict(p, tg_id=s["tg_id"], sesion_id=s["id"])

    def salir(self, sesion: str) -> None:
        d = self._load()
        d["sesiones"].pop(_h(sesion or ""), None)
        self.store.save(d)

    # ------------------------------------------------------------------ registro de accesos
    def _registrar(self, d: dict, tg_id: str, que: str) -> None:
        d["accesos"].append({"t": self.clock(), "tg_id": str(tg_id), "que": que})
        d["accesos"] = d["accesos"][-MAX_ACCESOS:]

    def registrar(self, quien: dict, que: str) -> None:
        d = self._load()
        self._registrar(d, quien["tg_id"], que)
        self.store.save(d)

    # ------------------------------------------------------------------ API
    def api(self, metodo: str, ruta: str, consulta: dict, cuerpo: dict, quien: dict) -> dict:
        """Ruta relativa a /panel/api. Lanza Prohibido o NoEncontrado."""
        partes = [x for x in ruta.strip("/").split("/") if x]
        if not partes:
            raise NoEncontrado()
        r = partes[0]
        if metodo == "GET" and r == "yo":
            return self.yo(quien)
        if metodo == "GET" and r == "resumen":
            self.registrar(quien, "vio el inicio")
            return self.resumen(quien)
        if r == "alertas":
            self._exigir(quien, "alertas")
            if metodo == "GET" and len(partes) == 1:
                self.registrar(quien, "vio las alertas")
                return self.alertas(float((consulta or {}).get("dias") or 30))
            if metodo == "POST" and len(partes) == 3:
                return self.accion_alerta(partes[1], partes[2], cuerpo or {}, quien)
        if metodo == "GET" and r == "actividad":
            self._exigir(quien, "rutina")
            self.registrar(quien, "vio la actividad")
            return self.actividad((consulta or {}).get("periodo") or "semana")
        if metodo == "GET" and r == "noches":
            self._exigir(quien, "rutina")
            self.registrar(quien, "vio las noches")
            return self.noches()
        if metodo == "GET" and r == "recordatorios":
            self._exigir(quien, "rutina")
            self.registrar(quien, "vio los recordatorios")
            return self.recordatorios()
        if r == "permisos":
            self._exigir(quien, "titular")
            if metodo == "GET":
                return self.permisos()
            if metodo == "PUT" and len(partes) == 2:
                return self.cambiar_permiso(partes[1], cuerpo or {}, quien)
        if metodo == "GET" and r == "accesos":
            self._exigir(quien, "titular")
            return self.accesos()
        if r == "sesiones":
            if metodo == "GET":
                return self.sesiones(quien)
            if metodo == "POST" and len(partes) == 3 and partes[2] == "cerrar":
                return self.cerrar_sesion(partes[1], quien)
        raise NoEncontrado()

    @staticmethod
    def _exigir(quien: dict, permiso: str) -> None:
        if permiso == "titular":
            ok = quien.get("rol") == "titular"
        else:
            ok = quien.get("rol") == "titular" or bool(quien.get(permiso))
        if not ok:
            raise Prohibido(permiso)

    def _puede(self, quien: dict, permiso: str) -> bool:
        try:
            self._exigir(quien, permiso)
            return True
        except Prohibido:
            return False

    def yo(self, quien: dict) -> dict:
        return {"nombre": quien["nombre"], "rol": quien["rol"], "persona": self.persona,
                "permisos": {"alertas": self._puede(quien, "alertas"), "rutina": self._puede(quien, "rutina"),
                             "titular": quien["rol"] == "titular"}}

    # ---- datos
    def _incidentes(self) -> list[dict]:
        return sorted(self.esc.incidents() if self.esc else [], key=lambda i: -i["created"])

    def _hhmm(self, t: float | None) -> str | None:
        return None if t is None else datetime.fromtimestamp(t, self.tz).strftime("%H:%M")

    def _fecha_txt(self, t: float) -> str:
        d = datetime.fromtimestamp(t, self.tz)
        hoy = datetime.fromtimestamp(self.clock(), self.tz).date()
        if d.date() == hoy:
            return f"Hoy {d:%H:%M}"
        if d.date() == hoy - timedelta(days=1):
            return f"Ayer {d:%H:%M}"
        dias = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
        return f"{dias[d.weekday()]} {d:%d/%m %H:%M}"

    def _alerta(self, inc: dict) -> dict:
        linea = []
        for h in inc.get("history", []):
            plantilla = ACCION_TXT.get(h["action"])
            if not plantilla or h.get("sent") is False:
                continue
            linea.append({"hora": self._hhmm(h["t"]), "texto": plantilla.format(to=h.get("to") or "", by=h.get("by") or "")})
        clas = (inc.get("classification") or {}).get("value")
        titulo = "Pidió ayuda con el botón (SOS)" if inc["kind"] == "sos" else "Posible caída"
        return {"id": inc["id"], "tipo": inc["kind"], "titulo": titulo, "cuando": self._fecha_txt(inc["created"]),
                "t": inc["created"], "estado": inc["state"], "estado_txt": ESTADO_TXT.get(inc["state"], inc["state"]),
                "abierta": inc["state"] in ABIERTAS, "sos": inc["kind"] == "sos",
                "verificada": clas is not None,
                "clasificacion": clas, "clasificacion_txt": CLASIF_TXT.get(clas),
                "atiende": inc.get("acknowledged_by"), "linea": linea}

    def alertas(self, dias: float = 30) -> dict:
        desde = self.clock() - dias * 86400
        items = [self._alerta(i) for i in self._incidentes() if i["created"] >= desde or i["state"] in ABIERTAS]
        return {"alertas": items, "abiertas": sum(1 for a in items if a["abierta"]), "dias": dias,
                "conectado": self.esc is not None}

    def accion_alerta(self, inc_id: str, accion: str, cuerpo: dict, quien: dict) -> dict:
        if not self.esc:
            raise NoEncontrado()
        por = quien["nombre"]
        if accion == "atender":
            inc = self.esc.acknowledge(inc_id, por)
        elif accion == "resolver":
            if not cuerpo.get("confirmo"):
                return {"ok": False, "motivo": "falta_confirmar"}
            inc = self.esc.resolve(inc_id, por)
        elif accion == "clasificar":
            valor = CLASIF.get(str(cuerpo.get("valor")))
            if not valor:
                return {"ok": False, "motivo": "valor"}
            inc = self.esc.label(inc_id, valor, por)
        else:
            raise NoEncontrado()
        self.registrar(quien, f"alerta {inc_id}: {accion}")
        if inc is None:
            return {"ok": False, "motivo": "ya_cambiada"}
        return {"ok": True, "alerta": self._alerta(inc)}

    def _ultimo_dato(self) -> float | None:
        if not self.met:
            return None
        try:
            return (self.met.store_para("ultimo.json").load() or {}).get("t")
        except Exception:
            return None

    def _fecha(self, t: float) -> str:
        return datetime.fromtimestamp(t, self.tz).strftime("%Y-%m-%d")

    def _metricas(self, fecha: str, cache: dict) -> dict:
        if fecha not in cache:
            cache[fecha] = MET.metricas(self.met, fecha, self.tz)
        return cache[fecha]

    def resumen(self, quien: dict) -> dict:
        now = self.clock()
        out = {"persona": self.persona, "ahora": self._fecha_txt(now)}
        ult = self._ultimo_dato()
        out["ultimo_dato"] = self._fecha_txt(ult) if ult else None
        out["conectado"] = bool(ult and now - ult < 45 * 60)
        if self._puede(quien, "alertas"):
            abiertas = [self._alerta(i) for i in self._incidentes() if i["state"] in ABIERTAS]
            out["alertas_abiertas"] = abiertas
            out["alertas_7d"] = sum(1 for i in self._incidentes() if i["created"] >= now - 7 * 86400)
        if self._puede(quien, "rutina") and self.met:
            cache: dict = {}
            hoy = self._metricas(self._fecha(now), cache)
            out["hoy"] = {"horas_con_datos": hoy["horas_con_collar"],
                          "pasos": hoy["pasos"] if hoy["horas_con_collar"] >= 1 else None}
            inf = MET.informe(self.met, self._fecha(now - 86400), self.tz)
            ayer = inf["hoy"]
            out["anoche"] = ({"en_cama_min": ayer["en_cama_min"], "levantadas": ayer["levantadas_noche"],
                              "acostarse": ayer["acostarse"], "levantarse": ayer["levantarse"]}
                             if ayer.get("noche_valida") else None)
            out["cambios"] = inf["desvios"]
            out["aprendiendo"] = inf["aprendiendo"]
            out["dias_base"] = max(inf["base"]["dias_dia"], inf["base"]["dias_noche"])
        out["estado"] = ("urgente" if out.get("alertas_abiertas") else
                         "sin_datos" if not out["conectado"] else
                         "aprendiendo" if out.get("aprendiendo") else
                         "cambios" if out.get("cambios") else "normal")
        return out

    def _rango_habitual(self, fin: datetime, cache: dict) -> dict | None:
        vals = []
        for k in range(1, MET.BASE_DIAS + 1):
            m = self._metricas((fin - timedelta(days=k)).strftime("%Y-%m-%d"), cache)
            if m["dia_valido"]:
                vals.append(m["pasos"])
        if len(vals) < MET.BASE_MIN_DIAS:
            return {"desde": None, "hasta": None, "dias": len(vals)}
        q = statistics.quantiles(vals, n=4)
        return {"desde": round(q[0]), "hasta": round(q[2]), "dias": len(vals)}

    def actividad(self, periodo: str = "semana") -> dict:
        if not self.met:
            return {"dias": [], "rango": None, "periodo": periodo}
        now = self.clock()
        hoy = datetime.fromtimestamp(now, self.tz).replace(hour=0, minute=0, second=0, microsecond=0)
        cache: dict = {}
        n = 28 if periodo == "mes" else 7
        dias = []
        for k in range(n - 1, -1, -1):
            f = (hoy - timedelta(days=k)).strftime("%Y-%m-%d")
            m = self._metricas(f, cache)
            dias.append({"fecha": f, "en_curso": k == 0, "horas_con_datos": m["horas_con_collar"],
                         "valido": m["dia_valido"], "pasos": m["pasos"] if m["horas_con_collar"] >= 1 else None})
        validos = [d["pasos"] for d in dias if d["valido"] and not d["en_curso"]]
        return {"periodo": periodo, "dias": dias, "rango": self._rango_habitual(hoy, cache),
                "promedio_validos": round(statistics.mean(validos)) if validos else None,
                "dias_con_datos": len(validos), "dias_completos": len(dias) - 1}

    def noches(self, n: int = 7) -> dict:
        if not self.met:
            return {"noches": []}
        now = self.clock()
        hoy = datetime.fromtimestamp(now, self.tz).replace(hour=0, minute=0, second=0, microsecond=0)
        cache: dict = {}
        out = []
        for k in range(n - 1, -1, -1):
            f = (hoy - timedelta(days=k)).strftime("%Y-%m-%d")
            m = self._metricas(f, cache)
            out.append({"fecha": f, "valida": m["noche_valida"], "acostarse": m.get("acostarse"),
                        "levantarse": m.get("levantarse"), "en_cama_min": m.get("en_cama_min"),
                        "levantadas": m.get("levantadas_noche"), "acostarse_t": m.get("acostarse_t"),
                        "levantarse_t": m.get("levantarse_t"), "min_con_datos": m.get("noche_min_con_datos")})
        return {"noches": out}

    def recordatorios(self) -> dict:
        if not self.rem:
            return {"recordatorios": []}
        return {"recordatorios": [self.rem.brief(r) for r in self.rem.list(30)]}

    # ---- titular
    def permisos(self) -> dict:
        d = self._load()
        return {"personas": [dict(v, tg_id=k) for k, v in d["personas"].items()]}

    def cambiar_permiso(self, tg_id: str, cuerpo: dict, quien: dict) -> dict:
        d = self._load()
        p = d["personas"].get(str(tg_id))
        if not p:
            raise NoEncontrado()
        if p["rol"] == "titular":
            return {"ok": False, "motivo": "titular"}
        for k in ("alertas", "rutina"):
            if k in cuerpo:
                if p["rol"] == "grupo" and k == "rutina" and cuerpo[k]:
                    return {"ok": False, "motivo": "grupo_sin_rutina"}
                p[k] = bool(cuerpo[k])
        self._registrar(d, quien["tg_id"], f"cambió permisos de {p['nombre']}: alertas {'sí' if p['alertas'] else 'no'}, "
                                           f"rutina {'sí' if p['rutina'] else 'no'}")
        self.store.save(d)
        return {"ok": True, "persona": dict(p, tg_id=str(tg_id))}

    def accesos(self, n: int = 50) -> dict:
        d = self._load()
        nombres = {k: v["nombre"] for k, v in d["personas"].items()}
        return {"accesos": [{"cuando": self._fecha_txt(a["t"]), "quien": nombres.get(a["tg_id"], "Alguien"), "que": a["que"]}
                            for a in reversed(d["accesos"][-n:])]}

    def sesiones(self, quien: dict) -> dict:
        d = self._load()
        nombres = {k: v["nombre"] for k, v in d["personas"].items()}
        ver = [v for v in d["sesiones"].values() if v["vence"] > self.clock()
               and (quien["rol"] == "titular" or v["tg_id"] == quien["tg_id"])]
        return {"sesiones": [{"id": v["id"], "quien": nombres.get(v["tg_id"], "?"), "desde": self._fecha_txt(v["creada"]),
                              "navegador": v.get("agente", ""), "esta": v["id"] == quien.get("sesion_id")}
                             for v in sorted(ver, key=lambda v: -v["creada"])]}

    def cerrar_sesion(self, sid: str, quien: dict) -> dict:
        d = self._load()
        for k, v in list(d["sesiones"].items()):
            if (sid == "todas" or v["id"] == sid) and (quien["rol"] == "titular" or v["tg_id"] == quien["tg_id"]):
                d["sesiones"].pop(k)
        self._registrar(d, quien["tg_id"], "cerró sesiones" if sid == "todas" else "cerró una sesión")
        self.store.save(d)
        return {"ok": True}


def contactos_de_alertas(contacts: list[dict], personas: dict) -> list[dict]:
    """A quién avisar una alerta, en el orden de escalamiento de NICECATCH_CONTACTS, sin quienes la titular
    les sacó las alertas en el panel. Si el filtro dejara a nadie, avisa a todos: una alerta nunca se pierde."""
    if not personas:
        return contacts
    out = [c for c in contacts if (personas.get(str(c["chat_id"])) or {}).get("alertas", True)]
    return out or contacts


def contactos_de_rutina(contacts: list[dict], personas: dict, titular: dict | None = None) -> list[dict]:
    """A quién mandar lo de rutina (resumen de la mañana con movimiento y noche, recordatorios, aviso de
    inactividad): solo chats privados de personas con permiso de rutina, nunca un grupo. Sin personas
    cargadas todavía, solo la titular; sin titular, los contactos privados (como antes)."""
    if personas:
        return [{"name": p.get("nombre") or tg, "chat_id": str(tg)} for tg, p in personas.items()
                if p.get("rutina") and not str(tg).startswith("-")]
    if titular and titular.get("tg_id"):
        return [{"name": titular.get("nombre") or "Titular", "chat_id": str(titular["tg_id"])}]
    return [c for c in contacts if not str(c["chat_id"]).startswith("-")]


def mensaje_link(res: dict, url_base: str) -> str:
    """Texto del bot para /panel."""
    if not res.get("ok"):
        if res.get("motivo") == "grupo":
            return ("🔒 Por seguridad, el link para entrar al panel se pide por chat privado con el bot, "
                    "no en un grupo. Escribime /panel por privado 👋")
        return ("🚫 Tu cuenta no tiene permiso para ver el panel. Quien usa el collar decide quién puede entrar; "
                "si te parece un error, hablalo con ella o con el equipo.")
    if not url_base:
        return "🛠️ El panel web todavía no está publicado. En cuanto esté, este comando te va a dar el link."
    return (f"🔐 Tu link para entrar al panel:\n{url_base.rstrip('/')}/entrar#{res['token']}\n\n"
            f"⏳ Sirve una sola vez y vence en {res['vence_min']} minutos.\n🙅 No lo reenvíes: es solo para vos.")


def json_body(raw) -> dict:
    if not raw:
        return {}
    try:
        v = json.loads(raw)
        return v if isinstance(v, dict) else {}
    except (ValueError, TypeError):
        return {}

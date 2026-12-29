# -*- coding:utf-8 -*-
"""
Función de FunctionGraph de NiceCatch.

Una sola función con tres disparadores:

  * IoTDA (regla de reenvío o disparador IoTDA), cada mensaje del dispositivo:
      - ventana de señal: probabilidad de caída (ModelArts si MODELARTS_URL está
        configurado, si no el modelo local), política de decisión y, si
        corresponde, alerta;
      - evento "sos" (botón del collar): alerta siempre, sin modelo;
      - "activity" (cada 15 min, 15 resúmenes de 1 minuto): se guardan por día para las métricas
        diarias (nicecatch/metricas.py);
      - el resto (eventos, estado, enlace): solo se registra en el log (LTS).
  * Temporizador (cada 1 min): escala las alertas que nadie atendió y manda los
    recordatorios de turnos y medicación que tocan (y el resumen de la mañana, con el
    movimiento y la noche de ayer comparados con sus últimos 14 días; y, si está activado,
    un aviso si de día lleva horas sin moverse).
  * APIG (webhook del bot de Telegram): botones "Lo atiendo" / "Resuelto" y
    mensajes de texto de los contactos, que contesta el agente (nicecatch/agent.py,
    LLM de ModelArts Studio / MaaS). Subir el tiempo de espera de la función a 30 s.

Todo lo que llega del collar y cada decisión del modelo se guarda en el
historial (nicecatch/history.py), que es lo que consulta el agente.

Las alertas abren incidentes con escalamiento (nicecatch/escalation.py). El
estado se guarda en OBS (OBS_BUCKET) porque cada invocación puede caer en otra
instancia; sin OBS_BUCKET usa /tmp, que solo sirve para probar.

Evento esperado (reenvío de mensajes de dispositivo de IoTDA):
  {"resource": "device.message", "event": "report",
   "notify_data": {"header": {"device_id": "..."},
                   "body": {"name": "window", "content": {<línea del Master>}}}}

Variables de entorno (Configuración > Variables de entorno de la función):
  TELEGRAM_BOT_TOKEN                     bot de Telegram
  NICECATCH_CONTACTS                     contactos en orden de escalamiento, JSON:
                                         [{"name":"Hija","chat_id":"111"},{"name":"Vecino","chat_id":"222"}]
  TELEGRAM_CHAT_ID                       (alternativa) un solo contacto
  ESCALATE_AFTER_S                       (opcional, por defecto 120)
  TELEGRAM_WEBHOOK_SECRET                (opcional) secret_token del setWebhook; se valida
  TELEGRAM_POLLING                       (opcional) "1" si no hay APIG: el temporizador lee los
                                         botones y mensajes con getUpdates (sin webhook activo)
  OBS_BUCKET, OBS_SERVER, OBS_KEY        estado de los incidentes (OBS_KEY por defecto
                                         nicecatch/incidents.json); credenciales de la agencia
  OBS_HISTORY_PREFIX                     historial (por defecto nicecatch/history)
  MAAS_API_KEY, MAAS_BASE_URL, MAAS_MODEL  LLM del agente (por defecto deepseek-v3.2)
  NICECATCH_PERSONA                      cómo nombrar a quien usa el collar ("mi mamá, Ana")
  OBS_REMINDERS_KEY                      recordatorios (por defecto nicecatch/reminders.json)
  NICECATCH_UBICACION                    para el clima: "lat,lon" o ciudad (por defecto Buenos Aires)
  NICECATCH_RESUMEN_HORA                 (opcional) hora local del resumen diario, por ejemplo 8
  OBS_METRICAS_PREFIX                    minutos de actividad por día (por defecto nicecatch/metricas)
  NICECATCH_INACTIVIDAD_H                (opcional) horas sin pasos, de día y con el collar puesto,
                                         para avisar a los contactos (0 o vacío = no se avisa)
  MODELARTS_URL                          (opcional) URL del servicio en tiempo real
  MODELARTS_TOKEN                        (opcional) token IAM; si falta, usa el de la agencia
  MODELARTS_TIMEOUT_S                    (opcional, por defecto 3)
  NICECATCH_DESCONEXION_MIN              minutos sin conexión antes de avisar: «30» para las dos partes,
                                         «collar=30,receptor=10» (defecto) o «0» para no avisar
  OBS_CONEXION_KEY                       estado de conexión del collar y del receptor (por defecto
                                         nicecatch/estado/conexion.json)
  OBS_AJUSTES_KEY                        ajustes del resumen que elige la titular con /ajustes (por defecto
                                         nicecatch/config/resumen.json)
  NICECATCH_TITULAR                      quien usa el collar, titular de sus datos (panel web), JSON:
                                         {"nombre":"Ana","tg_id":"123"} (su usuario de Telegram)
  NICECATCH_PANEL_URL                    dirección pública del panel, por ejemplo https://panel.midominio.com/panel
  OBS_PANEL_KEY                          permisos, sesiones y accesos del panel (por defecto nicecatch/panel/estado.json)

Panel web (APIG, rutas que empiezan con /panel): GET /panel (la página), POST /panel/api/canjear,
POST /panel/api/salir y /panel/api/* (nicecatch/panel.py). El link se pide con /panel en el chat privado del bot.
"""

import base64
import hmac
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nicecatch  # noqa: E402
from nicecatch import analyze_window_message  # noqa: E402
from nicecatch.escalation import Escalator, JsonFileStore, ObsStore, parse_contacts, sos_key  # noqa: E402
from nicecatch.agent import Agent  # noqa: E402
from nicecatch.alerts import on_collar_fall, on_wearer_ok, on_window_decision  # noqa: E402
from nicecatch import ajustes as AJ  # noqa: E402
from nicecatch import conexion as CX  # noqa: E402
from nicecatch import metricas as MET  # noqa: E402
from nicecatch.history import RECORDED_TYPES, JsonlHistory, ObsHistory, decision_record, make_record  # noqa: E402
from nicecatch.notify import (answer_callback, callback_from_update, get_updates,  # noqa: E402
                                 message_from_update, send_telegram, telegram_sender)
from nicecatch.reminders import Reminders, deliver  # noqa: E402
from nicecatch.panel import (NoEncontrado, Panel, Prohibido, contactos_de_alertas, contactos_de_rutina,  # noqa: E402
                             json_body, mensaje_link)
from nicecatch.tools import NiceCatchTools, _tz  # noqa: E402
from nicecatch.weather import Weather  # noqa: E402


def _env(context, key, default=None):
    value = None
    if context is not None and hasattr(context, "getUserData"):
        try:
            value = context.getUserData(key)
        except Exception:
            value = None
    return value or os.environ.get(key) or default


def _modelarts_probability(context, window_msg):
    url = _env(context, "MODELARTS_URL")
    if not url:
        return None, "modelo local"
    token = _env(context, "MODELARTS_TOKEN")
    if not token and context is not None and hasattr(context, "getToken"):
        try:
            token = context.getToken()
        except Exception:
            token = None
    req = urllib.request.Request(
        url, data=json.dumps({"window": window_msg}).encode("utf-8"),
        headers={"Content-Type": "application/json", **({"X-Auth-Token": token} if token else {})},
        method="POST")
    try:
        timeout = float(_env(context, "MODELARTS_TIMEOUT_S", "3"))
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        return float(body["probability"]), "ModelArts"
    except Exception as exc:  # si ModelArts falla, se usa el modelo local
        return None, f"ModelArts no respondió ({exc}); modelo local"


def _content(event):
    body = (event.get("notify_data") or {}).get("body") or {}
    content = body.get("content", body)
    if isinstance(content, str):
        content = json.loads(content)
    # Si IoTDA deja el mensaje entero ({"name":..,"content":{..}}) dentro de body.content, se desenvuelve.
    if isinstance(content, dict) and "type" not in content and isinstance(content.get("content"), (dict, str)):
        inner = content["content"]
        content = json.loads(inner) if isinstance(inner, str) else inner
    return content


def _ctx(context, *methods):
    """Primer valor no vacío de los métodos del contexto. Las credenciales temporales de la agencia
    salen de getSecurityAccessKey/getSecuritySecretKey (van con getSecurityToken); getAccessKey es
    el método viejo y sus claves no corresponden a ese token (OBS responde 403 "security token is invalid")."""
    for method in methods:
        try:
            value = getattr(context, method)() if context is not None and hasattr(context, method) else None
        except Exception:
            value = None
        if value:
            return value
    return None


def _store(context):
    bucket = _env(context, "OBS_BUCKET")
    if bucket:
        return ObsStore(bucket, _env(context, "OBS_KEY", "nicecatch/incidents.json"), _env(context, "OBS_SERVER"),
                        _ctx(context, "getSecurityAccessKey", "getAccessKey") or _env(context, "OBS_AK"),
                        _ctx(context, "getSecuritySecretKey", "getSecretKey") or _env(context, "OBS_SK"),
                        _ctx(context, "getSecurityToken"))
    return JsonFileStore(_env(context, "NICECATCH_STATE_FILE", "/tmp/nicecatch_incidents.json"))


def _reminders(context):
    bucket = _env(context, "OBS_BUCKET")
    if bucket:
        store = ObsStore(bucket, _env(context, "OBS_REMINDERS_KEY", "nicecatch/reminders.json"),
                         _env(context, "OBS_SERVER"), _ctx(context, "getSecurityAccessKey", "getAccessKey") or _env(context, "OBS_AK"),
                         _ctx(context, "getSecuritySecretKey", "getSecretKey") or _env(context, "OBS_SK"), _ctx(context, "getSecurityToken"))
    else:
        store = JsonFileStore(_env(context, "NICECATCH_REMINDERS_FILE", "/tmp/nicecatch_recordatorios.json"))
    return Reminders(store, _tz())


def _weather(context):
    return Weather(_env(context, "NICECATCH_UBICACION") or "")


def _obs_store(context, key):
    return ObsStore(_env(context, "OBS_BUCKET"), key, _env(context, "OBS_SERVER"),
                    _ctx(context, "getSecurityAccessKey", "getAccessKey") or _env(context, "OBS_AK"),
                    _ctx(context, "getSecuritySecretKey", "getSecretKey") or _env(context, "OBS_SK"),
                    _ctx(context, "getSecurityToken"))


def _metricas(context, device: str = "") -> MET.MinutosPorDia:
    """Minutos de actividad por día: OBS (OBS_METRICAS_PREFIX/<collar>/<fecha>.json) o /tmp para probar."""
    if _env(context, "OBS_BUCKET"):
        prefix = _env(context, "OBS_METRICAS_PREFIX", "nicecatch/metricas")
        return MET.MinutosPorDia(lambda key: _obs_store(context, f"{prefix}/{key}"), _tz(), device)
    base = Path(_env(context, "NICECATCH_METRICAS_DIR", "/tmp/nicecatch_metricas"))

    def local(key):
        (base / key).parent.mkdir(parents=True, exist_ok=True)
        return JsonFileStore(str(base / key))
    return MET.MinutosPorDia(local, _tz(), device)


def _collar_de_metricas(context) -> str:
    """El collar del que se hace el resumen: NICECATCH_COLLAR, o el último que mandó actividad."""
    return _env(context, "NICECATCH_COLLAR") or (_metricas(context).store_para("ultimo.json").load() or {}).get("device", "")


def _texto_metricas(context, movimiento: bool = True, noche: bool = True) -> str | None:
    """Movimiento y noche de AYER (el resumen sale a la mañana), comparado con sus 14 días."""
    if not movimiento and not noche:
        return None
    tz = _tz()
    ayer = (datetime.fromtimestamp(time.time(), tz) - timedelta(days=1)).strftime("%Y-%m-%d")
    inf = MET.informe(_metricas(context, _collar_de_metricas(context)), ayer, tz)
    return MET.texto_resumen(inf, _env(context, "NICECATCH_PERSONA") or "", movimiento=movimiento, noche=noche)


def _ajustes_store(context):
    if _env(context, "OBS_BUCKET"):
        return _obs_store(context, _env(context, "OBS_AJUSTES_KEY", "nicecatch/config/resumen.json"))
    return JsonFileStore(_env(context, "NICECATCH_AJUSTES_FILE", "/tmp/nicecatch_ajustes.json"))


def _ajustes(context) -> dict:
    """Hora y partes del resumen que eligió la titular (/ajustes); NICECATCH_RESUMEN_HORA es el valor por defecto."""
    h = str(_env(context, "NICECATCH_RESUMEN_HORA") or "").strip()
    return AJ.cargar(_ajustes_store(context), int(h) if h.isdigit() else None)


def _es_titular(context, tg_id) -> bool:
    t = _titular(context)
    if t and str(t.get("tg_id")) == str(tg_id):
        return True
    p = _personas_panel(context).get(str(tg_id)) or {}
    return p.get("rol") == "titular"


def _ajustes_telegram(context, chat_id, tg_id, orden: str = "") -> dict:
    """/ajustes (o un botón cfg:…) en el chat privado de la titular: cambia y muestra los ajustes."""
    token = _env(context, "TELEGRAM_BOT_TOKEN")
    if not _es_titular(context, tg_id):
        send_telegram(token, chat_id, "🔒 El resumen de la mañana lo configura quien usa el collar.")
        return {"ajustes": False}
    cfg, msg = _ajustes(context), ""
    if orden:
        cfg, msg = AJ.aplicar(cfg, orden)
        if msg:
            AJ.guardar(_ajustes_store(context), cfg)
        else:
            msg = "🤔 No entendí. Probá «/ajustes hora 9», «/ajustes sin clima» o «/ajustes apagado»."
    sent = send_telegram(token, chat_id, (msg + "\n\n" if msg else "") + AJ.texto(cfg), buttons=AJ.botones(cfg))
    return {"ajustes": True, "cambio": bool(orden and msg), "sent": sent.get("sent")}


def _aviso_inactividad(esc, context) -> list[dict]:
    """De día, collar puesto y activo, y N horas sin pasos: un aviso (no es una alerta de caída).
    Una sola vez por episodio: vuelve a avisar recién después de que se movió."""
    try:
        horas = float(_env(context, "NICECATCH_INACTIVIDAD_H", "0") or 0)
    except ValueError:
        horas = 0.0
    if horas <= 0:
        return []
    tz, now = _tz(), time.time()
    store = _metricas(context, _collar_de_metricas(context))
    hoy = datetime.fromtimestamp(now, tz)
    minutos = store.rango(hoy - timedelta(hours=horas + 1), hoy)
    estado_store = store.store_para("aviso_inactividad.json")
    estado = estado_store.load() or {}
    inc = MET.inactividad(minutos, now, horas, tz)
    if inc is None:
        if estado.get("avisado") and any(m["pasos"] >= MET.ACTIVO_PASOS for m in minutos if m["t"] >= estado["avisado"]):
            estado_store.save({})  # se movió: el próximo episodio vuelve a avisar
        return []
    if estado.get("avisado"):
        return []
    quien = _env(context, "NICECATCH_PERSONA") or "la persona"
    texto = (f"🪑 {quien[:1].upper() + quien[1:]} no camina desde las {inc['desde']} ({horas:g} h) y tiene el collar "
             f"puesto.\nℹ️ No es una alerta de caída; quizás valga la pena llamar 📞")
    token = _env(context, "TELEGRAM_BOT_TOKEN")
    out = deliver([texto], _rutina(context, esc), lambda chat, text: send_telegram(token, chat, text))
    estado_store.save({"avisado": now})
    return out


def _conexion(context) -> CX.Conexion:
    if _env(context, "OBS_BUCKET"):
        store = _obs_store(context, _env(context, "OBS_CONEXION_KEY", "nicecatch/estado/conexion.json"))
    else:
        store = JsonFileStore(_env(context, "NICECATCH_CONEXION_FILE", "/tmp/nicecatch_conexion.json"))
    return CX.Conexion(store, _tz(), _env(context, "NICECATCH_PERSONA") or "")


def _avisar_conexion(context, textos: list[str], esc=None) -> list[dict]:
    """Avisos de desconexión y reconexión: a quienes reciben alertas (no escalan ni llevan botones)."""
    esc = esc if esc is not None else _escalator(context)
    if not textos or esc is None:
        return []
    token = _env(context, "TELEGRAM_BOT_TOKEN")
    return deliver(textos, esc.contacts, lambda chat, text: send_telegram(token, chat, text))


def _aviso_desconexion(esc, context) -> list[dict]:
    """B1: collar o receptor sin conexión por más de NICECATCH_DESCONEXION_MIN minutos → un aviso por episodio."""
    cfg = _env(context, "NICECATCH_DESCONEXION_MIN")
    minutos = {p: CX.minutos_de(cfg, p) for p in CX.PARTES}
    return _avisar_conexion(context, _conexion(context).pendientes(minutos), esc)


def _send_reminders(esc, context) -> list[dict]:
    """Recordatorios que tocan y, una vez por día, el resumen de la mañana. Solo a quienes tienen permiso de
    rutina en el panel, por chat privado: las alertas de caída van aparte, a los contactos de alertas."""
    rem = _reminders(context)
    token = _env(context, "TELEGRAM_BOT_TOKEN")
    send = lambda chat, text: send_telegram(token, chat, text)  # noqa: E731
    cfg = _ajustes(context)  # hora y partes que eligió la titular
    p = cfg["partes"]
    items = rem.due()
    digest = rem.daily_digest(cfg["hora"], _weather(context).short_text if p["clima"] else None,
                              recordatorios=p["recordatorios"])
    if digest:
        try:
            extra = _texto_metricas(context, movimiento=p["movimiento"], noche=p["noche"])
        except Exception:  # sin métricas el resumen sale igual
            extra = None
        if extra:
            digest += "\n\n" + extra
    return deliver(items + ([digest] if digest else []), _rutina(context, esc), send)


def _history(context):
    bucket = _env(context, "OBS_BUCKET")
    if bucket:
        return ObsHistory(bucket, _env(context, "OBS_HISTORY_PREFIX", "nicecatch/history"), _env(context, "OBS_SERVER"),
                          _ctx(context, "getSecurityAccessKey", "getAccessKey") or _env(context, "OBS_AK"),
                          _ctx(context, "getSecuritySecretKey", "getSecretKey") or _env(context, "OBS_SK"),
                          _ctx(context, "getSecurityToken"))
    return JsonlHistory(_env(context, "NICECATCH_HISTORY_FILE", "/tmp/nicecatch_historial.jsonl"))


def _checkin_s(context) -> float:
    """Segundos que espera una alerta de nivel "check" a que la persona responda al collar
    (NICECATCH_CHECKIN_S). 0 = desactivado: el collar no tiene buzzer y se avisa ya."""
    try:
        return max(0.0, float(_env(context, "NICECATCH_CHECKIN_S", "0")))
    except ValueError:
        return 0.0


def _panel_store(context):
    if _env(context, "OBS_BUCKET"):
        return _obs_store(context, _env(context, "OBS_PANEL_KEY", "nicecatch/panel/estado.json"))
    return JsonFileStore(_env(context, "NICECATCH_PANEL_FILE", "/tmp/nicecatch_panel.json"))


def _titular(context) -> dict | None:
    try:
        t = json.loads(_env(context, "NICECATCH_TITULAR") or "null")
        return t if isinstance(t, dict) else None
    except ValueError:
        return None


def _personas_panel(context) -> dict:
    """Personas y permisos que decidió la titular en el panel ({} si todavía no hay o no se pueden leer)."""
    try:
        return (_panel_store(context).load() or {}).get("personas") or {}
    except Exception as exc:  # leer permisos nunca frena una alerta
        print(json.dumps({"aviso": "permisos del panel no disponibles", "error": str(exc)[:200]}))
        return {}


def _rutina(context, esc) -> list[dict]:
    """Destinatarios de lo de rutina según los permisos del panel (nunca un grupo)."""
    return contactos_de_rutina(esc.contacts if esc else [], _personas_panel(context), _titular(context))


def _panel(context, esc=None) -> Panel:
    """Permisos por persona, sesiones y registro de accesos del panel web."""
    p = Panel(_panel_store(context), esc if esc is not None else _escalator(context),
              _metricas(context, _collar_de_metricas(context)), _reminders(context), _tz(),
              persona=_env(context, "NICECATCH_PERSONA") or "")
    p.configurar(_titular(context), _env(context, "NICECATCH_CONTACTS") or _env(context, "TELEGRAM_CHAT_ID"))
    return p


_PANEL_HTML = Path(nicecatch.__file__).resolve().parent / "panel_web" / "index.html"
_COOKIE = "nc_s"
_SEGURIDAD = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
              "Cache-Control": "no-store"}


def _http(status: int, body, headers: dict | None = None, html: bool = False) -> dict:
    h = {"Content-Type": "text/html; charset=utf-8" if html else "application/json; charset=utf-8", **_SEGURIDAD,
         **(headers or {})}
    if html:
        h["Content-Security-Policy"] = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' "
                                        "https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; "
                                        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
    return {"statusCode": status, "isBase64Encoded": False, "headers": h,
            "body": body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)}


def _cookie_de(event) -> str | None:
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    for parte in str(headers.get("cookie") or "").split(";"):
        k, _, v = parte.strip().partition("=")
        if k == _COOKIE and v:
            return v
    return None


def _panel_http(event, context) -> dict:
    """Panel web: la página y la API. La sesión va en una cookie HttpOnly; el permiso se revisa en cada pedido."""
    path = event.get("path") or ""
    rest = path[path.index("/panel") + len("/panel"):] if "/panel" in path else ""
    method = (event.get("httpMethod") or "GET").upper()
    body = event.get("body") or ""
    if event.get("isBase64Encoded") and body:
        body = base64.b64decode(body).decode("utf-8")
    if not rest.startswith("/api/"):
        if method != "GET":
            return _http(405, {"error": "método"})
        return _http(200, _PANEL_HTML.read_text(encoding="utf-8"), html=True)
    ruta = rest[len("/api/"):]
    panel = _panel(context)
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    if ruta == "canjear" and method == "POST":
        res = panel.canjear(json_body(body).get("token", ""), headers.get("user-agent", ""))
        if not res.get("ok"):
            return _http(400, {"ok": False, "motivo": res.get("motivo")})
        cookie = f"{_COOKIE}={res['sesion']}; Max-Age={res['max_age']}; Path=/; HttpOnly; Secure; SameSite=Strict"
        return _http(200, {"ok": True, "nombre": res["nombre"]}, {"Set-Cookie": cookie})
    if ruta == "salir" and method == "POST":
        panel.salir(_cookie_de(event) or "")
        return _http(200, {"ok": True}, {"Set-Cookie": f"{_COOKIE}=; Max-Age=0; Path=/; HttpOnly; Secure; SameSite=Strict"})
    if method in ("POST", "PUT") and "application/json" not in str(headers.get("content-type", "")):
        return _http(415, {"error": "se espera JSON"})  # junto con SameSite=Strict, frena pedidos de otros sitios
    quien = panel.quien(_cookie_de(event))
    if quien is None:
        return _http(401, {"error": "sin_sesion"})
    try:
        return _http(200, panel.api(method, ruta, event.get("queryStringParameters") or {}, json_body(body), quien))
    except Prohibido:
        return _http(403, {"error": "sin_permiso"})
    except NoEncontrado:
        return _http(404, {"error": "no_encontrado"})


def _escalator(context):
    contacts = parse_contacts(_env(context, "NICECATCH_CONTACTS") or _env(context, "TELEGRAM_CHAT_ID"))
    if not contacts:
        return None
    contacts = contactos_de_alertas(contacts, _personas_panel(context))  # la titular decide en el panel
    return Escalator(contacts, telegram_sender(_env(context, "TELEGRAM_BOT_TOKEN")), _store(context),
                     float(_env(context, "ESCALATE_AFTER_S", "120")))


def _persist(history, rec: dict) -> bool:
    """Guarda un registro sin frenar nunca el aviso (se llama después de avisar)."""
    try:
        history.add(rec)
        return True
    except Exception as exc:
        print(json.dumps({"error_historial": str(exc)[:200], "record": rec.get("id")}))
        return False


def _fallback_alert(context, text: str, exc: Exception) -> dict:
    """El estado de las alertas (OBS) no está disponible: aviso directo a TODOS los contactos, sin botones,
    para que la alerta llegue igual. Se pierde el escalamiento de este evento, no el aviso."""
    contacts = parse_contacts(_env(context, "NICECATCH_CONTACTS") or _env(context, "TELEGRAM_CHAT_ID"))
    send = telegram_sender(_env(context, "TELEGRAM_BOT_TOKEN"))
    sent = []
    for c in contacts:
        try:
            r = send(c["chat_id"], text + "\n(Aviso directo: el sistema de alertas tuvo un error; respondan por teléfono.)")
        except Exception as e2:
            r = {"sent": False, "reason": str(e2)}
        sent.append({"to": c.get("name"), "sent": bool((r or {}).get("sent"))})
    print(json.dumps({"error_estado": str(exc)[:200], "aviso_directo": sent}, ensure_ascii=False))
    return {"motivo": str(exc)[:200], "enviados": sent}


def _obs_put(context, key: str, body: bytes) -> str:
    """Escribe un objeto en el bucket del proyecto (o en /tmp sin OBS). Devuelve dónde quedó."""
    bucket = _env(context, "OBS_BUCKET")
    if not bucket:
        path = Path("/tmp") / key.replace("/", "_")
        path.write_bytes(body)
        return str(path)
    from obs import ObsClient
    client = ObsClient(access_key_id=_ctx(context, "getSecurityAccessKey", "getAccessKey") or _env(context, "OBS_AK"),
                       secret_access_key=_ctx(context, "getSecuritySecretKey", "getSecretKey") or _env(context, "OBS_SK"),
                       security_token=_ctx(context, "getSecurityToken"), server=_env(context, "OBS_SERVER"))
    resp = client.putContent(bucket, key, body)
    if resp.status >= 300:
        raise RuntimeError(f"OBS putContent {resp.status}: {key}")
    return f"obs://{bucket}/{key}"


def _export_labels(event, context):
    """Exporta las ventanas etiquetadas (etiquetas de contactos y caídas no detectadas) para el próximo
    entrenamiento en ModelArts. No cambia el modelo ni el estado de las alertas."""
    from nicecatch.exportar import export_labeled, to_npz_bytes

    days = float(event.get("dias", 30))
    now = time.time()
    records = _history(context).query(since=now - days * 86400, types={"decision"})
    state = _store(context).load()
    exp = export_labeled(records, state, implicit_negatives=bool(event.get("negativas_implicitas")), now=now)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(now))
    data = to_npz_bytes(exp)
    report = {**exp["report"], "registros_leidos": len(records), "dias": days, "exportado": stamp,
              "sha256": __import__("hashlib").sha256(data).hexdigest()}
    prefix = _env(context, "NICECATCH_EXPORT_PREFIX", "modelarts/etiquetas")
    out = {"archivo": _obs_put(context, f"{prefix}/{stamp}/ventanas_etiquetadas.npz", data)}
    _obs_put(context, f"{prefix}/{stamp}/informe.json", json.dumps({**report, "meta": exp["meta"]},
                                                                    ensure_ascii=False).encode("utf-8"))
    return _reply({"accion": "exportar_etiquetas", **report, **out})


_DEMO = None


def _demo_event(event) -> dict:
    """Arma un mensaje de IoTDA con una ventana real de FallAllD empaquetada (nicecatch/demo_ventanas.json),
    para probar el camino completo en la nube sin collar. Con "solo_registrar": true no abre alertas."""
    global _DEMO
    if _DEMO is None:
        _DEMO = json.loads((Path(__file__).resolve().parent / "nicecatch" / "demo_ventanas.json")
                           .read_text(encoding="utf-8"))
    name = event.get("muestra")
    if name not in _DEMO["ventanas"]:
        raise ValueError(f"muestra desconocida: {name}; hay {sorted(_DEMO['ventanas'])}")
    w = dict(_DEMO["ventanas"][name]["mensaje"])
    w["impact_ts_ms"] = int(event.get("impact_ts_ms", time.time() * 1000))
    return {"resource": "device.message", "event": "report", "solo_registrar": bool(event.get("solo_registrar")),
            "notify_data": {"header": {"device_id": event.get("device_id", "collar-demo")},
                            "body": {"name": "window", "content": w}}}


def _reply(out, status=200):
    print(json.dumps(out, ensure_ascii=False))
    return {"statusCode": status, "isBase64Encoded": False, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(out, ensure_ascii=False)}


def _save_offset(esc, offset: int) -> None:
    state = esc.store.load()  # se relee: el procesamiento pudo cambiar incidentes
    state["telegram_offset"] = int(offset)
    esc.store.save(state)


def _poll_telegram(esc, context) -> tuple[list[dict], list[dict]]:
    """Sin APIG no llega el webhook: el temporizador trae los botones y mensajes con getUpdates.
    Devuelve (resultados de los botones, mensajes para el agente). Los botones se procesan ya (rápido,
    sin LLM); los mensajes quedan para DESPUÉS del escalamiento (ver _timer)."""
    token = _env(context, "TELEGRAM_BOT_TOKEN")
    if not token or str(_env(context, "TELEGRAM_POLLING", "")).lower() not in ("1", "true", "si", "sí"):
        return [], []
    offset = esc.store.load().get("telegram_offset")
    updates = list(get_updates(token, offset, timeout_s=0))
    results, messages = [], []
    for update in updates:
        if callback_from_update(update):
            try:
                results.append(_handle_update(update, esc, context))
            except Exception as exc:  # un update roto no frena a los demás
                results.append({"trigger": "telegram", "ok": False, "reason": str(exc)})
        else:
            messages.append(update)
    if updates:
        first_msg = min((u.get("update_id", 0) for u in messages), default=None)
        _save_offset(esc, first_msg if first_msg is not None else int(updates[-1].get("update_id", 0)) + 1)
    return results, messages


AGENT_BUDGET_S = 30.0  # el temporizador corre con 60 s de límite: el agente nunca se come el escalamiento


def _timer(event, context):
    t0 = time.time()
    esc = _escalator(context)
    polled, messages = _poll_telegram(esc, context) if esc else ([], [])  # botones primero: «Lo atiendo» frena
    actions = esc.tick() if esc else []                                     # escalar y liberar SIEMPRE antes del LLM
    out = {"trigger": "timer", "escalations": [{"id": a["id"], "action": a["action"], "to": a.get("to")}
                                               for a in actions]}
    if esc:
        try:
            sent = _send_reminders(esc, context)
        except Exception as exc:  # un recordatorio roto nunca frena el escalamiento de alertas
            sent = [{"error": str(exc)}]
        if sent:
            out["reminders"] = sent
        try:
            aviso = _aviso_inactividad(esc, context)
        except Exception as exc:  # nunca frena el escalamiento
            aviso = [{"error": str(exc)}]
        if aviso:
            out["inactividad"] = aviso
        try:
            desc = _aviso_desconexion(esc, context)
        except Exception as exc:  # nunca frena el escalamiento
            desc = [{"error": str(exc)}]
        if desc:
            out["desconexion"] = desc
    for update in messages:  # mensajes para el agente, con presupuesto de tiempo
        if time.time() - t0 > AGENT_BUDGET_S:
            out["pendientes_para_el_proximo_minuto"] = len(messages) - messages.index(update)
            break
        _save_offset(esc, int(update.get("update_id", 0)) + 1)  # antes del LLM: un timeout no lo repite en bucle
        try:
            polled.append(_handle_update(update, esc, context))
        except Exception as exc:
            polled.append({"trigger": "telegram", "ok": False, "reason": str(exc)})
    if polled:
        out["telegram"] = polled
    return _reply(out)


def _telegram_webhook(event, context):
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    secret = _env(context, "TELEGRAM_WEBHOOK_SECRET")
    got = headers.get("x-telegram-bot-api-secret-token") or ""
    # sin secret configurado el webhook no acepta nada (falla cerrado): cualquiera podría mandar «Resuelto»
    if not secret or not hmac.compare_digest(str(got), str(secret)):
        return _reply({"trigger": "telegram", "ok": False, "reason": "secret inválido o no configurado"}, 403)
    body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")
    update = json.loads(body) if isinstance(body, str) else body
    esc = _escalator(context)
    if esc is None:
        return _reply({"trigger": "telegram", "ok": True, "ignored": True})
    return _reply(_handle_update(update, esc, context))


def _handle_update(update, esc, context) -> dict:
    """Un update de Telegram (webhook o getUpdates): botón de una alerta o mensaje para el agente."""
    cb = callback_from_update(update)
    if not cb:
        return _agent_message(update, esc, context)
    if cb["data"].startswith("cfg:"):  # botones de /ajustes (no son de una alerta)
        answer_callback(_env(context, "TELEGRAM_BOT_TOKEN"), cb["id"], "Listo")
        out = _ajustes_telegram(context, cb["chat_id"], cb.get("from_id") or cb["chat_id"], cb["data"][4:])
        return {"trigger": "telegram", "ok": True, "button": cb["data"], **out}
    res = esc.handle_callback(cb["data"], cb["chat_id"], cb.get("from_name"))
    answer_callback(_env(context, "TELEGRAM_BOT_TOKEN"), cb["id"],
                    res.get("toast", "Listo") if res.get("ok") else res.get("reason", ""))
    # "Resuelto" no apaga todavía la alerta del collar desde la nube (haría falta un
    # comando de IoTDA hacia el Master); el puente en modo --local sí lo hace.
    return {"trigger": "telegram", "ok": res.get("ok"), "button": cb["data"], "reason": res.get("reason")}


def _agent_message(update, esc, context) -> dict:
    """Mensaje de texto de un contacto: lo contesta el agente. (Sin memoria entre invocaciones.)"""
    m = message_from_update(update)
    from nicecatch.alert_delivery_test import handle_test
    if m and m["text"].strip().split() and m["text"].strip().split()[0].lower().split("@")[0] == "/prueba_alertas":
        result = handle_test(m, _env(context, "NC_TELEGRAM_BRIDGE_KEY"),
            lambda key: _obs_store(context,key),
            lambda chat,text: send_telegram(_env(context,"TELEGRAM_BOT_TOKEN"),chat,text),
            getattr(esc,"contacts",[]))
        return {"trigger":"telegram", **result}
    from nicecatch.telegram_pilot import pilot_message
    pilot = pilot_message(m, _env(context, "NC_TELEGRAM_BRIDGE_KEY"))
    if pilot is not None:
        sent = send_telegram(_env(context, "TELEGRAM_BOT_TOKEN"), m["chat_id"], pilot)
        return {"trigger": "telegram", "ok": True, "pilot": True, "sent": sent.get("sent")}
    if m and m["text"].strip().lower().split("@")[0] in ("/panel", "/start panel"):
        res = _panel(context, esc).crear_link(m.get("from_id") or m["chat_id"], m.get("chat_type"))
        sent = send_telegram(_env(context, "TELEGRAM_BOT_TOKEN"), m["chat_id"],
                             mensaje_link(res, _env(context, "NICECATCH_PANEL_URL") or ""))
        return {"trigger": "telegram", "ok": True, "panel_link": res.get("ok"), "sent": sent.get("sent")}
    if not m:
        return {"trigger": "telegram", "ok": True, "ignored": True}
    token = _env(context, "TELEGRAM_BOT_TOKEN")
    name = esc._contact_name(m["chat_id"])
    if m.get("chat_type") and m["chat_type"] != "private":  # en un grupo el asistente no muestra datos
        if name is None:
            return {"trigger": "telegram", "ok": True, "ignored": True}
        sent = send_telegram(token, m["chat_id"], "🔒 Por privacidad, al asistente se le pregunta por chat "
                                                  "privado: escribime directo 👋")
        return {"trigger": "telegram", "ok": True, "agent": False, "grupo": True, "sent": sent.get("sent")}
    cmd = m["text"].strip().split(maxsplit=1)
    if cmd and cmd[0].lower().split("@")[0] == "/ajustes":
        if name is None and not _es_titular(context, m.get("from_id") or m["chat_id"]):
            return {"trigger": "telegram", "ok": True, "ignored": True}  # a desconocidos no se les contesta
        out = _ajustes_telegram(context, m["chat_id"], m.get("from_id") or m["chat_id"], cmd[1] if len(cmd) > 1 else "")
        return {"trigger": "telegram", "ok": True, **out}
    personas = _personas_panel(context)
    quien = personas.get(str(m.get("from_id") or m["chat_id"])) if personas else None
    if quien is None and name is None:  # ni contacto ni persona del panel
        return {"trigger": "telegram", "ok": True, "ignored": True}
    if quien is not None and not (quien.get("alertas") or quien.get("rutina")):
        sent = send_telegram(token, m["chat_id"], "🚫 Tu cuenta no tiene permiso para consultar los datos. "
                                                  "Quien usa el collar decide quién puede.")
        return {"trigger": "telegram", "ok": True, "agent": False, "sin_permiso": True, "sent": sent.get("sent")}
    rutina = quien.get("rutina", False) if quien is not None else not personas  # sin panel: como antes
    agent = Agent(NiceCatchTools(_history(context), esc, None, reminders=_reminders(context) if rutina else None,
                                 weather=_weather(context),
                                 metricas=_metricas(context, _collar_de_metricas(context)) if rutina else None))
    answer = agent.reply(m["chat_id"], m["text"], m.get("from_name") or (quien or {}).get("nombre") or name)
    sent = send_telegram(token, m["chat_id"], answer)
    # el texto de la respuesta no se devuelve: lo que devuelve la función queda en los logs
    return {"trigger": "telegram", "ok": True, "agent": True, "rutina": rutina, "sent": sent.get("sent")}


_OBS_CTX = {}  # credenciales de la invocación actual (las temporales de la agencia cambian)


def _registry_fetch(key: str) -> bytes:
    """Lee un objeto del registro de modelos en OBS con las credenciales de la invocación actual."""
    from obs import ObsClient

    c = _OBS_CTX
    client = ObsClient(access_key_id=c["ak"], secret_access_key=c["sk"], security_token=c.get("token"),
                       server=c["server"])
    resp = client.getObject(c["bucket"], key, loadStreamInMemory=True)
    if resp.status >= 300:
        raise FileNotFoundError(f"OBS {resp.status}: {key}")
    return resp.body.buffer


def _setup_registry(context) -> None:
    bucket = _env(context, "OBS_BUCKET")
    if not bucket:
        return
    _OBS_CTX.update(bucket=bucket, server=_env(context, "OBS_SERVER"),
                    ak=_ctx(context, "getSecurityAccessKey", "getAccessKey") or _env(context, "OBS_AK"),
                    sk=_ctx(context, "getSecuritySecretKey", "getSecretKey") or _env(context, "OBS_SK"),
                    token=_ctx(context, "getSecurityToken"))
    if nicecatch._FETCH is not _registry_fetch:
        nicecatch.set_registry_fetch(_registry_fetch)


def handler(event, context):
    t0 = time.time()
    _setup_registry(context)
    if isinstance(event, str):
        event = json.loads(event)
    if event.get("trigger_type") == "TIMER":
        return _timer(event, context)
    if "httpMethod" in event:  # APIG: panel web (/panel...) o webhook de Telegram
        if "/panel" in (event.get("path") or ""):
            return _panel_http(event, context)
        return _telegram_webhook(event, context)
    if event.get("accion") == "nicecatch_virtual_batch_v1":
        # This path never reaches the live escalator, connectivity store or Telegram.
        from nicecatch.simulation_cloud import process
        if set(event) != {"accion", "batch"} or not _env(context, "OBS_BUCKET"):
            return _reply({"error": "simulation_unavailable"}, 503)
        try:
            result, status = process(event["batch"], lambda key: _obs_store(context, key))
            # The stored receipt remains the isolated replay result. Optional
            # Telegram delivery has a separate atomic claim and status in D1.
            if status == 200:
                from nicecatch.automatic_alert_test import deliver
                deliver(result, _env(context,"NC_TELEGRAM_BRIDGE_KEY"),
                        lambda chat,text:send_telegram(_env(context,"TELEGRAM_BOT_TOKEN"),chat,text))
            return _reply(result, status)
        except Exception:
            return _reply({"error": "simulation_unavailable"}, 503)
    if event.get("accion") == "exportar_etiquetas":   # paso 4 del ciclo (evento de prueba manual)
        return _export_labels(event, context)
    if event.get("accion") == "demo_ventana":          # ventana de FallAllD como si la mandara un collar
        event = _demo_event(event)
    est = CX.estado_de_iotda(event)
    if est is not None:  # regla de IoTDA «estado del dispositivo»: el receptor se conectó o se cortó
        msg = _conexion(context).cambio("receptor", est[1])
        return _reply({"device_id": est[0], "type": "device.status", "conectado": est[1],
                       "aviso": _avisar_conexion(context, [msg] if msg else [])})
    header = (event.get("notify_data") or {}).get("header") or {}
    device = header.get("device_id", "desconocido")
    content = _content(event)
    kind = content.get("type")

    history = _history(context)
    # Camino de alerta: primero se avisa, después se guarda. Si OBS (historial o estado) falla, el aviso
    # sale igual (directo a todos los contactos) y el registro se intenta después.
    if kind == "event" and content.get("event") == "sos":
        rec = make_record(content, device)
        esc = _escalator(context)
        if esc is None:  # sin contactos no hay aviso: las repeticiones se reconocen por el historial
            recent = history.query(since=time.time() - 600, device=device, events={"sos"})
            if any(r.get("ts_ms") == content.get("ts_ms") for r in recent):
                return _reply({"device_id": device, "type": "sos", "duplicate": True})
        try:  # el escalador ya ignora las repeticiones (el collar manda el SOS 3 veces con el mismo ts_ms)
            inc = esc.open_incident("sos", device, sos_key(device, content),
                                    "Pulsación larga del botón (no pasa por el modelo).", ref=rec["id"]) if esc else None
            fallback = None
        except Exception as exc:
            inc, fallback = None, _fallback_alert(context, f"🆘 SOS de {device}: pidió ayuda con el botón del collar.", exc)
        if inc is not None or fallback is not None or esc is None:  # una repetición no se guarda otra vez
            _persist(history, rec)
        return _reply({"device_id": device, "type": "sos", "action": "alert",
                       "incident": inc["id"] if inc else None, "duplicate": bool(esc) and inc is None and not fallback,
                       "aviso_directo": fallback, "latency_ms": round((time.time() - t0) * 1000, 1)})

    if kind == "event" and content.get("event") == "checkin_ok":
        # la persona apretó el botón cuando el collar le preguntó: se cierra la alerta en espera
        rec = make_record(content, device)
        esc = _escalator(context)
        out = on_wearer_ok(esc, device, content) if esc else {"incident": None, "cancelled": False}
        _persist(history, rec)
        return _reply({"device_id": device, "type": "checkin_ok", "record_id": rec["id"], **out})

    if kind == "event" and content.get("event") in ("fall_confirmed", "ai_fall"):
        # El collar confirmó (sus reglas o su IA): se avisa ya; la ventana llega después y la IA suma una nota
        rec = make_record(content, device)
        esc = _escalator(context)
        edge = content.get("event") == "ai_fall"
        try:
            out = on_collar_fall(esc, device, content, rec["id"]) if esc else {"incident": None}
        except Exception as exc:
            out = {"incident": None, "aviso_directo": _fallback_alert(
                context, f"🚨 Posible caída de {device} ({'IA del collar' if edge else 'el collar la confirmó'}).", exc)}
        _persist(history, rec)
        return _reply({"device_id": device, "type": content.get("event"),
                       "action": "alert_collar_ai_live" if edge else "alert_collar_live", **out,
                       "latency_ms": round((time.time() - t0) * 1000, 1)})

    if kind == "activity":
        # 15 minutos de resumen del collar: se guardan por día para las métricas (no van al historial)
        minutos = MET.minutos_de_mensaje(content, time.time())
        store = _metricas(context, device)
        n = store.agregar(minutos)
        store.store_para("ultimo.json").save({"device": device, "t": time.time()})
        try:  # llegó algo del collar: receptor y collar están conectados (por si se perdió un aviso de estado)
            cx = _conexion(context)
            vuelta = [m for m in (cx.cambio("receptor", True), cx.cambio("collar", True)) if m]
            _avisar_conexion(context, vuelta)
        except Exception as exc:
            print(json.dumps({"aviso": "estado de conexión no disponible", "error": str(exc)[:200]}))
        return _reply({"device_id": device, "type": "activity", "minutos": n, "seq": content.get("seq")})

    if kind != "window":
        # eventos, estado y enlace: se registran (los usa el agente)
        rec = history.record(content, device) if kind in RECORDED_TYPES else None
        out = {"device_id": device, "type": kind, "stored": rec is not None}
        if kind == "link" and "paired" in content:  # el receptor perdió o recuperó al collar
            try:
                cx = _conexion(context)
                msgs = [m for m in (cx.cambio("receptor", True), cx.cambio("collar", bool(content["paired"]))) if m]
                out["aviso"] = _avisar_conexion(context, msgs)
            except Exception as exc:
                out["aviso_error"] = str(exc)[:200]
        return _reply(out)

    prob, source = _modelarts_probability(context, content)
    result = analyze_window_message(content, probability_override=prob)
    result["model_source"] = source
    result["device_id"] = device
    rec = decision_record(result, content, device)
    result["record_id"] = rec["id"]

    esc = None if event.get("solo_registrar") else _escalator(context)
    if esc is None:
        result["incident"] = None
        if result["notify"]:
            result["reason_no_alert"] = ("demo solo_registrar: no se avisa" if event.get("solo_registrar")
                                         else "faltan NICECATCH_CONTACTS o TELEGRAM_CHAT_ID")
    else:
        from nicecatch.policy import Decision
        try:
            result.update(on_window_decision(esc, device, content, Decision(**result["decision"]), result["window_id"],
                                             rec["id"], _checkin_s(context)))
        except Exception as exc:
            result["incident"] = None
            if result["notify"]:
                result["aviso_directo"] = _fallback_alert(context, f"🚨 Posible caída de {device}: "
                                                          f"{result['decision']['reason']}", exc)
    _persist(history, rec)
    result["latency_ms"] = round((time.time() - t0) * 1000, 1)
    return _reply(result)

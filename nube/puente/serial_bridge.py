"""
Puente NiceCatch: lee las líneas JSON del Master por USB y las manda a la nube.

  Collar --ESP-NOW--> Master --USB--> este puente --MQTT/TLS--> IoTDA --> FunctionGraph (+ModelArts)

Dos modos, combinables:
  --iotda   publica cada mensaje en IoTDA como mensaje de dispositivo
            (tópico $oc/devices/{device_id}/sys/messages/up).
  --local   corre el modelo y la política acá mismo, sin nube. Sirve para la
            demo sin cuenta de Huawei Cloud y como respaldo.

Quién decide (nicecatch/policy.py y alerts.py): lo que confirma el collar
avisa en el momento, sin esperar a la IA; cuando llega la ventana, la IA le suma
una nota («coincide» o «la ve dudosa»). Si el collar descartó un impacto y la
IA ve una caída, la IA abre su propia alerta.

Respaldo: con --iotda, si no hay conexión con IoTDA, decide el puente con el
mismo modelo y la misma regla. Si tampoco hay Internet, las alertas quedan
pendientes y se reintentan (escalation.py) hasta que vuelva la conexión.

SOS (botón del collar, 3 s): siempre es alerta, no pasa por el modelo. El
collar lo manda 3 veces con el mismo ts_ms; acá se cuenta una sola.

Escalamiento (nicecatch/escalation.py): con NICECATCH_CONTACTS cada alerta
abre un incidente: aviso al primer contacto con botones "Lo atiendo" /
"Resuelto"; si nadie responde en --escalate-after s, al siguiente; si nadie,
"nadie confirmó" a todos. En modo --local el puente lee los botones de Telegram
(getUpdates) y "Resuelto" le manda {"cmd":"reset_alert"} al Master (apaga la
alerta del collar). Con --iotda y nube andando, eso lo hace FunctionGraph.

Agente (nicecatch/agent.py): con --local y contactos configurados, los
mensajes de texto de los contactos en el chat del bot los contesta el agente
(LLM de Huawei Cloud, MAAS_API_KEY) con los datos del historial (--history).
/estado, /alertas y /resumen andan sin LLM. El servidor MCP
(mcp_server/server.py) lee el mismo historial e incidentes y deja comandos en
--commands, que este puente le manda al Master.

Ojo: el puerto serie lo puede usar este puente o la webapp, no los dos a la vez.

Ejemplos:
  python serial_bridge.py --port COM5 --local
  python serial_bridge.py --port /dev/ttyUSB0 --iotda --host xxxx.iot-mqtts.sa-brazil-1.myhuaweicloud.com \\
      --device-id <device_id> --secret <secret>
  python serial_bridge.py --replay lineas_del_master.txt --local

Credenciales también por variables de entorno: IOTDA_HOST, IOTDA_DEVICE_ID,
IOTDA_SECRET, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID (un solo contacto) o
NICECATCH_CONTACTS='[{"name":"Hija","chat_id":"111"},{"name":"Vecino","chat_id":"222"}]',
ESCALATE_AFTER_S.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import ssl
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from nicecatch import alert_text, analyze_window_message  # noqa: E402
from nicecatch.escalation import (Escalator, JsonFileStore, MemoryStore, kind_for_decision,  # noqa: E402
                                     parse_contacts, sos_key, window_key)
from nicecatch.agent import Agent  # noqa: E402
from nicecatch.alerts import on_collar_fall, on_wearer_ok, on_window_decision  # noqa: E402
from nicecatch.history import RECORDED_TYPES, JsonlHistory, MemoryHistory, decision_record  # noqa: E402
from nicecatch.notify import (answer_callback, callback_from_update, get_updates,  # noqa: E402
                                 message_from_update, send_telegram, telegram_sender)
from nicecatch.reminders import Reminders, deliver  # noqa: E402
from nicecatch.tools import CommandQueue, NiceCatchTools, _tz  # noqa: E402
from nicecatch.weather import Weather  # noqa: E402
from nicecatch.policy import Decision  # noqa: E402

FORWARDED_TYPES = {"window", "window_incomplete", "event", "status", "link", "activity"}


# --- IoTDA --------------------------------------------------------------------

def iotda_credentials(device_id: str, secret: str, now: datetime | None = None) -> dict:
    """ClientId, usuario y contraseña de IoTDA (autenticación por secreto).

    ClientId = {device_id}_0_0_{AAAAMMDDHH en UTC}
               (0: el id es el device_id; 0: la plataforma no exige que el reloj coincida)
    Usuario  = device_id
    Clave    = HMAC-SHA256 del secreto, usando el timestamp como clave
    """
    ts = (now or datetime.now(timezone.utc)).strftime("%Y%m%d%H")
    password = hmac.new(ts.encode("utf-8"), secret.encode("utf-8"), hashlib.sha256).hexdigest()
    return {"client_id": f"{device_id}_0_0_{ts}", "username": device_id, "password": password}


def iotda_topic(device_id: str) -> str:
    return f"$oc/devices/{device_id}/sys/messages/up"


def iotda_payload(msg: dict) -> str:
    """Formato de sistema de IoTDA: el mensaje del Master va en "content"."""
    return json.dumps({"name": msg.get("type", "unknown"), "content": msg}, separators=(",", ":"))


class IotdaClient:
    def __init__(self, host: str, device_id: str, secret: str, port: int = 8883, ca: str | None = None,
                 topic: str | None = None):
        import paho.mqtt.client as mqtt  # pip install paho-mqtt

        self.device_id = device_id
        self.topic = topic or iotda_topic(device_id)
        creds = iotda_credentials(device_id, secret)
        try:
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=creds["client_id"])
        except AttributeError:  # paho-mqtt 1.x
            self.client = mqtt.Client(client_id=creds["client_id"])
        self.client.username_pw_set(creds["username"], creds["password"])
        if port == 8883:
            self.client.tls_set(ca_certs=ca, cert_reqs=ssl.CERT_REQUIRED)
        self.connected = False
        self._pending = []
        self.client.on_connect = lambda c, u, f, rc, p=None: self._set(rc == 0, rc)
        self.client.on_disconnect = lambda c, u, *a: self._set(False, "desconectado")
        self.client.connect_async(host, port, keepalive=120)
        self.client.loop_start()

    def _set(self, ok, rc):
        self.connected = ok
        print(f"[iotda] {'conectado' if ok else f'sin conexión ({rc})'}", file=sys.stderr)

    def publish(self, msg: dict) -> bool:
        if not self.connected:
            return False
        info = self.client.publish(self.topic, iotda_payload(msg), qos=1)
        self._pending.append(info)
        self._pending = [i for i in self._pending if not i.is_published()]
        return info.rc == 0

    def close(self, timeout_s: float = 10.0) -> None:
        """Espera los publish QoS 1 pendientes (si no, --replay puede salir antes de mandarlos)."""
        for info in self._pending:
            try:
                info.wait_for_publish(timeout=timeout_s)
            except (RuntimeError, ValueError, TypeError):
                pass
        self.client.loop_stop()
        self.client.disconnect()


# --- Fuentes de líneas ----------------------------------------------------------

def lines_from_serial(ser):
    buf = b""
    while True:
        buf += ser.read(ser.in_waiting or 1)
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            yield line.decode("utf-8", errors="replace").strip()


def lines_from_file(path: str):
    with open(path, encoding="utf-8") as f:
        for line in f:
            yield line.strip()


# --- Bucle principal --------------------------------------------------------------

SOS_DEDUPE_S = 600
_seen_sos: dict[str, float] = {}


def _first_time(key: str) -> bool:
    """El collar manda cada SOS 3 veces con el mismo ts_ms: cuenta solo el primero."""
    now = time.time()
    for k, t in list(_seen_sos.items()):
        if now - t > SOS_DEDUPE_S:
            del _seen_sos[k]
    if key in _seen_sos:
        return False
    _seen_sos[key] = now
    return True


def _alert(kind: str, device: str, key: str, text: str, detail: str, escalator: Escalator | None,
           ref: str | None = None) -> dict:
    """Avisa: con escalador abre un incidente; si no, un mensaje directo a TELEGRAM_CHAT_ID."""
    print(text, file=sys.stderr)
    if escalator is not None:
        inc = escalator.open_incident(kind, device, key, detail, ref=ref)
        return {"incident": inc["id"] if inc else None, "duplicate": inc is None}
    return {"telegram": send_telegram(os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID"), text)}


_edge_alerts: dict[str, list] = {}  # ts_ms de los ai_fall ya avisados (modo sin contactos)


def _edge_already_alerted(device: str, impact_ts_ms, max_delay_ms: int = 8000) -> bool:
    """Sin escalador: que la ventana no repita el aviso que ya dio la IA del collar."""
    if impact_ts_ms is None:
        return False
    return any(ts is not None and 0 <= ts - impact_ts_ms <= max_delay_ms for ts in _edge_alerts.get(device, []))


def handle(msg: dict, args, iotda: IotdaClient | None, log, escalator: Escalator | None = None,
           history=None) -> dict | None:
    kind = msg.get("type")
    device = args.device_id or "collar"
    published = iotda.publish(msg) if iotda else False
    decide_here = args.local or (iotda is not None and not published)  # si la nube no lo recibió, decide el puente
    result = None

    if kind == "event" and msg.get("event") == "sos":
        key = sos_key(device, msg)
        if not _first_time(key):
            return None  # repetición
        rec = history.record(msg, device) if history is not None else None
        if not decide_here:
            return None  # lo atiende FunctionGraph
        line = {"event": "sos", "ts_ms": msg.get("ts_ms"), "action": "alert", "published_to_iotda": published}
        line.update(_alert("sos", device, key, f"🆘 SOS: pidió ayuda con el botón del collar\nDispositivo: {device}",
                           "Pulsación larga del botón (no pasa por el modelo).", escalator,
                           rec["id"] if rec else None))
        log(line)
        return line

    rec = history.record(msg, device) if history is not None and kind in RECORDED_TYPES else None

    if kind == "event" and msg.get("event") == "checkin_ok":
        # la persona respondió «estoy bien» en el collar: se cierra la alerta en espera (si la hay)
        if not decide_here or escalator is None:
            return None
        line = {"event": "checkin_ok", "ts_ms": msg.get("ts_ms"), **on_wearer_ok(escalator, device, msg)}
        log(line)
        return line

    if kind == "event" and msg.get("event") in ("fall_confirmed", "ai_fall"):
        if not decide_here:
            return None  # lo atiende FunctionGraph
        # El collar confirmó (sus reglas o su IA): se avisa ya, sin esperar a la nube
        # (la ventana llega después y la IA de la nube suma una nota)
        edge = msg.get("event") == "ai_fall"
        if edge:
            _edge_alerts.setdefault(device, []).append(msg.get("ts_ms"))
        line = {"event": msg.get("event"), "ts_ms": msg.get("ts_ms"),
                "action": "alert_collar_ai_live" if edge else "alert_collar_live", "published_to_iotda": published}
        text = (f"🚨 Posible caída: la detectó la IA del collar\nDispositivo: {device}" if edge
                else f"🚨 Posible caída: el collar la confirmó\nDispositivo: {device}")
        if escalator is not None:
            line.update(on_collar_fall(escalator, device, msg, rec["id"] if rec else None))
        else:
            line.update(_alert("fall_ai_edge" if edge else "fall_collar_live", device,
                               f"{device}:fall:{msg.get('ts_ms')}", text, "", None))
        print(text, file=sys.stderr)
        log(line)
        return line

    if kind == "window" and decide_here:
        result = analyze_window_message(msg)  # sin nube, el puente usa el mismo modelo y la misma regla

    if result:
        decision = Decision(**result["decision"])
        drec = history.add(decision_record(result, msg, device)) if history is not None else None
        line = {"window_id": result["window_id"], "action": decision.action,
                "probability": decision.probability, "reason": decision.reason,
                "published_to_iotda": published}
        if escalator is not None:
            line.update(on_window_decision(escalator, device, msg, decision, result["window_id"],
                                           drec["id"] if drec else None, getattr(args, "checkin_s", 0.0)))
        elif (decision.notify and decision.collar_outcome != "fall_confirmed"
              and not _edge_already_alerted(device, msg.get("impact_ts_ms"))):
            text = alert_text(decision, device, result["window_id"])
            line.update(_alert(kind_for_decision(decision.action), device, window_key(device, msg), text,
                               decision.reason, None))
        log(line)
        return line
    if kind == "window_incomplete":
        log({"window_id": msg.get("id"), "action": "window_incomplete",
             "received": msg.get("received"), "expected": msg.get("expected"), "published_to_iotda": published})
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--port", help="puerto serie del Master (COM5, /dev/ttyUSB0)")
    src.add_argument("--replay", help="archivo con líneas del Master (pruebas)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--local", action="store_true", help="correr el modelo acá (sin nube)")
    ap.add_argument("--iotda", action="store_true", help="publicar en IoTDA")
    ap.add_argument("--host", default=os.environ.get("IOTDA_HOST"))
    ap.add_argument("--mqtt-port", type=int, default=8883)
    ap.add_argument("--ca", default=os.environ.get("IOTDA_CA"), help="certificado CA de IoTDA (.pem)")
    ap.add_argument("--device-id", default=os.environ.get("IOTDA_DEVICE_ID"))
    ap.add_argument("--secret", default=os.environ.get("IOTDA_SECRET"))
    ap.add_argument("--topic", help="otro tópico (solo para probar con un broker local: muchos rechazan los que empiezan con $)")
    ap.add_argument("--log", help="guardar cada decisión en este archivo (JSON por línea)")
    ap.add_argument("--checkin-s", type=float, default=float(os.environ.get("NICECATCH_CHECKIN_S", "0")),
                    help="espera de las alertas de nivel check mientras el collar pregunta (0 = sin buzzer)")
    ap.add_argument("--escalate-after", type=float, default=float(os.environ.get("ESCALATE_AFTER_S", "120")),
                    help="segundos sin 'Lo atiendo' antes de avisar al siguiente contacto (120)")
    ap.add_argument("--state", help="archivo JSON donde guardar los incidentes (si no, en memoria)")
    ap.add_argument("--history", help="historial JSONL para el agente y el servidor MCP (si no, en memoria)")
    ap.add_argument("--commands", help="cola de comandos al collar que deja el servidor MCP (archivo JSON)")
    ap.add_argument("--no-agent", action="store_true", help="no contestar mensajes de texto en Telegram")
    ap.add_argument("--reminders", help="archivo JSON de recordatorios de turnos y medicación (si no, en memoria)")
    args = ap.parse_args(argv)
    if not (args.local or args.iotda):
        ap.error("elegí --local, --iotda o los dos")

    iotda = None
    if args.iotda:
        if not (args.host and args.device_id and args.secret):
            ap.error("--iotda necesita --host, --device-id y --secret (o IOTDA_HOST/IOTDA_DEVICE_ID/IOTDA_SECRET)")
        iotda = IotdaClient(args.host, args.device_id, args.secret, args.mqtt_port, args.ca, args.topic)
        for _ in range(50):  # hasta 5 s para conectar antes de arrancar
            if iotda.connected:
                break
            time.sleep(0.1)

    log_file = open(args.log, "a", encoding="utf-8") if args.log else None

    def log(obj):
        line = json.dumps(obj, ensure_ascii=False)
        print(line)
        if log_file:
            log_file.write(line + "\n")
            log_file.flush()

    ser = None
    if args.port:
        import serial  # pip install pyserial

        ser = serial.Serial(args.port, args.baud, timeout=1)

    def send_to_master(cmd: dict) -> bool:
        if ser is None:
            return False
        # compacto: el Master busca '"value":true' literal (sin espacio)
        ser.write((json.dumps(cmd, separators=(",", ":")) + "\n").encode("utf-8"))
        return True

    history = JsonlHistory(args.history) if args.history else MemoryHistory()
    escalator = build_escalator(args)
    queue = CommandQueue(JsonFileStore(args.commands)) if args.commands else None
    agent = None
    reminders = Reminders(JsonFileStore(args.reminders) if args.reminders else MemoryStore(), _tz())
    if escalator is not None and args.local and not args.no_agent:
        agent = Agent(NiceCatchTools(history, escalator, send_to_master, reminders=reminders, weather=Weather()))
    stop = threading.Event()
    if escalator is not None or queue is not None:
        threading.Thread(target=service_loop, args=(escalator, agent, queue, args, send_to_master, log, stop,
                                                    reminders), daemon=True).start()

    lines = lines_from_serial(ser) if ser is not None else lines_from_file(args.replay)
    try:
        for line in lines:
            if not line.startswith("{"):
                continue  # logs del firmware
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("type") in FORWARDED_TYPES:
                handle(msg, args, iotda, log, escalator, history)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        if iotda is not None:
            iotda.close()
        if ser is not None:
            ser.close()
        if log_file:
            log_file.close()


def build_escalator(args) -> Escalator | None:
    contacts = parse_contacts(os.environ.get("NICECATCH_CONTACTS") or os.environ.get("TELEGRAM_CHAT_ID"))
    if not contacts:
        return None
    store = JsonFileStore(args.state) if args.state else MemoryStore()
    return Escalator(contacts, telegram_sender(os.environ.get("TELEGRAM_BOT_TOKEN")), store, args.escalate_after)


CLOSING_BUTTONS = ("res",)  # las etiquetas no cierran la alerta


def on_button(escalator: Escalator, cb: dict, send_to_master, log) -> dict:
    """Un botón de Telegram: "Lo atiendo" frena el escalamiento; "Resuelto" cierra y apaga la alerta
    del collar. Las etiquetas («Fue caída», «No fue caída», «No sé») solo clasifican."""
    res = escalator.handle_callback(cb["data"], cb["chat_id"], cb.get("from_name"))
    closes = bool(res.get("ok") and res["action"] in CLOSING_BUTTONS)
    if closes:
        send_to_master({"cmd": "reset_alert"})
    log({"button": cb["data"], "from": cb.get("from_name"), "ok": res.get("ok"),
         "reason": res.get("reason"), "reset_sent": closes})
    return res


def on_message(agent: Agent, escalator: Escalator, m: dict, token: str | None, log) -> str | None:
    """Mensaje de texto al bot: lo contesta el agente, solo si viene de un contacto."""
    name = escalator._contact_name(m["chat_id"])
    if name is None:
        log({"message_from_unknown_chat": m["chat_id"]})
        return None
    answer = agent.reply(m["chat_id"], m["text"], m.get("from_name") or name)
    send_telegram(token, m["chat_id"], answer)
    log({"agent": True, "chat": name, "question": m["text"][:200], "answer": answer[:500]})
    return answer


def send_reminders(reminders, escalator, token, log) -> list[dict]:
    """Recordatorios que tocan y el resumen de la mañana (NICECATCH_RESUMEN_HORA), a todos los contactos."""
    if reminders is None or escalator is None:
        return []
    hour = os.environ.get("NICECATCH_RESUMEN_HORA", "")
    digest = reminders.daily_digest(int(hour) if hour.strip().isdigit() else None, Weather().short_text)
    items = reminders.due() + ([digest] if digest else [])
    out = deliver(items, escalator.contacts, lambda chat, text: send_telegram(token, chat, text))
    for o in out:
        log({"reminder": o["id"], "sent_to": o["enviado_a"]})
    return out


def service_loop(escalator, agent, queue, args, send_to_master, log, stop: threading.Event, reminders=None):
    """Hilo de fondo: escalamiento, recordatorios, comandos que dejó el servidor MCP y, en modo --local,
    Telegram (botones y mensajes al agente)."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    poll = bool(token and args.local and escalator is not None)  # con --iotda Telegram va a FunctionGraph
    offset = None
    while not stop.is_set():
        if escalator is not None:
            for action in escalator.tick():
                log({"escalation": action["action"], "incident": action["id"], "to": action.get("to")})
        if args.local:  # con --iotda los recordatorios los manda FunctionGraph
            try:
                send_reminders(reminders, escalator, token, log)
            except Exception as exc:
                log({"reminder_error": str(exc)})
        if queue is not None:
            for cmd in queue.pop_all():
                log({"command_from_mcp": cmd, "sent": send_to_master(cmd)})
        if not poll:
            stop.wait(2)
            continue
        updates = get_updates(token, offset, timeout_s=5)
        if not updates:
            stop.wait(0.5)  # sin novedades o sin red: no girar en vacío
        for upd in updates:
            offset = upd["update_id"] + 1
            cb = callback_from_update(upd)
            if cb:
                res = on_button(escalator, cb, send_to_master, log)
                answer_callback(token, cb["id"], res.get("toast", "Listo") if res.get("ok") else res.get("reason", ""))
                continue
            m = message_from_update(upd)
            if m and agent is not None:
                # en otro hilo: el LLM puede tardar y no tiene que frenar los botones ni el escalamiento
                threading.Thread(target=on_message, args=(agent, escalator, m, token, log), daemon=True).start()


if __name__ == "__main__":
    main()

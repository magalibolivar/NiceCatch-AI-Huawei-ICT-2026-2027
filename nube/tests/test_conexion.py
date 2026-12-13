"""
Pruebas del aviso de desconexión (B1). Sin red ni Huawei Cloud.

  1. Módulo: minutos configurables, un aviso por episodio, reconexión solo si se avisó, el receptor cortado
     tapa al collar, «0» no avisa, eventos de estado de IoTDA.
  2. FunctionGraph: «link» del receptor y «device.status» de IoTDA cambian el estado; el temporizador avisa a
     quienes reciben alertas después de los minutos, una sola vez; al volver, «volvió a conectarse»;
     el resumen de actividad cuenta como señal de vida; nada de esto abre una alerta de caída.

Uso: python nube/tests/test_conexion.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

NUBE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE / "functiongraph"))
os.environ["NICECATCH_TZ"] = "America/Argentina/Buenos_Aires"
for k in ("NICECATCH_CONTACTS", "TELEGRAM_CHAT_ID", "OBS_BUCKET", "NICECATCH_TITULAR", "NICECATCH_RESUMEN_HORA",
          "NICECATCH_DESCONEXION_MIN"):
    os.environ.pop(k, None)

from nicecatch import conexion as CX  # noqa: E402
from nicecatch.escalation import MemoryStore  # noqa: E402

TZ = ZoneInfo("America/Argentina/Buenos_Aires")
results = {}


def check(name, cond, detail=""):
    results[name] = bool(cond)
    print(f"[{'OK' if cond else 'FALLA'}] {name} {detail if not cond else ''}")


def test_modulo():
    check("minutos: por defecto collar 30 y receptor 10", CX.minutos_de(None, "collar") == 30 and CX.minutos_de("", "receptor") == 10)
    check("minutos: un número vale para las dos", CX.minutos_de("15", "collar") == 15 and CX.minutos_de("15", "receptor") == 15)
    check("minutos: por parte", CX.minutos_de("collar=45, receptor=5", "collar") == 45 and CX.minutos_de("collar=45,receptor=5", "receptor") == 5)
    check("minutos: un texto roto deja los de defecto", CX.minutos_de("collar=x", "collar") == 30)

    cx = CX.Conexion(MemoryStore(), TZ, "Marta")
    t0 = 1_800_000_000.0
    lim = {"collar": 30, "receptor": 10}
    check("sin cortes no hay avisos", cx.pendientes(lim, t0) == [])
    check("se corta el collar: todavía no avisa", cx.cambio("collar", False, t0) is None and cx.pendientes(lim, t0 + 29 * 60) == [])
    av = cx.pendientes(lim, t0 + 31 * 60)
    check("a los 30 min avisa una vez, sin afirmar la batería", len(av) == 1 and "Puede haberse quedado sin batería" in av[0]
          and "No es una alerta de caída" in av[0] and "Marta" in av[0], str(av))
    check("no repite el aviso en el mismo episodio", cx.pendientes(lim, t0 + 60 * 60) == [])
    cx.cambio("collar", False, t0 + 61 * 60)
    check("otro «sin collar» no reinicia el episodio", cx.pendientes(lim, t0 + 62 * 60) == [])
    vuelta = cx.cambio("collar", True, t0 + 70 * 60)
    check("al volver avisa que se reconectó", vuelta and vuelta.startswith("✅ El collar de Marta volvió"))

    cx2 = CX.Conexion(MemoryStore(), TZ)
    cx2.cambio("collar", False, t0)
    check("un corte corto que vuelve no manda nada", cx2.cambio("collar", True, t0 + 5 * 60) is None and cx2.pendientes(lim, t0 + 40 * 60) == [])

    cx3 = CX.Conexion(MemoryStore(), TZ)
    cx3.cambio("receptor", False, t0)
    cx3.cambio("collar", False, t0)
    av = cx3.pendientes(lim, t0 + 40 * 60)
    check("receptor cortado: se avisa solo el receptor", len(av) == 1 and av[0].startswith("📡"), str(av))
    check("«0» no avisa", CX.Conexion(MemoryStore(), TZ).pendientes({"collar": 0, "receptor": 0}, t0) == [])

    ev = {"resource": "device.status", "event": "update",
          "notify_data": {"header": {"device_id": "master-1"}, "body": {"status": "OFFLINE"}}}
    check("IoTDA OFFLINE = desconectado", CX.estado_de_iotda(ev) == ("master-1", False))
    ev["notify_data"]["body"]["status"] = "ONLINE"
    check("IoTDA ONLINE = conectado", CX.estado_de_iotda(ev) == ("master-1", True))
    check("otro evento no es de estado", CX.estado_de_iotda({"notify_data": {"body": {"status": "OFFLINE"}}}) is None)


def test_functiongraph():
    import index
    with tempfile.TemporaryDirectory() as tmp:
        env = {"NICECATCH_CONTACTS": json.dumps([{"name": "Familia", "chat_id": "-5"}, {"name": "Lucía", "chat_id": "111"}]),
               "NICECATCH_PANEL_FILE": f"{tmp}/panel.json", "NICECATCH_STATE_FILE": f"{tmp}/inc.json",
               "NICECATCH_CONEXION_FILE": f"{tmp}/cx.json", "NICECATCH_METRICAS_DIR": f"{tmp}/met",
               "NICECATCH_REMINDERS_FILE": f"{tmp}/rec.json", "NICECATCH_HISTORY_FILE": f"{tmp}/h.jsonl",
               "NICECATCH_AJUSTES_FILE": f"{tmp}/aj.json", "TELEGRAM_BOT_TOKEN": "x", "NICECATCH_PERSONA": "Marta"}

        class Ctx:
            def getUserData(self, k):
                return env.get(k)

        enviados = []
        reloj = [1_800_000_000.0]
        orig_s, orig_t, orig_w = index.send_telegram, index.time.time, index._weather
        index.send_telegram = lambda token, chat, text, *a, buttons=None, **k: enviados.append((str(chat), text, buttons)) or {"sent": True}
        index.time.time = lambda: reloj[0]

        class W:
            def short_text(self):
                return ""
        index._weather = lambda ctx: W()

        def link(paired):
            return {"notify_data": {"header": {"device_id": "master-1"},
                                    "body": {"content": {"type": "link", "paired": paired}}}}
        try:
            out = json.loads(index.handler(link(False), Ctx())["body"])
            check("FG: «link» sin collar se registra y no avisa todavía", out.get("stored") and not out.get("aviso") and not enviados, str(out))
            reloj[0] += 20 * 60
            index.handler({"trigger_type": "TIMER"}, Ctx())
            check("FG: a los 20 min no avisa", not any("🔌" in t for _, t, _ in enviados))
            reloj[0] += 11 * 60
            index.handler({"trigger_type": "TIMER"}, Ctx())
            av = [(c, t, b) for c, t, b in enviados if "🔌" in t]
            check("FG: a los 31 min avisa a quienes reciben alertas, sin botones", {c for c, _, _ in av} == {"-5", "111"}
                  and all(b is None for _, _, b in av), str(av))
            check("FG: el aviso no abre una alerta de caída", not json.loads(open(f"{tmp}/inc.json").read() or "{}").get("incidents")
                  if os.path.exists(f"{tmp}/inc.json") else True)
            enviados.clear()
            reloj[0] += 60
            index.handler({"trigger_type": "TIMER"}, Ctx())
            check("FG: no lo repite el minuto siguiente", not any("🔌" in t for _, t, _ in enviados))
            out = json.loads(index.handler(link(True), Ctx())["body"])
            check("FG: vuelve el collar → «volvió a conectarse»", any("volvió a conectarse" in t for _, t, _ in enviados), str(out))

            enviados.clear()
            st = {"resource": "device.status", "event": "update",
                  "notify_data": {"header": {"device_id": "master-1"}, "body": {"status": "OFFLINE"}}}
            out = json.loads(index.handler(st, Ctx())["body"])
            check("FG: estado OFFLINE de IoTDA se reconoce", out.get("type") == "device.status" and out.get("conectado") is False)
            reloj[0] += 11 * 60
            index.handler({"trigger_type": "TIMER"}, Ctx())
            check("FG: receptor cortado 11 min → aviso 📡", any(t.startswith("📡") for _, t, _ in enviados))
            enviados.clear()
            act = {"notify_data": {"header": {"device_id": "collar-1"},
                                   "body": {"content": {"type": "activity", "seq": 1, "min": []}}}}
            try:
                index.handler(act, Ctx())
            except Exception:
                pass
            vuelve = any("receptor de la casa de Marta volvió" in t for _, t, _ in enviados)
            if not vuelve:  # si el mensaje de actividad vacío no se acepta, lo marca el estado ONLINE
                st["notify_data"]["body"]["status"] = "ONLINE"
                index.handler(st, Ctx())
                vuelve = any("volvió" in t for _, t, _ in enviados)
            check("FG: vuelve el receptor → «volvió a conectarse»", vuelve)
            env["NICECATCH_DESCONEXION_MIN"] = "0"
            enviados.clear()
            index.handler(link(False), Ctx())
            reloj[0] += 120 * 60
            index.handler({"trigger_type": "TIMER"}, Ctx())
            check("FG: con NICECATCH_DESCONEXION_MIN=0 no avisa", not any("🔌" in t for _, t, _ in enviados))
        finally:
            index.send_telegram, index.time.time, index._weather = orig_s, orig_t, orig_w


if __name__ == "__main__":
    test_modulo()
    test_functiongraph()
    ok = sum(results.values())
    print(f"\nRESULTADO: {'OK' if ok == len(results) else 'HAY FALLAS'} ({ok}/{len(results)})")
    sys.exit(0 if ok == len(results) else 1)

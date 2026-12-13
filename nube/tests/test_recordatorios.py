"""
Pruebas de recordatorios y clima (la parte "día a día" del agente). Sin red ni Huawei Cloud.

  1. Recordatorios: fechas, validaciones, avisos de turno (día anterior y 2 h antes), medicación
     diaria que se repite a la misma hora local, avisos atrasados, borrado, persistencia en archivo.
  2. Resumen de la mañana: una sola vez por día, con los recordatorios de hoy y el clima.
  3. Clima con Open-Meteo falso: coordenadas, ciudad por nombre, marcas (calor, lluvia, humedad), errores.
  4. Herramientas y agente: crear/listar/borrar por el LLM (con "quien" forzado), comandos
     /recordar /recordatorios /clima sin LLM.
  5. FunctionGraph: el temporizador manda los recordatorios a todos los contactos y un error
     en recordatorios no frena el escalamiento de alertas.

Uso: python nube/tests/test_recordatorios.py
"""
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

NUBE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE / "functiongraph"))
os.environ["NICECATCH_TZ"] = "America/Argentina/Buenos_Aires"
for k in ("NICECATCH_CONTACTS", "TELEGRAM_CHAT_ID", "MAAS_API_KEY", "TELEGRAM_BOT_TOKEN", "NICECATCH_UBICACION",
          "NICECATCH_RESUMEN_HORA"):
    os.environ.pop(k, None)

from nicecatch.agent import Agent  # noqa: E402
from nicecatch.escalation import Escalator, JsonFileStore, MemoryStore  # noqa: E402
from nicecatch.history import MemoryHistory  # noqa: E402
from nicecatch.reminders import Reminders, deliver, guess_type  # noqa: E402
from nicecatch.tools import NiceCatchTools  # noqa: E402
from nicecatch.weather import Weather, parse_location  # noqa: E402

BA = ZoneInfo("America/Argentina/Buenos_Aires")
CONTACTS = [{"name": "Hija", "chat_id": "111"}, {"name": "Vecino", "chat_id": "222"}]
results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def at(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=BA).timestamp()


def fake_meteo(calls=None, temp=34.0, hum=85, rain=70, fail=False):
    def fetch(url, timeout):
        if calls is not None:
            calls.append(url)
        if fail:
            raise OSError("sin red")
        if "geocoding" in url:
            if "Narnia" in url:
                return {}
            return {"results": [{"name": "Rosario", "admin1": "Santa Fe", "country": "Argentina",
                                 "latitude": -32.95, "longitude": -60.65}]}
        return {"current": {"time": "2026-12-03T10:00", "temperature_2m": temp, "relative_humidity_2m": hum,
                            "apparent_temperature": temp + 2, "weather_code": 2, "wind_speed_10m": 12.0},
                "daily": {"time": ["2026-12-03", "2026-12-04"], "temperature_2m_max": [temp + 1, 25.0],
                          "temperature_2m_min": [22.0, 3.0], "precipitation_probability_max": [rain, 10],
                          "weather_code": [61, 0]}}
    return fetch


# ---------------------------------------------------------------------------------------------
def test_reminders():
    clk = Clock(at(2026, 12, 3, 10))
    rem = Reminders(MemoryStore(), BA, clk)
    check("fecha: AAAA-MM-DD HH:MM en hora local", rem.parse_when("2026-12-10 15:30") == at(2026, 12, 10, 15, 30))
    check("fecha: DD/MM HH:MM usa el año actual", rem.parse_when("10/12 15:30") == at(2026, 12, 10, 15, 30))
    check("fecha: DD/MM de enero pasa al año siguiente", rem.parse_when("05/01 09:00") == at(2027, 1, 5, 9))
    for bad, why in (("mañana", "formato"), ("2026-12-01 10:00", "pasada")):
        try:
            rem.create("x", rem.parse_when(bad), "otro")
            check(f"rechaza fecha {why}", False)
        except ValueError as exc:
            check(f"rechaza fecha {why}", True, f"({exc})")
    check("tipo adivinado: turno / medicación / otro",
          (guess_type("Turno con la cardióloga"), guess_type("tomar la pastilla de presión"),
           guess_type("llamar a la tía")) == ("turno", "medicacion", "otro"))

    turno = rem.create("Turno con la cardióloga", at(2026, 12, 10, 15, 30), "turno", quien="Hija")
    pastilla = rem.create("Enalapril 10 mg (lo que indicó el médico)", at(2026, 12, 3, 20), "medicacion", "diario")
    check("crea con id y quién lo cargó", turno["id"] == "r1" and turno["creado_por"] == "Hija")

    check("antes de tiempo no avisa nada", rem.due() == [])
    clk.t = at(2026, 12, 3, 20, 0, ) + 30
    d = rem.due()
    check("medicación: avisa a la hora", len(d) == 1 and "💊" in d[0]["texto"] and "20:00" in d[0]["texto"])
    check("medicación: no repite el mismo aviso", rem.due() == [])
    nxt = next(r for r in rem.list() if r["id"] == pastilla["id"])
    check("medicación diaria: pasa al día siguiente a la misma hora", nxt["cuando"] == at(2026, 12, 4, 20))

    clk.t = at(2026, 12, 9, 15, 31)
    d = [x for x in rem.due() if x["id"] == "r1"]
    check("turno: avisa el día anterior", len(d) == 1 and "Mañana" in d[0]["texto"] and "15:30" in d[0]["texto"])
    clk.t = at(2026, 12, 10, 13, 31)
    d = [x for x in rem.due() if x["id"] == "r1"]
    check("turno: avisa 2 h antes", len(d) == 1 and "En 2 h" in d[0]["texto"])
    clk.t = at(2026, 12, 10, 17, 0)
    rem.due()
    check("turno: 1 h después de la hora se borra solo", all(r["id"] != "r1" for r in rem.list()))

    # turno cargado tarde: el aviso del día anterior ya pasó y no se manda a destiempo
    clk.t = at(2026, 12, 11, 10)
    late = rem.create("Turno kinesiología", at(2026, 12, 11, 18), "turno")
    clk.t = at(2026, 12, 11, 16, 1)
    d = [x for x in rem.due() if x["id"] == late["id"]]
    check("turno cargado el mismo día: solo el aviso de 2 h antes", len(d) == 1 and "En 2 h" in d[0]["texto"])

    # la función estuvo caída: un aviso atrasado más de 6 h se saltea, pero la repetición sigue
    clk.t = at(2026, 12, 12, 9)
    rem.due()  # pone al día los avisos pendientes (el de anoche a las 20 ya está muy atrasado)
    nxt = next(r for r in rem.list() if r["id"] == pastilla["id"])
    check("aviso atrasado > 6 h no se manda y la medicación sigue al día siguiente",
          nxt["cuando"] == at(2026, 12, 12, 20))

    check("borrar: existe", rem.delete(pastilla["id"]) is not None and rem.delete("r99") is None)

    with tempfile.TemporaryDirectory() as dd:
        f = Path(dd) / "r.json"
        a = Reminders(JsonFileStore(f), BA, clk)
        a.create("Odontóloga", at(2026, 12, 20, 9), "turno")
        b = Reminders(JsonFileStore(f), BA, clk)
        check("persiste en archivo (como en OBS)", [r["texto"] for r in b.list()] == ["Odontóloga"])

    sent = []
    out = deliver([{"id": "r5", "texto": "hola"}], CONTACTS,
                  lambda chat, text: sent.append((chat, text)) or {"sent": chat == "111"})
    check("deliver: a todos los contactos, informa a quién llegó", len(sent) == 2 and out[0]["enviado_a"] == ["Hija"])


def test_digest():
    clk = Clock(at(2026, 12, 3, 7, 59))
    rem = Reminders(MemoryStore(), BA, clk)
    rem.create("Turno traumatólogo", at(2026, 12, 3, 11), "turno")
    rem.create("Turno oculista", at(2026, 12, 5, 11), "turno")
    check("resumen: sin hora configurada no manda", rem.daily_digest(None) is None)
    check("resumen: antes de la hora no manda", rem.daily_digest(8) is None)
    clk.t = at(2026, 12, 3, 8, 0)
    txt = rem.daily_digest(8, lambda: "Clima en Buenos Aires: 30 °C.")
    check("resumen: trae los de hoy y el clima", txt and "11:00 Turno traumatólogo" in txt
          and "oculista" not in txt and "Clima" in txt, repr(txt))
    clk.t = at(2026, 12, 3, 9, 30)
    check("resumen: una sola vez por día", rem.daily_digest(8) is None)
    rem2 = Reminders(MemoryStore(), BA, Clock(at(2026, 12, 3, 22, 20)))
    check("resumen: fuera de la ventana (22:20) no manda un «Buen día»", rem2.daily_digest(8) is None)
    rem2.clock.t = at(2026, 12, 4, 9, 59)
    check("resumen: dentro de la ventana (9:59) sí manda", bool(rem2.daily_digest(8)))
    clk.t = at(2026, 12, 4, 8, 5)
    txt = rem.daily_digest(8, lambda: 1 / 0)
    check("resumen: al otro día vuelve, y si el clima falla sale igual", txt and "Sin turnos" in txt)


def test_weather():
    check("ubicación: coordenadas", parse_location("-34.6, -58.4")[:2] == (-34.6, -58.4))
    check("ubicación: vacía = Buenos Aires", parse_location("")[2] == "Buenos Aires")
    calls = []
    w = Weather("-34.61,-58.38", fetch=fake_meteo(calls))
    f = w.forecast(2)
    check("clima: ahora y 2 días", f["ahora"]["humedad_pct"] == 85 and len(f["dias"]) == 2)
    check("clima: marcas de calor, lluvia y humedad",
          "mucho calor" in f["dias"][0]["marcas"] and "lluvia probable" in f["dias"][0]["marcas"]
          and "humedad alta" in f["ahora"]["marcas"] and "frío" in f["dias"][1]["marcas"])
    check("clima: pide forecast_days y timezone=auto", "forecast_days=2" in calls[0] and "timezone=auto" in calls[0])
    line = w.short_text()
    check("clima: línea corta para el resumen", "Clima en" in line and "Ojo: mucho calor" in line, line)
    calls = []
    w = Weather("Rosario", fetch=fake_meteo(calls))
    f = w.forecast()
    check("clima: ciudad por nombre (geocoding)", f["lugar"].startswith("Rosario") and "geocoding" in calls[0])
    w.forecast()
    check("clima: la ciudad se resuelve una sola vez", sum("geocoding" in c for c in calls) == 1)
    check("clima: ciudad inexistente -> error claro", "error" in Weather("Narnia", fetch=fake_meteo()).forecast())
    check("clima: sin red -> error, no excepción", "error" in Weather("", fetch=fake_meteo(fail=True)).forecast())
    check("clima: sin red, el resumen dice no disponible",
          "no disponible" in Weather("", fetch=fake_meteo(fail=True)).short_text())


class ScriptLLM:
    def __init__(self, script):
        self.script, self.calls = list(script), []

    def __call__(self, messages, tools):
        self.calls.append([dict(m) for m in messages])
        step = self.script.pop(0)
        if isinstance(step, str):
            return {"role": "assistant", "content": step}
        return {"role": "assistant", "content": None,
                "tool_calls": [{"id": f"c{i}", "type": "function",
                                "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(step)]}


def build_tools(clk):
    esc = Escalator(CONTACTS, lambda *a, **k: {"sent": True}, MemoryStore(), clock=clk)
    return NiceCatchTools(MemoryHistory(), esc, None, clk, reminders=Reminders(MemoryStore(), BA, clk),
                          weather=Weather("", fetch=fake_meteo(temp=20, hum=50, rain=0)))


def test_agent():
    clk = Clock(at(2026, 12, 3, 10))  # jueves
    tools = build_tools(clk)
    llm = ScriptLLM([[("crear_recordatorio", {"texto": "Turno con la cardióloga", "fecha_hora": "2026-12-10 15:30",
                                              "tipo": "turno", "quien": "Otro"})],
                     "Listo, lo cargué para el jueves 10/12 a las 15:30."])
    a = Agent(tools, llm)
    a.reply("111", "recordale el turno con la cardióloga el jueves que viene a las 15:30", "Hija")
    res = [json.loads(m["content"]) for m in llm.calls[-1] if m["role"] == "tool"][0]
    check("agente: crea el recordatorio con la herramienta", res["ok"] and res["avisa"] == "el día anterior y 2 h antes")
    check("agente: «quien» es siempre el que escribe", res["recordatorio"]["cargado_por"] == "Hija")
    sysmsg = llm.calls[0][0]["content"]
    check("agente: el prompt trae el día de la semana y los límites médicos",
          "(jueves)" in sysmsg and "No sugieras dosis" in sysmsg)

    llm = ScriptLLM([[("crear_recordatorio", {"texto": "x", "fecha_hora": "ayer"})], "No pude."])
    Agent(tools, llm).reply("111", "recordá algo ayer", "Hija")
    res = [json.loads(m["content"]) for m in llm.calls[-1] if m["role"] == "tool"][0]
    check("agente: fecha inválida vuelve como error al modelo", res["ok"] is False and "fecha" in res["error"])

    llm = ScriptLLM([[("clima", {"dias": 1})], "Hoy 20 °C."])
    Agent(tools, llm).reply("111", "¿cómo está el día?", "Hija")
    res = [json.loads(m["content"]) for m in llm.calls[-1] if m["role"] == "tool"][0]
    check("agente: clima por herramienta", res["ahora"]["temperatura_c"] == 20)

    a = Agent(tools, ScriptLLM([]))  # sin LLM: los comandos no lo llaman
    out = a.reply("111", "/recordar 2026-12-04 09:00 tomar la pastilla de la presión", "Vecino")
    check("/recordar: carga sin LLM y adivina el tipo", out.startswith("Listo") and "a la hora" in out, out)
    out = a.reply("111", "/recordar mañana", "Vecino")
    check("/recordar: mal usado explica el formato", "Usalo así" in out)
    out = a.reply("111", "/recordatorios", "Hija")
    check("/recordatorios: lista con fecha e id", "cardióloga" in out and "pastilla" in out and "[r1]" in out, out)
    out = a.reply("111", "/clima", "Hija")
    check("/clima: una línea", "Clima en Buenos Aires" in out, out)
    check("/ayuda: menciona recordatorios y clima", "/recordatorios" in a.reply("111", "/ayuda") and "/clima" in a.reply("111", "/ayuda"))

    r = tools.borrar_recordatorio("r1")
    check("borrar_recordatorio por id", r["ok"] and r["borrado"]["texto"] == "Turno con la cardióloga")
    bare = NiceCatchTools(MemoryHistory())
    check("sin configurar: errores claros, sin excepción",
          "error" in bare.listar_recordatorios() and "error" in bare.clima()
          and bare.crear_recordatorio("x", "2026-12-10 10:00")["ok"] is False)


def test_functiongraph():
    import index
    sent = []
    index.send_telegram = lambda token, chat, text, **k: sent.append((chat, text)) or {"sent": True}
    with tempfile.TemporaryDirectory() as d:
        env = {"NICECATCH_CONTACTS": json.dumps(CONTACTS), "NICECATCH_STATE_FILE": str(Path(d) / "s.json"),
               "NICECATCH_HISTORY_FILE": str(Path(d) / "h.jsonl"),
               "NICECATCH_REMINDERS_FILE": str(Path(d) / "r.json"), "TELEGRAM_WEBHOOK_SECRET": "s3cr3t"}

        class Ctx:
            def getUserData(self, k):
                return env.get(k)

        def msg(text):
            return {"httpMethod": "POST", "headers": {"X-Telegram-Bot-Api-Secret-Token": "s3cr3t"}, "body": json.dumps(
                {"update_id": 9, "message": {"chat": {"id": 111}, "from": {"first_name": "Ana"}, "text": text}})}

        soon = datetime.fromtimestamp(index.time.time() + 120, BA)
        index.handler(msg(f"/recordar {soon:%Y-%m-%d %H:%M} tomar la pastilla"), Ctx())
        check("FunctionGraph: /recordar por Telegram guarda el recordatorio",
              sent and sent[-1][1].startswith("Listo") and (Path(d) / "r.json").exists(), sent[-1][1] if sent else "")
        sent.clear()
        out = json.loads(index.handler({"trigger_type": "TIMER"}, Ctx())["body"])
        check("FunctionGraph: el temporizador no manda antes de la hora", not out.get("reminders") and sent == [])

        real = index.time.time
        index.time.time = lambda: real() + 300  # cinco minutos después (es el mismo módulo time para todos)
        try:
            out = json.loads(index.handler({"trigger_type": "TIMER"}, Ctx())["body"])
        finally:
            index.time.time = real
        check("FunctionGraph: a la hora, el temporizador avisa a los dos contactos",
              [c for c, _ in sent] == ["111", "222"] and "💊" in sent[0][1]
              and out["reminders"][0]["enviado_a"] == ["Hija", "Vecino"], str(out.get("reminders")))

        orig = index._send_reminders
        index._send_reminders = lambda esc, ctx: 1 / 0
        try:
            out = json.loads(index.handler({"trigger_type": "TIMER"}, Ctx())["body"])
        finally:
            index._send_reminders = orig
        check("FunctionGraph: si fallan los recordatorios, el escalamiento sigue",
              "escalations" in out and "error" in out["reminders"][0])


def main():
    test_reminders()
    test_digest()
    test_weather()
    test_agent()
    test_functiongraph()
    ok = all(results.values())
    print(f"\nRESULTADO: {'OK' if ok else 'HAY FALLAS'} ({sum(results.values())}/{len(results)})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

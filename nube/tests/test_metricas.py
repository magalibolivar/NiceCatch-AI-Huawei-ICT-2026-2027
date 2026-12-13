"""
Pruebas de las métricas diarias (nicecatch/metricas.py) y su paso por FunctionGraph. Sin red ni Huawei Cloud.

Se arma una rutina sintética de 15 días (minuto a minuto, como los manda el collar): se acuesta ~23:30,
se levanta ~7:00, una levantada de noche, ~3.000 pasos en tres salidas, camina a ~100 pasos/min.

  1. Mensajes -> minutos: hora de cada minuto desde rx_unix, reenvío sin duplicar, filas rotas.
  2. Un día normal: pasos, cadencia, noche (acostarse, levantarse, levantadas), sin desvíos.
  3. Aprendiendo: con menos de 7 días no se compara ("todavía aprendiendo su rutina").
  4. Un día raro: 4 levantadas, la mitad de pasos, más lento, se mueve tarde -> los desvíos y el texto.
  5. Datos incompletos: collar en pausa medio día -> el día no se compara; sin datos -> sin texto.
  6. Aviso de inactividad: de día, collar puesto, N horas sin pasos; nada si estuvo en pausa o de noche.
  7. FunctionGraph: el mensaje "activity" se guarda por día; el resumen de la mañana suma el movimiento
     de ayer; el aviso de inactividad sale una sola vez por episodio y vuelve después de moverse.

Uso: python nube/tests/test_metricas.py
"""
import json
import os
import random
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

NUBE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE / "functiongraph"))
os.environ["NICECATCH_TZ"] = "America/Argentina/Buenos_Aires"
for k in ("NICECATCH_CONTACTS", "TELEGRAM_CHAT_ID", "MAAS_API_KEY", "TELEGRAM_BOT_TOKEN", "NICECATCH_UBICACION",
          "NICECATCH_RESUMEN_HORA", "OBS_BUCKET", "NICECATCH_INACTIVIDAD_H", "NICECATCH_COLLAR"):
    os.environ.pop(k, None)

from nicecatch import metricas as MET  # noqa: E402
from nicecatch.escalation import MemoryStore  # noqa: E402

BA = ZoneInfo("America/Argentina/Buenos_Aires")
results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


def t_local(fecha, h, mi=0):
    d = datetime.strptime(fecha, "%Y-%m-%d")
    return datetime(d.year, d.month, d.day, h, mi, tzinfo=BA).timestamp()


def minuto(t, act=3, pasos=0, quieto=58, postura=0, lev=0, acostado=0, std=3, cob=60):
    return {"t": int(t) - int(t) % 60, "actividad_mg": act, "pasos": pasos, "quieto_s": quieto, "postura": postura,
            "levantadas": lev, "acostado_s": acostado, "std_min_mg": std, "cobertura_s": cob}


def un_dia(fecha, rng, acostarse=(23, 30), levantarse=(7, 0), levantadas=(3,), pasos_dia=3000, cadencia=100,
           salidas=((10, 0), (13, 0), (18, 0)), pausa=None, mueve_desde=None):
    """Minutos de fecha 00:00 a 24:00. Noche: acostado de 00:00 a levantarse y desde acostarse.
    levantadas: horas (de esa madrugada) en que se levanta 5 minutos."""
    out = []
    t0 = t_local(fecha, 0)
    camina_min = max(1, pasos_dia // cadencia)
    por_salida = camina_min // len(salidas)
    caminar = set()
    for h, m in salidas:
        base = (h * 60 + m) + rng.randint(-10, 10)
        caminar |= set(range(base, base + por_salida))
    lev_min = {h * 60 + 15 + k for h in levantadas for k in range(5)}
    for k in range(24 * 60):
        t = t0 + k * 60
        hm = k
        en_cama = hm < levantarse[0] * 60 + levantarse[1] or hm >= acostarse[0] * 60 + acostarse[1]
        if pausa and pausa[0] * 60 <= hm < pausa[1] * 60:
            out.append(minuto(t, act=0, quieto=0, postura=3, cob=0, std=0))
        elif en_cama and hm not in lev_min:
            vuelve = (hm - 5) in lev_min  # el minuto en que vuelve a la cama no suma
            out.append(minuto(t, act=4, quieto=rng.choice([58, 59, 60, 40, 20]), postura=2, acostado=60, std=2))
        elif hm in lev_min:
            out.append(minuto(t, act=80, pasos=12 if hm % 5 == 1 else 0, quieto=10, postura=0,
                              lev=1 if hm % 5 == 0 and hm in lev_min and (hm - 1) not in lev_min else 0))
        elif hm in caminar and (mueve_desde is None or hm >= mueve_desde * 60):
            out.append(minuto(t, act=170, pasos=cadencia + rng.randint(-4, 4), quieto=0, postura=0, std=150))
        else:
            sentado_quieto = rng.random() < 0.5
            dar_vueltas = rng.random() < 0.05 and (mueve_desde is None or hm >= mueve_desde * 60)
            out.append(minuto(t, act=20 if not sentado_quieto else 5, pasos=12 if dar_vueltas else 0,
                              quieto=55 if sentado_quieto else 30, postura=0, std=4))
        if hm == levantarse[0] * 60 + levantarse[1]:
            out[-1]["levantadas"] = 1  # la de la mañana
    return out


def rutina(store, desde, dias, rng, **raro):
    for k in range(dias):
        fecha = (datetime.strptime(desde, "%Y-%m-%d") + timedelta(days=k)).strftime("%Y-%m-%d")
        kw = raro if k == dias - 1 else {}
        store.agregar(un_dia(fecha, rng, **kw))


def mem_store():
    stores = {}
    return MET.MinutosPorDia(lambda key: stores.setdefault(key, MemoryStore()), BA, "collar-1"), stores


# ---------------------------------------------------------------------------------------------
def test_mensajes():
    msg = {"type": "activity", "seq": 4, "end_uptime_s": 900, "rx_unix": 1765540830, "up_learned": 1,
           "min": [[3, 0, 58, 0, 0, 0, 3, 60]] * 14 + [[170, 104, 0, 0, 0, 0, 150, 60]]}
    ms = MET.minutos_de_mensaje(msg)
    check("mensaje: 15 minutos, el último termina en rx_unix", len(ms) == 15 and ms[-1]["t"] == 1765540800 - 60
          and ms[0]["t"] == 1765540800 - 15 * 60 and ms[-1]["pasos"] == 104, str(ms[-1]))
    check("mensaje: sin rx_unix usa la llegada", MET.minutos_de_mensaje({**msg, "rx_unix": 0}, 1765540830)[-1]["t"]
          == ms[-1]["t"])
    check("mensaje: filas rotas se saltean", len(MET.minutos_de_mensaje({**msg, "min": [[1, 2], "x", None,
                                                                                       [3, 0, 58, 0, 0, 0, 3, 60]]})) == 1)
    store, _ = mem_store()
    store.agregar(ms)
    store.agregar(ms)  # reenvío
    fecha = datetime.fromtimestamp(ms[0]["t"], BA).strftime("%Y-%m-%d")
    check("mensaje: un reenvío pisa los mismos minutos", len(store.dia(fecha)) == 15)


def test_dia_normal():
    rng = random.Random(1)
    store, _ = mem_store()
    rutina(store, "2026-11-20", 15, rng)
    inf = MET.informe(store, "2026-12-04", BA)
    h = inf["hoy"]
    check("normal: pasos del día ~3.500 (3 salidas + andar por la casa)", 3000 <= h["pasos"] <= 4000, str(h["pasos"]))
    check("normal: cadencia ~100 pasos/min", h["cadencia_pasos_min"] is not None and 96 <= h["cadencia_pasos_min"] <= 104,
          str(h["cadencia_pasos_min"]))
    check("normal: noche 23:30 -> 07:00, una levantada", h["acostarse"] == "23:30" and h["levantarse"] == "07:00"
          and h["levantadas_noche"] == 1, f"{h.get('acostarse')} {h.get('levantarse')} {h.get('levantadas_noche')}")
    check("normal: tiempo en cama ~7 h 30 (menos la levantada)", 440 <= h["en_cama_min"] <= 450, str(h["en_cama_min"]))
    check("normal: primer movimiento a la mañana", h["primer_movimiento"] is not None
          and "07:00" <= h["primer_movimiento"] <= "10:30", str(h["primer_movimiento"]))
    check("normal: base de 14 días y sin desvíos", inf["base"]["dias_dia"] == 14 and inf["desvios"] == []
          and not inf["aprendiendo"], str(inf["desvios"]))
    from nicecatch.history import MemoryHistory
    from nicecatch.tools import NiceCatchTools
    tools = NiceCatchTools(MemoryHistory(), metricas=store, clock=lambda: t_local("2026-12-05", 9))
    r = tools.actividad("ayer")
    r2 = tools.actividad("2026-12-04")
    check("agente: la herramienta actividad responde con los mismos números", r["dia"]["pasos"] == h["pasos"]
          and r == r2 and r["cambios"] == [] and "no es una medición médica" in r["aclaracion"]
          and "acostarse_t" not in r["dia"], str(r["dia"].get("pasos")))
    check("agente: fecha inválida", "error" in tools.actividad("el martes"))
    check("agente: sin métricas configuradas", "error" in NiceCatchTools(MemoryHistory()).actividad())
    txt = MET.texto_resumen(inf, "mamá")
    check("normal: texto del resumen", txt and "pasos" in txt and "en cama de 23:30 a 07:00" in txt
          and "se levantó 1 vez" in txt and "dentro de lo habitual" in txt, "\n" + (txt or ""))


def test_aprendiendo():
    rng = random.Random(2)
    store, _ = mem_store()
    rutina(store, "2026-11-30", 5, rng)
    inf = MET.informe(store, "2026-12-04", BA)
    txt = MET.texto_resumen(inf)
    check("aprendiendo: con 4 días previos no compara", inf["aprendiendo"] and inf["desvios"] == []
          and "aprendiendo su rutina (4 de 7" in txt, txt.splitlines()[-1])


def test_dia_raro():
    rng = random.Random(3)
    store, _ = mem_store()
    rutina(store, "2026-11-20", 15, rng, levantadas=(1, 2, 3, 4), pasos_dia=900, cadencia=84,
           salidas=((12, 30), (17, 0)), mueve_desde=12)
    inf = MET.informe(store, "2026-12-04", BA)
    d = " | ".join(inf["desvios"])
    check("raro: 4 levantadas de noche", "se levantó 4 veces (lo habitual: 1)" in d, d)
    check("raro: caminó menos", "Caminó bastante menos" in d, d)
    check("raro: más lento", "Camina más lento que su promedio (8" in d, d)
    check("raro: se movió más tarde", "Empezó a moverse más tarde" in d, d)
    txt = MET.texto_resumen(inf)
    check("raro: el texto los lista", "Para tener en cuenta:" in txt and txt.count("• ") >= 3, "\n" + txt)


def test_incompletos():
    rng = random.Random(4)
    store, _ = mem_store()
    rutina(store, "2026-11-20", 15, rng, pausa=(4, 22))
    inf = MET.informe(store, "2026-12-04", BA)
    check("pausa: el día no se compara (pocas horas con el collar)", not inf["hoy"]["dia_valido"]
          and not any("Caminó" in x or "lento" in x for x in inf["desvios"]), str(inf["hoy"]["horas_con_collar"]))
    check("pausa: el texto lo aclara", "el día queda incompleto" in MET.texto_resumen(inf))
    vacio, _ = mem_store()
    check("sin datos: no hay texto", MET.texto_resumen(MET.informe(vacio, "2026-12-04", BA)) is None)


def test_inactividad():
    rng = random.Random(5)
    fecha = "2026-12-04"
    quieto = [minuto(t_local(fecha, 9) + k * 60, quieto=58) for k in range(5 * 60)]  # 9:00 a 14:00 sin pasos
    antes = [minuto(t_local(fecha, 8, 50), pasos=60)]
    ahora = t_local(fecha, 14)
    r = MET.inactividad(antes + quieto, ahora, 4, BA)
    check("inactividad: 4 h sin pasos de día -> aviso", r is not None and r["desde"] == "08:51", str(r))
    con_paso = list(quieto)
    con_paso[200] = {**con_paso[200], "pasos": 30}
    check("inactividad: caminó en el medio -> nada", MET.inactividad(con_paso, ahora, 4, BA) is None)
    pausa = [{**m, "cobertura_s": 0, "postura": 3} if 60 <= i < 200 else m for i, m in enumerate(quieto)]
    check("inactividad: collar en pausa -> no se sabe, no avisa", MET.inactividad(pausa, ahora, 4, BA) is None)
    noche = [minuto(t_local(fecha, 0) + k * 60, postura=2, acostado=60) for k in range(6 * 60)]
    check("inactividad: de noche no avisa", MET.inactividad(noche, t_local(fecha, 5, 59), 4, BA) is None)
    check("inactividad: desactivado con 0", MET.inactividad(quieto, ahora, 0, BA) is None)
    del rng


def test_functiongraph():
    import index
    sent = []
    index.send_telegram = lambda token, chat, text, **k: sent.append((chat, text)) or {"sent": True}

    class SinClima:
        def __init__(self, *a):
            pass

        def short_text(self):
            return "Clima: (prueba sin red)"
    index.Weather = SinClima
    real = index.time.time
    with tempfile.TemporaryDirectory() as d:
        env = {"NICECATCH_CONTACTS": json.dumps([{"name": "Hija", "chat_id": "111"}]),
               "NICECATCH_STATE_FILE": str(Path(d) / "s.json"), "NICECATCH_HISTORY_FILE": str(Path(d) / "h.jsonl"),
               "NICECATCH_REMINDERS_FILE": str(Path(d) / "r.json"), "NICECATCH_METRICAS_DIR": str(Path(d) / "m"),
               "NICECATCH_RESUMEN_HORA": "8", "NICECATCH_PERSONA": "mamá", "NICECATCH_INACTIVIDAD_H": "3"}

        class Ctx:
            def getUserData(self, k):
                return env.get(k)

        rng = random.Random(6)
        mins = []
        for k in range(15):
            mins += un_dia((datetime(2026, 11, 20) + timedelta(days=k)).strftime("%Y-%m-%d"), rng)
        n_ok = 0
        for i in range(0, len(mins), 15):  # como los manda el Master: 15 minutos por mensaje
            chunk = mins[i:i + 15]
            msg = {"type": "activity", "seq": i // 15, "end_uptime_s": 0, "rx_unix": chunk[-1]["t"] + 60, "up_learned": 1,
                   "min": [[m[c] for c in MET.CAMPOS] for m in chunk]}
            ev = {"resource": "device.message", "event": "report",
                  "notify_data": {"header": {"device_id": "collar-1"}, "body": {"name": "activity", "content": msg}}}
            out = json.loads(index.handler(ev, Ctx())["body"])
            n_ok += out.get("minutos") == 15
        check("FunctionGraph: los mensajes activity se guardan por día", n_ok == len(mins) // 15
              and (Path(d) / "m" / "collar-1" / "2026-12-04.json").exists(), f"{n_ok} mensajes")

        index.time.time = lambda: t_local("2026-12-05", 8, 1)
        try:
            sent.clear()
            json.loads(index.handler({"trigger_type": "TIMER"}, Ctx())["body"])
        finally:
            index.time.time = real
        txt = sent[0][1] if sent else ""
        check("FunctionGraph: el resumen de la mañana suma el movimiento de ayer",
              "Buen día" in txt and "Movimiento del vie 04/12 de mamá" in txt and "Noche: en cama de 23:30" in txt,
              "\n" + txt)

        # Hoy 05/12: se levantó, caminó a las 8 y después nada (collar puesto) -> a las 11:30 avisa una vez
        hoy = [minuto(t_local("2026-12-05", 8, 0) + k * 60, pasos=80 if k < 10 else 0, quieto=58)
               for k in range(4 * 60)]
        index._metricas(Ctx(), "collar-1").agregar(hoy)
        for hora, minu in ((11, 30), (11, 31)):
            index.time.time = lambda: t_local("2026-12-05", hora, minu)
            try:
                sent.clear()
                out = json.loads(index.handler({"trigger_type": "TIMER"}, Ctx())["body"])
            finally:
                index.time.time = real
            if (hora, minu) == (11, 30):
                check("FunctionGraph: aviso de inactividad (3 h sin caminar, collar puesto)",
                      out.get("inactividad") and sent and "no camina desde las 08:10" in sent[0][1], str(sent))
            else:
                check("FunctionGraph: no repite el aviso en el mismo episodio", not out.get("inactividad") and not sent)
        index._metricas(Ctx(), "collar-1").agregar([minuto(t_local("2026-12-05", 11, 40), pasos=50)])
        index._metricas(Ctx(), "collar-1").agregar([minuto(t_local("2026-12-05", 11, 41) + k * 60, quieto=58)
                                                    for k in range(4 * 60)])
        index.time.time = lambda: t_local("2026-12-05", 12, 0)
        try:
            index.handler({"trigger_type": "TIMER"}, Ctx())  # se movió: se rearma
        finally:
            index.time.time = real
        index.time.time = lambda: t_local("2026-12-05", 14, 45)
        try:
            sent.clear()
            out = json.loads(index.handler({"trigger_type": "TIMER"}, Ctx())["body"])
        finally:
            index.time.time = real
        check("FunctionGraph: después de moverse, un episodio nuevo vuelve a avisar",
              out.get("inactividad") and sent and "11:41" in sent[0][1], str(sent))

        orig = index._aviso_inactividad
        index._aviso_inactividad = lambda esc, ctx: 1 / 0
        try:
            out = json.loads(index.handler({"trigger_type": "TIMER"}, Ctx())["body"])
        finally:
            index._aviso_inactividad = orig
        check("FunctionGraph: si fallan las métricas, el escalamiento sigue",
              "escalations" in out and "error" in out["inactividad"][0])


def main():
    test_mensajes()
    test_dia_normal()
    test_aprendiendo()
    test_dia_raro()
    test_incompletos()
    test_inactividad()
    test_functiongraph()
    ok = all(results.values())
    print(f"\nRESULTADO: {'OK' if ok else 'HAY FALLAS'} ({sum(results.values())}/{len(results)})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

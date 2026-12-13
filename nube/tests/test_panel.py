"""
Pruebas del panel web (nicecatch/panel.py y su paso por FunctionGraph). Sin red ni Huawei Cloud.

  1. Personas: se siembran desde la titular y los contactos; los grupos no entran; la rutina viene apagada.
  2. Link de un solo uso: solo por chat privado, vence a los 15 min, no se puede usar dos veces,
     y se guarda solo como hash.
  3. Permisos: quien solo tiene alertas no ve la rutina (403); la titular cambia permisos y el cambio
     corre en la consulta siguiente, aunque haya una sesión abierta; la titular no puede perder los suyos.
  4. Datos reales: actividad con días sin datos (null, no 0), día en curso, rango habitual p25–p75,
     noches, resumen con alertas abiertas primero.
  5. Alertas: atender, resolver (pide confirmación) y clasificar, con el nombre de quien lo hizo.
  6. Registro de accesos y sesiones: quién miró qué; cerrar una o todas.
  7. FunctionGraph: /panel sirve la página; canjear pone una cookie HttpOnly; sin cookie 401; /panel por
     Telegram manda el link solo en chat privado; la página no trae datos ficticios.
  8. Unificación: las alertas siguen el permiso «alertas» del panel (sin perder nunca a todos); lo de rutina
     (resumen, recordatorios, inactividad) va solo a chats privados con permiso de rutina; en un grupo el
     asistente no muestra datos; sin permisos no responde; el texto de las respuestas no queda en los logs.

Uso: python nube/tests/test_panel.py
"""
import json
import os
import random
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

NUBE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE / "functiongraph"))
sys.path.insert(0, str(NUBE / "tests"))
os.environ["NICECATCH_TZ"] = "America/Argentina/Buenos_Aires"
for k in ("NICECATCH_CONTACTS", "TELEGRAM_CHAT_ID", "MAAS_API_KEY", "TELEGRAM_BOT_TOKEN", "NICECATCH_UBICACION",
          "OBS_BUCKET", "NICECATCH_COLLAR", "NICECATCH_TITULAR", "NICECATCH_PANEL_URL"):
    os.environ.pop(k, None)

from test_metricas import BA, MET, mem_store, t_local, un_dia  # noqa: E402
from nicecatch.escalation import Escalator, MemoryStore  # noqa: E402
from nicecatch.panel import (LINK_TTL_S, NoEncontrado, Panel, Prohibido, contactos_de_alertas,  # noqa: E402
                             contactos_de_rutina, mensaje_link)

results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


CONTACTOS = [{"name": "Lucía", "chat_id": "111"}, {"name": "Sofía", "chat_id": "222"}, {"name": "Familia", "chat_id": "-999"}]
TITULAR = {"nombre": "Ana", "tg_id": "100"}


class Reloj:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def armar(dias=15, hoy="2026-12-10", hora=16):
    reloj = Reloj(t_local(hoy, hora))
    met, _ = mem_store()
    rng = random.Random(3)
    d0 = datetime.strptime(hoy, "%Y-%m-%d") - timedelta(days=dias)
    for k in range(dias + 1):
        f = (d0 + timedelta(days=k)).strftime("%Y-%m-%d")
        mins = un_dia(f, rng)
        if f == "2026-12-07":           # un día con el collar casi sin usar: tiene que dar null, no 0
            mins = [dict(m, cobertura_s=0, postura=3, pasos=0) for m in mins]
        if f == hoy:                    # hoy hasta la hora actual
            mins = [m for m in mins if m["t"] < reloj.t]
        met.agregar(mins)
    met.store_para("ultimo.json").save({"device": "collar-1", "t": reloj.t - 300})
    enviados = []
    esc = Escalator(CONTACTOS, lambda chat, text, buttons=None: enviados.append((chat, text)) or {"sent": True},
                    MemoryStore(), clock=reloj)
    p = Panel(MemoryStore(), esc, met, None, BA, persona="Ana", clock=reloj)
    p.configurar(TITULAR, json.dumps(CONTACTOS))
    return p, reloj, esc


def sesion(p, tg):
    link = p.crear_link(tg, "private")
    res = p.canjear(link["token"], "test")
    return res["sesion"], p.quien(res["sesion"])


def test_personas_y_link():
    p, reloj, _ = armar()
    per = {x["tg_id"]: x for x in p.permisos()["personas"]}
    check("personas: titular con todo, contactos solo alertas, grupo sin panel",
          per["100"]["rol"] == "titular" and per["100"]["rutina"] and per["111"]["alertas"] and not per["111"]["rutina"]
          and per["-999"]["rol"] == "grupo")
    check("personas: configurar no pisa lo que decidió la titular",
          p.cambiar_permiso("111", {"rutina": True}, p.persona_de("100"))["ok"]
          and p.configurar(TITULAR, json.dumps(CONTACTOS))["111"]["rutina"] is True)
    check("link: en un grupo no se manda", p.crear_link("111", "group") == {"ok": False, "motivo": "grupo"})
    check("link: el grupo no puede pedir uno", not p.crear_link("-999", "private")["ok"])
    check("link: un desconocido no", p.crear_link("555", "private")["motivo"] == "sin_permiso")
    l1 = p.crear_link("222", "private")
    estado = json.dumps(p.store.load())
    check("link: se guarda solo como hash", l1["ok"] and l1["token"] not in estado)
    r1 = p.canjear(l1["token"])
    check("link: canjear da una sesión", r1["ok"] and p.quien(r1["sesion"])["nombre"] == "Sofía")
    check("link: no sirve dos veces", p.canjear(l1["token"]) == {"ok": False, "motivo": "vencido"})
    l2 = p.crear_link("222", "private")
    reloj.t += LINK_TTL_S + 1
    check("link: vence a los 15 minutos", not p.canjear(l2["token"])["ok"])
    check("link: texto del bot sin URL configurada lo dice", "todavía no está publicado" in mensaje_link(l1, ""))
    check("link: texto del bot con el token en el fragmento",
          "https://x.com/panel/entrar#" + l1["token"] in mensaje_link(l1, "https://x.com/panel"))


def test_permisos():
    p, reloj, _ = armar()
    s_sofia, sofia = sesion(p, "222")
    try:
        p.api("GET", "actividad", {}, {}, sofia)
        ok = False
    except Prohibido:
        ok = True
    check("permisos: con solo alertas, la actividad da 403", ok)
    check("permisos: el resumen no trae rutina", "hoy" not in p.api("GET", "resumen", {}, {}, sofia)
          and "alertas_abiertas" in p.api("GET", "resumen", {}, {}, sofia))
    ana = sesion(p, "100")[1]
    p.api("PUT", "permisos/222", {}, {"rutina": True}, ana)
    sofia = p.quien(s_sofia)
    check("permisos: la titular habilita la rutina y corre en la consulta siguiente",
          p.api("GET", "actividad", {}, {}, sofia)["dias"])
    p.api("PUT", "permisos/222", {}, {"alertas": False, "rutina": False}, ana)
    check("permisos: sin ningún permiso, la sesión abierta deja de valer", p.quien(s_sofia) is None)
    check("permisos: la titular no puede quitarse los suyos",
          p.api("PUT", "permisos/100", {}, {"rutina": False}, ana) == {"ok": False, "motivo": "titular"})
    check("permisos: un grupo no puede ver la rutina",
          p.api("PUT", "permisos/-999", {}, {"rutina": True}, ana)["motivo"] == "grupo_sin_rutina")
    try:
        p.api("GET", "permisos", {}, {}, sesion(p, "111")[1])
        ok = False
    except Prohibido:
        ok = True
    check("permisos: solo la titular ve y cambia permisos", ok)


def test_datos():
    p, reloj, esc = armar()
    ana = sesion(p, "100")[1]
    a = p.api("GET", "actividad", {"periodo": "semana"}, {}, ana)
    por = {d["fecha"]: d for d in a["dias"]}
    check("actividad: 7 días, el último en curso", len(a["dias"]) == 7 and a["dias"][-1]["en_curso"])
    check("actividad: un día sin datos es null, no 0", por["2026-12-07"]["pasos"] is None and not por["2026-12-07"]["valido"])
    check("actividad: los días completos traen pasos", por["2026-12-08"]["pasos"] and por["2026-12-08"]["valido"])
    r = a["rango"]
    check("actividad: rango habitual p25–p75 de sus días válidos", r["desde"] and r["hasta"] >= r["desde"] and r["dias"] >= 7,
          str(r))
    check("actividad: el promedio no cuenta el día en curso ni los incompletos",
          a["dias_con_datos"] == sum(1 for d in a["dias"][:-1] if d["valido"]))
    m = p.api("GET", "actividad", {"periodo": "mes"}, {}, ana)
    check("actividad: 4 semanas", len(m["dias"]) == 28)
    n = p.api("GET", "noches", {}, {}, ana)["noches"]
    v = [x for x in n if x["valida"]]
    check("noches: 7 noches con horario y veces", len(n) == 7 and v and v[-1]["acostarse"] and v[-1]["levantadas"] is not None)
    res = p.api("GET", "resumen", {}, {}, ana)
    check("resumen: sin alertas, conectado, con horas de datos de hoy",
          res["estado"] in ("normal", "cambios") and res["conectado"] and res["hoy"]["horas_con_datos"] > 0)
    esc.open_incident("sos", "collar-1", "sos:1", "botón")
    res = p.api("GET", "resumen", {}, {}, ana)
    check("resumen: una alerta abierta manda sobre todo lo demás", res["estado"] == "urgente" and res["alertas_abiertas"])
    reloj.t += 3 * 3600
    res = p.api("GET", "resumen", {}, {}, ana)
    check("resumen: sin datos recientes no dice que está todo bien", not res["conectado"])


def test_alertas_y_registro():
    p, reloj, esc = armar()
    s_luc, lucia = sesion(p, "111")
    inc = esc.open_incident("fall_collar_live", "collar-1", "w:1", "detalle")
    al = p.api("GET", "alertas", {}, {}, lucia)["alertas"]
    check("alertas: se listan con título humano, sin porcentajes", al and al[0]["titulo"] == "Posible caída"
          and "%" not in json.dumps(al, ensure_ascii=False))
    r = p.api("POST", f"alertas/{inc['id']}/atender", {}, {}, lucia)
    check("alertas: «Lo atiendo» queda con su nombre", r["ok"] and r["alerta"]["atiende"] == "Lucía")
    check("alertas: resolver sin confirmar no cierra",
          p.api("POST", f"alertas/{inc['id']}/resolver", {}, {}, lucia) == {"ok": False, "motivo": "falta_confirmar"})
    r = p.api("POST", f"alertas/{inc['id']}/resolver", {}, {"confirmo": True}, lucia)
    check("alertas: resolver confirmado cierra", r["ok"] and not r["alerta"]["abierta"])
    r = p.api("POST", f"alertas/{inc['id']}/clasificar", {}, {"valor": "no"}, lucia)
    check("alertas: clasificar «No fue caída»", r["ok"] and r["alerta"]["clasificacion"] == "not_fall")
    try:
        p.api("GET", "nada", {}, {}, lucia)
        ok = False
    except NoEncontrado:
        ok = True
    check("api: ruta desconocida da 404", ok)
    ana = sesion(p, "100")[1]
    acc = p.api("GET", "accesos", {}, {}, ana)["accesos"]
    check("registro: la titular ve quién miró qué", any(x["quien"] == "Lucía" and "alertas" in x["que"] for x in acc))
    s = p.api("GET", "sesiones", {}, {}, ana)["sesiones"]
    check("sesiones: la titular ve las de todos", {x["quien"] for x in s} >= {"Lucía", "Ana"})
    p.api("POST", "sesiones/todas/cerrar", {}, {}, ana)
    check("sesiones: «cerrar en todos los dispositivos» corta a todos", p.quien(s_luc) is None)


def test_functiongraph():
    import index
    with tempfile.TemporaryDirectory() as tmp:
        env = {"NICECATCH_CONTACTS": json.dumps(CONTACTOS), "NICECATCH_TITULAR": json.dumps(TITULAR),
               "NICECATCH_PANEL_FILE": f"{tmp}/panel.json", "NICECATCH_STATE_FILE": f"{tmp}/inc.json",
               "NICECATCH_METRICAS_DIR": f"{tmp}/met", "NICECATCH_REMINDERS_FILE": f"{tmp}/rec.json",
               "NICECATCH_HISTORY_FILE": f"{tmp}/h.jsonl", "NICECATCH_PANEL_URL": "https://p.ejemplo.com/panel",
               "TELEGRAM_BOT_TOKEN": "x"}

        class Ctx:
            def getUserData(self, k):
                return env.get(k)

        enviados = []
        orig = index.send_telegram
        index.send_telegram = lambda token, chat, text, *a, **k: enviados.append((chat, text)) or {"sent": True}
        try:
            pag = index.handler({"httpMethod": "GET", "path": "/panel", "headers": {}}, Ctx())
            check("FunctionGraph: /panel sirve la página con cabeceras de seguridad",
                  pag["statusCode"] == 200 and "text/html" in pag["headers"]["Content-Type"]
                  and "frame-ancestors 'none'" in pag["headers"]["Content-Security-Policy"])
            check("FunctionGraph: la página no trae datos ficticios",
                  "Lucía" not in pag["body"] and "2.140" not in pag["body"] and "/api/" in pag["body"])
            r = index.handler({"httpMethod": "GET", "path": "/panel/api/resumen", "headers": {}}, Ctx())
            check("FunctionGraph: sin sesión, 401", r["statusCode"] == 401)
            upd = {"update_id": 1, "message": {"message_id": 1, "chat": {"id": -999, "type": "group"},
                                               "from": {"id": 111, "first_name": "Lucía"}, "text": "/panel"}}
            out = index._handle_update(upd, index._escalator(Ctx()), Ctx())
            check("Telegram: /panel en un grupo no manda link", not out["panel_link"] and "privado" in enviados[-1][1])
            upd["message"]["chat"] = {"id": 111, "type": "private"}
            out = index._handle_update(upd, index._escalator(Ctx()), Ctx())
            txt = enviados[-1][1]
            check("Telegram: /panel en privado manda el link", out["panel_link"] and "/panel/entrar#" in txt)
            token = txt.split("#", 1)[1].split()[0]
            r = index.handler({"httpMethod": "POST", "path": "/panel/api/canjear", "headers": {"Content-Type": "application/json"},
                               "body": json.dumps({"token": token})}, Ctx())
            ck = r["headers"].get("Set-Cookie", "")
            check("FunctionGraph: canjear pone cookie HttpOnly, Secure y SameSite=Strict",
                  r["statusCode"] == 200 and "HttpOnly" in ck and "Secure" in ck and "SameSite=Strict" in ck)
            cookie = ck.split(";")[0]
            r = index.handler({"httpMethod": "GET", "path": "/panel/api/yo", "headers": {"Cookie": cookie}}, Ctx())
            yo = json.loads(r["body"])
            check("FunctionGraph: con la cookie, /yo responde", r["statusCode"] == 200 and yo["nombre"] == "Lucía"
                  and yo["permisos"] == {"alertas": True, "rutina": False, "titular": False})
            r = index.handler({"httpMethod": "GET", "path": "/panel/api/actividad", "headers": {"Cookie": cookie}}, Ctx())
            check("FunctionGraph: sin permiso de rutina, 403", r["statusCode"] == 403)
            r = index.handler({"httpMethod": "PUT", "path": "/panel/api/permisos/222", "headers": {"Cookie": cookie},
                               "body": "{}"}, Ctx())
            check("FunctionGraph: POST/PUT sin JSON se rechaza (contra pedidos de otros sitios)", r["statusCode"] == 415)
            r = index.handler({"httpMethod": "POST", "path": "/panel/api/canjear", "headers": {"Content-Type": "application/json"},
                               "body": json.dumps({"token": token})}, Ctx())
            check("FunctionGraph: el mismo link no sirve dos veces", r["statusCode"] == 400)
        finally:
            index.send_telegram = orig


def test_unificacion():
    """8. Alertas y rutina según los permisos que decide la titular en el panel."""
    import index
    cs = [{"name": "Familia", "chat_id": "-5"}, {"name": "Lucía", "chat_id": "111"}, {"name": "Pedro", "chat_id": "222"}]
    pers = {"999": {"nombre": "Ana", "rol": "titular", "alertas": True, "rutina": True},
            "-5": {"nombre": "Familia", "rol": "grupo", "alertas": True, "rutina": False},
            "111": {"nombre": "Lucía", "rol": "contacto", "alertas": True, "rutina": True},
            "222": {"nombre": "Pedro", "rol": "contacto", "alertas": False, "rutina": False}}
    check("unificar: sin alertas en el panel, no le llega la alerta (orden de escalamiento intacto)",
          [c["chat_id"] for c in contactos_de_alertas(cs, pers)] == ["-5", "111"])
    sin = {k: dict(v, alertas=False) for k, v in pers.items()}
    check("unificar: si el filtro dejara a nadie, avisa a todos", len(contactos_de_alertas(cs, sin)) == 3)
    check("unificar: sin panel, alertas a todos los contactos", contactos_de_alertas(cs, {}) == cs)
    rut = [c["chat_id"] for c in contactos_de_rutina(cs, pers)]
    check("unificar: rutina solo a quien tiene permiso y nunca a un grupo", rut == ["999", "111"], str(rut))
    check("unificar: sin personas todavía, rutina solo a la titular",
          [c["chat_id"] for c in contactos_de_rutina(cs, {}, {"nombre": "Ana", "tg_id": "999"})] == ["999"])
    check("unificar: sin panel ni titular, rutina a los contactos privados (no al grupo)",
          [c["chat_id"] for c in contactos_de_rutina(cs, {})] == ["111", "222"])
    with tempfile.TemporaryDirectory() as tmp:
        Path(f"{tmp}/panel.json").write_text(json.dumps({"personas": pers}), encoding="utf-8")
        env = {"NICECATCH_CONTACTS": json.dumps([{"name": c["name"], "chat_id": c["chat_id"]} for c in cs]),
               "NICECATCH_TITULAR": json.dumps({"nombre": "Ana", "tg_id": "999"}),
               "NICECATCH_PANEL_FILE": f"{tmp}/panel.json", "NICECATCH_STATE_FILE": f"{tmp}/inc.json",
               "NICECATCH_METRICAS_DIR": f"{tmp}/met", "NICECATCH_REMINDERS_FILE": f"{tmp}/rec.json",
               "NICECATCH_HISTORY_FILE": f"{tmp}/h.jsonl", "NICECATCH_RESUMEN_HORA": "8", "TELEGRAM_BOT_TOKEN": "x"}

        class Ctx:
            def getUserData(self, k):
                return env.get(k)

        enviados = []
        orig, orig_t = index.send_telegram, index.time.time
        index.send_telegram = lambda token, chat, text, *a, **k: enviados.append((str(chat), text)) or {"sent": True}
        try:
            esc = index._escalator(Ctx())
            check("FunctionGraph: el escalamiento usa los permisos del panel",
                  [c["chat_id"] for c in esc.contacts] == ["-5", "111"])
            index.time.time = lambda: t_local("2026-12-05", 8, 5)
            enviados.clear()
            index._send_reminders(esc, Ctx())
            dest = {c for c, t in enviados if "Buen día" in t}
            check("FunctionGraph: el resumen de la mañana va solo a quien tiene rutina, nunca al grupo",
                  dest == {"999", "111"}, str(dest))
            index.time.time = orig_t
            enviados.clear()
            g = {"update_id": 9, "message": {"message_id": 9, "chat": {"id": -5, "type": "group"},
                                             "from": {"id": 111, "first_name": "Lucía"}, "text": "¿cómo durmió?"}}
            out = index._handle_update(g, esc, Ctx())
            check("FunctionGraph: en el grupo el asistente no muestra datos y pide chat privado",
                  out.get("grupo") and "privado" in enviados[-1][1])
            pv = {"update_id": 10, "message": {"message_id": 10, "chat": {"id": 222, "type": "private"},
                                               "from": {"id": 222, "first_name": "Pedro"}, "text": "/estado"}}
            out = index._handle_update(pv, esc, Ctx())
            check("FunctionGraph: sin ningún permiso, el asistente no responde datos", out.get("sin_permiso"))
            pv["message"].update(chat={"id": 111, "type": "private"}, **{"from": {"id": 111, "first_name": "Lucía"}})
            out = index._handle_update(pv, esc, Ctx())
            check("FunctionGraph: con permiso, responde y no devuelve el texto (no queda en los logs)",
                  out.get("agent") and out.get("rutina") is True and "answer" not in out)
        finally:
            index.send_telegram, index.time.time = orig, orig_t


def main():
    test_personas_y_link()
    test_permisos()
    test_datos()
    test_alertas_y_registro()
    test_functiongraph()
    test_unificacion()
    ok = all(results.values())
    print(f"\nRESULTADO: {'OK' if ok else 'HAY FALLAS'} ({sum(results.values())}/{len(results)})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

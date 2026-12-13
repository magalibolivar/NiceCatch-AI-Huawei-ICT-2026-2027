"""
Pruebas de /ajustes: la titular elige por Telegram la hora del resumen de la mañana y qué trae.
Sin red ni Huawei Cloud.

  1. Órdenes: hora (texto y botones, con vuelta por las 24 h), apagar y volver a prender a la hora anterior,
     prender y apagar cada parte; una orden que no se entiende no cambia nada.
  2. Telegram: solo la titular y por chat privado; en un grupo, nada de ajustes; los botones cfg: no
     tocan las alertas.
  3. Resumen: sale a la hora elegida (no a la de la variable), sin las partes apagadas, y apagado no sale.

Uso: python nube/tests/test_ajustes.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

NUBE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE / "functiongraph"))
sys.path.insert(0, str(NUBE / "tests"))
os.environ["NICECATCH_TZ"] = "America/Argentina/Buenos_Aires"
for k in ("NICECATCH_CONTACTS", "TELEGRAM_CHAT_ID", "OBS_BUCKET", "NICECATCH_TITULAR", "NICECATCH_RESUMEN_HORA"):
    os.environ.pop(k, None)

from test_metricas import t_local  # noqa: E402
from nicecatch import ajustes as AJ  # noqa: E402
from nicecatch.escalation import MemoryStore  # noqa: E402

results = {}


def check(name, cond, detail=""):
    results[name] = bool(cond)
    print(f"[{'OK' if cond else 'FALLA'}] {name} {detail if not cond else ''}")


def test_ordenes():
    st = MemoryStore()
    cfg = AJ.cargar(st, 8)
    check("ajustes: por defecto, la hora de la variable y todo prendido", cfg["hora"] == 8 and all(cfg["partes"].values()))
    cfg, m = AJ.aplicar(cfg, "hora 9")
    check("ajustes: «hora 9»", cfg["hora"] == 9 and "9:00" in m)
    cfg, _ = AJ.aplicar(cfg, "h-")
    check("ajustes: botón −1 h", cfg["hora"] == 8)
    cfg2, _ = AJ.aplicar(dict(cfg, hora=23), "h+")
    check("ajustes: +1 h después de las 23 vuelve a 0", cfg2["hora"] == 0)
    cfg, m = AJ.aplicar(cfg, "apagado")
    check("ajustes: apagar lo dice y aclara que las alertas siguen", cfg["hora"] is None and "alertas" in m)
    cfg, _ = AJ.aplicar(cfg, "on")
    check("ajustes: prender vuelve a la hora que tenía", cfg["hora"] == 8)
    cfg, m = AJ.aplicar(cfg, "clima")
    check("ajustes: botón de una parte la apaga", cfg["partes"]["clima"] is False and "Ya no trae" in m)
    cfg, _ = AJ.aplicar(cfg, "con clima")
    cfg, _ = AJ.aplicar(cfg, "sin movimiento")
    check("ajustes: «con …» y «sin …»", cfg["partes"]["clima"] and not cfg["partes"]["movimiento"])
    antes = json.dumps(cfg, sort_keys=True)
    cfg, m = AJ.aplicar(cfg, "hora 25")
    check("ajustes: una orden que no se entiende no cambia nada", m == "" and json.dumps(cfg, sort_keys=True) == antes)
    AJ.guardar(st, cfg)
    check("ajustes: se guarda y se vuelve a leer igual", AJ.cargar(st, 8)["partes"] == cfg["partes"])
    txt, bot = AJ.texto(cfg), AJ.botones(cfg)
    check("ajustes: el texto muestra hora y partes con emojis", "🕗 Hora: 8:00" in txt and "⬜ 🚶 Movimiento" in txt)
    check("ajustes: botones de hora, partes y apagar", [d for fila in bot for _, d in fila] ==
          ["cfg:h-", "cfg:h+", "cfg:recordatorios", "cfg:clima", "cfg:movimiento", "cfg:noche", "cfg:off"])


def test_telegram_y_resumen():
    import index
    with tempfile.TemporaryDirectory() as tmp:
        env = {"NICECATCH_CONTACTS": json.dumps([{"name": "Familia", "chat_id": "-5"}, {"name": "Lucía", "chat_id": "111"}]),
               "NICECATCH_TITULAR": json.dumps({"nombre": "Ana", "tg_id": "999"}),
               "NICECATCH_PANEL_FILE": f"{tmp}/panel.json", "NICECATCH_STATE_FILE": f"{tmp}/inc.json",
               "NICECATCH_AJUSTES_FILE": f"{tmp}/aj.json", "NICECATCH_METRICAS_DIR": f"{tmp}/met",
               "NICECATCH_REMINDERS_FILE": f"{tmp}/rec.json", "NICECATCH_HISTORY_FILE": f"{tmp}/h.jsonl",
               "NICECATCH_RESUMEN_HORA": "8", "TELEGRAM_BOT_TOKEN": "x", "NICECATCH_UBICACION": "-34.6,-58.4"}

        class Ctx:
            def getUserData(self, k):
                return env.get(k)

        enviados = []
        orig_s, orig_t, orig_cb, orig_w = index.send_telegram, index.time.time, index.answer_callback, index._weather
        index.send_telegram = lambda token, chat, text, *a, buttons=None, **k: enviados.append((str(chat), text, buttons)) or {"sent": True}
        index.answer_callback = lambda *a, **k: {"sent": True}

        class W:
            def short_text(self):
                return "🌦️ Clima en Buenos Aires: llovizna leve"
        index._weather = lambda ctx: W()

        def msg(chat, frm, text, tipo="private"):
            return {"update_id": 1, "message": {"message_id": 1, "chat": {"id": int(chat), "type": tipo},
                                                "from": {"id": int(frm), "first_name": "X"}, "text": text}}
        try:
            esc = index._escalator(Ctx())
            out = index._handle_update(msg(999, 999, "/ajustes"), esc, Ctx())
            check("Telegram: /ajustes de la titular muestra los ajustes con botones",
                  out.get("ajustes") and enviados[-1][2] and "Resumen de la mañana" in enviados[-1][1])
            out = index._handle_update(msg(111, 111, "/ajustes hora 9"), esc, Ctx())
            check("Telegram: otra persona no puede cambiarlos", out.get("ajustes") is False and "quien usa el collar" in enviados[-1][1])
            out = index._handle_update(msg(-5, 999, "/ajustes hora 9", "group"), esc, Ctx())
            check("Telegram: en un grupo, nada de ajustes (pide chat privado)", out.get("grupo") and "privado" in enviados[-1][1])
            index._handle_update(msg(999, 999, "/ajustes hora 9"), esc, Ctx())
            cb = {"update_id": 2, "callback_query": {"id": "q", "data": "cfg:clima", "from": {"id": 999},
                                                     "message": {"chat": {"id": 999}}}}
            out = index._handle_update(cb, esc, Ctx())
            check("Telegram: un botón cfg: cambia el ajuste y no toca alertas", out.get("cambio") and out["button"] == "cfg:clima")
            index._handle_update(msg(999, 999, "/ajustes sin recordatorios"), esc, Ctx())
            index.time.time = lambda: t_local("2026-12-05", 8, 5)
            enviados.clear()
            index._send_reminders(esc, Ctx())
            check("Resumen: a las 8 no sale (la titular eligió las 9)", not any("Buen día" in t for _, t, _ in enviados))
            index.time.time = lambda: t_local("2026-12-05", 9, 5)
            index._send_reminders(esc, Ctx())
            d = [t for c, t, _ in enviados if "Buen día" in t]
            check("Resumen: a las 9 sale, sin clima ni recordatorios", d and "Clima" not in d[0] and "Para hoy" not in d[0]
                  and "Sin turnos" not in d[0], str(d[:1]))
            index._handle_update(msg(999, 999, "/ajustes apagado"), esc, Ctx())
            index.time.time = lambda: t_local("2026-12-06", 9, 5)
            enviados.clear()
            index._send_reminders(esc, Ctx())
            check("Resumen: apagado no sale", not any("Buen día" in t for _, t, _ in enviados))
        finally:
            index.send_telegram, index.time.time, index.answer_callback, index._weather = orig_s, orig_t, orig_cb, orig_w


if __name__ == "__main__":
    test_ordenes()
    test_telegram_y_resumen()
    ok = sum(results.values())
    print(f"\nRESULTADO: {'OK' if ok == len(results) else 'HAY FALLAS'} ({ok}/{len(results)})")
    sys.exit(0 if ok == len(results) else 1)

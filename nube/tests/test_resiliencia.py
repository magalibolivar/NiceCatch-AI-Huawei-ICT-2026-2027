"""
El aviso sale aunque falle el almacenamiento (hallazgos P0 de la auditoría de código, 08/12/2026).

  1. OBS del estado de alertas devuelve 403/503: el SOS y la caída confirmada por el collar salen igual,
     directo a todos los contactos; y el error NO se toma como estado vacío (no se borran incidentes).
  2. Falla el historial: el aviso sale igual (se avisa primero y se guarda después).
  3. Temporizador: escala antes de pasarle mensajes al agente (un LLM lento no frena el escalamiento).
  4. Webhook sin secret configurado: no acepta nada.

Uso: python nube/tests/test_resiliencia.py
"""
import json
import sys
import tempfile
from pathlib import Path

NUBE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE / "functiongraph"))

import index  # noqa: E402
from nicecatch.escalation import ObsStore  # noqa: E402

CONTACTS = [{"name": "Hija", "chat_id": "111"}, {"name": "Hijo", "chat_id": "222"}]
results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


class Ctx:
    def __init__(self, env):
        self.env = env

    def getUserData(self, k):
        return self.env.get(k)


class BrokenStore:
    def load(self):
        raise RuntimeError("OBS getObject 503")

    def save(self, data):
        raise RuntimeError("OBS putContent 503")


class BrokenHistory:
    def add(self, rec):
        raise RuntimeError("OBS putContent 503")

    def query(self, **k):
        raise RuntimeError("OBS listObjects 503")

    def record(self, *a, **k):
        raise RuntimeError("OBS 503")


def ev(content):
    return {"resource": "device.message", "notify_data": {"header": {"device_id": "collar-1"},
                                                          "body": {"name": content["type"], "content": content}}}


def main():
    sent = []
    index.telegram_sender = lambda token: (lambda chat, text, buttons=None: sent.append((chat, text)) or {"sent": True})
    with tempfile.TemporaryDirectory() as d:
        env = {"NICECATCH_CONTACTS": json.dumps(CONTACTS), "NICECATCH_STATE_FILE": str(Path(d) / "s.json"),
               "NICECATCH_HISTORY_FILE": str(Path(d) / "h.jsonl")}
        real_store, real_hist = index._store, index._history

        # 1) estado inaccesible
        index._store = lambda ctx: BrokenStore()
        r = json.loads(index.handler(ev({"type": "event", "event": "sos", "state": "idle", "ts_ms": 5}), Ctx(env))["body"])
        check("OBS de estado caído: el SOS sale directo a todos los contactos",
              r["aviso_directo"] and {c for c, _ in sent} == {"111", "222"} and "SOS" in sent[0][1])
        sent.clear()
        r = json.loads(index.handler(ev({"type": "event", "event": "fall_confirmed", "ts_ms": 9}), Ctx(env))["body"])
        check("OBS de estado caído: la caída confirmada por el collar sale directo",
              r.get("aviso_directo") and len(sent) == 2)
        index._store = real_store
        sent.clear()

        # ObsStore: 403/503 no es "estado vacío"
        class Resp:
            def __init__(self, status):
                self.status, self.errorMessage = status, "x"
        st = ObsStore.__new__(ObsStore)
        st.bucket, st.key = "b", "k"
        st.client = type("C", (), {"getObject": lambda self, *a, **k: Resp(403)})()
        try:
            st.load()
            raised = False
        except RuntimeError:
            raised = True
        st.client = type("C", (), {"getObject": lambda self, *a, **k: Resp(404)})()
        check("ObsStore: 403 levanta error (no borra incidentes); 404 = todavía sin estado",
              raised and st.load() == {})

        # 2) historial inaccesible: el aviso sale igual (por el escalador)
        index._history = lambda ctx: BrokenHistory()
        r = json.loads(index.handler(ev({"type": "event", "event": "sos", "state": "idle", "ts_ms": 77}), Ctx(env))["body"])
        check("historial caído: el SOS abre la alerta y avisa", r["incident"] and len(sent) == 1)
        index._history = real_hist
        sent.clear()

        # 3) temporizador: escala antes del agente
        order = []
        real_tick = index.Escalator.tick

        def tick(self):
            order.append("tick")
            return real_tick(self)
        index.Escalator.tick = tick
        index._poll_telegram = lambda esc, ctx: ([], [{"update_id": 1, "message": {"chat": {"id": 111}, "text": "hola"}}])
        index._handle_update = lambda u, esc, ctx: order.append("agente") or {"ok": True}
        index.handler({"trigger_type": "TIMER"}, Ctx(env))
        check("temporizador: primero escala, después el agente", order[:2] == ["tick", "agente"], str(order))
        index.Escalator.tick = real_tick

        # 4) webhook sin secret
        w = index.handler({"httpMethod": "POST", "headers": {}, "body": "{}"}, Ctx(env))
        check("webhook sin TELEGRAM_WEBHOOK_SECRET configurado: 403", w["statusCode"] == 403)

    ok = sum(results.values())
    print(f"\nRESULTADO: {'OK' if ok == len(results) else 'FALLA'} ({ok}/{len(results)})")
    sys.exit(0 if ok == len(results) else 1)


if __name__ == "__main__":
    main()

"""Offline contract tests for Telegram identity bridge. No real Telegram requests."""
import sys
from pathlib import Path
from unittest.mock import patch

NUBE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(NUBE), str(NUBE / "functiongraph")]
from nicecatch.telegram_pilot import pilot_message
import index

KEY = "a" * 64
CODE = "nc1_" + "x" * 22
LINK = "https://nicecatch.com.ar/panel/#" + "x" * 43 + "." + "b" * 64
calls = []


def call(key, payload):
    assert key == KEY
    calls.append(payload)
    return {"ok": True, "url": LINK}


def msg(text, sender="123", chat="123", kind="private"):
    return dict(text=text, from_id=sender, chat_id=chat, chat_type=kind)


assert pilot_message(msg("/vincular " + CODE), KEY, call).startswith("Collar virtual vinculado")
assert calls[-1] == dict(action="claim", telegram_id="123", code=CODE)
assert LINK in pilot_message(msg("/panel"), KEY, call)
assert calls[-1] == dict(action="login", telegram_id="123")
n = len(calls)
for m in (msg("/vincular "+CODE, chat="-1", kind="group"), msg("/panel", sender=None), msg("/panel", sender="456"), msg("hola")):
    assert pilot_message(m, KEY, call) is None
assert pilot_message(msg("/panel"), "", call) is None
assert len(calls) == n
assert pilot_message(msg("/panel"), KEY, lambda *a: {"ok": False, "reason": "not_owner"}) is None
assert pilot_message(msg("/panel"), KEY, lambda *a: {"ok": True, "url": "https://bad.example"}) is None
assert CODE not in pilot_message(msg("/vincular "+CODE), KEY, lambda *a: {"ok": False})
# Exercise actual entrypoint without accessing cloud or existing alert stores.
update = {"message": {"from": {"id": 123}, "chat": {"id": 123, "type": "private"}, "text": "/vincular "+CODE}}
with patch("index._env", side_effect=lambda _ctx, name, *args: KEY if name=="NC_TELEGRAM_BRIDGE_KEY" else "fake"), patch("nicecatch.telegram_pilot.pilot_message", side_effect=lambda message, key: pilot_message(message, key, call)), patch("index.send_telegram", return_value={"sent": True}) as send, patch("index._panel", side_effect=AssertionError("legacy panel must not be touched")):
    out = index._agent_message(update, object(), None)
    assert out == {"trigger":"telegram","ok":True,"pilot":True,"sent":True}
    assert send.call_args.args[1] == "123"
    assert CODE not in str(out)
print("Telegram bridge contract and FunctionGraph entrypoint OK")

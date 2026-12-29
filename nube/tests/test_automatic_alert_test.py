"""Mock only; never contacts Telegram or Huawei."""
import sys
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
NUBE=Path(__file__).resolve().parent.parent
sys.path[:0]=[str(NUBE),str(NUBE/"functiongraph")]
from nicecatch.telegram_pilot import pilot_message
from nicecatch.automatic_alert_test import deliver
import index
KEY="a"*64
calls=[]
def bridge(k,p):
    assert k==KEY
    calls.append(p)
    return {"ok":True,"chat_id":"123"} if p["action"]=="claim_alert" else {"ok":True}
sender=[]
def send(chat,text):
    sender.append((chat,text))
    return {"sent":True}
def msg(x,chat="123",kind="private"):
    return {"text":x,"from_id":"123","chat_id":chat,"chat_type":kind}
assert "Aceptaste" in pilot_message(msg("/activar_alertas"),KEY,bridge)
assert calls[-1]=={"action":"consent_on","telegram_id":"123"}
assert "Dejaste" in pilot_message(msg("/desactivar_alertas"),KEY,bridge)
assert pilot_message(msg("/activar_alertas",chat="-1",kind="group"),KEY,bridge) is None
r={"virtual":True,"stored":True,"device_id":"nicecatch-sim-001","scenario":"sos","simulated_incidents":1,"batch_id":"f"*32,"processed_unix":12345678}
assert deliver(r,KEY,send,bridge)
assert len(sender)==1 and sender[0][0]=="123" and "NO ES UNA EMERGENCIA" in sender[0][1]
assert calls[-1]=={"action":"finish_alert","batch_id":"f"*32,"sent":True}
assert not deliver({**r,"scenario":"caminar"},KEY,send,bridge)
assert not deliver(r,KEY,send,lambda *_:{"ok":False})
assert len(sender)==1
# Verify FunctionGraph dispatcher keeps the replay receipt unchanged.
batch={"device_id":"nicecatch-sim-001"}
with patch("index._env",side_effect=lambda _ctx,k,*_:"fake" if k=="OBS_BUCKET" else KEY),patch("nicecatch.simulation_cloud.process",return_value=(r,200)),patch("nicecatch.automatic_alert_test.deliver",return_value=True) as opt:
    out=index.handler({"accion":"nicecatch_virtual_batch_v1","batch":batch},None)
    assert opt.call_count==1
    assert out["statusCode"]==200
print("Bot consent and simulated delivery contracts OK")

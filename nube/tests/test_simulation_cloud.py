"""Virtual cloud batch tests. No network, no real stores, no alerts."""
import base64
import copy
import json
import sys
from pathlib import Path
from unittest.mock import patch
NUBE=Path(__file__).resolve().parent.parent
sys.path[:0]=[str(NUBE),str(NUBE/"functiongraph")]
from nicecatch.simulation_cloud import process,validate
from nicecatch.escalation import MemoryStore
import index

DEVICE="nicecatch-sim-001"
stores={}
def store(key):
    assert key.startswith("nicecatch/simulation/nicecatch-sim-001/")
    return stores.setdefault(key,MemoryStore())
def batch(n,scenario,messages):
    return dict(device_id=DEVICE,batch_id=f"{n:032x}",scenario=scenario,messages=messages)
def ev(name,state,t=10000):
    return dict(type="event",event=name,state=state,ts_ms=t,svm_g=1.0,peak_impact_svm_g=3.95,peak_gyro_dps=190.0,tilt_change_deg=84.0)
def window(outcome):
    return dict(type="window",id=1,impact_ts_ms=10000,outcome=outcome,hz=100,pre=150,n=400,accel_lsb_per_g=4096,gyro_lsb_per_dps=65.5,data=base64.b64encode(bytes(4800)).decode())
def analyze(w):
    confirmed=w["outcome"]=="fall_confirmed"
    return {"decision":{"action":"alert" if confirmed else "alert_ai","probability":0.98,"collar_outcome":w["outcome"],"reason":"test","level":"urgent"},"window_id":w["id"]}
def check(b):
    r,status=process(b,store,analyze)
    assert status==200 and r["stored"] and r["external_notifications"]==0, (status,r)
    return r
a=batch(1,"caminar",[dict(type="activity",seq=1,rx_unix=1798464700,min=[[120,45,4,0,0,0,80,60]]*15)])
assert validate(a)
assert check(a)["metrics"]["steps"]==675
assert check(a)["metrics"]["active_minutes"]==15
bad=copy.deepcopy(a);bad["messages"][0]["min"][0][1]=601
assert process(bad,store,analyze)[1]==400
sos=batch(2,"sos",[ev("sos","idle")]*3)
r=check(sos);assert r["simulated_incidents"]==r["simulated_notifications"]==1 and r["message_count"]==3
assert check(sos)==r
conflict=copy.deepcopy(sos);conflict["messages"]=[ev("sos","idle",10001)]*3;assert process(conflict,store,analyze)[1]==409
fall=batch(3,"caida",[{"type":"link","paired":True},{"type":"status","active":True},ev("free_fall_suspected","free_fall",9550),ev("impact_detected","impact_confirm"),ev("fall_confirmed","fall_confirmed",12600),window("fall_confirmed")])
r=check(fall);assert r["simulated_incidents"]==1 and r["decision"]["action"]=="alert"
ai=batch(4,"solo_ia",[ev("impact_detected","impact_confirm"),ev("false_alarm_not_still","idle",12600),window("false_alarm_not_still")])
assert check(ai)["simulated_incidents"]==1
assert check(batch(5,"enlace",[{"type":"link","paired":False}]))["paired"] is False
assert check(batch(6,"inicio",[{"type":"link","paired":True},{"type":"status","active":True}]))["active"] is True
assert check(batch(7,"estado",[{"type":"status","active":False}]))["active"] is False
for scenario,row in [("reposo",[12,0,55,0,0,0,10,60]),("noche",[8,0,56,2,0,60,8,60])]:
    r=check(batch(8 if scenario=="reposo" else 9,scenario,[dict(type="activity",seq=2,rx_unix=1798464700,min=[row]*15)]));assert r["metrics"]["steps"]==0
    assert r["metrics"]["lying_minutes"]==(15 if scenario=="noche" else 0)
# Reject production input and prevent any entrypoint crossing to the real alert pipeline.
bad=copy.deepcopy(fall);bad["device_id"]="other";assert process(bad,store,analyze)[1]==400
with patch("index._setup_registry"),patch("index._env",side_effect=lambda _c,k,*a:"bucket" if k=="OBS_BUCKET" else None),patch("index._obs_store",side_effect=lambda _c,k:store(k)),patch("index._escalator",side_effect=AssertionError("real escalator")),patch("index.send_telegram",side_effect=AssertionError("real Telegram")),patch("index._history",side_effect=AssertionError("real history")),patch("index._conexion",side_effect=AssertionError("real connection state")):
    out=index.handler({"accion":"nicecatch_virtual_batch_v1","batch":sos},None)
    assert out["statusCode"]==200 and json.loads(out["body"])["simulated_incidents"]==1
print("Cloud simulator: 9 scenarios, actual incident engine, dedup, safe storage and real handler isolation OK")

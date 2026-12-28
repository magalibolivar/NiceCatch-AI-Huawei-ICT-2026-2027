"""Explicit virtual-collar batch processor. Never calls the real escalator or Telegram."""
from __future__ import annotations
import base64
import hashlib
import json
import math
import re
import time
from . import analyze_window_message
from .alerts import on_collar_fall, on_window_decision
from .escalation import Escalator, MemoryStore, sos_key
from .metricas import minutos_de_mensaje, ACTIVO_PASOS, ACTIVO_MG, MIN_COBERTURA_S
from .policy import Decision

DEVICE = "nicecatch-sim-001"
SCENARIOS = {
    "inicio": ("link", "status"),
    "caminar": ("activity",), "reposo": ("activity",), "noche": ("activity",),
    "caida": ("link", "status", "free_fall_suspected", "impact_detected", "fall_confirmed", "window"),
    "sos": ("sos", "sos", "sos"),
    "solo_ia": ("impact_detected", "false_alarm_not_still", "window"),
    "enlace": ("link",), "estado": ("status",),
}
EVENTS = {"free_fall_suspected": "free_fall", "impact_detected": "impact_confirm",
          "fall_confirmed": "fall_confirmed", "false_alarm_not_still": "idle", "sos": "idle"}

def exact(obj, keys):
    return isinstance(obj, dict) and set(obj) == set(keys)

def integer(x, low=0, high=2**53-1):
    return type(x) is int and low <= x <= high

def number(x, low, high):
    return type(x) in (int, float) and math.isfinite(x) and low <= x <= high

def valid_message(m):
    if not isinstance(m, dict):
        return False
    kind=m.get("type")
    if kind == "link":
        return exact(m, ("type","paired")) and type(m["paired"]) is bool
    if kind == "status":
        return exact(m, ("type","active")) and type(m["active"]) is bool
    if kind == "activity":
        if not exact(m, ("type","seq","rx_unix","min")) or not integer(m["seq"]) or not integer(m["rx_unix"],1,4102444800):
            return False
        rows=m["min"]
        if not isinstance(rows,list) or len(rows)!=15:
            return False
        limits=(65535,600,60,3,60,60,65535,60)
        return all(isinstance(row,list) and len(row)==8 and all(integer(v,0,h) for v,h in zip(row,limits)) for row in rows)
    if kind == "event":
        return (exact(m,("type","event","state","ts_ms","svm_g","peak_impact_svm_g","peak_gyro_dps","tilt_change_deg"))
                and isinstance(m["event"],str) and m["event"] in EVENTS and m["state"]==EVENTS[m["event"]]
                and integer(m["ts_ms"]) and all(number(m[k],0,lim) for k,lim in (("svm_g",100),("peak_impact_svm_g",100),("peak_gyro_dps",10000),("tilt_change_deg",360))))
    if kind == "window":
        if not exact(m,("type","id","impact_ts_ms","outcome","hz","pre","n","accel_lsb_per_g","gyro_lsb_per_dps","data")):
            return False
        if not (integer(m["id"]) and integer(m["impact_ts_ms"]) and m["outcome"] in ("fall_confirmed","false_alarm_not_still") and m["hz"]==100 and m["pre"]==150 and m["n"]==400 and m["accel_lsb_per_g"]==4096 and m["gyro_lsb_per_dps"]==65.5 and isinstance(m["data"],str) and len(m["data"])==6400):
            return False
        try:
            return len(base64.b64decode(m["data"],validate=True))==4800
        except ValueError:
            return False
    return False

def validate(batch):
    if not exact(batch,("device_id","batch_id","scenario","messages")) or batch.get("device_id")!=DEVICE:
        return False
    if not isinstance(batch["batch_id"],str) or not re.fullmatch(r"[a-f0-9]{32}",batch["batch_id"]):
        return False
    scenario=batch["scenario"]
    msgs=batch["messages"]
    if not isinstance(scenario,str) or scenario not in SCENARIOS or not isinstance(msgs,list) or len(msgs)!=len(SCENARIOS[scenario]):
        return False
    if not all(valid_message(m) for m in msgs):
        return False
    shape=tuple(m["event"] if m["type"]=="event" else m["type"] for m in msgs)
    if shape!=SCENARIOS[scenario]:
        return False
    if scenario=="sos" and not all(m==msgs[0] for m in msgs):
        return False
    if scenario in ("caida","solo_ia") and msgs[-1]["outcome"]!=("fall_confirmed" if scenario=="caida" else "false_alarm_not_still"):
        return False
    return True

def process(batch, store_factory, analyze=analyze_window_message):
    """One scenario per batch. Raw input stored only under the virtual simulation prefix.
    Dedicated in-memory Escalator uses a no-network sender. Never runs the production handler."""
    if not validate(batch):
        return {"error":"invalid_simulation"},400
    key="nicecatch/simulation/"+DEVICE+"/"+batch["batch_id"]+".json"
    digest=hashlib.sha256(json.dumps(batch,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    store=store_factory(key)
    prior=store.load()
    if prior:
        if prior.get("digest")!=digest:
            return {"error":"batch_conflict"},409
        return prior["receipt"],200
    simulated=[]
    esc=Escalator([{"chat_id":"virtual-notify","name":"Simulated contact"}],
                  lambda *_a,**_kw: simulated.append("would_notify") or {"sent":True},
                  MemoryStore())
    metrics=None; decision=None; paired=None; active=None
    for m in batch["messages"]:
        kind=m["type"]
        if kind=="link":
            paired=m["paired"]
        elif kind=="status":
            active=m["active"]
        elif kind=="activity":
            mins=minutos_de_mensaje(m)
            valid=[x for x in mins if x["cobertura_s"]>=MIN_COBERTURA_S and x["postura"]!=3]
            metrics={"minutes":len(valid),"steps":sum(x["pasos"] for x in valid),
                     "active_minutes":sum(x["pasos"]>=ACTIVO_PASOS or x["actividad_mg"]>=ACTIVO_MG for x in valid),
                     "lying_minutes":sum(x["postura"]==2 or x["acostado_s"]>=30 for x in valid),
                     "simulated_end_unix":m["rx_unix"]}
        elif kind=="event":
            if m["event"]=="sos":
                esc.open_incident("sos",DEVICE,sos_key(DEVICE,m),"SIMULACION")
            elif m["event"]=="fall_confirmed":
                on_collar_fall(esc,DEVICE,m)
        elif kind=="window":
            r=analyze(m)
            d=Decision(**r["decision"])
            on_window_decision(esc,DEVICE,m,d,r["window_id"],hold_s=0)
            decision={"action":d.action,"level":d.level,"probability":d.probability if d.probability is not None and math.isfinite(d.probability) else None}
    receipt={"ok":True,"stored":True,"virtual":True,"device_id":DEVICE,"batch_id":batch["batch_id"],
             "scenario":batch["scenario"],"message_count":len(batch["messages"]),"simulated_incidents":len(esc.incidents()),
             "simulated_notifications":len(simulated),"external_notifications":0,"metrics":metrics,
             "decision":decision,"paired":paired,"active":active,"processed_unix":int(time.time())}
    store.save({"digest":digest,"input":batch,"receipt":receipt})
    return receipt,200

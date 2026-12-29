"""Delivery-only virtual pilot after an acknowledged simulated event."""
import re
from .telegram_pilot import KEY, ID, request_bridge

def deliver(receipt,key,send,bridge=request_bridge):
    if (not isinstance(key,str) or not KEY.fullmatch(key) or receipt.get("virtual") is not True
        or receipt.get("stored") is not True or receipt.get("device_id")!="nicecatch-sim-001"
        or receipt.get("scenario") not in ("caida","sos") or receipt.get("simulated_incidents")!=1
        or not re.fullmatch(r"[a-f0-9]{32}",receipt.get("batch_id",""))):
        return False
    batch=receipt["batch_id"]
    try:
        claim=bridge(key,{"action":"claim_alert","batch_id":batch,"scenario":receipt["scenario"],"processed_unix":receipt["processed_unix"]})
        chat=claim.get("chat_id")
        if claim.get("ok") is not True or not isinstance(chat,str) or not ID.fullmatch(chat):
            return False
        kind="caida detectada" if receipt["scenario"]=="caida" else "SOS recibido"
        try:
            ok=bool(send(chat,"[SIMULACION - NO ES UNA EMERGENCIA]\nNiceCatch: "+kind+" por el collar virtual.\nEvento confirmado por Huawei: "+batch[:8]+".").get("sent"))
        except Exception:
            ok=False
        try:
            bridge(key,{"action":"finish_alert","batch_id":batch,"sent":ok})
        except Exception:
            pass # Do not retry: result can be ambiguous.
        return ok
    except Exception:
        return False

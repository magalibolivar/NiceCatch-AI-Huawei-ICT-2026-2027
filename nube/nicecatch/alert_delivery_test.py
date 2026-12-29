
"""Opt-in delivery test, based on confirmed simulated batches. Not an alarm."""
import re
import time
from .telegram_pilot import ID, KEY, LINK, request_bridge

DEVICE = "nicecatch-sim-001"
BATCH = re.compile(r"[a-f0-9]{32}")
COMMAND = "/prueba_alertas"

def handle_test(message, key, store_factory, send, contacts, bridge=request_bridge, clock=time.time):
    """Return None for unrelated commands. No real escalator, timers, callbacks or health data."""
    if not message or not isinstance(message.get("text"), str):
        return None
    words = message["text"].strip().split()
    if not words or words[0].lower().split("@")[0] != COMMAND:
        return None
    sender = message.get("from_id")
    if message.get("chat_type") != "private" or not isinstance(sender, str) or not ID.fullmatch(sender) or sender != message.get("chat_id"):
        return {"ok":False,"ignored":True}
    def reply(text):
        try:
            return bool(send(sender,text).get("sent"))
        except Exception:
            return False
    if len(words)!=3 or not all(BATCH.fullmatch(x) for x in words[1:]) or words[1]==words[2]:
        return {"ok":False,"sent":reply("Uso: /prueba_alertas ID_CAIDA ID_SOS")}
    if not isinstance(key,str) or not KEY.fullmatch(key):
        return {"ok":False,"sent":reply("Prueba no disponible.")}
    # The current signed bridge verifies ownership. Its unused, short-lived
    # login link is never shown or persisted by this test. Guest links cannot pass.
    try:
        identity=bridge(key,{"action":"login","telegram_id":sender})
    except Exception:
        return {"ok":False,"sent":reply("No pude verificar al titular. Intenta nuevamente.")}
    if not (identity.get("ok") is True and "role" not in identity and isinstance(identity.get("url"),str) and LINK.fullmatch(identity["url"])):
        return {"ok":False,"sent":reply("Prueba reservada al titular del collar virtual. Si acabas de usar /panel, espera 15 segundos e intenta nuevamente.")}
    now=int(clock())
    receipts=[]
    try:
        for batch,scenario in zip(words[1:],("caida","sos")):
            record=store_factory("nicecatch/simulation/"+DEVICE+"/"+batch+".json").load()
            r=record.get("receipt",{})
            if not (r.get("ok") is True and r.get("stored") is True and r.get("virtual") is True and r.get("device_id")==DEVICE and r.get("batch_id")==batch and r.get("scenario")==scenario and r.get("simulated_incidents")==1 and r.get("simulated_notifications")>=1 and r.get("external_notifications")==0 and 0<=now-r.get("processed_unix",0)<=3600):
                return {"ok":False,"sent":reply("No encontre los dos eventos simulados recientes. No se envio ninguna alarma.")}
            receipts.append(r)
        marker=store_factory("nicecatch/simulation-delivery/"+DEVICE+"/"+words[1]+"-"+words[2]+".json")
        prior=marker.load()
        if prior:
            return {"ok":False,"sent":reply("Estos eventos ya se usaron en una prueba. Genera otros dos lotes.")}
        # Reserve before sending; never retry an ambiguous delivery automatically.
        marker.save({"state":"attempted","time":now,"fall":words[1],"sos":words[2]})
    except Exception:
        return {"ok":False,"sent":reply("No pude confirmar los eventos de prueba. No se envio ninguna alarma.")}
    primary=bool(contacts and str(contacts[0].get("chat_id"))==sender)
    configured=any(str(c.get("chat_id"))==sender for c in contacts)
    status=("Este Telegram coincide con el contacto principal configurado." if primary else
            "Este Telegram figura como contacto, pero no es el principal." if configured else
            "Este Telegram es titular del panel, pero no figura entre los contactos de alertas activos.")
    first=reply("[SIMULACION - NO ES UNA EMERGENCIA]\nNiceCatch: caida detectada por el collar virtual.\nEvento confirmado por Huawei: "+words[1][:8]+".")
    second=reply("[SIMULACION - NO ES UNA EMERGENCIA]\nNiceCatch: SOS recibido del collar virtual (tres envios, un incidente).\nEvento confirmado por Huawei: "+words[2][:8]+".\n"+status)
    try:
        marker.save({"state":"finished","time":now,"fall":words[1],"sos":words[2],"sent":[first,second],"is_primary":primary,"is_contact":configured})
    except Exception:
        pass
    return {"ok":first and second,"delivery_test":True,"sent_count":int(first)+int(second),"is_primary":primary,"is_contact":configured}

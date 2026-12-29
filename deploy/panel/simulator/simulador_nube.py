"""NiceCatch cloud-mode launcher. Original simulator remains offline and unchanged."""
import json
import os
import subprocess
import queue
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
from simulador import Simulador, DEVICE, ROOT

def batch_for(scenario, messages):
    return {"device_id":DEVICE,"batch_id":uuid.uuid4().hex,"scenario":scenario,"messages":messages}

def transmit(batch):
    p=subprocess.run(["pwsh.exe","-NoProfile","-NonInteractive","-ExecutionPolicy","RemoteSigned","-File",
                      str(ROOT/"Enviar-simulacion.ps1")],input=json.dumps(batch,ensure_ascii=True,separators=(",",":")),
                     capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=40,
                     creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    try:
        r=json.loads(p.stdout)
        if p.returncode or not r.get("ok"):
            return {"ok":False,"http":r.get("http"),"error":"Huawei no confirmó. Podés reintentar este mismo lote."}
        return r
    except (ValueError,TypeError):
        return {"ok":False,"error":"No se pudo confirmar la respuesta."}

def gui():
    root=tk.Tk()
    root.title("NiceCatch | Collar virtual conectado a la nube")
    root.geometry("930x760");root.minsize(770,580);root.configure(bg="#101c2c")
    style=ttk.Style(root);style.theme_use("clam");style.configure("TButton",font=("Segoe UI",11),padding=10)
    folder=ROOT/"sesiones"/("nube-"+datetime.now().strftime("%Y-%m-%d_%H%M%S_%f"))
    s=Simulador(folder)
    events=[]
    original_send=s.send
    def captured(m):
        r=original_send(m);events.append(m);return r
    s.send=captured
    state=tk.StringVar(value="Listo para enviar. Si el titular activó avisos, caída y SOS pueden mandar SIMULACIÓN al contacto principal.")
    tk.Label(root,text="NICECATCH / COLLAR VIRTUAL EN HUAWEI",fg="#91ead3",bg="#101c2c",font=("Segoe UI",12,"bold")).pack(anchor="w",padx=24,pady=(20,0))
    tk.Label(root,text="Simulaciones en la nube",fg="white",bg="#101c2c",font=("Segoe UI",25,"bold")).pack(anchor="w",padx=24,pady=(4,12))
    tk.Label(root,textvariable=state,fg="white",bg="#23455d",font=("Segoe UI",12),wraplength=850,justify="left",padx=15,pady=12).pack(fill="x",padx=24)
    controls=tk.Frame(root,bg="#101c2c",padx=20,pady=12);controls.pack(fill="x")
    for i in range(3):controls.grid_columnconfigure(i,weight=1)
    log=tk.Text(root,wrap="word",font=("Consolas",10),bg="#f2f7fa",fg="#102638",relief="flat",padx=12,pady=12)
    log.pack(fill="both",expand=True,padx=24,pady=(0,20));log.configure(state="disabled")
    def write(t):
        log.configure(state="normal");log.insert("end",t+"\n");log.see("end");log.configure(state="disabled")
    pending=None;busy=False;results=queue.Queue();buttons=[]
    def set_buttons():
        for b in buttons:b.configure(state="disabled" if busy or pending else "normal")
        retry.configure(state="normal" if pending and not busy else "disabled")
        discard.configure(state="normal" if pending and not busy else "disabled")
    def send_pending():
        nonlocal busy
        if busy or pending is None:return
        busy=True;set_buttons();state.set("Enviando "+pending["scenario"]+" a Huawei…")
        batch=pending
        def work():
            try: results.put(transmit(batch))
            except Exception: results.put({"ok":False,"error":"No se pudo confirmar; reintentá el mismo lote."})
        threading.Thread(target=work,daemon=True).start()
    def poll():
        nonlocal busy,pending
        try:r=results.get_nowait()
        except queue.Empty:root.after(150,poll);return
        busy=False
        if r.get("ok"):
            write("HUAWEI CONFIRMÓ | "+r["scenario"]+" | "+str(r["message_count"])+" mensajes")
            if r.get("metrics"):write("Actividad: "+json.dumps(r["metrics"],ensure_ascii=False))
            if r.get("decision"):write("IA: "+json.dumps(r["decision"],ensure_ascii=False))
            write("Incidentes simulados: "+str(r["simulated_incidents"])+" | consultá entrega de Telegram en Personas y permisos")
            (folder/"nube-confirmadas.jsonl").open("a",encoding="utf-8").write(json.dumps(r,ensure_ascii=False)+"\n")
            pending=None;state.set("Confirmado por Huawei. Actualizá el panel para ver el resultado.")
        else:
            write("NO CONFIRMADO (HTTP "+str(r.get("http") or "?")+") | el lote queda pendiente.")
            state.set("No confirmado. Reintentá el mismo lote sin repetir la simulación local.")
        set_buttons();root.after(150,poll)
    def do(scenario,fn):
        nonlocal pending
        if busy or pending:return
        events.clear()
        try:fn()
        except Exception as exc:messagebox.showerror("Simulador local",str(exc));return
        if not events:return
        pending=batch_for(scenario,list(events))
        (folder/("lote-"+pending["batch_id"]+".json")).write_text(json.dumps(pending,ensure_ascii=False),encoding="utf-8")
        write("SIMULACIÓN | "+scenario+" | "+str(len(events))+" mensajes generados por el motor local")
        send_pending()
    def start():
        if not s.enlace:s.toggle()
        else:s.send({"type":"link","paired":True})
        s.send({"type":"status","active":True})
    actions=[("Iniciar collar / enlace","inicio",start),("Estado activo","estado",lambda:s.send({"type":"status","active":True})),("Cortar / recuperar enlace","enlace",s.toggle),
             ("Caminar +15 min","caminar",lambda:s.actividad("caminar")),("Reposo +15 min","reposo",lambda:s.actividad("reposo")),("Acostado +15 min","noche",lambda:s.actividad("noche")),
             ("Simular caída","caida",lambda:s.replay("caida_simulada")),("SOS (3 envíos)","sos",lambda:s.replay("sos")),("Impacto / solo IA","solo_ia",lambda:s.replay("caida_solo_ia"))]
    for i,(label,scenario,fn) in enumerate(actions):
        b=ttk.Button(controls,text=label,command=lambda scenario=scenario,fn=fn:do(scenario,fn));b.grid(row=i//3,column=i%3,sticky="ew",padx=4,pady=4);buttons.append(b)
    retry=ttk.Button(controls,text="Reintentar lote",command=send_pending);retry.grid(row=3,column=0,sticky="ew",padx=4,pady=4)
    def discard_pending():
        nonlocal pending
        if pending and not busy and messagebox.askyesno("Lote sin confirmar","¿Dejar de reintentar? La copia local queda guardada; Huawei pudo haber recibido el lote."):
            pending=None;state.set("Lote guardado localmente, se interrumpió el reintento.");set_buttons()
    discard=ttk.Button(controls,text="Omitir reintento",command=discard_pending);discard.grid(row=3,column=1,sticky="ew",padx=4,pady=4)
    ttk.Button(controls,text="Abrir panel privado",command=lambda:os.startfile("https://nicecatch.com.ar/panel/")).grid(row=3,column=2,sticky="ew",padx=4,pady=4)
    set_buttons()
    write("El motor local sigue aislado de Internet. Cada botón transmite un lote por un cliente HTTPS limitado al collar virtual. Solo puede enviar avisos etiquetados SIMULACIÓN; no usa datos médicos.")
    write("Iniciá el collar con el primer botón. Cortar el enlace simula desconexión del collar, no interrumpe Internet de la PC.")
    root.after(150,poll);root.mainloop()

if __name__=="__main__":
    if "--check" in __import__("sys").argv:
        b=batch_for("estado",[{"type":"status","active":True}])
        assert b["device_id"]==DEVICE and len(b["batch_id"])==32
        print("Cloud GUI import OK; no network")
    else:
        gui()

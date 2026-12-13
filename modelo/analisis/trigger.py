"""Cuántas caídas generan al menos una ventana con distintos umbrales del disparador (cota superior).
Uso: python modelo/analisis/trigger.py RUTA/fallalld_neck_full_100hz.npz"""
import sys,time,json,numpy as np
sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
import state_machine as SM
d=np.load(sys.argv[1] if len(sys.argv)>1 else '../../dataset/convertido/fallalld_neck_full_100hz.npz')
sig,act=d['sig'],d['activity']
y=(act>=101)&(act<=135)
sig=sig.copy(); sig[...,3:]=np.clip(sig[...,3:],-500,500)
res=[]
for ff,imp in [(0.6,2.2),(0.7,2.2),(0.6,1.8),(0.7,1.8),(0.8,1.8),(0.7,1.6),(0.8,1.5)]:
    cfg=SM.Config(freefall_svm_threshold_g=ff, impact_svm_threshold_g=imp)
    t0=time.time(); fall_c=0; adl_c=0; adl_trials=0
    for s,yy in zip(sig,y):
        n=len(SM.run(s,100,cfg,stop_on_confirm=False).candidates)
        if yy: fall_c+= n>0
        else: adl_c+=n; adl_trials+= n>0
    r=dict(freefall=ff,impact=imp,fall_trigger_recall=round(fall_c/y.sum(),4),falls_triggered=int(fall_c),adl_windows=int(adl_c),adl_trials_with_window=int(adl_trials),secs=round(time.time()-t0))
    print(r,flush=True); res.append(r)
json.dump(res,open('trigger.json','w'),indent=1)

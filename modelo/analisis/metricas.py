"""Reanálisis de políticas y puntos de trabajo con las probabilidades de validación por persona (FallAllD).
Uso: python modelo/analisis/metricas.py  -> imprime y guarda metricas.json"""
import numpy as np, json
d=np.load(__import__('pathlib').Path(__file__).resolve().parents[2]/'demo/data/loso_probs_fallalld.npz',allow_pickle=True)
pc,pg,t=d['prob_cnn'],d['prob_gbm'],d['t']; col=d['collar_trial'].astype(bool); y=d['y_trial'].astype(bool)
N=len(y); out={}
def trial_max(p):
    m=np.full(N,-1.0)
    np.maximum.at(m,t,p); return m
mc,mg,ma=trial_max(pc),trial_max(pg),trial_max((pc+pg)/2)
cand=np.zeros(N,bool); cand[t]=True
out['trials']=int(N); out['falls']=int(y.sum()); out['adl']=int((~y).sum())
out['falls_with_candidate']=int((y&cand).sum()); out['falls_without_candidate']=int((y&~cand).sum())
out['collar_tp_without_candidate']=int((y&col&~cand).sum())
def ev(alert):
    tp=int((alert&y).sum()); fp=int((alert&~y).sum()); return dict(tp=tp,fp=fp,recall=round(tp/y.sum(),4),fa_pct=round(fp/(~y).sum()*100,2),prec=round(tp/max(tp+fp,1),4))
for name,m in [('cnn',mc),('trees',mg),('avg',ma)]:
    out[name+'_alone@0.5']=ev(m>=0.5); out['collar_or_'+name+'@0.5']=ev(col|(m>=0.5))
out['collar']=ev(col)
# operating points: recall of collar OR model at fixed FP budgets
def at_fp(m,budget,use_col=True):
    best=None
    for thr in np.unique(np.r_[m[m>=0],1.01]):
        a=(col if use_col else np.zeros(N,bool))|(m>=thr)
        e=ev(a)
        if e['fp']<=budget and (best is None or e['tp']>best['tp']): best=dict(thr=round(float(thr),4),**e)
    return best
for b in [9,12,15,20,25]:
    out[f'collar_or_cnn_fp<={b}']=at_fp(mc,b); out[f'collar_or_avg_fp<={b}']=at_fp(ma,b); out[f'cnn_alone_fp<={b}']=at_fp(mc,b,False)
# AI doubt note informativeness: among collar-confirmed trials, cnn<0.5
ct=col&y; cf=col&~y
out['collar_confirmed_TP']=int(ct.sum()); out['collar_confirmed_FP']=int(cf.sum())
out['ai_doubts_collar_TP']=int((ct&(mc<0.5)).sum()); out['ai_doubts_collar_FP']=int((cf&(mc<0.5)).sum())
out['collar_TP_with_no_window']=int((ct&(mc<0)).sum())
# AI-only alerts (collar discarded): precision
ao=(~col)&(mc>=0.5); out['ai_only_alerts']=ev(ao)
ao2=(~col)&(ma>=0.5); out['ai_only_alerts_avg']=ev(ao2)
# per-person variability of recall for collar_or_cnn
g=d['g']; pid=np.array(['']*N,dtype=object)
for gi,ti in zip(g,t): pid[ti]=gi
a=col|(mc>=0.5); rec=[]
for p in sorted(set(g)):
    msk=(pid==p)&y
    if msk.sum(): rec.append((p,int(msk.sum()),round(float((a&msk).sum()/msk.sum()),3), int((a&(pid==p)&~y).sum())))
out['per_person_collar_or_cnn']=rec
# windows-level ROC AUC
from itertools import product
def auc(p,yy):
    o=np.argsort(p); r=np.empty(len(p)); r[o]=np.arange(1,len(p)+1); n1=yy.sum(); n0=len(yy)-n1
    return float((r[yy==1].sum()-n1*(n1+1)/2)/(n1*n0))
yw=d['y'].astype(int)
out['auc_window']={'cnn':round(auc(pc,yw),4),'trees':round(auc(pg,yw),4),'avg':round(auc((pc+pg)/2,yw),4)}
json.dump(out,open('metricas.json','w'),indent=1,default=str)
print(json.dumps(out,indent=1,default=str))

# tiers for AI-only alerts
res={}
for lo,hi in [(0.95,1.01),(0.8,0.95),(0.5,0.8),(0.3,0.5)]:
    b=(~col)&(mc>=lo)&(mc<hi); res[f'{lo}-{hi}']=dict(tp=int((b&y).sum()),fp=int((b&~y).sum()))
out['ai_only_bands_cnn']=res
# reachable ceiling
out['reachable_recall_ceiling']=round(645/733,4); out['current_share_of_reachable']=round(612/645,4)
json.dump(out,open('metricas.json','w'),indent=1,default=str)
print(res)

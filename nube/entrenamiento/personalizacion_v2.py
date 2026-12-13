"""
Experimento de personalización v2 (prerregistro: docs/experimentos/personalizacion_v2_prerregistro.md).

Validación cruzada de 2 pliegues por persona, dos particiones (repeticiones / actividades nuevas), tres
condiciones de etiquetas (limpias / ruidosas asimétricas / envenenadas), placebo, y la compuerta del ciclo
calculada solo con datos de producción (nunca con B).

Uso (MindSpore 2.0 como en ModelArts):
  /tmp/ms39/bin/python personalizacion_v2.py --data <datos> --out res.json [--persons a,b] [--seed-noise]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import personalizacion as P1  # noqa: E402
import train_cnn_mindspore as T  # noqa: E402

CONDS = {
    "limpias": dict(unsure=0.0, fall_as_not=0.0, report=1.0, poison=False),
    "ruidosas": dict(unsure=0.10, fall_as_not=0.15, report=0.30, poison=False),
    "envenenadas": dict(unsure=0.0, fall_as_not=0.0, report=1.0, poison=True),
}
FT = dict(epochs=10, lr=3e-4, replay=600)
HARD_NEG_REP = 5


def feedback(p, A, prob, rng, cond):
    """Lo que el sistema sabría de A (solo alertas etiquetadas, reportes y negativas implícitas)."""
    win_t = p["t"]
    lab_idx, lab_y, miss_idx, implicit, hard = [], [], [], [], []
    pos_trials = []
    for t in A:
        w = np.where(win_t == t)[0]
        is_fall = bool(p["y_trial"][t])
        alerted = bool(p["collar_trial"][t]) or (len(w) > 0 and (prob[w] >= 0.5).any())
        if alerted:
            if not len(w):
                continue
            k = int(w[np.argmax(prob[w])])
            lab = int(p["y"][k])
            r = rng.random()
            if r < cond["unsure"]:
                continue
            if lab == 1 and rng.random() < cond["fall_as_not"]:
                lab = 0
            if cond["poison"]:
                lab = 1 - lab
            lab_idx.append(k); lab_y.append(lab)
            if lab == 1:
                pos_trials.append(int(t))
            if lab == 0 and prob[k] >= 0.5:
                hard.append(k)
            implicit += [int(i) for i in w if i != k]
        elif is_fall:
            if rng.random() < cond["report"]:
                near = [int(i) for i in w if p["y"][i] == 1]
                if near:
                    miss_idx.append(near[0])
                    pos_trials.append(int(t))
                    implicit += [int(i) for i in w if i != near[0]]
        else:
            implicit += [int(i) for i in w]
    miss_y = np.zeros(len(miss_idx), int) if cond["poison"] else np.ones(len(miss_idx), int)
    if cond["poison"]:
        pos_trials = []
    return dict(lab_idx=np.array(lab_idx, int), lab_y=np.array(lab_y, int), miss_idx=np.array(miss_idx, int),
                miss_y=miss_y, implicit=np.array(implicit, int), hard=np.array(hard, int), pos_trials=pos_trials)


def score_B(p, B, prob, thr=0.5):
    al = P1.trial_alert(p, B, prob, thr)
    yt = p["y_trial"]
    return {"tp": sum(1 for t, a in al.items() if a and yt[t]), "fp": sum(1 for t, a in al.items() if a and not yt[t]),
            "falls": int(sum(yt[t] for t in B)),
            "missed": sorted(int(t) for t, a in al.items() if yt[t] and not a),
            "fp_trials": sorted(int(t) for t, a in al.items() if a and not yt[t])}


def gate(p, A, fb, prob0, probc, thr_c, E_idx, ylab_E):
    """Compuerta con datos de producción. Devuelve (pasa, detalle)."""
    det = {}
    # G1 global (ventanas de otras personas fuera del repaso), pareado, a nivel ventana, solo IA
    if E_idx is not None:
        b0 = prob0[E_idx] >= 0.5
        bc = probc[E_idx] >= thr_c
        lost = int(((ylab_E == 1) & b0 & ~bc).sum())
        new_fp = int(((ylab_E == 0) & bc & ~b0).sum()) - int(((ylab_E == 0) & b0 & ~bc).sum())
        det["g1_caidas_perdidas"] = lost
        det["g1_fp_netas"] = new_fp
        g1 = lost <= 1 and new_fp <= 1
    else:
        g1 = True
    # G2 la persona: no pierde caídas etiquetadas/reportadas de A que el modelo actual detectaba
    a0 = P1.trial_alert(p, fb["pos_trials"], prob0, 0.5)
    ac = P1.trial_alert(p, fb["pos_trials"], probc, thr_c)
    lostA = sum(1 for t in fb["pos_trials"] if a0[t] and not ac[t])
    det["g2_caidas_perdidas_A"] = lostA
    g2 = lostA == 0
    # G3 sanidad
    wa = np.where(np.isin(p["t"], A))[0]
    sd = float(np.std(probc[wa])) if len(wa) else 1.0
    det["g3_desvio"] = round(sd, 4)
    g3 = sd > 0.05
    det["g"] = [g1, g2, g3]
    return bool(g1 and g2 and g3), det


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--persons", default="")
    ap.add_argument("--seed-noise", action="store_true", help="medir ruido entre corridas del modelo global")
    ap.add_argument("--solo", default="", help="correr solo estos métodos (p. ej. M5)")
    a = ap.parse_args(argv)
    t0 = time.time()
    p = P1.load(a.data)
    W, y, g = p["W"], p["y"], p["g"]
    hp = T.HP
    persons = sorted(set(g.tolist())) if not a.persons else a.persons.split(",")
    rows, noise = [], []
    for person in persons:
        tr = g != person
        tg = time.time()
        gnet, mean, std = P1.ms_train(W[tr], y[tr], hp, seed=0)
        prob0 = np.full(len(W), np.nan)
        prob0[:] = P1.ms_predict(gnet, mean, std, W)
        win_p = np.where(g == person)[0]
        if a.seed_noise:
            gnet1, m1, s1 = P1.ms_train(W[tr], y[tr], hp, seed=1)
            prob1 = P1.ms_predict(gnet1, m1, s1, W)
            trials = np.where(p["g_trial"] == person)[0]
            s0, s1_ = score_B(p, trials, prob0), score_B(p, trials, prob1)
            noise.append({"person": person, "missed_new": len(set(s1_["missed"]) - set(s0["missed"])),
                          "missed_recovered": len(set(s0["missed"]) - set(s1_["missed"])),
                          "fp_new": len(set(s1_["fp_trials"]) - set(s0["fp_trials"])),
                          "fp_removed": len(set(s0["fp_trials"]) - set(s1_["fp_trials"]))})
            print(f"  ruido entre semillas: {noise[-1]}", flush=True)
        rng_rep = np.random.default_rng(1)
        others = np.where(tr)[0]
        rep = rng_rep.choice(others, min(FT["replay"], len(others)), replace=False)
        E_idx = np.setdiff1d(others, rep)
        print(f"{person}: global en {time.time() - tg:.0f} s", flush=True)
        for mode in ("repeticiones", "actividades_nuevas"):
            A0, B0 = P1.split_trials(p, person, 0, mode)
            for fold, (A, B) in enumerate(((A0, B0), (B0, A0))):
                if len(A) == 0 or len(B) == 0:
                    continue
                base = score_B(p, B, prob0)
                # placebo: ajuste fino sin datos de la persona (solo repaso)
                net, _, _ = P1.ms_train(W[rep], y[rep], hp, init_net=gnet, mean=mean, std=std,
                                        epochs=FT["epochs"], lr=FT["lr"], seed=fold)
                probP = P1.ms_predict(net, mean, std, W)
                passP, detP = gate(p, A, {"pos_trials": []}, prob0, probP, 0.5, E_idx, y[E_idx])
                placebo = {**score_B(p, B, probP), "gate": passP, "gate_det": detP}
                for cname, cond in CONDS.items():
                    rng = np.random.default_rng(1000 + fold)
                    fb = feedback(p, A, prob0, rng, cond)
                    res = {"person": person, "mode": mode, "fold": fold, "cond": cname, "M0": base,
                           "P": placebo,
                           "fb": {"etiquetadas": int(len(fb["lab_idx"])), "caidas_etiquetadas": int(fb["lab_y"].sum()),
                                  "negativos_dificiles": int(len(fb["hard"])), "no_avisadas_usadas": int(len(fb["miss_idx"]))}}
                    # M1 calibración en A con lo que se sabría (alertas etiquetadas + reportes; resto negativo)
                    best, best_s = 0.5, None
                    known_pos = set(fb["pos_trials"])
                    for thr in P1.GRID:
                        al = P1.trial_alert(p, A, prob0, float(thr))
                        s_ = sum((1 if t in known_pos else -1) for t, on in al.items() if on)
                        if best_s is None or s_ > best_s or (s_ == best_s and abs(thr - 0.5) < abs(best - 0.5)):
                            best, best_s = float(thr), s_
                    ok1, det1 = gate(p, A, fb, prob0, prob0, best, None, None)
                    res["M1"] = {**score_B(p, B, prob0, best), "thr": best, "gate": ok1, "gate_det": det1}
                    pos_idx = np.concatenate([fb["lab_idx"][fb["lab_y"] == 1], fb["miss_idx"][fb["miss_y"] == 1]])
                    variants = {
                        "M5": (np.repeat(pos_idx, 2), np.ones(2 * len(pos_idx), int)),
                        "M2": (np.concatenate([fb["lab_idx"], fb["implicit"]]),
                               np.concatenate([fb["lab_y"], np.zeros(len(fb["implicit"]), int)])),
                        "M3": (np.repeat(fb["hard"], HARD_NEG_REP), np.zeros(len(fb["hard"]) * HARD_NEG_REP, int)),
                        "M4": (np.concatenate([fb["lab_idx"], fb["implicit"], fb["miss_idx"]]),
                               np.concatenate([fb["lab_y"], np.zeros(len(fb["implicit"]), int), fb["miss_y"]])),
                    }
                    for name, (idx, lab) in variants.items():
                        if a.solo and name not in a.solo.split(","):
                            res[name] = {**base, "gate": False, "gate_det": {"no_corrido": True}, "sin_datos": True}
                            continue
                        if len(idx) == 0:
                            res[name] = {**base, "gate": False, "gate_det": {"sin_datos": True}, "sin_datos": True}
                            continue
                        net, _, _ = P1.ms_train(np.concatenate([W[rep], W[idx]]), np.concatenate([y[rep], lab]), hp,
                                                init_net=gnet, mean=mean, std=std, epochs=FT["epochs"], lr=FT["lr"],
                                                seed=fold)
                        probc = P1.ms_predict(net, mean, std, W)
                        ok, det = gate(p, A, fb, prob0, probc, 0.5, E_idx, y[E_idx])
                        if name == "M5":
                            # compuerta monótona (estructural, no depende de las etiquetas): ninguna ventana que el
                            # modelo actual alerta (en la persona o en las demás) puede dejar de alertar
                            wa = np.where(np.isin(p["t"], A))[0]
                            chk = np.concatenate([wa, E_idx])
                            silenced = int(((prob0[chk] >= 0.5) & (probc[chk] < 0.5)).sum())
                            det["g4_alertas_silenciadas"] = silenced
                            ok = ok and silenced == 0
                        res[name] = {**score_B(p, B, probc), "gate": ok, "gate_det": det}
                    rows.append(res)
                    print(f"  {mode} f{fold} {cname:11s} M0 {base['tp']}/{base['falls']} fp{base['fp']} | " +
                          " ".join(f"{m} {res[m]['tp']} fp{res[m]['fp']}{'' if res[m]['gate'] else '✗'}"
                                   for m in ("M1", "M2", "M3", "M4", "M5")) +
                          f" | P {placebo['tp']} fp{placebo['fp']}{'' if passP else '✗'}", flush=True)
        a.out.write_text(json.dumps({"rows": rows, "noise": noise, "ft": FT, "conds": CONDS,
                                     "runtime_s": round(time.time() - t0, 1)}), encoding="utf-8")
    print(f"listo en {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()

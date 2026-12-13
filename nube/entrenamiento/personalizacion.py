"""
Experimento de personalización (FallAllD, cuello): ¿NiceCatch aprende de los errores de cada persona
sin empeorar?

Diseño (decidido antes de correr; ver docs/experimentos/personalizacion.md):
- Por persona p: modelo global G_p entrenado con las otras 13 personas (como en la validación LOSO).
- Los ensayos de p se parten en adaptación A y evaluación B. Por cada actividad, sus repeticiones se
  reparten entre A y B (una actividad con una sola repetición va a un lado al azar). Todas las ventanas
  de un ensayo quedan del mismo lado. Se repite con 3 semillas.
  Variante "actividades nuevas": A y B con actividades distintas (lo que pasa en B nunca se vio en A).
- Feedback realista en A (lo único que existiría en una casa):
    * cada alerta (collar o IA >= 0,5) recibe etiqueta del cuidador: la ventana que alertó queda
      «fue caída» / «no fue caída» (con ruido opcional: «no sé» se descarta, algunas se invierten);
    * caídas sin alerta: «caída no detectada» con probabilidad REPORT_P; sirve solo si existe una
      ventana de ese ensayo cerca del momento de la caída (si no hay ventana, no se puede aprender);
    * el resto de las ventanas de A sin alerta y sin reporte cuentan como negativas implícitas.
- Métodos, evaluados SOLO en B (que nunca se usa para elegir nada):
    M0 global, umbral 0,5
    M1 calibración: umbral por persona elegido en A (grilla 0,30-0,90, máx. TP-FP en A, empate -> 0,5)
    M2 ajuste fino con el feedback de A (alertas etiquetadas + negativas implícitas) + repaso de datos globales
    M3 negativos difíciles: solo las falsas alarmas de A (x5) + repaso
    M4 M2 + caídas no detectadas reportadas
- Regla final como en el sistema: alerta si el collar confirma O la IA >= umbral (el collar nunca se apaga).
- Métrica por ensayo de B: caídas detectadas y falsas alarmas; por persona y en total; IC 95 % por bootstrap
  de personas para la diferencia contra M0.

Uso (con MindSpore 2.0 como en ModelArts):
  /tmp/ms39/bin/python personalizacion.py --data /ruta/datos --out resultados_personalizacion.json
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
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "modelo"))

import train_cnn_mindspore as T  # noqa: E402
from train_model import FALL_CENTER, FALL_TOL, load_npz_parts  # noqa: E402

GRID = np.round(np.arange(0.30, 0.91, 0.05), 2)
REPORT_P = 0.8          # probabilidad de que la familia reporte una caída que no avisó
NOISE_UNSURE = 0.10     # etiquetas «no sé» (se descartan)
NOISE_FLIP = 0.05       # etiquetas equivocadas
HARD_NEG_REP = 5
FT = dict(epochs=10, lr=3e-4, replay=600)


# ---------------------------------------------------------------- datos
def load(data_dir: Path):
    import state_machine as SM
    npz = data_dir / "fallalld_neck_full_100hz.npz"
    p = T.windows_fallalld(npz, SM)
    meta = load_npz_parts(npz)
    p["activity"] = meta["activity"]
    p["rep"] = meta["trial"]
    p["subject"] = meta["subject"]
    # momento del impacto de cada ventana: para saber qué ventana corresponde a la caída reportada
    return p


def split_trials(p, person: str, seed: int, mode: str):
    """Devuelve (A, B): índices de ensayo de la persona."""
    rng = np.random.default_rng(seed)
    trials = np.where(p["g_trial"] == person)[0]
    A, B = [], []
    if mode == "repeticiones":
        for act in sorted(set(p["activity"][trials].tolist())):
            tr = trials[p["activity"][trials] == act]
            tr = tr[rng.permutation(len(tr))]
            if len(tr) == 1:
                (A if rng.random() < 0.5 else B).append(int(tr[0]))
            else:
                h = len(tr) // 2 + (rng.random() < 0.5 if len(tr) % 2 else 0)
                A += tr[:h].tolist(); B += tr[h:].tolist()
    else:  # actividades nuevas: las actividades se reparten, estratificando caídas y no caídas
        for is_fall in (0, 1):
            tr_k = trials[p["y_trial"][trials] == is_fall]
            acts = np.array(sorted(set(p["activity"][tr_k].tolist())))
            acts = acts[rng.permutation(len(acts))]
            half = set(acts[: len(acts) // 2].tolist())
            for t in tr_k:
                (A if p["activity"][t] in half else B).append(int(t))
    return np.array(A, int), np.array(B, int)


# ---------------------------------------------------------------- modelo
def ms_train(W, y, hp, init_net=None, mean=None, std=None, epochs=None, lr=None, seed=0):
    """Entrena (o ajusta, si init_net) una red. Con init_net conserva su normalización."""
    import mindspore as ms
    import mindspore.nn as nn

    ms.set_context(mode=ms.GRAPH_MODE, device_target="CPU")
    ms.set_seed(seed)
    rng = np.random.default_rng(seed)
    if mean is None:
        C = T.channels(W)
        mean = C.mean((0, 2)).astype(np.float32)
        std = (C.std((0, 2)) + 1e-6).astype(np.float32)
    net = T.build_net(hp["dropout"])
    if init_net is not None:
        ms.load_param_into_net(net, {k: ms.Parameter(v.asnumpy().copy(), name=k)
                                     for k, v in init_net.parameters_dict().items()})
    pos = max(1, int(y.sum()))
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=ms.Tensor(np.array([max(1.0, (len(y) - pos) / pos)], np.float32)))
    opt = nn.Adam(net.trainable_params(), learning_rate=lr or hp["lr"], weight_decay=hp["weight_decay"])

    def forward(x, t):
        return loss_fn(net(x), t)

    grad_fn = ms.value_and_grad(forward, None, opt.parameters)
    net.set_train(True)
    for _ in range(epochs or hp["epochs"]):
        order = rng.permutation(len(W))
        for i in range(0, len(order), hp["batch"]):
            b = order[i:i + hp["batch"]]
            xb = (T.channels(T.shift_batch(W[b], rng, hp["shift"])) - mean[:, None]) / std[:, None]
            _, grads = grad_fn(ms.Tensor(xb.astype(np.float32)), ms.Tensor(y[b].astype(np.float32)))
            opt(grads)
    net.set_train(False)
    return net, mean, std


def ms_predict(net, mean, std, W):
    import mindspore as ms
    net.set_train(False)
    out = []
    for i in range(0, len(W), 128):  # en lotes: para el experimento la diferencia (<1e-3) no cambia decisiones
        xb = (T.channels(W[i:i + 128]) - mean[:, None]) / std[:, None]
        out.append(net(ms.Tensor(xb.astype(np.float32))).asnumpy().reshape(-1))
    z = np.concatenate(out) if out else np.zeros(0)
    return 1 / (1 + np.exp(-z))


# ---------------------------------------------------------------- feedback y evaluación
def trial_alert(p, trials, prob, thr):
    """Alerta por ensayo con la regla del sistema: collar O IA >= thr."""
    win_t = p["t"]
    out = {}
    for t in trials:
        w = np.where(win_t == t)[0]
        ai = bool(len(w) and (prob[w] >= thr).any())
        out[int(t)] = bool(p["collar_trial"][t]) or ai
    return out


def feedback(p, A, prob, rng, noise=True):
    """Lo que el sistema aprendería de A. Devuelve dict de índices de ventana y etiquetas."""
    win_t = p["t"]
    lab_idx, lab_y, miss_idx, implicit_neg = [], [], [], []
    hard_neg = []
    windowless = 0
    reported = 0
    for t in A:
        w = np.where(win_t == t)[0]
        is_fall = bool(p["y_trial"][t])
        alerted_ai = w[prob[w] >= 0.5] if len(w) else w
        alerted = bool(p["collar_trial"][t]) or len(alerted_ai) > 0
        if alerted:
            # la ventana que alertó: la de mayor probabilidad del ensayo
            if len(w):
                k = int(w[np.argmax(prob[w])])
                lab = int(p["y"][k])
                if noise:
                    r = rng.random()
                    if r < NOISE_UNSURE:
                        continue
                    if r < NOISE_UNSURE + NOISE_FLIP:
                        lab = 1 - lab
                lab_idx.append(k); lab_y.append(lab)
                if lab == 0 and prob[k] >= 0.5:
                    hard_neg.append(k)
                implicit_neg += [int(i) for i in w if i != k]
        elif is_fall:
            if rng.random() < REPORT_P:
                reported += 1
                near = [int(i) for i in w if p["y"][i] == 1]
                if near:
                    miss_idx.append(near[0])
                    implicit_neg += [int(i) for i in w if i != near[0]]
                else:
                    windowless += 1
        else:
            implicit_neg += [int(i) for i in w]
    return {"lab_idx": np.array(lab_idx, int), "lab_y": np.array(lab_y, int), "miss_idx": np.array(miss_idx, int),
            "implicit_neg": np.array(implicit_neg, int), "hard_neg": np.array(hard_neg, int),
            "windowless": windowless, "reported": reported}


def calibrate(p, A, prob):
    """Umbral por persona con lo que se sabría de A (alertas etiquetadas + reportes; resto negativo)."""
    best, best_s = 0.5, None
    yt = p["y_trial"]
    for thr in GRID:
        al = trial_alert(p, A, prob, thr)
        s = sum((1 if yt[t] else -1) for t, a in al.items() if a)
        if best_s is None or s > best_s or (s == best_s and abs(thr - 0.5) < abs(best - 0.5)):
            best, best_s = float(thr), s
    return best


def score(p, B, prob, thr):
    al = trial_alert(p, B, prob, thr)
    yt = p["y_trial"]
    tp = sum(1 for t, a in al.items() if a and yt[t]); fp = sum(1 for t, a in al.items() if a and not yt[t])
    falls = int(sum(yt[t] for t in B))
    return {"tp": tp, "fp": fp, "falls": falls, "adl": len(B) - falls,
            "missed_trials": [int(t) for t, a in al.items() if yt[t] and not a]}


def bootstrap_ci(deltas: np.ndarray, n=5000, seed=0):
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(deltas), (n, len(deltas)))
    s = deltas[idx].sum(1)
    return [float(np.percentile(s, 2.5)), float(np.percentile(s, 97.5))]


# ---------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--modes", default="repeticiones,actividades_nuevas")
    ap.add_argument("--persons", default="")
    ap.add_argument("--no-noise", action="store_true")
    args = ap.parse_args(argv)
    t0 = time.time()
    p = load(args.data)
    W, y, g = p["W"], p["y"], p["g"]
    hp = T.HP
    persons = sorted(set(g.tolist())) if not args.persons else args.persons.split(",")
    rows = []
    for person in persons:
        tr = g != person
        tg = time.time()
        gnet, mean, std = ms_train(W[tr], y[tr], hp, seed=0)
        win_p = np.where(g == person)[0]
        prob0 = np.full(len(W), np.nan)
        prob0[win_p] = ms_predict(gnet, mean, std, W[win_p])
        print(f"{person}: global en {time.time() - tg:.0f} s", flush=True)
        rng_rep = np.random.default_rng(1)
        rep_idx = np.where(tr)[0]
        for mode in args.modes.split(","):
            for seed in range(args.seeds):
                A, B = split_trials(p, person, seed, mode)
                if len(A) == 0 or len(B) == 0:
                    continue
                rng = np.random.default_rng(100 + seed)
                fb = feedback(p, A, prob0, rng, noise=not args.no_noise)
                res = {"person": person, "mode": mode, "seed": seed, "nA": len(A), "nB": len(B),
                       "fb": {"labeled": int(len(fb["lab_idx"])), "labeled_fall": int(fb["lab_y"].sum()),
                              "hard_neg": int(len(fb["hard_neg"])), "missed_used": int(len(fb["miss_idx"])),
                              "windowless": fb["windowless"], "reported": fb["reported"]}}
                res["M0"] = score(p, B, prob0, 0.5)
                thr = calibrate(p, A, prob0)
                res["M1"] = {**score(p, B, prob0, thr), "thr": thr}
                rep = rng_rep.choice(rep_idx, min(FT["replay"], len(rep_idx)), replace=False)
                variants = {
                    "M2": (np.concatenate([fb["lab_idx"], fb["implicit_neg"]]),
                           np.concatenate([fb["lab_y"], np.zeros(len(fb["implicit_neg"]), int)])),
                    "M3": (np.repeat(fb["hard_neg"], HARD_NEG_REP), np.zeros(len(fb["hard_neg"]) * HARD_NEG_REP, int)),
                    "M4": (np.concatenate([fb["lab_idx"], fb["implicit_neg"], fb["miss_idx"]]),
                           np.concatenate([fb["lab_y"], np.zeros(len(fb["implicit_neg"]), int),
                                           np.ones(len(fb["miss_idx"]), int)])),
                }
                for name, (idx, lab) in variants.items():
                    if len(idx) == 0 or (name == "M3" and len(fb["hard_neg"]) == 0):
                        res[name] = {**res["M0"], "sin_cambios": True}
                        continue
                    Wf = np.concatenate([W[rep], W[idx]]); yf = np.concatenate([y[rep], lab])
                    net, _, _ = ms_train(Wf, yf, hp, init_net=gnet, mean=mean, std=std,
                                         epochs=FT["epochs"], lr=FT["lr"], seed=seed)
                    prob = np.full(len(W), np.nan)
                    prob[win_p] = ms_predict(net, mean, std, W[win_p])
                    res[name] = score(p, B, prob, 0.5)
                rows.append(res)
                print(f"  {mode} s{seed}: " + "  ".join(f"{m} {res[m]['tp']}/{res[m]['falls']} fp{res[m]['fp']}"
                                                         for m in ("M0", "M1", "M2", "M3", "M4")), flush=True)
    summary = summarize(rows)
    args.out.write_text(json.dumps({"design": {"report_p": REPORT_P, "noise_unsure": NOISE_UNSURE,
                                               "noise_flip": NOISE_FLIP, "hard_neg_rep": HARD_NEG_REP, "ft": FT,
                                               "grid": GRID.tolist(), "seeds": args.seeds,
                                               "noise": not args.no_noise},
                                    "rows": rows, "summary": summary,
                                    "runtime_s": round(time.time() - t0, 1)}, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


def summarize(rows):
    out = {}
    for mode in sorted(set(r["mode"] for r in rows)):
        rs = [r for r in rows if r["mode"] == mode]
        persons = sorted(set(r["person"] for r in rs))
        mode_out = {}
        for m in ("M0", "M1", "M2", "M3", "M4"):
            tp = sum(r[m]["tp"] for r in rs); fp = sum(r[m]["fp"] for r in rs)
            falls = sum(r[m]["falls"] for r in rs); adl = sum(r[m]["adl"] for r in rs)
            # diferencias contra M0 por persona (sumando semillas), para IC por bootstrap de personas
            dtp = np.array([sum(r[m]["tp"] - r["M0"]["tp"] for r in rs if r["person"] == q) for q in persons])
            dfp = np.array([sum(r[m]["fp"] - r["M0"]["fp"] for r in rs if r["person"] == q) for q in persons])
            # peor caso por persona: caídas que M0 detectaba y m deja de detectar (en B)
            lost = 0
            worst = 0.0
            for q in persons:
                rq = [r for r in rs if r["person"] == q]
                f = sum(r["M0"]["falls"] for r in rq)
                l_q = sum(len(set(r[m]["missed_trials"]) - set(r["M0"]["missed_trials"])) for r in rq)
                lost += l_q
                if f >= 5:
                    worst = max(worst, (sum(r["M0"]["tp"] for r in rq) - sum(r[m]["tp"] for r in rq)) / f)
            mode_out[m] = {"tp": tp, "falls": falls, "recall": round(tp / max(1, falls), 4), "fp": fp, "adl": adl,
                           "delta_tp": int(dtp.sum()), "delta_tp_ci95": bootstrap_ci(dtp),
                           "delta_fp": int(dfp.sum()), "delta_fp_ci95": bootstrap_ci(dfp),
                           "caidas_que_m0_detectaba_y_pierde": lost,
                           "peor_perdida_de_sensibilidad_por_persona": round(worst, 3)}
        out[mode] = mode_out
    return out


if __name__ == "__main__":
    main()

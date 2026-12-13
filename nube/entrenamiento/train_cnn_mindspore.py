"""
Entrena la red convolucional 1D de NiceCatch con MindSpore y la exporta.

Mismas ventanas que el modelo de árboles (train_model.py): las que manda el collar en
cada impacto que detecta la máquina de estados. Entrada y arquitectura en
nicecatch/cnn.py.

1. Valida dejando una persona afuera por vez y lo compara, toma por toma, con la
   máquina de estados sola, con el modelo de árboles y con el promedio de los dos
   (los árboles necesitan scikit-learn; sin él se saltean).
2. Entrena con todo y exporta:
     cnn.mindir   para servir con MindSpore (ModelArts)
     cnn.json     pesos para nicecatch/cnn.py (numpy, sin MindSpore)
   y verifica que las dos den lo mismo.

En la PC:
  python entrenamiento/train_cnn_mindspore.py --data_url ../dataset/convertido --train_url salida/ \\
      --state-machine ../modelo
En ModelArts (trabajo de entrenamiento, imagen predefinida de MindSpore, CPU alcanza):
  archivo de arranque: entrenamiento/train_cnn_mindspore.py; entrada data_url = carpeta de OBS con
  fallalld_neck_full_100hz.npz (y propio_100hz.npz si hay); salida train_url. Ver nube/README.md.

--data_url es una carpeta: usa fallalld_neck_full_100hz.npz (o sus partes .partN.npz) y, si
están, propio_100hz.npz y ventanas_etiquetadas.npz (ventanas propias etiquetadas por los
contactos, ver nube/ciclo/exportar_etiquetas.py).

Ciclo de aprendizaje seguro (nicecatch/ciclo.py): además de validar, elige los umbrales sin
fuga (validación anidada, entrenamiento/umbrales.py), compara contra la línea base v1
(linea_base_v1.npz) con las reglas fijas de la compuerta y deja en --train_url una versión
candidata con manifest.json (sha256 de modelo, datos y código; métricas; compuerta). La
candidata NO se activa sola: se activa a mano (NICECATCH_MODEL_VERSION) y solo si pasó.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
NUBE = HERE.parent
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(HERE))
from nicecatch.cnn import CHANNELS, STEPS, CnnModel, channels  # noqa: E402
from train_model import (metrics, policy_predictions, trial_predictions, windows_fallalld,  # noqa: E402
                         windows_propio)
import umbrales as U  # noqa: E402
from nicecatch.ciclo import build_manifest, evaluate_gate, sha256_file  # noqa: E402

FIXED_THRESHOLDS = (0.5, 0.95)  # los de producción (v1): la compuerta compara con estos

THRESHOLD = 0.5
HP = dict(epochs=30, batch=64, lr=1e-3, weight_decay=1e-4, dropout=0.3, shift=10, seed=0)


def build_net(dropout: float):
    import math

    import mindspore.nn as nn
    import mindspore.ops as ops
    from mindspore.common.initializer import HeUniform, Uniform

    # Inicialización explícita (la de MindSpore >= 2.3). MindSpore 2.0, el de la imagen de ModelArts,
    # usa por defecto normal(0, 0,01): con eso los gradientes de las convoluciones quedan en ~1e-7 y
    # la red no aprende (en ModelArts dio recall 43 % y 192 falsas alarmas; la compuerta la frenó).
    def init(fan_in):
        return dict(weight_init=HeUniform(math.sqrt(5)), bias_init=Uniform(1 / math.sqrt(fan_in)))

    def conv(cin, cout, k):
        return nn.Conv1d(cin, cout, k, pad_mode="pad", padding=k // 2, has_bias=True, **init(cin * k))

    class NiceCatchCNN(nn.Cell):
        def __init__(self):
            super().__init__()
            self.conv1 = conv(len(CHANNELS), 8, 7)
            self.conv2 = conv(8, 16, 5)
            self.conv3 = conv(16, 16, 5)
            self.pool = nn.MaxPool1d(kernel_size=2, stride=2)
            self.relu = nn.ReLU()
            self.fc1 = nn.Dense(32, 16, **init(32))
            self.fc2 = nn.Dense(16, 1, **init(16))
            self.drop = nn.Dropout(p=dropout)
            self.cat = ops.Concat(axis=1)

        def construct(self, x):
            h = self.pool(self.relu(self.conv1(x)))
            h = self.pool(self.relu(self.conv2(h)))
            h = self.relu(self.conv3(h))
            z = self.cat((h.mean(axis=2), h.max(axis=2)))
            z = self.drop(self.relu(self.fc1(z)))
            return self.fc2(z).squeeze(-1)

    return NiceCatchCNN()


def shift_batch(W: np.ndarray, rng, max_shift: int) -> np.ndarray:
    """Aumentación: corre cada ventana hasta ±max_shift muestras (repite el borde)."""
    if max_shift <= 0:
        return W
    n, L, _ = W.shape
    s = rng.integers(-max_shift, max_shift + 1, n)
    idx = np.clip(np.arange(L)[None, :] + s[:, None], 0, L - 1)
    return W[np.arange(n)[:, None], idx]


def train(W: np.ndarray, y: np.ndarray, hp: dict, verbose=False):
    """Entrena una red con ventanas crudas W (N, 400, 6). Devuelve (red, media, desvío)."""
    import mindspore as ms
    import mindspore.nn as nn

    # CPU explícito: la imagen predefinida de ModelArts trae MindSpore para GPU, que por defecto
    # busca una GPU; la red es chica y en CPU alcanza (NICECATCH_MS_DEVICE=GPU para usar una).
    ms.set_context(mode=ms.GRAPH_MODE, device_target=os.environ.get("NICECATCH_MS_DEVICE", "CPU"))

    ms.set_seed(hp["seed"])
    rng = np.random.default_rng(hp["seed"])
    C = channels(W)
    mean = C.mean((0, 2)).astype(np.float32)
    std = (C.std((0, 2)) + 1e-6).astype(np.float32)
    pos = max(1, int(y.sum()))
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=ms.Tensor(np.array([(len(y) - pos) / pos], np.float32)))
    net = build_net(hp["dropout"])
    opt = nn.Adam(net.trainable_params(), learning_rate=hp["lr"], weight_decay=hp["weight_decay"])

    def forward(x, t):
        return loss_fn(net(x), t)

    grad_fn = ms.value_and_grad(forward, None, opt.parameters)

    def step(x, t):
        loss, grads = grad_fn(x, t)
        opt(grads)
        return loss

    net.set_train(True)
    for ep in range(hp["epochs"]):
        order = rng.permutation(len(W))
        tot = 0.0
        for i in range(0, len(order), hp["batch"]):
            b = order[i:i + hp["batch"]]
            xb = (channels(shift_batch(W[b], rng, hp["shift"])) - mean[:, None]) / std[:, None]
            tot += float(step(ms.Tensor(xb.astype(np.float32)), ms.Tensor(y[b].astype(np.float32)))) * len(b)
        if verbose and (ep + 1) % 10 == 0:
            print(f"  época {ep + 1}: pérdida {tot / len(W):.4f}")
    net.set_train(False)
    return net, mean, std


def predict(net, mean, std, W: np.ndarray) -> np.ndarray:
    import mindspore as ms

    # De a una ventana, como el collar y FunctionGraph: con MindSpore 2.0 en CPU (la imagen de ModelArts)
    # la salida en lotes de 256 difiere hasta 4,5e-4 de la de a una; de a una coincide con el MINDIR y numpy.
    net.set_train(False)
    out = []
    for i in range(len(W)):
        xb = (channels(W[i:i + 1]) - mean[:, None]) / std[:, None]
        out.append(net(ms.Tensor(xb.astype(np.float32))).asnumpy().reshape(-1))
    logits = np.concatenate(out) if out else np.zeros(0)
    return 1.0 / (1.0 + np.exp(-logits))


def loso(W, y, g, hp) -> np.ndarray:
    prob = np.full(len(W), np.nan)
    for k, grp in enumerate(sorted(set(g.tolist()))):
        te = g == grp
        tr = ~te
        if len(set(y[tr].tolist())) < 2:
            continue
        t0 = time.time()
        net, mean, std = train(W[tr], y[tr], hp)
        prob[te] = predict(net, mean, std, W[te])
        print(f"  [{k + 1}] {grp}: {te.sum()} ventanas, {time.time() - t0:.0f} s")
    return prob


def nested_thresholds(W, y, g, part: dict, hp, folds: int) -> dict:
    """Para cada persona: umbrales elegidos con probabilidades fuera de muestra de las OTRAS
    personas (validación interna por grupos, `folds` grupos). La persona evaluada no participa
    ni del entrenamiento ni de la elección de sus umbrales."""
    out = {}
    persons = sorted(set(g.tolist()))
    for k, grp in enumerate(persons):
        t0 = time.time()
        tr_persons = [p for p in persons if p != grp]
        inner_prob = np.full(len(W), np.nan)
        for inner in U.inner_folds(tr_persons, folds):
            te = np.isin(g, inner)
            tr = np.isin(g, tr_persons) & ~te
            if len(set(y[tr].tolist())) < 2 or not te.any():
                continue
            net, mean, std = train(W[tr], y[tr], hp)
            inner_prob[te] = predict(net, mean, std, W[te])
        trials = np.isin(part["g_trial"], tr_persons)
        pm = U.trial_max_prob(np.where(np.isin(g, tr_persons), inner_prob, np.nan), part["t"], part["n_trials"])
        yt, ct = part["y_trial"][trials], part["collar_trial"][trials]
        ta = U.choose_alert(pm[trials], yt, ct)
        out[grp] = (ta, U.choose_urgent(pm[trials], yt, ct, ta))
        print(f"  [anidada {k + 1}/{len(persons)}] {grp}: umbrales {out[grp]} ({time.time() - t0:.0f} s)")
    return out


def code_hash() -> str:
    import hashlib
    h = hashlib.sha256()
    for p in (Path(__file__), HERE / "umbrales.py", HERE / "train_model.py", NUBE / "nicecatch" / "cnn.py",
              NUBE / "nicecatch" / "ciclo.py"):
        h.update(p.read_bytes())
    return h.hexdigest()


def baseline_report(path: Path, part: dict, y_win, t_win) -> dict | None:
    """Métricas de la línea base v1 (sus probabilidades fuera de muestra, guardadas) con los umbrales fijos."""
    if not path.exists():
        return None
    b = np.load(path)
    if len(b["y"]) != len(y_win) or not (np.array_equal(b["y"], y_win) and np.array_equal(b["t"], t_win)):
        print("la línea base no corresponde a estas ventanas: no se puede comparar")
        return None
    pm = U.trial_max_prob(b["prob_cnn"], b["t"], part["n_trials"])
    pooled = U.evaluate(pm, part["y_trial"], part["collar_trial"], *FIXED_THRESHOLDS)
    pooled["detected"] = np.where(U.policy(pm, part["collar_trial"], FIXED_THRESHOLDS[0]))[0].tolist()
    pooled["falls"] = np.where(np.asarray(part["y_trial"]) == 1)[0].tolist()
    pooled["trial_person"] = {str(i): str(x) for i, x in enumerate(part["g_trial"])}
    return {"pooled": pooled,
            "per_person": U.per_group(pm, part["y_trial"], part["collar_trial"], part["g_trial"], FIXED_THRESHOLDS)}


def export(net, mean, std, out_dir: Path, extra: dict) -> dict:
    import mindspore as ms

    params = {}
    for p in net.trainable_params():
        name = p.name.replace(".weight", ".w").replace(".bias", ".b")
        v = p.asnumpy()
        if name.startswith("conv") and v.ndim == 4:  # MindSpore guarda (out, in, 1, k)
            v = v.reshape(v.shape[0], v.shape[1], v.shape[3])
        params[name] = v.tolist()
    spec = {"format": "nicecatch-cnn-v1", "channels": CHANNELS, "threshold": THRESHOLD,
            "norm_mean": mean.tolist(), "norm_std": std.tolist(), "params": params, **extra}
    (out_dir / "cnn.json").write_text(json.dumps(spec), encoding="utf-8")
    ms.export(net, ms.Tensor(np.zeros((1, len(CHANNELS), STEPS), np.float32)), file_name=str(out_dir / "cnn"),
              file_format="MINDIR")
    return spec


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data_url", type=Path, required=True, help="carpeta con los .npz")
    ap.add_argument("--train_url", type=Path, required=True, help="carpeta de salida")
    ap.add_argument("--state-machine", type=Path, default=NUBE.parent / "modelo",
                    help="carpeta con state_machine.py (en ModelArts, subirla junto con el código)")
    ap.add_argument("--epochs", type=int, default=HP["epochs"])
    ap.add_argument("--no-loso", action="store_true", help="solo entrenar y exportar (sin validar)")
    ap.add_argument("--nested-folds", type=int, default=3,
                    help="grupos de la validación interna para elegir umbrales (0 = no hacerla)")
    ap.add_argument("--version", default="candidata", help="nombre de la versión (v2, v3...)")
    ap.add_argument("--seeds", default="0",
                    help="semillas de la validación, p. ej. 0,1,2. Con varias, la compuerta mira la semilla mediana "
                         "(por falsas alarmas, luego sensibilidad) y exige que la mayoría pase; el modelo final se "
                         "entrena con esa semilla. Regla fija de antemano: no se elige la corrida con suerte.")
    args, _unknown = ap.parse_known_args(argv)  # ModelArts agrega parámetros propios
    hp = {**HP, "epochs": args.epochs}
    started = time.time()
    if not (args.state_machine / "state_machine.py").exists():
        args.state_machine = HERE  # en el paquete de ModelArts state_machine.py viaja al lado
    sys.path.insert(0, str(args.state_machine))
    import state_machine as SM

    args.train_url.mkdir(parents=True, exist_ok=True)
    parts = [windows_fallalld(args.data_url / "fallalld_neck_full_100hz.npz", SM)]
    if (args.data_url / "propio_100hz.npz").exists():
        parts.append(windows_propio(args.data_url / "propio_100hz.npz", SM))
    extra_w = None
    if (args.data_url / "ventanas_etiquetadas.npz").exists():
        e = np.load(args.data_url / "ventanas_etiquetadas.npz")
        extra_w = {"W": e["W"].astype(np.float32), "y": e["y"].astype(int), "g": e["g"]}
        print(f"+ {len(extra_w['W'])} ventanas propias etiquetadas (solo para el modelo final)")
    W = np.concatenate([p["W"] for p in parts])
    X = np.concatenate([p["X"] for p in parts])
    y = np.concatenate([p["y"] for p in parts])
    g = np.concatenate([p["g"] for p in parts])
    print(f"{len(W)} ventanas ({y.sum()} de caída): " + "; ".join(p["desc"] for p in parts))

    report = {"hyperparameters": hp}
    seeds = [int(x) for x in str(args.seeds).split(",") if x.strip() != ""] or [HP["seed"]]
    seed_runs = []
    if not args.no_loso:
        fa0 = parts[0]
        n00 = len(fa0["W"])
        base0 = baseline_report(HERE / "linea_base_v1.npz", fa0, y[:n00], fa0["t"])
        for sd in seeds:
            print(f"Validación dejando una persona afuera (red, semilla {sd}):")
            ps = loso(W, y, g, {**hp, "seed": sd})
            pm0 = U.trial_max_prob(ps[:n00], fa0["t"], fa0["n_trials"])
            c0 = {"pooled": U.evaluate(pm0, fa0["y_trial"], fa0["collar_trial"], *FIXED_THRESHOLDS),
                  "per_person": U.per_group(pm0, fa0["y_trial"], fa0["collar_trial"], fa0["g_trial"], FIXED_THRESHOLDS)}
            c0["pooled"]["detected"] = np.where(U.policy(pm0, fa0["collar_trial"], FIXED_THRESHOLDS[0]))[0].tolist()
            c0["prob_std"] = float(np.nanstd(ps[:n00]))
            g0 = evaluate_gate({**c0, "numpy_diff": 0.0, "numpy_flips": 0}, base0) if base0 is not None else {"pass": False}
            seed_runs.append({"seed": sd, "p": ps, "recall": c0["pooled"]["recall"], "fp": c0["pooled"]["fp"],
                              "pass": bool(g0.get("pass"))})
            print(f"  semilla {sd}: sensibilidad {c0['pooled']['recall']:.4f}, falsas alarmas {c0['pooled']['fp']}, "
                  f"compuerta {'pasa' if g0.get('pass') else 'no pasa'}")
        order = sorted(seed_runs, key=lambda r: (r["fp"], -r["recall"]))
        chosen = order[len(order) // 2]
        hp = {**hp, "seed": chosen["seed"]}
        p_cnn = chosen["p"]
        report["semillas"] = [{k: v for k, v in r.items() if k != "p"} for r in seed_runs]
        if len(seeds) > 1:
            print(f"Semilla mediana: {chosen['seed']} (la compuerta la evalúa a ella y pide mayoría)")
        try:
            from train_model import loso_prob
            p_gbm = loso_prob(X, y, g)
        except ImportError:
            p_gbm = None
            print("(sin scikit-learn: no se compara con los árboles)")
        np.savez_compressed(args.train_url / "loso_probs.npz", prob_cnn=p_cnn,
                            prob_gbm=p_gbm if p_gbm is not None else np.full(len(p_cnn), np.nan),
                            y=y, g=g, t=np.concatenate([p["t"] for p in parts]),
                            collar_trial=parts[0]["collar_trial"], y_trial=parts[0]["y_trial"])
        k0 = 0
        for k, part in enumerate(parts):
            sl = slice(k0, k0 + len(part["W"]))
            k0 += len(part["W"])
            name = "fallalld" if k == 0 else "propio"
            yt, tt, nt, ct = part["y_trial"], part["t"], part["n_trials"], part["collar_trial"]
            res = {"collar": metrics(yt, np.asarray(ct, int))}
            probs = {"cnn": p_cnn[sl]}
            if p_gbm is not None:
                probs["arboles"] = p_gbm[sl]
                probs["promedio"] = np.nanmean(np.stack([p_cnn[sl], p_gbm[sl]]), 0)
            for kname, pr in probs.items():
                res[kname] = metrics(yt, trial_predictions(pr, tt, nt))            # decide solo el modelo
                res[f"collar_o_{kname}"] = metrics(yt, policy_predictions(pr, tt, nt, ct))  # política del sistema
            report[name] = res
            print(f"  {part['desc']}:")
            for kname, m in res.items():
                print(f"    {kname:9s} recall {m['recall']:.1%}  precisión {m['precision']:.1%}  F1 {m['f1']:.3f}  "
                      f"(TP {m['tp']} FN {m['fn']} FP {m['fp']})")

    gate = {"pass": False, "checks": [{"regla": "validacion", "ok": False, "detalle": "no se validó"}]}
    if not args.no_loso:
        fa = parts[0]
        n0 = len(fa["W"])
        pm = U.trial_max_prob(p_cnn[:n0], fa["t"], fa["n_trials"])
        yt, ct, gt = fa["y_trial"], fa["collar_trial"], fa["g_trial"]
        cand = {"pooled": U.evaluate(pm, yt, ct, *FIXED_THRESHOLDS),
                "per_person": U.per_group(pm, yt, ct, gt, FIXED_THRESHOLDS)}
        cand["pooled"]["detected"] = np.where(U.policy(pm, ct, FIXED_THRESHOLDS[0]))[0].tolist()
        cand["prob_std"] = float(np.nanstd(p_cnn[:n0]))
        report["umbrales"] = {"fijos": list(FIXED_THRESHOLDS), "candidata_umbrales_fijos": cand}
        if args.nested_folds > 0:
            print(f"Validación anidada para elegir umbrales ({args.nested_folds} grupos internos):")
            th = nested_thresholds(W[:n0], y[:n0], g[:n0], fa, hp, args.nested_folds)
            report["umbrales"]["anidada"] = {
                "por_persona": {k: list(v) for k, v in th.items()},
                "resultado": U.pooled(pm, yt, ct, gt, th),
                "recomendados": [float(np.median([v[0] for v in th.values()])),
                                 float(np.median([v[1] for v in th.values()]))],
                "reglas": {"alerta": "max F1 por toma (grilla 0,30-0,90)",
                           "urgente": f"precisión >= {U.URGENT_PRECISION} solo IA, soporte >= {U.MIN_SOPORTE}"}}
        base = baseline_report(HERE / "linea_base_v1.npz", fa, y[:n0], fa["t"])
        report["linea_base_v1"] = base
    print("Entrenando con todo y exportando…")
    if extra_w is not None:
        W = np.concatenate([W, extra_w["W"]])
        y = np.concatenate([y, extra_w["y"]])
    net, mean, std = train(W, y, hp, verbose=True)
    spec = export(net, mean, std, args.train_url, {
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "training_data": "; ".join(p["desc"] for p in parts) + f"; {len(W)} ventanas",
        "framework": "MindSpore " + __import__("mindspore").__version__,
        "validation_loso": report.get("fallalld", {}).get("collar_o_cnn"),
        "hyperparameters": hp,
    })

    # La versión numpy tiene que dar lo mismo que MindSpore
    ms_prob = predict(net, mean, std, W[:300])
    np_model = CnnModel(args.train_url / "cnn.json")
    np_prob = np.array([np_model.predict_window(w, 150) for w in W[:300]])
    diff = float(np.abs(ms_prob - np_prob).max())
    flips = int(((ms_prob >= THRESHOLD) != (np_prob >= THRESHOLD)).sum())
    print(f"Exportado a {args.train_url} (cnn.json {len(json.dumps(spec)) // 1024} KB, cnn.mindir). "
          f"Diferencia máxima MindSpore vs numpy: {diff:.2e}")
    if not args.no_loso:
        if report.get("linea_base_v1") is not None:
            gate = evaluate_gate({**report["umbrales"]["candidata_umbrales_fijos"], "numpy_diff": diff,
                                  "numpy_flips": flips},  # incluye detected y prob_std
                                 report["linea_base_v1"])
            if len(seed_runs) > 1:
                n_ok = sum(r["pass"] for r in seed_runs)
                ok = n_ok * 2 > len(seed_runs)
                gate["checks"].append({"regla": "mayoria_semillas", "ok": ok, "detalle":
                    f"{n_ok} de {len(seed_runs)} semillas pasan (" + ", ".join(
                        f"s{r['seed']}: FP {r['fp']}, sens. {r['recall']:.4f}" for r in seed_runs) + ")"})
                gate["pass"] = bool(gate["pass"] and ok)
        else:
            gate = {"pass": False, "checks": [{"regla": "linea_base", "ok": False,
                                               "detalle": "sin línea base comparable"}]}
    data_files = sorted(p for p in args.data_url.iterdir() if p.suffix == ".npz")
    manifest = build_manifest(
        args.version, {"cnn.json": args.train_url / "cnn.json", "cnn.mindir": args.train_url / "cnn.mindir"},
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        framework="MindSpore " + __import__("mindspore").__version__,
        hyperparameters=hp, threshold=THRESHOLD, numpy_flips=flips,
        data={p.name: sha256_file(p) for p in data_files},
        data_desc="; ".join(pp["desc"] for pp in parts) + (f"; +{len(extra_w['W'])} ventanas propias etiquetadas"
                                                         if extra_w is not None else ""),
        code_sha256=code_hash(),
        validation=report.get("umbrales"), baseline=report.get("linea_base_v1", {}) and
        {k: v for k, v in report["linea_base_v1"]["pooled"].items() if k not in ("detected", "falls", "trial_person")},
        numpy_diff=diff, gate=gate,
        edge={"firmware_updated": False,
              "nota": "el collar sigue con v1 hasta regenerar edge_ai_weights.h y reflashear"},
        runtime_s=round(time.time() - started, 1),
        modelarts={k: v for k, v in os.environ.items() if k in ("MA_JOB_ID", "MA_TASK_NAME", "MA_NUM_HOSTS",
                                                                 "MA_CURRENT_IP", "MA_JOB_DIR")},
        status="candidata (no activa: promover a mano si la compuerta pasó)")
    (args.train_url / "report_cnn.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.train_url / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Compuerta: {'APROBADA' if gate['pass'] else 'NO aprobada'}")
    for ch in gate["checks"]:
        print(f"  [{'OK' if ch['ok'] else 'NO'}] {ch['regla']}: {ch['detalle']}")
    print(f"Duración total: {time.time() - started:.0f} s")
    if diff > 1e-4 or flips:
        sys.exit("la inferencia en numpy no coincide con MindSpore")


if __name__ == "__main__":
    main()

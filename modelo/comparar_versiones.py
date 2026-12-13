"""
¿La IA ajustada con nuestras tomas es mejor que la actual? Comparación de 3 versiones y veredicto.

Propuesta: "NiceCatch aprende a distinguir una caída de las cosas que se le parecen". Se graban
con el collar real actividades seguras que lo engañan (trampas), se reentrena la IA sumándolas
y se compara, con personas y sesiones que el modelo NO vio al entrenar:

  reglas        solo la máquina de estados del collar.
  ia_actual     política del sistema (collar o IA) con la IA de hoy, entrenada SOLO con FallAllD
                (los model.json / cnn.json desplegados; --actual reentrenar la vuelve a entrenar).
  ia_ajustada   la misma política con la IA reentrenada con FallAllD + las tomas propias (caídas y
                trampas) de los pliegues de entrenamiento. Nunca ve la persona/sesión evaluada.

Todo se cuenta por toma: una toma de caída es detectada si hubo alerta; cualquier otra toma
con alerta es una falsa alarma. Métricas por variante: caídas detectadas, recall, falsas
alarmas (total, por etiqueta y por origen: collar o IA), precisión y F1. También se informa
qué haría la IA sola (sin la regla "lo que confirma el collar avisa siempre"), solo como dato.

Cortes (--esquemas):
  persona   se deja afuera a cada persona (o grupos de personas con --folds K): todas sus
            sesiones quedan fuera del entrenamiento. Es el corte que exige el veredicto.
  sesion    se deja afuera cada sesión (persona + día): mide si aguanta otro día, otro montaje
            del collar. Las otras sesiones de la misma persona sí se usan para entrenar.
FallAllD se usa entero para entrenar en todos los pliegues: son otras personas.
La sesión la arma dataset/propio_to_nicecatch.py a partir de la hora del archivo (ver ahí).

Regla de activación (todas tienen que cumplirse, en cada corte evaluado):
  - al menos --min-personas personas (2) con caídas y no caídas en las tomas;
  - falsas alarmas de ia_ajustada <= las de ia_actual - --min-baja-fa (1);
  - recall de ia_ajustada >= recall de ia_actual - --max-perdida-recall puntos (2);
  - con --control-fallalld, el recall en FallAllD (dejando una persona afuera) tampoco puede
    bajar más de --max-perdida-recall puntos.
Si no se cumple, la IA ajustada NO se activa y sigue la actual.

Modelos (--modelo): arboles (siempre), red o promedio (necesitan MindSpore para reentrenar la
red). auto = promedio si MindSpore está instalado, si no arboles. La red en CPU es lenta:
--epochs baja las épocas (por defecto 30, como la desplegada).

Uso (desde modelo/):
  python comparar_versiones.py ../dataset/convertido/fallalld_neck_full_100hz.npz \\
      ../dataset/convertido/propio_100hz.npz [otro_propio.npz ...] --control-fallalld
Escribe results_comparacion.json y results_comparacion.md (--out cambia el nombre).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (HERE, ROOT / "nube", ROOT / "nube" / "entrenamiento", ROOT / "dataset"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import state_machine as SM  # noqa: E402
from propio_to_nicecatch import GROUPS, derive_sessions  # noqa: E402
from train_model import (PARAMS, THRESHOLD, policy_predictions, trial_predictions,  # noqa: E402
                         windows_fallalld, windows_propio)

VARIANTS = {"reglas": "Solo reglas (collar)",
            "ia_actual": "Collar o IA actual (solo FallAllD)",
            "ia_ajustada": "Collar o IA ajustada (+ tomas propias)"}
SOLO_IA = {"ia_actual_sola": "IA actual sola", "ia_ajustada_sola": "IA ajustada sola"}
SCHEMES = {"persona": "personas que el modelo no vio", "sesion": "sesiones que el modelo no vio"}
KINDS = ("auto", "arboles", "red", "promedio")
RULE_DEFAULTS = {"min_baja_fa": 1, "max_perdida_recall": 2.0, "min_personas": 2}


class LeakError(AssertionError):
    """Una persona o sesión de prueba quedó en el entrenamiento."""


# --- datos ---------------------------------------------------------------------------

def mindspore_available() -> bool:
    try:
        import mindspore  # noqa: F401
        return True
    except Exception:
        return False


def resolve_kind(kind: str) -> str:
    if kind == "auto":
        return "promedio" if mindspore_available() else "arboles"
    if kind in ("red", "promedio") and not mindspore_available():
        raise SystemExit(f"--modelo {kind} necesita MindSpore para reentrenar la red "
                         "(pip install mindspore); usá --modelo arboles")
    return kind


def load_propio(paths: list[Path], session_gap_h: float | None = None) -> dict:
    """Ventanas y tomas de uno o más .npz de tomas propias, todo junto."""
    X, W, y, t, collar, takes = [], [], [], [], [], []
    off = 0
    for p in paths:
        wp = windows_propio(Path(p), SM)
        X.append(wp["X"]); W.append(wp["W"]); y.append(wp["y"]); t.append(wp["t"] + off)
        collar.append(wp["collar_trial"]); takes += wp["takes"]
        off += wp["n_trials"]
    if not takes:
        raise SystemExit("las tomas propias están vacías")
    if session_gap_h is not None:   # recalcular las sesiones con otro corte
        for tk, ses in zip(takes, derive_sessions([tk["participant"] for tk in takes],
                                                  [tk.get("source_file", "") for tk in takes], session_gap_h)):
            tk["session"] = ses
    ids = [tk["take_id"] for tk in takes]
    dups = sorted({i for i in ids if ids.count(i) > 1})
    if dups:
        print(f"aviso: tomas repetidas entre archivos: {', '.join(dups[:10])}", file=sys.stderr)
    return {"X": np.concatenate(X), "W": np.concatenate(W), "y": np.concatenate(y), "t": np.concatenate(t),
            "collar_trial": np.concatenate(collar).astype(int), "takes": takes, "n_trials": len(takes)}


def take_table(takes: list[dict]) -> dict:
    return {
        "take_id": np.array([tk["take_id"] for tk in takes]),
        "participant": np.array([str(tk["participant"]) for tk in takes]),
        "session": np.array([f"{tk['participant']}|{tk.get('session') or tk['participant']}" for tk in takes]),
        "label": np.array([tk["label"] for tk in takes]),
        "group": np.array([tk["group"] for tk in takes]),
        "is_fall": np.array([int(tk["is_fall"]) for tk in takes]),
        "fw_confirmed": np.array([int(tk.get("firmware_confirmed", 0)) for tk in takes]),
        "fw_latched": np.array([int(tk.get("firmware_latched", 0)) for tk in takes]),
        "fw_events": np.array([len(json.loads(tk.get("firmware_events") or "[]")) for tk in takes]),
    }


def rules_predictions(meta: dict, collar_python: np.ndarray, source: str = "auto") -> tuple[np.ndarray, dict]:
    """Qué hizo el collar en cada toma. firmware: el evento fall_confirmed grabado (en las tomas
    en las que el collar arrancó trabado se usa la copia en Python); python: la copia en Python."""
    py = np.asarray(collar_python, int)
    if source == "auto":
        source = "firmware" if meta["fw_events"].sum() > 0 else "python"
    if source == "python":
        pred = py.copy()
    else:
        pred = np.where(meta["fw_latched"] == 1, py, meta["fw_confirmed"]).astype(int)
    usable = meta["fw_latched"] == 0
    info = {"source": source, "python_vs_firmware_agree": int((py == meta["fw_confirmed"])[usable].sum()),
            "python_vs_firmware_total": int(usable.sum()), "latched_takes": int((~usable).sum())}
    return pred, info


# --- cortes ----------------------------------------------------------------------------

def make_folds(keys: np.ndarray, k: int = 0) -> list[list[str]]:
    """Pliegues de prueba: listas de grupos (personas o sesiones). k <= 0: uno por grupo.
    Si k > 0, grupos repartidos por tamaño en k pliegues parecidos (como GroupKFold)."""
    uniq, counts = np.unique(np.asarray(keys), return_counts=True)
    if k <= 0 or k >= len(uniq):
        return [[str(u)] for u in uniq]
    folds = [[] for _ in range(k)]
    size = [0] * k
    for i in sorted(range(len(uniq)), key=lambda i: (-counts[i], str(uniq[i]))):
        j = int(np.argmin(size))
        folds[j].append(str(uniq[i]))
        size[j] += int(counts[i])
    return [sorted(f) for f in folds if f]


def check_no_leak(meta: dict, train_idx: np.ndarray, test_idx: np.ndarray, scheme: str) -> None:
    """Corta si alguna persona (corte persona) o sesión (los dos cortes) de prueba está en el entrenamiento."""
    if len(np.intersect1d(train_idx, test_idx)):
        raise LeakError("hay tomas en entrenamiento y prueba a la vez")
    ses = set(meta["session"][train_idx].tolist()) & set(meta["session"][test_idx].tolist())
    if ses:
        raise LeakError(f"sesiones de prueba en el entrenamiento: {sorted(ses)}")
    if scheme == "persona":
        per = set(meta["participant"][train_idx].tolist()) & set(meta["participant"][test_idx].tolist())
        if per:
            raise LeakError(f"personas de prueba en el entrenamiento: {sorted(per)}")


# --- modelos ---------------------------------------------------------------------------

def fit_predict(kind: str, Xtr, Wtr, ytr, Xte, Wte, hp: dict) -> np.ndarray:
    """Entrena con (Xtr|Wtr, ytr) y devuelve la probabilidad de las ventanas de prueba.
    Mismos hiperparámetros que train_model.py (árboles) y train_cnn_mindspore.py (red)."""
    if len(Xte) == 0:
        return np.zeros(0)
    probs = []
    if kind in ("arboles", "promedio"):
        from sklearn.ensemble import HistGradientBoostingClassifier
        probs.append(HistGradientBoostingClassifier(**PARAMS).fit(Xtr, ytr).predict_proba(Xte)[:, 1])
    if kind in ("red", "promedio"):
        from train_cnn_mindspore import predict, train
        net, mean, std = train(np.asarray(Wtr, np.float32), np.asarray(ytr), hp)
        probs.append(predict(net, mean, std, np.asarray(Wte, np.float32)))
    return np.mean(probs, 0)


def deployed_probs(kind: str, X: np.ndarray, W: np.ndarray) -> tuple[np.ndarray | None, str]:
    """Probabilidades de los modelos desplegados (nicecatch/model.json y cnn.json).
    Devuelve (None, motivo) si no sirven como "IA actual" (faltan o ya vieron tomas propias)."""
    from nicecatch.cnn import DEFAULT_CNN, CnnModel
    from nicecatch.predictor import DEFAULT_MODEL, FallModel

    paths = {"arboles": [DEFAULT_MODEL], "red": [DEFAULT_CNN], "promedio": [DEFAULT_MODEL, DEFAULT_CNN]}[kind]
    for p in paths:
        if not p.exists():
            return None, f"falta {p.name}"
        td = json.loads(p.read_text(encoding="utf-8")).get("training_data", "")
        if "propia" in td.lower():
            return None, f"{p.name} ya se entrenó con tomas propias ({td})"
    probs = []
    if kind in ("arboles", "promedio"):
        fm = FallModel()
        probs.append(np.array([fm.predict_proba_features(x) for x in X]))
    if kind in ("red", "promedio"):
        cm = CnnModel()
        probs.append(np.array([cm.predict_window(w, 150) for w in W]))
    prob = np.mean(probs, 0) if len(X) else np.zeros(0)
    return prob, "modelos desplegados (" + ", ".join(p.name for p in paths) + ", entrenados solo con FallAllD)"


def repeat_rows(a: np.ndarray, n: int) -> np.ndarray:
    return np.concatenate([a] * max(1, n)) if len(a) else a


# --- métricas --------------------------------------------------------------------------

def compare_metrics(y, pred, label, group, participant, collar=None) -> dict:
    """Métricas por toma. collar (opcional): qué tomas ya avisaba el collar, para separar el
    origen de las falsas alarmas (las de la IA son las que el collar no había dado)."""
    y, pred = np.asarray(y, int), np.asarray(pred, int)
    label, group, participant = map(np.asarray, (label, group, participant))
    tp = int(((pred == 1) & (y == 1)).sum()); fn = int(((pred == 0) & (y == 1)).sum())
    fp = int(((pred == 1) & (y == 0)).sum()); tn = int(((pred == 0) & (y == 0)).sum())
    rec = tp / (tp + fn) if tp + fn else None
    prec = tp / (tp + fp) if tp + fp else None
    f1 = (2 * prec * rec / (prec + rec) if prec and rec else 0.0) if rec is not None and prec is not None else None
    nf = y == 0
    m = {"falls_detected": tp, "falls_total": tp + fn, "recall": rec,
         "false_alarms": fp, "non_falls_total": fp + tn, "false_alarm_rate": fp / (fp + tn) if fp + tn else None,
         "precision": prec, "f1": f1, "tp": tp, "fn": fn, "fp": fp, "tn": tn,
         "false_alarms_by_label": {lab: {"alarms": int(pred[nf & (label == lab)].sum()),
                                         "takes": int((nf & (label == lab)).sum())}
                                   for lab in sorted(set(label[nf].tolist()))},
         "false_alarms_by_group": {g: {"alarms": int(pred[nf & (group == g)].sum()),
                                       "takes": int((nf & (group == g)).sum())}
                                   for g in sorted(set(group[nf].tolist()))},
         "recall_by_participant": {p: (float(pred[(participant == p) & (y == 1)].mean())
                                       if ((participant == p) & (y == 1)).any() else None)
                                   for p in sorted(set(participant.tolist()))}}
    if collar is not None:
        c = np.asarray(collar, int)
        m["false_alarms_from_collar"] = int(((pred == 1) & nf & (c == 1)).sum())
        m["false_alarms_from_ai"] = int(((pred == 1) & nf & (c == 0)).sum())
    return m


def paired_changes(y, p_before, p_after) -> dict:
    """Toma por toma, qué cambia de la IA actual a la ajustada."""
    y, a, b = (np.asarray(v, int) for v in (y, p_before, p_after))
    return {"false_alarms_removed": int(((y == 0) & (a == 1) & (b == 0)).sum()),
            "false_alarms_added": int(((y == 0) & (a == 0) & (b == 1)).sum()),
            "falls_lost": int(((y == 1) & (a == 1) & (b == 0)).sum()),
            "falls_gained": int(((y == 1) & (a == 0) & (b == 1)).sum())}


def verdict(schemes: dict, rule: dict, n_people: int, control: dict | None = None) -> dict:
    """Regla de activación. schemes: {corte: {"ia_actual": métricas, "ia_ajustada": métricas}}.
    rule: min_baja_fa (alarmas), max_perdida_recall (puntos), min_personas."""
    checks = []

    def add(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    add("personas", n_people >= rule["min_personas"], f"{n_people} personas (mínimo {rule['min_personas']})")
    if "persona" not in schemes:
        add("corte por persona", False, "falta evaluar con personas que el modelo no vio")
    tol = rule["max_perdida_recall"] / 100
    for name, s in schemes.items():
        cur, adj = s["ia_actual"], s["ia_ajustada"]
        if not cur["falls_total"] or not cur["non_falls_total"]:
            add(f"{name}: datos", False, "faltan tomas de caída o de no caída")
            continue
        add(f"{name}: falsas alarmas", adj["false_alarms"] <= cur["false_alarms"] - rule["min_baja_fa"],
            f"{cur['false_alarms']} -> {adj['false_alarms']} (tienen que bajar al menos {rule['min_baja_fa']})")
        add(f"{name}: recall", adj["recall"] >= cur["recall"] - tol - 1e-9,
            f"{cur['recall']:.1%} -> {adj['recall']:.1%} (puede bajar hasta {rule['max_perdida_recall']:g} puntos)")
    if control is not None:
        cur, adj = control["ia_actual"], control["ia_ajustada"]
        add("FallAllD: recall", adj["recall"] >= cur["recall"] - tol - 1e-9,
            f"{cur['recall']:.1%} -> {adj['recall']:.1%} (puede bajar hasta {rule['max_perdida_recall']:g} puntos)")
    ok = all(c["ok"] for c in checks)
    failed = [c["check"] for c in checks if not c["ok"]]
    return {"activate": ok, "rule": rule, "checks": checks,
            "summary": ("ACTIVAR la IA ajustada" if ok else
                        "NO ACTIVAR: sigue la IA actual (no cumple: " + ", ".join(failed) + ")")}


# --- evaluación ------------------------------------------------------------------------

def evaluate_scheme(scheme, meta, own, wf, kind, hp, k, repeat) -> tuple[np.ndarray, list[dict]]:
    """Probabilidad fuera de muestra de la IA ajustada para cada ventana propia."""
    keys = meta["participant"] if scheme == "persona" else meta["session"]
    prob = np.full(len(own["X"]), np.nan)
    log = []
    for fold in make_folds(keys, k):
        test_t = np.where(np.isin(keys, fold))[0]
        train_t = np.where(~np.isin(keys, fold))[0]
        check_no_leak(meta, train_t, test_t, scheme)
        w_tr, w_te = np.isin(own["t"], train_t), np.isin(own["t"], test_t)
        Xtr = np.concatenate([wf["X"], repeat_rows(own["X"][w_tr], repeat)])
        Wtr = np.concatenate([wf["W"], repeat_rows(own["W"][w_tr], repeat)])
        ytr = np.concatenate([wf["y"], repeat_rows(own["y"][w_tr], repeat)])
        t0 = time.time()
        prob[w_te] = fit_predict(kind, Xtr, Wtr, ytr, own["X"][w_te], own["W"][w_te], hp)
        log.append({"test_groups": fold, "test_takes": len(test_t), "test_windows": int(w_te.sum()),
                    "train_own_takes": len(train_t), "train_own_windows": int(w_tr.sum()),
                    "train_participants": sorted(set(meta["participant"][train_t].tolist())),
                    "train_sessions": sorted(set(meta["session"][train_t].tolist())),
                    "test_participants": sorted(set(meta["participant"][test_t].tolist())),
                    "test_sessions": sorted(set(meta["session"][test_t].tolist())),
                    "seconds": round(time.time() - t0, 1)})
        print(f"  [{scheme}] {', '.join(fold)}: {len(test_t)} tomas de prueba, "
              f"{int(w_tr.sum())} ventanas propias para entrenar ({time.time() - t0:.0f} s)")
    return np.nan_to_num(prob, nan=0.0), log


def fallalld_control(wf, own, kind, hp, repeat, thr) -> dict:
    """Recall en FallAllD dejando una persona afuera: solo FallAllD vs FallAllD + todas las tomas
    propias. Las caídas propias son pocas; esto controla que no se pierdan caídas de FallAllD."""
    p_cur, p_adj = np.zeros(len(wf["X"])), np.zeros(len(wf["X"]))
    for grp in sorted(set(wf["g"].tolist())):
        te = wf["g"] == grp
        tr = ~te
        p_cur[te] = fit_predict(kind, wf["X"][tr], wf["W"][tr], wf["y"][tr], wf["X"][te], wf["W"][te], hp)
        p_adj[te] = fit_predict(kind, np.concatenate([wf["X"][tr], repeat_rows(own["X"], repeat)]),
                                np.concatenate([wf["W"][tr], repeat_rows(own["W"], repeat)]),
                                np.concatenate([wf["y"][tr], repeat_rows(own["y"], repeat)]),
                                wf["X"][te], wf["W"][te], hp)
        print(f"  [control FallAllD] {grp}")
    yt, ct = wf["y_trial"], wf["collar_trial"]
    lab = np.where(yt == 1, "caida", "cotidiana")
    subj = np.array(["fallalld"] * wf["n_trials"])
    out = {"reglas": compare_metrics(yt, ct, lab, lab, subj)}
    for name, p in (("ia_actual", p_cur), ("ia_ajustada", p_adj)):
        out[name] = compare_metrics(yt, policy_predictions(p, wf["t"], wf["n_trials"], ct, thr), lab, lab, subj, ct)
    for m in out.values():
        m.pop("false_alarms_by_label"); m.pop("recall_by_participant")
    return out


def run(args) -> dict:
    kind = resolve_kind(args.modelo)
    hp = None
    if kind in ("red", "promedio"):
        from train_cnn_mindspore import HP
        hp = {**HP, "epochs": args.epochs}
    rule = {"min_baja_fa": args.min_baja_fa, "max_perdida_recall": args.max_perdida_recall,
            "min_personas": args.min_personas}
    thr = args.umbral

    print(f"Modelo: {kind}" + (f" (red: {hp['epochs']} épocas)" if hp else "") + ". Armando ventanas…")
    wf = windows_fallalld(args.fallalld, SM)
    own = load_propio(args.propio, args.session_gap_h)
    meta = take_table(own["takes"])
    n = own["n_trials"]
    y = meta["is_fall"]
    rules, rules_info = rules_predictions(meta, own["collar_trial"], args.reglas)

    notes = []
    prob_cur, why = (None, "pedido --actual reentrenar")
    if args.actual == "desplegado":
        prob_cur, why = deployed_probs(kind, own["X"], own["W"])
    if prob_cur is None:
        if args.actual == "desplegado":
            notes.append(f"La IA actual se reentrenó con FallAllD porque {why}.")
        prob_cur = fit_predict(kind, wf["X"], wf["W"], wf["y"], own["X"], own["W"], hp)
        why = "reentrenada con FallAllD completo (mismo código y parámetros que la ajustada)"
    if kind != "promedio":
        notes.append(f"Se compara con {kind}; el sistema desplegado usa el promedio de árboles y red.")

    people = sorted(set(meta["participant"].tolist()))
    sessions = sorted(set(meta["session"].tolist()))
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "config": {"model": kind, "threshold": thr, "current_ai": why, "rules_source": rules_info,
                   "cnn_hyperparameters": hp, "folds": args.folds, "repeat_own": args.repetir_propio,
                   "fallalld": str(args.fallalld), "propio": [str(p) for p in args.propio]},
        "data": {"takes": n, "participants": people, "sessions": [s.split("|", 1)[1] for s in sessions],
                 "falls": int(y.sum()), "non_falls": int((1 - y).sum()), "own_windows": int(len(own["X"])),
                 "fallalld_windows": int(len(wf["X"])),
                 "takes_by_label": {lab: int((meta["label"] == lab).sum()) for lab in sorted(set(meta["label"]))}},
        "schemes": {}, "notes": notes,
    }
    cur_pred = policy_predictions(prob_cur, own["t"], n, rules, thr)
    cur_solo = trial_predictions(prob_cur, own["t"], n, thr)
    args_m = (meta["label"], meta["group"], meta["participant"])
    for scheme in args.esquemas:
        keys = meta["participant"] if scheme == "persona" else meta["session"]
        if len(set(keys.tolist())) < 2:
            notes.append(f"Corte '{scheme}' salteado: hace falta más de un grupo.")
            continue
        print(f"Corte por {scheme}:")
        prob_adj, log = evaluate_scheme(scheme, meta, own, wf, kind, hp, args.folds, args.repetir_propio)
        adj_pred = policy_predictions(prob_adj, own["t"], n, rules, thr)
        variants = {"reglas": compare_metrics(y, rules, *args_m, rules),
                    "ia_actual": compare_metrics(y, cur_pred, *args_m, rules),
                    "ia_ajustada": compare_metrics(y, adj_pred, *args_m, rules),
                    "ia_actual_sola": compare_metrics(y, cur_solo, *args_m),
                    "ia_ajustada_sola": compare_metrics(y, trial_predictions(prob_adj, own["t"], n, thr), *args_m)}
        report["schemes"][scheme] = {"description": SCHEMES[scheme], "folds": log, "variants": variants,
                                     "paired": paired_changes(y, cur_pred, adj_pred),
                                     "evaluated_takes": int(sum(f["test_takes"] for f in log))}
    control = None
    if args.control_fallalld:
        print("Control en FallAllD (una persona afuera por vez):")
        control = fallalld_control(wf, own, kind, hp, args.repetir_propio, thr)
        report["control_fallalld"] = control
    report["verdict"] = verdict({k: v["variants"] for k, v in report["schemes"].items()}, rule, len(people), control)
    return report


# --- salida ----------------------------------------------------------------------------

def pct(x):
    return "—" if x is None else f"{x * 100:.1f} %".replace(".", ",")


def dec(x):
    return "—" if x is None else f"{x:.3f}".replace(".", ",")


def to_markdown(r: dict) -> str:
    d, c = r["data"], r["config"]
    L = ["# IA actual vs IA ajustada con tomas propias", "",
         f"{d['takes']} tomas de {len(d['participants'])} personas en {len(d['sessions'])} sesiones "
         f"({d['falls']} caídas, {d['non_falls']} actividades y trampas). Modelo: {c['model']}, umbral "
         f"{str(c['threshold']).replace('.', ',')}. IA actual: {c['current_ai']}. Reglas: "
         f"{'evento fall_confirmed del collar' if c['rules_source']['source'] == 'firmware' else 'copia en Python de la máquina'}.",
         ""]
    order = [lab for g in GROUPS.values() for lab in g]
    for scheme, s in r["schemes"].items():
        v = s["variants"]
        L += [f"## Evaluado con {s['description']} ({len(s['folds'])} pliegues)", "",
              "| Variante | Caídas detectadas | Recall | Falsas alarmas | (del collar / de la IA) | Precisión | F1 |",
              "|---|---|---|---|---|---|---|"]
        for key, name in VARIANTS.items():
            m = v[key]
            L.append(f"| {name} | {m['falls_detected']} de {m['falls_total']} | {pct(m['recall'])} | "
                     f"{m['false_alarms']} de {m['non_falls_total']} | {m.get('false_alarms_from_collar', '—')} / "
                     f"{m.get('false_alarms_from_ai', '—')} | {pct(m['precision'])} | {dec(m['f1'])} |")
        labs = list(v["reglas"]["false_alarms_by_label"])
        labs = [lab for lab in order if lab in labs] + [lab for lab in labs if lab not in order]
        L += ["", "Falsas alarmas por tipo de actividad o trampa:", "",
              "| Etiqueta | Tomas | " + " | ".join(VARIANTS.values()) + " |", "|---|---|---|---|---|"]
        for lab in labs:
            L.append(f"| {lab} | {v['reglas']['false_alarms_by_label'][lab]['takes']} | "
                     + " | ".join(str(v[k]['false_alarms_by_label'][lab]['alarms']) for k in VARIANTS) + " |")
        p = s["paired"]
        L += ["", f"De la IA actual a la ajustada: {p['false_alarms_removed']} falsas alarmas menos, "
                  f"{p['false_alarms_added']} nuevas; {p['falls_gained']} caídas ganadas, {p['falls_lost']} perdidas.",
              f"Solo como dato, si decidiera la IA sola: actual {v['ia_actual_sola']['falls_detected']} caídas y "
              f"{v['ia_actual_sola']['false_alarms']} falsas alarmas; ajustada {v['ia_ajustada_sola']['falls_detected']} "
              f"y {v['ia_ajustada_sola']['false_alarms']}.", ""]
    if "control_fallalld" in r:
        L += ["## Control en FallAllD (una persona afuera por vez)", "",
              "| Variante | Caídas detectadas | Recall | Falsas alarmas | Precisión | F1 |", "|---|---|---|---|---|---|"]
        for key, name in VARIANTS.items():
            m = r["control_fallalld"][key]
            L.append(f"| {name} | {m['falls_detected']} de {m['falls_total']} | {pct(m['recall'])} | "
                     f"{m['false_alarms']} de {m['non_falls_total']} | {pct(m['precision'])} | {dec(m['f1'])} |")
        L.append("")
    vd = r["verdict"]
    L += ["## Veredicto", "", f"**{vd['summary']}**", "",
          f"Regla: las falsas alarmas tienen que bajar al menos {vd['rule']['min_baja_fa']} y el recall no puede bajar "
          f"más de {vd['rule']['max_perdida_recall']:g} puntos, en cada corte; al menos {vd['rule']['min_personas']} personas.",
          ""] + [f"- {'OK' if ch['ok'] else 'NO'} {ch['check']}: {ch['detail']}" for ch in vd["checks"]]
    L += ["", "Notas:",
          "- Lo que confirma el collar avisa siempre: la IA ajustada solo puede sacar falsas alarmas que agrega "
          "la IA, no las del collar (columna \"del collar\"). Para esas hay que cambiar la regla o el firmware.",
          "- Con pocas tomas, una toma mueve varios puntos: mirar los conteos, no solo los porcentajes."]
    L += [f"- {n}" for n in r["notes"]]
    return "\n".join(L) + "\n"


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("fallalld", type=Path, help="npz de FallAllD (fallalld_neck_full_100hz.npz)")
    ap.add_argument("propio", type=Path, nargs="+", help="uno o más npz de tomas propias (propio_to_nicecatch.py)")
    ap.add_argument("--modelo", choices=KINDS, default="auto")
    ap.add_argument("--actual", choices=("desplegado", "reentrenar"), default="desplegado",
                    help="IA actual: los modelos desplegados o reentrenados con FallAllD (por defecto desplegado)")
    ap.add_argument("--esquemas", type=lambda s: [x.strip() for x in s.split(",") if x.strip()],
                    default=["persona", "sesion"], help="cortes: persona,sesion (por defecto los dos)")
    ap.add_argument("--folds", type=int, default=0, help="K pliegues agrupados (0: uno por persona o sesión)")
    ap.add_argument("--epochs", type=int, default=30, help="épocas de la red (por defecto 30)")
    ap.add_argument("--repetir-propio", type=int, default=1,
                    help="repetir las ventanas propias de entrenamiento N veces (más peso frente a FallAllD)")
    ap.add_argument("--umbral", type=float, default=THRESHOLD)
    ap.add_argument("--reglas", choices=("auto", "firmware", "python"), default="auto",
                    help="qué hizo el collar: evento grabado (firmware) o copia en Python; auto: firmware si hay eventos")
    ap.add_argument("--session-gap-h", type=float, default=None,
                    help="recalcular sesiones: horas sin tomas que abren una sesión nueva")
    ap.add_argument("--min-baja-fa", type=int, default=RULE_DEFAULTS["min_baja_fa"],
                    help="cuántas falsas alarmas tiene que sacar como mínimo (por defecto 1)")
    ap.add_argument("--max-perdida-recall", type=float, default=RULE_DEFAULTS["max_perdida_recall"],
                    help="cuántos puntos de recall puede perder como máximo (por defecto 2)")
    ap.add_argument("--min-personas", type=int, default=RULE_DEFAULTS["min_personas"])
    ap.add_argument("--control-fallalld", action="store_true",
                    help="además, recall en FallAllD dejando una persona afuera (con la red, es lento)")
    ap.add_argument("--out", type=Path, default=Path("results_comparacion"))
    args = ap.parse_args(argv)
    bad = [s for s in args.esquemas if s not in SCHEMES]
    if bad or not args.esquemas:
        ap.error(f"--esquemas: usar persona y/o sesion, no {bad}")
    return args


def main(argv=None):
    args = parse_args(argv)
    r = run(args)
    md = to_markdown(r)
    args.out.with_suffix(".json").write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8")
    args.out.with_suffix(".md").write_text(md, encoding="utf-8")
    print(md)
    print(f"Guardado {args.out.with_suffix('.json')} y {args.out.with_suffix('.md')}")
    return r


if __name__ == "__main__":
    main()

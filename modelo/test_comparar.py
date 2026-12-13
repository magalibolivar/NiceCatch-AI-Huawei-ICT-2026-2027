"""
Pruebas de modelo/comparar_versiones.py con tomas propias SINTÉTICAS (sin grabaciones reales).

Arma CSV como los del grabador (igual que test_propio.py): 4 "personas" con 2 sesiones cada una
(días distintos), con caídas y actividades sacadas de FallAllD (personas que NO están en el
FallAllD de entrenamiento de la prueba) y trampas inventadas ("collar_apoyado": el collar se cae
sobre una mesa y queda quieto, que engaña a la máquina de estados). Verifica:

  1. el conversor arma las sesiones a partir de la hora del archivo (y un .npz viejo también);
  2. los pliegues: cada toma se prueba una sola vez y nunca hay una persona (corte persona) o
     sesión (los dos cortes) de prueba en el entrenamiento; check_no_leak corta si la hay;
  3. las métricas en un caso chico hecho a mano;
  4. la regla de activación (con los umbrales por defecto y cambiados);
  5. la comparación completa con árboles, y con la red si MindSpore está instalado (pocas épocas).

Uso: python modelo/test_comparar.py [npz de FallAllD]     (unos minutos en CPU)
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import comparar_versiones as C  # noqa: E402
import propio_to_nicecatch as P  # noqa: E402
import state_machine as SM  # noqa: E402
from test_propio import make_csv  # noqa: E402
from train_model import pad_warmup  # noqa: E402

results = {}
TRAIN_SUBJECTS = (1, 2, 3)                                  # FallAllD de entrenamiento (reducido, para que sea rápido)
OWN_SUBJECTS = {"P01": 12, "P02": 13, "P03": 14, "P04": 15}   # "personas propias": otras personas de FallAllD
SESSIONS = {"20261201-100000": "20261201-1000", "20261203-153000": "20261203-1530"}
FALLS = ["caida_adelante", "caida_atras", "caida_lateral"]
ADLS = ["sentarse_brusco", "agacharse", "tirarse_sillon"]


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


def collar_on_table(rng) -> np.ndarray:
    """Collar en la mano, se cae sobre una mesa (caída libre + golpe + gira) y queda quieto de costado."""
    n_hand, n_ff, n_rest = 300, 18, 500
    hand = np.tile([0, 0, 1.0, 0, 0, 0], (n_hand, 1)) + rng.normal(0, [0.04, 0.04, 0.04, 6, 6, 6], (n_hand, 6))
    ff = np.tile([0.05, 0.05, 0.1, 260, 40, 0], (n_ff, 1)) + rng.normal(0, [0.02, 0.02, 0.02, 10, 10, 10], (n_ff, 6))
    hit = np.array([[2.8, 0.6, 1.5, 300, 50, 20], [1.9, 0.3, 0.8, 120, 20, 5]])
    rest = np.tile([1.0, 0, 0.05, 0, 0, 0], (n_rest, 1)) + rng.normal(0, [0.01, 0.01, 0.01, 0.5, 0.5, 0.5], (n_rest, 6))
    sig = np.concatenate([hand, ff, hit, rest])
    return np.concatenate([np.round(sig[:, :3], 2), np.round(sig[:, 3:], 1)], 1)


def build_own_takes(fallalld_npz: Path, folder: Path, rng) -> dict:
    d = np.load(fallalld_npz)
    sig_all, subj, act = d["sig"].copy(), d["subject"], d["activity"]
    sig_all[:, :, 3:] = np.clip(sig_all[:, :, 3:], -500, 500)
    truth = {}
    for code, s_id in OWN_SUBJECTS.items():
        idx = np.where(subj == s_id)[0]
        falls = [i for i in idx if 101 <= act[i] <= 135]
        adls = [i for i in idx if act[i] < 101]
        k = 0
        for si, (stamp, ses) in enumerate(SESSIONS.items()):
            items = [(FALLS[j], falls[si * 3 + j]) for j in range(3)] + \
                    [(ADLS[j], adls[si * 3 + j]) for j in range(3)] + [("collar_apoyado", None)] * 2
            for j, (label, i) in enumerate(items):
                k += 1
                take_id = f"{code}-{label}-{k:03d}"
                if i is None:
                    sig = collar_on_table(rng)
                else:
                    seg = sig_all[i, 400:1600]
                    sig = np.concatenate([np.round(seg[:, :3].astype(np.float64), 2),
                                          np.round(seg[:, 3:].astype(np.float64), 1)], 1)
                conf = SM.run(pad_warmup(sig.astype(np.float32))[0], 100, stop_on_confirm=True).confirmed
                text, _ = make_csv(take_id, code, label, sig, rng, fw_confirm=600 if conf else None)
                minute = int(stamp[11:13]) + j   # una toma por minuto dentro de la sesión
                file_stamp = stamp[:11] + f"{minute:02d}" + stamp[13:]
                sub = folder / code
                sub.mkdir(exist_ok=True)
                (sub / f"{take_id}_{file_stamp}.csv").write_text(text, encoding="utf-8")
                truth[take_id] = {"session": f"{code}-{ses}", "is_fall": label.startswith("caida_"), "fw": conf}
    return truth


def unit_checks():
    # sesiones
    files = ["a/P01-x-001_20261201-100000.csv", "a/P01-x-002_20261201-115900.csv",   # 1 h 59 después: misma
             "a/P01-x-003_20261201-160000.csv",                                       # 4 h después: otra
             "a/P02-x-001_20261201-100000.csv", "tomas.zip:dia3/P02-x-002.csv", "P03/raro.csv"]
    parts = ["P01", "P01", "P01", "P02", "P02", "P03"]
    got = P.derive_sessions(parts, files)
    exp = ["P01-20261201-1000", "P01-20261201-1000", "P01-20261201-1600", "P02-20261201-1000",
           "P02-tomas_dia3", "P03-P03"]
    check("sesiones: por hora del archivo, corte a las 3 h, sin hora usa la carpeta", got == exp, str(got))
    check("sesiones: --session-gap-h cambia el corte",
          P.derive_sessions(parts[:3], files[:3], gap_h=5)[2] == "P01-20261201-1000")

    # pliegues y fugas
    part = np.repeat(["P1", "P2", "P3", "P4"], 6)
    ses = np.array([f"{p}|{'d1' if i % 6 < 3 else 'd2'}" for i, p in enumerate(part)])
    meta = {"participant": part, "session": ses}
    ok = True
    for scheme, keys in (("persona", part), ("sesion", ses)):
        for k in (0, 2, 3):
            folds = C.make_folds(keys, k)
            tested = np.concatenate([np.where(np.isin(keys, f))[0] for f in folds])
            ok &= sorted(tested.tolist()) == list(range(len(part)))          # cada toma, una sola vez
            for f in folds:
                te, tr = np.where(np.isin(keys, f))[0], np.where(~np.isin(keys, f))[0]
                C.check_no_leak(meta, tr, te, scheme)
    check("pliegues: cada toma se prueba una vez (uno por grupo y K agrupados)", ok)
    check("pliegues: K=2 reparte 4 personas en 2 pliegues de 2", [len(f) for f in C.make_folds(part, 2)] == [2, 2])
    bad = 0
    for tr, te, scheme in ((np.arange(3, 24), np.arange(0, 3), "persona"),   # P1 d2 en entrenamiento
                           (np.arange(2, 24), np.arange(0, 3), "sesion"),    # la sesión P1|d1 en los dos lados
                           (np.arange(0, 24), np.arange(0, 3), "sesion")):   # la misma toma en los dos lados
        try:
            C.check_no_leak(meta, tr, te, scheme)
        except C.LeakError:
            bad += 1
    check("fugas: check_no_leak corta si una persona o sesión de prueba está en el entrenamiento", bad == 3)
    check("fugas: en el corte por sesión, otra sesión de la misma persona sí se usa",
          C.check_no_leak(meta, np.arange(3, 24), np.arange(0, 3), "sesion") is None)

    # métricas a mano: 4 caídas (3 detectadas), 6 no caídas (2 falsas alarmas, 1 de la IA)
    y = np.array([1, 1, 1, 1, 0, 0, 0, 0, 0, 0])
    pred = np.array([1, 1, 1, 0, 1, 1, 0, 0, 0, 0])
    collar = np.array([1, 0, 0, 0, 1, 0, 0, 0, 0, 0])
    lab = np.array(["caida_adelante"] * 4 + ["collar_apoyado", "sentarse_brusco", "collar_apoyado",
                                             "sentarse_brusco", "caminar", "caminar"])
    grp = np.array([P.group_of(x) for x in lab])
    per = np.array(["A", "A", "B", "B", "A", "A", "B", "B", "A", "B"])
    m = C.compare_metrics(y, pred, lab, grp, per, collar)
    ok = (m["falls_detected"], m["falls_total"], m["false_alarms"], m["non_falls_total"]) == (3, 4, 2, 6) \
        and abs(m["recall"] - 0.75) < 1e-12 and abs(m["precision"] - 0.6) < 1e-12 \
        and abs(m["f1"] - 2 * 0.6 * 0.75 / 1.35) < 1e-12 and abs(m["false_alarm_rate"] - 2 / 6) < 1e-12 \
        and m["false_alarms_by_label"] == {"caminar": {"alarms": 0, "takes": 2},
                                           "collar_apoyado": {"alarms": 1, "takes": 2},
                                           "sentarse_brusco": {"alarms": 1, "takes": 2}} \
        and m["false_alarms_by_group"]["trampa"] == {"alarms": 1, "takes": 2} \
        and (m["false_alarms_from_collar"], m["false_alarms_from_ai"]) == (1, 1) \
        and m["recall_by_participant"] == {"A": 1.0, "B": 0.5}
    check("métricas: caso chico hecho a mano", ok, json.dumps({k: m[k] for k in ("recall", "precision", "f1")}))
    p = C.paired_changes(y, pred, np.array([1, 1, 0, 1, 0, 1, 0, 0, 0, 1]))
    check("métricas: cambios toma por toma", p == {"false_alarms_removed": 1, "false_alarms_added": 1,
                                                   "falls_lost": 1, "falls_gained": 1}, str(p))
    none = C.compare_metrics(np.array([0, 0]), np.array([0, 0]), np.array(["a", "a"]), np.array(["x", "x"]),
                             np.array(["A", "A"]))
    check("métricas: sin caídas no inventa recall", none["recall"] is None and none["precision"] is None)

    # veredicto
    def mm(falls_det, falls, fa, nonfalls=100):
        return {"falls_detected": falls_det, "falls_total": falls, "recall": falls_det / falls,
                "false_alarms": fa, "non_falls_total": nonfalls}
    R = dict(C.RULE_DEFAULTS)
    cases = [
        ("acepta: menos falsas alarmas, recall -1 punto", {"persona": (mm(80, 100, 10), mm(79, 100, 6))}, R, 4, True),
        ("rechaza: recall -3 puntos", {"persona": (mm(80, 100, 10), mm(77, 100, 6))}, R, 4, False),
        ("acepta -3 puntos si --max-perdida-recall 4", {"persona": (mm(80, 100, 10), mm(77, 100, 6))},
         {**R, "max_perdida_recall": 4.0}, 4, True),
        ("rechaza: mismas falsas alarmas", {"persona": (mm(80, 100, 10), mm(82, 100, 10))}, R, 4, False),
        ("rechaza: baja 2 si se piden 3 (--min-baja-fa 3)", {"persona": (mm(80, 100, 10), mm(80, 100, 8))},
         {**R, "min_baja_fa": 3}, 4, False),
        ("rechaza: una sola persona", {"persona": (mm(80, 100, 10), mm(80, 100, 6))}, R, 1, False),
        ("rechaza: pasa por persona pero no por sesión",
         {"persona": (mm(80, 100, 10), mm(80, 100, 6)), "sesion": (mm(80, 100, 10), mm(75, 100, 6))}, R, 4, False),
        ("rechaza: sin corte por persona", {"sesion": (mm(80, 100, 10), mm(80, 100, 6))}, R, 4, False),
        ("rechaza: sin tomas de caída", {"persona": ({**mm(0, 1, 3), "falls_total": 0}, mm(0, 1, 1))}, R, 4, False),
    ]
    ok_all = True
    for name, sch, rule, npeople, expect in cases:
        v = C.verdict({k: {"ia_actual": a, "ia_ajustada": b} for k, (a, b) in sch.items()}, rule, npeople)
        ok_all &= v["activate"] == expect
        if v["activate"] != expect:
            print("   ", name, v["summary"])
    ctrl = {"ia_actual": mm(600, 733, 30, 1559), "ia_ajustada": mm(580, 733, 20, 1559)}
    v = C.verdict({"persona": {"ia_actual": mm(80, 100, 10), "ia_ajustada": mm(80, 100, 6)}}, R, 4, ctrl)
    ok_all &= not v["activate"] and "FallAllD" in v["summary"]
    check("veredicto: regla de activación en 10 casos (umbrales por defecto y cambiados)", ok_all)


def end_to_end(fallalld_npz: Path):
    rng = np.random.default_rng(11)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        d = np.load(fallalld_npz)
        keep = np.isin(d["subject"], TRAIN_SUBJECTS)
        small = tmp / "fallalld_chico.npz"
        np.savez(small, sig=d["sig"][keep], subject=d["subject"][keep], activity=d["activity"][keep])
        tomas = tmp / "tomas"
        tomas.mkdir()
        truth = build_own_takes(fallalld_npz, tomas, rng)
        data, _ = P.convert([tomas])
        npz = tmp / "propio.npz"
        np.savez_compressed(npz, **data)
        ses = dict(zip(data["take_id"].tolist(), data["session"].tolist()))
        check("conversor: 8 sesiones con el id esperado", all(ses[t] == truth[t]["session"] for t in truth)
              and len(set(ses.values())) == 8, f"({sorted(set(ses.values()))[:2]}…)")
        old = tmp / "viejo.npz"
        np.savez_compressed(old, **{k: v for k, v in data.items() if k not in ("session", "start")})
        check("conversor: un .npz sin 'session' la calcula al cargar",
              [t["session"] for t in P.load(old)] == data["session"].tolist())
        trap_fw = [truth[t]["fw"] for t in truth if "collar_apoyado" in t]
        check("tomas sintéticas: el collar confirma la trampa del collar apoyado", all(trap_fw), f"({sum(trap_fw)})")

        out = tmp / "res"
        r = C.main([str(small), str(npz), "--modelo", "arboles", "--out", str(out)])
        n = len(truth)
        ok_folds, ok_once = True, True
        for scheme, s in r["schemes"].items():
            ok_once &= s["evaluated_takes"] == n
            for f in s["folds"]:
                ok_folds &= not set(f["test_sessions"]) & set(f["train_sessions"])
                if scheme == "persona":
                    ok_folds &= not set(f["test_participants"]) & set(f["train_participants"])
        check("comparación: cortes persona (4 pliegues) y sesión (8)", [len(r["schemes"][s]["folds"]) for s in
                                                                         ("persona", "sesion")] == [4, 8])
        check("comparación: cada toma se evalúa una vez por corte", ok_once)
        check("comparación: ninguna persona/sesión de prueba en el entrenamiento (registro de pliegues)", ok_folds)
        v = r["schemes"]["persona"]["variants"]
        y = np.array([int(truth[t]["is_fall"]) for t in data["take_id"].tolist()])
        fw = np.array([int(truth[t]["fw"]) for t in data["take_id"].tolist()])
        check("comparación: 'solo reglas' es lo que hizo el collar",
              v["reglas"]["falls_detected"] == int((fw & y).sum()) and v["reglas"]["false_alarms"] ==
              int((fw & (1 - y)).sum()) and r["config"]["rules_source"]["source"] == "firmware")
        check("comparación: falsas alarmas de la trampa del collar apoyado, por tipo",
              v["reglas"]["false_alarms_by_label"]["collar_apoyado"]["alarms"] == 16
              and v["reglas"]["false_alarms_by_label"]["collar_apoyado"]["takes"] == 16)
        mono = all(v[k]["falls_detected"] >= v["reglas"]["falls_detected"] and v[k]["false_alarms"] >=
                   v["reglas"]["false_alarms"] for k in ("ia_actual", "ia_ajustada"))
        check("comparación: la IA solo suma alertas a las del collar (política)", mono)
        check("comparación: IA actual = modelos desplegados", "desplegados" in r["config"]["current_ai"])
        md = out.with_suffix(".md").read_text(encoding="utf-8")
        js = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
        check("comparación: tabla Markdown, JSON y veredicto",
              "| Solo reglas (collar) |" in md and "## Veredicto" in md and "collar_apoyado" in md
              and isinstance(js["verdict"]["activate"], bool), js["verdict"]["summary"])
        print("   persona:", {k: (v[k]["falls_detected"], v[k]["false_alarms"]) for k in C.VARIANTS})

        r2 = C.main([str(small), str(npz), "--modelo", "arboles", "--actual", "reentrenar", "--folds", "2",
                     "--esquemas", "persona", "--control-fallalld", "--min-personas", "5", "--out", str(tmp / "r2")])
        check("comparación: --folds 2, --actual reentrenar y control en FallAllD",
              len(r2["schemes"]["persona"]["folds"]) == 2 and "reentrenada" in r2["config"]["current_ai"]
              and "control_fallalld" in r2 and not r2["verdict"]["activate"]
              and any(c["check"] == "personas" and not c["ok"] for c in r2["verdict"]["checks"]))

        if C.mindspore_available():
            r3 = C.main([str(small), str(npz), "--modelo", "promedio", "--epochs", "1", "--esquemas", "persona",
                         "--folds", "2", "--out", str(tmp / "r3")])
            check("comparación con la red de MindSpore (promedio, 1 época)",
                  r3["config"]["model"] == "promedio" and r3["schemes"]["persona"]["evaluated_takes"] == n)
        else:
            print("(MindSpore no está instalado: se saltea la prueba con la red)")


def main():
    npz = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dataset/convertido/fallalld_neck_full_100hz.npz"
    unit_checks()
    end_to_end(npz)
    ok = all(results.values())
    print(f"\nRESULTADO: {'OK' if ok else 'HAY FALLAS'} ({sum(results.values())}/{len(results)})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

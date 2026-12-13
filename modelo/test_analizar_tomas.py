"""
Prueba de modelo/analizar_tomas.py con tomas armadas a partir de FallAllD (mismo formato que
dataset/propio_to_nicecatch.py), sin hardware.

Chequea:
1. La caída del caso e de la demo (persona 14, actividad 101: la máquina de estados no le da ventana)
   aparece rescatada por el segundo disparador, con p >= 0,9 y alerta.
2. La caída del caso a de la demo (la máquina la descarta, la IA la ve) avisa por la IA en ventana de la máquina.
3. Una toma larga de «uso_diario» en reposo (20 min) no genera ventanas ni alertas; 12 actividades
   cotidianas que sí generan ventanas entran en F7.
4. Las cuentas cierran: ventanas.csv = suma por toma; F6 y F7 suman lo mismo que las tomas.
5. Ninguna ventana del disparador alerta con p < 0,9.

Uso: python modelo/test_analizar_tomas.py [npz de FallAllD]
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import analizar_tomas as A  # noqa: E402

results: dict[str, bool] = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


def caso(letra: str) -> dict:
    e = json.loads((ROOT / "demo" / "data" / f"ejemplo_fallalld_{letra}.json").read_text(encoding="utf-8"))
    return e["fuente"]


def armar_npz(fallalld: Path, out: Path) -> dict:
    d = np.load(fallalld)
    sig = d["sig"]
    fe, fa = caso("e"), caso("a")
    adl = []   # actividades cotidianas que sí le dan trabajo al sistema: alguna ventana de la máquina o del disparador
    for t in range(len(sig)):
        if d["activity"][t] >= 100 or len(adl) >= 12:
            continue
        x, _ = A.pad_warmup(np.clip(sig[t], -500, 500).astype(np.float32))
        c = A.SM.run(x, 100, stop_on_confirm=False).candidates
        x64 = x.astype(np.float64)
        trig = A.DIS.candidates(np.sqrt((x64[:, :3] ** 2).sum(1)), np.sqrt((x64[:, 3:] ** 2).sum(1)),
                                [k.impact_idx for k in c])
        if c or trig:
            adl.append(t)
    tomas = [(fe["indice_ensayo"], "P14", "caida_adelante"), (fa["indice_ensayo"], "P08", "caida_lateral")]
    tomas += [(t, f"P{int(d['subject'][t]):02d}", "sentarse_brusco") for t in adl]
    sigs = [np.clip(sig[t], [-8] * 3 + [-500] * 3, [8] * 3 + [500] * 3).astype(np.float32) for t, _, _ in tomas]
    labels = [lab for _, _, lab in tomas]
    parts = [p for _, p, _ in tomas]
    # uso_diario: 20 min quieto, de pie (gravedad en z) con ruido de sensor
    rng = np.random.default_rng(0)
    n = 20 * 60 * 100
    quieto = np.zeros((n, 6), np.float32)
    quieto[:, 2] = 1.0
    quieto[:, :3] += rng.normal(0, 0.01, (n, 3)).astype(np.float32)
    quieto[:, 3:] += rng.normal(0, 0.5, (n, 3)).astype(np.float32)
    sigs.append(quieto); labels.append("uso_diario"); parts.append("P99")
    off = np.zeros(len(sigs) + 1, np.int64)
    off[1:] = np.cumsum([len(x) for x in sigs])
    sys.path.insert(0, str(ROOT / "dataset"))
    from propio_to_nicecatch import group_of
    np.savez(out, sig_flat=np.concatenate(sigs), offsets=off,
             take_id=np.array([f"T{i:03d}" for i in range(len(sigs))]), participant=np.array(parts),
             label=np.array(labels), group=np.array([group_of(x) for x in labels]),
             is_fall=np.array([int(x.startswith("caida_")) for x in labels], np.int8),
             source_file=np.array([f"T{i:03d}_20270105-1500{i % 60:02d}.csv" for i in range(len(sigs))]),
             session=np.array([f"{p}-s1" for p in parts]), start=np.array([""] * len(sigs)),
             firmware_confirmed=np.zeros(len(sigs), np.int8), firmware_ai_fall=np.zeros(len(sigs), np.int8),
             firmware_latched=np.zeros(len(sigs), np.int8), firmware_events=np.array(["[]"] * len(sigs)),
             lost=np.zeros(len(sigs), np.int64), gap_max=np.zeros(len(sigs), np.int64),
             duration_s=np.array([len(x) / 100 for x in sigs]), hz_est=np.full(len(sigs), 100.0), hz=np.array(100))
    return {"e": "T000", "a": "T001", "uso": f"T{len(sigs) - 1:03d}"}


def main() -> int:
    fallalld = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
        "NICECATCH_FALLALLD", ROOT / "dataset" / "convertido" / "fallalld_neck_full_100hz.npz"))
    if not fallalld.exists():
        print(f"[SALTEADO] falta {fallalld}")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        npz = Path(tmp) / "propio.npz"
        ids = armar_npz(fallalld, npz)
        out = Path(tmp) / "res"
        A.main([str(npz), "--out", str(out)])
        tomas = {r["take_id"]: r for r in A.csv.DictReader(open(out / "tomas.csv", encoding="utf-8"))}
        ventanas = list(A.csv.DictReader(open(out / "ventanas.csv", encoding="utf-8")))
        r = json.loads((out / "resumen.json").read_text(encoding="utf-8"))
        md = (out / "resumen.md").read_text(encoding="utf-8")

    te = tomas[ids["e"]]
    ve = [v for v in ventanas if v["take_id"] == ids["e"] and v["origen"] == "disparador"]
    check("caso e: rescatada por el segundo disparador (p >= 0,9, alerta)",
          te["quien_aviso"] == "ia_disparador" and te["alerta"] == "1"
          and any(float(v["p"]) >= 0.9 and v["alerta"] == "1" for v in ve), str(te))
    ta = tomas[ids["a"]]
    check("caso a: avisa la IA en una ventana de la máquina", ta["quien_aviso"] == "ia_maquina", str(ta))
    tu = tomas[ids["uso"]]
    check("uso_diario en reposo: sin ventanas ni alertas",
          tu["ventanas_maquina"] == "0" and tu["ventanas_disparador"] == "0" and tu["alerta"] == "0", str(tu))
    n_v = sum(int(t["ventanas_maquina"]) + int(t["ventanas_disparador"]) for t in tomas.values())
    check("ventanas.csv = suma de ventanas por toma", n_v == len(ventanas), f"{n_v} vs {len(ventanas)}")
    f6, f7 = r["f6"]["total"], r["f7"]["total"]
    n_caidas = sum(t["es_caida"] == "1" for t in tomas.values())
    check("F6: cuentas cierran", f6["tomas"] == n_caidas
          and f6["detectadas"] + f6["se_escapan"] == f6["tomas"]
          and f6["con_ventana_maquina"] + f6["sin_ventana_maquina"] == f6["tomas"]
          and f6["rescatadas_disparador"] >= 1, json.dumps(f6))
    check("F7: cuentas cierran", f7["tomas"] == len(tomas) - n_caidas
          and f7["alertas"] == f7["alertas_reglas"] + f7["alertas_ia_maquina"] + f7["alertas_ia_disparador"]
          and abs(f7["horas"] - sum(float(t["duracion_s"]) for t in tomas.values() if t["es_caida"] == "0") / 3600) < 0.01
          and "uso" in r["f7"]["por_grupo"] and f7["ventanas_maquina_h"] + f7["ventanas_disparador_h"] > 0,
          json.dumps(f7))
    check("ninguna ventana del disparador alerta con p < 0,9",
          all(not (v["origen"] == "disparador" and v["alerta"] == "1" and float(v["p"]) < 0.9) for v in ventanas))
    check("resumen.md trae las tablas de F6 y F7", "## F6" in md and "## F7" in md and "**Total**" in md)
    ok = all(results.values())
    print(f"\n{sum(results.values())} de {len(results)} pruebas OK")
    print(f"RESULTADO: {'OK' if ok else 'FALLA'} ({sum(results.values())}/{len(results)})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

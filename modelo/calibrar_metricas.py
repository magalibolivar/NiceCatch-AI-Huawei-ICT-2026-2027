"""
F8 · Calibrar las métricas de actividad con tomas propias.

Corre el MISMO código del collar (pulsera/main/activity_summary.c, compilado en la PC) sobre las tomas del
grupo «Métricas» del grabador y compara con lo que se sabe de cada una:

  pasos_50, pasos_50_lento   se caminaron 50 pasos contados -> error de pasos por toma
  levantarse_cama            1 min acostada y se levanta -> tiene que contar 1 levantada y verla acostada
  acostada_quieta            10 min quieta en la cama -> acostada casi todo el tiempo, quieta, 0 pasos
  sin_puesto                 collar en la mesa -> 0 pasos; su std_min_mg contra la de acostada_quieta dice
                             si se puede distinguir "no lo tiene puesto" de "duerme quieta" (umbral sugerido)

Escribe modelo/resultados_metricas/resumen.md y tomas.csv. No cambia ningún umbral: los sugiere.
Las cifras de FallAllD (adultos jóvenes) están en docs/experimentos/metricas_actividad.md.

Uso, desde la raíz del repo:
    python modelo/calibrar_metricas.py dataset/convertido/propio_100hz.npz
"""
from __future__ import annotations

import argparse
import csv
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dataset"))
OUT = ROOT / "modelo" / "resultados_metricas"
ETIQUETAS = ("pasos_50", "pasos_50_lento", "levantarse_cama", "acostada_quieta", "sin_puesto")
PASOS_REALES = 50
CAMPOS = ["activity_mg", "steps", "still_s", "posture", "rises", "lying_s", "std_min_mg", "coverage_s"]


def compilar(tmp: Path) -> Path:
    exe = tmp / "activity_runner"
    subprocess.run(["gcc", "-std=c11", "-O2", "-I" + str(ROOT / "pulsera/main"),
                    str(ROOT / "tests_host/activity_summary_runner.c"), str(ROOT / "pulsera/main/activity_summary.c"),
                    "-lm", "-o", str(exe)], check=True)
    return exe


def minutos(exe: Path, sig: np.ndarray) -> list[dict]:
    s = np.asarray(sig, dtype=np.float32)[:, :3]
    out = subprocess.run([str(exe)], input=struct.pack("<IB", len(s), 1) + s.tobytes(), capture_output=True,
                         check=True).stdout.decode()
    return [dict(zip(CAMPOS, map(int, ln.split()[1:]))) for ln in out.splitlines() if ln.startswith("M")]


def resumir(tk: dict, ms: list[dict]) -> dict:
    cob = sum(m["coverage_s"] for m in ms) or 1
    return {"take_id": tk["take_id"], "participante": tk["participant"], "etiqueta": tk["label"],
            "duracion_s": round(len(tk["sig"]) / 100, 1), "pasos": sum(m["steps"] for m in ms),
            "levantadas": sum(m["rises"] for m in ms), "acostada_frac": round(sum(m["lying_s"] for m in ms) / cob, 3),
            "quieta_frac": round(sum(m["still_s"] for m in ms) / cob, 3),
            "std_min_mg": min((m["std_min_mg"] for m in ms if m["coverage_s"]), default=None),
            "actividad_mg": round(float(np.mean([m["activity_mg"] for m in ms])), 1) if ms else None}


def analizar(tomas: list[dict], exe: Path) -> tuple[list[dict], list[str]]:
    filas = [resumir(tk, minutos(exe, tk["sig"])) for tk in tomas if tk["label"] in ETIQUETAS]
    L = ["# F8 · Métricas de actividad con tomas propias", "",
         "Código del collar (`pulsera/main/activity_summary.c`) corrido en la PC sobre cada toma. "
         "Umbrales actuales: ver el encabezado de `activity_summary.h`.", ""]
    if not filas:
        return filas, L + ["No hay tomas del grupo «Métricas» (pasos_50, pasos_50_lento, levantarse_cama, "
                           "acostada_quieta, sin_puesto)."]
    L += ["| Etiqueta | Tomas | Resultado |", "|---|---|---|"]
    for et in ETIQUETAS:
        f = [x for x in filas if x["etiqueta"] == et]
        if not f:
            L.append(f"| {et} | 0 | (sin tomas) |")
            continue
        if et.startswith("pasos_50"):
            err = [(x["pasos"] - PASOS_REALES) / PASOS_REALES for x in f]
            res = (f"pasos contados {', '.join(str(x['pasos']) for x in f)} de {PASOS_REALES}; error medio "
                   f"{np.mean(err):+.0%}, peor {max(err, key=abs):+.0%}")
        elif et == "levantarse_cama":
            ok = sum(1 for x in f if x["levantadas"] == 1)
            res = f"{ok} de {len(f)} con exactamente 1 levantada; acostada {np.median([x['acostada_frac'] for x in f]):.0%} (mediana)"
        elif et == "acostada_quieta":
            res = (f"acostada {np.median([x['acostada_frac'] for x in f]):.0%}, quieta "
                   f"{np.median([x['quieta_frac'] for x in f]):.0%}, pasos {sum(x['pasos'] for x in f)} en total; "
                   f"std mínima {min(x['std_min_mg'] for x in f)}-{max(x['std_min_mg'] for x in f)} mg")
        else:
            res = (f"pasos {sum(x['pasos'] for x in f)} en total; std mínima "
                   f"{min(x['std_min_mg'] for x in f)}-{max(x['std_min_mg'] for x in f)} mg")
        L.append(f"| {et} | {len(f)} | {res} |")
    L.append("")
    mesa = [x["std_min_mg"] for x in filas if x["etiqueta"] == "sin_puesto" and x["std_min_mg"] is not None]
    cama = [x["std_min_mg"] for x in filas if x["etiqueta"] == "acostada_quieta" and x["std_min_mg"] is not None]
    if mesa and cama:
        if max(mesa) < min(cama):
            L.append(f"**Sin puesto vs. dormida quieta:** se separan (mesa ≤ {max(mesa)} mg, cama ≥ {min(cama)} mg). "
                     f"Umbral sugerido para «posible sin puesto»: {(max(mesa) + min(cama)) / 2:.1f} mg sostenido 30 min.")
        else:
            L.append(f"**Sin puesto vs. dormida quieta:** NO se separan por la std mínima (mesa hasta {max(mesa)} mg, "
                     f"cama desde {min(cama)} mg): no usar esa regla; queda como «sin datos de uso».")
    lentos = [x for x in filas if x["etiqueta"] == "pasos_50_lento"]
    if lentos and np.mean([x["pasos"] for x in lentos]) < 0.8 * PASOS_REALES:
        L.append(f"**Paso lento:** cuenta de menos (media {np.mean([x['pasos'] for x in lentos]):.0f} de 50). Probar "
                 f"bajar `AS_STEP_MIN_MG` (hoy 80 mg) y volver a correr este script y tests_host/test_activity_summary.py.")
    return filas, L


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("npz", type=Path)
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    from propio_to_nicecatch import load
    tomas = load(a.npz)
    with tempfile.TemporaryDirectory() as tmp:
        filas, L = analizar(tomas, compilar(Path(tmp)))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "resumen.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    if filas:
        with open(a.out / "tomas.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(filas[0]))
            w.writeheader()
            w.writerows(filas)
    print("\n".join(L))
    print(f"\n-> {a.out}")


if __name__ == "__main__":
    main()

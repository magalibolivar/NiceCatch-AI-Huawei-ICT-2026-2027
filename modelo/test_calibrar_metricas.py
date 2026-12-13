"""
Prueba de modelo/calibrar_metricas.py (F8) con tomas sintéticas en el formato del conversor:

  pasos_50 a 1,8 pasos/s (se cuentan ~50), pasos_50_lento con un paso muy suave (cuenta de menos -> sugiere
  bajar el umbral), levantarse_cama (1 levantada), acostada_quieta (respira: std ~6 mg) y sin_puesto (mesa:
  std ~1 mg -> se separan y sugiere umbral). También: sin tomas del grupo no rompe.

Uso: python modelo/test_calibrar_metricas.py
"""
import csv
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "modelo"))
sys.path.insert(0, str(ROOT / "dataset"))
import calibrar_metricas as C  # noqa: E402
from propio_to_nicecatch import group_of  # noqa: E402

rng = np.random.default_rng(11)
res = {}


def check(nombre, ok, detalle=""):
    res[nombre] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {nombre} {detalle}")


def quieto(n, g=(1, 0, 0), ruido=0.004):
    s = np.zeros((n, 6), np.float32)
    s[:, :3] = g
    s[:, :3] += rng.normal(0, ruido, (n, 3))
    return s


def caminar(pasos, hz=1.8, amp=0.25):
    n = int(pasos / hz * 100) + 30
    t = np.arange(n) / 100.0
    v = 1.0 + amp * np.maximum(0, np.sin(2 * np.pi * hz * t)) ** 3 * 2 - amp * 0.5
    s = np.zeros((n, 6), np.float32)
    s[:, 0] = v
    s[:, :3] += rng.normal(0, 0.01, (n, 3))
    return s


def respirar(n):
    s = quieto(n, g=(0, 0, 1), ruido=0.002)
    s[:, 2] += 0.008 * np.sin(2 * np.pi * 0.25 * np.arange(n) / 100)
    return s


def guardar(out, tomas):
    sigs = [s for s, _ in tomas]
    labels = [lab for _, lab in tomas]
    off = np.zeros(len(sigs) + 1, np.int64)
    off[1:] = np.cumsum([len(x) for x in sigs])
    k = len(sigs)
    np.savez(out, sig_flat=np.concatenate(sigs), offsets=off, take_id=np.array([f"T{i:03d}" for i in range(k)]),
             participant=np.array(["P01"] * k), label=np.array(labels), group=np.array([group_of(x) for x in labels]),
             is_fall=np.zeros(k, np.int8), source_file=np.array([f"T{i:03d}_20270105-1500{i:02d}.csv" for i in range(k)]),
             session=np.array(["P01-s1"] * k), start=np.array([""] * k), firmware_confirmed=np.zeros(k, np.int8),
             firmware_ai_fall=np.zeros(k, np.int8), firmware_latched=np.zeros(k, np.int8),
             firmware_events=np.array(["[]"] * k), lost=np.zeros(k, np.int64), gap_max=np.zeros(k, np.int64),
             duration_s=np.array([len(x) / 100 for x in sigs]), hz_est=np.full(k, 100.0), hz=np.array(100))


def main():
    tomas = [(np.vstack([quieto(300), caminar(50), quieto(300)]), "pasos_50") for _ in range(3)]
    tomas += [(np.vstack([quieto(300), caminar(50, hz=1.2, amp=0.05), quieto(300)]), "pasos_50_lento") for _ in range(3)]
    tomas += [(np.vstack([quieto(300), quieto(6000, g=(0, 0, 1)), quieto(2000)]), "levantarse_cama") for _ in range(3)]
    tomas += [(respirar(10 * 6000), "acostada_quieta")]
    tomas += [(quieto(10 * 6000, g=(0.2, 0.97, 0.1), ruido=0.0008), "sin_puesto")]
    tomas += [(quieto(500), "caminar")]  # de otro grupo: se ignora
    with tempfile.TemporaryDirectory() as tmp:
        npz = Path(tmp) / "p.npz"
        guardar(npz, tomas)
        out = Path(tmp) / "res"
        C.main([str(npz), "--out", str(out)])
        txt = (out / "resumen.md").read_text(encoding="utf-8")
        filas = list(csv.DictReader(open(out / "tomas.csv", encoding="utf-8")))
        check("solo las tomas del grupo Métricas", len(filas) == 11, str(len(filas)))
        p50 = [int(f["pasos"]) for f in filas if f["etiqueta"] == "pasos_50"]
        check("pasos_50: ~50 pasos contados", all(abs(p - 50) <= 3 for p in p50), str(p50))
        check("pasos_50_lento: cuenta de menos y sugiere bajar el umbral",
              "Paso lento:" in txt and "AS_STEP_MIN_MG" in txt, txt.splitlines()[-1])
        lev = [int(f["levantadas"]) for f in filas if f["etiqueta"] == "levantarse_cama"]
        check("levantarse_cama: 1 levantada cada una", lev == [1, 1, 1], str(lev))
        aq = [f for f in filas if f["etiqueta"] == "acostada_quieta"][0]
        check("acostada_quieta: acostada y quieta, 0 pasos", float(aq["acostada_frac"]) > 0.95
              and float(aq["quieta_frac"]) > 0.95 and aq["pasos"] == "0", str(aq))
        check("sin puesto vs. dormida: se separan y sugiere umbral", "se separan" in txt and "Umbral sugerido" in txt)
        check("tabla con las 5 etiquetas", all(f"| {e} |" in txt for e in C.ETIQUETAS))
        guardar(npz, [(quieto(500), "caminar")])
        C.main([str(npz), "--out", str(out)])
        check("sin tomas del grupo: lo dice y no rompe",
              "No hay tomas del grupo" in (out / "resumen.md").read_text(encoding="utf-8"))
    ok = all(res.values())
    print(f"\nRESULTADO: {'OK' if ok else 'HAY FALLAS'} ({sum(res.values())}/{len(res)})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

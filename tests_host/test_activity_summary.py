"""
Resumen por minuto del collar (pulsera/main/activity_summary.c): pasos, quietud, postura, levantadas.

1) Casos sintéticos, siempre: parado quieto, caminata a 1,8 pasos/s, golpes sueltos irregulares,
   acostado -> parado (una levantada), pausa del collar (minutos sin muestras) y montaje con otro eje
   (el "arriba" se aprende caminando).
2) FallAllD, cuello (si están los datos): ventanas de 20 s por actividad. Guarda la tabla en
   docs/experimentos/metricas_actividad.json y controla mínimos para que un cambio no lo rompa.
   OJO: FallAllD son adultos jóvenes; en personas mayores el paso es más suave (umbral a revisar con
   las tomas propias, F8).

Uso: python tests_host/test_activity_summary.py [carpeta con fallalld_neck_full_100hz*.npz]
"""
import json
import struct
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA_DIRS = [Path("/mnt/attach/outputs/nicecatch-modelarts/datos"), Path("/mnt/user-data/outputs/nicecatch-modelarts/datos")]
OUT_JSON = ROOT / "docs" / "experimentos" / "metricas_actividad.json"

NOMBRES = {13: "sentarse", 14: "pararse", 15: "intentar pararse", 16: "acostarse", 17: "girar acostado",
           18: "levantarse de la cama", 19: "empezar a caminar", 20: "caminar lento", 21: "dejar de caminar",
           22: "caminar rápido", 23: "tropezar", 24: "trotar lento", 25: "trotar rápido", 26: "saltar suave",
           27: "saltar fuerte", 28: "agacharse", 29: "empezar a subir escaleras", 30: "subir escaleras",
           31: "terminar de subir", 32: "empezar a bajar escaleras", 33: "bajar escaleras", 34: "terminar de bajar",
           35: "subir escaleras rápido", 36: "bajar escaleras rápido", 37: "ascensor: arranca subiendo",
           38: "ascensor: frena subiendo", 39: "ascensor: arranca bajando", 40: "ascensor: frena bajando",
           41: "parado en colectivo", 42: "sentado en colectivo", 43: "empezar a trotar", 44: "dejar de trotar"}
CAMINATA = [20, 22]
SIN_PASOS = [17, 37, 38, 39, 40, 41, 42]  # nadie camina: acostado girando, ascensor, colectivo
POSTURA = {"upright": 0, "reclined": 1, "lying": 2, "none": 3}


def build(tmp: Path) -> Path:
    exe = tmp / "activity_runner"
    subprocess.run(["gcc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "pulsera/main"),
                    str(ROOT / "tests_host/activity_summary_runner.c"), str(ROOT / "pulsera/main/activity_summary.c"),
                    "-lm", "-o", str(exe)], check=True)
    return exe


def run(exe, signals, mode):
    buf = bytearray()
    for s in signals:
        s = np.asarray(s, dtype=np.float32)[:, :3]
        buf += struct.pack("<IB", len(s), mode) + s.tobytes()
    out = subprocess.run([str(exe)], input=bytes(buf), capture_output=True, check=True).stdout.decode()
    return out.splitlines()


def minutes(exe, sig):
    keys = ["activity_mg", "steps", "still_s", "posture", "rises", "lying_s", "std_min_mg", "coverage_s"]
    return [dict(zip(keys, map(int, line.split()[1:]))) for line in run(exe, [sig], 1) if line.startswith("M")]


rng = np.random.default_rng(3)
CUENTA = {"ok": 0, "total": 0}


def anotar(cond, msg):
    CUENTA["total"] += 1
    CUENTA["ok"] += bool(cond)
    print(("  OK  " if cond else "  FALLA ") + msg)
    return bool(cond)


def quieto(n, g=(1.0, 0.0, 0.0), ruido=0.004):
    s = np.tile(np.array(g, dtype=float), (n, 1))
    return s + rng.normal(0, ruido, s.shape)


def caminar(n, hz=1.8, amp=0.25, up=(1.0, 0.0, 0.0)):
    t = np.arange(n) / 100.0
    up = np.array(up, dtype=float)
    vert = 1.0 + amp * np.maximum(0, np.sin(2 * np.pi * hz * t)) ** 3 * 2 - amp * 0.5
    s = np.outer(vert, up) + rng.normal(0, 0.01, (n, 3))
    return s


def test_sinteticos(exe):
    ok = True

    def check(cond, msg):
        nonlocal ok
        ok &= anotar(cond, msg)

    m = minutes(exe, quieto(3 * 6000))
    check(len(m) == 3 and all(x["steps"] == 0 and x["still_s"] >= 58 and x["posture"] == 0 and x["coverage_s"] == 60
                              for x in m), f"parado quieto 3 min: 0 pasos, quieto, parado ({m[0] if m else m})")

    m = minutes(exe, caminar(6000))
    check(len(m) == 1 and abs(m[0]["steps"] - 108) <= 6 and m[0]["still_s"] == 0 and m[0]["activity_mg"] > 50,
          f"caminar 60 s a 1,8 pasos/s: ~108 pasos ({m[0]['steps'] if m else '-'})")

    s = quieto(6000)
    for i in rng.choice(np.arange(200, 5800), 25, replace=False):
        s[i:i + 5, 0] += rng.uniform(0.2, 0.6)  # golpes sueltos, a intervalos al azar
    m = minutes(exe, s)
    check(m[0]["steps"] == 0, f"25 golpes sueltos irregulares: 0 pasos ({m[0]['steps']})")

    sig = np.vstack([quieto(1000), quieto(9000, g=(0.0, 0.0, 1.0)), quieto(8000)])  # parado, acostado 90 s, parado
    m = minutes(exe, sig)
    check(sum(x["rises"] for x in m) == 1, f"acostado 90 s y se levanta: 1 levantada ({[x['rises'] for x in m]})")
    check(sum(x["lying_s"] for x in m) >= 85 and m[1]["posture"] == POSTURA["lying"],
          f"acostado: ~90 s acostado ({sum(x['lying_s'] for x in m)} s)")
    sig = np.vstack([quieto(1000), quieto(1500, g=(0.0, 0.0, 1.0)), quieto(5000)])  # acostado 15 s: no es "en cama"
    check(sum(x["rises"] for x in minutes(exe, sig)) == 0, "acostado 15 s: no cuenta como levantada")

    gap = np.full((12000, 3), np.nan)
    m = minutes(exe, np.vstack([quieto(6000), gap, quieto(6000)]))
    check(len(m) == 4 and m[1]["coverage_s"] == 0 and m[2]["coverage_s"] == 0 and m[1]["posture"] == 3
          and m[3]["coverage_s"] == 60, f"collar en pausa 2 min: minutos con cobertura 0 ({[x['coverage_s'] for x in m]})")

    up = (0.0, -1.0, 0.0)  # otro montaje: parado, la gravedad va por -Y
    m = minutes(exe, np.vstack([quieto(6000, g=up), caminar(6000, up=up), quieto(6000, g=up)]))
    check(m[0]["posture"] == POSTURA["lying"] and m[1]["steps"] >= 95 and m[2]["posture"] == POSTURA["upright"],
          f"montaje en -Y: arranca como 'acostado', camina, y después del paseo ya lo ve parado "
          f"({[(x['posture'], x['steps']) for x in m]})")

    m = minutes(exe, np.vstack([caminar(3000), quieto(3000, g=(0.0, 0.0, 1.0))
                                + np.outer(np.maximum(0, np.sin(np.arange(3000) / 100 * 2 * np.pi * 1.5)) * 0.3,
                                           (0, 0, 1))]))
    check(m[0]["steps"] <= 60, f"aprendido 'arriba': movimiento regular acostado no suma pasos ({m[0]['steps']})")
    return ok


def load_fallalld(args):
    dirs = [Path(a) for a in args] + DATA_DIRS
    for d in dirs:
        parts = sorted(d.glob("fallalld_neck_full_100hz*.npz")) if d.is_dir() else []
        if parts:
            sig, act, sub = [], [], []
            for p in parts:
                z = np.load(p)
                sig.append(z["sig"]); act.append(z["activity"]); sub.append(z["subject"])
            return np.concatenate(sig), np.concatenate(act), np.concatenate(sub)
    return None


def test_fallalld(exe, data):
    S, A, SUB = data
    rows = [line.split()[1:] for line in run(exe, S, 0) if line.startswith("W")]
    R = np.array(rows, dtype=int)  # steps posture_end lying_s still_s coverage_s activity_mg std_min_mg up_learned
    tabla = []
    for a in sorted(set(A.tolist())):
        r = R[A == a]
        post = Counter(r[:, 1].tolist())
        fila = {"actividad": int(a), "nombre": NOMBRES.get(int(a), "caída" if a >= 100 else str(a)),
                "ventanas": int(len(r)), "pasos_mediana_20s": float(np.median(r[:, 0])),
                "pasos_p10": float(np.percentile(r[:, 0], 10)), "pasos_p90": float(np.percentile(r[:, 0], 90)),
                "termina_parado": round(post[0] / len(r), 3), "termina_acostado": round(post[2] / len(r), 3),
                "actividad_mg_mediana": float(np.median(r[:, 5])), "quieto_s_mediana": float(np.median(r[:, 3]))}
        if a < 100:
            tabla.append(fila)
    caidas = R[A >= 100]
    resumen = {}
    w = R[np.isin(A, CAMINATA), 0]
    n = R[np.isin(A, SIN_PASOS), 0]
    resumen["caminata_ventanas"] = int(len(w))
    resumen["caminata_pasos_mediana_20s"] = float(np.median(w))
    resumen["caminata_pasos_por_min_mediana"] = float(np.median(w) * 3)
    resumen["caminata_ventanas_con_15_o_mas"] = round(float((w >= 15).mean()), 3)
    resumen["sin_pasos_ventanas"] = int(len(n))
    resumen["sin_pasos_media_20s"] = round(float(n.mean()), 2)
    resumen["sin_pasos_ventanas_con_alguno"] = round(float((n > 0).mean()), 3)
    resumen["caidas_terminan_acostado"] = round(float((caidas[:, 1] == 2).mean()), 3)
    resumen["sujetos"] = int(len(set(SUB.tolist())))
    by = {f["actividad"]: f for f in tabla}

    ok = True

    def check(cond, msg):
        nonlocal ok
        ok &= anotar(cond, msg)

    check(25 <= resumen["caminata_pasos_mediana_20s"] <= 50,
          f"caminar (lento y rápido, {len(w)} ventanas): mediana {resumen['caminata_pasos_mediana_20s']:.0f} pasos en 20 s")
    check(resumen["caminata_ventanas_con_15_o_mas"] >= 0.8,
          f"caminar: {resumen['caminata_ventanas_con_15_o_mas']:.0%} de las ventanas con 15 pasos o más")
    check(resumen["sin_pasos_media_20s"] <= 2.0,
          f"sin caminar (acostado girando, ascensor, colectivo; {len(n)} ventanas): "
          f"{resumen['sin_pasos_media_20s']} pasos de más por ventana en promedio")
    check(by[17]["termina_acostado"] >= 0.8, f"girar acostado: {by[17]['termina_acostado']:.0%} lo ve acostado")
    check(by[16]["termina_acostado"] >= 0.8, f"acostarse: {by[16]['termina_acostado']:.0%} termina acostado")
    check(by[18]["termina_parado"] >= 0.75, f"levantarse: {by[18]['termina_parado']:.0%} termina parado")
    check(min(by[20]["termina_parado"], by[22]["termina_parado"]) >= 0.85, "caminar: lo ve parado")
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({"fuente": "FallAllD, dispositivo en el cuello, ventanas de 20 s a 100 Hz",
                                    "codigo": "pulsera/main/activity_summary.c (el mismo del collar)",
                                    "resumen": resumen, "por_actividad": tabla}, ensure_ascii=False, indent=1))
    print(f"  tabla -> {OUT_JSON.relative_to(ROOT)}")
    return ok


def main():
    with tempfile.TemporaryDirectory() as tmp:
        exe = build(Path(tmp))
        print("Sintéticos:")
        ok = test_sinteticos(exe)
        data = load_fallalld(sys.argv[1:])
        if data is None:
            print("FallAllD: no están los datos, se salta")
        else:
            print(f"FallAllD cuello ({len(data[0])} ventanas):")
            ok &= test_fallalld(exe, data)
    print(f"RESULTADO: {'OK' if ok else 'HAY FALLAS'} ({CUENTA['ok']}/{CUENTA['total']})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

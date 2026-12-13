"""
El segundo disparador en C (pulsera/main/ai_trigger.c) da los mismos candidatos que la referencia en Python
(modelo/disparador_ia.py), muestra por muestra: sobre todos los ensayos de FallAllD si están los datos, y
siempre sobre casos sintéticos (caída sin caída libre, impacto tardío, impacto pegado a uno de la máquina,
ruido de ADL).

Uso: python tests_host/test_ai_trigger.py [fallalld_neck_full_100hz.npz]
"""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "modelo"))
import disparador_ia as D  # noqa: E402
import state_machine as SM  # noqa: E402

DATA = Path("/mnt/user-data/outputs/nicecatch-modelarts/datos/fallalld_neck_full_100hz.npz")


def base_impacts(sig):
    return [c.impact_idx for c in SM.run(sig, 100, stop_on_confirm=False).candidates]


def synthetic():
    rng = np.random.default_rng(7)
    out = []
    def quiet(n):
        s = np.zeros((n, 6)); s[:, 2] = 1.0; s += rng.normal(0, 0.02, s.shape); return s
    # 1) impacto fuerte sin caída libre, con giro (regla B)
    s = quiet(1200); s[600:603, 0] = [2.0, 3.4, 2.6]; s[590:620, 3] = 220; out.append(s)
    # 2) caída libre e impacto a 1,6 s (la máquina real espera 1,2 s; la sombra, 2 s) -> regla A
    s = quiet(1200); s[400:420, :3] = 0.3; s[580, 0] = 2.8; s[575:590, 4] = 180; out.append(s)
    # 3) impacto pegado (0,5 s) a un impacto de la máquina real -> suprimido
    s = quiet(1200); s[300:310, :3] = 0.1; s[320, 0] = 3.0; s[370, 1] = 2.9; s[300:400, 5] = 200; out.append(s)
    # 4) ADL movida: muchos picos chicos, ningún candidato esperado
    s = quiet(3000); s[:, :3] += rng.normal(0, 0.12, (3000, 3)); s[:, 3:] += rng.normal(0, 40, (3000, 3)); out.append(s)
    # 5) dos impactos B a 1,5 s: el segundo cae dentro de los 2,5 s ignorados
    s = quiet(1500); s[500, 0] = 3.0; s[650, 0] = 3.1; s[480:700, 3] = 200; out.append(s)
    return out


def run_c(trials, exe):
    buf = bytearray()
    exp = []
    for sig in trials:
        svm = np.sqrt((sig[:, :3] ** 2).sum(1)).astype(np.float32)
        gyro = np.sqrt((sig[:, 3:] ** 2).sum(1)).astype(np.float32)
        base = sorted(base_impacts(sig))
        buf += struct.pack("<II", len(sig), len(base)) + struct.pack(f"<{len(base)}I", *base)
        buf += svm.tobytes() + gyro.tobytes()
        n = len(sig)
        # misma entrada float32 para la referencia; solo candidatos con ventana completa
        exp.append([j for j in D.candidates(svm.astype(np.float64), gyro.astype(np.float64), base) if j + 250 <= n])
    r = subprocess.run([str(exe)], input=bytes(buf), capture_output=True, check=True)
    got = [[int(x) for x in line.split()] for line in r.stdout.decode().splitlines()]
    return exp, got


def main():
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "trig"
        subprocess.run(["gcc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", f"-I{ROOT / 'pulsera/main'}",
                        str(ROOT / "tests_host/ai_trigger_runner.c"), str(ROOT / "pulsera/main/ai_trigger.c"),
                        "-o", str(exe)], check=True)
        ok = n = 0
        syn = synthetic()
        exp, got = run_c(syn, exe)
        names = ["impacto sin caída libre -> 1 ventana", "impacto a 1,6 s de la caída libre -> 1 ventana",
                 "impacto pegado a uno de la máquina -> 0", "ADL movida -> 0", "dos impactos en 1,5 s -> 1"]
        want = [1, 1, 0, 0, 1]
        for name, e, g, w in zip(names, exp, got, want):
            n += 1
            good = e == g and len(g) == w
            ok += good
            print(f"[{'OK' if good else 'FALLA'}] sintético: {name} (C {g}, Python {e})")
        npz = Path(sys.argv[1]) if len(sys.argv) > 1 else DATA
        if npz.exists() or list(npz.parent.glob(npz.stem + ".part*.npz")):
            sys.path.insert(0, str(ROOT / "nube" / "entrenamiento"))
            from train_model import load_npz_parts
            dd = load_npz_parts(npz)
            sig = dd["sig"].copy()
            sig[:, :, 3:] = np.clip(sig[:, :, 3:], -500, 500)
            exp, got = run_c(list(sig.astype(np.float64)), exe)
            same = sum(e == g for e, g in zip(exp, got))
            total_c = sum(len(g) for g in got)
            n += 1
            ok += same == len(sig)
            print(f"[{'OK' if same == len(sig) else 'FALLA'}] FallAllD: {same}/{len(sig)} ensayos con los mismos "
                  f"candidatos en C y en Python ({total_c} ventanas extra)")
            if same != len(sig):
                bad = [(i, e, g) for i, (e, g) in enumerate(zip(exp, got)) if e != g][:5]
                print("   ejemplos:", bad)
        else:
            print(f"[--] sin datos de FallAllD en {npz}: solo sintéticos")
        print(f"\nRESULTADO: {'OK' if ok == n else 'FALLA'} ({ok}/{n})")
        return 0 if ok == n else 1


if __name__ == "__main__":
    sys.exit(main())

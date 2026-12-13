"""
Actualización firmada de la red del collar, probada en la PC con el mismo C del firmware.

  1. Un paquete válido (v3 entrenada en ModelArts, firmado) se acepta y la red del collar pasa a dar
     las mismas probabilidades que numpy con esos pesos.
  2. Se rechazan, y el collar sigue con los pesos que tenía: pesos alterados (hash), cabecera alterada
     (firma), firma de otra clave, versión vieja (anti-rollback), valores NaN aunque estén bien firmados,
     paquete truncado, formato de otra red.
  3. Python (FunctionGraph, sin dependencias) verifica las mismas firmas que `cryptography`.

Necesita mbedtls para compilar (ESP-IDF lo trae en el collar); en la PC: MBEDTLS_DIR=<carpeta de
mbedtls con library/libmbedcrypto.a>. Uso: python tests_host/test_model_update.py [cnn.json de la versión]
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "nube"))
sys.path.insert(0, str(ROOT / "tests_host"))

from nicecatch import paquete as P  # noqa: E402
from nicecatch.cnn import CnnModel  # noqa: E402
from test_edge_ai import SMALL, read_dat  # noqa: E402

MBED = Path(os.environ.get("MBEDTLS_DIR", "/home/claude/deps/mbedtls"))
results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


def build(tmp: Path) -> Path:
    exe = tmp / "model_update_runner"
    main = ROOT / "pulsera" / "main"
    subprocess.run(["gcc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", f"-I{main}", f"-I{MBED / 'include'}",
                    str(ROOT / "tests_host" / "model_update_runner.c"), str(main / "model_update.c"),
                    str(main / "edge_ai.c"), str(MBED / "library" / "libmbedcrypto.a"), "-lm", "-o", str(exe)],
                   check=True)
    return exe


def run(exe, key, dat, min_v, pkgs):
    out = subprocess.run([str(exe), str(key), str(dat), str(min_v), *map(str, pkgs)], check=True,
                         capture_output=True, text=True).stdout.split("\n")
    steps = []
    for line in out:
        p = line.split()
        if not p:
            continue
        if p[0] == "PKG":
            steps.append({"result": p[2], "version": int(p[3]), "probs": []})
        elif p[0] == "P":
            steps[-1]["probs"].append(float(p[2]))
    return steps


def main():
    cand = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/v3local/out/cnn.json")
    if not (MBED / "library" / "libmbedcrypto.a").exists():
        print(f"[--] falta mbedtls en {MBED}: se saltea")
        sys.exit(0)
    if not cand.exists():
        cand = ROOT / "nube" / "nicecatch" / "cnn.json"
    spec = json.loads(cand.read_text())
    wins = read_dat(SMALL)
    v1, vN = CnnModel(), CnnModel(cand)
    p_v1 = np.array([v1.predict_window(np.concatenate([c[:, :3] / 4096.0, c[:, 3:] / 65.5], 1), pre)
                     for c, pre in wins])
    p_vN = np.array([vN.predict_window(np.concatenate([c[:, :3] / 4096.0, c[:, 3:] / 65.5], 1), pre)
                     for c, pre in wins])

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        exe = build(tmp)
        priv, pub = P.new_keypair()
        priv2, _ = P.new_keypair()
        (tmp / "pub.der").write_bytes(pub)

        def write(name, data):
            (tmp / name).write_bytes(data)
            return tmp / name

        uns = P.build_unsigned(spec, 3, created=1765000000)
        good = P.attach_signature(uns, P.sign(uns, priv))
        ok = write("v3.ncm", good)
        tampered_w = bytearray(good); tampered_w[P.HEADER_LEN + 100] ^= 0x01
        tampered_h = bytearray(good); struct.pack_into("<I", tampered_h, 8, 9)   # versión cambiada, sin refirmar
        other = P.attach_signature(uns, P.sign(uns, priv2))
        uns2 = P.build_unsigned(spec, 2, created=1765000000)
        old = P.attach_signature(uns2, P.sign(uns2, priv))
        bad_vals = dict(spec); bad_vals["params"] = dict(spec["params"])
        fc2 = np.asarray(spec["params"]["fc2.b"], np.float32).copy(); fc2[0] = np.nan
        bad_vals["params"]["fc2.b"] = fc2.tolist()
        uns_nan = P.build_unsigned(bad_vals, 4, created=1765000000)
        nan_pkg = P.attach_signature(uns_nan, P.sign(uns_nan, priv))
        trunc = good[:-10]
        wrong_fmt = bytearray(good); struct.pack_into("<I", wrong_fmt, 12, 2000)
        cases = [("pesos alterados", "hash", tampered_w), ("cabecera alterada", "signature", tampered_h),
                 ("firmado con otra clave", "signature", other), ("versión anterior (rollback)", "rollback", old),
                 ("NaN bien firmado", "values", nan_pkg), ("truncado", "size", trunc),
                 ("otra red (n_floats)", "format", wrong_fmt)]
        files = [write(f"bad{i}.ncm", bytes(b)) for i, (_, _, b) in enumerate(cases)]
        dat = SMALL
        steps = run(exe, tmp / "pub.der", dat, 1, [ok, *files])

        s0 = steps[0]
        diff = float(np.abs(np.array(s0["probs"]) - p_vN).max())
        check("paquete válido aceptado: el collar pasa a la versión 3", s0["result"] == "ok" and s0["version"] == 3)
        check("con los pesos nuevos el C da lo mismo que numpy (v3)", diff < 1e-4, f"(máx {diff:.1e})")
        changed = int(((p_v1 >= 0.5) != (p_vN >= 0.5)).sum())
        check("y distinto de v1 (los pesos sí cambiaron)", float(np.abs(p_v1 - p_vN).max()) > 1e-3,
              f"(máx |v3 - v1| {np.abs(p_v1 - p_vN).max():.3f}, decisiones distintas en estas ventanas: {changed})")
        for (name, expected, _), st in zip(cases, steps[1:]):
            same = float(np.abs(np.array(st["probs"]) - np.array(s0["probs"])).max())
            check(f"rechaza {name} ({expected}) y sigue con v3", st["result"] == expected and st["version"] == 3
                  and same == 0.0, f"(dio {st['result']})")

        # desde cero: un paquete inválido deja la v1 de fábrica
        st = run(exe, tmp / "pub.der", dat, 1, [files[0]])[0]
        d1 = float(np.abs(np.array(st["probs"]) - p_v1).max())
        check("sin paquete válido el collar usa la v1 compilada", st["version"] == 1 and d1 < 1e-4)
        # anti-rollback guardado: el mismo v3 vuelve a aplicarse, un v2 no
        st = run(exe, tmp / "pub.der", dat, 3, [write("old.ncm", old), ok])
        check("anti-rollback desde NVS (mín. 3): rechaza v2, acepta v3",
              st[0]["result"] == "rollback" and st[1]["result"] == "ok")

        # Python puro (FunctionGraph) = cryptography
        msg = b"aprobacion de prueba"
        sig = P.sign(msg, priv)
        check("verify_p256 (Python puro) acepta una firma válida", P.verify_p256(msg, sig, pub))
        check("verify_p256 rechaza mensaje cambiado y otra clave",
              not P.verify_p256(msg + b"x", sig, pub) and not P.verify_p256(msg, P.sign(msg, priv2), pub))
        check("verify_p256 sobre el paquete = lo que acepta el collar",
              P.verify_p256(good[:P.HEADER_LEN + P.N_FLOATS * 4], P.parse(good)["signature"], pub)
              and not P.verify_p256(bytes(tampered_h[:P.HEADER_LEN + P.N_FLOATS * 4]), P.parse(good)["signature"], pub))

    ok_n = sum(results.values())
    print(f"\nRESULTADO: {'OK' if ok_n == len(results) else 'FALLA'} ({ok_n}/{len(results)})")
    sys.exit(0 if ok_n == len(results) else 1)


if __name__ == "__main__":
    main()

"""
Cadena OTA del modelo probada en la PC (C del firmware del Master y del collar + mbedtls):
aviso de IoTDA, transferencia ESP-NOW con pérdidas/duplicados/cortes/reinicios, paquetes inválidos,
dos ranuras y cortes de luz durante la escritura. Ver tests_host/model_ota_runner.c.

Uso: MBEDTLS_DIR=<mbedtls con library/libmbedcrypto.a> python tests_host/test_model_ota.py [cnn.json]
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "nube"))
from nicecatch import paquete as P  # noqa: E402

MBED = Path(os.environ.get("MBEDTLS_DIR", "/home/claude/deps/mbedtls"))


def main():
    if not (MBED / "library" / "libmbedcrypto.a").exists():
        print(f"[--] falta mbedtls en {MBED}: se saltea")
        return 0
    cand = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/v3local/out/cnn.json")
    if not cand.exists():
        cand = ROOT / "nube" / "nicecatch" / "cnn.json"
    spec = json.loads(cand.read_text())
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        exe = d / "ota"
        pm, mm = ROOT / "pulsera" / "main", ROOT / "master" / "main"
        subprocess.run(["gcc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", f"-I{pm}", f"-I{mm}",
                        f"-I{MBED / 'include'}", str(ROOT / "tests_host" / "model_ota_runner.c"),
                        str(pm / "model_update.c"), str(pm / "model_rx.c"), str(pm / "model_slots.c"),
                        str(pm / "edge_ai.c"), str(mm / "model_tx.c"), str(mm / "iotda_ota.c"),
                        str(MBED / "library" / "libmbedcrypto.a"), "-lm", "-o", str(exe)], check=True)
        priv, pub = P.new_keypair()
        priv2, _ = P.new_keypair()
        (d / "pub.der").write_bytes(pub)

        def pkg(version, key=priv, fmt_n=None):
            uns = bytearray(P.build_unsigned(spec, version, created=1765300000))
            if fmt_n is not None:
                struct.pack_into("<I", uns, 12, fmt_n)
            return P.attach_signature(bytes(uns), P.sign(bytes(uns), key))

        files = {"v3": pkg(3), "v4": pkg(4), "otra": pkg(5, priv2), "v2": pkg(2), "fmt": pkg(6, fmt_n=2000)}
        for k, v in files.items():
            (d / f"{k}.ncm").write_bytes(v)
        r = subprocess.run([str(exe), str(d / "pub.der")] + [str(d / f"{k}.ncm") for k in ("v3", "v4", "otra", "v2", "fmt")],
                           capture_output=True, text=True)
        print(r.stdout, r.stderr)
        return r.returncode


if __name__ == "__main__":
    sys.exit(main())

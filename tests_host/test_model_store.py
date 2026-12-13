"""
pulsera/main/model_store.c en la PC: dónde queda el modelo del collar después de cargas por USB, OTA y cortes de
luz (auditoría A2, hallazgos 2, 8 y 9). Cada "arranque" es un proceso nuevo del arnés tests_host/model_store_harness.c,
con la partición y la NVS en archivos.

Usa una clave de prueba propia (no la del equipo): genera paquetes v2..v5 firmados con ella. model_store.c se
compila desde una copia idéntica (se verifica el sha256) para que tome el model_pubkey.h de prueba.

Uso: MBEDTLS_DIR=<mbedtls con library/libmbedcrypto.a> python tests_host/test_model_store.py
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MBED = Path(os.environ.get("MBEDTLS_DIR", "/home/claude/deps/mbedtls"))
sys.path.insert(0, str(ROOT / "nube"))

results: dict[str, bool] = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


def main() -> int:
    if not (MBED / "library" / "libmbedcrypto.a").exists():
        print(f"[--] falta mbedtls en {MBED}: se saltea")
        return 0
    from nicecatch import paquete as P
    spec = json.loads((ROOT / "nube" / "nicecatch" / "cnn.json").read_text(encoding="utf-8"))
    pm = ROOT / "pulsera" / "main"
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        priv, pub = P.new_keypair()
        (t / "model_pubkey.h").write_text("#pragma once\n#include <stdint.h>\nstatic const uint8_t MODEL_PUBKEY_DER[%d]"
                                          " = {%s};\n" % (len(pub), ",".join(str(b) for b in pub)))
        for v in (2, 3, 4, 5):
            u = P.build_unsigned(spec, v, created=1765300000)
            (t / f"v{v}.ncm").write_bytes(P.attach_signature(u, P.sign(u, priv)))
        shutil.copy(pm / "model_store.c", t / "model_store.c")
        same = hashlib.sha256((t / "model_store.c").read_bytes()).digest() == \
            hashlib.sha256((pm / "model_store.c").read_bytes()).digest()
        exe = t / "harness"
        subprocess.run(["gcc", "-std=c11", "-O1", "-Wall", "-Wextra", f"-I{t}", f"-I{ROOT / 'tests_host' / 'stubs_store'}",
                        f"-I{pm}", f"-I{MBED / 'include'}", str(ROOT / "tests_host" / "model_store_harness.c"),
                        str(t / "model_store.c"), str(pm / "model_slots.c"), str(pm / "model_update.c"),
                        str(pm / "edge_ai.c"), str(MBED / "library" / "libmbedcrypto.a"), "-lm", "-o", str(exe)],
                       check=True)
        check("model_store.c compilado sin cambios (misma copia que el firmware)", same)

        def run(*args, size="0x8000"):
            out = subprocess.run([str(exe), *map(str, args)], cwd=t, capture_output=True, text=True,
                                 env={**os.environ, "PART_SIZE": size}).stdout
            ver = [ln for ln in out.splitlines() if ln.startswith("MODELO")]
            return ver[-1] if ver else out.strip().splitlines()[-1] if out.strip() else ""

        def ver(line):
            return int(line.split()[1][1:]) if line.startswith("MODELO") else -1

        # 1. USB con v3 y OTA v4 cortada justo después de borrar la ranura destino (hallazgo 2)
        run("reset")
        run("usb", t / "v3.ncm")
        b = run("boot")
        check("USB: arranca con v3", ver(b) == 3, b)
        run("ota", t / "v4.ncm", 0)
        b = run("boot")
        check("USB + OTA v4 cortada al empezar: sigue v3 (antes volvía a la v1 de fábrica)", ver(b) == 3, b)

        # 2. cortes en muchos puntos de la OTA sobre el layout de USB: nunca por debajo de v3
        largo = (t / "v4.ncm").stat().st_size
        bajos = []
        for cut in list(range(0, largo + 8, max(1, largo // 23))) + [largo + 3, largo + 4]:
            run("reset")
            run("usb", t / "v3.ncm")
            run("boot")
            run("ota", t / "v4.ncm", cut)
            v = ver(run("boot"))
            if v not in (3, 4):
                bajos.append((cut, v))
        check("USB + OTA v4 con corte de luz en cualquier punto: arranca con v3 o v4", not bajos, str(bajos[:5]))

        # 3. USB v3 -> OTA v4 completa -> OTA v5 cortada: queda v4; y después v5 completa
        run("reset")
        run("usb", t / "v3.ncm")
        run("ota", t / "v4.ncm")
        b = run("boot")
        check("OTA v4 completa sobre USB: arranca con v4", ver(b) == 4, b)
        run("ota", t / "v5.ncm", 50)
        b = run("boot")
        check("OTA v5 cortada: sigue v4", ver(b) == 4, b)
        run("ota", t / "v5.ncm")
        b = run("boot")
        check("OTA v5 completa: arranca con v5", ver(b) == 5, b)

        # 4. anti-rollback desde NVS: con mínimo 5 guardado, un USB con v3 no se acepta (v1 de fábrica)
        run("usb", t / "v3.ncm")
        b = run("boot")
        check("anti-rollback desde la NVS: USB con v3 cuando el mínimo es 5 -> no se usa", ver(b) == 1 and "MIN 5" in b, b)
        run("ota", t / "v2.ncm")
        b = run("boot")
        check("OTA con una versión vieja (v2): rechazada", ver(b) == 1 and "MIN 5" in b, b)

        # 5. partición de un número impar de sectores (hallazgo 9): las ranuras se alinean a 4 KB
        for size in ("0x9000", "0xB000"):
            run("reset", size=size)
            run("ota", t / "v3.ncm", size=size)
            b = run("boot", size=size)
            check(f"partición de {size}: la OTA escribe y arranca con v3", ver(b) == 3, b)
    ok = all(results.values())
    print(f"\nRESULTADO: {'OK' if ok else 'FALLA'} ({sum(results.values())}/{len(results)})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

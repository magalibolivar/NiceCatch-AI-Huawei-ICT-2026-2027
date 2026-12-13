"""
Aprobación humana de una versión del registro (paso 9 del ciclo de aprendizaje).

La corre la persona que aprueba, en su computadora, con SU clave privada (nunca en el repo, OBS,
FunctionGraph ni ModelArts). Verifica que la versión pasó la compuerta y que los archivos coinciden con
el manifiesto, y escribe en la carpeta de la versión:

  aprobacion.json / aprobacion.sig   -> FunctionGraph solo promueve la versión si esta firma es válida
  paquete_vN.ncm                     -> pesos firmados para el collar (USB hoy, OTA de IoTDA después)

Después hay que subir esos tres archivos a obs://.../modelarts/registro/vN/.

  # una sola vez: crear la clave (la privada queda donde digas; la pública va al firmware y a la función)
  python nube/entrenamiento/aprobar_version.py --nueva-clave ~/.nicecatch/aprobacion.pem

  # aprobar
  python nube/entrenamiento/aprobar_version.py --carpeta registro/v3 --version v3 \
      --clave ~/.nicecatch/aprobacion.pem --por "Magalí Bolivar Cruz" --nota "pasó compuerta y sombra 7 días"
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))

from nicecatch import paquete as P  # noqa: E402
from nicecatch.ciclo import sha256_bytes  # noqa: E402


def write_public(pub_der: bytes) -> list[Path]:
    out = []
    f = HERE.parent / "nicecatch" / "aprobacion_pub.der"
    f.write_bytes(pub_der); out.append(f)
    body = ", ".join(f"0x{b:02x}" for b in pub_der)
    h = ROOT / "pulsera" / "main" / "model_pubkey.h"
    h.write_text("/* GENERADO por nube/entrenamiento/aprobar_version.py --nueva-clave. Clave PÚBLICA de aprobación\n"
                 " * (ECDSA P-256, SubjectPublicKeyInfo DER): el collar solo acepta paquetes firmados con su privada. */\n"
                 "#pragma once\n#include <stdint.h>\n"
                 f"static const uint8_t MODEL_PUBKEY_DER[{len(pub_der)}] = {{{body}}};\n", encoding="utf-8")
    out.append(h)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--nueva-clave", type=Path, help="crea un par de claves; guarda la privada en esta ruta")
    ap.add_argument("--carpeta", type=Path, help="carpeta local de la versión (manifest.json, cnn.json)")
    ap.add_argument("--version", help="vN")
    ap.add_argument("--clave", type=Path, help="clave privada PEM de quien aprueba")
    ap.add_argument("--por", help="nombre de quien aprueba")
    ap.add_argument("--nota", default="")
    a = ap.parse_args(argv)

    if a.nueva_clave:
        if a.nueva_clave.exists():
            sys.exit(f"{a.nueva_clave} ya existe: no la piso")
        if ROOT in a.nueva_clave.resolve().parents:
            sys.exit("la clave privada no puede quedar dentro del repositorio")
        priv, pub = P.new_keypair()
        a.nueva_clave.parent.mkdir(parents=True, exist_ok=True)
        a.nueva_clave.write_bytes(priv)
        a.nueva_clave.chmod(0o600)
        for f in write_public(pub):
            print(f"pública -> {f}")
        print(f"privada -> {a.nueva_clave} (guardala; sin ella no se puede aprobar)")
        return

    if not (a.carpeta and a.version and a.clave and a.por):
        ap.error("faltan --carpeta, --version, --clave o --por")
    manifest_b = (a.carpeta / "manifest.json").read_bytes()
    cnn_b = (a.carpeta / "cnn.json").read_bytes()
    manifest = json.loads(manifest_b)
    if manifest.get("version") != a.version:
        sys.exit(f"el manifiesto es de {manifest.get('version')}, no de {a.version}")
    from nicecatch.ciclo import gate_missing_checks
    missing = gate_missing_checks(manifest)
    if missing:
        sys.exit(f"{a.version} no fue evaluada con la compuerta vigente (faltan {', '.join(missing)}): reentrenar/reevaluar")
    if not (manifest.get("gate") or {}).get("pass"):
        sys.exit(f"{a.version} no pasó la compuerta: no se aprueba")
    if sha256_bytes(cnn_b) != manifest["files"]["cnn.json"]:
        sys.exit("cnn.json no coincide con el manifiesto")
    n = int(a.version.lstrip("v"))
    priv = a.clave.read_bytes()
    uns = P.build_unsigned(json.loads(cnn_b), n)
    pkg = P.attach_signature(uns, P.sign(uns, priv))
    approval = P.approval_record(a.version, manifest_b, cnn_b, pkg, a.por, a.nota)
    sig = P.sign(approval, priv)
    (a.carpeta / f"paquete_{a.version}.ncm").write_bytes(pkg)
    (a.carpeta / "aprobacion.json").write_bytes(approval)
    (a.carpeta / "aprobacion.sig").write_bytes(sig)
    print(approval.decode())
    print(f"Listo: subir aprobacion.json, aprobacion.sig y paquete_{a.version}.ncm a modelarts/registro/{a.version}/")


if __name__ == "__main__":
    main()

"""
Aprueba una versión del modelo (lo corre quien tiene la clave privada, en su computadora).

1. Bajá de OBS  modelarts/registro/vN/manifest.json  y  cnn.json  a una carpeta (p. ej. Descargas\\vN).
2. py aprobar.py --carpeta "%USERPROFILE%\\Downloads\\vN" --version vN --por "Magalí Bolivar Cruz" --nota "..."
3. Subí a OBS, en modelarts/registro/vN/, los tres archivos que crea: aprobacion.json, aprobacion.sig, paquete_vN.ncm

Se niega si la versión no pasó la compuerta VIGENTE (todas las reglas, incluidas la pareada y la anticolapso),
o si cnn.json no coincide con el manifiesto. Muestra el resultado de cada regla antes de firmar y pide confirmación.
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nicecatch_paquete as P  # noqa: E402

REQUIRED_CHECKS = ("sensibilidad", "falsas_alarmas", "por_persona", "caidas_nuevas_perdidas", "sin_colapso",
                   "numpy_igual_mindspore")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--carpeta", type=Path, required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--por", required=True)
    ap.add_argument("--nota", default="")
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    found = [p for p in (home / "Downloads" / "NiceCatch-clave" / "aprobacion_privada.pem",
                         home / "NiceCatch-clave" / "aprobacion_privada.pem") if p.exists()]
    ap.add_argument("--clave", type=Path, default=found[0] if found else home / "NiceCatch-clave" / "aprobacion_privada.pem")
    a = ap.parse_args()
    mb = (a.carpeta / "manifest.json").read_bytes()
    cb = (a.carpeta / "cnn.json").read_bytes()
    m = json.loads(mb)
    if m.get("version") != a.version:
        sys.exit(f"El manifiesto es de {m.get('version')}, no de {a.version}.")
    checks = {c["regla"]: c for c in (m.get("gate") or {}).get("checks", [])}
    print(f"Versión {a.version} — compuerta:")
    for r in REQUIRED_CHECKS:
        c = checks.get(r)
        print(f"  [{'OK' if c and c['ok'] else ('FALTA' if not c else 'NO')}] {r}: {c['detalle'] if c else 'no evaluada'}")
    missing = [r for r in REQUIRED_CHECKS if r not in checks]
    if missing:
        sys.exit("No se puede aprobar: fue evaluada con una compuerta anterior. Hay que reentrenar/reevaluar.")
    if not m["gate"].get("pass") or not all(checks[r]["ok"] for r in REQUIRED_CHECKS):
        sys.exit("No se puede aprobar: no pasó la compuerta.")
    if hashlib.sha256(cb).hexdigest() != m["files"]["cnn.json"]:
        sys.exit("cnn.json no coincide con el manifiesto (sha256).")
    if input(f"\n¿Aprobás {a.version} como {a.por}? Escribí SI para firmar: ").strip().upper() != "SI":
        sys.exit("No se firmó nada.")
    priv = a.clave.read_bytes()
    n = int(a.version.lstrip("v"))
    uns = P.build_unsigned(json.loads(cb), n)
    pkg = P.attach_signature(uns, P.sign(uns, priv))
    rec = P.approval_record(a.version, mb, cb, pkg, a.por, a.nota)
    (a.carpeta / f"paquete_{a.version}.ncm").write_bytes(pkg)
    (a.carpeta / "aprobacion.json").write_bytes(rec)
    (a.carpeta / "aprobacion.sig").write_bytes(P.sign(rec, priv))
    print(f"\nListo. Subí a OBS modelarts/registro/{a.version}/: aprobacion.json, aprobacion.sig, paquete_{a.version}.ncm")


if __name__ == "__main__":
    main()

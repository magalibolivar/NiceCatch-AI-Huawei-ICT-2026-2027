"""
Arma la dependencia privada de FunctionGraph con el SDK de OBS (esdk-obs-python), que
usan nicecatch/escalation.py (ObsStore) y nicecatch/history.py (ObsHistory).

numpy no hace falta: viene con el runtime Python3.10 de FunctionGraph (1.24.2).

Salida: nube/dist/dependencias/esdk-obs-python310.zip, con los paquetes en la raíz del zip
(como pide FunctionGraph: "zip -rq x.zip *" dentro de site-packages).

  - pycryptodome, requests y sus dependencias: ruedas binarias para Linux x86_64 / CPython 3.10.
  - esdk-obs-python y crcmod: se instalan desde el código fuente sin compilar nada para el
    runtime (crcmod usa su versión en Python puro si no encuentra la extensión en C).

Necesita pip e Internet (PyPI). Uso: python nube/despliegue/build_dependencias.py [--python-version 3.10]
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

NUBE = Path(__file__).resolve().parent.parent
SALIDA = NUBE / "dist" / "dependencias"

BINARIOS = ["pycryptodome", "requests"]
FUENTE = ["esdk-obs-python", "crcmod"]


def pip(*args: str) -> None:
    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-compile", *args]
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)


def build(python_version: str = "3.10", out: Path | None = None) -> Path:
    tag = python_version.replace(".", "")
    out = out or SALIDA / f"esdk-obs-python{tag}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "site"
        pip("--target", str(target), "--platform", "manylinux2014_x86_64", "--implementation", "cp",
            "--python-version", python_version, "--only-binary=:all:", *BINARIOS)
        pip("--target", str(target), "--no-deps", "--no-binary", "crcmod", *FUENTE)
        # extensiones compiladas para el Python de esta PC: no sirven en el runtime
        for so in target.rglob("*.so"):
            if f"cpython-{tag}" not in so.name and "abi3" not in so.name:
                so.unlink()
        for junk in list(target.rglob("__pycache__")) + list(target.glob("bin")):
            shutil.rmtree(junk, ignore_errors=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(target.rglob("*")):
                if p.is_file():
                    z.write(p, str(p.relative_to(target)))
    print(f"Listo: {out} ({out.stat().st_size // 1024} KB)")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--python-version", default="3.10", help="versión del runtime de FunctionGraph (3.10)")
    ap.add_argument("--out", type=Path, help="zip de salida")
    args = ap.parse_args(argv)
    build(args.python_version, args.out)


if __name__ == "__main__":
    main()

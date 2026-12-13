"""
Genera la clave de APROBACIÓN de NiceCatch (ECDSA P-256). Se corre UNA vez, en la computadora de quien aprueba.

  py generar_clave.py

- La clave PRIVADA queda en una carpeta tuya (por defecto %USERPROFILE%\\NiceCatch-clave\\). Nunca la subas al
  repositorio, a OBS, a Drive ni la pegues en un chat. Hacé una copia en un pendrive guardado.
- Imprime la clave PÚBLICA (base64). Esa sí se puede compartir: va al firmware del collar y a FunctionGraph.
"""
import base64
import os
import sys
from pathlib import Path


def inside_repo_or_cloud(p: Path) -> str | None:
    for parent in [p, *p.parents]:
        if (parent / ".git").exists() or ((parent / "pulsera").is_dir() and (parent / "nube").is_dir()):
            return f"está dentro del repositorio ({parent})"
    low = str(p).lower()
    for word in ("onedrive", "google drive", "dropbox", "icloud", "mega"):
        if word in low:
            return f"está en una carpeta que se sincroniza con la nube ({word})"
    return None


def main():
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
    except ImportError:
        sys.exit("Falta la librería: corré  py -m pip install cryptography  y volvé a intentar.")
    default = Path(os.environ.get("USERPROFILE") or Path.home()) / "NiceCatch-clave"
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else default
    problem = inside_repo_or_cloud(folder.resolve())
    if problem:
        sys.exit(f"No guardo la clave privada ahí: {problem}. Elegí otra carpeta (p. ej. {default}).")
    priv_path = folder / "aprobacion_privada.pem"
    if priv_path.exists():
        sys.exit(f"Ya existe {priv_path}: no la piso. Si la perdiste o se filtró, avisá al equipo antes de crear otra.")
    folder.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    priv_path.write_bytes(pem)
    try:
        os.chmod(priv_path, 0o600)
    except OSError:
        pass
    pub = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    (folder / "aprobacion_publica.der").write_bytes(pub)
    b64 = base64.b64encode(pub).decode()
    (folder / "aprobacion_publica_base64.txt").write_text(b64 + "\n", encoding="utf-8")
    print(f"\nClave PRIVADA guardada en: {priv_path}\n  -> NO la compartas. Hacé una copia en un pendrive.\n")
    print("Clave PÚBLICA (esta sí se comparte; pegala en el chat o en el repo):\n")
    print(b64)
    print(f"\n(También quedó en {folder / 'aprobacion_publica_base64.txt'})")


if __name__ == "__main__":
    main()

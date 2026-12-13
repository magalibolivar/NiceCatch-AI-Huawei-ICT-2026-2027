"""
Arma los paquetes para subir a Huawei Cloud en nube/dist/:

  dist/functiongraph.zip     código de la función (index.py + nicecatch/)
  dist/modelarts/model/      carpeta para subir a OBS y crear el modelo en ModelArts
  dist/modelarts_entrenamiento/  código del trabajo de entrenamiento de la red (MindSpore)

Uso: python nube/make_packages.py
"""
import shutil
import zipfile
from pathlib import Path

NUBE = Path(__file__).resolve().parent
DIST = NUBE / "dist"
PKG = NUBE / "nicecatch"


TRAINING_MODULES = ("__init__.py", "policy.py", "predictor.py", "features.py", "window.py", "cnn.py", "ciclo.py")


def package_files():
    return [p for p in PKG.rglob("*") if p.is_file() and "__pycache__" not in p.parts]


def main():
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()

    with zipfile.ZipFile(DIST / "functiongraph.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.write(NUBE / "functiongraph" / "index.py", "index.py")
        for p in package_files():
            z.write(p, str(p.relative_to(NUBE)))

    model_dir = DIST / "modelarts" / "model"
    model_dir.mkdir(parents=True)
    shutil.copy(NUBE / "modelarts" / "config.json", model_dir)
    shutil.copy(NUBE / "modelarts" / "customize_service.py", model_dir)
    shutil.copy(PKG / "model.json", model_dir)
    for p in package_files():
        dest = model_dir / p.relative_to(NUBE)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(p, dest)

    # Código del trabajo de entrenamiento de ModelArts: solo lo que usa (sin agente, sin pesos viejos).
    train_dir = DIST / "modelarts_entrenamiento"
    (train_dir / "entrenamiento").mkdir(parents=True)
    for src in (NUBE / "entrenamiento" / "train_cnn_mindspore.py", NUBE / "entrenamiento" / "train_model.py",
                NUBE / "entrenamiento" / "umbrales.py", NUBE / "entrenamiento" / "linea_base_v1.npz",
                NUBE / "entrenamiento" / "arranque_modelarts.py",
                NUBE.parent / "modelo" / "state_machine.py", NUBE.parent / "dataset" / "propio_to_nicecatch.py"):
        shutil.copy(src, train_dir / "entrenamiento")
    (train_dir / "nicecatch").mkdir()
    for name in TRAINING_MODULES:
        shutil.copy(PKG / name, train_dir / "nicecatch" / name)

    print(f"Listo:\n  {DIST / 'functiongraph.zip'}\n  {model_dir}\n  {train_dir} "
          "(archivo de arranque: entrenamiento/arranque_modelarts.py)")


if __name__ == "__main__":
    main()

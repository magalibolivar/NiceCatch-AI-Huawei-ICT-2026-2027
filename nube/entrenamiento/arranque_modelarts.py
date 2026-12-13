"""Arranque del entrenamiento en ModelArts (LA-Sao Paulo1).

En Sao Paulo la imagen predefinida de MindSpore solo tiene flavors con GPU y no hay ninguno
público; con CPU solo están las imágenes de PyTorch. Por eso el trabajo usa la imagen
pytorch_1.12.1 (Python 3.9) e instala MindSpore 2.0.0 (CPU) antes de entrenar.
Archivo de arranque: entrenamiento/arranque_modelarts.py (los argumentos pasan tal cual)."""
import os
import runpy
import subprocess
import sys

MIRRORS = [None, "https://repo.huaweicloud.com/repository/pypi/simple",
           "https://mirrors.huaweicloud.com/repository/pypi/simple"]


def ensure_mindspore():
    try:
        import mindspore  # noqa: F401
        return
    except ImportError:
        pass
    for mirror in MIRRORS:
        cmd = [sys.executable, "-m", "pip", "install", "--no-cache-dir", "mindspore==2.0.0", "pillow<10", "numpy<2"]
        if mirror:
            cmd += ["-i", mirror, "--trusted-host", mirror.split("/")[2]]
        print("instalando MindSpore:", " ".join(cmd), flush=True)
        if subprocess.run(cmd).returncode == 0:
            return
    sys.exit("no se pudo instalar MindSpore")


if __name__ == "__main__":
    ensure_mindspore()
    here = os.path.dirname(os.path.abspath(__file__))
    sys.argv[0] = os.path.join(here, "train_cnn_mindspore.py")
    sys.path.insert(0, here)
    runpy.run_path(sys.argv[0], run_name="__main__")

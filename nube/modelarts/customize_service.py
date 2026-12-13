# coding:utf-8
"""
Servicio en tiempo real de ModelArts para NiceCatch.

Motor: PyTorch con Python 3.7 (config.json). Se usa solo como entorno de Python 3.7+: el
modelo no es de PyTorch. Antes era Scikit_Learn con python3.6, que ModelArts marca como
"unavailable soon" y donde nicecatch no importa (usa sintaxis de Python 3.7+).

Paquete que se sube a OBS (carpeta "model/"):
  model/config.json
  model/customize_service.py      (este archivo)
  model/model.json                (copia de nicecatch/model.json)
  model/nicecatch/             (el paquete entero)

Pedido:   {"window": {<línea {"type":"window",...} del Master>}}
          o {"windows": [ ... ]} para varias.
Respuesta: {"probability": 0.97, "threshold": 0.5, "decision": {...}}
           o {"results": [ ... ]} para varias.

El modelo se evalúa con nicecatch/predictor.py (solo numpy), así que no
depende de la versión de scikit-learn del entorno de ModelArts.
"""

import json
import os
import sys

try:  # motor PyTorch (config.json)
    from model_service.pytorch_model_service import PTServingBaseService as _Base
except ImportError:  # otros motores de ModelArts
    from model_service.python_model_service import XgSklServingBaseService as _Base

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
from nicecatch import analyze_window_message, get_model  # noqa: E402


class UserService(_Base):

    def __init__(self, model_name, model_path):
        # No se llama al constructor base: cargaría un modelo de PyTorch que no existe.
        self.model_name = model_name
        self.model_path = model_path
        get_model()  # carga model.json una sola vez, al arrancar el servicio

    def _preprocess(self, data):
        if isinstance(data, (bytes, str)):
            data = json.loads(data)
        if "windows" in data:
            return list(data["windows"])
        return [data["window"]]

    def _inference(self, data):
        # Se reemplaza la inferencia por defecto porque el modelo no es un
        # pickle de scikit-learn: es nicecatch/model.json (ver arriba).
        return [analyze_window_message(w) for w in data]

    def _postprocess(self, data):
        threshold = get_model().threshold
        out = [{"probability": r["decision"]["probability"], "threshold": threshold,
                "decision": r["decision"], "window_id": r["window_id"], "error": r["error"]} for r in data]
        return out[0] if len(out) == 1 else {"results": out}

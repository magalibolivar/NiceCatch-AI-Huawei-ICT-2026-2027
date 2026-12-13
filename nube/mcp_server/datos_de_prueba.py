"""
Datos de PRUEBA para conectar Nexent al servidor MCP sin tocar OBS: una semana inventada que termina hoy
(2 impactos descartados, 1 caída atendida por «Hija» a los 45 s, 1 SOS que escaló al segundo contacto y
cortes de enlace). Sirven para probar la conexión; NO son datos reales y no van al video ni al Template.

  python nube/mcp_server/datos_de_prueba.py CARPETA
  -> CARPETA/nicecatch_historial.jsonl y CARPETA/nicecatch_incidentes.json
"""
import json
import sys
import time
from pathlib import Path

NUBE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE / "tests"))

import test_agente as T  # noqa: E402
from nicecatch.history import JsonlHistory  # noqa: E402


def main(carpeta: str) -> None:
    out = Path(carpeta)
    out.mkdir(parents=True, exist_ok=True)
    hist = out / "nicecatch_historial.jsonl"
    if hist.exists():
        hist.unlink()
    T.T0 = time.time()  # la semana termina ahora
    w = T.build_week(JsonlHistory(hist))
    (out / "nicecatch_incidentes.json").write_text(json.dumps(w["esc"].store.load(), ensure_ascii=False),
                                                    encoding="utf-8")
    print(f"Datos de prueba en {out} (una semana que termina hoy; no son datos reales)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")

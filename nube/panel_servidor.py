"""
Servidor del panel web de NiceCatch para una máquina chica (ECS de Huawei Cloud o cualquier servidor).

Sirve SOLO las rutas /panel (la página y su API) con el mismo código que la función de FunctionGraph
(functiongraph/index.py -> _panel_http), leyendo los mismos datos de OBS. Las alertas, el escalamiento
y el bot siguen corriendo en FunctionGraph; este proceso no avisa a nadie.

Por qué existe: en Huawei Cloud el API Gateway compartido ya no está disponible para cuentas nuevas y el
dedicado se cobra por hora; un servidor chico con el dominio de Mati y HTTPS (Caddy) es más barato.

Variables de entorno (las mismas que en la función; ver despliegue/config/functiongraph.json):
  OBS_BUCKET, OBS_SERVER, OBS_AK, OBS_SK   datos en OBS (usuario IAM con acceso solo a ese bucket)
  NICECATCH_CONTACTS, NICECATCH_TITULAR, NICECATCH_PERSONA, NICECATCH_TZ
  PANEL_HOST (por defecto 127.0.0.1), PANEL_PORT (por defecto 8080): detrás de Caddy, que pone el HTTPS

Uso:  python nube/panel_servidor.py      (o como servicio de systemd, ver docs/PANEL_WEB.md)
"""
from __future__ import annotations

import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

AQUI = Path(__file__).resolve().parent
for p in (AQUI, AQUI / "functiongraph"):  # en el repo; en el zip de la función, index.py y nicecatch/ van juntos
    sys.path.insert(0, str(p))

import index  # noqa: E402

MAX_CUERPO = 64 * 1024


class Contexto:
    """Lo mismo que le da FunctionGraph a la función, pero desde variables de entorno."""

    def getUserData(self, key, default=None):  # noqa: N802 (nombre de la API de FunctionGraph)
        return os.environ.get(key, default)


CTX = Contexto()


class Manejador(BaseHTTPRequestHandler):
    server_version = "NiceCatch"
    sys_version = ""

    def _atender(self):
        url = urlsplit(self.path)
        if not (url.path == "/panel" or url.path.startswith("/panel/")):
            self.send_response(302 if url.path in ("", "/") else 404)
            if url.path in ("", "/"):
                self.send_header("Location", "/panel/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        largo = int(self.headers.get("Content-Length") or 0)
        if largo > MAX_CUERPO:
            self.send_response(413)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        evento = {"httpMethod": self.command, "path": url.path, "queryStringParameters": dict(parse_qsl(url.query)),
                  "headers": dict(self.headers.items()), "body": self.rfile.read(largo).decode("utf-8") if largo else "",
                  "isBase64Encoded": False}
        try:
            resp = index._panel_http(evento, CTX)
        except Exception as exc:  # nunca mostrar detalles internos
            print(f"error panel: {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
            resp = {"statusCode": 500, "headers": {"Content-Type": "application/json"}, "body": '{"error":"interno"}'}
        cuerpo = resp["body"].encode("utf-8")
        self.send_response(resp["statusCode"])
        for k, v in resp["headers"].items():
            self.send_header(k, v)
        self.send_header("Strict-Transport-Security", "max-age=31536000")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    do_GET = do_POST = do_PUT = _atender

    def log_message(self, fmt, *args):  # sin la URL: el link de entrada no viaja en la URL, pero por las dudas
        print(f"{self.command} {urlsplit(self.path).path.split('/entrar')[0]} -> {args[1] if len(args) > 1 else ''}",
              file=sys.stderr)


def main():
    host, port = os.environ.get("PANEL_HOST", "127.0.0.1"), int(os.environ.get("PANEL_PORT", "8080"))
    print(f"Panel de NiceCatch en http://{host}:{port}/panel/", file=sys.stderr)
    HTTPServer((host, port), Manejador).serve_forever()  # un pedido a la vez: el estado es un JSON en OBS


if __name__ == "__main__":
    main()

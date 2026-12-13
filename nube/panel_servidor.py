"""
Servidor del panel web de NiceCatch para una máquina chica (ECS de Huawei Cloud o cualquier servidor).

Sirve dos cosas en el mismo dominio:
  /           la landing (carpeta web/ del repo: index.html, app.js y assets/), archivos estáticos;
  /panel...   el panel web y su API, con el mismo código que la función de FunctionGraph
              (functiongraph/index.py -> _panel_http), leyendo los mismos datos de OBS.
Las alertas, el escalamiento y el bot siguen corriendo en FunctionGraph; este proceso no avisa a nadie.
Detrás de Caddy, lo estático también lo puede servir Caddy directo (ver docs/PANEL_WEB.md).

Por qué existe: en Huawei Cloud el API Gateway compartido ya no está disponible para cuentas nuevas y el
dedicado se cobra por hora; un servidor chico con el dominio de Mati y HTTPS (Caddy) es más barato.

Variables de entorno (las mismas que en la función; ver despliegue/config/functiongraph.json):
  OBS_BUCKET, OBS_SERVER, OBS_AK, OBS_SK   datos en OBS (usuario IAM con acceso solo a ese bucket)
  NICECATCH_CONTACTS, NICECATCH_TITULAR, NICECATCH_PERSONA, NICECATCH_TZ
  PANEL_HOST (por defecto 127.0.0.1), PANEL_PORT (por defecto 8080): detrás de Caddy, que pone el HTTPS
  WEB_DIR (por defecto la carpeta web/ del repo): la landing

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
WEB_DIR = Path(os.environ.get("WEB_DIR") or AQUI.parent / "web").resolve()
TIPOS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml",
         ".webp": "image/webp", ".mp4": "video/mp4", ".ico": "image/x-icon"}
CSP_WEB = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
           "font-src https://fonts.gstatic.com; img-src 'self' data:; media-src 'self'; connect-src 'self'; "
           "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


def archivo_web(ruta: str) -> Path | None:
    """El archivo de la landing para esa ruta, o None. Solo dentro de WEB_DIR y con extensiones conocidas."""
    rel = "index.html" if ruta in ("", "/") else ruta.lstrip("/")
    if any(parte in ("", ".", "..") or parte.startswith(".") for parte in rel.split("/")):
        return None
    f = (WEB_DIR / rel).resolve()
    if WEB_DIR not in f.parents or f.suffix.lower() not in TIPOS or not f.is_file():
        return None
    return f


class Contexto:
    """Lo mismo que le da FunctionGraph a la función, pero desde variables de entorno."""

    def getUserData(self, key, default=None):  # noqa: N802 (nombre de la API de FunctionGraph)
        return os.environ.get(key, default)


CTX = Contexto()


class Manejador(BaseHTTPRequestHandler):
    server_version = "NiceCatch"
    sys_version = ""

    def _estatico(self, ruta: str):
        """Landing: GET/HEAD de archivos de web/, con Range para que los videos anden en Safari."""
        f = archivo_web(ruta) if self.command in ("GET", "HEAD") else None
        if f is None:
            self.send_response(404 if self.command in ("GET", "HEAD") else 405)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        datos = f.read_bytes()
        total, inicio, fin, estado = len(datos), 0, len(datos) - 1, 200
        rango = self.headers.get("Range") or ""
        if rango.startswith("bytes=") and "," not in rango:
            a, _, b = rango[6:].partition("-")
            try:
                if a:
                    inicio, fin = int(a), (int(b) if b else total - 1)
                else:
                    inicio, fin = max(0, total - int(b)), total - 1
                fin = min(fin, total - 1)
                if inicio > fin:
                    raise ValueError
                estado = 206
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{total}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        cuerpo = datos[inicio:fin + 1]
        self.send_response(estado)
        self.send_header("Content-Type", TIPOS[f.suffix.lower()])
        self.send_header("Accept-Ranges", "bytes")
        if estado == 206:
            self.send_header("Content-Range", f"bytes {inicio}-{fin}/{total}")
        self.send_header("Cache-Control", "no-cache" if f.suffix in (".html", ".js") else "public, max-age=86400")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if f.suffix == ".html":
            self.send_header("Content-Security-Policy", CSP_WEB)
            self.send_header("X-Frame-Options", "DENY")
        self.send_header("Strict-Transport-Security", "max-age=31536000")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(cuerpo)

    def _atender(self):
        url = urlsplit(self.path)
        if not (url.path == "/panel" or url.path.startswith("/panel/")):
            self._estatico(url.path)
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

    do_GET = do_POST = do_PUT = do_HEAD = _atender

    def log_message(self, fmt, *args):  # sin la URL: el link de entrada no viaja en la URL, pero por las dudas
        print(f"{self.command} {urlsplit(self.path).path.split('/entrar')[0]} -> {args[1] if len(args) > 1 else ''}",
              file=sys.stderr)


def main():
    host, port = os.environ.get("PANEL_HOST", "127.0.0.1"), int(os.environ.get("PANEL_PORT", "8080"))
    print(f"NiceCatch: landing en http://{host}:{port}/ y panel en http://{host}:{port}/panel/", file=sys.stderr)
    HTTPServer((host, port), Manejador).serve_forever()  # un pedido a la vez: el estado es un JSON en OBS


if __name__ == "__main__":
    main()

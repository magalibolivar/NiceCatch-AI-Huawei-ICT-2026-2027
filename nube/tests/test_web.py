"""
Pruebas de la landing (carpeta web/) y del servidor que la publica junto al panel (nube/panel_servidor.py).
Sin red ni Huawei Cloud: levanta el servidor en un puerto libre de esta máquina.

  1. La página: todos los archivos que nombra existen; no quedan referencias al lienzo de diseño
     (/_blob/, .dc.html) ni textos a completar; los botones del panel van a /panel/.
  2. app.js: la plantilla usa solo lo que el motor entiende ({{a.b}}, sc-for, sc-if, onClick).
  3. Servidor: / da la landing con CSP; los videos responden a Range (206) para Safari; nada fuera de
     web/ (../, archivos ocultos, extensiones raras); POST a la landing no; /panel/ sigue siendo el panel
     y su API sin sesión da 401.

Uso: python nube/tests/test_web.py
"""
import http.client
import os
import re
import sys
import threading
from http.server import HTTPServer
from pathlib import Path

NUBE = Path(__file__).resolve().parent.parent
WEB = NUBE.parent / "web"
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE / "functiongraph"))
for k in ("NICECATCH_CONTACTS", "TELEGRAM_CHAT_ID", "OBS_BUCKET", "NICECATCH_TITULAR", "NICECATCH_PANEL_URL"):
    os.environ.pop(k, None)
os.environ["NICECATCH_PANEL_FILE"] = str(Path(os.environ.get("TMPDIR", "/tmp")) / "nicecatch_panel_test_web.json")

import panel_servidor as PS  # noqa: E402

results = {}


def check(name, cond, detail=""):
    results[name] = bool(cond)
    print(f"[{'OK' if cond else 'FALLA'}] {name} {detail if not cond else ''}")


def test_pagina():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    js = (WEB / "app.js").read_text(encoding="utf-8")
    refs = set(re.findall(r'(?:src|poster|href)="((?:assets/)[^"]+|app\.js)"', html))
    faltan = [r for r in refs if not (WEB / r).is_file()]
    check("página: los archivos que nombra existen", refs and not faltan, str(faltan))
    check("página: sin restos del lienzo (/_blob/, .dc.html)", "/_blob/" not in html and ".dc.html" not in html)
    check("página: sin textos a completar entre corchetes", not re.findall(r"\[[A-ZÁÉÍÓÚ ]{4,}\]", html + js))
    check("página: los botones de acceso van al panel real", 'href="/panel/"' in html)
    check("página: contacto al mail del equipo", html.count('href="mailto:contacto.nicecatch@gmail.com"') >= 2)
    check("página: sin scripts en línea (CSP sin unsafe-inline para scripts)",
          not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html))
    check("página: sin menciones a «hecho con IA» en los videos", not re.search(r"generad[oa] con IA|Kling", html + js, re.I))
    usos = set(re.findall(r"<(sc-[a-z]+)", html))
    check("plantilla: solo usa sc-for y sc-if", usos <= {"sc-for", "sc-if"}, str(usos))
    raros = [m for m in re.findall(r"\{\{([^}]*)\}\}", html) if not re.fullmatch(r"\s*[A-Za-z_][\w.]*\s*", m)]
    check("plantilla: solo {{a.b}} (sin expresiones)", not raros, str(raros[:3]))
    check("accesibilidad: link para saltar al contenido y <main>", 'href="#contenido"' in html and '<main id="contenido"' in html)
    check("accesibilidad: el menú dice qué controla y se cierra con Escape",
          'aria-controls="lp-menu"' in html and 'id="lp-menu"' in html and '"Escape"' in js)
    check("accesibilidad: con «menos movimiento» los videos arrancan en pausa", "prefers-reduced-motion: reduce)\").matches" in js)
    en = (WEB / "en.js").read_text(encoding="utf-8")
    check("inglés: la landing está completa (sin aviso de «incompleta»)", "notaEn: false" in js and "EN_TEXTOS" in en
          and '<script src="en.js"></script>' in html)
    check("app.js: trae el motor y el componente", "class DCLogic" in js and "class Component extends DCLogic" in js)


def pedir(port, metodo, ruta, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(metodo, ruta, headers=headers or {})
    r = c.getresponse()
    cuerpo = r.read()
    c.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, cuerpo


def test_servidor():
    srv = HTTPServer(("127.0.0.1", 0), PS.Manejador)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        st, h, body = pedir(port, "GET", "/")
        check("servidor: / da la landing", st == 200 and b"<template id=\"lp\">" in body and h["content-type"].startswith("text/html"))
        check("servidor: la landing trae CSP y X-Frame-Options",
              "script-src 'self'" in h.get("content-security-policy", "") and h.get("x-frame-options") == "DENY")
        st, h, _ = pedir(port, "GET", "/app.js")
        check("servidor: app.js como JavaScript", st == 200 and h["content-type"].startswith("text/javascript"))
        total = (WEB / "assets" / "casa.mp4").stat().st_size
        st, h, body = pedir(port, "GET", "/assets/casa.mp4", {"Range": "bytes=0-99"})
        check("servidor: video con Range da 206 y el trozo pedido",
              st == 206 and len(body) == 100 and h.get("content-range") == f"bytes 0-99/{total}", f"{st} {h.get('content-range')}")
        st, h, _ = pedir(port, "HEAD", "/assets/casa.mp4")
        check("servidor: HEAD del video dice el tamaño y que acepta rangos",
              st == 200 and h.get("content-length") == str(total) and h.get("accept-ranges") == "bytes")
        malos = ["/../nube/panel_servidor.py", "/assets/../../README.md", "/%2e%2e/README.md", "/.git/config",
                 "/assets/.oculto.png", "/index.py", "/no-existe.html"]
        res = {r: pedir(port, "GET", r)[0] for r in malos}
        check("servidor: nada fuera de web/ ni archivos ocultos o raros", all(v == 404 for v in res.values()), str(res))
        check("servidor: POST a la landing no", pedir(port, "POST", "/")[0] == 405)
        st, h, body = pedir(port, "GET", "/panel/")
        check("servidor: /panel/ sigue siendo el panel", st == 200 and b"NiceCatch" in body and b"<template id=\"lp\">" not in body)
        check("servidor: la API del panel sin sesión da 401", pedir(port, "GET", "/panel/api/yo")[0] == 401)
    finally:
        srv.shutdown()


if __name__ == "__main__":
    test_pagina()
    test_servidor()
    ok = sum(results.values())
    print(f"\nRESULTADO: {'OK' if ok == len(results) else 'HAY FALLAS'} ({ok}/{len(results)})")
    sys.exit(0 if ok == len(results) else 1)

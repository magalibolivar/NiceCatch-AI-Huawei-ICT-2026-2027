"""
Pruebas de la demo sin hardware (demo/).

1. Corre exportar_demo.py sobre FallAllD (en una carpeta temporal: no toca demo/data) y valida
   el esquema de cada ejemplo y que cada caso sea lo que dice (a: caída que las reglas descartan
   y la IA detecta; b: actividad cotidiana que la IA marca; c: caída que confirman las reglas;
   d: actividad cotidiana sin alerta; e: caída sin ventana de la máquina que el segundo disparador rescata),
   con probabilidades held-out. Decide la red (v1); los árboles son la línea base.
2. Que la decisión guardada sea la de nube/nicecatch/policy.py decide().
3. Que ejemplos.js tenga lo mismo que los .json.
4. El modelo ajustado (opcional): un arreglo por ventana de FallAllD y una lista por toma propia
   con el veredicto de modelo/comparar_versiones.py.
5. --propio con tomas armadas a partir de FallAllD (como modelo/test_propio.py).
6. Los datos que están en demo/data (si hay) cumplen el esquema.
7. demo.js y data/ejemplos.js parsean (node --check, si hay node) y, si hay Playwright con
   Chrome/Chromium, la página abre desde file:// sin errores y muestra las tarjetas; el modo
   presentación recorre los 4 pasos; el cronómetro corre; una ventana «en vivo» del Master se muestra.
8. La red del navegador (nicecatch_cnn.js) da lo mismo que la de la nube (verificar_red_js.py).

Uso: python demo/test_demo.py [npz de FallAllD]
     (por defecto dataset/convertido/fallalld_neck_full_100hz.npz o la variable NICECATCH_FALLALLD)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "modelo"))

import exportar_demo as X  # noqa: E402
from nicecatch.policy import decide  # noqa: E402

results: dict[str, bool] = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


# ---------------------------------------------------------------- esquema
def validar(e: dict) -> list[str]:
    err = []

    def need(d, keys, where):
        for k in keys:
            if k not in d:
                err.append(f"{where}: falta '{k}'")

    need(e, ["schema", "id", "caso", "titulo", "resumen", "fuente", "verdad", "senal", "derivadas", "canales_red",
             "maquina_estados", "ia", "decisiones"], e.get("id", "?"))
    if err:
        return err
    if e["schema"] != X.SCHEMA:
        err.append(f"schema {e['schema']}")
    if e["caso"] not in "abcde":
        err.append(f"caso {e['caso']}")
    if e["caso"] == "e":
        return err + validar_e(e)
    f = e["fuente"]
    need(f, ["tipo", "texto", "impacto_muestra"], "fuente")
    if f.get("tipo") == "fallalld":
        need(f, ["sujeto", "actividad", "actividad_es", "indice_ensayo"], "fuente")
        if "todavía no es nuestro collar" not in f.get("texto", ""):
            err.append("fuente: falta aclarar que FallAllD no es nuestro collar")
    elif f.get("tipo") == "propio":
        need(f, ["toma", "participante", "etiqueta"], "fuente")
    else:
        err.append(f"fuente.tipo {f.get('tipo')}")
    s = np.asarray(e["senal"]["muestras"], float)
    if s.shape != (400, 6) or e["senal"]["pre"] != 150 or e["senal"]["hz"] != 100:
        err.append(f"senal {s.shape}")
    for k in ("svm_g", "giro_dps", "inclinacion_deg", "vertical_g"):
        if len(e["derivadas"].get(k, [])) != 400:
            err.append(f"derivadas.{k}")
    ch = np.asarray(e["canales_red"]["valores"], float)
    if ch.shape != (4, 200) or e["canales_red"]["nombres"] != ["svm_g", "gyro_dps", "tilt_deg", "vertical_g"]:
        err.append(f"canales_red {ch.shape}")
    if not np.isfinite(s).all() or not np.isfinite(ch).all():
        err.append("valores no finitos")
    # el módulo graficado sale de la señal
    if abs(np.sqrt((s[:, :3] ** 2).sum(1)).max() - max(e["derivadas"]["svm_g"])) > 1e-2:
        err.append("derivadas.svm_g no coincide con la señal")
    ms = e["maquina_estados"]
    if ms["resultado"] not in ("fall_confirmed", "false_alarm_not_still"):
        err.append(f"maquina_estados.resultado {ms['resultado']}")
    if ms["confirmada"] != all(r["cumple"] for r in ms["reglas"]) or len(ms["reglas"]) != 3:
        err.append("maquina_estados.reglas no explica el resultado")
    ia = e["ia"]
    if ia.get("decide") != "red":
        err.append("ia.decide (tiene que decidir la red, como la nube)")
    for k in ("arboles", "red", "promedio"):
        if not 0 <= ia[k] <= 1:
            err.append(f"ia.{k}={ia[k]}")
        if k != "promedio" and ia["origen"][k] not in X.ORIGEN_TXT:
            err.append(f"ia.origen.{k}")
    if abs(ia["promedio"] - (ia["arboles"] + ia["red"]) / 2) > 1e-3:
        err.append("ia.promedio")
    if not isinstance(ia["held_out"], bool):
        err.append("ia.held_out")
    if ia["ajustado"] is not None and not 0 <= ia["ajustado"]["prob"] <= 1:
        err.append("ia.ajustado.prob")
    d = e["decisiones"]
    need(d, ["reglas", "ia_actual", "ia_ajustada", "politica_final", "politica_ajustada", "collar_sin_internet"],
         "decisiones")
    if err:
        return err
    # misma decisión que la política del sistema
    pol = decide(ia[ia["decide"]], ms["resultado"], ia["umbral"])
    if pol.action != d["politica_final"]["action"] or pol.notify != d["politica_final"]["alerta"]:
        err.append(f"politica_final {d['politica_final']['action']} != decide() {pol.action}")
    if d["reglas"]["alerta"] != ms["confirmada"]:
        err.append("decisiones.reglas")
    if (d["ia_ajustada"] is None) != (ia["ajustado"] is None) or \
            (d["politica_ajustada"] is None) != (ia["ajustado"] is None):
        err.append("ajustado: decisiones e ia no coinciden")
    if ia["ajustado"] is not None:
        pa = decide(ia["ajustado"]["prob"], ms["resultado"], ia["umbral"])
        if pa.action != d["politica_ajustada"]["action"]:
            err.append("politica_ajustada")
    verdad = e["verdad"]["es_caida"]
    for k in ("reglas", "ia_actual", "politica_final", "collar_sin_internet"):
        if d[k]["acierta"] != (d[k]["alerta"] == verdad):
            err.append(f"decisiones.{k}.acierta")
    return err


def validar_e(e: dict) -> list[str]:
    """Caso e: la máquina no genera ventana; la manda el segundo disparador y decide la red con umbral 0,9."""
    err = []
    ms, ia, d, dsp = e["maquina_estados"], e["ia"], e["decisiones"], e.get("disparador")
    if ms["resultado"] != "sin_ventana" or ms["reglas"] or ms["confirmada"] or not ms.get("motivo"):
        err.append("e: maquina_estados")
    if not dsp or dsp.get("resultado") != "ai_trigger" or dsp.get("regla") not in ("A", "B") or dsp.get("umbral") != 0.9:
        err.append("e: disparador")
    if ia["umbral"] != 0.9 or ia["origen"] != {"red": "pliegue"} or not ia["held_out"] or not 0 <= ia["red"] <= 1:
        err.append("e: ia")
    pol = decide(ia["red"], "ai_trigger", 0.5)
    if pol.action != d["politica_final"]["action"] or pol.notify != d["politica_final"]["alerta"]:
        err.append(f"e: politica_final {d['politica_final']['action']} != decide() {pol.action}")
    if d["reglas"]["alerta"] or d["ia_actual"]["alerta"] != (ia["red"] >= 0.9):
        err.append("e: decisiones")
    return err


def semantica(e: dict) -> list[str]:
    d, v = e["decisiones"], e["verdad"]["es_caida"]
    want = {
        "a": v and not d["reglas"]["alerta"] and d["ia_actual"]["alerta"] and d["politica_final"]["alerta"],
        "b": (not v) and not d["reglas"]["alerta"] and d["ia_actual"]["alerta"] and d["politica_final"]["alerta"],
        "c": v and d["reglas"]["alerta"] and d["politica_final"]["alerta"],
        "d": (not v) and not d["politica_final"]["alerta"],
        "e": v and not d["reglas"]["alerta"] and d["ia_actual"]["alerta"] and d["politica_final"]["action"] == "alert_ai",
    }[e["caso"]]
    return [] if want else [f"el caso {e['caso']} no es lo que dice ({e['titulo']})"]


def leer_js(path: Path) -> dict:
    txt = path.read_text(encoding="utf-8")
    head = "window.NICECATCH_DEMO = "
    i = txt.index(head) + len(head)
    return json.loads(txt[i:].rstrip().rstrip(";"))


# ---------------------------------------------------------------- pruebas
def prueba_fallalld(npz: Path, tmp: Path) -> list[dict]:
    out = tmp / "fallalld"
    ej = X.main(["--fallalld", str(npz), "--out", str(out), "--sin-ajustado"])
    casos = [e["caso"] for e in ej]
    check("FallAllD: los 5 casos", casos == list("abcde"), str(casos))
    errs = [f"{e['id']}: {m}" for e in ej for m in validar(e) + semantica(e)]
    check("FallAllD: esquema y casos correctos", not errs, "; ".join(errs[:5]))
    check("FallAllD: probabilidades held-out en los 5 (LOSO; caso e: red por persona excluida)",
          all(e["ia"]["held_out"] and set(e["ia"]["origen"].values()) == ({"pliegue"} if e["caso"] == "e" else {"loso"})
              for e in ej))
    check("FallAllD: sin modelo ajustado → campos en null",
          all(e["ia"]["ajustado"] is None and e["decisiones"]["ia_ajustada"] is None for e in ej))
    files = sorted(out.glob("ejemplo_*.json"))
    js = leer_js(out / "ejemplos.js")
    same = len(files) == 5 and all(json.loads(f.read_text(encoding="utf-8")) in js["ejemplos"] for f in files)
    idx = json.loads((out / "indice.json").read_text(encoding="utf-8"))
    check("ejemplos.js = los .json, e índice", same and [x["id"] for x in idx["ejemplos"]] == [e["id"] for e in ej])
    cnn_js = (out / "cnn_v1.js").read_text(encoding="utf-8")
    spec = json.loads(cnn_js[cnn_js.index("=") + 1:].strip().rstrip(";"))
    check("cnn_v1.js = nube/nicecatch/cnn.json",
          spec == json.loads((ROOT / "nube" / "nicecatch" / "cnn.json").read_text(encoding="utf-8")))
    sys.path.insert(0, str(HERE))
    import verificar_red_js as V
    check("red del navegador = red de la nube (200 ventanas, con outcome ai_trigger)",
          V.main([str(npz), "--n", "200", "--cnn-js", str(out / "cnn_v1.js")]) == 0)
    return ej


def prueba_ajustado_fallalld(npz: Path, tmp: Path, base: list[dict]) -> Path:
    """Arreglo por ventana: igual a la red LOSO salvo la ventana del caso b, que baja a 0,1."""
    z = np.load(X.DEFAULT_LOSO)
    adj = z["prob_cnn"].copy()
    b = next(e for e in base if e["caso"] == "b")
    i = int(np.where(z["t"] == b["fuente"]["indice_ensayo"])[0][0])
    adj[i] = 0.1
    path = tmp / "ajustado_arreglo.json"
    path.write_text(json.dumps({"ajustado": {"nombre": "prueba", "held_out": True},
                                "verdict": {"activate": True, "summary": "ACTIVAR"},
                                "prob_por_ventana": adj.tolist()}), encoding="utf-8")
    out = tmp / "fallalld_adj"
    ej = X.main(["--fallalld", str(npz), "--out", str(out), "--ajustado", str(path)])
    eb = next(e for e in ej if e["caso"] == "b")
    errs = [f"{e['id']}: {m}" for e in ej for m in validar(e) + semantica(e)]
    check("ajustado (arreglo): esquema", not errs, "; ".join(errs[:5]))
    check("ajustado (arreglo): el caso b es la ventana que el ajustado corrige",
          eb["fuente"]["indice_ensayo"] == b["fuente"]["indice_ensayo"] and eb["ia"]["ajustado"]["prob"] == 0.1
          and not eb["decisiones"]["politica_ajustada"]["alerta"] and eb["titulo"].endswith("no al modelo ajustado"))
    # no activado: no se puede anunciar que el ajustado lo arregla
    path2 = tmp / "ajustado_no_activado.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["verdict"] = {"activate": False, "summary": "NO ACTIVAR"}
    path2.write_text(json.dumps(data), encoding="utf-8")
    ej2 = X.main(["--fallalld", str(npz), "--out", str(tmp / "fallalld_noact"), "--ajustado", str(path2)])
    eb2 = next(e for e in ej2 if e["caso"] == "b")
    check("ajustado no activado: el título no dice que lo corrige",
          "y no al modelo ajustado" not in eb2["titulo"] and eb2["ia"]["ajustado"]["activada"] is False)
    # archivo sin probabilidades por ventana (como results_comparacion.json de hoy): sigue sin ajustado
    path3 = tmp / "sin_ventanas.json"
    path3.write_text(json.dumps({"verdict": {"activate": True}, "schemes": {}}), encoding="utf-8")
    filas = [{"fuente": "fallalld", "t": 0, "meta": {"impacto_muestra": 1000}}]
    prob, meta = X.cargar_ajustado(path3, filas, "fallalld")
    check("ajustado sin ventanas: se ignora", meta is None and np.isnan(prob).all())
    return out


def prueba_propio(npz: Path, tmp: Path):
    import propio_to_nicecatch as P
    import test_propio as TP

    folder = tmp / "tomas"
    folder.mkdir()
    TP.build_fake_takes(npz, folder, np.random.default_rng(7))
    data, _ = P.convert([folder])
    pnpz = tmp / "propio_100hz.npz"
    np.savez_compressed(pnpz, **data)
    rows = X.ventanas_propio(pnpz)
    # lista por toma, como la agregaría modelo/comparar_versiones.py (corte por persona y por sesión)
    items = []
    for r in rows:
        items.append({"toma": r["meta"]["toma"], "impacto": r["meta"]["impacto_muestra"], "esquema": "sesion",
                      "prob_ajustado": 0.99})
        items.append({"toma": r["meta"]["toma"], "impacto": r["meta"]["impacto_muestra"], "esquema": "persona",
                      "prob_ajustado": 0.9 if r["y"] == 1 else 0.05})
    adj = tmp / "results_comparacion.json"
    adj.write_text(json.dumps({"verdict": {"activate": True, "summary": "ACTIVAR la IA ajustada"},
                               "ventanas": items}), encoding="utf-8")
    ej = X.main(["--propio", str(pnpz), "--out", str(tmp / "propio"), "--ajustado", str(adj)])
    errs = [f"{e['id']}: {m}" for e in ej for m in validar(e) + semantica(e)]
    check("propio: ejemplos válidos", len(ej) >= 2 and not errs, f"({len(ej)} ejemplos) " + "; ".join(errs[:5]))
    check("propio: fuente y modelo desplegado sin ver estas tomas",
          all(e["fuente"]["tipo"] == "propio" and set(e["ia"]["origen"].values()) == {"desplegado_sin_ver"}
              and e["ia"]["held_out"] for e in ej))
    check("propio: lee el ajustado por toma (vale el corte por persona)",
          all(e["ia"]["ajustado"] is not None and e["ia"]["ajustado"]["prob"] in (0.9, 0.05)
              and e["ia"]["ajustado"]["activada"] is True for e in ej))


def prueba_datos_guardados():
    js = HERE / "data" / "ejemplos.js"
    if not js.exists():
        print("(demo/data/ejemplos.js no existe: se saltea)")
        return
    d = leer_js(js)
    errs = [f"{e['id']}: {m}" for e in d["ejemplos"] for m in validar(e) + semantica(e)]
    check("demo/data/ejemplos.js cumple el esquema", d["ejemplos"] and not errs, "; ".join(errs[:5]))


def prueba_node():
    node = shutil.which("node")
    if not node:
        print("(sin node: no se chequea la sintaxis de demo.js)")
        return
    for f in (HERE / "demo.js", HERE / "nicecatch_cnn.js", HERE / "data" / "ejemplos.js", HERE / "data" / "cnn_v1.js"):
        if f.exists():
            r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
            check(f"node --check {f.name}", r.returncode == 0, r.stderr.strip()[:200])


def prueba_navegador(data_dir: Path, tmp: Path):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("(sin Playwright: no se abre la página)")
        return
    site = tmp / "sitio"
    (site / "data").mkdir(parents=True)
    for f in ("index.html", "demo.js", "demo.css", "nicecatch_cnn.js"):
        shutil.copy(HERE / f, site / f)
    shutil.copy(data_dir / "ejemplos.js", site / "data" / "ejemplos.js")
    shutil.copy(data_dir / "cnn_v1.js" if (data_dir / "cnn_v1.js").exists() else HERE / "data" / "cnn_v1.js",
                site / "data" / "cnn_v1.js")
    vivo_msg = json.loads((ROOT / "nube" / "nicecatch" / "demo_ventanas.json").read_text(encoding="utf-8"))
    vivo_msg = dict(vivo_msg["ventanas"]["caida_rescatada_ia"]["mensaje"], outcome="ai_trigger", id=7)
    errores = []
    with sync_playwright() as p:
        browser = None
        for exe in (None, shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser")):
            try:
                browser = p.chromium.launch(**({"executable_path": exe} if exe else {}), args=["--no-sandbox"])
                break
            except Exception:
                continue
        if browser is None:
            print("(sin Chrome/Chromium para Playwright: no se abre la página)")
            return
        page = browser.new_page(viewport={"width": 1366, "height": 900})
        page.on("pageerror", lambda e: errores.append(str(e)))
        page.on("console", lambda m: errores.append(m.text) if m.type == "error" else None)
        page.goto((site / "index.html").as_uri())
        n_ej = page.locator(".ejemplo").count()
        hay_adj = page.evaluate("window.NICECATCH_DEMO.ejemplos.some(e => e.decisiones.ia_ajustada)")
        ok_cards = True
        en_nav = True
        for k in range(n_ej):
            page.keyboard.press(str(k + 1))
            page.click("#saltar")
            page.wait_for_timeout(1800)   # las tarjetas aparecen de a una
            ok_cards &= page.locator(".tarjeta.revelada").count() == (4 if hay_adj else 3)
            en_nav &= "igual que en la nube" in page.inner_text("#card-ia_actual")
        page.keyboard.press("1")
        page.click("#play")
        page.wait_for_timeout(600)
        playing = page.inner_text("#play").startswith("⏸")
        page.keyboard.press("p")
        for _ in range(3):
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(300)
        historia = page.inner_text("#historia")
        pres_ok = "segundo disparador" in historia and "Llega el aviso" in historia \
            and page.locator("#card-politica_final .burbuja").count() == 1
        page.keyboard.press("Escape")
        page.keyboard.press("c")
        page.wait_for_timeout(1300)
        crono_ok = page.inner_text("#crono .tiempo") in ("0:01", "0:02")
        page.evaluate("l => window.NICECATCH_VIVO_LINEA(l)", json.dumps(vivo_msg))
        page.wait_for_timeout(300)
        vivo_ok = "Ventana 7 recibida" in page.inner_text("#vivo-estado") and page.locator(".ejemplo").count() == n_ej + 1
        page.goto("about:blank")
        page.goto((site / "index.html").as_uri() + "#presentacion")
        page.wait_for_timeout(400)
        hash_ok = page.evaluate("document.body.classList.contains('presentacion')")
        browser.close()
    check("página (file://): abre, tarjetas por ejemplo, reproduce, sin errores",
          n_ej >= 5 and ok_cards and playing and not errores, f"{n_ej} ejemplos; errores: {errores[:3]}")
    check("página: la red v1 corre en el navegador y da lo mismo que en la nube en cada ejemplo", en_nav)
    check("página: modo presentación (4 pasos con el segundo disparador y el aviso)", pres_ok, historia[:120])
    check("página: cronómetro", crono_ok)
    check("página: index.html#presentacion abre directo en modo presentación", hash_ok)
    check("página: una ventana en vivo del Master se evalúa y se muestra", vivo_ok)


def main():
    npz = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
        os.environ.get("NICECATCH_FALLALLD", ROOT / "dataset" / "convertido" / "fallalld_neck_full_100hz.npz"))
    prueba_datos_guardados()
    prueba_node()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        if npz.exists():
            base = prueba_fallalld(npz, tmp)
            out_adj = prueba_ajustado_fallalld(npz, tmp, base)
            prueba_propio(npz, tmp)
            prueba_navegador(out_adj, tmp)
        else:
            print(f"(no está {npz}: se saltean las pruebas con el dataset)")
            if (HERE / "data" / "ejemplos.js").exists():
                prueba_navegador(HERE / "data", tmp)
    ok = all(results.values()) and results
    print(f"\n{sum(results.values())} de {len(results)} pruebas OK")
    print(f"RESULTADO: {'OK' if ok else 'FALLA'} ({sum(results.values())}/{len(results)})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

"""
Junta la evidencia verificable de NiceCatch en un solo lugar (docs/evidencias/EVIDENCIAS.md + evidencias.json):

  - corre TODAS las pruebas automáticas (nube en Python, firmware en C en la PC) y anota cuántas pasan,
    separando el tipo de prueba (unitaria / integración / compilación / hardware / punta a punta);
  - sha256 de los artefactos que se citan (paquete de FunctionGraph, modelos, paquetes firmados);
  - resultados de entrenamiento en ModelArts (logs y manifiestos guardados en docs/evidencias/);
  - resumen del experimento de personalización (si está el análisis);
  - lista de capturas de Huawei Cloud.

No inventa: lo que no se corrió o no está, figura como «no disponible».
Uso: python docs/evidencias/generar_evidencias.py [--analisis informe_personalizacion_v2.json]
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EV = Path(__file__).resolve().parent

SUITES = [  # (nombre, comando, tipo, qué prueba)
    ("nube/escalation", [sys.executable, "nube/tests/test_escalation.py"], "unitaria + integración",
     "alertas, escalamiento, niveles, «estoy bien», etiquetas, FunctionGraph local"),
    ("nube/politica", [sys.executable, "nube/tests/test_politica.py"], "unitaria", "quién decide (collar nunca silenciado)"),
    ("nube/red", [sys.executable, "nube/tests/test_red.py"], "unitaria", "red en numpy, invariancia a la rotación"),
    ("nube/agente", [sys.executable, "nube/tests/test_agente.py"], "integración", "agente y servidor MCP"),
    ("nube/recordatorios", [sys.executable, "nube/tests/test_recordatorios.py"], "integración", "recordatorios y clima"),
    ("nube/despliegue", [sys.executable, "nube/tests/test_despliegue.py"], "integración", "configuración y scripts de despliegue"),
    ("nube/exportar", [sys.executable, "nube/tests/test_exportar.py"], "integración", "exportación de ventanas etiquetadas"),
    ("nube/ciclo", [sys.executable, "nube/tests/test_ciclo.py"], "integración",
     "compuerta, sombra, aprobación firmada, promoción y rollback"),
    ("nube/resiliencia", [sys.executable, "nube/tests/test_resiliencia.py"], "integración",
     "el aviso sale aunque falle OBS; temporizador; webhook"),
    ("nube/metricas", [sys.executable, "nube/tests/test_metricas.py"], "unitaria + integración",
     "métricas diarias (pasos, noche, levantadas), su base de 14 días, desvíos, resumen y aviso de inactividad"),
    ("nube/panel", [sys.executable, "nube/tests/test_panel.py"], "unitaria + integración",
     "Panel web: permisos por persona, link de un solo uso, sesiones, datos reales sin ceros falsos, alertas y registro de accesos"),
    ("nube/ajustes", [sys.executable, "nube/tests/test_ajustes.py"], "unitaria + integración",
     "/ajustes: la titular elige por Telegram la hora y las partes del resumen de la mañana; nadie más puede"),
    ("nube/conexion", [sys.executable, "nube/tests/test_conexion.py"], "unitaria + integración",
     "Aviso de desconexión: collar sin receptor o receptor sin nube, un aviso por episodio y la vuelta"),
    ("nube/web", [sys.executable, "nube/tests/test_web.py"], "integración (servidor local)",
     "Landing: archivos completos, sin restos del lienzo; servidor con CSP, videos con Range y nada fuera de web/"),
    ("collar/red_en_C", [sys.executable, "tests_host/test_edge_ai.py"], "compilación + unitaria (PC)",
     "la red en C del collar = numpy"),
    ("collar/modelo_firmado", [sys.executable, "tests_host/test_model_update.py"], "compilación + unitaria (PC)",
     "paquete firmado: acepta válido, rechaza alterado/otra clave/rollback/NaN"),
    ("collar/segundo_disparador", [sys.executable, "tests_host/test_ai_trigger.py"], "compilación + equivalencia (PC)",
     "disparador en C = referencia Python en los 2292 ensayos de FallAllD + casos sintéticos"),
    ("collar/almacen_modelo", [sys.executable, "tests_host/test_model_store.py"], "compilación + integración (PC)",
     "model_store.c real: USB + OTA con cortes de luz, anti-rollback desde NVS, particiones de tamaño impar"),
    ("ota/cadena_completa", [sys.executable, "tests_host/test_model_ota.py"], "compilación + integración (PC)",
     "aviso IoTDA -> ESP-NOW con pérdidas/cortes/reinicios -> verificación -> 2 ranuras -> cortes de luz"),
    ("collar/resumen_actividad", [sys.executable, "tests_host/test_activity_summary.py"], "compilación + validación (PC)",
     "resumen por minuto en C: sintéticos + 2292 ventanas de FallAllD cuello (pasos, postura, levantadas)"),
    ("modelo/analisis_tomas", [sys.executable, "modelo/test_analizar_tomas.py"], "integración",
     "F6/F7 sobre tomas armadas con FallAllD: rescate del caso e, reposo sin ventanas, cuentas que cierran"),
    ("modelo/calibrar_metricas", [sys.executable, "modelo/test_calibrar_metricas.py"], "integración",
     "F8: pasos contados, levantadas, acostada quieta vs. collar en la mesa, sugerencia de umbrales"),
    ("demo/pantalla", [sys.executable, "demo/test_demo.py"], "integración + navegador",
     "5 casos reales (incluido el rescate del segundo disparador), red v1 en el navegador = nube, "
     "presentación, cronómetro y ventana en vivo del Master"),
]
C_TESTS = [("collar/checkin", ["tests_host/test_checkin.c", "pulsera/main/checkin.c"], "consulta al portador y guarda del botón"),
           ("collar/sos", ["tests_host/test_sos.c", "pulsera/main/button_logic.c", "pulsera/main/sos.c"], "botón y SOS"),
           ("collar/ventanas_disparador", ["tests_host/test_trigger_capture.c", "pulsera/main/window_capture.c"],
            "cola del segundo disparador detrás de la máquina, destrabe tras latch/reset, anillo y cola llenos")]
ARTIFACTS = ["nube/dist/functiongraph.zip", "nube/nicecatch/cnn.json", "pulsera/main/edge_ai_weights.h",
             "pulsera/main/model_pubkey.h"]


def run(cmd, cwd=ROOT, timeout=900):
    t = time.time()
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        out = p.stdout + p.stderr
        rc = p.returncode
    except subprocess.TimeoutExpired:
        out, rc = "TIMEOUT", -1
    m = re.findall(r"RESULTADO: (\w[\w ]*) \((\d+)/(\d+)\)", out)
    ok_line = out.strip().splitlines()[-1] if out.strip() else ""
    if m:
        passed, total = int(m[-1][1]), int(m[-1][2])
    elif rc == 0 and ok_line.strip() == "OK":
        passed = total = None
    else:
        passed, total = None, None
    return {"rc": rc, "passed": passed, "total": total, "ok": rc == 0, "s": round(time.time() - t, 1),
            "ultima_linea": ok_line[:200]}


def sha(p: Path):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--analisis", type=Path)
    a = ap.parse_args()
    ev = {"generado": time.strftime("%Y-%m-%d %H:%M:%S %z"), "pruebas": [], "artefactos": {}}
    for name, cmd, kind, what in SUITES:
        r = run(cmd)
        ev["pruebas"].append({"suite": name, "tipo": kind, "que_prueba": what, **r})
        print(f"{name:24s} {'OK ' if r['ok'] else 'NO '} {r['passed']}/{r['total']}  ({r['s']} s)")
    for name, srcs, what in C_TESTS:
        exe = Path("/tmp") / name.replace("/", "_")
        b = run(["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Itests_host/stubs", "-Ipulsera/main",
                 *srcs, "-lm", "-o", str(exe)])
        r = run([str(exe)]) if b["ok"] else b
        ev["pruebas"].append({"suite": name, "tipo": "compilación + unitaria (PC)", "que_prueba": what, **r})
        print(f"{name:24s} {'OK ' if r['ok'] else 'NO '} {r['passed']}/{r['total']}")
    for f in ARTIFACTS:
        ev["artefactos"][f] = sha(ROOT / f)
    ev["modelarts"] = {f.name: f.read_text(encoding="utf-8")[:4000] for f in sorted(EV.glob("modelarts_*.txt"))}
    ev["registro"] = {f.name: json.loads(f.read_text(encoding="utf-8")) for f in sorted(EV.glob("registro_*.json"))}
    ev["capturas"] = sorted(p.name for p in (EV / "capturas").glob("*")) if (EV / "capturas").exists() else []
    if a.analisis and a.analisis.exists():
        an = json.loads(a.analisis.read_text(encoding="utf-8"))
        ev["personalizacion"] = {"conclusion": an["conclusion"], "criterios": {k: v["ok"] for k, v in an["criterios"].items()},
                                 "base": an["base"], "ruido": an["ruido_entre_semillas"]}
    no_hw = ["firmware completo compilado con ESP-IDF", "red y paquete firmado en el collar real",
             "tiempo de aviso de punta a punta con el collar", "tomas propias", "pruebas con adultos mayores"]
    ev["sin_evidencia_todavia"] = no_hw
    (EV / "evidencias.json").write_text(json.dumps(ev, indent=1, ensure_ascii=False), encoding="utf-8")

    tot_ok = sum(p["passed"] or 0 for p in ev["pruebas"])
    tot = sum(p["total"] or 0 for p in ev["pruebas"])
    lines = [f"# Evidencias NiceCatch ({ev['generado']})", "",
             f"Generado por `docs/evidencias/generar_evidencias.py`. Pruebas automáticas: **{tot_ok}/{tot}** verificaciones.", "",
             "| Suite | Tipo | Qué prueba | Resultado |", "|---|---|---|---|"]
    for p in ev["pruebas"]:
        res = f"{p['passed']}/{p['total']}" if p["total"] else ("OK" if p["ok"] else "FALLA")
        lines.append(f"| {p['suite']} | {p['tipo']} | {p['que_prueba']} | {res} |")
    lines += ["", "## Artefactos (sha256)", ""] + [f"- `{k}`: `{v}`" for k, v in ev["artefactos"].items()]
    lines += ["", "## Huawei Cloud", "", "- Trabajos de ModelArts: " + ", ".join(ev["modelarts"]) ,
              "- Manifiestos del registro: " + ", ".join(ev["registro"]),
              "- Capturas: " + ", ".join(ev["capturas"])]
    if "personalizacion" in ev:
        lines += ["", "## Personalización (prerregistrado)", "", f"**{ev['personalizacion']['conclusion']}**", "",
                  "Criterios: " + ", ".join(f"{k}: {'sí' if v else 'no'}" for k, v in ev["personalizacion"]["criterios"].items())]
    lines += ["", "## Sin evidencia todavía (necesita el collar)", ""] + [f"- {x}" for x in no_hw]
    (EV / "EVIDENCIAS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{tot_ok}/{tot} -> {EV / 'EVIDENCIAS.md'}")


if __name__ == "__main__":
    main()

"""
Análisis de las tomas propias para las tareas F6 y F7 (docs/TAREAS_FISICAS.md).

Corre sobre cada toma lo mismo que hace el sistema completo: la máquina de estados del collar, el segundo
disparador (modelo/disparador_ia.py, igual al de pulsera/main/ai_trigger.c), la red desplegada en cada
ventana y la política de la nube (nicecatch/policy.py: umbral 0,9 para las ventanas del disparador).

F6 · Caídas sin ventana: en las tomas de caída, cuántas no generan ninguna ventana de la máquina de estados,
     cuántas de esas recupera el segundo disparador (ventana con p >= 0,9) y cuántas se escapan del todo.
F7 · Ventanas y falsas alarmas: en las tomas que no son caída (cotidianas, trampas y «uso_diario», el uso
     real de varias horas), ventanas por hora de cada origen y alertas por hora, separadas por quién avisó.

La red es la desplegada (v1, entrenada solo con FallAllD): no vio estas tomas, así que el resultado es
fuera de muestra. Con --modelo se puede evaluar otro cnn.json (por ejemplo, un candidato).

Entrada: el .npz de dataset/propio_to_nicecatch.py.
Salida (en --out, por defecto modelo/resultados_tomas/):
  ventanas.csv     una fila por ventana: toma, persona, etiqueta, segundo, origen, resultado, p, decisión
  tomas.csv        una fila por toma: ventanas, alerta y por qué, y si coincide con lo que hizo el collar
  resumen.json     todo lo anterior agregado
  resumen.md       las tablas de F6 y F7 listas para el documento

Uso:
  python modelo/analizar_tomas.py dataset/convertido/propio_100hz.npz
  python modelo/analizar_tomas.py propio_100hz.npz --modelo nube/nicecatch/cnn.json --out resultados_v1/
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (ROOT / "nube", ROOT / "nube" / "entrenamiento", ROOT / "dataset", HERE):
    sys.path.insert(0, str(p))

import disparador_ia as DIS  # noqa: E402
import state_machine as SM  # noqa: E402
from nicecatch.cnn import CnnModel  # noqa: E402
from nicecatch.policy import AI_TRIGGER, decide  # noqa: E402
from train_model import HZ, POST, PRE, as_collar_window, pad_warmup  # noqa: E402

CONFIRMED, NOT_STILL = "fall_confirmed", "false_alarm_not_still"
HORAS_DIA = 16   # para «alertas por día»: un día despierto con el collar puesto


def cargar_tomas(npz: Path) -> list[dict]:
    from propio_to_nicecatch import load
    return load(npz)


def ventana(s: np.ndarray, j: int) -> tuple[np.ndarray, int]:
    w, pre = as_collar_window(s, j)
    if len(w) < PRE + POST:   # impacto pegado al final: se completa repitiendo el borde, como windows_propio
        w = np.concatenate([w, np.repeat(w[-1:], PRE + POST - len(w), 0)])
    return w, pre


def analizar_toma(tk: dict, model) -> tuple[dict, list[dict]]:
    s, pad = pad_warmup(tk["sig"])
    cands = SM.run(s, HZ, stop_on_confirm=False).candidates
    s64 = s.astype(np.float64)
    svm = np.sqrt((s64[:, :3] ** 2).sum(1))
    gyro = np.sqrt((s64[:, 3:] ** 2).sum(1))
    trig = DIS.candidates(svm, gyro, [c.impact_idx for c in cands])
    filas = []
    for origen, idx, outcome in ([("maquina", c.impact_idx, CONFIRMED if c.confirmed else NOT_STILL) for c in cands]
                                 + [("disparador", j, AI_TRIGGER) for j in trig]):
        w, pre = ventana(s, idx)
        p = float(model.predict_window(w, pre))
        d = decide(p, outcome, model.threshold)
        filas.append({"take_id": tk["take_id"], "participante": tk["participant"], "etiqueta": tk["label"],
                      "grupo": tk["group"], "segundo": round((idx - pad) / HZ, 2), "origen": origen,
                      "resultado": outcome, "p": round(p, 4), "accion": d.action, "alerta": int(d.notify)})
    alertas = [f for f in filas if f["alerta"]]
    if any(f["resultado"] == CONFIRMED for f in alertas):
        quien = "reglas"
    elif any(f["origen"] == "maquina" for f in alertas):
        quien = "ia_maquina"
    elif alertas:
        quien = "ia_disparador"
    else:
        quien = ""
    n_maq = sum(f["origen"] == "maquina" for f in filas)
    toma = {
        "take_id": tk["take_id"], "participante": tk["participant"], "etiqueta": tk["label"], "grupo": tk["group"],
        "es_caida": int(tk["is_fall"]), "duracion_s": round(float(tk["duration_s"]), 1),
        "ventanas_maquina": n_maq, "ventanas_disparador": len(filas) - n_maq,
        "confirmada_reglas": int(any(f["resultado"] == CONFIRMED for f in filas)),
        "alerta": int(bool(alertas)), "quien_aviso": quien,
        "firmware_confirmo": int(tk.get("firmware_confirmed", 0)),
        "firmware_trabado": int(tk.get("firmware_latched", 0)),
    }
    toma["coincide_firmware"] = int(toma["firmware_trabado"] or toma["confirmada_reglas"] == toma["firmware_confirmo"])
    return toma, filas


def pct(a: int, b: int):
    return None if b == 0 else round(100 * a / b, 1)


def resumen_f6(tomas: list[dict]) -> dict:
    caidas = [t for t in tomas if t["es_caida"]]
    por = defaultdict(list)
    for t in caidas:
        por[t["etiqueta"]].append(t)

    def fila(ts):
        n = len(ts)
        sin_v = [t for t in ts if t["ventanas_maquina"] == 0]
        rescat = [t for t in ts if t["quien_aviso"] == "ia_disparador"]
        det = sum(t["alerta"] for t in ts)
        return {"tomas": n,
                "confirmadas_reglas": sum(t["confirmada_reglas"] for t in ts),
                "con_ventana_maquina": n - len(sin_v),
                "sin_ventana_maquina": len(sin_v),
                "sin_ventana_con_disparador": sum(t["ventanas_disparador"] > 0 for t in sin_v),
                "rescatadas_disparador": len(rescat),
                "detectadas": det, "detectadas_pct": pct(det, n),
                "detectadas_sin_disparador": det - len(rescat),
                "detectadas_sin_disparador_pct": pct(det - len(rescat), n),
                "se_escapan": n - det}
    return {"total": fila(caidas), "por_etiqueta": {k: fila(v) for k, v in sorted(por.items())}}


def resumen_f7(tomas: list[dict], filas: list[dict]) -> dict:
    no_caida = [t for t in tomas if not t["es_caida"]]
    ids = {t["take_id"] for t in no_caida}
    fl = [f for f in filas if f["take_id"] in ids]

    def bloque(ts, fs):
        h = sum(t["duracion_s"] for t in ts) / 3600
        rate = (lambda x: None if h == 0 else round(x / h, 2))
        a_reglas = sum(f["alerta"] and f["resultado"] == CONFIRMED for f in fs)
        a_ia_m = sum(f["alerta"] and f["origen"] == "maquina" and f["resultado"] != CONFIRMED for f in fs)
        a_ia_d = sum(f["alerta"] and f["origen"] == "disparador" for f in fs)
        a = a_reglas + a_ia_m + a_ia_d
        return {"tomas": len(ts), "horas": round(h, 3),
                "ventanas_maquina_h": rate(sum(f["origen"] == "maquina" for f in fs)),
                "ventanas_disparador_h": rate(sum(f["origen"] == "disparador" for f in fs)),
                "alertas": a, "alertas_h": rate(a),
                "alertas_dia_16h": None if h == 0 else round(a / h * HORAS_DIA, 2),
                "alertas_reglas": a_reglas, "alertas_ia_maquina": a_ia_m, "alertas_ia_disparador": a_ia_d,
                "tomas_con_alerta": sum(t["alerta"] for t in ts)}
    por_grupo = {}
    for g in sorted({t["grupo"] for t in no_caida}):
        ts = [t for t in no_caida if t["grupo"] == g]
        ii = {t["take_id"] for t in ts}
        por_grupo[g] = bloque(ts, [f for f in fl if f["take_id"] in ii])
    por_etiqueta = {}
    for lab in sorted({t["etiqueta"] for t in no_caida}):
        ts = [t for t in no_caida if t["etiqueta"] == lab]
        ii = {t["take_id"] for t in ts}
        por_etiqueta[lab] = bloque(ts, [f for f in fl if f["take_id"] in ii])
    return {"total": bloque(no_caida, fl), "por_grupo": por_grupo, "por_etiqueta": por_etiqueta}


def a_markdown(r: dict) -> str:
    def v(x, suf=""):
        return "—" if x is None else (f"{x}".replace(".", ",") + suf)
    L = [f"# Tomas propias: caídas sin ventana (F6) y falsas alarmas (F7)", "",
         f"{r['n_tomas']} tomas de {r['n_personas']} personas · red: {r['modelo']} (umbral {v(r['umbral'])}; "
         f"0,9 en las ventanas del segundo disparador) · la red no vio estas tomas.", ""]
    if r["firmware_no_coincide"]:
        L += [f"**Ojo:** en {r['firmware_no_coincide']} tomas la máquina de estados en Python no coincide con lo "
              "que hizo el collar (fall_confirmed). Revisar esas tomas antes de usar las cifras.", ""]
    f6 = r["f6"]
    L += ["## F6 · Caídas sin ventana y rescate del segundo disparador", "",
          "| Etiqueta | Tomas | Confirmadas por reglas | Sin ventana de la máquina | …con ventana del disparador | "
          "Rescatadas por el disparador | Detectadas | Detectadas sin el disparador | Se escapan |",
          "|---|---|---|---|---|---|---|---|---|"]
    for k, x in list(f6["por_etiqueta"].items()) + [("**Total**", f6["total"])]:
        L.append(f"| {k} | {x['tomas']} | {x['confirmadas_reglas']} | {x['sin_ventana_maquina']} | "
                 f"{x['sin_ventana_con_disparador']} | {x['rescatadas_disparador']} | {x['detectadas']} "
                 f"({v(x['detectadas_pct'], ' %')}) | {x['detectadas_sin_disparador']} "
                 f"({v(x['detectadas_sin_disparador_pct'], ' %')}) | {x['se_escapan']} |")
    f7 = r["f7"]
    L += ["", "## F7 · Ventanas y falsas alarmas en lo que no es caída", "",
          "| Grupo / etiqueta | Tomas | Horas | Ventanas máquina/h | Ventanas disparador/h | Alertas | Alertas/h | "
          "Alertas por día (16 h) | Por reglas | Por IA (máquina) | Por IA (disparador) |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    filas = [(f"**{g}**", x) for g, x in f7["por_grupo"].items()] + list(f7["por_etiqueta"].items()) \
        + [("**Total**", f7["total"])]
    for k, x in filas:
        L.append(f"| {k} | {x['tomas']} | {v(x['horas'])} | {v(x['ventanas_maquina_h'])} | "
                 f"{v(x['ventanas_disparador_h'])} | {x['alertas']} | {v(x['alertas_h'])} | {v(x['alertas_dia_16h'])} | "
                 f"{x['alertas_reglas']} | {x['alertas_ia_maquina']} | {x['alertas_ia_disparador']} |")
    L += ["", "Las alertas por día extrapolan a 16 h de uso. Son representativas solo con tomas largas de uso real "
          "(etiqueta `uso_diario`); las tomas cortas de trampas y actividades fuerzan impactos a propósito y "
          "sobrestiman la tasa.", ""]
    return "\n".join(L)


def analizar(npz: Path, modelo: Path | None = None) -> tuple[dict, list[dict], list[dict]]:
    model = CnnModel(modelo) if modelo else CnnModel()
    tomas, filas = [], []
    for tk in cargar_tomas(npz):
        t, f = analizar_toma(tk, model)
        tomas.append(t)
        filas += f
    r = {"n_tomas": len(tomas), "n_personas": len({t["participante"] for t in tomas}),
         "modelo": str(modelo or "nube/nicecatch/cnn.json (v1)"), "umbral": model.threshold,
         "firmware_no_coincide": sum(1 - t["coincide_firmware"] for t in tomas),
         "f6": resumen_f6(tomas), "f7": resumen_f7(tomas, filas)}
    return r, tomas, filas


def escribir_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        if not rows:
            return
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("npz", type=Path, help=".npz de dataset/propio_to_nicecatch.py")
    ap.add_argument("--modelo", type=Path, help="otro cnn.json (por defecto, el desplegado)")
    ap.add_argument("--out", type=Path, default=HERE / "resultados_tomas")
    a = ap.parse_args(argv)
    r, tomas, filas = analizar(a.npz, a.modelo)
    a.out.mkdir(parents=True, exist_ok=True)
    escribir_csv(a.out / "ventanas.csv", filas)
    escribir_csv(a.out / "tomas.csv", tomas)
    (a.out / "resumen.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    md = a_markdown(r)
    (a.out / "resumen.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"\nArchivos en {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

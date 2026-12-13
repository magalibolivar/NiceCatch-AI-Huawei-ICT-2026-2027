"""
Pruebas de la exportación de eventos etiquetados (nicecatch/exportar.py), sin nube y sin dataset.

Arma una casa simulada con el mismo código que usa FunctionGraph (decisiones con señal cruda,
incidentes, etiquetas de contactos, «estoy bien», caídas no detectadas) y verifica qué ventanas
entran al entrenamiento y con qué etiqueta.

Uso: python nube/tests/test_exportar.py
"""
import io
import json
import sys
from pathlib import Path

import numpy as np

NUBE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE / "tests"))

from nicecatch.alerts import on_wearer_ok, on_window_decision  # noqa: E402
from nicecatch.cnn import align_window  # noqa: E402
from nicecatch.escalation import Escalator  # noqa: E402
from nicecatch.exportar import export_labeled, to_npz_bytes  # noqa: E402
from nicecatch.history import MemoryHistory, decision_record  # noqa: E402
from nicecatch.policy import decide  # noqa: E402
from test_red import synthetic, window_line  # noqa: E402

results = {}
CONTACTS = [{"name": "Hija", "chat_id": "111"}, {"name": "Hijo", "chat_id": "222"}]


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def send(chat_id, text, buttons=None):
    return {"sent": True}


def decision(hist, esc, clock, sig, p, outcome, ts, hold_s=0.0):
    """Lo que hace FunctionGraph con una ventana: registra la decisión (con señal) y abre incidente."""
    msg = {**window_line(sig, outcome=outcome), "impact_ts_ms": ts}
    d = decide(p, outcome, 0.5, 0.95)
    result = {"window_id": ts, "decision": d.to_dict(), "model_version": "v1"}
    rec = hist.add(decision_record(result, msg, "collar-1", t=clock.t))
    r = on_window_decision(esc, "collar-1", msg, d, ts, rec["id"], hold_s=hold_s)
    return rec, r.get("incident")


def main():
    clock = Clock()
    esc = Escalator(CONTACTS, send, escalate_after_s=120, clock=clock)
    hist = MemoryHistory()
    falls = [synthetic(True, s) for s in range(4)]
    adls = [synthetic(False, s) for s in range(6)]

    # 1) alerta de la IA, etiquetada «fue caída»
    r1, i1 = decision(hist, esc, clock, falls[0], 0.8, "false_alarm_not_still", 1000)
    esc.acknowledge(i1, "Hija"); esc.label(i1, "fall", "Hija")
    # 2) falsa alarma de la IA: «fue caída» y después corregida a «no fue caída» (vale la última)
    clock.t += 60
    r2, i2 = decision(hist, esc, clock, adls[0], 0.7, "false_alarm_not_still", 2000)
    esc.label(i2, "fall", "Hijo"); clock.t += 5; esc.label(i2, "not_fall", "Hija")
    # 3) «no sé»: no se usa
    clock.t += 60
    r3, i3 = decision(hist, esc, clock, adls[1], 0.6, "false_alarm_not_still", 3000)
    esc.label(i3, "unsure", "Hija")
    # 4) la persona dijo «estoy bien» y nadie etiquetó: no se usa (estar bien no es «no fue caída»)
    clock.t += 60
    r4, i4 = decision(hist, esc, clock, adls[2], 0.65, "false_alarm_not_still", 4000, hold_s=30)
    clock.t += 10
    on_wearer_ok(esc, "collar-1", {"type": "event", "event": "checkin_ok", "ts_ms": 4500})
    # 5) ventana sin alerta, y 10 minutos después reportan una caída que no se avisó
    clock.t += 60
    r5, _ = decision(hist, esc, clock, falls[1], 0.2, "false_alarm_not_still", 5000)
    esc.report_missed_fall("collar-1", clock.t + 30, "Hija", "la encontré en el piso")
    # 6) caída no detectada sin ninguna ventana cerca (el collar no vio impacto)
    esc.report_missed_fall("collar-1", clock.t + 86400, "Hijo", "se cayó en la calle")
    # 7) SOS etiquetado: no tiene ventana
    sos = esc.open_incident("sos", "collar-1", "collar-1:sos:7000", "botón")
    esc.label(sos["id"], "fall", "Hija")
    # 8) ventana etiquetada «no fue caída» y después reportada como caída no detectada: conflicto
    clock.t += 3600
    r8, i8 = decision(hist, esc, clock, falls[2], 0.55, "false_alarm_not_still", 8000)
    esc.label(i8, "not_fall", "Hijo")
    esc.report_missed_fall("collar-1", clock.t + 10, "Hija", "", candidates=[r8["id"]])
    # 9) ventana sin alerta, lejos de cualquier reporte (negativas implícitas solo si se piden y tienen antigüedad)
    clock.t += 7 * 3600
    r9, _ = decision(hist, esc, clock, adls[3], 0.1, "false_alarm_not_still", 9000)

    state = esc.store.load()
    exp = export_labeled(hist.all(), state)
    rep = exp["report"]
    by_rec = {m["record"]: m for m in exp["meta"]}
    check("«fue caída» -> 1", by_rec.get(r1["id"], {}).get("y") == 1)
    check("vale la última etiqueta del incidente («no fue caída») -> 0", by_rec.get(r2["id"], {}).get("y") == 0)
    check("«no sé» no se usa", r3["id"] not in by_rec and rep["etiquetas_no_se"] == 1)
    check("«estoy bien» no se usa como etiqueta", r4["id"] not in by_rec and rep["respuestas_portador_no_usadas"] == 1)
    check("caída no detectada -> la ventana más cercana queda como caída",
          by_rec.get(r5["id"], {}).get("y") == 1 and by_rec[r5["id"]]["fuente"] == "no_detectada")
    check("caída no detectada sin ventana: se cuenta, no se inventa", rep["no_detectadas_sin_ventana"] == 1)
    check("SOS etiquetado: incidente sin ventana", rep["incidentes_sin_ventana"] == 1)
    check("etiquetas opuestas sobre la misma ventana: se descarta (conflicto)",
          r8["id"] not in by_rec and rep["conflictos"] == 1)
    check("sin pedirlo no hay negativas implícitas", r9["id"] not in by_rec and rep["negativas_implicitas"] == 0)
    check("informe coherente", rep["ventanas"] == 3 and rep["caidas"] == 2 and len(exp["W"]) == 3, json.dumps(rep))

    # la señal exportada es la misma ventana (alineada, en g y °/s) que vio el modelo
    k = [m["record"] for m in exp["meta"]].index(r1["id"])
    ref = align_window(np.concatenate([np.round(falls[0][:, :3] * 4096) / 4096,
                                       np.round(falls[0][:, 3:] * 65.5) / 65.5], 1), 150)
    check("ventana exportada = señal cuantizada del collar", np.abs(exp["W"][k] - ref).max() < 1e-6,
          f"(máx {np.abs(exp['W'][k] - ref).max():.1e})")

    # negativas implícitas: solo las ventanas sin alerta con más de 7 días y sin reportes cerca
    later = clock.t + 8 * 86400
    exp2 = export_labeled(hist.all(), state, implicit_negatives=True, now=later)
    ids2 = {m["record"]: m for m in exp2["meta"]}
    check("negativa implícita vieja y sin reportes cerca -> 0", ids2.get(r9["id"], {}).get("y") == 0)
    check("una ventana sin alerta cerca de un reporte no se vuelve negativa", ids2.get(r5["id"], {}).get("y") == 1)
    exp3 = export_labeled(hist.all(), state, implicit_negatives=True, now=clock.t + 3600)
    check("negativas implícitas recientes: todavía no", exp3["report"]["negativas_implicitas"] == 0)

    # formato que lee el entrenamiento (W, y, g) + meta
    z = np.load(io.BytesIO(to_npz_bytes(exp)), allow_pickle=False)
    check("npz con W (N,400,6), y, g y meta",
          z["W"].shape == (3, 400, 6) and z["y"].tolist() == exp["y"].tolist()
          and all(str(x).startswith("propio:") for x in z["g"]) and len(json.loads(str(z["meta"]))) == 3)

    # nada de esto cambió el estado ni el historial
    check("exportar no modifica incidentes ni historial",
          esc.store.load() == state and len(hist.all()) == 7)

    ok = sum(results.values())
    print(f"\nRESULTADO: {'OK' if ok == len(results) else 'FALLA'} ({ok}/{len(results)})")
    sys.exit(0 if ok == len(results) else 1)


if __name__ == "__main__":
    main()

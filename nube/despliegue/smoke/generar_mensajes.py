"""
Genera los mensajes de la prueba de humo, con el mismo formato que imprime el Master
(master/main/main.c y window_reassembly.c):

  smoke/caida_simulada.jsonl    enlace, impacto, caída confirmada por el collar y su ventana
  smoke/caida_solo_ia.jsonl     impacto que el collar descarta pero la ventana parece caída
  smoke/sos.jsonl               SOS (el collar lo manda 3 veces con el mismo ts_ms)
  eventos_prueba/*.json         los mismos mensajes como los entrega IoTDA a FunctionGraph,
                                más el del temporizador y uno de Telegram por APIG, para el
                                botón "Probar" de la consola de FunctionGraph

La ventana es sintética (caída libre, golpe, queda acostada), sin dataset.

Uso: python nube/despliegue/smoke/generar_mensajes.py
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np

AQUI = Path(__file__).resolve().parent
EVENTOS = AQUI.parent / "eventos_prueba"
DEVICE = "nicecatch-master-001"
TS = 734_512  # ms desde que arrancó el collar


def ventana_sintetica(caida: bool, seed: int = 7) -> np.ndarray:
    """400 muestras a 100 Hz (1,5 s antes y 2,5 s después del impacto), en g y °/s."""
    rng = np.random.default_rng(seed)
    w = np.zeros((400, 6))
    w[:, 2] = 1.0
    if caida:
        w[105:140, 2] = 0.25                      # caída libre ~0,35 s
        w[140:150, :3] = [0.6, 0.0, 0.6]
        w[150:153, :3] = [3.0, 1.0, 2.5]          # golpe
        w[155:, :3] = [1.0, 0.0, 0.05]            # queda acostada
        w[130:175, 3:] = [180.0, 60.0, 40.0]
    else:
        w[150:153, :3] = [0.3, 0.2, 2.6]
        w[146:160, 3:] = [40.0, 10.0, 5.0]
    w[:, :3] += rng.normal(0, 0.02, (400, 3))
    w[:, 3:] += rng.normal(0, 2.0, (400, 3))
    return w


def linea_ventana(sig: np.ndarray, wid: int, impact_ts: int, outcome: str) -> dict:
    counts = np.concatenate([np.round(sig[:, :3] * 4096), np.round(sig[:, 3:] * 65.5)], 1)
    counts = np.clip(counts, -32768, 32767).astype("<i2")
    return {"type": "window", "id": wid, "impact_ts_ms": impact_ts, "outcome": outcome, "hz": 100, "pre": 150,
            "n": len(sig), "accel_lsb_per_g": 4096, "gyro_lsb_per_dps": 65.5,
            "data": base64.b64encode(counts.tobytes()).decode()}


def evento(nombre: str, estado: str, ts: int, svm=1.0, pico=0.0, giro=0.0, incl=0.0) -> dict:
    return {"type": "event", "event": nombre, "state": estado, "ts_ms": ts, "svm_g": svm,
            "peak_impact_svm_g": pico, "peak_gyro_dps": giro, "tilt_change_deg": incl}


def caida_simulada() -> list[dict]:
    return [
        {"type": "link", "paired": True},
        {"type": "status", "active": True},
        evento("free_fall_suspected", "free_fall", TS - 450, 0.25),
        evento("impact_detected", "impact_confirm", TS, 3.95, 3.95, 190.0, 0.0),
        evento("fall_confirmed", "fall_confirmed", TS + 2600, 1.0, 3.95, 190.0, 84.0),
        linea_ventana(ventana_sintetica(True), 1, TS, "fall_confirmed"),
    ]


def caida_solo_ia() -> list[dict]:
    ts = TS + 60_000
    return [
        evento("impact_detected", "impact_confirm", ts, 3.95, 3.95, 190.0, 0.0),
        evento("false_alarm_not_still", "idle", ts + 2600, 1.0, 3.95, 190.0, 84.0),
        linea_ventana(ventana_sintetica(True, seed=8), 2, ts, "false_alarm_not_still"),
    ]


def sos() -> list[dict]:
    e = evento("sos", "idle", TS + 120_000)
    return [e, dict(e), dict(e)]


def como_iotda(msg: dict, device: str = DEVICE) -> dict:
    """Evento que la regla de reenvío de IoTDA le pasa a FunctionGraph (device.message / report)."""
    return {"resource": "device.message", "event": "report", "event_time": "20261202T150000Z",
            "notify_data": {"header": {"device_id": device, "product_id": "<product_id>", "node_id": device},
                            "body": {"topic": f"$oc/devices/{device}/sys/messages/up", "content": msg}}}


def eventos_prueba() -> dict[str, dict]:
    cs = caida_simulada()
    callback = {"update_id": 1, "callback_query": {"id": "cb1", "data": "ack:<id del incidente>",
                                                    "from": {"id": 111, "first_name": "Hija"},
                                                    "message": {"chat": {"id": 111}}}}
    return {
        "iotda_fall_confirmed.json": como_iotda(cs[4]),
        "iotda_window.json": como_iotda(cs[5]),
        "iotda_window_solo_ia.json": como_iotda(caida_solo_ia()[2]),
        "iotda_sos.json": como_iotda(sos()[0]),
        "iotda_status.json": como_iotda(cs[1]),
        "timer.json": {"version": "v1.0", "time": "2026-12-02T15:00:00+00:00", "trigger_type": "TIMER",
                       "trigger_name": "nicecatch-escalar", "user_event": "escalar"},
        "apig_telegram_callback.json": {
            "httpMethod": "POST", "path": "/nicecatch/telegram", "isBase64Encoded": True,
            "headers": {"content-type": "application/json",
                        "x-telegram-bot-api-secret-token": "<TELEGRAM_WEBHOOK_SECRET>"},
            "body": base64.b64encode(json.dumps(callback).encode()).decode()},
    }


def escribir_jsonl(path: Path, msgs: list[dict]) -> None:
    path.write_text("".join(json.dumps(m, separators=(",", ":")) + "\n" for m in msgs), encoding="utf-8")


def main():
    escribir_jsonl(AQUI / "caida_simulada.jsonl", caida_simulada())
    escribir_jsonl(AQUI / "caida_solo_ia.jsonl", caida_solo_ia())
    escribir_jsonl(AQUI / "sos.jsonl", sos())
    EVENTOS.mkdir(exist_ok=True)
    for nombre, ev in eventos_prueba().items():
        (EVENTOS / nombre).write_text(json.dumps(ev, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Listo: {AQUI}/*.jsonl y {EVENTOS}/*.json")


if __name__ == "__main__":
    main()

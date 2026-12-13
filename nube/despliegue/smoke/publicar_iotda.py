"""
Prueba de humo sin collar: publica en IoTDA, como si fuera el Master, las líneas de un
archivo .jsonl (por ejemplo smoke/caida_simulada.jsonl). Usa el mismo cliente MQTT, la
misma autenticación y el mismo formato que el puente (puente/serial_bridge.py), pero espera
la confirmación de cada mensaje (QoS 1) antes de seguir, para que no se pierda el último.

Credenciales solo por variables de entorno (las mismas del puente):
  IOTDA_HOST        dirección MQTTS de la instancia (Consola de IoTDA > Detalles de acceso)
  IOTDA_DEVICE_ID   id del dispositivo registrado
  IOTDA_SECRET      secreto del dispositivo
  IOTDA_CA          (opcional) certificado CA .pem; si no, el del sistema

Uso:
  python nube/despliegue/smoke/publicar_iotda.py nube/despliegue/smoke/caida_simulada.jsonl
  python nube/despliegue/smoke/publicar_iotda.py nube/despliegue/smoke/sos.jsonl --intervalo 0.2
  python nube/despliegue/smoke/publicar_iotda.py smoke/caida_simulada.jsonl --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

NUBE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(NUBE / "puente"))
sys.path.insert(0, str(NUBE))
from serial_bridge import FORWARDED_TYPES, iotda_payload, iotda_topic  # noqa: E402


def leer(path: Path) -> list[dict]:
    msgs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("{"):
            msg = json.loads(line)
            if msg.get("type") in FORWARDED_TYPES:
                msgs.append(msg)
    return msgs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("archivo", type=Path)
    ap.add_argument("--intervalo", type=float, default=1.0, help="segundos entre mensajes (1)")
    ap.add_argument("--dry-run", action="store_true", help="mostrar qué se publicaría, sin conectarse")
    args = ap.parse_args(argv)

    msgs = leer(args.archivo)
    device = os.environ.get("IOTDA_DEVICE_ID") or "<IOTDA_DEVICE_ID>"
    topic = iotda_topic(device)
    if args.dry_run:
        for m in msgs:
            payload = iotda_payload(m)
            print(f"[plan] PUBLISH {topic} qos=1 name={m['type']}"
                  f"{'/' + m['event'] if m.get('event') else ''} ({len(payload)} bytes)")
        print(f"{len(msgs)} mensajes")
        return 0

    host, secret = os.environ.get("IOTDA_HOST"), os.environ.get("IOTDA_SECRET")
    if not (host and secret and os.environ.get("IOTDA_DEVICE_ID")):
        sys.exit("Faltan IOTDA_HOST, IOTDA_DEVICE_ID o IOTDA_SECRET en el entorno")
    from serial_bridge import IotdaClient  # paho-mqtt

    client = IotdaClient(host, device, secret, 8883, os.environ.get("IOTDA_CA"))
    for _ in range(100):
        if client.connected:
            break
        time.sleep(0.1)
    if not client.connected:
        sys.exit("No se pudo conectar a IoTDA (revisar host, device id, secreto y certificado)")
    ok = 0
    for m in msgs:
        info = client.client.publish(client.topic, iotda_payload(m), qos=1)
        info.wait_for_publish(timeout=10)
        sent = info.is_published()
        ok += sent
        print(f"{'enviado' if sent else 'NO enviado'}: {m['type']} {m.get('event', '')}".rstrip())
        time.sleep(args.intervalo)
    client.client.loop_stop()
    client.client.disconnect()
    print(f"{ok}/{len(msgs)} mensajes publicados en {client.topic}")
    return 0 if ok == len(msgs) else 1


if __name__ == "__main__":
    sys.exit(main())

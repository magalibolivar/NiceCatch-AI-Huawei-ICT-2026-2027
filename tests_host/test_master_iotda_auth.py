"""
Cruza el código C del Master (iotda_proto.c, gl_hmac_sha256.c, uplink_msg.c)
con Python, para que publicar desde el Master por WiFi sea lo mismo que
publicar con el puente de la PC:

1. Contraseña de IoTDA: HMAC-SHA256(clave = AAAAMMDDHH en UTC, mensaje = secreto)
   con hmac/hashlib, en 300 combinaciones al azar + el ejemplo de la
   documentación de Huawei; y lo mismo que iotda_credentials() de
   nube/puente/serial_bridge.py.
2. Mensaje publicado: el mismo JSON que iotda_payload() del puente (byte a byte
   si la línea no tiene decimales; si tiene, igual al parsearlo, que es lo que
   hace FunctionGraph), y los mismos tipos reenviados (FORWARDED_TYPES).

    python tests_host/test_master_iotda_auth.py
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import random
import string
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HUAWEI_DOC = ("12345678", 1744592400, "c75150e6cb841417396819e4d2ee4358a416344a03a083e3a8567074ddec820a")


def build(tmp: Path) -> Path:
    exe = tmp / "test_master_iotda_cli"
    m = ROOT / "master" / "main"
    cmd = ["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", f"-I{m}",
           str(ROOT / "tests_host" / "test_master_iotda_cli.c"),
           str(m / "iotda_proto.c"), str(m / "gl_hmac_sha256.c"), str(m / "uplink_msg.c"), "-o", str(exe)]
    subprocess.run(cmd, check=True)
    return exe


def c_creds(exe: Path, device_id: str, secret: str, t: int) -> list[str]:
    out = subprocess.run([str(exe), "creds", device_id, secret, str(t)], check=True, capture_output=True, text=True)
    return out.stdout.splitlines()


def py_password(secret: str, t: int) -> str:
    ts = datetime.fromtimestamp(t, timezone.utc).strftime("%Y%m%d%H")
    return hmac.new(ts.encode(), secret.encode(), hashlib.sha256).hexdigest()


def load_bridge():
    """serial_bridge.py, si se puede importar (necesita nube/nicecatch)."""
    sys.path.insert(0, str(ROOT / "nube" / "puente"))
    try:
        import serial_bridge  # noqa: PLC0415
        return serial_bridge
    except Exception as exc:  # noqa: BLE001
        print(f"aviso: no se pudo importar serial_bridge.py ({exc}); solo se compara con hmac/hashlib")
        return None


def sample_lines() -> list[str]:
    window_data = base64.b64encode(bytes(random.getrandbits(8) for _ in range(4800))).decode()
    return [
        '{"type":"link","paired":true}',
        '{"type":"status","active":false}',
        '{"type":"event","event":"sos","state":"idle","ts_ms":123456,"svm_g":1.00,'
        '"peak_impact_svm_g":0.00,"peak_gyro_dps":0.0,"tilt_change_deg":0.0}',
        '{"type":"event","event":"fall_confirmed","state":"fall_confirmed","ts_ms":99,"svm_g":0.98,'
        '"peak_impact_svm_g":3.41,"peak_gyro_dps":250.5,"tilt_change_deg":78.2}',
        '{"type":"event","event":"ai_fall","state":"fall_confirmed","ts_ms":99,"svm_g":0.98,'
        '"peak_impact_svm_g":3.41,"peak_gyro_dps":250.5,"tilt_change_deg":78.2}',
        '{"type":"event","event":"impact_detected","state":"impact_confirm","ts_ms":98,"svm_g":3.41,'
        '"peak_impact_svm_g":3.41,"peak_gyro_dps":250.5,"tilt_change_deg":0.0}',
        '{"type":"window","id":7,"impact_ts_ms":123456,"outcome":"fall_confirmed","hz":100,"pre":150,"n":400,'
        f'"accel_lsb_per_g":4096,"gyro_lsb_per_dps":65.5,"data":"{window_data}"}}',
        '{"type":"window_incomplete","id":7,"received":21,"expected":22}',
        '{"type":"sample","seq":1,"ax":0.01,"ay":0.00,"az":1.00,"gx":0.1,"gy":0.0,"gz":0.0,"temp":30.0,'
        '"fall_state":"idle"}',
    ]


def main() -> int:
    random.seed(7)
    fails = 0
    bridge = load_bridge()
    with tempfile.TemporaryDirectory() as d:
        exe = build(Path(d))

        # 1. credenciales
        secret, t, want = HUAWEI_DOC
        got = c_creds(exe, "dev", secret, t)
        if got[2] != want:
            print(f"FALLA ejemplo de Huawei: {got[2]} != {want}")
            fails += 1
        for i in range(300):
            device_id = "".join(random.choices(string.ascii_letters + string.digits + "_", k=random.randint(1, 64)))
            secret = "".join(random.choices(string.printable[:94], k=random.randint(1, 100)))
            t = random.randint(0, 4102444800)
            c = c_creds(exe, device_id, secret, t)
            ts = datetime.fromtimestamp(t, timezone.utc).strftime("%Y%m%d%H")
            exp = [f"{device_id}_0_0_{ts}", device_id, py_password(secret, t)]
            if bridge is not None:
                b = bridge.iotda_credentials(device_id, secret, datetime.fromtimestamp(t, timezone.utc))
                if [b["client_id"], b["username"], b["password"]] != exp:
                    print(f"FALLA: el puente no coincide con hmac/hashlib en el caso {i}")
                    fails += 1
            if c != exp:
                print(f"FALLA credenciales caso {i}: C={c} Python={exp}")
                fails += 1

        # 2. mensajes publicados
        lines = sample_lines()
        out = subprocess.run([str(exe), "wrap"], input="\n".join(lines) + "\n", check=True,
                             capture_output=True, text=True).stdout.splitlines()
        forwarded = bridge.FORWARDED_TYPES if bridge is not None else {"window", "window_incomplete", "event",
                                                                        "status", "link"}
        for line, res in zip(lines, out):
            cls, payload = res.split(" ", 1)
            msg = json.loads(line)
            if (cls != "drop") != (msg["type"] in forwarded):
                print(f"FALLA reenvío de {msg['type']}: clase {cls}")
                fails += 1
            if cls == "drop":
                continue
            ref = (bridge.iotda_payload(msg) if bridge is not None
                   else json.dumps({"name": msg["type"], "content": msg}, separators=(",", ":")))
            if json.loads(payload) != json.loads(ref):
                print(f"FALLA payload de {msg['type']}:\n C  {payload[:200]}\n Py {ref[:200]}")
                fails += 1
            if "." not in line and payload != ref:
                print(f"FALLA payload de {msg['type']} no es idéntico byte a byte")
                fails += 1
            critical = msg["type"] == "event" and msg["event"] in ("fall_confirmed", "ai_fall", "sos")
            want_cls = "bulk" if msg["type"] == "window" else ("critical" if critical else "normal")
            if cls != want_cls:
                print(f"FALLA prioridad de {msg['type']}/{msg.get('event')}: {cls} (esperaba {want_cls})")
                fails += 1

    if fails:
        print(f"test_master_iotda_auth: {fails} FALLAS")
        return 1
    print("test_master_iotda_auth: OK (contraseña = hmac/hashlib y serial_bridge.py en 300 casos + ejemplo de "
          f"Huawei; payloads iguales a iotda_payload(){'' if bridge else ' (sin puente)'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

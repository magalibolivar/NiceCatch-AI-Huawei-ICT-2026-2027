"""
Verifica que la red del navegador (demo/nicecatch_cnn.js) da lo mismo que la de la nube (nube/nicecatch/cnn.py),
con ventanas reales de FallAllD codificadas como las manda el Master (int16 en base64) y con su outcome.
También compara la decisión (decide() en JS contra nicecatch/policy.py).

Uso: python demo/verificar_red_js.py <npz de FallAllD> [--n 300]   (necesita node)
"""
import argparse
import base64
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (ROOT / "nube", ROOT / "nube" / "entrenamiento", ROOT / "modelo"):
    sys.path.insert(0, str(p))

import state_machine as SM  # noqa: E402
from nicecatch.cnn import CnnModel  # noqa: E402
from nicecatch.policy import AI_TRIGGER, decide  # noqa: E402
from nicecatch.window import decode_window  # noqa: E402
from train_model import HZ, as_collar_window, load_npz_parts  # noqa: E402

ACC, GYR = 4096, 65.5
JS = r"""
const fs = require("fs");
const N = require(process.argv[2]);
global.window = {};
eval(fs.readFileSync(process.argv[3], "utf8"));
const m = new N.Model(window.NICECATCH_CNN);
const msgs = JSON.parse(fs.readFileSync(process.argv[4], "utf8"));
const out = msgs.map(msg => {
  const p = m.predict(N.decodeWindow(msg), msg.pre);
  return { p, action: N.decide(p, msg.outcome, m.threshold).action };
});
process.stdout.write(JSON.stringify(out));
"""


def mensajes(npz: Path, n: int, seed: int = 0) -> list[dict]:
    d = load_npz_parts(npz)
    sig = d["sig"].copy()
    sig[:, :, 3:] = np.clip(sig[:, :, 3:], -500, 500)
    rng = np.random.default_rng(seed)
    out = []
    for t in rng.permutation(len(sig)):
        for c in SM.run(sig[t], HZ, stop_on_confirm=False).candidates:
            w, pre = as_collar_window(sig[t], c.impact_idx)
            if len(w) < 400:
                continue
            cnt = np.concatenate([np.round(w[:, :3] * ACC), np.round(w[:, 3:] * GYR)], 1)
            cnt = np.clip(cnt, -32768, 32767).astype("<i2")
            outcome = "fall_confirmed" if c.confirmed else ("false_alarm_not_still" if len(out) % 3 else AI_TRIGGER)
            out.append({"type": "window", "id": len(out), "outcome": outcome, "hz": HZ, "pre": int(pre),
                        "n": int(len(w)), "accel_lsb_per_g": ACC, "gyro_lsb_per_dps": GYR,
                        "data": base64.b64encode(cnt.tobytes()).decode()})
            break
        if len(out) >= n:
            break
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("npz", type=Path)
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--cnn-js", type=Path, default=HERE / "data" / "cnn_v1.js")
    a = ap.parse_args(argv)
    node = shutil.which("node")
    if not node:
        print("[SALTEADO] no hay node")
        return 0
    msgs = mensajes(a.npz, a.n)
    model = CnnModel()
    with tempfile.TemporaryDirectory() as tmp:
        mp = Path(tmp) / "m.json"
        mp.write_text(json.dumps(msgs))
        sp = Path(tmp) / "run.js"
        sp.write_text(JS)
        res = json.loads(subprocess.run([node, str(sp), str(HERE / "nicecatch_cnn.js"), str(a.cnn_js), str(mp)],
                                        check=True, capture_output=True, text=True).stdout)
    diff, mismatch = 0.0, 0
    for msg, r in zip(msgs, res):
        p = model.predict_window(decode_window(msg)["signal"], msg["pre"])
        diff = max(diff, abs(p - r["p"]))
        mismatch += decide(p, msg["outcome"], model.threshold).action != r["action"]
    ok = diff < 1e-4 and mismatch == 0 and len(res) == len(msgs)
    print(f"[{'OK' if ok else 'FALLA'}] red en el navegador = red de la nube: {len(msgs)} ventanas, "
          f"diferencia máxima {diff:.2e}, decisiones distintas {mismatch}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

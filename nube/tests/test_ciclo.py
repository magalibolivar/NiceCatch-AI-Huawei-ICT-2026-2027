"""
Ciclo de aprendizaje seguro de punta a punta (sin nube): compuerta, registro, sombra, aprobación firmada,
promoción y vuelta atrás, con el mismo código que corre en FunctionGraph y un "OBS" en memoria.

  - v2 rechazada por la compuerta: no se puede activar aunque se pida; sí puede correr en sombra.
  - v3 aprobada por la compuerta pero sin aprobación humana firmada: no se activa.
  - v3 con aprobación firmada: se activa; borrar la variable vuelve a v1 (rollback).
  - Aprobación con otra clave, manifiesto o pesos cambiados después de aprobar, clave pública ausente:
    no se activa y la función sigue con v1 (falla cerrado).
  - La sombra nunca decide: la acción y el nivel salen siempre del modelo activo.

Uso: python nube/tests/test_ciclo.py
"""
import importlib
import json
import os
import sys
from pathlib import Path

NUBE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE / "tests"))

import nicecatch  # noqa: E402
from nicecatch import paquete as P  # noqa: E402
from nicecatch.ciclo import REGISTRY_PREFIX, sha256_bytes  # noqa: E402
from test_red import synthetic, window_line  # noqa: E402

results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


def make_version(store, version, cnn_bytes, gate_pass):
    from nicecatch.ciclo import REQUIRED_CHECKS
    checks = [{"regla": r, "ok": gate_pass} for r in REQUIRED_CHECKS]
    manifest = {"version": version, "files": {"cnn.json": sha256_bytes(cnn_bytes)}, "gate": {"pass": gate_pass, "checks": checks}}
    mb = json.dumps(manifest).encode()
    store[f"{REGISTRY_PREFIX}/{version}/manifest.json"] = mb
    store[f"{REGISTRY_PREFIX}/{version}/cnn.json"] = cnn_bytes
    return mb


def approve(store, version, priv, by="Magalí"):
    mb = store[f"{REGISTRY_PREFIX}/{version}/manifest.json"]
    cb = store[f"{REGISTRY_PREFIX}/{version}/cnn.json"]
    pkg = P.attach_signature(P.build_unsigned(json.loads(cb), int(version[1:])), b"\x30\x00")
    rec = P.approval_record(version, mb, cb, pkg, by)
    store[f"{REGISTRY_PREFIX}/{version}/aprobacion.json"] = rec
    store[f"{REGISTRY_PREFIX}/{version}/aprobacion.sig"] = P.sign(rec, priv)


def fresh(env: dict, store: dict, tmp_cache):
    for k in ("NICECATCH_MODEL_VERSION", "NICECATCH_SHADOW_VERSION", "NICECATCH_APPROVAL_PUBKEY"):
        os.environ.pop(k, None)
    os.environ.update(env)
    os.environ["NICECATCH_MODEL_CACHE"] = str(tmp_cache)
    importlib.reload(nicecatch)

    def fetch(key):
        if key not in store:
            raise FileNotFoundError(key)
        return store[key]
    nicecatch.set_registry_fetch(fetch)
    return nicecatch


def main():
    import base64
    import tempfile

    base = (NUBE / "nicecatch" / "cnn.json").read_bytes()
    spec = json.loads(base)
    # v3: pesos distintos (la última capa corrida) para poder distinguir qué modelo decide
    spec3 = json.loads(base)
    spec3["params"]["fc2.b"] = [spec["params"]["fc2.b"][0] + 4.0]
    v3 = json.dumps(spec3).encode()
    spec2 = json.loads(base)
    spec2["params"]["fc2.b"] = [spec["params"]["fc2.b"][0] - 6.0]
    v2 = json.dumps(spec2).encode()

    priv, pub = P.new_keypair()
    priv_other, _ = P.new_keypair()
    pub_b64 = base64.b64encode(pub).decode()
    store = {}
    make_version(store, "v2", v2, gate_pass=False)
    make_version(store, "v3", v3, gate_pass=True)
    adl = window_line(synthetic(False, 3), outcome="false_alarm_not_still")

    with tempfile.TemporaryDirectory() as d:
        cache = Path(d)
        nc = fresh({}, store, cache)
        r0 = nc.analyze_window_message(adl)
        check("sin variables: decide v1", nc.model_version() == "v1" and r0["model_version"] == "v1")

        nc = fresh({"NICECATCH_MODEL_VERSION": "v2", "NICECATCH_APPROVAL_PUBKEY": pub_b64}, store, cache)
        check("v2 (compuerta rechazada) no se activa aunque se pida: sigue v1",
              nc.model_version().startswith("v1") and "compuerta" in nc.model_version(), nc.model_version())

        nc = fresh({"NICECATCH_SHADOW_VERSION": "v2"}, store, cache)
        r = nc.analyze_window_message(adl)
        check("v2 sí corre en sombra, y la sombra no decide",
              r["shadow"]["version"] == "v2" and r["shadow"]["probability"] is not None
              and r["decision"]["action"] == r0["decision"]["action"]
              and abs(r["decision"]["probability"] - r0["decision"]["probability"]) < 1e-12)

        nc = fresh({"NICECATCH_MODEL_VERSION": "v3", "NICECATCH_APPROVAL_PUBKEY": pub_b64}, store, cache)
        check("v3 aprobada por la compuerta pero sin aprobación humana: no se activa",
              nc.model_version().startswith("v1") and "aprobación" in nc.model_version(), nc.model_version())

        approve(store, "v3", priv_other)
        nc = fresh({"NICECATCH_MODEL_VERSION": "v3", "NICECATCH_APPROVAL_PUBKEY": pub_b64}, store, cache)
        check("aprobación firmada con otra clave: no se activa", nc.model_version().startswith("v1"),
              nc.model_version())

        approve(store, "v3", priv)
        nc = fresh({"NICECATCH_MODEL_VERSION": "v3"}, store, cache)
        check("sin clave pública configurada: no se promueve nada (falla cerrado)",
              nc.model_version().startswith("v1") and "clave" in nc.model_version(), nc.model_version())

        nc = fresh({"NICECATCH_MODEL_VERSION": "v3", "NICECATCH_APPROVAL_PUBKEY": pub_b64}, store, cache)
        r3 = nc.analyze_window_message(adl)
        check("v3 con aprobación firmada válida: se activa y decide",
              nc.model_version() == "v3" and r3["model_version"] == "v3"
              and r3["decision"]["probability"] > r0["decision"]["probability"])

        nc = fresh({}, store, cache)
        rb = nc.analyze_window_message(adl)
        check("rollback: borrar NICECATCH_MODEL_VERSION vuelve a v1 (mismo resultado que al principio)",
              nc.model_version() == "v1" and abs(rb["decision"]["probability"] - r0["decision"]["probability"]) < 1e-12)

        tampered = dict(store)
        man = json.loads(store[f"{REGISTRY_PREFIX}/v3/manifest.json"]); man["x"] = 1
        tampered[f"{REGISTRY_PREFIX}/v3/manifest.json"] = json.dumps(man).encode()
        nc = fresh({"NICECATCH_MODEL_VERSION": "v3", "NICECATCH_APPROVAL_PUBKEY": pub_b64}, tampered, cache)
        check("manifiesto cambiado después de aprobar: no se activa", nc.model_version().startswith("v1"),
              nc.model_version())

        tampered = dict(store)
        tampered[f"{REGISTRY_PREFIX}/v3/cnn.json"] = v2
        nc = fresh({"NICECATCH_MODEL_VERSION": "v3", "NICECATCH_APPROVAL_PUBKEY": pub_b64}, tampered, cache)
        check("pesos cambiados en OBS: no se activa", nc.model_version().startswith("v1"), nc.model_version())

        # una versión aprobada con la compuerta ANTERIOR (sin la regla pareada ni anticolapso) no se activa
        old_gate = dict(store)
        man = json.loads(store[f"{REGISTRY_PREFIX}/v3/manifest.json"])
        man["gate"]["checks"] = [c for c in man["gate"]["checks"] if c["regla"] not in ("caidas_nuevas_perdidas", "sin_colapso")]
        old_gate[f"{REGISTRY_PREFIX}/v3/manifest.json"] = json.dumps(man).encode()
        approve(old_gate, "v3", priv)
        nc = fresh({"NICECATCH_MODEL_VERSION": "v3", "NICECATCH_APPROVAL_PUBKEY": pub_b64}, old_gate, cache)
        check("versión evaluada con la compuerta anterior (como v3 real): no se activa aunque esté aprobada",
              nc.model_version().startswith("v1") and "compuerta vigente" in nc.model_version(), nc.model_version())

        nc = fresh({"NICECATCH_MODEL_VERSION": "v3", "NICECATCH_APPROVAL_PUBKEY": pub_b64}, {}, cache)
        check("OBS inaccesible: sigue v1 y lo dice", nc.model_version().startswith("v1 (no se pudo activar v3"),
              nc.model_version())

    # compuerta pareada y anticolapso
    from nicecatch.ciclo import evaluate_gate
    base = {"pooled": {"tp": 10, "fp": 2, "fn": 2, "recall": 10 / 12, "detected": list(range(10)) + [20, 21],
                       "falls": list(range(12)), "trial_person": {str(i): "a" if i < 6 else "b" for i in range(30)}},
            "per_person": {}}
    same_net = {"pooled": {"tp": 10, "fp": 2, "fn": 2, "recall": 10 / 12, "detected": list(range(2, 12)) + [20, 21]},
                "per_person": {}, "numpy_diff": 0.0, "numpy_flips": 0, "prob_std": 0.4}
    g = evaluate_gate(same_net, base)
    check("compuerta pareada: mismo neto pero pierde 2 caídas de la misma persona -> rechaza",
          not g["pass"] and any(c["regla"] == "caidas_nuevas_perdidas" and not c["ok"] for c in g["checks"]))
    ok_c = {"pooled": {"tp": 11, "fp": 2, "fn": 1, "recall": 11 / 12, "detected": list(range(11)) + [20, 21]},
            "per_person": {}, "numpy_diff": 0.0, "numpy_flips": 0, "prob_std": 0.4}
    check("compuerta pareada: gana una y no pierde ninguna -> pasa", evaluate_gate(ok_c, base)["pass"])
    col = dict(ok_c, prob_std=0.001)
    check("compuerta: red colapsada (probabilidades casi constantes, como v2) -> rechaza",
          not evaluate_gate(col, base)["pass"])

    for k in ("NICECATCH_MODEL_VERSION", "NICECATCH_SHADOW_VERSION", "NICECATCH_APPROVAL_PUBKEY", "NICECATCH_MODEL_CACHE"):
        os.environ.pop(k, None)
    ok = sum(results.values())
    print(f"\nRESULTADO: {'OK' if ok == len(results) else 'FALLA'} ({ok}/{len(results)})")
    sys.exit(0 if ok == len(results) else 1)


if __name__ == "__main__":
    main()

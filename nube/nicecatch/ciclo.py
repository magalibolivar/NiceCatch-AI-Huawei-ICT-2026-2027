"""
Ciclo de aprendizaje seguro de NiceCatch: versiones, compuerta, sombra, promoción y vuelta atrás.

  1. Retroalimentación (escalation.py, `feedback`): clasificaciones de los contactos, respuestas
     del portador y caídas no detectadas. Se guardan con la ventana cruda (history.py, `senal`).
     NUNCA cambian el modelo que decide.
  2. Entrenamiento en ModelArts (entrenamiento/train_cnn_mindspore.py): valida por persona con
     umbrales elegidos sin fuga (entrenamiento/umbrales.py), compara contra la línea base y deja
     en OBS una versión candidata: cnn.json + cnn.mindir + manifest.json (hashes, datos, métricas,
     compuerta).
  3. Compuerta (`evaluate_gate`, reglas fijas): una candidata solo se puede activar si no pierde
     sensibilidad, no suma más de 3 falsas alarmas, ninguna persona pierde más de 10 puntos y la
     inferencia en numpy coincide con MindSpore.
  4. Sombra: NICECATCH_SHADOW_VERSION=vN corre la candidata en paralelo y guarda lo que HABRÍA
     decidido en cada registro (`shadow`); no avisa ni decide nada.
  5. Promoción manual: una persona cambia NICECATCH_MODEL_VERSION=vN en FunctionGraph. La función
     se niega a activar una versión sin compuerta aprobada o con hashes que no coinciden, y en ese
     caso sigue con la línea base empaquetada.
  6. Vuelta atrás: borrar NICECATCH_MODEL_VERSION (o ponerla en v1) vuelve a la línea base v1,
     que viaja dentro del paquete de la función y no depende de OBS.

Nota: el collar corre su propia copia de la red (edge_ai_weights.h). Promover una versión en la
nube sin reflashear el collar hace que la IA del collar y la de la nube dejen de ser la misma;
por eso el manifiesto lleva `edge` y la promoción se documenta junto con el firmware.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Callable

BASELINE_VERSION = "v1"
REGISTRY_PREFIX = "modelarts/registro"

# Reglas de la compuerta: fijas antes de entrenar, no se ajustan mirando una candidata.
GATE_RULES = {
    "max_recall_drop": 0.005,        # sensibilidad (collar O IA, por toma) no puede bajar más de 0,5 puntos
    "max_extra_fp": 3,               # falsas alarmas en actividades cotidianas: como mucho +3
    "max_person_recall_drop": 0.10,  # ninguna persona (con >= 5 caídas) pierde más de 10 puntos
    "min_person_falls": 5,
    "max_numpy_diff": 1e-4,          # la inferencia sin MindSpore (FunctionGraph) tiene que coincidir...
    "max_numpy_flips": 0,            # ...y no cambiar ninguna decisión (umbral 0,5) en las ventanas de control
    "max_new_missed": 2,             # pareado: caídas que la línea base detectaba y la candidata pierde (total)
    "max_new_missed_person": 1,      # ... y por persona
    "min_prob_std": 0.05,            # una red que da casi siempre lo mismo está colapsada (v2: 0,4988-0,5011)
}
# Con MindSpore 2.0 en CPU (imagen de ModelArts) predecir en lotes difiere hasta 4,5e-4 de predecir de a
# una ventana; el entrenamiento predice de a una (como el collar) y así coincide con numpy (~3e-9).


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def evaluate_gate(candidate: dict, baseline: dict, rules: dict | None = None) -> dict:
    """candidate / baseline: {"pooled": {tp, fp, fn, recall, ...}, "per_person": {persona: {tp, fn, recall}}}
    medidos con la MISMA validación (por persona) y los MISMOS umbrales fijos. candidate además
    trae "numpy_diff". Devuelve {"pass": bool, "checks": [...]}."""
    r = {**GATE_RULES, **(rules or {})}
    checks = []

    def add(name, ok, detail):
        checks.append({"regla": name, "ok": bool(ok), "detalle": detail})

    c, b = candidate["pooled"], baseline["pooled"]
    add("sensibilidad", c["recall"] >= b["recall"] - r["max_recall_drop"],
        f"{c['recall']:.4f} vs línea base {b['recall']:.4f} (tolerancia {r['max_recall_drop']})")
    add("falsas_alarmas", c["fp"] <= b["fp"] + r["max_extra_fp"],
        f"{c['fp']} vs línea base {b['fp']} (tolerancia +{r['max_extra_fp']})")
    worst = []
    for person, bm in baseline.get("per_person", {}).items():
        cm = candidate.get("per_person", {}).get(person)
        if cm is None or bm["tp"] + bm["fn"] < r["min_person_falls"]:
            continue
        drop = bm["recall"] - cm["recall"]
        if drop > r["max_person_recall_drop"]:
            worst.append(f"{person}: {bm['recall']:.2f} -> {cm['recall']:.2f}")
    add("por_persona", not worst, "; ".join(worst) or "ninguna persona pierde más de "
        f"{r['max_person_recall_drop']:.0%}")
    # Pareado (auditoría metodológica): contar caídas que la línea base detectaba y la candidata pierde,
    # no solo netos. Necesita "detected" (ids de ensayo detectados) y "falls" (ids de caídas) en los dos.
    if "detected" in c and "detected" in b and "falls" in b:
        falls = set(b["falls"])
        owner = b.get("trial_person", {})
        lost = sorted((falls & set(b["detected"])) - set(c["detected"]))
        per = {}
        for t in lost:
            k = owner.get(str(t), "?")
            per[k] = per.get(k, 0) + 1
        add("caidas_nuevas_perdidas", len(lost) <= r["max_new_missed"] and max(per.values(), default=0)
            <= r["max_new_missed_person"],
            f"{len(lost)} caídas que la línea base detectaba (máx. {r['max_new_missed']}; por persona máx. "
            f"{r['max_new_missed_person']}): {per or 'ninguna'}")
    if "prob_std" in candidate:
        add("sin_colapso", candidate["prob_std"] > r["min_prob_std"],
            f"desvío de las probabilidades {candidate['prob_std']:.4f} (mín. {r['min_prob_std']})")
    diff, flips = candidate.get("numpy_diff"), candidate.get("numpy_flips")
    add("numpy_igual_mindspore", diff is not None and diff <= r["max_numpy_diff"]
        and flips is not None and flips <= r["max_numpy_flips"],
        f"diferencia máxima {diff}; decisiones distintas: {flips}")
    return {"pass": all(ch["ok"] for ch in checks), "rules": r, "checks": checks}


# Reglas que tiene que haber evaluado (y aprobado) una versión para poder activarse HOY. Una versión
# evaluada con una compuerta anterior (p. ej. v3, sin la regla pareada) hay que volver a evaluarla.
REQUIRED_CHECKS = ("sensibilidad", "falsas_alarmas", "por_persona", "caidas_nuevas_perdidas", "sin_colapso",
                   "numpy_igual_mindspore")


def gate_missing_checks(manifest: dict) -> list[str]:
    done = {c.get("regla") for c in (manifest.get("gate") or {}).get("checks", [])}
    return [r for r in REQUIRED_CHECKS if r not in done]


def build_manifest(version: str, files: dict, **fields) -> dict:
    """files: {nombre: Path}. El manifiesto guarda el sha256 de cada archivo del modelo."""
    return {"format": "nicecatch-model-manifest-v1", "version": version,
            "files": {name: sha256_file(Path(p)) for name, p in files.items()}, **fields}


def verify_files(manifest: dict, folder: Path) -> list[str]:
    problems = []
    for name, digest in manifest.get("files", {}).items():
        p = Path(folder) / name
        if not p.exists():
            problems.append(f"falta {name}")
        elif sha256_file(p) != digest:
            problems.append(f"{name} no coincide con el manifiesto (sha256)")
    return problems


# --- Registro en OBS (lo usa FunctionGraph) ----------------------------------------------------

Fetch = Callable[[str], bytes]  # clave de OBS -> contenido; levanta excepción si no existe


def fetch_version(version: str, fetch: Fetch, cache_dir: Path | None = None, need_gate: bool = True,
                  approval_key: bytes | None = None) -> Path:
    """Baja manifest.json y cnn.json de `modelarts/registro/<version>/`, verifica los hashes y,
    si need_gate, que la compuerta esté aprobada. Devuelve la carpeta local. Levanta ValueError
    si algo no cierra (la función sigue con la línea base)."""
    if not version or "/" in version or ".." in version:
        raise ValueError(f"versión inválida: {version!r}")
    folder = Path(cache_dir or os.environ.get("NICECATCH_MODEL_CACHE", "/tmp/nicecatch_modelos")) / version
    folder.mkdir(parents=True, exist_ok=True)
    manifest_bytes = fetch(f"{REGISTRY_PREFIX}/{version}/manifest.json")
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    if manifest.get("version") != version:
        raise ValueError(f"el manifiesto dice {manifest.get('version')!r}, no {version!r}")
    if need_gate:
        missing = gate_missing_checks(manifest)
        if missing:
            raise ValueError(f"{version} no fue evaluada con la compuerta vigente (faltan: {', '.join(missing)})")
    if need_gate and not (manifest.get("gate") or {}).get("pass"):
        raise ValueError(f"{version} no pasó la compuerta: no se puede activar (sí se puede correr en sombra)")
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    data = fetch(f"{REGISTRY_PREFIX}/{version}/cnn.json")
    if sha256_bytes(data) != manifest.get("files", {}).get("cnn.json"):
        raise ValueError(f"{version}/cnn.json no coincide con el sha256 del manifiesto")
    if approval_key is not None:  # promoción: además, una persona la tiene que haber aprobado y firmado
        from .paquete import check_approval
        try:
            approval = fetch(f"{REGISTRY_PREFIX}/{version}/aprobacion.json")
            signature = fetch(f"{REGISTRY_PREFIX}/{version}/aprobacion.sig")
        except Exception as exc:
            raise ValueError(f"{version} no tiene aprobación firmada: no se puede activar") from exc
        rec = check_approval(version, approval, signature, manifest_bytes, data, approval_key)
        (folder / "aprobacion.json").write_bytes(approval)
        manifest["_aprobacion"] = rec
    (folder / "cnn.json").write_bytes(data)
    return folder

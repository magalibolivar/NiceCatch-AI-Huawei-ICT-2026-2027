"""
Ajustes del resumen de la mañana, que elige la titular por Telegram (/ajustes, en chat privado).

  - hora: 0–23 (hora local) o apagado; la variable NICECATCH_RESUMEN_HORA queda como valor por defecto;
  - qué trae: recordatorios, clima, movimiento y noche, cada uno se prende o se apaga.

Se guarda en un JSON (OBS o archivo). Lo de este módulo no manda nada: arma el texto y los botones y
aplica cada cambio; index.py lo conecta con Telegram y con el resumen.
"""
from __future__ import annotations

import re

PARTES = [("recordatorios", "🗓️ Recordatorios"), ("clima", "☀️ Clima"),
          ("movimiento", "🚶 Movimiento"), ("noche", "🛏️ Noche")]
NOMBRES = {k: v.split(" ", 1)[1].lower() for k, v in PARTES}


def cargar(store, hora_defecto: int | None) -> dict:
    """Ajustes guardados, con los valores por defecto para lo que no se guardó."""
    try:
        d = store.load() or {}
    except Exception:  # sin ajustes, el resumen sale como siempre
        d = {}
    hora = d["hora"] if "hora" in d else hora_defecto
    partes = {k: bool((d.get("partes") or {}).get(k, True)) for k, _ in PARTES}
    return {"hora": hora, "ultima_hora": d.get("ultima_hora", hora if hora is not None else hora_defecto or 8),
            "partes": partes}


def texto(cfg: dict) -> str:
    h = cfg["hora"]
    lineas = ["⚙️ Resumen de la mañana", "",
              f"🕗 Hora: {h}:00" if h is not None else "⏸️ Apagado: no se manda", "", "Qué trae:"]
    lineas += [f"{'✅' if cfg['partes'][k] else '⬜'} {nombre}" for k, nombre in PARTES]
    lineas += ["", "Tocá un botón para cambiarlo, o escribí por ejemplo «/ajustes hora 9» o «/ajustes sin clima»."]
    return "\n".join(lineas)


def botones(cfg: dict) -> list[list[tuple[str, str]]]:
    filas = [[("🕗 −1 h", "cfg:h-"), ("🕗 +1 h", "cfg:h+")]]
    ps = [(f"{'✅' if cfg['partes'][k] else '⬜'} {nombre}", f"cfg:{k}") for k, nombre in PARTES]
    filas += [ps[:2], ps[2:]]
    filas.append([("⏸️ Apagar el resumen", "cfg:off")] if cfg["hora"] is not None else [("▶️ Prender el resumen", "cfg:on")])
    return filas


def aplicar(cfg: dict, orden: str) -> tuple[dict, str]:
    """Aplica un botón («h+», «clima», «off»…) o un texto («hora 9», «sin clima», «apagado»).
    Devuelve los ajustes nuevos y un mensaje corto; si la orden no se entiende, no cambia nada."""
    cfg = {"hora": cfg["hora"], "ultima_hora": cfg["ultima_hora"], "partes": dict(cfg["partes"])}
    o = orden.strip().lower()
    if o in ("h+", "h-"):
        base = cfg["hora"] if cfg["hora"] is not None else cfg["ultima_hora"]
        cfg["hora"] = (base + (1 if o == "h+" else -1)) % 24
        cfg["ultima_hora"] = cfg["hora"]
        return cfg, f"🕗 El resumen sale a las {cfg['hora']}:00."
    m = re.fullmatch(r"(?:hora\s+)?(\d{1,2})(?::00)?(?:\s*h(?:s)?)?", o)
    if m and 0 <= int(m.group(1)) <= 23:
        cfg["hora"] = cfg["ultima_hora"] = int(m.group(1))
        return cfg, f"🕗 El resumen sale a las {cfg['hora']}:00."
    if o in ("off", "apagado", "apagar"):
        if cfg["hora"] is not None:
            cfg["ultima_hora"] = cfg["hora"]
        cfg["hora"] = None
        return cfg, "⏸️ Resumen apagado. Las alertas de caída y SOS siguen llegando igual."
    if o in ("on", "prendido", "prender"):
        cfg["hora"] = cfg["ultima_hora"]
        return cfg, f"▶️ Resumen prendido, a las {cfg['hora']}:00."
    if o in cfg["partes"]:
        cfg["partes"][o] = not cfg["partes"][o]
        return cfg, f"{'✅ Ahora trae' if cfg['partes'][o] else '⬜ Ya no trae'} {NOMBRES[o]}."
    m = re.fullmatch(r"(sin|con)\s+(\w+)", o)
    if m and m.group(2) in cfg["partes"]:
        cfg["partes"][m.group(2)] = m.group(1) == "con"
        return cfg, f"{'✅ Ahora trae' if m.group(1) == 'con' else '⬜ Ya no trae'} {NOMBRES[m.group(2)]}."
    return cfg, ""


def guardar(store, cfg: dict) -> None:
    store.save({"hora": cfg["hora"], "ultima_hora": cfg["ultima_hora"], "partes": cfg["partes"]})

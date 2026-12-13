"""
Métricas diarias tipo "anillo de salud", fase 1: solo con el acelerómetro del collar.

El collar manda cada 15 min un paquete con 15 resúmenes de 1 minuto (pulsera/main/activity_summary.c):
    [actividad_mg, pasos, quieto_s, postura, levantadas, acostado_s, std_min_mg, cobertura_s]
postura: 0 parado, 1 reclinado, 2 acostado, 3 sin datos. El Master le pone su hora (rx_unix).

Acá se guardan por día (un objeto JSON por día) y se calculan, por persona:
  día:    pasos, minutos activos, minutos caminando, cadencia al caminar seguido, primer movimiento,
          racha quieta más larga de día, horas con el collar puesto y activo
  noche:  hora de acostarse y de levantarse, tiempo en cama, descanso estimado (en cama y quieto),
          minutos inquietos, levantadas durante la noche
y se comparan con SU promedio de los últimos 14 días (mediana; hacen falta 7 días con datos).

Nada de esto es una medición médica: son patrones de movimiento para que la familia note cambios.
Sin pulso no hay etapas de sueño, frecuencia cardíaca, HRV ni SpO2 (fase 2, con otro sensor).
Umbrales elegidos con FallAllD (adultos jóvenes); a recalibrar con las tomas propias (F8).
"""

from __future__ import annotations

import json
import statistics
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

CAMPOS = ("actividad_mg", "pasos", "quieto_s", "postura", "levantadas", "acostado_s", "std_min_mg", "cobertura_s")
PARADO, RECLINADO, ACOSTADO, SIN_DATOS = 0, 1, 2, 3

# Umbrales (por minuto)
MIN_COBERTURA_S = 30        # un minuto "con datos" tiene al menos 30 s de muestras
ACTIVO_PASOS = 10           # minuto activo: 10 pasos o más...
ACTIVO_MG = 60              # ...o movimiento medio >= 60 mg
CAMINANDO_PASOS = 20        # minuto caminando
CAMINATA_SEGUIDA_PASOS = 40  # para la cadencia: minutos caminando de corrido
QUIETO_S = 50               # minuto quieto: 50 s o más sin moverse
INQUIETO_S = 30             # en cama y quieto menos de 30 s: minuto inquieto
CORTE_EN_CAMA_MIN = 20      # dentro de la noche, salir de la cama hasta 20 min no corta el período
DIA_DESDE_H, DIA_HASTA_H = 8, 22    # "de día" para la racha quieta
NOCHE_DESDE_H, NOCHE_HASTA_H = 20, 12  # la noche del día D va de D-1 20:00 a D 12:00
BASE_DIAS, BASE_MIN_DIAS = 14, 7


# ---------------------------------------------------------------- minutos desde los mensajes
def minutos_de_mensaje(msg: dict, t_llegada: float | None = None) -> list[dict]:
    """Los minutos de un mensaje {"type":"activity",...}: cada uno con t (inicio, unix) y sus campos.
    El último minuto terminó en rx_unix (hora del Master); si el Master no tenía hora, se usa la llegada."""
    rows = msg.get("min") or []
    fin = msg.get("rx_unix") or t_llegada
    if not fin or not rows:
        return []
    n = len(rows)
    out = []
    for i, row in enumerate(rows):
        if not isinstance(row, (list, tuple)) or len(row) != len(CAMPOS):
            continue
        m = dict(zip(CAMPOS, (int(x) for x in row)))
        m["t"] = int(round(fin)) - (n - i) * 60
        m["t"] -= m["t"] % 60  # alineado al minuto: un reenvío pisa el mismo minuto
        out.append(m)
    return out


def _fecha(t: float, tz) -> str:
    return datetime.fromtimestamp(t, tz).strftime("%Y-%m-%d")


class MinutosPorDia:
    """Minutos guardados por día local: un objeto por día ({"<t>": [campos...]}), para no leer cientos
    de registros sueltos al calcular. store_para(clave) -> objeto con load()/save(dict) (ObsStore,
    JsonFileStore o MemoryStore de escalation.py)."""

    def __init__(self, store_para, tz, device: str = ""):
        self.store_para = store_para
        self.tz = tz
        self.device = device
        self._lock = threading.Lock()
        self._cache: dict[str, list[dict]] = {}  # un informe lee cada día varias veces

    def _clave(self, fecha: str) -> str:
        return f"{self.device or 'collar'}/{fecha}.json"

    def agregar(self, minutos: list[dict]) -> int:
        por_dia: dict[str, list[dict]] = {}
        for m in minutos:
            por_dia.setdefault(_fecha(m["t"], self.tz), []).append(m)
        with self._lock:
            self._cache.clear()
            for fecha, ms in por_dia.items():
                store = self.store_para(self._clave(fecha))
                data = store.load() or {}
                for m in ms:
                    data[str(m["t"])] = [m[c] for c in CAMPOS]
                store.save(data)
        return len(minutos)

    def dia(self, fecha: str) -> list[dict]:
        if fecha in self._cache:
            return self._cache[fecha]
        data = self.store_para(self._clave(fecha)).load() or {}
        out = [dict(zip(CAMPOS, v), t=int(k)) for k, v in data.items() if isinstance(v, list) and len(v) == len(CAMPOS)]
        self._cache[fecha] = sorted(out, key=lambda m: m["t"])
        return self._cache[fecha]

    def rango(self, desde: datetime, hasta: datetime) -> list[dict]:
        """Minutos con desde <= t < hasta (fechas locales con tz)."""
        out, d = [], desde.date()
        while d <= hasta.date():
            out += [m for m in self.dia(d.isoformat()) if desde.timestamp() <= m["t"] < hasta.timestamp()]
            d += timedelta(days=1)
        return out


# ---------------------------------------------------------------- cálculo de un día
def _con_datos(m: dict) -> bool:
    return m["cobertura_s"] >= MIN_COBERTURA_S and (m["postura"] & 0x0F) != SIN_DATOS


def _en_cama(m: dict) -> bool:
    return _con_datos(m) and ((m["postura"] & 0x0F) == ACOSTADO or m["acostado_s"] >= 30)


def _hhmm(t: float | None, tz) -> str | None:
    return None if t is None else datetime.fromtimestamp(t, tz).strftime("%H:%M")


def _periodo_en_cama(noche: list[dict]) -> tuple[int, int] | None:
    """Índices [i, j] del período en cama más largo de la noche (cortes de hasta CORTE_EN_CAMA_MIN)."""
    mejor, inicio, ultimo, fuera = None, None, None, 0
    for k, m in enumerate(noche):
        if _en_cama(m):
            if inicio is None:
                inicio = k
            ultimo, fuera = k, 0
        elif inicio is not None:
            fuera += 1
            if fuera > CORTE_EN_CAMA_MIN:
                if mejor is None or (ultimo - inicio) > (mejor[1] - mejor[0]):
                    mejor = (inicio, ultimo)
                inicio, ultimo, fuera = None, None, 0
    if inicio is not None and (mejor is None or (ultimo - inicio) > (mejor[1] - mejor[0])):
        mejor = (inicio, ultimo)
    return mejor


def metricas_noche(noche: list[dict], tz) -> dict:
    con = [m for m in noche if _con_datos(m)]
    out = {"noche_min_con_datos": len(con)}
    p = _periodo_en_cama(noche)
    if p is None or (p[1] - p[0] + 1) < 60:
        out["en_cama"] = None
        return out
    i, j = p
    tramo = noche[i:j + 1]
    en_cama = [m for m in tramo if _en_cama(m)]
    # la última levantada (la de la mañana) cae en el minuto siguiente al período: no se cuenta
    out.update({
        "acostarse": _hhmm(noche[i]["t"], tz), "levantarse": _hhmm(noche[j]["t"] + 60, tz),
        "acostarse_t": noche[i]["t"], "levantarse_t": noche[j]["t"] + 60,
        "en_cama_min": len(en_cama),
        "descanso_estimado_min": sum(1 for m in en_cama if m["quieto_s"] >= QUIETO_S),
        "inquieto_min": sum(1 for m in en_cama if m["quieto_s"] < INQUIETO_S),
        "levantadas_noche": sum(m["levantadas"] for m in tramo[1:]),
        "en_cama": True,
    })
    return out


def metricas_dia(dia: list[dict], tz) -> dict:
    con = [m for m in dia if _con_datos(m)]
    pasos = sum(m["pasos"] for m in con)
    seguida = [m["pasos"] for m in con if m["pasos"] >= CAMINATA_SEGUIDA_PASOS]
    primer = next((m["t"] for m in con if m["pasos"] >= ACTIVO_PASOS
                   and datetime.fromtimestamp(m["t"], tz).hour >= 5), None)
    racha = mejor = 0
    for m in dia:
        h = datetime.fromtimestamp(m["t"], tz).hour
        if DIA_DESDE_H <= h < DIA_HASTA_H and _con_datos(m) and m["quieto_s"] >= QUIETO_S and m["pasos"] == 0:
            racha += 1
            mejor = max(mejor, racha)
        else:
            racha = 0
    return {
        "horas_con_collar": round(len(con) / 60, 1),
        "pasos": pasos,
        "minutos_activos": sum(1 for m in con if m["pasos"] >= ACTIVO_PASOS or m["actividad_mg"] >= ACTIVO_MG),
        "minutos_caminando": sum(1 for m in con if m["pasos"] >= CAMINANDO_PASOS),
        "cadencia_pasos_min": round(statistics.median(seguida)) if len(seguida) >= 3 else None,
        "primer_movimiento": _hhmm(primer, tz), "primer_movimiento_h": _hora_dec(primer, tz),
        "quieto_mas_largo_min": mejor,
    }


def _hora_dec(t, tz):
    if t is None:
        return None
    d = datetime.fromtimestamp(t, tz)
    return round(d.hour + d.minute / 60, 2)


def metricas(store: MinutosPorDia, fecha: str, tz) -> dict:
    """Métricas del día `fecha` (AAAA-MM-DD local) y de la noche que terminó esa mañana."""
    d0 = datetime.strptime(fecha, "%Y-%m-%d").replace(tzinfo=tz)
    dia = store.rango(d0, d0 + timedelta(days=1))
    noche = store.rango(d0 - timedelta(days=1) + timedelta(hours=NOCHE_DESDE_H), d0 + timedelta(hours=NOCHE_HASTA_H))
    out = {"fecha": fecha}
    out.update(metricas_dia(dia, tz))
    out.update(metricas_noche(noche, tz))
    out["dia_valido"] = out["horas_con_collar"] >= 8
    out["noche_valida"] = bool(out.get("en_cama"))
    return out


# ---------------------------------------------------------------- comparación con su rutina
COMPARABLES = {  # métrica -> (de qué día depende, cómo se nombra)
    "pasos": ("dia", "pasos"), "minutos_activos": ("dia", "minutos activos"),
    "cadencia_pasos_min": ("dia", "cadencia al caminar"), "primer_movimiento_h": ("dia", "primer movimiento"),
    "quieto_mas_largo_min": ("dia", "racha quieta más larga"), "en_cama_min": ("noche", "tiempo en cama"),
    "levantadas_noche": ("noche", "levantadas de noche"), "inquieto_min": ("noche", "minutos inquietos en cama"),
}


def base_personal(historial: list[dict]) -> dict:
    """Mediana de cada métrica sobre los días válidos de `historial` (los 14 anteriores)."""
    out = {"dias_dia": sum(1 for h in historial if h.get("dia_valido")),
           "dias_noche": sum(1 for h in historial if h.get("noche_valida"))}
    for k, (cual, _) in COMPARABLES.items():
        vals = [h[k] for h in historial if h.get(f"{cual}_valido" if cual == "dia" else "noche_valida")
                and h.get(k) is not None]
        out[k] = statistics.median(vals) if len(vals) >= BASE_MIN_DIAS else None
    return out


def desvios(hoy: dict, base: dict) -> list[str]:
    """Cambios que vale la pena contar a la familia. Reglas simples y explicables, sin puntaje."""
    av = []
    if hoy.get("noche_valida"):
        b = base.get("levantadas_noche")
        n = hoy["levantadas_noche"]
        if b is not None and n >= max(3, b + 2):
            av.append(f"Anoche se levantó {n} veces (lo habitual: {b:g}).")
        b = base.get("en_cama_min")
        if b is not None and abs(hoy["en_cama_min"] - b) >= 120:
            mas = "más" if hoy["en_cama_min"] > b else "menos"
            av.append(f"Estuvo en cama {_dur(abs(hoy['en_cama_min'] - b))} {mas} que lo habitual.")
    if hoy.get("dia_valido"):
        b = base.get("pasos")
        if b is not None and b >= 500 and hoy["pasos"] < 0.5 * b:
            av.append(f"Caminó bastante menos que lo habitual ({_miles(hoy['pasos'])} pasos; suele hacer {_miles(b)}).")
        b = base.get("cadencia_pasos_min")
        c = hoy.get("cadencia_pasos_min")
        if b is not None and c is not None and c < 0.9 * b:
            av.append(f"Camina más lento que su promedio ({c} pasos/min; suele {b:g}).")
        b = base.get("primer_movimiento_h")
        p = hoy.get("primer_movimiento_h")
        if b is not None and p is not None and p > b + 2:
            av.append(f"Empezó a moverse más tarde ({hoy['primer_movimiento']}).")
        b = base.get("quieto_mas_largo_min")
        q = hoy.get("quieto_mas_largo_min", 0)
        if q >= max(180, (b or 0) + 60):
            av.append(f"Estuvo {_dur(q)} seguidas sin moverse durante el día.")
    return av


def _dur(minutos: float) -> str:
    minutos = int(round(minutos))
    h, m = divmod(minutos, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


def _miles(n) -> str:
    return f"{int(round(n)):,}".replace(",", ".")


def informe(store: MinutosPorDia, fecha: str, tz) -> dict:
    """Métricas del día, su base de 14 días y los desvíos."""
    hoy = metricas(store, fecha, tz)
    d = datetime.strptime(fecha, "%Y-%m-%d")
    hist = [metricas(store, (d - timedelta(days=k)).strftime("%Y-%m-%d"), tz) for k in range(1, BASE_DIAS + 1)]
    base = base_personal(hist)
    return {"hoy": hoy, "base": base, "desvios": desvios(hoy, base),
            "aprendiendo": max(base["dias_dia"], base["dias_noche"]) < BASE_MIN_DIAS}


def texto_resumen(inf: dict, quien: str = "", movimiento: bool = True, noche: bool = True) -> str | None:
    """Líneas para el resumen de la mañana (por Telegram). None si no hay datos de ese día ni de esa noche,
    o si la titular apagó las dos partes (movimiento y noche) en /ajustes."""
    h = inf["hoy"]
    if not movimiento and not noche:
        return None
    if not h.get("dia_valido") and not h.get("noche_valida") and h["horas_con_collar"] < 1:
        return None
    d = datetime.strptime(h["fecha"], "%Y-%m-%d")
    dias = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
    lineas = [f"🚶 Movimiento del {dias[d.weekday()]} {d:%d/%m}{' de ' + quien if quien else ''}:"]
    if movimiento and h["horas_con_collar"] >= 1:
        cad = f" · camina a ~{h['cadencia_pasos_min']} pasos/min" if h.get("cadencia_pasos_min") else ""
        lineas.append(f"👣 {_miles(h['pasos'])} pasos · ⏱️ {_dur(h['minutos_activos'])} en movimiento{cad}")
        if not h["dia_valido"]:
            lineas.append(f"   (solo {h['horas_con_collar']:g} h con el collar puesto: el día queda incompleto)")
    if noche and h.get("noche_valida"):
        lev = h["levantadas_noche"]
        lineas.append(f"🛏️ Noche: en cama de {h['acostarse']} a {h['levantarse']} ({_dur(h['en_cama_min'])}), "
                      f"{'no se levantó' if lev == 0 else f'se levantó {lev} vez' if lev == 1 else f'se levantó {lev} veces'}")
    if inf["desvios"]:
        lineas.append("📌 Para tener en cuenta:")
        lineas += [f"• {x}" for x in inf["desvios"]]
    elif inf["aprendiendo"]:
        n = max(inf["base"]["dias_dia"], inf["base"]["dias_noche"])
        lineas.append(f"🌱 Todavía aprendiendo su rutina ({n} de {BASE_MIN_DIAS} días).")
    else:
        lineas.append("✅ Todo dentro de lo habitual para sus últimos 14 días.")
    return "\n".join(lineas)


# ---------------------------------------------------------------- aviso en el momento
def inactividad(minutos: list[dict], ahora: float, horas: float, tz) -> dict | None:
    """Si de día (DIA_DESDE_H a DIA_HASTA_H) el collar está puesto y activo pero no hubo pasos en las
    últimas `horas`, devuelve {"desde": "HH:MM", "horas": h}. Hace falta cobertura en al menos el 80 %
    del período (si el collar estuvo en pausa o sin enlace, no se avisa: no sabemos)."""
    local = datetime.fromtimestamp(ahora, tz)
    if horas <= 0 or not (DIA_DESDE_H <= local.hour < DIA_HASTA_H):
        return None
    desde = ahora - horas * 3600
    tramo = [m for m in minutos if desde <= m["t"] < ahora]
    con = [m for m in tramo if _con_datos(m)]
    if len(con) < 0.8 * horas * 60:
        return None
    if any(m["pasos"] >= ACTIVO_PASOS for m in con):
        return None
    ultimo = max((m["t"] for m in minutos if m["t"] < desde and m["pasos"] >= ACTIVO_PASOS), default=None)
    return {"desde": _hhmm(ultimo + 60 if ultimo else desde, tz), "horas": horas}

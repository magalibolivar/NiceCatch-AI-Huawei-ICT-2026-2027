"""
Clima y humedad para el agente de NiceCatch (idea de Flor: que la familia pregunte
"¿cómo está el día?" y que el resumen de la mañana lo traiga).

Usa Open-Meteo (https://open-meteo.com): gratis, sin clave, uso no comercial.
Si el proyecto pasa a ser un producto, hay que cambiar al plan comercial o a otro
proveedor; la interfaz (Weather.forecast) no cambia.

  NICECATCH_UBICACION   "lat,lon" (-34.61,-58.38) o el nombre de la ciudad ("Rosario").
                        Por defecto, Buenos Aires.

Solo datos: temperatura, sensación térmica, humedad, lluvia y viento, con marcas
simples (mucho calor, frío, lluvia probable, humedad alta). No da consejos médicos.
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Callable

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
DEFAULT_LOCATION = (-34.61, -58.38, "Buenos Aires")

# Códigos WMO que devuelve Open-Meteo
WMO = {0: "despejado", 1: "mayormente despejado", 2: "parcialmente nublado", 3: "nublado",
       45: "niebla", 48: "niebla con escarcha", 51: "llovizna leve", 53: "llovizna", 55: "llovizna intensa",
       56: "llovizna helada", 57: "llovizna helada intensa", 61: "lluvia leve", 63: "lluvia", 65: "lluvia fuerte",
       66: "lluvia helada", 67: "lluvia helada fuerte", 71: "nevada leve", 73: "nevada", 75: "nevada fuerte",
       77: "granizo fino", 80: "chaparrones leves", 81: "chaparrones", 82: "chaparrones fuertes",
       85: "nevadas aisladas", 86: "nevadas fuertes", 95: "tormenta", 96: "tormenta con granizo",
       99: "tormenta fuerte con granizo"}

def emoji_clima(estado: str) -> str:
    """Un emoji según el estado del cielo (texto de WMO)."""
    e = (estado or "").lower()
    for clave, emo in (("tormenta", "⛈️"), ("granizo", "🧊"), ("nev", "❄️"), ("chaparr", "🌧️"), ("lluvia", "🌧️"),
                       ("llovizna", "🌦️"), ("niebla", "🌫️"), ("parcialmente", "⛅"), ("mayormente", "🌤️"),
                       ("despejado", "☀️"), ("nublado", "☁️")):
        if clave in e:
            return emo
    return "🌡️"


HOT_C, COLD_C, RAIN_PCT, HUMID_PCT, WIND_KMH = 32, 5, 60, 80, 45


def _http_json(url: str, timeout: float) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_location(raw: str | None) -> tuple[float, float, str] | str:
    """(lat, lon, nombre) si vienen coordenadas; el texto si es un nombre de ciudad."""
    if not raw or not raw.strip():
        return DEFAULT_LOCATION
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) == 2:
        try:
            lat, lon = float(parts[0]), float(parts[1])
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return lat, lon, f"{lat:.2f}, {lon:.2f}"
        except ValueError:
            pass
    return raw.strip()


def _marks(tmax, tmin, rain, hum=None, wind=None) -> list[str]:
    out = []
    if tmax is not None and tmax >= HOT_C:
        out.append("mucho calor")
    if tmin is not None and tmin <= COLD_C:
        out.append("frío")
    if rain is not None and rain >= RAIN_PCT:
        out.append("lluvia probable")
    if hum is not None and hum >= HUMID_PCT:
        out.append("humedad alta")
    if wind is not None and wind >= WIND_KMH:
        out.append("viento fuerte")
    return out


class Weather:
    def __init__(self, location: str | None = None, fetch: Callable[[str, float], dict] | None = None,
                 timeout: float = 5.0):
        self.raw_location = location if location is not None else os.environ.get("NICECATCH_UBICACION")
        self.fetch = fetch or _http_json
        self.timeout = timeout
        self._resolved: tuple[float, float, str] | None = None

    def _location(self) -> tuple[float, float, str]:
        if self._resolved:
            return self._resolved
        loc = parse_location(self.raw_location)
        if isinstance(loc, str):
            q = urllib.parse.urlencode({"name": loc, "count": 1, "language": "es", "format": "json"})
            data = self.fetch(f"{GEOCODING_URL}?{q}", self.timeout)
            hits = data.get("results") or []
            if not hits:
                raise ValueError(f"no encontré la ciudad «{loc}»")
            h = hits[0]
            name = ", ".join(x for x in (h.get("name"), h.get("admin1"), h.get("country")) if x)
            loc = (float(h["latitude"]), float(h["longitude"]), name)
        self._resolved = loc
        return loc

    def forecast(self, dias: int = 1) -> dict:
        dias = max(1, min(int(dias or 1), 7))
        try:
            lat, lon, name = self._location()
            q = urllib.parse.urlencode({
                "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": dias,
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"})
            data = self.fetch(f"{FORECAST_URL}?{q}", self.timeout)
        except Exception as exc:
            return {"error": f"no pude consultar el clima: {exc}"}
        cur = data.get("current") or {}
        out = {"lugar": name, "fuente": "Open-Meteo"}
        if cur:
            out["ahora"] = {
                "hora": (cur.get("time") or "").replace("T", " "),
                "estado": WMO.get(cur.get("weather_code"), "sin dato"),
                "temperatura_c": cur.get("temperature_2m"),
                "sensacion_c": cur.get("apparent_temperature"),
                "humedad_pct": cur.get("relative_humidity_2m"),
                "viento_kmh": cur.get("wind_speed_10m"),
                "marcas": _marks(None, None, None, cur.get("relative_humidity_2m"), cur.get("wind_speed_10m")),
            }
        d = data.get("daily") or {}
        days = []
        for i, day in enumerate(d.get("time") or []):
            def g(k):
                v = d.get(k) or []
                return v[i] if i < len(v) else None
            days.append({"fecha": day, "estado": WMO.get(g("weather_code"), "sin dato"),
                         "maxima_c": g("temperature_2m_max"), "minima_c": g("temperature_2m_min"),
                         "prob_lluvia_pct": g("precipitation_probability_max"),
                         "marcas": _marks(g("temperature_2m_max"), g("temperature_2m_min"),
                                          g("precipitation_probability_max"))})
        out["dias"] = days
        return out

    def short_text(self) -> str:
        """Una línea para el resumen de la mañana."""
        f = self.forecast(1)
        if "error" in f:
            return "🌡️ Clima: no disponible ahora."
        now = f.get("ahora") or {}
        t = f["dias"][0] if f["dias"] else None
        lines = [f"{emoji_clima(t['estado']) if t else '🌡️'} Clima en {f['lugar']}" + (f": {t['estado']}" if t else "")]
        if now:
            lines.append(f"🌡️ Ahora {now['temperatura_c']:.0f} °C · 💧 humedad {now['humedad_pct']:.0f} %")
        if t:
            lines.append(f"🔺 Máx {t['maxima_c']:.0f} °C · 🔻 mín {t['minima_c']:.0f} °C · ☔ lluvia {t['prob_lluvia_pct'] or 0:.0f} %")
            marks = list(dict.fromkeys(t["marcas"] + now.get("marcas", [])))
            if marks:
                lines.append("⚠️ Ojo: " + ", ".join(marks))
        return "\n".join(lines)

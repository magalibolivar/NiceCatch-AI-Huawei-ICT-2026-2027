"""
Aviso de desconexión (B1): si el collar deja de hablar con el receptor, o el receptor deja de estar
conectado a Huawei Cloud, NiceCatch no puede avisar una caída. Este módulo lleva ese estado y arma los avisos.

Dos señales, sin cambiar el firmware:
  * collar ↔ receptor: el receptor (Master) ya manda {"type":"link","paired":false|true} cuando pierde o
    recupera el latido ESP-NOW del collar (cada 2 s). Un collar sin batería, lejos o apagado se ve así.
    El hardware no mide la batería: el aviso dice «puede haberse quedado sin batería», no lo afirma.
  * receptor ↔ nube: IoTDA marca el dispositivo OFFLINE cuando se corta su MQTT (keepalive de 120 s) y,
    con una regla de reenvío de «estado del dispositivo», le pasa a FunctionGraph
    {"resource":"device.status","event":"update","notify_data":{"header":{"device_id"},"body":{"status"}}}.

Para no cansar con avisos (un collar que se saca para bañarse o cargar), se avisa recién después de
`minutos` seguidos sin conexión, una sola vez por episodio, y al volver se manda un «volvió a conectarse»
solo si antes se avisó. No es una alerta de caída: no escala ni lleva botones.
"""
from __future__ import annotations

import time
from datetime import datetime, tzinfo

PARTES = ("collar", "receptor")
DEFECTO_MIN = {"collar": 30, "receptor": 10}


def minutos_de(texto: str | None, parte: str) -> float:
    """NICECATCH_DESCONEXION_MIN: «30» (para las dos), «collar=30,receptor=10», o «0» para no avisar."""
    out = dict(DEFECTO_MIN)
    t = (texto or "").strip()
    if not t:
        return float(out[parte])
    try:
        if "=" not in t:
            return max(0.0, float(t))
        for par in t.split(","):
            k, v = par.split("=", 1)
            if k.strip() in out:
                out[k.strip()] = max(0.0, float(v))
    except ValueError:
        pass
    return float(out[parte])


def estado_de_iotda(event: dict) -> tuple[str, bool] | None:
    """(device_id, conectado) si el evento es un cambio de estado de IoTDA; None si es otra cosa.
    ABNORMAL y FROZEN cuentan como desconectado; un estado desconocido se ignora."""
    if event.get("resource") != "device.status":
        return None
    nd = event.get("notify_data") or {}
    status = str((nd.get("body") or {}).get("status", "")).upper()
    device = (nd.get("header") or {}).get("device_id", "desconocido")
    if status == "ONLINE":
        return device, True
    if status in ("OFFLINE", "ABNORMAL", "FROZEN"):
        return device, False
    return None


class Conexion:
    def __init__(self, store, tz: tzinfo, persona: str = ""):
        self.store, self.tz = store, tz
        self.quien = persona or "la persona"

    def _cargar(self) -> dict:
        e = self.store.load() or {}
        return {p: dict(e.get(p) or {"ok": True}) for p in PARTES}

    def _hora(self, t: float) -> str:
        return datetime.fromtimestamp(t, self.tz).strftime("%H:%M")

    def cambio(self, parte: str, conectado: bool, t: float | None = None) -> str | None:
        """Registra que `parte` se conectó o desconectó. Devuelve el «volvió a conectarse» si corresponde."""
        t = time.time() if t is None else t
        e = self._cargar()
        antes = e[parte]
        msg = None
        if conectado:
            if not antes.get("ok") and antes.get("avisado"):
                cosa = "El collar" if parte == "collar" else "El receptor de la casa"
                msg = f"✅ {cosa} de {self.quien} volvió a conectarse ({self._hora(t)}). NiceCatch vuelve a poder avisar."
            e[parte] = {"ok": True, "desde": t}
        elif antes.get("ok", True):  # recién se cortó: arranca el episodio (si ya estaba cortado, no se pisa)
            e[parte] = {"ok": False, "desde": t, "avisado": False}
        self.store.save(e)
        return msg

    def pendientes(self, minutos: dict[str, float], t: float | None = None) -> list[str]:
        """Avisos de las partes que llevan `minutos[parte]` o más sin conexión y todavía no se avisaron.
        Si el receptor está cortado, del collar no se puede saber nada: se avisa solo lo del receptor."""
        t = time.time() if t is None else t
        e = self._cargar()
        out = []
        for parte in ("receptor", "collar"):
            s = e[parte]
            lim = minutos.get(parte, 0)
            if s.get("ok", True) or s.get("avisado") or lim <= 0 or t - s.get("desde", t) < lim * 60:
                continue
            if parte == "collar" and not e["receptor"].get("ok", True):
                continue
            n = int((t - s["desde"]) // 60)
            if parte == "collar":
                out.append(f"🔌 El collar de {self.quien} no se conecta con el receptor desde las {self._hora(s['desde'])} "
                           f"({n} min).\nPuede haberse quedado sin batería, estar fuera de alcance o habérselo sacado. "
                           "Mientras tanto, NiceCatch no puede avisar una caída.\nℹ️ No es una alerta de caída; si no es "
                           "algo esperado, vale la pena llamar 📞")
            else:
                out.append(f"📡 El receptor de la casa de {self.quien} está sin conexión desde las {self._hora(s['desde'])} "
                           f"({n} min).\nPuede ser un corte de luz o de WiFi. Mientras tanto, NiceCatch no puede avisar "
                           "una caída.\nℹ️ No es una alerta de caída; si no es algo esperado, vale la pena llamar 📞")
            s["avisado"] = True
        if out:
            self.store.save(e)
        return out

    def resumen(self) -> dict:
        """Estado actual (para el agente y el panel): {"collar": {...}, "receptor": {...}}."""
        return self._cargar()

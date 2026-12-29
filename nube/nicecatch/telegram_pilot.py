"""Scoped bridge for the virtual collar. Only called for Telegram-originated private messages."""
import hashlib
import hmac
import json
import re
import time
import urllib.request

URL = "https://nicecatch.com.ar/panel/internal/v1/telegram"
KEY = re.compile(r"[a-f0-9]{64}")
CODE = re.compile(r"nc1_[A-Za-z0-9_-]{22}")
INVITE = re.compile(r"nci1_[A-Za-z0-9_-]{22}")
VERIFY = re.compile(r"[A-F0-9]{8}")
ID = re.compile(r"[1-9][0-9]{0,15}")
LINK = re.compile(r"https://nicecatch\.com\.ar/panel/#[A-Za-z0-9_-]{43}\.[a-f0-9]{64}")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_bridge(key, payload):
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    stamp = str(int(time.time()))
    sig = hmac.new(key.encode("ascii"), stamp.encode("ascii") + b"\n" + body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "Content-Type": "application/json", "X-NC-Time": stamp, "X-NC-Signature": sig,
        "User-Agent": "NiceCatch-FunctionGraph/1.0 (+https://nicecatch.com.ar)"
    })
    with urllib.request.build_opener(NoRedirect).open(req, timeout=4) as res:
        raw = res.read(2049)
        if res.status != 200 or len(raw) > 2048:
            raise ValueError("bridge unavailable")
        out = json.loads(raw)
        if not isinstance(out, dict):
            raise ValueError("bridge response")
        return out


def pilot_message(message, key, call=request_bridge):
    """Return text for pilot commands, or None to preserve original bot behavior."""
    if not isinstance(key, str) or not KEY.fullmatch(key) or not message:
        return None
    cmd = message["text"].strip().split()
    if not cmd:
        return None
    name = cmd[0].lower()
    claim = name == "/vincular"
    invite = name == "/aceptar"
    login = (name == "/panel" and len(cmd) == 1) or cmd == ["/start", "panel"]
    consent = len(cmd) == 1 and name in ("/activar_alertas", "/desactivar_alertas")
    if not claim and not login and not invite and not consent:
        return None
    sender = message.get("from_id")
    if message.get("chat_type") != "private" or not isinstance(sender, str) or not ID.fullmatch(sender) or sender != message.get("chat_id"):
        return None
    if consent:
        enable = name == "/activar_alertas"
        try:
            res = call(key, {"action": "consent_on" if enable else "consent_off", "telegram_id": sender})
        except Exception:
            return "No pude registrar tu preferencia. Intenta nuevamente."
        if res.get("ok") is not True:
            return "El titular debe autorizarte primero con permiso de alertas."
        return ("Aceptaste recibir avisos marcados SIMULACION del collar virtual. "
                "El titular debe agregarte en Personas y permisos > Contactos de alertas. "
                "Para dejar de recibirlos, usa /desactivar_alertas." if enable else
                "Dejaste de aceptar avisos de prueba del collar virtual.")
    if claim and (len(cmd) != 2 or not CODE.fullmatch(cmd[1])):
        return "Usa /vincular seguido del codigo que aparece en tu collar virtual."
    if invite and (len(cmd) != 2 or not INVITE.fullmatch(cmd[1])):
        return "Usa /aceptar seguido del codigo de invitacion del titular."
    payload = {"action": "claim" if claim else "accept_invite" if invite else "login", "telegram_id": sender}
    if claim or invite:
        payload["code"] = cmd[1]
    try:
        res = call(key, payload)
    except Exception:
        # Never include bearer material, payload or exception details in logs.
        return "No pude conectar con la vinculacion o invitacion de prueba. Intenta nuevamente." if claim or invite else None
    if claim:
        return ("Collar virtual vinculado. Escribi /panel para ingresar como titular."
                if res.get("ok") is True else "Codigo invalido, vencido o collar ya vinculado. Si ya sos titular, usa /panel.")
    if invite:
        verification = res.get("verification")
        if res.get("ok") is True and isinstance(verification, str) and VERIFY.fullmatch(verification):
            return ("Solicitud de acceso recibida. Compartile al titular este codigo de verificacion por privado: "
                    + verification + ". Cuando lo apruebe, escribi /panel. No te agrega a los avisos de emergencia.")
        return "Invitacion invalida, vencida o ya utilizada. Pedi otra al titular."
    if res.get("ok") is True and isinstance(res.get("url"), str) and LINK.fullmatch(res["url"]):
        role = "invitado" if res.get("role") == "guest" else "titular"
        return "Acceso de " + role + " al collar virtual (un solo uso, vence en 15 minutos):\n" + res["url"]
    if res.get("reason") == "wait":
        return "Espera 15 segundos antes de pedir otro enlace."
    return None

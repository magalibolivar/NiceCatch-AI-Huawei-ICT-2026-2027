"""
Paquetes de modelo firmados y aprobación de versiones.

1. Paquete para el collar (pulsera/main/model_update.h, mismo formato byte a byte):
   cabecera de 64 B + 2737 float32 (normalización + pesos de la red) + firma ECDSA P-256 (DER).
2. Aprobación de una versión del registro (modelarts/registro/vN/aprobacion.json + .sig):
   quién la aprobó, cuándo, y los sha256 del manifiesto, de cnn.json y del paquete del collar.
   FunctionGraph solo promueve una versión si esta firma es válida con la clave pública de aprobación.

Firmar necesita la clave PRIVADA, que tiene solo la persona que aprueba (nunca en el repo, OBS ni la
función) y la librería `cryptography`. Verificar NO necesita nada: verify_p256() es Python puro, para
que corra en FunctionGraph sin dependencias.
"""

from __future__ import annotations

import hashlib
import json
import struct
import time

import numpy as np

MAGIC = b"NCM1"
HEADER_LEN = 64
N_FLOATS = 2737
ORDER = [("norm_mean", (4,)), ("norm_std", (4,)), ("conv1.w", (8, 4, 7)), ("conv1.b", (8,)),
         ("conv2.w", (16, 8, 5)), ("conv2.b", (16,)), ("conv3.w", (16, 16, 5)), ("conv3.b", (16,)),
         ("fc1.w", (16, 32)), ("fc1.b", (16,)), ("fc2.w", (1, 16)), ("fc2.b", (1,))]


# ---------------------------------------------------------------- paquete del collar
def flat_weights(spec: dict) -> np.ndarray:
    """cnn.json -> los 2737 float32 en el orden de edge_ai_weights_from_flat()."""
    if spec.get("format") != "nicecatch-cnn-v1":
        raise ValueError("cnn.json no es nicecatch-cnn-v1")
    parts = []
    for name, shape in ORDER:
        v = np.asarray(spec[name.replace(".", "_")] if name.startswith("norm") else spec["params"][name], np.float32)
        if v.shape != shape:
            raise ValueError(f"{name}: forma {v.shape}, el collar espera {shape}")
        parts.append(v.ravel())
    flat = np.concatenate(parts).astype("<f4")
    assert flat.size == N_FLOATS
    return flat


def build_unsigned(spec: dict, version: int, created: int | None = None) -> bytes:
    if version <= 1:
        raise ValueError("la versión 1 es la que viene en el firmware; los paquetes empiezan en 2")
    payload = flat_weights(spec).tobytes()
    header = (MAGIC + struct.pack("<HHIII", HEADER_LEN, 1, version, N_FLOATS, len(payload))
              + hashlib.sha256(payload).digest() + struct.pack("<I", int(created or time.time())) + bytes(8))
    assert len(header) == HEADER_LEN
    return header + payload


def attach_signature(unsigned: bytes, sig_der: bytes) -> bytes:
    return unsigned + struct.pack("<H", len(sig_der)) + sig_der


def parse(pkg: bytes) -> dict:
    """Lee el paquete sin verificar (para informes)."""
    if pkg[:4] != MAGIC:
        raise ValueError("no es un paquete NCM1")
    hl, fmt, version, n, plen = struct.unpack_from("<HHIII", pkg, 4)
    created, = struct.unpack_from("<I", pkg, 52)
    signed = HEADER_LEN + plen
    slen, = struct.unpack_from("<H", pkg, signed)
    return {"version": version, "format": fmt, "n_floats": n, "payload_sha256": pkg[20:52].hex(),
            "created": created, "signed": pkg[:signed], "signature": pkg[signed + 2: signed + 2 + slen],
            "weights": np.frombuffer(pkg, "<f4", n, HEADER_LEN)}


# ---------------------------------------------------------------- firma (solo quien aprueba)
def sign(data: bytes, private_key_pem: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = serialization.load_pem_private_key(private_key_pem, password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
        raise ValueError("la clave de aprobación tiene que ser ECDSA P-256")
    return key.sign(data, ec.ECDSA(hashes.SHA256()))


def new_keypair() -> tuple[bytes, bytes]:
    """(privada PEM, pública DER SubjectPublicKeyInfo)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    k = ec.generate_private_key(ec.SECP256R1())
    priv = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                           serialization.NoEncryption())
    pub = k.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return priv, pub


# ---------------------------------------------------------------- verificación en Python puro (P-256)
_P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
_A = _P - 3
_N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
_G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
      0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)
_B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b


def _add(p, q):
    if p is None:
        return q
    if q is None:
        return p
    if p[0] == q[0] and (p[1] + q[1]) % _P == 0:
        return None
    if p == q:
        lam = (3 * p[0] * p[0] + _A) * pow(2 * p[1], -1, _P) % _P
    else:
        lam = (q[1] - p[1]) * pow(q[0] - p[0], -1, _P) % _P
    x = (lam * lam - p[0] - q[0]) % _P
    return x, (lam * (p[0] - x) - p[1]) % _P


def _mul(k, p):
    r = None
    while k:
        if k & 1:
            r = _add(r, p)
        p = _add(p, p)
        k >>= 1
    return r


def _der_len(b: bytes, i: int) -> tuple[int, int]:
    n = b[i]
    if n < 0x80:
        return n, i + 1
    k = n & 0x7f
    return int.from_bytes(b[i + 1:i + 1 + k], "big"), i + 1 + k


def _der_int(b: bytes, i: int) -> tuple[int, int]:
    if b[i] != 0x02:
        raise ValueError("DER: se esperaba INTEGER")
    n, i = _der_len(b, i + 1)
    return int.from_bytes(b[i:i + n], "big"), i + n


def public_point(spki_der: bytes) -> tuple[int, int]:
    """Punto público de una SubjectPublicKeyInfo P-256 (sin compresión)."""
    k = spki_der.rfind(b"\x00\x04")  # BIT STRING sin bits sobrantes + punto sin comprimir
    if k < 0 or len(spki_der) - (k + 1) != 65:
        raise ValueError("clave pública P-256 inválida")
    pt = spki_der[k + 2:]
    x, y = int.from_bytes(pt[:32], "big"), int.from_bytes(pt[32:], "big")
    if (y * y - (x * x * x + _A * x + _B)) % _P:
        raise ValueError("el punto no está en la curva P-256")
    return x, y


def verify_p256(data: bytes, sig_der: bytes, spki_der: bytes) -> bool:
    try:
        q = public_point(spki_der)
        if sig_der[0] != 0x30:
            return False
        _, i = _der_len(sig_der, 1)
        r, i = _der_int(sig_der, i)
        s, i = _der_int(sig_der, i)
    except (ValueError, IndexError):
        return False
    if not (1 <= r < _N and 1 <= s < _N):
        return False
    e = int.from_bytes(hashlib.sha256(data).digest(), "big")
    w = pow(s, -1, _N)
    pt = _add(_mul(e * w % _N, _G), _mul(r * w % _N, q))
    return pt is not None and pt[0] % _N == r


# ---------------------------------------------------------------- aprobación de una versión
def approval_record(version: str, manifest_bytes: bytes, cnn_bytes: bytes, package: bytes, by: str,
                    note: str = "", t: float | None = None) -> bytes:
    rec = {"format": "nicecatch-aprobacion-v1", "version": version, "aprobada_por": by,
           "aprobada_en": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t or time.time())),
           "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
           "cnn_json_sha256": hashlib.sha256(cnn_bytes).hexdigest(),
           "paquete_collar_sha256": hashlib.sha256(package).hexdigest(), "nota": note}
    return json.dumps(rec, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8")


def check_approval(version: str, approval: bytes, signature: bytes, manifest_bytes: bytes, cnn_bytes: bytes,
                   spki_der: bytes) -> dict:
    """Levanta ValueError si la aprobación no es válida para estos archivos."""
    if not verify_p256(approval, signature, spki_der):
        raise ValueError(f"{version}: la firma de aprobación no es válida")
    rec = json.loads(approval.decode("utf-8"))
    if rec.get("version") != version:
        raise ValueError(f"la aprobación es de {rec.get('version')!r}, no de {version!r}")
    if rec.get("manifest_sha256") != hashlib.sha256(manifest_bytes).hexdigest():
        raise ValueError(f"{version}: el manifiesto cambió después de la aprobación")
    if rec.get("cnn_json_sha256") != hashlib.sha256(cnn_bytes).hexdigest():
        raise ValueError(f"{version}: cnn.json cambió después de la aprobación")
    return rec

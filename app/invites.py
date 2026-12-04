"""11.0.0: invite codes and the hosted server's certificate.

An invite code is how a GM hands a player everything needed to join a game
hosted on the GM's PC: the addresses, port, database, login and password,
and the fingerprint of the host's TLS certificate. It is a SECRET (it holds
the database password): the GM sends it privately. LAN discovery never
carries any of the secret parts.

The player's LSH fetches the host's certificate (PostgreSQL SSLRequest +
TLS handshake), checks its fingerprint against the code, saves it and from
then on connects with ``sslmode=verify-ca`` using that certificate as root.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import socket
import ssl
import struct
import zlib
from dataclasses import dataclass

PREFIX = "LSH1"
DAMAGED = "This invite code is damaged or incomplete. Ask the GM to send it again."
SSL_REQUEST = struct.pack("!ii", 8, 80877103)


@dataclass(frozen=True)
class Invite:
    name: str
    system: str
    hosts: tuple
    port: int
    database: str
    username: str
    password: str
    fingerprint: str


def pack(data: dict, prefix: str) -> str:
    """JSON -> zlib(9) -> base32 without padding, groups of 5 joined by '-', prefix first."""
    packed = zlib.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9)
    text = base64.b32encode(packed).decode("ascii").rstrip("=")
    return "-".join([prefix] + [text[i:i + 5] for i in range(0, len(text), 5)])


def clean(text: str, prefix: str) -> str:
    """Tolerant cleaning: whitespace/dashes removed, upper-cased, junk before the prefix and trailing non-base32 dropped."""
    raw = "".join(str(text or "").split()).replace("-", "").upper()
    # 11.0.10: pasted from a chat (`code`, ```code```, "here is the code: ...", a quote) it was "damaged"
    start = raw.find(prefix)
    if start > 0:
        raw = raw[start:]
    return re.sub(r"[^A-Z2-7]+$", "", raw)


def unpack(text: str, prefix: str) -> dict:
    """The inverse of pack(); raises ValueError(DAMAGED) when the text is not a code with that prefix."""
    raw = clean(text, prefix)
    if not raw.startswith(prefix) or len(raw) <= len(prefix):
        raise ValueError(DAMAGED)
    body = raw[len(prefix):]
    try:
        packed = base64.b32decode(body + "=" * (-len(body) % 8))
        data = json.loads(zlib.decompress(packed).decode("utf-8"))
    except (binascii.Error, zlib.error, ValueError, TypeError, UnicodeDecodeError):
        raise ValueError(DAMAGED) from None
    if not isinstance(data, dict):
        raise ValueError(DAMAGED)
    return data


def encode_invite(invite: Invite) -> str:
    return pack({"v": 1, "n": invite.name, "s": invite.system, "h": list(invite.hosts), "p": int(invite.port),
                 "d": invite.database, "u": invite.username, "w": invite.password, "f": invite.fingerprint}, PREFIX)


def decode_invite(text: str) -> Invite:
    data = unpack(text, PREFIX)
    try:
        if data.get("v") != 1:
            raise ValueError("version")
        if not isinstance(data["h"], list) or isinstance(data["p"], bool)                 or not all(isinstance(host, str) and host.strip() for host in data["h"]):
            raise ValueError("addresses")
        invite = Invite(name=str(data["n"]), system=str(data["s"]), hosts=tuple(str(h) for h in data["h"]),
                        port=int(data["p"]), database=str(data["d"]), username=str(data["u"]),
                        password=str(data["w"]), fingerprint=str(data["f"]))
    except (ValueError, KeyError, TypeError):
        raise ValueError(DAMAGED) from None
    if not invite.hosts or not invite.database or not invite.username or not 1 <= invite.port <= 65535:
        raise ValueError(DAMAGED)
    return invite


def fingerprint(der: bytes) -> str:
    """SHA-256 of a DER certificate: 32 upper-case hex pairs joined by ':'."""
    digest = hashlib.sha256(der).hexdigest().upper()
    return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


def short_fingerprint(value: str) -> str:
    """The first 4 pairs, to read aloud ("AB12CD34")."""
    return str(value).replace(":", "")[:8]


def pem_to_der(pem: str) -> bytes:
    return ssl.PEM_cert_to_DER_cert(pem)


def der_to_pem(der: bytes) -> str:
    return ssl.DER_cert_to_PEM_cert(der)


def fetch_server_certificate(host: str, port: int, timeout: float = 5) -> bytes:
    """The PostgreSQL server's TLS certificate (DER), unverified: the caller
    compares its fingerprint with the invite code before trusting it."""
    with socket.create_connection((host, int(port)), timeout=timeout) as raw:
        raw.sendall(SSL_REQUEST)
        answer = raw.recv(1)
        if answer != b"S":
            raise ConnectionError("The host doesn't accept encrypted connections.")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with context.wrap_socket(raw, server_hostname=None) as tls:
            der = tls.getpeercert(binary_form=True)
    if not der:
        raise ConnectionError("The host sent no certificate.")
    return der

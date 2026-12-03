"""11.0.0: find LSH games on the local network.

A player's login screen broadcasts ``QUERY`` on UDP 47321 (dev: 47322); the host PC's
``LSH.exe --host`` answers with its port, certificate fingerprint and the
games it hosts (name, system, database). The answer NEVER carries a login
or password: joining still needs the GM's invite code.
"""
from __future__ import annotations

import ipaddress
import json
import socket
import threading
import time
from dataclasses import dataclass

try:
    from . import channel
except ImportError:
    import channel

PORT = 47322 if channel.is_dev() else 47321       # (11.0.10: dev's own, see hosting.DISCOVERY_PORT)
QUERY = b"LSH?1"
MAX_ANSWER = 8192


@dataclass(frozen=True)
class Found:
    address: str
    port: int
    name: str
    system: str
    database: str
    fingerprint: str
    channel: str


def answer(packet: bytes, config, fingerprint: str):
    """The reply to a discovery packet, or None for anything else."""
    if packet != QUERY or config is None or getattr(config, "mode", "") == "local":
        return None                  # (11.0.0 Phase 2: a "this PC only" host isn't on the network)
    games = [{"name": str(item.get("name") or item["database"])[:120], "system": str(item.get("system") or ""),
              "database": str(item["database"])} for item in (config.databases or [])]
    while True:
        data = {"lsh": 1, "channel": channel.CHANNEL, "port": int(config.port), "fingerprint": str(fingerprint),
                "games": games}
        packet = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        # 11.0.9: too big, it used to be cut in the middle (broken: no game was found at all)
        if len(packet) <= MAX_ANSWER or not games:
            return packet
        games = games[:-1]


def parse_answer(data: bytes, address: str) -> list:
    try:
        payload = json.loads(data.decode("utf-8"))
        if not isinstance(payload, dict) or payload.get("lsh") != 1 or not isinstance(payload.get("games"), list):
            return []
        port = payload["port"]
        # 11.0.8: anyone on the network can send this: a bad port (it broke every scan) or a
        # silly name is dropped
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            return []
        return [Found(address=str(address), port=port, name=str(game["name"]), system=str(game["system"]),
                      database=str(game["database"]), fingerprint=str(payload.get("fingerprint") or ""),
                      channel=str(payload.get("channel") or ""))
                for game in payload["games"] if isinstance(game, dict)
                and all(isinstance(game.get(key), str) and 0 < len(game[key]) <= 120 for key in ("name", "database"))
                and isinstance(game.get("system"), str)]
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        return []


def _broadcast_targets() -> list:
    targets = ["255.255.255.255"]
    try:
        from .hosting import list_adapters
    except ImportError:
        from hosting import list_adapters
    for adapter in list_adapters():
        try:
            net = ipaddress.ip_interface(f"{adapter.address}/{adapter.prefix}").network
        except ValueError:
            continue
        if net.prefixlen < 31 and not net.is_loopback and not net.is_link_local:
            targets.append(str(net.broadcast_address))
    return list(dict.fromkeys(targets))


def discover(timeout: float = 1.0, targets=None, port: int = PORT) -> list:
    """Games answering within ``timeout`` seconds, one per (address, database)."""
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("0.0.0.0", 0))
        for target in targets or _broadcast_targets():
            try:
                sock.sendto(QUERY, (target, port))
            except OSError:
                continue
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                break
            sock.settimeout(left)
            try:
                data, (address, _port) = sock.recvfrom(MAX_ANSWER)
            except (socket.timeout, ConnectionResetError):
                continue
            except OSError:
                break
            for item in parse_answer(data, address):
                found.setdefault((item.address, item.database), item)
    return list(found.values())


class Responder:
    """Answers discovery queries until ``stop`` is set."""

    def __init__(self, config_loader, fingerprint_loader, port: int = PORT, bind: str = "0.0.0.0"):
        self.config_loader = config_loader
        self.fingerprint_loader = fingerprint_loader
        self.port = port
        self.bind = bind
        self.ready = threading.Event()

    def serve(self, stop: threading.Event):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((self.bind, self.port))
            sock.settimeout(0.5)
            self.ready.set()
            while not stop.is_set():
                try:
                    packet, sender = sock.recvfrom(64)
                except (socket.timeout, ConnectionResetError):
                    continue
                except OSError:
                    if stop.is_set():
                        break
                    continue
                try:
                    reply = answer(packet, self.config_loader(), self.fingerprint_loader())
                except Exception:            # (a half-written host.json: answer the next one)
                    reply = None
                if reply:
                    try:
                        sock.sendto(reply, sender)
                    except OSError:
                        pass

"""Phone invite: how the GM's PC tells the Android app where the phone service is.
It carries NO secret (no password, no token): addresses, port, game and the TLS fingerprint."""
from __future__ import annotations

from dataclasses import dataclass

try:
    from .. import invites
except ImportError:
    import invites

PREFIX = "LSHM1"
PHONE_DAMAGED = "This phone invite is damaged or incomplete. Ask the GM to send it again."
PC_CODE = "That's an invite code for the PC app. Ask the GM for a PHONE invite (CHOOSE DATABASE > PHONES...)."


@dataclass(frozen=True)
class PhoneInvite:
    name: str
    system: str
    game_id: str
    hosts: tuple
    port: int
    fingerprint: str


def encode_phone_invite(invite: PhoneInvite) -> str:
    return invites.pack({"v": 1, "n": invite.name, "s": invite.system, "g": invite.game_id,
                         "h": list(invite.hosts), "p": int(invite.port), "f": invite.fingerprint}, PREFIX)


def decode_phone_invite(text: str) -> PhoneInvite:
    cleaned = invites.clean(text, PREFIX)
    if invites.PREFIX in cleaned and PREFIX not in cleaned:
        raise ValueError(PC_CODE)
    try:
        data = invites.unpack(text, PREFIX)
        if data.get("v") != 1:
            raise ValueError("version")
        if not isinstance(data["h"], list) or isinstance(data["p"], bool) \
                or not all(isinstance(host, str) and host.strip() for host in data["h"]):
            raise ValueError("addresses")
        invite = PhoneInvite(name=str(data["n"]), system=str(data["s"]), game_id=str(data["g"]),
                             hosts=tuple(str(h) for h in data["h"]), port=int(data["p"]),
                             fingerprint=str(data["f"]))
    except (ValueError, KeyError, TypeError):
        raise ValueError(PHONE_DAMAGED) from None
    if not invite.hosts or not invite.game_id or not 1 <= invite.port <= 65535:
        raise ValueError(PHONE_DAMAGED)
    return invite

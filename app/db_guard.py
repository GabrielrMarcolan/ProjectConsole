"""Database guards that need no Qt (shared by the desktop login and the phone
service): may this build open the database, and does it know its game system."""
from __future__ import annotations

try:
    from . import channel, systems
    from .migrations import current_version
except ImportError:  # direct script execution
    import channel
    import systems
    from migrations import current_version


def foreign_database(db):
    """11.0.0: True when this (dev) build must not initialize, sign in to or
    write to ``db``: it is a database the published build made, e.g. the
    players' live one. Reads only; a failed read raises (never "empty").
    The published build has nothing to guard and reads nothing here."""
    if not channel.is_dev():
        return False
    with db.connect() as con:
        version = current_version(con)
    info = db.instance_info() if version else None
    return not channel.may_open((info or {}).get("created_by_channel"), version)


def system_refusal(db):
    """11.0.0 Phase 2: why this build can't open ``db``'s game system (a
    system it doesn't know, or one not available yet), else None. Reads only."""
    with db.connect() as con:
        version = current_version(con)
    if version < 45:                          # (before lsh_instance: Motus Ultimatum)
        return None
    return systems.refusal(db.instance_info())

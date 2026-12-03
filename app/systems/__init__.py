"""11.0.0: game systems.

Every LSH database runs one game system, named in its ``lsh_instance``
row (fixed when the database is created). A system says what the app
shows for it: which pages (the main window's page numbers), which console
commands, and how a brand-new game starts. Motus Ultimatum is today's LSH,
unchanged; D&D 5e is registered but not available until it is built.

A new system is a new module here plus one line in ``_SYSTEMS``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

# The main window's pages: 0 OVERVIEW, 1 DOCUMENTS, 2 OPERATIONS, 3 MAP,
# 4 MESSAGES, 5 RESOURCES, 6 NOTIFICATIONS, 7 ADMINISTRATION, 8 PREFERENCES,
# 9 SESSION/BATTLE, 10 FICHAS, 11 RESEARCH, 12 SOUNDBOARD, 13 MAP EDITOR.
ALL_PAGES = frozenset(range(14))
# Console commands only some systems have (every other command is shared).
SYSTEM_COMMANDS = frozenset({"MAP", "OPERATION", "OPERATIONS", "MISSION", "MISSIONS", "ARSENAL"})


def _nothing(_con):
    return None


@dataclass(frozen=True)
class GameSystem:
    key: str
    name: str
    short: str
    description: str
    available: bool
    pages: frozenset = ALL_PAGES
    console: frozenset = SYSTEM_COMMANDS
    new_campaign: Callable = field(default=_nothing, compare=False)
    battle: Callable | None = field(default=None, compare=False)       # (db) -> its battle service
    note: str = ""                       # 11.0.8: shown next to the name where a game is made ("work in progress")


from . import dnd5e, motus  # noqa: E402  (they build GameSystem objects)

_SYSTEMS = (motus.SYSTEM, dnd5e.SYSTEM)
_BY_KEY = {system.key: system for system in _SYSTEMS}
DEFAULT = motus.SYSTEM


def all_systems():
    return list(_SYSTEMS)


def available_systems():
    return [system for system in _SYSTEMS if system.available]


def get_system(key):
    return _BY_KEY.get(str(key or "")) if isinstance(key, (str, type(None))) else None


def label(key):
    """The display name of a system key ("?" for none, the key itself for
    one this build doesn't know)."""
    system = get_system(key)
    if system:
        return system.name
    return str(key) if key else "?"


def system_of(db):
    """The system of an open database. A database from before 11.0.0, or
    one whose row can't be read, is Motus Ultimatum (every database was)."""
    try:
        info = db.instance_info()
    except Exception:
        return DEFAULT
    key = info.get("system") if isinstance(info, dict) else None
    return get_system(key) or DEFAULT


def battle_service(db):
    """The battle service of the database's system."""
    system = system_of(db)
    if system.battle is not None:
        return system.battle(db)
    try:
        from battle import BattleService
    except ImportError:
        from ..battle import BattleService
    return BattleService(db)


def refusal(info):
    """Why this build can't open a database with this ``lsh_instance`` row
    (None when it can)."""
    if not isinstance(info, dict):
        return None
    key = str(info.get("system") or "")
    if not key:
        return None
    system = get_system(key)
    if system is None:
        return (f"THIS DATABASE RUNS A GAME SYSTEM THIS LSH DOESN'T KNOW ({key}) // install the newest LSH "
                "to open it")
    if not system.available:
        return f"THIS DATABASE RUNS {system.name} // this LSH version doesn't have it yet: update LSH"
    return None

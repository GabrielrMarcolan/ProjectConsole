"""D&D 5e (2014 rules, SRD 5.1 content, Portuguese terms). In the dev build
only until it is finished: sheets (``rules``, ``sheets``), spells and
inventory, the bestiary (``monsters``, ``content``) and battles (``combat``,
``battle``) exist; the SRD content and its editor are next. Left
out for good: the operations map, BP, missions/recon, research and
Resources/Data/Arsenal."""
from __future__ import annotations

from .. import ALL_PAGES, GameSystem
from ..motus import new_campaign

try:
    import channel
except ImportError:                       # (imported as app.systems)
    from ... import channel



def _battle(db):
    from .battle import DndBattleService
    return DndBattleService(db)


SYSTEM = GameSystem(
    key="dnd5e",
    name="D&D 5e",
    short="D&D",
    description="Dungeons & Dragons 5th edition (2014 rules, SRD 5.1), in Portuguese.",
    available=channel.is_dev(),
    # No operations, operations map, resources, research; MAP EDITOR saves
    # Motus pins.
    pages=ALL_PAGES - {2, 3, 5, 11, 13},
    console=frozenset(),
    new_campaign=new_campaign,            # (the same seeded Motus items go away)
    battle=_battle,
    note="work in progress",              # (11.0.8: parked; the picker and connections come first)
)

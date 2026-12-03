"""Motus Ultimatum: the GM's own system, i.e. everything LSH did before
11.0.0. Its rules stay where they are (``fichas``, ``perks``, ``research``,
``inventory``, ``reactions``, ``operations``, ``battle``); this module only
describes the system to the rest of the app."""
from __future__ import annotations

from . import ALL_PAGES, SYSTEM_COMMANDS, GameSystem

# Campaign content the migrations seed into every database: a new game
# starts without it (the GM builds their own). Rules stay: perks, the
# research tree, conditions, terrains and every setting.
CAMPAIGN_TABLES = ("arsenal_items", "item_types")


def new_campaign(con):
    """Empty the seeded campaign content of a brand-new database (rules
    only). Does nothing once the database has accounts: it is a game."""
    if con.execute("SELECT COUNT(*) AS n FROM users").fetchone()[0]:
        return False
    for table in CAMPAIGN_TABLES:
        con.execute(f"DELETE FROM {table}")
    return True


SYSTEM = GameSystem(
    key="motus",
    name="Motus Ultimatum",
    short="MOTUS",
    description="The original LSH system: operations map, BP, missions, research, Arsenal and the battle board.",
    available=True,
    pages=ALL_PAGES,
    console=SYSTEM_COMMANDS,
    new_campaign=new_campaign,
)

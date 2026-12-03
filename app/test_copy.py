"""10.22 TEST COPY: try a new version on a private copy of the database.

The players keep using the main (PostgreSQL) database while the GM tests a
new build. ``make_test_copy`` reads the main database (read-only: one
``SET TRANSACTION READ ONLY`` snapshot, nothing is written there) into a
local SQLite file in this PC's LSH folder, at the main database's own
schema version, and then runs this version's new migrations on the copy:
a migration that would fail on the real data fails here, not on the main
database. The app then opens the copy instead of the main database
(nothing a test does reaches the players, and Discord posts are suspended).

Private chat messages are not copied (the tests don't need them).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from decimal import Decimal
from pathlib import Path

try:
    from . import channel, process_env
    from .database import LSHDatabase, is_admin_role
    from .migrations import MIGRATIONS, apply_migrations, current_version
except ImportError:
    import channel
    import process_env
    from database import LSHDatabase, is_admin_role
    from migrations import MIGRATIONS, apply_migrations, current_version

COPY_NAME = "lsh-test-copy.sqlite3"
# Not copied: private chat text, typing dots, old profile pictures.
SKIPPED_TABLES = {"user_messages", "message_reactions", "typing_presence", "user_avatar_history"}
INFO_TABLE = "test_copy_info"


def copy_folder():
    return channel.app_data_folder() / "test-copy"


def copy_path():
    return copy_folder() / COPY_NAME


def schema_version(con):
    """The highest migration recorded in a database (0 for an empty one)."""
    return current_version(con)


def pending_upgrade(database):
    """(current, latest) when ``database`` (opened with initialize=False)
    is older than this app, else None. Raises when it is NEWER than the app
    (the app must not open it)."""
    with database.connect() as con:
        current = schema_version(con)
    latest = MIGRATIONS[-1].version
    if current > latest:
        raise ValueError(f"The database is at version {current}, newer than this app ({latest}): "
                         "install the newest LSH.")
    if current == 0:
        return None                      # a brand new database: nothing to protect
    return (current, latest) if current < latest else None


def copy_info(path=None):
    """{made_at, source_version, version, tables, rows} of an existing copy, or None."""
    path = Path(path or copy_path())
    if not path.is_file():
        return None
    try:
        con = sqlite3.connect(path)
        try:
            info = {str(key): value for key, value in con.execute(f"SELECT key, value FROM {INFO_TABLE}")}
            info["version"] = int(con.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] or 0)
        finally:
            con.close()
    except sqlite3.Error:
        return None
    info["size"] = path.stat().st_size
    return info


def _tables(con, is_postgres):
    if is_postgres:
        rows = con.execute(
            "SELECT table_name AS name FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
        ).fetchall()
    else:
        rows = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
    return sorted(str(row["name"]) for row in rows)


def _plain(value):
    """A value the SQLite copy can store."""
    if isinstance(value, memoryview):
        return bytes(value)
    if isinstance(value, Decimal):
        return int(value) if value == int(value) else float(value)
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def delete_test_copy():
    """Delete the copy (never the database it came from)."""
    if _WINDOW_LOCK is not None or other_windows():
        raise ValueError("The test copy is open: close its windows (or open another database) first.")
    path = copy_path()
    for name in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        try:
            name.unlink(missing_ok=True)
        except PermissionError as exc:
            raise ValueError("The test copy is still in use: close LSH's other windows first.") from exc


def make_test_copy(source, target=None, progress=None, name=""):
    """Copy the database ``source`` (an LSHDatabase; never written) into a
    new SQLite file ``target`` and bring the copy up to this app's version.
    Replaces an older copy only when the new one is complete. Returns the
    copy's info."""
    target = Path(target or copy_path())
    target.parent.mkdir(parents=True, exist_ok=True)
    others = other_windows() if target == copy_path() else 0
    if others:
        raise ValueError(f"Close the other 🧪 test windows first ({others} open): a fresh copy replaces the one "
                         "they are using.")
    temporary = target.with_name(target.name + ".new")
    if temporary.exists():
        temporary.unlink()
    say = progress or (lambda text: None)
    made_at = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    copy = sqlite3.connect(temporary)
    copy.row_factory = sqlite3.Row
    counts = {}
    try:
        with source.connect() as con:
            if source.is_postgres:
                con.execute("SET TRANSACTION READ ONLY")      # (one consistent, read-only snapshot)
            version = schema_version(con)
            latest = MIGRATIONS[-1].version
            if version > latest:
                raise ValueError(f"The main database is at version {version}, newer than this app ({latest}).")
            say(f"TEST COPY // building the tables (version {version})")
            apply_migrations(copy, False, up_to=version)
            copy.commit()
            wanted = {row["name"] for row in copy.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()}
            copy.execute("PRAGMA foreign_keys = OFF")
            for table in _tables(con, source.is_postgres):
                if table in SKIPPED_TABLES or table == "schema_migrations" or table not in wanted:
                    continue
                columns = [row["name"] for row in copy.execute(f'PRAGMA table_info("{table}")').fetchall()]
                rows = con.execute(f'SELECT * FROM "{table}"').fetchall()
                copy.execute(f'DELETE FROM "{table}"')         # (rows the migrations seeded)
                if rows:
                    present = [column for column in columns if column in rows[0].keys()]
                    marks = ",".join("?" for _ in present)
                    names = ",".join(f'"{column}"' for column in present)
                    copy.executemany(f'INSERT INTO "{table}"({names}) VALUES({marks})',
                                     [tuple(_plain(row[column]) for column in present) for row in rows])
                counts[table] = len(rows)
                say(f"TEST COPY // {table}: {len(rows)}")
        copy.execute(f"CREATE TABLE IF NOT EXISTS {INFO_TABLE} (key TEXT PRIMARY KEY, value TEXT)")
        copy.executemany(f"INSERT OR REPLACE INTO {INFO_TABLE}(key, value) VALUES(?,?)", [
            ("made_at", made_at), ("source_version", str(version)),
            ("tables", str(len(counts))), ("rows", str(sum(counts.values()))), ("source", str(name)),
        ])
        copy.commit()
    finally:
        copy.close()
    if version < MIGRATIONS[-1].version:
        say(f"TEST COPY // updating the copy {version} → {MIGRATIONS[-1].version}")
    upgraded = LSHDatabase(temporary)                    # this version's migrations, on the copy
    upgraded.close()
    try:
        os.replace(temporary, target)
    except PermissionError as exc:                       # (Windows: another program has the old copy open)
        raise ValueError("The old test copy is still in use (another LSH test window?): close it and try "
                         "again.") from exc
    return copy_info(target)


def open_test_copy(path=None):
    """The copy as a database (brought up to this version again: a copy
    made by an older build)."""
    path = Path(path or copy_path())
    if not path.is_file():
        raise ValueError("There is no test copy yet: make one first.")
    return LSHDatabase(path)


# ------------------------------------------------------------ 10.22.1 more test windows
# The GM opens more LSH windows on the same copy, each signed in as another
# account of the copy (a player, a second GM view), to try a battle or the
# chat from both sides at once. A window gets a one-time TICKET (passed in
# its environment, valid TICKET_SECONDS, used once) instead of a password:
# only a GM signed in on the copy can make one, and only on a copy.
TICKET_TABLE = "test_copy_tickets"
TICKET_SECONDS = 120
TICKET_ENV = "LSH_TEST_TICKET"
PROFILE_ENV = "LSH_PROFILE"


def is_test_copy(database):
    """True when ``database`` is a TEST COPY (never the players' database)."""
    if getattr(database, "is_postgres", True):
        return False
    try:
        with database.connect() as con:
            return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                    (INFO_TABLE,)).fetchone())
    except Exception:
        return False


def _hash(token):
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def copy_users(database):
    """The copy's active accounts, each with the names of its fichas."""
    with database.connect() as con:
        users = [dict(row) for row in con.execute(
            "SELECT id, username, display_name, role, discord_id FROM users WHERE active=1 ORDER BY id").fetchall()]
        sheets = {}
        for row in con.execute("SELECT name, owner_discord_id FROM character_sheets ORDER BY name").fetchall():
            if row["owner_discord_id"]:
                sheets.setdefault(str(row["owner_discord_id"]), []).append(str(row["name"]))
    for user in users:
        user["fichas"] = sheets.get(str(user.pop("discord_id") or ""), [])
    return users


def make_ticket(database, admin_id, user_id):
    """A one-time ticket that signs a new test window in as ``user_id``."""
    if not is_test_copy(database):
        raise PermissionError("Test windows only open on a 🧪 TEST COPY.")
    with database.connect() as con:
        admin = con.execute("SELECT role, active FROM users WHERE id=?", (int(admin_id),)).fetchone()
        if not admin or not admin["active"] or not is_admin_role(admin["role"]):
            raise PermissionError("Only the GM opens test windows.")
        user = con.execute("SELECT id FROM users WHERE id=? AND active=1", (int(user_id),)).fetchone()
        if not user:
            raise ValueError("That account doesn't exist (or is disabled) on the copy.")
        con.execute(f"""CREATE TABLE IF NOT EXISTS {TICKET_TABLE} (
            token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires REAL NOT NULL)""")
        con.execute(f"DELETE FROM {TICKET_TABLE} WHERE expires < ?", (time.time(),))
        token = secrets.token_urlsafe(24)
        con.execute(f"INSERT INTO {TICKET_TABLE}(token_hash, user_id, expires) VALUES(?,?,?)",
                    (_hash(token), int(user_id), time.time() + TICKET_SECONDS))
    return token


def redeem_ticket(database, token):
    """The account a ticket signs in (the ticket is then spent), or None."""
    if not token or not is_test_copy(database):
        return None
    with database.connect() as con:
        try:
            row = con.execute(f"SELECT user_id, expires FROM {TICKET_TABLE} WHERE token_hash=?",
                              (_hash(token),)).fetchone()
        except sqlite3.Error:                  # (no ticket was ever made)
            return None
        if not row:
            return None
        con.execute(f"DELETE FROM {TICKET_TABLE} WHERE token_hash=?", (_hash(token),))
        if float(row["expires"]) < time.time():
            return None
        user = con.execute("SELECT * FROM users WHERE id=? AND active=1", (int(row["user_id"]),)).fetchone()
        return dict(user) if user else None


def window_profile(username):
    """The preferences profile of a test window ('test-<username>')."""
    return "test-" + (re.sub(r"[^A-Za-z0-9_-]", "", str(username))[:30] or "user")


def window_preferences_path(profile):
    return copy_folder() / f"preferences-{profile}.json"


def prepare_window_preferences(profile, main_preferences=None):
    """A test window keeps its own preferences (window places, last tab...),
    starting from this PC's (same theme), never a remembered login."""
    path = window_preferences_path(profile)
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    source = Path(main_preferences) if main_preferences else copy_folder().parent / "preferences.json"
    try:
        values = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        values = {}
    if not isinstance(values, dict):
        values = {}
    values.update(remember_login=False, saved_username="", auto_connect=False)
    path.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
    return path


def window_command():
    """How to start another LSH (the installed LSH.exe, or the source)."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, str(Path(__file__).resolve().with_name("qt_main.py"))]


def launch_window(token, username, popen=None):
    """Start another LSH signed in with ``token`` (see make_ticket)."""
    import subprocess
    profile = window_profile(username)
    prepare_window_preferences(profile)
    env = process_env.independent()          # (11.0.19: its own _MEI folder, see process_env)
    env[TICKET_ENV] = token
    env[PROFILE_ENV] = profile
    env["LSH_DISCORD_SUSPENDED"] = "TEST COPY"
    return (popen or subprocess.Popen)(window_command(), env=env, close_fds=True)


# Every LSH running on the TEST COPY holds a lock file in windows\ while it
# does, so a fresh copy is never put under a window still using the old one.
# (A crashed window's lock is noticed and removed.)
_WINDOW_LOCK = None


def _windows_folder():
    return copy_folder() / "windows"


def _lock(path):
    from PySide6.QtCore import QLockFile
    lock = QLockFile(str(path))
    lock.setStaleLockTime(0)                   # (stale only when its process is gone)
    return lock


def hold_window_lock():
    global _WINDOW_LOCK
    if _WINDOW_LOCK is not None:
        return
    folder = _windows_folder()
    folder.mkdir(parents=True, exist_ok=True)
    lock = _lock(folder / f"window-{os.getpid()}.lock")
    if lock.tryLock(0):
        _WINDOW_LOCK = lock


def release_window_lock():
    global _WINDOW_LOCK
    lock, _WINDOW_LOCK = _WINDOW_LOCK, None
    if lock is not None:
        lock.unlock()


def other_windows():
    """How many OTHER LSH windows are open on the test copy right now."""
    folder = _windows_folder()
    if not folder.is_dir():
        return 0
    own = f"window-{os.getpid()}.lock"
    count = 0
    for path in folder.glob("window-*.lock"):
        if path.name == own:
            continue
        lock = _lock(path)
        if lock.tryLock(0):
            lock.unlock()                      # (left by a closed window: removed)
        else:
            count += 1
    return count


# What 10.22 added, and how to try each on the copy (the 🧪 TEST TOOLS list).
TEST_GUIDE = [
    # ---- 10.24.1
    ("quick", "⚡ The battle page, quicker (10.24.1)",
     "SESSION with a few pins, the fog on: paint some tiles, reveal some fog, pass turns: the map answers "
     "at once.\nPlayer window, on its turn: drag its pin 4–5 steps quickly, one after another: it stays "
     "where you let go (it used to jump back and forth), then the map shows it there.\nGM: open the "
     "PLAYER SCREEN during the battle and keep clicking (pass turns, ± VIDA): nothing says QUEUED any "
     "more, and the player screen still follows every change."),
    ("chat", "💬 Messenger fixes (10.24.1)",
     "Player window in MESSENGER, GM window: start a NEW DM with that player and write: the new chat "
     "appears in the player's list at once (it used to need leaving the page). Send a few quick messages "
     "both ways: each one shows once, and sending doesn't reload the chat.\nGM: DELETE the live battle "
     "while the player is in it: the player just goes back (no 'Battle session not found.' popups)."
     "\nGM writes 3 messages to the player while the player is on another page: MESSENGER (3); the player "
     "opens that chat: the badge clears at once. GM makes a NEW GROUP with the player (no message): it "
     "shows in the player's open messenger within 10 s. A long chat opens without a pause."),
    # ---- 10.24
    ("cart", "🛒 The loadout is a shopping cart (10.24)",
     "Player window: RESOURCES > ARSENAL: ADD a few items, − / + them: the balance doesn't move; the TOTAL "
     "shows under the cart.\nBUY: it pays once, the items are in the ficha's INVENTÁRIO (FICHAS) and the "
     "cart is empty. SAVE THE CART AS MY STANDARD LOADOUT, then PUT MY STANDARD LOADOUT IN THE CART."),
    ("storage", "📦 STORAGE, yours and shared (10.24)",
     "RESOURCES > STORAGE: pick a ficha, MINE an item, then SHARED another.\nClose an operation: "
     "the stored ones keep their duration. Another player's window: TAKE ▸ the shared one into their ficha."),
    ("tiers", "🏷 Tiers at a glance (10.24)",
     "RESOURCES > ARSENAL: every item has its tier badge (I–V), price, what it does. TIER chips filter by tier."),
    ("carry2", "🧍 Carrying, again (10.24)",
     "SESSION: carry an ally, then click the small pin on the carrier's corner (it is picked), drag the "
     "carrier: the carried pin stays on it, also when the move is refused."),
    # ---- 10.23.1
    ("arsenal", "🛒 Arsenal items are catalog items (10.23.1)",
     "GM: FICHAS > INVENTÁRIO > 📚 ITEM CATALOG: every ARSENAL item is there (🛒), with rules: guns, blades "
     "(adjacent only), armour, the gas mask (immune to ENVENENADO), the radio (+2 initiative)...\nRename one "
     "or change its uses there: RESOURCES > ARSENAL shows the same. Player window: buy a gun (it goes "
     "into the ficha), EQUIP it: it is one of the ficha's dice in a battle."),
    # ---- 10.23
    ("requests", "📨 Ficha changes are requests (10.23)",
     "Player window: FICHAS > change an attribute or a die > 📨 SEND TO THE GM (the ficha doesn't change; a "
     "yellow line says it waits).\nGM window: FICHAS > 📨 REQUESTS > ACCEPT (it changes) or DENY with a note. "
     "NEW FICHA and DELETE from a player are requests too."),
    ("uses", "🔁 Uses and how long items last (10.23)",
     "GM: 📚 ITEM CATALOG > an item > HOW LONG: 2 uses, lasts 1 operation; give it.\nUse it twice (or attack "
     "with it in a battle twice): it is spent. Close the operation: items with a duration age."),
    ("selfhit", "⚠ Attacks that hit their user (10.23)",
     "FICHAS > a die > HITS YOU: ALWAYS (or IN ITS AREA with an area attack).\nBattle: use it; the user takes "
     "its damage too (a negative DANO heals them). IN ITS AREA: only when standing inside the area."),
    ("why", "📊 Why these numbers (10.23)",
     "FICHAS > a main ficha (★) with research and an equipped item > 📊 WHY THESE NUMBERS > SHOW: VIDA, FV, "
     "MOVIMENTO, the dice... with each perk / item that changes them."),
    ("punch", "👊 The punch (10.23)",
     "WHY THESE NUMBERS shows the punch: ACERTO 1d20+TÉCNICA, DANO 1d4 + VIGOR/2 (+ ponto certo when both are "
     "high).\nBattle: two pins side by side; any ficha punches (adjacent only)."),
    ("counter", "🛡 Resposta Instantânea's patient counter (10.23)",
     "GM: give a player Resposta Instantânea (research tree > Neurobiologia > Reflexos Aprimorados).\nAttack "
     "their ficha, they CONTRA, and miss its passive defence: it takes nothing and its strike back always hits."),
    ("carry", "👣 Carry fixes (10.23)",
     "Battle: carry someone (right-click > follow / carry). Click the carrier: the carrier is picked (not the "
     "small one), it drags with its load. End the battle and start it again: still carried."),
    ("tidy", "🧹 Less text on the screens (10.23)",
     "Battle (both windows): no how-to lines; the pages' explanations are the titles' tooltips."),
    # ---- 10.22
    ("inventory", "🎒 Inventory + item catalog",
     "GM: FICHAS > a ficha > INVENTÁRIO > 📚 ITEM CATALOG: make a weapon with a buff (e.g. +2 VIDA).\n"
     "🎁 GIVE ITEM to a player's ficha.\nPlayer window: EQUIP it; the VIDA/FV/movement numbers change. "
     "The player can't type equipment in by hand any more."),
    ("use", "🧪 Use an item / give it to research",
     "GM: give a CONSUMÍVEL and a MATERIAL.\nPlayer window: USE the consumable (it is spent); "
     "GIVE TO RESEARCH the material: that player's RESOURCES / DATA go up (the catalog sets what it is "
     "worth)."),
    ("revolver", "🩸 Revólver de Sangue",
     "GM: give the Revólver de Sangue, the player equips it, start a battle.\nFirst shot of the battle: "
     "VIDA is paid once. Second shot: no VIDA. LOAD another blood: VIDA again."),
    ("costs", "💠 Mixed costs (VIDA + FV)",
     "FICHAS > a custom die > COST: 1d3 VIDA, 1d2 FV.\nRoll it in a battle: the result shows what was paid; "
     "a VIDA cost that would knock the character out is refused."),
    ("empty", "🎯 Attack an empty tile",
     "GM: hide an enemy pin from the players.\nPlayer window: attack the tile where it is: it gets hit and "
     "the player's log shows only '?'. An empty tile is just a miss."),
    ("pictures", "🖼 Pin pictures",
     "FICHAS > 🖼 PIN PICTURE: an icon, the profile picture or an image. The picture shows on the battle pin "
     "in every window."),
    ("log", "📜 Short battle log",
     "Battle: the last 3 actions show under the round, above the map, in every window."),
    ("lag", "⏱ Rounds reach everyone",
     "Player window: stay in MENSAGENS.\nGM window: advance the turn/round. Back in the player window, the "
     "battle shows the new round (at most ~15 s), without reopening anything."),
    ("updates", "⬆ Updates (main database only)",
     "Updates are off on the copy. After you update the main database: click the version number > "
     "📢 PUBLISH AN UPDATE, and the other PCs get ⬆ UPDATE."),
]


def guide_path():
    return copy_folder() / "tried.json"


def guide_done():
    try:
        values = json.loads(guide_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {str(key) for key in values} if isinstance(values, list) else set()


def set_guide_done(key, done):
    keys = guide_done()
    (keys.add if done else keys.discard)(str(key))
    guide_path().parent.mkdir(parents=True, exist_ok=True)
    guide_path().write_text(json.dumps(sorted(keys)), encoding="utf-8")
    return keys

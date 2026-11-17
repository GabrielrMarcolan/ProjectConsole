"""Discord soundboard shared by the LSH app (SOUNDBOARD page, GM only) and
the Discord bot (``discord-bot/main.py`` through ``lsh_bridge.py``).

* Collections (``soundboard_collections``): a name, the Discord owner and a
  list of songs ``{"title", "query", "volume"}`` - exactly the bot's
  soundboard.json format. The bot's ``!sb`` commands and the app edit the
  same rows.
* Battle music (``soundboard_state['battle_music']``): what the bot plays when
  the GM starts a battle in the app, what it plays when it ends (victory /
  defeat) and what happens afterwards.
* Remote control (``soundboard_commands``): the app queues PLAY / NEXT / STOP
  / VOLUME / MODE; the bot picks them up every few seconds and writes its
  answer back. ``soundboard_state['bot_status']`` is the bot's heartbeat
  (online, channel, what is playing).
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

try:
    from .database import is_admin_role
except ImportError:
    from database import is_admin_role

MAX_SONGS = 25           # a Discord select menu shows at most 25
MAX_TITLE = 80
MAX_QUERY = 300
NAME_RE = re.compile(r"^[^\s]{1,40}$")
PICK_MODES = ("random", "first", "sequential")
AFTER_MODES = ("resume", "stop", "keep")
COMMANDS = ("PLAY", "NEXT", "STOP", "VOLUME", "MODE")
TRANSITIONS = ("fade", "crossfade")
LOOP_MODES = ("sequential", "single")
BOT_OFFLINE_SECONDS = 45
DEFAULT_BATTLE_MUSIC = {
    "enabled": True,
    "collection": "Combate",
    "pick": "random",            # random | first | sequential
    "victory_collection": "",    # one track when every enemy is down at the end
    "defeat_collection": "",     # one track when every player is down at the end
    "after": "resume",           # resume the music from before | stop | keep the battle music
    "volume": 0,                 # master volume during the battle (0 = don't change)
    "fade": 3,                   # seconds of transition into / out of battle music
    "announce": True,            # post "⚔️ ... música de batalha" in the text chat
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_collection_name(name):
    name = str(name or "").strip().replace(" ", "_")
    if not NAME_RE.match(name):
        raise ValueError("Collection names are 1-40 characters with no spaces (Discord uses them in !sb).")
    return name


def clean_songs(songs):
    cleaned = []
    for song in songs if isinstance(songs, (list, tuple)) else []:
        if not isinstance(song, dict):
            continue
        title = str(song.get("title") or "").strip()[:MAX_TITLE]
        query = str(song.get("query") or song.get("url") or "").strip()[:MAX_QUERY]
        if not title and not query:
            continue
        if not query:
            raise ValueError(f"'{title}' needs a YouTube link or search words.")
        try:
            volume = int(song.get("volume", 100))
        except (TypeError, ValueError, OverflowError):
            volume = 100
        cleaned.append({"title": title or query[:MAX_TITLE], "query": query, "volume": max(0, min(100, volume))})
    if len(cleaned) > MAX_SONGS:
        raise ValueError(f"A collection holds at most {MAX_SONGS} songs (Discord's menu limit).")
    return cleaned


def clean_battle_music(config, strict=True):
    """``strict`` (saving): bad numbers raise ValueError. Reading what is
    stored uses strict=False: a bad value falls back to its default, so the
    SOUNDBOARD page and the bot never fail on it."""
    config = dict(config) if isinstance(config, dict) else {}
    out = dict(DEFAULT_BATTLE_MUSIC)
    out["enabled"] = bool(config.get("enabled", out["enabled"]))
    for key in ("collection", "victory_collection", "defeat_collection"):
        value = str(config.get(key, out[key]) or "").strip()
        out[key] = value if value.lower() not in ("off", "none", "-", "—") else ""
    pick = str(config.get("pick", out["pick"])).lower()
    out["pick"] = pick if pick in PICK_MODES else "random"
    after = str(config.get("after", out["after"])).lower()
    out["after"] = after if after in AFTER_MODES else "resume"
    for key, default, high in (("volume", 0, 100), ("fade", 3, 10)):
        value = config.get(key, default)
        try:
            if isinstance(value, bool):
                raise ValueError
            out[key] = max(0, min(high, int(value if value not in (None, "") else (0 if key == "volume" else default))))
        except (TypeError, ValueError, OverflowError):
            if strict:
                raise ValueError("Battle volume and fade must be whole numbers.")
            out[key] = default
    out["announce"] = bool(config.get("announce", True))
    return out


def battle_outcome_of(pins):
    """'VICTORY' (every enemy down), 'DEFEAT' (every player down) or 'END'."""
    visible = [pin for pin in pins if not pin.get("hidden")]
    enemies = [pin for pin in visible if pin.get("kind") == "ENEMY"]
    players = [pin for pin in visible if pin.get("kind") == "PLAYER"]
    if enemies and all(pin.get("state") == "DEFEATED" for pin in enemies):
        return "VICTORY"
    if players and all(pin.get("state") == "DEFEATED" for pin in players):
        return "DEFEAT"
    return "END"


class SoundboardService:
    def __init__(self, database):
        self.db = database

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _admin(con, actor_id):
        row = con.execute("SELECT role, active FROM users WHERE id=?", (int(actor_id),)).fetchone()
        if not row or not row["active"] or not is_admin_role(row["role"]):
            raise PermissionError("Only the GM manages the soundboard.")

    @staticmethod
    def _state(con, key, default=None):
        row = con.execute("SELECT value_json, updated_at FROM soundboard_state WHERE key=?", (key,)).fetchone()
        if not row:
            return default, None
        try:
            return json.loads(row["value_json"] or "{}"), row["updated_at"]
        except ValueError:
            return default, row["updated_at"]

    @staticmethod
    def _set_state(con, key, value):
        con.execute(
            """INSERT INTO soundboard_state(key,value_json,updated_at) VALUES(?,?,?)
               ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at""",
            (key, json.dumps(value, ensure_ascii=False), _now()),
        )

    @staticmethod
    def _pack(row):
        item = dict(row)
        try:
            item["songs"] = json.loads(item.pop("songs_json") or "[]")
        except ValueError:
            item["songs"] = []
        item["id"] = int(item["id"])
        return item

    # ------------------------------------------------------------- GM app
    def collections(self, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            return [self._pack(row) for row in con.execute(
                "SELECT * FROM soundboard_collections ORDER BY position, LOWER(name), id").fetchall()]

    def _default_guild(self, con):
        status, _at = self._state(con, "bot_status", {})
        guilds = status.get("guilds") if isinstance(status, dict) else None
        if isinstance(guilds, list) and len(guilds) == 1 and isinstance(guilds[0], dict) and guilds[0].get("id"):
            return str(guilds[0]["id"])
        return ""

    def save_collection(self, actor_id, name, songs, collection_id=None, owner_discord_id=None):
        """Create (no id) or update a collection. Returns its id."""
        name = clean_collection_name(name)
        songs = clean_songs(songs)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            if owner_discord_id is None:
                row = con.execute("SELECT discord_id FROM users WHERE id=?", (int(actor_id),)).fetchone()
                owner_discord_id = str(row["discord_id"] or "") if row else ""
            if collection_id is None:
                guild = self._default_guild(con)
                clash = any(str(row["name"]).casefold() == name.casefold() for row in con.execute(
                    "SELECT name FROM soundboard_collections WHERE guild_id IN (?, '')", (guild,)).fetchall())
                if clash:
                    raise ValueError(f"There already is a collection called {name}.")
                position = con.execute("SELECT COALESCE(MAX(position),0)+1 FROM soundboard_collections").fetchone()[0]
                cursor = con.execute(
                    """INSERT INTO soundboard_collections(guild_id,name,owner_discord_id,songs_json,position,updated_at)
                       VALUES(?,?,?,?,?,?) RETURNING id""",
                    (guild, name, owner_discord_id or None, json.dumps(songs, ensure_ascii=False), int(position), _now()),
                )
                return int(cursor.fetchone()[0])
            row = con.execute("SELECT * FROM soundboard_collections WHERE id=?", (int(collection_id),)).fetchone()
            if not row:
                raise ValueError("That collection no longer exists.")
            if name != row["name"]:
                clash = any(str(other["name"]).casefold() == name.casefold() for other in con.execute(
                    "SELECT name FROM soundboard_collections WHERE guild_id=? AND id<>?",
                    (row["guild_id"], int(collection_id))).fetchall())
                if clash:
                    raise ValueError(f"There already is a collection called {name}.")
                config, _at = self._state(con, "battle_music", None)
                if config:
                    config = clean_battle_music(config, strict=False)
                    changed = False
                    for key in ("collection", "victory_collection", "defeat_collection"):
                        if config[key] == row["name"]:
                            config[key], changed = name, True
                    if changed:
                        self._set_state(con, "battle_music", config)
            con.execute(
                "UPDATE soundboard_collections SET name=?, songs_json=?, updated_at=? WHERE id=?",
                (name, json.dumps(songs, ensure_ascii=False), _now(), int(collection_id)),
            )
            return int(collection_id)

    def delete_collection(self, actor_id, collection_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            con.execute("DELETE FROM soundboard_collections WHERE id=?", (int(collection_id),))

    def import_json(self, actor_id, data):
        """soundboard.json from the bot's folder -> database (same names are
        replaced). Returns how many collections were imported."""
        if not isinstance(data, dict):
            raise ValueError("That is not a soundboard.json file.")
        count = 0
        with self.db.connect() as con:
            self._admin(con, actor_id)
            count = self._import(con, data)
        return count

    def _import(self, con, data):
        count = 0
        for guild_id, guild in data.items():
            collections = guild.get("collections") if isinstance(guild, dict) else None
            for name, collection in (collections if isinstance(collections, dict) else {}).items():
                if not isinstance(collection, dict):
                    continue   # not a collection: skip it, import the rest
                try:
                    name = clean_collection_name(name)
                    songs = clean_songs(collection.get("songs"))
                except ValueError:
                    continue
                owner = collection.get("dono")
                owner = owner if isinstance(owner, (str, int)) and not isinstance(owner, bool) else None
                con.execute(
                    """INSERT INTO soundboard_collections(guild_id,name,owner_discord_id,songs_json,position,updated_at)
                       VALUES(?,?,?,?,?,?)
                       ON CONFLICT(guild_id,name) DO UPDATE SET owner_discord_id=excluded.owner_discord_id,
                           songs_json=excluded.songs_json, updated_at=excluded.updated_at""",
                    (str(guild_id), name, str(owner) if owner else None, json.dumps(songs, ensure_ascii=False),
                     count, _now()),
                )
                count += 1
        return count

    def battle_music(self, actor_id=None):
        with self.db.connect() as con:
            if actor_id is not None:
                self._admin(con, actor_id)
            config, _at = self._state(con, "battle_music", None)
            return clean_battle_music(config, strict=False)

    def save_battle_music(self, actor_id, config):
        config = clean_battle_music(config)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._set_state(con, "battle_music", config)
        return config

    def queue_command(self, actor_id, command, **payload):
        command = str(command).upper()
        if command not in COMMANDS:
            raise ValueError("Unknown soundboard command.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            row = con.execute("SELECT discord_id, display_name FROM users WHERE id=?", (int(actor_id),)).fetchone()
            payload["discord_id"] = str(row["discord_id"] or "") if row else ""
            payload["by"] = row["display_name"] if row else ""
            cursor = con.execute(
                "INSERT INTO soundboard_commands(command,payload_json,created_by,created_at) VALUES(?,?,?,?) RETURNING id",
                (command, json.dumps(payload, ensure_ascii=False), int(actor_id), _now()),
            )
            return int(cursor.fetchone()[0])

    def command_result(self, actor_id, command_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            row = con.execute("SELECT status, result FROM soundboard_commands WHERE id=?",
                              (int(command_id),)).fetchone()
            return (row["status"], row["result"]) if row else ("GONE", None)

    def bot_status(self, actor_id):
        """The bot's last heartbeat plus 'online' (seen in the last 45 s)."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            status, at = self._state(con, "bot_status", {})
        status = dict(status) if isinstance(status, dict) else {}
        if not isinstance(status.get("playing") or {}, dict):
            status["playing"] = {}
        online = False
        if at:
            try:
                age = (datetime.now(timezone.utc) - datetime.fromisoformat(at)).total_seconds()
                online = age <= BOT_OFFLINE_SECONDS
                status["age"] = int(age)
            except ValueError:
                pass
        status["online"] = online
        return status

    # ---------------------------------------------------------------- bot
    def bot_collections(self, guild_ids):
        """{guild_id: {name: {"songs": [...], "dono": int|None}}} for the bot.
        Rows saved by the app without a guild belong to every guild."""
        guild_ids = [str(g) for g in guild_ids]
        with self.db.connect() as con:
            rows = [self._pack(row) for row in con.execute(
                "SELECT * FROM soundboard_collections ORDER BY position, LOWER(name), id").fetchall()]
        out = {gid: {} for gid in guild_ids}
        for row in rows:
            owner = row.get("owner_discord_id")
            entry = {"songs": row["songs"], "dono": int(owner) if str(owner or "").isdigit() else None}
            for gid in guild_ids:
                if row["guild_id"] in ("", gid):
                    out[gid][row["name"]] = json.loads(json.dumps(entry))
        return out

    def bot_save(self, guild_id, changed, removed):
        """The bot's !sb edits: ``changed`` {name: collection}, ``removed`` [names]."""
        guild_id = str(guild_id)
        with self.db.connect() as con:
            # Exact names only. On PostgreSQL the database layer compares
            # ``name=?`` without case, so 'combate' also hit 'Combate'
            # (deleting it, or overwriting it with someone else's songs).
            def exact(name):
                return [row for row in con.execute(
                    "SELECT id, name, guild_id FROM soundboard_collections WHERE guild_id IN (?, '') "
                    "ORDER BY guild_id DESC", (guild_id,)).fetchall() if row["name"] == str(name)]

            for name in removed if isinstance(removed, (list, tuple, set)) else []:
                for row in exact(name):
                    con.execute("DELETE FROM soundboard_collections WHERE id=?", (int(row["id"]),))
            for name, collection in (changed if isinstance(changed, dict) else {}).items():
                if not isinstance(collection, dict):
                    continue
                songs = json.dumps(clean_songs(collection.get("songs")), ensure_ascii=False)
                owner = collection.get("dono")
                owner = owner if isinstance(owner, (str, int)) and not isinstance(owner, bool) else None
                matches = exact(name)
                row = matches[0] if matches else None
                if row is None and any(str(other["name"]).casefold() == str(name).casefold()
                                       for other in con.execute(
                                           "SELECT name FROM soundboard_collections WHERE guild_id IN (?, '')",
                                           (guild_id,)).fetchall()):
                    continue   # 'combate' next to 'Combate': never touch someone else's collection
                if row:
                    con.execute("UPDATE soundboard_collections SET songs_json=?, owner_discord_id=?, updated_at=? "
                                "WHERE id=?", (songs, str(owner) if owner else None, _now(), int(row["id"])))
                else:
                    position = con.execute(
                        "SELECT COALESCE(MAX(position),0)+1 FROM soundboard_collections").fetchone()[0]
                    con.execute(
                        """INSERT INTO soundboard_collections(guild_id,name,owner_discord_id,songs_json,position,updated_at)
                           VALUES(?,?,?,?,?,?)""",
                        (guild_id, str(name), str(owner) if owner else None, songs, int(position), _now()),
                    )

    def bot_seed(self, data, battle_collection=None):
        """First run with the database: copy the bot's soundboard.json (and
        its old !musicabatalha choice) when the tables are still empty."""
        with self.db.connect() as con:
            empty = con.execute("SELECT COUNT(*) FROM soundboard_collections").fetchone()[0] == 0
            count = self._import(con, data) if empty and data else 0
            config, _at = self._state(con, "battle_music", None)
            if config is None:
                seeded = dict(DEFAULT_BATTLE_MUSIC)
                if battle_collection is not None:
                    off = str(battle_collection).strip().lower() in ("", "off")
                    seeded["enabled"] = not off
                    if not off:
                        seeded["collection"] = str(battle_collection).strip()
                self._set_state(con, "battle_music", clean_battle_music(seeded))
            return count

    def bot_set_battle_collection(self, value):
        """!musicabatalha <coleção|off> from Discord."""
        with self.db.connect() as con:
            config, _at = self._state(con, "battle_music", None)
            config = clean_battle_music(config, strict=False)
            if str(value).strip().lower() == "off":
                config["enabled"] = False
            else:
                config["enabled"], config["collection"] = True, str(value).strip()
            self._set_state(con, "battle_music", config)
            return config

    def claim_commands(self, limit=5, max_age_seconds=120):
        """Pending app commands, oldest first; each is handed out once."""
        with self.db.connect() as con:
            rows = con.execute(
                "SELECT * FROM soundboard_commands WHERE status='PENDING' ORDER BY id LIMIT ?", (int(limit),)
            ).fetchall()
            claimed = []
            for row in rows:
                command = dict(row)
                try:
                    age = (datetime.now(timezone.utc) - datetime.fromisoformat(command["created_at"])).total_seconds()
                except ValueError:
                    age = 0
                status = "EXPIRED" if age > max_age_seconds else "RUNNING"
                cursor = con.execute("UPDATE soundboard_commands SET status=? WHERE id=? AND status='PENDING'",
                                     (status, int(command["id"])))
                if status == "RUNNING" and getattr(cursor, "rowcount", 1) != 0:
                    command["payload"] = json.loads(command.pop("payload_json") or "{}")
                    claimed.append(command)
            return claimed

    def finish_command(self, command_id, ok, result):
        with self.db.connect() as con:
            con.execute("UPDATE soundboard_commands SET status=?, result=?, done_at=? WHERE id=?",
                        ("DONE" if ok else "FAILED", str(result)[:300], _now(), int(command_id)))
            # keep the queue small
            con.execute("DELETE FROM soundboard_commands WHERE status<>'PENDING' AND id < ?", (int(command_id) - 200,))

    def write_bot_status(self, status):
        with self.db.connect() as con:
            self._set_state(con, "bot_status", status)

"""Live chat events of the phone service: one watcher per open game polls the game database
(once a second, a handful of cheap queries) and publishes small "X changed" events through the
EventBus. Phones then fetch the details through the normal endpoints (OperationService).

All database work happens in ``poll_once`` (a worker thread); ``run`` publishes what it returns
on the event loop thread (the EventBus is not thread-safe)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import deque
from datetime import datetime, timedelta, timezone

log = logging.getLogger("lsh.mobile.live")

POLL_S = 1.0
TYPING_WINDOW_S = 8            # (OperationService.typing_users shows the same 8 seconds)
_MESSAGE_LOOKBACK = 200        # (ids read behind the newest one: a commit can land late)
_MESSAGE_SEEN_S = 60           # (and how long an announced id is remembered)
_RECENT_MESSAGES = 500         # (messages remembered to find a notification's chat)
_CHAT_CATEGORIES = ("MESSAGE", "SQUAD")
# What the arsenal / cart / economy / inventory / storage / research screens read: one statement
# of scalar subqueries (one round trip, one snapshot), then a few small tables hashed in Python.
# (state_json writers all bump updated_at, so the JSON itself is not measured.)
_RESOURCE_AGGREGATES = (
    ("economy_ledger", ("COUNT(*)", "COALESCE(MAX(id),0)")),
    ("user_economy", ("COUNT(*)", "COALESCE(SUM(resources_balance),0)", "COALESCE(SUM(data_balance),0)",
                      "MAX(updated_at)")),
    ("user_loadout", ("COUNT(*)", "COALESCE(SUM(quantity),0)", "MAX(updated_at)")),
    ("user_loadout_presets", ("COUNT(*)", "COALESCE(SUM(quantity),0)", "MAX(updated_at)")),
    ("sheet_items", ("COUNT(*)", "COALESCE(MAX(id),0)", "COALESCE(SUM(quantity),0)",
                     "COALESCE(SUM(equipped),0)", "MAX(updated_at)")),
    ("storage_items", ("COUNT(*)", "COALESCE(MAX(id),0)", "COALESCE(SUM(quantity),0)",
                       "COALESCE(SUM(uses_left),0)", "COALESCE(SUM(ops_left),0)", "MAX(updated_at)")),
    ("arsenal_tier_limits", ("COUNT(*)", "COALESCE(SUM(max_items),0)")),
    ("arsenal_grade_tier_limits", ("COUNT(*)", "COALESCE(SUM(max_items),0)")),
)
_RESOURCES_SQL = "SELECT " + ", ".join(
    f"(SELECT {expr} FROM {table}) AS a{index}"
    for index, (table, expr) in enumerate((t, e) for t, exprs in _RESOURCE_AGGREGATES for e in exprs))
_RESEARCH_SQL = ("SELECT user_id, node_key, status, ops_left, data_spent, choice, completed_at "
                 "FROM user_research ORDER BY user_id, node_key")
_ARSENAL_SQL = "SELECT * FROM arsenal_items ORDER BY id"
# (what decides prices, locks and research availability without touching the tables above: the
# operators' grade / role / active, the tier grade requirements, the research tree and the catalog)
_HASHED_SQL = (
    _RESEARCH_SQL,
    _ARSENAL_SQL,
    "SELECT id, credit_grade, role, active FROM users ORDER BY id",
    "SELECT tier, required_grade FROM arsenal_tier_grade_requirements ORDER BY tier",
    "SELECT * FROM research_nodes ORDER BY node_key",
    "SELECT * FROM item_types ORDER BY id",
)
# What the DOCUMENTS screens read: newest id, count, deleted count and newest version as scalar
# subqueries (one statement), the templates hashed whole.
_DOCUMENTS_SQL = ("SELECT (SELECT COALESCE(MAX(id),0) FROM documents) AS a0, "
                  "(SELECT COUNT(*) FROM documents) AS a1, "
                  "(SELECT COUNT(*) FROM documents WHERE deleted_at IS NOT NULL) AS a2, "
                  "(SELECT COALESCE(MAX(id),0) FROM document_versions) AS a3")
# What the GM's USERS screen reads (and what the phone's account list shows): every account's
# editable columns, read by index. Only the GM and the clearance-4 managers hear about it.
_USERS_SQL = ("SELECT id, username, display_name, rank, credit_grade, division, clearance, role, active "
              "FROM users ORDER BY id")
_DOCUMENTS_HASHED_SQL = "SELECT * FROM document_templates ORDER BY id"
# What the map / operation / squads screens read: the append-only operation_actions and the map
# image stamp (campaign_assets token) as scalar subqueries, every other small table hashed whole
# (SELECT *, so a column added later is covered too; ordinals sort by each table's primary key).
_MAP_SQL = ("SELECT (SELECT COUNT(*) FROM operation_actions) AS a0, "
            "(SELECT COALESCE(MAX(id),0) FROM operation_actions) AS a1, "
            "(SELECT MAX(token) FROM campaign_assets WHERE key='map_image') AS a2")
_MAP_HASHED_SQL = tuple(f"SELECT * FROM {table} ORDER BY {order}" for table, order in (
    ("map_plots", "1"), ("map_plot_intel", "1"), ("map_missions", "1"), ("map_mission_intel", "1, 2"),
    ("government_interventions", "1, 2"), ("operation_plot_adjacency", "1, 2"),
    ("operations", "1"), ("operation_attendees", "1, 2"), ("operation_join_requests", "1"),
    ("operation_mission_reports", "1, 2, 3"), ("operation_points", "1"), ("operation_npcs", "1"),
    ("operation_npc_points", "1"), ("operation_squads", "1"), ("operation_squad_members", "1, 2"),
    ("squad_join_requests", "1"), ("operation_settings", "1")))
# What the battle screen reads: one row per session (its version, the linked fichas' versions, the
# turn, the requests waiting / filed and the newest log event) from one statement, read by index.
_BATTLE_SQL = (
    "SELECT s.id, s.version, s.background_version, s.status, s.battle_round, s.turn_pin_id, "
    "(SELECT COALESCE(SUM(c.version),0) FROM character_sheets c WHERE c.id IN "
    "(SELECT p.sheet_id FROM battle_pins p WHERE p.session_id=s.id)), "
    "(SELECT COUNT(*) FROM battle_damage_requests r WHERE r.session_id=s.id), "
    "(SELECT COALESCE(MAX(r.id),0) FROM battle_damage_requests r WHERE r.session_id=s.id), "
    "(SELECT COUNT(*) FROM battle_damage_requests r WHERE r.session_id=s.id AND r.status='PENDING'), "
    "(SELECT COALESCE(MAX(e.id),0) FROM battle_events e WHERE e.session_id=s.id) "
    "FROM battle_sessions s ORDER BY s.id")
_BATTLE_NOTIFY = {"tag": "battle:{sid}", "open": "lsh://batalha"}
_BATTLE_GM_NOTIFY = {"tag": "battle-gm:{sid}", "open": "lsh://gm/battle/{sid}?tab=requests"}   # (a new request: the GM's REQUESTS tab)


# What the GM's CAMPAIGN screens read (settings, mission bank, enemy register, NPC point balances), hashed
# whole by index. The `campaign` event goes to the GM accounts only.
_CAMPAIGN_SQL = (
    "SELECT * FROM operation_settings ORDER BY 1",
    "SELECT * FROM operation_mission_bank ORDER BY id",
    "SELECT * FROM enemy_registry ORDER BY id",
    "SELECT n.id, n.name, COALESCE(p.balance,0) FROM operation_npcs n "
    "LEFT JOIN operation_npc_points p ON p.npc_id=n.id ORDER BY n.id",
)


def publish_all(bus, game_id: str, events) -> None:
    """Publish ``poll_once``'s (type, data, users, notify) list; call it on the loop thread."""
    for kind, data, users, notify in events:
        bus.publish(game_id, kind, data, users=users, notify=notify)


def _typing_cutoff() -> str:
    # UTC text, compared as text: exactly how set_typing writes and typing_users reads it.
    return (datetime.now(timezone.utc) - timedelta(seconds=TYPING_WINDOW_S)).isoformat(timespec="seconds")


class _GapCursor:
    """Newest id announced + the ids seen inside a lookback window.

    PostgreSQL hands out ids before the commit, so a lower id can show up after a higher one:
    read a little behind the newest id and skip the ids already announced."""

    def __init__(self):
        self.last = 0
        self.seen: dict[int, float] = {}      # id -> when seen (monotonic)

    def floor(self) -> int:
        return max(0, self.last - _MESSAGE_LOOKBACK)

    def prime(self, con, table: str) -> None:
        self.last = int(con.execute(f"SELECT COALESCE(MAX(id),0) FROM {table}").fetchone()[0])
        now = time.monotonic()
        self.seen = {int(row[0]): now for row in con.execute(
            f"SELECT id FROM {table} WHERE id>?", (self.floor(),)).fetchall()}

    def fresh(self, rows) -> list:
        return [row for row in rows if int(row["id"]) not in self.seen]

    def advance(self, ids) -> None:
        now = time.monotonic()
        ids = list(ids)
        if ids:
            self.last = max(self.last, max(ids))
        for i in ids:
            self.seen[i] = now
        # Forgotten once old (60 s) AND below the lookback window: while it can still be read
        # again it must stay in the set, or it would be announced twice.
        floor = self.floor()
        for i in [i for i, at in self.seen.items() if i <= floor and now - at > _MESSAGE_SEEN_S]:
            del self.seen[i]


class GameWatcher:
    def __init__(self, game_id: str, db, bus, interval: float | None = None):
        """``interval``: seconds between passes (default ``POLL_S``)."""
        self.game_id = game_id
        self.db = db
        self.bus = bus
        self.interval = POLL_S if interval is None else interval
        self._primed = False
        self._msg_cursor = _GapCursor()           # user_messages
        self._note_cursor = _GapCursor()          # user_notifications
        self._chats: dict[int, tuple] = {}        # user -> (memberships, newest conversation)
        self._typing: dict[int, frozenset] = {}   # conversation -> users typing
        self._reactions: dict[int, tuple] = {}    # conversation -> (reactions, newest created_at)
        self._sheets: tuple = (0, 0)              # (count, sum of versions) of character_sheets
        self._pending: frozenset = frozenset()    # ids of the sheet requests waiting
        self._last_request = 0                    # newest sheet request id seen
        self._resources: tuple = ()               # token over the arsenal / economy / inventory / research tables
        self._documents: tuple = ()               # token over the documents / versions / templates tables
        self._users: dict = {}                    # account id -> its USERS columns
        self._campaign: str = ""                  # token over the settings / mission bank / enemy / NPC point tables
        self._map: tuple = ()                     # token over the map / operation / squad tables
        self._battle: dict[int, tuple] = {}       # session -> change token
        self._turns: dict[int, tuple] = {}        # session -> (turn pin, round) while it is fighting
        self._waiting: frozenset = frozenset()    # ids of the requests waiting for a player's reaction
        self._requests: frozenset = frozenset()   # ids of the damage requests waiting for the GM (any kind)
        self._open_battle = None                  # the newest session in BATTLE (the start notification names none)
        self._recent: deque = deque(maxlen=_RECENT_MESSAGES)   # (message, conversation, sender)

    # ------------------------------------------------------------ the snapshots
    @staticmethod
    def _chat_tokens(con) -> dict:
        return {int(row["user_id"]): (int(row["total"]), None if row["latest"] is None else int(row["latest"]))
                for row in con.execute(
                    "SELECT user_id, COUNT(*) AS total, MAX(conversation_id) AS latest "
                    "FROM conversation_members GROUP BY user_id").fetchall()}

    @staticmethod
    def _typing_rows(con) -> dict:
        """conversation -> {user: display name} of members typing in the last 8 seconds."""
        typing: dict[int, dict] = {}
        for row in con.execute(
                """SELECT t.conversation_id, t.user_id, u.display_name FROM typing_presence t
                   JOIN users u ON u.id=t.user_id
                   JOIN conversation_members cm ON cm.user_id=t.user_id AND cm.conversation_id=t.conversation_id
                   WHERE t.updated_at>=?""", (_typing_cutoff(),)).fetchall():
            typing.setdefault(int(row["conversation_id"]), {})[int(row["user_id"])] = str(row["display_name"])
        return typing

    @staticmethod
    def _reaction_tokens(con) -> dict:
        return {int(row["conversation_id"]): (int(row["total"]), row["latest"])
                for row in con.execute(
                    """SELECT m.conversation_id, COUNT(*) AS total, MAX(r.created_at) AS latest
                       FROM message_reactions r JOIN user_messages m ON m.id=r.message_id
                       GROUP BY m.conversation_id""").fetchall()}

    @staticmethod
    def _sheet_tokens(con) -> tuple:
        """(sheets token, ids waiting, newest request id): two small queries."""
        row = con.execute("SELECT COUNT(*) AS n, COALESCE(SUM(version),0) AS v FROM character_sheets").fetchone()
        # Newest id first: a request that lands between the two reads is then pending but not
        # "newest", so the next pass still sees it (and its decision) instead of losing it.
        newest = int(con.execute("SELECT COALESCE(MAX(id),0) FROM sheet_requests").fetchone()[0])
        pending = frozenset(int(r["id"]) for r in
                            con.execute("SELECT id FROM sheet_requests WHERE status='PENDING'").fetchall())
        return (int(row["n"]), int(row["v"] or 0)), pending, newest

    @staticmethod
    def _resources_token(con) -> tuple:
        # (rows are read by index: a PostgreSQL row is a dict whose iteration yields column names)
        row = con.execute(_RESOURCES_SQL).fetchone()
        aggregates = tuple(row[i] for i in range(len(_RESOURCES_SQL.split(" AS a")) - 1))
        digest = hashlib.sha1()
        for sql in _HASHED_SQL:
            for item in con.execute(sql).fetchall():
                digest.update(json.dumps([item[i] for i in range(len(item))], default=str).encode("utf-8"))
                digest.update(b";")
            digest.update(b"|")
        return aggregates + (digest.hexdigest(),)

    @staticmethod
    def _documents_token(con) -> tuple:
        row = con.execute(_DOCUMENTS_SQL).fetchone()
        aggregates = tuple(row[i] for i in range(4))
        digest = hashlib.sha1()
        for item in con.execute(_DOCUMENTS_HASHED_SQL).fetchall():
            digest.update(json.dumps([item[i] for i in range(len(item))], default=str).encode("utf-8"))
            digest.update(b";")
        return aggregates + (digest.hexdigest(),)

    @staticmethod
    def _users_snapshot(con) -> dict:
        """account id -> its row as a tuple (read by index: a PostgreSQL row iterates its keys)."""
        return {int(row[0]): tuple(row[i] for i in range(9)) for row in con.execute(_USERS_SQL).fetchall()}

    @staticmethod
    def _managers(snapshot: dict) -> set:
        """The accounts that open the GM's USERS screen: active admins and clearance 4+ (gm_forms'
        rule, read from the snapshot: role at 7, clearance at 6, active at 8)."""
        return {uid for uid, row in snapshot.items() if row[8] and (
            str(row[7]).upper() in ("ADMIN", "MOON") or int(row[6] or 0) >= 4)}

    @staticmethod
    def _map_token(con) -> tuple:
        row = con.execute(_MAP_SQL).fetchone()
        aggregates = tuple(row[i] for i in range(3))
        digest = hashlib.sha1()
        for sql in _MAP_HASHED_SQL:
            for item in con.execute(sql).fetchall():
                digest.update(json.dumps([item[i] for i in range(len(item))], default=str).encode("utf-8"))
                digest.update(b";")
            digest.update(b"|")
        return aggregates + (digest.hexdigest(),)

    @staticmethod
    def _campaign_token(con) -> str:
        digest = hashlib.sha1()
        for sql in _CAMPAIGN_SQL:
            for item in con.execute(sql).fetchall():
                digest.update(json.dumps([item[i] for i in range(len(item))], default=str).encode("utf-8"))
                digest.update(b";")
            digest.update(b"|")
        return digest.hexdigest()

    @staticmethod
    def _battle_tokens(con) -> tuple:
        """({session: token}, {session: (turn pin, round)} of the fighting ones); rows read by index."""
        tokens, turns = {}, {}
        for row in con.execute(_BATTLE_SQL).fetchall():
            values = tuple(row[i] for i in range(11))
            sid = int(values[0])
            tokens[sid] = values
            if values[3] == "BATTLE" and int(values[4] or 0) >= 1 and values[5] is not None:
                turns[sid] = (int(values[5]), int(values[4]))
        return tokens, turns

    @staticmethod
    def _waiting_reactions(con) -> dict:
        """request id -> (session, attacker pin, target pin, controller user) of the hits waiting for a player."""
        found = {}
        for row in con.execute("SELECT id, session_id, pin_id, target_pin_id, payload_json FROM battle_damage_requests "
                               "WHERE status='PENDING' ORDER BY id").fetchall():
            try:
                info = (json.loads(row[4] or "{}") or {}).get("reacao") or {}
                controller = int(info.get("controller") or 0)
            except (ValueError, TypeError, AttributeError):
                continue
            if info.get("estado") == "AGUARDANDO" and controller:
                found[int(row[0])] = (int(row[1]), int(row[2]), int(row[3]), controller)
        return found

    @staticmethod
    def _pending_request_ids(con) -> frozenset:
        return frozenset(int(row[0]) for row in con.execute(
            "SELECT id FROM battle_damage_requests WHERE status='PENDING'").fetchall())

    @staticmethod
    def _request_news(con, rids) -> list:
        """[(request id, session, text)] for the new pending requests, in the PC's status-line words
        (a hit the GM answers for: the reaction to pick; anything else: ACCEPT or DENY)."""
        news = []
        for rid in sorted(rids):
            row = con.execute(
                "SELECT r.session_id, r.payload_json, a.name, t.name FROM battle_damage_requests r "
                "LEFT JOIN battle_pins a ON a.id=r.pin_id LEFT JOIN battle_pins t ON t.id=r.target_pin_id "
                "WHERE r.id=? AND r.status='PENDING'", (rid,)).fetchone()
            if row is None:
                continue
            try:
                info = (json.loads(row[1] or "{}") or {}).get("reacao") or {}
            except (ValueError, TypeError, AttributeError):
                info = {}
            attacker, target = str(row[2] or "?"), str(row[3] or "?")
            if info.get("estado") == "AGUARDANDO" and info.get("quem") == "MESTRE":
                text = f"⚔ {target} foi atacado: escolha a reação"
            else:
                text = f"⚔ {attacker}: pedido aguardando você"
            news.append((rid, int(row[0]), text))
        return news

    @staticmethod
    def _unseen_attackers(con, fresh: dict) -> set:
        """Attacker pins a player cannot see (hidden, or standing in the fog): the same rule as
        the logic's ``_seen_name`` (``hidden`` or ``hidden_by_fog``)."""
        try:
            from ..battle import fog_of, hidden_by_fog
        except ImportError:
            from battle import fog_of, hidden_by_fog
        unseen = set()
        for info in fresh.values():
            row = con.execute(
                "SELECT p.id, p.kind, p.grid_x, p.grid_y, p.hidden, s.fog_json FROM battle_pins p "
                "JOIN battle_sessions s ON s.id=p.session_id WHERE p.id=?", (info[1],)).fetchone()
            if row is None:
                continue
            pin = {"kind": row[1], "grid_x": row[2], "grid_y": row[3]}
            if bool(row[4]) or hidden_by_fog(fog_of({"fog_json": row[5]}), pin):
                unseen.add(int(row[0]))
        return unseen

    @staticmethod
    def _pin_owners(con, pin_ids) -> dict:
        """pin -> (session, name, hidden, {users who own it}): the linked user and the ficha's owner."""
        ids = sorted(set(pin_ids))
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        owners = {}
        for row in con.execute(
                f"SELECT p.id, p.session_id, p.name, p.hidden, p.user_id, "
                f"(SELECT u.id FROM users u WHERE u.discord_id=c.owner_discord_id AND u.active=1), "
                f"(SELECT u.id FROM users u WHERE u.id=p.user_id AND u.active=1) "
                f"FROM battle_pins p LEFT JOIN character_sheets c ON c.id=p.sheet_id WHERE p.id IN ({marks})",
                ids).fetchall():
            users = {int(row[i]) for i in (5, 6) if row[i] is not None}
            owners[int(row[0])] = (int(row[1]), str(row[2]), bool(row[3]), users)
        return owners

    @property
    def _last_message(self) -> int:
        return self._msg_cursor.last

    @property
    def _seen_messages(self) -> dict:
        return self._msg_cursor.seen

    @property
    def _last_notification(self) -> int:
        return self._note_cursor.last

    def prime(self) -> None:
        """Start from the database as it is now: nothing that already happened is published."""
        with self.db.connect() as con:
            # (history inside the lookback window is already "seen")
            self._msg_cursor.prime(con, "user_messages")
            self._note_cursor.prime(con, "user_notifications")
            self._chats = self._chat_tokens(con)
            self._typing = {cid: frozenset(users) for cid, users in self._typing_rows(con).items()}
            self._reactions = self._reaction_tokens(con)
            self._sheets, self._pending, self._last_request = self._sheet_tokens(con)
            self._resources = self._resources_token(con)
            self._map = self._map_token(con)
            self._campaign = self._campaign_token(con)
            self._documents = self._documents_token(con)
            self._users = self._users_snapshot(con)
            self._battle, self._turns = self._battle_tokens(con)
            self._waiting = frozenset(self._waiting_reactions(con))
            self._requests = self._pending_request_ids(con)
        self._recent.clear()
        self._primed = True

    # ------------------------------------------------------------ one pass
    def poll_once(self) -> list:
        """One database pass: the (type, data, users, notify) events since the last pass."""
        if not self._primed:
            self.prime()
            return []
        with self.db.connect() as con:
            # Notifications before messages: a message and its notification rows commit
            # together, so every notification read here has its message visible below.
            notes = con.execute(
                """SELECT n.id, n.user_id, n.title, n.body, n.category, n.actor_id, u.display_name AS actor_name
                   FROM user_notifications n LEFT JOIN users u ON u.id=n.actor_id
                   WHERE n.id>? ORDER BY n.id""", (self._note_cursor.floor(),)).fetchall()
            notes = self._note_cursor.fresh(notes)
            messages = con.execute(
                "SELECT id, conversation_id, sender_id FROM user_messages WHERE id>? ORDER BY id",
                (self._msg_cursor.floor(),)).fetchall()
            messages = self._msg_cursor.fresh(messages)
            chats = self._chat_tokens(con)
            typing = self._typing_rows(con)
            reactions = self._reaction_tokens(con)
            sheets, pending, newest_request = self._sheet_tokens(con)
            resources = self._resources_token(con)
            map_token = self._map_token(con)
            campaign = self._campaign_token(con)
            gms = [int(row[0]) for row in con.execute(
                "SELECT id FROM users WHERE active=1 AND UPPER(role) IN ('ADMIN', 'MOON') ORDER BY id").fetchall()
            ] if campaign != self._campaign else []
            documents = self._documents_token(con)
            users = self._users_snapshot(con)
            battle, turns = self._battle_tokens(con)
            waiting = self._waiting_reactions(con)
            pending_requests = self._pending_request_ids(con)
            request_news = self._request_news(con, pending_requests - self._requests)
            admins = [int(row[0]) for row in con.execute(
                "SELECT id FROM users WHERE active=1 AND UPPER(role) IN ('ADMIN', 'MOON') ORDER BY id").fetchall()
            ] if request_news else []
            fresh = {rid: info for rid, info in waiting.items() if rid not in self._waiting}
            moved = {sid: turn for sid, turn in turns.items() if turn != self._turns.get(sid)}
            unseen = self._unseen_attackers(con, fresh)
            owners = self._pin_owners(
                con, [turn[0] for turn in moved.values()]
                + [pin for info in fresh.values() for pin in info[1:3]])
            # requests decided since the last pass: no longer waiting, or born decided in between
            gone = sorted(self._pending - pending)
            decided = []
            if gone or newest_request > self._last_request:
                marks = ",".join("?" for _ in gone) or "NULL"
                decided = con.execute(
                    f"SELECT id, requester_id, status, summary FROM sheet_requests "
                    f"WHERE status IN ('ACCEPTED','DENIED') AND (id IN ({marks}) OR id>?) ORDER BY id",
                    (*gone, self._last_request)).fetchall()

            newest: dict[int, tuple] = {}             # conversation -> (message, sender)
            seen = [(int(row["id"]), int(row["conversation_id"]), int(row["sender_id"])) for row in messages]
            for mid, cid, sender in seen:
                newest[cid] = (mid, sender)

            typing_changed = {cid: frozenset(users) for cid, users in typing.items()
                              if frozenset(users) != self._typing.get(cid, frozenset())}
            typing_changed.update({cid: frozenset() for cid, users in self._typing.items()
                                   if users and cid not in typing})
            reactions_changed = [cid for cid in set(reactions) | set(self._reactions)
                                 if reactions.get(cid) != self._reactions.get(cid)]
            actors = {int(n["actor_id"]) for n in notes
                      if n["category"] in _CHAT_CATEGORIES and n["actor_id"] is not None}
            candidates = {cid for _mid, cid, sender in [*self._recent, *seen] if sender in actors}

            wanted = set(newest) | set(typing_changed) | set(reactions_changed) | candidates
            members: dict[int, set] = {}
            if wanted:
                ids = sorted(wanted)
                placeholders = ",".join("?" for _ in ids)
                for row in con.execute(
                        f"SELECT conversation_id, user_id FROM conversation_members "
                        f"WHERE conversation_id IN ({placeholders})", ids).fetchall():
                    members.setdefault(int(row["conversation_id"]), set()).add(int(row["user_id"]))

        # (state moves on only after the whole database pass worked: a failed pass is redone)
        self._recent.extend(seen)
        self._msg_cursor.advance([mid for mid, _cid, _sender in seen])
        self._note_cursor.advance([int(n["id"]) for n in notes])
        events: list = []
        changed_users = sorted(user for user in set(chats) | set(self._chats)
                               if chats.get(user, (0, None)) != self._chats.get(user, (0, None)))
        if changed_users:
            events.append(("chats", {}, changed_users, None))
        self._chats = chats

        for cid in sorted(newest):
            mid, sender = newest[cid]
            if members.get(cid):
                events.append(("message", {"conversation_id": cid, "message_id": mid, "sender_id": sender},
                               sorted(members[cid]), None))

        for cid in sorted(typing_changed):
            names = sorted(typing.get(cid, {}).values(), key=str.lower)
            if members.get(cid):
                events.append(("typing", {"conversation_id": cid, "names": names}, sorted(members[cid]), None))
        self._typing = {cid: frozenset(users) for cid, users in typing.items()}

        for cid in sorted(reactions_changed):
            if members.get(cid):
                events.append(("reactions", {"conversation_id": cid}, sorted(members[cid]), None))
        self._reactions = reactions

        self._open_battle = max((sid for sid, token in battle.items() if token[3] == "BATTLE"), default=None)
        for note in notes:
            events.append(self._notification(note, members))

        if sheets != self._sheets or pending != self._pending:
            events.append(("sheets", {}, None, None))
        self._sheets, self._pending, self._last_request = sheets, pending, max(self._last_request, newest_request)
        if resources != self._resources:
            events.append(("resources", {}, None, None))
        self._resources = resources
        if map_token != self._map:
            events.append(("map", {}, None, None))
        self._map = map_token
        if campaign != self._campaign:
            if gms:
                events.append(("campaign", {}, gms, None))        # (GM accounts only)
            self._campaign = campaign
        if documents != self._documents:
            events.append(("documents", {}, None, None))
        self._documents = documents
        if users != self._users:
            # (managers before or after the change: one who just lost the screen refetches too)
            audience = sorted(self._managers(users) | self._managers(self._users))
            if audience:
                events.append(("users", {}, audience, None))
        self._users = users
        for sid in sorted(set(battle) | set(self._battle)):
            if battle.get(sid) != self._battle.get(sid):
                events.append(("battle", {"session_id": sid}, None, None))
        for sid in sorted(moved):
            owned = owners.get(moved[sid][0])
            if owned and not owned[2]:
                for user in sorted(owned[3]):
                    events.append(("battle_turn", {"session_id": sid, "pin_id": moved[sid][0], "name": owned[1]},
                                   [user], self._battle_notify(sid, f"Sua vez: {owned[1]}")))
        for rid in sorted(fresh):
            sid, attacker, target, controller = fresh[rid]
            if attacker in owners and target in owners:
                events.append(("battle_react", {"session_id": sid, "request_id": rid, "pin_id": target},
                               [controller], self._battle_notify(
                                   sid, f"Reaja: {'?' if owners[attacker][2] or attacker in unseen else owners[attacker][1]} → {owners[target][1]}")))
        for rid, sid, text in request_news:
            if admins:
                events.append(("battle_request", {"session_id": sid, "request_id": rid}, admins,
                               {"title": "BATALHA", "body": text,
                                **{k: v.format(sid=sid) for k, v in _BATTLE_GM_NOTIFY.items()}}))
        self._requests = pending_requests
        self._battle, self._turns, self._waiting = battle, turns, frozenset(waiting)
        for req in decided:
            rid, status, summary = int(req["id"]), str(req["status"]), str(req["summary"] or "")
            events.append(("sheet_request", {"id": rid, "status": status, "summary": summary},
                           [int(req["requester_id"])], None))   # (no notify: the notification row has it)
        return events

    @staticmethod
    def _battle_notify(sid: int, body: str) -> dict:
        return {"title": "BATALHA", "body": body, **{k: v.format(sid=sid) for k, v in _BATTLE_NOTIFY.items()}}

    def _notification(self, note, members: dict) -> tuple:
        nid, user = int(note["id"]), int(note["user_id"])
        actor = None if note["actor_id"] is None else int(note["actor_id"])
        title, body, category = str(note["title"] or ""), str(note["body"] or ""), str(note["category"] or "")
        cid = None
        if category in _CHAT_CATEGORIES:
            if actor is not None:
                cid = next((c for _mid, c, sender in reversed(self._recent)
                            if sender == actor and user in members.get(c, ())), None)
            tag, link = (f"chat:{cid}", f"lsh://chat/{cid}") if cid is not None else ("chat", "lsh://chat")
            notify = {"title": str(note["actor_name"] or title), "body": body, "tag": tag, "open": link}
        elif category == "FICHAS":
            notify = {"title": title, "body": body, "tag": f"fichas:{nid}", "open": "lsh://ficha"}
        elif category == "BATTLE":
            sid = self._open_battle           # (the start row names no session: the battle open now)
            notify = {"title": title, "body": body, "tag": f"battle:{sid}" if sid else f"note:{nid}",
                      "open": "lsh://batalha"}
        else:
            notify = {"title": title, "body": body, "tag": f"note:{nid}", "open": "lsh://notifications"}
        data = {"id": nid, "category": category, "title": title, "body": body, "actor_id": actor,
                "conversation_id": cid}
        return ("notification", data, [user], notify)

    # ------------------------------------------------------------ the loop
    async def run(self) -> None:
        """Prime, then one pass per interval until cancelled; a failing pass is logged (once per
        streak of failures) and retried on the next tick."""
        failing = False
        while True:
            try:
                if not self._primed:
                    await asyncio.to_thread(self.prime)
                else:
                    publish_all(self.bus, self.game_id, await asyncio.to_thread(self.poll_once))
                if failing:
                    log.info("game %s: live events back", self.game_id)
                failing = False
            except asyncio.CancelledError:
                raise
            except Exception:
                if not failing:
                    log.exception("game %s: live events pass failed", self.game_id)
                failing = True
            await asyncio.sleep(self.interval)

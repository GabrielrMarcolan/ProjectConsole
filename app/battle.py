"""Battle sessions: a small grid map, pins, HP states and initiative turns.

Rules
-----
* Only administrators (the GM) create sessions, add/edit pins, paint the
  map, change HP and run turns. The SESSION page is GM-only.
* A battle can only start while an operation is open. Players get the battle
  map only while that battle is live inside the open operation, and only if
  they attend the operation or have a pin on the board.
* Enemy HP is GM-only: everyone else receives just the state
  (INTACT = full, HURT = between full and empty, DEFEATED = 0 or lower).
  Hidden pins are not sent to players at all.
* START BATTLE: players whose pin is linked to their account (or to their
  Discord ficha) roll their own 1d20 (button in the app or ``!iniciativa`` on
  Discord). Allies and unlinked players roll automatically; enemies use the
  GM's preset turn value or roll 1d20. The first turn begins once everyone
  has rolled (the GM can ROLL MISSING for anyone who is away).
* Pins can be linked to a ficha (character sheet): their HP *is* the sheet's
  VIDA, so damage in the app shows up on Discord's ``!stats`` and back.
* Conditions (stunned, bleeding...) count down one per round and expire.
* Discord-worthy events are queued in ``battle_events``; the GM's app posts
  them to the battle webhook (so rolls made on any player PC reach Discord).
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone

try:
    from .database import is_admin_role
    from .fichas import ATTRIBUTE_LABELS, dice_for, normalize_ficha, rolar_expr, roll_text
except ImportError:
    from database import is_admin_role
    from fichas import ATTRIBUTE_LABELS, dice_for, normalize_ficha, rolar_expr, roll_text


PIN_KINDS = ("PLAYER", "ALLY", "ENEMY")
TILE_TYPES = ("WALL", "COVER", "WATER", "HAZARD")
KIND_PRIORITY = {"PLAYER": 0, "ALLY": 1, "ENEMY": 2}
MIN_GRID, MAX_COLS, MAX_ROWS = 4, 40, 30
LOG_LIMIT = 40
MAX_CONDITIONS = 6
MAX_BACKGROUND_BYTES = 3_000_000
CONDITION_PRESETS = (
    "ATORDOADO", "SANGRANDO", "CAÍDO", "CEGO", "ENVENENADO", "QUEIMANDO",
    "IMOBILIZADO", "INVISÍVEL", "PROTEGIDO", "INSPIRADO",
)


DEFAULT_SPEED = 6
MOVE_COST = {"WATER": 2}
ENEMY_HP_BY_CATEGORY = {"ARMED": 20, "VEHICLE": 50, "SUPERHUMAN": 40, "OTHER": 20}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_cell(text):
    """'3,4' -> (3, 4); anything else -> None."""
    try:
        x, y = (int(part) for part in str(text).split(","))
        return x, y
    except (TypeError, ValueError):
        return None


def reachable_cells(origin, speed, cols, rows, tiles, blockers=(), occupied=()):
    """Movement range: {(x, y): cost} a pin can reach from ``origin`` with
    ``speed`` points. 8 directions, 1 point per step (WATER costs 2); WALLs
    and opposing pins (``blockers``) can't be crossed, no squeezing between
    two walls diagonally, and you can't stop on another pin (``occupied``)."""
    import heapq

    origin = (int(origin[0]), int(origin[1]))
    tiles = tiles or {}
    blockers, occupied = set(blockers), set(occupied)
    best = {origin: 0}
    heap = [(0, origin)]
    while heap:
        cost, (x, y) = heapq.heappop(heap)
        if cost > best.get((x, y), cost):
            continue
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if not dx and not dy:
                    continue
                nx, ny = x + dx, y + dy
                if not (0 <= nx < cols and 0 <= ny < rows) or (nx, ny) in blockers:
                    continue
                tile = tiles.get(f"{nx},{ny}")
                if tile == "WALL":
                    continue
                if dx and dy and tiles.get(f"{x + dx},{y}") == "WALL" and tiles.get(f"{x},{y + dy}") == "WALL":
                    continue
                step = cost + MOVE_COST.get(tile, 1)
                if step <= speed and step < best.get((nx, ny), speed + 1):
                    best[(nx, ny)] = step
                    heapq.heappush(heap, (step, (nx, ny)))
    for cell in occupied - {origin}:
        best.pop(cell, None)
    return best


def fog_of(session):
    """{'on': bool, 'revealed': set('x,y')} from a session row/state."""
    raw = session.get("fog") if isinstance(session.get("fog"), dict) else None
    if raw is None:
        try:
            raw = json.loads(session.get("fog_json") or "{}")
        except (TypeError, ValueError):
            raw = {}
    return {"on": bool(raw.get("on")), "revealed": {str(cell) for cell in raw.get("revealed") or []}}


def fogged(fog, x, y):
    return fog["on"] and f"{int(x)},{int(y)}" not in fog["revealed"]


def hidden_by_fog(fog, pin):
    """Players never lose sight of player pins; anything else standing in
    fog is not sent to them."""
    if not fog["on"] or pin.get("kind") == "PLAYER" or pin.get("own"):
        return False
    return fogged(fog, pin.get("grid_x", 0), pin.get("grid_y", 0))


def movement_blockers(pins, mover):
    """(blockers, occupied) for ``reachable_cells``: the other side's pins
    block the way, any pin blocks the cell it stands on. Defeated and
    hidden pins don't count (players can't know about hidden ones)."""
    friendly = {"PLAYER", "ALLY"}
    mover_friendly = mover.get("kind") in friendly
    blockers, occupied = set(), set()
    for pin in pins:
        if pin.get("id") == mover.get("id") or pin.get("hidden"):
            continue
        cell = (int(pin["grid_x"]), int(pin["grid_y"]))
        if pin.get("state") == "DEFEATED":
            continue
        occupied.add(cell)
        if (pin.get("kind") in friendly) != mover_friendly:
            blockers.add(cell)
    return blockers, occupied


def pin_state(hp, max_hp):
    """INTACT at full health, DEFEATED at 0 or lower, HURT in between."""
    hp, max_hp = int(hp), max(1, int(max_hp))
    if hp <= 0:
        return "DEFEATED"
    if hp >= max_hp:
        return "INTACT"
    return "HURT"


def initiative_order(pins):
    """Turn order: highest initiative first; ties go PLAYER, ALLY, ENEMY,
    then the higher natural roll, then the older pin."""
    return sorted(
        (pin for pin in pins if pin.get("initiative") is not None),
        key=lambda pin: (
            -int(pin["initiative"]),
            KIND_PRIORITY.get(pin["kind"], 3),
            -int(pin.get("roll") or 0),
            int(pin["id"]),
        ),
    )


def clean_conditions(conditions):
    cleaned = []
    for entry in conditions or []:
        if isinstance(entry, str):
            entry = {"name": entry, "rounds": None}
        name = str(entry.get("name") or "").strip().upper()[:24]
        if not name:
            continue
        rounds = entry.get("rounds")
        rounds = None if rounds in (None, "", 0, "0") else max(1, min(99, int(rounds)))
        cleaned.append({"name": name, "rounds": rounds})
    return cleaned[:MAX_CONDITIONS]


def players_view(state):
    """A GM state reduced to what players are allowed to see (for the
    PLAYER SCREEN on a TV): no hidden pins, no enemy HP, no presets, no FV."""
    fog = fog_of((state or {}).get("session") or {})
    pins = []
    for pin in (state or {}).get("pins", []):
        if pin.get("hidden") or hidden_by_fog(fog, {**pin, "own": False}):
            continue
        pin = dict(pin)
        pin.pop("preset_initiative", None)
        pin.pop("fv", None)
        pin.pop("max_fv", None)
        pin["own"] = False
        if pin.get("kind") == "ENEMY":
            pin.pop("hp", None)
            pin.pop("max_hp", None)
        pins.append(pin)
    visible = {pin["id"] for pin in pins}
    session = dict((state or {}).get("session") or {})
    if fog["on"] and session.get("tiles"):
        session["tiles"] = {key: tile for key, tile in session["tiles"].items() if key in fog["revealed"]}
    return {
        **(state or {}), "session": session, "admin": False, "pins": pins,
        "order": [pin_id for pin_id in (state or {}).get("order", []) if pin_id in visible],
    }


class BattleService:
    def __init__(self, database, rng=None):
        self.db = database
        self.rng = rng or random.SystemRandom()

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _viewer(con, actor_id):
        row = con.execute(
            "SELECT id, role, active, discord_id, display_name FROM users WHERE id=?", (int(actor_id),)
        ).fetchone()
        if not row or not row["active"]:
            raise PermissionError("Unknown or inactive account.")
        return dict(row)

    def _role(self, con, actor_id):
        return str(self._viewer(con, actor_id)["role"])

    def _admin(self, con, actor_id):
        if not is_admin_role(self._role(con, actor_id)):
            raise PermissionError("Only the GM can change battle sessions.")

    @staticmethod
    def _session(con, session_id):
        row = con.execute(
            "SELECT * FROM battle_sessions WHERE id=?", (int(session_id),)
        ).fetchone()
        if not row:
            raise ValueError("Battle session not found.")
        return dict(row)

    @staticmethod
    def _pin(con, pin_id):
        row = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(pin_id),)).fetchone()
        if not row:
            raise ValueError("Pin not found.")
        return dict(row)

    @staticmethod
    def _pins(con, session_id):
        return [dict(row) for row in con.execute(
            "SELECT * FROM battle_pins WHERE session_id=? ORDER BY id", (int(session_id),)
        ).fetchall()]

    @staticmethod
    def _active_operation_id(con):
        row = con.execute("SELECT id FROM operations WHERE status='ACTIVE' ORDER BY id DESC LIMIT 1").fetchone()
        return int(row["id"]) if row else None

    @staticmethod
    def _sheet(con, sheet_id):
        if not sheet_id:
            return None
        row = con.execute("SELECT * FROM character_sheets WHERE id=?", (int(sheet_id),)).fetchone()
        return dict(row) if row else None

    def _live_hp(self, con, pin, sheets=None):
        """(hp, max_hp, sheet_data) — a ficha-linked pin uses the ficha's VIDA."""
        sheet = (sheets or {}).get(pin.get("sheet_id")) if sheets is not None else self._sheet(con, pin.get("sheet_id"))
        if sheet:
            data = normalize_ficha(json.loads(sheet["data_json"]))
            return data["vida_atual"], data["vida"], data
        return int(pin["hp"]), int(pin["max_hp"]), None

    @staticmethod
    def _owns(con, pin, viewer):
        if pin.get("user_id") is not None and int(pin["user_id"]) == int(viewer["id"]):
            return True
        if pin.get("sheet_id") and viewer.get("discord_id"):
            row = con.execute(
                "SELECT owner_discord_id FROM character_sheets WHERE id=?", (int(pin["sheet_id"]),)
            ).fetchone()
            return bool(row) and str(row["owner_discord_id"] or "") == str(viewer["discord_id"])
        return False

    @staticmethod
    def _mention(con, pin):
        discord_id = None
        if pin.get("user_id"):
            row = con.execute("SELECT discord_id FROM users WHERE id=?", (int(pin["user_id"]),)).fetchone()
            discord_id = row["discord_id"] if row else None
        if not discord_id and pin.get("sheet_id"):
            row = con.execute(
                "SELECT owner_discord_id FROM character_sheets WHERE id=?", (int(pin["sheet_id"]),)
            ).fetchone()
            discord_id = row["owner_discord_id"] if row else None
        discord_id = str(discord_id or "").strip()
        return discord_id if discord_id.isdigit() else ""

    @staticmethod
    def _awaits_player(con, pin):
        """Linked player pins roll their own initiative."""
        if pin["kind"] != "PLAYER" or pin.get("hidden"):
            return False
        if pin.get("user_id"):
            return True
        if pin.get("sheet_id"):
            row = con.execute(
                "SELECT owner_discord_id FROM character_sheets WHERE id=?", (int(pin["sheet_id"]),)
            ).fetchone()
            return bool(row and row["owner_discord_id"])
        return False

    @staticmethod
    def _event(con, session_id, event_type, **payload):
        con.execute(
            "INSERT INTO battle_events(session_id,kind,payload_json,created_at) VALUES(?,?,?,?)",
            (int(session_id), event_type, json.dumps(payload, ensure_ascii=False), _now()),
        )

    @staticmethod
    def _touch(con, session_id, events=()):
        """Bump the version (clients poll it) and append log events."""
        session = con.execute(
            "SELECT log_json FROM battle_sessions WHERE id=?", (int(session_id),)
        ).fetchone()
        log = json.loads(session["log_json"] or "[]") if session else []
        stamp = datetime.now(timezone.utc).strftime("%H:%M")
        log.extend(f"{stamp}  {event}" for event in events)
        con.execute(
            "UPDATE battle_sessions SET version=version+1, updated_at=?, log_json=? WHERE id=?",
            (_now(), json.dumps(log[-LOG_LIMIT:], ensure_ascii=False), int(session_id)),
        )

    @staticmethod
    def _free_cell(con, session):
        taken = {
            (int(row["grid_x"]), int(row["grid_y"]))
            for row in con.execute(
                "SELECT grid_x, grid_y FROM battle_pins WHERE session_id=?", (session["id"],)
            ).fetchall()
        }
        tiles = json.loads(session["tiles_json"] or "{}")
        for y in range(int(session["grid_rows"])):
            for x in range(int(session["grid_cols"])):
                if (x, y) not in taken and tiles.get(f"{x},{y}") != "WALL":
                    return x, y
        return 0, 0

    def _can_view(self, con, session, viewer):
        if is_admin_role(viewer["role"]):
            return True
        operation_id = self._active_operation_id(con)
        if session["status"] != "BATTLE" or not operation_id or session.get("operation_id") != operation_id:
            return False
        if con.execute(
            "SELECT 1 FROM operation_attendees WHERE operation_id=? AND user_id=?",
            (operation_id, int(viewer["id"])),
        ).fetchone():
            return True
        return any(self._owns(con, pin, viewer) for pin in self._pins(con, session["id"]))

    def _require_view(self, con, session, viewer):
        if not self._can_view(con, session, viewer):
            raise PermissionError("This battle is not open to you.")

    # ----------------------------------------------------------- sessions
    def create_session(self, title, cols, rows, actor_id):
        title = str(title).strip()
        if not title or len(title) > 80:
            raise ValueError("Give the session a name (max 80 characters).")
        cols, rows = int(cols), int(rows)
        if not (MIN_GRID <= cols <= MAX_COLS and MIN_GRID <= rows <= MAX_ROWS):
            raise ValueError(f"Grid must be {MIN_GRID}-{MAX_COLS} wide and {MIN_GRID}-{MAX_ROWS} tall.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                """INSERT INTO battle_sessions(title,grid_cols,grid_rows,created_by,created_at,updated_at)
                   VALUES(?,?,?,?,?,?) RETURNING id""",
                (title, cols, rows, int(actor_id), _now(), _now()),
            )
            return int(cursor.fetchone()[0])

    def list_sessions(self):
        with self.db.connect() as con:
            return [dict(row) for row in con.execute(
                """SELECT id,title,status,battle_round,grid_cols,grid_rows,updated_at,operation_id
                   FROM battle_sessions ORDER BY CASE status WHEN 'BATTLE' THEN 0
                   WHEN 'SETUP' THEN 1 ELSE 2 END, id DESC"""
            ).fetchall()]

    def session_version(self, session_id):
        """Change token: board version, background version and the versions
        of linked fichas (HP changed from Discord also refreshes the board)."""
        with self.db.connect() as con:
            row = con.execute(
                """SELECT s.version, s.background_version,
                          COALESCE((SELECT SUM(c.version) FROM character_sheets c
                                    WHERE c.id IN (SELECT p.sheet_id FROM battle_pins p
                                                   WHERE p.session_id=s.id)), 0) AS sheets
                   FROM battle_sessions s WHERE s.id=?""",
                (int(session_id),),
            ).fetchone()
            if not row:
                return None
            return f"{row['version']}:{row['background_version']}:{row['sheets']}"

    def live_battle_for(self, user_id):
        """The live battle this player may open right now (or None)."""
        with self.db.connect() as con:
            return self.live_battle_on(con, user_id)

    def live_battle_on(self, con, user_id):
        """``live_battle_for`` on an existing connection (activity polls)."""
        viewer = self._viewer(con, user_id)
        operation_id = self._active_operation_id(con)
        if not operation_id:
            return None
        for row in con.execute(
            "SELECT * FROM battle_sessions WHERE status='BATTLE' AND operation_id=? ORDER BY id DESC",
            (operation_id,),
        ).fetchall():
            session = dict(row)
            if self._can_view(con, session, viewer):
                return {"id": int(session["id"]), "title": session["title"]}
        return None

    def resize_session(self, session_id, cols, rows, actor_id, title=None):
        cols, rows = int(cols), int(rows)
        if not (MIN_GRID <= cols <= MAX_COLS and MIN_GRID <= rows <= MAX_ROWS):
            raise ValueError(f"Grid must be {MIN_GRID}-{MAX_COLS} wide and {MIN_GRID}-{MAX_ROWS} tall.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            session = self._session(con, session_id)
            tiles = {
                key: value for key, value in json.loads(session["tiles_json"] or "{}").items()
                if int(key.split(",")[0]) < cols and int(key.split(",")[1]) < rows
            }
            con.execute(
                "UPDATE battle_sessions SET grid_cols=?, grid_rows=?, tiles_json=?, title=? WHERE id=?",
                (cols, rows, json.dumps(tiles), str(title or session["title"]).strip()[:80], int(session_id)),
            )
            # Pins that fell off the edge are pulled back onto the board.
            con.execute(
                "UPDATE battle_pins SET grid_x=CASE WHEN grid_x>=? THEN ? ELSE grid_x END, "
                "grid_y=CASE WHEN grid_y>=? THEN ? ELSE grid_y END WHERE session_id=?",
                (cols, cols - 1, rows, rows - 1, int(session_id)),
            )
            self._touch(con, session_id)

    def delete_session(self, session_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._session(con, session_id)
            for table in ("battle_pins", "battle_backgrounds", "battle_events"):
                con.execute(f"DELETE FROM {table} WHERE session_id=?", (int(session_id),))
            con.execute("DELETE FROM battle_sessions WHERE id=?", (int(session_id),))

    def set_tile(self, session_id, x, y, tile, actor_id):
        self.set_tiles(session_id, [(x, y)], tile, actor_id, strict=True)

    def set_tiles(self, session_id, cells, tile, actor_id, strict=False):
        """Paint many cells in one request (a brush stroke)."""
        tile = str(tile or "").upper()
        if tile not in TILE_TYPES + ("", "FLOOR"):
            raise ValueError("Unknown tile type.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            session = self._session(con, session_id)
            tiles = json.loads(session["tiles_json"] or "{}")
            for x, y in cells:
                x, y = int(x), int(y)
                if not (0 <= x < session["grid_cols"] and 0 <= y < session["grid_rows"]):
                    if strict:
                        raise ValueError("That cell is outside the map.")
                    continue
                if tile in ("", "FLOOR"):
                    tiles.pop(f"{x},{y}", None)
                else:
                    tiles[f"{x},{y}"] = tile
            con.execute(
                "UPDATE battle_sessions SET tiles_json=? WHERE id=?",
                (json.dumps(tiles), int(session_id)),
            )
            self._touch(con, session_id)

    # --------------------------------------------------------- background
    def set_background(self, session_id, image_b64, actor_id, opacity=70):
        image_b64 = str(image_b64 or "")
        if len(image_b64) * 3 // 4 > MAX_BACKGROUND_BYTES:
            raise ValueError("That image is too large (max 3 MB after compression).")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._session(con, session_id)
            con.execute("DELETE FROM battle_backgrounds WHERE session_id=?", (int(session_id),))
            if image_b64:
                con.execute(
                    "INSERT INTO battle_backgrounds(session_id,image_b64,opacity,updated_at) VALUES(?,?,?,?)",
                    (int(session_id), image_b64, max(10, min(100, int(opacity))), _now()),
                )
            con.execute(
                "UPDATE battle_sessions SET background_version=background_version+1 WHERE id=?",
                (int(session_id),),
            )
            self._touch(con, session_id)

    def set_background_opacity(self, session_id, opacity, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            con.execute(
                "UPDATE battle_backgrounds SET opacity=? WHERE session_id=?",
                (max(10, min(100, int(opacity))), int(session_id)),
            )
            con.execute(
                "UPDATE battle_sessions SET background_version=background_version+1 WHERE id=?",
                (int(session_id),),
            )

    def background(self, session_id, viewer_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, viewer_id)
            self._require_view(con, self._session(con, session_id), viewer)
            row = con.execute(
                "SELECT image_b64, opacity FROM battle_backgrounds WHERE session_id=?", (int(session_id),)
            ).fetchone()
            return dict(row) if row else None

    # --------------------------------------------------------------- view
    def session_state(self, session_id, viewer_id):
        """Everything a client draws. Non-GM viewers never receive enemy HP
        numbers, hidden pins, or GM preset turn values."""
        with self.db.connect() as con:
            viewer = self._viewer(con, viewer_id)
            admin = is_admin_role(viewer["role"])
            session = self._session(con, session_id)
            self._require_view(con, session, viewer)
            rows = self._pins(con, session_id)
            sheet_ids = {row["sheet_id"] for row in rows if row.get("sheet_id")}
            sheets = {}
            for sheet_id in sheet_ids:
                sheet = self._sheet(con, sheet_id)
                if sheet:
                    sheets[sheet_id] = sheet
            users = {
                int(row["id"]): row["display_name"]
                for row in con.execute("SELECT id, display_name FROM users").fetchall()
            }
            fog = fog_of(session)
            pins = []
            for pin in rows:
                hp, max_hp, data = self._live_hp(con, pin, sheets)
                pin["hp"], pin["max_hp"] = hp, max_hp
                pin["state"] = pin_state(hp, max_hp)
                pin["hidden"] = bool(pin["hidden"])
                pin["user_name"] = users.get(int(pin["user_id"])) if pin.get("user_id") else None
                pin["own"] = self._owns(con, pin, viewer)
                pin["conditions"] = clean_conditions(json.loads(pin.pop("conditions_json", None) or "[]"))
                pin["awaiting_roll"] = (
                    session["status"] == "BATTLE" and pin["initiative"] is None and not pin["hidden"]
                )
                if data is not None:
                    pin["sheet_name"] = sheets[pin["sheet_id"]]["name"]
                    if admin or pin["own"]:
                        pin["fv"], pin["max_fv"] = data["forca_vontade_atual"], data["forca_vontade"]
                        pin["attributes"] = dict(data["atributos"])
                        pin["custom_dice"] = sorted(data["dados"]["custom"])
                pin["move_speed"] = int(pin.get("move_speed") or DEFAULT_SPEED)
                if not admin:
                    if pin["hidden"] or hidden_by_fog(fog, pin):
                        continue
                    pin.pop("preset_initiative", None)
                    if pin["kind"] == "ENEMY":
                        pin.pop("hp", None)
                        pin.pop("max_hp", None)
                pins.append(pin)
            order = [pin["id"] for pin in initiative_order(pins)]
            session["tiles"] = json.loads(session.pop("tiles_json") or "{}")
            session.pop("fog_json", None)
            session["fog"] = {"on": fog["on"], "revealed": sorted(fog["revealed"])}
            if fog["on"] and not admin:
                # Players don't get the layout of rooms they haven't seen.
                session["tiles"] = {k: v for k, v in session["tiles"].items() if k in fog["revealed"]}
            session["log"] = json.loads(session.pop("log_json") or "[]")
            if session["status"] != "BATTLE":
                phase = "SETUP"
            elif int(session["battle_round"] or 0) == 0:
                phase = "ROLLING"
            else:
                phase = "BATTLE"
            session["phase"] = phase
            # Same change token session_version() returns (the client compares them).
            sheet_versions = sum(int(sheet["version"]) for sheet in sheets.values())
            session["token"] = f"{session['version']}:{session['background_version']}:{sheet_versions}"
            operation = None
            if session.get("operation_id"):
                row = con.execute(
                    "SELECT id, title, status FROM operations WHERE id=?", (int(session["operation_id"]),)
                ).fetchone()
                operation = dict(row) if row else None
            return {
                "session": session, "pins": pins, "order": order, "admin": admin,
                "operation": operation,
                "active_operation_id": self._active_operation_id(con),
            }

    # --------------------------------------------------------------- pins
    def add_pin(self, session_id, kind, name, actor_id, max_hp=10, hp=None,
                user_id=None, preset_initiative=None, hidden=False, x=None, y=None, sheet_id=None):
        kind = str(kind).upper()
        name = str(name).strip()
        if kind not in PIN_KINDS:
            raise ValueError("Pin type must be PLAYER, ALLY or ENEMY.")
        if not name or len(name) > 40:
            raise ValueError("Give the pin a name (max 40 characters).")
        max_hp = int(max_hp)
        if max_hp < 1:
            raise ValueError("Max HP must be at least 1.")
        hp = max_hp if hp is None else int(hp)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            session = self._session(con, session_id)
            if sheet_id:
                sheet = self._sheet(con, sheet_id)
                if not sheet:
                    raise ValueError("That ficha no longer exists.")
                data = normalize_ficha(json.loads(sheet["data_json"]))
                hp, max_hp = data["vida_atual"], data["vida"]
            if x is None or y is None:
                x, y = self._free_cell(con, session)
            cursor = con.execute(
                """INSERT INTO battle_pins(session_id,kind,name,user_id,grid_x,grid_y,hp,max_hp,
                       preset_initiative,hidden,created_at,updated_at,sheet_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                (int(session_id), kind, name, int(user_id) if user_id else None, int(x), int(y),
                 hp, max_hp, int(preset_initiative) if preset_initiative not in (None, "") else None,
                 int(bool(hidden)), _now(), _now(), int(sheet_id) if sheet_id else None),
            )
            pin_id = int(cursor.fetchone()[0])
            events = [] if hidden else [f"{name} joined ({kind.lower()})"]
            if session["status"] == "BATTLE" and not hidden:
                pin = self._pin(con, pin_id)
                if not self._awaits_player(con, pin):
                    # Joining mid-battle: roll in so the pin gets a turn.
                    roll, initiative = self._roll_pin(con, pin_id, kind, preset_initiative)
                    events.append(f"{name} initiative {initiative}")
            self._touch(con, session_id, events)
            return pin_id

    def _roll_pin(self, con, pin_id, kind, preset):
        uses_preset = kind == "ENEMY" and preset not in (None, "")
        roll = None if uses_preset else self.rng.randint(1, 20)
        initiative = int(preset) if uses_preset else roll
        con.execute(
            "UPDATE battle_pins SET roll=?, initiative=? WHERE id=?",
            (roll, initiative, int(pin_id)),
        )
        return roll, initiative

    def move_pin(self, pin_id, x, y, actor_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            pin = self._pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            if not is_admin_role(viewer["role"]):
                if pin["kind"] != "PLAYER" or not self._owns(con, pin, viewer):
                    raise PermissionError("You can only move your own pin.")
                self._require_view(con, session, viewer)
            x, y = int(x), int(y)
            if not (0 <= x < session["grid_cols"] and 0 <= y < session["grid_rows"]):
                raise ValueError("That cell is outside the map.")
            if json.loads(session["tiles_json"] or "{}").get(f"{x},{y}") == "WALL":
                raise ValueError("That cell is a wall.")
            if (not is_admin_role(viewer["role"]) and session["status"] == "BATTLE"
                    and int(session["battle_round"] or 0) > 0):
                # In the fight players move on their own turn, within range.
                if session.get("turn_pin_id") != pin["id"]:
                    raise PermissionError("Wait for your turn to move.")
                reach = self._reach(con, session, pin)
                if (x, y) not in reach:
                    raise ValueError(
                        f"Too far: {pin['name']} moves {int(pin.get('move_speed') or DEFAULT_SPEED)} "
                        "cells per turn (water costs 2)."
                    )
            con.execute(
                "UPDATE battle_pins SET grid_x=?, grid_y=?, updated_at=? WHERE id=?",
                (x, y, _now(), int(pin_id)),
            )
            self._touch(con, pin["session_id"])

    def _write_sheet_vida(self, con, sheet_id, vida_atual):
        sheet = self._sheet(con, sheet_id)
        if not sheet:
            return
        data = normalize_ficha(json.loads(sheet["data_json"]))
        data["vida_atual"] = max(0, min(data["vida"], int(vida_atual)))
        con.execute(
            "UPDATE character_sheets SET data_json=?, version=version+1, updated_at=?, updated_by=? WHERE id=?",
            (json.dumps(data, ensure_ascii=False), _now(), "APP:BATTLE", int(sheet_id)),
        )

    def update_pin(self, pin_id, actor_id, **changes):
        allowed = {"name", "kind", "max_hp", "hp", "preset_initiative", "hidden", "user_id",
                   "initiative", "sheet_id"}
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"Unknown pin fields: {', '.join(sorted(unknown))}")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._pin(con, pin_id)
            old_hp, old_max, _data = self._live_hp(con, pin)
            before = pin_state(old_hp, old_max)
            values = dict(pin)
            values["hp"], values["max_hp"] = old_hp, old_max
            values.update(changes)
            values["kind"] = str(values["kind"]).upper()
            if values["kind"] not in PIN_KINDS:
                raise ValueError("Pin type must be PLAYER, ALLY or ENEMY.")
            values["name"] = str(values["name"]).strip()
            if not values["name"]:
                raise ValueError("Pin name is required.")
            values["max_hp"] = max(1, int(values["max_hp"]))
            values["hp"] = int(values["hp"])
            sheet_id = int(values["sheet_id"]) if values.get("sheet_id") else None
            if sheet_id:
                self._write_sheet_vida(con, sheet_id, values["hp"])
                _hp, values["max_hp"], _data = self._live_hp(con, {**values, "sheet_id": sheet_id})
                values["hp"] = _hp
            con.execute(
                """UPDATE battle_pins SET name=?, kind=?, max_hp=?, hp=?, preset_initiative=?,
                       hidden=?, user_id=?, initiative=?, sheet_id=?, updated_at=? WHERE id=?""",
                (values["name"], values["kind"], values["max_hp"], values["hp"],
                 int(values["preset_initiative"]) if values.get("preset_initiative") not in (None, "") else None,
                 int(bool(values["hidden"])),
                 int(values["user_id"]) if values.get("user_id") else None,
                 int(values["initiative"]) if values.get("initiative") not in (None, "") else None,
                 sheet_id, _now(), int(pin_id)),
            )
            after = pin_state(values["hp"], values["max_hp"])
            events = []
            if before != after and not values["hidden"]:
                events.append(f"{values['name']} is {after}")
                if after == "DEFEATED":
                    self._event(con, pin["session_id"], "DEFEATED", name=values["name"], kind=values["kind"])
            if pin["hidden"] and not values["hidden"]:
                events.append(f"{values['name']} appears")
                session = self._session(con, pin["session_id"])
                if session["status"] == "BATTLE" and values.get("initiative") in (None, ""):
                    revealed = self._pin(con, pin_id)
                    if not self._awaits_player(con, revealed):
                        self._roll_pin(con, pin_id, revealed["kind"], revealed.get("preset_initiative"))
            self._touch(con, pin["session_id"], events)

    def adjust_hp(self, pin_id, delta, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._pin(con, pin_id)
            hp, _max_hp, _data = self._live_hp(con, pin)
        self.update_pin(pin_id, actor_id, hp=int(hp) + int(delta))

    def set_conditions(self, pin_id, conditions, actor_id):
        conditions = clean_conditions(conditions)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._pin(con, pin_id)
            old = {entry["name"] for entry in clean_conditions(json.loads(pin.get("conditions_json") or "[]"))}
            con.execute(
                "UPDATE battle_pins SET conditions_json=?, updated_at=? WHERE id=?",
                (json.dumps(conditions, ensure_ascii=False), _now(), int(pin_id)),
            )
            events = []
            if not pin["hidden"]:
                for entry in conditions:
                    if entry["name"] not in old:
                        rounds = f" ({entry['rounds']} rounds)" if entry["rounds"] else ""
                        events.append(f"{pin['name']}: {entry['name']}{rounds}")
                        self._event(con, pin["session_id"], "CONDITION", name=pin["name"],
                                    condition=entry["name"], rounds=entry["rounds"])
                for name in old - {entry["name"] for entry in conditions}:
                    events.append(f"{pin['name']}: {name} ended")
            self._touch(con, pin["session_id"], events)

    def add_condition(self, pin_id, name, rounds, actor_id):
        with self.db.connect() as con:
            pin = self._pin(con, pin_id)
        current = [entry for entry in clean_conditions(json.loads(pin.get("conditions_json") or "[]"))
                   if entry["name"] != str(name).strip().upper()]
        self.set_conditions(pin_id, current + [{"name": name, "rounds": rounds}], actor_id)

    def remove_condition(self, pin_id, name, actor_id):
        with self.db.connect() as con:
            pin = self._pin(con, pin_id)
        current = [entry for entry in clean_conditions(json.loads(pin.get("conditions_json") or "[]"))
                   if entry["name"] != str(name).strip().upper()]
        self.set_conditions(pin_id, current, actor_id)

    def delete_pin(self, pin_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._pin(con, pin_id)
            con.execute("DELETE FROM battle_pins WHERE id=?", (int(pin_id),))
            session = self._session(con, pin["session_id"])
            if session.get("turn_pin_id") == pin["id"]:
                con.execute(
                    "UPDATE battle_sessions SET turn_pin_id=NULL WHERE id=?", (pin["session_id"],)
                )
            self._maybe_begin(con, pin["session_id"])
            self._touch(con, pin["session_id"], [] if pin["hidden"] else [f"{pin['name']} removed"])

    # ----------------------------------------------------------- movement
    @staticmethod
    def _mark_turn_origin(con, pin_id):
        """Remember where a pin starts its turn: its range is measured from here."""
        if pin_id is None:
            return
        row = con.execute("SELECT grid_x, grid_y FROM battle_pins WHERE id=?", (int(pin_id),)).fetchone()
        if row:
            con.execute(
                "UPDATE battle_pins SET turn_origin=? WHERE id=?",
                (f"{int(row['grid_x'])},{int(row['grid_y'])}", int(pin_id)),
            )

    def _reach(self, con, session, pin):
        pins = []
        for other in self._pins(con, session["id"]):
            hp, max_hp, _data = self._live_hp(con, other)
            pins.append({**other, "state": pin_state(hp, max_hp)})
        origin = None
        if session.get("turn_pin_id") == pin["id"]:
            origin = parse_cell(pin.get("turn_origin"))
        origin = origin or (int(pin["grid_x"]), int(pin["grid_y"]))
        blockers, occupied = movement_blockers(pins, pin)
        return reachable_cells(
            origin, int(pin.get("move_speed") or DEFAULT_SPEED),
            int(session["grid_cols"]), int(session["grid_rows"]),
            json.loads(session["tiles_json"] or "{}"), blockers, occupied,
        )

    def set_move_speed(self, pin_id, speed, actor_id):
        speed = max(0, min(30, int(speed)))
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._pin(con, pin_id)
            con.execute("UPDATE battle_pins SET move_speed=? WHERE id=?", (speed, int(pin_id)))
            self._touch(con, pin["session_id"])

    # ------------------------------------------------------ vida / damage
    def _set_hp(self, con, pin, value):
        """Write a pin's HP (into its ficha's VIDA when linked). Returns
        (state_before, state_after, hp, max_hp)."""
        hp, max_hp, data = self._live_hp(con, pin)
        before = pin_state(hp, max_hp)
        value = max(0, min(int(max_hp), int(value)))
        if data is not None:
            self._write_sheet_vida(con, pin["sheet_id"], value)
        con.execute("UPDATE battle_pins SET hp=?, updated_at=? WHERE id=?", (value, _now(), int(pin["id"])))
        return before, pin_state(value, max_hp), value, int(max_hp)

    def _state_events(self, con, pin, before, after, events):
        if before != after and not pin["hidden"]:
            events.append(f"{pin['name']} is {after}")
            if after == "DEFEATED":
                self._event(con, pin["session_id"], "DEFEATED", name=pin["name"], kind=pin["kind"])

    def adjust_vitals(self, pin_id, actor_id, vida=0, fv=0):
        """±VIDA / ±FV from the battle screen, by the pin's owner or the GM.
        A ficha pin changes the ficha itself (Discord's !stats sees it)."""
        vida, fv = int(vida), int(fv)
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            pin = self._pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            if not is_admin_role(viewer["role"]):
                if not self._owns(con, pin, viewer):
                    raise PermissionError("You can only change your own VIDA / FV.")
                self._require_view(con, session, viewer)
            sheet = self._sheet(con, pin.get("sheet_id"))
            if fv and not sheet:
                raise ValueError("This pin has no ficha, so it has no FV.")
            events = []
            hp, max_hp, _data = self._live_hp(con, pin)
            before, after = pin_state(hp, max_hp), pin_state(hp, max_hp)
            if vida:
                before, after, hp, max_hp = self._set_hp(con, pin, hp + vida)
            fv_now = max_fv = None
            if sheet:
                data = normalize_ficha(json.loads(self._sheet(con, pin["sheet_id"])["data_json"]))
                if fv:
                    # Same rule as the bot's FV buttons: never below 0.
                    data["forca_vontade_atual"] = max(0, data["forca_vontade_atual"] + fv)
                    con.execute(
                        "UPDATE character_sheets SET data_json=?, version=version+1, updated_at=?, updated_by=? "
                        "WHERE id=?",
                        (json.dumps(data, ensure_ascii=False), _now(), "APP:BATTLE", int(pin["sheet_id"])),
                    )
                fv_now, max_fv = data["forca_vontade_atual"], data["forca_vontade"]
            if not pin["hidden"] and pin["kind"] != "ENEMY":
                parts = ([f"VIDA {vida:+d}"] if vida else []) + ([f"FV {fv:+d}"] if fv else [])
                if parts:
                    events.append(f"{pin['name']}: {' '.join(parts)}")
            self._state_events(con, pin, before, after, events)
            self._touch(con, pin["session_id"], events)
            return {"hp": hp, "max_hp": max_hp, "fv": fv_now, "max_fv": max_fv, "state": after}

    def damage_roll(self, pin_id, key, target_pin_id, actor_id):
        """Roll one of the pin's CUSTOM dice (a weapon, a power) and take the
        total off the target's VIDA. Attribute rolls are checks, not damage."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            admin = is_admin_role(viewer["role"])
            pin = self._pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            if not admin:
                if not self._owns(con, pin, viewer):
                    raise PermissionError("You can only roll for your own pin.")
                self._require_view(con, session, viewer)
                if session["status"] != "BATTLE":
                    raise ValueError("Damage rolls are for a live battle.")
            sheet = self._sheet(con, pin.get("sheet_id"))
            if not sheet:
                raise ValueError("Link a ficha first: damage comes from its custom dice.")
            data = normalize_ficha(json.loads(sheet["data_json"]))
            if str(key) not in data["dados"]["custom"]:
                raise ValueError("Damage comes from custom dice (weapons, powers), not attributes.")
            target = self._pin(con, target_pin_id)
            if target["session_id"] != pin["session_id"]:
                raise ValueError("That target is not on this map.")
            if not admin and (target["hidden"] or hidden_by_fog(fog_of(session), target)):
                raise ValueError("You can't see that target.")
            label, expr, modo = dice_for(data, key)
            details, total = rolar_expr(expr, modo, self.rng)
            hp, _max_hp, _target_data = self._live_hp(con, target)
            before, after, _hp, _max = self._set_hp(con, target, hp - int(total))
            events = [] if pin["hidden"] else [f"{pin['name']} hit {target['name']} with {label}: {total} damage"]
            self._state_events(con, target, before, after, events)
            if not pin["hidden"]:
                self._event(con, session["id"], "DAMAGE", name=pin["name"], target=target["name"],
                            label=label, expr=expr, modo=modo, details=[str(d) for d in details],
                            total=total, state=after)
            self._touch(con, session["id"], events)
            return {"label": label, "expr": expr, "modo": modo, "details": details, "total": total,
                    "target": target["name"], "state": after,
                    "text": roll_text(pin["name"], label, expr, modo, details, total)}

    # ---------------------------------------------------------------- fog
    def set_fog(self, session_id, actor_id, on=None, cells=None, reveal=True, everything=None):
        """GM fog of war. ``on`` switches it, ``cells`` reveals/covers cells
        (the brush), ``everything`` True/False reveals or covers the map."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            session = self._session(con, session_id)
            fog = fog_of(session)
            if on is not None:
                fog["on"] = bool(on)
            if everything is True:
                fog["revealed"] = {f"{x},{y}" for x in range(int(session["grid_cols"]))
                                   for y in range(int(session["grid_rows"]))}
            elif everything is False:
                fog["revealed"] = set()
            for cell in cells or ():
                x, y = int(cell[0]), int(cell[1])
                if 0 <= x < int(session["grid_cols"]) and 0 <= y < int(session["grid_rows"]):
                    (fog["revealed"].add if reveal else fog["revealed"].discard)(f"{x},{y}")
            con.execute(
                "UPDATE battle_sessions SET fog_json=? WHERE id=?",
                (json.dumps({"on": fog["on"], "revealed": sorted(fog["revealed"])}), int(session_id)),
            )
            events = []
            if on is not None:
                events.append("Fog of war on" if fog["on"] else "Fog of war off")
            self._touch(con, session_id, events)
            return fog["on"]

    # ----------------------------------------------------- mission battle
    def create_from_mission(self, plot_id, actor_id, cols=20, rows=12):
        """Open a battle map for the mission on ``plot_id``: its recon enemy
        entries become enemy pins (3 x Criminoso -> Criminoso 1..3) and the
        open operation's players come in with their principal ficha.
        Reuses that mission's map if it is already being prepared."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            mission = con.execute(
                """SELECT m.id, m.title, m.enemy_entries_json, p.name AS plot_name
                   FROM map_missions m JOIN map_plots p ON p.id=m.plot_id
                   WHERE m.plot_id=? AND m.active=1 ORDER BY m.id DESC LIMIT 1""",
                (int(plot_id),),
            ).fetchone()
            if not mission:
                raise ValueError("This plot has no active mission.")
            mission = dict(mission)
            existing = con.execute(
                "SELECT id FROM battle_sessions WHERE mission_plot_id=? AND status='SETUP' ORDER BY id DESC LIMIT 1",
                (int(plot_id),),
            ).fetchone()
            if existing:
                return int(existing["id"]), False
            title = str(mission["title"] or f"Missão {mission['plot_name']}")[:80]
            session_id = int(con.execute(
                """INSERT INTO battle_sessions(title,grid_cols,grid_rows,created_by,created_at,updated_at,
                       mission_plot_id) VALUES(?,?,?,?,?,?,?) RETURNING id""",
                (title, int(cols), int(rows), int(actor_id), _now(), _now(), int(plot_id)),
            ).fetchone()[0])

            def place(kind, name, x, y, hp, user_id=None, sheet_id=None):
                con.execute(
                    """INSERT INTO battle_pins(session_id,kind,name,user_id,grid_x,grid_y,hp,max_hp,
                           hidden,created_at,updated_at,sheet_id) VALUES(?,?,?,?,?,?,?,?,0,?,?,?)""",
                    (session_id, kind, name[:40], user_id, x, y, hp, hp, _now(), _now(), sheet_id),
                )

            try:
                entries = json.loads(mission["enemy_entries_json"] or "[]")
            except (TypeError, ValueError):
                entries = []
            # Every other row first so name plates don't overlap, then the gaps.
            row_order = list(range(1, rows, 2)) + list(range(0, rows, 2))

            def slot(index, column):
                return column, row_order[index % len(row_order)]

            spot = 0
            for entry in entries if isinstance(entries, list) else []:
                if not isinstance(entry, dict) or not str(entry.get("name") or "").strip():
                    continue
                quantity = max(1, min(12, int(entry.get("quantity") or 1)))
                hp = ENEMY_HP_BY_CATEGORY.get(str(entry.get("category") or "").upper(), 20)
                for number in range(1, quantity + 1):
                    name = str(entry["name"]).strip() + (f" {number}" if quantity > 1 else "")
                    place("ENEMY", name, *slot(spot, cols - 2 - spot // rows), hp)
                    spot += 1
            operation_id = self._active_operation_id(con)
            players = con.execute(
                """SELECT u.id, u.display_name, u.discord_id FROM operation_attendees a
                   JOIN users u ON u.id=a.user_id WHERE a.operation_id=? ORDER BY u.display_name""",
                (operation_id,),
            ).fetchall() if operation_id else []
            for index, player in enumerate(players):
                sheet = None
                if player["discord_id"]:
                    owned = con.execute(
                        "SELECT * FROM character_sheets WHERE owner_discord_id=? ORDER BY id",
                        (str(player["discord_id"]),),
                    ).fetchall()
                    owned = [dict(row) for row in owned]
                    sheet = next((row for row in owned if json.loads(row["data_json"]).get("principal")),
                                 owned[0] if owned else None)
                if sheet:
                    data = normalize_ficha(json.loads(sheet["data_json"]))
                    place("PLAYER", sheet["name"], *slot(index, 1 + index // rows), data["vida"],
                          int(player["id"]), int(sheet["id"]))
                    con.execute(
                        "UPDATE battle_pins SET hp=? WHERE session_id=? AND sheet_id=?",
                        (data["vida_atual"], session_id, int(sheet["id"])),
                    )
                else:
                    place("PLAYER", str(player["display_name"]), *slot(index, 1 + index // rows), 20,
                          int(player["id"]))
            self._touch(con, session_id, [f"Battle map for mission: {title}"])
            return session_id, True

    # ------------------------------------------------------------- battle
    def _public_order(self, con, pins):
        return [
            {"name": pin["name"], "kind": pin["kind"], "initiative": pin["initiative"],
             "mention": self._mention(con, pin)}
            for pin in initiative_order(pins) if not pin["hidden"]
        ]

    def start_battle(self, session_id, actor_id):
        """Players linked to an account/ficha roll their own 1d20; everyone
        else rolls now (enemies use the GM's preset when there is one)."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            session = self._session(con, session_id)
            operation_id = self._active_operation_id(con)
            if not operation_id:
                raise ValueError("Open an operation first: players only get the battle map inside an operation.")
            pins = self._pins(con, session_id)
            if not any(not pin["hidden"] for pin in pins):
                raise ValueError("Add pins before starting the battle.")
            events, waiting = ["Battle started"], []
            for pin in pins:
                if self._awaits_player(con, pin):
                    con.execute("UPDATE battle_pins SET roll=NULL, initiative=NULL WHERE id=?", (pin["id"],))
                    pin["roll"] = pin["initiative"] = None
                    waiting.append(pin)
                    continue
                if pin["hidden"]:
                    con.execute("UPDATE battle_pins SET roll=NULL, initiative=NULL WHERE id=?", (pin["id"],))
                    pin["roll"] = pin["initiative"] = None
                    continue
                roll, initiative = self._roll_pin(con, pin["id"], pin["kind"], pin.get("preset_initiative"))
                pin["roll"], pin["initiative"] = roll, initiative
                if pin["kind"] == "ENEMY" and pin.get("preset_initiative") not in (None, ""):
                    events.append(f"{pin['name']} acts at {initiative}")
                else:
                    events.append(f"{pin['name']} rolled initiative: {roll}")
            con.execute(
                "UPDATE battle_sessions SET status='BATTLE', battle_round=0, turn_pin_id=NULL, operation_id=? WHERE id=?",
                (operation_id, int(session["id"])),
            )
            self._event(
                con, session_id, "START", title=session["title"],
                waiting=[{"name": pin["name"], "mention": self._mention(con, pin)} for pin in waiting],
                order=self._public_order(con, pins),
            )
            if waiting:
                events.append("Waiting for initiative: " + ", ".join(pin["name"] for pin in waiting))
            self._notify_battle(con, session, operation_id, pins)
            first = self._maybe_begin(con, session_id, events)
            self._touch(con, session_id, events)
            return first

    def _notify_battle(self, con, session, operation_id, pins):
        recipients = {
            int(row["user_id"]) for row in con.execute(
                "SELECT user_id FROM operation_attendees WHERE operation_id=?", (operation_id,)
            ).fetchall()
        }
        recipients |= {int(pin["user_id"]) for pin in pins if pin.get("user_id")}
        for user_id in recipients:
            con.execute(
                "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                (user_id, f"BATTLE STARTED: {session['title']}"[:180],
                 "The GM started a battle. Open BATTLE in the menu to see the map"
                 " and roll your initiative.", "BATTLE", _now()),
            )

    def _maybe_begin(self, con, session_id, events=None):
        """Leave the rolling phase once every visible pin has an initiative."""
        session = self._session(con, session_id)
        if session["status"] != "BATTLE" or int(session["battle_round"] or 0) != 0:
            return session.get("turn_pin_id")
        pins = self._pins(con, session_id)
        if any(pin["initiative"] is None and not pin["hidden"] for pin in pins):
            return None
        first = self._next_actor(con, pins, None)
        con.execute(
            "UPDATE battle_sessions SET battle_round=1, turn_pin_id=? WHERE id=?",
            (first, int(session_id)),
        )
        self._mark_turn_origin(con, first)
        name = next((pin["name"] for pin in pins if pin["id"] == first), None)
        if events is not None:
            events.append("Round 1")
            if name:
                events.append(f"{name}'s turn")
        self._event(con, session_id, "ORDER", order=self._public_order(con, pins))
        if first is not None:
            pin = next(pin for pin in pins if pin["id"] == first)
            self._event(con, session_id, "TURN", round=1, name=pin["name"], kind=pin["kind"],
                        mention=self._mention(con, pin))
        return first

    def roll_initiative(self, pin_id, actor_id):
        """A player rolls their own initiative (server-side 1d20)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            pin = self._pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            if not is_admin_role(viewer["role"]):
                if not self._owns(con, pin, viewer):
                    raise PermissionError("That is not your pin.")
                self._require_view(con, session, viewer)
            return self._apply_initiative_roll(con, session, pin)

    def roll_initiative_for_discord(self, discord_id):
        """``!iniciativa`` on Discord: roll for this Discord user's waiting pin."""
        discord_id = str(discord_id or "").strip()
        if not discord_id:
            raise ValueError("Unknown Discord user.")
        with self.db.connect() as con:
            operation_id = self._active_operation_id(con)
            if not operation_id:
                raise ValueError("Nenhuma operação aberta.")
            for row in con.execute(
                "SELECT * FROM battle_sessions WHERE status='BATTLE' AND operation_id=? ORDER BY id DESC",
                (operation_id,),
            ).fetchall():
                session = dict(row)
                for pin in self._pins(con, session["id"]):
                    if pin["initiative"] is not None or pin["hidden"]:
                        continue
                    if self._mention(con, pin) == discord_id:
                        return self._apply_initiative_roll(con, session, pin)
            raise ValueError("Você não tem iniciativa para rolar agora.")

    def _apply_initiative_roll(self, con, session, pin):
        if session["status"] != "BATTLE":
            raise ValueError("The battle has not started.")
        if pin["initiative"] is not None:
            raise ValueError(f"{pin['name']} already rolled ({pin['initiative']}).")
        roll = self.rng.randint(1, 20)
        con.execute("UPDATE battle_pins SET roll=?, initiative=? WHERE id=?", (roll, roll, int(pin["id"])))
        events = [f"{pin['name']} rolled initiative: {roll}"]
        self._event(con, session["id"], "INITIATIVE", name=pin["name"], roll=roll)
        self._maybe_begin(con, session["id"], events)
        self._touch(con, session["id"], events)
        return roll

    def roll_missing(self, session_id, actor_id):
        """GM: roll for every player who has not rolled yet."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            session = self._session(con, session_id)
            if session["status"] != "BATTLE":
                raise ValueError("Start the battle first.")
            events = []
            for pin in self._pins(con, session_id):
                if pin["initiative"] is None and not pin["hidden"]:
                    roll, initiative = self._roll_pin(con, pin["id"], pin["kind"], pin.get("preset_initiative"))
                    events.append(f"{pin['name']} rolled initiative: {roll} (by GM)")
                    self._event(con, session_id, "INITIATIVE", name=pin["name"], roll=roll, by_gm=True)
            self._maybe_begin(con, session_id, events)
            self._touch(con, session_id, events)

    @staticmethod
    def _next_actor(con, pins, current_id):
        """Next pin in order that can act (not defeated, not hidden)."""
        order = initiative_order(pins)
        able_ids = set()
        for pin in order:
            if pin["hidden"]:
                continue
            hp, max_hp = int(pin["hp"]), int(pin["max_hp"])
            if pin.get("sheet_id") and con is not None:
                row = con.execute(
                    "SELECT data_json FROM character_sheets WHERE id=?", (int(pin["sheet_id"]),)
                ).fetchone()
                if row:
                    data = normalize_ficha(json.loads(row["data_json"]))
                    hp, max_hp = data["vida_atual"], data["vida"]
            if pin_state(hp, max_hp) != "DEFEATED":
                able_ids.add(pin["id"])
        if not able_ids:
            return None
        ids = [pin["id"] for pin in order]
        if current_id not in ids:
            return next(pin["id"] for pin in order if pin["id"] in able_ids)
        start = ids.index(current_id)
        for offset in range(1, len(order) + 1):
            candidate = order[(start + offset) % len(order)]
            if candidate["id"] in able_ids:
                return candidate["id"]
        return None

    def next_turn(self, session_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            session = self._session(con, session_id)
            if session["status"] != "BATTLE":
                raise ValueError("Start the battle first.")
            if int(session["battle_round"] or 0) == 0:
                raise ValueError("Still waiting for initiative rolls (use ROLL MISSING to roll for them).")
            pins = self._pins(con, session_id)
            order_ids = [pin["id"] for pin in initiative_order(pins)]
            current = session.get("turn_pin_id")
            following = self._next_actor(con, pins, current)
            new_round = int(session["battle_round"] or 1)
            events = []
            if following is not None and current in order_ids:
                if order_ids.index(following) <= order_ids.index(current):
                    new_round += 1
                    events.append(f"Round {new_round}")
                    events.extend(self._tick_conditions(con, session_id, pins))
            con.execute(
                "UPDATE battle_sessions SET turn_pin_id=?, battle_round=? WHERE id=?",
                (following, new_round, int(session_id)),
            )
            self._mark_turn_origin(con, following)
            pin = next((pin for pin in pins if pin["id"] == following), None)
            if pin:
                events.append(f"{pin['name']}'s turn")
                self._event(con, session_id, "TURN", round=new_round, name=pin["name"], kind=pin["kind"],
                            mention=self._mention(con, pin))
            self._touch(con, session_id, events)
            return following

    def _tick_conditions(self, con, session_id, pins):
        """A new round: every timed condition loses one round; 0 = gone."""
        events = []
        for pin in pins:
            conditions = clean_conditions(json.loads(pin.get("conditions_json") or "[]"))
            if not conditions:
                continue
            kept = []
            for entry in conditions:
                if entry["rounds"] is None:
                    kept.append(entry)
                elif entry["rounds"] > 1:
                    kept.append({"name": entry["name"], "rounds": entry["rounds"] - 1})
                elif not pin["hidden"]:
                    events.append(f"{pin['name']}: {entry['name']} ended")
            if kept != conditions:
                con.execute(
                    "UPDATE battle_pins SET conditions_json=? WHERE id=?",
                    (json.dumps(kept, ensure_ascii=False), pin["id"]),
                )
        return events

    def end_battle(self, session_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            session = self._session(con, session_id)
            con.execute(
                "UPDATE battle_sessions SET status='SETUP', turn_pin_id=NULL, battle_round=0 WHERE id=?",
                (int(session_id),),
            )
            con.execute(
                "UPDATE battle_pins SET initiative=NULL, roll=NULL, turn_origin=NULL WHERE session_id=?",
                (int(session_id),),
            )
            if session["status"] == "BATTLE":
                self._event(con, session_id, "END", title=session["title"],
                            rounds=int(session["battle_round"] or 0))
            self._touch(con, session_id, ["Battle ended"])

    @staticmethod
    def end_battles_for_operation(con, operation_id):
        """Closing an operation closes its battles (players lose access)."""
        rows = con.execute(
            "SELECT id, title, battle_round FROM battle_sessions WHERE status='BATTLE' AND operation_id=?",
            (int(operation_id),),
        ).fetchall()
        for row in rows:
            con.execute(
                "UPDATE battle_sessions SET status='SETUP', turn_pin_id=NULL, battle_round=0, "
                "version=version+1 WHERE id=?", (row["id"],),
            )
            con.execute("UPDATE battle_pins SET initiative=NULL, roll=NULL, turn_origin=NULL WHERE session_id=?", (row["id"],))
            BattleService._event(con, row["id"], "END", title=row["title"], rounds=int(row["battle_round"] or 0))

    # -------------------------------------------------------------- rolls
    def roll_for_pin(self, pin_id, key, actor_id):
        """Roll a ficha attribute/custom die for a pin (its owner or the GM).
        The result goes to the battle log and to Discord."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            pin = self._pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            if not is_admin_role(viewer["role"]):
                if not self._owns(con, pin, viewer):
                    raise PermissionError("You can only roll for your own pin.")
                self._require_view(con, session, viewer)
            sheet = self._sheet(con, pin.get("sheet_id"))
            if key == "d20" or not sheet:
                label, expr, modo = "d20", "1d20", "quantitativo"
            else:
                label, expr, modo = dice_for(json.loads(sheet["data_json"]), key)
            details, total = rolar_expr(expr, modo, self.rng)
            secret = bool(pin["hidden"])
            text = roll_text(pin["name"], label, expr, modo, details, total)
            if not pin["hidden"]:
                self._event(con, session["id"], "ROLL", name=pin["name"], label=label, expr=expr,
                            modo=modo, details=[str(d) for d in details], total=total)
            self._touch(con, session["id"], [] if secret else [f"{pin['name']} rolled {label}: {total}"])
            return {"label": label, "expr": expr, "modo": modo, "details": details, "total": total, "text": text}

    def log_discord_roll(self, discord_id, text):
        """A roll made on Discord (bot ``!dados roll``) shows in the live battle log."""
        discord_id = str(discord_id or "").strip()
        with self.db.connect() as con:
            operation_id = self._active_operation_id(con)
            if not operation_id or not discord_id:
                return False
            for row in con.execute(
                "SELECT id FROM battle_sessions WHERE status='BATTLE' AND operation_id=?", (operation_id,)
            ).fetchall():
                for pin in self._pins(con, row["id"]):
                    if not pin["hidden"] and self._mention(con, pin) == discord_id:
                        self._touch(con, row["id"], [f"[Discord] {str(text)[:120]}"])
                        return True
            return False

    def public_status(self):
        """``!batalha`` on Discord: the live battle as anyone at the table may
        see it (names, order, states, conditions; never HP numbers)."""
        with self.db.connect() as con:
            operation_id = self._active_operation_id(con)
            if not operation_id:
                return None
            row = con.execute(
                "SELECT * FROM battle_sessions WHERE status='BATTLE' AND operation_id=? ORDER BY id DESC LIMIT 1",
                (operation_id,),
            ).fetchone()
            if not row:
                return None
            session = dict(row)
            pins = []
            fog = fog_of(session)
            for pin in self._pins(con, session["id"]):
                if pin["hidden"] or hidden_by_fog(fog, pin):
                    continue
                hp, max_hp, _data = self._live_hp(con, pin)
                pins.append({
                    "id": pin["id"], "name": pin["name"], "kind": pin["kind"],
                    "initiative": pin["initiative"], "roll": pin["roll"],
                    "state": pin_state(hp, max_hp),
                    "conditions": clean_conditions(json.loads(pin.get("conditions_json") or "[]")),
                })
            return {
                "title": session["title"], "round": int(session["battle_round"] or 0),
                "turn_pin_id": session.get("turn_pin_id"),
                "order": [pin["id"] for pin in initiative_order(pins)],
                "waiting": [pin["name"] for pin in pins if pin["initiative"] is None],
                "pins": pins,
            }

    def live_battle_overview(self):
        """For the Discord bot (battle music): the live battle and the Discord
        ids of the people in it (pin owners + GMs), or None."""
        with self.db.connect() as con:
            operation_id = self._active_operation_id(con)
            if not operation_id:
                return None
            row = con.execute(
                "SELECT * FROM battle_sessions WHERE status='BATTLE' AND operation_id=? ORDER BY id DESC LIMIT 1",
                (operation_id,),
            ).fetchone()
            if not row:
                return None
            session = dict(row)
            ids = {self._mention(con, pin) for pin in self._pins(con, session["id"]) if not pin["hidden"]}
            for user in con.execute("SELECT role, discord_id FROM users WHERE discord_id IS NOT NULL").fetchall():
                if is_admin_role(user["role"]) and str(user["discord_id"]).isdigit():
                    ids.add(str(user["discord_id"]))
            ids.discard("")
            return {"id": int(session["id"]), "title": session["title"],
                    "round": int(session["battle_round"] or 0), "discord_ids": sorted(ids)}

    def queue_general_roll(self, roll):
        """Rolls from the FICHAS page (outside battles) also reach Discord."""
        with self.db.connect() as con:
            self._event(con, 0, "ROLL", name=roll["name"], label=roll["label"], expr=roll["expr"],
                        modo=roll["modo"], details=[str(d) for d in roll["details"]], total=roll["total"])

    # ------------------------------------------------------ discord queue
    def claim_events(self, actor_id, limit=10, max_age_seconds=900):
        """GM app: take unposted events (each one exactly once). Events older
        than ``max_age_seconds`` are marked done without being returned, so a
        GM opening the app hours later does not flood the channel."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cutoff = (datetime.now(timezone.utc) - timedelta(seconds=max_age_seconds)).isoformat(timespec="seconds")
            con.execute(
                "UPDATE battle_events SET posted_at=? WHERE posted_at IS NULL AND created_at<?",
                (_now(), cutoff),
            )
            rows = con.execute(
                "SELECT id FROM battle_events WHERE posted_at IS NULL ORDER BY id LIMIT ?", (int(limit),)
            ).fetchall()
            claimed = []
            for row in rows:
                taken = con.execute(
                    "UPDATE battle_events SET posted_at=? WHERE id=? AND posted_at IS NULL RETURNING id,session_id,kind,payload_json",
                    (_now(), int(row["id"])),
                ).fetchone()
                if taken:
                    event = dict(taken)
                    event["payload"] = json.loads(event.pop("payload_json") or "{}")
                    claimed.append(event)
            return claimed

    def has_unposted_events(self):
        with self.db.connect() as con:
            return bool(con.execute("SELECT 1 FROM battle_events WHERE posted_at IS NULL LIMIT 1").fetchone())


ATTRIBUTE_BUTTONS = tuple(ATTRIBUTE_LABELS.items())

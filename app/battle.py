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
  GM-made condition types (CONDITIONS editor) deal damage / heal at the
  start of the pin's turn (fixed, dice or both), last N of its turns or
  until a save succeeds; saves roll at the end of its turn (automatic) or
  with the SAVE button during it.
* Movement: each pin has a budget of blocks per turn (the ficha's
  ``movimento``, default 5); every block walked on its turn comes off it.
  Diagonals alternate 1 / 2 blocks (1st diagonal 1, 2nd 2, 3rd 1...), so
  walking diagonally never reaches farther than walking straight.
* FORÇA DE VONTADE: a ficha pin regains 1d2 + half its NÚCLEO (rounded
  down) at the start of each of its own turns, up to its maximum (operation
  setting ``fv_regen_per_turn``: 1 = on, 0 = off). A custom die may cost FV
  (``custo_fv``: a number or dice), paid when its damage is rolled.
* Attacks: a custom die may carry ``ataque``, an ability for the targeting
  engine (``targeting.py``): it starts at the attacker's pin and is aimed at
  a tile / direction; range, trajectory, area, collisions, chain jumps and
  persistence are separate properties. Damage rolled by players waits for
  the GM to ACCEPT/DENY. Persistent effects (``battle_effects``): ZONA
  damages whoever starts a turn inside, ARMADILHA springs on the first pin
  to stop on it, BARREIRA blocks movement and attacks like a wall.
* VIDA and FV may go over their maximum (sobrevida); only 0 is a floor.
* Discord-worthy events are queued in ``battle_events``; the GM's app posts
  them to the battle webhook (so rolls made on any player PC reach Discord).
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone

try:
    from .database import is_admin_role
    from .targeting import Board, affectable, deals_damage_now, effect_cells, resolve
    from .fichas import (
        ATTRIBUTE_LABELS, ATTRIBUTES, DEFAULT_MOVEMENT, MAX_MOVEMENT, MODES,
        clean_attack, clean_fv_cost, dice_for, fv_cost_range, ficha_data, movement_of, rolar_expr,
        roll_text,
    )
except ImportError:
    from database import is_admin_role
    from targeting import Board, affectable, deals_damage_now, effect_cells, resolve
    from fichas import (
        ATTRIBUTE_LABELS, ATTRIBUTES, DEFAULT_MOVEMENT, MAX_MOVEMENT, MODES,
        clean_attack, clean_fv_cost, dice_for, fv_cost_range, ficha_data, movement_of, rolar_expr,
        roll_text,
    )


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


DEFAULT_SPEED = DEFAULT_MOVEMENT  # 5 blocks per turn
CONDITION_EFFECTS = ("DANO", "CURA", "NENHUM")
MAX_CONDITION_TYPES = 60
DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
VISION_RADIUS = 3  # fog clears by itself this far around player pins
MOVE_COST = {"WATER": 2}
FV_REGEN_DICE = "1d2"   # + NÚCLEO // 2, at the start of the pin's own turn


def fv_regen_amount(nucleo, rng=None):
    """(details, amount) FV regained at the start of an own turn."""
    details, rolled = rolar_expr(FV_REGEN_DICE, "quantitativo", rng)
    bonus = max(0, int(nucleo or 0)) // 2
    return details + ([f"+{bonus} (NÚCLEO/2)"] if bonus else []), int(rolled) + bonus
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


def reachable_cells(origin, speed, cols, rows, tiles, blockers=(), occupied=(), diagonal_parity=0,
                    with_parity=False):
    """Movement range: {(x, y): cost} a pin can reach from ``origin`` with
    ``speed`` points. 8 directions, 1 point per straight step (WATER costs
    2). Diagonals alternate 1 / 2 points (the 2nd, 4th... diagonal of the
    turn costs one more), so a diagonal walk is never longer than a straight
    one; ``diagonal_parity`` = 1 when the pin's last diagonal this turn cost
    1. WALLs and opposing pins (``blockers``) can't be crossed, no squeezing
    between two walls diagonally, and you can't stop on another pin
    (``occupied``). ``with_parity`` -> {(x, y): (cost, parity after)}."""
    import heapq

    origin = (int(origin[0]), int(origin[1]))
    tiles = tiles or {}
    blockers, occupied = set(blockers), set(occupied)
    start = (origin[0], origin[1], 1 if diagonal_parity else 0)
    best = {start: 0}
    heap = [(0, start)]
    while heap:
        cost, state = heapq.heappop(heap)
        x, y, parity = state
        if cost > best.get(state, cost):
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
                diagonal = bool(dx and dy)
                if diagonal and tiles.get(f"{x + dx},{y}") == "WALL" and tiles.get(f"{x},{y + dy}") == "WALL":
                    continue
                step = cost + MOVE_COST.get(tile, 1) + (1 if diagonal and parity else 0)
                after = (nx, ny, (1 - parity) if diagonal else parity)
                if step <= speed and step < best.get(after, speed + 1):
                    best[after] = step
                    heapq.heappush(heap, (step, after))
    reach = {}
    for (x, y, parity), cost in best.items():
        known = reach.get((x, y))
        # cheapest wins; on a tie, the state whose next diagonal is cheap
        if known is None or (cost, parity) < known:
            reach[(x, y)] = (cost, parity)
    for cell in occupied - {origin}:
        reach.pop(cell, None)
    if with_parity:
        return reach
    return {cell: value[0] for cell, value in reach.items()}


def _wall_step(tiles, x, y, dx, dy):
    """True when stepping (dx, dy) from (x, y) hits a wall or squeezes
    diagonally between two walls."""
    if tiles.get(f"{x + dx},{y + dy}") == "WALL":
        return True
    return bool(dx and dy and tiles.get(f"{x + dx},{y}") == "WALL" and tiles.get(f"{x},{y + dy}") == "WALL")


def _line_clear(tiles, x0, y0, x1, y1):
    """No wall strictly between the two cells (sampled along the line)."""
    steps = 2 * max(abs(x1 - x0), abs(y1 - y0))
    for index in range(1, steps):
        t = index / steps
        cell = (int(round(x0 + (x1 - x0) * t)), int(round(y0 + (y1 - y0) * t)))
        if cell not in ((x0, y0), (x1, y1)) and tiles.get(f"{cell[0]},{cell[1]}") == "WALL":
            return False
    return True


def vision_cells(origin, cols, rows, tiles, radius=VISION_RADIUS):
    """What a player pin sees around itself: a circle of ``radius``, with
    line of sight (walls block the view; the wall itself is seen)."""
    tiles = tiles or {}
    ox, oy = int(origin[0]), int(origin[1])
    limit = radius * radius + radius
    return {
        (x, y)
        for x in range(max(0, ox - radius), min(cols, ox + radius + 1))
        for y in range(max(0, oy - radius), min(rows, oy + radius + 1))
        if (x - ox) ** 2 + (y - oy) ** 2 <= limit and _line_clear(tiles, ox, oy, x, y)
    }


def clean_condition_config(config):
    """A GM condition type: what it does each turn, how long it lasts and
    how to shake it off. Raises ValueError for a bad dice expression.

    efeito  DANO / CURA / NENHUM      fixo   flat amount (0..999)
    dados   dice like 1d4 ('' = none) modo   quantitativo / qualitativo
    turnos  turns it lasts (None = until saved or removed)
    save    None or {"dados": attribute (vigor...) or dice, "cd": target,
            "auto": roll at the end of each of its turns by itself}
    """
    config = config if isinstance(config, dict) else {}
    effect = str(config.get("efeito") or "NENHUM").strip().upper()
    if effect not in CONDITION_EFFECTS:
        raise ValueError("Effect must be DANO, CURA or NENHUM.")
    try:
        fixed = max(0, min(999, int(config.get("fixo") or 0)))
    except (TypeError, ValueError):
        raise ValueError("The fixed amount must be a whole number.")
    dice = str(config.get("dados") or "").strip().replace(" ", "")
    if dice:
        rolar_expr(dice, "quantitativo", random.Random(0))
    modo = config.get("modo") if config.get("modo") in MODES else "quantitativo"
    if effect != "NENHUM" and not fixed and not dice:
        effect = "NENHUM"
    if effect == "NENHUM":
        fixed, dice = 0, ""
    turns = config.get("turnos")
    try:
        turns = None if turns in (None, "", 0, "0") else max(1, min(99, int(turns)))
    except (TypeError, ValueError):
        raise ValueError("Duration must be a number of turns.")
    save = config.get("save")
    if isinstance(save, dict) and save:
        save_dice = str(save.get("dados") or "1d20").strip().replace(" ", "")
        if save_dice.lower() in ATTRIBUTES:
            save_dice = save_dice.lower()
        else:
            rolar_expr(save_dice, "quantitativo", random.Random(0))
        try:
            target = max(1, min(999, int(save.get("cd") or 10)))
        except (TypeError, ValueError):
            raise ValueError("The save target must be a number.")
        save = {"dados": save_dice, "cd": target, "auto": bool(save.get("auto"))}
    else:
        save = None
    return {
        "efeito": effect, "fixo": fixed, "dados": dice, "modo": modo, "turnos": turns,
        "save": save, "descricao": str(config.get("descricao") or "").strip()[:200],
    }


def condition_summary(config, rounds=None):
    """'1d4+2 dano/turno · 3 turno(s) · save VIGOR >= 12 (auto)'."""
    if not config:
        return f"{rounds} rodada(s)" if rounds else ""
    parts = []
    amount = "+".join(
        part for part in (config.get("dados") or "", str(config["fixo"]) if config.get("fixo") else "") if part
    )
    if config.get("efeito") == "DANO" and amount:
        parts.append(f"{amount} dano/turno")
    elif config.get("efeito") == "CURA" and amount:
        parts.append(f"{amount} cura/turno")
    if rounds:
        parts.append(f"{rounds} turno(s)")
    elif config.get("save"):
        parts.append("até passar no save")
    else:
        parts.append("até ser removida")
    save = config.get("save")
    if save:
        dice = ATTRIBUTE_LABELS.get(save["dados"], save["dados"])
        parts.append(f"save {dice} ≥ {save['cd']}" + (" (auto)" if save.get("auto") else ""))
    return " · ".join(parts)


# Stored battle data is read through these: a broken value (wrong shape, not
# JSON at all) becomes an empty one instead of locking everybody out of the
# battle screen.
def _stored(text, kind, default):
    """json.loads(text) when it is a ``kind`` (dict / list), else ``default``."""
    try:
        value = json.loads(text) if isinstance(text, str) and text.strip() else default
    except ValueError:
        return default
    return value if isinstance(value, kind) else default


def tiles_of(text):
    """{'x,y': 'WALL' | 'WATER' | ...} from a session's tiles_json."""
    tiles = {}
    for key, tile in _stored(text, dict, {}).items():
        parts = str(key).split(",")
        if len(parts) == 2 and all(part.strip().lstrip("-").isdigit() for part in parts) and isinstance(tile, str):
            tiles[f"{int(parts[0])},{int(parts[1])}"] = tile
    return tiles


def cells_of(text):
    """{(x, y)} from an effect's cells_json."""
    cells = set()
    for cell in _stored(text, list, []):
        if (isinstance(cell, (list, tuple)) and len(cell) == 2
                and all(isinstance(part, int) and not isinstance(part, bool) for part in cell)):
            cells.add((cell[0], cell[1]))
    return cells


def fog_of(session):
    """{'on': bool, 'revealed': set('x,y')} from a session row/state."""
    raw = session.get("fog") if isinstance(session.get("fog"), dict) else None
    if raw is None:
        raw = _stored(session.get("fog_json"), dict, {})
    revealed = raw.get("revealed")
    revealed = revealed if isinstance(revealed, (list, tuple, set)) else []
    return {"on": raw.get("on") is True or raw.get("on") == 1,
            "revealed": {str(cell) for cell in revealed if isinstance(cell, str)}}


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
    for entry in conditions if isinstance(conditions, (list, tuple)) else []:
        if isinstance(entry, str):
            entry = {"name": entry, "rounds": None}
        if not isinstance(entry, dict):
            continue    # a broken stored value must not crash the battle
        name = str(entry.get("name") or "").strip().upper()[:24] if isinstance(entry.get("name"), str) else ""
        if not name:
            continue
        rounds = entry.get("rounds")
        try:
            rounds = None if rounds in (None, "", 0, "0") or isinstance(rounds, bool) \
                else max(1, min(99, int(rounds)))
        except (TypeError, ValueError, OverflowError):
            rounds = None
        item = {"name": name, "rounds": rounds}
        if entry.get("custom"):
            try:
                item["custom"] = clean_condition_config(entry["custom"])
            except (ValueError, TypeError, AttributeError):
                pass
            try:
                if entry.get("save_round") is not None:
                    item["save_round"] = int(entry["save_round"])
            except (TypeError, ValueError, OverflowError):
                pass
        cleaned.append(item)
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
            data = ficha_data(sheet["data_json"])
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
        log = [str(line) for line in _stored(session["log_json"], list, [])] if session else []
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
        tiles = tiles_of(session["tiles_json"])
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
                key: value for key, value in tiles_of(session["tiles_json"]).items()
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
            # Zones / traps / barriers lose the cells that fell off the edge
            # (one left with none is gone).
            for effect in con.execute("SELECT id, cells_json FROM battle_effects WHERE session_id=?",
                                      (int(session_id),)).fetchall():
                cells = cells_of(effect["cells_json"])
                kept = sorted((x, y) for x, y in cells if 0 <= x < cols and 0 <= y < rows)
                if not kept:
                    con.execute("DELETE FROM battle_effects WHERE id=?", (int(effect["id"]),))
                elif len(kept) != len(cells):
                    con.execute("UPDATE battle_effects SET cells_json=? WHERE id=?",
                                (json.dumps([list(cell) for cell in kept]), int(effect["id"])))
            self._touch(con, session_id)

    def delete_session(self, session_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._session(con, session_id)
            # Unanswered damage requests would stay in the GM's queue forever.
            BattleService._expire_requests(con, session_id)
            for table in ("battle_effects", "battle_pins", "battle_backgrounds", "battle_events"):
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
            tiles = tiles_of(session["tiles_json"])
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
                pin["conditions"] = clean_conditions(_stored(pin.pop("conditions_json", None), list, []))
                for entry in pin["conditions"]:
                    entry["summary"] = condition_summary(entry.get("custom"), entry.get("rounds"))
                pin["awaiting_roll"] = (
                    session["status"] == "BATTLE" and pin["initiative"] is None and not pin["hidden"]
                )
                if data is not None:
                    pin["sheet_name"] = sheets[pin["sheet_id"]]["name"]
                    if admin or pin["own"]:
                        pin["fv"], pin["max_fv"] = data["forca_vontade_atual"], data["forca_vontade"]
                        pin["attributes"] = dict(data["atributos"])
                        pin["custom_dice"] = sorted(data["dados"]["custom"])
                        pin["fv_costs"] = {
                            name: spec["custo_fv"] for name, spec in data["dados"]["custom"].items()
                            if isinstance(spec, dict) and spec.get("custo_fv")
                        }
                        pin["attacks"] = {
                            name: attack for name, spec in data["dados"]["custom"].items()
                            if (attack := clean_attack(spec.get("ataque") if isinstance(spec, dict) else None))
                        }
                pin["move_speed"] = movement_of(data) if data is not None else self._speed(con, pin)
                pin["move_left"] = (
                    self._move_budget(con, session, pin)
                    if session["status"] == "BATTLE" and session.get("turn_pin_id") == pin["id"] else None
                )
                pin["move_diag"] = int(pin.get("move_diag") or 0) if pin["move_left"] is not None else 0
                if not admin:
                    if pin["hidden"] or hidden_by_fog(fog, pin):
                        continue
                    pin.pop("preset_initiative", None)
                    if pin["kind"] == "ENEMY":
                        pin.pop("hp", None)
                        pin.pop("max_hp", None)
                pins.append(pin)
            order = [pin["id"] for pin in initiative_order(pins)]
            session["tiles"] = tiles_of(session.pop("tiles_json"))
            session.pop("fog_json", None)
            session["fog"] = {"on": fog["on"], "revealed": sorted(fog["revealed"])}
            if fog["on"] and not admin:
                # Players don't get the layout of rooms they haven't seen.
                session["tiles"] = {k: v for k, v in session["tiles"].items() if k in fog["revealed"]}
            session["log"] = [str(line) for line in _stored(session.pop("log_json"), list, [])]
            session["effects"] = self._visible_effects(con, session, rows, admin, fog)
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
            own_ids = {pin["id"] for pin in pins if pin.get("own")}
            requests = [
                self._pack_request(row) for row in con.execute(
                    "SELECT * FROM battle_damage_requests WHERE session_id=? AND status='PENDING' ORDER BY id",
                    (int(session_id),),
                ).fetchall()
                if admin or int(row["pin_id"]) in own_ids
            ]
            names = {int(row["id"]): row["name"] for row in rows}
            for request in requests:
                request["pin_name"] = names.get(request["pin_id"], "?")
                request["target_name"] = names.get(request["target_pin_id"], "?")
            return {
                "session": session, "pins": pins, "order": order, "admin": admin,
                "operation": operation,
                "active_operation_id": self._active_operation_id(con),
                "requests": requests,
                "condition_types": self._condition_types(con) if admin else [],
            }

    def _visible_effects(self, con, session, rows, admin, fog):
        """Lasting effects on the map. Players don't see enemy traps, hidden
        owners' effects or tiles still in the fog."""
        owners = {int(row["id"]): row for row in rows}
        round_now = int(session.get("battle_round") or 0)
        effects = []
        for effect in self._effects(con, session["id"]):
            owner = owners.get(int(effect["owner_pin_id"]))
            if owner is None:
                continue
            cells = effect["cells"]
            if not admin:
                if owner["hidden"] or (effect["kind"] == "ARMADILHA" and owner["kind"] == "ENEMY"):
                    continue
                if fog["on"]:
                    cells = {cell for cell in cells if not fogged(fog, *cell)}
                if not cells:
                    continue
            effects.append({
                "id": int(effect["id"]), "name": effect["name"], "kind": effect["kind"],
                "cells": sorted([int(x), int(y)] for x, y in cells), "owner_pin_id": int(owner["id"]),
                "owner_name": owner["name"], "rounds_left": max(0, int(effect["expires_round"]) - round_now),
                "expr": effect["expr"] if admin or bool(owner.get("own")) else "",
            })
        return effects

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
                data = ficha_data(sheet["data_json"])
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
            if kind == "PLAYER" and not hidden:
                self._reveal_around_players(con, session_id)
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
            if tiles_of(session["tiles_json"]).get(f"{x},{y}") == "WALL":
                raise ValueError("That cell is a wall.")
            if (x, y) in self._barrier_cells(con, session["id"]):
                raise ValueError("A barrier is in that cell.")
            fighting = session["status"] == "BATTLE" and int(session["battle_round"] or 0) > 0
            own_turn = fighting and session.get("turn_pin_id") == pin["id"]
            if fighting and not is_admin_role(viewer["role"]):
                hp, max_hp, _data = self._live_hp(con, pin)
                if pin_state(hp, max_hp) == "DEFEATED":
                    raise PermissionError(f"{pin['name']} is down (VIDA 0) and can't move.")
            cost = None
            if fighting and not is_admin_role(viewer["role"]):
                # In the fight players move on their own turn, block by block
                # out of the turn's budget.
                if not own_turn:
                    # Out of turn: the move is a request the GM ACCEPTs or DENYs.
                    return self._request_move(con, session, pin, viewer, x, y)
                left = self._move_budget(con, session, pin)
                cost = self._reach(con, session, pin).get((x, y))
                if cost is None:
                    raise ValueError(
                        f"Too far: {pin['name']} has {left} of {self._speed(con, pin)} blocks left "
                        "this turn (water costs 2, every 2nd diagonal costs 2)."
                    )
            elif own_turn:
                # The GM moving the pin whose turn it is spends its blocks too
                # (anything farther is a free GM move).
                cost = self._reach(con, session, pin).get((x, y))
            if cost is not None and (x, y) != (int(pin["grid_x"]), int(pin["grid_y"])):
                cost, parity = cost
                con.execute(
                    "UPDATE battle_pins SET move_left=?, move_diag=? WHERE id=?",
                    (max(0, self._move_budget(con, session, pin) - int(cost)), int(parity), int(pin_id)),
                )
            con.execute(
                "UPDATE battle_pins SET grid_x=?, grid_y=?, updated_at=? WHERE id=?",
                (x, y, _now(), int(pin_id)),
            )
            if pin["kind"] == "PLAYER":
                self._reveal_around_players(con, pin["session_id"])
            events = []
            if fighting and (x, y) != (int(pin["grid_x"]), int(pin["grid_y"])):
                self._spring_traps(con, session["id"], self._pin(con, pin_id), events)
            self._touch(con, pin["session_id"], events)
            return {"pending": False}

    # ------------------------------------------------ out-of-turn requests
    @staticmethod
    def _out_of_turn(session, pin):
        """In the fight (round 1+), a pin acts only on its own turn."""
        fighting = session["status"] == "BATTLE" and int(session["battle_round"] or 0) > 0
        return fighting and session.get("turn_pin_id") != pin["id"]

    def _insert_request(self, con, session_id, pin, target_id, actor_id, kind, label, expr, modo, details, total,
                        payload):
        cursor = con.execute(
            """INSERT INTO battle_damage_requests(session_id,pin_id,target_pin_id,actor_id,label,expr,modo,
                   details_json,total,status,created_at,kind,payload_json)
               VALUES(?,?,?,?,?,?,?,?,?,'PENDING',?,?,?) RETURNING id""",
            (int(session_id), int(pin["id"]), int(target_id), int(actor_id), label, expr, modo,
             json.dumps([str(d) for d in details], ensure_ascii=False), int(total), _now(), kind,
             json.dumps(payload, ensure_ascii=False)),
        )
        return int(cursor.fetchone()[0])

    def _request_move(self, con, session, pin, viewer, x, y):
        """A player's move outside its turn: one MOVE request per pin (a new
        one replaces the old)."""
        con.execute(
            "UPDATE battle_damage_requests SET status='EXPIRED', resolved_at=? "
            "WHERE pin_id=? AND kind='MOVE' AND status='PENDING'", (_now(), int(pin["id"])),
        )
        request_id = self._insert_request(con, session["id"], pin, pin["id"], viewer["id"], "MOVE",
                                          f"MOVE to {x},{y}", "", "quantitativo", [], 0, {"x": x, "y": y})
        events = [] if pin["hidden"] else [f"{pin['name']} asks to move out of turn (waiting for the GM)"]
        self._touch(con, session["id"], events)
        return {"pending": True, "request_id": request_id}

    def _request_action(self, con, session, pin, viewer, data, key, attack, aim, target_pin_id):
        """A custom die used outside the pin's turn: rolled now so the GM sees
        it, but nothing happens (no FV, no damage, no zone) until the GM
        ACCEPTs it."""
        label, expr, modo = dice_for(data, key)
        payload = {"key": key, "targets": [], "cells": []}
        if attack:
            board = self._board(con, session, False)
            shot = resolve((int(pin["grid_x"]), int(pin["grid_y"])), attack, aim, board, caster=pin)
            if not shot["ok"]:
                raise ValueError(shot["error"])
            targets = shot["hits"] if deals_damage_now(attack) else []
            lasting = effect_cells(shot, board)
            if not targets and not lasting:
                raise ValueError("Nobody is hit there.")
            payload["cells"] = sorted(list(cell) for cell in lasting)
            payload["aim"] = list(aim)
        else:
            if target_pin_id is None:
                raise ValueError("Pick a target.")
            target = self._pin(con, target_pin_id)
            if target["session_id"] != pin["session_id"]:
                raise ValueError("That target is not on this map.")
            if target["id"] == pin["id"]:
                raise ValueError("Pick someone else as the target.")
            if target["hidden"] or hidden_by_fog(fog_of(session), target):
                raise ValueError("You can't see that target.")
            targets = [target]
        spec = data["dados"]["custom"].get(key)
        cost_text = clean_fv_cost(spec.get("custo_fv")) if isinstance(spec, dict) else ""
        if cost_text and int(data["forca_vontade_atual"]) < fv_cost_range(cost_text)[0]:
            raise ValueError(f"Not enough FV for {key}: it costs {cost_text} and {pin['name']} has "
                             f"{int(data['forca_vontade_atual'])}.")
        payload["targets"] = [int(target["id"]) for target in targets]
        names = [target["name"] for target in targets]
        details, total = rolar_expr(expr, modo, self.rng) if targets else ([], 0)
        request_id = self._insert_request(con, session["id"], pin, targets[0]["id"] if targets else pin["id"],
                                          viewer["id"], "ACTION", label, expr, modo, details, total, payload)
        what = f"{label} on {', '.join(names)}: {total}" if names else f"to place {label}"
        if not pin["hidden"]:
            self._touch(con, session["id"], [f"{pin['name']} tries {what} out of turn (waiting for the GM)"])
        else:
            self._touch(con, session["id"])
        text = roll_text(pin["name"], label, expr, modo, details, total) if targets else f"{pin['name']}: {label}"
        return {"label": label, "expr": expr, "modo": modo, "details": details, "total": total,
                "target": ", ".join(names), "targets": names, "text": text, "fv_cost": 0, "area": bool(attack),
                "pending": True, "out_of_turn": True, "request_id": request_id, "request_ids": [request_id],
                "state": None, "states": {}, "effect": None, "placed": False}

    def _accept_move(self, con, session, request, pin, events):
        x, y = int(request["payload"]["x"]), int(request["payload"]["y"])
        # The map may have been resized since the request was sent.
        if not (0 <= x < int(session["grid_cols"]) and 0 <= y < int(session["grid_rows"])):
            raise ValueError("That cell is outside the map now: deny the move.")
        if tiles_of(session["tiles_json"]).get(f"{x},{y}") == "WALL":
            raise ValueError("That cell is a wall now: deny the move.")
        if (x, y) in self._barrier_cells(con, session["id"]):
            raise ValueError("A barrier is in that cell now: deny the move.")
        con.execute("UPDATE battle_pins SET grid_x=?, grid_y=?, updated_at=? WHERE id=?",
                    (x, y, _now(), int(pin["id"])))
        if pin["kind"] == "PLAYER":
            self._reveal_around_players(con, session["id"])
        events.append(f"GM let {pin['name']} move out of turn")
        if (x, y) != (int(pin["grid_x"]), int(pin["grid_y"])):
            self._spring_traps(con, session["id"], self._pin(con, pin["id"]), events)
        return None

    def _accept_action(self, con, session, request, pin, amount, events):
        sheet = self._sheet(con, pin.get("sheet_id"))
        if not sheet:
            raise ValueError(f"{pin['name']} has no ficha any more: deny it.")
        data = ficha_data(sheet["data_json"])
        key = str(request["payload"].get("key"))
        if key not in data["dados"]["custom"]:
            raise ValueError(f"{key} is no longer on {pin['name']}'s ficha: deny it.")
        spec = data["dados"]["custom"][key]
        attack = clean_attack(spec.get("ataque") if isinstance(spec, dict) else None)
        fv_cost, _details = self._pay_fv(con, pin, sheet, data, key)
        label = request["label"]
        events.append(f"GM allowed {pin['name']}'s {label} out of turn" + (f" // -{fv_cost} FV" if fv_cost else ""))
        cols, rows = int(session["grid_cols"]), int(session["grid_rows"])
        cells = {(cell[0], cell[1]) for cell in cells_of(json.dumps(request["payload"].get("cells") or []))
                 if 0 <= cell[0] < cols and 0 <= cell[1] < rows}   # (the map may have shrunk)
        if cells and attack:
            viewer = {"id": request["actor_id"]}
            self._place_effect(con, session, pin, viewer, False, label, request["expr"], request["modo"], attack,
                               cells, events)
        state = None
        for target_id in request["payload"].get("targets") or []:
            row = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(target_id),)).fetchone()
            if row is None:
                continue
            state = self._hit(con, session["id"], pin, dict(row), label, request["expr"], request["modo"],
                              request["details"], amount, events)
        return state

    def _write_sheet_vida(self, con, sheet_id, vida_atual):
        sheet = self._sheet(con, sheet_id)
        if not sheet:
            return
        data = ficha_data(sheet["data_json"])
        data["vida_atual"] = max(0, int(vida_atual))  # may go over VIDA (sobrevida)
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
            newly_linked = sheet_id is not None and sheet_id != (int(pin["sheet_id"]) if pin.get("sheet_id") else None)
            if sheet_id and not (newly_linked and "hp" not in changes):
                # (A pin just linked to a ficha takes the ficha's VIDA; the
                # pin's old HP must not overwrite the player's ficha.)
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
            old = {entry["name"] for entry in clean_conditions(_stored(pin.get("conditions_json"), list, []))}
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
        """Preset or GM-made condition (by name). A GM-made one carries a copy
        of its rules (damage per turn, save...) so later edits don't change
        conditions already on the board."""
        name = str(name).strip().upper()
        with self.db.connect() as con:
            pin = self._pin(con, pin_id)
            row = con.execute("SELECT config_json FROM battle_condition_types WHERE name=?", (name,)).fetchone()
        entry = {"name": name, "rounds": rounds}
        if row:
            try:
                config = _stored(row["config_json"], dict, None)
                if config is None:
                    raise ValueError
                entry["custom"] = clean_condition_config(config)
            except (TypeError, ValueError, AttributeError):
                raise ValueError(f"The rules of {name} can't be read. Save it again in CONDITIONS.") from None
        current = [item for item in clean_conditions(_stored(pin.get("conditions_json"), list, []))
                   if item["name"] != name]
        self.set_conditions(pin_id, current + [entry], actor_id)

    def remove_condition(self, pin_id, name, actor_id):
        with self.db.connect() as con:
            pin = self._pin(con, pin_id)
        current = [entry for entry in clean_conditions(_stored(pin.get("conditions_json"), list, []))
                   if entry["name"] != str(name).strip().upper()]
        self.set_conditions(pin_id, current, actor_id)

    def delete_pin(self, pin_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._pin(con, pin_id)
            con.execute("DELETE FROM battle_pins WHERE id=?", (int(pin_id),))
            con.execute("DELETE FROM battle_effects WHERE owner_pin_id=?", (int(pin_id),))
            con.execute(
                "UPDATE battle_damage_requests SET status='EXPIRED', resolved_at=? "
                "WHERE status='PENDING' AND (pin_id=? OR target_pin_id=?)", (_now(), int(pin_id), int(pin_id)),
            )
            session = self._session(con, pin["session_id"])
            if session.get("turn_pin_id") == pin["id"]:
                con.execute(
                    "UPDATE battle_sessions SET turn_pin_id=NULL WHERE id=?", (pin["session_id"],)
                )
            self._maybe_begin(con, pin["session_id"])
            self._touch(con, pin["session_id"], [] if pin["hidden"] else [f"{pin['name']} removed"])

    # ----------------------------------------------------------- movement
    def _speed(self, con, pin, data=None):
        """Blocks per turn: the ficha's ``movimento`` when the pin has one,
        else the pin's own MOVE PER TURN."""
        if data is None and pin.get("sheet_id"):
            sheet = self._sheet(con, pin["sheet_id"])
            data = ficha_data(sheet["data_json"]) if sheet else None
        if data is not None:
            return movement_of(data)
        value = pin.get("move_speed")
        return max(0, min(MAX_MOVEMENT, int(DEFAULT_SPEED if value is None else value)))

    def _mark_turn_origin(self, con, pin_id):
        """A pin's turn starts: remember where (dashed square on the map) and
        refill its movement budget."""
        if pin_id is None:
            return
        row = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(pin_id),)).fetchone()
        if row:
            pin = dict(row)
            con.execute(
                "UPDATE battle_pins SET turn_origin=?, move_left=?, move_diag=0 WHERE id=?",
                (f"{int(pin['grid_x'])},{int(pin['grid_y'])}", self._speed(con, pin), int(pin_id)),
            )

    def _move_budget(self, con, session, pin):
        """Blocks the pin may still walk now: what's left of this turn's
        budget on its turn, else its full speed."""
        speed = self._speed(con, pin)
        if session.get("turn_pin_id") == pin["id"] and pin.get("move_left") is not None:
            return max(0, min(speed, int(pin["move_left"])))
        return speed

    def _reach(self, con, session, pin):
        """{cell: (cost, diagonal parity after)} the pin can walk to now."""
        pins = []
        for other in self._pins(con, session["id"]):
            hp, max_hp, _data = self._live_hp(con, other)
            pins.append({**other, "state": pin_state(hp, max_hp)})
        blockers, occupied = movement_blockers(pins, pin)
        on_turn = session.get("turn_pin_id") == pin["id"]
        return reachable_cells(
            (int(pin["grid_x"]), int(pin["grid_y"])), self._move_budget(con, session, pin),
            int(session["grid_cols"]), int(session["grid_rows"]),
            self._tiles(con, session), blockers, occupied,
            diagonal_parity=int(pin.get("move_diag") or 0) if on_turn else 0, with_parity=True,
        )

    def set_move_speed(self, pin_id, speed, actor_id):
        """GM: blocks per turn. A ficha pin stores it in the ficha
        (``movimento``), so it follows the character to every battle."""
        speed = max(0, min(MAX_MOVEMENT, int(speed)))
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._pin(con, pin_id)
            sheet = self._sheet(con, pin.get("sheet_id"))
            if sheet:
                data = ficha_data(sheet["data_json"])
                if data["movimento"] != speed:
                    data["movimento"] = speed
                    con.execute(
                        "UPDATE character_sheets SET data_json=?, version=version+1, updated_at=?, updated_by=? "
                        "WHERE id=?",
                        (json.dumps(data, ensure_ascii=False), _now(), "APP:BATTLE", int(sheet["id"])),
                    )
            con.execute("UPDATE battle_pins SET move_speed=? WHERE id=?", (speed, int(pin_id)))
            if pin.get("move_left") is not None:
                con.execute("UPDATE battle_pins SET move_left=? WHERE id=? AND move_left>?",
                            (speed, int(pin_id), speed))
            self._touch(con, pin["session_id"])

    # ------------------------------------------------------ vida / damage
    def _set_hp(self, con, pin, value):
        """Write a pin's HP (into its ficha's VIDA when linked). Returns
        (state_before, state_after, hp, max_hp)."""
        hp, max_hp, data = self._live_hp(con, pin)
        before = pin_state(hp, max_hp)
        value = max(0, int(value))  # healing may go over the max (sobrevida)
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
                data = ficha_data(self._sheet(con, pin["sheet_id"])["data_json"])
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

    def damage_roll(self, pin_id, key, target_pin_id, actor_id, aim=None):
        """Roll one of the pin's CUSTOM dice (a weapon, a power) and take the
        total off the target's VIDA. Attribute rolls are checks, not damage.
        A die with an attack (``ataque``) is aimed at the cell ``aim`` (or at
        ``target_pin_id``'s cell) and resolved by the targeting engine: its
        one roll hits every pin the shot hits."""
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
            data = ficha_data(sheet["data_json"])
            if str(key) not in data["dados"]["custom"]:
                raise ValueError("Damage comes from custom dice (weapons, powers), not attributes.")
            if not admin and int(data["vida_atual"]) <= 0 and session["status"] == "BATTLE":
                raise PermissionError(f"{pin['name']} is down (VIDA 0) and can't attack.")
            spec = data["dados"]["custom"][str(key)]
            attack = clean_attack(spec.get("ataque") if isinstance(spec, dict) else None)
            if attack and aim is None and target_pin_id is not None:
                # Picked from a list instead of the map: aim at that pin.
                picked = self._pin(con, target_pin_id)
                if picked["session_id"] != pin["session_id"]:
                    raise ValueError("That target is not on this map.")
                aim = (int(picked["grid_x"]), int(picked["grid_y"]))
            if not admin and self._out_of_turn(session, pin):
                # Not your turn: you can try it, the GM decides.
                return self._request_action(con, session, pin, viewer, data, str(key), attack, aim, target_pin_id)
            if attack:
                return self._ability_damage(con, session, pin, viewer, admin, data, str(key), attack, aim, sheet)
            if target_pin_id is None:
                raise ValueError("Pick a target.")
            target = self._pin(con, target_pin_id)
            if target["session_id"] != pin["session_id"]:
                raise ValueError("That target is not on this map.")
            if target["id"] == pin["id"]:
                raise ValueError("Pick someone else as the target.")
            if not admin and (target["hidden"] or hidden_by_fog(fog_of(session), target)):
                raise ValueError("You can't see that target.")
            fv_cost, _fv_details = self._pay_fv(con, pin, sheet, data, key)
            label, expr, modo = dice_for(data, key)
            details, total = rolar_expr(expr, modo, self.rng)
            text = roll_text(pin["name"], label, expr, modo, details, total)
            if fv_cost:
                text += f" (−{fv_cost} FV)"
            result = {"label": label, "expr": expr, "modo": modo, "details": details, "total": total,
                      "target": target["name"], "text": text, "fv_cost": fv_cost}
            if not admin:
                # Players' damage waits for the GM: ACCEPT / DENY in the GM app.
                cursor = con.execute(
                    """INSERT INTO battle_damage_requests(session_id,pin_id,target_pin_id,actor_id,label,expr,modo,
                           details_json,total,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,'PENDING',?) RETURNING id""",
                    (int(session["id"]), int(pin["id"]), int(target["id"]), int(viewer["id"]), label, expr, modo,
                     json.dumps([str(d) for d in details], ensure_ascii=False), int(total), _now()),
                )
                request_id = int(cursor.fetchone()[0])
                events = [] if pin["hidden"] else [
                    f"{pin['name']} attacks {target['name']} with {label}: {total} (waiting for the GM)"
                    + (f" // -{fv_cost} FV" if fv_cost else "")
                ]
                self._touch(con, session["id"], events)
                return {**result, "pending": True, "request_id": request_id, "state": None}
            hp, _max_hp, _target_data = self._live_hp(con, target)
            before, after, _hp, _max = self._set_hp(con, target, hp - int(total))
            events = [] if pin["hidden"] else [
                f"{pin['name']} hit {target['name']} with {label}: {total} damage"
                + (f" // -{fv_cost} FV" if fv_cost else "")
            ]
            self._state_events(con, target, before, after, events)
            if not pin["hidden"]:
                self._event(con, session["id"], "DAMAGE", name=pin["name"], target=target["name"],
                            label=label, expr=expr, modo=modo, details=[str(d) for d in details],
                            total=total, state=after)
            self._touch(con, session["id"], events)
            return {**result, "state": after, "pending": False}

    # ------------------------------------------------- targeting engine
    def _effects(self, con, session_id):
        effects = []
        for row in con.execute("SELECT * FROM battle_effects WHERE session_id=? ORDER BY id",
                               (int(session_id),)).fetchall():
            effect = dict(row)
            effect["cells"] = cells_of(effect.pop("cells_json"))
            if effect["kind"] not in ("ZONA", "ARMADILHA", "BARREIRA") or not effect["cells"]:
                continue   # unreadable: as if it wasn't there
            if effect.get("afeta") not in ("TODOS", "INIMIGOS", "ALIADOS"):
                effect["afeta"] = "TODOS"
            effects.append(effect)
        return effects

    def _barrier_cells(self, con, session_id):
        cells = set()
        for effect in self._effects(con, session_id):
            if effect["kind"] == "BARREIRA":
                cells |= effect["cells"]
        return cells

    def _tiles(self, con, session):
        """The map's tiles with live barriers as walls."""
        tiles = dict(tiles_of(session["tiles_json"]))
        for x, y in self._barrier_cells(con, session["id"]):
            tiles[f"{x},{y}"] = "WALL"
        return tiles

    def _board(self, con, session, admin):
        """targeting.Board: walls + barriers and the pins that can be hit
        (never hidden ones; players can't hit what the fog hides)."""
        fog = fog_of(session)
        pins = []
        for other in self._pins(con, session["id"]):
            if other["hidden"] or (not admin and hidden_by_fog(fog, other)):
                continue
            hp, max_hp, _data = self._live_hp(con, other)
            pins.append({**other, "state": pin_state(hp, max_hp)})
        return Board(int(session["grid_cols"]), int(session["grid_rows"]),
                     tiles_of(session["tiles_json"]), pins, self._barrier_cells(con, session["id"]))

    def _ability_damage(self, con, session, pin, viewer, admin, data, key, attack, aim, sheet):
        board = self._board(con, session, admin)
        shot = resolve((int(pin["grid_x"]), int(pin["grid_y"])), attack, aim, board,
                       caster=pin, ignore_range=admin)
        if not shot["ok"]:
            raise ValueError(shot["error"])
        targets = shot["hits"] if deals_damage_now(attack) else []
        lasting = effect_cells(shot, board)
        if not targets and not lasting:
            raise ValueError("Nobody is hit there.")
        fv_cost, _fv_details = self._pay_fv(con, pin, sheet, data, key)
        label, expr, modo = dice_for(data, key)
        events = []
        effect = None
        if lasting:
            effect = self._place_effect(con, session, pin, viewer, admin, label, expr, modo, attack, lasting, events)
        base = {"label": label, "expr": expr, "modo": modo, "fv_cost": fv_cost, "area": True,
                "kind": attack["tipo"], "effect": effect,
                "path": [list(cell) for cell in shot["path"]],
                "cells": sorted(list(cell) for cell in shot["area"])}
        if not targets:
            text = f"{pin['name']} places {label}" + (f" (−{fv_cost} FV)" if fv_cost else "")
            self._touch(con, session["id"], events)
            return {**base, "details": [], "total": 0, "target": "", "targets": [], "text": text,
                    "pending": False, "placed": True, "state": None, "states": {}}
        details, total = rolar_expr(expr, modo, self.rng)
        names = [target["name"] for target in targets]
        text = roll_text(pin["name"], label, expr, modo, details, total)
        if fv_cost:
            text += f" (−{fv_cost} FV)"
        result = {**base, "details": details, "total": total, "target": ", ".join(names), "targets": names,
                  "text": text}
        how = {"PROJETIL": "projectile", "LINHA": "beam", "CONE": "cone", "AREA": "area",
               "CORRENTE": "chain", "COLOCACAO": "placement"}[attack["tipo"]]
        cost = f" // -{fv_cost} FV" if fv_cost else ""
        if not admin:
            ids = [self._request_damage(con, session["id"], pin, target, viewer["id"], label, expr, modo,
                                        details, total) for target in targets]
            if not pin["hidden"]:
                events.append(f"{pin['name']} uses {label} ({how}) on {', '.join(names)}: {total} "
                              f"(waiting for the GM){cost}")
            self._touch(con, session["id"], events)
            return {**result, "pending": True, "request_ids": ids, "request_id": ids[0], "state": None}
        states = {}
        if not pin["hidden"]:
            events.append(f"{pin['name']} uses {label} ({how}): {total} damage to {', '.join(names)}{cost}")
        for target in targets:
            states[target["name"]] = self._hit(con, session["id"], pin, target, label, expr, modo, details,
                                               total, events)
        self._touch(con, session["id"], events)
        values = list(states.values())
        if len(values) == 1:
            state = values[0]
        else:
            state = "DEFEATED" if values and all(value == "DEFEATED" for value in values) else None
        return {**result, "pending": False, "states": states, "state": state}

    def _request_damage(self, con, session_id, pin, target, actor_id, label, expr, modo, details, total):
        """A player's damage: a PENDING request the GM ACCEPTs or DENYs."""
        cursor = con.execute(
            """INSERT INTO battle_damage_requests(session_id,pin_id,target_pin_id,actor_id,label,expr,modo,
                   details_json,total,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,'PENDING',?) RETURNING id""",
            (int(session_id), int(pin["id"]), int(target["id"]), int(actor_id), label, expr, modo,
             json.dumps([str(d) for d in details], ensure_ascii=False), int(total), _now()),
        )
        return int(cursor.fetchone()[0])

    def _hit(self, con, session_id, pin, target, label, expr, modo, details, total, events):
        """Take ``total`` off ``target`` now (the GM's own damage)."""
        target = self._pin(con, target["id"])
        hp, _max_hp, _target_data = self._live_hp(con, target)
        before, after, _hp, _max = self._set_hp(con, target, hp - int(total))
        self._state_events(con, target, before, after, events)
        if not pin["hidden"]:
            self._event(con, session_id, "DAMAGE", name=pin["name"], target=target["name"], label=label,
                        expr=expr, modo=modo, details=[str(d) for d in details], total=total, state=after)
        return after

    def _place_effect(self, con, session, pin, viewer, admin, label, expr, modo, ability, cells, events):
        round_now = int(session.get("battle_round") or 0)
        rounds = int(ability["duracao"])
        cursor = con.execute(
            """INSERT INTO battle_effects(session_id,owner_pin_id,actor_id,needs_gm,name,kind,cells_json,expr,
                   modo,afeta,created_round,expires_round,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
            (int(session["id"]), int(pin["id"]), int(viewer["id"]), 0 if admin else 1, label, ability["efeito"],
             json.dumps(sorted(list(cell) for cell in cells)), expr, modo, ability["afeta"], round_now,
             round_now + rounds, _now()),
        )
        effect_id = int(cursor.fetchone()[0])
        word = {"ZONA": "zone", "ARMADILHA": "trap", "BARREIRA": "barrier"}[ability["efeito"]]
        secret = ability["efeito"] == "ARMADILHA" and pin["kind"] == "ENEMY"
        if not pin["hidden"] and not secret:
            events.append(f"{pin['name']} places {label} ({word}, {len(cells)} tile(s), {rounds} round(s))")
        return {"id": effect_id, "kind": ability["efeito"], "rounds": rounds, "cells": len(cells)}

    def _effect_owner(self, con, effect, target):
        """The effect's owner pin when ``target`` (a pin row) is caught by
        it, else None."""
        try:
            owner = self._pin(con, effect["owner_pin_id"])
        except ValueError:
            return None
        hp, max_hp, _data = self._live_hp(con, target)
        victim = {**target, "state": pin_state(hp, max_hp)}
        if target["hidden"] or not affectable({"afeta": effect["afeta"]}, owner, victim):
            return None
        return owner

    def _spring(self, con, session_id, effect, owner, target, events, verb):
        try:
            details, total = rolar_expr(effect["expr"], effect["modo"], self.rng)
        except ValueError:
            # Unreadable dice must not block NEXT TURN / movement for good.
            con.execute("DELETE FROM battle_effects WHERE id=?", (int(effect["id"]),))
            events.append(f"{effect['name']} fades (its dice can't be read)")
            return
        if effect["needs_gm"]:
            self._request_damage(con, session_id, owner, target, effect["actor_id"] or 0, effect["name"],
                                 effect["expr"], effect["modo"], details, total)
            events.append(f"{target['name']} {verb} {owner['name']}'s {effect['name']}: {total} "
                          "(waiting for the GM)")
            return
        events.append(f"{target['name']} {verb} {owner['name']}'s {effect['name']}: {total} damage")
        self._hit(con, session_id, owner, target, effect["name"], effect["expr"], effect["modo"], details,
                  total, events)

    def _effects_on_turn_start(self, con, session_id, pin, events):
        """Lasting effects: they end on their owner's turn once their rounds
        are up, and a ZONA hits the pin that starts its turn inside."""
        session = self._session(con, session_id)
        round_now = int(session.get("battle_round") or 0)
        here = (int(pin["grid_x"]), int(pin["grid_y"]))
        for effect in self._effects(con, session_id):
            owner_gone = not con.execute("SELECT id FROM battle_pins WHERE id=?",
                                         (int(effect["owner_pin_id"]),)).fetchone()
            expires = int(effect["expires_round"])
            if owner_gone or expires < round_now or (
                    expires <= round_now and int(effect["owner_pin_id"]) == int(pin["id"])):
                con.execute("DELETE FROM battle_effects WHERE id=?", (int(effect["id"]),))
                if not owner_gone:
                    events.append(f"{effect['name']} fades")
                continue
            if effect["kind"] == "ZONA" and here in effect["cells"]:
                owner = self._effect_owner(con, effect, pin)
                if owner is not None:
                    self._spring(con, session_id, effect, owner, pin, events, "is caught in")

    def _spring_traps(self, con, session_id, pin, events):
        """A pin stopped on a trap: it springs (once) and is gone."""
        here = (int(pin["grid_x"]), int(pin["grid_y"]))
        for effect in self._effects(con, session_id):
            if effect["kind"] != "ARMADILHA" or here not in effect["cells"]:
                continue
            owner = self._effect_owner(con, effect, pin)
            if owner is None:
                continue
            con.execute("DELETE FROM battle_effects WHERE id=?", (int(effect["id"]),))
            self._spring(con, session_id, effect, owner, pin, events, "springs")

    @staticmethod
    def _pack_request(row):
        request = dict(row)
        request["details"] = [str(item) for item in _stored(request.pop("details_json"), list, [])]
        request["payload"] = _stored(request.pop("payload_json", None), dict, {})
        request["kind"] = request.get("kind") if request.get("kind") in ("DAMAGE", "MOVE", "ACTION") else "DAMAGE"
        for key in ("id", "session_id", "pin_id", "target_pin_id", "actor_id", "total"):
            request[key] = int(request[key])
        return request

    def resolve_damage_request(self, request_id, accept, actor_id, amount=None):
        """GM: ACCEPT (optionally with another amount) or DENY a player's
        damage roll. Returns the target's state after it (None if denied)."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            # Held until answered: two GM screens accepting at once must not
            # apply the same damage / move twice.
            lock = " FOR UPDATE" if getattr(self.db, "is_postgres", False) else ""
            row = con.execute("SELECT * FROM battle_damage_requests WHERE id=?" + lock,
                              (int(request_id),)).fetchone()
            if not row:
                raise ValueError("That damage request no longer exists.")
            request = self._pack_request(row)
            if request["status"] != "PENDING":
                raise ValueError("That damage request was already answered.")
            session = self._session(con, request["session_id"])
            pin = con.execute("SELECT * FROM battle_pins WHERE id=?", (request["pin_id"],)).fetchone()
            target = con.execute("SELECT * FROM battle_pins WHERE id=?", (request["target_pin_id"],)).fetchone()
            name = pin["name"] if pin else "?"
            if request["kind"] in ("MOVE", "ACTION"):
                # A player's out-of-turn move / action.
                if not accept or pin is None:
                    con.execute(
                        "UPDATE battle_damage_requests SET status='DENIED', resolved_at=?, resolved_by=? WHERE id=?",
                        (_now(), int(actor_id), int(request_id)),
                    )
                    self._touch(con, session["id"], [f"GM denied {name}'s {request['label']} (out of turn)"])
                    return None
                amount = request["total"] if amount is None else max(0, int(amount))
                events = []
                if request["kind"] == "MOVE":
                    state = self._accept_move(con, session, request, dict(pin), events)
                else:
                    state = self._accept_action(con, session, request, dict(pin), amount, events)
                con.execute(
                    "UPDATE battle_damage_requests SET status='ACCEPTED', applied=?, resolved_at=?, resolved_by=? "
                    "WHERE id=?", (amount, _now(), int(actor_id), int(request_id)),
                )
                self._touch(con, session["id"], events)
                return state
            if not accept or target is None:
                con.execute(
                    "UPDATE battle_damage_requests SET status='DENIED', resolved_at=?, resolved_by=? WHERE id=?",
                    (_now(), int(actor_id), int(request_id)),
                )
                target_name = target["name"] if target else "?"
                self._touch(con, session["id"], [f"GM denied {name}'s {request['label']} on {target_name}"])
                return None
            target = dict(target)
            amount = request["total"] if amount is None else max(0, int(amount))
            hp, _max_hp, _data = self._live_hp(con, target)
            before, after, _hp, _max = self._set_hp(con, target, hp - amount)
            con.execute(
                "UPDATE battle_damage_requests SET status='ACCEPTED', applied=?, resolved_at=?, resolved_by=? WHERE id=?",
                (amount, _now(), int(actor_id), int(request_id)),
            )
            changed = "" if amount == request["total"] else f" (rolled {request['total']}, set by GM)"
            events = [f"{name} hit {target['name']} with {request['label']}: {amount} damage{changed}"]
            self._state_events(con, target, before, after, events)
            if not (pin and pin["hidden"]):
                self._event(con, session["id"], "DAMAGE", name=name, target=target["name"],
                            label=request["label"], expr=request["expr"], modo=request["modo"],
                            details=request["details"], total=amount, state=after)
            self._touch(con, session["id"], events)
            return after

    def pending_requests(self, actor_id):
        """GM: every damage request still waiting, across live battles."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            return [self._pack_request(row) for row in con.execute(
                "SELECT * FROM battle_damage_requests WHERE status='PENDING' ORDER BY id"
            ).fetchall()]

    # -------------------------------------------------- condition types
    @staticmethod
    def _condition_types(con):
        types = []
        for row in con.execute("SELECT * FROM battle_condition_types ORDER BY name").fetchall():
            try:
                config = clean_condition_config(json.loads(row["config_json"] or "{}"))
            except ValueError:
                continue
            types.append({"id": int(row["id"]), "name": row["name"], "config": config,
                          "summary": condition_summary(config, config["turnos"])})
        return types

    def list_condition_types(self, actor_id):
        with self.db.connect() as con:
            self._viewer(con, actor_id)
            return self._condition_types(con)

    def save_condition_type(self, name, config, actor_id, type_id=None):
        """GM: create or edit a condition type (CONDITIONS editor)."""
        name = str(name or "").strip().upper()[:24]
        if not name:
            raise ValueError("Give the condition a name.")
        config = clean_condition_config(config)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            clash = con.execute(
                "SELECT id FROM battle_condition_types WHERE name=?", (name,)
            ).fetchone()
            if clash and (type_id is None or int(clash["id"]) != int(type_id)):
                raise ValueError(f"There is already a condition called {name}.")
            packed = json.dumps(config, ensure_ascii=False)
            if type_id is None:
                count = con.execute("SELECT COUNT(*) AS total FROM battle_condition_types").fetchone()["total"]
                if int(count) >= MAX_CONDITION_TYPES:
                    raise ValueError(f"At most {MAX_CONDITION_TYPES} condition types.")
                cursor = con.execute(
                    "INSERT INTO battle_condition_types(name,config_json,updated_at,updated_by) "
                    "VALUES(?,?,?,?) RETURNING id",
                    (name, packed, _now(), int(actor_id)),
                )
                return int(cursor.fetchone()[0])
            if not con.execute("SELECT 1 FROM battle_condition_types WHERE id=?", (int(type_id),)).fetchone():
                raise ValueError("That condition type no longer exists.")
            con.execute(
                "UPDATE battle_condition_types SET name=?, config_json=?, updated_at=?, updated_by=? WHERE id=?",
                (name, packed, _now(), int(actor_id), int(type_id)),
            )
            return int(type_id)

    def delete_condition_type(self, type_id, actor_id):
        """Pins that already have it keep their copy until it ends."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            con.execute("DELETE FROM battle_condition_types WHERE id=?", (int(type_id),))

    # --------------------------------------------- condition turn effects
    def _save_dice(self, con, pin, save):
        """(label, expr, modo) of a condition's save for this pin."""
        if save["dados"] in ATTRIBUTES:
            sheet = self._sheet(con, pin.get("sheet_id"))
            if sheet:
                return dice_for(ficha_data(sheet["data_json"]), save["dados"])
            return ATTRIBUTE_LABELS[save["dados"]], "1d20", "quantitativo"
        return save["dados"], save["dados"], "quantitativo"

    def _write_conditions(self, con, pin_id, conditions):
        con.execute(
            "UPDATE battle_pins SET conditions_json=? WHERE id=?",
            (json.dumps(clean_conditions(conditions), ensure_ascii=False), int(pin_id)),
        )

    def _start_turn(self, con, session_id, pin_id, events):
        """Turn begins: refill movement, then custom conditions deal their
        damage / healing."""
        self._mark_turn_origin(con, pin_id)
        if pin_id is None:
            return
        pin = self._pin(con, pin_id)
        # It's this pin's turn now: a move it asked for out of turn is moot
        # (it walks itself; accepting it later would be a free extra move).
        con.execute(
            "UPDATE battle_damage_requests SET status='EXPIRED', resolved_at=? "
            "WHERE pin_id=? AND kind='MOVE' AND status='PENDING'", (_now(), int(pin_id)),
        )
        self._regen_fv(con, session_id, pin, events)
        self._effects_on_turn_start(con, session_id, pin, events)
        for entry in clean_conditions(_stored(pin.get("conditions_json"), list, [])):
            config = entry.get("custom")
            if not config or config["efeito"] == "NENHUM":
                continue
            amount, rolled = int(config["fixo"]), []
            if config["dados"]:
                rolled, value = rolar_expr(config["dados"], config["modo"], self.rng)
                amount += int(value)
            pin = self._pin(con, pin_id)
            hp, _max_hp, _data = self._live_hp(con, pin)
            sign = -1 if config["efeito"] == "DANO" else 1
            before, after, _hp, _max = self._set_hp(con, pin, hp + sign * amount)
            if pin["hidden"]:
                continue
            word = "damage" if sign < 0 else "healed"
            events.append(f"{pin['name']}: {entry['name']} {amount} {word}")
            self._event(con, session_id, "CONDITION_TICK", name=pin["name"], condition=entry["name"],
                        efeito=config["efeito"], total=amount, details=[str(d) for d in rolled], state=after)
            self._state_events(con, pin, before, after, events)

    @staticmethod
    def _fv_regen_on(con):
        row = con.execute("SELECT value FROM operation_settings WHERE key='fv_regen_per_turn'").fetchone()
        return row is None or int(row["value"] or 0) > 0

    def _write_sheet_fv(self, con, sheet_id, data, value):
        data["forca_vontade_atual"] = max(0, int(value))  # may go over the max
        con.execute(
            "UPDATE character_sheets SET data_json=?, version=version+1, updated_at=?, updated_by=? WHERE id=?",
            (json.dumps(data, ensure_ascii=False), _now(), "APP:BATTLE", int(sheet_id)),
        )
        return data["forca_vontade_atual"]

    def _regen_fv(self, con, session_id, pin, events):
        """Start of the pin's own turn: 1d2 + NÚCLEO//2 FV back (ficha pins)."""
        sheet = self._sheet(con, pin.get("sheet_id"))
        if not sheet or not self._fv_regen_on(con):
            return
        hp, max_hp, _ = self._live_hp(con, pin)
        if pin_state(hp, max_hp) == "DEFEATED":
            return
        data = ficha_data(sheet["data_json"])
        before = int(data["forca_vontade_atual"])
        if before >= int(data["forca_vontade"]):
            return
        details, amount = fv_regen_amount(data["atributos"]["nucleo"], self.rng)
        after = self._write_sheet_fv(con, sheet["id"], data, min(int(data["forca_vontade"]), before + amount))
        if not pin["hidden"] and after != before:
            events.append(f"{pin['name']}: FV +{after - before} ({after}/{data['forca_vontade']})")

    def _pay_fv(self, con, pin, sheet, data, key):
        """A custom die with ``custo_fv``: roll / take the cost off the ficha's
        FV before the damage roll. Returns (cost, details) or (0, [])."""
        spec = data["dados"]["custom"].get(str(key))
        cost_text = clean_fv_cost(spec.get("custo_fv")) if isinstance(spec, dict) else ""
        if not cost_text:
            return 0, []
        have = int(data["forca_vontade_atual"])
        lowest, _highest = fv_cost_range(cost_text)
        if have < lowest:
            raise ValueError(f"Not enough FV for {key}: it costs {cost_text} and {pin['name']} has {have}.")
        details, cost = rolar_expr(cost_text, "quantitativo", self.rng)
        cost = max(0, int(cost))
        if cost > have:
            raise ValueError(f"Not enough FV for {key}: the cost came out {cost} and {pin['name']} has {have}. "
                             "Nothing was spent.")
        self._write_sheet_fv(con, sheet["id"], data, have - cost)
        return cost, [str(d) for d in details]

    def _end_turn(self, con, session, pin_id, events):
        """Turn ends: automatic saves roll, timed custom conditions lose a turn."""
        if pin_id is None:
            return
        try:
            pin = self._pin(con, pin_id)
        except ValueError:
            return
        conditions = clean_conditions(_stored(pin.get("conditions_json"), list, []))
        kept, changed = [], False
        round_now = int(session.get("battle_round") or 0)
        for entry in conditions:
            config = entry.get("custom")
            if not config:
                kept.append(entry)
                continue
            save = config.get("save")
            if save and save.get("auto") and entry.get("save_round") != round_now:
                if self._roll_save(con, session["id"], pin, entry, events, by_gm=False):
                    changed = True
                    continue
            if entry.get("rounds") is not None:
                changed = True
                if entry["rounds"] <= 1:
                    if not pin["hidden"]:
                        events.append(f"{pin['name']}: {entry['name']} ended")
                    continue
                entry = {**entry, "rounds": entry["rounds"] - 1}
            kept.append(entry)
        if changed:
            self._write_conditions(con, pin_id, kept)

    def _roll_save(self, con, session_id, pin, entry, events, by_gm):
        """Roll a condition's save. True = passed (the caller drops it)."""
        save = entry["custom"]["save"]
        label, expr, modo = self._save_dice(con, pin, save)
        details, total = rolar_expr(expr, modo, self.rng)
        passed = int(total) >= int(save["cd"])
        if not pin["hidden"]:
            verdict = "passed" if passed else "failed"
            events.append(f"{pin['name']} save vs {entry['name']} ({label}): {total} / {save['cd']} — {verdict}")
            if passed:
                events.append(f"{pin['name']}: {entry['name']} ended")
            self._event(con, session_id, "SAVE", name=pin["name"], condition=entry["name"], label=label,
                        expr=expr, modo=modo, details=[str(d) for d in details], total=total,
                        cd=save["cd"], passed=passed, by_gm=by_gm)
        return passed

    def roll_save(self, pin_id, condition, actor_id):
        """SAVE button: the pin's owner (on its own turn) or the GM rolls a
        condition's save once per round. Returns (passed, total, target)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            admin = is_admin_role(viewer["role"])
            pin = self._pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            if not admin:
                if not self._owns(con, pin, viewer):
                    raise PermissionError("You can only roll saves for your own pin.")
                self._require_view(con, session, viewer)
                if session.get("turn_pin_id") != pin["id"]:
                    raise PermissionError("Saves are rolled on your turn.")
            if session["status"] != "BATTLE" or int(session["battle_round"] or 0) == 0:
                raise ValueError("Saves are for a battle in progress.")
            conditions = clean_conditions(_stored(pin.get("conditions_json"), list, []))
            name = str(condition).strip().upper()
            entry = next((item for item in conditions if item["name"] == name), None)
            if not entry or not (entry.get("custom") or {}).get("save"):
                raise ValueError("That condition has no save.")
            round_now = int(session["battle_round"] or 0)
            if entry.get("save_round") == round_now and not admin:
                raise ValueError(f"You already tried to shake off {name} this round.")
            events = []
            passed = self._roll_save(con, session["id"], pin, entry, events, by_gm=admin and not self._owns(con, pin, viewer))
            if passed:
                kept = [item for item in conditions if item["name"] != name]
            else:
                kept = [{**item, "save_round": round_now} if item["name"] == name else item for item in conditions]
            self._write_conditions(con, pin_id, kept)
            self._touch(con, session["id"], events)
            return passed

    # ---------------------------------------------------------------- fog
    @staticmethod
    def _reveal_around_players(con, session_id):
        """Fog clears by itself around player pins (VISION_RADIUS, walls
        block the view): the GM only paints fog for special rooms."""
        session = con.execute(
            "SELECT grid_cols, grid_rows, tiles_json, fog_json FROM battle_sessions WHERE id=?", (int(session_id),)
        ).fetchone()
        if not session:
            return False
        fog = fog_of(dict(session))
        if not fog["on"]:
            return False
        tiles = tiles_of(session["tiles_json"])
        cols, rows = int(session["grid_cols"]), int(session["grid_rows"])
        before = len(fog["revealed"])
        for pin in con.execute(
            "SELECT grid_x, grid_y FROM battle_pins WHERE session_id=? AND kind='PLAYER' AND hidden=0",
            (int(session_id),),
        ).fetchall():
            fog["revealed"] |= {f"{x},{y}" for x, y in vision_cells((int(pin["grid_x"]), int(pin["grid_y"])),
                                                                     cols, rows, tiles)}
        if len(fog["revealed"]) == before:
            return False
        con.execute(
            "UPDATE battle_sessions SET fog_json=? WHERE id=?",
            (json.dumps({"on": True, "revealed": sorted(fog["revealed"])}), int(session_id)),
        )
        return True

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
            self._reveal_around_players(con, session_id)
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
                    sheet = next((row for row in owned if ficha_data(row["data_json"]).get("principal")),
                                 owned[0] if owned else None)
                if sheet:
                    data = ficha_data(sheet["data_json"])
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
        name = next((pin["name"] for pin in pins if pin["id"] == first), None)
        started = []
        self._start_turn(con, session_id, first, started)
        if events is not None:
            events.append("Round 1")
            if name:
                events.append(f"{name}'s turn")
            events.extend(started)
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
                    data = ficha_data(row["data_json"])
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
            if getattr(self.db, "is_postgres", False):
                # Two GM screens pressing NEXT TURN together must not skip a turn.
                con.execute("SELECT id FROM battle_sessions WHERE id=? FOR UPDATE", (int(session_id),))
            session = self._session(con, session_id)
            if session["status"] != "BATTLE":
                raise ValueError("Start the battle first.")
            if int(session["battle_round"] or 0) == 0:
                raise ValueError("Still waiting for initiative rolls (use ROLL MISSING to roll for them).")
            current = session.get("turn_pin_id")
            events = []
            # The current pin's turn ends: its saves roll, its timed effects tick.
            self._end_turn(con, session, current, events)
            pins = self._pins(con, session_id)
            order_ids = [pin["id"] for pin in initiative_order(pins)]
            following = self._next_actor(con, pins, current)
            new_round = int(session["battle_round"] or 1)
            if following is not None and current in order_ids:
                if order_ids.index(following) <= order_ids.index(current):
                    new_round += 1
                    events.append(f"Round {new_round}")
                    events.extend(self._tick_conditions(con, session_id))
            con.execute(
                "UPDATE battle_sessions SET turn_pin_id=?, battle_round=? WHERE id=?",
                (following, new_round, int(session_id)),
            )
            pin = next((pin for pin in pins if pin["id"] == following), None)
            if pin:
                events.append(f"{pin['name']}'s turn")
                self._event(con, session_id, "TURN", round=new_round, name=pin["name"], kind=pin["kind"],
                            mention=self._mention(con, pin))
            self._start_turn(con, session_id, following, events)
            self._touch(con, session_id, events)
            return following

    def _tick_conditions(self, con, session_id, pins=None):
        """A new round: every timed preset condition loses one round; 0 =
        gone. Custom conditions count the pin's own turns instead (_end_turn)."""
        events = []
        for pin in self._pins(con, session_id):
            conditions = clean_conditions(_stored(pin.get("conditions_json"), list, []))
            if not conditions:
                continue
            kept = []
            for entry in conditions:
                if entry["rounds"] is None or entry.get("custom"):
                    kept.append(entry)
                elif entry["rounds"] > 1:
                    kept.append({**entry, "rounds": entry["rounds"] - 1})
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
                "UPDATE battle_pins SET initiative=NULL, roll=NULL, turn_origin=NULL, move_left=NULL, move_diag=0 "
                "WHERE session_id=?",
                (int(session_id),),
            )
            BattleService._expire_requests(con, session_id)
            con.execute("DELETE FROM battle_effects WHERE session_id=?", (int(session_id),))
            if session["status"] == "BATTLE":
                self._event(con, session_id, "END", title=session["title"],
                            rounds=int(session["battle_round"] or 0),
                            report=self._battle_report(con, session_id))
            self._touch(con, session_id, ["Battle ended"])

    @staticmethod
    def _battle_report(con, session_id):
        """END BATTLE summary for Discord: damage each player dealt and who
        went down, counted from this battle's START event on."""
        start = con.execute(
            "SELECT MAX(id) AS id FROM battle_events WHERE session_id=? AND kind='START'", (int(session_id),)
        ).fetchone()
        start_id = int(start["id"] or 0) if start else 0
        players = [row["name"] for row in con.execute(
            "SELECT name FROM battle_pins WHERE session_id=? AND kind='PLAYER' AND hidden=0 ORDER BY name",
            (int(session_id),),
        ).fetchall()]
        damage = {name: 0 for name in players}
        down = []
        for row in con.execute(
            "SELECT kind, payload_json FROM battle_events WHERE session_id=? AND id>? "
            "AND kind IN ('DAMAGE','DEFEATED') ORDER BY id", (int(session_id), start_id),
        ).fetchall():
            payload = _stored(row["payload_json"], dict, {})
            name = str(payload.get("name") or "?")
            if row["kind"] == "DAMAGE" and name in damage:
                damage[name] += int(payload.get("total") or 0)
            elif row["kind"] == "DEFEATED" and name not in down:
                down.append(name)
        return {
            "damage": sorted(({"name": name, "total": total} for name, total in damage.items()),
                             key=lambda entry: (-entry["total"], entry["name"])),
            "down": down,
        }

    @staticmethod
    def _expire_requests(con, session_id):
        """The battle is over: unanswered damage requests are dropped."""
        con.execute(
            "UPDATE battle_damage_requests SET status='EXPIRED', resolved_at=? "
            "WHERE session_id=? AND status='PENDING'", (_now(), int(session_id)),
        )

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
            con.execute("UPDATE battle_pins SET initiative=NULL, roll=NULL, turn_origin=NULL, move_left=NULL, "
                        "move_diag=0 WHERE session_id=?", (row["id"],))
            BattleService._expire_requests(con, row["id"])
            con.execute("DELETE FROM battle_effects WHERE session_id=?", (row["id"],))
            BattleService._event(con, row["id"], "END", title=row["title"], rounds=int(row["battle_round"] or 0),
                                 report=BattleService._battle_report(con, row["id"]))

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
                label, expr, modo = dice_for(ficha_data(sheet["data_json"]), key)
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
                    "conditions": clean_conditions(_stored(pin.get("conditions_json"), list, [])),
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

    def battle_outcome(self, session_id):
        """For the bot's end-of-battle music: 'VICTORY' (every visible enemy
        down), 'DEFEAT' (every visible player down) or 'END'."""
        try:
            from .soundboard import battle_outcome_of
        except ImportError:
            from soundboard import battle_outcome_of
        with self.db.connect() as con:
            pins = []
            for pin in self._pins(con, int(session_id)):
                hp, max_hp, _data = self._live_hp(con, pin)
                pins.append({**pin, "state": pin_state(hp, max_hp)})
            return battle_outcome_of(pins)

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
                    event["payload"] = _stored(event.pop("payload_json"), dict, {})
                    claimed.append(event)
            return claimed

    def has_unposted_events(self):
        with self.db.connect() as con:
            return bool(con.execute("SELECT 1 FROM battle_events WHERE posted_at IS NULL LIMIT 1").fetchone())


ATTRIBUTE_BUTTONS = tuple(ATTRIBUTE_LABELS.items())

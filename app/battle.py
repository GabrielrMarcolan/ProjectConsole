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
  ``movimento``: 3 + (VIGOR + TÉCNICA) // 2 + bonus); every block walked on its turn comes off it.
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
    from .perks import AUTO, USE_LABELS, perk_of, usable_in_battle, use_limit
    from . import reactions as rx
except ImportError:
    from perks import AUTO, USE_LABELS, perk_of, usable_in_battle, use_limit
    import reactions as rx

try:
    from .database import is_admin_role
    from .targeting import Board, affectable, deals_damage_now, effect_cells, resolve
    from .fichas import (
        ATTRIBUTE_LABELS, ATTRIBUTES, DEFAULT_MOVEMENT, MAX_MOVEMENT, MODES,
        base_movement, clean_attack, clean_fv_cost, dice_for, fv_cost_range, ficha_data, movement_of,
        normalize_ficha, rolar_expr, roll_text, ATTRIBUTE_NAMES, has_attribute_terms, resolve_attributes,
        research_bonus, main_sheet, owner_research, DEFAULT_ACERTO, attack_info, attribute_expr, tidy_expr,
    )
except ImportError:
    from database import is_admin_role
    from targeting import Board, affectable, deals_damage_now, effect_cells, resolve
    from fichas import (
        ATTRIBUTE_LABELS, ATTRIBUTES, DEFAULT_MOVEMENT, MAX_MOVEMENT, MODES,
        base_movement, clean_attack, clean_fv_cost, dice_for, fv_cost_range, ficha_data, movement_of,
        normalize_ficha, rolar_expr, roll_text, ATTRIBUTE_NAMES, has_attribute_terms, resolve_attributes,
        research_bonus, main_sheet, owner_research, DEFAULT_ACERTO, attack_info, attribute_expr, tidy_expr,
    )


PIN_KINDS = ("PLAYER", "ALLY", "ENEMY")
# Step 9: research used inside a reaction (1x por batalha each).
REACTION_PERKS = {"neu_instintiva": "Reação Instintiva", "neu_calculo": "Cálculo Instantâneo"}
CALCULO_BONUS = 3
SECOND_REACTION_FV = 2      # Processamento Acelerado: the 2nd reaction of a round
TILE_TYPES = ("WALL", "COVER", "WATER", "HAZARD")
KIND_PRIORITY = {"PLAYER": 0, "ALLY": 1, "ENEMY": 2}
MIN_GRID, MAX_COLS, MAX_ROWS = 4, 40, 30
LOG_LIMIT = 40
MAX_CONDITIONS = 6
MAX_BACKGROUND_BYTES = 3_000_000
MAX_ATTACK_REACH = 40
CONDITION_PRESETS = (
    "ATORDOADO", "SANGRANDO", "CAÍDO", "CEGO", "ENVENENADO", "QUEIMANDO",
    "IMOBILIZADO", "INVISÍVEL", "PROTEGIDO", "INSPIRADO",
)


DEFAULT_SPEED = 5  # blocks per turn of a pin without a ficha (enemies, NPCs)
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
        if ATTRIBUTE_NAMES.get(save_dice.lower()) and len(save_dice) > 3:
            save_dice = ATTRIBUTE_NAMES[save_dice.lower()]     # 'Técnica' -> tecnica (its own dice)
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


def _amount_text(total):
    """'5 damage', or '4 healed' for a healing die (a negative amount, which
    the log used to show as '-4 damage')."""
    total = int(total)
    return f"{total} damage" if total >= 0 else f"{-total} healed"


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
    # Lasting effects as players get them (_visible_effects): the TV used to
    # show enemy traps, hidden pins' effects and effects inside the fog.
    owners = {pin["id"]: pin for pin in (state or {}).get("pins", [])}
    effects = []
    for effect in session.get("effects") or []:
        owner = owners.get(effect.get("owner_pin_id"))
        if owner is None or owner.get("hidden"):
            continue
        if effect.get("kind") == "ARMADILHA" and owner.get("kind") == "ENEMY":
            continue
        cells = [cell for cell in effect.get("cells") or []
                 if not (fog["on"] and fogged(fog, int(cell[0]), int(cell[1])))]
        if cells:
            effects.append({**effect, "cells": cells, "expr": ""})
    session["effects"] = effects
    for pin in pins:
        for key in ("attributes", "custom_dice", "fv_costs", "attacks"):
            pin.pop(key, None)
    return {
        **(state or {}), "session": session, "admin": False, "pins": pins, "requests": [],
        "condition_types": [],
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

    def _perks(self, con, pin):
        """The research perks on a pin's ficha ({} without one)."""
        sheet = self._sheet(con, pin.get("sheet_id"))
        return research_bonus(ficha_data(sheet["data_json"])) if sheet else {}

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
            self._pull_pins_inside(con, int(session_id), cols, rows, tiles)
            self._touch(con, session_id)

    def _pull_pins_inside(self, con, session_id, cols, rows, tiles):
        """Pins that fell off the edge come back on the nearest free cell.
        They used to be clamped to the edge: two of them (or one and a pin
        already there) ended up stacked on one cell, or on a wall."""
        pins = [dict(row) for row in con.execute(
            "SELECT id, grid_x, grid_y FROM battle_pins WHERE session_id=? ORDER BY id", (session_id,)
        ).fetchall()]
        outside = [pin for pin in pins if int(pin["grid_x"]) >= cols or int(pin["grid_y"]) >= rows]
        if not outside:
            return
        taken = {(int(pin["grid_x"]), int(pin["grid_y"])) for pin in pins if pin not in outside}
        blocked = self._barrier_cells(con, session_id) | {
            (x, y) for x in range(cols) for y in range(rows) if tiles.get(f"{x},{y}") == "WALL"}
        cells = [(x, y) for x in range(cols) for y in range(rows)]
        for pin in outside:
            want = (min(int(pin["grid_x"]), cols - 1), min(int(pin["grid_y"]), rows - 1))
            free = [cell for cell in cells if cell not in taken and cell not in blocked]
            spot = min(free, key=lambda cell: (max(abs(cell[0] - want[0]), abs(cell[1] - want[1])),
                                               abs(cell[0] - want[0]) + abs(cell[1] - want[1]), cell)) \
                if free else want   # a full board: stacking beats losing the pin
            taken.add(spot)
            con.execute("UPDATE battle_pins SET grid_x=?, grid_y=?, updated_at=? WHERE id=?",
                        (spot[0], spot[1], _now(), int(pin["id"])))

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
                        # Attack first, then damage: what each die rolls to hit and to hurt.
                        pin["dice_info"] = {name: self._dice_info(data, name) for name in data["dados"]["custom"]}
                        pin["attribute_dice"] = {attr: attribute_expr(data, attr) for attr in ATTRIBUTES}
                        pin["attacks"] = {
                            name: self._boosted_attack(data, name, attack)
                            for name, spec in data["dados"]["custom"].items()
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
                "reactions": self._my_reactions(con, session_id, viewer, names, sheets),
                "session": session, "pins": pins, "order": order, "admin": admin,
                "operation": operation,
                "active_operation_id": self._active_operation_id(con),
                "requests": requests,
                "condition_types": self._condition_types(con) if admin else [],
            }

    def _my_reactions(self, con, session_id, viewer, names, sheets):
        """Attacks waiting for THIS viewer's reaction (never their damage)."""
        found = []
        for row in con.execute(
            "SELECT * FROM battle_damage_requests WHERE session_id=? AND status='PENDING' ORDER BY id",
            (int(session_id),),
        ).fetchall():
            request = self._pack_request(row)
            info = request["payload"].get("reacao") or {}
            if info.get("estado") != "AGUARDANDO" or int(info.get("controller") or 0) != int(viewer["id"]):
                continue
            target = self._pin(con, request["target_pin_id"])
            sheet = sheets.get(target.get("sheet_id")) or self._sheet(con, target.get("sheet_id"))
            data = ficha_data(sheet["data_json"]) if sheet else None
            options = rx.preview((data or {}).get("atributos") or {}, research_bonus(data or {}))
            boosts = [{"key": key, "name": option["name"]} for key, option in self._reaction_perks(con, target).items()]
            found.append({
                "perks": boosts, "second": int(target.get("reactions_used") or 0) >= 1,
                "id": request["id"], "attacker": names.get(request["pin_id"], "?"),
                "target": target["name"], "target_pin_id": target["id"], "label": request["label"],
                "acerto": int(info["acerto"]["total"]), "acerto_expr": str(info["acerto"].get("expr") or ""),
                "options": options, "counter_dice": sorted((data or {}).get("dados", {}).get("custom") or {}),
            })
        return found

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
        bonus = 0 if uses_preset else int(self._perks(con, self._pin(con, pin_id)).get("iniciativa") or 0)
        initiative = int(preset) if uses_preset else roll + bonus
        con.execute(
            "UPDATE battle_pins SET roll=?, initiative=? WHERE id=?",
            (roll, initiative, int(pin_id)),
        )
        return roll, initiative

    def move_pin(self, pin_id, x, y, actor_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            # One move at a time per battle (PostgreSQL): two pins moving onto
            # the same free cell together both passed the "cell is free" check.
            pin = self._locked_pin(con, pin_id)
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
            if (x, y) != (int(pin["grid_x"]), int(pin["grid_y"])) and self._pin_on(con, session["id"], x, y, pin["id"]):
                # Two pins on one tile: only one of them could be targeted.
                raise ValueError("Another pin is on that cell.")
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
    def _pin_on(con, session_id, x, y, other_than):
        return con.execute(
            "SELECT id FROM battle_pins WHERE session_id=? AND grid_x=? AND grid_y=? AND id<>?",
            (int(session_id), int(x), int(y), int(other_than)),
        ).fetchone() is not None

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
        if cost_text and int(data["forca_vontade_atual"]) < fv_cost_range(cost_text, data["atributos"])[0]:
            raise ValueError(f"Not enough FV for {key}: it costs {cost_text} and {pin['name']} has "
                             f"{int(data['forca_vontade_atual'])}.")
        payload["targets"] = [int(target["id"]) for target in targets]
        names = [target["name"] for target in targets]
        acerto = self._attack_roll(con, pin, data, key, expr) if targets else None   # attack first
        payload["acerto"] = acerto
        details, total = self._roll_damage(data, key, expr, modo, single=len(targets) == 1,
                                           area=self._is_area(attack)) if targets else ([], 0)
        request_id = self._insert_request(con, session["id"], pin, targets[0]["id"] if targets else pin["id"],
                                          viewer["id"], "ACTION", label, expr, modo, details, total, payload)
        what = f"{label} on {', '.join(names)}: {total}" if names else f"to place {label}"
        if not pin["hidden"]:
            self._touch(con, session["id"], [f"{pin['name']} tries {what} out of turn (waiting for the GM)"])
        else:
            self._touch(con, session["id"])
        text = (self._acerto_text(acerto) + roll_text(pin["name"], label, expr, modo, details, total)) if targets \
            else f"{pin['name']}: {label}"
        return {"acerto": acerto["total"] if acerto else None, "acerto_roll": acerto,
                "label": label, "expr": expr, "modo": modo, "details": details, "total": total,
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
        if self._pin_on(con, session["id"], x, y, pin["id"]):
            raise ValueError("Someone is on that cell now: deny the move.")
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
        attack = self._boosted_attack(data, key, clean_attack(spec.get("ataque") if isinstance(spec, dict) else None))
        category = self._category(data, key)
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
        acerto = {"roll": request["payload"]["acerto"]} if request["payload"].get("acerto") else {}
        for target_id in request["payload"].get("targets") or []:
            row = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(target_id),)).fetchone()
            if row is None:
                continue
            if self._player_reacts(con, session, pin, dict(row), amount):
                if "roll" not in acerto:
                    acerto["roll"] = self._roll_acerto(con, pin, data, key)
                state = self._strike(con, session, pin, dict(row), label, request["expr"], request["modo"],
                                     request["details"], amount, acerto["roll"], request["actor_id"], events, category)
                continue
            state = self._hit(con, session["id"], pin, dict(row), label, request["expr"], request["modo"],
                              request["details"], amount, events, category, acerto.get("roll"))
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

    def update_pin(self, pin_id, actor_id, hp_delta=None, **changes):
        allowed = {"name", "kind", "max_hp", "hp", "preset_initiative", "hidden", "user_id",
                   "initiative", "sheet_id"}
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"Unknown pin fields: {', '.join(sorted(unknown))}")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            old_hp, old_max, _data = self._live_hp(con, pin)
            before = pin_state(old_hp, old_max)
            values = dict(pin)
            values["hp"], values["max_hp"] = old_hp, old_max
            if hp_delta is not None:
                changes = {**changes, "hp": int(old_hp) + int(hp_delta)}
            values.update(changes)
            values["kind"] = str(values["kind"]).upper()
            if values["kind"] not in PIN_KINDS:
                raise ValueError("Pin type must be PLAYER, ALLY or ENEMY.")
            values["name"] = str(values["name"]).strip()
            if not values["name"]:
                raise ValueError("Pin name is required.")
            values["max_hp"] = max(1, int(values["max_hp"]))
            values["hp"] = max(0, int(values["hp"]))   # like every other HP change (was -999 on unlinked pins)
            if hp_delta is not None and int(hp_delta) < 0:
                # The GM's -1 / -5 / -10 is damage taken: Cicatrização Profunda
                # works (a typed HP is an override and doesn't).
                values["hp"] = self._zero_save(con, pin, old_hp, values["hp"], _data)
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
            events = [pin.pop("_saved_note")] if pin.get("_saved_note") and not values["hidden"] else []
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
        # The +/- is applied to the HP read under the lock, in the same
        # transaction (it used to read it in one and write it in another).
        self.update_pin(pin_id, actor_id, hp_delta=int(delta))

    def set_conditions(self, pin_id, conditions, actor_id):
        conditions = clean_conditions(conditions)
        self._change_conditions(pin_id, actor_id, lambda _con, _current: conditions)

    def _change_conditions(self, pin_id, actor_id, change):
        """Read the pin's conditions, apply ``change(con, current)`` and write
        the result back in ONE transaction, under the battle lock. ADD /
        REMOVE used to read in one transaction and write in another, so a
        condition added while NEXT TURN ticked them down could be lost."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            current = clean_conditions(_stored(pin.get("conditions_json"), list, []))
            conditions = clean_conditions(change(con, current))
            old = {entry["name"] for entry in current}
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

        def change(con, current):
            row = con.execute("SELECT config_json FROM battle_condition_types WHERE name=?", (name,)).fetchone()
            entry = {"name": name, "rounds": rounds}
            shorter = int(self._perks(con, self._pin(con, pin_id)).get("condicao_duracao") or 0)
            healing = False
            if row:
                healing = (_stored(row["config_json"], dict, None) or {}).get("efeito") == "CURA"
            if shorter and rounds and not healing:
                entry["rounds"] = max(1, int(rounds) - shorter)     # bad conditions last less
            if row:
                try:
                    config = _stored(row["config_json"], dict, None)
                    if config is None:
                        raise ValueError
                    entry["custom"] = clean_condition_config(config)
                except (TypeError, ValueError, AttributeError):
                    raise ValueError(f"The rules of {name} can't be read. Save it again in CONDITIONS.") from None
            return [item for item in current if item["name"] != name] + [entry]

        self._change_conditions(pin_id, actor_id, change)

    def remove_condition(self, pin_id, name, actor_id):
        target = str(name).strip().upper()
        self._change_conditions(pin_id, actor_id,
                                lambda _con, current: [entry for entry in current if entry["name"] != target])

    def delete_pin(self, pin_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            before = self._pins(con, pin["session_id"])
            con.execute("DELETE FROM battle_pins WHERE id=?", (int(pin_id),))
            con.execute("DELETE FROM battle_effects WHERE owner_pin_id=?", (int(pin_id),))
            con.execute(
                "UPDATE battle_damage_requests SET status='EXPIRED', resolved_at=? "
                "WHERE status='PENDING' AND (pin_id=? OR target_pin_id=?)", (_now(), int(pin_id), int(pin_id)),
            )
            events = [] if pin["hidden"] else [f"{pin['name']} removed"]
            if session.get("turn_pin_id") == pin["id"]:
                following = None
                if session["status"] == "BATTLE" and int(session["battle_round"] or 0) > 0:
                    # Its turn passes to the NEXT pin in order. It used to be
                    # left with nobody's turn, and NEXT TURN then restarted
                    # from the top (one pin played twice, another skipped).
                    following = self._next_actor(con, before, pin["id"])
                    following = None if following == pin["id"] else following
                round_now = int(session["battle_round"] or 0)
                if following is not None:
                    order_ids = [row["id"] for row in initiative_order(before)]
                    if order_ids.index(following) <= order_ids.index(pin["id"]):
                        round_now += 1
                        events.append(f"Round {round_now}")
                        events.extend(self._tick_conditions(con, pin["session_id"]))
                con.execute("UPDATE battle_sessions SET turn_pin_id=?, battle_round=? WHERE id=?",
                            (following, round_now, pin["session_id"]))
                if following is not None:
                    nxt = next(row for row in before if row["id"] == following)
                    events.append(f"{nxt['name']}'s turn")
                    self._event(con, pin["session_id"], "TURN", round=round_now, name=nxt["name"],
                                kind=nxt["kind"], mention=self._mention(con, nxt))
                    self._start_turn(con, pin["session_id"], following, events)
            self._maybe_begin(con, pin["session_id"])
            self._touch(con, pin["session_id"], events)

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
        (as ``movimento_bonus`` over 3 + (VIGOR + TÉCNICA) // 2), so it follows
        the character to every battle."""
        speed = max(0, min(MAX_MOVEMENT, int(speed)))
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            sheet = self._sheet(con, pin.get("sheet_id"))
            if sheet:
                data = ficha_data(sheet["data_json"])
                if movement_of(data) != speed:
                    # MOVIMENTO comes from VIGOR + TÉCNICA: the GM's number
                    # becomes the ficha's bonus on top of it.
                    data["movimento_bonus"] = speed - base_movement(data["atributos"])
                    data = normalize_ficha(data)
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
        value = self._zero_save(con, pin, hp, max(0, int(value)), data)  # healing may go over the max
        if data is not None:
            self._write_sheet_vida(con, pin["sheet_id"], value)
        con.execute("UPDATE battle_pins SET hp=?, updated_at=? WHERE id=?", (value, _now(), int(pin["id"])))
        return before, pin_state(value, max_hp), value, int(max_hp)

    def _zero_save(self, con, pin, hp, value, data):
        """Cicatrização Profunda: 1x per battle, falling to 0 VIDA leaves you
        with 1 + VIGOR instead. Returns the VIDA to write."""
        if not (value <= 0 < int(hp) and data is not None and research_bonus(data).get("salva_zero")):
            return value
        session = con.execute("SELECT status FROM battle_sessions WHERE id=?", (int(pin["session_id"]),)).fetchone()
        if not session or session["status"] != "BATTLE" or self._flags(self._pin(con, pin["id"])).get("salva_zero"):
            return value
        _rolled, saved = rolar_expr(str(research_bonus(data)["salva_zero"]), "quantitativo", self.rng,
                                    attributes=data["atributos"])
        saved = max(1, int(saved))
        self._set_flag(con, pin, "salva_zero")
        pin["_saved_note"] = f"{pin['name']} doesn't fall: Cicatrização Profunda leaves {saved} VIDA"
        return saved

    def _state_events(self, con, pin, before, after, events):
        if pin.get("_saved_note") and not pin.get("hidden"):
            events.append(pin.pop("_saved_note"))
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
            pin = self._locked_pin(con, pin_id)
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
            pin = self._locked_pin(con, pin_id)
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
            attack = self._boosted_attack(data, key, clean_attack(spec.get("ataque") if isinstance(spec, dict) else None))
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
            acerto = self._attack_roll(con, pin, data, key, expr)          # attack first...
            details, total = self._roll_damage(data, key, expr, modo, single=True)   # ...then damage
            category = self._category(data, key)
            text = self._acerto_text(acerto) + roll_text(pin["name"], label, expr, modo, details, total)
            if fv_cost:
                text += f" (−{fv_cost} FV)"
            result = {"label": label, "expr": expr, "modo": modo, "details": details, "total": total,
                      "target": target["name"], "text": text, "fv_cost": fv_cost,
                      "acerto": acerto["total"] if acerto else None, "acerto_roll": acerto}
            if not admin:
                # Players' damage waits for the GM: ACCEPT / DENY in the GM app.
                # The one hit may react first (a player in their app, the GM
                # for an NPC when accepting).
                reaction = self._reaction_payload(con, session, pin, target, acerto, total, auto=False)
                if reaction:
                    reaction["label"] = label
                request_id = self._insert_request(con, session["id"], pin, target["id"], viewer["id"], "DAMAGE",
                                                  label, expr, modo, details, total,
                                                  {"reacao": reaction, "categoria": category})
                events = [] if pin["hidden"] else [
                    f"{pin['name']} attacks {target['name']} with {label}: {total} (waiting for the GM)"
                    + (f" // -{fv_cost} FV" if fv_cost else "")
                ]
                self._announce_reaction(con, session, pin, target, reaction, events)
                self._touch(con, session["id"], events)
                return {**result, "pending": True, "request_id": request_id, "state": None}
            if self._player_reacts(con, session, pin, target, total):
                # The GM's attack on a player: they react, then it lands.
                events = [] if pin["hidden"] else [
                    f"{pin['name']} attacks {target['name']} with {label}" + (f" // -{fv_cost} FV" if fv_cost else "")]
                self._strike(con, session, pin, target, label, expr, modo, details, total,
                             acerto, viewer["id"], events, category)
                self._touch(con, session["id"], events)
                return {**result, "state": None, "pending": False, "waiting_reaction": True}
            events = []
            landed = self._adjust_hit(con, pin, target, total, category, events)
            hp, _max_hp, _target_data = self._live_hp(con, target)
            before, after, _hp, _max = self._set_hp(con, target, hp - int(landed))
            events = ([] if pin["hidden"] else [
                f"{pin['name']} hit {target['name']} with {label}"
                + (f" (ACERTO {acerto['total']})" if acerto else "") + f": {_amount_text(landed)}"
                + (f" // -{fv_cost} FV" if fv_cost else "")
            ]) + events
            self._state_events(con, target, before, after, events)
            if not pin["hidden"]:
                self._event(con, session["id"], "DAMAGE", name=pin["name"], target=target["name"],
                            label=label, expr=expr, modo=modo, details=[str(d) for d in details],
                            total=landed, state=after, acerto=acerto["total"] if acerto else None)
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
        first_roll = self._attack_roll(con, pin, data, key, expr)       # one ACERTO for the attack, first
        details, total = self._roll_damage(data, key, expr, modo, single=len(targets) == 1,
                                           area=self._is_area(attack))
        category = self._category(data, key)
        names = [target["name"] for target in targets]
        text = self._acerto_text(first_roll) + roll_text(pin["name"], label, expr, modo, details, total)
        if fv_cost:
            text += f" (−{fv_cost} FV)"
        result = {**base, "details": details, "total": total, "target": ", ".join(names), "targets": names,
                  "text": text, "acerto": first_roll["total"] if first_roll else None, "acerto_roll": first_roll}
        how = {"PROJETIL": "projectile", "LINHA": "beam", "CONE": "cone", "AREA": "area",
               "CORRENTE": "chain", "COLOCACAO": "placement"}[attack["tipo"]]
        cost = f" // -{fv_cost} FV" if fv_cost else ""
        def hit_roll():
            return first_roll

        if not admin:
            ids, waiting = [], []
            for target in targets:
                reaction = self._reaction_payload(con, session, pin, target, hit_roll(), total, auto=False)
                if reaction:
                    reaction["label"] = label
                    if reaction.get("estado") == "AGUARDANDO":
                        waiting.append((target, reaction))
                ids.append(self._request_damage(con, session["id"], pin, target, viewer["id"], label, expr, modo,
                                                details, total, {"reacao": reaction, "categoria": category}))
            if not pin["hidden"]:
                events.append(f"{pin['name']} uses {label} ({how}) on {', '.join(names)}: {total} "
                              f"(waiting for the GM){cost}")
            for target, reaction in waiting:
                self._announce_reaction(con, session, pin, target, reaction, events)
            self._touch(con, session["id"], events)
            return {**result, "pending": True, "request_ids": ids, "request_id": ids[0], "state": None}
        states = {}
        if not pin["hidden"]:
            events.append(f"{pin['name']} uses {label} ({how}): {_amount_text(total)} to {', '.join(names)}{cost}")
        for target in targets:
            if self._player_reacts(con, session, pin, target, total):
                states[target["name"]] = self._strike(con, session, pin, target, label, expr, modo, details, total,
                                                      hit_roll(), viewer["id"], events, category)
                continue
            states[target["name"]] = self._hit(con, session["id"], pin, target, label, expr, modo, details,
                                               total, events, category, first_roll)
        self._touch(con, session["id"], events)
        values = list(states.values())
        if len(values) == 1:
            state = values[0]
        else:
            state = "DEFEATED" if values and all(value == "DEFEATED" for value in values) else None
        return {**result, "pending": False, "states": states, "state": state}

    def _request_damage(self, con, session_id, pin, target, actor_id, label, expr, modo, details, total,
                        payload=None):
        """A player's damage: a PENDING request the GM ACCEPTs or DENYs."""
        return self._insert_request(con, session_id, pin, target["id"], actor_id, "DAMAGE", label, expr, modo,
                                    details, total, payload or {})

    def _player_reacts(self, con, session, attacker, target, total):
        """True when a player answers for ``target`` and it may react now."""
        target = self._pin(con, target["id"])
        return not self._cant_react(con, session, attacker, target, total) and \
            self._controller(con, target) is not None

    def _hit(self, con, session_id, pin, target, label, expr, modo, details, total, events, category="fisico",
             acerto=None):
        """Take ``total`` off ``target`` now (the GM's own damage)."""
        target = self._pin(con, target["id"])
        total = self._adjust_hit(con, pin, target, total, category, events)
        hp, _max_hp, _target_data = self._live_hp(con, target)
        before, after, _hp, _max = self._set_hp(con, target, hp - int(total))
        self._state_events(con, target, before, after, events)
        if not pin["hidden"]:
            self._event(con, session_id, "DAMAGE", name=pin["name"], target=target["name"], label=label,
                        expr=expr, modo=modo, details=[str(d) for d in details], total=total, state=after,
                        acerto=acerto["total"] if acerto else None)
        return after

    # --------------------------------------------- research in battle
    @staticmethod
    def _flags(pin):
        """Once-per-battle research uses of a pin ({} at battle start)."""
        return _stored(pin.get("flags_json"), dict, {})

    def _set_flag(self, con, pin, key, value=True):
        flags = self._flags(self._pin(con, pin["id"]))
        flags[key] = value
        con.execute("UPDATE battle_pins SET flags_json=? WHERE id=?", (json.dumps(flags), int(pin["id"])))
        pin["flags_json"] = json.dumps(flags)

    @staticmethod
    def _category(data, key):
        spec = ((data or {}).get("dados") or {}).get("custom", {}).get(str(key)) if data else None
        return (spec or {}).get("categoria", "fisico") if isinstance(spec, dict) else "fisico"

    @staticmethod
    def _is_area(attack):
        return bool(attack) and (attack.get("aoe") not in (None, "UNICO", "TRAJETO") or attack.get("tipo") == "CONE")

    def _boosted_attack(self, data, key, attack):
        """The attack with the attacker's research: +range for powers
        (Controle Refinado) and ranged attacks (Controle Preciso, Olhos de
        Águia), +1 radius for area powers (Potência Expandida)."""
        if not attack or data is None:
            return attack
        perks = research_bonus(data)
        category = self._category(data, key)
        boosted = dict(attack)
        extra = int(perks.get("alcance_poder") or 0) if category == "poder" else 0
        if int(attack.get("alcance") or 0) > 1:
            extra += int(perks.get("alcance_distancia") or 0)
        if extra and int(boosted.get("alcance") or 0) > 0:
            boosted["alcance"] = min(MAX_ATTACK_REACH, int(boosted["alcance"]) + extra)
        if category == "poder" and perks.get("raio_poder_area") and self._is_area(attack) and attack.get("aoe") \
                not in (None, "UNICO", "TRAJETO"):
            boosted["raio"] = int(boosted.get("raio") or 0) + int(perks["raio_poder_area"])
        return boosted

    def _roll_damage(self, data, key, expr, modo, single=True, area=False):
        """(details, total) of an attack's DANO with the attacker's research:
        powers +1/+2 (Estímulo / Amplificação), +1d4 + NÚCLEO on one target
        (Potência Concentrada), + half NÚCLEO in an area (Potência
        Expandida); weapons +1 (Controle Neural). Healing is never changed."""
        details, total = rolar_expr(expr, modo, self.rng)
        if data is None or int(total) <= 0:
            return details, total
        perks = research_bonus(data)
        category = self._category(data, key)
        attributes = data.get("atributos") or {}
        extra = []
        if category == "poder":
            if perks.get("dano_poder"):
                extra.append(("power research", int(perks["dano_poder"])))
            if single and perks.get("dano_poder_unico"):
                rolled, value = rolar_expr(str(perks["dano_poder_unico"]), "quantitativo", self.rng,
                                           attributes=attributes)
                extra.append(("Potência Concentrada " + " ".join(str(d) for d in rolled), int(value)))
            if area and perks.get("dano_poder_area"):
                _rolled, value = rolar_expr(str(perks["dano_poder_area"]), "quantitativo", self.rng,
                                            attributes=attributes)
                extra.append(("Potência Expandida", max(1, int(value))))
        if category == "arma" and perks.get("dano_arma"):
            extra.append(("Controle Neural", int(perks["dano_arma"])))
        for label, amount in extra:
            details = list(details) + [f"+{amount} ({label})"]
            total = int(total) + amount
        return details, total

    def _adjust_hit(self, con, attacker, target, amount, category, events):
        """The amount that really lands: + healing bonus on allies (Cura
        Dirigida), - physical reduction (Reforço Corporal / Densidade), - 5 on
        the first hit of the battle (Reforço Ósseo)."""
        amount = int(amount)
        if amount < 0:
            if attacker is not None and int(attacker["id"]) != int(target["id"]):
                bonus = int(research_bonus(self._defender_data(con, dict(attacker)) or {}).get("cura_aliado") or 0)
                if bonus:
                    events.append(f"{attacker['name']}'s Cura Dirigida: +{bonus} healing")
                    amount -= bonus
            return amount
        if amount == 0:
            return 0
        perks = research_bonus(self._defender_data(con, target) or {})
        before = amount
        reduction = int(perks.get("reducao_fisica") or 0)
        if reduction and category in ("fisico", "arma"):
            amount = max(1, amount - reduction)
        first = int(perks.get("primeiro_dano") or 0)
        session = con.execute("SELECT status FROM battle_sessions WHERE id=?", (int(target["session_id"]),)).fetchone()
        if first and session and session["status"] == "BATTLE" and not self._flags(self._pin(con, target["id"])).get(
                "primeiro_dano"):
            amount = max(0, amount - first)
            self._set_flag(con, target, "primeiro_dano")
        if amount != before and not target.get("hidden"):
            events.append(f"{target['name']}'s research: damage {before} → {amount}")
        return amount

    # ------------------------------------------------------- reactions
    # 10.13 step 8 (reactions.py): an attack rolls ACERTO + DANO; the one
    # hit may ESQUIVAR / BLOQUEAR / CONTRA-ATACAR once per round. A player
    # answers for their own pin (app or !reagir); the GM for the others.
    @staticmethod
    def _dice_info(data, key):
        """{acerto, dano, categoria, cura} of a custom die for the battle
        screen: the ACERTO with this ficha's attributes and research, the DANO."""
        _label, dano, _modo = dice_for(data, key)
        info = attack_info(data, key)
        bonus = rx.acerto_bonus(research_bonus(data), info["category"], info["ranged"])
        healing = str(dano).replace(" ", "").startswith("-")
        return {"acerto": "" if healing else tidy_expr(info["expr"] + (f"+{bonus}" if bonus else "")), "dano": dano,
                "categoria": info["category"], "cura": healing}

    def _attack_roll(self, con, pin, data, key, expr):
        """The ACERTO of an attack, rolled BEFORE its DANO (the user's order:
        attack first, then damage). None for healing dice / no ficha."""
        if data is None or str(expr or "").replace(" ", "").startswith("-"):
            return None
        return self._roll_acerto(con, pin, data, key)

    @staticmethod
    def _acerto_text(acerto):
        return f"🎯 ACERTO {acerto['total']} ({acerto['expr']}) → " if acerto else ""

    def _roll_acerto(self, con, pin, data, key):
        """{expr, formula, details, total, category} of an attack's ACERTO
        (None for a pin without a ficha: the GM types it, see npc_attack)."""
        if data is None:
            return None
        info = attack_info(data, key)
        bonus = rx.acerto_bonus(research_bonus(data), info["category"], info["ranged"])
        expr = tidy_expr(info["expr"] + (f"+{bonus}" if bonus else ""))
        details, total = rolar_expr(expr, "quantitativo", self.rng)
        return {"expr": expr, "formula": info["acerto"], "details": [str(d) for d in details], "total": int(total),
                "category": info["category"], "bonus": bonus}

    def _controller(self, con, pin):
        """The player who answers for this pin's reactions (user id), or None
        when the GM does (enemies, allies, pins nobody is linked to)."""
        candidates = []
        if pin.get("user_id"):
            candidates.append(con.execute("SELECT id, role, active FROM users WHERE id=?",
                                          (int(pin["user_id"]),)).fetchone())
        sheet = self._sheet(con, pin.get("sheet_id"))
        owner = str((sheet or {}).get("owner_discord_id") or "").strip()
        if owner:
            candidates.append(con.execute("SELECT id, role, active FROM users WHERE discord_id=? AND active=1",
                                          (owner,)).fetchone())
        for user in candidates:
            if user and user["active"] and not is_admin_role(user["role"]):
                return int(user["id"])
        return None

    def _cant_react(self, con, session, attacker, target, total):
        """Why ``target`` gets no reaction to this hit ('' = it gets one)."""
        if session["status"] != "BATTLE" or int(session.get("battle_round") or 0) < 1:
            return "the battle hasn't started"
        if int(total) <= 0:
            return "healing"
        hp, _max_hp, data = self._live_hp(con, target)
        perks = research_bonus(data or {})
        if attacker.get("hidden") and not perks.get("reage_escondido"):      # Consciência Total sees them
            return "hidden attacker"
        if hp <= 0:
            return "down"
        used = int(target.get("reactions_used") or 0)
        if used >= self._reaction_limit(perks):
            return "already reacted this round"
        if used >= 1 and int((data or {}).get("forca_vontade_atual") or 0) < SECOND_REACTION_FV:
            return f"a 2nd reaction costs {SECOND_REACTION_FV} FV"
        return ""

    @staticmethod
    def _reaction_limit(perks):
        """Reactions per round: 1, +1 with Processamento Acelerado."""
        return 1 + max(0, int((perks or {}).get("reacoes_extra") or 0))

    def _reaction_perks(self, con, pin):
        """{node_key: option} of the reaction perks this pin may still use
        this battle (Reação Instintiva, Cálculo Instantâneo)."""
        return {option["key"]: option for option in self._perk_options(con, pin)
                if option["key"] in REACTION_PERKS and option["left"] != 0}

    def _record_perk_use(self, con, session, pin, node_key, name, note):
        """A 1x perk used inside a reaction: counted like an approved USAR PERK."""
        sheet = self._sheet(con, pin.get("sheet_id")) or {}
        payload = {"node_key": node_key, "note": note, "effect": "", "owner": str(sheet.get("owner_discord_id") or ""),
                   "battle_start": self._battle_start(con, session["id"])}
        request_id = self._insert_request(con, session["id"], pin, pin["id"], self._controller(con, pin) or 0, "PERK",
                                          name, "", "quantitativo", [], 0, payload)
        con.execute("UPDATE battle_damage_requests SET status='ACCEPTED', resolved_at=? WHERE id=?",
                    (_now(), request_id))

    def _step_away(self, con, session, pin, other):
        """Move ``pin`` one block straight away from ``other`` (dodge / push).
        Returns the new cell, or None when it can't move there."""
        px, py = int(pin["grid_x"]), int(pin["grid_y"])
        dx = (px > int(other["grid_x"])) - (px < int(other["grid_x"]))
        dy = (py > int(other["grid_y"])) - (py < int(other["grid_y"]))
        x, y = px + dx, py + dy
        if (dx, dy) == (0, 0) or not (0 <= x < int(session["grid_cols"]) and 0 <= y < int(session["grid_rows"])):
            return None
        if tiles_of(session["tiles_json"]).get(f"{x},{y}") == "WALL" or (x, y) in self._barrier_cells(con, session["id"]):
            return None
        if self._pin_on(con, session["id"], x, y, pin["id"]):
            return None
        con.execute("UPDATE battle_pins SET grid_x=?, grid_y=?, updated_at=? WHERE id=?", (x, y, _now(), int(pin["id"])))
        if pin["kind"] == "PLAYER":
            self._reveal_around_players(con, session["id"])
        return x, y

    def _reaction_payload(self, con, session, attacker, target, acerto, total, auto):
        """What a hit request stores about its reaction."""
        if acerto is None:
            return None
        why = self._cant_react(con, session, attacker, target, total)
        if why:
            return {"acerto": acerto, "estado": "SEM", "motivo": why}
        controller = self._controller(con, target)
        return {"acerto": acerto, "estado": "AGUARDANDO", "quem": "JOGADOR" if controller else "MESTRE",
                "controller": controller, "auto": bool(auto)}

    def _announce_reaction(self, con, session, attacker, target, reaction, events):
        """A player has to react: log line + Discord ping with !reagir."""
        if not reaction or reaction.get("estado") != "AGUARDANDO" or reaction.get("quem") != "JOGADOR":
            return
        acerto = reaction["acerto"]
        events.append(f"{target['name']} may react to {attacker['name']}'s attack (ACERTO {acerto['total']})")
        self._event(con, session["id"], "REACT", name=attacker["name"], target=target["name"],
                    label=str(reaction.get("label") or ""), acerto=acerto["total"], expr=acerto["expr"],
                    mention=self._mention(con, target))

    def _strike(self, con, session, attacker, target, label, expr, modo, details, total, acerto, actor_id, events,
                category="fisico"):
        """An approved hit (the GM's own, or one the GM accepted out of turn):
        a pin a player answers for may react first (an ATTACK request that
        applies itself once they do); anything else is hit now. Returns the
        target's state, or None while it waits."""
        target = self._pin(con, target["id"])
        reaction = self._reaction_payload(con, session, attacker, target, acerto, total, auto=True)
        if reaction and reaction.get("estado") == "AGUARDANDO" and reaction["quem"] == "JOGADOR":
            reaction["label"] = label
            self._insert_request(con, session["id"], attacker, target["id"], actor_id, "ATTACK", label, expr, modo,
                                 details, total, {"reacao": reaction, "categoria": category})
            self._announce_reaction(con, session, attacker, target, reaction, events)
            return None
        return self._hit(con, session["id"], attacker, target, label, expr, modo, details, total, events, category,
                         acerto)

    def _defender_data(self, con, pin):
        sheet = self._sheet(con, pin.get("sheet_id"))
        return ficha_data(sheet["data_json"]) if sheet else None

    def _flank_check(self, con, session, target, data, events):
        """Flanked: a TÉCNICA test >= 10 + the best flanker's TÉCNICA keeps
        the reaction. Returns None (not flanked / kept) or the failed test."""
        if research_bonus(data or {}).get("flanco_ok"):
            return None
        pins = []
        for pin in self._pins(con, session["id"]):
            hp, _max_hp, _data = self._live_hp(con, pin)
            pins.append({**pin, "hp": hp})
        flankers = rx.flankers(target, pins)
        if not flankers:
            return None
        best = 0
        for pin in flankers:
            other = self._defender_data(con, pin)
            best = max(best, int((other or {}).get("atributos", {}).get("tecnica") or 0))
        test = rx.test_roll(data, "tecnica", self.rng)
        test["dt"] = rx.FLANK_DT + best
        test["passed"] = test["total"] >= test["dt"]
        test["flankers"] = [pin["name"] for pin in flankers]
        return test

    def _do_react(self, con, session, request, choice, counter_key=None, counter_amount=None, perks_used=()):
        """Roll the reaction of a hit request; stores the result on it and
        returns it (the damage is applied by the caller). ``perks_used``:
        Reação Instintiva (works without rolling) / Cálculo Instantâneo (+3)."""
        reaction = dict(request["payload"].get("reacao") or {})
        if reaction.get("estado") != "AGUARDANDO":
            raise ValueError("That attack is not waiting for a reaction.")
        choice = rx.parse_reaction(choice)
        attacker = con.execute("SELECT * FROM battle_pins WHERE id=?", (request["pin_id"],)).fetchone()
        target_row = con.execute("SELECT * FROM battle_pins WHERE id=?", (request["target_pin_id"],)).fetchone()
        if target_row is None:
            raise ValueError("The one attacked is no longer on the map.")
        target = dict(target_row)
        data = self._defender_data(con, target)
        attributes = (data or {}).get("atributos") or {}
        perks = research_bonus(data or {})
        # Everything is checked before a die is rolled or FV is paid.
        used_before = int(target.get("reactions_used") or 0)
        second = choice != rx.NENHUMA and used_before >= 1
        if choice != rx.NENHUMA and used_before >= self._reaction_limit(perks):
            raise ValueError(f"{target['name']} already reacted this round.")
        if second and int((data or {}).get("forca_vontade_atual") or 0) < SECOND_REACTION_FV:
            raise ValueError(f"{target['name']}'s 2nd reaction costs {SECOND_REACTION_FV} FV.")
        boosts = []
        available = self._reaction_perks(con, target) if perks_used else {}
        for key in dict.fromkeys(str(key) for key in perks_used or ()):
            if key not in REACTION_PERKS:
                raise ValueError("That perk isn't used in reactions.")
            if key not in available:
                raise ValueError(f"{REACTION_PERKS[key]} isn't available (not researched or already used).")
            if choice == rx.NENHUMA or (key == "neu_instintiva" and choice not in (rx.ESQUIVA, rx.BLOQUEIO)):
                raise ValueError(f"{REACTION_PERKS[key]} works with " + (
                    "ESQUIVA or BLOQUEIO." if key == "neu_instintiva" else "a reaction."))
            boosts.append(key)
        counter = None
        if choice == rx.CONTRA:
            if data is not None and data["dados"]["custom"]:
                if counter_key is None or str(counter_key) not in data["dados"]["custom"]:
                    raise ValueError("Pick the attack you strike back with (one of your custom dice).")
            elif data is None and counter_amount is None:
                raise ValueError("Type the damage of the strike back.")
            elif data is not None:
                raise ValueError(f"{target['name']} has no attack (custom die) to strike back with.")
        acerto = int(reaction["acerto"]["total"])
        total = int(request["total"])
        instinct = "neu_instintiva" in boosts
        notes = []
        if second:
            self._write_sheet_fv(con, target["sheet_id"], data, int(data["forca_vontade_atual"]) - SECOND_REACTION_FV)
            notes.append(f"2nd reaction, −{SECOND_REACTION_FV} FV")
        flank = None if choice == rx.NENHUMA or instinct else self._flank_check(con, session, target, data, [])
        used = choice
        if flank is not None and not flank["passed"]:
            used = rx.NENHUMA                       # flanked and failed: the reaction is lost
        if instinct:
            value = {"value": acerto, "base": acerto, "bonus": 0, "test": None,
                     "text": "Reação Instintiva: works without rolling"}
        else:
            value = rx.defense(used, attributes, perks, data, self.rng)
            if "neu_calculo" in boosts and value["value"] is not None:
                value["value"] += CALCULO_BONUS
                value["text"] += f" + {CALCULO_BONUS} (Cálculo Instantâneo) = {value['value']}"
        won, final = rx.outcome(used, value["value"], acerto, total, attributes, perks)
        if used == rx.CONTRA and won:
            if data is not None:
                label, expr, modo = dice_for(data, counter_key)
                details, amount = rolar_expr(expr, modo, self.rng)
                counter = {"label": label, "expr": expr, "modo": modo, "details": [str(d) for d in details],
                           "total": max(0, int(amount))}
            else:
                counter = {"label": "CONTRA-ATAQUE", "expr": "", "modo": "quantitativo", "details": [],
                           "total": max(0, int(counter_amount or 0))}
        if choice != rx.NENHUMA:
            con.execute("UPDATE battle_pins SET reactions_used=reactions_used+1 WHERE id=?", (int(target["id"]),))
        for key in boosts:
            self._record_perk_use(con, session, target, key, available[key]["name"], f"in a {rx.LABELS[choice]}")
            notes.append(available[key]["name"])
        if instinct and attacker is not None:
            # Reação Instintiva: the dodge takes you 1 block away; the block
            # pushes the attacker 1 block (Densidade Corporal: not moved).
            if choice == rx.ESQUIVA:
                cell = self._step_away(con, session, target, dict(attacker))
                notes.append(f"steps to {cell[0]},{cell[1]}" if cell else "no room to step away")
            else:
                pushed = research_bonus(self._defender_data(con, dict(attacker)) or {}).get("imune_empurrao")
                cell = None if pushed else self._step_away(con, session, dict(attacker), target)
                notes.append(f"pushes {attacker['name']} to {cell[0]},{cell[1]}" if cell
                             else f"{attacker['name']} isn't moved")
        name = rx.LABELS[choice]
        if choice == rx.NENHUMA:
            text = f"{target['name']} doesn't react"
        elif used == rx.NENHUMA:
            text = (f"{target['name']} is flanked by {', '.join(flank['flankers'])}: TÉCNICA {flank['total']} "
                    f"< {flank['dt']}, no {name}")
        elif instinct:
            text = f"{target['name']}: {name} works without rolling (Reação Instintiva)"
        else:
            verdict = "works" if won else "fails"
            text = f"{target['name']}: {name} {value['value']} vs ACERTO {acerto} — {verdict}"
        if notes:
            text += " (" + "; ".join(notes) + ")"
        if total > 0:
            text += f" · damage {total} → {final}" if final != total else f" · damage {total}"
        if counter:
            text += f" · strikes back with {counter['label']}: {counter['total']}"
        reaction.update({"estado": "FEITA", "escolha": choice, "usada": used, "defesa": value, "venceu": won,
                         "dano": final, "texto": text, "flanco": flank, "contra": counter, "perks": boosts,
                         "segunda": second})
        con.execute("UPDATE battle_damage_requests SET payload_json=? WHERE id=?",
                    (json.dumps({**request["payload"], "reacao": reaction}, ensure_ascii=False), int(request["id"])))
        request["payload"] = {**request["payload"], "reacao": reaction}
        hidden = bool(attacker and attacker["hidden"])
        if not hidden and not target.get("hidden"):
            self._event(con, session["id"], "REACTION", name=target["name"], attacker=attacker["name"] if attacker
                        else "?", label=request["label"], reaction=rx.LABELS[used], chosen=name, acerto=acerto,
                        value=value["value"], won=bool(won), before=total, after=final,
                        flanked=bool(flank and not flank["passed"]), counter=counter,
                        perks=[available[key]["name"] for key in boosts], second=second, instinct=instinct)
        return reaction

    def _apply_hit_request(self, con, session, request, pin, target, amount, actor_id):
        """ACCEPT a hit (DAMAGE / ATTACK): take ``amount`` off the target and
        the strike back (CONTRA-ATAQUE that worked) off the attacker."""
        target = dict(target)
        name = pin["name"] if pin else "?"
        reaction = request["payload"].get("reacao") or {}
        expected = int(reaction["dano"]) if reaction.get("estado") == "FEITA" else request["total"]
        changed = "" if amount == expected else f" (rolled {request['total']}, set by GM)"
        events = []
        if reaction.get("texto"):
            events.append(reaction["texto"])
        amount = self._adjust_hit(con, dict(pin) if pin else None, target,
                                  amount, str(request["payload"].get("categoria") or "fisico"), events)
        hp, _max_hp, _data = self._live_hp(con, target)
        before, after, _hp, _max = self._set_hp(con, target, hp - amount)
        con.execute(
            "UPDATE battle_damage_requests SET status='ACCEPTED', applied=?, resolved_at=?, resolved_by=? WHERE id=?",
            (amount, _now(), int(actor_id), int(request["id"])),
        )
        events.append(f"{name} hit {target['name']} with {request['label']}: {amount} damage{changed}" if amount >= 0
                      else f"{name} healed {target['name']} with {request['label']}: {-amount}{changed}")
        self._state_events(con, target, before, after, events)
        if not (pin and pin["hidden"]):
            self._event(con, session["id"], "DAMAGE", name=name, target=target["name"],
                        label=request["label"], expr=request["expr"], modo=request["modo"],
                        details=request["details"], total=amount, state=after,
                        acerto=(reaction.get("acerto") or {}).get("total"))
        counter = reaction.get("contra") if reaction.get("estado") == "FEITA" else None
        if counter and pin is not None and int(counter.get("total") or 0) > 0:
            attacker = dict(pin)
            hp, _max_hp, _data = self._live_hp(con, attacker)
            was, now, _hp, _max = self._set_hp(con, attacker, hp - int(counter["total"]))
            events.append(f"{target['name']} strikes back at {attacker['name']} with {counter['label']}: "
                          f"{counter['total']} damage")
            self._state_events(con, attacker, was, now, events)
            if not target.get("hidden"):
                self._event(con, session["id"], "DAMAGE", name=target["name"], target=attacker["name"],
                            label=f"{counter['label']} (contra-ataque)", expr=counter["expr"], modo=counter["modo"],
                            details=counter["details"], total=int(counter["total"]), state=now)
        self._touch(con, session["id"], events)
        return after

    def _locked_request(self, con, request_id):
        lock = " FOR UPDATE" if getattr(self.db, "is_postgres", False) else ""
        row = con.execute("SELECT * FROM battle_damage_requests WHERE id=?" + lock, (int(request_id),)).fetchone()
        if not row:
            raise ValueError("That attack no longer exists.")
        request = self._pack_request(row)
        if request["status"] != "PENDING":
            raise ValueError("That attack was already answered.")
        self._lock_session(con, request["session_id"])
        return request

    def react(self, request_id, reaction, actor_id, counter_key=None, counter_amount=None, perks=()):
        """The one attacked picks ESQUIVA / BLOQUEIO / CONTRA / NENHUMA (a
        player for their own pin, the GM for anyone). The GM's own attack
        is applied right away; a player's still waits for the GM's ACCEPT.
        Returns the reaction (with ``applied`` and ``state``)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            admin = is_admin_role(viewer["role"])
            request = self._locked_request(con, request_id)
            info = request["payload"].get("reacao") or {}
            if not admin and (info.get("quem") != "JOGADOR" or int(info.get("controller") or 0) != int(viewer["id"])):
                raise PermissionError("Only the one attacked reacts (or the GM).")
            session = self._session(con, request["session_id"])
            if session["status"] != "BATTLE":
                raise ValueError("The battle is over.")
            done = self._do_react(con, session, request, reaction, counter_key, counter_amount, perks)
            result = {**done, "applied": False, "state": None}
            if info.get("auto"):
                pin = con.execute("SELECT * FROM battle_pins WHERE id=?", (request["pin_id"],)).fetchone()
                target = con.execute("SELECT * FROM battle_pins WHERE id=?", (request["target_pin_id"],)).fetchone()
                result["state"] = self._apply_hit_request(con, session, request, pin, target, int(done["dano"]),
                                                          viewer["id"])
                result["applied"] = True
            else:
                self._touch(con, session["id"], [done["texto"] + " (waiting for the GM)"])
            return result

    def react_for_discord(self, discord_id, reaction, counter_key=None, perks=()):
        """``!reagir``: the oldest attack waiting for this Discord user's reaction."""
        discord_id = str(discord_id or "").strip()
        with self.db.connect() as con:
            user = con.execute("SELECT id FROM users WHERE discord_id=? AND active=1",
                               (discord_id,)).fetchone() if discord_id else None
            if not user:
                raise ValueError("Ligue sua conta do LSH primeiro (!vincular).")
            waiting = [self._pack_request(row) for row in con.execute(
                "SELECT * FROM battle_damage_requests WHERE status='PENDING' ORDER BY id").fetchall()]
        mine = [request for request in waiting
                if (request["payload"].get("reacao") or {}).get("estado") == "AGUARDANDO"
                and int((request["payload"].get("reacao") or {}).get("controller") or 0) == int(user["id"])]
        if not mine:
            raise ValueError("Nenhum ataque esperando a sua reação agora.")
        result = self.react(mine[0]["id"], reaction, int(user["id"]), counter_key=counter_key, perks=perks)
        return {**result, "label": mine[0]["label"]}

    def npc_attack(self, pin_id, target_pin_id, label, acerto, dano, actor_id):
        """GM: an attack by a pin without a ficha (or any pin): the GM types
        its ACERTO and DANO (formulas like 1d20+3 / 2d6+1, or numbers)."""
        label = " ".join(str(label or "").split())[:30] or "Ataque"
        acerto = str(acerto or "").replace(" ", "") or DEFAULT_ACERTO
        dano = str(dano or "").replace(" ", "")
        if not dano:
            raise ValueError("Type the DANO (a number or a roll like 2d6+1).")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            viewer = self._viewer(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            if session["status"] != "BATTLE":
                raise ValueError("Attacks are for a live battle.")
            target = self._pin(con, target_pin_id)
            if target["session_id"] != pin["session_id"] or target["id"] == pin["id"]:
                raise ValueError("Pick someone else on this map as the target.")
            hit_details, hit = rolar_expr(acerto, "quantitativo", self.rng)      # attack first...
            details, total = rolar_expr(dano, "quantitativo", self.rng)          # ...then damage
            acerto_roll = {"expr": acerto, "formula": acerto, "details": [str(d) for d in hit_details],
                           "total": int(hit), "category": "fisico", "bonus": 0}
            events = [] if pin["hidden"] else [
                f"{pin['name']} attacks {target['name']} with {label}: ACERTO {hit}, {_amount_text(total)}"]
            state = self._strike(con, session, pin, target, label, dano, "quantitativo", details, total,
                                 acerto_roll, viewer["id"], events)
            self._touch(con, session["id"], events)
            return {"label": label, "acerto": int(hit), "total": int(total), "state": state,
                    "waiting": state is None and self._cant_react(con, session, pin, target, total) == ""}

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
        events.append(f"{target['name']} {verb} {owner['name']}'s {effect['name']}: {_amount_text(total)}")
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
        request["kind"] = request.get("kind") if request.get("kind") in ("DAMAGE", "MOVE", "ACTION", "PERK", "ATTACK") \
            else "DAMAGE"
        for key in ("id", "session_id", "pin_id", "target_pin_id", "actor_id", "total"):
            request[key] = int(request[key])
        return request

    def resolve_damage_request(self, request_id, accept, actor_id, amount=None, reaction=None, counter_key=None,
                               counter_amount=None):
        """GM: ACCEPT (optionally with another amount) or DENY a player's
        damage roll. A hit still waiting for a reaction: ``reaction`` is the
        one the GM picks for it (an NPC; or a player who is away), none =
        NENHUMA. Returns the target's state after it (None if denied)."""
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
            self._lock_session(con, request["session_id"])   # two requests hitting one target
            session = self._session(con, request["session_id"])
            pin = con.execute("SELECT * FROM battle_pins WHERE id=?", (request["pin_id"],)).fetchone()
            target = con.execute("SELECT * FROM battle_pins WHERE id=?", (request["target_pin_id"],)).fetchone()
            name = pin["name"] if pin else "?"
            if request["kind"] == "PERK":
                return self._answer_perk(con, session, request, pin, accept, actor_id)
            if request["kind"] in ("MOVE", "ACTION"):
                # A player's out-of-turn move / action.
                if not accept or pin is None:
                    con.execute(
                        "UPDATE battle_damage_requests SET status='DENIED', resolved_at=?, resolved_by=? WHERE id=?",
                        (_now(), int(actor_id), int(request_id)),
                    )
                    self._touch(con, session["id"], [f"GM denied {name}'s {request['label']} (out of turn)"])
                    return None
                amount = request["total"] if amount is None else int(amount)   # negative = healing, like the roll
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
                verb = "cancelled" if request["kind"] == "ATTACK" else "denied"
                self._touch(con, session["id"], [f"GM {verb} {name}'s {request['label']} on {target_name}"])
                return None
            info = request["payload"].get("reacao") or {}
            if info.get("estado") == "AGUARDANDO":
                # The GM answers for an NPC, or doesn't wait for a player.
                self._do_react(con, session, request, reaction or rx.NENHUMA, counter_key, counter_amount)
                info = request["payload"]["reacao"]
            if amount is None:
                amount = int(info["dano"]) if info.get("estado") == "FEITA" else request["total"]
            return self._apply_hit_request(con, session, request, pin, target, int(amount), actor_id)

    # ------------------------------------------------------ USAR PERK
    def perk_options(self, pin_id, actor_id):
        """The situational research perks this pin's player may ask to use
        now: [{key, name, effect, limit, left}] (left None = no limit)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            pin = self._pin(con, pin_id)
            if not is_admin_role(viewer["role"]) and not self._owns(con, pin, viewer):
                raise PermissionError("Those are someone else's perks.")
            return self._perk_options(con, pin)

    def _perk_options(self, con, pin):
        sheet = self._sheet(con, pin.get("sheet_id"))
        if not sheet:
            return []
        owner = str(sheet.get("owner_discord_id") or "")
        main = main_sheet(con, owner)
        if main is None or int(main["id"]) != int(sheet["id"]):
            return []                                  # research perks live on the main ficha
        nodes = {row["node_key"]: dict(row) for row in con.execute(
            "SELECT node_key, tree, parent_key, tier, name, effect, position FROM research_nodes").fetchall()}
        roots = {node["tree"]: node["name"] for node in nodes.values() if not node["parent_key"]}
        session = self._session(con, pin["session_id"])
        used = self._perk_uses(con, session, owner)
        options = []
        for key, _choice in owner_research(con, owner):
            if key not in nodes or not usable_in_battle(key):
                continue
            limit = use_limit(key)
            options.append({
                "key": key, "name": nodes[key]["name"], "effect": perk_of(key).get("pedido") or nodes[key]["effect"],
                "limit": USE_LABELS.get(limit, ""), "left": None if not limit else max(0, 1 - used.get(key, 0)),
                "tree": nodes[key]["tree"], "tree_name": roots.get(nodes[key]["tree"], ""),
                "tier": int(nodes[key]["tier"] or 0), "position": int(nodes[key]["position"] or 0),
            })
        return sorted(options, key=lambda option: (option["position"], option["name"]))   # skill-tree order

    @staticmethod
    def _perk_uses(con, session, owner):
        """{node_key: approved uses} of this owner's perks that count now:
        this battle (since its START) for '1x por batalha', the operation's
        battles for '1x por operação'."""
        battle_start = BattleService._battle_start(con, session["id"])
        if session.get("operation_id"):
            sessions = [int(row["id"]) for row in con.execute(
                "SELECT id FROM battle_sessions WHERE operation_id=?", (int(session["operation_id"]),)).fetchall()]
        else:
            sessions = [int(session["id"])]
        used = {}
        marks = ",".join("?" for _ in sessions)
        for row in con.execute(
            f"SELECT session_id, created_at, payload_json FROM battle_damage_requests WHERE kind='PERK' "
            f"AND status='ACCEPTED' AND session_id IN ({marks})", sessions,
        ).fetchall():
            payload = _stored(row["payload_json"], dict, {})
            if str(payload.get("owner") or "") != str(owner):
                continue
            key = str(payload.get("node_key") or "")
            # Each request remembers its battle's START event (timestamps
            # have 1 s precision: a new battle started in the same second
            # still counted the old use).
            this_battle = int(row["session_id"]) == int(session["id"]) and                 int(payload.get("battle_start") or 0) == battle_start
            if use_limit(key) == "operacao" or this_battle:
                used[key] = used.get(key, 0) + 1
        return used

    @staticmethod
    def _battle_start(con, session_id):
        """Id of this session's latest START event (0 = none)."""
        row = con.execute("SELECT MAX(id) AS id FROM battle_events WHERE session_id=? AND kind='START'",
                          (int(session_id),)).fetchone()
        return int(row["id"] or 0) if row else 0

    def request_perk(self, pin_id, node_key, note, actor_id):
        """USAR PERK: a player asks the GM to use a situational perk (any
        time in the battle: many are reactions). The GM's own use is
        approved at once. Returns {pending, request_id}."""
        note = " ".join(str(note or "").split())[:200]
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            admin = is_admin_role(viewer["role"])
            pin = self._locked_pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            if not admin and not self._owns(con, pin, viewer):
                raise PermissionError("You can only use your own perks.")
            if session["status"] != "BATTLE":
                raise ValueError("Perks are used during a battle.")
            if not admin:
                self._require_view(con, session, viewer)
            option = next((item for item in self._perk_options(con, pin) if item["key"] == str(node_key)), None)
            if option is None:
                raise ValueError("That perk isn't researched by this character (or isn't one you ask for).")
            if option["left"] == 0:
                raise ValueError(f"{option['name']} was already used ({option['limit']}).")
            sheet = self._sheet(con, pin.get("sheet_id"))
            payload = {"node_key": option["key"], "note": note, "effect": option["effect"],
                       "owner": str(sheet.get("owner_discord_id") or ""),
                       "battle_start": self._battle_start(con, session["id"])}
            request_id = self._insert_request(con, session["id"], pin, pin["id"], viewer["id"], "PERK",
                                              option["name"], "", "quantitativo", [], 0, payload)
            if admin:
                request = self._pack_request(con.execute(
                    "SELECT * FROM battle_damage_requests WHERE id=?", (request_id,)).fetchone())
                self._answer_perk(con, session, request, pin, True, viewer["id"])
                return {"pending": False, "request_id": request_id}
            events = [] if pin["hidden"] else [f"{pin['name']} asks to use {option['name']} (waiting for the GM)"]
            self._touch(con, session["id"], events)
            return {"pending": True, "request_id": request_id}

    def _answer_perk(self, con, session, request, pin, accept, actor_id):
        name = pin["name"] if pin else "?"
        if accept and pin is not None:
            # Two requests for a "1x" perk: only the first approval counts.
            option = next((item for item in self._perk_options(con, dict(pin))
                           if item["key"] == request["payload"].get("node_key")), None)
            if option is not None and option["left"] == 0:
                accept = False
        status = "ACCEPTED" if accept and pin is not None else "DENIED"
        con.execute("UPDATE battle_damage_requests SET status=?, resolved_at=?, resolved_by=? WHERE id=?",
                    (status, _now(), int(actor_id), int(request["id"])))
        note = request["payload"].get("note") or ""
        if status == "DENIED":
            self._touch(con, session["id"], [f"GM denied {name}'s perk {request['label']}"])
            return None
        events = [f"{name} uses {request['label']}" + (f": {note}" if note else "") + " (approved by the GM)"]
        if not pin["hidden"]:
            self._event(con, session["id"], "PERK", name=name, perk=request["label"],
                        effect=request["payload"].get("effect") or "", note=note)
        self._touch(con, session["id"], events)
        return "APPROVED"

    # ------------------------------------------------- !perk on Discord
    def _discord_pin(self, con, discord_id):
        """(session, pin) of this Discord user's main-ficha pin in a live
        battle of the open operation, or (None, None)."""
        operation_id = self._active_operation_id(con)
        if not operation_id:
            return None, None
        for row in con.execute(
            "SELECT * FROM battle_sessions WHERE status='BATTLE' AND operation_id=? ORDER BY id DESC",
            (operation_id,),
        ).fetchall():
            session = dict(row)
            for pin in self._pins(con, session["id"]):
                if pin.get("sheet_id") and self._mention(con, pin) == discord_id and self._perk_options(con, pin):
                    return session, pin
        return None, None

    def discord_perks(self, discord_id):
        """``!perk``: the player's research as a skill tree and the perks they
        may use now. {name, nodes: [{key, tree, parent, tier, name, effect,
        done, choice, kind}], battle: None | {title, pin, options}}; None for
        a Discord user with no LSH account."""
        discord_id = str(discord_id or "").strip()
        with self.db.connect() as con:
            user = con.execute("SELECT id, display_name FROM users WHERE discord_id=? AND active=1",
                               (discord_id,)).fetchone() if discord_id else None
            if not user:
                return None
            done = dict(owner_research(con, discord_id))
            nodes = []
            for row in con.execute("SELECT * FROM research_nodes ORDER BY position, node_key").fetchall():
                key = row["node_key"]
                perk = perk_of(key)
                kind = "USAR" if usable_in_battle(key) else perk.get("tipo", AUTO)
                nodes.append({"key": key, "tree": row["tree"], "parent": row["parent_key"], "tier": int(row["tier"]),
                              "name": row["name"], "effect": row["effect"], "done": key in done,
                              "choice": done.get(key, ""), "kind": kind,
                              "limit": USE_LABELS.get(use_limit(key), "")})
            session, pin = self._discord_pin(con, discord_id)
            battle = None
            if pin is not None:
                battle = {"title": session["title"], "pin": pin["name"], "options": self._perk_options(con, pin)}
            return {"name": user["display_name"], "nodes": nodes, "battle": battle}

    def request_perk_for_discord(self, discord_id, node_key, note=""):
        """``!perk`` menu: the same request as the app's ✨ USAR PERK."""
        discord_id = str(discord_id or "").strip()
        with self.db.connect() as con:
            user = con.execute("SELECT id FROM users WHERE discord_id=? AND active=1",
                               (discord_id,)).fetchone() if discord_id else None
            if not user:
                raise ValueError("Ligue sua conta do LSH primeiro (!vincular).")
            _session, pin = self._discord_pin(con, discord_id)
        if pin is None:
            raise ValueError("Você não está numa batalha agora (ou sua ficha principal ★ não está nela).")
        result = self.request_perk(pin["id"], node_key, note, int(user["id"]))
        return {**result, "pin": pin["name"]}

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
        """(label, expr, modo) of a condition's save for this pin (with the
        research bonus against conditions)."""
        label, expr, modo = self._save_dice_plain(con, pin, save)
        bonus = int(self._perks(con, pin).get("condicao_teste") or 0)
        # Anticorpos: an ally next to you with it gives you +3 too (not if you
        # have it yourself: yours is already in condicao_teste).
        if not self._perks(con, pin).get("aura_condicao"):
            bonus += max([int(self._perks(con, other).get("aura_condicao") or 0)
                          for other in self._allies_around(con, pin)] or [0])
        return label, expr + (f"+{bonus}" if bonus else ""), modo

    def _save_dice_plain(self, con, pin, save):
        if save["dados"] in ATTRIBUTES:
            sheet = self._sheet(con, pin.get("sheet_id"))
            if sheet:
                return dice_for(ficha_data(sheet["data_json"]), save["dados"])
            return ATTRIBUTE_LABELS[save["dados"]], "1d20", "quantitativo"
        expr = save["dados"]
        if has_attribute_terms(expr):            # '1d20+VIGOR': this pin's VIGOR
            sheet = self._sheet(con, pin.get("sheet_id"))
            expr = resolve_attributes(expr, ficha_data(sheet["data_json"])["atributos"] if sheet else None)
        return save["dados"], expr, "quantitativo"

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
        con.execute("UPDATE battle_pins SET reactions_used=0 WHERE id=?", (int(pin_id),))   # its reaction is back
        # It's this pin's turn now: a move it asked for out of turn is moot
        # (it walks itself; accepting it later would be a free extra move).
        con.execute(
            "UPDATE battle_damage_requests SET status='EXPIRED', resolved_at=? "
            "WHERE pin_id=? AND kind='MOVE' AND status='PENDING'", (_now(), int(pin_id)),
        )
        self._regen_fv(con, session_id, pin, events)
        self._aura_heal(con, session_id, pin, events)
        self._effects_on_turn_start(con, session_id, pin, events)
        for entry in clean_conditions(_stored(pin.get("conditions_json"), list, [])):
            config = entry.get("custom")
            if not config or config["efeito"] == "NENHUM":
                continue
            amount, rolled = int(config["fixo"]), []
            pin = self._pin(con, pin_id)
            if config["dados"]:
                # '1d4+VIGOR': the attributes of the one who has the condition.
                _hp, _max_hp, owner = self._live_hp(con, pin)
                rolled, value = rolar_expr(config["dados"], config["modo"], self.rng,
                                           attributes=(owner or {}).get("atributos"))
                amount += int(value)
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

    def _allies_around(self, con, pin):
        """The other pins of the same side standing next to ``pin``."""
        found = []
        for other in self._pins(con, pin["session_id"]):
            if other["id"] == pin["id"] or rx.side(other["kind"]) != rx.side(pin["kind"]):
                continue
            if max(abs(int(other["grid_x"]) - int(pin["grid_x"])), abs(int(other["grid_y"]) - int(pin["grid_y"]))) == 1:
                found.append(other)
        return found

    def _aura_heal(self, con, session_id, pin, events):
        """Aura de Regeneração: an ally next to you heals at its turn start."""
        heal, healer = 0, None
        for other in self._allies_around(con, pin):
            amount = int(research_bonus(self._defender_data(con, other) or {}).get("aura_cura") or 0)
            hp, _max_hp, _data = self._live_hp(con, other)
            if amount > heal and hp > 0:
                heal, healer = amount, other
        if not heal:
            return
        hp, max_hp, _data = self._live_hp(con, pin)
        if hp <= 0 or hp >= max_hp:
            return
        before, after, _hp, _max = self._set_hp(con, pin, min(max_hp, hp + heal))
        if not pin["hidden"]:
            events.append(f"{pin['name']} heals {heal} (Aura de Regeneração of {healer['name']})")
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
        amount += int(research_bonus(data).get("regen_fv") or 0)      # Metabolismo Otimizado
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
        lowest, _highest = fv_cost_range(cost_text, data["atributos"])
        cheaper = int(research_bonus(data).get("custo_poder") or 0) if self._category(data, key) == "poder" else 0
        if cheaper and lowest > 0:
            lowest = max(1, lowest - cheaper)       # Redução de Desperdício / de Custo
        if have < lowest:
            raise ValueError(f"Not enough FV for {key}: it costs {cost_text} and {pin['name']} has {have}.")
        details, cost = rolar_expr(cost_text, "quantitativo", self.rng, attributes=data["atributos"])
        cost = max(0, int(cost))
        if cheaper and cost > 0:
            cost = max(1, cost - cheaper)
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
            pin = self._locked_pin(con, pin_id)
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
            "SELECT grid_x, grid_y, sheet_id FROM battle_pins WHERE session_id=? AND kind='PLAYER' AND hidden=0",
            (int(session_id),),
        ).fetchall():
            radius = VISION_RADIUS
            if pin["sheet_id"]:
                sheet = con.execute("SELECT data_json FROM character_sheets WHERE id=?",
                                    (int(pin["sheet_id"]),)).fetchone()
                if sheet:
                    radius += int(research_bonus(ficha_data(sheet["data_json"])).get("visao_nevoa") or 0)
            fog["revealed"] |= {f"{x},{y}" for x, y in vision_cells((int(pin["grid_x"]), int(pin["grid_y"])),
                                                                     cols, rows, tiles, radius)}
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
            con.execute("UPDATE battle_pins SET reactions_used=0, flags_json='{}' WHERE session_id=?",
                        (int(session["id"]),))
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
        openers = self._round_one_openers(con, pins)
        if openers:
            first = openers[0]          # Resposta Instantânea: acts first in round 1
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

    def _lock_session(self, con, session_id):
        """PostgreSQL: one change at a time for this battle."""
        if getattr(self.db, "is_postgres", False):
            con.execute("SELECT id FROM battle_sessions WHERE id=? FOR UPDATE", (int(session_id),))

    def _locked_pin(self, con, pin_id):
        """The pin, read again once its battle is locked (PostgreSQL). HP, FV
        and conditions are read, changed and written back: two changes at the
        same moment (an enemy's hit and the player's own -1 VIDA, two GM
        screens) kept only one of them."""
        pin = self._pin(con, pin_id)
        if getattr(self.db, "is_postgres", False):
            self._lock_session(con, pin["session_id"])
            pin = self._pin(con, pin_id)
        return pin

    def _apply_initiative_roll(self, con, session, pin):
        # The last two players rolling at the same moment each saw the other
        # still waiting, so nobody started round 1 and the battle sat there.
        # Rolls now go one at a time per battle (re-read after the lock).
        self._lock_session(con, session["id"])
        session = self._session(con, session["id"])
        pin = self._pin(con, pin["id"])
        if session["status"] != "BATTLE":
            raise ValueError("The battle has not started.")
        if pin["initiative"] is not None:
            raise ValueError(f"{pin['name']} already rolled ({pin['initiative']}).")
        roll = self.rng.randint(1, 20)
        bonus = int(self._perks(con, pin).get("iniciativa") or 0)      # Reflexos Aprimorados
        con.execute("UPDATE battle_pins SET roll=?, initiative=? WHERE id=?", (roll, roll + bonus, int(pin["id"])))
        events = [f"{pin['name']} rolled initiative: {roll}" + (f" +{bonus} = {roll + bonus}" if bonus else "")]
        self._event(con, session["id"], "INITIATIVE", name=pin["name"], roll=roll)
        self._maybe_begin(con, session["id"], events)
        self._touch(con, session["id"], events)
        return roll

    def roll_missing(self, session_id, actor_id):
        """GM: roll for every player who has not rolled yet."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._lock_session(con, session_id)   # a player may be rolling right now
            session = self._session(con, session_id)
            if session["status"] != "BATTLE":
                raise ValueError("Start the battle first.")
            events = []
            for pin in self._pins(con, session_id):
                if pin["initiative"] is None and not pin["hidden"]:
                    roll, initiative = self._roll_pin(con, pin["id"], pin["kind"], pin.get("preset_initiative"))
                    # An enemy with a preset turn value doesn't roll: it used to
                    # say "rolled initiative: None".
                    events.append(f"{pin['name']} rolled initiative: {roll} (by GM)" if roll is not None
                                  else f"{pin['name']} initiative {initiative}")
                    if roll is not None:
                        self._event(con, session_id, "INITIATIVE", name=pin["name"], roll=roll, by_gm=True)
            self._maybe_begin(con, session_id, events)
            self._touch(con, session_id, events)

    def _round_one_openers(self, con, pins):
        """Able pins with Resposta Instantânea, in initiative order."""
        able = self._able_ids(con, pins)
        return [pin["id"] for pin in initiative_order(pins) if pin["id"] in able and
                research_bonus(self._defender_data(con, pin) or {}).get("sempre_primeiro")]

    @staticmethod
    def _able_ids(con, pins):
        """Pins that can take a turn (in the order, not hidden, not down)."""
        able = set()
        for pin in initiative_order(pins):
            if pin["hidden"]:
                continue
            hp, max_hp = int(pin["hp"]), int(pin["max_hp"])
            if pin.get("sheet_id") and con is not None:
                row = con.execute("SELECT data_json FROM character_sheets WHERE id=?",
                                  (int(pin["sheet_id"]),)).fetchone()
                if row:
                    data = ficha_data(row["data_json"])
                    hp, max_hp = data["vida_atual"], data["vida"]
            if pin_state(hp, max_hp) != "DEFEATED":
                able.add(pin["id"])
        return able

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
            # Two GM screens pressing NEXT TURN together must not skip a turn.
            self._lock_session(con, session_id)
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
            openers = self._round_one_openers(con, pins) if new_round == 1 else []
            if openers:
                # Round 1 with Resposta Instantânea: the openers, then everyone
                # else in the usual order (nobody acts twice), then round 2.
                able = self._able_ids(con, pins)
                sequence = openers + [pid for pid in order_ids if pid not in openers and pid in able]
                later = sequence[sequence.index(current) + 1:] if current in sequence else []
                if later:
                    following = later[0]
                else:
                    following = self._next_actor(con, pins, None)
                    new_round += 1
                    events.append(f"Round {new_round}")
                    events.extend(self._tick_conditions(con, session_id))
            elif following is not None and current in order_ids:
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
                "UPDATE battle_pins SET initiative=NULL, roll=NULL, turn_origin=NULL, move_left=NULL, move_diag=0, "
                "reactions_used=0, flags_json='{}' WHERE session_id=?",
                (int(session_id),),
            )
            BattleService._expire_requests(con, session_id)
            con.execute("DELETE FROM battle_effects WHERE session_id=?", (int(session_id),))
            events = ["Battle ended"]
            if session["status"] == "BATTLE":
                self._event(con, session_id, "END", title=session["title"],
                            rounds=int(session["battle_round"] or 0),
                            report=self._battle_report(con, session_id))
                self._heal_after_battle(con, session_id, events)
            self._touch(con, session_id, events)

    def _heal_after_battle(self, con, session_id, events):
        """Recuperação Acelerada / Eficiência Regenerativa: ficha pins heal
        their dice when the battle ends (up to their max VIDA)."""
        for pin in self._pins(con, session_id):
            sheet = self._sheet(con, pin.get("sheet_id"))
            if not sheet:
                continue
            data = ficha_data(sheet["data_json"])
            heal = research_bonus(data).get("cura_fim")
            if not heal or int(data["vida_atual"]) >= int(data["vida"]):
                continue
            details, amount = rolar_expr(heal[1], "quantitativo", self.rng, attributes=data["atributos"])
            before = int(data["vida_atual"])
            after = min(int(data["vida"]), before + max(0, int(amount)))
            if after > before:
                self._write_sheet_vida(con, pin["sheet_id"], after)
                con.execute("UPDATE battle_pins SET hp=? WHERE id=?", (after, int(pin["id"])))
                if not pin["hidden"]:
                    events.append(f"{pin['name']} recovers {after - before} VIDA after the battle "
                                  f"({heal[1]}: {', '.join(str(d) for d in details)})")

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
                # Healing (a negative amount) is not "damage dealt": it used
                # to be subtracted from the healer's total.
                damage[name] += max(0, int(payload.get("total") or 0))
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
                        "move_diag=0, reactions_used=0, flags_json='{}' WHERE session_id=?", (row["id"],))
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

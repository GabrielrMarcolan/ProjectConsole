"""Battle board rules (11.0.20): what a battle map shows and allows, with no
Qt and no database, so the PC board (qt_session.BattleBoard) and the phone
service (BattleService.reach / preview) answer the same.

Every function takes the battle state as ``BattleService.session_state``
returns it for the viewer (fog and hidden pins already applied), or a
``View`` (what the PC board holds right now, with its local changes), plus a
pin (dict or id), an attack spec (an ability for ``targeting``) and a cell.
Movement and aiming themselves are ``battle.reachable_cells`` and
``targeting.target_tiles`` / ``resolve``: the same code the server runs."""
from __future__ import annotations

try:
    from .battle import DEFAULT_SPEED, movement_blockers, parse_cell, reachable_cells
    from .targeting import BLOCKING_TILES, Board, clean_ability, effect_cells, resolve, target_tiles
except ImportError:
    from battle import DEFAULT_SPEED, movement_blockers, parse_cell, reachable_cells
    from targeting import BLOCKING_TILES, Board, clean_ability, effect_cells, resolve, target_tiles

# A custom die without an attack shape is still aimed on the map: a click
# on someone (any distance, over walls), then it rolls on them.
PICK_SOMEONE = {"tipo": "PROJETIL", "mira": "ALVO", "alcance": 60, "alcance_min": 1, "trajetoria": "ARCO",
                "colisao": "IGNORA", "aoe": "UNICO", "raio": 0}
NPC_KEY = "npc:"          # preview key of the GM's saved NPC attack number N: "npc:N"


class View:
    """What the rules need from a battle state."""

    __slots__ = ("cols", "rows", "tiles", "pins", "effects", "phase", "current_turn", "admin")

    def __init__(self, cols, rows, tiles=None, pins=(), effects=(), phase="SETUP", current_turn=None, admin=False):
        self.cols, self.rows = int(cols), int(rows)
        self.tiles = tiles if tiles is not None else {}
        self.pins = pins if isinstance(pins, list) else list(pins or [])
        self.effects = effects if isinstance(effects, list) else list(effects or [])
        self.phase = phase
        self.current_turn = current_turn
        self.admin = bool(admin)


def view_of(state):
    """A ``View`` of a session_state answer (read the way BattleBoard.set_state reads it)."""
    if isinstance(state, View):
        return state
    session = state["session"]
    battle = session.get("status") == "BATTLE"
    return View(
        session["grid_cols"], session["grid_rows"], dict(session.get("tiles") or {}),
        list(state.get("pins") or []), list(session.get("effects") or []),
        session.get("phase") or ("BATTLE" if battle else "SETUP"),
        session.get("turn_pin_id") if battle else None, bool(state.get("admin")),
    )


def find_pin(state, pin):
    """The pin on the board (``pin`` is an id or a pin dict); None when it isn't there."""
    if pin is None or isinstance(pin, dict):
        return pin
    return next((item for item in view_of(state).pins if item["id"] == pin), None)


# ------------------------------------------------------------------ movement
def can_move(pin, admin):
    """May this viewer drag the pin? The GM any; a player their own PLAYER pin."""
    if pin.get("carried_by") is not None:
        return False                  # 10.23: carried: it rides on the carrier (DROP / GET DOWN first)
    return bool(admin) or bool(pin.get("own") and pin.get("kind") == "PLAYER")


def move_budget(pin, on_turn):
    """Blocks the pin may still walk: what's left of its turn, else its speed."""
    speed = pin.get("move_speed")
    speed = DEFAULT_SPEED if speed is None else int(speed)
    if on_turn and pin.get("move_left") is not None:
        return max(0, int(pin["move_left"]))
    return speed


def barrier_cells(state):
    """Cells under a live BARREIRA."""
    return {(int(x), int(y)) for effect in view_of(state).effects if effect.get("kind") == "BARREIRA"
            for x, y in effect.get("cells") or []}


def walk_tiles(state):
    """Tiles for movement: live barriers count as walls."""
    view = view_of(state)
    tiles = dict(view.tiles)
    for x, y in barrier_cells(view):
        tiles[f"{x},{y}"] = "WALL"
    return tiles


def reach_for(state, pin, with_parity=False):
    """(turn start cell, {cell: cost}) measured from where the pin is now,
    with the blocks it has left (same rule as the server: every 2nd
    diagonal of the turn costs 2). ``with_parity`` -> {cell: (cost, parity)}."""
    view = view_of(state)
    pin = find_pin(view, pin)
    on_turn = pin["id"] == view.current_turn
    start = parse_cell(pin.get("turn_origin")) if on_turn else None
    here = (int(pin["grid_x"]), int(pin["grid_y"]))
    blockers, occupied = movement_blockers(view.pins, pin)
    return start or here, reachable_cells(
        here, move_budget(pin, on_turn), view.cols, view.rows,
        walk_tiles(view), blockers, occupied,
        diagonal_parity=int(pin.get("move_diag") or 0) if on_turn else 0, with_parity=with_parity,
        free_terrain=bool(pin.get("free_terrain")),
    )


def range_pin(state, selected_pin=None):
    """The pin whose movement range is shown: the selected pin you may
    move, else your own pin while it's your turn (None outside the battle)."""
    view = view_of(state)
    if view.phase != "BATTLE":
        return None
    by_id = {pin["id"]: pin for pin in view.pins}
    selected = by_id.get(selected_pin)
    if selected and can_move(selected, view.admin) and selected.get("state") != "DEFEATED":
        return selected
    current = by_id.get(view.current_turn)
    if current and current.get("own") and current.get("carried_by") is None:
        return current
    return None


def move_verdict(state, pin, cell):
    """What dropping ``pin`` on ``cell`` (None: off the map) does, by the
    board's rule (the server checks again): ("MOVE", ""), ("REQUEST", "")
    a player's move out of their turn (the GM decides), ("WAIT", "") out of
    turn onto a wall / barrier (nothing happens), ("TOO_FAR", message) or
    ("BLOCKED", "") a wall / closed door / off the map."""
    view = view_of(state)
    pin = find_pin(view, pin)
    start = (int(pin["grid_x"]), int(pin["grid_y"]))
    cell = (int(cell[0]), int(cell[1])) if cell is not None else None
    if not view.admin and view.phase == "BATTLE" and cell is not None and cell != start:
        if pin["id"] != view.current_turn:
            if view.tiles.get(f"{cell[0]},{cell[1]}") not in BLOCKING_TILES and cell not in barrier_cells(view):
                return "REQUEST", ""
            return "WAIT", ""
        if cell not in reach_for(view, pin)[1]:
            left = move_budget(pin, True)
            return "TOO_FAR", f"TOO FAR // {left} of {int(pin.get('move_speed') or 0)} blocks left this turn"
    if cell is None or view.tiles.get(f"{cell[0]},{cell[1]}") in BLOCKING_TILES:
        return "BLOCKED", ""
    return "MOVE", ""


# ------------------------------------------------------------------- aiming
def engine_board(state):
    """The targeting engine's board: hidden pins never count, barriers are walls."""
    view = view_of(state)
    pins = [pin for pin in view.pins if not pin.get("hidden")]
    return Board(view.cols, view.rows, view.tiles, pins, barrier_cells(view))


def _origin(caster):
    return int(caster["grid_x"]), int(caster["grid_y"])


def target_cells(state, caster, spec, empty_ok=False, board=None):
    """(valid, blocked) tiles of ``caster``'s ability (``empty_ok``: an ALVO
    attack may aim at an empty tile too: a guess)."""
    caster = find_pin(state, caster)
    if caster is None:
        return set(), set()
    return target_tiles(_origin(caster), spec, board or engine_board(state), caster, empty_ok=empty_ok)


def preview(state, caster, spec, aim, board=None):
    """targeting.resolve for the aimed tile (None without a caster or an aim)."""
    caster = find_pin(state, caster)
    if caster is None or aim is None:
        return None
    return resolve(_origin(caster), spec, (int(aim[0]), int(aim[1])), board or engine_board(state), caster,
                   ignore_range=False, empty_ok=True)


def area_targets(state, caster, spec, aim):
    """Pins the aimed ability would hit right now."""
    shot = preview(state, caster, spec, aim)
    return list(shot["hits"]) if shot and shot["ok"] else []


def can_fire_at(state, caster, spec, cell, valid=None, fire_tiles=None):
    """A tile the attack may be fired at: one lit up, or (10.22) an empty
    tile in range and in sight (a guess: someone hidden may be there).
    ``valid`` / ``fire_tiles``: the two tile sets already worked out."""
    caster = find_pin(state, caster)
    if caster is None or not clean_ability(spec):
        return False
    cell = (int(cell[0]), int(cell[1]))
    if valid is None:
        valid = target_cells(state, caster, spec)[0]
    if cell in valid:
        return True
    if fire_tiles is None:
        fire_tiles = target_cells(state, caster, spec, empty_ok=True)[0]
    return cell in fire_tiles


def fire_reason(state, caster, spec, cell):
    """'' when the attack may be fired at ``cell``, else why not (player-facing)."""
    if can_fire_at(state, caster, spec, cell):
        return ""
    shot = preview(state, caster, spec, cell)
    if shot is not None and shot["error"]:
        return shot["error"]
    return "That tile can't be aimed at."


def pick_target(state, caster, cell):
    """A die without an attack shape: the pin clicked on (not the caster, not
    one down, never a hidden one), else None (an empty tile: a guess)."""
    caster = find_pin(state, caster) or {}
    picked = [other for other in engine_board(state).pins_at((int(cell[0]), int(cell[1])))
              if other["id"] != caster.get("id") and other.get("state") != "DEFEATED"]
    return picked[0]["id"] if picked else None


def attack_spec(pin, key, admin=False):
    """What ``key`` aims on the map for ``pin`` (as the PC's attack panel
    picks it): the die's attack shape from the state, PICK_SOMEONE for a die
    without one, or (GM) "npc:N" for the pin's saved NPC attack N."""
    key = str(key or "")
    attacks = pin.get("attacks") or {}
    if key in attacks and clean_ability(attacks[key]):
        return attacks[key]
    if key in (pin.get("custom_dice") or ()):
        return PICK_SOMEONE
    if admin and key.startswith(NPC_KEY):
        saved = pin.get("npc_attacks") or []
        try:
            index = int(key[len(NPC_KEY):])
        except ValueError:
            index = -1
        if 0 <= index < len(saved):
            return saved[index].get("ataque") or PICK_SOMEONE
    raise ValueError("Unknown attack for that pin.")


# --------------------------------------------------------------------- JSON
def _cells(cells):
    return sorted([int(x), int(y)] for x, y in cells)


def reach_json(state, pin):
    """The movement range of ``pin`` as plain JSON (the phone draws it)."""
    view = view_of(state)
    pin = find_pin(view, pin)
    origin, reach = reach_for(view, pin)
    shown = range_pin(view, pin["id"])
    return {
        "pin_id": pin["id"],
        "origin": [int(origin[0]), int(origin[1])],
        "cells": sorted([int(x), int(y), int(cost)] for (x, y), cost in reach.items()),
        "budget": move_budget(pin, pin["id"] == view.current_turn),
        "speed": int(pin.get("move_speed") if pin.get("move_speed") is not None else DEFAULT_SPEED),
        "on_turn": pin["id"] == view.current_turn,
        "movable": can_move(pin, view.admin),
        "shown": bool(shown is not None and shown["id"] == pin["id"]),
        "blocked": _cells(barrier_cells(view)),
    }


def preview_json(state, caster, spec, aim=None):
    """The aim of ``caster``'s ability as plain JSON: the tiles to light up
    (valid / blocked / fire = where a tap fires) and, with an aim, the shot
    (path, area, hits, chain, lasting tiles) and whether it may fire there."""
    view = view_of(state)
    caster = find_pin(view, caster)
    board = engine_board(view)
    valid, blocked = target_cells(view, caster, spec, board=board)
    fire_tiles = target_cells(view, caster, spec, empty_ok=True, board=board)[0]
    ability = clean_ability(spec)
    answer = {
        "pin_id": caster["id"] if caster else None,
        "ability": ability,
        "valid": _cells(valid), "blocked": _cells(blocked), "fire": _cells(fire_tiles),
        "aim": None, "shot": None, "can_fire": False, "reason": "", "target": None,
    }
    if aim is None or caster is None:
        return answer
    aim = (int(aim[0]), int(aim[1]))
    answer["aim"] = [aim[0], aim[1]]
    shot = preview(view, caster, spec, aim, board=board)
    answer["can_fire"] = can_fire_at(view, caster, spec, aim, valid=valid, fire_tiles=fire_tiles)
    answer["reason"] = "" if answer["can_fire"] else fire_reason(view, caster, spec, aim)
    if ability and ability.get("mira") == "ALVO":
        answer["target"] = pick_target(view, caster, aim)
    ok = bool(shot["ok"])
    answer["shot"] = {
        "ok": ok, "error": shot["error"],
        "path": [list(cell) for cell in shot["path"]],
        "impact": list(shot["impact"]) if shot["impact"] else None,
        "area": _cells(shot["area"]), "swept": _cells(shot.get("swept") or ()),
        "chain": [[list(here), list(there)] for here, there in shot["chain"]],
        "hits": [{"id": pin["id"], "name": pin.get("name")} for pin in shot["hits"]] if ok else [],
        "lasting": _cells(effect_cells(shot, board)) if ok else [],
        "lobbed": bool(ability) and ability["trajetoria"] == "ARCO",
        "placement": bool(ability) and ability["tipo"] == "COLOCACAO",
        "effect": ability["efeito"] if ability and ability["duracao"] else None,
    }
    return answer

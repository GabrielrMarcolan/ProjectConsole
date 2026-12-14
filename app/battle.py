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
    from .perks import (
        AUTO, TEST_BONUS, USE_LABELS, is_direct, is_target_perk, perk_of, usable_in_battle, use_limit,
        use_spec,
    )
    from . import reactions as rx
except ImportError:
    from perks import (
        AUTO, TEST_BONUS, USE_LABELS, is_direct, is_target_perk, perk_of, usable_in_battle, use_limit, use_spec,
    )
    import reactions as rx

try:
    from .database import is_admin_role
    from .targeting import BLOCKING_TILES, Board, affectable, deals_damage_now, effect_cells, line as cells_between, resolve
    from .fichas import (
        ATTRIBUTE_LABELS, ATTRIBUTES, MAX_MOVEMENT, MODES,
        base_movement, clean_attack, clean_fv_cost, cost_note, cost_range, dice_for,
        ficha_data as _sheet_data, movement_of, roll_cost, with_punch, without_builtins, is_builtin,
        equipped_bonus,
        normalize_ficha, rolar_expr, roll_text, ATTRIBUTE_NAMES, has_attribute_terms, resolve_attributes,
        research_bonus, main_sheet, owner_research, DEFAULT_ACERTO, attack_info, attribute_expr, tidy_expr,
        item_resistance, clean_on_hit, check_on_hit, CONDITION_PRESETS as FICHA_CONDITION_PRESETS,
    )
except ImportError:
    from database import is_admin_role
    from targeting import BLOCKING_TILES, Board, affectable, deals_damage_now, effect_cells, line as cells_between, resolve
    from fichas import (
        ATTRIBUTE_LABELS, ATTRIBUTES, MAX_MOVEMENT, MODES,
        base_movement, clean_attack, clean_fv_cost, cost_note, cost_range, dice_for,
        ficha_data as _sheet_data, movement_of, roll_cost, with_punch, without_builtins, is_builtin,
        equipped_bonus,
        normalize_ficha, rolar_expr, roll_text, ATTRIBUTE_NAMES, has_attribute_terms, resolve_attributes,
        research_bonus, main_sheet, owner_research, DEFAULT_ACERTO, attack_info, attribute_expr, tidy_expr,
        item_resistance, clean_on_hit, check_on_hit, CONDITION_PRESETS as FICHA_CONDITION_PRESETS,
    )


def ficha_data(text):
    """10.22: the battle's view of a ficha: the ficha plus the standard punch
    (Soco) every ficha has. ``_saved`` takes it out again before a write."""
    return with_punch(_sheet_data(text))


def _saved(data):
    return json.dumps(without_builtins(data), ensure_ascii=False)


PIN_KINDS = ("PLAYER", "ALLY", "ENEMY")
# 10.22: carrying someone (order.txt): piggyback (COSTAS, the carried one
# behind) or princess (COLO, in front, the hands busy: no weapon, no punch).
# The carrier walks fewer blocks, less of a problem the more VIGOR:
# COSTAS -(4 - VIGOR), COLO -(5 - VIGOR), never under 1 block.
CARRY_MODES = {"COSTAS": "piggyback", "COLO": "princess"}
CARRY_WEIGHT = {"COSTAS": 4, "COLO": 5}


def carry_penalty(mode, vigor):
    """Blocks the carrier loses per turn."""
    return max(0, CARRY_WEIGHT.get(mode, 4) - max(0, int(vigor or 0)))
MAX_NPC_ATTACKS = 12
ATTACK_CHANGED = "That attack changed on the PC. Reopen the pin."
NPC_CATEGORIES = ("fisico", "arma", "poder")


def clean_npc_attacks(value):
    """The GM's saved attacks of a pin: [{nome, acerto, dano, categoria,
    ataque}] -- ACERTO / DANO are rolls or numbers (checked), ``ataque`` an
    optional shape for the targeting engine. Raises ValueError."""
    if value in (None, ""):
        return []
    if isinstance(value, str):
        value = _stored(value, list, [])
    if not isinstance(value, list):
        raise ValueError("The attacks must be a list.")
    cleaned, names = [], set()
    for raw in value:
        if not isinstance(raw, dict):
            continue
        name = " ".join(str(raw.get("nome") or "").split())[:30]
        if not name:
            raise ValueError("Every attack needs a name.")
        if name.lower() in names:
            raise ValueError(f"Two attacks are called {name}.")
        names.add(name.lower())
        acerto = str(raw.get("acerto") or "").replace(" ", "") or DEFAULT_ACERTO
        dano = str(raw.get("dano") or "").replace(" ", "")
        if not dano:
            raise ValueError(f"{name}: type its DANO (a number or a roll like 2d6+1).")
        for label, expr in (("ACERTO", acerto), ("DANO", dano)):
            try:
                rolar_expr(expr, "quantitativo", random.Random(0))
            except ValueError as exc:
                raise ValueError(f"{name} {label}: {exc}") from exc
        category = str(raw.get("categoria") or "fisico").lower()
        entry = {"nome": name, "acerto": acerto, "dano": dano,
                 "categoria": category if category in NPC_CATEGORIES else "fisico"}
        shape = clean_attack(raw.get("ataque")) if isinstance(raw.get("ataque"), dict) else None
        if shape:
            entry["ataque"] = shape
        try:
            on_hit = clean_on_hit(raw.get("condicao"))      # 10.17: what it leaves on whoever it hits
        except ValueError as exc:
            raise ValueError(f"{name} {exc}") from exc
        if on_hit:
            entry["condicao"] = on_hit
        cleaned.append(entry)
    if len(cleaned) > MAX_NPC_ATTACKS:
        raise ValueError(f"At most {MAX_NPC_ATTACKS} attacks on one pin.")
    return cleaned
# Step 9: research used inside a reaction (1x por batalha each).
REACTION_PERKS = {"neu_instintiva": "Reação Instintiva", "neu_calculo": "Cálculo Instantâneo",
                  "bsh_resistencia": "Pele de Aço"}
# 10.16: conditions the research perks put on the board (they end with the battle).
MARK = "MARCADO"            # Leitura de Campo: +2 ACERTO for the marker's side, no half cover
SUPPRESSION = "SUPRESSÃO"   # Supressão de Características Negativas: ½ damage from one enemy
POISON = "ENVENENADO"
SYMBIOSIS = "SIMBIOSE"     # Simbiose (10.19): half of what the ally takes goes to the one linked
IMMUNE = "IMUNE"           # Imunidade Compartilhada: no new conditions
ADAPTATIONS = ("VISÃO NO ESCURO", "RESPIRA NA ÁGUA", "PELE TÉRMICA", "FILTROS")   # Corpo Adaptável
PERK_CONDITIONS = (MARK, SUPPRESSION, SYMBIOSIS, IMMUNE) + ADAPTATIONS
# Conditions that are not bad (Regeneração de Tecidos / Purgar don't pick them by themselves).
GOOD_CONDITIONS = PERK_CONDITIONS + ("PROTEGIDO", "INSPIRADO", "INVISÍVEL")
FILTER_BONUS = 5


def _plain(text):
    """'Técnica ' -> 'tecnica' (Discord words for an attribute)."""
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text or "").strip().lower())
    return "".join(char for char in text if not unicodedata.combining(char))


def is_poison(name):
    """ENVENENADO, or a condition named after gas / poison (Órgãos Adaptados, FILTROS)."""
    text = str(name or "").upper()
    return text == POISON or any(word in text for word in ("GÁS", "GAS", "VENENO", "TÓXIC", "TOXIC"))
MARK_BONUS = 2
AURA_FV = "1d3"             # Aura de Regeneração, while on: FV paid at the start of each own turn
MAX_TERRAIN_TYPES = 20
CALCULO_BONUS = 3
SECOND_REACTION_FV = 2      # Processamento Acelerado: the 2nd reaction of a round
TILE_TYPES = ("WALL", "COVER", "WATER", "HAZARD", "DOOR", "DOOR_OPEN")   # DOOR = closed (blocks like a wall)
MAX_DOOR = 6         # a door is 1 to 6 cells long
KIND_PRIORITY = {"PLAYER": 0, "ALLY": 1, "ENEMY": 2}
MIN_GRID, MAX_COLS, MAX_ROWS = 4, 40, 30
LOG_LIMIT = 40
# A log line only the GM sees (e.g. an ACERTO a player must not know yet).
GM_ONLY = "🔒 "
MAX_CONDITIONS = 6
MAX_BACKGROUND_BYTES = 3_000_000
MAX_ATTACK_REACH = 40
CONDITION_PRESETS = FICHA_CONDITION_PRESETS       # (one list, in fichas.py: ON HIT checks names against it)


DEFAULT_SPEED = 5  # blocks per turn of a pin without a ficha (enemies, NPCs)
MAX_AURA_REACH = 3  # the farthest a healing aura looks for allies (Aura de Regeneração: 2)
CONDITION_EFFECTS = ("DANO", "CURA", "NENHUM")
MAX_CONDITION_TYPES = 60
DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
VISION_RADIUS = 3  # fog clears by itself this far around player pins
MOVE_COST = {"WATER": 2}
DIFFICULT_COST = 2          # 10.16: the GM's own terrains (LAMA, GELO...) are difficult, like water


def tile_move_cost(tile):
    """Blocks one step onto ``tile`` costs: 1, 2 on WATER and on any terrain
    the GM made (TERRAIN TYPES)."""
    if not tile:
        return 1
    if tile in MOVE_COST:
        return MOVE_COST[tile]
    return 1 if tile in TILE_TYPES else DIFFICULT_COST


def clean_terrain_name(name):
    """A GM terrain's name: letters, digits, spaces and - (upper case, 2-20).
    Raises ValueError."""
    text = " ".join(str(name or "").split()).upper()
    if not 2 <= len(text) <= 20:
        raise ValueError("A terrain's name has 2 to 20 letters.")
    if not all(char.isalnum() or char in " -" for char in text):
        raise ValueError("A terrain's name uses only letters, numbers, spaces and -.")
    if text in TILE_TYPES + ("FLOOR", "FOG_REVEAL", "FOG_COVER", "HALF COVER"):
        raise ValueError(f"{text} is a built-in tile.")
    return text


def clean_color(value):
    """'#a1b2c3' (a terrain's colour). Raises ValueError."""
    text = str(value or "").strip().lower()
    if len(text) == 7 and text[0] == "#" and all(char in "0123456789abcdef" for char in text[1:]):
        return text
    raise ValueError("Pick a colour like #6b8e23.")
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
                    with_parity=False, free_terrain=False):
    """Movement range: {(x, y): cost} a pin can reach from ``origin`` with
    ``speed`` points. 8 directions, 1 point per straight step (WATER costs
    2, but 1 with ``free_terrain``: Adaptação Orgânica). Diagonals alternate 1 / 2 points (the 2nd, 4th... diagonal of the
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
                if tile in BLOCKING_TILES:
                    continue
                diagonal = bool(dx and dy)
                if diagonal and tiles.get(f"{x + dx},{y}") in BLOCKING_TILES and tiles.get(f"{x},{y + dy}") in BLOCKING_TILES:
                    continue
                tile_cost = 1 if free_terrain else tile_move_cost(tile)    # Adaptação Orgânica: all 1
                step = cost + tile_cost + (1 if diagonal and parity else 0)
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


def _line_clear(tiles, x0, y0, x1, y1):
    """No wall strictly between the two cells (sampled along the line)."""
    steps = 2 * max(abs(x1 - x0), abs(y1 - y0))
    for index in range(1, steps):
        t = index / steps
        cell = (int(round(x0 + (x1 - x0) * t)), int(round(y0 + (y1 - y0) * t)))
        if cell not in ((x0, y0), (x1, y1)) and tiles.get(f"{cell[0]},{cell[1]}") in BLOCKING_TILES:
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
        if pin.get("carried_by") is not None and pin.get("carried_by") == mover.get("id"):
            continue                       # 10.23: who you carry rides on your tile, it never blocks you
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


MAX_ORIGIN = 40


def clean_origin(text):
    """A condition's origin typed by the GM ('gás tóxico', 'armadilha'):
    one line, at most 40 characters ('' for none)."""
    return " ".join(str(text or "").split())[:MAX_ORIGIN]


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
        by = entry.get("by")
        if isinstance(by, int) and not isinstance(by, bool) and by > 0:
            item["by"] = by        # the pin that caused it (10.16: an attack that poisons, a perk)
        elif isinstance(entry.get("origem"), str) and entry["origem"].strip():
            item["origem"] = clean_origin(entry["origem"])   # 10.17: the GM's words (a trap, gas, an item)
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
        pin.pop("dnd", None)              # 11.1: what the D&D panel shows the GM
        pin["own"] = False
        if pin.get("kind") == "ENEMY":
            pin.pop("hp", None)
            pin.pop("max_hp", None)
        pins.append(pin)
    visible = {pin["id"] for pin in pins}
    hidden = {pin.get("id") for pin in (state or {}).get("pins", []) if pin.get("hidden")}
    for pin in pins:
        pin["conditions"] = [dict(entry, **({"from": "?"} if entry.get("by") in hidden else {}))
                             for entry in pin.get("conditions") or []]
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
    unseen = {pin.get("name") for pin in (state or {}).get("pins", [])} - {pin.get("name") for pin in pins}
    session["fx"] = [fx for fx in session.get("fx") or []
                     if not ({fx.get("name"), fx.get("target"), fx.get("attacker")} & unseen)]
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

    def _gear(self, con, pin):
        """10.23.1: the bonuses of the pin's ficha's equipped items ({} without one)."""
        sheet = self._sheet(con, (pin or {}).get("sheet_id")) if (pin or {}).get("sheet_id") else None
        return equipped_bonus(ficha_data(sheet["data_json"])) if sheet else {}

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
    def _owns(con, pin, viewer, sheets=None):
        if pin.get("user_id") is not None and int(pin["user_id"]) == int(viewer["id"]):
            return True
        if pin.get("sheet_id") and viewer.get("discord_id"):
            known = (sheets or {}).get(pin["sheet_id"])
            if known is not None:          # 10.24.1: the ficha already read (no query per pin)
                return str(known.get("owner_discord_id") or "") == str(viewer["discord_id"])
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

    # 10.18: what the battle map animates (projectiles, hits, reactions,
    # conditions...). Only these kinds and fields: never an ACERTO a player
    # must not see yet, never a secret roll.
    FX_FIELDS = {
        "DAMAGE": ("name", "target", "label", "total", "state"),
        "REACTION": ("name", "attacker", "reaction", "won", "after"),
        "REACT": ("name", "target"),
        "CONDITION": ("name", "condition", "rounds"),
        "CONDITION_TICK": ("name", "condition", "efeito", "total"),
        "DEFEATED": ("name",),
        "PERK": ("name", "perk"),
        "TURN": ("name", "round"),
        "INITIATIVE": ("name", "roll"),
        "SAVE": ("name", "condition", "passed"),
    }
    FX_LIMIT = 25

    @classmethod
    def _recent_fx(cls, con, session_id):
        kinds = tuple(cls.FX_FIELDS)
        marks = ",".join("?" for _ in kinds)
        found = []
        for row in con.execute(
                f"SELECT id, kind, payload_json FROM battle_events WHERE session_id=? AND kind IN ({marks}) "
                f"ORDER BY id DESC LIMIT {cls.FX_LIMIT}", (int(session_id), *kinds)).fetchall():
            payload = _stored(row["payload_json"], dict, {})
            entry = {"id": int(row["id"]), "kind": row["kind"]}
            entry.update({key: payload[key] for key in cls.FX_FIELDS[row["kind"]] if key in payload})
            found.append(entry)
        return found[::-1]

    @staticmethod
    def _touch(con, session_id, events=()):
        """Bump the version (clients poll it) and append log events (one
        starting with GM_ONLY is kept out of the players' log)."""
        session = con.execute(
            "SELECT log_json FROM battle_sessions WHERE id=?", (int(session_id),)
        ).fetchone()
        log = [str(line) for line in _stored(session["log_json"], list, [])] if session else []
        stamp = datetime.now(timezone.utc).strftime("%H:%M")
        for event in events:
            event = str(event)
            if event.startswith(GM_ONLY):
                log.append(f"{GM_ONLY}{stamp}  {event[len(GM_ONLY):]}")
            else:
                log.append(f"{stamp}  {event}")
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
                if (x, y) not in taken and tiles.get(f"{x},{y}") not in BLOCKING_TILES:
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
        """``cols`` / ``rows`` None keep the stored size (read in this same save: the phone sends only what changed)."""
        def check(width, height):
            if not (MIN_GRID <= width <= MAX_COLS and MIN_GRID <= height <= MAX_ROWS):
                raise ValueError(f"Grid must be {MIN_GRID}-{MAX_COLS} wide and {MIN_GRID}-{MAX_ROWS} tall.")
        if cols is not None and rows is not None:
            check(int(cols), int(rows))
        with self.db.connect() as con:
            self._admin(con, actor_id)
            session = self._session(con, session_id)
            cols = int(session["grid_cols"]) if cols is None else int(cols)
            rows = int(session["grid_rows"]) if rows is None else int(rows)
            check(cols, rows)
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
            (x, y) for x in range(cols) for y in range(rows) if tiles.get(f"{x},{y}") in BLOCKING_TILES}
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
        self._resync_loads(con, session_id)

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
        """Paint many cells in one request (a brush stroke). ``tile``: a
        built-in tile, FLOOR / '' (erase) or one of the GM's TERRAIN TYPES."""
        tile = " ".join(str(tile or "").split()).upper()
        with self.db.connect() as con:
            self._admin(con, actor_id)
            if tile not in TILE_TYPES + ("", "FLOOR") and tile not in {
                    item["name"] for item in self._terrain_types(con)}:
                raise ValueError("Unknown tile type.")
            self._lock_session(con, session_id)          # (a door opened at the same moment kept one of them)
            session = self._session(con, session_id)
            tiles = tiles_of(session["tiles_json"])
            skipped = []
            for x, y in cells:
                x, y = int(x), int(y)
                if not (0 <= x < session["grid_cols"] and 0 <= y < session["grid_rows"]):
                    if strict:
                        raise ValueError("That cell is outside the map.")
                    continue
                if tile in BLOCKING_TILES and self._pin_on(con, session["id"], x, y, 0):
                    # 10.21: a wall painted over a pin walled it in (stuck: it couldn't move out).
                    skipped.append((x, y))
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
            return {"skipped": skipped}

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
            if sheet_ids:
                # 10.24.1: every ficha in one query (it was one per pin: each a round trip to the server)
                for sheet in con.execute(
                        "SELECT * FROM character_sheets WHERE id IN (" + ",".join("?" for _ in sheet_ids) + ")",
                        tuple(int(i) for i in sheet_ids)).fetchall():
                    sheet = dict(sheet)
                    sheets[int(sheet["id"])] = sheet
                sheets = {sheet_id: sheets[int(sheet_id)] for sheet_id in sheet_ids if int(sheet_id) in sheets}
            users = {
                int(row["id"]): row["display_name"]
                for row in con.execute("SELECT id, display_name FROM users").fetchall()
            }
            token_versions = {}
            if sheet_ids:
                try:                    # 10.22: the fichas' pin pictures (fetched only when they change)
                    token_versions = {int(row["sheet_id"]): int(row["version"]) for row in con.execute(
                        "SELECT sheet_id, version FROM sheet_tokens WHERE image_b64<>'' AND sheet_id IN ("
                        + ",".join("?" for _ in sheet_ids) + ")", tuple(int(i) for i in sheet_ids)).fetchall()}
                except Exception:       # (a database from before 10.22)
                    token_versions = {}
            fog = fog_of(session)
            pins = []
            by_id = {int(row["id"]): row for row in rows}
            for pin in rows:
                hp, max_hp, data = self._live_hp(con, pin, sheets)
                pin["hp"], pin["max_hp"] = hp, max_hp
                pin["state"] = pin_state(hp, max_hp)
                pin["hidden"] = bool(pin["hidden"])
                pin["user_name"] = users.get(int(pin["user_id"])) if pin.get("user_id") else None
                pin["own"] = self._owns(con, pin, viewer, sheets)
                pin["token_version"] = token_versions.get(pin.get("sheet_id")) if pin.get("sheet_id") else None
                pin["conditions"] = clean_conditions(_stored(pin.pop("conditions_json", None), list, []))
                saved_attacks = pin.pop("attacks_json", None)
                if admin:
                    try:
                        pin["npc_attacks"] = clean_npc_attacks(saved_attacks)
                    except ValueError:
                        pin["npc_attacks"] = []
                for entry in pin["conditions"]:
                    entry["summary"] = condition_summary(entry.get("custom"), entry.get("rounds"))
                    source = by_id.get(entry.get("by")) if entry.get("by") else None
                    if source is not None:
                        # (a hidden enemy's name stays the GM's)
                        entry["from"] = source["name"] if admin or not source["hidden"] else "?"
                    elif entry.get("origem"):
                        entry["from"] = entry["origem"]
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
                        perks_now = research_bonus(data)
                        # 10.16: the aura switch and Reforço Ósseo's button on the player's panel
                        pin["aura"] = {"on": bool(self._flags(pin).get("aura_on"))} if perks_now.get("aura_cura")                             else None
                        pin["reforco"] = self._reforco_left(con, pin, session)                             if perks_now.get("anula_dano") and session["status"] == "BATTLE" else 0
                        pin["attribute_dice"] = {attr: attribute_expr(data, attr) for attr in ATTRIBUTES}
                        pin["attacks"] = {
                            name: self._boosted_attack(data, name, attack)
                            for name, spec in data["dados"]["custom"].items()
                            if (attack := clean_attack(spec.get("ataque") if isinstance(spec, dict) else None))
                        }
                pin["move_speed"] = self._speed(con, pin, data)
                flags_now = self._flags(pin)
                carry = flags_now.get("carrega")
                pin["carrying"] = {"pin": int(carry["pin"]), "mode": carry.get("modo")} if carry else None
                pin["carried_by"] = flags_now.get("carregado_por")
                pin["following"] = flags_now.get("segue")
                pin["free_terrain"] = bool(data is not None and research_bonus(data).get("terreno_livre"))
                pin["move_left"] = (
                    self._move_budget(con, session, pin)
                    if session["status"] == "BATTLE" and session.get("turn_pin_id") == pin["id"] else None
                )
                pin["move_diag"] = int(pin.get("move_diag") or 0) if pin["move_left"] is not None else 0
                pin["actions"] = self._actions(pin) if session["status"] == "BATTLE" and \
                    session.get("turn_pin_id") == pin["id"] else None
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
            session["terrains"] = [{"name": item["name"], "color": item["color"]} for item in self._terrain_types(con)]
            session.pop("fog_json", None)
            session["fog"] = {"on": fog["on"], "revealed": sorted(fog["revealed"])}
            if fog["on"] and not admin:
                # Players don't get the layout of rooms they haven't seen.
                session["tiles"] = {k: v for k, v in session["tiles"].items() if k in fog["revealed"]}
            session["log"] = [str(line) for line in _stored(session.pop("log_json"), list, [])
                              if admin or not str(line).startswith(GM_ONLY)]
            session["effects"] = self._visible_effects(con, session, rows, admin, fog)
            session["fx"] = self._recent_fx(con, session["id"])
            if not admin:
                # (a hidden / fogged pin's name never reaches a player through an animation)
                unseen = {row["name"] for row in rows} - {pin["name"] for pin in pins}
                session["fx"] = [fx for fx in session["fx"]
                                 if not ({fx.get("name"), fx.get("target"), fx.get("attacker")} & unseen)]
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
            pending = con.execute(
                "SELECT * FROM battle_damage_requests WHERE session_id=? AND status='PENDING' ORDER BY id",
                (int(session_id),),
            ).fetchall()
            requests = [self._pack_request(row) for row in pending if admin or int(row["pin_id"]) in own_ids]
            names = {int(row["id"]): row["name"] for row in rows}
            for request in requests:
                request["pin_name"] = names.get(request["pin_id"], "?")
                request["target_name"] = names.get(request["target_pin_id"], "?")
                info = request["payload"].get("reacao") or {}
                if admin and info.get("estado") == "AGUARDANDO" and info.get("quem") == "MESTRE":
                    # 10.20.2: the GM reacts for an ally with a ficha: its reaction perks (Pele de Aço...).
                    target_row = next((row for row in rows if int(row["id"]) == int(request["target_pin_id"])),
                                      None)
                    request["reaction_perks"] = [
                        {"key": key, "name": option["name"]}
                        for key, option in self._reaction_perks(con, dict(target_row)).items()
                    ] if target_row is not None and target_row["sheet_id"] else []
            return {
                "reactions": self._my_reactions(con, session_id, viewer, names, sheets, pending),
                "session": session, "pins": pins, "order": order, "admin": admin,
                "operation": operation,
                "active_operation_id": self._active_operation_id(con),
                "requests": requests,
                "condition_types": self._condition_types(con) if admin else [],
            }

    # 11.0.20: the board's reach and aim, worked out on the server (battle_view: the PC board's rules)
    @staticmethod
    def _board_pin(state, pin_id):
        """The pin in this viewer's state; the viewer must own it (session_state's ``own``:
        ``_owns``) or be the GM. A hidden / fogged pin isn't in a player's state."""
        pin = next((item for item in state["pins"] if int(item["id"]) == int(pin_id)), None)
        if pin is None:
            raise ValueError("Pin not found.")
        if not (state.get("admin") or pin.get("own")):
            raise PermissionError("That pin is not yours.")
        return pin

    def reach(self, session_id, pin_id, viewer_id):
        """Where ``pin_id`` may walk, as the PC board shows it to this viewer."""
        try:
            from . import battle_view
        except ImportError:
            import battle_view
        state = self.session_state(session_id, viewer_id)
        return battle_view.reach_json(state, self._board_pin(state, pin_id))

    def preview(self, session_id, pin_id, key, aim, viewer_id, state=None):
        """(``state``: the viewer's ``session_state`` when the caller already built it.)
        The tiles ``pin_id``'s die ``key`` may be aimed at and, with ``aim``
        (x, y), what it would hit there, as the PC board shows it to this viewer."""
        try:
            from . import battle_view
        except ImportError:
            import battle_view
        if state is None:
            state = self.session_state(session_id, viewer_id)
        pin = self._board_pin(state, pin_id)
        spec = battle_view.attack_spec(pin, key, bool(state.get("admin")))
        if aim is not None:
            aim = (int(aim[0]), int(aim[1]))
        return battle_view.preview_json(state, pin, spec, aim)

    def _my_reactions(self, con, session_id, viewer, names, sheets, pending=None):
        """Attacks waiting for THIS viewer's reaction (never their damage)."""
        found = []
        if pending is None:
            pending = con.execute(
                "SELECT * FROM battle_damage_requests WHERE session_id=? AND status='PENDING' ORDER BY id",
                (int(session_id),),
            ).fetchall()
        for row in pending:
            request = self._pack_request(row)
            info = request["payload"].get("reacao") or {}
            if info.get("estado") != "AGUARDANDO" or int(info.get("controller") or 0) != int(viewer["id"]):
                continue
            target = self._pin(con, request["target_pin_id"])
            sheet = sheets.get(target.get("sheet_id")) or self._sheet(con, target.get("sheet_id"))
            data = ficha_data(sheet["data_json"]) if sheet else None
            options = rx.preview((data or {}).get("atributos") or {}, research_bonus(data or {}))
            boosts = [{"key": key, "name": option["name"]} for key, option in self._reaction_perks(con, target).items()]
            used = int(target.get("reactions_used") or 0)
            perks_now = research_bonus(data or {})
            # 10.20.1: two attacks waiting at once — after the first reaction the buttons of the second
            # failed ("already reacted"): say it, only NO REACTION is left.
            spent = ""
            if used >= self._reaction_limit(perks_now):
                spent = "Already reacted this round: only NO REACTION is left."
            elif used >= 1 and int((data or {}).get("forca_vontade_atual") or 0) < SECOND_REACTION_FV:
                spent = f"A 2nd reaction costs {SECOND_REACTION_FV} FV: only NO REACTION is left."
            found.append({
                "spent": spent,
                "perks": boosts, "second": used >= 1,
                "id": request["id"], "attacker": names.get(request["pin_id"], "?"),
                "target": target["name"], "target_pin_id": target["id"], "label": request["label"],
                # No ACERTO: the player decides from the GM's description.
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
        roll = None if uses_preset else self._initiative_d20(con, pin_id)
        bonus = 0 if uses_preset else int(self._perks(con, self._pin(con, pin_id)).get("iniciativa") or 0) \
            + int(self._gear(con, self._pin(con, pin_id)).get("iniciativa") or 0)    # 10.23.1: the radio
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
            carrier = self._flags(pin).get("carregado_por")
            if carrier and (x, y) != (int(pin["grid_x"]), int(pin["grid_y"])):
                raise ValueError(f"{pin['name']} is being carried: DROP first (or the one carrying moves).")
            if not (0 <= x < session["grid_cols"] and 0 <= y < session["grid_rows"]):
                raise ValueError("That cell is outside the map.")
            if tiles_of(session["tiles_json"]).get(f"{x},{y}") in BLOCKING_TILES:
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
            events = []
            moved = (x, y) != (int(pin["grid_x"]), int(pin["grid_y"]))
            if moved:
                if self._flags(pin).get("segue"):
                    # Walking on its own: it stops following.
                    self._set_flag(con, pin, "segue", None)
                self._bring_along(con, session, self._pin(con, pin_id), events)
            if pin["kind"] == "PLAYER" or moved:
                self._reveal_around_players(con, pin["session_id"])
            if fighting and moved:
                self._spring_traps(con, session["id"], self._pin(con, pin_id), events)
            self._touch(con, pin["session_id"], events)
            return {"pending": False}

    # ------------------------------------------------ 10.22: carry and follow
    def _bring_along(self, con, session, leader, events):
        """After ``leader`` moved: what it carries goes with it, and the pins
        following it walk up to a tile next to it (as far as their own
        MOVIMENTO goes; they don't spend their turn)."""
        moved = {int(leader["id"])}
        queue = [leader]
        while queue:
            mover = queue.pop(0)
            carry = self._flags(mover).get("carrega")
            if carry:
                con.execute("UPDATE battle_pins SET grid_x=?, grid_y=?, updated_at=? WHERE id=? AND session_id=?",
                            (int(mover["grid_x"]), int(mover["grid_y"]), _now(), int(carry["pin"]),
                             int(session["id"])))
                load = con.execute("SELECT * FROM battle_pins WHERE id=? AND session_id=?",
                                   (int(carry["pin"]), int(session["id"]))).fetchone()
                if load is not None and int(load["id"]) not in moved:
                    moved.add(int(load["id"]))
                    queue.append(dict(load))   # 10.23: who follows the carried one comes along too
            for row in self._pins(con, session["id"]):
                follower = dict(row)
                if int(follower["id"]) in moved or self._flags(follower).get("segue") != int(mover["id"]):
                    continue
                if self._flags(follower).get("carregado_por"):
                    continue
                hp, max_hp, _data = self._live_hp(con, follower)
                if pin_state(hp, max_hp) == "DEFEATED":
                    continue
                lx, ly = int(mover["grid_x"]), int(mover["grid_y"])
                fx, fy = int(follower["grid_x"]), int(follower["grid_y"])
                if max(abs(lx - fx), abs(ly - fy)) <= 1:
                    continue                                  # already beside it
                reach = self._reach(con, session, follower)
                spots = [(cost[0], max(abs(cx - fx), abs(cy - fy)), (cx, cy)) for (cx, cy), cost in reach.items()
                         if max(abs(cx - lx), abs(cy - ly)) == 1]
                if not spots:
                    if not follower["hidden"]:
                        events.append(f"{follower['name']} can't keep up with {mover['name']}")
                    continue
                _cost, _far, (nx, ny) = min(spots)
                con.execute("UPDATE battle_pins SET grid_x=?, grid_y=?, updated_at=? WHERE id=?",
                            (nx, ny, _now(), int(follower["id"])))
                if not follower["hidden"]:
                    events.append(f"{follower['name']} follows {mover['name']}")
                moved.add(int(follower["id"]))
                queue.append(self._pin(con, follower["id"]))

    def _resync_loads(self, con, session_id):
        """10.22: every carried pin back on its carrier's tile."""
        for row in self._pins(con, session_id):
            carry = self._flags(row).get("carrega")
            if carry:
                con.execute("UPDATE battle_pins SET grid_x=?, grid_y=? WHERE id=? AND session_id=?",
                            (int(row["grid_x"]), int(row["grid_y"]), int(carry["pin"]), int(session_id)))

    def _put_everyone_down(self, con, session_id, events=None):
        """10.22: before the battle's flags are cleared (start / end): who is
        carried is put down beside the carrier (two pins never stay on one tile)."""
        session = self._session(con, session_id)
        for row in self._pins(con, session_id):
            if self._flags(row).get("carrega"):
                self._drop(con, session, dict(row), events if events is not None else [])

    KEPT_FLAGS = ("carrega", "carregado_por", "segue")

    def _clear_battle_flags(self, con, session_id):
        """10.23: the battle starting / ending clears the turn's flags (actions,
        once-per-battle uses...) but not who carries / follows whom: before,
        it put everyone down (carrying a downed ally out of the fight broke)."""
        for row in self._pins(con, session_id):
            kept = {key: value for key, value in self._flags(row).items()
                    if key in self.KEPT_FLAGS and value is not None}
            con.execute("UPDATE battle_pins SET reactions_used=0, flags_json=? WHERE id=?",
                        (json.dumps(kept), int(row["id"])))
        self._resync_loads(con, session_id)

    def _forget_pin(self, con, session_id, pin_id):
        """10.22: a deleted pin: whoever it carried / followed is let go."""
        for row in self._pins(con, session_id):
            flags = self._flags(row)
            changed = False
            for key in ("segue", "carregado_por"):
                if flags.get(key) is not None and int(flags[key]) == int(pin_id):
                    flags[key] = None
                    changed = True
            if flags.get("carrega") and int(flags["carrega"]["pin"]) == int(pin_id):
                flags["carrega"] = None
                changed = True
            if changed:
                con.execute("UPDATE battle_pins SET flags_json=? WHERE id=?", (json.dumps(flags), int(row["id"])))

    def _may_steer(self, con, session, pin, viewer, what):
        """The GM, or the pin's own player (in battle: on their turn)."""
        if is_admin_role(viewer["role"]):
            return True
        if not self._owns(con, pin, viewer):
            raise PermissionError(f"You can only {what} with your own pin.")
        self._require_view(con, session, viewer)
        if session["status"] == "BATTLE" and int(session["battle_round"] or 0) > 0 \
                and session.get("turn_pin_id") != pin["id"]:
            raise ValueError(f"On your turn: then {pin['name']} can {what}.")
        return False

    def set_follow(self, pin_id, leader_id, actor_id):
        """``pin_id`` follows ``leader_id`` (None: stops following)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            if leader_id is None:
                if not is_admin_role(viewer["role"]) and not self._owns(con, pin, viewer):
                    raise PermissionError("You can only do that with your own pin.")
                self._set_flag(con, pin, "segue", None)
                self._touch(con, session["id"], [] if pin["hidden"] else [f"{pin['name']} stops following"])
                return None
            self._may_steer(con, session, pin, viewer, "follow someone")
            leader = self._pin(con, leader_id)
            if leader["session_id"] != pin["session_id"] or int(leader["id"]) == int(pin["id"]):
                raise ValueError("Follow someone else on this map.")
            if not is_admin_role(viewer["role"]) and (leader["hidden"] or hidden_by_fog(fog_of(session), leader)):
                raise ValueError("You can't see who you want to follow.")
            # (no circles: A follows B follows A)
            seen, step = {int(pin["id"])}, leader
            while step is not None and self._flags(step).get("segue"):
                nxt = int(self._flags(step)["segue"])
                if nxt in seen:
                    raise ValueError(f"{leader['name']} already follows {pin['name']} (no circles).")
                seen.add(nxt)
                step = con.execute("SELECT * FROM battle_pins WHERE id=?", (nxt,)).fetchone()
                step = dict(step) if step else None
            self._set_flag(con, pin, "segue", int(leader["id"]))
            self._touch(con, session["id"], [] if pin["hidden"] else [f"{pin['name']} starts following {leader['name']}"])
            return int(leader["id"])

    def carry(self, pin_id, target_id, mode, actor_id):
        """``pin_id`` picks ``target_id`` up (an adjacent ally, or anyone who
        is down): COSTAS (piggyback) or COLO (princess)."""
        mode = str(mode or "").upper()
        if mode not in CARRY_MODES:
            raise ValueError("Carry how? COSTAS (piggyback) or COLO (princess).")
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            admin = self._may_steer(con, session, pin, viewer, "carry someone")
            target = self._locked_pin(con, target_id)
            if target["session_id"] != pin["session_id"] or int(target["id"]) == int(pin["id"]):
                raise ValueError("Carry someone else on this map.")
            if self._distance(pin, target) > 1:
                raise ValueError(f"{target['name']} is too far: stand next to them first.")
            flags, other = self._flags(pin), self._flags(target)
            if flags.get("carrega"):
                raise ValueError(f"{pin['name']} is already carrying someone: DROP them first.")
            if flags.get("carregado_por"):
                raise ValueError(f"{pin['name']} is being carried.")
            if other.get("carregado_por") or other.get("carrega"):
                raise ValueError(f"{target['name']} is carrying or being carried already.")
            hp, max_hp, _data = self._live_hp(con, target)
            if not admin and rx.side(target["kind"]) != rx.side(pin["kind"]) and pin_state(hp, max_hp) != "DEFEATED":
                raise ValueError(f"{target['name']} won't let you: only allies, or someone who is down "
                                 "(the GM decides the rest).")
            mine, _m, data = self._live_hp(con, pin)
            if pin_state(mine, _m) == "DEFEATED":
                raise ValueError(f"{pin['name']} is down and can't carry anyone.")
            self._set_flag(con, pin, "carrega", {"pin": int(target["id"]), "modo": mode})
            self._set_flag(con, target, "carregado_por", int(pin["id"]))
            if self._flags(self._pin(con, target["id"])).get("segue"):
                self._set_flag(con, target, "segue", None)
            con.execute("UPDATE battle_pins SET grid_x=?, grid_y=?, updated_at=? WHERE id=?",
                        (int(pin["grid_x"]), int(pin["grid_y"]), _now(), int(target["id"])))
            vigor = int(((data or {}).get("atributos") or {}).get("vigor") or 0)
            loss = carry_penalty(mode, vigor)
            line = (f"{pin['name']} carries {target['name']} ({CARRY_MODES[mode]})"
                    + (f": −{loss} block(s) per turn" if loss else ": strong enough, no slower"))
            self._touch(con, session["id"], [] if pin["hidden"] and target["hidden"] else [line])
            return {"mode": mode, "penalty": loss}

    def drop(self, pin_id, actor_id):
        """Put down who ``pin_id`` carries (or, the carried one, get down)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            if not is_admin_role(viewer["role"]) and not self._owns(con, pin, viewer):
                raise PermissionError("You can only do that with your own pin.")
            flags = self._flags(pin)
            if flags.get("carregado_por"):
                carrier = self._pin(con, flags["carregado_por"])
            elif flags.get("carrega"):
                carrier = pin
            else:
                raise ValueError(f"{pin['name']} isn't carrying anyone.")
            events = []
            self._drop(con, session, carrier, events)
            self._touch(con, session["id"], events)

    def _drop(self, con, session, carrier, events):
        carry = self._flags(carrier).get("carrega")
        if not carry:
            return None
        load = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(carry["pin"]),)).fetchone()
        self._set_flag(con, carrier, "carrega", None)
        if load is None:
            return None
        load = dict(load)
        self._set_flag(con, load, "carregado_por", None)
        cx, cy = int(carrier["grid_x"]), int(carrier["grid_y"])
        tiles = tiles_of(session["tiles_json"])
        barriers = self._barrier_cells(con, session["id"])
        taken = {(int(row["grid_x"]), int(row["grid_y"])) for row in self._pins(con, session["id"])
                 if int(row["id"]) != int(load["id"])}
        spots = sorted(((cx + dx, cy + dy) for dx, dy in DIRECTIONS),
                       key=lambda cell: (abs(cell[0] - cx) + abs(cell[1] - cy), cell[1], cell[0]))
        spot = next((cell for cell in spots if 0 <= cell[0] < int(session["grid_cols"])
                     and 0 <= cell[1] < int(session["grid_rows"]) and cell not in taken and cell not in barriers
                     and tiles.get(f"{cell[0]},{cell[1]}") not in BLOCKING_TILES), None)
        if spot is None:
            spot = self._free_cell(con, session) or (cx, cy)
        con.execute("UPDATE battle_pins SET grid_x=?, grid_y=?, updated_at=? WHERE id=?",
                    (int(spot[0]), int(spot[1]), _now(), int(load["id"])))
        if not (carrier["hidden"] and load["hidden"]):
            events.append(f"{carrier['name']} puts {load['name']} down")
        return spot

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
            self._check_reach(data["dados"]["custom"].get(key), pin, target, False)
            targets = [target]
        self._check_costs(data, key, pin["name"], pin)
        payload["targets"] = [int(target["id"]) for target in targets]
        names = [target["name"] for target in targets]
        acerto = self._attack_roll(con, pin, data, key, expr) if targets else None   # attack first
        payload["acerto"] = acerto
        details, total = [], 0
        if targets:
            if acerto:
                # The DANO is rolled when the GM accepts (after the reactions).
                payload.update(rolagem=self._damage_spec(key, expr, modo, single=len(targets) == 1,
                                                         area=self._is_area(attack)), dano_rolado=False)
            else:
                details, total = self._roll_damage(data, key, expr, modo, single=len(targets) == 1,
                                                   area=self._is_area(attack))   # healing: no ACERTO
        request_id = self._insert_request(con, session["id"], pin, targets[0]["id"] if targets else pin["id"],
                                          viewer["id"], "ACTION", label, expr, modo, details, total, payload)
        secret = bool(acerto) and self._hides_hit(con, targets)
        what = (f"{label} on {', '.join(names)}"
                + (f": {total}" if not acerto else "" if secret else f" (ACERTO {acerto['total']})")
                if names else f"to place {label}")
        if not pin["hidden"]:
            self._touch(con, session["id"], [f"{pin['name']} tries {what} out of turn (waiting for the GM)"]
                        + ([self._secret_hit_line(acerto, names)] if secret else []))
        else:
            self._touch(con, session["id"])
        if targets and acerto:
            text = self._acerto_text(acerto) + f"{pin['name']}: {label} ({expr}) — the damage is rolled if the GM accepts"
        elif targets:
            text = roll_text(pin["name"], label, expr, modo, details, total)
        else:
            text = f"{pin['name']}: {label}"
        return {"acerto": acerto["total"] if acerto else None, "acerto_roll": acerto,
                "damage_after_reaction": bool(targets and acerto),
                "label": label, "expr": expr, "modo": modo, "details": details,
                "total": None if (targets and acerto) else total,
                "target": ", ".join(names), "targets": names, "text": text, "fv_cost": 0, "area": bool(attack),
                "pending": True, "out_of_turn": True, "request_id": request_id, "request_ids": [request_id],
                "state": None, "states": {}, "effect": None, "placed": False}

    def _accept_move(self, con, session, request, pin, events):
        x, y = int(request["payload"]["x"]), int(request["payload"]["y"])
        # The map may have been resized since the request was sent.
        if not (0 <= x < int(session["grid_cols"]) and 0 <= y < int(session["grid_rows"])):
            raise ValueError("That cell is outside the map now: deny the move.")
        if tiles_of(session["tiles_json"]).get(f"{x},{y}") in BLOCKING_TILES:
            raise ValueError("That cell is a wall now: deny the move.")
        if (x, y) in self._barrier_cells(con, session["id"]):
            raise ValueError("A barrier is in that cell now: deny the move.")
        if self._pin_on(con, session["id"], x, y, pin["id"]):
            raise ValueError("Someone is on that cell now: deny the move.")
        if self._flags(self._pin(con, pin["id"])).get("carregado_por"):
            raise ValueError(f"{pin['name']} is being carried now: deny the move.")
        con.execute("UPDATE battle_pins SET grid_x=?, grid_y=?, updated_at=? WHERE id=?",
                    (x, y, _now(), int(pin["id"])))
        if (x, y) != (int(pin["grid_x"]), int(pin["grid_y"])):
            self._bring_along(con, session, self._pin(con, pin["id"]), events)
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
        paid = self._pay_costs(con, pin, sheet, data, key)
        label = request["label"]
        events.append(f"GM allowed {pin['name']}'s {label} out of turn" + (f" // {paid['note']}" if paid["note"] else ""))
        cols, rows = int(session["grid_cols"]), int(session["grid_rows"])
        cells = {(cell[0], cell[1]) for cell in cells_of(json.dumps(request["payload"].get("cells") or []))
                 if 0 <= cell[0] < cols and 0 <= cell[1] < rows}   # (the map may have shrunk)
        if cells and attack:
            viewer = {"id": request["actor_id"]}
            self._place_effect(con, session, pin, viewer, False, label, request["expr"], request["modo"], attack,
                               cells, events)
        state = None
        acerto = {"roll": request["payload"]["acerto"]} if request["payload"].get("acerto") else {}
        spec = request["payload"].get("rolagem") if amount is None else None
        on_hit = self._die_condition(data, key)

        def roll():
            if amount is not None:
                return request["details"], int(amount)            # the GM typed it
            self._ensure_request_damage(con, request)              # one DANO for who doesn't react
            return request["details"], int(request["total"])

        roll_now = self._shared_roll(roll)
        for target_id in request["payload"].get("targets") or []:
            row = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(target_id),)).fetchone()
            if row is None:
                continue
            healing = amount is not None and int(amount) <= 0 or (spec is None and int(request["total"]) <= 0
                                                                  and amount is None)
            if not healing and self._player_reacts(con, session, pin, dict(row)):
                if "roll" not in acerto:
                    acerto["roll"] = self._roll_acerto(con, pin, data, key)
                if acerto["roll"] is not None and attack:
                    acerto["roll"]["arco"] = attack.get("trajetoria") == "ARCO"
                state = self._strike(con, session, pin, dict(row), label, request["expr"], request["modo"],
                                     spec, roll_now, acerto["roll"], request["actor_id"], events, category,
                                     condition=on_hit)
                continue
            details, total = roll_now()
            state = self._hit(con, session["id"], pin, dict(row), label, request["expr"], request["modo"],
                              details, total, events, category, acerto.get("roll"), condition=on_hit)
        return state

    def _write_sheet_vida(self, con, sheet_id, vida_atual):
        sheet = self._sheet(con, sheet_id)
        if not sheet:
            return
        data = ficha_data(sheet["data_json"])
        data["vida_atual"] = max(0, int(vida_atual))  # may go over VIDA (sobrevida)
        con.execute(
            "UPDATE character_sheets SET data_json=?, version=version+1, updated_at=?, updated_by=? WHERE id=?",
            (_saved(data), _now(), "APP:BATTLE", int(sheet_id)),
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
                        source = ""
                        if entry.get("by"):
                            row = con.execute("SELECT name, hidden FROM battle_pins WHERE id=?",
                                              (int(entry["by"]),)).fetchone()
                            source = f" — from {row['name']}" if row and not row["hidden"] else ""
                        elif entry.get("origem"):
                            source = f" — from {entry['origem']}"
                        events.append(f"{pin['name']}: {entry['name']}{rounds}{source}")
                        self._event(con, pin["session_id"], "CONDITION", name=pin["name"],
                                    condition=entry["name"], rounds=entry["rounds"],
                                    source=source[len(" — from "):] if source else "")
                for name in old - {entry["name"] for entry in conditions}:
                    events.append(f"{pin['name']}: {name} ended")
            self._touch(con, pin["session_id"], events)

    def add_condition(self, pin_id, name, rounds, actor_id, by=None, origem=None):
        """Preset or GM-made condition (by name). A GM-made one carries a copy
        of its rules (damage per turn, save...) so later edits don't change
        conditions already on the board. 10.17: its origin, ``by`` a pin on
        this map (an enemy's or a player's poison: Contágio / Necrose count
        it) or ``origem`` the GM's own words (a trap, gas, an item)."""
        name = str(name).strip().upper()
        origem = clean_origin(origem)

        def change(con, current):
            row = con.execute("SELECT config_json FROM battle_condition_types WHERE name=?", (name,)).fetchone()
            entry = {"name": name, "rounds": rounds}
            if by is not None:
                source = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(by),)).fetchone()
                holder = self._pin(con, pin_id)
                if source is None or int(source["session_id"]) != int(holder["session_id"]):
                    raise ValueError("The origin must be someone on this map.")
                entry["by"] = int(source["id"])
                extra = int(self._perks(con, dict(source)).get("veneno_rodada") or 0)
                if name == POISON and rounds and extra:
                    rounds_now = int(rounds) + extra                         # Contágio
                    entry["rounds"] = rounds_now
            elif origem:
                entry["origem"] = origem
            if any(item["name"] == IMMUNE for item in current) and name != IMMUNE:
                rules = _stored(row["config_json"], dict, None) if row else None
                if (rules or {}).get("efeito") != "CURA":
                    raise ValueError("Immune to new conditions now (Imunidade Compartilhada): remove IMUNE first.")
            shorter = int(self._perks(con, self._pin(con, pin_id)).get("condicao_duracao") or 0)
            healing = False
            if row:
                healing = (_stored(row["config_json"], dict, None) or {}).get("efeito") == "CURA"
            if shorter and entry["rounds"] and not healing:
                entry["rounds"] = max(1, int(entry["rounds"]) - shorter)     # bad conditions last less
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
            drop_events = []
            if self._flags(pin).get("carrega"):
                self._drop(con, session, pin, drop_events)
            con.execute("DELETE FROM battle_pins WHERE id=?", (int(pin_id),))
            self._forget_pin(con, pin["session_id"], pin_id)
            con.execute("DELETE FROM battle_effects WHERE owner_pin_id=?", (int(pin_id),))
            con.execute(
                "UPDATE battle_damage_requests SET status='EXPIRED', resolved_at=? "
                "WHERE status='PENDING' AND (pin_id=? OR target_pin_id=?)", (_now(), int(pin_id), int(pin_id)),
            )
            events = drop_events + ([] if pin["hidden"] else [f"{pin['name']} removed"])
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
            speed = movement_of(data)
        else:
            value = pin.get("move_speed")
            speed = max(0, min(MAX_MOVEMENT, int(DEFAULT_SPEED if value is None else value)))
        carry = self._flags(pin).get("carrega")
        if carry and speed > 0:
            vigor = int(((data or {}).get("atributos") or {}).get("vigor") or 0)
            speed = max(1, speed - carry_penalty(carry.get("modo"), vigor))
        return speed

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
            # CORRER (the standard action spent on moving): all the blocks once more.
            cap = speed * 2 if self._flags(self._pin(con, pin["id"])).get("correu") else speed
            return max(0, min(cap, int(pin["move_left"])))
        return speed

    def _reach(self, con, session, pin):
        """{cell: (cost, diagonal parity after)} the pin can walk to now."""
        if self._flags(self._pin(con, pin["id"])).get("carregado_por"):
            return {}                      # 10.23: carried: it can't walk (it used to light up its range)
        pins = []
        for other in self._pins(con, session["id"]):
            hp, max_hp, _data = self._live_hp(con, other)
            pins.append({**other, "state": pin_state(hp, max_hp),
                         "carried_by": self._flags(other).get("carregado_por")})
        blockers, occupied = movement_blockers(pins, pin)
        on_turn = session.get("turn_pin_id") == pin["id"]
        return reachable_cells(
            (int(pin["grid_x"]), int(pin["grid_y"])), self._move_budget(con, session, pin),
            int(session["grid_cols"]), int(session["grid_rows"]),
            self._tiles(con, session), blockers, occupied,
            diagonal_parity=int(pin.get("move_diag") or 0) if on_turn else 0, with_parity=True,
            free_terrain=bool(self._perks(con, pin).get("terreno_livre")),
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
                        (_saved(data), _now(), "APP:BATTLE", int(sheet["id"])),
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
        if after == "DEFEATED" and before != after and self._flags(self._pin(con, pin["id"])).get("carrega"):
            self._drop(con, self._session(con, pin["session_id"]), self._pin(con, pin["id"]), events)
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
                        (_saved(data), _now(), "APP:BATTLE", int(pin["sheet_id"])),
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
            if not admin:
                self._hands_busy(con, pin, data, key)
            if not admin and self._out_of_turn(session, pin):
                # Not your turn: you can try it, the GM decides.
                return self._request_action(con, session, pin, viewer, data, str(key), attack, aim, target_pin_id)
            if attack:
                return self._ability_damage(con, session, pin, viewer, admin, data, str(key), attack, aim, sheet)
            guessed = False
            if target_pin_id is None and aim is not None:
                # 10.22: a tile instead of someone (a guess): whoever stands there is the target.
                x, y = int(aim[0]), int(aim[1])
                if not (0 <= x < int(session["grid_cols"]) and 0 <= y < int(session["grid_rows"])):
                    raise ValueError("That tile is outside the map.")
                there = con.execute(
                    "SELECT id FROM battle_pins WHERE session_id=? AND grid_x=? AND grid_y=? AND id<>? "
                    "ORDER BY hidden, id LIMIT 1", (int(session["id"]), x, y, int(pin["id"]))).fetchone()
                if there is None:
                    reach = spec.get("alcance_max") if isinstance(spec, dict) else None
                    if reach and not admin and max(abs(x - int(pin["grid_x"])), abs(y - int(pin["grid_y"]))) > int(reach):
                        raise ValueError(f"Too far: it only reaches {int(reach)} block (an adjacent target).")
                    return self._miss(con, session, pin, admin, data, str(key), sheet, (x, y))
                target_pin_id, guessed = int(there["id"]), True
            if target_pin_id is None:
                raise ValueError("Pick a target.")
            target = self._pin(con, target_pin_id)
            if target["session_id"] != pin["session_id"]:
                raise ValueError("That target is not on this map.")
            if target["id"] == pin["id"]:
                raise ValueError("Pick someone else as the target.")
            if not admin and not guessed and (target["hidden"] or hidden_by_fog(fog_of(session), target)):
                raise ValueError("You can't see that target.")
            if not admin and guessed:
                target = {**target, "_shown": self._seen_name(session, target)}
            self._check_reach(spec, pin, target, admin)
            spent = self._spend_action(con, session, pin, admin, self._action_kind(data, key))
            strike_id = f"{pin['id']}:{random.random():.12f}"            # (all the requests of this attack)
            paid = self._pay_costs(con, pin, sheet, data, key)
            fv_cost, cost_text = paid["FV"], paid["note"]
            self._use_charge(con, session, pin, data, key)                # 10.23: an item's uses
            backfire = self._self_hit(con, session, pin, data, key)       # 10.23: SEMPRE hits its user too
            label, expr, modo = dice_for(data, key)
            acerto = self._attack_roll(con, pin, data, key, expr)          # attack first...
            category = self._category(data, key)
            on_hit = self._die_condition(data, key)
            spec = self._damage_spec(key, expr, modo, single=True)
            roll_now = self._shared_roll(lambda: self._roll_damage(data, key, expr, modo, single=True))
            shown = target.get("_shown") or target["name"]
            result = {"label": label, "expr": expr, "modo": modo, "target": shown, "fv_cost": fv_cost,
                      "cost_text": cost_text, "vida_cost": paid["VIDA"],
                      "acerto": acerto["total"] if acerto else None, "acerto_roll": acerto, "self_hit": backfire}

            def finish(**extra):
                rolled = roll_now.rolled()
                if rolled:
                    text = self._acerto_text(acerto) + roll_text(pin["name"], label, expr, modo, *rolled)
                else:
                    text = (self._acerto_text(acerto) + f"{pin['name']}: {label} ({expr}) — the damage is rolled "
                            f"after {shown} reacts")
                if cost_text:
                    text += f" ({cost_text})"
                return {**result, "details": list(rolled[0]) if rolled else [], "total": rolled[1] if rolled else None,
                        "damage_after_reaction": rolled is None, "text": text, **extra}

            if not admin:
                # Players' damage waits for the GM: ACCEPT / DENY in the GM app.
                # The one hit reacts first (a player in their app, the GM for
                # an NPC when accepting) and the DANO is rolled after it.
                reaction = self._reaction_payload(con, session, pin, target, acerto, 1, auto=False)
                payload = {"reacao": reaction, "categoria": category, "condicao": on_hit, "acao": spent,
                           "golpe": strike_id}
                if reaction:
                    reaction["label"] = label
                if reaction and reaction.get("estado") == "AGUARDANDO":
                    details, total = [], 0
                    payload.update(rolagem=spec, dano_rolado=False)
                else:
                    details, total = roll_now()                                  # ...then damage
                request_id = self._insert_request(con, session["id"], pin, target["id"], viewer["id"], "DAMAGE",
                                                  label, expr, modo, details, total, payload)
                rolled = roll_now.rolled()
                secret = bool(acerto) and self._hides_hit(con, [target])
                events = [] if pin["hidden"] else [
                    f"{pin['name']} attacks {shown} with {label}"
                    + (f": {rolled[1]}" if rolled else (f" (ACERTO {acerto['total']})" if acerto and not secret
                                                        else ""))
                    + " (waiting for the GM)" + (f" // {cost_text}" if cost_text else "")
                ]
                if secret and not pin["hidden"] and not (reaction and reaction.get("quem") == "JOGADOR"
                                                         and reaction.get("estado") == "AGUARDANDO"):
                    events.append(self._secret_hit_line(acerto, [target["name"]]))
                self._announce_reaction(con, session, pin, target, reaction, events)
                self._touch(con, session["id"], events)
                return finish(pending=True, request_id=request_id, state=None)
            if acerto and self._player_reacts(con, session, pin, target):
                # The GM's attack on a player: they react, then the DANO.
                events = [] if pin["hidden"] else [
                    f"{pin['name']} attacks {target['name']} with {label}" + (f" // {cost_text}" if cost_text else "")]
                self._strike(con, session, pin, target, label, expr, modo, spec, roll_now,
                             acerto, viewer["id"], events, category, condition=on_hit)
                self._touch(con, session["id"], events)
                return finish(state=None, pending=False, waiting_reaction=True)
            details, total = roll_now()                                          # ...then damage
            result = finish()
            events = []
            landed = self._adjust_hit(con, pin, target, total, category, events)
            hp, _max_hp, _target_data = self._live_hp(con, target)
            before, after, _hp, _max = self._set_hp(con, target, hp - int(landed))
            events = ([] if pin["hidden"] else [
                f"{pin['name']} hit {target['name']} with {label}"
                + (f" (ACERTO {acerto['total']})" if acerto else "") + f": {_amount_text(landed)}"
                + (f" // {cost_text}" if cost_text else "")
            ]) + events
            self._state_events(con, target, before, after, events)
            self._after_hit(con, pin, target, landed, on_hit, events)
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

    def _board(self, con, session, admin, everyone=False):
        """targeting.Board: walls + barriers and the pins that can be hit
        (never hidden ones; players can't hit what the fog hides). 10.22:
        ``everyone`` (a shot actually fired) has them all: a guess at a tile
        hits whoever really stands there."""
        fog = fog_of(session)
        pins = []
        for other in self._pins(con, session["id"]):
            if not everyone and (other["hidden"] or (not admin and hidden_by_fog(fog, other))):
                continue
            hp, max_hp, _data = self._live_hp(con, other)
            pins.append({**other, "state": pin_state(hp, max_hp)})
        return Board(int(session["grid_cols"]), int(session["grid_rows"]),
                     tiles_of(session["tiles_json"]), pins, self._barrier_cells(con, session["id"]))

    def _ability_damage(self, con, session, pin, viewer, admin, data, key, attack, aim, sheet):
        board = self._board(con, session, admin, everyone=not admin)   # (the GM's own shots: as before)
        shot = resolve((int(pin["grid_x"]), int(pin["grid_y"])), attack, aim, board,
                       caster=pin, ignore_range=admin, empty_ok=True)
        if not shot["ok"]:
            raise ValueError(shot["error"])
        targets = shot["hits"] if deals_damage_now(attack) else []
        lasting = effect_cells(shot, board)
        here = (int(pin["grid_x"]), int(pin["grid_y"]))
        inside = here in {tuple(cell) for cell in shot.get("area") or ()}
        if not targets and not lasting:
            # 10.22: aimed at an empty tile (a guess): the action and the cost go, nothing is hit.
            return self._miss(con, session, pin, admin, data, key, sheet, shot.get("impact") or aim, inside)
        spent = self._spend_action(con, session, pin, admin, self._action_kind(data, key))
        strike_id = f"{pin['id']}:{random.random():.12f}"
        paid = self._pay_costs(con, pin, sheet, data, key)
        fv_cost, cost_text = paid["FV"], paid["note"]
        self._use_charge(con, session, pin, data, key)                     # 10.23: an item's uses
        backfire = self._self_hit(con, session, pin, data, key, inside)    # 10.23: it can hit its user
        label, expr, modo = dice_for(data, key)
        events = []
        effect = None
        if lasting:
            effect = self._place_effect(con, session, pin, viewer, admin, label, expr, modo, attack, lasting, events)
        base = {"label": label, "expr": expr, "modo": modo, "fv_cost": fv_cost, "cost_text": cost_text,
                "vida_cost": paid["VIDA"], "area": True, "self_hit": backfire,
                "kind": attack["tipo"], "effect": effect,
                "path": [list(cell) for cell in shot["path"]],
                "cells": sorted(list(cell) for cell in shot["area"])}
        if not targets:
            text = f"{pin['name']} places {label}" + (f" ({cost_text})" if cost_text else "")
            self._touch(con, session["id"], events)
            return {**base, "details": [], "total": 0, "target": "", "targets": [], "text": text,
                    "pending": False, "placed": True, "state": None, "states": {}}
        first_roll = self._attack_roll(con, pin, data, key, expr)       # one ACERTO for the attack, first
        if first_roll:
            first_roll["arco"] = attack.get("trajetoria") == "ARCO"     # (lobbed: over the half cover)
        on_hit = self._die_condition(data, key)
        single, area = len(targets) == 1, self._is_area(attack)
        spec = self._damage_spec(key, expr, modo, single=single, area=area)
        # Who can't react is hit by one shared DANO; who reacts rolls theirs
        # after the reaction.
        roll_now = self._shared_roll(lambda: self._roll_damage(data, key, expr, modo, single=single, area=area))
        category = self._category(data, key)
        names = [target["name"] for target in targets]
        if not admin:
            names = [self._seen_name(session, target) for target in targets]
        how = {"PROJETIL": "projectile", "LINHA": "beam", "CONE": "cone", "AREA": "area",
               "CORRENTE": "chain", "COLOCACAO": "placement"}[attack["tipo"]]
        cost = f" // {cost_text}" if cost_text else ""

        def finish(**extra):
            rolled = roll_now.rolled()
            if rolled:
                text = self._acerto_text(first_roll) + roll_text(pin["name"], label, expr, modo, *rolled)
            else:
                text = (self._acerto_text(first_roll) + f"{pin['name']}: {label} ({expr}) — the damage is rolled "
                        "after the reaction")
            if cost_text:
                text += f" ({cost_text})"
            return {**base, "details": list(rolled[0]) if rolled else [], "total": rolled[1] if rolled else None,
                    "damage_after_reaction": rolled is None, "target": ", ".join(names), "targets": names,
                    "text": text, "acerto": first_roll["total"] if first_roll else None, "acerto_roll": first_roll,
                    **extra}

        if not admin:
            ids, waiting = [], []
            for target in targets:
                reaction = self._reaction_payload(con, session, pin, target, first_roll, 1, auto=False)
                payload = {"reacao": reaction, "categoria": category, "condicao": on_hit, "acao": spent,
                           "golpe": strike_id}
                if reaction:
                    reaction["label"] = label
                if reaction and reaction.get("estado") == "AGUARDANDO":
                    waiting.append((target, reaction))
                    details, total = [], 0
                    payload.update(rolagem=spec, dano_rolado=False)
                else:
                    details, total = roll_now()
                ids.append(self._request_damage(con, session["id"], pin, target, viewer["id"], label, expr, modo,
                                                details, total, payload))
            if not pin["hidden"]:
                rolled = roll_now.rolled()
                events.append(f"{pin['name']} uses {label} ({how}) on {', '.join(names)}"
                              + (f": {rolled[1]}" if rolled else "") + f" (waiting for the GM){cost}")
            for target, reaction in waiting:
                self._announce_reaction(con, session, pin, target, reaction, events)
            self._touch(con, session["id"], events)
            return finish(pending=True, request_ids=ids, request_id=ids[0], state=None)
        states = {}
        line = len(events)
        for target in targets:
            if first_roll and self._player_reacts(con, session, pin, target):
                states[target["name"]] = self._strike(con, session, pin, target, label, expr, modo, spec, roll_now,
                                                      first_roll, viewer["id"], events, category,
                                                      condition=on_hit)
                continue
            details, total = roll_now()
            states[target["name"]] = self._hit(con, session["id"], pin, target, label, expr, modo, details,
                                               total, events, category, first_roll, condition=on_hit)
        if not pin["hidden"]:
            rolled = roll_now.rolled()
            events.insert(line, f"{pin['name']} uses {label} ({how})"
                          + (f": {_amount_text(rolled[1])}" if rolled else "") + f" to {', '.join(names)}{cost}")
        self._touch(con, session["id"], events)
        values = list(states.values())
        if len(values) == 1:
            state = values[0]
        else:
            state = "DEFEATED" if values and all(value == "DEFEATED" for value in values) else None
        return finish(pending=False, states=states, state=state)

    def _request_damage(self, con, session_id, pin, target, actor_id, label, expr, modo, details, total,
                        payload=None):
        """A player's damage: a PENDING request the GM ACCEPTs or DENYs."""
        return self._insert_request(con, session_id, pin, target["id"], actor_id, "DAMAGE", label, expr, modo,
                                    details, total, payload or {})

    def _player_reacts(self, con, session, attacker, target, total=1):
        """True when a player answers for ``target`` and it may react now
        (``total`` <= 0 = healing, never reacted to)."""
        target = self._pin(con, target["id"])
        return not self._cant_react(con, session, attacker, target, total) and \
            self._controller(con, target) is not None

    def _hit(self, con, session_id, pin, target, label, expr, modo, details, total, events, category="fisico",
             acerto=None, condition=None):
        """Take ``total`` off ``target`` now (the GM's own damage).
        ``condition``: the die's ON HIT condition."""
        target = self._pin(con, target["id"])
        total = self._adjust_hit(con, pin, target, total, category, events)
        hp, _max_hp, _target_data = self._live_hp(con, target)
        before, after, _hp, _max = self._set_hp(con, target, hp - int(total))
        self._state_events(con, target, before, after, events)
        self._after_hit(con, pin, target, total, condition, events)
        if not pin["hidden"]:
            self._event(con, session_id, "DAMAGE", name=pin["name"], target=target["name"], label=label,
                        expr=expr, modo=modo, details=[str(d) for d in details], total=total, state=after,
                        acerto=acerto["total"] if acerto else None)
        return after

    # --------------------------------------------- research in battle
    # ------------------------------------------- 10.20: the turn's actions
    # Each turn: 1 movement action (MOVIMENTO blocks, in pieces), 1 standard
    # action (an attack, a perk "como ação"; or CORRER: all the blocks again)
    # and free actions (reactions, the aura switch, Reforço Ósseo, rolls...).
    # Multimanifestação / Controle Simultâneo give one more standard action,
    # only for a power / a weapon or item.
    @staticmethod
    def _action_kind(data, key):
        """'poder' / 'arma' (a weapon or a healing item) / 'fisico': which extra action may pay for it."""
        category = BattleService._category(data, key)
        if category == "arma":
            return "arma"
        _label, expr, _modo = dice_for(data, key)
        if str(expr or "").replace(" ", "").startswith("-"):
            return "arma"                                  # a healing item
        return category

    def _actions(self, pin):
        flags = self._flags(pin)
        return {"standard": not flags.get("acao_padrao"), "extra": dict(flags.get("acao_extra") or {}),
                "ran": bool(flags.get("correu"))}

    def _reset_actions(self, con, pin):
        pin = self._pin(con, pin["id"])
        flags = self._flags(pin)
        if any(key in flags for key in ("acao_padrao", "acao_extra", "correu", "simultaneo")):
            for key in ("acao_padrao", "acao_extra", "correu", "simultaneo"):
                flags.pop(key, None)
            con.execute("UPDATE battle_pins SET flags_json=? WHERE id=?", (json.dumps(flags), int(pin["id"])))

    def _spend_action(self, con, session, pin, admin, kind=None):
        """An action that costs the standard action, by ``pin`` on its own
        turn: the standard action, else an extra one of that kind
        (Multimanifestação: poder; Controle Simultâneo: arma). A player with
        none left is refused; the GM never is. Out of its turn (a request the
        GM accepted, the GM acting for someone) nothing is spent."""
        if session.get("status") != "BATTLE" or int(session.get("battle_round") or 0) < 1:
            return None
        if session.get("turn_pin_id") != pin["id"]:
            return None
        pin = self._pin(con, pin["id"])
        flags = self._flags(pin)
        if not flags.get("acao_padrao"):
            self._set_flag(con, pin, "acao_padrao", True)
            return "standard"
        extra = dict(flags.get("acao_extra") or {})
        if kind and int(extra.get(kind) or 0) > 0:
            extra[kind] = int(extra[kind]) - 1
            self._set_flag(con, pin, "acao_extra", {name: count for name, count in extra.items() if count > 0})
            return kind
        if admin:
            return None
        raise ValueError(f"{pin['name']} already used the standard action this turn (an attack costs it). Free "
                         "actions still work; the GM passes the turn.")

    def _refund_action(self, con, session, request, pin):
        """A denied attack gives its action back (still that pin's turn, and
        no other target of the same attack was accepted / is waiting)."""
        spent, strike = request["payload"].get("acao"), request["payload"].get("golpe")
        if not spent or session.get("turn_pin_id") != pin["id"]:
            return False
        for row in con.execute(
                "SELECT payload_json FROM battle_damage_requests WHERE session_id=? AND pin_id=? AND id<>? "
                "AND status IN ('PENDING','ACCEPTED')", (int(session["id"]), int(pin["id"]), int(request["id"]))
        ).fetchall():
            if _stored(row["payload_json"], dict, {}).get("golpe") == strike:
                return False
        current = self._pin(con, pin["id"])
        if spent == "standard":
            self._set_flag(con, current, "acao_padrao", False)
        else:
            extra = dict(self._flags(current).get("acao_extra") or {})
            extra[spent] = int(extra.get(spent) or 0) + 1
            self._set_flag(con, current, "acao_extra", extra)
        return True

    def dash(self, pin_id, actor_id):
        """CORRER: the standard action spent on moving: all the blocks once
        more this turn. Returns the blocks the pin may walk now."""
        with self.db.connect() as con:
            viewer, pin, session = self._own_or_admin(con, pin_id, actor_id, "CORRER")
            if session.get("turn_pin_id") != pin["id"] or int(session.get("battle_round") or 0) < 1:
                raise ValueError(f"CORRER is on {pin['name']}'s own turn.")
            flags = self._flags(pin)
            if flags.get("correu"):
                raise ValueError(f"{pin['name']} already ran this turn.")
            if flags.get("acao_padrao"):
                raise ValueError(f"{pin['name']} already used the standard action this turn.")
            if self._live_hp(con, pin)[0] <= 0:
                raise ValueError(f"{pin['name']} is down (0 VIDA).")
            speed = self._speed(con, pin)
            self._set_flag(con, pin, "acao_padrao", True)
            self._set_flag(con, pin, "correu", True)
            left = max(0, int(pin.get("move_left") if pin.get("move_left") is not None else speed)) + speed
            con.execute("UPDATE battle_pins SET move_left=? WHERE id=?", (left, int(pin["id"])))
            events = [] if pin["hidden"] else [f"{pin['name']} runs: {speed} more blocks this turn"]
            self._touch(con, session["id"], events)
            return left

    def dash_for_discord(self, discord_id):
        """``!correr``."""
        user_id, pin = self._discord_own_pin(discord_id)
        return {"left": self.dash(pin["id"], user_id), "pin": pin["name"]}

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
        if perks.get("intensidade") and str(key).casefold() == str(perks["intensidade"]).casefold():
            extra += 1                                         # Intensidade: +1 range on the chosen power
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
        if perks.get("intensidade") and str(key).casefold() == str(perks["intensidade"]).casefold():
            extra.append(("Intensidade", 2))
        for label, amount in extra:
            details = list(details) + [f"+{amount} ({label})"]
            total = int(total) + amount
        return details, total

    def _adjust_hit(self, con, attacker, target, amount, category, events, halved=False):
        """The amount that really lands: + healing bonus on allies (Cura
        Dirigida), + the healed one's VIGOR (Recuperação Acelerada), -
        physical reduction (Reforço Corporal / Densidade), - the items'
        RESISTÊNCIA of that type. A healer with Aura de Regeneração gets
        half of what they healed an ally. 10.16: + Necrose (a target its
        poisoner has Necrose on), ½ from the enemy a Supressão names
        (``halved``: Pele de Aço halved it already, they don't add up)."""
        amount = int(amount)
        if amount < 0:
            ally = attacker is not None and int(attacker["id"]) != int(target["id"])
            healer = research_bonus(self._defender_data(con, dict(attacker)) or {}) if ally else {}
            bonus = int(healer.get("cura_aliado") or 0)
            if bonus:
                events.append(f"{attacker['name']}'s Cura Dirigida: +{bonus} healing")
                amount -= bonus
            amount = -self._healing_received(con, target, -amount, events)
            if ally and healer.get("cura_retorno") and -amount // 2 > 0:
                self._heal_back(con, attacker, -amount // 2, events)
            return amount
        if amount == 0:
            return 0
        perks = research_bonus(self._defender_data(con, target) or {})
        necrosis = self._necrosis(con, target)
        if necrosis:
            amount += necrosis
            if not target.get("hidden"):
                events.append(f"{target['name']} is poisoned by someone with Necrose: +{necrosis} damage")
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
        armour = item_resistance(self._defender_data(con, target) or {}, category)
        if armour and amount > 0:
            # The items' RESISTÊNCIA (the GM sets it on the ficha), last.
            was, amount = amount, max(1, amount - armour)
            if amount != was and not target.get("hidden"):
                events.append(f"{target['name']}'s items (RESISTÊNCIA {armour}): damage {was} → {amount}")
        if not halved and amount > 0 and attacker is not None and self._suppressed(target, attacker):
            was, amount = amount, max(1, amount // 2)
            if not target.get("hidden"):
                events.append(f"{target['name']}'s Supressão against {attacker['name']}: damage {was} → {amount}")
        if amount > 1:
            amount = self._symbiosis(con, target, amount, events)
        return amount

    def _symbiosis(self, con, target, amount, events):
        """Simbiose: half of the final damage goes to the one linked (who
        can't reduce it). Returns what the target still takes."""
        for entry in self._conditions(target):
            if entry["name"] != SYMBIOSIS or not entry.get("by") or entry["by"] == int(target["id"]):
                continue
            row = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(entry["by"]),)).fetchone()
            if row is None or int(row["session_id"]) != int(target["session_id"]):
                continue
            linked = dict(row)
            hp, _max, _data = self._live_hp(con, linked)
            if hp <= 0:
                continue
            share = amount // 2
            before, after, _v, _m = self._set_hp(con, linked, hp - share)
            if not target.get("hidden"):
                events.append(f"Simbiose: {linked['name']} takes {share} of the hit on {target['name']}")
            self._state_events(con, linked, before, after, events)
            return amount - share
        return amount

    # ------------------------------------------- 10.16: perks the app applies
    @staticmethod
    def _conditions(pin):
        return clean_conditions(_stored((pin or {}).get("conditions_json"), list, []))

    def _necrosis(self, con, target):
        """+damage on a target poisoned (ENVENENADO) by a pin with Necrose."""
        best = 0
        for entry in self._conditions(target):
            if entry["name"] == POISON and entry.get("by"):
                poisoner = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(entry["by"]),)).fetchone()
                if poisoner is not None:
                    best = max(best, int(self._perks(con, dict(poisoner)).get("necrose") or 0))
        return best

    def _suppressed(self, target, attacker):
        """Supressão de Características Negativas: ``target`` halves what
        ``attacker`` deals while its SUPRESSÃO lasts."""
        return any(entry["name"] == SUPPRESSION and entry.get("by") == int(attacker["id"])
                   for entry in self._conditions(target))

    @staticmethod
    def _die_condition(data, key):
        """The ON HIT condition of a custom die (None without one)."""
        spec = ((data or {}).get("dados") or {}).get("custom", {}).get(str(key)) if data and key is not None else None
        if not isinstance(spec, dict):
            return None
        try:
            return clean_on_hit(spec.get("condicao"))
        except (ValueError, TypeError, AttributeError):
            return None

    def _after_hit(self, con, attacker, target, landed, condition, events):
        """A hit landed (``landed`` = what it took off; < 0 = healed):
        remember it for Reforço Ósseo and put the die's ON HIT condition on
        the target (a dodge / a 0 never does)."""
        landed = int(landed or 0)
        session = self._session(con, target["session_id"])
        if landed > 0 and session["status"] == "BATTLE":
            flags = self._flags(self._pin(con, target["id"]))
            if self._perks(con, target).get("anula_dano") or flags.get("ultimo_dano"):
                self._set_flag(con, target, "ultimo_dano", landed)
        if condition and landed != 0 and attacker is not None:
            self._inflict(con, attacker, self._pin(con, target["id"]), condition, events)
        if landed > 0 and attacker is not None and self._flags(self._pin(con, attacker["id"])).get("toxina") \
                and self._distance(attacker, target) <= 1:
            self._set_flag(con, attacker, "toxina", False)        # Toxina Celular: spent on this hit
            self._inflict(con, attacker, self._pin(con, target["id"]), {"nome": POISON, "rodadas": 2}, events)

    def _inflict(self, con, attacker, target, condition, events):
        """Put ``condition`` ({nome, rodadas}) on ``target``, caused by
        ``attacker`` (Contágio: its ENVENENADO lasts 1 more round). Uses the
        GM's rules for that name (CONDITIONS), like ADD CONDITION."""
        name = str(condition["nome"]).upper()
        rounds = condition.get("rodadas")
        row = con.execute("SELECT config_json FROM battle_condition_types WHERE name=?", (name,)).fetchone()
        config = None
        if row:
            try:
                config = clean_condition_config(_stored(row["config_json"], dict, None) or {})
            except (TypeError, ValueError, AttributeError):
                config = None
        if rounds is None and config:
            rounds = config.get("turnos")
        healing = bool(config) and config.get("efeito") == "CURA"
        if not healing and any(item["name"] == IMMUNE for item in self._conditions(target)):
            if not target.get("hidden"):
                events.append(f"{target['name']} is immune: no {name} (Imunidade Compartilhada)")
            return
        if not healing and name in (self._gear(con, target).get("imune") or []):
            if not target.get("hidden"):
                events.append(f"{target['name']}'s gear keeps {name} out")     # 10.23.1: the gas mask
            return
        attacker_perks = self._perks(con, dict(attacker))
        if name == POISON and rounds and attacker_perks.get("veneno_rodada"):
            rounds = int(rounds) + int(attacker_perks["veneno_rodada"])          # Contágio
        shorter = int(self._perks(con, target).get("condicao_duracao") or 0)
        if shorter and rounds and not healing:
            rounds = max(1, int(rounds) - shorter)                               # Resistência a Procedimentos
        entry = {"name": name, "rounds": rounds, "by": int(attacker["id"])}
        if config:
            entry["custom"] = config
        current = self._conditions(target)
        kept = [item for item in current if item["name"] != name] + [entry]
        con.execute("UPDATE battle_pins SET conditions_json=?, updated_at=? WHERE id=?",
                    (json.dumps(clean_conditions(kept), ensure_ascii=False), _now(), int(target["id"])))
        if not target.get("hidden"):
            events.append(f"{target['name']}: {name}" + (f" ({rounds} rounds)" if rounds else "")
                          + f" — from {attacker['name']}")
            self._event(con, target["session_id"], "CONDITION", name=target["name"], condition=name, rounds=rounds,
                        source="" if attacker.get("hidden") else attacker["name"])

    def _healing_received(self, con, pin, amount, events, data=None):
        """Recuperação Acelerada (10.15): every heal ``pin`` gets (item, ally,
        perk) heals + its VIGOR. ``amount`` > 0; returns the new amount."""
        amount = int(amount)
        if amount <= 0:
            return amount
        data = data if data is not None else self._defender_data(con, pin)
        if not data or not research_bonus(data).get("cura_recebida"):
            return amount
        vigor = max(0, int((data.get("atributos") or {}).get("vigor") or 0))
        if vigor and not pin.get("hidden"):
            events.append(f"{pin['name']}'s Recuperação Acelerada: +{vigor} healing")
        return amount + vigor

    def _heal_back(self, con, healer, amount, events):
        """Aura de Regeneração (10.15): healing an ally heals you half of it
        (up to your max VIDA; not while you are down)."""
        healer = self._pin(con, healer["id"])
        hp, max_hp, data = self._live_hp(con, healer)
        if hp <= 0 or hp >= max_hp:
            return
        amount = self._healing_received(con, healer, amount, events, data)
        before, after, value, _max = self._set_hp(con, healer, min(max_hp, hp + amount))
        if value > hp and not healer["hidden"]:
            events.append(f"{healer['name']} heals {value - hp} (Aura de Regeneração)")
        self._state_events(con, healer, before, after, events)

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
        bonus = rx.acerto_bonus(research_bonus(data), info["category"], info["ranged"]) + BattleService._gear_acerto(data)
        healing = str(dano).replace(" ", "").startswith("-")
        spec = ((data or {}).get("dados") or {}).get("custom", {}).get(str(key))
        shown = info["expr"] + (f"+{bonus}" if bonus > 0 else str(bonus) if bonus < 0 else "")
        info_out = {"acerto": "" if healing else tidy_expr(shown), "dano": dano,
                    "categoria": info["category"], "cura": healing, "padrao": is_builtin(spec)}
        if isinstance(spec, dict) and spec.get("si_mesmo"):
            info_out["si_mesmo"] = spec["si_mesmo"]        # 10.23: it hits its user too
        return info_out

    def _use_charge(self, con, session, pin, data, key):
        """10.23: the attack of an item with USES spends one (the last one
        spends the item: it leaves the INVENTÁRIO and the ficha's dice)."""
        spec = data["dados"]["custom"].get(str(key))
        row_id = spec.get("item") if isinstance(spec, dict) else None
        if not row_id:
            return ""
        try:
            from .inventory import spend_item_use
        except ImportError:
            from inventory import spend_item_use
        note = spend_item_use(con, row_id)
        if note and not pin["hidden"]:
            self._touch(con, session["id"], [f"{pin['name']}: {note}"])
        return note

    # --------------------------------------- 10.23: attacks that hit their user
    def _self_hit(self, con, session, pin, data, key, inside=False):
        """A die with ``si_mesmo`` (order.txt: unstable powers): SEMPRE hits
        its user every time it is used; AREA when the user stands in its
        area. Its DANO is rolled again for the user (a negative one heals),
        with the usual reductions; the ON HIT condition too."""
        spec = data["dados"]["custom"].get(str(key))
        mode = spec.get("si_mesmo") if isinstance(spec, dict) else ""
        if mode not in ("SEMPRE", "AREA") or (mode == "AREA" and not inside):
            return None
        me = self._pin(con, pin["id"])
        label, expr, modo = dice_for(data, key)
        hp, max_hp, _data = self._live_hp(con, me)
        if pin_state(hp, max_hp) == "DEFEATED" and not self._healing(expr):
            return None
        details, total = self._roll_damage(data, key, expr, modo, single=True)
        events = []
        landed = self._adjust_hit(con, me, me, total, self._category(data, key), events)
        hp, _max_hp, _target_data = self._live_hp(con, me)
        before, after, _hp, _max = self._set_hp(con, me, hp - int(landed))
        if int(landed) >= 0:
            line = f"⚠ {me['name']} is caught by their own {label}: {_amount_text(landed)}"
        else:
            line = f"✚ {me['name']}'s {label} heals them too: {_amount_text(landed)}"
        events = ([] if me["hidden"] else [line]) + events
        self._state_events(con, me, before, after, events)
        self._after_hit(con, me, me, landed, self._die_condition(data, key), events)
        if not me["hidden"]:
            self._event(con, session["id"], "DAMAGE", name=me["name"], target=me["name"], label=label, expr=expr,
                        modo=modo, details=[str(d) for d in details], total=landed, state=after, acerto=None)
        self._touch(con, session["id"], events)
        return {"total": int(landed), "state": after, "text": line}

    # ------------------------------------------- the damage, after the reaction
    # The user's order: the attack rolls its ACERTO, the one attacked picks a
    # reaction (its defence is the DT), and only then the DANO is rolled
    # (if it hit), with the block / research / item reductions after it.
    @staticmethod
    def _damage_spec(key, expr, modo, single=True, area=False):
        """What a hit request needs to roll its DANO later."""
        return {"key": None if key is None else str(key), "expr": str(expr or ""), "modo": modo or "quantitativo",
                "single": bool(single), "area": bool(area)}

    @staticmethod
    def _healing(expr):
        return str(expr or "").replace(" ", "").startswith("-")

    def _roll_spec(self, con, attacker, spec):
        """(details, total) of ``spec`` rolled now, with the attacker's research
        (its ficha as it is now; a pin without one rolls the bare formula)."""
        data = self._defender_data(con, dict(attacker)) if attacker is not None else None
        key = spec.get("key")
        if data is not None and key is not None and str(key) in data["dados"]["custom"]:
            return self._roll_damage(data, str(key), spec["expr"], spec["modo"], spec.get("single", True),
                                     spec.get("area", False))
        return rolar_expr(spec["expr"], spec.get("modo") or "quantitativo", self.rng)

    @staticmethod
    def _damage_pending(request):
        payload = request.get("payload") or {}
        return bool(payload.get("rolagem")) and not payload.get("dano_rolado")

    def _ensure_request_damage(self, con, request):
        """Roll a hit request's DANO now if it still waits for it (stored on
        the request: total, details). Old requests were rolled already."""
        if not self._damage_pending(request):
            return
        attacker = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(request["pin_id"]),)).fetchone()
        details, total = self._roll_spec(con, attacker, request["payload"]["rolagem"])
        payload = {**request["payload"], "dano_rolado": True}
        details = [str(item) for item in details]
        con.execute("UPDATE battle_damage_requests SET total=?, details_json=?, payload_json=? WHERE id=?",
                    (int(total), json.dumps(details, ensure_ascii=False), json.dumps(payload, ensure_ascii=False),
                     int(request["id"])))
        request.update(total=int(total), details=details, payload=payload)

    @staticmethod
    def _shared_roll(roll):
        """One roll for every target that doesn't react (an area hits them
        with the same DANO), rolled the first time it's needed."""
        box = {}

        def get():
            if "value" not in box:
                box["value"] = roll()
            return box["value"]

        get.rolled = lambda: box.get("value")
        return get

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
        bonus = rx.acerto_bonus(research_bonus(data), info["category"], info["ranged"]) + self._gear_acerto(data)
        expr = tidy_expr(info["expr"] + (f"+{bonus}" if bonus > 0 else str(bonus) if bonus < 0 else ""))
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
        if tiles_of(session["tiles_json"]).get(f"{x},{y}") in BLOCKING_TILES or (x, y) in self._barrier_cells(con, session["id"]):
            return None
        if self._pin_on(con, session["id"], x, y, pin["id"]):
            return None
        if self._flags(self._pin(con, pin["id"])).get("carregado_por"):
            return None                                   # (10.22: it rides on its carrier)
        con.execute("UPDATE battle_pins SET grid_x=?, grid_y=?, updated_at=? WHERE id=?", (x, y, _now(), int(pin["id"])))
        self._bring_along(con, session, self._pin(con, pin["id"]), [])
        if pin["kind"] == "PLAYER":
            self._reveal_around_players(con, session["id"])
        return x, y

    def _reaction_payload(self, con, session, attacker, target, acerto, total, auto):
        """What a hit request stores about its reaction (its ACERTO against
        this target: half cover, Leitura de Campo's mark)."""
        if acerto is None:
            return None
        acerto = self._acerto_against(con, session, attacker, target, acerto)
        why = self._cant_react(con, session, attacker, target, total)
        if why:
            return {"acerto": acerto, "estado": "SEM", "motivo": why}
        controller = self._controller(con, target)
        return {"acerto": acerto, "estado": "AGUARDANDO", "quem": "JOGADOR" if controller else "MESTRE",
                "controller": controller, "auto": bool(auto)}

    def _acerto_against(self, con, session, attacker, target, acerto):
        """10.16: the attack's ACERTO against one target. Marked by the
        attacker's side (Leitura de Campo): +2 and no half cover. Else a
        straight attack (not lobbed) through a HALF COVER tile rolls its
        ACERTO again and keeps the worse (desvantagem)."""
        if not acerto or attacker is None:
            return acerto
        acerto = dict(acerto)
        attacker_side = rx.side(attacker["kind"])
        for entry in self._conditions(self._pin(con, target["id"])):
            if entry["name"] != MARK or not entry.get("by"):
                continue
            marker = con.execute("SELECT kind FROM battle_pins WHERE id=?", (int(entry["by"]),)).fetchone()
            if marker is not None and rx.side(marker["kind"]) == attacker_side:
                acerto["total"] = int(acerto["total"]) + MARK_BONUS
                acerto["details"] = list(acerto.get("details") or []) + [f"+{MARK_BONUS} (Leitura de Campo)"]
                acerto["marcado"] = True
                return acerto
        if acerto.get("arco"):
            return acerto
        tiles = tiles_of(session.get("tiles_json") if "tiles_json" in session
                         else self._session(con, session["id"])["tiles_json"])
        origin = (int(attacker["grid_x"]), int(attacker["grid_y"]))
        here = (int(target["grid_x"]), int(target["grid_y"]))
        if origin == here or not any(tiles.get(f"{x},{y}") == "COVER" for x, y in cells_between(origin, here)[:-1]):
            return acerto
        try:
            _details, again = rolar_expr(str(acerto.get("expr") or "1d20"), "quantitativo", self.rng)
        except ValueError:
            return acerto
        first, again = int(acerto["total"]), int(again)
        acerto["total"] = min(first, again)
        acerto["desvantagem"] = [first, again]
        acerto["details"] = list(acerto.get("details") or []) + [
            f"half cover: rolled again {again}, keeps {acerto['total']}"]
        return acerto

    def _announce_reaction(self, con, session, attacker, target, reaction, events):
        """A player has to react: log line + Discord ping with !reagir."""
        if not reaction or reaction.get("estado") != "AGUARDANDO" or reaction.get("quem") != "JOGADOR":
            return
        acerto = reaction["acerto"]
        # The players decide from the GM's description: the ACERTO is the
        # GM's until the reaction is made (its own line shows it then).
        events.append(f"{target['name']} may react to {attacker['name']}'s attack")
        events.append(self._secret_hit_line(acerto, [target["name"]]))
        self._event(con, session["id"], "REACT", name=attacker["name"], target=target["name"],
                    label=str(reaction.get("label") or ""), mention=self._mention(con, target))

    @staticmethod
    def _secret_hit_line(acerto, names):
        return (f"{GM_ONLY}ACERTO {acerto['total']} ({acerto.get('expr') or '?'}) on {', '.join(names)}"
                " — hidden from the players until they react")

    def _hides_hit(self, con, targets):
        """A player answers for one of these targets (now or when the GM
        accepts): the ACERTO stays off the shared log."""
        return any(self._controller(con, self._pin(con, target["id"])) is not None for target in targets)

    def _strike(self, con, session, attacker, target, label, expr, modo, spec, roll_now, acerto, actor_id, events,
                category="fisico", condition=None):
        """An approved hit (the GM's own, or one the GM accepted out of turn):
        a pin a player answers for may react first (an ATTACK request that
        rolls its DANO and applies itself once they do); anything else is
        hit now with ``roll_now()`` (details, total). ``spec`` None = the
        damage is fixed already (the GM typed it). Returns the target's
        state, or None while it waits."""
        target = self._pin(con, target["id"])
        reaction = self._reaction_payload(con, session, attacker, target, acerto, 1, auto=True)
        # 10.20.2: an ALLY (or a player pin nobody is linked to) the GM answers for waits too: the GM picks
        # its reaction on the request card (before, it was hit at once: the GM couldn't react for allies).
        # Enemies hit by the GM's own attacks are still hit at once.
        gm_reacts = bool(reaction) and reaction.get("quem") == "MESTRE" and target.get("kind") != "ENEMY"
        if reaction and reaction.get("estado") == "AGUARDANDO" and (reaction["quem"] == "JOGADOR" or gm_reacts):
            reaction["label"] = label
            payload = {"reacao": reaction, "categoria": category, "condicao": condition}
            if spec is not None:
                details, total = [], 0
                payload.update(rolagem=spec, dano_rolado=False)
            else:
                details, total = roll_now()
            self._insert_request(con, session["id"], attacker, target["id"], actor_id, "ATTACK", label, expr, modo,
                                 details, total, payload)
            self._announce_reaction(con, session, attacker, target, reaction, events)
            return None
        details, total = roll_now()
        return self._hit(con, session["id"], attacker, target, label, expr, modo, details, total, events, category,
                         acerto, condition=condition)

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
        steel = "bsh_resistencia" in boosts
        if steel:
            # Pele de Aço (10.16): a reaction of its own, no roll: the damage is halved.
            if len(boosts) > 1:
                raise ValueError("Pele de Aço is a reaction of its own: don't add other reaction perks to it.")
            choice = rx.BLOQUEIO
        counter = None
        if choice == rx.CONTRA:
            if data is not None and data["dados"]["custom"]:
                if counter_key is None or str(counter_key) not in data["dados"]["custom"]:
                    raise ValueError("Pick the attack you strike back with (one of your custom dice).")
                if attacker is not None:
                    reach = (data["dados"]["custom"][str(counter_key)] or {}).get("alcance_max")
                    if reach and self._distance(target, dict(attacker)) > int(reach):
                        raise ValueError(f"{counter_key} only reaches an adjacent attacker: strike back with "
                                         "another attack.")
            elif data is None and counter_amount is None:
                raise ValueError("Type the damage of the strike back.")
            elif data is not None:
                raise ValueError(f"{target['name']} has no attack (custom die) to strike back with.")
        acerto = int(reaction["acerto"]["total"])
        instinct = "neu_instintiva" in boosts
        notes = []
        if second:
            self._write_sheet_fv(con, target["sheet_id"], data, int(data["forca_vontade_atual"]) - SECOND_REACTION_FV)
            notes.append(f"2nd reaction, −{SECOND_REACTION_FV} FV")
        flank = None if choice == rx.NENHUMA or instinct or steel else \
            self._flank_check(con, session, target, data, [])
        used = choice
        if flank is not None and not flank["passed"]:
            used = rx.NENHUMA                       # flanked and failed: the reaction is lost
        if steel:
            value = {"value": acerto, "base": acerto, "bonus": 0, "test": None,
                     "text": "Pele de Aço: no roll, the damage is halved"}
        elif instinct:
            value = {"value": acerto, "base": acerto, "bonus": 0, "test": None,
                     "text": "Reação Instintiva: works without rolling"}
        else:
            value = rx.defense(used, attributes, perks, data, self.rng)
            if "neu_calculo" in boosts and value["value"] is not None:
                value["value"] += CALCULO_BONUS
                value["text"] += f" + {CALCULO_BONUS} (Cálculo Instantâneo) = {value['value']}"
        # The DANO only now, after the reaction: a dodge that works never
        # rolls it.
        won = used != rx.NENHUMA and value["value"] is not None and int(value["value"]) >= acerto
        dodged = used == rx.ESQUIVA and won
        if not dodged:
            self._ensure_request_damage(con, request)
        rolled = None if dodged and self._damage_pending(request) else int(request["total"])
        if rolled is None:
            # Dodged before the roll: the hit is settled at 0, nothing to roll later.
            settled = {**request["payload"], "dano_rolado": True}
            con.execute("UPDATE battle_damage_requests SET total=0, details_json=?, payload_json=? WHERE id=?",
                        (json.dumps(["dodged: not rolled"]), json.dumps(settled, ensure_ascii=False),
                         int(request["id"])))
            request.update(total=0, details=["dodged: not rolled"], payload=settled)
        total = rolled or 0
        won, final = rx.outcome(used, value["value"], acerto, total, attributes, perks)
        if steel:
            won, final = True, (max(1, total // 2) if total > 0 else total)
        patient = used == rx.CONTRA and bool(perks.get("contra_paciente"))
        if patient:
            # The patient CONTRA (10.23: in Resposta Instantânea): it waits for the miss. A miss: no
            # damage and the strike back always lands; a hit: the full blow, and
            # the reaction isn't spent.
            final = 0 if won else total
        if used == rx.CONTRA and won:
            if data is not None:
                label, expr, modo = dice_for(data, counter_key)
                details, amount = rolar_expr(expr, modo, self.rng)
                counter = {"label": label, "expr": expr, "modo": modo, "details": [str(d) for d in details],
                           "total": max(0, int(amount))}
            else:
                counter = {"label": "CONTRA-ATAQUE", "expr": "", "modo": "quantitativo", "details": [],
                           "total": max(0, int(counter_amount or 0))}
        if choice != rx.NENHUMA and not (patient and not won):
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
        elif steel:
            text = f"{target['name']}: 🛡 Pele de Aço — no roll, the damage is halved"
        elif instinct:
            text = f"{target['name']}: {name} works without rolling (Reação Instintiva)"
        elif patient:
            text = (f"{target['name']}: patient {name} {value['value']} vs ACERTO {acerto} — "
                    + ("the attack misses, no damage" if won else "the attack hits; the reaction isn't spent"))
        else:
            verdict = "works" if won else "fails"
            text = f"{target['name']}: {name} {value['value']} vs ACERTO {acerto} — {verdict}"
        if notes:
            text += " (" + "; ".join(notes) + ")"
        if rolled is None:
            text += " · no damage roll"
        elif total > 0:
            text += f" · damage {total} → {final}" if final != total else f" · damage {total}"
        if counter:
            text += f" · strikes back with {counter['label']}: {counter['total']}"
        reaction.update({"estado": "FEITA", "escolha": choice, "usada": used, "defesa": value, "venceu": won,
                         "dano": final, "rolado": rolled, "texto": text, "flanco": flank, "contra": counter, "perks": boosts,
                         "segunda": second, "metade": steel})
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
        self._ensure_request_damage(con, request)
        reaction = request["payload"].get("reacao") or {}
        expected = int(reaction["dano"]) if reaction.get("estado") == "FEITA" else request["total"]
        changed = "" if amount == expected else f" (rolled {request['total']}, set by GM)"
        if request.get("details") == ["set by the GM"]:
            changed = " (set by the GM)"
        events = []
        if reaction.get("texto"):
            events.append(reaction["texto"])
        amount = self._adjust_hit(con, dict(pin) if pin else None, target,
                                  amount, str(request["payload"].get("categoria") or "fisico"), events,
                                  halved=bool(reaction.get("metade")) and reaction.get("estado") == "FEITA")
        hp, _max_hp, _data = self._live_hp(con, target)
        before, after, _hp, _max = self._set_hp(con, target, hp - amount)
        con.execute(
            "UPDATE battle_damage_requests SET status='ACCEPTED', applied=?, resolved_at=?, resolved_by=? WHERE id=?",
            (amount, _now(), int(actor_id), int(request["id"])),
        )
        events.append(f"{name} hit {target['name']} with {request['label']}: {amount} damage{changed}" if amount >= 0
                      else f"{name} healed {target['name']} with {request['label']}: {-amount}{changed}")
        self._state_events(con, target, before, after, events)
        try:
            on_hit = clean_on_hit(request["payload"].get("condicao"))
        except (ValueError, TypeError, AttributeError):
            on_hit = None
        self._after_hit(con, dict(pin) if pin else None, target, amount, on_hit, events)
        unseen = bool(target.get("hidden")) or hidden_by_fog(fog_of(session), target)
        if unseen:
            # 10.22: a player's guess at a tile hit someone hidden: the GM's lines, and one for everyone.
            events = [line if line.startswith(GM_ONLY) else GM_ONLY + line for line in events]
            events.append(f"{name}'s {request['label']} hits something unseen")
        if not (pin and pin["hidden"]) and not unseen:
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
            if not admin:
                counter_amount = None          # (the typed strike-back damage is the GM's call)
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

    def set_npc_attacks(self, pin_id, attacks, actor_id):
        """GM: save a pin's attacks (see ``clean_npc_attacks``)."""
        cleaned = clean_npc_attacks(attacks)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            for attack in cleaned:
                check_on_hit(con, attack.get("condicao"), attack["nome"])
            pin = self._locked_pin(con, pin_id)
            con.execute("UPDATE battle_pins SET attacks_json=?, updated_at=? WHERE id=?",
                        (json.dumps(cleaned, ensure_ascii=False), _now(), int(pin["id"])))
            self._touch(con, pin["session_id"])
        return cleaned

    def _saved_npc_attack(self, pin, index, expected_name):
        """(attacks, the one at ``index``): the pin's saved attacks as read now. An index out of range,
        or another attack there than the one the GM saw (``expected_name``), is ATTACK_CHANGED."""
        try:
            attacks = clean_npc_attacks(pin.get("attacks_json"))
        except ValueError:
            attacks = []
        if index is None:
            return attacks, None
        try:
            index = int(index)
        except (TypeError, ValueError):
            raise ValueError(ATTACK_CHANGED) from None
        if not 0 <= index < len(attacks):
            raise ValueError(ATTACK_CHANGED)
        if expected_name is not None and attacks[index]["nome"] != str(expected_name):
            raise ValueError(ATTACK_CHANGED)
        return attacks, attacks[index]

    def edit_npc_attack(self, pin_id, index, entry, actor_id, expected_name=None, copy=False, keep_shape=False):
        """GM: one saved attack of a pin, read and written in one transaction (the pin locked):
        ``index`` None adds ``entry``; ``entry`` None deletes the one at ``index``; ``copy`` adds
        ``entry`` as a new one. ``expected_name``: the attack the GM had open (another one there
        now = ATTACK_CHANGED, nothing saved). ``keep_shape``: the stored shape (``ataque``) stays
        (the phone can't edit shapes). Returns the saved attacks."""
        if entry is None and index is None:
            raise ValueError(ATTACK_CHANGED)
        if entry is not None and not isinstance(entry, dict):
            raise ValueError("The attack must be an object.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            attacks, current = self._saved_npc_attack(pin, index, expected_name)
            attacks = list(attacks)
            if entry is None:
                del attacks[int(index)]
            else:
                entry = dict(entry)
                if keep_shape:
                    entry.pop("ataque", None)
                    if current is not None and current.get("ataque"):
                        entry["ataque"] = current["ataque"]
                if index is None or copy:
                    attacks.append(entry)
                else:
                    attacks[int(index)] = entry
            cleaned = clean_npc_attacks(attacks)
            for attack in cleaned:
                check_on_hit(con, attack.get("condicao"), attack["nome"])
            con.execute("UPDATE battle_pins SET attacks_json=?, updated_at=? WHERE id=?",
                        (json.dumps(cleaned, ensure_ascii=False), _now(), int(pin["id"])))
            self._touch(con, pin["session_id"])
        return cleaned

    def fire_npc_attack(self, pin_id, index, expected_name, target_pin_id, aim, actor_id):
        """GM: roll the attack saved at ``index`` (named ``expected_name``) — read in the same
        transaction as the roll, so one reordered on the PC meanwhile is ATTACK_CHANGED. A shape
        is cast at ``aim`` (x, y); a single-target one hits ``target_pin_id``. As ``npc_attack``."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            _attacks, attack = self._saved_npc_attack(pin, index, expected_name)
            if attack is None:
                raise ValueError(ATTACK_CHANGED)
            label, acerto, dano, categoria, shape, on_hit = self._npc_attack_args(
                attack["nome"], attack["acerto"], attack["dano"], attack.get("ataque"),
                attack.get("categoria", "fisico"), attack.get("condicao"))
            if shape:
                if aim is None:
                    raise ValueError("Click where it goes on the map.")
                return self._npc_shape_in(con, pin_id, label, acerto, dano, actor_id, aim, shape, categoria,
                                          on_hit)
            if target_pin_id is None:
                raise ValueError("Pick someone else on this map as the target.")
            return self._npc_single_in(con, pin_id, target_pin_id, label, acerto, dano, actor_id, categoria,
                                       on_hit)

    def npc_attack(self, pin_id, target_pin_id, label, acerto, dano, actor_id, aim=None, ataque=None,
                   categoria="fisico", condicao=None):
        """GM: an attack by a pin without a ficha (or any pin): the GM types
        its ACERTO and DANO (formulas like 1d20+3 / 2d6+1, or numbers), or
        uses one it saved on the pin. With a shape (``ataque``) it is cast at
        the cell ``aim`` and hits everyone the shape hits."""
        label, acerto, dano, categoria, shape, on_hit = self._npc_attack_args(label, acerto, dano, ataque,
                                                                              categoria, condicao)
        if shape:
            return self._npc_shape_attack(pin_id, label, acerto, dano, actor_id, aim, shape, categoria, on_hit)
        with self.db.connect() as con:
            return self._npc_single_in(con, pin_id, target_pin_id, label, acerto, dano, actor_id, categoria, on_hit)

    @staticmethod
    def _npc_attack_args(label, acerto, dano, ataque, categoria, condicao):
        """npc_attack's checks before anything is read: (label, acerto, dano, categoria, shape, on_hit)."""
        label = " ".join(str(label or "").split())[:30] or "Ataque"
        acerto = str(acerto or "").replace(" ", "") or DEFAULT_ACERTO
        dano = str(dano or "").replace(" ", "")
        categoria = categoria if categoria in NPC_CATEGORIES else "fisico"
        if not dano:
            raise ValueError("Type the DANO (a number or a roll like 2d6+1).")
        shape = clean_attack(ataque) if isinstance(ataque, dict) else None
        on_hit = clean_on_hit(condicao)               # ENVENENADO 2: its origin is this pin
        return label, acerto, dano, categoria, shape, on_hit

    def _npc_single_in(self, con, pin_id, target_pin_id, label, acerto, dano, actor_id, categoria, on_hit):
        """npc_attack on one target, inside the caller's transaction."""
        self._admin(con, actor_id)
        viewer = self._viewer(con, actor_id)
        pin = self._locked_pin(con, pin_id)
        session = self._session(con, pin["session_id"])
        if session["status"] != "BATTLE":
            raise ValueError("Attacks are for a live battle.")
        check_on_hit(con, on_hit, label)        # (a typo did nothing, silently)
        self._spend_action(con, session, pin, True)
        target = self._pin(con, target_pin_id)
        if target["session_id"] != pin["session_id"] or target["id"] == pin["id"]:
            raise ValueError("Pick someone else on this map as the target.")
        rolar_expr(dano, "quantitativo", random.Random(0))                   # (checks the formula first)
        hit_details, hit = rolar_expr(acerto, "quantitativo", self.rng)      # attack first...
        acerto_roll = {"expr": acerto, "formula": acerto, "details": [str(d) for d in hit_details],
                       "total": int(hit), "category": categoria, "bonus": 0}
        spec = self._damage_spec(None, dano, "quantitativo")
        roll_now = self._shared_roll(lambda: rolar_expr(dano, "quantitativo", self.rng))   # ...then damage
        events = []
        state = self._strike(con, session, pin, target, label, dano, "quantitativo", spec, roll_now,
                             acerto_roll, viewer["id"], events, categoria, condition=on_hit)
        rolled = roll_now.rolled()
        if not pin["hidden"]:
            events.insert(0, f"{pin['name']} attacks {target['name']} with {label}"
                          + (f": ACERTO {hit}, {_amount_text(rolled[1])}" if rolled
                             else " (damage after the reaction)"))
        self._touch(con, session["id"], events)
        return {"label": label, "acerto": int(hit), "total": int(rolled[1]) if rolled else None, "state": state,
                "waiting": state is None and rolled is None, "targets": [target["name"]]}

    def _npc_shape_attack(self, pin_id, label, acerto, dano, actor_id, aim, shape, categoria, on_hit=None):
        """An NPC attack with a shape: everyone it hits; who can react does,
        the others share one DANO. Leaves its zone / trap / barrier too."""
        if aim is None:
            raise ValueError("Click where it goes on the map.")
        with self.db.connect() as con:
            return self._npc_shape_in(con, pin_id, label, acerto, dano, actor_id, aim, shape, categoria, on_hit)

    def _npc_shape_in(self, con, pin_id, label, acerto, dano, actor_id, aim, shape, categoria, on_hit):
        """_npc_shape_attack inside the caller's transaction."""
        self._admin(con, actor_id)
        viewer = self._viewer(con, actor_id)
        pin = self._locked_pin(con, pin_id)
        session = self._session(con, pin["session_id"])
        if session["status"] != "BATTLE":
            raise ValueError("Attacks are for a live battle.")
        check_on_hit(con, on_hit, label)        # (a typo did nothing, silently)
        self._spend_action(con, session, pin, True)
        board = self._board(con, session, True)
        shot = resolve((int(pin["grid_x"]), int(pin["grid_y"])), shape, (int(aim[0]), int(aim[1])), board,
                       caster=pin, ignore_range=True)
        if not shot["ok"]:
            raise ValueError(shot["error"])
        targets = shot["hits"] if deals_damage_now(shape) else []
        lasting = effect_cells(shot, board)
        if not targets and not lasting:
            raise ValueError("Nobody is hit there.")
        events = []
        if lasting:
            self._place_effect(con, session, pin, viewer, True, label, dano, "quantitativo", shape, lasting,
                               events)
        states, hit = {}, None
        if targets:
            rolar_expr(dano, "quantitativo", random.Random(0))
            hit_details, hit = rolar_expr(acerto, "quantitativo", self.rng)          # one ACERTO, first
            acerto_roll = {"expr": acerto, "formula": acerto, "details": [str(d) for d in hit_details],
                           "total": int(hit), "category": categoria, "bonus": 0,
                           "arco": shape.get("trajetoria") == "ARCO"}
            spec = self._damage_spec(None, dano, "quantitativo", single=len(targets) == 1,
                                     area=self._is_area(shape))
            roll_now = self._shared_roll(lambda: rolar_expr(dano, "quantitativo", self.rng))
            line = len(events)
            for target in targets:
                states[target["name"]] = self._strike(con, session, pin, target, label, dano, "quantitativo",
                                                      spec, roll_now, acerto_roll, viewer["id"], events,
                                                      categoria, condition=on_hit)
            rolled = roll_now.rolled()
            if not pin["hidden"]:
                waits = any(state is None for state in states.values())
                events.insert(line, f"{pin['name']} uses {label} on {', '.join(t['name'] for t in targets)}"
                                    + ("" if waits else f": ACERTO {hit}")
                                    + (f", {_amount_text(rolled[1])}" if rolled else ""))
        else:
            rolled = None
        self._touch(con, session["id"], events)
        waiting = [name for name, state in states.items() if state is None]
        return {"label": label, "acerto": int(hit) if hit is not None else None,
                "total": int(rolled[1]) if rolled else None, "state": None, "states": states,
                "waiting": bool(waiting), "targets": [t["name"] for t in targets], "placed": bool(lasting)}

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
                               counter_amount=None, perks=()):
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
                amount = None if amount is None else int(amount)   # negative = healing, like the roll
                events = []
                if request["kind"] == "MOVE":
                    state = self._accept_move(con, session, request, dict(pin), events)
                else:
                    state = self._accept_action(con, session, request, dict(pin), amount, events)
                amount = request["total"] if amount is None else amount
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
                events = [f"GM {verb} {name}'s {request['label']} on {target_name}"]
                if pin is not None and self._refund_action(con, session, request, dict(pin)):
                    events.append(f"{name} gets the standard action back")
                self._touch(con, session["id"], events)
                return None
            info = request["payload"].get("reacao") or {}
            if amount is not None and self._damage_pending(request):
                # The GM typed the damage: nothing left to roll.
                payload = {**request["payload"], "dano_rolado": True}
                con.execute("UPDATE battle_damage_requests SET total=?, details_json=?, payload_json=? WHERE id=?",
                            (int(amount), json.dumps(["set by the GM"]), json.dumps(payload, ensure_ascii=False),
                             int(request["id"])))
                request.update(total=int(amount), details=["set by the GM"], payload=payload)
            if info.get("estado") == "AGUARDANDO":
                # The GM answers for an NPC, or doesn't wait for a player.
                self._do_react(con, session, request, reaction or rx.NENHUMA, counter_key, counter_amount,
                               perks if reaction else ())
                info = request["payload"]["reacao"]
            self._ensure_request_damage(con, request)
            if amount is None:
                amount = int(info["dano"]) if info.get("estado") == "FEITA" else request["total"]
            return self._apply_hit_request(con, session, request, pin, target, int(amount), actor_id)

    # ------------------------------------------------------ USAR PERK
    # ------------------------------------- 10.16: aura switch, Reforço Ósseo
    def _own_or_admin(self, con, pin_id, actor_id, what):
        viewer = self._viewer(con, actor_id)
        pin = self._locked_pin(con, pin_id)
        session = self._session(con, pin["session_id"])
        if not is_admin_role(viewer["role"]):
            if not self._owns(con, pin, viewer):
                raise PermissionError(f"Only {pin['name']}'s player (or the GM) can use {what}.")
            self._require_view(con, session, viewer)
        if session["status"] != "BATTLE":
            raise ValueError(f"{what} is used during a battle.")
        return viewer, pin, session

    def set_aura(self, pin_id, on, actor_id):
        """Aura de Regeneração on / off: a free action, any time in the
        battle. While on, it heals the allies around at their turn start and
        costs 1d3 FV at the start of each of your turns."""
        with self.db.connect() as con:
            _viewer, pin, session = self._own_or_admin(con, pin_id, actor_id, "Aura de Regeneração")
            if not self._perks(con, pin).get("aura_cura"):
                raise ValueError(f"{pin['name']} doesn't have Aura de Regeneração (on the main ficha ★).")
            on = bool(on)
            if on and int((self._defender_data(con, pin) or {}).get("forca_vontade_atual") or 0) <= 0:
                raise ValueError("No FV left to keep the aura on.")
            self._set_flag(con, pin, "aura_on", on)
            events = [] if pin["hidden"] else [
                f"{pin['name']} turns Aura de Regeneração {'ON (1d3 FV per turn)' if on else 'OFF'}"]
            self._touch(con, session["id"], events)
            return on

    def _aura_upkeep(self, con, pin, events):
        """Start of the aura holder's own turn: pay 1d3 FV, or the aura goes off."""
        if not self._flags(pin).get("aura_on"):
            return
        data = self._defender_data(con, pin)
        details, cost = rolar_expr(AURA_FV, "quantitativo", self.rng)
        fv = int((data or {}).get("forca_vontade_atual") or 0)
        if data is None or fv < int(cost):
            self._set_flag(con, pin, "aura_on", False)
            if not pin["hidden"]:
                events.append(f"{pin['name']}'s Aura de Regeneração goes off: not enough FV ({cost} needed)")
            return
        self._write_sheet_fv(con, pin["sheet_id"], data, fv - int(cost))
        if not pin["hidden"]:
            events.append(f"{pin['name']} keeps Aura de Regeneração on: −{cost} FV ({AURA_FV}: "
                          f"{', '.join(str(d) for d in details)})")

    def _reforco_left(self, con, pin, session=None):
        """What Reforço Ósseo would undo now (0 = can't): up to 3 × VIGOR of
        the last hit, 1x per battle."""
        data = self._defender_data(con, pin)
        perks = research_bonus(data or {})
        if not perks.get("anula_dano"):
            return 0
        last = int(self._flags(pin).get("ultimo_dano") or 0)
        if last <= 0:
            return 0
        session = session or self._session(con, pin["session_id"])
        sheet = self._sheet(con, pin.get("sheet_id")) or {}
        if self._perk_uses(con, session, str(sheet.get("owner_discord_id") or "")).get("bio_osseo"):
            return 0
        vigor = max(0, int(((data or {}).get("atributos") or {}).get("vigor") or 0))
        return min(last, int(perks["anula_dano"]) * vigor)

    def use_reforco(self, pin_id, actor_id):
        """Reforço Ósseo (10.16): after a hit (its damage is known, block and
        reductions counted), undo up to 3 × VIGOR of it. 1x per battle; the
        player decides, no GM needed. Returns the VIDA given back."""
        with self.db.connect() as con:
            _viewer, pin, session = self._own_or_admin(con, pin_id, actor_id, "Reforço Ósseo")
            if not self._perks(con, pin).get("anula_dano"):
                raise ValueError(f"{pin['name']} doesn't have Reforço Ósseo (on the main ficha ★).")
            amount = self._reforco_left(con, pin, session)
            if amount <= 0:
                raise ValueError("Reforço Ósseo: nothing to undo (take a hit first; 1x per battle; VIGOR 0 "
                                 "undoes nothing).")
            last = int(self._flags(pin).get("ultimo_dano") or 0)
            hp, _max_hp, _data = self._live_hp(con, pin)
            before, after, _hp, _max = self._set_hp(con, pin, hp + amount)
            self._set_flag(con, pin, "ultimo_dano", 0)
            self._record_perk_use(con, session, pin, "bio_osseo", "Reforço Ósseo", f"undid {amount} of {last}")
            events = [] if pin["hidden"] else [
                f"{pin['name']} uses Reforço Ósseo: {amount} of the last hit's {last} damage undone"]
            self._state_events(con, pin, before, after, events)
            if not pin["hidden"]:
                self._event(con, session["id"], "PERK", name=pin["name"], perk="Reforço Ósseo",
                            effect=f"−{amount} de dano do último golpe", note="", app=True)
            self._touch(con, session["id"], events)
            return amount

    def _discord_own_pin(self, discord_id):
        with self.db.connect() as con:
            user = con.execute("SELECT id FROM users WHERE discord_id=? AND active=1",
                               (str(discord_id or "").strip(),)).fetchone() if discord_id else None
            if not user:
                raise ValueError("Ligue sua conta do LSH primeiro (!vincular).")
            _session, pin = self._discord_pin(con, str(discord_id).strip())
        if pin is None:
            raise ValueError("Você não está numa batalha agora (ou sua ficha principal ★ não está nela).")
        return int(user["id"]), pin

    def set_aura_for_discord(self, discord_id, on=None):
        """``!aura [on|off]`` (no word: switch it)."""
        user_id, pin = self._discord_own_pin(discord_id)
        if on is None:
            on = not self._flags(pin).get("aura_on")
        return {"on": self.set_aura(pin["id"], on, user_id), "pin": pin["name"]}

    def use_reforco_for_discord(self, discord_id):
        """``!osseo``."""
        user_id, pin = self._discord_own_pin(discord_id)
        return {"amount": self.use_reforco(pin["id"], user_id), "pin": pin["name"]}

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
                "target": is_target_perk(key),
                # 10.19: how the ✨ USAR PERK window uses it
                "direct": is_direct(key), "reaction": key in REACTION_PERKS,
                "spec": {name: (list(value) if isinstance(value, tuple) else value)
                         for name, value in use_spec(key).items()},
                "test": list(TEST_BONUS[key][0]) if key in TEST_BONUS else None,
                "test_bonus": TEST_BONUS[key][1] if key in TEST_BONUS else 0,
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
            if payload.get("teste"):
                continue                       # a test bonus: not the perk's 1x use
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

    def request_perk(self, pin_id, node_key, note, actor_id, target_pin_id=None, choice=None, amount=None):
        """✨ USAR PERK. A perk the app applies (10.19: most of them; see
        perks.USE_SPECS) is used at once, on ``target_pin_id`` (or the pin
        named in ``note``, from Discord) with ``choice`` / ``amount`` when it
        asks for them. A situational test bonus (Aprimoramento Estrutural...)
        and anything else is a request the GM approves (the GM's own: at
        once). Returns {pending, request_id, target?}."""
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
            if option["key"] in REACTION_PERKS and option["key"] not in TEST_BONUS:
                raise ValueError(f"{option['name']} is used inside a reaction: pick it in the REACT! box "
                                 "(or !reagir) when you are attacked.")
            test = option["key"] in TEST_BONUS
            if option["left"] == 0 and not test:
                raise ValueError(f"{option['name']} was already used ({option['limit']}).")
            if is_direct(option["key"]):
                return self._use_direct_perk(con, session, pin, viewer, option, target_pin_id, note, choice, amount)
            sheet = self._sheet(con, pin.get("sheet_id"))
            payload = {"node_key": option["key"], "note": note, "effect": option["effect"],
                       "owner": str(sheet.get("owner_discord_id") or ""),
                       "battle_start": self._battle_start(con, session["id"])}
            if test:
                attributes, _bonus = TEST_BONUS[option["key"]]
                picked = _plain(choice if choice is not None else note).split(" ")[0] if (choice or note) else ""
                picked = picked if picked in attributes else (attributes[0] if len(attributes) == 1 else picked)
                if picked not in attributes:
                    raise ValueError(f"{option['name']}: pick the test it is for ("
                                     + ", ".join(ATTRIBUTE_LABELS[name] for name in attributes) + ").")
                payload.update(teste=picked)      # (a test bonus doesn't spend a 1x reaction perk)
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

    # ------------------------------------------- 10.19: perks the app applies
    @staticmethod
    def _distance(a, b):
        return max(abs(int(a["grid_x"]) - int(b["grid_x"])), abs(int(a["grid_y"]) - int(b["grid_y"])))

    @staticmethod
    def _pin_from_note(pins, note):
        """Discord: 'Kai 3' / 'Capanga 1 ENVENENADO' -> (the pin whose name
        starts the note, the rest)."""
        text = str(note or "").strip()
        best = None
        for pin in pins:
            name = str(pin["name"])
            if text.casefold() == name.casefold() or text.casefold().startswith(name.casefold() + " "):
                if best is None or len(name) > len(best["name"]):
                    best = pin
        if best is None:
            return None, text
        return best, text[len(best["name"]):].strip()

    def _use_direct_perk(self, con, session, pin, viewer, option, target_pin_id, note, choice, amount):
        key, name = option["key"], option["name"]
        spec = use_spec(key)
        admin = is_admin_role(viewer["role"])
        pins = [dict(row) for row in self._pins(con, session["id"])]
        me = next(other for other in pins if other["id"] == pin["id"])
        target, kind = None, spec.get("alvo")
        if not kind and choice is None and note:
            choice = note                                # Discord: '!perk corpo | FILTROS'
        if kind:
            if target_pin_id is not None:
                target = next((other for other in pins if other["id"] == int(target_pin_id)), None)
            elif note:
                target, rest = self._pin_from_note(pins, note)
                if rest and choice is None:
                    choice = rest
                if rest and amount is None and rest.isdigit():
                    amount = int(rest)
            if target is None:
                raise ValueError(f"{name}: pick who it is used on.")
            if not admin and target["id"] != me["id"] and (target["hidden"] or hidden_by_fog(fog_of(session), target)):
                raise ValueError("You can't see that target.")
            same = rx.side(target["kind"]) == rx.side(me["kind"])
            if kind == "INIMIGO" and (same or target["id"] == me["id"]):
                raise ValueError(f"{name} is used on an enemy.")
            if kind in ("ALIADO", "ALIADO_ADJ", "CAIDO", "CAIDO_ADJ") and (not same or target["id"] == me["id"]):
                raise ValueError(f"{name} is used on an ally.")
            if kind == "ALIADO_OU_VOCE" and not same:
                raise ValueError(f"{name} is used on you or an ally.")
            if (kind in ("ALIADO_ADJ", "CAIDO_ADJ") or (kind == "ALIADO_OU_VOCE" and target["id"] != me["id"])) \
                    and self._distance(me, target) > 1:
                raise ValueError(f"{name}: {target['name']} must be next to you.")
            if kind in ("CAIDO", "CAIDO_ADJ") and self._live_hp(con, target)[0] > 0:
                raise ValueError(f"{name}: {target['name']} isn't down (0 VIDA).")
            if kind == "QUALQUER" and self._distance(me, target) > int(spec.get("alcance") or 4):
                raise ValueError(f"{name}: {target['name']} is more than {spec.get('alcance') or 4} blocks away.")
        if self._live_hp(con, me)[0] <= 0:
            raise ValueError(f"{me['name']} is down (0 VIDA) and can't use {name}.")
        mine = session.get("turn_pin_id") == me["id"] and int(session.get("battle_round") or 0) >= 1
        if (spec.get("acao") == "padrao" or spec.get("extra")) and not mine and not admin:
            raise ValueError(f"{name} is used on your own turn"
                             + (" (it costs your standard action)." if spec.get("acao") == "padrao" else "."))
        if spec.get("por_turno") and self._flags(self._pin(con, me["id"])).get("simultaneo"):
            raise ValueError(f"{name}: once per turn.")
        data = self._defender_data(con, me)
        cost = int(spec.get("fv") or 0)
        if cost:
            have = int((data or {}).get("forca_vontade_atual") or 0)
            if data is None or have < cost:
                raise ValueError(f"{name} costs {cost} FV and {me['name']} has {have}.")
        events = []
        if spec.get("acao") == "padrao":
            self._spend_action(con, session, me, admin)          # (refused when it's already spent)
        line, note_text = self._perk_effect(con, session, me, target, key, name, spec, choice, amount, data, pins,
                                            events)
        if cost:
            # (paid after the checks of the effect; the ficha is read again: the effect may have changed it)
            fresh = self._defender_data(con, me)
            self._write_sheet_fv(con, me["sheet_id"], fresh, int(fresh["forca_vontade_atual"]) - cost)
            line += f" (−{cost} FV)"
        self._record_perk_use(con, session, me, key, name, note_text)
        if not me["hidden"]:
            events.insert(0, line)
            self._event(con, session["id"], "PERK", name=me["name"], perk=name, effect=option.get("effect") or "",
                        note=note_text, app=True)
        self._touch(con, session["id"], events)
        return {"pending": False, "request_id": None, "target": target["name"] if target else None,
                "text": line}

    def _heal_pin(self, con, pin, amount, events, bonus=True):
        """Heal a pin up to its max VIDA (+ Recuperação Acelerada). Returns what it healed."""
        pin = self._pin(con, pin["id"])
        hp, max_hp, data = self._live_hp(con, pin)
        if amount <= 0 or hp >= max_hp:
            return 0
        if bonus:
            amount = self._healing_received(con, pin, amount, events, data)
        before, after, value, _max = self._set_hp(con, pin, min(max_hp, hp + amount))
        self._state_events(con, pin, before, after, events)
        return value - hp

    def _drop_condition(self, con, pin, wanted):
        """Remove ``wanted`` (or the first bad condition) from a pin. Returns its name or ''."""
        pin = self._pin(con, pin["id"])
        current = self._conditions(pin)
        wanted = str(wanted or "").strip().upper()
        if wanted:
            found = next((entry for entry in current if entry["name"] == wanted), None)
            if found is None:
                raise ValueError(f"{pin['name']} doesn't have {wanted}.")
        else:
            found = next((entry for entry in current if entry["name"] not in GOOD_CONDITIONS), None)
        if found is None:
            return ""
        kept = [entry for entry in current if entry is not found]
        con.execute("UPDATE battle_pins SET conditions_json=?, updated_at=? WHERE id=?",
                    (json.dumps(kept, ensure_ascii=False), _now(), int(pin["id"])))
        return found["name"]

    def _put_condition(self, con, pin, entry):
        pin = self._pin(con, pin["id"])
        kept = [item for item in self._conditions(pin) if item["name"] != entry["name"]] + [entry]
        con.execute("UPDATE battle_pins SET conditions_json=?, updated_at=? WHERE id=?",
                    (json.dumps(clean_conditions(kept), ensure_ascii=False), _now(), int(pin["id"])))

    def _last_hit_by(self, con, session, me):
        """(event payload, target pin) of the last hit ``me`` landed in this battle."""
        start = self._battle_start(con, session["id"])
        for row in con.execute(
                "SELECT payload_json FROM battle_events WHERE session_id=? AND kind='DAMAGE' AND id>? ORDER BY id DESC",
                (int(session["id"]), start)).fetchall():
            payload = _stored(row["payload_json"], dict, {})
            if payload.get("name") != me["name"] or int(payload.get("total") or 0) <= 0:
                continue
            target = next((pin for pin in self._pins(con, session["id"]) if pin["name"] == payload.get("target")),
                          None)
            if target is not None:
                return payload, target
        return None, None

    def _last_roll_by(self, con, session, me):
        start = self._battle_start(con, session["id"])
        for row in con.execute(
                "SELECT payload_json FROM battle_events WHERE session_id=? AND kind='ROLL' AND id>? ORDER BY id DESC",
                (int(session["id"]), start)).fetchall():
            payload = _stored(row["payload_json"], dict, {})
            if payload.get("name") == me["name"]:
                return payload
        return None

    def _perk_effect(self, con, session, me, target, key, name, spec, choice, amount, data, pins, events):
        """What one perk does (see perks.USE_SPECS). Returns (log line, note)."""
        attributes = (data or {}).get("atributos") or {}
        mente = max(0, int(attributes.get("mente") or 0))
        who = me["name"]
        if key == "bio_tecidos":
            removed = self._drop_condition(con, me, choice)
            _rolled, heal = rolar_expr("2d3+VIGOR", "quantitativo", self.rng, attributes=attributes)
            healed = self._heal_pin(con, me, max(0, int(heal)), events)
            return (f"{who} uses {name}: heals {healed}" + (f" and shakes off {removed}" if removed else ""),
                    removed or "")
        if key in ("pod_multi", "neu_simultaneo"):
            kind = spec.get("extra") or "poder"
            current = self._pin(con, me["id"])
            extra = dict(self._flags(current).get("acao_extra") or {})
            extra[kind] = int(extra.get(kind) or 0) + 1
            self._set_flag(con, current, "acao_extra", extra)
            if spec.get("por_turno"):
                self._set_flag(con, current, "simultaneo", True)
            what = "one more standard action this turn, for a power" if kind == "poder" else \
                "one more standard action this turn, for a weapon or an item"
            return f"{who} uses {name}: {what}", ""
        if key == "pod_eficiencia":
            self._set_flag(con, me, "poder_gratis", True)
            return f"{who} uses {name}: the next power costs no FV", ""
        if key in ("bsh_selecao", "bsh_potencial"):
            return self._roll_perk(con, session, me, key, name, choice)
        if key == "bsh_ambiental":
            wanted = str(choice or "").strip().upper()
            picked = next((option for option in ADAPTATIONS if option.startswith(wanted)), None) if wanted else None
            if picked is None:
                raise ValueError(f"{name}: pick the adaptation (" + ", ".join(ADAPTATIONS) + ").")
            current = [entry for entry in self._conditions(self._pin(con, me["id"])) if entry["name"] not in ADAPTATIONS]
            con.execute("UPDATE battle_pins SET conditions_json=? WHERE id=?",
                        (json.dumps(current + [{"name": picked, "rounds": None, "by": int(me["id"])}],
                                    ensure_ascii=False), int(me["id"])))
            extra = f" (+{FILTER_BONUS} on saves against poison and gas)" if picked == "FILTROS" else ""
            return f"{who} uses {name}: {picked} until the battle ends{extra}", picked
        if key == "cel":
            try:
                amount = int(amount if amount is not None else 5)
            except (TypeError, ValueError):
                raise ValueError(f"{name}: how much VIDA (1 to 5)?") from None
            low, high = spec.get("quantia") or (1, 5)
            if not low <= amount <= high:
                raise ValueError(f"{name}: from {low} to {high} VIDA.")
            hp, _max, _data = self._live_hp(con, self._pin(con, me["id"]))
            if hp - amount < 1:
                raise ValueError(f"{name}: {who} has {hp} VIDA (keeps at least 1).")
            their_hp, their_max, _their = self._live_hp(con, self._pin(con, target["id"]))
            if their_hp >= their_max:
                raise ValueError(f"{name}: {target['name']} is at full VIDA (yours would be lost).")
            amount = min(amount, their_max - their_hp)             # never more than it can take
            before, after, _v, _m = self._set_hp(con, self._pin(con, me["id"]), hp - amount)
            self._state_events(con, self._pin(con, me["id"]), before, after, events)
            given = self._heal_pin(con, target, amount, events, bonus=False)
            return f"{who} uses {name}: {amount} VIDA to {target['name']} (+{given})", f"{amount} → {target['name']}"
        if key == "cel_cicatrizacao":
            done = [int(value) for value in self._flags(self._pin(con, me["id"])).get("estabilizados") or []]
            if int(target["id"]) in done:
                raise ValueError(f"{name}: {target['name']} was already stabilized this battle.")
            target_now = self._pin(con, target["id"])
            _hp, max_hp, _d = self._live_hp(con, target_now)
            before, after, value, _m = self._set_hp(con, target_now, min(max_hp, 1 + mente))
            self._state_events(con, target_now, before, after, events)
            self._set_flag(con, me, "estabilizados", done + [int(target["id"])])
            return f"{who} uses {name}: {target['name']} is back with {value} VIDA", target["name"]
        if key == "cel_profunda":
            details, heal = rolar_expr("2d6+MENTE", "quantitativo", self.rng, attributes=attributes)
            healed = []
            for other in pins:
                if rx.side(other["kind"]) != rx.side(me["kind"]) or self._distance(me, other) > 3:
                    continue
                if self._live_hp(con, self._pin(con, other["id"]))[0] <= 0:
                    continue
                gained = self._heal_pin(con, other, max(0, int(heal)), events)
                if gained and not other["hidden"]:
                    healed.append(f"{other['name']} +{gained}")
            return (f"{who} uses {name} (2d6 + MENTE: {heal}): " + (", ".join(healed) or "nobody needed it"),
                    str(heal))
        if key == "cel_tecidual":
            other = self._pin(con, target["id"])
            other_data = self._defender_data(con, other)
            if other_data is None:
                raise ValueError(f"{name}: {target['name']} has no ficha (no FV).")
            _d, gift = rolar_expr("1d4+MENTE", "quantitativo", self.rng, attributes=attributes)
            fv, max_fv = int(other_data["forca_vontade_atual"]), int(other_data["forca_vontade"])
            new = min(max_fv, fv + max(0, int(gift)))
            self._write_sheet_fv(con, other["sheet_id"], other_data, new)
            return f"{who} uses {name}: {target['name']} +{new - fv} FV", target["name"]
        if key == "cel_orgaos":
            self._put_condition(con, target, {"name": SYMBIOSIS, "rounds": None, "by": int(me["id"])})
            return (f"{who} uses {name} on {target['name']}: half of the damage it takes goes to {who} until the "
                    "battle ends"), target["name"]
        if key == "cel_estrutural":
            target_now = self._pin(con, target["id"])
            _hp, max_hp, _d = self._live_hp(con, target_now)
            before, after, value, _m = self._set_hp(con, target_now, max(1, int(max_hp) // 2))
            self._state_events(con, target_now, before, after, events)
            return f"{who} uses {name}: {target['name']} is back with {value} VIDA", target["name"]
        if key == "cel_adaptacao":
            self._set_flag(con, me, "toxina", True)
            return f"{who} uses {name}: the next melee hit that lands poisons (ENVENENADO 2)", ""
        if key == "cel_atmosferica":
            hit = [other for other in pins if self._distance(other, target) <= 1]
            for other in hit:
                self._inflict(con, me, self._pin(con, other["id"]), {"nome": POISON, "rodadas": 2}, events)
            names = ", ".join(other["name"] for other in hit if not other["hidden"])
            return f"{who} uses {name} around {target['name']}: {names or 'nobody'}", target["name"]
        if key == "cel_biologica":
            removed = self._drop_condition(con, target, choice)
            if not removed:
                raise ValueError(f"{name}: {target['name']} has no condition to remove.")
            return f"{who} uses {name}: {removed} removed from {target['name']}", f"{removed} ({target['name']})"
        if key == "cel_patogenos":
            self._put_condition(con, target, {"name": IMMUNE, "rounds": 2, "by": int(me["id"])})
            return f"{who} uses {name}: {target['name']} is immune to new conditions for 2 rounds", target["name"]
        if key == "bsh_supressao":
            details, rounds = rolar_expr("2d2", "quantitativo", self.rng)
            rounds = max(1, int(rounds))
            self._put_condition(con, me, {"name": SUPPRESSION, "rounds": rounds, "by": int(target["id"])})
            return (f"{who} uses {name} against {target['name']}: half of its damage for {rounds} rounds "
                    f"({', '.join(str(d) for d in details)})"), f"→ {target['name']}"
        if key == "neu_multidirecional":
            self._put_condition(con, target, {"name": MARK, "rounds": None, "by": int(me["id"])})
            return (f"{who} uses {name} on {target['name']}: MARCADO (+{MARK_BONUS} ACERTO for {who}'s side, no "
                    "half cover) until the battle ends"), f"→ {target['name']}"
        raise ValueError(f"{name} has no automatic effect.")

    def _roll_perk(self, con, session, me, key, name, choice):
        """Seleção Genética (reroll) / Ativação de Potencial (+5) on your last
        hit that landed (``dano``: the target takes the difference) or your
        last roll (``rolagem``)."""
        what = str(choice or "").strip().lower()
        hit, target = self._last_hit_by(con, session, me)
        roll = self._last_roll_by(con, session, me)
        if what not in ("dano", "rolagem"):
            what = "dano" if hit else "rolagem"
        if what == "dano":
            if hit is None:
                raise ValueError(f"{name}: none of your hits landed in this battle yet.")
            old = int(hit.get("total") or 0)
            if key == "bsh_potencial":
                change, text = 5, "+5"
            else:
                _details, new = rolar_expr(str(hit.get("expr") or "1d20"), hit.get("modo") or "quantitativo",
                                           self.rng)
                change, text = int(new) - old, f"rerolled {old} → {int(new)}"
            target = self._pin(con, target["id"])
            hp, _max, _d = self._live_hp(con, target)
            if change > 0:
                value = hp - change
            else:
                value = hp + min(-change, old)                   # a worse reroll gives the difference back
            before, after, _v, _m = self._set_hp(con, target, value)
            events = []
            self._state_events(con, target, before, after, events)
            line = f"{me['name']} uses {name} on the hit on {target['name']}: {text}" + (
                f" ({'+' if change >= 0 else ''}{change} damage)" if key == "bsh_selecao" else "")
            return "; ".join([line] + events), f"dano {text}"
        if roll is None:
            raise ValueError(f"{name}: you haven't rolled anything in this battle yet.")
        old = int(roll.get("total") or 0)
        if key == "bsh_potencial":
            new, text = old + 5, f"{old} + 5 = {old + 5}"
        else:
            _details, new = rolar_expr(str(roll.get("expr") or "1d20"), roll.get("modo") or "quantitativo", self.rng)
            text = f"rerolled {old} → {int(new)}"
        self._event(con, session["id"], "ROLL", name=me["name"], label=f"{roll.get('label') or '?'} ({name})",
                    expr=roll.get("expr"), modo=roll.get("modo"), details=[text], total=int(new))
        return f"{me['name']} uses {name} on {roll.get('label') or 'the last roll'}: {text}", f"rolagem {text}"

    def _answer_perk(self, con, session, request, pin, accept, actor_id):
        name = pin["name"] if pin else "?"
        if accept and pin is not None:
            # Two requests for a "1x" perk: only the first approval counts.
            option = next((item for item in self._perk_options(con, dict(pin))
                           if item["key"] == request["payload"].get("node_key")), None)
            if option is not None and option["left"] == 0 and not request["payload"].get("teste"):
                accept = False
        status = "ACCEPTED" if accept and pin is not None else "DENIED"
        con.execute("UPDATE battle_damage_requests SET status=?, resolved_at=?, resolved_by=? WHERE id=?",
                    (status, _now(), int(actor_id), int(request["id"])))
        note = request["payload"].get("note") or ""
        if status == "DENIED":
            self._touch(con, session["id"], [f"GM denied {name}'s perk {request['label']}"])
            return None
        events = [f"{name} uses {request['label']}" + (f": {note}" if note else "") + " (approved by the GM)"]
        test = request["payload"].get("teste")
        key = request["payload"].get("node_key")
        if test and key in TEST_BONUS:
            # The app adds it to the next roll of that test (10.19).
            bonus = TEST_BONUS[key][1]
            flags = self._flags(self._pin(con, pin["id"]))
            pending = dict(flags.get("bonus_teste") or {})
            pending[test] = int(pending.get(test, 0)) + bonus
            self._set_flag(con, dict(pin), "bonus_teste", pending)
            events.append(f"{name}: +{bonus} on the next {ATTRIBUTE_LABELS.get(test, test)} roll")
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

    # ------------------------------------------------------------ doors
    # 10.17: a door is a straight run of DOOR (closed: blocks movement,
    # attacks and sight like a wall) or DOOR_OPEN (open: plain floor) tiles.
    @staticmethod
    def door_cells(tiles, x, y):
        """Every door tile joined (side by side) to the one at (x, y)."""
        start = (int(x), int(y))
        if tiles.get(f"{start[0]},{start[1]}") not in ("DOOR", "DOOR_OPEN"):
            return []
        seen, todo = {start}, [start]
        while todo:
            cx, cy = todo.pop()
            for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if (nx, ny) not in seen and tiles.get(f"{nx},{ny}") in ("DOOR", "DOOR_OPEN"):
                    seen.add((nx, ny))
                    todo.append((nx, ny))
        return sorted(seen)

    def place_door(self, session_id, x, y, size, vertical, actor_id, opened=False):
        """GM: a door of ``size`` cells (1-6) from (x, y), to the right or
        (``vertical``) downwards. Returns its cells."""
        try:
            size = int(size)
        except (TypeError, ValueError):
            raise ValueError("The door's size is a number of cells.") from None
        if not 1 <= size <= MAX_DOOR:
            raise ValueError(f"A door is 1 to {MAX_DOOR} cells long.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._lock_session(con, session_id)
            session = self._session(con, session_id)
            cols, rows = int(session["grid_cols"]), int(session["grid_rows"])
            cells = [(int(x), int(y) + step) if vertical else (int(x) + step, int(y)) for step in range(size)]
            if any(not (0 <= cx < cols and 0 <= cy < rows) for cx, cy in cells):
                raise ValueError("The door doesn't fit on the map there.")
            if not opened and any(self._pin_on(con, session["id"], cx, cy, 0) for cx, cy in cells):
                raise ValueError("Someone is standing there: place it open, or move them first.")
            tiles = tiles_of(session["tiles_json"])
            for cx, cy in cells:
                tiles[f"{cx},{cy}"] = "DOOR_OPEN" if opened else "DOOR"
            con.execute("UPDATE battle_sessions SET tiles_json=? WHERE id=?", (json.dumps(tiles), int(session_id)))
            self._touch(con, session_id)
            return cells

    def toggle_door(self, session_id, x, y, actor_id):
        """GM: open / close the door at (x, y) (all of it). A door can't
        close on someone standing in it. Returns True when it is open now."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._lock_session(con, session_id)
            session = self._session(con, session_id)
            tiles = tiles_of(session["tiles_json"])
            cells = self.door_cells(tiles, x, y)
            if not cells:
                raise ValueError("There is no door there.")
            closing = tiles[f"{int(x)},{int(y)}"] == "DOOR_OPEN"
            if closing and any(self._pin_on(con, session["id"], cx, cy, 0) for cx, cy in cells):
                raise ValueError("Someone is in the doorway: the door can't close.")
            for cx, cy in cells:
                tiles[f"{cx},{cy}"] = "DOOR" if closing else "DOOR_OPEN"
            con.execute("UPDATE battle_sessions SET tiles_json=? WHERE id=?", (json.dumps(tiles), int(session_id)))
            if not closing:
                self._reveal_around_players(con, session["id"])        # players see through it now
            self._touch(con, session_id, [f"Door {'closed' if closing else 'opened'}"])
            return not closing

    # ---------------------------------------------------- terrain types
    # 10.16: the GM's own difficult terrains (LAMA, GELO, ESCOMBROS...): a
    # name and a colour; all of them cost 2 blocks per step, like WATER
    # (Adaptação Orgânica walks them for 1).
    @staticmethod
    def _terrain_types(con):
        return [{"id": int(row["id"]), "name": row["name"], "color": row["color"]} for row in con.execute(
            "SELECT id, name, color FROM battle_terrain_types ORDER BY name").fetchall()]

    def terrain_types(self, actor_id):
        with self.db.connect() as con:
            self._viewer(con, actor_id)
            return self._terrain_types(con)

    def save_terrain_type(self, name, color, actor_id, type_id=None):
        """GM: create (``type_id`` None) or rename / recolour a terrain. A
        rename repaints the maps that use it. Returns its id."""
        name, color = clean_terrain_name(name), clean_color(color)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            clash = con.execute("SELECT id FROM battle_terrain_types WHERE name=?", (name,)).fetchone()
            if clash and (type_id is None or int(clash["id"]) != int(type_id)):
                raise ValueError(f"There is already a terrain called {name}.")
            if type_id is None:
                count = con.execute("SELECT COUNT(*) AS total FROM battle_terrain_types").fetchone()["total"]
                if int(count) >= MAX_TERRAIN_TYPES:
                    raise ValueError(f"At most {MAX_TERRAIN_TYPES} terrain types.")
                cursor = con.execute(
                    "INSERT INTO battle_terrain_types(name,color,updated_at,updated_by) VALUES(?,?,?,?) RETURNING id",
                    (name, color, _now(), int(actor_id)))
                return int(cursor.fetchone()[0])
            old = con.execute("SELECT name FROM battle_terrain_types WHERE id=?", (int(type_id),)).fetchone()
            if not old:
                raise ValueError("That terrain type no longer exists.")
            con.execute("UPDATE battle_terrain_types SET name=?, color=?, updated_at=?, updated_by=? WHERE id=?",
                        (name, color, _now(), int(actor_id), int(type_id)))
            if old["name"] != name:
                for row in con.execute("SELECT id, tiles_json FROM battle_sessions").fetchall():
                    tiles = tiles_of(row["tiles_json"])
                    if old["name"] in tiles.values():
                        tiles = {cell: (name if tile == old["name"] else tile) for cell, tile in tiles.items()}
                        con.execute("UPDATE battle_sessions SET tiles_json=? WHERE id=?",
                                    (json.dumps(tiles), int(row["id"])))
                        self._touch(con, row["id"])
            return int(type_id)

    def delete_terrain_type(self, type_id, actor_id):
        """GM: the tiles painted with it go back to floor."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            row = con.execute("SELECT name FROM battle_terrain_types WHERE id=?", (int(type_id),)).fetchone()
            if not row:
                return
            con.execute("DELETE FROM battle_terrain_types WHERE id=?", (int(type_id),))
            for session in con.execute("SELECT id, tiles_json FROM battle_sessions").fetchall():
                tiles = tiles_of(session["tiles_json"])
                if row["name"] in tiles.values():
                    tiles = {cell: tile for cell, tile in tiles.items() if tile != row["name"]}
                    con.execute("UPDATE battle_sessions SET tiles_json=? WHERE id=?",
                                (json.dumps(tiles), int(session["id"])))
                    self._touch(con, session["id"])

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
    def _save_dice(self, con, pin, save, condition=None):
        """(label, expr, modo) of a condition's save for this pin (with the
        research bonus against conditions; FILTROS: +5 against poison / gas)."""
        label, expr, modo = self._save_dice_plain(con, pin, save)
        bonus = int(self._perks(con, pin).get("condicao_teste") or 0)
        if condition and is_poison(condition) and any(
                entry["name"] == "FILTROS" for entry in self._conditions(self._pin(con, pin["id"]))):
            bonus += FILTER_BONUS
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
        self._reset_actions(con, pin)                                   # 1 movement + 1 standard action again
        # It's this pin's turn now: a move it asked for out of turn is moot
        # (it walks itself; accepting it later would be a free extra move).
        con.execute(
            "UPDATE battle_damage_requests SET status='EXPIRED', resolved_at=? "
            "WHERE pin_id=? AND kind='MOVE' AND status='PENDING'", (_now(), int(pin_id)),
        )
        self._regen_fv(con, session_id, pin, events)
        self._aura_upkeep(con, self._pin(con, pin_id), events)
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
            if sign < 0 and is_poison(entry["name"]):
                amount = self._adapted_organs(con, pin, amount, rolled, events)
                if amount <= 0:
                    continue
            if sign < 0 and entry["name"] == POISON and entry.get("by"):
                poisoner = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(entry["by"]),)).fetchone()
                extra = int(self._perks(con, dict(poisoner)).get("veneno_dano") or 0) if poisoner else 0
                if extra:
                    amount += extra                                          # Contágio
                    rolled = list(rolled) + [f"+{extra} (Contágio)"]
            if sign > 0:
                amount = self._healing_received(con, pin, amount, events, _data)
            before, after, _hp, _max = self._set_hp(con, pin, hp + sign * amount)
            if pin["hidden"]:
                continue
            word = "damage" if sign < 0 else "healed"
            events.append(f"{pin['name']}: {entry['name']} {amount} {word}")
            self._event(con, session_id, "CONDITION_TICK", name=pin["name"], condition=entry["name"],
                        efeito=config["efeito"], total=amount, details=[str(d) for d in rolled], state=after)
            self._state_events(con, pin, before, after, events)

    def _allies_around(self, con, pin, reach=1):
        """The other pins of the same side up to ``reach`` blocks from ``pin``
        (1 = next to it; diagonals count as 1)."""
        found = []
        for other in self._pins(con, pin["session_id"]):
            if other["id"] == pin["id"] or rx.side(other["kind"]) != rx.side(pin["kind"]):
                continue
            distance = max(abs(int(other["grid_x"]) - int(pin["grid_x"])),
                           abs(int(other["grid_y"]) - int(pin["grid_y"])))
            if 1 <= distance <= reach:
                found.append(other)
        return found

    @staticmethod
    def aura_amount(perks, attributes):
        """Aura de Regeneração's heal: 1 + half the healer's MENTE (at least
        1). (A number from before 10.15 is used as it is.)"""
        value = (perks or {}).get("aura_cura")
        if not value:
            return 0
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return max(0, int(value))
        try:
            _rolled, amount = rolar_expr(str(value), "quantitativo", random.Random(0), attributes=attributes or {})
        except (ValueError, TypeError):
            return 1
        return max(1, int(amount))

    def _aura_heal(self, con, session_id, pin, events):
        """Aura de Regeneração: an ally up to 2 blocks from you heals 1 + half
        your MENTE at its turn start (+ its own VIGOR with Recuperação
        Acelerada). The best aura around counts, not all of them."""
        heal, healer = 0, None
        reach = 1
        for other in self._allies_around(con, pin, reach=MAX_AURA_REACH):
            if not self._flags(other).get("aura_on"):
                continue                                   # 10.16: only while its holder keeps it on
            data = self._defender_data(con, other) or {}
            perks = research_bonus(data)
            reach = max(1, int(perks.get("aura_raio") or 1))
            distance = max(abs(int(other["grid_x"]) - int(pin["grid_x"])),
                           abs(int(other["grid_y"]) - int(pin["grid_y"])))
            if distance > reach:
                continue
            amount = self.aura_amount(perks, data.get("atributos"))
            hp, _max_hp, _data = self._live_hp(con, other)
            if amount > heal and hp > 0:
                heal, healer = amount, other
        if not heal:
            return
        hp, max_hp, data = self._live_hp(con, pin)
        if hp <= 0 or hp >= max_hp:
            return
        heal = self._healing_received(con, pin, heal, events, data)
        before, after, value, _max = self._set_hp(con, pin, min(max_hp, hp + heal))
        if not pin["hidden"]:
            events.append(f"{pin['name']} heals {value - hp} (Aura de Regeneração of {healer['name']})")
        self._state_events(con, pin, before, after, events)

    def _adapted_organs(self, con, pin, amount, rolled, events):
        """Órgãos Adaptados (10.19): poison / gas does nothing for its first
        1 + VIGOR ticks of the battle, then 1, 2, 3... (at most the normal)."""
        pin = self._pin(con, pin["id"])
        _hp, _max, data = self._live_hp(con, pin)
        perks = research_bonus(data or {})
        if not perks.get("veneno_imune"):
            return amount
        _details, free = rolar_expr(str(perks["veneno_imune"]), "quantitativo", self.rng,
                                    attributes=(data or {}).get("atributos") or {})
        ticks = int(self._flags(pin).get("orgaos") or 0) + 1
        self._set_flag(con, pin, "orgaos", ticks)
        if ticks <= int(free):
            if not pin["hidden"]:
                events.append(f"{pin['name']}'s Órgãos Adaptados: the poison does nothing ({ticks} of {free})")
            return 0
        return min(int(amount), ticks - int(free))

    @staticmethod
    def _fv_regen_on(con):
        row = con.execute("SELECT value FROM operation_settings WHERE key='fv_regen_per_turn'").fetchone()
        return row is None or int(row["value"] or 0) > 0

    def _write_sheet_fv(self, con, sheet_id, data, value):
        data["forca_vontade_atual"] = max(0, int(value))  # may go over the max
        con.execute(
            "UPDATE character_sheets SET data_json=?, version=version+1, updated_at=?, updated_by=? WHERE id=?",
            (_saved(data), _now(), "APP:BATTLE", int(sheet_id)),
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

    @staticmethod
    def _gear_acerto(data):
        """10.22: +ACERTO of the equipped items (a scope...), on every attack."""
        try:
            return int(equipped_bonus(data).get("acerto") or 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _seen_name(session, target):
        """A target's name as the players may read it: '?' for one they
        can't see (a guess at a tile hit someone hidden)."""
        return "?" if target["hidden"] or hidden_by_fog(fog_of(session), target) else target["name"]

    def _miss(self, con, session, pin, admin, data, key, sheet, cell, inside=False):
        """10.22: an attack at an empty tile: the action and the cost are
        spent (it was fired), nothing is hit (but its user, 10.23)."""
        self._spend_action(con, session, pin, admin, self._action_kind(data, key))
        paid = self._pay_costs(con, pin, sheet, data, key)
        self._use_charge(con, session, pin, data, key)
        backfire = self._self_hit(con, session, pin, data, key, inside)
        label, expr, modo = dice_for(data, key)
        where = f"{int(cell[0])},{int(cell[1])}" if cell else "?"
        text = f"{pin['name']} attacks the tile {where} with {label}: nothing there" + (
            f" ({paid['note']})" if paid["note"] else "")
        self._touch(con, session["id"], [] if pin["hidden"] else [text])
        return {"label": label, "expr": expr, "modo": modo, "details": [], "total": 0, "target": f"tile {where}",
                "targets": [], "text": text, "fv_cost": paid["FV"], "cost_text": paid["note"],
                "vida_cost": paid["VIDA"], "missed": True, "pending": False, "state": None, "states": {},
                "area": False, "placed": False, "effect": None, "self_hit": backfire}

    def _hands_busy(self, con, pin, data, key):
        """10.22: carrying someone in the arms (COLO): no weapon, no punch."""
        carry = self._flags(self._pin(con, pin["id"])).get("carrega")
        if not carry or carry.get("modo") != "COLO":
            return
        spec = data["dados"]["custom"].get(str(key))
        if self._category(data, key) == "arma" or is_builtin(spec) or self._category(data, key) == "fisico" \
                and not (isinstance(spec, dict) and spec.get("ataque")):
            raise ValueError(f"{pin['name']}'s arms are full (carrying someone in front): use a power, or DROP "
                             "them first.")

    def _check_reach(self, spec, pin, target, admin):
        """10.22: a die with a reach of its own (the standard punch: an
        adjacent target) refuses a target farther away (the GM may)."""
        reach = spec.get("alcance_max") if isinstance(spec, dict) else None
        if reach and not admin and self._distance(pin, target) > int(reach):
            raise ValueError(f"Too far: it only reaches {int(reach)} block (an adjacent target). Move closer.")

    @staticmethod
    def _first_use_cost(pin, spec):
        """The item's first-use cost when it isn't paid in this battle yet ('')."""
        if not isinstance(spec, dict) or not spec.get("custo_item"):
            return ""
        if str(spec.get("pago_em")) == str(pin.get("session_id")):
            return ""
        try:
            return clean_fv_cost(spec["custo_item"])
        except ValueError:
            return ""

    def _check_costs(self, data, key, who, pin=None):
        """Refuse before anything is rolled when the ficha can't pay the
        lowest the cost of ``key`` can come out as (10.22: VIDA too)."""
        spec = data["dados"]["custom"].get(str(key))
        cost_text = clean_fv_cost(spec.get("custo_fv")) if isinstance(spec, dict) else ""
        first = self._first_use_cost(pin, spec) if pin else ""
        cost_text = ", ".join(part for part in (cost_text, first) if part)
        if not cost_text:
            return
        lowest = cost_range(cost_text, data["atributos"])
        if int(data["forca_vontade_atual"]) < lowest["FV"][0]:
            raise ValueError(f"Not enough FV for {key}: it costs {cost_text} and {who} has "
                             f"{int(data['forca_vontade_atual'])}.")
        if lowest["VIDA"][0] and int(data["vida_atual"]) <= lowest["VIDA"][0]:
            raise ValueError(f"Not enough VIDA for {key}: it costs {cost_text} and {who} has "
                             f"{int(data['vida_atual'])} (paying it would knock them out).")

    def _pay_costs(self, con, pin, sheet, data, key):
        """A custom die with a cost (``custo_fv``): roll it and take it off the
        ficha before the damage roll. 10.22: a cost may take VIDA too ('2d3
        VIDA, 1d3 FV'). Returns {'FV', 'VIDA', 'details', 'note'} ('note':
        '−2 VIDA, −3 FV', '' when free)."""
        paid = {"FV": 0, "VIDA": 0, "details": [], "note": ""}
        spec = data["dados"]["custom"].get(str(key))
        cost_text = clean_fv_cost(spec.get("custo_fv")) if isinstance(spec, dict) else ""
        first = self._first_use_cost(pin, spec)
        if first:
            # 10.22: an item's price for its first use in each battle (the Blood
            # Revolver spikes its owner's hand), added to the die's own cost.
            cost_text = ", ".join(part for part in (cost_text, first) if part)
        if not cost_text:
            return paid
        power = self._category(data, key) == "poder"
        free = power and self._flags(self._pin(con, pin["id"])).get("poder_gratis")
        cheaper = int(research_bonus(data).get("custo_poder") or 0) if power else 0
        lowest = cost_range(cost_text, data["atributos"])
        fv_low = lowest["FV"][0]
        if cheaper and fv_low > 0:
            fv_low = max(1, fv_low - cheaper)       # Redução de Desperdício / de Custo
        have, life = int(data["forca_vontade_atual"]), int(data["vida_atual"])
        if not free and have < fv_low:
            raise ValueError(f"Not enough FV for {key}: it costs {cost_text} and {pin['name']} has {have}.")
        if lowest["VIDA"][0] and life <= lowest["VIDA"][0]:
            raise ValueError(f"Not enough VIDA for {key}: it costs {cost_text} and {pin['name']} has {life} "
                             "(paying it would knock them out).")
        rolled = roll_cost(cost_text, self.rng, data["atributos"])
        fv = int(rolled["FV"])
        if cheaper and fv > 0:
            fv = max(1, fv - cheaper)
        if free and fv:
            self._set_flag(con, pin, "poder_gratis", False)       # Eficiência de Poder: no FV this time
            paid["details"].append("Eficiência de Poder: no FV")
            fv = 0
        vida = int(rolled["VIDA"])
        if fv > have:
            raise ValueError(f"Not enough FV for {key}: the cost came out {fv} and {pin['name']} has {have}. "
                             "Nothing was spent.")
        if vida and vida >= life:
            raise ValueError(f"Not enough VIDA for {key}: the cost came out {vida} and {pin['name']} has {life} "
                             "(it would knock them out). Nothing was spent.")
        if vida:
            data["vida_atual"] = life - vida
            con.execute("UPDATE battle_pins SET hp=?, updated_at=? WHERE id=?",
                        (data["vida_atual"], _now(), int(pin["id"])))
        if first:
            spec["pago_em"] = int(pin["session_id"])            # (paid for this battle)
        self._write_sheet_fv(con, sheet["id"], data, have - fv)
        paid.update(FV=fv, VIDA=vida, note=cost_note({"FV": fv, "VIDA": vida},
                                                     "1st use this battle" if first else ""))
        paid["details"] += rolled["details"]
        return paid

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
        label, expr, modo = self._save_dice(con, pin, save, entry["name"])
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
                    radius += max(0, int(equipped_bonus(ficha_data(sheet["data_json"])).get("visao") or 0))
            fog["revealed"] |= {f"{x},{y}" for x, y in vision_cells((int(pin["grid_x"]), int(pin["grid_y"])),
                                                                     cols, rows, tiles, radius)}
            through = 0
            if pin["sheet_id"] and sheet:
                through = int(research_bonus(ficha_data(sheet["data_json"])).get("visao_atraves") or 0)
            if through:
                px, py = int(pin["grid_x"]), int(pin["grid_y"])
                fog["revealed"] |= {f"{x},{y}" for x in range(max(0, px - through), min(cols, px + through + 1))
                                    for y in range(max(0, py - through), min(rows, py + through + 1))}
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
            self._clear_battle_flags(con, session["id"])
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

    def _live_rows(self, con):
        """The live battles, newest first; None when there can't be any (no
        open operation)."""
        operation_id = self._active_operation_id(con)
        if not operation_id:
            return None
        return [dict(row) for row in con.execute(
            "SELECT * FROM battle_sessions WHERE status='BATTLE' AND operation_id=? ORDER BY id DESC",
            (operation_id,)).fetchall()]

    def roll_initiative_for_discord(self, discord_id):
        """``!iniciativa`` on Discord: roll for this Discord user's waiting pin."""
        discord_id = str(discord_id or "").strip()
        if not discord_id:
            raise ValueError("Unknown Discord user.")
        with self.db.connect() as con:
            rows = self._live_rows(con)
            if rows is None:
                raise ValueError("Nenhuma operação aberta.")
            for session in rows:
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

    def _initiative_d20(self, con, pin_id):
        """The initiative's d20 (D&D rolls it with disadvantage sometimes)."""
        return self.rng.randint(1, 20)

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
        roll = self._initiative_d20(con, pin["id"])
        bonus = int(self._perks(con, pin).get("iniciativa") or 0)      # Reflexos Aprimorados
        bonus += int(self._gear(con, pin).get("iniciativa") or 0)        # 10.23.1: an item (the radio)
        con.execute("UPDATE battle_pins SET roll=?, initiative=? WHERE id=?", (roll, roll + bonus, int(pin["id"])))
        events = [f"{pin['name']} rolled initiative: {roll}" + (f" {bonus:+d} = {roll + bonus}" if bonus else "")]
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
                "reactions_used=0 WHERE session_id=?",
                (int(session_id),),
            )
            self._clear_battle_flags(con, session_id)      # 10.23: carrying / following stay
            BattleService._expire_requests(con, session_id)
            con.execute("DELETE FROM battle_effects WHERE session_id=?", (int(session_id),))
            for pin in self._pins(con, session_id):          # the perks' MARCADO / SUPRESSÃO end with it
                current = self._conditions(pin)
                kept = [entry for entry in current if entry["name"] not in PERK_CONDITIONS]
                if kept != current:
                    con.execute("UPDATE battle_pins SET conditions_json=? WHERE id=?",
                                (json.dumps(kept, ensure_ascii=False), int(pin["id"])))
            events = ["Battle ended"]
            if session["status"] == "BATTLE":
                self._event(con, session_id, "END", title=session["title"],
                            rounds=int(session["battle_round"] or 0),
                            report=self._battle_report(con, session_id))
                self._heal_after_battle(con, session_id, events)
            self._touch(con, session_id, events)

    def _heal_after_battle(self, con, session_id, events):
        """Eficiência Regenerativa: ficha pins heal their dice (+ VIGOR with
        Recuperação Acelerada) and half their max FV when the battle ends
        (up to their max VIDA / FV)."""
        for pin in self._pins(con, session_id):
            sheet = self._sheet(con, pin.get("sheet_id"))
            if not sheet:
                continue
            data = ficha_data(sheet["data_json"])
            perks = research_bonus(data)
            heal = perks.get("cura_fim")
            if heal and int(data["vida_atual"]) < int(data["vida"]):
                details, amount = rolar_expr(heal[1], "quantitativo", self.rng, attributes=data["atributos"])
                amount = self._healing_received(con, pin, max(0, int(amount)), events, data)
                before = int(data["vida_atual"])
                after = min(int(data["vida"]), before + max(0, int(amount)))
                if after > before:
                    self._write_sheet_vida(con, pin["sheet_id"], after)
                    con.execute("UPDATE battle_pins SET hp=? WHERE id=?", (after, int(pin["id"])))
                    if not pin["hidden"]:
                        events.append(f"{pin['name']} recovers {after - before} VIDA after the battle "
                                      f"({heal[1]}: {', '.join(str(d) for d in details)})")
            if perks.get("fv_fim"):
                data = ficha_data(self._sheet(con, pin["sheet_id"])["data_json"])
                fv, max_fv = int(data["forca_vontade_atual"]), int(data["forca_vontade"])
                after = min(max_fv, fv + max_fv // 2)
                if after > fv:
                    self._write_sheet_fv(con, pin["sheet_id"], data, after)
                    if not pin["hidden"]:
                        events.append(f"{pin['name']} recovers {after - fv} FV after the battle "
                                      "(Eficiência Regenerativa)")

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
            BattleService(None)._put_everyone_down(con, int(row["id"]))      # (a static method: no self here)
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
            pin = self._locked_pin(con, pin_id)            # (it may spend a +3 test bonus: flags)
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
            pending = dict(self._flags(pin).get("bonus_teste") or {})
            if key in pending and session["status"] == "BATTLE":
                bonus = int(pending.pop(key))
                expr = f"{expr}+{bonus}"
                label = f"{label} (+{bonus} perk)"
                self._set_flag(con, pin, "bonus_teste", pending)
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
            rows = self._live_rows(con)
            if not rows:
                return None
            session = rows[0]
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
            rows = self._live_rows(con)
            if not rows:
                return None
            session = rows[0]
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

ATTRIBUTE_BUTTONS = tuple(ATTRIBUTE_LABELS.items())

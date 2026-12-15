"""Tactical targeting engine (Wakfu / Dofus style).

Every attack starts at the attacker's pin and is aimed with the mouse. An
ability is *data*: a dict of independent properties, and this module turns
that dict plus the board into everything the game needs -- the tiles you may
aim at, the trajectory, the affected tiles, who is hit and what stays on the
map. Nothing here knows about Qt or the database, so the server (to validate
and apply) and the map (to preview while the mouse moves) run the very same
code.

Ability properties (``clean_ability`` fills the defaults of its ``tipo``)
-----------------------------------------------------------------------
tipo            delivery preset: PROJETIL, LINHA, CONE, AREA, CORRENTE,
                COLOCACAO (see ``KINDS``)
origem          where it starts: PIN (the attacker's pin)
mira            how you aim: CELULA (any tile in range), DIRECAO (the mouse
                gives a direction from the pin), ALVO (a tile with someone)
alcance         max distance of the aim / of the trajectory (0 = the pin)
alcance_min     min distance (e.g. 2 = can't aim next to yourself)
trajetoria      RETA (straight; walls block it and need line of sight) or
                ARCO (lobbed: flies over walls and pins)
colisao         when the straight trajectory meets someone: PARA (stops at
                the first one), ATRAVESSA (goes through, hitting each, up
                to ``perfura``; 0 = no limit), IGNORA (passes untouched;
                only the area at the end hits)
largura         width of the trajectory in tiles (1, 3, 5 ... odd): a wave
                or a wide beam sweeps a band, not a line. Who is in the band
                counts for the collision and for a TRAJETO area
aoe / raio      affected tiles at the impact: UNICO, CIRCULO, QUADRADO,
                CRUZ, CONE, TRAJETO (every tile it travelled), PERPENDICULAR
                (a line across the direction, e.g. a barrier). ``raio`` is
                its size, independent of the range.
afeta           TODOS, INIMIGOS or ALIADOS (the attacker is never hit)
saltos /        CORRENTE: how many extra targets it jumps to and how far
distancia_salto each jump may go
duracao         persistence: 0 = instant; N = it stays on the map N rounds
efeito          what stays: ZONA (damages whoever starts a turn inside),
                ARMADILHA (springs on the first one to step in, then goes),
                BARREIRA (blocks movement and attacks like a wall)

Distances use the movement rule: diagonals alternate 1 / 2 blocks, so the
distance of (dx, dy) is max + min // 2.
"""
from __future__ import annotations

from collections import deque

KINDS = ("PROJETIL", "LINHA", "CONE", "AREA", "CORRENTE", "COLOCACAO")
ORIGINS = ("PIN",)
AIM_MODES = ("CELULA", "DIRECAO", "ALVO")
TRAJECTORIES = ("RETA", "ARCO")
COLLISIONS = ("PARA", "ATRAVESSA", "IGNORA")
AOE_SHAPES = ("UNICO", "CIRCULO", "QUADRADO", "CRUZ", "CONE", "TRAJETO", "PERPENDICULAR")
AFFECTS = ("TODOS", "INIMIGOS", "ALIADOS")
EFFECTS = ("ZONA", "ARMADILHA", "BARREIRA")

# Tiles that block like a wall: walls and CLOSED doors (10.17; an open door
# is "DOOR_OPEN" and blocks nothing).
BLOCKING_TILES = ("WALL", "DOOR")
MAX_RANGE = 60          # the biggest map (40 x 30) is 53 blocks corner to corner
MAX_SIZE = 10           # what the attack editor offers
MAX_RADIUS = 24         # what the engine accepts (D&D: a 36 m aura)
MAX_JUMPS = 10
MAX_DURATION = 20
MAX_WIDTH = 9

KIND_LABELS = {
    "PROJETIL": "PROJECTILE", "LINHA": "LINE / BEAM", "CONE": "CONE", "AREA": "GROUND AREA",
    "CORRENTE": "CHAIN", "COLOCACAO": "PLACEMENT",
}
AIM_LABELS = {"CELULA": "pick a tile", "DIRECAO": "mouse direction", "ALVO": "pick someone"}
TRAJECTORY_LABELS = {"RETA": "straight (needs line of sight)", "ARCO": "lobbed (over walls and pins)"}
COLLISION_LABELS = {"PARA": "stops at the first one hit", "ATRAVESSA": "goes through",
                    "IGNORA": "passes through untouched"}
AOE_LABELS = {"UNICO": "single tile", "CIRCULO": "circle", "QUADRADO": "square", "CRUZ": "cross",
              "CONE": "cone", "TRAJETO": "whole trajectory", "PERPENDICULAR": "line across"}
AFFECT_LABELS = {"TODOS": "everyone", "INIMIGOS": "enemies only", "ALIADOS": "allies only"}
EFFECT_LABELS = {"ZONA": "zone (damage each turn inside)", "ARMADILHA": "trap (springs once)",
                 "BARREIRA": "barrier (blocks like a wall)"}

# Defaults per delivery preset. Any property can still be changed: a preset
# is just a sensible starting combination.
PRESETS = {
    "PROJETIL": {"mira": "CELULA", "alcance": 6, "alcance_min": 1, "trajetoria": "RETA", "colisao": "PARA",
                 "perfura": 0, "aoe": "UNICO", "raio": 0},
    "LINHA": {"mira": "DIRECAO", "alcance": 5, "alcance_min": 1, "trajetoria": "RETA", "colisao": "ATRAVESSA",
              "perfura": 0, "aoe": "TRAJETO", "raio": 0},
    "CONE": {"mira": "DIRECAO", "alcance": 0, "alcance_min": 0, "trajetoria": "RETA", "colisao": "IGNORA",
             "perfura": 0, "aoe": "CONE", "raio": 3},
    "AREA": {"mira": "CELULA", "alcance": 6, "alcance_min": 0, "trajetoria": "ARCO", "colisao": "IGNORA",
             "perfura": 0, "aoe": "CIRCULO", "raio": 1},
    "CORRENTE": {"mira": "ALVO", "alcance": 5, "alcance_min": 1, "trajetoria": "RETA", "colisao": "PARA",
                 "perfura": 0, "aoe": "UNICO", "raio": 0, "saltos": 2, "distancia_salto": 3},
    "COLOCACAO": {"mira": "CELULA", "alcance": 4, "alcance_min": 1, "trajetoria": "ARCO", "colisao": "IGNORA",
                  "perfura": 0, "aoe": "UNICO", "raio": 0, "duracao": 3, "efeito": "ARMADILHA"},
}
BASE = {"origem": "PIN", "afeta": "TODOS", "saltos": 0, "distancia_salto": 0, "duracao": 0, "efeito": "ZONA",
        "largura": 1}

# The properties each delivery type really uses (the FICHAS editor shows
# these; the others keep the preset unless "all options" is on).
KIND_FIELDS = {
    "PROJETIL": ("mira", "alcance", "alcance_min", "trajetoria", "largura", "colisao", "perfura", "aoe", "raio",
                 "afeta", "duracao", "efeito"),
    "LINHA": ("mira", "alcance", "alcance_min", "largura", "colisao", "perfura", "afeta", "duracao", "efeito"),
    "CONE": ("alcance", "raio", "afeta", "duracao", "efeito"),
    "AREA": ("mira", "alcance", "alcance_min", "trajetoria", "aoe", "raio", "afeta", "duracao", "efeito"),
    "CORRENTE": ("alcance", "alcance_min", "trajetoria", "saltos", "distancia_salto", "afeta"),
    "COLOCACAO": ("alcance", "alcance_min", "trajetoria", "aoe", "raio", "afeta", "duracao", "efeito"),
}

KIND_HINTS = {
    "PROJETIL": "A shot from your pin to a tile: stops at the first one it meets (or goes through). WIDTH makes it "
                "a wide shot; AREA makes it explode where it lands.",
    "LINHA": "A beam or a wave in the mouse's direction, up to RANGE blocks: hits everyone in its path. WIDTH 3+ "
             "= a wave (e.g. a water wave: RANGE 6, WIDTH 3).",
    "CONE": "Opens from you in the mouse's direction. SIZE = how far it reaches; RANGE = how far from you it "
            "starts (0 = from your own tile).",
    "AREA": "Lands on a tile in range and hits a shape around it (circle, square, cross ...) of SIZE.",
    "CORRENTE": "Hits someone in range, then jumps to the nearest others (JUMPS times, each up to JUMP DISTANCE).",
    "COLOCACAO": "Puts something on the map for some rounds: a zone, a trap or a barrier.",
}


def field_needed(spec, key):
    """Settings that only matter for some values of another one (the
    attack form hides the rest). ``spec`` is a clean ability."""
    if key == "perfura":
        return spec["colisao"] == "ATRAVESSA"
    if key == "raio":
        return spec["aoe"] not in ("UNICO", "TRAJETO") or spec["tipo"] == "CONE"
    if key == "efeito":
        return spec["duracao"] > 0
    if key == "colisao":
        return spec["trajetoria"] == "RETA"
    if key == "largura":
        return spec["tipo"] in ("LINHA", "PROJETIL") or spec["aoe"] == "TRAJETO"
    if key == "alcance_min":
        return spec["mira"] != "DIRECAO"
    return True


# The attack form, in the order the PC dialog shows it: key, label, and
# either its choices (value -> label table) or its number range.
_FORM_FIELDS = (
    ("mira", "AIM", AIM_LABELS, None, "Where the attack is aimed"),
    ("alcance", "RANGE", None, (0, MAX_RANGE, 1), "Blocks from your pin (0 = from your own tile)"),
    ("alcance_min", "MIN RANGE", None, (0, MAX_RANGE, 1), "Can't aim closer than this"),
    ("trajetoria", "TRAJECTORY", TRAJECTORY_LABELS, None, "Straight needs line of sight; lobbed flies over walls"),
    ("largura", "WIDTH", None, (1, MAX_WIDTH, 2),
     "Width of the shot in tiles: 1 = a line, 3 = a wave 3 tiles wide (odd numbers, centred on the line)"),
    ("colisao", "COLLISION", COLLISION_LABELS, None, "What happens when it meets someone"),
    ("perfura", "PIERCES", None, (0, MAX_JUMPS, 1), "Goes through at most this many (0 = no limit)"),
    ("aoe", "AREA", AOE_LABELS, None, "The shape it hits where it lands"),
    ("raio", "SIZE", None, (0, MAX_SIZE, 1), "Size of the area (0 = only the tile it lands on)"),
    ("afeta", "AFFECTS", AFFECT_LABELS, None, "Who it hits (the attacker is never hit)"),
    ("saltos", "CHAIN JUMPS", None, (0, MAX_JUMPS, 1), "Chain: extra targets it jumps to"),
    ("distancia_salto", "JUMP DISTANCE", None, (0, MAX_RANGE, 1), "Chain: blocks each jump may go"),
    ("duracao", "LASTS (ROUNDS)", None, (0, MAX_DURATION, 1), "Rounds it stays on the map (0 = instant)"),
    ("efeito", "LEAVES", EFFECT_LABELS, None, "What stays on the map"),
)


def attack_form(spec=None):
    """Everything an attack editor needs, no Qt: the fields in display
    order, the delivery types (hint, fields it uses, preset) and the spec
    to start from (``clean_ability(spec)``, or ``BASE`` when there is none)."""
    fields = []
    for key, label, labels, number, tip in _FORM_FIELDS:
        if labels is not None:
            fields.append({"key": key, "label": label, "kind": "choice", "tip": tip,
                           "choices": [{"key": k, "label": labels[k]} for k in labels]})
        else:
            low, high, step = number
            fields.append({"key": key, "label": label, "kind": "number", "min": low, "max": high,
                           "step": step, "tip": tip})
    kinds = [{"key": kind, "label": KIND_LABELS[kind], "hint": KIND_HINTS[kind],
              "fields": list(KIND_FIELDS[kind]), "preset": dict(PRESETS[kind])} for kind in KINDS]
    cleaned = clean_ability(spec) if spec else None
    return {"fields": fields, "kinds": kinds, "spec": cleaned if cleaned else dict(BASE)}


DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))


# ------------------------------------------------------------------ config
def _int(value, low, high, default):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _choice(value, options, default, aliases=None):
    text = str(value or "").strip().upper()
    text = (aliases or {}).get(text, text)
    return text if text in options else default


def _from_old(spec):
    """Attacks saved before the targeting engine (shapes around the pin)."""
    area = str(spec.get("area") or "").strip().upper()
    area = {"CIRCLE": "CIRCULO", "CÍRCULO": "CIRCULO", "CIRC": "CIRCULO"}.get(area, area)
    try:
        reach = int(spec.get("alcance") or 0)
        radius = int(spec.get("raio") or 0)
    except (TypeError, ValueError):
        raise ValueError("Attack range and area size must be whole numbers.")
    if area == "CONE":
        return {"tipo": "CONE", "raio": radius or 3}
    if area == "CIRCULO":
        if "raio" not in spec or spec.get("raio") in (None, ""):
            radius = 1
        return {"tipo": "AREA", "alcance": reach, "trajetoria": "RETA", "raio": radius}
    if reach < 1:
        return None
    if spec.get("curva"):
        # Curving shots went round walls: a lobbed projectile now.
        return {"tipo": "PROJETIL", "alcance": reach, "trajetoria": "ARCO", "colisao": "IGNORA"}
    return {"tipo": "PROJETIL", "alcance": reach}


def clean_ability(spec):
    """Normalise an ability dict (new or old format). None / empty / a die
    without an attack -> None. Raises ValueError on garbage numbers."""
    if not isinstance(spec, dict) or not spec:
        return None
    if not spec.get("tipo"):
        spec = _from_old(spec)
        if spec is None:
            return None
    kind = _choice(spec.get("tipo"), KINDS, None, {"PROJECTILE": "PROJETIL", "LINE": "LINHA", "BEAM": "LINHA",
                                                   "GROUND": "AREA", "CHAIN": "CORRENTE",
                                                   "PLACEMENT": "COLOCACAO", "COLOCAÇÃO": "COLOCACAO"})
    if kind is None:
        return None
    base = {**BASE, **PRESETS[kind]}
    get = lambda key: spec.get(key) if spec.get(key) not in (None, "") else base[key]  # noqa: E731
    ability = {
        "tipo": kind,
        "origem": _choice(get("origem"), ORIGINS, "PIN"),
        "mira": _choice(get("mira"), AIM_MODES, base["mira"]),
        "alcance": _int(get("alcance"), 0, MAX_RANGE, base["alcance"]),
        "alcance_min": _int(get("alcance_min"), 0, MAX_RANGE, base["alcance_min"]),
        "trajetoria": _choice(get("trajetoria"), TRAJECTORIES, base["trajetoria"]),
        "colisao": _choice(get("colisao"), COLLISIONS, base["colisao"]),
        "perfura": _int(get("perfura"), 0, MAX_JUMPS, base["perfura"]),
        "aoe": _choice(get("aoe"), AOE_SHAPES, base["aoe"]),
        "raio": _int(get("raio"), 0, MAX_RADIUS, base["raio"]),
        "afeta": _choice(get("afeta"), AFFECTS, "TODOS"),
        "saltos": _int(get("saltos"), 0, MAX_JUMPS, base["saltos"]),
        "distancia_salto": _int(get("distancia_salto"), 0, MAX_RANGE, base["distancia_salto"]),
        "duracao": _int(get("duracao"), 0, MAX_DURATION, base["duracao"]),
        "efeito": _choice(get("efeito"), EFFECTS, base["efeito"]),
        "largura": _int(get("largura"), 1, MAX_WIDTH, base["largura"]),
    }
    if ability["largura"] % 2 == 0:
        ability["largura"] += 1     # centred on the line: 1, 3, 5 ... (2 -> 3)
    # Order matters: cleaning an already clean ability must change nothing.
    if kind == "CORRENTE":
        ability["mira"] = "ALVO"
    if (ability["mira"] == "CELULA" and ability["alcance"] == 0
            and ability["aoe"] in ("CONE", "PERPENDICULAR")):
        # Range 0 + "pick a tile" = only your own tile, so a cone / line
        # across always faced east. From your own tile the mouse gives the
        # direction instead.
        ability["mira"] = "DIRECAO"
    if ability["mira"] == "ALVO" and ability["alcance"] < 1:
        ability["alcance"] = 1
    ability["alcance_min"] = min(ability["alcance_min"], ability["alcance"])
    if ability["aoe"] == "CONE":
        ability["raio"] = max(1, ability["raio"])
    if kind == "COLOCACAO":
        ability["duracao"] = max(1, ability["duracao"])
    return ability


def ability_text(spec):
    """Short Portuguese summary for lists and tooltips ('' for none)."""
    ability = clean_ability(spec)
    if not ability:
        return ""
    kind = {"PROJETIL": "projétil", "LINHA": "linha", "CONE": "cone", "AREA": "área",
            "CORRENTE": "corrente", "COLOCACAO": "colocação"}[ability["tipo"]]
    parts = [kind]
    if ability["tipo"] == "CONE" and ability["aoe"] == "CONE" and not ability["alcance"]:
        parts = [f"cone de {ability['raio']}"]
    elif ability["alcance"]:
        low = f"{ability['alcance_min']}-" if ability["alcance_min"] > 1 else ""
        parts.append(f"alcance {low}{ability['alcance']}")
    else:
        parts.append("a partir de si")
    if ability["trajetoria"] == "ARCO":
        parts.append("por cima")
    if ability["largura"] > 1:
        parts.append(f"largura {ability['largura']}")
    if ability["colisao"] == "PARA" and ability["trajetoria"] == "RETA" and ability["aoe"] != "TRAJETO":
        parts.append("para no 1º")
    elif ability["colisao"] == "ATRAVESSA":
        parts.append(f"atravessa {ability['perfura']}" if ability["perfura"] else "atravessa")
    shape = {"UNICO": "", "CIRCULO": "círculo", "QUADRADO": "quadrado", "CRUZ": "cruz", "CONE": "cone",
             "TRAJETO": "", "PERPENDICULAR": "linha transversal"}[ability["aoe"]]
    if shape and not parts[0].startswith("cone de"):
        parts.append(f"{shape} {ability['raio']}" if ability["aoe"] != "CONE" else f"cone de {ability['raio']}")
    if ability["tipo"] == "CORRENTE":
        parts.append(f"{ability['saltos']} saltos de {ability['distancia_salto']}")
    if ability["mira"] != PRESETS[ability["tipo"]]["mira"]:
        # A changed AIM wasn't shown anywhere: the battle panel described
        # "pick someone" and "mouse direction" attacks the same way.
        parts.append({"CELULA": "mira num bloco", "DIRECAO": "mira pela direção",
                      "ALVO": "mira em alguém"}[ability["mira"]])
    if ability["afeta"] != "TODOS":
        parts.append({"INIMIGOS": "só inimigos", "ALIADOS": "só aliados"}[ability["afeta"]])
    if ability["duracao"]:
        effect = {"ZONA": "zona", "ARMADILHA": "armadilha", "BARREIRA": "barreira"}[ability["efeito"]]
        parts.append(f"{effect} {ability['duracao']} rodada(s)")
    return " · ".join(parts)


# ------------------------------------------------------------------ geometry
def _blocks(count):
    return f"{count} block" if int(count) == 1 else f"{count} blocks"


def distance(a, b):
    """Blocks between two cells (diagonals alternate 1 / 2)."""
    dx, dy = abs(int(a[0]) - int(b[0])), abs(int(a[1]) - int(b[1]))
    return max(dx, dy) + min(dx, dy) // 2


def _round(value):
    return int(value + 0.5) if value >= 0 else -int(-value + 0.5)


def line(origin, target):
    """Cells from ``origin`` (excluded) to ``target`` (included) along a
    straight line, in order."""
    x0, y0 = int(origin[0]), int(origin[1])
    x1, y1 = int(target[0]), int(target[1])
    steps = 2 * max(abs(x1 - x0), abs(y1 - y0))
    cells = []
    for index in range(1, steps + 1):
        t = index / steps
        cell = (_round(x0 + (x1 - x0) * t), _round(y0 + (y1 - y0) * t))
        if cell != (x0, y0) and (not cells or cells[-1] != cell):
            cells.append(cell)
    return cells


def _ray(origin, toward, length):
    """Straight line from ``origin`` through ``toward``, ``length`` blocks
    long (distance rule), in order."""
    ox, oy = int(origin[0]), int(origin[1])
    vx, vy = int(toward[0]) - ox, int(toward[1]) - oy
    if (vx, vy) == (0, 0) or length < 1:
        return []
    scale = (2 * length + 2) / max(abs(vx), abs(vy))
    far = (ox + vx * scale, oy + vy * scale)
    far = (_round(far[0]), _round(far[1]))
    return [cell for cell in line(origin, far) if distance(origin, cell) <= length]


def nearest_direction(vx, vy):
    """The one of the 8 directions closest to the vector (vx, vy)."""
    best, score = DIRECTIONS[0], None
    length = (vx * vx + vy * vy) ** 0.5 or 1
    for dx, dy in DIRECTIONS:
        value = (vx * dx + vy * dy) / (length * (dx * dx + dy * dy) ** 0.5)
        if score is None or value > score:
            best, score = (dx, dy), value
    return best


def _ray_coords(direction, vx, vy):
    """(forward, sideways) of offset (vx, vy) along one of the 8 directions."""
    sx, sy = direction
    if sy == 0:
        return vx * sx, abs(vy)
    if sx == 0:
        return vy * sy, abs(vx)
    a, b = vx * sx, vy * sy
    if a < 0 or b < 0:
        return -1, 0
    return max(a, b), abs(a - b)


def _band(origin, planned, width, board):
    """Slices of a ``width``-tile band around the trajectory ``planned``:
    one set of tiles per planned tile (its own tile and the ones beside
    it), so the shot meets them in order. Width 1 = just the line."""
    if width <= 1 or not planned:
        return [{cell} for cell in planned]
    ox, oy = origin
    vx, vy = planned[-1][0] - ox, planned[-1][1] - oy
    length = (vx * vx + vy * vy) ** 0.5 or 1.0
    ux, uy = vx / length, vy / length
    along = [(cell[0] - ox) * ux + (cell[1] - oy) * uy for cell in planned]
    half = (width - 1) / 2 + 1e-9
    slices = [{cell} for cell in planned]
    reach = int(half) + 1
    xs = [cell[0] for cell in planned] + [ox]
    ys = [cell[1] for cell in planned] + [oy]
    for x in range(min(xs) - reach, max(xs) + reach + 1):
        for y in range((min(ys) - reach), max(ys) + reach + 1):
            cell = (x, y)
            if cell == origin or cell in planned or not board.inside(cell) or board.wall(cell):
                continue
            t = (x - ox) * ux + (y - oy) * uy
            side = abs((x - ox) * uy - (y - oy) * ux)
            if side > half or t <= 0 or t > along[-1] + 0.5:
                continue
            index = min(range(len(planned)), key=lambda i: (abs(along[i] - t), i))
            if board.clear_between(planned[index], cell):
                slices[index].add(cell)
    return slices


class Board:
    """What the engine needs to know about the map: its size, the walls
    (map walls + barriers) and the pins: dicts with id, grid_x, grid_y,
    kind and state (DEFEATED pins are never hit)."""

    def __init__(self, cols, rows, tiles=None, pins=(), barriers=()):
        self.cols, self.rows = int(cols), int(rows)
        tiles = tiles or {}
        self.walls = {
            tuple(int(part) for part in key.split(",")) for key, tile in tiles.items() if tile in BLOCKING_TILES
        }
        self.walls |= {(int(x), int(y)) for x, y in barriers}
        self.pins = list(pins)
        self.at = {}
        # Every pin on each tile: two pins can share one (a GM drag, a map
        # made smaller), and the second used to be impossible to hit.
        self.stack = {}
        for pin in self.pins:
            cell = (int(pin["grid_x"]), int(pin["grid_y"]))
            self.at.setdefault(cell, pin)
            self.stack.setdefault(cell, []).append(pin)

    def pins_at(self, cell):
        return self.stack.get(cell, [])

    def inside(self, cell):
        return 0 <= cell[0] < self.cols and 0 <= cell[1] < self.rows

    def wall(self, cell):
        return cell in self.walls

    def clear_between(self, origin, target):
        """No wall on the straight line strictly between the two cells."""
        for cell in line(origin, target)[:-1]:
            if cell in self.walls:
                return False
        return True


def _side(kind):
    return "ENEMY" if str(kind or "").upper() == "ENEMY" else "PARTY"


def affectable(ability, caster, pin):
    """Can ``pin`` be hit by ``caster``'s ability?"""
    if pin is None or caster is None or pin.get("id") == caster.get("id"):
        return False
    if str(pin.get("state") or "").upper() == "DEFEATED":
        return False
    same = _side(pin.get("kind")) == _side(caster.get("kind"))
    if ability["afeta"] == "INIMIGOS":
        return not same
    if ability["afeta"] == "ALIADOS":
        return same
    return True


# ------------------------------------------------------------------ targets
def target_tiles(origin, spec, board, caster=None, empty_ok=False):
    """(valid, blocked): tiles you may aim at, and tiles inside the range
    you can't (a wall, no line of sight, nobody there for ALVO). 10.22:
    ``empty_ok`` lets an ALVO attack aim at an empty tile too (a guess:
    someone hidden may stand there)."""
    ability = clean_ability(spec)
    if not ability:
        return set(), set()
    origin = (int(origin[0]), int(origin[1]))
    valid, blocked = set(), set()
    if ability["mira"] == "DIRECAO":
        # Any tile gives a direction; light up as far as it can reach.
        reach = max(ability["alcance"], ability["raio"] if ability["aoe"] == "CONE" else 0, 1)
        for x in range(max(0, origin[0] - reach), min(board.cols, origin[0] + reach + 1)):
            for y in range(max(0, origin[1] - reach), min(board.rows, origin[1] + reach + 1)):
                if (x, y) != origin and distance(origin, (x, y)) <= reach:
                    valid.add((x, y))
        return valid, blocked
    low, high = ability["alcance_min"], ability["alcance"]
    for x in range(max(0, origin[0] - high), min(board.cols, origin[0] + high + 1)):
        for y in range(max(0, origin[1] - high), min(board.rows, origin[1] + high + 1)):
            cell = (x, y)
            far = distance(origin, cell)
            if not low <= far <= high:
                continue
            ok = not board.wall(cell)
            if ok and ability["trajetoria"] == "RETA" and cell != origin:
                ok = board.clear_between(origin, cell)
            if ok and ability["mira"] == "ALVO" and not empty_ok:
                if not any(affectable(ability, caster or {"id": None, "kind": "PLAYER"}, pin)
                           for pin in board.pins_at(cell)):
                    continue   # nobody to aim at: neither valid nor blocked
            (valid if ok else blocked).add(cell)
    return valid, blocked


# ------------------------------------------------------------------ shapes
def _flood(center, board, keep):
    """Tiles around ``center`` passing ``keep(cell)``, spreading tile by tile
    so walls stop it (the center is included unless it is a wall)."""
    center = (int(center[0]), int(center[1]))
    if board.wall(center):
        return set()
    seen, frontier = {center}, deque([center])
    while frontier:
        x, y = frontier.popleft()
        for dx, dy in DIRECTIONS:
            cell = (x + dx, y + dy)
            if cell in seen or not board.inside(cell) or board.wall(cell) or not keep(cell):
                continue
            if dx and dy and board.wall((x + dx, y)) and board.wall((x, y + dy)):
                continue  # no squeezing between two walls
            seen.add(cell)
            frontier.append(cell)
    return seen


def area_shape(ability, impact, origin, direction, path, board):
    """Tiles the ability affects once it lands on ``impact``."""
    size, shape = ability["raio"], ability["aoe"]
    cx, cy = impact
    if shape == "UNICO":
        return set() if board.wall(impact) else {impact}
    if shape == "TRAJETO":
        return {cell for cell in path if not board.wall(cell)}
    if shape == "CIRCULO":
        return _flood(impact, board, lambda cell: distance(impact, cell) <= size)
    if shape == "QUADRADO":
        return _flood(impact, board, lambda cell: max(abs(cell[0] - cx), abs(cell[1] - cy)) <= size)
    if shape == "CRUZ":
        cells = set() if board.wall(impact) else {impact}
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for step in range(1, size + 1):
                cell = (cx + dx * step, cy + dy * step)
                if not board.inside(cell) or board.wall(cell):
                    break
                cells.add(cell)
        return cells
    if shape == "PERPENDICULAR":
        dx, dy = direction
        across = (-dy, dx)
        cells = set() if board.wall(impact) else {impact}
        for sign in (1, -1):
            for step in range(1, size + 1):
                cell = (cx + across[0] * sign * step, cy + across[1] * sign * step)
                if not board.inside(cell) or board.wall(cell):
                    break
                cells.add(cell)
        return cells
    # CONE: opens from the impact along the direction; from the pin itself
    # the pin's tile is not part of it.
    cells = set() if impact == origin or board.wall(impact) else {impact}
    seen, frontier = {impact}, deque([impact])
    while frontier:
        x, y = frontier.popleft()
        for dx, dy in DIRECTIONS:
            cell = (x + dx, y + dy)
            if cell in seen or not board.inside(cell) or board.wall(cell):
                continue
            forward, sideways = _ray_coords(direction, cell[0] - cx, cell[1] - cy)
            if not (1 <= forward <= size and 2 * sideways <= forward + 1):
                continue
            seen.add(cell)
            cells.add(cell)
            frontier.append(cell)
    return cells


# ------------------------------------------------------------------ resolve
def resolve(origin, spec, aim, board, caster=None, ignore_range=False, empty_ok=False):
    """Everything about one cast aimed at ``aim``:

    ``{"ok", "error", "ability", "aim", "path", "impact", "area", "hits",
    "chain"}`` -- ``path`` the trajectory tiles in order, ``area`` the
    affected tiles, ``hits`` the pins hit (in order), ``chain`` the
    (from, to) jumps of a CORRENTE. ``ignore_range`` (the GM) skips the
    range / line-of-sight check of the aim, never the rules of the shot."""
    ability = clean_ability(spec)
    origin = (int(origin[0]), int(origin[1]))
    caster = caster or {"id": None, "kind": "PLAYER"}
    result = {"ok": False, "error": "", "ability": ability, "aim": None, "path": [], "impact": None,
              "area": set(), "hits": [], "chain": [], "swept": set()}
    if not ability:
        result["error"] = "That die is not an attack."
        return result
    if aim is None:
        result["error"] = "Point the mouse at the map to aim."
        return result
    aim = (int(aim[0]), int(aim[1]))
    result["aim"] = aim
    if not board.inside(aim):
        result["error"] = "That tile is outside the map."
        return result
    if ability["mira"] == "DIRECAO":
        if aim == origin:
            result["error"] = "Point away from your pin to give the direction."
            return result
    elif not ignore_range:
        valid, _blocked = target_tiles(origin, ability, board, caster, empty_ok=empty_ok)
        if aim not in valid:
            if ability["mira"] == "ALVO" and distance(origin, aim) <= ability["alcance"] and not board.at.get(aim):
                result["error"] = "Aim at someone."
            elif distance(origin, aim) > ability["alcance"]:
                result["error"] = f"Out of range ({_blocks(ability['alcance'])})."
            elif distance(origin, aim) < ability["alcance_min"]:
                result["error"] = f"Too close (at least {_blocks(ability['alcance_min'])})."
            else:
                result["error"] = "No line of sight to that tile."
            return result
    vector = (aim[0] - origin[0], aim[1] - origin[1])
    direction = nearest_direction(*vector) if vector != (0, 0) else (1, 0)

    # 1. trajectory
    if ability["mira"] == "DIRECAO":
        planned = _ray(origin, aim, ability["alcance"])
    else:
        planned = line(origin, aim) if aim != origin else []
    path, pierced, swept = [], [], set()
    inside = []
    for cell in planned:
        if not board.inside(cell):
            break   # a direction shot stops at the edge of the map
        if ability["trajetoria"] == "RETA" and board.wall(cell):
            break
        inside.append(cell)
    slices = _band(origin, inside, ability["largura"], board)
    for cell, around in zip(inside, slices):
        path.append(cell)
        swept |= {spot for spot in around if not board.wall(spot)}   # (a lobbed shot flies over walls)
        if ability["trajetoria"] != "RETA" or ability["colisao"] == "IGNORA":
            continue
        here = [pin for spot in sorted(around, key=lambda c: (distance(cell, c), c[1], c[0]))
                for pin in board.pins_at(spot) if affectable(ability, caster, pin)]
        if not here:
            continue
        if ability["colisao"] == "PARA":
            pierced.extend(here)     # everyone in the front row of a wide shot
            break
        pierced.extend(here)
        if ability["perfura"] and len(pierced) >= ability["perfura"]:
            del pierced[ability["perfura"]:]
            break
    impact = path[-1] if path else origin
    if ability["mira"] != "DIRECAO" and ability["trajetoria"] == "ARCO":
        impact = aim
    result["path"], result["impact"] = path, impact
    result["swept"] = swept

    # 2. affected tiles
    area = area_shape(ability, impact, origin, direction, sorted(swept) if ability["largura"] > 1 else path, board)
    if impact == origin and ability["aoe"] in ("UNICO", "TRAJETO") and ability["mira"] == "DIRECAO":
        area = set()
    result["area"] = area

    # 3. who is hit
    hits, seen = [], set()

    def hit(pin):
        if pin is not None and pin["id"] not in seen and affectable(ability, caster, pin):
            seen.add(pin["id"])
            hits.append(pin)

    for pin in pierced:
        hit(pin)
    for cell in sorted(area, key=lambda c: (distance(impact, c), c[1], c[0])):
        for pin in board.pins_at(cell):
            hit(pin)
    if ability["tipo"] == "CORRENTE" and hits:
        current = hits[0]
        hits[:] = hits[:1]
        seen.clear()
        seen.add(current["id"])
        for _jump in range(ability["saltos"]):
            here = (int(current["grid_x"]), int(current["grid_y"]))
            options = [
                pin for pin in board.pins
                if pin["id"] not in seen and affectable(ability, caster, pin)
                and distance(here, (int(pin["grid_x"]), int(pin["grid_y"]))) <= ability["distancia_salto"]
                and board.clear_between(here, (int(pin["grid_x"]), int(pin["grid_y"])))
            ]
            if not options:
                break
            nxt = min(options, key=lambda pin: (distance(here, (int(pin["grid_x"]), int(pin["grid_y"]))),
                                                int(pin["id"])))
            there = (int(nxt["grid_x"]), int(nxt["grid_y"]))
            result["chain"].append((here, there))
            area.add(there)
            seen.add(nxt["id"])
            hits.append(nxt)
            current = nxt
    result["hits"] = hits
    result["ok"] = True
    return result


def effect_cells(result, board):
    """Tiles a persistent effect occupies after ``result`` (barriers never
    land on someone)."""
    ability = result["ability"]
    if not ability or not ability["duracao"]:
        return set()
    # Only real, open tiles: never a wall, never outside the map.
    cells = {cell for cell in result["area"] if board.inside(cell) and not board.wall(cell)}
    if ability["efeito"] == "BARREIRA":
        cells = {cell for cell in cells if cell not in board.at}
    return cells


def deals_damage_now(spec):
    """PLACEMENT only leaves its effect; everything else hits on the cast."""
    ability = clean_ability(spec)
    return bool(ability) and ability["tipo"] != "COLOCACAO"

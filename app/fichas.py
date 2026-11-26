"""Character sheets (fichas) shared with the Discord bot.

The sheet format and the rules are exactly the bot's (discord-bot/main.py):

* VIDA = 10 + 10 x VIGOR, FORÇA DE VONTADE = 10 + 10 x MENTE.
* Attribute dice are (attribute + 1)d20. "qualitativo" keeps the best die,
  "quantitativo" adds them all. Custom dice default to quantitativo.
* Every attribute goes from 0 to the GM's limit (operation setting
  ``attribute_max``, default 4). Only the GM levels attributes up.
* MOVIMENTO = 3 + (VIGOR + TÉCNICA) // 2 + ``movimento_bonus`` (GM / research).
* Pontos de poder are earned like experience: EVERY time NÚCLEO goes up
  (from its last value, ``nucleo_visto``) the difference is added to
  ``pontos_poder``; NÚCLEO going down (research, the GM) never takes points
  away, and raising it again earns again. At most 10 points in total and 3
  in one power (research can raise both). The poderes
  (emissor / intensificador / manipulador / acumulador) may not add up to more
  than the points earned.
* Equipment slots: cabeca, torso, pernas, botas, luvas, arma, plus up to two
  apetrechos.

Sheets live in the LSH database (``character_sheets``). ``data_json`` holds
the very same dictionary the bot keeps in fichas.json, so the bot can read
and write them through ``discord-bot/lsh_bridge.py`` and both sides stay in
sync. Players see and edit only the sheets whose Discord owner id matches
their own linked Discord id; the GM sees all of them.
"""
from __future__ import annotations

import copy
import json
import random
import re
import secrets
from datetime import datetime, timedelta, timezone

try:
    from .database import is_admin_role
    from .perks import AUTO, perk_of, perk_totals, summary as perk_summary
    from .targeting import ability_text, clean_ability
except ImportError:
    from database import is_admin_role
    from perks import AUTO, perk_of, perk_totals, summary as perk_summary
    from targeting import ability_text, clean_ability


ATTRIBUTES = ("vigor", "tecnica", "mente", "nucleo")
ATTRIBUTE_LABELS = {"vigor": "VIGOR", "tecnica": "TÉCNICA", "mente": "MENTE", "nucleo": "NÚCLEO"}
POWERS = ("emissor", "intensificador", "manipulador", "acumulador")
POWER_LABELS = {"emissor": "EMISSOR", "intensificador": "INTENSIFICADOR", "manipulador": "MANIPULADOR",
                "acumulador": "ACUMULADOR"}
EQUIPMENT_SLOTS = ("cabeca", "torso", "pernas", "botas", "luvas", "arma")
SLOT_LABELS = {
    "cabeca": "Cabeça", "torso": "Torso", "pernas": "Pernas", "botas": "Botas",
    "luvas": "Luvas", "arma": "Arma", "apetrechos": "Apetrechos",
}
MAX_APETRECHOS = 2
# RESISTÊNCIA of the items a ficha wears (armour, a shield ...): taken off
# each hit of that type after the reaction. Set by the GM.
RESISTANCE_TYPES = ("fisico", "arma", "poder")
RESISTANCE_LABELS = {"fisico": "FÍSICO", "arma": "ARMA", "poder": "PODER"}
MAX_RESISTANCE = 20


def clean_resistance(value):
    """{fisico, arma, poder} of whole numbers 0..MAX_RESISTANCE."""
    value = value if isinstance(value, dict) else {}
    return {kind: _whole(value.get(kind), 0, 0, MAX_RESISTANCE) for kind in RESISTANCE_TYPES}


def equipped_bonus(ficha):
    """10.22: the bonuses of the ficha's equipped items (``itens.bonus``,
    written by inventory.sync_sheet_items)."""
    section = (ficha or {}).get("itens")
    bonus = section.get("bonus") if isinstance(section, dict) else None
    return bonus if isinstance(bonus, dict) else {}


def item_resistance(ficha, category):
    """The ficha's item resistance against one type of hit (0 = none): the
    GM's RESISTÊNCIA plus the equipped items' (at most 20)."""
    kind = category if category in RESISTANCE_TYPES else "fisico"
    worn = equipped_bonus(ficha).get("resistencia") if isinstance(equipped_bonus(ficha).get("resistencia"), dict)         else {}
    return min(MAX_RESISTANCE, clean_resistance((ficha or {}).get("resistencia")).get(kind, 0)
               + _whole(worn.get(kind), 0, 0, MAX_RESISTANCE))
MODES = ("qualitativo", "quantitativo")
BASE_MOVEMENT = 3         # blocos por turno com VIGOR 0 e TÉCNICA 0
DEFAULT_MOVEMENT = BASE_MOVEMENT
MAX_MOVEMENT = 30
MAX_MOVEMENT_BONUS = 20
DEFAULT_ATTRIBUTE_MAX = 4   # operation setting "attribute_max" (GM)
ATTRIBUTE_HARD_MAX = 20
MAX_POWER_POINTS = 10
MAX_PER_POWER = 3
MAX_ATTACK_RANGE = 40
NAME_PATTERN = re.compile(r"^[^\s]{1,40}$")


LINK_CODE_LENGTH = 6
LINK_CODE_MINUTES = 10


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def calcular_stats(vigor, mente):
    """(vida, vontade) exactly as the bot computes them."""
    return 10 + (10 * int(vigor)), 10 + (10 * int(mente))


def stats_of(ficha):
    """(max VIDA, max FV): 10 + 10 x VIGOR / MENTE plus research perks."""
    attributes = ficha.get("atributos") if isinstance(ficha.get("atributos"), dict) else {}
    vida, vontade = calcular_stats(_whole(attributes.get("vigor"), 0, 0), _whole(attributes.get("mente"), 0, 0))
    bonus = research_bonus(ficha)
    vida += _whole(attributes.get("vigor"), 0, 0) * _whole(bonus.get("vida_por_vigor"), 0, 0, 99)
    worn = equipped_bonus(ficha)
    return (max(1, vida + _whole(bonus.get("vida"), 0, 0, 999) + _whole(worn.get("vida"), 0, -99, 99)),
            max(1, vontade + _whole(bonus.get("fv"), 0, 0, 999) + _whole(worn.get("fv"), 0, -99, 99)))


def attribute_bonus(ficha, attr):
    """Research added to an attribute's rolls (+2 TÉCNICA, + highest...)."""
    bonus = research_bonus(ficha)
    tests = bonus.get("teste") if isinstance(bonus.get("teste"), dict) else {}
    total = _whole(tests.get(attr), 0, 0, 99)
    worn = equipped_bonus(ficha).get("teste")
    if isinstance(worn, dict):
        total += _whole(worn.get(attr), 0, -99, 99)       # 10.23.1: an item's +tests (the notebook: TÉCNICA)
    if bonus.get("teste_maior"):
        attributes = ficha.get("atributos") if isinstance(ficha.get("atributos"), dict) else {}
        values = {key: _whole(attributes.get(key), 0, 0) for key in ATTRIBUTES}
        if values.get(attr, 0) == max(values.values()):
            total += _whole(bonus.get("teste_maior"), 0, 0, 99)
    return total


def attribute_expr(ficha, attr):
    """(attribute + 1)d20, plus the research bonus: '3d20+2' (and the extra
    die of Aprimoramento Hereditário: '4d20')."""
    attributes = ficha.get("atributos") if isinstance(ficha.get("atributos"), dict) else {}
    bonus = attribute_bonus(ficha, attr)
    extra = research_bonus(ficha).get("dado_extra")
    dice = _whole(attributes.get(attr), 0, 0) + 1 + (_whole(extra.get(attr), 0, 0, 9) if isinstance(extra, dict) else 0)
    return f"{dice}d20" + (f"+{bonus}" if bonus else "")


def attribute_max(con):
    """The GM's attribute limit (operation setting ``attribute_max``)."""
    row = con.execute("SELECT value FROM operation_settings WHERE key='attribute_max'").fetchone()
    return _whole(row["value"], DEFAULT_ATTRIBUTE_MAX, 1, ATTRIBUTE_HARD_MAX) if row else DEFAULT_ATTRIBUTE_MAX


def research_bonus(ficha):
    """The ficha's ``pesquisa`` section: the research perks of its owner
    (written by ``sync_owner_perks``; see perks.py)."""
    section = (ficha or {}).get("pesquisa")
    return section if isinstance(section, dict) else {}


def attribute_caps(ficha, base_max=DEFAULT_ATTRIBUTE_MAX):
    """{attr: highest value allowed}: the GM's limit (the same for every
    character; only the GM levels attributes up)."""
    return {attr: max(0, min(ATTRIBUTE_HARD_MAX, int(base_max))) for attr in ATTRIBUTES}


def power_caps(ficha):
    """(points in total, points in one power) this ficha may have."""
    bonus = research_bonus(ficha)
    return (MAX_POWER_POINTS + _whole(bonus.get("pontos_poder"), 0, 0, 20),
            MAX_PER_POWER + _whole(bonus.get("por_tipo"), 0, 0, 10))


def power_points(ficha):
    """Pontos de poder this ficha may distribute now."""
    total_cap, _per = power_caps(ficha)
    return max(0, min(total_cap, _whole((ficha or {}).get("pontos_poder"), 0, 0)))


def base_movement(attributes):
    """3 + (VIGOR + TÉCNICA) // 2."""
    attributes = attributes if isinstance(attributes, dict) else {}
    return BASE_MOVEMENT + (_whole(attributes.get("vigor"), 0, 0) + _whole(attributes.get("tecnica"), 0, 0)) // 2


def criar_ficha_json(vigor, tecnica, mente, nucleo, dono_id):
    vida, vontade = calcular_stats(vigor, mente)
    return {
        "dono": dono_id,
        "principal": False,
        "atributos": {"vigor": int(vigor), "tecnica": int(tecnica), "mente": int(mente), "nucleo": int(nucleo)},
        "vida": vida,
        "vida_atual": vida,
        "forca_vontade": vontade,
        "forca_vontade_atual": vontade,
        "equipamentos": {
            "cabeca": None, "torso": None, "pernas": None, "botas": None,
            "luvas": None, "apetrechos": [], "arma": None,
        },
        "poderes": {power: 0 for power in POWERS},
        "pontos_poder": min(MAX_POWER_POINTS, max(0, int(nucleo))),
        "nucleo_visto": max(0, int(nucleo)),
        "dados": {
            **{attr: {"expr": f"{int(value) + 1}d20", "mod": 0, "modo": "qualitativo"}
               for attr, value in zip(ATTRIBUTES, (vigor, tecnica, mente, nucleo))},
            "custom": {},
        },
        "movimento": BASE_MOVEMENT + (max(0, int(vigor)) + max(0, int(tecnica))) // 2,
        "movimento_bonus": 0,
        "resistencia": clean_resistance({}),
        "extras": {},
    }


def clean_attack(spec):
    """Optional attack of a custom die (a weapon, a power): an ability for
    the targeting engine (``targeting.py``): it starts at the attacker's pin
    and is aimed on the map. Old specs (straight / curving range, circle and
    cone shapes) are converted. None / empty -> not an attack."""
    return clean_ability(spec)


MAX_FV_COST_TEXT = 60
# 10.22: a cost may take from more than FV: '2d3 VIDA, 1d3 FV, 3d3+VIGOR FV'
# (parts split by commas; a part without a word is FV, as before).
COST_RESOURCES = ("FV", "VIDA")
COST_WORDS = {"fv": "FV", "vontade": "FV", "forca_vontade": "FV", "força_vontade": "FV",
              "vida": "VIDA", "hp": "VIDA", "pv": "VIDA"}
COST_PART_RE = re.compile(r"^(.*?)(?:\s*(" + "|".join(sorted(COST_WORDS, key=len, reverse=True)) + r"))?$")

# An attribute name inside a roll: '1d2+VIGOR', 'NÚCLEOd4', '1d6+MENTE/2'
# (also 'tec', 'vig'...). It becomes the roller's attribute value.
ATTRIBUTE_NAMES = {
    "vigor": "vigor", "vig": "vigor",
    "tecnica": "tecnica", "técnica": "tecnica", "tec": "tecnica", "téc": "tecnica",
    "mente": "mente", "men": "mente",
    "nucleo": "nucleo", "núcleo": "nucleo", "nuc": "nucleo", "núc": "nucleo",
}
ATTRIBUTE_TERM_RE = re.compile(
    "(" + "|".join(sorted((re.escape(name) for name in ATTRIBUTE_NAMES), key=len, reverse=True)) + r")"
    r"(?:([*x/])(\d{1,3}))?"
)


def has_attribute_terms(expr):
    return bool(ATTRIBUTE_TERM_RE.search(str(expr or "").lower()))


def resolve_attributes(expr, attributes=None):
    """'1d2+VIGOR' -> '1d2+3' with the roller's attributes (0 for a missing
    one, so a formula is still checked without a ficha). 'MENTE/2' rounds
    down, 'VIGOR*2' (or x2) multiplies."""
    attributes = attributes if isinstance(attributes, dict) else {}

    def value(match):
        number = _whole(attributes.get(ATTRIBUTE_NAMES[match.group(1)]), 0, 0, 999)
        if match.group(2) == "/":
            number //= max(1, int(match.group(3)))
        elif match.group(2):
            number *= int(match.group(3))
        return str(number)

    return ATTRIBUTE_TERM_RE.sub(value, str(expr if expr is not None else "").replace(" ", "").lower())


def _clean_cost_formula(text):
    """One part's formula: '3', '1d4', '2d3+1', '1+mente/2' ('' = free)."""
    text = str(text if text is not None else "").strip().lower().replace(" ", "")
    if text in ("", "0", "-", "—"):
        return ""
    if text.isdigit():
        if int(text) > 999:
            raise ValueError("A cost must be at most 999.")
        return str(int(text))
    if not re.fullmatch(r"(\d*d\d+|\d+)([+-](\d*d\d+|\d+))*", resolve_attributes(text)):
        raise ValueError("Cost: write a number (3), dice (1d4, 2d3+1) or use an attribute (1+MENTE), "
                         "and what it takes: '2d3 VIDA, 1d3 FV'.")
    rolar_expr(text, "quantitativo", random.Random(0))  # validates sizes
    return text


def cost_parts(value):
    """[(formula, 'FV' | 'VIDA')] of a cost ('2d3 VIDA, 1d3 FV, 3d3+VIGOR FV'). Raises ValueError."""
    text = str(value if value is not None else "").strip()
    if text in ("", "0", "-", "—"):
        return []
    if len(text) > MAX_FV_COST_TEXT:
        raise ValueError(f"The cost is too long (at most {MAX_FV_COST_TEXT} letters).")
    parts = []
    for piece in re.split(r"[,;]", text):
        piece = piece.strip()
        if not piece:
            continue
        match = COST_PART_RE.match(piece.lower())
        formula = _clean_cost_formula(match.group(1))
        if formula:
            parts.append((formula, COST_WORDS.get(match.group(2) or "", "FV")))
    return parts


def clean_fv_cost(value):
    """Optional cost of a custom die: FORÇA DE VONTADE as a whole number
    ('3'), dice ('1d4', '2d3+1') or with attributes ('1+MENTE/2'); 10.22: or
    several parts that take VIDA and / or FV: '2d3 VIDA, 1d3 FV'. A cost
    with only FV parts and no word is kept as it was ('1d4').
    '' / 0 / None -> '' (free). Raises ValueError."""
    parts = cost_parts(value)
    if not parts:
        return ""
    words = str(value).lower()
    if len(parts) == 1 and parts[0][1] == "FV" and not any(word in words for word in COST_WORDS):
        return parts[0][0]
    return ", ".join(f"{formula} {resource}" for formula, resource in parts)


def cost_range(cost, attributes=None):
    """{'FV': (lowest, highest), 'VIDA': (lowest, highest)} of a cost."""
    ranges = {resource: [0, 0] for resource in COST_RESOURCES}
    for formula, resource in cost_parts(cost):
        low, high = _formula_range(resolve_attributes(formula, attributes))
        ranges[resource][0] += low
        ranges[resource][1] += high
    return {resource: (low, high) for resource, (low, high) in ranges.items()}


def roll_cost(cost, rng=None, attributes=None):
    """{'FV': n, 'VIDA': n, 'details': [...]} of one payment of a cost."""
    paid = {resource: 0 for resource in COST_RESOURCES}
    details = []
    for formula, resource in cost_parts(cost):
        rolled, total = rolar_expr(formula, "quantitativo", rng, attributes=attributes)
        paid[resource] += max(0, int(total))
        details.append(f"{formula} {resource}: " + "+".join(str(d) for d in rolled))
    paid["details"] = details
    return paid


def cost_note(paid, extra=""):
    """'−2 VIDA, −3 FV' ('' when nothing was paid)."""
    parts = [f"−{int(paid.get(resource) or 0)} {resource}" for resource in ("VIDA", "FV")
             if int(paid.get(resource) or 0)]
    text = ", ".join(parts)
    return f"{text} ({extra})" if text and extra else text


MAX_ON_HIT_ROUNDS = 20
# The battle's preset conditions (battle.CONDITION_PRESETS is this).
CONDITION_PRESETS = (
    "ATORDOADO", "SANGRANDO", "CAÍDO", "CEGO", "ENVENENADO", "QUEIMANDO",
    "IMOBILIZADO", "INVISÍVEL", "PROTEGIDO", "INSPIRADO",
)


def known_conditions(con):
    """Every condition name an ON HIT may use: the presets and the GM's own (CONDITIONS)."""
    names = set(CONDITION_PRESETS)
    try:
        names |= {str(row["name"]) for row in con.execute("SELECT name FROM battle_condition_types").fetchall()}
    except Exception:            # (a database from before the battle tables)
        pass
    return names


def check_on_hit(con, on_hit, what):
    """10.19.3: an ON HIT whose condition doesn't exist (a typo: ENVENEADO) did nothing in battle,
    silently. Raises ValueError naming what exists."""
    if on_hit and on_hit["nome"] not in known_conditions(con):
        raise ValueError(f"{what} ON HIT: there is no condition called {on_hit['nome']}. Use one of "
                         + ", ".join(sorted(known_conditions(con))) + " (or make it in BATTLE > CONDITIONS).")


def clean_on_hit(value):
    """10.16: the condition a custom die puts on whoever it hits (ON HIT):
    'ENVENENADO 2' / {'nome': 'ENVENENADO', 'rodadas': 2} -> {'nome', 'rodadas'}
    (rodadas None = the condition's own duration). ''/None/'-' -> None.
    Raises ValueError."""
    if value in (None, "", "-", "—"):
        return None
    if isinstance(value, dict):
        name, rounds = value.get("nome"), value.get("rodadas")
    else:
        words = str(value).split()
        if not words:
            return None
        rounds = words[-1] if len(words) > 1 and words[-1].isdigit() else None
        name = " ".join(words[:-1] if rounds is not None else words)
    name = " ".join(str(name or "").split()).upper()
    if not name or name in ("NENHUMA", "NADA", "OFF", "NONE"):
        return None
    if len(name) > 24:
        raise ValueError("ON HIT: the condition's name is at most 24 letters.")
    if rounds in (None, "", 0, "0"):
        rounds = None
    else:
        try:
            rounds = int(rounds)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("ON HIT: the rounds must be a whole number.") from None
        if not 1 <= rounds <= MAX_ON_HIT_ROUNDS:
            raise ValueError(f"ON HIT: from 1 to {MAX_ON_HIT_ROUNDS} rounds.")
    return {"nome": name, "rodadas": rounds}


def on_hit_text(condition):
    """'ENVENENADO 2' (what the FICHAS table shows), '' for none."""
    if not condition:
        return ""
    return condition["nome"] + (f" {condition['rodadas']}" if condition.get("rodadas") else "")


def fv_cost_range(cost, attributes=None):
    """(lowest, highest) the FV part of a cost can come out as (with the
    payer's attributes when it names one)."""
    return cost_range(cost, attributes)["FV"]


def _formula_range(cost):
    if not cost:
        return 0, 0
    low = high = 0
    for sign, term in re.findall(r"([+-]?)(\d*d\d+|\d+)", cost):
        factor = -1 if sign == "-" else 1
        if "d" in term:
            count, faces = term.split("d")
            count = max(1, int(count) if count else 1)
            values = (count, count * max(1, int(faces)))
        else:
            values = (int(term), int(term))
        low += factor * (values[0] if factor > 0 else values[1])
        high += factor * (values[1] if factor > 0 else values[0])
    return max(0, low), max(0, high)


def attack_text(spec):
    """'projétil · alcance 6 · para no 1º' ... ('' for none)."""
    return ability_text(spec)


def movement_of(ficha):
    """Blocks per turn: 3 + (VIGOR + TÉCNICA) // 2 + the ficha's bonus."""
    ficha = ficha if isinstance(ficha, dict) else {}
    bonus = _whole(ficha.get("movimento_bonus"), 0, -MAX_MOVEMENT, MAX_MOVEMENT_BONUS)
    bonus += _whole(research_bonus(ficha).get("movimento"), 0, 0, MAX_MOVEMENT)
    bonus += _whole(equipped_bonus(ficha).get("movimento"), 0, -MAX_MOVEMENT, MAX_MOVEMENT)
    return max(0, min(MAX_MOVEMENT, base_movement(ficha.get("atributos")) + bonus))


def _number(value, what):
    """A whole number someone typed (the app, the bot) or a clear
    ValueError: None / "abc" / infinity used to crash with TypeError or
    OverflowError, which the bot and the app don't show as a message."""
    try:
        if isinstance(value, bool):
            raise TypeError
        return int(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{what} must be a whole number.") from None


def _whole(value, default=0, low=None, high=None):
    """``value`` as a whole number; anything that isn't one -> ``default``."""
    if isinstance(value, bool):
        value = default
    try:
        number = int(float(value)) if isinstance(value, (int, float, str)) else int(default)
    except (ValueError, OverflowError):
        number = int(default)
    if low is not None:
        number = max(low, number)
    if high is not None:
        number = min(high, number)
    return number


def _section(data, key):
    """``data[key]`` as a dict (a broken value becomes an empty one)."""
    if not isinstance(data.get(key), dict):
        data[key] = {}
    return data[key]


def owner_id(value):
    """A ficha's ``dono`` as the bot compares it: the Discord id as a number.
    A fichas.json with "dono": "566..." (in quotes) used to be imported as
    text, and then the bot told the owner the ficha wasn't theirs."""
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return value


def normalize_ficha(ficha):
    """Fill anything an older bot version may have left out. Never raises:
    a broken value (hand-edited fichas.json, an old format) falls back to a
    sane default, so one bad ficha can't take the battle screen or the
    FICHAS page down for everyone."""
    data = copy.deepcopy(ficha) if isinstance(ficha, dict) else {}
    attrs = _section(data, "atributos")
    for attr in ATTRIBUTES:
        attrs[attr] = _whole(attrs.get(attr), 0, 0, 999)
    if not isinstance(data.get("pesquisa"), dict):
        data["pesquisa"] = {}
    vida, vontade = stats_of(data)
    data["vida"] = _whole(data.get("vida"), vida, 0, 999999) or vida
    data["forca_vontade"] = _whole(data.get("forca_vontade"), vontade, 0, 999999) or vontade
    data["vida_atual"] = _whole(data.get("vida_atual", data["vida"]), data["vida"], 0, 999999)
    data["forca_vontade_atual"] = _whole(data.get("forca_vontade_atual", data["forca_vontade"]),
                                         data["forca_vontade"], 0, 999999)
    data["principal"] = bool(data.get("principal", False)) if isinstance(data.get("principal", False), (bool, int)) \
        else False
    data["dono"] = owner_id(data.get("dono"))
    equipment = _section(data, "equipamentos")
    for slot in EQUIPMENT_SLOTS:
        if not isinstance(equipment.get(slot), str):
            equipment[slot] = None
    if not isinstance(equipment.get("apetrechos"), list):
        equipment["apetrechos"] = []
    equipment["apetrechos"] = [str(item) for item in equipment["apetrechos"] if isinstance(item, (str, int))]
    powers = _section(data, "poderes")
    for power in POWERS:
        powers[power] = _whole(powers.get(power), 0, 0, 999)
    if not isinstance(data.get("pesquisa"), dict):
        data["pesquisa"] = {}
    if data["pesquisa"]:
        # 10.19.3: the line the FICHAS page and !ficha show is worked out on every read (it was saved
        # with the ficha, so an old one kept an old, shorter list).
        try:
            data["pesquisa"]["resumo"] = perk_summary(
                {key: value for key, value in data["pesquisa"].items() if key != "resumo"})
        except (TypeError, ValueError, KeyError, AttributeError):
            pass                                  # (a broken section keeps what it had)
    # Pontos de poder: every rise of NÚCLEO (since its last value) adds the
    # difference; a drop never takes any away. A ficha from before 10.13
    # keeps what it had (its NÚCLEO, or more if its poderes used more).
    total_cap, _per = power_caps(data)
    if "nucleo_teto" in data and "nucleo_visto" not in data:     # 10.13 builds before the fix
        data["nucleo_visto"] = data["nucleo_teto"]
    data.pop("nucleo_teto", None)
    if "pontos_poder" not in data or "nucleo_visto" not in data:
        data["pontos_poder"] = min(total_cap, max(attrs["nucleo"], sum(powers[power] for power in POWERS)))
        data["nucleo_visto"] = attrs["nucleo"]
    data["pontos_poder"] = _whole(data.get("pontos_poder"), 0, 0, 999)
    seen = _whole(data.get("nucleo_visto"), attrs["nucleo"], 0, 999)
    if attrs["nucleo"] > seen:
        earned = data["pontos_poder"] + attrs["nucleo"] - seen
        data["pontos_poder"] = max(data["pontos_poder"], min(total_cap, earned))
    data["nucleo_visto"] = attrs["nucleo"]
    dice = _section(data, "dados")
    for attr in ATTRIBUTES:
        entry = _section(dice, attr)
        entry["expr"] = attribute_expr(data, attr)     # derived (the bot rolls it as stored)
        entry.setdefault("mod", 0)
        if entry.get("modo") not in MODES:
            entry["modo"] = "qualitativo"
    custom = {}
    for name, spec in _section(dice, "custom").items():
        if isinstance(spec, (str, int)) and not isinstance(spec, bool):
            spec = {"expr": str(spec)}        # the oldest format: just the roll
        if not isinstance(spec, dict):
            continue                          # not a die at all
        spec = dict(spec)
        spec["expr"] = str(spec["expr"]) if isinstance(spec.get("expr"), (str, int)) else "1d20"
        if spec.get("modo") not in MODES:
            spec["modo"] = "quantitativo"
        if "ataque" in spec:
            try:
                usable = isinstance(spec["ataque"], dict) and clean_ability(spec["ataque"]) is not None
            except (ValueError, TypeError):
                usable = False
            if not usable:
                spec.pop("ataque")        # unreadable: a plain die, not a crash
        if "custo_fv" in spec:
            try:
                clean_fv_cost(spec["custo_fv"])
            except (ValueError, TypeError):
                spec.pop("custo_fv")
        if "custo_fv" in spec and not isinstance(spec["custo_fv"], (str, int)):
            spec.pop("custo_fv")
        if "acerto" in spec:
            try:
                spec["acerto"] = clean_acerto(spec["acerto"])
            except (ValueError, TypeError):
                spec["acerto"] = ""
            if not spec["acerto"] or spec["acerto"] == DEFAULT_ACERTO:
                spec.pop("acerto")            # 1d20 is the default: not stored
        if "categoria" in spec:
            try:
                spec["categoria"] = _category(spec["categoria"])
            except ValueError:
                spec["categoria"] = "fisico"
            if spec["categoria"] == "fisico":
                spec.pop("categoria")
        if "condicao" in spec:
            try:
                spec["condicao"] = clean_on_hit(spec["condicao"])
            except (ValueError, TypeError, AttributeError):
                spec["condicao"] = None
            if not spec["condicao"]:
                spec.pop("condicao")
        custom[str(name)] = spec
    dice["custom"] = custom
    data["movimento_bonus"] = _whole(data.get("movimento_bonus"), 0, -MAX_MOVEMENT, MAX_MOVEMENT_BONUS)
    data["movimento"] = movement_of(data)   # derived; stored so the bot can show it
    data["resistencia"] = clean_resistance(data.get("resistencia"))
    if not isinstance(data.get("extras"), dict):
        data["extras"] = {}
    return data


MAX_FLAT = 100_000   # a plain number in a roll (100 dice of 1000 faces is the same size)
DICE_EXPR_RE = re.compile(r"[+-]?(\d*d\d+|\d+)([+-](\d*d\d+|\d+))*")
DICE_TERM_RE = re.compile(r"([+-]?)(?:(\d*)d(\d+)|(\d+))")


def rolar_expr(expr, modo="quantitativo", rng=None, attributes=None):
    """The bot's dice parser, verbatim in behaviour: returns (details, total).

    ``NdF`` terms roll N dice of F faces (N < 1 becomes 1); plain numbers are
    flat modifiers. qualitativo keeps the best die of all the dice terms and
    adds the flat modifiers; quantitativo sums everything. Attribute names
    ('1d2+VIGOR') are the roller's ``attributes`` (0 without them).
    """
    rng = rng or random
    # 'd20' = 1d20, 'D' works like 'd', and every term keeps its own sign
    # (the old parser rolled 'd20' as a flat 20, '1D8' as 9 and turned
    # '1d6-1d4' into 1d6 - 1 + 1d4).
    original = str(expr).replace(" ", "").lower()
    text = resolve_attributes(original, attributes)
    if not original or len(original) > 60 or not text or not DICE_EXPR_RE.fullmatch(text):
        raise ValueError("Write the roll like 2d20, 3d6+2, 1d4-1 or 1d2+VIGOR.")
    total, details, best = 0, [], []
    for match in DICE_TERM_RE.finditer(text):
        sign = -1 if match.group(1) == "-" else 1
        if match.group(3) is not None:
            mult = max(1, int(match.group(2) or 1))
            faces = max(1, int(match.group(3)))
            if mult > 100 or faces > 1000:
                raise ValueError("That roll is too large.")
            rolls = [rng.randint(1, faces) for _ in range(mult)]
            details.append(f"{match.group(0).lstrip('+')}: {rolls}")
            if modo == "quantitativo":
                total += sign * sum(rolls)
            elif sign > 0:
                best.append(max(rolls))
            else:
                total -= max(rolls)
        else:
            if int(match.group(4)) > MAX_FLAT:
                # '1d4+99999999999' passed: the total didn't fit the battle's
                # HP / roll columns and the action failed with a database error.
                raise ValueError("That roll is too large.")
            value = sign * int(match.group(4))
            details.append(str(value))
            total += value
    if modo == "qualitativo" and best:
        total = max(best) + total
    return details, total


def unlink_sheet_pins(con, row):
    """A ficha is being deleted: its battle pins keep the ficha's CURRENT
    VIDA (their own hp / max_hp columns are stale while linked)."""
    data = ficha_data(row["data_json"])
    con.execute(
        "UPDATE battle_pins SET sheet_id=NULL, hp=?, max_hp=? WHERE sheet_id=?",
        (max(0, int(data["vida_atual"])), max(1, int(data["vida"])), int(row["id"])),
    )


# 10.22: every ficha can punch (in battle; not one of its custom dice), at an
# adjacent target. 10.23 (order.txt: "high vigor punches harder, better
# técnica hits the right places, both: a big punch, not exaggerated"):
#   ACERTO 1d20 + TÉCNICA       técnica: it lands, and where it should;
#   DANO   1d4 + VIGOR/2        vigor: how hard it hits;
#   + PONTO CERTO: half of the LOWER of the two (a strong punch in the right
#     place needs both). VIGOR 4 / TÉC 4: 1d4+2+2 (5-8); VIGOR 4 / TÉC 0: 1d4+2
#     (3-6, and it misses more); VIGOR 0 / TÉC 4: 1d4 (1-4, but it lands).
# More than that only comes from a power, a perk or an item.
PUNCH_NAME = "Soco"
PUNCH_EXPR = "1d4+vigor/2"
PUNCH_ACERTO = "1d20+tecnica"
PUNCH_REACH = 1


def punch_bonus(data):
    """PONTO CERTO: half the lower of VIGOR and TÉCNICA (0, 1, 2...)."""
    attributes = (data or {}).get("atributos") if isinstance((data or {}).get("atributos"), dict) else {}
    return min(_whole(attributes.get("vigor"), 0, 0), _whole(attributes.get("tecnica"), 0, 0)) // 2


def punch_expr(data):
    """'1d4+vigor/2' (+ the PONTO CERTO bonus: '1d4+vigor/2+1')."""
    bonus = punch_bonus(data)
    return PUNCH_EXPR + (f"+{bonus}" if bonus else "")


def punch_text(data):
    """How the ficha's punch works, in words (FICHAS page, tooltips)."""
    attributes = (data or {}).get("atributos") if isinstance((data or {}).get("atributos"), dict) else {}
    vigor, tecnica = _whole(attributes.get("vigor"), 0, 0), _whole(attributes.get("tecnica"), 0, 0)
    bonus = punch_bonus(data)
    low, high = 1 + vigor // 2 + bonus, 4 + vigor // 2 + bonus
    return (f"👊 SOCO: ACERTO 1d20+TÉCNICA ({tecnica}) → DANO 1d4 + VIGOR/2 ({vigor // 2})"
            + (f" + {bonus} ponto certo" if bonus else "") + f" = {low}-{high}")


def punch_key(data):
    """'Soco' (or 'Soco_padrão' when the ficha has a custom die called Soco)."""
    custom = ((data or {}).get("dados") or {}).get("custom") or {}
    taken = {str(name).casefold() for name, spec in custom.items() if not (isinstance(spec, dict) and spec.get("padrao"))}
    return PUNCH_NAME if PUNCH_NAME.casefold() not in taken else f"{PUNCH_NAME}_padrão"


def is_builtin(spec):
    return isinstance(spec, dict) and bool(spec.get("padrao"))


def with_punch(data):
    """The ficha (changed in place, also returned) with the standard punch
    among its dice, for the battle."""
    custom = data.setdefault("dados", {}).setdefault("custom", {})
    for name in [name for name, spec in custom.items() if is_builtin(spec)]:
        custom.pop(name)
    custom[punch_key(data)] = {"expr": punch_expr(data), "modo": "quantitativo", "acerto": PUNCH_ACERTO,
                              "padrao": True, "alcance_max": PUNCH_REACH}
    return data


def without_builtins(data):
    """A copy of the ficha without the battle's built-in dice (what is saved)."""
    custom = ((data or {}).get("dados") or {}).get("custom")
    if not isinstance(custom, dict) or not any(is_builtin(spec) for spec in custom.values()):
        return data
    clean = dict(data)
    clean["dados"] = {**data["dados"], "custom": {name: spec for name, spec in custom.items() if not is_builtin(spec)}}
    return clean


def ficha_data(text):
    """A stored ``data_json`` as a normalized ficha. Never raises: text that
    isn't readable JSON counts as an empty ficha, so one broken row can't take
    the battle screen, the FICHAS page or the bot down for everyone."""
    try:
        value = json.loads(text) if isinstance(text, str) else text
    except ValueError:
        value = {}
    return normalize_ficha(value)


def dice_for(ficha, key):
    """(label, expr, modo) for an attribute or custom die of a sheet."""
    ficha = normalize_ficha(ficha)
    key = str(key)
    if key in ATTRIBUTES:
        modo = ficha["dados"].get(key, {}).get("modo", "qualitativo")
        return ATTRIBUTE_LABELS[key], attribute_expr(ficha, key), modo
    custom = ficha["dados"]["custom"].get(key)
    if custom is None:
        raise ValueError("That attribute or custom die does not exist.")
    # '1d2+VIGOR' rolls with this ficha's VIGOR: '1d2+3'.
    expr = str(custom.get("expr", "1d20"))
    return key, resolve_attributes(expr, ficha["atributos"]) if has_attribute_terms(expr) else expr, \
        custom.get("modo", "quantitativo")


DEFAULT_ACERTO = "1d20"
ATTACK_CATEGORIES = {"fisico": "FÍSICO", "arma": "ARMA", "poder": "PODER"}
# 10.23 (order.txt: "choose whether an attack can hurt (or heal, if negative)
# its own user, for unstable powers"): a die's ``si_mesmo``.
SELF_HIT = {"": "—", "AREA": "IN ITS AREA", "SEMPRE": "ALWAYS"}
SELF_HIT_HELP = {"": "never hits you",
                 "AREA": "hits you too when you stand in its area (an explosion at your feet)",
                 "SEMPRE": "hits you too every time you use it (rolled again for you): an unstable power"}


def clean_self_hit(value):
    """'' (the user is never hit), 'AREA' or 'SEMPRE'."""
    word = str(value or "").strip().upper().replace("Á", "A").replace("ÁREA", "AREA")
    aliases = {"": "", "NAO": "", "NÃO": "", "NO": "", "NEVER": "", "—": "", "-": "", "AREA": "AREA",
               "IN ITS AREA": "AREA", "NA AREA": "AREA", "SEMPRE": "SEMPRE", "ALWAYS": "SEMPRE"}
    if word not in aliases:
        raise ValueError("Hits its user: — (never), AREA (when in its area) or SEMPRE (always).")
    return aliases[word]


def _category(value):
    word = str(value or "").strip().lower().replace("í", "i")
    aliases = {"fisico": "fisico", "physical": "fisico", "corpo": "fisico", "arma": "arma", "weapon": "arma",
               "arsenal": "arma", "poder": "poder", "power": "poder"}
    if word in ("", "none"):
        return "fisico"
    if word not in aliases:
        raise ValueError("The attack type is FÍSICO, ARMA or PODER.")
    return aliases[word]


def clean_acerto(value):
    """An ACERTO (to hit) formula: '1d20+VIGOR', '1d20+2' ('' = 1d20)."""
    text = str(value or "").replace(" ", "")
    if not text:
        return ""
    rolar_expr(text, "quantitativo", random.Random(0))          # validates (attributes count as 0)
    return text


def tidy_expr(expr):
    """'1d20+2+1' -> '1d20+3': the plain numbers summed at the end (same roll)."""
    text = str(expr or "").replace(" ", "").lower()
    if not text or not DICE_EXPR_RE.fullmatch(text):
        return str(expr)
    dice, flat = [], 0
    for match in DICE_TERM_RE.finditer(text):
        sign = -1 if match.group(1) == "-" else 1
        if match.group(3) is not None:
            term = match.group(0).lstrip("+")
            dice.append(term if not dice or term.startswith("-") else "+" + term)
        else:
            flat += sign * int(match.group(4))
    if not dice:
        return str(flat)
    return "".join(dice) + (f"{flat:+d}" if flat else "")


def attack_info(ficha, key):
    """How a custom die attacks: {acerto (formula as written), expr (with
    this ficha's attributes), category, ranged}."""
    ficha = normalize_ficha(ficha)
    spec = ficha["dados"]["custom"].get(str(key))
    if spec is None:
        raise ValueError("That custom die does not exist.")
    formula = str(spec.get("acerto") or DEFAULT_ACERTO)
    expr = tidy_expr(resolve_attributes(formula, ficha["atributos"]) if has_attribute_terms(formula) else formula)
    attack = clean_attack(spec.get("ataque"))
    ranged = bool(attack) and int(attack.get("alcance") or 0) > 1
    return {"acerto": formula, "expr": expr, "category": spec.get("categoria", "fisico"), "ranged": ranged}


def roll_text(name, label, expr, modo, details, total):
    return f"🎲 {name} — Rolagem de **{label}** ({expr}, {modo}): {details} → **{total}**"


def change_attributes(data, attributes, base_max=DEFAULT_ATTRIBUTE_MAX):
    """Set attributes on a normalized ficha (in place), with the limit: a
    value may not go ABOVE the ficha's limit (one already above it, from
    before the limit, may stay or go down). VIDA / FV follow; NÚCLEO above
    its highest value so far earns pontos de poder."""
    caps = attribute_caps(data, base_max)
    for attr, value in attributes.items():
        if attr not in ATTRIBUTES:
            raise ValueError(f"Unknown attribute {attr}.")
        try:
            # (None / "abc" / infinity used to crash with TypeError or
            # OverflowError instead of a message the bot and the app show)
            value = int(value) if not isinstance(value, bool) else None
        except (TypeError, ValueError, OverflowError):
            value = None
        if value is None:
            raise ValueError(f"{ATTRIBUTE_LABELS[attr]} must be a whole number.")
        old = int(data["atributos"][attr])
        if value < 0:
            raise ValueError("Attributes can't be negative.")
        if value > caps[attr] and value > old:
            raise ValueError(f"{ATTRIBUTE_LABELS[attr]} goes up to {caps[attr]} (the GM's attribute limit).")
        data["atributos"][attr] = value
        data["dados"][attr]["mod"] = 0
    data["vida"], data["forca_vontade"] = stats_of(data)
    data.update(normalize_ficha(data))
    return data


def set_powers(data, powers):
    """Distribute pontos de poder (in place). A value already above the
    limits (a ficha from before them) may stay or go down, not up."""
    if not isinstance(powers, dict):
        raise ValueError("Pontos de poder: give a number per power.")
    values = {power: _whole(powers.get(power, 0), 0, 0, 999) for power in POWERS}
    old = data["poderes"]
    _total, per_power = power_caps(data)
    for power, value in values.items():
        if value > per_power and value > int(old.get(power, 0)):
            raise ValueError(f"At most {per_power} points in one power.")
    available = power_points(data)
    if sum(values.values()) > available and sum(values.values()) > sum(int(v) for v in old.values()):
        raise ValueError(f"Only {available} pontos de poder to distribute (NÚCLEO gives them as it goes up).")
    data["poderes"] = values
    return data


def spend_attribute(data, attr, amount=1):
    """Research pays with an attribute: it goes down (pontos de poder stay;
    earning that NÚCLEO back gives pontos again, like any rise)."""
    if attr not in ATTRIBUTES:
        raise ValueError(f"Unknown attribute {attr}.")
    if int(data["atributos"][attr]) < amount:
        raise ValueError(f"Not enough {ATTRIBUTE_LABELS[attr]}: this costs {amount}.")
    data["atributos"][attr] = int(data["atributos"][attr]) - amount
    data["vida"], data["forca_vontade"] = stats_of(data)
    data.update(normalize_ficha(data))
    return data


def ficha_rules(ficha, base_max=DEFAULT_ATTRIBUTE_MAX):
    """What the FICHAS page and the bot show next to the numbers."""
    total_cap, per_power = power_caps(ficha)
    return {
        "research": str(research_bonus(ficha).get("resumo") or ""),
        "attribute_bonus": {attr: attribute_bonus(ficha, attr) for attr in ATTRIBUTES},
        "attribute_caps": attribute_caps(ficha, base_max),
        "power_points": power_points(ficha), "power_total_cap": total_cap, "power_per_type": per_power,
        "base_movement": base_movement((ficha or {}).get("atributos")),
    }


def main_sheet(con, owner, lock=False, is_postgres=False):
    """The owner's main ficha row (★, else the oldest) with ``data``, or None."""
    owner = _discord_text(owner)
    if not owner:
        return None
    sql = "SELECT * FROM character_sheets WHERE owner_discord_id=? ORDER BY id"
    if lock and is_postgres:
        sql += " FOR UPDATE"
    rows = [dict(row) for row in con.execute(sql, (owner,)).fetchall()]
    for row in rows:
        row["data"] = ficha_data(row["data_json"])
    return next((row for row in rows if row["data"].get("principal")), rows[0] if rows else None)


def owner_research(con, owner):
    """[(node_key, choice)] researched by the LSH account linked to ``owner``."""
    owner = _discord_text(owner)
    user = con.execute("SELECT id FROM users WHERE discord_id=? AND active=1", (owner,)).fetchone() \
        if owner else None
    if not user:
        return []
    return [(row["node_key"], str(row["choice"] or "")) for row in con.execute(
        "SELECT node_key, choice FROM user_research WHERE user_id=? AND status='DONE'", (int(user["id"]),)
    ).fetchall()]


def write_sheet(con, row, data, label):
    con.execute(
        "UPDATE character_sheets SET data_json=?, owner_discord_id=?, version=version+1, updated_at=?, "
        "updated_by=? WHERE id=?",
        (json.dumps(data, ensure_ascii=False), _discord_text(data.get("dono")) or None, _now(), label,
         int(row["id"])),
    )


def sync_owner_perks(con, owner, label="RESEARCH"):
    """Write the research perks onto the owner's MAIN ficha (``pesquisa``)
    and clear them from their other fichas. Max VIDA / FV follow. Called
    whenever research, the main ficha or the Discord link changes."""
    owner = _discord_text(owner)
    if not owner:
        return
    totals = perk_totals(owner_research(con, owner))
    if totals:
        totals["resumo"] = perk_summary(totals)
    main = main_sheet(con, owner)
    for row in con.execute("SELECT * FROM character_sheets WHERE owner_discord_id=? ORDER BY id",
                           (owner,)).fetchall():
        row = dict(row)
        data = ficha_data(row["data_json"])
        wanted = totals if main is not None and int(row["id"]) == int(main["id"]) else {}
        if data.get("pesquisa") == wanted:
            continue
        data["pesquisa"] = dict(wanted)
        data["vida"], data["forca_vontade"] = stats_of(data)
        write_sheet(con, row, normalize_ficha(data), label)


def sync_user_perks(con, user_id, label="RESEARCH"):
    row = con.execute("SELECT discord_id FROM users WHERE id=?", (int(user_id),)).fetchone()
    if row and row["discord_id"]:
        sync_owner_perks(con, row["discord_id"], label)


def _signed(value):
    return f"+{value}" if int(value) >= 0 else str(value)


def explain_ficha(data, perks=(), items=(), conditions=()):
    """10.23 (order.txt: "the perk modifiers and buffs on the ficha, so they
    see why their numbers are like that"). ``perks``: [(name, node_key,
    choice)] researched (the main ficha's); ``items``: [(name, spec)] equipped;
    ``conditions``: the pin's conditions in a live battle. Returns
    {'rows': [{'what', 'total', 'parts'}], 'perks': [(name, text)],
     'items': [(name, text)], 'conditions': [text], 'punch': text}."""
    data = normalize_ficha(data or {})
    attributes = data["atributos"]
    research_on = bool(research_bonus(data))            # (only the main ficha ★ carries the research)
    perks = list(perks) if research_on else []
    effects = [(name, perk_of(key)["efeito"], choice) for name, key, choice in perks if perk_of(key)["tipo"] == AUTO]
    items = list(items)

    def from_perks(key):
        return [(name, int(effect[key])) for name, effect, _choice in effects
                if isinstance(effect.get(key), int) and not isinstance(effect.get(key), bool) and effect.get(key)]

    def from_items(key):
        out = []
        for name, spec in items:
            value = ((spec or {}).get("bonus") or {}).get(key)
            if value:
                out.append((name, int(value)))
        return out

    rows = []
    vigor, mente = int(attributes.get("vigor") or 0), int(attributes.get("mente") or 0)
    vida_max, fv_max = stats_of(data)
    parts = [f"{10 + 10 * vigor} base (10 + 10 × VIGOR {vigor})"]
    for name, value in from_perks("vida_por_vigor"):
        parts.append(f"+{value * vigor} {name} ({value} per VIGOR)")
    parts += [f"{_signed(value)} {name}" for name, value in from_perks("vida") + from_items("vida")]
    rows.append({"what": "❤ VIDA max", "total": vida_max, "parts": parts})
    parts = [f"{10 + 10 * mente} base (10 + 10 × MENTE {mente})"]
    parts += [f"{_signed(value)} {name}" for name, value in from_perks("fv") + from_items("fv")]
    rows.append({"what": "💡 FV max", "total": fv_max, "parts": parts})
    move = movement_of(data)
    parts = [f"{base_movement(attributes)} base (3 + (VIGOR + TÉCNICA) / 2)"]
    parts += [f"{_signed(value)} {name}" for name, value in from_perks("movimento") + from_items("movimento")]
    if int(data.get("movimento_bonus") or 0):
        parts.append(f"{_signed(int(data['movimento_bonus']))} the GM's bonus")
    rows.append({"what": "👣 MOVIMENTO", "total": f"{move} blocks", "parts": parts})
    for attr in ATTRIBUTES:
        value = int(attributes.get(attr) or 0)
        parts = [f"({ATTRIBUTE_LABELS[attr]} {value} + 1)d20"]
        for name, effect, choice in effects:
            extra = effect.get("dado_extra")
            if isinstance(extra, dict):
                amount = sum(int(n) for key, n in extra.items() if (choice if key == "escolha" else key) == attr)
                if amount:
                    parts.append(f"+{amount} die {name}")
            tests = effect.get("teste")
            if isinstance(tests, dict) and tests.get(attr):
                parts.append(f"+{int(tests[attr])} {name}")
            if effect.get("teste_maior") and value == max(int(v or 0) for v in attributes.values()):
                parts.append(f"+{int(effect['teste_maior'])} {name} (your highest)")
        for name, spec in items:
            amount = (((spec or {}).get("bonus") or {}).get("teste") or {}).get(attr)
            if amount:
                parts.append(f"{_signed(int(amount))} {name}")
        if len(parts) > 1:
            rows.append({"what": f"🎲 {ATTRIBUTE_LABELS[attr]}", "total": attribute_expr(data, attr), "parts": parts})
    acerto = from_items("acerto") + from_perks("dt_poder") + from_perks("dt_distancia")
    if acerto:
        labels = {"dt_poder": "powers", "dt_distancia": "ranged"}
        parts = [f"{_signed(value)} {name}" for name, value in from_items("acerto")]
        for key, label in labels.items():
            parts += [f"{_signed(value)} {name} ({label})" for name, value in from_perks(key)]
        rows.append({"what": "🎯 ACERTO", "total": "", "parts": parts})
    defence = from_perks("esquiva") + from_perks("bloqueio")
    if defence:
        parts = [f"+{value} {name} (ESQUIVA)" for name, value in from_perks("esquiva")]
        parts += [f"+{value} {name} (BLOQUEIO)" for name, value in from_perks("bloqueio")]
        rows.append({"what": "🛡 REACTIONS", "total": "", "parts": parts})
    armour = []
    for name, spec in items:
        for kind, value in (((spec or {}).get("bonus") or {}).get("resistencia") or {}).items():
            armour.append(f"{kind.upper()} −{int(value)} {name}")
    for name, value in sorted(from_perks("reducao_fisica"), key=lambda pair: -pair[1])[:1]:
        armour.append(f"FÍSICO / ARMA −{value} {name}")       # (the biggest one counts, they don't add up)
    if armour:
        rows.append({"what": "🧱 DAMAGE TAKEN", "total": "", "parts": armour})
    starts = from_perks("iniciativa") + from_items("iniciativa")
    if starts:
        rows.append({"what": "⚡ INITIATIVE", "total": "1d20 + " + str(sum(v for _n, v in starts)),
                     "parts": [f"{_signed(value)} {name}" for name, value in starts]})
    sight = from_perks("visao_nevoa") + from_items("visao")
    if sight:
        rows.append({"what": "👁 SIGHT IN THE FOG", "total": f"{3 + sum(v for _n, v in sight)} blocks",
                     "parts": ["3 base"] + [f"{_signed(value)} {name}" for name, value in sight]})
    immune = [(name, ", ".join(((spec or {}).get("bonus") or {}).get("imune") or [])) for name, spec in items
              if ((spec or {}).get("bonus") or {}).get("imune")]
    if immune:
        rows.append({"what": "🛡 IMMUNE TO", "total": "", "parts": [f"{what} ({name})" for name, what in immune]})
    perk_lines = []
    for name, key, choice in perks:
        perk = perk_of(key)
        if perk["tipo"] == AUTO:
            text = perk_summary(perk_totals([(key, choice)])) or "always on"
        elif perk.get("reacao"):
            text = "a reaction: tick it in the REACT! box"
        elif perk["tipo"] == "MESTRE":
            text = "the GM applies it"
        else:
            text = "in battle: ✨ USAR PERK"
        perk_lines.append((name, text))
    item_lines = []
    for name, spec in items:
        bits = []
        bonus = (spec or {}).get("bonus") or {}
        for key, label in (("vida", "VIDA"), ("fv", "FV"), ("movimento", "MOVIMENTO"), ("acerto", "ACERTO")):
            if bonus.get(key):
                bits.append(f"{_signed(int(bonus[key]))} {label}")
        for kind, value in (bonus.get("resistencia") or {}).items():
            bits.append(f"RES {kind.upper()} {int(value)}")
        for attr, value in (bonus.get("teste") or {}).items():
            bits.append(f"{_signed(int(value))} {attr.upper()} tests")
        if bonus.get("iniciativa"):
            bits.append(f"{_signed(int(bonus['iniciativa']))} INITIATIVE")
        if bonus.get("visao"):
            bits.append(f"+{int(bonus['visao'])} sight in the fog")
        if bonus.get("imune"):
            bits.append("immune to " + ", ".join(bonus["imune"]))
        if (spec or {}).get("ataque"):
            bits.append(f"attack {spec['ataque'].get('expr')}")
        item_lines.append((name, " · ".join(bits) or "no bonus"))
    return {"rows": rows, "perks": perk_lines, "items": item_lines, "conditions": list(conditions),
            "punch": punch_text(data), "research": research_on}


REQUEST_KINDS = {"EDIT": "change", "CREATE": "new ficha", "DELETE": "delete"}
REQUEST_KEYS = ("attributes", "powers", "custom_dice", "modes")


def _plain_dice(data):
    """A ficha's own custom dice (not the items' attacks, not the punch)."""
    return {name: spec for name, spec in (((data or {}).get("dados") or {}).get("custom") or {}).items()
            if not (isinstance(spec, dict) and (spec.get("item") or spec.get("padrao")))}


def change_summary(before, after):
    """What a change does, in a few words: 'VIGOR 2 → 3 · EMISSOR 0 → 1 ·
    + die raio (2d6)'. ``before`` / ``after`` are fichas."""
    before, after = normalize_ficha(before or {}), normalize_ficha(after or {})
    parts = []
    for attr in ATTRIBUTES:
        old, new = before["atributos"].get(attr), after["atributos"].get(attr)
        if old != new:
            parts.append(f"{ATTRIBUTE_LABELS[attr]} {old} → {new}")
    for power in POWERS:
        old, new = before["poderes"].get(power), after["poderes"].get(power)
        if old != new:
            parts.append(f"{POWER_LABELS[power]} {old} → {new}")
    for attr in ATTRIBUTES:
        old = (before["dados"].get(attr) or {}).get("modo")
        new = (after["dados"].get(attr) or {}).get("modo")
        if old != new:
            parts.append(f"{ATTRIBUTE_LABELS[attr]} rolls {new}")
    old_dice, new_dice = _plain_dice(before), _plain_dice(after)
    for name, spec in new_dice.items():
        if name not in old_dice:
            parts.append(f"+ die {name} ({spec.get('expr')})")
        elif old_dice[name] != spec:
            was = old_dice[name]
            what = [f"{was.get('expr')} → {spec.get('expr')}"] if was.get("expr") != spec.get("expr") else []
            for key, label in (("acerto", "ACERTO"), ("custo_fv", "COST"), ("categoria", "TYPE"),
                               ("condicao", "ON HIT"), ("ataque", "ATTACK"), ("si_mesmo", "SELF"), ("modo", "MODE")):
                if was.get(key) != spec.get(key):
                    what.append(label)
            parts.append(f"die {name}: " + ", ".join(what))
    for name in old_dice:
        if name not in new_dice:
            parts.append(f"− die {name}")
    return " · ".join(parts)


class SheetService:
    def __init__(self, database, rng=None, player_requests=False):
        """``player_requests`` (10.23, order.txt: "changing the ficha is a
        request to the DM"): a player's change to a ficha (attributes,
        powers, dice), a new ficha or deleting one becomes a request the GM
        accepts. The app and the Discord bot turn it on; VIDA / FV, the ★
        and the pin picture stay the player's."""
        self.db = database
        self.rng = rng or random.SystemRandom()
        self.player_requests = bool(player_requests)

    # ------------------------------------------------------------ access
    @staticmethod
    def _viewer(con, user_id):
        row = con.execute(
            "SELECT id, role, active, discord_id, display_name, username FROM users WHERE id=?",
            (int(user_id),),
        ).fetchone()
        if not row or not row["active"]:
            raise PermissionError("Unknown or inactive account.")
        return dict(row)

    @staticmethod
    def _can_edit(viewer, row):
        if is_admin_role(viewer["role"]):
            return True
        own = str(viewer.get("discord_id") or "").strip()
        return bool(own) and own == str(row["owner_discord_id"] or "")

    def _row(self, con, sheet_id, lock=False):
        sql = "SELECT * FROM character_sheets WHERE id=?"
        if lock and getattr(self.db, "is_postgres", False):
            sql += " FOR UPDATE"
        row = con.execute(sql, (int(sheet_id),)).fetchone()
        if not row:
            raise ValueError("Sheet not found.")
        return dict(row)

    @staticmethod
    def _pack(row, viewer=None, base_max=DEFAULT_ATTRIBUTE_MAX):
        data = ficha_data(row["data_json"])
        sheet = {
            "rules": ficha_rules(data, base_max),
            "id": int(row["id"]), "name": row["name"],
            "owner_discord_id": row["owner_discord_id"], "version": int(row["version"]),
            "updated_at": row["updated_at"], "updated_by": row.get("updated_by", ""),
            "data": data,
        }
        if viewer is not None:
            sheet["editable"] = SheetService._can_edit(viewer, row)
        return sheet

    def _save(self, con, row, data, actor_label):
        con.execute(
            "UPDATE character_sheets SET data_json=?, owner_discord_id=?, version=version+1, "
            "updated_at=?, updated_by=? WHERE id=?",
            (json.dumps(data, ensure_ascii=False), _discord_text(data.get("dono")) or None, _now(),
             actor_label, int(row["id"])),
        )

    @staticmethod
    def _label(viewer):
        return f"APP:{viewer.get('username') or viewer.get('id')}"

    # ------------------------------------------------------------- reads
    def list_sheets(self, viewer_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, viewer_id)
            limit = attribute_max(con)
            rows = [dict(row) for row in con.execute(
                "SELECT * FROM character_sheets ORDER BY LOWER(name)"
            ).fetchall()]
            owners = {
                str(row["discord_id"]): row["display_name"]
                for row in con.execute(
                    "SELECT discord_id, display_name FROM users WHERE discord_id IS NOT NULL AND discord_id<>''"
                ).fetchall()
            }
        sheets = []
        for row in rows:
            if not is_admin_role(viewer["role"]) and not self._can_edit(viewer, row):
                continue
            sheet = self._pack(row, viewer, limit)
            sheet["owner_name"] = owners.get(str(row["owner_discord_id"] or ""), "")
            sheets.append(sheet)
        return sheets

    def get_sheet(self, sheet_id, viewer_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, viewer_id)
            row = self._row(con, sheet_id)
            if not is_admin_role(viewer["role"]) and not self._can_edit(viewer, row):
                raise PermissionError("That sheet belongs to someone else.")
            return self._pack(row, viewer, attribute_max(con))

    # -------------------------------------------------- 10.22: pin pictures
    MAX_TOKEN_BYTES = 400_000

    def set_token(self, sheet_id, actor_id, image_b64):
        """The picture of the ficha's pin on the battle map (a PNG / JPEG in
        base64, '' to go back to the initials). Its owner or the GM."""
        image_b64 = str(image_b64 or "").strip()
        if len(image_b64) > self.MAX_TOKEN_BYTES:
            raise ValueError("That picture is too big: pick a smaller one.")
        if image_b64:
            import base64
            import binascii
            try:
                head = base64.b64decode(image_b64[:64] + "=" * (-len(image_b64[:64]) % 4), validate=False)[:8]
            except (binascii.Error, ValueError):
                raise ValueError("That isn't a picture.") from None
            if not (head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8")):
                raise ValueError("The pin picture must be a PNG or JPEG.")
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id)
            if not self._can_edit(viewer, row):
                raise PermissionError("Only its owner or the GM changes a ficha's pin picture.")
            if con.execute("SELECT 1 FROM sheet_tokens WHERE sheet_id=?", (int(sheet_id),)).fetchone():
                con.execute("UPDATE sheet_tokens SET image_b64=?, version=version+1, updated_at=? WHERE sheet_id=?",
                            (image_b64, _now(), int(sheet_id)))
            else:
                con.execute("INSERT INTO sheet_tokens(sheet_id,version,image_b64,updated_at) VALUES(?,1,?,?)",
                            (int(sheet_id), image_b64, _now()))

    def tokens(self, sheet_ids, known=None):
        """{sheet_id: {version, image}} of the pin pictures whose version
        isn't ``known[sheet_id]`` (pictures are only sent when they change)."""
        known = {int(key): int(value) for key, value in (known or {}).items()}
        ids = sorted({int(sheet_id) for sheet_id in sheet_ids or () if sheet_id})
        if not ids:
            return {}
        with self.db.connect() as con:
            rows = con.execute(
                "SELECT sheet_id, version, image_b64 FROM sheet_tokens WHERE sheet_id IN ("
                + ",".join("?" for _ in ids) + ")", tuple(ids)).fetchall()
        return {int(row["sheet_id"]): {"version": int(row["version"]), "image": row["image_b64"]}
                for row in rows if known.get(int(row["sheet_id"])) != int(row["version"])}

    def attribute_limit(self):
        """The GM's attribute limit (operation setting ``attribute_max``)."""
        with self.db.connect() as con:
            return attribute_max(con)

    def sheets_version(self):
        """Cheap change token: count and summed versions of every sheet."""
        with self.db.connect() as con:
            row = con.execute(
                "SELECT COUNT(*) AS total, COALESCE(SUM(version),0) AS versions FROM character_sheets"
            ).fetchone()
            return f"{row['total']}:{row['versions']}"

    # ------------------------------------------------------------ writes
    def create_sheet(self, name, vigor, tecnica, mente, nucleo, actor_id, owner_discord_id=None):
        name = str(name or "").strip()
        if not NAME_PATTERN.match(name):
            raise ValueError("Sheet names are one word (no spaces), like on Discord: !ficha criar <nome>.")
        values = [_number(v, ATTRIBUTE_LABELS[attr]) for v, attr in zip((vigor, tecnica, mente, nucleo), ATTRIBUTES)]
        with self.db.connect() as con:
            limit = attribute_max(con)
            if any(v < 0 or v > limit for v in values):
                raise ValueError(f"Attributes must be between 0 and {limit} (the GM's attribute limit).")
            viewer = self._viewer(con, actor_id)
            admin = is_admin_role(viewer["role"])
            owner = _discord_text(owner_discord_id) if admin and owner_discord_id else _discord_text(viewer.get("discord_id"))
            if not owner and not admin:
                raise ValueError("Link your Discord first (PREFERENCES > LINK DISCORD), so the bot knows the sheet is yours.")
            if con.execute("SELECT 1 FROM character_sheets WHERE name=?", (name,)).fetchone():
                raise ValueError("A sheet with that name already exists.")
            if self.player_requests and not admin:
                payload = {"name": name, **dict(zip(ATTRIBUTES, values))}
                summary = f"new ficha {name}: " + " · ".join(
                    f"{ATTRIBUTE_LABELS[attr]} {value}" for attr, value in zip(ATTRIBUTES, values))
                return self._file_request(con, viewer, None, name, "CREATE", payload, summary)
            data = criar_ficha_json(*values, int(owner) if owner and owner.isdigit() else owner)
            has_any = owner and con.execute(
                "SELECT 1 FROM character_sheets WHERE owner_discord_id=?", (owner,)
            ).fetchone()
            data["principal"] = bool(owner) and not has_any
            cursor = con.execute(
                "INSERT INTO character_sheets(name,owner_discord_id,data_json,version,updated_at,updated_by) "
                "VALUES(?,?,?,1,?,?) RETURNING id",
                (name, owner or None, json.dumps(data, ensure_ascii=False), _now(), self._label(viewer)),
            )
            sheet_id = int(cursor.fetchone()[0])
            sync_owner_perks(con, owner)          # a first ficha gets the player's research
            return sheet_id

    def update_sheet(self, sheet_id, actor_id, attributes=None, powers=None, equipment=None,
                     custom_dice=None, modes=None, owner_discord_id=None, movement=None,
                     movement_bonus=None, resistance=None):
        """Edit a sheet the way the bot's !ficha editar / !poder /
        !equipamentos / !dados commands do. MOVIMENTO comes from VIGOR and
        TÉCNICA; ``movement`` (blocks per turn in total) and
        ``movement_bonus`` are the GM's."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id, lock=True)
            if not self._can_edit(viewer, row):
                raise PermissionError("You can only edit your own sheets.")
            data = self._edited(con, viewer, row, attributes, powers, equipment, custom_dice, modes,
                                owner_discord_id, movement, movement_bonus, resistance)
            if self.player_requests and not is_admin_role(viewer["role"]):
                return self._file_edit(con, viewer, row, data, {"attributes": attributes, "powers": powers,
                                                                "custom_dice": custom_dice, "modes": modes})
            self._save(con, row, normalize_ficha(data), self._label(viewer))
            if owner_discord_id is not None and is_admin_role(viewer["role"]):
                for who in {_discord_text(row["owner_discord_id"]), _discord_text(owner_discord_id)}:
                    sync_owner_perks(con, who)    # the research goes with the player, not the ficha
            return None

    def _edited(self, con, viewer, row, attributes=None, powers=None, equipment=None, custom_dice=None,
                modes=None, owner_discord_id=None, movement=None, movement_bonus=None, resistance=None):
        """The ficha ``row`` with an edit applied (checked; not saved)."""
        if True:
            data = ficha_data(row["data_json"])
            if attributes:
                change_attributes(data, attributes, attribute_max(con))
            if powers is not None:
                set_powers(data, powers)
            bonus = data["movimento_bonus"]
            if movement is not None:
                try:
                    movement = int(movement) if not isinstance(movement, bool) else -1
                except (TypeError, ValueError, OverflowError):
                    movement = -1              # (junk used to crash instead of this message)
                if not 0 <= movement <= MAX_MOVEMENT:
                    raise ValueError(f"Movement must be between 0 and {MAX_MOVEMENT} blocks.")
                bonus = movement - base_movement(data["atributos"])
            elif movement_bonus is not None:
                bonus = int(movement_bonus)
            if bonus != data["movimento_bonus"]:
                if not is_admin_role(viewer["role"]):
                    raise PermissionError("MOVIMENTO comes from VIGOR and TÉCNICA; only the GM gives a bonus.")
                if not -MAX_MOVEMENT <= bonus <= MAX_MOVEMENT_BONUS:
                    raise ValueError(f"The movement bonus goes from -{MAX_MOVEMENT} to +{MAX_MOVEMENT_BONUS}.")
                data["movimento_bonus"] = bonus
            if resistance is not None:
                wanted = clean_resistance({**data["resistencia"], **(resistance if isinstance(resistance, dict)
                                                                      else {})})
                if wanted != data["resistencia"]:
                    if not is_admin_role(viewer["role"]):
                        raise PermissionError("Only the GM sets the RESISTÊNCIA of the items.")
                    data["resistencia"] = wanted
            if equipment is not None and not is_admin_role(viewer["role"]):
                # 10.22: players equip what their ficha has (INVENTÁRIO), not what they type.
                if len([item for item in equipment.get("apetrechos") or [] if str(item).strip()]) > MAX_APETRECHOS:
                    raise ValueError("At most 2 apetrechos.")
                current = data["equipamentos"]
                for slot in EQUIPMENT_SLOTS:
                    if slot in equipment and str(equipment[slot] or "").strip()[:100] != str(current.get(slot) or ""):
                        raise PermissionError("Equip items from the ficha's INVENTÁRIO (only what the ficha has); "
                                              "the GM gives the items.")
                if "apetrechos" in equipment and [str(item).strip()[:100] for item in equipment["apetrechos"]
                                                  if str(item).strip()] != list(current.get("apetrechos") or []):
                    raise PermissionError("Equip items from the ficha's INVENTÁRIO (only what the ficha has); "
                                          "the GM gives the items.")
                equipment = None
            if equipment is not None:
                for slot in EQUIPMENT_SLOTS:
                    if slot in equipment:
                        text = str(equipment[slot] or "").strip()
                        data["equipamentos"][slot] = text[:100] or None
                if "apetrechos" in equipment:
                    items = [str(item).strip()[:100] for item in equipment["apetrechos"] if str(item).strip()]
                    if len(items) > MAX_APETRECHOS:
                        raise ValueError("At most 2 apetrechos.")
                    data["equipamentos"]["apetrechos"] = items
            if custom_dice is not None:
                # 10.22: the attacks of equipped items stay (the inventory writes them).
                cleaned = {name: spec for name, spec in data["dados"]["custom"].items()
                           if isinstance(spec, dict) and spec.get("item")}
                for dice_name, spec in custom_dice.items():
                    if isinstance(spec, dict) and (spec.get("item") or spec.get("padrao")):
                        continue
                    dice_name = str(dice_name).strip().replace(" ", "_")[:30]
                    expr = str(spec.get("expr") if isinstance(spec, dict) else spec).strip()
                    if not dice_name or not expr:
                        continue
                    rolar_expr(expr, "quantitativo", random.Random(0))  # validates
                    modo = spec.get("modo", "quantitativo") if isinstance(spec, dict) else "quantitativo"
                    cleaned[dice_name] = {"expr": expr, "modo": modo if modo in MODES else "quantitativo"}
                    attack = clean_attack(spec.get("ataque")) if isinstance(spec, dict) else None
                    if attack:
                        cleaned[dice_name]["ataque"] = attack
                    cost = clean_fv_cost(spec.get("custo_fv")) if isinstance(spec, dict) else ""
                    if cost:
                        cleaned[dice_name]["custo_fv"] = cost
                    acerto = clean_acerto(spec.get("acerto")) if isinstance(spec, dict) else ""
                    if acerto and acerto != DEFAULT_ACERTO:
                        cleaned[dice_name]["acerto"] = acerto
                    category = _category(spec.get("categoria")) if isinstance(spec, dict) else "fisico"
                    if category != "fisico":
                        cleaned[dice_name]["categoria"] = category
                    on_hit = clean_on_hit(spec.get("condicao")) if isinstance(spec, dict) else None
                    if on_hit:
                        check_on_hit(con, on_hit, dice_name)
                        cleaned[dice_name]["condicao"] = on_hit
                    self_hit = clean_self_hit(spec.get("si_mesmo")) if isinstance(spec, dict) else ""
                    if self_hit:
                        cleaned[dice_name]["si_mesmo"] = self_hit
                data["dados"]["custom"] = cleaned
            if modes:
                for attr, modo in modes.items():
                    if attr in ATTRIBUTES and modo in MODES:
                        data["dados"][attr]["modo"] = modo
            if owner_discord_id is not None and is_admin_role(viewer["role"]):
                owner = _discord_text(owner_discord_id)
                if owner != _discord_text(row["owner_discord_id"]):
                    # A new owner: it is their main ficha only if they have
                    # none yet (it used to keep its star, giving the new owner
                    # two main fichas and !ficha a random one).
                    others = [ficha_data(other["data_json"]) for other in con.execute(
                        "SELECT data_json FROM character_sheets WHERE owner_discord_id=? AND id<>?",
                        (owner, int(row["id"])),
                    ).fetchall()] if owner else []
                    data["principal"] = bool(owner) and not any(other.get("principal") for other in others)
                data["dono"] = int(owner) if owner and owner.isdigit() else (owner or None)
            return data

    def adjust_stats(self, sheet_id, actor_id, vida=0, vontade=0, absolute=False):
        """The bot's ±HP / ±FV buttons: never below 0, but both may go over
        the max (sobrevida)."""
        vida, vontade = _number(vida, "VIDA"), _number(vontade, "FORÇA DE VONTADE")
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id, lock=True)
            if not self._can_edit(viewer, row):
                raise PermissionError("You can only change your own sheets.")
            data = ficha_data(row["data_json"])
            if absolute:
                data["vida_atual"] = max(0, vida)
                data["forca_vontade_atual"] = max(0, vontade)
            else:
                data["vida_atual"] = max(0, data["vida_atual"] + vida)
                data["forca_vontade_atual"] = max(0, data["forca_vontade_atual"] + vontade)
            self._save(con, row, data, self._label(viewer))
            return data["vida_atual"], data["forca_vontade_atual"]

    def set_principal(self, sheet_id, actor_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id, lock=True)
            if not self._can_edit(viewer, row):
                raise PermissionError("You can only change your own sheets.")
            owner = row["owner_discord_id"]
            if not _discord_text(owner):
                # (It silently did nothing: "main" is per Discord owner.)
                raise ValueError("This ficha has no Discord owner: link it to a player first.")
            for other in con.execute(
                "SELECT * FROM character_sheets WHERE owner_discord_id=?", (owner,)
            ).fetchall():
                other = dict(other)
                data = ficha_data(other["data_json"])
                wanted = int(other["id"]) == int(sheet_id)
                if data.get("principal") != wanted:
                    data["principal"] = wanted
                    self._save(con, other, data, self._label(viewer))
            sync_owner_perks(con, owner)          # the research perks move to the new main ficha

    def delete_sheet(self, sheet_id, actor_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id)
            if not self._can_edit(viewer, row):
                raise PermissionError("You can only delete your own sheets.")
            if self.player_requests and not is_admin_role(viewer["role"]):
                return self._file_request(con, viewer, row["id"], row["name"], "DELETE", {},
                                          f"delete the ficha {row['name']}")
            self._delete(con, viewer, row)
            return None

    def _delete(self, con, viewer, row):
        if True:
            unlink_sheet_pins(con, row)
            con.execute("DELETE FROM character_sheets WHERE id=?", (int(row["id"]),))
            owner = _discord_text(row["owner_discord_id"])
            if owner and ficha_data(row["data_json"]).get("principal"):
                # The main ficha went: the owner's oldest other one takes the
                # star (!ficha / !stats without a name used to find none).
                heir = con.execute(
                    "SELECT * FROM character_sheets WHERE owner_discord_id=? ORDER BY id LIMIT 1", (owner,)
                ).fetchone()
                if heir is not None:
                    heir = dict(heir)
                    data = ficha_data(heir["data_json"])
                    data["principal"] = True
                    self._save(con, heir, data, self._label(viewer))
                sync_owner_perks(con, owner)

    def roll(self, sheet_id, key, actor_id):
        """Roll an attribute or custom die of a sheet the viewer may use."""
        sheet = self.get_sheet(sheet_id, actor_id)
        label, expr, modo = dice_for(sheet["data"], key)
        details, total = rolar_expr(expr, modo, self.rng)
        return {
            "sheet_id": sheet["id"], "name": sheet["name"], "label": label, "expr": expr,
            "modo": modo, "details": details, "total": total,
            "text": roll_text(sheet["name"], label, expr, modo, details, total),
        }

    def explain(self, sheet_id, viewer_id):
        """10.23: why the ficha's numbers are what they are (``explain_ficha``)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, viewer_id)
            row = self._row(con, sheet_id)
            if not is_admin_role(viewer["role"]) and not self._can_edit(viewer, row):
                raise PermissionError("You can only see your own sheets.")
            data = ficha_data(row["data_json"])
            names = {r["node_key"]: r["name"] for r in con.execute("SELECT node_key, name FROM research_nodes").fetchall()}
            perks = [(names.get(key, key), key, choice) for key, choice in owner_research(con, row["owner_discord_id"])]
            items = []
            try:
                for item in con.execute(
                        "SELECT t.name, t.spec_json FROM sheet_items s JOIN item_types t ON t.id=s.item_type_id "
                        "WHERE s.sheet_id=? AND s.equipped=1 ORDER BY s.id", (int(sheet_id),)).fetchall():
                    try:
                        items.append((item["name"], json.loads(item["spec_json"] or "{}")))
                    except ValueError:
                        items.append((item["name"], {}))
            except Exception:                    # (a database older than the INVENTÁRIO)
                items = []
            conditions = []
            pin = con.execute(
                "SELECT p.conditions_json FROM battle_pins p JOIN battle_sessions s ON s.id=p.session_id "
                "WHERE p.sheet_id=? AND s.status='BATTLE' ORDER BY s.id DESC LIMIT 1", (int(sheet_id),)).fetchone()
            if pin is not None:
                try:
                    for entry in json.loads(pin["conditions_json"] or "[]"):
                        rounds = entry.get("rounds")
                        conditions.append(f"{entry.get('name')}" + (f" ({rounds} rd)" if rounds else ""))
                except (ValueError, AttributeError):
                    pass
            return explain_ficha(data, perks, items, conditions)

    # ---------------------------------------------- 10.23: requests to the GM
    def _file_edit(self, con, viewer, row, data, args):
        before = ficha_data(row["data_json"])
        after = normalize_ficha(data)
        summary = change_summary(before, after)
        if not summary:
            return {"request_id": None, "summary": "", "pending": False}
        changed = {
            "attributes": before["atributos"] != after["atributos"],
            "powers": before["poderes"] != after["poderes"],
            "custom_dice": _plain_dice(before) != _plain_dice(after),
            "modes": any((before["dados"].get(a) or {}).get("modo") != (after["dados"].get(a) or {}).get("modo")
                         for a in ATTRIBUTES),
        }
        payload = {key: args[key] for key in REQUEST_KEYS if changed[key] and args.get(key) is not None}
        return self._file_request(con, viewer, row["id"], row["name"], "EDIT", payload, summary)

    def _file_request(self, con, viewer, sheet_id, name, kind, payload, summary):
        """A player's request (EDIT / CREATE / DELETE): a newer one for the same
        ficha replaces the one still waiting; every GM is notified."""
        now = _now()
        if sheet_id is not None:
            con.execute("UPDATE sheet_requests SET status='REPLACED', decided_at=? WHERE status='PENDING' "
                        "AND requester_id=? AND sheet_id=? AND kind=?", (now, int(viewer["id"]), int(sheet_id), kind))
        else:
            con.execute("UPDATE sheet_requests SET status='REPLACED', decided_at=? WHERE status='PENDING' "
                        "AND requester_id=? AND sheet_id IS NULL AND kind=? AND LOWER(sheet_name)=LOWER(?)",
                        (now, int(viewer["id"]), kind, name))
        cursor = con.execute(
            "INSERT INTO sheet_requests(sheet_id,requester_id,kind,sheet_name,payload_json,summary,status,created_at) "
            "VALUES(?,?,?,?,?,?,'PENDING',?) RETURNING id",
            (int(sheet_id) if sheet_id is not None else None, int(viewer["id"]), kind, str(name)[:60],
             json.dumps(payload, ensure_ascii=False), summary[:1000], now))
        request_id = int(cursor.fetchone()[0])
        who = viewer.get("display_name") or viewer.get("username") or "A player"
        for gm in con.execute("SELECT id, role FROM users WHERE active=1").fetchall():
            if is_admin_role(gm["role"]):
                con.execute(
                    "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                    (int(gm["id"]), f"📨 Ficha request: {name}"[:180],
                     f"{who}: {summary}. FICHAS > 📨 REQUESTS."[:1000], "FICHAS", now))
        return {"request_id": request_id, "summary": summary, "pending": True}

    @staticmethod
    def _pack_request(row, names=None):
        request = dict(row)
        try:
            request["payload"] = json.loads(request.pop("payload_json") or "{}")
        except ValueError:
            request["payload"] = {}
        request["requester_name"] = (names or {}).get(int(request["requester_id"]), "")
        return request

    def sheet_requests(self, actor_id, history=10):
        """The GM: every request waiting (and the last decided ones). A player:
        their own."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            names = {int(row["id"]): row["display_name"] or row["username"]
                     for row in con.execute("SELECT id, display_name, username FROM users").fetchall()}
            mine = "" if is_admin_role(viewer["role"]) else " AND requester_id=?"
            args = () if is_admin_role(viewer["role"]) else (int(viewer["id"]),)
            pending = con.execute(f"SELECT * FROM sheet_requests WHERE status='PENDING'{mine} ORDER BY id",
                                  args).fetchall()
            done = con.execute(f"SELECT * FROM sheet_requests WHERE status IN ('ACCEPTED','DENIED'){mine} "
                               f"ORDER BY id DESC LIMIT {int(history)}", args).fetchall()
            return {"pending": [self._pack_request(row, names) for row in pending],
                    "done": [self._pack_request(row, names) for row in done]}

    def requests_waiting(self):
        """How many requests wait for the GM (the FICHAS button's count)."""
        with self.db.connect() as con:
            return int(con.execute("SELECT COUNT(*) AS n FROM sheet_requests WHERE status='PENDING'").fetchone()["n"])

    def cancel_request(self, request_id, actor_id):
        """A player takes back their own request (still waiting)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = con.execute("SELECT * FROM sheet_requests WHERE id=?", (int(request_id),)).fetchone()
            if not row or row["status"] != "PENDING":
                raise ValueError("That request isn't waiting any more.")
            if int(row["requester_id"]) != int(viewer["id"]) and not is_admin_role(viewer["role"]):
                raise PermissionError("That request is someone else's.")
            con.execute("UPDATE sheet_requests SET status='CANCELLED', decided_at=? WHERE id=?",
                        (_now(), int(request_id)))

    def decide_request(self, request_id, accept, actor_id, note=""):
        """The GM ACCEPTs (the change is made now, checked again) or DENYs a
        player's request; the player is told. Returns the request."""
        note = " ".join(str(note or "").split())[:300]
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            if not is_admin_role(viewer["role"]):
                raise PermissionError("Only the GM decides ficha requests.")
            sql = "SELECT * FROM sheet_requests WHERE id=?" + (" FOR UPDATE" if getattr(self.db, "is_postgres", False)
                                                               else "")
            row = con.execute(sql, (int(request_id),)).fetchone()
            if not row or row["status"] != "PENDING":
                raise ValueError("That request isn't waiting any more (decided, replaced or cancelled).")
            request = self._pack_request(row)
            requester = con.execute("SELECT * FROM users WHERE id=?", (int(request["requester_id"]),)).fetchone()
            if accept:
                self._apply_request(con, viewer, request, dict(requester) if requester else {})
            con.execute("UPDATE sheet_requests SET status=?, note=?, decided_by=?, decided_at=? WHERE id=?",
                        ("ACCEPTED" if accept else "DENIED", note, int(viewer["id"]), _now(), int(request_id)))
            if requester is not None:
                verdict = "accepted" if accept else "denied"
                con.execute(
                    "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                    (int(requester["id"]), f"Ficha request {verdict}: {request['sheet_name']}"[:180],
                     (f"The GM {verdict}: {request['summary']}" + (f" — “{note}”" if note else ""))[:1000],
                     "FICHAS", _now()))
            request.update(status="ACCEPTED" if accept else "DENIED", note=note)
            return request

    def _apply_request(self, con, viewer, request, requester):
        payload = request["payload"]
        if request["kind"] == "CREATE":
            owner = _discord_text(requester.get("discord_id"))
            if not owner:
                raise ValueError("The player has no Discord linked any more: the ficha would be nobody's.")
            values = [_number(payload.get(attr), ATTRIBUTE_LABELS[attr]) for attr in ATTRIBUTES]
            limit = attribute_max(con)
            if any(v < 0 or v > limit for v in values):
                raise ValueError(f"Attributes must be between 0 and {limit} (the GM's attribute limit).")
            name = str(payload.get("name") or request["sheet_name"])
            if con.execute("SELECT 1 FROM character_sheets WHERE name=?", (name,)).fetchone():
                raise ValueError(f"A sheet called {name} exists now: deny it (the player picks another name).")
            data = criar_ficha_json(*values, int(owner) if owner.isdigit() else owner)
            has_any = con.execute("SELECT 1 FROM character_sheets WHERE owner_discord_id=?", (owner,)).fetchone()
            data["principal"] = not has_any
            con.execute(
                "INSERT INTO character_sheets(name,owner_discord_id,data_json,version,updated_at,updated_by) "
                "VALUES(?,?,?,1,?,?) RETURNING id",
                (name, owner, json.dumps(data, ensure_ascii=False), _now(), self._label(viewer))).fetchone()
            sync_owner_perks(con, owner)
            return
        row = self._row(con, request["sheet_id"], lock=True) if request.get("sheet_id") is not None else None
        if row is None:
            raise ValueError("That ficha is gone.")
        if request["kind"] == "DELETE":
            self._delete(con, viewer, row)
            return
        args = {key: payload.get(key) for key in REQUEST_KEYS if payload.get(key) is not None}
        data = self._edited(con, viewer, row, **args)
        self._save(con, row, normalize_ficha(data), self._label(viewer))

    # ------------------------------------------------------- import/link
    def import_fichas(self, fichas, actor_id, overwrite=False):
        """Bring the bot's fichas.json into the database. Existing names are
        skipped unless ``overwrite`` is set. Returns (added, updated, skipped)."""
        if not isinstance(fichas, dict):
            raise ValueError("That file is not a fichas.json dictionary.")
        added = updated = skipped = 0
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            if not is_admin_role(viewer["role"]):
                raise PermissionError("Only the GM can import sheets.")
            for name, ficha in fichas.items():
                name = str(name).strip()
                if not name or not isinstance(ficha, dict):
                    skipped += 1
                    continue
                data = normalize_ficha(ficha)
                owner = _discord_text(data.get("dono")) or None
                existing = con.execute("SELECT id FROM character_sheets WHERE name=?", (name,)).fetchone()
                if existing and not overwrite:
                    skipped += 1
                    continue
                if existing:
                    con.execute(
                        "UPDATE character_sheets SET data_json=?, owner_discord_id=?, version=version+1, "
                        "updated_at=?, updated_by=? WHERE id=?",
                        (json.dumps(data, ensure_ascii=False), owner, _now(), self._label(viewer), int(existing["id"])),
                    )
                    updated += 1
                else:
                    con.execute(
                        "INSERT INTO character_sheets(name,owner_discord_id,data_json,version,updated_at,updated_by) "
                        "VALUES(?,?,?,1,?,?)",
                        (name, owner, json.dumps(data, ensure_ascii=False), _now(), self._label(viewer)),
                    )
                    added += 1
            for who in {_discord_text(ficha.get("dono")) for ficha in fichas.values() if isinstance(ficha, dict)}:
                sync_owner_perks(con, who)
        return added, updated, skipped

    def export_fichas(self, actor_id):
        """Everything in the bot's fichas.json format (GM backup)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            if not is_admin_role(viewer["role"]):
                raise PermissionError("Only the GM can export every sheet.")
            return {
                row["name"]: ficha_data(row["data_json"])
                for row in con.execute("SELECT name, data_json FROM character_sheets ORDER BY id").fetchall()
            }

    def discord_owners(self, actor_id):
        """Discord owner ids found on sheets, with the LSH account linked to each."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            if not is_admin_role(viewer["role"]):
                raise PermissionError("Only the GM can link Discord owners.")
            linked = {
                str(row["discord_id"]): dict(row)
                for row in con.execute(
                    "SELECT id, display_name, discord_id FROM users WHERE discord_id IS NOT NULL AND discord_id<>'' AND active=1"
                ).fetchall()
            }
            owners = {}
            for row in con.execute(
                "SELECT owner_discord_id, name FROM character_sheets WHERE owner_discord_id IS NOT NULL ORDER BY name"
            ).fetchall():
                owners.setdefault(str(row["owner_discord_id"]), []).append(row["name"])
            return [
                {"discord_id": owner, "sheets": names, "user": linked.get(owner)}
                for owner, names in owners.items()
            ]

    def set_discord_id(self, user_id, discord_id, actor_id):
        """GM: link any LSH account to a Discord user id. Players may only
        UNLINK themselves here: typing an id would let anyone claim someone
        else's Discord account (and its fichas). They link with a code the
        bot confirms (create_link_code / redeem_link_code)."""
        discord_id = _discord_text(discord_id)
        if discord_id and not discord_id.isdigit():
            raise ValueError("A Discord ID is a long number (Discord: Settings > Advanced > Developer Mode, "
                             "then right-click your name > Copy User ID).")
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            if int(user_id) != int(actor_id) and not is_admin_role(viewer["role"]):
                raise PermissionError("You can only link your own account.")
            if discord_id and not is_admin_role(viewer["role"]):
                raise PermissionError("Use LINK DISCORD: you get a code to type on Discord (!vincular), "
                                      "so the bot can confirm the account is yours.")
            if discord_id:
                _release_from_disabled(con, discord_id)
                taken = con.execute(
                    "SELECT display_name FROM users WHERE discord_id=? AND id<>?", (discord_id, int(user_id))
                ).fetchone()
                if taken:
                    raise ValueError(f"That Discord ID is already linked to {taken['display_name']}.")
            before = con.execute("SELECT discord_id FROM users WHERE id=?", (int(user_id),)).fetchone()
            con.execute("UPDATE users SET discord_id=? WHERE id=?", (discord_id or None, int(user_id)))
            for who in {_discord_text(before["discord_id"] if before else ""), discord_id}:
                sync_owner_perks(con, who)        # research perks follow the link

    def create_link_code(self, user_id):
        """A one-use code (10 minutes) the player types on Discord as
        ``!vincular CODE``: only the bot knows who really typed it."""
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"     # no 0/O, 1/I
        code = "".join(secrets.choice(alphabet) for _ in range(LINK_CODE_LENGTH))
        now = datetime.now(timezone.utc)
        with self.db.connect() as con:
            self._viewer(con, user_id)
            con.execute("DELETE FROM discord_link_codes WHERE user_id=? OR expires_at<?",
                        (int(user_id), now.isoformat(timespec="seconds")))
            con.execute(
                "INSERT INTO discord_link_codes(code,user_id,expires_at,created_at) VALUES(?,?,?,?)",
                (code, int(user_id), (now + timedelta(minutes=LINK_CODE_MINUTES)).isoformat(timespec="seconds"),
                 now.isoformat(timespec="seconds")),
            )
        return code

    def redeem_link_code(self, code, discord_id):
        """The bot: Discord user ``discord_id`` typed ``!vincular code``.
        Links that LSH account to them; returns its display name."""
        code = str(code or "").strip().upper()
        discord_id = _discord_text(discord_id)
        if not discord_id.isdigit():
            raise ValueError("Unknown Discord user.")
        now = _now()
        with self.db.connect() as con:
            row = con.execute("SELECT user_id, expires_at FROM discord_link_codes WHERE code=?",
                              (code,)).fetchone() if code else None
            if not row or str(row["expires_at"]) < now:
                raise ValueError("Código inválido ou expirado. Gere outro no app (PREFERENCES > LINK DISCORD).")
            con.execute("DELETE FROM discord_link_codes WHERE code=?", (code,))
            user = con.execute("SELECT id, display_name, active FROM users WHERE id=?",
                               (int(row["user_id"]),)).fetchone()
            if not user or not user["active"]:
                raise ValueError("Essa conta do LSH não está ativa.")
            _release_from_disabled(con, discord_id)
            taken = con.execute("SELECT display_name FROM users WHERE discord_id=? AND id<>?",
                                (discord_id, int(user["id"]))).fetchone()
            if taken:
                raise ValueError(f"Sua conta do Discord já está ligada a {taken['display_name']} no LSH. "
                                 "Peça ao mestre para desfazer.")
            before = con.execute("SELECT discord_id FROM users WHERE id=?", (int(user["id"]),)).fetchone()
            con.execute("UPDATE users SET discord_id=? WHERE id=?", (discord_id, int(user["id"])))
            for who in {_discord_text(before["discord_id"] if before else ""), discord_id}:
                sync_owner_perks(con, who)
            self.db.audit(con, int(user["id"]), "DISCORD_LINK", "user", int(user["id"]),
                          f"discord_id={discord_id}; confirmed on Discord")
            return str(user["display_name"])


def _release_from_disabled(con, discord_id):
    """A disabled account can't log in any more: it must not keep the
    Discord account (and its fichas) from being linked to the player's
    new account."""
    con.execute("UPDATE users SET discord_id=NULL WHERE discord_id=? AND active=0", (discord_id,))


def _discord_text(value):
    text = str(value if value is not None else "").strip()
    if text.lower() in ("", "none", "null"):
        return ""
    return text

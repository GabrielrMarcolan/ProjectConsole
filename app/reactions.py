"""Reactions (10.13, step 8): ESQUIVA / BLOQUEIO / CONTRA-ATAQUE against an
attack's ACERTO (history/REWORK-10.13.md section 3, the user's design).

Every attack rolls two formulas the player / GM wrote on the custom die:
ACERTO (to hit, default 1d20) and DANO (its usual roll). The attacked one
picks ONE reaction per round:

    ESQUIVA   8 + TÉCNICA + 5 if a VIGOR test >= 15     won: no damage
    BLOQUEIO  8 + VIGOR + 5 if a TÉCNICA test >= 15     won: damage / 2 - VIGOR (min 0)
                                                        lost: damage - (1 + VIGOR / 2) (min 1)
    CONTRA    8 + (VIGOR + TÉCNICA) / 2                 takes the hit; won: strikes back
    NENHUMA   -                                         full damage

A test is the attribute's own dice (its ficha roll, (attribute + 1)d20
keeping the best, plus research). Ties go to the defender. Research adds
to the values (``esquiva`` / ``bloqueio`` / ``bloqueio_falha``) and to
the attacker's ACERTO (``dt_poder`` for powers, ``dt_distancia`` for
ranged attacks).

Pure functions: the battle service rolls with its own rng and stores the
result on the attack request.
"""
from __future__ import annotations

try:
    from .fichas import ATTRIBUTE_LABELS, dice_for, rolar_expr
except ImportError:
    from fichas import ATTRIBUTE_LABELS, dice_for, rolar_expr

FLAT = 8
TEST_DT = 15
TEST_BONUS = 5
FLANK_DT = 10

ESQUIVA, BLOQUEIO, CONTRA, NENHUMA = "ESQUIVA", "BLOQUEIO", "CONTRA", "NENHUMA"
REACTIONS = (ESQUIVA, BLOQUEIO, CONTRA, NENHUMA)
LABELS = {ESQUIVA: "ESQUIVA", BLOQUEIO: "BLOQUEIO", CONTRA: "CONTRA-ATAQUE", NENHUMA: "NENHUMA"}
WORDS_PT = {ESQUIVA: "esquivou", BLOQUEIO: "bloqueou", CONTRA: "contra-atacou", NENHUMA: "não reagiu"}

# Which attribute each reaction tests, and which one its value starts from.
_TEST = {ESQUIVA: "vigor", BLOQUEIO: "tecnica"}
_BASE = {ESQUIVA: "tecnica", BLOQUEIO: "vigor"}


def parse_reaction(text):
    """'esquiva', 'dodge', 'bloqueio', 'contra', 'nada' ... -> a REACTIONS key."""
    word = str(text or "").strip().lower()
    for key, names in ((ESQUIVA, ("esquiva", "esquivar", "dodge", "e")),
                       (BLOQUEIO, ("bloqueio", "bloquear", "block", "b")),
                       (CONTRA, ("contra", "contra-ataque", "contra-atacar", "counter", "c")),
                       (NENHUMA, ("nenhuma", "nada", "none", "n", "nao", "não"))):
        if word in names:
            return key
    raise ValueError("Pick ESQUIVA, BLOQUEIO, CONTRA or NENHUMA.")


def _value(attributes, key):
    try:
        return max(0, int((attributes or {}).get(key) or 0))
    except (TypeError, ValueError):
        return 0


def _bonus(perks, key):
    try:
        return max(0, int((perks or {}).get(key) or 0))
    except (TypeError, ValueError):
        return 0


def acerto_bonus(perks, category, ranged):
    """Research on the attacker's ACERTO: powers (Compreensão / Precisão)
    and ranged attacks (Controle Preciso)."""
    bonus = _bonus(perks, "dt_poder") if category == "poder" else 0
    return bonus + (_bonus(perks, "dt_distancia") if ranged else 0)


def test_roll(ficha, attr, rng):
    """{attr, label, expr, details, total} of an attribute test: the ficha's
    own roll for it, or 1d20 without a ficha."""
    if ficha is not None:
        label, expr, modo = dice_for(ficha, attr)
    else:
        label, expr, modo = ATTRIBUTE_LABELS[attr], "1d20", "qualitativo"
    details, total = rolar_expr(expr, modo, rng)
    return {"attr": attr, "label": label, "expr": expr, "details": [str(d) for d in details], "total": int(total)}


def defense(reaction, attributes, perks, ficha, rng):
    """The defence value of a reaction: {value, base, bonus, test, text}."""
    vig, tec = _value(attributes, "vigor"), _value(attributes, "tecnica")
    if reaction == NENHUMA:
        return {"value": None, "base": 0, "bonus": 0, "test": None, "text": "no reaction"}
    if reaction == CONTRA:
        base = FLAT + (vig + tec) // 2
        return {"value": base, "base": base, "bonus": 0, "test": None,
                "text": f"{FLAT} + (VIGOR {vig} + TÉCNICA {tec}) / 2 = {base}"}
    attr, start = _TEST[reaction], _BASE[reaction]
    start_value = _value(attributes, start)
    research = _bonus(perks, "esquiva" if reaction == ESQUIVA else "bloqueio")
    test = test_roll(ficha, attr, rng)
    test["passed"] = test["total"] >= TEST_DT
    extra = TEST_BONUS if test["passed"] else 0
    value = FLAT + start_value + research + extra
    text = f"{FLAT} + {ATTRIBUTE_LABELS[start]} {start_value}"
    if research:
        text += f" + {research} (research)"
    text += (f" + {TEST_BONUS} ({test['label']} test {test['total']} ≥ {TEST_DT})" if extra
             else f" ({test['label']} test {test['total']} < {TEST_DT})")
    return {"value": value, "base": FLAT + start_value, "bonus": research, "test": test, "text": f"{text} = {value}"}


def outcome(reaction, value, acerto, damage, attributes, perks):
    """(won, final damage) of a reaction against ``acerto`` with ``damage``
    rolled. Ties go to the defender; healing (damage <= 0) is never changed."""
    damage = int(damage)
    if reaction == NENHUMA or value is None:
        return False, damage
    won = int(value) >= int(acerto)
    if damage <= 0:
        return won, damage
    vig = _value(attributes, "vigor")
    if reaction == ESQUIVA:
        return won, 0 if won else damage
    if reaction == BLOQUEIO:
        if won:
            return True, max(0, damage // 2 - vig)
        return False, max(1, damage - (1 + vig // 2 + _bonus(perks, "bloqueio_falha")))
    return won, damage                                   # CONTRA: always takes the hit


def side(kind):
    return "ENEMY" if str(kind) == "ENEMY" else "PARTY"


def flankers(target, pins):
    """Pins of the other side standing on opposite sides of ``target``
    (adjacent, diagonals too). Downed pins (hp <= 0) don't flank."""
    tx, ty = int(target["grid_x"]), int(target["grid_y"])
    around = {}
    for pin in pins:
        if pin["id"] == target["id"] or side(pin["kind"]) == side(target["kind"]):
            continue
        if int(pin.get("hp") if pin.get("hp") is not None else 1) <= 0:
            continue
        dx, dy = int(pin["grid_x"]) - tx, int(pin["grid_y"]) - ty
        if max(abs(dx), abs(dy)) == 1:
            around[(dx, dy)] = pin
    found = []
    for (dx, dy), pin in around.items():
        other = around.get((-dx, -dy))
        if other is not None and pin not in found:
            found += [pin, other]
    return found


def preview(attributes, perks):
    """What each reaction is worth before its test, for the buttons:
    {ESQUIVA: (value without the test, test attribute), ...}."""
    vig, tec = _value(attributes, "vigor"), _value(attributes, "tecnica")
    return {
        ESQUIVA: {"value": FLAT + tec + _bonus(perks, "esquiva"), "test": "vigor"},
        BLOQUEIO: {"value": FLAT + vig + _bonus(perks, "bloqueio"), "test": "tecnica"},
        CONTRA: {"value": FLAT + (vig + tec) // 2, "test": None},
    }

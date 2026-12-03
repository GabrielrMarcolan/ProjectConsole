"""D&D battle rules, pure: conditions, advantage, cover, ranges, areas and
typed damage. Distances in squares (1 square = 1.5 m)."""
from __future__ import annotations

import math
import re

from . import rules

CONDITIONS = ("AGARRADO", "AMEDRONTADO", "ATORDOADO", "CAÍDO", "CEGO", "ENFEITIÇADO", "ENVENENADO", "IMPEDIDO",
              "INCAPACITADO", "INCONSCIENTE", "INVISÍVEL", "PARALISADO", "PETRIFICADO", "SURDO")
TEXT = {
    "AGARRADO": "deslocamento 0", "AMEDRONTADO": "desvantagem em testes e ataques",
    "ATORDOADO": "sem ações, falha FOR/DES, ataques contra têm vantagem",
    "CAÍDO": "desvantagem ao atacar; corpo a corpo contra tem vantagem, à distância desvantagem",
    "CEGO": "desvantagem ao atacar; ataques contra têm vantagem", "ENFEITIÇADO": "não ataca quem o enfeitiçou",
    "ENVENENADO": "desvantagem em ataques e testes",
    "IMPEDIDO": "deslocamento 0, desvantagem ao atacar e em DES, ataques contra têm vantagem",
    "INCAPACITADO": "sem ações nem reações",
    "INCONSCIENTE": "sem ações, falha FOR/DES, ataques contra têm vantagem; de perto é crítico",
    "INVISÍVEL": "vantagem ao atacar; ataques contra têm desvantagem",
    "PARALISADO": "sem ações, falha FOR/DES, ataques contra têm vantagem; de perto é crítico",
    "PETRIFICADO": "sem ações, falha FOR/DES, resistência a todo dano", "SURDO": "não ouve",
}
NO_ACTIONS = {"ATORDOADO", "INCAPACITADO", "INCONSCIENTE", "PARALISADO", "PETRIFICADO"}
NO_MOVE = {"AGARRADO", "IMPEDIDO", "ATORDOADO", "INCONSCIENTE", "PARALISADO", "PETRIFICADO"}
FAILS_BODY = {"ATORDOADO", "INCONSCIENTE", "PARALISADO", "PETRIFICADO"}
BAD_ATTACK = {"AMEDRONTADO", "CAÍDO", "CEGO", "ENVENENADO", "IMPEDIDO"}
BAD_CHECK = {"AMEDRONTADO", "ENVENENADO"}
EASY_TARGET = {"ATORDOADO", "CEGO", "IMPEDIDO", "INCONSCIENTE", "PARALISADO", "PETRIFICADO"}
CLOSE_CRITICAL = {"INCONSCIENTE", "PARALISADO"}
EXTRA_ATTACKS = {"barbaro": ((5, 2),), "guerreiro": ((5, 2), (11, 3), (20, 4)), "monge": ((5, 2),),
                 "paladino": ((5, 2),), "patrulheiro": ((5, 2),)}
COVER = {"": 0, "meia": 2, "tres_quartos": 5}
# Ammunition of a weapon: what an inventory line's name starts with.
AMMUNITION = {"arco_curto": "flecha", "arco_longo": "flecha", "besta_leve": "virote", "besta_de_mao": "virote",
              "besta_pesada": "virote", "funda": "bala", "zarabatana": "agulha"}


def is_ammunition(name, wanted):
    """"Flechas (20)", "Flecha +1", but not "Flecha Assassina" or "Balança"."""
    return bool(re.match(rf"{wanted}(s\b|\s*$|\s*[(+]|\s+de\b)", rules.plain(name)))


def squares(metres):
    return int(math.floor(float(metres) / rules.SQUARE + 1e-9))


def names(conditions):
    return {str(entry.get("name") or "").upper() for entry in conditions or [] if isinstance(entry, dict)}


def can_act(have):
    return not have & NO_ACTIONS


def attacks_per_action(sheet):
    best = 1
    for item in sheet["classes"]:
        for level, count in EXTRA_ATTACKS.get(item["classe"], ()):
            if item["nivel"] >= level:
                best = max(best, count)
    return best


def merge(mode, advantages, disadvantages):
    """The roll's mode: any advantage and any disadvantage cancel out."""
    plus, minus = bool(advantages) or mode == "vantagem", bool(disadvantages) or mode == "desvantagem"
    return "normal" if plus == minus else "vantagem" if plus else "desvantagem"


def attack_mode(mode, attacker, target, distance, ranged, *, long_range=False, hostile_near=False, dodging=False,
                helped=False, exhaustion=0, weapon=False):
    """(mode, the reasons) of an attack: ``attacker`` and ``target`` are the
    sets of their conditions, ``distance`` in squares."""
    plus, minus = [], []
    for name in sorted(attacker & BAD_ATTACK):
        minus.append(f"você está {name}")
    if "INVISÍVEL" in attacker:
        plus.append("você está INVISÍVEL")
    for name in sorted(target & EASY_TARGET):
        plus.append(f"alvo {name}")
    if "INVISÍVEL" in target:
        minus.append("alvo INVISÍVEL")
    if "CAÍDO" in target:
        (plus if distance <= 1 else minus).append("alvo CAÍDO")
    if ranged and hostile_near:
        minus.append("inimigo ao lado")
    if long_range:
        minus.append("longe")
    if dodging:
        minus.append("alvo se esquiva")
    if helped:
        plus.append("ajuda")
    if exhaustion >= 3:
        minus.append("exaustão")
    if weapon:
        minus.append("arma pesada")
    reasons = [f"+ {text}" for text in plus] + [f"− {text}" for text in minus]
    return merge(mode, plus, minus), reasons


def save_mode(mode, have, ability, *, dodging=False, exhaustion=0):
    """The mode of a saving throw, or None when it fails by itself."""
    if ability in ("for", "des") and have & FAILS_BODY:
        return None
    minus = (ability == "des" and "IMPEDIDO" in have) or exhaustion >= 3
    return merge(mode, ability == "des" and dodging, minus)


def typed_damage(amount, kind, resistances=(), vulnerabilities=(), immunities=(), have=()):
    """What lands of ``amount`` damage of that type, and why."""
    if kind in immunities:
        return 0, "imune"
    note = ""
    if kind in resistances or "PETRIFICADO" in have:
        amount, note = amount // 2, "resistente"
    if kind in vulnerabilities:
        amount, note = amount * 2, (note + " e vulnerável") if note else "vulnerável"
    return amount, note


def ability_of(spec, *, default_range=0):
    """The targeting engine's ability for a spell / action / attack shape
    (see ``rules.reach_fields``); None for one that picks its targets."""
    shape, size = spec.get("forma") or "", squares(spec.get("tamanho") or 0)
    reach = squares(spec.get("alcance_m") or 0) or default_range
    if shape == "cone":
        return {"tipo": "CONE", "raio": max(1, min(24, size)), "afeta": "TODOS"}
    if shape == "linha":
        return {"tipo": "LINHA", "alcance": max(1, min(60, size)), "afeta": "TODOS"}
    if shape in ("esfera", "cilindro", "cubo"):
        radius = max(0, size // 2) if shape == "cubo" else max(1, size)
        return {"tipo": "AREA", "alcance": min(60, reach), "alcance_min": 0, "trajetoria": "ARCO",
                "aoe": "QUADRADO" if shape == "cubo" else "CIRCULO", "raio": min(24, radius), "afeta": "TODOS"}
    return None


def target_ability(reach):
    """Pick one target within ``reach`` squares, in line of sight."""
    return {"tipo": "PROJETIL", "mira": "ALVO", "alcance": max(1, min(60, int(reach))), "alcance_min": 1,
            "trajetoria": "RETA", "colisao": "IGNORA", "aoe": "UNICO", "afeta": "TODOS"}

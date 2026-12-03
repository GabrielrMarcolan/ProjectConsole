"""D&D stat blocks (monsters and NPCs), pure: ``normalize`` makes any stored
or typed data a complete one; ``numbers`` computes what the battle needs."""
from __future__ import annotations

import math
import random

from . import rules

SIZES = ("Miúdo", "Pequeno", "Médio", "Grande", "Enorme", "Imenso")
# XP by challenge (SRD 5.1); the key is how the challenge is written.
CHALLENGE_XP = {"0": 10, "1/8": 25, "1/4": 50, "1/2": 100, "1": 200, "2": 450, "3": 700, "4": 1100, "5": 1800,
                "6": 2300, "7": 2900, "8": 3900, "9": 5000, "10": 5900, "11": 7200, "12": 8400, "13": 10000,
                "14": 11500, "15": 13000, "16": 15000, "17": 18000, "18": 20000, "19": 22000, "20": 25000,
                "21": 33000, "22": 41000, "23": 50000, "24": 62000, "25": 75000, "26": 90000, "27": 105000,
                "28": 120000, "29": 135000, "30": 155000}
TEXTS = ("tipo", "alinhamento", "sentidos", "idiomas", "tracos", "reacoes", "lendarias", "descricao")
MAX_ACTIONS = 30


def _words(value, allowed=None):
    """A clean list of words ("fogo, frio" or a list)."""
    if isinstance(value, str):
        value = value.split(",")
    result = []
    for item in value if isinstance(value, list) else []:
        text = rules._text(item, 60).lower()
        if text and text not in result and (allowed is None or text in allowed):
            result.append(text)
    return result[:30]


def action(source):
    """One action: an attack (``bonus``), a save (``save`` + ``cd``) or text."""
    source = rules._dict(source)
    attack = source.get("bonus")
    made = {"nome": rules._text(source.get("nome"), 60),
            "bonus": None if attack is None or isinstance(attack, bool) or attack == ""
            else rules._int(attack, 0, -10, 30),
            "save": source.get("save") if isinstance(source.get("save"), str) and source["save"] in rules.ABILITIES
            else "", "cd": rules._int(source.get("cd"), 10, 1, 40), "meio": bool(source.get("meio")),
            "dano": rules._formula(source.get("dano")), "tipo_dano": rules._text(source.get("tipo_dano"), 20),
            "dano2": rules._formula(source.get("dano2")), "tipo_dano2": rules._text(source.get("tipo_dano2"), 20),
            "recarga": rules._int(source.get("recarga"), 0, 0, 6), "descricao": rules._text(source.get("descricao"), 4000)}
    made.update(rules.reach_fields(source))
    return made


def normalize(data):
    data = rules._dict(data)
    abilities = rules._dict(data.get("atributos"))
    challenge = str(data.get("nd") if data.get("nd") is not None else "").strip()
    made = {
        "tamanho": data.get("tamanho") if isinstance(data.get("tamanho"), str) and data["tamanho"] in SIZES else "Médio",
        "ca": rules._int(data.get("ca"), 10, 0, 60), "pv": rules._int(data.get("pv"), 1, 1, 9999),
        "pv_dados": rules._formula(data.get("pv_dados")),
        "deslocamento": min(120.0, rules._weight(data.get("deslocamento", 9))),
        "atributos": {key: rules._int(abilities.get(key), 10, 1, 30) for key in rules.ABILITIES},
        "saves": {key: rules._int(value, 0, -10, 30) for key, value in sorted(rules._dict(data.get("saves")).items())
                  if key in rules.ABILITIES},
        "pericias": {key: rules._int(value, 0, -10, 30)
                     for key, value in sorted(rules._dict(data.get("pericias")).items()) if key in rules.SKILLS},
        "resistencias": _words(data.get("resistencias"), rules.DAMAGE_TYPES),
        "vulnerabilidades": _words(data.get("vulnerabilidades"), rules.DAMAGE_TYPES),
        "imunidades": _words(data.get("imunidades"), rules.DAMAGE_TYPES),
        "imune_condicoes": _words(data.get("imune_condicoes")),
        "nd": challenge if challenge in CHALLENGE_XP else "0",
        "acoes": [],
    }
    for text in TEXTS:
        made[text] = rules._text(data.get(text), 60 if text in ("tipo", "alinhamento") else 8000)
    for source in rules._list(data.get("acoes")):
        known = action(source)
        if known["nome"] and len(made["acoes"]) < MAX_ACTIONS \
                and not any(rules.plain(known["nome"]) == rules.plain(other["nome"]) for other in made["acoes"]):
            made["acoes"].append(known)
    return made


def proficiency(challenge):
    value = {"1/8": 0, "1/4": 0, "1/2": 0}.get(challenge)
    return rules.proficiency(max(1, int(challenge) if value is None else 1))


def numbers(block):
    mods = {key: rules.modifier(value) for key, value in block["atributos"].items()}
    return {"mods": mods, "saves": {key: block["saves"].get(key, mods[key]) for key in rules.ABILITIES},
            "pericias": {key: block["pericias"].get(key, mods[ability])
                         for key, (_label, ability) in rules.SKILLS.items()},
            "ca": block["ca"], "iniciativa": mods["des"], "proficiencia": proficiency(block["nd"]),
            "percepcao_passiva": 10 + block["pericias"].get("percepcao", mods["sab"]), "xp": CHALLENGE_XP[block["nd"]],
            "quadrados": int(math.floor(block["deslocamento"] / 1.5))}


def roll_hp(block, rng=None):
    """The stat block's PV dice ("2d8+2"), or its average when it has none."""
    if not block["pv_dados"]:
        return block["pv"]
    try:
        return max(1, rules.roll_damage(block["pv_dados"], numbers(block)["mods"], rng=rng or random)["total"])
    except ValueError:
        return block["pv"]


def roll(block, kind, key, mode="normal", rng=None):
    """A check or save of a stat block."""
    d = numbers(block)
    if kind == "atributo" and key in rules.ABILITIES:
        bonus, label = d["mods"][key], rules.ABILITIES[key]
    elif kind == "save" and key in rules.ABILITIES:
        bonus, label = d["saves"][key], f"Resistência de {rules.ABILITIES[key]}"
    elif kind == "pericia" and key in rules.SKILLS:
        bonus, label = d["pericias"][key], rules.SKILLS[key][0]
    else:
        raise ValueError("Essa rolagem não existe.")
    result = rules.roll_d20(bonus, mode, rng)
    result["texto"] = rules._d20_text(label, result)
    return result


def find_action(block, name):
    return next((known for known in block["acoes"] if rules.plain(known["nome"]) == rules.plain(name)), None)


def summary(block):
    return f"ND {block['nd']} · {block['tamanho']} {block['tipo']}".strip(" ·") + f" · CA {block['ca']} · PV {block['pv']}"

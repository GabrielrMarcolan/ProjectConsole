"""D&D 5e (2014) rules, pure: no Qt, no database. Values from the System
Reference Document 5.1 (see ATTRIBUTION); terms in Portuguese. A sheet is a
plain dict (``normalize`` makes any input one); ``derived`` computes every
number shown; the functions at the end change the sheet given to them."""
from __future__ import annotations

import math
import random
import re
import unicodedata

from . import equipment

ATTRIBUTION = ("This work includes material taken from the System Reference Document 5.1 (“SRD 5.1”) by Wizards of "
               "the Coast LLC, available at https://dnd.wizards.com/resources/systems-reference-document. The SRD 5.1 "
               "is licensed under the Creative Commons Attribution 4.0 International License (CC BY 4.0). Adapted and "
               "partly translated into Portuguese; structured data from 5e-bits/5e-database (MIT).")

ABILITIES = {"for": "Força", "des": "Destreza", "con": "Constituição", "int": "Inteligência", "sab": "Sabedoria",
             "car": "Carisma"}
SKILLS = {
    "acrobacia": ("Acrobacia", "des"), "arcanismo": ("Arcanismo", "int"), "atletismo": ("Atletismo", "for"),
    "atuacao": ("Atuação", "car"), "enganacao": ("Enganação", "car"), "furtividade": ("Furtividade", "des"),
    "historia": ("História", "int"), "intimidacao": ("Intimidação", "car"), "intuicao": ("Intuição", "sab"),
    "investigacao": ("Investigação", "int"), "lidar_animais": ("Lidar com Animais", "sab"),
    "medicina": ("Medicina", "sab"), "natureza": ("Natureza", "int"), "percepcao": ("Percepção", "sab"),
    "persuasao": ("Persuasão", "car"), "prestidigitacao": ("Prestidigitação", "des"), "religiao": ("Religião", "int"),
    "sobrevivencia": ("Sobrevivência", "sab"),
}
# (the SRD's subrace is part of the race where it has one)
RACES = {
    "anao": {"nome": "Anão (da colina)", "bonus": {"con": 2, "sab": 1}, "deslocamento": 7.5, "pv_por_nivel": 1},
    "elfo": {"nome": "Elfo (alto elfo)", "bonus": {"des": 2, "int": 1}, "deslocamento": 9.0},
    "halfling": {"nome": "Halfling (pés-leves)", "bonus": {"des": 2, "car": 1}, "deslocamento": 7.5},
    "humano": {"nome": "Humano", "bonus": {key: 1 for key in ABILITIES}, "deslocamento": 9.0},
    "draconato": {"nome": "Draconato", "bonus": {"for": 2, "car": 1}, "deslocamento": 9.0},
    "gnomo": {"nome": "Gnomo (das rochas)", "bonus": {"int": 2, "con": 1}, "deslocamento": 7.5},
    "meio_elfo": {"nome": "Meio-Elfo", "bonus": {"car": 2}, "escolhe": 2, "deslocamento": 9.0},
    "meio_orc": {"nome": "Meio-Orc", "bonus": {"for": 2, "con": 1}, "deslocamento": 9.0},
    "tiefling": {"nome": "Tiefling", "bonus": {"int": 1, "car": 2}, "deslocamento": 9.0},
}


def _class(nome, dado, saves, n_pericias, pericias, subclasse, conjura=None, atributo=None):
    return {"nome": nome, "dado": dado, "saves": tuple(saves.split()), "n_pericias": n_pericias,
            "pericias": tuple(SKILLS) if pericias == "*" else tuple(pericias.split()), "subclasse": subclasse,
            "conjura": conjura, "atributo": atributo}


CLASSES = {
    "barbaro": _class("Bárbaro", 12, "for con", 2, "lidar_animais atletismo intimidacao natureza percepcao "
                      "sobrevivencia", "Caminho do Berserker"),
    "bardo": _class("Bardo", 8, "des car", 3, "*", "Colégio do Conhecimento", "completa", "car"),
    "bruxo": _class("Bruxo", 8, "sab car", 2, "arcanismo enganacao historia intimidacao investigacao natureza "
                    "religiao", "O Corruptor", "pacto", "car"),
    "clerigo": _class("Clérigo", 8, "sab car", 2, "historia intuicao medicina persuasao religiao",
                      "Domínio da Vida", "completa", "sab"),
    "druida": _class("Druida", 8, "int sab", 2, "arcanismo lidar_animais intuicao medicina natureza percepcao "
                     "religiao sobrevivencia", "Círculo da Terra", "completa", "sab"),
    "feiticeiro": _class("Feiticeiro", 6, "con car", 2, "arcanismo enganacao intuicao intimidacao persuasao "
                         "religiao", "Linhagem Dracônica", "completa", "car"),
    "guerreiro": _class("Guerreiro", 10, "for con", 2, "acrobacia lidar_animais atletismo historia intuicao "
                        "intimidacao percepcao sobrevivencia", "Campeão"),
    "ladino": _class("Ladino", 8, "des int", 4, "acrobacia atletismo enganacao intuicao intimidacao investigacao "
                     "percepcao atuacao persuasao prestidigitacao furtividade", "Ladrão"),
    "mago": _class("Mago", 6, "int sab", 2, "arcanismo historia intuicao investigacao medicina religiao",
                   "Escola de Evocação", "completa", "int"),
    "monge": _class("Monge", 8, "for des", 2, "acrobacia atletismo historia intuicao religiao furtividade",
                    "Caminho da Mão Aberta"),
    "paladino": _class("Paladino", 10, "sab car", 2, "atletismo intuicao intimidacao medicina persuasao religiao",
                       "Juramento de Devoção", "meia", "car"),
    "patrulheiro": _class("Patrulheiro", 10, "for des", 3, "lidar_animais atletismo intuicao investigacao natureza "
                          "percepcao furtividade sobrevivencia", "Caçador", "meia", "sab"),
}
XP_LEVELS = (0, 300, 900, 2700, 6500, 14000, 23000, 34000, 48000, 64000, 85000, 100000, 120000, 140000, 165000,
             195000, 225000, 265000, 305000, 355000)
SLOTS = ((2,), (3,), (4, 2), (4, 3), (4, 3, 2), (4, 3, 3), (4, 3, 3, 1), (4, 3, 3, 2), (4, 3, 3, 3, 1),
         (4, 3, 3, 3, 2), (4, 3, 3, 3, 2, 1), (4, 3, 3, 3, 2, 1), (4, 3, 3, 3, 2, 1, 1), (4, 3, 3, 3, 2, 1, 1),
         (4, 3, 3, 3, 2, 1, 1, 1), (4, 3, 3, 3, 2, 1, 1, 1), (4, 3, 3, 3, 2, 1, 1, 1, 1),
         (4, 3, 3, 3, 3, 1, 1, 1, 1), (4, 3, 3, 3, 3, 2, 1, 1, 1), (4, 3, 3, 3, 3, 2, 2, 1, 1))
DAMAGE_TYPES = ("ácido", "concussão", "cortante", "elétrico", "energia", "fogo", "frio", "necrótico", "perfurante",
                "psíquico", "radiante", "trovejante", "veneno")
STANDARD_ARRAY = (15, 14, 13, 12, 10, 8)
POINT_COST = {8: 0, 9: 1, 10: 2, 11: 3, 12: 4, 13: 5, 14: 7, 15: 9}
TEXT_FIELDS = ("antecedente", "alinhamento", "idiomas", "caracteristicas", "personalidade", "notas")
ROLL_MODES = ("normal", "vantagem", "desvantagem")
MAX_LEVEL = 20
COINS = ("pc", "pp", "pe", "po", "pl")
RECOVERY = {"curto": "descanso curto", "longo": "descanso longo", "nunca": "não volta sozinho"}
PREPARING = {"clerigo": 1, "druida": 1, "mago": 1, "paladino": 2}      # (ability + level // this)
RITUALS = {"bardo", "clerigo", "druida", "mago"}
LISTS = ("inventario", "magias", "recursos")
MAX_ENTRIES = 200
MAX_ATTUNED = 3
KG_PER_FOR = 7.5
COINS_PER_KG = 100
SQUARE = 1.5                              # metres
SHAPES = ("cone", "linha", "esfera", "cubo", "cilindro")
CASTING = {"acao": "ação", "bonus": "ação bônus", "reacao": "reação", "longa": "mais longa"}


# ------------------------------------------------------------ the sheet
def _int(value, default=0, low=None, high=None):
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        number = default
    if low is not None:
        number = max(low, number)
    if high is not None:
        number = min(high, number)
    return number


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def _text(value, limit=200):
    return str(value).strip()[:limit] if isinstance(value, (str, int, float)) else ""


def _weight(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return round(min(max(number, 0.0), 9999.0), 3) if math.isfinite(number) else 0.0


def own_key(name):
    """The key of a race / class the GM made (its definition travels in the
    sheet, in ``proprias``)."""
    return "x_" + re.sub(r"[^a-z0-9]+", "_", plain(name)).strip("_")[:40]


def _keys(value, allowed):
    found = []
    for key in _list(value):
        if isinstance(key, str) and key in allowed and key not in found:
            found.append(key)
    return found


def race_def(source):
    source = _dict(source)
    bonus = {key: _int(value, 0, -5, 5) for key, value in _dict(source.get("bonus")).items() if key in ABILITIES}
    speed = _weight(source.get("deslocamento", 9))
    return {"nome": _text(source.get("nome"), 60) or "Raça", "bonus": {k: bonus[k] for k in ABILITIES if bonus.get(k)},
            "escolhe": _int(source.get("escolhe"), 0, 0, 3), "deslocamento": min(60.0, speed) or 9.0,
            "pv_por_nivel": _int(source.get("pv_por_nivel"), 0, 0, 5), "pequeno": bool(source.get("pequeno")),
            "armas": _keys(source.get("armas"), {*equipment.WEAPONS, "simples", "marcial"}),
            "tracos": _text(source.get("tracos"), 8000)}


def class_def(source):
    source = _dict(source)
    levels = _dict(source.get("niveis"))
    magic = source.get("conjura")
    return {"nome": _text(source.get("nome"), 60) or "Classe",
            "dado": source["dado"] if source.get("dado") in (6, 8, 10, 12) else 8,
            "saves": (_keys(source.get("saves"), ABILITIES) + ["for", "con"])[:2] if _keys(source.get("saves"), ABILITIES)
            else ["for", "con"], "n_pericias": _int(source.get("n_pericias"), 2, 0, 18),
            "pericias": _keys(source.get("pericias"), SKILLS), "subclasse": _text(source.get("subclasse"), 60),
            "conjura": magic if magic in ("completa", "meia", "pacto") else "",
            "atributo": source.get("atributo") if isinstance(source.get("atributo"), str)
            and source["atributo"] in ABILITIES else "int", "prepara": _int(source.get("prepara"), 0, 0, 2),
            "ritual": bool(source.get("ritual")),
            "armas": _keys(source.get("armas"), {*equipment.WEAPONS, "simples", "marcial"}),
            "armaduras": _keys(source.get("armaduras"), equipment.ARMOR_LABELS),
            "niveis": {str(n): _text(levels.get(str(n)), 500) for n in range(1, MAX_LEVEL + 1) if _text(levels.get(str(n)), 500)}}


def _own(data):
    own = _dict(data.get("proprias"))
    return {"racas": {key: race_def(value) for key, value in sorted(_dict(own.get("racas")).items())
                      if isinstance(key, str) and key.startswith("x_") and isinstance(value, dict)},
            "classes": {key: class_def(value) for key, value in sorted(_dict(own.get("classes")).items())
                        if isinstance(key, str) and key.startswith("x_") and isinstance(value, dict)}}


def race_of(sheet):
    return RACES.get(sheet["raca"]) or sheet["proprias"]["racas"][sheet["raca"]]


def class_of(sheet, key):
    return CLASSES.get(key) or sheet["proprias"]["classes"][key]


def class_name(sheet, key):
    return class_of(sheet, key)["nome"]


def prepares(sheet, key):
    """Level divisor of a class that prepares its spells (0: it knows them)."""
    return PREPARING.get(key, 0) if key in CLASSES else class_of(sheet, key)["prepara"] if key else 0


def does_rituals(sheet, key):
    return key in RITUALS if key in CLASSES else bool(key and class_of(sheet, key)["ritual"])


def is_small(sheet):
    return sheet["raca"] in equipment.SMALL_RACES or bool(race_of(sheet).get("pequeno"))


def _formula(value):
    return _text(value, 40) if isinstance(value, str) else ""


def reach_fields(source):
    """How far and what shape an attack / action / spell reaches (metres;
    0 = not checked) and the condition it leaves."""
    shape = source.get("forma")
    return {"forma": shape if isinstance(shape, str) and shape in SHAPES else "",
            "tamanho": min(60.0, _weight(source.get("tamanho"))), "alcance_m": min(300.0, _weight(source.get("alcance_m"))),
            "alcance_longo": min(300.0, _weight(source.get("alcance_longo"))),
            "condicao": _text(source.get("condicao"), 24).upper(), "rodadas": _int(source.get("rodadas"), 0, 0, 99),
            "repete": bool(source.get("repete"))}


def _item(source):
    tipo = source.get("tipo") if source.get("tipo") in ("arma", "armadura", "escudo") else "item"
    modelo = source.get("modelo")
    made = {"nome": _text(source.get("nome"), 60), "tipo": tipo, "qtd": _int(source.get("qtd"), 1, 0, 99999),
            "peso": _weight(source.get("peso")), "equipado": bool(source.get("equipado")),
            "requer_sintonia": bool(source.get("requer_sintonia")), "sintonizado": bool(source.get("sintonizado")),
            "bonus": _int(source.get("bonus"), 0, -10, 10), "bonus_ca": _int(source.get("bonus_ca"), 0, -10, 10),
            "bonus_saves": _int(source.get("bonus_saves"), 0, -10, 10),
            "modelo": modelo if isinstance(modelo, str) and (modelo in equipment.WEAPONS or modelo in equipment.ARMOR)
            else "", "descricao": _text(source.get("descricao"), 8000)}
    made["sintonizado"] = made["sintonizado"] and made["requer_sintonia"]
    if tipo == "arma":
        have = [key for key in _list(source.get("propriedades")) if isinstance(key, str)]
        made.update(categoria="marcial" if source.get("categoria") == "marcial" else "simples",
                    dano=_formula(source.get("dano")), tipo_dano=_text(source.get("tipo_dano"), 20),
                    versatil=_formula(source.get("versatil")), alcance=_text(source.get("alcance"), 20),
                    propriedades=[key for key in equipment.PROPERTIES if key in have],
                    proficiente=source.get("proficiente") if isinstance(source.get("proficiente"), bool) else None)
    elif tipo in ("armadura", "escudo"):
        categoria = source.get("categoria")
        made.update(categoria="escudo" if tipo == "escudo" else categoria
                    if categoria in ("leve", "media", "pesada") else "leve",
                    ca=_int(source.get("ca"), 2 if tipo == "escudo" else 11, 0, 40),
                    for_min=_int(source.get("for_min"), 0, 0, 30), furtividade_desv=bool(source.get("furtividade_desv")))
    return made


def _class_key(value):
    return value if isinstance(value, str) and (value in CLASSES or re.fullmatch(r"x_[a-z0-9_]{1,40}", value)) else ""


def _spell(source):
    def choice(value, options):
        return value if isinstance(value, str) and value in options else ""
    return {"nome": _text(source.get("nome"), 60), "circulo": _int(source.get("circulo"), 0, 0, 9),
            "classe": _class_key(source.get("classe")), "atributo": choice(source.get("atributo"), ABILITIES),
            "preparada": bool(source.get("preparada")), "sempre": bool(source.get("sempre")),
            "concentracao": bool(source.get("concentracao")), "ritual": bool(source.get("ritual")),
            "ataque": bool(source.get("ataque")), "save": choice(source.get("save"), ABILITIES),
            "meio": bool(source.get("meio")), "cura": bool(source.get("cura")),
            "dano": _formula(source.get("dano")), "tipo_dano": _text(source.get("tipo_dano"), 20),
            "por_circulo": _formula(source.get("por_circulo")).lstrip("+ "), "escala": bool(source.get("escala", True)),
            "escola": _text(source.get("escola"), 30), "tempo": _text(source.get("tempo"), 60),
            "alcance": _text(source.get("alcance"), 60), "componentes": _text(source.get("componentes"), 200),
            "duracao": _text(source.get("duracao"), 60), "descricao": _text(source.get("descricao"), 8000),
            "acao": choice(source.get("acao"), CASTING) or "acao", "raios": _int(source.get("raios"), 0, 0, 20),
            "raios_circulo": _int(source.get("raios_circulo"), 0, 0, 5), **reach_fields(source)}


def _feature(source):
    most = _int(source.get("max"), 1, 1, 999)
    rest = source.get("descanso")
    return {"nome": _text(source.get("nome"), 60), "max": most, "usados": _int(source.get("usados"), 0, 0, most),
            "descanso": rest if isinstance(rest, str) and rest in RECOVERY else "longo",
            "descricao": _text(source.get("descricao"), 4000)}


_ENTRY = {"inventario": _item, "magias": _spell, "recursos": _feature}


def make_entry(field, source):
    """A clean entry (without id) of one of the lists; ValueError if unusable."""
    if field not in _ENTRY:
        raise ValueError("Essa lista não existe na ficha.")
    made = _ENTRY[field](_dict(source))
    if not made["nome"]:
        raise ValueError("Escreva um nome.")
    return made


def _entries(data, field):
    result, seen = [], set()
    for source in _list(data.get(field)):
        if len(result) >= MAX_ENTRIES:
            break
        try:
            made = make_entry(field, source)
        except ValueError:
            continue
        number = _int(_dict(source).get("id"), 0, 0)
        if number >= 10 ** 9 or number in seen:
            number = 0
        seen.add(number)
        result.append({"id": number, **made})
    following = max(seen, default=0)
    for known in result:
        if not known["id"]:
            following += 1
            known["id"] = following
    return result


def normalize(data):
    """Any stored/typed data as a complete, valid sheet."""
    data = _dict(data)
    atributos = _dict(data.get("atributos"))
    own = _own(data)
    classes, total = [], 0
    for item in _list(data.get("classes")):
        item = _dict(item)
        key = item.get("classe")
        if not isinstance(key, str) or (key not in CLASSES and key not in own["classes"]) or total >= MAX_LEVEL \
                or any(known["classe"] == key for known in classes):
            continue
        nivel = _int(item.get("nivel"), 1, 1, MAX_LEVEL - total)
        total += nivel
        classes.append({"classe": key, "nivel": nivel, "subclasse": _text(item.get("subclasse"), 60)})
    if not classes:
        classes = [{"classe": "guerreiro", "nivel": 1, "subclasse": ""}]
    raca = data.get("raca")
    pericias = {key: _int(value, 0, 0, 2) for key, value in _dict(data.get("pericias")).items() if key in SKILLS}
    ataques = []
    for item in _list(data.get("ataques"))[:40]:
        item = _dict(item)
        nome, dano = _text(item.get("nome"), 60), _text(item.get("dano"), 40)
        if not nome:
            continue
        ataques.append({"nome": nome, "atributo": item["atributo"] if isinstance(item.get("atributo"), str)
                        and item["atributo"] in ABILITIES else "for",
                        "proficiente": bool(item.get("proficiente", True)), "bonus": _int(item.get("bonus"), 0, -20, 20),
                        "dano": dano, "tipo": _text(item.get("tipo"), 20)})
    morte = _dict(data.get("testes_morte"))
    sheet = {
        "raca": raca if isinstance(raca, str) and (raca in RACES or raca in own["racas"]) else "humano",
        "classes": classes,
        "xp": _int(data.get("xp"), 0, 0, 9_999_999),
        "atributos": {key: _int(atributos.get(key), 10, 1, 30) for key in ABILITIES},
        "pericias": {key: value for key, value in sorted(pericias.items()) if value},
        "pv_max": _int(data.get("pv_max"), 0, 0, 9999),                # 0: the average of the class(es)
        "pv_temp": _int(data.get("pv_temp"), 0, 0, 9999),
        "ca": _int(data.get("ca"), 0, 0, 60),                          # 0: 10 + DES
        "deslocamento": min(99.0, _weight(data.get("deslocamento"))),  # 0: the race's
        "dados_vida_usados": {}, "espacos_usados": [], "pacto_usado": _int(data.get("pacto_usado"), 0, 0, 4),
        "inspiracao": bool(data.get("inspiracao")),
        "testes_morte": {"sucessos": _int(morte.get("sucessos"), 0, 0, 3), "falhas": _int(morte.get("falhas"), 0, 0, 3)},
        "ataques": ataques, "exaustao": _int(data.get("exaustao"), 0, 0, 6),
    }
    used = {item["classe"] for item in classes}
    sheet["proprias"] = {"racas": {k: v for k, v in own["racas"].items() if k == sheet["raca"]},
                         "classes": {k: v for k, v in own["classes"].items() if k in used}}
    for field in TEXT_FIELDS:
        sheet[field] = _text(data.get(field), 8000)
    for field in LISTS:
        sheet[field] = _entries(data, field)
    attuned = 0
    for known in sheet["inventario"]:
        if known["sintonizado"]:
            attuned += 1
            known["sintonizado"] = attuned <= MAX_ATTUNED
    purse = _dict(data.get("moedas"))
    sheet["moedas"] = {key: _int(purse.get(key), 0, 0, 9_999_999) for key in COINS}
    concentration = data.get("concentracao")
    sheet["concentracao"] = concentration if any(known["nome"] == concentration for known in sheet["magias"]) else ""
    have = hit_dice(sheet)
    used = _dict(data.get("dados_vida_usados"))
    sheet["dados_vida_usados"] = {die: _int(used.get(die), 0, 0, count) for die, count in have.items()
                                  if _int(used.get(die), 0, 0, count)}
    slots = spell_slots(sheet)
    spent = _list(data.get("espacos_usados"))
    sheet["espacos_usados"] = [_int(spent[i] if i < len(spent) else 0, 0, 0, count) for i, count in enumerate(slots)]
    pact = pact_magic(sheet)
    sheet["pacto_usado"] = min(sheet["pacto_usado"], pact["espacos"] if pact else 0)
    current = data.get("pv_atual")
    maximum = max_hp(sheet)
    sheet["pv_atual"] = maximum if current is None else _int(current, maximum, 0, maximum)
    if not sheet["pv_atual"]:
        sheet["concentracao"] = ""
    return sheet


# ------------------------------------------------------------ numbers
def modifier(score):
    return (int(score) - 10) // 2


def proficiency(level):
    return 2 + (int(level) - 1) // 4


def level_for_xp(xp):
    return sum(1 for needed in XP_LEVELS if int(xp) >= needed)


def total_level(sheet):
    return sum(item["nivel"] for item in sheet["classes"])


def hit_dice(sheet):
    dice = {}
    for item in sheet["classes"]:
        die = str(class_of(sheet, item["classe"])["dado"])
        dice[die] = dice.get(die, 0) + item["nivel"]
    return dice


def max_hp(sheet):
    """The hand-set maximum, or the first level's full die and the average
    of every other one, plus CON per level (1 per level at the least).
    Halved from the 4th level of exhaustion on."""
    total = _full_hp(sheet)
    return max(1, total // 2) if sheet.get("exaustao", 0) >= 4 else total


def _full_hp(sheet):
    if sheet["pv_max"]:
        return sheet["pv_max"]
    con = modifier(sheet["atributos"]["con"])
    total, first = 0, True
    for item in sheet["classes"]:
        die = class_of(sheet, item["classe"])["dado"]
        for _ in range(item["nivel"]):
            total += max(1, (die if first else die // 2 + 1) + con)
            first = False
    return total + race_of(sheet).get("pv_por_nivel", 0) * total_level(sheet)


def spell_slots(sheet):
    full = [item["nivel"] for item in sheet["classes"] if class_of(sheet, item["classe"])["conjura"] == "completa"]
    half = [item["nivel"] for item in sheet["classes"] if class_of(sheet, item["classe"])["conjura"] == "meia"]
    if len(full) + len(half) == 1:                       # (one caster class: its own table)
        level = full[0] if full else (math.ceil(half[0] / 2) if half[0] >= 2 else 0)
    else:
        level = sum(full) + sum(value // 2 for value in half)
    return list(SLOTS[level - 1]) if level else []


def pact_magic(sheet):
    level = next((item["nivel"] for item in sheet["classes"] if class_of(sheet, item["classe"])["conjura"] == "pacto"), 0)
    if not level:
        return None
    return {"espacos": 1 if level < 2 else 2 if level < 11 else 3 if level < 17 else 4,
            "circulo": min(5, math.ceil(level / 2))}


# ------------------------------------------------------------ what is worn
def works(item):
    """Worn, and attuned if it must be."""
    return item["equipado"] and item["qtd"] > 0 and (item["sintonizado"] or not item["requer_sintonia"])


def _worn(sheet, tipo):
    return next((item for item in sheet["inventario"] if item["tipo"] == tipo and item["equipado"] and item["qtd"]),
                None)


def _magic(item):
    return item["bonus"] if works(item) else 0


def _granted(sheet, first, other, field):
    """What the classes are proficient with (the first one gives it all)."""
    have = set()
    for index, item in enumerate(sheet["classes"]):
        have.update((other if index else first).get(item["classe"], ()) if item["classe"] in CLASSES
                    else class_of(sheet, item["classe"])[field])
    return have


def armor_class(sheet):
    mods = {key: modifier(value) for key, value in sheet["atributos"].items()}
    armor, shield = _worn(sheet, "armadura"), _worn(sheet, "escudo")
    if sheet["ca"]:
        return sheet["ca"]
    if armor:
        dex = {"leve": mods["des"], "media": min(2, mods["des"]), "pesada": 0}[armor["categoria"]]
        total = armor["ca"] + dex + _magic(armor)
    else:
        total = 10 + mods["des"]
        for item in sheet["classes"]:              # (Defesa sem Armadura: the first class that has it)
            if item["classe"] == "barbaro":
                total += max(0, mods["con"])
                break
            if item["classe"] == "monge":
                total += max(0, mods["sab"]) if not shield else 0
                break
    if shield:
        total += shield["ca"] + _magic(shield)
    return max(0, total + sum(item["bonus_ca"] for item in sheet["inventario"] if works(item)))


def carried(sheet):
    weight = sum(item["peso"] * item["qtd"] for item in sheet["inventario"])
    return round(weight + sum(sheet["moedas"].values()) / COINS_PER_KG, 2)


def _warnings(sheet):
    armor, shield = _worn(sheet, "armadura"), _worn(sheet, "escudo")
    have = _granted(sheet, equipment.CLASS_ARMOR, equipment.MULTI_ARMOR, "armaduras")
    warnings = [f"Sem proficiência com {item['nome']}: desvantagem em FOR e DES e não conjura."
                for item in (armor, shield) if item and item["categoria"] not in have]
    if _slowed(sheet):
        warnings.append(f"{armor['nome']} pede FOR {armor['for_min']}: deslocamento −3 m.")
    if carried(sheet) > sheet["atributos"]["for"] * KG_PER_FOR:
        warnings.append("Passou da capacidade de carga.")
    return warnings


def _speed(sheet):
    speed = float(sheet["deslocamento"] or max(0, race_of(sheet)["deslocamento"] - (3 if _slowed(sheet) else 0)))
    return 0.0 if sheet["exaustao"] >= 5 else speed / 2 if sheet["exaustao"] >= 2 else speed


def _slowed(sheet):
    armor = _worn(sheet, "armadura")
    return bool(armor and sheet["raca"] != "anao" and sheet["atributos"]["for"] < armor["for_min"])


def _range(text):
    """'6/18 m' in squares (normal, long), or None."""
    match = re.match(r"\s*(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)", text)
    if not match:
        return None
    return tuple(max(1, int(float(part.replace(",", ".")) / SQUARE + 1e-9)) for part in match.groups())


def attacks(sheet):
    """Every attack of the sheet: the typed ones and the weapons in hand."""
    d_mods = {key: modifier(value) for key, value in sheet["atributos"].items()}
    bonus = proficiency(total_level(sheet))
    result = [{"nome": item["nome"], "total": d_mods[item["atributo"]] + (bonus if item["proficiente"] else 0)
               + item["bonus"], "dano": item["dano"], "tipo": item["tipo"], "desvantagem": False, "alcance": 0,
               "distancia": None, "municao": "", "leve": False}
              for item in sheet["ataques"]]
    have = _granted(sheet, equipment.CLASS_WEAPONS, equipment.MULTI_WEAPONS, "armas")
    have.update(equipment.RACE_WEAPONS.get(sheet["raca"], race_of(sheet).get("armas", ())))
    for item in sheet["inventario"]:
        if item["tipo"] != "arma" or not item["equipado"] or not item["qtd"]:
            continue
        ability = "des" if "distancia" in item["propriedades"] else "for"
        if "acuidade" in item["propriedades"]:
            ability = "des" if d_mods["des"] > d_mods["for"] else "for"
        known = item["proficiente"]
        if known is None:
            known = item["categoria"] in have or item["modelo"] in have
        magic = _magic(item)
        suffix = f"+{ability.upper()}" + (f"{magic:+d}" if magic else "")
        base = {"total": d_mods[ability] + (bonus if known else 0) + magic, "tipo": item["tipo_dano"],
                "desvantagem": "pesada" in item["propriedades"] and is_small(sheet),
                "alcance": 0 if "distancia" in item["propriedades"] else 2 if "alcance" in item["propriedades"] else 1,
                "distancia": _range(item["alcance"]), "leve": "leve" in item["propriedades"],
                "municao": item["modelo"] if "municao" in item["propriedades"] else ""}
        result.append({"nome": item["nome"], "dano": item["dano"] + suffix if item["dano"] else "", **base})
        if item["versatil"]:
            result.append({"nome": f"{item['nome']} (duas mãos)", "dano": item["versatil"] + suffix, **base})
    return result


def derived(sheet):
    level = total_level(sheet)
    bonus = proficiency(level)
    mods = {key: modifier(value) for key, value in sheet["atributos"].items()}
    saves_prof = {key: key in class_of(sheet, sheet["classes"][0]["classe"])["saves"] for key in ABILITIES}
    skills = {key: mods[ability] + bonus * sheet["pericias"].get(key, 0) for key, (_label, ability) in SKILLS.items()}
    casting = []
    for item in sheet["classes"]:
        info = class_of(sheet, item["classe"])
        if info["conjura"]:
            casting.append({"classe": item["classe"], "atributo": info["atributo"],
                            "cd": 8 + bonus + mods[info["atributo"]], "ataque": bonus + mods[info["atributo"]]})
    extra = sum(item["bonus_saves"] for item in sheet["inventario"] if works(item))
    return {
        "nivel": level, "proficiencia": bonus, "mods": mods, "saves_prof": saves_prof,
        "saves": {key: mods[key] + (bonus if saves_prof[key] else 0) + extra for key in ABILITIES},
        "pericias": skills, "percepcao_passiva": 10 + skills["percepcao"], "iniciativa": mods["des"],
        "ca": armor_class(sheet), "pv_max": max_hp(sheet),
        "deslocamento": _speed(sheet),
        "dados_vida": hit_dice(sheet), "espacos": spell_slots(sheet), "pacto": pact_magic(sheet),
        "conjuracao": casting, "estado": state(sheet), "carga": carried(sheet),
        "carga_max": sheet["atributos"]["for"] * KG_PER_FOR, "avisos": _warnings(sheet), "preparo": preparation(sheet),
    }


def state(sheet):
    if sheet["testes_morte"]["falhas"] >= 3 or sheet.get("exaustao", 0) >= 6:
        return "MORTO"
    if sheet["pv_atual"] > 0:
        return "OK" if sheet["pv_atual"] >= max_hp(sheet) else "FERIDO"
    return "ESTÁVEL" if sheet["testes_morte"]["sucessos"] >= 3 else "INCONSCIENTE"


def title(sheet):
    classes = " / ".join(f"{class_name(sheet, item['classe'])} {item['nivel']}" for item in sheet["classes"])
    return f"{race_of(sheet)['nome']} · {classes}"


# ------------------------------------------------------------ rolls
def roll_d20(bonus, mode="normal", rng=None):
    if mode not in ROLL_MODES:
        raise ValueError("A rolagem é normal, vantagem ou desvantagem.")
    rng = rng or random
    rolls = [rng.randint(1, 20) for _ in range(1 if mode == "normal" else 2)]
    natural = min(rolls) if mode == "desvantagem" else max(rolls)
    return {"rolagens": rolls, "natural": natural, "bonus": int(bonus), "total": natural + int(bonus),
            "critico": natural == 20, "falha": natural == 1, "modo": mode}


_TERM = re.compile(r"([+-]?)(?:(\d*)d(\d+)|(\d+)|(for|des|con|int|sab|car|prof|mod))")


def roll_damage(expr, mods, critical=False, rng=None):
    """'1d8+FOR': a critical rolls every die twice; the total is never negative."""
    rng = rng or random
    text = re.sub(r"\s+", "", str(expr or "")).lower()
    if not text or len(text) > 80:
        raise ValueError("Escreva o dano como 1d8+FOR ou 2d6+3.")
    terms, position = [], 0
    while position < len(text):                  # (the whole formula is checked before any die)
        match = _TERM.match(text, position)
        if not match or (position and not match.group(1)):
            raise ValueError("Escreva o dano como 1d8+FOR ou 2d6+3.")
        if match.group(3) and not (1 <= _int(match.group(2) or 1) <= 60 and 2 <= _int(match.group(3)) <= 100):
            raise ValueError("Essa rolagem não existe (até 60 dados, de d2 a d100).")
        position = match.end()
        terms.append(match)
    total, parts = 0, []
    for match in terms:
        sign = -1 if match.group(1) == "-" else 1
        if match.group(3):
            count, faces = _int(match.group(2) or 1), _int(match.group(3))
            rolls = [rng.randint(1, faces) for _ in range(count * (2 if critical else 1))]
            total += sign * sum(rolls)
            parts.append(f"{'-' if sign < 0 else ''}{len(rolls)}d{faces}{rolls}")
        else:
            value = _int(match.group(4), 0, 0, 9999) if match.group(4) else _int(mods.get(match.group(5)))
            total += sign * value
            parts.append(f"{sign * value:+d}")
    return {"total": max(0, total), "partes": parts, "critico": bool(critical)}


def _d20_text(label, roll):
    dice = f"{roll['natural']}" if len(roll["rolagens"]) == 1 else f"{roll['natural']} de {roll['rolagens']}"
    mark = " — CRÍTICO!" if roll["critico"] else " — FALHA (1 natural)" if roll["falha"] else ""
    mode = f" ({roll['modo']})" if roll["modo"] != "normal" else ""
    return f"{label}{mode}: d20 {dice} {roll['bonus']:+d} = {roll['total']}{mark}"


def with_disadvantage(mode):
    """The same roll with one more disadvantage (it cancels an advantage)."""
    return "normal" if mode == "vantagem" else "desvantagem" if mode in ROLL_MODES else mode


def roll(sheet, kind, key="", mode="normal", rng=None, minus=False):
    """A roll of the sheet, with its ``texto``. kinds: atributo, save,
    pericia, iniciativa, ataque, dado. (``death_save`` changes the sheet.)
    ``minus``: something else gives disadvantage (it counts once)."""
    d = derived(sheet)
    mods = {**d["mods"], "prof": d["proficiencia"]}
    minus = minus or sheet["exaustao"] >= (3 if kind in ("ataque", "save") else 1)
    if kind == "dado":
        result = roll_damage(key, mods, rng=rng)
        return {**result, "texto": f"{key}: {' '.join(result['partes'])} = {result['total']}"}
    if kind == "ataque":
        attack = next((item for item in attacks(sheet) if plain(item["nome"]) == plain(key)), None)
        if attack is None:
            raise ValueError("Esse ataque não está na ficha.")
        result = roll_d20(attack["total"], with_disadvantage(mode) if minus or attack["desvantagem"] else mode, rng)
        result["texto"] = _d20_text(attack["nome"], result)
        if attack["dano"]:
            result["dano"] = roll_damage(attack["dano"], mods, result["critico"], rng)
            result["texto"] += f" | dano {result['dano']['total']}" + (f" {attack['tipo']}" if attack["tipo"] else "")
        return result
    if kind == "atributo" and key in ABILITIES:
        bonus, label = d["mods"][key], ABILITIES[key]
    elif kind == "save" and key in ABILITIES:
        bonus, label = d["saves"][key], f"Resistência de {ABILITIES[key]}"
    elif kind == "pericia" and key in SKILLS:
        bonus, label = d["pericias"][key], SKILLS[key][0]
        armor = _worn(sheet, "armadura")
        minus = minus or bool(key == "furtividade" and armor and armor["furtividade_desv"])
    elif kind == "iniciativa":
        bonus, label = d["iniciativa"], "Iniciativa"
    else:
        raise ValueError("Essa rolagem não existe.")
    result = roll_d20(bonus, with_disadvantage(mode) if minus else mode, rng)
    result["texto"] = _d20_text(label, result)
    return result


def plain(text):
    text = unicodedata.normalize("NFD", str(text or "").strip().casefold())
    return "".join(char for char in text if unicodedata.category(char) != "Mn")


def find_roll(sheet, text):
    """What someone typed ("Percepção", "save des", an attack's name, "2d6")
    as (kind, key), or None."""
    wanted = plain(text)
    names = {plain(label): key for key, label in ABILITIES.items()}
    names.update({key: key for key in ABILITIES})
    for attack in attacks(sheet):
        if plain(attack["nome"]) == wanted:
            return "ataque", attack["nome"]
    if wanted in names:
        return "atributo", names[wanted]
    for key, (label, _ability) in SKILLS.items():
        if wanted in (key, plain(label)):
            return "pericia", key
    for prefix in ("save ", "resistencia de ", "resistencia "):
        if wanted.startswith(prefix) and wanted[len(prefix):] in names:
            return "save", names[wanted[len(prefix):]]
    if wanted in ("iniciativa", "init"):
        return "iniciativa", ""
    if wanted in ("morte", "teste de morte"):
        return "morte", ""
    if re.fullmatch(r"[+-]?(\d*d\d+|\d+|for|des|con|int|sab|car|prof)"
                    r"([+-](\d*d\d+|\d+|for|des|con|int|sab|car|prof))*", re.sub(r"\s+", "", wanted)):
        return "dado", re.sub(r"\s+", "", wanted)
    return None


# ------------------------------------------------------------ life
def _amount(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 9999:
        raise ValueError("Escreva um número de 0 a 9999.")
    return value


def damage(sheet, amount, critical=False):
    _hit(sheet, amount, critical)
    if not sheet["pv_atual"]:
        sheet["concentracao"] = ""
    return sheet


def concentration_save(sheet, amount, rng=None):
    """After taking damage: the CON save that keeps the spell (None when
    nothing is being concentrated on)."""
    name, amount = sheet["concentracao"], _amount(amount)
    if not name or not amount:
        return None
    needed = max(10, amount // 2)
    result = roll_d20(derived(sheet)["saves"]["con"], _save_mode(sheet), rng)
    kept = result["total"] >= needed
    if not kept:
        sheet["concentracao"] = ""
    return {**result, "cd": needed, "manteve": kept,
            "texto": f"Concentração em {name} (CD {needed}): {_d20_text('resistência de CON', result)} — "
                     + ("manteve" if kept else "perdeu")}


def _save_mode(sheet):
    return "desvantagem" if sheet["exaustao"] >= 3 else "normal"


def _hit(sheet, amount, critical):
    amount = _amount(amount)
    if not amount or state(sheet) == "MORTO":
        return sheet
    absorbed = min(sheet["pv_temp"], amount)
    sheet["pv_temp"] -= absorbed
    amount -= absorbed
    if not amount:
        return sheet
    if sheet["pv_atual"] == 0:
        failures = 3 if amount >= max_hp(sheet) else 2 if critical else 1
        sheet["testes_morte"] = {"sucessos": 0 if state(sheet) == "ESTÁVEL" else sheet["testes_morte"]["sucessos"],
                                 "falhas": min(3, sheet["testes_morte"]["falhas"] + failures)}
        return sheet
    left = amount - sheet["pv_atual"]
    sheet["pv_atual"] = max(0, sheet["pv_atual"] - amount)
    if sheet["pv_atual"] == 0:
        sheet["testes_morte"] = {"sucessos": 0, "falhas": 3 if left >= max_hp(sheet) else 0}
    return sheet


def heal(sheet, amount):
    amount = _amount(amount)
    if state(sheet) == "MORTO":
        raise ValueError("O personagem está morto: curar não o traz de volta.")
    if amount:
        sheet["pv_atual"] = min(max_hp(sheet), sheet["pv_atual"] + amount)
        sheet["testes_morte"] = {"sucessos": 0, "falhas": 0}
    return sheet


def temporary(sheet, amount):
    """Temporary PV don't add up: the larger amount stays."""
    sheet["pv_temp"] = max(sheet["pv_temp"], _amount(amount))
    return sheet


def death_save(sheet, rng=None):
    if state(sheet) != "INCONSCIENTE":
        raise ValueError("Só quem está inconsciente com 0 PV faz testes contra a morte.")
    natural = roll_d20(0, _save_mode(sheet), rng)["natural"]
    saves = sheet["testes_morte"]
    if natural == 20:
        heal(sheet, 1)
        result = "20 natural: volta com 1 PV"
    elif natural == 1:
        saves["falhas"] = min(3, saves["falhas"] + 2)
        result = "duas falhas"
    else:
        key, result = ("sucessos", "sucesso") if natural >= 10 else ("falhas", "falha")
        saves[key] = min(3, saves[key] + 1)
    now = sheet["testes_morte"]
    return {"natural": natural, "resultado": result, "estado": state(sheet),
            "texto": f"Teste contra a morte: d20 {natural} — {result} ({now['sucessos']} sucesso(s), "
                     f"{now['falhas']} falha(s)) · {state(sheet)}"}


def use_slot(sheet, circle, give_back=False):
    slots = spell_slots(sheet)
    if not isinstance(circle, int) or not 1 <= circle <= len(slots):
        raise ValueError("A ficha não tem espaços desse círculo.")
    used = sheet["espacos_usados"][circle - 1] + (-1 if give_back else 1)
    if not 0 <= used <= slots[circle - 1]:
        raise ValueError("Não há espaço gasto para devolver." if give_back else "Não sobra espaço desse círculo.")
    sheet["espacos_usados"][circle - 1] = used
    return sheet


def short_rest(sheet, dice=None, rng=None):
    """Spend hit dice ({"10": 2}) and recover the warlock's slots."""
    if state(sheet) not in ("OK", "FERIDO"):
        raise ValueError("Só quem tem pelo menos 1 PV descansa.")
    rng = rng or random
    have = hit_dice(sheet)
    dice = {str(die): _amount(count) for die, count in (dice or {}).items()}
    for die, count in dice.items():
        if count > have.get(die, 0) - sheet["dados_vida_usados"].get(die, 0):
            raise ValueError(f"Não sobram {count} dado(s) de vida d{die}.")
    con, healed = modifier(sheet["atributos"]["con"]), 0
    for die, count in dice.items():
        for _ in range(count):
            healed += max(0, rng.randint(1, int(die)) + con)
        if count:
            sheet["dados_vida_usados"][die] = sheet["dados_vida_usados"].get(die, 0) + count
    before = sheet["pv_atual"]
    heal(sheet, healed)
    sheet["pacto_usado"] = 0
    _recover(sheet, ("curto",))
    return {"curado": healed, "texto": f"Descanso curto: +{sheet['pv_atual'] - before} PV "
                                       f"({sheet['pv_atual']}/{max_hp(sheet)})"}


def long_rest(sheet):
    if state(sheet) not in ("OK", "FERIDO"):
        raise ValueError("Só quem tem pelo menos 1 PV descansa.")
    back = max(1, total_level(sheet) // 2)
    for die in sorted(sheet["dados_vida_usados"], key=int, reverse=True):        # (the largest dice first)
        returned = min(back, sheet["dados_vida_usados"][die])
        sheet["dados_vida_usados"][die] -= returned
        back -= returned
    sheet["dados_vida_usados"] = {die: count for die, count in sheet["dados_vida_usados"].items() if count}
    sheet["pv_atual"], sheet["pv_temp"], sheet["pacto_usado"] = max_hp(sheet), 0, 0
    sheet["espacos_usados"] = [0] * len(spell_slots(sheet))
    sheet["testes_morte"] = {"sucessos": 0, "falhas": 0}
    sheet["concentracao"] = ""
    sheet["exaustao"] = max(0, sheet["exaustao"] - 1)
    _recover(sheet, ("curto", "longo"))
    return {"texto": f"Descanso longo: {sheet['pv_atual']}/{max_hp(sheet)} PV, espaços de magia recuperados"}


def _recover(sheet, rests):
    for feature in sheet["recursos"]:
        if feature["descanso"] in rests:
            feature["usados"] = 0


# ------------------------------------------------------------ inventory, features
def entry(sheet, field, entry_id):
    found = next((known for known in sheet[field] if known["id"] == entry_id), None)
    if found is None:
        raise ValueError("Isso não está mais na ficha.")
    return found


def equip(sheet, entry_id, on):
    item = entry(sheet, "inventario", entry_id)
    if on and item["tipo"] in ("armadura", "escudo"):              # (one at a time)
        for other in sheet["inventario"]:
            if other["tipo"] == item["tipo"]:
                other["equipado"] = False
    item["equipado"] = bool(on)
    return sheet


def attune(sheet, entry_id, on):
    item = entry(sheet, "inventario", entry_id)
    if on and not item["requer_sintonia"]:
        raise ValueError("Esse item não precisa de sintonia.")
    if on and not item["sintonizado"] and sum(i["sintonizado"] for i in sheet["inventario"]) >= MAX_ATTUNED:
        raise ValueError(f"Só dá para sintonizar {MAX_ATTUNED} itens.")
    item["sintonizado"] = bool(on)
    return sheet


def quantity(sheet, entry_id, change):
    item = entry(sheet, "inventario", entry_id)
    total = item["qtd"] + _int(change)
    if not 0 <= total <= 99999:
        raise ValueError(f"Não há tantos: {item['qtd']} × {item['nome']}.")
    item["qtd"] = total
    return sheet


def coins(sheet, kind, change):
    if kind not in COINS:
        raise ValueError(f"As moedas são {', '.join(COINS)}.")
    total = sheet["moedas"][kind] + _int(change)
    if not 0 <= total <= 9_999_999:
        raise ValueError(f"Não há tantas moedas: {sheet['moedas'][kind]} {kind}.")
    sheet["moedas"][kind] = total
    return sheet


def use_feature(sheet, entry_id, give_back=False):
    feature = entry(sheet, "recursos", entry_id)
    used = feature["usados"] + (-1 if give_back else 1)
    if not 0 <= used <= feature["max"]:
        raise ValueError(f"{feature['nome']}: " + ("nada gasto para devolver." if give_back else "sem usos."))
    feature["usados"] = used
    return sheet


# ------------------------------------------------------------ spells
def _caster_class(sheet, spell):
    casters = [item["classe"] for item in sheet["classes"] if class_of(sheet, item["classe"])["conjura"]]
    return spell["classe"] if spell["classe"] in casters else (casters[0] if casters else "")


def spell_numbers(sheet, spell):
    ability = spell["atributo"]
    if not ability:
        klass = _caster_class(sheet, spell)
        ability = class_of(sheet, klass)["atributo"] if klass else "car"
    bonus = modifier(sheet["atributos"][ability]) + proficiency(total_level(sheet))
    return {"atributo": ability, "ataque": bonus, "cd": 8 + bonus, "mod": modifier(sheet["atributos"][ability])}


def preparation(sheet):
    """{class: how many spells it prepares and how many are}."""
    result = {}
    for item in sheet["classes"]:
        divisor = prepares(sheet, item["classe"])
        if not divisor or item["nivel"] < divisor:
            continue
        mod = modifier(sheet["atributos"][class_of(sheet, item["classe"])["atributo"]])
        used = sum(1 for spell in sheet["magias"] if spell["circulo"] and spell["preparada"] and not spell["sempre"]
                   and not spell["atributo"] and _caster_class(sheet, spell) == item["classe"])
        result[item["classe"]] = {"max": max(1, mod + item["nivel"] // divisor), "usadas": used}
    return result


def ready(sheet, spell):
    """Cantrips, known spells, always-prepared and prepared ones."""
    return not spell["circulo"] or spell["sempre"] or spell["preparada"] or bool(spell["atributo"]) \
        or not prepares(sheet, _caster_class(sheet, spell))


def prepare(sheet, entry_id, on):
    spell = entry(sheet, "magias", entry_id)
    if on and not spell["preparada"] and spell["circulo"] and not spell["sempre"] and not spell["atributo"]:
        limit = preparation(sheet).get(_caster_class(sheet, spell))
        if limit and limit["usadas"] >= limit["max"]:
            raise ValueError(f"Já há {limit['max']} magias preparadas.")
    spell["preparada"] = bool(on)
    return sheet


def find_spell(sheet, name):
    return next((spell for spell in sheet["magias"] if plain(spell["nome"]) == plain(name)), None)


def _more_dice(formula, times):
    """'1d8+MOD' with its dice multiplied: cantrips growing."""
    return re.sub(r"(\d*)d(\d+)", lambda m: f"{_int(m.group(1) or 1) * times}d{m.group(2)}", formula, flags=re.I)


def _times(formula, times):
    """'1d4+1' per circle, so many circles up: '3d4+3'."""
    return re.sub(r"(\d*)d(\d+)|\d+", lambda m: f"{_int(m.group(1) or 1) * times}d{m.group(2)}" if m.group(2)
                  else str(int(m.group(0)) * times), formula, flags=re.I)


def ray_count(sheet, spell, at):
    """How many rays / missiles a spell has at that circle (0: not that kind)."""
    if not spell["raios"]:
        return 0
    if not spell["circulo"]:
        level = total_level(sheet)
        return spell["raios"] * (1 + (level >= 5) + (level >= 11) + (level >= 17))
    return spell["raios"] + spell["raios_circulo"] * max(0, at - spell["circulo"])


def cast(sheet, name, circle=None, ritual=False, mode="normal", rng=None, close=()):
    """Cast a spell of the list: spends the slot, starts concentration, rolls.
    ``circle``: the slot to spend, "pacto", or None (the lowest one left).
    ``mode``: the attack's, or one per ray (they go around). ``close``: the
    same, where a hit is a critical (paralysed or unconscious, right there).
    Nothing changes when it can't be cast."""
    spell = find_spell(sheet, name)
    if spell is None:
        raise ValueError("Essa magia não está na ficha.")
    if state(sheet) not in ("OK", "FERIDO"):
        raise ValueError("Quem está com 0 PV não conjura.")
    klass = _caster_class(sheet, spell)
    if ritual:
        if not spell["ritual"] or not does_rituals(sheet, klass):
            raise ValueError("Essa magia não pode ser conjurada como ritual por este personagem.")
        if klass != "mago" and not ready(sheet, spell):          # (the wizard's comes from the book)
            raise ValueError(f"{spell['nome']} não está preparada.")
    elif not ready(sheet, spell):
        raise ValueError(f"{spell['nome']} não está preparada.")
    slot, at = None, spell["circulo"]
    if spell["circulo"] and not ritual:
        slot, at = _pick_slot(sheet, spell["circulo"], circle, klass)
    elif circle is not None and circle != spell["circulo"]:
        raise ValueError("Truques e rituais não gastam espaço.")
    numbers = spell_numbers(sheet, spell)
    mods = {**{key: modifier(value) for key, value in sheet["atributos"].items()},
            "prof": proficiency(total_level(sheet)), "mod": numbers["mod"]}
    label = spell["nome"] + (" (ritual)" if ritual else f" ({at}º círculo)" if at else "")
    result = {"magia": spell["nome"], "circulo": at, "critico": False}
    parts = []
    modes = list(mode) if isinstance(mode, (list, tuple)) else [mode]
    close = list(close) or [False]
    rays = ray_count(sheet, spell, at)
    if spell["ataque"] and not rays:
        result.update(roll_d20(numbers["ataque"], modes[0], rng))
        parts.append(_d20_text("ataque", result))
    if spell["save"]:
        parts.append(f"resistência de {ABILITIES[spell['save']]} CD {numbers['cd']}"
                     + (" (metade se passar)" if spell["meio"] else ""))
    formula = spell["dano"]
    if formula:
        level = total_level(sheet)
        if not spell["circulo"] and spell["escala"]:
            formula = _more_dice(formula, 1 + (level >= 5) + (level >= 11) + (level >= 17))
        if spell["por_circulo"] and at > spell["circulo"]:
            formula += f"+{_times(spell['por_circulo'], at - spell['circulo'])}"
    if rays:
        result["raios"] = []
        for number in range(rays):
            ray = roll_d20(numbers["ataque"], modes[number % len(modes)], rng) if spell["ataque"] else {"critico": False}
            ray["dano_critico"] = ray["critico"] or close[number % len(close)]
            ray["dano"] = roll_damage(formula, mods, ray["dano_critico"], rng) if formula else {"total": 0}
            result["raios"].append(ray)
        parts.append(f"{rays} raios: " + ", ".join(
            (f"{ray['total']}{' CRÍTICO' if ray['critico'] else ''} → " if spell["ataque"] else "")
            + str(ray["dano"]["total"]) for ray in result["raios"])
            + (f" {spell['tipo_dano']}" if spell["tipo_dano"] else ""))
    elif formula:
        result["dano"] = roll_damage(formula, mods, result["critico"] or close[0], rng)
        kind = "cura" if spell["cura"] else "dano"
        parts.append(f"{kind} {result['dano']['total']}" + (f" {spell['tipo_dano']}" if spell["tipo_dano"] else ""))
    if slot == "pacto":
        sheet["pacto_usado"] += 1
    elif slot:
        sheet["espacos_usados"][slot - 1] += 1
    if spell["concentracao"]:
        before = sheet["concentracao"]
        sheet["concentracao"] = spell["nome"]
        parts.append("concentração" + (f" (larga {before})" if before and before != spell["nome"] else ""))
    result["texto"] = label + (": " + " | ".join(parts) if parts else "")
    result["dano_critico"] = result["critico"] or close[0]
    return result


def _pick_slot(sheet, minimum, wanted, klass):
    """(what to spend, the circle it is cast at)."""
    slots, pact = spell_slots(sheet), pact_magic(sheet)
    left = [total - sheet["espacos_usados"][i] for i, total in enumerate(slots)]
    pact_left = pact["espacos"] - sheet["pacto_usado"] if pact and pact["circulo"] >= minimum else 0
    if wanted == "pacto":
        if not pact_left:
            raise ValueError("Não sobra espaço de pacto para essa magia.")
        return "pacto", pact["circulo"]
    if wanted is None:
        normal = next((i + 1 for i, count in enumerate(left) if count > 0 and i + 1 >= minimum), None)
        if pact_left and (klass == "bruxo" or normal is None):
            return "pacto", pact["circulo"]
        if normal is None:
            raise ValueError("Não sobra espaço para essa magia.")
        return normal, normal
    if isinstance(wanted, bool) or not isinstance(wanted, int) or not 1 <= wanted <= len(left):
        if pact_left and wanted == pact["circulo"]:
            return "pacto", wanted
        raise ValueError("A ficha não tem espaços desse círculo.")
    if wanted < minimum:
        raise ValueError(f"Essa magia é do {minimum}º círculo.")
    if left[wanted - 1] > 0:
        return wanted, wanted
    if pact_left and wanted == pact["circulo"]:
        return "pacto", wanted
    raise ValueError("Não sobra espaço desse círculo.")


# ------------------------------------------------------------ creation
def with_race(scores, race, chosen=()):
    """Ability scores plus the race's bonuses (the half-elf chooses two more)."""
    item = race if isinstance(race, dict) else RACES.get(race)
    if item is None:
        raise ValueError("Essa raça não existe.")
    result = {key: _int(scores.get(key), 10, 1, 30) + item["bonus"].get(key, 0) for key in ABILITIES}
    count = item.get("escolhe", 0)
    if count:
        chosen = list(chosen)
        if len(chosen) != count or len(set(chosen)) != count or any(
                key not in ABILITIES or key in item["bonus"] for key in chosen):
            raise ValueError(f"Escolha {count} atributos diferentes (menos {', '.join(item['bonus']).upper()}).")
        for key in chosen:
            result[key] += 1
    return {key: min(20, value) for key, value in result.items()}


def level_up(sheet, key, roll_hp=False, rng=None):
    """One more level of a class (a new one: multiclass). What was gained."""
    from . import features
    if key not in CLASSES and key not in sheet["proprias"]["classes"]:
        raise ValueError("Essa classe não existe.")
    if total_level(sheet) >= MAX_LEVEL:
        raise ValueError("O personagem já está no nível 20.")
    before, full = max_hp(sheet), _full_hp(sheet)
    item = next((known for known in sheet["classes"] if known["classe"] == key), None)
    if item is None:
        item = {"classe": key, "nivel": 0, "subclasse": ""}
        sheet["classes"].append(item)
    item["nivel"] += 1
    info = class_of(sheet, key)
    con, race = modifier(sheet["atributos"]["con"]), race_of(sheet).get("pv_por_nivel", 0)
    if roll_hp:
        rolled = (rng or random).randint(1, info["dado"])
        sheet["pv_max"] = min(9999, full + max(1, rolled + con) + race)
    elif sheet["pv_max"]:
        sheet["pv_max"] = min(9999, full + max(1, info["dado"] // 2 + 1 + con) + race)
    gained = features.gained(key, item["nivel"]) if key in CLASSES else [
        part.strip() for part in info["niveis"].get(str(item["nivel"]), "").split(";") if part.strip()]
    if gained:
        line = f"{info['nome']} {item['nivel']}: {', '.join(gained)}"
        sheet["caracteristicas"] = (sheet["caracteristicas"] + "\n" + line).strip()[:8000]
    extra = max_hp(sheet) - before
    sheet["pv_atual"] = min(max_hp(sheet), sheet["pv_atual"] + max(0, extra)) if state(sheet) != "MORTO" else 0
    return {"texto": f"{info['nome']} {item['nivel']}: +{extra} PV" + (f" · {', '.join(gained)}" if gained else "")}


def point_cost(scores):
    if any(value not in POINT_COST for value in scores.values()):
        raise ValueError("Na compra de pontos cada atributo vai de 8 a 15.")
    return sum(POINT_COST[value] for value in scores.values())


def roll_scores(rng=None):
    """4d6, drop the lowest, six times."""
    rng = rng or random
    return [sum(sorted(rng.randint(1, 6) for _ in range(4))[1:]) for _ in range(6)]

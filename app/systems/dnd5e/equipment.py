"""Weapons, armour and who is proficient with them (SRD 5.1 values, Portuguese
terms; 1 lb = 0.5 kg, 5 ft = 1.5 m). Pure data."""
from __future__ import annotations

PROPERTIES = {"acuidade": "acuidade", "leve": "leve", "pesada": "pesada", "duas_maos": "duas mãos", "versatil": "versátil",
              "alcance": "alcance", "arremesso": "arremesso", "municao": "munição", "recarga": "recarga",
              "distancia": "à distância", "especial": "especial"}


def _weapon(nome, categoria, dano, tipo_dano, peso, propriedades="", versatil="", alcance=""):
    return {"nome": nome, "tipo": "arma", "categoria": categoria, "dano": dano, "tipo_dano": tipo_dano, "peso": peso,
            "propriedades": propriedades.split(), "versatil": versatil, "alcance": alcance}


_S, _M = "simples", "marcial"
WEAPONS = {
    # simple melee
    "clava": _weapon("Clava", _S, "1d4", "concussão", 1, "leve"),
    "adaga": _weapon("Adaga", _S, "1d4", "perfurante", 0.5, "acuidade leve arremesso", alcance="6/18 m"),
    "clava_grande": _weapon("Clava grande", _S, "1d8", "concussão", 5, "duas_maos"),
    "machadinha": _weapon("Machadinha", _S, "1d6", "cortante", 1, "leve arremesso", alcance="6/18 m"),
    "azagaia": _weapon("Azagaia", _S, "1d6", "perfurante", 1, "arremesso", alcance="9/36 m"),
    "martelo_leve": _weapon("Martelo leve", _S, "1d4", "concussão", 1, "leve arremesso", alcance="6/18 m"),
    "maca": _weapon("Maça", _S, "1d6", "concussão", 2),
    "bordao": _weapon("Bordão", _S, "1d6", "concussão", 2, "versatil", "1d8"),
    "foice_curta": _weapon("Foice curta", _S, "1d4", "cortante", 1, "leve"),
    "lanca": _weapon("Lança", _S, "1d6", "perfurante", 1.5, "arremesso versatil", "1d8", "6/18 m"),
    # simple ranged
    "besta_leve": _weapon("Besta leve", _S, "1d8", "perfurante", 2.5, "distancia municao recarga duas_maos",
                          alcance="24/96 m"),
    "dardo": _weapon("Dardo", _S, "1d4", "perfurante", 0.125, "distancia acuidade arremesso", alcance="6/18 m"),
    "arco_curto": _weapon("Arco curto", _S, "1d6", "perfurante", 1, "distancia municao duas_maos", alcance="24/96 m"),
    "funda": _weapon("Funda", _S, "1d4", "concussão", 0, "distancia municao", alcance="9/36 m"),
    # martial melee
    "machado_de_batalha": _weapon("Machado de batalha", _M, "1d8", "cortante", 2, "versatil", "1d10"),
    "mangual": _weapon("Mangual", _M, "1d8", "concussão", 1),
    "glaive": _weapon("Glaive", _M, "1d10", "cortante", 3, "pesada alcance duas_maos"),
    "machado_grande": _weapon("Machado grande", _M, "1d12", "cortante", 3.5, "pesada duas_maos"),
    "espada_grande": _weapon("Espada grande", _M, "2d6", "cortante", 3, "pesada duas_maos"),
    "alabarda": _weapon("Alabarda", _M, "1d10", "cortante", 3, "pesada alcance duas_maos"),
    "lanca_de_montaria": _weapon("Lança de montaria", _M, "1d12", "perfurante", 3, "alcance especial"),
    "espada_longa": _weapon("Espada longa", _M, "1d8", "cortante", 1.5, "versatil", "1d10"),
    "malho": _weapon("Malho", _M, "2d6", "concussão", 5, "pesada duas_maos"),
    "maca_estrela": _weapon("Maça estrela", _M, "1d8", "perfurante", 2),
    "pique": _weapon("Pique", _M, "1d10", "perfurante", 9, "pesada alcance duas_maos"),
    "rapieira": _weapon("Rapieira", _M, "1d8", "perfurante", 1, "acuidade"),
    "cimitarra": _weapon("Cimitarra", _M, "1d6", "cortante", 1.5, "acuidade leve"),
    "espada_curta": _weapon("Espada curta", _M, "1d6", "perfurante", 1, "acuidade leve"),
    "tridente": _weapon("Tridente", _M, "1d6", "perfurante", 2, "arremesso versatil", "1d8", "6/18 m"),
    "picareta_de_guerra": _weapon("Picareta de guerra", _M, "1d8", "perfurante", 1),
    "martelo_de_guerra": _weapon("Martelo de guerra", _M, "1d8", "concussão", 1, "versatil", "1d10"),
    "chicote": _weapon("Chicote", _M, "1d4", "cortante", 1.5, "acuidade alcance"),
    # martial ranged
    "zarabatana": _weapon("Zarabatana", _M, "1", "perfurante", 0.5, "distancia municao recarga", alcance="7,5/30 m"),
    "besta_de_mao": _weapon("Besta de mão", _M, "1d6", "perfurante", 1.5, "distancia municao leve recarga",
                            alcance="9/36 m"),
    "besta_pesada": _weapon("Besta pesada", _M, "1d10", "perfurante", 9, "distancia municao pesada recarga duas_maos",
                            alcance="30/120 m"),
    "arco_longo": _weapon("Arco longo", _M, "1d8", "perfurante", 1, "distancia municao pesada duas_maos",
                          alcance="45/180 m"),
    "rede": _weapon("Rede", _M, "", "", 1.5, "distancia especial arremesso", alcance="1,5/4,5 m"),
}


def _armor(nome, categoria, ca, peso, furtividade=False, for_min=0):
    return {"nome": nome, "tipo": "escudo" if categoria == "escudo" else "armadura", "categoria": categoria, "ca": ca,
            "peso": peso, "furtividade_desv": furtividade, "for_min": for_min}


ARMOR = {
    "acolchoada": _armor("Acolchoada", "leve", 11, 4, True),
    "couro": _armor("Couro", "leve", 11, 5),
    "couro_batido": _armor("Couro batido", "leve", 12, 6.5),
    "gibao_de_peles": _armor("Gibão de peles", "media", 12, 6),
    "camisao_de_malha": _armor("Camisão de malha", "media", 13, 10),
    "brunea": _armor("Brunea", "media", 14, 22.5, True),
    "peitoral": _armor("Peitoral", "media", 14, 10),
    "meia_armadura": _armor("Meia-armadura", "media", 15, 20, True),
    "cota_de_aneis": _armor("Cota de anéis", "pesada", 14, 20, True),
    "cota_de_malha": _armor("Cota de malha", "pesada", 16, 27.5, True, 13),
    "cota_de_talas": _armor("Cota de talas", "pesada", 17, 30, True, 15),
    "placas": _armor("Placas", "pesada", 18, 32.5, True, 15),
    "escudo": _armor("Escudo", "escudo", 2, 3),
}
ARMOR_LABELS = {"leve": "leve", "media": "média", "pesada": "pesada", "escudo": "escudo"}
WEAPON_LABELS = {"simples": "simples", "marcial": "marcial"}

# Weapons: categories and single weapons. The second table is what a class
# gives when it isn't the first one (multiclass).
_FEW = ("adaga", "dardo", "funda", "bordao", "besta_leve")
_AGILE = ("simples", "besta_de_mao", "espada_longa", "rapieira", "espada_curta")
CLASS_WEAPONS = {
    "barbaro": ("simples", "marcial"), "bardo": _AGILE, "bruxo": ("simples",), "clerigo": ("simples",),
    "druida": ("clava", "adaga", "dardo", "azagaia", "maca", "bordao", "cimitarra", "foice_curta", "funda", "lanca"),
    "feiticeiro": _FEW, "guerreiro": ("simples", "marcial"), "ladino": _AGILE, "mago": _FEW,
    "monge": ("simples", "espada_curta"), "paladino": ("simples", "marcial"), "patrulheiro": ("simples", "marcial"),
}
MULTI_WEAPONS = {
    "barbaro": ("simples", "marcial"), "bruxo": ("simples",), "guerreiro": ("simples", "marcial"),
    "monge": ("simples", "espada_curta"), "paladino": ("simples", "marcial"), "patrulheiro": ("simples", "marcial"),
}
CLASS_ARMOR = {
    "barbaro": ("leve", "media", "escudo"), "bardo": ("leve",), "bruxo": ("leve",),
    "clerigo": ("leve", "media", "escudo"), "druida": ("leve", "media", "escudo"), "feiticeiro": (),
    "guerreiro": ("leve", "media", "pesada", "escudo"), "ladino": ("leve",), "mago": (), "monge": (),
    "paladino": ("leve", "media", "pesada", "escudo"), "patrulheiro": ("leve", "media", "escudo"),
}
MULTI_ARMOR = {**CLASS_ARMOR, "barbaro": ("escudo",), "guerreiro": ("leve", "media", "escudo"),
               "paladino": ("leve", "media", "escudo")}
RACE_WEAPONS = {
    "anao": ("machado_de_batalha", "machadinha", "martelo_leve", "martelo_de_guerra"),
    "elfo": ("espada_longa", "espada_curta", "arco_curto", "arco_longo"),
}
SMALL_RACES = ("halfling", "gnomo")


def make(key):
    """A new inventory entry from the catalogue."""
    source = WEAPONS.get(key) or ARMOR.get(key)
    if source is None:
        raise ValueError("Esse item não está no catálogo.")
    made = {**source, "modelo": key, "qtd": 1}
    if "propriedades" in made:
        made["propriedades"] = list(made["propriedades"])
    return made

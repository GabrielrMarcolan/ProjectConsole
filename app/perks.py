"""What each research perk DOES, in a form the app can apply (10.13).

The texts players read live in ``research.RESEARCH_NODES`` (the GM can
edit them); this table is keyed by the same node keys.

Kinds (``tipo``):
* AUTO   - always on; the app applies it (``efeito``).
* PEDIDO - situational ("1x por batalha", "como ação", "contra o ambiente"):
           in battle the player asks the GM to use it (order.txt).
* MESTRE - a one-time decision made with the GM when it is researched.

Effects (``efeito``), all numbers:
  vida, fv            max VIDA / FV
  movimento           blocks per turn
  vida_por_vigor      extra max VIDA for each point of VIGOR
  dado_extra {attr: n} extra d20s on that attribute's rolls
  ganha_pontos        ONE TIME on unlock: +n pontos de poder
  (No perk raises an attribute or its limit: that is the GM's level-up.)
  pontos_poder        max pontos de poder in total
  por_tipo            max pontos in one power
  teste {attr: n}     added to that attribute's rolls
  teste_maior         added to the rolls of your highest attribute(s)
  iniciativa          added to the initiative roll
  regen_fv            FV regained at the start of each own turn
  cura_fim            (rank, dice) VIDA healed when a battle ends (best rank wins)
  condicao_teste      added to saves against conditions
  ... and battle effects the reactions / damage steps use (see BATTLE_KEYS).
``"escolha"`` as an attribute means the one the player picked on unlock.
"""
from __future__ import annotations

AUTO, PEDIDO, MESTRE = "AUTO", "PEDIDO", "MESTRE"

PERKS = {
    # -------------------------------------------------- Bioengenharia
    "bio": {"tipo": AUTO, "efeito": {"vida": 4}},
    "bio_cadeira": {"tipo": AUTO, "efeito": {"vida": 6}},
    "bio_estrutural": {"tipo": AUTO, "efeito": {"bloqueio": 3},
                       "pedido": "+3 em testes de VIGOR contra impactos, quedas e empurrões"},
    "bio_muscular": {"tipo": AUTO, "efeito": {"vida_por_vigor": 3}},
    "bio_osseo": {"tipo": AUTO, "efeito": {"primeiro_dano": 5}},
    "bio_otimizacao": {"tipo": AUTO, "efeito": {"movimento": 1}},
    "bio_metabolismo": {"tipo": AUTO, "efeito": {"fv": 5, "regen_fv": 1}},
    "bio_eficiencia": {"tipo": AUTO, "efeito": {"cura_fim": (2, "2d4+VIGOR*2")}},
    "bio_estabilizacao": {"tipo": AUTO, "efeito": {"fv": 5}},
    "bio_recuperacao": {"tipo": AUTO, "efeito": {"cura_fim": (1, "1d4+VIGOR")}},
    "bio_tecidos": {"tipo": PEDIDO, "efeito": {}},
    "bio_cicatrizacao": {"tipo": AUTO, "efeito": {"salva_zero": "1+VIGOR"}},
    "bio_tolerancia": {"tipo": AUTO, "efeito": {"condicao_teste": 2}},
    "bio_procedimentos": {"tipo": AUTO, "efeito": {"condicao_teste": 1, "condicao_duracao": 1}},
    "bio_mutacional": {"tipo": AUTO, "efeito": {"pontos_poder": 2, "ganha_pontos": 1}},
    # -------------------------------------------------- Poderes
    "pod": {"tipo": AUTO, "efeito": {"fv": 5}},
    "pod_compreensao": {"tipo": AUTO, "efeito": {"dt_poder": 1}},
    "pod_controle": {"tipo": AUTO, "efeito": {"alcance_poder": 2}},
    "pod_precisao": {"tipo": AUTO, "efeito": {"dt_poder": 3}},
    "pod_multi": {"tipo": PEDIDO, "efeito": {}},
    "pod_desperdicio": {"tipo": AUTO, "efeito": {"custo_poder": 1}},
    "pod_eficiencia": {"tipo": PEDIDO, "efeito": {}},
    "pod_custo": {"tipo": AUTO, "efeito": {"custo_poder": 2}},
    "pod_estimulo": {"tipo": AUTO, "efeito": {"dano_poder": 1}},
    "pod_amplificacao": {"tipo": AUTO, "efeito": {"dano_poder": 2}},
    "pod_concentrada": {"tipo": AUTO, "efeito": {"dano_poder_unico": "1d4+NUCLEO"}},
    "pod_expandida": {"tipo": AUTO, "efeito": {"raio_poder_area": 1, "dano_poder_area": "NUCLEO/2"}},
    "pod_expansao": {"tipo": AUTO, "efeito": {"pontos_poder": 1, "por_tipo": 1, "ganha_pontos": 1}},
    "pod_aplicacao": {"tipo": MESTRE, "efeito": {}},
    "pod_alternativa": {"tipo": MESTRE, "efeito": {}},
    # -------------------------------------------------- Biologia Sobre-Humana
    "bsh": {"tipo": AUTO, "efeito": {"vida": 3, "fv": 2}},
    "bsh_anatomia": {"tipo": AUTO, "efeito": {"bloqueio": 1, "bloqueio_falha": 1}},
    "bsh_reforco": {"tipo": AUTO, "efeito": {"reducao_fisica": 1}},
    "bsh_resistencia": {"tipo": PEDIDO, "efeito": {}},
    "bsh_densidade": {"tipo": AUTO, "efeito": {"reducao_fisica": 2, "imune_empurrao": True}},
    "bsh_adaptacao": {"tipo": PEDIDO, "efeito": {}},
    "bsh_orgaos": {"tipo": PEDIDO, "efeito": {}},            # poison rules: the GM applies them
    "bsh_ambiental": {"tipo": PEDIDO, "efeito": {}},
    "bsh_genetica": {"tipo": AUTO, "efeito": {"fv": 5}},
    "bsh_selecao": {"tipo": PEDIDO, "efeito": {}},
    "bsh_hereditario": {"tipo": AUTO, "escolha": "atributo", "efeito": {"dado_extra": {"escolha": 1}}},
    "bsh_supressao": {"tipo": PEDIDO, "efeito": {}},
    "bsh_expressao": {"tipo": AUTO, "efeito": {"teste_maior": 2}},
    "bsh_potencial": {"tipo": PEDIDO, "efeito": {}},
    "bsh_adaptativa": {"tipo": AUTO, "efeito": {"esquiva": 2, "bloqueio": 2, "movimento": 1}},
    # -------------------------------------------------- Neurobiologia
    "neu": {"tipo": AUTO, "efeito": {"fv": 5}},
    "neu_interface": {"tipo": AUTO, "efeito": {"teste": {"tecnica": 2}}},
    "neu_controle": {"tipo": AUTO, "efeito": {"dano_arma": 1}},
    "neu_preciso": {"tipo": AUTO, "efeito": {"dt_distancia": 2, "alcance_distancia": 1}},
    "neu_simultaneo": {"tipo": PEDIDO, "efeito": {}},
    "neu_reflexos": {"tipo": AUTO, "efeito": {"iniciativa": 2, "esquiva": 1}},
    "neu_instintiva": {"tipo": PEDIDO, "efeito": {}, "reacao": True},
    "neu_instantanea": {"tipo": AUTO, "efeito": {"sempre_primeiro": True}},
    "neu_expansao": {"tipo": AUTO, "efeito": {"teste": {"mente": 2}}},
    "neu_processamento": {"tipo": AUTO, "efeito": {"reacoes_extra": 1}},
    "neu_percepcao": {"tipo": AUTO, "efeito": {"reage_escondido": True}},
    "neu_calculo": {"tipo": PEDIDO, "efeito": {}, "reacao": True},
    "neu_consciencia": {"tipo": AUTO, "efeito": {"visao_nevoa": 3}},
    "neu_ampliada": {"tipo": AUTO, "efeito": {"alcance_distancia": 2},
                     "pedido": "vê inimigos a até 2 blocos mesmo atrás de cobertura (o mestre revela)"},
    "neu_multidirecional": {"tipo": AUTO, "efeito": {"flanco_ok": True}},
    # -------------------------------------------------- Engenharia Celular
    "cel": {"tipo": PEDIDO, "efeito": {}},
    "cel_regeneracao": {"tipo": AUTO, "efeito": {"cura_aliado": 2}},
    "cel_cicatrizacao": {"tipo": PEDIDO, "efeito": {}},
    "cel_profunda": {"tipo": PEDIDO, "efeito": {}},
    "cel_continua": {"tipo": AUTO, "efeito": {"aura_cura": 1}},
    "cel_tecidual": {"tipo": PEDIDO, "efeito": {}},
    "cel_orgaos": {"tipo": PEDIDO, "efeito": {}},
    "cel_estrutural": {"tipo": PEDIDO, "efeito": {}},
    "cel_adaptacao": {"tipo": PEDIDO, "efeito": {}},
    "cel_ambiental": {"tipo": PEDIDO, "efeito": {}},         # who poisoned whom: the GM tracks it
    "cel_termica": {"tipo": PEDIDO, "efeito": {}},
    "cel_atmosferica": {"tipo": PEDIDO, "efeito": {}},
    "cel_biologica": {"tipo": PEDIDO, "efeito": {}},
    "cel_toxinas": {"tipo": AUTO, "efeito": {"condicao_teste": 3, "aura_condicao": 3}},
    "cel_patogenos": {"tipo": PEDIDO, "efeito": {}},
}

ONE_TIME = ("ganha_pontos",)
DICT_KEYS = ("teste", "dado_extra")
MAX_KEYS = ("dt_poder", "custo_poder", "dano_poder", "reducao_fisica", "primeiro_dano")
# Applied by the app since 10.13 (the rest come with the battle steps).
APPLIED_KEYS = frozenset({
    "vida", "fv", "movimento", "vida_por_vigor", "dado_extra", "ganha_pontos", "pontos_poder", "por_tipo",
    "teste", "teste_maior", "iniciativa", "regen_fv", "cura_fim", "condicao_teste",
    # step 8 (reactions.py): defence values, the attacker's ACERTO, flanking
    "esquiva", "bloqueio", "bloqueio_falha", "dt_poder", "dt_distancia", "flanco_ok",
    # step 9: Processamento Acelerado (2nd reaction, 2 FV), Consciência Total (hidden attackers)
    "reacoes_extra", "reage_escondido",
    # step 11 (the rest of step 6): damage, cost, range, mitigation, auras...
    "dano_poder", "dano_poder_unico", "raio_poder_area", "dano_poder_area", "custo_poder", "alcance_poder",
    "alcance_distancia", "dano_arma", "reducao_fisica", "primeiro_dano", "salva_zero", "sempre_primeiro",
    "visao_nevoa", "aura_cura", "aura_condicao", "cura_aliado", "condicao_duracao", "imune_empurrao",
})
ATTRIBUTES = ("vigor", "tecnica", "mente", "nucleo")


def perk_of(key):
    return PERKS.get(str(key), {"tipo": MESTRE, "efeito": {}})


def is_applied(key):
    """True when everything this AUTO perk does is applied by the app."""
    perk = perk_of(key)
    return perk["tipo"] == AUTO and set(perk["efeito"]) <= APPLIED_KEYS


def _attribute(name, choice):
    name = choice if name == "escolha" else name
    return name if name in ATTRIBUTES else None


def perk_totals(entries):
    """Sum the AUTO effects of researched nodes: ``entries`` is
    [(node_key, choice)]. One-time effects (ganha) are left out."""
    totals = {}
    for key, choice in entries:
        perk = perk_of(key)
        if perk["tipo"] != AUTO:
            continue
        for name, value in perk["efeito"].items():
            if name in ONE_TIME:
                continue
            if name in DICT_KEYS:
                section = totals.setdefault(name, {})
                for attr, amount in value.items():
                    attr = _attribute(attr, choice)
                    if attr:
                        section[attr] = section.get(attr, 0) + int(amount)
            elif name in MAX_KEYS:
                totals[name] = max(int(totals.get(name, 0)), int(value))
            elif name == "cura_fim":
                if not totals.get(name) or value[0] > totals[name][0]:
                    totals[name] = list(value)
            elif isinstance(value, bool):
                totals[name] = True
            elif isinstance(value, int):
                totals[name] = int(totals.get(name, 0)) + value
            else:
                totals[name] = value
    return totals


def one_time_grants(key, choice=None):
    """Pontos de poder given once on unlock (0 for most perks)."""
    effect = perk_of(key)["efeito"] if perk_of(key)["tipo"] == AUTO else {}
    return int(effect.get("ganha_pontos") or 0)


def needs_choice(key):
    return perk_of(key).get("escolha")


LABELS = {"vigor": "VIGOR", "tecnica": "TÉCNICA", "mente": "MENTE", "nucleo": "NÚCLEO"}


def summary(totals):
    """'+10 VIDA · +5 FV · +1 MOVIMENTO · TÉCNICA +2 nos testes' (FICHAS page, bot)."""
    totals = totals or {}
    parts = []
    for key, label in (("vida", "VIDA"), ("fv", "FV"), ("movimento", "MOVIMENTO"), ("iniciativa", "iniciativa"),
                       ("regen_fv", "FV por turno")):
        if totals.get(key):
            parts.append(f"+{totals[key]} {label}")
    for attr, amount in (totals.get("teste") or {}).items():
        parts.append(f"{LABELS[attr]} +{amount} nos testes")
    if totals.get("teste_maior"):
        parts.append(f"+{totals['teste_maior']} no atributo mais alto")
    if totals.get("vida_por_vigor"):
        parts.append(f"cada VIGOR vale {10 + totals['vida_por_vigor']} de VIDA")
    for attr, amount in (totals.get("dado_extra") or {}).items():
        parts.append(f"{LABELS[attr]} rola +{amount} dado")
    for key, label in (("esquiva", "ESQUIVA"), ("bloqueio", "BLOQUEIO")):
        if totals.get(key):
            parts.append(f"+{totals[key]} na {label}")
    if totals.get("dt_poder"):
        parts.append(f"+{totals['dt_poder']} no ACERTO de poderes")
    if totals.get("dt_distancia"):
        parts.append(f"+{totals['dt_distancia']} no ACERTO à distância")
    if totals.get("reacoes_extra"):
        parts.append(f"+{totals['reacoes_extra']} reação por rodada (2 FV)")
    if totals.get("reage_escondido"):
        parts.append("reage a atacantes escondidos")
    if totals.get("flanco_ok"):
        parts.append("flanqueado não perde a reação")
    if totals.get("condicao_teste"):
        parts.append(f"+{totals['condicao_teste']} contra condições")
    if totals.get("cura_fim"):
        parts.append(f"cura {totals['cura_fim'][1]} no fim da batalha")
    if totals.get("pontos_poder") or totals.get("por_tipo"):
        parts.append(f"poderes: +{totals.get('pontos_poder', 0)} no total, +{totals.get('por_tipo', 0)} por poder")
    return " · ".join(parts)


# How often a situational perk may be used (counted from GM-approved requests).
USES = {
    "bio_tecidos": "batalha", "pod_multi": "batalha", "pod_eficiencia": "batalha", "bsh_resistencia": "batalha",
    "bsh_selecao": "batalha", "bsh_supressao": "batalha", "bsh_potencial": "batalha", "neu_instintiva": "batalha",
    "neu_calculo": "batalha", "cel_profunda": "batalha", "cel_orgaos": "batalha", "cel_atmosferica": "batalha",
    "cel_patogenos": "batalha", "cel_estrutural": "operacao",
}
USE_LABELS = {"batalha": "1x por batalha", "operacao": "1x por operação"}


def usable_in_battle(key):
    """A perk the player asks the GM to use (situational ones, and the
    situational part of an AUTO one like Aprimoramento Estrutural)."""
    perk = perk_of(key)
    return perk["tipo"] == PEDIDO or bool(perk.get("pedido"))


def use_limit(key):
    """'batalha', 'operacao' or None (no limit: the GM judges each use)."""
    return USES.get(str(key))

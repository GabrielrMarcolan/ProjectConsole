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
                       "pedido": "+3 em testes de VIGOR contra impactos, quedas e empurrões (inclusive poderes "
                                 "de impacto, como golpes de força e ondas de choque)"},
    "bio_muscular": {"tipo": AUTO, "efeito": {"vida_por_vigor": 3}},
    # 10.16: the player's own button after a hit (1x por batalha): undoes up to 3 × VIGOR of it.
    "bio_osseo": {"tipo": AUTO, "efeito": {"anula_dano": 3}, "modo": "BOTAO"},
    "bio_otimizacao": {"tipo": AUTO, "efeito": {"movimento": 1}},
    "bio_metabolismo": {"tipo": AUTO, "efeito": {"fv": 5, "regen_fv": 1}},
    "bio_eficiencia": {"tipo": AUTO, "efeito": {"cura_fim": (2, "2d4+VIGOR*2"), "fv_fim": True}},
    "bio_estabilizacao": {"tipo": AUTO, "efeito": {"fv": 5}},
    "bio_recuperacao": {"tipo": AUTO, "efeito": {"cura_recebida": True}},     # + VIGOR em toda cura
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
    # 10.19: Intensidade picks one of your PODER dice when researched: +2 damage, +1 range on it.
    "pod_alternativa": {"tipo": AUTO, "escolha": "poder", "efeito": {"intensidade": "escolha"}},
    # -------------------------------------------------- Biologia Sobre-Humana
    "bsh": {"tipo": AUTO, "efeito": {"vida": 3, "fv": 2}},
    "bsh_anatomia": {"tipo": AUTO, "efeito": {"bloqueio": 1, "bloqueio_falha": 1}},
    "bsh_reforco": {"tipo": AUTO, "efeito": {"reducao_fisica": 1}},
    "bsh_resistencia": {"tipo": PEDIDO, "efeito": {}, "reacao": True},   # 10.16: a reaction, no roll, ½ damage
    "bsh_densidade": {"tipo": AUTO, "efeito": {"reducao_fisica": 2, "imune_empurrao": True}},
    "bsh_adaptacao": {"tipo": AUTO, "efeito": {"terreno_livre": True},
                      "pedido": "+3 em testes contra o ambiente (frio, calor, fome, cansaço)"},
    # 10.19: automatic: the first 1 + VIGOR poison / gas ticks of a battle do nothing, then 1, 2, 3...
    "bsh_orgaos": {"tipo": AUTO, "efeito": {"veneno_imune": "1+VIGOR"}},
    "bsh_ambiental": {"tipo": PEDIDO, "efeito": {}},
    "bsh_genetica": {"tipo": AUTO, "efeito": {"fv": 5}},
    "bsh_selecao": {"tipo": PEDIDO, "efeito": {}},
    "bsh_hereditario": {"tipo": AUTO, "escolha": "atributo", "efeito": {"dado_extra": {"escolha": 1}}},
    "bsh_supressao": {"tipo": PEDIDO, "efeito": {}, "alvo": True},       # 10.16: ½ damage from 1 enemy, 2d2 rounds
    "bsh_expressao": {"tipo": AUTO, "efeito": {"teste_maior": 2}},
    "bsh_potencial": {"tipo": PEDIDO, "efeito": {}},
    "bsh_adaptativa": {"tipo": AUTO, "efeito": {"esquiva": 2, "bloqueio": 2, "movimento": 1}},
    # -------------------------------------------------- Neurobiologia
    "neu": {"tipo": AUTO, "efeito": {"fv": 5}},
    "neu_interface": {"tipo": AUTO, "efeito": {"teste": {"tecnica": 2}}},
    "neu_controle": {"tipo": AUTO, "efeito": {"dano_arma": 2}},
    "neu_preciso": {"tipo": AUTO, "efeito": {"dt_distancia": 2, "alcance_distancia": 1}},
    "neu_simultaneo": {"tipo": PEDIDO, "efeito": {}},
    "neu_reflexos": {"tipo": AUTO, "efeito": {"iniciativa": 2, "esquiva": 1}},
    "neu_instintiva": {"tipo": PEDIDO, "efeito": {}, "reacao": True},
    # 10.23: + the patient CONTRA-ATAQUE (10.22's Contra-Ataque Paciente, merged in here)
    "neu_instantanea": {"tipo": AUTO, "efeito": {"sempre_primeiro": True, "contra_paciente": True}},
    "neu_expansao": {"tipo": AUTO, "efeito": {"teste": {"mente": 2}}},
    "neu_processamento": {"tipo": AUTO, "efeito": {"reacoes_extra": 1}},
    "neu_percepcao": {"tipo": AUTO, "efeito": {"reage_escondido": True}},
    "neu_calculo": {"tipo": PEDIDO, "efeito": {}, "reacao": True},
    "neu_consciencia": {"tipo": AUTO, "efeito": {"visao_nevoa": 3}},
    # 10.19: the fog clears up to 2 blocks around you even through walls (automatic).
    "neu_ampliada": {"tipo": AUTO, "efeito": {"alcance_distancia": 2, "visao_atraves": 2}},
    "neu_multidirecional": {"tipo": AUTO, "efeito": {"flanco_ok": True}, "alvo": True,
                            "pedido": "marca um inimigo que você vê: até o fim da batalha, você e seus aliados "
                                      "têm +2 no ACERTO contra ele, e ele não ganha bônus de cobertura"},
    # -------------------------------------------------- Engenharia Celular
    "cel": {"tipo": PEDIDO, "efeito": {}},
    "cel_regeneracao": {"tipo": AUTO, "efeito": {"cura_aliado": 2}},
    "cel_cicatrizacao": {"tipo": PEDIDO, "efeito": {}},
    "cel_profunda": {"tipo": PEDIDO, "efeito": {}},
    # 10.16: switched on / off in battle (free); 1d3 FV at the start of each of your turns while on.
    "cel_continua": {"tipo": AUTO, "efeito": {"aura_cura": "1+MENTE/2", "aura_raio": 2, "cura_retorno": True},
                     "modo": "LIGA"},
    "cel_tecidual": {"tipo": PEDIDO, "efeito": {}},
    "cel_orgaos": {"tipo": PEDIDO, "efeito": {}},
    "cel_estrutural": {"tipo": PEDIDO, "efeito": {}},
    "cel_adaptacao": {"tipo": PEDIDO, "efeito": {}},
    # 10.16: automatic: an attack that poisons (a die with ON HIT ENVENENADO) records who poisoned whom.
    "cel_ambiental": {"tipo": AUTO, "efeito": {"veneno_rodada": 1, "veneno_dano": 2}},
    "cel_termica": {"tipo": AUTO, "efeito": {"necrose": 2}},
    "cel_atmosferica": {"tipo": PEDIDO, "efeito": {}},
    "cel_biologica": {"tipo": PEDIDO, "efeito": {}},
    "cel_toxinas": {"tipo": AUTO, "efeito": {"condicao_teste": 3, "aura_condicao": 3}},
    "cel_patogenos": {"tipo": PEDIDO, "efeito": {}},
}

ONE_TIME = ("ganha_pontos",)
DICT_KEYS = ("teste", "dado_extra")
MAX_KEYS = ("dt_poder", "custo_poder", "dano_poder", "reducao_fisica", "primeiro_dano", "aura_raio", "anula_dano",
            "veneno_rodada", "veneno_dano", "necrose", "visao_atraves")
# Applied by the app since 10.13 (the rest come with the battle steps).
APPLIED_KEYS = frozenset({
    "vida", "fv", "movimento", "vida_por_vigor", "dado_extra", "ganha_pontos", "pontos_poder", "por_tipo",
    "teste", "teste_maior", "iniciativa", "regen_fv", "cura_fim", "condicao_teste",
    # step 8 (reactions.py): defence values, the attacker's ACERTO, flanking
    "esquiva", "bloqueio", "bloqueio_falha", "dt_poder", "dt_distancia", "flanco_ok",
    # step 9: Processamento Acelerado (2nd reaction, 2 FV), Consciência Total (hidden attackers)
    "reacoes_extra", "reage_escondido", "contra_paciente",
    # step 11 (the rest of step 6): damage, cost, range, mitigation, auras...
    "dano_poder", "dano_poder_unico", "raio_poder_area", "dano_poder_area", "custo_poder", "alcance_poder",
    "alcance_distancia", "dano_arma", "reducao_fisica", "primeiro_dano", "salva_zero", "sempre_primeiro",
    "visao_nevoa", "aura_cura", "aura_condicao", "cura_aliado", "condicao_duracao", "imune_empurrao",
    # 10.15 (the perk review): healing received + VIGOR, FV after the battle, the aura's reach and the
    # healer's share, difficult terrain
    "cura_recebida", "fv_fim", "aura_raio", "cura_retorno", "terreno_livre",
    # 10.16: Reforço Ósseo's button, Contágio, Necrose
    "anula_dano", "veneno_rodada", "veneno_dano", "necrose",
    # 10.19: Intensidade, Órgãos Adaptados, Olhos de Águia's sight
    "intensidade", "veneno_imune", "visao_atraves",
})
# How a perk is used in battle, when it is not plain AUTO / PEDIDO (``modo``):
#   BOTAO  its own button on the player's panel (Reforço Ósseo)
#   LIGA   switched on / off (Aura de Regeneração)
# ``alvo``: used on a target picked in ✨ USAR PERK and applied by the app
# (no GM approval). ``reacao``: ticked in the REACT! box.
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
            elif value == "escolha":
                if choice:
                    totals[name] = str(choice)              # Intensidade: the chosen PODER die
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
    if totals.get("contra_paciente"):
        parts.append("CONTRA-ATAQUE paciente (espera o erro, acerta sempre)")
    if totals.get("flanco_ok"):
        parts.append("não pode ser flanqueado")
    if totals.get("cura_recebida"):
        parts.append("+VIGOR em toda cura recebida")
    if totals.get("terreno_livre"):
        parts.append("terreno difícil não reduz o MOVIMENTO")
    if totals.get("anula_dano"):
        parts.append(f"anula até {totals['anula_dano']} × VIGOR de um golpe (1x por batalha)")
    if totals.get("veneno_dano"):
        parts.append(f"seu ENVENENADO: +{totals.get('veneno_rodada', 0)} rodada, +{totals['veneno_dano']} de dano")
    if totals.get("necrose"):
        parts.append(f"quem você envenenou leva +{totals['necrose']} de dano")
    if totals.get("condicao_teste"):
        parts.append(f"+{totals['condicao_teste']} contra condições")
    if totals.get("cura_fim"):
        parts.append(f"cura {totals['cura_fim'][1]} no fim da batalha"
                     + (" e metade da FV" if totals.get("fv_fim") else ""))
    if totals.get("pontos_poder") or totals.get("por_tipo"):
        parts.append(f"poderes: +{totals.get('pontos_poder', 0)} no total, +{totals.get('por_tipo', 0)} por poder")
    # 10.19.3: the battle effects too (the FICHAS page and !ficha listed only some of them).
    simple = (
        ("dano_poder", "+{} de dano com poderes"), ("raio_poder_area", "+{} de raio nos poderes em área"),
        ("alcance_poder", "+{} de alcance nos poderes"), ("alcance_distancia", "+{} de alcance à distância"),
        ("dano_arma", "+{} de dano com armas"), ("custo_poder", "poderes custam {} FV a menos"),
        ("reducao_fisica", "dano físico recebido −{}"), ("bloqueio_falha", "bloqueio que falha reduz +{}"),
        ("visao_nevoa", "enxerga +{} blocos na névoa"), ("visao_atraves", "vê {} blocos através de paredes"),
        ("cura_aliado", "suas curas em aliados +{}"), ("aura_condicao", "aliados colados: +{} contra condições"),
        ("condicao_duracao", "condições ruins duram {} rodada a menos"),
    )
    for key, text in simple:
        if totals.get(key):
            parts.append(text.format(totals[key]))
    flags = (
        ("dano_poder_unico", "poder num alvo só: +1d4 + NÚCLEO de dano"),
        ("dano_poder_area", "poder em área: + metade do NÚCLEO de dano"),
        ("salva_zero", "1x por batalha, ao cair a 0 fica com 1 + VIGOR"),
        ("sempre_primeiro", "age primeiro na rodada 1"), ("imune_empurrao", "empurrões não te movem"),
        ("cura_retorno", "ao curar um aliado, recupera metade"),
        ("veneno_imune", "veneno e gás: nada nas primeiras 1 + VIGOR vezes da batalha"),
    )
    for key, text in flags:
        if totals.get(key):
            parts.append(text)
    if totals.get("aura_cura"):
        parts.append(f"aura de cura até {totals.get('aura_raio') or 1} blocos (liga/desliga)")
    if totals.get("intensidade"):
        parts.append(f"Intensidade: +2 de dano e +1 de alcance em {totals['intensidade']}")
    return " · ".join(parts)


# How often a situational perk may be used (counted from GM-approved requests).
USES = {
    "bio_tecidos": "batalha", "pod_multi": "batalha", "pod_eficiencia": "batalha", "bsh_resistencia": "batalha",
    "bsh_selecao": "batalha", "bsh_supressao": "batalha", "bsh_potencial": "batalha", "neu_instintiva": "batalha",
    "neu_calculo": "batalha", "cel_profunda": "batalha", "cel_orgaos": "batalha", "cel_atmosferica": "batalha",
    "cel_patogenos": "batalha", "cel_estrutural": "operacao",
    # 10.15
    "bio_osseo": "batalha", "neu_multidirecional": "batalha",
    # 10.19
    "bsh_ambiental": "batalha", "cel_orgaos": "batalha",
}

ADJ = "ALIADO_ADJ"            # an ally next to you
# 10.19: what the app does itself when a perk is used in ✨ USAR PERK (no GM
# approval). ``alvo`` = who it is used on: INIMIGO (an enemy you see),
# ALIADO (an ally), ALIADO_ADJ (an ally next to you), ALIADO_OU_VOCE (you or
# an ally next to you), CAIDO_ADJ / CAIDO (an ally down at 0 VIDA, next to
# you / anywhere), QUALQUER (anyone within ``alcance`` blocks: the centre).
# ``escolhas`` = options to pick; ``condicao`` = one of the target's
# conditions; ``quantia`` = (min, max); ``fv`` = FV it costs; ``rolagem`` =
# your attack waiting for the GM or your last roll.
USE_SPECS = {
    "bio_tecidos": {"acao": "padrao", "condicao": "VOCE", "como": "Heals you 2d3 + VIGOR and removes the condition you pick."},
    # 10.20: a turn has 1 movement action, 1 standard action and free actions (see battle.py).
    "pod_multi": {"extra": "poder", "como": "A free action: one more standard action this turn, only for a power "
                                            "(you pay the FV of both)."},
    "pod_eficiencia": {"como": "Your next power this battle costs no FV."},
    "bsh_selecao": {"rolagem": True, "como": "Rerolls your attack waiting for the GM (its DANO) or your last roll."},
    "bsh_potencial": {"rolagem": True, "como": "+5 on your attack waiting for the GM (its DANO) or your last roll."},
    "bsh_ambiental": {"fv": 3, "escolhas": ("VISÃO NO ESCURO", "RESPIRA NA ÁGUA", "PELE TÉRMICA", "FILTROS"),
                      "como": "Pays 3 FV; the adaptation shows on your pin until the battle ends (FILTROS: +5 "
                              "on saves against poison and gas)."},
    "neu_simultaneo": {"extra": "arma", "fv": 2, "por_turno": True,
                       "como": "A free action, once per turn, 2 FV: one more standard action this turn, only for "
                               "a weapon or an item (ARMA dice, healing items)."},
    "cel": {"acao": "padrao", "alvo": ADJ, "quantia": (1, 5), "como": "Moves that much of your VIDA to the ally."},
    "cel_cicatrizacao": {"acao": "padrao", "alvo": "CAIDO_ADJ", "como": "The ally comes back with 1 + your MENTE (once per ally "
                                                      "per battle)."},
    "cel_profunda": {"acao": "padrao", "como": "You and the allies up to 3 blocks away heal 2d6 + MENTE."},
    "cel_tecidual": {"acao": "padrao", "alvo": ADJ, "fv": 2, "como": "Pays 2 FV; the ally gets 1d4 + your MENTE FV."},
    "cel_orgaos": {"acao": "padrao", "alvo": "ALIADO", "como": "SIMBIOSE on the ally until the battle ends: half of the damage "
                                             "it takes goes to you (it can't be reduced)."},
    "cel_estrutural": {"acao": "padrao", "alvo": "CAIDO", "como": "The ally comes back with half its VIDA."},
    "cel_adaptacao": {"fv": 1, "como": "Pays 1 FV; your next melee hit that lands poisons (ENVENENADO 2)."},
    "cel_atmosferica": {"acao": "padrao", "alvo": "QUALQUER", "alcance": 4,
                        "como": "Everyone in a radius of 1 around the one you pick (up to 4 blocks away) "
                                "gets ENVENENADO 2 (yours: Contágio / Necrose count it)."},
    "cel_biologica": {"acao": "padrao", "alvo": "ALIADO_OU_VOCE", "condicao": "ALVO", "como": "Removes the condition you pick."},
    "cel_patogenos": {"acao": "padrao", "alvo": "ALIADO", "como": "IMUNE on the ally for 2 rounds: no new conditions."},
    "bsh_supressao": {"alvo": "INIMIGO", "como": "SUPRESSÃO on you for 2d2 rounds: half of that enemy's "
                                                 "damage."},
    "neu_multidirecional": {"alvo": "INIMIGO", "como": "MARCADO until the battle ends: +2 ACERTO for your side, "
                                                       "no half cover."},
}
# Situational test bonuses: the GM approves (is it really an impact / the
# environment?) and the app adds the bonus to your next roll of it.
# {key: (attributes it may go on, bonus)}; Cálculo Instantâneo's +3 for
# solving problems doesn't spend its 1x-per-battle reaction.
TEST_BONUS = {"bio_estrutural": (("vigor",), 3), "bsh_adaptacao": (("vigor", "tecnica", "mente", "nucleo"), 3),
              "neu_calculo": (("mente", "tecnica"), 3)}
USE_LABELS = {"batalha": "1x por batalha", "operacao": "1x por operação"}


def is_target_perk(key):
    """Used on a target picked in ✨ USAR PERK; the app applies it (10.16)."""
    return bool(USE_SPECS.get(str(key), {}).get("alvo"))


def is_direct(key):
    """Used in ✨ USAR PERK and applied by the app at once (10.19)."""
    return str(key) in USE_SPECS


def use_spec(key):
    return dict(USE_SPECS.get(str(key), {}))


def battle_mode(key):
    """'REACAO' / 'ALVO' / 'DIRETO' / 'TESTE' / 'BOTAO' / 'LIGA' / None:
    how the perk is used in battle."""
    perk = perk_of(key)
    if perk.get("reacao"):
        return "REACAO"
    if is_target_perk(key):
        return "ALVO"
    if is_direct(key):
        return "DIRETO"
    if str(key) in TEST_BONUS:
        return "TESTE"
    return perk.get("modo")


def usable_in_battle(key):
    """A perk the player asks the GM to use (situational ones, and the
    situational part of an AUTO one like Aprimoramento Estrutural)."""
    perk = perk_of(key)
    return perk["tipo"] == PEDIDO or bool(perk.get("pedido"))


def use_limit(key):
    """'batalha', 'operacao' or None (no limit: the GM judges each use)."""
    return USES.get(str(key))

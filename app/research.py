"""RESEARCH: a personal tech tree paid with DATA.

Five trees (from the GM's canvas), all with the same shape so none is
better than another: a root (tier 1), two branches (tier 2), four
specialisations (tier 3) and eight capstones (tier 4). A node needs its
parent researched. Since 10.13 research is instant (no more waiting for
operations): tiers I-III cost DATA, a tier IV capstone also costs 1 point of
its attribute (``attr_cost``) from the player's main ficha. No perk raises
an attribute or its limit (that is the GM's level-up).

The GM can edit any node (name, perk, DATA and attribute cost).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

try:
    from .fichas import (
        ATTRIBUTES, ATTRIBUTE_LABELS, ficha_data, main_sheet, normalize_ficha, power_caps, spend_attribute,
        sync_user_perks, write_sheet,
    )
    from .perks import needs_choice, one_time_grants
except ImportError:
    from fichas import (
        ATTRIBUTES, ATTRIBUTE_LABELS, ficha_data, main_sheet, normalize_ficha, power_caps, spend_attribute,
        sync_user_perks, write_sheet,
    )
    from perks import needs_choice, one_time_grants

TIER_COST = {1: 1, 2: 2, 3: 3, 4: 4}     # DATA
TIER_OPS = {1: 0, 2: 0, 3: 0, 4: 0}      # 10.13: research is instant
TIER_LABELS = {1: "I", 2: "II", 3: "III", 4: "IV"}
MAX_COST = 50
MAX_OPS = 10

# (key, tree, parent, tier, name, perk). Order = display order.
RESEARCH_NODES = (
    # ---------------------------------------------------- Bioengenharia (corpo, VIDA)
    ("bio", "bio", None, 1, "Bioengenharia Experimental", "Libera a árvore. +4 VIDA máxima."),
    ("bio_cadeira", "bio", "bio", 2, "Cadeira de Melhorias", "+6 VIDA máxima."),
    ("bio_estrutural", "bio", "bio_cadeira", 3, "Aprimoramento Estrutural",
     "+3 em testes de VIGOR contra impactos, quedas e empurrões (inclusive poderes de impacto, como golpes de "
     "força e ondas de choque), e em BLOQUEIO."),
    ("bio_muscular", "bio", "bio_estrutural", 4, "Fortalecimento Muscular",
     "Cada ponto de VIGOR vale 13 de VIDA máxima (em vez de 10)."),
    ("bio_osseo", "bio", "bio_estrutural", 4, "Reforço Ósseo",
     "1x por batalha, depois de levar um golpe (já contando bloqueio e reduções), você escolhe anular até 3 × "
     "VIGOR desse dano: botão 🦴 REFORÇO ÓSSEO na batalha (ou !osseo)."),
    ("bio_otimizacao", "bio", "bio_cadeira", 3, "Otimização Biológica",
     "+1 MOVIMENTO (anda 1 quadrado a mais do mapa por turno)."),
    ("bio_metabolismo", "bio", "bio_otimizacao", 4, "Metabolismo Otimizado",
     "+5 FV máxima e +1 FV recuperada em cada turno seu."),
    ("bio_eficiencia", "bio", "bio_otimizacao", 4, "Eficiência Regenerativa",
     "Ao fim de cada batalha, recupera 2d4 + 2 × VIGOR de VIDA e metade da FV máxima."),
    ("bio_estabilizacao", "bio", "bio", 2, "Estabilização Pós-Procedimento", "+5 FV máxima."),
    ("bio_recuperacao", "bio", "bio_estabilizacao", 3, "Recuperação Acelerada",
     "Toda cura que você recebe (item, aliado ou perk) cura +VIGOR a mais. A cura que passar da VIDA máxima "
     "vira VIDA temporária até o fim da batalha (no máximo 2 × VIGOR)."),
    ("bio_tecidos", "bio", "bio_recuperacao", 4, "Regeneração de Tecidos",
     "1x por batalha, como ação: recupera 2d3 + VIGOR de VIDA e remove 1 condição."),
    ("bio_cicatrizacao", "bio", "bio_recuperacao", 4, "Cicatrização Profunda",
     "1x por batalha, ao cair a 0 VIDA, fica com 1 + VIGOR."),
    ("bio_tolerancia", "bio", "bio_estabilizacao", 3, "Tolerância Experimental",
     "+2 em testes para resistir a condições (atordoado, envenenado...)."),
    ("bio_procedimentos", "bio", "bio_tolerancia", 4, "Resistência a Procedimentos",
     "Condições negativas em você duram 1 rodada a menos (mínimo 1) e +1 nos testes contra elas."),
    ("bio_mutacional", "bio", "bio_tolerancia", 4, "Estabilidade Mutacional",
     "O máximo de pontos de poder sobe para 12 e você ganha 1 ponto de poder agora."),
    # ---------------------------------------------------- Poderes (NÚCLEO)
    ("pod", "pod", None, 1, "Evolução e Manifestação de Poderes", "Libera a árvore. +5 FV máxima."),
    ("pod_compreensao", "pod", "pod", 2, "Compreensão da Manifestação",
     "+1 no ACERTO dos seus ataques com poderes."),
    ("pod_controle", "pod", "pod_compreensao", 3, "Controle Refinado", "+2 de alcance em ataques de poder."),
    ("pod_precisao", "pod", "pod_controle", 4, "Precisão Sobrenatural",
     "+3 no ACERTO dos seus poderes (substitui o +1)."),
    ("pod_multi", "pod", "pod_controle", 4, "Multimanifestação",
     "1x por batalha, ação livre: ganha uma ação padrão a mais neste turno, só para um poder (paga a FV dos "
     "dois)."),
    ("pod_desperdicio", "pod", "pod_compreensao", 3, "Redução de Desperdício",
     "Poderes custam 1 FV a menos (mínimo 1)."),
    ("pod_eficiencia", "pod", "pod_desperdicio", 4, "Eficiência de Poder", "1x por batalha, um poder não custa FV."),
    ("pod_custo", "pod", "pod_desperdicio", 4, "Redução de Custo",
     "Poderes custam 2 FV a menos (mínimo 1; substitui o 1)."),
    ("pod_estimulo", "pod", "pod", 2, "Estímulo Evolutivo",
     "+1 no dano de poderes (uma vez por ataque, não por dado nem por golpe)."),
    ("pod_amplificacao", "pod", "pod_estimulo", 3, "Amplificação de Poder",
     "+2 no dano de poderes (uma vez por ataque; substitui o +1)."),
    ("pod_concentrada", "pod", "pod_amplificacao", 4, "Potência Concentrada",
     "Poderes contra um único alvo causam +1d4 + NÚCLEO de dano."),
    ("pod_expandida", "pod", "pod_amplificacao", 4, "Potência Expandida",
     "Poderes em área ganham +1 de raio e + metade do NÚCLEO (mínimo 1) de dano."),
    ("pod_expansao", "pod", "pod_estimulo", 3, "Expansão de Manifestação",
     "Ganha +1 ponto de poder para gastar, e pode colocar até 4 pontos num mesmo poder."),
    ("pod_aplicacao", "pod", "pod_expansao", 4, "Aprimoramento de Poder",
     "Uma característica de um poder seu se expande (mais alcance, um alvo a mais ou um efeito novo), "
     "combinado com o mestre. Vira parte da base do poder: não é ponto de poder e não conta no limite."),
    ("pod_alternativa", "pod", "pod_expansao", 4, "Intensidade",
     "Escolha um poder: todos os ataques dele ganham +2 de dano e +1 de alcance, para sempre."),
    # ---------------------------------------------------- Biologia (adaptação, resistência)
    ("bsh", "bsh", None, 1, "Biologia Sobre-Humana", "Libera a árvore. +3 VIDA e +2 FV máximas."),
    ("bsh_anatomia", "bsh", "bsh", 2, "Anatomia Sobre-Humana",
     "+1 em testes de BLOQUEIO. Quando um bloqueio falha, ele reduz 1 a mais do dano (além da redução normal "
     "do bloqueio)."),
    ("bsh_reforco", "bsh", "bsh_anatomia", 3, "Reforço Corporal",
     "Todo dano físico recebido é reduzido em 1 (mínimo 1)."),
    ("bsh_resistencia", "bsh", "bsh_reforco", 4, "Pele de Aço",
     "1x por batalha, como reação e sem rolar nada: o dano do golpe cai pela metade."),
    ("bsh_densidade", "bsh", "bsh_reforco", 4, "Densidade Corporal",
     "Dano físico recebido −2 (substitui o 1) e empurrões não te movem."),
    ("bsh_adaptacao", "bsh", "bsh_anatomia", 3, "Adaptação Orgânica",
     "+3 em testes contra o ambiente (frio, calor, fome, cansaço), e terreno difícil (lama, água, gelo, "
     "escombros) não reduz o seu MOVIMENTO."),
    ("bsh_orgaos", "bsh", "bsh_adaptacao", 4, "Órgãos Adaptados",
     "Venenos e gases não te afetam por 1 + VIGOR rodadas por batalha. Depois disso, você sofre 1 de dano por "
     "rodada, +1 a cada rodada, até no máximo o dano normal do veneno ou gás."),
    ("bsh_ambiental", "bsh", "bsh_adaptacao", 4, "Corpo Adaptável",
     "Gaste 3 FV e escolha UMA adaptação até o fim da batalha: visão no escuro; respirar debaixo d'água; pele "
     "térmica (ignora frio e calor extremos); filtros (+5 contra venenos e gases, sem imunidade). Outras "
     "adaptações: o mestre decide."),
    ("bsh_genetica", "bsh", "bsh", 2, "Genética Sobre-Humana", "+5 FV máxima."),
    ("bsh_selecao", "bsh", "bsh_genetica", 3, "Seleção Genética", "1x por batalha, rerrola qualquer dado seu."),
    ("bsh_hereditario", "bsh", "bsh_selecao", 4, "Aprimoramento Hereditário",
     "Escolha um atributo: os testes dele rolam 1 dado a mais (atributo + 2)d20; ex.: atributo 3 rola 5d20. "
     "Não muda VIDA, FV nem MOVIMENTO."),
    ("bsh_supressao", "bsh", "bsh_selecao", 4, "Supressão de Características Negativas",
     "1x por batalha, escolha um inimigo: por 2d2 rodadas, o dano que ele causa em você cai pela metade. Não "
     "soma com Pele de Aço no mesmo golpe."),
    ("bsh_expressao", "bsh", "bsh_genetica", 3, "Expressão Genética", "+2 em testes do seu atributo mais alto."),
    ("bsh_potencial", "bsh", "bsh_expressao", 4, "Ativação de Potencial",
     "1x por batalha, +5 em qualquer rolagem sua (inclusive dano), depois de ver o resultado."),
    ("bsh_adaptativa", "bsh", "bsh_expressao", 4, "Expressão Adaptativa",
     "+2 em testes de ESQUIVA e BLOQUEIO e +1 MOVIMENTO."),
    # ---------------------------------------------------- Neurobiologia (percepção, reflexos)
    ("neu", "neu", None, 1, "Neurobiologia e Consciência", "Libera a árvore. +5 FV máxima."),
    ("neu_interface", "neu", "neu", 2, "Interface Neural", "+2 em testes de TÉCNICA."),
    ("neu_controle", "neu", "neu_interface", 3, "Controle Neural",
     "+2 de dano com armas e itens do Arsenal."),
    ("neu_preciso", "neu", "neu_controle", 4, "Controle Preciso",
     "Ataques à distância (armas e poderes): +2 no ACERTO e +1 de alcance."),
    ("neu_simultaneo", "neu", "neu_controle", 4, "Controle Simultâneo",
     "1x por turno, ação livre, 2 FV: ganha uma ação padrão a mais neste turno, só para uma arma ou um item "
     "do Arsenal (ex.: um 2º ataque com arma)."),
    ("neu_reflexos", "neu", "neu_interface", 3, "Reflexos Aprimorados", "+2 na iniciativa e +1 em testes de ESQUIVA."),
    ("neu_instintiva", "neu", "neu_reflexos", 4, "Reação Instintiva",
     "1x por batalha, sua esquiva ou bloqueio dá certo sem rolar: a esquiva te leva 1 bloco para longe do "
     "atacante; o bloqueio empurra o atacante 1 bloco."),
    # 10.23 (order.txt): the CONTRA-ATAQUE upgrade lives in this perk (it had the least in it); the
    # 10.22 "Contra-Ataque Paciente" is gone (migration 42 moves whoever had it here).
    ("neu_instantanea", "neu", "neu_reflexos", 4, "Resposta Instantânea",
     "Sempre age primeiro na rodada 1 (depois segue a sua iniciativa normal, sem turno duplo). E o seu "
     "CONTRA-ATAQUE espera o erro do oponente: o ataque é comparado à sua defesa passiva (8 + (VIGOR + "
     "TÉCNICA) / 2, sem os bônus de esquiva e bloqueio). Se ele errar, você não leva dano e o contra-ataque "
     "acerta sempre; se ele acertar, você leva o golpe normal e a reação não é gasta."),
    ("neu_expansao", "neu", "neu", 2, "Expansão Cognitiva", "+2 em testes de MENTE."),
    ("neu_processamento", "neu", "neu_expansao", 3, "Processamento Acelerado",
     "Pode reagir 2 vezes por rodada (qualquer tipo de reação, contra o mesmo atacante ou atacantes "
     "diferentes); a segunda reação custa 2 FV."),
    ("neu_percepcao", "neu", "neu_processamento", 4, "Consciência Total",
     "Nunca é pego de surpresa: reage normalmente, sem penalidade, a atacantes escondidos ou invisíveis."),
    ("neu_calculo", "neu", "neu_processamento", 4, "Cálculo Instantâneo",
     "+3 em testes de MENTE e TÉCNICA para resolver problemas, e 1x por batalha +3 numa reação."),
    ("neu_consciencia", "neu", "neu_expansao", 3, "Percepção Ampliada",
     "Enxerga 3 blocos mais longe na névoa de guerra (não revela inimigos escondidos)."),
    ("neu_ampliada", "neu", "neu_consciencia", 4, "Olhos de Águia",
     "Ataques à distância ganham +2 de alcance e você vê inimigos a até 2 blocos mesmo atrás de cobertura."),
    ("neu_multidirecional", "neu", "neu_consciencia", 4, "Leitura de Campo",
     "Você não pode ser flanqueado. 1x por batalha, marca um inimigo que você vê: até o fim da batalha, você "
     "e seus aliados têm +2 no ACERTO contra ele, e a meia cobertura não o protege."),
    # ---------------------------------------------------- Engenharia Celular (suporte)
    ("cel", "cel", None, 1, "Engenharia Celular",
     "Libera a árvore. Como ação, transfere até 5 da sua VIDA para um aliado adjacente."),
    ("cel_regeneracao", "cel", "cel", 2, "Cura Dirigida",
     "Suas curas em aliados curam +2. A transferência de VIDA de Engenharia Celular (raiz) não recebe esse "
     "bônus."),
    ("cel_cicatrizacao", "cel", "cel_regeneracao", 3, "Estabilizar",
     "Como ação, um aliado adjacente com 0 VIDA volta com 1 + MENTE (1x por batalha por aliado)."),
    ("cel_profunda", "cel", "cel_cicatrizacao", 4, "Pulso Regenerativo",
     "1x por batalha, como ação: você e aliados a até 3 blocos recuperam 2d6 + MENTE."),
    ("cel_continua", "cel", "cel_cicatrizacao", 4, "Aura de Regeneração",
     "Uma aura que você liga e desliga na batalha (ação livre); ligada, custa 1d3 FV no início de cada turno "
     "seu. Aliados a até 2 blocos recuperam 1 + metade da sua MENTE de VIDA (mínimo 1) no início do turno "
     "deles. Quando você cura um aliado, também recupera metade desse valor."),
    ("cel_tecidual", "cel", "cel_regeneracao", 3, "Doação de Fôlego",
     "Como ação, gasta 2 FV e dá 1d4 + MENTE de FV a um aliado adjacente."),
    ("cel_orgaos", "cel", "cel_tecidual", 4, "Simbiose",
     "1x por batalha, como ação, liga-se a um aliado até o fim da batalha: metade do dano final que ele "
     "recebe (depois de bloqueio e reduções) vai para você. A sua parte não pode ser bloqueada nem reduzida."),
    ("cel_estrutural", "cel", "cel_tecidual", 4, "Reconstrução",
     "1x por operação, como ação: um aliado derrotado nesta batalha volta com metade da VIDA."),
    ("cel_adaptacao", "cel", "cel", 2, "Toxina Celular",
     "Seus ataques corpo a corpo podem aplicar ENVENENADO por 2 rodadas, gastando 1 FV."),
    ("cel_ambiental", "cel", "cel_adaptacao", 3, "Contágio",
     "O ENVENENADO que os seus ataques causam dura +1 rodada e causa +2 de dano por turno."),
    ("cel_termica", "cel", "cel_ambiental", 4, "Necrose",
     "Inimigos envenenados por você recebem +2 de dano de qualquer ataque."),
    ("cel_atmosferica", "cel", "cel_ambiental", 4, "Nuvem de Esporos",
     "1x por batalha, como ação: área de raio 1 a até 4 blocos, todos ficam ENVENENADOS por 2 rodadas."),
    ("cel_biologica", "cel", "cel_adaptacao", 3, "Purgar",
     "Como ação, remove 1 condição de um aliado adjacente (ou de você)."),
    ("cel_toxinas", "cel", "cel_biologica", 4, "Anticorpos",
     "Você e aliados adjacentes têm +3 em testes contra condições."),
    ("cel_patogenos", "cel", "cel_biologica", 4, "Imunidade Compartilhada",
     "1x por batalha, como ação: um aliado fica imune a novas condições por 2 rodadas."),
)

# Tier IV pays 1 point of this attribute from the player's main ficha
# (order.txt: what took the most operations now costs an attribute). No
# perk raises an attribute or its limit: that is the GM's level-up.
ATTRIBUTE_COST = {
    **{key: "vigor" for key in ("bio_muscular", "bio_osseo", "bio_metabolismo", "bio_eficiencia", "bio_tecidos",
                                "bio_cicatrizacao", "bio_procedimentos", "bio_mutacional")},
    **{key: "nucleo" for key in ("pod_precisao", "pod_multi", "pod_eficiencia", "pod_custo", "pod_concentrada",
                                 "pod_expandida", "pod_aplicacao", "pod_alternativa")},
    **{key: "vigor" for key in ("bsh_resistencia", "bsh_densidade", "bsh_orgaos", "bsh_ambiental",
                                "bsh_hereditario", "bsh_supressao", "bsh_potencial", "bsh_adaptativa")},
    **{key: "tecnica" for key in ("neu_preciso", "neu_simultaneo", "neu_instintiva", "neu_instantanea")},
    **{key: "mente" for key in ("neu_percepcao", "neu_calculo", "neu_ampliada", "neu_multidirecional")},
    **{key: "mente" for key in ("cel_profunda", "cel_continua", "cel_orgaos", "cel_estrutural", "cel_termica",
                                "cel_atmosferica", "cel_toxinas", "cel_patogenos")},
}
TREES = ("bio", "pod", "bsh", "neu", "cel")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def seed_research_nodes(connection):
    """Insert the default nodes that are missing (GM edits are kept).
    (Migration 29 sets the attribute costs.)"""
    for position, (key, tree, parent, tier, name, effect) in enumerate(RESEARCH_NODES):
        connection.execute(
            """INSERT INTO research_nodes(node_key,tree,parent_key,tier,name,effect,data_cost,research_ops,position)
               VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(node_key) DO NOTHING""",
            (key, tree, parent, tier, name, effect, TIER_COST[tier], TIER_OPS[tier], position),
        )


def advance_research(con):
    """An operation closed: every running project moves one step; finished
    ones become DONE and their owner is notified. Returns finished count."""
    finished = 0
    for row in con.execute(
        """SELECT r.user_id,r.node_key,r.ops_left,n.name FROM user_research r
           JOIN research_nodes n ON n.node_key=r.node_key WHERE r.status='ACTIVE'"""
    ).fetchall():
        left = max(0, int(row["ops_left"] or 0) - 1)
        if left > 0:
            con.execute("UPDATE user_research SET ops_left=? WHERE user_id=? AND node_key=?",
                        (left, int(row["user_id"]), row["node_key"]))
            continue
        con.execute(
            "UPDATE user_research SET status='DONE',ops_left=0,completed_at=? WHERE user_id=? AND node_key=?",
            (_now(), int(row["user_id"]), row["node_key"]),
        )
        con.execute(
            "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
            (int(row["user_id"]), "Research complete",
             f"{row['name']} is done. Tell the GM to apply the perk.", "RESEARCH", _now()),
        )
        finished += 1
    return finished


class ResearchService:
    def __init__(self, database):
        self.db = database

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _user(con, user_id):
        row = con.execute("SELECT id,role,active,display_name FROM users WHERE id=?", (int(user_id),)).fetchone()
        if not row or not row["active"]:
            raise PermissionError("Account unavailable.")
        return row

    def _admin(self, con, actor_id):
        row = self._user(con, actor_id)
        if str(row["role"]).upper() not in ("ADMIN", "MOON"):
            raise PermissionError("Only the GM can change research.")
        return row

    @staticmethod
    def _nodes(con):
        return [dict(row) for row in con.execute(
            "SELECT * FROM research_nodes ORDER BY position, node_key"
        ).fetchall()]

    @staticmethod
    def _progress(con, user_id):
        return {row["node_key"]: dict(row) for row in con.execute(
            "SELECT node_key,status,ops_left,data_spent,started_at,completed_at,choice FROM user_research "
            "WHERE user_id=?",
            (int(user_id),),
        ).fetchall()}

    @staticmethod
    def _data_balance(con, user_id):
        row = con.execute("SELECT data_balance FROM user_economy WHERE user_id=?", (int(user_id),)).fetchone()
        return int(row["data_balance"]) if row else 0

    def _main_ficha(self, con, user_id, lock=False):
        """The player's main ficha row (★, else the oldest), or None."""
        user = con.execute("SELECT discord_id FROM users WHERE id=?", (int(user_id),)).fetchone()
        owner = str((user["discord_id"] if user else "") or "").strip()
        if not owner:
            return None
        sql = "SELECT * FROM character_sheets WHERE owner_discord_id=? ORDER BY id"
        if lock and getattr(self.db, "is_postgres", False):
            sql += " FOR UPDATE"
        rows = [dict(row) for row in con.execute(sql, (owner,)).fetchall()]
        for row in rows:
            row["data"] = ficha_data(row["data_json"])
        return next((row for row in rows if row["data"].get("principal")), rows[0] if rows else None)

    @staticmethod
    def attribute_cost(node):
        """The attribute a node also costs ('' = DATA only)."""
        value = str((node or {}).get("attr_cost") or "").strip().lower()
        return value if value in ATTRIBUTES else ""

    @staticmethod
    def block_reason(node, progress, nodes_by_key, data, busy, ficha=None):
        """Why ``node`` can't be started now (None = it can). ``ficha`` is the
        player's main ficha {name, atributos} (None: they have none)."""
        state = progress.get(node["node_key"])
        if state and state["status"] == "DONE":
            return "RESEARCHED"
        if state and state["status"] == "ACTIVE":
            return "IN PROGRESS"
        parent = node.get("parent_key")
        if parent and progress.get(parent, {}).get("status") != "DONE":
            return f"NEEDS {nodes_by_key[parent]['name'].upper()}" if parent in nodes_by_key else "LOCKED"
        if busy:
            return "LAB BUSY (one project at a time)"
        if data < int(node["data_cost"]):
            return f"NEEDS {int(node['data_cost'])} DATA (you have {data})"
        attribute = ResearchService.attribute_cost(node)
        if attribute:
            label = ATTRIBUTE_LABELS[attribute]
            if ficha is None:
                return f"NEEDS 1 {label}: link your Discord and have a main ficha"
            if int(ficha["atributos"].get(attribute, 0)) < 1:
                return f"NEEDS 1 {label} (your main ficha {ficha['name']} has 0)"
        return None

    @staticmethod
    def _ficha_view(row):
        if not row:
            return None
        custom = (row["data"].get("dados") or {}).get("custom") or {}
        # (Intensidade picks one of these PODER dice)
        powers = sorted(name for name, spec in custom.items() if isinstance(spec, dict) and spec.get("categoria") == "poder")
        return {"name": row["name"], "atributos": dict(row["data"]["atributos"]), "poderes": powers}

    @staticmethod
    def _choice_options(kind, ficha):
        """What a node that asks for a choice offers (the PC dialog's list): the four attributes, or the
        main ficha's PODER dice; [] for a node that asks nothing (or a ficha without powers)."""
        if kind == "atributo":
            return [{"value": key, "label": ATTRIBUTE_LABELS[key]} for key in ATTRIBUTES]
        if kind == "poder":
            return [{"value": name, "label": name} for name in (ficha or {}).get("poderes") or []]
        return []

    # ------------------------------------------------------------ reads
    def research_state(self, user_id):
        """Every node with this user's status, plus balance and the running project."""
        with self.db.connect() as con:
            nodes = self._nodes(con)
            progress = self._progress(con, user_id)
            data = self._data_balance(con, user_id)
            ficha = self._ficha_view(self._main_ficha(con, user_id))
        by_key = {node["node_key"]: node for node in nodes}
        active = next((dict(by_key[key], **state) for key, state in progress.items()
                       if state["status"] == "ACTIVE" and key in by_key), None)
        for node in nodes:
            state = progress.get(node["node_key"], {})
            node["status"] = state.get("status") or "OPEN"
            node["ops_left"] = state.get("ops_left")
            node["choice"] = state.get("choice") or ""
            node["attr_cost"] = self.attribute_cost(node)
            node["reason"] = self.block_reason(node, progress, by_key, data, active is not None, ficha)
            node["needs_choice"] = needs_choice(node["node_key"]) or None
            node["choice_options"] = self._choice_options(node["needs_choice"], ficha)
            parent = node.get("parent_key")
            if node["status"] == "OPEN" and parent and progress.get(parent, {}).get("status") != "DONE":
                node["status"] = "LOCKED"
        done = sum(1 for node in nodes if node["status"] == "DONE")
        return {"nodes": nodes, "data": data, "active": active, "done": done, "total": len(nodes),
                "ficha": ficha}

    def researched_perks(self, viewer_id):
        """GM view: every player's finished research (to apply the perks)."""
        with self.db.connect() as con:
            self._admin(con, viewer_id)
            return [dict(row) for row in con.execute(
                """SELECT u.id AS user_id,u.display_name,n.name,n.tier,n.effect,n.tree,n.node_key,r.status,r.ops_left,
                          r.completed_at
                   FROM user_research r JOIN users u ON u.id=r.user_id
                   JOIN research_nodes n ON n.node_key=r.node_key
                   ORDER BY u.display_name, r.status, n.position"""
            ).fetchall()]

    # ------------------------------------------------------------ player actions
    def _unlocked(self, con, user_id, node_key, choice):
        """A node became DONE: the perks go onto the main ficha, and a
        one-time gain (+1 ponto de poder) is given now. Returns a note for the
        notification ('' when nothing to say)."""
        sync_user_perks(con, user_id)              # the cap goes up before the point
        points = one_time_grants(node_key, choice)
        if not points:
            return ""
        user = con.execute("SELECT discord_id FROM users WHERE id=?", (int(user_id),)).fetchone()
        sheet = main_sheet(con, user["discord_id"] if user else None, lock=True,
                           is_postgres=getattr(self.db, "is_postgres", False))
        if sheet is None:
            return " No main ficha to give its bonus to: ask the GM."
        data = sheet["data"]
        total_cap, _per = power_caps(data)
        data["pontos_poder"] = min(total_cap, int(data["pontos_poder"]) + points)
        write_sheet(con, sheet, normalize_ficha(data), "RESEARCH")
        return f" {sheet['name']}: +{points} ponto(s) de poder."

    def start_research(self, user_id, node_key, choice=None):
        """Unlock a node now. ``choice``: the attribute a node like
        Aprimoramento Hereditário asks for."""
        with self.db.connect() as con:
            self._user(con, user_id)
            self.db.lock_user_economy(con, user_id)
            nodes = self._nodes(con)
            by_key = {node["node_key"]: node for node in nodes}
            node = by_key.get(str(node_key))
            if node is None:
                raise ValueError("That research does not exist.")
            progress = self._progress(con, user_id)
            busy = any(state["status"] == "ACTIVE" for state in progress.values())
            data = self._data_balance(con, user_id)
            attribute = self.attribute_cost(node)
            sheet = self._main_ficha(con, user_id, lock=True) if attribute else None
            reason = self.block_reason(node, progress, by_key, data, busy, self._ficha_view(sheet))
            if reason:
                raise ValueError(f"{node['name']}: {reason}.")
            choice = str(choice or "").strip().lower()
            if needs_choice(node["node_key"]) == "atributo" and choice not in ATTRIBUTES:
                raise ValueError(f"{node['name']}: pick the attribute (VIGOR, TÉCNICA, MENTE or NÚCLEO).")
            if needs_choice(node["node_key"]) == "poder" and not 0 < len(choice) <= 30:
                raise ValueError(f"{node['name']}: pick the power (one of your PODER dice).")
            if not needs_choice(node["node_key"]):
                choice = ""
            if attribute:
                # The capstone's price: 1 point of its attribute off the main ficha.
                ficha = spend_attribute(sheet["data"], attribute)
                con.execute(
                    "UPDATE character_sheets SET data_json=?, version=version+1, updated_at=?, updated_by=? "
                    "WHERE id=?",
                    (json.dumps(ficha, ensure_ascii=False), _now(), f"RESEARCH:{node['name']}"[:80],
                     int(sheet["id"])),
                )
            cost = int(node["data_cost"])
            if cost:
                con.execute("UPDATE user_economy SET data_balance=data_balance-?,updated_at=? WHERE user_id=?",
                            (cost, _now(), int(user_id)))
                con.execute(
                    "INSERT INTO economy_ledger(user_id,currency,amount,reason,created_at) VALUES(?,?,?,?,?)",
                    (int(user_id), "DATA", -cost, f"Research: {node['name']}", _now()),
                )
            ops = int(node["research_ops"])
            status = "ACTIVE" if ops > 0 else "DONE"
            con.execute(
                """INSERT INTO user_research(user_id,node_key,status,ops_left,data_spent,started_at,completed_at,
                                            choice)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (int(user_id), node["node_key"], status, ops, cost, _now(), None if ops else _now(), choice),
            )
            if not ops:
                paid = f" {sheet['name']} paid 1 {ATTRIBUTE_LABELS[attribute]}." if attribute else ""
                gained = self._unlocked(con, user_id, node["node_key"], choice)
                con.execute(
                    "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                    (int(user_id), "Research complete", f"{node['name']} is done.{paid}{gained}", "RESEARCH",
                     _now()),
                )
            return status

    # ------------------------------------------------------------ GM
    def save_node(self, node_key, name, effect, data_cost, actor_id, attr_cost=""):
        """GM: a node's name, perk, DATA cost and attribute cost ('' = none)."""
        name = " ".join(str(name or "").split())
        effect = str(effect or "").strip()
        if not name or len(name) > 80:
            raise ValueError("Give the research a name (max 80 characters).")
        if len(effect) > 500:
            raise ValueError("The perk text can have at most 500 characters.")
        data_cost = int(data_cost)
        if not 0 <= data_cost <= MAX_COST:
            raise ValueError(f"Cost 0-{MAX_COST} DATA.")
        attr_cost = str(attr_cost or "").strip().lower()
        if attr_cost and attr_cost not in ATTRIBUTES:
            raise ValueError("The attribute cost must be VIGOR, TÉCNICA, MENTE, NÚCLEO or none.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            updated = con.execute(
                "UPDATE research_nodes SET name=?,effect=?,data_cost=?,research_ops=0,attr_cost=? WHERE node_key=?",
                (name, effect, data_cost, attr_cost, str(node_key)),
            )
            if not getattr(updated, "rowcount", 1):
                raise ValueError("That research does not exist.")

    def set_choice(self, user_id, node_key, choice, actor_id=None):
        """10.19: pick what a researched node asks for when it has none yet
        (Intensidade researched before 10.19: which PODER die). The GM may
        change it any time. The perks on the ficha follow."""
        choice = str(choice or "").strip().lower()
        if needs_choice(node_key) != "poder":
            raise ValueError("That research doesn't ask for a choice here.")
        if not 0 < len(choice) <= 30:
            raise ValueError("Pick the power (one of your PODER dice).")
        with self.db.connect() as con:
            if actor_id is not None and int(actor_id) != int(user_id):
                self._admin(con, actor_id)
            row = con.execute("SELECT status, choice FROM user_research WHERE user_id=? AND node_key=?",
                              (int(user_id), str(node_key))).fetchone()
            if not row or row["status"] != "DONE":
                raise ValueError("Research it first.")
            if row["choice"] and (actor_id is None or int(actor_id) == int(user_id)):
                raise ValueError("Already picked: only the GM can change it.")
            con.execute("UPDATE user_research SET choice=? WHERE user_id=? AND node_key=?",
                        (choice, int(user_id), str(node_key)))
            sync_user_perks(con, user_id, "RESEARCH CHOICE")
        return choice

    def grant_research(self, user_id, node_key, actor_id, choice=None):
        """GM: mark a node DONE for a player (no cost; parents too). A
        one-time gain is given like when the player researches it."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._user(con, user_id)
            by_key = {node["node_key"]: node for node in self._nodes(con)}
            key = str(node_key)
            if key not in by_key:
                raise ValueError("That research does not exist.")
            choice = str(choice or "").strip().lower()
            if needs_choice(key) == "atributo" and choice not in ATTRIBUTES:
                raise ValueError(f"{by_key[key]['name']}: pick the attribute.")
            if needs_choice(key) == "poder" and not 0 < len(choice) <= 30:
                raise ValueError(f"{by_key[key]['name']}: pick the power (one of your PODER dice).")
            chain = []
            while key:
                chain.append(key)
                key = by_key[key].get("parent_key")
            done = {state_key for state_key, state in self._progress(con, user_id).items()
                    if state["status"] == "DONE"}
            for key in reversed(chain):             # root first: caps before gains
                picked = choice if key == str(node_key) and needs_choice(key) else ""
                con.execute(
                    """INSERT INTO user_research(user_id,node_key,status,ops_left,data_spent,started_at,completed_at,
                                                choice)
                       VALUES(?,?,'DONE',0,0,?,?,?) ON CONFLICT(user_id,node_key)
                       DO UPDATE SET status='DONE',ops_left=0,completed_at=excluded.completed_at""",
                    (int(user_id), key, _now(), _now(), picked),
                )
                if key not in done:
                    self._unlocked(con, user_id, key, picked)
            sync_user_perks(con, user_id)

    def revoke_research(self, user_id, node_key, actor_id):
        """GM: remove a node and everything researched under it (no refund)."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            nodes = self._nodes(con)
            removed = {str(node_key)}
            changed = True
            while changed:
                changed = False
                for node in nodes:
                    if node.get("parent_key") in removed and node["node_key"] not in removed:
                        removed.add(node["node_key"])
                        changed = True
            placeholders = ",".join("?" for _ in removed)
            con.execute(f"DELETE FROM user_research WHERE user_id=? AND node_key IN ({placeholders})",
                        (int(user_id), *sorted(removed)))
            # The perks leave the ficha (attribute points it gave stay: the GM
            # lowers them by hand if they should go too).
            sync_user_perks(con, user_id)

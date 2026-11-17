"""RESEARCH: a personal tech tree paid with DATA.

Five trees (from the GM's canvas), all with the same shape so none is
better than another: a root (tier 1), two branches (tier 2), four
specialisations (tier 3) and eight capstones (tier 4). A node needs its
parent researched. Each player runs ONE project at a time: paying the
DATA starts it, and it finishes when enough operations close (the lab works
whether or not the player went on that operation, so nobody falls behind
for missing a session). Tier 1 is instant.

The perks are written as game rules for the GM to apply (VIDA/FV are
recomputed from the attributes by the app and the bot, so they are not
written into the fichas automatically). The GM can edit any node.
"""
from __future__ import annotations

from datetime import datetime, timezone

TIER_COST = {1: 1, 2: 2, 3: 3, 4: 4}     # DATA
TIER_OPS = {1: 0, 2: 1, 3: 1, 4: 2}      # operations until done (0 = instant)
TIER_LABELS = {1: "I", 2: "II", 3: "III", 4: "IV"}
MAX_COST = 50
MAX_OPS = 10
CANCEL_REFUND = 0.5

# (key, tree, parent, tier, name, perk). Order = display order.
RESEARCH_NODES = (
    # ---------------------------------------------------- Bioengenharia
    ("bio", "bio", None, 1, "Bioengenharia Experimental", "Libera a árvore. +1 VIDA máxima."),
    ("bio_cadeira", "bio", "bio", 2, "Cadeira de Melhorias", "+2 VIDA máxima."),
    ("bio_estrutural", "bio", "bio_cadeira", 3, "Aprimoramento Estrutural",
     "+1 em testes de VIGOR para resistir a impactos, quedas e empurrões."),
    ("bio_muscular", "bio", "bio_estrutural", 4, "Fortalecimento Muscular", "+1 VIGOR (máx. 20)."),
    ("bio_osseo", "bio", "bio_estrutural", 4, "Reforço Ósseo",
     "O primeiro dano recebido em cada batalha é reduzido em 4."),
    ("bio_otimizacao", "bio", "bio_cadeira", 3, "Otimização Biológica", "+1 MOVIMENTO (blocos por turno)."),
    ("bio_metabolismo", "bio", "bio_otimizacao", 4, "Metabolismo Otimizado", "+4 FV máxima."),
    ("bio_eficiencia", "bio", "bio_otimizacao", 4, "Eficiência Regenerativa",
     "Ao fim de cada batalha, recupera VIDA igual ao seu VIGOR."),
    ("bio_estabilizacao", "bio", "bio", 2, "Estabilização Pós-Procedimento", "+2 FV máxima."),
    ("bio_recuperacao", "bio", "bio_estabilizacao", 3, "Recuperação Acelerada",
     "Ao fim de cada batalha, recupera 2 VIDA."),
    ("bio_tecidos", "bio", "bio_recuperacao", 4, "Regeneração de Tecidos",
     "Uma vez por batalha, como ação: recupera 1d6 + VIGOR de VIDA."),
    ("bio_cicatrizacao", "bio", "bio_recuperacao", 4, "Cicatrização Profunda",
     "Uma vez por operação, ao cair a 0 VIDA fica com 1."),
    ("bio_tolerancia", "bio", "bio_estabilizacao", 3, "Tolerância Experimental",
     "+1 em testes para resistir a condições (atordoado, envenenado...)."),
    ("bio_procedimentos", "bio", "bio_tolerancia", 4, "Resistência a Procedimentos",
     "Condições negativas duram 1 rodada a menos (mínimo 1)."),
    ("bio_mutacional", "bio", "bio_tolerancia", 4, "Estabilidade Mutacional", "+1 NÚCLEO (máx. 20)."),
    # ---------------------------------------------------- Poderes
    ("pod", "pod", None, 1, "Evolução e Manifestação de Poderes", "Libera a árvore. +1 FV máxima."),
    ("pod_compreensao", "pod", "pod", 2, "Compreensão da Manifestação", "+1 em rolagens de ataque com poderes."),
    ("pod_controle", "pod", "pod_compreensao", 3, "Controle Refinado",
     "+2 de alcance em ataques de poder."),
    ("pod_precisao", "pod", "pod_controle", 4, "Precisão Sobrenatural",
     "+2 em rolagens de ataque com poderes (substitui o +1)."),
    ("pod_multi", "pod", "pod_controle", 4, "Multimanifestação",
     "Uma vez por batalha, usa dois poderes no mesmo turno."),
    ("pod_desperdicio", "pod", "pod_compreensao", 3, "Redução de Desperdício",
     "Poderes custam 1 FV a menos (mínimo 1)."),
    ("pod_eficiencia", "pod", "pod_desperdicio", 4, "Eficiência de Poder",
     "Uma vez por batalha, um poder não custa FV."),
    ("pod_custo", "pod", "pod_desperdicio", 4, "Redução de Custo",
     "Poderes custam 2 FV a menos (mínimo 1; substitui o 1)."),
    ("pod_estimulo", "pod", "pod", 2, "Estímulo Evolutivo", "+1 no dano de poderes."),
    ("pod_amplificacao", "pod", "pod_estimulo", 3, "Amplificação de Poder",
     "+2 no dano de poderes (substitui o +1)."),
    ("pod_concentrada", "pod", "pod_amplificacao", 4, "Potência Concentrada",
     "Ataques de poder contra um único alvo causam +1d6 de dano."),
    ("pod_expandida", "pod", "pod_amplificacao", 4, "Potência Expandida",
     "Ataques de poder em área ganham +1 de raio."),
    ("pod_expansao", "pod", "pod_estimulo", 3, "Expansão de Manifestação",
     "+1 ponto de poder (pode passar o NÚCLEO em 1)."),
    ("pod_aplicacao", "pod", "pod_expansao", 4, "Nova Aplicação",
     "Um novo uso para o seu poder, combinado com o mestre."),
    ("pod_alternativa", "pod", "pod_expansao", 4, "Manifestação Alternativa",
     "Uma segunda forma de manifestar o poder, combinada com o mestre."),
    # ---------------------------------------------------- Biologia
    ("bsh", "bsh", None, 1, "Biologia Sobre-Humana", "Libera a árvore. +1 VIDA máxima."),
    ("bsh_anatomia", "bsh", "bsh", 2, "Anatomia Sobre-Humana", "+2 VIDA máxima."),
    ("bsh_reforco", "bsh", "bsh_anatomia", 3, "Reforço Corporal", "Todo dano físico recebido é reduzido em 1."),
    ("bsh_resistencia", "bsh", "bsh_reforco", 4, "Resistência Física", "+1 VIGOR (máx. 20)."),
    ("bsh_densidade", "bsh", "bsh_reforco", 4, "Densidade Corporal",
     "Todo dano físico recebido é reduzido em 2 (substitui o 1)."),
    ("bsh_adaptacao", "bsh", "bsh_anatomia", 3, "Adaptação Orgânica",
     "+1 em testes contra o ambiente (frio, calor, fome, cansaço)."),
    ("bsh_orgaos", "bsh", "bsh_adaptacao", 4, "Órgãos Adaptados",
     "Imune a venenos comuns e gases (como uma Máscara de Gás permanente)."),
    ("bsh_ambiental", "bsh", "bsh_adaptacao", 4, "Tolerância Ambiental",
     "Ignora penalidades de ambiente: escuro, fumaça, chuva."),
    ("bsh_genetica", "bsh", "bsh", 2, "Genética Sobre-Humana", "+2 FV máxima."),
    ("bsh_selecao", "bsh", "bsh_genetica", 3, "Seleção Genética",
     "Uma vez por operação, rerrola um teste de atributo."),
    ("bsh_hereditario", "bsh", "bsh_selecao", 4, "Aprimoramento Hereditário",
     "+1 em um atributo à escolha (máx. 20)."),
    ("bsh_supressao", "bsh", "bsh_selecao", 4, "Supressão de Características Negativas",
     "Imune a uma condição à escolha (definida ao concluir a pesquisa)."),
    ("bsh_expressao", "bsh", "bsh_genetica", 3, "Expressão Genética",
     "+1 em testes do seu atributo mais alto."),
    ("bsh_potencial", "bsh", "bsh_expressao", 4, "Ativação de Potencial",
     "Uma vez por batalha, +3 numa rolagem depois de ver o resultado."),
    ("bsh_adaptativa", "bsh", "bsh_expressao", 4, "Expressão Adaptativa",
     "+1 MOVIMENTO e +1 em testes de esquiva."),
    # ---------------------------------------------------- Neurobiologia
    ("neu", "neu", None, 1, "Neurobiologia e Consciência", "Libera a árvore. +1 FV máxima."),
    ("neu_interface", "neu", "neu", 2, "Interface Neural", "+1 em testes de TÉCNICA."),
    ("neu_controle", "neu", "neu_interface", 3, "Controle Neural",
     "+1 em rolagens com armas e itens do Arsenal."),
    ("neu_preciso", "neu", "neu_controle", 4, "Controle Preciso", "+2 em ataques à distância."),
    ("neu_simultaneo", "neu", "neu_controle", 4, "Controle Simultâneo",
     "Pode usar dois itens do Arsenal no mesmo turno."),
    ("neu_reflexos", "neu", "neu_interface", 3, "Reflexos Aprimorados", "+2 na iniciativa."),
    ("neu_instintiva", "neu", "neu_reflexos", 4, "Reação Instintiva",
     "Uma vez por rodada, ao ser atacado, move 1 bloco antes do ataque."),
    ("neu_instantanea", "neu", "neu_reflexos", 4, "Resposta Instantânea",
     "Sempre age primeiro na primeira rodada de cada batalha."),
    ("neu_expansao", "neu", "neu", 2, "Expansão Cognitiva", "+1 em testes de MENTE."),
    ("neu_processamento", "neu", "neu_expansao", 3, "Processamento Acelerado",
     "Uma vez por batalha, uma ação extra que não seja ataque."),
    ("neu_percepcao", "neu", "neu_processamento", 4, "Percepção Acelerada",
     "Enxerga 1 bloco mais longe na névoa de guerra."),
    ("neu_calculo", "neu", "neu_processamento", 4, "Cálculo Instantâneo",
     "+2 em testes de MENTE e TÉCNICA para resolver problemas."),
    ("neu_consciencia", "neu", "neu_expansao", 3, "Consciência Expandida", "Nunca é pego de surpresa."),
    ("neu_ampliada", "neu", "neu_consciencia", 4, "Percepção Ampliada",
     "Percebe inimigos escondidos a até 3 blocos."),
    ("neu_multidirecional", "neu", "neu_consciencia", 4, "Consciência Multidirecional",
     "Não sofre penalidade por ataques pelas costas ou flanqueado."),
    # ---------------------------------------------------- Engenharia Celular
    ("cel", "cel", None, 1, "Engenharia Celular", "Libera a árvore. +1 VIDA máxima."),
    ("cel_regeneracao", "cel", "cel", 2, "Regeneração Celular", "Ao fim de cada batalha, recupera 2 VIDA."),
    ("cel_cicatrizacao", "cel", "cel_regeneracao", 3, "Cicatrização Acelerada",
     "Ao fim de cada batalha, recupera 4 VIDA (substitui o 2)."),
    ("cel_profunda", "cel", "cel_cicatrizacao", 4, "Regeneração Profunda",
     "Uma vez por batalha, como ação: recupera 2d6 VIDA."),
    ("cel_continua", "cel", "cel_cicatrizacao", 4, "Regeneração Contínua",
     "Recupera 1 VIDA no início de cada turno seu."),
    ("cel_tecidual", "cel", "cel_regeneracao", 3, "Reconstrução Tecidual",
     "Ferimentos graves saram uma operação mais cedo."),
    ("cel_orgaos", "cel", "cel_tecidual", 4, "Regeneração de Órgãos",
     "Uma vez por operação, ao cair a 0 VIDA volta com 1."),
    ("cel_estrutural", "cel", "cel_tecidual", 4, "Regeneração Estrutural", "+4 VIDA máxima."),
    ("cel_adaptacao", "cel", "cel", 2, "Adaptação Celular", "+1 em testes contra venenos e doenças."),
    ("cel_ambiental", "cel", "cel_adaptacao", 3, "Resistência Ambiental",
     "Dano de fogo, frio e eletricidade reduzido em 2."),
    ("cel_termica", "cel", "cel_ambiental", 4, "Resistência Térmica", "Imune a fogo e frio comuns."),
    ("cel_atmosferica", "cel", "cel_ambiental", 4, "Adaptação Atmosférica",
     "Respira em qualquer ambiente: fumaça, gás, debaixo d'água."),
    ("cel_biologica", "cel", "cel_adaptacao", 3, "Resistência Biológica",
     "+2 em testes contra venenos e doenças (substitui o +1)."),
    ("cel_toxinas", "cel", "cel_biologica", 4, "Resistência a Toxinas", "Imune a venenos."),
    ("cel_patogenos", "cel", "cel_biologica", 4, "Resistência a Patógenos", "Imune a doenças e infecções."),
)
TREES = ("bio", "pod", "bsh", "neu", "cel")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def seed_research_nodes(connection):
    """Insert the default nodes that are missing (GM edits are kept)."""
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
            "SELECT node_key,status,ops_left,data_spent,started_at,completed_at FROM user_research WHERE user_id=?",
            (int(user_id),),
        ).fetchall()}

    @staticmethod
    def _data_balance(con, user_id):
        row = con.execute("SELECT data_balance FROM user_economy WHERE user_id=?", (int(user_id),)).fetchone()
        return int(row["data_balance"]) if row else 0

    @staticmethod
    def block_reason(node, progress, nodes_by_key, data, busy):
        """Why ``node`` can't be started now (None = it can)."""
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
        return None

    # ------------------------------------------------------------ reads
    def research_state(self, user_id):
        """Every node with this user's status, plus balance and the running project."""
        with self.db.connect() as con:
            nodes = self._nodes(con)
            progress = self._progress(con, user_id)
            data = self._data_balance(con, user_id)
        by_key = {node["node_key"]: node for node in nodes}
        active = next((dict(by_key[key], **state) for key, state in progress.items()
                       if state["status"] == "ACTIVE" and key in by_key), None)
        for node in nodes:
            state = progress.get(node["node_key"], {})
            node["status"] = state.get("status") or "OPEN"
            node["ops_left"] = state.get("ops_left")
            node["reason"] = self.block_reason(node, progress, by_key, data, active is not None)
            parent = node.get("parent_key")
            if node["status"] == "OPEN" and parent and progress.get(parent, {}).get("status") != "DONE":
                node["status"] = "LOCKED"
        done = sum(1 for node in nodes if node["status"] == "DONE")
        return {"nodes": nodes, "data": data, "active": active, "done": done, "total": len(nodes)}

    def researched_perks(self, viewer_id):
        """GM view: every player's finished research (to apply the perks)."""
        with self.db.connect() as con:
            self._admin(con, viewer_id)
            return [dict(row) for row in con.execute(
                """SELECT u.id AS user_id,u.display_name,n.name,n.tier,n.effect,n.tree,r.status,r.ops_left,
                          r.completed_at
                   FROM user_research r JOIN users u ON u.id=r.user_id
                   JOIN research_nodes n ON n.node_key=r.node_key
                   ORDER BY u.display_name, r.status, n.position"""
            ).fetchall()]

    # ------------------------------------------------------------ player actions
    def start_research(self, user_id, node_key):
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
            reason = self.block_reason(node, progress, by_key, data, busy)
            if reason:
                raise ValueError(f"{node['name']}: {reason}.")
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
                """INSERT INTO user_research(user_id,node_key,status,ops_left,data_spent,started_at,completed_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (int(user_id), node["node_key"], status, ops, cost, _now(), None if ops else _now()),
            )
            if not ops:
                con.execute(
                    "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                    (int(user_id), "Research complete",
                     f"{node['name']} is done. Tell the GM to apply the perk.", "RESEARCH", _now()),
                )
            return status

    def cancel_research(self, user_id):
        """Stop the running project; half of its DATA comes back (rounded down)."""
        with self.db.connect() as con:
            self._user(con, user_id)
            self.db.lock_user_economy(con, user_id)
            row = con.execute(
                """SELECT r.node_key,r.data_spent,n.name FROM user_research r
                   JOIN research_nodes n ON n.node_key=r.node_key
                   WHERE r.user_id=? AND r.status='ACTIVE'""", (int(user_id),)
            ).fetchone()
            if not row:
                raise ValueError("No research is running.")
            refund = int(int(row["data_spent"] or 0) * CANCEL_REFUND)
            # Refund only what THIS call removed (a second click finds nothing).
            removed = con.execute(
                "DELETE FROM user_research WHERE user_id=? AND node_key=? AND status='ACTIVE' RETURNING node_key",
                (int(user_id), row["node_key"]),
            ).fetchone()
            if not removed:
                raise ValueError("No research is running.")
            if refund:
                con.execute("UPDATE user_economy SET data_balance=data_balance+?,updated_at=? WHERE user_id=?",
                            (refund, _now(), int(user_id)))
                con.execute(
                    "INSERT INTO economy_ledger(user_id,currency,amount,reason,created_at) VALUES(?,?,?,?,?)",
                    (int(user_id), "DATA", refund, f"Research cancelled: {row['name']}", _now()),
                )
            return refund

    # ------------------------------------------------------------ GM
    def save_node(self, node_key, name, effect, data_cost, research_ops, actor_id):
        name = " ".join(str(name or "").split())
        effect = str(effect or "").strip()
        if not name or len(name) > 80:
            raise ValueError("Give the research a name (max 80 characters).")
        if len(effect) > 500:
            raise ValueError("The perk text can have at most 500 characters.")
        data_cost, research_ops = int(data_cost), int(research_ops)
        if not 0 <= data_cost <= MAX_COST or not 0 <= research_ops <= MAX_OPS:
            raise ValueError(f"Cost 0-{MAX_COST} DATA, time 0-{MAX_OPS} operations.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            updated = con.execute(
                "UPDATE research_nodes SET name=?,effect=?,data_cost=?,research_ops=? WHERE node_key=?",
                (name, effect, data_cost, research_ops, str(node_key)),
            )
            if not getattr(updated, "rowcount", 1):
                raise ValueError("That research does not exist.")

    def grant_research(self, user_id, node_key, actor_id):
        """GM: mark a node DONE for a player (no cost; parents too)."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._user(con, user_id)
            by_key = {node["node_key"]: node for node in self._nodes(con)}
            key = str(node_key)
            if key not in by_key:
                raise ValueError("That research does not exist.")
            chain = []
            while key:
                chain.append(key)
                key = by_key[key].get("parent_key")
            for key in chain:
                con.execute(
                    """INSERT INTO user_research(user_id,node_key,status,ops_left,data_spent,started_at,completed_at)
                       VALUES(?,?,'DONE',0,0,?,?) ON CONFLICT(user_id,node_key)
                       DO UPDATE SET status='DONE',ops_left=0,completed_at=excluded.completed_at""",
                    (int(user_id), key, _now(), _now()),
                )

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

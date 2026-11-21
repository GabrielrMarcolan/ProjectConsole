"""10.15: the players' perk review (order.txt) — new texts, new rules and
migration 36 (texts only where the GM never edited them, ficha perks
worked out again, ENVENENADO takes 2 VIDA per turn)."""
import json
import random
import tempfile
import unittest
from pathlib import Path

from app.battle import BattleService
from app.database import LSHDatabase
from app.fichas import SheetService
from app.migrations import POISON_CONDITION, _perk_review
from app.operations import OperationService
from app.perks import AUTO, PEDIDO, perk_of, perk_totals, summary, use_limit
from app.research import RESEARCH_NODES, ResearchService
from app.research_texts_1014 import TEXTS_10_14

OperationService.require_mission = False
NODES = {key: (name, effect) for key, _tree, _parent, _tier, name, effect in RESEARCH_NODES}


class PerkTableTests(unittest.TestCase):
    def test_types_and_uses_follow_the_review(self):
        self.assertEqual(NODES["neu_multidirecional"][0], "Leitura de Campo")
        self.assertEqual(perk_of("bio_osseo")["tipo"], AUTO)                 # 10.16: the player's button
        self.assertEqual(use_limit("bio_osseo"), "batalha")
        self.assertEqual(perk_of("bsh_adaptacao")["tipo"], AUTO)
        self.assertTrue(perk_of("bsh_adaptacao").get("pedido"))          # the +3 vs the environment
        self.assertEqual(use_limit("neu_multidirecional"), "batalha")    # the mark
        self.assertEqual(perk_of("neu_controle")["efeito"]["dano_arma"], 2)
        # 10.16: an attack that poisons records who poisoned whom: Contágio / Necrose are automatic.
        self.assertEqual((perk_of("cel_ambiental")["tipo"], perk_of("cel_termica")["tipo"]), (AUTO, AUTO))

    def test_eficiencia_no_longer_replaces_recuperacao(self):
        totals = perk_totals([("bio_recuperacao", ""), ("bio_eficiencia", "")])
        self.assertEqual(totals["cura_fim"], [2, "2d4+VIGOR*2"])
        self.assertTrue(totals["cura_recebida"] and totals["fv_fim"])
        self.assertNotIn("substitui", NODES["bio_eficiencia"][1])
        self.assertIn("metade da FV", summary(totals))

    def test_every_changed_text_is_frozen_for_the_migration(self):
        for key, old in TEXTS_10_14.items():
            self.assertIn(key, NODES)
        changed = [key for key, old in TEXTS_10_14.items() if NODES[key] != old]
        self.assertEqual(len(changed), len(TEXTS_10_14))                 # every frozen one really changed


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "m.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.kai = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.kai, "42", self.gm)
        self.sheet = self.sheets.create_sheet("Kai", 2, 2, 2, 2, self.kai)
        ResearchService(self.db).grant_research(self.kai, "bio_otimizacao", self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def test_texts_gm_edits_ficha_perks_and_poison(self):
        with self.db.connect() as con:
            # A 10.14 database: the old texts, a GM edit, and a ficha with the old Reforço Ósseo stored.
            for key, (name, effect) in TEXTS_10_14.items():
                con.execute("UPDATE research_nodes SET name=?, effect=? WHERE node_key=?", (name, effect, key))
            con.execute("UPDATE research_nodes SET effect='Texto do mestre.' WHERE node_key='neu_controle'")
            con.execute("DELETE FROM battle_condition_types WHERE name='ENVENENADO'")
            row = con.execute("SELECT data_json FROM character_sheets WHERE id=?", (self.sheet,)).fetchone()
            data = json.loads(row["data_json"])
            data["pesquisa"] = {"movimento": 1, "primeiro_dano": 5}
            con.execute("UPDATE character_sheets SET data_json=? WHERE id=?", (json.dumps(data), self.sheet))
            _perk_review(con, False)
            nodes = {r["node_key"]: (r["name"], r["effect"]) for r in con.execute(
                "SELECT node_key, name, effect FROM research_nodes").fetchall()}
            poison = con.execute("SELECT config_json FROM battle_condition_types WHERE name='ENVENENADO'").fetchone()
        self.assertEqual(nodes["neu_multidirecional"], NODES["neu_multidirecional"])
        self.assertEqual(nodes["bio_osseo"], NODES["bio_osseo"])
        self.assertEqual(nodes["neu_controle"][1], "Texto do mestre.")          # the GM's edit is kept
        self.assertEqual(json.loads(poison["config_json"])["fixo"], 2)
        pesquisa = self.sheets.get_sheet(self.sheet, self.gm)["data"]["pesquisa"]
        self.assertNotIn("primeiro_dano", pesquisa)                             # worked out again
        self.assertEqual(pesquisa["movimento"], 1)

    def test_a_gm_made_envenenado_is_kept(self):
        with self.db.connect() as con:
            con.execute("UPDATE battle_condition_types SET config_json=? WHERE name='ENVENENADO'",
                        (json.dumps({**POISON_CONDITION, "fixo": 5}),))
            _perk_review(con, False)
            rows = con.execute("SELECT config_json FROM battle_condition_types WHERE name='ENVENENADO'").fetchall()
        self.assertEqual([json.loads(row["config_json"])["fixo"] for row in rows], [5])

    def test_a_fresh_database_has_the_new_texts_and_the_poison(self):
        with self.db.connect() as con:
            name = con.execute("SELECT name FROM research_nodes WHERE node_key='neu_multidirecional'").fetchone()[0]
            poison = con.execute("SELECT COUNT(*) FROM battle_condition_types WHERE name='ENVENENADO'").fetchone()[0]
        self.assertEqual((name, poison), ("Leitura de Campo", 1))


class PoisonInBattleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "p.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        kai = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        OperationService(self.db).start_operation("Op", [kai], self.gm)
        self.battle = BattleService(self.db, rng=random.Random(1))

    def tearDown(self):
        self.temp.cleanup()

    def test_envenenado_takes_2_vida_at_the_start_of_its_turn(self):
        session = self.battle.create_session("Docas", 8, 8, self.gm)
        thug = self.battle.add_pin(session, "ENEMY", "Thug", self.gm, max_hp=20, preset_initiative=10, x=1, y=1)
        self.battle.add_pin(session, "ENEMY", "Brute", self.gm, max_hp=20, preset_initiative=5, x=5, y=5)
        self.battle.start_battle(session, self.gm)
        self.battle.add_condition(thug, "ENVENENADO", 2, self.gm)
        state = self.battle.session_state(session, self.gm)
        self.assertEqual(state["session"]["turn_pin_id"], thug)
        self.battle.next_turn(session, self.gm)                 # Brute
        self.battle.next_turn(session, self.gm)                 # Thug again: poison ticks
        pin = next(p for p in self.battle.session_state(session, self.gm)["pins"] if p["id"] == thug)
        self.assertEqual(pin["hp"], 18)


if __name__ == "__main__":
    unittest.main()

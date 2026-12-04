import tempfile
import unittest
from collections import Counter
from pathlib import Path

from app.database import LSHDatabase
from app.migrations import suggested_arsenal_price
from app.operations import OperationService
from app.fichas import SheetService
from app.migrations import _instant_research_and_perks
from app.research import ATTRIBUTE_COST, RESEARCH_NODES, TIER_COST, TREES, ResearchService
from app.research_texts_1012 import TEXTS_10_12

OperationService.require_mission = False



EXTRA_CAPSTONES = set()          # 10.23: Contra-Ataque Paciente went into Resposta Instantânea

class ResearchTreeShapeTests(unittest.TestCase):
    def test_the_counter_upgrade_lives_in_resposta_instantanea(self):
        self.assertFalse(any(node[0] == "neu_paciente" for node in RESEARCH_NODES))
        node = next(node for node in RESEARCH_NODES if node[0] == "neu_instantanea")
        self.assertIn("CONTRA-ATAQUE", node[5])
        from app.perks import perk_of
        self.assertEqual(perk_of("neu_instantanea")["efeito"], {"sempre_primeiro": True, "contra_paciente": True})

    def test_every_tree_has_the_same_shape_and_price(self):
        by_key = {node[0]: node for node in RESEARCH_NODES}
        self.assertEqual(len(by_key), len(RESEARCH_NODES), "duplicate keys")
        for tree in TREES:
            # 10.22 (order.txt): Contra-Ataque Paciente is one capstone more (Reflexos Aprimorados has 3).
            nodes = [node for node in RESEARCH_NODES if node[1] == tree and node[0] not in EXTRA_CAPSTONES]
            self.assertEqual(Counter(node[3] for node in nodes), {1: 1, 2: 2, 3: 4, 4: 8}, tree)
            self.assertEqual(sum(TIER_COST[node[3]] for node in nodes), 49)
            for key, node_tree, parent, tier, name, effect in nodes:
                self.assertTrue(name and effect, key)
                if tier == 1:
                    self.assertIsNone(parent)
                else:
                    self.assertEqual(by_key[parent][1], tree)
                    self.assertEqual(by_key[parent][3], tier - 1)
                    self.assertEqual(sum(1 for other in nodes if other[2] == key), 2 if tier < 4 else 0)


class ResearchServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "research.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.player = self.db.create_user("p1", "Player", "secure-password-456", rank="AGENTE")
        self.other = self.db.create_user("p2", "Other", "secure-password-789", rank="AGENTE")
        self.ops = OperationService(self.db)
        self.research = ResearchService(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def _data(self, amount, user=None):
        self.ops.adjust_economy(user or self.player, "DATA", amount, "Grant", self.gm)

    def _node(self, key, user=None):
        state = self.research.research_state(user or self.player)
        return next(node for node in state["nodes"] if node["node_key"] == key), state

    def _close_operation(self):
        self.ops.start_operation("Op", [self.other], self.gm)
        self.ops.close_operation(self.gm)

    def test_roots_are_instant_children_need_the_parent_and_data(self):
        node, state = self._node("bio_cadeira")
        self.assertEqual((node["status"], state["data"], state["total"]), ("LOCKED", 0, 75))   # 10.23: 5 trees x 15 again
        with self.assertRaisesRegex(ValueError, "NEEDS 1 DATA"):
            self.research.start_research(self.player, "bio")
        self._data(3)
        self.assertEqual(self.research.start_research(self.player, "bio"), "DONE")
        node, state = self._node("bio_cadeira")
        self.assertEqual((node["status"], node["reason"], state["data"]), ("OPEN", None, 2))
        with self.assertRaisesRegex(ValueError, "NEEDS"):
            self.research.start_research(self.player, "bio_estrutural")

    def test_research_is_instant_and_several_can_be_done_in_a_row(self):
        self._data(10)
        for key in ("neu", "neu_interface", "neu_expansao", "neu_reflexos"):     # 1 + 2 + 2 + 3
            self.assertEqual(self.research.start_research(self.player, key), "DONE")
        node, state = self._node("neu_reflexos")
        self.assertEqual((node["status"], state["data"], state["active"]), ("DONE", 2, None))
        self.assertIn("Research complete", [row["title"] for row in self.ops.notifications(self.player)])

    def test_capstones_cost_one_attribute_point_of_the_main_ficha(self):
        self._data(30)
        for key in ("bio", "bio_cadeira", "bio_estrutural"):
            self.research.start_research(self.player, key)
        node, state = self._node("bio_osseo")
        self.assertEqual(node["attr_cost"], "vigor")
        self.assertIn("link your Discord", node["reason"])                     # no ficha yet
        sheets = SheetService(self.db)
        sheets.set_discord_id(self.player, "77", self.gm)
        sheet = sheets.create_sheet("Kai", 0, 2, 1, 1, self.player)
        node, state = self._node("bio_osseo")
        self.assertIn("has 0", node["reason"])                                  # VIGOR 0
        with self.assertRaisesRegex(ValueError, "NEEDS 1 VIGOR"):
            self.research.start_research(self.player, "bio_osseo")
        sheets.update_sheet(sheet, self.player, attributes={"vigor": 2})
        node, state = self._node("bio_osseo")
        self.assertIsNone(node["reason"])
        self.assertEqual(state["ficha"], {"name": "Kai", "atributos": {"vigor": 2, "tecnica": 2, "mente": 1,
                                                                        "nucleo": 1}, "poderes": []})
        self.research.start_research(self.player, "bio_osseo")
        data = sheets.get_sheet(sheet, self.gm)["data"]
        self.assertEqual((data["atributos"]["vigor"], data["vida"], data["dados"]["vigor"]["expr"]), (1, 30, "2d20"))   # 10 + 10 + bio 4 + cadeira 6
        self.research.start_research(self.player, "bio_muscular")              # a capstone too: VIGOR 1 -> 0
        self.assertEqual(sheets.get_sheet(sheet, self.gm)["data"]["atributos"]["vigor"], 0)
        sheets.update_sheet(sheet, self.player, attributes={"vigor": 2})       # the GM's level-up
        data = sheets.get_sheet(sheet, self.gm)["data"]
        self.assertEqual(data["vida"], 10 + 2 * 13 + 10)                         # 13 per VIGOR, + bio / cadeira
        self.assertIn("paid 1 VIGOR", self.ops.notifications(self.player)[0]["body"] + " ".join(
            row["body"] for row in self.ops.notifications(self.player)))

    def test_every_capstone_costs_an_attribute(self):
        tier4 = {node[0] for node in RESEARCH_NODES if node[3] == 4}
        self.assertEqual(tier4 - set(ATTRIBUTE_COST), set())
        self.assertFalse({node[0] for node in RESEARCH_NODES if node[3] < 4} & set(ATTRIBUTE_COST))

    def test_state_says_which_nodes_need_a_choice_and_the_options(self):
        node, _state = self._node("bsh_hereditario")
        self.assertEqual(node["needs_choice"], "atributo")
        self.assertEqual([o["value"] for o in node["choice_options"]], ["vigor", "tecnica", "mente", "nucleo"])
        self.assertEqual([o["label"] for o in node["choice_options"]], ["VIGOR", "TÉCNICA", "MENTE", "NÚCLEO"])
        node, _state = self._node("pod_alternativa")
        self.assertEqual((node["needs_choice"], node["choice_options"]), ("poder", []))   # no ficha: no powers
        plain, _state = self._node("bio")
        self.assertEqual((plain["needs_choice"], plain["choice_options"]), (None, []))
        sheets = SheetService(self.db)
        sheets.set_discord_id(self.player, "78", self.gm)
        sheet = sheets.create_sheet("Kai", 0, 2, 1, 1, self.player)
        sheets.update_sheet(sheet, self.player, custom_dice={"raio": {"expr": "1d6", "categoria": "poder"}})
        node, state = self._node("pod_alternativa")
        self.assertEqual(node["choice_options"], [{"value": "raio", "label": "raio"}])

    def test_migration_finishes_running_projects_and_keeps_the_gms_texts(self):
        with self.db.connect() as con:
            con.execute("UPDATE research_nodes SET name=?, effect=? WHERE node_key='bio'", TEXTS_10_12["bio"])
            con.execute("UPDATE research_nodes SET name='Meu nome', effect='Meu texto' WHERE node_key='pod'")
            con.execute("INSERT INTO user_research(user_id,node_key,status,ops_left,data_spent,started_at) "
                        "VALUES(?,?,'ACTIVE',2,4,'2026-01-01T00:00:00+00:00')", (self.player, "neu"))
            _instant_research_and_perks(con, False)
        self.assertEqual(self._node("bio")[0]["effect"], "Libera a árvore. +4 VIDA máxima.")   # untouched: new
        self.assertEqual(self._node("pod")[0]["name"], "Meu nome")                              # GM's: kept
        self.assertEqual(self._node("neu")[0]["status"], "DONE")
        self.assertEqual(self._node("bio_osseo")[0]["attr_cost"], "vigor")

    def test_gm_grants_with_parents_revokes_the_subtree_and_edits_nodes(self):
        with self.assertRaises(PermissionError):
            self.research.grant_research(self.player, "pod_precisao", self.player)
        self.research.grant_research(self.player, "pod_precisao", self.gm)
        state = self.research.research_state(self.player)
        done = {node["node_key"] for node in state["nodes"] if node["status"] == "DONE"}
        self.assertEqual(done, {"pod", "pod_compreensao", "pod_controle", "pod_precisao"})
        perks = self.research.researched_perks(self.gm)
        self.assertEqual({row["name"] for row in perks} >= {"Precisão Sobrenatural"}, True)
        self.research.revoke_research(self.player, "pod_compreensao", self.gm)
        state = self.research.research_state(self.player)
        self.assertEqual({node["node_key"] for node in state["nodes"] if node["status"] == "DONE"}, {"pod"})
        self.research.save_node("pod", "Poderes", "Novo texto", 2, self.gm, attr_cost="mente")
        node, _ = self._node("pod", self.other)
        self.assertEqual((node["name"], node["data_cost"], node["attr_cost"]), ("Poderes", 2, "mente"))
        with self.assertRaises(ValueError):
            self.research.save_node("pod", "", "x", 1, self.gm)
        with self.assertRaisesRegex(ValueError, "attribute cost"):
            self.research.save_node("pod", "Poderes", "x", 1, self.gm, attr_cost="forca")


class ArsenalPriceTests(unittest.TestCase):
    def test_price_follows_tier_and_durability(self):
        self.assertEqual(suggested_arsenal_price(1, 0), (2, 1))     # permanent: + DATA
        self.assertEqual(suggested_arsenal_price(3, 0), (4, 3))
        self.assertEqual(suggested_arsenal_price(3, 1), (2, 0))     # one use: cheaper
        self.assertEqual(suggested_arsenal_price(2, 3), (2, 0))
        self.assertEqual(suggested_arsenal_price(2, 5), (3, 0))     # lasts longer: dearer
        self.assertEqual(suggested_arsenal_price(1, 8), (3, 0))

    def test_starter_catalog_is_priced_on_a_fresh_database(self):
        with tempfile.TemporaryDirectory() as folder:
            db = LSHDatabase(Path(folder) / "prices.sqlite3")
            items = {row["name"]: row for row in OperationService(db).arsenal_items(include_inactive=True)}
        grenade = items["Granada de Sinestesia"]
        self.assertEqual((grenade["durability_ops"], grenade["resource_cost"], grenade["data_cost"]), (1, 2, 0))
        knife = items["Arma Branca Leve"]
        self.assertEqual((knife["durability_ops"], knife["resource_cost"], knife["data_cost"]), (0, 2, 1))
        camera = items["Câmera DSLR Rikochet Air"]
        self.assertEqual((camera["durability_ops"], camera["resource_cost"], camera["data_cost"]), (0, 4, 3))
        self.assertTrue(all(int(row["resource_cost"]) > 0 for row in items.values()))


if __name__ == "__main__":
    unittest.main()

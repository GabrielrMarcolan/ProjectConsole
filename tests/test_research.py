import tempfile
import unittest
from collections import Counter
from pathlib import Path

from app.database import LSHDatabase
from app.migrations import suggested_arsenal_price
from app.operations import OperationService
from app.research import RESEARCH_NODES, TIER_COST, TREES, ResearchService

OperationService.require_mission = False


class ResearchTreeShapeTests(unittest.TestCase):
    def test_every_tree_has_the_same_shape_and_price(self):
        by_key = {node[0]: node for node in RESEARCH_NODES}
        self.assertEqual(len(by_key), len(RESEARCH_NODES), "duplicate keys")
        for tree in TREES:
            nodes = [node for node in RESEARCH_NODES if node[1] == tree]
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
        self.assertEqual((node["status"], state["data"], state["total"]), ("LOCKED", 0, 75))
        with self.assertRaisesRegex(ValueError, "NEEDS 1 DATA"):
            self.research.start_research(self.player, "bio")
        self._data(3)
        self.assertEqual(self.research.start_research(self.player, "bio"), "DONE")
        node, state = self._node("bio_cadeira")
        self.assertEqual((node["status"], node["reason"], state["data"]), ("OPEN", None, 2))
        with self.assertRaisesRegex(ValueError, "NEEDS"):
            self.research.start_research(self.player, "bio_estrutural")

    def test_one_project_at_a_time_finishing_when_operations_close(self):
        self._data(10)
        self.research.start_research(self.player, "neu")
        self.research.start_research(self.player, "neu_interface")       # tier II: 1 op
        with self.assertRaisesRegex(ValueError, "LAB BUSY"):
            self.research.start_research(self.player, "neu_expansao")
        node, state = self._node("neu_interface")
        self.assertEqual((node["status"], node["ops_left"], state["active"]["name"]),
                         ("ACTIVE", 1, "Interface Neural"))
        # The player was not on the operation: the lab works anyway.
        self._close_operation()
        node, state = self._node("neu_interface")
        self.assertEqual(node["status"], "DONE")
        self.assertIsNone(state["active"])
        titles = [row["title"] for row in self.ops.notifications(self.player)]
        self.assertIn("Research complete", titles)
        self.research.start_research(self.player, "neu_reflexos")         # tier III now open
        self.assertEqual(self._node("neu_reflexos")[0]["status"], "ACTIVE")

    def test_cancel_returns_half_the_data(self):
        self._data(5)
        self.research.start_research(self.player, "cel")                  # 1 -> 4 left
        self.research.start_research(self.player, "cel_regeneracao")      # 2 -> 2 left
        self.assertEqual(self.research.cancel_research(self.player), 1)
        node, state = self._node("cel_regeneracao")
        self.assertEqual((node["status"], state["data"]), ("OPEN", 3))
        with self.assertRaisesRegex(ValueError, "No research"):
            self.research.cancel_research(self.player)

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
        self.research.save_node("pod", "Poderes", "Novo texto", 2, 1, self.gm)
        node, _ = self._node("pod", self.other)
        self.assertEqual((node["name"], node["data_cost"], node["research_ops"]), ("Poderes", 2, 1))
        with self.assertRaises(ValueError):
            self.research.save_node("pod", "", "x", 1, 0, self.gm)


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

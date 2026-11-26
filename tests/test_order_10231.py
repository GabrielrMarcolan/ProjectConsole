"""10.23.1 (you: "make all the items from the resources into the item catalogue,
synced; add the features missing for some"): every ARSENAL item is a catalog
item (the built-in 18 with their rules), name / description / uses / duration
in sync both ways, and the new item features: + attribute tests, +INITIATIVE,
+SIGHT in the fog, IMMUNE TO conditions, melee REACH."""
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401

from app.database import LSHDatabase  # noqa: E402
from app.fichas import SheetService  # noqa: E402
from app.inventory import ARSENAL_RULES, InventoryService, sync_all_arsenal  # noqa: E402
from app.operations import OperationService  # noqa: E402
from perk_checks_1013 import Env  # noqa: E402


def _db():
    db = LSHDatabase(Path(tempfile.mkdtemp()) / "a.sqlite3")
    gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
    return db, gm


def _links(db):
    with db.connect() as con:
        return {row["name"]: dict(row) for row in con.execute(
            "SELECT a.name, a.uses, a.durability_ops, a.description, a.item_type_id, t.name AS type_name, t.kind, "
            "t.spec_json FROM arsenal_items a LEFT JOIN item_types t ON t.id=a.item_type_id").fetchall()}


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.db, self.gm = _db()
        self.ops = OperationService(self.db)
        self.inv = InventoryService(self.db)

    def test_every_arsenal_item_is_in_the_catalog_with_its_rules(self):
        links = _links(self.db)
        self.assertEqual(len(links), 18)
        self.assertTrue(all(row["item_type_id"] and row["type_name"] == name for name, row in links.items()))
        self.assertEqual({name.casefold() for name in links}, set(ARSENAL_RULES))
        self.assertEqual(links["Arma de Fogo de Médio Calibre"]["kind"], "ARMA")
        self.assertIn('"alcance_max": 1', links["Arma Branca Leve"]["spec_json"])
        self.assertIn("ENVENENADO", links["Máscara de Gás Facial"]["spec_json"])
        self.assertEqual(links["Granada de Sinestesia"]["uses"], 1)                  # one throw
        self.assertIn('"duracao": 3', links["Proteção Corporal Leve"]["spec_json"])  # its durability
        with self.db.connect() as con:
            sync_all_arsenal(con)                                                    # (in line already)
        self.assertEqual(_links(self.db), links)

    def test_the_arsenal_and_the_catalog_follow_each_other(self):
        item = self.ops.save_arsenal_item("Drone de Reconhecimento", "voa", 2, "", True, 10, 0, 1, self.gm,
                                          durability_ops=3, uses=2)
        row = _links(self.db)["Drone de Reconhecimento"]
        self.assertEqual((row["kind"], row["type_name"]), ("APETRECHO", "Drone de Reconhecimento"))
        self.assertIn('"usos": 2', row["spec_json"])
        type_id = row["item_type_id"]
        # the GM gives it rules in the catalog, renames it there: the arsenal follows
        self.inv.save_item_type(self.gm, "Drone Tático", "APETRECHO", "", "voa alto",
                                {"bonus": {"visao": 3}, "usos": 4, "duracao": 1}, type_id=type_id)
        row = _links(self.db)["Drone Tático"]
        self.assertEqual((row["uses"], row["durability_ops"], row["description"]), (4, 1, "voa alto"))
        # edited in the arsenal again: the catalog keeps its rules, takes the rest
        self.ops.save_arsenal_item("Drone Tático", "voa alto", 2, "", True, 10, 0, 1, self.gm, item_id=item,
                                   durability_ops=5, uses=0)
        row = _links(self.db)["Drone Tático"]
        self.assertIn('"visao": 3', row["spec_json"])
        self.assertIn('"duracao": 5', row["spec_json"])
        self.assertNotIn("usos", row["spec_json"])
        with self.assertRaises(ValueError):
            self.inv.delete_item_type(self.gm, type_id)                              # it's the arsenal's
        self.ops.delete_arsenal_item(item, self.gm)
        self.assertFalse(any(t["id"] == type_id for t in self.inv.item_types(self.gm)))

    def test_a_shared_catalog_item_and_name_clashes(self):
        rifle = self.inv.save_item_type(self.gm, "Rifle", "ARMA", spec={"ataque": {"expr": "1d10"}})
        first = self.ops.save_arsenal_item("Rifle A", "", 1, "", True, 0, 0, 1, self.gm, item_type_id=rifle)
        second = self.ops.save_arsenal_item("Rifle B", "", 1, "", True, 0, 0, 1, self.gm, item_type_id=rifle)
        links = _links(self.db)
        self.assertEqual((links["Rifle A"]["item_type_id"], links["Rifle B"]["item_type_id"]), (rifle, rifle))
        self.ops.delete_arsenal_item(first, self.gm)                                 # one left: one item again
        self.assertEqual(_links(self.db)["Rifle B"]["type_name"], "Rifle B")
        with self.assertRaisesRegex(ValueError, "already has an item called"):
            self.ops.save_arsenal_item("Revólver de Sangue", "", 1, "", True, 0, 0, 1, self.gm, item_id=second,
                                       item_type_id=False)                           # a catalog name taken
        with self.assertRaisesRegex(ValueError, "already an item called"):          # (every arsenal name is a catalog name)
            self.inv.save_item_type(self.gm, "Lanterna Tática", "ARMA", spec={"ataque": {"expr": "1d10"}},
                                    type_id=rifle)                                   # an arsenal name taken
        self.assertEqual(_links(self.db)["Rifle B"]["type_name"], "Rifle B")         # nothing changed

    def test_bought_items_bring_their_rules_into_the_inventory(self):
        kai = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        sheets = SheetService(self.db)
        sheets.set_discord_id(kai, "42", self.gm)
        sheet = sheets.create_sheet("Kai", 2, 2, 1, 1, kai)
        knife = next(row for name, row in _links(self.db).items() if name == "Arma Branca Leve")
        with self.db.connect() as con:
            item = con.execute("SELECT id FROM arsenal_items WHERE name='Arma Branca Leve'").fetchone()["id"]
            con.execute("UPDATE arsenal_items SET resource_cost=0, data_cost=0 WHERE id=?", (item,))
        self.ops.acquire_arsenal_item(kai, item)
        self.ops.buy_cart(kai)                                                       # 10.24: BUY: into the ficha
        row = self.inv.inventory(sheet, kai)["items"][0]
        self.assertEqual((row["type_id"], row["kind"]), (knife["item_type_id"], "ARMA"))
        self.inv.equip(row["id"], kai)
        die = sheets.get_sheet(sheet, kai)["data"]["dados"]["custom"]["Arma Branca Leve"]
        self.assertEqual((die["expr"], die["alcance_max"]), ("1d4+vigor/2", 1))


class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.inv = InventoryService(self.env.db, rng=random.Random(2))
        self.types = {t["name"]: t["id"] for t in self.inv.item_types(self.env.gm)}

    def tearDown(self):
        self.env.close()

    def equip(self, name, sheet=None):
        row = self.inv.give_item(sheet or self.env.kai_sheet, self.types[name], 1, self.env.gm)
        self.inv.equip(row, self.env.gm)

    def test_tests_initiative_and_sight(self):
        env = self.env
        self.equip("Untraceable Notebook Balance Air")
        from app.fichas import attribute_expr
        self.assertTrue(attribute_expr(env.data(), "tecnica").endswith("+3"))
        self.equip("Ponto Eletrônico de Comunicação via Rádio")
        self.equip("Lanterna Tática")                       # (a 3rd APETRECHO: the notebook comes off)
        fight = env.battle()
        with env.db.connect() as con:
            gear = fight._gear(con, fight._pin(con, env.kai_pin))
            roll, initiative = fight._roll_pin(con, env.kai_pin, "PLAYER", None)
        self.assertEqual(initiative - roll, 2)                                       # the radio
        self.assertEqual(gear["visao"], 2)
        why = SheetService(env.db).explain(env.kai_sheet, env.kai)
        self.assertIn("👁 SIGHT IN THE FOG", [row["what"] for row in why["rows"]])
        self.assertTrue(any("Rádio" in part for row in why["rows"] for part in row["parts"]))

    def test_the_gas_mask_keeps_poison_out(self):
        env = self.env
        self.equip("Máscara de Gás Facial", env.zed_sheet)
        env.sheets.update_sheet(env.kai_sheet, env.gm, custom_dice={
            "gas": {"expr": "1", "condicao": "ENVENENADO 2"}})                     # (no shape: Zed himself)
        fight = env.battle()
        fight.damage_roll(env.kai_pin, "gas", env.zed_pin, env.gm)
        for request in fight.pending_requests(env.gm):
            if request["status"] == "PENDING":
                fight.resolve_damage_request(request["id"], True, env.gm)
        zed = env.pin(env.zed_pin)
        self.assertFalse(any(c["name"] == "ENVENENADO" for c in zed.get("conditions") or []))
        log = fight.session_state(env.session, env.gm)["session"]["log"]
        self.assertTrue(any("keeps ENVENENADO out" in line for line in log), log[-6:])

    def test_a_blade_reaches_only_the_one_beside_you(self):
        env = self.env
        self.equip("Arma Branca Leve")
        fight = env.battle()
        with self.assertRaisesRegex(ValueError, "Too far"):
            fight.damage_roll(env.kai_pin, "Arma Branca Leve", env.zed_pin, env.kai)  # Zed: 4 blocks away
        fight.damage_roll(env.kai_pin, "Arma Branca Leve", env.thug, env.kai)          # Thug: beside Kai

    def test_bad_values_are_refused(self):
        with self.assertRaises(ValueError):
            self.inv.save_item_type(self.env.gm, "Máscara Ruim", "EQUIPAMENTO", "cabeca",
                                    spec={"bonus": {"imune": ["VENENO"]}})          # no such condition
        with self.assertRaises(ValueError):
            self.inv.save_item_type(self.env.gm, "Faca Longa", "ARMA", spec={"ataque": {"expr": "1d4",
                                                                                         "alcance_max": 99}})


if __name__ == "__main__":
    unittest.main()

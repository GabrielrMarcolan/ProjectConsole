"""10.24 (order.txt): the ARSENAL loadout is a shopping CART (free until BUY;
BUY pays the total and puts the items straight into a ficha's INVENTÁRIO, as
ordinary items with their uses / operations left), a STORAGE (each player's,
safe, nothing wears; and a shared one), the tiers at a glance, and the carried
pin (it sat under its carrier and jumped after a move)."""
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
from app.inventory import InventoryService, wear_items  # noqa: E402
from app.operations import OperationService  # noqa: E402
from perk_checks_1013 import Env  # noqa: E402


class Shop:
    def __init__(self):
        folder = Path(tempfile.mkdtemp())
        self.db = LSHDatabase(folder / "shop.sqlite3")
        db = self.db
        self.gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.kai = db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE", credit_grade="AGENTE")
        self.zed = db.create_user("zed", "Zed", "secure-password-789", rank="AGENTE", credit_grade="AGENTE")
        sheets = SheetService(db)
        sheets.set_discord_id(self.kai, "42", self.gm)
        sheets.set_discord_id(self.zed, "43", self.gm)
        self.kai_sheet = sheets.create_sheet("Kai", 2, 2, 1, 1, self.kai)
        self.kai_alt = sheets.create_sheet("KaiTwo", 2, 2, 1, 1, self.kai)
        self.zed_sheet = sheets.create_sheet("Zed", 2, 2, 1, 1, self.zed)
        self.ops = OperationService(db)
        self.inv = InventoryService(db, rng=random.Random(3))
        self.ops.adjust_economy(self.kai, "RESOURCES", 100, "Grant", self.gm)
        self.ops.adjust_economy(self.kai, "DATA", 20, "Grant", self.gm)
        self.flare = self.ops.save_arsenal_item("Flare", "light", 1, "", True, 10, 2, 5, self.gm,
                                                durability_ops=2, uses=3)
        self.badge = self.ops.save_arsenal_item("Badge", "forever", 1, "", True, 5, 0, 5, self.gm)
        self.ops.set_arsenal_grade_tier_limit("AGENTE", 1, None, self.gm)      # (a test sets one when it wants)

    def balance(self, user=None):
        row = self.ops.economy_balances(user or self.kai)
        return int(row["resources_balance"]), int(row["data_balance"])

    def items(self, sheet=None):
        return self.inv.inventory(sheet or self.kai_sheet, self.gm)["items"]


class CartTests(unittest.TestCase):
    def setUp(self):
        self.s = Shop()

    def test_adding_and_removing_is_free_and_buy_pays_the_total(self):
        s = self.s
        for item in (s.flare, s.flare, s.badge):
            s.ops.add_to_cart(s.kai, item)
        s.ops.remove_from_cart(s.kai, s.badge)
        s.ops.add_to_cart(s.kai, s.badge)
        self.assertEqual(s.balance(), (100, 20))                                  # nothing paid yet
        self.assertEqual(s.ops.cart_total(s.ops.cart(s.kai)), (25, 4))
        bought = s.ops.buy_cart(s.kai)
        self.assertEqual((bought["resources"], bought["data"], bought["sheet"]), (25, 4, "Kai"))
        self.assertEqual(s.balance(), (75, 16))
        self.assertEqual(s.ops.cart(s.kai), [])                                    # the cart empties
        rows = sorted((r["name"], r["quantity"], r["uses_left"], r["ops_left"]) for r in s.items())
        self.assertEqual(rows, [("Badge", 1, None, None), ("Flare", 1, 3, 2), ("Flare", 1, 3, 2)])
        self.assertIn("Arsenal purchase", [n["title"] for n in s.ops.notifications(s.kai)])
        reasons = [row["reason"] for row in s.ops.economy_history(s.kai)]
        self.assertTrue(any(reason.startswith("Arsenal:") and "Flare ×2" in reason for reason in reasons))

    def test_buy_refuses_when_short_and_nothing_changes(self):
        s = self.s
        for _ in range(5):
            s.ops.add_to_cart(s.kai, s.flare)
        s.ops.adjust_economy(s.kai, "DATA", -15, "spent", s.gm)                     # 5 DATA left, needs 10
        with self.assertRaisesRegex(ValueError, "REMOVE something"):
            s.ops.buy_cart(s.kai)
        self.assertEqual((s.balance(), len(s.ops.cart(s.kai)), s.items()), ((100, 5), 1, []))

    def test_buy_for_another_ficha_the_storage_but_not_someone_elses(self):
        s = self.s
        s.ops.add_to_cart(s.kai, s.badge)
        self.assertEqual(s.ops.buy_cart(s.kai, s.kai_alt)["sheet"], "KaiTwo")
        self.assertEqual([r["name"] for r in s.items(s.kai_alt)], ["Badge"])
        s.ops.add_to_cart(s.kai, s.flare)
        self.assertEqual(s.ops.buy_cart(s.kai, 0)["where"], "your STORAGE")
        self.assertEqual([(r["name"], r["ops_left"]) for r in s.inv.storage(s.kai)["mine"]], [("Flare", 2)])
        s.ops.add_to_cart(s.kai, s.flare)
        with self.assertRaises(PermissionError):
            s.ops.buy_cart(s.kai, s.zed_sheet)
        with self.assertRaisesRegex(ValueError, "empty"):
            s.ops.buy_cart(s.zed)

    def test_tier_limits_count_the_cart_and_what_you_carry_not_the_storage(self):
        s = self.s
        s.ops.set_arsenal_grade_tier_limit("AGENTE", 1, 2, s.gm)
        s.ops.add_to_cart(s.kai, s.badge)
        s.ops.add_to_cart(s.kai, s.badge)
        with self.assertRaisesRegex(PermissionError, "FULL"):
            s.ops.add_to_cart(s.kai, s.flare)
        s.ops.buy_cart(s.kai)                                                       # 2 carried now
        with self.assertRaisesRegex(PermissionError, "FULL"):
            s.ops.add_to_cart(s.kai, s.flare)
        badge = s.items()[0]
        s.inv.store_item(badge["id"], 1, s.kai)                                     # one put away
        s.ops.add_to_cart(s.kai, s.flare)                                           # room again
        stored = s.inv.storage(s.kai)["mine"][0]
        with self.assertRaisesRegex(PermissionError, "at most 2"):
            s.inv.take_from_storage(stored["id"], s.kai_sheet, 1, s.kai)            # the cart counts too
        s.ops.remove_from_cart(s.kai, s.flare)
        s.inv.take_from_storage(stored["id"], s.kai_sheet, 1, s.kai)

    def test_the_standard_loadout_fills_the_cart_with_whats_missing(self):
        s = self.s
        s.ops.add_to_cart(s.kai, s.flare)
        s.ops.add_to_cart(s.kai, s.flare)
        s.ops.add_to_cart(s.kai, s.badge)
        self.assertEqual(s.ops.save_standard_loadout(s.kai), 2)
        self.assertEqual(s.balance(), (100, 20))                                    # saving buys nothing
        self.assertEqual(s.ops.cart_total(s.ops.standard_loadout(s.kai)), (25, 4))  # its total
        s.ops.buy_cart(s.kai)
        with s.db.connect() as con:
            wear_items(con, [s.kai])
            wear_items(con, [s.kai])                                                # the flares wore out
        result = s.ops.apply_standard_loadout(s.kai)
        self.assertEqual((result["added"], result["owned"]), (2, 1))                # the badge is still carried
        self.assertEqual([(r["name"], r["quantity"]) for r in s.ops.cart(s.kai)], [("Flare", 2)])
        self.assertEqual(s.balance(), (75, 16))                                     # still free until BUY
        s.ops.add_to_cart(s.kai, s.badge)                                           # something else in the cart
        again = s.ops.apply_standard_loadout(s.kai)
        self.assertEqual(again["added"], 0)                                          # the flares are in the cart
        self.assertEqual(sorted((r["name"], r["quantity"]) for r in s.ops.cart(s.kai)),
                         [("Badge", 1), ("Flare", 2)])                              # the cart kept what it had

    def test_the_gm_deleting_or_changing_an_item_leaves_what_was_bought(self):
        s = self.s
        s.ops.add_to_cart(s.kai, s.flare)
        s.ops.buy_cart(s.kai)
        s.ops.add_to_cart(s.kai, s.flare)
        s.ops.buy_cart(s.kai, 0)
        s.ops.save_arsenal_item("Flare", "light", 1, "", True, 10, 2, 5, s.gm, item_id=s.flare, durability_ops=1)
        self.assertEqual(s.items()[0]["ops_left"], 1)                                 # follows a shorter life
        self.assertEqual(s.inv.storage(s.kai)["mine"][0]["ops_left"], 1)
        s.ops.save_arsenal_item("Flare", "light", 1, "", False, 10, 2, 5, s.gm, item_id=s.flare)
        s.ops.delete_arsenal_item(s.flare, s.gm)
        self.assertEqual([(r["name"], r["arsenal_item_id"]) for r in s.items()], [("Flare", None)])


class BugTests(unittest.TestCase):
    def test_saving_an_item_deleted_meanwhile_says_so(self):
        s = Shop()
        s.ops.delete_arsenal_item(s.badge, s.gm)                                    # (another GM window)
        with self.assertRaisesRegex(ValueError, "deleted meanwhile"):
            s.ops.save_arsenal_item("Badge", "forever", 1, "", True, 5, 0, 5, s.gm, item_id=s.badge)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.s = Shop()
        kit = self.s.inv.save_item_type(self.s.gm, "Kit", "CONSUMIVEL", spec={"uso": {"vida": "1"}, "duracao": 2})
        self.kit = kit
        self.s.inv.give_item(self.s.kai_sheet, kit, 3, self.s.gm)
        self.knife = self.s.inv.save_item_type(self.s.gm, "Faca", "ARMA", spec={"ataque": {"expr": "1d4"}})

    def test_my_storage_is_mine_safe_and_doesnt_wear(self):
        s = self.s
        row = s.items()[0]
        s.inv.store_item(row["id"], 2, s.kai)
        self.assertEqual([(r["name"], r["quantity"]) for r in s.items()], [("Kit", 1)])
        mine = s.inv.storage(s.kai)["mine"]
        self.assertEqual([(r["name"], r["quantity"], r["ops_left"]) for r in mine], [("Kit", 2, 2)])
        self.assertEqual(s.inv.storage(s.zed)["mine"], [])                           # nobody else sees it
        with self.assertRaises(PermissionError):
            s.inv.take_from_storage(mine[0]["id"], s.zed_sheet, 1, s.zed)
        with s.db.connect() as con:
            wear_items(con, [s.kai])
        self.assertEqual(s.items()[0]["ops_left"], 1)                                # the carried one wore
        self.assertEqual(s.inv.storage(s.kai)["mine"][0]["ops_left"], 2)             # the stored ones didn't
        s.inv.take_from_storage(mine[0]["id"], s.kai_sheet, 1, s.kai)
        self.assertEqual(sorted((r["quantity"], r["ops_left"]) for r in s.items()), [(1, 1), (1, 2)])
        self.assertEqual(s.inv.storage(s.kai)["mine"][0]["quantity"], 1)

    def test_the_shared_storage_is_everyones(self):
        s = self.s
        knife = s.inv.give_item(s.kai_sheet, self.knife, 1, s.gm)
        s.inv.equip(knife, s.kai)
        self.assertIn("Faca", SheetService(s.db).get_sheet(s.kai_sheet, s.gm)["data"]["dados"]["custom"])
        s.inv.store_item(knife, 1, s.kai, shared=True)
        self.assertNotIn("Faca", SheetService(s.db).get_sheet(s.kai_sheet, s.gm)["data"]["dados"]["custom"])
        shared = s.inv.storage(s.zed)["shared"]
        self.assertEqual([(r["name"], r["added_by"]) for r in shared], [("Faca", "Kai")])
        with self.assertRaises(PermissionError):
            s.inv.take_from_storage(shared[0]["id"], s.kai_sheet, 1, s.zed)           # into your own ficha
        s.inv.take_from_storage(shared[0]["id"], s.zed_sheet, 1, s.zed)
        self.assertEqual([r["name"] for r in s.items(s.zed_sheet)], ["Faca"])
        self.assertEqual(s.inv.storage(s.kai)["shared"], [])
        with self.assertRaisesRegex(ValueError, "no longer in the STORAGE"):
            s.inv.take_from_storage(shared[0]["id"], s.zed_sheet, 1, s.zed)

    def test_weapons_come_out_one_row_each_and_stacks_merge(self):
        s = self.s
        for _ in range(2):
            s.inv.store_item(s.inv.give_item(s.kai_sheet, self.knife, 1, s.gm), 1, s.kai)
        mine = s.inv.storage(s.kai)["mine"]
        self.assertEqual([(r["name"], r["quantity"]) for r in mine], [("Faca", 2)])   # one stack in the storage
        s.inv.take_from_storage(mine[0]["id"], s.kai_sheet, 2, s.kai)
        self.assertEqual([r["quantity"] for r in s.items() if r["name"] == "Faca"], [1, 1])
        with self.assertRaises(ValueError):
            s.inv.store_item(s.items()[0]["id"], 9, s.kai)                           # more than there is

    def test_not_in_the_middle_of_a_battle(self):
        env = Env()
        try:
            inv = InventoryService(env.db)
            kit = inv.save_item_type(env.gm, "Kit", "CONSUMIVEL", spec={"uso": {"vida": "1"}})
            row = inv.give_item(env.kai_sheet, kit, 1, env.gm)
            env.battle()                                                             # (starts the fight)
            with self.assertRaisesRegex(ValueError, "in a battle"):
                inv.store_item(row, 1, env.kai)
        finally:
            env.close()

    def test_the_fichas_you_can_use(self):
        s = self.s
        mine = s.inv.my_fichas(s.kai)
        self.assertEqual({f["name"] for f in mine}, {"Kai", "KaiTwo"})
        self.assertEqual(len(s.inv.my_fichas(s.gm)), 3)                              # the GM: all of them
        self.assertEqual(s.inv.my_fichas(s.gm, own_only=True), [])


class MigrationTests(unittest.TestCase):
    def test_migration_44_moves_what_was_bought_into_the_storage(self):
        from app.migrations import _cart_and_storage
        s = Shop()
        with s.db.connect() as con:
            con.execute("DROP TABLE storage_items")
            # Before 10.24 the loadout held what was bought: 2 flares (one already in the ficha), a badge.
            for item, quantity, ops in ((s.flare, 2, 1), (s.badge, 1, None)):
                con.execute("INSERT INTO user_loadout(user_id,item_id,quantity,updated_at,ops_left) "
                            "VALUES(?,?,?,?,?)", (s.kai, item, quantity, "2026-01-01", ops))
            flare_type = con.execute("SELECT item_type_id FROM arsenal_items WHERE id=?",
                                     (s.flare,)).fetchone()["item_type_id"]
            con.execute("INSERT INTO sheet_items(sheet_id,item_type_id,quantity,equipped,state_json,source,"
                        "created_at,updated_at,uses_left,ops_left,arsenal_item_id) VALUES(?,?,1,0,'{}','',"
                        "'x','x',3,1,?)", (s.kai_sheet, flare_type, s.flare))
            _cart_and_storage(con, bool(getattr(s.db, "is_postgres", False)))
            self.assertIsNone(con.execute("SELECT 1 FROM user_loadout").fetchone())     # the cart starts empty
        stored = sorted((r["name"], r["quantity"], r["ops_left"]) for r in s.inv.storage(s.kai)["mine"])
        self.assertEqual(stored, [("Badge", 1, None), ("Flare", 1, 1)])
        self.assertIn("Your arsenal items are in your STORAGE", [n["title"] for n in s.ops.notifications(s.kai)])


class CarryBoardTests(unittest.TestCase):
    def test_the_carried_pin_sits_on_top_beside_its_carrier_and_follows_it(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtWidgets import QApplication
        from app.qt_session import CARRY_SCALE, CELL, BattleBoard, TokenItem
        QApplication.instance() or QApplication([])
        env = Env()
        try:
            fight = env.battle()
            fight.carry(env.kai_pin, env.ally, "COSTAS", env.gm)
            board = BattleBoard()
            board.set_state(fight.session_state(env.session, env.gm), env.gm)
            kai, ally = board.tokens[env.kai_pin], board.tokens[env.ally]
            self.assertGreater(ally.zValue(), kai.zValue())                          # drawn on top: clickable
            gap = ally.pos() - kai.pos()
            self.assertGreater((gap.x() ** 2 + gap.y() ** 2) ** 0.5, TokenItem.RADIUS * 0.8)   # not under it
            self.assertEqual(board.token_at(ally.pos()), env.ally)
            edge = ally.pos() + QPointF(TokenItem.RADIUS * CARRY_SCALE, 0)
            self.assertEqual(board.token_at(edge), env.ally)                         # its whole disc
            self.assertEqual(board.token_at(kai.pos()), env.kai_pin)
            self.assertEqual(board.token_at(kai.pos() - gap * 0.6), env.kai_pin)      # the other side
            # A drag: the load follows; the carrier snaps to its tile and the load sits on it again.
            board._drag, board._grab = env.kai_pin, QPointF(0, 0)
            kai.setPos(kai.pos() + QPointF(CELL * 0.4, CELL * 0.3))
            board._place_load(env.kai_pin)
            self.assertEqual(ally.pos() - kai.pos(), gap)
            kai.setPos(board.cell_center(2, 2))
            board._place_load(env.kai_pin)
            self.assertEqual(ally.pos(), board.cell_center(2, 2) + gap)
            board._drag = None
        finally:
            env.close()


class ResourcesPageTests(unittest.TestCase):
    def test_tiers_what_it_does_price_and_the_cart_total(self):
        from PySide6.QtWidgets import QApplication, QLabel
        QApplication.instance() or QApplication([])
        from test_qt_app import _Auth
        from qt_app import DATA_COLOR, RES_COLOR, MainWindow
        window = MainWindow(_Auth())
        try:
            spec = '{"ataque": {"expr": "1d8", "acerto": "1d20+tecnica"}}'
            window._show_resources((
                {"credit_grade": "AGENTE", "resources_balance": 10, "data_balance": 5},
                [{"id": 4, "name": "Pistol", "tier": 3, "required_grade": "AGENTE", "resource_cost": 8,
                  "data_cost": 1, "active": True, "item_kind": "ARMA", "item_slot": "arma", "item_spec": spec},
                 {"id": 5, "name": "Kit", "tier": 1, "required_grade": "RECRUTA", "resource_cost": 2,
                  "data_cost": 0, "active": True}],
                [{"id": 4, "name": "Pistol", "tier": 3, "resource_cost": 8, "data_cost": 1, "quantity": 2,
                  "category": "COMBATE", "active": 1}],
                [], {}, {"caps": {}, "used": {}}, [{"id": 9, "name": "Kai", "main": True}],
            ))
            row = window.arsenal_list.itemWidget(window.arsenal_list.item(0))
            texts = [label.text() for label in row.findChildren(QLabel)]
            self.assertIn("TIER III", texts)                                         # the tier badge
            self.assertTrue(any("1d8" in text for text in texts))                    # what it does
            price = next(text for text in texts if "R 8" in text)                   # the price: coloured chips
            self.assertIn("D 1", price)
            self.assertIn(RES_COLOR, price)
            self.assertIn(DATA_COLOR, price)
            self.assertIn("RESOURCES 16", window.cart_total_label.text())
            self.assertIn("DATA 2", window.cart_total_label.text())
            self.assertIn(RES_COLOR, window.economy_status.text())                  # the balance too
            self.assertIn("NOT ENOUGH", window.cart_total_label.text())
            self.assertFalse(window.buy_cart_button.isEnabled())
            self.assertEqual([window.buy_for.itemData(i) for i in range(window.buy_for.count())], [9, 0])
            window._set_arsenal_tier(1)
            self.assertEqual([window.arsenal_list.item(i).isHidden() for i in range(2)], [True, False])
            window._set_arsenal_tier(0)
            window._set_arsenal_type("ARMA")                                         # 10.24: the TYPE filter
            self.assertEqual([window.arsenal_list.item(i).isHidden() for i in range(2)], [False, True])
            window._set_arsenal_type("ALL")
            self.assertEqual([window.arsenal_list.item(i).isHidden() for i in range(2)], [False, False])
            self.assertEqual(window.resources_tabs.tabText(1), "STORAGE")
            window._show_storage(([{"id": 9, "name": "Kai", "main": True}], 9,
                                  {"sheet_name": "Kai", "items": [{"id": 1, "name": "Kit", "quantity": 2,
                                                                   "kind": "CONSUMIVEL", "life": "⏳ 2 ops"}]},
                                  {"mine": [], "shared": [{"id": 3, "name": "Faca", "quantity": 1, "kind": "ARMA",
                                                           "life": "", "added_by": "Zed"}]}))
            self.assertEqual(window.storage_lists["inventory"].count(), 1)
            shared = window.storage_lists["shared"].itemWidget(window.storage_lists["shared"].item(0))
            self.assertTrue(any("FROM Zed" in label.text() for label in shared.findChildren(QLabel)))
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main()

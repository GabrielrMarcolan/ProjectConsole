"""10.23 (order.txt): ficha changes are requests to the GM, the loadout goes
into the INVENTÁRIO (uses / operations an item lasts), the CONTRA upgrade
inside Resposta Instantânea, attacks that hit their user, WHY THESE NUMBERS,
the punch (VIGOR hits harder, TÉCNICA lands), carrying fixes, less text."""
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
from app.fichas import SheetService, clean_self_hit, explain_ficha, punch_expr, punch_text, with_punch  # noqa: E402
from app.inventory import InventoryService, wear_items  # noqa: E402
from app.operations import OperationService  # noqa: E402
from perk_checks_1013 import Env  # noqa: E402


def _cast(requests=True):
    folder = Path(tempfile.mkdtemp())
    db = LSHDatabase(folder / "r.sqlite3")
    gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
    kai = db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
    zed = db.create_user("zed", "Zed", "secure-password-789", rank="AGENTE")
    setup = SheetService(db)
    setup.set_discord_id(kai, "42", gm)
    setup.set_discord_id(zed, "43", gm)
    sheet = setup.create_sheet("Kai", 2, 2, 1, 1, kai)
    setup.update_sheet(sheet, kai, custom_dice={"soco": {"expr": "1d6"}})
    return db, gm, kai, zed, SheetService(db, player_requests=requests), sheet


def _notes(db, user_id):
    with db.connect() as con:
        return [row["title"] for row in con.execute(
            "SELECT title FROM user_notifications WHERE user_id=? ORDER BY id", (int(user_id),)).fetchall()]


class SheetRequestTests(unittest.TestCase):
    def setUp(self):
        self.db, self.gm, self.kai, self.zed, self.sheets, self.sheet = _cast()

    def data(self):
        return self.sheets.get_sheet(self.sheet, self.gm)["data"]

    def test_a_players_change_waits_for_the_gm(self):
        result = self.sheets.update_sheet(self.sheet, self.kai, attributes={"vigor": 3},
                                          custom_dice={"soco": {"expr": "1d6"}, "raio": {"expr": "2d4"}})
        self.assertTrue(result["pending"])
        self.assertIn("VIGOR 2 → 3", result["summary"])
        self.assertIn("+ die raio (2d4)", result["summary"])
        self.assertEqual(self.data()["atributos"]["vigor"], 2)                       # nothing changed yet
        self.assertNotIn("raio", self.data()["dados"]["custom"])
        self.assertTrue(any("Ficha request" in title for title in _notes(self.db, self.gm)))
        waiting = self.sheets.sheet_requests(self.gm)["pending"]
        self.assertEqual([(r["kind"], r["requester_name"]) for r in waiting], [("EDIT", "Kai")])
        with self.assertRaises(PermissionError):
            self.sheets.decide_request(waiting[0]["id"], True, self.kai)            # players don't decide
        self.sheets.decide_request(waiting[0]["id"], True, self.gm, "ok!")
        self.assertEqual(self.data()["atributos"]["vigor"], 3)
        self.assertIn("raio", self.data()["dados"]["custom"])
        self.assertEqual(self.data()["vida"], 40)                                   # VIDA follows VIGOR
        self.assertTrue(any("accepted" in title for title in _notes(self.db, self.kai)))
        self.assertEqual(self.sheets.requests_waiting(), 0)

    def test_denied_and_replaced_and_taken_back(self):
        first = self.sheets.update_sheet(self.sheet, self.kai, attributes={"vigor": 3})
        second = self.sheets.update_sheet(self.sheet, self.kai, attributes={"vigor": 4})
        waiting = self.sheets.sheet_requests(self.gm)["pending"]
        self.assertEqual([r["id"] for r in waiting], [second["request_id"]])        # the newer replaced it
        with self.assertRaises(ValueError):
            self.sheets.decide_request(first["request_id"], True, self.gm)
        self.sheets.decide_request(second["request_id"], False, self.gm, "too strong")
        self.assertEqual(self.data()["atributos"]["vigor"], 2)
        done = self.sheets.sheet_requests(self.kai)["done"]
        self.assertEqual((done[0]["status"], done[0]["note"]), ("DENIED", "too strong"))
        third = self.sheets.update_sheet(self.sheet, self.kai, powers={"emissor": 1})
        with self.assertRaises(PermissionError):
            self.sheets.cancel_request(third["request_id"], self.zed)
        self.sheets.cancel_request(third["request_id"], self.kai)
        self.assertEqual(self.sheets.requests_waiting(), 0)

    def test_new_and_deleted_fichas_are_requests_too(self):
        made = self.sheets.create_sheet("Alt", 1, 1, 1, 1, self.kai)
        self.assertTrue(made["pending"])
        self.assertFalse(any(s["name"] == "Alt" for s in self.sheets.list_sheets(self.gm)))
        self.sheets.decide_request(made["request_id"], True, self.gm)
        alt = next(s for s in self.sheets.list_sheets(self.gm) if s["name"] == "Alt")
        self.assertEqual(str(alt["owner_discord_id"]), "42")                         # the player's
        gone = self.sheets.delete_sheet(alt["id"], self.kai)
        self.assertTrue(gone["pending"])
        self.assertTrue(any(s["name"] == "Alt" for s in self.sheets.list_sheets(self.gm)))
        self.sheets.decide_request(gone["request_id"], True, self.gm)
        self.assertFalse(any(s["name"] == "Alt" for s in self.sheets.list_sheets(self.gm)))

    def test_vida_fv_and_the_gm_stay_direct(self):
        self.sheets.adjust_stats(self.sheet, self.kai, vida=-3)
        self.assertEqual(self.data()["vida_atual"], 27)
        self.assertIsNone(self.sheets.update_sheet(self.sheet, self.gm, attributes={"vigor": 3}))
        self.assertEqual(self.data()["atributos"]["vigor"], 3)
        legacy = SheetService(self.db)                                              # (the flag is off)
        legacy.update_sheet(self.sheet, self.kai, attributes={"vigor": 1})
        self.assertEqual(self.data()["atributos"]["vigor"], 1)

    def test_nothing_changed_files_nothing(self):
        result = self.sheets.update_sheet(self.sheet, self.kai, custom_dice={"soco": {"expr": "1d6"}})
        self.assertFalse(result["pending"])
        self.assertEqual(self.sheets.requests_waiting(), 0)


class CounterMergeTests(unittest.TestCase):
    def test_migration_42_moves_contra_ataque_paciente(self):
        from app.migrations import _requests_loadout_and_counter
        db, gm, kai, zed, _sheets, _sheet = _cast(requests=False)
        with db.connect() as con:
            con.execute("INSERT INTO research_nodes(node_key,tree,parent_key,tier,name,effect,data_cost,"
                        "research_ops,position) VALUES('neu_paciente','neu','neu_reflexos',4,'Contra-Ataque Paciente',"
                        "'x',5,0,99)")
            for user_id, keys in ((kai, ("neu_paciente",)), (zed, ("neu_paciente", "neu_instantanea"))):
                for key in keys:
                    con.execute("INSERT INTO user_research(user_id,node_key,status,ops_left,data_spent,started_at,"
                                "completed_at) VALUES(?,?,'DONE',0,7,'2026-01-01','2026-01-01')", (user_id, key))
            _requests_loadout_and_counter(con, bool(getattr(db, "is_postgres", False)))
            rows = {(int(r["user_id"]), r["node_key"]) for r in con.execute("SELECT user_id, node_key FROM user_research")}
            self.assertEqual(rows, {(kai, "neu_instantanea"), (zed, "neu_instantanea")})
            self.assertIsNone(con.execute("SELECT 1 FROM research_nodes WHERE node_key='neu_paciente'").fetchone())
            refund = con.execute("SELECT data_balance FROM user_economy WHERE user_id=?", (zed,)).fetchone()
            self.assertEqual(int(refund["data_balance"]), 7)                         # had both: DATA back
            effect = con.execute("SELECT effect FROM research_nodes WHERE node_key='neu_instantanea'").fetchone()
            self.assertIn("CONTRA-ATAQUE", effect["effect"])


class PunchTests(unittest.TestCase):
    def test_vigor_hits_harder_tecnica_lands_both_make_a_big_punch(self):
        def ficha(vigor, tecnica):
            return {"atributos": {"vigor": vigor, "tecnica": tecnica, "mente": 0, "nucleo": 0}}

        self.assertEqual(punch_expr(ficha(0, 0)), "1d4+vigor/2")
        self.assertEqual(punch_expr(ficha(4, 0)), "1d4+vigor/2")                     # strong, but no ponto certo
        self.assertEqual(punch_expr(ficha(4, 4)), "1d4+vigor/2+2")                   # both: the big punch
        self.assertEqual(punch_expr(ficha(2, 4)), "1d4+vigor/2+1")
        self.assertIn("= 5-8", punch_text(ficha(4, 4)))
        die = with_punch(ficha(3, 3))["dados"]["custom"]["Soco"]
        self.assertEqual((die["acerto"], die["alcance_max"]), ("1d20+tecnica", 1))


class SelfHitTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.env.sheets.update_sheet(self.env.kai_sheet, self.env.gm, custom_dice={
            "instavel": {"expr": "1d4+2", "categoria": "poder", "si_mesmo": "SEMPRE"},
            "explosao": {"expr": "2", "categoria": "poder", "si_mesmo": "AREA",
                         "ataque": {"tipo": "AREA", "alcance": 5, "raio": 1}},
            "aura": {"expr": "-3", "si_mesmo": "SEMPRE"},
            "bomba": {"expr": "1d4", "categoria": "poder", "ataque": {"tipo": "AREA", "alcance": 5, "raio": 1}},
        })

    def tearDown(self):
        self.env.close()

    def test_clean(self):
        self.assertEqual([clean_self_hit(v) for v in ("", "nao", "area", "Área", "always", "SEMPRE")],
                         ["", "", "AREA", "AREA", "SEMPRE", "SEMPRE"])
        with self.assertRaises(ValueError):
            clean_self_hit("sometimes")

    def test_always_hits_its_user_too(self):
        env = self.env
        fight = env.battle()
        before = env.hp(env.kai_pin)
        result = fight.damage_roll(env.kai_pin, "instavel", env.thug, env.gm)
        self.assertGreater(result["self_hit"]["total"], 2)
        self.assertEqual(env.hp(env.kai_pin), before - result["self_hit"]["total"])
        self.assertTrue(any("caught by their own instavel" in line
                            for line in fight.session_state(env.session, env.gm)["session"]["log"]))

    def test_a_negative_one_heals_its_user(self):
        env = self.env
        fight = env.battle()
        fight.update_pin(env.kai_pin, env.gm, hp=10)
        fight.damage_roll(env.kai_pin, "aura", env.ally, env.gm)
        self.assertEqual(env.hp(env.kai_pin), 13)

    def test_in_its_area_only_when_you_stand_there(self):
        env = self.env
        fight = env.battle()
        before = env.hp(env.kai_pin)
        far = fight.damage_roll(env.kai_pin, "explosao", None, env.gm, aim=(6, 6))       # far away: safe
        self.assertIsNone(far["self_hit"])
        self.assertEqual(env.hp(env.kai_pin), before)
        with env.db.connect() as con:
            con.execute("UPDATE battle_pins SET flags_json='{}' WHERE id=?", (env.kai_pin,))   # (a new action)
        near = fight.damage_roll(env.kai_pin, "explosao", None, env.gm, aim=(3, 2))      # Kai stands in it
        self.assertEqual(near["self_hit"]["total"], 2)
        self.assertEqual(env.hp(env.kai_pin), before - 2)
        with env.db.connect() as con:
            con.execute("UPDATE battle_pins SET flags_json='{}' WHERE id=?", (env.kai_pin,))
        plain = fight.damage_roll(env.kai_pin, "bomba", None, env.gm, aim=(3, 2))        # no SELF: never
        self.assertIsNone(plain["self_hit"])


class CarryFixTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()

    def tearDown(self):
        self.env.close()

    def test_carrying_survives_the_battle_starting_and_ending(self):
        env = self.env
        fight = env.battle()
        fight.carry(env.kai_pin, env.ally, "COSTAS", env.gm)
        fight.end_battle(env.session, env.gm)
        self.assertEqual(env.pin(env.ally)["carried_by"], env.kai_pin)
        fight.start_battle(env.session, env.gm)
        ally, kai = env.pin(env.ally), env.pin(env.kai_pin)
        self.assertEqual(ally["carried_by"], env.kai_pin)
        self.assertEqual((ally["grid_x"], ally["grid_y"]), (kai["grid_x"], kai["grid_y"]))

    def test_a_carried_pin_has_no_range_and_never_blocks_its_carrier(self):
        from app.battle import movement_blockers
        env = self.env
        fight = env.battle()
        fight.carry(env.kai_pin, env.thug, "COLO", env.gm)                          # (the GM may carry anyone)
        with env.db.connect() as con:
            thug = dict(con.execute("SELECT * FROM battle_pins WHERE id=?", (env.thug,)).fetchone())
            session = fight._session(con, env.session)
            self.assertEqual(fight._reach(con, session, thug), {})
        pins = env.fight.session_state(env.session, env.gm)["pins"]
        kai = next(p for p in pins if p["id"] == env.kai_pin)
        blockers, occupied = movement_blockers(pins, kai)
        self.assertNotIn((kai["grid_x"], kai["grid_y"]), blockers | occupied)

    def test_who_follows_the_carried_one_comes_along(self):
        env = self.env
        fight = env.battle()
        fight.carry(env.kai_pin, env.ally, "COSTAS", env.gm)
        fight.set_follow(env.zed_pin, env.ally, env.gm)
        fight.move_pin(env.kai_pin, 2, 6, env.gm)
        zed = env.pin(env.zed_pin)
        self.assertLessEqual(max(abs(zed["grid_x"] - 2), abs(zed["grid_y"] - 6)), 1)

    def test_the_map_picks_the_carrier_and_never_drags_the_carried_one(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtWidgets import QApplication
        from app.qt_session import CELL, BattleBoard
        QApplication.instance() or QApplication([])
        env = self.env
        fight = env.battle()
        fight.carry(env.kai_pin, env.ally, "COLO", env.gm)
        board = BattleBoard()
        board.set_state(fight.session_state(env.session, env.gm), env.gm)
        kai = board.tokens[env.kai_pin]
        self.assertEqual(board.token_at(kai.pos()), env.kai_pin)                     # the carrier's centre
        self.assertEqual(board.token_at(kai.pos() + QPointF(CELL * 0.08, 0)), env.kai_pin)
        ally = board.tokens[env.ally]
        self.assertEqual(board.token_at(ally.pos()), env.ally)                       # right on the small one
        self.assertFalse(board.can_move(ally.pin))
        self.assertTrue(board.can_move(kai.pin))


class ItemLifeTests(unittest.TestCase):
    def setUp(self):
        self.db, self.gm, self.kai, self.zed, self.sheets, self.sheet = _cast(requests=False)
        self.inv = InventoryService(self.db, rng=random.Random(5))
        self.ops = OperationService(self.db)

    def items(self):
        return self.inv.inventory(self.sheet, self.kai)["items"]

    def hold(self, item, quantity, ops=None):
        """Kai buys ``quantity`` of the arsenal item (10.24: cart, then BUY: into his ficha)."""
        with self.db.connect() as con:
            con.execute("UPDATE users SET credit_grade='SUPERINTENDENTE' WHERE id=?", (self.kai,))   # (no tier limits)
        for _ in range(quantity):
            self.ops.acquire_arsenal_item(self.kai, item)
        return self.ops.buy_cart(self.kai)

    def test_uses_and_operations(self):
        kit = self.inv.save_item_type(self.gm, "Kit", "CONSUMIVEL", spec={"uso": {"vida": "1"}, "usos": 2,
                                                                         "duracao": 2})
        self.inv.give_item(self.sheet, kit, 2, self.gm)
        row = self.items()[0]
        self.assertEqual((row["uses_left"], row["ops_left"], row["quantity"]), (2, 2, 2))
        self.assertIn("2 uses left", row["life"])
        self.inv.use_item(row["id"], self.kai)
        self.assertEqual((self.items()[0]["uses_left"], self.items()[0]["quantity"]), (1, 2))
        self.inv.use_item(row["id"], self.kai)                                       # the last use: one unit gone
        self.assertEqual((self.items()[0]["uses_left"], self.items()[0]["quantity"]), (2, 1))
        with self.db.connect() as con:
            wear_items(con, [self.kai])
        self.assertEqual(self.items()[0]["ops_left"], 1)
        with self.db.connect() as con:
            wear_items(con, [self.kai])
        self.assertEqual(self.items(), [])                                           # worn out
        self.assertIn("Items worn out", _notes(self.db, self.kai))

    def test_an_items_attack_spends_its_uses_in_battle(self):
        env = Env()
        try:
            inv = InventoryService(env.db, rng=random.Random(5))
            gun = inv.save_item_type(env.gm, "Pistola Velha", "ARMA", spec={
                "ataque": {"expr": "1d4", "categoria": "arma"}, "usos": 1})
            row = inv.give_item(env.kai_sheet, gun, 1, env.gm)
            inv.equip(row, env.kai)
            fight = env.battle()
            fight.damage_roll(env.kai_pin, "Pistola Velha", env.thug, env.gm)
            self.assertEqual(inv.inventory(env.kai_sheet, env.kai)["items"], [])     # its only use
            self.assertNotIn("Pistola Velha", env.data()["dados"]["custom"])
        finally:
            env.close()

    def test_bought_items_are_ordinary_items_with_their_life(self):
        item = self.ops.save_arsenal_item("Granada", "boom", 1, "", True, 0, 0, 5, self.gm, durability_ops=2,
                                          uses=1)
        result = self.hold(item, 2)
        self.assertEqual((result["items"], result["sheet"]), (["Granada ×2"], "Kai"))
        rows = self.items()
        self.assertEqual([(r["name"], r["uses_left"], r["ops_left"], r["arsenal_item_id"]) for r in rows],
                         [("Granada", 1, 2, item)] * 2)                         # (an APETRECHO: one row each)
        self.assertEqual(self.ops.user_loadout(self.kai), [])                      # the cart emptied
        with self.db.connect() as con:
            wear_items(con, [self.kai])
        self.assertEqual([r["ops_left"] for r in self.items()], [1, 1])             # they wear like any item
        row = self.items()[0]
        with self.db.connect() as con:
            from app.inventory import spend_item_use
            spend_item_use(con, row["id"])                                       # its last use
        self.assertEqual(len(self.items()), 1)

    def test_the_gm_links_an_arsenal_item_to_a_catalog_weapon(self):
        rifle = self.inv.save_item_type(self.gm, "Rifle", "ARMA", spec={"ataque": {"expr": "1d10"}})
        item = self.ops.save_arsenal_item("Rifle de Precisão", "", 2, "", True, 0, 0, 5, self.gm,
                                          item_type_id=rifle)
        self.hold(item, 1)
        rows = self.items()
        # 10.23.1: linked to one arsenal item, the catalog weapon takes its name (one item, in sync)
        self.assertEqual([(r["name"], r["type_id"], r["kind"]) for r in rows], [("Rifle de Precisão", rifle, "ARMA")])


class WhyTests(unittest.TestCase):
    def test_why_these_numbers(self):
        env = Env(perks=("bsh", "neu_reflexos"))
        try:
            inv = InventoryService(env.db)
            vest = inv.save_item_type(env.gm, "Colete", "EQUIPAMENTO", "torso",
                                      spec={"bonus": {"vida": 4, "resistencia": {"arma": 2}}})
            inv.equip(inv.give_item(env.kai_sheet, vest, 1, env.gm), env.kai)
            why = SheetService(env.db).explain(env.kai_sheet, env.kai)
            vida = next(row for row in why["rows"] if "VIDA" in row["what"])
            self.assertEqual(vida["total"], env.data()["vida"])
            self.assertTrue(any("Biologia Sobre-Humana" in part for part in vida["parts"]))
            self.assertTrue(any("Colete" in part for part in vida["parts"]))
            self.assertIn("Reflexos Aprimorados", [name for name, _text in why["perks"]])
            self.assertIn("SOCO", why["punch"])
            with self.assertRaises(PermissionError):
                SheetService(env.db).explain(env.kai_sheet, env.zed)
            plain = explain_ficha({"atributos": {"vigor": 1}})
            self.assertFalse(plain["research"])
        finally:
            env.close()


class ScreenTests(unittest.TestCase):
    def test_requests_dialog_and_the_players_send_button(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from app.qt_fichas import SheetRequestsDialog, why_html
        db, gm, kai, _zed, sheets, sheet = _cast()
        sheets.update_sheet(sheet, kai, attributes={"vigor": 3})

        class _Main:
            user = {"id": gm, "role": "ADMIN"}

            def __init__(self):
                self.sheets = sheets

            @staticmethod
            def _run(operation, success, _label="", **_k):
                return success(operation())

        dialog = SheetRequestsDialog(None, _Main(), True)
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertIn("VIGOR 2 → 3", dialog.table.item(0, 3).text())
        dialog._decide(True)
        self.assertEqual(dialog.table.rowCount(), 0)
        self.assertEqual(dialog.decided.count(), 1)
        dialog.close()                                                              # (QDialog.done still works)
        self.assertEqual(sheets.get_sheet(sheet, gm)["data"]["atributos"]["vigor"], 3)
        self.assertIn("VIDA", why_html(sheets.explain(sheet, kai)))


if __name__ == "__main__":
    unittest.main()

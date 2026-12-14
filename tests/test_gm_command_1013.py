"""order.txt (10.13.1): the GM has no character: a COMMAND box acts with
any pin, enemies keep saved attacks, and they are aimed on the map."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.battle import BattleService, clean_npc_attacks  # noqa: E402
from app.database import LSHDatabase  # noqa: E402
from app.fichas import SheetService  # noqa: E402
from app.layouts import LayoutService  # noqa: E402
from app.operations import OperationService  # noqa: E402

OperationService.require_mission = False

GARRA = {"nome": "Garra", "acerto": "1d20+3", "dano": "2d4", "categoria": "fisico"}
ONDA = {"nome": "Onda", "acerto": "1d20", "dano": "1d6", "categoria": "poder",
        "ataque": {"tipo": "LINHA", "alcance": 8, "largura": 3}}


class _Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        value = self.values.pop(0)
        assert low <= value <= high, (value, low, high)
        return value


class CommandServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "gm.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.kai = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.kai, "42", self.gm)
        self.sheet = self.sheets.create_sheet("Kai", 2, 2, 1, 1, self.kai)          # VIDA 30
        OperationService(self.db).start_operation("Op", [self.kai], self.gm)
        self.battle = BattleService(self.db, rng=_Dice(15))
        self.session = self.battle.create_session("Docas", 12, 8, self.gm)
        self.me = self.battle.add_pin(self.session, "PLAYER", "Kai", self.gm, sheet_id=self.sheet, x=5, y=3)
        self.thug = self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, max_hp=20, preset_initiative=1,
                                        x=1, y=3)
        self.brute = self.battle.add_pin(self.session, "ENEMY", "Brute", self.gm, max_hp=20, preset_initiative=2,
                                         x=7, y=3)

    def tearDown(self):
        self.temp.cleanup()

    def live(self, *dice):
        self.battle.start_battle(self.session, self.gm)
        self.battle.roll_initiative_for_discord("42")
        self.battle.rng = _Dice(*dice)

    def pin(self, pin_id, viewer=None):
        state = self.battle.session_state(self.session, viewer or self.gm)
        return next((p for p in state["pins"] if p["id"] == pin_id), None)

    def test_attacks_are_checked(self):
        self.assertEqual(clean_npc_attacks([{"nome": " Garra ", "dano": "2d4"}])[0],
                         {"nome": "Garra", "acerto": "1d20", "dano": "2d4", "categoria": "fisico"})
        for bad in ([{"nome": "", "dano": "1"}], [{"nome": "x"}], [{"nome": "x", "dano": "2d4", "acerto": "bla"}],
                    [{"nome": "x", "dano": "1"}, {"nome": "X", "dano": "2"}], [{"nome": str(i), "dano": "1"}
                                                                               for i in range(13)]):
            with self.assertRaises(ValueError):
                clean_npc_attacks(bad)
        self.assertEqual(clean_npc_attacks([ONDA])[0]["ataque"]["largura"], 3)

    def test_only_the_gm_saves_and_sees_them(self):
        with self.assertRaises(PermissionError):
            self.battle.set_npc_attacks(self.thug, [GARRA], self.kai)
        self.battle.set_npc_attacks(self.thug, [GARRA, ONDA], self.gm)
        self.assertEqual([a["nome"] for a in self.pin(self.thug)["npc_attacks"]], ["Garra", "Onda"])
        self.live()
        player_view = self.pin(self.thug, self.kai)
        self.assertNotIn("npc_attacks", player_view)
        self.assertNotIn("attacks_json", player_view)

    def test_a_shape_attack_hits_everyone_and_the_player_reacts_first(self):
        # Thug's wave towards the east: Kai (a player: reacts first) and Brute (shares one DANO).
        self.live(12, 4)
        result = self.battle.npc_attack(self.thug, None, "Onda", "1d20", "1d6", self.gm, aim=(9, 3),
                                        ataque=ONDA["ataque"], categoria="poder")
        self.assertEqual(sorted(result["targets"]), ["Brute", "Kai"])
        self.assertTrue(result["waiting"])
        self.assertEqual(self.pin(self.brute)["hp"], 16)                 # the shared DANO 4
        mine = self.battle.session_state(self.session, self.kai)["reactions"]
        self.assertEqual([r["attacker"] for r in mine], ["Thug"])
        self.assertNotIn("acerto", mine[0])                              # the player doesn't know it

    def test_a_shape_needs_a_cell(self):
        self.live()
        with self.assertRaisesRegex(ValueError, "Click"):
            self.battle.npc_attack(self.thug, None, "Onda", "1d20", "1d6", self.gm, ataque=ONDA["ataque"])

    def test_layouts_keep_the_saved_attacks(self):
        self.battle.set_npc_attacks(self.thug, [GARRA], self.gm)
        layouts = LayoutService(self.db)
        layout_id = layouts.layout_from_session(self.session, self.gm, "Docas")
        saved = layouts.get_layout(layout_id, self.gm)
        thug = next(p for p in saved["pins"] if p["name"] == "Thug")
        self.assertEqual(thug["attacks"][0]["nome"], "Garra")
        new = layouts.apply_layout(layout_id, self.gm, with_players=False)
        new_session = new["session_id"] if isinstance(new, dict) else new
        state = self.battle.session_state(new_session, self.gm)
        self.assertEqual(next(p for p in state["pins"] if p["name"] == "Thug")["npc_attacks"][0]["dano"], "2d4")


class CommandPanelQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.service = CommandServiceTests("test_attacks_are_checked")
        self.service.setUp()
        svc = self.service
        svc.battle.set_npc_attacks(svc.thug, [GARRA, ONDA], svc.gm)
        svc.battle.start_battle(svc.session, svc.gm)
        svc.battle.roll_initiative_for_discord("42")

        class _Auth:
            _db = svc.db
            _user = {"id": svc.gm, "role": "ADMIN", "clearance": 5, "display_name": "GM", "rank": "AGENTE"}
            status = "DATABASE ONLINE"

            def run_background(self, operation, success, failure):
                return False

            def logout(self):
                pass

        from qt_app import MainWindow
        self.window = MainWindow(_Auth())
        self.window.show()
        self.window._session_id = lambda: svc.session
        self.calls = []
        self.window._run = lambda operation, success, label="", **_k: self.calls.append(label)
        from PySide6.QtWidgets import QStackedWidget
        page, parent = self.window.battle_cmd_box, self.window.battle_cmd_box.parentWidget()
        while parent is not None and not isinstance(parent, QStackedWidget):
            page, parent = parent, parent.parentWidget()
        parent.setCurrentWidget(page)

    def tearDown(self):
        self.window.close()
        self.service.tearDown()

    def show(self):
        svc = self.service
        self.window._show_session_state(svc.battle.session_state(svc.session, svc.gm))
        self.app.processEvents()

    def turn_to(self, pin_id):
        svc = self.service
        while svc.battle.session_state(svc.session, svc.gm)["session"]["turn_pin_id"] != pin_id:
            svc.battle.next_turn(svc.session, svc.gm)

    def attack_buttons(self):
        from PySide6.QtWidgets import QPushButton
        return [b for b in self.window.battle_cmd_attack_list.findChildren(QPushButton)]

    def test_following_the_turn_commands_the_enemy(self):
        self.turn_to(self.service.thug)
        self.show()
        self.assertFalse(self.window.battle_cmd_box.isHidden())
        self.assertEqual(self.window.battle_board.selected_pin, self.service.thug)
        self.assertIn("ITS TURN", self.window.battle_cmd_card.text())
        self.assertEqual([b.text().split()[0] for b in self.attack_buttons()], ["Garra", "Onda"])
        self.assertTrue(self.window.battle_cmd_rolls.isHidden())          # no ficha: its saved attacks

    def test_pick_an_attack_then_click_the_target(self):
        from unittest import mock
        self.turn_to(self.service.thug)
        self.show()
        self.attack_buttons()[0].click()                                  # Garra: single target
        board = self.window.battle_board
        self.assertTrue(board.aiming())
        self.assertIn((5, 3), board.target_cells()[0])
        svc = self.service
        # 11.0.20: the saved attack is read again with the roll (battle_gm / fire_npc_attack)
        with mock.patch.object(self.window.battle, "fire_npc_attack") as attack:
            self.window._run = lambda operation, success, label="", **_k: operation()
            board.attackRequested.emit(5, 3)
        args, _kwargs = attack.call_args
        self.assertEqual(args[:5], (svc.thug, 0, "Garra", svc.me, None))      # pin, index, name, target, aim
        self.assertFalse(board.aiming())

    def test_a_shape_attack_is_cast_where_you_click(self):
        from unittest import mock
        self.turn_to(self.service.thug)
        self.show()
        self.attack_buttons()[1].click()                                  # Onda: a wave
        svc = self.service
        with mock.patch.object(self.window.battle, "fire_npc_attack") as attack:
            self.window._run = lambda operation, success, label="", **_k: operation()
            self.window.battle_board.attackRequested.emit(4, 3)
        args, _kwargs = attack.call_args
        self.assertEqual((args[1], args[2], args[3], args[4]), (1, "Onda", None, (4, 3)))

    def test_choosing_another_pin_from_the_list(self):
        self.show()
        pick = self.window.battle_cmd_pick
        pick.setCurrentIndex(pick.findData(self.service.brute))
        self.window._command_picked(pick.currentIndex())
        self.assertEqual(self.window.battle_board.selected_pin, self.service.brute)


if __name__ == "__main__":
    unittest.main()


class BattleLayoutQtTests(CommandPanelQtTests):
    """order.txt: the TURN ORDER floats over the map, LOG is a button, a
    pin's details pop out (double-click)."""

    def test_following_the_turn_commands_the_enemy(self):
        pass                                   # (inherited ones run in CommandPanelQtTests)

    test_pick_an_attack_then_click_the_target = test_following_the_turn_commands_the_enemy
    test_a_shape_attack_is_cast_where_you_click = test_following_the_turn_commands_the_enemy
    test_choosing_another_pin_from_the_list = test_following_the_turn_commands_the_enemy

    def test_turn_order_floats_and_folds(self):
        from qt_session import FloatingPanel
        self.show()
        panel = self.window.turn_order_panel
        self.assertIsInstance(panel, FloatingPanel)
        self.assertIs(panel.parentWidget(), self.window.battle_board)
        self.assertFalse(panel.isHidden())
        self.assertEqual(self.window.turn_order_list.count(), 3)
        panel.set_collapsed(True, notify=False)
        self.assertTrue(self.window.turn_order_list.isHidden())
        panel.set_collapsed(False, notify=False)
        self.assertFalse(self.window.turn_order_list.isHidden())

    def test_log_is_a_button_and_pins_pop_out(self):
        self.show()
        self.window._open_battle_log()
        self.assertTrue(self.window._log_window.isVisible())
        self.assertGreater(self.window.battle_log.count(), 0)
        self.window.battle_board.pinDoubleClicked.emit(self.service.brute)
        self.assertTrue(self.window._pin_window.isVisible())
        self.assertIn("Brute", self.window._pin_window.windowTitle())
        self.assertEqual(self.window.battle_board.selected_pin, self.service.brute)
        self.window._log_window.close()
        self.window._pin_window.close()

"""10.13 order: each attack type has its own variables (a water wave = a
wide beam with a range and a width), in the app editor and the bot."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.targeting import KIND_FIELDS, KINDS, Board, ability_text, clean_ability, resolve  # noqa: E402

BOT = Path(__file__).resolve().parents[2] / "discord-bot"
PINS = [
    {"id": 1, "grid_x": 1, "grid_y": 5, "kind": "PLAYER"},
    {"id": 2, "grid_x": 5, "grid_y": 4, "kind": "ENEMY"},
    {"id": 3, "grid_x": 7, "grid_y": 6, "kind": "ENEMY"},
    {"id": 4, "grid_x": 7, "grid_y": 5, "kind": "ENEMY"},
]


class WidthTests(unittest.TestCase):
    def board(self, walls=None):
        return Board(12, 11, walls or {}, PINS)

    def test_width_is_kept_odd_and_shown(self):
        self.assertEqual(clean_ability({"tipo": "LINHA"})["largura"], 1)
        self.assertEqual(clean_ability({"tipo": "LINHA", "largura": 2})["largura"], 3)
        self.assertEqual(clean_ability({"tipo": "LINHA", "largura": 99})["largura"], 9)
        self.assertEqual(clean_ability({"tipo": "LINHA", "largura": "x"})["largura"], 1)
        self.assertIn("largura 3", ability_text({"tipo": "LINHA", "largura": 3}))
        ability = clean_ability({"tipo": "LINHA", "largura": 5})
        self.assertEqual(clean_ability(ability), ability)

    def test_a_water_wave_hits_everyone_in_its_band(self):
        wave = {"tipo": "LINHA", "alcance": 8, "largura": 3}
        shot = resolve((1, 5), wave, (9, 5), self.board(), PINS[0])
        self.assertEqual({pin["id"] for pin in shot["hits"]}, {2, 3, 4})
        self.assertTrue({(5, 4), (5, 6), (8, 4)} <= shot["area"])
        thin = resolve((1, 5), {"tipo": "LINHA", "alcance": 8}, (9, 5), self.board(), PINS[0])
        self.assertEqual([pin["id"] for pin in thin["hits"]], [4])

    def test_a_wide_projectile_stops_at_the_first_row_it_meets(self):
        shot = resolve((1, 5), {"tipo": "PROJETIL", "alcance": 8, "largura": 3}, (9, 5), self.board(), PINS[0])
        self.assertEqual([pin["id"] for pin in shot["hits"]], [2])
        self.assertEqual(shot["impact"], (5, 5))

    def test_walls_stay_out_of_the_band(self):
        shot = resolve((1, 5), {"tipo": "LINHA", "alcance": 8, "largura": 3}, (9, 5),
                       self.board({"4,6": "WALL"}), PINS[0])
        self.assertNotIn((4, 6), shot["area"])

    def test_every_type_lists_the_settings_it_uses(self):
        self.assertEqual(set(KIND_FIELDS), set(KINDS))
        self.assertIn("largura", KIND_FIELDS["LINHA"])
        self.assertIn("saltos", KIND_FIELDS["CORRENTE"])
        self.assertNotIn("saltos", KIND_FIELDS["LINHA"])


class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def visible(self, dialog):
        return {key for key, widget in dialog.fields.items() if dialog.form.isRowVisible(widget)}

    def test_each_type_shows_its_own_settings(self):
        from app.qt_targeting import AttackDialog
        wave = AttackDialog(None, {"tipo": "LINHA", "alcance": 6, "largura": 3}, "onda")
        self.assertIn("largura", self.visible(wave))
        self.assertNotIn("saltos", self.visible(wave))
        self.assertEqual(wave.spec()["largura"], 3)
        chain = AttackDialog(None, {"tipo": "CORRENTE"}, "raio")
        self.assertTrue({"saltos", "distancia_salto"} <= self.visible(chain))
        self.assertNotIn("largura", self.visible(chain))
        chain.kind.setCurrentIndex(chain.kind.findData("LINHA"))
        self.assertIn("largura", self.visible(chain))
        chain.width_spin.setValue(5)
        self.assertEqual(chain.spec()["largura"], 5)

    def test_a_saved_mix_opens_with_every_setting(self):
        from app.qt_targeting import AttackDialog
        mixed = AttackDialog(None, {"tipo": "PROJETIL", "duracao": 0, "saltos": 2}, "x")
        self.assertTrue(mixed.all_options.isChecked())
        self.assertEqual(self.visible(mixed), set(mixed.fields))
        plain = AttackDialog(None, {"tipo": "PROJETIL"}, "x")
        self.assertFalse(plain.all_options.isChecked())


class BotTests(unittest.TestCase):
    def setUp(self):
        source = (BOT / "main.py").read_text(encoding="utf-8")
        self.ns = {}
        exec(source[source.index("# !dados ataque: os tipos"):source.index("\ndef acerto_do_dado")], self.ns)

    def test_types_and_variables(self):
        build = self.ns["montar_ataque"]
        wave = clean_ability(build(["onda", "alcance=6"]))
        self.assertEqual((wave["tipo"], wave["alcance"], wave["largura"]), ("LINHA", 6, 3))
        area = clean_ability(build(["area", "alcance=5", "tamanho=2", "forma=cruz", "por_cima"]))
        self.assertEqual((area["aoe"], area["raio"], area["trajetoria"]), ("CRUZ", 2, "ARCO"))
        chain = clean_ability(build(["corrente", "saltos=3", "salto=4", "afeta=inimigos"]))
        self.assertEqual((chain["saltos"], chain["distancia_salto"], chain["afeta"]), (3, 4, "INIMIGOS"))
        trap = clean_ability(build(["colocacao", "deixa=armadilha", "duracao=2"]))
        self.assertEqual((trap["efeito"], trap["duracao"]), ("ARMADILHA", 2))

    def test_the_old_range_form_still_works(self):
        build = self.ns["montar_ataque"]
        plain = clean_ability(build(["6"]))
        self.assertEqual((plain["tipo"], plain["alcance"], plain["trajetoria"]), ("PROJETIL", 6, "RETA"))
        kept = build(["8"], {"tipo": "LINHA", "alcance": 3, "largura": 3})
        self.assertEqual((kept["tipo"], kept["alcance"], kept["largura"]), ("LINHA", 8, 3))

    def test_bad_input_is_explained(self):
        build = self.ns["montar_ataque"]
        for words in (["bla"], ["linha", "largura=x"], ["linha", "cor=azul"], ["linha", "forma=hexagono"], ["99"]):
            with self.assertRaises(ValueError):
                build(words)


if __name__ == "__main__":
    unittest.main()


class ClickTheTargetQtTests(unittest.TestCase):
    """order.txt: choose the attack, click the target on the map, it rolls
    (an optional "are you sure?" in PREFERENCES)."""

    @classmethod
    def setUpClass(cls):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        import tempfile
        from app.battle import BattleService
        from app.database import LSHDatabase
        from app.fichas import SheetService
        from app.operations import OperationService
        OperationService.require_mission = False
        self.temp = tempfile.TemporaryDirectory()
        db = LSHDatabase(Path(self.temp.name) / "click.sqlite3")
        gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        kai = db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        sheets = SheetService(db)
        sheets.set_discord_id(kai, "42", gm)
        sheet = sheets.create_sheet("Kai", 2, 2, 1, 1, kai)
        sheets.update_sheet(sheet, kai, custom_dice={
            "soco": {"expr": "1d6"},
            "onda": {"expr": "1d4", "ataque": {"tipo": "LINHA", "alcance": 6, "largura": 3}}})
        OperationService(db).start_operation("Op", [kai], gm)
        battle = BattleService(db)
        self.session = battle.create_session("Docas", 12, 8, gm)
        self.me = battle.add_pin(self.session, "PLAYER", "Kai", gm, sheet_id=sheet, x=1, y=1)
        self.thug = battle.add_pin(self.session, "ENEMY", "Thug", gm, max_hp=30, preset_initiative=1, x=9, y=6)
        battle.start_battle(self.session, gm)
        battle.roll_initiative_for_discord("42")

        class _Auth:
            _db = db
            _user = {"id": kai, "role": "AGENTE", "clearance": 5, "display_name": "Kai", "rank": "AGENTE"}
            status = "DATABASE ONLINE"

            def run_background(self, operation, success, failure):
                return False

            def logout(self):
                pass

        from qt_app import MainWindow
        self.window = MainWindow(_Auth())
        self.window.show()
        self.window._live_battle_id = self.session
        self.window._session_id = lambda: self.session
        from PySide6.QtWidgets import QStackedWidget
        page, parent = self.window.battle_me_box, self.window.battle_me_box.parentWidget()
        while parent is not None and not isinstance(parent, QStackedWidget):
            page, parent = parent, parent.parentWidget()
        parent.setCurrentWidget(page)                            # the BATTLE page on screen
        self.window._show_session_state(battle.session_state(self.session, kai))
        self.app.processEvents()
        self.rolled = []
        self.window._battle_roll = lambda *args, **kwargs: self.rolled.append((args, kwargs))
        from PySide6.QtWidgets import QComboBox
        self.dice = self.window.battle_me_rolls.findChildren(QComboBox)[0]

    def tearDown(self):
        self.window._display_preferences["confirm_attack"] = False
        self.window.close()
        self.temp.cleanup()

    def choose(self, key):
        from PySide6.QtWidgets import QPushButton
        self.dice.setCurrentIndex(self.dice.findData(key))
        self.app.processEvents()
        if not self.window.battle_board.aiming():                # already chosen: press AIM
            aim = next(b for b in self.window.battle_me_rolls.findChildren(QPushButton) if b.text() == "🎯 AIM")
            aim.click()
            self.app.processEvents()

    def test_nothing_is_aimed_until_you_pick(self):
        self.assertFalse(self.window.battle_board.aiming())       # a click on the map can't roll by surprise

    def test_a_plain_die_is_rolled_on_whoever_you_click(self):
        self.choose("soco")
        board = self.window.battle_board
        self.assertTrue(board.aiming())                          # choosing it starts the aim
        self.assertIn((9, 6), board.target_cells()[0])           # far away, over anything: still a target
        self.assertNotIn((1, 1), board.target_cells()[0])        # never yourself
        board.attackRequested.emit(9, 6)
        (pin, key, _result, target), _kw = self.rolled[-1]
        self.assertEqual((pin, key, target), (self.me, "soco", self.thug))
        self.assertFalse(board.aiming())                         # one roll, then the aim ends

    def test_an_attack_shape_is_cast_where_you_click(self):
        self.choose("onda")
        self.assertEqual(self.window.battle_board.attack[1]["largura"], 3)
        self.window.battle_board.attackRequested.emit(4, 1)
        args, kwargs = self.rolled[-1]
        self.assertEqual((args[1], kwargs.get("area"), kwargs.get("aim")), ("onda", True, (4, 1)))

    def test_are_you_sure_can_say_no(self):
        from unittest import mock
        from PySide6.QtWidgets import QMessageBox
        self.window._display_preferences["confirm_attack"] = True
        self.choose("soco")
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as asked:
            self.window.battle_board.attackRequested.emit(9, 6)
        self.assertIn("Thug", asked.call_args.args[2])
        self.assertEqual(self.rolled, [])
        self.assertTrue(self.window.battle_board.aiming())       # still aiming: pick another target
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.battle_board.attackRequested.emit(9, 6)
        self.assertEqual(len(self.rolled), 1)

    def test_the_preference_is_saved(self):
        from app.postgres_connection import load_app_preferences
        self.assertIn("confirm_attack", load_app_preferences())

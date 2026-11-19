"""10.9.0 (order.txt): FV regen per turn, FV cost on damage dice, area radius
0, wheel behaviour on the ficha / battle board, and the soundboard shared with
the Discord bot."""
import json
import os
import random
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.battle import BattleService, fv_regen_amount
from app.targeting import Board, resolve
from app.database import LSHDatabase
from app.fichas import SheetService, clean_attack, clean_fv_cost, fv_cost_range
from app.operations import OperationService
from app.soundboard import SoundboardService, battle_outcome_of, clean_battle_music

OperationService.require_mission = False


class _Rng(random.Random):
    pass


class FvAndAreaRuleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "rules.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.raiva = self.db.create_user("raiva", "Raiva", "secure-password-456", rank="AGENTE")
        self.sheets = SheetService(self.db, rng=_Rng(1))
        self.sheets.set_discord_id(self.raiva, "566326788955832331", self.gm)
        self.sheets.import_fichas({
            "Raiva": {"dono": 566326788955832331, "principal": True,
                      "atributos": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
                      "vida": 60, "vida_atual": 60, "forca_vontade": 50, "forca_vontade_atual": 20,
                      "dados": {"custom": {
                          "fogo": {"expr": "2d3", "modo": "quantitativo", "custo_fv": "3"},
                          "raio": {"expr": "1d6", "modo": "quantitativo", "custo_fv": "1d4"},
                          "soco": {"expr": "1d4", "modo": "quantitativo"},
                      }}},
        }, self.gm)
        self.sheet_id = next(s["id"] for s in self.sheets.list_sheets(self.gm) if s["name"] == "Raiva")
        self.battle = BattleService(self.db, rng=_Rng(7))
        self.operations = OperationService(self.db)
        self.session = self.battle.create_session("Docas", 10, 8, self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def _fv(self):
        return self.sheets.get_sheet(self.sheet_id, self.gm)["data"]["forca_vontade_atual"]

    def _set_fv(self, value):
        with self.db.connect() as con:
            row = con.execute("SELECT data_json FROM character_sheets WHERE id=?", (self.sheet_id,)).fetchone()
            data = json.loads(row["data_json"])
            data["forca_vontade_atual"] = value
            con.execute("UPDATE character_sheets SET data_json=? WHERE id=?", (json.dumps(data), self.sheet_id))

    def _live(self):
        self.operations.start_operation("Op", [self.raiva], self.gm)
        pin = self.battle.add_pin(self.session, "PLAYER", "Raiva", self.gm, sheet_id=self.sheet_id)
        enemy = self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, max_hp=40, preset_initiative=1)
        self.battle.start_battle(self.session, self.gm)
        self.battle.roll_missing(self.session, self.gm)
        return pin, enemy

    def test_regen_is_1d2_plus_half_nucleo(self):
        for seed in range(30):
            details, amount = fv_regen_amount(5, random.Random(seed))
            self.assertIn(amount, (3, 4))                   # 1d2 + 5//2
        self.assertIn(fv_regen_amount(0, random.Random(1))[1], (1, 2))

    def test_fv_comes_back_on_the_pins_own_turn_only(self):
        pin, enemy = self._live()
        state = self.battle.session_state(self.session, self.gm)["session"]
        # Whoever goes first, step until it is Raiva's turn and count the FV.
        for _ in range(4):
            if state["turn_pin_id"] == pin:
                break
            self.battle.next_turn(self.session, self.gm)
            state = self.battle.session_state(self.session, self.gm)["session"]
        first = self._fv()
        self.assertTrue(23 <= first <= 24 or first == 20, first)  # 20 if Raiva went first (no regen yet)
        before = self._fv()
        self.battle.next_turn(self.session, self.gm)      # Thug's turn: nothing for Raiva
        self.assertEqual(self._fv(), before)
        self.battle.next_turn(self.session, self.gm)      # Raiva again: +3 or +4
        self.assertIn(self._fv() - before, (3, 4))
        self._set_fv(49)
        self.battle.next_turn(self.session, self.gm)
        self.battle.next_turn(self.session, self.gm)
        self.assertEqual(self._fv(), 50)                    # never over the maximum

    def test_regen_can_be_switched_off(self):
        self.operations.save_settings({"fv_regen_per_turn": 0}, self.gm)
        pin, _enemy = self._live()
        before = self._fv()
        for _ in range(4):
            self.battle.next_turn(self.session, self.gm)
        self.assertEqual(self._fv(), before)
        with self.assertRaises(ValueError):
            self.operations.save_settings({"fv_regen_per_turn": 2}, self.gm)

    def test_damage_dice_can_cost_fixed_or_rolled_fv(self):
        self.operations.save_settings({"fv_regen_per_turn": 0}, self.gm)
        pin, enemy = self._live()
        roll = self.battle.damage_roll(pin, "fogo", enemy, self.gm)
        self.assertEqual((roll["fv_cost"], self._fv()), (3, 17))
        roll = self.battle.damage_roll(pin, "raio", enemy, self.gm)
        self.assertTrue(1 <= roll["fv_cost"] <= 4)
        self.assertEqual(self._fv(), 17 - roll["fv_cost"])
        free = self.battle.damage_roll(pin, "soco", enemy, self.gm)
        self.assertEqual(free["fv_cost"], 0)
        self._set_fv(2)
        with self.assertRaisesRegex(ValueError, "Not enough FV"):
            self.battle.damage_roll(pin, "fogo", enemy, self.gm)
        self.assertEqual(self._fv(), 2)                     # nothing spent

    def test_fv_cost_is_saved_from_the_ficha_page_and_validated(self):
        self.sheets.update_sheet(self.sheet_id, self.gm, custom_dice={
            "fogo": {"expr": "2d3", "modo": "quantitativo", "custo_fv": "2d2+1"},
            "soco": {"expr": "1d4", "modo": "quantitativo", "custo_fv": "0"},
        })
        custom = self.sheets.get_sheet(self.sheet_id, self.gm)["data"]["dados"]["custom"]
        self.assertEqual(custom["fogo"]["custo_fv"], "2d2+1")
        self.assertNotIn("custo_fv", custom["soco"])
        with self.assertRaises(ValueError):
            self.sheets.update_sheet(self.sheet_id, self.gm,
                                     custom_dice={"fogo": {"expr": "2d3", "custo_fv": "muito"}})
        self.assertEqual(fv_cost_range("2d2+1"), (3, 5))
        self.assertEqual(clean_fv_cost(" 3 "), "3")

    def test_circle_radius_zero_is_a_single_square(self):
        spec = clean_attack({"alcance": 4, "area": "CIRCULO", "raio": 0})
        self.assertEqual(spec["raio"], 0)
        self.assertEqual(resolve((0, 0), spec, (3, 0), Board(10, 10))["area"], {(3, 0)})
        one = clean_attack({"alcance": 4, "area": "CIRCULO", "raio": 1})
        self.assertEqual(len(resolve((0, 0), one, (3, 3), Board(10, 10))["area"]), 9)   # +1 all around
        self.assertEqual(clean_attack({"alcance": 4, "area": "CIRCULO"})["raio"], 1)  # old specs keep 1
        self.assertEqual(clean_attack({"area": "CONE", "raio": 0})["raio"], 3)


class SoundboardServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "sb.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.player = self.db.create_user("p", "Player", "secure-password-456", rank="AGENTE")
        self.sb = SoundboardService(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def test_only_the_gm_manages_it(self):
        with self.assertRaises(PermissionError):
            self.sb.collections(self.player)
        with self.assertRaises(PermissionError):
            self.sb.queue_command(self.player, "STOP")

    def test_bot_json_is_seeded_once_and_shared_both_ways(self):
        data = {"111": {"collections": {
            "Combate": {"dono": 226722084569612289, "songs": [{"title": "Sangue", "query": "sangue", "volume": 20}]},
            "Somber": {"dono": 226722084569612289, "songs": []},
        }}}
        self.assertEqual(self.sb.bot_seed(data, "Combate"), 2)
        self.assertEqual(self.sb.bot_seed(data, "Combate"), 0)          # only the first time
        names = [c["name"] for c in self.sb.collections(self.gm)]
        self.assertEqual(sorted(names), ["Combate", "Somber"])
        # app edits -> bot sees them
        combate = next(c for c in self.sb.collections(self.gm) if c["name"] == "Combate")
        self.sb.save_collection(self.gm, "Combate", combate["songs"] + [
            {"title": "Corre", "query": "corre odp", "volume": 30}], collection_id=combate["id"])
        bot = self.sb.bot_collections(["111"])["111"]
        self.assertEqual([s["title"] for s in bot["Combate"]["songs"]], ["Sangue", "Corre"])
        self.assertEqual(bot["Combate"]["dono"], 226722084569612289)
        # bot edits (!sb) -> app sees them
        self.sb.bot_save("111", {"Novo": {"dono": 5, "songs": [{"title": "x", "query": "y", "volume": 10}]}},
                         ["Somber"])
        self.assertEqual(sorted(c["name"] for c in self.sb.collections(self.gm)), ["Combate", "Novo"])

    def test_a_name_differing_only_in_case_never_touches_the_other_collection(self):
        self.sb.save_collection(self.gm, "Combate", [{"title": "Sangue", "query": "sangue"}])
        self.sb.bot_save("111", {"combate": {"dono": 5, "songs": []}}, [])
        self.sb.bot_save("111", {}, ["combate"])
        collections = self.sb.collections(self.gm)
        self.assertEqual([c["name"] for c in collections], ["Combate"])
        self.assertEqual([s["title"] for s in collections[0]["songs"]], ["Sangue"])
        with self.assertRaisesRegex(ValueError, "already is a collection"):
            self.sb.save_collection(self.gm, "COMBATE", [{"title": "a", "query": "a"}])

    def test_renaming_follows_the_battle_music(self):
        cid = self.sb.save_collection(self.gm, "Luta", [{"title": "a", "query": "a"}])
        self.sb.save_battle_music(self.gm, {"collection": "Luta", "victory_collection": "Luta"})
        self.sb.save_collection(self.gm, "Luta_Final", [{"title": "a", "query": "a"}], collection_id=cid)
        music = self.sb.battle_music(self.gm)
        self.assertEqual((music["collection"], music["victory_collection"]), ("Luta_Final", "Luta_Final"))
        with self.assertRaises(ValueError):
            self.sb.save_collection(self.gm, "com espaço?", [{"title": "a", "query": ""}])

    def test_commands_go_to_the_bot_once_and_come_back_with_a_result(self):
        self.assertFalse(self.sb.bot_status(self.gm)["online"])
        command = self.sb.queue_command(self.gm, "PLAY", collection="Combate", index=1)
        claimed = self.sb.claim_commands()
        self.assertEqual([(c["command"], c["payload"]["collection"]) for c in claimed], [("PLAY", "Combate")])
        self.assertEqual(self.sb.claim_commands(), [])
        self.sb.finish_command(command, True, "Tocando Sangue")
        self.assertEqual(self.sb.command_result(self.gm, command), ("DONE", "Tocando Sangue"))
        self.sb.write_bot_status({"channel": "Mesa", "master": 70})
        status = self.sb.bot_status(self.gm)
        self.assertTrue(status["online"])
        self.assertEqual(status["channel"], "Mesa")

    def test_battle_music_settings_and_outcome(self):
        config = clean_battle_music({"pick": "nonsense", "after": "keep", "volume": 140, "victory_collection": "off"})
        self.assertEqual((config["pick"], config["after"], config["volume"], config["victory_collection"]),
                         ("random", "keep", 100, ""))
        self.sb.bot_set_battle_collection("off")
        self.assertFalse(self.sb.battle_music()["enabled"])
        self.assertEqual(battle_outcome_of([{"kind": "ENEMY", "state": "DEFEATED"},
                                            {"kind": "PLAYER", "state": "HURT"}]), "VICTORY")
        self.assertEqual(battle_outcome_of([{"kind": "ENEMY", "state": "INTACT"},
                                            {"kind": "PLAYER", "state": "DEFEATED"}]), "DEFEAT")
        self.assertEqual(battle_outcome_of([{"kind": "ENEMY", "state": "HURT", "hidden": False}]), "END")


class WheelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _wheel(self, widget, dy=0, dx=0, modifiers=None):
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QApplication
        modifiers = modifiers or Qt.KeyboardModifier.NoModifier
        event = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(dx, dy),
                            Qt.MouseButton.NoButton, modifiers, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(widget, event)

    def test_spin_boxes_ignore_the_wheel_until_clicked(self):
        from PySide6.QtWidgets import QScrollArea, QSpinBox, QVBoxLayout, QWidget
        from app.qt_fichas import WheelGuard
        area = QScrollArea()
        inner = QWidget()
        layout = QVBoxLayout(inner)
        spin = QSpinBox()
        spin.setValue(5)
        layout.addWidget(spin)
        area.setWidget(inner)
        guard = WheelGuard(area)
        guard.guard(inner)
        self._wheel(spin, dy=120)
        self.assertEqual(spin.value(), 5)

    def test_board_wheel_scrolls_and_ctrl_wheel_zooms(self):
        from PySide6.QtCore import Qt
        from app.qt_session import BattleBoard
        board = BattleBoard()
        board.resize(400, 300)
        board.cols, board.rows = 40, 40
        board._rebuild([])
        board.show()
        self.app.processEvents()
        board._user_zoomed = True
        board.resetTransform()
        board.scale(2, 2)
        self.app.processEvents()
        zoom = board.transform().m11()
        v, h = board.verticalScrollBar(), board.horizontalScrollBar()
        v.setValue(v.maximum() // 2)
        h.setValue(h.maximum() // 2)
        start_v, start_h = v.value(), h.value()
        self._wheel(board.viewport(), dy=-120)
        self.assertGreater(v.value(), start_v)              # wheel down scrolls down
        self.assertEqual(board.transform().m11(), zoom)     # ...without zooming
        self._wheel(board.viewport(), dy=-120, modifiers=Qt.KeyboardModifier.ShiftModifier)
        self.assertGreater(h.value(), start_h)              # shift+wheel scrolls sideways
        self._wheel(board.viewport(), dy=120, modifiers=Qt.KeyboardModifier.ControlModifier)
        self.assertGreater(board.transform().m11(), zoom)   # ctrl+wheel zooms in
        board.close()

    def test_aiming_shows_what_stays_on_the_map(self):
        from app.qt_session import BattleBoard, EFFECT_COLORS
        from app.targeting import ability_text
        board = BattleBoard()
        board.set_state({"session": {"grid_cols": 8, "grid_rows": 6}, "pins": [
            {"id": 1, "name": "Eu", "kind": "PLAYER", "grid_x": 0, "grid_y": 0},
            {"id": 2, "name": "Thug", "kind": "ENEMY", "grid_x": 3, "grid_y": 0}]}, 1)

        def colours():
            return {item.brush().color().name() for item in board._preview_items if hasattr(item, "brush")}

        # A trap: its tile shows in the trap colour, and nothing looks "hit".
        board.set_attack(1, {"tipo": "COLOCACAO", "alcance": 4, "efeito": "ARMADILHA", "duracao": 3})
        board._aim_at((2, 0))
        self.assertIn(EFFECT_COLORS["ARMADILHA"], colours())
        self.assertNotIn("#ff4d4d", colours())
        # A zone that also hits now: both the hit tiles and the zone show.
        board.set_attack(1, {"tipo": "AREA", "alcance": 6, "raio": 1, "duracao": 2, "efeito": "ZONA"})
        board._aim_at((3, 0))
        self.assertIn(EFFECT_COLORS["ZONA"], colours())
        # A changed AIM is part of the summary.
        self.assertIn("mira em alguém", ability_text({"tipo": "PROJETIL", "mira": "ALVO", "alcance": 5}))
        self.assertNotIn("mira", ability_text({"tipo": "PROJETIL", "alcance": 5}))
        from app.targeting import Board as _B, resolve as _resolve
        close = _resolve((2, 2), {"tipo": "PROJETIL", "alcance": 5}, (2, 2), _B(6, 6))
        self.assertEqual(close["error"], "Too close (at least 1 block).")          # not "1 blocks"
        # A range-0 cone set to "pick a tile" used to face east only.
        from app.targeting import Board as EngineBoard, resolve as engine_resolve
        west = engine_resolve((4, 4), {"tipo": "CONE", "mira": "CELULA", "alcance": 0, "raio": 2}, (3, 4),
                              EngineBoard(9, 9))
        self.assertTrue(west["ok"])
        self.assertTrue(all(x < 4 for x, _y in west["area"]))
        from app.qt_targeting import AttackDialog
        dialog = AttackDialog(None, {"tipo": "AREA", "alcance": 3})
        dialog.aoe.setCurrentIndex(dialog.aoe.findData("CONE"))
        dialog.range_spin.setValue(0)
        self.assertEqual(dialog.aim.currentData(), "DIRECAO")      # shows what will be saved
        dialog.close()
        board.close()

    def test_board_wheel_classic_zoom_preference(self):
        from PySide6.QtCore import Qt
        from app.qt_session import BattleBoard
        board = BattleBoard()
        board.resize(400, 300)
        board.cols, board.rows = 40, 40
        board._rebuild([])
        board.show()
        self.app.processEvents()
        board.resetTransform()
        board.scale(2, 2)
        BattleBoard.wheel_mode = "ZOOM"
        try:
            zoom = board.transform().m11()
            v = board.verticalScrollBar()
            v.setValue(v.maximum() // 2)
            start_v = v.value()
            self._wheel(board.viewport(), dy=120)
            self.assertGreater(board.transform().m11(), zoom)          # the wheel zooms
            zoom = board.transform().m11()
            self._wheel(board.viewport(), dy=-120, modifiers=Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(board.transform().m11(), zoom)            # ctrl+wheel scrolls instead
            self.assertNotEqual(v.value(), start_v)
        finally:
            BattleBoard.wheel_mode = "GOOGLE"
            board.close()

    def test_map_wheel_preference_is_validated(self):
        from unittest import mock
        from app import postgres_connection
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "preferences.json"
            with mock.patch.object(postgres_connection, "_preferences_path", return_value=path):
                self.assertEqual(postgres_connection.load_app_preferences()["map_wheel"], "GOOGLE")
                postgres_connection.save_app_preferences(map_wheel="ZOOM")
                self.assertEqual(postgres_connection.load_app_preferences()["map_wheel"], "ZOOM")
                path.write_text(json.dumps({"map_wheel": "weird"}), encoding="utf-8")
                self.assertEqual(postgres_connection.load_app_preferences()["map_wheel"], "GOOGLE")


if __name__ == "__main__":
    unittest.main()

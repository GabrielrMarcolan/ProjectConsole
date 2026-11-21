"""10.13 step 10: the GM's MAP EDITOR templates (save, load into a battle)."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import tempfile
import unittest
from pathlib import Path

from app.battle import BattleService
from app.database import LSHDatabase
from app.fichas import SheetService
from app.layouts import LayoutService, clean_layout
from app.operations import OperationService

OperationService.require_mission = False


def layout(**changes):
    data = {
        "name": "Docas", "description": "warehouse fight", "cols": 10, "rows": 8,
        "tiles": {"3,3": "WALL", "4,3": "wall", "9,9": "WALL", "5,5": "FLOOR", "6,6": "WATER"},
        "pins": [
            {"kind": "ENEMY", "name": "Thug", "x": 8, "y": 1, "max_hp": 20, "preset_initiative": 7},
            {"kind": "ENEMY", "name": "Sniper", "x": 9, "y": 7, "max_hp": 12, "hidden": True},
            {"kind": "PLAYER", "name": "Spawn 1", "x": 1, "y": 1},
            {"kind": "PLAYER", "name": "Spawn 2", "x": 1, "y": 2},
        ],
        "fog": {"on": True, "revealed": ["0,0", [1, 1], "99,99"]},
        "notes": "Sniper waits on the roof",
    }
    data.update(changes)
    return data


class CleanLayoutTests(unittest.TestCase):
    def test_cleaning(self):
        clean = clean_layout(layout())
        self.assertEqual(clean["tiles"], {"3,3": "WALL", "4,3": "WALL", "6,6": "WATER"})   # off-map / floor dropped
        self.assertEqual(clean["fog"], {"on": True, "revealed": ["0,0", "1,1"]})
        self.assertEqual((clean["pins"][0]["preset_initiative"], clean["pins"][1]["preset_initiative"]), (7, None))
        for bad, message in (
            ({"name": ""}, "name"),
            ({"cols": 99}, "Width"),
            ({"tiles": {"1,1": "LAVA!"}}, "Unknown tile"),           # (10.16: LAVA would be a GM terrain)
            ({"pins": [{"kind": "ENEMY", "name": "A", "x": 3, "y": 3}]}, "wall"),
            ({"pins": [{"kind": "ENEMY", "name": "A", "x": 1, "y": 1},
                       {"kind": "ALLY", "name": "B", "x": 1, "y": 1}]}, "same cell"),
            ({"pins": [{"kind": "BOSS", "name": "A", "x": 1, "y": 1}]}, "PLAYER, ALLY or ENEMY"),
            ({"pins": [{"kind": "ENEMY", "name": "A", "x": 20, "y": 1}]}, "outside"),
        ):
            with self.assertRaisesRegex(ValueError, message):
                clean_layout(layout(**bad))


class LayoutServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "layouts.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.kai = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        self.zed = self.db.create_user("zed", "Zed", "secure-password-789", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.kai, "42", self.gm)
        self.kai_sheet = self.sheets.create_sheet("Kai", 2, 2, 1, 1, self.kai)
        self.layouts = LayoutService(self.db)
        self.battle = BattleService(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def test_gm_only_crud(self):
        with self.assertRaises(PermissionError):
            self.layouts.save_layout(layout(), self.kai)
        layout_id = self.layouts.save_layout(layout(), self.gm)
        with self.assertRaisesRegex(ValueError, "already a layout"):
            self.layouts.save_layout(layout(name="docas"), self.gm)
        listed = self.layouts.list_layouts(self.gm)
        self.assertEqual([(item["name"], item["pin_count"], item["spawns"], item["enemies"]) for item in listed],
                         [("Docas", 4, 2, 2)])
        self.assertNotIn("pins", listed[0])                                # the list stays light
        full = self.layouts.get_layout(layout_id, self.gm)
        self.layouts.save_layout({**full, "name": "Docas v2"}, self.gm, layout_id, expected_version=1)
        with self.assertRaisesRegex(ValueError, "Someone else saved"):
            self.layouts.save_layout(full, self.gm, layout_id, expected_version=1)
        copy = self.layouts.duplicate_layout(layout_id, self.gm)
        self.assertEqual(self.layouts.get_layout(copy, self.gm)["name"], "Docas v2 (copy)")
        self.layouts.delete_layout(layout_id, self.gm)
        self.assertEqual([item["name"] for item in self.layouts.list_layouts(self.gm)], ["Docas v2 (copy)"])

    def test_load_as_a_new_battle_with_the_players_on_the_spawns(self):
        OperationService(self.db).start_operation("Op", [self.kai, self.zed], self.gm)
        layout_id = self.layouts.save_layout(layout(background="aGVsbG8=", background_opacity=55), self.gm)
        session = self.layouts.apply_layout(layout_id, self.gm)
        state = self.battle.session_state(session, self.gm)
        pins = {pin["name"]: pin for pin in state["pins"]}
        self.assertEqual(set(pins), {"Thug", "Sniper", "Kai", "Zed"})        # spawns filled, none left over
        self.assertEqual(((pins["Kai"]["grid_x"], pins["Kai"]["grid_y"]), pins["Kai"]["sheet_id"]),
                         ((1, 1), self.kai_sheet))
        self.assertEqual((pins["Zed"]["grid_x"], pins["Zed"]["grid_y"]), (1, 2))   # no ficha: plain pin
        self.assertEqual((pins["Thug"]["preset_initiative"], pins["Sniper"]["hidden"]), (7, True))
        self.assertEqual(state["session"]["tiles"], {"3,3": "WALL", "4,3": "WALL", "6,6": "WATER"})
        self.assertTrue(state["session"]["fog"]["on"])
        self.assertEqual(self.battle.background(session, self.gm), {"image_b64": "aGVsbG8=", "opacity": 55})
        self.assertIn("Map loaded from the layout Docas (2 player(s) placed)", state["session"]["log"][-1])

    def test_load_onto_a_setup_battle_keeps_its_pins_and_refuses_a_running_one(self):
        layout_id = self.layouts.save_layout(layout(cols=6, rows=6, pins=[
            {"kind": "ENEMY", "name": "Thug", "x": 0, "y": 0}]), self.gm)
        session = self.battle.create_session("Old", 20, 12, self.gm)
        self.battle.add_pin(session, "ALLY", "Dog", self.gm, x=15, y=10)
        self.battle.add_pin(session, "ENEMY", "Boss", self.gm, x=0, y=0)
        self.layouts.apply_layout(layout_id, self.gm, session_id=session, title="Docas (night)", with_players=False)
        state = self.battle.session_state(session, self.gm)
        cells = {pin["name"]: (pin["grid_x"], pin["grid_y"]) for pin in state["pins"]}
        self.assertEqual((state["session"]["grid_cols"], state["session"]["title"]), (6, "Docas (night)"))
        self.assertTrue(all(x < 6 and y < 6 for x, y in cells.values()))   # pulled inside
        self.assertNotEqual(cells["Thug"], cells["Boss"])                  # its cell was taken: next free one
        OperationService(self.db).start_operation("Op", [self.kai], self.gm)
        self.battle.start_battle(session, self.gm)
        with self.assertRaisesRegex(ValueError, "running"):
            self.layouts.apply_layout(layout_id, self.gm, session_id=session)

    def test_save_a_battle_as_a_layout(self):
        OperationService(self.db).start_operation("Op", [self.kai], self.gm)
        session = self.battle.create_session("Ponte", 12, 8, self.gm)
        self.battle.set_tiles(session, [(2, 2), (2, 3)], "COVER", self.gm)
        self.battle.add_pin(session, "PLAYER", "Kai", self.gm, sheet_id=self.kai_sheet, x=0, y=0)
        self.battle.add_pin(session, "ENEMY", "Brute", self.gm, max_hp=30, x=5, y=5, preset_initiative=3)
        layout_id = self.layouts.layout_from_session(session, self.gm, "Ponte")
        saved = self.layouts.get_layout(layout_id, self.gm)
        self.assertEqual(saved["tiles"], {"2,2": "COVER", "2,3": "COVER"})
        self.assertEqual([(p["kind"], p["name"], p.get("sheet_id")) for p in saved["pins"]],
                         [("PLAYER", "Spawn 1", None), ("ENEMY", "Brute", None)])   # the player became a spawn
        again = self.layouts.apply_layout(layout_id, self.gm)
        names = sorted(pin["name"] for pin in self.battle.session_state(again, self.gm)["pins"])
        self.assertEqual(names, ["Brute", "Kai"])


if __name__ == "__main__":
    unittest.main()


class MapEditorQtTests(unittest.TestCase):
    """The MAP EDITOR page with real mouse strokes on a real database."""

    @classmethod
    def setUpClass(cls):
        import os
        import sys
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from PySide6.QtWidgets import QApplication
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "editor.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)

    def tearDown(self):
        self.temp.cleanup()

    def window(self, user_id, role):
        from qt_app import MainWindow
        db = self.db

        class _Auth:
            _db = db
            _user = {"id": user_id, "role": role, "clearance": 5, "display_name": "x", "rank": "AGENTE"}
            status = "DATABASE ONLINE"

            def run_background(self, operation, success, failure):
                return False

            def logout(self):
                pass

        window = MainWindow(_Auth())
        window._run = lambda operation, success, label="", **_k: success(operation())
        return window

    def test_paint_place_undo_save_and_load(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from qt_session import CELL
        player = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        self.assertTrue(self.window(player, "AGENTE").nav.isRowHidden(13))          # GM only
        window = self.window(self.gm, "ADMIN")
        try:
            window.resize(1400, 900)
            window.show()
            window.nav.setCurrentRow(13)
            editor, canvas = window.layout_editor, window.layout_editor.canvas
            canvas.resetTransform()
            canvas.centerOn(0, 0)
            self.application.processEvents()

            def at(x, y):
                return canvas.mapFromScene(x * CELL + CELL / 2, y * CELL + CELL / 2)

            def drag(tool, a, b):
                editor.set_tool(tool)
                QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(*a))
                QTest.mouseMove(canvas.viewport(), at(*b))
                QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                   at(*b))

            drag("room", (1, 1), (4, 4))
            self.assertEqual(len(editor.model["tiles"]), 12)                     # the 4x4 outline
            editor.set_pin_kind("ENEMY")
            drag("pin", (2, 2), (2, 2))
            drag("pin", (1, 1), (1, 1))                                         # a wall: refused
            self.assertEqual([pin["name"] for pin in editor.model["pins"]], ["Enemy 1"])
            drag("select", (2, 2), (3, 3))                                      # drag the pin
            self.assertEqual((editor.model["pins"][0]["x"], editor.model["pins"][0]["y"]), (3, 3))
            editor.undo()
            self.assertEqual((editor.model["pins"][0]["x"], editor.model["pins"][0]["y"]), (2, 2))
            editor.redo()
            editor.set_terrain("WATER")
            drag("fill", (8, 8), (8, 8))                                        # everything outside the room
            self.assertEqual(sum(1 for tile in editor.model["tiles"].values() if tile == "WATER"), 16 * 10 - 16)
            editor.undo()
            self.assertTrue(editor.dirty)
            editor.map_name.setText("Sala")
            editor.map_name.editingFinished.emit()
            editor.save()
            self.assertFalse(editor.dirty)
            saved = LayoutService(self.db).get_layout(editor.model["id"], self.gm)
            self.assertEqual((saved["name"], len(saved["tiles"]), len(saved["pins"])), ("Sala", 12, 1))
            editor.load_into_battle(None, False)
            self.assertEqual(window.pages.currentIndex(), 9)
            self.assertIn("Sala", window.session_selector.currentText())
        finally:
            window.close()

"""10.21 (order.txt): "make the map creation feature a bit more easy to handle
and dynamic" — QUICK MAP, the preview under the mouse, right-button
clearing, shortcuts (brush size, terrains by number, Space pan, arrows,
Ctrl+D), the size while dragging a shape."""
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

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QGraphicsPathItem  # noqa: E402

from app.battle import MAX_COLS, MAX_ROWS, MIN_GRID, TILE_TYPES  # noqa: E402
from app.database import LSHDatabase  # noqa: E402
from app.qt_layout import QUICK_MAPS, generate_map, settle_pins  # noqa: E402
from app.targeting import BLOCKING_TILES  # noqa: E402

APP = QApplication.instance() or QApplication([])


class QuickMapTests(unittest.TestCase):
    def test_every_kind_on_every_size_is_a_valid_map(self):
        for kind, _label, _tip in QUICK_MAPS:
            for cols, rows in ((MIN_GRID, MIN_GRID), (5, 9), (16, 10), (MAX_COLS, MAX_ROWS), (MAX_COLS, MIN_GRID)):
                for seed in range(8):
                    tiles = generate_map(kind, cols, rows, random.Random(seed))
                    for key, tile in tiles.items():
                        x, y = (int(part) for part in key.split(","))
                        self.assertTrue(0 <= x < cols and 0 <= y < rows, (kind, cols, rows, key))
                        self.assertIn(tile, TILE_TYPES)
                    if kind == "clear":
                        self.assertEqual(tiles, {})
                    else:
                        self.assertLess(sum(t in BLOCKING_TILES for t in tiles.values()), cols * rows, kind)

    def test_same_seed_same_map_and_rooms_have_doors(self):
        one = generate_map("rooms", 24, 16, random.Random(3))
        self.assertEqual(one, generate_map("rooms", 24, 16, random.Random(3)))
        self.assertIn("DOOR", one.values())
        self.assertNotEqual(one, generate_map("rooms", 24, 16, random.Random(4)))

    def test_pins_in_a_new_wall_move_to_a_free_cell(self):
        tiles = {f"{x},0": "WALL" for x in range(5)}
        pins = [{"name": "A", "x": 1, "y": 0}, {"name": "B", "x": 1, "y": 1}, {"name": "C", "x": 2, "y": 0}]
        self.assertEqual(settle_pins(tiles, pins, 5, 4), ["A", "C"])
        cells = [(pin["x"], pin["y"]) for pin in pins]
        self.assertEqual(len(set(cells)), 3)                               # never two on one cell
        self.assertTrue(all(tiles.get(f"{x},{y}") not in BLOCKING_TILES for x, y in cells))


class EditorInteractionTests(unittest.TestCase):
    def setUp(self):
        from qt_app import MainWindow
        from qt_session import CELL
        self.cell = CELL
        self.temp = tempfile.TemporaryDirectory()
        db = LSHDatabase(Path(self.temp.name) / "editor.sqlite3")
        gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)

        class _Auth:
            _db = db
            _user = {"id": gm, "role": "ADMIN", "clearance": 5, "display_name": "x", "rank": "AGENTE"}
            status = "DATABASE ONLINE"

            def run_background(self, operation, success, failure):
                return False

            def logout(self):
                pass

        self.window = MainWindow(_Auth())
        self.window._run = lambda operation, success, label="", **_k: success(operation())
        self.window.resize(1400, 900)
        self.window.show()
        self.window.nav.setCurrentRow(13)
        self.editor, self.canvas = self.window.layout_editor, self.window.layout_editor.canvas
        self.canvas.resetTransform()
        self.canvas.centerOn(0, 0)
        APP.processEvents()

    def tearDown(self):
        self.window.close()
        self.temp.cleanup()

    def at(self, x, y):
        return self.canvas.mapFromScene(x * self.cell + self.cell / 2, y * self.cell + self.cell / 2)

    def drag(self, a, b, button=Qt.MouseButton.LeftButton):
        port = self.canvas.viewport()
        QTest.mousePress(port, button, Qt.KeyboardModifier.NoModifier, self.at(*a))
        QTest.mouseMove(port, self.at(*b))
        QTest.mouseRelease(port, button, Qt.KeyboardModifier.NoModifier, self.at(*b))

    def ghost_cells(self):
        items = [item for item in self.canvas._ghost if isinstance(item, QGraphicsPathItem)]
        if not items:
            return 0
        rect = items[0].path().boundingRect()
        return round(rect.width() / self.cell) * round(rect.height() / self.cell)

    def test_the_preview_follows_the_mouse_and_the_brush_size(self):
        editor = self.editor
        editor.set_tool("brush")
        editor.brush_size.setValue(3)
        QTest.mouseMove(self.canvas.viewport(), self.at(5, 5))
        self.canvas.setFocus()                      # (offscreen there is no real mouse entering it)
        self.assertEqual(self.ghost_cells(), 9)
        QTest.keyClick(self.canvas, Qt.Key.Key_BracketLeft)                # [ : smaller
        self.assertEqual(editor.brush_size.value(), 2)
        self.assertEqual(self.ghost_cells(), 4)
        self.assertEqual(editor.model["tiles"], {})                         # a preview paints nothing

    def test_right_button_clears_and_shapes_show_their_size(self):
        editor = self.editor
        editor.set_terrain("WALL")
        editor.set_tool("rect")
        port = self.canvas.viewport()
        QTest.mousePress(port, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, self.at(1, 1))
        QTest.mouseMove(port, self.at(6, 3))
        labels = [item.childItems()[0].text() for item in self.canvas._overlay if item.childItems()]
        self.assertEqual(labels, ["6 × 3"])
        QTest.mouseRelease(port, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, self.at(6, 3))
        self.assertEqual(len(editor.model["tiles"]), 18)
        self.drag((2, 1), (3, 3), Qt.MouseButton.RightButton)              # right-drag: clear
        self.assertEqual(len(editor.model["tiles"]), 12)
        editor.set_tool("fill")
        self.drag((1, 1), (1, 1), Qt.MouseButton.RightButton)              # right: clear the connected area
        self.assertEqual(len(editor.model["tiles"]), 9)                    # (the 3 left of the gap)
        editor.undo()
        self.assertEqual(len(editor.model["tiles"]), 12)

    def test_pins_shortcuts_duplicate_nudge_and_remove(self):
        editor = self.editor
        editor.set_pin_kind("ENEMY")
        self.drag((2, 2), (2, 2))
        self.canvas.setFocus()
        QTest.keyClick(self.canvas, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual([pin["name"] for pin in editor.model["pins"]], ["Enemy 1", "Enemy 2"])
        QTest.keyClick(self.canvas, Qt.Key.Key_Down)
        copy_pin = editor.model["pins"][1]
        self.assertEqual(copy_pin["y"], 3 if copy_pin["x"] == 2 else copy_pin["y"])
        editor.set_tool("pin")
        self.drag((copy_pin["x"], copy_pin["y"]), (copy_pin["x"], copy_pin["y"]), Qt.MouseButton.RightButton)
        self.assertEqual([pin["name"] for pin in editor.model["pins"]], ["Enemy 1"])

    def test_number_keys_pick_terrains_but_not_while_typing(self):
        editor = self.editor
        self.canvas.setFocus()
        QTest.keyClick(self.canvas, Qt.Key.Key_3)
        self.assertEqual(self.canvas.terrain, "WATER")
        editor.map_name.setFocus()
        editor.map_name.clear()
        QTest.keyClicks(editor.map_name, "Sala 12")
        self.assertEqual(self.canvas.terrain, "WATER")                      # typed, not switched
        self.assertEqual(editor.map_name.text(), "Sala 12")

    def test_space_pans_instead_of_painting(self):
        editor = self.editor
        editor.set_tool("brush")
        self.canvas.setFocus()
        QTest.keyPress(self.canvas, Qt.Key.Key_Space)
        self.drag((1, 1), (4, 4))
        QTest.keyRelease(self.canvas, Qt.Key.Key_Space)
        self.assertEqual(editor.model["tiles"], {})
        self.drag((1, 1), (1, 1))
        self.assertEqual(editor.model["tiles"], {"1,1": "WALL"})

    def test_quick_map_is_one_undo_step_and_keeps_pins_off_walls(self):
        editor = self.editor
        editor.set_pin_kind("ENEMY")
        self.drag((0, 0), (0, 0))                                          # the arena's wall goes there
        editor.quick_map("arena", seed=1)
        self.assertTrue(editor.model["tiles"])
        pin = editor.model["pins"][0]
        self.assertNotIn(editor.model["tiles"].get(f"{pin['x']},{pin['y']}"), BLOCKING_TILES)
        editor.undo()
        self.assertEqual(editor.model["tiles"], {})
        self.assertEqual((editor.model["pins"][0]["x"], editor.model["pins"][0]["y"]), (0, 0))

    def test_a_fog_stroke_that_changes_nothing_is_no_undo_step(self):
        editor = self.editor
        editor.set_tool("fog")
        steps = len(editor.history)
        self.drag((1, 1), (2, 2))                                          # reveal what is not covered
        self.drag((1, 1), (2, 2))                                          # same again: nothing new
        self.assertEqual(len(editor.history), steps + 1)


class BattleBrushPreviewTests(unittest.TestCase):
    def test_the_battle_brush_shows_what_it_paints(self):
        from qt_session import PLACE_DOOR, BattleBoard
        board = BattleBoard()
        board.admin, board.cols, board.rows = True, 6, 5
        board.brush = "WALL"
        self.assertEqual(board.brush_cells((1, 1)), [(1, 1)])
        board.brush, board.door_shape = PLACE_DOOR, (3, True)
        self.assertEqual(board.brush_cells((2, 3)), [(2, 3), (2, 4)])            # cut at the edge
        board.door_shape = (3, False)
        self.assertEqual(board.brush_cells((2, 3)), [(2, 3), (3, 3), (4, 3)])
        board.show_brush_ghost((2, 3))
        self.assertIsNotNone(board._brush_ghost)
        board.show_brush_ghost(None)
        self.assertIsNone(board._brush_ghost)
        board.brush = None
        self.assertEqual(board.brush_cells((1, 1)), [])


class BattlePaintKeepsPinsFree(unittest.TestCase):
    def test_a_wall_is_not_painted_over_a_pin(self):
        from perk_checks_1013 import Env
        env = Env()
        try:
            fight = env.battle()                                           # Kai at 2,2
            result = fight.set_tiles(env.session, [(2, 2), (5, 5)], "WALL", env.gm)
            self.assertEqual(result["skipped"], [(2, 2)])
            tiles = fight.session_state(env.session, env.gm)["session"]["tiles"]
            self.assertEqual(tiles, {"5,5": "WALL"})
            fight.set_tiles(env.session, [(2, 2)], "WATER", env.gm)        # not blocking: fine
            self.assertEqual(fight.session_state(env.session, env.gm)["session"]["tiles"].get("2,2"), "WATER")
        finally:
            env.close()


if __name__ == "__main__":
    unittest.main()

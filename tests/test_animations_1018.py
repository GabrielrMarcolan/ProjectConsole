"""10.18 (order.txt): battle map animations and smooth scrolling."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sandbox  # noqa: E402,F401
from perk_checks_1013 import Env  # noqa: E402

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QGraphicsView, QListWidget  # noqa: E402

from app.qt_fx import FX_TAG, BoardFx  # noqa: E402
from app.qt_session import BattleBoard  # noqa: E402
from app.qt_smooth import PIXELS_PER_NOTCH, SmoothScroller  # noqa: E402


def wait(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)


def fx_items(board):
    return [item for item in board.scene().items() if item.data(0) == FX_TAG]


class ServerFxTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.fight = self.env.battle()

    def tearDown(self):
        self.env.close()

    def test_recent_events_go_with_the_state_without_secrets(self):
        self.fight.damage_roll(self.env.kai_pin, "soco", self.env.thug, self.env.gm)
        fx = self.fight.session_state(self.env.session, self.env.gm)["session"]["fx"]
        damage = [event for event in fx if event["kind"] == "DAMAGE"]
        self.assertTrue(damage)
        self.assertEqual((damage[-1]["name"], damage[-1]["target"]), ("Kai", "Thug"))
        self.assertNotIn("acerto", damage[-1])                         # never the ACERTO
        self.assertTrue(all(event["kind"] != "ROLL" for event in fx))   # (a roll may be secret)

    def test_a_hidden_pin_is_not_named_to_players(self):
        self.fight.damage_roll(self.env.kai_pin, "soco", self.env.thug, self.env.gm)
        self.fight.update_pin(self.env.thug, self.env.gm, hidden=True)
        fx = self.fight.session_state(self.env.session, self.env.kai)["session"]["fx"]
        self.assertFalse([event for event in fx if "Thug" in (event.get("name"), event.get("target"))])
        gm = self.fight.session_state(self.env.session, self.env.gm)["session"]["fx"]
        self.assertTrue([event for event in gm if event.get("target") == "Thug"])


class BoardFxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def state(self, fx, kai=(1, 1), tiles=None):
        pins = [{"id": 1, "name": "Kai", "kind": "PLAYER", "grid_x": kai[0], "grid_y": kai[1], "state": "INTACT",
                 "hp": 10, "max_hp": 10, "conditions": []},
                {"id": 2, "name": "Thug", "kind": "ENEMY", "grid_x": 5, "grid_y": 1, "state": "HURT",
                 "conditions": []}]
        return {"admin": True, "pins": pins,
                "session": {"id": 7, "grid_cols": 8, "grid_rows": 6, "status": "BATTLE", "tiles": tiles or {},
                            "fog_json": "{}", "fx": fx}}

    def setUp(self):
        BoardFx.enabled = True
        self.board = BattleBoard()
        self.board.resize(600, 400)

    def tearDown(self):
        self.board.close()

    def test_new_events_play_once_and_clean_up(self):
        old = [{"id": 3, "kind": "DAMAGE", "name": "Kai", "target": "Thug", "total": 4}]
        self.board.set_state(self.state(old), 1)
        self.assertEqual(fx_items(self.board), [])                     # what already happened: not again
        new = old + [{"id": 4, "kind": "DAMAGE", "name": "Kai", "target": "Thug", "total": 6},
                     {"id": 5, "kind": "REACTION", "name": "Thug", "reaction": "BLOQUEIO", "won": True},
                     {"id": 6, "kind": "CONDITION", "name": "Thug", "condition": "ENVENENADO"},
                     {"id": 7, "kind": "PERK", "name": "Kai", "perk": "Leitura de Campo"},
                     {"id": 8, "kind": "TURN", "name": "Kai"}, {"id": 9, "kind": "DEFEATED", "name": "Thug"},
                     {"id": 10, "kind": "DAMAGE", "name": "Kai", "target": "Kai", "total": -3},
                     {"id": 11, "kind": "INITIATIVE", "name": "Kai", "roll": 14},
                     {"id": 12, "kind": "CONDITION_TICK", "name": "Thug", "efeito": "DANO", "total": 2},
                     {"id": 13, "kind": "DAMAGE", "name": "Nobody", "target": "Ghost", "total": 1}]
        self.board.set_state(self.state(new), 1)
        wait(400)
        self.assertTrue(fx_items(self.board))                           # playing
        self.board.set_state(self.state(new), 1)                         # a rebuild keeps them, plays nothing new
        self.assertTrue(fx_items(self.board))
        wait(3500)
        self.assertEqual(fx_items(self.board), [])                       # all gone
        thug = self.board.tokens[2]
        self.assertEqual((thug.pos().x(), thug.pos().y()), (5 * 48 + 24, 1 * 48 + 24))   # back in place

    def test_a_move_glides_and_a_door_flashes(self):
        self.board.set_state(self.state([], tiles={"3,3": "DOOR"}), 1)
        self.board.set_state(self.state([], kai=(4, 4), tiles={"3,3": "DOOR_OPEN"}), 1)
        token = self.board.tokens[1]
        self.assertNotEqual((token.pos().x(), token.pos().y()), (4 * 48 + 24, 4 * 48 + 24))   # on its way
        self.assertTrue(fx_items(self.board))                           # the door's flash
        wait(900)
        self.assertEqual((token.pos().x(), token.pos().y()), (4 * 48 + 24, 4 * 48 + 24))

    def test_switched_off(self):
        BoardFx.enabled = False
        try:
            self.board.set_state(self.state([]), 1)
            self.board.set_state(self.state([{"id": 4, "kind": "DAMAGE", "name": "Kai", "target": "Thug",
                                              "total": 6}], kai=(2, 2)), 1)
            self.assertEqual(fx_items(self.board), [])
            token = self.board.tokens[1]
            self.assertEqual((token.pos().x(), token.pos().y()), (2 * 48 + 24, 2 * 48 + 24))
        finally:
            BoardFx.enabled = True


class SmoothScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.scroller = SmoothScroller()
        self.application.installEventFilter(self.scroller)
        self.listing = QListWidget()
        self.listing.addItems([f"row {n}" for n in range(300)])
        self.listing.resize(240, 200)
        self.listing.show()
        QApplication.processEvents()

    def tearDown(self):
        self.application.removeEventFilter(self.scroller)
        self.listing.close()

    @staticmethod
    def wheel(widget, notches=-1, pixel=False):
        event = QWheelEvent(QPointF(20, 20), QPointF(20, 20), QPoint(0, 30) if pixel else QPoint(0, 0),
                            QPoint(0, 120 * notches), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(widget, event)

    def test_the_wheel_glides_by_pixels(self):
        bar = self.listing.verticalScrollBar()
        self.assertEqual(self.listing.verticalScrollMode(), QListWidget.ScrollMode.ScrollPerPixel)
        self.wheel(self.listing.viewport())
        QApplication.processEvents()
        self.assertLess(bar.value(), PIXELS_PER_NOTCH)                  # still on its way
        wait(400)
        self.assertEqual(bar.value(), PIXELS_PER_NOTCH)
        self.wheel(self.listing.viewport())
        self.wheel(self.listing.viewport())                             # turns add up while it moves
        wait(400)
        self.assertEqual(bar.value(), 3 * PIXELS_PER_NOTCH)

    def test_left_alone(self):
        bar = self.listing.verticalScrollBar()
        self.scroller.enabled = False
        self.wheel(self.listing.viewport())
        wait(300)
        plain = bar.value()                                             # Qt's own jump
        self.scroller.enabled = True
        view = QGraphicsView()
        self.assertFalse(self.scroller.eventFilter(view.viewport(), QWheelEvent(
            QPointF(1, 1), QPointF(1, 1), QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)))   # the battle map zooms
        self.assertGreater(plain, 0)


if __name__ == "__main__":
    unittest.main()

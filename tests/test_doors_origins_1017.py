"""10.17 (order.txt): every condition can have an origin (a pin, or the
GM's own words), enemy attacks can poison (ON HIT), doors of 1-6 cells
that open and close, and profile pictures that are fitted before saving
and kept in a history."""
import base64
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sandbox  # noqa: E402,F401
from perk_checks_1013 import Env  # noqa: E402

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.battle import BattleService, clean_npc_attacks, players_view, reachable_cells  # noqa: E402
from app.database import LSHDatabase  # noqa: E402
from app.operations import AVATAR_HISTORY, OperationService  # noqa: E402
from app.qt_avatars import CropView, prepare_picture  # noqa: E402
from app.targeting import Board  # noqa: E402


class OriginTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(["cel_ambiental"])
        self.fight = self.env.battle()

    def tearDown(self):
        self.env.close()

    def conditions(self, pin_id, viewer=None):
        state = self.fight.session_state(self.env.session, viewer or self.env.gm)
        return next(p for p in state["pins"] if p["id"] == pin_id)["conditions"]

    def test_the_gm_picks_who_or_types_what(self):
        gm = self.env.gm
        self.fight.add_condition(self.env.thug, "ENVENENADO", 2, gm, by=self.env.kai_pin)
        entry = self.conditions(self.env.thug)[0]
        self.assertEqual((entry["by"], entry["from"]), (self.env.kai_pin, "Kai"))
        self.assertEqual(entry["rounds"], 3)                                  # Kai's Contágio counts it
        self.fight.add_condition(self.env.kai_pin, "ENVENENADO", 2, gm, origem="  gás   tóxico ")
        entry = self.conditions(self.env.kai_pin)[0]
        self.assertEqual((entry.get("by"), entry["origem"], entry["from"]), (None, "gás tóxico", "gás tóxico"))
        self.assertIn("Kai: ENVENENADO (2 rounds) — from gás tóxico",
                      "\n".join(self.fight.session_state(self.env.session, gm)["session"]["log"]))
        with self.assertRaisesRegex(ValueError, "on this map"):
            self.fight.add_condition(self.env.kai_pin, "ATORDOADO", 1, gm, by=999999)

    def test_a_hidden_enemy_stays_hidden(self):
        gm = self.env.gm
        self.fight.update_pin(self.env.thug, gm, hidden=True)
        self.fight.add_condition(self.env.kai_pin, "ENVENENADO", 2, gm, by=self.env.thug)
        self.assertEqual(self.conditions(self.env.kai_pin, self.env.kai)[0]["from"], "?")
        tv = players_view(self.fight.session_state(self.env.session, gm))
        kai = next(p for p in tv["pins"] if p["id"] == self.env.kai_pin)
        self.assertEqual(kai["conditions"][0]["from"], "?")
        self.assertEqual(self.conditions(self.env.kai_pin)[0]["from"], "Thug")   # the GM sees it

    def test_an_enemy_attack_that_poisons(self):
        attacks = clean_npc_attacks([{"nome": "Ferrão", "acerto": "30", "dano": "3", "condicao": "envenenado 2"}])
        self.assertEqual(attacks[0]["condicao"], {"nome": "ENVENENADO", "rodadas": 2})
        with self.assertRaisesRegex(ValueError, "Ferrão ON HIT"):
            clean_npc_attacks([{"nome": "Ferrão", "dano": "3", "condicao": "ENVENENADO 99"}])
        # On the Ally (the GM answers for it: 10.20.2, after the GM picks its reaction).
        self.fight.npc_attack(self.env.thug, self.env.ally, "Ferrão", "30", "3", self.env.gm,
                              condicao={"nome": "ENVENENADO", "rodadas": 2})
        self.env.gm_reacts()
        entry = self.conditions(self.env.ally)[0]
        self.assertEqual((entry["name"], entry["by"], entry["from"]), ("ENVENENADO", self.env.thug, "Thug"))


class DoorTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.fight = self.env.battle()

    def tearDown(self):
        self.env.close()

    def tiles(self):
        return self.fight.session_state(self.env.session, self.env.gm)["session"]["tiles"]

    def test_place_open_close(self):
        gm = self.env.gm
        cells = self.fight.place_door(self.env.session, 5, 3, 3, True, gm)       # 3 cells, downwards
        self.assertEqual(cells, [(5, 3), (5, 4), (5, 5)])
        self.assertEqual({self.tiles()[f"5,{y}"] for y in (3, 4, 5)}, {"DOOR"})
        for bad in (0, 7, "x"):
            with self.assertRaises(ValueError):
                self.fight.place_door(self.env.session, 0, 0, bad, False, gm)
        with self.assertRaisesRegex(ValueError, "doesn't fit"):
            self.fight.place_door(self.env.session, 8, 0, 4, False, gm)
        with self.assertRaisesRegex(ValueError, "standing"):
            self.fight.place_door(self.env.session, 2, 2, 1, False, gm)            # Kai is there
        with self.assertRaises(PermissionError):
            self.fight.toggle_door(self.env.session, 5, 4, self.env.kai)
        self.assertTrue(self.fight.toggle_door(self.env.session, 5, 4, gm))          # the whole door opens
        self.assertEqual({self.tiles()[f"5,{y}"] for y in (3, 4, 5)}, {"DOOR_OPEN"})
        self.fight.move_pin(self.env.zed_pin, 5, 5, gm)                            # someone in the doorway
        with self.assertRaisesRegex(ValueError, "doorway"):
            self.fight.toggle_door(self.env.session, 5, 3, gm)
        self.fight.move_pin(self.env.zed_pin, 7, 6, gm)
        self.assertFalse(self.fight.toggle_door(self.env.session, 5, 3, gm))
        with self.assertRaisesRegex(ValueError, "no door"):
            self.fight.toggle_door(self.env.session, 0, 0, gm)

    def test_a_closed_door_blocks_like_a_wall(self):
        tiles = {f"2,{y}": "DOOR" for y in range(5)}
        self.assertNotIn((3, 0), reachable_cells((0, 0), 10, 5, 5, tiles))
        tiles = {f"2,{y}": "DOOR_OPEN" for y in range(5)}
        self.assertIn((3, 0), reachable_cells((0, 0), 10, 5, 5, tiles))
        self.assertTrue(Board(5, 5, {"2,2": "DOOR"}).wall((2, 2)))
        self.assertFalse(Board(5, 5, {"2,2": "DOOR_OPEN"}).wall((2, 2)))


class PictureHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "p.sqlite3")
        self.kai = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        self.zed = self.db.create_user("zed", "Zed", "secure-password-789", rank="AGENTE")
        self.ops = OperationService(self.db)

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def picture(color):
        image = QImage(200, 120, QImage.Format.Format_RGB32)
        image.fill(QColor(color))
        return prepare_picture(image)

    def test_history_use_again_and_forget(self):
        red, blue = self.picture("#ff0000"), self.picture("#0000ff")
        self.ops.set_profile_picture(self.kai, red)
        self.ops.set_profile_picture(self.kai, blue)
        self.ops.set_profile_picture(self.kai, blue)                            # the same one: kept once
        history = self.ops.profile_picture_history(self.kai)
        self.assertEqual([(h["image_b64"], h["current"]) for h in history], [(blue, True), (red, False)])
        self.assertEqual(self.ops.profile_picture_history(self.zed), [])         # only your own
        with self.assertRaises(ValueError):
            self.ops.use_old_profile_picture(self.zed, history[1]["id"])        # not Zed's
        version, data = self.ops.use_old_profile_picture(self.kai, history[1]["id"])
        self.assertEqual(data, red)
        self.assertEqual(self.ops.profile_pictures([self.kai])[self.kai]["image_b64"], red)
        self.assertEqual(self.ops.profile_picture_history(self.kai)[0]["image_b64"], red)
        self.ops.remove_profile_picture(self.kai)                              # back to initials: history stays
        self.assertEqual(len(self.ops.profile_picture_history(self.kai)), 2)
        self.ops.delete_old_profile_picture(self.kai, self.ops.profile_picture_history(self.kai)[0]["id"])
        self.assertEqual([h["image_b64"] for h in self.ops.profile_picture_history(self.kai)], [blue])

    def test_only_the_last_ones_are_kept(self):
        for index in range(AVATAR_HISTORY + 3):
            self.ops.set_profile_picture(self.kai, self.picture(f"#{index * 10:02x}2040"))
        self.assertEqual(len(self.ops.profile_picture_history(self.kai)), AVATAR_HISTORY)


class CropTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_the_circle_takes_a_square_and_stays_inside_the_picture(self):
        image = QImage(400, 200, QImage.Format.Format_RGB32)
        image.fill(QColor("#123456"))
        view = CropView(image)
        crop = view.crop()
        self.assertEqual((crop.width(), crop.height()), (200, 200))             # the whole height, centred
        view.set_zoom(2)
        self.assertEqual(view.crop().width(), 100)
        view.center = view.center.__class__(-500, -500)
        view._clamp()
        self.assertEqual((round(view.center.x()), round(view.center.y())), (50, 50))   # can't leave the picture
        view.set_zoom(99)
        self.assertEqual(view.zoom, CropView.MAX_ZOOM)
        data = base64.b64decode(prepare_picture(view.crop()))
        self.assertTrue(data.startswith(b"\xff\xd8") or data.startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()

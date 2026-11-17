"""SOUNDBOARD page: the NOW PLAYING card follows the bot, the song playing
is highlighted, settings show the bot's real ones, edits are flagged."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.database import LSHDatabase
from app.soundboard import SoundboardService


class _Main:
    def __init__(self, db, user_id):
        self.db = db
        self.user = {"id": user_id}

    def _run(self, fn, done, _label, quiet=False):
        done(fn())


class SoundboardViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from app.qt_soundboard import SoundboardView
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "sb.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.sb = SoundboardService(self.db)
        self.sb.save_collection(self.gm, "Taverna", [{"title": "Lute", "query": "lute", "volume": 20},
                                                     {"title": "Drinking", "query": "drink", "volume": 25}])
        self.view = SoundboardView(_Main(self.db, self.gm))
        self.view.show()

    def tearDown(self):
        self.view.close()
        self.temp.cleanup()

    def test_card_follows_the_bot(self):
        self.view.refresh()
        self.assertEqual(self.view.now_title.text(), "Bot offline")
        self.assertFalse(self.view.equalizer.animating())
        self.sb.write_bot_status({"channel": "Mesa", "master": 35, "transition": "crossfade", "duration": 6,
                                  "loop": "single",
                                  "playing": {"collection": "Taverna", "index": 1, "title": "Drinking"}})
        self.view.refresh()
        self.assertEqual(self.view.now_title.text(), "Drinking")
        self.assertIn("track 2 of 2", self.view.now_detail.text())
        self.assertTrue(self.view.equalizer.animating())
        self.assertEqual([self.view.songs.item(r, 0).text() for r in range(2)], ["1", "▶"])
        self.assertTrue(self.view.collection_list.item(0).text().startswith("♪"))
        # The bot's real settings, not the defaults.
        self.assertEqual((self.view.transition.currentData(), self.view.duration.value(),
                          self.view.loop.currentData()), ("crossfade", 6, "single"))
        self.assertEqual((self.view.master.value(), self.view.volume_icon.text()), (35, "🔉"))
        self.view.hide()
        self.assertFalse(self.view.equalizer.animating())          # no animation off-screen

    def test_junk_from_the_bot_or_a_bad_import_never_crashes(self):
        self.sb.write_bot_status({"channel": ["x"], "master": "loud", "duration": None, "transition": 7,
                                  "playing": {"collection": "Taverna", "index": "two", "title": "Drinking"}})
        self.view.refresh()                                     # no exception
        self.assertEqual(self.view.now_title.text(), "Drinking")
        self.sb.write_bot_status("garbage")
        self.view.refresh()
        self.assertEqual(self.sb.import_json(self.gm, {"1": {"collections": {"Boa": {"songs": [
            {"title": "A", "query": "a"}]}, "Ruim": 5, "Lista": [1]}}, "2": [1, 2], "3": {"collections": 9}}), 1)
        with self.db.connect() as con:
            self.sb._set_state(con, "battle_music", {"fade": None, "volume": "x", "pick": 3})
        config = self.sb.battle_music(self.gm)                  # reading never fails
        self.assertEqual((config["fade"], config["volume"], config["pick"]), (3, 0, "random"))
        with self.assertRaises(ValueError):                     # saving junk still says so
            self.sb.save_battle_music(self.gm, {"fade": "x"})

    def test_edits_are_flagged_and_battle_summary_is_plain_words(self):
        self.view.refresh()
        self.view.songs.item(0, 1).setText("Lute 2")
        self.assertIn("Unsaved", self.view.dirty_label.text())
        self.assertEqual(self.view._songs_from_table()[0]["title"], "Lute 2")
        self.assertIn("ON", self.view.battle_summary.text())              # on by default
        self.assertIn("MISSING", self.view.battle_summary.text())         # "Combate" doesn't exist here
        self.view.battle_enabled.setChecked(False)
        self.assertIn("OFF", self.view.battle_summary.text())
        self.view.battle_enabled.setChecked(True)
        self.view.battle_collection.setCurrentIndex(self.view.battle_collection.findData("Taverna"))
        self.assertIn("Taverna", self.view.battle_summary.text())
        self.assertIn("Unsaved", self.view.battle_dirty.text())


if __name__ == "__main__":
    unittest.main()

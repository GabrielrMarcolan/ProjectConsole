"""11.0.13 bug hunt."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import qt_app  # noqa: E402


class UpdateSourceTextTests(unittest.TestCase):
    """The UPDATES window said updates come only from the players' database:
    since 11.0.12 a published LSH also updates itself from GitHub Releases."""

    def test_a_published_lsh_names_github_as_where_updates_come_from(self):
        for players_database in (True, False):
            text = qt_app.update_source_note(test_mode=False, dev=False, players_database=players_database)
            self.assertIn("GitHub", text)
            self.assertIn("opens", text)
        other = qt_app.update_source_note(test_mode=False, dev=False, players_database=False)
        self.assertIn("players' database", other)
        self.assertNotIn("only from the players' database", other)

    def test_dev_and_the_test_copy_say_updates_are_off(self):
        self.assertIn("DEV BUILD: updates are off", qt_app.update_source_note(False, True, True))
        self.assertIn("TEST COPY: updates are off", qt_app.update_source_note(True, False, True))


if __name__ == "__main__":
    unittest.main()

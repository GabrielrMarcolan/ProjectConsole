"""11.0.17: the update asks first, always, and something is on screen from LSH
closing until the new version opens.

* A downgraded LSH (11.0.16 installed, then 11.0.15 again) didn't offer 11.0.16:
  11.0.14's "don't try the same update again for a day" took it for a setup that
  had failed. LSH now asks every time a newer version exists (Yes / No).
* LSH closed and nothing was on screen until the setup appeared; a user who opened
  LSH again in between started a second update over the first. The setup shows
  its own window at once and waits for LSH to close (the LSH window lock); LSH
  quits only when the setup runs (the setup lock), and an LSH opened while the
  setup runs says so and closes.
"""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import github_updates  # noqa: E402
import updater  # noqa: E402
from test_github_updates_1112 import release  # noqa: E402


@unittest.skipUnless(os.name == "nt", "Windows")
class LockTests(unittest.TestCase):
    def test_an_open_lsh_holds_its_window_lock(self):
        name = f"LSHTest-{uuid.uuid4().hex}"
        self.assertFalse(updater.mutex_exists(name))
        handle = updater.hold_mutex(name)
        self.assertTrue(handle)
        self.assertTrue(updater.mutex_exists(name))
        updater.release_mutex(handle)
        self.assertFalse(updater.mutex_exists(name))

    def test_the_lock_names_match_the_installer(self):
        text = (ROOT / "LSH-Installer.iss").read_text(encoding="utf-8")
        for dev in (True, False):
            with patch.object(updater.channel, "is_dev", return_value=dev):
                gui, setup = updater.gui_mutex_name(), updater.setup_mutex_name()
            self.assertIn(f'"{gui}"', text)
            self.assertIn(f'"{setup}"', text)
        self.assertIn("CreateMutex('{#SetupMutexName}')", text)
        code = text[text.index("function InitializeSetup"):]
        self.assertLess(code.index("CreateMutex("), code.index("ShowSplash("))   # (LSH waits for it)
        self.assertIn("CheckForMutexes('{#GuiMutexName}')", text)


class _Harness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def make(self, answer=True, folder=None, setup_started=lambda: True, found=True):
        import qt_auto_update
        folder = folder or Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        calls = {"launch": [], "quit": 0, "notify": [], "fetch": 0, "asked": []}
        info = github_updates.parse_release(release()) if found else None

        def fetch(url, target, progress=None, cancelled=lambda: False):
            calls["fetch"] += 1
            Path(target).write_bytes(b"MZ")
            return target

        def ask(found_release, current):
            calls["asked"].append((found_release["version"], current))
            return answer

        updater_ = qt_auto_update.AutoUpdater(
            current="11.0.11", lookup=lambda current: info, fetch=fetch, check=lambda path, sha: True,
            launch=lambda path: calls["launch"].append(path), quit=lambda: calls.__setitem__("quit", calls["quit"] + 1),
            notify=lambda text: calls["notify"].append(text), folder=folder, ask=ask, setup_started=setup_started,
            setup_wait=1.0)
        return updater_, calls

    def run_until_done(self, updater_, seconds=6):
        end = time.time() + seconds
        while updater_.state in ("checking", "downloading", "installing") and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)
        return updater_.state


class AskFirstTests(_Harness):
    def test_yes_downloads_and_installs(self):
        updater_, calls = self.make(answer=True)
        updater_.start()
        self.assertEqual(self.run_until_done(updater_), "launched")
        self.assertEqual(calls["asked"], [("11.0.12", "11.0.11")])
        self.assertEqual((calls["fetch"], len(calls["launch"]), calls["quit"]), (1, 1, 1))

    def test_no_downloads_nothing(self):
        updater_, calls = self.make(answer=False)
        updater_.start()
        self.assertEqual(self.run_until_done(updater_), "declined")
        self.assertEqual((calls["fetch"], calls["launch"], calls["quit"]), (0, [], 0))

    def test_nothing_newer_asks_nothing(self):
        updater_, calls = self.make(found=False)
        updater_.start()
        self.assertEqual(self.run_until_done(updater_), "none")
        self.assertEqual(calls["asked"], [])

    def test_a_downgraded_lsh_is_offered_the_update_again(self):
        folder = Path(tempfile.mkdtemp())
        first, _ = self.make(folder=folder)
        first.start()
        self.assertEqual(self.run_until_done(first), "launched")
        # 11.0.12 got installed, then 11.0.11 again by hand: it must ask again
        again, calls = self.make(folder=folder)
        again.start()
        self.assertEqual(self.run_until_done(again), "launched")
        self.assertEqual(calls["asked"], [("11.0.12", "11.0.11")])


class HandOverTests(_Harness):
    def test_lsh_closes_only_when_the_setup_is_running(self):
        polls = []

        def setup_started():
            polls.append(1)
            return len(polls) >= 3

        updater_, calls = self.make(setup_started=setup_started)
        updater_.start()
        self.assertEqual(self.run_until_done(updater_), "launched")
        self.assertGreaterEqual(len(polls), 3)
        self.assertEqual(calls["quit"], 1)

    def test_a_setup_that_never_shows_up_still_lets_lsh_close(self):
        updater_, calls = self.make(setup_started=lambda: False)
        updater_.start()
        self.assertEqual(self.run_until_done(updater_), "launched")
        self.assertEqual(calls["quit"], 1)


class OpenedDuringTheUpdateTests(unittest.TestCase):
    def test_lsh_opened_while_the_setup_runs_says_so_and_closes(self):
        import qt_main
        shown = []
        with patch.object(qt_main, "_setup_running", return_value=True), \
                patch.object(qt_main, "_tell_update_in_progress", side_effect=lambda: shown.append(1)):
            self.assertEqual(qt_main.main(), 0)
        self.assertEqual(shown, [1])


@unittest.skipUnless(os.name == "nt", "Windows")
class InstallerScriptTests(unittest.TestCase):
    def test_the_setup_shows_its_window_and_waits_for_lsh(self):
        text = (ROOT / "LSH-Installer.iss").read_text(encoding="utf-8")
        code = text[text.index("function InitializeSetup"):]
        self.assertLess(code.index("ShowSplash("), code.index("WaitForLSHToClose()"))
        self.assertLess(code.index("WaitForLSHToClose()"), code.index("PreviousUninstaller :="))
        wait = text[text.index("procedure WaitForLSHToClose"):text.index("function InitializeSetup")]
        self.assertIn("CheckForMutexes('{#GuiMutexName}')", wait)
        self.assertRegex(code, re.compile(r"Updating LSH DATA BANK"))


if __name__ == "__main__":
    unittest.main()

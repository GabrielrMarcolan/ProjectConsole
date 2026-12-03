"""10.22.1: the TEST COPY from the login window (MAIN / TEST COPY switch, a
fresh copy needs the GM's login, one step to sign in) and more test windows
on the same copy (one-time tickets, their own preferences, the lock files
that keep a fresh copy from replacing one still in use, 🧪 TEST TOOLS)."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sandbox  # noqa: F401,E402

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import discord_webhooks  # noqa: E402
import postgres_connection  # noqa: E402
import test_copy  # noqa: E402
from database import LSHDatabase  # noqa: E402
from qt_auth import AuthController  # noqa: E402

GM_PASSWORD = "secure-password-123"
PLAYER_PASSWORD = "secure-password-456"


def _main_database(folder):
    main = LSHDatabase(Path(folder) / "main.sqlite3")
    gm = main.create_user("gm", "Mestre", GM_PASSWORD, rank="AGENTE", role="ADMIN", clearance=5)
    player = main.create_user("ana", "Ana", PLAYER_PASSWORD, rank="AGENTE")
    with main.connect() as con:
        con.execute("UPDATE users SET discord_id=? WHERE id=?", ("111", player))
        con.execute("INSERT INTO character_sheets(name, owner_discord_id, data_json, updated_at) "
                    "VALUES(?,?,?,?)", ("Ana Ficha", "111", "{}", "2026-01-01T00:00:00"))
    return main, gm, player


def _wait(auth, seconds=20):
    """Until the controller's request finished."""
    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents()
        if not auth.busy:
            loop = QEventLoop()
            QTimer.singleShot(30, loop.quit)
            loop.exec()
            if not auth.busy:
                return
        time.sleep(0.02)
    raise AssertionError("the request never finished: " + auth.status)


def _clean_copy_folder():
    test_copy.release_window_lock()
    folder = test_copy.copy_folder()
    if folder.is_dir():
        import shutil
        shutil.rmtree(folder, ignore_errors=True)


class TicketTests(unittest.TestCase):
    def setUp(self):
        _clean_copy_folder()
        self.folder = Path(tempfile.mkdtemp())
        self.main, self.gm, self.player = _main_database(self.folder)
        test_copy.make_test_copy(self.main, self.folder / "copy.sqlite3")
        self.copy = LSHDatabase(self.folder / "copy.sqlite3")

    def test_a_ticket_signs_in_once(self):
        token = test_copy.make_ticket(self.copy, self.gm, self.player)
        self.assertEqual(test_copy.redeem_ticket(self.copy, token)["username"], "ana")
        self.assertIsNone(test_copy.redeem_ticket(self.copy, token))            # spent
        self.assertIsNone(test_copy.redeem_ticket(self.copy, "made-up"))

    def test_an_old_ticket_is_refused(self):
        token = test_copy.make_ticket(self.copy, self.gm, self.player)
        with patch.object(test_copy.time, "time", return_value=time.time() + test_copy.TICKET_SECONDS + 5):
            self.assertIsNone(test_copy.redeem_ticket(self.copy, token))

    def test_only_the_gm_and_only_on_a_copy(self):
        with self.assertRaises(PermissionError):
            test_copy.make_ticket(self.copy, self.player, self.gm)              # a player can't
        with self.assertRaises(PermissionError):
            test_copy.make_ticket(self.main, self.gm, self.player)              # never the main database
        self.assertFalse(test_copy.is_test_copy(self.main))
        self.assertTrue(test_copy.is_test_copy(self.copy))
        self.assertIsNone(test_copy.redeem_ticket(self.main, "x"))

    def test_the_accounts_list_shows_the_fichas(self):
        users = {user["username"]: user for user in test_copy.copy_users(self.copy)}
        self.assertEqual(users["ana"]["fichas"], ["Ana Ficha"])
        self.assertEqual(users["gm"]["fichas"], [])
        self.assertNotIn("discord_id", users["ana"])


class WindowTests(unittest.TestCase):
    def setUp(self):
        _clean_copy_folder()

    def test_a_window_gets_its_own_preferences_without_the_remembered_login(self):
        main_file = postgres_connection._preferences_path()
        main_file.parent.mkdir(parents=True, exist_ok=True)
        main_file.write_text(json.dumps({"remember_login": True, "saved_username": "gm",
                                         "crt_palette": "Amber"}), encoding="utf-8")
        try:
            profile = test_copy.window_profile("Ana Maria!")
            self.assertEqual(profile, "test-AnaMaria")
            path = test_copy.prepare_window_preferences(profile)
            values = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual((values["remember_login"], values["saved_username"], values["crt_palette"]),
                             (False, "", "Amber"))
            with patch.dict(os.environ, {"LSH_PROFILE": profile}):
                self.assertEqual(postgres_connection._preferences_path(), path)
                self.assertFalse(postgres_connection.load_app_preferences()["remember_login"])
            self.assertEqual(postgres_connection._preferences_path(), main_file)
        finally:
            main_file.unlink()

    def test_launch_passes_the_ticket_and_the_profile(self):
        calls = []
        test_copy.launch_window("TOKEN", "ana", popen=lambda command, **kw: calls.append((command, kw)) or "proc")
        command, kw = calls[0]
        self.assertEqual(command[0], sys.executable)
        self.assertTrue(command[-1].endswith("qt_main.py"))
        self.assertEqual((kw["env"]["LSH_TEST_TICKET"], kw["env"]["LSH_PROFILE"], kw["env"]["LSH_DISCORD_SUSPENDED"]),
                         ("TOKEN", "test-ana", "TEST COPY"))
        self.assertNotIn("LSH_TEST_TICKET", os.environ)

    def test_a_fresh_copy_waits_for_the_other_windows(self):
        folder = Path(tempfile.mkdtemp())
        main, _gm, _player = _main_database(folder)
        test_copy.make_test_copy(main)                                          # the real copy place
        holder = subprocess.Popen(
            [sys.executable, "-c",
             "import sys, time; sys.path.insert(0, sys.argv[1]); import test_copy; "
             "test_copy.hold_window_lock(); print('held', flush=True); time.sleep(30)",
             str(Path(__file__).resolve().parents[1] / "app")],
            stdout=subprocess.PIPE, text=True, env=dict(os.environ))
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            self.assertEqual(test_copy.other_windows(), 1)
            test_copy.hold_window_lock()                                        # (this one doesn't count)
            self.assertEqual(test_copy.other_windows(), 1)
            with self.assertRaises(ValueError) as caught:
                test_copy.make_test_copy(main)
            self.assertIn("Close the other", str(caught.exception))
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()
            test_copy.release_window_lock()
        self.assertEqual(test_copy.other_windows(), 0)                          # a closed window's lock is cleared
        self.assertTrue(test_copy.make_test_copy(main))

    def test_the_guide_covers_10_22_and_remembers_the_ticks(self):
        keys = [key for key, _name, _steps in test_copy.TEST_GUIDE]
        self.assertEqual(len(keys), len(set(keys)))
        for wanted in ("inventory", "revolver", "costs", "punch", "empty", "pictures", "carry", "log", "lag",
                       "counter", "updates"):
            self.assertIn(wanted, keys)
        test_copy.set_guide_done("punch", True)
        self.assertEqual(test_copy.guide_done(), {"punch"})
        test_copy.set_guide_done("punch", False)
        self.assertEqual(test_copy.guide_done(), set())


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        _clean_copy_folder()
        self.folder = Path(tempfile.mkdtemp())
        self.main, self.gm, self.player = _main_database(self.folder)
        self.auth = AuthController()
        _wait(self.auth)
        self.auth._db = self.main                      # (the sandbox has no PostgreSQL: the main database)

    def tearDown(self):
        self.auth.close()
        discord_webhooks.suspend("")
        test_copy.release_window_lock()

    def test_a_fresh_copy_needs_the_gm(self):
        self.auth.openTestCopy(True)
        self.assertFalse(self.auth.busy)
        self.assertIn("NEEDS THE GM'S LOGIN", self.auth.status)
        self.auth.openTestCopy(True, "ana", PLAYER_PASSWORD)
        _wait(self.auth)
        self.assertIn("Only the GM", self.auth.status)
        self.assertFalse(self.auth.testMode)
        self.assertIsNone(test_copy.copy_info())
        self.auth.openTestCopy(True, "gm", "wrong-password-000")
        _wait(self.auth)
        self.assertIn("Invalid username or password", self.auth.status)

    def test_the_gm_makes_the_copy_and_is_signed_in_on_it(self):
        signed = []
        self.auth.authenticated.connect(lambda: signed.append(self.auth.user["username"]))
        self.auth.openTestCopy(True, "gm", GM_PASSWORD)
        _wait(self.auth)
        self.assertEqual(signed, ["gm"])
        self.assertTrue(self.auth.testMode)
        self.assertTrue(discord_webhooks.suspended())
        self.assertTrue(test_copy.is_test_copy(self.auth._db))
        self.assertIsNone(self.main.authenticate("nobody", "x"))

    def test_an_existing_copy_opens_without_a_new_one(self):
        test_copy.make_test_copy(self.main)
        made = test_copy.copy_info()["made_at"]
        self.auth.openTestCopy(False)
        _wait(self.auth)
        self.assertTrue(self.auth.testMode)
        self.assertIsNone(self.auth.user)
        self.assertIn("sign in with any account", self.auth.status)
        self.auth.login("ana", PLAYER_PASSWORD)
        _wait(self.auth)
        self.assertEqual(self.auth.user["username"], "ana")
        self.assertEqual(test_copy.copy_info()["made_at"], made)

    def test_a_ticket_window_signs_straight_in(self):
        test_copy.make_test_copy(self.main)
        token = test_copy.make_ticket(test_copy.open_test_copy(), self.gm, self.player)
        window = AuthController(test_ticket=token)
        try:
            _wait(window)
            self.assertEqual(window.user["username"], "ana")
            self.assertTrue(window.testMode and window.testWindow)
            self.assertIn("TEST WINDOW", window.status)
        finally:
            window.close()
        expired = AuthController(test_ticket=token)                            # (already used)
        try:
            _wait(expired)
            self.assertIsNone(expired.user)
            self.assertTrue(expired.testMode)
            self.assertIn("expired", expired.status)
        finally:
            expired.close()


class LoginWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        _clean_copy_folder()
        self.folder = Path(tempfile.mkdtemp())
        self.main, self.gm, self.player = _main_database(self.folder)
        from qt_app import LoginWindow
        self.auth = AuthController()
        _wait(self.auth)
        self.auth._db = self.main
        self.login = LoginWindow(self.auth)

    def tearDown(self):
        self.login.close()
        self.auth.close()
        discord_webhooks.suspend("")
        test_copy.release_window_lock()

    def test_the_login_has_no_test_copy_switch(self):
        self.assertFalse(hasattr(self.login, "test_mode"))
        self.assertTrue(self.login.mode_help.isHidden())
        self.assertEqual(self.login.submit.text(), "AUTHENTICATE")

    def test_signing_in_on_the_copy_never_touches_the_remembered_login(self):
        test_copy.make_test_copy(self.main, name="Mesa")
        self.auth.openTestCopy(False)                                          # (CHOOSE DATABASE > the copy)
        _wait(self.auth)
        self.assertIn("SIGN IN TO THE TEST COPY", self.login.submit.text())
        self.assertIn("Copy of Mesa", self.login.mode_help.text())
        self.assertFalse(self.login.mode_help.isHidden())
        self.assertIn("TEST COPY", self.login.database_line.text())
        self.assertTrue(self.login.remember_login.isHidden())
        self.login.username.setText("gm")
        self.login.password.setText(GM_PASSWORD)
        with patch("qt_app.save_remembered_login", side_effect=AssertionError("remembered")):
            self.login._submit()
            _wait(self.auth)
        self.assertEqual(self.auth.user["username"], "gm")

    def test_a_copy_of_a_chosen_database(self):
        with patch("db_registry.entry_database", return_value=self.main) as source, \
                patch("db_registry.get_entry", return_value={"name": "Mesa", "system": "motus"}):
            self.auth.openTestCopy(True, "gm", GM_PASSWORD, "entry-1")
            _wait(self.auth)
        source.assert_called_once_with("entry-1")
        self.assertTrue(self.auth.testMode, self.auth.status)
        self.assertEqual(test_copy.copy_info()["source"], "Mesa")

    def test_a_copy_of_a_published_database(self):
        with patch("db_registry.published_database", return_value=self.main) as source, \
                patch("db_registry.published_entry", return_value={"name": "LSH (Tailscale)"}):
            self.auth.openTestCopy(True, "gm", GM_PASSWORD, "published:abc")
            _wait(self.auth)
        source.assert_called_once_with("abc")
        self.assertTrue(self.auth.testMode, self.auth.status)
        self.assertEqual(test_copy.copy_info()["source"], "LSH (Tailscale)")

    def test_the_picker_offers_copies_in_dev_only(self):
        import channel
        import qt_databases
        test_copy.make_test_copy(self.main, name="Mesa")
        for build, shown in (("dev", True), ("stable", False)):
            with patch.object(channel, "CHANNEL", build), patch("test_copy.copy_folder", return_value=test_copy.copy_folder()):
                picker = qt_databases.DatabasePicker(self.auth)
                texts = [picker.saved_list.item(i).text() for i in range(picker.saved_list.count())]
                self.assertEqual(any("TEST COPY" in text for text in texts), shown, build)
                self.assertEqual(hasattr(picker, "copy_button"), shown, build)
                if shown:
                    picker.saved_list.setCurrentRow(next(i for i, text in enumerate(texts) if "TEST COPY" in text))
                    self.assertTrue(picker.delete_button.isEnabled())
                    with patch.object(self.auth, "openTestCopy") as opened:
                        picker._open()
                    opened.assert_called_once_with(False)
                picker.close()

    def test_a_database_that_cannot_be_reached_leaves_the_copy(self):
        test_copy.make_test_copy(self.main, name="Mesa")
        self.auth.openTestCopy(False)
        _wait(self.auth)
        self.assertTrue(self.auth.testMode)
        with patch("db_registry.select_entry", side_effect=ValueError("gone")):
            self.auth.selectDatabase("entry-1")
            _wait(self.auth)
        self.assertFalse(self.auth.testMode)                                   # (not "TEST COPY" with nothing open)
        self.assertIsNone(self.auth._db)
        self.assertFalse(discord_webhooks.suspended())

    def test_deleting_the_copy(self):
        test_copy.make_test_copy(self.main)
        test_copy.hold_window_lock()
        with self.assertRaises(ValueError):
            test_copy.delete_test_copy()                                       # (this window is on it)
        test_copy.release_window_lock()
        test_copy.delete_test_copy()
        self.assertIsNone(test_copy.copy_info())


class TestToolsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_open_a_window_as_a_player(self):
        _clean_copy_folder()
        folder = Path(tempfile.mkdtemp())
        main, gm, player = _main_database(folder)
        test_copy.make_test_copy(main)
        copy = test_copy.open_test_copy()
        launched = []

        class Process:
            def poll(self):
                return None

        from qt_test_tools import TestToolsDialog
        dialog = TestToolsDialog(None, copy, {"id": gm, "username": "gm", "role": "ADMIN"},
                                 run=lambda operation, success, _label: success(operation()),
                                 launch=lambda token, username: launched.append((token, username)) or Process())
        try:
            self.assertEqual(dialog.selected_user()["username"], "ana")              # a player, first
            self.assertIn("(you)", dialog.accounts.item(0, 0).text())
            self.assertEqual(dialog.open_button.text(), "▶ OPEN A WINDOW AS ANA")
            dialog.open_window()
            token, username = launched[0]
            self.assertEqual(username, "ana")
            self.assertEqual(test_copy.redeem_ticket(copy, token)["id"], player)
            self.assertIn("Ana", dialog.windows_label.text())
            dialog.guide.item(0).setCheckState(dialog.guide.item(0).checkState().__class__.Checked)
            self.assertIn("1/", dialog.guide_title.text())
            self.assertEqual(test_copy.guide_done(), {test_copy.TEST_GUIDE[0][0]})
        finally:
            dialog.close()


if __name__ == "__main__":
    unittest.main()

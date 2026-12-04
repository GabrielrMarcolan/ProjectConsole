"""11.0.0 (Phase 0): the dev build is kept away from the players' live
database: its own settings folder and Credential Manager names, no default
host, a database identity row, and a guard that refuses to sign in to (or
write to) a database the dev build didn't create."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA)
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))          # check_version
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import channel  # noqa: E402
import crt_sounds  # noqa: E402
import discord_webhooks  # noqa: E402
import postgres_connection  # noqa: E402
import test_copy  # noqa: E402


class ChannelFolderTests(unittest.TestCase):
    def test_dev_uses_its_own_settings_folder(self):
        with patch.object(channel, "CHANNEL", "dev"):
            self.assertEqual(postgres_connection._settings_path().parent.name, "LSHDataBank-dev")
            self.assertEqual(test_copy.copy_folder().parent.name, "LSHDataBank-dev")
            self.assertEqual(discord_webhooks._config_path().parent.name, "LSHDataBank-dev")
            self.assertEqual(crt_sounds._sound_dir().parent.name, "LSHDataBank-dev")

    def test_stable_keeps_todays_folder(self):
        with patch.object(channel, "CHANNEL", "stable"):
            self.assertEqual(postgres_connection._settings_path().parent.name, "LSHDataBank")
            self.assertEqual(test_copy.copy_folder().parent.name, "LSHDataBank")
            self.assertEqual(discord_webhooks._config_path().parent.name, "LSHDataBank")
            self.assertEqual(crt_sounds._sound_dir().parent.name, "LSHDataBank")

    def test_dev_never_reads_the_stable_settings_file(self):
        stable = Path(os.environ["LOCALAPPDATA"]) / "LSHDataBank" / "postgresql.json"
        stable.parent.mkdir(parents=True, exist_ok=True)
        stable.write_text('{"host": "cloudhost.tail138cf8.ts.net", "port": 5432, "database": "lsh_data_bank", '
                          '"username": "lsh_app", "sslmode": "verify-full"}', encoding="utf-8")
        self.addCleanup(stable.unlink)
        with patch.object(channel, "CHANNEL", "dev"), \
                patch("keyring.get_password", return_value="secret"):
            self.assertIsNone(postgres_connection.saved_connection_settings())

    def test_keyring_names(self):
        with patch.object(channel, "CHANNEL", "dev"):
            self.assertEqual(channel.keyring_service("LSH DATA BANK PostgreSQL"), "LSH DATA BANK PostgreSQL (dev)")
            with patch("keyring.set_password") as setter:
                postgres_connection.save_connection_settings("h", 5440, "d", "u", "pw", "require", "x.crt")
            self.assertEqual(setter.call_args[0][0], "LSH DATA BANK PostgreSQL (dev)")
            with patch("keyring.get_password", return_value=None) as getter:
                postgres_connection.saved_password("u")
            self.assertEqual(getter.call_args[0][0], "LSH DATA BANK PostgreSQL (dev)")
            postgres_connection.save_app_preferences(remember_login=True, saved_username="gm", saved_login_for="u@d")
            with patch("keyring.get_password", return_value="pw") as getter:
                postgres_connection.remembered_login()
            self.assertEqual(getter.call_args[0][0], "LSH DATA BANK remembered operator (dev)")
            with patch("keyring.set_password") as setter:
                postgres_connection.save_remembered_login("gm", "pw", True)
            self.assertEqual(setter.call_args[0][0], "LSH DATA BANK remembered operator (dev)")
        with patch.object(channel, "CHANNEL", "stable"):
            self.assertEqual(channel.keyring_service("LSH DATA BANK PostgreSQL"), "LSH DATA BANK PostgreSQL")

    def test_default_host_per_channel(self):
        with patch.object(channel, "CHANNEL", "dev"):
            self.assertEqual(postgres_connection.default_connection_settings()["host"], "")
        with patch.object(channel, "CHANNEL", "stable"):
            self.assertEqual(postgres_connection.default_connection_settings()["host"],
                             "cloudhost.tail138cf8.ts.net")


def _new_db(test, **kw):
    from database import LSHDatabase
    folder = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, folder, True)
    return LSHDatabase(folder / "t.sqlite3", **kw)


class InstanceIdentityTests(unittest.TestCase):
    def test_existing_database_is_marked_stable_motus(self):
        from migrations import apply_migrations
        db = _new_db(self, initialize=False)
        with db.connect() as con:
            apply_migrations(con, False, up_to=44)
        self.assertIsNone(db.instance_info())
        with db.connect() as con:
            apply_migrations(con, False)
        info = db.instance_info()
        self.assertEqual((info["created_by_channel"], info["system"], info["name"]), ("stable", "motus", ""))
        self.assertRegex(info["id"], r"^[0-9a-f]{32}$")
        self.assertTrue(info["created_at"])

    def test_database_created_by_dev_is_stamped_dev(self):
        with patch.object(channel, "CHANNEL", "dev"):
            db = _new_db(self)
        self.assertEqual(db.instance_info()["created_by_channel"], "dev")

    def test_database_created_by_stable_is_stamped_stable(self):
        with patch.object(channel, "CHANNEL", "stable"):
            db = _new_db(self)
        self.assertEqual(db.instance_info()["created_by_channel"], "stable")

    def test_upgrading_an_old_database_never_stamps_it_dev(self):
        from migrations import apply_migrations
        db = _new_db(self, initialize=False)
        with db.connect() as con:
            apply_migrations(con, False, up_to=44)
        with patch.object(channel, "CHANNEL", "dev"):
            db.initialize()
        self.assertEqual(db.instance_info()["created_by_channel"], "stable")

    def test_current_version(self):
        from migrations import MIGRATIONS, apply_migrations, current_version
        db = _new_db(self, initialize=False)
        with db.connect() as con:
            self.assertEqual(current_version(con), 0)
        with db.connect() as con:
            apply_migrations(con, False, up_to=44)
        with db.connect() as con:
            self.assertEqual(current_version(con), 44)
        db.initialize()
        with db.connect() as con:
            self.assertEqual(current_version(con), MIGRATIONS[-1].version)


GM_PASSWORD = "secure-password-123"
FOREIGN = "BELONGS TO THE PUBLISHED LSH"


def _published_db(test, up_to=None, old_trash=False):
    """A database the published (stable) build made: user gm (ADMIN)."""
    from database import LSHDatabase
    from migrations import apply_migrations
    folder = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, folder, True)
    path = folder / "live.sqlite3"
    with patch.object(channel, "CHANNEL", "stable"):
        db = LSHDatabase(path, initialize=False)
        with db.connect() as con:
            apply_migrations(con, False, up_to=up_to)
        gm = db.create_user("gm", "Mestre", GM_PASSWORD, rank="AGENTE", role="ADMIN", clearance=5)
        if old_trash:
            doc = db.create_document("Old", "GENERAL", "GENERAL", 1, "body", gm)
            with db.connect() as con:
                con.execute("UPDATE documents SET deleted_at=? WHERE id=?", ("2020-01-01T00:00:00+00:00", doc))
    return path


def _snapshot(path):
    import sqlite3
    con = sqlite3.connect(path)
    try:
        version = con.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        audit = con.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        trash = con.execute("SELECT COUNT(*) FROM documents WHERE deleted_at IS NOT NULL").fetchone()[0]
        tables = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    finally:
        con.close()
    return version, audit, trash, tables


def _wait(auth, seconds=20):
    import time
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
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


class DevGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        test_copy.release_window_lock()
        shutil.rmtree(test_copy.copy_folder(), ignore_errors=True)

    def _controller(self, path):
        """An AuthController whose saved connection opens ``path``."""
        from database import LSHDatabase
        from qt_auth import AuthController
        patches = (patch("qt_auth.connection_settings", return_value=("postgresql://x", "require", "")),
                   patch("qt_auth.LSHDatabase", lambda **_kw: LSHDatabase(path, initialize=False)),
                   patch("qt_auth.remembered_login", return_value=None))
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        auth = AuthController()
        self.addCleanup(auth.close)
        self.addCleanup(discord_webhooks.suspend, "")
        self.addCleanup(test_copy.release_window_lock)
        _wait(auth)
        return auth

    def test_dev_refuses_sign_in_and_writes_nothing_on_a_published_database(self):
        path = _published_db(self)
        before = _snapshot(path)
        with patch.object(channel, "CHANNEL", "dev"):
            auth = self._controller(path)
            self.assertTrue(auth.foreignDatabase)
            self.assertIn(FOREIGN, auth.status)
            auth.login("gm", GM_PASSWORD)
            _wait(auth)
            self.assertFalse(auth.sessionActive)
            self.assertIn(FOREIGN, auth.status)
            auth.createInitialAdmin("x", "X", GM_PASSWORD, GM_PASSWORD)
            _wait(auth)
            self.assertIn(FOREIGN, auth.status)
        self.assertEqual(_snapshot(path), before)

    def test_dev_refuses_the_update_on_an_older_published_database(self):
        path = _published_db(self, up_to=44)
        before = _snapshot(path)
        with patch.object(channel, "CHANNEL", "dev"):
            auth = self._controller(path)
            self.assertTrue(auth.foreignDatabase)
            auth.login("gm", GM_PASSWORD)
            _wait(auth)
            self.assertFalse(auth.sessionActive)
        self.assertEqual(_snapshot(path), before)
        self.assertEqual(before[0], 44)

    def test_guard_runs_before_initialize(self):
        path = _published_db(self, old_trash=True)
        with patch.object(channel, "CHANNEL", "dev"):
            self._controller(path)
        self.assertEqual(_snapshot(path)[2], 1)          # the old trashed document was not purged

    def test_dev_creates_and_then_reopens_an_empty_database(self):
        from database import LSHDatabase
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        path = folder / "new.sqlite3"
        with patch.object(channel, "CHANNEL", "dev"):
            auth = self._controller(path)
            self.assertFalse(auth.foreignDatabase)
            self.assertTrue(auth.bootstrapRequired)
            auth.createInitialAdmin("gm", "Mestre", GM_PASSWORD, GM_PASSWORD)
            _wait(auth)
            self.assertEqual(LSHDatabase(path, initialize=False).instance_info()["created_by_channel"], "dev")
            again = self._controller(path)
            self.assertFalse(again.foreignDatabase)
            self.assertTrue(again.status.startswith("DATABASE ONLINE"), again.status)

    def test_stable_build_opens_a_published_database_as_today(self):
        path = _published_db(self)
        with patch.object(channel, "CHANNEL", "stable"):
            auth = self._controller(path)
            self.assertFalse(auth.foreignDatabase)
            auth.login("gm", GM_PASSWORD)
            _wait(auth)
            self.assertTrue(auth.sessionActive)

    def test_dev_can_still_make_a_test_copy_of_a_published_database(self):
        path = _published_db(self)
        before = _snapshot(path)
        with patch.object(channel, "CHANNEL", "dev"):
            auth = self._controller(path)
            auth.openTestCopy(True, "gm", GM_PASSWORD)
            _wait(auth, 60)
            self.assertTrue(auth.testMode, auth.status)
            self.assertTrue(auth.sessionActive, auth.status)
        self.assertEqual(_snapshot(path), before)


def _failing_reads(db, needle="schema_migrations", times=99):
    """``db.connect`` whose connections raise "database is locked" on
    statements mentioning ``needle`` (the first ``times`` of them)."""
    import sqlite3
    from contextlib import contextmanager
    original = db.connect
    left = [times]

    class _Proxy:
        def __init__(self, con):
            self._con = con

        def execute(self, sql, *args):
            if needle in sql and left[0] > 0:
                left[0] -= 1
                raise sqlite3.OperationalError("database is locked")
            return self._con.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self._con, name)

    @contextmanager
    def connect():
        with original() as con:
            yield _Proxy(con)

    return patch.object(db, "connect", connect)


class FailClosedTests(unittest.TestCase):
    """Review fix: an error while reading the schema version is never "an
    empty database" (that let the dev build in, and stamped the live one dev)."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_version_read_error_is_not_an_empty_database(self):
        import sqlite3
        from database import LSHDatabase
        from qt_auth import foreign_database
        path = _published_db(self)
        db = LSHDatabase(path, initialize=False)
        with patch.object(channel, "CHANNEL", "dev"), _failing_reads(db):
            with self.assertRaises(sqlite3.OperationalError):
                foreign_database(db)

    def test_initialize_never_stamps_dev_after_a_read_error(self):
        import sqlite3
        from database import LSHDatabase
        path = _published_db(self, up_to=44)
        db = LSHDatabase(path, initialize=False)
        with patch.object(channel, "CHANNEL", "dev"), _failing_reads(db, times=1):
            with self.assertRaises(sqlite3.OperationalError):
                db.initialize()
        self.assertEqual(_snapshot(path)[0], 44)
        self.assertIsNone(LSHDatabase(path, initialize=False).instance_info())

    def test_stable_skips_the_guard_reads(self):
        from database import LSHDatabase
        from qt_auth import foreign_database
        path = _published_db(self)
        db = LSHDatabase(path, initialize=False)
        never = AssertionError("the published build read the version for the dev guard")
        with patch.object(channel, "CHANNEL", "stable"), \
                patch("db_guard.current_version", side_effect=never), \
                patch("database.current_version", side_effect=never):
            self.assertFalse(foreign_database(db))          # no read at all in the published build
            db.initialize()                                  # no extra version read either

    def test_dev_refuses_the_typed_live_connection(self):
        from database import LSHDatabase
        from qt_auth import AuthController
        path = _published_db(self)
        before = _snapshot(path)
        with patch.object(channel, "CHANNEL", "dev"), \
                patch("qt_auth.connection_settings", return_value=("", "require", "")), \
                patch("qt_auth.remembered_login", return_value=None):
            auth = AuthController()
            self.addCleanup(auth.close)
            _wait(auth)
            with patch("qt_auth.LSHDatabase", lambda **_kw: LSHDatabase(path, initialize=False)), \
                    patch("qt_auth.install_root_certificate", return_value="root.crt"), \
                    patch("qt_auth.save_connection_settings"), \
                    patch("db_registry.remember_manual"):
                auth.configureDatabase("cloudhost.tail138cf8.ts.net", "5432", "lsh_data_bank", "lsh_app",
                                       "pw", "verify-full")
                _wait(auth)
            self.assertTrue(auth.foreignDatabase)
            self.assertIn(FOREIGN, auth.status)
            auth.login("gm", GM_PASSWORD)
            _wait(auth)
            self.assertFalse(auth.sessionActive)
        self.assertEqual(_snapshot(path), before)

    def test_dev_never_auto_signs_in_with_a_remembered_login(self):
        from database import LSHDatabase
        from qt_auth import AuthController
        path = _published_db(self)
        before = _snapshot(path)
        with patch.object(channel, "CHANNEL", "dev"), \
                patch("qt_auth.connection_settings", return_value=("postgresql://x", "require", "")), \
                patch("qt_auth.LSHDatabase", lambda **_kw: LSHDatabase(path, initialize=False)), \
                patch("qt_auth.remembered_login", return_value=("gm", GM_PASSWORD)):
            auth = AuthController()
            self.addCleanup(auth.close)
            _wait(auth)
            _wait(auth)
            self.assertFalse(auth.sessionActive)
            self.assertIn(FOREIGN, auth.status)
        self.assertEqual(_snapshot(path), before)


class DevUpdatesTests(unittest.TestCase):
    def test_updates_only_in_stable_outside_the_test_copy(self):
        import qt_app
        with patch.object(channel, "CHANNEL", "dev"):
            self.assertFalse(qt_app.updates_enabled(False))
            self.assertFalse(qt_app.updates_enabled(True))
        with patch.object(channel, "CHANNEL", "stable"):
            self.assertTrue(qt_app.updates_enabled(False))
            self.assertFalse(qt_app.updates_enabled(True))

    def test_dev_build_version_and_login_title(self):
        import qt_app
        import qt_main
        self.assertEqual(qt_main.BUILD, "11.0.20")
        with patch.object(channel, "CHANNEL", "dev"):
            self.assertEqual(qt_main.version_label(), "11.0.20-dev")
            self.assertEqual(qt_app.login_title(), "LSH DATA BANK // SECURE ACCESS (DEV)")
        with patch.object(channel, "CHANNEL", "stable"):
            self.assertEqual(qt_main.version_label(), "11.0.20")
            self.assertEqual(qt_app.login_title(), "LSH DATA BANK // SECURE ACCESS")


class VersionCheckTests(unittest.TestCase):
    def _run(self, app_channel, iss_channel, args=()):
        import check_version
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "qt_main.py").write_text('BUILD = "11.0.0"\n', encoding="utf-8")
        (root / "channel.py").write_text(f'CHANNEL = "{app_channel}"\n', encoding="utf-8")
        (root / "x.iss").write_text(f'#define AppVersion "11.0.0"\n#define AppChannel "{iss_channel}"\n',
                                    encoding="utf-8")
        with patch.object(check_version, "APP", root / "qt_main.py"), \
                patch.object(check_version, "CHANNEL_FILE", root / "channel.py"), \
                patch.object(check_version, "INSTALLER", root / "x.iss"), \
                patch.object(sys, "argv", ["check_version.py", *args]):
            return check_version.main()

    def test_matching_channel_passes(self):
        self.assertEqual(self._run("dev", "dev", ("11.0.0", "dev")), 0)
        self.assertEqual(self._run("stable", "stable"), 0)

    def test_channel_mismatch_fails(self):
        self.assertEqual(self._run("dev", "stable"), 1)

    def test_wrong_expected_channel_fails(self):
        self.assertEqual(self._run("dev", "dev", ("11.0.0", "stable")), 1)

    def test_source_tree_is_consistent(self):
        """The real qt_main.py, channel.py and LSH-Installer.iss agree, on
        whichever channel the tree is set to (dev, or stable for a release)."""
        import re
        import check_version
        root = Path(__file__).resolve().parents[1]
        build = re.search(r'^BUILD = "([^"]+)"', (root / "app" / "qt_main.py").read_text(encoding="utf-8"), re.M)
        tree = re.search(r'^CHANNEL = "([^"]+)"', (root / "app" / "channel.py").read_text(encoding="utf-8"), re.M)
        with patch.object(sys, "argv", ["check_version.py", build.group(1), tree.group(1)]):
            self.assertEqual(check_version.main(), 0)


if __name__ == "__main__":
    unittest.main()

"""11.0.0 Phase 2: game systems (Motus Ultimatum; D&D 5e not available
yet), the map image in the database, a new game with rules only."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA)
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import channel  # noqa: E402
import systems  # noqa: E402
from database import LSHDatabase  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _dnd_unavailable(test):
    """Run ``test`` as a build that doesn't have D&D yet (the stable one)."""
    from dataclasses import replace
    from functools import wraps

    @wraps(test)
    def wrapped(self):
        off = replace(systems.get_system("dnd5e"), available=False)
        with patch.dict(systems._BY_KEY, {"dnd5e": off}):
            test(self)
    return wrapped


class _TempDb:
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="lsh-systems-")
        self.db = LSHDatabase(os.path.join(self.folder, "game.db"))

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.folder, ignore_errors=True)


class RegistryTests(_TempDb, unittest.TestCase):
    def test_motus_has_every_page_and_command(self):
        motus = systems.get_system("motus")
        self.assertEqual(motus.name, "Motus Ultimatum")
        self.assertTrue(motus.available)
        self.assertEqual(motus.pages, systems.ALL_PAGES)
        self.assertTrue({"MAP", "OPERATION", "OPERATIONS", "MISSION", "MISSIONS", "ARSENAL"} <= motus.console)

    def test_dnd_is_registered_but_not_available_yet(self):
        dnd = systems.get_system("dnd5e")
        self.assertEqual(dnd.name, "D&D 5e")
        self.assertEqual(dnd.available, channel.is_dev())        # (11.1: the dev build only, until it is finished)
        for page in (2, 3, 5, 11, 13):      # operations, map, resources, research, map editor
            self.assertNotIn(page, dnd.pages)
        for page in (0, 1, 4, 6, 7, 8, 9, 10, 12):
            self.assertIn(page, dnd.pages)
        for command in ("MAP", "OPERATION", "OPERATIONS", "MISSION", "MISSIONS", "ARSENAL"):
            self.assertNotIn(command, dnd.console)

    def test_unknown_key(self):
        self.assertIsNone(systems.get_system("xyz"))
        self.assertEqual(systems.label("xyz"), "xyz")
        self.assertEqual(systems.label(""), "?")
        self.assertEqual(systems.label("motus"), "Motus Ultimatum")

    def test_system_of_a_fresh_database_is_motus(self):
        self.assertEqual(systems.system_of(self.db).key, "motus")

    def test_system_of_falls_back_to_motus_when_unreadable(self):
        class Broken:
            def instance_info(self):
                raise RuntimeError("no")
        self.assertEqual(systems.system_of(Broken()).key, "motus")
        self.assertEqual(systems.system_of(object()).key, "motus")

    def test_system_of_reads_the_stamp(self):
        self.db.set_instance_name("Mesa", "dnd5e")
        self.assertEqual(systems.system_of(self.db).key, "dnd5e")

    @_dnd_unavailable
    def test_refusal(self):
        self.assertIsNone(systems.refusal(None))
        self.assertIsNone(systems.refusal({"system": "motus"}))
        self.assertIsNone(systems.refusal({"system": ""}))
        self.assertIn("D&D 5e", systems.refusal({"system": "dnd5e"}))
        self.assertIn("xyz", systems.refusal({"system": "xyz"}))

    def test_hosting_and_registry_labels_come_from_the_systems(self):
        import db_registry
        import hosting
        self.assertEqual([key for key, _label, _ok in hosting.SYSTEMS], [s.key for s in systems.all_systems()])
        self.assertEqual(dict((k, ok) for k, _l, ok in hosting.SYSTEMS), {"motus": True, "dnd5e": channel.is_dev()})
        self.assertEqual(db_registry.SYSTEM_LABELS["motus"], "Motus Ultimatum")
        self.assertEqual(db_registry.SYSTEM_LABELS["dnd5e"], "D&D 5e")


def _wait(auth, timeout=10.0):
    import time
    from PySide6.QtWidgets import QApplication
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QApplication.processEvents()
        if not auth.busy:
            return
        time.sleep(0.01)
    raise AssertionError("the request never finished: " + auth.status)


class LoginRefusesUnavailableSystemTests(_TempDb, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _controller(self):
        from qt_auth import AuthController
        path = os.path.join(self.folder, "game.db")
        patches = (patch("qt_auth.connection_settings", return_value=("postgresql://x", "require", "")),
                   patch("qt_auth.LSHDatabase", lambda **_kw: LSHDatabase(path, initialize=False)),
                   patch("qt_auth.remembered_login", return_value=None))
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        auth = AuthController()
        self.addCleanup(auth.close)
        _wait(auth)
        return auth

    @_dnd_unavailable
    def test_a_dnd_database_is_refused_with_a_plain_message(self):
        self.db.create_user("gm", "GM", "a-long-password", rank="AGENTE", role="ADMIN", clearance=5)
        self.db.set_instance_name("Mesa", "dnd5e")
        auth = self._controller()
        self.assertTrue(auth.foreignDatabase)
        self.assertIn("D&D 5e", auth.status)
        auth.login("gm", "a-long-password")
        _wait(auth)
        self.assertFalse(auth.sessionActive)
        self.assertIn("D&D 5e", auth.status)

    def test_a_motus_database_opens(self):
        self.db.create_user("gm", "GM", "a-long-password", rank="AGENTE", role="ADMIN", clearance=5)
        auth = self._controller()
        self.assertFalse(auth.foreignDatabase)
        auth.login("gm", "a-long-password")
        _wait(auth)
        self.assertTrue(auth.sessionActive)


class MainWindowSystemTests(_TempDb, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _window(self, system=None):
        gm = self.db.create_user("gm", "GM", "a-long-password", rank="AGENTE", role="ADMIN", clearance=5)
        db = self.db

        class _Auth:
            _db = db
            _user = {"id": gm, "username": "gm", "role": "ADMIN", "clearance": 5, "display_name": "GM",
                     "rank": "AGENTE"}
            status = "DATABASE ONLINE"

            def run_background(self, operation, success, failure):
                return False

            def logout(self):
                pass

        from qt_app import MainWindow
        if system is not None:
            with patch("systems.system_of", return_value=system):
                window = MainWindow(_Auth())
        else:
            window = MainWindow(_Auth())
        self.addCleanup(window.close)
        return window

    def test_a_motus_database_shows_everything_and_the_name(self):
        window = self._window()
        self.assertEqual(window.system.key, "motus")
        self.assertIn("MOTUS ULTIMATUM", window.windowTitle())
        self.assertIn("MOTUS ULTIMATUM", window.sidebar_system.text())
        for page in range(14):
            self.assertFalse(window.nav.isRowHidden(page), page)
        window.console_input.setText("VERSION")
        window.execute_console_command()
        self.assertIn("Motus Ultimatum", window.console_output.toPlainText())

    def test_a_system_without_operations_hides_those_pages_and_commands(self):
        window = self._window(systems.get_system("dnd5e"))
        for page in (2, 3, 5, 11, 13):
            self.assertTrue(window.nav.isRowHidden(page), page)
        for page in (0, 1, 4, 10):
            self.assertFalse(window.nav.isRowHidden(page), page)
        window.console_input.setText("ARSENAL")
        window.execute_console_command()
        self.assertIn("not part of D&D 5e", window.console_output.toPlainText())
        window.console_input.setText("OPEN RESEARCH")
        window.execute_console_command()
        self.assertNotEqual(window.nav.currentRow(), 11)

    def test_the_map_shows_the_databases_image(self):
        from operations import OperationService
        window = self._window()
        self.assertFalse(window.map_canvas.has_map_image)
        window._show_map_image(window._load_map_image(None))
        self.assertFalse(window.map_canvas.has_map_image)          # (none yet: the placeholder)
        OperationService(self.db).set_map_image(window.user["id"], _png())
        loaded = window._load_map_image(window._map_image_stamp)
        self.assertIsNotNone(loaded)
        window._show_map_image(loaded)
        self.assertTrue(window.map_canvas.has_map_image)
        self.assertIsNone(window._load_map_image(window._map_image_stamp))   # unchanged: nothing fetched

    def test_console_help_lists_only_the_systems_commands(self):
        import qt_app
        full = qt_app.console_help(systems.get_system("motus"))
        self.assertEqual(full, qt_app.CONSOLE_HELP)
        short = qt_app.console_help(systems.get_system("dnd5e"))
        for gone in ("ARSENAL", "MISSION(S)", "MAP [ADMIN]", "RESEARCH", "RESOURCES", "OPERATIONS,"):
            self.assertNotIn(gone, short)
        for kept in ("DOCUMENTS", "FICHAS", "MESSAGES", "SEARCH <text>"):
            self.assertIn(kept, short)


def _png(width=40, height=20):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("#336699"))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


class MapImageTests(_TempDb, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _people(self):
        gm = self.db.create_user("gm", "GM", "a-long-password", rank="AGENTE", role="ADMIN", clearance=5)
        player = self.db.create_user("ana", "Ana", "a-long-password", rank="AGENTE")
        return gm, player

    def test_a_new_database_has_no_map_image(self):
        from operations import OperationService
        ops = OperationService(self.db)
        self.assertEqual(ops.map_image_stamp(), "")
        self.assertIsNone(ops.map_image())

    def test_the_migration_keeps_the_old_map_for_a_database_in_use(self):
        from migrations import apply_migrations
        from operations import OperationService
        path = os.path.join(self.folder, "old.db")
        old = LSHDatabase(path, initialize=False)
        with old.connect() as con:
            apply_migrations(con, False, up_to=45)
            con.execute("INSERT INTO users(username,display_name,password_salt,password_hash,rank,clearance,"
                        "role,active,created_at) VALUES('gm','GM','s','h','AGENTE',5,'ADMIN',1,'2026-01-01')")
        old.initialize()
        try:
            ops = OperationService(old)
            self.assertTrue(ops.map_image_stamp())
            self.assertEqual(ops.map_image(), (ROOT / "img" / "example_map.png").read_bytes())
        finally:
            old.close()

    def test_the_gm_sets_the_map_image(self):
        from operations import OperationService
        gm, player = self._people()
        ops = OperationService(self.db)
        png = _png()
        stamp = ops.set_map_image(gm, png)
        self.assertEqual(ops.map_image_stamp(), stamp)
        self.assertEqual(ops.map_image(), png)
        again = ops.set_map_image(gm, _png(30, 30))
        self.assertNotEqual(again, stamp)
        with self.assertRaises(PermissionError):
            ops.set_map_image(player, png)

    def test_not_an_image_or_too_big_is_refused(self):
        from operations import MAX_MAP_IMAGE_BYTES, PNG_MAGIC, OperationService
        gm, _player = self._people()
        ops = OperationService(self.db)
        with self.assertRaises(ValueError):
            ops.set_map_image(gm, b"not an image at all")
        with self.assertRaises(ValueError):
            ops.set_map_image(gm, PNG_MAGIC + b"0" * (MAX_MAP_IMAGE_BYTES + 1))
        self.assertIsNone(ops.map_image())

    def test_the_canvas_shows_a_placeholder_until_an_image_arrives(self):
        from qt_map import TerritoryMapCanvas
        canvas = TerritoryMapCanvas(admin=True)
        self.addCleanup(canvas.deleteLater)
        self.assertFalse(canvas.has_map_image)
        canvas.set_map_image(_png())
        self.assertTrue(canvas.has_map_image)
        canvas.set_map_image(None)
        self.assertFalse(canvas.has_map_image)
        canvas.set_map_image(b"garbage")
        self.assertFalse(canvas.has_map_image)


class RulesOnlyTests(_TempDb, unittest.TestCase):
    def _count(self, table):
        with self.db.connect() as con:
            return con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_a_new_game_keeps_the_rules_and_drops_the_seeded_campaign(self):
        rules = {table: self._count(table) for table in
                 ("research_nodes", "battle_condition_types", "operation_settings", "arsenal_tier_limits")}
        self.assertGreater(self._count("arsenal_items"), 0)
        self.assertGreater(self._count("item_types"), 0)
        with self.db.connect() as con:
            self.assertTrue(systems.get_system("motus").new_campaign(con))
        self.assertEqual(self._count("arsenal_items"), 0)
        self.assertEqual(self._count("item_types"), 0)
        self.assertEqual(rules, {table: self._count(table) for table in rules})
        self.assertEqual(rules["research_nodes"], 75)

    def test_a_game_with_accounts_is_never_emptied(self):
        self.db.create_user("gm", "GM", "a-long-password", rank="AGENTE", role="ADMIN", clearance=5)
        before = self._count("item_types")
        with self.db.connect() as con:
            self.assertFalse(systems.get_system("motus").new_campaign(con))
        self.assertEqual(self._count("item_types"), before)

    def test_create_database_prepares_a_rules_only_game(self):
        import qt_databases
        path = os.path.join(self.folder, "hosted.db")
        entry = {"username": "r", "host": "127.0.0.1", "port": 5440, "database": "d", "sslmode": "verify-ca",
                 "cert_file": ""}
        with patch("qt_databases.LSHDatabase", lambda **_kw: LSHDatabase(path)):
            qt_databases._prepare_database(entry, "pw", "Mesa nova", "motus")
        made = LSHDatabase(path)
        try:
            with made.connect() as con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM item_types").fetchone()[0], 0)
                self.assertEqual(con.execute("SELECT COUNT(*) FROM arsenal_items").fetchone()[0], 0)
                self.assertEqual(con.execute("SELECT COUNT(*) FROM campaign_assets").fetchone()[0], 0)
            self.assertEqual(made.instance_info()["name"], "Mesa nova")
            self.assertEqual(made.instance_info()["system"], "motus")
        finally:
            made.close()


if __name__ == "__main__":
    unittest.main()

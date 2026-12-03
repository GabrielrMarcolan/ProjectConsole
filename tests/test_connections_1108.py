"""11.0.8: the database list, the connection settings and joining (each test failed before its fix)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA)
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import db_registry  # noqa: E402
import discovery  # noqa: E402
import invites  # noqa: E402
import postgres_connection  # noqa: E402
from test_hosting_1100 import _MemoryKeyring  # noqa: E402


def _clean(test):
    def remove():
        for path in (db_registry.registry_path(), postgres_connection._settings_path(),
                     postgres_connection._preferences_path()):
            path.unlink(missing_ok=True)
    remove()
    test.addCleanup(remove)


def _game(name, host, database, kind="joined", **extra):
    return {"name": name, "system": "motus", "host": host, "port": 5440, "database": database, "username": "u",
            "sslmode": "verify-ca", "cert_file": "", "fingerprint": "AA", "kind": kind, **extra}


class RememberedLoginTests(unittest.TestCase):
    def setUp(self):
        _MemoryKeyring(self)
        _clean(self)

    def test_it_belongs_to_the_database_it_was_saved_on(self):
        mesa = db_registry.save_entry(_game("Mesa", "10.0.0.5", "lsh_mesa"), "pw1")
        outra = db_registry.save_entry(_game("Outra", "10.0.0.6", "lsh_outra"), "pw2")
        db_registry.select_entry(mesa["id"])
        postgres_connection.save_remembered_login("gm", "secret", True)
        self.assertEqual(postgres_connection.remembered_login(), ("gm", "secret"))
        db_registry.select_entry(outra["id"])
        self.assertIsNone(postgres_connection.remembered_login())        # (not signed in there with it)
        db_registry.select_entry(mesa["id"])
        self.assertEqual(postgres_connection.remembered_login(), ("gm", "secret"))
        db_registry.move_entry(mesa["id"], "100.70.1.2", 5440)              # (same game, reached over the VPN)
        self.assertEqual(postgres_connection.remembered_login(), ("gm", "secret"))

    def test_one_remembered_before_11_is_the_players_database(self):
        postgres_connection.save_connection_settings(postgres_connection.LIVE_HOST, 5432, "lsh_data_bank", "lsh_app",
                                                     "pw", "verify-full", "x.crt")
        postgres_connection.save_remembered_login("gm", "secret", True)
        preferences = postgres_connection.load_app_preferences()
        path = postgres_connection._preferences_path()
        old = json.loads(path.read_text(encoding="utf-8"))
        old.pop("saved_login_for", None)                                  # (as 11.0.7 wrote it)
        path.write_text(json.dumps(old), encoding="utf-8")
        self.assertTrue(preferences["remember_login"])
        self.assertEqual(postgres_connection.remembered_login(), ("gm", "secret"))
        postgres_connection.save_connection_settings("10.0.0.5", 5440, "lsh_mesa", "u", "pw", "verify-ca", "x.crt")
        self.assertIsNone(postgres_connection.remembered_login())


class RegistryTests(unittest.TestCase):
    def setUp(self):
        _MemoryKeyring(self)
        _clean(self)

    def test_a_broken_list_file_is_no_crash(self):
        good = db_registry.save_entry(_game("Mesa", "10.0.0.5", "lsh_mesa"), "pw")
        data = json.loads(db_registry.registry_path().read_text(encoding="utf-8"))
        data["entries"] += [None, "x", {"name": "no id"}, {"id": 5}]
        db_registry.registry_path().write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual([entry["id"] for entry in db_registry.list_entries()], [good["id"]])
        self.assertEqual(db_registry.get_entry(good["id"])["name"], "Mesa")

    def test_a_joined_game_keeps_every_address_of_its_invite(self):
        invite = invites.Invite("Mesa", "motus", ("192.168.0.9", "100.70.1.2"), 5440, "lsh_mesa", "u", "pw", "AA")
        with patch("db_registry._reachable", side_effect=lambda host, port, timeout=2: host == "192.168.0.9"):
            entry = db_registry.save_entry(db_registry.entry_from_invite(invite), "pw")
        db_registry.select_entry(entry["id"])
        self.assertEqual(entry["host"], "192.168.0.9")
        # away from home: the Wi-Fi address is gone, the VPN one answers
        with patch("db_registry._reachable", side_effect=lambda host, port, timeout=2: host == "100.70.1.2"):
            self.assertTrue(db_registry.follow_host(entry["id"]))
        self.assertEqual(db_registry.get_entry(entry["id"])["host"], "100.70.1.2")
        self.assertIn("100.70.1.2", postgres_connection.saved_connection_settings()[0])
        with patch("db_registry._reachable", return_value=False):
            self.assertFalse(db_registry.follow_host(entry["id"]))          # (nothing answers: it stays)
        self.assertEqual(db_registry.get_entry(entry["id"])["host"], "100.70.1.2")

    def test_advanced_on_a_saved_game_keeps_that_game(self):
        joined = db_registry.save_entry(_game("Mesa", "10.0.0.5", "lsh_mesa", cert_file="C:/certs/mesa.crt"), "old")
        self.assertEqual(db_registry.matching_entry("10.0.0.5", 5440, "lsh_mesa", "u")["id"], joined["id"])
        db_registry.remember_manual("10.0.0.5", 5440, "lsh_mesa", "u", "new", "verify-ca")
        entries = db_registry.list_entries()
        self.assertEqual([(e["id"], e["kind"], e["cert_file"]) for e in entries],
                         [(joined["id"], "joined", "C:/certs/mesa.crt")])
        self.assertEqual(db_registry.entry_password(joined["id"]), "new")

    def test_advanced_uses_the_saved_games_certificate(self):
        from qt_auth import AuthController
        joined = db_registry.save_entry(_game("Mesa", "10.0.0.5", "lsh_mesa", cert_file="C:/certs/mesa.crt"), "old")
        db_registry.select_entry(joined["id"])
        seen = {}

        class Stop(Exception):
            pass

        def database(*_args, **kwargs):
            seen.update(kwargs)
            raise Stop()
        auth = AuthController.__new__(AuthController)
        with patch("qt_auth.LSHDatabase", side_effect=database), \
                patch.object(AuthController, "_run_task", lambda self, operation, *a: operation()), \
                patch.object(AuthController, "_set_status", lambda self, text: None):
            auth._busy = False
            with self.assertRaises(Stop):
                auth.configureDatabase("10.0.0.5", "5440", "lsh_mesa", "u", "new", "verify-ca")
        self.assertEqual(seen["sslrootcert"], "C:/certs/mesa.crt")


class NetworkInputTests(unittest.TestCase):
    def test_a_bogus_discovery_answer_is_ignored(self):
        def packet(**changes):
            data = {"lsh": 1, "channel": "dev", "port": 5440, "fingerprint": "AA",
                    "games": [{"name": "Mesa", "system": "motus", "database": "lsh_mesa"}], **changes}
            return json.dumps(data).encode()
        self.assertEqual(len(discovery.parse_answer(packet(), "10.0.0.5")), 1)
        for bad in (packet(port=70000), packet(port=0), packet(port=True), packet(games=[{"name": "x"}]),
                    packet(games=[{"name": "x" * 500, "system": "motus", "database": "lsh_mesa"}])):
            self.assertEqual(discovery.parse_answer(bad, "10.0.0.5"), [])

    def test_an_invite_with_a_word_for_addresses_is_damaged(self):
        good = invites.encode_invite(invites.Invite("Mesa", "motus", ("10.0.0.5",), 5440, "lsh_mesa", "u", "pw", "AA"))
        self.assertEqual(invites.decode_invite(good).hosts, ("10.0.0.5",))
        import base64
        import zlib
        for bad in ({"h": "10.0.0.5"}, {"p": True}, {"h": [""]}):
            data = {"v": 1, "n": "Mesa", "s": "motus", "h": ["10.0.0.5"], "p": 5440, "d": "lsh_mesa", "u": "u",
                    "w": "pw", "f": "AA", **bad}
            code = "LSH1" + base64.b32encode(zlib.compress(json.dumps(data).encode())).decode().rstrip("=")
            with self.assertRaises(ValueError):
                invites.decode_invite(code)


class WorkInProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_dnd_says_it_is_a_work_in_progress(self):
        import channel
        import qt_databases
        with patch("hosting.list_adapters", return_value=[]), patch("hosting.HostServer.initialized", return_value=False):
            wizard = qt_databases.CreateDatabaseWizard(None)
        self.addCleanup(wizard.close)
        index = wizard.system.findData("dnd5e")
        text = wizard.system.itemText(index)
        self.assertIn("work in progress" if channel.is_dev() else "coming soon", text)
        self.assertEqual(wizard.system.itemText(wizard.system.findData("motus")), "Motus Ultimatum")


if __name__ == "__main__":
    unittest.main()

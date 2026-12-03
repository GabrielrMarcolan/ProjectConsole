"""11.0.9: joining, invite codes, ADVANCED and connection errors (each test failed before its fix)."""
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
import hosting  # noqa: E402
import invites  # noqa: E402
import postgres_connection  # noqa: E402
import qt_databases  # noqa: E402
from test_connections_1108 import _clean, _game  # noqa: E402
from test_hosting_1100 import _MemoryKeyring  # noqa: E402

DER = b"the host's certificate"
FP = invites.fingerprint(DER)


def _invite(*hosts, database="lsh_mesa"):
    return invites.encode_invite(invites.Invite("Mesa", "motus", hosts, 5440, database, "lsh_mesa_app", "pw", FP))


class JoinTests(unittest.TestCase):
    def setUp(self):
        _MemoryKeyring(self)
        _clean(self)

    def test_a_found_game_is_joined_where_it_answers(self):
        # the GM's PC got another address from the router since the code was made
        found = discovery.Found("192.168.0.20", 5440, "Mesa", "motus", "lsh_mesa", FP, "dev")

        def fetch(host, port):
            if host != "192.168.0.20":
                raise ConnectionRefusedError("refused")
            return DER
        with patch("db_registry._reachable", side_effect=lambda host, port, timeout=2: host == "192.168.0.20"):
            entry = qt_databases.run_join(_invite("192.168.0.9"), found, fetch=fetch)
        self.assertEqual(entry["host"], "192.168.0.20")
        self.assertIn("192.168.0.20", entry["hosts"])

    def test_joining_a_game_this_pc_hosts_keeps_it_hosted(self):
        hosted = db_registry.save_entry(_game("Mesa", "127.0.0.1", "lsh_mesa", kind="hosted", fingerprint=FP,
                                              cert_file="C:/certs/own.crt"), "pw")
        with patch("db_registry._reachable", return_value=True):
            entry = qt_databases.run_join(_invite("192.168.0.9"), fetch=lambda host, port: DER)
        self.assertEqual(entry["id"], hosted["id"])
        self.assertEqual([(e["kind"], e["host"]) for e in db_registry.list_entries()], [("hosted", "127.0.0.1")])

    def test_an_invite_for_the_gms_pc_only_says_so(self):
        def fetch(host, port):
            raise ConnectionRefusedError("refused")
        with patch("db_registry._reachable", return_value=False), self.assertRaises(ValueError) as caught:
            qt_databases.run_join(_invite("127.0.0.1"), fetch=fetch)
        self.assertIn("THIS PC ONLY", str(caught.exception))


class InviteTests(unittest.TestCase):
    def test_no_invite_code_without_an_address(self):
        cfg = hosting.HostConfig(5440, "vpn", "Tailscale", [{"database": "lsh_mesa", "role": "r", "name": "Mesa",
                                                             "system": "motus"}])
        server = hosting.HostServer(folder=Path(os.environ["LOCALAPPDATA"]) / "nohost", bin_dir=".")
        with patch.object(server, "config", return_value=cfg), patch.object(server, "addresses", return_value=[]), \
                patch.object(server, "certificate_pem", return_value=invites.der_to_pem(DER)), \
                self.assertRaises(ValueError) as caught:
            server.invite("lsh_mesa", "pw")
        self.assertIn("VPN", str(caught.exception))


class AdvancedTests(unittest.TestCase):
    def setUp(self):
        _MemoryKeyring(self)
        _clean(self)

    def test_advanced_with_a_new_address_keeps_the_game(self):
        joined = db_registry.save_entry(_game("Mesa", "10.0.0.5", "lsh_mesa", cert_file="C:/certs/mesa.crt"), "pw")
        db_registry.select_entry(joined["id"])
        # ADVANCED shows the game's settings; the player types the GM's new address
        self.assertEqual(db_registry.matching_entry("10.0.0.7", 5440, "lsh_mesa", "u")["id"], joined["id"])
        db_registry.remember_manual("10.0.0.7", 5440, "lsh_mesa", "u", "pw", "verify-ca")
        self.assertEqual([(e["id"], e["kind"], e["host"], e["cert_file"]) for e in db_registry.list_entries()],
                         [(joined["id"], "joined", "10.0.0.7", "C:/certs/mesa.crt")])

    def test_another_game_with_the_same_login_is_not_taken_for_it(self):
        joined = db_registry.save_entry(_game("Mesa", "10.0.0.5", "lsh_mesa", cert_file="C:/certs/mesa.crt"), "pw")
        db_registry.select_entry(joined["id"])
        self.assertIsNone(db_registry.matching_entry("10.0.0.7", 5440, "lsh_outra", "u"))


class DiscoveryTests(unittest.TestCase):
    def test_a_host_with_many_games_is_still_found(self):
        games = [{"database": f"lsh_game{i}_abcd", "role": "r", "name": "Uma mesa de nome comprido " * 3,
                  "system": "motus"} for i in range(150)]
        games[0]["name"] = "x" * 400
        packet = discovery.answer(discovery.QUERY, hosting.HostConfig(5440, "lan", "", games), "AA")
        self.assertLessEqual(len(packet), discovery.MAX_ANSWER)
        found = discovery.parse_answer(packet, "10.0.0.5")
        self.assertGreater(len(found), 10)
        self.assertEqual(found[0].database, "lsh_game0_abcd")

    def test_a_game_name_has_a_length_limit(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        with patch("hosting.list_adapters", return_value=[]), patch("hosting.HostServer.initialized", return_value=False):
            wizard = qt_databases.CreateDatabaseWizard(None)
        self.addCleanup(wizard.close)
        self.assertLessEqual(wizard.name.maxLength(), 120)


class ErrorTests(unittest.TestCase):
    def setUp(self):
        _MemoryKeyring(self)
        _clean(self)

    def test_a_failed_connection_says_why(self):
        import psycopg
        import psycopg_pool
        from database import LSHDatabase

        class Pool:
            def __init__(self, *args, **kwargs):
                pass

            def getconn(self):
                raise psycopg_pool.PoolTimeout("couldn't get a connection after 10.00 sec")

            def close(self):
                pass
        db = LSHDatabase(dsn="postgresql://u:p@127.0.0.1:1/x", sslmode="require", initialize=False)
        self.addCleanup(db.close)
        with patch("psycopg_pool.ConnectionPool", Pool), self.assertRaises(psycopg.OperationalError) as caught:
            with db.connect():
                pass
        self.assertNotIsInstance(caught.exception, psycopg_pool.PoolTimeout)     # (the reason, not the wait)
        self.assertNotIn("couldn't get a connection", str(caught.exception))

    def test_a_timeout_is_not_an_expired_certificate(self):
        detail = postgres_connection._connection_error_detail("connection timeout expired")
        self.assertIn("timed out", detail)
        self.assertIn("expired", postgres_connection._connection_error_detail(
            "certificate verify failed: certificate has expired"))

    def test_a_joined_games_errors_point_at_the_gm(self):
        from qt_auth import AuthController
        joined = db_registry.save_entry(_game("Mesa", "10.0.0.5", "lsh_mesa"), "pw")
        db_registry.select_entry(joined["id"])
        changed = type("OperationalError", (Exception,), {})("certificate verify failed: self-signed certificate")
        down = type("OperationalError", (Exception,), {})('connection to server at "10.0.0.5", port 5440 failed: '
                                                          "Connection refused")
        self.assertIn("invite code", AuthController._error_detail(changed))
        self.assertNotIn("LSH-Setup", AuthController._error_detail(changed))
        self.assertIn("GM", AuthController._error_detail(down))
        import psycopg
        stopped = psycopg.errors.ConnectionTimeout("connection timeout expired")      # (the GM's host is off)
        self.assertIn("GM", AuthController._error_detail(stopped))
        # the players' database keeps its own advice
        self.assertIn("root.crt", postgres_connection._connection_error_detail(changed))


if __name__ == "__main__":
    unittest.main()

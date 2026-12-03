"""11.0.10: a host restart, a VPN that is off, ADVANCED's errors, the dev host beside the published one
(each test failed before its fix)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA)
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import channel  # noqa: E402
import db_registry  # noqa: E402
import discovery  # noqa: E402
import hosting  # noqa: E402
import qt_databases  # noqa: E402
from test_connections_1108 import _clean, _game  # noqa: E402
from test_hosting_1100 import _MemoryKeyring, _host_server, _wait  # noqa: E402


class HostRestartTests(unittest.TestCase):
    """The GM's host restarted (STOP / START, WHO CAN CONNECT, the PC woke up): a player's open LSH
    used to fail its next requests ("server closed the connection unexpectedly"), one per pooled
    connection."""

    def setUp(self):
        _MemoryKeyring(self)

    def test_a_host_restart_is_not_an_error(self):
        from urllib.parse import quote
        from database import LSHDatabase
        server = _host_server(self)
        made = server.create_database("Mesa R", "motus")
        dsn = (f"postgresql://{made['role']}:{quote(made['password'], safe='')}@127.0.0.1:{server.config().port}"
               f"/{made['database']}")
        db = LSHDatabase(dsn=dsn, sslmode="verify-ca", sslrootcert=str(server.data / "server.crt"),
                         initialize=False)
        self.addCleanup(db.close)
        failures = []

        def query():
            try:
                with db.connect() as con:
                    con.execute("SELECT 1").fetchone()
            except Exception as exc:
                failures.append(str(exc).strip()[:80])

        threads = [threading.Thread(target=query) for _ in range(4)]       # (several pooled connections)
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        server.stop()
        server.start()
        for _ in range(6):
            query()
        self.assertEqual(failures, [])

    def test_only_a_first_statement_is_tried_again(self):
        import psycopg
        import database

        class Dead:
            closed = broken = False
            ran = []

            def execute(self, sql, *args):
                self.ran.append(sql)
                if self.closed:
                    raise psycopg.OperationalError("server closed the connection unexpectedly")
                return type("Cursor", (), {"description": []})()

        replaced = []
        first = Dead()
        con = database._PostgreSQLConnection(first, replace=lambda dead: replaced.append(dead) or Dead())
        con.execute("SELECT 1")
        first.closed = True                       # (dies after the first statement: something already ran)
        with self.assertRaises(psycopg.OperationalError):
            con.execute("UPDATE x SET y=1")
        self.assertEqual(replaced, [])
        # a statement that fails for another reason isn't tried again either
        failing = Dead()
        failing.execute = lambda sql, *args: (_ for _ in ()).throw(psycopg.errors.SyntaxError("bad"))
        con = database._PostgreSQLConnection(failing, replace=lambda dead: replaced.append(dead) or Dead())
        with self.assertRaises(psycopg.errors.SyntaxError):
            con.execute("SELEC 1")
        self.assertEqual(replaced, [])


class _Admin:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, *args):
        return None


class VpnOffTests(unittest.TestCase):
    def setUp(self):
        _MemoryKeyring(self)
        _clean(self)

    def test_delete_game_with_the_vpn_off(self):
        # the game was dropped, then rewriting who may connect needed the VPN's adapter: an error, and the
        # picker kept a game that no longer existed
        folder = Path(tempfile.mkdtemp(prefix="lsh-vpnoff-"))
        self.addCleanup(shutil.rmtree, folder, True)
        server = hosting.HostServer(folder=folder, bin_dir=".")
        server.data.mkdir(parents=True)
        (server.data / "PG_VERSION").write_text("18", encoding="ascii")
        game = {"database": "lsh_mesa_ab12", "role": "lsh_mesa_ab12_app", "name": "Mesa", "system": "motus"}
        server.save_config(hosting.HostConfig(5450, "vpn", "Tailscale", [game]))
        hosting.game_password("lsh_mesa_ab12", store="pw")
        entry = db_registry.save_entry(_game("Mesa", "127.0.0.1", "lsh_mesa_ab12", kind="hosted"), "pw")
        with patch.object(server, "admin_connect", return_value=_Admin()), \
                patch.object(server, "start"), patch.object(server, "running", return_value=False), \
                patch("hosting.list_adapters", return_value=[]):
            qt_databases.run_delete("lsh_mesa_ab12", server=server)
        self.assertIsNone(server.game("lsh_mesa_ab12"))
        self.assertIsNone(db_registry.get_entry(entry["id"]))
        self.assertIsNone(hosting.game_password("lsh_mesa_ab12"))


class AdvancedErrorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        _MemoryKeyring(self)
        _clean(self)

    def _advanced(self, database):
        import psycopg
        from qt_auth import AuthController
        joined = db_registry.save_entry(_game("Mesa", "10.0.0.5", "lsh_mesa"), "pw")
        db_registry.select_entry(joined["id"])
        with patch.object(AuthController, "_open_database", staticmethod(lambda: (None, False, None, False))):
            auth = AuthController()                     # (the joined game at 10.0.0.5 isn't there)
            _wait(auth)
        refused = psycopg.OperationalError('connection to server at "10.9.9.9", port 5432 failed: Connection refused')
        with patch("qt_auth.foreign_database", side_effect=refused):
            auth.configureDatabase("10.9.9.9", "5432", database, "u", "pw", "verify-full")
            _wait(auth)
        return auth.status

    def test_another_databases_error_is_not_the_open_games(self):
        # ADVANCED typed for the players' database while a joined game is open: "ask the GM for a new
        # invite code" was the open game's advice
        status = self._advanced("lsh_data_bank")
        self.assertIn("DATABASE SETUP ERROR", status)
        self.assertNotIn("GM", status.split("//", 1)[1])

    def test_the_games_own_settings_keep_its_advice(self):
        self.assertIn("GM's PC", self._advanced("lsh_mesa"))


ADAPTERS = [hosting.Adapter("Wi-Fi", "192.168.0.12", 24), hosting.Adapter("Tailscale", "100.70.1.2", 32)]
GAME = {"database": "lsh_mesa_ab12", "role": "r", "name": "Mesa", "system": "motus"}


class _Server:
    """A host whose WHO CAN CONNECT is changed."""

    def __init__(self, mode, games=(GAME,)):
        self.mode, self.games = mode, list(games)

    def initialized(self):
        return True

    def config(self):
        return hosting.HostConfig(5450, self.mode, "Tailscale", self.games)

    def addresses(self, adapters=None):
        return hosting.player_addresses(self.mode, adapters or [], "Tailscale")

    def set_reach(self, mode, vpn_adapter="", adapters=None):
        self.mode = mode
        return self.config()


class ReachTests(unittest.TestCase):
    def _reach(self, server, mode):
        with patch("hosting.list_adapters", return_value=ADAPTERS), patch("hosting.run_firewall", return_value=True):
            return qt_databases.run_reach(server, mode, "Tailscale" if mode == "vpn" else "")

    def test_players_are_told_to_get_a_new_code(self):
        # LAN -> VPN: the players' codes have the LAN address; the GM wasn't told
        firewall, note = self._reach(_Server("lan"), "vpn")
        self.assertIs(firewall, True)
        self.assertIn("100.70.1.2", note)
        self.assertIn("INVITE CODE", note)

    def test_nothing_to_say_when_the_addresses_stay(self):
        self.assertEqual(self._reach(_Server("vpn"), "vpn")[1], "")
        self.assertEqual(self._reach(_Server("lan", games=()), "vpn")[1], "")

    def test_a_new_game_on_a_vpn_host_with_the_vpn_off(self):
        # the wizard can't change who can connect ("or pick THIS PC ONLY" pointed at a disabled choice)
        with self.assertRaises(ValueError) as caught:
            qt_databases.run_create("Outra", "motus", "vpn", "Tailscale", server=_Server("vpn"),
                                    adapters=ADAPTERS[:1])
        self.assertIn("HOST ON THIS PC", str(caught.exception))
        self.assertNotIn("THIS PC ONLY", str(caught.exception))


class UpdateSourceTests(unittest.TestCase):
    """Since 11.0.0 anyone can host a game: its GM could PUBLISH AN UPDATE (any program, called "LSH
    12.0") and every player of that game was offered to install it."""

    def test_only_the_players_database_offers_updates(self):
        import postgres_connection
        import qt_app
        from database import LSHDatabase
        hosted = LSHDatabase(dsn="postgresql://u:p@127.0.0.1:5440/lsh_mesa_ab12", initialize=False)
        joined = LSHDatabase(dsn="postgresql://u:p@192.168.0.12:5440/lsh_mesa_ab12", initialize=False)
        players = LSHDatabase(dsn=f"postgresql://lsh_app:p@{postgres_connection.LIVE_HOST.upper()}:5432/lsh_data_bank",
                              initialize=False)
        for db in (hosted, joined, players):
            self.addCleanup(db.close)
        with patch.object(channel, "CHANNEL", "stable"):
            self.assertFalse(qt_app.updates_enabled(False, hosted))
            self.assertFalse(qt_app.updates_enabled(False, joined))
            self.assertTrue(qt_app.updates_enabled(False, players))
            self.assertFalse(qt_app.updates_enabled(True, players))


class WebhookScopeTests(unittest.TestCase):
    """The Discord webhooks were the PC's, not the database's: a GM who opened another game (a test game,
    a D&D one, someone else's) posted its missions and battles in the campaign's Discord channels."""

    def setUp(self):
        import discord_webhooks
        _MemoryKeyring(self)
        _clean(self)
        self.hooks = discord_webhooks
        path = discord_webhooks._config_path()
        path.unlink(missing_ok=True)
        self.addCleanup(path.unlink, missing_ok=True)
        env = patch.dict(os.environ, {key: "" for key in ("LSH_DISCORD_WEBHOOK_URL", "LSH_DISCORD_DEV_WEBHOOK_URL",
                                                          "LSH_DISCORD_BATTLE_WEBHOOK_URL")})
        env.start()
        self.addCleanup(env.stop)

    @staticmethod
    def _open(host, database):
        import postgres_connection
        postgres_connection.save_connection_settings(host, 5432, database, "u", "pw", "require", "root.crt")

    def test_a_games_webhooks_stay_with_it(self):
        self._open("10.0.0.5", "lsh_mesa")
        self.hooks.save_webhook_url("https://discord.com/api/webhooks/1/mesa", "missions")
        self.hooks.set_capture_posts(False)
        self._open("10.0.0.6", "lsh_outra")
        self.assertEqual(self.hooks.get_webhook_url("missions"), "")
        self.assertFalse(self.hooks.send_webhook("mission_created", {"title": "x"}))
        self.assertTrue(self.hooks.capture_posts_enabled())
        self.hooks.save_webhook_url("https://discord.com/api/webhooks/2/outra", "missions")
        self._open("10.0.0.5", "lsh_mesa")
        self.assertEqual(self.hooks.get_webhook_url("missions"), "https://discord.com/api/webhooks/1/mesa")
        self.assertFalse(self.hooks.capture_posts_enabled())

    def test_webhooks_saved_before_are_the_players_databases(self):
        import json
        import postgres_connection
        path = self.hooks._config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"url": "https://discord.com/api/webhooks/9/old",
                                    "missions_url": "https://discord.com/api/webhooks/9/old",
                                    "battle_url": "https://discord.com/api/webhooks/9/battle"}), encoding="utf-8")
        self._open("127.0.0.1", "lsh_mesa")
        self.assertEqual(self.hooks.get_webhook_url("battle"), "")
        self._open(postgres_connection.LIVE_HOST, "lsh_data_bank")
        self.assertEqual(self.hooks.get_webhook_url("missions"), "https://discord.com/api/webhooks/9/old")
        self.assertEqual(self.hooks.get_webhook_url("battle"), "https://discord.com/api/webhooks/9/battle")
        # saving one of them there keeps the others
        self.hooks.save_webhook_url("https://discord.com/api/webhooks/9/new", "missions")
        self.assertEqual(self.hooks.get_webhook_url("battle"), "https://discord.com/api/webhooks/9/battle")


class PastedCodeTests(unittest.TestCase):
    def test_a_code_pasted_from_a_chat_is_read(self):
        # Discord's `code` / ```code```, "here is the code: ...", a quote: "damaged" for the player
        import invites
        invite = invites.Invite("Mesa", "motus", ("192.168.0.12",), 5440, "lsh_mesa_ab12", "lsh_mesa_ab12_app", "pw", "AA")
        code = invites.encode_invite(invite)
        for text in (f"`{code}`", f"```\n{code}\n```", f"Here is the code: {code}", f'"{code}".', f"> {code}",
                     code.lower()):
            self.assertEqual(invites.decode_invite(text), invite, text[:20])
        with self.assertRaises(ValueError):
            invites.decode_invite(code[:-6])


@unittest.skipUnless(channel.is_dev(), "the dev build beside the published one")
class DevBesideStableTests(unittest.TestCase):
    """The dev host on the GM's PC took the published host's discovery port (its scan answered
    nobody) and rewrote / deleted the published host's firewall rules (same names)."""

    def test_the_dev_host_never_touches_the_published_ones(self):
        self.assertNotEqual(discovery.PORT, 47321)
        self.assertEqual(hosting.DISCOVERY_PORT, discovery.PORT)
        self.assertNotEqual(hosting.DEFAULT_PORT, 5440)
        for port in (5440, hosting.DEFAULT_PORT):
            names = hosting._rule_names(port)
            self.assertNotIn("LSH discovery 47321", names)
            self.assertNotIn(f"LSH host {port}", names)
        commands = hosting.firewall_commands(5440, "local", [])
        self.assertFalse(any("name=LSH discovery 47321" in command or "name=LSH host 5440" in command
                             for command in commands))


if __name__ == "__main__":
    unittest.main()

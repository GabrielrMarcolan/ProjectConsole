"""11.0.20 phones stage 7c, task 1: the PC-side logic fixes the phones bug sweep needs
(attack form rules without Qt, webhook status / save, the briefing error, database-down
answers, blank-text wording, the live message cursor and the firewall rule check)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import json
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

import campaign_gm  # noqa: E402
import discord_webhooks  # noqa: E402
import targeting  # noqa: E402
from database import LSHDatabase  # noqa: E402
from mobile import config as mobile_config  # noqa: E402
from mobile import documents, gm, live, server  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from mobile.routes import Refused  # noqa: E402
from mobile.sessions import SessionStore  # noqa: E402
from operations import OperationService  # noqa: E402

OLD_NEEDS = {
    "perfura": lambda spec: spec["colisao"] == "ATRAVESSA",
    "raio": lambda spec: spec["aoe"] not in ("UNICO", "TRAJETO") or spec["tipo"] == "CONE",
    "efeito": lambda spec: spec["duracao"] > 0,
    "colisao": lambda spec: spec["trajetoria"] == "RETA",
    "largura": lambda spec: spec["tipo"] in ("LINHA", "PROJETIL") or spec["aoe"] == "TRAJETO",
    "alcance_min": lambda spec: spec["mira"] != "DIRECAO",
}
URL = "https://discord.com/api/webhooks/123/SECRET-TOKEN-A"
URL2 = "https://discord.com/api/webhooks/456/SECRET-TOKEN-B"


class AttackFormTests(unittest.TestCase):
    def specs(self):
        for kind in targeting.KINDS:
            base = targeting.clean_ability({"tipo": kind})
            yield base
            for key, values in (("colisao", targeting.COLLISIONS), ("aoe", targeting.AOE_SHAPES),
                                ("trajetoria", targeting.TRAJECTORIES), ("mira", targeting.AIM_MODES)):
                for value in values:
                    yield targeting.clean_ability({**base, key: value, "duracao": 2, "raio": 2})
            yield targeting.clean_ability({**base, "duracao": 0})

    def test_field_needed_equals_the_old_lambdas(self):
        count = 0
        for spec in self.specs():
            for key, old in OLD_NEEDS.items():
                self.assertEqual(targeting.field_needed(spec, key), old(spec), (spec, key))
                count += 1
            for key in ("mira", "alcance", "afeta", "saltos"):
                self.assertTrue(targeting.field_needed(spec, key))
        self.assertGreater(count, 100)

    def test_attack_form_shape_and_round_trip(self):
        self.assertEqual(targeting.attack_form(None)["spec"], targeting.BASE)
        form = targeting.attack_form({"tipo": "LINHA", "alcance": 99, "largura": 4})
        self.assertEqual(form["spec"], targeting.clean_ability({"tipo": "LINHA", "alcance": 99, "largura": 4}))
        self.assertEqual(form["spec"]["alcance"], targeting.MAX_RANGE)
        self.assertEqual(targeting.clean_ability(form["spec"]), form["spec"])
        self.assertEqual([f["key"] for f in form["fields"]], [
            "mira", "alcance", "alcance_min", "trajetoria", "largura", "colisao", "perfura", "aoe", "raio",
            "afeta", "saltos", "distancia_salto", "duracao", "efeito"])
        number = next(f for f in form["fields"] if f["key"] == "largura")
        self.assertEqual((number["kind"], number["min"], number["max"], number["step"]), ("number", 1, 9, 2))
        choice = next(f for f in form["fields"] if f["key"] == "aoe")
        self.assertEqual(choice["kind"], "choice")
        self.assertEqual([c["key"] for c in choice["choices"]], list(targeting.AOE_SHAPES))
        self.assertTrue(all(f["label"] for f in form["fields"]))
        self.assertTrue(all(f["tip"] for f in form["fields"] if f["kind"] == "number"))
        self.assertEqual([k["key"] for k in form["kinds"]], list(targeting.KINDS))
        cone = next(k for k in form["kinds"] if k["key"] == "CONE")
        self.assertEqual(cone["fields"], list(targeting.KIND_FIELDS["CONE"]))
        self.assertEqual(cone["preset"], targeting.PRESETS["CONE"])
        self.assertEqual(cone["hint"], targeting.KIND_HINTS["CONE"])


class WebhookTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        path = Path(self.folder.name) / "discord_webhook.json"
        self.patches = [mock.patch.object(discord_webhooks, "_config_path", lambda: path),
                        mock.patch.object(discord_webhooks, "_database", lambda: ("gm@game", False)),
                        mock.patch.dict("os.environ", {"LSH_DISCORD_WEBHOOK_URL": "", "LSH_DISCORD_DEV_WEBHOOK_URL": "",
                                                       "LSH_DISCORD_BATTLE_WEBHOOK_URL": ""})]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.folder.cleanup()

    def test_status_never_holds_a_url(self):
        self.assertEqual(discord_webhooks.webhook_status(),
                         {"missions": False, "developer": False, "battle": False, "captures": True})
        discord_webhooks.save_webhooks({"missions": URL, "battle": URL2, "captures": False}, False)
        status = discord_webhooks.webhook_status()
        self.assertEqual(status, {"missions": True, "developer": False, "battle": True, "captures": False})
        self.assertNotIn("SECRET", json.dumps(status))
        self.assertNotIn("discord", json.dumps(status))

    def test_save_changes_only_the_keys_given(self):
        discord_webhooks.save_webhooks({"missions": URL, "battle": URL2}, False)
        sent = discord_webhooks.save_webhooks({"battle": ""}, False)
        self.assertEqual(sent, [])
        self.assertEqual(discord_webhooks.get_webhook_url("missions"), URL)
        self.assertEqual(discord_webhooks.get_webhook_url("battle"), "")
        self.assertTrue(discord_webhooks.capture_posts_enabled())

    def test_a_bad_url_saves_nothing(self):
        discord_webhooks.save_webhooks({"missions": URL}, False)
        with self.assertRaises(ValueError):
            discord_webhooks.save_webhooks({"missions": URL2, "developer": "http://example.com/x"}, False)
        self.assertEqual(discord_webhooks.get_webhook_url("missions"), URL)

    def test_test_messages_use_the_fake_sender(self):
        with mock.patch.object(discord_webhooks, "test_webhook", return_value=True) as test:
            sent = discord_webhooks.save_webhooks({"missions": URL, "battle": URL2}, True)
        self.assertEqual(sent, ["battle", "mission"])
        self.assertEqual([call.args for call in test.call_args_list], [(URL2, "battle"), (URL, "missions")])


class OperationErrorTests(unittest.TestCase):
    def test_start_operation_returns_the_error_and_the_post_flag(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = LSHDatabase(Path(folder.name) / "x.sqlite3")
        ops = OperationService(db)
        self.addCleanup(setattr, OperationService, "require_mission", OperationService.require_mission)
        OperationService.require_mission = False
        gm_id = db.create_user("gm", "GM", "secure-password-000", rank="AGENTE", role="ADMIN", clearance=5)
        zed = db.create_user("zed", "Zed", "secure-password-111", rank="AGENTE")
        bad = campaign_gm.start_operation(ops, gm_id, {"title": "A", "user_ids": [zed]},
                                          send=mock.Mock(side_effect=RuntimeError("boom")))
        self.assertFalse(bad["posted"])
        self.assertIn("boom", bad["error"])
        ops.close_operation(gm_id) if hasattr(ops, "close_operation") else None
        none = campaign_gm.start_operation(ops, gm_id, {"title": "B", "user_ids": [zed]}, send=lambda *a, **k: False)
        self.assertEqual((none["posted"], none["error"]), (False, None))


class ErrorsMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def _in_db_layer(exc):
        """``exc`` raised from a frame of app/database.py (what a real driver failure looks like)."""
        namespace = {}
        exec(compile("def fail(exc):\n    raise exc\n", str(ROOT / "app" / "database.py"), "exec"), namespace)
        try:
            namespace["fail"](exc)
        except BaseException as raised:
            return raised

    @staticmethod
    def _raised_from(exc, filename, name=None):
        namespace = {"__name__": name} if name else {}
        source = "def fail(exc):" + chr(10) + "    raise exc" + chr(10)
        exec(compile(source, filename, "exec"), namespace)
        try:
            namespace["fail"](exc)
        except BaseException as raised:
            return raised

    async def _probe(self, exc):
        """GET a route that raises ``exc`` (the errors middleware wraps every route)."""
        async def boom(request):
            raise exc
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        app = server.make_app({}, SessionStore(Path(folder.name) / "s.sqlite3"), EventBus(), lambda: [],
                              "12.0.0-test", "admin-token-for-tests")
        app.router.add_get("/boom", boom)
        client = TestClient(TestServer(app))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        resp = await client.get("/boom", headers={"X-LSH-API": "2"})
        return resp.status, await resp.json()

    async def test_database_down_is_503_game_offline(self):
        PgOperational = type("OperationalError", (Exception,), {"__module__": "psycopg.errors"})
        PgInterface = type("InterfaceError", (Exception,), {"__module__": "psycopg"})
        for exc in (PgOperational("server closed the connection"), PgInterface("connection is closed"),
                    sqlite3.OperationalError("unable to open database file"),
                    self._in_db_layer(ConnectionRefusedError("refused")), self._in_db_layer(OSError("disk"))):
            status, body = await self._probe(exc)
            self.assertEqual(status, 503, exc)
            self.assertIn("game_offline", json.dumps(body))
            self.assertIn("The game is offline right now.", json.dumps(body))

    async def test_database_down_with_a_relative_file_name(self):
        # (a PyInstaller build reports relative names)
        for filename, name in (("database.py", None), ("app/database.py", None), (r"app\postgres_connection.py", None),
                               ("<frozen>", "app.database"), ("<frozen>", "postgres_connection")):
            exc = self._raised_from(ConnectionRefusedError("refused"), filename, name)
            status, _body = await self._probe(exc)
            self.assertEqual(status, 503, (filename, name))

    async def test_a_relative_file_outside_the_database_layer_stays_500(self):
        for filename, name in (("other/database.py", None), ("app/discord_webhooks.py", None),
                               ("<frozen>", "requests.database"), ("<frozen>", "discord_webhooks")):
            exc = self._raised_from(ConnectionResetError("webhook"), filename, name)
            status, _body = await self._probe(exc)
            self.assertEqual(status, 500, (filename, name))

    async def test_other_errors_stay_500(self):
        # (a connection reset by Discord, or any OSError, outside the database layer is a bug)
        for exc in (ConnectionResetError("webhook"), OSError("x"), RuntimeError("bug"), sqlite3.OperationalError("no such table: x"), KeyError("k")):
            status, body = await self._probe(exc)
            self.assertEqual(status, 500, exc)
            self.assertIn("internal", json.dumps(body))


class TextWordingTests(unittest.TestCase):
    def refusal(self, call):
        with self.assertRaises(Refused) as caught:
            call()
        return json.loads(caught.exception.response.text)

    def message(self, body):
        return body.get("error", {}).get("message") if isinstance(body.get("error"), dict) else body.get("message")

    def test_blank_reason_uses_the_pc_wording(self):
        self.assertEqual(self.message(self.refusal(lambda: gm._text("", "The reason"))),
                         "Enter a non-zero amount and a short reason.")
        self.assertEqual(self.message(self.refusal(lambda: gm._text("   ", "The rank"))), "The rank is required.")
        self.assertEqual(self.message(self.refusal(lambda: gm._text(5, "The rank"))), "The rank must be text.")
        self.assertEqual(self.message(self.refusal(lambda: documents._text(" ", "The title"))),
                         "The title is required.")
        self.assertEqual(self.message(self.refusal(lambda: documents._text(None, "The title"))),
                         "The title must be text.")
        self.assertEqual(gm._text("", "The note", required=False), "")


class LiveCursorTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "x.sqlite3")
        self.ana = self.db.create_user("ana", "Ana", "secure-password-000", rank="AGENTE", clearance=2)
        self.bia = self.db.create_user("bia", "Bia", "secure-password-111", rank="AGENTE", clearance=2)
        self.cid = OperationService(self.db).dm_conversation(self.ana, self.bia)
        self.watcher = live.GameWatcher("g1", self.db, EventBus())
        self.watcher.prime()

    def tearDown(self):
        self.folder.cleanup()

    def insert(self, mid):
        with self.db.connect() as con:
            con.execute("INSERT INTO user_messages(id,conversation_id,sender_id,message_text,created_at) "
                        "VALUES(?,?,?,?,?)", (mid, self.cid, self.ana, f"m{mid}", "2026-12-15T10:00:00"))

    def ids(self):
        return [e[1]["message_id"] for e in self.watcher.poll_once() if e[0] == "message"]

    def test_a_lower_id_committed_later_is_announced_once(self):
        self.insert(6)
        self.assertEqual(self.ids(), [6])
        self.insert(5)
        self.assertEqual(self.ids(), [5])
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.ids(), [])

    def test_nothing_is_announced_twice_after_the_window(self):
        self.insert(10)
        self.assertEqual(self.ids(), [10])
        later = time.monotonic() + 120
        with mock.patch.object(live.time, "monotonic", return_value=later):
            self.assertEqual(self.ids(), [])       # (10 is older than 60 s but inside the id window)
            self.insert(11)
            self.assertEqual(self.ids(), [11])
            self.assertEqual(self.ids(), [])
        self.assertIn(10, self.watcher._seen_messages)

    def test_old_ids_are_forgotten_only_when_they_cannot_be_read_again(self):
        self.insert(1)
        self.assertEqual(self.ids(), [1])
        self.insert(300)
        later = time.monotonic() + 120
        with mock.patch.object(live.time, "monotonic", return_value=later):
            self.assertEqual(self.ids(), [300])
            self.assertEqual(self.ids(), [])
        self.assertNotIn(1, self.watcher._seen_messages)
        self.assertEqual(self.ids(), [])


class FirewallTests(unittest.TestCase):
    def test_rule_present_with_an_injected_runner(self):
        cfg = mobile_config.MobileConfig()
        seen = []

        def runner(command):
            seen.append(command)
            return 0
        self.assertIs(mobile_config.firewall_rule_present(cfg, runner), True)
        self.assertEqual(seen[0][:5], ["netsh", "advfirewall", "firewall", "show", "rule"])
        self.assertEqual(seen[0][5], f"name={mobile_config._rule_name(cfg.port)}")
        self.assertIs(mobile_config.firewall_rule_present(cfg, lambda command: 1), False)

        def missing(command):
            raise FileNotFoundError("netsh")
        self.assertIsNone(mobile_config.firewall_rule_present(cfg, missing))


if __name__ == "__main__":
    unittest.main()

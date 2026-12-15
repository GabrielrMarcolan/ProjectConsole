"""12.x phones: units of the Android stage 1 foundation (Qt-free database guard,
and the mobile service pieces added by later tasks)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import channel  # noqa: E402
import db_guard  # noqa: E402
from database import LSHDatabase  # noqa: E402


class GuardTests(unittest.TestCase):
    def test_guard_imports_without_qt(self):
        code = ("import sys; sys.path.insert(0,'app'); import db_guard; "
                "assert 'PySide6' not in sys.modules")
        result = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(channel.is_dev(), "the dev guard only runs in dev builds")
    def test_dev_refuses_published_database(self):
        with tempfile.TemporaryDirectory() as folder:
            db = LSHDatabase(Path(folder) / "x.sqlite3")
            for created_by, foreign in (("stable", True), ("dev", False)):
                with db.connect() as con:
                    con.execute("UPDATE lsh_instance SET created_by_channel=?", (created_by,))
                self.assertTrue(channel.is_dev())
                self.assertEqual(db_guard.foreign_database(db), foreign, created_by)
            self.assertIsNone(db_guard.system_refusal(db))

    def test_qt_auth_still_exposes_the_guard(self):
        import qt_auth
        self.assertIs(qt_auth.foreign_database, db_guard.foreign_database)
        self.assertIs(qt_auth.system_refusal, db_guard.system_refusal)


PC_CODE_LITERAL = "LSH1-PDNBL-S55BK-BUAEA-E4B3Z-T6SYN-3HUJY-TWNLN-DZANE-CA2FR-6EH45-CUFSF-3HPU3-4GLGX-Z4MHV-DBQ3Q-5DRYW-B2IZZ-FR5IV-5IANK-Q55CS-KSGGI-KFSBG-W7QSG-4PU3B-QVOS6-WLQ5D-4BVY6-AJGRN-NMP56-QN4H4-IPA7Y-SFSWK-5I5X4-J3XXI-OHG"
FIXTURE_CODE = "LSHM1-PDNKW-VRKKO-ZDFVC-RZJJ3-EUXSJ-UWU4V-CIJFK-QQSJN-FZEVL-USRFI-DIVZP-GS6KB-MA6Z5-FALMQ-M2MGV-FDCTR-GKIJX-ILECW-WWI2D-AUBTW-QYAIY-RDEA3-AMCQ3-LIBFS-ZQWPI-QHCJK-YTUSQ-FJJLK-MJTGA-Y5EU2-KA5WH-E4VVU-IRFLK-ABCFI-YZ6"


class PhoneInviteTests(unittest.TestCase):
    def setUp(self):
        import invites
        from mobile import phone_invite
        self.invites, self.pi = invites, phone_invite
        self.fixture = phone_invite.PhoneInvite("Mesa de Teste", "motus", "0f1e2d3c",
                                                ("100.101.102.103", "192.168.0.10"), 5460, ":".join(["AB"] * 32))

    def test_round_trip(self):
        code = self.pi.encode_phone_invite(self.fixture)
        self.assertTrue(code.startswith("LSHM1-"))
        self.assertEqual(self.pi.decode_phone_invite(code), self.fixture)

    def test_decode_tolerates_chat_paste(self):
        code = self.pi.encode_phone_invite(self.fixture)
        pasted = "here: `" + code.lower().replace("-", " \n") + "`."
        self.assertEqual(self.pi.decode_phone_invite(pasted), self.fixture)

    def test_pc_code_is_named(self):
        code = self.invites.encode_invite(self.invites.Invite("M", "motus", ("1.2.3.4",), 5432, "d", "u", "p", "AB"))
        with self.assertRaises(ValueError) as ctx:
            self.pi.decode_phone_invite(code)
        self.assertEqual(str(ctx.exception), self.pi.PC_CODE)

    def test_damaged(self):
        import dataclasses
        good = self.pi.encode_phone_invite(self.fixture)
        bad = [good[:len(good) // 2], "", "garbage"]
        for change in ({"hosts": ()}, {"port": 0}, {"game_id": ""}):
            bad.append(self.pi.encode_phone_invite(dataclasses.replace(self.fixture, **change)))
        wrong_v = self.invites.pack({"v": 2, "n": "a", "s": "b", "g": "c", "h": ["1.2.3.4"], "p": 5460, "f": "AB"}, "LSHM1")
        bad.append(wrong_v)
        for text in bad:
            with self.assertRaises(ValueError, msg=text) as ctx:
                self.pi.decode_phone_invite(text)
            self.assertEqual(str(ctx.exception), self.pi.PHONE_DAMAGED, text)

    def test_pc_invites_unchanged(self):
        expected = self.invites.Invite("Mesa", "motus", ("100.1.2.3", "192.168.0.10"), 5432, "lsh", "player", "pw", "AB:CD")
        self.assertEqual(self.invites.decode_invite(PC_CODE_LITERAL), expected)
        self.assertEqual(self.invites.encode_invite(expected), PC_CODE_LITERAL)

    def test_fixture_literal(self):
        self.assertEqual(self.pi.encode_phone_invite(self.fixture), FIXTURE_CODE)


class SessionTests(unittest.TestCase):
    def setUp(self):
        from datetime import datetime, timezone
        from mobile import sessions
        self.sessions = sessions
        self.dt, self.utc = datetime, timezone.utc
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "sub" / "s.sqlite3"
        self.store = sessions.SessionStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_token_resolves_only_for_its_game(self):
        token = self.store.create("g1", 7, "Pixel")
        got = self.store.resolve("g1", token)
        self.assertEqual((got["game_id"], got["user_id"], got["device"]), ("g1", 7, "Pixel"))
        self.assertIsNone(self.store.resolve("g2", token))
        self.assertIsNone(self.store.resolve("g1", token + "x"))

    def test_token_not_stored_in_clear(self):
        token = self.store.create("g1", 7, "Pixel")
        for f in self.path.parent.iterdir():
            self.assertNotIn(token.encode(), f.read_bytes(), f.name)

    def test_idle_60_days_expires(self):
        from datetime import timedelta
        token = self.store.create("g1", 7, "Pixel")
        seen = self.dt.fromisoformat(self.store.list("g1")[0]["last_seen"])
        self.assertIsNone(self.store.resolve("g1", token, now=seen + timedelta(days=61)))
        self.assertIsNotNone(self.store.resolve("g1", token, now=seen + timedelta(days=59)))

    def test_last_seen_refresh_is_throttled(self):
        from datetime import timedelta
        token = self.store.create("g1", 7, "Pixel")
        seen = self.dt.fromisoformat(self.store.list("g1")[0]["last_seen"])
        self.store.resolve("g1", token, now=seen + timedelta(seconds=30))
        self.assertEqual(self.dt.fromisoformat(self.store.list("g1")[0]["last_seen"]), seen)
        later = seen + timedelta(seconds=90)
        self.store.resolve("g1", token, now=later)
        self.assertEqual(self.dt.fromisoformat(self.store.list("g1")[0]["last_seen"]), later)

    def test_revoke_and_revoke_user(self):
        a = self.store.create("g1", 7, "A")
        b = self.store.create("g1", 7, "B")
        c = self.store.create("g1", 8, "C")
        self.store.revoke(self.store.resolve("g1", a)["id"])
        self.assertIsNone(self.store.resolve("g1", a))
        self.assertEqual(self.store.revoke_user("g1", 7), 1)
        self.assertIsNone(self.store.resolve("g1", b))
        self.assertIsNotNone(self.store.resolve("g1", c))
        self.assertEqual(self.store.revoke_user("g1", 7), 0)

    def test_list_order(self):
        from datetime import timedelta
        a = self.store.create("g1", 1, "A")
        b = self.store.create("g1", 2, "B")
        self.store.create("g2", 3, "other game")
        seen = self.dt.fromisoformat(self.store.list("g1")[0]["last_seen"])
        self.store.resolve("g1", b, now=seen + timedelta(minutes=5))
        devices = [s["device"] for s in self.store.list("g1")]
        self.assertEqual(devices, ["B", "A"])
        self.assertEqual(len(devices), 2)

    def test_default_store_location(self):
        store = self.sessions.default_store()
        self.assertEqual(store.path, channel.app_data_folder() / "mobile" / "sessions.sqlite3")


class EventBusTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from mobile import events
        self.events = events
        self.bus = events.EventBus(capacity=3)

    def test_ids_increase_per_game(self):
        self.assertEqual(self.bus.publish("g1", "a", {}), 1)
        self.assertEqual(self.bus.publish("g1", "a", {}), 2)
        self.assertEqual(self.bus.publish("g2", "a", {}), 1)

    def test_latest(self):
        self.assertEqual(self.bus.latest("g1"), 0)
        self.assertNotIn("g1", self.bus._games)         # (asking creates no state)
        for _ in range(5):                              # (past the ring's capacity of 3)
            self.bus.publish("g1", "e", {})
        self.bus.publish("g2", "e", {}, users=[9])
        self.assertEqual(self.bus.latest("g1"), 5)
        self.assertEqual(self.bus.latest("g2"), 1)

    def test_since_shape_and_order(self):
        self.bus.publish("g1", "x", {"n": 1}, notify={"title": "T", "body": "B"})
        self.bus.publish("g1", "y", {"n": 2})
        got = self.bus.since("g1", 0, 7)
        self.assertEqual(got, [
            {"id": 1, "type": "x", "data": {"n": 1}, "notify": {"title": "T", "body": "B"}},
            {"id": 2, "type": "y", "data": {"n": 2}, "notify": None},
        ])
        self.assertEqual([e["id"] for e in self.bus.since("g1", 1, 7)], [2])

    def test_since_filters_by_user(self):
        self.bus.publish("g1", "all", {})
        self.bus.publish("g1", "mine", {}, users=[1])
        self.bus.publish("g1", "theirs", {}, users=[2, 3])
        self.assertEqual([e["type"] for e in self.bus.since("g1", 0, 1)], ["all", "mine"])
        self.assertEqual([e["type"] for e in self.bus.since("g1", 0, 2)], ["all", "theirs"])

    def test_since_none_after_overflow(self):
        for _ in range(5):
            self.bus.publish("g1", "e", {})
        self.assertIsNone(self.bus.since("g1", 1, 1))
        self.assertEqual([e["id"] for e in self.bus.since("g1", 2, 1)], [3, 4, 5])

    def test_since_latest_and_unknown_game(self):
        for _ in range(5):
            self.bus.publish("g1", "e", {})
        self.assertEqual(self.bus.since("g1", 5, 1), [])
        self.assertEqual(self.bus.since("g1", 99, 1), [])
        self.assertEqual(self.bus.since("nope", 0, 1), [])

    def test_no_resync_without_overflow(self):
        self.bus.publish("g1", "e", {})
        self.assertEqual(len(self.bus.since("g1", 0, 1)), 1)

    def test_start_id_offsets_ids_and_keeps_backlog(self):
        bus = self.events.EventBus(capacity=3, start_id=1000)
        self.assertEqual(bus.publish("g1", "a", {}), 1001)
        self.assertEqual(bus.publish("g1", "a", {}), 1002)
        self.assertEqual(bus.latest("g1"), 1002)
        # a brand-new phone (after=0) gets the backlog: nothing was dropped
        self.assertEqual([e["id"] for e in bus.since("g1", 0, 1)], [1001, 1002])
        self.assertEqual([e["id"] for e in bus.since("g1", 1001, 1)], [1002])
        self.assertEqual(bus.since("g1", 1002, 1), [])

    def test_start_id_old_cursor_resyncs(self):
        bus = self.events.EventBus(capacity=3, start_id=1000)
        self.assertIsNone(bus.since("g1", 500, 1))          # (a cursor from before a restart; no events yet)
        bus.publish("g1", "a", {})
        self.assertIsNone(bus.since("g1", 500, 1))
        self.assertEqual(bus.since("g1", 0, 1)[0]["id"], 1001)
        self.assertEqual(bus.since("nope", 0, 1), [])

    def test_start_id_overflow_resyncs(self):
        bus = self.events.EventBus(capacity=3, start_id=1000)
        for _ in range(5):
            bus.publish("g1", "e", {})
        self.assertIsNone(bus.since("g1", 0, 1))
        self.assertIsNone(bus.since("g1", 1001, 1))
        self.assertEqual([e["id"] for e in bus.since("g1", 1002, 1)], [1003, 1004, 1005])

    async def test_queues_receive_matching_events(self):
        q1 = self.bus.subscribe("g1", 1)
        q2 = self.bus.subscribe("g1", 2)
        q_other = self.bus.subscribe("g2", 1)
        self.bus.publish("g1", "all", {})
        self.bus.publish("g1", "only1", {"k": 1}, users=[1])
        self.assertEqual([q1.get_nowait()["type"], q1.get_nowait()["type"]], ["all", "only1"])
        self.assertEqual(q2.get_nowait()["type"], "all")
        self.assertTrue(q2.empty())
        self.assertTrue(q_other.empty())

    async def test_unsubscribe(self):
        q = self.bus.subscribe("g1", 1)
        self.bus.unsubscribe("g1", q)
        self.bus.publish("g1", "e", {})
        self.assertTrue(q.empty())
        self.bus.unsubscribe("g1", q)
        self.bus.unsubscribe("nope", q)


class MobileConfigTests(unittest.TestCase):
    def setUp(self):
        import mobile.config as mc
        self.mc = mc
        self.folder = mc.mobile_folder()
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_sandbox_never_touches_the_run_key(self):
        fake = unittest.mock.MagicMock()
        with unittest.mock.patch.object(self.mc, "winreg", fake),                 unittest.mock.patch.dict(os.environ, {"LSH_NO_AUTOSTART": "1"}):
            self.mc.set_start_with_windows(True, remember=False)
            self.mc.set_start_with_windows(False, remember=False)
            self.assertFalse(self.mc.start_with_windows())
        fake.OpenKey.assert_not_called()
        with unittest.mock.patch.object(self.mc, "winreg", fake),                 unittest.mock.patch.dict(os.environ, {"LSH_NO_AUTOSTART": ""}):
            self.mc.set_start_with_windows(False, remember=False)
        fake.OpenKey.assert_called()

    def test_defaults_without_file(self):
        cfg = self.mc.load_config()
        self.assertEqual((cfg.port, cfg.mode, cfg.vpn_adapter, cfg.games),
                         (self.mc.SERVICE_PORT, "vpn", "", []))
        self.assertIsNot(self.mc.MobileConfig().games, self.mc.MobileConfig().games)

    def test_round_trip(self):
        cfg = self.mc.MobileConfig(port=5999, mode="lan", vpn_adapter="Tailscale", games=["a", "b"])
        self.mc.save_config(cfg)
        self.assertEqual(self.mc.load_config(), cfg)
        self.assertFalse((self.folder / "mobile.tmp").exists())

    def test_damaged_json_gives_defaults(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "mobile.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.mc.load_config(), self.mc.MobileConfig())
        (self.folder / "mobile.json").write_text('{"port": "x", "mode": 5}', encoding="utf-8")
        self.assertEqual(self.mc.load_config(), self.mc.MobileConfig())

    def test_certificate_made_once(self):
        crt, key = self.mc.ensure_certificate()
        self.assertTrue(crt.is_file() and key.is_file())
        first = self.mc.certificate_fingerprint()
        self.assertRegex(first, r"^([0-9A-F]{2}:){31}[0-9A-F]{2}$")
        self.mc.ensure_certificate()
        self.assertEqual(self.mc.certificate_fingerprint(), first)

    def test_file_without_firewall_signature_still_loads(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "mobile.json").write_text(
            '{"port": 5999, "mode": "lan", "vpn_adapter": "", "games": ["a"]}', encoding="utf-8")
        self.assertEqual(self.mc.load_config(), self.mc.MobileConfig(5999, "lan", "", ["a"], ""))
        cfg = self.mc.MobileConfig(5999, "lan", "", ["a"], "5999|lan||")
        self.mc.save_config(cfg)
        self.assertEqual(self.mc.load_config(), cfg)

    def test_certificate_pair_is_remade_when_broken(self):
        """Key first, then certificate, each through a temp file: a reader never sees half a
        file or a certificate without its key; a missing or mismatched half remakes both."""
        crt, key = self.mc.ensure_certificate()
        first = self.mc.certificate_fingerprint()
        key.unlink()
        self.mc.ensure_certificate()
        second = self.mc.certificate_fingerprint()
        self.assertNotEqual(second, first)
        crt.unlink()
        self.mc.ensure_certificate()
        third = self.mc.certificate_fingerprint()
        self.assertNotEqual(third, second)
        old_key = key.read_text(encoding="ascii")
        crt.unlink()
        self.mc.ensure_certificate()                 # (a new pair: the old key no longer matches)
        key.write_text(old_key, encoding="ascii")    # (key from one pair, certificate from another)
        self.mc.ensure_certificate()
        import ssl
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(str(crt), str(key))
        crt.write_text("garbage", encoding="ascii")
        self.mc.ensure_certificate()
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(str(crt), str(key))
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.endswith(".tmp")], [])

    def test_writes_go_through_a_temp_file(self):
        import os
        replaced = []
        real = os.replace

        def spy(src, dst):
            replaced.append(Path(dst).name)
            return real(src, dst)
        with unittest.mock.patch.object(self.mc.os, "replace", spy):
            self.mc.ensure_certificate()
            self.mc.admin_token()
        self.assertEqual(replaced, ["service.key", "service.crt", "admin.token"])

    def test_admin_token_made_once(self):
        token = self.mc.admin_token()
        self.assertGreaterEqual(len(token), 32)
        self.assertEqual(self.mc.admin_token(), token)

    def test_cidrs_and_hosts(self):
        import hosting
        adapters = [hosting.Adapter("Tailscale", "100.101.102.103", 32),
                    hosting.Adapter("Wi-Fi", "192.168.1.5", 24)]
        cfg = self.mc.MobileConfig(mode="vpn", vpn_adapter="Tailscale")
        self.assertEqual(self.mc.allowed_cidrs(cfg, adapters), ["100.64.0.0/10", "127.0.0.1/32", "::1/128"])
        self.assertEqual(self.mc.invite_hosts(cfg, adapters), ["100.101.102.103"])
        self.assertEqual(self.mc.allowed_cidrs(self.mc.MobileConfig(mode="local"), []), ["127.0.0.1/32", "::1/128"])

    def test_firewall_commands(self):
        name = f"LSH phones {5470}" + (" (dev)" if channel.is_dev() else "")
        delete = ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={name}"]

        def add(remote):
            return ["netsh", "advfirewall", "firewall", "add", "rule", f"name={name}", "dir=in",
                    "action=allow", "protocol=TCP", "localport=5470", f"remoteip={remote}"]
        self.assertEqual(self.mc.phone_firewall_commands(5470, "lan", []), [delete, add("LocalSubnet")])
        self.assertEqual(self.mc.phone_firewall_commands(5470, "vpn", ["100.64.0.0/10"]),
                         [delete, add("100.64.0.0/10")])
        self.assertEqual(self.mc.phone_firewall_commands(5470, "local", []), [delete])
        if channel.is_dev():
            self.assertTrue(name.endswith(" (dev)"))

    def test_firewall_rule_leaves_out_this_pc(self):
        """PHONES... > APPLY passes allowed_cidrs (with 127.0.0.1/32 and ::1/128): netsh rejects
        ::1 in remoteip ("an IP address ... is not valid"), so the rule was never made and the
        GM read "the administrator prompt was refused" after accepting it. Loopback never
        crosses the firewall: it stays out of the rule."""
        cidrs = ["100.64.0.0/10", "127.0.0.1/32", "::1/128"]
        commands = self.mc.phone_firewall_commands(5470, "vpn", cidrs)
        self.assertEqual(commands[-1][-1], "remoteip=100.64.0.0/10")
        only_this_pc = self.mc.phone_firewall_commands(5470, "vpn", ["127.0.0.1/32", "::1/128"])
        self.assertEqual(len(only_this_pc), 1)                   # (just the delete: nothing to open)

    def test_run_key_and_command(self):
        self.assertEqual(self.mc.run_key_name(), "LSH phones" + (" (dev)" if channel.is_dev() else ""))
        command = self.mc.service_command()
        self.assertEqual(command[-1], "--mobile-service")
        self.assertTrue(command[-2].endswith("qt_main.py"))


class UserNamesTests(unittest.TestCase):
    class FakeDb:
        def __init__(self):
            self.closed, self.queried = 0, 0

        def list_users(self):
            self.queried += 1
            return [{"id": 1, "display_name": "Ana", "username": "ana"},
                    {"id": 2, "display_name": "", "username": "bob"}]

        def close(self):
            self.closed += 1

    def test_names_and_the_database_is_closed(self):
        import qt_phones
        db = self.FakeDb()
        with unittest.mock.patch.object(qt_phones.db_registry, "entry_database", return_value=db), \
                unittest.mock.patch.object(qt_phones.db_guard, "foreign_database", return_value=False):
            self.assertEqual(qt_phones.user_names("x"), {1: "Ana", 2: "bob"})
        self.assertEqual((db.queried, db.closed), (1, 1))

    def test_foreign_database_is_not_read(self):
        import qt_phones
        db = self.FakeDb()
        with unittest.mock.patch.object(qt_phones.db_registry, "entry_database", return_value=db), \
                unittest.mock.patch.object(qt_phones.db_guard, "foreign_database", return_value=True):
            self.assertEqual(qt_phones.user_names("x"), {})
        self.assertEqual((db.queried, db.closed), (0, 1))

    def test_closed_when_listing_fails(self):
        import qt_phones
        db = self.FakeDb()
        db.list_users = unittest.mock.Mock(side_effect=OSError("down"))
        with unittest.mock.patch.object(qt_phones.db_registry, "entry_database", return_value=db), \
                unittest.mock.patch.object(qt_phones.db_guard, "foreign_database", return_value=False):
            self.assertEqual(qt_phones.user_names("x"), {})
        self.assertEqual(db.closed, 1)


class PhonesDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        import shutil
        import db_registry
        import mobile.config as mc
        shutil.rmtree(mc.mobile_folder(), ignore_errors=True)
        import qt_phones
        patcher = unittest.mock.patch.object(qt_phones, "user_names", return_value={1: "Ana"})
        self.user_names = patcher.start()
        self.addCleanup(patcher.stop)
        self.entry = db_registry.save_entry({"name": "Mesa", "system": "motus", "host": "127.0.0.1", "port": 5432,
                                             "database": "lsh_mesa", "username": "u", "kind": "hosted"}, "pw")

    def _pump(self, dialog):
        import time
        end = time.time() + 5
        while dialog.applying and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()
        self.assertFalse(dialog.applying)

    def test_phone_invite_for(self):
        import hosting
        import qt_phones
        from mobile import phone_invite
        import mobile.config as mc
        adapters = [hosting.Adapter("Tailscale", "100.101.102.103", 32), hosting.Adapter("Wi-Fi", "192.168.1.5", 24)]
        cfg = mc.MobileConfig(port=5470, mode="vpn", vpn_adapter="Tailscale", games=[self.entry["id"]])
        code = qt_phones.phone_invite_for(self.entry, cfg, adapters, ":".join(["AB"] * 32), "Mesa", "motus")
        got = phone_invite.decode_phone_invite(code)
        self.assertEqual((got.game_id, got.port, got.hosts, got.name, got.system),
                         (self.entry["id"], 5470, ("100.101.102.103",), "Mesa", "motus"))

    def test_dialog_says_when_phones_lack_the_system(self):
        from unittest.mock import patch
        import db_registry
        import hosting
        import qt_phones
        import mobile.config as mc
        dnd = db_registry.save_entry({"name": "Masmorra", "system": "dnd5e", "host": "127.0.0.1", "port": 5432,
                                      "database": "lsh_dnd", "username": "u", "kind": "hosted"}, "pw")
        with patch.object(hosting, "list_adapters", return_value=[]), \
                patch.object(mc, "start_with_windows", return_value=False):
            motus = qt_phones.PhonesDialog(self.entry["id"])
            self.assertTrue(motus.system_note.isHidden())
            dialog = qt_phones.PhonesDialog(dnd["id"])
            self.assertFalse(dialog.system_note.isHidden())
            self.assertIn("only Motus Ultimatum", dialog.system_note.text())
            self.assertTrue(dialog.autostart.toolTip())

    def test_dialog_builds_offscreen(self):
        from unittest.mock import patch
        import hosting
        import qt_phones
        import mobile.config as mc
        from mobile import control, runner
        adapters = [hosting.Adapter("Tailscale", "100.101.102.103", 32)]
        with patch.object(hosting, "list_adapters", return_value=adapters),                 patch.object(hosting, "run_firewall", return_value=True) as fw,                 patch.object(mc, "set_start_with_windows") as autostart,                 patch.object(mc, "start_with_windows", return_value=False),                 patch.object(runner, "start_mobile_service", return_value="running") as ensure,                 patch.object(control, "reload", return_value=True) as reload,                 patch.object(control, "send_notice", return_value=True) as notice:
            dialog = qt_phones.PhonesDialog(self.entry["id"])
            self.assertFalse(dialog.allow.isChecked())
            self.assertTrue(dialog.invite_box.isHidden())
            self.assertTrue(dialog.qr.pixmap().isNull())
            self.assertEqual([dialog.mode.itemData(i) for i in range(dialog.mode.count())], ["lan", "vpn"])
            dialog.allow.setChecked(True)
            dialog.apply_button.click()
            self._pump(dialog)
            self.assertEqual(mc.load_config().games, [self.entry["id"]])
            fw.assert_called_once()
            autostart.assert_called_once_with(False)
            ensure.assert_called_once()
            reload.assert_called_once()
            self.assertFalse(dialog.invite_box.isHidden())
            self.assertFalse(dialog.qr.pixmap().isNull())
            self.assertGreaterEqual(dialog.qr.pixmap().width(), 240)
            self.assertTrue(dialog.invite_text.toPlainText().startswith("LSHM1-"))
            dialog.test_button.click()
            notice.assert_called_once_with(self.entry["id"], "LSH", "Test notification from the GM's PC.")
            self.assertIn("SENT", dialog.notice_status.text().upper())
            dialog.allow.setChecked(False)
            dialog.apply_button.click()
            self._pump(dialog)
            self.assertEqual(mc.load_config().games, [])
            self.assertTrue(dialog.invite_box.isHidden())

    def test_firewall_refused_still_saves_and_starts(self):
        from unittest.mock import patch
        import hosting
        import qt_phones
        import mobile.config as mc
        from mobile import control, runner
        with patch.object(hosting, "list_adapters", return_value=[]),                 patch.object(hosting, "run_firewall", return_value=False),                 patch.object(mc, "set_start_with_windows"), patch.object(mc, "start_with_windows", return_value=False),                 patch.object(runner, "start_mobile_service", return_value="running") as ensure,                 patch.object(control, "reload", return_value=True):
            dialog = qt_phones.PhonesDialog(self.entry["id"])
            dialog.allow.setChecked(True)
            dialog.mode.setCurrentIndex(dialog.mode.findData("lan"))
            dialog.apply_button.click()
            self._pump(dialog)
            self.assertEqual(mc.load_config().games, [self.entry["id"]])
            self.assertEqual(ensure.call_count, 1, dialog.status.text())
            self.assertFalse(dialog.firewall_box.isHidden())
            self.assertIn("netsh", dialog.firewall_box.toPlainText())

    def test_vpn_without_adapter_still_saves_and_starts(self):
        from unittest.mock import patch
        import hosting
        import qt_phones
        import mobile.config as mc
        from mobile import control, runner
        with patch.object(hosting, "list_adapters", return_value=[]),                 patch.object(hosting, "run_firewall") as fw,                 patch.object(mc, "set_start_with_windows"), patch.object(mc, "start_with_windows", return_value=False),                 patch.object(runner, "start_mobile_service", return_value="running") as ensure,                 patch.object(control, "reload", return_value=True):
            dialog = qt_phones.PhonesDialog(self.entry["id"])
            dialog.allow.setChecked(True)
            dialog.apply_button.click()
            self._pump(dialog)
            self.assertEqual(mc.load_config().games, [self.entry["id"]])
            fw.assert_not_called()
            ensure.assert_called_once()
            self.assertIn("adapter", dialog.status.text())

    def test_apply_waits_for_a_new_service_and_skips_an_unchanged_firewall(self):
        """A just-spawned service isn't listening yet: APPLY polls it instead of saying
        "press APPLY again"; a second APPLY with the same reach doesn't re-run the firewall
        (no second administrator prompt)."""
        from unittest.mock import patch
        import hosting
        import qt_phones
        import mobile.config as mc
        from mobile import control, runner
        adapters = [hosting.Adapter("Tailscale", "100.101.102.103", 32)]
        with patch.object(hosting, "list_adapters", return_value=adapters), \
                patch.object(hosting, "run_firewall", return_value=True) as fw, \
                patch.object(mc, "firewall_rule_present", return_value=True), \
                patch.object(mc, "set_start_with_windows"), patch.object(mc, "start_with_windows", return_value=False), \
                patch.object(runner, "start_mobile_service", return_value="started") as start, \
                patch.object(control, "reload", side_effect=[False, True, True]) as reload, \
                patch.object(qt_phones, "SERVICE_POLL_S", 0.01):
            dialog = qt_phones.PhonesDialog(self.entry["id"])
            dialog.allow.setChecked(True)
            dialog.apply_button.click()
            self._pump(dialog)
            self.assertEqual(reload.call_count, 2)
            self.assertNotIn("APPLY again", dialog.status.text())
            self.assertIn("running", dialog.status.text())
            fw.assert_called_once()
            self.assertTrue((mc.mobile_folder() / "service.crt").is_file())     # (made before the spawn)
            self.assertTrue((mc.mobile_folder() / "admin.token").is_file())
            start.return_value = "running"
            dialog.apply_button.click()
            self._pump(dialog)
            fw.assert_called_once()                                             # (same reach: no UAC)
            self.assertEqual(reload.call_count, 3)
            dialog.mode.setCurrentIndex(dialog.mode.findData("lan"))
            reload.side_effect = None
            reload.return_value = True
            dialog.apply_button.click()
            self._pump(dialog)
            self.assertEqual(fw.call_count, 2)                                  # (reach changed)

    def test_apply_reports_a_service_that_never_answers(self):
        from unittest.mock import patch
        import hosting
        import qt_phones
        import mobile.config as mc
        from mobile import control, runner
        with patch.object(hosting, "list_adapters", return_value=[]), \
                patch.object(hosting, "run_firewall", return_value=False) as fw, \
                patch.object(mc, "set_start_with_windows"), patch.object(mc, "start_with_windows", return_value=False), \
                patch.object(runner, "start_mobile_service", return_value="started"), \
                patch.object(control, "reload", return_value=False), \
                patch.object(qt_phones, "SERVICE_WAIT_S", 0.1), patch.object(qt_phones, "SERVICE_POLL_S", 0.01):
            dialog = qt_phones.PhonesDialog(self.entry["id"])
            dialog.allow.setChecked(True)
            dialog.mode.setCurrentIndex(dialog.mode.findData("lan"))
            dialog.apply_button.click()
            self._pump(dialog)
            self.assertIn("did not answer", dialog.status.text())
            dialog.apply_button.click()                 # (the refused firewall is tried again)
            self._pump(dialog)
            self.assertEqual(fw.call_count, 2)

    def test_user_names_read_once_per_dialog(self):
        from unittest.mock import patch
        import hosting
        import qt_phones
        import mobile.config as mc
        from mobile import sessions
        store = sessions.default_store()
        store.create(self.entry["id"], 1, "Pixel")
        store.create(self.entry["id"], 1, "Tablet")
        with patch.object(hosting, "list_adapters", return_value=[]), patch.object(mc, "start_with_windows", return_value=False):
            dialog = qt_phones.PhonesDialog(self.entry["id"])
            self.assertEqual(dialog.sessions.item(0, 0).text(), "Ana")
            dialog.revoke_row(0)
            self.assertEqual(self.user_names.call_count, 1)

    def test_sessions_hide_idle_and_revoke(self):
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch
        import hosting
        import qt_phones
        import mobile.config as mc
        from mobile import sessions
        store = sessions.default_store()
        store.create(self.entry["id"], 1, "Pixel")
        store.create(self.entry["id"], 2, "Old phone")
        old = (datetime.now(timezone.utc) - timedelta(days=sessions.IDLE_DAYS + 5)).isoformat()
        import sqlite3
        with sqlite3.connect(store.path) as con:
            con.execute("UPDATE sessions SET last_seen=? WHERE device='Old phone'", (old,))
        with patch.object(hosting, "list_adapters", return_value=[]), patch.object(mc, "start_with_windows", return_value=False):
            dialog = qt_phones.PhonesDialog(self.entry["id"])
            self.assertEqual(dialog.sessions.rowCount(), 1)
            self.assertEqual(dialog.sessions.item(0, 1).text(), "Pixel")
            dialog.revoke_row(0)
            self.assertEqual(dialog.sessions.rowCount(), 0)
            self.assertEqual([s["device"] for s in store.list(self.entry["id"])], ["Old phone"])


if __name__ == "__main__":
    unittest.main()

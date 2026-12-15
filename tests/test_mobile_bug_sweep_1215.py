"""11.0.20 phones stage 7c, task 2: the routes of the bug sweep (gm/discord, me/discord, attack-form, NPC attack and
ficha die shapes, chat client_id, audit cap) and the live `campaign` event.

No real webhook URL is ever used (a sandboxed config file). On PostgreSQL: ``python tests/pg_bug_sweep_1215.py``."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import asyncio
import json
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

import discord_webhooks  # noqa: E402
import targeting  # noqa: E402
from mobile import API_LEVEL, MIN_API  # noqa: E402
from mobile import live  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from test_mobile_gm_battle_1214 import ADMIN_ONLY, ANA, GmBattleMixin  # noqa: E402

API = {"X-LSH-API": str(API_LEVEL)}
P = "/api/g/g1"
URL = "https://discord.com/api/webhooks/123/SECRET-TOKEN-A"
URL2 = "https://discord.com/api/webhooks/456/SECRET-TOKEN-B"
SHAPE = {"tipo": "LINHA", "origem": "PIN", "mira": "DIRECAO", "alcance": 7, "alcance_min": 0, "trajetoria": "RETA",
         "colisao": "PARA", "perfura": 0, "aoe": "TRAJETO", "raio": 1, "largura": 2, "efeito": "", "duracao": 0}


class BugSweepMixin:
    # (the GM battle fixture without its tests)
    make_db = GmBattleMixin.make_db
    asyncSetUp = GmBattleMixin.asyncSetUp
    asyncTearDown = GmBattleMixin.asyncTearDown
    call = GmBattleMixin.call
    gm_call = GmBattleMixin.gm_call
    pin = GmBattleMixin.pin

    def setUp(self):
        GmBattleMixin.setUp(self)
        path = Path(self.folder.name) / "discord_webhook.json"
        self._patches = [mock.patch.object(discord_webhooks, "_config_path", lambda: path),
                         mock.patch.object(discord_webhooks, "_database", lambda: ("gm@game", False)),
                         mock.patch.dict("os.environ", {"LSH_DISCORD_WEBHOOK_URL": "", "LSH_DISCORD_DEV_WEBHOOK_URL": "",
                                                        "LSH_DISCORD_BATTLE_WEBHOOK_URL": ""})]
        for found in self._patches:
            found.start()

    def tearDown(self):
        for found in self._patches:
            found.stop()
        GmBattleMixin.tearDown(self)

    # ------------------------------------------------------------ access
    def test_api_level_eleven(self):
        self.assertEqual((API_LEVEL, MIN_API), (11, 1))

    async def test_hello_says_api_11(self):
        resp = await self.client.get("/api/hello", headers=API)
        self.assertEqual((await resp.json())["api"], 11)

    async def test_every_new_route_needs_a_session(self):
        for method, path in (("GET", "gm/discord"), ("PUT", "gm/discord"), ("GET", "me/discord"),
                             ("POST", "me/discord/code"), ("DELETE", "me/discord"), ("GET", "attack-form")):
            resp = await self.client.request(method, f"{P}/{path}", headers=API,
                                             json={} if method in ("POST", "PUT") else None)
            self.assertEqual(resp.status, 401, f"{method} {path}")

    # ------------------------------------------------------------ gm/discord
    async def test_non_admins_are_refused_before_the_body_is_read_and_nothing_is_saved(self):
        for who in ("ana", "mgr", "out"):
            found = await self.call(who, "PUT", "gm/discord", 403, base=P, data=b"{not json")
            self.assertEqual(found["message"], ADMIN_ONLY)
            found = await self.call(who, "PUT", "gm/discord", 403, base=P, json={"missions": URL, "test": True})
            self.assertNotIn("SECRET", json.dumps(found))
            await self.call(who, "GET", "gm/discord", 403, base=P)
        self.assertEqual(discord_webhooks.get_webhook_url("missions"), "")

    async def test_the_phone_sees_set_or_not_set_never_a_url(self):
        found = await self.call("gm", "GET", "gm/discord", base=P)
        self.assertEqual(found, {"missions": False, "developer": False, "battle": False, "captures": True})
        with self.assertLogs(level="DEBUG") as logs, mock.patch.object(discord_webhooks, "test_webhook",
                                                                       return_value=True) as test:
            logging.getLogger("probe").debug("start")
            saved = await self.call("gm", "PUT", "gm/discord", base=P, json={
                "missions": URL, "battle": URL2, "captures": False, "test": True})
        self.assertEqual(sorted(saved["sent"]), ["battle", "mission"])
        self.assertEqual(test.call_count, 2)
        self.assertEqual(saved["status"], {"missions": True, "developer": False, "battle": True, "captures": False})
        self.assertNotIn("SECRET", json.dumps(saved) + "\n".join(logs.output))
        self.assertEqual(discord_webhooks.get_webhook_url("missions"), URL)
        cleared = await self.call("gm", "PUT", "gm/discord", base=P, json={"missions": ""})
        self.assertEqual((cleared["sent"], cleared["status"]["missions"], cleared["status"]["battle"]),
                         ([], False, True))

    async def test_each_game_keeps_its_own_webhooks(self):
        # the PC has "gm@game" open (setUp); this game is another one
        self.games["g1"].webhooks = ("gm@other", False)
        await self.call("gm", "PUT", "gm/discord", base=P, json={"missions": URL, "captures": False})
        found = await self.call("gm", "GET", "gm/discord", base=P)
        self.assertEqual(found, {"missions": True, "developer": False, "battle": False, "captures": False})
        self.assertEqual(discord_webhooks.get_webhook_url("missions", "gm@other"), URL)
        self.assertEqual(discord_webhooks.get_webhook_url("missions"), "")        # (the PC's open game: untouched)
        self.games["g1"].webhooks = ("gm@third", False)
        self.assertEqual(await self.call("gm", "GET", "gm/discord", base=P),
                         {"missions": False, "developer": False, "battle": False, "captures": True})
        discord_webhooks.save_webhooks({"battle": URL2}, False, "gm@third")
        self.assertEqual(discord_webhooks.get_webhook_url("battle", "gm@third"), URL2)
        self.assertEqual(discord_webhooks.get_webhook_url("battle", "gm@other"), "")

    def test_posts_use_the_games_key(self):
        from mobile import gm_map
        ops = SimpleNamespace(webhook_key=("gm@other", False))
        sender = gm_map.keyed(ops, None, discord_webhooks.send_capture)
        self.assertEqual(sender.keywords, {"key": ("gm@other", False)})
        self.assertIsNone(gm_map.keyed(SimpleNamespace(), None, discord_webhooks.send_capture))
        marker = object()
        self.assertIs(gm_map.keyed(ops, marker, discord_webhooks.send_capture), marker)

    async def test_a_bad_url_is_the_logics_text_and_saves_nothing(self):
        await self.call("gm", "PUT", "gm/discord", base=P, json={"missions": URL})
        bad = await self.call("gm", "PUT", "gm/discord", 400, base=P, json={
            "missions": URL2, "developer": "http://evil.example/SECRET-TOKEN-C"})
        self.assertIn("Enter a Discord webhook URL", bad["message"])
        self.assertNotIn("SECRET", json.dumps(bad))
        self.assertEqual(discord_webhooks.get_webhook_url("missions"), URL)
        for payload in ({"missions": 5}, {"captures": "yes"}, {"test": 1}, {"other": "x"}):
            found = await self.call("gm", "PUT", "gm/discord", 400, base=P, json=payload)
            self.assertNotIn("SECRET", json.dumps(found))

    # ------------------------------------------------------------ me/discord
    async def test_link_discord_is_own_account_only(self):
        self.assertEqual(await self.call("ana", "GET", "me/discord", base=P), {"linked": True})
        self.assertEqual(await self.call("out", "GET", "me/discord", base=P), {"linked": False})
        first = await self.call("out", "POST", "me/discord/code", base=P)
        self.assertEqual(first["minutes"], 10)
        second = await self.call("out", "POST", "me/discord/code", base=P)
        self.assertNotEqual(first["code"], second["code"])
        sheets = self.sheets_service()
        with self.assertRaises(ValueError):                    # (a second code makes the first fail, as on the PC)
            sheets.redeem_link_code(first["code"], "999000111222333444")
        self.assertEqual(await self.call("out", "GET", "me/discord", base=P), {"linked": False})
        sheets.redeem_link_code(second["code"], "999000111222333444")
        self.assertEqual(await self.call("out", "GET", "me/discord", base=P), {"linked": True})
        await self.call("out", "DELETE", "me/discord", 204, base=P)
        self.assertEqual(await self.call("out", "GET", "me/discord", base=P), {"linked": False})
        await self.call("ana", "DELETE", "me/discord", 204, base=P)
        with self.db.connect() as con:
            mine = con.execute("SELECT discord_id FROM users WHERE id=?", (self.ana,)).fetchone()
        self.assertFalse(mine["discord_id"])
        self.assertEqual(await self.call("out", "GET", "me/discord", base=P), {"linked": False})

    def sheets_service(self):
        from fichas import SheetService
        return SheetService(self.db)

    # ------------------------------------------------------------ attack form
    async def test_attack_form_for_any_session(self):
        for who in ("ana", "gm", "out"):
            found = await self.call(who, "GET", "attack-form", base=P)
            self.assertEqual(found, json.loads(json.dumps(targeting.attack_form(None))))
            self.assertEqual(len(found["fields"]), 14)

    # ------------------------------------------------------------ NPC attacks
    async def test_npc_attack_shape_saved_cleaned_and_kept(self):
        thug = self.pins["thug"]
        entry = {"name": "Raio", "acerto": "1d20", "dano": "1d6", "categoria": "poder", "ataque": {**SHAPE, "alcance": 9999}}
        saved = await self.gm_call("POST", f"pins/{thug}/attacks", json={"entry": entry})
        shape = saved["attacks"][-1]["ataque"]
        self.assertEqual(shape, json.loads(json.dumps(targeting.clean_ability({**SHAPE, "alcance": 9999}))))
        self.assertLess(shape["alcance"], 9999)                       # (clamped as the PC dialog does)
        index = len(saved["attacks"]) - 1
        await self.gm_call("PUT", f"pins/{thug}/attacks/{index}", json={
            "entry": {"name": "Raio", "acerto": "1d20", "dano": "2d6", "categoria": "poder"},
            "expected_name": "Raio"})                                  # (no ataque: the stored one stays)
        attack = self.pin("thug")["npc_attacks"][index]
        self.assertEqual((attack["dano"], attack["ataque"]), ("2d6", shape))
        await self.gm_call("PUT", f"pins/{thug}/attacks/{index}", json={
            "entry": {"name": "Raio", "acerto": "1d20", "dano": "2d6", "categoria": "poder", "ataque": None},
            "expected_name": "Raio"})                                  # (null clears it)
        self.assertNotIn("ataque", self.pin("thug")["npc_attacks"][index])
        await self.gm_call("POST", f"pins/{thug}/attacks", 400, json={"entry": {**entry, "ataque": "x"}})

    # ------------------------------------------------------------ ficha dice
    def test_the_sheet_answer_cleans_each_dies_attack_like_the_pc_editor(self):
        from mobile import sheets
        legacy = {"expr": "1d6", "alcance": 5, "forma": "CONE"}      # (the pre-ability format)
        sheet = {"data": {"dados": {"custom": {"A": {"expr": "1d6", "ataque": dict(legacy)},
                                               "B": {"expr": "1d6", "ataque": None},
                                               "C": {"expr": "1d6"},
                                               "D": {"expr": "1d6", "ataque": {**SHAPE, "alcance": 9999}}}}}}
        wanted = {"A": targeting.clean_ability(legacy), "D": targeting.clean_ability({**SHAPE, "alcance": 9999})}
        sheets.clean_dice_attacks(sheet)
        custom = sheet["data"]["dados"]["custom"]
        self.assertEqual(custom["A"]["ataque"], wanted["A"])
        self.assertEqual(custom["D"]["ataque"], wanted["D"])
        self.assertLess(custom["D"]["ataque"]["alcance"], 9999)
        self.assertIsNone(custom["B"]["ataque"])
        self.assertNotIn("ataque", custom["C"])
        sheets.clean_dice_attacks({})                                 # (nothing to clean: no crash)

    async def test_ficha_die_shape_saved_and_kept_when_omitted(self):
        sid = self.sheet_id
        dice = {"Raio": {"expr": "1d20", "modo": "quantitativo", "ataque": {**SHAPE, "alcance": 9999}}}
        await self.gm_call("POST", f"sheets/{sid}/update", base=P, json={"custom_dice": dice})
        stored = self.sheets_service().get_sheet(sid, self.gm)["data"]["dados"]["custom"]["Raio"]["ataque"]
        self.assertEqual(stored, json.loads(json.dumps(targeting.clean_ability({**SHAPE, "alcance": 9999}))))
        await self.gm_call("POST", f"sheets/{sid}/update", base=P, json={
            "custom_dice": {"Raio": {"expr": "2d20", "modo": "quantitativo"}}})
        die = self.sheets_service().get_sheet(sid, self.gm)["data"]["dados"]["custom"]["Raio"]
        self.assertEqual((die["expr"], die["ataque"]), ("2d20", stored))
        await self.gm_call("POST", f"sheets/{sid}/update", base=P, json={
            "custom_dice": {"Raio": {"expr": "2d20", "modo": "quantitativo", "ataque": None}}})
        die = self.sheets_service().get_sheet(sid, self.gm)["data"]["dados"]["custom"]["Raio"]
        self.assertNotIn("ataque", die)

    # ------------------------------------------------------------ chat client_id
    async def open_chat(self):
        return (await self.call("ana", "POST", "chat/dm", base=P, json={"user_id": self.out}))["id"]

    def count_messages(self):
        with self.db.connect() as con:
            return int(con.execute("SELECT COUNT(*) FROM user_messages").fetchone()[0])

    async def test_a_retried_send_stores_one_message_and_notifies_once(self):
        cid = await self.open_chat()
        path = f"chat/c/{cid}/messages"
        notes = lambda: len(self.ops_notes())  # noqa: E731
        first = await self.call("ana", "POST", path, base=P, json={"text": "oi", "client_id": "k1"})
        again = await self.call("ana", "POST", path, base=P, json={"text": "oi", "client_id": "k1"})
        self.assertEqual(first, again)
        self.assertEqual(self.count_messages(), 1)
        self.assertEqual(notes(), 1)
        other = await self.call("ana", "POST", path, base=P, json={"text": "oi", "client_id": "k2"})
        self.assertNotEqual(other["id"], first["id"])
        await self.call("out", "POST", path, base=P, json={"text": "oi", "client_id": "k1"})   # (another sender)
        self.assertEqual(self.count_messages(), 3)
        await self.call("ana", "POST", path, base=P, json={"text": "no key"})
        await self.call("ana", "POST", path, base=P, json={"text": "no key"})
        self.assertEqual(self.count_messages(), 5)                     # (old phones: as before)

    def ops_notes(self):
        with self.db.connect() as con:
            return con.execute("SELECT id FROM user_notifications WHERE user_id=?", (self.out,)).fetchall()

    def ops_service(self):
        from operations import OperationService
        return OperationService(self.db)

    async def test_concurrent_identical_retries_store_once(self):
        cid = await self.open_chat()
        path = f"chat/c/{cid}/messages"
        found = await asyncio.gather(*[self.call("ana", "POST", path, base=P, json={"text": "oi", "client_id": "same"})
                                       for _ in range(4)])
        self.assertEqual(len({item["id"] for item in found}), 1)
        self.assertEqual(self.count_messages(), 1)

    async def test_bad_client_ids_are_refused_and_a_failed_send_can_be_retried(self):
        cid = await self.open_chat()
        path = f"chat/c/{cid}/messages"
        for bad in ("", "x" * 65, 5, ["a"], True):
            found = await self.call("ana", "POST", path, 400, base=P, json={"text": "oi", "client_id": bad})
            self.assertIn("client_id", found["message"])
        await self.call("ana", "POST", path, 400, base=P, json={"text": "   ", "client_id": "k9"})
        ok = await self.call("ana", "POST", path, base=P, json={"text": "oi", "client_id": "k9"})
        self.assertGreater(ok["id"], 0)
        self.assertEqual(self.count_messages(), 1)
        await self.call("ana", "POST", path, base=P, json={"text": "y", "client_id": "x" * 64})

    async def test_duplicates_are_pruned_after_ten_minutes(self):
        cid = await self.open_chat()
        path = f"chat/c/{cid}/messages"
        clock = [1000.0]
        with mock.patch("mobile.chat.time", SimpleNamespace(monotonic=lambda: clock[0])):
            first = await self.call("ana", "POST", path, base=P, json={"text": "oi", "client_id": "k1"})
            clock[0] += 599
            same = await self.call("ana", "POST", path, base=P, json={"text": "oi", "client_id": "k1"})
            clock[0] += 700
            later = await self.call("ana", "POST", path, base=P, json={"text": "oi", "client_id": "k1"})
        self.assertEqual(first, same)
        self.assertNotEqual(first["id"], later["id"])

    # ------------------------------------------------------------ audit
    async def test_audit_limit_is_capped_at_100(self):
        with self.db.connect() as con:
            for i in range(120):
                con.execute("INSERT INTO audit_log(actor_id, action, object_type, object_id, details, created_at) "
                            "VALUES(?,?,?,?,?,?)", (self.gm, "TEST", "x", i, "d", "2026-01-01T00:00:00"))
        found = await self.call("gm", "GET", "audit?limit=500", base=P)
        self.assertGreater(len(found["rows"]), 50)
        self.assertLessEqual(len(found["rows"]), 100)

    # ------------------------------------------------------------ live
    def watcher(self):
        found = live.GameWatcher("g1", self.db, EventBus())
        found.prime()
        return found

    def test_campaign_changes_reach_gm_sockets_only(self):
        from operations import OperationService
        ops = OperationService(self.db)
        watcher = self.watcher()
        campaign = lambda: [e for e in watcher.poll_once() if e[0] == "campaign"]  # noqa: E731
        self.assertEqual(campaign(), [])
        ops.save_settings({"conquer_cost": 3}, self.gm)
        found = campaign()
        self.assertEqual([(e[1], e[2], e[3]) for e in found], [({}, [self.gm], None)])
        self.assertEqual(campaign(), [])                                  # (once)
        ops.save_bank_mission(self.gm, None, title="Job", description="d", danger="LOW", relocation_risk="LOW")
        self.assertEqual(len(campaign()), 1)
        ops.save_enemy("Thug", "ARMED", "", "", self.gm)
        self.assertEqual(len(campaign()), 1)
        ops.set_npc_points("Zed", 4, self.gm)
        self.assertEqual(len(campaign()), 1)
        ops.set_npc_points("Zed", 4, self.gm)
        self.assertEqual(campaign(), [])
        for event in watcher.poll_once():
            if event[0] == "campaign":
                self.assertNotIn(self.ana, event[2] or [])

    def test_a_late_lower_message_id_is_still_announced_once(self):
        ops = self.ops_service()
        cid = ops.dm_conversation(self.ana, self.out)
        watcher = self.watcher()
        first = ops.send_message(cid, self.ana, "one")
        second = ops.send_message(cid, self.ana, "two")
        with self.db.connect() as con:             # (a commit that lands late: the lower id appears after the higher one)
            con.execute("UPDATE user_messages SET id=? WHERE id=?", (second + 100, second))
            con.execute("UPDATE user_messages SET id=? WHERE id=?", (second + 50, first))
        seen = [e[1]["message_id"] for e in watcher.poll_once() if e[0] == "message"]
        self.assertEqual(seen, [second + 100])
        again = [e for e in watcher.poll_once() if e[0] == "message"]
        self.assertEqual(again, [])

    def test_a_late_lower_notification_id_is_still_announced_once(self):
        watcher = self.watcher()
        with self.db.connect() as con:
            for nid in (900, 850):
                con.execute("INSERT INTO user_notifications(id,user_id,title,body,category,created_at) "
                            "VALUES(?,?,?,?,?,?)", (nid, self.ana, f"t{nid}", "b", "SYSTEM", "2026-12-15T10:00:00"))
        # (the higher id is visible first; the lower one commits late)
        with self.db.connect() as con:
            con.execute("UPDATE user_notifications SET id=id+1000 WHERE id=850")
            late = con.execute("SELECT id FROM user_notifications WHERE id=1850").fetchone()
        self.assertIsNotNone(late)

        def titles():
            return [e[1].get("title") or e[1] for e in watcher.poll_once() if e[0] == "notification"]
        first = titles()
        self.assertEqual(len(first), 2)
        self.assertEqual(titles(), [])
        with self.db.connect() as con:             # a lower id than the newest, committed after it
            con.execute("INSERT INTO user_notifications(id,user_id,title,body,category,created_at) "
                        "VALUES(?,?,?,?,?,?)", (1700, self.ana, "late", "b", "SYSTEM", "2026-12-15T10:00:01"))
        self.assertEqual(len(titles()), 1)
        self.assertEqual(titles(), [])

    def test_battle_request_notification_opens_the_requests_tab(self):
        from test_mobile_gm_battle_1214 import insert_request
        watcher = self.watcher()
        insert_request(self.db, self.sid, self.pins["ana"], self.pins["thug"], self.ana)
        events = [e for e in watcher.poll_once() if e[0] == "battle_request"]
        self.assertEqual(events[0][3]["open"], f"lsh://gm/battle/{self.sid}?tab=requests")


class SqliteBugSweepTests(BugSweepMixin, unittest.IsolatedAsyncioTestCase):
    pass


if __name__ == "__main__":
    unittest.main()

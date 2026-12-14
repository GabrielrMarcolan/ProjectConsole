"""12.x phones stage 2: the per-game watcher that turns database changes into live chat events."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import asyncio
import socket
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from database import LSHDatabase  # noqa: E402
from mobile import live, server  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from operations import REACTIONS, OperationService  # noqa: E402

G = "g1"


def _make_users(db):
    users = []
    for index, (name, display) in enumerate((("ana", "Ana"), ("bia", "Bia"), ("caio", "Caio"))):
        users.append(db.create_user(name, display, f"secure-password-{index}{index}{index}",
                                    rank="AGENTE", role="AGENT", clearance=2))
    return users


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "x.sqlite3")
        self.ana, self.bia, self.caio = _make_users(self.db)
        self.ops = OperationService(self.db)
        self.bus = EventBus()
        self.watcher = live.GameWatcher(G, self.db, self.bus)

    def tearDown(self):
        self.folder.cleanup()

    def _pass(self, kind=None):
        """One database pass, published like run() does; the (type, data, users, notify) list."""
        events = self.watcher.poll_once()
        live.publish_all(self.bus, G, events)
        return [e for e in events if kind is None or e[0] == kind]

    def _last_notification_id(self):
        with self.db.connect() as con:
            return int(con.execute("SELECT MAX(id) FROM user_notifications").fetchone()[0])

    def test_prime_skips_history(self):
        cid = self.ops.dm_conversation(self.ana, self.bia)
        mid = self.ops.send_message(cid, self.ana, "old")
        self.ops.toggle_reaction(mid, self.bia, REACTIONS[0])
        self.ops.set_typing(cid, self.bia)
        self.ops.create_group_chat("Team", self.ana, [self.bia, self.caio])
        self.ops.create_notification(self.caio, "Old", "x", "RESEARCH")
        self.watcher.prime()
        self.assertEqual(self._pass(), [])
        self.assertEqual(self.bus.latest(G), 0)

    def test_message_event_and_notification(self):
        cid = self.ops.dm_conversation(self.ana, self.bia)
        self.watcher.prime()
        mid = self.ops.send_message(cid, self.ana, "oi")
        messages = self._pass("message")
        self.assertEqual(len(messages), 1)
        _type, data, users, notify = messages[0]
        self.assertEqual(data, {"conversation_id": cid, "message_id": mid, "sender_id": self.ana})
        self.assertEqual(sorted(users), sorted([self.ana, self.bia]))
        self.assertIsNone(notify)
        # (the bus copy: bia gets the notification, ana does not)
        bia_types = [e["type"] for e in self.bus.since(G, 0, self.bia)]
        ana_types = [e["type"] for e in self.bus.since(G, 0, self.ana)]
        self.assertEqual(sorted(bia_types), ["message", "notification"])
        self.assertEqual(ana_types, ["message"])
        note = next(e for e in self.bus.since(G, 0, self.bia) if e["type"] == "notification")
        self.assertEqual(note["notify"], {"title": "Ana", "body": "oi", "tag": f"chat:{cid}",
                                          "open": f"lsh://chat/{cid}"})
        self.assertEqual(note["data"]["conversation_id"], cid)
        self.assertEqual(note["data"]["category"], "MESSAGE")
        self.assertEqual(note["data"]["actor_id"], self.ana)
        self.assertEqual(note["data"]["id"], self._last_notification_id())
        self.assertEqual(self._pass(), [])

    def test_one_message_event_per_conversation(self):
        cid = self.ops.dm_conversation(self.ana, self.bia)
        self.watcher.prime()
        self.ops.send_message(cid, self.ana, "one")
        last = self.ops.send_message(cid, self.bia, "two")
        events = self._pass()
        messages = [e for e in events if e[0] == "message"]
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0][1], {"conversation_id": cid, "message_id": last, "sender_id": self.bia})
        notes = {e[2][0]: e for e in events if e[0] == "notification"}
        self.assertEqual(set(notes), {self.ana, self.bia})
        self.assertEqual(notes[self.ana][3]["title"], "Bia")
        self.assertEqual(notes[self.ana][3]["tag"], f"chat:{cid}")
        self.assertEqual(notes[self.bia][3]["title"], "Ana")

    def test_message_notification_lookup(self):
        """A MESSAGE row seen after its message (or with no message) still finds its chat."""
        cid = self.ops.dm_conversation(self.ana, self.bia)
        self.watcher.prime()
        self.ops.send_message(cid, self.ana, "first")
        self._pass()
        with self.db.connect() as con:
            for actor in (self.ana, self.caio):
                con.execute("INSERT INTO user_notifications(user_id,title,body,category,created_at,actor_id) "
                            "VALUES(?,?,?,?,?,?)", (self.bia, "Message from someone", "later", "MESSAGE",
                                                    "2026-12-04T00:00:00", actor))
        notes = self._pass("notification")
        self.assertEqual(len(notes), 2)
        self.assertEqual(notes[0][3], {"title": "Ana", "body": "later", "tag": f"chat:{cid}",
                                       "open": f"lsh://chat/{cid}"})
        self.assertEqual(notes[1][1]["conversation_id"], None)
        self.assertEqual(notes[1][3], {"title": "Caio", "body": "later", "tag": "chat", "open": "lsh://chat"})
        self.assertEqual(notes[1][2], [self.bia])

    def test_other_notifications(self):
        self.watcher.prime()
        self.ops.create_notification(self.bia, "Research complete", "x", "RESEARCH")
        nid = self._last_notification_id()
        notes = self._pass("notification")
        self.assertEqual(len(notes), 1)
        _type, data, users, notify = notes[0]
        self.assertEqual(users, [self.bia])
        self.assertEqual(notify, {"title": "Research complete", "body": "x", "tag": f"note:{nid}",
                                  "open": "lsh://notifications"})
        self.assertEqual(data, {"id": nid, "category": "RESEARCH", "title": "Research complete", "body": "x",
                                "actor_id": None, "conversation_id": None})

    def test_chats_typing_reactions(self):
        self.watcher.prime()
        gid = self.ops.create_group_chat("Team", self.ana, [self.bia, self.caio])
        chats = self._pass("chats")
        self.assertTrue(chats)
        self.assertTrue(all(e[1] == {} and e[3] is None for e in chats))
        self.assertEqual({u for e in chats for u in e[2]}, {self.ana, self.bia, self.caio})

        members = sorted([self.ana, self.bia, self.caio])
        self.ops.set_typing(gid, self.ana)
        typing = self._pass("typing")
        self.assertEqual(len(typing), 1)
        self.assertEqual(typing[0][1], {"conversation_id": gid, "names": ["Ana"]})
        self.assertEqual(sorted(typing[0][2]), members)
        self.assertEqual(self._pass(), [])
        self.ops.set_typing(gid, self.caio)
        self.assertEqual(self._pass("typing")[0][1]["names"], ["Ana", "Caio"])
        self.ops.set_typing(gid, self.ana, False)
        self.ops.set_typing(gid, self.caio, False)
        typing = self._pass("typing")
        self.assertEqual(typing[0][1], {"conversation_id": gid, "names": []})

        # (a stale typing row ages out without any write)
        self.ops.set_typing(gid, self.bia)
        self.assertEqual(self._pass("typing")[0][1]["names"], ["Bia"])
        old = (datetime.now(timezone.utc) - timedelta(seconds=live.TYPING_WINDOW_S + 5)).isoformat(timespec="seconds")
        with self.db.connect() as con:
            con.execute("UPDATE typing_presence SET updated_at=?", (old,))
        self.assertEqual(self._pass("typing")[0][1]["names"], [])

        mid = self.ops.send_message(gid, self.ana, "hi")
        self._pass()
        self.ops.toggle_reaction(mid, self.bia, REACTIONS[0])
        reactions = self._pass("reactions")
        self.assertEqual(len(reactions), 1)
        self.assertEqual(reactions[0][1], {"conversation_id": gid})
        self.assertEqual(sorted(reactions[0][2]), members)
        self.assertEqual(self._pass(), [])
        self.ops.toggle_reaction(mid, self.bia, REACTIONS[0])      # (taken back: the last one)
        self.assertEqual(len(self._pass("reactions")), 1)

        self.ops.leave_conversation(gid, self.caio)                # (caio's only chat)
        chats = self._pass("chats")
        self.assertEqual({u for e in chats for u in e[2]}, {self.caio})


class SheetEventTests(unittest.TestCase):
    def setUp(self):
        from fichas import SheetService
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "x.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-000", rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = self.db.create_user("ana", "Ana", "secure-password-111", rank="AGENTE", role="AGENT", clearance=2)
        self.logic = SheetService(self.db)
        self.logic.set_discord_id(self.ana, "111", self.gm)
        self.sheet = self.logic.create_sheet("Ana1", 2, 1, 1, 1, self.gm, owner_discord_id="111")
        self.player = SheetService(self.db, player_requests=True)
        self.bus = EventBus()
        self.watcher = live.GameWatcher(G, self.db, self.bus)

    def tearDown(self):
        self.folder.cleanup()

    def _pass(self, kind=None):
        events = self.watcher.poll_once()
        live.publish_all(self.bus, G, events)
        return [e for e in events if kind is None or e[0] == kind]

    def _request(self):
        return self.player.update_sheet(self.sheet, self.ana, attributes={"vigor": 3})["request_id"]

    def test_prime_skips_history_and_quiet_pass(self):
        self._request()
        self.watcher.prime()
        self.assertEqual(self._pass(), [])
        self.assertEqual(self._pass(), [])

    def test_sheet_update_emits_sheets_once(self):
        self.watcher.prime()
        self.logic.update_sheet(self.sheet, self.gm, attributes={"vigor": 4})
        self.assertEqual(self._pass("sheets"), [("sheets", {}, None, None)])
        self.assertEqual(self._pass(), [])

    def test_request_and_decision(self):
        self.watcher.prime()
        rid = self._request()
        events = self.watcher.poll_once()
        notes = [e for e in events if e[3]]
        self.assertEqual(len(notes), 1)                      # (the GM's one notification)
        self.assertEqual(notes[0][2], [self.gm])
        self.assertEqual(notes[0][3]["open"], "lsh://ficha")
        self.assertEqual([e for e in events if e[0] == "sheets"], [("sheets", {}, None, None)])  # (a request waits now)
        row = self.logic.sheet_requests(self.gm)["pending"][0]
        self.logic.decide_request(rid, True, self.gm)
        events = self._pass()
        self.assertEqual([e[0] for e in events if e[0] == "sheets"], ["sheets"])
        (kind, data, users, notify), = [e for e in events if e[0] == "sheet_request"]
        self.assertEqual(users, [self.ana])
        self.assertEqual(data, {"id": rid, "status": "ACCEPTED", "summary": row["summary"]})
        self.assertIsNone(notify)
        notes = [e for e in events if e[0] == "notification"]
        self.assertEqual(len(notes), 1)                      # (the one Android notification)
        self.assertEqual(notes[0][2], [self.ana])
        self.assertEqual(notes[0][3]["open"], "lsh://ficha")
        self.assertTrue(notes[0][3]["tag"].startswith("fichas:"))
        self.assertEqual(len([e for e in events if e[3]]), 1)
        self.assertEqual(self._pass(), [])

    def test_denied_and_cancelled(self):
        self.watcher.prime()
        first = self._request()
        self._pass()
        self.logic.decide_request(first, False, self.gm)
        (event,) = self._pass("sheet_request")
        self.assertEqual(event[1]["status"], "DENIED")
        second = self.player.update_sheet(self.sheet, self.ana, attributes={"vigor": 4})["request_id"]
        self._pass()
        self.player.cancel_request(second, self.ana)
        events = [e for e in self._pass() if e[0] != "notification"]
        self.assertEqual([e[0] for e in events], ["sheets"])               # (cancelled: nobody is told)

    def test_request_inserted_between_the_two_reads_is_not_lost(self):
        # A deterministic race needs a second writer between two SELECTs (SQLite locks that), so the
        # statement ORDER is proved on a recording connection, and the outcome with the state a
        # request landing between the reads leaves: waiting, but newer than the newest id read.
        self.watcher.prime()
        rid = self._request()
        seen = []

        class Recorder:
            def __init__(self, con):
                self.con = con

            def execute(self, sql, *a):
                seen.append("max" if "MAX(id)" in sql and "sheet_requests" in sql
                            else "pending" if "status='PENDING'" in sql else "other")
                return self.con.execute(sql, *a)

        with self.db.connect() as con:
            _, pending, newest = live.GameWatcher._sheet_tokens(Recorder(con))
        self.assertLess(seen.index("max"), seen.index("pending"))      # newest id is read first
        self.assertEqual((pending, newest), (frozenset({rid}), rid))
        # what a request inserted between those two reads looks like to the next pass:
        self.watcher._pending = pending
        self.watcher._last_request = rid - 1
        self.logic.decide_request(rid, False, self.gm)                 # decided before the next pass
        events = self._pass("sheet_request")
        self.assertEqual([e[1]["id"] for e in events], [rid])

    def test_request_decided_within_one_pass(self):
        self.watcher.prime()
        rid = self._request()
        self.logic.decide_request(rid, False, self.gm)
        events = self._pass("sheet_request")
        self.assertEqual([e[1]["id"] for e in events], [rid])


class ResourceEventTests(unittest.TestCase):
    def setUp(self):
        from fichas import SheetService
        from inventory import InventoryService
        from research import ResearchService
        self.folder = tempfile.TemporaryDirectory()
        self.db = db = LSHDatabase(Path(self.folder.name) / "x.sqlite3")
        self.gm = db.create_user("gm", "GM", "secure-password-000", rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = db.create_user("ana", "Ana", "secure-password-111", rank="AGENTE", role="AGENT",
                                  clearance=2, credit_grade="AGENTE")
        sheets = SheetService(db)
        sheets.set_discord_id(self.ana, "111", self.gm)
        self.sheet = sheets.create_sheet("Ana1", 2, 1, 1, 1, self.gm, owner_discord_id="111")
        sheets.set_principal(self.sheet, self.ana)
        self.ops, self.inv, self.research = OperationService(db), InventoryService(db), ResearchService(db)
        self.knife = self.inv.save_item_type(self.gm, "Faca", "ARMA", spec={"ataque": {"expr": "1d4"}})
        self.badge = self.ops.save_arsenal_item("Badge", "x", 1, "", True, 5, 0, 5, self.gm)
        self.ops.set_arsenal_grade_tier_limit("AGENTE", 1, None, self.gm)
        self.ops.adjust_economy(self.ana, "RESOURCES", 100, "Grant", self.gm)
        self.ops.adjust_economy(self.ana, "DATA", 500, "Grant", self.gm)
        self.row = self.inv.give_item(self.sheet, self.knife, 1, self.gm)
        self.watcher = live.GameWatcher(G, db, EventBus())
        self.watcher.prime()

    def tearDown(self):
        self.folder.cleanup()

    def _pass(self):
        return [e for e in self.watcher.poll_once() if e[0] == "resources"]

    def _once(self):
        self.assertEqual(self._pass(), [("resources", {}, None, None)])
        self.assertEqual(self._pass(), [])

    def test_prime_skips_history_and_quiet_pass(self):
        self.assertEqual(self._pass(), [])
        fresh = live.GameWatcher(G, self.db, EventBus())
        fresh.prime()
        self.assertEqual([e for e in fresh.poll_once() if e[0] == "resources"], [])

    def test_cart_add(self):
        self.ops.acquire_arsenal_item(self.ana, self.badge)
        self._once()

    def test_buy(self):
        self.ops.acquire_arsenal_item(self.ana, self.badge)
        self._once()
        self.ops.buy_cart(self.ana)
        self._once()

    def test_equip(self):
        self.inv.equip(self.row, self.ana, True)
        self._once()

    def test_research_start(self):
        node = next(n for n in self.research.research_state(self.ana)["nodes"] if n["status"] == "OPEN" and not n.get("reason"))
        self.research.start_research(self.ana, node["node_key"])
        self._once()

    def test_economy_adjustment(self):
        self.ops.adjust_economy(self.ana, "DATA", 7, "Bonus", self.gm)
        self._once()


    def test_standard_loadout_save(self):
        self.ops.acquire_arsenal_item(self.ana, self.badge)
        self._once()
        self.ops.save_standard_loadout(self.ana)
        self._once()

    def test_storage_store_and_take(self):
        self.inv.store_item(self.row, 1, self.ana)
        self._once()
        stored = self.inv.storage(self.ana)
        entry = (stored["mine"] if isinstance(stored, dict) and "mine" in stored else stored)[0]
        self.inv.take_from_storage(entry["id"], self.sheet, 1, self.ana)
        self._once()

    def test_gm_arsenal_edit(self):
        self.ops.save_arsenal_item("Bagde", "x", 1, "", True, 5, 0, 5, self.gm, item_id=self.badge)   # same length
        self._once()
        self.ops.save_arsenal_item("Bagde", "x", 1, "", True, 5, 0, 5, self.gm, item_id=self.badge,
                                   durability_ops=3)
        self._once()

    def test_research_choice_change_same_length(self):
        node = next(n for n in self.research.research_state(self.ana)["nodes"] if n["status"] == "OPEN" and not n.get("reason"))
        self.research.start_research(self.ana, node["node_key"])
        self._once()
        with self.db.connect() as con:
            con.execute("UPDATE user_research SET choice=? WHERE user_id=?", ("vigor", self.ana))
        self._once()
        with self.db.connect() as con:
            con.execute("UPDATE user_research SET choice=? WHERE user_id=?", ("mente", self.ana))
        self._once()

    def test_gm_credit_grade_change(self):
        # (only the users table changes: prices / locks / tier limits read the grade)
        with self.db.connect() as con:
            row = con.execute("SELECT display_name, rank, division, clearance FROM users WHERE id=?",
                              (self.ana,)).fetchone()
        self.db.update_user(self.ana, row["display_name"], row["rank"], "AGENTE ESPECIAL", row["division"],
                            row["clearance"], self.gm)
        self._once()

    def test_user_role_and_active_changes(self):
        with self.db.connect() as con:
            con.execute("UPDATE users SET role='ADMIN' WHERE id=?", (self.ana,))
        self._once()
        with self.db.connect() as con:
            con.execute("UPDATE users SET active=0 WHERE id=?", (self.ana,))
        self._once()

    def test_research_node_edit(self):
        node = next(n for n in self.research.research_state(self.ana)["nodes"])
        self.research.save_node(node["node_key"], node["name"], "Another perk", 3, self.gm)
        self._once()
        self.research.save_node(node["node_key"], node["name"], "Another perk", 4, self.gm)    # same length
        self._once()

    def test_tier_grade_requirement_edit(self):
        self.ops.set_arsenal_tier_grade_requirement(1, "AGENTE", self.gm)
        self._once()

    def test_catalog_item_edit(self):
        self.inv.save_item_type(self.gm, "Faca", "ARMA", spec={"ataque": {"expr": "1d6"}}, type_id=self.knife)
        self._once()

    def test_token_reads_postgres_style_rows(self):
        from database import _DatabaseRow
        real = self.db.connect

        class Con:
            def __init__(self, con):
                self.con = con

            def execute(self, sql, *a):
                cur = self.con.execute(sql, *a)

                class Cur:
                    def fetchone(_s):
                        r = cur.fetchone()
                        return None if r is None else _DatabaseRow(list(r.keys()), [r[i] for i in range(len(r.keys()))])

                    def fetchall(_s):
                        return [_DatabaseRow(list(r.keys()), [r[i] for i in range(len(r.keys()))]) for r in cur.fetchall()]
                return Cur()

        with real() as con:
            plain = live.GameWatcher._resources_token(con)
            wrapped = live.GameWatcher._resources_token(Con(con))
        self.assertEqual(plain, wrapped)
        self.assertGreater(len(set(map(str, wrapped))), 3)
        self.ops.adjust_economy(self.ana, "DATA", 1, "x", self.gm)
        with real() as con:
            self.assertNotEqual(live.GameWatcher._resources_token(Con(con)), wrapped)


class MapEventTests(unittest.TestCase):
    PNG = bytes.fromhex("89504e470d0a1a0a") + b"0" * 32
    SQUARE = [(0, 0), (0, 10), (10, 10), (10, 0)]

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = db = LSHDatabase(Path(self.folder.name) / "x.sqlite3")
        self.gm = db.create_user("gm", "GM", "secure-password-000", rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = db.create_user("ana", "Ana", "secure-password-111", rank="AGENTE", role="AGENT", clearance=2)
        self.bia = db.create_user("bia", "Bia", "secure-password-222", rank="AGENTE", role="AGENT", clearance=2)
        self.ops = OperationService(db)
        self.ops.require_mission = False   # (this instance only)
        self.plot = self.ops.create_plot("1", self.SQUARE, self.gm)
        self.watcher = live.GameWatcher(G, db, EventBus())
        self.watcher.prime()

    def tearDown(self):
        self.folder.cleanup()

    def _pass(self):
        return [e for e in self.watcher.poll_once() if e[0] == "map"]

    def _once(self):
        self.assertEqual(self._pass(), [("map", {}, None, None)])
        self.assertEqual(self._pass(), [])

    def test_prime_skips_history_and_quiet_pass(self):
        self.assertEqual(self._pass(), [])
        fresh = live.GameWatcher(G, self.db, EventBus())
        fresh.prime()
        self.assertEqual([e for e in fresh.poll_once() if e[0] == "map"], [])

    def test_plot_create_boundary_and_owner(self):
        self.ops.create_plot("2", [(20, 20), (20, 30), (30, 30), (30, 20)], self.gm)
        self._once()
        self.ops.update_plot_boundary(self.plot, [(0, 0), (0, 11), (11, 11), (11, 0)], self.gm)
        self._once()
        self.ops.set_owner(self.plot, "LSH", self.gm)
        self._once()

    def test_operation_join_request_and_territory_action(self):
        op = self.ops.start_operation("Op", [self.ana], self.gm)
        self._once()
        self.ops.request_to_join_operation(op, self.bia, "let me in")
        self._once()
        self.ops.adjust_operation_points(self.ana, 5, self.gm) if hasattr(self.ops, "adjust_operation_points") else None
        self._pass()
        self.ops.set_owner(self.plot, "LSH", self.gm)
        self._once()
        self.ops.perform_territory_action(self.plot, self.ana, "DEFEND")
        self.assertEqual(self._pass(), [("map", {}, None, None)])
        self.assertEqual(self._pass(), [])

    def test_squad_create_and_join_request(self):
        squad = self.ops.create_squad("Alpha", self.gm, [self.ana], self.ana)
        self._once()
        self.ops.request_squad_join(squad, self.bia, "please")
        self._once()

    def test_map_image(self):
        self.ops.set_map_image(self.gm, self.PNG)
        self._once()
        self.ops.set_map_image(self.gm, self.PNG)   # (same bytes, new token)
        self._once()


class BattleEventTests(unittest.TestCase):
    RAIVA = "566326788955832331"

    def setUp(self):
        from battle import BattleService
        from fichas import SheetService
        self._missions = mock.patch.object(OperationService, "require_mission", False)
        self._missions.start()
        self.folder = tempfile.TemporaryDirectory()
        self.db = db = LSHDatabase(Path(self.folder.name) / "x.sqlite3")
        self.gm = db.create_user("gm", "GM", "secure-password-000", rank="AGENTE", role="ADMIN", clearance=5)
        self.raiva = db.create_user("raiva", "Raiva", "secure-password-111", rank="AGENTE")
        self.other = db.create_user("other", "Other", "secure-password-222", rank="AGENTE")
        sheets = SheetService(db)
        sheets.set_discord_id(self.raiva, self.RAIVA, self.gm)
        sheets.import_fichas({"Raiva": {
            "dono": int(self.RAIVA), "principal": True, "atributos": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
            "vida": 60, "vida_atual": 60, "forca_vontade": 50, "forca_vontade_atual": 50}}, self.gm)
        sheet_id = sheets.list_sheets(self.gm)[0]["id"]
        OperationService(db).start_operation("Op", [self.raiva, self.other], self.gm)
        self.battle = battle = BattleService(db)
        sid = self.sid = battle.create_session("Docas", 12, 10, self.gm)
        self.pins = {
            "raiva": battle.add_pin(sid, "PLAYER", "Raiva", self.gm, sheet_id=sheet_id, x=2, y=5),
            "other": battle.add_pin(sid, "PLAYER", "Other", self.gm, user_id=self.other, x=1, y=1),
            "thug": battle.add_pin(sid, "ENEMY", "Thug", self.gm, preset_initiative=1, x=4, y=5)}
        battle.start_battle(sid, self.gm)
        battle.roll_initiative_for_discord(self.RAIVA)
        battle.roll_initiative(self.pins["other"], self.other)
        self.watcher = live.GameWatcher(G, db, EventBus())
        self.watcher.prime()

    def tearDown(self):
        self.folder.cleanup()
        self._missions.stop()

    def _pass(self):
        return [e for e in self.watcher.poll_once() if e[0].startswith("battle")]

    def _turn_pin(self):
        return self.battle.session_state(self.sid, self.gm)["session"]["turn_pin_id"]

    def _go_to(self, name):
        for _ in range(12):
            if self._turn_pin() == self.pins[name]:
                return
            self.battle.next_turn(self.sid, self.gm)
        self.fail("no turn")

    def test_prime_skips_history_and_quiet_pass(self):
        self.assertEqual(self._pass(), [])
        fresh = live.GameWatcher(G, self.db, EventBus())
        fresh.prime()
        self.assertEqual([e for e in fresh.poll_once() if e[0].startswith("battle")], [])

    def test_move_emits_battle_to_everyone(self):
        self._go_to("thug")
        self._pass()
        self.battle.move_pin(self.pins["thug"], 5, 5, self.gm)
        self.assertEqual(self._pass(), [("battle", {"session_id": self.sid}, None, None)])
        self.assertEqual(self._pass(), [])

    def test_next_turn_notifies_the_owner_once(self):
        self._go_to("thug")
        self._pass()
        for name, user in (("raiva", self.raiva), ("other", self.other)):
            self._go_to(name)
            events = self._pass()
            turns = [e for e in events if e[0] == "battle_turn"]
            self.assertEqual(len(turns), 1, events)
            self.assertEqual(turns[0][2], [user])
            self.assertEqual(turns[0][3], {"title": "BATALHA", "body": "Sua vez: " + name.capitalize(),
                                           "tag": f"battle:{self.sid}", "open": "lsh://batalha"})
            self.assertIn(("battle", {"session_id": self.sid}, None, None), events)
            self.assertEqual(self._pass(), [])
        self._go_to("thug")
        self.assertEqual([e[0] for e in self._pass()], ["battle"])     # (nobody owns the enemy)

    def test_reaction_request_notifies_the_defender_once(self):
        self._go_to("thug")
        self._pass()
        self.battle.npc_attack(self.pins["thug"], self.pins["raiva"], "Faca", "30", "4", self.gm)
        events = self._pass()
        reacts = [e for e in events if e[0] == "battle_react"]
        self.assertEqual(len(reacts), 1, events)
        self.assertEqual(reacts[0][2], [self.raiva])
        self.assertEqual(reacts[0][3], {"title": "BATALHA", "body": "Reaja: Thug → Raiva",
                                        "tag": f"battle:{self.sid}", "open": "lsh://batalha"})
        self.assertIn(("battle", {"session_id": self.sid}, None, None), events)
        self.assertEqual(self._pass(), [])
        self.assertEqual(len([n for n in events if n[3] is not None and n[0] != "battle_request"]), 1)

    def test_reaction_body_hides_a_hidden_attacker(self):
        self._go_to("thug")
        self._pass()
        self.battle.npc_attack(self.pins["thug"], self.pins["raiva"], "Faca", "30", "4", self.gm)
        with self.db.connect() as con:       # (the GM hides the attacker before the pass)
            con.execute("UPDATE battle_pins SET hidden=1 WHERE id=?", (self.pins["thug"],))
        reacts = [e for e in self._pass() if e[0] == "battle_react"]
        self.assertEqual(len(reacts), 1)
        self.assertEqual(reacts[0][3]["body"], "Reaja: ? → Raiva")

    def test_reaction_body_hides_an_attacker_in_the_fog(self):
        self._go_to("thug")
        self._pass()
        self.battle.npc_attack(self.pins["thug"], self.pins["raiva"], "Faca", "30", "4", self.gm)
        with self.db.connect() as con:       # (fog on, the attacker's tile not revealed)
            con.execute("UPDATE battle_sessions SET fog_json=? WHERE id=?",
                        ('{"on": true, "revealed": []}', self.sid))
        reacts = [e for e in self._pass() if e[0] == "battle_react"]
        self.assertEqual(len(reacts), 1)
        self.assertEqual(reacts[0][3]["body"], "Reaja: ? → Raiva")

    def test_battle_started_notification_opens_the_battle_once(self):
        self.watcher.poll_once()
        with self.db.connect() as con:
            con.execute("INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                        (self.raiva, "BATTLE STARTED: Docas", "The GM started a battle.", "BATTLE", "2026-01-01T00:00:00"))
        notes = [e for e in self.watcher.poll_once() if e[0] == "notification"]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0][3]["tag"], f"battle:{self.sid}")
        self.assertEqual(notes[0][3]["open"], "lsh://batalha")
        self.assertEqual([e for e in self.watcher.poll_once() if e[0] == "notification"], [])

    def test_token_reads_postgres_style_rows(self):
        class Row(dict):
            def __getitem__(self, key):
                return super().__getitem__(key)      # (integer keys are not columns)

        class Con:
            def execute(inner, sql):
                return inner
            def fetchall(inner):
                return [Row({0: 1, 1: 2, 2: 0, 3: "BATTLE", 4: 1, 5: 7, 6: 0, 7: 0, 8: 0, 9: 0, 10: 0})]
        tokens, turns = live.GameWatcher._battle_tokens(Con())
        self.assertEqual(turns, {1: (7, 1)})
        self.assertEqual(tokens[1][3], "BATTLE")


class RunTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "x.sqlite3")
        self.ana, self.bia, _caio = _make_users(self.db)
        self.bus = EventBus()

    def tearDown(self):
        self.folder.cleanup()

    async def test_run_survives_database_errors(self):
        calls = []
        event = ("chats", {}, [self.ana], None)

        def flaky():
            calls.append(1)
            if len(calls) == 1:
                raise OSError("database down")
            return [event] if len(calls) == 2 else []

        async def three_ticks():
            while len(calls) < 3:
                await asyncio.sleep(0.01)

        with mock.patch.object(live, "POLL_S", 0.01), self.assertLogs("lsh.mobile.live", "ERROR") as logs:
            watcher = live.GameWatcher(G, self.db, self.bus)
            watcher.poll_once = flaky
            task = asyncio.create_task(watcher.run())
            await asyncio.wait_for(three_ticks(), 5)
            self.assertFalse(task.done())
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertIn("database down", "\n".join(logs.output))
        self.assertEqual([e["type"] for e in self.bus.since(G, 0, self.ana)], ["chats"])


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class FakeWatcher:
    made: list = []

    def __init__(self, game_id, db, bus, interval=None):
        self.game_id, self.db, self.bus = game_id, db, bus
        self.started, self.cancelled = threading.Event(), threading.Event()
        FakeWatcher.made.append(self)

    async def run(self):
        self.started.set()
        try:
            await asyncio.Event().wait()
        finally:
            self.cancelled.set()


class RunnerWiringTests(unittest.TestCase):
    """The service keeps one watcher per ready game and cancels it when the game goes away."""

    def setUp(self):
        from mobile import config, runner
        self.config, self.runner = config, runner
        self.folder = tempfile.TemporaryDirectory()
        self.tmp = Path(self.folder.name)
        self.port = _free_port()
        self.config.save_config(self.config.MobileConfig(port=self.port, mode="local", games=["x"]))
        (self.config.mobile_folder() / "service.stop").unlink(missing_ok=True)
        self.stop = threading.Event()
        self.thread = None
        self.result = []
        FakeWatcher.made = []
        for patcher in (mock.patch.object(self.config, "set_start_with_windows"),
                        mock.patch.object(self.runner.live, "GameWatcher", FakeWatcher)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        self.stop.set()
        if self.thread is not None:
            self.thread.join(15)
        self.folder.cleanup()

    def _start(self, opener, retry_every=10.0):
        patcher = mock.patch.object(self.runner, "open_game", opener)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.thread = threading.Thread(
            target=lambda: self.result.append(self.runner.run_mobile_service("t", self.stop, retry_every)))
        self.thread.start()

    @staticmethod
    def _until(check, timeout=10):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if check():
                return True
            time.sleep(0.05)
        return False

    def test_watcher_follows_the_game(self):
        from mobile import control
        db = LSHDatabase(self.tmp / "x.sqlite3")
        self._start(lambda entry_id: server.GameBinding("x", "Test", "lsh", db, "ready"))
        self.assertTrue(self._until(lambda: FakeWatcher.made and FakeWatcher.made[0].started.is_set()))
        first = FakeWatcher.made[0]
        self.assertEqual((first.game_id, first.db), ("x", db))
        self.config.save_config(self.config.MobileConfig(port=self.port, mode="local", games=[]))
        self.assertTrue(self._until(control.reload))
        self.assertTrue(first.cancelled.wait(10))
        self.assertEqual(len(FakeWatcher.made), 1)
        self.stop.set()
        self.thread.join(15)
        self.assertEqual(self.result, [0])

    def test_watcher_starts_when_offline_game_recovers_and_stops_with_service(self):
        calls = []
        db = LSHDatabase(self.tmp / "y.sqlite3")

        def opener(entry_id):
            calls.append(entry_id)
            if len(calls) <= 2:
                return server.GameBinding("x", "Test", "lsh", None, "offline")
            return server.GameBinding("x", "Test", "lsh", db, "ready")
        self._start(opener, retry_every=0.1)
        self.assertTrue(self._until(lambda: len(calls) >= 2))
        self.assertTrue(self._until(lambda: FakeWatcher.made and FakeWatcher.made[0].started.is_set()))
        self.assertGreaterEqual(len(calls), 3)
        time.sleep(0.5)                                     # (retries stop: still one watcher)
        self.assertEqual(len(FakeWatcher.made), 1)
        self.stop.set()
        self.thread.join(15)
        self.assertEqual(self.result, [0])
        self.assertTrue(FakeWatcher.made[0].cancelled.is_set())


if __name__ == "__main__":
    unittest.main(verbosity=2)

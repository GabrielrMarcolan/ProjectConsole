"""11.x phones stage 7b-2: the GM's battle endpoints of the phone service (gm/battle/*), the player's
battle background and the admin notification of a new damage request.

On PostgreSQL: ``python tests/pg_gm_battle_1214.py`` (a throwaway PG 18 cluster on port 54329)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from battle import BattleService  # noqa: E402
from database import LSHDatabase  # noqa: E402
from fichas import SheetService  # noqa: E402
from operations import OperationService  # noqa: E402
from mobile import API_LEVEL, MIN_API  # noqa: E402
from mobile import live, server  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from mobile.sessions import SessionStore  # noqa: E402

ADMIN = "admin-token-for-tests"
API = {"X-LSH-API": str(API_LEVEL)}
G = "/api/g/g1/gm/battle"
P = "/api/g/g1"
ADMIN_ONLY = "Administrator privileges are required."
SESSION_GONE = "That battle session is no longer available."
PIN_GONE = "That pin is no longer on the map."
REQUEST_GONE = "That request was already answered."
ATTACK_GONE = "That attack changed on the PC. Reopen the pin."
NO_BATTLE = "There is no live battle for you right now."
PASSWORDS = {"gm": "secure-password-000", "ana": "secure-password-111", "mgr": "secure-password-222",
             "out": "secure-password-333"}
ANA = "566326788955832331"
GARRA = {"nome": "Garra", "acerto": "1d20+3", "dano": "2d4", "categoria": "fisico"}
ONDA = {"nome": "Onda", "acerto": "1d20", "dano": "1d6", "categoria": "poder"}
REQUEST_SQL = ("INSERT INTO battle_damage_requests(session_id,pin_id,target_pin_id,actor_id,label,expr,modo,"
               "details_json,total,status,created_at,kind) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)")


def make_database(path):
    return LSHDatabase(path)


def insert_request(db, sid, pin, target, actor, total=5):
    with db.connect() as con:
        con.execute(REQUEST_SQL, (sid, pin, target, actor, "Tiro", "1d6", "quantitativo", "[]", total,
                                  "PENDING", "2026-01-01T00:00:00", "DAMAGE"))
        return int(con.execute("SELECT MAX(id) FROM battle_damage_requests").fetchone()[0])


class GmBattleMixin:
    def make_db(self, tmp):
        return make_database(tmp / "x.sqlite3")

    def setUp(self):
        self._missions = patch.object(OperationService, "require_mission", False)
        self._missions.start()
        self.folder = tempfile.TemporaryDirectory()
        tmp = Path(self.folder.name)
        self.db = db = self.make_db(tmp)
        self.gm = db.create_user("gm", "GM", PASSWORDS["gm"], rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = db.create_user("ana", "Ana", PASSWORDS["ana"], rank="AGENTE")
        self.mgr = db.create_user("mgr", "Manager", PASSWORDS["mgr"], rank="AGENTE", role="AGENT",
                                  clearance=4, credit_grade="AGENTE ESPECIAL")
        self.out = db.create_user("out", "Out", PASSWORDS["out"], rank="AGENTE")
        sheets = SheetService(db)
        sheets.set_discord_id(self.ana, ANA, self.gm)
        sheets.import_fichas({"Ana1": {
            "dono": int(ANA), "principal": True, "atributos": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
            "vida": 60, "vida_atual": 60, "forca_vontade": 50, "forca_vontade_atual": 50}}, self.gm)
        self.sheet_id = sheets.list_sheets(self.gm)[0]["id"]
        OperationService(db).start_operation("Op", [self.ana], self.gm)
        self.battle = battle = BattleService(db)
        self.sid = sid = battle.create_session("Docas", 12, 10, self.gm)
        self.pins = {
            "ana": battle.add_pin(sid, "PLAYER", "Ana", self.gm, sheet_id=self.sheet_id, x=2, y=5),
            "thug": battle.add_pin(sid, "ENEMY", "Thug", self.gm, max_hp=20, preset_initiative=1, x=4, y=5),
        }
        battle.set_npc_attacks(self.pins["thug"], [GARRA, ONDA], self.gm)
        battle.start_battle(sid, self.gm)
        battle.roll_initiative_for_discord(ANA)
        self.sessions = SessionStore(tmp / "sessions.sqlite3")
        self.bus = EventBus()
        self.games = {"g1": server.GameBinding("g1", "Main game", "motus", self.db, "ready")}

    async def asyncSetUp(self):
        app = server.make_app(self.games, self.sessions, self.bus, lambda: [], "12.0.0-test", ADMIN)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.tokens = {}
        for name in PASSWORDS:
            resp = await self.client.post(f"{P}/login", headers=API, json={
                "username": name, "password": PASSWORDS[name], "device": name})
            self.assertEqual(resp.status, 200, await resp.text())
            self.tokens[name] = (await resp.json())["token"]

    async def asyncTearDown(self):
        await self.client.close()

    def tearDown(self):
        self.folder.cleanup()
        self._missions.stop()

    async def call(self, who, method, path, status=200, base=G, **kwargs):
        headers = {**API, "Authorization": f"Bearer {self.tokens[who]}"}
        resp = await self.client.request(method, f"{base}/{path}".rstrip("/"), headers=headers, **kwargs)
        text = await resp.text()
        self.assertEqual(resp.status, status, f"{method} {path}: {text[:300]}")
        return json.loads(text) if text else None

    async def gm_call(self, method, path, status=200, **kwargs):
        return await self.call("gm", method, path, status, **kwargs)

    def pin(self, name):
        state = self.battle.session_state(self.sid, self.gm)
        return next(p for p in state["pins"] if p["id"] == self.pins[name])

    # ------------------------------------------------------------ access
    def test_api_level_eleven(self):
        self.assertEqual((API_LEVEL, MIN_API), (11, 1))

    async def test_every_route_needs_a_session(self):
        s, p = self.sid, self.pins["thug"]
        routes = [("GET", "sessions"), ("POST", "sessions"), ("PUT", f"{s}"), ("DELETE", f"{s}"),
                  ("POST", f"{s}/start"), ("POST", f"{s}/next"), ("POST", f"{s}/roll-missing"),
                  ("POST", f"{s}/end"), ("POST", "from-mission"), ("GET", f"{s}"), ("GET", f"{s}/background"),
                  ("PUT", f"{s}/background"), ("PUT", f"{s}/background/opacity"), ("GET", f"{s}/reach?pin=1"),
                  ("GET", f"{s}/preview?pin=1&key=a"), ("POST", f"{s}/tiles"), ("POST", f"{s}/fog"),
                  ("POST", f"{s}/doors"), ("POST", f"{s}/doors/toggle"), ("GET", f"{s}/pins/form"),
                  ("POST", f"{s}/pins"), ("GET", f"pins/{p}/menu"), ("POST", f"pins/{p}/action"),
                  ("PUT", f"pins/{p}"), ("POST", f"pins/{p}/move"), ("POST", f"pins/{p}/hp"),
                  ("POST", f"pins/{p}/vitals"), ("POST", f"pins/{p}/conditions"),
                  ("DELETE", f"pins/{p}/conditions/X"), ("POST", f"pins/{p}/save"), ("DELETE", f"pins/{p}"),
                  ("POST", f"pins/{p}/roll"), ("POST", f"pins/{p}/attack"), ("GET", f"pins/{p}/attacks"),
                  ("POST", f"pins/{p}/attacks"), ("PUT", f"pins/{p}/attacks/0"),
                  ("DELETE", f"pins/{p}/attacks/0?name=x"), ("POST", f"pins/{p}/attacks/0/fire"),
                  ("POST", "requests/1/resolve"), ("POST", "requests/resolve-all"), ("GET", "terrain-types"),
                  ("POST", "terrain-types"), ("PUT", "terrain-types/1"), ("DELETE", "terrain-types/1"),
                  ("GET", "condition-types"), ("POST", "condition-types"), ("PUT", "condition-types/1"),
                  ("DELETE", "condition-types/1")]
        for method, path in routes:
            resp = await self.client.request(method, f"{G}/{path}", headers=API,
                                             json={} if method in ("POST", "PUT") else None)
            self.assertEqual(resp.status, 401, f"{method} {path}")
        resp = await self.client.get(f"{P}/battle/background", headers=API)
        self.assertEqual(resp.status, 401)

    async def test_non_gms_are_refused_before_the_body_is_read(self):
        s, p = self.sid, self.pins["thug"]
        before = self.pin("thug")
        routes = [("GET", "sessions"), ("POST", "sessions"), ("PUT", f"{s}"), ("DELETE", f"{s}"),
                  ("POST", f"{s}/start"), ("POST", f"{s}/end"), ("POST", "from-mission"), ("GET", f"{s}"),
                  ("GET", f"{s}/background"), ("PUT", f"{s}/background"), ("POST", f"{s}/tiles"),
                  ("POST", f"{s}/fog"), ("POST", f"{s}/doors"), ("GET", f"{s}/pins/form"), ("POST", f"{s}/pins"),
                  ("GET", f"pins/{p}/menu"), ("POST", f"pins/{p}/action"), ("PUT", f"pins/{p}"),
                  ("POST", f"pins/{p}/hp"), ("DELETE", f"pins/{p}"), ("POST", f"pins/{p}/attacks"),
                  ("POST", f"pins/{p}/attacks/0/fire"), ("POST", "requests/1/resolve"),
                  ("POST", "requests/resolve-all"), ("POST", "terrain-types"), ("GET", "condition-types")]
        for who in ("ana", "mgr"):
            for method, path in routes:
                kwargs = {"data": b"{not json"} if method in ("POST", "PUT") else {}      # (a broken body: never read)
                found = await self.call(who, method, path, 403, **kwargs)
                self.assertEqual(found["message"], ADMIN_ONLY, f"{who} {method} {path}")
        self.assertEqual(self.pin("thug"), before)
        self.assertEqual(len(self.battle.list_sessions()), 1)

    async def test_players_still_refuse_admins_on_the_player_routes(self):
        found = await self.call("gm", "POST", "move", 403, base=f"{P}/battle", json={"pin_id": 1, "x": 1, "y": 1})
        self.assertIn("GM tool", found["message"])

    # ------------------------------------------------------------ sessions
    async def test_session_lifecycle_and_partial_put(self):
        listing = await self.gm_call("GET", "sessions")
        self.assertEqual([s["id"] for s in listing["sessions"]], [self.sid])
        self.assertEqual(listing["form"]["cols"]["max"], 40)
        new = (await self.gm_call("POST", "sessions", json={"title": "Porto", "cols": 8, "rows": 6}))["id"]
        await self.gm_call("PUT", f"{new}", 204, json={"title": "Porto 2"})
        row = next(s for s in self.battle.list_sessions() if s["id"] == new)
        self.assertEqual((row["title"], row["grid_cols"], row["grid_rows"]), ("Porto 2", 8, 6))   # (size kept)
        await self.gm_call("PUT", f"{new}", 204, json={"cols": 10})
        row = next(s for s in self.battle.list_sessions() if s["id"] == new)
        self.assertEqual((row["title"], row["grid_cols"], row["grid_rows"]), ("Porto 2", 10, 6))
        bad = await self.gm_call("PUT", f"{new}", 400, json={"cols": 999})
        self.assertIn("Grid must be", bad["message"])
        await self.gm_call("POST", "sessions", 400, json={"title": " ", "cols": 8, "rows": 6})
        await self.gm_call("DELETE", f"{new}", 204)
        for method, path in (("PUT", "{}"), ("DELETE", "{}"), ("POST", "{}/start"), ("GET", "{}"),
                             ("GET", "{}/background"), ("POST", "{}/tiles"), ("POST", "{}/fog"),
                             ("GET", "{}/pins/form"), ("PUT", "{}/background/opacity")):
            kwargs = {"json": {"cells": [[1, 1]], "tile": "WALL", "key": "fog_on", "opacity": 50, "title": "x"}} \
                if method in ("POST", "PUT") else {}
            found = await self.gm_call(method, path.format(new), 400, **kwargs)
            self.assertEqual(found["message"], SESSION_GONE, f"{method} {path}")

    async def test_next_roll_missing_end(self):
        other = (await self.gm_call("POST", "sessions", json={"title": "B", "cols": 8, "rows": 6}))["id"]
        await self.gm_call("POST", f"{other}/next", 400)               # (the logic's own refusal: not started)
        await self.gm_call("POST", f"{self.sid}/next")
        await self.gm_call("POST", f"{self.sid}/roll-missing")
        await self.gm_call("POST", f"{self.sid}/end")
        self.assertNotEqual(next(s for s in self.battle.list_sessions() if s["id"] == self.sid)["status"], "BATTLE")

    # ------------------------------------------------------------ the board
    async def test_board_payload_and_unchanged(self):
        found = await self.gm_call("GET", f"{self.sid}")
        for key in ("version", "state", "tokens", "terrain_types", "condition_choices", "brushes", "door_form",
                    "fog_menu", "requests", "bulk"):
            self.assertIn(key, found)
        self.assertTrue(found["state"]["admin"])
        self.assertEqual(found["bulk"], {"enabled": False, "accept_label": "ACCEPT ALL (0)",
                                         "deny_label": "DENY ALL"})
        again = await self.gm_call("GET", f"{self.sid}?version={found['version']}")
        self.assertEqual(again, {"version": found["version"], "unchanged": True})
        self.battle.adjust_hp(self.pins["thug"], -1, self.gm)
        changed = await self.gm_call("GET", f"{self.sid}?version={found['version']}")
        self.assertNotIn("unchanged", changed)

    async def test_tiles_fog_doors(self):
        sid = self.sid
        found = await self.gm_call("POST", f"{sid}/tiles", json={"cells": [[1, 1], [2, 1], [4, 5]], "tile": "WALL"})
        self.assertEqual(found["skipped"], [[4, 5]])               # (the thug stands there)
        self.assertTrue(found["message"])
        await self.gm_call("POST", f"{sid}/tiles", 400, json={"cells": [[1, 1]], "tile": "NOPE"})
        await self.gm_call("POST", f"{sid}/tiles", 400, json={"cells": [[1, 1]] * 401, "tile": "WALL"})
        await self.gm_call("POST", f"{sid}/fog", json={"key": "fog_on"})
        await self.gm_call("POST", f"{sid}/fog", json={"cells": [[0, 0]], "reveal": True})
        await self.gm_call("POST", f"{sid}/fog", 400, json={"key": "nope"})
        await self.gm_call("POST", f"{sid}/doors", json={"x": 6, "y": 2, "size": 2, "vertical": False})
        await self.gm_call("POST", f"{sid}/doors/toggle", json={"x": 6, "y": 2})
        session = self.battle.session_state(sid, self.gm)["session"]
        self.assertEqual(session["tiles"]["6,2"], "DOOR_OPEN")
        self.assertTrue(session["fog"]["on"])

    async def test_background_big_body_and_limit(self):
        sid = self.sid
        image = base64.b64encode(b"x" * 200_000).decode()                # (~267 KB of text: over 64 KiB)
        await self.gm_call("PUT", f"{sid}/background", 204, json={"image_b64": image, "opacity": 40})
        found = await self.gm_call("GET", f"{sid}/background")
        self.assertEqual((found["image_b64"], found["opacity"]), (image, 40))
        await self.gm_call("PUT", f"{sid}/background/opacity", 204, json={"opacity": 90})
        self.assertEqual((await self.gm_call("GET", f"{sid}/background"))["opacity"], 90)
        huge = base64.b64encode(b"x" * 3_100_000).decode()              # over the logic's 3 MB
        found = await self.gm_call("PUT", f"{sid}/background", 400, json={"image_b64": huge, "opacity": 50})
        self.assertIn("too large", found["message"])
        await self.gm_call("PUT", f"{sid}/background", 204, json={"image_b64": "", "opacity": 50})
        self.assertIsNone(await self.gm_call("GET", f"{sid}/background"))

    async def test_player_background_only_of_the_live_battle(self):
        image = base64.b64encode(b"hello").decode()
        self.assertEqual(await self.call("ana", "GET", "background", base=f"{P}/battle"), {"background": None})
        self.battle.set_background(self.sid, image, self.gm, opacity=33)
        found = await self.call("ana", "GET", "background", base=f"{P}/battle")
        self.assertEqual(found["background"], {"image_b64": image, "opacity": 33})
        found = await self.call("out", "GET", "background", 400, base=f"{P}/battle")
        self.assertEqual(found["message"], NO_BATTLE)
        self.battle.end_battle(self.sid, self.gm)
        found = await self.call("ana", "GET", "background", 400, base=f"{P}/battle")
        self.assertEqual(found["message"], NO_BATTLE)

    async def test_reach_and_preview(self):
        found = await self.gm_call("GET", f"{self.sid}/reach?pin={self.pins['thug']}")
        self.assertIsNotNone(found)
        found = await self.gm_call("GET", f"{self.sid}/preview?pin={self.pins['thug']}&key=npc:0&x=2&y=5")
        self.assertIsNotNone(found)
        found = await self.gm_call("GET", f"{self.sid}/preview?pin={self.pins['thug']}&key=npc:0&x=99&y=5", 400)
        self.assertIn("outside", found["message"])
        found = await self.gm_call("GET", f"{self.sid}/reach?pin=99999", 400)
        self.assertEqual(found["message"], PIN_GONE)

    # ------------------------------------------------------------ pins
    async def test_add_pin_form_and_add(self):
        form = await self.gm_call("GET", f"{self.sid}/pins/form")
        self.assertEqual(form["kinds"], ["ENEMY", "PLAYER", "ALLY"])
        self.assertIn(self.ana, [u["id"] for u in form["users"]])
        self.assertIn(self.sheet_id, [s["id"] for s in form["sheets"]])
        self.assertNotIn("password", json.dumps(form).lower())
        found = await self.gm_call("POST", f"{self.sid}/pins", json={"kind": "ENEMY", "name": "Rato", "copies": 3})
        self.assertEqual(len(found["ids"]), 3)
        names = sorted(p["name"] for p in self.battle.session_state(self.sid, self.gm)["pins"])
        self.assertEqual([n for n in names if n.startswith("Rato")], ["Rato 1", "Rato 2", "Rato 3"])
        await self.gm_call("POST", f"{self.sid}/pins", 400, json={"kind": "ENEMY", "bogus": 1})
        await self.gm_call("POST", f"{self.sid}/pins", 400, json={"name": {"x": 1}})

    async def test_menu_and_actions(self):
        thug = self.pins["thug"]
        found = await self.gm_call("GET", f"pins/{thug}/menu?cell=1,1")
        self.assertIn("Damage 5", [i["label"] for i in found["items"]])
        await self.gm_call("POST", f"pins/{thug}/action", json={"key": "adjust_hp", "args": {"delta": -5}})
        self.assertEqual(self.pin("thug")["hp"], 15)
        # (an action runs on the pin in the path, whatever pin_id the body says)
        await self.gm_call("POST", f"pins/{thug}/action",
                           json={"key": "adjust_hp", "args": {"delta": -1, "pin_id": self.pins["ana"]}})
        self.assertEqual(self.pin("thug")["hp"], 14)
        await self.gm_call("POST", f"pins/{thug}/action", 400, json={"key": "details", "args": {}})
        await self.gm_call("POST", f"pins/{thug}/action", 400, json={"key": "adjust_hp", "args": {"delta": {}}})
        gone = await self.gm_call("GET", "pins/99999/menu", 400)
        self.assertEqual(gone["message"], PIN_GONE)
        gone = await self.gm_call("POST", "pins/99999/action", 400, json={"key": "delete_pin", "args": {}})
        self.assertEqual(gone["message"], PIN_GONE)

    async def test_two_pin_menu_entries_act_on_the_selected_pin(self):
        ana, thug = self.pins["ana"], self.pins["thug"]
        self.battle.move_pin(thug, 3, 5, self.gm)                     # (next to Ana, to carry)

        async def entry(label_part, pin, selected):
            found = await self.gm_call("GET", f"pins/{pin}/menu?selected={selected}")
            stack, flat = list(found["items"]), []
            while stack:
                item = stack.pop()
                flat.append(item)
                stack.extend(item.get("items") or [])
            return next(i for i in flat if i.get("key") and label_part in i["label"])

        # S = ana follows P = thug
        item = await entry("follows", thug, ana)
        await self.gm_call("POST", f"pins/{thug}/action", json={"key": item["key"], "args": item["args"]})
        self.assertEqual(self.pin("ana")["following"], thug)
        self.assertFalse(self.pin("thug").get("following"))
        item = await entry("stop following", thug, ana)
        await self.gm_call("POST", f"pins/{thug}/action", json={"key": item["key"], "args": item["args"]})
        self.assertFalse(self.pin("ana").get("following"))
        # S carries P, then S puts down
        item = await entry("on the back", thug, ana)
        await self.gm_call("POST", f"pins/{thug}/action", json={"key": item["key"], "args": item["args"]})
        self.assertTrue(self.pin("ana").get("carrying"))
        self.assertFalse(self.pin("thug").get("carrying"))
        item = await entry("put", thug, ana)
        await self.gm_call("POST", f"pins/{thug}/action", json={"key": item["key"], "args": item["args"]})
        self.assertFalse(self.pin("ana").get("carrying"))
        self.assertFalse(self.pin("thug").get("carried_by"))

    async def test_board_carries_the_session_form(self):
        found = await self.gm_call("GET", f"{self.sid}")
        self.assertIn("cols", found["session_form"])

    async def test_put_pin_keeps_what_is_not_sent(self):
        thug = self.pins["thug"]
        self.battle.adjust_hp(thug, -6, self.gm)                      # damage taken after the form opened
        found = await self.gm_call("PUT", f"pins/{thug}", json={"hidden": True})
        self.assertEqual(found["changes"], {"hidden": True})
        self.assertEqual((self.pin("thug")["hp"], self.pin("thug")["hidden"]), (14, True))
        await self.gm_call("PUT", f"pins/{thug}", json={"move_speed": 7})
        self.assertEqual(self.pin("thug")["move_speed"], 7)
        await self.gm_call("PUT", f"pins/{thug}", 400, json={"name": "Boss"})
        await self.gm_call("PUT", f"pins/{thug}", 400, json={"hp": "ten"})
        gone = await self.gm_call("PUT", "pins/99999", 400, json={"hidden": False})
        self.assertEqual(gone["message"], PIN_GONE)

    async def test_link_ficha_drops_typed_hp(self):
        thug = self.pins["thug"]
        await self.gm_call("PUT", f"pins/{thug}", json={"sheet_id": self.sheet_id, "hp": 3})
        self.assertEqual(self.pin("thug")["hp"], 60)                   # the ficha's VIDA wins

    async def test_move_hp_vitals_conditions_delete(self):
        ana, thug = self.pins["ana"], self.pins["thug"]
        await self.gm_call("POST", f"pins/{thug}/move", json={"x": 5, "y": 6})
        await self.gm_call("POST", f"pins/{thug}/hp", json={"delta": -4})
        self.assertEqual(self.pin("thug")["hp"], 16)
        await self.gm_call("POST", f"pins/{ana}/vitals", json={"vida": -5, "fv": 0})
        board = await self.gm_call("GET", f"{self.sid}")
        preset = next(c for c in board["condition_choices"] if not c["custom"])
        await self.gm_call("POST", f"pins/{thug}/conditions", json={"name": preset["name"]})
        cond = next(c for c in self.pin("thug")["conditions"] if c["name"] == preset["name"])
        self.assertEqual(cond["rounds"], 2)                             # (the PC's default for a preset)
        await self.gm_call("POST", f"pins/{thug}/conditions", json={"name": "MEDO", "rounds": None})
        await self.gm_call("DELETE", f"pins/{thug}/conditions/" + preset["name"])
        self.assertEqual([c["name"] for c in self.pin("thug")["conditions"]], ["MEDO"])
        await self.gm_call("DELETE", f"pins/{thug}", 204)
        gone = await self.gm_call("POST", f"pins/{thug}/hp", 400, json={"delta": 1})
        self.assertEqual(gone["message"], PIN_GONE)

    async def test_gm_rolls_for_a_pin(self):
        found = await self.gm_call("POST", f"pins/{self.pins['ana']}/roll", json={"key": "d20"})
        self.assertEqual(found["label"], "d20")
        gone = await self.gm_call("POST", "pins/99999/roll", 400, json={"key": "d20"})
        self.assertEqual(gone["message"], PIN_GONE)

    # ------------------------------------------------------------ NPC attacks
    async def test_attacks_crud_and_concurrent_pc_edit(self):
        thug = self.pins["thug"]
        found = await self.gm_call("GET", f"pins/{thug}/attacks")
        self.assertEqual([a["name"] for a in found["attacks"]], ["Garra", "Onda"])
        self.assertEqual(found["form"]["name"]["max"], 30)
        entry = {"name": "Mordida", "acerto": "1d20", "dano": "1d8", "categoria": "fisico"}
        saved = await self.gm_call("POST", f"pins/{thug}/attacks", json={"entry": entry})
        self.assertEqual([a["nome"] for a in saved["attacks"]], ["Garra", "Onda", "Mordida"])
        await self.gm_call("PUT", f"pins/{thug}/attacks/0", json={
            "entry": {**entry, "name": "Garra"}, "expected_name": "Garra"})
        await self.gm_call("PUT", f"pins/{thug}/attacks/0", json={
            "entry": {**entry, "name": "Garra (2)"}, "expected_name": "Garra", "copy": True})
        self.assertEqual(len(self.pin("thug")["npc_attacks"]), 4)
        self.battle.set_npc_attacks(thug, [ONDA], self.gm)             # the PC reordered / removed attacks
        for method, path, kwargs in (
                ("PUT", f"pins/{thug}/attacks/0", {"json": {"entry": entry, "expected_name": "Garra"}}),
                ("DELETE", f"pins/{thug}/attacks/0?name=Garra", {}),
                ("DELETE", f"pins/{thug}/attacks/7?name=Garra", {}),
                ("POST", f"pins/{thug}/attacks/0/fire",
                 {"json": {"expected_name": "Garra", "target_pin_id": self.pins["ana"]}})):
            found = await self.gm_call(method, path, 400, **kwargs)
            self.assertEqual(found["message"], ATTACK_GONE, f"{method} {path}")
        self.assertEqual([a["nome"] for a in self.pin("thug")["npc_attacks"]], ["Onda"])
        await self.gm_call("DELETE", f"pins/{thug}/attacks/0?name=Onda", 204)
        self.assertEqual(self.pin("thug")["npc_attacks"], [])

    async def test_edit_keeps_the_stored_shape(self):
        thug = self.pins["thug"]
        shape = {"tipo": "LINHA", "alcance": 8, "largura": 3}
        self.battle.set_npc_attacks(thug, [{**ONDA, "ataque": shape}], self.gm)
        await self.gm_call("PUT", f"pins/{thug}/attacks/0", json={
            "entry": {"name": "Onda", "acerto": "1d20", "dano": "2d6", "categoria": "poder"},
            "expected_name": "Onda"})
        attack = self.pin("thug")["npc_attacks"][0]
        self.assertEqual((attack["dano"], attack["ataque"]["tipo"]), ("2d6", "LINHA"))

    async def test_fire_attack(self):
        thug = self.pins["thug"]
        found = await self.gm_call("POST", f"pins/{thug}/attacks/0/fire",
                                   json={"expected_name": "Garra", "target_pin_id": self.pins["ana"]})
        self.assertEqual(found["result"]["label"], "Garra")
        self.assertTrue(found["message"].startswith("⚔ Garra"))
        missing = await self.gm_call("POST", f"pins/{thug}/attacks/0/fire", 400, json={"expected_name": "Garra"})
        self.assertIn("target", missing["message"])
        gone = await self.gm_call("GET", "pins/99999/attacks", 400)
        self.assertEqual(gone["message"], PIN_GONE)

    # ------------------------------------------------------------ requests
    async def test_resolve_accept_deny_and_double_resolve(self):
        rid = insert_request(self.db, self.sid, self.pins["ana"], self.pins["thug"], self.ana)
        board = await self.gm_call("GET", f"{self.sid}")
        self.assertEqual([r["id"] for r in board["requests"]], [rid])
        await self.gm_call("POST", f"requests/{rid}/resolve", json={"accept": True, "amount": 9})
        self.assertEqual(self.pin("thug")["hp"], 11)
        again = await self.gm_call("POST", f"requests/{rid}/resolve", 400, json={"accept": True})
        self.assertEqual(again["message"], REQUEST_GONE)
        self.assertEqual(self.pin("thug")["hp"], 11)                    # (no second damage)
        gone = await self.gm_call("POST", "requests/99999/resolve", 400, json={"accept": False})
        self.assertEqual(gone["message"], REQUEST_GONE)
        await self.gm_call("POST", f"requests/{rid}/resolve", 400, json={"accept": "yes"})

    async def test_resolve_all_skips_answered_and_uses_each_amount(self):
        rids = [insert_request(self.db, self.sid, self.pins["ana"], self.pins["thug"], self.ana, total)
                for total in (3, 4, 5)]
        await self.gm_call("POST", f"requests/{rids[1]}/resolve", json={"accept": False})      # answered on the PC
        found = await self.gm_call("POST", "requests/resolve-all", json={
            "ids": rids, "accept": True, "amounts": {str(rids[0]): 7, str(rids[2]): None}})
        self.assertEqual(found, {"done": [rids[0], rids[2]], "skipped": [rids[1]]})
        self.assertEqual(self.pin("thug")["hp"], 20 - 7 - 5)
        await self.gm_call("POST", "requests/resolve-all", 400, json={"ids": [], "accept": True})

    async def test_reaction_picker_mapping(self):
        ally = self.battle.add_pin(self.sid, "ALLY", "Aliado", self.gm, max_hp=30, x=3, y=3)
        self.battle.npc_attack(self.pins["thug"], ally, "Faca", "30", "4", self.gm)
        board = await self.gm_call("GET", f"{self.sid}")
        row = next(r for r in board["requests"] if r["picker"])
        rid = row["id"]
        self.assertEqual([o["key"] for o in row["picker"]["options"]][:4], ["NENHUMA", "ESQUIVA", "BLOQUEIO", "CONTRA"])
        bad = await self.gm_call("POST", f"requests/{rid}/resolve", 400, json={"accept": True, "choice": "NOPE"})
        self.assertIn("Pick a reaction", bad["message"])
        await self.gm_call("POST", f"requests/{rid}/resolve", json={
            "accept": True, "choice": "CONTRA", "counter_amount": 3})
        log = self.battle.session_state(self.sid, self.gm)["session"]["log"]
        self.assertTrue(any("CONTRA-ATAQUE" in line for line in log))

    async def test_choice_on_a_request_without_picker_is_refused(self):
        rid = insert_request(self.db, self.sid, self.pins["ana"], self.pins["thug"], self.ana)
        found = await self.gm_call("POST", f"requests/{rid}/resolve", 400, json={"accept": True, "choice": "ESQUIVA"})
        self.assertIn("no reaction", found["message"])
        self.assertEqual(self.pin("thug")["hp"], 20)

    # ------------------------------------------------------------ types
    async def test_terrain_types(self):
        found = await self.gm_call("POST", "terrain-types", json={"name": "Lama", "color": "#6b8e23"})
        tid = found["id"]
        await self.gm_call("PUT", f"terrain-types/{tid}", json={"name": "Lodo"})            # (colour kept)
        listing = await self.gm_call("GET", "terrain-types")
        self.assertEqual([(t["name"], t["color"]) for t in listing["types"]], [("LODO", "#6b8e23")])
        self.assertIn("title", listing["form"])
        await self.gm_call("DELETE", f"terrain-types/{tid}", 204)
        gone = await self.gm_call("PUT", f"terrain-types/{tid}", 400, json={"name": "X"})
        self.assertIn("no longer exists", gone["message"])

    async def test_condition_types(self):
        found = await self.gm_call("POST", "condition-types", json={"name": "Sangrando", "values": {
            "efeito": "DANO", "fixo": 2, "turnos": 3}})
        tid = found["id"]
        await self.gm_call("PUT", f"condition-types/{tid}", json={"values": {"fixo": 4}})   # (the rest kept)
        listing = await self.gm_call("GET", "condition-types")
        item = next(t for t in listing["types"] if t["name"] == "SANGRANDO")
        self.assertEqual((item["name"], item["config"]["efeito"], item["config"]["fixo"], item["config"]["turnos"]),
                         ("SANGRANDO", "DANO", 4, 3))
        self.assertEqual(listing["form"]["title"], "Conditions")
        board = await self.gm_call("GET", f"{self.sid}")
        self.assertIn("SANGRANDO", [c["name"] for c in board["condition_choices"]])
        await self.gm_call("POST", "condition-types", 400, json={"name": "X", "values": {"fixo": [1]}})
        await self.gm_call("DELETE", f"condition-types/{tid}", 204)

    async def test_from_mission_without_a_mission(self):
        found = await self.gm_call("POST", "from-mission", 400, json={"plot_id": 999})
        self.assertIn("no active mission", found["message"])


class SqliteGmBattleTests(GmBattleMixin, unittest.IsolatedAsyncioTestCase):
    pass


class RequestEventTests(unittest.TestCase):
    def setUp(self):
        self._missions = patch.object(OperationService, "require_mission", False)
        self._missions.start()
        self.folder = tempfile.TemporaryDirectory()
        self.db = db = make_database(Path(self.folder.name) / "x.sqlite3")
        self.gm = db.create_user("gm", "GM", PASSWORDS["gm"], rank="AGENTE", role="ADMIN", clearance=5)
        self.gm2 = db.create_user("gm2", "GM2", PASSWORDS["gm"], rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = db.create_user("ana", "Ana", PASSWORDS["ana"], rank="AGENTE")
        OperationService(db).start_operation("Op", [self.ana], self.gm)
        self.battle = battle = BattleService(db)
        self.sid = battle.create_session("Docas", 12, 10, self.gm)
        self.ana_pin = battle.add_pin(self.sid, "PLAYER", "Ana", self.gm, user_id=self.ana, x=2, y=5)
        self.thug = battle.add_pin(self.sid, "ENEMY", "Thug", self.gm, preset_initiative=1, x=4, y=5)
        battle.start_battle(self.sid, self.gm)
        self.watcher = live.GameWatcher("g1", db, EventBus())
        self.watcher.prime()

    def tearDown(self):
        self.folder.cleanup()
        self._missions.stop()

    def _new(self):
        return [e for e in self.watcher.poll_once() if e[0] == "battle_request"]

    def _insert(self):
        return insert_request(self.db, self.sid, self.ana_pin, self.thug, self.ana)

    def test_quiet_and_prime_skip_history(self):
        self.assertEqual(self._new(), [])
        self._insert()
        fresh = live.GameWatcher("g1", self.db, EventBus())
        fresh.prime()
        self.assertEqual([e for e in fresh.poll_once() if e[0] == "battle_request"], [])

    def test_a_new_request_notifies_the_admins_once(self):
        rid = self._insert()
        events = self._new()
        self.assertEqual(len(events), 1)
        _kind, data, users, notify = events[0]
        self.assertEqual((data, users), ({"session_id": self.sid, "request_id": rid}, sorted([self.gm, self.gm2])))
        self.assertEqual(notify, {"title": "BATALHA", "tag": f"battle-gm:{self.sid}",
                                  "open": f"lsh://gm/battle/{self.sid}?tab=requests",
                                  "body": "⚔ Ana: pedido aguardando você"})
        self.assertEqual(self._new(), [])                                  # (once)
        self.battle.resolve_damage_request(rid, False, self.gm)
        self.assertEqual(self._new(), [])                                  # (answering is no new request)
        self._insert()
        self.assertEqual(len(self._new()), 1)


if __name__ == "__main__":
    unittest.main()

"""12.x phones stage 6: the tactical battle endpoints of the phone service (they call
BattleService with the signed-in user's id, as the PC battle page does)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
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
from mobile import server  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from mobile.sessions import SessionStore  # noqa: E402

ADMIN = "admin-token-for-tests"
API = {"X-LSH-API": str(API_LEVEL)}
G = "/api/g/g1"
RAIVA = "566326788955832331"
OTHER = "566326788955832999"
ATTACKS = {"tiro": {"tipo": "PROJETIL", "alcance": 8}, "explosao": {"alcance": 4, "area": "CIRCULO", "raio": 1}}


class MobileBattleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._missions = patch.object(OperationService, "require_mission", False)
        self._missions.start()
        self.folder = tempfile.TemporaryDirectory()
        tmp = Path(self.folder.name)
        self.db = db = LSHDatabase(tmp / "x.sqlite3")
        self.gm = db.create_user("gm", "GM", "secure-password-000", rank="AGENTE", role="ADMIN", clearance=5)
        self.raiva = db.create_user("raiva", "Raiva", "secure-password-111", rank="AGENTE")
        self.other = db.create_user("other", "Other", "secure-password-222", rank="AGENTE")
        self.out = db.create_user("out", "Out", "secure-password-333", rank="AGENTE")
        sheets = SheetService(db)
        sheets.set_discord_id(self.raiva, RAIVA, self.gm)
        sheets.set_discord_id(self.other, OTHER, self.gm)
        dice = {name: {"expr": "1d6", "modo": "quantitativo", "ataque": spec} for name, spec in ATTACKS.items()}
        sheets.import_fichas({"Raiva": {
            "dono": int(RAIVA), "principal": True, "atributos": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
            "vida": 60, "vida_atual": 60, "forca_vontade": 50, "forca_vontade_atual": 50,
            "dados": {"custom": dice}}}, self.gm)
        self.sheet_id = sheets.list_sheets(self.gm)[0]["id"]
        OperationService(db).start_operation("Op", [self.raiva, self.other], self.gm)
        battle = self.battle = BattleService(db)
        sid = self.sid = battle.create_session("Docas", 12, 10, self.gm)
        self.pins = {
            "raiva": battle.add_pin(sid, "PLAYER", "Raiva", self.gm, sheet_id=self.sheet_id, x=2, y=5),
            "other": battle.add_pin(sid, "PLAYER", "Other", self.gm, user_id=self.other, x=1, y=1),
            "thug": battle.add_pin(sid, "ENEMY", "Thug", self.gm, preset_initiative=1, x=4, y=5),
            "ghost": battle.add_pin(sid, "ENEMY", "Ghost", self.gm, preset_initiative=1, hidden=True, x=6, y=6),
        }
        battle.start_battle(sid, self.gm)
        battle.roll_initiative_for_discord(RAIVA)
        battle.roll_initiative_for_discord(OTHER)
        self.sessions = SessionStore(tmp / "sessions.sqlite3")
        self.games = {"g1": server.GameBinding("g1", "Main game", "motus", self.db, "ready")}

    def _turn_of(self, name):
        for _ in range(12):
            if self.battle.session_state(self.sid, self.gm)["session"].get("turn_pin_id") == self.pins[name]:
                return
            self.battle.next_turn(self.sid, self.gm)
        self.fail("no turn")

    async def asyncSetUp(self):
        app = server.make_app(self.games, self.sessions, EventBus(), lambda: [], "12.0.0-test", ADMIN)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.tokens = {}
        for name, password in (("gm", "secure-password-000"), ("raiva", "secure-password-111"),
                               ("other", "secure-password-222"), ("out", "secure-password-333")):
            resp = await self.client.post(f"{G}/login", headers=API, json={"username": name, "password": password})
            self.assertEqual(resp.status, 200, await resp.text())
            self.tokens[name] = (await resp.json())["token"]

    async def asyncTearDown(self):
        await self.client.close()

    def tearDown(self):
        self.folder.cleanup()
        self._missions.stop()

    async def _call(self, who, method, path, status=200, **kwargs):
        headers = {**API, "Authorization": f"Bearer {self.tokens[who]}"}
        resp = await self.client.request(method, f"{G}/{path}", headers=headers, **kwargs)
        text = await resp.text()
        self.assertEqual(resp.status, status, f"{method} {path}: {text[:300]}")
        return json.loads(text) if text else None

    def _pin(self, name):
        state = self.battle.session_state(self.sid, self.gm)
        return next(pin for pin in state["pins"] if pin["id"] == self.pins[name])

    def test_api_level_six(self):
        self.assertGreaterEqual(API_LEVEL, 6)
        self.assertEqual(MIN_API, 1)

    async def test_every_route_needs_a_session(self):
        for method, path in (("GET", "battle"), ("GET", "battle/reach?pin=1"), ("GET", "battle/preview?pin=1&key=a"),
                             ("POST", "battle/move"), ("POST", "battle/attack"), ("POST", "battle/dash"),
                             ("POST", "battle/react"), ("POST", "battle/initiative"), ("POST", "battle/save"), ("POST", "battle/roll"),
                             ("GET", "battle/perks?pin=1"), ("POST", "battle/perk"), ("POST", "battle/aura"),
                             ("POST", "battle/reforco")):
            resp = await self.client.request(method, f"{G}/{path}", headers=API, json={} if method == "POST" else None)
            self.assertEqual(resp.status, 401, f"{method} {path}")

    async def test_get_battle_is_the_viewers_session_state(self):
        body = await self._call("raiva", "GET", "battle")
        self.assertEqual(body["battle"]["id"], self.sid)
        names = {pin["name"] for pin in body["state"]["pins"]}
        self.assertEqual(names, {"Raiva", "Other", "Thug"})          # fog: the hidden Ghost never appears
        self.assertNotIn("Ghost", json.dumps(body))
        thug = next(pin for pin in body["state"]["pins"] if pin["name"] == "Thug")
        self.assertNotIn("hp", thug)
        self.assertIn("pending", body)
        self.assertIn("terrain_types", body)
        again = await self._call("raiva", "GET", f"battle?version={body['version']}")
        self.assertTrue(again["unchanged"])
        # a player outside the operation has no live battle
        self.assertEqual(await self._call("out", "GET", "battle"), {"battle": None})
        await self._call("out", "GET", "battle/reach?pin=1", status=400)

    async def test_reach_and_preview_follow_the_server(self):
        self._turn_of("raiva")
        reach = await self._call("raiva", "GET", f"battle/reach?pin={self.pins['raiva']}")
        self.assertTrue(reach)
        prev = await self._call("raiva", "GET", f"battle/preview?pin={self.pins['raiva']}&key=tiro")
        self.assertNotIn("Ghost", json.dumps(prev))
        prev = await self._call("raiva", "GET", f"battle/preview?pin={self.pins['raiva']}&key=tiro&x=4&y=5")
        self.assertNotIn("Ghost", json.dumps(prev))
        # not mine
        await self._call("raiva", "GET", f"battle/reach?pin={self.pins['other']}", status=403)
        await self._call("raiva", "GET", f"battle/reach?pin={self.pins['ghost']}", status=400)

    async def test_bad_aim_is_a_clear_400(self):
        self._turn_of("raiva")
        pin = self.pins["raiva"]
        for query in ("x=4", "y=4", "x=a&y=1", "x=-1&y=1", "x=1.5&y=1", "x=12&y=0", "x=0&y=10", "x=99999999&y=0"):
            body = await self._call("raiva", "GET", f"battle/preview?pin={pin}&key=explosao&{query}", status=400)
            self.assertEqual(body["error"], "invalid", query)
            self.assertTrue(body["message"], query)
        for aim in ("a", [1, 2], {"x": 1}, {"x": "1", "y": 2}, {"x": 1.5, "y": 2}, {"x": True, "y": 2},
                    {"x": 12, "y": 0}, {"x": 0, "y": 10}, {"x": -1, "y": 0}):
            body = await self._call("raiva", "POST", "battle/attack", status=400,
                                    json={"pin_id": pin, "key": "explosao", "aim": aim})
            self.assertEqual(body["error"], "invalid", aim)
        self.assertEqual(self._pin("thug")["hp"], 10)

    async def test_review_focus_1_nothing_moves_when_refused(self):
        self._turn_of("other")
        before = self._pin("raiva")
        # out of turn: the logic only files a request for the GM (nothing moves)
        body = await self._call("raiva", "POST", "battle/move",
                                json={"pin_id": self.pins["raiva"], "x": 3, "y": 5})
        self.assertTrue(body["pending"])
        self.assertEqual((self._pin("raiva")["grid_x"], self._pin("raiva")["grid_y"]), (before["grid_x"], before["grid_y"]))
        # not my pin
        body = await self._call("raiva", "POST", "battle/move", status=403,
                                json={"pin_id": self.pins["other"], "x": 1, "y": 2})
        self.assertEqual(body["error"], "forbidden")
        # out of reach, on my own turn
        self._turn_of("raiva")
        body = await self._call("raiva", "POST", "battle/move", status=400,
                                json={"pin_id": self.pins["raiva"], "x": 11, "y": 9})
        self.assertTrue(body["message"])
        after = self._pin("raiva")
        self.assertEqual((after["grid_x"], after["grid_y"]), (before["grid_x"], before["grid_y"]))
        self.assertEqual(self._pin("other")["grid_x"], 1)
        await self._call("raiva", "POST", "battle/move", status=400, json={"pin_id": self.pins["raiva"], "x": "3", "y": 5})
        # a legal move works
        await self._call("raiva", "POST", "battle/move", json={"pin_id": self.pins["raiva"], "x": 3, "y": 5})
        self.assertEqual(self._pin("raiva")["grid_x"], 3)

    async def test_gm_tools_have_no_phone_route(self):
        for path in ("battle/door", "battle/session", "battle/pin", "battle/fog", "battle/tile"):
            resp = await self.client.post(f"{G}/{path}", headers={**API, "Authorization": f"Bearer {self.tokens['gm']}"},
                                          json={})
            self.assertIn(resp.status, (404, 405), path)

    async def test_reaction_flow_end_to_end(self):
        self.battle.npc_attack(self.pins["thug"], self.pins["raiva"], "Faca", "30", "4", self.gm)
        body = await self._call("raiva", "GET", "battle")
        reactions = body["pending"]["reactions"]
        self.assertEqual(len(reactions), 1, body["pending"])
        request_id = reactions[0]["request_id"] if "request_id" in reactions[0] else reactions[0]["id"]
        # the prompt carries no ACERTO and no damage: only who/what/options
        for key in ("acerto", "total", "dano"):
            self.assertNotIn(key, reactions[0], key)
        # not the defender
        await self._call("other", "POST", "battle/react", status=403,
                         json={"request_id": request_id, "reaction": "NENHUMA"})
        self.assertEqual((await self._call("other", "GET", "battle"))["pending"]["reactions"], [])
        result = await self._call("raiva", "POST", "battle/react",
                                  json={"request_id": request_id, "reaction": "NENHUMA"})
        self.assertIn("texto", result)
        after = await self._call("raiva", "GET", "battle")
        self.assertEqual(after["pending"]["reactions"], [])
        # reacting twice to the same attack: it was already answered
        again = await self._call("raiva", "POST", "battle/react", status=400,
                                 json={"request_id": request_id, "reaction": "NENHUMA"})
        self.assertEqual(again["error"], "invalid")

    async def test_player_cannot_type_the_strike_back_damage(self):
        # a sheetless pin: the PC asks the GM for the damage; a typed amount from a player is ignored
        self.battle.npc_attack(self.pins["thug"], self.pins["other"], "Faca", "30", "4", self.gm)
        request_id = (await self._call("other", "GET", "battle"))["pending"]["reactions"][0]["id"]
        hp = self._pin("thug")["hp"]
        body = await self._call("other", "POST", "battle/react", status=400,
                                json={"request_id": request_id, "reaction": "CONTRA", "counter_amount": 999})
        self.assertEqual(body["error"], "invalid")
        self.assertEqual(self._pin("thug")["hp"], hp)

    async def test_gm_battle_powers_are_refused(self):
        pin = self.pins["thug"]
        for method, path, payload in (
                ("POST", "battle/move", {"pin_id": pin, "x": 5, "y": 5}),
                ("POST", "battle/attack", {"pin_id": pin, "key": "tiro"}),
                ("POST", "battle/dash", {"pin_id": pin}),
                ("POST", "battle/react", {"request_id": 1, "reaction": "NENHUMA"}),
                ("POST", "battle/initiative", {"pin_id": pin}),
                ("POST", "battle/roll", {"pin_id": pin, "key": "tiro"}),
                ("POST", "battle/aura", {"pin_id": pin, "on": True}),
                ("POST", "battle/reforco", {"pin_id": pin}),
                ("POST", "battle/perk", {"pin_id": pin, "key": "x"}),
                ("GET", f"battle/reach?pin={pin}", None),
                ("GET", f"battle/preview?pin={pin}&key=tiro", None),
                ("GET", f"battle/perks?pin={pin}", None)):
            kwargs = {} if payload is None else {"json": payload}
            body = await self._call("gm", method, path, status=403, **kwargs)
            self.assertEqual(body["error"], "forbidden", path)
            self.assertIn("GM tool", body["message"], path)
        self.assertEqual((self._pin("thug")["grid_x"], self._pin("thug")["grid_y"]), (4, 5))

    async def test_roll_initiative_owner_and_non_owner(self):
        pin = self.pins["raiva"]
        await self._call("other", "POST", "battle/initiative", status=403, json={"pin_id": pin})
        await self._call("raiva", "POST", "battle/initiative", status=400, json={})
        # setUp rolled it through the PC path: a second roll is refused with the logic's message ...
        again = await self._call("raiva", "POST", "battle/initiative", status=400, json={"pin_id": pin})
        self.assertEqual(again["error"], "invalid")
        # ... and after the GM clears it, the owner's own roll works (exactly 200)
        with self.db.connect() as con:
            con.execute("UPDATE battle_pins SET initiative=NULL WHERE id=?", (pin,))
        self.assertTrue(await self._call("raiva", "POST", "battle/initiative", json={"pin_id": pin}))

    async def test_other_player_routes_are_checked_by_the_logic(self):
        pin = self.pins["raiva"]
        await self._call("other", "POST", "battle/roll", status=403, json={"pin_id": pin, "key": "tiro"})
        await self._call("other", "POST", "battle/dash", status=403, json={"pin_id": pin})
        await self._call("other", "GET", f"battle/perks?pin={pin}", status=403)
        await self._call("other", "POST", "battle/aura", status=400, json={"pin_id": pin})
        await self._call("raiva", "POST", "battle/save", status=400, json={"pin_id": pin})
        await self._call("raiva", "POST", "battle/react", status=400, json={"reaction": "ESQUIVA"})
        resp = await self._call("raiva", "GET", f"battle/perks?pin={pin}")
        self.assertIn("perks", resp)


if __name__ == "__main__":
    unittest.main()

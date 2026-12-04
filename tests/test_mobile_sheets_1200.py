"""12.x phones stage 3: the sheet (ficha) endpoints of the phone service (they call SheetService)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import base64
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from database import LSHDatabase  # noqa: E402
from fichas import SheetService  # noqa: E402
from mobile import API_LEVEL, MIN_API  # noqa: E402
from mobile import server  # noqa: E402
from mobile import sheets  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from mobile.sessions import SessionStore  # noqa: E402

ADMIN = "admin-token-for-tests"
API = {"X-LSH-API": "3"}
G = "/api/g/g1"
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64).decode("ascii")


class SheetTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # (sync: password hashing would trip asyncio's slow-callback warnings inside the loop)
        self.folder = tempfile.TemporaryDirectory()
        tmp = Path(self.folder.name)
        self.db = LSHDatabase(tmp / "x.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-000", rank="AGENTE", role="ADMIN",
                                      clearance=5)
        self.ana = self.db.create_user("ana", "Ana", "secure-password-111", rank="AGENTE",
                                       role="AGENT", clearance=2)
        self.bia = self.db.create_user("bia", "Bia", "secure-password-222", rank="AGENTE",
                                       role="AGENT", clearance=2)
        self.caio = self.db.create_user("caio", "Caio", "secure-password-333", rank="AGENTE",
                                        role="AGENT", clearance=2)
        logic = SheetService(self.db)
        logic.set_discord_id(self.ana, "111", self.gm)
        logic.set_discord_id(self.bia, "222", self.gm)
        self.ana_sheet = logic.create_sheet("Ana1", 2, 1, 1, 1, self.gm, owner_discord_id="111")
        self.bia_sheet = logic.create_sheet("Bia1", 1, 1, 2, 1, self.gm, owner_discord_id="222")
        self.sessions = SessionStore(tmp / "sessions.sqlite3")
        self.bus = EventBus()
        self.games = {"g1": server.GameBinding("g1", "Main game", "motus", self.db, "ready")}

    async def asyncSetUp(self):
        app = server.make_app(self.games, self.sessions, self.bus, lambda: [], "12.0.0-test", ADMIN)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.tokens = {}
        for name, password in (("gm", "secure-password-000"), ("ana", "secure-password-111"),
                               ("bia", "secure-password-222"), ("caio", "secure-password-333")):
            resp = await self.client.post(f"{G}/login", headers=API,
                                          json={"username": name, "password": password})
            self.assertEqual(resp.status, 200, await resp.text())
            self.tokens[name] = (await resp.json())["token"]

    async def asyncTearDown(self):
        await self.client.close()

    def tearDown(self):
        self.folder.cleanup()

    def _auth(self, who):
        return {**API, "Authorization": f"Bearer {self.tokens[who]}"}

    async def _call(self, who, method, path, status=200, **kwargs):
        headers = kwargs.pop("headers", None) or self._auth(who)
        resp = await self.client.request(method, f"{G}/{path}", headers=headers, **kwargs)
        text = await resp.text()
        self.assertEqual(resp.status, status, f"{method} {path}: {text[:300]}")
        return await resp.json() if text else None

    def _data(self, sheet_id):
        return SheetService(self.db).get_sheet(sheet_id, self.gm)["data"]

    # ------------------------------------------------------------------

    async def test_player_sees_own_sheets_only(self):
        body = await self._call("ana", "GET", "sheets")
        self.assertEqual([sheet["id"] for sheet in body["sheets"]], [self.ana_sheet])
        self.assertEqual(body["sheets"][0]["name"], "Ana1")
        self.assertTrue(body["sheets"][0]["editable"])
        self.assertIn("rules", body["sheets"][0])
        self.assertEqual(body["version"], SheetService(self.db).sheets_version())
        self.assertEqual(body["attribute_limit"], SheetService(self.db).attribute_limit())
        self.assertIs(body["discord_linked"], True)
        self.assertEqual(body["requests_waiting"], 0)
        gm = await self._call("gm", "GET", "sheets")
        self.assertEqual(sorted(sheet["id"] for sheet in gm["sheets"]), sorted([self.ana_sheet, self.bia_sheet]))
        self.assertEqual({sheet["name"]: sheet["owner_name"] for sheet in gm["sheets"]},
                         {"Ana1": "Ana", "Bia1": "Bia"})
        self.assertIs(gm["discord_linked"], False)            # (the GM has no Discord id here)
        caio = await self._call("caio", "GET", "sheets")
        self.assertEqual((caio["sheets"], caio["discord_linked"]), ([], False))
        # one sheet: the sheet, WHY THESE NUMBERS and no request
        one = await self._call("ana", "GET", f"sheets/{self.ana_sheet}")
        self.assertEqual((one["sheet"]["id"], one["sheet"]["name"]), (self.ana_sheet, "Ana1"))
        self.assertEqual(one["explain"], SheetService(self.db).explain(self.ana_sheet, self.ana))
        self.assertIsNone(one["my_request"])
        body = await self._call("ana", "GET", f"sheets/{self.bia_sheet}", status=403)
        self.assertEqual(body, {"error": "forbidden", "message": "That sheet belongs to someone else."})
        await self._call("gm", "GET", f"sheets/{self.bia_sheet}")

    async def test_player_update_is_a_request(self):
        result = (await self._call("ana", "POST", f"sheets/{self.ana_sheet}/update",
                                   json={"attributes": {"vigor": 3}}))["result"]
        self.assertIs(result["pending"], True)
        self.assertTrue(result["summary"])
        one = await self._call("ana", "GET", f"sheets/{self.ana_sheet}")
        self.assertEqual(one["sheet"]["data"]["atributos"]["vigor"], 2)         # (unchanged)
        self.assertEqual(one["my_request"]["id"], result["request_id"])
        self.assertEqual(one["my_request"]["summary"], result["summary"])
        # the GM sees it waiting (also in GET sheets), bia doesn't
        self.assertEqual((await self._call("gm", "GET", "sheets"))["requests_waiting"], 1)
        self.assertEqual((await self._call("ana", "GET", "sheets"))["requests_waiting"], 0)
        waiting = await self._call("gm", "GET", "sheet-requests")
        self.assertEqual([r["id"] for r in waiting["pending"]], [result["request_id"]])
        self.assertEqual(waiting["pending"][0]["requester_name"], "Ana")
        self.assertEqual((await self._call("bia", "GET", "sheet-requests"))["pending"], [])
        self.assertEqual([r["id"] for r in (await self._call("ana", "GET", "sheet-requests"))["pending"]],
                         [result["request_id"]])
        # only the GM decides
        body = await self._call("ana", "POST", f"sheet-requests/{result['request_id']}/decide", status=403,
                                json={"accept": True, "note": ""})
        self.assertEqual(body["error"], "forbidden")
        await self._call("gm", "POST", f"sheet-requests/{result['request_id']}/decide", status=204,
                         json={"accept": True, "note": "ok"})
        self.assertEqual(self._data(self.ana_sheet)["atributos"]["vigor"], 3)
        self.assertIsNone((await self._call("ana", "GET", f"sheets/{self.ana_sheet}"))["my_request"])
        body = await self._call("ana", "POST", f"sheet-requests/{result['request_id']}/cancel", status=400)
        self.assertEqual(body, {"error": "invalid", "message": "That request isn't waiting any more."})
        # a request taken back
        second = (await self._call("ana", "POST", f"sheets/{self.ana_sheet}/update",
                                   json={"powers": {"emissor": 1}}))["result"]
        self.assertIs(second["pending"], True)
        await self._call("ana", "POST", f"sheet-requests/{second['request_id']}/cancel", status=204)
        self.assertEqual((await self._call("gm", "GET", "sheet-requests"))["pending"], [])
        await self._call("gm", "POST", f"sheet-requests/{second['request_id']}/decide", status=400,
                         json={"accept": False, "note": ""})
        await self._call("gm", "POST", "sheet-requests/1/decide", status=400, json={"accept": "yes"})
        await self._call("gm", "POST", "sheet-requests/1/decide", status=400, json={"accept": True, "note": 5})
        # nothing changed: not a request
        same = (await self._call("ana", "POST", f"sheets/{self.ana_sheet}/update",
                                 json={"attributes": {"vigor": 3}}))["result"]
        self.assertEqual(same, {"request_id": None, "summary": "", "pending": False})

    async def test_update_gm_fields(self):
        # the GM: saved now, with the GM-only fields
        body = await self._call("gm", "POST", f"sheets/{self.ana_sheet}/update",
                                json={"attributes": {"vigor": 3}, "movement_bonus": 2,
                                      "resistance": {"fisico": 4}, "equipment": {"arma": "Faca"}})
        self.assertEqual(body, {"result": None})
        data = self._data(self.ana_sheet)
        self.assertEqual((data["atributos"]["vigor"], data["movimento_bonus"], data["resistencia"]["fisico"],
                          data["equipamentos"]["arma"]), (3, 2, 4, "Faca"))
        # a player's GM-only fields are ignored (the PC sends None for them), not refused
        flipped = "quantitativo" if data["dados"]["vigor"]["modo"] == "qualitativo" else "qualitativo"
        result = (await self._call("ana", "POST", f"sheets/{self.ana_sheet}/update",
                                   json={"modes": {"vigor": flipped}, "movement_bonus": 9,
                                         "resistance": {"fisico": 0}, "equipment": {"arma": "Bazuca"}}))["result"]
        self.assertIs(result["pending"], True)
        self.assertEqual(result["summary"], f"VIGOR rolls {flipped}")
        data = self._data(self.ana_sheet)
        self.assertEqual((data["movimento_bonus"], data["resistencia"]["fisico"], data["equipamentos"]["arma"]),
                         (2, 4, "Faca"))
        # custom dice go through the logic (a player's is a request)
        dice = {"soco": {"expr": "1d6", "modo": "quantitativo", "acerto": "1d20+2"}}
        await self._call("gm", "POST", f"sheets/{self.ana_sheet}/update", json={"custom_dice": dice})
        self.assertEqual(self._data(self.ana_sheet)["dados"]["custom"]["soco"]["acerto"], "1d20+2")
        body = await self._call("gm", "POST", f"sheets/{self.ana_sheet}/update", status=400,
                                json={"custom_dice": {"x": {"expr": "banana"}}})
        self.assertEqual(body["error"], "invalid")
        # (bia may not touch ana's sheet)
        await self._call("bia", "POST", f"sheets/{self.ana_sheet}/update", status=403,
                         json={"attributes": {"vigor": 1}})

    async def test_create_delete_principal_token(self):
        # a player's new ficha is a request; the GM's is made now (with its owner)
        result = (await self._call("ana", "POST", "sheets", json={
            "name": "Ana2", "vigor": 1, "tecnica": 1, "mente": 1, "nucleo": 1}))["result"]
        self.assertIs(result["pending"], True)
        made = (await self._call("gm", "POST", "sheets", json={
            "name": "Ana3", "vigor": 1, "tecnica": 1, "mente": 1, "nucleo": 1, "owner_discord_id": "111"}))
        self.assertIsInstance(made["result"], int)
        self.assertEqual(SheetService(self.db).get_sheet(made["result"], self.ana)["owner_discord_id"], "111")
        body = await self._call("caio", "POST", "sheets", status=400, json={
            "name": "Caio1", "vigor": 1, "tecnica": 1, "mente": 1, "nucleo": 1})
        self.assertIn("Link your Discord first", body["message"])
        await self._call("ana", "POST", "sheets", status=400, json={
            "name": ["x"], "vigor": 1, "tecnica": 1, "mente": 1, "nucleo": 1})
        # ★ PRINCIPAL
        await self._call("ana", "POST", f"sheets/{made['result']}/principal", status=204)
        self.assertTrue(self._data(made["result"])["principal"])
        self.assertFalse(self._data(self.ana_sheet)["principal"])
        await self._call("bia", "POST", f"sheets/{made['result']}/principal", status=403)
        # delete: a request for a player, now for the GM
        result = (await self._call("ana", "POST", f"sheets/{made['result']}/delete"))["result"]
        self.assertIs(result["pending"], True)
        self.assertEqual(self._data(made["result"])["principal"], True)          # (still there)
        self.assertEqual(await self._call("gm", "POST", f"sheets/{made['result']}/delete"), {"result": None})
        await self._call("gm", "GET", f"sheets/{made['result']}", status=400)
        # pin picture: its owner (or the GM), PNG / JPEG, "" removes it
        await self._call("ana", "POST", f"sheets/{self.ana_sheet}/token", status=204, json={"image_b64": PNG})
        tokens = SheetService(self.db).tokens([self.ana_sheet])
        self.assertEqual(tokens[self.ana_sheet]["image"], PNG)
        await self._call("bia", "POST", f"sheets/{self.ana_sheet}/token", status=403, json={"image_b64": PNG})
        await self._call("ana", "POST", f"sheets/{self.ana_sheet}/token", status=204, json={"image_b64": ""})
        self.assertEqual(SheetService(self.db).tokens([self.ana_sheet])[self.ana_sheet]["image"], "")

    async def test_token_body_limit(self):
        """The token route takes a picture as big as the logic allows (more than MAX_BODY),
        and no more (with or without a Content-Length)."""
        self.assertGreater(sheets.MAX_TOKEN_UPLOAD, server.MAX_BODY)
        self.assertGreaterEqual(sheets.MAX_TOKEN_UPLOAD, SheetService.MAX_TOKEN_BYTES + 1024)
        self.assertLess(sheets.MAX_TOKEN_UPLOAD, SheetService.MAX_TOKEN_BYTES + 256 * 1024)
        largest = PNG + "A" * (SheetService.MAX_TOKEN_BYTES - len(PNG))
        await self._call("ana", "POST", f"sheets/{self.ana_sheet}/token", status=204, json={"image_b64": largest})
        body = await self._call("ana", "POST", f"sheets/{self.ana_sheet}/token", status=400,
                                json={"image_b64": largest + "AAAA"})
        self.assertEqual(body["message"], "That picture is too big: pick a smaller one.")
        over = b'{"image_b64":"' + b"A" * (sheets.MAX_TOKEN_UPLOAD + 10) + b'"}'
        body = await self._call("ana", "POST", f"sheets/{self.ana_sheet}/token", status=413,
                                data=io.BytesIO(over), headers={**self._auth("ana"),
                                                                "Content-Type": "application/json"})
        self.assertEqual(body["error"], "too_large")

        async def chunks():
            yield over

        body = await self._call("ana", "POST", f"sheets/{self.ana_sheet}/token", status=413, data=chunks(),
                                headers={**self._auth("ana"), "Content-Type": "application/json"})
        self.assertEqual(body["error"], "too_large")
        # the other sheet routes keep the small limit
        await self._call("ana", "POST", f"sheets/{self.ana_sheet}/update", status=413,
                         json={"attributes": {"vigor": 2}, "pad": "x" * 100_000})

    async def test_adjust_and_roll(self):
        start = self._data(self.ana_sheet)
        body = await self._call("ana", "POST", f"sheets/{self.ana_sheet}/adjust", json={"vida": -3})
        self.assertEqual(body, {"vida_atual": start["vida_atual"] - 3,
                                "forca_vontade_atual": start["forca_vontade_atual"]})
        body = await self._call("ana", "POST", f"sheets/{self.ana_sheet}/adjust",
                                json={"vida": -1000, "vontade": 2})
        self.assertEqual(body, {"vida_atual": 0, "forca_vontade_atual": start["forca_vontade_atual"] + 2})
        self.assertEqual(self._data(self.ana_sheet)["vida_atual"], 0)
        await self._call("bia", "POST", f"sheets/{self.ana_sheet}/adjust", status=403, json={"vida": 1})
        # a roll: the logic's dict, and the event the PC queues for Discord
        roll = await self._call("ana", "POST", f"sheets/{self.ana_sheet}/roll", json={"key": "vigor"})
        for key in ("name", "label", "expr", "modo", "details", "total", "text"):
            self.assertIn(key, roll)
        self.assertEqual(roll["name"], "Ana1")
        self.assertIsInstance(roll["total"], int)
        with self.db.connect() as con:
            rows = con.execute("SELECT payload_json FROM battle_events WHERE kind='ROLL'").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertIn("Ana1", rows[0]["payload_json"])
        await self._call("bia", "POST", f"sheets/{self.ana_sheet}/roll", status=403, json={"key": "vigor"})
        body = await self._call("ana", "POST", f"sheets/{self.ana_sheet}/roll", status=400, json={"key": "nada"})
        self.assertEqual(body["message"], "That attribute or custom die does not exist.")
        await self._call("ana", "POST", f"sheets/{self.ana_sheet}/roll", status=400, json={"key": 5})
        await self._call("ana", "POST", f"sheets/{self.ana_sheet}/roll", status=400, json={})
        with self.db.connect() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) AS n FROM battle_events WHERE kind='ROLL'")
                             .fetchone()["n"], 1)

    async def test_validation(self):
        body = await self._call("ana", "POST", f"sheets/{self.ana_sheet}/update", status=400,
                                json={"attributes": {"forca": 3}})
        self.assertEqual(body, {"error": "invalid", "message": "Unknown attribute forca."})
        for bad in ({"attributes": [3]}, {"powers": 3}, {"custom_dice": [1]}, {"modes": "x"},
                    {"custom_dice": {"x": [1]}}):
            await self._call("ana", "POST", f"sheets/{self.ana_sheet}/update", status=400, json=bad)
        for bad in ({"equipment": "x"}, {"resistance": [1]}, {"movement_bonus": "2"},
                    {"equipment": {"apetrechos": 5}}):
            await self._call("gm", "POST", f"sheets/{self.ana_sheet}/update", status=400, json=bad)
        for bad in ({"vida": "abc"}, {"vida": 1.5}, {"vida": True}, {"vontade": None}, {"vida": 10 ** 30}):
            body = await self._call("ana", "POST", f"sheets/{self.ana_sheet}/adjust", status=400, json=bad)
            self.assertEqual(body["error"], "invalid")
        for path in ("sheets/abc", "sheets/0", "sheets/-1", "sheets/99999999999999999999"):
            body = await self._call("ana", "GET", path, status=400)
            self.assertEqual(body["error"], "invalid")
        body = await self._call("ana", "GET", "sheets/424242", status=400)
        self.assertEqual(body["message"], "Sheet not found.")
        await self._call("ana", "POST", "sheet-requests/abc/cancel", status=400)
        gif = base64.b64encode(b"GIF89a" + b"\x00" * 32).decode("ascii")
        body = await self._call("ana", "POST", f"sheets/{self.ana_sheet}/token", status=400, json={"image_b64": gif})
        self.assertEqual(body, {"error": "invalid", "message": "The pin picture must be a PNG or JPEG."})
        await self._call("ana", "POST", f"sheets/{self.ana_sheet}/token", status=400, json={"image_b64": 5})
        await self._call("ana", "POST", f"sheets/{self.ana_sheet}/token", status=400, json={})
        await self._call("ana", "POST", f"sheets/{self.ana_sheet}/update", status=400, data=b"[1]",
                         headers={**self._auth("ana"), "Content-Type": "application/json"})

    async def test_sheets_cached_per_binding(self):
        binding = self.games["g1"]
        self.assertIsNone(server.GameBinding("x", "x", "motus", None, "offline").sheets)
        first = sheets.sheets_for(binding)
        self.assertIs(sheets.sheets_for(binding), first)
        self.assertIs(binding.sheets, first)
        self.assertIs(first.db, self.db)
        self.assertIs(first.player_requests, True)

    async def test_api_level_current(self):
        self.assertGreaterEqual(API_LEVEL, 3)
        self.assertEqual(MIN_API, 1)
        for level in ("3", "2", "1"):                # (a stage-3 phone keeps working)
            resp = await self.client.get("/api/hello", headers={"X-LSH-API": level})
            self.assertEqual(resp.status, 200, level)
        body = await resp.json()
        self.assertEqual((body["api"], body["min_api"]), (API_LEVEL, MIN_API))
        resp = await self.client.get("/api/hello", headers={"X-LSH-API": str(API_LEVEL + 1)})
        self.assertEqual(resp.status, 426)
        self.assertEqual((await resp.json())["error"], "service_too_old")

    async def test_requires_session(self):
        routes = [("GET", "sheets"), ("GET", "sheets/1"), ("POST", "sheets"), ("POST", "sheets/1/update"),
                  ("POST", "sheets/1/adjust"), ("POST", "sheets/1/roll"), ("POST", "sheets/1/principal"),
                  ("POST", "sheets/1/delete"), ("POST", "sheets/1/token"), ("GET", "sheet-requests"),
                  ("POST", "sheet-requests/1/cancel"), ("POST", "sheet-requests/1/decide")]
        for method, path in routes:
            body = await self._call(None, method, path, status=401, headers=API)
            self.assertEqual(body["error"], "unauthorized", path)
            body = await self._call(None, method, path, status=401,
                                    headers={**API, "Authorization": "Bearer nope"})
            self.assertEqual(body["error"], "unauthorized", path)


if __name__ == "__main__":
    unittest.main()

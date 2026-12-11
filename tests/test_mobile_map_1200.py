"""12.x phones stage 5: the operations map, map actions, action log, operation join / leave and
squads endpoints of the phone service (they call OperationService with the signed-in user's id,
as the PC OPERATIONS MAP / OPERATIONS / SQUADS screens do)."""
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

import map_rules  # noqa: E402
from database import LSHDatabase  # noqa: E402
from operations import OperationService  # noqa: E402
from mobile import API_LEVEL, MIN_API  # noqa: E402
from mobile import map as mobile_map  # noqa: E402
from mobile import server  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from mobile.routes import jsonable  # noqa: E402
from mobile.sessions import SessionStore  # noqa: E402

ADMIN = "admin-token-for-tests"
API = {"X-LSH-API": str(API_LEVEL)}
G = "/api/g/g1"
SECRET = "Covert depot of the Black Hand"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff" + b"\x01" * 64


class MapEndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._missions = patch.object(OperationService, "require_mission", False)
        self._missions.start()
        self.folder = tempfile.TemporaryDirectory()
        tmp = Path(self.folder.name)
        self.db = db = LSHDatabase(tmp / "x.sqlite3")
        self.gm = db.create_user("gm", "GM", "secure-password-000", rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = db.create_user("ana", "Ana", "secure-password-111", rank="AGENTE", role="AGENT", clearance=4)
        self.bia = db.create_user("bia", "Bia", "secure-password-222", rank="AGENTE", role="AGENT", clearance=2)
        self.caio = db.create_user("caio", "Caio", "secure-password-333", rank="AGENTE", role="AGENT",
                                   clearance=2)
        self.ops = ops = OperationService(db)
        ops.save_settings({"government_interventions_per_operation": 0}, self.gm)
        self.base = ops.create_plot("Base", [(10, 10), (30, 10), (30, 30), (10, 30)], self.gm)
        self.north = ops.create_plot("North", [(30, 10), (50, 10), (50, 30), (30, 30)], self.gm)
        self.east = ops.create_plot("East", [(50, 10), (70, 10), (70, 30), (50, 30)], self.gm)
        ops.set_owner(self.base, "LSH", self.gm)
        ops.set_owner(self.east, "ENEMY", self.gm)
        self.mission = ops.create_mission(self.north, "Galpão", "Recover the crate.", "MEDIUM", "Armed men",
                                          "Two", "Seen at night", "Weapons", "LOW", self.gm)
        ops.create_mission(self.east, SECRET, "Hidden.", "HIGH", "Unknown", "All", "None", "None", "LOW", self.gm)
        self.operation = ops.start_operation("Friday", [self.ana, self.bia], self.gm)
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
        self._missions.stop()

    def _auth(self, who):
        return {**API, "Authorization": f"Bearer {self.tokens[who]}"}

    async def _call(self, who, method, path, status=200, **kwargs):
        headers = kwargs.pop("headers", None) or self._auth(who)
        resp = await self.client.request(method, f"{G}/{path}", headers=headers, **kwargs)
        text = await resp.text()
        self.assertEqual(resp.status, status, f"{method} {path}: {text[:300]}")
        return json.loads(text) if text else None

    def _bp(self, user):
        return {int(row["id"]): int(row["balance"]) for row in self.ops.point_balances()}.get(user, 0)

    def _actions(self):
        with self.db.connect() as con:
            return int(con.execute("SELECT COUNT(*) FROM operation_actions").fetchone()[0])

    async def _act(self, who, status=200, **payload):
        return await self._call(who, "POST", "map/action", status=status, json=payload)

    # ------------------------------------------------------------ GET map
    async def test_map_is_what_the_logic_gives_the_viewer(self):
        body = await self._call("ana", "GET", "map")
        self.assertEqual(set(body), {"plots", "balances", "operation", "online", "image_stamp", "actions",
                                     "manual_recon"})
        self.assertEqual(body["plots"], jsonable(self.ops.list_plots(include_unrevealed=False, viewer_id=self.ana)))
        self.assertEqual(body["balances"], jsonable(self.ops.point_balances(self.ana)))
        self.assertEqual(body["operation"], jsonable(self.ops.active_operation(self.ana)))
        self.assertTrue(body["operation"]["present"])
        self.assertEqual(body["actions"], self.ops.map_actions(self.ana))
        self.assertEqual(body["image_stamp"], "")
        self.assertEqual(body["online"], sorted(self.ops.online_user_ids(stale_after=25)))
        self.assertEqual(body["manual_recon"], {"available": False, "reason": "SELECT_PLOT",
                                                "text": "Select a plot", "plot_id": None})
        json.dumps(body)

    async def test_manual_recon_availability_for_the_selected_plot(self):
        body = await self._call("ana", "GET", f"map?plot={self.north}")
        self.assertEqual(body["manual_recon"], {"available": True, "reason": "AVAILABLE",
                                                "text": map_rules.MANUAL_RECON_REASONS["AVAILABLE"],
                                                "plot_id": self.north})
        body = await self._call("ana", "GET", f"map?plot={self.east}")
        self.assertEqual((body["manual_recon"]["reason"], body["manual_recon"]["text"]),
                         ("PLOT_UNAVAILABLE", "Plot must border LSH territory"))
        for bad in ("abc", "-1", "0", "1" * 30):
            await self._call("ana", "GET", f"map?plot={bad}", status=400)

    async def test_fog_of_war_two_players(self):
        """Review Focus 1: an unrevealed plot shows only what list_plots gives that player."""
        for who in ("ana", "caio"):
            body = await self._call(who, "GET", "map")
            self.assertNotIn(SECRET, json.dumps(body), who)
            self.assertNotIn("ENEMY", json.dumps(body["plots"]), who)   # East looks NEUTRAL before a recon
            east = next(plot for plot in body["plots"] if plot["id"] == self.east)
            self.assertEqual((east["owner"], east["actual_owner"]), ("NEUTRAL", "NEUTRAL"))
            self.assertNotIn("intervention_plot_id", east)
        # Ana reveals the enemy plots (attendee, 1 BP): she sees East's owner, Caio (not attending) doesn't.
        body = await self._act("ana", action="recon_enemy")
        self.assertEqual(body["result"]["faction"], "ENEMY")
        ana = await self._call("ana", "GET", "map")
        self.assertEqual(next(p for p in ana["plots"] if p["id"] == self.east)["owner"], "ENEMY")
        caio = await self._call("caio", "GET", "map")
        self.assertEqual(caio["plots"], jsonable(self.ops.list_plots(include_unrevealed=False,
                                                                     viewer_id=self.caio)))
        east = next(p for p in caio["plots"] if p["id"] == self.east)
        self.assertEqual((east["owner"], east["actual_owner"]), ("NEUTRAL", "NEUTRAL"))
        self.assertNotIn(SECRET, json.dumps(caio))
        self.assertNotIn("ENEMY", json.dumps([caio["plots"], caio["operation"]]))
        # Caio is no attendee: the operation as a non-attendee sees it (no title, no attendees).
        self.assertEqual(caio["operation"], {"id": self.operation, "title": None, "status": "ACTIVE",
                                             "attendees": [], "system_mission": None, "present": False})

    async def test_gm_on_the_phone_sees_the_player_view(self):
        body = await self._call("gm", "GET", "map")
        self.assertEqual(body["plots"], jsonable(self.ops.list_plots(include_unrevealed=False, viewer_id=self.gm)))
        self.assertNotIn(SECRET, json.dumps(body["plots"]))
        self.assertEqual(body["actions"], self.ops.map_actions(self.gm))

    # ------------------------------------------------------------ map image
    async def test_map_image_by_stamp(self):
        self.assertEqual(await self._call("ana", "GET", "map/image"), {"stamp": ""})
        self.assertEqual(await self._call("ana", "GET", "map/image?stamp=x"), {"stamp": ""})
        stamp = self.ops.set_map_image(self.gm, PNG)
        body = await self._call("ana", "GET", "map/image")
        self.assertEqual(body, {"stamp": stamp, "image_b64": base64.b64encode(PNG).decode("ascii"),
                                "mime": "image/png"})
        self.assertEqual(await self._call("ana", "GET", f"map/image?stamp={stamp}"),
                         {"unchanged": True, "stamp": stamp})
        self.assertEqual((await self._call("ana", "GET", "map"))["image_stamp"], stamp)
        newer = self.ops.set_map_image(self.gm, JPEG)
        body = await self._call("ana", "GET", f"map/image?stamp={stamp}")
        self.assertEqual((body["stamp"], base64.b64decode(body["image_b64"]), body["mime"]),
                         (newer, JPEG, "image/jpeg"))

    # ------------------------------------------------------------ actions
    async def test_refused_without_bp_operation_or_attendance(self):
        """Review Focus 2: the logic's message, nothing spent."""
        await self._act("ana", action="manual_recon", plot_id=self.north)       # spends Ana's 1 BP
        self.assertEqual(self._bp(self.ana), 0)
        spent = self._actions()
        body = await self._act("ana", status=400, action="conquer", plot_id=self.north)
        self.assertEqual(body, {"error": "invalid",
                                "message": "Complete the reconned mission before conquering this plot."})
        self.assertEqual(self._actions(), spent)
        self.ops.complete_mission(self.north, self.gm, True)
        spent = self._actions()
        body = await self._act("ana", status=400, action="conquer", plot_id=self.north)
        self.assertEqual(body, {"error": "invalid", "message": "Conquer costs 1 base point(s); your balance is too low."})
        self.assertEqual((self._bp(self.ana), self._actions()), (0, spent))
        # Not an attendee (the logic's PermissionError -> 403 with its text).
        before = self._bp(self.bia)
        body = await self._act("caio", status=403, action="recon_enemy")
        self.assertEqual(body, {"error": "forbidden",
                                "message": "Only players marked present for the active operation may act."})
        self.assertEqual((self._bp(self.caio), self._bp(self.bia), self._actions()), (0, before, spent))
        # No active operation.
        self.ops.close_operation(self.gm)
        body = await self._act("bia", status=400, action="recon_enemy")
        self.assertEqual(body, {"error": "invalid", "message": "An administrator must start an operation first."})
        self.assertEqual(self._actions(), spent)

    async def test_action_shape_and_refused_gm_tools(self):
        for payload in ({}, {"action": "fly"}, {"action": 3}, {"action": "conquer"},
                        {"action": "conquer", "plot_id": "2"}, {"action": "defend", "plot_id": self.base},
                        {"action": "defend", "plot_id": self.base, "success": "yes"}):
            body = await self._act("ana", status=400, **payload)
            self.assertEqual(body["error"], "invalid", payload)
        body = await self._act("ana", status=400, action="conquer")
        self.assertEqual(body["message"], "Select a plot before performing this action.")
        for who in ("ana", "gm"):
            body = await self._act(who, status=403, action="complete_mission", plot_id=self.north)
            self.assertEqual(body["error"], "forbidden")
        self.assertEqual((await self._act("ana", status=403, action="complete_mission", plot_id=self.north))["message"],
                         map_rules.COMPLETE_MISSION_REASON)
        body = await self._act("gm", status=403, action="recon_enemy", npc_id=1)
        self.assertEqual(body["error"], "forbidden")
        self.assertEqual((self._bp(self.ana), self._actions()), (1, 0))
        with self.db.connect() as con:
            self.assertIsNone(con.execute("SELECT completed_at FROM map_missions WHERE id=?",
                                          (self.mission,)).fetchone()["completed_at"])

    async def test_conquest_is_announced_once_with_the_pc_arguments(self):
        """Review Focus 3."""
        self.ops.complete_mission(self.north, self.gm, True)
        seen = next(p for p in self.ops.list_plots(include_unrevealed=False, viewer_id=self.ana)
                    if p["id"] == self.north)
        with patch.object(OperationService, "announce_capture", autospec=True, return_value=True) as hook:
            body = await self._act("ana", action="conquer", plot_id=self.north)
        self.assertEqual(hook.call_count, 1)
        _self, result, plot_before, actor = hook.call_args.args
        self.assertEqual(result, {"success": True, "cost": 1, "owner": "LSH", "plot_id": self.north,
                                  "name": "Galpão"})
        self.assertEqual(plot_before, dict(seen, id=self.north))
        self.assertEqual(actor, self.ana)
        self.assertTrue(callable(hook.call_args.kwargs["on_error"]))
        self.assertEqual(body, {"result": jsonable(result), "announced": True})
        self.assertEqual(self._bp(self.ana), 0)
        # EXTRACT afterwards (Bia still has her BP); no announcement.
        with patch.object(OperationService, "announce_capture", autospec=True) as hook:
            body = await self._act("bia", action="extract", plot_id=self.north)
        hook.assert_not_called()
        self.assertTrue(body["result"]["success"])
        self.assertFalse(body["announced"])

    async def test_conquest_posts_the_capture_and_a_failed_webhook_does_not_fail_it(self):
        self.ops.complete_mission(self.north, self.gm, True)
        with patch("discord_webhooks.send_capture", side_effect=RuntimeError("webhook down")) as send, \
                self.assertLogs("lsh.mobile.map", "WARNING"):
            body = await self._act("ana", action="conquer", plot_id=self.north)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args, ("Galpão", True))
        self.assertEqual(send.call_args.kwargs["plot_id"], self.north)
        self.assertTrue(body["result"]["success"])
        self.assertFalse(body["announced"])
        north = next(p for p in self.ops.list_plots() if p["id"] == self.north)
        self.assertEqual(north["owner"], "LSH")
        # A refused conquest posts nothing (East's mission isn't completed).
        with patch("discord_webhooks.send_capture", return_value=True) as send:
            await self._act("bia", status=400, action="conquer", plot_id=self.east)
        send.assert_not_called()
        self.assertEqual(self._bp(self.bia), 1)

    async def test_announce_on_error_logs(self):
        self.ops.complete_mission(self.north, self.gm, True)
        with patch("discord_webhooks.send_capture", return_value=True) as send:
            body = await self._act("ana", action="conquer", plot_id=self.north)
        self.assertTrue(body["announced"])
        with self.assertLogs("lsh.mobile.map", "WARNING") as logged:
            send.call_args.kwargs["on_error"]("HTTP 500")
        self.assertIn("HTTP 500", logged.output[0])

    async def test_defend_sends_the_answer_and_faction_recons(self):
        self.ops.set_owner(self.north, "LSH", self.gm)
        body = await self._act("ana", action="defend", plot_id=self.north, success=False)
        self.assertEqual((body["result"]["success"], body["result"]["owner"]), (False, "LSH"))
        self.assertFalse(body["announced"])
        with self.db.connect() as con:
            row = con.execute("SELECT action, details FROM operation_actions ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual((row["action"], row["details"]), ("DEFEND", "result=FAILED; owner_before=LSH"))
        body = await self._act("bia", status=400, action="recon_government")
        self.assertEqual(body["message"], "No government plots exist to reveal.")

    async def test_manual_recon_spends_and_is_once_per_operation(self):
        body = await self._act("ana", action="manual_recon", plot_id=self.north)
        self.assertEqual(set(body), {"result", "announced"})
        self.assertEqual(self._bp(self.ana), 0)
        with self.db.connect() as con:
            row = con.execute("SELECT action, user_id, plot_id FROM operation_actions").fetchone()
        self.assertEqual((row["action"], row["user_id"], row["plot_id"]), ("MANUAL_RECON", self.ana, self.north))
        state = (await self._call("bia", "GET", f"map?plot={self.north}"))["manual_recon"]
        self.assertEqual((state["available"], state["reason"], state["text"]),
                         (False, "USED", "Already used this operation"))
        body = await self._act("bia", status=400, action="manual_recon", plot_id=self.north)
        self.assertIn("already been reconned", body["message"])
        self.assertEqual(self._bp(self.bia), 1)

    # ------------------------------------------------------------ history
    async def test_action_log_for_attendees_and_the_gm(self):
        await self._act("ana", action="recon_enemy")
        body = await self._call("ana", "GET", "map/history")
        self.assertTrue(body["visible"])
        self.assertEqual(body["entries"], jsonable(self.ops.action_history(60)))
        self.assertEqual(body["entries"][0]["action"], "FACTION_RECON")
        self.assertTrue((await self._call("gm", "GET", "map/history"))["visible"])
        body = await self._call("caio", "GET", "map/history")
        self.assertEqual(body, {"visible": False, "entries": [],
                                "message": "Join the running operation to see its action log."})

    # ------------------------------------------------------------ operation join / leave
    async def test_operation_join_and_leave(self):
        await self._call("caio", "POST", "operation/join", status=204,
                         json={"operation_id": self.operation, "text": "Let me in"})
        body = await self._call("caio", "POST", "operation/join", status=400,
                                json={"operation_id": self.operation, "text": "Again"})
        self.assertEqual(body["message"], "You already have a pending request for this operation.")
        pending = self.ops.pending_operation_requests(self.gm)
        self.assertEqual([(int(r["user_id"]), r["request_text"]) for r in pending], [(self.caio, "Let me in")])
        body = await self._call("ana", "POST", "operation/join", status=400,
                                json={"operation_id": self.operation, "text": "x"})
        self.assertIn("already participating", body["message"])
        for payload in ({}, {"operation_id": self.operation}, {"operation_id": "1", "text": "x"},
                        {"operation_id": self.operation, "text": 5}):
            await self._call("bia", "POST", "operation/join", status=400, json=payload)
        await self._call("ana", "POST", "operation/leave", status=204)
        body = await self._call("ana", "POST", "operation/leave", status=400)
        self.assertEqual(body["message"], "You are not participating in the active operation.")
        self.assertFalse((await self._call("ana", "GET", "map"))["operation"]["present"])
        body = await self._act("ana", status=403, action="recon_enemy")
        self.assertEqual(body["error"], "forbidden")

    # ------------------------------------------------------------ squads
    async def test_squads_flow(self):
        self.assertEqual(await self._call("ana", "GET", "squads"), {"squads": []})
        body = await self._call("bia", "POST", "squads", status=403,
                                json={"name": "Alpha", "member_ids": [self.ana], "leader_id": self.ana})
        self.assertEqual(body["message"], "Creating squads requires clearance level 4 or higher.")
        body = await self._call("ana", "POST", "squads",
                                json={"name": "Alpha", "member_ids": [self.bia], "leader_id": self.ana})
        squad = body["id"]
        rows = await self._call("ana", "GET", "squads")
        self.assertEqual(rows, {"squads": jsonable(self.ops.squads(self.ana))})
        self.assertEqual((rows["squads"][0]["name"], rows["squads"][0]["member_count"],
                          rows["squads"][0]["is_member"]), ("Alpha", 2, 1))
        self.assertEqual((await self._call("caio", "GET", "squads"))["squads"][0]["is_member"], 0)
        body = await self._call("ana", "POST", "squads", status=400,
                                json={"name": "alpha", "member_ids": [], "leader_id": self.ana})
        self.assertEqual(body["message"], 'A squad named "alpha" already exists.')
        # Caio asks to join; Bia (member, not creator/leader) can't review; Ana accepts.
        await self._call("caio", "POST", f"squads/{squad}/join", status=204, json={"text": "Me too"})
        body = await self._call("caio", "POST", f"squads/{squad}/join", status=400, json={"text": "Again"})
        self.assertEqual(body["message"], "You already have a pending request for this squad.")
        self.assertEqual(await self._call("bia", "GET", "squads/requests"), {"requests": []})
        requests = (await self._call("ana", "GET", "squads/requests"))["requests"]
        self.assertEqual(requests, jsonable(self.ops.pending_squad_requests(self.ana)))
        self.assertEqual((requests[0]["display_name"], requests[0]["request_text"], requests[0]["squad_name"]),
                         ("Caio", "Me too", "Alpha"))
        rid = requests[0]["id"]
        body = await self._call("bia", "POST", f"squads/requests/{rid}", status=403, json={"accept": True})
        self.assertEqual(body["error"], "forbidden")
        await self._call("ana", "POST", f"squads/requests/{rid}", status=400, json={"accept": "yes"})
        await self._call("ana", "POST", f"squads/requests/{rid}", status=204, json={"accept": True})
        self.assertEqual((await self._call("caio", "GET", "squads"))["squads"][0]["is_member"], 1)
        body = await self._call("ana", "POST", f"squads/requests/{rid}", status=400, json={"accept": True})
        self.assertEqual(body["message"], "Pending squad request not found.")
        # Bad shapes.
        for payload in ({"name": 3, "member_ids": [], "leader_id": self.ana},
                        {"name": "B", "member_ids": "x", "leader_id": self.ana},
                        {"name": "B", "member_ids": [self.bia], "leader_id": "1"}):
            await self._call("ana", "POST", "squads", status=400, json=payload)
        await self._call("caio", "POST", "squads/abc/join", status=400, json={"text": "x"})
        await self._call("caio", "POST", "squads/999/join", status=400, json={"text": "x"})
        await self._call("ana", "POST", "squads/requests/abc", status=400, json={"accept": True})

    # ------------------------------------------------------------ service
    def test_one_operation_service_per_binding(self):
        binding = self.games["g1"]
        from mobile.chat import operations_for
        self.assertIs(operations_for(binding), operations_for(binding))
        self.assertTrue(hasattr(mobile_map, "add_map_routes"))

    async def test_api_level_five(self):
        self.assertGreaterEqual(API_LEVEL, 5)
        self.assertEqual(MIN_API, 1)
        for level in ("5", "4", "3", "2", "1"):
            resp = await self.client.get("/api/hello", headers={"X-LSH-API": level})
            self.assertEqual(resp.status, 200, level)
        self.assertEqual(((await resp.json())["api"], (await resp.json())["min_api"]), (API_LEVEL, 1))
        resp = await self.client.get("/api/hello", headers={"X-LSH-API": str(API_LEVEL + 1)})
        self.assertEqual(resp.status, 426)

    async def test_requires_session(self):
        routes = [("GET", "map"), ("GET", "map/image"), ("POST", "map/action"), ("GET", "map/history"),
                  ("POST", "operation/join"), ("POST", "operation/leave"), ("GET", "squads"),
                  ("POST", "squads"), ("POST", "squads/1/join"), ("GET", "squads/requests"),
                  ("POST", "squads/requests/1")]
        for method, path in routes:
            body = await self._call(None, method, path, status=401, headers=API)
            self.assertEqual(body["error"], "unauthorized", path)
            body = await self._call(None, method, path, status=401,
                                    headers={**API, "Authorization": "Bearer nope"})
            self.assertEqual(body["error"], "unauthorized", path)


if __name__ == "__main__":
    unittest.main()

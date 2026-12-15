"""11.x phones stage 7b-3: the GM's map, operation and campaign endpoints of the phone service (gm/map/*,
gm/operation/*, gm/campaign/*, audit).

Discord posts go to fake senders (never a real webhook URL).
On PostgreSQL: ``python tests/pg_gm_map_1214.py`` (a throwaway PG 18 cluster on port 54329)."""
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

from database import LSHDatabase  # noqa: E402
from operations import OperationService  # noqa: E402
from mobile import API_LEVEL, MIN_API  # noqa: E402
from mobile import gm_map, live, server  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from mobile.sessions import SessionStore  # noqa: E402

ADMIN = "admin-token-for-tests"
API = {"X-LSH-API": str(API_LEVEL)}
P = "/api/g/g1"
G = f"{P}/gm"
ADMIN_ONLY = "Administrator privileges are required."
PLOT_GONE = "That territory is no longer on the map."
REQUEST_GONE = "That request was already answered."
MISSION_GONE = "That mission is no longer in the bank."
ENEMY_GONE = "That enemy is no longer in the register."
PASSWORDS = {"gm": "secure-password-000", "ana": "secure-password-111", "mgr": "secure-password-222",
             "out": "secure-password-333", "c3": "secure-password-444", "c2": "secure-password-555"}
SQUARE = [[100, 100], [200, 100], [200, 200], [100, 200]]
NEXT = [[200, 100], [300, 100], [300, 200], [200, 200]]
FAR = [[600, 400], [700, 400], [700, 500], [600, 500]]
PNG = b"\x89PNG\r\n\x1a\n"


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append(args)
        return True


def make_database(path):
    return LSHDatabase(path)


class GmMapMixin:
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
        self.c3 = db.create_user("c3", "Clear3", PASSWORDS["c3"], rank="AGENTE", clearance=3)
        self.c2 = db.create_user("c2", "Clear2", PASSWORDS["c2"], rank="AGENTE", clearance=2)
        self.ops = ops = OperationService(db)
        self.p1 = ops.create_plot("Alpha", SQUARE, self.gm)
        self.p2 = ops.create_plot("Beta", NEXT, self.gm)
        self.p3 = ops.create_plot("Gamma", FAR, self.gm)
        ops.set_owner(self.p1, "LSH", self.gm)
        ops.save_settings({"government_interventions_per_operation": 0}, self.gm)   # (no Government plots)
        self.op = ops.start_operation("Op", [self.ana], self.gm)
        self.sessions = SessionStore(tmp / "sessions.sqlite3")
        self.bus = EventBus()
        self.games = {"g1": server.GameBinding("g1", "Main game", "motus", self.db, "ready")}
        self.capture = Fake()
        self.briefing = Fake()
        self._senders = [patch.object(gm_map, "capture_sender", self.capture),
                         patch.object(gm_map, "briefing_sender", self.briefing)]
        for found in self._senders:
            found.start()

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
        for found in self._senders:
            found.stop()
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

    def plot(self, plot_id):
        return next(p for p in self.ops.list_plots(True, self.gm) if p["id"] == plot_id)

    # ------------------------------------------------------------ access
    def test_api_level_eleven(self):
        self.assertEqual((API_LEVEL, MIN_API), (11, 1))

    async def test_hello_says_api_11(self):
        resp = await self.client.get("/api/hello", headers=API)
        self.assertEqual((await resp.json())["api"], 11)

    def _routes(self):
        p = self.p1
        return [("GET", "map"), ("GET", "map/player-view"), ("POST", "map/plots"), ("GET", f"map/plots/{p}"),
                ("PUT", f"map/plots/{p}/boundary"), ("PUT", f"map/plots/{p}/style"),
                ("PUT", f"map/plots/{p}/owner"), ("PUT", f"map/plots/{p}/neighbours"),
                ("DELETE", f"map/plots/{p}"), ("POST", f"map/plots/{p}/action"),
                ("POST", f"map/plots/{p}/restore"), ("POST", "map/colors"), ("DELETE", "map/colors/1"),
                ("PUT", "map/image"), ("GET", "operation"), ("POST", "operation/start"),
                ("POST", "operation/close"), ("POST", "operation/requests/1"), ("GET", "campaign"),
                ("PUT", "campaign/settings"), ("PUT", "campaign/npc-points"), ("POST", "campaign/government"),
                ("GET", "campaign/bank"), ("GET", "campaign/bank/form"), ("POST", "campaign/bank"),
                ("PUT", "campaign/bank/1"), ("DELETE", "campaign/bank/1"), ("GET", "campaign/enemies"),
                ("POST", "campaign/enemies"), ("DELETE", "campaign/enemies/1")]

    async def test_every_route_needs_a_session(self):
        for method, path in self._routes() + [("GET", "audit")]:
            base = P if path == "audit" else G
            resp = await self.client.request(method, f"{base}/{path}", headers=API,
                                             json={} if method in ("POST", "PUT") else None)
            self.assertEqual(resp.status, 401, f"{method} {path}")

    async def test_non_gms_are_refused_before_the_body_is_read(self):
        before = (self.plot(self.p1), self.plot(self.p2), len(self.ops.mission_bank()), self.ops.settings())
        for who in ("ana", "mgr", "c3"):
            for method, path in self._routes():
                kwargs = {"data": b"{not json"} if method in ("POST", "PUT") else {}
                found = await self.call(who, method, path, 403, **kwargs)
                self.assertEqual(found["message"], ADMIN_ONLY, f"{who} {method} {path}")
        after = (self.plot(self.p1), self.plot(self.p2), len(self.ops.mission_bank()), self.ops.settings())
        self.assertEqual(before, after)
        self.assertEqual(self.ops.active_operation()["id"], self.op)

    async def test_audit_follows_its_own_rule(self):
        self.ops.add_saved_color("Pink", "#FF69B4", self.gm)
        for who in ("ana", "c2", "out"):
            found = await self.call(who, "GET", "audit", 403, base=P)
            self.assertIn("clearance level 3", found["message"])
        gm = await self.call("gm", "GET", "audit", base=P)
        c3 = await self.call("c3", "GET", "audit", base=P)
        self.assertEqual(len(gm["rows"]), len(gm["lines"]))
        self.assertEqual(gm["text"], "\n".join(gm["lines"]))
        self.assertLessEqual(len(gm["rows"]), 100)
        self.assertLessEqual(len(c3["rows"]), len(gm["rows"]))
        one = await self.call("gm", "GET", "audit?limit=1", base=P)
        self.assertEqual(len(one["rows"]), min(1, len(gm["rows"])))
        await self.call("gm", "GET", "audit?limit=x", 400, base=P)

    # ------------------------------------------------------------ the GM map
    async def test_gm_map_shows_real_owners_and_player_route_is_unchanged(self):
        self.ops.set_owner(self.p3, "ENEMY", self.gm)
        found = await self.gm_call("GET", "map")
        by_id = {p["id"]: p for p in found["plots"]}
        self.assertEqual(set(by_id), {self.p1, self.p2, self.p3})
        self.assertEqual(by_id[self.p3]["actual_owner"], "ENEMY")
        self.assertEqual(found["map"], {"width": 1374, "height": 831})
        self.assertEqual(found["next_plot_name"], "1")
        self.assertIn("LSH", found["owner_colors"])
        self.assertEqual(found["operation"]["id"], self.op)
        for plot in found["plots"]:
            self.assertIn("players_see", plot)
        before = await self.call("ana", "GET", "map", base=P)
        view = await self.gm_call("GET", "map/player-view")
        self.assertEqual(view["viewer"], "Ana")
        self.assertEqual(view["viewer_id"], self.ana)
        mine = self.ops.list_plots(include_unrevealed=False, viewer_id=self.ana)
        self.assertEqual([p["id"] for p in view["plots"]], [p["id"] for p in mine])
        self.assertEqual(await self.call("ana", "GET", "map", base=P), before)

    async def test_plot_detail_and_uniform_missing_plot(self):
        found = await self.gm_call("GET", f"map/plots/{self.p1}")
        self.assertEqual(found["plot"]["name"], "Alpha")
        self.assertEqual(found["snapshot"]["owner"], "LSH")
        self.assertEqual(found["neighbours"], [])
        keys = [item["key"] for item in found["menu"]]
        self.assertIn("rename", keys)
        self.assertIn("owner:ENEMY", keys)
        self.assertTrue(found["style_form"]["color_editable"])
        self.assertTrue(found["gm_action_needs_npc"])           # (the GM does not attend)
        self.assertEqual(found["conquest_name_default"], "Alpha")
        self.assertIsInstance(found["npcs"], list)
        gone = await self.gm_call("GET", "map/plots/99999", 400)
        self.assertEqual(gone["message"], PLOT_GONE)
        for method, path, body in (("PUT", "boundary", {"points": SQUARE}), ("PUT", "style", {"name": "x"}),
                                   ("PUT", "owner", {"owner": "LSH"}), ("PUT", "neighbours", {"ids": []}),
                                   ("DELETE", "", None), ("POST", "action", {"action": "extract", "npc_id": 1}),
                                   ("POST", "restore", {"snapshot": {"name": "x", "polygon": SQUARE}})):
            found = await self.gm_call(method, f"map/plots/99999/{path}".rstrip("/"), 400,
                                       **({"json": body} if body is not None else {}))
            self.assertEqual(found["message"], PLOT_GONE, f"{method} {path}")

    async def test_menu_flags_say_when_a_capture_posts_and_who_must_act(self):
        mine = {item["key"]: item for item in (await self.gm_call("GET", f"map/plots/{self.p1}"))["menu"]}
        self.assertFalse(mine["owner:LSH"]["announce_applies"])         # (already LSH)
        self.assertTrue(mine["owner:ENEMY"]["announce_applies"])        # (LSH loses it)
        other = {item["key"]: item for item in (await self.gm_call("GET", f"map/plots/{self.p2}"))["menu"]}
        self.assertTrue(other["owner:LSH"]["announce_applies"])         # (LSH gains it)
        self.assertFalse(other["owner:ENEMY"]["announce_applies"])
        self.assertNotIn("announce_applies", other["rename"])
        actions = [item for key, item in other.items() if key.startswith("action:")]
        self.assertTrue(actions)
        for item in actions:                                            # (the GM does not attend)
            self.assertEqual(item["needs_npc"], item["key"] != "action:complete_mission", item["key"])
            self.assertTrue(item["choose_npc"], item["key"])
        from app.mobile import gm_map                                   # (the GM attends: the NPC box is still offered)
        for item in gm_map.menu_flags([{"key": "action:conquer"}, {"key": "action:extract"}], {}, False):
            self.assertFalse(item["needs_npc"])
            self.assertTrue(item["choose_npc"], item["key"])

    async def test_create_boundary_and_polygon_input(self):
        made = await self.gm_call("POST", "map/plots", json={"points": [[10, 10], [60, 10], [60, 60]]})
        self.assertIsNone(made["snapshot"])
        self.assertEqual(self.plot(made["id"])["name"], "1")
        for bad in ([[1, 1], [2, 2]], [[0, 0], [5000, 0], [5000, 5000]], "x", [[1, 1, 1]] * 3, [[True, 1]] * 3):
            await self.gm_call("POST", "map/plots", 400, json={"points": bad})
        found = await self.gm_call("PUT", f"map/plots/{made['id']}/boundary", json={"points": SQUARE[:3]})
        self.assertEqual(found["snapshot"]["polygon"], [[10.0, 10.0], [60.0, 10.0], [60.0, 60.0]])
        self.assertEqual(self.plot(made["id"])["polygon"], [[100.0, 100.0], [200.0, 100.0], [200.0, 200.0]])
        out = await self.gm_call("PUT", f"map/plots/{made['id']}/boundary", 400,
                                 json={"points": [[0, 0], [2000, 0], [0, 100]]})
        self.assertIn("outside the map", out["message"])

    async def test_style_omitted_color_is_kept_and_empty_clears(self):
        await self.gm_call("PUT", f"map/plots/{self.p1}/style", json={"name": "Alpha", "color": "#FF69B4"})
        self.assertEqual(self.plot(self.p1)["custom_color"], "#FF69B4")
        found = await self.gm_call("PUT", f"map/plots/{self.p1}/style", json={"name": "Alpha 2"})
        self.assertEqual(found["snapshot"]["custom_color"], "#FF69B4")
        row = self.plot(self.p1)
        self.assertEqual((row["name"], row["custom_color"]), ("Alpha 2", "#FF69B4"))
        await self.gm_call("PUT", f"map/plots/{self.p1}/style", json={"color": "#00FF00"})
        self.assertEqual(self.plot(self.p1)["name"], "Alpha 2")
        await self.gm_call("PUT", f"map/plots/{self.p1}/style", json={"color": ""})
        self.assertFalse(self.plot(self.p1)["custom_color"])
        bad = await self.gm_call("PUT", f"map/plots/{self.p1}/style", 400, json={"color": "pink"})
        self.assertIn("hex color", bad["message"])
        await self.gm_call("PUT", f"map/plots/{self.p1}/style", 400, json={"name": " "})
        await self.gm_call("PUT", f"map/plots/{self.p1}/style", 400, json={"name": 5})
        # a colour on a plot that LSH does not hold is dropped (as the PC)
        await self.gm_call("PUT", f"map/plots/{self.p2}/style", json={"color": "#00FF00"})
        self.assertFalse(self.plot(self.p2)["custom_color"])

    async def test_style_omitted_fields_are_resolved_in_the_same_save(self):
        import campaign_gm
        real = campaign_gm._gm_plot

        def pc_edits_meanwhile(ops, actor_id, plot):
            found = real(ops, actor_id, plot)               # (the route's own read ...)
            ops.update_plot_details(self.p1, "Renamed on PC", "#112233", self.gm)   # (... then the PC saves)
            return found
        with patch.object(campaign_gm, "_gm_plot", pc_edits_meanwhile):
            await self.gm_call("PUT", f"map/plots/{self.p1}/style", json={"color": "#00FF00"})
        self.assertEqual(self.plot(self.p1)["name"], "Renamed on PC")        # (omitted name: the NEW stored one)
        with patch.object(campaign_gm, "_gm_plot", pc_edits_meanwhile):
            await self.gm_call("PUT", f"map/plots/{self.p1}/style", json={"name": "Mine"})
        row = self.plot(self.p1)
        self.assertEqual((row["name"], row["custom_color"]), ("Mine", "#112233"))   # (omitted colour: the NEW one)
        self.ops.update_plot_details(self.p1, None, None, self.gm)           # (the logic: None keeps both)
        self.assertEqual(self.plot(self.p1)["name"], "Mine")

    async def test_owner_announcement_only_when_asked_and_when_it_applies(self):
        found = await self.gm_call("PUT", f"map/plots/{self.p2}/owner", json={"owner": "lsh", "announce": True})
        self.assertEqual((found["owner"], found["announced"], found["announce_applies"]), ("LSH", True, True))
        self.assertEqual(found["snapshot"]["owner"], "NEUTRAL")
        self.assertEqual(len(self.capture.calls), 1)
        self.assertEqual(self.plot(self.p2)["owner"], "LSH")
        await self.gm_call("PUT", f"map/plots/{self.p3}/owner", json={"owner": "ENEMY", "announce": True})
        self.assertEqual(len(self.capture.calls), 1)            # (the rule: LSH gained or lost it)
        await self.gm_call("PUT", f"map/plots/{self.p2}/owner", json={"owner": "ENEMY"})
        self.assertEqual(len(self.capture.calls), 1)            # (announce not asked)
        await self.gm_call("PUT", f"map/plots/{self.p2}/owner", 400, json={"owner": "MARS"})
        await self.gm_call("PUT", f"map/plots/{self.p2}/owner", 400, json={"owner": "LSH", "announce": "yes"})

    async def test_neighbours_delete_and_undo(self):
        found = await self.gm_call("PUT", f"map/plots/{self.p1}/neighbours", json={"ids": [self.p3]})
        self.assertEqual((found["added"], found["removed"]), ([self.p3], []))
        self.assertEqual((await self.gm_call("GET", f"map/plots/{self.p1}"))["neighbours"], [self.p3])
        found = await self.gm_call("PUT", f"map/plots/{self.p1}/neighbours", json={"ids": [self.p2]})
        self.assertEqual((found["added"], found["removed"]), ([self.p2], [self.p3]))
        bad = await self.gm_call("PUT", f"map/plots/{self.p1}/neighbours", 400, json={"ids": [self.p1]})
        self.assertIn("own neighbor", bad["message"])
        await self.gm_call("PUT", f"map/plots/{self.p1}/neighbours", 400, json={"ids": [99999]})
        self.assertEqual((await self.gm_call("GET", f"map/plots/{self.p1}"))["neighbours"], [self.p2])
        # undo of an owner change, and of a deletion's snapshot onto a new plot
        change = await self.gm_call("PUT", f"map/plots/{self.p1}/owner", json={"owner": "ENEMY"})
        undone = await self.gm_call("POST", f"map/plots/{self.p1}/restore", json={"snapshot": change["snapshot"]})
        self.assertEqual(undone["changed"], ["owner"])
        self.assertEqual(self.plot(self.p1)["owner"], "LSH")
        self.assertEqual(undone["snapshot"]["owner"], "ENEMY")
        again = await self.gm_call("POST", f"map/plots/{self.p1}/restore", json={"snapshot": change["snapshot"]})
        self.assertEqual(again["changed"], [])                  # (only what differs)
        await self.gm_call("POST", f"map/plots/{self.p1}/restore", 400, json={"snapshot": "x"})
        deleted = await self.gm_call("DELETE", f"map/plots/{self.p3}")
        self.assertEqual(deleted["snapshot"]["name"], "Gamma")
        gone = await self.gm_call("POST", f"map/plots/{self.p3}/restore", 400, json={"snapshot": deleted["snapshot"]})
        self.assertEqual(gone["message"], PLOT_GONE)
        await self.gm_call("GET", f"map/plots/{self.p3}", 400)

    async def test_gm_action_needs_an_npc_and_posts_a_conquest_once(self):
        found = await self.gm_call("POST", f"map/plots/{self.p2}/action", 400, json={"action": "conquer"})
        self.assertIn("Pick an NPC", found["message"])

        await self.gm_call("POST", f"map/plots/{self.p2}/action", 400, json={"action": "defend", "npc_id": 1})
        await self.gm_call("POST", f"map/plots/{self.p2}/action", 400, json={"action": "fly"})
        await self.gm_call("PUT", "campaign/npc-points", json={"name": "Rex", "balance": 9})
        npc = next(n["id"] for n in self.ops.npc_point_balances() if n["name"] == "Rex")
        # (the conquest rules are the logic's, tested there; here the route's post and snapshot)
        with patch.object(OperationService, "perform_territory_action",
                          return_value={"plot_id": self.p2, "name": "Beta", "success": True}) as conquer:
            found = await self.gm_call("POST", f"map/plots/{self.p2}/action",
                                       json={"action": "conquer", "npc_id": npc, "announce": True})
            self.assertEqual(conquer.call_args.args[2], "CONQUER")
        self.assertTrue(found["announced"])
        self.assertEqual(found["snapshot"]["owner"], "NEUTRAL")
        self.assertEqual(len(self.capture.calls), 1)
        with patch.object(OperationService, "perform_territory_action", return_value={"plot_id": self.p2}):
            found = await self.gm_call("POST", f"map/plots/{self.p2}/action",
                                       json={"action": "conquer", "npc_id": npc})
        self.assertFalse(found["announced"])
        self.assertEqual(len(self.capture.calls), 1)
        await self.gm_call("POST", f"map/plots/{self.p1}/action", 400,
                           json={"action": "defend", "npc_id": npc})      # (success must be sent)
        recon = await self.gm_call("POST", f"map/plots/{self.p2}/action", 400,
                                   json={"action": "recon_government", "npc_id": npc})
        self.assertIn("No government plots", recon["message"])      # (the logic's answer; no plot needed)

    async def test_colors(self):
        found = await self.gm_call("POST", "map/colors", json={"name": "Pink", "color": "#ff69b4"})
        self.assertEqual(found["recoloured_plots"], 0)
        palette = (await self.gm_call("GET", f"map/plots/{self.p1}"))["style_form"]["palette"]
        self.assertEqual([c["hex_color"] for c in palette], ["#FF69B4"])
        await self.gm_call("POST", "map/colors", 400, json={"name": "Bad", "color": "pink"})
        found = await self.gm_call("DELETE", f"map/colors/{palette[0]['id']}")
        self.assertEqual(found["reset_plots"], 0)
        await self.gm_call("DELETE", f"map/colors/{palette[0]['id']}", 400)

    async def test_map_image_big_body_and_limit(self):
        image = PNG + b"\x00" * (100 * 1024)
        found = await self.gm_call("PUT", "map/image", json={"image_b64": base64.b64encode(image).decode()})
        self.assertEqual(found["stamp"], self.ops.map_image_stamp())
        self.assertEqual(self.ops.map_image(), image)
        got = await self.call("ana", "GET", "map/image", base=P)
        self.assertEqual(got["stamp"], found["stamp"])
        huge = PNG + b"\x00" * (8 * 1024 * 1024)
        found = await self.gm_call("PUT", "map/image", 400, json={"image_b64": base64.b64encode(huge).decode()})
        self.assertIn("too large", found["message"])
        self.assertEqual(self.ops.map_image(), image)
        await self.gm_call("PUT", "map/image", 400, json={"image_b64": base64.b64encode(b"nope").decode()})
        await self.gm_call("PUT", "map/image", 400, json={"image_b64": "!!!"})
        await self.gm_call("PUT", "map/image", 400, json={})

    # ------------------------------------------------------------ operations
    async def test_operation_form_start_close_and_briefing_once(self):
        found = await self.gm_call("GET", "operation")
        self.assertEqual(found["operation"]["id"], self.op)
        blocker = "Close the active operation before starting another."
        self.assertEqual(found["form"]["blocker"], blocker)          # (shown before the form)
        blocked = await self.gm_call("POST", "operation/start", 400, json={"title": "Two", "user_ids": [self.ana]})
        self.assertIn("Close the active operation", blocked["message"])
        self.assertEqual(self.briefing.calls, [])
        await self.gm_call("POST", "operation/close", 204)
        await self.gm_call("POST", "operation/close", 400)
        self.ops.create_bank_mission("Docks", "Raid", "LOW", actor_id=self.gm)
        form = (await self.gm_call("GET", "operation"))["form"]
        self.assertIsNone(form["blocker"])
        self.assertIn(self.ana, [u["id"] for u in form["users"]])
        self.assertEqual(form["leaders"][0]["kind"], "none")
        started = await self.gm_call("POST", "operation/start", json={
            "title": "Two", "user_ids": [self.ana, self.out], "leader_kind": "player", "leader_id": self.ana})
        self.assertTrue(started["posted"])
        self.assertEqual(len(self.briefing.calls), 1)
        self.assertEqual(self.briefing.calls[0][0], "operation_briefing")
        self.assertEqual(self.ops.active_operation()["title"], "Two")
        again = await self.gm_call("POST", "operation/start", 400, json={"values": {"title": "Three"}})
        self.assertIn("Close the active operation", again["message"])
        self.assertEqual(len(self.briefing.calls), 1)
        for bad in ({"title": 5}, {"title": "x", "leader_kind": "king"}, {"title": "x", "leader_kind": "npc"},
                    {"title": "x", "user_ids": "all"}):
            await self.gm_call("POST", "operation/start", 400, json=bad)

    async def test_join_requests(self):
        self.ops.request_to_join_operation(self.op, self.out, "let me in")
        found = await self.gm_call("GET", "operation")
        self.assertEqual([r["request_text"] for r in found["requests"]], ["let me in"])
        rid = found["requests"][0]["id"]
        await self.gm_call("POST", f"operation/requests/{rid}", 400, json={"approve": "yes"})
        await self.gm_call("POST", f"operation/requests/{rid}", 204, json={"approve": True})
        self.assertIn(self.out, [int(a["id"]) for a in self.ops.active_operation()["attendees"]])
        gone = await self.gm_call("POST", f"operation/requests/{rid}", 400, json={"approve": False})
        self.assertEqual(gone["message"], REQUEST_GONE)
        gone = await self.gm_call("POST", "operation/requests/99999", 400, json={"approve": True})
        self.assertEqual(gone["message"], REQUEST_GONE)

    # ------------------------------------------------------------ campaign
    async def test_settings_only_sent_keys_change(self):
        found = await self.gm_call("GET", "campaign")
        rows = {r["key"]: r for r in found["settings"]}
        self.assertNotIn("manual_recon_cost", rows)
        self.assertEqual(found["npc_points_max"], 1_000_000)
        key = "conquer_cost"
        other = {k: v["value"] for k, v in rows.items() if k != key}
        new = rows[key]["min"] + 1
        out = await self.gm_call("PUT", "campaign/settings", json={key: new})
        self.assertEqual({r["key"]: r["value"] for r in out["settings"]}[key], new)
        self.assertEqual({k: v for k, v in self.ops.settings().items() if k in other}, other)
        for bad in ({}, {"nope": 1}, {"manual_recon_cost": 3}, {key: "3"}, {key: True}, {key: 10 ** 9}):
            await self.gm_call("PUT", "campaign/settings", 400, json=bad)

    async def test_npc_points_and_government(self):
        await self.gm_call("PUT", "campaign/npc-points", json={"name": "Rex", "balance": 12})
        found = await self.gm_call("GET", "campaign")
        self.assertEqual([(n["name"], n["balance"]) for n in found["npc_points"]], [("Rex", 12)])
        for bad in ({"name": "Rex", "balance": 1_000_001}, {"name": "Rex", "balance": -1},
                    {"name": "Rex", "balance": "5"}, {"name": "", "balance": 1}):
            await self.gm_call("PUT", "campaign/npc-points", 400, json=bad)
        found = await self.gm_call("POST", "campaign/government")
        self.assertIsInstance(found["plots"], list)
        await self.gm_call("POST", "operation/close", 204)
        found = await self.gm_call("POST", "campaign/government", 400)
        self.assertIn("Start an operation", found["message"])

    async def test_mission_bank(self):
        enemy = (await self.gm_call("POST", "campaign/enemies", json={"name": "Thug", "category": "ARMED"}))["id"]
        new = await self.gm_call("POST", "campaign/bank", json={
            "title": "Docks", "description": "Raid", "danger": "HIGH", "enemy_ids": [enemy]})
        mid = new["id"]
        listing = await self.gm_call("GET", "campaign/bank")
        self.assertEqual([(m["id"], m["status"]) for m in listing["missions"]], [(mid, "AVAILABLE")])
        form = await self.gm_call("GET", f"campaign/bank/form?id={mid}")
        self.assertEqual([e["checked"] for e in form["enemies"]], [True])
        self.assertEqual(next(f for f in form["fields"] if f["key"] == "danger")["value"], "HIGH")
        blank = await self.gm_call("GET", "campaign/bank/form")
        self.assertIsNone(blank["mission_id"])
        await self.gm_call("PUT", f"campaign/bank/{mid}", json={"title": "Docks 2"})
        row = self.ops.bank_mission_details(mid)
        self.assertEqual((row["title"], row["description"], row["danger"]), ("Docks 2", "Raid", "HIGH"))
        self.assertIn("Thug", row["enemy_entries_json"])        # (enemies untouched: enemy_ids not sent)
        await self.gm_call("PUT", f"campaign/bank/{mid}", json={"enemy_ids": []})
        self.assertEqual(self.ops.bank_mission_details(mid)["enemy_entries_json"], "[]")
        await self.gm_call("POST", "campaign/bank", 400, json={"title": "No briefing"})
        await self.gm_call("POST", "campaign/bank", 400, json={"title": "x", "description": "y", "bogus": "1"})
        await self.gm_call("PUT", f"campaign/bank/{mid}", 400, json={"danger": 3})
        await self.gm_call("DELETE", f"campaign/bank/{mid}", 204)
        for method, path, kwargs in (("PUT", f"campaign/bank/{mid}", {"json": {"title": "x"}}),
                                     ("DELETE", f"campaign/bank/{mid}", {}),
                                     ("GET", f"campaign/bank/form?id={mid}", {})):
            gone = await self.gm_call(method, path, 400, **kwargs)
            self.assertEqual(gone["message"], MISSION_GONE, f"{method} {path}")

    async def test_enemy_register(self):
        made = await self.gm_call("POST", "campaign/enemies", json={"name": "Thug", "category": "ARMED",
                                                                    "equipment": "bat"})
        found = await self.gm_call("GET", "campaign/enemies")
        self.assertIn("ARMED", found["categories"])
        self.assertEqual([(e["id"], e["name"]) for e in found["enemies"]], [(made["id"], "Thug")])
        await self.gm_call("POST", "campaign/enemies", 400, json={"name": "Bad", "category": "DRAGON"})
        await self.gm_call("POST", "campaign/enemies", 400, json={"name": ""})
        await self.gm_call("DELETE", f"campaign/enemies/{made['id']}", 204)
        gone = await self.gm_call("DELETE", f"campaign/enemies/{made['id']}", 400)
        self.assertEqual(gone["message"], ENEMY_GONE)

    # ------------------------------------------------------------ events
    def test_map_changes_reach_the_watcher(self):
        watcher = live.GameWatcher("g1", self.db, EventBus())
        watcher.prime()
        self.assertEqual([e for e in watcher.poll_once() if e[0] == "map"], [])
        self.ops.set_owner(self.p2, "ENEMY", self.gm)
        self.assertEqual(len([e for e in watcher.poll_once() if e[0] == "map"]), 1)
        self.ops.request_to_join_operation(self.op, self.out, "hi")
        self.assertEqual(len([e for e in watcher.poll_once() if e[0] == "map"]), 1)
        self.ops.save_settings({"conquer_cost": 2}, self.gm)
        self.assertEqual(len([e for e in watcher.poll_once() if e[0] == "map"]), 1)


class SqliteGmMapTests(GmMapMixin, unittest.IsolatedAsyncioTestCase):
    pass


if __name__ == "__main__":
    unittest.main()

"""12.x phones stage 7b-1: the GM endpoints of the phone service (people and economy) and the
watcher's users event. They call the PC's logic as the signed-in user; the logic decides who may.

On PostgreSQL: ``python tests/pg_gm_1201.py`` (a throwaway PG 18 cluster on port 54329, disk guard)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

import gm_forms  # noqa: E402
import inventory  # noqa: E402
from database import LSHDatabase  # noqa: E402
from fichas import SheetService  # noqa: E402
from inventory import InventoryService  # noqa: E402
from operations import OperationService  # noqa: E402
from research import ResearchService  # noqa: E402
from mobile import API_LEVEL, MIN_API  # noqa: E402
from mobile import live  # noqa: E402
from mobile import server  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from mobile.sessions import SessionStore  # noqa: E402

ADMIN = "admin-token-for-tests"
API = {"X-LSH-API": str(API_LEVEL)}
G = "/api/g/g1"
PASSWORDS = {"gm": "secure-password-000", "ana": "secure-password-111", "mgr": "secure-password-222",
             "gm2": "secure-password-333"}
SECRETS = tuple(PASSWORDS.values()) + ("a-long-password-1", "another-long-pass-9", "very-secret-password-77")
UNAVAILABLE = "That account is no longer available."
ADMIN_ONLY = "Administrator privileges are required."


def make_database(path):
    return LSHDatabase(path)


class Fixture:
    """The game: a GM, a second GM, a clearance-4 manager (AGENTE ESPECIAL), a player and their ficha."""

    def build(self, db):
        self.db = db
        self.gm = db.create_user("gm", "GM", PASSWORDS["gm"], rank="AGENTE", role="ADMIN", clearance=5)
        self.gm2 = db.create_user("gm2", "GM Two", PASSWORDS["gm2"], rank="AGENTE", role="ADMIN", clearance=5)
        self.mgr = db.create_user("mgr", "Manager", PASSWORDS["mgr"], rank="AGENTE", role="AGENT",
                                  clearance=4, credit_grade="AGENTE ESPECIAL")
        self.ana = db.create_user("ana", "Ana", PASSWORDS["ana"], rank="AGENTE", role="AGENT",
                                  clearance=2, credit_grade="AGENTE")
        sheets = SheetService(db)
        sheets.set_discord_id(self.ana, "111", self.gm)
        self.sheet = sheets.create_sheet("Ana1", 2, 1, 1, 1, self.gm, owner_discord_id="111")
        sheets.set_principal(self.sheet, self.ana)
        self.ops = OperationService(db)
        self.inv = InventoryService(db)
        self.kit = self.inv.save_item_type(self.gm, "Kit", "CONSUMIVEL", spec={"uso": {"vida": "1"}})
        self.ops.adjust_economy(self.ana, "RESOURCES", 100, "Grant", self.gm)


class GmEndpointMixin:
    """The endpoint tests, on whichever database ``make_db`` gives."""

    def make_db(self, tmp):
        return make_database(tmp / "x.sqlite3")

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        tmp = Path(self.folder.name)
        self.fx = Fixture()
        self.fx.build(self.make_db(tmp))
        self.db = self.fx.db
        self.sessions = SessionStore(tmp / "sessions.sqlite3")
        self.bus = EventBus()
        self.games = {"g1": server.GameBinding("g1", "Main game", "motus", self.db, "ready")}

    async def asyncSetUp(self):
        app = server.make_app(self.games, self.sessions, self.bus, lambda: [], "12.0.0-test", ADMIN)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.tokens = {}
        for name in ("gm", "gm2", "mgr", "ana"):
            self.tokens[name] = await self._login(name)

    async def _login(self, name, password=None):
        resp = await self.client.post(f"{G}/login", headers=API, json={
            "username": name, "password": password or PASSWORDS[name], "device": f"{name}-phone"})
        self.assertEqual(resp.status, 200, await resp.text())
        return (await resp.json())["token"]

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
        # Review Focus 2: no answer of a gm/* route carries a password, its hash or a password field
        # (the PC's own refusal text "Password must contain at least 10 characters." is not a field)
        self.assertNotIn("password_", text.lower(), f"{method} {path} leaked: {text[:200]}")
        found = json.loads(text) if text else None
        self._no_password_keys(found, f"{method} {path}")
        for secret in SECRETS:
            self.assertNotIn(secret, text, f"{method} {path} echoed a password")
        return found

    def _no_password_keys(self, value, where):
        if isinstance(value, dict):
            for key, item in value.items():
                self.assertNotIn("password", key.lower(), f"{where}: field {key}")
                self._no_password_keys(item, where)
        elif isinstance(value, list):
            for item in value:
                self._no_password_keys(item, where)

    def _user(self, uid):
        return self.db.get_user(uid)

    NEW = {"username": "newbie", "display_name": "Newbie", "password": "a-long-password-1", "rank": "AGENTE",
           "credit_grade": "RECRUTA", "division": "", "clearance": 1, "role": "AGENT"}
    EDIT = {"display_name": "Ana Edited", "rank": "AGENTE", "credit_grade": "AGENTE", "division": "CONQUISTA",
            "clearance": 3, "role": "AGENT"}

    # ------------------------------------------------------------ the menu, Review Focus 1 and 3
    async def test_menu_and_who_gets_in(self):
        self.assertEqual(await self._call("gm", "GET", "gm"), {
            "is_admin": True, "can_manage_users": True, "pending": {"sheet_requests": 0, "squad_requests": 0}})
        mgr = await self._call("mgr", "GET", "gm")
        self.assertEqual((mgr["is_admin"], mgr["can_manage_users"]), (False, True))
        body = await self._call("ana", "GET", "gm", status=403)
        self.assertEqual(body["message"], gm_forms.MANAGER_REQUIRED)
        users = (await self._call("mgr", "GET", "gm/users"))["users"]
        self.assertEqual([u["username"] for u in users], ["gm", "gm2", "mgr", "ana"])
        self.assertNotIn("password_hash", users[0])
        await self._call("ana", "GET", "gm/users", status=403)

    async def test_pending_counts_for_the_gm(self):
        body = await self._call("gm", "GET", "gm")
        self.assertEqual(body["pending"], {"sheet_requests": 0, "squad_requests": 0})

    async def test_admin_routes_refuse_agents_and_managers(self):
        item = {"name": "X", "description": "", "category": "UTILIDADES", "tier": 1, "active": True,
                "resource_cost": 1, "data_cost": 0, "durability_ops": 0, "uses": 0, "icon": ""}
        calls = [
            ("GET", f"gm/users/{self.fx.ana}/phones", {}), ("POST", "gm/phones/1/revoke", {}),
            ("GET", "gm/economy", {}), ("POST", "gm/economy/adjust", {"json": {
                "user_id": self.fx.ana, "currency": "DATA", "amount": 5, "reason": "x"}}),
            ("GET", f"gm/economy/{self.fx.ana}/history", {}),
            ("GET", "gm/arsenal", {}), ("POST", "gm/arsenal/items", {"json": item}),
            ("PUT", "gm/arsenal/items/1", {"json": item}), ("DELETE", "gm/arsenal/items/1", {}),
            ("PUT", "gm/arsenal/tier-grade", {"json": {"tier": 1, "required_grade": "AGENTE"}}),
            ("PUT", "gm/arsenal/grade-limit", {"json": {"credit_grade": "AGENTE", "tier": 1, "max_items": 3}}),
            ("GET", "gm/item-types", {}),
            ("POST", "gm/item-types", {"json": {"name": "Z", "kind": "CONSUMIVEL", "spec": {}}}),
            ("PUT", f"gm/item-types/{self.fx.kit}", {"json": {"name": "Z", "kind": "CONSUMIVEL", "spec": {}}}),
            ("DELETE", f"gm/item-types/{self.fx.kit}", {}),
            ("POST", f"gm/sheets/{self.fx.sheet}/give", {"json": {"type_id": self.fx.kit, "quantity": 1}}),
            ("POST", "gm/inventory/1/remove", {"json": {"quantity": 1}}),
            ("GET", "gm/research", {}), ("GET", "gm/research/form", {}),
            ("POST", "gm/research/grant", {"json": {"user_id": self.fx.ana, "node_key": "bio"}}),
            ("POST", "gm/research/revoke", {"json": {"user_id": self.fx.ana, "node_key": "bio"}}),
            ("PUT", "gm/research/nodes/bio", {"json": {"name": "N", "effect": "", "data_cost": 1}}),
        ]
        self.arsenal_before = len(self.fx.ops.arsenal_items(include_inactive=True))
        self.types_before = len(self.fx.inv.item_types(self.fx.gm))
        for who in ("ana", "mgr"):
            for method, path, kwargs in calls:
                body = await self._call(who, method, path, status=403, **kwargs)
                self.assertEqual(body["message"], ADMIN_ONLY, (who, method, path))
        # nothing changed
        self.assertEqual(self.fx.ops.economy_balances(self.fx.ana)["resources_balance"], 100)
        self.assertEqual(len(self.fx.ops.arsenal_items(include_inactive=True)), self.arsenal_before)
        self.assertEqual(len(self.fx.inv.item_types(self.fx.gm)), self.types_before)
        self.assertEqual(self.fx.inv.inventory(self.fx.sheet, self.fx.gm)["items"], [])

    # ------------------------------------------------------------ users
    async def test_user_form(self):
        form = await self._call("gm", "GET", "gm/users/form")
        self.assertEqual(form, json.loads(json.dumps(gm_forms.user_form(dict(self._user(self.fx.gm))))))
        edit = await self._call("mgr", "GET", "gm/users/form", params={"target": str(self.fx.ana)})
        self.assertEqual(edit["defaults"]["display_name"], "Ana")
        self.assertEqual(edit["roles"], ["AGENT"])
        body = await self._call("mgr", "GET", "gm/users/form", status=403, params={"target": "99999"})
        self.assertEqual(body["message"], UNAVAILABLE)
        await self._call("mgr", "GET", "gm/users/form", status=400, params={"target": "x"})
        await self._call("ana", "GET", "gm/users/form", status=403)

    async def test_create_and_edit_and_password_never_comes_back(self):
        made = await self._call("gm", "POST", "gm/users", json=self.NEW)
        row = self._user(made["id"])
        self.assertEqual((row["username"], row["clearance"], row["role"]), ("newbie", 1, "AGENT"))
        self.assertIsNotNone(self.db.authenticate("newbie", "a-long-password-1"))
        await self._call("gm", "POST", "gm/users", status=400, json=self.NEW)               # (taken)
        await self._call("gm", "POST", "gm/users", status=400, json={**self.NEW, "username": "x", "password": "short"})
        await self._call("gm", "POST", "gm/users", status=400, json={**self.NEW, "username": "y", "clearance": "2"})
        await self._call("gm", "POST", "gm/users", status=400, json={**self.NEW, "username": "z", "password": 5})
        await self._call("gm", "PUT", f"gm/users/{self.fx.ana}", status=204, json=self.EDIT)
        row = self._user(self.fx.ana)
        self.assertEqual((row["display_name"], row["clearance"], row["division"]), ("Ana Edited", 3, "CONQUISTA"))
        self.assertIsNotNone(self.db.authenticate("ana", "secure-password-111"))     # (blank password keeps it)
        await self._call("gm", "PUT", f"gm/users/{self.fx.ana}", status=204,
                         json={**self.EDIT, "password": "another-long-pass-9"})
        self.assertIsNone(self.db.authenticate("ana", "secure-password-111"))
        self.assertIsNotNone(self.db.authenticate("ana", "another-long-pass-9"))

    async def test_a_blank_or_missing_password_is_the_pcs_400_not_a_500(self):
        for change in ({"password": ""}, {"password": "short"}):
            body = await self._call("gm", "POST", "gm/users", status=400, json={**self.NEW, **change})
            self.assertEqual(body["message"], "Password must contain at least 10 characters.")
        without = {k: v for k, v in self.NEW.items() if k != "password"}
        body = await self._call("gm", "POST", "gm/users", status=400, json=without)
        self.assertEqual(body["message"], "Password must contain at least 10 characters.")
        self.assertIsNone(self.db.authenticate("newbie", ""))
        # (an edit with a blank password keeps the old one: covered in the create / edit test)

    async def test_an_agent_cannot_write_users_and_is_refused_before_the_body(self):
        for method, path, kwargs in (("POST", "gm/users", {"json": self.NEW}),
                                     ("PUT", f"gm/users/{self.fx.mgr}", {"json": self.EDIT}),
                                     ("POST", f"gm/users/{self.fx.mgr}/deactivate", {}),
                                     ("POST", "gm/users", {"json": {}}),
                                     ("PUT", f"gm/users/{self.fx.mgr}", {"json": {}})):
            body = await self._call("ana", method, path, status=403, **kwargs)
            self.assertEqual(body["message"], gm_forms.MANAGER_REQUIRED, (method, path))
        self.assertEqual(self._user(self.fx.mgr)["active"], 1)
        self.assertEqual(self._user(self.fx.mgr)["display_name"], "Manager")
        # a non-admin gets 403 even with a malformed body or id on an admin route
        for method, path, kwargs in (("POST", "gm/economy/adjust", {"json": {}}),
                                     ("PUT", "gm/arsenal/items/x", {"json": {}}),
                                     ("POST", "gm/research/grant", {"json": {}}),
                                     ("POST", "gm/sheets/x/give", {"json": {}}),
                                     ("GET", "gm/research", {"params": {"user": "x"}})):
            for who in ("ana", "mgr"):
                body = await self._call(who, method, path, status=403, **kwargs)
                self.assertEqual(body["message"], ADMIN_ONLY, (who, method, path))

    async def test_manager_limits_keep_the_db_messages(self):
        # a manager creates an AGENT account within their own clearance and grade
        made = await self._call("mgr", "POST", "gm/users", json={**self.NEW, "clearance": 3})
        self.assertEqual(self._user(made["id"])["clearance"], 3)
        for change, text in (({"clearance": 5}, "clearance"), ({"role": "ADMIN"}, "agent"),
                             ({"credit_grade": "SUPERINTENDENTE"}, "grade")):
            body = await self._call("mgr", "POST", "gm/users", status=403,
                                    json={**self.NEW, "username": "other", **change})
            self.assertIn(text, body["message"].lower(), change)
            body = await self._call("mgr", "PUT", f"gm/users/{self.fx.ana}", status=403, json={**self.EDIT, **change})
            self.assertIn(text, body["message"].lower(), change)
        self.assertEqual(self._user(self.fx.ana)["clearance"], 2)
        # an admin is out of reach: the db's own message; a missing id: the uniform one; nothing changed
        for method, path, kwargs in (("PUT", f"gm/users/{self.fx.gm}", {"json": self.EDIT}),
                                     ("POST", f"gm/users/{self.fx.gm}/deactivate", {})):
            body = await self._call("mgr", method, path, status=403, **kwargs)
            self.assertEqual(body["message"], "Only an administrator may manage administrator accounts.", method)
        for method, path, kwargs in (("PUT", "gm/users/99999", {"json": self.EDIT}),
                                     ("POST", "gm/users/99999/deactivate", {})):
            body = await self._call("mgr", method, path, status=403, **kwargs)
            self.assertEqual(body["message"], UNAVAILABLE, method)
        self.assertEqual(self._user(self.fx.gm)["active"], 1)
        self.assertEqual(self._user(self.fx.gm)["display_name"], "GM")

    async def test_last_administrator_is_kept(self):
        self.db.deactivate_user(self.fx.gm2, self.fx.gm)
        body = await self._call("gm", "PUT", f"gm/users/{self.fx.gm}", status=403, json={
            **self.EDIT, "display_name": "GM", "role": "AGENT", "clearance": 5})
        self.assertEqual(body["message"], "The last active administrator role cannot be removed.")
        body = await self._call("gm", "POST", f"gm/users/{self.fx.gm}/deactivate", status=403)
        self.assertEqual(body["message"], "You cannot disable your own account.")
        self.assertEqual(self._user(self.fx.gm)["role"], "ADMIN")

    # ------------------------------------------------------------ Review Focus 4
    async def test_deactivate_kills_the_users_phone_sessions(self):
        second = await self._login("ana")            # a second phone of Ana's
        await self._call("ana", "GET", "gm", status=403)          # (the token works: a 403 is not a 401)
        await self._call("gm", "POST", f"gm/users/{self.fx.ana}/deactivate", status=204)
        self.assertEqual(self._user(self.fx.ana)["active"], 0)
        for token in (self.tokens["ana"], second):
            resp = await self.client.get(f"{G}/me", headers={**API, "Authorization": f"Bearer {token}"})
            self.assertEqual(resp.status, 401)
        self.assertEqual(self.sessions.list("g1") and [s["user_id"] for s in self.sessions.list("g1")
                                                      if s["user_id"] == self.fx.ana], [])
        await self._call("gm", "POST", f"gm/users/{self.fx.ana}/deactivate", status=204)   # (again: nothing to revoke)
        await self._call("gm", "POST", "gm/users/99999/deactivate", status=403)

    async def test_deactivate_closes_the_open_socket(self):
        server.SESSION_RECHECK_S = 0.2
        try:
            ws = await self.client.ws_connect(f"{G}/ws", headers={
                **API, "Authorization": f"Bearer {self.tokens['ana']}"})
            await ws.send_json({"type": "resume", "after": 0})
            first = await ws.receive_json()
            self.assertEqual(first["type"], "resync")
            await self._call("gm", "POST", f"gm/users/{self.fx.ana}/deactivate", status=204)
            msg = await ws.receive(timeout=5)
        finally:
            server.SESSION_RECHECK_S = 15
        self.assertEqual(msg.type.name, "CLOSE")
        self.assertEqual(msg.data, server.CLOSE_UNAUTHORIZED)

    async def test_phone_sessions_list_and_revoke(self):
        extra = await self._login("ana")
        phones = (await self._call("gm", "GET", f"gm/users/{self.fx.ana}/phones"))["phones"]
        self.assertEqual(len(phones), 2)
        self.assertEqual(set(phones[0]), {"id", "device", "created", "created_at", "last_seen"})
        self.assertEqual(phones[0]["device"], "ana-phone")
        await self._call("gm", "GET", "gm/users/99999/phones", status=403)
        sid = phones[0]["id"]
        await self._call("gm", "POST", f"gm/phones/{sid}/revoke", status=204)
        left = (await self._call("gm", "GET", f"gm/users/{self.fx.ana}/phones"))["phones"]
        self.assertEqual([p["id"] for p in left], [phones[1]["id"]])
        revoked_token = self.tokens["ana"] if phones[0]["id"] < phones[1]["id"] else extra
        resp = await self.client.get(f"{G}/me", headers={**API, "Authorization": f"Bearer {revoked_token}"})
        self.assertEqual(resp.status, 401)
        gone = "That phone session is no longer available."
        for target in (sid, 99999):                  # already revoked, nonexistent
            body = await self._call("gm", "POST", f"gm/phones/{target}/revoke", status=403)
            self.assertEqual(body["message"], gone)
        # a session of ANOTHER game is not revocable here
        other = self.sessions.create("g2", self.fx.ana, "tablet")
        other_id = next(s["id"] for s in self._all_sessions("g2"))
        body = await self._call("gm", "POST", f"gm/phones/{other_id}/revoke", status=403)
        self.assertEqual(body["message"], gone)
        self.assertIsNotNone(self.sessions.resolve("g2", other))

    def _all_sessions(self, game):
        return self.sessions.list(game)

    # ------------------------------------------------------------ economy
    async def test_economy(self):
        body = await self._call("gm", "GET", "gm/economy")
        self.assertEqual((body["currencies"], body["range"]), (["RESOURCES", "DATA"], [-1000000, 1000000]))
        ana = next(b for b in body["balances"] if b["id"] == self.fx.ana)
        self.assertEqual(ana["resources_balance"], 100)
        done = await self._call("gm", "POST", "gm/economy/adjust", json={
            "user_id": self.fx.ana, "currency": "data", "amount": 7, "reason": "Loot"})
        self.assertEqual(done, {"currency": "DATA", "balance": 7})
        body = await self._call("gm", "POST", "gm/economy/adjust", status=400, json={
            "user_id": self.fx.ana, "currency": "DATA", "amount": -50, "reason": "Fine"})
        self.assertEqual(body["message"], "That adjustment would make the balance negative.")
        for bad in ({"amount": 0}, {"amount": 2000000}, {"amount": 1.5}, {"amount": "x"}, {"amount": True},
                    {"currency": "GOLD"}, {"reason": " "}):
            await self._call("gm", "POST", "gm/economy/adjust", status=400, json={
                "user_id": self.fx.ana, "currency": "DATA", "amount": 1, "reason": "r", **bad})
        history = (await self._call("gm", "GET", f"gm/economy/{self.fx.ana}/history"))["history"]
        self.assertEqual([h["reason"] for h in history], ["Loot", "Grant"])
        await self._call("gm", "GET", "gm/economy/99999/history", status=403)

    # ------------------------------------------------------------ arsenal
    ITEM = {"name": "Medkit", "description": "heal", "category": "UTILIDADES", "tier": 1, "active": True,
            "resource_cost": 10, "data_cost": 2, "durability_ops": 0, "uses": 1, "icon": ""}

    async def test_arsenal_catalog(self):
        made = await self._call("gm", "POST", "gm/arsenal/items", json=self.ITEM)
        off = await self._call("gm", "POST", "gm/arsenal/items", json={**self.ITEM, "name": "Old", "active": False})
        body = await self._call("gm", "GET", "gm/arsenal")
        names = {i["name"] for i in body["items"]}
        self.assertLessEqual({"Medkit", "Old"}, names)                                  # (inactive too)
        self.assertEqual(body["tier_grades"]["1"], "RECRUTA")
        self.assertEqual(body["form"]["branches"][0], {"tier": 1, "label": "RAMIFICAÇÃO I"})
        self.assertIn("UTILIDADES", [c["key"] for c in body["form"]["categories"]])
        self.assertEqual(body["credit_grades"][0], "RECRUTA")
        # the suggested price table: every branch x durability, the same numbers the PC computes
        table = body["suggested_prices"]
        self.assertEqual(sorted(table), ["1", "2", "3", "4", "5"])
        for tier in (1, 3, 5):
            self.assertEqual(len(table[str(tier)]), 100)
            for ops in (0, 1, 50, 99):
                self.assertEqual(table[str(tier)][ops], list(gm_forms.suggested_price(tier, ops)))
        saved = await self._call("gm", "PUT", f"gm/arsenal/items/{made['id']}", json={
            **self.ITEM, "name": "Medkit 2", "tier": 2, "resource_cost": 30})
        self.assertEqual(saved["id"], made["id"])
        item = next(i for i in (await self._call("gm", "GET", "gm/arsenal"))["items"] if i["id"] == made["id"])
        self.assertEqual((item["name"], item["tier"], item["resource_cost"]), ("Medkit 2", 2, 30))
        await self._call("gm", "POST", "gm/arsenal/items", status=400, json={**self.ITEM, "name": "medkit 2"})
        await self._call("gm", "POST", "gm/arsenal/items", status=400, json={**self.ITEM, "name": "T", "tier": 9})
        await self._call("gm", "POST", "gm/arsenal/items", status=400, json={**self.ITEM, "name": "C", "category": "X"})
        await self._call("gm", "POST", "gm/arsenal/items", status=400, json={**self.ITEM, "name": "A", "active": 1})
        await self._call("gm", "PUT", "gm/arsenal/items/99999", status=400, json=self.ITEM)
        await self._call("gm", "DELETE", f"gm/arsenal/items/{off['id']}", status=204)
        await self._call("gm", "DELETE", f"gm/arsenal/items/{off['id']}", status=400)
        await self._call("gm", "PUT", "gm/arsenal/tier-grade", status=204, json={"tier": 2, "required_grade": "AGENTE"})
        self.assertEqual(self.fx.ops.arsenal_tier_grade_requirements()[2], "AGENTE")
        await self._call("gm", "PUT", "gm/arsenal/tier-grade", status=400, json={"tier": 2, "required_grade": "BOSS"})
        await self._call("gm", "PUT", "gm/arsenal/grade-limit", status=204,
                         json={"credit_grade": "AGENTE", "tier": 1, "max_items": 4})
        limits = (await self._call("gm", "GET", "gm/arsenal"))["grade_limits"]
        self.assertIn({"credit_grade": "AGENTE", "tier": 1, "max_items": 4}, limits)
        await self._call("gm", "PUT", "gm/arsenal/grade-limit", status=204,
                         json={"credit_grade": "AGENTE", "tier": 1, "max_items": None})
        await self._call("gm", "PUT", "gm/arsenal/grade-limit", status=400,
                         json={"credit_grade": "AGENTE", "tier": 1, "max_items": 99})

    # ------------------------------------------------------------ item catalog, give / remove
    async def test_item_types_give_and_remove(self):
        listed = (await self._call("gm", "GET", "gm/item-types"))["items"]
        self.assertIn("Kit", [i["name"] for i in listed])
        made = await self._call("gm", "POST", "gm/item-types", json={
            "name": "Stim", "kind": "CONSUMIVEL", "spec": {"uso": {"vida": "1"}}, "description": "d"})
        await self._call("gm", "POST", "gm/item-types", status=400, json={
            "name": "stim", "kind": "CONSUMIVEL", "spec": {}})                       # (same name)
        await self._call("gm", "POST", "gm/item-types", status=400, json={"name": "X", "kind": "CONSUMIVEL", "spec": 3})
        await self._call("gm", "PUT", f"gm/item-types/{made['id']}", json={
            "name": "Stim 2", "kind": "CONSUMIVEL", "spec": {"uso": {"vida": "2"}}, "active": False})
        stim = next(i for i in (await self._call("gm", "GET", "gm/item-types"))["items"] if i["id"] == made["id"])
        self.assertEqual((stim["name"], stim["active"]), ("Stim 2", False))
        given = await self._call("gm", "POST", f"gm/sheets/{self.fx.sheet}/give", json={
            "type_id": self.fx.kit, "quantity": 3, "source": "Loot"})
        rows = self.fx.inv.inventory(self.fx.sheet, self.fx.gm)["items"]
        self.assertEqual([(r["id"], r["quantity"]) for r in rows], [(given["row"], 3)])
        await self._call("gm", "POST", f"gm/sheets/{self.fx.sheet}/give", status=400, json={
            "type_id": 99999, "quantity": 1})
        await self._call("gm", "POST", "gm/sheets/99999/give", status=400, json={"type_id": self.fx.kit, "quantity": 1})
        await self._call("gm", "POST", f"gm/sheets/{self.fx.sheet}/give", status=400, json={
            "type_id": self.fx.kit, "quantity": 0})
        await self._call("gm", "POST", f"gm/inventory/{given['row']}/remove", status=204, json={"quantity": 1})
        self.assertEqual(self.fx.inv.inventory(self.fx.sheet, self.fx.gm)["items"][0]["quantity"], 2)
        await self._call("gm", "POST", f"gm/inventory/{given['row']}/remove", status=204, json={"quantity": 2})
        await self._call("gm", "POST", f"gm/inventory/{given['row']}/remove", status=400, json={"quantity": 1})
        self.assertEqual((await self._call("gm", "DELETE", f"gm/item-types/{made['id']}"))["result"], "deleted")
        await self._call("gm", "DELETE", f"gm/item-types/{made['id']}", status=200)

    async def test_item_type_edit_keeps_the_spec(self):
        """(fix wave I1/I2) The phone never edits the spec: the editor's lists come from the logic, an edit
        without "spec" keeps the stored one (read inside the save), a create can't skip a needed spec."""
        answer = await self._call("gm", "GET", "gm/item-types")
        kinds = {k["key"]: k for k in answer["kinds"]}
        self.assertEqual(list(kinds), list(inventory.KINDS))
        self.assertEqual(kinds["CONSUMIVEL"]["label"], "CONSUMÍVEL")
        self.assertEqual({k for k, v in kinds.items() if v["needs_spec"]}, {"ARMA", "CONSUMIVEL"})
        self.assertEqual([s["key"] for s in answer["slots"]], list(inventory.WEARABLE_SLOTS))
        vest = await self._call("gm", "POST", "gm/item-types", json={
            "name": "Vest", "kind": "EQUIPAMENTO", "slot": "torso", "spec": {"bonus": {"vida": 2}}})
        gun = await self._call("gm", "POST", "gm/item-types", json={
            "name": "Gun", "kind": "ARMA", "spec": {"ataque": {"expr": "1d6"}}})

        def spec_of(type_id):
            return next(i for i in self.fx.inv.item_types(self.fx.gm) if i["id"] == type_id)["spec"]
        before_vest, before_gun = spec_of(vest["id"]), spec_of(gun["id"])
        self.assertTrue(before_vest.get("bonus"))
        self.assertTrue(before_gun.get("ataque"))
        await self._call("gm", "PUT", f"gm/item-types/{vest['id']}", json={
            "name": "Vest 2", "kind": "EQUIPAMENTO", "slot": "torso", "description": "x"})
        await self._call("gm", "PUT", f"gm/item-types/{gun['id']}", json={"name": "Gun 2", "kind": "ARMA"})
        self.assertEqual(spec_of(vest["id"]), before_vest)
        self.assertEqual(spec_of(gun["id"]), before_gun)
        # a NEW weapon without its attack is refused with the logic's message
        refused = await self._call("gm", "POST", "gm/item-types", status=400, json={"name": "G3", "kind": "ARMA"})
        self.assertIn("attack", refused["message"])
        # an edit of a type that vanished
        await self._call("gm", "PUT", "gm/item-types/99999", status=400, json={"name": "N", "kind": "MATERIAL"})

    # ------------------------------------------------------------ research GM, Review Focus 5
    async def test_research_gm(self):
        form = await self._call("gm", "GET", "gm/research/form")
        self.assertEqual(form["cost_range"], [0, 50])
        state = await self._call("gm", "GET", "gm/research", params={"user": str(self.fx.ana)})
        nodes = {n["node_key"]: n for n in state["nodes"]}
        self.assertEqual(nodes["bsh_hereditario"]["needs_choice"], "atributo")
        self.assertTrue(nodes["bsh_hereditario"]["choice_options"])
        await self._call("gm", "GET", "gm/research", status=403, params={"user": "99999"})
        await self._call("gm", "GET", "gm/research", status=400, params={"user": "x"})
        # a node that needs a choice: without one, or with one not offered
        body = await self._call("gm", "POST", "gm/research/grant", status=400, json={
            "user_id": self.fx.ana, "node_key": "bsh_hereditario"})
        self.assertIn("pick the attribute", body["message"])
        body = await self._call("gm", "POST", "gm/research/grant", status=400, json={
            "user_id": self.fx.ana, "node_key": "bsh_hereditario", "choice": "luck"})
        self.assertIn("pick the attribute", body["message"])
        self.assertEqual(self._research_status(self.fx.ana, "bsh_hereditario"), None)
        await self._call("gm", "POST", "gm/research/grant", status=204, json={
            "user_id": self.fx.ana, "node_key": "bsh_hereditario", "choice": "vigor"})
        self.assertEqual(self._research_status(self.fx.ana, "bsh_hereditario"), "DONE")
        state = await self._call("gm", "GET", "gm/research", params={"user": str(self.fx.ana)})
        node = next(n for n in state["nodes"] if n["node_key"] == "bsh_hereditario")
        self.assertEqual((node["status"], node["choice"]), ("DONE", "vigor"))
        await self._call("gm", "POST", "gm/research/grant", status=400, json={
            "user_id": self.fx.ana, "node_key": "nope"})
        await self._call("gm", "POST", "gm/research/grant", status=403, json={
            "user_id": 99999, "node_key": "bio"})
        await self._call("gm", "POST", "gm/research/revoke", status=204, json={
            "user_id": self.fx.ana, "node_key": "bsh_hereditario"})
        self.assertEqual(self._research_status(self.fx.ana, "bsh_hereditario"), None)
        await self._call("gm", "PUT", "gm/research/nodes/bio", status=204, json={
            "name": "Bio Two", "effect": "does things", "data_cost": 3, "attr_cost": "vigor"})
        node = next(n for n in (await self._call("gm", "GET", "gm/research"))["nodes"] if n["node_key"] == "bio")
        self.assertEqual((node["name"], node["data_cost"], node["attr_cost"]), ("Bio Two", 3, "vigor"))
        await self._call("gm", "PUT", "gm/research/nodes/bio", status=400, json={
            "name": "Bio", "effect": "", "data_cost": 51})
        await self._call("gm", "PUT", "gm/research/nodes/nope", status=400, json={
            "name": "Bio", "effect": "", "data_cost": 1})

    def _research_status(self, user_id, key):
        with self.db.connect() as con:
            row = con.execute("SELECT status FROM user_research WHERE user_id=? AND node_key=?",
                              (user_id, key)).fetchone()
        return None if row is None else row[0]

    # ------------------------------------------------------------ hello, session, no password in logs
    async def test_hello_api_and_requires_session(self):
        self.assertGreaterEqual(API_LEVEL, 8)
        resp = await self.client.get("/api/hello", headers=API)
        body = await resp.json()
        self.assertEqual((body["api"], body["min_api"]), (API_LEVEL, MIN_API))
        routes = [
            ("GET", "gm"), ("GET", "gm/users"), ("GET", "gm/users/form"), ("POST", "gm/users"),
            ("PUT", "gm/users/1"), ("POST", "gm/users/1/deactivate"), ("GET", "gm/users/1/phones"),
            ("POST", "gm/phones/1/revoke"), ("GET", "gm/economy"), ("POST", "gm/economy/adjust"),
            ("GET", "gm/economy/1/history"), ("GET", "gm/arsenal"), ("POST", "gm/arsenal/items"),
            ("PUT", "gm/arsenal/items/1"), ("DELETE", "gm/arsenal/items/1"), ("PUT", "gm/arsenal/tier-grade"),
            ("PUT", "gm/arsenal/grade-limit"), ("GET", "gm/item-types"), ("POST", "gm/item-types"),
            ("PUT", "gm/item-types/1"), ("DELETE", "gm/item-types/1"), ("POST", "gm/sheets/1/give"),
            ("POST", "gm/inventory/1/remove"), ("GET", "gm/research"), ("GET", "gm/research/form"),
            ("POST", "gm/research/grant"), ("POST", "gm/research/revoke"), ("PUT", "gm/research/nodes/bio"),
        ]
        for method, path in routes:
            for headers in (API, {**API, "Authorization": "Bearer nope"}):
                resp = await self.client.request(method, f"{G}/{path}", headers=headers)
                self.assertEqual(resp.status, 401, (method, path))

    async def test_the_password_is_never_logged(self):
        secret = "very-secret-password-77"
        with self.assertLogs(level="DEBUG") as logs:
            import logging
            logging.getLogger("lsh.mobile.server").info("(keeps assertLogs happy)")
            await self._call("gm", "POST", "gm/users", json={**self.NEW, "username": "logged", "password": secret})
            await self._call("gm", "POST", "gm/users", status=400, json={**self.NEW, "username": "logged2",
                                                                         "password": secret, "rank": "NOPE"})
            await self._call("gm", "PUT", f"gm/users/{self.fx.ana}", status=204,
                             json={**self.EDIT, "password": secret + "x"})
        self.assertNotIn("very-secret-password", "\n".join(logs.output))


class GmSqliteTests(GmEndpointMixin, unittest.IsolatedAsyncioTestCase):
    pass


class UsersEventTests(unittest.TestCase):
    """The watcher's ``users`` event: account create / edit / deactivate reach admins and managers."""

    def make_db(self, tmp):
        return make_database(tmp / "x.sqlite3")

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.fx = Fixture()
        self.fx.build(self.make_db(Path(self.folder.name)))
        self.db = self.fx.db
        self.watcher = live.GameWatcher(G, self.db, EventBus())
        self.watcher.prime()

    def tearDown(self):
        self.folder.cleanup()

    def _pass(self):
        return [e for e in self.watcher.poll_once() if e[0] == "users"]

    def _fires(self, audience=None):
        events = self._pass()
        everyone = sorted({self.fx.gm, self.fx.gm2, self.fx.mgr})
        self.assertEqual(events, [("users", {}, audience or everyone, None)])
        self.assertEqual(self._pass(), [])

    def test_quiet_and_prime_skip_history(self):
        self.assertEqual(self._pass(), [])
        fresh = live.GameWatcher(G, self.db, EventBus())
        fresh.prime()
        self.assertEqual([e for e in fresh.poll_once() if e[0] == "users"], [])

    def test_create(self):
        self.db.create_user("zed", "Zed", "secure-password-999", rank="AGENTE", clearance=1)
        self._fires()

    def test_edit_each_column(self):
        for column, value in (("display_name", "Other"), ("rank", "COMANDANTE"), ("credit_grade", "RECRUTA"),
                              ("division", "PESQUISA"), ("clearance", 3)):
            with self.db.connect() as con:
                con.execute(f"UPDATE users SET {column}=? WHERE id=?", (value, self.fx.ana))
            self._fires()

    def test_deactivate(self):
        self.db.deactivate_user(self.fx.ana, self.fx.gm)
        self._fires()

    def test_promotion_and_demotion_reach_the_account_whose_screen_changes(self):
        with self.db.connect() as con:
            con.execute("UPDATE users SET clearance=4 WHERE id=?", (self.fx.ana,))
        self._fires(sorted({self.fx.gm, self.fx.gm2, self.fx.mgr, self.fx.ana}))
        with self.db.connect() as con:
            con.execute("UPDATE users SET clearance=1 WHERE id=?", (self.fx.ana,))
        self._fires(sorted({self.fx.gm, self.fx.gm2, self.fx.mgr, self.fx.ana}))   # (the demoted one refetches too)

    def test_a_new_admin_hears_about_it_too(self):
        with self.db.connect() as con:
            con.execute("UPDATE users SET role='ADMIN' WHERE id=?", (self.fx.ana,))
        self._fires(sorted({self.fx.gm, self.fx.gm2, self.fx.mgr, self.fx.ana}))

    def test_other_changes_do_not_fire_it(self):
        self.fx.ops.adjust_economy(self.fx.ana, "DATA", 5, "x", self.fx.gm)
        self.assertEqual(self._pass(), [])


if __name__ == "__main__":
    unittest.main()

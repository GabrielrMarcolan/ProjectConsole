"""12.x phones stage 4: the arsenal / cart / BUY, economy history, inventory, STORAGE and
research endpoints of the phone service (they call OperationService, InventoryService and
ResearchService with the signed-in user's id, as the PC RESOURCES / INVENTÁRIO / RESEARCH
screens do)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import datetime
import decimal
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from database import LSHDatabase  # noqa: E402
from fichas import SheetService  # noqa: E402
from inventory import InventoryService  # noqa: E402
from operations import OperationService  # noqa: E402
from research import ResearchService  # noqa: E402
from mobile import API_LEVEL, MIN_API  # noqa: E402
from mobile import research as mobile_research  # noqa: E402
from mobile import resources  # noqa: E402
from mobile import server  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from mobile.routes import jsonable  # noqa: E402
from mobile.sessions import SessionStore  # noqa: E402

ADMIN = "admin-token-for-tests"
API = {"X-LSH-API": str(API_LEVEL)}
G = "/api/g/g1"


class ResourceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # (sync: password hashing would trip asyncio's slow-callback warnings inside the loop)
        self.folder = tempfile.TemporaryDirectory()
        tmp = Path(self.folder.name)
        self.db = db = LSHDatabase(tmp / "x.sqlite3")
        self.gm = db.create_user("gm", "GM", "secure-password-000", rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = db.create_user("ana", "Ana", "secure-password-111", rank="AGENTE", role="AGENT",
                                  clearance=2, credit_grade="AGENTE")
        self.bia = db.create_user("bia", "Bia", "secure-password-222", rank="AGENTE", role="AGENT",
                                  clearance=2, credit_grade="AGENTE")
        self.caio = db.create_user("caio", "Caio", "secure-password-333", rank="AGENTE", role="AGENT",
                                   clearance=2, credit_grade="AGENTE")
        sheets = SheetService(db)
        sheets.set_discord_id(self.ana, "111", self.gm)
        sheets.set_discord_id(self.bia, "222", self.gm)
        self.ana_sheet = sheets.create_sheet("Ana1", 2, 1, 1, 1, self.gm, owner_discord_id="111")
        self.bia_sheet = sheets.create_sheet("Bia1", 1, 1, 2, 1, self.gm, owner_discord_id="222")
        sheets.set_principal(self.ana_sheet, self.ana)
        self.ops = OperationService(db)
        self.inv = InventoryService(db)
        self.kit = self.inv.save_item_type(self.gm, "Kit", "CONSUMIVEL", spec={"uso": {"vida": "1"}},
                                           research_resources=3)
        stim = self.inv.save_item_type(self.gm, "Stim", "CONSUMIVEL", spec={"uso": {"vida": "1"}})
        self.knife = self.inv.save_item_type(self.gm, "Faca", "ARMA", spec={"ataque": {"expr": "1d4"}})
        self.rev = self.inv.save_item_type(self.gm, "Rev", "ARMA", spec={
            "ataque": {"expr": "1d4"}, "cargas": [{"nome": "Comum"}, {"nome": "Denso", "dano": "+2"}]})
        # name, description, tier, required_grade, active, R, D, max_per_user
        self.medkit = self.ops.save_arsenal_item("Medkit", "heal", 1, "", True, 10, 2, 5, self.gm,
                                                 item_type_id=stim, uses=1)   # (it takes the arsenal's name)
        self.badge = self.ops.save_arsenal_item("Badge", "forever", 1, "", True, 5, 0, 5, self.gm)
        self.old = self.ops.save_arsenal_item("Old", "gone", 1, "", False, 5, 0, 5, self.gm)
        self.ops.set_arsenal_grade_tier_limit("AGENTE", 1, None, self.gm)
        for user in (self.ana, self.caio):
            self.ops.adjust_economy(user, "RESOURCES", 100, "Grant", self.gm)
            self.ops.adjust_economy(user, "DATA", 20, "Grant", self.gm)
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
        return json.loads(text) if text else None

    def _balance(self, user):
        row = self.ops.economy_balances(user)
        return int(row["resources_balance"]), int(row["data_balance"])

    def _items(self, sheet):
        return self.inv.inventory(sheet, self.gm)["items"]

    # ------------------------------------------------------------ arsenal + cart
    async def test_arsenal_offer_cart_and_total(self):
        body = await self._call("ana", "GET", "arsenal")
        self.assertEqual(set(body), {"offer", "cart", "cart_total", "cart_short", "standard", "standard_total",
                                     "limits", "fichas"})
        expected = jsonable(self.ops.arsenal_offer(self.ana))
        self.assertEqual(body["offer"], expected)
        self.assertEqual((body["offer"]["grade"], body["offer"]["resources"], body["offer"]["data"]),
                         ("AGENTE", 100, 20))
        self.assertTrue(all(isinstance(key, str) for key in body["offer"]["tier_grades"]))
        names = [item["name"] for item in body["offer"]["items"]]
        self.assertNotIn("Old", names)                       # a player doesn't see inactive items
        self.assertIn("Old", [item["name"] for item in (await self._call("gm", "GET", "arsenal"))["offer"]["items"]])
        self.assertEqual((body["cart"], body["cart_total"], body["cart_short"]),
                         ([], {"resources": 0, "data": 0}, False))
        self.assertEqual(body["fichas"], [{"id": self.ana_sheet, "name": "Ana1", "main": True}])
        # ADD / REMOVE / CLEAR (free)
        for item in (self.medkit, self.medkit, self.badge):
            self.assertIsNone(await self._call("ana", "POST", "arsenal/cart/add", status=204,
                                               json={"item_id": item}))
        await self._call("ana", "POST", "arsenal/cart/remove", status=204, json={"item_id": self.badge})
        body = await self._call("ana", "GET", "arsenal")
        self.assertEqual([(row["name"], row["quantity"]) for row in body["cart"]], [("Medkit", 2)])
        self.assertEqual(body["cart_total"], {"resources": 20, "data": 4})
        # line prices (unit × quantity) and NOT ENOUGH come from the logic (cart_summary), as on the PC
        self.assertEqual((body["cart"][0]["line_resources"], body["cart"][0]["line_data"]), (20, 4))
        self.assertFalse(body["cart_short"])
        summary = jsonable(self.ops.cart_summary(self.ops.user_loadout(self.ana), 100, 20))
        self.assertEqual((body["cart"], body["cart_total"], body["cart_short"]),
                         (summary["rows"], summary["total"], summary["short"]))
        self.assertEqual(self._balance(self.ana), (100, 20))                 # nothing paid yet
        await self._call("ana", "POST", "arsenal/cart/clear", status=204)
        self.assertEqual((await self._call("ana", "GET", "arsenal"))["cart"], [])
        # the logic's refusals and bad bodies
        body = await self._call("ana", "POST", "arsenal/cart/add", status=400, json={"item_id": self.old})
        self.assertEqual(body, {"error": "invalid", "message": "The operator or item is unavailable."})
        for bad in ({}, {"item_id": "1"}, {"item_id": True}, {"item_id": -1}):
            body = await self._call("ana", "POST", "arsenal/cart/add", status=400, json=bad)
            self.assertEqual(body["error"], "invalid", bad)

    async def test_buy_into_the_main_ficha(self):
        for item in (self.medkit, self.badge):
            await self._call("ana", "POST", "arsenal/cart/add", status=204, json={"item_id": item})
        result = (await self._call("ana", "POST", "arsenal/buy", json={"sheet_id": None}))["result"]
        self.assertEqual(result, {"items": ["Badge", "Medkit"], "resources": 15, "data": 2,
                                  "where": "Ana1's INVENTÁRIO", "sheet": "Ana1"})
        self.assertEqual(self._balance(self.ana), (85, 18))
        self.assertEqual(sorted(row["name"] for row in self._items(self.ana_sheet)), ["Badge", "Medkit"])
        body = await self._call("ana", "GET", "arsenal")
        self.assertEqual((body["cart"], body["offer"]["resources"], body["offer"]["data"]), ([], 85, 18))
        history = (await self._call("ana", "GET", "economy/history"))["history"]
        self.assertTrue(any(row["reason"].startswith("Arsenal:") for row in history))
        self.assertEqual(history, jsonable(self.ops.economy_history(self.ana, limit=50)))
        # (no body = the main ficha too)
        await self._call("ana", "POST", "arsenal/cart/add", status=204, json={"item_id": self.badge})
        self.assertEqual((await self._call("ana", "POST", "arsenal/buy"))["result"]["sheet"], "Ana1")

    async def test_buy_over_budget_changes_nothing(self):
        for _ in range(3):
            await self._call("ana", "POST", "arsenal/cart/add", status=204, json={"item_id": self.medkit})
        self.ops.adjust_economy(self.ana, "DATA", -15, "spent", self.gm)          # 5 DATA left, needs 6
        body = await self._call("ana", "POST", "arsenal/buy", status=400, json={"sheet_id": None})
        self.assertEqual(body, {"error": "invalid", "message":
                                "The cart costs RESOURCES 30 · DATA 6; you have RESOURCES 100 · DATA 5. "
                                "REMOVE something."})
        self.assertEqual(self._balance(self.ana), (100, 5))
        body = await self._call("ana", "GET", "arsenal")
        self.assertEqual([(row["name"], row["quantity"], row["line_resources"], row["line_data"])
                          for row in body["cart"]], [("Medkit", 3, 30, 6)])
        self.assertEqual((body["cart_total"], body["cart_short"]), ({"resources": 30, "data": 6}, True))
        self.assertEqual(self._items(self.ana_sheet), [])

    async def test_buy_into_storage_another_ficha_or_without_a_ficha(self):
        await self._call("ana", "POST", "arsenal/cart/add", status=204, json={"item_id": self.badge})
        result = (await self._call("ana", "POST", "arsenal/buy", json={"sheet_id": 0}))["result"]
        self.assertEqual((result["where"], result["sheet"]), ("your STORAGE", None))
        mine = (await self._call("ana", "GET", "storage"))["mine"]
        self.assertEqual([(row["name"], row["quantity"]) for row in mine], [("Badge", 1)])
        self.assertEqual(self._items(self.ana_sheet), [])
        # someone else's ficha: the logic refuses
        await self._call("ana", "POST", "arsenal/cart/add", status=204, json={"item_id": self.badge})
        body = await self._call("ana", "POST", "arsenal/buy", status=403, json={"sheet_id": self.bia_sheet})
        self.assertEqual(body, {"error": "forbidden", "message": "Buy for one of your own fichas."})
        for bad in ({"sheet_id": "0"}, {"sheet_id": -2}, {"sheet_id": False}, {"sheet_id": 1.5}):
            self.assertEqual((await self._call("ana", "POST", "arsenal/buy", status=400, json=bad))["error"],
                             "invalid", bad)
        # no main ficha (Review Focus 5): BUY with none goes where the logic puts it, and says so
        caio = await self._call("caio", "GET", "arsenal")
        self.assertEqual(caio["fichas"], [])
        await self._call("caio", "POST", "arsenal/cart/add", status=204, json={"item_id": self.badge})
        result = (await self._call("caio", "POST", "arsenal/buy", json={"sheet_id": None}))["result"]
        self.assertEqual((result["where"], result["sheet"]), ("your STORAGE", None))
        # an empty cart
        body = await self._call("caio", "POST", "arsenal/buy", status=400)
        self.assertEqual(body["message"], "The cart is empty: ADD items from the arsenal first.")

    async def test_standard_loadout(self):
        body = await self._call("ana", "POST", "arsenal/standard/save", status=400)
        self.assertEqual(body["message"],
                         "Put the items in the cart first: SAVE keeps the cart as your standard loadout.")
        body = await self._call("ana", "POST", "arsenal/standard/apply", status=400)
        self.assertEqual(body["message"], "No standard loadout has been saved yet.")
        for item in (self.badge, self.badge, self.medkit):
            await self._call("ana", "POST", "arsenal/cart/add", status=204, json={"item_id": item})
        self.assertEqual(await self._call("ana", "POST", "arsenal/standard/save"), {"result": 2})
        body = await self._call("ana", "GET", "arsenal")
        self.assertEqual(sorted((row["name"], row["quantity"]) for row in body["standard"]),
                         [("Badge", 2), ("Medkit", 1)])
        self.assertEqual(body["standard_total"], {"resources": 20, "data": 2})
        await self._call("ana", "POST", "arsenal/cart/remove", status=204, json={"item_id": self.badge})
        result = (await self._call("ana", "POST", "arsenal/standard/apply"))["result"]
        self.assertEqual(result, {"added": 1, "owned": 2, "skipped": []})

    # ------------------------------------------------------------ inventory + storage
    async def test_inventory_equip_use_load_donate(self):
        knife = self.inv.give_item(self.ana_sheet, self.knife, 1, self.gm)
        rev = self.inv.give_item(self.ana_sheet, self.rev, 1, self.gm)
        kits = self.inv.give_item(self.ana_sheet, self.kit, 2, self.gm)
        body = await self._call("ana", "GET", f"sheets/{self.ana_sheet}/inventory")
        expected = self.inv.inventory(self.ana_sheet, self.ana)
        resources.with_icons(self.ops, expected["items"])
        self.assertEqual(body, jsonable(expected))
        self.assertEqual(sorted(row["name"] for row in body["items"]), ["Faca", "Kit", "Rev"])
        # EQUIP / UNEQUIP
        self.assertEqual(await self._call("ana", "POST", f"inventory/{knife}/equip", json={"equipped": True}),
                         {"result": True})
        self.assertTrue(next(r for r in self._items(self.ana_sheet) if r["id"] == knife)["equipped"])
        self.assertEqual(await self._call("ana", "POST", f"inventory/{knife}/equip", json={"equipped": False}),
                         {"result": False})
        for bad in ({}, {"equipped": 1}, {"equipped": "true"}):
            await self._call("ana", "POST", f"inventory/{knife}/equip", status=400, json=bad)
        body = await self._call("ana", "POST", f"inventory/{kits}/equip", status=400, json={"equipped": True})
        self.assertEqual(body["message"], "Kit isn't worn or held: USE it or keep it.")
        # LOAD (the load's name, as the PC's picker sends it)
        result = (await self._call("ana", "POST", f"inventory/{rev}/load", json={"load": "Denso"}))["result"]
        self.assertEqual(result, "Ana1 loads Rev with Denso")
        body = await self._call("ana", "POST", f"inventory/{rev}/load", status=400, json={"load": "Nope"})
        self.assertEqual(body["message"], "Rev has no load called Nope.")
        await self._call("ana", "POST", f"inventory/{rev}/load", status=400, json={"load": 2})
        # DONATE: its RESOURCES go to the ficha owner's account
        result = (await self._call("ana", "POST", f"inventory/{kits}/donate", json={"quantity": 1}))["result"]
        self.assertEqual(result, {"resources": 3, "data": 0, "account": "Ana"})
        self.assertEqual(self._balance(self.ana), (103, 20))
        for bad in ({}, {"quantity": "1"}, {"quantity": 1.5}, {"quantity": True}):
            await self._call("ana", "POST", f"inventory/{kits}/donate", status=400, json=bad)
        body = await self._call("ana", "POST", f"inventory/{kits}/donate", status=400, json={"quantity": 5})
        self.assertEqual(body["message"], "There are only 1 of Kit.")
        # USE a consumable
        result = (await self._call("ana", "POST", f"inventory/{kits}/use"))["result"]
        self.assertTrue(result.startswith("Ana1 uses Kit: "), result)
        self.assertNotIn("Kit", [row["name"] for row in self._items(self.ana_sheet)])
        body = await self._call("ana", "POST", f"inventory/{kits}/use", status=400)
        self.assertEqual(body["message"], "That item is no longer in the inventory.")
        await self._call("ana", "POST", "inventory/x/use", status=400)

    async def test_a_one_use_arsenal_item_is_used_up(self):
        await self._call("ana", "POST", "arsenal/cart/add", status=204, json={"item_id": self.medkit})
        await self._call("ana", "POST", "arsenal/buy", json={"sheet_id": self.ana_sheet})
        row = (await self._call("ana", "GET", f"sheets/{self.ana_sheet}/inventory"))["items"][0]
        self.assertEqual((row["name"], row["uses_left"], row["quantity"]), ("Medkit", 1, 1))
        self.assertTrue(row["life"])
        result = (await self._call("ana", "POST", f"inventory/{row['id']}/use"))["result"]
        self.assertTrue(result.endswith("used up"), result)
        self.assertEqual((await self._call("ana", "GET", f"sheets/{self.ana_sheet}/inventory"))["items"], [])

    async def test_store_and_take(self):
        kits = self.inv.give_item(self.ana_sheet, self.kit, 3, self.gm)
        result = (await self._call("ana", "POST", f"inventory/{kits}/store",
                                   json={"quantity": 2, "shared": False}))["result"]
        self.assertEqual(result, "Kit ×2: from Ana1 into the STORAGE")
        result = (await self._call("ana", "POST", f"inventory/{kits}/store",
                                   json={"quantity": 1, "shared": True}))["result"]
        self.assertEqual(result, "Kit ×1: from Ana1 into the SHARED STORAGE")
        for bad in ({"quantity": 1}, {"quantity": 1, "shared": "no"}, {"shared": False}):
            await self._call("ana", "POST", f"inventory/{kits}/store", status=400, json=bad)
        storage = await self._call("ana", "GET", "storage")
        expected = self.inv.storage(self.ana)
        resources.with_icons(self.ops, expected["mine"] + expected["shared"])
        self.assertEqual(storage, jsonable({**expected, "fichas": self.inv.my_fichas(self.ana)}))
        mine, shared = storage["mine"][0], storage["shared"][0]
        self.assertEqual((mine["quantity"], shared["quantity"]), (2, 1))
        self.assertEqual((await self._call("bia", "GET", "storage"))["mine"], [])
        # someone else's STORAGE (the logic says no)
        body = await self._call("bia", "POST", f"storage/{mine['id']}/take", status=403,
                                json={"sheet_id": self.bia_sheet, "quantity": 1})
        self.assertEqual(body, {"error": "forbidden", "message": "That is someone else's STORAGE."})
        # the shared one is anyone's
        result = (await self._call("bia", "POST", f"storage/{shared['id']}/take",
                                   json={"sheet_id": self.bia_sheet, "quantity": 1}))["result"]
        self.assertEqual(result, "Kit ×1: into Bia1's INVENTÁRIO")
        result = (await self._call("ana", "POST", f"storage/{mine['id']}/take",
                                   json={"sheet_id": self.ana_sheet, "quantity": 2}))["result"]
        self.assertEqual(result, "Kit ×2: into Ana1's INVENTÁRIO")
        self.assertEqual(await self._call("ana", "GET", "storage"),
                         {"mine": [], "shared": [], "fichas": [{"id": self.ana_sheet, "name": "Ana1", "main": True}]})
        for bad in ({"quantity": 1}, {"sheet_id": self.ana_sheet}, {"sheet_id": "1", "quantity": 1}):
            await self._call("ana", "POST", f"storage/{mine['id']}/take", status=400, json=bad)

    async def test_rows_carry_their_icon_key(self):
        # (polish 1) the arsenal, the cart, the INVENTÁRIO and the STORAGE rows say which arsenal icon to draw
        radio = self.ops.save_arsenal_item("Walkie", "", 1, "", True, 1, 0, 5, self.gm,
                                           category="CONTROLE", icon="radio")
        offer = {item["id"]: item for item in (await self._call("ana", "GET", "arsenal"))["offer"]["items"]}
        self.assertEqual((offer[radio]["icon_key"], offer[self.medkit]["icon_key"]), ("radio", "kit"))
        for item in (radio, self.medkit):
            await self._call("ana", "POST", "arsenal/cart/add", status=204, json={"item_id": item})
        cart = (await self._call("ana", "GET", "arsenal"))["cart"]
        self.assertEqual({row["name"]: row["icon_key"] for row in cart}, {"Walkie": "radio", "Medkit": "kit"})
        await self._call("ana", "POST", "arsenal/buy", json={"sheet_id": self.ana_sheet})
        self.inv.give_item(self.ana_sheet, self.knife, 1, self.gm)          # no arsenal item: from its name
        rows = (await self._call("ana", "GET", f"sheets/{self.ana_sheet}/inventory"))["items"]
        self.assertEqual({row["name"]: (row["icon_key"], row["icon_category"]) for row in rows},
                         {"Walkie": ("radio", "CONTROLE"), "Medkit": ("kit", "UTILIDADES"), "Faca": ("blade", "")})
        walkie = next(row for row in rows if row["name"] == "Walkie")
        await self._call("ana", "POST", f"inventory/{walkie['id']}/store", json={"quantity": 1, "shared": True})
        shared = (await self._call("bia", "GET", "storage"))["shared"]
        self.assertEqual([(row["name"], row["icon_key"], row["icon_category"]) for row in shared],
                         [("Walkie", "radio", "CONTROLE")])

    async def test_storage_lists_the_fichas_take_can_use(self):
        # as qt_app.refresh_storage: InventoryService.my_fichas (the GM: every ficha, in name order)
        self.assertEqual((await self._call("ana", "GET", "storage"))["fichas"],
                         [{"id": self.ana_sheet, "name": "Ana1", "main": True}])
        self.assertEqual((await self._call("caio", "GET", "storage"))["fichas"], [])
        gm = (await self._call("gm", "GET", "storage"))["fichas"]
        self.assertEqual(gm, jsonable(self.inv.my_fichas(self.gm)))
        self.assertEqual([f["name"] for f in gm], ["Ana1", "Bia1"])
        self.assertEqual([f["name"] for f in gm], sorted((f["name"] for f in gm), key=str.lower))

    async def test_arsenal_items_say_active_effect_and_new(self):
        gm = {item["name"]: item for item in (await self._call("gm", "GET", "arsenal"))["offer"]["items"]}
        self.assertIs(gm["Old"]["active"], False)               # (INTEGER 0 in the table)
        self.assertIs(gm["Medkit"]["active"], True)
        self.assertEqual(gm["Medkit"]["effect"], "CONSUMÍVEL: use: +1 VIDA")
        self.assertIs(gm["Medkit"]["is_new"], True)             # added just now
        self.assertIs(gm["Old"]["is_new"], False)               # inactive: no NEW badge

    async def test_another_players_rows_are_forbidden(self):
        knife = self.inv.give_item(self.ana_sheet, self.knife, 1, self.gm)
        kits = self.inv.give_item(self.ana_sheet, self.kit, 2, self.gm)
        rev = self.inv.give_item(self.ana_sheet, self.rev, 1, self.gm)
        message = {"error": "forbidden", "message": "That ficha belongs to someone else."}
        self.assertEqual(await self._call("bia", "GET", f"sheets/{self.ana_sheet}/inventory", status=403), message)
        for path, data in ((f"inventory/{knife}/equip", {"equipped": True}), (f"inventory/{kits}/use", None),
                           (f"inventory/{rev}/load", {"load": "Denso"}),
                           (f"inventory/{kits}/donate", {"quantity": 1}),
                           (f"inventory/{kits}/store", {"quantity": 1, "shared": True})):
            self.assertEqual(await self._call("bia", "POST", path, status=403, json=data), message, path)
        self.assertEqual(len(self._items(self.ana_sheet)), 3)                 # nothing moved
        # a STORAGE take into someone else's ficha
        await self._call("bia", "POST", f"inventory/{kits}/store", status=403, json={"quantity": 1, "shared": True})
        shared = self.inv.store_item(kits, 1, self.ana, shared=True)
        self.assertTrue(shared)
        row = self.inv.storage(self.bia)["shared"][0]
        body = await self._call("bia", "POST", f"storage/{row['id']}/take", status=403,
                                json={"sheet_id": self.ana_sheet, "quantity": 1})
        self.assertEqual(body, message)
        # the GM may (as on the PC)
        await self._call("gm", "GET", f"sheets/{self.ana_sheet}/inventory")
        body = await self._call("ana", "GET", "sheets/999/inventory", status=400)
        self.assertEqual(body["message"], "Ficha not found.")

    # ------------------------------------------------------------ research
    async def test_research_state_start_and_choice(self):
        research = ResearchService(self.db)
        body = await self._call("ana", "GET", "research")
        self.assertEqual(body, jsonable(research.research_state(self.ana)))
        nodes = {node["node_key"]: node for node in body["nodes"]}
        self.assertEqual(nodes["bsh_hereditario"]["status"], "LOCKED")
        self.assertTrue(nodes["bsh_hereditario"]["reason"].startswith("NEEDS "), nodes["bsh_hereditario"])
        self.assertTrue(all("status" in node and "reason" in node for node in body["nodes"]))
        self.assertEqual(body["ficha"]["name"], "Ana1")
        # a blocked node: the logic's reason
        body = await self._call("ana", "POST", "research/start", status=400, json={"node_key": "bsh_hereditario"})
        self.assertEqual(body["error"], "invalid")
        self.assertTrue(body["message"].startswith("Aprimoramento Hereditário: NEEDS "), body)
        # a node that needs a choice, started without one (Review Focus 4)
        research.grant_research(self.ana, "bsh_selecao", self.gm)
        self.ops.adjust_economy(self.ana, "DATA", 1000, "Grant", self.gm)
        body = await self._call("ana", "POST", "research/start", status=400, json={"node_key": "bsh_hereditario"})
        self.assertEqual(body, {"error": "invalid", "message":
                                "Aprimoramento Hereditário: pick the attribute (VIGOR, TÉCNICA, MENTE or NÚCLEO)."})
        self.assertEqual((await self._call("ana", "GET", "research"))["data"], 1020)       # nothing spent
        result = (await self._call("ana", "POST", "research/start",
                                   json={"node_key": "bsh_hereditario", "choice": "vigor"}))["result"]
        self.assertEqual(result, "DONE")
        node = next(n for n in (await self._call("ana", "GET", "research"))["nodes"]
                    if n["node_key"] == "bsh_hereditario")
        self.assertEqual((node["status"], node["choice"], node["reason"]), ("DONE", "vigor", "RESEARCHED"))
        for bad in ({}, {"node_key": 3}, {"node_key": ""}, {"node_key": "x", "choice": 4}):
            await self._call("ana", "POST", "research/start", status=400, json=bad)
        body = await self._call("ana", "POST", "research/start", status=400, json={"node_key": "nope"})
        self.assertEqual(body["message"], "That research does not exist.")
        # CHOICE: only for a researched node that asks for one, once (then only the GM)
        body = await self._call("ana", "POST", "research/choice", status=400,
                                json={"node_key": "bsh_selecao", "choice": "fogo"})
        self.assertEqual(body["message"], "That research doesn't ask for a choice here.")
        body = await self._call("ana", "POST", "research/choice", status=400,
                                json={"node_key": "pod_alternativa", "choice": "fogo"})
        self.assertEqual(body["message"], "Research it first.")
        with self.db.connect() as con:          # (Intensidade researched before 10.19: no power picked)
            con.execute("INSERT INTO user_research(user_id,node_key,status,ops_left,data_spent,started_at,"
                        "completed_at,choice) VALUES(?,?,'DONE',0,0,'x','x','')", (self.ana, "pod_alternativa"))
        self.assertEqual(await self._call("ana", "POST", "research/choice",
                                          json={"node_key": "pod_alternativa", "choice": "fogo"}),
                         {"result": "fogo"})
        body = await self._call("ana", "POST", "research/choice", status=400,
                                json={"node_key": "pod_alternativa", "choice": "gelo"})
        self.assertEqual(body["message"], "Already picked: only the GM can change it.")
        for bad in ({"node_key": "pod_alternativa"}, {"choice": "x"}, {"node_key": 1, "choice": "x"}):
            await self._call("ana", "POST", "research/choice", status=400, json=bad)
        # each player sees their own
        bia = await self._call("bia", "GET", "research")
        self.assertEqual(next(n for n in bia["nodes"] if n["node_key"] == "bsh_hereditario")["status"], "LOCKED")

    # ------------------------------------------------------------ plumbing
    async def test_services_cached_per_binding(self):
        binding = self.games["g1"]
        offline = server.GameBinding("x", "x", "motus", None, "offline")
        self.assertIsNone(offline.inventory)
        self.assertIsNone(offline.research)
        inventory = resources.inventory_for(binding)
        self.assertIs(resources.inventory_for(binding), inventory)
        self.assertIs(binding.inventory, inventory)
        self.assertIs(inventory.db, self.db)
        research = mobile_research.research_for(binding)
        self.assertIs(mobile_research.research_for(binding), research)
        self.assertIs(binding.research, research)
        self.assertIs(research.db, self.db)

    def test_jsonable(self):
        moment = datetime.datetime(2026, 12, 4, 10, 30, tzinfo=datetime.timezone.utc)
        value = {1: [moment, datetime.date(2026, 12, 4)], "n": decimal.Decimal("3"),
                 "f": decimal.Decimal("2.5"), "t": (1, "a", None, True)}
        self.assertEqual(jsonable(value), {"1": ["2026-12-04T10:30:00+00:00", "2026-12-04"], "n": 3, "f": 2.5,
                                           "t": [1, "a", None, True]})
        with self.db.connect() as con:
            row = con.execute("SELECT id, username FROM users WHERE id=?", (self.ana,)).fetchone()
        self.assertEqual(jsonable([row]), [{"id": self.ana, "username": "ana"}])
        json.dumps(jsonable(self.ops.arsenal_offer(self.ana)))

    async def test_api_level_four_or_later(self):
        self.assertGreaterEqual(API_LEVEL, 4)
        self.assertEqual(MIN_API, 1)
        for level in ("4", "3", "2", "1"):
            resp = await self.client.get("/api/hello", headers={"X-LSH-API": level})
            self.assertEqual(resp.status, 200, level)
        self.assertEqual(((await resp.json())["api"], (await resp.json())["min_api"]), (API_LEVEL, MIN_API))
        resp = await self.client.get("/api/hello", headers={"X-LSH-API": str(API_LEVEL + 1)})
        self.assertEqual(resp.status, 426)

    async def test_requires_session(self):
        routes = [("GET", "arsenal"), ("POST", "arsenal/cart/add"), ("POST", "arsenal/cart/remove"),
                  ("POST", "arsenal/cart/clear"), ("POST", "arsenal/buy"), ("POST", "arsenal/standard/save"),
                  ("POST", "arsenal/standard/apply"), ("GET", "economy/history"), ("GET", "sheets/1/inventory"),
                  ("POST", "inventory/1/equip"), ("POST", "inventory/1/use"), ("POST", "inventory/1/load"),
                  ("POST", "inventory/1/donate"), ("POST", "inventory/1/store"), ("GET", "storage"),
                  ("POST", "storage/1/take"), ("GET", "research"), ("POST", "research/start"),
                  ("POST", "research/choice")]
        for method, path in routes:
            body = await self._call(None, method, path, status=401, headers=API)
            self.assertEqual(body["error"], "unauthorized", path)
            body = await self._call(None, method, path, status=401,
                                    headers={**API, "Authorization": "Bearer nope"})
            self.assertEqual(body["error"], "unauthorized", path)


if __name__ == "__main__":
    unittest.main()

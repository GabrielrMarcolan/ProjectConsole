"""12.x phones stage 7a: the DOCUMENTS endpoints of the phone service (they call documents.py and
LSHDatabase as the signed-in user, as the PC DOCUMENTS screen does) and the watcher's documents event."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from database import LSHDatabase  # noqa: E402
from mobile import API_LEVEL, MIN_API  # noqa: E402
from mobile import live  # noqa: E402
from mobile import server  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from mobile.routes import jsonable  # noqa: E402
from mobile.sessions import SessionStore  # noqa: E402

ADMIN = "admin-token-for-tests"
API = {"X-LSH-API": str(API_LEVEL)}
G = "/api/g/g1"


FIELDS = [{"key": "n", "label": "N", "type": "document_number"}, {"key": "what", "label": "What", "type": "text"}]


class DocumentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        tmp = Path(self.folder.name)
        self.db = db = LSHDatabase(tmp / "x.sqlite3")
        self.gm = db.create_user("gm", "GM", "secure-password-000", rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = db.create_user("ana", "Ana", "secure-password-111", rank="AGENTE", role="AGENT",
                                  clearance=2, division="CONQUISTA")
        self.lead = db.create_user("lead", "Lead", "secure-password-222", rank="AGENTE", role="AGENT",
                                   clearance=4, division="CONQUISTA")
        self.open_doc = db.create_document("Open", "GENERAL", "GENERAL", 1, "hello", self.gm)
        self.high = db.create_document("High", "GENERAL", "GENERAL", 4, "secret", self.gm)
        self.other = db.create_document("Other", "GENERAL", "PESQUISA", 1, "elsewhere", self.gm)
        self.gone = db.create_document("Gone", "GENERAL", "GENERAL", 1, "bye", self.gm)
        db.delete_document(self.gone, self.gm)
        self.sessions = SessionStore(tmp / "sessions.sqlite3")
        self.bus = EventBus()
        self.games = {"g1": server.GameBinding("g1", "Main game", "motus", self.db, "ready")}

    async def asyncSetUp(self):
        app = server.make_app(self.games, self.sessions, self.bus, lambda: [], "12.0.0-test", ADMIN)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.tokens = {}
        for name, password in (("gm", "secure-password-000"), ("ana", "secure-password-111"),
                               ("lead", "secure-password-222")):
            resp = await self.client.post(f"{G}/login", headers=API, json={"username": name, "password": password})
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

    def _template(self, name="CASE", pattern="Case {n}: {what}"):
        self.db.save_template(name, "GENERAL", FIELDS, pattern, self.gm)

    # ------------------------------------------------------------ Review Focus 1
    async def test_unreachable_documents_one_answer_and_never_listed(self):
        for target in (self.high, self.other, self.gone, 99999):
            body = await self._call("ana", "GET", f"docs/{target}", status=403)
            self.assertEqual(body["message"], "Document not found or access denied.", target)
        self.assertEqual((await self._call("ana", "GET", "docs/abc", status=400))["error"], "invalid")
        titles = [d["title"] for d in (await self._call("ana", "GET", "docs"))["documents"]]
        self.assertEqual(titles, ["Open"])
        self.assertEqual((await self._call("ana", "GET", f"docs/{self.open_doc}"))["document"]["title"], "Open")
        # the lead (L4) sees the high one; the GM everything but the deleted one
        self.assertEqual((await self._call("lead", "GET", f"docs/{self.high}"))["document"]["body"], "secret")
        gm_titles = {d["title"] for d in (await self._call("gm", "GET", "docs"))["documents"]}
        self.assertEqual(gm_titles, {"Open", "High", "Other"})
        # resolve follows the same rule
        for ref in ("High", str(self.other), str(self.gone)):
            self.assertEqual((await self._call("ana", "GET", "docs/resolve", status=403,
                                               params={"ref": ref}))["message"], "Document not found or access denied.")
        found = await self._call("ana", "GET", "docs/resolve", params={"ref": "open"})
        self.assertEqual(found["document"]["id"], self.open_doc)

    async def test_list_flags_search_and_form(self):
        ana = await self._call("ana", "GET", "docs")
        self.assertEqual((ana["can_manage_templates"], ana["is_admin"]), (False, False))
        lead = await self._call("lead", "GET", "docs")
        self.assertEqual((lead["can_manage_templates"], lead["is_admin"]), (True, False))
        gm = await self._call("gm", "GET", "docs")
        self.assertEqual((gm["can_manage_templates"], gm["is_admin"]), (True, True))
        found = await self._call("gm", "GET", "docs", params={"q": "hell"})
        self.assertEqual([d["title"] for d in found["documents"]], ["Open"])
        form = await self._call("ana", "GET", "docs/form")
        self.assertEqual(form["clearance_max"], 2)
        self.assertIn("PERSONNEL", form["doc_types"])

    async def test_demoted_user_loses_access_at_once(self):
        await self._call("lead", "GET", f"docs/{self.high}")
        with self.db.connect() as con:
            con.execute("UPDATE users SET clearance=1 WHERE id=?", (self.lead,))
        await self._call("lead", "GET", f"docs/{self.high}", status=403)

    # ------------------------------------------------------------ create / edit / delete / history / trash
    async def test_create_edit_delete_restore_history(self):
        made = await self._call("ana", "POST", "docs", json={
            "title": "Mine", "doc_type": "GENERAL", "division": "GENERAL", "clearance": 2, "body": "v1"})
        new = made["id"]
        # above the player's own clearance: refused by the logic
        await self._call("ana", "POST", "docs", status=403, json={
            "title": "Too", "doc_type": "GENERAL", "division": "GENERAL", "clearance": 5, "body": "x"})
        await self._call("ana", "POST", "docs", status=400, json={
            "title": "Bad", "doc_type": "GENERAL", "division": "GENERAL", "clearance": "2", "body": "x"})
        doc = (await self._call("ana", "GET", f"docs/{new}"))["document"]
        saved = await self._call("ana", "PUT", f"docs/{new}", json={
            "title": "Mine 2", "body": "v2", "clearance": 2, "created_at": doc["created_at"],
            "expected_updated_at": doc["updated_at"]})
        self.assertEqual(saved, {"overwritten": None, "notice": None})
        # non-admin: history, trash and restore are refused with the logic's message
        for method, path in (("GET", f"docs/{new}/history"), ("GET", "docs/trash"),
                             ("POST", f"docs/trash/{self.gone}/restore")):
            body = await self._call("ana", method, path, status=403)
            self.assertEqual(body["message"], "Administrator privileges are required.", path)
        await self._call("ana", "POST", f"docs/trash/{self.open_doc}/restore", status=403)   # (not trashed: still 403)
        history = (await self._call("gm", "GET", f"docs/{new}/history"))["history"]
        self.assertEqual([h["title"] for h in history], ["Mine 2", "Mine"])   # (the current state, then v1)
        await self._call("ana", "DELETE", f"docs/{new}", status=204)
        await self._call("ana", "GET", f"docs/{new}", status=403)
        trash = (await self._call("gm", "GET", "docs/trash"))["documents"]
        self.assertEqual({d["title"] for d in trash}, {"Gone", "Mine 2"})
        self.assertEqual(await self._call("gm", "POST", f"docs/trash/{new}/restore"), {"restored": True})
        self.assertEqual(await self._call("gm", "POST", f"docs/trash/{new}/restore"), {"restored": False})
        await self._call("ana", "GET", f"docs/{new}")
        # other division / higher clearance / missing / trashed: one and the same answer
        hidden = "Document not found or access denied."
        put = {"title": "x", "body": "y", "clearance": 1}
        for target in (self.other, self.high, 99999, self.gone):
            for method, kwargs in (("DELETE", {}), ("PUT", {"json": put})):
                body = await self._call("ana", method, f"docs/{target}", status=403, **kwargs)
                self.assertEqual(body["message"], hidden, (method, target))
        # names next to the user ids
        doc = (await self._call("ana", "GET", f"docs/{new}"))["document"]
        self.assertEqual((doc["updated_by"], doc["updated_by_name"]), (self.gm, "GM"))
        history = (await self._call("gm", "GET", f"docs/{new}/history"))["history"]
        self.assertEqual([h["changed_by_name"] for h in history], ["GM", "Ana", "GM"][:len(history)])

    async def test_huge_reference_numbers_are_not_found(self):
        for ref in ("9" * 40, "template:" + "9" * 40, "CASE:" + "9" * 40):
            body = await self._call("ana", "GET", "docs/resolve", status=403, params={"ref": ref})
            self.assertEqual(body["message"], "Document not found or access denied.", ref)

    async def test_templates_list_needs_an_active_user(self):
        with self.db.connect() as con:
            con.execute("UPDATE users SET active=0 WHERE id=?", (self.ana,))
        await self._call("ana", "GET", "templates", status=401)   # (the session layer refuses first)

    async def test_typed_document(self):
        made = await self._call("ana", "POST", "docs", json={
            "title": "Op", "doc_type": "MISSION", "division": "GENERAL", "clearance": 1, "body": "go",
            "extra": {"mission_code": "M-1", "mission_status": "PLANNED", "allocation": 3}})
        self.assertEqual((await self._call("ana", "GET", f"docs/{made['id']}"))["document"]["doc_type"], "MISSION")
        await self._call("ana", "POST", "docs", status=400, json={
            "title": "Op", "doc_type": "MISSION", "division": "GENERAL", "clearance": 1, "body": "go",
            "extra": "x"})

    # ------------------------------------------------------------ Review Focus 2
    async def test_two_editors_at_once_shows_the_pc_text(self):
        doc = (await self._call("ana", "GET", f"docs/{self.open_doc}"))["document"]
        opened = doc["updated_at"]
        # the PC edits meanwhile
        self.db.edit_document(self.open_doc, "Open", "PC text", 1, self.gm)
        with self.db.connect() as con:      # (stamps have one-second resolution: make the PC's save a later one)
            con.execute("UPDATE documents SET updated_at=? WHERE id=?", ("2099-01-01T00:00:00+00:00", self.open_doc))
        saved = await self._call("ana", "PUT", f"docs/{self.open_doc}", json={
            "title": "Open", "body": "phone text", "clearance": 1, "created_at": doc["created_at"],
            "expected_updated_at": opened})
        self.assertEqual(saved["overwritten"], "GM")
        self.assertEqual(saved["notice"], (
            "Saved. GM also saved this document while you had it open: your text replaced theirs. "
            "Their version is kept in the document's VERSION HISTORY."))
        self.assertEqual((await self._call("ana", "GET", f"docs/{self.open_doc}"))["document"]["body"], "phone text")
        versions = (await self._call("gm", "GET", f"docs/{self.open_doc}/history"))["history"]
        self.assertEqual(len(versions), 3)       # (current, the phone's overwritten PC text, the original)
        await self._call("ana", "PUT", f"docs/{self.open_doc}", status=400, json={
            "title": "Open", "body": " ", "clearance": 1})
        # an empty "expected_updated_at" / "created_at" counts as not sent: no notice, no crash
        again = await self._call("ana", "PUT", f"docs/{self.open_doc}", json={
            "title": "Open", "body": "third", "clearance": 1, "created_at": "", "expected_updated_at": ""})
        self.assertEqual(again, {"overwritten": None, "notice": None})
        await self._call("ana", "PUT", f"docs/{self.high}", status=403, json={
            "title": "High", "body": "mine", "clearance": 4})
        # raising the clearance of a visible document keeps the database's own message
        body = await self._call("ana", "PUT", f"docs/{self.open_doc}", status=403, json={
            "title": "Open", "body": "up", "clearance": 5})
        self.assertNotEqual(body["message"], "Document not found or access denied.")

    # ------------------------------------------------------------ templates
    async def test_templates(self):
        self._template()
        self.assertEqual([t["name"] for t in (await self._call("ana", "GET", "templates"))["templates"]], ["CASE"])
        form = await self._call("ana", "GET", "templates/CASE/form")
        self.assertEqual(form["divisions"], ["GENERAL", "CONQUISTA"])
        self.assertEqual([f["key"] for f in form["fields"]], ["n", "what"])
        await self._call("ana", "GET", "templates/NOPE/form", status=400)
        made = await self._call("ana", "POST", "templates/CASE/documents", json={
            "title": "Case file", "division": "GENERAL", "clearance": 1, "timestamp": "",
            "values": {"n": 7, "what": "theft"}})
        doc = (await self._call("ana", "GET", f"docs/{made['id']}"))["document"]
        self.assertIn("Case 7: theft", doc["body"])
        await self._call("ana", "POST", "templates/CASE/documents", status=400, json={
            "title": "Dup", "division": "GENERAL", "clearance": 1, "timestamp": "",
            "values": {"n": 7, "what": "again"}})
        await self._call("ana", "POST", "templates/CASE/documents", status=403, json={
            "title": "Elsewhere", "division": "PESQUISA", "clearance": 1, "timestamp": "",
            "values": {"n": 8, "what": "x"}})
        await self._call("ana", "POST", "templates/NOPE/documents", status=400, json={
            "title": "X", "division": "GENERAL", "clearance": 1, "values": {}})
        listed = await self._call("ana", "GET", "docs", params={"template": "case"})
        self.assertEqual([d["id"] for d in listed["documents"]], [made["id"]])

    async def test_template_save_and_delete_need_l4(self):
        payload = {"doc_type": "GENERAL", "fields": FIELDS, "body_pattern": "Case {n}: {what}"}
        for method, path in (("PUT", "templates/NEW"), ("DELETE", "templates/NEW")):
            body = await self._call("ana", method, path, status=403, **({"json": payload} if method == "PUT" else {}))
            self.assertIn("clearance level 4", body["message"])
        self.assertIsInstance((await self._call("lead", "PUT", "templates/New_One", json=payload))["id"], int)
        await self._call("lead", "PUT", "templates/Bad", status=400,
                         json={**payload, "body_pattern": "{unknown}"})
        await self._call("lead", "PUT", "templates/Bad", status=400, json={**payload, "fields": "x"})
        self.assertEqual(await self._call("lead", "DELETE", "templates/New_One"), {"deleted": True})
        self.assertEqual(await self._call("lead", "DELETE", "templates/New_One"), {"deleted": False})

    async def test_template_name_is_url_decoded(self):
        self.db.save_template("Odd_Name", "GENERAL", FIELDS, "x {n} {what}", self.gm)
        await self._call("ana", "GET", "templates/Odd%5FName/form")
        self.assertEqual((await self._call("ana", "GET", "templates/Odd Name/form", status=400))["message"],
                         "Template not found.")      # (%20 reaches the logic as a space: no such template)

    # ------------------------------------------------------------ hello, session
    async def test_hello_api_and_requires_session(self):
        self.assertGreaterEqual(API_LEVEL, 7)
        resp = await self.client.get("/api/hello", headers=API)
        self.assertEqual(((await resp.json())["api"], (await resp.json())["min_api"]), (API_LEVEL, MIN_API))
        routes = [("GET", "docs"), ("GET", "docs/form"), ("GET", "docs/resolve"), ("GET", "docs/1"),
                  ("POST", "docs"), ("PUT", "docs/1"), ("DELETE", "docs/1"), ("GET", "docs/1/history"),
                  ("GET", "docs/trash"), ("POST", "docs/trash/1/restore"), ("GET", "templates"),
                  ("GET", "templates/X/form"), ("POST", "templates/X/documents"), ("PUT", "templates/X"),
                  ("DELETE", "templates/X")]
        for method, path in routes:
            for headers in (API, {**API, "Authorization": "Bearer nope"}):
                body = await self._call(None, method, path, status=401, headers=headers)
                self.assertEqual(body["error"], "unauthorized", path)


class DocumentWatcherTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = db = LSHDatabase(Path(self.folder.name) / "x.sqlite3")
        self.gm = db.create_user("gm", "GM", "secure-password-000", rank="AGENTE", role="ADMIN", clearance=5)
        self.doc = db.create_document("Open", "GENERAL", "GENERAL", 1, "hello", self.gm)
        self.watcher = live.GameWatcher(G, db, EventBus())
        self.watcher.prime()

    def tearDown(self):
        self.folder.cleanup()

    def _pass(self):
        return [e for e in self.watcher.poll_once() if e[0] == "documents"]

    def _fires(self):
        self.assertEqual(self._pass(), [("documents", {}, None, None)])
        self.assertEqual(self._pass(), [])

    def test_quiet_and_prime_skip_history(self):
        self.assertEqual(self._pass(), [])
        fresh = live.GameWatcher(G, self.db, EventBus())
        fresh.prime()
        self.assertEqual([e for e in fresh.poll_once() if e[0] == "documents"], [])

    def test_create(self):
        self.db.create_document("New", "GENERAL", "GENERAL", 1, "x", self.gm)
        self._fires()

    def test_edit(self):
        self.db.edit_document(self.doc, "Open", "changed", 1, self.gm)
        self._fires()

    def test_delete_and_restore(self):
        self.db.delete_document(self.doc, self.gm)
        self._fires()
        self.assertTrue(self.db.restore_document(self.doc, self.gm))
        self._fires()

    def test_template_save_and_delete(self):
        self.db.save_template("CASE", "GENERAL", FIELDS, "Case {n}: {what}", self.gm)
        self._fires()
        self.db.save_template("CASE", "GENERAL", FIELDS, "Case {n}", self.gm)
        self._fires()
        self.db.delete_template("CASE", self.gm)
        self._fires()


if __name__ == "__main__":
    unittest.main()

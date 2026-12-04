"""12.x phones stage 2: the chat endpoints of the phone service (they call OperationService)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import base64
import io
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from database import LSHDatabase  # noqa: E402
from mobile import API_LEVEL, MIN_API  # noqa: E402
from mobile import server  # noqa: E402
from mobile import chat  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from mobile.sessions import SessionStore  # noqa: E402
from operations import MAX_ATTACHMENT_BYTES, MAX_ATTACHMENTS, REACTIONS  # noqa: E402

ADMIN = "admin-token-for-tests"
API = {"X-LSH-API": "2"}
G = "/api/g/g1"


class ChatTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # (sync: password hashing would trip asyncio's slow-callback warnings inside the loop)
        self.folder = tempfile.TemporaryDirectory()
        tmp = Path(self.folder.name)
        self.db = LSHDatabase(tmp / "x.sqlite3")
        self.ana = self.db.create_user("ana", "Ana", "secure-password-111", rank="AGENTE",
                                       role="AGENT", clearance=2)
        self.bia = self.db.create_user("bia", "Bia", "secure-password-222", rank="AGENTE",
                                       role="AGENT", clearance=2)
        self.caio = self.db.create_user("caio", "Caio", "secure-password-333", rank="AGENTE",
                                        role="AGENT", clearance=2)
        self.gone = self.db.create_user("gone", "Gone", "secure-password-444", rank="AGENTE",
                                        role="AGENT", clearance=2)
        with self.db.connect() as con:
            con.execute("UPDATE users SET active=0 WHERE id=?", (self.gone,))
        self.sessions = SessionStore(tmp / "sessions.sqlite3")
        self.bus = EventBus()
        self.games = {"g1": server.GameBinding("g1", "Main game", "motus", self.db, "ready")}

    async def asyncSetUp(self):
        app = server.make_app(self.games, self.sessions, self.bus, lambda: [], "12.0.0-test", ADMIN)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.tokens = {}
        for name, password in (("ana", "secure-password-111"), ("bia", "secure-password-222"),
                               ("caio", "secure-password-333")):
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

    async def _dm(self, who="ana", other=None):
        body = await self._call(who, "POST", "chat/dm", json={"user_id": other or self.bia})
        return body["id"]

    async def _unread(self, who, cid):
        rows = (await self._call(who, "GET", "chat/conversations"))["conversations"]
        return next(row for row in rows if row["id"] == cid)

    # ------------------------------------------------------------------

    async def test_meta(self):
        body = await self._call("ana", "GET", "chat/meta")
        self.assertEqual(body, {"reactions": list(REACTIONS), "max_attachments": MAX_ATTACHMENTS,
                                "max_attachment_bytes": MAX_ATTACHMENT_BYTES, "max_text": 4000})
        self.assertEqual((body["max_attachments"], body["max_attachment_bytes"]), (4, 8388608))

    async def test_dm_send_and_read(self):
        cid = await self._dm()
        self.assertEqual(await self._dm(), cid)                         # (the same DM again)
        sent = await self._call("ana", "POST", f"chat/c/{cid}/messages", json={"text": "oi"})
        self.assertIsInstance(sent["id"], int)
        row = await self._unread("bia", cid)
        self.assertEqual((row["type"], row["unread_count"], row["dm_user_id"], row["dm_name"]),
                         ("DM", 1, self.ana, "Ana"))
        self.assertTrue(row["latest_unread_at"])
        for key in ("name", "squad_id", "created_by", "last_message_at"):
            self.assertIn(key, row)
        self.assertNotIn("conversation_type", row)
        messages = (await self._call("bia", "GET", f"chat/c/{cid}/messages"))["messages"]
        self.assertEqual(len(messages), 1)
        self.assertEqual((messages[0]["message_text"], messages[0]["sender_id"], messages[0]["id"]),
                         ("oi", self.ana, sent["id"]))
        self.assertEqual((messages[0]["attachments"], messages[0]["reactions"]), ([], []))
        self.assertEqual(messages[0]["display_name"], "Ana")
        row = await self._unread("bia", cid)
        self.assertEqual((row["unread_count"], row["latest_unread_at"]), (0, None))
        # after=n gives only the newer ones (and marks them read)
        second = (await self._call("ana", "POST", f"chat/c/{cid}/messages", json={"text": "tudo bem?"}))["id"]
        self.assertEqual((await self._unread("bia", cid))["unread_count"], 1)
        newer = (await self._call("bia", "GET", f"chat/c/{cid}/messages?after={sent['id']}"))["messages"]
        self.assertEqual([m["id"] for m in newer], [second])
        self.assertEqual((await self._unread("bia", cid))["unread_count"], 0)
        # a poll that brings nothing doesn't mark the chat read (as the PC: a message that
        # arrives between the read and the mark stays unread)
        ops = chat.operations_for(self.games["g1"])
        with mock.patch.object(ops, "mark_conversation_read", wraps=ops.mark_conversation_read) as marked:
            empty = await self._call("bia", "GET", f"chat/c/{cid}/messages?after={second}")
            self.assertEqual((empty["messages"], marked.call_count), ([], 0))
            await self._call("bia", "GET", f"chat/c/{cid}/messages")
            self.assertEqual(marked.call_count, 1)                     # (opening the chat does)
        # mark=0: the phone is in the background, the messages come but stay unread
        third = (await self._call("ana", "POST", f"chat/c/{cid}/messages", json={"text": "e ai?"}))["id"]
        quiet = (await self._call("bia", "GET", f"chat/c/{cid}/messages?after={second}&mark=0"))["messages"]
        self.assertEqual([m["id"] for m in quiet], [third])
        self.assertEqual((await self._unread("bia", cid))["unread_count"], 1)
        await self._call("bia", "GET", f"chat/c/{cid}/messages?mark=0")
        self.assertEqual((await self._unread("bia", cid))["unread_count"], 1)
        await self._call("bia", "GET", f"chat/c/{cid}/messages?after={second}&mark=1")
        self.assertEqual((await self._unread("bia", cid))["unread_count"], 0)
        # read / typing
        read = await self._call("ana", "POST", f"chat/c/{cid}/read")
        self.assertEqual(read, {"last_read_message_id": third})
        await self._call("bia", "POST", f"chat/c/{cid}/typing", status=204, json={"typing": True})
        typing = chat.operations_for(self.games["g1"]).typing_users(cid, self.ana)
        self.assertEqual([r["display_name"] for r in typing], ["Bia"])
        await self._call("bia", "POST", f"chat/c/{cid}/typing", status=204, json={"typing": False})
        self.assertEqual(list(chat.operations_for(self.games["g1"]).typing_users(cid, self.ana)), [])
        await self._call("bia", "POST", f"chat/c/{cid}/typing", status=400, json={"typing": "yes"})
        # caio is not in it
        body = await self._call("caio", "GET", f"chat/c/{cid}/messages", status=403)
        self.assertEqual(body, {"error": "forbidden", "message": "You are not a member of this conversation."})
        await self._call("caio", "POST", f"chat/c/{cid}/messages", status=403, json={"text": "x"})
        await self._call("caio", "POST", f"chat/c/{cid}/typing", status=403, json={"typing": True})
        await self._call("caio", "POST", f"chat/c/{cid}/read", status=403)

    async def test_group_members_leave_delete(self):
        gid = (await self._call("ana", "POST", "chat/groups",
                                json={"name": "Mesa", "member_ids": [self.bia, self.caio]}))["id"]
        row = await self._unread("caio", gid)
        self.assertEqual((row["type"], row["name"], row["created_by"]), ("GROUP", "Mesa", self.ana))
        members = (await self._call("bia", "GET", f"chat/c/{gid}/members"))["members"]
        self.assertEqual(len(members), 3)
        self.assertEqual(set(members[0]), {"id", "username", "display_name", "division", "rank"})
        self.assertEqual({m["id"] for m in members}, {self.ana, self.bia, self.caio})
        await self._call("caio", "POST", f"chat/c/{gid}/leave", status=204)
        body = await self._call("caio", "GET", f"chat/c/{gid}/messages", status=403)
        self.assertEqual(body["error"], "forbidden")
        body = await self._call("bia", "POST", f"chat/c/{gid}/delete", status=403)
        self.assertEqual(body["error"], "forbidden")
        await self._call("ana", "POST", f"chat/c/{gid}/delete", status=204)
        self.assertEqual((await self._call("ana", "GET", "chat/conversations"))["conversations"], [])
        # groups need a name and active members; a DM can't be left
        body = await self._call("ana", "POST", "chat/groups", status=400, json={"name": "", "member_ids": [self.bia]})
        self.assertEqual(body["message"], "A group needs a name and at least one other user.")
        await self._call("ana", "POST", "chat/groups", status=400, json={"name": "X", "member_ids": [self.gone]})
        await self._call("ana", "POST", "chat/groups", status=400, json={"name": "X", "member_ids": "2"})
        await self._call("ana", "POST", "chat/groups", status=400, json={"name": "x" * 61, "member_ids": [self.bia]})
        cid = await self._dm()
        await self._call("ana", "POST", f"chat/c/{cid}/leave", status=400)
        await self._call("ana", "POST", "chat/dm", status=400, json={"user_id": self.gone})
        await self._call("ana", "POST", "chat/dm", status=400, json={"user_id": self.ana})
        await self._call("ana", "POST", "chat/dm", status=400, json={"user_id": "2"})

    async def test_attachment_round_trip(self):
        cid = await self._dm()
        data = bytes(range(10))
        sent = await self._call("ana", "POST", f"chat/c/{cid}/messages", json={
            "text": "", "attachments": [{"file_name": "dados.bin", "mime_type": "application/octet-stream",
                                         "data_b64": base64.b64encode(data).decode(), "thumb_b64": "YWJj",
                                         "size_bytes": 999999}]})
        messages = (await self._call("bia", "GET", f"chat/c/{cid}/messages"))["messages"]
        self.assertEqual(messages[0]["id"], sent["id"])
        attachment = messages[0]["attachments"][0]
        self.assertEqual((attachment["file_name"], attachment["thumb_b64"], attachment["size_bytes"]),
                         ("dados.bin", "YWJj", 10))
        self.assertNotIn("data_b64", attachment)
        body = await self._call("bia", "GET", f"chat/attachments/{attachment['id']}")
        self.assertEqual((body["file_name"], body["mime_type"]), ("dados.bin", "application/octet-stream"))
        self.assertEqual(base64.b64decode(body["data_b64"]), data)
        body = await self._call("caio", "GET", f"chat/attachments/{attachment['id']}", status=403)
        self.assertEqual(body["error"], "forbidden")
        await self._call("bia", "GET", "chat/attachments/99999", status=400)
        # a file that isn't base64 is refused; a broken preview is dropped (the PC decodes it)
        body = await self._call("ana", "POST", f"chat/c/{cid}/messages", status=400, json={
            "text": "", "attachments": [{"file_name": "x", "mime_type": "x", "data_b64": "%%%"}]})
        self.assertEqual(body["error"], "invalid")
        await self._call("ana", "POST", f"chat/c/{cid}/messages", json={
            "text": "", "attachments": [{"file_name": "y", "mime_type": "x", "data_b64": "YWJj", "thumb_b64": "abc"}]})
        messages = (await self._call("bia", "GET", f"chat/c/{cid}/messages"))["messages"]
        self.assertEqual(messages[-1]["attachments"][0]["thumb_b64"], "")
        for bad in ("x", ["x"], [{"file_name": 5, "data_b64": "YWJj"}]):
            await self._call("ana", "POST", f"chat/c/{cid}/messages", status=400,
                             json={"text": "", "attachments": bad})

    async def test_validation_errors(self):
        cid = await self._dm()
        body = await self._call("ana", "POST", f"chat/c/{cid}/messages", status=400, json={"text": "  "})
        self.assertEqual(body, {"error": "invalid", "message": "Messages must contain 1 to 4000 characters."})
        await self._call("ana", "POST", f"chat/c/{cid}/messages", status=400, json={"text": "x" * 4001})
        one = {"file_name": "a", "mime_type": "text/plain", "data_b64": "YWJj"}
        body = await self._call("ana", "POST", f"chat/c/{cid}/messages", status=400,
                                json={"text": "x", "attachments": [one] * 5})
        self.assertEqual(body["message"], "At most 4 files per message.")
        await self._call("ana", "POST", f"chat/c/{cid}/messages", status=400, json={"text": 5})
        await self._call("ana", "POST", f"chat/c/{cid}/messages", status=400, data=b"{not json")
        await self._call("ana", "POST", f"chat/c/{cid}/messages", status=400, json=["oi"])
        for bad in ("abc", "0", "-1", "1.5", "99999999999999999999999"):
            body = await self._call("ana", "GET", f"chat/c/{bad}/messages", status=400)
            self.assertEqual(body["error"], "invalid")
        await self._call("ana", "GET", f"chat/c/{cid}/messages?after=x", status=400)
        await self._call("ana", "POST", "chat/messages/abc/reactions", status=400, json={"emoji": "👍"})
        mid = (await self._call("ana", "POST", f"chat/c/{cid}/messages", json={"text": "oi"}))["id"]
        body = await self._call("ana", "POST", f"chat/messages/{mid}/reactions", status=400, json={"emoji": "🙂"})
        self.assertEqual(body, {"error": "invalid", "message": "Unknown reaction."})
        body = await self._call("ana", "POST", f"chat/messages/{mid}/reactions", json={"emoji": "👍"})
        self.assertEqual(body, {"reactions": [{"emoji": "👍", "count": 1, "mine": True, "names": ["Ana"]}]})
        body = await self._call("ana", "POST", f"chat/messages/{mid}/reactions", json={"emoji": "👍"})
        self.assertEqual(body, {"reactions": []})                       # (a toggle)
        await self._call("caio", "POST", f"chat/messages/{mid}/reactions", status=403, json={"emoji": "👍"})

    async def test_body_limits(self):
        cid = await self._dm()
        three_mb = base64.b64encode(b"\x01" * (3 * 1024 * 1024)).decode()
        await self._call("ana", "POST", f"chat/c/{cid}/messages", json={
            "text": "big", "attachments": [{"file_name": "a.bin", "mime_type": "x", "data_b64": three_mb}]})
        body = await self._call("ana", "POST", "chat/dm", status=413, json={"user_id": self.bia, "pad": "x" * 100_000})
        self.assertEqual(body["error"], "too_large")

        async def chunks():                                             # (no Content-Length)
            yield b'{"user_id": 2}'
        body = await self._call("ana", "POST", "chat/dm", status=413, data=chunks())
        self.assertEqual(body["error"], "too_large")
        over = b'{"text":"x","pad":"' + b"x" * (chat.MAX_UPLOAD + 10) + b'"}'
        body = await self._call("ana", "POST", f"chat/c/{cid}/messages", status=413, data=io.BytesIO(over),
                                headers={**self._auth("ana"), "Content-Type": "application/json"})
        self.assertEqual(body["error"], "too_large")

    def test_upload_limit_covers_the_largest_message(self):
        """MAX_UPLOAD follows the logic's limits: the most files, each at its largest in base64
        with a full preview, plus the JSON around them."""
        largest = MAX_ATTACHMENTS * (4 * math.ceil(MAX_ATTACHMENT_BYTES / 3) + 200_000)
        self.assertGreaterEqual(chat.MAX_UPLOAD, largest + 64 * 1024)
        self.assertLess(chat.MAX_UPLOAD, largest + 4 * 1024 * 1024)

    async def test_four_full_size_files_fit(self):
        cid = await self._dm()
        size = MAX_ATTACHMENT_BYTES - MAX_ATTACHMENT_BYTES % 3      # (the largest the logic takes)
        one = {"file_name": "f.bin", "mime_type": "x", "thumb_b64": "YWJj" * 50_000,
               "data_b64": base64.b64encode(b"" * size).decode()}
        payload = json.dumps({"text": "x" * 4000, "attachments": [one] * MAX_ATTACHMENTS}).encode()
        self.assertGreater(len(payload), 40 * 1024 * 1024)              # (over the old 40 MiB limit)
        sent = await self._call("ana", "POST", f"chat/c/{cid}/messages", data=io.BytesIO(payload),
                                headers={**self._auth("ana"), "Content-Type": "application/json"})
        messages = (await self._call("bia", "GET", f"chat/c/{cid}/messages"))["messages"]
        self.assertEqual(messages[-1]["id"], sent["id"])
        self.assertEqual([a["size_bytes"] for a in messages[-1]["attachments"]], [size] * MAX_ATTACHMENTS)

    async def test_upload_over_limit_without_length(self):
        """A chunked upload is read up to MAX_UPLOAD, then aiohttp's 413 becomes JSON too_large."""
        cid = await self._dm()
        with mock.patch.object(chat, "MAX_UPLOAD", 4096):
            await self.client.close()
            app = server.make_app(self.games, self.sessions, self.bus, lambda: [], "v", ADMIN)
            self.client = TestClient(TestServer(app))
            await self.client.start_server()

        async def chunks():
            yield b'{"text":"x","pad":"'
            for _ in range(4):
                yield b"x" * 2048
            yield b'"}'
        body = await self._call("ana", "POST", f"chat/c/{cid}/messages", status=413, data=chunks(),
                                headers={**self._auth("ana"), "Content-Type": "application/json"})
        self.assertEqual(body["error"], "too_large")

    async def test_notifications_presence_users(self):
        cid = await self._dm()
        await self._call("ana", "POST", f"chat/c/{cid}/messages", json={"text": "oi"})
        body = await self._call("bia", "GET", "notifications?unread=1")
        self.assertEqual(body["unread"], 1)
        self.assertEqual(len(body["notifications"]), 1)
        note = body["notifications"][0]
        self.assertEqual((note["category"], note["actor_id"], note["actor_name"]), ("MESSAGE", self.ana, "Ana"))
        self.assertEqual(note["title"], "Message from Ana")
        await self._call("ana", "POST", f"chat/c/{cid}/messages", json={"text": "de novo"})
        body = await self._call("bia", "GET", "notifications")
        first, second = body["notifications"][1]["id"], body["notifications"][0]["id"]
        await self._call("bia", "POST", "notifications/read", status=204, json={"ids": [first]})
        self.assertEqual((await self._call("bia", "GET", "notifications"))["unread"], 1)
        await self._call("bia", "POST", "notifications/read", status=400, json={"ids": "x"})
        await self._call("bia", "POST", "notifications/read", status=204, json={})
        body = await self._call("bia", "GET", "notifications?unread=1")
        self.assertEqual((body["unread"], body["notifications"]), (0, []))
        self.assertEqual(len((await self._call("bia", "GET", "notifications"))["notifications"]), 2)
        self.assertNotEqual(first, second)
        online = (await self._call("bia", "POST", "presence"))["online"]
        self.assertIn(self.bia, online)
        self.assertNotIn(self.caio, online)
        users = (await self._call("bia", "GET", "users"))["users"]
        self.assertEqual({u["id"] for u in users}, {self.ana, self.bia, self.caio})
        self.assertEqual(set(users[0]), {"id", "username", "display_name", "rank", "division", "role"})

    async def test_avatars(self):
        ops = chat.operations_for(self.games["g1"])
        png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20).decode()
        version = ops.set_profile_picture(self.ana, png)
        body = await self._call("bia", "GET", f"avatars?ids={self.ana},{self.bia}")
        self.assertEqual(body["pictures"], {str(self.ana): {"version": version, "image_b64": png},
                                            str(self.bia): {"version": 0, "image_b64": ""}})
        body = await self._call("bia", "GET", f"avatars?ids={self.ana},{self.bia}&known={self.ana}:{version},{self.bia}:0")
        self.assertEqual(body, {"pictures": {}})
        self.assertEqual(await self._call("bia", "GET", "avatars"), {"pictures": {}})
        for query in ("ids=a", "ids=1&known=1", "ids=1&known=x:1", ",".join(["ids=1"] + [str(i) for i in range(1, 502)])):
            body = await self._call("bia", "GET", f"avatars?{query}", status=400)
            self.assertEqual(body["error"], "invalid")

    async def test_operations_cached_per_binding(self):
        binding = self.games["g1"]
        self.assertIsNone(server.GameBinding("x", "x", "motus", None, "offline").ops)
        first = chat.operations_for(binding)
        self.assertIs(chat.operations_for(binding), first)
        self.assertIs(binding.ops, first)
        self.assertIs(first.db, self.db)

    async def test_api_level_current(self):
        for level in ("2", "1"):                 # (a stage-2 phone keeps working)
            resp = await self.client.get("/api/hello", headers={"X-LSH-API": level})
            self.assertEqual(resp.status, 200, level)
        body = await resp.json()
        self.assertEqual((body["api"], body["min_api"]), (API_LEVEL, MIN_API))
        resp = await self.client.get("/api/hello", headers={"X-LSH-API": str(API_LEVEL + 1)})
        self.assertEqual(resp.status, 426)
        self.assertEqual((await resp.json())["error"], "service_too_old")

    async def test_requires_session(self):
        routes = [("GET", "chat/meta"), ("GET", "users"), ("GET", "chat/conversations"),
                  ("POST", "chat/dm"), ("POST", "chat/groups"), ("GET", "chat/c/1/messages"),
                  ("POST", "chat/c/1/messages"), ("POST", "chat/c/1/read"), ("POST", "chat/c/1/typing"),
                  ("GET", "chat/c/1/members"), ("POST", "chat/c/1/leave"), ("POST", "chat/c/1/delete"),
                  ("POST", "chat/messages/1/reactions"), ("GET", "chat/attachments/1"),
                  ("GET", "notifications"), ("POST", "notifications/read"), ("POST", "presence"),
                  ("GET", "avatars")]
        for method, path in routes:
            for headers in (API, {**API, "Authorization": "Bearer nope"}):
                resp = await self.client.request(method, f"{G}/{path}", headers=headers, json={})
                self.assertEqual(resp.status, 401, f"{method} {path}")
                self.assertEqual((await resp.json())["error"], "unauthorized")


if __name__ == "__main__":
    unittest.main()

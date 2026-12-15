"""12.x phones: the HTTP + WebSocket service (aiohttp) that runs on the GM's PC."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import asyncio
import json
import socket
import ssl
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from aiohttp import WSMsgType, WSServerHandshakeError  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from database import LSHDatabase  # noqa: E402
from mobile import API_LEVEL, MIN_API  # noqa: E402
from mobile import server  # noqa: E402
from mobile.events import EventBus  # noqa: E402
from mobile.sessions import SessionStore  # noqa: E402

ADMIN = "admin-token-for-tests"
API = {"X-LSH-API": str(API_LEVEL)}
MAX_EVENTS_AFTER_DROP = 50


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # (sync: password hashing would trip asyncio's slow-callback warnings inside the loop)
        self.folder = tempfile.TemporaryDirectory()
        tmp = Path(self.folder.name)
        self.db = LSHDatabase(tmp / "x.sqlite3")
        self.gm = self.db.create_user("gm", "Game Master", "secure-password-123", rank="AGENTE",
                                      role="ADMIN", clearance=5)
        self.alice = self.db.create_user("alice", "Alice", "secure-password-456", rank="AGENTE",
                                         role="AGENT", clearance=2)
        self.bob = self.db.create_user("bob", "Bob", "secure-password-789", rank="AGENTE",
                                       role="AGENT", clearance=2)
        self.sessions = SessionStore(tmp / "sessions.sqlite3")
        self.bus = EventBus()
        self.reloads = 0
        self.games = {
            "g1": server.GameBinding("g1", "Main game", "lsh", self.db, "ready"),
            "g2": server.GameBinding("g2", "Other game", "lsh", self.db, "ready"),
            "off": server.GameBinding("off", "Sleeping", "lsh", None, "offline"),
            "dnd": server.GameBinding("dnd", "Dungeon", "dnd5e", None, "system_unsupported"),
            "nope": server.GameBinding("nope", "Refused", "lsh", None, "refused"),
        }

    async def asyncSetUp(self):
        self.client = await self._client()

    async def _client(self):
        def reload():
            self.reloads += 1
        app = server.make_app(self.games, self.sessions, self.bus, lambda: ["100.64.0.0/10"],
                              "12.0.0-test", ADMIN, on_reload=reload)
        client = TestClient(TestServer(app))
        await client.start_server()
        return client

    async def asyncTearDown(self):
        await self.client.close()

    def tearDown(self):
        self.folder.cleanup()

    async def _login(self, username="alice", password="secure-password-456", game="g1"):
        resp = await self.client.post(f"/api/g/{game}/login", headers=API,
                                      json={"username": username, "password": password, "device": "Pixel"})
        return resp

    async def _token(self, username="alice", password="secure-password-456", game="g1"):
        resp = await self._login(username, password, game)
        self.assertEqual(resp.status, 200, await resp.text())
        return (await resp.json())["token"]

    @staticmethod
    def _auth(token):
        return {**API, "Authorization": f"Bearer {token}"}

    # ----- plain HTTP --------------------------------------------------------

    async def test_hello(self):
        resp = await self.client.get("/api/hello", headers=API)
        self.assertEqual(resp.status, 200)
        self.assertEqual(await resp.json(), {"service": "12.0.0-test", "api": API_LEVEL, "min_api": MIN_API})
        resp = await self.client.get("/api/g/g1/hello", headers=API)
        self.assertEqual(await resp.json(), {"name": "Main game", "system": "lsh", "state": "ready"})
        resp = await self.client.get("/api/g/off/hello", headers=API)
        self.assertEqual((await resp.json())["state"], "offline")

    async def test_api_level_too_old_and_too_new(self):
        for headers, code in (({}, "app_too_old"), ({"X-LSH-API": str(MIN_API - 1)}, "app_too_old"),
                              ({"X-LSH-API": "junk"}, "app_too_old"),
                              ({"X-LSH-API": str(API_LEVEL + 1)}, "service_too_old")):
            resp = await self.client.get("/api/hello", headers=headers)
            self.assertEqual(resp.status, 426, headers)
            self.assertEqual((await resp.json())["error"], code)

    async def test_unknown_game_404(self):
        for method, path in (("GET", "/api/g/zzz/hello"), ("POST", "/api/g/zzz/login"),
                             ("GET", "/api/g/zzz/me"), ("POST", "/api/g/zzz/logout")):
            resp = await self.client.request(method, path, headers=API,
                                              json={"username": "alice", "password": "x"})
            self.assertEqual(resp.status, 404, path)
            self.assertEqual((await resp.json())["error"], "unknown_game")

    async def test_login_ok_returns_token_and_user(self):
        resp = await self._login()
        self.assertEqual(resp.status, 200)
        body = await resp.json()
        self.assertTrue(body["token"])
        self.assertEqual(body["user"], {"id": self.alice, "username": "alice", "display_name": "Alice",
                                        "role": "AGENT", "is_admin": False})
        listed = self.sessions.list("g1")
        self.assertEqual([(s["user_id"], s["device"]) for s in listed], [(self.alice, "Pixel")])
        resp = await self._login("GM", "secure-password-123")   # (username is case-insensitive)
        self.assertTrue((await resp.json())["user"]["is_admin"])

    async def test_device_is_trimmed_and_defaulted(self):
        await self.client.post("/api/g/g1/login", headers=API,
                               json={"username": "alice", "password": "secure-password-456"})
        await self.client.post("/api/g/g1/login", headers=API,
                               json={"username": "alice", "password": "secure-password-456",
                                     "device": "  " + "x" * 200 + "  "})
        devices = sorted(s["device"] for s in self.sessions.list("g1"))
        self.assertEqual(devices, sorted(["phone", "x" * 80]))

    async def test_bad_login_401(self):
        resp = await self._login(password="wrong-password")
        self.assertEqual(resp.status, 401)
        body = await resp.json()
        self.assertEqual(body["error"], "bad_login")
        self.assertNotIn("wrong-password", await resp.text())
        resp = await self._login(username="ghost")
        self.assertEqual((await resp.json())["error"], "bad_login")
        for payload in ({"username": 5, "password": "x"}, {"username": "alice"}, ["alice"]):
            resp = await self.client.post("/api/g/g1/login", headers=API, json=payload)
            self.assertEqual(resp.status, 400, payload)
            self.assertEqual((await resp.json())["error"], "bad_request")
        resp = await self.client.post("/api/g/g1/login", headers=API, data=b"{not json")
        self.assertEqual(resp.status, 400)

    async def test_rate_limit_after_5_failures(self):
        for _ in range(5):
            resp = await self._login(username="Alice", password="nope")
            self.assertEqual(resp.status, 401)
        resp = await self._login()                      # (right password, still blocked)
        self.assertEqual(resp.status, 429)
        self.assertEqual((await resp.json())["error"], "rate_limited")
        self.assertIn("Retry-After", resp.headers)
        resp = await self._login(username="bob", password="nope")
        self.assertEqual(resp.status, 401)
        # the window passes
        later = server._clock() + server.RATE_WINDOW_S + 1
        with mock.patch.object(server, "_clock", return_value=later):
            resp = await self._login()
        self.assertEqual(resp.status, 200)

    async def test_offline_game_503(self):
        resp = await self._login(game="off")
        self.assertEqual(resp.status, 503)
        self.assertEqual((await resp.json())["error"], "game_offline")

    async def test_unsupported_system_403(self):
        resp = await self._login(game="dnd")
        self.assertEqual(resp.status, 403)
        self.assertEqual((await resp.json())["error"], "system_unsupported")
        resp = await self._login(game="nope")
        self.assertEqual(resp.status, 403)
        self.assertEqual((await resp.json())["error"], "refused")

    async def test_me_requires_token(self):
        for headers in (API, {**API, "Authorization": "Bearer"}, {**API, "Authorization": "Basic abc"},
                        self._auth("not-a-token")):
            resp = await self.client.get("/api/g/g1/me", headers=headers)
            self.assertEqual(resp.status, 401, headers)
            self.assertEqual((await resp.json())["error"], "unauthorized")
        token = await self._token()
        resp = await self.client.get("/api/g/g1/me", headers=self._auth(token))
        self.assertEqual(resp.status, 200)
        self.assertEqual((await resp.json())["user"]["username"], "alice")

    async def test_token_only_works_for_its_game(self):
        token = await self._token(game="g1")
        resp = await self.client.get("/api/g/g2/me", headers=self._auth(token))
        self.assertEqual(resp.status, 401)

    async def test_logout_revokes(self):
        token = await self._token()
        resp = await self.client.post("/api/g/g1/logout", headers=self._auth(token))
        self.assertEqual(resp.status, 204)
        resp = await self.client.get("/api/g/g1/me", headers=self._auth(token))
        self.assertEqual(resp.status, 401)

    async def test_deactivated_user_loses_session(self):
        token = await self._token()
        with self.db.connect() as con:
            con.execute("UPDATE users SET active=0 WHERE id=?", (self.alice,))
        resp = await self.client.get("/api/g/g1/me", headers=self._auth(token))
        self.assertEqual(resp.status, 401)
        self.assertEqual(self.sessions.list("g1"), [])
        with self.db.connect() as con:                  # (reactivating doesn't revive the token)
            con.execute("UPDATE users SET active=1 WHERE id=?", (self.alice,))
        resp = await self.client.get("/api/g/g1/me", headers=self._auth(token))
        self.assertEqual(resp.status, 401)

    async def test_forbidden_network(self):
        with mock.patch.object(server, "peer_allowed", return_value=False):
            resp = await self.client.get("/api/hello", headers=API)
        self.assertEqual(resp.status, 403)
        self.assertEqual((await resp.json())["error"], "forbidden_network")

    async def test_unmarked_game_route_needs_token(self):
        """Deny by default: a route under /api/g/ is bearer-only unless marked public."""
        await self.client.close()
        app = server.make_app(self.games, self.sessions, self.bus, lambda: [], "v", ADMIN)

        async def secret(request):
            return server.web.json_response({"user": request[server.USER_KEY]["username"]})
        app.router.add_get("/api/g/{game}/secret", secret)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        resp = await self.client.get("/api/g/g1/secret", headers=API)
        self.assertEqual(resp.status, 401)
        self.assertEqual((await resp.json())["error"], "unauthorized")
        token = await self._token()
        resp = await self.client.get("/api/g/g1/secret", headers=self._auth(token))
        self.assertEqual((resp.status, await resp.json()), (200, {"user": "alice"}))
        resp = await self.client.get("/api/g/g1/hello", headers=API)      # (public)
        self.assertEqual(resp.status, 200)

    async def test_networks_are_read_off_the_request_path(self):
        """The allowed networks (mobile.json + PowerShell adapters) are computed in a worker
        thread at startup, every CIDR_REFRESH_S and on reload; requests read the cached list."""
        await self.client.close()
        calls, lists = [], [["100.64.0.0/10"]]
        loop_thread = threading.get_ident()

        def compute():
            calls.append(threading.get_ident())
            return list(lists[-1])
        app = server.make_app(self.games, self.sessions, self.bus, compute, "v", ADMIN)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.assertEqual(len(calls), 1)                        # (the startup refresh)
        seen = []
        real = server.peer_allowed

        def spy(ip, cidrs):
            seen.append(list(cidrs))
            return real(ip, cidrs)
        with mock.patch.object(server, "peer_allowed", spy):
            for _ in range(5):
                self.assertEqual((await self.client.get("/api/hello", headers=API)).status, 200)
            self.assertEqual(len(calls), 1)                    # (never from a request)
            self.assertEqual(seen[-1], ["100.64.0.0/10"])
            lists.append(["10.0.0.0/8"])
            resp = await self.client.post("/admin/reload", headers={"X-LSH-Admin": ADMIN})
            self.assertEqual(resp.status, 204)
            self.assertTrue(await self._wait_until(lambda: self._calls_at_least(calls, 2)))
            await self.client.get("/api/hello", headers=API)
        self.assertEqual(seen[-1], ["10.0.0.0/8"])
        self.assertNotIn(loop_thread, calls)                   # (worker threads only)
        with mock.patch.object(server, "CIDR_REFRESH_S", 0.05):
            await self.client.close()
            self.client = TestClient(TestServer(server.make_app(self.games, self.sessions, self.bus, compute,
                                                                "v", ADMIN)))
            await self.client.start_server()
            before = len(calls)
            self.assertTrue(await self._wait_until(lambda: self._calls_at_least(calls, before + 2)))

    @staticmethod
    async def _calls_at_least(calls, n):
        return len(calls) >= n

    async def test_unknown_route_is_json(self):
        resp = await self.client.get("/api/nothing-here", headers=API)
        self.assertEqual(resp.status, 404)
        self.assertEqual((await resp.json())["error"], "not_found")

    # ----- WebSocket ---------------------------------------------------------

    async def _ws(self, token, game="g1"):
        return await self.client.ws_connect(f"/api/g/{game}/ws", headers=self._auth(token))

    async def _resume_new(self, ws, game="g1"):
        """Resume as a new reader (after 0): the first frame is a resync to the newest id."""
        await ws.send_json({"type": "resume", "after": 0})
        self.assertEqual(await asyncio.wait_for(ws.receive_json(), 5),
                         {"type": "resync", "id": self.bus.latest(game)})

    async def test_ws_resume_and_live_notice(self):
        self.bus.publish("g1", "chat", {"n": 1})
        self.bus.publish("g1", "chat", {"n": 2})
        token = await self._token()
        ws = await self._ws(token)
        await ws.send_json({"type": "resume", "after": 1})
        first = await asyncio.wait_for(ws.receive_json(), 5)
        self.assertEqual((first["id"], first["type"], first["data"]), (2, "chat", {"n": 2}))
        resp = await self.client.post("/admin/notice", headers={"X-LSH-Admin": ADMIN},
                                      json={"game_id": "g1", "title": "Session", "body": "Tonight 20h"})
        self.assertEqual(resp.status, 200)
        notice_id = (await resp.json())["id"]
        live = await asyncio.wait_for(ws.receive_json(), 5)
        self.assertEqual(live, {"id": notice_id, "type": "notice", "data": {},
                                "notify": {"title": "Session", "body": "Tonight 20h"}})
        await ws.close()

    async def test_ws_events_only_for_their_user_and_game(self):
        token = await self._token()
        ws = await self._ws(token)
        await self._resume_new(ws)
        self.bus.publish("g1", "dm", {"secret": 1}, users=[self.bob])
        self.bus.publish("g2", "chat", {"other": 1})
        self.bus.publish("g1", "dm", {"mine": 1}, users=[self.alice])
        got = await asyncio.wait_for(ws.receive_json(), 5)
        self.assertEqual(got["data"], {"mine": 1})
        await ws.close()

    async def test_ws_resync_when_too_old(self):
        self.bus = EventBus(capacity=3)
        await self.client.close()
        self.client = await self._client()
        for n in range(5):
            self.bus.publish("g1", "chat", {"n": n})
        token = await self._token()
        ws = await self._ws(token)
        await ws.send_json({"type": "resume", "after": 1})
        # (the resync carries the newest id, so the phone's cursor moves past the gap)
        self.assertEqual(await asyncio.wait_for(ws.receive_json(), 5), {"type": "resync", "id": 5})
        self.bus.publish("g1", "chat", {"n": 99})
        self.assertEqual((await asyncio.wait_for(ws.receive_json(), 5))["data"], {"n": 99})
        await ws.close()

    async def test_ws_resync_after_service_restart(self):
        # (the bus is in memory: after a restart ids start again at 1, below what the phone saw)
        self.bus.publish("g1", "chat", {"n": 1})
        self.bus.publish("g1", "chat", {"n": 2})
        token = await self._token()
        ws = await self._ws(token)
        await ws.send_json({"type": "resume", "after": 250})
        self.assertEqual(await asyncio.wait_for(ws.receive_json(), 5), {"type": "resync", "id": 2})
        resp = await self.client.post("/admin/notice", headers={"X-LSH-Admin": ADMIN},
                                      json={"game_id": "g1", "title": "Back", "body": "PC restarted"})
        self.assertEqual(resp.status, 200)
        live = await asyncio.wait_for(ws.receive_json(), 5)
        self.assertEqual((live["id"], live["type"], live["notify"]),
                         (3, "notice", {"title": "Back", "body": "PC restarted"}))
        await ws.close()

    async def test_ws_new_reader_gets_no_backlog(self):
        """after 0 (every sign-in / restore): a resync to the newest id, then live events only,
        so old notices don't flash as banners each time a game is opened."""
        self.bus.publish("g1", "notice", {}, notify={"title": "Old", "body": "1"})
        self.bus.publish("g1", "notice", {}, notify={"title": "Old", "body": "2"})
        token = await self._token()
        ws = await self._ws(token)
        await ws.send_json({"type": "resume", "after": 0})
        self.assertEqual(await asyncio.wait_for(ws.receive_json(), 5), {"type": "resync", "id": 2})
        resp = await self.client.post("/admin/notice", headers={"X-LSH-Admin": ADMIN},
                                      json={"game_id": "g1", "title": "New", "body": "live"})
        self.assertEqual(resp.status, 200)
        live = await asyncio.wait_for(ws.receive_json(), 5)
        self.assertEqual((live["id"], live["notify"]), (3, {"title": "New", "body": "live"}))
        await ws.close()

    async def _subscribers(self, game="g1"):
        state = self.bus._games.get(game)
        return list(state.subscribers) if state else []

    async def _wait_until(self, check, seconds=5.0):
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while loop.time() < end:
            if await check():
                return True
            await asyncio.sleep(0.02)
        return False

    async def test_stalled_phone_is_dropped(self):
        """A phone that stops reading (send never completes) is cut off after SEND_TIMEOUT_S:
        transport aborted, subscription removed, so the queue can't grow and a revoked
        session can't stay subscribed."""
        token = await self._token()
        self.bus.publish("g1", "chat", {"n": 0})
        sent = asyncio.Event()

        async def hang(ws_self, *args, **kwargs):
            sent.set()
            await asyncio.Event().wait()               # (a peer with a zero TCP window)

        with mock.patch.object(server, "SEND_TIMEOUT_S", 0.2), \
                mock.patch.object(server.web.WebSocketResponse, "send_json", hang):
            ws = await self._ws(token)
            await ws.send_json({"type": "resume", "after": 1})
            self.assertTrue(await self._wait_until(lambda: self._has_subscribers()))
            self.bus.publish("g1", "chat", {"n": 1})
            await asyncio.wait_for(sent.wait(), 5)
            self.assertTrue(await self._wait_until(lambda: self._no_subscribers()))
            msg = await asyncio.wait_for(ws.receive(), 5)
        self.assertIn(msg.type, (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR))
        for _ in range(MAX_EVENTS_AFTER_DROP):
            self.bus.publish("g1", "chat", {})         # (nobody left to queue for)
        self.assertEqual(await self._subscribers(), [])

    async def _has_subscribers(self):
        return bool(await self._subscribers())

    async def _no_subscribers(self):
        return not await self._subscribers()

    async def test_ws_requires_token(self):
        for headers in (API, self._auth("bad")):
            with self.assertRaises(WSServerHandshakeError) as caught:
                await self.client.ws_connect("/api/g/g1/ws", headers=headers)
            self.assertEqual(caught.exception.status, 401)

    async def test_shutdown_closes_open_sockets_fast(self):
        """11.1.1: stopping the service with a phone connected used to wait for aiohttp's 60 s
        shutdown timeout; now every socket gets 1012 (the phone retries) and cleanup is quick."""
        token = await self._token()
        ws = await self._ws(token)
        await self._resume_new(ws)
        self.assertEqual(len(self.client.app[server.SOCKETS_KEY]), 1)
        started = time.monotonic()
        closing = asyncio.ensure_future(self.client.server.close())
        msg = await asyncio.wait_for(ws.receive(), 5)
        await asyncio.wait_for(closing, 10)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(msg.type, WSMsgType.CLOSE)
        self.assertEqual(ws.close_code, 1012)
        self.assertEqual(len(self.client.app[server.SOCKETS_KEY]), 0)

    async def _closed_with(self, ws):
        msg = await asyncio.wait_for(ws.receive(), 5)
        self.assertEqual(msg.type, WSMsgType.CLOSE)
        return ws.close_code

    async def test_ws_unknown_or_refused_game_closes_4403(self):
        # (permanent: the phone stops trying)
        token = await self._token()
        for game, reason in (("zzz", "unknown_game"), ("nope", "refused"), ("dnd", "system_unsupported")):
            ws = await self._ws(token, game)
            msg = await asyncio.wait_for(ws.receive(), 5)
            self.assertEqual((msg.type, ws.close_code, msg.extra), (WSMsgType.CLOSE, 4403, reason), game)
        self.assertNotIn("zzz", self.bus._games)

    async def test_ws_offline_game_closes_1013(self):
        # (temporary, e.g. PostgreSQL not up yet after a PC restart: the phone retries)
        token = await self._token()
        self.games["g2"] = server.GameBinding("g2", "Other game", "lsh", None, "ready")   # (no db yet)
        for game in ("off", "g2"):
            ws = await self._ws(token, game)
            self.assertEqual(await self._closed_with(ws), 1013, game)

    async def test_ws_game_unavailable_mid_session(self):
        for state, code in (("offline", 1013), ("refused", 4403), ("system_unsupported", 4403)):
            self.games["g1"] = server.GameBinding("g1", "Main game", "lsh", self.db, "ready")
            token = await self._token()
            with mock.patch.object(server, "SESSION_RECHECK_S", 0.1):
                ws = await self._ws(token)
                await self._resume_new(ws)
                self.assertTrue(await self._wait_until(lambda: self._has_subscribers()))
                self.games["g1"] = server.GameBinding("g1", "Main game", "lsh",
                                                      None if state == "offline" else self.db, state)
                self.assertEqual(await self._closed_with(ws), code, state)
            self.assertTrue(await self._wait_until(lambda: self._no_subscribers()), state)

    async def test_revoked_session_closes_socket(self):
        token = await self._token()
        with mock.patch.object(server, "SESSION_RECHECK_S", 0.1):
            ws = await self._ws(token)
            await self._resume_new(ws)
            self.sessions.revoke(self.sessions.list("g1")[0]["id"])
            msg = await asyncio.wait_for(ws.receive(), 5)
        self.assertEqual(msg.type, WSMsgType.CLOSE)
        self.assertEqual(ws.close_code, 4401)
        game = self.bus._games.get("g1")
        self.assertEqual(game.subscribers if game else [], [])

    async def test_deactivated_user_closes_socket(self):
        token = await self._token()
        with mock.patch.object(server, "SESSION_RECHECK_S", 0.1):
            ws = await self._ws(token)
            await self._resume_new(ws)
            with self.db.connect() as con:
                con.execute("UPDATE users SET active=0 WHERE id=?", (self.alice,))
            msg = await asyncio.wait_for(ws.receive(), 5)
        self.assertEqual(msg.type, WSMsgType.CLOSE)
        self.assertEqual(ws.close_code, 4401)

    async def test_ws_bad_resume_closes(self):
        token = await self._token()
        ws = await self._ws(token)
        await ws.send_json({"type": "resume", "after": "x"})
        msg = await asyncio.wait_for(ws.receive(), 5)
        self.assertEqual(msg.type, WSMsgType.CLOSE)

    # ----- admin -------------------------------------------------------------

    async def test_admin_requires_token(self):
        for headers in ({}, {"X-LSH-Admin": "wrong"}, {"X-LSH-Admin": ""}):
            resp = await self.client.post("/admin/reload", headers=headers)
            self.assertEqual(resp.status, 403, headers)
            self.assertEqual((await resp.json())["error"], "forbidden")
            resp = await self.client.post("/admin/notice", headers=headers,
                                          json={"game_id": "g1", "title": "t", "body": "b"})
            self.assertEqual(resp.status, 403)
        self.assertEqual(self.reloads, 0)
        resp = await self.client.post("/admin/reload", headers={"X-LSH-Admin": ADMIN})
        self.assertEqual(resp.status, 204)
        self.assertEqual(self.reloads, 1)
        resp = await self.client.post("/admin/notice", headers={"X-LSH-Admin": ADMIN},
                                      json={"game_id": "zzz", "title": "t", "body": "b"})
        self.assertEqual(resp.status, 404)

    async def test_admin_needs_loopback(self):
        with mock.patch.object(server, "_is_loopback", return_value=False):
            resp = await self.client.post("/admin/reload", headers={"X-LSH-Admin": ADMIN})
        self.assertEqual(resp.status, 403)
        self.assertEqual(self.reloads, 0)

    async def test_empty_admin_token_never_matches(self):
        await self.client.close()
        app = server.make_app(self.games, self.sessions, self.bus, lambda: [], "v", "")
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        resp = await self.client.post("/admin/reload", headers={"X-LSH-Admin": ""})
        self.assertEqual(resp.status, 403)


class PeerTests(unittest.TestCase):
    def test_peer_allowed(self):
        self.assertTrue(server.peer_allowed("100.101.1.2", ["100.64.0.0/10"]))
        self.assertFalse(server.peer_allowed("8.8.8.8", ["100.64.0.0/10"]))
        self.assertTrue(server.peer_allowed("127.0.0.1", []))
        self.assertTrue(server.peer_allowed("::1", []))
        self.assertTrue(server.peer_allowed("::ffff:100.101.1.2", ["100.64.0.0/10"]))
        self.assertFalse(server.peer_allowed("", ["0.0.0.0/0"]))
        self.assertFalse(server.peer_allowed(None, ["0.0.0.0/0"]))
        self.assertFalse(server.peer_allowed("8.8.8.8", ["garbage"]))


class AllowedNetworksTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_vpn_logs_one_line_and_keeps_the_list(self):
        answers = [["100.64.0.0/10"], ValueError("The network adapter 'Tailscale' was not found."),
                   ValueError("The network adapter 'Tailscale' was not found."), ["10.0.0.0/8"]]

        def compute():
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        networks = server.AllowedNetworks(compute)
        with self.assertLogs("lsh.mobile.server", "INFO") as logs:
            for _ in range(4):
                await networks.refresh()
                if len(answers) == 1:
                    self.assertEqual(networks.current(), ["100.64.0.0/10"])
        self.assertEqual(networks.current(), ["10.0.0.0/8"])
        warnings = [line for line in logs.output if line.startswith("WARNING")]
        self.assertEqual(len(warnings), 1)                 # (not one per refresh)
        self.assertNotIn("Traceback", "\n".join(logs.output))
        self.assertTrue(any("can be read again" in line for line in logs.output))


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class RunnerTests(unittest.TestCase):
    def setUp(self):
        from mobile import config, runner
        self.config, self.runner = config, runner
        self.folder = tempfile.TemporaryDirectory()
        self.tmp = Path(self.folder.name)
        self.port = _free_port()
        self.config.save_config(self.config.MobileConfig(port=self.port, mode="local", games=["x"]))
        for name in ("service.stop",):
            (self.config.mobile_folder() / name).unlink(missing_ok=True)
        self.stop = threading.Event()
        self.thread = None
        self.result = []
        # (never touch the developer's real HKCU Run value)
        patcher = mock.patch.object(self.config, "set_start_with_windows")
        self.autostart = patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.stop.set()
        if self.thread is not None:
            self.thread.join(15)
        self.folder.cleanup()

    def _binding(self, state="ready", db=None):
        return server.GameBinding("x", "Test game", "lsh", db, state)

    def _start(self, opener, retry_every=10.0):
        patcher = mock.patch.object(self.runner, "open_game", opener)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.thread = threading.Thread(
            target=lambda: self.result.append(self.runner.run_mobile_service("t", self.stop, retry_every)))
        self.thread.start()

    def _get(self, path, admin=False, method="GET", data=None, wait=10):
        crt, _key = self.config.ensure_certificate()
        ctx = ssl.create_default_context(cafile=str(crt))
        ctx.check_hostname = False
        headers = {"X-LSH-API": "1"}
        request = urllib.request.Request(f"https://127.0.0.1:{self.port}{path}", headers=headers,
                                         method=method, data=data)
        end = time.monotonic() + wait
        while True:
            try:
                with urllib.request.urlopen(request, context=ctx, timeout=3) as resp:
                    return resp.status, resp.read()
            except urllib.error.HTTPError as exc:
                try:
                    return exc.code, exc.read()
                finally:
                    exc.close()
            except OSError:
                if time.monotonic() > end:
                    raise
                time.sleep(0.1)

    def test_tls_end_to_end(self):
        from mobile import control
        db = LSHDatabase(self.tmp / "x.sqlite3")
        self._start(lambda entry_id: self._binding("ready", db))
        status, body = self._get("/api/hello")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["service"], "t")
        status, body = self._get("/api/g/x/hello")
        self.assertEqual(json.loads(body)["state"], "ready")
        self.assertTrue(control.send_notice("x", "Title", "Body"))
        self.assertFalse(control.send_notice("nope", "Title", "Body"))
        self.assertTrue(control.reload())
        self.stop.set()
        self.thread.join(15)
        self.assertEqual(self.result, [0])

    def test_offline_game_recovers(self):
        calls = []

        def opener(entry_id):
            calls.append(entry_id)
            return self._binding("offline" if len(calls) <= 2 else "ready")
        self._start(opener, retry_every=0.1)
        self._get("/api/hello")
        end = time.monotonic() + 5
        state = None
        while time.monotonic() < end:
            state = json.loads(self._get("/api/g/x/hello")[1])["state"]
            if state == "ready":
                break
            time.sleep(0.1)
        self.assertEqual(state, "ready")
        self.assertGreaterEqual(len(calls), 3)

    def _ws_close(self, path):
        """(message type, close code) of a WebSocket to the running service."""
        import aiohttp
        crt, _key = self.config.ensure_certificate()

        async def go():
            ctx = ssl.create_default_context(cafile=str(crt))
            ctx.check_hostname = False
            async with aiohttp.ClientSession() as http:
                async with http.ws_connect(f"wss://127.0.0.1:{self.port}{path}", ssl=ctx,
                                           headers={"X-LSH-API": "1", "Authorization": "Bearer x"}) as ws:
                    msg = await asyncio.wait_for(ws.receive(), 5)
                    return msg.type, ws.close_code
        return asyncio.run(go())

    def test_startup_window_answers_offline(self):
        """While a game is still being opened (PostgreSQL slow after a PC restart) the service
        already listens: the game is "offline" (HTTP 503, WebSocket 1013: the phone retries),
        never "unknown" (404 / 4403: the phone would give up and turn background mode off)."""
        release, opening = threading.Event(), threading.Event()

        def opener(entry_id):
            opening.set()
            release.wait(10)
            return self._binding("ready", LSHDatabase(self.tmp / "slow.sqlite3"))
        self._start(opener)
        try:
            self.assertTrue(opening.wait(10))
            status, body = self._get("/api/g/x/hello")
            self.assertEqual((status, json.loads(body)["state"]), (200, "offline"))
            status, body = self._get("/api/g/x/login", method="POST", data=b"{}")
            self.assertEqual((status, json.loads(body)["error"]), (503, "game_offline"))
            self.assertEqual(self._ws_close("/api/g/x/ws"), (WSMsgType.CLOSE, 1013))
        finally:
            release.set()
        end = time.monotonic() + 5
        while time.monotonic() < end and json.loads(self._get("/api/g/x/hello")[1])["state"] != "ready":
            time.sleep(0.05)
        self.assertEqual(json.loads(self._get("/api/g/x/hello")[1])["state"], "ready")

    def test_service_bus_keeps_a_big_ring(self):
        """Chat adds several events per message: the phone's reconnect ring must hold thousands."""
        self.assertEqual(self.runner.EVENT_RING, 5000)
        seen = []
        real = self.runner.EventBus

        def spy(*args, **kwargs):
            seen.append(kwargs.get("capacity"))
            return real(*args, **kwargs)

        with mock.patch.object(self.runner, "EventBus", spy):
            self._start(lambda game_id: self._binding("ready", LSHDatabase(self.tmp / "x.sqlite3")))
            self._get("/api/g/x/hello")
        self.assertEqual(seen, [5000])

    def test_second_instance_exits(self):
        handle = self.runner.acquire_service_lock()
        self.assertIsNotNone(handle)
        try:
            self.assertEqual(self.runner.run_mobile_service("t", threading.Event(), 0.1), 0)
        finally:
            self.runner.release_service_lock(handle)

    def test_stop_file_ends_service(self):
        self._start(lambda entry_id: self._binding("offline"))
        self._get("/api/hello")
        self.assertTrue(self.runner.stop_mobile_service(timeout=10))
        self.thread.join(10)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(self.result, [0])

    def test_no_game_enabled_returns_1(self):
        self.config.save_config(self.config.MobileConfig(port=self.port, mode="local", games=[]))
        self.assertEqual(self.runner.run_mobile_service("t", threading.Event(), 0.1), 1)

    @unittest.skipUnless(__import__("channel").is_dev(), "the dev guard only runs in dev builds")
    def test_open_game_refuses_foreign_db(self):
        db = LSHDatabase(self.tmp / "foreign.sqlite3")
        with db.connect() as con:
            con.execute("UPDATE lsh_instance SET created_by_channel='stable'")
        entry = {"id": "x", "name": "Foreign", "system": "lsh"}
        with mock.patch.object(self.runner.db_registry, "get_entry", return_value=entry), \
                mock.patch.object(self.runner.db_registry, "entry_database", return_value=db):
            self.assertEqual(self.runner.open_game("x").state, "refused")

    def test_open_game_states(self):
        db = LSHDatabase(self.tmp / "ok.sqlite3")
        entry = {"id": "x", "name": "Mine", "system": "lsh"}
        reg = self.runner.db_registry
        with mock.patch.object(reg, "get_entry", return_value=None):
            self.assertEqual(self.runner.open_game("x").state, "refused")
        with mock.patch.object(reg, "get_entry", return_value=entry), \
                mock.patch.object(reg, "entry_database", side_effect=ValueError("no password")):
            self.assertEqual(self.runner.open_game("x").state, "offline")
        with mock.patch.object(reg, "get_entry", return_value=entry), \
                mock.patch.object(reg, "entry_database", return_value=db):
            binding = self.runner.open_game("x")
            self.assertEqual((binding.state, binding.game_id), ("ready", "x"))
            with mock.patch.object(self.runner.db_guard, "system_refusal", return_value="nope"):
                self.assertEqual(self.runner.open_game("x").state, "system_unsupported")
            with mock.patch.object(self.runner.db_guard, "foreign_database", side_effect=OSError("down")):
                self.assertEqual(self.runner.open_game("x").state, "offline")

    def test_open_game_closes_dropped_databases(self):
        class FakeDb:
            def __init__(self, foreign=False, boom=False, refusal=None):
                self.foreign, self.boom, self.refusal, self.closed = foreign, boom, refusal, 0

            def close(self):
                self.closed += 1

            def instance_info(self):
                if self.boom:
                    raise OSError("PostgreSQL is down")
                return {"name": "N", "system": "lsh"}
        entry = {"id": "x", "name": "Mine", "system": "lsh"}
        reg, guard = self.runner.db_registry, self.runner.db_guard

        def run(db, foreign=False, refusal=None, foreign_error=None):
            with mock.patch.object(reg, "get_entry", return_value=entry),                     mock.patch.object(reg, "entry_database", return_value=db),                     mock.patch.object(guard, "foreign_database", side_effect=foreign_error, return_value=foreign),                     mock.patch.object(guard, "system_refusal", return_value=refusal):
                return self.runner.open_game("x")
        down = FakeDb(boom=True)
        self.assertEqual(run(down).state, "offline")
        self.assertEqual(down.closed, 1)
        first_query_fails = FakeDb()
        self.assertEqual(run(first_query_fails, foreign_error=OSError("down")).state, "offline")
        self.assertEqual(first_query_fails.closed, 1)
        refused = FakeDb()
        self.assertEqual(run(refused, foreign=True).state, "refused")
        self.assertEqual(refused.closed, 1)
        unsupported = FakeDb()
        self.assertEqual(run(unsupported, refusal="no").state, "system_unsupported")
        self.assertEqual(unsupported.closed, 1)
        ready = FakeDb()
        binding = run(ready)
        self.assertEqual((binding.state, ready.closed), ("ready", 0))

    def test_open_game_refuses_systems_the_phone_lacks(self):
        """A D&D game opens fine on a dev PC, but the phone app only has Motus Ultimatum
        screens: phones are told the system isn't on the phone yet (spec section 2)."""
        class FakeDb:
            closed = 0

            def __init__(self, system):
                self.system = system

            def close(self):
                self.closed += 1

            def instance_info(self):
                return {"name": "N", "system": self.system}
        reg, guard = self.runner.db_registry, self.runner.db_guard

        def run(db):
            entry = {"id": "x", "name": "Mine", "system": db.system}
            with mock.patch.object(reg, "get_entry", return_value=entry), \
                    mock.patch.object(reg, "entry_database", return_value=db), \
                    mock.patch.object(guard, "foreign_database", return_value=False), \
                    mock.patch.object(guard, "system_refusal", return_value=None):
                return self.runner.open_game("x")
        dnd = FakeDb("dnd5e")
        binding = run(dnd)
        self.assertEqual((binding.state, binding.system, binding.db, dnd.closed),
                         ("system_unsupported", "dnd5e", None, 1))
        motus = FakeDb("motus")
        self.assertEqual(run(motus).state, "ready")
        old = FakeDb(None)                         # (before 11.0.0 every game was Motus)
        self.assertEqual(run(old).state, "ready")

    def test_service_closes_databases_at_shutdown(self):
        class FakeDb:
            closed = 0

            def close(self):
                FakeDb.closed += 1
        self._start(lambda entry_id: self._binding("ready", FakeDb()))
        self._get("/api/hello")
        self.stop.set()
        self.thread.join(15)
        self.assertEqual(FakeDb.closed, 1)

    def test_control_without_service_is_false(self):
        from mobile import control
        self.assertFalse(control.reload())
        self.assertFalse(control.send_notice("x", "t", "b"))


if __name__ == "__main__":
    unittest.main()

"""12.x phones: the HTTP + WebSocket service that runs on the GM's PC (``LSH.exe --mobile-service``).

Phones sign in with their LSH username/password for one game, get a bearer token (a
``SessionStore`` session) and hold one WebSocket for live events from the ``EventBus``.
TLS and the listening socket belong to the runner; this module only builds the app.

Request pipeline (aiohttp middlewares, outermost first): JSON errors -> peer filter
(loopback + allowed CIDRs) -> body size (MAX_BODY with a Content-Length, except the upload
routes) -> API level (``X-LSH-API`` on ``/api/*``) -> admin / bearer auth.
Every route under ``/api/g/`` needs a bearer session unless its handler is marked public.
The chat routes (stage 2) live in ``chat.py``, the sheet routes (stage 3) in ``sheets.py`` and the
arsenal / inventory (``resources.py``) and research (``research.py``) routes (stage 4) and the
map / operation / squad routes (``map.py``, stage 5);
``make_app`` mounts them all.
Blocking database and session-store calls run in ``asyncio.to_thread``; the event bus is
only touched from the event loop. The allowed networks are computed off the loop too
(``AllowedNetworks``): requests only read the cached list.
"""
from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import logging
import math
import sqlite3
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from aiohttp import WSCloseCode, WSMsgType, web

from . import API_LEVEL, MIN_API

try:
    from .. import database
except ImportError:
    import database

log = logging.getLogger("lsh.mobile.server")

SESSION_RECHECK_S = 15          # (patched by the tests)
CIDR_REFRESH_S = 30             # the allowed networks are recomputed this often (and on reload)
HEARTBEAT_S = 30
RESUME_TIMEOUT_S = 20           # the phone must send {"type":"resume"} this soon after the upgrade
MAX_PENDING_EVENTS = 1000       # a phone that stops reading is dropped (it resumes / resyncs)
SEND_TIMEOUT_S = 10             # a frame (or close) the phone doesn't take this soon: drop the phone
RATE_LIMIT_FAILURES = 5
RATE_WINDOW_S = 300
CLOSE_UNAUTHORIZED = 4401
CLOSE_FORBIDDEN = 4403
MAX_BODY = 64 * 1024
MAX_USERNAME = 150
MAX_PASSWORD = 1024
MAX_TOKEN = 512
MAX_DEVICE = 80
MAX_TITLE = 200
MAX_NOTICE_BODY = 4000
STATES = ("ready", "offline", "refused", "system_unsupported")
SESSION_KEY = web.RequestKey("lsh_session", dict)
USER_KEY = web.RequestKey("lsh_user", dict)
TOKEN_KEY = web.RequestKey("lsh_token", str)
LOOPBACK = ["127.0.0.1/32", "::1/128"]


@dataclass
class GameBinding:
    game_id: str
    name: str
    system: str
    db: Any            # LSHDatabase | None
    state: str         # "ready" | "offline" | "refused" | "system_unsupported"
    ops: Any = None    # the game's OperationService, made on first use (chat.operations_for)
    sheets: Any = None  # its SheetService (player requests on), made on first use (sheets.sheets_for)
    battle: Any = None  # its battle service (rolls go to Discord), made on first use (sheets.battle_for)
    inventory: Any = None  # its InventoryService, made on first use (resources.inventory_for)
    research: Any = None   # its ResearchService, made on first use (research.research_for)
    webhooks: Any = None   # the game's Discord settings scope ("login@database", players flag); None = the PC's open database


def _clock() -> float:
    return time.monotonic()


def _parse_ip(ip):
    if not ip or not isinstance(ip, str):
        return None
    try:
        addr = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return None
    if addr.version == 6 and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return addr


def _is_loopback(ip) -> bool:
    addr = _parse_ip(ip)
    return addr is not None and addr.is_loopback


def peer_allowed(ip: str, cidrs: list[str]) -> bool:
    """Loopback always; otherwise the peer must sit in one of the allowed networks."""
    addr = _parse_ip(ip)
    if addr is None:
        return False
    if addr.is_loopback:
        return True
    for cidr in cidrs or ():
        try:
            net = ipaddress.ip_network(str(cidr).strip(), strict=False)
        except ValueError:
            continue
        if addr.version == net.version and addr in net:
            return True
    return False


def _error(status: int, code: str, message: str, headers=None) -> web.Response:
    return web.json_response({"error": code, "message": message}, status=status, headers=headers)


_APP_DIR = Path(__file__).resolve().parent.parent
_DB_LAYER = ("database.py", "postgres_connection.py")      # (the SQLite / PostgreSQL layer of the game)


def _in_db_layer(frame) -> bool:
    """The frame runs in database.py / postgres_connection.py of this app. A PyInstaller build
    reports a relative file name, so a bare or app-folder-relative name counts too, as does the
    module's own name (``database`` or ``<app folder>.database``)."""
    module = str(frame.f_globals.get("__name__") or "")
    head, _dot, last = module.rpartition(".")
    if last + ".py" in _DB_LAYER and head in ("", _APP_DIR.name):
        return True
    path = Path(frame.f_code.co_filename)
    if path.name not in _DB_LAYER:
        return False
    if path.is_absolute():
        return path.resolve().parent == _APP_DIR
    return path.parent.name in ("", _APP_DIR.name)


def _database_down(exc: BaseException) -> bool:
    """True when ``exc`` means the game's database cannot be reached (PostgreSQL stopped or not
    up yet, the SQLite file missing), not a bug in a route."""
    kind = type(exc)
    if kind.__module__.split(".")[0] == "psycopg" and kind.__name__ in ("OperationalError", "InterfaceError"):
        return True
    if isinstance(exc, sqlite3.OperationalError):
        return "unable to open" in str(exc).lower()
    if isinstance(exc, OSError):      # (ConnectionError is one) only when raised inside the database layer
        return any(_in_db_layer(frame) for frame, _line in traceback.walk_tb(exc.__traceback__))
    return False


def _ready(binding) -> bool:
    return binding is not None and binding.state == "ready" and binding.db is not None


def _state_error(binding) -> web.Response | None:
    """Why a known game can't take phone requests right now (None when it can)."""
    if _ready(binding):
        return None
    if binding.state == "refused":
        return _error(403, "refused", "This game does not accept phones.")
    if binding.state == "system_unsupported":
        return _error(403, "system_unsupported", "The phone app does not support this game's system yet.")
    return _error(503, "game_offline", "The game is offline right now.")


def _socket_refusal(binding) -> tuple[int, bytes]:
    """(close code, reason) for a game that can't take a socket: 4403 when that is permanent
    (reason unknown_game / refused / system_unsupported, so the phone can say which), else
    1013 "try again later" (game_offline, e.g. PostgreSQL not up yet after a PC restart) so
    the phone keeps retrying."""
    if binding is None:
        return CLOSE_FORBIDDEN, b"unknown_game"
    if binding.state in ("refused", "system_unsupported"):
        return CLOSE_FORBIDDEN, binding.state.encode("ascii")
    return WSCloseCode.TRY_AGAIN_LATER, b"game_offline"


def _user_payload(row) -> dict:
    return {"id": int(row["id"]), "username": row["username"], "display_name": row["display_name"],
            "role": row["role"], "is_admin": bool(database.is_admin_role(row["role"]))}


def _load_user(db, user_id: int):
    with db.connect() as con:
        row = con.execute("SELECT id, username, display_name, role, active FROM users WHERE id=?",
                          (int(user_id),)).fetchone()
    return None if row is None else {key: row[key] for key in
                                     ("id", "username", "display_name", "role", "active")}


def _verify(sessions, game_id: str, db, token: str):
    """(session, user) for a live token whose user is still active, else (None, None).
    An inactive / deleted user loses every session in the game."""
    session = sessions.resolve(game_id, token)
    if session is None:
        return None, None
    row = _load_user(db, session["user_id"])
    if row is None or not row["active"]:
        sessions.revoke_user(game_id, session["user_id"])
        return None, None
    return session, _user_payload(row)


def _bearer(request) -> str | None:
    scheme, _, token = request.headers.get("Authorization", "").strip().partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token or len(token) > MAX_TOKEN:
        return None
    return token


def _device(value) -> str:
    if not isinstance(value, str):
        return "phone"
    value = "".join(ch for ch in value if ch.isprintable()).strip()[:MAX_DEVICE].strip()
    return value or "phone"


async def _json_object(request) -> dict | None:
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def _resume_after(msg) -> int | None:
    if msg.type != WSMsgType.TEXT or len(msg.data) > 1024:
        return None
    try:
        payload = json.loads(msg.data)
    except ValueError:
        return None
    if not isinstance(payload, dict) or payload.get("type") != "resume":
        return None
    after = payload.get("after")
    if isinstance(after, bool) or not isinstance(after, int) or after < 0:
        return None
    return after


class _LoginLimiter:
    """Failed logins per (peer ip, lower-case username) in a sliding window. An attempt
    is counted while it runs (so a burst of parallel guesses can't slip past the limit)
    and uncounted when it succeeds."""

    def __init__(self):
        self._attempts: dict[tuple, list[float]] = {}

    def _live(self, key, now) -> list[float]:
        stamps = [t for t in self._attempts.get(key, ()) if now - t < RATE_WINDOW_S]
        if stamps:
            self._attempts[key] = stamps
        else:
            self._attempts.pop(key, None)
        return stamps

    def retry_after(self, key, now) -> float:
        stamps = self._live(key, now)
        if len(stamps) < RATE_LIMIT_FAILURES:
            return 0.0
        return max(stamps[-RATE_LIMIT_FAILURES] + RATE_WINDOW_S - now, 1.0)

    def begin(self, key, now) -> float:
        if len(self._attempts) > 4096:
            for stale in [k for k, v in self._attempts.items() if not v or now - v[-1] >= RATE_WINDOW_S]:
                del self._attempts[stale]
        self._attempts.setdefault(key, []).append(now)
        return now

    def succeeded(self, key, stamp) -> None:
        stamps = self._attempts.get(key)
        if stamps and stamp in stamps:
            stamps.remove(stamp)
            if not stamps:
                del self._attempts[key]


class AllowedNetworks:
    """The allowed CIDRs, kept in memory. ``compute`` (mobile.json + the network adapters,
    which may run PowerShell for seconds) only ever runs in a worker thread from
    ``refresh``; the peer filter reads ``current()``. Loopback-only until the first refresh."""

    def __init__(self, compute: Callable[[], list[str]]):
        self._compute = compute
        self._cidrs: list[str] = list(LOOPBACK)
        self._problem: str | None = None

    def current(self) -> list[str]:
        return self._cidrs

    async def refresh(self) -> None:
        try:
            self._cidrs = list(await asyncio.to_thread(self._compute) or ())
        except ValueError as exc:
            # An expected state (the VPN adapter is gone while Tailscale reconnects): one
            # warning line when it starts, not a traceback every CIDR_REFRESH_S.
            if str(exc) != self._problem:
                log.warning("phone service: could not read the allowed networks (keeping the last list): %s", exc)
            self._problem = str(exc)
            return
        except Exception:
            log.exception("phone service: could not read the allowed networks (keeping the last list)")
            self._problem = None
            return
        if self._problem is not None:
            log.info("phone service: the allowed networks can be read again")
        self._problem = None


NETWORKS_KEY = web.AppKey("lsh_networks", AllowedNetworks)
SOCKETS_KEY = web.AppKey("lsh_sockets", set)           # (open phone WebSockets: closed on shutdown)
SESSIONS_KEY = web.AppKey("lsh_sessions", object)      # (the SessionStore: the GM endpoints list / revoke phones)


def _flag(**marks):
    def mark(handler):
        for name, value in marks.items():
            setattr(handler, name, value)
        return handler
    return mark


def make_app(games: dict[str, GameBinding], sessions, bus, cidrs: Callable[[], list[str]],
             version: str, admin_token: str,
             on_reload: Callable[[], None] = lambda: None) -> web.Application:
    """``cidrs`` computes the allowed networks; it is called in a worker thread at startup
    (before the site listens), every CIDR_REFRESH_S and on /admin/reload, never per request."""
    try:
        from . import chat, documents, gm, gm_battle, gm_campaign, gm_map, discord, research, resources, sheets  # (they import this module: load them once it exists)
        from . import battle as battle_routes
        from . import map as map_routes
    except ImportError:
        from mobile import chat, documents, gm, gm_battle, gm_campaign, gm_map, discord, research, resources, sheets
        from mobile import battle as battle_routes
        from mobile import map as map_routes
    max_upload = chat.MAX_UPLOAD
    limiter = _LoginLimiter()
    networks = AllowedNetworks(cidrs)
    background: set = set()

    def refresh_networks_soon() -> None:
        task = asyncio.get_running_loop().create_task(networks.refresh())
        background.add(task)
        task.add_done_callback(background.discard)

    async def keep_networks_fresh(app):
        await networks.refresh()

        async def loop_refresh():
            while True:
                await asyncio.sleep(CIDR_REFRESH_S)
                await networks.refresh()
        refresher = asyncio.get_running_loop().create_task(loop_refresh())
        yield
        for task in [refresher, *background]:
            task.cancel()
        await asyncio.gather(refresher, *background, return_exceptions=True)

    def admin_ok(value) -> bool:
        if not admin_token or not isinstance(value, str):
            return False
        return hmac.compare_digest(value.encode("utf-8"), admin_token.encode("utf-8"))

    # ----- middlewares -------------------------------------------------------

    @web.middleware
    async def errors(request, handler):
        try:
            return await handler(request)
        except web.HTTPException as exc:
            if exc.status < 400:
                raise
            code = {404: "not_found", 405: "method_not_allowed", 413: "too_large"}.get(exc.status, "bad_request")
            return _error(exc.status, code, exc.reason)
        except Exception as exc:
            if _database_down(exc):
                log.warning("phone service: the database is unreachable (%s %s): %s", request.method,
                            request.path, type(exc).__name__)
                return _error(503, "game_offline", "The game is offline right now.")
            log.exception("phone service: unhandled error on %s %s", request.method, request.path)
            return _error(500, "internal", "Something went wrong on the PC.")

    @web.middleware
    async def peer_filter(request, handler):
        if not peer_allowed(request.remote, networks.current()):
            return _error(403, "forbidden_network", "This network is not allowed to reach the game.")
        return await handler(request)

    @web.middleware
    async def body_size(request, handler):
        # Small JSON bodies everywhere, with a Content-Length; only a handler flagged
        # _lsh_upload may be larger or chunked: True (sending a chat message with files) up
        # to max_upload, a number (a pin picture) up to that many bytes. A chunked body is
        # held to it by client_max_size (aiohttp's own 413 when the handler reads past it).
        if request.body_exists:
            upload = getattr(request.match_info.handler, "_lsh_upload", False)
            limit = max_upload if upload is True else min(int(upload), max_upload) if upload else MAX_BODY
            size = request.content_length
            if (size is None and not upload) or (size is not None and size > limit):
                return _error(413, "too_large", "That is too large to send.")
            if upload and limit < max_upload:
                request = request.clone(client_max_size=limit)
        return await handler(request)

    @web.middleware
    async def api_level(request, handler):
        if request.path.startswith("/api/"):
            raw = request.headers.get("X-LSH-API", "").strip()
            level = int(raw) if raw.isascii() and raw.isdigit() and len(raw) < 6 else None
            if level is None or level < MIN_API:
                return _error(426, "app_too_old", "Update the LSH app on your phone.")
            if level > API_LEVEL:
                return _error(426, "service_too_old", "Update LSH on the GM's PC.")
        return await handler(request)

    @web.middleware
    async def auth(request, handler):
        route_handler = request.match_info.handler
        if request.path.startswith("/admin/") or getattr(route_handler, "_lsh_admin", False):
            if not _is_loopback(request.remote) or not admin_ok(request.headers.get("X-LSH-Admin")):
                return _error(403, "forbidden", "Not allowed.")
            return await handler(request)
        # Deny by default: everything under /api/g/ needs a session unless marked public.
        # (an unmatched path falls through to its JSON 404 / 405)
        if (not request.path.startswith("/api/g/") or getattr(route_handler, "_lsh_public", False)
                or request.match_info.http_exception is not None):
            return await handler(request)
        websocket = getattr(route_handler, "_lsh_websocket", False)
        game_id = request.match_info.get("game", "")
        binding = games.get(game_id)
        if binding is None:
            # (the socket handler upgrades and closes with 4403; nothing is subscribed)
            return await handler(request) if websocket else _unknown_game()
        problem = _state_error(binding)
        if problem is not None:
            return await handler(request) if websocket else problem
        token = _bearer(request)
        if token is None:
            return _error(401, "unauthorized", "Sign in again.")
        try:
            session, user = await asyncio.to_thread(_verify, sessions, game_id, binding.db, token)
        except Exception:
            log.exception("phone service: could not check a session for game %s", game_id)
            return _error(503, "game_offline", "The game is offline right now.")
        if session is None:
            return _error(401, "unauthorized", "Sign in again.")
        request[SESSION_KEY], request[USER_KEY], request[TOKEN_KEY] = session, user, token
        return await handler(request)

    def _unknown_game():
        return _error(404, "unknown_game", "There is no such game on this PC.")

    # ----- HTTP routes -------------------------------------------------------

    async def hello(request):
        return web.json_response({"service": version, "api": API_LEVEL, "min_api": MIN_API})

    @_flag(_lsh_public=True)
    async def game_hello(request):
        binding = games.get(request.match_info["game"])
        if binding is None:
            return _unknown_game()
        return web.json_response({"name": binding.name, "system": binding.system, "state": binding.state})

    @_flag(_lsh_public=True)
    async def login(request):
        game_id = request.match_info["game"]
        binding = games.get(game_id)
        if binding is None:
            return _unknown_game()
        problem = _state_error(binding)
        if problem is not None:
            return problem
        body = await _json_object(request)
        username = body.get("username") if body else None
        password = body.get("password") if body else None
        if (not isinstance(username, str) or not isinstance(password, str) or not username.strip()
                or not password or len(username) > MAX_USERNAME or len(password) > MAX_PASSWORD):
            return _error(400, "bad_request", "Send a username and a password.")
        key = (request.remote or "", username.strip().lower())
        now = _clock()
        wait = limiter.retry_after(key, now)
        if wait > 0:
            return _error(429, "rate_limited", "Too many failed sign-ins. Try again later.",
                          headers={"Retry-After": str(math.ceil(wait))})
        stamp = limiter.begin(key, now)
        try:
            row = await asyncio.to_thread(binding.db.authenticate, username, password)
        except Exception:
            limiter.succeeded(key, stamp)       # (not the player's fault: don't count it)
            log.exception("phone service: sign-in check failed for game %s", game_id)
            return _error(503, "game_offline", "The game is offline right now.")
        if row is None:
            log.info("phone service: failed sign-in for game %s from %s", game_id, request.remote)
            return _error(401, "bad_login", "Wrong username or password.")
        limiter.succeeded(key, stamp)
        token = await asyncio.to_thread(sessions.create, game_id, int(row["id"]), _device(body.get("device")))
        return web.json_response({"token": token, "user": _user_payload(row)})

    async def me(request):
        return web.json_response({"user": request[USER_KEY]})

    async def logout(request):
        await asyncio.to_thread(sessions.revoke, request[SESSION_KEY]["id"])
        return web.Response(status=204)

    @_flag(_lsh_admin=True)
    async def admin_reload(request):
        on_reload()
        refresh_networks_soon()             # (the reach settings may have changed)
        return web.Response(status=204)

    @_flag(_lsh_admin=True)
    async def admin_notice(request):
        body = await _json_object(request)
        if body is None:
            return _error(400, "bad_request", "Send a JSON object.")
        game_id, title, text = body.get("game_id"), body.get("title"), body.get("body", "")
        if (not isinstance(game_id, str) or not isinstance(title, str) or not isinstance(text, str)
                or not title.strip() or len(title) > MAX_TITLE or len(text) > MAX_NOTICE_BODY):
            return _error(400, "bad_request", "Send game_id, title and body.")
        if game_id not in games:
            return _unknown_game()
        event_id = bus.publish(game_id, "notice", {}, users=None, notify={"title": title, "body": text})
        return web.json_response({"id": event_id})

    # ----- WebSocket ---------------------------------------------------------

    async def recheck(game_id: str, token: str) -> tuple[int, bytes] | None:
        """(close code, reason) when the socket must end, else None."""
        binding = games.get(game_id)
        if not _ready(binding):
            return _socket_refusal(binding)
        try:
            session, _ = await asyncio.to_thread(_verify, sessions, game_id, binding.db, token)
        except Exception:
            log.exception("phone service: could not recheck a session for game %s", game_id)
            return WSCloseCode.TRY_AGAIN_LATER, b"game_offline"
        return (CLOSE_UNAUTHORIZED, b"unauthorized") if session is None else None

    sockets: set = set()

    async def close_sockets(_app) -> None:
        """Shutdown: tell every phone to come back (1012, which it retries) so cleanup() doesn't
        wait for handlers that loop forever."""
        await asyncio.gather(*(asyncio.wait_for(ws.close(code=WSCloseCode.SERVICE_RESTART, message=b"restart"),
                                                 SEND_TIMEOUT_S) for ws in list(sockets)),
                             return_exceptions=True)

    @_flag(_lsh_websocket=True)
    async def socket(request):
        game_id = request.match_info["game"]
        ws = web.WebSocketResponse(heartbeat=HEARTBEAT_S, max_msg_size=4096)
        await ws.prepare(request)
        sockets.add(ws)
        try:
            return await serve_socket(request, ws, game_id)
        finally:
            sockets.discard(ws)

    async def serve_socket(request, ws, game_id):
        # Every write is bounded: aiohttp waits for the socket to drain once its buffer is
        # full, which never happens on a phone that stopped reading (zero TCP window), and
        # heartbeat can't end that wait. Such a phone is cut off without a close handshake.
        def drop() -> None:
            transport = request.transport
            if transport is not None:
                transport.abort()

        async def send(payload) -> bool:
            try:
                await asyncio.wait_for(ws.send_json(payload), SEND_TIMEOUT_S)
                return True
            except asyncio.TimeoutError:
                drop()
                return False

        async def close(code, message=b"") -> None:
            try:
                await asyncio.wait_for(ws.close(code=code, message=message), SEND_TIMEOUT_S)
            except asyncio.TimeoutError:
                drop()

        binding = games.get(game_id)
        if not _ready(binding):
            await close(*_socket_refusal(binding))
            return ws
        if SESSION_KEY not in request:          # (can't happen: auth runs for a ready game)
            await close(CLOSE_UNAUTHORIZED, b"unauthorized")
            return ws
        user_id = int(request[SESSION_KEY]["user_id"])
        token = request[TOKEN_KEY]
        try:
            first = await asyncio.wait_for(ws.receive(), RESUME_TIMEOUT_S)
        except asyncio.TimeoutError:
            await close(WSCloseCode.POLICY_VIOLATION, b"resume expected")
            return ws
        after = _resume_after(first)
        if after is None:
            await close(WSCloseCode.POLICY_VIOLATION, b"resume expected")
            return ws
        refusal = await recheck(game_id, token)
        if refusal is not None:
            await close(*refusal)
            return ws
        # latest(), since() and subscribe() back to back on the loop: no event falls between them.
        # after 0 is a new reader (every sign-in / restore): it gets no backlog (old notices
        # would flash as banners), only a resync to the newest id and then live events.
        # A phone ahead of the bus saw ids from before a PC / service restart, so its events
        # are gone: it must resync too.
        # The resync carries the newest id so the phone's cursor moves past the gap.
        latest = bus.latest(game_id)
        backlog = None if after == 0 or after > latest else bus.since(game_id, after, user_id)
        queue = bus.subscribe(game_id, user_id)
        loop = asyncio.get_running_loop()
        receiving = getting = None
        refusal = None
        dropped = False
        try:
            for frame in ([{"type": "resync", "id": latest}] if backlog is None else backlog):
                if not await send(frame):
                    dropped = True
                    break
            if not dropped:
                receiving = asyncio.ensure_future(ws.receive())
                getting = asyncio.ensure_future(queue.get())
                deadline = loop.time() + SESSION_RECHECK_S
            while not dropped:
                # (checked on every pass, and each pass sends at most one bounded frame,
                # so a busy or stalled phone can't hold off the recheck or grow the queue)
                if queue.qsize() > MAX_PENDING_EVENTS:
                    refusal = (WSCloseCode.TRY_AGAIN_LATER, b"too_slow")
                    break
                if loop.time() >= deadline:
                    refusal = await recheck(game_id, token)
                    if refusal is not None:
                        break
                    deadline = loop.time() + SESSION_RECHECK_S
                done, _ = await asyncio.wait({receiving, getting}, timeout=max(0.0, deadline - loop.time()),
                                             return_when=asyncio.FIRST_COMPLETED)
                if receiving in done:
                    msg = receiving.result()
                    if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED, WSMsgType.ERROR):
                        break
                    receiving = asyncio.ensure_future(ws.receive())      # (phones only listen)
                if getting in done:
                    if not await send(getting.result()):
                        dropped = True
                        break
                    getting = asyncio.ensure_future(queue.get())
        except ConnectionError:
            pass
        finally:
            bus.unsubscribe(game_id, queue)
            pending = [task for task in (receiving, getting) if task is not None and not task.done()]
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        if refusal is not None and not dropped and not ws.closed:
            await close(*refusal)
        return ws

    app = web.Application(middlewares=[errors, peer_filter, body_size, api_level, auth],
                          client_max_size=max_upload)
    app[NETWORKS_KEY] = networks
    app[SESSIONS_KEY] = sessions
    app[SOCKETS_KEY] = sockets
    app.on_shutdown.append(close_sockets)
    app.cleanup_ctx.append(keep_networks_fresh)
    app.router.add_get("/api/hello", hello)
    app.router.add_get("/api/g/{game}/hello", game_hello)
    app.router.add_post("/api/g/{game}/login", login)
    app.router.add_get("/api/g/{game}/me", me)
    app.router.add_post("/api/g/{game}/logout", logout)
    app.router.add_get("/api/g/{game}/ws", socket)
    app.router.add_post("/admin/reload", admin_reload)
    app.router.add_post("/admin/notice", admin_notice)
    chat.add_chat_routes(app, games)
    sheets.add_sheet_routes(app, games)
    resources.add_resource_routes(app, games)
    research.add_research_routes(app, games)
    map_routes.add_map_routes(app, games)
    battle_routes.add_battle_routes(app, games)
    documents.add_document_routes(app, games)
    gm.add_gm_routes(app, games)
    gm_battle.add_gm_battle_routes(app, games)
    gm_map.add_gm_map_routes(app, games)
    gm_campaign.add_gm_campaign_routes(app, games)
    discord.add_discord_routes(app, games)
    return app

"""``LSH.exe --mobile-service``: the headless phone service. Opens the games the GM allowed,
serves the aiohttp app over TLS on ``0.0.0.0:port`` and retries games whose database is not up
yet (the PC-restart boot race). One per PC and channel (a lock file). Mirrors hosting.run_host."""
from __future__ import annotations

import asyncio
import logging
import logging.handlers
import ssl
import subprocess
import threading
import time

try:
    from .. import db_guard, db_registry, hosting, postgres_connection, process_env, systems
    from . import PHONE_SYSTEMS, config, live
    from .events import EventBus
    from .server import GameBinding, make_app
    from .sessions import default_store
except ImportError:
    import db_guard
    import db_registry
    import hosting
    import postgres_connection
    import process_env
    import systems
    from mobile import PHONE_SYSTEMS, config, live
    from mobile.events import EventBus
    from mobile.server import GameBinding, make_app
    from mobile.sessions import default_store

log = logging.getLogger("lsh.mobile.runner")

# Events kept for a phone that reconnects: chat adds several per message (message, one notification
# per recipient, typing), so 500 filled after ~60 messages in a big group.
EVENT_RING = 5000


# ------------------------------------------------------------ opening games
def phone_supports(info) -> bool:
    """Whether the phone app has screens for this game's system (an unknown or missing
    system is Motus Ultimatum, like ``systems.system_of``)."""
    key = info.get("system") if isinstance(info, dict) else None
    return (systems.get_system(key) or systems.DEFAULT).key in PHONE_SYSTEMS


def open_game(entry_id: str) -> GameBinding:
    """The binding for a saved game; its state says whether phones may use it."""
    entry = db_registry.get_entry(entry_id)
    if not entry:
        return GameBinding(entry_id, entry_id, "motus", None, "refused")
    name = entry.get("name") or entry_id
    system = entry.get("system") or "motus"
    db = None
    try:
        db = db_registry.entry_database(entry_id)
        if db_guard.foreign_database(db):
            _close_db(db)
            return GameBinding(entry_id, name, system, None, "refused")
        refusal = db_guard.system_refusal(db)
        info = db.instance_info() or {}
        name = info.get("name") or name
        system = info.get("system") or system
        if refusal or not phone_supports(info):
            _close_db(db)
            return GameBinding(entry_id, name, system, None, "system_unsupported")
        scope = (f"{entry.get('username') or ''}@{entry.get('database') or ''}",
                 str(entry.get("host") or "").strip().lower() == postgres_connection.LIVE_HOST.lower())
        return GameBinding(entry_id, name, system, db, "ready", webhooks=scope)
    except Exception:
        _close_db(db)                 # (or its connection pool keeps retrying in the background)
        return GameBinding(entry_id, name, system, None, "offline")


def offline_binding(entry_id: str) -> GameBinding:
    """A game the service is about to open: "offline" (HTTP 503 / WebSocket 1013, so phones
    retry) until open_game answers, never unknown (404 / 4403 would make phones give up).
    Only reads the saved-games list (no database)."""
    try:
        entry = db_registry.get_entry(entry_id) or {}
    except Exception:
        entry = {}
    return GameBinding(entry_id, entry.get("name") or entry_id, entry.get("system") or "motus", None, "offline")


def _close_db(db) -> None:
    """Release a database a binding no longer keeps (its PostgreSQL pool)."""
    if db is None:
        return
    try:
        db.close()
    except Exception:
        pass


# ------------------------------------------------------------ lock and stop signal
def service_lock_path():
    return config.mobile_folder() / "service.lock"


# 11.1.1: aiohttp waited 60 s for open phone sockets; they are closed on shutdown now.
SHUTDOWN_TIMEOUT_S = 2


def _stop_signal():
    return config.mobile_folder() / "service.stop"


def acquire_service_lock():
    """An open, locked file while this process is THE phone service; None when another holds it."""
    import msvcrt
    path = service_lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+b")
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        return None
    return handle


def release_service_lock(handle):
    import msvcrt
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    handle.close()


def service_running() -> bool:
    handle = acquire_service_lock()
    if handle is None:
        return True
    release_service_lock(handle)
    return False


# ------------------------------------------------------------ the log
def _setup_log():
    handler = logging.handlers.RotatingFileHandler(config.mobile_folder() / "service.log",
                                                   maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger("lsh.mobile")
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    return root, handler


# ------------------------------------------------------------ the service
async def _serve(version: str, stop: threading.Event, retry_every: float, cfg) -> None:
    games: dict[str, GameBinding] = {}
    bus = EventBus(capacity=EVENT_RING, start_id=int(time.time() * 1000))
    sessions = default_store()
    open_lock = asyncio.Lock()
    loop = asyncio.get_running_loop()
    tasks: set = set()
    watchers: dict[str, tuple] = {}         # game -> (database, its live-events task)

    def watch(game_id: str) -> None:
        """One live-events watcher per ready game (on its current database), none otherwise.
        Call it after every change to ``games``, before closing a database it dropped."""
        binding = games.get(game_id)
        db = binding.db if binding is not None and binding.state == "ready" else None
        current = watchers.get(game_id)
        if current is not None and current[0] is db:
            return
        if current is not None:
            current[1].cancel()
            del watchers[game_id]
        if db is not None:
            watchers[game_id] = (db, loop.create_task(live.GameWatcher(game_id, db, bus).run()))

    async def open_one(game_id: str) -> None:
        binding = await asyncio.to_thread(open_game, game_id)
        if game_id in config.load_config().games:           # (still wanted)
            previous = games.get(game_id)
            games[game_id] = binding
            watch(game_id)
            if previous is not None and previous.db is not binding.db:
                _close_db(previous.db)
            if previous is None or previous.state != binding.state:
                log.info("game %s: %s", game_id, binding.state)
        else:
            _close_db(binding.db)
            stale = games.pop(game_id, None)                 # (e.g. its "offline" seed)
            watch(game_id)
            if stale is not None:
                _close_db(stale.db)

    def seed(bindings) -> list:
        """Newly wanted games answer "offline" while they are opened; returns their ids."""
        fresh = [b.game_id for b in bindings if b.game_id not in games]
        for binding in bindings:
            games.setdefault(binding.game_id, binding)
        return fresh

    async def reload_games(opening=()) -> None:
        """Closes games no longer wanted and opens new ones (and ``opening``: games seeded at start)."""
        async with open_lock:
            wanted = list(config.load_config().games)
            for game_id in [g for g in games if g not in wanted]:
                dropped = games.pop(game_id)
                watch(game_id)
                _close_db(dropped.db)
                log.info("game %s: closed", game_id)
            new = [g for g in wanted if g not in games]
            fresh = seed(await asyncio.to_thread(lambda: [offline_binding(g) for g in new]))
            for game_id in [g for g in wanted if g in opening and g not in fresh] + fresh:
                await open_one(game_id)

    async def retry_loop() -> None:
        while True:
            await asyncio.sleep(retry_every)
            async with open_lock:
                for game_id in [g for g, b in games.items() if b.state == "offline"]:
                    await open_one(game_id)

    def on_reload() -> None:
        task = loop.create_task(reload_games())
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    def cidrs() -> list:
        # (PowerShell inside: make_app only calls it from a worker thread, never per request)
        return config.allowed_cidrs(config.load_config(), hosting.list_adapters())

    app = make_app(games, sessions, bus, cidrs, version, config.admin_token(), on_reload=on_reload)
    crt, key = config.ensure_certificate()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(crt), str(key))
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    from aiohttp import web
    runner = web.AppRunner(app, handle_signals=False, shutdown_timeout=SHUTDOWN_TIMEOUT_S)
    await runner.setup()                    # (computes the allowed networks once)
    try:
        # Every configured game answers "offline" from the first request on (opening one can
        # take ~10 s while PostgreSQL is still starting after a PC restart).
        seeded = seed([offline_binding(g) for g in cfg.games])
        await web.TCPSite(runner, "0.0.0.0", cfg.port, ssl_context=context).start()
        log.info("service %s listening on port %s", version, cfg.port)
        await reload_games(opening=seeded)
        retrying = loop.create_task(retry_loop())
        try:
            while not stop.is_set() and not _stop_signal().exists():
                await asyncio.sleep(0.2)
        finally:
            retrying.cancel()
            for task in list(tasks):
                task.cancel()
            for _db, task in list(watchers.values()):
                task.cancel()
            await asyncio.gather(*(task for _db, task in watchers.values()), return_exceptions=True)
            watchers.clear()
    finally:
        await runner.cleanup()
        for binding in list(games.values()):
            _close_db(binding.db)


def run_mobile_service(version: str, stop: threading.Event | None = None, retry_every: float = 10.0) -> int:
    """``LSH --mobile-service``: 0 when it ended (or another instance is on duty), 1 when no game
    is enabled."""
    handle = acquire_service_lock()
    if handle is None:
        return 0
    stop = stop or threading.Event()
    _stop_signal().unlink(missing_ok=True)
    root, log_handler = _setup_log()
    try:
        cfg = config.load_config()
        if not cfg.games:
            config.set_start_with_windows(False, remember=False)   # (a startup entry left by a service with nothing to do)
            log.info("no game enabled: nothing to serve")
            return 1
        log.info("starting")
        try:
            asyncio.run(_serve(version, stop, retry_every, cfg))
        except Exception:
            log.exception("the service failed")
            return 1
        log.info("stopped")
        return 0
    finally:
        stop.set()
        root.removeHandler(log_handler)
        log_handler.close()
        release_service_lock(handle)


def stop_mobile_service(timeout: float = 30) -> bool:
    """Ask the service to end and wait for it; takes it out of Windows' startup (the GM's wish stays)."""
    try:
        if not service_running():
            return True
        signal = _stop_signal()
        signal.parent.mkdir(parents=True, exist_ok=True)
        signal.write_text("stop", encoding="ascii")
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if not service_running():
                signal.unlink(missing_ok=True)
                return True
            time.sleep(0.2)
        return False
    finally:
        try:
            config.set_start_with_windows(False, remember=False)
        except Exception:
            pass


def start_mobile_service() -> str:
    """Start the service (detached) unless it runs: "running" (it already ran), "started" (a new
    process was spawned: it reads mobile.json itself and listens a few seconds later) or
    "failed"."""
    if service_running():
        return "running"
    _stop_signal().unlink(missing_ok=True)
    breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
    for flags in (hosting._detached_flags() | breakaway, hosting._detached_flags()):
        try:
            subprocess.Popen(config.service_command(), creationflags=flags, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                             env=process_env.independent())
            return "started"
        except OSError:
            continue
    return "failed"


def ensure_mobile_service() -> bool:
    """Start the service (detached) unless it runs. False when it could not be started."""
    return start_mobile_service() != "failed"


def resume_mobile_service() -> bool:
    """Opening LSH on a PC with phone games: autostart is back if the GM wanted it, the service runs."""
    if not config.load_config().games:
        return False
    if config._autostart_wish().is_file() and not config.start_with_windows():
        config.set_start_with_windows(True)
    return ensure_mobile_service()

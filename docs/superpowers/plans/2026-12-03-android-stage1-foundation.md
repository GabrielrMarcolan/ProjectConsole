# Android Stage 1 (Foundation) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A phone can join a game hosted on the GM's PC with a QR "phone invite", sign in with its LSH login, see the five tabs (empty until later stages), and get a real Android notification from the GM's PC even with the app closed.

**Architecture:** A headless `LSH.exe --mobile-service` (aiohttp, Python, one per PC and channel) serves every saved game the GM switched "Allow phones" on, over TLS with its own self-signed certificate, and checks logins with the existing `LSHDatabase`. The Expo app does all networking through a small Kotlin module (`lsh-link`) that pins that certificate by SHA-256 fingerprint, owns the WebSocket, and keeps it alive in a `remoteMessaging` foreground service to post notifications.

**Tech Stack:** Python 3.14, aiohttp 3.x, segno (QR), PySide6 (PC dialog), unittest. Expo SDK 58, React Native 0.88, TypeScript, expo-router, zustand, expo-secure-store, expo-camera, pako, jest; Kotlin + OkHttp in an Expo local module.

**Spec:** `ProjectConsole/docs/superpowers/specs/2026-12-03-android-app-design.md` (sections 5, 7 stage 1, 8, 9).

## Decisions made while planning (refine the spec; spec updated to match)

- **One service process per PC and channel**, not one per game: hosted games share one PostgreSQL already, and one port/firewall rule is simpler for the GM. Games are routed by id (`/api/g/<game_id>/…`). `game_id` = the game's `db_registry` entry id on the GM's PC. Hosted games and the live hand-installed game are both just saved entries, so one code path serves both.
- **Sessions live in the service's own SQLite file**, not in a game-database migration. Releasing phone chat must not drag the unreleased D&D migrations 47/48 along, and the service is the only reader.
- **Ports:** 5460 stable, 5470 dev (5450 is already the dev host's PostgreSQL).
- **One native connection** per phone (the Kotlin module), used by the open app and by the background service alike.
- **App updates:** the app opens the newer release's APK link in the browser (Android installs it); no install permission in the app.

## Global Constraints

- **No git commits or pushes, in either repo.** The GM commits and pushes themselves. Where a step would commit, stop at the checkpoint instead.
- Dev only. `app/channel.py` stays `CHANNEL = "dev"`. Never point anything at the live database (`localhost:5432` / `cloudhost.tail138cf8.ts.net`). Tests use SQLite `LSHDatabase(path)` or throwaway PostgreSQL clusters only.
- The phone never holds a PostgreSQL login. Phone invites carry no secret.
- No game rule written in TypeScript.
- Every Python test file starts with `import _sandbox` (temp LOCALAPPDATA + memory keyring), like `tests/test_hosting_1100.py`.
- Python modules import with the dual pattern used everywhere (`try: from . import x / except ImportError: import x`).
- Dev variants never collide with stable: dev ports, dev Run-key names, dev firewall rule names (`… (dev)`), dev settings folder (via `channel.app_data_folder()`, `channel.keyring_service()`).
- API level: `API_LEVEL = 1`, `MIN_API = 1`. Phone sends header `X-LSH-API: 1`.
- Android build follows the Nox README workarounds: build from a path with no spaces (`C:\nb\lsh-android`), SDK `C:\Android\Sdk`, one Gradle worker, `-PreactNativeArchitectures=arm64-v8a`. Stage 1 APKs are debug-signed; the release keystore is made at the first release, with the GM's OK.
- UI wording matches the PC app: English, upper-case button labels; colours from the PC palette: background `#070b09`, text `#d9e7de`, muted `#91a99b`, green `#54f5a1`, amber `#ffd54a`, error `#ff6b6b`, blue `#1687d9`; monospace headings (Consolas-like: Android `monospace`).

## Review Focus

1. **Phone can't reach the PC** (Tailscale off on the phone, PC off, wrong network): the app says *"Can't reach the GM's PC. Is Tailscale on here, and is the GM's PC on?"*, never hangs past 10 s, never crashes. Test: Task 11 `client.test.ts › unreachable`.
2. **PostgreSQL not answering after a PC restart** (the boot race): the service still starts, that game answers `503 game_offline`, and it recovers by itself within ~10 s once PostgreSQL is up, with no restart. Test: Task 7 `test_offline_game_recovers`.
3. **The service's certificate changed** (GM's settings folder rebuilt): the phone refuses the connection with *"This game's security key changed. Ask the GM for a new phone invite."* and never sends the token. Test: Task 11 `client.test.ts › pin mismatch`; manual check in Task 13.
4. **A user deactivated, or a phone session revoked, while the phone is connected**: the next request gets 401, and the open WebSocket closes with code 4401; the app returns to login. Tests: Task 6 `test_deactivated_user_loses_session`, `test_revoked_session_closes_socket`.
5. **Messy pasted invites** (chat formatting, line breaks, lower case, a PC `LSH1-` code pasted by mistake): tolerant parsing, and a PC code gets *"That's an invite code for the PC app. Ask the GM for a PHONE invite (CHOOSE DATABASE > PHONES...)."* Tests: Task 2 `test_decode_tolerates_chat_paste`, `test_pc_code_is_named`; Task 11 `invite.test.ts`.

---

## File map

ProjectConsole (Python):
- `app/db_guard.py` (new): Qt-free `foreign_database(db)`, `system_refusal(db)` moved from `qt_auth.py`.
- `app/invites.py` (modify): extract `pack(data, prefix)` / `unpack(text, prefix)`.
- `app/mobile/__init__.py`: `API_LEVEL`, `MIN_API`, `SERVICE_PORT`.
- `app/mobile/phone_invite.py`: `PhoneInvite`, `encode_phone_invite`, `decode_phone_invite`.
- `app/mobile/sessions.py`: `SessionStore`.
- `app/mobile/events.py`: `EventBus`.
- `app/mobile/config.py`: `MobileConfig`, load/save, certificate, admin token, firewall commands, start-with-Windows.
- `app/mobile/server.py`: `GameBinding`, `make_app(...)`, `peer_allowed`.
- `app/mobile/runner.py`: `run_mobile_service`, `stop_mobile_service`, `ensure_mobile_service`, `resume_mobile_service`.
- `app/mobile/control.py`: PC-side calls to the running service (`reload`, `send_notice`).
- `app/qt_phones.py` (new): `PhonesDialog`.
- Modify: `app/qt_auth.py`, `app/qt_main.py`, `app/qt_databases.py` (PHONES... button), `LSH.spec`, `requirements.txt`, `LSH-Installer.iss`.
- Tests: `tests/test_mobile_units_1200.py`, `tests/test_mobile_service_1200.py`.

android-app (TypeScript + Kotlin), mirroring Nox's layout:
- `package.json`, `app.json`, `app.config.js`, `tsconfig.json`, `.gitignore`, `index.js`, `README.md`, `assets/`.
- `modules/lsh-link/` (Expo local module: `expo-module.config.json`, `index.ts`, `android/…/LshLinkModule.kt`, `LinkConnection.kt`, `PinnedTls.kt`, `LinkService.kt`, `BootReceiver.kt`, `AndroidManifest.xml`).
- `src/native/link.ts` (typed wrapper) + `src/native/__mocks__/link.ts`.
- `src/api/invite.ts`, `src/api/client.ts`, `src/api/messages.ts`.
- `src/store/games.ts`, `src/store/session.ts`.
- `src/update/check.ts`.
- `src/theme.ts`, `src/ui/kit.tsx`, `src/ui/Banner.tsx`, `src/ui/ComingInStage.tsx`.
- `src/app/_layout.tsx`, `src/app/index.tsx`, `src/app/join.tsx`, `src/app/login.tsx`, `src/app/(tabs)/_layout.tsx`, `chat.tsx`, `ficha.tsx`, `mapa.tsx`, `batalha.tsx`, `mais.tsx`.
- `__tests__/invite.test.ts`, `client.test.ts`, `games.test.ts`, `update.test.ts`.

---

### Task 1: Dependencies and a Qt-free database guard

**Files:**
- Create: `app/db_guard.py`
- Modify: `app/qt_auth.py:44-65` (move `foreign_database`, `system_refusal`; keep `FOREIGN_STATUS` in qt_auth), `requirements.txt`, `LSH.spec` hiddenimports
- Test: `tests/test_mobile_units_1200.py`

**Interfaces:**
- Produces: `db_guard.foreign_database(db: LSHDatabase) -> bool`, `db_guard.system_refusal(db: LSHDatabase) -> str | None` (bodies unchanged from qt_auth). `qt_auth` re-exports both names so existing callers and tests are untouched.

- [ ] **Step 1: Add `aiohttp>=3.10,<4` and `segno>=1.6,<2` to `requirements.txt`; run `python -m pip install -r requirements.txt`.** Expected: both install for this Python (3.14). If aiohttp has no wheel for it, stop and report.
- [ ] **Step 2: Write the failing test** `GuardTests.test_guard_imports_without_qt`: run `python -I -c "import sys; sys.path.insert(0,'app'); import db_guard; assert 'PySide6' not in sys.modules"` via `subprocess.run` from the project root and assert return code 0. Plus `test_dev_refuses_published_database`: an SQLite `LSHDatabase` whose `lsh_instance.created_by_channel` is `'stable'` → `db_guard.foreign_database(db)` is True in the dev channel; `'dev'` → False.
- [ ] **Step 3: Run** `python -m unittest tests.test_mobile_units_1200 -v` (from project root). Expected: FAIL, `No module named 'db_guard'`.
- [ ] **Step 4: Create `app/db_guard.py`** with the two functions moved from `qt_auth.py` (imports: `channel`, `systems`, `migrations.current_version`), and import them back into `qt_auth.py`.
- [ ] **Step 5: Add to `LSH.spec` hiddenimports** (a new `# 12.x: phones` group): `'db_guard', 'mobile', 'mobile.phone_invite', 'mobile.sessions', 'mobile.events', 'mobile.config', 'mobile.server', 'mobile.runner', 'mobile.control', 'qt_phones', 'aiohttp', 'segno'`.
- [ ] **Step 6: Run** the new test and `python tests/run_all.py`. Expected: all PASS (the full suite proves qt_auth callers still work).
- [ ] **Step 7: Checkpoint** (no commit).

### Task 2: Phone invite codes

**Files:**
- Modify: `app/invites.py` (extract `pack`/`unpack`; `encode_invite`/`decode_invite` use them; behaviour identical)
- Create: `app/mobile/__init__.py`, `app/mobile/phone_invite.py`
- Test: `tests/test_mobile_units_1200.py`

**Interfaces:**
- Produces:
  - `invites.pack(data: dict, prefix: str) -> str` (zlib level 9 + base32 without padding, groups of 5 joined by `-`, prefix first: exactly today's format).
  - `invites.unpack(text: str, prefix: str) -> dict` (today's tolerant cleaning: whitespace/dashes removed, upper-cased, junk before the prefix and trailing non-base32 dropped; raises `ValueError(DAMAGED)`).
  - `mobile/__init__.py`: `API_LEVEL = 1`, `MIN_API = 1`, `SERVICE_PORT = 5470 if channel.is_dev() else 5460`.
  - `PhoneInvite(name: str, system: str, game_id: str, hosts: tuple, port: int, fingerprint: str)` frozen dataclass; JSON keys `{"v":1,"n","s","g","h","p","f"}`; prefix `"LSHM1"`.
  - `encode_phone_invite(invite: PhoneInvite) -> str`, `decode_phone_invite(text: str) -> PhoneInvite`.
  - Messages: `PHONE_DAMAGED = "This phone invite is damaged or incomplete. Ask the GM to send it again."`, `PC_CODE = "That's an invite code for the PC app. Ask the GM for a PHONE invite (CHOOSE DATABASE > PHONES...)."`

- [ ] **Step 1: Write the failing tests** in `PhoneInviteTests`:
  - `test_round_trip`: `FIXTURE = PhoneInvite("Mesa de Teste", "motus", "0f1e2d3c", ("100.101.102.103", "192.168.0.10"), 5460, ":".join(["AB"] * 32))`; decode(encode(FIXTURE)) == FIXTURE; code starts with `"LSHM1-"`.
  - `test_decode_tolerates_chat_paste`: `decode_phone_invite("here: `" + code.lower().replace("-", " \n") + "`.")` == FIXTURE.
  - `test_pc_code_is_named`: decoding an `invites.encode_invite(...)` code raises `ValueError` whose message == `PC_CODE`.
  - `test_damaged`: truncated code, wrong `v`, empty hosts, port 0, empty game_id → `ValueError(PHONE_DAMAGED)`.
  - `test_pc_invites_unchanged`: an `LSH1` code made before the refactor (generate one with the current code in Step 1 and paste the literal into the test) still decodes to the same `Invite`.
  - `test_fixture_literal`: `encode_phone_invite(FIXTURE)` equals a literal string `FIXTURE_CODE` (generate it once after Step 4 and paste it; Task 11 uses the same literal).
- [ ] **Step 2: Run** `python -m unittest tests.test_mobile_units_1200 -v`. Expected: FAIL (`No module named 'mobile'`).
- [ ] **Step 3: Implement** `pack`/`unpack` in `invites.py`, then `mobile/__init__.py` and `mobile/phone_invite.py`. `decode_phone_invite` first checks whether the cleaned text contains `invites.PREFIX` but not `"LSHM1"` → `PC_CODE`.
- [ ] **Step 4: Run** this file plus `python -m unittest tests.test_hosting_1100 -v`. Expected: all PASS.
- [ ] **Step 5: Checkpoint.**

### Task 3: Session store

**Files:**
- Create: `app/mobile/sessions.py`
- Test: `tests/test_mobile_units_1200.py`

**Interfaces:**
- Produces: `SessionStore(path: Path)` (stdlib `sqlite3`, one connection per call, WAL), table `sessions(id INTEGER PRIMARY KEY, game_id TEXT NOT NULL, user_id INTEGER NOT NULL, token_hash TEXT NOT NULL UNIQUE, device TEXT NOT NULL, created_at TEXT NOT NULL, last_seen TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0)`.
  - `create(game_id: str, user_id: int, device: str) -> str` (token = `secrets.token_urlsafe(32)`; stores `sha256(token).hexdigest()`).
  - `resolve(game_id: str, token: str, now: datetime | None = None) -> dict | None` (`{id, game_id, user_id, device, created_at, last_seen}`; None when unknown, revoked, other game, or idle > `IDLE_DAYS = 60`; refreshes `last_seen` at most once per 60 s).
  - `list(game_id: str) -> list[dict]` (not revoked, newest `last_seen` first).
  - `revoke(session_id: int) -> None`, `revoke_user(game_id: str, user_id: int) -> int` (count).
  - `default_store() -> SessionStore` (module function) at `channel.app_data_folder() / "mobile" / "sessions.sqlite3"`.

- [ ] **Step 1: Write the failing tests** `SessionTests`: `test_token_resolves_only_for_its_game`; `test_token_not_stored_in_clear` (raw file bytes don't contain the token); `test_idle_60_days_expires` (resolve with `now = last_seen + 61 days` → None; `+59 days` → session); `test_revoke_and_revoke_user`; `test_list_order`.
- [ ] **Step 2: Run** → FAIL (module missing).
- [ ] **Step 3: Implement `app/mobile/sessions.py`.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Checkpoint.**

### Task 4: Event bus

**Files:**
- Create: `app/mobile/events.py`
- Test: `tests/test_mobile_units_1200.py`

**Interfaces:**
- Produces: `EventBus(capacity: int = 500)`, used only from the service's asyncio loop (not thread-safe; documented).
  - `publish(game_id: str, type: str, data: dict, users: Iterable[int] | None = None, notify: dict | None = None) -> int` (ids increase per game from 1; `users=None` means everyone in the game; `notify = {"title": str, "body": str}`).
  - `since(game_id: str, after: int, user_id: int) -> list[dict] | None` (events with id > after visible to that user, as `{"id","type","data","notify"}`; **None** when `after` is older than the ring holds, meaning "resync").
  - `subscribe(game_id: str, user_id: int) -> asyncio.Queue`, `unsubscribe(game_id: str, queue) -> None`; publish puts the event dict on each matching queue.

- [ ] **Step 1: Write the failing tests** `EventBusTests` (an `IsolatedAsyncioTestCase`): ids per game; `users` filtering in `since` and in queues; `since` returns None after overflow (capacity 3, publish 5, `since(after=1)`); `since(after=latest)` → `[]`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** with a `collections.deque(maxlen=capacity)` per game.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Checkpoint.**

### Task 5: Service configuration, certificate, firewall, start with Windows

**Files:**
- Create: `app/mobile/config.py`
- Test: `tests/test_mobile_units_1200.py`

**Interfaces:**
- Consumes: `hosting.make_certificate`, `hosting.player_cidrs`, `hosting.player_addresses`, `hosting.list_adapters`, `hosting.run_firewall`, `hosting.RUN_KEY`, `invites.fingerprint`, `invites.pem_to_der`.
- Produces:
  - `mobile_folder() -> Path` = `channel.app_data_folder() / "mobile"`.
  - `MobileConfig(port: int = SERVICE_PORT, mode: str = "vpn", vpn_adapter: str = "", games: list[str] = [])` dataclass; `load_config() -> MobileConfig` (defaults when the file is missing/damaged), `save_config(cfg) -> None` (atomic write of `mobile.json`, like `HostServer.save_config`).
  - `ensure_certificate() -> tuple[Path, Path]` (`service.crt`/`service.key`, made once with `make_certificate("LSH phones")`), `certificate_fingerprint() -> str`.
  - `admin_token() -> str` (made once, `secrets.token_urlsafe(32)` in `admin.token`).
  - `allowed_cidrs(cfg, adapters) -> list[str]` = `player_cidrs(cfg.mode, adapters, cfg.vpn_adapter)` + loopback.
  - `invite_hosts(cfg, adapters) -> list[str]` = `player_addresses(...)`.
  - `phone_firewall_commands(port: int, mode: str, cidrs: list[str]) -> list[list[str]]`: delete then add one TCP rule named `f"LSH phones {port}"` + `" (dev)"` in dev; `remoteip=LocalSubnet` for lan, the CIDRs for vpn; only the delete for `local`.
  - `run_key_name() -> str` = `"LSH phones"` (+ `" (dev)"`), `service_command() -> list[str]` (`[exe, "--mobile-service"]` frozen; pythonw + `qt_main.py --mobile-service` from source), `set_start_with_windows(on: bool, remember: bool = True)`, `start_with_windows() -> bool`, wish file `autostart.on`: same pattern as `hosting.py:284-330`.

- [ ] **Step 1: Write the failing tests** `MobileConfigTests`: defaults when no file; round trip; damaged JSON → defaults; certificate made once (second call same fingerprint); `phone_firewall_commands` exact command lists for lan / vpn (`["100.64.0.0/10"]`) / local with dev suffix; `run_key_name()` ends with `" (dev)"` in dev.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement `app/mobile/config.py`.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Checkpoint.**

### Task 6: The HTTP + WebSocket service

**Files:**
- Create: `app/mobile/server.py`
- Test: `tests/test_mobile_service_1200.py` (aiohttp `TestServer`/`TestClient` in `IsolatedAsyncioTestCase`, SQLite `LSHDatabase` with users made by `create_user`, like `tests/test_chat_cleanup_and_spend_lock.py:16`)

**Interfaces:**
- Consumes: `SessionStore`, `EventBus`, `LSHDatabase.authenticate`, `API_LEVEL`, `MIN_API`.
- Produces:
  - `GameBinding(game_id: str, name: str, system: str, db: LSHDatabase | None, state: str)`; `state` ∈ `"ready" | "offline" | "refused" | "system_unsupported"`.
  - `peer_allowed(ip: str, cidrs: list[str]) -> bool` (loopback always allowed).
  - `make_app(games: dict[str, GameBinding], sessions: SessionStore, bus: EventBus, cidrs: Callable[[], list[str]], version: str, admin_token: str, on_reload: Callable[[], None] = lambda: None) -> web.Application`.
  - Errors are JSON `{"error": code, "message": text}`. DB calls run in `asyncio.to_thread`.
  - Routes:

| Route | Auth | Answer |
|---|---|---|
| `GET /api/hello` | none | `{"service": version, "api": API_LEVEL, "min_api": MIN_API}` |
| `GET /api/g/{game}/hello` | none | `{"name","system","state"}`; 404 `unknown_game` |
| `POST /api/g/{game}/login` `{"username","password","device"}` | none | 200 `{"token","user":{id,username,display_name,role,is_admin}}`; 401 `bad_login`; 429 `rate_limited`; 503 `game_offline`; 403 `system_unsupported` / `refused` |
| `GET /api/g/{game}/me` | bearer | `{"user":{…}}` |
| `POST /api/g/{game}/logout` | bearer | 204 (session revoked) |
| `GET /api/g/{game}/ws` | bearer (upgrade header) | WebSocket (below) |
| `POST /admin/reload` | loopback + `X-LSH-Admin` | 204, calls `on_reload` |
| `POST /admin/notice` `{"game_id","title","body"}` | loopback + `X-LSH-Admin` | 200 `{"id"}`: publishes `type="notice"`, `data={}`, `notify={title, body}` to everyone in the game |

  - Middleware order: peer filter (403 `forbidden_network`) → API level from `X-LSH-API` on `/api/*` (missing or < MIN_API → 426 `app_too_old`; > API_LEVEL → 426 `service_too_old`) → bearer auth on authenticated routes: `sessions.resolve`, then re-read the user (`SELECT active, role … FROM users WHERE id=?` through `db.connect()`); inactive → `revoke_user` and 401 `unauthorized`.
  - Login rate limit: 5 failures per `(peer ip, username.lower())` within 300 s → 429 until the window passes (in memory, `time.monotonic`).
  - WebSocket: after upgrade the client sends `{"type":"resume","after":N}`; server replies with `since(...)` events in order, or `{"type":"resync"}` when `since` is None, then streams the subscription queue. Heartbeat 30 s (`web.WebSocketResponse(heartbeat=30)`). Every 15 s the handler re-resolves the session; revoked/expired/inactive → close code **4401**. Unknown game / not ready → close **4403**.

- [ ] **Step 1: Write the failing tests** (`ServiceTests`): `test_hello`; `test_api_level_too_old_and_too_new`; `test_unknown_game_404`; `test_login_ok_returns_token_and_user`; `test_bad_login_401`; `test_rate_limit_after_5_failures` (6th → 429, other username still 401); `test_offline_game_503`; `test_unsupported_system_403`; `test_me_requires_token`; `test_logout_revokes`; `test_deactivated_user_loses_session` (`UPDATE users SET active=0` → `/me` 401 and session revoked); `test_ws_resume_and_live_notice` (publish 2, connect with after=1 → gets id 2, then `/admin/notice` arrives live with `notify`); `test_ws_resync_when_too_old`; `test_revoked_session_closes_socket` (revoke while connected; patch the 15 s recheck to 0.1 s → close code 4401); `test_admin_requires_token`; `test_peer_allowed` (unit: `"100.101.1.2"` in `["100.64.0.0/10"]` True, `"8.8.8.8"` False, `"127.0.0.1"` True with `[]`).
- [ ] **Step 2: Run** `python -m unittest tests.test_mobile_service_1200 -v` → FAIL.
- [ ] **Step 3: Implement `app/mobile/server.py`.** Make the 15 s recheck a module constant `SESSION_RECHECK_S` so the test can patch it.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Checkpoint.**

### Task 7: Runner, entry points, autostart, uninstall

**Files:**
- Create: `app/mobile/runner.py`, `app/mobile/control.py`
- Modify: `app/qt_main.py:103-112` (flags) and `_resume_hosting_in_background` (also resume phones), `LSH-Installer.iss` (next to `StopLSHHost`)
- Test: `tests/test_mobile_service_1200.py`

**Interfaces:**
- Consumes: Tasks 3–6, `db_registry.get_entry`, `db_registry.entry_database`, `db_guard`.
- Produces:
  - `open_game(entry_id: str) -> GameBinding`: entry missing → `state="refused"`; `entry_database` raises or a connect fails → `"offline"`; `db_guard.foreign_database` → `"refused"`; `db_guard.system_refusal` → `"system_unsupported"`; else `"ready"`. Name/system from `db.instance_info()` (fallback: entry name, `"motus"`).
  - `run_mobile_service(version: str, stop: threading.Event | None = None, retry_every: float = 10.0) -> int`: single instance via a lock file `mobile/service.lock` (same msvcrt pattern as `hosting.acquire_host_lock`), ends on `stop` or the `mobile/service.stop` file. Binds `0.0.0.0:cfg.port` with an `ssl.SSLContext` from `ensure_certificate()`. A loop task retries `"offline"` games every `retry_every` s. `on_reload` re-reads `mobile.json` and opens/closes games. Returns 1 if no game is enabled (and clears its own autostart, like `run_host`).
  - `stop_mobile_service(timeout: float = 20) -> bool` (writes the stop file, waits for the lock; then `set_start_with_windows(False, remember=False)`).
  - `ensure_mobile_service() -> bool` (spawns `service_command()` detached when the lock is free), `resume_mobile_service() -> bool` (at app start: if any game enabled, restore autostart wish, ensure running).
  - `control.reload() -> bool`, `control.send_notice(game_id: str, title: str, body: str) -> bool`: HTTPS to `127.0.0.1:port` with the service certificate as CA and `check_hostname=False`, header `X-LSH-Admin: admin_token()`, `X-LSH-API: 1`; stdlib `urllib` (no aiohttp on the UI side); 3 s timeout; False on any error.
  - `qt_main.main()`: `--mobile-service` → `runner.run_mobile_service(version=version_label())`; `--mobile-service-stop` → `runner.stop_mobile_service()`; both before any `QApplication`.
  - Installer: `[UninstallRun]` line `Filename: "{app}\LSH.exe"; Parameters: "--mobile-service-stop"; Flags: runhidden waituntilterminated; RunOnceId: "StopLSHPhones"`.

- [ ] **Step 1: Write the failing tests** (`RunnerTests`): `test_tls_end_to_end` (run `run_mobile_service` in a thread on a free port with one SQLite-backed game; patch `open_game` to return it; `urllib` GET `/api/hello` over TLS pinned to the service cert → 200; then `control.send_notice` → 200); `test_offline_game_recovers` (`open_game` patched to return offline twice then ready, `retry_every=0.1` → `/api/g/x/hello` state becomes `"ready"` within 2 s, without restarting); `test_second_instance_exits` (lock held → returns 0 at once); `test_stop_file_ends_service`; `test_open_game_refuses_foreign_db` (dev channel, SQLite DB with `created_by_channel='stable'` → `"refused"`).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `runner.py`, `control.py`, the `qt_main.py` flags and resume, the installer line.
- [ ] **Step 4: Run** this file and `python tests/run_all.py` → PASS.
- [ ] **Step 5: Manual check:** `python app/qt_main.py --mobile-service` from the project root with no games enabled → exits 1 at once; `--mobile-service-stop` → exits 0.
- [ ] **Step 6: Checkpoint.**

### Task 8: PHONES dialog on the PC

**Files:**
- Create: `app/qt_phones.py`
- Modify: `app/qt_databases.py` (`DatabasePicker`: a `PHONES...` button beside `HOST ON THIS PC...`, enabled when an entry is selected; opens `PhonesDialog(entry_id)`)
- Test: `tests/test_mobile_units_1200.py` (offscreen Qt, like other `qt_*` tests)

**Interfaces:**
- Consumes: `mobile.config`, `mobile.runner.ensure_mobile_service`, `mobile.control`, `sessions.default_store()`, `encode_phone_invite`, `hosting.list_adapters`, `hosting.run_firewall`, `hosting.firewall_text`.
- Produces: `PhonesDialog(entry_id: str, parent=None)` with:
  - **THIS GAME:** checkbox `ALLOW PHONES TO JOIN THIS GAME`; the phone invite as selectable text + COPY + a QR (`segno.make(code, error="m")` → PNG bytes → `QPixmap`, at least 240 px); a sessions table (USER, DEVICE, LAST SEEN, REVOKE) from `default_store().list(entry_id)` with user names from the game's `list_users()`; `SEND TEST NOTIFICATION` → `control.send_notice(entry_id, "LSH", "Test notification from the GM's PC.")` with a status line for success/failure.
  - **THIS PC (every game):** reach `LAN - SAME WI-FI` / `VPN` + adapter combo (same widgets and labels as `HostDialog`), port shown read-only, `START WITH WINDOWS` checkbox.
  - `APPLY`: save config → `run_firewall(phone_firewall_commands(...))` (on False show `firewall_text` to paste, as HostDialog does) → set start with Windows → `ensure_mobile_service()` → `control.reload()`.
  - The invite and QR are hidden until the game is allowed and applied; the invite text says which address(es) it carries.
- Pure helper for tests: `phone_invite_for(entry: dict, cfg: MobileConfig, adapters, fingerprint: str, name: str, system: str) -> str`.

- [ ] **Step 1: Write the failing tests:** `test_phone_invite_for` decodes back with the entry id as `game_id`, `cfg.port`, VPN adapter address; `test_dialog_builds_offscreen` (construct with a saved entry in the sandbox registry; the QR label has a pixmap after enabling + a patched apply).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `qt_phones.py` and the picker button.
- [ ] **Step 4: Run** → PASS; `python tests/run_all.py` → PASS.
- [ ] **Step 5: Manual check** with `run_qt_preview.bat`: open CHOOSE DATABASE → select a dev hosted game → PHONES... → allow, APPLY (accept UAC) → QR and code appear; the service process is running (`netstat -ano | findstr 5470` shows LISTENING).
- [ ] **Step 6: Checkpoint.**

### Task 9: android-app project skeleton

**Files:** (in `C:\Users\Usuário\Desktop\lsh\android-app`)
- Create: `package.json`, `app.json`, `app.config.js`, `tsconfig.json`, `.gitignore`, `.npmrc`, `index.js`, `README.md`, `assets/` (icons), `src/theme.ts`, `src/ui/kit.tsx`, `plugins/withCrashFile.js` (copied from Nox, `nox-crash.txt` → `lsh-crash.txt`)

**Interfaces:**
- Produces: `theme` (`colors` from Global Constraints, `font.mono = 'monospace'`, spacing scale); `kit.tsx`: `Screen`, `Title`, `Body`, `Muted`, `Button({label, onPress, kind?: 'primary'|'danger'|'plain', disabled?})`, `Field({label, value, onChangeText, secure?})`, `Row`.

- [ ] **Step 1: Copy Nox's `package.json` dependency versions** (expo 58.1, react-native 0.88.1, react 19.3, expo-router, expo-constants, expo-linking, expo-status-bar, expo-system-ui, expo-build-properties, expo-dev-client, react-native-screens, safe-area-context, zustand, jest/jest-expo, typescript, @types/react) **and add** `expo-secure-store`, `expo-camera`, `pako` + `@types/pako` at the versions `npx expo install` picks for SDK 58. Name `lsh-android`, version `0.1.0`. Scripts: `start`, `android`, `test`, `typecheck` as in Nox.
- [ ] **Step 2: `app.json`**: name `LSH`, slug `lsh`, version `0.1.0`, portrait, `userInterfaceStyle: "dark"`, `backgroundColor: "#070b09"`, scheme `lsh`, android package `com.lsh.databank`, `versionCode: 1`, permissions `POST_NOTIFICATIONS`, `CAMERA`; plugins `expo-router`, `expo-secure-store`, `["expo-camera", {"cameraPermission": "LSH uses the camera to scan the GM's phone invite."}]`, `./plugins/withCrashFile`, `expo-build-properties` as in Nox. `app.config.js`: `APP_VARIANT=development` → name `LSH Dev`, scheme `lshdev`, package `com.lsh.databank.dev` (Nox's file, renamed).
- [ ] **Step 3: `.gitignore`** = Nox's (including `/android`, `/keys`, `*.keystore`). Do not run `git init` (the GM sets up the repo).
- [ ] **Step 4: Run** `npm install`, then `npm run typecheck`. Expected: no errors.
- [ ] **Step 5: Checkpoint.**

### Task 10: `lsh-link` native module (pinned TLS, WebSocket, background service)

**Files:** `android-app/modules/lsh-link/` (`npx create-expo-module@latest --local lsh-link`, then replace the generated code)
- `expo-module.config.json`, `index.ts`
- `android/src/main/java/expo/modules/lshlink/LshLinkModule.kt`, `PinnedTls.kt`, `LinkConnection.kt`, `LinkService.kt`, `BootReceiver.kt`
- `android/src/main/AndroidManifest.xml`
- Create: `src/native/link.ts`, `src/native/__mocks__/link.ts`

**Interfaces:**
- Produces (TypeScript, `src/native/link.ts`, wrapping `requireNativeModule('LshLink')`):

```ts
export type LinkErrorCode = 'UNREACHABLE' | 'TIMEOUT' | 'PIN_MISMATCH';
export type HttpResult = { status: number; body: string };
export function request(url: string, fingerprint: string, method: 'GET' | 'POST',
  headers: Record<string, string>, body: string | null, timeoutMs: number): Promise<HttpResult>; // rejects { code: LinkErrorCode }
export function connect(key: string, wsUrl: string, fingerprint: string, token: string, after: number): void;
export function disconnect(key: string): void;
export function setForeground(foreground: boolean): void;
export function setBackgroundEnabled(enabled: boolean, gameName: string): void;
export function isIgnoringBatteryOptimizations(): boolean;
export function requestIgnoreBatteryOptimizations(): Promise<void>;
export type LinkEvent = { key: string; kind: 'open' | 'event' | 'closed' | 'error'; data: string; code?: number };
export function addLinkListener(fn: (e: LinkEvent) => void): { remove(): void };
```

- Native behaviour:
  - `PinnedTls`: an `X509TrustManager` + `HostnameVerifier` that accept a server **only** when the SHA-256 of the leaf certificate's DER, formatted `AA:BB:…` (upper-case, `:`-joined), equals the given fingerprint; anything else throws → reject `PIN_MISMATCH`. One OkHttpClient per fingerprint, `pingInterval(60 s)`, connect timeout 10 s.
  - `LinkConnection` (one per `key`): WebSocket with header `Authorization: Bearer <token>` and `X-LSH-API: 1`; on open sends `{"type":"resume","after":<last id>}`; tracks the last event `id` it saw; reconnects with back-off 1, 2, 4 … 30 s; **stops** on close codes 4401/4403 and emits `closed` with that code. Every message is emitted as `event` to JS. When the app is not in the foreground (`setForeground(false)`) and the event has `notify`, it posts a notification on channel `lsh_messages` (default importance), tapping it opens the app.
  - `LinkService`: foreground service, `foregroundServiceType="remoteMessaging"` (plain `startForeground` below API 34), persistent low-importance notification on channel `lsh_link`: title `LSH`, text `Connected to <gameName>`. It keeps the process (and the current `LinkConnection`) alive. `setBackgroundEnabled(true, name)` starts it and stores `{wsUrl, fingerprint, token, gameName, enabled}` in private SharedPreferences `lsh_link`; `false` stops it and clears `enabled`.
  - `BootReceiver`: on `BOOT_COMPLETED`, if `enabled` is stored, starts `LinkService`, which rebuilds the connection from the stored values.
  - Manifest: `INTERNET`, `POST_NOTIFICATIONS`, `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_REMOTE_MESSAGING`, `RECEIVE_BOOT_COMPLETED`, `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`; the service and receiver.
  - `requestIgnoreBatteryOptimizations` fires `ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` for the package.
- `__mocks__/link.ts`: jest mock with `jest.fn()` for each export and a helper `emit(e: LinkEvent)`.

- [ ] **Step 1: Generate the local module** and implement the Kotlin files and `src/native/link.ts`.
- [ ] **Step 2: Build check:** `npx expo prebuild -p android --clean` then, from the no-space build copy (see Task 13 Step 1), `./gradlew :lsh-link:compileDebugKotlin --no-daemon --max-workers=1`. Expected: BUILD SUCCESSFUL.
- [ ] **Step 3: Checkpoint.** (Behaviour is verified on the phone in Task 13: Kotlin has no unit tests in this stage.)

### Task 11: Phone-side invite, client and stores

**Files:**
- Create: `src/api/invite.ts`, `src/api/messages.ts`, `src/api/client.ts`, `src/store/games.ts`, `src/store/session.ts`
- Test: `__tests__/invite.test.ts`, `__tests__/client.test.ts`, `__tests__/games.test.ts`

**Interfaces:**
- Consumes: `src/native/link.ts`.
- Produces:
  - `type PhoneInvite = { name: string; system: string; gameId: string; hosts: string[]; port: number; fingerprint: string }`; `decodePhoneInvite(text: string): PhoneInvite` (same cleaning as Python `unpack`; base32 RFC 4648 decode written here, `pako.inflate`); throws `Error(messages.damaged)` or `Error(messages.pcCode)`.
  - `messages.ts` exact strings: `unreachable: "Can't reach the GM's PC. Is Tailscale on here, and is the GM's PC on?"`, `pinMismatch: "This game's security key changed. Ask the GM for a new phone invite."`, `badLogin: "Wrong username or password."`, `rateLimited: "Too many tries. Wait 5 minutes."`, `gameOffline: "The GM's PC is on, but the game isn't answering yet. Try again in a minute."`, `systemUnsupported: "This game's system isn't on the phone yet."`, `refused: "This game can't be opened from this LSH build."`, `appTooOld: "Update LSH on this phone (MAIS > CHECK FOR UPDATES)."`, `serviceTooOld: "The GM must update LSH on their PC."`, `damaged` and `pcCode` = the Python strings from Task 2, `unknownGame: "The GM's PC doesn't have this game for phones any more. Ask the GM for a new phone invite."`.
  - `class LshError extends Error { code: string }`.
  - `type SavedGame = PhoneInvite & { host: string; lastUsed: string }` (`host` = the address that last answered).
  - `client.ts`: `hello(game: SavedGame): Promise<{ name: string; system: string; state: string }>` (tries `game.host` first, then each of `hosts`, 10 s each, and returns which one answered via `game.host` update in the store); `login(game, username, password, device): Promise<{ token: string; user: User }>`; `me(game, token): Promise<User>`; `logout(game, token): Promise<void>`; `wsUrl(game): string` (`wss://host:port/api/g/<gameId>/ws`). Every call sends `X-LSH-API: 1`; maps link rejections and `{error}` bodies to `LshError` with the `messages` text. `type User = { id: number; username: string; display_name: string; role: string; is_admin: boolean }`.
  - `store/games.ts` (zustand): `games: SavedGame[]`, `load()`, `save(game)` (upsert by `gameId`), `forget(gameId)`, `touch(gameId, host)`; persisted as JSON in `expo-secure-store` key `games`.
  - `store/session.ts` (zustand): `current: { game: SavedGame; token: string; user: User } | null`, `signIn(game, token, user)` (token in secure store `token_<gameId>`), `restore(game): Promise<boolean>` (`me` with the saved token; false and token cleared on 401), `signOut()`; it calls `link.connect` on sign-in and `link.disconnect` on sign-out, and listens for `closed` with code 4401 → `signOut()`.

- [ ] **Step 1: Write the failing tests:**
  - `invite.test.ts`: `FIXTURE_CODE` (the literal from Task 2) decodes to the same fixture; the chat-paste variant decodes; an `LSH1-` code → `pcCode`; a truncated code → `damaged`.
  - `client.test.ts` (link mocked): `unreachable` (mock rejects `{code:'UNREACHABLE'}` on every host → `LshError` with `messages.unreachable`); `pin mismatch` → `messages.pinMismatch` and no further host is tried; `falls back to the second host and remembers it`; `401 bad_login`, `429`, `503`, `426 app_too_old` / `service_too_old`, `404 unknown_game` each map to their message; `sends X-LSH-API: 1`.
  - `games.test.ts`: save/upsert/forget/touch with `expo-secure-store` mocked; `session.restore` clears the token on 401; a `closed` link event with code 4401 signs out.
- [ ] **Step 2: Run** `npm test` → FAIL.
- [ ] **Step 3: Implement** the five files.
- [ ] **Step 4: Run** `npm test` and `npm run typecheck` → PASS.
- [ ] **Step 5: Checkpoint.**

### Task 12: Screens, background switch, update check

**Files:**
- Create: `src/app/_layout.tsx`, `src/app/index.tsx`, `src/app/join.tsx`, `src/app/login.tsx`, `src/app/(tabs)/_layout.tsx`, `src/app/(tabs)/chat.tsx`, `ficha.tsx`, `mapa.tsx`, `batalha.tsx`, `mais.tsx`, `src/ui/Banner.tsx`, `src/ui/ComingInStage.tsx`, `src/update/check.ts`
- Test: `__tests__/update.test.ts`

**Interfaces:**
- Consumes: Task 11 stores and client, `src/native/link.ts`, `kit.tsx`.
- Produces:
  - `UPDATE_REPO = "GabrielrMarcolan/LSH-Android"`; `latestRelease(fetchFn = fetch): Promise<{ version: string; apkUrl: string } | null>` (GitHub `releases/latest`, asset matching `/^LSH-Android-(\d+\.\d+\.\d+)\.apk$/`, null on any error or no asset); `isNewer(a: string, b: string): boolean`.
  - Screens:
    - `index`: `SAVED GAMES` list (name, system, last used); tap → `session.restore` → tabs, else login; long-press → `FORGET`; `JOIN A GAME` button. Empty list shows a one-line hint and the button.
    - `join`: `SCAN QR` (expo-camera `CameraView` with `barcodeScannerSettings={{ barcodeTypes: ['qr'] }}`, asks camera permission) and `PASTE CODE` field + `JOIN` → `decodePhoneInvite` → `hello` → if `state` is `system_unsupported` show that message and stop → `games.save` → login. Errors shown inline in the error colour.
    - `login`: game name header, `USERNAME`, `PASSWORD`, `SIGN IN` → `login` with `device` = `expo-constants` device name or `"Android"` → `session.signIn` → tabs.
    - `(tabs)`: bottom tabs **CHAT · FICHA · MAPA · BATALHA · MAIS**; the first four render `ComingInStage({ title, stage })` (CHAT 2, FICHA 3, MAPA 5, BATALHA 6).
    - `mais`: signed-in name and role; `BACKGROUND NOTIFICATIONS` switch (on: request `POST_NOTIFICATIONS` via `PermissionsAndroid`, then if not ignoring battery optimisation explain in one line and call `requestIgnoreBatteryOptimizations`, then `setBackgroundEnabled(true, game.name)`; off: `setBackgroundEnabled(false, '')`); `CHECK FOR UPDATES` (newer → `Linking.openURL(apkUrl)`, else "You have the latest version."); `SWITCH GAME` (back to index, keeps the token); `SIGN OUT`; version line `LSH <version> · API 1`. Placeholders for Pesquisa, Arsenal, Esquadrões, Documentos, GM listed as "arrives in stage N".
  - `_layout.tsx`: loads the games store; `AppState` change → `link.setForeground(state === 'active')`; renders `Banner` for link events whose JSON has `notify` while in the foreground; on start, `latestRelease()` once and a small "UPDATE AVAILABLE" line in MAIS when newer.

- [ ] **Step 1: Write the failing test** `update.test.ts`: picks the APK asset and version; null on HTTP error, on a release without the asset, on malformed JSON; `isNewer('0.1.1','0.1.0')` true, equal false, `'0.10.0'` vs `'0.9.9'` true.
- [ ] **Step 2: Run** `npm test` → FAIL.
- [ ] **Step 3: Implement** `check.ts` and the screens.
- [ ] **Step 4: Run** `npm test`, `npm run typecheck` → PASS.
- [ ] **Step 5: Checkpoint.**

### Task 13: Build the APK and prove it end to end

**Files:**
- Modify: `android-app/README.md` (build steps for this PC, copied and adapted from Nox's "Building the APK on Windows"; how to join a game; the stage 1 checklist below)

- [ ] **Step 1: Build copy without spaces:** mirror `android-app` (minus `node_modules`, `android`) to `C:\nb\lsh-android`, `npm install` there, `npx expo prebuild -p android --clean`, write `android/local.properties` with `sdk.dir=C:/Android/Sdk`.
- [ ] **Step 2: Build:** in `C:\nb\lsh-android\android`: `./gradlew assembleRelease --no-daemon --max-workers=1 -Dorg.gradle.jvmargs=-Xmx1536m -Pkotlin.compiler.execution.strategy=in-process -Porg.gradle.parallel=false -PreactNativeArchitectures=arm64-v8a`. Expected: `app/build/outputs/apk/release/app-release.apk` (debug-signed: no `keys/` yet). Copy it to `android-app\dist\LSH-Android-0.1.0.apk`.
- [ ] **Step 3: Full Python suite** `python tests/run_all.py` → PASS; `npm test` + `npm run typecheck` in android-app → PASS.
- [ ] **Step 4: Hand the GM the checklist** (they run it on their phone, with Tailscale on, against a **dev** hosted game, never the live one), and record each result in the README:
  1. Install the APK; open it; SAVED GAMES is empty.
  2. On the PC (dev build): CHOOSE DATABASE → dev game → PHONES... → allow → APPLY → QR shows.
  3. Phone: JOIN A GAME → SCAN QR → login with a dev user → five tabs show.
  4. PC: the session appears in PHONES...; SEND TEST NOTIFICATION → in-app banner on the phone.
  5. Phone: MAIS → BACKGROUND NOTIFICATIONS on → close the app (swipe away) → PC: SEND TEST NOTIFICATION → Android notification arrives; tapping it opens LSH.
  6. Phone Tailscale off → pull to retry / reopen → the "Can't reach the GM's PC…" message.
  7. PC: REVOKE the phone's session → the phone goes back to login.
  8. Reboot the phone → without opening LSH, PC: SEND TEST NOTIFICATION → notification arrives.
- [ ] **Step 5: Checkpoint** and report results; stage 2 planning starts after the GM's OK.

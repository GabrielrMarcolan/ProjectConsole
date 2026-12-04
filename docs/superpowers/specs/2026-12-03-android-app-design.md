# LSH on Android: phone app + LSH service on the host

Status: design approved by the GM 2026-12-03 · dev build only

## 1. Intent

The group should be able to play a whole LSH game and talk to each other
with **only their phones**: no laptop at the table. The Android app carries
**every LSH feature, adapted to a phone** (operations map, tactical battle,
sheets, research, arsenal/resources, squads, documents, chat, GM tools), not
a companion with a subset.

The game keeps living where it lives today: the **GM's PC at home hosts it**
(PostgreSQL, reached over Tailscale). Paid/cloud hosting comes later and the
design must not block it. Phone players and PC players play in the **same
game at the same time**; nobody is forced to switch.

## 2. Goals, non-goals, anti-goals

**Goals**
- An Android app (APK, sideloaded like Nox) with every LSH feature, built
  in stages (section 7).
- A new **LSH service** on the host that the phone talks to, reusing the
  existing Python game logic so every rule exists exactly once.
- Chat that behaves like a messaging app, including a phone notification
  when a message arrives while the app is closed.
- Players sign in on the phone with their **LSH username and password**
  (the same ones they use on the PC).
- PC and phone see each other's changes live (chat, battle, map).

**Non-goals (this project)**
- No hosting a game on a phone.
- No paid/cloud hosting yet (only "don't block it").
- No iOS (the stack allows it later; not built or tested now).
- No D&D 5e screens on the phone while D&D is a work in progress on the PC.
  A phone joining a D&D game is told the system isn't on the phone yet.
- No change to the Discord bot.
- No Play Store release.

**Anti-goals (a failure even if it "works")**
- A second copy of any game rule written in TypeScript. The phone shows
  and sends; the service decides.
- The database password, or any PostgreSQL login, stored on a phone.
- Any change in how a Motus Ultimatum rule plays out, or any data loss.
- The dev build touching the live database or the players' live install
  before the GM says to release (same rule as 11.x).
- A phone feature that silently behaves differently from the PC one.

## 3. Facts the design rests on

- ProjectConsole: ~54k lines of Python. ~23k are UI-free logic
  (`battle.py` 5.8k, `operations.py` 3.7k, `fichas.py`, `inventory.py`,
  `research.py`, `perks.py`, `targeting.py`, `reactions.py`, `database.py`
  with `LSHDatabase`, `systems/`). ~31k are PySide6 screens (`qt_*.py`).
  A few SQL statements live in UI files (`qt_app.py` has 9, `qt_fichas.py`,
  `qt_layout.py`, `qt_dnd_sheets.py` 1 each). More important: **many
  permission rules live only in the UI**. `qt_app.py` (14.9k lines) has
  ~150 role/clearance checks (audit log needs clearance 3, user management
  and templates clearance 4+, documents go through `can_access_document`),
  and several logic reads take no user at all (`get_document`,
  `list_all_documents`, `list_deleted_documents`). Each rule must move into
  the logic layer, taking the acting user, before an endpoint exposes it.
  Documents and the GM area are the biggest of these refactors.
- The PC app refreshes by polling: chat every 2 s, notifications 10 s,
  presence 5 s, session 2 s, map 8 s (`qt_app.py` ~2380). There is no
  LISTEN/NOTIFY.
- Users: `users` table, PBKDF2-SHA256 310k (`database.hash_password`,
  `LSHDatabase.authenticate`). Roles: `ADMIN`/`MOON` are admin
  (`ADMIN_ROLES`), others `AGENT`; plus `clearance` 1–5 and `credit_grade`.
- Invite codes (`invites.py`, `LSH1-…`) carry the **database password** and
  the host certificate fingerprint. They are secrets meant for PCs.
- Two kinds of host exist: games created with CREATE DATABASE
  (`hosting.HostServer`, bundled PostgreSQL, port 5440+), and the GM's
  **live game on a hand-installed PostgreSQL** (localhost:5432, reached as
  `cloudhost.tail138cf8.ts.net`). The service must work for both.
- Dev isolation (`app/channel.py`): dev builds only sign in to databases
  created by the dev channel; unreleased migrations go in `DEV_MIGRATIONS`.
- Nox (`Desktop\Nox`) proves the phone toolchain on this PC: Expo SDK 58,
  React Native 0.88, TypeScript, expo-router, zustand, jest, release
  signing via `plugins/withReleaseSigning.js` + git-ignored `keys/`, and
  the Windows build workarounds in Nox's README (short path with no
  spaces, `C:\Android\Sdk`, ninja 1.12.1, one Gradle worker).
- Tests: `python -m unittest discover -s tests` (75 files); throwaway PG
  clusters for real-PostgreSQL tests (see the PG testing setup).

## 4. Approaches considered

| | How | Trade-off |
|---|---|---|
| A | Phone connects to PostgreSQL directly, like the PC app | Nothing new on the host, invite codes unchanged. But no proper PG driver in React Native, every rule rewritten in TypeScript (two copies of the rules on the same tables), DB password on every phone. |
| **B (chosen)** | **An LSH service on the host, in Python, reusing the existing logic; the phone is a client of it** | Rules exist once; phone never holds DB credentials; live push over one connection; moves to paid hosting as-is. Costs: one more process and port on the host, released together with LSH. |
| C | A web page served by the host, opened in the phone's browser | Fastest to ship, but weak notifications and not the installable app wanted. Dropped. |

The GM picked **B** (2026-12-03).

## 5. Architecture

```
 Phone (Expo / React Native)                GM's PC (host)
 ┌──────────────────────┐   Tailscale   ┌──────────────────────────────┐
 │ screens, local cache │──HTTPS + WS──▶│ LSH service (Python)         │
 │ session token        │◀──live push───│  reuses app/*.py logic       │
 └──────────────────────┘               │  LSHDatabase ─▶ PostgreSQL   │
                                        └──────────────────────────────┘
 PC LSH.exe ───────────── PostgreSQL directly (unchanged) ─────▲
```

### 5.1 The LSH service (in ProjectConsole)

- Lives in `ProjectConsole/app/mobile/` (decided: it must import the same
  logic modules and ship inside the same `LSH.exe`; a separate repo would
  drift). Runs as `LSH.exe --mobile-service`: **one process per PC and
  channel**, serving every saved game the GM allowed, routed by game id
  (refined while planning stage 1). Started from the PC app by the GM through a new
  **"Allow phones"** switch on the game's host settings, with the same
  start-with-Windows option the host already has.
- It connects to PostgreSQL with the GM's own saved connection for that
  game (keyring), so it works for both the bundled host and the live
  hand-installed PostgreSQL.
- HTTP API + one WebSocket per phone. Framework: **aiohttp** (my call: HTTP
  and WebSocket in one dependency, bundles cleanly with PyInstaller). The
  existing logic is synchronous psycopg; calls run in a thread pool.
- Every endpoint is a thin wrapper over a logic function, called with the
  signed-in user as `actor`, exactly as the PC screen calls it. Every
  endpoint enforces its permission in the logic layer, never in the
  service. Where a PC screen holds its own SQL, rule or permission check
  (see section 3), that code moves into the logic layer first, with tests
  pinning the old behaviour, and the PC screen is changed to call it too.
- **Where the GM switches it on:** for bundled games, "Allow phones" sits
  in the host settings (`HostDialog`, `qt_databases.py`). The live game
  runs on a hand-installed PostgreSQL with no host screen and no
  `HostServer` certificate, so it gets a **service-only setup**: the same
  switch in the PC app's database settings for that saved game, its own
  service certificate in the LSH data folder, binding to the addresses
  PostgreSQL itself is reachable on (localhost + Tailscale IP), and
  start-with-Windows ordered after PostgreSQL (retry until it answers; the
  PostgreSQL boot race applies).
- **Live updates:** the service polls the database once on behalf of all
  connected phones (at the PC's rates or faster) and pushes "X changed"
  events over the WebSocket; the phone then fetches what changed. Moving to
  LISTEN/NOTIFY later is the builder's option, not required.
- **Port:** 5460 stable, 5470 dev (5450 is the dev host's PostgreSQL), opened in the Windows
  firewall for the same reach as the game (this PC / LAN / VPN), using the
  existing `firewall_commands` machinery.
- **TLS:** the service uses the host's self-signed certificate (or its own
  if the game has none, e.g. the live DB). The phone pins it by the
  fingerprint carried in the phone invite (5.3). Tailscale already
  encrypts, but LAN mode doesn't, so TLS is always on.
- **API versioning:** `GET /api/hello` returns service version, API level,
  game name and system. Phone and service refuse each other with a clear
  message when the API level is incompatible ("update the app" / "the GM
  must update LSH").
- **Channel:** a dev `LSH.exe` runs a dev service and keeps the same guard
  (only dev-created databases). Nothing ships to the live game until the GM
  says to release.

### 5.2 Sign-in and sessions

- Phone sends username + password once; the service checks them with
  `LSHDatabase.authenticate` and returns a random **session token**.
- Tokens are stored hashed in the **service's own SQLite file** (game id,
  user id, token hash, device name, created, last seen, revoked), not in a
  game-database migration, so releasing a phone stage never drags the
  unreleased D&D migrations along (refined while planning stage 1). The
  phone keeps the token in `expo-secure-store`.
- The GM sees and revokes phone sessions per user in the PC app (users
  admin) and the phone app's GM area. Deactivating a user kills their
  sessions.
- Session lifetime: no expiry while used; revoked after 60 days unused (my call).

### 5.3 Phone invite

- A **phone invite** is separate from `LSH1-` codes: `LSHM1-…` with game
  name, system, service addresses, port and certificate fingerprint. It
  carries **no password**, so it isn't a secret (the LSH login is the
  secret). The PC app shows it as text and as a **QR code** on the game's
  host settings ("Invite a phone"). The phone joins by scanning the QR
  (`expo-camera`) or pasting the code.
- The phone keeps a list of saved games, like the PC's database picker.
- Reaching the host is Tailscale's job, as on the PC: each phone player
  installs Tailscale for Android and joins the GM's tailnet. The app shows
  a plain hint when the host can't be reached ("Is Tailscale on?").

### 5.4 The Android app (`lsh\android-app`, its own repo)

- Same stack as Nox: Expo SDK 58, React Native 0.88, TypeScript,
  expo-router, zustand, jest; release signing from a git-ignored `keys/`
  like Nox. Its own git repo; the GM creates the GitHub remote and does
  every commit and push.
- Navigation: bottom tabs **Chat · Ficha · Mapa · Batalha · Mais**; "Mais"
  holds Pesquisa, Arsenal & recursos, Esquadrões, Documentos and, for
  ADMIN/MOON, the GM area. Text sketch:

  ```
  ┌──────────────────────────┐
  │ LSH · Operação Nome   ⚙  │
  │                          │
  │      (current tab)       │
  │                          │
  ├──────────────────────────┤
  │ Chat Ficha Mapa Bat. Mais│
  └──────────────────────────┘
  ```
- Labels follow the PC app (same language and wording, CRT look adapted:
  dark background, green/amber accents, same icons where they exist in
  `qt_icons.py`).
- The phone keeps a small local cache (last chat pages, own sheet) so
  screens open instantly, but **the service is always the truth**: no
  offline edits in this project.
- Battle and map use pan + pinch-zoom (react-native-skia, as in Nox's web
  view) with tap-to-select instead of hover.
- **Updates:** APKs go to the **android-app repo's own GitHub Releases**
  as `LSH-Android-X.Y.Z.apk` (my call). Not ProjectConsole's: the PC
  updater (`github_updates.py`) reads `releases/latest` there and expects
  `LSH-Setup_X.Y.Z.exe` in it, so an Android-only release would hide PC
  updates from every installed PC. The phone has its own version number;
  compatibility with the PC side is the API level (5.1). The app checks
  its latest release on start and offers to download and install it
  (Android asks the player to allow installs from LSH once).

### 5.5 Notifications

- In the foreground: the WebSocket delivers messages and notifications
  instantly; the app shows them in-app.
- With the app closed: a **background connection**, not Firebase (my
  call, GM delegated it 2026-12-03). Firebase sends through one Google
  project owned by the app's maker, so every self-hosted LSH would need
  either a central relay (against "no central server") or that project's
  secret key shipped inside every `LSH.exe`. The background connection
  needs neither:
  - A small native Kotlin Expo module runs an Android foreground service
    of type `remoteMessaging` (the type meant for messaging apps; it isn't
    subject to the 6-hour daily limit `dataSync` gets on Android 15). It holds the
    phone's one OkHttp WebSocket to the service (the open app uses the same one), with a
    ~60 s ping, reconnect with back-off and resume from the last event id.
  - It posts normal Android notifications (message, mention, battle turn,
    GM notification) and keeps one quiet, low-priority "LSH · connected to
    <game>" notification, which Android requires.
  - The app asks once to be excluded from battery optimisation, explaining
    why. The player can switch background notifications off in settings
    (then they only get them while the app is open).
  - When paid hosting arrives, its server may add Firebase; the
    background connection stays for self-hosted games.

## 6. What "every feature" covers (Motus Ultimatum)

Each PC area maps to a phone screen. Same rules, same permissions, phone
layout:

| PC area | Phone |
|---|---|
| Login / database picker | Saved games, QR/paste phone invite, LSH login |
| Messages, conversations, attachments, typing, notifications | Chat tab |
| Fichas (attributes, powers, custom dice, rolls), perks | Ficha tab |
| Operations map: territories, BP actions, missions, intel, reports, NPCs, government | Mapa tab |
| Squads + join requests | Mais → Esquadrões |
| Tactical battle: grid, walls/cover/water/fog, initiative, reactions, attacks (line/cone/area/chain), log | Batalha tab |
| Research (5 trees, DADOS) | Mais → Pesquisa |
| Arsenal, cart, default loadout, storage, economy | Mais → Arsenal & recursos |
| Documents, templates, versions, clearance levels | Mais → Documentos |
| GM tools: users, battle control and enemies, map editing, mission bank, settings | Mais → GM (ADMIN/MOON only) |

Explicitly not on the phone: hosting/CREATE DATABASE, COPY INTO DEV, the
PC auto-updater, test tools (`qt_test_tools.py`), the soundboard *editor*
(playback lives in Discord; triggering sounds from the phone is in scope
if the PC lets a player trigger them).

## 7. Stages (each one usable on its own, built and approved in order)

1. **Foundation**: `app/mobile/` service with hello, login, sessions,
   WebSocket, phone invite + QR on the PC, for bundled games and the live
   game's setup; Android app shell with saved games, join, login, tabs,
   update check, certificate pinning and the background-connection module
   (posting a test notification). Proven end to end on the GM's phone
   against a dev game over Tailscale.
2. **Chat & notifications**: conversations, messages, attachments,
   typing, in-app and closed-app notifications.
3. **Ficha**: sheet, rolls, perks.
4. **Arsenal & resources, research**.
5. **Operations map & squads**.
6. **Tactical battle**: player side first, then GM side.
7. **Documents and the GM area** (users, sessions, settings).

Each stage gets its own plan in `docs/superpowers/plans/`. A stage moves
logic out of `qt_*.py` only as it needs it, with tests proving the PC
behaves the same.

## 8. Releasing stages

Decided 2026-12-03 (GM delegated the call): **every stage is built
release-ready**, so the table can use phone chat after stage 2 rather than
waiting for stage 7. But a stage reaches the live game **only when the GM
says so for that stage**, using the same release routine as 11.0.0
(pg_dump first, rehearse the migration on a restored copy, then upgrade,
publish, back to dev). Consequences:
- Every logic move out of `qt_*.py` lands in a state that can ship.
- The live game's service-only setup (5.1) is part of stage 1, since
  stage 2 may go live.
- The service accepts the current API level and the one before it, so a
  player who hasn't updated the phone app keeps working through one
  release.

## 9. Testing

- Service: unittest like the rest of `tests/`, against throwaway PostgreSQL
  clusters; each endpoint tested through HTTP/WebSocket with two users,
  including "PC changes it, phone sees it" and permission refusals.
- Logic moved out of `qt_*.py`: tests that pin the old behaviour first.
- Phone: jest for API client, state stores and parsing (as in Nox);
  every stage ends with a manual run on the GM's phone over Tailscale.

## 10. Left to the builder

- Endpoint shapes and event names; polling rates within "at least as
  fast as the PC".
- How the phone pins a self-signed certificate in React Native (native
  module or config plugin); spike it at the start of stage 1.
- Screen-level layout within the tabs above.
- Exact firewall / start-with-Windows wiring, reusing `hosting.py`.

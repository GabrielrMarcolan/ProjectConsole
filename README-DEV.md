> **WORK IN PROGRESS — NOT A FINAL RELEASE.** The operations/map, messaging, and desktop UI are actively being developed. Some interactions may be slow or unstable, and features/rules may change. Back up the PostgreSQL database before updating; test new builds with non-production data first.

# LSH DATA BANK

## Current build status

**Version: 10.13.0.** (The summary below dates from 10.2.x; see Checklist.txt and history/BugListing-1.0-to-10.14.txt for later changes.) The Windows build launches the PySide6 interface. PostgreSQL authentication and database requests use worker threads. The Qt app includes document/templates and trash, Operations/Admin Map workspace views, operation and squad workflows, messages, resources/arsenal, campaign and mission administration, audit log and Discord webhook settings. Seven built-in palettes and persistent custom themes are available; the tube-TV CRT tint follows the selected theme. The app has an in-window title bar and status bar. Console help is grouped by navigation, archive, and system commands. Operations history opens in a separate dialog, and player operation BP is distinguished from persistent NPC BP reserves. The Overview page includes an unread notification count and recent notification preview. Messenger has a dedicated styled navigation entry, contact list, compact chat header and message area; presence refreshes every five seconds and incoming messages are checked every two seconds. The map has a larger workspace with compact, stable territory tabs, simplified admin editing tools, a live operation BP summary, and an attendee roster showing each invited participant’s BP and online state. Mission completion is admin-only in both the service and map controls. Visual settings now live in a Preferences workspace page and are accessible with the `PREFERENCES` console command. CRT overlays the whole application window and has configurable strength, scanlines, film grain, vignette, and chroma blend, all saved per user. Existing preference files receive safe defaults for the new scanline setting; no database migration is needed. Custom themes can be deleted while built-in themes are protected. Notifications clearly label unread/read status, category, time, title, and message preview. The Resources/Arsenal page includes saving and applying standard loadout presets. `OPEN` console navigation now targets the correct pages, including Messenger, Resources, Notifications, Administration, and Preferences. CRT mode also clips the window to rounded corners; Messenger banner and contact labels use a consistent transparent treatment. Conquest preserves active-operation government intervention intel so the intervention remains visible. Document commands support lookup by ID, title, legacy filename, or template number, filtered listings, typed creation, restore, and template-based structured records. Template creation/editing includes a guided field builder, body fields, sample preview, choice options, defaults, required fields, and indentation. Administrators can import legacy `.txt` archives from the Documents page; already-migrated documents/templates remain in the shared database, subject to access rules. Login remembering uses Windows Credential Manager. (10.24.1: the legacy Tk interface, `app/main.py` / `app/map_view.py` / `app/setup_wizard.py`, was removed; it is in git history up to v10.21.0.)

Mission authoring now has four Portuguese danger levels (BAIXO, MÉDIO, ALTO, ALTÍSSIMO), a reusable Enemy Register with a quantity per selected entry, and optional Discord image/thumbnail URLs. The player webhook uses a CCTV-style embed based on the supplied example; the developer webhook gets a separate status summary. Operation-start announcements use the same canonical operation briefing as the map: one AUTO mission, at most one carried MANUAL mission, and unresolved completed objectives, with messages split into Discord-valid batches and attendees’ combined Resources/Data totals. Operation-start webhook errors are reported in the app status without exposing webhook URLs. Operations and squad chats show presence, conversation type, unread counts, and recent-message times; newly added members start with existing messages read. Administrators can open the operation Mission Bank directly from the admin GUI. The console input focuses when its tab opens, and CRT tracking lines are thinner, dimmer, and animate less often. Operation start disables its button while the dialog is open and while an operation is active. NPCs can be selected as operation leaders, and operation attendance is a plain all-active-users checkbox list plus a leader selector.

Version 10.2.17 makes the Resources page scrollable, adds persisted scanline-thickness and letter-chroma controls, and sends administrators an inbox notification when a mission is completed. Completed Mission Bank templates are retained as archived references and excluded from future assignments. Migration 16 adds and backfills the archive timestamp. Version 10.2.18 applies the text chroma diagonally using the same red/blue palette as the screen blend and makes scanline thickness control both band width and spacing. Version 10.2.19 derives the fringe from glyph pixels, keeping label backgrounds clear. Version 10.2.20 caches the CRT overlay as one static layer, limits letter-chroma effects to visible page text, and avoids raising/repositioning the overlay on tab changes.

Migration 11 adds the Enemy Register, structured recon fields, image metadata, NPC operation leaders, and EXTREME relocation risk. Migration 12 adds online presence and unique active mission-template binding; Migration 13 adds configurable minimum Arsenal credit grades; Migration 14 scopes manual mission templates; Migration 15 adds conversation read state; Migration 16 archives completed Mission Bank templates. Legacy duplicate active templates are deactivated. Automatic recon is free; manual and faction-wide recon cost 1 BP per action. Loadouts have no weight, tier-count, or per-item quantity caps; purchases still require enough Resources/Data. The v10.2.17 build passed all 169 tests. Live PostgreSQL migration and real Discord delivery still require deployment verification. See `Checklist.txt` for the short shared checklist of active follow-ups (the old list is in `history/`).

## Run from source

```bash
python app/qt_main.py
```

Install `requirements.txt` first. Production uses PostgreSQL as its only storage backend. Existing local SQLite files are left untouched and are not imported.

## Code layout

- `app/database.py` contains database connections and record operations; SQLite is retained only for isolated unit tests.
- `app/migrations.py` contains the ordered, versioned database schema upgrades.
- `app/operations.py` contains shared map, mission, territory, and operation-point rules.
- `app/postgres_connection.py` contains PostgreSQL settings (`DEFAULT_CONNECTION_SETTINGS`) and connectivity checks; the password is stored in Windows Credential Manager.
- `app/qt_main.py`, `app/qt_app.py`, and `app/qt_auth.py` provide the shipped PySide6 interface and asynchronous database/authentication bridge.
- `app/qt_map.py`, `app/qt_session.py` and the other `app/qt_*.py` modules are the map, battle board and page widgets.
- `tests/` groups regression tests by database, form, and connection behavior.

## Database schema updates

The app tracks applied changes in the `schema_migrations` table and applies pending migrations during startup. Pending upgrades and their version records are applied in one transaction; concurrent clients serialize their migration checks. If an upgrade fails, the transaction is rolled back and startup reports which migration failed. An app build also refuses to open a database whose schema version is newer than it supports, rather than attempting a downgrade or silently changing data.

For a future release, add a new migration function and append it to `MIGRATIONS` in `app/migrations.py` with the next integer version and a unique name. Do not edit or renumber migrations already released: existing databases use the recorded versions to decide what to run. Keep migrations safe to run on real customer data, preserve existing records, and test both a fresh database and an older-schema database. Back up the production database before deploying a release that contains a migration; rollback protects against partial migration writes but does not replace a backup or reverse a migration that has already committed.

Run the regression suite from the project root with:

```powershell
python -m unittest discover -s tests
```

## TTRPG operations map

**The operations/map feature is a work in progress; its rules and interface may change between releases.** The Qt app provides separate Operations and Admin Map windows, map image overlays, zoom/pan, territory actions, admin polygon authoring, and administrative territory controls. Operation setup, mission bank, squads, messages, and campaign controls are available from their workspace pages. Only administrators can change plots, mission content, settings, and intervention quantity.

The administrator draws plots over `img\example_map.png`; new plots get sequential number names, and successful conquest renames a plot to its mission title when available. Use the mouse wheel for responsive cursor-centered zoom (including zooming well below the initial fit), drag the map with the left, middle, or right mouse button, mold starter/existing boundaries by dragging vertices, and right-click a boundary to add a vertex. The map uses saved RGB/hex palette colors, with selection highlighted pink; saved colors can be deleted from the palette. Automatic neighbors are inferred from boundaries up to seven image pixels apart; **MANUAL NEIGHBORS** in Admin Map can add or remove explicit adjacency links.

Use **MISSION** or **MISSIONS** in the main console to author global Mission Bank templates; missions are not created for a specific plot. At operation start, an eligible template is assigned to an adjacent plot for free **AUTO** recon. Admins can choose the automatic template and, when a second unbound template and eligible plot exist, a separate manual-recon template; leaving either selector on RANDOM preserves random allocation. Automatic mission allocation happens at operation start and costs no BP; manual recon only investigates an existing mission and never allocates a new template. The mission stays bound there until completed and then conquered/extracted, or until an unresolved mission relocates at a later operation start. Successful relocation moves it to an unoccupied plot, clears stale recon, and requires a new recon; completed missions stay put while awaiting conquest/extraction. Relocation risk advances through **LOW**, **MEDIUM**, **HIGH**, and **EXTREME** if the mission does not relocate. **AUTO** is a free system allocation; **MANUAL RECON** is a player-triggered action that costs 1 BP. Manual mission recon reveals mission intel only. The separate **RECON // GOVERNMENT** and **RECON // ENEMY ORG** actions reveal all plots of that faction for the current operation at one BP per faction action. Faction reveals do not carry into a new operation; administrators can inspect all faction plots on the Admin Map at any time. A reconned mission can be completed after the GM rules on it; only a completed mission can be conquered, and extraction is available only after LSH conquers the plot. Conquest and extraction each cost **1 BP** by default.

Each operation randomly places the configured number of temporary Government interventions (default **5**) on plots that are neither LSH nor Enemy territory. Their locations are hidden from players until Government faction recon; the placements remain fixed for that operation and are selected again when the next operation starts. Administrators can inspect current placements and change the intervention count, point costs, and relocation chances in **POINT SETTINGS**. Neighboring rules constrain recon/conquest to plots adjacent to LSH territory and defense to LSH plots adjacent to Enemy or Government plots; explicit manual links can correct map-boundary inference.

Administrators start an operation with all active players selected by default; uncheck users to mark them absent. The operation leader can be a present player or a registered admin NPC. Non-administrator attendees receive one base point each operation; administrators do not receive player points. The GM can select an NPC in the operations view to spend that NPC's separately managed balance on recon, mission completion, conquest, defense, or extraction. Player BP is operation-scoped: unused player balances expire when the operation closes, and a new operation awards fresh base points rather than carrying old player points forward. NPC balances are GM-managed reserves configured in Admin Map and are not automatically awarded each operation. Players can list operation history, request to join, or leave; administrators review join requests. Users with clearance 4+ can create squads; squad creators choose their operations leader. Admin-created squads cannot include the administrator who created them. Direct messages, user-created groups, and squad chats are available from **MESSAGES / SQUADS** or the console's **MESSAGES** command. The messenger uses a retro contact sidebar, searchable conversation groups, a compact contact header, and left/right chat bubbles while retaining the LSH color scheme. Messages refresh automatically and are retained for 30 days.

Automatic recon allocation at operation start is free. Manual recon costs 1 BP, and faction-wide Government or Enemy reconnaissance costs 1 BP total per faction action (not per plot); defense, conquest, and extraction each cost 1 BP. Mission completion is logged without a BP charge. Default relocation chances are 10% at LOW, 35% at MEDIUM, 75% at HIGH, and 90% at EXTREME. The GM records action success; successful conquest changes the plot owner to LSH. Only one operation can be active at a time; close it before starting the next. Messages are retained for 30 days. This is not yet a final ruleset; verify game outcomes with the GM.

## Resources, Data, Arsenal, and notifications

The Admin Map includes **ECONOMY / ARSENAL**. Administrators can grant or debit operator Resources/Data balances with a reason recorded in the ledger, configure Arsenal items (description, Tier I–V, required credit grade, active status, Resources/Data price, and per-operator quantity), and set the maximum equipped item count for each tier. Operators use **MY RESOURCES / LOADOUT** in the Operations window to view balances, acquire eligible items, and remove them from their current loadout. Acquiring an item charges its configured currencies; removing it does not refund the purchase price. Default global tier caps are I=5, II=4, III=3, IV=2, V=1. Each credit grade also has its own per-tier cap profile, editable under **CONFIGURE CREDIT-GRADE LOADOUT PROFILES**; the effective cap is the lower of the global cap and grade cap. Defaults are RECRUTA (1,0,0,0,0), AGENTE (2,1,0,0,0), AGENTE ESPECIAL (3,2,1,0,0), AGENTE CHEFE (4,3,2,1,0), ESPECIALISTA (5,4,3,2,1), and SUPERINTENDENTE (6,5,4,3,2), for Tiers I–V respectively. Credit grades follow RECRUTA < AGENTE < AGENTE ESPECIAL < AGENTE CHEFE < ESPECIALISTA < SUPERINTENDENTE.

Mission rewards are narrative-only unless they use the structured syntax `RESOURCES=12;DATA=4` (either currency may be omitted). Structured rewards are validated when a mission is saved and, on successful mission completion, granted once to all attendees marked present for that operation. Reward transactions and incoming-message notifications are stored in PostgreSQL. The messenger button shows the unread count; the main console dashboard also has a clickable **NOTIFICATIONS** card that refreshes every 12 seconds. Open **MESSAGES / SQUADS** and choose **NOTIFICATIONS** to review/read notifications. Typing indicators are lightweight and expire automatically after a short inactivity window.

## Mission webhooks and enemy register

`DISCORD WEBHOOK` configures two separate endpoints: the player mission webhook and the developer-update webhook. Operation start sends a CCTV-style mission briefing with `@everyone`, current combined attendee Resources/Data, danger level, enemy register entries, separate recon counts, recommended squad, rewards, relocation risk, and optional image/thumbnail. Completed missions still awaiting conquest/extraction receive a second status embed. The developer endpoint receives a distinct concise status update rather than the player announcement. The webhook JSON is generated in `app/discord_webhooks.py`; verify it against the target Discord channel and replace image URLs with reachable HTTPS URLs.

The global Mission Bank editor includes an **ENEMY REGISTER** manager. Register named armed personnel, vehicles, superhuman entities, equipment, and notes, then select one or more entries while authoring a template. Selected enemy details are snapshotted into the template so editing the register later does not rewrite already-authored templates or missions.

## Console easter eggs

Two undocumented console commands are intentionally omitted from `HELP`: `BADAPPLE` and `RICKROLL`. They play complete frame sequences in the console. The first run downloads the frame source from the linked projects and caches it under `~/.lsh_data_bank/easter_eggs`; after that, playback works offline. Bad Apple downloads every ASCII frame in the source project's `frames-ascii` directory, while Rickroll uses the complete 148-frame sequence from its Python frame data. The first Bad Apple download may take a few minutes because the source stores each frame separately. These easter eggs are visual only and do not play audio. Source projects: [Bad Apple For Terminal](https://github.com/trung-kieen/bad-apple-ascii) and [ASCII Rickroll](https://github.com/johnsoupir/ASCII_Rickroll).

## Windows builds

The distributable files are generated in `dist-dev\` (the test build; `publish-dist.bat` copies it to `dist-published\` once the players get it):

- `LSH.exe` is the portable application.
- `LSH-Setup.exe` installs the application and creates Start Menu and optional desktop shortcuts.
- Setup retains the stable LSH installer identity and previous install directory, so upgrades uninstall/replace the existing installation instead of registering a second app.

Install the Python dependencies and Inno Setup 6, then double-click `build.bat` (or run it from a terminal). It runs `check_version.py` to verify that `BUILD` in `app/qt_main.py` matches `AppVersion` in `LSH-Installer.iss`, runs the tests, rebuilds `dist-dev\LSH.exe` with PyInstaller, and then compiles `dist-dev\LSH-Setup.exe` with Inno Setup 6. It deletes stale output files first and fails unless both fresh outputs exist. The compiler is searched for in the standard 32-bit, 64-bit, per-user, and `PATH` locations. If the script stops at the Inno Setup check, install Inno Setup 6 from https://jrsoftware.org/isdl.php. This build is still WIP; passing tests does not replace testing the GUI and installer on Windows.

To install Python dependencies first:

```powershell
python -m pip install -r requirements.txt
```

Build the application **and installer** from the project root on Windows with:

```bat
build.bat
```

Expected fresh outputs are `dist-dev\LSH.exe` and `dist-dev\LSH-Setup.exe`. Do not distribute an old Setup if the build fails. Increment `BUILD` in `app/qt_main.py` and `AppVersion` in `LSH-Installer.iss` together for a release; `check_version.py` enforces the match.

## Build channels (11.0.0)

`CHANNEL` in `app/channel.py` is `dev` (test builds) or `stable` (the players' build). It must match `AppChannel` in `LSH-Installer.iss` and `BUILD_CHANNEL` in `build.bat`; `check_version.py` enforces this.

A dev build:

- keeps its settings in `%LOCALAPPDATA%\LSHDataBank-dev` and its passwords in Credential Manager under names ending in `(dev)`, so it never sees the players' connection or remembered login;
- has no default database host;
- installs as `LSH DATA BANK (DEV)` (its own AppId and folder), beside the players' version;
- never offers, installs or publishes updates;
- only signs in to a database it created (the `lsh_instance` row, migration 45, records the creating channel; every older database counts as `stable`). On any other database it shows "THIS DATABASE BELONGS TO THE PUBLISHED LSH" and allows only copying it (CHOOSE DATABASE > MAKE A COPY FOR TESTING), which reads one snapshot and writes nothing there.

`publish-dist.bat` refuses to copy a dev build to `dist-published`.

## Hosting and the database picker (11.0.0)

- `app/hosting.py`: one LSH PostgreSQL server per PC and channel, under `<settings>\host\pgdata` (default port 5440, superuser `lsh_host`, password in Credential Manager). Self-signed CA certificate; players connect with `sslmode=verify-ca`. Reach modes: `local` / `lan` / `vpn` decide `listen_addresses`, `pg_hba.conf` (only `hostssl` + scram per game role and network; 127.0.0.1 always) and the firewall rules (`netsh`, one UAC prompt; the refusal shows the commands to paste). Binaries: `{app}\pgsql` from the installer, `LSH_PGBIN`, or an installed PostgreSQL.
- `LSH.exe --host` keeps the server up and answers LAN discovery (`app/discovery.py`, UDP 47321; answers carry no login or password). It starts with Windows (HKCU Run) if the GM chose so, and whenever LSH opens on the host PC. `--host-stop` (run by the uninstaller) stops it.
- `app/invites.py`: invite codes (`LSH1-...`, zlib + base32) carry the addresses, port, game login and password and the certificate fingerprint; joining fetches the host's certificate and refuses a mismatch.
- `app/db_registry.py`: the picker's saved list (`databases.json`, passwords in Credential Manager). Choosing one writes it into the single current connection, so the rest of the app connects as before. `prepare_startup()` (before the first connection) goes back to the standard database (11.0.1).
- `app/copy_dev.py` (dev only): the hosted choice of MAKE A COPY FOR TESTING (11.0.4; the private choice is the TEST COPY; since 11.0.5 the sources include the published LSH's saved databases on this PC, `db_registry.published_entries`) reads one snapshot of any database (or the TEST COPY) with its GM login and makes a hosted dev database from it.
- `build.bat` stages PostgreSQL from `LSH_PGSRC` (default `C:\Program Files\PostgreSQL\18`) into `LSH_PGSTAGE` (default `%TEMP%\lsh-pgsql-stage\pgsql`) and passes it to Inno Setup.

### 11.0.8: saved games and remembered logins

- A joined game keeps every address of its invite (`hosts`); `db_registry.follow_host` (run before each connection, in `AuthController._open_database`) moves it to another one that answers when the saved one doesn't (home Wi-Fi / VPN). The pinned certificate still guards it.
- The remembered login is tied to the database it was saved on (`saved_login_for` = `login@database` in `preferences.json`; one from before 11.0.8 belongs to the players' database). LSH used to sign in with it to any game chosen.
- ADVANCED on a game already listed changes that entry and uses its certificate (`db_registry.matching_entry`); it used to fail the certificate check and make a second, "manual" entry.
- `databases.json` lines that aren't entries are skipped; discovery answers with a bad port or name and invite codes with bad addresses are refused.

### 11.0.19 / 11.0.20: no "Failed to load Python DLL" after an update; a shorter question

- Updating showed "Failed to load Python DLL '...\_MEI...\python314.dll'" twice (the update itself worked). LSH.exe is a PyInstaller one-file program: it unpacks into `%TEMP%\_MEI...` and passes that folder to its Python process through `_PYI_*` variables, which every program it starts inherits. The setup passed them to the new LSH.exe (same path as the old one), which took itself for the old one's inner process and loaded Python from the old `_MEI` folder, deleted when the old LSH closed. Reproduced with a tiny one-file exe that restarts itself through cmd.
- `process_env.independent()` (removes `_PYI_*`, sets `PYINSTALLER_RESET_ENVIRONMENT=1`) is the environment of every program LSH starts: the update's setup (`updater.launch_installer`), `LSH --host` (`hosting.ensure_host_process`) and TEST COPY windows (`test_copy.launch_window`). The last two had the same fault: they used the `_MEI` folder of the window that started them.
- "Update now?" is just the question (`qt_auto_update.ask_text`): no list of changes.
- The fix is in the LSH that starts the update, so 11.0.18 and older still show the two errors once when they update to 11.0.20.

### 11.0.17 / 11.0.18: ask first, and something on screen until the new LSH opens

- LSH asks Yes / No every time a newer release exists (`qt_auto_update._ask`, on top, application-modal). 11.0.14's `attempted.json` ("don't try the same update for a day") is gone: it also hid the update from an LSH downgraded on purpose (11.0.16 installed, then 11.0.15 by hand: no offer).
- Hand-over locks (named Windows mutexes, `updater.gui_mutex_name` / `setup_mutex_name`, "Dev" suffix in dev): every LSH window holds `LSHDataBankGUI`; the setup takes `LSHDataBankSetup` first thing in `InitializeSetup` with `CreateMutex` (Inno's `SetupMutex` directive takes it only after `InitializeSetup`: LSH waited 20 s for it, measured with a probe setup).
- After starting the setup LSH shows "Starting the installer…" until the setup lock appears (20 s at most), then quits. The setup shows its own window at once ("Updating LSH DATA BANK to X..."), waits up to 2 minutes for every LSH window to close (after 4 s: "close every LSH DATA BANK window"), removes the previous version and goes on with its progress window; LSH opens again by itself. Measured with the probe: lock seen after 0.7 s, hand-over in about 1 s.
- An LSH opened while the setup runs says "LSH is being updated…" and closes (`qt_main._setup_running`): a user who opened LSH again in the gap started a second update over the first. A second setup stops too ("already being installed").
- 11.0.13 to 11.0.16 update without asking (their own code); the new setup's window and wait work for them too.

### 11.0.15 / 11.0.16: the update's setup really starts

- `updater.launch_installer` never started the setup (since 10.22: the GM's UPDATE button too). It gave subprocess a list `["cmd", "/c", '... "setup.exe" /SILENT']`; Python escaped the inner quotes as `\"`, which cmd.exe doesn't understand. LSH closed, nothing installed, and the next opening downloaded it again: the loop you saw. Now `installer_command` is one string given to Windows as it is: `cmd.exe /d /s /c "ping ... >nul & "<setup>" /SILENT ..."`. Tested with a compiled stand-in setup that records its command line (`tests/test_installer_launch_1115.py`), also from a folder with a space and an accent.
- The update window is application-modal: LSH waits for the update (or LATER) instead of letting the user start and then closing under them.
- 11.0.13 and 11.0.14 have the broken launcher: they can't update themselves. Install 11.0.15 by hand once; 11.0.16 (latest) is there for it to update to.

### 11.0.14: the auto-update can't loop

- A setup that doesn't install (antivirus, a file in use) made every opening of LSH download it again and close LSH. `qt_auto_update` keeps the version it started in `attempted.json` (in `%TEMP%\LSH-Update`): the same version isn't tried again from the same version for 24 hours, and LSH says once how to install it by hand (state "stuck").
- The update window stays on top: after a remembered login the terminal covered it and LSH seemed to close by itself.
- 11.0.14 is the first release marked latest after v11.0.0, to test 11.0.13 updating itself (11.0.13 is a prerelease, which `releases/latest` never returns).

### 11.0.13: bug hunt (updates, publishing, tests)

- The test sandbox (`tests/_sandbox.py`) gives every test process a memory keyring: it moved the settings folders aside but the tests still reached the real Windows Credential Manager, and a stable build runs the suite as stable (the players' "LSH DATA BANK PostgreSQL" entries).
- `qt_auto_update`: one LSH window downloads at a time (`updating.lock` in `%TEMP%\LSH-Update`, ignored after 30 minutes); two windows wrote the same file. The setups of earlier updates (87 MB each) are deleted before a new download.
- `publish-dist.bat` refused while `dist-published\LSH.exe` ran, and the GM's LSH host always runs from it. The running exe is moved aside (`LSH-previous-*.exe`, Windows allows renaming a running exe); the host keeps the previous version until it restarts, and the next publish deletes the old copy.
- The UPDATES window (`update_source_note`) says updates come from GitHub Releases; it said "only from the players' database".
- Test releases are GitHub prereleases: `releases/latest` (what LSH and the README use) never returns one, so nobody gets them by themselves.

### 11.0.12: updates from GitHub Releases

- A published LSH (`github_updates.enabled()`: stable channel, frozen exe, no `LSH_NO_AUTO_UPDATE`) asks `https://api.github.com/repos/GabrielrMarcolan/ProjectConsole/releases/latest` when it opens (`qt_main._start_auto_update`, a thread, 4 s timeout). Dev builds, runs from source, the headless host and TEST windows never do. Offline, GitHub's rate limit (60 per hour per IP) or a bad answer: silent, LSH opens as usual.
- A release is installed only when its tag is `vX.Y.Z`, it holds `LSH-Setup_X.Y.Z.exe` (the same X.Y.Z), the file is under `https://github.com/GabrielrMarcolan/ProjectConsole/releases/download/`, GitHub reports its `digest` (`sha256:...`) and X.Y.Z is newer than this LSH (`updater.is_newer`). Drafts and prereleases are ignored.
- `qt_auto_update.AutoUpdater` shows "Updating LSH to X.Y.Z…" with LATER (skips it until LSH opens again), downloads with `updater.download`, checks the SHA-256 with `updater.verify` and runs the setup silently (`updater.launch_installer`); LSH quits and the setup opens the new version. A failed download or check shows a message and LSH keeps working.
- Publishing: `build.bat` (stable) -> `publish-dist.bat` (dist-published gets `LSH-Setup_X.Y.Z.exe`; `LSH.exe` keeps its name because this PC's "LSH host" startup entry starts `dist-published\LSH.exe`) -> push your commits -> `publish-release.bat` (GitHub CLI: `gh release create vX.Y.Z` with `LSH-Setup_X.Y.Z.exe` and `LSH_X.Y.Z.exe`, `--latest`; optional `release-notes.txt`). From then on every published LSH installs it the next time it opens.
- `dist-dev/` and `dist-published/` are no longer in git (`.gitignore`): the installers live in Releases. v11.0.0 (the players' version) is the first release. LSH 11.0.0 has no updater: each PC installs the first version with it (11.0.12 or later) by hand once.
- The GM's PUBLISH AN UPDATE (10.22, players' database only since 11.0.11) still works beside it.

### 11.0.11: what another game may reach on a player's PC

- Updates (`qt_app.updates_enabled(test_mode, database)`): offered, installed and published only on the players' database (host `LIVE_HOST`). Since 11.0.0 anyone can host a game, and its GM could PUBLISH AN UPDATE: any program, called "LSH 12.0", that every player of that game was offered to install (the SHA-256 is the same GM's). The UPDATES dialog says where updates come from.
- Discord webhooks (`discord_webhooks._settings`): kept per database (`databases[login@database]` in discord_webhook.json). They were the PC's: a GM who opened another game posted its missions and battles in the campaign's Discord channels (and setting another game's webhooks replaced the campaign's). Settings saved before 11.0.11 are the players' database's.
- `invites.decode_invite` reads a code pasted from a chat: text before it, `code`, ```code```, quotes and trailing punctuation (it said "damaged").

### 11.0.10: a host restart, the VPN off, the dev host beside the published one

- A pooled connection the server closed (the GM's host STOP / START, WHO CAN CONNECT between THIS PC ONLY and the network, which restarts it, a PC that slept) failed the next requests, one per pooled connection ("server closed the connection unexpectedly"). `_PostgreSQLConnection` gets `replace(dead)`: when the FIRST statement of a `connect()` block finds its connection dead, it runs on a fresh one (nothing ran, nothing was committed), up to 7 times. No extra round trip when nothing is wrong (a `check=` ping on every `getconn` would cost one per request for far players).
- `HostServer.drop_database` with a VPN host and the VPN off: the game was dropped, then rewriting `pg_hba.conf` (it needs the VPN adapter's address) raised: DELETE GAME said it failed and the picker kept the game. The rewrite is skipped then (the old line names a database and login that no longer exist; the next change rewrites it).
- The dev build's host has its own default port (5450), discovery port (47322) and firewall rule names (" (dev)"): on the GM's PC its firewall commands deleted / rewrote the published host's "LSH discovery 47321" rule, and its discovery responder couldn't bind 47321 (the published host has it).
- ADVANCED's error advice is for what was typed (`exc.lsh_kind`), not the open game's: a typo in the players' database said "ask the GM for a new invite code" while a joined game was open.
- HOST ON THIS PC > APPLY is `run_reach` (no Qt): when the players' addresses change it tells the GM that players need a new invite code. CREATE DATABASE on a host with no address points at HOST ON THIS PC (its "pick THIS PC ONLY" choice is locked in the wizard).

### 11.0.9: joining, invite codes and connection errors

- `run_join` with a game FOUND on the network connects where it answered (`entry_from_invite(invite, address, port)`): the code's addresses may be old (the router gave the GM's PC another one). Joining a game this PC hosts returns its "hosted" entry unchanged (it became a "joined" copy). An invite whose addresses are all this PC's (THIS PC ONLY) says so when it can't be reached.
- `HostServer.invite` refuses to make a code with no address (VPN / Wi-Fi off): players were told the code was damaged.
- `matching_entry` also takes the open game at another address (same database and login): ADVANCED with the GM's new address keeps the game's certificate and entry.
- `discovery.answer` drops games that don't fit in one answer (it used to cut the JSON: nobody found anything) and cuts names to 120; CREATE DATABASE names are at most 60.
- A failed connection says why: the pool's `PoolTimeout` ("couldn't get a connection after 10 sec") hid every reason; `LSHDatabase._why_no_connection` tries once directly and raises libpq's error. Joined / hosted games get their own advice (`_own_game_detail`: new invite code, GM's PC off, HOST > START) instead of root.crt / Tailscale / port 5432. "connection timeout expired" is no longer read as an expired certificate.

### Android (future): what the joining side needs

A phone would be a player joining a game (invite code, saved games, connecting), never a host. What that path uses today: `invites.py` (pure Python), `db_registry.py` and `discovery.py` (sockets, JSON), psycopg (libpq) with `sslmode=verify-ca` and the pinned certificate file, `channel.app_data_folder()` (needs the app's own folder on Android). Windows-only pieces it must not reach: the `keyring` calls (Windows Credential Manager: Android needs its own secret store; today they are in `db_registry`, `postgres_connection` and `hosting`), `postgres_connection.libpq_file_path` (already a no-op off Windows), the Tailscale CLI wake-up (skipped when the CLI isn't there), `host_repair` (it only acts on the PC that hosts the database), and everything in `hosting.py` (the server, firewall, startup entry, `msvcrt` lock). The UI is PySide6 widgets sized for a desktop.

## Game systems (11.0.0 Phase 2)

- `app/systems/`: every database runs one game system, named in its `lsh_instance` row (fixed at creation). `systems.system_of(db)` reads it (Motus Ultimatum for any database from before 11.0.0). A `GameSystem` says which main-window pages and console commands exist and how a new game starts (`new_campaign`). `motus.py` is today's LSH, unchanged; `dnd5e/` (dev builds only: `available`, and migration 47 in `DEV_MIGRATIONS`) has the rules (`rules.py`, pure), the sheets (`sheets.py`, table `system_sheets`) and the FICHAS page (`qt_dnd_sheets.py`; `qt_dnd_lists.py` is its MAGIAS, INVENTÁRIO and RECURSOS, which act at once through `SheetService.act` and aren't part of SALVAR; `equipment.py` is the weapon and armour catalogue). The lists live in the sheet's `data_json`: no migration. Battles (`battle.py`, 11.1): `DndBattleService` subclasses `BattleService` and is chosen by `systems.battle_service(db)`; `system_pins` says what a pin is (D&D sheet / stat block), `system_content` is the bestiary, `system_battles` who sees it (migration 48, dev). The battle page is the shared one: `qt_dnd_battle.DndBattlePanel` replaces its Motus boxes and `qt_dnd_bestiary.py` is the GM's bestiary. `combat.py` (pure) has conditions, cover, ranges and typed damage. Content (3d): `data/*.json` is the SRD 5.1 (from 5e-bits/5e-database, MIT; names, fields and spell summaries in Portuguese, the original text below), `content.py` merges it with the GM's entries (`system_content`; same name = the GM's replaces it), `features.py` has what classes gain by level, `qt_dnd_content.py` the picker and the GM's CONTEÚDO editor. A race / class the GM made travels in the sheet (`proprias`). A stable build refuses a D&D database with a plain message. The Discord bot follows the database's system (`lsh_bridge.system_key`, `discord-bot/dnd5e.py`); the soundboard is the same in all of them. A new system is a module there plus one line in `_SYSTEMS`. 11.0.8: D&D is parked as a work in progress (`GameSystem.note`, shown in CREATE DATABASE).
- A new Motus game (CREATE DATABASE) starts with rules only: the seeded Arsenal and catalog items are removed; perks, the research tree, conditions and settings stay.
- The operations map image lives in the database (`campaign_assets`, migration 46). Databases already in use got the old `img/example_map.png`; a new one shows a placeholder until the GM uses ADMIN MAP -> MAP IMAGE... (PNG/JPEG, up to 8 MB, fitted to 1374x831 without stretching).

## Host repair (11.0.2, 11.0.3)

`app/host_repair.py`: on the PC that hosts the database, opening LSH checks (before connecting) whether PostgreSQL answers on localhost but not on this PC's own address that the saved host name points to (it started before the VPN). If so it restarts the PostgreSQL service behind that port; Windows asks for administrator permission. 11.0.3: it also starts the service when it isn't running (found by its port in the registry). Stable builds only; other PCs stop at the first check.

## PostgreSQL connection

On first launch, choose **CHOOSE DATABASE** (11.0.0) or **ADVANCED CONNECTION...** on the Qt login screen. Enter the PostgreSQL host, port, database, username, and password. The supplied `root.crt` is bundled with the app; the password is saved in Windows Credential Manager and connection details are stored in per-user app data. Remembered operator credentials are also stored in Windows Credential Manager. The Console tab includes seven palettes and the persistent CRT display toggle.

On PowerShell, set the variables for the current process before starting the app:

```powershell
$env:LSH_DATABASE_URL = "postgresql://USER:PASSWORD@HOST:5432/DATABASE"
$env:LSH_DATABASE_SSLMODE = "verify-full"
python app/qt_main.py
```

If the provider gives you a CA bundle, set `$env:LSH_DATABASE_SSLROOTCERT` to its path before starting the app.

Alternatively, set `LSH_DATABASE_URL` before launch. Optional TLS overrides are `LSH_DATABASE_SSLMODE` (default `verify-full`) and `LSH_DATABASE_SSLROOTCERT` (CA bundle path).

While PostgreSQL is unreachable, the console still opens and displays `NO CONTACT`. Only `DATABASE STATUS`, `DATABASE CONNECT`, and `EXIT` are available; the app does not fall back to SQLite. `DATABASE CONNECT` retries saved settings or opens setup if none are configured. Its network checks distinguish DNS/Tailscale, port/firewall, TLS, login, and PostgreSQL schema-permission failures. Once connected, the app initializes the shared schema as needed and reports database size in the `STORAGE` card. Its percentage is relative to a 1 GiB reference, not a PostgreSQL quota.

The installer includes the Python runtime, PostgreSQL driver, Windows Credential Manager integration, and places a copy of `root.crt` in the current Windows user's LSH data folder. PostgreSQL TLS verification uses the bundled CA from the running app. The installer does not add a certificate authority to the Windows-wide trust store, install/enroll Tailscale, or change Windows Firewall/PostgreSQL server settings. Each client must have Tailscale installed, signed into the authorized tailnet, and approved. If a client can see the host but the app cannot connect, use the following PowerShell diagnostics (not as a routine startup requirement): `tailscale status`, `tailscale ping cloudhost.tail138cf8.ts.net`, and `Test-NetConnection cloudhost.tail138cf8.ts.net -Port 5432`. A successful Tailscale ping does not guarantee PostgreSQL TCP/TLS/authentication will succeed; compare the TCP result and the app error to isolate the layer. The database host administrator must keep PostgreSQL running, permit the client in `pg_hba.conf`/its firewall on TCP 5432, and grant the app role permission to create objects in the target schema. With `verify-full`, connect using the certificate DNS name `cloudhost.tail138cf8.ts.net`, not its `100.x` Tailscale IP.

### Set up a PostgreSQL VM

These steps target a Windows VM and a Windows computer running the app. A Linux VM can also host PostgreSQL, but its firewall and service configuration steps differ.

1. Give the VM a stable private IP address or DNS name, then install a currently supported PostgreSQL release using the official Windows installer. Select **PostgreSQL Server**, **Command Line Tools**, and **pgAdmin 4** if you want its graphical administration tool. Keep port `5432` unless it conflicts with another service. Set a strong, unique password for the `postgres` administrator and store it in a password manager.
2. **Stack Builder is optional**; it installs add-ons and is not needed to run PostgreSQL or connect this app. Skip it for a basic installation. Install PostGIS only for geospatial features, or ODBC/JDBC drivers only when other software specifically requires them. This Python app does not need a Stack Builder driver.
3. In pgAdmin, connect as `postgres`, open Query Tool, and create an app login and database. Replace the sample password with a unique one:

   ```sql
   CREATE ROLE lsh_app LOGIN PASSWORD 'replace-with-a-unique-password';
   CREATE DATABASE lsh_data_bank OWNER lsh_app;
   ```

   Do not use the `postgres` administrator login in the app; `lsh_app` should not be a PostgreSQL superuser.
4. Configure PostgreSQL to listen only on localhost and the VM's private network interface. In `pg_hba.conf`, allow only the app computer's fixed private IP (a `/32` address) to connect to `lsh_data_bank` as `lsh_app`, using `hostssl` and `scram-sha-256`. Enable TLS on the server with a certificate whose DNS name matches the host name the app will use. Restart the PostgreSQL service after changing server configuration.
5. In the VM firewall and any cloud/network firewall, allow inbound TCP `5432` **only from the app computer's fixed IP**. Do not expose PostgreSQL to the whole internet (`0.0.0.0/0`). Make sure the app computer trusts the certificate's issuing CA; obtain any private CA certificate through a trusted channel.

### Configure the app

Install dependencies once from the project directory:

```powershell
python -m pip install -r requirements.txt
```

Build the application **and installer** from the project root on Windows with:

```bat
build.bat
```

Expected fresh outputs are `dist-dev\LSH.exe` and `dist-dev\LSH-Setup.exe`. Do not distribute an old Setup if the build fails. Increment `BUILD` in `app/qt_main.py` and `AppVersion` in `LSH-Installer.iss` together for a release; `check_version.py` enforces the match.

For environment-based configuration, set the variables in the same PowerShell window that launches the app. Use the VM DNS name in the URL so it matches the TLS certificate, and URL-encode special characters in the username or password:

```powershell
$env:LSH_DATABASE_URL = "postgresql://lsh_app:URL_ENCODED_PASSWORD@postgres-vm.example.local:5432/lsh_data_bank"
$env:LSH_DATABASE_SSLMODE = "verify-full"
# Only if the server certificate uses a private CA:
$env:LSH_DATABASE_SSLROOTCERT = "C:\certs\postgres-ca.crt"
python app/qt_main.py
```

Omit the `SSLROOTCERT` line if the certificate chains to a CA trusted by Windows. In the app, run `DATABASE STATUS`, then `DATABASE CONNECT`; success reports the database, role, and PostgreSQL version. The URL and password are not displayed. These environment variables last only for that PowerShell window. Do not commit real credentials to the repository.

Existing `lsh_databank.sqlite3` files are intentionally preserved and not migrated. A new PostgreSQL database prompts for the initial administrator. Tailscale must be installed and authorized separately on clients when the server is private behind a tailnet.

## Document creation

- `ADD` opens a selector with built-in document forms and custom templates.
- Built-in forms prefill the editable body from entered fields; `REFRESH BODY` rebuilds it from the current values.
- Custom templates use the same editable, refreshable body behavior with their `{key}` placeholders. `{timestamp}` inserts the current date and time.
- Built-in and custom-template add forms include an editable timestamp. `EDIT <id>` can also change a document's timestamp. Timestamps accept `DD/MM/YYYY HH:MM AM/PM` and are stored in ISO format; the current time is prefilled.

## Custom templates

- `TEMPLATE LIST`
- `TEMPLATE CREATE` or `TEMPLATE ADD`
- `TEMPLATE EDIT <name>`
- `TEMPLATE DELETE <name>`
- `TEMPLATE ALLFIELDSTEST` prepares a template covering every custom field type, every supported indentation width, and both selected/empty choice defaults; run `ADD TEMPLATE ALLFIELDSTEST` to exercise it.
- `TEMPLATE ADD` without a name opens the same builder as `TEMPLATE CREATE`.

## Document trash

- `DELETE <id>` moves an administrator-deleted document to trash.
- `TRASH` lists recoverable documents and `RESTORE <id>` restores one.
- Deleted documents and their related records are permanently removed after 15 days.

## Operator roles

- `AGENT` is the standard role. `ADMIN` and `MOON` have administrator permissions.
- All roles are stored on user accounts and included in user-creation and activity audit records.
- Administrators can create any account; users with clearance level 4 or higher can create `AGENT` accounts up to their own clearance.
- `USERS` (or `USER LIST`) lists accounts; `USERS ADD`, `USERS EDIT <id>`, and `USERS DELETE <id>` create, edit, or disable accounts. `USER` is an alias for `USERS`.
- Account management is available to administrators and users with clearance level 4 or higher, limited to non-administrator accounts at or below the actor's clearance. Disabling an account blocks future logins and retains its documents and audit history.

## Listing Documents

- `LIST < /all`> list acessible or all documents in bank.

## Reading Documents

- `OPEN <id/title>` Open document for reading.
- `READ <id/title>` Open document for reading.


The template builder is not restricted to the built-in document categories. Template names are checked only against other saved templates; built-in types like `PERSONNEL` are not treated as template-name conflicts. When creating a new template, no existing template is assumed. Existing templates are stored in the existing SQLite database and are preserved.

Field specification: one field per line:

`key | Label | text | required`

Supported types: `text` (single-line), `multiline` (large text editor), `number`, `document_number`, `choice:Option A,Option B`. Text and large-text fields can opt into 2-, 4-, or 8-space indentation in generated bodies. Choice defaults can be selected from the configured options or left empty. Add `default=value` in the final section to set a default. Use `{key}` placeholders in the document body pattern; `body` itself is reserved for the full body pattern and is not a template field.

Use the Up and Down arrow keys in the command field to browse recent commands. `LOGIN` commands are excluded from history.

`document_number` is a positive number scoped to its template. It must be unique within that template, appears after the template name in document lists, and opens with `OPEN <template name>:<number>` (for example, `OPEN Case File:42`). `LIST <template name>` filters accessible documents for that template.

Long document lines wrap when opened to keep prose and comments within the console reading width.

The `MOON` role remains stored and fully audited. In audit-log output for other roles, MOON actor identities are classified and role labels in details are redacted.

## Notes

- This version removes the native Windows thick-frame resize border and uses the custom LSH resize grip instead, as a different approach to the persistent bright line. The custom grip is at the bottom-right corner.
- Form action buttons are given reserved space away from the resize grip.
- Python syntax and archive integrity were checked, but the Windows GUI could not be tested in this environment.
- SQLite is retained for isolated automated tests; production uses the configured shared PostgreSQL database.


## Changes in 10.0.11

- Messenger contacts are only destroyed/recreated when the rendered conversation list changes; the old order destroyed contacts before checking the cached signature, causing them to disappear during periodic refresh.
- Selecting a map plot now updates the local selection/highlight and action-button state without immediately re-querying operation balances and history. Shared data still refreshes on the normal timer.
- Enemy plots render red and Government plots purple even when a custom color was saved; fills use a solid blended color instead of stipple dots.
- Admins can double-right-click a plot in the Admin Map to request deletion. Deletion is confirmed and refused when missions, operation actions, government interventions, or intel reference that plot; operation history is not cascaded away.
- Plot rename detects case-insensitive name conflicts and reports a clear validation error.

## Active development / known limitations

The map/operation and messenger features remain **work in progress**. See `Checklist.txt` for the current implementation backlog, including remaining Windows-only visual verification of the CRT filter and future user-requested work. Items in that list are requests/known issues, not a claim that each one is already implemented.


## v10.0.11 WIP update

- Contact roster support for direct/group/squad conversations; roster access is restricted to channel members.
- Clicking the active conversation again clears selection. The idle message pane is a live digital clock and hides the composer.
- Map plot fills now use solid faction colors with no stipple texture or visible outline.
- Double-click a polygon vertex while editing a boundary to remove it (minimum three vertices retained).
- Window dragging stability remains a WIP item and requires Windows GUI testing; this build is not declared release-ready.
- Remaining visual verification and newly agreed follow-up work are tracked in `Checklist.txt`.


## v10.0.14 WIP notes

- Native Windows title-bar movement owns the complete drag gesture; no queued Tk geometry or motion callbacks are mixed into the native move loop.
- Mission Bank fields expanded with relocation risk and inferential report; mission templates are copied into the selected plot at operation start, and templates can be removed from the bank.
- Migration 7 adds the mission-bank and mission inferential-report fields to existing databases.
- Group/squad deletion order is foreign-key safe.
- Latest validation: 82 automated tests pass in the Linux test environment. Windows GUI and installer testing remain outstanding.

## Previous v10.0.13 WIP notes
- Window dragging now coalesces rapid pointer events to reduce custom-chrome repaint trails; validate on Windows at different display scales.
- Removed player-triggered AUTO RECON. At operation start, the system still draws a random mission from the mission bank and places it on an eligible neutral plot adjacent to LSH territory when possible.
- GOVERNMENT and ENEMY faction recon now reveals all plots of the chosen faction for the active operation for one manual-recon BP cost, not only neighboring plots.
- Group creators and administrators can delete group chats; squad leaders and administrators can delete squads. Members can leave groups/squads. Deleting a channel removes its message history.
- Admin MISSION BANK remains the mission-command authoring workflow, with briefing, danger, threats, recommended team, recon intel, and rewards. Use it to author entries such as “Resgate: Elfo Negro”.
- WIP: Windows GUI/drag repaint, full mission-bank workflows, and PostgreSQL multi-client behavior require hands-on testing before release.


## v10.0.15 WIP notes

- Native Windows title-bar dragging is now deferred until the initiating Tk mouse binding has unwound. A process-wide guard prevents multiple custom top-level windows from entering overlapping native move loops. Win32 failures are contained rather than escaping the Tk event callback. This is a crash-mitigation change and still requires repeated-drag testing on Windows.
- The locked main window continues to reject title-bar dragging while startup/loading is in progress.
- This work-in-progress build still requires hands-on Windows visual verification; see `Checklist.txt`.


## v10.0.16 WIP notes

- Removed the synchronous Win32 `ReleaseCapture` / `SendMessage(WM_NCLBUTTONDOWN)` title-bar drag path after reports of process termination when dragging a secondary Messages window. All custom title bars used direct Tk geometry updates in v10.0.16; this prevented the observed crashes but brought back repaint artifacts.
- Kept the separate Windows frame/taskbar setup unchanged because it also controls taskbar presence and the custom captionless look.
- Windows GUI behavior cannot be validated in the Linux test environment; rebuild both `LSH.exe` and `LSH-Setup.exe` with `build.bat` before testing.


## v10.0.17 drag handling update

Windows custom-titlebar dragging now posts `WM_NCLBUTTONDOWN / HTCAPTION` asynchronously with correctly declared Win32 ctypes signatures. This delegates the move and repaint loop to Windows/DWM rather than repeatedly changing Tk geometry. It intentionally uses `PostMessageW`, not synchronous `SendMessageW`, to avoid entering the native modal move loop from inside a Tk event callback. Non-Windows systems retain the Tk geometry fallback. This change requires stress testing on Windows, especially repeated dragging of the Messages window; automated tests cannot verify DWM repaint behavior or native stability.


## v10.0.18 WIP update

- Added migration 8 for Resources/Data balances and ledger, configurable Arsenal items/tier limits, user loadouts, notifications, and typing presence.
- Added admin economy/Arsenal tools, player balance/loadout view, credit-grade restrictions, currency costs, tier caps, and structured mission reward payouts.
- Incoming messages create notifications; the messenger has an unread-count indicator, notification inbox, and short-lived typing indicators.
- Added unchanged-map render caching, a center-map control, and a practical minimum zoom level. The main console now also shows a clickable unread-notification status card.
- Tailscale DNS-host connection checks now attempt one automatic `tailscale ping` and TCP retry before displaying a network diagnostic.
- Linux automated tests passed in this workspace. Windows UI behavior, live Tailscale/PostgreSQL retry behavior, fresh/existing DB migration, and installer upgrades still need testing.


## v10.0.19 implementation pass

- Login and Preferences remember-login controls now use compact labels, with explanatory text wrapping instead of clipping. The database setup wizard has a **Remember connection parameters on this PC** option; when unchecked, the saved profile and stored DB password are removed and the connection remains available only for the current process.
- Operations toolbar buttons wrap into a four-column grid, and the right-side operations panel can scroll vertically on smaller displays.
- Auto, manual, and faction-wide recon all cost exactly **1 BP**. Migration 9 normalizes legacy settings, and the UI no longer exposes recon costs as editable values.
- Government intervention targets are restricted to neutral plots. The administrator map now retains the true owner separately from player-facing concealed ownership, so Government and Enemy ownership render in purple and red in the admin map even when the player view conceals them.
- Main console commands `MISSIONS`, `ARSENAL`, and `DISCORD WEBHOOK` open the corresponding admin tools.
- Optional Discord mission webhooks can be configured using `DISCORD WEBHOOK` or `LSH_DISCORD_WEBHOOK_URL`. Mission creation and resolution events post asynchronously with a generic embed payload; the payload builder is isolated in `app/discord_webhooks.py` and can be replaced when the custom JSON template is supplied.
- Remaining Windows-only visual, installer, multi-client, and full workflow tests are still required.


## v10.0.20 UI and workflow pass
- Added standalone missions independent of map plots/operations, alongside reusable Mission Bank templates.
- Added separate Discord webhook configuration for mission/player notifications and developer updates.
- Added save/apply Standard Loadout preset actions to the operator Arsenal screen.
- Styled map-window dropdown menus with the LSH palette and removed several success-only popup dialogs in favor of inline state.
- Added migration 10 for standalone mission records and standard loadout presets.


## v10.0.21 mission and operation workflow pass
- Added migration 11 for enemy registry, structured recon counts, image metadata, NPC leaders, and EXTREME relocation risk. Former standalone mission records are migrated into the global template bank.
- Added global mission template editing, Enemy Register selection, and separate numeric recon counts.
- Changed recon behavior so a global template is assigned when a plot is reconned; unresolved missions relocate to an unoccupied plot instead of being deactivated. Completed missions remain bound while awaiting conquest/extraction.
- Changed operation recon labels to AUTO/MANUAL, added NPC operation leaders, all-users-selected attendance defaults, and squad whitelist/blacklist dialog.
- Added start-operation duplicate guard and CCTV-style player webhook payloads plus separate developer update payloads.
- Automated test suite: 109 tests passing; Windows GUI and live PostgreSQL/Discord validation remain outstanding.


## v10.0.22 presence, mission binding, and simplified loadouts
- Added application-wide online presence heartbeats and ONLINE/OFFLINE indicators beside direct-message contacts. Status expires automatically after two minutes without a heartbeat.
- Added migration 12: each active bank template can be bound to one plot at a time; duplicate legacy copies of the same template are deactivated.
- Map refresh interval reduced to 3 seconds so accepted join requests and newly revealed Government reconnaissance appear without reopening the map.
- Plot colors can only be customized for LSH-conquered plots; changing ownership away from LSH clears any custom color. Government, Enemy, and Neutral keep their faction colors.
- Simplified operation attendance to all active users selected by default with checkboxes and a player/NPC leader selector; removed squad attendance filters from operation setup.
- Added a side-by-side player webhook JSON preview to the mission authoring window.
- Removed tier-count, weight, and per-item quantity loadout caps. Item minimum credit grade and purchase costs remain enforced.
- Automated test suite: 109 tests passing; Windows GUI, PostgreSQL migration, installer upgrade, and real Discord delivery still need hands-on verification.


## v10.0.23 webhook, recon quantities, and Arsenal access

- Operation-start webhooks now publish every active plot-bound mission, not only newly allocated or recently reconned missions. Large briefings are split across multiple Discord messages at Discord's 10-embed limit.
- The ACTIVE CHANNEL badge is hidden while no conversation is selected and the messaging pane shows its clock; it appears only when a conversation is open.
- Replaced raw JSON mission preview with a Discord-style visual mockup showing message content, embed title/description, footer, and image/thumbnail URL placeholders. Preview refreshes as fields change.
- Removed standalone vehicle/personnel/superhuman numeric recon fields. Mission authors select Enemy Register entries and set a quantity for each; saved mission snapshots and webhook embeds carry those quantities.
- Migration 13 adds an admin configuration for minimum credit grade per Arsenal tier. Each item inherits its tier's configured minimum grade; there is no separate item-grade override. No loadout weight/count/quantity limits are introduced.
- Automated tests, Windows visual checks, PostgreSQL migration, and live Discord delivery must be verified before release.


## v10.0.24 follow-up

- Mission authoring now checks administrator permissions at the UI entry point as well as through the service authorization check.
- Mission preview refresh is debounced until typing pauses; the manual refresh button remains available. Added a line-insertion control for periculosidade, after-mission reports/inference, and rewards, and grouped those outcome fields under an AFTER MISSION heading.
- Added explicit AUTO RECON and MANUAL RECON actions to the operations map. Manual recon no longer allocates a brand-new bank template; use AUTO RECON to discover/allocate a mission first. Manual mission intel carries into the next operation only when that mission was manually reconned in the immediately preceding closed operation.
- AUTO recon mission markers and Discord embeds use red; MANUAL recon markers and Discord embeds use blue. The normal operations map no longer requests administrator-only unrevealed plot visibility; Government placements remain visible on the Admin Map.
- Dialog mouse-wheel handling now scrolls nested scrollable content when the pointer is over labels or other child widgets.
- Windows UI layout, wheel behavior, migration/live PostgreSQL behavior, and actual Discord delivery still require manual verification.


## v10.0.26 full ASCII easter eggs and operation mission controls

- Full ASCII sequences, mission selection on operation start, and operation-scoped faction recon visibility.


## v10.0.28 briefing, recon, relocation, and maximize fixes

- Operation briefings no longer expose the separate manual mission before manual recon. The briefing includes the current auto mission, manual-recon intel carried from the immediately preceding closed operation, and completed missions that still need conquest or extraction.
- Manual recon uses the operation's assigned manual mission (administrator-selected or randomly assigned at operation start), not a requirement that the selected map plot already contain that mission. The selected plot is still the recon action's location and must meet adjacency rules.
- Successful mission relocation now targets only neutral plots without an active mission that are adjacent to LSH territory. If no eligible destination exists, the mission stays put and its risk escalates rather than being moved to a conquered/unreachable plot.
- Restored the main window's native Windows thick-frame style so maximized bounds respect the taskbar work area; DWM border styling remains in place. Windows verification is still required.
- Regression suite: 121 tests passing in the development environment. Windows maximize behavior, live PostgreSQL, and Discord delivery still need manual verification.


## v10.0.28 recon and UI follow-up

- Reverted the native thick-frame maximize experiment. The main window returns to the previous custom borderless behavior and may cover the Windows taskbar when maximized; this avoids the white strip introduced by the experiment.
- Mission webhook preview no longer refreshes automatically while editing or loading templates. Use **REFRESH PREVIEW** to update it manually.
- A mission that actually relocates during operation start is excluded from auto/manual recon for that operation; it can become eligible again in the following operation. Failed relocation rolls do not incorrectly mark a mission as relocated.
- A manually reconned mission remains in the operation briefing until it relocates, at which point its recon intel is cleared. The mission is not reassigned as the next operation's automatic fallback while that manual intel remains.
- Manual recon can only be used once per operation. The map button disables after use and the service rejects duplicate attempts.
- Regression suite: 122 tests passing in the development environment; Windows UI, live PostgreSQL, and Discord delivery still require manual validation.


## v10.0.29 operation map readability and recon availability

- Reworked plot details and mission briefing into clearer cards with shorter, grouped status information. The briefing is driven by operation-scoped AUTO, MANUAL, and unresolved objective records rather than a duplicate list of plot reports.
- Renamed the OPERATIONS toolbar action to OPERATION HISTORY and replaced the plain message box with a selectable history window and a detail panel.
- The request-to-join button is disabled for users already assigned to the active operation; the service also rejects join requests from participants.
- Recon buttons display why an action is unavailable, including no active operation, a missing/invalid selected plot, a consumed manual recon, no unused Mission Bank entry, or no eligible neutral plot. A short recon guide explains costs and what each recon type reveals.
- Manual recon can allocate an unused Mission Bank template added after the operation began, placing it on an unoccupied neutral plot adjacent to LSH. The selected plot remains only the recon action location.
- Regression suite: 122 automated tests pass. Windows UI and live database behavior should still be verified before release.


## v10.0.30 canonical mission lifecycle

- Operation map markers, briefing text, and operation-start Discord announcements now share the same selection rules: one AUTO, one carried MANUAL, and any completed missions still awaiting conquest/extraction. Unused bank candidates are not drawn as active map missions.
- Manual recon creates a mission instance from the selected or randomly allocated Mission Bank template, but keeps it hidden until the next operation. It remains the single carried manual mission until relocation succeeds.
- Successful MANUAL relocation deactivates the mission in place and retires its Mission Bank template; it is not moved to another plot or recreated under the same template. Successful AUTO relocation still moves the mission to an eligible neutral plot. A mission that relocated in the current operation is excluded from recon allocation until a later operation.
- Completed missions remain in briefing while conquest or extraction is pending. Once both are complete, the active map copy is removed.
- Added a designed MANUAL RECON SUCCESS dialog showing the selected mission, 1 BP cost, and next-operation timing.
- Migration 14 adds operation-scoped manual-template selection and deactivates legacy duplicate active manual placements.

## PySide6 desktop interface (10.2.20)

`build.bat` now packages the PySide6 application. The Qt interface uses the existing PostgreSQL database, authentication rules, document access controls, and `OperationService`; remote database work runs outside the UI thread. On a new PC, choose **DATABASE CONNECTION SETTINGS** on the login screen. Database credentials are saved using Windows Credential Manager. If the database has no users, the login view offers the existing initial-admin bootstrap.

The Qt build provides document/template/trash workflows, user administration, operation start/join/close and point summaries, separate Operations/Admin Maps with polygon editing, direct/group/squad messaging, notifications, arsenal and economy, mission-bank/campaign administration, audit log, and webhook settings. The Console tab has the legacy terminal aesthetic, seven selectable palettes, and a persistent CRT tube-TV filter toggle (`CRT ON`, `CRT OFF`, or `CRT TOGGLE`). The CRT effect adds scanlines, curved-glass edging, and a vignette without blocking input. The legacy Tk interface remains in `app/main.py` as a reference; the PostgreSQL schema and existing business rules remain unchanged.

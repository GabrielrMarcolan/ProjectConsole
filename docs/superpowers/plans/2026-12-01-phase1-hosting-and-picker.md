# Phase 1: Hosting, Database Picker, Invites and Discovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Any GM can create an LSH database on their own PC from the login screen (no manual PostgreSQL install), reachable from this PC only, the LAN/Wi-Fi, or a VPN. Players join with an invite code or by picking a game found on the network. Saved databases are listed at login. The dev build can copy any database it can sign in to into a dev database.

**Architecture:** Pure, unit-tested modules do the decisions: `invites.py` (codes, certificate fingerprints, fetching a server's certificate), `hosting.py` (config/hba/certificate/firewall/autostart rendering, PostgreSQL binaries, server lifecycle), `discovery.py` (UDP query/answer) and `db_registry.py` (saved databases). The GUI (`qt_databases.py`) calls them through the existing `AuthController` worker threads. Choosing a saved database writes it into today's single "current connection" (`save_connection_settings`), so `connection_settings()` and the whole sign-in path stay as they are. A headless `LSH.exe --host` process keeps the hosted server running and answers LAN discovery.

**Tech Stack:** Python 3.14, PySide6, psycopg 3, PostgreSQL 18 binaries (bundled; dev falls back to an installed PostgreSQL), `cryptography` (new), Windows `netsh`, HKCU Run key, Inno Setup 6.

**Spec:** `docs/superpowers/specs/2026-12-01-multi-system-hosting-design.md` (section 5, Phase 1, plus COPY INTO DEV from Phase 0)

## Global Constraints

- Everything is dev-only: `channel.CHANNEL == "dev"`. Never connect to, write to or reconfigure the live database or the user's PostgreSQL service on port 5432. Tests use temp folders and throwaway clusters only.
- Settings, host data and certificates live under `channel.app_data_folder()` (dev: `%LOCALAPPDATA%\LSHDataBank-dev`): `host\pgdata`, `host\host.json`, `host\server.log`, `certs\<entry id>.crt`, `databases.json`.
- Default host port **5440**. Discovery UDP port **47321**. Superuser role **`lsh_host`**; its password lives in Credential Manager under `keyring_service("LSH DATA BANK host")`, user `lsh_host`.
- Database names `lsh_<slug>_<4 hex>`, roles `lsh_<slug>_<4 hex>_app`; slug = lowercase ASCII letters/digits of the display name, max 20, `game` if empty. Passwords: `secrets.token_urlsafe(24)`.
- pg_hba: only `hostssl <db> <role> <cidr> scram-sha-256` for players, plus `host all lsh_host 127.0.0.1/32 scram-sha-256` and `::1/128` for the local superuser. Nothing else.
- TLS: a self-signed certificate with `BasicConstraints(ca=True)`, 3650 days, CN `LSH host`, RSA 2048. Clients use `sslmode=verify-ca` with that certificate as `sslrootcert`.
- Invite codes carry the database password (secret); discovery answers never do (name, system, port, database, fingerprint, channel only).
- Reach modes: `"local"`, `"lan"`, `"vpn"`. Spec table:

  | Mode | listen_addresses | player CIDRs |
  |---|---|---|
  | local | `localhost` | 127.0.0.1/32, ::1/128 |
  | lan | `*` | each private (10/8, 172.16/12, 192.168/16) IPv4 adapter subnet |
  | vpn | `*` | the chosen adapter's subnet; an adapter in 100.64.0.0/10 (Tailscale/CGNAT) → `100.64.0.0/10` |
- Systems offered at creation: `motus` ("Motus Ultimatum") enabled; `dnd5e` ("D&D 5e") listed disabled with "(coming soon)", since Phase 3 builds it.
- Version stays 11.0.0 dev. Builds go to `dist-dev\` only; PyInstaller workpath and the PostgreSQL staging folder sit outside the project (`%TEMP%`, or `LSH_WORKPATH` / `LSH_PGSTAGE`).
- No commits unless the user asks. `python -m pyflakes app/*.py` stays clean. Delete `__pycache__` folders after test runs.
- Tests: `tests/test_hosting_1100.py` (new). Integration tests that need PostgreSQL binaries call `hosting.find_pg_bin()` and `skipTest` when it returns None; they use their own temp data folder and a free port (`hosting.free_port()`).

## Review Focus

1. **A second PC on the same Wi-Fi** finds the game and joins with the invite code: the TLS certificate checks out (verify-ca) and the fingerprint must match. Pinned by Task 1 `test_fetch_certificate_matches_fingerprint` (local TLS fake) and the Task 8 manual check.
2. **The GM refuses the UAC prompt for the firewall.** Hosting still works on this PC, and LSH shows the exact command to run. Pinned by Task 2 `test_firewall_command_*` and Task 6 `test_wizard_reports_refused_firewall`.
3. **A port already in use** (5440 taken, e.g. the user's other PostgreSQL). Creation picks the next free port, or reports it plainly. Pinned by Task 3 `test_init_server_uses_a_free_port_when_taken`.
4. **An invite code pasted with spaces, line breaks or lower case**, or a truncated one: decode tolerates whitespace and case, and rejects a damaged code with a clear message. Pinned by Task 1 `test_decode_tolerates_whitespace_and_case` / `test_decode_rejects_damaged_code`.
5. **Two LSH windows on the host PC** (GUI plus `--host`): only one process answers discovery and keeps the server. The GUI starts `--host` only when its lock is free. Pinned by Task 4 `test_host_lock_is_exclusive`.

---

### Task 1: `invites.py`: invite codes, certificate fingerprints, fetching a server certificate

**Files:** Create `app/invites.py`; Test `tests/test_hosting_1100.py` (class `InviteTests`)

**Interfaces (produces):**
- `@dataclass(frozen=True) Invite: name: str, system: str, hosts: tuple[str, ...], port: int, database: str, username: str, password: str, fingerprint: str`
- `encode_invite(invite: Invite) -> str`: JSON keys `v,n,s,h,p,d,u,w,f` (`v=1`) → `zlib.compress` → `base64.b32encode` without `=` → groups of 5 joined by `-` → prefix `LSH1-`.
- `decode_invite(text: str) -> Invite`: strips whitespace and `-`, upper-cases, requires the `LSH1` prefix, restores padding. Raises `ValueError("This invite code is damaged or incomplete. Ask the GM to send it again.")` on any decode, JSON or field error.
- `fingerprint(der: bytes) -> str`: SHA-256 hex upper case, pairs joined by `:` (95 chars).
- `short_fingerprint(fp: str) -> str`: first 4 pairs without colons, e.g. `AB12CD34`, for saying aloud.
- `pem_to_der(pem: str) -> bytes`, `der_to_pem(der: bytes) -> str` (via `ssl` module helpers).
- `fetch_server_certificate(host: str, port: int, timeout: float = 5) -> bytes` (DER): opens TCP, sends PostgreSQL SSLRequest `struct.pack("!ii", 8, 80877103)`, expects `b"S"`, wraps with an `ssl.SSLContext(PROTOCOL_TLS_CLIENT)` with `check_hostname=False, verify_mode=CERT_NONE`, returns `getpeercert(binary_form=True)`. Raises `ConnectionError("The host doesn't accept encrypted connections.")` on `b"N"`.

- [ ] **Step 1: Failing tests.** `test_invite_round_trip` (all fields survive; code starts `LSH1-`; no `=`). `test_decode_tolerates_whitespace_and_case` (code lower-cased, with spaces and `\n` inserted, decodes equal). `test_decode_rejects_damaged_code` (drop the last 6 chars → `ValueError` whose message starts "This invite code is damaged"; `"hello"` too). `test_fingerprint_format` (regex `^([0-9A-F]{2}:){31}[0-9A-F]{2}$`; `short_fingerprint` 8 chars). `test_fetch_certificate_matches_fingerprint`: a test-local thread server on `127.0.0.1:0` reads 8 bytes, answers `b"S"`, wraps the socket server-side with a certificate made by `hosting.make_certificate` (Task 2; until then use the `cryptography` library directly in the test helper), and the fetched DER's fingerprint equals the cert's. `test_fetch_certificate_refused` (server answers `b"N"` → `ConnectionError`).
- [ ] **Step 2:** Run `python -m unittest discover -s tests -p "test_hosting_1100.py" -k Invite` → ERROR `No module named 'invites'`.
- [ ] **Step 3:** `python -m pip install "cryptography>=43"`; add `cryptography>=43,<47` to `requirements.txt`; implement `app/invites.py`.
- [ ] **Step 4:** Same command → OK; pyflakes clean.

### Task 2: `hosting.py`: rendering and pure decisions

**Files:** Create `app/hosting.py`; Test `tests/test_hosting_1100.py` (class `HostingRenderTests`)

**Interfaces (produces):**
- Constants `DEFAULT_PORT = 5440`, `SUPERUSER = "lsh_host"`, `REACH_MODES = ("local", "lan", "vpn")`, `RUN_KEY_NAME = "LSH host" + (" (dev)" if dev)` (computed by `run_key_name()`).
- `host_folder() -> Path` = `channel.app_data_folder() / "host"`; `data_folder() -> Path` = `host_folder() / "pgdata"`.
- `make_certificate(common_name: str = "LSH host") -> tuple[str, str]` (cert PEM, key PEM; spec values above).
- `@dataclass Adapter: name: str, address: str, prefix: int`; `adapter_cidr(a) -> str` (`ipaddress.ip_interface(...).network`, with 100.64/10 widening); `parse_adapters(json_text: str) -> list[Adapter]` from `Get-NetIPAddress -AddressFamily IPv4 | Select InterfaceAlias,IPAddress,PrefixLength | ConvertTo-Json` (a single object or a list); `list_adapters() -> list[Adapter]` runs that PowerShell (hidden window, 10 s timeout, `[]` on failure).
- `lan_cidrs(adapters) -> list[str]` (private ranges only, no loopback / 169.254 / 100.64/10, de-duplicated, sorted); `vpn_cidr(adapter) -> str`.
- `player_cidrs(mode: str, adapters: list[Adapter], vpn_adapter: str = "") -> list[str]` per the table (raises `ValueError` for an unknown mode, or for vpn with no such adapter).
- `render_conf(port: int, mode: str) -> str`: lines `port = N`, `listen_addresses = 'localhost'|'*'`, `ssl = on`, `ssl_cert_file = 'server.crt'`, `ssl_key_file = 'server.key'`, `password_encryption = 'scram-sha-256'`, `max_connections = 60`.
- `render_hba(databases: list[tuple[str, str]], cidrs: list[str]) -> str`: the two superuser lines first, then one `hostssl` line per (db, role) × cidr.
- `firewall_commands(port: int, mode: str, cidrs: list[str]) -> list[list[str]]`: always a delete of rules named `LSH host <port>` and `LSH discovery 47321`. For lan/vpn, also `netsh advfirewall firewall add rule name="LSH host <port>" dir=in action=allow protocol=TCP localport=<port> remoteip=<cidrs comma-joined>`, and a UDP 47321 rule with the same `remoteip`. local → deletes only.
- `run_firewall(commands) -> bool`: writes them to a temp `.cmd` and runs it elevated (`powershell -NoProfile -Command Start-Process -Verb RunAs -Wait -WindowStyle Hidden cmd.exe -ArgumentList '/c "<file>"'`); `False` when UAC is refused or anything fails.
- `firewall_text(commands) -> str`: the commands as text the user can paste into an admin terminal.
- `host_command() -> list[str]`: frozen `[sys.executable, "--host"]`; from source `[pythonw.exe next to sys.executable (else sys.executable), <app>/qt_main.py, "--host"]`.
- `set_start_with_windows(on: bool) -> None` (HKCU `Software\Microsoft\Windows\CurrentVersion\Run`, value `run_key_name()`, data = quoted `host_command()`); `start_with_windows() -> bool`.
- `find_pg_bin() -> Path | None`: first of `Path(sys.executable).parent / "pgsql" / "bin"` (frozen), `<repo>/pgsql/bin` (source), `$LSH_PGBIN`, then the highest `C:\Program Files\PostgreSQL\<n>\bin`. Must contain `initdb.exe`, `pg_ctl.exe` and `postgres.exe`.
- `free_port(start: int = DEFAULT_PORT) -> int`: first port ≥ start that binds on `127.0.0.1` and `0.0.0.0`.
- `slug_names(display: str) -> tuple[str, str]` (database, role) per the Global Constraints.

- [ ] **Step 1: Failing tests:**
  - `test_certificate_is_a_ca_and_lasts_ten_years`
  - `test_parse_adapters_single_and_list`
  - `test_lan_cidrs_private_only`: 192.168.0.12/24 → `192.168.0.0/24`; 100.70.1.2/10 excluded; 127.0.0.1 and 169.254.x excluded
  - `test_vpn_cidr_widens_tailscale`: 100.70.152.76/32 → `100.64.0.0/10`
  - `test_player_cidrs_per_mode`
  - `test_render_conf_per_mode`
  - `test_render_hba_lines`: exact expected text for 2 dbs × 2 cidrs
  - `test_firewall_command_local_only_deletes`
  - `test_firewall_command_lan`: remoteip joined; both TCP and UDP rules
  - `test_firewall_text_is_pasteable`
  - `test_slug_names`: "Mesa do João!" → matches `^lsh_mesadojoo_[0-9a-f]{4}$` and role `…_app`; "" → `lsh_game_…`
  - `test_free_port_skips_a_taken_one`: bind a socket on a port, ask from it → a higher port
  - `test_host_command_and_run_key` (patch `winreg`): set/unset writes and deletes the value; the name ends with ` (dev)` in dev
- [ ] **Step 2:** Run with `-k HostingRender` → ERROR `No module named 'hosting'`.
- [ ] **Step 3:** Implement. Switch Task 1's test helper to `hosting.make_certificate`.
- [ ] **Step 4:** Tests OK; pyflakes clean.

### Task 3: `hosting.py`: server lifecycle (real PostgreSQL binaries)

**Files:** Modify `app/hosting.py`; Test `tests/test_hosting_1100.py` (class `HostServerTests`, skipped without binaries)

**Interfaces (produces):**
- `@dataclass HostConfig: port: int, mode: str, vpn_adapter: str, databases: list[dict]`. Each database dict is `{database, role, name, system}`. `load_config() -> HostConfig | None`, `save_config(cfg) -> None` (`host.json`, no secrets).
- `class HostServer(folder: Path | None = None, bin_dir: Path | None = None)`: `folder` defaults to `host_folder()`. Methods:
  - `initialized() -> bool`
  - `init(port: int, mode: str, vpn_adapter: str = "") -> HostConfig`: `free_port(port)` if taken; generates the superuser password into keyring; runs `initdb -D pgdata -U lsh_host -A scram-sha-256 --pwfile <temp, deleted after> -E UTF8 --locale=C`; writes `server.crt`/`server.key`; appends `include_if_exists = 'lsh_host.conf'` once to `postgresql.conf`; writes `lsh_host.conf` and `pg_hba.conf`; saves `host.json`.
  - `running() -> bool` (`pg_ctl status`)
  - `start(timeout=30) -> None`: `pg_ctl start -w -D pgdata -l server.log`, launched with `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB` (retry without BREAKAWAY on `OSError`) and `CREATE_NO_WINDOW`, so the server outlives the app
  - `stop() -> None` (`pg_ctl stop -m fast`)
  - `reload() -> None` (rewrites `lsh_host.conf` and `pg_hba.conf` from config, then `pg_ctl reload`)
  - `admin_connect()` (psycopg to `localhost:<port>/postgres` as `lsh_host`, `sslmode=require`, autocommit)
  - `create_database(display_name: str, system: str) -> dict` (`{database, role, password, name, system}`): `CREATE ROLE … LOGIN PASSWORD %s`, `CREATE DATABASE … OWNER …`, `REVOKE CONNECT ON DATABASE … FROM PUBLIC`, appends to config, reload
  - `set_reach(mode, vpn_adapter="")`
  - `backup(database: str, target: Path) -> Path` (`pg_dump -Fc`, password via `PGPASSWORD` in the child env only)
  - `certificate_pem() -> str`
  - `addresses() -> list[str]`: the IPv4s players use for the mode (`127.0.0.1` for local)
  - `invite(database: str, password: str) -> invites.Invite`
- The per-database password isn't stored by the host. The creator's registry entry (Task 5) keeps it in keyring, and `invite()` gets it passed in.

- [ ] **Step 1: Failing tests** (`setUp`: `find_pg_bin()` or skip; `folder` = temp dir; superuser keyring entry patched to an in-memory dict):
  - `test_init_start_create_connect_and_stop`: init on `free_port()`; start; `create_database("Mesa Teste", "motus")`; then `LSHDatabase(dsn=…, sslmode="verify-ca", sslrootcert=<certificate written to temp>)` initializes (in dev) and `instance_info()["created_by_channel"] == "dev"`; a `sslmode="disable"` connection is refused (no hba line); stop; `running()` is False
  - `test_init_server_uses_a_free_port_when_taken`: bind the requested port first → config port is greater
  - `test_backup_writes_a_dump`: file exists and is > 0 bytes
  - `test_reach_change_rewrites_hba`: lan with fake adapters → the `pg_hba.conf` text contains the CIDR
- [ ] **Step 2:** Run → FAIL (`HostServer` missing).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests OK (they don't skip on this PC: PostgreSQL 18 is installed). Afterwards no `postgres.exe` started by the tests is left running: check `Get-Process postgres | Select Path` (only the user's own service path).

### Task 4: `discovery.py` and the headless `--host` mode

**Files:** Create `app/discovery.py`; Modify `app/hosting.py` (lock, `ensure_host_process`), `app/qt_main.py` (`--host`); Test class `DiscoveryTests`

**Interfaces (produces):**
- `PORT = 47321`, `QUERY = b"LSH?1"`
- `answer(packet: bytes, config: HostConfig, fingerprint: str) -> bytes | None`: JSON `{"lsh": 1, "channel": CHANNEL, "port", "fingerprint", "games": [{"name", "system", "database"}]}`, or `None` for anything but `QUERY`
- `@dataclass(frozen=True) Found: address: str, port: int, name: str, system: str, database: str, fingerprint: str, channel: str`
- `parse_answer(data: bytes, address: str) -> list[Found]` (`[]` on garbage)
- `discover(timeout: float = 1.0, targets: list[str] | None = None) -> list[Found]`: sends to `255.255.255.255` and each adapter's directed broadcast (or to `targets` in tests); collects until the timeout; de-duplicates on (address, database)
- `class Responder(config_loader, fingerprint_loader, port=PORT)`: `serve(stop: threading.Event)` binds `0.0.0.0:port` (or `127.0.0.1` in tests via a `bind` arg)
- In `hosting.py`:
  - `host_lock_path() -> Path`
  - `acquire_host_lock() -> object | None` (`msvcrt.locking` on an open file, non-blocking; the returned handle keeps it)
  - `host_process_running() -> bool` (tries the lock, releases it at once)
  - `ensure_host_process() -> bool`: when a config exists and no host process holds the lock, spawns `host_command()` detached; returns True if one is running or was started
  - `run_host(stop=None) -> int`: takes the lock (returns 0 if taken), starts the server if needed, serves the Responder until stopped
- `qt_main.main()`: if `"--host" in sys.argv`, return `hosting.run_host()` before any QApplication

- [ ] **Step 1: Failing tests:**
  - `test_answer_and_parse_round_trip`
  - `test_answer_ignores_other_packets`
  - `test_parse_answer_rejects_garbage`
  - `test_discover_finds_a_local_responder`: Responder bound to `127.0.0.1` on a free UDP port; `discover(0.5, targets=["127.0.0.1"], port=that)`. `discover` and `Responder` take a `port` argument.
  - `test_host_lock_is_exclusive`: the first acquire returns a handle, the second returns None, release, then it acquires again
  - `test_discovery_answer_has_no_secret`: the JSON keys are exactly the set above, and `password` appears nowhere in the bytes
- [ ] **Step 2:** Run → ERROR.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests OK.

### Task 5: `db_registry.py`: saved databases, and choosing one

**Files:** Create `app/db_registry.py`; Modify `app/qt_auth.py` (slots), `app/database.py` (`set_instance_name`); Test class `RegistryTests`

**Interfaces (produces):**
- Entry dict keys: `id` (uuid hex), `name`, `system`, `host`, `port`, `database`, `username`, `sslmode`, `cert_file` (`""` = the app's root.crt), `fingerprint`, `kind` (`"hosted"` / `"joined"` / `"manual"`), `last_used` (ISO). The file is `databases.json`, `{"current": id, "entries": [...]}`.
- `list_entries() -> list[dict]` (most recent first), `get_entry(id) -> dict | None`, `save_entry(entry: dict, password: str) -> dict` (fills id/last_used, stores the password under `keyring_service("LSH DATA BANK database")` with user = id), `remove_entry(id)` (also the keyring entry and the cert file), `entry_password(id) -> str | None`, `write_certificate(id, pem) -> str` (path), `current_id() -> str | None`.
- `select_entry(id) -> None`: `save_connection_settings(host, port, database, username, password, sslmode, cert_file)`, sets `current` and `last_used`. From then on `connection_settings()` is unchanged.
- `entry_from_invite(invite, cert_pem) -> dict` (`kind="joined"`, sslmode `verify-ca`, host = the first of `invite.hosts` that answers TCP within 2 s, else the first).
- `manual_entry(host, port, database, username, sslmode) -> dict` (`kind="manual"`, `name = f"{database} @ {host}"`, `system=""` unknown).
- `LSHDatabase.set_instance_name(name: str, system: str | None = None)`: updates the `lsh_instance` row. Only called on a database this build may open.
- `AuthController` slots (all run on the worker like `configureDatabase`, then `_database_connected`):
  - `selectDatabase(entry_id: str)` (select, then reconnect)
  - `forgetDatabase(entry_id: str)`
  - `configureDatabase(...)` additionally saves a `manual` entry and makes it current
  - `instanceName` property (`instance_info()["name"]` or the entry name)

- [ ] **Step 1: Failing tests** (keyring patched to an in-memory dict):
  - `test_save_list_select_round_trip`: after `select_entry`, `postgres_connection.saved_connection_settings()` returns the entry's DSN and its cert path
  - `test_remove_entry_forgets_password_and_cert`
  - `test_registry_file_has_no_password`
  - `test_entry_from_invite`
  - `test_select_database_reconnects_auth`: offscreen controller; `qt_auth.LSHDatabase` patched to a SQLite file; after `selectDatabase` the status is `DATABASE ONLINE…` or `INITIAL ADMINISTRATOR REQUIRED`
  - `test_set_instance_name`
- [ ] **Step 2:** Run → ERROR.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests OK; `test_qt_auth`, `test_dev_channel_1100`, `test_postgres_connection` still OK.

### Task 6: The GUI: database picker, CREATE DATABASE wizard, JOIN, HOST dialog

**Files:** Create `app/qt_databases.py`; Modify `app/qt_app.py` (`LoginWindow`: a database line plus a `CHOOSE DATABASE` button; the old button text becomes `ADVANCED CONNECTION…`); Modify `app/qt_main.py` (show the picker first when `db_registry.current_id()` is None and no `LSH_DATABASE_URL` is set); Test class `PickerTests` (offscreen)

**Interfaces (produces):**
- `DatabasePicker(QDialog)(auth, parent=None)`:
  - Sections SAVED (list; double-click / OPEN = `auth.selectDatabase`; FORGET), FOUND ON THIS NETWORK (refreshed by `discovery.discover` on a worker every 4 s while visible; a dev picker shows only `channel == "dev"` answers, a stable one only `stable`), and buttons `CREATE DATABASE`, `JOIN WITH INVITE CODE`, `HOST ON THIS PC…`, `COPY A DATABASE INTO DEV…` (dev only, Task 7), `ADVANCED…`.
  - With nothing saved and nothing found, `CREATE DATABASE` is the default button and a line says "No database yet: create one, or join with the GM's invite code."
- `CreateDatabaseWizard(QDialog)(parent=None)`:
  - fields: name; system combo (Motus Ultimatum, D&D 5e disabled "(coming soon)"); reach radio (THIS PC ONLY / LAN – SAME WI-FI / VPN); VPN adapter combo from `hosting.list_adapters()`; `START WITH WINDOWS` (checked)
  - `run_create(...) -> dict` (testable without the dialog): init the host if needed → start → `create_database` → `run_firewall` (lan/vpn) → set autostart → `ensure_host_process` → save a `hosted` entry (cert written, host `127.0.0.1`, sslmode `verify-ca`) → returns `{entry, invite_code, firewall_ok, firewall_text}`
  - After that: `auth.selectDatabase(entry id)`. The login form then shows CREATE INITIAL ADMINISTRATOR (today's bootstrap), and `InviteDialog` shows the code.
- `InviteDialog(QDialog)(code: str, fingerprint: str, addresses: list[str])`: read-only text, `COPY` button, a warning line "This code contains the database password: send it only to your players.", and the short fingerprint.
- `JoinDialog(QDialog)(auth, found: discovery.Found | None = None)`:
  - paste code → `decode_invite` → `fetch_server_certificate` (first reachable host) → the fingerprint must equal `invite.fingerprint` (and `found.fingerprint` when given), else the message "The host's certificate doesn't match this invite code. Don't connect; ask the GM." → `entry_from_invite` → `save_entry` → `selectDatabase`
- `HostDialog(QDialog)(auth)`: status (running / stopped / not set up), port, mode (changeable), addresses, the hosted databases each with `INVITE CODE`, `BACKUP NOW…`, plus `START` / `STOP` and `START WITH WINDOWS`
- Ruling carried from the spec: the host controls live in this dialog (reachable before sign-in, because hosting is per PC, not per database), not in Preferences.

- [ ] **Step 1: Failing tests** (offscreen; hosting/discovery/registry functions patched):
  - `test_picker_lists_saved_entries_newest_first`
  - `test_picker_offers_create_when_empty`
  - `test_picker_found_list_filters_channel`
  - `test_wizard_run_create_saves_entry_and_returns_invite`
  - `test_wizard_reports_refused_firewall`: `run_firewall` → False ⇒ `firewall_ok False` and `firewall_text` non-empty
  - `test_wizard_local_mode_skips_firewall`
  - `test_join_rejects_fingerprint_mismatch`: no entry saved
  - `test_join_saves_and_selects`
  - `test_login_window_shows_database_line`
- [ ] **Step 2:** Run → ERROR.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests OK; `test_qt_app` OK.

### Task 7: COPY A DATABASE INTO DEV

**Files:** Modify `app/test_copy.py` (`copy_tables(source, target_con, target_is_postgres, progress)` shared by the SQLite copy and the new PostgreSQL copy); Create function `copy_into_dev(source: LSHDatabase, gm_username: str, gm_password: str, display_name: str, progress=None) -> dict` in `app/qt_databases.py`'s service part, or `app/hosting.py` if no Qt is needed (implementer's call; no Qt imports in the service); Test class `CopyIntoDevTests` (needs binaries)

**Interfaces:**
- `copy_into_dev`:
  - only in dev
  - authenticates the GM on the source (ADMIN role required, like TEST COPY)
  - makes a hosted database (`HostServer.create_database(display_name, "motus")`)
  - copies the source snapshot (`SET TRANSACTION READ ONLY`) into it at the source version (skipping the same `SKIPPED_TABLES`)
  - resets every serial sequence (`SELECT setval(pg_get_serial_sequence(t, 'id'), COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM t` for tables with an `id` column)
  - writes the `lsh_instance` row as `dev` (creating it if the source is older than 45, with name and system `motus`), then initializes (migrations)
  - saves a `hosted` entry; returns it
- The source is never written. The TEST COPY behaviour is unchanged.

- [ ] **Step 1: Failing tests:**
  - `test_copy_into_dev_from_an_old_published_database`: source = a PostgreSQL database at schema 41 with a GM, 2 users and a document, on the same throwaway host server under another role
  - after the copy:
    - the target opens in dev (not foreign)
    - its users and documents match
    - inserting a new document works (sequence reset)
    - the source's version and row counts are unchanged
  - `test_copy_into_dev_needs_the_gm`: player login → `PermissionError`, no database created
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement, plus the picker button: choose a saved entry, ask for the GM login, then copy on a worker with progress in the status.
- [ ] **Step 4:** Tests OK; `test_test_windows_10221` and `test_order_1022` (TEST COPY) still OK.

### Task 8: Packaging, docs, build and real-network check

**Files:** Modify `LSH.spec` (hiddenimports `cryptography`, `invites`, `hosting`, `discovery`, `db_registry`, `qt_databases`), `build.bat` (stages PostgreSQL binaries), `LSH-Installer.iss` (installs `{app}\pgsql`; uninstall stops the host and removes the Run value), `README-DEV.md` (short "Hosting" section), `README.md` (players' guide: a short "Entrar num jogo / Criar um jogo" section in Portuguese, no emojis), `Checklist.txt`

**Interfaces:**
- `build.bat`: `LSH_PGSRC` (default `C:\Program Files\PostgreSQL\18`) → `robocopy` of `bin` (excluding `wx*.dll`, `stackbuilder.exe`, `pgAdmin*`), `lib\*.dll` and `share` into `%LSH_PGSTAGE%` (default `%TEMP%\lsh-pgsql-stage\pgsql`). It fails clearly if `initdb.exe` is missing, and passes `/DPgStage=<that folder>` to ISCC.
- `.iss`: `Source: "{#PgStage}\*"; DestDir: "{app}\pgsql"; Flags: ignoreversion recursesubdirs createallsubdirs`. `[UninstallRun]`: `"{app}\LSH.exe" --host-stop` (hidden, waits). `qt_main` handles `--host-stop`: stops the server and removes the Run value.
- The portable `dist-dev\LSH.exe` finds PostgreSQL through `find_pg_bin()`'s fallback (installed PostgreSQL), and says so if it's missing.

- [ ] **Step 1:** Run the full suite (`python -m unittest discover -s tests`) → OK; pyflakes clean.
- [ ] **Step 2:** `build.bat` → `BUILD SUCCESS`; `dist-dev\LSH-Setup.exe` > 80 MB (PostgreSQL inside).
- [ ] **Step 3: Manual, on this PC** (the user's port-5432 service untouched; `Get-Process postgres` paths compared before and after):
  - `dist-dev\LSH.exe` → picker → CREATE DATABASE "Mesa Teste", LAN → UAC prompt (or the refusal text) → CREATE INITIAL ADMINISTRATOR → signed in
  - a second `dist-dev\LSH.exe` → JOIN WITH INVITE CODE using the invite → signs in through the LAN IP with verify-ca
  - `discovery.discover()` from a Python shell lists "Mesa Teste"
- [ ] **Step 4:** Ask the user to try a second PC on the same Wi-Fi (Checklist `[ ]` item).

# Phase 0: Dev Build Isolation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the dev build (11.0.0 dev) unable to touch the players' live database, settings or saved passwords, while it can still make a 🧪 TEST COPY of the live data.

**Architecture:** A new `app/channel.py` holds the build channel (`"dev"` / `"stable"`) and derives the settings folder and Credential Manager names from it. Migration 45 adds a one-row `lsh_instance` table recording which channel created the database. `qt_auth` refuses (in dev) to initialize or sign in to a database that dev didn't create. The installer, version check and publish script carry the channel, so a dev build installs beside the players' build and can't be promoted to `dist-published`.

**Tech Stack:** Python 3, PySide6, psycopg 3, SQLite (tests and TEST COPY), keyring, Inno Setup 6, Windows batch.

**Spec:** `docs/superpowers/specs/2026-12-01-multi-system-hosting-design.md` (section 5, "Phase 0")

## Global Constraints

- Players run 10.21.0 on the live database. Nothing in this plan may run a migration, a write or a sign-in against it from the dev build.
- Channel values: exactly `"dev"` and `"stable"`. The source tree ships `CHANNEL = "dev"` for this whole project.
- Dev settings folder: `%LOCALAPPDATA%\LSHDataBank-dev` (non-Windows: `$XDG_DATA_HOME/LSHDataBank-dev`). Stable stays `LSHDataBank`.
- Dev Credential Manager names: the stable name + `" (dev)"`, i.e. `LSH DATA BANK PostgreSQL (dev)` and `LSH DATA BANK remembered operator (dev)`.
- Stable default host stays `cloudhost.tail138cf8.ts.net`. Dev default host is `""`.
- Version: `BUILD = "11.0.0"` in `app/qt_main.py`, `AppVersion "11.0.0"` and `AppChannel "dev"` in `LSH-Installer.iss`, `BUILD_VERSION=11.0.0` / `BUILD_CHANNEL=dev` in `build.bat`.
- Dev installer AppId GUID: `{C8D4C2AB-CCA4-4109-8FD9-682C4B7BD068}`; name `LSH DATA BANK (DEV)`. Stable keeps `{C0A7F24A-52EC-4C4B-95CE-7A8722BAE310}` / `LSH DATA BANK`.
- Builds go to `dist-dev\` only; PyInstaller work path in the scratchpad (`--workpath <scratchpad>\pyi_work`); never create `build\` or `dist-<version>` folders.
- Stable-channel behaviour must be byte-for-byte today's (folders, names, defaults, guard off).
- The working tree has the user's uncommitted 10.24.1 changes. Do not commit, stash or revert anything unless the user asks. The "checkpoint" steps below replace commits.
- Run `python -m pyflakes app/*.py` after each task; it must stay clean.
- Tests live in `tests/`, add `sys.path.insert(0, <repo>/app)` and import modules flat (`import channel`), like the existing tests. `tests/_sandbox.py` already points `LOCALAPPDATA` at a temp folder; import it first (`import _sandbox  # noqa`) as existing tests do when they touch settings.

## Review Focus

1. **A dev PC with the old shared `%LOCALAPPDATA%\LSHDataBank\postgresql.json` (today's GM PC).** Dev must start with no connection, not read that file. Pinned by Task 1's `test_dev_never_reads_the_stable_settings_file`.
2. **The GM types the live connection into dev's ADVANCED settings and presses sign-in / UPDATE THE DATABASE.** Expect a refusal with no write (no audit row, no migration, no trash purge). Pinned by Task 3's `test_dev_refuses_sign_in_and_writes_nothing_on_a_published_database`.
3. **A live database already at the newest schema (no upgrade pending).** Today `_open_database` calls `db.initialize()`, which runs `purge_expired_deleted_documents()`, a write. Expect the guard to run before it. Pinned by Task 3's `test_guard_runs_before_initialize`.
4. **A brand-new empty PostgreSQL database dev is pointed at.** Expect dev to create it and stamp it `dev`, then open it normally next time. Pinned by Task 3's `test_dev_creates_and_then_reopens_an_empty_database`.
5. **Someone runs `publish-dist.bat` after building dev.** Expect a refusal, with `dist-published` untouched. Pinned by Task 5's manual check step (a batch file; there's no unit test harness for it).

---

### Task 1: Build channel, separate settings folder and saved-password names

**Files:**
- Create: `app/channel.py`
- Modify: `app/postgres_connection.py:15-41` (constants, `_settings_path`), `:299` (libpq copy folder), `:186,206,215,316,452` (keyring calls), `:483` (error text host)
- Modify: `app/test_copy.py:41-46` (`copy_folder`)
- Modify: `app/discord_webhooks.py:14-19`, `app/crt_sounds.py:24-26` (their folder)
- Modify: `app/qt_app.py:1983-1985` (use `default_connection_settings()`)
- Modify: `tests/test_postgres_connection.py:28-36` (defaults test becomes channel-aware)
- Test: `tests/test_dev_channel_1100.py` (new)

**Interfaces:**
- Produces (in `app/channel.py`):
  - `CHANNEL: str = "dev"` (module global, read at call time so tests can patch `channel.CHANNEL`)
  - `is_dev() -> bool`
  - `data_folder_name() -> str` returns `"LSHDataBank-dev"` or `"LSHDataBank"`
  - `app_data_folder() -> pathlib.Path` returns `LOCALAPPDATA` (Windows) / `XDG_DATA_HOME` (else) joined with `data_folder_name()`, using the same fallbacks `postgres_connection._settings_path` uses today
  - `keyring_service(name: str) -> str` returns `name + " (dev)"` in dev, else `name`
- Produces (in `app/postgres_connection.py`):
  - `LIVE_HOST = "cloudhost.tail138cf8.ts.net"`
  - `default_connection_settings() -> dict` (same keys as today; `host` is `""` in dev, `LIVE_HOST` in stable)
  - `DEFAULT_CONNECTION_SETTINGS` stays, as `default_connection_settings()` evaluated at import, for any caller not yet moved
  - `KEYRING_SERVICE` / `LOGIN_KEYRING_SERVICE` keep their stable strings. Every keyring call uses `keyring_service(KEYRING_SERVICE)` / `keyring_service(LOGIN_KEYRING_SERVICE)`.

- [ ] **Step 1: Write the failing tests** in `tests/test_dev_channel_1100.py`

```python
import _sandbox  # noqa: F401  (temp LOCALAPPDATA)
import os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))          # check_version (Task 5)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import channel, postgres_connection, test_copy, discord_webhooks, crt_sounds
from database import LSHDatabase          # Task 2
from migrations import apply_migrations   # Task 2

class ChannelFolderTests(unittest.TestCase):
    def test_dev_uses_its_own_settings_folder(self):
        with patch.object(channel, "CHANNEL", "dev"):
            self.assertEqual(postgres_connection._settings_path().parent.name, "LSHDataBank-dev")
            self.assertEqual(test_copy.copy_folder().parent.name, "LSHDataBank-dev")
            self.assertEqual(discord_webhooks._settings_path().parent.name, "LSHDataBank-dev")   # use the module's actual path function name
            self.assertIn("LSHDataBank-dev", str(crt_sounds._sound_folder()))                   # idem

    def test_stable_keeps_todays_folder(self):
        with patch.object(channel, "CHANNEL", "stable"):
            self.assertEqual(postgres_connection._settings_path().parent.name, "LSHDataBank")
            self.assertEqual(test_copy.copy_folder().parent.name, "LSHDataBank")

    def test_dev_never_reads_the_stable_settings_file(self):
        stable = channel.app_data_folder().parent / "LSHDataBank" / "postgresql.json"
        stable.parent.mkdir(parents=True, exist_ok=True)
        stable.write_text('{"host": "cloudhost.tail138cf8.ts.net", "port": 5432, "database": "lsh_data_bank", '
                          '"username": "lsh_app", "sslmode": "verify-full"}', encoding="utf-8")
        with patch.object(channel, "CHANNEL", "dev"):
            self.assertIsNone(postgres_connection.saved_connection_settings())

    def test_keyring_names(self):
        with patch.object(channel, "CHANNEL", "dev"):
            self.assertEqual(channel.keyring_service("LSH DATA BANK PostgreSQL"), "LSH DATA BANK PostgreSQL (dev)")
            with patch("postgres_connection.keyring.set_password") as setter:
                postgres_connection.save_connection_settings("h", 5440, "d", "u", "pw", "require")
            self.assertEqual(setter.call_args[0][0], "LSH DATA BANK PostgreSQL (dev)")
        with patch.object(channel, "CHANNEL", "stable"):
            self.assertEqual(channel.keyring_service("LSH DATA BANK PostgreSQL"), "LSH DATA BANK PostgreSQL")

    def test_default_host_per_channel(self):
        with patch.object(channel, "CHANNEL", "dev"):
            self.assertEqual(postgres_connection.default_connection_settings()["host"], "")
        with patch.object(channel, "CHANNEL", "stable"):
            self.assertEqual(postgres_connection.default_connection_settings()["host"], "cloudhost.tail138cf8.ts.net")
```

(Before writing, check the real function names in `discord_webhooks.py:14-19` and `crt_sounds.py:24-26`, and adjust those two assertions to them. If `saved_connection_settings()` returns something other than `None` for "nothing saved", assert that value instead.)

Change `tests/test_postgres_connection.py::test_setup_defaults_include_only_non_secret_connection_fields` to compare `default_connection_settings()` under `patch.object(channel, "CHANNEL", "stable")` with today's dict.

- [ ] **Step 2: Run them and see them fail**

Run: `python -m unittest tests.test_dev_channel_1100 -v` (from the project root, with `tests` on the path: `python -m unittest discover -s tests -p "test_dev_channel_1100.py" -v`)
Expected: FAIL / ERROR with `ModuleNotFoundError: No module named 'channel'`.

- [ ] **Step 3: Implement `app/channel.py` and move the four folder functions and all keyring calls onto it**

Each folder function becomes `channel.app_data_folder() / <its file or subfolder>`, imported with the module's existing `try: from .channel import … except ImportError: from channel import …` pattern. Leave `easter_eggs.CACHE_DIR` and the temp attachments folder (`qt_app.py:14161`) alone: they're caches.

- [ ] **Step 4: Run the new tests, then the whole suite**

Run: `python -m unittest discover -s tests -p "test_dev_channel_1100.py" -v` → all PASS.
Run: `python -m unittest discover -s tests` → `OK` (same count as before plus the new tests).
Run: `python -m pyflakes app/*.py` → no output.

- [ ] **Step 5: Checkpoint.** Note "Task 1 done" in the session; no commit unless the user asks.

---

### Task 2: Migration 45, the database's identity row

**Files:**
- Modify: `app/migrations.py` (new `_instance_identity`, `Migration(45, "instance_identity", _instance_identity)` appended to `MIGRATIONS`)
- Modify: `app/database.py:361-363` (`_initialize` stamps a database it created), new method `LSHDatabase.instance_info()`
- Test: `tests/test_dev_channel_1100.py` (new class `InstanceIdentityTests`)

**Interfaces:**
- Consumes: `channel.CHANNEL` (Task 1).
- Produces:
  - Table `lsh_instance(id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', system TEXT NOT NULL DEFAULT 'motus', created_by_channel TEXT NOT NULL DEFAULT 'stable', created_at TEXT NOT NULL)`. The migration inserts exactly one row: `id = uuid.uuid4().hex`, `created_at` = UTC ISO seconds, other columns default. So every database that existed before is `stable` / `motus`.
  - `LSHDatabase.instance_info(self) -> dict | None`: the row as a dict (`id, name, system, created_by_channel, created_at`), or `None` when the table doesn't exist. It must not abort a PostgreSQL transaction. Check existence first: `SELECT to_regclass('lsh_instance')` on PostgreSQL, `sqlite_master` on SQLite. Read-only.
  - `LSHDatabase._initialize`: read the schema version in its own `with self.connect()` block first (reuse `test_copy.schema_version`'s logic; to avoid the import cycle, move the function body to `migrations.current_version(con) -> int` and make `test_copy.schema_version` call it). If it was `0`, then after `apply_migrations` run `UPDATE lsh_instance SET created_by_channel=?` with `channel.CHANNEL`.

- [ ] **Step 1: Write the failing tests**

```python
class InstanceIdentityTests(unittest.TestCase):
    def _db(self, **kw):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        return LSHDatabase(folder / "t.sqlite3", **kw)

    def test_existing_database_is_marked_stable_motus(self):
        db = self._db(initialize=False)
        with db.connect() as con:
            apply_migrations(con, False, up_to=44)
        self.assertIsNone(db.instance_info())
        with db.connect() as con:
            apply_migrations(con, False)
        info = db.instance_info()
        self.assertEqual((info["created_by_channel"], info["system"]), ("stable", "motus"))
        self.assertRegex(info["id"], r"^[0-9a-f]{32}$")

    def test_database_created_by_dev_is_stamped_dev(self):
        with patch.object(channel, "CHANNEL", "dev"):
            db = self._db()
        self.assertEqual(db.instance_info()["created_by_channel"], "dev")

    def test_database_created_by_stable_is_stamped_stable(self):
        with patch.object(channel, "CHANNEL", "stable"):
            db = self._db()
        self.assertEqual(db.instance_info()["created_by_channel"], "stable")

    def test_upgrading_an_old_database_never_stamps_it_dev(self):
        db = self._db(initialize=False)
        with db.connect() as con:
            apply_migrations(con, False, up_to=44)
        with patch.object(channel, "CHANNEL", "dev"):
            db.initialize()
        self.assertEqual(db.instance_info()["created_by_channel"], "stable")
```

- [ ] **Step 2: Run them and see them fail**

Run: `python -m unittest discover -s tests -p "test_dev_channel_1100.py" -v`
Expected: the four new tests FAIL (`AttributeError: 'LSHDatabase' object has no attribute 'instance_info'`).

- [ ] **Step 3: Implement migration 45, `migrations.current_version`, `instance_info` and the stamp in `_initialize`**

The migration's SQL must run on both backends (`TEXT` columns, `?` placeholders; the `_postgres_sql` translator handles the rest, as in `_cart_and_storage`). Update `tests/test_order_1022.py` or any test that hard-codes the latest version only if it fails; most use `MIGRATIONS[-1].version`.

- [ ] **Step 4: Run the tests on SQLite, then on PostgreSQL**

Run: `python -m unittest discover -s tests` → `OK`.
Run the suite on the throwaway PostgreSQL 18 cluster (port 54329) with the scratchpad shim (`pgrun.py`; recreate it per the `postgres-testing` notes if it's gone). Expected: the same 6 known SQLite-only failures and nothing new, and `InstanceIdentityTests` pass. Drop the `lshfz*` databases afterwards and stop the cluster.
Run: `python -m pyflakes app/*.py` → no output.

- [ ] **Step 5: Checkpoint.**

---

### Task 3: The dev guard in sign-in

**Files:**
- Modify: `app/channel.py` (add `may_open`)
- Modify: `app/qt_auth.py:252-349` (`configureDatabase.configure`, `_open_database`, `_database_connected`), `:351-392` (`login`), `:514` (`createInitialAdmin`), new property `foreignDatabase`
- Modify: existing tests in `tests/test_qt_auth.py` (and any other test that feeds `AuthController` a fake database): patch `qt_auth.foreign_database` to return `False`
- Test: `tests/test_dev_channel_1100.py` (new class `DevGuardTests`, offscreen Qt like `tests/test_qt_auth.py`)

**Interfaces:**
- Consumes: `LSHDatabase.instance_info()`, `migrations.current_version(con)` (Task 2); `channel.CHANNEL` (Task 1).
- Produces:
  - `channel.may_open(db_channel: str | None, schema_version: int) -> bool`: always `True` in stable. In dev: `True` when `schema_version == 0` or `db_channel == "dev"`, else `False`.
  - `qt_auth.foreign_database(db) -> bool`: reads the version and `instance_info()` (read-only) and returns `not channel.may_open(...)`.
  - `_open_database()` and `configure()` return a 4-tuple `(db, bootstrap_required, upgrade_or_None, foreign: bool)`. `foreign_database` is checked **first**, before `pending_upgrade` and before `db.initialize()`. A foreign database returns `(db, False, None, True)` without initializing. `_database_connected` unpacks the 4-tuple and stores `self._foreign`.
  - Exact status text for a foreign database: `"THIS DATABASE BELONGS TO THE PUBLISHED LSH // the dev build can only make a 🧪 TEST COPY of it"`.
  - `login()` and `createInitialAdmin()`: when `self._foreign`, set that status and return without touching the database. The remembered-login auto sign-in in `_database_connected` is skipped too.
  - `openTestCopy` is unchanged: it stays allowed on a foreign database (it reads one snapshot and authenticates, both read-only).
  - `@Property(bool, notify=statusChanged) foreignDatabase`.

- [ ] **Step 1: Write the failing tests**

Build real SQLite databases and hand them to the controller by patching `qt_auth.connection_settings` → `("postgresql://x", "require", "")` and `qt_auth.LSHDatabase` → a factory returning `LSHDatabase(path, initialize=False)`. Wait for the controller's first status with a `QEventLoop` bounded by a 5 s timer, as `tests/test_qt_auth.py` does.

```python
class DevGuardTests(unittest.TestCase):
    # helper: make_published_db(path) -> full schema, lsh_instance 'stable', user gm/pw ADMIN
    # helper: open_controller(path) -> AuthController after its first task finished

    def test_dev_refuses_sign_in_and_writes_nothing_on_a_published_database(self):
        path = make_published_db(...)
        before = snapshot(path)          # (schema version, COUNT(*) audit_log, COUNT(*) deleted docs)
        with patch.object(channel, "CHANNEL", "dev"):
            auth = open_controller(path)
            self.assertTrue(auth.foreignDatabase)
            self.assertIn("BELONGS TO THE PUBLISHED LSH", auth.status)
            auth.login("gm", "pw"); wait_idle(auth)
            self.assertFalse(auth.sessionActive)
            self.assertIn("BELONGS TO THE PUBLISHED LSH", auth.status)
        self.assertEqual(snapshot(path), before)

    def test_dev_refuses_the_update_on_an_older_published_database(self):
        # published db at version 44 (apply_migrations up_to=44), login as GM
        # -> no migration ran: current_version stays 44, no lsh_instance table

    def test_guard_runs_before_initialize(self):
        # published db at the newest version holding one trashed document older than 15 days:
        # after open_controller + login, the document is still in the trash

    def test_dev_creates_and_then_reopens_an_empty_database(self):
        # empty file -> bootstrapRequired True, foreignDatabase False;
        # createInitialAdmin(...) -> instance_info()['created_by_channel'] == 'dev';
        # a new controller on the same file -> status starts with "DATABASE ONLINE"

    def test_stable_build_opens_a_published_database_as_today(self):
        # patch CHANNEL 'stable' -> foreignDatabase False, login works

    def test_dev_can_still_make_a_test_copy_of_a_published_database(self):
        # foreign db; auth.openTestCopy(True, "gm", "pw") -> sessionActive True, testMode True;
        # snapshot(path) unchanged
```

(`snapshot` and the helpers are test-local. Every assertion above is required; the helper bodies are the implementer's.)

- [ ] **Step 2: Run them and see them fail**

Run: `python -m unittest discover -s tests -p "test_dev_channel_1100.py" -v`
Expected: `DevGuardTests` FAIL (`AttributeError: ... 'foreignDatabase'`, or a login that succeeds).

- [ ] **Step 3: Implement `may_open`, `foreign_database` and the guard in `qt_auth`; patch the fakes in the existing auth tests**

- [ ] **Step 4: Run the tests**

Run: `python -m unittest discover -s tests` → `OK`.
Run: `python -m pyflakes app/*.py` → no output.

- [ ] **Step 5: Checkpoint.**

---

### Task 4: Updates off and "DEV" visible in the dev build

**Files:**
- Modify: `app/qt_main.py:23-31` (`BUILD = "11.0.0"`; `app.setApplicationVersion(QT_BUILD + ("-dev" if is_dev() else ""))`)
- Modify: `app/qt_app.py` (new module function `updates_enabled(test_mode: bool) -> bool`, used by `_check_update` (2433), `_update_found` (2441) and `_update_dialog` (2451-2468); login window title at 1764)
- Test: `tests/test_dev_channel_1100.py` (class `DevUpdatesTests`)

**Interfaces:**
- Consumes: `channel.is_dev()`.
- Produces: `qt_app.updates_enabled(test_mode: bool) -> bool` returns `not test_mode and not channel.is_dev()`.
  - `_check_update` returns early when it's `False` (no poll, so no update ever offered).
  - `_update_dialog` in dev shows `"DEV BUILD: updates are off here."` instead of the test-mode line, with no INSTALL and no PUBLISH controls, as test mode does today.
  - Login window title: `"LSH DATA BANK // SECURE ACCESS"` + `" (DEV)"` in dev.

- [ ] **Step 1: Write the failing test**

```python
class DevUpdatesTests(unittest.TestCase):
    def test_updates_only_in_stable_outside_the_test_copy(self):
        import qt_app
        with patch.object(channel, "CHANNEL", "dev"):
            self.assertFalse(qt_app.updates_enabled(False))
        with patch.object(channel, "CHANNEL", "stable"):
            self.assertTrue(qt_app.updates_enabled(False))
            self.assertFalse(qt_app.updates_enabled(True))
```

- [ ] **Step 2: Run it and see it fail** (`AttributeError: module 'qt_app' has no attribute 'updates_enabled'`).

- [ ] **Step 3: Implement as in Interfaces.** `qt_main.BUILD` goes to `"11.0.0"` here; `LSH-Installer.iss` and `build.bat` move with it in Task 5, before any build.

- [ ] **Step 4: Run the tests**

Run: `python -m unittest discover -s tests` → `OK`.
Run: `python -m pyflakes app/*.py` → no output.

- [ ] **Step 5: Checkpoint.**

---

### Task 5: Installer, version check and publish script know the channel; build 11.0.0 dev

**Files:**
- Modify: `LSH-Installer.iss` (channel defines, AppId and name per channel, the uninstall registry key in `[Code]` from the macro, `root.crt` destination folder)
- Modify: `check_version.py` (reads and compares the channel)
- Modify: `build.bat` (`BUILD_VERSION=11.0.0`, `BUILD_CHANNEL=dev`, passes both to the check, writes the channel into `VERSION.txt`, adds `--workpath` to the scratchpad)
- Modify: `publish-dist.bat` (refuses a dev build)
- Modify: `README-DEV.md` (one short "Build channels" section, no emojis), `Checklist.txt` (a new 11.0.0 section at the top in the file's own style)
- Test: `tests/test_dev_channel_1100.py` (class `VersionCheckTests`)

**Interfaces:**
- Consumes: `app/channel.py` `CHANNEL` line (read as text by `check_version.py`, not imported).
- Produces:
  - `LSH-Installer.iss` top:
    ```
    #define AppVersion "11.0.0"
    #define AppChannel "dev"
    #if AppChannel == "dev"
      #define AppName "LSH DATA BANK (DEV)"
      #define AppGuid "C8D4C2AB-CCA4-4109-8FD9-682C4B7BD068"
      #define DataFolder "LSHDataBank-dev"
    #else
      #define AppName "LSH DATA BANK"
      #define AppGuid "C0A7F24A-52EC-4C4B-95CE-7A8722BAE310"
      #define DataFolder "LSHDataBank"
    #endif
    ```
    with `AppId={{{#AppGuid}`, `DefaultDirName={autopf}\{#AppName}`, shortcuts named `{#AppName}`, `root.crt` → `{localappdata}\{#DataFolder}`, and the `[Code]` key `'...\Uninstall\{' + '{#AppGuid}' + '}_is1'`.
  - `check_version.py`: `CHANNEL_FILE = ROOT / "app" / "channel.py"`; reads `^CHANNEL\s*=\s*"(dev|stable)"` and `^#define\s+AppChannel\s+"(dev|stable)"`; fails on a mismatch; prints `Channel: dev`; `python check_version.py <version> <channel>` checks both.
  - `VERSION.txt` line: `11.0.0 dev - test build (built <date> <time>)`.
  - `publish-dist.bat`: if `dist-dev\VERSION.txt` has the `dev` token as its second word, print `ERROR: dist-dev holds a DEV build (11.0.0 dev). Only a stable build can go to the players.` and leave `dist-published` untouched.

- [ ] **Step 1: Write the failing tests**

```python
class VersionCheckTests(unittest.TestCase):
    def _run(self, app_channel, iss_channel, args=()):
        import check_version   # project root on sys.path
        root = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, root, True)
        (root / "qt_main.py").write_text('BUILD = "11.0.0"\n', encoding="utf-8")
        (root / "channel.py").write_text(f'CHANNEL = "{app_channel}"\n', encoding="utf-8")
        (root / "x.iss").write_text(f'#define AppVersion "11.0.0"\n#define AppChannel "{iss_channel}"\n', encoding="utf-8")
        with patch.object(check_version, "APP", root / "qt_main.py"), \
             patch.object(check_version, "CHANNEL_FILE", root / "channel.py"), \
             patch.object(check_version, "INSTALLER", root / "x.iss"), \
             patch.object(sys, "argv", ["check_version.py", *args]):
            return check_version.main()

    def test_matching_channel_passes(self):
        self.assertEqual(self._run("dev", "dev", ("11.0.0", "dev")), 0)

    def test_channel_mismatch_fails(self):
        self.assertEqual(self._run("dev", "stable"), 1)

    def test_wrong_expected_channel_fails(self):
        self.assertEqual(self._run("dev", "dev", ("11.0.0", "stable")), 1)

    def test_source_tree_is_dev(self):
        import check_version
        with patch.object(sys, "argv", ["check_version.py", "11.0.0", "dev"]):
            self.assertEqual(check_version.main(), 0)   # the real qt_main.py, channel.py and LSH-Installer.iss
```

(The test adds the project root to `sys.path` to import `check_version`.)

- [ ] **Step 2: Run them and see them fail** (`AttributeError: ... 'CHANNEL_FILE'`).

- [ ] **Step 3: Implement the five file changes listed under Interfaces.** Write the README-DEV and Checklist entries: what the dev build does now, and that the GM must point dev at a new database or make a TEST COPY, because it no longer sees the players' connection.

- [ ] **Step 4: Verify**

Run: `python -m unittest discover -s tests` → `OK`.
Run: `python check_version.py 11.0.0 dev` → prints `Channel: dev` and `Version check passed.`
Check nothing is running from dist-dev: `Get-Process LSH -ErrorAction SilentlyContinue | Select-Object Path` lists no `dist-dev\LSH.exe`. If one is running, tell the user instead of building elsewhere.
Run: `build.bat` (needs a keypress at the end: run it with `cmd /c "echo.| build.bat"`) → `BUILD SUCCESS`, and `dist-dev\VERSION.txt` starts with `11.0.0 dev`.
Manual: run `publish-dist.bat` (again `cmd /c "echo.| publish-dist.bat"`) → prints the DEV refusal, and `dist-published\VERSION.txt` still reads `10.21.0`.
Manual smoke: start `dist-dev\LSH.exe` → the login shows "DATABASE NOT CONFIGURED", the title ends in `(DEV)`, and `%LOCALAPPDATA%\LSHDataBank-dev\` exists while `%LOCALAPPDATA%\LSHDataBank\postgresql.json` is unchanged (compare its timestamp before/after).

- [ ] **Step 5: Checkpoint.** Report to the user, and ask whether to commit.

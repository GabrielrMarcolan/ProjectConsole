"""Qt-facing authentication bridge; database and password logic stay in Python."""
from __future__ import annotations

from PySide6.QtCore import QObject, Property, QRunnable, Signal, Slot, QThreadPool, QCoreApplication, QTimer

try:
    from . import channel, db_registry, discord_webhooks, host_repair, hosting, systems
    from .database import LSHDatabase, is_admin_role
    from .migrations import current_version
    from .test_copy import (copy_info, hold_window_lock, make_test_copy, open_test_copy, pending_upgrade,
                            redeem_ticket, release_window_lock)
    from .postgres_connection import (
        _connection_error_detail,
        connection_settings,
        install_root_certificate,
        remembered_login,
        save_connection_settings,
    )
except ImportError:  # direct script execution
    import channel
    import db_registry
    import discord_webhooks
    import host_repair
    import hosting
    import systems
    from database import LSHDatabase, is_admin_role
    from migrations import current_version
    from test_copy import (copy_info, hold_window_lock, make_test_copy, open_test_copy, pending_upgrade,
                           redeem_ticket, release_window_lock)
    from postgres_connection import (
        _connection_error_detail,
        connection_settings,
        install_root_certificate,
        remembered_login,
        save_connection_settings,
    )


USER_PRIORITY = 10    # QThreadPool priority of the user's own request (refreshes: 0)
FOREIGN_STATUS = ("THIS DATABASE BELONGS TO THE PUBLISHED LSH // the dev build can only copy it: CHOOSE DATABASE > "
                  "MAKE A COPY FOR TESTING")


def foreign_database(db):
    """11.0.0: True when this (dev) build must not initialize, sign in to or
    write to ``db``: it is a database the published build made, e.g. the
    players' live one. Reads only; a failed read raises (never "empty").
    The published build has nothing to guard and reads nothing here."""
    if not channel.is_dev():
        return False
    with db.connect() as con:
        version = current_version(con)
    info = db.instance_info() if version else None
    return not channel.may_open((info or {}).get("created_by_channel"), version)


def system_refusal(db):
    """11.0.0 Phase 2: why this build can't open ``db``'s game system (a
    system it doesn't know, or one not available yet), else None. Reads only."""
    with db.connect() as con:
        version = current_version(con)
    if version < 45:                          # (before lsh_instance: Motus Ultimatum)
        return None
    return systems.refusal(db.instance_info())


class _WorkerSignals(QObject):
    succeeded = Signal(int, object)
    failed = Signal(int, object)


class _Worker(QRunnable):
    def __init__(self, task_id, operation):
        super().__init__()
        self.task_id = task_id
        self.operation = operation
        self.signals = _WorkerSignals()

    @Slot()
    def run(self):
        try:
            self.signals.succeeded.emit(self.task_id, self.operation())
        except Exception as exc:
            self.signals.failed.emit(self.task_id, exc)


class AuthController(QObject):
    statusChanged = Signal()
    authenticated = Signal()
    sessionChanged = Signal()
    busyChanged = Signal()

    def __init__(self, test_ticket=None):
        super().__init__()
        self._status = "DATABASE CONNECTING // PLEASE WAIT"
        self._test_window = bool(test_ticket)   # 10.22.1: an extra window the GM opened on the TEST COPY
        self._db = None
        self._user = None
        self._bootstrap_required = False
        self._upgrade = None          # 10.22: (current, latest) while the main database waits for the GM
        self._foreign = False         # 11.0.0: a published database the dev build may only copy
        self._test_mode = False       # 10.22: running on the TEST COPY
        self._busy = False
        self._next_task_id = 0
        self._tasks = {}
        self._polls = {}              # 10.22: background refreshes, their own lane (see run_poll)
        self._workers = QThreadPool(self)
        # 10.24.1: the default is one thread per CPU core: on a 2-4 core PC a few
        # background refreshes on a slow link filled it and the user's click
        # waited in its queue. As many as the database pool's connections (6).
        self._workers.setMaxThreadCount(max(self._workers.maxThreadCount(), 6))
        if test_ticket:
            self._status = "🧪 OPENING A TEST WINDOW // PLEASE WAIT"
            self._run_task(lambda: self._open_ticket(test_ticket), self._ticket_opened, "TEST WINDOW ERROR")
        else:
            self._run_task(self._open_database, self._database_connected, "DATABASE ERROR")

    @Property(str, notify=statusChanged)
    def status(self):
        return self._status

    @Property(bool, notify=statusChanged)
    def bootstrapRequired(self):
        return self._bootstrap_required

    @Property(bool, notify=statusChanged)
    def foreignDatabase(self):
        return bool(self._foreign)

    def _refusal_text(self):
        """``_foreign`` is True (a published database, in dev) or the text of
        why this build can't open the database's game system."""
        return self._foreign if isinstance(self._foreign, str) else FOREIGN_STATUS

    @Property(bool, notify=statusChanged)
    def upgradePending(self):
        return self._upgrade is not None

    @Property(str, notify=statusChanged)
    def upgradeText(self):
        if not self._upgrade:
            return ""
        current, latest = self._upgrade
        return f"{current} → {latest}"

    @Property(bool, notify=statusChanged)
    def testMode(self):
        return self._test_mode

    @Property(bool, notify=statusChanged)
    def testWindow(self):
        """10.22.1: this LSH is an extra window opened from 🧪 TEST TOOLS."""
        return self._test_window

    @property
    def user(self):
        return self._user

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(bool, notify=sessionChanged)
    def sessionActive(self):
        return self._user is not None

    @Property(str, notify=sessionChanged)
    def role(self):
        return str(self._user.get("role", "")) if self._user else ""

    @Property(str, notify=sessionChanged)
    def rank(self):
        return str(self._user.get("rank", "")) if self._user else ""

    def _set_status(self, message):
        self._status = str(message)
        self.statusChanged.emit()

    def _set_busy(self, busy):
        busy = bool(busy)
        if self._busy != busy:
            self._busy = busy
            self.busyChanged.emit()
        if not busy and getattr(self, "_logout_pending", False):
            # After the finished request's own callback has run.
            QTimer.singleShot(0, self.logout)

    def _run_task(self, operation, on_success, failure_prefix):
        self._next_task_id += 1
        task_id = self._next_task_id
        self._tasks[task_id] = (on_success, failure_prefix, None)
        worker = _Worker(task_id, operation)
        worker.signals.succeeded.connect(self._task_succeeded)
        worker.signals.failed.connect(self._task_failed)
        self._set_busy(True)
        self._workers.start(worker, USER_PRIORITY)

    @Slot(int, object)
    def _task_succeeded(self, task_id, result):
        task = self._tasks.pop(task_id, None)
        if task is None:
            return
        on_success, _failure_prefix, _on_error = task
        self._set_busy(self._requests_running())
        on_success(result)

    @Slot(int, object)
    def _task_failed(self, task_id, error):
        task = self._tasks.pop(task_id, None)
        if task is None:
            return
        _on_success, failure_prefix, on_error = task
        if failure_prefix == "DATABASE ERROR":
            if self._db is not None:
                self._db.close()
            self._db, self._upgrade, self._foreign, self._bootstrap_required = None, None, False, False
            if self._test_mode:
                self._set_test_mode(False)
        detail = self._error_detail(error)
        self._set_status(f"{failure_prefix} // {detail}")
        self._set_busy(self._requests_running())
        if on_error:
            on_error(error)

    def _requests_running(self):
        return any(task[0] != "poll" for task in self._tasks.values())

    @staticmethod
    def _error_detail(error):
        if isinstance(error, (ValueError, PermissionError)):
            return str(error)
        # (11.0.9: by family: psycopg's ConnectionTimeout, a host that is off, is an OperationalError)
        if getattr(error, "sqlstate", None) or any(cls.__name__ in {
            "OperationalError", "InterfaceError", "PoolTimeout", "PoolClosed",
        } for cls in type(error).__mro__):
            kind = getattr(error, "lsh_kind", None)   # (11.0.10: ADVANCED's, not the open game's)
            if kind is None:
                try:                               # 11.0.9: a joined / hosted game gets its own advice
                    kind = (db_registry.get_entry(db_registry.current_id()) or {}).get("kind") or ""
                except Exception:
                    kind = ""
            return _connection_error_detail(
                error,
                getattr(error, "sslrootcert", ""),
                kind,
            )
        return f"{type(error).__name__}: {error}"

    def run_background(self, operation, on_success, on_error=None):
        if self._busy:
            return False
        self._next_task_id += 1
        task_id = self._next_task_id
        self._tasks[task_id] = (on_success, "REQUEST FAILED", on_error)
        worker = _Worker(task_id, operation)
        worker.signals.succeeded.connect(self._task_succeeded)
        worker.signals.failed.connect(self._task_failed)
        self._set_busy(True)
        self._workers.start(worker, USER_PRIORITY)     # (ahead of any refresh still waiting for a thread)
        return True

    def run_poll(self, key, operation, on_success, on_error=None, anonymous=False):
        """10.22: a background refresh (the battle, the chat, the activity
        badges) runs beside the user's request instead of waiting for the one
        request slot. They used to be skipped whenever anything else ran: a
        player in the messenger never got the battle's new round (the chat
        poll always started first), and a long battle load starved the chat.
        One refresh per ``key`` at a time; it never sets ``busy``.
        11.0.0: ``anonymous`` lookups (the login screen's network scan) need
        no session."""
        if key in self._polls or (not anonymous and (self._db is None or self._user is None)):
            return False
        self._next_task_id += 1
        task_id = self._next_task_id
        self._polls[key] = task_id
        self._tasks[task_id] = ("poll", key, on_success, on_error, anonymous)
        worker = _Worker(task_id, operation)
        worker.signals.succeeded.connect(self._poll_succeeded)
        worker.signals.failed.connect(self._poll_failed)
        self._workers.start(worker)
        return True

    @Slot(int, object)
    def _poll_succeeded(self, task_id, result):
        task = self._tasks.pop(task_id, None)
        if task is None:
            return
        _kind, key, on_success, _on_error, anonymous = task
        self._polls.pop(key, None)
        if anonymous or self._user is not None:
            on_success(result)

    @Slot(int, object)
    def _poll_failed(self, task_id, error):
        task = self._tasks.pop(task_id, None)
        if task is None:
            return
        _kind, key, _on_success, on_error, anonymous = task
        self._polls.pop(key, None)
        if on_error and (anonymous or self._user is not None):
            on_error(error)

    def _reconnect(self):
        self._run_task(self._open_database, self._database_connected, "DATABASE ERROR")

    @Slot(str, str, str, str, str, str)
    def configureDatabase(self, host, port, database, username, password, sslmode):
        if self._busy:
            return

        def configure():
            from urllib.parse import quote

            host_value = str(host).strip()
            username_value = str(username).strip()
            database_value = str(database).strip()
            try:
                port_number = int(str(port).strip())
            except ValueError:
                raise ValueError("Port must be a number (5432).") from None
            if not host_value or not username_value or not database_value or not password:
                raise ValueError("Host, database, username, and password are required.")
            if not 1 <= port_number <= 65535:
                raise ValueError("Port must be between 1 and 65535.")
            if sslmode not in {"require", "verify-ca", "verify-full"}:
                raise ValueError("Select a supported TLS mode.")
            # 11.0.8: a saved game (joined, hosted) keeps its own certificate
            known = db_registry.matching_entry(host_value, port_number, database_value, username_value)
            sslrootcert = (known or {}).get("cert_file") or install_root_certificate()
            dsn = (
                f"postgresql://{quote(username_value, safe='')}:{quote(password, safe='')}"
                f"@{host_value}:{port_number}/{quote(database_value, safe='')}"
            )
            db = LSHDatabase(
                dsn=dsn, sslmode=sslmode, sslrootcert=sslrootcert, initialize=False
            )
            try:
                foreign = foreign_database(db)       # 11.0.0: checked before anything could write
                # 10.22: never update the shared database from here either (the GM signs in to do it).
                upgrade = None if foreign else pending_upgrade(db)
                if not upgrade and not foreign:
                    db.initialize()
                bootstrap_required = not upgrade and not foreign and db.user_count() == 0
                save_connection_settings(
                    host_value, port_number, database_value, username_value,
                    password, sslmode, sslrootcert
                )
                # 11.0.0: listed in the database picker too.
                db_registry.remember_manual(host_value, port_number, database_value, username_value,
                                            password, sslmode)
                return db, bootstrap_required, upgrade, foreign
            except Exception as exc:
                db.close()
                # 11.0.10: the advice is for what was typed (it was the open game's: "ask the GM for a
                # new invite code" for a typo in the players' database)
                try:
                    exc.lsh_kind = (known or {}).get("kind") or "manual"
                except AttributeError:
                    pass
                raise

        def connected(result):
            old_db = self._db
            if self._test_mode:                  # (new settings: the main database again)
                self._set_test_mode(False)
            self._database_connected(result)
            if old_db and old_db is not self._db:
                old_db.close()

        self._set_status("TESTING DATABASE CONNECTION // PLEASE WAIT")
        self._run_task(configure, connected, "DATABASE SETUP ERROR")

    @Slot(str)
    def selectDatabase(self, entry_id):
        """11.0.0: connect to a database from the picker's SAVED list."""
        if self._busy or self._user is not None:
            return

        def select():
            db_registry.select_entry(entry_id)
            return self._open_database()

        def connected(result):
            old_db = self._db
            if self._test_mode:
                self._set_test_mode(False)
            self._database_connected(result)
            if old_db and old_db is not self._db:
                old_db.close()

        self._set_status("CONNECTING TO THE CHOSEN DATABASE // PLEASE WAIT")
        self._run_task(select, connected, "DATABASE ERROR")

    @Slot(str)
    def forgetDatabase(self, entry_id):
        was_current = db_registry.current_id() == entry_id
        db_registry.remove_entry(entry_id)
        if was_current and self._user is None and not self._busy:
            if self._db is not None:
                self._db.close()
            self._db, self._bootstrap_required, self._upgrade, self._foreign = None, False, None, False
            self._set_status("DATABASE NOT CONFIGURED // CHOOSE or CREATE a database")

    def databaseGone(self):
        """11.0.4: the open game was deleted: go to the standard database."""
        if self._busy or self._user is not None:
            return
        if self._db is not None:
            self._db.close()
        self._db, self._bootstrap_required, self._upgrade, self._foreign = None, False, None, False
        self._set_status("DATABASE NOT CONFIGURED // CHOOSE or CREATE a database")
        following = db_registry.default_id()
        if following is not None:
            self.selectDatabase(following)

    @staticmethod
    def _open_database():
        current = db_registry.current_id()
        if current is not None:
            db_registry.follow_host(current)   # 11.0.8: a joined game reached at another address of its invite
        dsn, sslmode, sslrootcert = connection_settings()
        if not dsn:
            return None, False, None, False
        entry = db_registry.get_entry(db_registry.current_id()) or {}
        if entry.get("kind") == "hosted":
            hosting.ensure_game(entry.get("database"))
        host_repair.repair(dsn)          # 11.0.2: this PC hosts it and PostgreSQL missed the VPN's address
        # 10.22: a new version no longer updates the shared database by
        # itself: players on the old version would be locked out. Only the
        # GM does it (signing in), or tests it first on a TEST COPY.
        db = LSHDatabase(dsn=dsn, sslmode=sslmode, sslrootcert=sslrootcert, initialize=False)
        try:
            # 11.0.0: before anything else (initialize() also purges the trash, a write).
            if foreign_database(db):
                return db, False, None, True
            refused = system_refusal(db)
            if refused:
                return db, False, None, refused
            upgrade = pending_upgrade(db)
            if upgrade:
                return db, False, upgrade, False
            db.initialize()
            return db, db.user_count() == 0, None, False
        except Exception:
            db.close()
            raise

    def _database_connected(self, result):
        self._db, self._bootstrap_required, self._upgrade, self._foreign = result
        if self._db is not None and self._foreign:
            self._set_status(self._refusal_text())
            return
        if self._db is not None and self._upgrade:
            current, latest = self._upgrade
            self._set_status(
                f"DATABASE UPDATE NEEDED ({current} → {latest}) // the GM signs in to update it (then everyone "
                "installs this version)" + (", or makes a copy to try it first: CHOOSE DATABASE"
                                            if channel.is_dev() else ""))
            return
        if self._db is None:
            self._set_status("DATABASE NOT CONFIGURED // CHOOSE or CREATE a database")
        else:
            self._set_status(
                "INITIAL ADMINISTRATOR REQUIRED"
                if self._bootstrap_required
                else "DATABASE ONLINE // AUTHENTICATION READY"
            )
            if not self._bootstrap_required:
                try:
                    saved = remembered_login()
                except ValueError as exc:
                    self._set_status(
                        f"DATABASE ONLINE // REMEMBERED LOGIN UNAVAILABLE: {exc}"
                    )
                    return
                if saved:
                    self.login(*saved)

    @Slot(str, str)
    def login(self, username, password):
        if self._busy:
            return
        if self._db is None:
            self._set_status("DATABASE UNAVAILABLE // " + self._status)
            return
        if self._foreign:
            self._set_status(self._refusal_text())
            return

        db = self._db
        upgrade = self._upgrade

        def authenticate():
            user = db.authenticate(username, password)
            if user and upgrade:
                if not is_admin_role(user.get("role")):
                    raise PermissionError("Only the GM can update the shared database. Ask the GM to update it "
                                          "(or keep the previous LSH version until then).")
                db.initialize()                  # the GM chose to update the main database
            audit_error = ""
            if user:
                try:
                    db.audit_event(user["id"], "LOGIN", "user", user["id"], "successful Qt login")
                except Exception as exc:
                    audit_error = type(exc).__name__
            return user, audit_error

        def authenticated(result):
            user, audit_error = result
            if not user:
                self._set_status("ACCESS DENIED // Invalid username or password")
                return
            if upgrade:
                self._upgrade = None             # (updated)
            self._user = user
            status = "ACCESS GRANTED // SESSION ACTIVE"
            if audit_error:
                status += f" // LOGIN AUDIT FAILED ({audit_error})"
            self._set_status(status)
            self.sessionChanged.emit()
            self.authenticated.emit()

        self._set_status("AUTHENTICATING // PLEASE WAIT")
        self._run_task(authenticate, authenticated, "AUTHENTICATION ERROR")

    # ------------------------------------------------------------ 10.22 TEST COPY
    @staticmethod
    def testCopyInfo():
        return copy_info()

    def _set_test_mode(self, on):
        """Enter / leave the TEST COPY: Discord posts off, and a lock file
        that tells a fresh copy this window is still using the old one."""
        self._test_mode = bool(on)
        discord_webhooks.suspend("TEST COPY" if on else "")
        try:
            (hold_window_lock if on else release_window_lock)()
        except Exception:                         # (no lock: only the fresh-copy check is weaker)
            pass

    @Slot(bool)
    @Slot(bool, str, str)
    @Slot(bool, str, str, str)
    def openTestCopy(self, refresh=True, username="", password="", entry_id=""):
        """Open the TEST COPY. ``refresh`` (or no copy yet) makes a fresh one
        from the main database first: only the GM may, so it needs the GM's
        login (checked on the main database). With a login, it also signs in
        on the copy (same accounts and passwords as the main database)."""
        if self._busy or self._user is not None:
            return
        main = self._db if self._db is not None and not self._test_mode else None
        entry_id = str(entry_id or "")         # 11.0.4: the picker's database to copy (else the open one)
        fresh = bool(refresh) or copy_info() is None
        username = str(username or "").strip()
        password = str(password or "")
        if fresh and not (username and password):
            self._set_status("🧪 A NEW TEST COPY NEEDS THE GM'S LOGIN // type it above, then press the button")
            return

        def build():
            if fresh:
                source, owned = main, False
                entry = db_registry.get_entry(entry_id or db_registry.current_id()) or {}
                published = entry_id[len("published:"):] if entry_id.startswith("published:") else ""
                if published:                    # (11.0.5, dev: the published LSH's, read-only)
                    entry = db_registry.published_entry(published) or {}
                    source, owned = db_registry.published_database(published), True
                elif entry_id:
                    source, owned = db_registry.entry_database(entry_id), True
                elif source is None:
                    dsn, sslmode, sslrootcert = connection_settings()
                    if not dsn:
                        raise ValueError("Set the DATABASE CONNECTION SETTINGS first: the copy is made from "
                                         "the main database.")
                    source = LSHDatabase(dsn=dsn, sslmode=sslmode, sslrootcert=sslrootcert, initialize=False)
                    owned = True
                try:
                    gm = source.authenticate(username, password)
                    if not gm:
                        raise PermissionError("Invalid username or password (the main database's).")
                    if not is_admin_role(gm.get("role")):
                        raise PermissionError("Only the GM makes a test copy.")
                    make_test_copy(source, name=str(entry.get("name") or ""))
                finally:
                    if owned:
                        source.close()
            copy = open_test_copy()
            user = copy.authenticate(username, password) if username and password else None
            if user:
                try:
                    copy.audit_event(user["id"], "LOGIN", "user", user["id"], "TEST COPY login")
                except Exception:
                    pass
            return copy, copy.user_count() == 0, copy_info(), user, bool(username and password)

        def opened(result):
            copy, bootstrap, info, user, tried = result
            old = self._db
            if old is not None and old is not copy:
                old.close()
            self._db, self._bootstrap_required, self._upgrade, self._foreign = copy, bootstrap, None, False
            self._set_test_mode(True)
            made = str((info or {}).get("made_at") or "")[:16].replace("T", " ")
            if user:
                self._user = user
                self._set_status(f"🧪 TEST COPY // copied {made} UTC // ACCESS GRANTED")
                self.sessionChanged.emit()
                self.authenticated.emit()
                return
            self._set_status(
                f"🧪 TEST COPY OPEN // copied {made} UTC // "
                + ("ACCESS DENIED: invalid username or password" if tried else
                   "sign in with any account (same passwords as the main database)"))

        self._set_status("🧪 MAKING A FRESH TEST COPY // reading the main database (read-only), please wait"
                         if fresh else "🧪 OPENING THE TEST COPY // please wait")
        self._run_task(build, opened, "TEST COPY ERROR")

    @staticmethod
    def _open_ticket(ticket):
        copy = open_test_copy()
        user = redeem_ticket(copy, ticket)
        if user:
            try:
                copy.audit_event(user["id"], "LOGIN", "user", user["id"], "TEST COPY window")
            except Exception:
                pass
        return copy, user, copy_info()

    def _ticket_opened(self, result):
        copy, user, info = result
        self._db, self._bootstrap_required, self._upgrade, self._foreign = copy, False, None, False
        self._set_test_mode(True)
        if not user:
            self._set_status("🧪 TEST COPY OPEN // this window's ticket expired: sign in with an account of the copy")
            self.statusChanged.emit()
            return
        self._user = user
        self._set_status(f"🧪 TEST WINDOW // {user.get('display_name') or user.get('username')} // ACCESS GRANTED")
        self.sessionChanged.emit()
        self.authenticated.emit()

    @Slot(str, str, str, str)
    def createInitialAdmin(self, username, display_name, password, confirmation):
        if self._busy:
            return
        if self._db is None:
            self._set_status("DATABASE UNAVAILABLE // " + self._status)
            return
        if self._foreign:
            self._set_status(self._refusal_text())
            return
        if not username.strip() or not display_name.strip():
            self._set_status("USERNAME AND DISPLAY NAME ARE REQUIRED")
            return
        if len(password) < 10 or password != confirmation:
            self._set_status("PASSWORDS MUST MATCH AND CONTAIN AT LEAST 10 CHARACTERS")
            return

        db = self._db

        def create_admin():
            if db.user_count() != 0:
                return False, None, ""
            db.create_user(
                username, display_name, password,
                rank="CAPITÃO", division=None, clearance=5,
                role="ADMIN", credit_grade="SUPERINTENDENTE",
            )
            user = db.authenticate(username, password)
            audit_error = ""
            if user:
                try:
                    db.audit_event(user["id"], "LOGIN", "user", user["id"], "successful Qt login")
                except Exception as exc:
                    audit_error = type(exc).__name__
            return True, user, audit_error

        def admin_created(result):
            created, user, audit_error = result
            if not created:
                self._bootstrap_required = False
                self.statusChanged.emit()
                self._set_status("INITIAL SETUP CLOSED // Accounts already exist")
                return
            self._bootstrap_required = False
            self.statusChanged.emit()
            if user:
                self._user = user
                status = "ACCESS GRANTED // SESSION ACTIVE"
                if audit_error:
                    status += f" // LOGIN AUDIT FAILED ({audit_error})"
                self._set_status(status)
                self.sessionChanged.emit()
                self.authenticated.emit()
            else:
                self._set_status("ADMINISTRATOR CREATED // SIGN IN REQUIRED")

        self._set_status("CREATING INITIAL ADMINISTRATOR // PLEASE WAIT")
        self._run_task(create_admin, admin_created, "ADMIN SETUP ERROR")

    @Slot()
    def logout(self):
        if self._busy:
            # A request (often just a background poll) is running: log out as
            # soon as it ends. LOGOUT used to be silently ignored then, and so
            # was the automatic logout of an account disabled meanwhile.
            if self._user is not None:
                self._logout_pending = True
                self._set_status("CLOSING SESSION // FINISHING THE CURRENT REQUEST")
            return
        self._logout_pending = False
        db = self._db
        user = self._user
        self._user = None
        self.sessionChanged.emit()
        if db and user:
            self._set_status("CLOSING SESSION // PLEASE WAIT")

            def audit_logout():
                db.audit_event(user["id"], "LOGOUT", "user", user["id"], "Qt logout")

            self._run_task(
                audit_logout,
                lambda _result: self._set_status("SESSION CLOSED // SIGN IN REQUIRED"),
                "LOGOUT AUDIT ERROR",
            )
        else:
            self._set_status("SESSION CLOSED // SIGN IN REQUIRED")

    def close(self):
        try:
            release_window_lock()
        except Exception:
            pass
        if self._workers.waitForDone(7000):
            QCoreApplication.processEvents()
            if self._db:
                self._db.close()
                self._db = None

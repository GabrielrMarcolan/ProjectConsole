"""Qt-facing authentication bridge; database and password logic stay in Python."""
from __future__ import annotations

from PySide6.QtCore import QObject, Property, QRunnable, Signal, Slot, QThreadPool, QCoreApplication, QTimer

try:
    from .database import LSHDatabase
    from .postgres_connection import (
        _connection_error_detail,
        connection_settings,
        install_root_certificate,
        remembered_login,
        save_connection_settings,
    )
except ImportError:  # direct script execution
    from database import LSHDatabase
    from postgres_connection import (
        _connection_error_detail,
        connection_settings,
        install_root_certificate,
        remembered_login,
        save_connection_settings,
    )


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

    def __init__(self):
        super().__init__()
        self._status = "DATABASE CONNECTING // PLEASE WAIT"
        self._db = None
        self._user = None
        self._bootstrap_required = False
        self._busy = False
        self._next_task_id = 0
        self._tasks = {}
        self._workers = QThreadPool(self)
        self._run_task(self._open_database, self._database_connected, "DATABASE ERROR")

    @Property(str, notify=statusChanged)
    def status(self):
        return self._status

    @Property(bool, notify=statusChanged)
    def databaseReady(self):
        return self._db is not None

    @Property(bool, notify=statusChanged)
    def bootstrapRequired(self):
        return self._bootstrap_required

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(bool, notify=sessionChanged)
    def sessionActive(self):
        return self._user is not None

    @Property(str, notify=sessionChanged)
    def displayName(self):
        return str(self._user.get("display_name", "")) if self._user else ""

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
        self._workers.start(worker)

    @Slot(int, object)
    def _task_succeeded(self, task_id, result):
        task = self._tasks.pop(task_id, None)
        if task is None:
            return
        on_success, _failure_prefix, _on_error = task
        self._set_busy(bool(self._tasks))
        on_success(result)

    @Slot(int, object)
    def _task_failed(self, task_id, error):
        task = self._tasks.pop(task_id, None)
        if task is None:
            return
        _on_success, failure_prefix, on_error = task
        if failure_prefix == "DATABASE ERROR":
            self._db = None
        detail = self._error_detail(error)
        self._set_status(f"{failure_prefix} // {detail}")
        self._set_busy(bool(self._tasks))
        if on_error:
            on_error(error)

    @staticmethod
    def _error_detail(error):
        if isinstance(error, (ValueError, PermissionError)):
            return str(error)
        if getattr(error, "sqlstate", None) or type(error).__name__ in {
            "OperationalError", "InterfaceError", "PoolTimeout", "PoolClosed",
        }:
            return _connection_error_detail(
                error,
                getattr(error, "sslrootcert", ""),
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
        self._workers.start(worker)
        return True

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
            port_number = int(port)
            if not host_value or not username_value or not database_value or not password:
                raise ValueError("Host, database, username, and password are required.")
            if not 1 <= port_number <= 65535:
                raise ValueError("Port must be between 1 and 65535.")
            if sslmode not in {"require", "verify-ca", "verify-full"}:
                raise ValueError("Select a supported TLS mode.")
            sslrootcert = install_root_certificate()
            dsn = (
                f"postgresql://{quote(username_value, safe='')}:{quote(password, safe='')}"
                f"@{host_value}:{port_number}/{quote(database_value, safe='')}"
            )
            db = LSHDatabase(
                dsn=dsn, sslmode=sslmode, sslrootcert=sslrootcert, initialize=True
            )
            try:
                bootstrap_required = db.user_count() == 0
                save_connection_settings(
                    host_value, port_number, database_value, username_value,
                    password, sslmode, sslrootcert
                )
                return db, bootstrap_required
            except Exception:
                db.close()
                raise

        def connected(result):
            old_db = self._db
            self._database_connected(result)
            if old_db and old_db is not self._db:
                old_db.close()

        self._set_status("TESTING DATABASE CONNECTION // PLEASE WAIT")
        self._run_task(configure, connected, "DATABASE SETUP ERROR")

    @staticmethod
    def _open_database():
        dsn, sslmode, sslrootcert = connection_settings()
        if not dsn:
            return None, False
        db = LSHDatabase(dsn=dsn, sslmode=sslmode, sslrootcert=sslrootcert, initialize=True)
        try:
            return db, db.user_count() == 0
        except Exception:
            db.close()
            raise

    def _database_connected(self, result):
        self._db, self._bootstrap_required = result
        if self._db is None:
            self._set_status("DATABASE NOT CONFIGURED // Open DATABASE CONNECTION SETTINGS")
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

        db = self._db

        def authenticate():
            user = db.authenticate(username, password)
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
            self._user = user
            status = "ACCESS GRANTED // SESSION ACTIVE"
            if audit_error:
                status += f" // LOGIN AUDIT FAILED ({audit_error})"
            self._set_status(status)
            self.sessionChanged.emit()
            self.authenticated.emit()

        self._set_status("AUTHENTICATING // PLEASE WAIT")
        self._run_task(authenticate, authenticated, "AUTHENTICATION ERROR")

    @Slot(str, str, str, str)
    def createInitialAdmin(self, username, display_name, password, confirmation):
        if self._busy:
            return
        if self._db is None:
            self._set_status("DATABASE UNAVAILABLE // " + self._status)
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
        if self._workers.waitForDone(7000):
            QCoreApplication.processEvents()
            if self._db:
                self._db.close()
                self._db = None

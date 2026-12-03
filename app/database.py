"""PostgreSQL application storage, with SQLite retained for isolated unit tests."""
from __future__ import annotations

import hashlib
import json
import hmac
import re
import secrets
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone

if __package__:
    from . import channel
    from .migrations import apply_migrations, current_version
else:
    import channel
    from migrations import apply_migrations, current_version

DIVISIONS = ("CONQUISTA", "PESQUISA", "RECONHECIMENTO")
RANKS = (
    "RECRUTA", "AGENTE", "AGENTE ESPECIAL",
    "AGENTE CHEFE", "ESPECIALISTA", "SUPERINTENDENTE",
)
# A user's organizational position is separate from their credit/eligibility grade.
USER_RANKS = ("AGENTE", "AGENTE ESPECIAL", "COMANDANTE", "ESPECIALISTA", "TENENTE", "CAPITÃO")
CREDIT_GRADES = RANKS
CLEARANCES = {
    1: "STANDARD",
    2: "RESTRICTED",
    3: "CONFIDENTIAL",
    4: "CLASSIFIED",
    5: "TOP SECRET",
}
DOC_TYPES = ("GENERAL", "PERSONNEL", "EXPERIMENT", "MISSION", "REPORT")
ADMIN_ROLES = ("ADMIN", "MOON")
sqlite3 = None


def _load_sqlite():
    global sqlite3
    if sqlite3 is None:
        from importlib import import_module

        sqlite3 = import_module("sqlite3")
    return sqlite3


def is_admin_role(role):
    return str(role).upper() in ADMIN_ROLES

def _template_fields(text):
    """A template's stored fields_json: only well-formed fields (a dict with
    a key). Unreadable text reads as no fields instead of breaking the
    TEMPLATES list and every document form for everyone."""
    try:
        fields = json.loads(text) if isinstance(text, str) else text
    except ValueError:
        return []
    if not isinstance(fields, list):
        return []
    return [field for field in fields
            if isinstance(field, dict) and isinstance(field.get("key"), str) and field["key"].strip()]


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _local_zone():
    """This PC's UTC offset right now. (``naive.astimezone()`` asks Windows,
    which refuses dates before 1970: a lore document dated 1950 couldn't be
    saved -- "[Errno 22] Invalid argument".)"""
    return datetime.now().astimezone().tzinfo


def normalize_document_timestamp(value):
    """Validate a UI timestamp and store it in the database's ISO format."""
    value = str(value or "").strip()
    if not value:
        raise ValueError("Document timestamp is required.")
    for fmt in ("%d/%m/%Y %I:%M %p", "%d/%m/%Y %H:%M"):
        try:
            parsed = datetime.strptime(value, fmt).replace(tzinfo=_local_zone())
            return parsed.isoformat(timespec="seconds")
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Timestamp must use DD/MM/YYYY HH:MM AM/PM format.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_local_zone())
    return parsed.isoformat(timespec="seconds")


def _check_grade_limit(credit_grade, own_grade):
    """Clearance-4 managers give credit grades only up to their own, like
    clearance: they could raise their own grade (which unlocks the whole
    Arsenal) or make higher-grade accounts."""
    grades = list(CREDIT_GRADES)
    own = str(own_grade or grades[0]).upper()
    own_index = grades.index(own) if own in grades else 0
    if credit_grade in grades and grades.index(credit_grade) > own_index:
        raise PermissionError(f"You may give credit grades only up to your own ({grades[own_index]}).")


def hash_password(password: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    if len(password) < 10:
        raise ValueError("Password must contain at least 10 characters.")
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310_000)
    return salt, digest

def verify_password(password: str, salt: bytes, expected: bytes) -> bool:
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310_000)
    return hmac.compare_digest(actual, expected)

def _like_text(text):
    """``text`` for LIKE ... ESCAPE '!': its % and _ match themselves."""
    return str(text).replace("!", "!!").replace("%", "!%").replace("_", "!_")


class _DatabaseRow(dict):
    def __init__(self, columns, values):
        super().__init__(zip(columns, values))
        self._values = values

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


def _postgres_sql(sql):
    ignore_conflicts = bool(re.match(r"\s*INSERT\s+OR\s+IGNORE\s+INTO\b", sql, flags=re.IGNORECASE))
    if re.search(r"\bWHERE\b", sql, flags=re.IGNORECASE):
        prefix, where_clause = re.split(
            r"\bWHERE\b", sql, maxsplit=1, flags=re.IGNORECASE
        )
        where_clause = re.sub(
            r"\b(username|name|template_name)\s*=\s*\?\s+COLLATE\s+NOCASE",
            lambda match: f"LOWER({match.group(1)})=LOWER(?)",
            where_clause,
            flags=re.IGNORECASE,
        )
        where_clause = re.sub(
            r"\b(username|name|template_name)\s*=\s*\?",
            lambda match: f"LOWER({match.group(1)})=LOWER(?)",
            where_clause,
            flags=re.IGNORECASE,
        )
        sql = f"{prefix}WHERE{where_clause}"
    sql = re.sub(r"\s+COLLATE\s+NOCASE\b", "", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", sql, flags=re.IGNORECASE)
    if ignore_conflicts:
        sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    sql = re.sub(r"\bLIKE\b", "ILIKE", sql, flags=re.IGNORECASE)
    sql = re.sub(
        r"julianday\((\w+)\)\s*<\s*julianday\('now',\s*'-(\d+)\s+days'\)",
        r"\1::timestamptz < (NOW() - INTERVAL '\2 days')",
        sql,
        flags=re.IGNORECASE,
    )
    sql = re.sub(r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b", "SERIAL PRIMARY KEY", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\bBLOB\b", "BYTEA", sql, flags=re.IGNORECASE)
    return sql.replace("?", "%s")


class _PostgreSQLCursor:
    def __init__(self, cursor):
        self._cursor = cursor

    def _row(self, row):
        if row is None:
            return None
        return _DatabaseRow([column.name for column in self._cursor.description], row)

    def fetchone(self):
        return self._row(self._cursor.fetchone())

    def fetchall(self):
        return [self._row(row) for row in self._cursor.fetchall()]

    def __iter__(self):
        while True:
            row = self.fetchone()
            if row is None:
                return
            yield row


def _dead(connection):
    return bool(getattr(connection, "closed", False) or getattr(connection, "broken", False))


class _PostgreSQLConnection:
    def __init__(self, connection, replace=None):
        self._connection = connection
        # 11.0.10: a pooled connection the server closed meanwhile (the GM's host restarted, the PC
        # slept) failed the next request; ``replace(dead)`` gives a fresh one for the FIRST statement
        # (nothing ran on the dead one, nothing was committed: safe to run it again)
        self._replace = replace
        self._started = False

    def _run(self, translated, parameters):
        if parameters:
            return self._connection.execute(translated, parameters)
        return self._connection.execute(translated)

    def execute(self, sql, parameters=()):
        translated = _postgres_sql(sql)
        first, self._started = not self._started, True
        tries = 0
        while True:
            try:
                return _PostgreSQLCursor(self._run(translated, parameters))
            except Exception:
                tries += 1               # (every pooled connection may be dead: one more each time, up to 7)
                if not first or self._replace is None or tries > 7 or not _dead(self._connection):
                    raise
                dead, self._connection = self._connection, None
                self._connection = self._replace(dead)

    def executescript(self, script):
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)

    def rollback(self):
        self._connection.rollback()

    def commit(self):
        self._connection.commit()


class LSHDatabase:
    def __init__(
        self, db_path: Path | None = None, *, dsn=None, sslmode="verify-full",
        sslrootcert="", initialize=True, connection_state_callback=None,
    ):
        self.is_postgres = bool(dsn)
        self.dsn = dsn
        self.sslmode = sslmode
        if sslrootcert:
            try:
                from .postgres_connection import libpq_file_path
            except ImportError:
                from postgres_connection import libpq_file_path
            sslrootcert = libpq_file_path(sslrootcert)
        self.sslrootcert = sslrootcert
        self.connection_state_callback = connection_state_callback
        self._pg_pool = None
        self._pg_pool_unavailable = False
        self.db_path = Path(db_path) if db_path is not None else None
        if not self.is_postgres:
            _load_sqlite()
            if self.db_path is None:
                raise ValueError("A PostgreSQL connection is required.")
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialized = False
        if initialize:
            self.initialize()

    def initialize(self):
        if self.initialized:
            return
        self._initialize()
        self.purge_expired_deleted_documents()
        self.initialized = True

    def _postgres_pool(self):
        if self._pg_pool is None:
            try:
                from psycopg_pool import ConnectionPool
            except ImportError:
                # Some frozen/older builds may omit psycopg_pool. Keep database
                # access functional in that case; the direct-connection path is
                # slower, but avoids turning a packaging issue into a login outage.
                self._pg_pool_unavailable = True
                return None
            options = {
                "connect_timeout": 5,
                "sslmode": self.sslmode,
                "application_name": "LSH Data Bank",
            }
            if self.sslrootcert:
                options["sslrootcert"] = self.sslrootcert
            # Reuse TLS sessions across the many short database reads performed
            # while opening UI windows. This matters for clients far from Brazil.
            self._pg_pool = ConnectionPool(
                conninfo=self.dsn, kwargs=options, min_size=1, max_size=6,
                timeout=10, open=True,
            )
            # Closed on exit too: a pool left to Python's shutdown printed
            # "cannot join thread at interpreter shutdown" (its workers were
            # still running). A weak reference: an old database can still go.
            import atexit
            import weakref

            owner = weakref.ref(self)
            atexit.register(lambda: owner() is not None and owner().close())
        return self._pg_pool

    def _why_no_connection(self, timeout_error):
        """11.0.9: the pool only says it waited ("couldn't get a connection
        after 10 sec") for every failure: a wrong password, a changed
        certificate, a PC that is off. One direct try raises the reason
        (else the pool was only busy: its own error stands)."""
        import psycopg
        options = {"connect_timeout": 5, "sslmode": self.sslmode, "application_name": "LSH Data Bank"}
        if self.sslrootcert:
            options["sslrootcert"] = self.sslrootcert
        try:
            psycopg.connect(self.dsn, **options).close()
        except psycopg.Error as reason:
            raise reason from timeout_error

    def _pooled(self, pool):
        try:
            return pool.getconn()
        except Exception as exc:
            if type(exc).__name__ == "PoolTimeout":
                self._why_no_connection(exc)
            raise

    @contextmanager
    def connect(self):
        """Yield a transaction-scoped connection, reusing PostgreSQL TLS sessions."""
        if self.is_postgres:
            pool = self._postgres_pool()
            raw_connection = None
            direct_connection = pool is None
            try:
                if direct_connection:
                    import psycopg
                    options = {
                        "connect_timeout": 5,
                        "sslmode": self.sslmode,
                        "application_name": "LSH Data Bank",
                    }
                    if self.sslrootcert:
                        options["sslrootcert"] = self.sslrootcert
                    raw_connection = psycopg.connect(self.dsn, **options)
                else:
                    raw_connection = self._pooled(pool)
            except Exception:
                if self.connection_state_callback:
                    self.connection_state_callback(False)
                raise

            def replace(dead):
                pool.putconn(dead)                       # (the pool throws a broken one away)
                return self._pooled(pool)
            con = _PostgreSQLConnection(raw_connection, None if direct_connection else replace)
            try:
                if self.connection_state_callback:
                    self.connection_state_callback(True)
                yield con
            except BaseException as exc:
                try:
                    con.rollback()
                except Exception:
                    pass
                # sqlstate is None for errors the client raises itself (a
                # dropped connection): '.startswith' on it replaced the real
                # error with an AttributeError and skipped the callback.
                if (self.connection_state_callback and (
                    str(getattr(exc, "sqlstate", "") or "").startswith("08")
                    or type(exc).__name__ in {"OperationalError", "InterfaceError"}
                )):
                    self.connection_state_callback(False)
                raise
            else:
                con.commit()
            finally:
                if direct_connection:
                    try:
                        raw_connection.close()
                    except Exception:
                        pass
                elif con._connection is not None:       # (None: its replacement couldn't be made)
                    # Returning a connection to the pool keeps the socket/TLS session
                    # alive; closing it here would reintroduce a round trip per query.
                    pool.putconn(con._connection)
        else:
            con = sqlite3.connect(self.db_path, timeout=15)
            try:
                con.row_factory = sqlite3.Row
                con.execute("PRAGMA foreign_keys = ON")
                yield con
            except BaseException:
                con.rollback()
                raise
            else:
                con.commit()
            finally:
                con.close()

    def close(self):
        """Release pooled PostgreSQL connections when the application exits."""
        pool, self._pg_pool = self._pg_pool, None
        if pool is not None:
            try:
                pool.close()
            except Exception:       # (already closed / a broken connection: nothing to release)
                pass

    def _initialize(self):
        # 11.0.0: a database the dev build creates is stamped "dev" (the
        # default stamp is "stable", so the published build reads nothing).
        created_here = False
        if channel.is_dev():
            with self.connect() as con:
                created_here = current_version(con) == 0
        with self.connect() as con:
            apply_migrations(con, self.is_postgres)
            if created_here:             # this build made the database: it is this channel's
                con.execute("UPDATE lsh_instance SET created_by_channel=?", (channel.CHANNEL,))

    def set_instance_name(self, name, system=None):
        """11.0.0: the display name (and system) in ``lsh_instance``."""
        with self.connect() as con:
            con.execute("UPDATE lsh_instance SET name=?", (str(name or "").strip(),))
            if system:
                con.execute("UPDATE lsh_instance SET system=?", (str(system),))

    def instance_info(self):
        """11.0.0: the database's ``lsh_instance`` row as a dict, or None
        before migration 45. Read-only."""
        with self.connect() as con:
            if self.is_postgres:
                exists = con.execute("SELECT to_regclass('lsh_instance') IS NOT NULL AS ok").fetchone()["ok"]
            else:
                exists = con.execute("SELECT COUNT(*) AS ok FROM sqlite_master WHERE type='table' "
                                     "AND name='lsh_instance'").fetchone()["ok"]
            if not exists:
                return None
            row = con.execute("SELECT id, name, system, created_by_channel, created_at "
                              "FROM lsh_instance ORDER BY created_at LIMIT 1").fetchone()
            return dict(row) if row else None

    def user_count(self):
        with self.connect() as con:
            return con.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def create_user(self, username, display_name, password, rank="AGENT",
                    division=None, clearance=1, role="AGENT", actor=None, credit_grade="RECRUTA"):
        username = username.strip()
        display_name = display_name.strip()
        if not username or not display_name:
            raise ValueError("Username and display name are required.")
        if rank not in (*USER_RANKS, *RANKS):
            raise ValueError("Invalid organizational rank.")
        if credit_grade not in CREDIT_GRADES:
            raise ValueError("Credit grade must be one of: " + ", ".join(CREDIT_GRADES))
        if division and division not in DIVISIONS:
            raise ValueError("Division must be CONQUISTA, PESQUISA, RECONHECIMENTO, or blank.")
        role = str(role).strip().upper()
        if role not in (*ADMIN_ROLES, "AGENT"):
            raise ValueError("Role must be AGENT, ADMIN, or MOON.")
        salt, digest = hash_password(password)
        with self.connect() as con:
            if actor is not None:
                creator = con.execute(
                    "SELECT clearance, role, active, credit_grade FROM users WHERE id=?",
                    (actor,),
                ).fetchone()
                if not creator or not creator["active"]:
                    raise PermissionError("An active authenticated user is required to create accounts.")
                if not is_admin_role(creator["role"]):
                    creator_clearance = int(creator["clearance"])
                    if creator_clearance < 4:
                        raise PermissionError(
                            "Account creation requires administrator privileges or clearance level 4 or higher."
                        )
                    if role != "AGENT" or int(clearance) > creator_clearance:
                        raise PermissionError(
                            "Clearance-level account creators may only create AGENT accounts "
                            "at or below their own clearance."
                        )
                    _check_grade_limit(credit_grade, creator["credit_grade"])
            taken = next((row for row in con.execute("SELECT username, active FROM users").fetchall()
                          if str(row["username"]).casefold() == username.casefold()), None)
            if taken:
                # Was a raw database error ("UNIQUE constraint failed...").
                raise ValueError(
                    f"The username '{taken['username']}' is already taken"
                    + (" (by a disabled account)." if not taken["active"] else ".")
                )
            cur = con.execute(
                """INSERT INTO users(username,display_name,password_salt,password_hash,
                   rank,credit_grade,division,clearance,role,created_at,created_by)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                (username, display_name, salt, digest, rank, credit_grade, division, int(clearance),
                 role, now_iso(), actor))
            uid = cur.fetchone()[0]
            self.audit(con, actor, "USER_CREATE", "user", uid, f"username={username}; role={role}")
            return uid

    def authenticate(self, username, password):
        with self.connect() as con:
            row = con.execute("SELECT * FROM users WHERE username=? COLLATE NOCASE AND active=1",
                              (username.strip(),)).fetchone()
            if not row or not verify_password(password, row["password_salt"], row["password_hash"]):
                return None
            return dict(row)

    def list_users(self):
        with self.connect() as con:
            return con.execute("""SELECT id,username,display_name,rank,credit_grade,division,clearance,role,active
                                  FROM users ORDER BY id""").fetchall()

    def get_user(self, user_id):
        with self.connect() as con:
            return con.execute(
                """SELECT id,username,display_name,rank,credit_grade,division,
                          clearance,role,active,discord_id
                   FROM users WHERE id=?""",
                (user_id,),
            ).fetchone()

    def _authorize_user_management(self, con, actor_id, target_id):
        actor = con.execute(
            "SELECT clearance, role, active, credit_grade FROM users WHERE id=?", (actor_id,)
        ).fetchone()
        if not actor or not actor["active"]:
            raise PermissionError("An active authenticated user is required.")
        target = con.execute(
            "SELECT id, username, clearance, role, credit_grade FROM users WHERE id=?", (target_id,)
        ).fetchone()
        if not target:
            raise ValueError("User not found.")
        if is_admin_role(actor["role"]):
            return actor, target
        if int(actor["clearance"]) < 4:
            raise PermissionError(
                "User management requires administrator privileges or clearance level 4 or higher."
            )
        if is_admin_role(target["role"]):
            raise PermissionError("Only an administrator may manage administrator accounts.")
        if int(target["clearance"]) > int(actor["clearance"]):
            raise PermissionError("You may manage users only up to your own clearance level.")
        return actor, target

    def update_user(self, user_id, display_name, rank, credit_grade, division,
                    clearance, actor_id, password=None, role=None):
        display_name = str(display_name).strip()
        if not display_name:
            raise ValueError("Display name is required.")
        if rank not in (*USER_RANKS, *RANKS):
            raise ValueError("Invalid organizational rank.")
        if credit_grade not in CREDIT_GRADES:
            raise ValueError("Invalid credit grade.")
        if division and division not in DIVISIONS:
            raise ValueError("Invalid division.")
        clearance = int(clearance)
        if clearance not in CLEARANCES:
            raise ValueError("Clearance must be between 1 and 5.")
        with self.connect() as con:
            actor, target = self._authorize_user_management(con, actor_id, user_id)
            new_role = str(role or target["role"]).strip().upper()
            if new_role not in (*ADMIN_ROLES, "AGENT"):
                raise ValueError("Invalid role.")
            if not is_admin_role(actor["role"]):
                if (new_role != "AGENT" or int(target["clearance"]) > int(actor["clearance"])
                        or clearance > int(actor["clearance"])):
                    raise PermissionError(
                        "You may only manage AGENT accounts up to your own clearance level."
                    )
                if credit_grade != target["credit_grade"]:      # (an unchanged grade may stay)
                    _check_grade_limit(credit_grade, actor["credit_grade"])
            if is_admin_role(target["role"]) and not is_admin_role(new_role):
                remaining_admins = con.execute(
                    """SELECT COUNT(*) FROM users
                       WHERE active=1 AND role IN (?,?) AND id<>?""",
                    (*ADMIN_ROLES, user_id),
                ).fetchone()[0]
                if remaining_admins == 0:
                    raise PermissionError("The last active administrator role cannot be removed.")
            assignments = [
                "display_name=?", "rank=?", "credit_grade=?", "division=?",
                "clearance=?", "role=?",
            ]
            parameters = [display_name, rank, credit_grade, division, clearance, new_role]
            if password:
                salt, digest = hash_password(password)
                assignments.extend(("password_salt=?", "password_hash=?"))
                parameters.extend((salt, digest))
            parameters.append(user_id)
            con.execute(
                f"UPDATE users SET {', '.join(assignments)} WHERE id=?",
                parameters,
            )
            self.audit(
                con, actor_id, "USER_UPDATE", "user", user_id,
                f"username={target['username']}; clearance={clearance}; role={new_role}",
            )

    def deactivate_user(self, user_id, actor_id):
        with self.connect() as con:
            actor, target = self._authorize_user_management(con, actor_id, user_id)
            if user_id == actor_id:
                raise PermissionError("You cannot disable your own account.")
            if is_admin_role(target["role"]):
                remaining_admins = con.execute(
                    "SELECT COUNT(*) FROM users WHERE active=1 AND role IN (?,?) AND id<>?",
                    (*ADMIN_ROLES, user_id),
                ).fetchone()[0]
                if remaining_admins == 0:
                    raise PermissionError("The last active administrator account cannot be disabled.")
            con.execute("UPDATE users SET active=0 WHERE id=?", (user_id,))
            self.audit(
                con, actor_id, "USER_DISABLE", "user", user_id,
                f"username={target['username']}; login disabled; records retained",
            )

    def import_lore(self, lore_dir: Path):
        """Import .txt lore once, preserving every original character in the body."""
        if not lore_dir.is_dir():
            return 0
        imported = 0
        with self.connect() as con:
            for path in sorted(lore_dir.glob("*.txt")):
                exists = con.execute("SELECT id FROM documents WHERE legacy_name=?", (path.name,)).fetchone()
                if exists:
                    continue
                try:
                    body = path.read_text(encoding="utf-8")
                except (OSError, UnicodeError):
                    continue
                upper = path.name.upper() + "\n" + body[:500].upper()
                if "PERSONNEL" in upper:
                    dtype = "PERSONNEL"
                elif "EXPERIMENT" in upper or "ASCENTION" in upper or "ASCENSION" in upper:
                    dtype = "EXPERIMENT"
                else:
                    dtype = "GENERAL"
                division = "GENERAL"
                for candidate in DIVISIONS:
                    if candidate in upper:
                        division = candidate
                        break
                clearance = 2 if "RESTRICTED" in upper else 1
                cur = con.execute("""INSERT INTO documents
                    (legacy_name,title,doc_type,division,clearance,body,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
                    (path.name, path.stem.replace("_", " "), dtype, division, clearance, body, now_iso(), now_iso()))
                document_id = cur.fetchone()[0]
                if dtype == "PERSONNEL":
                    # Preserve legacy records and populate searchable personnel fields when present.
                    entries = re.split(r"(?=\[\s*ENTRY\s*#)", body, flags=re.IGNORECASE)
                    for entry in entries:
                        code = re.search(r"(?im)^\s*ID:\s*(.+?)\s*$", entry)
                        name = re.search(r"(?im)^\s*NAME:\s*(.+?)\s*$", entry)
                        if not code or not name:
                            continue
                        def field(pattern):
                            match = re.search(pattern, entry, flags=re.IGNORECASE | re.MULTILINE)
                            return match.group(1).strip() if match else ""
                        legacy_division = field(r"^\s*DIVISION:\s*(.+?)\s*$").upper() or None
                        legacy_rank = field(r"^\s*CLASSIFICATION:\s*(.+?)\s*$").upper()
                        if legacy_rank == "RECRUIT":
                            legacy_rank = "RECRUTA"
                        if legacy_rank not in RANKS:
                            legacy_rank = "RECRUTA"
                        ability = field(r"^\s*ABILITY:\s*(.+?)\s*$")
                        con.execute("""INSERT OR IGNORE INTO personnel
                            (document_id,personnel_code,full_name,division,rank,ability,status)
                            VALUES(?,?,?,?,?,?,?)""",
                            (document_id, code.group(1).strip(), name.group(1).strip(),
                             legacy_division, legacy_rank, ability, "ACTIVE"))
                imported += 1
        return imported

    def save_template(self, name, doc_type, fields, body_pattern, actor_id):
        name = str(name).strip()
        doc_type = str(doc_type).strip().upper()
        if not name:
            raise ValueError("Template name is required.")
        if doc_type not in DOC_TYPES and doc_type != "CUSTOM":
            raise ValueError("Invalid template category.")
        if not isinstance(fields, list) or not fields:
            raise ValueError("At least one template field is required.")
        seen = set()
        document_number_fields = 0
        for field in fields:
            key = str(field.get("key", "")).strip()
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*", key):
                raise ValueError(f"Invalid field key: {key!r}. Use letters, numbers, and underscores.")
            if key.casefold() == "body":
                raise ValueError("'body' is reserved; use the template body pattern instead.")
            if key.lower() in seen:
                raise ValueError(f"Duplicate field key: {key}")
            seen.add(key.lower())
            field_type = field.get("type", "text")
            if field_type not in ("text", "multiline", "number", "choice", "document_number"):
                raise ValueError(f"Unsupported field type for {key}.")
            if field.get("indent", 0) not in (0, 2, 4, 8):
                raise ValueError(f"Field {key} indentation must be 0, 2, 4, or 8 spaces.")
            if field_type == "document_number":
                document_number_fields += 1
            if not str(field.get("label", "")).strip():
                raise ValueError(f"Field {key} needs a label.")
        if document_number_fields > 1:
            raise ValueError("A template can have only one document number field.")
        if not str(body_pattern).strip():
            raise ValueError("Body pattern is required.")
        # Check if actor has sufficient clearance to create/edit templates (L4+ required)
        with self.connect() as con:
            actor = con.execute("SELECT id, clearance, role FROM users WHERE id=? AND active=1",
                                (actor_id,)).fetchone()
            if not actor:
                raise PermissionError("An active authenticated user is required to create/edit templates.")
            if int(actor["clearance"]) < 4 and not is_admin_role(actor["role"]):   # admins may, like everywhere
                raise PermissionError(
                    f"You can create/edit templates only with clearance level 4 or higher (your clearance: L{int(actor['clearance'])}).")
            clash = next((row["name"] for row in con.execute("SELECT name FROM document_templates").fetchall()
                          if str(row["name"]).casefold() == name.casefold() and str(row["name"]) != name), None)
            if clash:
                # The live (PostgreSQL) database finds templates ignoring case:
                # 'case file' next to 'Case File' made every lookup pick one of
                # the two at random.
                raise ValueError(f"A template called '{clash}' already exists (names ignore upper/lower case).")
            con.execute("""INSERT INTO document_templates(name,doc_type,fields_json,body_pattern,created_by,updated_at)
                VALUES(?,?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET doc_type=excluded.doc_type,
                fields_json=excluded.fields_json,body_pattern=excluded.body_pattern,updated_at=excluded.updated_at""",
                (name, doc_type, json.dumps(fields, ensure_ascii=False), body_pattern, actor_id, now_iso()))
            row = con.execute("SELECT id FROM document_templates WHERE name=?", (name,)).fetchone()
            self.audit(con, actor_id, "TEMPLATE_SAVE", "template", row["id"], f"name={name}; type={doc_type}")
            return int(row["id"])

    def list_templates(self, doc_type=None):
        with self.connect() as con:
            if doc_type:
                rows = con.execute("SELECT * FROM document_templates WHERE doc_type=? ORDER BY name", (doc_type.upper(),)).fetchall()
            else:
                rows = con.execute("SELECT * FROM document_templates ORDER BY name").fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["fields"] = _template_fields(item.pop("fields_json"))
            result.append(item)
        return result

    def get_template(self, name):
        with self.connect() as con:
            row = con.execute("SELECT * FROM document_templates WHERE name=?", (name,)).fetchone()
        if not row:
            return None
        item = dict(row)
        item["fields"] = _template_fields(item.pop("fields_json"))
        return item

    def delete_template(self, name, actor_id):
        with self.connect() as con:
            # Same rule as saving one: L4+ only.
            actor = con.execute("SELECT id, clearance, role FROM users WHERE id=? AND active=1",
                                (actor_id,)).fetchone()
            if not actor:
                raise PermissionError("An active authenticated user is required to delete templates.")
            if int(actor["clearance"]) < 4 and not is_admin_role(actor["role"]):
                raise PermissionError(
                    f"You can delete templates only with clearance level 4 or higher (your clearance: L{int(actor['clearance'])}).")
            row = con.execute("SELECT id FROM document_templates WHERE name=?", (name,)).fetchone()
            if not row:
                return False
            con.execute("DELETE FROM document_templates WHERE id=?", (row["id"],))
            self.audit(con, actor_id, "TEMPLATE_DELETE", "template", row["id"], f"name={name}")
            return True

    def create_document(self, title, doc_type, division, clearance, body, actor_id,
                        template_name=None, template_number=None, created_at=None,
                        connection=None):
        title = title.strip()
        if not title or not body.strip():
            raise ValueError("Title and document body are required.")
        doc_type = doc_type.upper()
        division = division.upper()
        if doc_type not in DOC_TYPES:
            raise ValueError("Type must be GENERAL, PERSONNEL, EXPERIMENT, MISSION, or REPORT.")
        if division not in (*DIVISIONS, "GENERAL"):
            raise ValueError("Invalid division.")
        clearance = int(clearance)
        if clearance not in CLEARANCES:
            raise ValueError("Clearance must be 1–5.")
        created_at = normalize_document_timestamp(created_at or now_iso())
        if template_name is not None:
            template_name = str(template_name).strip()
            if not template_name:
                raise ValueError("Template name cannot be blank.")
        if template_number is not None:
            if isinstance(template_number, bool) or not str(template_number).strip().isdigit():
                raise ValueError("Template document number must be a positive whole number.")
            template_number = int(template_number)
            if template_number < 1:
                raise ValueError("Template document number must be a positive whole number.")
            if not template_name:
                raise ValueError("A template name is required for a template document number.")
        if connection is None:
            with self.connect() as con:
                return self.create_document(
                    title, doc_type, division, clearance, body, actor_id,
                    template_name, template_number, created_at, connection=con,
                )
        con = connection
        if actor_id is not None:
            actor = con.execute("SELECT id, clearance, role FROM users WHERE id=? AND active=1",
                                (actor_id,)).fetchone()
            if not actor:
                raise PermissionError("An active authenticated user is required to create documents.")
            if int(clearance) > int(actor["clearance"]) and not is_admin_role(actor["role"]):
                raise PermissionError(
                    f"You can create documents up to your own clearance (L{int(actor['clearance'])}).")
        if template_number is not None:
            duplicate_number = con.execute(
                """SELECT 1 FROM documents WHERE template_name=? COLLATE NOCASE
                   AND template_number=?""",
                (template_name, template_number),
            ).fetchone()
            if duplicate_number:
                raise ValueError(
                    f"Document number {template_number} is already used by template '{template_name}'."
                )
        cur = con.execute("""INSERT INTO documents
            (title,doc_type,template_name,template_number,division,clearance,body,
             created_by,updated_by,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
            (title,doc_type,template_name,template_number,division,clearance,body,
             actor_id,actor_id,created_at,now_iso()))
        did = cur.fetchone()[0]
        details = f"title={title}; type={doc_type}"
        if template_name:
            details += f"; template={template_name}"
        if template_number is not None:
            details += f"; template_number={template_number}"
        self.audit(con, actor_id, "DOCUMENT_CREATE", "document", did, details)
        return did

    def get_document(self, doc_id):
        with self.connect() as con:
            return con.execute("SELECT * FROM documents WHERE id=? AND deleted_at IS NULL",
                               (doc_id,)).fetchone()

    def get_template_document(self, template_name, template_number):
        with self.connect() as con:
            return con.execute(
                """SELECT * FROM documents WHERE template_name=? COLLATE NOCASE
                   AND template_number=? AND deleted_at IS NULL""",
                (template_name.strip(), int(template_number)),
            ).fetchone()

    def list_documents(self, user, doc_type=None, query=None, template_name=None, limit=None):
        sql = """SELECT id,title,doc_type,template_name,template_number,division,clearance,updated_at,
                        legacy_name
                 FROM documents WHERE deleted_at IS NULL AND clearance<=?"""
        # Admins may open every document (can_access_document): an admin
        # below L5 used to not even see the higher ones listed.
        params = [max(CLEARANCES) if is_admin_role(user["role"]) else int(user["clearance"])]
        if not is_admin_role(user["role"]):
            if user.get("division"):
                sql += " AND (division=? OR division='GENERAL')"
                params.append(user["division"])
            else:
                sql += " AND division='GENERAL'"
        if doc_type:
            sql += " AND doc_type=?"
            params.append(doc_type.upper())
        if template_name:
            sql += " AND template_name=? COLLATE NOCASE"
            params.append(template_name.strip())
        if query:
            # % and _ are searched for as typed (they were wildcards: "_"
            # or "100%" listed nearly every document).
            sql += (" AND (title LIKE ? ESCAPE '!' OR body LIKE ? ESCAPE '!'"
                    " OR legacy_name LIKE ? ESCAPE '!')")
            like = "%" + _like_text(query) + "%"
            params.extend([like, like, like])
        sql += " ORDER BY id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(1, min(int(limit), 500)))
        with self.connect() as con:
            return con.execute(sql, params).fetchall()

    def can_access_document(self, user, doc):
        if not doc or doc["deleted_at"] is not None:
            return False
        if is_admin_role(user["role"]):
            return True
        if int(user["clearance"]) < int(doc["clearance"]):
            return False
        if doc["division"] == "GENERAL":
            return True
        return bool(user.get("division")) and doc["division"] == user["division"]

    def _document_actor(self, con, actor_id, doc, verb, new_clearance=None):
        """The active user changing ``doc``. An administrator may change any
        document; anyone else only one they can SEE (clearance AND division,
        the same rule as reading it), and never above their own clearance.
        (The console's DELETE <id> used to delete documents of other
        divisions the user couldn't even open.)"""
        actor = con.execute(
            "SELECT id, clearance, role, division FROM users WHERE id=? AND active=1", (actor_id,)
        ).fetchone()
        if not actor:
            raise PermissionError(f"An active authenticated user is required to {verb} documents.")
        if new_clearance is not None and int(new_clearance) not in CLEARANCES:
            raise ValueError("Clearance must be 1–5.")
        if is_admin_role(actor["role"]):
            return actor
        own = int(actor["clearance"])
        if own < int(doc["clearance"]) or (new_clearance is not None and int(new_clearance) > own):
            raise PermissionError(f"You can {verb} documents up to your own clearance (L{own}).")
        if doc["division"] != "GENERAL" and doc["division"] != actor["division"]:
            raise PermissionError(f"You can only {verb} documents of your own division or GENERAL ones.")
        return actor

    def edit_document(self, doc_id, title, body, clearance, actor_id, created_at=None, expected_updated_at=None):
        """Returns the display name of someone who saved this document after
        the editor opened it (``expected_updated_at``), else None. The save
        still happens (refusing would throw away what was typed); the other
        version stays in the document's history."""
        if not str(title or "").strip() or not str(body or "").strip():
            # (an edit could empty them; a new document already refused it)
            raise ValueError("Title and document body are required.")
        with self.connect() as con:
            doc = con.execute("SELECT * FROM documents WHERE id=? AND deleted_at IS NULL", (doc_id,)).fetchone()
            if not doc:
                raise ValueError("Document not found.")
            self._document_actor(con, actor_id, doc, "edit", new_clearance=clearance)
            overwritten = None
            if expected_updated_at is not None and str(doc["updated_at"] or "") != str(expected_updated_at or ""):
                who = con.execute("SELECT display_name FROM users WHERE id=?", (doc["updated_by"],)).fetchone()                     if doc["updated_by"] is not None else None
                overwritten = str(who["display_name"]) if who else "someone"
            created_at = normalize_document_timestamp(created_at or doc["created_at"])
            con.execute("INSERT INTO document_versions(document_id,title,body,changed_by,changed_at) VALUES(?,?,?,?,?)",
                        (doc_id, doc["title"], doc["body"], actor_id, now_iso()))

            # Updated SQL to include clearance
            con.execute("""UPDATE documents
                           SET title=?, body=?, clearance=?, created_at=?, updated_by=?, updated_at=?
                           WHERE id=?""",
                        (title.strip(), body, int(clearance), created_at, actor_id, now_iso(), doc_id))

            self.audit(con, actor_id, "DOCUMENT_EDIT", "document", doc_id,
                       f"title={title.strip()}; clearance={clearance}; created_at={created_at}")
            return overwritten

    def delete_document(self, doc_id, actor_id):
        with self.connect() as con:
            doc = con.execute(
                "SELECT title, clearance, division FROM documents WHERE id=? AND deleted_at IS NULL", (doc_id,)
            ).fetchone()
            if not doc:
                raise ValueError("Document not found.")
            self._document_actor(con, actor_id, doc, "delete")
            con.execute("UPDATE documents SET deleted_at=?, updated_by=?, updated_at=? WHERE id=?",
                        (now_iso(), actor_id, now_iso(), doc_id))
            self.audit(con, actor_id, "DOCUMENT_SOFT_DELETE", "document", doc_id, f"title={doc['title']}")

    def list_deleted_documents(self):
        with self.connect() as con:
            return con.execute(
                """SELECT id,title,doc_type,division,clearance,deleted_at
                   FROM documents WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC"""
            ).fetchall()

    def restore_document(self, doc_id, actor_id):
        with self.connect() as con:
            doc = con.execute(
                "SELECT title FROM documents WHERE id=? AND deleted_at IS NOT NULL",
                (doc_id,),
            ).fetchone()
            if not doc:
                return False
            actor = con.execute(
                "SELECT id, role FROM users WHERE id=? AND active=1", (actor_id,)
            ).fetchone()
            if not actor:
                raise PermissionError("An active authenticated user is required to restore documents.")
            if not is_admin_role(actor["role"]):
                raise PermissionError("Restoring documents requires administrator privileges.")
            con.execute(
                "UPDATE documents SET deleted_at=NULL, updated_by=?, updated_at=? WHERE id=?",
                (actor_id, now_iso(), doc_id),
            )
            self.audit(con, actor_id, "DOCUMENT_RESTORE", "document", doc_id, f"title={doc['title']}")
            return True

    def purge_expired_deleted_documents(self):
        """Permanently remove soft-deleted documents after 15 days."""
        with self.connect() as con:
            expired = con.execute(
                """SELECT id FROM documents
                   WHERE deleted_at IS NOT NULL
                     AND julianday(deleted_at) < julianday('now', '-15 days')"""
            ).fetchall()
            for row in expired:
                doc_id = row["id"]
                mission_ids = [
                    mission["id"] for mission in con.execute(
                        "SELECT id FROM missions WHERE document_id=?", (doc_id,)
                    )
                ]
                if mission_ids:
                    placeholders = ",".join("?" for _ in mission_ids)
                    con.execute(
                        f"DELETE FROM requisitions WHERE mission_id IN ({placeholders})",
                        mission_ids,
                    )
                personnel_ids = [
                    person["id"] for person in con.execute(
                        "SELECT id FROM personnel WHERE document_id=?", (doc_id,)
                    )
                ]
                if personnel_ids:
                    placeholders = ",".join("?" for _ in personnel_ids)
                    con.execute(
                        f"UPDATE personnel SET reports_to=NULL WHERE reports_to IN ({placeholders})",
                        personnel_ids,
                    )
                for table in ("personnel", "experiments", "missions", "reports", "document_versions"):
                    con.execute(f"DELETE FROM {table} WHERE document_id=?", (doc_id,))
                con.execute("DELETE FROM documents WHERE id=?", (doc_id,))
            return len(expired)

    def history(self, doc_id):
        with self.connect() as con:
            # Get historical versions from document_versions
            historical = con.execute("""SELECT id,title,changed_by,changed_at FROM document_versions
                                        WHERE document_id=? ORDER BY id DESC""", (doc_id,)).fetchall()
            # Get current document state to include as the most recent version
            # Use negative ID to distinguish current state from historical versions
            current = con.execute("""SELECT ? * -1 as id, title, updated_by as changed_by, updated_at as changed_at
                                     FROM documents WHERE id=? AND deleted_at IS NULL""", (doc_id, doc_id)).fetchone()
            # Combine historical versions with current state (current as most recent)
            if current:
                return [current] + list(historical)
            else:
                return list(historical)

    def add_personnel(self, document_id, code, name, division, rank, ability, actor_id,
                      clearance=1, credits=0, connection=None):
        if division not in DIVISIONS:
            raise ValueError("New personnel must belong to CONQUISTA, PESQUISA, or RECONHECIMENTO.")
        if rank not in RANKS:
            raise ValueError("Invalid rank.")
        if connection is None:
            with self.connect() as con:
                return self.add_personnel(
                    document_id, code, name, division, rank, ability, actor_id,
                    clearance, credits, connection=con,
                )
        con = connection
        # No code = NULL: a 2nd PERSONNEL document left without one used to
        # fail on the unique code ("UNIQUE constraint failed").
        code = str(code or "").strip() or None
        if code and con.execute("SELECT 1 FROM personnel WHERE LOWER(personnel_code)=LOWER(?)",
                                (code,)).fetchone():
            raise ValueError(f"Personnel code {code} is already used by another document.")
        con.execute("""INSERT INTO personnel(document_id,personnel_code,full_name,division,rank,ability,
                       requisition_credits) VALUES(?,?,?,?,?,?,?)""",
                    (document_id, code, name.strip(), division, rank, ability.strip(), int(credits)))
        self.audit(con, actor_id, "PERSONNEL_CREATE", "document", document_id, f"code={code}; name={name}")

    def add_experiment(self, document_id, project_name, report_number, subject,
                       ability_classification, status, actor_id, connection=None):
        if connection is None:
            with self.connect() as con:
                return self.add_experiment(
                    document_id, project_name, report_number, subject,
                    ability_classification, status, actor_id, connection=con,
                )
        con = connection
        con.execute("""INSERT INTO experiments
            (document_id,project_name,report_number,subject,ability_classification,status)
            VALUES(?,?,?,?,?,?)""",
            (document_id, project_name, report_number, subject, ability_classification, status))
        self.audit(con, actor_id, "EXPERIMENT_CREATE", "document", document_id,
                   f"project={project_name}; report={report_number}; status={status}")

    def add_mission(self, document_id, mission_code, status, allocation, actor_id,
                    connection=None):
        if connection is None:
            with self.connect() as con:
                return self.add_mission(
                    document_id, mission_code, status, allocation, actor_id,
                    connection=con,
                )
        con = connection
        con.execute("""INSERT INTO missions
            (document_id,mission_code,status,requisition_allocation) VALUES(?,?,?,?)""",
            (document_id, mission_code, status, int(allocation)))
        self.audit(con, actor_id, "MISSION_CREATE", "document", document_id,
                   f"mission={mission_code}; status={status}; allocation={allocation}")

    def add_report(self, document_id, report_number, operator_name, subject, status,
                   actor_id, connection=None):
        if connection is None:
            with self.connect() as con:
                return self.add_report(
                    document_id, report_number, operator_name, subject, status,
                    actor_id, connection=con,
                )
        con = connection
        con.execute("""INSERT INTO reports
            (document_id,report_number,operator_name,subject,status) VALUES(?,?,?,?,?)""",
            (document_id, report_number, operator_name, subject, status))
        self.audit(con, actor_id, "REPORT_CREATE", "document", document_id,
                   f"report={report_number}; status={status}")

    def lock_user_economy(self, con, user_id):
        """Make sure the user's economy row exists and hold it until this
        transaction ends (Postgres). Every spend / refund of one user's
        DATA or RESOURCES takes it first, so a double click or two PCs can't
        both pass the same check (two projects at once, a refund twice, a
        tier limit passed twice)."""
        con.execute(
            "INSERT INTO user_economy(user_id,updated_at) VALUES(?,?) ON CONFLICT(user_id) DO NOTHING",
            (int(user_id), now_iso()),
        )
        if self.is_postgres:
            con.execute("SELECT user_id FROM user_economy WHERE user_id=? FOR UPDATE", (int(user_id),))

    def audit(self, con, actor_id, action, object_type=None, object_id=None, details=None):
        """Insert an audit row into a caller-owned transaction.

        Database write helpers call this with their active connection so the
        data mutation and its audit record commit or roll back together. Code
        without an open transaction must call :meth:`audit_event` instead.
        """
        if not isinstance(con, _PostgreSQLConnection) and (
            sqlite3 is None or not isinstance(con, sqlite3.Connection)
        ):
            raise TypeError("audit() requires an open database connection; use audit_event() for standalone events")
        con.execute("""INSERT INTO audit_log(actor_id,action,object_type,object_id,details,created_at)
                       VALUES(?,?,?,?,?,?)""",
                    (actor_id, action, object_type, object_id, details, now_iso()))

    def audit_event(self, actor_id, action, object_type=None, object_id=None, details=None):
        """Record an event from code that does not already own a connection."""
        with self.connect() as con:
            self.audit(con, actor_id, action, object_type, object_id, details)

    def list_all_documents(self, doc_type=None, query=None, template_name=None):
        """List all documents without access control filtering (for administrative overview)"""
        sql = """SELECT id,title,doc_type,template_name,template_number,division,clearance,updated_at
                 FROM documents WHERE deleted_at IS NULL"""
        params = []
        if doc_type:
            sql += " AND doc_type=?"
            params.append(doc_type.upper())
        if template_name:
            sql += " AND template_name=? COLLATE NOCASE"
            params.append(template_name.strip())
        if query:
            # % and _ are searched for as typed (they were wildcards: "_"
            # or "100%" listed nearly every document).
            sql += (" AND (title LIKE ? ESCAPE '!' OR body LIKE ? ESCAPE '!'"
                    " OR legacy_name LIKE ? ESCAPE '!')")
            like = "%" + _like_text(query) + "%"
            params.extend([like, like, like])
        sql += " ORDER BY id DESC"
        with self.connect() as con:
            return con.execute(sql, params).fetchall()

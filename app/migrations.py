"""Versioned, transactional database schema migrations."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable


class MigrationError(RuntimeError):
    """Raised when the database schema cannot be upgraded safely."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    apply: Callable[[object, bool], None]


def _create_initial_schema(connection, _is_postgres):
    statements = (
        """CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            display_name TEXT NOT NULL,
            password_salt BLOB NOT NULL,
            password_hash BLOB NOT NULL,
            rank TEXT NOT NULL DEFAULT 'AGENT',
            credit_grade TEXT NOT NULL DEFAULT 'RECRUTA',
            division TEXT,
            clearance INTEGER NOT NULL DEFAULT 1 CHECK(clearance BETWEEN 1 AND 5),
            role TEXT NOT NULL DEFAULT 'AGENT',
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            created_by INTEGER,
            FOREIGN KEY(created_by) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            legacy_name TEXT UNIQUE,
            title TEXT NOT NULL,
            doc_type TEXT NOT NULL DEFAULT 'GENERAL',
            template_name TEXT,
            template_number INTEGER,
            division TEXT NOT NULL DEFAULT 'GENERAL',
            clearance INTEGER NOT NULL DEFAULT 1 CHECK(clearance BETWEEN 1 AND 5),
            body TEXT NOT NULL,
            created_by INTEGER,
            updated_by INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT,
            FOREIGN KEY(created_by) REFERENCES users(id),
            FOREIGN KEY(updated_by) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS personnel (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER,
            personnel_code TEXT UNIQUE,
            full_name TEXT NOT NULL,
            division TEXT,
            rank TEXT NOT NULL DEFAULT 'RECRUTA',
            ability TEXT,
            physical_condition TEXT,
            psychological_profile TEXT,
            previous_experience TEXT,
            merit_score INTEGER NOT NULL DEFAULT 0,
            requisition_credits INTEGER NOT NULL DEFAULT 0,
            reports_to INTEGER,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            FOREIGN KEY(document_id) REFERENCES documents(id),
            FOREIGN KEY(reports_to) REFERENCES personnel(id)
        )""",
        """CREATE TABLE IF NOT EXISTS experiments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL,
            project_name TEXT,
            report_number TEXT,
            subject TEXT,
            ability_classification TEXT,
            status TEXT NOT NULL DEFAULT 'PLANNED',
            FOREIGN KEY(document_id) REFERENCES documents(id)
        )""",
        """CREATE TABLE IF NOT EXISTS missions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL,
            mission_code TEXT,
            status TEXT NOT NULL DEFAULT 'PLANNED',
            requisition_allocation INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY(document_id) REFERENCES documents(id)
        )""",
        """CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL,
            report_number TEXT,
            operator_name TEXT,
            subject TEXT,
            status TEXT NOT NULL DEFAULT 'DRAFT',
            FOREIGN KEY(document_id) REFERENCES documents(id)
        )""",
        """CREATE TABLE IF NOT EXISTS requisitions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            mission_id INTEGER,
            amount INTEGER NOT NULL,
            reason TEXT NOT NULL,
            created_by INTEGER,
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(mission_id) REFERENCES missions(id),
            FOREIGN KEY(created_by) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS document_templates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            doc_type TEXT NOT NULL DEFAULT 'GENERAL',
            fields_json TEXT NOT NULL DEFAULT '[]',
            body_pattern TEXT NOT NULL DEFAULT '',
            created_by INTEGER,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(created_by) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS document_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            changed_by INTEGER,
            changed_at TEXT NOT NULL,
            FOREIGN KEY(document_id) REFERENCES documents(id),
            FOREIGN KEY(changed_by) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_id INTEGER,
            action TEXT NOT NULL,
            object_type TEXT,
            object_id INTEGER,
            details TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(actor_id) REFERENCES users(id)
        )""",
        "CREATE INDEX IF NOT EXISTS idx_docs_title ON documents(title)",
        "CREATE INDEX IF NOT EXISTS idx_docs_type_division ON documents(doc_type, division)",
        "CREATE INDEX IF NOT EXISTS idx_personnel_code ON personnel(personnel_code)",
    )
    for statement in statements:
        connection.execute(statement)


def _upgrade_existing_schema(connection, is_postgres):
    if is_postgres:
        user_columns = {
            row["column_name"] for row in connection.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema=current_schema() AND table_name='users'"
            ).fetchall()
        }
        document_columns = {
            row["column_name"] for row in connection.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema=current_schema() AND table_name='documents'"
            ).fetchall()
        }
    else:
        user_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(users)").fetchall()
        }
        document_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(documents)").fetchall()
        }

    if "template_name" not in document_columns:
        connection.execute("ALTER TABLE documents ADD COLUMN template_name TEXT")
    if "template_number" not in document_columns:
        connection.execute("ALTER TABLE documents ADD COLUMN template_number INTEGER")
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_docs_template_number
           ON documents(LOWER(template_name), template_number)
           WHERE template_name IS NOT NULL AND template_number IS NOT NULL"""
    )
    if is_postgres:
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_lower "
            "ON users(LOWER(username))"
        )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_templates_name_lower "
            "ON document_templates(LOWER(name))"
        )

    if "credit_grade" not in user_columns:
        connection.execute(
            "ALTER TABLE users ADD COLUMN credit_grade TEXT NOT NULL DEFAULT 'RECRUTA'"
        )
        legacy_to_rank = {
            "RECRUTA": "AGENT",
            "AGENTE": "AGENT",
            "AGENTE ESPECIAL": "SPECIAL AGENT",
            "AGENTE CHEFE": "COMMANDER",
            "ESPECIALISTA": "SPECIALIST",
            "SUPERINTENDENTE": "CAPTAIN",
        }
        for old_rank, new_rank in legacy_to_rank.items():
            connection.execute(
                "UPDATE users SET credit_grade=?, rank=? WHERE UPPER(rank)=?",
                (old_rank, new_rank, old_rank),
            )

    rank_map = {
        "AGENT": "AGENTE",
        "SPECIAL AGENT": "AGENTE ESPECIAL",
        "COMMANDER": "COMANDANTE",
        "SPECIALIST": "ESPECIALISTA",
        "LIEUTENANT": "TENENTE",
        "CAPTAIN": "CAPITÃO",
    }
    for old_rank, new_rank in rank_map.items():
        connection.execute(
            "UPDATE users SET rank=? WHERE UPPER(rank)=?",
            (new_rank, old_rank),
        )


MIGRATIONS = (
    Migration(1, "create_initial_schema", _create_initial_schema),
    Migration(
        2,
        "upgrade_legacy_columns_and_indexes",
        _upgrade_existing_schema,
    ),
)


def apply_migrations(connection, is_postgres):
    """Apply every pending migration atomically and record its version."""
    if is_postgres:
        connection.execute("SELECT pg_advisory_xact_lock(?)", (724139205518,))
    else:
        connection.execute("BEGIN IMMEDIATE")

    connection.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )"""
    )
    applied = {
        int(row["version"]): row["name"]
        for row in connection.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version"
        ).fetchall()
    }
    known = {migration.version: migration for migration in MIGRATIONS}
    unknown = sorted(set(applied) - set(known))
    if unknown:
        raise MigrationError(
            f"Database schema version {unknown[-1]} is newer than this application "
            f"(latest supported version: {MIGRATIONS[-1].version})."
        )

    expected_versions = set(range(1, max(applied, default=0) + 1))
    if set(applied) != expected_versions:
        raise MigrationError("Database migration history has a missing version.")

    for migration in MIGRATIONS:
        if migration.version in applied:
            if applied[migration.version] != migration.name:
                raise MigrationError(
                    f"Database migration {migration.version} has an unexpected name "
                    f"({applied[migration.version]!r})."
                )
            continue
        try:
            migration.apply(connection, is_postgres)
            connection.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?,?,?)",
                (
                    migration.version,
                    migration.name,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
        except Exception as exc:
            raise MigrationError(
                f"Database migration {migration.version} ({migration.name}) failed. "
                "The migration transaction was rolled back; fix the reported issue "
                "and retry the application."
            ) from exc

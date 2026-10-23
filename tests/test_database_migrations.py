import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from app.database import LSHDatabase
from app.migrations import MigrationError


class DatabaseMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "migrations.sqlite3"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_fresh_database_records_migrations_and_reinitializes_idempotently(self):
        db = LSHDatabase(self.db_path)

        LSHDatabase(self.db_path)

        with db.connect() as connection:
            rows = connection.execute(
                "SELECT version, name FROM schema_migrations ORDER BY version"
            ).fetchall()
        self.assertEqual(
            [tuple(row) for row in rows],
            [
                (1, "create_initial_schema"),
                (2, "upgrade_legacy_columns_and_indexes"),
            ],
        )

    def test_legacy_schema_is_upgraded_without_losing_records(self):
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.executescript("""
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    password_salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    rank TEXT NOT NULL,
                    division TEXT,
                    clearance INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    active INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    created_by INTEGER
                );
                INSERT INTO users VALUES (
                    7, 'legacy-user', 'Legacy User', X'01', X'02',
                    'ESPECIALISTA', NULL, 3, 'AGENT', 1, '2025-01-01', NULL
                );
                CREATE TABLE documents (
                    id INTEGER PRIMARY KEY,
                    legacy_name TEXT,
                    title TEXT NOT NULL,
                    doc_type TEXT NOT NULL,
                    division TEXT NOT NULL,
                    clearance INTEGER NOT NULL,
                    body TEXT NOT NULL,
                    created_by INTEGER,
                    updated_by INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    deleted_at TEXT
                );
                INSERT INTO documents VALUES (
                    11, NULL, 'Legacy document', 'GENERAL', 'GENERAL',
                    1, 'preserved body', NULL, NULL, '2025-01-01', '2025-01-01', NULL
                );
            """)

        db = LSHDatabase(self.db_path)

        user = db.get_user(7)
        self.assertEqual(user["credit_grade"], "ESPECIALISTA")
        self.assertEqual(user["rank"], "ESPECIALISTA")
        with db.connect() as connection:
            document = connection.execute(
                "SELECT title, body, template_name, template_number FROM documents WHERE id=11"
            ).fetchone()
            self.assertEqual(document["title"], "Legacy document")
            self.assertEqual(document["body"], "preserved body")
            self.assertIsNone(document["template_name"])
            self.assertIsNone(document["template_number"])

    def test_newer_database_schema_is_not_modified_by_older_application(self):
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.execute("""
                CREATE TABLE schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                )
            """)
            connection.execute(
                "INSERT INTO schema_migrations VALUES(99, 'future_schema', '2025-01-01')"
            )
            connection.commit()

        with self.assertRaisesRegex(MigrationError, "newer than this application"):
            LSHDatabase(self.db_path)

        with closing(sqlite3.connect(self.db_path)) as connection:
            versions = connection.execute(
                "SELECT version FROM schema_migrations"
            ).fetchall()
        self.assertEqual(versions, [(99,)])


if __name__ == "__main__":
    unittest.main()

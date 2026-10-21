import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from database import LSHDatabase, _PostgreSQLConnection


class PostgreSQLDatabaseTests(unittest.TestCase):
    def test_database_requires_postgresql_settings_without_a_local_fallback(self):
        with self.assertRaisesRegex(ValueError, "PostgreSQL connection settings"):
            LSHDatabase()

    def test_schema_translation_uses_postgresql_types(self):
        translated = _PostgreSQLConnection._translate_schema(
            """CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash BLOB NOT NULL,
                clearance INTEGER NOT NULL
            )"""
        )

        self.assertIn("id BIGSERIAL PRIMARY KEY", translated)
        self.assertIn("password_hash BYTEA NOT NULL", translated)
        self.assertIn("clearance BIGINT NOT NULL", translated)

    def test_query_translation_maps_sqlite_syntax_and_parameters(self):
        translated = _PostgreSQLConnection._translate(
            "SELECT id FROM documents WHERE template_name=? COLLATE NOCASE "
            "AND title LIKE ? AND julianday(deleted_at) < julianday('now', '-15 days')"
        )

        self.assertIn("LOWER(template_name)=LOWER(%s)", translated)
        self.assertIn("title ILIKE %s", translated)
        self.assertIn("deleted_at::timestamptz < NOW() - INTERVAL '15 days'", translated)
        self.assertNotIn("COLLATE NOCASE", translated)

    def test_insert_ignore_becomes_postgresql_conflict_handling(self):
        translated = _PostgreSQLConnection._translate(
            "INSERT OR IGNORE INTO personnel (personnel_code) VALUES (?)"
        )

        self.assertEqual(
            translated,
            "INSERT INTO personnel (personnel_code) VALUES (%s) ON CONFLICT DO NOTHING",
        )


if __name__ == "__main__":
    unittest.main()

import unittest

from app.database import LSHDatabase, _postgres_sql


class PostgreSQLDatabaseTests(unittest.TestCase):
    def test_sql_translation_handles_schema_and_sqlite_queries(self):
        self.assertIn("SERIAL PRIMARY KEY", _postgres_sql(
            "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, password_salt BLOB)"
        ))
        self.assertEqual(
            _postgres_sql("SELECT * FROM users WHERE username=? COLLATE NOCASE"),
            "SELECT * FROM users WHERE LOWER(username)=LOWER(%s)",
        )
        self.assertEqual(
            _postgres_sql("UPDATE map_plots SET name=?, custom_color=? WHERE id=?"),
            "UPDATE map_plots SET name=%s, custom_color=%s WHERE id=%s",
        )
        self.assertEqual(
            _postgres_sql("SELECT body FROM documents WHERE title LIKE ?"),
            "SELECT body FROM documents WHERE title ILIKE %s",
        )
        self.assertIn(
            "deleted_at::timestamptz < (NOW() - INTERVAL '15 days')",
            _postgres_sql(
                "SELECT id FROM documents WHERE julianday(deleted_at) < julianday('now', '-15 days')"
            ),
        )

    def test_insert_conflict_syntax_is_translated(self):
        self.assertEqual(
            _postgres_sql("INSERT OR IGNORE INTO personnel (personnel_code) VALUES(?)"),
            "INSERT INTO personnel (personnel_code) VALUES(%s) ON CONFLICT DO NOTHING",
        )
        self.assertIn(
            "ON CONFLICT(name) DO UPDATE",
            _postgres_sql("INSERT INTO document_templates(name) VALUES(?) ON CONFLICT(name) DO UPDATE SET name=excluded.name"),
        )

    def test_a_dropped_connection_reports_itself_instead_of_an_attributeerror(self):
        # A client-side error (connection dropped) has sqlstate None: the
        # error handler crashed on None.startswith and hid the real error.
        import psycopg

        class _Raw:
            def rollback(self):
                pass

            def commit(self):
                pass

        class _Pool:
            def getconn(self):
                return _Raw()

            def putconn(self, _raw):
                pass

        db = LSHDatabase(dsn="postgresql://example.invalid/lsh", initialize=False)
        states = []
        db.connection_state_callback = states.append
        db._postgres_pool = lambda: _Pool()
        with self.assertRaises(psycopg.OperationalError):
            with db.connect():
                raise psycopg.OperationalError("server closed the connection unexpectedly")
        self.assertEqual(states, [True, False])     # "connected", then "connection lost"

    def test_postgres_database_can_be_created_without_connecting(self):
        db = LSHDatabase(dsn="postgresql://example.invalid/lsh", initialize=False)

        self.assertTrue(db.is_postgres)
        self.assertFalse(db.initialized)
        self.assertIsNone(db.db_path)


if __name__ == "__main__":
    unittest.main()

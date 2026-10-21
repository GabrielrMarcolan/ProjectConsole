import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from postgres_connection import (
    PostgreSQLConnectionError,
    check_postgresql_connection,
    connection_settings,
)


class PostgreSQLConnectionTests(unittest.TestCase):
    def test_connection_settings_default_to_tls_and_do_not_require_a_url(self):
        self.assertEqual(
            connection_settings({}),
            ("", "verify-full", ""),
        )

    def test_invalid_ssl_mode_is_rejected(self):
        for sslmode in ("unsafe", "disable", "prefer"):
            with self.subTest(sslmode=sslmode):
                with self.assertRaisesRegex(ValueError, "LSH_DATABASE_SSLMODE"):
                    connection_settings({"LSH_DATABASE_SSLMODE": sslmode})

    def test_missing_url_fails_before_attempting_to_load_driver(self):
        with self.assertRaisesRegex(ValueError, "LSH_DATABASE_URL"):
            check_postgresql_connection({})

    def test_connection_failure_does_not_disclose_the_connection_string(self):
        class FakeDriverError(Exception):
            pass

        fake_driver = SimpleNamespace(
            Error=FakeDriverError,
            connect=lambda *_args, **_kwargs: (_ for _ in ()).throw(
                FakeDriverError("connection details include a password")
            ),
        )
        dsn = "postgresql://user:sensitive-password@example.invalid/app"
        with patch.dict(sys.modules, {"psycopg": fake_driver}):
            with self.assertRaises(PostgreSQLConnectionError) as error:
                check_postgresql_connection({"LSH_DATABASE_URL": dsn})

        self.assertNotIn("sensitive-password", str(error.exception))
        self.assertIn("FakeDriverError", str(error.exception))

    def test_successful_check_returns_only_server_identity(self):
        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, _query):
                return self

            def fetchone(self):
                return ("shared_data", "lsh_app", "17.1")

        calls = []

        def connect(*args, **kwargs):
            calls.append((args, kwargs))
            return FakeConnection()

        fake_driver = SimpleNamespace(Error=Exception, connect=connect)
        with patch.dict(sys.modules, {"psycopg": fake_driver}):
            info = check_postgresql_connection(
                {"LSH_DATABASE_URL": "postgresql://example.invalid/shared_data"}
            )

        self.assertEqual(
            (info.database, info.username, info.server_version),
            ("shared_data", "lsh_app", "17.1"),
        )
        self.assertEqual(calls[0][1]["sslmode"], "verify-full")
        self.assertEqual(calls[0][1]["connect_timeout"], 5)


if __name__ == "__main__":
    unittest.main()

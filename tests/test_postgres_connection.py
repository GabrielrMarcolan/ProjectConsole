import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from postgres_connection import (
    DEFAULT_CONNECTION_SETTINGS,
    default_connection_settings,
    PostgreSQLConnectionError,
    _connection_error_detail,
    check_postgresql_connection,
    connection_settings,
    install_root_certificate,
    is_allowed_without_database,
    load_app_preferences,
    save_connection_settings,
    save_app_preferences,
    postgresql_tcp_diagnostic,
)


class PostgreSQLConnectionTests(unittest.TestCase):
    def test_setup_defaults_include_only_non_secret_connection_fields(self):
        import channel
        with patch.object(channel, "CHANNEL", "stable"):
            stable_defaults = default_connection_settings()
        self.assertEqual(stable_defaults, {
            "host": "cloudhost.tail138cf8.ts.net",
            "port": "5432",
            "database": "lsh_data_bank",
            "username": "lsh_app",
            "sslmode": "verify-full",
        })
        self.assertNotIn("password", DEFAULT_CONNECTION_SETTINGS)

    def test_custom_theme_preferences_round_trip_and_ignore_invalid_palettes(self):
        theme = {
            "bg": "#101010", "panel": "#202020", "accent": "#55ffaa",
            "text": "#ffffff", "muted": "#aaaaaa", "line": "#444444",
            "button": "#303030",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preferences.json"
            with patch("postgres_connection._preferences_path", return_value=path):
                save_app_preferences(
                    custom_themes={"My Theme": theme},
                    crt_palette="My Theme",
                )
                preferences = load_app_preferences()
                self.assertEqual(preferences["custom_themes"], {"My Theme": theme})
                self.assertEqual(preferences["crt_palette"], "My Theme")
                self.assertEqual(preferences["crt_intensity"], 100)
                self.assertEqual(
                    (preferences["crt_grain"], preferences["crt_vignette"],
                     preferences["crt_chroma"], preferences["crt_scanlines"],
                     preferences["crt_scanline_thickness"], preferences["crt_text_chroma"]),
                    (40, 50, 25, 45, 1, 0),
                )

                save_app_preferences(
                    crt_intensity=145, crt_grain=78,
                    crt_vignette=61, crt_chroma=42, crt_scanlines=88,
                    crt_scanline_thickness=3, crt_text_chroma=64,
                )
                preferences = load_app_preferences()
                self.assertEqual(preferences["crt_intensity"], 145)
                self.assertEqual(
                    (preferences["crt_grain"], preferences["crt_vignette"],
                     preferences["crt_chroma"], preferences["crt_scanlines"],
                     preferences["crt_scanline_thickness"], preferences["crt_text_chroma"]),
                    (78, 61, 42, 88, 3, 64),
                )

                path.write_text(json.dumps({
                    "custom_themes": {"Bad": {**theme, "accent": "not-a-color"}},
                    "crt_palette": "Bad",
                    "crt_intensity": 999,
                    "crt_grain": -5,
                    "crt_vignette": "bad",
                    "crt_chroma": 300,
                    "crt_scanlines": -10,
                    "crt_scanline_thickness": 8,
                    "crt_text_chroma": -10,
                }), encoding="utf-8")
                preferences = load_app_preferences()
                self.assertEqual(preferences["custom_themes"], {})
                self.assertEqual(preferences["crt_palette"], "Classic Green")
                self.assertEqual(preferences["crt_intensity"], 160)
                self.assertEqual(
                    (preferences["crt_grain"], preferences["crt_vignette"],
                     preferences["crt_chroma"], preferences["crt_scanlines"],
                     preferences["crt_scanline_thickness"], preferences["crt_text_chroma"]),
                    (0, 50, 100, 0, 3, 0),
                )

    def test_tailscale_tcp_check_pings_peer_and_retries_once(self):
        class FakeSocket:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
        with patch("postgres_connection.socket.create_connection", side_effect=[TimeoutError(), FakeSocket()]), \
             patch("postgres_connection._wake_tailscale_peer", return_value=True) as wake:
            self.assertEqual(postgresql_tcp_diagnostic("cloudhost.tail138cf8.ts.net", 5432, timeout=1), "")
        wake.assert_called_once_with("cloudhost.tail138cf8.ts.net")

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

    def test_only_database_status_connect_and_exit_are_allowed_offline(self):
        for command in ("DATABASE", "DATABASE STATUS", "DATABASE CONNECT", "EXIT"):
            with self.subTest(command=command):
                self.assertTrue(is_allowed_without_database(command))
        for command in ("HELP", "LOGIN", "STATUS", "DATABASE SETUP", "EXIT now"):
            with self.subTest(command=command):
                self.assertFalse(is_allowed_without_database(command))

    def test_tls_errors_explain_hostname_ca_and_missing_file_separately(self):
        hostname = _connection_error_detail(
            'server certificate for "cloudhost.tail138cf8.ts.net" does not match host name "100.70.152.76"'
        )
        missing_root = _connection_error_detail("could not open root certificate file")
        untrusted_root = _connection_error_detail("certificate verify failed: unable to get local issuer certificate")

        self.assertIn("Tailscale IP", hostname)
        self.assertIn("LSH-Setup.exe", missing_root)
        self.assertIn("matching root certificate", untrusted_root)
        self.assertIn(
            r"C:\certs\root.crt",
            _connection_error_detail("could not open root certificate file", r"C:\certs\root.crt"),
        )

    def test_password_authentication_failure_has_actionable_diagnostic(self):
        error = RuntimeError("credential rejected")
        error.sqlstate = "28P01"

        self.assertIn("Update the saved connection password", _connection_error_detail(error))

    def test_schema_permission_failure_is_not_reported_as_a_server_outage(self):
        error = RuntimeError("permission denied")
        error.sqlstate = "42501"

        detail = _connection_error_detail(error)

        self.assertIn("accepted the connection", detail)
        self.assertIn("USAGE/CREATE", detail)

    def test_missing_saved_certificate_path_falls_back_to_bundled_certificate(self):
        bundled_path = r"C:\Users\test\AppData\Local\LSHDataBank\root.crt"
        with (
            patch(
                "postgres_connection.saved_connection_settings",
                return_value=("postgresql://example.invalid/shared", "verify-full", r"C:\old\root.crt"),
            ),
            patch("postgres_connection.install_root_certificate", return_value=bundled_path),
            patch.dict(os.environ, {"LSH_DATABASE_URL": "", "LSH_DATABASE_SSLROOTCERT": ""}),
        ):
            settings = connection_settings()

        self.assertEqual(settings, (
            "postgresql://example.invalid/shared",
            "verify-full",
            bundled_path,
        ))

    def test_installer_placed_certificate_is_used_when_bundle_is_absent(self):
        with tempfile.TemporaryDirectory() as directory:
            settings_path = Path(directory) / "postgresql.json"
            cert_path = settings_path.parent / "root.crt"
            cert_path.write_text("installed CA bundle", encoding="ascii")
            with (
                patch("postgres_connection.bundled_root_certificate", return_value=None),
                patch("postgres_connection._settings_path", return_value=settings_path),
                patch("postgres_connection.ssl.create_default_context"),
            ):
                installed = install_root_certificate()

        self.assertEqual(installed, str(cert_path))

    def test_invalid_explicit_certificate_path_fails_with_path_in_diagnostic(self):
        with tempfile.TemporaryDirectory() as directory:
            invalid_ca = Path(directory) / "root.crt"
            invalid_ca.write_text("not a PEM certificate", encoding="ascii")
            with self.assertRaises(ValueError) as error:
                check_postgresql_connection({
                    "LSH_DATABASE_URL": "postgresql://example.invalid/shared",
                    "LSH_DATABASE_SSLROOTCERT": str(invalid_ca),
                })
        self.assertIn(str(invalid_ca), str(error.exception))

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
            last_query = ""

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, query):
                self.last_query = query
                return self

            def fetchone(self):
                if "has_schema_privilege" in self.last_query:
                    return (True,)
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

    def test_saved_settings_keep_password_out_of_the_config_file(self):
        credentials = {}
        fake_keyring = SimpleNamespace(
            set_password=lambda service, username, password: credentials.__setitem__(
                (service, username), password
            ),
            get_password=lambda service, username: credentials.get((service, username)),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "postgresql.json"
            with (
                patch("postgres_connection._settings_path", return_value=path),
                patch.dict(sys.modules, {"keyring": fake_keyring}),
                patch.dict(os.environ, {"LSH_DATABASE_URL": ""}),
            ):
                save_connection_settings(
                    "db.example.local", 5432, "shared", "lsh@app",
                    "secret-value", "verify-full",
                )
                stored = json.loads(path.read_text(encoding="utf-8"))
                config_text = path.read_text(encoding="utf-8")
                dsn, sslmode, _sslrootcert = connection_settings()

        self.assertNotIn("secret-value", config_text)
        self.assertEqual(sslmode, "verify-full")
        self.assertIn("lsh%40app:secret-value@", dsn)
        self.assertEqual(stored["database"], "shared")

    def test_unticking_remember_forgets_the_previous_account_on_a_shared_pc(self):
        # Alice was remembered; Bob logged in on the same PC unticked. Deleting
        # Bob's (never stored) password failed and skipped Alice's: her
        # password stayed in Credential Manager.
        import postgres_connection

        class KeyringError(Exception):
            pass

        class PasswordDeleteError(KeyringError):
            pass

        credentials = {}

        def delete_password(service, username):
            if (service, username) not in credentials:
                raise PasswordDeleteError("not found")
            del credentials[(service, username)]

        fake_keyring = SimpleNamespace(
            set_password=lambda service, username, password: credentials.__setitem__((service, username), password),
            get_password=lambda service, username: credentials.get((service, username)),
            delete_password=delete_password,
            errors=SimpleNamespace(KeyringError=KeyringError, PasswordDeleteError=PasswordDeleteError),
        )
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch("postgres_connection._preferences_path", return_value=Path(directory) / "prefs.json"),
                patch.dict(sys.modules, {"keyring": fake_keyring}),
            ):
                postgres_connection.save_remembered_login("Alice", "alice-password-1", True)
                self.assertEqual(postgres_connection.remembered_login(), ("Alice", "alice-password-1"))
                postgres_connection.save_remembered_login("alice", "alice-password-1", True)   # other case
                self.assertEqual(postgres_connection.remembered_login(), ("alice", "alice-password-1"))
                postgres_connection.save_remembered_login("bob", "bob-password-12", False)
                self.assertIsNone(postgres_connection.remembered_login())
        self.assertEqual(credentials, {})          # nothing of Alice's is left behind

    def test_root_certificate_is_copied_but_connection_uses_bundled_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundled = root / "bundle" / "root.crt"
            bundled.parent.mkdir()
            bundled.write_text("test root certificate", encoding="ascii")
            destination = root / "data" / "postgresql.json"
            with (
                patch("postgres_connection.bundled_root_certificate", return_value=bundled),
                patch("postgres_connection._settings_path", return_value=destination),
                patch("postgres_connection.ssl.create_default_context"),
            ):
                installed = Path(install_root_certificate())
                copied_contents = installed.read_text(encoding="ascii")

        self.assertEqual(installed, bundled)
        self.assertEqual(copied_contents, "test root certificate")

    def test_saved_installer_path_is_replaced_with_current_bundled_path(self):
        with tempfile.TemporaryDirectory() as directory:
            settings_path = Path(directory) / "postgresql.json"
            installed_path = settings_path.parent / "root.crt"
            bundled_path = Path(directory) / "bundle" / "root.crt"
            bundled_path.parent.mkdir()
            bundled_path.write_text("CA bundle", encoding="ascii")
            installed_path.write_text("CA bundle", encoding="ascii")
            with (
                patch(
                    "postgres_connection.saved_connection_settings",
                    return_value=(
                        "postgresql://example.invalid/shared",
                        "verify-full",
                        str(installed_path),
                    ),
                ),
                patch("postgres_connection.bundled_root_certificate", return_value=bundled_path),
                patch("postgres_connection._settings_path", return_value=settings_path),
                patch("postgres_connection.ssl.create_default_context"),
                patch.dict(os.environ, {"LSH_DATABASE_URL": "", "LSH_DATABASE_SSLROOTCERT": ""}),
            ):
                dsn, sslmode, sslrootcert = connection_settings()

        self.assertEqual(dsn, "postgresql://example.invalid/shared")
        self.assertEqual(sslmode, "verify-full")
        self.assertEqual(sslrootcert, str(bundled_path))


if __name__ == "__main__":
    unittest.main()

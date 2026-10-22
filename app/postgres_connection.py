"""PostgreSQL connection checks for the future shared database backend."""

import os
import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote


KEYRING_SERVICE = "LSH DATA BANK PostgreSQL"


def _settings_path():
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "LSHDataBank" / "postgresql.json"


def saved_connection_settings():
    path = _settings_path()
    if not path.is_file():
        return None
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
        required = ("host", "port", "database", "username")
        if any(not str(settings.get(key, "")).strip() for key in required):
            raise ValueError("Saved PostgreSQL settings are incomplete.")
        import keyring

        password = keyring.get_password(KEYRING_SERVICE, settings["username"])
        if password is None:
            raise ValueError("The saved PostgreSQL password is missing from Windows Credential Manager.")
        dsn = (
            f"postgresql://{quote(settings['username'], safe='')}:"
            f"{quote(password, safe='')}@{settings['host']}:{int(settings['port'])}/"
            f"{quote(settings['database'], safe='')}"
        )
        return dsn, settings.get("sslmode", "verify-full"), settings.get("sslrootcert", "")
    except ImportError as exc:
        raise ValueError("Credential Manager support is missing; reinstall the LSH application.") from exc
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError("Saved PostgreSQL settings could not be read.") from exc


def save_connection_settings(host, port, database, username, password, sslmode, sslrootcert=""):
    host = str(host).strip()
    database = str(database).strip()
    username = str(username).strip()
    port = int(port)
    if not host or not database or not username or not password:
        raise ValueError("Host, database, username, and password are required.")
    if not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535.")
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    settings = {
        "host": host,
        "port": port,
        "database": database,
        "username": username,
        "sslmode": sslmode,
        "sslrootcert": str(sslrootcert).strip(),
    }
    import keyring

    keyring.set_password(KEYRING_SERVICE, username, password)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(settings, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


class PostgreSQLConnectionError(RuntimeError):
    """Raised when the configured PostgreSQL connection cannot be checked."""


def is_allowed_without_database(command):
    parts = command.strip().split(maxsplit=1)
    if not parts:
        return False
    action = parts[0].upper()
    if action == "EXIT":
        return len(parts) == 1
    if action != "DATABASE":
        return False
    option = parts[1].strip().upper() if len(parts) > 1 else "STATUS"
    return option in ("STATUS", "CONNECT")


@dataclass(frozen=True)
class PostgreSQLConnectionInfo:
    database: str
    username: str
    server_version: str


def connection_settings(environ=None):
    if environ is None:
        environ = os.environ
        dsn = environ.get("LSH_DATABASE_URL", "").strip()
        if not dsn:
            saved = saved_connection_settings()
            if saved:
                dsn, saved_sslmode, saved_sslrootcert = saved
                sslmode = environ.get("LSH_DATABASE_SSLMODE", saved_sslmode).strip().lower()
                sslrootcert = environ.get("LSH_DATABASE_SSLROOTCERT", saved_sslrootcert).strip()
                allowed_sslmodes = {"require", "verify-ca", "verify-full"}
                if sslmode not in allowed_sslmodes:
                    raise ValueError(
                        "LSH_DATABASE_SSLMODE must be one of: " + ", ".join(sorted(allowed_sslmodes))
                    )
                return dsn, sslmode, sslrootcert
    else:
        dsn = environ.get("LSH_DATABASE_URL", "").strip()
    sslmode = environ.get("LSH_DATABASE_SSLMODE", "verify-full").strip().lower()
    sslrootcert = environ.get("LSH_DATABASE_SSLROOTCERT", "").strip()
    allowed_sslmodes = {"require", "verify-ca", "verify-full"}
    if sslmode not in allowed_sslmodes:
        raise ValueError(
            "LSH_DATABASE_SSLMODE must be one of: " + ", ".join(sorted(allowed_sslmodes))
        )
    return dsn, sslmode, sslrootcert


def check_postgresql_connection(environ=None, timeout=5):
    dsn, sslmode, sslrootcert = connection_settings(environ)
    if not dsn:
        raise ValueError("Set LSH_DATABASE_URL before testing a PostgreSQL connection.")

    try:
        import psycopg
    except ImportError as exc:
        raise PostgreSQLConnectionError(
            "The PostgreSQL driver is missing. Install dependencies from requirements.txt."
        ) from exc

    try:
        options = {
            "connect_timeout": timeout,
            "sslmode": sslmode,
            "application_name": "LSH Data Bank",
        }
        if sslrootcert:
            options["sslrootcert"] = sslrootcert
        with psycopg.connect(dsn, **options) as connection:
            row = connection.execute(
                """SELECT current_database(), current_user,
                          current_setting('server_version')"""
            ).fetchone()
    except psycopg.Error as exc:
        raise PostgreSQLConnectionError(
            f"PostgreSQL connection failed ({type(exc).__name__})."
        ) from exc

    return PostgreSQLConnectionInfo(
        database=str(row[0]),
        username=str(row[1]),
        server_version=str(row[2]),
    )

"""PostgreSQL connectivity checks and configuration validation."""

import os
from dataclasses import dataclass


class PostgreSQLConnectionError(RuntimeError):
    """Raised when the configured PostgreSQL connection cannot be checked."""


@dataclass(frozen=True)
class PostgreSQLConnectionInfo:
    database: str
    username: str
    server_version: str


def connection_settings(environ=None):
    environ = os.environ if environ is None else environ
    dsn = environ.get("LSH_DATABASE_URL", "").strip()
    sslmode = environ.get("LSH_DATABASE_SSLMODE", "verify-full").strip().lower()
    sslrootcert = environ.get("LSH_DATABASE_SSLROOTCERT", "").strip()
    allowed_sslmodes = {"require", "verify-ca", "verify-full"}
    if sslmode not in allowed_sslmodes:
        raise ValueError(
            "LSH_DATABASE_SSLMODE must be one of: " + ", ".join(sorted(allowed_sslmodes))
        )
    return dsn, sslmode, sslrootcert


def check_postgresql_connection(environ=None, timeout=5, *, config=None, password=None):
    if config is None:
        dsn, sslmode, sslrootcert = connection_settings(environ)
        if not dsn:
            raise ValueError("Set LSH_DATABASE_URL or run SETUP before testing a PostgreSQL connection.")
    else:
        dsn = ""
        sslmode = str(config.get("sslmode", "verify-full")).strip().lower()
        sslrootcert = ""
        try:
            port = int(config["port"])
            host = str(config["host"]).strip()
            database = str(config["database"]).strip()
            username = str(config["username"]).strip()
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Saved PostgreSQL settings are incomplete. Run SETUP again.") from exc
        if not host or not database or not username or not 1 <= port <= 65535:
            raise ValueError("Saved PostgreSQL settings are invalid. Run SETUP again.")
        if not password:
            raise ValueError("No saved PostgreSQL password was found. Run SETUP again.")

    try:
        import psycopg
    except ImportError as exc:
        raise PostgreSQLConnectionError(
            "The PostgreSQL driver is missing. Install dependencies from requirements.txt."
        ) from exc

    if config is not None:
        try:
            import certifi
        except ImportError as exc:
            raise PostgreSQLConnectionError(
                "The CA bundle dependency is missing. Install dependencies from requirements.txt."
            ) from exc

    if sslmode not in {"require", "verify-ca", "verify-full"}:
        raise ValueError("PostgreSQL SSL mode must be require, verify-ca, or verify-full.")

    try:
        options = {
            "connect_timeout": timeout,
            "sslmode": sslmode,
            "application_name": "LSH Data Bank",
        }
        if config is not None:
            options.update(
                host=host,
                port=port,
                dbname=database,
                user=username,
                password=password,
                sslrootcert=certifi.where(),
            )
        elif sslrootcert:
            options["sslrootcert"] = sslrootcert
        connection_context = (
            psycopg.connect(dsn, **options)
            if config is None
            else psycopg.connect(**options)
        )
        with connection_context as connection:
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

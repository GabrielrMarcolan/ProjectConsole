"""PostgreSQL connection checks for the future shared database backend."""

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

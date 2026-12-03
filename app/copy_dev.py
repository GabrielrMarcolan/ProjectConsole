"""11.0.0: COPY A DATABASE INTO DEV.

The dev build takes one read-only snapshot of a database it may only read
(e.g. the players' live one: the GM's login is checked there, nothing is
written) and turns it into a new database on this PC's LSH host, stamped
"dev", brought up to this build's schema. Unlike the 🧪 TEST COPY (a local
SQLite file), the copy is a real PostgreSQL game other PCs can join. A
copy that fails half-way is removed again (database, login, list entry).
"""
from __future__ import annotations

import os
import tempfile
from urllib.parse import quote

try:
    from . import channel, db_registry, hosting, invites, systems
    from .database import LSHDatabase, is_admin_role
    from .migrations import apply_migrations, current_version
    from .test_copy import SKIPPED_TABLES
except ImportError:
    import channel
    import db_registry
    import hosting
    import invites
    import systems
    from database import LSHDatabase, is_admin_role
    from migrations import apply_migrations, current_version
    from test_copy import SKIPPED_TABLES

INTEGER_TYPES = {"integer", "bigint", "smallint"}


def _source_tables(con, is_postgres):
    if is_postgres:
        rows = con.execute("SELECT table_name AS name FROM information_schema.tables "
                           "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'").fetchall()
    else:
        rows = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
    return sorted(str(row["name"]) for row in rows)


def _value(value):
    return bytes(value) if isinstance(value, memoryview) else value


def _copy_rows(scon, source_is_postgres, admin, say):
    """Every table's rows from the source connection into the target (a
    superuser connection with foreign keys off); serial ids continue after
    the copied ones."""
    wanted = {row[0] for row in admin.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
        "AND table_type = 'BASE TABLE'").fetchall()}
    for table in _source_tables(scon, source_is_postgres):
        if table in SKIPPED_TABLES or table == "schema_migrations" or table not in wanted:
            continue
        types = {row[0]: row[1] for row in admin.execute(
            "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema='public' "
            "AND table_name=%s ORDER BY ordinal_position", (table,)).fetchall()}
        rows = scon.execute(f'SELECT * FROM "{table}"').fetchall()
        admin.execute(f'DELETE FROM "{table}"')         # (rows the migrations seeded)
        if rows:
            present = [column for column in types if column in rows[0].keys()]
            names = ",".join(f'"{column}"' for column in present)
            marks = ",".join("%s" for _ in present)
            with admin.cursor() as cursor:
                cursor.executemany(f'INSERT INTO "{table}"({names}) VALUES({marks})',
                                   [tuple(_value(row[column]) for column in present) for row in rows])
        if types.get("id") in INTEGER_TYPES:               # (lsh_instance's id is text: no sequence)
            admin.execute(f"SELECT setval(pg_get_serial_sequence(%s, 'id'), "
                          f'COALESCE((SELECT MAX(id) FROM "{table}"), 1), '
                          f'(SELECT MAX(id) FROM "{table}") IS NOT NULL)', (table,))
        say(f"COPY INTO DEV // {table}: {len(rows)}")


def copy_into_dev(source, gm_username, gm_password, display_name, server=None, progress=None):
    """Copy ``source`` (an LSHDatabase, never written) into a new hosted
    dev database. Returns its saved db_registry entry."""
    if not channel.is_dev():
        raise PermissionError("Only the dev build copies databases into dev.")
    say = progress or (lambda text: None)
    gm = source.authenticate(gm_username, gm_password)
    if not gm or not is_admin_role(gm.get("role")):
        raise PermissionError("Only the GM copies a database: sign in with the GM's login of that database.")
    server = server or hosting.HostServer()
    if not server.initialized():
        server.init(hosting.DEFAULT_PORT, "local")
    server.start()
    system = systems.system_of(source).key            # (the copy stays the source's game system)
    made = server.create_database(display_name, system)
    cert_pem = server.certificate_pem()
    handle, cert_file = tempfile.mkstemp(prefix="lsh-copy-", suffix=".crt")
    with os.fdopen(handle, "w", encoding="ascii") as file:
        file.write(cert_pem)
    port = server.config().port
    dsn = (f"postgresql://{quote(made['role'], safe='')}:{quote(made['password'], safe='')}"
           f"@127.0.0.1:{port}/{quote(made['database'], safe='')}")
    target = LSHDatabase(dsn=dsn, sslmode="verify-ca", sslrootcert=cert_file, initialize=False)
    try:
        with source.connect() as scon:
            if source.is_postgres:                       # (one consistent, read-only snapshot)
                scon.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            version = current_version(scon)
            say(f"COPY INTO DEV // building the tables (version {version})")
            with target.connect() as tcon:                # (as the game's own role: it owns the tables)
                apply_migrations(tcon, True, up_to=version)
            with server.admin_connect(made["database"]) as admin:
                admin.execute("SET session_replication_role = replica")   # (foreign keys off: superuser)
                _copy_rows(scon, source.is_postgres, admin, say)
                admin.execute("SET session_replication_role = DEFAULT")
        say("COPY INTO DEV // updating the copy to this version")
        with target.connect() as tcon:
            apply_migrations(tcon, True)
            tcon.execute("UPDATE lsh_instance SET created_by_channel=?, name=?, system=?",
                         ("dev", made["name"], system))
        target.close()
        entry = db_registry.save_entry({
            "name": made["name"], "system": system, "host": "127.0.0.1", "port": port,
            "database": made["database"], "username": made["role"], "sslmode": "verify-ca", "cert_file": "",
            "fingerprint": invites.fingerprint(invites.pem_to_der(cert_pem)), "kind": "hosted"}, made["password"])
        return db_registry.update_entry(entry["id"],
                                        cert_file=db_registry.write_certificate(entry["id"], cert_pem))
    except BaseException:
        target.close()
        try:
            server.drop_database(made["database"])       # (nothing half-made stays behind)
        except Exception:
            pass
        raise
    finally:
        try:
            os.unlink(cert_file)
        except OSError:
            pass

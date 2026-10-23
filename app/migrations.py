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


def _create_operations_schema(connection, _is_postgres):
    statements = (
        """CREATE TABLE IF NOT EXISTS map_plots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            polygon_json TEXT NOT NULL,
            owner TEXT NOT NULL DEFAULT 'NEUTRAL'
                CHECK(owner IN ('NEUTRAL','LSH','ENEMY','GOVERNMENT')),
            created_by INTEGER,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(created_by) REFERENCES users(id)
        )""",
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_map_plots_name_lower
           ON map_plots(LOWER(name))""",
        """CREATE TABLE IF NOT EXISTS map_missions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plot_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            danger TEXT NOT NULL,
            threats TEXT NOT NULL DEFAULT '',
            recommended_team TEXT NOT NULL DEFAULT '',
            intel TEXT NOT NULL DEFAULT '',
            rewards TEXT NOT NULL DEFAULT '',
            relocation_risk TEXT NOT NULL,
            recon_count INTEGER NOT NULL DEFAULT 0,
            active INTEGER NOT NULL DEFAULT 1,
            created_by INTEGER,
            created_at TEXT NOT NULL,
            relocated_at TEXT,
            FOREIGN KEY(plot_id) REFERENCES map_plots(id),
            FOREIGN KEY(created_by) REFERENCES users(id)
        )""",
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_map_missions_one_active_per_plot
           ON map_missions(plot_id) WHERE active=1""",
        """CREATE TABLE IF NOT EXISTS operations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ACTIVE'
                CHECK(status IN ('ACTIVE','CLOSED')),
            created_by INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            closed_at TEXT,
            FOREIGN KEY(created_by) REFERENCES users(id)
        )""",
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_operations_one_active
           ON operations(status) WHERE status='ACTIVE'""",
        """CREATE TABLE IF NOT EXISTS operation_attendees (
            operation_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            points_awarded INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY(operation_id, user_id),
            FOREIGN KEY(operation_id) REFERENCES operations(id),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS map_plot_intel (
            plot_id INTEGER PRIMARY KEY,
            owner_at_recon TEXT NOT NULL
                CHECK(owner_at_recon IN ('ENEMY','GOVERNMENT')),
            discovered_by INTEGER NOT NULL,
            operation_id INTEGER NOT NULL,
            discovered_at TEXT NOT NULL,
            FOREIGN KEY(plot_id) REFERENCES map_plots(id),
            FOREIGN KEY(discovered_by) REFERENCES users(id),
            FOREIGN KEY(operation_id) REFERENCES operations(id)
        )""",
        """CREATE TABLE IF NOT EXISTS operation_points (
            user_id INTEGER PRIMARY KEY,
            balance INTEGER NOT NULL DEFAULT 0 CHECK(balance >= 0),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS operation_actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            plot_id INTEGER,
            mission_id INTEGER,
            action TEXT NOT NULL,
            points_spent INTEGER NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(operation_id) REFERENCES operations(id),
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(plot_id) REFERENCES map_plots(id),
            FOREIGN KEY(mission_id) REFERENCES map_missions(id)
        )""",
        """CREATE TABLE IF NOT EXISTS operation_settings (
            key TEXT PRIMARY KEY,
            value INTEGER NOT NULL CHECK(value >= 0)
        )""",
    )
    for statement in statements:
        connection.execute(statement)
    for key, value in (
        ("auto_recon_cost", 1),
        ("manual_recon_cost", 2),
        ("defend_cost", 1),
        ("conquer_cost", 2),
        ("relocation_base_chance", 5),
        ("relocation_chance_per_recon", 5),
    ):
        connection.execute(
            "INSERT INTO operation_settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO NOTHING",
            (key, value),
        )


def _upgrade_operations_schema(connection, is_postgres):
    additions = {
        "map_plots": {
            "custom_color": "TEXT",
        },
        "map_missions": {
            "last_relocation_operation_id": "INTEGER",
            "last_auto_recon_operation_id": "INTEGER",
        },
        "map_plot_intel": {
            "visible_from_operation_id": "INTEGER NOT NULL DEFAULT 0",
        },
        "operations": {
            "auto_mission_id": "INTEGER",
        },
    }
    for table, columns in additions.items():
        if is_postgres:
            existing = {
                row["column_name"] for row in connection.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema=current_schema() AND table_name=?",
                    (table,),
                ).fetchall()
            }
        else:
            existing = {
                row[1] for row in connection.execute(
                    f"PRAGMA table_info({table})"
                ).fetchall()
            }
        for column, declaration in columns.items():
            if column not in existing:
                connection.execute(
                    f"ALTER TABLE {table} ADD COLUMN {column} {declaration}"
                )
    connection.execute(
        "UPDATE map_missions SET relocation_risk='LOW' WHERE active=1"
    )

    connection.execute("""
        CREATE TABLE IF NOT EXISTS operation_mission_reports (
            operation_id INTEGER NOT NULL,
            mission_id INTEGER NOT NULL,
            recon_type TEXT NOT NULL CHECK(recon_type IN ('SYSTEM','AUTO','MANUAL')),
            discovered_by INTEGER,
            PRIMARY KEY(operation_id, mission_id, recon_type),
            FOREIGN KEY(operation_id) REFERENCES operations(id),
            FOREIGN KEY(mission_id) REFERENCES map_missions(id),
            FOREIGN KEY(discovered_by) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS map_mission_intel (
            mission_id INTEGER NOT NULL,
            discovered_operation_id INTEGER NOT NULL,
            visible_from_operation_id INTEGER NOT NULL,
            recon_type TEXT NOT NULL CHECK(recon_type IN ('AUTO','MANUAL')),
            discovered_by INTEGER NOT NULL,
            PRIMARY KEY(mission_id, discovered_operation_id),
            FOREIGN KEY(mission_id) REFERENCES map_missions(id),
            FOREIGN KEY(discovered_operation_id) REFERENCES operations(id),
            FOREIGN KEY(discovered_by) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS operation_npcs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            created_by INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(created_by) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS operation_npc_points (
            npc_id INTEGER PRIMARY KEY,
            balance INTEGER NOT NULL DEFAULT 0 CHECK(balance >= 0),
            FOREIGN KEY(npc_id) REFERENCES operation_npcs(id)
        )
    """)
    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_operation_npcs_name_lower "
        "ON operation_npcs(LOWER(name))"
    )
    for key, value in (
        ("relocation_low_chance", 10),
        ("relocation_medium_chance", 35),
        ("relocation_high_chance", 75),
    ):
        connection.execute(
            "INSERT INTO operation_settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO NOTHING",
            (key, value),
        )


def _add_squads_messaging_and_interventions(connection, _is_postgres):
    connection.execute(
        "ALTER TABLE operations ADD COLUMN leader_id INTEGER REFERENCES users(id)"
    )
    connection.execute("""
        CREATE TABLE IF NOT EXISTS government_interventions (
            operation_id INTEGER NOT NULL,
            plot_id INTEGER NOT NULL,
            PRIMARY KEY(operation_id, plot_id),
            FOREIGN KEY(operation_id) REFERENCES operations(id),
            FOREIGN KEY(plot_id) REFERENCES map_plots(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS operation_squads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            created_by INTEGER NOT NULL,
            leader_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(created_by) REFERENCES users(id),
            FOREIGN KEY(leader_id) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS operation_squad_members (
            squad_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            joined_at TEXT NOT NULL,
            PRIMARY KEY(squad_id, user_id),
            FOREIGN KEY(squad_id) REFERENCES operation_squads(id),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS squad_join_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            squad_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            request_text TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING'
                CHECK(status IN ('PENDING','APPROVED','REJECTED')),
            created_at TEXT NOT NULL,
            FOREIGN KEY(squad_id) REFERENCES operation_squads(id),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS operation_join_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            request_text TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING'
                CHECK(status IN ('PENDING','APPROVED','REJECTED')),
            created_at TEXT NOT NULL,
            FOREIGN KEY(operation_id) REFERENCES operations(id),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS operation_plot_adjacency (
            plot_id INTEGER NOT NULL,
            adjacent_plot_id INTEGER NOT NULL,
            PRIMARY KEY(plot_id, adjacent_plot_id),
            CHECK(plot_id <> adjacent_plot_id),
            FOREIGN KEY(plot_id) REFERENCES map_plots(id),
            FOREIGN KEY(adjacent_plot_id) REFERENCES map_plots(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS operation_saved_colors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            hex_color TEXT NOT NULL,
            created_by INTEGER NOT NULL,
            FOREIGN KEY(created_by) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS operation_mission_bank (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            danger TEXT NOT NULL,
            threats TEXT NOT NULL DEFAULT '',
            recommended_team TEXT NOT NULL DEFAULT '',
            intel TEXT NOT NULL DEFAULT '',
            rewards TEXT NOT NULL DEFAULT '',
            created_by INTEGER,
            created_at TEXT NOT NULL,
            FOREIGN KEY(created_by) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS message_conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_type TEXT NOT NULL
                CHECK(conversation_type IN ('DM','SQUAD','GROUP')),
            name TEXT,
            squad_id INTEGER,
            created_by INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(created_by) REFERENCES users(id),
            FOREIGN KEY(squad_id) REFERENCES operation_squads(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS conversation_members (
            conversation_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            joined_at TEXT NOT NULL,
            PRIMARY KEY(conversation_id, user_id),
            FOREIGN KEY(conversation_id) REFERENCES message_conversations(id),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS user_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL,
            sender_id INTEGER NOT NULL,
            message_text TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(conversation_id) REFERENCES message_conversations(id),
            FOREIGN KEY(sender_id) REFERENCES users(id)
        )
    """)
    for key, value in (("government_interventions_per_operation", 5),):
        connection.execute(
            "INSERT INTO operation_settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO NOTHING",
            (key, value),
        )

def _add_mission_resolution_and_message_retention(connection, _is_postgres):
    if _is_postgres:
        mission_columns = {
            row["column_name"] for row in connection.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema=current_schema() AND table_name='map_missions'"
            ).fetchall()
        }
    else:
        mission_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(map_missions)").fetchall()
        }
    for column, declaration in (
        ("completed_at", "TEXT"),
        ("completed_by", "INTEGER REFERENCES users(id)"),
        ("extracted_at", "TEXT"),
        ("extracted_by", "INTEGER REFERENCES users(id)"),
    ):
        if column not in mission_columns:
            connection.execute(
                f"ALTER TABLE map_missions ADD COLUMN {column} {declaration}"
            )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_user_messages_created_at ON user_messages(created_at)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_user_messages_conversation_id ON user_messages(conversation_id,id)"
    )
    connection.execute(
        "INSERT INTO operation_settings(key,value) VALUES('extraction_cost',1) "
        "ON CONFLICT(key) DO NOTHING"
    )
    connection.execute(
        "UPDATE operation_settings SET value=1 WHERE key='conquer_cost' AND value=2"
    )


MIGRATIONS = (
    Migration(1, "create_initial_schema", _create_initial_schema),
    Migration(
        2,
        "upgrade_legacy_columns_and_indexes",
        _upgrade_existing_schema,
    ),
    Migration(3, "create_operations_map", _create_operations_schema),
    Migration(4, "upgrade_operation_rules_and_admin_tools", _upgrade_operations_schema),
    Migration(5, "add_squads_messages_and_interventions", _add_squads_messaging_and_interventions),
    Migration(6, "add_mission_resolution_and_message_retention", _add_mission_resolution_and_message_retention),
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

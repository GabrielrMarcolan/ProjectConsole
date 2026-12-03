"""Versioned, transactional database schema migrations."""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

try:
    from . import channel
except ImportError:
    import channel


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
        ("manual_recon_cost", 1),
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


def _expand_mission_bank_schema(connection, is_postgres):
    """Add the structured fields used by the richer Mission Bank authoring flow."""
    tables = {
        "operation_mission_bank": {"relocation_risk": "TEXT NOT NULL DEFAULT 'LOW'",
                                   "inferential_report": "TEXT NOT NULL DEFAULT ''"},
        "map_missions": {"inferential_report": "TEXT NOT NULL DEFAULT ''"},
    }
    for table, wanted in tables.items():
        if is_postgres:
            columns = {row["column_name"] for row in connection.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema=current_schema() AND table_name=?", (table,)
            ).fetchall()}
        else:
            columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}
        for column, declaration in wanted.items():
            if column not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")


def _add_resources_arsenal_notifications(connection, _is_postgres):
    statements = (
        """CREATE TABLE IF NOT EXISTS user_economy (
            user_id INTEGER PRIMARY KEY,
            resources_balance INTEGER NOT NULL DEFAULT 0 CHECK(resources_balance >= 0),
            data_balance INTEGER NOT NULL DEFAULT 0 CHECK(data_balance >= 0),
            updated_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS economy_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            currency TEXT NOT NULL CHECK(currency IN ('RESOURCES','DATA')),
            amount INTEGER NOT NULL CHECK(amount <> 0),
            reason TEXT NOT NULL,
            actor_id INTEGER,
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(actor_id) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS arsenal_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            description TEXT NOT NULL DEFAULT '',
            tier INTEGER NOT NULL CHECK(tier BETWEEN 1 AND 5),
            required_grade TEXT NOT NULL DEFAULT 'RECRUTA',
            active INTEGER NOT NULL DEFAULT 1,
            resource_cost INTEGER NOT NULL DEFAULT 0 CHECK(resource_cost >= 0),
            data_cost INTEGER NOT NULL DEFAULT 0 CHECK(data_cost >= 0),
            max_per_user INTEGER NOT NULL DEFAULT 1 CHECK(max_per_user >= 1),
            created_by INTEGER,
            FOREIGN KEY(created_by) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS arsenal_tier_limits (
            tier INTEGER PRIMARY KEY CHECK(tier BETWEEN 1 AND 5),
            max_items INTEGER NOT NULL DEFAULT 1 CHECK(max_items >= 0),
            updated_by INTEGER,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(updated_by) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS arsenal_grade_tier_limits (
            credit_grade TEXT NOT NULL,
            tier INTEGER NOT NULL CHECK(tier BETWEEN 1 AND 5),
            max_items INTEGER NOT NULL CHECK(max_items >= 0),
            updated_by INTEGER,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(credit_grade,tier),
            FOREIGN KEY(updated_by) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS user_loadout (
            user_id INTEGER NOT NULL,
            item_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity >= 1),
            updated_at TEXT NOT NULL,
            PRIMARY KEY(user_id,item_id),
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(item_id) REFERENCES arsenal_items(id)
        )""",
        """CREATE TABLE IF NOT EXISTS user_notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT 'GENERAL',
            created_at TEXT NOT NULL,
            read_at TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )""",
        """CREATE TABLE IF NOT EXISTS typing_presence (
            conversation_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(conversation_id,user_id),
            FOREIGN KEY(conversation_id) REFERENCES message_conversations(id),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )""",
        "CREATE INDEX IF NOT EXISTS idx_notifications_user_unread ON user_notifications(user_id,read_at,id)",
        "CREATE INDEX IF NOT EXISTS idx_economy_ledger_user ON economy_ledger(user_id,id)",
    )
    for statement in statements:
        connection.execute(statement)
    for tier in range(1, 6):
        connection.execute(
            "INSERT INTO arsenal_tier_limits(tier,max_items,updated_at) VALUES(?,?,?) ON CONFLICT(tier) DO NOTHING",
            (tier, 6-tier, datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
    grade_defaults = {
        "RECRUTA": (1, 0, 0, 0, 0),
        "AGENTE": (2, 1, 0, 0, 0),
        "AGENTE ESPECIAL": (3, 2, 1, 0, 0),
        "AGENTE CHEFE": (4, 3, 2, 1, 0),
        "ESPECIALISTA": (5, 4, 3, 2, 1),
        "SUPERINTENDENTE": (6, 5, 4, 3, 2),
    }
    for grade, limits in grade_defaults.items():
        for tier, max_items in enumerate(limits, start=1):
            connection.execute(
                "INSERT INTO arsenal_grade_tier_limits(credit_grade,tier,max_items,updated_at) VALUES(?,?,?,?) ON CONFLICT(credit_grade,tier) DO NOTHING",
                (grade, tier, max_items, datetime.now(timezone.utc).isoformat(timespec="seconds")),
            )


def _add_standalone_missions_and_loadout_presets(connection, _is_postgres):
    connection.execute("""CREATE TABLE IF NOT EXISTS standalone_missions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        danger TEXT NOT NULL,
        threats TEXT NOT NULL DEFAULT '',
        recommended_team TEXT NOT NULL DEFAULT '',
        intel TEXT NOT NULL DEFAULT '',
        inferential_report TEXT NOT NULL DEFAULT '',
        rewards TEXT NOT NULL DEFAULT '',
        relocation_risk TEXT NOT NULL DEFAULT 'LOW',
        status TEXT NOT NULL DEFAULT 'AVAILABLE',
        created_by INTEGER,
        created_at TEXT NOT NULL,
        FOREIGN KEY(created_by) REFERENCES users(id)
    )""")
    connection.execute("""CREATE TABLE IF NOT EXISTS user_loadout_presets (
        user_id INTEGER NOT NULL,
        item_id INTEGER NOT NULL,
        quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity >= 1),
        updated_at TEXT NOT NULL,
        PRIMARY KEY(user_id,item_id),
        FOREIGN KEY(user_id) REFERENCES users(id),
        FOREIGN KEY(item_id) REFERENCES arsenal_items(id)
    )""")


def _normalize_recon_costs(connection, _is_postgres):
    # Recon is a single BP action across auto, manual, and faction-wide scans.
    connection.execute(
        "UPDATE operation_settings SET value=1 WHERE key IN ('auto_recon_cost','manual_recon_cost')"
    )


def _add_mission_enemy_registry_and_recon_fields(connection, is_postgres):
    """Structured enemy register, recon counts, and Discord image metadata."""
    connection.execute("""CREATE TABLE IF NOT EXISTS enemy_registry (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE,
        category TEXT NOT NULL DEFAULT 'ARMED',
        equipment TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        created_by INTEGER,
        created_at TEXT NOT NULL,
        FOREIGN KEY(created_by) REFERENCES users(id)
    )""")
    additions = {
        "operation_mission_bank": {
            "enemy_entries_json": "TEXT NOT NULL DEFAULT '[]'",
            "recon_vehicle_count": "INTEGER NOT NULL DEFAULT 0",
            "recon_armed_count": "INTEGER NOT NULL DEFAULT 0",
            "recon_superhuman_count": "INTEGER NOT NULL DEFAULT 0",
            "image_url": "TEXT NOT NULL DEFAULT ''",
            "thumbnail_url": "TEXT NOT NULL DEFAULT ''",
        },
        "map_missions": {
            "enemy_entries_json": "TEXT NOT NULL DEFAULT '[]'",
            "recon_vehicle_count": "INTEGER NOT NULL DEFAULT 0",
            "recon_armed_count": "INTEGER NOT NULL DEFAULT 0",
            "recon_superhuman_count": "INTEGER NOT NULL DEFAULT 0",
            "image_url": "TEXT NOT NULL DEFAULT ''",
            "thumbnail_url": "TEXT NOT NULL DEFAULT ''",
        },
        "standalone_missions": {
            "enemy_entries_json": "TEXT NOT NULL DEFAULT '[]'",
            "recon_vehicle_count": "INTEGER NOT NULL DEFAULT 0",
            "recon_armed_count": "INTEGER NOT NULL DEFAULT 0",
            "recon_superhuman_count": "INTEGER NOT NULL DEFAULT 0",
            "image_url": "TEXT NOT NULL DEFAULT ''",
            "thumbnail_url": "TEXT NOT NULL DEFAULT ''",
        },
        "operations": {"leader_npc_id": "INTEGER"},
    }
    for table, wanted in additions.items():
        if is_postgres:
            columns = {row["column_name"] for row in connection.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=?", (table,)
            ).fetchall()}
        else:
            columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}
        for column, declaration in wanted.items():
            if column not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_enemy_registry_name ON enemy_registry(name)")
    connection.execute("INSERT INTO operation_settings(key,value) VALUES('relocation_extreme_chance',90) ON CONFLICT(key) DO NOTHING")
    # The previous build exposed a separate standalone-mission bucket. Fold those
    # records into the global template bank so every mission can later be bound
    # to whichever plot is reconned.
    connection.execute("""INSERT INTO operation_mission_bank
        (title,description,danger,threats,recommended_team,intel,rewards,relocation_risk,
         inferential_report,created_by,created_at,enemy_entries_json,recon_vehicle_count,
         recon_armed_count,recon_superhuman_count,image_url,thumbnail_url)
        SELECT s.title,s.description,s.danger,s.threats,s.recommended_team,s.intel,s.rewards,
               s.relocation_risk,s.inferential_report,s.created_by,s.created_at,s.enemy_entries_json,
               s.recon_vehicle_count,s.recon_armed_count,s.recon_superhuman_count,s.image_url,s.thumbnail_url
        FROM standalone_missions s WHERE NOT EXISTS (
            SELECT 1 FROM operation_mission_bank b WHERE b.title=s.title AND b.description=s.description
        )""")


def _add_presence_and_unique_template_binding(connection, is_postgres):
    """Track active sessions and keep each global mission template bound once."""
    connection.execute("""CREATE TABLE IF NOT EXISTS user_presence (
        user_id INTEGER PRIMARY KEY,
        last_seen DOUBLE PRECISION NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )""")
    if is_postgres:
        columns = {row["column_name"] for row in connection.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='map_missions'").fetchall()}
    else:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(map_missions)").fetchall()}
    if "template_id" not in columns:
        connection.execute("ALTER TABLE map_missions ADD COLUMN template_id INTEGER")
    # Old builds could copy one template to several plots. Keep the oldest active
    # copy and deactivate duplicate copies of that same global template.
    connection.execute("""UPDATE map_missions SET active=0
        WHERE active=1 AND EXISTS (
            SELECT 1 FROM map_missions older
            JOIN operation_mission_bank b ON b.title=older.title AND b.description=older.description
            WHERE older.id<map_missions.id AND older.active=1
              AND older.title=map_missions.title AND older.description=map_missions.description
              AND b.title=map_missions.title AND b.description=map_missions.description)""")
    # Link legacy copies back to a bank template where the match is unambiguous.
    connection.execute("""UPDATE map_missions SET template_id=(
        SELECT MIN(b.id) FROM operation_mission_bank b
        WHERE b.title=map_missions.title AND b.description=map_missions.description)
        WHERE template_id IS NULL AND EXISTS (
        SELECT 1 FROM operation_mission_bank b
        WHERE b.title=map_missions.title AND b.description=map_missions.description)""")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_user_presence_last_seen ON user_presence(last_seen)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_map_missions_template_active ON map_missions(template_id,active)")
    # Historical custom colors were allowed on every owner type in earlier builds.
    # Keep customization only on plots currently conquered by LSH.
    connection.execute("UPDATE map_plots SET custom_color=NULL WHERE owner<>'LSH' AND custom_color IS NOT NULL")


def _add_arsenal_tier_grade_requirements(connection, is_postgres):
    connection.execute("""CREATE TABLE IF NOT EXISTS arsenal_tier_grade_requirements (
        tier INTEGER PRIMARY KEY,
        required_grade TEXT NOT NULL,
        updated_by INTEGER,
        updated_at TEXT NOT NULL DEFAULT '',
        FOREIGN KEY(updated_by) REFERENCES users(id)
    )""")
    defaults = ((1, "RECRUTA"), (2, "AGENTE"), (3, "AGENTE ESPECIAL"),
                (4, "AGENTE CHEFE"), (5, "ESPECIALISTA"))
    for tier, grade in defaults:
        connection.execute("""INSERT INTO arsenal_tier_grade_requirements(tier,required_grade,updated_at)
            VALUES(?,?,?) ON CONFLICT(tier) DO NOTHING""", (tier, grade, "2026-10-26T00:00:00+00:00"))
    connection.execute("""UPDATE arsenal_items SET required_grade=(
        SELECT required_grade FROM arsenal_tier_grade_requirements WHERE tier=arsenal_items.tier)
        WHERE EXISTS (SELECT 1 FROM arsenal_tier_grade_requirements WHERE tier=arsenal_items.tier)""")


def _add_operation_manual_mission_template(connection, is_postgres):
    """Store a manual mission candidate per operation without placing it on the map."""
    if is_postgres:
        existing = {
            row["column_name"] for row in connection.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema=current_schema() AND table_name='operations'"
            ).fetchall()
        }
    else:
        existing = {row[1] for row in connection.execute("PRAGMA table_info(operations)").fetchall()}
    if "manual_mission_template_id" not in existing:
        connection.execute("ALTER TABLE operations ADD COLUMN manual_mission_template_id INTEGER")
    # Older builds could leave multiple manually reconned map copies active.
    # Keep only the newest unresolved manual mission; older ones must not resurface.
    connection.execute("""UPDATE map_missions SET active=0
        WHERE active=1 AND completed_at IS NULL
          AND id IN (SELECT mi.mission_id FROM map_mission_intel mi WHERE mi.recon_type='MANUAL')
          AND id<>(SELECT MAX(m2.id) FROM map_missions m2
              JOIN map_mission_intel mi2 ON mi2.mission_id=m2.id
              WHERE m2.active=1 AND m2.completed_at IS NULL AND mi2.recon_type='MANUAL')""")
    connection.execute("""DELETE FROM operation_mission_bank WHERE id IN (
        SELECT DISTINCT m.template_id FROM map_missions m
        JOIN map_mission_intel mi ON mi.mission_id=m.id
        WHERE m.active=0 AND m.template_id IS NOT NULL AND mi.recon_type='MANUAL')""")


def _add_conversation_read_state(connection, _is_postgres):
    connection.execute("""CREATE TABLE IF NOT EXISTS conversation_read_state (
        conversation_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        last_read_message_id INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL,
        PRIMARY KEY(conversation_id,user_id),
        FOREIGN KEY(conversation_id) REFERENCES message_conversations(id) ON DELETE CASCADE,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )""")
    connection.execute("""INSERT INTO conversation_read_state(
            conversation_id,user_id,last_read_message_id,updated_at)
        SELECT cm.conversation_id,cm.user_id,COALESCE(MAX(m.id),0),?
        FROM conversation_members cm
        LEFT JOIN user_messages m ON m.conversation_id=cm.conversation_id
        GROUP BY cm.conversation_id,cm.user_id
        ON CONFLICT(conversation_id,user_id) DO NOTHING""",
        (datetime.now(timezone.utc).isoformat(timespec="seconds"),))


def _archive_mission_bank_templates(connection, is_postgres):
    if is_postgres:
        columns = {row["column_name"] for row in connection.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema=current_schema() AND table_name='operation_mission_bank'"
        ).fetchall()}
    else:
        columns = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(operation_mission_bank)"
            ).fetchall()
        }
    if "archived_at" not in columns:
        connection.execute(
            "ALTER TABLE operation_mission_bank ADD COLUMN archived_at TEXT"
        )
    connection.execute(
        """UPDATE operation_mission_bank SET archived_at=(
               SELECT MAX(m.completed_at) FROM map_missions m
               WHERE m.template_id=operation_mission_bank.id
                 AND m.completed_at IS NOT NULL
           )
           WHERE archived_at IS NULL AND EXISTS (
               SELECT 1 FROM map_missions m
               WHERE m.template_id=operation_mission_bank.id
                 AND m.completed_at IS NOT NULL
           )"""
    )


ARSENAL_CATEGORIES = ("UTILIDADES", "COMBATE", "CONTROLE")

# Starting catalog: (category, branch/tier, name, description).
ARSENAL_STARTER_CATALOG = (
    ("UTILIDADES", 1, "Ponto Localizador Global", "Positioning System."),
    ("UTILIDADES", 1, "Ponto Eletrônico de Comunicação via Rádio", ""),
    ("UTILIDADES", 2, "Untraceable Notebook Balance Air", "Linux Kali - Professional Backtracking software devices."),
    ("UTILIDADES", 2, "Máscara de Gás Facial", ""),
    ("UTILIDADES", 3, "Supressor de Energia Escura", ""),
    ("UTILIDADES", 3, "Câmera DSLR Rikochet Air", "Professional cinematic photos, Air Lens modularity."),
    ("COMBATE", 1, "Arma de Fogo de Pequeno Calibre", "Calibres .32, .22."),
    ("COMBATE", 1, "Arma Branca Leve", ""),
    ("COMBATE", 2, "Arma de Fogo de Médio Calibre", "Calibres .38, .44, 9mm."),
    ("COMBATE", 2, "Arma Branca Mediana", ""),
    ("COMBATE", 3, "Arma de Fogo de Grosso Calibre", "Calibres .40, .45, .50."),
    ("COMBATE", 3, "Arma Branca Pesada", ""),
    ("CONTROLE", 1, "Proteção Corporal Leve", ""),
    ("CONTROLE", 1, "Lanterna Tática", ""),
    ("CONTROLE", 2, "Proteção Corporal Mediana", ""),
    ("CONTROLE", 2, "Arma de Choque", ""),
    ("CONTROLE", 3, "Proteção Corporal Pesada", ""),
    ("CONTROLE", 3, "Granada de Sinestesia", ""),
)


def _add_arsenal_categories_and_starter_catalog(connection, is_postgres):
    """Arsenal categories (Utilidades / Combate / Controle) + starter items.

    Items whose name already exists (any letter case) are left untouched,
    so a GM's own edits are never overwritten.
    """
    if is_postgres:
        columns = {row["column_name"] for row in connection.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema=current_schema() AND table_name=?", ("arsenal_items",)
        ).fetchall()}
    else:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(arsenal_items)").fetchall()}
    if "category" not in columns:
        connection.execute(
            "ALTER TABLE arsenal_items ADD COLUMN category TEXT NOT NULL DEFAULT 'UTILIDADES'"
        )
    existing = {
        str(row[0]).casefold()
        for row in connection.execute("SELECT name FROM arsenal_items").fetchall()
    }
    requirements = {
        int(row[0]): str(row[1])
        for row in connection.execute(
            "SELECT tier, required_grade FROM arsenal_tier_grade_requirements"
        ).fetchall()
    }
    for category, tier, name, description in ARSENAL_STARTER_CATALOG:
        if name.casefold() in existing:
            continue
        connection.execute(
            "INSERT INTO arsenal_items(name,description,tier,required_grade,active,"
            "resource_cost,data_cost,max_per_user,category) VALUES(?,?,?,?,1,0,0,1,?)",
            (name, description, tier, requirements.get(tier, "RECRUTA"), category),
        )


def _add_battle_sessions(connection, _is_postgres):
    """Battle sessions (grid map + pins + initiative) and a member index
    used by the cheap "anything new?" message check."""
    connection.execute("""CREATE TABLE IF NOT EXISTS battle_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'SETUP',
        grid_cols INTEGER NOT NULL DEFAULT 16,
        grid_rows INTEGER NOT NULL DEFAULT 10,
        tiles_json TEXT NOT NULL DEFAULT '{}',
        battle_round INTEGER NOT NULL DEFAULT 0,
        turn_pin_id INTEGER,
        version INTEGER NOT NULL DEFAULT 1,
        log_json TEXT NOT NULL DEFAULT '[]',
        created_by INTEGER,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(created_by) REFERENCES users(id)
    )""")
    connection.execute("""CREATE TABLE IF NOT EXISTS battle_pins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        kind TEXT NOT NULL,
        name TEXT NOT NULL,
        user_id INTEGER,
        grid_x INTEGER NOT NULL DEFAULT 0,
        grid_y INTEGER NOT NULL DEFAULT 0,
        hp INTEGER NOT NULL DEFAULT 10,
        max_hp INTEGER NOT NULL DEFAULT 10,
        preset_initiative INTEGER,
        initiative INTEGER,
        roll INTEGER,
        hidden INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(session_id) REFERENCES battle_sessions(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    )""")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_battle_pins_session ON battle_pins(session_id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_conversation_members_user "
        "ON conversation_members(user_id,conversation_id)"
    )


def _table_columns(connection, is_postgres, table):
    if is_postgres:
        return {row["column_name"] for row in connection.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema=current_schema() AND table_name=?", (table,)
        ).fetchall()}
    return {row[1] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}


def _add_columns(connection, is_postgres, table, columns):
    existing = _table_columns(connection, is_postgres, table)
    for name, definition in columns:
        if name not in existing:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def _add_battle_fog_and_movement(connection, is_postgres):
    """Fog of war per battle map, movement per pin (speed in cells and where
    its current turn started) and the mission plot a battle was opened from."""
    _add_columns(connection, is_postgres, "battle_sessions", [
        ("fog_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("mission_plot_id", "INTEGER"),
    ])
    _add_columns(connection, is_postgres, "battle_pins", [
        ("move_speed", "INTEGER NOT NULL DEFAULT 6"),
        ("turn_origin", "TEXT"),
    ])


def _add_battle_attacks_conditions_and_move_budget(connection, is_postgres):
    """10.5.0: movement budget per turn (blocks left), damage requests the GM
    accepts or denies, and GM-made condition types (damage/heal per turn,
    duration, saves). Movement now defaults to 5 blocks."""
    _add_columns(connection, is_postgres, "battle_pins", [("move_left", "INTEGER")])
    connection.execute("UPDATE battle_pins SET move_speed=5 WHERE move_speed=6")
    connection.execute("""CREATE TABLE IF NOT EXISTS battle_damage_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        pin_id INTEGER NOT NULL,
        target_pin_id INTEGER NOT NULL,
        actor_id INTEGER NOT NULL,
        label TEXT NOT NULL,
        expr TEXT NOT NULL,
        modo TEXT NOT NULL DEFAULT 'quantitativo',
        details_json TEXT NOT NULL DEFAULT '[]',
        total INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING',
        applied INTEGER,
        created_at TEXT NOT NULL,
        resolved_at TEXT,
        resolved_by INTEGER
    )""")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_battle_damage_requests_session "
        "ON battle_damage_requests(session_id, status)"
    )
    connection.execute("""CREATE TABLE IF NOT EXISTS battle_condition_types (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        config_json TEXT NOT NULL DEFAULT '{}',
        updated_at TEXT NOT NULL,
        updated_by INTEGER
    )""")


ARSENAL_DURABILITY_BY_TIER = {1: 4, 2: 3, 3: 2, 4: 2, 5: 1}
# order.txt: how many items of each tier a credit grade may hold at once.
# A tier missing from a grade = none allowed; SUPERINTENDENTE has no rows =
# no limits at all.
ARSENAL_GRADE_LIMITS = {
    "RECRUTA": {1: 1},
    "AGENTE": {1: 2},
    "AGENTE ESPECIAL": {1: 2, 2: 1},
    "AGENTE CHEFE": {1: 2, 2: 2},
    "ESPECIALISTA": {1: 2, 2: 2, 3: 1},
}


def _add_conquest_names_and_arsenal_durability(connection, is_postgres):
    """10.6.0: the GM picks the conquered plot's name when completing the
    mission; arsenal items last N operations (0 = forever) and each credit
    grade holds a fixed number of items per tier."""
    _add_columns(connection, is_postgres, "map_missions", [("territory_name", "TEXT")])
    _add_columns(connection, is_postgres, "arsenal_items", [
        ("durability_ops", "INTEGER NOT NULL DEFAULT 0"),
    ])
    _add_columns(connection, is_postgres, "user_loadout", [("ops_left", "INTEGER")])
    for tier, ops in ARSENAL_DURABILITY_BY_TIER.items():
        connection.execute(
            "UPDATE arsenal_items SET durability_ops=? WHERE tier=? AND durability_ops=0", (ops, tier)
        )
    connection.execute(
        """UPDATE user_loadout SET ops_left=(
               SELECT CASE WHEN i.durability_ops > 0 THEN i.durability_ops ELSE NULL END
               FROM arsenal_items i WHERE i.id=user_loadout.item_id)"""
    )
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection.execute("DELETE FROM arsenal_grade_tier_limits")
    for grade, limits in ARSENAL_GRADE_LIMITS.items():
        for tier in range(1, 6):
            connection.execute(
                "INSERT INTO arsenal_grade_tier_limits(credit_grade,tier,max_items,updated_at) VALUES(?,?,?,?)",
                (grade, tier, limits.get(tier, 0), stamp),
            )


def suggested_arsenal_price(tier, durability_ops):
    """(resources, data) for an item: the tier sets the base, lasting longer
    costs more, and a permanent item (0 = forever) also costs DATA."""
    base = max(1, int(tier or 1))
    ops = max(0, int(durability_ops or 0))
    if ops == 0:
        return base + 1, base
    if ops == 1:
        return max(1, base - 1), 0
    if ops <= 3:
        return base, 0
    if ops <= 5:
        return base + 1, 0
    return base + 2, 0


# How long each starter item lasts (operations; 0 = permanent), by what it is:
# one-shot grenade, body armour that gets shot up, guns that eat ammo, simple
# blades/torches that never wear out, real tech (notebook, camera) kept for good.
ARSENAL_STARTER_DURABILITY = {
    "ponto localizador global": 5,
    "ponto eletrônico de comunicação via rádio": 5,
    "untraceable notebook balance air": 0,
    "máscara de gás facial": 3,
    "supressor de energia escura": 2,
    "câmera dslr rikochet air": 0,
    "arma de fogo de pequeno calibre": 4,
    "arma branca leve": 0,
    "arma de fogo de médio calibre": 3,
    "arma branca mediana": 5,
    "arma de fogo de grosso calibre": 2,
    "arma branca pesada": 4,
    "proteção corporal leve": 3,
    "lanterna tática": 0,
    "proteção corporal mediana": 3,
    "arma de choque": 4,
    "proteção corporal pesada": 2,
    "granada de sinestesia": 1,
}


def _add_research_and_arsenal_prices(connection, is_postgres):
    """10.8.0: RESEARCH tab (personal tech tree paid with DATA) and arsenal
    prices that follow durability. Only free items (0 R and 0 D) get a
    price, so a GM's own prices are never overwritten."""
    try:
        from .research import seed_research_nodes
    except ImportError:
        from research import seed_research_nodes
    connection.execute("""CREATE TABLE IF NOT EXISTS research_nodes (
        node_key TEXT PRIMARY KEY,
        tree TEXT NOT NULL,
        parent_key TEXT,
        tier INTEGER NOT NULL,
        name TEXT NOT NULL,
        effect TEXT NOT NULL DEFAULT '',
        data_cost INTEGER NOT NULL DEFAULT 0,
        research_ops INTEGER NOT NULL DEFAULT 0,
        position INTEGER NOT NULL DEFAULT 0
    )""")
    connection.execute("""CREATE TABLE IF NOT EXISTS user_research (
        user_id INTEGER NOT NULL,
        node_key TEXT NOT NULL,
        status TEXT NOT NULL,
        ops_left INTEGER NOT NULL DEFAULT 0,
        data_spent INTEGER NOT NULL DEFAULT 0,
        started_at TEXT NOT NULL,
        completed_at TEXT,
        PRIMARY KEY(user_id,node_key),
        FOREIGN KEY(user_id) REFERENCES users(id),
        FOREIGN KEY(node_key) REFERENCES research_nodes(node_key)
    )""")
    seed_research_nodes(connection)
    for row in connection.execute(
        "SELECT id,name,tier,durability_ops,resource_cost,data_cost FROM arsenal_items"
    ).fetchall():
        item_id, name, tier, durability, resource_cost, data_cost = (row[index] for index in range(6))
        if int(resource_cost or 0) or int(data_cost or 0):
            continue
        ops = ARSENAL_STARTER_DURABILITY.get(str(name).casefold(), int(durability or 0))
        resources, data = suggested_arsenal_price(tier, ops)
        connection.execute(
            "UPDATE arsenal_items SET durability_ops=?,resource_cost=?,data_cost=? WHERE id=?",
            (ops, resources, data, int(item_id)),
        )
        connection.execute(
            "UPDATE user_loadout SET ops_left=? WHERE item_id=?", (ops or None, int(item_id))
        )


def _add_diagonals_fv_regen_and_soundboard(connection, is_postgres):
    """10.9.0: diagonal movement alternates 1/2 blocks (parity per turn),
    FV regained each own turn (setting), and the Discord soundboard moves
    into the database so the app's SOUNDBOARD page and the bot share it."""
    _add_columns(connection, is_postgres, "battle_pins", [("move_diag", "INTEGER NOT NULL DEFAULT 0")])
    connection.execute(
        "INSERT INTO operation_settings(key,value) VALUES('fv_regen_per_turn',1) ON CONFLICT(key) DO NOTHING"
    )
    connection.execute("""CREATE TABLE IF NOT EXISTS soundboard_collections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id TEXT NOT NULL DEFAULT '',
        name TEXT NOT NULL,
        owner_discord_id TEXT,
        songs_json TEXT NOT NULL DEFAULT '[]',
        position INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL,
        UNIQUE(guild_id, name)
    )""")
    connection.execute("""CREATE TABLE IF NOT EXISTS soundboard_commands (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        command TEXT NOT NULL,
        payload_json TEXT NOT NULL DEFAULT '{}',
        created_by INTEGER,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING',
        result TEXT,
        done_at TEXT
    )""")
    connection.execute("""CREATE TABLE IF NOT EXISTS soundboard_state (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL DEFAULT '{}',
        updated_at TEXT NOT NULL
    )""")


def _add_battle_effects(connection, is_postgres):
    """10.10.0: the targeting engine's lasting effects (zones, traps and
    barriers left on a battle map for some rounds)."""
    connection.execute("""CREATE TABLE IF NOT EXISTS battle_effects (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        owner_pin_id INTEGER NOT NULL,
        actor_id INTEGER,
        needs_gm INTEGER NOT NULL DEFAULT 0,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        cells_json TEXT NOT NULL DEFAULT '[]',
        expr TEXT NOT NULL DEFAULT '',
        modo TEXT NOT NULL DEFAULT 'quantitativo',
        afeta TEXT NOT NULL DEFAULT 'TODOS',
        created_round INTEGER NOT NULL DEFAULT 0,
        expires_round INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    )""")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_battle_effects_session ON battle_effects(session_id)")


def _add_out_of_turn_requests(connection, is_postgres):
    """10.11.0: players act outside their turn by asking the GM. A request
    is DAMAGE (a roll on their turn), MOVE or ACTION (anything out of turn);
    ``payload_json`` holds what to do when the GM accepts it."""
    _add_columns(connection, is_postgres, "battle_damage_requests", [
        ("kind", "TEXT NOT NULL DEFAULT 'DAMAGE'"),
        ("payload_json", "TEXT NOT NULL DEFAULT '{}'"),
    ])


def _add_attribute_limit(connection, is_postgres):
    """10.13.0: every attribute goes up to the GM's limit (default 4)."""
    connection.execute(
        "INSERT INTO operation_settings(key,value) VALUES('attribute_max',4) ON CONFLICT(key) DO NOTHING"
    )


def _instant_research_and_perks(connection, is_postgres):
    """10.13.0: research is instant; tier IV also costs 1 attribute point
    (``attr_cost``). A project still in the lab is finished now (it was paid
    for). The 75 perks get the reviewed texts, but only where the GM never
    edited the node (its name and perk are still the 10.12 ones)."""
    try:
        from .research import ATTRIBUTE_COST, RESEARCH_NODES
        from .research_texts_1012 import TEXTS_10_12
    except ImportError:
        from research import ATTRIBUTE_COST, RESEARCH_NODES
        from research_texts_1012 import TEXTS_10_12
    _add_columns(connection, is_postgres, "research_nodes", [("attr_cost", "TEXT NOT NULL DEFAULT ''")])
    connection.execute("UPDATE research_nodes SET research_ops=0")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for row in connection.execute(
        """SELECT r.user_id, n.name FROM user_research r JOIN research_nodes n ON n.node_key=r.node_key
           WHERE r.status='ACTIVE'"""
    ).fetchall():
        connection.execute(
            "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
            (int(row["user_id"]), "Research complete",
             f"{row['name']} is done: research is instant now.", "RESEARCH", now),
        )
    connection.execute("UPDATE user_research SET status='DONE', ops_left=0, completed_at=? WHERE status='ACTIVE'",
                       (now,))
    for key, _tree, _parent, _tier, name, effect in RESEARCH_NODES:
        row = connection.execute("SELECT name, effect FROM research_nodes WHERE node_key=?", (key,)).fetchone()
        if row is None:
            continue
        if (row["name"], row["effect"]) == TEXTS_10_12.get(key):
            connection.execute("UPDATE research_nodes SET name=?, effect=? WHERE node_key=?", (name, effect, key))
        connection.execute("UPDATE research_nodes SET attr_cost=? WHERE node_key=?",
                           (ATTRIBUTE_COST.get(key, ""), key))


def _automatic_perks(connection, is_postgres):
    """10.13.0: research perks are applied to the main ficha by the app.
    ``choice`` keeps what a node asked for (Aprimoramento Hereditário's
    attribute). Research already done shows up on the fichas now; one-time
    gains (+1 VIGOR...) are NOT given again (the GM gave them by hand)."""
    try:
        from .fichas import sync_owner_perks
    except ImportError:
        from fichas import sync_owner_perks
    _add_columns(connection, is_postgres, "user_research", [("choice", "TEXT NOT NULL DEFAULT ''")])
    for row in connection.execute(
        """SELECT DISTINCT u.discord_id FROM users u JOIN user_research r ON r.user_id=u.id
           WHERE u.discord_id IS NOT NULL AND u.discord_id<>'' AND r.status='DONE'"""
    ).fetchall():
        sync_owner_perks(connection, row["discord_id"], "RESEARCH (10.13)")


# 10.13 step 8: the attack perks say what they add to now (the ACERTO).
ACERTO_TEXTS = {
    "pod_compreensao": ("+1 na DT para esquivar/bloquear seus ataques com poderes.",
                        "+1 no ACERTO dos seus ataques com poderes."),
    "pod_precisao": ("+3 na DT para esquivar/bloquear seus poderes (substitui o +1).",
                     "+3 no ACERTO dos seus poderes (substitui o +1)."),
    "neu_preciso": ("Ataques à distância (armas e poderes): +2 na DT para esquivar/bloquear e +1 de alcance.",
                    "Ataques à distância (armas e poderes): +2 no ACERTO e +1 de alcance."),
}


def _reactions(connection, is_postgres):
    """10.13.0: reactions (ESQUIVA / BLOQUEIO / CONTRA-ATAQUE) against an
    attack's ACERTO. ``reactions_used`` counts a pin's reactions since its
    last turn. Perk texts that said "na DT" say "no ACERTO" (only where the
    GM never edited them)."""
    _add_columns(connection, is_postgres, "battle_pins", [("reactions_used", "INTEGER NOT NULL DEFAULT 0")])
    for key, (old, new) in ACERTO_TEXTS.items():
        connection.execute("UPDATE research_nodes SET effect=? WHERE node_key=? AND effect=?", (new, key, old))


def _add_battle_layouts(connection, is_postgres):
    """10.13.0: MAP EDITOR templates (GM only): a battle map's size, terrain,
    fog, picture, pins and notes, loaded into a battle when needed."""
    connection.execute("""CREATE TABLE IF NOT EXISTS battle_layouts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        grid_cols INTEGER NOT NULL,
        grid_rows INTEGER NOT NULL,
        layout_json TEXT NOT NULL DEFAULT '{}',
        background_b64 TEXT NOT NULL DEFAULT '',
        background_opacity INTEGER NOT NULL DEFAULT 70,
        created_by INTEGER,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        updated_by INTEGER,
        version INTEGER NOT NULL DEFAULT 1
    )""")


def _add_battle_flags(connection, is_postgres):
    """10.13.0: once-per-battle research effects remember they were used
    (first hit -5, the save at 0 VIDA, acting first in round 1)."""
    _add_columns(connection, is_postgres, "battle_pins", [("flags_json", "TEXT NOT NULL DEFAULT '{}'")])


def _add_npc_attacks(connection, is_postgres):
    """10.13.1: the GM's saved attacks on a pin without a ficha (an enemy's
    Garra / Tiro), aimed on the map like a player's dice."""
    _add_columns(connection, is_postgres, "battle_pins", [("attacks_json", "TEXT NOT NULL DEFAULT '[]'")])


def _add_profile_pictures(connection, is_postgres):
    """10.14: profile pictures (PREFERENCES), shown in the messenger and on
    message notifications. Their own table (the users table is read all the
    time); ``version`` goes up on every change so clients only download a
    picture that changed. A message notification remembers who sent it."""
    connection.execute("""CREATE TABLE IF NOT EXISTS user_avatars (
        user_id INTEGER PRIMARY KEY REFERENCES users(id),
        version INTEGER NOT NULL DEFAULT 0,
        image_b64 TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL
    )""")
    _add_columns(connection, is_postgres, "user_notifications", [("actor_id", "INTEGER")])


# 10.15: poison is a rule now (ENVENENADO = 2 VIDA at the start of each of its turns).
POISON_CONDITION = {"efeito": "DANO", "fixo": 2, "dados": "", "modo": "quantitativo", "turnos": None, "save": None}


def _perk_review(connection, is_postgres):
    """10.15.0: the players' perk review. The changed perks get their new
    name / text (only where the GM never edited the node: it still shows
    the 10.14 text), every ficha's research perks are worked out again (they
    are stored in the ficha: Reforço Ósseo's −5, Recuperação Acelerada's
    end-of-battle heal...), and ENVENENADO becomes a condition type that
    takes 2 VIDA per turn (unless the GM already made one)."""
    try:
        from .fichas import sync_owner_perks
        from .research import RESEARCH_NODES
        from .research_texts_1014 import TEXTS_10_14
    except ImportError:
        from fichas import sync_owner_perks
        from research import RESEARCH_NODES
        from research_texts_1014 import TEXTS_10_14
    for key, _tree, _parent, _tier, name, effect in RESEARCH_NODES:
        if key not in TEXTS_10_14:
            continue
        row = connection.execute("SELECT name, effect FROM research_nodes WHERE node_key=?", (key,)).fetchone()
        if row is not None and (row["name"], row["effect"]) == TEXTS_10_14[key]:
            connection.execute("UPDATE research_nodes SET name=?, effect=? WHERE node_key=?", (name, effect, key))
    if not connection.execute("SELECT 1 FROM battle_condition_types WHERE name='ENVENENADO'").fetchone():
        connection.execute(
            "INSERT INTO battle_condition_types(name,config_json,updated_at,updated_by) VALUES(?,?,?,NULL)",
            ("ENVENENADO", json.dumps(POISON_CONDITION), datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
    for row in connection.execute(
        """SELECT DISTINCT u.discord_id FROM users u JOIN user_research r ON r.user_id=u.id
           WHERE u.discord_id IS NOT NULL AND u.discord_id<>'' AND r.status='DONE'"""
    ).fetchall():
        sync_owner_perks(connection, row["discord_id"], "PERK REVIEW (10.15)")


def _battle_perks_and_terrains(connection, is_postgres):
    """10.16.0: the GM's own difficult terrains (TERRAIN TYPES: a name and a
    colour; every one costs 2 blocks per step), and the perks the app now
    applies by itself (Contágio, Necrose, Reforço Ósseo's button, Pele de
    Aço's reaction, Supressão / Leitura de Campo on a target, the aura
    switch): new texts where the GM never edited them, fichas worked out
    again."""
    try:
        from .fichas import sync_owner_perks
        from .research import RESEARCH_NODES
        from .research_texts_1015 import TEXTS_10_15
    except ImportError:
        from fichas import sync_owner_perks
        from research import RESEARCH_NODES
        from research_texts_1015 import TEXTS_10_15
    connection.execute("""CREATE TABLE IF NOT EXISTS battle_terrain_types (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        color TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        updated_by INTEGER
    )""")
    for key, _tree, _parent, _tier, name, effect in RESEARCH_NODES:
        if key not in TEXTS_10_15:
            continue
        row = connection.execute("SELECT name, effect FROM research_nodes WHERE node_key=?", (key,)).fetchone()
        if row is not None and (row["name"], row["effect"]) == TEXTS_10_15[key]:
            connection.execute("UPDATE research_nodes SET name=?, effect=? WHERE node_key=?", (name, effect, key))
    for row in connection.execute(
        """SELECT DISTINCT u.discord_id FROM users u JOIN user_research r ON r.user_id=u.id
           WHERE u.discord_id IS NOT NULL AND u.discord_id<>'' AND r.status='DONE'"""
    ).fetchall():
        sync_owner_perks(connection, row["discord_id"], "BATTLE PERKS (10.16)")


def _profile_picture_history(connection, is_postgres):
    """10.17.0: your previous profile pictures (PREFERENCES), to put an old
    one back. It starts with everyone's current picture."""
    connection.execute("""CREATE TABLE IF NOT EXISTS user_avatar_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        image_b64 TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_avatar_history_user ON user_avatar_history(user_id, id)")
    for row in connection.execute(
            "SELECT user_id, image_b64, updated_at FROM user_avatars WHERE image_b64<>''").fetchall():
        connection.execute("INSERT INTO user_avatar_history(user_id,image_b64,created_at) VALUES(?,?,?)",
                           (int(row["user_id"]), row["image_b64"], row["updated_at"]))


def _perks_apply_themselves(connection, is_postgres):
    """10.19.0: the battle perks the app now applies (Órgãos Adaptados,
    Olhos de Águia seeing through walls, Intensidade on a chosen power...):
    everyone's perks on their ficha are worked out again."""
    try:
        from .fichas import sync_owner_perks
    except ImportError:
        from fichas import sync_owner_perks
    for row in connection.execute(
        """SELECT DISTINCT u.discord_id FROM users u JOIN user_research r ON r.user_id=u.id
           WHERE u.discord_id IS NOT NULL AND u.discord_id<>'' AND r.status='DONE'"""
    ).fetchall():
        sync_owner_perks(connection, row["discord_id"], "PERKS (10.19)")


def _turn_actions(connection, is_postgres):
    """10.20.0: a turn has 1 movement action, 1 standard action and free
    actions. The perks that cost the standard action say "como ação";
    Multimanifestação / Controle Simultâneo give one more (texts only where
    the GM never edited them)."""
    try:
        from .research import RESEARCH_NODES
        from .research_texts_1019 import TEXTS_10_19
    except ImportError:
        from research import RESEARCH_NODES
        from research_texts_1019 import TEXTS_10_19
    for key, _tree, _parent, _tier, name, effect in RESEARCH_NODES:
        if key not in TEXTS_10_19:
            continue
        row = connection.execute("SELECT name, effect FROM research_nodes WHERE node_key=?", (key,)).fetchone()
        if row is not None and (row["name"], row["effect"]) == TEXTS_10_19[key]:
            connection.execute("UPDATE research_nodes SET name=?, effect=? WHERE node_key=?", (name, effect, key))


def _inventory_tokens_and_counter(connection, is_postgres):
    """10.22.0 (order.txt): the INVENTÁRIO (the GM's item catalog and each
    ficha's items: equipable weapons with their buffs, loot, consumables,
    the Blood Revolver), the pins' pictures (a ficha's own token), and
    Contra-Ataque Paciente (the perk that upgrades the CONTRA-ATAQUE)."""
    connection.execute("""CREATE TABLE IF NOT EXISTS item_types (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        slot TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '',
        spec_json TEXT NOT NULL DEFAULT '{}',
        research_resources INTEGER NOT NULL DEFAULT 0,
        research_data INTEGER NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""")
    connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_item_types_name ON item_types(LOWER(name))")
    connection.execute("""CREATE TABLE IF NOT EXISTS sheet_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sheet_id INTEGER NOT NULL REFERENCES character_sheets(id) ON DELETE CASCADE,
        item_type_id INTEGER NOT NULL REFERENCES item_types(id),
        quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity >= 1),
        equipped INTEGER NOT NULL DEFAULT 0,
        state_json TEXT NOT NULL DEFAULT '{}',
        source TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_sheet_items_sheet ON sheet_items(sheet_id)")
    connection.execute("""CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL
    )""")                                                 # (text settings: where the newest installer is)
    connection.execute("""CREATE TABLE IF NOT EXISTS sheet_tokens (
        sheet_id INTEGER PRIMARY KEY REFERENCES character_sheets(id) ON DELETE CASCADE,
        version INTEGER NOT NULL DEFAULT 0,
        image_b64 TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL
    )""")
    try:
        from .inventory import seed_starter_items
        from .research import ATTRIBUTE_COST, seed_research_nodes
    except ImportError:
        from inventory import seed_starter_items
        from research import ATTRIBUTE_COST, seed_research_nodes
    seed_starter_items(connection)
    seed_research_nodes(connection)                      # Contra-Ataque Paciente (beside Reação Instintiva)
    sibling = connection.execute("SELECT data_cost FROM research_nodes WHERE node_key='neu_instintiva'").fetchone()
    # (10.23: the perk is gone from the tree; on a database that had it, migration 42 moves it.)
    connection.execute("UPDATE research_nodes SET attr_cost=?, data_cost=COALESCE(?, data_cost) WHERE node_key=?",
                       (ATTRIBUTE_COST.get("neu_paciente", "tecnica"), sibling["data_cost"] if sibling else None,
                        "neu_paciente"))


OLD_INSTANTANEA_10_22 = "Sempre age primeiro na rodada 1; depois segue a sua iniciativa normal (sem turno duplo)."


def _requests_loadout_and_counter(connection, is_postgres):
    """10.23.0 (order.txt): a player's change to a ficha is a request the GM
    accepts (``sheet_requests``); items last N operations / have N uses
    (``sheet_items.uses_left / ops_left``); the ARSENAL loadout goes into a
    ficha's INVENTÁRIO (``sheet_items.arsenal_item_id``, ``arsenal_items.
    item_type_id / uses``); 10.22's Contra-Ataque Paciente lives inside
    Resposta Instantânea now."""
    connection.execute("""CREATE TABLE IF NOT EXISTS sheet_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sheet_id INTEGER REFERENCES character_sheets(id) ON DELETE CASCADE,
        requester_id INTEGER NOT NULL REFERENCES users(id),
        kind TEXT NOT NULL,
        sheet_name TEXT NOT NULL DEFAULT '',
        payload_json TEXT NOT NULL DEFAULT '{}',
        summary TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'PENDING',
        note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        decided_by INTEGER,
        decided_at TEXT
    )""")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_sheet_requests_status ON sheet_requests(status)")
    _add_columns(connection, is_postgres, "sheet_items", [
        ("uses_left", "INTEGER"), ("ops_left", "INTEGER"), ("arsenal_item_id", "INTEGER"),
    ])
    _add_columns(connection, is_postgres, "arsenal_items", [
        ("item_type_id", "INTEGER"), ("uses", "INTEGER NOT NULL DEFAULT 0"),
    ])
    try:
        from .research import RESEARCH_NODES
    except ImportError:
        from research import RESEARCH_NODES
    text = next(node[5] for node in RESEARCH_NODES if node[0] == "neu_instantanea")
    connection.execute("UPDATE research_nodes SET effect=? WHERE node_key='neu_instantanea' AND effect=?",
                       (text, OLD_INSTANTANEA_10_22))
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    moved = []
    for row in connection.execute(
            "SELECT user_id, data_spent FROM user_research WHERE node_key='neu_paciente'").fetchall():
        user_id = int(row["user_id"])
        has = connection.execute("SELECT 1 FROM user_research WHERE user_id=? AND node_key='neu_instantanea'",
                                 (user_id,)).fetchone()
        if has:
            # Both: the DATA paid for the one that went comes back.
            connection.execute("DELETE FROM user_research WHERE user_id=? AND node_key='neu_paciente'", (user_id,))
            spent = int(row["data_spent"] or 0)
            if spent:
                if not connection.execute("SELECT 1 FROM user_economy WHERE user_id=?", (user_id,)).fetchone():
                    connection.execute("INSERT INTO user_economy(user_id,resources_balance,data_balance,updated_at) "
                                       "VALUES(?,0,0,?)", (user_id, now))
                connection.execute("UPDATE user_economy SET data_balance=data_balance+?, updated_at=? WHERE user_id=?",
                                   (spent, now, user_id))
                connection.execute("INSERT INTO economy_ledger(user_id,currency,amount,reason,created_at) "
                                   "VALUES(?,?,?,?,?)", (user_id, "DATA", spent,
                                                        "Contra-Ataque Paciente merged into Resposta Instantânea",
                                                        now))
            body = ("Contra-Ataque Paciente is now part of Resposta Instantânea, which you already have: its DATA "
                    "came back. Ask the GM for its TÉCNICA point.")
        else:
            connection.execute("UPDATE user_research SET node_key='neu_instantanea' WHERE user_id=? "
                               "AND node_key='neu_paciente'", (user_id,))
            body = ("Contra-Ataque Paciente is now part of Resposta Instantânea: you have that perk now "
                    "(the patient CONTRA-ATAQUE and acting first in round 1).")
        connection.execute("INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                           (user_id, "Perk merged", body, "RESEARCH", now))
        moved.append(user_id)
    connection.execute("DELETE FROM research_nodes WHERE node_key='neu_paciente'")
    if moved:
        try:
            from .fichas import sync_user_perks
        except ImportError:
            from fichas import sync_user_perks
        for user_id in moved:
            sync_user_perks(connection, user_id, "UPDATE 42")


def _arsenal_in_the_catalog(connection, is_postgres):
    """10.23.1 (order.txt: "make all the items from the resources into the item
    catalogue, synced"): every ARSENAL item gets its catalog item (the built-in
    ones with their rules: weapons, armour, the gas mask...), linked and in
    line (name, description, uses, duration)."""
    try:
        from .inventory import sync_all_arsenal
    except ImportError:
        from inventory import sync_all_arsenal
    sync_all_arsenal(connection)


def _cart_and_storage(connection, is_postgres):
    """10.24 (order.txt): the ARSENAL loadout is a shopping CART (free until
    BUY; BUY puts the items in a ficha's INVENTÁRIO, where they are ordinary
    items), and there is a STORAGE: one per player (safe, nothing wears) and a
    shared one (anyone takes / gives). What the players had already bought
    and had not put in a ficha goes to their STORAGE: nobody loses an item."""
    connection.execute("""CREATE TABLE IF NOT EXISTS storage_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
        item_type_id INTEGER NOT NULL REFERENCES item_types(id),
        quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity >= 1),
        uses_left INTEGER,
        ops_left INTEGER,
        arsenal_item_id INTEGER,
        state_json TEXT NOT NULL DEFAULT '{}',
        added_by INTEGER,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_storage_items_owner ON storage_items(owner_id)")
    try:
        from .inventory import _life, owned_arsenal_counts, put_in_storage, sync_arsenal_item
    except ImportError:
        from inventory import _life, owned_arsenal_counts, put_in_storage, sync_arsenal_item
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    stored = {}
    for row in connection.execute(
            "SELECT l.user_id, l.quantity, l.ops_left, i.* FROM user_loadout l JOIN arsenal_items i "
            "ON i.id=l.item_id ORDER BY l.user_id, i.id").fetchall():
        row = dict(row)
        user_id = int(row["user_id"])
        have = owned_arsenal_counts(connection, user_id).get(int(row["id"]), 0)
        missing = int(row["quantity"]) - have
        if missing <= 0:
            continue                                   # (already in one of their fichas)
        arsenal = {key: row[key] for key in row if key not in ("user_id", "quantity", "ops_left")}
        kind = sync_arsenal_item(connection, arsenal)
        uses, duration = _life(kind["spec_json"])
        uses = int(row.get("uses") or 0) or uses
        ops = row["ops_left"] if row["ops_left"] is not None else (int(row.get("durability_ops") or 0) or None)
        put_in_storage(connection, user_id, kind["id"], missing, uses, ops, row["id"], "{}", user_id)
        stored.setdefault(user_id, []).append(row["name"] + (f" ×{missing}" if missing > 1 else ""))
    connection.execute("DELETE FROM user_loadout")       # (now the cart: it starts empty)
    for user_id, names in stored.items():
        connection.execute(
            "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
            (user_id, "Your arsenal items are in your STORAGE",
             ("The loadout is a shopping cart now (BUY puts items straight into a ficha). What you had bought "
              "and not put in a ficha is in RESOURCES > STORAGE: " + ", ".join(names))[:1000], "ARSENAL", now))


def _add_discord_link_codes(connection, is_postgres):
    """10.12.0: players link their Discord account with a one-use code they
    type on Discord (!vincular): only the bot knows who really typed it, so
    nobody can claim someone else's Discord account and its fichas."""
    connection.execute("""CREATE TABLE IF NOT EXISTS discord_link_codes (
        code TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        expires_at TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""")


def _add_sheets_battle_links_and_messenger_extras(connection, is_postgres):
    """Discord character sheets (fichas), operation-linked battles, pin
    conditions, battle backgrounds, a Discord event queue, arsenal icons
    and messenger attachments/reactions."""
    _add_columns(connection, is_postgres, "users", [("discord_id", "TEXT")])
    connection.execute("""CREATE TABLE IF NOT EXISTS character_sheets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE,
        owner_discord_id TEXT,
        data_json TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        updated_by TEXT NOT NULL DEFAULT ''
    )""")
    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_character_sheets_name_lower "
        "ON character_sheets(LOWER(name))"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_character_sheets_owner ON character_sheets(owner_discord_id)"
    )
    _add_columns(connection, is_postgres, "battle_sessions", [
        ("operation_id", "INTEGER"),
        ("background_version", "INTEGER NOT NULL DEFAULT 0"),
    ])
    _add_columns(connection, is_postgres, "battle_pins", [
        ("sheet_id", "INTEGER"),
        ("conditions_json", "TEXT NOT NULL DEFAULT '[]'"),
    ])
    connection.execute("""CREATE TABLE IF NOT EXISTS battle_backgrounds (
        session_id INTEGER PRIMARY KEY,
        image_b64 TEXT NOT NULL,
        opacity INTEGER NOT NULL DEFAULT 70,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(session_id) REFERENCES battle_sessions(id)
    )""")
    connection.execute("""CREATE TABLE IF NOT EXISTS battle_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        kind TEXT NOT NULL,
        payload_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        posted_at TEXT
    )""")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_battle_events_unposted ON battle_events(posted_at, id)"
    )
    _add_columns(connection, is_postgres, "arsenal_items", [
        ("icon", "TEXT NOT NULL DEFAULT ''"),
        ("created_at", "TEXT"),
    ])
    connection.execute("""CREATE TABLE IF NOT EXISTS message_attachments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        message_id INTEGER NOT NULL,
        file_name TEXT NOT NULL,
        mime_type TEXT NOT NULL DEFAULT 'application/octet-stream',
        size_bytes INTEGER NOT NULL DEFAULT 0,
        thumb_b64 TEXT NOT NULL DEFAULT '',
        data_b64 TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(message_id) REFERENCES user_messages(id)
    )""")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_message_attachments_message ON message_attachments(message_id)"
    )
    connection.execute("""CREATE TABLE IF NOT EXISTS message_reactions (
        message_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        emoji TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY(message_id, user_id, emoji),
        FOREIGN KEY(message_id) REFERENCES user_messages(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    )""")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_message_reactions_message ON message_reactions(message_id)"
    )


def _instance_identity(connection, is_postgres):
    """11.0.0: one row naming this database: its id, display name, game
    system, and which build channel created it. Every database that existed
    before is a Motus Ultimatum database made by the published ("stable")
    build; a database the dev build creates is re-stamped "dev" by
    ``LSHDatabase._initialize``, and only those may the dev build sign in to."""
    connection.execute("""CREATE TABLE IF NOT EXISTS lsh_instance (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL DEFAULT '',
        system TEXT NOT NULL DEFAULT 'motus',
        created_by_channel TEXT NOT NULL DEFAULT 'stable',
        created_at TEXT NOT NULL
    )""")
    if connection.execute("SELECT COUNT(*) AS n FROM lsh_instance").fetchone()[0] == 0:
        connection.execute(
            "INSERT INTO lsh_instance(id, created_at) VALUES(?, ?)",
            (uuid.uuid4().hex, datetime.now(timezone.utc).isoformat(timespec="seconds")))


def bundled_map_path():
    """The operations map image LSH shipped with before 11.0.0."""
    import sys
    from pathlib import Path
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "app" / "img" / "example_map.png"
    return Path(__file__).resolve().parents[1] / "img" / "example_map.png"


def _campaign_map_image(connection, is_postgres):
    """11.0.0 Phase 2: the operations map image lives in the database (the
    GM uploads it). A database already in use keeps the image every LSH
    showed so far; a brand-new one (no accounts yet) starts without one."""
    connection.execute("""CREATE TABLE IF NOT EXISTS campaign_assets (
        key TEXT PRIMARY KEY,
        data_b64 TEXT NOT NULL,
        token TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""")
    if not connection.execute("SELECT COUNT(*) AS n FROM users").fetchone()[0]:
        return
    try:
        data = bundled_map_path().read_bytes()
    except OSError:
        return
    import base64
    connection.execute(
        "INSERT INTO campaign_assets(key, data_b64, token, updated_at) VALUES('map_image', ?, ?, ?) "
        "ON CONFLICT(key) DO NOTHING",
        (base64.b64encode(data).decode("ascii"), uuid.uuid4().hex,
         datetime.now(timezone.utc).isoformat(timespec="seconds")))


def _system_sheets(connection, is_postgres):
    """11.1 Phase 3a: the sheets of every system but Motus Ultimatum (its own
    stay in character_sheets). A sheet belongs to an LSH account."""
    connection.execute("""CREATE TABLE IF NOT EXISTS system_sheets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        system TEXT NOT NULL,
        name TEXT NOT NULL,
        owner_user_id INTEGER,
        principal INTEGER NOT NULL DEFAULT 0,
        locked INTEGER NOT NULL DEFAULT 0,
        data_json TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        updated_by TEXT NOT NULL DEFAULT '',
        FOREIGN KEY(owner_user_id) REFERENCES users(id)
    )""")
    connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_system_sheets_name ON system_sheets(system, LOWER(name))")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_system_sheets_owner ON system_sheets(owner_user_id)")


def _system_battles(connection, is_postgres):
    """11.1 Phase 3c: the other systems' content (bestiary...), what each pin
    of a battle map is in that system, and who sees the battle."""
    connection.execute("""CREATE TABLE IF NOT EXISTS system_content (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        system TEXT NOT NULL,
        kind TEXT NOT NULL,
        name TEXT NOT NULL,
        data_json TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT 'custom',
        version INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        updated_by TEXT NOT NULL DEFAULT ''
    )""")
    connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_system_content_name "
                       "ON system_content(system, kind, LOWER(name))")
    connection.execute("""CREATE TABLE IF NOT EXISTS system_pins (
        pin_id INTEGER PRIMARY KEY,
        session_id INTEGER NOT NULL,
        sheet_id INTEGER,
        data_json TEXT NOT NULL DEFAULT '{}'
    )""")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_system_pins_session ON system_pins(session_id)")
    connection.execute("""CREATE TABLE IF NOT EXISTS system_battles (
        session_id INTEGER PRIMARY KEY,
        shared INTEGER NOT NULL DEFAULT 0
    )""")


def _value(row, key):
    return row[key] if hasattr(row, "keys") or isinstance(row, dict) else row[0]


def current_version(connection):
    """The highest migration recorded in a database (0 for an empty one).
    11.0.0: "empty" means the table does not exist; any other error (a lock,
    a timeout, no permission) propagates. It used to read as 0, an empty
    database, which let the dev build initialize the players' one."""
    if type(connection).__module__ == "sqlite3":
        exists = connection.execute("SELECT COUNT(*) AS ok FROM sqlite_master WHERE type='table' "
                                    "AND name='schema_migrations'").fetchone()
    else:
        exists = connection.execute("SELECT to_regclass('schema_migrations') IS NOT NULL AS ok").fetchone()
    if not _value(exists, "ok"):
        return 0
    row = connection.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()
    return int(_value(row, "version") or 0)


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
    Migration(7, "expand_mission_bank_briefings", _expand_mission_bank_schema),
    Migration(8, "add_resources_arsenal_notifications", _add_resources_arsenal_notifications),
    Migration(9, "normalize_recon_costs_to_one_bp", _normalize_recon_costs),
    Migration(10, "standalone_missions_and_standard_loadout_presets", _add_standalone_missions_and_loadout_presets),
    Migration(11, "enemy_registry_structured_recon_and_npc_leaders", _add_mission_enemy_registry_and_recon_fields),
    Migration(12, "online_presence_and_unique_mission_template_binding", _add_presence_and_unique_template_binding),
    Migration(13, "configurable_arsenal_tier_credit_grade_requirements", _add_arsenal_tier_grade_requirements),
    Migration(14, "operation_scoped_manual_mission_template", _add_operation_manual_mission_template),
    Migration(15, "per_conversation_message_read_state", _add_conversation_read_state),
    Migration(16, "archive_completed_mission_bank_templates", _archive_mission_bank_templates),
    Migration(17, "arsenal_categories_and_starter_catalog", _add_arsenal_categories_and_starter_catalog),
    Migration(18, "battle_sessions_and_member_index", _add_battle_sessions),
    Migration(19, "character_sheets_battle_links_and_messenger_extras",
              _add_sheets_battle_links_and_messenger_extras),
    Migration(20, "battle_fog_movement_and_mission_link", _add_battle_fog_and_movement),
    Migration(21, "battle_attacks_conditions_and_move_budget", _add_battle_attacks_conditions_and_move_budget),
    Migration(22, "conquest_names_arsenal_durability_and_grade_limits",
              _add_conquest_names_and_arsenal_durability),
    Migration(23, "research_tree_and_arsenal_prices", _add_research_and_arsenal_prices),
    Migration(24, "diagonal_movement_fv_regen_and_soundboard", _add_diagonals_fv_regen_and_soundboard),
    Migration(25, "battle_targeting_effects", _add_battle_effects),
    Migration(26, "battle_out_of_turn_requests", _add_out_of_turn_requests),
    Migration(27, "discord_link_codes", _add_discord_link_codes),
    Migration(28, "attribute_limit", _add_attribute_limit),
    Migration(29, "instant_research_and_perks", _instant_research_and_perks),
    Migration(30, "automatic_perks", _automatic_perks),
    Migration(31, "reactions", _reactions),
    Migration(32, "battle_layouts", _add_battle_layouts),
    Migration(33, "battle_flags", _add_battle_flags),
    Migration(34, "npc_attacks", _add_npc_attacks),
    Migration(35, "profile_pictures", _add_profile_pictures),
    Migration(36, "perk_review", _perk_review),
    Migration(37, "battle_perks_and_terrains", _battle_perks_and_terrains),
    Migration(38, "profile_picture_history", _profile_picture_history),
    Migration(39, "perks_apply_themselves", _perks_apply_themselves),
    Migration(40, "turn_actions", _turn_actions),
    Migration(41, "inventory_tokens_and_counter", _inventory_tokens_and_counter),
    Migration(42, "sheet_requests_item_uses_and_loadout", _requests_loadout_and_counter),
    Migration(43, "arsenal_items_in_the_catalog", _arsenal_in_the_catalog),
    Migration(44, "arsenal_cart_and_storage", _cart_and_storage),
    Migration(45, "instance_identity", _instance_identity),
    Migration(46, "campaign_map_image", _campaign_map_image),
)
# Not released yet: only dev builds have them, so a stable fix release never
# asks the players' database for an upgrade. At the release, move them up.
DEV_MIGRATIONS = (
    Migration(47, "system_sheets", _system_sheets),
    Migration(48, "system_battles", _system_battles),
)
if channel.is_dev():
    MIGRATIONS += DEV_MIGRATIONS


def apply_migrations(connection, is_postgres, up_to=None):
    """Apply every pending migration atomically and record its version.
    ``up_to`` (10.22, the TEST COPY): stop after that version."""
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
        if up_to is not None and migration.version > int(up_to):
            break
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

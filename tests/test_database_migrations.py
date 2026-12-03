import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from app.database import LSHDatabase
from app import channel
from app.migrations import DEV_MIGRATIONS, MigrationError


class DatabaseMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "migrations.sqlite3"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_fresh_database_records_migrations_and_reinitializes_idempotently(self):
        db = LSHDatabase(self.db_path)

        LSHDatabase(self.db_path)

        with db.connect() as connection:
            rows = connection.execute(
                "SELECT version, name FROM schema_migrations ORDER BY version"
            ).fetchall()
            plot_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(map_plots)")
            }
            mission_columns = {row["name"] for row in connection.execute("PRAGMA table_info(map_missions)")}
            bank_columns = {row["name"] for row in connection.execute("PRAGMA table_info(operation_mission_bank)")}
            operation_columns = {row["name"] for row in connection.execute("PRAGMA table_info(operations)")}
            presence_table = connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='user_presence'").fetchone()
            read_state_table = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='conversation_read_state'"
            ).fetchone()
            new_settings = {
                row["key"]: row["value"]
                for row in connection.execute(
                    "SELECT key, value FROM operation_settings "
                    "WHERE key IN ('relocation_low_chance','relocation_medium_chance',"
                    "'relocation_high_chance','relocation_extreme_chance','extraction_cost','conquer_cost')"
                )
            }
            government_setting = connection.execute(
                "SELECT value FROM operation_settings "
                "WHERE key='government_interventions_per_operation'"
            ).fetchone()["value"]
        self.assertEqual(
            [tuple(row) for row in rows],
            [
                (1, "create_initial_schema"),
                (2, "upgrade_legacy_columns_and_indexes"),
                (3, "create_operations_map"),
                (4, "upgrade_operation_rules_and_admin_tools"),
                (5, "add_squads_messages_and_interventions"),
                (6, "add_mission_resolution_and_message_retention"),
                (7, "expand_mission_bank_briefings"),
                (8, "add_resources_arsenal_notifications"),
                (9, "normalize_recon_costs_to_one_bp"),
                (10, "standalone_missions_and_standard_loadout_presets"),
                (11, "enemy_registry_structured_recon_and_npc_leaders"),
                (12, "online_presence_and_unique_mission_template_binding"),
                (13, "configurable_arsenal_tier_credit_grade_requirements"),
                (14, "operation_scoped_manual_mission_template"),
                (15, "per_conversation_message_read_state"),
                (16, "archive_completed_mission_bank_templates"),
                (17, "arsenal_categories_and_starter_catalog"),
                (18, "battle_sessions_and_member_index"),
                (19, "character_sheets_battle_links_and_messenger_extras"),
                (20, "battle_fog_movement_and_mission_link"),
                (21, "battle_attacks_conditions_and_move_budget"),
                (22, "conquest_names_arsenal_durability_and_grade_limits"),
                (23, "research_tree_and_arsenal_prices"),
                (24, "diagonal_movement_fv_regen_and_soundboard"),
                (25, "battle_targeting_effects"),
                (26, "battle_out_of_turn_requests"),
                (27, "discord_link_codes"),
                (28, "attribute_limit"),
                (29, "instant_research_and_perks"),
                (30, "automatic_perks"),
                (31, "reactions"),
                (32, "battle_layouts"),
                (33, "battle_flags"),
                (34, "npc_attacks"),
                (35, "profile_pictures"),
                (36, "perk_review"),
                (37, "battle_perks_and_terrains"),
                (38, "profile_picture_history"),
                (39, "perks_apply_themselves"),
                (40, "turn_actions"), (41, "inventory_tokens_and_counter"),
                (42, "sheet_requests_item_uses_and_loadout"), (43, "arsenal_items_in_the_catalog"),
                (44, "arsenal_cart_and_storage"),
                (45, "instance_identity"),
                (46, "campaign_map_image"),
            ] + [(item.version, item.name) for item in (DEV_MIGRATIONS if channel.is_dev() else ())],
        )
        self.assertIn("custom_color", plot_columns)
        self.assertIn("template_id", mission_columns)
        self.assertIn("archived_at", bank_columns)
        self.assertIn("manual_mission_template_id", operation_columns)
        self.assertIsNotNone(presence_table)
        self.assertIsNotNone(read_state_table)
        self.assertEqual(government_setting, 5)
        self.assertEqual(
            new_settings,
            {
                "relocation_low_chance": 10,
                "relocation_medium_chance": 35,
                "relocation_high_chance": 75,
                "relocation_extreme_chance": 90,
                "extraction_cost": 1,
                "conquer_cost": 1,
            },
        )

    def test_migration_11_folds_old_standalone_missions_into_global_bank(self):
        from app.migrations import _add_mission_enemy_registry_and_recon_fields
        db = LSHDatabase(self.db_path)
        with db.connect() as connection:
            connection.execute("""INSERT INTO standalone_missions
                (title,description,danger,created_at) VALUES(?,?,?,?)""",
                ("Legacy standalone", "Legacy briefing", "MEDIUM", "2026-10-01T00:00:00+00:00"))
            _add_mission_enemy_registry_and_recon_fields(connection, False)
            migrated = connection.execute(
                "SELECT title,description FROM operation_mission_bank WHERE title='Legacy standalone'"
            ).fetchone()
        self.assertIsNotNone(migrated)
        self.assertEqual(migrated["description"], "Legacy briefing")


    def test_migration_12_deactivates_duplicate_active_copies_of_one_template(self):
        from app.operations import OperationService
        from app.migrations import _add_presence_and_unique_template_binding
        db = LSHDatabase(self.db_path)
        admin = db.create_user("gm", "Game Master", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        service = OperationService(db)
        first = service.create_plot("First", [(10, 10), (30, 10), (30, 30), (10, 30)], admin)
        second = service.create_plot("Second", [(30, 10), (50, 10), (50, 30), (30, 30)], admin)
        with db.connect() as con:
            cur = con.execute("INSERT INTO operation_mission_bank(title,description,danger,created_at) VALUES(?,?,?,?) RETURNING id",
                              ("Duplicate template", "Same source", "MEDIUM", "2026-10-01T00:00:00+00:00"))
            template_id = int(cur.fetchone()[0])
            for plot_id in (first, second):
                con.execute("INSERT INTO map_missions(plot_id,title,description,danger,relocation_risk,created_by,created_at) VALUES(?,?,?,?,?,?,?)",
                            (plot_id, "Duplicate template", "Same source", "MEDIUM", "LOW", admin, "2026-10-01T00:00:00+00:00"))
            _add_presence_and_unique_template_binding(con, False)
            copies = con.execute("SELECT active,template_id FROM map_missions WHERE title='Duplicate template' ORDER BY id").fetchall()
        self.assertEqual(sum(int(row["active"]) for row in copies), 1)
        self.assertTrue(all(int(row["template_id"]) == template_id for row in copies))

    def test_legacy_schema_is_upgraded_without_losing_records(self):
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.executescript("""
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    password_salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    rank TEXT NOT NULL,
                    division TEXT,
                    clearance INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    active INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    created_by INTEGER
                );
                INSERT INTO users VALUES (
                    7, 'legacy-user', 'Legacy User', X'01', X'02',
                    'ESPECIALISTA', NULL, 3, 'AGENT', 1, '2025-01-01', NULL
                );
                CREATE TABLE documents (
                    id INTEGER PRIMARY KEY,
                    legacy_name TEXT,
                    title TEXT NOT NULL,
                    doc_type TEXT NOT NULL,
                    division TEXT NOT NULL,
                    clearance INTEGER NOT NULL,
                    body TEXT NOT NULL,
                    created_by INTEGER,
                    updated_by INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    deleted_at TEXT
                );
                INSERT INTO documents VALUES (
                    11, NULL, 'Legacy document', 'GENERAL', 'GENERAL',
                    1, 'preserved body', NULL, NULL, '2025-01-01', '2025-01-01', NULL
                );
            """)

        db = LSHDatabase(self.db_path)

        user = db.get_user(7)
        self.assertEqual(user["credit_grade"], "ESPECIALISTA")
        self.assertEqual(user["rank"], "ESPECIALISTA")
        with db.connect() as connection:
            document = connection.execute(
                "SELECT title, body, template_name, template_number FROM documents WHERE id=11"
            ).fetchone()
            self.assertEqual(document["title"], "Legacy document")
            self.assertEqual(document["body"], "preserved body")
            self.assertIsNone(document["template_name"])
            self.assertIsNone(document["template_number"])

    def test_newer_database_schema_is_not_modified_by_older_application(self):
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.execute("""
                CREATE TABLE schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                )
            """)
            connection.execute(
                "INSERT INTO schema_migrations VALUES(99, 'future_schema', '2025-01-01')"
            )
            connection.commit()

        with self.assertRaisesRegex(MigrationError, "newer than this application"):
            LSHDatabase(self.db_path)

        with closing(sqlite3.connect(self.db_path)) as connection:
            versions = connection.execute(
                "SELECT version FROM schema_migrations"
            ).fetchall()
        self.assertEqual(versions, [(99,)])


if __name__ == "__main__":
    unittest.main()

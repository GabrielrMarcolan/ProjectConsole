import tempfile
import unittest
from pathlib import Path

from app.database import LSHDatabase


class AuditApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp_dir.name) / "audit.sqlite3")
        self.user_id = self.db.create_user(
            "operator",
            "Test Operator",
            "a-secure-password",
            rank="AGENTE",
            clearance=5,
            role="ADMIN",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _audit_rows(self, action):
        with self.db.connect() as con:
            return con.execute(
                "SELECT actor_id, action, object_type, object_id, details "
                "FROM audit_log WHERE action=? ORDER BY id",
                (action,),
            ).fetchall()

    def test_audit_event_opens_and_commits_its_own_connection(self):
        self.db.audit_event(
            self.user_id,
            "LOGIN",
            "user",
            self.user_id,
            "successful login",
        )

        rows = self._audit_rows("LOGIN")
        self.assertEqual(len(rows), 1)
        self.assertEqual(dict(rows[0]), {
            "actor_id": self.user_id,
            "action": "LOGIN",
            "object_type": "user",
            "object_id": self.user_id,
            "details": "successful login",
        })

    def test_audit_event_accepts_system_events_without_actor(self):
        self.db.audit_event(
            None,
            "ACCESS_DENIED",
            "document",
            42,
            "user=unknown",
        )

        rows = self._audit_rows("ACCESS_DENIED")
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["actor_id"])
        self.assertEqual(rows[0]["object_type"], "document")
        self.assertEqual(rows[0]["object_id"], 42)

    def test_audit_requires_a_connection_and_explains_standalone_api(self):
        with self.assertRaisesRegex(TypeError, "use audit_event"):
            self.db.audit(self.user_id, "LOGIN", "user", self.user_id, "wrong API")

    def test_write_helpers_keep_audit_in_the_same_transaction(self):
        document_id = self.db.create_document(
            "Audit transaction document",
            "GENERAL",
            "GENERAL",
            1,
            "body",
            self.user_id,
        )

        rows = self._audit_rows("DOCUMENT_CREATE")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["actor_id"], self.user_id)
        self.assertEqual(rows[0]["object_id"], document_id)

    def test_typed_document_and_record_can_share_one_transaction(self):
        document_id = None
        with self.assertRaisesRegex(ValueError, "Invalid rank"):
            with self.db.connect() as con:
                document_id = self.db.create_document(
                    "Atomic typed document",
                    "PERSONNEL",
                    "PESQUISA",
                    1,
                    "body",
                    self.user_id,
                    connection=con,
                )
                self.db.add_personnel(
                    document_id, "P-001", "Test Subject", "PESQUISA",
                    "INVALID", "notes", self.user_id, connection=con,
                )

        self.assertIsNone(self.db.get_document(document_id))
        self.assertFalse(any(
            row["object_id"] == document_id
            for row in self._audit_rows("DOCUMENT_CREATE")
        ))

    def test_document_listing_can_be_bounded_for_the_qt_table(self):
        for index in range(3):
            self.db.create_document(
                f"Bounded document {index}",
                "GENERAL",
                "GENERAL",
                1,
                "body",
                self.user_id,
            )

        user = self.db.authenticate("operator", "a-secure-password")
        rows = self.db.list_documents(user, limit=2)

        self.assertEqual(len(rows), 2)
        self.assertEqual([row["title"] for row in rows], [
            "Bounded document 2",
            "Bounded document 1",
        ])

    def test_admin_user_is_registered_and_creation_is_audited(self):
        users = [dict(user) for user in self.db.list_users()]
        self.assertTrue(any(user["id"] == self.user_id and user["role"] == "ADMIN" for user in users))

        rows = self._audit_rows("USER_CREATE")
        self.assertTrue(any(
            row["object_id"] == self.user_id
            and "username=operator" in row["details"]
            and "role=ADMIN" in row["details"]
            for row in rows
        ))

    def test_moon_role_is_registered_admin_equivalent_and_audited(self):
        moon_id = self.db.create_user(
            "moon",
            "Moon Operator",
            "another-secure-password",
            rank="AGENTE",
            clearance=5,
            role="MOON",
            actor=self.user_id,
        )
        moon = self.db.authenticate("moon", "another-secure-password")
        self.assertEqual(moon["role"], "MOON")
        self.assertTrue(any(
            row["object_id"] == moon_id and "role=MOON" in row["details"]
            for row in self._audit_rows("USER_CREATE")
        ))

        self.db.create_document(
            "Restricted division record",
            "GENERAL",
            "PESQUISA",
            5,
            "classified",
            self.user_id,
        )
        self.assertTrue(any(
            row["title"] == "Restricted division record"
            for row in self.db.list_documents(moon)
        ))
        self.db.audit_event(moon_id, "MOON_ACTION", "system", None, "visible actor")
        with self.db.connect() as con:
            row = con.execute(
                """SELECT u.username, u.role FROM audit_log
                   JOIN users u ON u.id=audit_log.actor_id
                   WHERE audit_log.action='MOON_ACTION'"""
            ).fetchone()
        self.assertEqual(row["username"], "moon")
        self.assertEqual(row["role"], "MOON")

    def test_clearance_four_user_can_create_only_limited_agent_accounts(self):
        creator_id = self.db.create_user(
            "classified-creator",
            "Classified Creator",
            "another-secure-password",
            rank="AGENTE",
            clearance=4,
            actor=self.user_id,
        )
        created_id = self.db.create_user(
            "new-agent",
            "New Agent",
            "a-different-secure-password",
            rank="AGENTE",
            clearance=4,
            actor=creator_id,
        )
        self.assertEqual(self.db.authenticate("new-agent", "a-different-secure-password")["role"], "AGENT")
        self.assertTrue(any(
            row["object_id"] == created_id and row["actor_id"] == creator_id
            for row in self._audit_rows("USER_CREATE")
        ))

        low_id = self.db.create_user(
            "low-clearance",
            "Low Clearance",
            "yet-another-secure-password",
            rank="AGENTE",
            clearance=3,
            actor=self.user_id,
        )
        with self.assertRaisesRegex(PermissionError, "clearance level 4"):
            self.db.create_user(
                "not-allowed",
                "Not Allowed",
                "another-secure-password",
                rank="AGENTE",
                actor=low_id,
            )
        with self.assertRaisesRegex(PermissionError, "only create AGENT"):
            self.db.create_user(
                "role-escalation",
                "Role Escalation",
                "another-secure-password",
                rank="AGENTE",
                clearance=4,
                role="ADMIN",
                actor=creator_id,
            )

    def test_clearance_four_user_can_edit_and_disable_only_users_within_clearance(self):
        creator_id = self.db.create_user(
            "account-manager",
            "Account Manager",
            "another-secure-password",
            rank="AGENTE",
            clearance=4,
            actor=self.user_id,
            credit_grade="AGENTE CHEFE",      # may give grades up to this one
        )
        target_id = self.db.create_user(
            "managed-agent",
            "Managed Agent",
            "a-different-secure-password",
            rank="AGENTE",
            clearance=3,
            actor=creator_id,
        )
        document_id = self.db.create_document(
            "Retained after account disable",
            "GENERAL",
            "GENERAL",
            2,
            "body",
            target_id,
        )

        self.db.update_user(
            target_id,
            "Updated Agent",
            "AGENTE",
            "AGENTE",
            None,
            4,
            creator_id,
            password="a-new-secure-password",
        )
        self.assertEqual(
            self.db.authenticate("managed-agent", "a-new-secure-password")["display_name"],
            "Updated Agent",
        )
        with self.assertRaisesRegex(PermissionError, "clearance level"):
            self.db.update_user(
                target_id, "Updated Agent", "AGENTE", "AGENTE", None, 5, creator_id
            )

        self.db.deactivate_user(target_id, creator_id)
        self.assertIsNone(self.db.authenticate("managed-agent", "a-new-secure-password"))
        self.assertIsNotNone(self.db.get_document(document_id))
        self.assertFalse(self.db.get_user(target_id)["active"])
        self.assertTrue(any(
            row["object_id"] == target_id and row["action"] == "USER_DISABLE"
            for row in self._audit_rows("USER_DISABLE")
        ))

    def test_clearance_four_managers_give_credit_grades_only_up_to_their_own(self):
        # A clearance-4 manager could raise their OWN credit grade (unlocking
        # the whole Arsenal) or create higher-grade accounts.
        manager = self.db.create_user("grade-manager", "Grade Manager", "another-secure-password",
                                      rank="AGENTE", clearance=4, actor=self.user_id, credit_grade="AGENTE")
        with self.assertRaisesRegex(PermissionError, "up to your own"):
            self.db.update_user(manager, "Grade Manager", "AGENTE", "SUPERINTENDENTE", None, 4, manager)
        with self.assertRaisesRegex(PermissionError, "up to your own"):
            self.db.create_user("alt", "Alt", "another-secure-password", rank="AGENTE", clearance=2,
                                actor=manager, credit_grade="ESPECIALISTA")
        veteran = self.db.create_user("veteran", "Veteran", "another-secure-password", rank="AGENTE",
                                      clearance=2, actor=self.user_id, credit_grade="ESPECIALISTA")
        self.db.update_user(veteran, "Veteran Renamed", "AGENTE", "ESPECIALISTA", None, 2, manager)   # unchanged
        self.db.update_user(veteran, "Veteran Renamed", "AGENTE", "RECRUTA", None, 2, manager)        # lower: ok
        self.assertEqual(self.db.get_user(veteran)["credit_grade"], "RECRUTA")
        self.db.update_user(manager, "Grade Manager", "AGENTE", "SUPERINTENDENTE", None, 4, self.user_id)  # the GM may

    def test_template_document_numbers_can_be_filtered_and_opened(self):
        doc_id = self.db.create_document(
            "Case file",
            "GENERAL",
            "GENERAL",
            3,
            "Case contents",
            self.user_id,
            template_name="Case Template",
            template_number=42,
        )
        self.assertEqual(
            self.db.get_template_document("case template", 42)["id"],
            doc_id,
        )
        rows = self.db.list_documents(
            self.db.authenticate("operator", "a-secure-password"),
            template_name="CASE TEMPLATE",
        )
        self.assertEqual([(row["id"], row["template_number"]) for row in rows], [(doc_id, 42)])
        with self.assertRaisesRegex(ValueError, "already used"):
            self.db.create_document(
                "Duplicate case",
                "GENERAL",
                "GENERAL",
                3,
                "Duplicate",
                self.user_id,
                template_name="CASE TEMPLATE",
                template_number=42,
            )

    def test_document_timestamp_can_be_set_and_changed_to_a_past_time(self):
        document_id = self.db.create_document(
            "Timestamped record", "GENERAL", "GENERAL", 2, "Contents",
            self.user_id, created_at="15/03/2020 04:25 PM",
        )
        created = self.db.get_document(document_id)
        self.assertTrue(created["created_at"].startswith("2020-03-15T16:25:00"))

        self.db.edit_document(
            document_id, "Timestamped record", "Edited contents", 2,
            self.user_id, created_at="16/03/2020 05:30 PM",
        )
        updated = self.db.get_document(document_id)
        self.assertTrue(updated["created_at"].startswith("2020-03-16T17:30:00"))

    def test_document_number_is_an_allowed_template_field_type(self):
        template_id = self.db.save_template(
            "Case File",
            "CUSTOM",
            [{"key": "case_number", "label": "Case Number", "type": "document_number",
              "required": True}],
            "Case {case_number}",
            self.user_id,
        )

        template = self.db.get_template("case file")
        self.assertEqual(template["id"], template_id)
        self.assertEqual(template["fields"][0]["type"], "document_number")

    def test_template_body_cannot_be_added_as_a_field(self):
        with self.assertRaisesRegex(ValueError, "body.*reserved"):
            self.db.save_template(
                "Invalid Body Field",
                "CUSTOM",
                [{"key": "body", "label": "Body", "type": "multiline"}],
                "Body pattern",
                self.user_id,
            )


if __name__ == "__main__":
    unittest.main()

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


if __name__ == "__main__":
    unittest.main()

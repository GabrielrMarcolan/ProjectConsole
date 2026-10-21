import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.database import LSHDatabase


class DocumentTrashTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp_dir.name) / "trash.sqlite3")
        self.user_id = self.db.create_user(
            "administrator",
            "Test Administrator",
            "a-secure-password",
            rank="AGENTE",
            clearance=5,
            role="ADMIN",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _create_document(self):
        return self.db.create_document(
            "Trash test document", "GENERAL", "GENERAL", 1, "body", self.user_id
        )

    def test_soft_deleted_document_can_be_restored(self):
        document_id = self._create_document()
        self.db.delete_document(document_id, self.user_id)

        self.assertIsNone(self.db.get_document(document_id))
        self.assertEqual(self.db.list_deleted_documents()[0]["id"], document_id)
        self.assertTrue(self.db.restore_document(document_id, self.user_id))
        self.assertIsNotNone(self.db.get_document(document_id))
        self.assertFalse(self.db.list_deleted_documents())

    def test_expired_trash_is_permanently_purged(self):
        document_id = self._create_document()
        self.db.delete_document(document_id, self.user_id)
        expired_at = (datetime.now(timezone.utc) - timedelta(days=16)).isoformat()
        with self.db.connect() as con:
            con.execute(
                "UPDATE documents SET deleted_at=? WHERE id=?",
                (expired_at, document_id),
            )

        self.assertEqual(self.db.purge_expired_deleted_documents(), 1)
        self.assertIsNone(self.db.get_document(document_id))
        self.assertFalse(self.db.list_deleted_documents())

    def test_trash_is_retained_until_fifteen_days(self):
        document_id = self._create_document()
        self.db.delete_document(document_id, self.user_id)
        retained_at = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
        with self.db.connect() as con:
            con.execute(
                "UPDATE documents SET deleted_at=? WHERE id=?",
                (retained_at, document_id),
            )

        self.assertEqual(self.db.purge_expired_deleted_documents(), 0)
        self.assertEqual(self.db.list_deleted_documents()[0]["id"], document_id)


if __name__ == "__main__":
    unittest.main()

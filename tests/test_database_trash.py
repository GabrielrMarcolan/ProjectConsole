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


class SessionAccountRefreshTests(unittest.TestCase):
    """The logged-in session follows account changes (heartbeat)."""

    def test_changes_apply_and_a_disabled_account_is_logged_out(self):
        from types import SimpleNamespace
        from unittest import mock
        from app import qt_app
        window = SimpleNamespace(user={"id": 7, "clearance": 5, "division": "PESQUISA", "role": "AGENT"},
                                 auth=mock.Mock(), ACCOUNT_FIELDS=qt_app.MainWindow.ACCOUNT_FIELDS)
        refresh = qt_app.MainWindow._refresh_account
        self.assertTrue(refresh(window, {"id": 7, "active": 1, "clearance": 2, "division": "CONQUISTA",
                                         "role": "AGENT"}))
        self.assertEqual((window.user["clearance"], window.user["division"]), (2, "CONQUISTA"))
        with mock.patch.object(qt_app.QMessageBox, "warning") as warning:
            self.assertFalse(refresh(window, {"id": 7, "active": 0}))
            self.assertFalse(refresh(window, {}))          # only one message / logout
        warning.assert_called_once()
        window.auth.logout.assert_called_once()


class DocumentChangeRulesTests(unittest.TestCase):
    """Edit / delete follow the same rule as reading (clearance AND division);
    restoring is for administrators."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp_dir.name) / "rules.sqlite3")
        self.admin = self.db.create_user("admin", "Admin", "a-secure-password", rank="AGENTE",
                                         clearance=3, role="ADMIN")
        self.research = self.db.create_user("pesq", "Pesq", "a-secure-password", rank="AGENTE",
                                            clearance=3, division="PESQUISA")
        self.conquest_doc = self.db.create_document("Plano", "GENERAL", "CONQUISTA", 1, "body", self.admin)
        self.general_doc = self.db.create_document("Aviso", "GENERAL", "GENERAL", 1, "body", self.admin)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_other_divisions_documents_cant_be_edited_or_deleted(self):
        researcher = dict(self.db.get_user(self.research))
        self.assertFalse(self.db.can_access_document(researcher, self.db.get_document(self.conquest_doc)))
        with self.assertRaises(PermissionError):
            self.db.delete_document(self.conquest_doc, self.research)   # console DELETE <id>
        with self.assertRaises(PermissionError):
            self.db.edit_document(self.conquest_doc, "x", "y", 1, self.research)
        self.assertIsNotNone(self.db.get_document(self.conquest_doc))
        self.db.edit_document(self.general_doc, "Aviso 2", "body", 2, self.research)
        self.db.delete_document(self.general_doc, self.research)

    def test_editing_cant_raise_a_document_above_your_clearance(self):
        with self.assertRaises(PermissionError):
            self.db.edit_document(self.general_doc, "Aviso", "body", 4, self.research)
        with self.assertRaises(ValueError):
            self.db.edit_document(self.general_doc, "Aviso", "body", 9, self.admin)

    def test_admins_file_at_any_level_and_only_they_restore(self):
        top = self.db.create_document("Topo", "GENERAL", "GENERAL", 5, "body", self.admin)   # admin at L3
        self.db.edit_document(self.conquest_doc, "Plano", "body", 5, self.admin)
        self.db.delete_document(top, self.admin)
        with self.assertRaises(PermissionError):
            self.db.restore_document(top, self.research)
        self.assertTrue(self.db.restore_document(top, self.admin))


if __name__ == "__main__":
    unittest.main()

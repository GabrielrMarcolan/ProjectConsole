import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QSplitter, QWidget
from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QImage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from qt_app import (
    CONSOLE_HELP,
    CRTOverlay,
    DEFAULT_TEMPLATE_BODY_PATTERN,
    MainWindow,
)


class _Auth:
    _db = object()
    _user = {"id": 1, "role": "ADMIN", "clearance": 5, "display_name": "Test"}
    status = "DATABASE ONLINE"

    def __init__(self):
        self.requests = []

    def run_background(self, operation, success, failure):
        self.requests.append((operation, success, failure))
        return False

    def logout(self):
        pass


class QtAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_main_window_builds_workspace_and_console(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            self.assertEqual(window.workspace_tabs.count(), 2)
            self.assertEqual(window.pages.count(), 8)
            self.assertEqual(window.workspace_tabs.tabText(1), "CONSOLE")
            self.assertTrue(window.windowFlags() & Qt.WindowType.FramelessWindowHint)
            self.assertEqual(window.title_bar.title.text(), window.windowTitle())
            self.assertIs(window.app_status_bar.parentWidget(), window.window_shell)
            self.assertTrue(window.app_status_bar.isSizeGripEnabled())
            self.assertEqual(window.page_names[3], "ADMIN MAP")
            self.assertFalse(hasattr(window, "operations_table"))
            self.assertEqual(window.map_action.count(), 7)
            self.assertIn("1 BP total", window.map_action.itemText(1))
            self.assertEqual(window.map_action.itemData(0), "manual_recon")
            self.assertTrue(window.overview_notifications_button.text().startswith("OPEN"))
            self.assertGreater(window.message_bubble_layout.count(), 0)
        finally:
            window.close()

    def test_frameless_window_detects_native_resize_edges(self):
        self.assertEqual(
            MainWindow._resize_edges_at(QPoint(2, 2), QSize(100, 100)),
            Qt.Edge.LeftEdge | Qt.Edge.TopEdge,
        )
        self.assertEqual(
            MainWindow._resize_edges_at(QPoint(98, 50), QSize(100, 100)),
            Qt.Edge.RightEdge,
        )

    def test_console_refresh_uses_one_database_request(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            auth.requests.clear()
            window._refresh_all()
            self.assertEqual(len(auth.requests), 1)
        finally:
            window.close()

    def test_audit_log_hides_moon_identity_from_other_roles(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            row = {
                "username": "classified-user",
                "role": "MOON",
                "actor_id": 7,
                "action": "USER_UPDATE",
                "object_type": "user",
                "object_id": 7,
                "details": "role=MOON",
                "created_at": "2025-01-01",
            }
            output = window._format_audit_log([row])
            self.assertIn("CLASSIFIED: USER_UPDATE", output)
            self.assertNotIn("classified-user", output)
            self.assertNotIn("role=MOON", output)
        finally:
            window.close()

    def test_crt_toggle_persists_and_overlay_does_not_block_input(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            with patch("qt_app.save_app_preferences") as save_preferences:
                window.crt_toggle.setChecked(not window.crt_toggle.isChecked())
                enabled = window.crt_toggle.isChecked()
                self.assertEqual(window.crt_overlays[0].isHidden(), not enabled)
                save_preferences.assert_called_once_with(crt_filter=enabled)
            self.assertTrue(
                window.crt_overlays[0].testAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents
                )
            )
            self.assertTrue(
                window.crt_overlays[1].testAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents
                )
            )
            self.assertTrue(all(isinstance(overlay, CRTOverlay) for overlay in window.crt_overlays))
        finally:
            window.close()

    def test_crt_overlay_renders_scanline_and_tracking_detail(self):
        overlay = CRTOverlay()
        overlay.resize(240, 140)
        overlay.show()
        self.application.processEvents()
        cached_layer = overlay._static_layer.cacheKey()
        overlay.tracking_y = 50
        overlay._advance_effect()
        self.assertEqual(overlay._static_layer.cacheKey(), cached_layer)
        self.assertGreaterEqual(overlay.timer.interval(), 90)
        image = QImage(240, 140, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.white)
        overlay.render(image)

        colors = {
            image.pixelColor(x, y).rgba()
            for x in range(0, image.width(), 3)
            for y in range(0, image.height(), 2)
        }
        self.assertGreater(len(colors), 10)
        self.assertTrue(
            overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        )
        overlay.close()

    def test_crt_frame_and_overlays_follow_initial_and_resized_window(self):
        window = MainWindow(_Auth())
        try:
            window.resize(1100, 720)
            with patch("qt_app.save_app_preferences"):
                window.set_crt_filter(True)
            window.show()
            self.application.processEvents()
            self.assertTrue(window.crt_frame_header.isVisible())
            for overlay in window.crt_overlays:
                self.assertEqual(overlay.geometry(), overlay.parentWidget().rect())

            window.resize(1400, 900)
            self.application.processEvents()
            for overlay in window.crt_overlays:
                self.assertEqual(overlay.geometry(), overlay.parentWidget().rect())
        finally:
            window.close()

    def test_crt_uses_active_theme_color_and_readable_tracking_alpha(self):
        overlay = CRTOverlay()
        overlay.resize(100, 100)
        original_layer = overlay._static_layer.cacheKey()
        overlay.set_tint("#75dfff")
        self.assertEqual(overlay.tint.name(), "#75dfff")
        self.assertNotEqual(overlay._static_layer.cacheKey(), original_layer)
        window = MainWindow(_Auth())
        try:
            window.theme_selector.setCurrentText("Ice Blue")
            with patch("qt_app.save_app_preferences"), patch("qt_app.install_styles"):
                window.apply_selected_theme()
            self.assertTrue(all(
                item.tint.name() == "#75dfff" for item in window.crt_overlays
            ))
            window._set_crt_window_style(True)
            self.assertIn("#75dfff", window.window_shell.styleSheet())
        finally:
            window.close()

    def test_console_help_is_grouped_and_migrations_have_aliases(self):
        self.assertIn("NAVIGATION\n", CONSOLE_HELP)
        self.assertIn("DOCUMENT ARCHIVE\n", CONSOLE_HELP)
        self.assertIn("SYSTEM\n", CONSOLE_HELP)
        window = MainWindow(_Auth())
        try:
            window.console_input.setText("HELP")
            window.execute_console_command()
            help_output = window.console_output.toPlainText()
            self.assertIn("DOCUMENT ARCHIVE", help_output)
            self.assertIn("\n  SEARCH <text>", help_output)

            with patch.object(window.nav, "setCurrentRow") as set_row:
                window.console_input.setText("MAP ADMIN")
                window.execute_console_command()
                set_row.assert_called_once_with(3)
            with patch.object(window, "refresh_users"):
                window.console_input.setText("USER")
                window.execute_console_command()
            self.assertEqual(window.nav.currentRow(), 7)
        finally:
            window.close()

    def test_overview_notification_preview_and_msn_message_bubbles(self):
        window = MainWindow(_Auth())
        try:
            window._show_notifications((
                [{
                    "id": 11, "title": "New message", "category": "MESSAGE",
                    "body": "Hello", "created_at": "today", "read_at": None,
                }],
                1,
            ))
            self.assertIn("1 UNREAD", window.overview_notifications_button.text())
            self.assertIn("New message", window.overview_notifications.item(0).text())
            self.assertEqual(
                window.notification_list.currentItem().data(Qt.ItemDataRole.UserRole)["id"],
                11,
            )
            window._show_messages([
                {"id": 1, "sender_id": 1, "message_text": "Hi",
                 "created_at": "today", "display_name": "Test"},
                {"id": 2, "sender_id": 2, "message_text": "Hello",
                 "created_at": "today", "display_name": "Contact"},
            ])
            bodies = window.message_contents.findChildren(QLabel, "messageBody")
            self.assertEqual([body.text() for body in bodies], ["Hi", "Hello"])
            self.assertEqual(window.message_contents.findChildren(
                QWidget, "ownMessage"
            ).__len__(), 1)
            window.conversation_list.addItem("DM // Alice")
            window.conversation_list.addItem("GROUP // Team")
            window._filter_conversations("alice")
            self.assertFalse(window.conversation_list.item(0).isHidden())
            self.assertTrue(window.conversation_list.item(1).isHidden())
        finally:
            window.close()

    def test_map_info_panel_adjusts_to_title_width(self):
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(QWidget())
        info = QPlainTextEdit()
        splitter.addWidget(info)
        splitter.resize(900, 240)
        splitter.show()
        self.application.processEvents()

        MainWindow._fit_info_panel(splitter, info, "Short title")
        short_width = splitter.sizes()[1]
        MainWindow._fit_info_panel(
            splitter, info, "A considerably longer territory title that needs room"
        )
        long_width = splitter.sizes()[1]
        self.assertGreater(long_width, short_width)
        splitter.close()

    def test_console_supports_identity_and_read_access_is_checked(self):
        window = MainWindow(_Auth())
        try:
            window.console_input.setText("WHOAMI")
            window.execute_console_command()
            self.assertIn("Test // ADMIN // CLEARANCE 5", window.console_output.toPlainText())

            document = {"id": 9, "deleted_at": None}
            window.db = SimpleNamespace(
                get_document=lambda _document_id: document,
                can_access_document=lambda _user, _document: False,
            )
            with self.assertRaises(PermissionError):
                window._get_accessible_document(9)

            window.db = SimpleNamespace(
                get_document=lambda _document_id: document,
                get_template_document=lambda _name, _number: document,
                list_documents=lambda *_args, **_kwargs: [
                    {"id": 9, "title": "Field Notes", "legacy_name": "field-notes.txt"}
                ],
                can_access_document=lambda _user, _document: True,
            )
            self.assertIs(window._resolve_document_reference("Field Notes"), document)
            self.assertIs(window._resolve_document_reference("CASE:17"), document)
            self.assertIs(
                window._resolve_document_reference("field-notes.txt"), document
            )
        finally:
            window.close()

    def test_template_preview_includes_samples_missing_fields_and_indentation(self):
        preview = MainWindow._template_preview(
            [
                {"key": "notes", "label": "Notes", "type": "multiline", "indent": 2},
                {"key": "severity", "label": "Severity", "type": "choice",
                 "options": ["LOW", "HIGH"]},
            ],
            "{title}\n{notes}\n{severity}\n{unknown}",
        )
        self.assertIn("Sample Document Title", preview)
        self.assertIn("  Sample Notes", preview)
        self.assertIn("LOW", preview)
        self.assertIn("[unknown_MISSING]", preview)

    def test_template_default_uses_only_available_fields_and_unknowns_are_reported(self):
        self.assertEqual(
            MainWindow._unknown_template_fields([], DEFAULT_TEMPLATE_BODY_PATTERN),
            [],
        )
        self.assertEqual(
            MainWindow._unknown_template_fields(
                [{"key": "report_no"}],
                "{title}\n{report_no}\n{subject}\n{details}",
            ),
            ["details", "subject"],
        )


if __name__ == "__main__":
    unittest.main()

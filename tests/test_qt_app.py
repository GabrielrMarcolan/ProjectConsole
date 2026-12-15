try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import (
    QApplication, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QSplitter, QWidget,
)
from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from qt_app import (
    CONSOLE_HELP,
    CRTOverlay,
    CRTTextChromaEffect,
    DEFAULT_TEMPLATE_BODY_PATTERN,
    MainWindow,
    THEMES,
    render_template_body,
)



def _run_now(operation, success, _failure):
    """A worker that runs at once. A timer of the window (pictures, heartbeat, update check)
    reaching a test's stub database is skipped instead of printing its traceback."""
    try:
        result = operation()
    except AttributeError as error:
        if "connect" not in str(error):
            raise
        return True
    success(result)
    return True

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


class TemplateBodyTests(unittest.TestCase):
    def test_only_field_placeholders_are_filled(self):
        # str.format refused '{Status: OK}' and crashed on '{title.x}'
        # (the form closed and what the player typed was lost).
        body = render_template_body("{title} | {Status: OK} | {{x}} | {title.x} | {n}",
                                    {"title": "Relatorio", "n": 7})
        self.assertEqual(body, "Relatorio | {Status: OK} | {x} | {title.x} | 7")
        with self.assertRaises(KeyError):
            render_template_body("{missing}", {"title": "x"})


class GradeChoiceTests(unittest.TestCase):
    def test_managers_are_offered_grades_up_to_their_own(self):
        manager = SimpleNamespace(user={"role": "AGENT", "credit_grade": "AGENTE"})
        self.assertEqual(MainWindow._grades_you_can_give(manager), ["RECRUTA", "AGENTE"])
        self.assertEqual(MainWindow._grades_you_can_give(manager, keep="ESPECIALISTA"),
                         ["RECRUTA", "AGENTE", "ESPECIALISTA"])          # an agent's current grade stays
        gm = SimpleNamespace(user={"role": "ADMIN", "credit_grade": "RECRUTA"})
        self.assertEqual(len(MainWindow._grades_you_can_give(gm)), 6)


class QtAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_main_window_builds_workspace_and_console(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            self.assertEqual(window.workspace_tabs.count(), 2)
            self.assertEqual(window.pages.count(), 14)  # ... FICHAS, RESEARCH, SOUNDBOARD, MAP EDITOR
            self.assertEqual(window.page_names[9], "SESSION")
            self.assertEqual(window.page_names[10], "FICHAS")
            self.assertEqual(window.workspace_tabs.tabText(1), "CONSOLE")
            self.assertTrue(window.windowFlags() & Qt.WindowType.FramelessWindowHint)
            self.assertEqual(window.title_bar.title.text(), window.windowTitle())
            self.assertIs(window.app_status_bar.parentWidget(), window.window_shell)
            self.assertTrue(window.app_status_bar.isSizeGripEnabled())
            self.assertEqual(window.page_names[3], "ADMIN MAP")
            self.assertEqual(window.page_names[4], "MESSENGER")
            self.assertEqual(window.page_names[8], "PREFERENCES")
            self.assertEqual(window.nav.item(4).text(), "MESSENGER")
            self.assertNotIn("MSN", window.messenger_title.text())
            self.assertEqual(window.messenger_account_status.alignment(),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.assertFalse(hasattr(window, "operations_table"))
            self.assertEqual(window.map_action.count(), 7)
            self.assertIn("1 BP total", window.map_action.itemText(1))
            self.assertEqual(window.map_action.itemData(0), "manual_recon")
            self.assertEqual(window.map_side_tabs.tabText(0), "DETAILS")
            self.assertEqual(window.map_side_tabs.tabText(1), "PLOTS")
            self.assertEqual(window.map_side_tabs.tabText(2), "ATTENDEES")
            self.assertTrue(window.map_side_tabs.usesScrollButtons())
            self.assertGreaterEqual(window.map_side_tabs.minimumWidth(), 280)
            self.assertTrue(window.map_admin_controls.isHidden())
            window.map_admin_tools_toggle.setChecked(True)
            self.assertFalse(window.map_admin_controls.isHidden())
            self.assertEqual(window.presence_timer.interval(), 5000)
            self.assertEqual(window.poll_timer.interval(), 2000)
            self.assertTrue(window.overview_notifications_button.text().startswith("OPEN"))
            self.assertGreater(window.message_bubble_layout.count(), 0)
        finally:
            window.close()

    def test_crt_turns_the_window_into_a_rounded_monitor(self):
        window = MainWindow(_Auth())
        try:
            window.resize(1000, 700)
            window.show()
            window._set_crt_window_style(True)
            self.application.processEvents()
            self.assertTrue(window.monitor_frame.monitor)
            # Opaque (a translucent window lagged and flashed while resizing);
            # the rounded corners are a window mask.
            self.assertFalse(window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
            self.assertFalse(window.mask().isEmpty())
            self.assertFalse(window.mask().contains(QPoint(0, 0)))          # the corner is cut off
            self.assertTrue(window.mask().contains(QPoint(500, 690)))
            window.resize(1100, 760)
            self.application.processEvents()
            self.assertTrue(window.mask().contains(QPoint(1050, 380)))      # follows the new size
            window._set_crt_window_style(False)
            self.assertTrue(window.mask().isEmpty())                       # flat window: square
            window._set_crt_window_style(True)
            # Title bar sits in the bezel, above (outside) the screen.
            screen = window.crt_screen_rect()
            self.assertGreater(screen.left(), 10)
            self.assertGreater(window.height() - screen.bottom(), 30)
            self.assertLess(window.title_bar.geometry().bottom(), screen.top())
            self.assertFalse(window.crt_frame_header.isVisible())
            window._set_crt_window_style(False)
            self.application.processEvents()
            self.assertFalse(window.monitor_frame.monitor)
            self.assertEqual(
                window.monitor_frame.layout().contentsMargins().left(), 0
            )
        finally:
            window.close()

    def test_map_shows_personal_bp_and_admin_operation_bp(self):
        player_auth = _Auth()
        player_auth._user = {
            "id": 2, "role": "PLAYER", "clearance": 2,
            "display_name": "Test Player",
        }
        player = MainWindow(player_auth)
        try:
            player._show_map_plots((
                [], [], [{"id": 2, "balance": 5}],
                {
                    "status": "ACTIVE", "present": True,
                    "attendees": [{
                        "id": 2, "display_name": "Test Player",
                        "username": "player", "balance": 5,
                    }],
                },
                {2},
            ))
            self.assertEqual(player.map_bp_status.text(), "YOUR OPERATION BP // 5 BP")
            self.assertEqual(player.map_attendees_table.rowCount(), 1)
            self.assertEqual(player.map_attendees_table.item(0, 3).text(), "5")
            self.assertEqual(player.map_attendees_table.item(0, 4).text(), "ONLINE")
        finally:
            player.close()

        admin = MainWindow(_Auth())
        try:
            admin._show_map_plots((
                [], [{"id": 8, "name": "Field Commander", "balance": 3}],
                [], {
                    "status": "ACTIVE",
                    "attendees": [
                        {
                            "id": 2, "display_name": "Player One",
                            "username": "player", "balance": 4,
                        },
                        {
                            "id": 3, "display_name": "Second Player",
                            "username": "second", "balance": 2,
                        },
                    ],
                },
                {3},
            ))
            self.assertEqual(
                admin.map_bp_status.text(),
                "PLAYER OPERATION BP // 6 TOTAL ACROSS 2 ATTENDEES",
            )
            self.assertIn("3 BP", admin.map_npc.itemText(1))
            self.assertEqual(admin.map_attendees_table.rowCount(), 2)
            self.assertEqual(admin.map_attendees_table.item(0, 3).text(), "4")
            self.assertEqual(admin.map_attendees_table.item(0, 4).text(), "OFFLINE")
            self.assertEqual(admin.map_attendees_table.item(1, 4).text(), "ONLINE")
        finally:
            admin.close()

    def test_admin_can_delete_selected_plot_from_map_plot_list(self):
        admin = MainWindow(_Auth())
        try:
            plot = {
                "id": 41,
                "name": "Unused Outpost",
                "owner": "NEUTRAL",
                "actual_owner": "NEUTRAL",
                "custom_color": None,
                "mission_title": "",
                "polygon": [(10, 10), (40, 10), (40, 40), (10, 40)],
            }
            admin._show_map_plots(([plot], [], [], None, set()))
            # Loading the map no longer auto-selects the first plot.
            self.assertFalse(admin.delete_plot_button.isEnabled())
            admin.select_map_plot(41)
            self.assertTrue(admin.delete_plot_button.isEnabled())
            # A refresh keeps the selected plot instead of jumping to row 0.
            admin._show_map_plots(([plot], [], [], None, set()))
            self.assertEqual(admin._rows.get("plot"), 41)
            self.assertTrue(admin.delete_plot_button.isEnabled())
            request_count = len(admin.auth.requests)
            with patch(
                "qt_app.QMessageBox.question",
                return_value=QMessageBox.StandardButton.Yes,
            ), patch.object(admin.operations, "delete_plot") as delete:
                admin.delete_plot_button.click()
                operation, success, _failure = admin.auth.requests[-1]
                operation()
                delete.assert_called_once_with(41, 1)
                success(None)
                self.assertEqual(
                    len(admin.auth.requests), request_count + 2
                )

            player_auth = _Auth()
            player_auth._user = {
                "id": 2, "role": "PLAYER", "clearance": 2,
                "display_name": "Test Player",
            }
            player = MainWindow(player_auth)
            try:
                self.assertFalse(hasattr(player, "delete_plot_button"))
            finally:
                player.close()
        finally:
            admin.close()

        player_auth = _Auth()
        player_auth._user = {
            "id": 2, "role": "PLAYER", "clearance": 2,
            "display_name": "Test Player",
        }
        player = MainWindow(player_auth)
        try:
            self.assertFalse(player.map_action.model().item(3).isEnabled())
        finally:
            player.close()

    def test_frameless_window_detects_native_resize_edges(self):
        self.assertEqual(
            MainWindow._resize_edges_at(QPoint(2, 2), QSize(100, 100)),
            Qt.Edge.LeftEdge | Qt.Edge.TopEdge,
        )
        self.assertEqual(
            MainWindow._resize_edges_at(QPoint(98, 50), QSize(100, 100)),
            Qt.Edge.RightEdge,
        )

    def test_resize_cursor_changes_only_with_the_edge(self):
        from unittest import mock
        window = MainWindow(_Auth())
        try:
            with mock.patch.object(QApplication, "setOverrideCursor") as push,                     mock.patch.object(QApplication, "restoreOverrideCursor") as pop:
                for _move in range(5):                                   # many moves on one edge: one change
                    window._set_resize_cursor(Qt.Edge.RightEdge)
                self.assertEqual(push.call_count, 1)
                self.assertEqual(push.call_args.args[0], Qt.CursorShape.SizeHorCursor)
                window._set_resize_cursor(Qt.Edge.BottomEdge | Qt.Edge.RightEdge)
                self.assertEqual(push.call_args.args[0], Qt.CursorShape.SizeFDiagCursor)
                window._set_resize_cursor(Qt.Edge(0))
                window._set_resize_cursor(Qt.Edge(0))
                self.assertEqual((push.call_count, pop.call_count), (2, 2))   # balanced
            window.showMaximized()
            self.application.processEvents()
            self.assertTrue(window.mask().isEmpty())                      # maximized: no rounded mask
        finally:
            window.close()

    def test_no_page_makes_the_window_too_big_to_shrink(self):
        # The MAP EDITOR's one-row toolbar made the whole window refuse to be
        # smaller than 1508 x 872: dragging its edge inward pushed the window
        # around instead of resizing it.
        window = MainWindow(_Auth())
        try:
            window.show()
            window.showNormal()
            self.application.processEvents()
            from PySide6.QtWidgets import QStackedWidget
            stack = next(found for found in window.findChildren(QStackedWidget) if found.count() >= 14)
            widths = {index: stack.widget(index).minimumSizeHint().width() for index in range(stack.count())}
            heights = {index: stack.widget(index).minimumSizeHint().height() for index in range(stack.count())}
            editor = 13
            others = [width for index, width in widths.items() if index != editor]
            # (Pixel sizes depend on the fonts, so compare with the other pages.)
            self.assertLessEqual(widths[editor], max(others) + 60)
            self.assertLessEqual(heights[editor], max(h for i, h in heights.items() if i != editor))
        finally:
            window.close()

    def test_dragging_the_edge_paints_light_until_it_pauses(self):
        window = MainWindow(_Auth())
        try:
            window.show()
            window.showNormal()
            window._set_crt_window_style(True)
            self.application.processEvents()
            window._live_resize_step()
            self.assertTrue(window.monitor_frame.live_resize)
            window._live_resize_timer.stop()
            window._live_resize_done()
            self.assertFalse(window.monitor_frame.live_resize)
        finally:
            window.close()

    def test_dragging_the_edge_freezes_the_pages_until_the_button_is_released(self):
        window = MainWindow(_Auth())
        try:
            window.show()
            window.showNormal()
            window.resize(1300, 950)
            self.application.processEvents()
            window._left_button_down = lambda: True
            window._edge_drag = True
            window.resize(1250, 930)                                       # a step of the drag
            self.application.processEvents()
            self.assertTrue(window._resize_cover.isVisible())
            self.assertFalse(window.window_shell.isVisible())
            window._live_resize_done()                                     # paused, still holding
            self.assertTrue(window._resize_cover.isVisible())
            window._left_button_down = lambda: False
            window._live_resize_done()                                     # released
            self.assertTrue(window.window_shell.isVisible())
            self.assertFalse(window._resize_cover.isVisible())
            self.assertIs(window.monitor_frame.screen_widget, window.window_shell)
            self.assertFalse(window._edge_drag)
            window.resize(1200, 900)                                       # a plain resize: no freeze
            self.application.processEvents()
            self.assertTrue(window.window_shell.isVisible())
        finally:
            window.close()

    def test_flow_layout_remembers_heights_until_its_items_change(self):
        from qt_app import FlowLayout
        holder = QWidget()
        flow = FlowLayout(holder)
        for text in ("ONE", "TWO", "THREE"):
            flow.addWidget(QPushButton(text))
        narrow = flow.heightForWidth(40)
        self.assertEqual(flow.heightForWidth(40), narrow)
        self.assertLess(flow.heightForWidth(2000), narrow)          # wide: one row
        flow.addWidget(QPushButton("FOUR"))
        self.assertGreater(flow.heightForWidth(40), narrow)          # a new item: worked out again

    def test_console_refresh_uses_one_database_request(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            auth.requests.clear()
            window._refresh_all()
            self.assertEqual(len(auth.requests), 1)
            # The result used to crash _show_operations (3-item tuple).
            _operation, success, _failure = auth.requests[0]
            success(([], (None, [], [], [], None)))
            self.assertEqual(window.operation_status.text(), "NO ACTIVE OPERATION")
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
            # 11.0.20: the masking moved to app/audit.py (the dialog reads audit.read_log).
            import audit
            output = audit.format_log([audit.mask_row(row, window.user, lambda _row: True)])
            self.assertIn("CLASSIFIED: USER_UPDATE", output)
            self.assertNotIn("classified-user", output)
            self.assertNotIn("role=MOON", output)
        finally:
            window.close()

    def test_audit_log_hides_documents_the_viewer_cant_open(self):
        # Clearance 3 opens the audit log: it showed the titles of clearance-5
        # documents (and of other divisions), which READ won't even confirm exist.
        import tempfile
        from app.database import LSHDatabase
        with tempfile.TemporaryDirectory() as folder:
            auth = _Auth()
            auth._db = LSHDatabase(Path(folder) / "audit.sqlite3")
            auth._user = {"id": 2, "role": "AGENT", "clearance": 3, "division": "PESQUISA",
                          "display_name": "Pesquisadora"}
            window = MainWindow(auth)
            try:
                def entry(doc_id, title, clearance, division):
                    return {"username": "gm", "role": "ADMIN", "actor_id": 1, "action": "DOCUMENT_CREATE",
                            "object_type": "document", "object_id": doc_id, "details": f"title={title}",
                            "created_at": "2026-01-01", "doc_clearance": clearance, "doc_division": division}

                import audit                   # (11.0.20: the rule moved to app/audit.py)

                def formatted(rows):
                    return audit.format_log([
                        audit.mask_row(row, window.user, lambda r: audit.document_visible(auth._db, window.user, r))
                        for row in rows])

                output = formatted([
                    entry(9, "Projeto Omega", 5, "GENERAL"), entry(10, "Relatorio aberto", 2, "GENERAL"),
                    entry(11, "Plano da Conquista", 1, "CONQUISTA"), entry(12, "Apagado de vez", None, None),
                ])
                self.assertIn("Relatorio aberto", output)
                for hidden in ("Projeto Omega", "#9", "Plano da Conquista", "Apagado de vez"):
                    self.assertNotIn(hidden, output)
                self.assertEqual(output.count("details classified"), 3)
                window.user = {**window.user, "role": "ADMIN"}            # the GM sees everything
                self.assertIn("Projeto Omega", formatted([entry(9, "Projeto Omega", 5, "GENERAL")]))
            finally:
                window.close()

    def test_notifications_show_other_players_text_as_typed(self):
        # A chat message '<h1>oi</h1>' reached the notification panel as a heading.
        window = MainWindow(_Auth())
        try:
            for label in (window.notification_title, window.notification_body):
                self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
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
            self.assertEqual(len(window.crt_overlays), 1)
            self.assertIs(window.crt_overlays[0].parentWidget(), window)
            self.assertIsInstance(window.crt_overlays[0], CRTOverlay)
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
        self.assertEqual(overlay.timer.interval(), 90)
        overlay.close()

    def test_crt_frame_and_overlays_follow_initial_and_resized_window(self):
        window = MainWindow(_Auth())
        try:
            window.resize(1100, 720)
            with patch("qt_app.save_app_preferences"):
                window.set_crt_filter(True)
            window.show()
            self.application.processEvents()
            self.assertFalse(window.crt_overlays[0].isHidden())
            # The tube effects cover the screen only, not the plastic bezel.
            self.assertEqual(window.crt_overlays[0].geometry(), window.crt_screen_rect())
            self.assertTrue(window.rect().contains(window.crt_screen_rect()))
            self.assertNotEqual(window.crt_overlays[0].geometry(), window.rect())

            window.resize(1400, 900)
            self.application.processEvents()
            for overlay in window.crt_overlays:
                self.assertEqual(overlay.geometry(), window.crt_screen_rect())
        finally:
            window.close()

    def test_workspace_tab_switch_does_not_reposition_full_window_crt_overlay(self):
        window = MainWindow(_Auth())
        try:
            window.resize(900, 600)
            window.show()
            self.application.processEvents()
            overlay = window.crt_overlays[0]
            with patch.object(
                overlay, "setGeometry", wraps=overlay.setGeometry
            ) as set_geometry, patch.object(
                overlay, "raise_", wraps=overlay.raise_
            ) as raise_overlay:
                window.workspace_tabs.setCurrentIndex(1)
                self.application.processEvents()
                window.workspace_tabs.setCurrentIndex(0)
                self.application.processEvents()
            set_geometry.assert_not_called()
            raise_overlay.assert_not_called()
        finally:
            window.close()

    def test_preferences_controls_tune_and_persist_crt_effects(self):
        window = MainWindow(_Auth())
        try:
            with patch("qt_app.save_app_preferences") as save_preferences:
                window.crt_intensity_slider.setValue(135)
                self.assertEqual(window.crt_overlays[0].intensity, 135)
                self.assertEqual(window.crt_intensity_label.text(), "135%")
                window.crt_grain_slider.setValue(75)
                window.crt_vignette_slider.setValue(65)
                window.crt_chroma_slider.setValue(40)
                previous_layer = window.crt_overlays[0]._static_layer.cacheKey()
                window.crt_scanlines_slider.setValue(80)
                window.crt_scanline_thickness_slider.setValue(2)
                window.crt_text_chroma_slider.setValue(55)
                window.crt_curvature_slider.setValue(50)
                self.assertEqual(window.crt_overlays[0].grain, 75)
                self.assertEqual(window.crt_overlays[0].vignette, 65)
                self.assertEqual(window.crt_overlays[0].chroma, 40)
                self.assertEqual(window.crt_overlays[0].scanlines, 80)
                self.assertEqual(window.crt_overlays[0].scanline_thickness, 2)
                self.assertNotEqual(
                    window.crt_overlays[0]._static_layer.cacheKey(),
                    previous_layer,
                )
                window.save_crt_display_preferences()
                save_preferences.assert_called_once_with(
                    crt_intensity=135, crt_grain=75,
                    crt_vignette=65, crt_chroma=40, crt_scanlines=80,
                    crt_scanline_thickness=2, crt_text_chroma=55,
                    crt_curvature=50,
                )
        finally:
            window.close()

    def test_crt_uses_active_theme_color_and_readable_tracking_alpha(self):
        overlay = CRTOverlay()
        overlay.resize(100, 100)
        original_layer = overlay._static_layer.cacheKey()
        overlay.set_tint("#75dfff")
        self.assertEqual(overlay.tint.name(), "#75dfff")
        self.assertNotEqual(overlay._static_layer.cacheKey(), original_layer)
        static_layer = overlay._static_layer.cacheKey()
        overlay.set_effect_levels(scanlines=80)
        self.assertEqual(overlay.scanlines, 80)
        self.assertNotEqual(overlay._static_layer.cacheKey(), static_layer)
        static_layer = overlay._static_layer.cacheKey()
        overlay.set_effect_levels(scanline_thickness=2)
        self.assertEqual(overlay.scanline_thickness, 2)
        self.assertNotEqual(overlay._static_layer.cacheKey(), static_layer)
        window = MainWindow(_Auth())
        try:
            window.theme_selector.setCurrentText("Ice Blue")
            with patch("qt_app.save_app_preferences"), patch("qt_app.install_styles"):
                window.apply_selected_theme()
            self.assertTrue(all(
                item.tint.name() == "#75dfff" for item in window.crt_overlays
            ))
            window._set_crt_window_style(True)
            self.assertEqual(window.monitor_frame.accent.name(), "#75dfff")
            self.assertIn("#75dfff", window.title_bar.styleSheet())
            self.assertEqual(window.map_canvas.accent.name(), "#75dfff")
        finally:
            window.close()

    def test_scanline_thickness_changes_band_height_and_spacing(self):
        overlay = CRTOverlay(scanlines=100, scanline_thickness=1, vignette=0)
        # Measure the scanlines alone: no rounded tube corners in the sample.
        overlay.set_rounded(False)
        overlay.resize(90, 90)
        overlay._rebuild_static_layer(force=True)

        def on_white(layer):
            # Judge the layer the way it is seen: composited over content.
            image = QImage(layer.size(), QImage.Format.Format_RGB32)
            image.fill(Qt.GlobalColor.white)
            painter = QPainter(image)
            painter.drawPixmap(0, 0, layer)
            painter.end()
            return image

        thin = on_white(overlay._static_layer)
        overlay.set_effect_levels(scanline_thickness=3)
        thick = on_white(overlay._static_layer)

        def darkness(image, y):
            color = image.pixelColor(10, y)
            return color.red() + color.green() + color.blue()

        def dark_runs(image):
            runs = []
            for y in range(90):
                if darkness(image, y) < 600:
                    if not runs or y > runs[-1][-1] + 1:
                        runs.append([])
                    runs[-1].append(y)
            return runs

        thin_runs = dark_runs(thin)
        thick_runs = dark_runs(thick)
        self.assertGreater(max(map(len, thick_runs)), max(map(len, thin_runs)))
        self.assertGreater(
            thick_runs[1][0] - thick_runs[0][0],
            thin_runs[1][0] - thin_runs[0][0],
        )

    def test_preferences_page_and_console_command_open_the_same_workspace_page(self):
        window = MainWindow(_Auth())
        try:
            window.console_input.setText("PREFERENCES")
            window.execute_console_command()
            self.assertEqual(window.workspace_tabs.currentIndex(), 0)
            self.assertEqual(window.nav.currentRow(), 8)
            self.assertEqual(window.pages.currentIndex(), 8)
            self.assertIn("PREFERENCES", CONSOLE_HELP)
            console = window.workspace_tabs.widget(1)
            self.assertFalse(console.isAncestorOf(window.theme_selector))
            self.assertFalse(console.isAncestorOf(window.crt_toggle))
        finally:
            window.close()

    def test_open_console_destinations_target_their_correct_pages(self):
        window = MainWindow(_Auth())
        try:
            destinations = {
                "DOCUMENTS": 1,
                "OPERATIONS": 2,
                "MESSAGES": 4,
                "RESOURCES": 5,
                "NOTIFICATIONS": 6,
                "ADMIN": 7,
                "PREFERENCES": 8,
            }
            for name, row in destinations.items():
                with self.subTest(destination=name):
                    if name == "ADMIN":
                        with patch.object(window, "refresh_users"):
                            window.console_input.setText(f"OPEN {name}")
                            window.execute_console_command()
                    else:
                        window.console_input.setText(f"OPEN {name}")
                        window.execute_console_command()
                    self.assertEqual(window.nav.currentRow(), row)
                    self.assertEqual(window.workspace_tabs.currentIndex(), 0)
        finally:
            window.close()

    def test_resources_page_restores_standard_loadout_controls(self):
        window = MainWindow(_Auth())
        try:
            window.resize(900, 600)
            self.assertIsNone(window.page_widgets[5].findChild(QScrollArea))
            self.assertEqual(
                window.arsenal_list.parentWidget().objectName(),
                "settingsPanel",
            )
            self.assertEqual(
                window.loadout_list.parentWidget().objectName(),
                "settingsPanel",
            )
            window._show_resources((
                {"credit_grade": "AGENTE", "resources_balance": 10,
                 "data_balance": 5},
                [{"id": 4, "name": "Field Kit", "tier": 1,
                  "required_grade": "RECRUTA", "resource_cost": 2,
                  "data_cost": 1, "active": True}],
                [],
                [],
            ))
            self.assertEqual(window.arsenal_list.count(), 1)
            self.assertEqual(window.loadout_list.count(), 0)
            self.assertTrue(window.save_standard_loadout_button.isEnabled())
            self.assertTrue(window.apply_standard_loadout_button.isEnabled())
            self.assertTrue(window.arsenal_list.isEnabled())
            self.assertTrue(window.loadout_list.isEnabled())
            self.assertEqual(
                window.standard_loadout_status.text(),
                "NO STANDARD LOADOUT SAVED",
            )
        finally:
            window.close()

    def test_resources_rows_can_be_selected_with_crt_enabled(self):
        window = MainWindow(_Auth())
        try:
            window.resize(900, 600)
            window.nav.setCurrentRow(5)
            window._show_resources((
                {"credit_grade": "AGENTE", "resources_balance": 10,
                 "data_balance": 5},
                [
                    {"id": 4, "name": "Field Kit", "tier": 1,
                     "required_grade": "RECRUTA", "resource_cost": 2,
                     "data_cost": 1, "active": True},
                    {"id": 8, "name": "Signal Jammer", "tier": 2,
                     "required_grade": "AGENTE", "resource_cost": 3,
                     "data_cost": 2, "active": True},
                ],
                [{"id": 12, "name": "Field Kit", "tier": 1, "quantity": 1}],
                [],
            ))
            window.show()
            self.application.processEvents()
            item = window.arsenal_list.item(1)
            QTest.mouseClick(
                window.arsenal_list.viewport(),
                Qt.MouseButton.LeftButton,
                pos=window.arsenal_list.visualItemRect(item).center(),
            )
            self.assertEqual(window._rows["arsenal"], 8)
            self.assertTrue(window.acquire_item_button.isEnabled())
            self.assertEqual(window.acquire_item_button.text(), "ADD TO THE CART: Signal Jammer")
            with patch.object(window.operations, "acquire_arsenal_item") as acquire:
                window.acquire_item_button.click()
                window.auth.requests[-1][0]()
                acquire.assert_called_once_with(1, 8)
            window.arsenal_list.setCurrentRow(-1)
            self.assertFalse(window.acquire_item_button.isEnabled())
            item_widget = window.arsenal_list.itemWidget(window.arsenal_list.item(0))
            acquire_button = item_widget.findChild(QPushButton)
            self.assertEqual(acquire_button.text(), "ADD")
            with patch.object(window.operations, "acquire_arsenal_item") as acquire:
                acquire_button.click()
                window.auth.requests[-1][0]()
                acquire.assert_called_once_with(1, 4)
            with patch("qt_app.save_app_preferences"):
                window.set_crt_filter(True)
            self.application.processEvents()
            loadout_item = window.loadout_list.item(0)
            QTest.mouseClick(
                window.loadout_list.viewport(),
                Qt.MouseButton.LeftButton,
                pos=window.loadout_list.visualItemRect(loadout_item).center(),
            )
            self.assertEqual(window._rows["loadout"], 12)
            self.assertTrue(window.release_item_button.isEnabled())
            with patch.object(window.operations, "release_arsenal_item") as release, \
                    patch("qt_app.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
                window.release_item_button.click()
                window.auth.requests[-1][0]()
                release.assert_called_once_with(1, 12)
            window.loadout_list.setCurrentRow(-1)
            self.assertFalse(window.release_item_button.isEnabled())
            item_widget = window.loadout_list.itemWidget(window.loadout_list.item(0))
            remove_button = item_widget.findChild(QPushButton)
            with patch.object(window.operations, "release_arsenal_item") as release, \
                    patch("qt_app.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes) as ask:
                remove_button.click()
                ask.assert_not_called()                   # 10.24: the cart is free: nothing to ask
                window.auth.requests[-1][0]()
                release.assert_called_once_with(1, 12)
        finally:
            window.close()

    def test_text_chroma_reaches_buttons_and_lists_but_not_inputs(self):
        window = MainWindow(_Auth())
        try:
            window.show()
            self.application.processEvents()
            with patch("qt_app.save_app_preferences"):
                window.set_crt_filter(True)
            window.nav.setCurrentRow(6)
            window._show_notifications(([
                {"id": 3, "title": "New alert", "body": "Details",
                 "category": "SYSTEM", "created_at": "2026-01-01",
                 "read_at": None},
            ], 1))
            self.application.processEvents()
            button = next(
                widget for widget in window.findChildren(QPushButton)
                if widget.text() == "MARK READ"
            )
            window.crt_text_chroma_slider.setValue(0)
            window.crt_text_chroma_slider.setValue(55)
            self.application.processEvents()
            # Text you read gets the fringe, including buttons and lists...
            self.assertIn(button, window._crt_text_chroma_effects)
            self.assertIn(window.notification_list, window._crt_text_chroma_effects)
            # ...text you type does not.
            self.assertNotIn(window.doc_search, window._crt_text_chroma_effects)
            self.assertIsInstance(
                window._crt_text_chroma_effects[window.notification_title],
                CRTTextChromaEffect,
            )
        finally:
            window.close()

    def test_text_chroma_is_applied_only_while_crt_is_enabled(self):
        window = MainWindow(_Auth())
        try:
            panel = QWidget(window)
            panel.setGeometry(20, 20, 240, 70)
            panel.setStyleSheet("background: #102030")
            background_label = QLabel("Panel label", panel)
            background_label.setGeometry(8, 8, 200, 30)
            with patch("qt_app.save_app_preferences"):
                window.set_crt_filter(True)
                window.show()
                self.application.processEvents()
                window.crt_text_chroma_slider.setValue(65)
                self.application.processEvents()
                with_chroma = background_label.grab().toImage()
                self.assertIn(background_label, window._crt_text_chroma_effects)
                effect = window._crt_text_chroma_effects[background_label]
                window.crt_text_chroma_slider.setValue(0)
                self.application.processEvents()
                without_chroma = background_label.grab().toImage()
                self.assertIsInstance(effect, CRTTextChromaEffect)
                # Diagonal misconvergence: equal x and y offsets.
                self.assertEqual(effect.fringe_offset.y(), effect.fringe_offset.x())
                self.assertGreaterEqual(effect.fringe_offset.x(), 1)
                self.assertEqual(
                    effect.RED_PHOSPHOR, CRTTextChromaEffect.RED_PHOSPHOR
                )
                self.assertEqual(
                    effect.BLUE_PHOSPHOR, CRTTextChromaEffect.BLUE_PHOSPHOR
                )
                self.assertEqual(
                    without_chroma.pixelColor(190, 15),
                    with_chroma.pixelColor(190, 15),
                )
                window.nav.setCurrentRow(1)
                self.application.processEvents()
                self.assertTrue(all(
                    label.isVisible()
                    for label in window._crt_text_chroma_effects
                ))
                window.set_crt_filter(False)
                self.assertFalse(window._crt_text_chroma_effects)
                background_label.deleteLater()
                panel.deleteLater()
        finally:
            window.close()

    def test_map_dialog_boundary_save_reloads_dialog_plots(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            calls = []
            canvas = SimpleNamespace(
                draw_points=[(0, 0), (10, 0), (10, 10)],
                editing_boundary=False,
                cancel_drawing=lambda: calls.append("cancel"),
            )
            selected = {"id": None, "rows": {}}
            window._save_dialog_map_boundary(
                canvas, selected, window, lambda: calls.append("reload")
            )
            _operation, success, _failure = auth.requests[-1]
            success(None)
            self.assertEqual(calls, ["cancel", "reload"])
        finally:
            window.close()

    def test_text_chroma_fringes_glyphs_not_label_box(self):
        panel = QWidget()
        panel.setStyleSheet(
            "QWidget { background: #070b09; color: #d9e7de; font: 20px; }"
        )
        panel.resize(260, 60)
        label = QLabel("MMMM", panel)
        label.setGeometry(10, 10, 240, 40)
        panel.show()
        self.application.processEvents()
        plain = panel.grab().toImage()
        label.setGraphicsEffect(CRTTextChromaEffect(label, 80))
        self.application.processEvents()
        fringed = panel.grab().toImage()
        try:
            # The label box edges and empty area keep the background colour.
            for point in ((10, 10), (11, 49), (248, 30), (245, 12)):
                self.assertEqual(
                    plain.pixelColor(*point), fringed.pixelColor(*point), point
                )
            # Somewhere around the glyphs a red and a blue fringe appear.
            reds = blues = 0
            for y in range(10, 50):
                for x in range(10, 250):
                    color = fringed.pixelColor(x, y)
                    base = plain.pixelColor(x, y)
                    if color.red() - base.red() > 40 and color.red() > color.blue():
                        reds += 1
                    if color.blue() - base.blue() > 40 and color.blue() > color.red():
                        blues += 1
            self.assertGreater(reds, 5)
            self.assertGreater(blues, 5)
        finally:
            panel.close()
            panel.deleteLater()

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

    def test_overview_notification_preview_and_messenger_message_bubbles(self):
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
            self.assertEqual(window.notification_list.item(0).data(Qt.ItemDataRole.UserRole + 1), "EARLIER")  # day header
            self.assertIn("NEW  |  MESSAGE", window.notification_list.item(1).text())
            self.assertIn("Hello", window.notification_list.item(1).toolTip())
            self.assertIn("NEW — UNREAD", window.notification_category.text())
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
            window._show_conversations(([
                {
                    "id": 101, "conversation_type": "DM", "name": None,
                    "dm_name": "Alice", "dm_user_id": 2, "last_message_at": "now",
                },
                {
                    "id": 102, "conversation_type": "GROUP", "name": "Team",
                    "dm_name": None, "dm_user_id": None, "last_message_at": "yesterday",
                },
                {
                    "id": 103, "conversation_type": "SQUAD", "name": "Alpha",
                    "dm_name": None, "dm_user_id": None, "last_message_at": None,
                },
            ], {2}, {
                101: {"unread_count": 3, "latest_unread_at": "now"},
                102: {"unread_count": 0, "latest_unread_at": None},
                103: {"unread_count": 1, "latest_unread_at": "earlier"},
            }))
            self.assertIn("🟢", window.conversation_list.item(0).text())
            self.assertIn("3 NEW", window.conversation_list.item(0).text())
            # The newest unread time is shown like LAST MESSAGE, not as raw ISO text.
            text = window._conversation_item_text(
                {"id": 104, "conversation_type": "DM", "dm_name": "Bob", "dm_user_id": 9},
                {104: {"unread_count": 1, "latest_unread_at": "2026-11-18T06:12:00-03:00"}})
            self.assertNotIn("T06:12", text)
            self.assertIn(window._message_time("2026-11-18T06:12:00-03:00"), text)
            self.assertIn("👥", window.conversation_list.item(1).text())
            self.assertIn("🛡", window.conversation_list.item(2).text())
            self.assertIn("1 NEW", window.conversation_list.item(2).text())
            window._filter_conversations("alice")
            self.assertFalse(window.conversation_list.item(0).isHidden())
            self.assertTrue(window.conversation_list.item(1).isHidden())
            window._selected_conversation = 101
            window._show_messages([])
            self.assertEqual(window.chat_title.text(), "Alice")
            self.assertEqual(window.chat_presence.text(), "● ONLINE")
            self.assertFalse(window.chat_avatar.pixmap().isNull())       # Alice's picture / initials
            self.assertNotIn("ONLINE", window.chat_title.text())
            self.assertEqual(window.conversation_list.item(0).text().count("🟢"), 1)
        finally:
            window.close()

    def test_custom_theme_can_be_deleted_but_builtin_themes_are_protected(self):
        window = MainWindow(_Auth())
        try:
            custom_theme = dict(THEMES["Classic Green"])
            window.themes["Temporary Theme"] = custom_theme
            window.theme_selector.addItem("Temporary Theme")
            window.theme_selector.setCurrentText("Temporary Theme")
            window._current_theme = "Temporary Theme"

            with (
                patch(
                    "qt_app.load_app_preferences",
                    return_value={"custom_themes": {"Temporary Theme": custom_theme}},
                ),
                patch("qt_app.save_app_preferences") as save_preferences,
                patch("qt_app.install_styles"),
                patch(
                    "qt_app.QMessageBox.question",
                    return_value=QMessageBox.StandardButton.Yes,
                ),
            ):
                window.delete_selected_theme()

            self.assertNotIn("Temporary Theme", window.themes)
            self.assertEqual(window.theme_selector.currentText(), "Classic Green")
            save_preferences.assert_called_once_with(
                custom_themes={}, crt_palette="Classic Green"
            )

            with patch("qt_app.QMessageBox.information") as show_info, \
                 patch("qt_app.QMessageBox.question") as ask_delete:
                window.theme_selector.setCurrentText("Ice Blue")
                window.delete_selected_theme()
            show_info.assert_called_once()
            ask_delete.assert_not_called()
        finally:
            window.close()

    def test_the_cart_is_free_and_buy_asks_first(self):
        # 10.24: the loadout is a cart: removing costs nothing (no question);
        # BUY is what pays, so BUY asks.
        window = MainWindow(_Auth())
        try:
            window._rows["loadout"] = 7
            before = len(window.auth.requests)
            with patch("qt_app.QMessageBox.question") as ask:
                window.release_item()
            ask.assert_not_called()
            self.assertEqual(len(window.auth.requests), before + 1)
            window.buy_for.addItem("MY STORAGE", 0)
            with patch("qt_app.QMessageBox.question", return_value=QMessageBox.StandardButton.No) as ask:
                window.buy_cart()
            ask.assert_called_once()
            self.assertEqual(len(window.auth.requests), before + 1)
            with patch("qt_app.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
                window.buy_cart()
            self.assertEqual(len(window.auth.requests), before + 2)
        finally:
            window.close()

    def test_messenger_poll_appends_messages_without_changing_contacts(self):
        window = MainWindow(_Auth())
        try:
            window.presence_timer.stop()
            window._conversation_rows = [{
                "id": 101, "conversation_type": "DM", "name": None,
                "dm_name": "Alice", "dm_user_id": 2, "last_message_at": "before",
            }]
            window._online_user_ids = {2}
            window._conversation_unread_summaries = {101: {"unread_count": 0}}
            from PySide6.QtWidgets import QListWidgetItem
            item = QListWidgetItem("🟢 Alice // ONLINE")
            item.setData(Qt.ItemDataRole.UserRole, 101)
            item.setData(Qt.ItemDataRole.UserRole + 1, "DM")
            window.conversation_list.addItem(item)
            window.conversation_list.setCurrentRow(0)
            window.nav.setCurrentRow(4)
            window.workspace_tabs.setCurrentIndex(0)
            window._selected_conversation = 101
            window._set_chat_header(101)
            window._message_max_id = 1
            window.operations.messages_after = lambda *_args: [{
                "id": 2, "sender_id": 2, "message_text": "Just arrived",
                "created_at": "later", "display_name": "Alice",
            }]
            window.operations.mark_conversation_read = lambda *_args: 2
            window.operations.conversation_unread_summaries = lambda _user_id: {
                101: {"unread_count": 0, "latest_unread_at": None}
            }
            window.operations.mark_online = lambda *_args: None
            window.operations.typing_users = lambda *_args: [{"display_name": "Rook"}]
            polled_with = []
            window.operations.message_poll = lambda *_args, **kwargs: polled_with.append(kwargs) or {
                "latest_message_id": 2,
                "messages": window.operations.messages_after(),
                "unread": window.operations.conversation_unread_summaries(1),
                "typing": [{"display_name": "Rook"}],
            }
            window.operations.online_user_ids = lambda **_kwargs: set()
            window.auth = SimpleNamespace(
                busy=False,
                sessionActive=True,
                run_background=_run_now,
            )

            window.isActiveWindow = lambda: False       # nobody is looking: stays unread
            window._poll_messages()
            self.assertEqual(polled_with[-1], {"mark_read": False})
            window._message_max_id = 1
            window.isActiveWindow = lambda: True
            window._poll_messages()
            self.assertEqual(polled_with[-1], {"mark_read": True})

            self.assertEqual(window.message_contents.findChildren(
                QLabel, "messageBody"
            )[0].text(), "Just arrived")
            self.assertEqual(window.conversation_list.currentRow(), 0)
            self.assertEqual(window.chat_title.text(), "Alice")
        finally:
            window.close()

    def test_console_tab_automatically_focuses_command_input(self):
        window = MainWindow(_Auth())
        try:
            window.show()
            window.workspace_tabs.setCurrentIndex(1)
            self.application.processEvents()
            self.assertTrue(window.console_input.hasFocus())
        finally:
            window.close()

    def test_qt_operation_start_sends_operation_briefing_webhook(self):
        window = MainWindow(_Auth())
        try:
            window.operations = SimpleNamespace(
                start_operation=lambda *_args, **_kwargs: 77,
                active_operation=lambda: {"title": "Night Watch"},
                operation_briefing_missions=lambda operation_id: [
                    {"title": "Rescue", "briefing_type": "AUTO"}
                ],
                operation_economy_summary=lambda operation_id: {
                    "resources": 12, "data": 3,
                },
            )
            with patch("discord_webhooks.send_webhook", return_value=True) as send:
                result = window._start_operation_with_webhook(
                    "Night Watch", [1], [], "none", None, None, None
                )
            self.assertEqual(result[:3], (77, True, None))
            self.assertIsInstance(result[3], bool)
            send.assert_called_once()
            args, kwargs = send.call_args
            self.assertEqual(args[0], "operation_briefing")
            self.assertEqual(args[1]["operation_title"], "Night Watch")
            self.assertEqual(args[1]["resources"], 12)
            self.assertEqual(kwargs["on_error"], window.webhookError.emit)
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



class AuditLogMoonTests(unittest.TestCase):
    """Moved from the removed legacy Tk tests (10.24.1): the shipped audit log
    hides the MOON operator from everyone else."""

    @staticmethod
    def _format(viewer_role, actor_role, details):
        import audit                           # (11.0.20: moved from MainWindow._format_audit_log)
        row = {"role": actor_role, "username": "moon-operator", "details": details,
               "object_type": None, "object_id": None, "action": "LOGIN",
               "created_at": "2026-11-26 10:00"}
        return audit.format_log([audit.mask_row(row, {"role": viewer_role}, lambda _row: True)])

    def test_moon_identity_and_role_are_hidden_from_other_viewers(self):
        line = self._format("ADMIN", "MOON", "username=x; role=MOON")
        self.assertIn("CLASSIFIED: LOGIN", line)
        self.assertNotIn("moon-operator", line)
        self.assertNotIn("MOON", line)

    def test_moon_role_in_someone_elses_entry_is_hidden_too(self):
        line = self._format("ADMIN", "ADMIN", "username=new; role=MOON")
        self.assertIn("role=CLASSIFIED", line)
        self.assertNotIn("MOON", line.replace("moon-operator", ""))

    def test_moon_sees_its_own_identity(self):
        line = self._format("MOON", "MOON", "role=MOON")
        self.assertIn("moon-operator: LOGIN", line)
        self.assertIn("role=MOON", line)


if __name__ == "__main__":
    unittest.main()

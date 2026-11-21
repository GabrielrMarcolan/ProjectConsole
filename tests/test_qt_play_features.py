"""Map play tools, CRT monitor, request queue and console additions (10.2.22)."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import qt_app  # noqa: E402
from qt_app import CRTTextChromaEffect, MainWindow  # noqa: E402
from qt_map import (  # noqa: E402
    TerritoryMapCanvas, mission_ping_kind, point_in_polygon, polygon_anchor,
)
from test_qt_app import _Auth  # noqa: E402


def _plot(plot_id, owner="NEUTRAL", mission=None, polygon=None, actual=None):
    return {
        "id": plot_id, "name": f"Plot {plot_id}", "owner": owner,
        "actual_owner": actual or owner, "custom_color": None,
        "polygon": polygon or [(10, 10), (110, 10), (110, 110), (10, 110)],
        "mission": mission,
    }


class _BusyAuth(_Auth):
    """Worker that is busy until released, like the real AuthController."""

    def __init__(self):
        super().__init__()
        self.busy = True
        self.started = []

    def run_background(self, operation, success, failure):
        if self.busy:
            return False
        self.started.append((operation, success, failure))
        self.busy = True
        return True


class RequestQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_user_action_waits_for_running_poll_instead_of_being_dropped(self):
        auth = _BusyAuth()
        window = MainWindow(auth)
        # Startup refreshes queue up behind the busy worker; start clean.
        window._request_queue = []
        try:
            done = []
            window._run(lambda: "sent", done.append, "SENDING MESSAGE")
            self.assertIn("QUEUED", window.app_status_bar.currentMessage())
            # Double click of the same action while queued is ignored.
            window._run(lambda: "twice", done.append, "SENDING MESSAGE")
            self.assertEqual(len(window._request_queue), 1)
            self.assertIn("ALREADY RUNNING", window.app_status_bar.currentMessage())
            auth.busy = False
            window._drain_request_queue()
            self.assertEqual(len(auth.started), 1)
            self.assertEqual(window._request_queue, [])
            operation, success, _failure = auth.started[0]
            success(operation())
            self.assertEqual(done, ["sent"])
        finally:
            window.close()

    def test_quiet_polls_are_never_queued(self):
        auth = _BusyAuth()
        window = MainWindow(auth)
        # Startup refreshes queue up behind the busy worker; start clean.
        window._request_queue = []
        try:
            self.assertFalse(window._run(lambda: None, lambda _r: None, "POLL", quiet=True))
            self.assertFalse(getattr(window, "_request_queue", []))
        finally:
            window.close()


class MapPlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_ping_kinds_follow_recon_state(self):
        self.assertIsNone(mission_ping_kind(None))
        self.assertIsNone(mission_ping_kind({"revealed": False}))
        self.assertEqual(mission_ping_kind({"system_recon": True, "revealed": True}), "auto")
        self.assertEqual(mission_ping_kind({"manual_ping": True, "revealed": False}), "ping")
        self.assertEqual(
            mission_ping_kind({"revealed": True, "intel_level": "MANUAL"}), "manual"
        )
        self.assertEqual(mission_ping_kind({"revealed": True}), "mission")
        self.assertEqual(
            mission_ping_kind({"revealed": True, "completed": True}), "done"
        )

    def test_label_anchor_stays_inside_concave_plots(self):
        l_shape = [(0, 0), (100, 0), (100, 20), (20, 20), (20, 100), (0, 100)]
        anchor = polygon_anchor(l_shape)
        self.assertTrue(point_in_polygon(anchor, l_shape))

    def test_labels_are_compact_when_zoomed_out_but_full_when_selected(self):
        canvas = TerritoryMapCanvas(admin=True)
        canvas.resize(600, 400)
        canvas.show()
        canvas.set_plots([
            _plot(1, mission={"revealed": True, "relocation_risk": "HIGH", "title": "Cache"}),
            _plot(2, polygon=[(200, 200), (300, 200), (300, 300), (200, 300)]),
        ])
        canvas.center_map()
        self.application.processEvents()
        labels = {pid: g["label"] for pid, g in canvas._plot_graphics.items()}
        self.assertTrue(labels[1].compact)
        canvas.set_selected_plot(1)
        self.assertFalse(labels[1].compact)
        self.assertIsNotNone(canvas._plot_graphics[1]["ping"])
        self.assertIsNone(canvas._plot_graphics[2]["ping"])
        canvas.close()

    def test_unchanged_refresh_keeps_existing_graphics(self):
        canvas = TerritoryMapCanvas(admin=True)
        plots = [_plot(1), _plot(2, owner="LSH")]
        canvas.set_plots(plots)
        shape = canvas._plot_graphics[1]["shape"]
        canvas.set_plots(plots)
        self.assertIs(canvas._plot_graphics[1]["shape"], shape)
        canvas.set_plots([_plot(1, owner="ENEMY"), _plot(2, owner="LSH")])
        self.assertIsNot(canvas._plot_graphics[1]["shape"], shape)

    def test_right_click_requests_context_menu_and_selects_plot(self):
        canvas = TerritoryMapCanvas(admin=True)
        canvas.set_plots([_plot(5)])
        requests = []
        canvas.plotContextRequested.connect(lambda pid, _pos: requests.append(pid))
        self.assertEqual(canvas.plot_at(QPointF(50, 50))["id"], 5)
        self.assertIsNone(canvas.plot_at(QPointF(500, 500)))
        self.assertIn("Plot 5", canvas.plot_tooltip(canvas.plots[0]))

    def test_admin_menu_has_owner_and_actions_player_menu_does_not_set_owner(self):
        window = MainWindow(_Auth())
        try:
            window._show_map_plots(([_plot(3)], [], [], None, set()))
            titles = [a.text() for a in window._build_map_context_menu(3).actions()]
            self.assertIn("Set owner", titles)
            self.assertIn("Operation action", titles)
            self.assertIn("Edit boundary", titles)
            with patch.object(window, "perform_map_action") as perform:
                window.select_map_plot(3)
                window._map_action_from_menu(4)
                perform.assert_called_once()
                self.assertEqual(window.map_action.currentData(), "conquer")
        finally:
            window.close()
        player_auth = _Auth()
        player_auth._user = {"id": 2, "role": "PLAYER", "clearance": 2, "display_name": "P"}
        player = MainWindow(player_auth)
        try:
            player._show_map_plots(([_plot(3)], [], [], None, set()))
            titles = [a.text() for a in player._build_map_context_menu(3).actions()]
            self.assertNotIn("Set owner", titles)
            self.assertIn("Operation action", titles)
        finally:
            player.close()

    def test_plot_details_card_is_html_with_owner_and_mission(self):
        window = MainWindow(_Auth())
        try:
            plot = _plot(
                9, actual="ENEMY",
                mission={"revealed": True, "relocation_risk": "HIGH", "title": "Raid",
                         "danger": "HIGH", "description": "Hit the depot"},
            )
            html = window._plot_details_html(plot, True)
            self.assertIn("PLAYERS SEE", html)
            self.assertIn("Raid", html)
            self.assertIn("Hit the depot", html)
        finally:
            window.close()

    def test_auto_refresh_only_runs_on_visible_map_page(self):
        window = MainWindow(_Auth())
        try:
            with patch.object(window, "refresh_map") as refresh:
                window._auto_refresh_map()
                refresh.assert_not_called()
            self.assertEqual(window.map_refresh_timer.interval(), 8000)
        finally:
            window.close()


class ConsoleAndDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_template_name_creates_document_for_any_clearance(self):
        auth = _Auth()
        auth._user = {"id": 2, "role": "PLAYER", "clearance": 1, "display_name": "P"}
        window = MainWindow(auth)
        try:
            window.console_input.setText("TEMPLATE Field Report")
            window.execute_console_command()
            _operation, success, _failure = auth.requests[-1]
            with patch.object(window, "_template_document_dialog") as dialog:
                success({"name": "Field Report", "doc_type": "GENERAL"})
                dialog.assert_called_once()
            window.console_input.setText("TEMPLATE ALLFIELDSTEST")
            window.execute_console_command()
            self.assertIn("ACCESS DENIED", window.console_output.toPlainText())
        finally:
            window.close()

    def test_allfieldstest_saves_sample_template_for_managers(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            window.db = type("Db", (), {})()
            saved = []
            window.db.save_template = lambda *args: saved.append(args)
            window.console_input.setText("TEMPLATE ALLFIELDSTEST")
            window.execute_console_command()
            operation, success, _failure = auth.requests[-1]
            success(operation())
            self.assertEqual(saved[0][0], "ALLFIELDSTEST")
            self.assertIn("ALLFIELDSTEST template created", window.console_output.toPlainText())
        finally:
            window.close()

    def test_database_connect_reports_live_details(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            class _Con:
                def __enter__(self):
                    return self

                def __exit__(self, *_):
                    return False

                def execute(self, _sql):
                    return self

                def fetchone(self):
                    return ("lsh", "gm", "16.4")

            window.db = type("Db", (), {"connect": lambda self: _Con()})()
            window.console_input.setText("DATABASE CONNECT")
            window.execute_console_command()
            operation, success, _failure = auth.requests[-1]
            success(operation())
            output = window.console_output.toPlainText()
            self.assertIn("Database: lsh", output)
            self.assertIn("Server: 16.4", output)
        finally:
            window.close()

    def test_sidebar_goes_compact_on_short_windows(self):
        window = MainWindow(_Auth())
        try:
            window.resize(1200, 700)
            window._update_sidebar_density()
            self.assertEqual(window.sidebar_logo.text(), "LSH // DATA BANK")
            window.resize(1200, 980)
            window._update_sidebar_density()
            self.assertEqual(window.sidebar_logo.text(), "LSH\nDATA BANK")
        finally:
            window.close()

    def test_chroma_does_not_rebuild_when_only_repainted(self):
        from PySide6.QtWidgets import QLabel, QWidget
        panel = QWidget()
        panel.resize(200, 50)
        label = QLabel("STEADY", panel)
        label.setGeometry(5, 5, 190, 40)
        effect = CRTTextChromaEffect(label, 60)
        label.setGraphicsEffect(effect)
        panel.show()
        self.application.processEvents()
        with patch.object(
            CRTTextChromaEffect, "_glyph_alpha", wraps=CRTTextChromaEffect._glyph_alpha
        ) as rebuild:
            for _ in range(3):
                panel.repaint()
                self.application.processEvents()
            rebuild.assert_not_called()
            label.setText("CHANGED")
            effect._last_rebuild = 0.0
            panel.repaint()
            self.application.processEvents()
            self.assertEqual(rebuild.call_count, 1)
        panel.close()

    def test_console_output_gets_letter_chroma_but_input_does_not(self):
        window = MainWindow(_Auth())
        try:
            window.show()
            with patch("qt_app.save_app_preferences"):
                window.set_crt_filter(True)
                window.crt_text_chroma_slider.setValue(40)
            window.workspace_tabs.setCurrentIndex(1)
            self.application.processEvents()
            self.assertIn(window.console_output, window._crt_text_chroma_effects)
            self.assertNotIn(window.console_input, window._crt_text_chroma_effects)
            self.assertNotIn(window.title_bar.title, window._crt_text_chroma_effects)
        finally:
            window.close()



class TenTwoTwentyThreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_typing_indicator_names_who_is_typing(self):
        window = MainWindow(_Auth())
        try:
            window._show_typing([{"display_name": "Rook"}])
            self.assertEqual(window.chat_typing.text(), "Rook is typing...")
            self.assertFalse(window.chat_typing.isHidden())
            window._show_typing([{"display_name": "Rook"}, {"display_name": "Vex"}])
            self.assertEqual(window.chat_typing.text(), "Rook and Vex are typing...")
            window._show_typing([])
            self.assertTrue(window.chat_typing.isHidden())
        finally:
            window.close()

    def test_conversation_refresh_purges_old_messages_at_most_every_ten_minutes(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            purged = []
            window.operations.purge_expired_messages = lambda: purged.append(1)
            window._conversation_payload = lambda _user_id: ([], set(), {})
            window.refresh_conversations()
            auth.requests[-1][0]()
            window.refresh_conversations()
            auth.requests[-1][0]()
            self.assertEqual(len(purged), 1)
        finally:
            window.close()

    def test_operations_page_shows_history_and_action_log(self):
        window = MainWindow(_Auth())
        try:
            active = {"id": 4, "title": "Nightfall", "status": "ACTIVE", "attendees": [{"id": 2}],
                      "leader": {"display_name": "Vex"},
                      "system_mission": {"title": "Cache", "plot_name": "Old Market",
                                         "relocation_risk": "HIGH"}}
            history = [{"id": 4, "title": "Nightfall", "status": "ACTIVE",
                        "attendee_count": 1, "created_at": "2026-11-12T20:01:09-03:00"}]
            actions = [{"operation_id": 4, "created_at": "2026-11-12T20:15:00", "display_name": "Vex",
                        "action": "MANUAL_RECON", "plot_name": "Old Market", "points_spent": 1,
                        "details": "queued"}]
            window._show_operations((active, history, [], [], actions))
            self.assertEqual(window.operation_status.text(), "ACTIVE // Nightfall")
            self.assertIn("Cache", window.operations_overview.text())
            self.assertEqual(window.operation_history_table.rowCount(), 1)
            self.assertEqual(window.operation_history_table.item(0, 4).text(), "2026-11-12 20:01")
            self.assertEqual(window.action_log_table.item(0, 3).text(), "MANUAL RECON")
            window._show_operations((None, history, [], [], None))
            self.assertEqual(window.action_log_table.rowCount(), 0)
        finally:
            window.close()

    def test_gm_loads_full_active_operation_even_when_not_attending(self):
        window = MainWindow(_Auth())
        try:
            calls = []
            window.operations.active_operation = lambda *args: calls.append(args) or None
            window.operations.list_operations = lambda: []
            window.operations.point_balances = lambda _uid: []
            window.operations.npc_point_balances = lambda: []
            window.operations.action_history = lambda _limit: []
            window._load_operations_payload()
            self.assertEqual(calls, [()])
        finally:
            window.close()

    def test_curved_glass_bows_edges_and_pads_content(self):
        from qt_app import CRTOverlay
        overlay = CRTOverlay(curvature=100)
        overlay.resize(400, 300)
        path = overlay._screen_path()
        # Edge midpoints reach the rect edge, corners are pulled in.
        self.assertTrue(path.contains(QPointF(200, 1.5)))
        self.assertFalse(path.contains(QPointF(3, 3)))
        overlay.set_effect_levels(curvature=0)
        self.assertEqual(overlay._bow(), 0)
        window = MainWindow(_Auth())
        try:
            with patch("qt_app.save_app_preferences"):
                window.set_crt_filter(True)
                window.crt_curvature_slider.setValue(100)
            self.assertEqual(window.window_shell.layout().contentsMargins().left(), 18)
            with patch("qt_app.save_app_preferences"):
                window.set_crt_filter(False)
            self.assertEqual(window.window_shell.layout().contentsMargins().left(), 0)
        finally:
            window.close()

    def test_notification_poll_is_quiet(self):
        auth = _Auth()
        auth.busy = False
        auth.sessionActive = True
        window = MainWindow(auth)
        try:
            with patch.object(window, "_run") as run:
                window._poll_notifications()
                self.assertTrue(run.call_args.kwargs.get("quiet"))
        finally:
            window.close()

    def test_nested_widgets_are_not_fringed_twice(self):
        from PySide6.QtWidgets import QLabel, QListWidget
        window = MainWindow(_Auth())
        try:
            window.show()
            with patch("qt_app.save_app_preferences"):
                window.set_crt_filter(True)
                window.crt_text_chroma_slider.setValue(40)
            nested = QLabel("inside list", window.notification_list.viewport())
            nested.show()
            window._apply_crt_text_chroma(40)
            self.assertIsInstance(window.notification_list, QListWidget)
            self.assertNotIn(nested, window._crt_text_chroma_effects)
        finally:
            window.close()


class TenTwoTwentyFourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_custom_color_only_shows_while_lsh_holds_the_plot(self):
        from qt_map import OWNER_COLORS, plot_color
        lsh = _plot(1, owner="LSH")
        lsh["custom_color"] = "#aa1122"
        self.assertEqual(plot_color(lsh, True).name(), "#aa1122")
        lost = dict(lsh, owner="NEUTRAL", actual_owner="NEUTRAL")
        self.assertEqual(plot_color(lost, True).name(), OWNER_COLORS["NEUTRAL"].lower())
        broken = dict(lsh, custom_color="not-a-color")
        self.assertEqual(plot_color(broken, True).name(), OWNER_COLORS["LSH"].lower())

    def test_map_key_folds_moves_and_reports_its_state(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        canvas = TerritoryMapCanvas(admin=True)
        canvas.resize(700, 500)
        canvas.show()
        self.application.processEvents()
        legend = canvas.legend
        states = []
        legend.stateChanged.connect(lambda *args: states.append(args))
        full_height = legend.height()
        legend.set_collapsed(True)
        self.assertLess(legend.height(), full_height)
        self.assertTrue(states[-1][0])
        legend.set_collapsed(False)
        start = legend.pos()
        QTest.mousePress(legend, Qt.MouseButton.LeftButton, pos=QPoint(40, 10))
        QTest.mouseMove(legend, QPoint(240, 160))
        QTest.mouseRelease(legend, Qt.MouseButton.LeftButton, pos=QPoint(240, 160))
        self.assertNotEqual(legend.pos(), start)
        collapsed, fx, fy = states[-1]
        self.assertFalse(collapsed)
        self.assertGreater(fx, 0)
        self.assertGreater(fy, 0)
        legend.set_fraction(5, 5)
        self.assertTrue(canvas.viewport().geometry().contains(legend.geometry()))
        canvas.close()

    def test_map_key_state_is_saved(self):
        with patch("qt_app.save_app_preferences") as save:
            window = MainWindow(_Auth())
            try:
                window.map_canvas.legend.set_collapsed(
                    not window.map_canvas.legend.collapsed
                )
                kwargs = save.call_args.kwargs
                self.assertEqual(kwargs["map_key_collapsed"], window.map_canvas.legend.collapsed)
                self.assertIn("map_key_x", kwargs)
            finally:
                window.close()

    def test_manual_recon_reason_blocks_action_and_shows_in_details(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            window._show_map_plots(([_plot(3)], [], [], None, set()))
            window.select_map_plot(3)
            _operation, success, _failure = auth.requests[-1]
            success({"available": False, "reason": "USED"})
            self.assertIn("Already used this operation", window.map_details.toPlainText())
            menu = window._build_map_context_menu(3)
            action_menu = next(a.menu() for a in menu.actions() if a.text() == "Operation action")
            recon = next(a for a in action_menu.actions() if "MANUAL RECON" in a.text())
            self.assertFalse(recon.isEnabled())
            window.map_action.setCurrentIndex(0)
            with patch("qt_app.QMessageBox.information") as info, patch.object(
                window.operations, "recon"
            ) as recon_call:
                window.perform_map_action()
                info.assert_called_once()
                recon_call.assert_not_called()
        finally:
            window.close()

    def test_gm_not_attending_is_told_to_pick_an_npc(self):
        window = MainWindow(_Auth())
        try:
            active = {"status": "ACTIVE", "attendees": [{"id": 9, "display_name": "Vex", "balance": 2}]}
            window._show_map_plots(([_plot(3)], [], [], active, set()))
            window.select_map_plot(3)
            window.map_action.setCurrentIndex(4)
            with patch("qt_app.QMessageBox.information") as info, patch.object(
                window.operations, "perform_territory_action"
            ) as act:
                window.perform_map_action()
                self.assertEqual(info.call_args.args[1], "Choose who acts")
                act.assert_not_called()
        finally:
            window.close()

    def test_silent_check_waits_in_queue_and_newest_wins(self):
        auth = _BusyAuth()
        window = MainWindow(auth)
        window._request_queue = []
        window.app_status_bar.clearMessage()
        try:
            window._run(lambda: "A", lambda _r: None, "CHECK", quiet=True, queue=True)
            window._run(lambda: "B", lambda _r: None, "CHECK", quiet=True, queue=True)
            self.assertEqual(len(window._request_queue), 1)
            self.assertEqual(window._request_queue[0][0](), "B")
            self.assertNotIn("QUEUED", window.app_status_bar.currentMessage())
        finally:
            window.close()

if __name__ == "__main__":
    unittest.main()

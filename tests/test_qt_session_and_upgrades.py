"""Battle session UI, arsenal rework, messaging efficiency and map upgrades."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.database import LSHDatabase  # noqa: E402
from app.operations import OperationService  # noqa: E402
import qt_app  # noqa: E402
from qt_app import MainWindow  # noqa: E402
from test_qt_app import _Auth  # noqa: E402


class MessagingServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "msg.sqlite3")
        self.a = self.db.create_user("ana", "Ana", "secure-password-123", rank="AGENTE")
        self.b = self.db.create_user("bob", "Bob", "secure-password-456", rank="AGENTE")
        self.service = OperationService(self.db)
        self.conversation = self.service.dm_conversation(self.a, self.b)

    def tearDown(self):
        self.temp.cleanup()

    def test_idle_poll_skips_message_and_unread_work(self):
        first = self.service.message_poll(self.b, self.conversation, 0, None)
        self.assertEqual(first["messages"], [])
        self.assertIsNotNone(first["unread"])
        idle = self.service.message_poll(self.b, self.conversation, 0, first["latest_message_id"])
        self.assertIsNone(idle["unread"])  # nothing changed -> no unread recount
        self.service.send_message(self.conversation, self.a, "hello")
        fresh = self.service.message_poll(self.b, self.conversation, 0, first["latest_message_id"])
        self.assertEqual([row["message_text"] for row in fresh["messages"]], ["hello"])
        self.assertEqual(fresh["unread"][self.conversation]["unread_count"], 0)  # marked read

    def test_poll_without_mark_read_leaves_the_chat_unread(self):
        first = self.service.message_poll(self.b, self.conversation, 0, None)
        self.service.send_message(self.conversation, self.a, "hello")
        quiet = self.service.message_poll(self.b, self.conversation, 0, first["latest_message_id"],
                                          mark_read=False)
        self.assertEqual([row["message_text"] for row in quiet["messages"]], ["hello"])
        self.assertEqual(quiet["unread"][self.conversation]["unread_count"], 1)
        again = self.service.message_poll(self.b, self.conversation, 0, None, mark_read=False)
        self.assertEqual(again["unread"][self.conversation]["unread_count"], 1)
        seen = self.service.message_poll(self.b, self.conversation, 0, None)   # default marks
        self.assertEqual(seen["unread"][self.conversation]["unread_count"], 0)

    def test_activity_snapshot_counts_without_downloading_lists(self):
        self.service.send_message(self.conversation, self.a, "ping")
        snapshot = self.service.activity_snapshot(self.b)
        self.assertGreater(snapshot["latest_message_id"], 0)
        self.assertEqual(snapshot["unread_notifications"], 1)
        self.service.mark_notifications_read(self.b)
        self.assertEqual(self.service.activity_snapshot(self.b)["unread_notifications"], 0)

    def test_starter_arsenal_catalog_has_three_categories(self):
        items = self.service.arsenal_items()
        names = {row["name"] for row in items}
        self.assertIn("Supressor de Energia Escura", names)
        self.assertIn("Granada de Sinestesia", names)
        by_category = {}
        for row in items:
            by_category.setdefault(row["category"], set()).add(int(row["tier"]))
        self.assertEqual(set(by_category), {"UTILIDADES", "COMBATE", "CONTROLE"})
        self.assertTrue(all(tiers == {1, 2, 3} for tiers in by_category.values()))

    def test_arsenal_category_is_validated_and_names_are_unique(self):
        admin = self.db.create_user("gm", "GM", "secure-password-789", rank="AGENTE", role="ADMIN", clearance=5)
        with self.assertRaises(ValueError):
            self.service.save_arsenal_item("X", "", 1, "", True, 0, 0, 1, admin, category="MAGIC")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.service.save_arsenal_item("lanterna tática", "", 1, "", True, 0, 0, 1, admin)


class QtUpgradeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_chat_rerender_does_not_leak_bubbles_and_shows_local_time(self):
        window = MainWindow(_Auth())
        try:
            rows = [{"id": i, "sender_id": 1 + i % 2, "message_text": f"m{i}",
                     "created_at": "2026-01-02T09:30:00+00:00", "display_name": "Bob"} for i in range(10)]
            for _ in range(3):
                window._render_message_bubbles(rows)
                self.application.processEvents()
                self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
            alive = [f for f in window.message_contents.findChildren(QFrame)
                     if f.objectName() in ("ownMessage", "receivedMessage")]
            self.assertEqual(len(alive), 10)
            stamp = window.message_contents.findChildren(QLabel, "messageTimestamp")[0].text()
            self.assertNotIn("T09:30", stamp)
        finally:
            window.close()

    def test_activity_poll_only_reloads_notifications_when_they_change(self):
        auth = _Auth()
        auth.busy, auth.sessionActive = False, True
        window = MainWindow(auth)
        try:
            with patch.object(window, "refresh_notifications") as refresh, \
                    patch.object(window, "_refresh_message_badge"):
                window._activity_changed({"latest_message_id": 1, "latest_notification_id": 5, "unread_notifications": 1})
                window._activity_changed({"latest_message_id": 1, "latest_notification_id": 5, "unread_notifications": 1})
                self.assertEqual(refresh.call_count, 1)  # baseline only
                window._activity_changed({"latest_message_id": 1, "latest_notification_id": 6, "unread_notifications": 2})
                self.assertEqual(refresh.call_count, 2)
            window._set_message_badge({1: {"unread_count": 2}, 2: {"unread_count": 1}})
            self.assertEqual(window.nav.item(4).text(), "MESSENGER (3)")
        finally:
            window.close()

    def test_admin_gets_new_item_button_and_edit_on_each_item(self):
        window = MainWindow(_Auth())
        try:
            self.assertFalse(window.new_arsenal_item_button.isHidden())
            window._show_resources((
                {"credit_grade": "AGENTE", "resources_balance": 1, "data_balance": 1},
                [{"id": 4, "name": "Arma Branca Leve", "tier": 1, "category": "COMBATE",
                  "required_grade": "RECRUTA", "resource_cost": 0, "data_cost": 0, "active": True},
                 {"id": 5, "name": "Lanterna Tática", "tier": 1, "category": "CONTROLE",
                  "required_grade": "RECRUTA", "resource_cost": 0, "data_cost": 0, "active": False}],
                [], [],
            ))
            row = window.arsenal_list.itemWidget(window.arsenal_list.item(0))
            texts = [b.text() for b in row.findChildren(QPushButton)]
            self.assertEqual(texts, ["ADD", "EDIT"])
            inactive = window.arsenal_list.itemWidget(window.arsenal_list.item(1))
            self.assertFalse(inactive.findChildren(QPushButton)[0].isEnabled())
            window._set_arsenal_filter("COMBATE")
            self.assertFalse(window.arsenal_list.item(0).isHidden())
            self.assertTrue(window.arsenal_list.item(1).isHidden())
            with patch.object(window, "_arsenal_item_form") as form:
                row.findChildren(QPushButton)[1].click()
                self.assertEqual(form.call_args.args[0]["id"], 4)
        finally:
            window.close()

    def test_player_has_no_admin_resource_or_battle_controls(self):
        auth = _Auth()
        auth._user = {"id": 2, "role": "PLAYER", "clearance": 2, "display_name": "P"}
        window = MainWindow(auth)
        try:
            self.assertTrue(window.new_arsenal_item_button.isHidden())
            self.assertTrue(all(button.isHidden() for button in window.session_admin_buttons))
            state = {
                "admin": False,
                "order": [],
                "session": {"id": None, "title": "T", "status": "SETUP", "grid_cols": 6,
                            "grid_rows": 4, "tiles": {}, "log": [], "version": 1},
                "pins": [{"id": 1, "kind": "ENEMY", "name": "Thug", "grid_x": 1, "grid_y": 1,
                          "state": "HURT", "hidden": False, "own": False}],
            }
            window._show_session_state(state)
            window._show_battle_pin(1)
            self.assertIn("HURT", window.battle_pin_card.text())
            self.assertNotIn("HP ", window.battle_pin_card.text())
            self.assertTrue(window.battle_pin_controls.isHidden())
        finally:
            window.close()

    def test_undo_restores_owner_name_and_color(self):
        auth = _Auth()
        window = MainWindow(auth)
        try:
            plot = {"id": 7, "name": "Docks", "owner": "LSH", "actual_owner": "LSH",
                    "custom_color": "#AA1122", "polygon": [(0, 0), (9, 0), (9, 9)], "mission": None}
            window._show_map_plots(([plot], [], [], None, set()))
            with patch.object(qt_app.QMessageBox, "question",
                              return_value=qt_app.QMessageBox.StandardButton.No) as asked,                     patch("discord_webhooks.send_capture") as send:
                window._set_map_owner_to(7, "ENEMY")
            asked.assert_called_once()  # LSH loses Docks: GM decides whether to post
            send.assert_not_called()
            self.assertIn("owner of Docks", window.map_undo_button.text())
            calls = []
            window.operations.list_plots = lambda *_a, **_k: [dict(plot, owner="ENEMY", custom_color=None)]
            window.operations.set_owner = lambda *args: calls.append(("owner", args[1]))
            window.operations.update_plot_boundary = lambda *args: calls.append(("boundary",))
            window.operations.update_plot_details = lambda *args: calls.append(("details", args[1], args[2]))
            window.undo_map_change()
            operation, _success, _failure = auth.requests[-1]
            operation()
            self.assertEqual(calls, [("owner", "LSH"), ("details", "Docks", "#AA1122")])
            self.assertFalse(window.map_undo_button.isEnabled())
        finally:
            window.close()

    def test_find_plot_and_snapshot(self):
        window = MainWindow(_Auth())
        try:
            plots = [{"id": 1, "name": "Iron Yards", "owner": "ENEMY", "actual_owner": "ENEMY",
                      "polygon": [(10, 10), (90, 10), (90, 90)], "mission": None},
                     {"id": 2, "name": "Old Market", "owner": "NEUTRAL", "actual_owner": "NEUTRAL",
                      "polygon": [(200, 200), (290, 200), (290, 290)], "mission": None}]
            window._show_map_plots((plots, [], [], None, set()))
            window.map_search.setText("market")
            window.find_map_plot()
            self.assertEqual(window._rows.get("plot"), 2)
            image = window.map_canvas.render_snapshot(scale=0.5)
            self.assertGreater(image.width(), 100)
        finally:
            window.close()

    def test_view_as_player_switches_canvas_to_player_rules(self):
        window = MainWindow(_Auth())
        try:
            with patch.object(window, "refresh_map"):
                window.map_view_as_player.setChecked(True)
                self.assertFalse(window.map_canvas.admin)
                self.assertFalse(window.map_admin_tools_toggle.isEnabled())
                window.map_view_as_player.setChecked(False)
                self.assertTrue(window.map_canvas.admin)
        finally:
            window.close()

    def test_capture_posts_only_lsh_gains_and_losses(self):
        from discord_webhooks import build_capture_payload
        window = MainWindow(_Auth())
        try:
            with patch("discord_webhooks.send_capture") as send:
                window._announce_capture("Docks", "NEUTRAL", "ENEMY")
                send.assert_not_called()  # would leak hidden ownership
                window._announce_capture("Docks", "NEUTRAL", "LSH")
                send.assert_called_once()
                self.assertTrue(send.call_args.args[1])
                window._announce_capture("Docks", "LSH", "GOVERNMENT")
                self.assertFalse(send.call_args.args[1])
        finally:
            window.close()
        self.assertIn("CONQUISTOU", build_capture_payload("Docks", True)["embeds"][0]["title"])
        self.assertNotIn("GOVERNMENT", str(build_capture_payload("Docks", False)))
        # Numbered plots read as territories; renamed ones keep their number.
        self.assertIn("TERRITÓRIO 12", build_capture_payload("12", True, 12)["embeds"][0]["title"])
        self.assertIn("(território 12)", build_capture_payload("Galpão", True, 12)["embeds"][0]["description"])

    def test_crt_sounds_are_silent_without_winsound(self):
        import crt_sounds
        with patch.object(crt_sounds, "winsound", None):
            sounds = crt_sounds.CRTSounds()
            self.assertFalse(sounds.power_on())
            self.assertFalse(sounds.start_hum())
            sounds.stop()


if __name__ == "__main__":
    unittest.main()

"""The NOTIFICATIONS page: day groups, filters, read-on-open, jump buttons."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from qt_app import MainWindow
from qt_notifications import ROLE_HEADER, ROLE_NOTIFICATION, day_group, relative_time


class _Auth:
    _db = object()
    _user = {"id": 2, "role": "AGENTE", "clearance": 2, "display_name": "Raiva"}
    status = "DATABASE ONLINE"
    busy = False
    sessionActive = True

    def run_background(self, operation, success, failure):
        return False

    def logout(self):
        pass


NOW = datetime(2026, 11, 18, 15, 0, tzinfo=timezone.utc)


def at(**delta):
    return (NOW - timedelta(**delta)).isoformat(timespec="seconds")


class NotificationTimeTests(unittest.TestCase):
    def test_short_times_and_day_groups(self):
        self.assertEqual(relative_time(at(seconds=20), NOW), "just now")
        self.assertEqual(relative_time(at(minutes=5), NOW), "5 min")
        self.assertEqual(day_group(at(minutes=5), NOW), "TODAY")
        self.assertEqual(day_group(at(days=1), NOW), "YESTERDAY")
        self.assertEqual(day_group(at(days=4), NOW), "THIS WEEK")
        self.assertEqual(day_group(at(days=30), NOW), "EARLIER")
        self.assertEqual(relative_time("not a date"), "not a date")


class NotificationPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow(_Auth())
        now = datetime.now(timezone.utc)
        self.rows = [
            {"id": 3, "title": "Message from Kai", "body": "oi", "category": "MESSAGE",
             "created_at": (now - timedelta(minutes=2)).isoformat(), "read_at": None},
            {"id": 2, "title": "Research complete", "body": "done", "category": "RESEARCH",
             "created_at": (now - timedelta(days=1)).isoformat(), "read_at": None},
            {"id": 1, "title": "Data balance updated", "body": "+5", "category": "ECONOMY",
             "created_at": (now - timedelta(days=20)).isoformat(), "read_at": now.isoformat()},
        ]
        self.calls = []
        self.window._run = lambda operation, success, label, **_k: self.calls.append(label)
        self.window._show_notifications((self.rows, 2))

    def tearDown(self):
        self.window.close()

    def notes(self):
        return [self.window.notification_list.item(i) for i in range(self.window.notification_list.count())]

    def test_grouped_by_day_and_headers_cant_be_selected(self):
        headers = [item.data(ROLE_HEADER) for item in self.notes() if item.data(ROLE_HEADER)]
        self.assertEqual(headers, ["TODAY", "YESTERDAY", "EARLIER"])
        self.assertEqual(self.notes()[0].flags(), Qt.ItemFlag.NoItemFlags)
        self.assertEqual(self.window.notification_list.currentItem().data(ROLE_NOTIFICATION)["id"], 3)
        self.assertEqual(self.window.notification_filter_buttons["UNREAD"].text(), "UNREAD (2)")

    def test_changing_the_theme_restyles_the_open_notification(self):
        self.window._current_theme = "Amber Terminal"
        self.window._set_crt_window_style(self.window._crt_enabled)
        self.assertIn("#211307", self.window.notification_details.styleSheet())     # amber panel

    def test_unread_filter_shows_only_unread(self):
        self.window._set_notification_filter("UNREAD")
        ids = [item.data(ROLE_NOTIFICATION)["id"] for item in self.notes() if item.data(ROLE_NOTIFICATION)]
        self.assertEqual(ids, [3, 2])
        self.window._notification_rows = [dict(row, read_at="x") for row in self.rows]
        self.window._fill_notification_list()
        self.assertIn("caught up", self.notes()[0].text())          # nothing unread: a friendly line

    def test_opening_an_unread_one_marks_it_read_and_buttons_jump(self):
        item = next(item for item in self.notes() if (item.data(ROLE_NOTIFICATION) or {}).get("id") == 2)
        self.window.notification_list.setCurrentItem(item)
        self.window._notification_clicked(item)
        self.assertEqual(self.calls, ["UPDATING NOTIFICATION #2"])
        self.assertEqual(self.window.notification_action.text(), "OPEN RESEARCH")
        self.window._open_notification_page()
        self.assertEqual(self.window.nav.currentRow(), 11)
        read = next(item for item in self.notes() if (item.data(ROLE_NOTIFICATION) or {}).get("id") == 1)
        self.calls.clear()
        self.window._notification_clicked(read)                    # already read: nothing to send
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()

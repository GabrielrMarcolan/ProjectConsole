import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from qt_auth import AuthController


class QtAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_database_initialization_does_not_block_the_ui_thread(self):
        main_thread = threading.get_ident()
        database_threads = []
        ui_timer_fired = []
        event_loop = QEventLoop()

        class SlowDatabase:
            def __init__(self, **_kwargs):
                database_threads.append(threading.get_ident())
                time.sleep(0.1)

            def user_count(self):
                return 1

            def close(self):
                pass

        controller = None
        try:
            with (
                patch("qt_auth.connection_settings", return_value=("dsn", "verify-full", "")),
                patch("qt_auth.LSHDatabase", SlowDatabase),
                patch("qt_auth.remembered_login", return_value=None),
            ):
                controller = AuthController()
                controller.busyChanged.connect(
                    lambda: event_loop.quit() if not controller.busy else None
                )
                QTimer.singleShot(10, lambda: ui_timer_fired.append(True))
                QTimer.singleShot(2000, event_loop.quit)
                event_loop.exec()

            self.assertTrue(ui_timer_fired)
            self.assertTrue(database_threads)
            self.assertNotEqual(database_threads[0], main_thread)
            self.assertEqual(controller.status, "DATABASE ONLINE // AUTHENTICATION READY")
        finally:
            if controller is not None:
                controller.close()

    def test_failed_database_configuration_does_not_save_rejected_credentials(self):
        class InvalidCredentials(Exception):
            sqlstate = "28P01"

        class RejectedDatabase:
            def __init__(self, **_kwargs):
                raise InvalidCredentials("password rejected")

        controller = None
        loop = QEventLoop()
        try:
            with patch("qt_auth.connection_settings", return_value=("", "verify-full", "")):
                controller = AuthController()
                controller.busyChanged.connect(
                    lambda: loop.quit() if not controller.busy else None
                )
                QTimer.singleShot(2000, loop.quit)
                loop.exec()

            with (
                patch("qt_auth.install_root_certificate", return_value="root.crt"),
                patch("qt_auth.LSHDatabase", RejectedDatabase),
                patch("qt_auth.save_connection_settings") as save_settings,
            ):
                controller.configureDatabase(
                    "db.example", "5432", "main", "operator", "bad-password", "verify-full"
                )
                loop = QEventLoop()
                controller.busyChanged.connect(
                    lambda: loop.quit() if not controller.busy else None
                )
                QTimer.singleShot(2000, loop.quit)
                loop.exec()

            save_settings.assert_not_called()
            self.assertIn("DATABASE SETUP ERROR", controller.status)
            self.assertIn("password", controller.status.lower())
        finally:
            if controller is not None:
                controller.close()


class LogoutWhileBusyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_logout_during_a_request_happens_when_it_ends(self):
        controller = None
        loop = QEventLoop()
        try:
            with patch("qt_auth.connection_settings", return_value=("", "verify-full", "")):
                controller = AuthController()
                controller.busyChanged.connect(lambda: loop.quit() if not controller.busy else None)
                QTimer.singleShot(2000, loop.quit)
                loop.exec()
            controller._user = {"id": 1}
            sessions = []
            controller.sessionChanged.connect(lambda: sessions.append(controller._user))
            release = threading.Event()
            controller.run_background(lambda: release.wait(2), lambda _r: None)   # a poll is running
            self.assertTrue(controller.busy)
            controller.logout()                    # used to be silently ignored
            self.assertIsNotNone(controller._user)
            release.set()
            waited = QEventLoop()
            controller.sessionChanged.connect(waited.quit)
            QTimer.singleShot(3000, waited.quit)
            waited.exec()
            self.assertIsNone(controller._user)
            self.assertEqual(sessions, [None])
        finally:
            if controller is not None:
                controller.close()


if __name__ == "__main__":
    unittest.main()

"""PySide6 application entry point."""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

try:
    from .qt_app import BootScreen, LoginWindow, MainWindow, THEMES, install_styles
    from .qt_auth import AuthController
    from .postgres_connection import load_app_preferences
except ImportError:
    from qt_app import BootScreen, LoginWindow, MainWindow, THEMES, install_styles
    from qt_auth import AuthController
    from postgres_connection import load_app_preferences

BUILD = "10.24.1"
QT_BUILD = BUILD
APP_NAME = "LSH DATA BANK"


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(QT_BUILD)
    preferences = load_app_preferences()
    themes = {**THEMES, **preferences.get("custom_themes", {})}
    install_styles(
        app, preferences.get("crt_palette", "Classic Green"), themes=themes
    )

    root = Path(__file__).resolve().parent
    project_root = root.parent
    icon = project_root / "icon.ico"
    if not icon.is_file() and getattr(sys, "frozen", False):
        icon = Path(sys._MEIPASS) / "icon.ico"
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))

    # 10.22.1: an extra window opened from 🧪 TEST TOOLS signs in with its
    # one-time ticket (kept out of the environment of anything it starts).
    ticket = os.environ.pop("LSH_TEST_TICKET", "").strip()
    auth = AuthController(test_ticket=ticket or None)
    login = LoginWindow(auth)
    main_window = None
    theme = themes.get(preferences.get("crt_palette", "Classic Green"), THEMES["Classic Green"])
    # With a remembered login the form is never needed: show a small boot
    # card until the terminal is ready (the form appears only if that fails).
    boot = None
    if ticket or (preferences.get("remember_login") and preferences.get("saved_username")):
        boot = BootScreen(auth, theme["accent"], theme["bg"])

    def close_boot():
        nonlocal boot
        if boot is not None:
            boot.close()
            boot.deleteLater()
            boot = None

    def reveal_login():
        if boot is None or main_window is not None or auth.sessionActive:
            return
        if auth.busy:
            return
        close_boot()
        login.show()

    def check_boot():
        # busy flips off for an instant between "connected" and "logging in",
        # so look again a moment later before falling back to the form.
        QTimer.singleShot(250, reveal_login)

    def show_main():
        nonlocal main_window
        main_window = MainWindow(auth)
        main_window.show()
        close_boot()
        login.hide()

    def show_login():
        nonlocal main_window
        if not auth.sessionActive:
            if main_window is not None:
                main_window.close()
                main_window.deleteLater()
                main_window = None
            login.password.clear()
            login.show()

    auth.authenticated.connect(show_main)
    auth.sessionChanged.connect(show_login)
    app.aboutToQuit.connect(auth.close)
    if boot is not None:
        auth.busyChanged.connect(check_boot)
        auth.statusChanged.connect(check_boot)
        QTimer.singleShot(20000, lambda: (boot is not None and main_window is None) and (close_boot(), login.show()))
        boot.show()
    else:
        login.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

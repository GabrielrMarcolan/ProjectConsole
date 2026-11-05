"""PySide6 application entry point."""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

try:
    from .qt_app import LoginWindow, MainWindow, THEMES, install_styles
    from .qt_auth import AuthController
    from .postgres_connection import load_app_preferences
except ImportError:
    from qt_app import LoginWindow, MainWindow, THEMES, install_styles
    from qt_auth import AuthController
    from postgres_connection import load_app_preferences

BUILD = "10.2.20"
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

    auth = AuthController()
    login = LoginWindow(auth)
    main_window = None

    def show_main():
        nonlocal main_window
        main_window = MainWindow(auth)
        main_window.show()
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
    login.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

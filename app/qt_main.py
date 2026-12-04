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
    from . import channel, db_registry
    from .qt_app import BootScreen, LoginWindow, MainWindow, THEMES, install_styles
    from .qt_auth import AuthController
    from .postgres_connection import load_app_preferences
except ImportError:
    import channel
    import db_registry
    from qt_app import BootScreen, LoginWindow, MainWindow, THEMES, install_styles
    from qt_auth import AuthController
    from postgres_connection import load_app_preferences

BUILD = "11.0.20"
QT_BUILD = BUILD
APP_NAME = "LSH DATA BANK"


def version_label():
    """11.0.0: the version the app shows; the dev build says so."""
    return QT_BUILD + ("-dev" if channel.is_dev() else "")


def _resume_hosting_in_background():
    """11.0.0: a PC that hosts games keeps its host running (off the UI thread)."""
    import threading
    try:
        from . import hosting
    except ImportError:
        import hosting

    def resume():
        try:
            hosting.resume_hosting()
        except Exception:                # (never stops the app from opening)
            pass

    def resume_phones():
        try:
            try:
                from .mobile import runner
            except ImportError:
                from mobile import runner
            runner.resume_mobile_service()
        except Exception:                # (never stops the app from opening)
            pass

    threading.Thread(target=resume, daemon=True).start()
    threading.Thread(target=resume_phones, daemon=True).start()


def _auto_updater_class():
    try:
        from .qt_auto_update import AutoUpdater
    except ImportError:
        from qt_auto_update import AutoUpdater
    return AutoUpdater


def _start_auto_update():
    """11.0.12: a published LSH looks for a newer version in the repo's GitHub
    Releases and installs it (silent when there is none or GitHub can't be
    reached). Never in a dev build nor when run from source."""
    try:
        try:
            from . import github_updates
        except ImportError:
            import github_updates
        if not github_updates.enabled():
            return None
        updater = _auto_updater_class()()
        updater.start()
        return updater
    except Exception:                    # (never keeps LSH from opening)
        return None


def _updater_module():
    try:
        from . import updater
    except ImportError:
        import updater
    return updater


def _setup_running():
    """11.0.17: an update's setup is installing LSH right now (its lock)."""
    try:
        updater = _updater_module()
        return updater.mutex_exists(updater.setup_mutex_name())
    except Exception:
        return False


def _tell_update_in_progress():
    from PySide6.QtWidgets import QMessageBox
    app = QApplication.instance() or QApplication(sys.argv)  # noqa: F841 (a message box needs one)
    QMessageBox.information(None, APP_NAME, "LSH is being updated. It opens again by itself when the "
                                            "update is done.")


def main() -> int:
    # 11.0.0: the headless host process (keeps this PC's LSH server up and
    # answers LAN discovery) and its uninstall counterpart: no window.
    if "--host" in sys.argv or "--host-stop" in sys.argv:
        try:
            from . import hosting
        except ImportError:
            import hosting
        return hosting.run_host() if "--host" in sys.argv else hosting.stop_hosting()
    # 12.0.0: the headless phone service (Android app) and its uninstall counterpart: no window.
    if "--mobile-service" in sys.argv or "--mobile-service-stop" in sys.argv:
        try:
            from .mobile import runner
        except ImportError:
            from mobile import runner
        if "--mobile-service" in sys.argv:
            return runner.run_mobile_service(version=version_label())
        return 0 if runner.stop_mobile_service() else 1
    # 11.0.17: opened while an update installs: it would start a second update over the
    # first one. And every LSH window holds the window lock: the setup waits for it.
    if _setup_running():
        _tell_update_in_progress()
        return 0
    window_lock = _updater_module().hold_mutex(_updater_module().gui_mutex_name())  # noqa: F841 (kept)
    app = QApplication(sys.argv)
    _resume_hosting_in_background()
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(version_label())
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
    if not ticket:
        try:
            db_registry.prepare_startup()        # 11.0.1: the standard database
        except Exception:                        # (never keeps LSH from opening)
            pass
    auth = AuthController(test_ticket=ticket or None)
    login = LoginWindow(auth)
    auto_update = None if ticket else _start_auto_update()  # noqa: F841 (kept alive)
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

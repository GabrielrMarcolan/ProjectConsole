"""PySide6 desktop interface using the existing database and operation services."""
from __future__ import annotations

import json
import re
from pathlib import Path
import textwrap

from PySide6.QtCore import QEvent, Qt, QTimer, QRect
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QColorDialog,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QTabWidget,
    QSpinBox,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from datetime import datetime

try:
    from .database import CLEARANCES, CREDIT_GRADES, DIVISIONS, DOC_TYPES, RANKS, USER_RANKS, is_admin_role
    from .operations import OperationService, OWNERS, SETTING_LABELS
    from .postgres_connection import (
        load_app_preferences, save_app_preferences, save_remembered_login,
        saved_connection_settings, saved_password,
    )
    from .qt_map import TerritoryMapCanvas
except ImportError:
    from database import CLEARANCES, CREDIT_GRADES, DIVISIONS, DOC_TYPES, RANKS, USER_RANKS, is_admin_role
    from operations import OperationService, OWNERS, SETTING_LABELS
    from postgres_connection import (
        load_app_preferences, save_app_preferences, save_remembered_login,
        saved_connection_settings, saved_password,
    )
    from qt_map import TerritoryMapCanvas


BG = "#070b09"
PANEL = "#0d1511"
PANEL_ALT = "#111e17"
GREEN = "#54f5a1"
MUTED = "#91a99b"
TEXT = "#d9e7de"
LINE = "#20372a"
THEMES = {
    "Classic Green": {"bg": "#070b09", "panel": "#0d1511", "accent": "#54f5a1", "text": "#d9e7de", "muted": "#91a99b", "line": "#20372a", "button": "#111e17"},
    "Amber Terminal": {"bg": "#100a04", "panel": "#211307", "accent": "#ffbd59", "text": "#fff0d6", "muted": "#b99a72", "line": "#63390f", "button": "#321d0a"},
    "Ice Blue": {"bg": "#050c12", "panel": "#0a1923", "accent": "#75dfff", "text": "#e0f7ff", "muted": "#779eae", "line": "#16465b", "button": "#102633"},
    "Violet Neon": {"bg": "#0c0612", "panel": "#190d22", "accent": "#d6a0ff", "text": "#f1e3ff", "muted": "#a58bb7", "line": "#422054", "button": "#271335"},
    "Cyberpunk": {"bg": "#100611", "panel": "#1e0a20", "accent": "#ff65d4", "text": "#ffe7f9", "muted": "#b58aae", "line": "#532052", "button": "#30102f"},
    "Ruby Phosphor": {"bg": "#100506", "panel": "#210a0d", "accent": "#ff7785", "text": "#ffe8eb", "muted": "#b88a91", "line": "#5c1725", "button": "#341116"},
    "Monochrome": {"bg": "#08090a", "panel": "#141618", "accent": "#e7ecef", "text": "#ffffff", "muted": "#9ca7ae", "line": "#343b40", "button": "#202326"},
}
TEMPLATE_CONTEXT_FIELDS = frozenset({
    "title", "division", "clearance", "clearance_name", "created_by",
    "timestamp", "template_name",
})
DEFAULT_TEMPLATE_BODY_PATTERN = (
    "{title}\n\nDivision: {division}\n"
    "Clearance: {clearance} - {clearance_name}\n\n"
    "Prepared by {created_by} // {timestamp}"
)
CONSOLE_HELP = """AVAILABLE COMMANDS

NAVIGATION
  OPEN <destination>
    Destinations: WORKSPACE, MAP, ADMIN MAP, DOCUMENTS, OPERATIONS,
                  MESSAGES, RESOURCES, NOTIFICATIONS, ADMIN
  MAP [ADMIN]       Open the operations or administrator map
  OPERATION         Open operations
  MISSION(S)        Open mission tools
  ARSENAL           Open arsenal tools
  MESSAGES          Open conversations

DOCUMENT ARCHIVE
  LIST [TYPE|template name|ALL]  List accessible documents
  SEARCH <text>                  Search accessible documents
  READ <ID|title|filename|template:number>
  ADD [TYPE|TEMPLATE <name>]     Create a document
  TEMPLATE [LIST|CREATE|EDIT|DELETE]  Manage templates (clearance 4+) or create from one
  EDIT <ID>                      Edit an accessible document
  DELETE <ID>                    Move a document to trash
  TRASH                           View deleted documents (admin)
  RESTORE <ID>                   Restore a document (admin)
  HISTORY <ID>                   View document history (admin)

SYSTEM
  STATUS | DATABASE | WHOAMI | REFRESH
  PREFERENCES                    Open display and CRT controls
  THEME <name>                   Change visual theme
  CRT [ON|OFF|TOGGLE]            Toggle the tube-TV effect
  USERS | USER                   Open account management (clearance 4+)
  AUDIT_LOG                      View audit log (clearance 3+ or admin)
  DISCORD WEBHOOK                Configure webhooks
  CLEAR | LOGOUT | EXIT"""


def _plain(row):
    return dict(row) if row is not None else {}


class WindowTitleBar(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self._drag_offset = None
        self.setObjectName("windowTitleBar")
        self.setFixedHeight(38)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 8, 0)
        layout.setSpacing(6)
        self.title = QLabel(window.windowTitle())
        self.title.setObjectName("windowTitle")
        self.title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.title, 1)
        window.windowTitleChanged.connect(self.title.setText)
        self.minimize_button = QPushButton("_")
        self.minimize_button.setObjectName("minimizeButton")
        self.minimize_button.setToolTip("Minimize")
        self.minimize_button.clicked.connect(window.showMinimized)
        self.maximize_button = QPushButton("[]")
        self.maximize_button.setObjectName("maximizeButton")
        self.maximize_button.setToolTip("Maximize")
        self.maximize_button.clicked.connect(self._toggle_maximized)
        self.close_button = QPushButton("X")
        self.close_button.setObjectName("closeButton")
        self.close_button.setToolTip("Close")
        self.close_button.clicked.connect(window.close)
        for button in (
            self.minimize_button, self.maximize_button, self.close_button
        ):
            button.setFixedSize(38, 28)
            layout.addWidget(button)

    def _toggle_maximized(self):
        if self.window.isMaximized():
            self.window.showNormal()
        else:
            self.window.showMaximized()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window.windowHandle()
            if not handle or not handle.startSystemMove():
                self._drag_offset = (
                    event.globalPosition().toPoint() - self.window.frameGeometry().topLeft()
                )
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class CRTOverlay(QWidget):
    def __init__(self, parent=None, tint="#54f5a1"):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.tint = QColor(tint)
        self.tracking_y = 0
        self._static_layer = QPixmap()
        self.timer = QTimer(self)
        self.timer.setInterval(95)
        self.timer.timeout.connect(self._advance_effect)
        self.hide()

    def _advance_effect(self):
        old_y = self.tracking_y
        self.tracking_y = (self.tracking_y + 6) % max(1, self.height() + 40) - 20
        band = QRect(0, self.tracking_y, self.width(), 18)
        previous = QRect(0, old_y, self.width(), 18)
        self.update(band.united(previous))

    def showEvent(self, event):
        super().showEvent(event)
        self._rebuild_static_layer()
        self.timer.start()
        self.raise_()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rebuild_static_layer()

    def _rebuild_static_layer(self):
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0:
            self._static_layer = QPixmap()
            return
        if (
            self._static_layer.size().width() == width
            and self._static_layer.size().height() == height
        ):
            return
        self._static_layer = QPixmap(width, height)
        self._static_layer.fill(Qt.GlobalColor.transparent)
        painter = QPainter(self._static_layer)
        tint_wash = QColor(self.tint)
        tint_wash.setAlpha(9)
        painter.fillRect(self.rect(), tint_wash)
        phosphor = QColor(self.tint)
        phosphor.setAlpha(5)
        painter.setPen(QPen(QColor(0, 0, 0, 38), 1))
        for y in range(2, height, 3):
            painter.drawLine(0, y, width, y)
        for x in range(0, width, 3):
            painter.setPen(QPen(phosphor, 1))
            painter.drawLine(x, 0, x, height)
            painter.drawLine(x + 1, 0, x + 1, height)
            painter.drawLine(x + 2, 0, x + 2, height)

        gradient = QRadialGradient(
            self.rect().center(), max(width, height) * 0.78
        )
        gradient.setColorAt(0.0, QColor(0, 0, 0, 0))
        gradient.setColorAt(0.55, QColor(0, 0, 0, 12))
        gradient.setColorAt(1.0, QColor(0, 0, 0, 72))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRect(self.rect())

        glass_tint = QColor(self.tint).lighter(150)
        glass_tint.setAlpha(26)
        glass_mid_tint = QColor(self.tint).lighter(130)
        glass_mid_tint.setAlpha(7)
        glass = QRadialGradient(
            width * 0.16, height * 0.02, max(width, height) * 0.75
        )
        glass.setColorAt(0.0, glass_tint)
        glass.setColorAt(0.36, glass_mid_tint)
        glass.setColorAt(0.72, QColor(0, 0, 0, 0))
        painter.setBrush(glass)
        painter.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 22, 22)

        path = QPainterPath()
        path.addRoundedRect(self.rect().adjusted(5, 5, -5, -5), 22, 22)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(0, 0, 0, 40), 2))
        painter.drawPath(path)
        painter.end()

    def set_tint(self, color):
        tint = QColor(color)
        if not tint.isValid() or tint == self.tint:
            return
        self.tint = tint
        self._static_layer = QPixmap()
        self._rebuild_static_layer()
        self.update()

    def paintEvent(self, event):
        if self._static_layer.isNull():
            self._rebuild_static_layer()
        painter = QPainter(self)
        rect = event.rect()
        painter.drawPixmap(rect, self._static_layer, rect)
        band = QRect(0, self.tracking_y, self.width(), 18)
        if rect.intersects(band):
            band_color = QColor(self.tint)
            band_color.setAlpha(48)
            glow_color = QColor(self.tint)
            glow_color.setAlpha(16)
            painter.fillRect(
                band.intersected(rect), band_color
            )
            glow = QRect(0, self.tracking_y + 4, self.width(), 14)
            painter.fillRect(glow.intersected(rect), glow_color)
        painter.end()

class LoginWindow(QWidget):
    def __init__(self, auth):
        super().__init__()
        self.auth = auth
        self.setWindowTitle("LSH DATA BANK // SECURE ACCESS")
        self.setMinimumSize(420, 400)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(42, 34, 42, 30)
        layout.setSpacing(12)
        title = QLabel("LSH")
        title.setObjectName("title")
        layout.addWidget(title)
        subtitle = QLabel("DATA BANK // SECURE ACCESS")
        subtitle.setObjectName("eyebrow")
        layout.addWidget(subtitle)
        self.status = QLabel(auth.status)
        self.status.setWordWrap(True)
        self.status.setObjectName("status")
        layout.addWidget(self.status)

        self.username = QLineEdit()
        self.username.setPlaceholderText("Username")
        self.username.setClearButtonEnabled(True)
        preferences = load_app_preferences()
        self.username.setText(
            preferences["saved_username"] if preferences["remember_login"] else ""
        )
        layout.addWidget(self.username)
        self.display_name = QLineEdit()
        self.display_name.setPlaceholderText("Display name (initial administrator)")
        self.display_name.hide()
        layout.addWidget(self.display_name)
        self.password = QLineEdit()
        self.password.setPlaceholderText("Password")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.returnPressed.connect(self._submit)
        layout.addWidget(self.password)
        self.remember_login = QCheckBox("Remember login using Windows Credential Manager")
        self.remember_login.setChecked(preferences["remember_login"])
        layout.addWidget(self.remember_login)
        self.confirm = QLineEdit()
        self.confirm.setPlaceholderText("Confirm password (initial administrator)")
        self.confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm.hide()
        layout.addWidget(self.confirm)
        self.submit = QPushButton("AUTHENTICATE")
        self.submit.clicked.connect(self._submit)
        layout.addWidget(self.submit)
        self.configure = QPushButton("DATABASE CONNECTION SETTINGS")
        self.configure.clicked.connect(self._configure_database)
        layout.addWidget(self.configure)
        layout.addStretch(1)
        note = QLabel("Passwords are not stored by the application. Database credentials are saved in Windows Credential Manager.")
        note.setWordWrap(True)
        note.setObjectName("muted")
        layout.addWidget(note)
        auth.statusChanged.connect(self._refresh)
        auth.busyChanged.connect(self._refresh)
        self._pending_login = None
        auth.authenticated.connect(self._save_remembered_login)

    def _refresh(self):
        self.status.setText(self.auth.status)
        bootstrap = self.auth.bootstrapRequired
        self.display_name.setVisible(bootstrap)
        self.confirm.setVisible(bootstrap)
        self.remember_login.setVisible(not bootstrap)
        self.submit.setEnabled(not self.auth.busy)
        self.configure.setEnabled(not self.auth.busy)
        self.submit.setText(
            "PLEASE WAIT..." if self.auth.busy else
            "CREATE INITIAL ADMINISTRATOR" if bootstrap else "AUTHENTICATE"
        )

    def _submit(self):
        if self.auth.bootstrapRequired:
            self.auth.createInitialAdmin(
                self.username.text(), self.display_name.text(),
                self.password.text(), self.confirm.text(),
            )
        else:
            self._pending_login = (
                self.username.text(), self.password.text(),
                self.remember_login.isChecked(),
            )
            self.auth.login(self.username.text(), self.password.text())
        self.password.clear()
        self.confirm.clear()

    def _save_remembered_login(self):
        if self._pending_login is None:
            return
        username, password, remember = self._pending_login
        self._pending_login = None
        try:
            save_remembered_login(username, password, remember)
        except ValueError as exc:
            QMessageBox.warning(
                self, "Login succeeded", f"Could not save the remembered login: {exc}"
            )

    def _configure_database(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("PostgreSQL connection")
        form = QFormLayout(dialog)
        defaults = {
            "host": "cloudhost.tail138cf8.ts.net", "port": "5432",
            "database": "lsh_data_bank", "username": "lsh_app",
        }
        saved_tls_mode = "verify-full"
        saved_credential = ""
        profile_warning = ""
        try:
            saved = saved_connection_settings()
            if saved:
                from urllib.parse import urlsplit
                parsed = urlsplit(saved[0])
                defaults.update({
                    "host": parsed.hostname or defaults["host"],
                    "port": str(parsed.port or 5432),
                    "database": (parsed.path or "").lstrip("/") or defaults["database"],
                    "username": parsed.username or defaults["username"],
                })
                saved_tls_mode = str(saved[1])
                saved_credential = saved_password(defaults["username"]) or ""
        except (OSError, ValueError, TypeError) as exc:
            profile_warning = str(exc)
        if profile_warning:
            warning = QLabel(profile_warning)
            warning.setWordWrap(True)
            warning.setObjectName("status")
            form.addRow(warning)
        fields = {}
        for key in ("host", "port", "database", "username"):
            field = QLineEdit(defaults[key])
            fields[key] = field
            form.addRow(key.title(), field)
        password = QLineEdit()
        password.setEchoMode(QLineEdit.EchoMode.Password)
        password.setPlaceholderText("Database password (saved value is prefilled)")
        password.setText(saved_credential)
        form.addRow("Password", password)
        sslmode = QComboBox()
        sslmode.addItems(["verify-full", "verify-ca", "require"])
        sslmode.setCurrentText(saved_tls_mode)
        form.addRow("TLS mode", sslmode)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.auth.configureDatabase(
                fields["host"].text(), fields["port"].text(),
                fields["database"].text(), fields["username"].text(),
                password.text(), sslmode.currentText(),
            )


class MainWindow(QMainWindow):
    def __init__(self, auth):
        super().__init__()
        self.auth = auth
        self.db = auth._db
        self.user = auth._user
        self.operations = OperationService(self.db)
        self._selected_document = None
        self._selected_conversation = None
        self._message_max_id = 0
        self._rows = {}
        self._map_detail_splitters = {}
        self.setWindowTitle("LSH DATA BANK // OPERATIONS TERMINAL")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.resize(1280, 820)
        self.window_shell = QWidget()
        self.window_shell.setObjectName("crtShell")
        shell_layout = QVBoxLayout(self.window_shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        self.title_bar = WindowTitleBar(self)
        shell_layout.addWidget(self.title_bar)
        self.crt_frame_header = QLabel("LSH // PHOSPHOR DISPLAY // MODEL CRT-84")
        self.crt_frame_header.setObjectName("crtFrameHeader")
        self.crt_frame_header.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.crt_frame_header.hide()
        shell_layout.addWidget(self.crt_frame_header)
        container = QWidget()
        self.workspace_tabs = QTabWidget()
        shell_layout.addWidget(self.workspace_tabs, 1)
        self.app_status_bar = QStatusBar()
        self.app_status_bar.setObjectName("appStatusBar")
        self.app_status_bar.setSizeGripEnabled(True)
        self.app_status_label = QLabel(auth.status)
        self.app_status_label.setObjectName("appStatus")
        self.app_status_bar.addPermanentWidget(self.app_status_label)
        shell_layout.addWidget(self.app_status_bar)
        self.setCentralWidget(self.window_shell)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(220)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(18, 22, 18, 18)
        logo = QLabel("LSH\nDATA BANK")
        logo.setObjectName("title")
        side.addWidget(logo)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.pages = QStackedWidget()
        self.page_names = [
            "OVERVIEW", "DOCUMENTS", "OPERATIONS", "OPERATIONS MAP", "MESSAGES",
            "RESOURCES", "NOTIFICATIONS", "ADMINISTRATION",
        ]
        if is_admin_role(self.user["role"]):
            self.page_names[3] = "ADMIN MAP"
        self.page_widgets = [
            self._overview_page(), self._documents_page(), self._operations_page(),
            self._map_page(), self._messages_page(), self._resources_page(),
            self._notifications_page(), self._admin_page(),
        ]
        for name, page in zip(self.page_names, self.page_widgets):
            self.nav.addItem(QListWidgetItem(name))
            self.pages.addWidget(page)
        if not is_admin_role(self.user["role"]) and int(self.user["clearance"]) < 4:
            self.nav.setRowHidden(7, True)
        side.addWidget(self.nav, 1)
        self.nav.currentRowChanged.connect(self._navigate)
        side.addWidget(QLabel(f"{self.user['display_name']} // {self.user['role']}"))
        logout = QPushButton("LOGOUT")
        logout.clicked.connect(self.auth.logout)
        side.addWidget(logout)
        layout.addWidget(self.sidebar)
        content = QVBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        self.page_title = QLabel("OVERVIEW")
        self.page_title.setObjectName("pageTitle")
        self.page_title.setContentsMargins(24, 16, 20, 16)
        content.addWidget(self.page_title)
        content.addWidget(self.pages, 1)
        layout.addLayout(content, 1)
        self.workspace_tabs.addTab(container, "WORKSPACE")
        self.console_output = QPlainTextEdit()
        self.console_output.setReadOnly(True)
        self.console_output.setObjectName("consoleOutput")
        self.console_input = QLineEdit()
        self.console_input.setObjectName("consoleInput")
        self.console_input.setPlaceholderText("Enter HELP for commands")
        self.console_input.returnPressed.connect(self.execute_console_command)
        console = QWidget()
        console_layout = QVBoxLayout(console)
        console_layout.setContentsMargins(22, 18, 22, 22)
        console_layout.addWidget(QLabel("LSH // COMMAND CONSOLE"))
        console_layout.addWidget(self.console_output, 1)
        command_row = QHBoxLayout()
        command_row.addWidget(QLabel(">"))
        command_row.addWidget(self.console_input, 1)
        console_layout.addLayout(command_row)
        theme_row = QHBoxLayout()
        theme_row.addWidget(QLabel("VISUAL THEME"))
        self.theme_selector = QComboBox()
        preferences = load_app_preferences()
        self.themes = {**THEMES, **preferences.get("custom_themes", {})}
        self.theme_selector.addItems(self.themes)
        self._current_theme = preferences.get("crt_palette", "Classic Green")
        self.theme_selector.setCurrentText(self._current_theme)
        apply_theme = QPushButton("APPLY THEME")
        apply_theme.clicked.connect(self.apply_selected_theme)
        custom_theme = QPushButton("CREATE THEME")
        custom_theme.clicked.connect(self.create_custom_theme)
        theme_row.addWidget(self.theme_selector)
        theme_row.addWidget(apply_theme)
        theme_row.addWidget(custom_theme)
        self.crt_toggle = QPushButton("CRT DISPLAY: ON" if preferences["crt_filter"] else "CRT DISPLAY: OFF")
        self.crt_toggle.setCheckable(True)
        self.crt_toggle.setChecked(preferences["crt_filter"])
        self.crt_toggle.toggled.connect(self.set_crt_filter)
        theme_row.addWidget(self.crt_toggle)
        audit_log = QPushButton("AUDIT LOG")
        audit_log.clicked.connect(self.open_audit_log)
        audit_log.setVisible(
            is_admin_role(self.user["role"]) or int(self.user["clearance"]) >= 3
        )
        theme_row.addWidget(audit_log)
        theme_row.addStretch(1)
        console_layout.addLayout(theme_row)
        self.workspace_tabs.addTab(console, "CONSOLE")
        self.crt_overlays = [
            CRTOverlay(container, self.themes.get(self._current_theme, THEMES["Classic Green"])["accent"]),
            CRTOverlay(console, self.themes.get(self._current_theme, THEMES["Classic Green"])["accent"]),
        ]
        self._crt_enabled = preferences["crt_filter"]
        for page in (container, console):
            page.installEventFilter(self)
        self.workspace_tabs.currentChanged.connect(self._position_crt_overlays)
        self._set_crt_window_style(self._crt_enabled)
        self._position_crt_overlays()
        self.console_write("LSH DATA BANK // SECURE CONSOLE READY")
        self.console_write("Type HELP to list available commands.")
        self.nav.setCurrentRow(0)
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(10000)
        self.poll_timer.timeout.connect(self._poll_messages)
        self.poll_timer.start()
        self.presence_timer = QTimer(self)
        self.presence_timer.setInterval(30000)
        self.presence_timer.timeout.connect(self._heartbeat_presence)
        self.presence_timer.start()
        self._overview_notifications_loaded = False
        QTimer.singleShot(1000, self._heartbeat_presence)
        QApplication.instance().installEventFilter(self)

    def _heartbeat_presence(self):
        if getattr(self.auth, "busy", False) or not getattr(self.auth, "sessionActive", False):
            return
        self._run(
            lambda: self.operations.mark_online(int(self.user["id"])),
            lambda _result: None,
            "UPDATING ONLINE PRESENCE",
        )

    def _navigate(self, index):
        if 0 <= index < self.pages.count():
            self.pages.setCurrentIndex(index)
            self.page_title.setText(self.page_names[index])
            if index == 1:
                self.refresh_documents()
            elif index == 2:
                self.refresh_operations()
            elif index == 3:
                self.refresh_map()
            elif index == 4:
                self.refresh_conversations()
            elif index == 5:
                self.refresh_resources()
            elif index == 6:
                self.refresh_notifications()
            elif index == 7:
                self.refresh_users()
            elif index == 0:
                self.refresh_operations()

    def console_write(self, text):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.console_output.appendPlainText(f"[{stamp}] {text}")

    def execute_console_command(self):
        command = self.console_input.text().strip()
        if not command:
            return
        self.console_input.clear()
        self.console_write(f"> {command}")
        parts = command.split(maxsplit=1)
        action = parts[0].upper()
        argument = parts[1].strip() if len(parts) > 1 else ""
        if action in ("HELP", "?"):
            self.console_write(CONSOLE_HELP)
        elif action == "STATUS":
            self.console_write(self.auth.status)
            self.console_write(self.operation_status.text())
        elif action == "DATABASE":
            self.console_write(
                f"DATABASE // {'CONNECTED' if self.db else 'DISCONNECTED'} // {self.auth.status}"
            )
        elif action == "WHOAMI":
            self.console_write(
                f"{self.user['display_name']} // {self.user['role']} // "
                f"CLEARANCE {self.user['clearance']} // {self.user.get('division') or 'GENERAL'}"
            )
        elif action == "OPEN":
            destinations = {
                "WORKSPACE": 0, "MAP": 1, "ADMIN MAP": 2, "DOCUMENTS": 3,
                "OPERATIONS": 4, "MESSAGES": 5, "RESOURCES": 6,
                "NOTIFICATIONS": 7, "ADMIN": 8,
            }
            destination = destinations.get(argument.upper())
            if destination is None:
                self.console_write("Unknown workspace. Type HELP for destinations.")
            elif destination == 1:
                self.nav.setCurrentRow(3)
                self.workspace_tabs.setCurrentIndex(0)
            elif destination == 2:
                if is_admin_role(self.user["role"]):
                    self.nav.setCurrentRow(3)
                    self.workspace_tabs.setCurrentIndex(0)
                else:
                    self.console_write("ACCESS DENIED // administrator role required")
            elif destination == 0:
                self.workspace_tabs.setCurrentIndex(0)
            else:
                row = destination - 2
                if row == 6 and not is_admin_role(self.user["role"]) and int(self.user["clearance"]) < 4:
                    self.console_write("ACCESS DENIED // administrator clearance required")
                else:
                    self.nav.setCurrentRow(row)
                    self.workspace_tabs.setCurrentIndex(0)
        elif action == "MAP":
            if argument.upper() == "ADMIN":
                if is_admin_role(self.user["role"]):
                    self.nav.setCurrentRow(3)
                    self.workspace_tabs.setCurrentIndex(0)
                else:
                    self.console_write("ACCESS DENIED // administrator role required")
            elif argument:
                self.console_write("Usage: MAP [ADMIN]")
            else:
                self.nav.setCurrentRow(3)
                self.workspace_tabs.setCurrentIndex(0)
        elif action in ("OPERATION", "OPERATIONS"):
            self.workspace_tabs.setCurrentIndex(0)
            self.nav.setCurrentRow(2)
        elif action in ("MISSION", "MISSIONS"):
            if is_admin_role(self.user["role"]):
                self.open_mission_bank()
            else:
                self.workspace_tabs.setCurrentIndex(0)
                self.nav.setCurrentRow(2)
        elif action == "ARSENAL":
            if is_admin_role(self.user["role"]):
                self.open_arsenal_admin()
            else:
                self.workspace_tabs.setCurrentIndex(0)
                self.nav.setCurrentRow(5)
        elif action == "MESSAGES":
            self.workspace_tabs.setCurrentIndex(0)
            self.nav.setCurrentRow(4)
        elif action == "LIST":
            if argument.upper() == "USERS":
                if is_admin_role(self.user["role"]) or int(self.user["clearance"]) >= 4:
                    self.workspace_tabs.setCurrentIndex(0)
                    self.nav.setCurrentRow(7)
                else:
                    self.console_write("ACCESS DENIED // administrator clearance required")
            else:
                self._list_console_documents(argument)
        elif action == "SEARCH":
            if not argument:
                self.console_write("Usage: SEARCH <text>")
            elif argument.upper() == "ALL":
                self._list_console_documents("ALL")
            else:
                self._run(
                    lambda: self.db.list_documents(
                        self.user, query=argument, limit=200
                    ),
                    lambda rows: self._write_document_listing(rows, "SEARCH RESULTS"),
                    "SEARCHING DOCUMENTS",
                )
        elif action == "READ":
            if not argument:
                self.console_write("Usage: READ <ID|title|template:number>")
            else:
                self._run(
                    lambda: self._resolve_document_reference(argument.strip("\"'")),
                    self._show_document,
                    "READING DOCUMENT",
                )
        elif action == "ADD":
            if argument.upper().startswith("TEMPLATE "):
                template_name = argument[9:].strip()
                self._run(
                    lambda: next(
                        (
                            template for template in self.db.list_templates()
                            if template["name"].casefold() == template_name.casefold()
                        ),
                        None,
                    ),
                    self._create_from_named_template,
                    "LOADING DOCUMENT TEMPLATE",
                )
            elif argument and argument.upper() not in DOC_TYPES:
                self.console_write("Usage: ADD [document type|TEMPLATE <name>]")
            else:
                self.create_document(argument.upper() if argument else None)
        elif action == "TEMPLATE":
            subcommand = argument.split(maxsplit=1)[0].upper() if argument else "LIST"
            if int(self.user["clearance"]) >= 4 and subcommand in (
                "LIST", "CREATE", "ADD", "EDIT", "DELETE",
            ):
                self.manage_templates()
            else:
                if argument.upper() in ("", "LIST"):
                    self.create_from_template()
                else:
                    self.console_write("ACCESS DENIED or invalid template command.")
        elif action == "EDIT":
            if argument.isdigit():
                self._run(
                    lambda: self._get_accessible_document(int(argument)),
                    self._edit_document_record,
                    "LOADING DOCUMENT",
                )
            else:
                self.console_write("Usage: EDIT <document ID>")
        elif action == "DELETE":
            if argument.isdigit():
                document_id = int(argument)
                self._run(
                    lambda: self.db.delete_document(
                        document_id, int(self.user["id"])
                    ),
                    lambda _result: self.refresh_documents(),
                    "DELETING DOCUMENT",
                )
            else:
                self.console_write("Usage: DELETE <document ID>")
        elif action == "TRASH":
            self.open_document_trash()
        elif action == "RESTORE":
            if not is_admin_role(self.user["role"]):
                self.console_write("ACCESS DENIED // administrator role required")
            elif not argument.isdigit():
                self.console_write("Usage: RESTORE <document ID>")
            else:
                self._run(
                    lambda: self.db.restore_document(
                        int(argument), int(self.user["id"])
                    ),
                    lambda restored: self.console_write(
                        "Document restored." if restored else "No deleted document with that ID."
                    ),
                    "RESTORING DOCUMENT",
                )
        elif action in ("USER", "USERS"):
            if is_admin_role(self.user["role"]) or int(self.user["clearance"]) >= 4:
                self.workspace_tabs.setCurrentIndex(0)
                self.nav.setCurrentRow(7)
            else:
                self.console_write("ACCESS DENIED // administrator clearance required")
        elif action == "REFRESH":
            self._refresh_all()
            self.console_write("Refresh requested.")
        elif action == "THEME":
            index = self.theme_selector.findText(
                argument, Qt.MatchFlag.MatchFixedString
            )
            if index < 0:
                self.console_write("Unknown theme. Available: " + ", ".join(self.themes))
            else:
                self.theme_selector.setCurrentIndex(index)
                self.apply_selected_theme()
        elif action == "CRT":
            value = argument.upper()
            enabled = not self.crt_toggle.isChecked() if value in ("", "TOGGLE") else value in ("ON", "ENABLE", "ENABLED")
            if value not in ("", "TOGGLE", "ON", "ENABLE", "ENABLED", "OFF", "DISABLE", "DISABLED"):
                self.console_write("Usage: CRT [ON|OFF|TOGGLE]")
            else:
                self.crt_toggle.setChecked(enabled)
        elif action == "PREFERENCES":
            self.workspace_tabs.setCurrentIndex(1)
            self.console_write(
                "DISPLAY PREFERENCES // use VISUAL THEME and CRT DISPLAY controls above."
            )
        elif action == "CLEAR":
            self.console_output.clear()
        elif action in ("AUDIT_LOG", "AUDIT"):
            self.open_audit_log()
        elif action == "HISTORY":
            if not is_admin_role(self.user["role"]):
                self.console_write("ACCESS DENIED // administrator role required")
            elif not argument.isdigit():
                self.console_write("Usage: HISTORY <document ID>")
            else:
                self.show_document_history(int(argument))
        elif action == "DISCORD" and argument.upper() == "WEBHOOK":
            self.configure_webhooks()
        elif action == "LOGOUT":
            self.auth.logout()
        elif action in ("EXIT", "QUIT"):
            self.close()
        else:
            self.console_write("Unknown command. Type HELP for available commands.")

    def _get_accessible_document(self, document_id):
        document = self.db.get_document(document_id)
        if not self.db.can_access_document(self.user, document):
            raise PermissionError("Document access denied.")
        return document

    def _resolve_document_reference(self, reference):
        reference = reference.strip().strip("\"'")
        document = None
        if reference.isdigit():
            document = self.db.get_document(int(reference))
        elif ":" in reference:
            template_name, separator, number = reference.rpartition(":")
            if separator and template_name.strip() and number.strip().isdigit():
                document = self.db.get_template_document(
                    template_name.strip(), int(number)
                )
        if document is None:
            candidates = self.db.list_documents(
                self.user, query=reference, limit=200
            )
            filename = (
                reference if reference.lower().endswith(".txt")
                else f"{reference}.txt"
            )
            exact = next(
                (
                    row for row in candidates
                    if row["title"].casefold() == reference.casefold()
                    or (
                        row["legacy_name"]
                        and row["legacy_name"].casefold()
                        in (reference.casefold(), filename.casefold())
                    )
                ),
                None,
            )
            if exact:
                document = self.db.get_document(int(exact["id"]))
        if not self.db.can_access_document(self.user, document):
            raise PermissionError("Document not found or access denied.")
        return document

    def _list_console_documents(self, argument):
        requested = argument.strip()
        doc_type = None
        template_name = None
        if requested and requested.upper() not in ("DOCUMENTS", "ALL"):
            normalized = requested.upper()
            if normalized in DOC_TYPES:
                doc_type = normalized
            else:
                def find_template():
                    return next(
                        (
                            template["name"]
                            for template in self.db.list_templates()
                            if template["name"].casefold() == requested.casefold()
                        ),
                        None,
                    )

                self._run(
                    find_template,
                    lambda name: self._load_console_document_list(
                        doc_type, name, requested
                    ),
                    "LOOKING UP DOCUMENT TEMPLATE",
                )
                return
        self._load_console_document_list(doc_type, template_name, requested)

    def _load_console_document_list(self, doc_type, template_name, requested):
        if requested and requested.upper() not in ("DOCUMENTS", "ALL") and not (
            doc_type or template_name
        ):
            self.console_write(
                "Unknown document type or template. Use LIST [type|template name]."
            )
            return
        self._run(
            lambda: self.db.list_documents(
                self.user, doc_type=doc_type, template_name=template_name,
                limit=500,
            ),
            lambda rows: self._write_document_listing(rows, "ACCESSIBLE DOCUMENTS"),
            "LOADING DOCUMENT LIST",
        )

    def _write_document_listing(self, rows, title):
        if not rows:
            self.console_write(f"{title} // NO MATCHES")
            return
        self.console_write(title)
        for row in rows:
            category = row["template_name"] or row["doc_type"]
            template_number = (
                f" #{row['template_number']}"
                if row["template_number"] is not None else ""
            )
            self.console_write(
                f"#{int(row['id']):04d} [{category}]{template_number} "
                f"{row['title']} // {row['division']} // L{row['clearance']}"
            )
        self.console_write(f"{len(rows)} DOCUMENT(S)")

    def _create_from_named_template(self, template):
        if not template:
            self.console_write("Template not found. Use TEMPLATE LIST.")
            return
        self._template_document_dialog(template)

    def apply_selected_theme(self):
        name = self.theme_selector.currentText()
        try:
            save_app_preferences(crt_palette=name)
            install_styles(QApplication.instance(), name, self.themes)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Theme not saved", str(exc))
            return
        self._current_theme = name
        accent = self.themes[name]["accent"]
        for overlay in self.crt_overlays:
            overlay.set_tint(accent)
        self._set_crt_window_style(self._crt_enabled)
        self.console_write(f"VISUAL THEME SET // {name}")

    def create_custom_theme(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Create custom theme")
        dialog.resize(520, 500)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        name = QLineEdit()
        name.setPlaceholderText("My Theme")
        form.addRow("Theme name", name)
        theme = dict(self.themes.get(self._current_theme, THEMES["Classic Green"]))
        color_buttons = {}
        color_labels = {
            "bg": "Window background",
            "panel": "Panel background",
            "accent": "Accent / CRT phosphor",
            "text": "Primary text",
            "muted": "Secondary text",
            "line": "Borders",
            "button": "Button background",
        }

        def update_color(key, button):
            selected = QColorDialog.getColor(
                QColor(theme[key]), dialog, f"Choose {color_labels[key]}"
            )
            if selected.isValid():
                theme[key] = selected.name()
                button.setText(theme[key].upper())
                button.setStyleSheet(
                    f"background: {theme[key]}; color: {theme['text']}; "
                    f"border: 1px solid {theme['line']};"
                )

        for key, label in color_labels.items():
            button = QPushButton(theme[key].upper())
            button.clicked.connect(
                lambda _checked=False, color_key=key, picker=button:
                update_color(color_key, picker)
            )
            color_buttons[key] = button
            form.addRow(label, button)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.rejected.connect(dialog.reject)

        def save_theme():
            theme_name = name.text().strip()
            if not theme_name:
                QMessageBox.warning(dialog, "Theme name", "Enter a name for your theme.")
                return
            if theme_name in THEMES:
                QMessageBox.warning(
                    dialog, "Theme name",
                    "Choose a name that is not already used by a built-in theme.",
                )
                return
            if theme_name in self.themes and QMessageBox.question(
                dialog, "Replace custom theme",
                f"Replace the existing '{theme_name}' theme?",
            ) != QMessageBox.StandardButton.Yes:
                return
            custom_themes = dict(load_app_preferences().get("custom_themes", {}))
            custom_themes[theme_name] = dict(theme)
            try:
                save_app_preferences(custom_themes=custom_themes)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(dialog, "Theme not saved", str(exc))
                return
            self.themes[theme_name] = dict(theme)
            if self.theme_selector.findText(theme_name) < 0:
                self.theme_selector.addItem(theme_name)
            self.theme_selector.setCurrentText(theme_name)
            dialog.accept()
            self.apply_selected_theme()

        buttons.accepted.connect(save_theme)
        layout.addWidget(buttons)
        dialog.exec()

    def set_crt_filter(self, enabled):
        try:
            save_app_preferences(crt_filter=bool(enabled))
        except (OSError, ValueError) as exc:
            self.crt_toggle.blockSignals(True)
            self.crt_toggle.setChecked(not enabled)
            self.crt_toggle.blockSignals(False)
            QMessageBox.warning(self, "CRT preference not saved", str(exc))
            return
        self._crt_enabled = bool(enabled)
        self._set_crt_window_style(self._crt_enabled)
        self._position_crt_overlays()
        self.crt_toggle.setText("CRT DISPLAY: ON" if enabled else "CRT DISPLAY: OFF")
        self.console_write(
            "TUBE-TV CRT EFFECT ENABLED // HEAVY SCANLINES · ROLLING TRACKING · PHOSPHOR GRAIN · GLASS BEZEL"
            if enabled else "CRT EFFECT DISABLED // CLEAN DISPLAY"
        )

    def _position_crt_overlays(self, _index=None):
        if not hasattr(self, "crt_overlays"):
            return
        for index, overlay in enumerate(self.crt_overlays):
            page = self.workspace_tabs.widget(index)
            if overlay.parentWidget() is not page:
                overlay.setParent(page)
            overlay.setGeometry(page.rect())
            should_show = self._crt_enabled and index == self.workspace_tabs.currentIndex()
            overlay.setVisible(should_show)
            if should_show:
                overlay.raise_()

    def _set_crt_window_style(self, enabled):
        self.crt_frame_header.setVisible(enabled)
        self.window_shell.setProperty("crtMode", bool(enabled))
        if enabled:
            theme = self.themes.get(self._current_theme, THEMES["Classic Green"])
            accent, panel, line = theme["accent"], theme["panel"], theme["line"]
            self.window_shell.setStyleSheet(
                f"QWidget#crtShell {{ background: {theme['bg']}; "
                f"border: 3px solid {line}; border-radius: 12px; }} "
                f"QLabel#crtFrameHeader {{ color: {accent}; background: {panel}; "
                f"border-bottom: 2px solid {line}; padding: 5px; "
                "font: bold 9pt 'Consolas'; letter-spacing: 2px; }"
            )
            self.window_shell.layout().setContentsMargins(8, 8, 8, 8)
        else:
            self.window_shell.setStyleSheet("")
            self.window_shell.layout().setContentsMargins(0, 0, 0, 0)

    def eventFilter(self, watched, event):
        if (
            isinstance(watched, QWidget)
            and (
                watched is self
                or (not watched.isWindow() and self.isAncestorOf(watched))
            )
            and event.type() in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseMove,
            )
        ):
            position = self.mapFromGlobal(event.globalPosition().toPoint())
            edges = self._resize_edges_at(position, self.size())
            if event.type() == QEvent.Type.MouseButtonPress and (
                event.button() == Qt.MouseButton.LeftButton
            ) and edges:
                handle = self.windowHandle()
                if handle and handle.startSystemResize(edges):
                    return True
            if event.type() == QEvent.Type.MouseMove:
                self._set_resize_cursor(edges)
        if watched in (
            self.workspace_tabs.widget(0), self.workspace_tabs.widget(1)
        ) and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            QTimer.singleShot(0, self._position_crt_overlays)
        if watched in self._map_detail_splitters and event.type() == QEvent.Type.Resize:
            info = self._map_detail_splitters[watched]
            self._fit_info_panel(watched, info, info.toPlainText())
        return super().eventFilter(watched, event)

    @staticmethod
    def _resize_edges_at(position, size, margin=7):
        edges = Qt.Edge(0)
        if position.x() <= margin:
            edges |= Qt.Edge.LeftEdge
        elif position.x() >= size.width() - margin:
            edges |= Qt.Edge.RightEdge
        if position.y() <= margin:
            edges |= Qt.Edge.TopEdge
        elif position.y() >= size.height() - margin:
            edges |= Qt.Edge.BottomEdge
        return edges

    def _set_resize_cursor(self, edges):
        if edges in (Qt.Edge.LeftEdge | Qt.Edge.RightEdge,):
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif edges in (Qt.Edge.TopEdge | Qt.Edge.BottomEdge,):
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif edges in (
            Qt.Edge.TopEdge | Qt.Edge.LeftEdge,
            Qt.Edge.BottomEdge | Qt.Edge.RightEdge,
        ):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif edges in (
            Qt.Edge.TopEdge | Qt.Edge.RightEdge,
            Qt.Edge.BottomEdge | Qt.Edge.LeftEdge,
        ):
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        else:
            self.unsetCursor()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_crt_overlays()
        QTimer.singleShot(0, self._position_crt_overlays)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._position_crt_overlays)
        QTimer.singleShot(80, self._position_crt_overlays)

    @staticmethod
    def _page(title, description=""):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 8, 24, 24)
        if title:
            heading = QLabel(title)
            heading.setObjectName("sectionTitle")
            layout.addWidget(heading)
        if description:
            note = QLabel(description)
            note.setWordWrap(True)
            note.setObjectName("muted")
            layout.addWidget(note)
        return page, layout

    def _overview_page(self):
        page, layout = self._page("OPERATIONS TERMINAL", "Connected to the shared PostgreSQL database. Database requests run in background workers.")
        self.overview_status = QLabel()
        self.overview_status.setObjectName("status")
        layout.addWidget(self.overview_status)
        row = QHBoxLayout()
        for label, click in (
            ("DOCUMENTS", lambda: self.nav.setCurrentRow(1)),
            ("OPERATIONS", lambda: self.nav.setCurrentRow(2)),
            ("MESSAGES", lambda: self.nav.setCurrentRow(4)),
        ):
            button = QPushButton(label)
            button.setMinimumHeight(60)
            button.clicked.connect(click)
            row.addWidget(button)
        layout.addLayout(row)
        self.overview_info = QLabel()
        self.overview_info.setWordWrap(True)
        self.overview_info.setObjectName("muted")
        layout.addWidget(self.overview_info)
        notification_header = QHBoxLayout()
        notification_header.addWidget(QLabel("NOTIFICATIONS"))
        notification_header.addStretch(1)
        self.overview_notifications_button = QPushButton("OPEN NOTIFICATIONS")
        self.overview_notifications_button.clicked.connect(
            lambda: self.nav.setCurrentRow(6)
        )
        notification_header.addWidget(self.overview_notifications_button)
        layout.addLayout(notification_header)
        self.overview_notifications = QListWidget()
        self.overview_notifications.setMaximumHeight(190)
        self.overview_notifications.itemDoubleClicked.connect(
            lambda _item: self.nav.setCurrentRow(6)
        )
        layout.addWidget(self.overview_notifications)
        quick_links = QHBoxLayout()
        for label, destination in (
            ("RESOURCES & ARSENAL", 5),
            ("NOTIFICATIONS", 6),
        ):
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, row=destination: self.nav.setCurrentRow(row))
            quick_links.addWidget(button)
        layout.addLayout(quick_links)
        layout.addStretch(1)
        return page

    def _documents_page(self):
        page, layout = self._page(
            "DOCUMENT ARCHIVE",
            "Search and manage documents permitted by your role, division, and clearance.",
        )
        controls = QHBoxLayout()
        self.doc_search = QLineEdit()
        self.doc_search.setPlaceholderText("Search documents")
        self.doc_search.returnPressed.connect(self.refresh_documents)
        controls.addWidget(self.doc_search, 1)
        search = QPushButton("SEARCH")
        search.clicked.connect(self.refresh_documents)
        controls.addWidget(search)
        add = QPushButton("NEW DOCUMENT")
        add.clicked.connect(self.create_document)
        controls.addWidget(add)
        edit = QPushButton("EDIT")
        edit.clicked.connect(self.edit_document)
        controls.addWidget(edit)
        delete = QPushButton("DELETE")
        delete.clicked.connect(self.delete_document)
        controls.addWidget(delete)
        from_template = QPushButton("NEW FROM TEMPLATE")
        from_template.clicked.connect(self.create_from_template)
        controls.addWidget(from_template)
        templates = QPushButton("MANAGE TEMPLATES")
        templates.clicked.connect(self.manage_templates)
        templates.setVisible(int(self.user["clearance"]) >= 4)
        controls.addWidget(templates)
        trash = QPushButton("TRASH / RESTORE")
        trash.clicked.connect(self.open_document_trash)
        trash.setVisible(is_admin_role(self.user["role"]))
        controls.addWidget(trash)
        import_legacy = QPushButton("IMPORT LEGACY .TXT")
        import_legacy.setVisible(is_admin_role(self.user["role"]))
        import_legacy.clicked.connect(self.import_legacy_documents)
        controls.addWidget(import_legacy)
        layout.addLayout(controls)
        self.documents_table = self._table(
            ["ID", "TITLE", "TYPE", "TEMPLATE", "NUMBER", "DIVISION", "CLEARANCE", "UPDATED"]
        )
        self.documents_table.cellDoubleClicked.connect(lambda *_: self.open_document())
        layout.addWidget(self.documents_table, 1)
        self.documents_table.itemSelectionChanged.connect(
            lambda: self._select_row(self.documents_table, "document")
        )
        return page

    def _operations_page(self):
        page, layout = self._page(
            "OPERATIONS",
            "Operation, BP, mission, and territory actions use the existing server-side rules and permissions.",
        )
        controls = QHBoxLayout()
        for text, callback in (
            ("REFRESH", self.refresh_operations),
            ("OPEN OPERATIONS MAP", lambda: self.nav.setCurrentRow(3)),
            ("START OPERATION", self.start_operation),
            ("CLOSE OPERATION", self.close_operation),
            ("JOIN REQUEST", self.request_operation_join),
            ("LEAVE OPERATION", self.leave_operation),
            ("REVIEW JOIN REQUESTS", self.review_operation_requests),
            ("OPERATION HISTORY", self.open_operation_history),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            if text == "REVIEW JOIN REQUESTS":
                button.setVisible(is_admin_role(self.user["role"]))
            controls.addWidget(button)
        layout.addLayout(controls)
        self.operation_status = QLabel()
        self.operation_status.setObjectName("status")
        layout.addWidget(self.operation_status)
        self.operations_overview = QLabel()
        self.operations_overview.setWordWrap(True)
        self.operations_overview.setObjectName("muted")
        layout.addWidget(self.operations_overview)
        self.point_status = QLabel()
        self.point_status.setObjectName("muted")
        layout.addWidget(self.point_status)
        layout.addStretch(1)
        return page

    def _map_page(self):
        page, layout = self._page(
            "ADMIN MAP" if is_admin_role(self.user["role"]) else "OPERATIONS MAP",
            "Operations map for mission reconnaissance and actions. Administrator tools and hidden territory intel appear for administrators.",
        )
        controls = QHBoxLayout()
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(self.refresh_map)
        controls.addWidget(refresh)
        center = QPushButton("CENTER MAP")
        center.clicked.connect(lambda: self.map_canvas.center_map())
        controls.addWidget(center)
        controls.addWidget(QLabel("ACTION (POINT COST SHOWN)"))
        self.map_action = QComboBox()
        for label, code in (
            ("MANUAL RECON // 1 BP", "manual_recon"),
            ("RECON GOVERNMENT // 1 BP total", "recon_government"),
            ("RECON ENEMY ORG // 1 BP total", "recon_enemy"),
            ("COMPLETE MISSION // free", "complete_mission"),
            ("CONQUER // 1 BP", "conquer"),
            ("DEFEND // 1 BP", "defend"),
            ("EXTRACT // 1 BP", "extract"),
        ):
            self.map_action.addItem(label, code)
        controls.addWidget(self.map_action)
        action = QPushButton("PERFORM ACTION")
        action.clicked.connect(self.perform_map_action)
        controls.addWidget(action)
        layout.addLayout(controls)
        point_help = QLabel(
            "PLAYER BP is operation-only. Manual recon costs 1 BP; faction recon costs "
            "1 BP total per faction; complete mission is free; conquer, defend, and extract "
            "cost 1 BP each. Administrators may select a persistent NPC BP reserve."
        )
        point_help.setWordWrap(True)
        point_help.setObjectName("muted")
        layout.addWidget(point_help)
        self.map_admin_controls = QWidget()
        admin_controls = QHBoxLayout(self.map_admin_controls)
        admin_controls.setContentsMargins(0, 0, 0, 0)
        for label, callback in (
            ("DRAW PLOT", self.begin_map_drawing),
            ("EDIT BOUNDARY", self.edit_map_boundary),
            ("SAVE BOUNDARY", self.save_map_boundary),
            ("CANCEL EDIT", self.cancel_map_drawing),
            ("RENAME / COLOR", self.edit_map_plot),
            ("MANUAL NEIGHBORS", self.edit_map_neighbors),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            admin_controls.addWidget(button)
        self.map_owner = QComboBox()
        self.map_owner.addItems(list(OWNERS))
        admin_controls.addWidget(self.map_owner)
        admin_controls.addWidget(QLabel("SPEND FROM"))
        self.map_npc = QComboBox()
        self.map_npc.addItem("PLAYER BP", None)
        admin_controls.addWidget(self.map_npc)
        set_owner = QPushButton("SET OWNER")
        set_owner.clicked.connect(self.set_map_owner)
        admin_controls.addWidget(set_owner)
        self.map_admin_controls.setVisible(is_admin_role(self.user["role"]))
        layout.addWidget(self.map_admin_controls)
        map_split = QSplitter(Qt.Orientation.Horizontal)
        self.map_splitter = map_split
        map_split.installEventFilter(self)
        self.map_canvas = TerritoryMapCanvas(admin=is_admin_role(self.user["role"]))
        self.map_canvas.plotSelected.connect(self.select_map_plot)
        self.map_details = QPlainTextEdit()
        self.map_details.setReadOnly(True)
        self.map_details.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.map_details.setPlaceholderText("Select a plot on the map to inspect its territory and mission status.")
        map_split.addWidget(self.map_canvas)
        map_split.addWidget(self.map_details)
        self._map_detail_splitters[map_split] = self.map_details
        self.map_splitter = map_split
        map_split.setStretchFactor(0, 3)
        map_split.setStretchFactor(1, 1)
        layout.addWidget(map_split, 3)
        self.plots_table = self._table(["ID", "PLOT", "OWNER", "COLOR", "MISSION"])
        self.plots_table.itemSelectionChanged.connect(
            self.select_map_table_row
        )
        layout.addWidget(self.plots_table, 1)
        return page

    def _messages_page(self):
        page, layout = self._page(
            "MESSAGES",
            "MSN-style contact list and conversation window. Select a contact or group to open the chat.",
        )
        controls = QHBoxLayout()
        refresh = QPushButton("REFRESH CONVERSATIONS")
        refresh.clicked.connect(self.refresh_conversations)
        controls.addWidget(refresh)
        dm = QPushButton("NEW DIRECT MESSAGE")
        dm.clicked.connect(self.create_dm)
        controls.addWidget(dm)
        group = QPushButton("NEW GROUP CHAT")
        group.clicked.connect(self.create_group_chat)
        controls.addWidget(group)
        squads = QPushButton("SQUADS")
        squads.clicked.connect(self.open_squads)
        controls.addWidget(squads)
        members = QPushButton("VIEW MEMBERS")
        members.clicked.connect(self.show_conversation_members)
        controls.addWidget(members)
        leave = QPushButton("LEAVE GROUP / SQUAD")
        leave.clicked.connect(self.leave_conversation)
        controls.addWidget(leave)
        delete = QPushButton("DELETE GROUP / SQUAD")
        delete.clicked.connect(self.delete_conversation)
        controls.addWidget(delete)
        layout.addLayout(controls)
        split = QSplitter(Qt.Orientation.Horizontal)
        contact_panel = QWidget()
        contact_layout = QVBoxLayout(contact_panel)
        contact_layout.setContentsMargins(0, 0, 0, 0)
        contact_layout.addWidget(QLabel("CONTACTS / CONVERSATIONS"))
        self.conversation_search = QLineEdit()
        self.conversation_search.setPlaceholderText("Find a contact or group")
        self.conversation_search.textChanged.connect(self._filter_conversations)
        contact_layout.addWidget(self.conversation_search)
        self.conversation_list = QListWidget()
        self.conversation_list.currentRowChanged.connect(self.open_conversation)
        contact_layout.addWidget(self.conversation_list, 1)
        split.addWidget(contact_panel)
        chat_panel = QWidget()
        chat = QVBoxLayout(chat_panel)
        chat.setContentsMargins(12, 0, 0, 0)
        self.chat_title = QLabel("Select a conversation")
        self.chat_title.setObjectName("sectionTitle")
        chat.addWidget(self.chat_title)
        self.chat_presence = QLabel("Select a conversation to view messages.")
        self.chat_presence.setObjectName("muted")
        chat.addWidget(self.chat_presence)
        self.message_scroll = QScrollArea()
        self.message_scroll.setWidgetResizable(True)
        self.message_scroll.setObjectName("messageTranscript")
        self.message_contents = QWidget()
        self.message_bubble_layout = QVBoxLayout(self.message_contents)
        self.message_bubble_layout.setContentsMargins(10, 12, 10, 12)
        self.message_bubble_layout.setSpacing(8)
        self.message_bubble_layout.addStretch(1)
        self.message_scroll.setWidget(self.message_contents)
        chat.addWidget(self.message_scroll, 1)
        send_row = QHBoxLayout()
        self.message_input = QLineEdit()
        self.message_input.setMaxLength(4000)
        self.message_input.setPlaceholderText("Write a message")
        self.message_input.returnPressed.connect(self.send_message)
        send_row.addWidget(self.message_input, 1)
        send = QPushButton("SEND")
        send.clicked.connect(self.send_message)
        send_row.addWidget(send)
        chat.addLayout(send_row)
        split.addWidget(chat_panel)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        layout.addWidget(split, 1)
        return page

    def _admin_page(self):
        page, layout = self._page(
            "ADMINISTRATION",
            "User access is managed through the existing clearance-aware database service.",
        )
        controls = QHBoxLayout()
        refresh = QPushButton("REFRESH USERS")
        refresh.clicked.connect(self.refresh_users)
        controls.addWidget(refresh)
        create = QPushButton("CREATE USER")
        create.clicked.connect(self.create_user)
        controls.addWidget(create)
        deactivate = QPushButton("DEACTIVATE SELECTED")
        deactivate.clicked.connect(self.deactivate_user)
        controls.addWidget(deactivate)
        edit_user = QPushButton("EDIT SELECTED")
        edit_user.clicked.connect(self.edit_user)
        controls.addWidget(edit_user)
        admin_map = QPushButton("OPEN ADMIN MAP")
        admin_map.clicked.connect(lambda: self.nav.setCurrentRow(3))
        admin_map.setVisible(is_admin_role(self.user["role"]))
        controls.addWidget(admin_map)
        layout.addLayout(controls)
        if is_admin_role(self.user["role"]):
            campaign = QPushButton("CAMPAIGN / MISSION TOOLS")
            campaign.clicked.connect(self.open_campaign_tools)
            layout.addWidget(campaign)
            arsenal_admin = QPushButton("ARSENAL CATALOG / ACCESS RULES")
            arsenal_admin.clicked.connect(self.open_arsenal_admin)
            layout.addWidget(arsenal_admin)
            webhooks = QPushButton("DISCORD WEBHOOKS")
            webhooks.clicked.connect(self.configure_webhooks)
            layout.addWidget(webhooks)
        self.users_table = self._table(
            ["ID", "USERNAME", "DISPLAY NAME", "RANK", "CREDIT GRADE", "DIVISION", "CLEARANCE", "ROLE", "ACTIVE"]
        )
        self.users_table.itemSelectionChanged.connect(
            lambda: self._select_row(self.users_table, "user")
        )
        layout.addWidget(self.users_table, 1)
        return page

    def open_audit_log(self):
        if not is_admin_role(self.user["role"]) and int(self.user["clearance"]) < 3:
            QMessageBox.warning(self, "Access denied", "Audit log access requires clearance level 3.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("System audit log")
        dialog.resize(900, 600)
        layout = QVBoxLayout(dialog)
        output = QPlainTextEdit()
        output.setReadOnly(True)
        layout.addWidget(output, 1)
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(lambda: self._run(
            self._read_audit_log,
            lambda rows: output.setPlainText(self._format_audit_log(rows)),
            "LOADING AUDIT LOG",
        ))
        layout.addWidget(refresh)
        refresh.click()
        dialog.exec()

    def _read_audit_log(self):
        with self.db.connect() as con:
            return con.execute(
                """SELECT u.username, u.role, audit_log.actor_id, audit_log.action,
                          audit_log.object_type, audit_log.object_id, audit_log.details,
                          audit_log.created_at
                   FROM audit_log
                   LEFT JOIN users u ON u.id = audit_log.actor_id
                   ORDER BY audit_log.created_at DESC
                   LIMIT 100"""
            ).fetchall()

    def _format_audit_log(self, rows):
        lines = []
        viewer_role = str(self.user["role"]).upper()
        for row in rows:
            role = str(row["role"] or "").upper()
            details = str(row["details"] or "")
            if role == "MOON" and viewer_role != "MOON":
                actor = "CLASSIFIED"
                details = details.replace("role=MOON", "role=CLASSIFIED")
            else:
                if viewer_role != "MOON":
                    details = details.replace("role=MOON", "role=CLASSIFIED")
                actor = row["username"] or ("SYSTEM" if row["role"] is None else "Unknown")
            object_ref = ""
            if row["object_type"] is not None:
                object_ref = f" // {row['object_type']} #{row['object_id']}"
            lines.append(
                f"[{row['created_at']}] {actor}: {row['action']}{object_ref}"
                + (f" // {details}" if details else "")
            )
        return "\n".join(lines) if lines else "No audit records found."

    def configure_webhooks(self):
        if not is_admin_role(self.user["role"]):
            return
        try:
            from .discord_webhooks import get_webhook_url, save_webhook_url, test_webhook
        except ImportError:
            from discord_webhooks import get_webhook_url, save_webhook_url, test_webhook
        dialog = QDialog(self)
        dialog.setWindowTitle("Discord webhook configuration")
        form = QFormLayout(dialog)
        mission_url = QLineEdit(get_webhook_url("missions"))
        mission_url.setEchoMode(QLineEdit.EchoMode.Password)
        mission_url.setPlaceholderText("Leave blank to disable")
        developer_url = QLineEdit(get_webhook_url("developer"))
        developer_url.setEchoMode(QLineEdit.EchoMode.Password)
        developer_url.setPlaceholderText("Leave blank to disable")
        form.addRow("Mission / player webhook", mission_url)
        form.addRow("Developer updates webhook", developer_url)
        note = QLabel("Webhook URLs are stored locally. Test messages are sent asynchronously.")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QHBoxLayout()
        save = QPushButton("SAVE")
        test = QPushButton("SAVE AND SEND TEST")
        close = QPushButton("CLOSE")
        for button in (save, test, close):
            buttons.addWidget(button)
        form.addRow(buttons)

        def save_configuration(send_test=False):
            mission = mission_url.text().strip()
            developer = developer_url.text().strip()

            def operation():
                save_webhook_url(mission, "missions")
                save_webhook_url(developer, "developer")
                sent = []
                if send_test and mission and test_webhook(mission, "missions"):
                    sent.append("mission")
                if send_test and developer and test_webhook(developer, "developer"):
                    sent.append("developer")
                return sent

            def saved(sent):
                message = "Webhook settings saved."
                if send_test:
                    message += (
                        " Test message dispatch requested for: " + ", ".join(sent) + "."
                        if sent else " No test message was dispatched."
                    )
                QMessageBox.information(dialog, "Discord webhooks", message)

            self._run(operation, saved, "SAVING DISCORD WEBHOOKS")

        save.clicked.connect(lambda: save_configuration())
        test.clicked.connect(lambda: save_configuration(send_test=True))
        close.clicked.connect(dialog.accept)
        dialog.exec()

    def open_campaign_tools(self):
        if not is_admin_role(self.user["role"]):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Campaign administration")
        dialog.resize(780, 620)
        layout = QVBoxLayout(dialog)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        settings_page = QWidget()
        settings_form = QFormLayout(settings_page)
        settings_fields = {}
        settings_labels = {
            key: label for key, label in SETTING_LABELS.items()
            if key not in ("auto_recon_cost", "manual_recon_cost")
        }
        settings_page.setProperty("settingsFields", settings_fields)
        tabs.addTab(settings_page, "POINT / RELOCATION RULES")

        npc_page = QWidget()
        npc_layout = QVBoxLayout(npc_page)
        npc_table = self._table(["ID", "NPC", "BASE POINTS"])
        npc_layout.addWidget(npc_table, 1)
        npc_controls = QHBoxLayout()
        add_npc = QPushButton("ADD / UPDATE NPC")
        npc_controls.addWidget(add_npc)
        save_npc = QPushButton("SAVE SELECTED BALANCE")
        npc_controls.addWidget(save_npc)
        npc_layout.addLayout(npc_controls)
        tabs.addTab(npc_page, "NPC POINTS")

        placement_page = QWidget()
        placement_layout = QVBoxLayout(placement_page)
        placement_note = QLabel("Government intervention placements are generated and fixed when an operation starts.")
        placement_note.setWordWrap(True)
        placement_layout.addWidget(placement_note)
        placement_rows = QListWidget()
        placement_layout.addWidget(placement_rows, 1)
        refresh_placements = QPushButton("VIEW ACTIVE PLACEMENTS")
        placement_layout.addWidget(refresh_placements)
        tabs.addTab(placement_page, "GOVERNMENT")

        bottom = QHBoxLayout()
        save_settings = QPushButton("SAVE SETTINGS")
        def persist_settings():
            values = {key: field.value() for key, field in settings_fields.items()}
            self._run(
                lambda: self.operations.save_settings(values, int(self.user["id"])),
                lambda _result: QMessageBox.information(dialog, "Settings", "Campaign settings saved."),
                "SAVING CAMPAIGN SETTINGS",
            )
        save_settings.clicked.connect(persist_settings)
        mission_bank = QPushButton("MISSION BANK")
        mission_bank.clicked.connect(self.open_mission_bank)
        enemies = QPushButton("ENEMY REGISTER")
        enemies.clicked.connect(self.open_enemy_registry)
        bottom.addWidget(save_settings)
        bottom.addWidget(mission_bank)
        bottom.addWidget(enemies)
        bottom.addStretch(1)
        close = QPushButton("CLOSE")
        close.clicked.connect(dialog.accept)
        bottom.addWidget(close)
        layout.addLayout(bottom)
        save_settings.setEnabled(False)

        def loaded_settings(values):
            for key, label in settings_labels.items():
                field = QSpinBox()
                field.setRange(0, 100 if key.startswith("relocation_") else 1000)
                field.setValue(int(values.get(key, 0)))
                settings_fields[key] = field
                settings_form.addRow(label, field)
            save_settings.setEnabled(True)

        def loaded_npcs(rows):
            self._set_table(npc_table, rows, ["id", "name", "balance"], "npc")

        def add_npc_dialog():
            name, ok = QInputDialog.getText(dialog, "NPC points", "NPC name:")
            if not ok or not name.strip():
                return
            balance, ok = QInputDialog.getInt(dialog, "NPC points", "Base points:", 0, 0, 1000000)
            if not ok:
                return
            self._run(
                lambda: self.operations.set_npc_points(name, balance, int(self.user["id"])),
                lambda _result: self._run(self.operations.npc_point_balances, loaded_npcs, "LOADING NPC POINTS"),
                "SAVING NPC POINTS",
            )

        def save_npc_balance():
            row = npc_table.currentRow()
            if row < 0:
                QMessageBox.information(dialog, "NPC points", "Select an NPC first.")
                return
            name = npc_table.item(row, 1).text()
            balance, ok = QInputDialog.getInt(
                dialog, "NPC points", f"Base points for {name}:", int(npc_table.item(row, 2).text()), 0, 1000000
            )
            if ok:
                self._run(
                    lambda: self.operations.set_npc_points(name, balance, int(self.user["id"])),
                    lambda _result: self._run(self.operations.npc_point_balances, loaded_npcs, "LOADING NPC POINTS"),
                    "SAVING NPC POINTS",
                )

        def load_placements():
            self._run(
                lambda: self.operations.government_intervention(int(self.user["id"])),
                lambda rows: (
                    placement_rows.clear(),
                    placement_rows.addItems([f"{row['name']} // #{row['id']}" for row in rows] or ["No active placements."]),
                ),
                "LOADING GOVERNMENT PLACEMENTS",
            )

        add_npc.clicked.connect(add_npc_dialog)
        save_npc.clicked.connect(save_npc_balance)
        refresh_placements.clicked.connect(load_placements)
        self._run(
            lambda: (self.operations.settings(), self.operations.npc_point_balances()),
            lambda result: (loaded_settings(result[0]), loaded_npcs(result[1])),
            "LOADING CAMPAIGN SETTINGS",
        )
        dialog.exec()

    def open_mission_bank(self):
        if not is_admin_role(self.user["role"]):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Operation mission bank")
        dialog.resize(780, 520)
        layout = QVBoxLayout(dialog)
        missions = QListWidget()
        layout.addWidget(missions, 1)
        controls = QHBoxLayout()
        for label, callback in (
            ("NEW", lambda: self.edit_bank_mission(None, load)),
            ("EDIT", lambda: edit_selected()),
            ("DELETE", lambda: delete_selected()),
            ("REFRESH", lambda: load()),
        ):
            button = QPushButton(label)
            controls.addWidget(button)
            if label == "NEW":
                create_button = button
            elif label == "EDIT":
                edit_button = button
            elif label == "DELETE":
                delete_button = button
            else:
                refresh_button = button
        close = QPushButton("CLOSE")
        controls.addWidget(close)
        layout.addLayout(controls)
        state = {"rows": []}

        def load():
            self._run(
                self.operations.mission_bank,
                lambda rows: self._populate_mission_bank(missions, state, rows),
                "LOADING MISSION BANK",
            )

        def edit_selected():
            row = missions.currentRow()
            if row >= 0:
                self._run(
                    lambda: self.operations.bank_mission_details(int(state["rows"][row]["id"])),
                    lambda mission: self.edit_bank_mission(mission, load),
                    "LOADING MISSION DETAILS",
                )

        def delete_selected():
            row = missions.currentRow()
            if row < 0:
                return
            mission_id = int(state["rows"][row]["id"])
            if QMessageBox.question(dialog, "Delete mission", "Remove this mission from the bank?") != QMessageBox.StandardButton.Yes:
                return
            self._run(
                lambda: self.operations.delete_bank_mission(mission_id, int(self.user["id"])),
                lambda _result: load(),
                "DELETING BANK MISSION",
            )

        create_button.clicked.connect(lambda: self.edit_bank_mission(None, load))
        edit_button.clicked.connect(edit_selected)
        delete_button.clicked.connect(delete_selected)
        refresh_button.clicked.connect(load)
        close.clicked.connect(dialog.accept)
        load()
        dialog.exec()

    @staticmethod
    def _populate_mission_bank(widget, state, rows):
        state["rows"] = [_plain(row) for row in rows]
        widget.clear()
        for row in rows:
            widget.addItem(f"#{row['id']} // {row['danger']} // {row['title']}")

    def edit_bank_mission(self, existing, on_saved):
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit mission bank entry" if existing else "Create mission bank entry")
        dialog.resize(760, 760)
        form = QFormLayout(dialog)
        title = QLineEdit(str(existing.get("title", "")) if existing else "")
        description = QPlainTextEdit(str(existing.get("description", "")) if existing else "")
        threats = QPlainTextEdit(str(existing.get("threats", "")) if existing else "")
        team = QLineEdit(str(existing.get("recommended_team", "")) if existing else "")
        intel = QPlainTextEdit(str(existing.get("intel", "")) if existing else "")
        rewards = QLineEdit(str(existing.get("rewards", "")) if existing else "")
        inference = QPlainTextEdit(str(existing.get("inferential_report", "")) if existing else "")
        danger = QComboBox()
        danger.addItems(["LOW", "MEDIUM", "HIGH", "EXTREME"])
        relocation = QComboBox()
        relocation.addItems(["LOW", "MEDIUM", "HIGH", "EXTREME"])
        if existing:
            danger.setCurrentText(str(existing.get("danger", "LOW")))
            relocation.setCurrentText(str(existing.get("relocation_risk", "LOW")))
        image = QLineEdit(str(existing.get("image_url", "")) if existing else "")
        thumbnail = QLineEdit(str(existing.get("thumbnail_url", "")) if existing else "")
        enemies = QListWidget()
        enemy_state = {"rows": []}

        def populate_enemies(rows):
            enemy_state["rows"] = [_plain(row) for row in rows]
            enemies.clear()
            current_ids = set()
            if existing:
                try:
                    current_ids = {int(item["id"]) for item in json.loads(existing.get("enemy_entries_json") or "[]")}
                except (json.JSONDecodeError, TypeError, ValueError):
                    current_ids = set()
            for enemy in rows:
                item = QListWidgetItem(f"{enemy['name']} // {enemy['category']}")
                item.setData(Qt.ItemDataRole.UserRole, int(enemy["id"]))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if int(enemy["id"]) in current_ids else Qt.CheckState.Unchecked)
                enemies.addItem(item)

        for label, widget in (
            ("Title", title), ("Briefing", description), ("Danger", danger),
            ("Threats", threats), ("Recommended team", team), ("Intel", intel),
            ("Rewards", rewards), ("Relocation risk", relocation),
            ("Inferential report", inference), ("Image URL", image),
            ("Thumbnail URL", thumbnail), ("Enemy entries", enemies),
        ):
            form.addRow(label, widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(False)
        self._run(
            self.operations.enemy_registry,
            lambda rows: (
                populate_enemies(rows),
                buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(True),
            ),
            "LOADING ENEMY REGISTER",
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        enemy_ids = [
            int(enemies.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(enemies.count())
            if enemies.item(index).checkState() == Qt.CheckState.Checked
        ]
        values = (
            title.text(), description.toPlainText(), danger.currentText(),
            threats.toPlainText(), team.text(), intel.toPlainText(), rewards.text(),
            int(self.user["id"]), relocation.currentText(), inference.toPlainText(),
            enemy_ids, {}, 0, 0, 0, image.text(), thumbnail.text(),
        )
        if existing:
            operation = lambda: self.operations.update_bank_mission(
                int(existing["id"]), *values
            )
        else:
            operation = lambda: self.operations.create_bank_mission(*values)
        self._run(operation, lambda _result: on_saved(), "SAVING MISSION BANK ENTRY")

    def open_enemy_registry(self):
        if not is_admin_role(self.user["role"]):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Enemy registry")
        dialog.resize(760, 540)
        layout = QVBoxLayout(dialog)
        table = self._table(["ID", "NAME", "CATEGORY", "EQUIPMENT", "NOTES"])
        layout.addWidget(table, 1)
        controls = QHBoxLayout()
        add = QPushButton("ADD / UPDATE")
        delete = QPushButton("DELETE")
        refresh = QPushButton("REFRESH")
        close = QPushButton("CLOSE")
        for button in (add, delete, refresh, close):
            controls.addWidget(button)
        layout.addLayout(controls)

        def load():
            self._run(
                self.operations.enemy_registry,
                lambda rows: self._set_table(table, rows, ["id", "name", "category", "equipment", "notes"], "enemy"),
                "LOADING ENEMY REGISTER",
            )

        def save_enemy():
            row = table.currentRow()
            initial = [table.item(row, index).text() for index in range(1, 5)] if row >= 0 else ["", "ARMED", "", ""]
            name, ok = QInputDialog.getText(dialog, "Enemy register", "Name:", text=initial[0])
            if not ok:
                return
            category, ok = QInputDialog.getItem(dialog, "Enemy register", "Category:", ["ARMED", "VEHICLE", "SUPERHUMAN", "OTHER"], 0, False)
            if not ok:
                return
            equipment, ok = QInputDialog.getText(dialog, "Enemy register", "Equipment:", text=initial[2])
            if not ok:
                return
            notes, ok = QInputDialog.getText(dialog, "Enemy register", "Notes:", text=initial[3])
            if not ok:
                return
            self._run(
                lambda: self.operations.save_enemy(name, category, equipment, notes, int(self.user["id"])),
                lambda _result: load(),
                "SAVING ENEMY ENTRY",
            )

        def delete_enemy():
            row = table.currentRow()
            if row < 0:
                return
            enemy_id = int(table.item(row, 0).text())
            if QMessageBox.question(dialog, "Delete enemy", "Delete this registry entry?") == QMessageBox.StandardButton.Yes:
                self._run(
                    lambda: self.operations.delete_enemy(enemy_id, int(self.user["id"])),
                    lambda _result: load(),
                    "DELETING ENEMY ENTRY",
                )

        add.clicked.connect(save_enemy)
        delete.clicked.connect(delete_enemy)
        refresh.clicked.connect(load)
        close.clicked.connect(dialog.accept)
        load()
        dialog.exec()

    def open_arsenal_admin(self):
        if not is_admin_role(self.user["role"]):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Arsenal catalog and access")
        dialog.resize(900, 600)
        layout = QVBoxLayout(dialog)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        catalog_page = QWidget()
        catalog_layout = QVBoxLayout(catalog_page)
        table = self._table(["ID", "NAME", "TIER", "GRADE", "RESOURCES", "DATA", "ACTIVE", "DESCRIPTION"])
        catalog_layout.addWidget(table, 1)
        catalog_buttons = QHBoxLayout()
        create = QPushButton("NEW ITEM")
        edit = QPushButton("EDIT SELECTED")
        refresh = QPushButton("REFRESH")
        for button in (create, edit, refresh):
            catalog_buttons.addWidget(button)
        catalog_layout.addLayout(catalog_buttons)
        tabs.addTab(catalog_page, "CATALOG")

        access_page = QWidget()
        access_form = QFormLayout(access_page)
        access_fields = {}
        save_access = QPushButton("SAVE TIER REQUIREMENTS")
        save_access.setEnabled(False)
        access_form.addRow(save_access)

        def persist_access():
            values = {tier: combo.currentText() for tier, combo in access_fields.items()}
            self._run(
                lambda: [
                    self.operations.set_arsenal_tier_grade_requirement(
                        tier, grade, int(self.user["id"])
                    )
                    for tier, grade in values.items()
                ],
                lambda _result: load_items(),
                "SAVING ARSENAL ACCESS",
            )

        save_access.clicked.connect(persist_access)
        tabs.addTab(access_page, "TIER ACCESS")

        def load_items():
            self._run(
                lambda: self.operations.arsenal_items(include_inactive=True),
                lambda rows: self._set_table(
                    table, rows,
                    ["id", "name", "tier", "required_grade", "resource_cost", "data_cost", "active", "description"],
                    "arsenal_admin",
                ),
                "LOADING ARSENAL CATALOG",
            )

        def edit_item(existing=None):
            if existing is None:
                row = table.currentRow()
                if row >= 0:
                    existing = _plain({
                        "id": int(table.item(row, 0).text()),
                        "name": table.item(row, 1).text(),
                        "tier": int(table.item(row, 2).text()),
                        "required_grade": table.item(row, 3).text(),
                        "resource_cost": int(table.item(row, 4).text()),
                        "data_cost": int(table.item(row, 5).text()),
                        "active": int(table.item(row, 6).text()),
                        "description": table.item(row, 7).text(),
                    })
            form_dialog = QDialog(dialog)
            form_dialog.setWindowTitle("Edit arsenal item" if existing else "New arsenal item")
            form = QFormLayout(form_dialog)
            name = QLineEdit(str(existing.get("name", "")) if existing else "")
            description = QPlainTextEdit(str(existing.get("description", "")) if existing else "")
            tier = QSpinBox()
            tier.setRange(1, 5)
            tier.setValue(int(existing.get("tier", 1)) if existing else 1)
            resources = QSpinBox()
            resources.setRange(0, 1000000000)
            resources.setValue(int(existing.get("resource_cost", 0)) if existing else 0)
            data = QSpinBox()
            data.setRange(0, 1000000000)
            data.setValue(int(existing.get("data_cost", 0)) if existing else 0)
            active = QCheckBox("Active")
            active.setChecked(bool(int(existing.get("active", 1))) if existing else True)
            for label, widget in (
                ("Name", name), ("Description", description), ("Tier", tier),
                ("Resource cost", resources), ("Data cost", data), ("Active", active),
            ):
                form.addRow(label, widget)
            buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
            )
            buttons.accepted.connect(form_dialog.accept)
            buttons.rejected.connect(form_dialog.reject)
            form.addRow(buttons)
            if form_dialog.exec() != QDialog.DialogCode.Accepted:
                return
            item_id = int(existing["id"]) if existing else None
            values = (
                name.text(), description.toPlainText(), tier.value(),
                active.isChecked(), resources.value(), data.value(),
            )
            self._run(
                lambda: self.operations.save_arsenal_item(
                    values[0], values[1], values[2], "",
                    values[3], values[4], values[5], 2147483647,
                    int(self.user["id"]), item_id=item_id,
                ),
                lambda _result: load_items(),
                "SAVING ARSENAL ITEM",
            )

        create.clicked.connect(lambda: edit_item({}))
        edit.clicked.connect(edit_item)
        refresh.clicked.connect(load_items)
        self._run(
            lambda: (
                self.operations.arsenal_tier_grade_requirements(),
                self.operations.arsenal_items(include_inactive=True),
            ),
            lambda result: (
                self._populate_tier_requirements(access_form, access_fields, result[0]),
                self._set_table(
                    table, result[1],
                    ["id", "name", "tier", "required_grade", "resource_cost", "data_cost", "active", "description"],
                    "arsenal_admin",
                ),
                save_access.setEnabled(True),
            ),
            "LOADING ARSENAL CATALOG",
        )
        dialog.exec()

    @staticmethod
    def _populate_tier_requirements(form, fields, values):
        for tier in range(1, 6):
            combo = QComboBox()
            combo.addItems(CREDIT_GRADES)
            combo.setCurrentText(values[tier])
            fields[tier] = combo
            form.addRow(f"Tier {tier} minimum credit grade", combo)

    def _resources_page(self):
        page, layout = self._page(
            "RESOURCES & ARSENAL",
            "Review your Resources/Data balances, acquire active items, and manage your loadout.",
        )
        self.economy_status = QLabel()
        self.economy_status.setObjectName("status")
        layout.addWidget(self.economy_status)
        controls = QHBoxLayout()
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(self.refresh_resources)
        controls.addWidget(refresh)
        acquire = QPushButton("ACQUIRE SELECTED ITEM")
        acquire.clicked.connect(self.acquire_item)
        controls.addWidget(acquire)
        release = QPushButton("REMOVE SELECTED LOADOUT ITEM")
        release.clicked.connect(self.release_item)
        controls.addWidget(release)
        admin_adjust = QPushButton("ADMIN: ADJUST OPERATOR BALANCE")
        admin_adjust.clicked.connect(self.admin_adjust_economy)
        admin_adjust.setVisible(is_admin_role(self.user["role"]))
        controls.addWidget(admin_adjust)
        layout.addLayout(controls)
        self.arsenal_table = self._table(
            ["ID", "ITEM", "TIER", "GRADE", "RESOURCES", "DATA", "ACTIVE"]
        )
        self.arsenal_table.itemSelectionChanged.connect(
            lambda: self._select_row(self.arsenal_table, "arsenal")
        )
        layout.addWidget(QLabel("AVAILABLE ARSENAL"))
        layout.addWidget(self.arsenal_table, 1)
        self.loadout_table = self._table(["ID", "ITEM", "TIER", "QUANTITY"])
        self.loadout_table.itemSelectionChanged.connect(
            lambda: self._select_row(self.loadout_table, "loadout")
        )
        layout.addWidget(QLabel("MY LOADOUT"))
        layout.addWidget(self.loadout_table, 1)
        return page

    def _notifications_page(self):
        page, layout = self._page(
            "NOTIFICATIONS",
            "MSN-style inbox for system and message alerts. Select an item to read or mark it read.",
        )
        controls = QHBoxLayout()
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(self.refresh_notifications)
        controls.addWidget(refresh)
        mark_one = QPushButton("MARK SELECTED READ")
        mark_one.clicked.connect(self.mark_notification_read)
        controls.addWidget(mark_one)
        mark_read = QPushButton("MARK ALL READ")
        mark_read.clicked.connect(self.mark_all_notifications_read)
        controls.addWidget(mark_read)
        layout.addLayout(controls)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.notification_list = QListWidget()
        self.notification_list.currentRowChanged.connect(
            self._show_notification_detail
        )
        split.addWidget(self.notification_list)
        details = QWidget()
        detail_layout = QVBoxLayout(details)
        self.notification_title = QLabel("Select a notification")
        self.notification_title.setObjectName("sectionTitle")
        self.notification_category = QLabel("")
        self.notification_category.setObjectName("muted")
        self.notification_body = QLabel("")
        self.notification_body.setWordWrap(True)
        self.notification_body.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.notification_created = QLabel("")
        self.notification_created.setObjectName("muted")
        detail_layout.addWidget(self.notification_title)
        detail_layout.addWidget(self.notification_category)
        detail_layout.addWidget(self.notification_body, 1)
        detail_layout.addWidget(self.notification_created)
        split.addWidget(details)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 2)
        layout.addWidget(split, 1)
        return page

    @staticmethod
    def _table(headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        return table

    def _select_row(self, table, key):
        row = table.currentRow()
        if row >= 0:
            item = table.item(row, 0)
            self._rows[key] = table.item(row, 0).data(Qt.ItemDataRole.UserRole) if item else None

    def _set_table(self, table, rows, columns, key=None):
        table.setRowCount(len(rows))
        if key:
            self._rows[key] = None
        for row_index, row in enumerate(rows):
            record = _plain(row)
            for col_index, column in enumerate(columns):
                value = record.get(column, "")
                item = QTableWidgetItem("" if value is None else str(value))
                if col_index == 0:
                    item.setData(Qt.ItemDataRole.UserRole, record.get("id"))
                table.setItem(row_index, col_index, item)
        if table.rowCount():
            table.selectRow(0)

    def _run(self, operation, success, label="REQUEST FAILED"):
        self.app_status_bar.showMessage(label)

        def done(result):
            success(result)
            self.app_status_bar.showMessage("READY", 3000)

        def failed(error):
            QMessageBox.warning(self, "Request failed", str(error))
            self.app_status_bar.showMessage("REQUEST FAILED", 5000)

        if not self.auth.run_background(operation, done, failed):
            self.app_status_bar.showMessage(
                "Another database request is still running", 3000
            )

    def _refresh_all(self):
        query = self.doc_search.text().strip()
        user = self.user
        user_id = int(user["id"])
        self._run(
            lambda: (
                self.db.list_documents(user, query=query or None, limit=200),
                (
                    self.operations.active_operation(user_id),
                    self.operations.list_operations(),
                    self.operations.point_balances(user_id),
                ),
            ),
            lambda result: (
                self._set_table(
                    self.documents_table, result[0],
                    ["id", "title", "doc_type", "template_name", "template_number", "division", "clearance", "updated_at"],
                    "document",
                ),
                self._show_operations(result[1]),
            ),
            "REFRESHING WORKSPACE",
        )

    def refresh_documents(self):
        query = self.doc_search.text().strip()
        self._run(
            lambda: self.db.list_documents(self.user, query=query or None, limit=200),
            lambda rows: self._set_table(
                self.documents_table, rows,
                ["id", "title", "doc_type", "template_name", "template_number", "division", "clearance", "updated_at"],
                "document",
            ),
            "LOADING DOCUMENTS",
        )

    def import_legacy_documents(self):
        if not is_admin_role(self.user["role"]):
            QMessageBox.warning(
                self, "Access denied", "Administrator privileges are required."
            )
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Select the previous app's lore folder"
        )
        if not folder:
            return
        lore_path = Path(folder)
        self._run(
            lambda: self.db.import_lore(lore_path),
            lambda imported: (
                QMessageBox.information(
                    self, "Legacy archive import",
                    f"Imported {imported} new text document(s). Existing records were kept.",
                ),
                self.refresh_documents(),
            ),
            "IMPORTING LEGACY DOCUMENTS",
        )

    def _document_dialog(self, existing=None, doc_type=None):
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit document" if existing else "New document")
        dialog.resize(720, 760)
        form = QFormLayout(dialog)
        title = QLineEdit(str(existing["title"]) if existing else "")
        kind = QComboBox()
        kind.addItems(DOC_TYPES)
        if existing:
            kind.setCurrentText(existing["doc_type"])
        elif doc_type:
            kind.setCurrentText(doc_type)
        division = QComboBox()
        division.addItems(["GENERAL", *DIVISIONS])
        if existing:
            division.setCurrentText(existing["division"])
            kind.setEnabled(False)
            division.setEnabled(False)
        clearance = QSpinBox()
        clearance.setRange(1, 5 if is_admin_role(self.user["role"]) else int(self.user["clearance"]))
        clearance.setValue(int(existing["clearance"]) if existing else min(3, int(self.user["clearance"])))
        created_at = QLineEdit(str(existing["created_at"]) if existing else "")
        created_at.setPlaceholderText("ISO-8601 timestamp")
        body = QPlainTextEdit(str(existing["body"]) if existing else "")
        typed_fields = {}
        typed_labels = {}
        specs = {
            "PERSONNEL": (
                ("personnel_code", "Personnel code", "text"),
                ("full_name", "Full name", "text"),
                ("personnel_rank", "Rank", "rank"),
                ("ability", "Ability / notes", "text"),
                ("credits", "Requisition credits", "number"),
            ),
            "EXPERIMENT": (
                ("project_name", "Project", "text"),
                ("report_number", "Report number", "text"),
                ("subject", "Subject", "text"),
                ("ability_classification", "Ability classification", "text"),
                ("experiment_status", "Status", "text"),
            ),
            "MISSION": (
                ("mission_code", "Mission code", "text"),
                ("mission_status", "Status", "text"),
                ("allocation", "Requisition allocation", "number"),
            ),
            "REPORT": (
                ("report_number", "Report number", "text"),
                ("operator_name", "Operator", "text"),
                ("subject", "Subject", "text"),
                ("report_status", "Status", "text"),
            ),
        }
        for doc_type, fields in specs.items():
            for key, label, widget_type in fields:
                if widget_type == "number":
                    widget = QSpinBox()
                    widget.setRange(0, 1000000)
                elif widget_type == "rank":
                    widget = QComboBox()
                    widget.addItems(["RECRUTA", "AGENTE", "AGENTE ESPECIAL", "AGENTE CHEFE", "ESPECIALISTA", "SUPERINTENDENTE"])
                else:
                    widget = QLineEdit()
                    if key.endswith("_status"):
                        widget.setText("DRAFT" if doc_type == "REPORT" else "PLANNED")
                    elif key == "operator_name":
                        widget.setText(str(self.user.get("display_name", "")))
                typed_fields[key] = widget
                label_widget = QLabel(label)
                typed_labels[key] = label_widget
                form.addRow(label_widget, widget)
                label_widget.hide()
                widget.hide()
        form.addRow("Title", title)
        form.addRow("Type", kind)
        form.addRow("Division", division)
        form.addRow("Clearance", clearance)
        if existing:
            form.addRow("Created at", created_at)
        form.addRow("Body", body)

        def update_typed_fields(doc_type):
            visible = {field[0] for field in specs.get(doc_type, ())}
            for key, widget in typed_fields.items():
                widget.setVisible(key in visible)
                typed_labels[key].setVisible(key in visible)

        kind.currentTextChanged.connect(update_typed_fields)
        update_typed_fields(kind.currentText())
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = (
            title.text().strip(), kind.currentText(), division.currentText(),
            clearance.value(), body.toPlainText(), created_at.text().strip(),
        )
        if existing:
            self._run(
                lambda: self.db.edit_document(
                    int(existing["id"]), values[0], values[4], values[3],
                    int(self.user["id"]), created_at=values[5],
                ),
                lambda _result: self.refresh_documents(),
                "SAVING DOCUMENT",
            )
        else:
            extra = {}
            for key, widget in typed_fields.items():
                if isinstance(widget, QSpinBox):
                    extra[key] = widget.value()
                elif isinstance(widget, QComboBox):
                    extra[key] = widget.currentText()
                else:
                    extra[key] = widget.text().strip()

            def create():
                actor_id = int(self.user["id"])
                with self.db.connect() as con:
                    doc_id = self.db.create_document(
                        values[0], values[1], values[2], values[3], values[4],
                        actor_id, connection=con,
                    )
                    if values[1] == "PERSONNEL":
                        self.db.add_personnel(
                            doc_id, extra["personnel_code"], extra["full_name"],
                            values[2], extra["personnel_rank"], extra["ability"],
                            actor_id, values[3], extra["credits"], connection=con,
                        )
                    elif values[1] == "EXPERIMENT":
                        self.db.add_experiment(
                            doc_id, extra["project_name"], extra["report_number"],
                            extra["subject"], extra["ability_classification"],
                            extra["experiment_status"], actor_id, connection=con,
                        )
                    elif values[1] == "MISSION":
                        self.db.add_mission(
                            doc_id, extra["mission_code"], extra["mission_status"],
                            extra["allocation"], actor_id, connection=con,
                        )
                    elif values[1] == "REPORT":
                        self.db.add_report(
                            doc_id, extra["report_number"], extra["operator_name"],
                            extra["subject"], extra["report_status"], actor_id,
                            connection=con,
                        )
                return doc_id

            self._run(create, lambda _result: self.refresh_documents(), "CREATING DOCUMENT")

    def create_document(self, doc_type=None):
        self._document_dialog(doc_type=doc_type)

    def _selected_document_record(self):
        row = self.documents_table.currentRow()
        if row < 0:
            return None
        return int(self.documents_table.item(row, 0).text())

    def open_document(self):
        doc_id = self._selected_document_record()
        if doc_id is None:
            return
        self._run(
            lambda: self._get_accessible_document(doc_id),
            self._show_document,
            "LOADING DOCUMENT",
        )

    def _show_document(self, doc):
        if not doc:
            QMessageBox.information(self, "Document", "This document is no longer available.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(str(doc["title"]))
        dialog.resize(760, 620)
        layout = QVBoxLayout(dialog)
        info = QLabel(
            f"{doc['doc_type']} // {doc['division']} // CLEARANCE {doc['clearance']} // "
            f"CREATED {doc['created_at']}"
        )
        info.setObjectName("muted")
        layout.addWidget(info)
        body = QPlainTextEdit(str(doc["body"]))
        body.setReadOnly(True)
        layout.addWidget(body, 1)
        if is_admin_role(self.user["role"]):
            history = QPushButton("VERSION HISTORY")
            history.clicked.connect(
                lambda: self.show_document_history(int(doc["id"]))
            )
            layout.addWidget(history)
        close = QPushButton("CLOSE")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def show_document_history(self, document_id):
        if not is_admin_role(self.user["role"]):
            QMessageBox.warning(self, "Access denied", "Administrator privileges are required.")
            return

        def show_history(rows):
            dialog = QDialog(self)
            dialog.setWindowTitle(f"Document history // #{document_id}")
            dialog.resize(640, 420)
            layout = QVBoxLayout(dialog)
            history = QPlainTextEdit()
            history.setReadOnly(True)
            history.setPlainText(
                "\n".join(
                    f"Version #{row['id']} // {row['changed_at']} // {row['title']}"
                    for row in rows
                ) or "No previous versions."
            )
            layout.addWidget(history, 1)
            close = QPushButton("CLOSE")
            close.clicked.connect(dialog.accept)
            layout.addWidget(close)
            dialog.exec()

        self._run(
            lambda: self.db.history(document_id),
            show_history,
            "LOADING DOCUMENT HISTORY",
        )

    def edit_document(self):
        doc_id = self._selected_document_record()
        if doc_id is None:
            return
        self._run(
            lambda: self._get_accessible_document(doc_id),
            self._edit_document_record,
            "LOADING DOCUMENT",
        )

    def _edit_document_record(self, doc):
        if not doc:
            QMessageBox.information(self, "Document", "This document is no longer available.")
            return
        if int(self.user["clearance"]) < int(doc["clearance"]) and not is_admin_role(self.user["role"]):
            QMessageBox.warning(self, "Access denied", "You cannot edit a document above your clearance.")
            return
        self._document_dialog(doc)

    def delete_document(self):
        doc = self._selected_document_record()
        if not doc:
            return
        if QMessageBox.question(self, "Delete document", f"Move '{doc['title']}' to trash?") != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.db.delete_document(int(doc["id"]), int(self.user["id"])),
            lambda _result: self.refresh_documents(),
            "DELETING DOCUMENT",
        )

    def open_document_trash(self):
        if not is_admin_role(self.user["role"]):
            QMessageBox.warning(self, "Access denied", "Administrator privileges are required.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Document trash")
        dialog.resize(780, 500)
        layout = QVBoxLayout(dialog)
        table = self._table(["ID", "TITLE", "TYPE", "DIVISION", "CLEARANCE", "DELETED"])
        layout.addWidget(table, 1)
        buttons = QHBoxLayout()
        refresh = QPushButton("REFRESH")
        restore = QPushButton("RESTORE SELECTED")
        close = QPushButton("CLOSE")
        buttons.addWidget(refresh)
        buttons.addWidget(restore)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        state = {"rows": []}

        def load():
            self._run(
                lambda: (self.db.purge_expired_deleted_documents(), self.db.list_deleted_documents())[1],
                lambda rows: (state.update(rows=rows), self._set_table(
                    table, rows, ["id", "title", "doc_type", "division", "clearance", "deleted_at"]
                )),
                "LOADING TRASH",
            )

        def restore_selected():
            row = table.currentRow()
            if row < 0:
                QMessageBox.information(dialog, "Trash", "Select a document to restore.")
                return
            doc_id = int(table.item(row, 0).text())
            self._run(
                lambda: self.db.restore_document(doc_id, int(self.user["id"])),
                lambda restored: (load(), self.refresh_documents()) if restored else QMessageBox.information(
                    dialog, "Trash", "That document is no longer in the trash."
                ),
                "RESTORING DOCUMENT",
            )

        refresh.clicked.connect(load)
        restore.clicked.connect(restore_selected)
        close.clicked.connect(dialog.accept)
        load()
        dialog.exec()

    def manage_templates(self):
        if int(self.user["clearance"]) < 4:
            QMessageBox.warning(self, "Access denied", "Template management requires clearance level 4 or higher.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Document templates")
        dialog.resize(600, 460)
        layout = QVBoxLayout(dialog)
        templates = QListWidget()
        layout.addWidget(templates, 1)
        controls = QHBoxLayout()
        create = QPushButton("NEW TEMPLATE")
        edit = QPushButton("EDIT SELECTED")
        delete = QPushButton("DELETE SELECTED")
        controls.addWidget(create)
        controls.addWidget(edit)
        controls.addWidget(delete)
        layout.addLayout(controls)
        state = {"rows": []}

        def load():
            self._run(
                self.db.list_templates,
                lambda rows: self._populate_template_list(templates, state, rows),
                "LOADING TEMPLATES",
            )

        create.clicked.connect(lambda: self._edit_template_dialog(None, load))

        def edit_selected():
            row = templates.currentRow()
            if row >= 0:
                self._edit_template_dialog(state["rows"][row], load)

        def delete_selected():
            row = templates.currentRow()
            if row < 0:
                QMessageBox.information(dialog, "Templates", "Select a template first.")
                return
            template = state["rows"][row]
            if QMessageBox.question(dialog, "Delete template", f"Delete template '{template['name']}'?") != QMessageBox.StandardButton.Yes:
                return
            self._run(
                lambda: self.db.delete_template(template["name"], int(self.user["id"])),
                lambda _result: load(),
                "DELETING TEMPLATE",
            )

        edit.clicked.connect(edit_selected)
        delete.clicked.connect(delete_selected)
        load()
        dialog.exec()

    @staticmethod
    def _populate_template_list(widget, state, rows):
        state["rows"] = [_plain(row) for row in rows]
        widget.clear()
        for template in rows:
            widget.addItem(f"{template['name']} // {template['doc_type']}")

    def _edit_template_dialog(self, existing, on_saved):
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit document template" if existing else "Create document template")
        dialog.resize(940, 780)
        root = QVBoxLayout(dialog)
        form = QFormLayout()
        name = QLineEdit(str(existing["name"]) if existing else "")
        kind = QComboBox()
        kind.addItems([*DOC_TYPES, "CUSTOM"])
        if existing:
            kind.setCurrentText(str(existing["doc_type"]))
        form.addRow("Template name", name)
        form.addRow("Category", kind)
        root.addLayout(form)

        fields = [
            _plain(field) for field in (existing.get("fields", []) if existing else [])
            if str(field.get("key", "")).casefold() != "body"
        ]
        field_list = QListWidget()
        pattern = QPlainTextEdit(
            str(existing.get("body_pattern", "")) if existing else
            DEFAULT_TEMPLATE_BODY_PATTERN
        )
        pattern.setPlaceholderText(
            "Write the document body; use FIELD to insert a built-in or template field."
        )
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setPlaceholderText("Sample body preview")

        def display_fields():
            field_list.clear()
            for field in fields:
                required = " // REQUIRED" if field.get("required") else ""
                field_list.addItem(
                    f"{field.get('label', field['key'])}  "
                    f"{{{field['key']}}}  [{field.get('type', 'text')}]{required}"
                )
            preview.setPlainText(self._template_preview(fields, pattern.toPlainText()))

        fields_panel = QWidget()
        fields_layout = QVBoxLayout(fields_panel)
        fields_layout.setContentsMargins(0, 0, 0, 0)
        fields_layout.addWidget(QLabel("TEMPLATE FIELDS"))
        fields_layout.addWidget(field_list, 1)
        field_buttons = QHBoxLayout()
        add_field = QPushButton("ADD FIELD")
        edit_field = QPushButton("EDIT FIELD")
        remove_field = QPushButton("REMOVE FIELD")
        for button in (add_field, edit_field, remove_field):
            field_buttons.addWidget(button)
        fields_layout.addLayout(field_buttons)

        body_panel = QWidget()
        body_layout = QVBoxLayout(body_panel)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_title = QHBoxLayout()
        body_title.addWidget(QLabel("DOCUMENT BODY"))
        insert_field = QPushButton("FIELD")
        body_title.addStretch(1)
        body_title.addWidget(insert_field)
        body_layout.addLayout(body_title)
        body_layout.addWidget(pattern, 1)
        body_layout.addWidget(QLabel("SAMPLE PREVIEW"))
        body_layout.addWidget(preview, 1)

        panes = QSplitter(Qt.Orientation.Horizontal)
        panes.addWidget(fields_panel)
        panes.addWidget(body_panel)
        panes.setStretchFactor(0, 1)
        panes.setStretchFactor(1, 2)
        root.addWidget(panes, 1)

        def add_or_edit_field(index=None):
            original = fields[index] if index is not None else None
            field = self._template_field_dialog(original)
            if field is None:
                return
            duplicate = any(
                row["key"].casefold() == field["key"].casefold()
                for position, row in enumerate(fields) if position != index
            )
            if duplicate:
                QMessageBox.warning(
                    dialog, "Duplicate field",
                    f"A field named '{field['key']}' already exists.",
                )
                return
            if index is None:
                fields.append(field)
            else:
                fields[index] = field
            display_fields()

        add_field.clicked.connect(lambda: add_or_edit_field())
        edit_field.clicked.connect(
            lambda: add_or_edit_field(field_list.currentRow())
            if field_list.currentRow() >= 0 else None
        )

        def remove_selected_field():
            index = field_list.currentRow()
            if index >= 0:
                fields.pop(index)
                display_fields()

        remove_field.clicked.connect(remove_selected_field)
        pattern.textChanged.connect(
            lambda: preview.setPlainText(
                self._template_preview(fields, pattern.toPlainText())
            )
        )

        def insert_field_placeholder():
            options = [("title", "Document title")]
            options.extend(
                (field["key"], field.get("label", field["key"])) for field in fields
            )
            options.extend([
                ("template_name", "Template name"),
                ("created_by", "Created by"),
                ("timestamp", "Current timestamp"),
                ("clearance", "Clearance number"),
                ("clearance_name", "Clearance name"),
            ])
            labels = [f"{label}  {{{key}}}" for key, label in options]
            selected, ok = QInputDialog.getItem(
                dialog, "Insert field", "Choose a field to insert", labels, 0, False
            )
            if not ok:
                return
            key = options[labels.index(selected)][0]
            pattern.insertPlainText("{" + key + "}")

        insert_field.clicked.connect(insert_field_placeholder)
        display_fields()
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.rejected.connect(dialog.reject)
        root.addWidget(buttons)
        def validate_and_accept():
            template_name = name.text().strip()
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", template_name):
                QMessageBox.warning(
                    dialog, "Invalid template name",
                    "Use a name beginning with a letter and containing only letters, numbers, or underscores.",
                )
                return
            if not fields:
                QMessageBox.warning(
                    dialog, "Template fields", "Add at least one template field."
                )
                return
            if not pattern.toPlainText().strip():
                QMessageBox.warning(
                    dialog, "Document body", "The document body cannot be empty."
                )
                return
            unknown_fields = self._unknown_template_fields(
                fields, pattern.toPlainText()
            )
            if unknown_fields:
                QMessageBox.warning(
                    dialog, "Unknown fields",
                    "These fields are not available in this template: "
                    f"{', '.join(unknown_fields)}. Use FIELD to insert an existing field.",
                )
                return
            if sum(field.get("type") == "document_number" for field in fields) > 1:
                QMessageBox.warning(
                    dialog, "Document number",
                    "A template can contain only one document-number field.",
                )
                return
            dialog.accept()

        buttons.accepted.connect(validate_and_accept)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = (name.text(), kind.currentText(), fields, pattern.toPlainText())
        self._run(
            lambda: self.db.save_template(
                values[0], values[1], values[2], values[3],
                int(self.user["id"]),
            ),
            lambda _result: on_saved(),
            "SAVING TEMPLATE",
        )

    def _template_field_dialog(self, existing=None):
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit template field" if existing else "Add template field")
        dialog.resize(520, 500)
        form = QFormLayout(dialog)
        key = QLineEdit(str(existing.get("key", "")) if existing else "")
        label = QLineEdit(str(existing.get("label", "")) if existing else "")
        field_type = QComboBox()
        field_type.addItems([
            "text", "multiline", "number", "choice", "document_number",
        ])
        field_type.setCurrentText(
            str(existing.get("type", "text")) if existing else "text"
        )
        options = QPlainTextEdit(
            "\n".join(str(option) for option in existing.get("options", []))
            if existing else ""
        )
        options.setPlaceholderText("One choice per line")
        default = QLineEdit(str(existing.get("default", "")) if existing else "")
        required = QCheckBox("Required")
        required.setChecked(bool(existing.get("required")) if existing else False)
        indent = QComboBox()
        indent.addItems(["0", "2", "4", "8"])
        indent.setCurrentText(str(existing.get("indent", 0)) if existing else "0")
        form.addRow("Field key", key)
        form.addRow("Display label", label)
        form.addRow("Field type", field_type)
        form.addRow("Choice options", options)
        form.addRow("Sample / default value", default)
        form.addRow("Text indentation", indent)
        form.addRow(required)
        options.setVisible(field_type.currentText() == "choice")
        field_type.currentTextChanged.connect(
            lambda value: options.setVisible(value == "choice")
        )
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        form.addRow(buttons)
        buttons.rejected.connect(dialog.reject)
        field_result = {"value": None}

        def save_field():
            key_text = key.text().strip()
            label_text = label.text().strip()
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", key_text) or key_text.casefold() == "body":
                QMessageBox.warning(
                    dialog, "Invalid field key",
                    "Use letters, numbers, and underscores; the key must start with a letter. 'body' is reserved.",
                )
                return
            if not label_text:
                QMessageBox.warning(dialog, "Missing label", "A display label is required.")
                return
            field = {
                **(_plain(existing) if existing else {}),
                "key": key_text,
                "label": label_text,
                "type": field_type.currentText(),
                "required": required.isChecked(),
            }
            default_value = default.text().strip()
            if default_value:
                field["default"] = default_value
            else:
                field.pop("default", None)
            if field_type.currentText() == "choice":
                choices = list(dict.fromkeys(
                    line.strip() for line in options.toPlainText().splitlines()
                    if line.strip()
                ))
                if not choices:
                    QMessageBox.warning(
                        dialog, "Missing choices", "Add at least one choice option."
                    )
                    return
                field["options"] = choices
                if default_value and default_value not in choices:
                    QMessageBox.warning(
                        dialog, "Invalid default",
                        "The default choice must match one of the listed options.",
                    )
                    return
            else:
                field.pop("options", None)
            if field_type.currentText() in ("text", "multiline"):
                field["indent"] = int(indent.currentText())
            else:
                field.pop("indent", None)
            field_result["value"] = field
            dialog.accept()

        buttons.accepted.connect(save_field)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return field_result["value"]

    @staticmethod
    def _template_preview(fields, pattern):
        samples = {
            "title": "Sample Document Title",
            "division": "GENERAL",
            "clearance": "2",
            "clearance_name": "RESTRICTED",
            "template_name": "SAMPLE_TEMPLATE",
            "created_by": "Sample Author",
            "timestamp": "04/11/2026 03:00 PM",
        }
        for field in fields:
            key = field["key"]
            field_type = field.get("type", "text")
            if field_type == "choice":
                options = field.get("options", [])
                samples[key] = field.get("default") or (
                    options[0] if options else f"[{key}_SAMPLE]"
                )
            elif field_type == "number":
                samples[key] = field.get("default") or "42"
            elif field_type == "document_number":
                samples[key] = field.get("default") or "42"
            elif field_type == "multiline":
                samples[key] = (
                    field.get("default")
                    or f"Sample {field.get('label', key)}\nSecond sample line."
                )
            else:
                samples[key] = field.get("default") or f"Sample {field.get('label', key)}"
            indent = int(field.get("indent", 0) or 0)
            if indent and str(samples[key]):
                samples[key] = textwrap.indent(
                    str(samples[key]), " " * indent,
                    lambda line: bool(line.strip()),
                )

        def replace_placeholder(match):
            key = match.group(1)
            return str(samples.get(key, f"[{key}_MISSING]"))

        return re.sub(r"\{([A-Za-z][A-Za-z0-9_]*)\}", replace_placeholder, pattern)

    @staticmethod
    def _unknown_template_fields(fields, pattern):
        available = TEMPLATE_CONTEXT_FIELDS | {
            str(field.get("key", "")) for field in fields
        }
        referenced = set(re.findall(r"\{([A-Za-z][A-Za-z0-9_]*)\}", pattern))
        return sorted(referenced - available)

    def create_from_template(self):
        self._run(self.db.list_templates, self._choose_document_template, "LOADING TEMPLATES")

    def _choose_document_template(self, templates):
        if not templates:
            QMessageBox.information(self, "Templates", "No document templates are available.")
            return
        labels = [f"{row['name']} // {row['doc_type']}" for row in templates]
        selected, ok = QInputDialog.getItem(self, "New from template", "Template", labels, 0, False)
        if not ok:
            return
        template = _plain(templates[labels.index(selected)])
        self._template_document_dialog(template)

    def _template_document_dialog(self, template):
        doc_type = template["doc_type"] if template["doc_type"] in DOC_TYPES else "GENERAL"
        dialog = QDialog(self)
        dialog.setWindowTitle(f"New document // {template['name']}")
        dialog.resize(760, 720)
        form = QFormLayout(dialog)
        title = QLineEdit()
        division = QComboBox()
        if doc_type == "PERSONNEL":
            allowed_divisions = (
                list(DIVISIONS) if is_admin_role(self.user["role"])
                else ([self.user["division"]] if self.user.get("division") in DIVISIONS else [])
            )
            if not allowed_divisions:
                QMessageBox.warning(
                    self, "Personnel document",
                    "Assign this account to a division before creating personnel records.",
                )
                return
        else:
            allowed_divisions = ["GENERAL", *DIVISIONS] if is_admin_role(self.user["role"]) else [
                "GENERAL", *([self.user["division"]] if self.user.get("division") in DIVISIONS else [])
            ]
        division.addItems(allowed_divisions)
        default_division = self.user.get("division")
        if default_division in allowed_divisions:
            division.setCurrentText(default_division)
        clearance = QSpinBox()
        clearance.setRange(1, int(self.user["clearance"]))
        clearance.setValue(min(3, int(self.user["clearance"])))
        form.addRow("Document title", title)
        form.addRow("Division", division)
        form.addRow("Clearance", clearance)
        timestamp = QLineEdit(datetime.now().astimezone().isoformat(timespec="seconds"))
        timestamp.setPlaceholderText("ISO-8601 timestamp")
        form.addRow("Timestamp", timestamp)
        fields = {}
        for field in template["fields"]:
            key = str(field.get("key", "")).strip()
            if not key or key in {"title", "division", "clearance", "body", "created_by", "timestamp"}:
                continue
            field_type = field.get("type", "text")
            if field_type == "document_number":
                widget = QSpinBox()
                required = bool(field.get("required"))
                widget.setRange(1 if required else 0, 2147483647)
                try:
                    default = int(field.get("default", 1 if required else 0))
                except (TypeError, ValueError):
                    default = 1 if required else 0
                widget.setValue(max(1, default) if required else max(0, default))
            elif field_type == "choice":
                widget = QComboBox()
                widget.addItems([str(item) for item in field.get("options", [])])
                if field.get("default"):
                    widget.setCurrentText(str(field["default"]))
            elif field_type == "multiline":
                widget = QPlainTextEdit()
                widget.setPlainText(str(field.get("default", "")))
            elif field_type == "number":
                widget = QSpinBox()
                widget.setRange(0, 1000000000)
                try:
                    widget.setValue(int(field.get("default", 0)))
                except (TypeError, ValueError):
                    widget.setValue(0)
            else:
                widget = QLineEdit(str(field.get("default", "")))
            fields[key] = (field, widget)
            form.addRow(str(field.get("label") or key), widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = {
            "title": title.text().strip(),
            "division": division.currentText(),
            "clearance": clearance.value(),
            "clearance_name": CLEARANCES[clearance.value()],
            "created_by": self.user["display_name"],
            "timestamp": timestamp.text().strip(),
            "template_name": template["name"],
        }
        for key, (field, widget) in fields.items():
            value = widget.value() if isinstance(widget, QSpinBox) else (
                widget.currentText() if isinstance(widget, QComboBox) else (
                    widget.toPlainText() if isinstance(widget, QPlainTextEdit) else widget.text()
                )
            )
            if field.get("required") and not str(value).strip():
                QMessageBox.warning(self, "Required field", f"{field.get('label') or key} is required.")
                return
            values[key] = value
            indent = int(field.get("indent", 0) or 0)
            if indent and str(value):
                values[key] = textwrap.indent(
                    str(value), " " * indent,
                    lambda line: bool(line.strip()),
                )
        try:
            body = str(template["body_pattern"]).format_map(values)
        except (KeyError, ValueError) as exc:
            QMessageBox.warning(self, "Template body error", str(exc))
            return
        number_field = next(
            (field for field in template["fields"] if field.get("type") == "document_number"),
            None,
        )
        document_number = values.get(number_field["key"]) if number_field else None

        def create_templated_document():
            actor_id = int(self.user["id"])
            with self.db.connect() as con:
                document_id = self.db.create_document(
                    values["title"], doc_type, values["division"],
                    values["clearance"], body, actor_id,
                    template_name=template["name"],
                    template_number=document_number or None,
                    created_at=values["timestamp"],
                    connection=con,
                )
                if doc_type == "EXPERIMENT":
                    self.db.add_experiment(
                        document_id,
                        values.get("project_name", values.get("project", template["name"])),
                        values.get("report_number", values.get("report_no", "")),
                        values.get("subject", ""),
                        values.get("ability_classification", values.get("ability", "")),
                        str(values.get("experiment_status", values.get("status", "PLANNED"))).upper(),
                        actor_id, connection=con,
                    )
                elif doc_type == "MISSION":
                    self.db.add_mission(
                        document_id,
                        values.get("mission_code", template["name"]),
                        str(values.get("mission_status", values.get("status", "PLANNED"))).upper(),
                        int(values.get("allocation", 0) or 0),
                        actor_id, connection=con,
                    )
                elif doc_type == "REPORT":
                    self.db.add_report(
                        document_id,
                        values.get("report_number", values.get("report_no", "")),
                        values.get("operator_name", values.get("operator", self.user["display_name"])),
                        values.get("subject", ""),
                        str(values.get("report_status", values.get("status", "DRAFT"))).upper(),
                        actor_id, connection=con,
                    )
            return document_id

        self._run(
            create_templated_document,
            lambda _result: self.refresh_documents(),
            "CREATING DOCUMENT FROM TEMPLATE",
        )

    def refresh_users(self):
        self._run(
            self.db.list_users,
            lambda rows: self._set_table(
                self.users_table, rows,
                ["id", "username", "display_name", "rank", "credit_grade", "division", "clearance", "role", "active"],
                "user",
            ),
            "LOADING USERS",
        )

    def refresh_resources(self):
        user_id = int(self.user["id"])
        self._run(
            lambda: (
                self.operations.economy_balances(user_id),
                self.operations.arsenal_items(),
                self.operations.user_loadout(user_id),
            ),
            self._show_resources,
            "LOADING RESOURCES",
        )

    def _show_resources(self, result):
        balance, items, loadout = result
        self.economy_status.setText(
            f"CREDIT GRADE: {balance['credit_grade']}    "
            f"RESOURCES: {balance['resources_balance']}    DATA: {balance['data_balance']}"
        )
        self._set_table(
            self.arsenal_table, items,
            ["id", "name", "tier", "required_grade", "resource_cost", "data_cost", "active"],
            "arsenal",
        )
        self._set_table(
            self.loadout_table, loadout, ["id", "name", "tier", "quantity"], "loadout"
        )

    def acquire_item(self):
        item_id = self._rows.get("arsenal")
        if item_id is None:
            QMessageBox.information(self, "Arsenal", "Select an active item first.")
            return
        self._run(
            lambda: self.operations.acquire_arsenal_item(int(self.user["id"]), int(item_id)),
            lambda _result: self.refresh_resources(),
            "ACQUIRING ITEM",
        )

    def release_item(self):
        item_id = self._rows.get("loadout")
        if item_id is None:
            QMessageBox.information(self, "Loadout", "Select a loadout item first.")
            return
        self._run(
            lambda: self.operations.release_arsenal_item(int(self.user["id"]), int(item_id)),
            lambda _result: self.refresh_resources(),
            "UPDATING LOADOUT",
        )

    def admin_adjust_economy(self):
        if not is_admin_role(self.user["role"]):
            return
        self._run(self.operations.economy_balances, self._choose_economy_adjustment, "LOADING OPERATORS")

    def _choose_economy_adjustment(self, users):
        if not users:
            QMessageBox.information(self, "Economy", "No active operators are available.")
            return
        labels = [f"{row['display_name']} ({row['username']})" for row in users]
        selected, ok = QInputDialog.getItem(self, "Adjust balance", "Operator", labels, 0, False)
        if not ok:
            return
        target = users[labels.index(selected)]
        currency, ok = QInputDialog.getItem(
            self, "Adjust balance", "Currency", ["RESOURCES", "DATA"], 0, False
        )
        if not ok:
            return
        amount, ok = QInputDialog.getInt(
            self, "Adjust balance", "Signed amount (negative to subtract)", 1, -1000000000, 1000000000
        )
        if not ok:
            return
        reason, ok = QInputDialog.getText(self, "Adjust balance", "Reason")
        if not ok:
            return
        self._run(
            lambda: self.operations.adjust_economy(
                int(target["id"]), currency, amount, reason, int(self.user["id"])
            ),
            lambda _balance: self.refresh_resources(),
            "UPDATING BALANCE",
        )

    def refresh_notifications(self):
        user_id = int(self.user["id"])
        self._run(
            lambda: (
                self.operations.notifications(user_id),
                self.operations.unread_notification_count(user_id),
            ),
            self._show_notifications,
            "LOADING NOTIFICATIONS",
        )

    def _show_notifications(self, result):
        rows, unread = result
        previous = self._rows.get("notification")
        self.notification_list.blockSignals(True)
        self.notification_list.clear()
        selected_row = -1
        for index, row in enumerate(rows):
            notification = _plain(row)
            item = QListWidgetItem(
                f"{'●' if not notification.get('read_at') else '○'}  "
                f"{notification.get('title', 'Notification')}\n"
                f"{notification.get('category', 'SYSTEM')}  // "
                f"{notification.get('created_at', '')}"
            )
            item.setData(Qt.ItemDataRole.UserRole, notification)
            self.notification_list.addItem(item)
            if int(notification["id"]) == int(previous or -1):
                selected_row = index
        if self.notification_list.count():
            self.notification_list.setCurrentRow(
                selected_row if selected_row >= 0 else 0
            )
        self.notification_list.blockSignals(False)
        self._show_notification_detail(self.notification_list.currentRow())
        self.nav.item(6).setText(f"NOTIFICATIONS ({unread})" if unread else "NOTIFICATIONS")
        self.overview_notifications_button.setText(
            f"OPEN NOTIFICATIONS // {unread} UNREAD" if unread
            else "OPEN NOTIFICATIONS"
        )
        self.overview_notifications.clear()
        if not rows:
            self.overview_notifications.addItem("No recent notifications.")
        for row in rows[:5]:
            notification = _plain(row)
            marker = "● " if not notification.get("read_at") else ""
            self.overview_notifications.addItem(
                f"{marker}{notification.get('title', 'Notification')}  // "
                f"{notification.get('body', '')}"
            )

    def _show_notification_detail(self, row):
        item = self.notification_list.item(row) if row >= 0 else None
        notification = item.data(Qt.ItemDataRole.UserRole) if item else None
        self._rows["notification"] = (
            int(notification["id"]) if notification else None
        )
        self.notification_title.setText(
            notification.get("title", "Select a notification")
            if notification else "Select a notification"
        )
        self.notification_category.setText(
            str(notification.get("category", "")) if notification else ""
        )
        self.notification_body.setText(
            str(notification.get("body", "")) if notification else ""
        )
        self.notification_created.setText(
            str(notification.get("created_at", "")) if notification else ""
        )

    def mark_notification_read(self):
        notification_id = self._rows.get("notification")
        if notification_id is None:
            QMessageBox.information(self, "Notifications", "Select a notification first.")
            return
        self._run(
            lambda: self.operations.mark_notifications_read(
                int(self.user["id"]), [int(notification_id)]
            ),
            lambda _result: self.refresh_notifications(),
            "UPDATING NOTIFICATIONS",
        )

    def mark_all_notifications_read(self):
        self._run(
            lambda: self.operations.mark_notifications_read(int(self.user["id"])),
            lambda _result: self.refresh_notifications(),
            "UPDATING NOTIFICATIONS",
        )

    def create_user(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Create operator account")
        form = QFormLayout(dialog)
        username = QLineEdit()
        display = QLineEdit()
        password = QLineEdit()
        password.setEchoMode(QLineEdit.EchoMode.Password)
        rank = QComboBox()
        rank.addItems(["AGENTE", "AGENTE ESPECIAL", "COMANDANTE", "ESPECIALISTA", "TENENTE", "CAPITÃO"])
        grade = QComboBox()
        grade.addItems(["RECRUTA", "AGENTE", "AGENTE ESPECIAL", "AGENTE CHEFE", "ESPECIALISTA", "SUPERINTENDENTE"])
        division = QComboBox()
        division.addItems(["", *DIVISIONS])
        clearance = QSpinBox()
        clearance.setRange(1, 5 if is_admin_role(self.user["role"]) else int(self.user["clearance"]))
        role = QComboBox()
        role.addItems(["AGENT", "ADMIN", "MOON"] if is_admin_role(self.user["role"]) else ["AGENT"])
        for label, widget in (
            ("Username", username), ("Display name", display), ("Password (10+ characters)", password),
            ("Rank", rank), ("Credit grade", grade), ("Division", division),
            ("Clearance", clearance), ("Role", role),
        ):
            form.addRow(label, widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = (
            username.text(), display.text(), password.text(), rank.currentText(),
            division.currentText() or None, clearance.value(), role.currentText(),
            int(self.user["id"]), grade.currentText(),
        )
        self._run(
            lambda: self.db.create_user(
                values[0], values[1], values[2], values[3], values[4],
                values[5], values[6], values[7], values[8],
            ),
            lambda _result: self.refresh_users(),
            "CREATING USER",
        )

    def deactivate_user(self):
        row = self.users_table.currentRow()
        if row < 0:
            return
        user_id = int(self.users_table.item(row, 0).text())
        username = self.users_table.item(row, 1).text()
        if QMessageBox.question(self, "Deactivate user", f"Deactivate {username}?") != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.db.deactivate_user(user_id, int(self.user["id"])),
            lambda _result: self.refresh_users(),
            "DEACTIVATING USER",
        )

    def edit_user(self):
        row = self.users_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Users", "Select an account to edit.")
            return
        user_id = int(self.users_table.item(row, 0).text())
        self._run(
            lambda: self.db.get_user(user_id),
            self._show_edit_user,
            "LOADING ACCOUNT",
        )

    def _show_edit_user(self, target):
        if not target:
            QMessageBox.information(self, "Users", "That account is no longer available.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Edit account // {target['username']}")
        form = QFormLayout(dialog)
        display = QLineEdit(str(target["display_name"]))
        rank = QComboBox()
        rank.addItems(USER_RANKS)
        rank.setCurrentText(str(target["rank"]))
        grade = QComboBox()
        grade.addItems(CREDIT_GRADES)
        grade.setCurrentText(str(target["credit_grade"]))
        division = QComboBox()
        division.addItems(["", *DIVISIONS])
        division.setCurrentText(str(target["division"] or ""))
        clearance = QSpinBox()
        clearance.setRange(1, 5 if is_admin_role(self.user["role"]) else int(self.user["clearance"]))
        clearance.setValue(int(target["clearance"]))
        role = QComboBox()
        role.addItems(["AGENT", "ADMIN", "MOON"] if is_admin_role(self.user["role"]) else ["AGENT"])
        role.setCurrentText(str(target["role"]))
        password = QLineEdit()
        password.setEchoMode(QLineEdit.EchoMode.Password)
        password.setPlaceholderText("Leave blank to keep current password")
        for label, widget in (
            ("Display name", display), ("Rank", rank), ("Credit grade", grade),
            ("Division", division), ("Clearance", clearance), ("Role", role),
            ("New password (optional)", password),
        ):
            form.addRow(label, widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = (
            display.text(), rank.currentText(), grade.currentText(),
            division.currentText() or None, clearance.value(),
            role.currentText(), password.text(),
        )
        self._run(
            lambda: self.db.update_user(
                int(target["id"]), values[0], values[1], values[2], values[3],
                values[4], int(self.user["id"]), password=values[6], role=values[5],
            ),
            lambda _result: self.refresh_users(),
            "UPDATING ACCOUNT",
        )

    def refresh_operations(self):
        self._run(
            lambda: (
                self.operations.active_operation(int(self.user["id"])),
                self.operations.list_operations(),
                self.operations.point_balances(int(self.user["id"])),
                self.operations.npc_point_balances()
                if is_admin_role(self.user["role"]) else [],
            ),
            self._show_operations,
            "LOADING OPERATIONS",
        )

    def _show_operations(self, result):
        active, history, balances, npc_balances = result
        self._operation_history = [_plain(row) for row in history]
        if active and active.get("present"):
            self.operation_status.setText(f"ACTIVE // {active.get('title') or 'OPERATION'}")
        elif active:
            self.operation_status.setText("AN OPERATION IS ACTIVE // YOU ARE NOT A PARTICIPANT")
        else:
            self.operation_status.setText("NO ACTIVE OPERATION")
        self.operations_overview.setText(
            "The Operations Map is a workspace tab. Player BP resets when an operation closes; "
            "NPC BP is an administrator-managed reserve."
        )
        player_text = "PLAYER BP (current operation): " + ", ".join(
            f"{row.get('display_name', row.get('username', row.get('user_id')))}: {row.get('balance', 0)} BP"
            for row in balances
        )
        if not balances:
            player_text += "No player balances."
        if npc_balances:
            player_text += "\nNPC BP (persistent GM reserve): " + ", ".join(
                f"{row['name']}: {row['balance']} BP" for row in npc_balances
            )
        self.point_status.setText(player_text)
        self.overview_status.setText(self.operation_status.text())
        self.overview_info.setText(self.point_status.text())
        if not self._overview_notifications_loaded:
            self._overview_notifications_loaded = True
            self.refresh_notifications()

    def open_operation_history(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Operation history")
        dialog.resize(760, 500)
        layout = QVBoxLayout(dialog)
        table = self._table(["ID", "OPERATION", "STATUS", "CREATED"])
        self._set_table(
            table, getattr(self, "_operation_history", []),
            ["id", "title", "status", "created_at"],
        )
        layout.addWidget(table, 1)
        refresh = QPushButton("REFRESH HISTORY")
        refresh.clicked.connect(lambda: self._run(
            self.operations.list_operations,
            lambda rows: self._set_operation_history(table, rows),
            "LOADING OPERATION HISTORY",
        ))
        layout.addWidget(refresh)
        close = QPushButton("CLOSE")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def _set_operation_history(self, table, rows):
        self._operation_history = [_plain(row) for row in rows]
        self._set_table(
            table, rows, ["id", "title", "status", "created_at"]
        )

    def start_operation(self):
        if not is_admin_role(self.user["role"]):
            QMessageBox.warning(self, "Access denied", "Only administrators can start operations.")
            return
        self._run(
            lambda: (
                [_plain(row) for row in self.operations.list_users() if row["active"]],
                [_plain(row) for row in self.operations.squads()],
                [_plain(row) for row in self.operations.available_mission_bank()],
                [_plain(row) for row in self.operations.npc_point_balances()],
            ),
            self._show_start_operation,
            "LOADING USERS",
        )

    def _show_start_operation(self, records):
        users, squads, missions, npcs = records
        dialog = QDialog(self)
        dialog.setWindowTitle("Start operation")
        dialog.resize(640, 760)
        form = QFormLayout(dialog)
        title = QLineEdit()
        form.addRow("Operation name", title)
        attendees = QListWidget()
        for user in users:
            item = QListWidgetItem(f"{user['display_name']} ({user['username']})")
            item.setData(Qt.ItemDataRole.UserRole, int(user["id"]))
            item.setCheckState(Qt.CheckState.Checked)
            attendees.addItem(item)
        form.addRow("Present users", attendees)
        squad_list = QListWidget()
        for squad in squads:
            item = QListWidgetItem(f"{squad['name']} // {squad['member_count']} MEMBERS")
            item.setData(Qt.ItemDataRole.UserRole, int(squad["id"]))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            squad_list.addItem(item)
        form.addRow("Include squads", squad_list)
        leader = QComboBox()
        leader.addItem("No named leader", ("none", None))
        for user in users:
            leader.addItem(f"PLAYER // {user['display_name']}", ("player", int(user["id"])))
        for npc in npcs:
            leader.addItem(f"NPC // {npc['name']}", ("npc", int(npc["id"])))
        form.addRow("Operation leader", leader)
        auto_mission = QComboBox()
        manual_mission = QComboBox()
        auto_mission.addItem("None", None)
        manual_mission.addItem("None", None)
        for mission in missions:
            text = f"#{mission['id']} // {mission['danger']} // {mission['title']}"
            auto_mission.addItem(text, int(mission["id"]))
            manual_mission.addItem(text, int(mission["id"]))
        form.addRow("Automatic mission", auto_mission)
        form.addRow("Manual mission", manual_mission)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        selected = [
            attendees.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(attendees.count())
            if attendees.item(index).checkState() == Qt.CheckState.Checked
        ]
        selected_squads = [
            squad_list.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(squad_list.count())
            if squad_list.item(index).checkState() == Qt.CheckState.Checked
        ]
        leader_kind, leader_value = leader.currentData()
        operation_title = title.text()
        automatic_mission = auto_mission.currentData()
        manual_mission = manual_mission.currentData()
        self._run(
            lambda: self.operations.start_operation(
                operation_title, selected, int(self.user["id"]),
                squad_ids=selected_squads,
                leader_id=leader_value if leader_kind == "player" else None,
                leader_npc_id=leader_value if leader_kind == "npc" else None,
                auto_mission_template_id=automatic_mission,
                manual_mission_template_id=manual_mission,
            ),
            lambda _result: self.refresh_operations(),
            "STARTING OPERATION",
        )

    def close_operation(self):
        if not is_admin_role(self.user["role"]):
            QMessageBox.warning(self, "Access denied", "Only administrators can close operations.")
            return
        if QMessageBox.question(self, "Close operation", "Close the active operation?") != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.operations.close_operation(int(self.user["id"])),
            lambda _result: self.refresh_operations(),
            "CLOSING OPERATION",
        )

    def request_operation_join(self):
        self._run(self.operations.list_operations, self._choose_join_operation, "LOADING OPERATIONS")

    def _choose_join_operation(self, operations):
        operations = [row for row in operations if str(row["status"]).upper() == "ACTIVE"]
        if not operations:
            QMessageBox.information(self, "Operations", "No active operations are available to join.")
            return
        labels = [f"{row['id']} // {row['title']} // {row['status']}" for row in operations]
        selected, ok = QInputDialog.getItem(self, "Request to join", "Operation", labels, 0, False)
        if not ok:
            return
        operation_id = int(selected.split(" // ", 1)[0])
        request_text, ok = QInputDialog.getText(
            self, "Request to join", "Briefly explain your request:"
        )
        if not ok:
            return
        self._run(
            lambda: self.operations.request_to_join_operation(
                operation_id, int(self.user["id"]), request_text
            ),
            lambda _result: QMessageBox.information(self, "Request submitted", "Your request was submitted."),
            "SENDING JOIN REQUEST",
        )

    def leave_operation(self):
        if QMessageBox.question(
            self, "Leave operation", "Leave the active operation?"
        ) != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.operations.leave_operation(int(self.user["id"])),
            lambda _result: self.refresh_operations(),
            "LEAVING OPERATION",
        )

    def review_operation_requests(self):
        if not is_admin_role(self.user["role"]):
            return

        def show_requests(rows):
            if not rows:
                QMessageBox.information(self, "Join requests", "There are no pending operation requests.")
                return
            labels = [
                f"#{row['id']} // {row['display_name']} // {row['title']} // {row['request_text']}"
                for row in rows
            ]
            selected, ok = QInputDialog.getItem(
                self, "Pending operation requests", "Request", labels, 0, False
            )
            if not ok:
                return
            request = rows[labels.index(selected)]
            approve = QMessageBox.question(
                self, "Review request", "Approve this request? Choose No to reject it."
            ) == QMessageBox.StandardButton.Yes
            self._run(
                lambda: self.operations.respond_operation_request(
                    int(request["id"]), int(self.user["id"]), approve
                ),
                lambda _result: self.refresh_operations(),
                "REVIEWING JOIN REQUEST",
            )

        self._run(
            lambda: self.operations.pending_operation_requests(int(self.user["id"])),
            show_requests,
            "LOADING JOIN REQUESTS",
        )

    def refresh_map(self):
        self._run(
            lambda: (
                self.operations.list_plots(
                    include_unrevealed=is_admin_role(self.user["role"]),
                    viewer_id=int(self.user["id"]),
                ),
                self.operations.npc_point_balances()
                if is_admin_role(self.user["role"]) else [],
            ),
            self._show_map_plots,
            "LOADING PLOTS",
        )

    def _populate_npc_selector(self, selector, rows):
        selected_id = selector.currentData()
        selector.blockSignals(True)
        selector.clear()
        selector.addItem("PLAYER BP", None)
        for npc in rows:
            selector.addItem(
                f"NPC // {npc['name']} // {npc['balance']} BP",
                int(npc["id"]),
            )
        index = selector.findData(selected_id)
        selector.setCurrentIndex(index if index >= 0 else 0)
        selector.blockSignals(False)

    def _selected_npc_id(self, selector):
        value = selector.currentData()
        return int(value) if value is not None else None

    def _show_map_plots(self, result):
        rows, npc_rows = result
        self._map_plots_by_id = {int(row["id"]): _plain(row) for row in rows}
        self.map_canvas.set_plots(rows)
        if is_admin_role(self.user["role"]):
            self._populate_npc_selector(self.map_npc, npc_rows)
        self._set_table(
            self.plots_table, rows,
            ["id", "name", "owner", "custom_color", "mission_title"], "plot",
        )
        self._show_selected_map_plot()

    def select_map_plot(self, plot_id):
        if plot_id is None:
            self.plots_table.blockSignals(True)
            self.plots_table.clearSelection()
            self.plots_table.blockSignals(False)
            self._rows["plot"] = None
            self.map_canvas.set_selected_plot(None)
            self._show_selected_map_plot()
            return
        for row in range(self.plots_table.rowCount()):
            item = self.plots_table.item(row, 0)
            if item and int(item.data(Qt.ItemDataRole.UserRole)) == int(plot_id):
                self.plots_table.selectRow(row)
                self._rows["plot"] = int(plot_id)
                self.map_canvas.set_selected_plot(plot_id)
                self._show_selected_map_plot()
                return
        self._rows["plot"] = None
        self.map_canvas.set_selected_plot(None)
        self._show_selected_map_plot()

    def select_map_table_row(self):
        self._select_row(self.plots_table, "plot")
        plot_id = self._rows.get("plot")
        self.map_canvas.set_selected_plot(plot_id)
        self._show_selected_map_plot()

    def _show_selected_map_plot(self):
        plot = getattr(self, "_map_plots_by_id", {}).get(self._rows.get("plot"))
        if not plot:
            self.map_details.clear()
            return
        if is_admin_role(self.user["role"]):
            self.map_owner.setCurrentText(str(plot.get("owner", "NEUTRAL")))
        lines = [
            f"{plot.get('name', 'Plot')}  //  #{plot['id']}",
            f"VISIBLE OWNER: {plot.get('owner', 'NEUTRAL')}",
        ]
        if is_admin_role(self.user["role"]):
            lines.append(f"ACTUAL OWNER: {plot.get('actual_owner', plot.get('owner', 'NEUTRAL'))}")
        mission = plot.get("mission")
        if mission:
            lines.extend(["", f"MISSION: {mission.get('title', 'Intel pending')}"])
            if mission.get("revealed"):
                lines.extend([
                    f"DANGER: {mission.get('danger', 'Unknown')}",
                    f"RELOCATION RISK: {mission.get('relocation_risk', 'Unknown')}",
                    str(mission.get("description", "")),
                ])
            else:
                lines.append("Mission intel is hidden. Recon the plot or faction to reveal details.")
        else:
            lines.extend(["", "NO ACTIVE MISSION"])
        details = "\n".join(lines)
        self.map_details.setPlainText(details)
        self._fit_info_panel(self.map_splitter, self.map_details, details)

    @staticmethod
    def _fit_info_panel(splitter, info, text):
        available = splitter.width()
        if available <= 0:
            return
        widest_line = max(
            (info.fontMetrics().horizontalAdvance(line) for line in text.splitlines()),
            default=0,
        )
        preferred = max(280, widest_line + 44)
        panel_width = min(preferred, max(280, int(available * 0.52)))
        splitter.setSizes([max(240, available - panel_width), panel_width])

    def open_map_window(self, admin_map=False):
        admin = is_admin_role(self.user["role"])
        if admin_map and not admin:
            QMessageBox.warning(self, "Access denied", "Administrator privileges are required.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("ADMINISTRATOR MAP" if admin_map else "OPERATIONS MAP")
        dialog.resize(1280, 800)
        layout = QVBoxLayout(dialog)
        heading = QLabel(
            "ADMIN MAP // ALL TERRITORY INTEL" if admin_map
            else "OPERATIONS MAP // SHARED TERRITORY"
        )
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        controls = QHBoxLayout()
        refresh = QPushButton("REFRESH")
        center = QPushButton("CENTER MAP")
        center.clicked.connect(lambda: canvas.center_map())
        controls.addWidget(refresh)
        controls.addWidget(center)
        action = QComboBox()
        action.addItems([
            "QUEUE MANUAL RECON (1 BP)", "RECON GOVERNMENT", "RECON ENEMY ORG",
            "COMPLETE MISSION", "CONQUER", "DEFEND", "EXTRACT",
        ])
        controls.addWidget(action, 1)
        if admin:
            controls.addWidget(QLabel("ACTION POINTS"))
            action_npc = QComboBox()
            action_npc.addItem("PLAYER BP", None)
            controls.addWidget(action_npc)
        perform = QPushButton("PERFORM ACTION")
        controls.addWidget(perform)
        if admin_map:
            for text, callback in (
                ("DRAW PLOT", lambda: canvas.start_drawing()),
                ("EDIT BOUNDARY", lambda: self._edit_dialog_map_boundary(canvas, selected, dialog)),
                ("SAVE BOUNDARY", lambda: self._save_dialog_map_boundary(canvas, selected, dialog)),
                ("CANCEL EDIT", lambda: canvas.cancel_drawing()),
            ):
                button = QPushButton(text)
                button.clicked.connect(callback)
                controls.addWidget(button)
            owner = QComboBox()
            owner.addItems(list(OWNERS))
            controls.addWidget(owner)
            set_owner = QPushButton("SET OWNER")
            controls.addWidget(set_owner)
        layout.addLayout(controls)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.installEventFilter(self)
        details_splitter = splitter
        canvas = TerritoryMapCanvas(admin=admin_map)
        details = QPlainTextEdit()
        details.setReadOnly(True)
        details.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        details.setPlaceholderText("Select a plot on the map.")
        splitter.addWidget(canvas)
        splitter.addWidget(details)
        self._map_detail_splitters[splitter] = details
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)
        selected = {"id": None, "rows": {}, "npc_id": None}

        def loaded(result):
            rows, npc_rows = result
            selected["rows"] = {int(row["id"]): _plain(row) for row in rows}
            canvas.set_plots(rows)
            if admin:
                self._populate_npc_selector(action_npc, npc_rows)

        def load():
            self._run(
                lambda: (
                    self.operations.list_plots(
                        include_unrevealed=admin_map,
                        viewer_id=int(self.user["id"]),
                    ),
                    self.operations.npc_point_balances() if admin else [],
                ),
                loaded,
                "LOADING ADMIN MAP" if admin_map else "LOADING OPERATIONS MAP",
            )

        def selection_changed(plot_id):
            selected["id"] = plot_id
            plot = selected["rows"].get(plot_id) if plot_id is not None else None
            if not plot:
                details.clear()
                self._fit_info_panel(details_splitter, details, "")
                return
            text = (
                f"{plot.get('name', 'Plot')} // #{plot['id']}\n"
                f"OWNER: {plot.get('actual_owner', plot.get('owner', 'NEUTRAL'))}\n"
                f"MISSION: {(plot.get('mission') or {}).get('title', 'No active mission')}"
            )
            details.setPlainText(text)
            self._fit_info_panel(details_splitter, details, text)
            if admin_map:
                owner.setCurrentText(str(plot.get("actual_owner", plot.get("owner", "NEUTRAL"))))

        def map_action():
            plot_id = selected["id"]
            user_id = int(self.user["id"])
            selected_action = action.currentText()
            npc_id = self._selected_npc_id(action_npc) if admin else None
            if selected_action == "RECON GOVERNMENT":
                operation = lambda: self.operations.faction_recon(
                    "GOVERNMENT", user_id, npc_id=npc_id
                )
            elif selected_action == "RECON ENEMY ORG":
                operation = lambda: self.operations.faction_recon(
                    "ENEMY", user_id, npc_id=npc_id
                )
            elif plot_id is None:
                QMessageBox.information(dialog, "Select a plot", "Select a territory plot first.")
                return
            elif selected_action.startswith("QUEUE MANUAL RECON"):
                operation = lambda: self.operations.recon(
                    plot_id, user_id, manual=True, npc_id=npc_id
                )
            elif selected_action == "COMPLETE MISSION":
                if not admin:
                    QMessageBox.warning(dialog, "Access denied", "Only administrators can complete missions.")
                    return
                operation = lambda: self.operations.complete_mission(
                    plot_id, user_id, npc_id=npc_id
                )
            elif selected_action == "CONQUER":
                operation = lambda: self.operations.perform_territory_action(
                    plot_id, user_id, "CONQUER", npc_id=npc_id,
                )
            elif selected_action == "DEFEND":
                success = QMessageBox.question(dialog, "Defense", "Did the defense succeed?") == QMessageBox.StandardButton.Yes
                operation = lambda: self.operations.perform_territory_action(
                    plot_id, user_id, "DEFEND", success=success, npc_id=npc_id,
                )
            else:
                operation = lambda: self.operations.extract_plot(
                    plot_id, user_id, npc_id=npc_id
                )
            self._run(operation, lambda _result: load(), "PERFORMING MAP ACTION")

        canvas.plotSelected.connect(selection_changed)
        refresh.clicked.connect(load)
        perform.clicked.connect(map_action)
        if admin_map:
            def update_owner():
                plot_id = selected["id"]
                if plot_id is None:
                    QMessageBox.information(dialog, "Select a plot", "Select a plot before changing its owner.")
                    return
                plot_owner = owner.currentText()
                self._run(
                    lambda: self.operations.set_owner(plot_id, plot_owner, int(self.user["id"])),
                    lambda _result: load(),
                    "UPDATING MAP OWNER",
                )
            set_owner.clicked.connect(update_owner)
        self._map_dialogs = getattr(self, "_map_dialogs", [])
        self._map_dialogs.append(dialog)
        dialog.finished.connect(lambda _result, item=dialog: self._forget_map_dialog(item))
        load()
        dialog.show()

    def _forget_map_dialog(self, dialog):
        if dialog in getattr(self, "_map_dialogs", []):
            self._map_dialogs.remove(dialog)
        dialog.deleteLater()

    def _edit_dialog_map_boundary(self, canvas, selected, parent):
        plot = selected["rows"].get(selected["id"])
        if plot is None:
            QMessageBox.information(parent, "Select a plot", "Select a plot to edit its boundary.")
            return
        canvas.edit_boundary(plot)

    def _save_dialog_map_boundary(self, canvas, selected, parent):
        points = list(canvas.draw_points)
        if len(points) < 3:
            QMessageBox.information(parent, "Plot boundary", "Add at least three boundary points.")
            return
        actor_id = int(self.user["id"])
        plot = selected["rows"].get(selected["id"]) if canvas.editing_boundary else None
        operation = (
            lambda: self.operations.update_plot_boundary(int(plot["id"]), points, actor_id)
            if plot else self.operations.create_plot(self.operations.next_plot_name(), points, actor_id)
        )
        self._run(
            operation,
            lambda _result: (canvas.cancel_drawing(), load()),
            "SAVING MAP BOUNDARY",
        )

    def _selected_map_plot(self):
        plot_id = self._rows.get("plot")
        return getattr(self, "_map_plots_by_id", {}).get(plot_id)

    def begin_map_drawing(self):
        self.map_canvas.start_drawing()
        self.app_status_bar.showMessage(
            "Click the map to add polygon vertices, then save the plot."
        )

    def edit_map_boundary(self):
        plot = self._selected_map_plot()
        if not plot:
            QMessageBox.information(self, "Select a plot", "Select a plot to edit its boundary.")
            return
        self.map_canvas.edit_boundary(plot)

    def cancel_map_drawing(self):
        self.map_canvas.cancel_drawing()

    def save_map_boundary(self):
        points = list(self.map_canvas.draw_points)
        if len(points) < 3:
            QMessageBox.information(self, "Plot boundary", "Add at least three boundary points.")
            return
        plot = self._selected_map_plot() if self.map_canvas.editing_boundary else None
        actor_id = int(self.user["id"])
        if plot:
            operation = lambda: self.operations.update_plot_boundary(
                int(plot["id"]), points, actor_id,
            )
        else:
            operation = lambda: self.operations.create_plot(
                self.operations.next_plot_name(), points, actor_id,
            )

        def saved(_result):
            self.map_canvas.cancel_drawing()
            self.refresh_map()

        self._run(operation, saved, "SAVING MAP BOUNDARY")

    def set_map_owner(self):
        plot = self._selected_map_plot()
        if not plot:
            QMessageBox.information(self, "Select a plot", "Select a plot before changing its owner.")
            return
        plot_id = int(plot["id"])
        owner = self.map_owner.currentText()
        self._run(
            lambda: self.operations.set_owner(plot_id, owner, int(self.user["id"])),
            lambda _result: self.refresh_map(),
            "UPDATING PLOT OWNER",
        )

    def edit_map_plot(self):
        plot = self._selected_map_plot()
        if not plot:
            QMessageBox.information(self, "Select a plot", "Select a plot before editing its name or color.")
            return
        name, accepted = QInputDialog.getText(
            self, "Rename plot", "Plot name:", text=str(plot["name"]),
        )
        if not accepted:
            return
        color = ""
        if str(plot.get("owner", "")).upper() == "LSH":
            initial = QColor(str(plot.get("custom_color") or "#45db88"))
            chosen = QColorDialog.getColor(initial, self, "Plot color")
            if not chosen.isValid():
                return
            color = chosen.name()
        plot_id = int(plot["id"])
        self._run(
            lambda: self.operations.update_plot_details(
                plot_id, name, color, int(self.user["id"]),
            ),
            lambda _result: self.refresh_map(),
            "UPDATING PLOT",
        )

    def edit_map_neighbors(self):
        plot = self._selected_map_plot()
        if not plot:
            QMessageBox.information(self, "Select a plot", "Select a plot before editing its neighbors.")
            return
        plot_id = int(plot["id"])

        def show_neighbors(result):
            rows, existing = result
            dialog = QDialog(self)
            dialog.setWindowTitle(f"Manual neighbors // {plot['name']}")
            layout = QVBoxLayout(dialog)
            choices = QListWidget()
            for other in rows:
                other_id = int(other["id"])
                if other_id == plot_id:
                    continue
                entry = QListWidgetItem(f"{other['name']}  //  #{other_id}")
                entry.setData(Qt.ItemDataRole.UserRole, other_id)
                entry.setFlags(entry.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                entry.setCheckState(
                    Qt.CheckState.Checked if other_id in existing else Qt.CheckState.Unchecked
                )
                choices.addItem(entry)
            layout.addWidget(choices)
            buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
            )
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            changes = [
                (int(choices.item(index).data(Qt.ItemDataRole.UserRole)),
                 choices.item(index).checkState() == Qt.CheckState.Checked)
                for index in range(choices.count())
            ]
            self._run(
                lambda: [
                    self.operations.set_manual_adjacency(plot_id, other_id, int(self.user["id"]), linked)
                    for other_id, linked in changes
                ],
                lambda _result: self.app_status_bar.showMessage("NEIGHBORS SAVED", 3000),
                "SAVING MANUAL NEIGHBORS",
            )

        self._run(
            lambda: (
                self.operations.list_plots(include_unrevealed=True),
                self.operations.manual_adjacency(plot_id),
            ),
            show_neighbors,
            "LOADING MAP NEIGHBORS",
        )

    def perform_map_action(self):
        action = self.map_action.currentData()
        npc_id = (
            self._selected_npc_id(self.map_npc)
            if is_admin_role(self.user["role"]) else None
        )
        if action in ("recon_government", "recon_enemy"):
            faction = "GOVERNMENT" if action == "recon_government" else "ENEMY"
            operation = lambda: self.operations.faction_recon(
                faction, int(self.user["id"]), npc_id=npc_id
            )
            self._run(operation, lambda result: self._action_complete(result), f"RECONNING {faction}")
            return
        row = self.plots_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Select a plot", "Select a plot before performing this action.")
            return
        plot_id = int(self.plots_table.item(row, 0).text())
        if action == "manual_recon":
            operation = lambda: self.operations.recon(
                plot_id, int(self.user["id"]), manual=True, npc_id=npc_id
            )
        elif action == "complete_mission":
            if not is_admin_role(self.user["role"]):
                QMessageBox.warning(self, "Access denied", "Only administrators can complete missions.")
                return
            operation = lambda: self.operations.complete_mission(
                plot_id, int(self.user["id"]), npc_id=npc_id
            )
        elif action in ("conquer", "defend"):
            success = True
            if action == "defend":
                success = QMessageBox.question(
                    self, "Defense result", "Did the defense succeed?"
                ) == QMessageBox.StandardButton.Yes
            operation = lambda: self.operations.perform_territory_action(
                plot_id, int(self.user["id"]), action.upper(), success=success,
                npc_id=npc_id,
            )
        else:
            operation = lambda: self.operations.extract_plot(
                plot_id, int(self.user["id"]), npc_id=npc_id
            )
        self._run(
            operation,
            lambda result: self._action_complete(result),
            f"PERFORMING {action.replace('_', ' ').upper()}",
        )

    def _action_complete(self, result):
        if isinstance(result, dict):
            details = ", ".join(f"{key}: {value}" for key, value in result.items())
            self.app_status_bar.showMessage(details, 8000)
        self.refresh_map()

    def refresh_conversations(self):
        self._run(
            lambda: self.operations.conversations(int(self.user["id"])),
            self._show_conversations,
            "LOADING CONVERSATIONS",
        )

    def _show_conversations(self, rows):
        previous = self._selected_conversation
        self.conversation_list.blockSignals(True)
        self.conversation_list.clear()
        for row in rows:
            item = _plain(row)
            kind = item.get("conversation_type", "CHAT")
            name = item.get("name") or item.get("dm_name") or f"{kind} #{item['id']}"
            entry = QListWidgetItem(f"{kind} // {name}")
            entry.setData(Qt.ItemDataRole.UserRole, int(item["id"]))
            self.conversation_list.addItem(entry)
            if int(item["id"]) == previous:
                self.conversation_list.setCurrentItem(entry)
        self.conversation_list.blockSignals(False)
        self._filter_conversations(self.conversation_search.text())
        if self.conversation_list.currentRow() < 0 and self.conversation_list.count():
            self.conversation_list.setCurrentRow(0)

    def _filter_conversations(self, text):
        query = text.strip().casefold()
        for index in range(self.conversation_list.count()):
            item = self.conversation_list.item(index)
            item.setHidden(query not in item.text().casefold())

    def open_conversation(self, row):
        if row < 0:
            return
        item = self.conversation_list.item(row)
        conversation_id = int(item.data(Qt.ItemDataRole.UserRole))
        self._selected_conversation = conversation_id
        self._run(
            lambda: self.operations.messages(conversation_id, int(self.user["id"])),
            self._show_messages,
            "LOADING MESSAGES",
        )

    def _show_messages(self, rows):
        self._message_max_id = 0
        for row in rows:
            message = _plain(row)
            self._message_max_id = max(self._message_max_id, int(message["id"]))
        self._render_message_bubbles(rows)
        self.chat_title.setText(
            self.conversation_list.currentItem().text()
            if self.conversation_list.currentItem() else "Conversation"
        )
        self.chat_presence.setText(
            "Direct conversation" if self.conversation_list.currentItem()
            and self.conversation_list.currentItem().text().startswith("DM //")
            else "Group conversation"
        )

    def _render_message_bubbles(self, rows, append=False):
        if not append:
            while self.message_bubble_layout.count():
                item = self.message_bubble_layout.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()
        elif self.message_bubble_layout.count():
            self.message_bubble_layout.takeAt(
                self.message_bubble_layout.count() - 1
            )

        for row in rows:
            message = _plain(row)
            own_message = int(message["sender_id"]) == int(self.user["id"])
            bubble = QFrame()
            bubble.setObjectName("ownMessage" if own_message else "receivedMessage")
            bubble.setMaximumWidth(560)
            bubble_layout = QVBoxLayout(bubble)
            bubble_layout.setContentsMargins(12, 8, 12, 8)
            bubble_layout.setSpacing(3)
            sender = QLabel(
                "You" if own_message else str(message.get("display_name", "Contact"))
            )
            sender.setObjectName("messageSender")
            body = QLabel(str(message.get("message_text", "")))
            body.setObjectName("messageBody")
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            timestamp = QLabel(str(message.get("created_at", "")))
            timestamp.setObjectName("messageTimestamp")
            bubble_layout.addWidget(sender)
            bubble_layout.addWidget(body)
            bubble_layout.addWidget(timestamp, 0, Qt.AlignmentFlag.AlignRight)
            row_layout = QHBoxLayout()
            row_layout.setContentsMargins(0, 0, 0, 0)
            if own_message:
                row_layout.addStretch(1)
                row_layout.addWidget(bubble)
            else:
                row_layout.addWidget(bubble)
                row_layout.addStretch(1)
            self.message_bubble_layout.addLayout(row_layout)
        self.message_bubble_layout.addStretch(1)
        QTimer.singleShot(
            0,
            lambda: self.message_scroll.verticalScrollBar().setValue(
                self.message_scroll.verticalScrollBar().maximum()
            ),
        )

    def send_message(self):
        if self._selected_conversation is None or not self.message_input.text().strip():
            return
        text = self.message_input.text()
        conversation_id = self._selected_conversation
        self._run(
            lambda: self.operations.send_message(conversation_id, int(self.user["id"]), text),
            lambda _result: self._after_send(),
            "SENDING MESSAGE",
        )

    def _after_send(self):
        self.message_input.clear()
        self.open_conversation(self.conversation_list.currentRow())

    def _poll_messages(self):
        if self._selected_conversation is None or self.auth.busy:
            return
        conversation_id = self._selected_conversation
        after_id = self._message_max_id

        def append(rows):
            if not rows:
                return
            for row in rows:
                message = _plain(row)
                self._message_max_id = max(self._message_max_id, int(message["id"]))
            self._render_message_bubbles(rows, append=True)

        self.auth.run_background(
            lambda: self.operations.messages_after(conversation_id, int(self.user["id"]), after_id),
            append,
            lambda error: self.app_status_bar.showMessage(
                f"Message refresh failed: {error}", 5000
            ),
        )

    def create_dm(self):
        self._run(self.operations.list_users, self._choose_dm_user, "LOADING USERS")

    def _choose_dm_user(self, rows):
        contacts = [row for row in rows if int(row["id"]) != int(self.user["id"]) and row["active"]]
        labels = [f"{row['display_name']} ({row['username']})" for row in contacts]
        if not labels:
            QMessageBox.information(self, "Messages", "No other active users are available.")
            return
        selected, ok = QInputDialog.getItem(self, "New direct message", "Contact", labels, 0, False)
        if not ok:
            return
        index = labels.index(selected)
        self._run(
            lambda: self.operations.dm_conversation(int(self.user["id"]), int(contacts[index]["id"])),
            lambda _result: self.refresh_conversations(),
            "OPENING CONVERSATION",
        )

    def _select_user_ids(self, title, users, exclude=()):
        excluded = set(map(int, exclude))
        available = [row for row in users if int(row["id"]) not in excluded and row["active"]]
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        layout = QVBoxLayout(dialog)
        choices = QListWidget()
        for user in available:
            item = QListWidgetItem(f"{user['display_name']} ({user['username']})")
            item.setData(Qt.ItemDataRole.UserRole, int(user["id"]))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            choices.addItem(item)
        layout.addWidget(choices)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return [
            int(choices.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(choices.count())
            if choices.item(index).checkState() == Qt.CheckState.Checked
        ]

    def create_group_chat(self):
        self._run(
            self.db.list_users,
            lambda users: self._create_group_chat_with_users(users),
            "LOADING USERS",
        )

    def _create_group_chat_with_users(self, users):
        name, ok = QInputDialog.getText(self, "New group chat", "Group name:")
        if not ok:
            return
        members = self._select_user_ids(
            "Choose group members", users, exclude=(int(self.user["id"]),)
        )
        if members is None:
            return
        self._run(
            lambda: self.operations.create_group_chat(
                name, int(self.user["id"]), members
            ),
            lambda _result: self.refresh_conversations(),
            "CREATING GROUP CHAT",
        )

    def open_squads(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Squads")
        dialog.resize(640, 450)
        layout = QVBoxLayout(dialog)
        squads = QListWidget()
        layout.addWidget(squads, 1)
        controls = QHBoxLayout()
        refresh = QPushButton("REFRESH")
        create = QPushButton("CREATE SQUAD")
        request = QPushButton("REQUEST TO JOIN")
        review = QPushButton("REVIEW MY REQUESTS")
        controls.addWidget(refresh)
        controls.addWidget(create)
        controls.addWidget(request)
        controls.addWidget(review)
        layout.addLayout(controls)
        state = {"rows": []}

        def load():
            self._run(
                lambda: self.operations.squads(int(self.user["id"])),
                lambda rows: self._populate_squads(squads, state, rows),
                "LOADING SQUADS",
            )

        def create_squad():
            if not is_admin_role(self.user["role"]) and int(self.user["clearance"]) < 4:
                QMessageBox.warning(self, "Access denied", "Squad creation requires clearance level 4 or administrator role.")
                return
            self._run(self.db.list_users, lambda users: self._create_squad_with_users(users, load), "LOADING USERS")

        def request_join():
            row = squads.currentRow()
            if row < 0:
                QMessageBox.information(dialog, "Squads", "Select a squad first.")
                return
            squad = state["rows"][row]
            text, ok = QInputDialog.getText(dialog, "Request squad membership", "Request message:")
            if not ok:
                return
            self._run(
                lambda: self.operations.request_squad_join(
                    int(squad["id"]), int(self.user["id"]), text
                ),
                lambda _result: QMessageBox.information(dialog, "Squads", "Request submitted."),
                "SENDING SQUAD REQUEST",
            )

        def review_requests():
            self._run(
                lambda: self.operations.pending_squad_requests(int(self.user["id"])),
                lambda rows: self._review_squad_request_rows(rows, load),
                "LOADING SQUAD REQUESTS",
            )

        refresh.clicked.connect(load)
        create.clicked.connect(create_squad)
        request.clicked.connect(request_join)
        review.clicked.connect(review_requests)
        self._squad_dialogs = getattr(self, "_squad_dialogs", [])
        self._squad_dialogs.append(dialog)
        dialog.finished.connect(lambda _result, item=dialog: self._forget_squad_dialog(item))
        load()
        dialog.show()

    @staticmethod
    def _populate_squads(widget, state, rows):
        state["rows"] = [_plain(row) for row in rows]
        widget.clear()
        for row in rows:
            membership = "MEMBER" if int(row["is_member"]) else "OPEN"
            widget.addItem(f"{row['name']} // {row['member_count']} MEMBERS // {membership}")

    def _forget_squad_dialog(self, dialog):
        if dialog in getattr(self, "_squad_dialogs", []):
            self._squad_dialogs.remove(dialog)
        dialog.deleteLater()

    def _create_squad_with_users(self, users, on_saved):
        name, ok = QInputDialog.getText(self, "Create squad", "Squad name:")
        if not ok:
            return
        members = self._select_user_ids("Choose squad members", users)
        if members is None:
            return
        creator_id = int(self.user["id"])
        if not is_admin_role(self.user["role"]):
            members.append(creator_id)
        members = sorted(set(members))
        if not members:
            QMessageBox.information(self, "Squad", "Select at least one squad member.")
            return
        eligible_users = [
            row for row in users
            if int(row["id"]) in members
        ]
        labels = [f"{row['display_name']} ({row['username']})" for row in eligible_users]
        leader_label, ok = QInputDialog.getItem(
            self, "Squad leader", "Operations leader", labels, 0, False
        )
        if not ok:
            return
        leader_id = int(eligible_users[labels.index(leader_label)]["id"])
        self._run(
            lambda: self.operations.create_squad(name, creator_id, members, leader_id),
            lambda _result: (self.refresh_conversations(), on_saved()),
            "CREATING SQUAD",
        )

    def _review_squad_request_rows(self, rows, on_saved):
        if not rows:
            QMessageBox.information(self, "Squad requests", "There are no pending requests for your squads.")
            return
        labels = [
            f"#{row['id']} // {row['squad_name']} // {row['display_name']} // {row['request_text']}"
            for row in rows
        ]
        selected, ok = QInputDialog.getItem(self, "Squad requests", "Request", labels, 0, False)
        if not ok:
            return
        request = rows[labels.index(selected)]
        approve = QMessageBox.question(
            self, "Review squad request", "Approve this membership request? No rejects it."
        ) == QMessageBox.StandardButton.Yes
        self._run(
            lambda: self.operations.respond_squad_join(
                int(request["id"]), int(self.user["id"]), approve
            ),
            lambda _result: on_saved(),
            "REVIEWING SQUAD REQUEST",
        )

    def _selected_conversation_id(self):
        item = self.conversation_list.currentItem()
        return int(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def show_conversation_members(self):
        conversation_id = self._selected_conversation_id()
        if conversation_id is None:
            QMessageBox.information(self, "Messages", "Select a conversation first.")
            return
        self._run(
            lambda: self.operations.conversation_members(
                conversation_id, int(self.user["id"])
            ),
            lambda rows: QMessageBox.information(
                self, "Conversation members",
                "\n".join(f"{row['display_name']} ({row['username']})" for row in rows),
            ),
            "LOADING CONVERSATION MEMBERS",
        )

    def leave_conversation(self):
        item = self.conversation_list.currentItem()
        conversation_id = self._selected_conversation_id()
        if not item or conversation_id is None:
            QMessageBox.information(self, "Messages", "Select a group or squad first.")
            return
        if not item.text().startswith(("GROUP //", "SQUAD //")):
            QMessageBox.information(self, "Messages", "Only group chats and squads can be left.")
            return
        if QMessageBox.question(self, "Leave conversation", "Leave this group or squad?") != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.operations.leave_conversation(conversation_id, int(self.user["id"])),
            lambda _result: self.refresh_conversations(),
            "LEAVING CONVERSATION",
        )

    def delete_conversation(self):
        item = self.conversation_list.currentItem()
        conversation_id = self._selected_conversation_id()
        if not item or conversation_id is None:
            QMessageBox.information(self, "Messages", "Select a group or squad first.")
            return
        if not item.text().startswith(("GROUP //", "SQUAD //")):
            QMessageBox.information(self, "Messages", "Only groups and squads can be deleted.")
            return
        if QMessageBox.question(self, "Delete conversation", "Permanently delete this group or squad and its messages?") != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.operations.delete_conversation(conversation_id, int(self.user["id"])),
            lambda _result: self.refresh_conversations(),
            "DELETING CONVERSATION",
        )

    def closeEvent(self, event):
        self.poll_timer.stop()
        self.presence_timer.stop()
        QApplication.instance().removeEventFilter(self)
        super().closeEvent(event)


def install_styles(app: QApplication, theme_name="Classic Green", themes=None):
    app.setStyle("Fusion")
    theme = (themes or THEMES).get(theme_name, THEMES["Classic Green"])
    bg, panel = theme["bg"], theme["panel"]
    accent, text, muted, line, button = (
        theme["accent"], theme["text"], theme["muted"], theme["line"], theme["button"]
    )
    app.setStyleSheet(f"""
        QWidget {{ background: {bg}; color: {text}; font-family: 'Segoe UI'; font-size: 10pt; }}
        #sidebar {{ background: {panel}; border-right: 1px solid {line}; }}
        #title {{ color: {accent}; font-size: 24pt; font-weight: 700; }}
        #windowTitleBar {{ background: {panel}; border-bottom: 1px solid {line}; }}
        #windowTitle {{ color: {accent}; font-size: 9pt; font-weight: 600; }}
        QPushButton#minimizeButton, QPushButton#maximizeButton, QPushButton#closeButton {{
            border: 0; border-radius: 2px; padding: 0; background: transparent;
        }}
        QPushButton#minimizeButton:hover, QPushButton#maximizeButton:hover {{
            background: {button}; color: {accent};
        }}
        QPushButton#closeButton:hover {{ background: #b8323e; color: #ffffff; }}
        #pageTitle {{ background: {panel}; border-bottom: 1px solid {line}; font-size: 12pt; font-weight: 600; }}
        #sectionTitle {{ color: {accent}; font-size: 15pt; font-weight: 600; }}
        #eyebrow {{ color: {muted}; letter-spacing: 2px; }}
        #status {{ color: #d2a85d; }}
        #appStatus {{ color: {accent}; font-size: 9pt; padding: 0 8px; }}
        #muted {{ color: {muted}; }}
        QPlainTextEdit#consoleOutput, QLineEdit#consoleInput {{ background: #050806; color: {accent}; border: 1px solid {line}; font-family: Consolas, monospace; font-size: 11pt; }}
        QTabWidget::pane {{ border: 1px solid {line}; }}
        QTabBar::tab {{ background: {panel}; color: {muted}; padding: 9px 18px; border: 1px solid {line}; }}
        QTabBar::tab:selected {{ color: {accent}; background: {button}; border-bottom-color: {accent}; }}
        QListWidget#nav {{ border: 0; background: transparent; outline: 0; }}
        QListWidget#nav::item {{ padding: 11px 9px; border-radius: 4px; color: {muted}; }}
        QListWidget#nav::item:selected {{ background: {button}; color: {accent}; }}
        QScrollArea#messageTranscript {{ border: 1px solid {line}; background: {bg}; }}
        QFrame#ownMessage {{ background: {button}; border: 1px solid {accent}; border-radius: 10px; }}
        QFrame#receivedMessage {{ background: {panel}; border: 1px solid {line}; border-radius: 10px; }}
        QLabel#messageSender {{ color: {accent}; font-weight: 600; }}
        QLabel#messageTimestamp {{ color: {muted}; font-size: 8pt; }}
        QLabel#messageBody {{ background: transparent; }}
        QPushButton {{ background: {button}; color: {text}; border: 1px solid {line}; border-radius: 4px; padding: 8px 12px; }}
        QPushButton:hover {{ border-color: {accent}; color: {accent}; }}
        QPushButton:disabled {{ color: #557363; }}
        QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QListWidget, QTableWidget {{ background: {panel}; border: 1px solid {line}; border-radius: 3px; padding: 6px; selection-background-color: {button}; }}
        QHeaderView::section {{ background: {button}; color: {muted}; border: 0; border-bottom: 1px solid {line}; padding: 7px; }}
        QTableWidget {{ gridline-color: {line}; }}
        QStatusBar#appStatusBar {{
            background: {panel}; color: {muted}; border-top: 1px solid {line};
            min-height: 24px; padding-left: 6px;
        }}
        QStatusBar#appStatusBar::item {{ border: 0; }}
    """)

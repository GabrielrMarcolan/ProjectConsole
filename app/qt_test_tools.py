"""10.22.1 🧪 TEST TOOLS: what the GM uses while on the TEST COPY.

* OPEN A WINDOW AS: start more LSH windows on the same copy, each signed in
  as another account (a player, or a second GM view), to try the battle,
  the chat or the inventory from both sides at once on this PC.
* WHAT TO TRY: the newest additions (10.23, then 10.22), how to try each, ticked when tried.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QListWidget, QListWidgetItem, QPlainTextEdit,
    QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

try:
    from . import test_copy
    from .database import is_admin_role
except ImportError:
    import test_copy
    from database import is_admin_role


class TestToolsDialog(QDialog):
    """Not modal: it stays open beside the GM's window while testing.

    ``run(operation, success, label)`` runs a database request (the main
    window's worker); ``launch(token, username)`` starts a window (a stand-in
    in the tests)."""

    def __init__(self, parent, db, user, run, launch=None):
        super().__init__(parent)
        self.db, self.user, self.run = db, user, run
        self.launch = launch or test_copy.launch_window
        self.opened = []                       # (process, display name)
        self.setWindowTitle("🧪 TEST TOOLS")
        self.resize(880, 720)
        layout = QVBoxLayout(self)
        info = test_copy.copy_info() or {}
        made = str(info.get("made_at") or "")[:16].replace("T", " ")
        head = QLabel(
            f"🧪 TEST COPY made {made or '?'} UTC from the main database (version {info.get('source_version', '?')}"
            f" → {info.get('version', '?')}). Everything here is only on this PC: the players see nothing and "
            "Discord posts are off.")
        head.setWordWrap(True)
        head.setStyleSheet("color: #ffb347;")
        layout.addWidget(head)
        split = QSplitter(Qt.Orientation.Vertical)
        layout.addWidget(split, 1)

        # ---- more windows
        top = QWidget()
        box = QVBoxLayout(top)
        box.setContentsMargins(0, 0, 0, 0)
        title = QLabel("OPEN ANOTHER WINDOW AS…")
        title.setObjectName("eyebrow")
        box.addWidget(title)
        hint = QLabel("Each window is a separate LSH on this PC, signed in on the same copy: move a player's pin "
                      "there while you run the battle here. Close a window with its X.")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        box.addWidget(hint)
        self.accounts = QTableWidget(0, 4)
        self.accounts.setHorizontalHeaderLabels(["NAME", "USERNAME", "ROLE", "FICHAS"])
        self.accounts.verticalHeader().hide()
        self.accounts.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.accounts.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.accounts.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.accounts.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.accounts.doubleClicked.connect(lambda _index: self.open_window())
        self.accounts.itemSelectionChanged.connect(self._name_button)
        box.addWidget(self.accounts, 1)
        row = QHBoxLayout()
        self.open_button = QPushButton("▶ OPEN A WINDOW AS THE SELECTED ACCOUNT")
        self.open_button.clicked.connect(self.open_window)
        row.addWidget(self.open_button)
        self.windows_label = QLabel("")
        self.windows_label.setObjectName("muted")
        row.addWidget(self.windows_label, 1)
        box.addLayout(row)
        split.addWidget(top)

        # ---- what to try
        bottom = QWidget()
        box = QVBoxLayout(bottom)
        box.setContentsMargins(0, 0, 0, 0)
        self.guide_title = QLabel("")
        self.guide_title.setObjectName("eyebrow")
        box.addWidget(self.guide_title)
        lists = QHBoxLayout()
        self.guide = QListWidget()
        done = test_copy.guide_done()
        for key, name, steps in test_copy.TEST_GUIDE:
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole + 2, name)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setData(Qt.ItemDataRole.UserRole + 1, steps)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if key in done else Qt.CheckState.Unchecked)
            self._mark(item)
            self.guide.addItem(item)
        self.guide.currentItemChanged.connect(self._show_steps)
        self.guide.itemChanged.connect(self._ticked)
        lists.addWidget(self.guide, 2)
        self.steps = QPlainTextEdit()
        self.steps.setReadOnly(True)
        lists.addWidget(self.steps, 3)
        box.addLayout(lists, 1)
        split.addWidget(bottom)
        split.setSizes([340, 300])

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(self.load_accounts)
        buttons.addWidget(refresh)
        close = QPushButton("CLOSE")
        close.clicked.connect(self.close)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self._count_tried()
        self.guide.setCurrentRow(0)
        self._windows_text()
        self.load_accounts()

    # -------------------------------------------------------------- accounts
    def load_accounts(self):
        self.run(lambda: test_copy.copy_users(self.db), self._show_accounts, "LOADING THE COPY'S ACCOUNTS")

    def _show_accounts(self, users):
        self._users = list(users)
        self.accounts.setRowCount(len(self._users))
        for row, user in enumerate(self._users):
            you = int(user["id"]) == int(self.user["id"])
            role = "GM" if is_admin_role(user.get("role")) else "PLAYER"
            values = [str(user.get("display_name") or "") + ("  (you)" if you else ""), str(user.get("username")),
                      role, ", ".join(user.get("fichas") or []) or "—"]
            for column, value in enumerate(values):
                self.accounts.setItem(row, column, QTableWidgetItem(value))
        self.accounts.resizeColumnsToContents()
        players = [row for row, user in enumerate(self._users) if not is_admin_role(user.get("role"))]
        if players and not self.accounts.selectedItems():
            self.accounts.selectRow(players[0])

    def _name_button(self):
        user = self.selected_user()
        name = str(user.get("display_name") or user.get("username")).upper() if user else "THE SELECTED ACCOUNT"
        self.open_button.setText(f"▶ OPEN A WINDOW AS {name}")

    def selected_user(self):
        rows = {index.row() for index in self.accounts.selectedIndexes()}
        users = getattr(self, "_users", [])
        return users[min(rows)] if rows and min(rows) < len(users) else None

    def open_window(self):
        user = self.selected_user()
        if user is None:
            self.windows_label.setText("Pick an account first.")
            return
        admin_id, user_id = int(self.user["id"]), int(user["id"])
        name = str(user.get("display_name") or user.get("username"))

        def opened(token):
            try:
                process = self.launch(token, str(user.get("username")))
            except OSError as exc:
                self.windows_label.setText(f"Could not start LSH: {exc}")
                return
            self.opened.append((process, name))
            self._windows_text(f"Opening {name}'s window…")

        self.run(lambda: test_copy.make_ticket(self.db, admin_id, user_id), opened, "OPENING A TEST WINDOW")

    def _windows_text(self, extra=""):
        alive = [name for process, name in self.opened
                 if getattr(process, "poll", lambda: None)() is None]
        text = ("Open from here: " + ", ".join(alive)) if alive else "No other window open yet."
        self.windows_label.setText((extra + "  " if extra else "") + text)

    # ----------------------------------------------------------------- guide
    def _show_steps(self, item, _previous=None):
        self.steps.setPlainText(item.data(Qt.ItemDataRole.UserRole + 1) if item else "")

    @staticmethod
    def _mark(item):
        """A tried one reads ✅ (the theme's check boxes are faint)."""
        ticked = item.checkState() == Qt.CheckState.Checked
        name = item.data(Qt.ItemDataRole.UserRole + 2)
        text = ("✅ " + name) if ticked else name
        if item.text() != text:
            item.setText(text)

    def _ticked(self, item):
        blocked = self.guide.blockSignals(True)
        self._mark(item)
        self.guide.blockSignals(blocked)
        try:
            test_copy.set_guide_done(item.data(Qt.ItemDataRole.UserRole),
                                     item.checkState() == Qt.CheckState.Checked)
        except OSError:
            pass
        self._count_tried()

    def _count_tried(self):
        ticked = sum(self.guide.item(row).checkState() == Qt.CheckState.Checked for row in range(self.guide.count()))
        self.guide_title.setText(f"WHAT TO TRY // {ticked}/{self.guide.count()} tried "
                                 "(tick each one when it works)")

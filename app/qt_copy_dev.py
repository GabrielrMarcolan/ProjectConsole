"""11.0.4: MAKE A COPY FOR TESTING (dev build only): a private copy on this
PC (the TEST COPY, with its test windows) or a hosted one other PCs can join
(COPY INTO DEV). Nothing is written to the database it is made from."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton,
)

try:
    from . import copy_dev, db_registry, test_copy
    from .database import LSHDatabase
except ImportError:
    import copy_dev
    import db_registry
    import test_copy
    from database import LSHDatabase


def open_source(kind, entry_id):
    if kind == "test-copy":
        return LSHDatabase(test_copy.copy_path(), initialize=False)
    if kind == "published":
        return db_registry.published_database(entry_id)
    return db_registry.entry_database(entry_id)


def run_copy(kind, entry_id, username, password, name):
    source = open_source(kind, entry_id)
    try:
        return copy_dev.copy_into_dev(source, username, password, name)
    finally:
        source.close()


class CopyDialog(QDialog):
    def __init__(self, auth, parent=None, entry_id=None):
        super().__init__(parent)
        self.auth = auth
        self.entry = None
        self.opening = False                 # a private copy is being made and opened
        self.setWindowTitle("MAKE A COPY FOR TESTING")
        self.resize(540, 0)
        form = QFormLayout(self)
        hint = QLabel("Reads one snapshot of the database (nothing is written there), at this version. Needs that "
                      "database's GM login.")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        form.addRow(hint)
        self.source = QComboBox()
        info = test_copy.copy_info()
        if info:
            made = str(info.get("made_at") or "")[:16].replace("T", " ")
            self.source.addItem(f"🧪 TEST COPY on this PC (copied {made} UTC, {info.get('rows', '?')} rows)",
                                ("test-copy", None))
        for entry in db_registry.list_entries():
            self.source.addItem(db_registry.label(entry) + f"   [{entry.get('kind')}]", ("entry", entry["id"]))
        for entry in db_registry.published_entries():          # (the published LSH's, on this PC: read-only)
            self.source.addItem(db_registry.label(entry) + "   [published LSH]", ("published", entry["id"]))
        if entry_id is not None:
            wanted = ("entry", entry_id)              # (findData doesn't compare tuples)
            self.source.setCurrentIndex(next((row for row in range(self.source.count())
                                              if self.source.itemData(row) == wanted), 0))
        form.addRow("Copy from", self.source)
        self.private = QRadioButton("Private: only on this PC, with the 🧪 test windows (replaces the last one)")
        self.hosted = QRadioButton("Hosted: a new dev game on this PC that other PCs can join")
        self.private.setChecked(True)
        form.addRow("Copy", self.private)
        form.addRow("", self.hosted)
        self.source.currentIndexChanged.connect(lambda _index: self._source_changed())
        self.hosted.toggled.connect(lambda _on: self._source_changed())
        self.username = QLineEdit()
        self.username.setPlaceholderText("GM username of that database")
        form.addRow("GM login", self.username)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("GM password", self.password)
        self.name = QLineEdit("Dev copy")
        form.addRow("New dev database", self.name)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setObjectName("status")
        form.addRow(self.status)
        buttons = QHBoxLayout()
        self.copy = QPushButton("COPY")
        self.copy.setDefault(True)
        self.copy.clicked.connect(self._copy)
        cancel = QPushButton("CANCEL")
        cancel.clicked.connect(self.reject)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.copy)
        form.addRow(buttons)
        self._source_changed()

    def _source_changed(self):
        from_copy = (self.source.currentData() or ("", None))[0] == "test-copy"
        self.private.setEnabled(not from_copy)
        if from_copy:
            self.hosted.setChecked(True)
        self.name.setEnabled(self.hosted.isChecked())

    def _copy(self):
        if self.source.currentData() is None:
            self.status.setText("Nothing to copy from: no database is saved on this PC yet.")
            return
        kind, entry_id = self.source.currentData()
        username, password, name = self.username.text().strip(), self.password.text(), self.name.text().strip()
        if not (username and password and (name or self.private.isChecked())):
            self.status.setText("Fill in the GM login" + (" and a name for the new database."
                                                          if self.hosted.isChecked() else "."))
            return
        if self.private.isChecked():
            if test_copy.copy_info() and QMessageBox.question(
                    self, "Replace the copy?", "The last private copy is replaced: what you did on it is lost.") \
                    != QMessageBox.StandardButton.Yes:
                return
            self.opening = True
            self.auth.openTestCopy(True, username, password, f"published:{entry_id}" if kind == "published" else entry_id)
            self.accept()
            return
        self.copy.setEnabled(False)
        self.status.setText("COPYING // this can take a minute")
        if not self.auth.run_background(lambda: run_copy(kind, entry_id, username, password, name),
                                        self._done, self._failed):
            self.copy.setEnabled(True)
            self.status.setText("LSH is busy: try again in a moment.")

    def _done(self, entry):
        self.entry = entry
        self.accept()

    def _failed(self, error):
        self.copy.setEnabled(True)
        self.status.setText(f"COULD NOT COPY // {error}")

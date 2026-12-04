"""11.0.0: the login screen's database picker.

CHOOSE DATABASE lists the databases this PC knows (SAVED) and the games
LSH finds on the local network (FOUND), and offers CREATE DATABASE (host a
new game on this PC), JOIN WITH INVITE CODE, HOST ON THIS PC (the host's
settings and invite codes) and ADVANCED (the old connection dialog).

``run_create`` / ``run_join`` hold the logic (no Qt; tested directly); the
dialogs only collect answers and run them on the AuthController's workers.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QVBoxLayout,
)

try:
    from . import channel, db_registry, discovery, hosting, invites, systems, test_copy
    from .database import LSHDatabase
except ImportError:
    import channel
    import db_registry
    import discovery
    import hosting
    import invites
    import systems
    import test_copy
    from database import LSHDatabase

MISMATCH = "The host's certificate doesn't match this invite code. Don't connect; ask the GM."
SCAN_MS = 4000


# ------------------------------------------------------------ logic
def _prepare_database(entry, password, name, system):
    """Create the tables of a brand-new hosted database (stamped with this
    build's channel), name it, and start its game with the system's rules
    only (11.0.0 Phase 2: no seeded campaign content)."""
    dsn = (f"postgresql://{quote(entry['username'], safe='')}:{quote(password, safe='')}"
           f"@{entry['host']}:{int(entry['port'])}/{quote(entry['database'], safe='')}")
    db = LSHDatabase(dsn=dsn, sslmode=entry["sslmode"], sslrootcert=entry["cert_file"])
    try:
        db.set_instance_name(name, system)
        game_system = systems.get_system(system) or systems.DEFAULT
        with db.connect() as con:
            game_system.new_campaign(con)
    finally:
        db.close()


def run_create(name, system, mode, vpn_adapter="", autostart=True, server=None, adapters=None):
    """Host a new game on this PC. Returns {entry, invite_code, firewall_ok,
    firewall_text, addresses}."""
    name = str(name or "").strip()
    if not name:
        raise ValueError("Give the game a name.")
    server = server or hosting.HostServer()
    hosted = server.initialized()
    if hosted:
        # Who can connect is the HOST's setting (all its games): a new game
        # never changes it (HOST ON THIS PC does).
        cfg = server.config()
        mode, vpn_adapter = cfg.mode, cfg.vpn_adapter
    if mode != "local" and adapters is None:
        adapters = hosting.list_adapters(max_age=0)
    adapters = adapters or []
    if not hosting.player_addresses(mode, adapters, vpn_adapter):
        # (11.0.10: with a host, the wizard can't pick THIS PC ONLY: its choice is locked)
        raise ValueError("No network address found for that choice: connect this PC to the Wi-Fi / VPN first, "
                         + ("or change who can connect in HOST ON THIS PC." if hosted else "or pick THIS PC ONLY."))
    if not server.initialized():
        server.init(hosting.DEFAULT_PORT, mode, vpn_adapter, adapters=adapters)
    server.start()
    made = server.create_database(name, system)
    try:
        return _finish_create(made, name, system, mode, vpn_adapter, autostart, server, adapters)
    except BaseException:
        # 11.0.4: nothing half-made stays behind (a game only the host knew).
        for entry in _hosted_entries(made["database"]):
            db_registry.remove_entry(entry["id"])
        try:
            server.drop_database(made["database"])
        except Exception:
            pass
        raise


def run_reach(server, mode, vpn_adapter=""):
    """HOST ON THIS PC > APPLY: change who can connect. Returns (True, or the
    firewall lines to run by hand; a note for the GM, "" for none)."""
    adapters = hosting.list_adapters(max_age=0)
    if not hosting.player_addresses(mode, adapters, vpn_adapter):
        raise ValueError("No network address found for that choice: connect this PC to the Wi-Fi / VPN first.")
    before = server.addresses(adapters)
    cfg = server.set_reach(mode, vpn_adapter, adapters=adapters)
    after = server.addresses(adapters)
    commands = hosting.firewall_commands(cfg.port, mode, hosting.player_cidrs(mode, adapters, vpn_adapter))
    firewall = hosting.run_firewall(commands) or hosting.firewall_text(commands)
    note = ""
    if cfg.databases and set(before) != set(after):
        # 11.0.10: the players' invite codes have the old addresses (the GM wasn't told)
        note = (f"Players now reach this PC at {', '.join(after) or '-'}. A player whose LSH can't open the game "
                "any more needs a new invite code: pick the game, INVITE CODE.")
    return firewall, note


def _finish_create(made, name, system, mode, vpn_adapter, autostart, server, adapters):
    cfg = server.config()
    firewall_ok, firewall_text = True, ""
    if mode != "local":
        commands = hosting.firewall_commands(cfg.port, mode, hosting.player_cidrs(mode, adapters, vpn_adapter))
        firewall_ok = hosting.run_firewall(commands)
        if not firewall_ok:
            firewall_text = hosting.firewall_text(commands)
    hosting.set_start_with_windows(bool(autostart))
    hosting.ensure_host_process()
    entry = _save_hosted(made, made["password"], server)
    fp = entry["fingerprint"]
    _prepare_database(entry, made["password"], made["name"], system)
    invite = server.invite(made["database"], made["password"], adapters)
    return {"entry": entry, "invite_code": invites.encode_invite(invite), "firewall_ok": firewall_ok,
            "firewall_text": firewall_text, "addresses": list(invite.hosts), "fingerprint": fp}


def _save_hosted(game, password, server):
    """The picker's entry of a game of this PC's host."""
    cert_pem = server.certificate_pem()
    entry = db_registry.save_entry({
        "name": game["name"], "system": game["system"], "host": "127.0.0.1", "port": server.config().port,
        "database": game["database"], "username": game["role"], "sslmode": "verify-ca", "cert_file": "",
        "fingerprint": invites.fingerprint(invites.pem_to_der(cert_pem)), "kind": "hosted"}, password)
    return db_registry.update_entry(entry["id"], cert_file=db_registry.write_certificate(entry["id"], cert_pem))


def _hosted_entries(database):
    return [item for item in db_registry.list_entries()
            if item.get("kind") == "hosted" and item.get("database") == database]


def unlisted_games(server=None):
    """11.0.4: the games this PC hosts that aren't in the picker's list."""
    server = server or hosting.HostServer()
    cfg = server.config() if server.initialized() else None
    return [game for game in (cfg.databases if cfg else None) or [] if not _hosted_entries(game["database"])]


def run_relink(database, server=None):
    """Put a hosted game back in the list: (its entry, it got a new password)."""
    server = server or hosting.HostServer()
    if server.game(database) is None:
        raise ValueError("This PC doesn't host that game.")
    server.start()
    password, reset = server.relink(database)
    hosting.ensure_host_process()
    return _save_hosted(server.game(database), password, server), reset


def run_delete(database, backup_path=None, server=None):
    """Delete a game this PC hosts, for good (after the backup, when asked).
    Nothing else can be deleted: not a joined game, not another server's."""
    server = server or hosting.HostServer()
    if not database or server.game(database) is None:
        raise ValueError("Only a game hosted on this PC can be deleted here.")
    server.start()
    if backup_path:
        server.backup(database, backup_path)
    server.drop_database(database)
    was_current = False
    for entry in _hosted_entries(database):
        was_current = was_current or db_registry.current_id() == entry["id"]
        db_registry.remove_entry(entry["id"])
    return {"backup": str(backup_path or ""), "was_current": was_current}


def backup_path(name):
    """Where a deleted game's backup goes."""
    plain = re.sub(r"[^A-Za-z0-9_-]+", "-", str(name)).strip("-") or "game"
    return hosting.host_folder() / "deleted" / f"{plain}-{datetime.now():%Y%m%d-%H%M%S}.dump"


def forget_entry(entry_id, remove):
    """FORGET: a game of this PC's host keeps its password with the host (it
    can be put back)."""
    entry = db_registry.get_entry(entry_id)
    if entry and entry.get("kind") == "hosted" and hosting.HostServer().game(entry.get("database")):
        password = db_registry.entry_password(entry_id)
        if password:
            hosting.game_password(entry["database"], store=password)
    remove(entry_id)


def run_join(code, found=None, fetch=invites.fetch_server_certificate):
    """Check an invite code against the host's certificate and save it.
    Returns the saved entry; raises ValueError with a plain message."""
    invite = invites.decode_invite(code)
    if found is not None and found.database != invite.database:
        raise ValueError(f"This invite code is for another game ({invite.name}), not {found.name}.")
    # 11.0.9: a game found on the network is joined where it answered (the code's address may be old)
    entry = (db_registry.entry_from_invite(invite) if found is None
             else db_registry.entry_from_invite(invite, found.address, found.port))
    try:
        der = fetch(entry["host"], entry["port"])
    except (OSError, ConnectionError) as exc:
        if all(_loopback(host) for host in invite.hosts):
            raise ValueError("This invite code only works on the GM's own PC: the game is set to THIS PC ONLY. "
                             "Ask the GM to choose LAN or VPN in HOST ON THIS PC and send a new code.") from exc
        raise ValueError(f"Couldn't reach the host ({entry['host']}:{entry['port']}): {exc}. Is the GM's PC on "
                         "and on the same network / VPN?") from exc
    fp = invites.fingerprint(der)
    if fp != invite.fingerprint or (found is not None and found.fingerprint and found.fingerprint != fp):
        raise ValueError(MISMATCH)
    same = next((item for item in db_registry.list_entries() if item.get("database") == invite.database
                 and item.get("fingerprint") == fp), None)
    if same and same.get("kind") == "hosted":
        return same                  # (11.0.9: the GM's own game, on this PC: already in the list)
    if same:
        entry["id"] = same["id"]
    saved = db_registry.save_entry(entry, invite.password)
    return db_registry.update_entry(saved["id"],
                                    cert_file=db_registry.write_certificate(saved["id"], invites.der_to_pem(der)))


def _loopback(host):
    host = str(host).strip().lower()
    return host == "localhost" or host == "::1" or host.startswith("127.")


def hosted_password(database):
    entry = next((item for item in db_registry.list_entries()
                  if item.get("kind") == "hosted" and item.get("database") == database), None)
    return db_registry.entry_password(entry["id"]) if entry else hosting.game_password(database)


# ------------------------------------------------------------ dialogs
def _ask_error(parent, title, error):
    QMessageBox.warning(parent, title, str(error))


class InviteDialog(QDialog):
    def __init__(self, code, fingerprint, addresses, firewall_text="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("INVITE CODE")
        self.resize(560, 0)
        layout = QVBoxLayout(self)
        warning = QLabel("This code contains the database password: send it only to your players.")
        warning.setWordWrap(True)
        warning.setObjectName("status")
        layout.addWidget(warning)
        self.code = QPlainTextEdit(code)
        self.code.setReadOnly(True)
        self.code.setFixedHeight(110)
        layout.addWidget(self.code)
        info = QLabel(f"Players reach this PC at: {', '.join(addresses) or '-'}\n"
                      f"Host check (say it aloud if asked): {invites.short_fingerprint(fingerprint)}")
        info.setWordWrap(True)
        info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(info)
        if firewall_text:
            note = QLabel("Windows didn't let LSH open the firewall (the administrator prompt was refused, "
                          "or the firewall rule failed). "
                          "Players on other PCs can't connect until these lines run in an administrator "
                          "terminal:")
            note.setWordWrap(True)
            note.setObjectName("status")
            layout.addWidget(note)
            lines = QPlainTextEdit(firewall_text)
            lines.setReadOnly(True)
            lines.setFixedHeight(90)
            layout.addWidget(lines)
        buttons = QHBoxLayout()
        copy = QPushButton("COPY")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(code))
        close = QPushButton("CLOSE")
        close.clicked.connect(self.accept)
        buttons.addWidget(copy)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)


class DeleteGameDialog(QDialog):
    """Type the game's name to delete it for good."""

    def __init__(self, name, database, parent=None):
        super().__init__(parent)
        self.setWindowTitle("DELETE GAME")
        self.resize(460, 0)
        self.game_name, self.database = str(name), database
        layout = QVBoxLayout(self)
        text = QLabel(f"This deletes the game {self.game_name} ({database}) from this PC, with everything in it: "
                      "accounts, sheets, documents, battles. Its players can't open it any more. It can't be undone.")
        text.setTextFormat(Qt.TextFormat.PlainText)
        text.setWordWrap(True)
        text.setObjectName("status")
        text.setMinimumHeight(6 * text.fontMetrics().lineSpacing())      # (a wrapped label asks for too little)
        layout.addWidget(text)
        self.name = QLineEdit()
        self.name.setPlaceholderText(f"Type {self.game_name} to confirm")
        self.name.textChanged.connect(lambda _text: self._check())
        layout.addWidget(self.name)
        self.backup = QCheckBox("Save a backup first (in LSH's folder, host\\deleted)")
        self.backup.setChecked(True)
        layout.addWidget(self.backup)
        row = QHBoxLayout()
        cancel = QPushButton("CANCEL")
        cancel.clicked.connect(self.reject)
        self.delete_button = QPushButton("DELETE IT")
        self.delete_button.clicked.connect(self.accept)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(self.delete_button)
        layout.addLayout(row)
        self._check()

    def _check(self):
        self.delete_button.setEnabled(self.name.text().strip() == self.game_name.strip())

    def backup_target(self):
        return backup_path(self.game_name) if self.backup.isChecked() else None


class CreateDatabaseWizard(QDialog):
    """Name, system, who can connect: then LSH hosts it on this PC."""

    def __init__(self, auth, parent=None):
        super().__init__(parent)
        self.auth = auth
        self.result_data = None
        self.setWindowTitle("CREATE DATABASE")
        self.resize(520, 0)
        form = QFormLayout(self)
        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. Mesa de sexta")
        self.name.setMaxLength(60)               # (11.0.9: the network scan carries names up to 120)
        form.addRow("Game name", self.name)
        self.system = QComboBox()
        for key, label, available in hosting.SYSTEMS:
            note = (systems.get_system(key).note if available else "coming soon") or ""
            self.system.addItem(f"{label} ({note})" if note else label, key)
            if not available:
                self.system.model().item(self.system.count() - 1).setEnabled(False)
        form.addRow("Game system", self.system)
        self.reach = QButtonGroup(self)
        reach_box = QVBoxLayout()
        for mode in hosting.REACH_MODES:
            button = QRadioButton(hosting.REACH_LABELS[mode])
            button.setProperty("mode", mode)
            self.reach.addButton(button)
            reach_box.addWidget(button)
            if mode == "lan":
                button.setChecked(True)
        form.addRow("Who can connect", reach_box)
        self.adapter = QComboBox()
        self.adapters = hosting.list_adapters()
        for adapter in self.adapters:
            self.adapter.addItem(f"{adapter.name} ({adapter.address})", adapter.name)
        form.addRow("VPN network", self.adapter)
        self.autostart = QCheckBox("Start the host with Windows (players can join even when LSH is closed)")
        self.autostart.setChecked(True)
        form.addRow(self.autostart)
        hint = QLabel("LSH runs its own database server on this PC. With LAN or VPN, Windows asks once for "
                      "administrator permission to open the firewall.")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        form.addRow(hint)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setObjectName("status")
        form.addRow(self.status)
        buttons = QHBoxLayout()
        self.create = QPushButton("CREATE")
        self.create.setDefault(True)
        self.create.clicked.connect(self._create)
        self.cancel_button = QPushButton("CANCEL")
        self.cancel_button.clicked.connect(self.reject)
        self._creating = False
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.create)
        form.addRow(buttons)
        self.reach.buttonToggled.connect(lambda *_: self.adapter.setEnabled(self.mode() == "vpn"))
        self.adapter.setEnabled(False)
        server = hosting.HostServer()
        if server.initialized() and server.config():
            # The host already exists: its reach applies to every game on it.
            self.autostart.setChecked(hosting.start_with_windows())
            cfg = server.config()
            for button in self.reach.buttons():
                button.setChecked(button.property("mode") == cfg.mode)
                button.setEnabled(False)
            self.adapter.setCurrentIndex(max(0, self.adapter.findData(cfg.vpn_adapter)))
            self.adapter.setEnabled(False)
            hint.setText(f"This PC's host already lets {hosting.REACH_LABELS.get(cfg.mode, cfg.mode)} connect, "
                         "for all its games: change it in HOST ON THIS PC.")

    def mode(self):
        button = self.reach.checkedButton()
        return button.property("mode") if button else "lan"

    def _create(self):
        if hosting.find_pg_bin() is None:
            self.status.setText("PostgreSQL was not found on this PC: install LSH with its installer (it brings "
                                "its own database server).")
            return
        name, system, mode = self.name.text().strip(), self.system.currentData(), self.mode()
        vpn = self.adapter.currentData() if mode == "vpn" else ""
        if not name:
            self.status.setText("Give the game a name.")
            return
        if mode == "vpn" and not vpn:
            self.status.setText("No VPN network found: connect the VPN first, or pick LAN / THIS PC ONLY.")
            return
        self._set_creating(True)
        self.status.setText("CREATING // setting up the database server, please wait (a minute the first time)")
        adapters = self.adapters if mode != "local" else []
        started = self.auth.run_background(
            lambda: run_create(name, system, mode, vpn, self.autostart.isChecked(), adapters=adapters),
            self._created, self._failed)
        if not started:
            self._set_creating(False)
            self.status.setText("LSH is busy: try again in a moment.")

    def _set_creating(self, on):
        """11.0.0 Phase 2: no CANCEL while the game is being made (it would
        be made anyway, and its invite code never shown)."""
        self._creating = bool(on)
        self.create.setEnabled(not on)
        self.cancel_button.setEnabled(not on)

    def reject(self):
        if not self._creating:
            super().reject()

    def closeEvent(self, event):
        if self._creating:
            event.ignore()
            return
        super().closeEvent(event)

    def _created(self, result):
        self._set_creating(False)
        self.result_data = result
        self.accept()

    def _failed(self, error):
        self._set_creating(False)
        self.status.setText(f"COULD NOT CREATE IT // {error}")


class JoinDialog(QDialog):
    def __init__(self, auth, found=None, parent=None):
        super().__init__(parent)
        self.auth = auth
        self.found = found
        self.entry = None
        self.setWindowTitle("JOIN WITH INVITE CODE" if found is None else f"JOIN {found.name}")
        self.resize(520, 0)
        layout = QVBoxLayout(self)
        text = ("Paste the invite code the GM sent you." if found is None else
                f"{found.name} ({found.address}) found on this network. Paste the invite code the GM sent you.")
        label = QLabel(text)
        label.setWordWrap(True)
        layout.addWidget(label)
        self.code = QPlainTextEdit()
        self.code.setPlaceholderText("LSH1-...")
        self.code.setFixedHeight(110)
        layout.addWidget(self.code)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setObjectName("status")
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.join = QPushButton("JOIN")
        self.join.setDefault(True)
        self.join.clicked.connect(self._join)
        cancel = QPushButton("CANCEL")
        cancel.clicked.connect(self.reject)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.join)
        layout.addLayout(buttons)

    def _join(self):
        code = self.code.toPlainText()
        self.join.setEnabled(False)
        self.status.setText("CHECKING THE HOST // please wait")
        if not self.auth.run_background(lambda: run_join(code, self.found), self._joined, self._failed):
            self.join.setEnabled(True)
            self.status.setText("LSH is busy: try again in a moment.")

    def _joined(self, entry):
        self.entry = entry
        self.accept()

    def _failed(self, error):
        self.join.setEnabled(True)
        self.status.setText(str(error))


class HostDialog(QDialog):
    """This PC's host: running or not, who may connect, invite codes, backups."""

    def __init__(self, auth, parent=None, on_delete=None, on_create=None):
        super().__init__(parent)
        self.auth, self.on_delete, self.on_create = auth, on_delete, on_create
        self.host_buttons = []
        self.server = hosting.HostServer()
        self.setWindowTitle("HOST ON THIS PC")
        self.resize(560, 0)
        layout = QVBoxLayout(self)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        layout.addWidget(self.state)
        reach = QHBoxLayout()
        self.mode = QComboBox()
        for mode in hosting.REACH_MODES:
            self.mode.addItem(hosting.REACH_LABELS[mode], mode)
        self.adapter = QComboBox()
        for adapter in hosting.list_adapters():
            self.adapter.addItem(f"{adapter.name} ({adapter.address})", adapter.name)
        apply = QPushButton("APPLY")
        apply.clicked.connect(self._apply_reach)
        self.host_buttons.append(apply)
        reach.addWidget(QLabel("Who can connect"))
        reach.addWidget(self.mode, 1)
        reach.addWidget(self.adapter, 1)
        reach.addWidget(apply)
        layout.addLayout(reach)
        self.games = QListWidget()
        layout.addWidget(self.games, 1)
        row = QHBoxLayout()
        for text, slot in (("INVITE CODE", self._invite), ("BACKUP NOW...", self._backup),
                           ("DELETE GAME...", self._delete), ("START", self._start), ("STOP", self._stop)):
            button = QPushButton(text)
            button.clicked.connect(slot)
            row.addWidget(button)
            self.host_buttons.append(button)
        layout.addLayout(row)
        self.create_button = QPushButton("CREATE DATABASE (host a game on this PC)")
        self.create_button.clicked.connect(self._create)
        layout.addWidget(self.create_button)
        self.autostart = QCheckBox("Start the host with Windows")
        self.autostart.setChecked(hosting.start_with_windows())
        self.autostart.toggled.connect(hosting.set_start_with_windows)
        layout.addWidget(self.autostart)
        close = QPushButton("CLOSE")
        close.clicked.connect(self.accept)
        layout.addWidget(close)
        self._load()

    def _load(self):
        cfg = self.server.config() if self.server.initialized() else None
        self.games.clear()
        # 11.0.5: with no host there is nothing to start, stop or apply.
        for widget in (*self.host_buttons, self.mode, self.adapter, self.games, self.autostart):
            widget.setEnabled(cfg is not None)
        self.create_button.setVisible(cfg is None)
        if cfg is None:
            self.state.setText("This PC hosts no game yet.")
            return
        running = self.server.running()
        self.state.setText(f"Host {'RUNNING' if running else 'STOPPED'} · port {cfg.port} · "
                           f"{hosting.REACH_LABELS.get(cfg.mode, cfg.mode)}")
        self.mode.setCurrentIndex(max(0, self.mode.findData(cfg.mode)))
        if cfg.vpn_adapter:
            self.adapter.setCurrentIndex(max(0, self.adapter.findData(cfg.vpn_adapter)))
        for game in cfg.databases or []:
            item = QListWidgetItem(f"{game['name']}  ·  {db_registry.SYSTEM_LABELS.get(game.get('system'), '?')}")
            item.setData(Qt.ItemDataRole.UserRole, game["database"])
            self.games.addItem(item)

    def _create(self):
        self.accept()
        if self.on_create:
            self.on_create()

    def _selected(self):
        item = self.games.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _run(self, operation, done_text):
        def done(result):
            self._load()
            if done_text:
                self.state.setText(self.state.text() + f" // {done_text}")
        if not self.auth.run_background(operation, done, lambda error: _ask_error(self, "HOST", error)):
            _ask_error(self, "HOST", "LSH is busy: try again in a moment.")

    def _apply_reach(self):
        mode, vpn = self.mode.currentData(), self.adapter.currentData() if self.mode.currentData() == "vpn" else ""

        def done(result):
            firewall, note = result
            self._load()
            if firewall is not True:
                InviteDialog("", "", self.server.addresses(), firewall, self).exec()
            if note:
                QMessageBox.information(self, "WHO CAN CONNECT", note)

        if not self.auth.run_background(lambda: run_reach(self.server, mode, vpn), done,
                                        lambda error: _ask_error(self, "HOST", error)):
            _ask_error(self, "HOST", "LSH is busy: try again in a moment.")

    def _invite(self):
        database = self._selected()
        if not database:
            return
        password = hosted_password(database)
        if not password:
            _ask_error(self, "INVITE CODE", "This PC doesn't have that game's password any more.")
            return
        try:
            invite = self.server.invite(database, password)
        except ValueError as exc:
            _ask_error(self, "INVITE CODE", exc)
            return
        InviteDialog(invites.encode_invite(invite), invite.fingerprint, list(invite.hosts), "", self).exec()

    def _backup(self):
        database = self._selected()
        if not database:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Backup", f"{database}.dump", "PostgreSQL backup (*.dump)")
        if path:
            self._run(lambda: self.server.backup(database, path), f"BACKUP SAVED: {path}")

    def _delete(self):
        database = self._selected()
        game = self.server.game(database) if database else None
        if game and self.on_delete:
            self.on_delete(game["name"], database, self, self._load)

    def _start(self):
        self._run(lambda: (self.server.start(), hosting.ensure_host_process()), "")

    def _stop(self):
        self._run(lambda: (hosting.stop_host_process(), self.server.stop()),
                  "STOPPED (opening LSH, or Windows starting, starts it again)")


class DatabasePicker(QDialog):
    def __init__(self, auth, parent=None, on_advanced=None):
        super().__init__(parent)
        self.auth = auth
        self.on_advanced = on_advanced
        self.setWindowTitle("CHOOSE DATABASE")
        self.resize(600, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("SAVED"))
        self.saved_list = QListWidget()
        self.saved_list.itemDoubleClicked.connect(lambda _item: self._open())
        layout.addWidget(self.saved_list, 2)
        row = QHBoxLayout()
        self.open_button = QPushButton("OPEN")
        self.open_button.clicked.connect(self._open)
        self.forget_button = QPushButton("FORGET")
        self.forget_button.setToolTip("Takes it out of this list. The game itself is not deleted.")
        self.forget_button.clicked.connect(self._forget)
        self.delete_button = QPushButton("DELETE...")
        self.delete_button.setToolTip("Deletes a game hosted on this PC, for good.")
        self.delete_button.clicked.connect(self._delete)
        self.standard_button = QPushButton("SET AS STANDARD")
        self.standard_button.setToolTip("LSH opens the standard database every time it starts.")
        self.standard_button.clicked.connect(self._set_standard)
        row.addWidget(self.open_button)
        row.addWidget(self.standard_button)
        row.addWidget(self.forget_button)
        row.addWidget(self.delete_button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(QLabel("FOUND ON THIS NETWORK"))
        self.found_list = QListWidget()
        self.found_list.itemDoubleClicked.connect(self._join_found)
        layout.addWidget(self.found_list, 1)
        self.empty_hint = QLabel("No database yet: create one, or join with the GM's invite code.")
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setObjectName("status")
        layout.addWidget(self.empty_hint)
        actions = QHBoxLayout()
        self.create_button = QPushButton("CREATE DATABASE")
        self.create_button.clicked.connect(self._create)
        join = QPushButton("JOIN WITH INVITE CODE")
        join.clicked.connect(lambda: self._join(None))
        actions.addWidget(self.create_button)
        actions.addWidget(join)
        layout.addLayout(actions)
        more = QHBoxLayout()
        host = QPushButton("HOST ON THIS PC...")
        host.clicked.connect(self._host)
        more.addWidget(host)
        self.phones_button = QPushButton("PHONES...")
        self.phones_button.setToolTip("Let phones join the chosen game, and see their invite "
                                      "(choose a saved game in the list first).")
        self.phones_button.clicked.connect(self._phones)
        more.addWidget(self.phones_button)
        if channel.is_dev():
            self.copy_button = QPushButton("MAKE A COPY FOR TESTING...")
            self.copy_button.setToolTip("Dev build only: a copy of the chosen database, to try things on it.")
            self.copy_button.clicked.connect(self._make_copy)
            more.addWidget(self.copy_button)
        advanced = QPushButton("ADVANCED...")
        advanced.clicked.connect(self._advanced)
        more.addWidget(advanced)
        layout.addLayout(more)
        self._found = []
        self.saved_list.currentItemChanged.connect(lambda *_items: self._selection_changed())
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._scan)
        self.timer.start(SCAN_MS)
        QTimer.singleShot(0, self._scan)
        self.refresh()

    # -- lists
    def refresh(self):
        current, standard = db_registry.current_id(), db_registry.standard_id()
        self.saved_list.clear()
        entries = db_registry.list_entries()
        for entry in entries:
            mark = "● " if entry["id"] == current else "   "
            item = QListWidgetItem(mark + db_registry.label(entry) + f"   [{entry.get('kind')}]"
                                   + ("   [STANDARD]" if entry["id"] == standard else ""))
            item.setData(Qt.ItemDataRole.UserRole, entry["id"])
            self.saved_list.addItem(item)
        try:
            unlisted = unlisted_games()
        except Exception:                            # (the host's files can't be read)
            unlisted = []
        for game in unlisted:
            item = QListWidgetItem("   " + db_registry.label(game) + "   [hosted here, not in your list]")
            item.setData(Qt.ItemDataRole.UserRole, ("unlisted", game["database"]))
            self.saved_list.addItem(item)
        copy = test_copy.copy_info() if channel.is_dev() else None
        if copy:
            made = str(copy.get("made_at") or "")[:16].replace("T", " ")
            of = f" of {copy['source']}" if copy.get("source") else ""
            mark = "● " if getattr(self.auth, "testMode", False) else "   "
            item = QListWidgetItem(f"{mark}🧪 TEST COPY{of}  ·  made {made} UTC   [copy]")
            item.setData(Qt.ItemDataRole.UserRole, ("copy", None))
            self.saved_list.addItem(item)
        if self.saved_list.count():
            self.saved_list.setCurrentRow(0)
        self._selection_changed()
        self._show_found()
        empty = not self.saved_list.count() and not self._found
        self.empty_hint.setVisible(empty)
        self.create_button.setDefault(empty)
        self.open_button.setDefault(not empty)

    def _scan(self):
        if self.isVisible():
            self.auth.run_poll("discovery", self._scan_network, self._scanned, lambda _e: None, anonymous=True)

    @staticmethod
    def _scan_network():
        """(worker) The games found, and the saved ones whose host moved."""
        found = discovery.discover(1.0)
        return found, db_registry.moved_hosts(found)

    def _scanned(self, result):
        found, moves = result
        for move in moves:
            db_registry.move_entry(*move)
        if moves:
            self.refresh()                    # (a saved game's host got a new address)
        self._found_loaded(found)

    def _found_loaded(self, found):
        saved = {entry.get("database") for entry in db_registry.list_entries()}
        try:
            saved |= {game["database"] for game in unlisted_games()}        # (this PC's own: listed above)
        except Exception:
            pass
        self._found = [item for item in found or [] if item.channel == channel.CHANNEL and item.database not in saved]
        self._show_found()
        empty = not self.saved_list.count() and not self._found
        self.empty_hint.setVisible(empty)

    def _show_found(self):
        self.found_list.clear()
        for found in self._found:
            item = QListWidgetItem(f"{found.name}  ·  {db_registry.SYSTEM_LABELS.get(found.system, '?')}  ·  "
                                   f"{found.address}")
            item.setData(Qt.ItemDataRole.UserRole, found)
            self.found_list.addItem(item)

    # -- actions
    def _selected(self):
        """("entry", id), ("unlisted", database), ("copy", None) or (None, None)."""
        item = self.saved_list.currentItem()
        data = item.data(Qt.ItemDataRole.UserRole) if item else None
        return tuple(data) if isinstance(data, (tuple, list)) else ("entry", data) if data else (None, None)

    def _selected_id(self):
        kind, value = self._selected()
        return value if kind == "entry" else None

    def _selected_game(self):
        """The selected game's record when this PC hosts it, else None."""
        kind, value = self._selected()
        database = value if kind == "unlisted" else None
        if kind == "entry":
            entry = db_registry.get_entry(value) or {}
            database = entry.get("database") if entry.get("kind") == "hosted" else None
        try:
            return hosting.HostServer().game(database) if database else None
        except Exception:
            return None

    def _selection_changed(self):
        kind, _value = self._selected()
        self.open_button.setEnabled(kind is not None)
        self.standard_button.setEnabled(kind == "entry")
        self.forget_button.setEnabled(kind == "entry")
        self.phones_button.setEnabled(kind == "entry")
        self.delete_button.setEnabled(kind == "copy" or self._selected_game() is not None)

    def _open(self):
        kind, value = self._selected()
        if getattr(self.auth, "busy", False):
            _ask_error(self, "OPEN", "LSH is busy: try again in a moment.")
        elif kind == "entry":
            self.auth.selectDatabase(value)
            self.accept()
        elif kind == "copy":
            self.auth.openTestCopy(False)
            self.accept()
        elif kind == "unlisted":
            self.auth.run_background(lambda: run_relink(value), self._relinked,
                                     lambda error: _ask_error(self, "PUT BACK IN THE LIST", error))

    def _relinked(self, result):
        entry, reset = result
        if reset:
            QMessageBox.information(self, "Put back in the list",
                                    "Its saved password was gone, so the game has a new one: players who joined it "
                                    "before need a new invite code (HOST ON THIS PC).")
        self.auth.selectDatabase(entry["id"])
        self.accept()

    def _delete(self):
        kind, _value = self._selected()
        if kind == "copy":
            answer = QMessageBox.question(self, "Delete the copy?", "Delete the test copy? Only the copy is deleted; "
                                          "the database it came from is not touched.")
            if answer == QMessageBox.StandardButton.Yes:
                try:
                    test_copy.delete_test_copy()
                except ValueError as exc:
                    _ask_error(self, "DELETE", exc)
                self.refresh()
            return
        game = self._selected_game()
        if game:
            self._confirm_delete(game["name"], game["database"], self)

    def _confirm_delete(self, name, database, parent, after=None):
        dialog = DeleteGameDialog(name, database, parent)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.delete_game(database, dialog.backup_target(), after)

    def delete_game(self, database, target, after=None):
        """Delete it on a worker. A game that is open is closed first."""
        current = db_registry.get_entry(db_registry.current_id()) if db_registry.current_id() else None
        was_open = bool(current and current.get("kind") == "hosted" and current.get("database") == database)

        def deleted(result):
            if was_open:
                self.auth.databaseGone()
            self.refresh()
            if after:
                after()
            if result["backup"]:
                QMessageBox.information(self, "Deleted", f"The game was deleted. Its backup: {result['backup']}")

        def failed(error):
            _ask_error(self, "DELETE GAME", error)
            self.refresh()
        if not self.auth.run_background(lambda: run_delete(database, target), deleted, failed):
            _ask_error(self, "DELETE GAME", "LSH is busy: try again in a moment.")

    def _host(self):
        wanted = []
        HostDialog(self.auth, self, on_delete=self._confirm_delete, on_create=lambda: wanted.append(True)).exec()
        self.refresh()
        if wanted:
            self._create()

    def _phones(self):
        entry_id = self._selected_id()
        if entry_id:
            try:
                from . import qt_phones
            except ImportError:
                import qt_phones
            qt_phones.PhonesDialog(entry_id, self).exec()

    def _set_standard(self):
        entry_id = self._selected_id()
        if entry_id:
            row = self.saved_list.currentRow()
            db_registry.set_standard(entry_id)
            self.refresh()
            self.saved_list.setCurrentRow(row)

    def _forget(self):
        entry_id = self._selected_id()
        if not entry_id:
            return
        text = ("Remove this database from the list? It stays hosted on this PC: the list keeps showing it as "
                "\"hosted here\" (DELETE removes the game itself)." if self._selected_game() else
                "Remove this database from the list (and its saved password)? The game itself is not deleted.")
        if QMessageBox.question(self, "Forget it?", text) == QMessageBox.StandardButton.Yes:
            forget_entry(entry_id, self.auth.forgetDatabase)
            self.refresh()

    def _create(self):
        wizard = CreateDatabaseWizard(self.auth, self)
        if wizard.exec() != QDialog.DialogCode.Accepted or not wizard.result_data:
            return
        result = wizard.result_data
        InviteDialog(result["invite_code"], result["fingerprint"], result["addresses"], result["firewall_text"],
                     self).exec()
        self.auth.selectDatabase(result["entry"]["id"])
        self.accept()

    def _join(self, found):
        dialog = JoinDialog(self.auth, found, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.entry:
            self.auth.selectDatabase(dialog.entry["id"])
            self.accept()

    def _join_found(self, item):
        self._join(item.data(Qt.ItemDataRole.UserRole))

    def _advanced(self):
        self.accept()
        if self.on_advanced:
            self.on_advanced()

    def _make_copy(self):
        try:
            from .qt_copy_dev import CopyDialog
        except ImportError:
            from qt_copy_dev import CopyDialog
        dialog = CopyDialog(self.auth, self, entry_id=self._selected_id())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if dialog.opening:                       # (a private copy: it opens at the login)
                self.accept()
            else:
                self.refresh()

    def closeEvent(self, event):
        self.timer.stop()
        super().closeEvent(event)

    def done(self, result):
        self.timer.stop()
        super().done(result)

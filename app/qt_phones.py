"""12.x phones: the PHONES dialog (CHOOSE DATABASE > a saved game > PHONES...).

The GM allows phones for one game, sees the phone invite (text + QR), manages the phone
sessions and sends a test notification; and sets how the phone service (one per PC, every
game) is reached and whether it starts with Windows."""
from __future__ import annotations

import io
import threading
import time
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QHeaderView, QAbstractItemView, QWidget,
)

try:
    from . import db_guard, db_registry, hosting, systems
    from .mobile import config, control, runner, sessions
    from .mobile.phone_invite import PhoneInvite, encode_phone_invite
except ImportError:
    import db_guard
    import db_registry
    import hosting
    import systems
    from mobile import config, control, runner, sessions
    from mobile.phone_invite import PhoneInvite, encode_phone_invite

PHONE_REACH = ("lan", "vpn")          # (phones can't be on this PC: no "local")
TEST_TITLE, TEST_BODY = "LSH", "Test notification from the GM's PC."
USERS_TIMEOUT_S = 3.0
QR_MIN_PX = 240
SERVICE_WAIT_S = 8.0          # a just-started service gets this long to start answering
SERVICE_POLL_S = 0.5


def phone_invite_for(entry: dict, cfg, adapters, fingerprint: str, name: str, system: str) -> str:
    """The phone invite text for a saved game (no secret in it)."""
    return encode_phone_invite(PhoneInvite(name=name, system=system, game_id=entry["id"],
                                           hosts=tuple(config.invite_hosts(cfg, adapters)),
                                           port=cfg.port, fingerprint=fingerprint))


def qr_pixmap(text: str) -> QPixmap:
    import segno
    buffer = io.BytesIO()
    segno.make(text, error="m").save(buffer, kind="png", scale=4, border=3)
    pixmap = QPixmap()
    pixmap.loadFromData(buffer.getvalue(), "PNG")
    return pixmap


def user_names(entry_id: str) -> dict:
    """{user id: display name} from the game's database; {} when it can't be opened soon enough
    (offline game: the table then shows the user ids) or belongs to another LSH build
    (dev never reads the published build's database). The database is always closed."""
    result = {}

    def work():
        db = None
        try:
            db = db_registry.entry_database(entry_id)
            if db_guard.foreign_database(db):
                return
            for row in db.list_users():
                result[int(row["id"])] = str(row["display_name"] or row["username"])
        except Exception:
            result.clear()
        finally:
            if db is not None:
                try:
                    db.close()
                except Exception:
                    pass

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(USERS_TIMEOUT_S)
    return dict(result) if not thread.is_alive() else {}


FIREWALL_MISSING = "The phone firewall rule is missing. Press APPLY to add it again."


class _Done(QObject):
    finished = Signal(object)


class PhonesDialog(QDialog):
    def __init__(self, entry_id: str, parent=None):
        super().__init__(parent)
        self.entry_id = entry_id
        self.entry = db_registry.get_entry(entry_id) or {"id": entry_id}
        self.applying = False
        self._done = _Done()
        self._done.finished.connect(self._applied)
        self._firewall_done = _Done()
        self._firewall_done.finished.connect(self._firewall_checked)
        self.setWindowTitle("PHONES")
        self.resize(640, 0)
        layout = QVBoxLayout(self)

        # ---- THIS GAME
        layout.addWidget(QLabel(f"THIS GAME // {db_registry.label(self.entry)}"))
        self.allow = QCheckBox("ALLOW PHONES TO JOIN THIS GAME")
        layout.addWidget(self.allow)
        system = str(self.entry.get("system") or "motus")
        self.system_note = QLabel("")
        self.system_note.setObjectName("status")
        self.system_note.setWordWrap(True)
        if not runner.phone_supports({"system": system}):
            self.system_note.setText(f"The phone app can't play {systems.label(system)} games yet "
                                     "(only Motus Ultimatum): phones will be told so.")
        self.system_note.setVisible(bool(self.system_note.text()))
        layout.addWidget(self.system_note)
        self.invite_box = QWidget()
        box = QVBoxLayout(self.invite_box)
        box.setContentsMargins(0, 0, 0, 0)
        self.invite_info = QLabel("")
        self.invite_info.setWordWrap(True)
        self.invite_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.invite_info)
        self.invite_text = QPlainTextEdit()
        self.invite_text.setReadOnly(True)
        self.invite_text.setFixedHeight(100)
        box.addWidget(self.invite_text)
        row = QHBoxLayout()
        copy = QPushButton("COPY")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.invite_text.toPlainText()))
        row.addWidget(copy)
        row.addStretch(1)
        box.addLayout(row)
        self.qr = QLabel("")
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.qr)
        layout.addWidget(self.invite_box)

        layout.addWidget(QLabel("PHONE SESSIONS"))
        self.sessions = QTableWidget(0, 4)
        self.sessions.setHorizontalHeaderLabels(["USER", "DEVICE", "LAST SEEN", "REVOKE"])
        self.sessions.verticalHeader().setVisible(False)
        self.sessions.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.sessions.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.sessions.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.sessions.setMinimumHeight(110)
        layout.addWidget(self.sessions)
        test = QHBoxLayout()
        self.test_button = QPushButton("SEND TEST NOTIFICATION")
        self.test_button.clicked.connect(self._send_test)
        self.notice_status = QLabel("")
        self.notice_status.setObjectName("status")
        test.addWidget(self.test_button)
        test.addWidget(self.notice_status, 1)
        layout.addLayout(test)

        # ---- THIS PC
        layout.addWidget(QLabel("THIS PC (every game)"))
        reach = QHBoxLayout()
        self.mode = QComboBox()
        for mode in PHONE_REACH:
            self.mode.addItem(hosting.REACH_LABELS[mode], mode)
        self.adapter = QComboBox()
        for adapter in hosting.list_adapters():
            self.adapter.addItem(f"{adapter.name} ({adapter.address})", adapter.name)
        self.port = QLabel("")
        reach.addWidget(QLabel("Who can connect"))
        reach.addWidget(self.mode, 1)
        reach.addWidget(self.adapter, 1)
        reach.addWidget(QLabel("Port"))
        reach.addWidget(self.port)
        layout.addLayout(reach)
        self.autostart = QCheckBox("START WITH WINDOWS")
        self.autostart.setToolTip("Start the phone service when Windows starts, so phones can reach "
                                  "the games without anyone opening LSH on this PC.")
        layout.addWidget(self.autostart)
        self.status = QLabel("")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.firewall_box = QPlainTextEdit()
        self.firewall_box.setReadOnly(True)
        self.firewall_box.setFixedHeight(90)
        self.firewall_box.hide()
        layout.addWidget(self.firewall_box)
        buttons = QHBoxLayout()
        self.apply_button = QPushButton("APPLY")
        self.apply_button.clicked.connect(self._apply)
        close = QPushButton("CLOSE")
        close.clicked.connect(self.accept)
        buttons.addStretch(1)
        buttons.addWidget(close)
        buttons.addWidget(self.apply_button)
        layout.addLayout(buttons)

        cfg = config.load_config()
        self.allow.setChecked(entry_id in cfg.games)
        self.mode.setCurrentIndex(max(0, self.mode.findData(cfg.mode)))
        if cfg.vpn_adapter:
            self.adapter.setCurrentIndex(max(0, self.adapter.findData(cfg.vpn_adapter)))
        self.port.setText(str(cfg.port))
        self.autostart.setChecked(config.start_with_windows())
        self._show_invite(cfg)
        self._names = user_names(entry_id)        # (read once per dialog: REVOKE / APPLY reuse it)
        self._load_sessions()
        self._check_firewall(cfg)

    def _check_firewall(self, cfg):
        """The rule can vanish (Windows reset, another tool): say so, never fix it unasked
        (adding it needs the administrator prompt APPLY already shows). netsh can take
        seconds, so it runs on a worker and the note appears when the answer comes."""
        if not (self.entry_id in cfg.games and cfg.mode != "local" and cfg.firewall):
            return

        def work():
            try:
                missing = config.firewall_rule_present(cfg) is False
            except Exception:
                missing = False
            try:
                self._firewall_done.finished.emit(missing)
            except RuntimeError:                      # (the dialog closed meanwhile)
                pass

        threading.Thread(target=work, daemon=True).start()

    def _firewall_checked(self, missing):
        if missing and not self.applying and not self.status.text():
            self.status.setText(FIREWALL_MISSING)

    # -- invite
    def _show_invite(self, cfg):
        allowed = self.entry_id in cfg.games
        self.invite_box.setVisible(allowed)
        if not allowed:
            self.invite_text.setPlainText("")
            self.qr.clear()
            return
        try:
            adapters = hosting.list_adapters()
            hosts = config.invite_hosts(cfg, adapters)
            code = phone_invite_for(self.entry, cfg, adapters, config.certificate_fingerprint(),
                                    str(self.entry.get("name") or self.entry.get("database") or "Game"),
                                    str(self.entry.get("system") or "motus"))
        except Exception as exc:
            self.invite_info.setText(f"The phone invite could not be made: {exc}")
            self.invite_text.setPlainText("")
            self.qr.clear()
            return
        self.invite_info.setText("Phones reach this PC at: " + (", ".join(hosts) or "no address yet (is the VPN on?)")
                                 + f" · port {cfg.port}. The invite holds no password.")
        self.invite_text.setPlainText(code)
        self.qr.setPixmap(qr_pixmap(code))

    # -- sessions
    def _load_sessions(self):
        names = self._names
        limit = datetime.now(timezone.utc) - timedelta(days=sessions.IDLE_DAYS)
        rows = []
        for item in sessions.default_store().list(self.entry_id):
            try:
                if datetime.fromisoformat(item["last_seen"]) < limit:
                    continue                          # (idle too long: it can no longer sign in)
            except ValueError:
                pass
            rows.append(item)
        self._rows = rows
        self.sessions.setRowCount(len(rows))
        for index, item in enumerate(rows):
            seen = str(item["last_seen"])[:16].replace("T", " ")
            for column, text in enumerate((names.get(item["user_id"], f"user {item['user_id']}"),
                                           item["device"], seen + " UTC")):
                self.sessions.setItem(index, column, QTableWidgetItem(text))
            button = QPushButton("REVOKE")
            button.clicked.connect(lambda _c=False, i=item["id"]: self._revoke_id(i))
            self.sessions.setCellWidget(index, 3, button)

    def revoke_row(self, row: int):
        self._revoke_id(self._rows[row]["id"])

    def _revoke_id(self, session_id):
        sessions.default_store().revoke(session_id)
        self._load_sessions()

    # -- test notification
    def _send_test(self):
        ok = control.send_notice(self.entry_id, TEST_TITLE, TEST_BODY)
        self.notice_status.setText("TEST NOTIFICATION SENT." if ok else
                                   "NOT SENT: the phone service isn't running (press APPLY first).")

    # -- apply
    def _apply(self):
        if self.applying:
            return
        self.applying = True
        self.apply_button.setEnabled(False)
        self.status.setText("APPLYING // please wait (Windows may ask for administrator permission)")
        allow, mode = self.allow.isChecked(), self.mode.currentData()
        adapter = self.adapter.currentData() or "" if mode == "vpn" else ""
        autostart = self.autostart.isChecked()
        entry_id = self.entry_id

        def work():
            result = {"error": None, "firewall": True, "service": False, "reload": False, "text": "", "note": ""}
            try:
                cfg = config.load_config()
                cfg.mode, cfg.vpn_adapter = mode, adapter
                cfg.games = [g for g in cfg.games if g != entry_id] + ([entry_id] if allow else [])
                config.save_config(cfg)
                try:
                    cidrs = config.allowed_cidrs(cfg, hosting.list_adapters())
                except ValueError as exc:             # (VPN chosen but its adapter is not there)
                    result["note"] = str(exc)
                else:
                    # (the firewall needs an administrator prompt: only when the reach changed
                    # since its last successful run)
                    signature = config.firewall_signature(cfg, cidrs)
                    if signature != cfg.firewall or (cfg.mode != "local"
                                                     and config.firewall_rule_present(cfg) is False):
                        commands = config.phone_firewall_commands(cfg.port, cfg.mode, cidrs)
                        if hosting.run_firewall(commands):
                            cfg.firewall = signature
                            config.save_config(cfg)
                        else:
                            result["firewall"], result["text"] = False, hosting.firewall_text(commands)
                config.set_start_with_windows(autostart)
                # (made here, before the service starts, so the two processes don't race to make them)
                config.ensure_certificate()
                config.admin_token()
                started = runner.start_mobile_service()
                result["service"] = started != "failed"
                result["reload"] = bool(control.reload())
                if started == "started":
                    # (a new process reads mobile.json itself; it answers once it listens)
                    end = time.monotonic() + SERVICE_WAIT_S
                    while not result["reload"] and time.monotonic() < end:
                        time.sleep(SERVICE_POLL_S)
                        result["reload"] = bool(control.reload())
            except Exception as exc:
                result["error"] = str(exc) or exc.__class__.__name__
            self._done.finished.emit(result)

        threading.Thread(target=work, daemon=True).start()

    def _applied(self, result):
        self.applying = False
        self.apply_button.setEnabled(True)
        cfg = config.load_config()
        self.port.setText(str(cfg.port))
        self._show_invite(cfg)
        self.firewall_box.setVisible(bool(result["text"]))
        self.firewall_box.setPlainText(result["text"])
        if result["error"]:
            self.status.setText(f"APPLY FAILED: {result['error']}")
            return
        parts = ["Saved."]
        if result["note"]:
            parts.append(f"{result['note']} The firewall was not changed.")
        if not result["firewall"]:
            parts.append("Windows didn't let LSH open the firewall (the administrator prompt was refused, "
                         "or the firewall rule failed): "
                         "phones on other devices can't connect until these lines run in an administrator terminal.")
        parts.append("The phone service is running." if result["service"] else "The phone service could not be started.")
        if result["service"] and not result["reload"]:
            parts.append("It did not answer yet: if phones can't connect in a minute, press APPLY again.")
        self.status.setText(" ".join(parts))
        self._load_sessions()

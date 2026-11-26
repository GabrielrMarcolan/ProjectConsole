"""SOUNDBOARD page (GM only): the Discord bot's music collections, its live
controls and the battle music, all from the app.

The bot (discord-bot/main.py) reads the same database rows: collections are
the ones ``!sb`` shows, PLAY / NEXT / STOP / VOLUME / MODE are queued for the
bot (it picks them up within a few seconds), and BATTLE MUSIC decides what
it plays when the GM starts and ends a battle.

Layout: a NOW PLAYING card on top (state colour, big title, animated
equalizer), the transport / volume controls, collections + songs (the one
playing is highlighted) and the battle music with a plain-words summary.
"""
from __future__ import annotations

import html
import json
import math

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSlider,
    QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

try:
    from .soundboard import AFTER_MODES, LOOP_MODES, MAX_SONGS, PICK_MODES, TRANSITIONS, SoundboardService
except ImportError:
    from soundboard import AFTER_MODES, LOOP_MODES, MAX_SONGS, PICK_MODES, TRANSITIONS, SoundboardService

PICK_LABELS = {"random": "Random track", "first": "First track", "sequential": "Next track each battle"}
AFTER_LABELS = {"resume": "Go back to the music from before", "stop": "Fade out and leave",
                "keep": "Keep the battle music playing"}
NONE_LABEL = "— none —"

# NOW PLAYING colours per bot state.
STATE_COLORS = {"playing": "#45db88", "battle": "#ffb347", "idle": "#6fb7ff", "offline": "#ff4d5a"}
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
PLAYING_ROW = QColor(69, 219, 136, 45)
BIG_BUTTON = "QPushButton { padding: 8px 14px; font-weight: 700; }"


def _number(value, default=None):
    """A whole number the bot reported, or ``default`` when it isn't one."""
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _volume_icon(value):
    return "🔇" if value <= 0 else "🔈" if value < 34 else "🔉" if value < 67 else "🔊"


class EqualizerBars(QWidget):
    """Little animated bars: moving while music plays, flat otherwise."""

    BARS = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(48, 36)
        self.state = "offline"
        self._phase = 0.0
        self._levels = [0.15] * self.BARS
        self._timer = QTimer(self)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self._tick)

    def animating(self):
        return self._timer.isActive()

    def set_state(self, state):
        self.state = state
        self.resume()
        self.update()

    def pause(self):
        self._timer.stop()

    def resume(self):
        if self.state in ("playing", "battle") and self.isVisible():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self._levels = [0.15] * self.BARS

    def showEvent(self, event):
        super().showEvent(event)
        self.resume()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.pause()

    def _tick(self):
        self._phase += 0.35
        self._levels = [0.25 + 0.75 * abs(math.sin(self._phase * (1 + index * 0.37) + index))
                        for index in range(self.BARS)]
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(STATE_COLORS.get(self.state, "#888888"))
        if self.state == "offline":
            color.setAlpha(110)
        width = self.width() / self.BARS
        for index, level in enumerate(self._levels):
            height = max(3.0, self.height() * level)
            painter.setBrush(QBrush(color))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(index * width + 2, self.height() - height, width - 4, height), 1.5, 1.5)
        painter.end()


class SoundboardView(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.service = SoundboardService(main.db)
        self.actor = int(main.user["id"])
        self._collections = []
        self._current_id = None
        self._dirty = False
        self._loading = False
        self._pending_command = None
        self._pending_name = ""
        self._spin_frame = 0
        self._status = {}
        self._battle = {}
        self._battle_loading = False
        self._mode_touched = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ---------------------------------------------------- now playing
        self.now_card = QFrame()
        self.now_card.setObjectName("nowPlaying")
        card = QHBoxLayout(self.now_card)
        card.setContentsMargins(14, 10, 14, 10)
        card.setSpacing(14)
        self.equalizer = EqualizerBars()
        card.addWidget(self.equalizer, 0, Qt.AlignmentFlag.AlignVCenter)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.state_chip = QLabel("")
        self.state_chip.setTextFormat(Qt.TextFormat.RichText)
        texts.addWidget(self.state_chip)
        self.now_title = QLabel("Checking the bot…")
        self.now_title.setTextFormat(Qt.TextFormat.PlainText)   # song titles (some come from YouTube)
        title_font = QFont(self.now_title.font())
        title_font.setPointSize(15)
        title_font.setBold(True)
        self.now_title.setFont(title_font)
        self.now_title.setWordWrap(True)
        texts.addWidget(self.now_title)
        self.now_detail = QLabel("")
        self.now_detail.setObjectName("muted")
        self.now_detail.setWordWrap(True)
        texts.addWidget(self.now_detail)
        card.addLayout(texts, 1)
        layout.addWidget(self.now_card)
        # Kept for anything reading the old one-line status.
        self.bot_status = self.now_title

        # ------------------------------------------------------- controls
        bot_box = QGroupBox("CONTROLS")
        bot = QGridLayout(bot_box)
        self.play_collection = QPushButton("▶ PLAY COLLECTION")
        self.play_collection.setToolTip("Play the selected collection in your Discord voice channel")
        self.play_collection.clicked.connect(lambda: self._play(song=False))
        self.play_song = QPushButton("▶ PLAY SELECTED SONG")
        self.play_song.setToolTip("Play the song selected in the list (or double-click its number)")
        self.play_song.clicked.connect(lambda: self._play(song=True))
        self.next_button = QPushButton("⏭ NEXT")
        self.next_button.clicked.connect(lambda: self._send("NEXT"))
        self.stop_button = QPushButton("⏹ STOP")
        self.stop_button.clicked.connect(lambda: self._send("STOP"))
        transport = QHBoxLayout()
        for widget in (self.play_collection, self.play_song, self.next_button, self.stop_button):
            widget.setStyleSheet(BIG_BUTTON)
            transport.addWidget(widget, 1)
        bot.addLayout(transport, 0, 0, 1, 6)
        self.volume_icon = QLabel("🔊")
        bot.addWidget(self.volume_icon, 1, 0)
        self.master = QSlider(Qt.Orientation.Horizontal)
        self.master.setRange(0, 100)
        self.master.setValue(80)
        self.master.setToolTip("Master volume of the bot (sent when you let go of the slider)")
        self.master_label = QLabel("80%")
        self.master_label.setMinimumWidth(44)
        self.master.valueChanged.connect(self._show_volume)
        self.master.sliderReleased.connect(lambda: self._send("VOLUME", volume=self.master.value()))
        bot.addWidget(self.master, 1, 1, 1, 4)
        bot.addWidget(self.master_label, 1, 5)
        self.transition = QComboBox()
        for key in TRANSITIONS:
            self.transition.addItem("Fade (one after the other)" if key == "fade" else "Crossfade (blend)", key)
        self.duration = QSpinBox()
        self.duration.setRange(1, 10)
        self.duration.setValue(3)
        self.duration.setSuffix(" s")
        self.loop = QComboBox()
        for key in LOOP_MODES:
            self.loop.addItem("Play the collection in order" if key == "sequential" else "Repeat the same song", key)
        for widget in (self.transition, self.loop):
            widget.currentIndexChanged.connect(self._touch_mode)
        self.duration.valueChanged.connect(self._touch_mode)
        self.apply_mode = QPushButton("APPLY")
        self.apply_mode.setToolTip("Send the transition and loop settings to the bot")
        self.apply_mode.clicked.connect(self._apply_mode)
        mode_label = QLabel("BETWEEN SONGS")
        mode_label.setObjectName("muted")
        bot.addWidget(mode_label, 2, 0)
        bot.addWidget(self.transition, 2, 1)
        bot.addWidget(self.duration, 2, 2)
        bot.addWidget(self.loop, 2, 3, 1, 2)
        bot.addWidget(self.apply_mode, 2, 5)
        self.command_result = QLabel("")
        self.command_result.setTextFormat(Qt.TextFormat.RichText)
        self.command_result.setWordWrap(True)
        bot.addWidget(self.command_result, 3, 0, 1, 6)
        bot.setColumnStretch(1, 1)
        bot.setColumnStretch(3, 1)
        layout.addWidget(bot_box)
        self.spinner = QTimer(self)
        self.spinner.setInterval(110)
        self.spinner.timeout.connect(self._spin)

        # ------------------------------------------- collections + songs
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(QLabel("COLLECTIONS"))
        self.collection_list = QListWidget()
        self.collection_list.setMinimumWidth(190)
        self.collection_list.currentRowChanged.connect(self._collection_changed)
        left_layout.addWidget(self.collection_list, 1)
        legend = QLabel("♪ playing now   ⚔ battle   🏆 victory   ☠ defeat")
        legend.setObjectName("muted")
        legend.setWordWrap(True)
        left_layout.addWidget(legend)
        buttons = QGridLayout()
        for index, (text, callback) in enumerate((
            ("+ NEW", self._new_collection), ("RENAME", self._rename_collection),
            ("DELETE", self._delete_collection), ("IMPORT soundboard.json", self._import_file),
        )):
            button = QPushButton(text)
            button.clicked.connect(callback)
            buttons.addWidget(button, index // 2, index % 2)
        left_layout.addLayout(buttons)
        split.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.collection_title = QLabel("Select a collection")
        self.collection_title.setObjectName("sectionTitle")
        self.collection_title.setTextFormat(Qt.TextFormat.PlainText)   # names come from !sb on Discord too
        right_layout.addWidget(self.collection_title)
        hint = QLabel(f"TITLE is what Discord shows; SEARCH / LINK is a YouTube link or search words. VOL is "
                      f"this song's volume (10-30% sits under voices; every song is levelled to the same "
                      f"loudness first). Double-click a number to play that song. Up to {MAX_SONGS} songs.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        right_layout.addWidget(hint)
        self.songs = QTableWidget(0, 4)
        self.songs.setHorizontalHeaderLabels(["#", "TITLE", "SEARCH / LINK", "VOL %"])
        self.songs.verticalHeader().hide()
        self.songs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.songs.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.songs.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.songs.itemChanged.connect(self._mark_dirty)
        self.songs.cellDoubleClicked.connect(self._song_double_clicked)
        self.songs.currentCellChanged.connect(lambda *_args: self._update_play_labels())
        right_layout.addWidget(self.songs, 1)
        song_buttons = QHBoxLayout()
        for text, callback in (("+ ADD SONG", self._add_song), ("REMOVE", self._remove_song),
                               ("▲ UP", lambda: self._move_song(-1)), ("▼ DOWN", lambda: self._move_song(1))):
            button = QPushButton(text)
            button.clicked.connect(callback)
            song_buttons.addWidget(button)
        song_buttons.addStretch(1)
        self.dirty_label = QLabel("")
        self.dirty_label.setStyleSheet("color: #ffd54a; font-weight: 600;")
        song_buttons.addWidget(self.dirty_label)
        self.save_button = QPushButton("SAVE COLLECTION")
        self.save_button.clicked.connect(self._save_collection)
        self.save_button.setEnabled(False)
        song_buttons.addWidget(self.save_button)
        right_layout.addLayout(song_buttons)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        layout.addWidget(split, 1)

        # ---------------------------------------------------- battle music
        battle_box = QGroupBox("BATTLE MUSIC  ·  what the bot plays when you start / end a battle")
        form = QGridLayout(battle_box)
        self.battle_summary = QLabel("")
        self.battle_summary.setTextFormat(Qt.TextFormat.RichText)
        self.battle_summary.setWordWrap(True)
        form.addWidget(self.battle_summary, 0, 0, 1, 4)
        self.battle_enabled = QCheckBox("Play music automatically when a battle starts")
        form.addWidget(self.battle_enabled, 1, 0, 1, 4)
        self.battle_collection = QComboBox()
        self.battle_pick = QComboBox()
        for key in PICK_MODES:
            self.battle_pick.addItem(PICK_LABELS[key], key)
        self.victory_collection = QComboBox()
        self.defeat_collection = QComboBox()
        self.battle_after = QComboBox()
        for key in AFTER_MODES:
            self.battle_after.addItem(AFTER_LABELS[key], key)
        self.battle_volume = QSpinBox()
        self.battle_volume.setRange(0, 100)
        self.battle_volume.setSuffix(" %")
        self.battle_volume.setSpecialValueText("don't change")
        self.battle_fade = QSpinBox()
        self.battle_fade.setRange(0, 10)
        self.battle_fade.setSuffix(" s")
        self.battle_announce = QCheckBox("Post \"⚔️ battle music\" in the Discord chat")
        rows = (
            ("Battle starts: play", self.battle_collection, "picking", self.battle_pick),
            ("All enemies down: play once", self.victory_collection, "All players down: play once",
             self.defeat_collection),
            ("After the battle", self.battle_after, "Master volume in battle", self.battle_volume),
            ("Transition into / out of it", self.battle_fade, "", self.battle_announce),
        )
        for row, (label_a, widget_a, label_b, widget_b) in enumerate(rows, start=2):
            form.addWidget(QLabel(label_a), row, 0)
            form.addWidget(widget_a, row, 1)
            if label_b:
                form.addWidget(QLabel(label_b), row, 2)
                form.addWidget(widget_b, row, 3)
            else:
                form.addWidget(widget_b, row, 2, 1, 2)
        save_row = QHBoxLayout()
        save_row.addStretch(1)
        self.battle_dirty = QLabel("")
        self.battle_dirty.setStyleSheet("color: #ffd54a; font-weight: 600;")
        save_row.addWidget(self.battle_dirty)
        self.save_battle = QPushButton("SAVE BATTLE MUSIC")
        self.save_battle.clicked.connect(self._save_battle_music)
        save_row.addWidget(self.save_battle)
        form.addLayout(save_row, len(rows) + 2, 0, 1, 4)
        form.setColumnStretch(1, 1)
        form.setColumnStretch(3, 1)
        layout.addWidget(battle_box)
        for box in (self.battle_collection, self.battle_pick, self.victory_collection, self.defeat_collection,
                    self.battle_after):
            box.currentIndexChanged.connect(self._battle_changed)
        for spin in (self.battle_volume, self.battle_fade):
            spin.valueChanged.connect(self._battle_changed)
        for check in (self.battle_enabled, self.battle_announce):
            check.toggled.connect(self._battle_changed)

        self.status_timer = QTimer(self)
        self.status_timer.setInterval(5000)
        self.status_timer.timeout.connect(lambda: self._refresh_status(quiet=True))
        self._show_status({})
        self._update_battle_summary()
        self._update_play_labels()

    # ------------------------------------------------------------ loading
    def showEvent(self, event):
        super().showEvent(event)
        self.status_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.status_timer.stop()
        self.spinner.stop()

    def refresh(self, quiet=False):
        actor = self.actor
        self.main._run(
            lambda: (self.service.collections(actor), self.service.battle_music(actor), self.service.bot_status(actor)),
            self._show, "LOADING SOUNDBOARD", quiet=quiet,
        )

    def _refresh_status(self, quiet=True):
        actor = self.actor
        pending = self._pending_command

        def load():
            result = self.service.command_result(actor, pending) if pending else None
            return self.service.bot_status(actor), result

        if quiet and getattr(self.main, "_poll_lane", lambda: False)():
            # 10.24.1: the 5 s status check runs on the refresh lane (beside the GM's clicks).
            self.main._poll("soundboard-status", load, self._show_status_and_result, "SOUNDBOARD STATUS")
            return
        self.main._run(load, self._show_status_and_result, "SOUNDBOARD STATUS", quiet=quiet)

    def _show(self, result):
        collections, battle, status = result
        self._collections = collections
        self._battle = dict(battle or {})
        self._status = dict(status or {})
        self._loading = True
        keep = self._current_id
        self._fill_collection_list()
        row = next((index for index, c in enumerate(collections) if c["id"] == keep), 0 if collections else -1)
        self._loading = False
        if not self._dirty:
            self.collection_list.setCurrentRow(row)
            self._collection_changed(row)
        else:
            self.collection_list.blockSignals(True)
            self.collection_list.setCurrentRow(row)
            self.collection_list.blockSignals(False)
        self._show_battle(battle, collections)
        self._show_status(status)

    def _fill_collection_list(self):
        """Names with song counts, battle badges and ♪ on the one playing."""
        playing = (self._status.get("playing") or {}).get("collection") if self._status.get("online") else None
        signature = (playing, bool(self._status.get("battle")),
                     tuple((c["id"], c["name"], len(c["songs"])) for c in self._collections),
                     tuple(self._battle.get(key) for key in ("collection", "victory_collection", "defeat_collection")))
        if signature == getattr(self, "_list_signature", None) and self.collection_list.count():
            return   # the 5 s status poll must not reset the list's scroll
        self._list_signature = signature
        current = self.collection_list.currentRow()
        self.collection_list.blockSignals(True)
        self.collection_list.clear()
        for collection in self._collections:
            used, tips = [], []
            for key, label, tip in (("collection", "⚔", "plays when a battle starts"),
                                    ("victory_collection", "🏆", "plays on victory"),
                                    ("defeat_collection", "☠", "plays on defeat")):
                if self._battle.get(key) == collection["name"]:
                    used.append(label)
                    tips.append(f"{label} {tip}")
            count = len(collection["songs"])
            now = collection["name"] == playing
            text = ("♪ " if now else "") + f"{collection['name']}  ({count})" + (f"  {' '.join(used)}" if used else "")
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, collection["id"])
            if now:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                item.setForeground(QColor(STATE_COLORS["battle" if self._status.get("battle") else "playing"]))
                tips.insert(0, "♪ playing now on Discord")
            item.setToolTip("\n".join([f"{count} song(s)"] + tips))
            self.collection_list.addItem(item)
        if 0 <= current < self.collection_list.count():
            self.collection_list.setCurrentRow(current)
        self.collection_list.blockSignals(False)

    def _show_battle(self, battle, collections):
        self._battle_loading = True
        names = [c["name"] for c in collections]
        for box, value, allow_none in ((self.battle_collection, battle["collection"], False),
                                       (self.victory_collection, battle["victory_collection"], True),
                                       (self.defeat_collection, battle["defeat_collection"], True)):
            box.clear()
            if allow_none:
                box.addItem(NONE_LABEL, "")
            for name in names:
                box.addItem(name, name)
            if value and box.findData(value) < 0:
                box.addItem(f"{value} (missing)", value)
            box.setCurrentIndex(max(0, box.findData(value)))
        self.battle_enabled.setChecked(bool(battle["enabled"]))
        self.battle_pick.setCurrentIndex(max(0, self.battle_pick.findData(battle["pick"])))
        self.battle_after.setCurrentIndex(max(0, self.battle_after.findData(battle["after"])))
        self.battle_volume.setValue(int(battle["volume"]))
        self.battle_fade.setValue(int(battle["fade"]))
        self.battle_announce.setChecked(bool(battle["announce"]))
        self._battle_loading = False
        self._set_battle_dirty(False)

    def _show_status_and_result(self, result):
        status, command = result
        self._show_status(status)
        if command and self._pending_command:
            state, text = command
            if state in ("DONE", "FAILED", "EXPIRED", "GONE"):
                self._pending_command = None
                self.spinner.stop()
                if state == "DONE":
                    self._result(f"✔ {text or self._pending_name + ' done'}", "#45db88")
                elif state == "EXPIRED":
                    self._result(f"✖ The bot didn't answer in time: {text or self._pending_name}", "#ff4d5a")
                else:
                    self._result(f"✖ {text or self._pending_name + ' failed'}", "#ff4d5a")

    def _result(self, text, color):
        self.command_result.setText(f"<span style='color:{color}; font-weight:600'>{html.escape(text)}</span>")

    def _show_status(self, status):
        status = dict(status or {})
        self._status = status
        playing = status.get("playing") if isinstance(status.get("playing"), dict) else {}
        status["playing"] = playing
        channel = status.get("channel")
        channel = str(channel) if isinstance(channel, (str, int)) and not isinstance(channel, bool) else None
        if not status.get("online"):
            state = "offline"
            age = status.get("age")
            seen = f"last seen {age // 60} min ago · " if isinstance(age, int) and age >= 60 else ""
            title = "Bot offline" if status else "Checking the bot…"
            detail = (seen + "start discord-bot/main.py (10.9.0 or newer). You can still edit collections and "
                      "battle music; the bot reads them when it starts.") if status else ""
            chip = "● BOT OFFLINE"
        elif playing.get("title"):
            state = "battle" if status.get("battle") else "playing"
            title = str(playing["title"])
            parts = [f"collection <b>{html.escape(str(playing.get('collection') or '?'))}</b>"]
            songs = next((c["songs"] for c in self._collections if c["name"] == playing.get("collection")), None)
            if songs and _number(playing.get("index")) is not None:
                parts.append(f"track {_number(playing['index']) + 1} of {len(songs)}")
            parts.append(f"🔊 {html.escape(channel)}" if channel else "no voice channel")
            detail = "  ·  ".join(parts)
            chip = "⚔ BATTLE MUSIC" if state == "battle" else "● PLAYING"
        else:
            state = "idle"
            title = "Nothing playing"
            detail = (f"in 🔊 {html.escape(channel)} · press ▶ PLAY" if channel
                      else "not in a voice channel: join one on Discord, then press ▶ PLAY")
            chip = "● BOT ONLINE · IDLE"
        color = STATE_COLORS[state]
        tint = QColor(color)
        self.state_chip.setText(f"<span style='color:{color}; font-weight:700; letter-spacing:1px'>{chip}</span>")
        self.now_title.setText(title)
        self.now_detail.setTextFormat(Qt.TextFormat.RichText)
        self.now_detail.setText(detail)
        self.now_card.setStyleSheet(
            f"QFrame#nowPlaying {{ border: 1px solid {color}; border-left: 5px solid {color}; border-radius: 6px; "
            f"background: rgba({tint.red()}, {tint.green()}, {tint.blue()}, 22); }}")
        self.now_card.setToolTip(f"Bot state: {chip.strip('●⚔ ').lower()}")
        self.equalizer.set_state(state)
        self.next_button.setEnabled(state in ("playing", "battle"))
        self.stop_button.setEnabled(state in ("playing", "battle"))
        master = _number(status.get("master"))
        if not self.master.isSliderDown() and master is not None:
            self.master.blockSignals(True)
            self.master.setValue(master)
            self.master.blockSignals(False)
            self._show_volume(self.master.value())
        if not self._mode_touched:
            # Show the bot's real settings (they were always the defaults).
            for box, key in ((self.transition, "transition"), (self.loop, "loop")):
                if status.get(key) is not None and box.findData(status[key]) >= 0:
                    box.blockSignals(True)
                    box.setCurrentIndex(box.findData(status[key]))
                    box.blockSignals(False)
            if _number(status.get("duration")) is not None:
                self.duration.blockSignals(True)
                self.duration.setValue(_number(status["duration"]))
                self.duration.blockSignals(False)
        if self._collections:
            self._fill_collection_list()
        self._mark_playing_song()

    def _show_volume(self, value):
        self.master_label.setText(f"{int(value)}%")
        self.volume_icon.setText(_volume_icon(int(value)))

    def _touch_mode(self, *_args):
        self._mode_touched = True
        self.apply_mode.setStyleSheet("QPushButton { font-weight: 700; color: #ffd54a; }")

    def _apply_mode(self):
        self._send("MODE", transition=self.transition.currentData(), duration=self.duration.value(),
                   loop=self.loop.currentData())
        self._mode_touched = False
        self.apply_mode.setStyleSheet("")

    # --------------------------------------------------------- collection
    def _collection(self):
        return next((c for c in self._collections if c["id"] == self._current_id), None)

    def _collection_changed(self, row):
        if self._loading:
            return
        if self._dirty and not self._confirm_discard():
            self.collection_list.blockSignals(True)
            current = next((i for i, c in enumerate(self._collections) if c["id"] == self._current_id), -1)
            self.collection_list.setCurrentRow(current)
            self.collection_list.blockSignals(False)
            return
        item = self.collection_list.item(row) if row is not None and row >= 0 else None
        self._current_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        collection = self._collection()
        self._loading = True
        self.songs.setRowCount(0)
        if collection:
            owner = collection.get("owner_discord_id")
            self.collection_title.setText(collection["name"] + (f"   ·   owner {owner}" if owner else ""))
            for song in collection["songs"]:
                self._append_song(song)
        else:
            self.collection_title.setText("Select a collection" if self._collections
                                          else "No collections yet: + NEW or IMPORT soundboard.json")
        self._loading = False
        self._set_dirty(False)
        self._mark_playing_song()
        self._update_play_labels()

    def _append_song(self, song):
        row = self.songs.rowCount()
        loading, self._loading = self._loading, True
        self.songs.insertRow(row)
        number = QTableWidgetItem(str(row + 1))
        number.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        number.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        number.setToolTip("Double-click to play this song")
        self.songs.setItem(row, 0, number)
        self.songs.setItem(row, 1, QTableWidgetItem(str(song.get("title", ""))))
        self.songs.setItem(row, 2, QTableWidgetItem(str(song.get("query", ""))))
        volume = QSpinBox()
        volume.setRange(0, 100)
        volume.setSingleStep(5)
        volume.setSuffix(" %")
        volume.setValue(int(song.get("volume", 100)))
        volume.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        volume.valueChanged.connect(self._mark_dirty)
        self.songs.setCellWidget(row, 3, volume)
        self._loading = loading

    def _songs_from_table(self):
        songs = []
        for row in range(self.songs.rowCount()):
            title = self.songs.item(row, 1).text().strip() if self.songs.item(row, 1) else ""
            query = self.songs.item(row, 2).text().strip() if self.songs.item(row, 2) else ""
            volume = self.songs.cellWidget(row, 3)
            if title or query:
                songs.append({"title": title, "query": query, "volume": volume.value() if volume else 100})
        return songs

    def _playing_index(self):
        """Row of the song the bot is playing, if it's from this (saved)
        collection."""
        playing = self._status.get("playing") or {}
        collection = self._collection()
        if (not self._status.get("online") or not collection or self._dirty
                or playing.get("collection") != collection["name"] or _number(playing.get("index")) is None):
            return None
        index = _number(playing["index"])
        return index if 0 <= index < self.songs.rowCount() else None

    def _mark_playing_song(self):
        """▶ and a green tint on the song the bot is playing; numbers on the
        rest."""
        playing = self._playing_index()
        loading, self._loading = self._loading, True
        for row in range(self.songs.rowCount()):
            now = row == playing
            for column in range(3):
                item = self.songs.item(row, column)
                if item is None:
                    continue
                if column == 0:
                    item.setText("▶" if now else str(row + 1))
                item.setBackground(QBrush(PLAYING_ROW) if now else QBrush())
                font = item.font()
                font.setBold(now)
                item.setFont(font)
        self._loading = loading

    def _song_double_clicked(self, row, column):
        if column == 0:
            self.songs.setCurrentCell(row, 1)
            self._play(song=True)

    def _update_play_labels(self):
        collection = self._collection()
        name = collection["name"] if collection else ""
        self.play_collection.setText(f"▶ PLAY {name}" if name else "▶ PLAY COLLECTION")
        self.play_collection.setEnabled(bool(collection and collection["songs"]))
        row = self.songs.currentRow()
        self.play_song.setText(f"▶ PLAY SONG {row + 1}" if row >= 0 else "▶ PLAY SELECTED SONG")
        self.play_song.setEnabled(bool(collection) and row >= 0)

    def _mark_dirty(self, *_args):
        if not self._loading and self._current_id is not None:
            self._set_dirty(True)

    def _set_dirty(self, dirty):
        self._dirty = dirty
        self.save_button.setEnabled(dirty)
        self.save_button.setStyleSheet("QPushButton { font-weight: 700; color: #ffd54a; }" if dirty else "")
        self.dirty_label.setText("● Unsaved changes" if dirty else "")

    def _confirm_discard(self):
        answer = QMessageBox.question(self, "Soundboard", "Discard the unsaved changes to this collection?")
        return answer == QMessageBox.StandardButton.Yes

    def _renumber(self):
        self._mark_playing_song()
        self._update_play_labels()

    def _add_song(self):
        if self._current_id is None:
            return
        if self.songs.rowCount() >= MAX_SONGS:
            QMessageBox.information(self, "Soundboard", f"A collection holds at most {MAX_SONGS} songs.")
            return
        self._append_song({"title": "", "query": "", "volume": 20})
        self.songs.setCurrentCell(self.songs.rowCount() - 1, 1)
        self.songs.editItem(self.songs.item(self.songs.rowCount() - 1, 1))
        self._mark_dirty()
        self._renumber()

    def _remove_song(self):
        row = self.songs.currentRow()
        if row >= 0:
            self.songs.removeRow(row)
            self._mark_dirty()
            self._renumber()

    def _move_song(self, step):
        row = self.songs.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < self.songs.rowCount():
            return
        songs = self._songs_from_table()
        if row >= len(songs) or target >= len(songs):
            return
        songs[row], songs[target] = songs[target], songs[row]
        self._loading = True
        self.songs.setRowCount(0)
        for song in songs:
            self._append_song(song)
        self._loading = False
        self.songs.setCurrentCell(target, 1)
        self._mark_dirty()
        self._renumber()

    def _save_collection(self):
        collection = self._collection()
        if not collection:
            return
        songs, name, cid = self._songs_from_table(), collection["name"], collection["id"]
        self.main._run(
            lambda: self.service.save_collection(self.actor, name, songs, collection_id=cid),
            lambda _id: (self._set_dirty(False), self.refresh(quiet=True)), "SAVING COLLECTION",
        )

    def _new_collection(self):
        if self._dirty and not self._confirm_discard():
            return
        name, ok = QInputDialog.getText(self, "New collection", "Name (no spaces, used by !sb on Discord):")
        if not ok or not name.strip():
            return

        def created(collection_id):
            self._dirty = False
            self._current_id = collection_id
            self.refresh(quiet=True)

        self.main._run(lambda: self.service.save_collection(self.actor, name, []), created, "CREATING COLLECTION")

    def _rename_collection(self):
        collection = self._collection()
        if not collection:
            return
        name, ok = QInputDialog.getText(self, "Rename collection", "New name (no spaces):", text=collection["name"])
        if not ok or not name.strip() or name.strip() == collection["name"]:
            return
        songs = self._songs_from_table() if self._dirty else collection["songs"]
        cid = collection["id"]
        self.main._run(
            lambda: self.service.save_collection(self.actor, name, songs, collection_id=cid),
            lambda _id: (self._set_dirty(False), self.refresh(quiet=True)), "RENAMING COLLECTION",
        )

    def _delete_collection(self):
        collection = self._collection()
        if not collection:
            return
        answer = QMessageBox.question(
            self, "Delete collection",
            f"Delete {collection['name']} and its {len(collection['songs'])} song(s)? Discord's !sb loses it too.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        cid = collection["id"]

        def deleted(_result):
            self._dirty = False
            self._current_id = None
            self.refresh(quiet=True)

        self.main._run(lambda: self.service.delete_collection(self.actor, cid), deleted, "DELETING COLLECTION")

    def _import_file(self):
        path, _filter = QFileDialog.getOpenFileName(self, "Import the bot's soundboard.json", "",
                                                    "Soundboard (soundboard.json *.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Import", f"Could not read that file: {exc}")
            return

        def imported(count):
            self._result(f"✔ Imported {count} collection(s). Same names were replaced.", "#45db88")
            self.refresh(quiet=True)

        self.main._run(lambda: self.service.import_json(self.actor, data), imported, "IMPORTING SOUNDBOARD")

    # ----------------------------------------------------- battle music
    def _battle_config(self):
        return {
            "enabled": self.battle_enabled.isChecked(),
            "collection": self.battle_collection.currentData() or "",
            "pick": self.battle_pick.currentData(),
            "victory_collection": self.victory_collection.currentData() or "",
            "defeat_collection": self.defeat_collection.currentData() or "",
            "after": self.battle_after.currentData(),
            "volume": self.battle_volume.value(),
            "fade": self.battle_fade.value(),
            "announce": self.battle_announce.isChecked(),
        }

    def _battle_changed(self, *_args):
        self._update_battle_summary()
        if not self._battle_loading:
            self._set_battle_dirty(True)

    def _set_battle_dirty(self, dirty):
        self.battle_dirty.setText("● Unsaved changes" if dirty else "")
        self.save_battle.setStyleSheet("QPushButton { font-weight: 700; color: #ffd54a; }" if dirty else "")
        self._update_battle_summary()

    def _update_battle_summary(self):
        """What will happen, in plain words."""
        config = self._battle_config()

        existing = {c["name"] for c in self._collections}

        def name(value):
            if not value:
                return "nothing"
            if self._collections and value not in existing:
                return f"<b style='color:#ff4d5a'>{html.escape(value)} (MISSING: pick another)</b>"
            return f"<b>{html.escape(value)}</b>"

        if not config["enabled"]:
            self.battle_summary.setText(
                "<span style='color:#91a99b'>⏸ <b>OFF</b> — starting a battle doesn't change the music.</span>")
            return
        pick = PICK_LABELS.get(config["pick"], "").lower()
        lines = [f"<span style='color:{STATE_COLORS['battle']}'>⚔ <b>ON</b></span> — battle starts: "
                 f"{pick} of {name(config['collection'])}"]
        endings = []
        if config["victory_collection"]:
            endings.append(f"🏆 victory: {name(config['victory_collection'])}")
        if config["defeat_collection"]:
            endings.append(f"☠ defeat: {name(config['defeat_collection'])}")
        if endings:
            lines.append(" · ".join(endings))
        after = AFTER_LABELS.get(config["after"], "").lower()
        extra = [f"afterwards: {after}"]
        if config["volume"]:
            extra.append(f"volume {config['volume']}%")
        extra.append(f"{config['fade']} s transition" if config["fade"] else "no transition")
        lines.append(" · ".join(extra))
        self.battle_summary.setText("<br>".join(lines))

    def _save_battle_music(self):
        config = self._battle_config()
        if config["enabled"] and not config["collection"]:
            QMessageBox.information(self, "Battle music", "Pick the collection to play when a battle starts.")
            return

        def saved(_config):
            self._result("✔ Battle music saved. The bot uses it from the next battle on.", "#45db88")
            self._set_battle_dirty(False)
            self.refresh(quiet=True)

        self.main._run(lambda: self.service.save_battle_music(self.actor, config), saved, "SAVING BATTLE MUSIC")

    # ------------------------------------------------------- commands
    def _play(self, song):
        collection = self._collection()
        if not collection:
            QMessageBox.information(self, "Soundboard", "Select a collection first.")
            return
        if self._dirty:
            QMessageBox.information(self, "Soundboard", "Save the collection first (the bot plays the saved one).")
            return
        payload = {"collection": collection["name"]}
        if song:
            row = self.songs.currentRow()
            if row < 0:
                QMessageBox.information(self, "Soundboard", "Select a song first.")
                return
            payload["index"] = row
        self._send("PLAY", **payload)

    def _send(self, command, **payload):
        def queued(command_id):
            self._pending_command = command_id
            self._pending_name = command
            self._spin_frame = 0
            self._spin()
            self.spinner.start()
            QTimer.singleShot(2500, lambda: self._refresh_status(quiet=True))

        self.main._run(lambda: self.service.queue_command(self.actor, command, **payload), queued,
                       f"SOUNDBOARD {command}")

    def _spin(self):
        if not self._pending_command:
            self.spinner.stop()
            return
        frame = SPINNER[self._spin_frame % len(SPINNER)]
        self._spin_frame += 1
        late = "" if self._status.get("online") else " (the bot is offline: it runs when the bot starts)"
        self.command_result.setText(
            f"<span style='color:#ffd54a'>{frame} {html.escape(self._pending_name)} sent — waiting for the "
            f"bot{late}…</span>")

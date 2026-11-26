"""FICHAS page: the Discord bot's character sheets inside the LSH app.

Everything here edits the same sheets the bot uses (!ficha, !stats, !poder,
!equipamentos, !dados), so a change on either side shows up on the other.
"""
from __future__ import annotations

import html
import json

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QProgressBar, QPushButton, QScrollArea, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
    QHeaderView, QVBoxLayout, QWidget,
)

try:
    from .database import is_admin_role
    from .fichas import (
        ATTRIBUTES, ATTRIBUTE_LABELS, DEFAULT_ATTRIBUTE_MAX, EQUIPMENT_SLOTS,
        MAX_MOVEMENT, MAX_MOVEMENT_BONUS, MODES, POWERS, SLOT_LABELS, attack_text, base_movement,
        clean_attack, clean_fv_cost, ficha_rules, normalize_ficha, ATTACK_CATEGORIES, DEFAULT_ACERTO, clean_acerto,
        MAX_RESISTANCE, RESISTANCE_LABELS, RESISTANCE_TYPES, clean_on_hit, on_hit_text,
        SELF_HIT, SELF_HIT_HELP, clean_self_hit,
    )
    from .qt_targeting import AttackDialog
    from .qt_inventory import InventoryPanel, TokenPickerDialog
except ImportError:
    from database import is_admin_role
    from fichas import (
        ATTRIBUTES, ATTRIBUTE_LABELS, DEFAULT_ATTRIBUTE_MAX, EQUIPMENT_SLOTS,
        MAX_MOVEMENT, MAX_MOVEMENT_BONUS, MODES, POWERS, SLOT_LABELS, attack_text, base_movement,
        clean_attack, clean_fv_cost, ficha_rules, normalize_ficha, ATTACK_CATEGORIES, DEFAULT_ACERTO, clean_acerto,
        MAX_RESISTANCE, RESISTANCE_LABELS, RESISTANCE_TYPES, clean_on_hit, on_hit_text,
        SELF_HIT, SELF_HIT_HELP, clean_self_hit,
    )
    from qt_targeting import AttackDialog
    from qt_inventory import InventoryPanel, TokenPickerDialog


POWER_LABELS = {"emissor": "Emissor", "intensificador": "Intensificador",
                "manipulador": "Manipulador", "acumulador": "Acumulador"}


class WheelGuard(QObject):
    """Scrolling the ficha must scroll the page, not change the number or
    the item under the mouse: spin boxes and combo boxes only take the wheel
    after you click them; otherwise the wheel goes to the page."""

    def __init__(self, scroll_area):
        super().__init__(scroll_area)
        self.scroll_area = scroll_area

    def guard(self, root):
        widgets = [root] if isinstance(root, (QAbstractSpinBox, QComboBox)) else []
        widgets += root.findChildren(QAbstractSpinBox) + root.findChildren(QComboBox)
        for widget in widgets:
            if widget.property("wheelGuarded"):
                continue
            widget.setProperty("wheelGuarded", True)
            widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # the wheel no longer grabs focus
            widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel and not watched.hasFocus():
            QApplication.sendEvent(self.scroll_area.viewport(), event)
            return True
        return False


def _bar(color):
    bar = QProgressBar()
    bar.setTextVisible(True)
    bar.setFixedHeight(20)
    bar.setStyleSheet(
        "QProgressBar { border: 1px solid #20372a; border-radius: 3px; background: #050806; "
        "color: #eef4ef; text-align: center; font-weight: 600; }"
        f"QProgressBar::chunk {{ background: {color}; }}"
    )
    return bar


class FichasView(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.admin = is_admin_role(main.user["role"])
        self.user_id = int(main.user["id"])
        self._sheets = []
        self._current = None
        self._version = None
        self._dirty = False
        self._loading = False
        self._item_names = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        toolbar = QHBoxLayout()
        self.buttons = {}
        for key, text, callback, gm_only in (
            ("refresh", "REFRESH", self.refresh, False),
            ("new", "NEW FICHA", self.new_sheet, False),
            ("principal", "★ PRINCIPAL", self.set_principal, False),
            ("delete", "DELETE", self.delete_sheet, False),
            ("requests", "📨 REQUESTS", self.open_requests, False),
            ("import", "IMPORT fichas.json", self.import_file, True),
            ("export", "EXPORT", self.export_file, True),
            ("link", "LINK DISCORD OWNERS", self.link_owners, True),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            if gm_only and not self.admin:
                button.hide()  # setVisible(True) here would flash it as a window
            toolbar.addWidget(button)
            self.buttons[key] = button
        toolbar.addStretch(1)
        layout.addLayout(toolbar)
        if not self.admin:
            self.buttons["new"].setText("NEW FICHA (ask the GM)")
            self.buttons["delete"].setText("DELETE (ask the GM)")
            self.buttons["requests"].setText("📨 MY REQUESTS")
        self.buttons["requests"].setToolTip("Changes to a ficha (attributes, powers, dice), new fichas and deleting "
                                            "one are requests: the GM accepts or denies them")
        self.link_status = QLabel("")
        self.link_status.setObjectName("muted")
        self.link_status.setWordWrap(True)
        layout.addWidget(self.link_status)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        self.sheet_list = QListWidget()
        self.sheet_list.setMinimumWidth(200)
        self.sheet_list.currentRowChanged.connect(self._row_changed)
        split.addWidget(self.sheet_list)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.detail = QWidget()
        detail = QVBoxLayout(self.detail)
        detail.setSpacing(10)
        head = QFrame()
        head.setObjectName("fichaCard")
        head_layout = QVBoxLayout(head)
        self.name_label = QLabel("Select a ficha")
        self.name_label.setObjectName("fichaName")
        self.owner_label = QLabel("")
        self.owner_label.setObjectName("muted")
        self.owner_label.setWordWrap(True)
        # Names come from players (the bot's !ficha criar): never as HTML.
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)
        self.owner_label.setTextFormat(Qt.TextFormat.PlainText)
        name_row = QHBoxLayout()
        name_row.addWidget(self.name_label, 1)
        # 10.22: how this ficha's pin looks on the battle map
        self.token_button = QPushButton("🖼 PIN PICTURE")
        self.token_button.setToolTip("The picture of this ficha's pin on the battle map: an icon, your profile "
                                     "picture or any picture")
        self.token_button.clicked.connect(self.pick_token)
        name_row.addWidget(self.token_button)
        head_layout.addLayout(name_row)
        head_layout.addWidget(self.owner_label)
        stats = QGridLayout()
        self.vida_bar = _bar("#45db88")
        self.fv_bar = _bar("#4aa3ff")
        for row, (label, bar, key) in enumerate((("❤ VIDA", self.vida_bar, "vida"),
                                                  ("💡 FORÇA DE VONTADE", self.fv_bar, "vontade"))):
            stats.addWidget(QLabel(label), row, 0)
            stats.addWidget(bar, row, 1)
            for column, delta in enumerate((-5, -1, 1, 5), start=2):
                button = QPushButton(f"{delta:+d}")
                button.setStyleSheet("QPushButton { padding: 3px 8px; }")
                button.clicked.connect(lambda _c=False, k=key, d=delta: self.adjust(k, d))
                stats.addWidget(button, row, column)
        stats.setColumnStretch(1, 1)
        head_layout.addLayout(stats)
        # 10.23: a change waiting for the GM (players).
        self.request_row = QWidget()
        request_layout = QHBoxLayout(self.request_row)
        request_layout.setContentsMargins(0, 4, 0, 0)
        self.request_label = QLabel("")
        self.request_label.setWordWrap(True)
        self.request_label.setTextFormat(Qt.TextFormat.PlainText)
        self.request_label.setStyleSheet("color: #ffd54a;")
        request_layout.addWidget(self.request_label, 1)
        self.request_cancel = QPushButton("TAKE BACK")
        self.request_cancel.setToolTip("Cancel this request (the ficha stays as it is)")
        self.request_cancel.clicked.connect(self.cancel_my_request)
        request_layout.addWidget(self.request_cancel)
        self.request_row.hide()
        head_layout.addWidget(self.request_row)
        detail.addWidget(head)
        # 10.23 (order.txt): why the numbers are what they are (perks, items, the GM, conditions).
        why = QFrame()
        why.setObjectName("fichaCard")
        why_layout = QVBoxLayout(why)
        why_head = QHBoxLayout()
        why_title = QLabel("📊 WHY THESE NUMBERS")
        why_title.setObjectName("fichaSection")
        why_head.addWidget(why_title)
        why_head.addStretch(1)
        self.why_toggle = QPushButton("SHOW")
        self.why_toggle.setCheckable(True)
        self.why_toggle.toggled.connect(self._toggle_why)
        why_head.addWidget(self.why_toggle)
        why_layout.addLayout(why_head)
        self.why_label = QLabel("")
        self.why_label.setWordWrap(True)
        self.why_label.setTextFormat(Qt.TextFormat.RichText)
        self.why_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.why_label.hide()
        why_layout.addWidget(self.why_label)
        detail.addWidget(why)

        attrs = QFrame()
        attrs.setObjectName("fichaCard")
        attrs_layout = QGridLayout(attrs)
        title = QLabel("ATRIBUTOS  ·  dados = (atributo + 1)d20")
        title.setObjectName("fichaSection")
        attrs_layout.addWidget(title, 0, 0, 1, 4)
        self.attr_spins, self.attr_modes, self.attr_roll = {}, {}, {}
        for row, attr in enumerate(ATTRIBUTES, start=1):
            attrs_layout.addWidget(QLabel(ATTRIBUTE_LABELS[attr]), row, 0)
            spin = QSpinBox()
            spin.setRange(0, DEFAULT_ATTRIBUTE_MAX)
            spin.setMaximumWidth(90)
            spin.valueChanged.connect(self._mark_dirty)
            attrs_layout.addWidget(spin, row, 1)
            mode = QComboBox()
            mode.addItems(MODES)
            mode.setToolTip("qualitativo = keeps the best die; quantitativo = adds them all")
            mode.currentIndexChanged.connect(self._mark_dirty)
            attrs_layout.addWidget(mode, row, 2)
            roll = QPushButton("ROLL")
            roll.clicked.connect(lambda _c=False, a=attr: self.roll(a))
            attrs_layout.addWidget(roll, row, 3)
            self.attr_spins[attr], self.attr_modes[attr], self.attr_roll[attr] = spin, mode, roll
        attrs_layout.addWidget(QLabel("MOVIMENTO"), len(ATTRIBUTES) + 1, 0)
        self.movement_spin = QSpinBox()
        self.movement_spin.setRange(-MAX_MOVEMENT, MAX_MOVEMENT_BONUS)
        self.movement_spin.setPrefix("bônus ")
        self.movement_spin.setMaximumWidth(120)
        self.movement_spin.setToolTip("GM only: blocks added to (or taken from) 3 + (VIGOR + TÉCNICA) / 2")
        self.movement_spin.valueChanged.connect(self._mark_dirty)
        attrs_layout.addWidget(self.movement_spin, len(ATTRIBUTES) + 1, 1)
        self.movement_label = QLabel("")
        self.movement_label.setObjectName("muted")
        attrs_layout.addWidget(self.movement_label, len(ATTRIBUTES) + 1, 2, 1, 3)
        # RESISTÊNCIA of the items (armour, shield ...): the GM sets it; each
        # hit of that type loses this much after the reaction.
        attrs_layout.addWidget(QLabel("RESISTÊNCIA"), len(ATTRIBUTES) + 2, 0)
        resist_row = QHBoxLayout()
        resist_row.setSpacing(4)
        self.resist_spins = {}
        for kind in RESISTANCE_TYPES:
            spin = QSpinBox()
            spin.setRange(0, MAX_RESISTANCE)
            spin.setPrefix(f"{RESISTANCE_LABELS[kind]} ")
            spin.setToolTip(f"GM only: the items' resistance to {RESISTANCE_LABELS[kind]} hits — taken off "
                            "each hit after the reaction (a hit still does at least 1)")
            spin.valueChanged.connect(self._mark_dirty)
            resist_row.addWidget(spin)
            self.resist_spins[kind] = spin
        resist_row.addStretch(1)
        attrs_layout.addLayout(resist_row, len(ATTRIBUTES) + 2, 1, 1, 4)
        self.limit_label = QLabel("")
        self.limit_label.setObjectName("muted")
        self.limit_label.setWordWrap(True)
        attrs_layout.addWidget(self.limit_label, len(ATTRIBUTES) + 3, 0, 1, 5)
        attrs_layout.setColumnStretch(4, 1)
        detail.addWidget(attrs)

        powers = QFrame()
        powers.setObjectName("fichaCard")
        powers_layout = QGridLayout(powers)
        self.powers_title = QLabel("PODERES")
        self.powers_title.setObjectName("fichaSection")
        powers_layout.addWidget(self.powers_title, 0, 0, 1, 4)
        self.power_spins = {}
        for index, power in enumerate(POWERS):
            powers_layout.addWidget(QLabel(POWER_LABELS[power]), 1 + index // 2, (index % 2) * 2)
            spin = QSpinBox()
            spin.setRange(0, 3)
            spin.setMaximumWidth(90)
            spin.valueChanged.connect(self._mark_dirty)
            spin.valueChanged.connect(self._update_power_title)
            powers_layout.addWidget(spin, 1 + index // 2, (index % 2) * 2 + 1)
            self.power_spins[power] = spin
        powers_layout.setColumnStretch(4, 1)
        detail.addWidget(powers)

        gear = QFrame()
        gear.setObjectName("fichaCard")
        gear_layout = QGridLayout(gear)
        gear_title = QLabel("EQUIPAMENTOS  ·  equip from the INVENTÁRIO below" if not self.admin else
                            "EQUIPAMENTOS  ·  the INVENTÁRIO below equips items; the GM may also type here")
        gear_title.setObjectName("fichaSection")
        gear_layout.addWidget(gear_title, 0, 0, 1, 4)
        self.slot_boxes = {}
        slots = list(EQUIPMENT_SLOTS) + ["apetrecho1", "apetrecho2"]
        for index, slot in enumerate(slots):
            label = SLOT_LABELS.get(slot, "Apetrecho " + slot[-1])
            gear_layout.addWidget(QLabel(label), 1 + index // 2, (index % 2) * 2)
            box = QComboBox()
            box.setEditable(True)
            box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            box.lineEdit().setPlaceholderText("vazio")
            box.editTextChanged.connect(self._mark_dirty)
            gear_layout.addWidget(box, 1 + index // 2, (index % 2) * 2 + 1)
            self.slot_boxes[slot] = box
        gear_layout.setColumnStretch(1, 1)
        gear_layout.setColumnStretch(3, 1)
        detail.addWidget(gear)
        self.inventory_panel = InventoryPanel(self)
        detail.addWidget(self.inventory_panel)

        dice = QFrame()
        dice.setObjectName("fichaCard")
        dice_layout = QVBoxLayout(dice)
        dice_title = QLabel("DADOS CUSTOM  ·  ex: 2d3, 5d3+5, 1d2+VIGOR, NÚCLEOd4, 1d6+MENTE/2 (!dados add)")
        dice_title.setObjectName("fichaSection")
        dice_layout.addWidget(dice_title)
        dice_hint = QLabel(
            "Each die reads attack first, then damage: TYPE (FÍSICO, ARMA or PODER; power and weapon research "
            "use it), ACERTO (the roll to hit, default 1d20; use the attack's attribute: a punch 1d20+VIGOR, a "
            "power 1d20+NÚCLEO, a gun 1d20+TÉCNICA; the one hit may dodge, block or counter against it), then "
            "DANO (the damage roll; a negative one like -1d4 heals). ATTACK (optional): click it to make the die "
            "an ability aimed on the battle map (projectile, beam, cone, ground area, chain, placement; range, "
            "trajectory, area, collision, how long it stays) and try it on the practice map. COST (optional): "
            "3, 1d4 or 1+MENTE/2 of FORÇA DE VONTADE paid each time it is used in a battle, or several parts "
            "naming what they take: 2d3 VIDA, 1d3 FV, 3d3+VIGOR FV. Attribute names "
            "(VIGOR, TÉCNICA, MENTE, NÚCLEO) in any formula become this ficha's values: 1d2+VIGOR with VIGOR 3 "
            "rolls 1d2+3."
        )
        dice_hint.setObjectName("muted")
        dice_hint.setWordWrap(True)
        dice_hint.hide()                    # 10.23: the players know the rules: it is the title's tooltip now
        dice_title.setToolTip(dice_hint.text())
        dice_layout.addWidget(dice_hint)
        self.dice_table = QTableWidget(0, 9)
        self.dice_table.setHorizontalHeaderLabels(["NAME", "DANO", "MODE", "ATTACK", "COST", "ACERTO", "TYPE",
                                                   "ON HIT", "HITS YOU"])
        self.dice_table.verticalHeader().hide()
        self.dice_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        # Attack first, then damage: NAME, TYPE, ACERTO, DANO, MODE, ATTACK, FV COST, ON HIT
        # (only the visual order; the columns keep their numbers in the code).
        header = self.dice_table.horizontalHeader()
        for position, column in enumerate((0, 6, 5, 1, 2, 3, 4, 7, 8)):
            header.moveSection(header.visualIndex(column), position)
        self.dice_table.setMinimumHeight(110)
        self.dice_table.itemChanged.connect(self._mark_dirty)
        dice_layout.addWidget(self.dice_table)
        dice_buttons = QHBoxLayout()
        for text, callback in (("+ ADD DIE", self.add_die), ("REMOVE", self.remove_die),
                               ("ROLL SELECTED", self.roll_selected_die)):
            button = QPushButton(text)
            button.clicked.connect(callback)
            dice_buttons.addWidget(button)
        dice_layout.addLayout(dice_buttons)
        detail.addWidget(dice)

        footer = QHBoxLayout()
        self.save_button = QPushButton("SAVE CHANGES" if self.admin else "📨 SEND TO THE GM")
        if not self.admin:
            self.save_button.setToolTip("Your changes go to the GM as a request: the ficha changes when they accept")
        self.save_button.clicked.connect(self.save)
        footer.addWidget(self.save_button)
        self.dirty_label = QLabel("")
        self.dirty_label.setObjectName("muted")
        footer.addWidget(self.dirty_label, 1)
        detail.addLayout(footer)
        self.roll_result = QLabel("")
        self.roll_result.setObjectName("rollResult")
        self.roll_result.setWordWrap(True)
        self.roll_result.hide()
        detail.addWidget(self.roll_result)
        detail.addStretch(1)
        scroll.setWidget(self.detail)
        self.wheel_guard = WheelGuard(scroll)
        self.wheel_guard.guard(self.detail)
        split.addWidget(scroll)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        layout.addWidget(split, 1)
        self.detail.setEnabled(False)

        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self._poll)

    # --------------------------------------------------------------- data
    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self, quiet=False):
        main = self.main

        def load():
            items = [str(row["name"]) for row in main.operations.arsenal_items()]
            me = main.db.connect
            with me() as con:
                row = con.execute("SELECT discord_id FROM users WHERE id=?", (self.user_id,)).fetchone()
            return (main.sheets.list_sheets(self.user_id), main.sheets.sheets_version(), items,
                    (row["discord_id"] if row else None), main.sheets.attribute_limit())

        main._run(load, self._show, "LOADING FICHAS", quiet=quiet, queue=True if quiet else None)

    def _show(self, result):
        sheets, version, items, discord_id = result[:4]
        if len(result) > 4:
            self._attribute_limit = int(result[4])
        self._sheets, self._version, self._item_names = list(sheets), version, items
        if discord_id:
            self.link_status.setText("")
            self.link_status.hide()          # 10.23: nothing to do: no line about it
        else:
            self.link_status.show()
            self.link_status.setText(
                "Your Discord is not linked yet: PREFERENCES > LINK DISCORD gives you a code to type on "
                "Discord (!vincular) - then your fichas show up here." if not self.admin else
                "GM: you see every ficha. Link your own Discord ID in PREFERENCES, and players' "
                "Discord owners with LINK DISCORD OWNERS.")
        selected = self._current["id"] if self._current else None
        self.sheet_list.blockSignals(True)
        self.sheet_list.clear()
        for sheet in self._sheets:
            data = sheet["data"]
            star = " ★" if data.get("principal") else ""
            owner = f"  //  {sheet.get('owner_name')}" if self.admin and sheet.get("owner_name") else ""
            entry = QListWidgetItem(
                f"{sheet['name']}{star}{owner}\n   ❤ {data['vida_atual']}/{data['vida']}   "
                f"💡 {data['forca_vontade_atual']}/{data['forca_vontade']}"
            )
            entry.setData(Qt.ItemDataRole.UserRole, sheet["id"])
            if data["vida_atual"] <= 0:
                entry.setForeground(QColor("#ff6b6b"))
            self.sheet_list.addItem(entry)
        self.sheet_list.blockSignals(False)
        index = next((i for i, s in enumerate(self._sheets) if s["id"] == selected), 0 if self._sheets else -1)
        # Unsaved edits on the same ficha stay: +1 VIDA (or any reload) used
        # to refill the whole editor and silently drop them.
        keep_edits = (self._dirty and self._current is not None and 0 <= index < len(self._sheets)
                      and self._sheets[index]["id"] == self._current["id"])
        self.sheet_list.blockSignals(True)
        self.sheet_list.setCurrentRow(index)
        self.sheet_list.blockSignals(False)
        if keep_edits:
            self._current = self._sheets[index]
            self._fill_vitals(self._current)
        else:
            self._row_changed(index, force=True)

    def _poll(self):
        main = self.main
        lane = getattr(main, "_poll_lane", lambda: False)()
        if (getattr(main.auth, "busy", False) and not lane) or not getattr(main.auth, "sessionActive", False):
            return

        def checked(version):
            if version != self._version:
                if self._dirty:
                    self.dirty_label.setText("This ficha changed elsewhere (Discord?). Save or REFRESH.")
                else:
                    self.refresh(quiet=True)

        if lane:      # 10.24.1: on the refresh lane, so it never holds up a click
            main._poll("fichas-version", main.sheets.sheets_version, checked, "CHECKING FICHAS")
        else:
            main._run(main.sheets.sheets_version, checked, "CHECKING FICHAS", quiet=True)

    def _row_changed(self, row, force=False):
        if row < 0 or row >= len(self._sheets):
            self._current = None
            self.detail.setEnabled(False)
            self.name_label.setText("No fichas yet" if not self._sheets else "Select a ficha")
            return
        sheet = self._sheets[row]
        if not force and self._dirty and self._current and self._current["id"] != sheet["id"]:
            if QMessageBox.question(self, "Fichas", "Discard unsaved changes?") != QMessageBox.StandardButton.Yes:
                return
        self._current = sheet
        self._fill(sheet)

    def _fill(self, sheet):
        self._loading = True
        data = sheet["data"]
        self.detail.setEnabled(bool(sheet.get("editable", True)))
        self.name_label.setText(sheet["name"] + (" ★" if data.get("principal") else ""))
        owner = sheet.get("owner_discord_id") or "no Discord owner"
        who = f" ({sheet['owner_name']})" if sheet.get("owner_name") else ""
        changed = str(sheet.get("updated_by") or "").replace("APP:", "LSH app // ")
        self.owner_label.setText(f"Discord owner: {owner}{who}   ·   last change: {changed or '-'}")
        self._fill_vitals(sheet)
        self._load_extras(sheet["id"])
        self._rules = self._rules_of(sheet)
        caps = self._rules["attribute_caps"]
        for attr in ATTRIBUTES:
            # A value from before the limit stays visible (it may go down).
            self.attr_spins[attr].setRange(0, max(int(caps[attr]), int(data["atributos"][attr])))
            self.attr_spins[attr].setToolTip(f"0 to {caps[attr]} (the GM's attribute limit)")
            self.attr_spins[attr].setValue(int(data["atributos"][attr]))
            self.attr_modes[attr].setCurrentText(data["dados"][attr].get("modo", "qualitativo"))
            self.attr_roll[attr].setText(f"ROLL {data['dados'][attr].get('expr') or ''}".strip())
        per_power = int(self._rules["power_per_type"])
        for power in POWERS:
            self.power_spins[power].setRange(0, max(per_power, int(data["poderes"][power])))
            self.power_spins[power].setValue(int(data["poderes"][power]))
        research = str(self._rules.get("research") or "")
        self.limit_label.setText(
            "Limite: " + " · ".join(f"{ATTRIBUTE_LABELS[a]} {caps[a]}" for a in ATTRIBUTES)
            + "  (o mestre muda o limite; pesquisas aumentam o de um personagem)"
            + (f"\nPESQUISA (ficha principal): {research}" if research else ""))
        equipment = data["equipamentos"]
        values = {slot: equipment.get(slot) or "" for slot in EQUIPMENT_SLOTS}
        extras = list(equipment.get("apetrechos") or []) + ["", ""]
        values["apetrecho1"], values["apetrecho2"] = extras[0], extras[1]
        for slot, box in self.slot_boxes.items():
            box.clear()
            box.addItem("")
            box.addItems(self._item_names)
            box.setEditText(str(values[slot] or ""))
            box.setEnabled(self.admin)        # 10.22: players equip from the INVENTÁRIO
            box.setToolTip("" if self.admin else "Equip from the INVENTÁRIO below (only what this ficha has)")
        self.movement_spin.setValue(int(data.get("movimento_bonus", 0)))
        self.movement_spin.setEnabled(self.admin)
        for kind, spin in self.resist_spins.items():
            spin.setValue(int((data.get("resistencia") or {}).get(kind) or 0))
            spin.setEnabled(self.admin)
        self.dice_table.setRowCount(0)
        for name, spec in data["dados"]["custom"].items():
            if isinstance(spec, dict) and (spec.get("item") or spec.get("padrao")):
                continue                      # an equipped item's attack: the INVENTÁRIO keeps it
            self._add_die_row(name, spec.get("expr", ""), spec.get("modo", "quantitativo"), spec.get("ataque"),
                              spec.get("custo_fv", ""), spec.get("acerto", ""), spec.get("categoria", "fisico"),
                              spec.get("condicao"), spec.get("si_mesmo", ""))
        self._update_power_title()
        self.inventory_panel.set_sheet(sheet["id"])
        self.token_button.setEnabled(bool(sheet.get("editable", True)))
        self._loading = False
        self._set_dirty(False)

    def _fill_vitals(self, sheet):
        data = sheet["data"]
        self.vida_bar.setRange(0, max(1, data["vida"]))
        self.vida_bar.setValue(max(0, min(data["vida"], data["vida_atual"])))
        self.vida_bar.setFormat(f"{data['vida_atual']} / {data['vida']}")
        self.fv_bar.setRange(0, max(1, data["forca_vontade"]))
        self.fv_bar.setValue(max(0, min(data["forca_vontade"], data["forca_vontade_atual"])))
        self.fv_bar.setFormat(f"{data['forca_vontade_atual']} / {data['forca_vontade']}")

    def _add_die_row(self, name="", expr="", modo="quantitativo", attack=None, fv_cost="", acerto="",
                     category="fisico", on_hit=None, self_hit=""):
        row = self.dice_table.rowCount()
        self.dice_table.insertRow(row)
        self.dice_table.setItem(row, 0, QTableWidgetItem(name))
        self.dice_table.setItem(row, 1, QTableWidgetItem(expr))
        mode = QComboBox()
        mode.addItems(MODES)
        mode.setCurrentText(modo if modo in MODES else "quantitativo")
        mode.currentIndexChanged.connect(self._mark_dirty)
        self.dice_table.setCellWidget(row, 2, mode)
        button = QPushButton()
        button.attack_spec = clean_attack(attack)
        self._show_attack_button(button)
        button.clicked.connect(lambda _c=False, b=button: self._edit_attack(b))
        self.dice_table.setCellWidget(row, 3, button)
        cost = QTableWidgetItem(str(fv_cost or ""))
        cost.setToolTip("Paid each time this die is used in a battle: a number (3) or dice (1d4) of FV,\n"
                        "or parts that say what they take: 2d3 VIDA, 1d3 FV, 3d3+VIGOR FV. Empty = free.")
        self.dice_table.setItem(row, 4, cost)
        hit = QTableWidgetItem(str(acerto or DEFAULT_ACERTO))
        hit.setToolTip("ACERTO: the roll to hit (1d20+VIGOR, 1d20+NÚCLEO...). The one hit reacts against it.")
        self.dice_table.setItem(row, 5, hit)
        kind = QComboBox()
        for key, label in ATTACK_CATEGORIES.items():
            kind.addItem(label, key)
        kind.setCurrentIndex(max(0, kind.findData(category if category in ATTACK_CATEGORIES else "fisico")))
        kind.setToolTip("FÍSICO (punch, kick), ARMA (Arsenal) or PODER: research bonuses use it")
        kind.currentIndexChanged.connect(self._mark_dirty)
        self.dice_table.setCellWidget(row, 6, kind)
        try:
            shown = on_hit_text(clean_on_hit(on_hit))
        except ValueError:
            shown = ""
        condition = QTableWidgetItem(shown)
        condition.setToolTip("ON HIT: the condition this die puts on whoever it hits, and for how many rounds "
                             "(ENVENENADO 2, QUEIMANDO 1...). The app remembers who caused it: Contágio and "
                             "Necrose use that. Empty = none.")
        self.dice_table.setItem(row, 7, condition)
        # 10.23: unstable powers: the attack may hit (or heal) whoever uses it.
        backfire = QComboBox()
        for key, label in SELF_HIT.items():
            backfire.addItem(label, key)
            backfire.setItemData(backfire.count() - 1, SELF_HIT_HELP[key], Qt.ItemDataRole.ToolTipRole)
        try:
            backfire.setCurrentIndex(max(0, backfire.findData(clean_self_hit(self_hit))))
        except ValueError:
            backfire.setCurrentIndex(0)
        backfire.setToolTip("Does it hit YOU too? — never; IN ITS AREA: when you stand in its area; ALWAYS: every "
                            "time you use it (its DANO rolled again for you; a negative DANO heals you)")
        backfire.currentIndexChanged.connect(self._mark_dirty)
        self.dice_table.setCellWidget(row, 8, backfire)
        guard = getattr(self, "wheel_guard", None)
        if guard is not None:
            guard.guard(mode)
            guard.guard(kind)
            guard.guard(backfire)

    @staticmethod
    def _show_attack_button(button):
        text = attack_text(button.attack_spec)
        button.setText(f"⌖ {text}" if text else "— (not an attack)")
        button.setToolTip(("Attack: " + text if text else "Not an attack") + " — click to edit")

    def _edit_attack(self, button):
        row = next((r for r in range(self.dice_table.rowCount()) if self.dice_table.cellWidget(r, 3) is button), -1)
        item = self.dice_table.item(row, 0) if row >= 0 else None
        dialog = AttackDialog(self, button.attack_spec, item.text() if item else "")
        if dialog.exec() == QDialog.DialogCode.Accepted:
            spec = dialog.spec()
            if spec != button.attack_spec:
                button.attack_spec = spec
                self._show_attack_button(button)
                self._mark_dirty()

    @staticmethod
    def _rules_of(sheet):
        rules = sheet.get("rules")
        return rules if isinstance(rules, dict) else ficha_rules(normalize_ficha(sheet.get("data") or {}))

    def _update_power_title(self, *_args):
        rules = getattr(self, "_rules", None) or ficha_rules({})
        points = int(rules["power_points"])
        # Raising NÚCLEO earns points on save (each rise counts).
        data = (self._current or {}).get("data") or {}
        attributes = data.get("atributos") if isinstance(data.get("atributos"), dict) else {}
        try:
            ceiling = int(data.get("nucleo_visto", attributes.get("nucleo", 0)) or 0)
        except (TypeError, ValueError):
            ceiling = 0
        gained = max(0, self.attr_spins["nucleo"].value() - ceiling)
        points = max(points, min(int(rules["power_total_cap"]), points + gained))
        used = sum(spin.value() for spin in self.power_spins.values())
        color = "#ff6b6b" if used > points else ""
        self.powers_title.setText(
            f"PODERES  ·  {points - used} of {points} pontos left  ·  max {rules['power_total_cap']}, "
            f"{rules['power_per_type']} per power")
        self.powers_title.setToolTip("NÚCLEO going up gives pontos de poder; going down never takes them away.")
        self.powers_title.setStyleSheet(f"color: {color};" if color else "")
        values = {attr: spin.value() for attr, spin in self.attr_spins.items()}
        bonus = self.movement_spin.value()
        total = max(0, min(MAX_MOVEMENT, base_movement(values) + bonus))
        self.movement_label.setText(
            f"= {total} blocos por turno  (3 + (VIGOR + TÉCNICA) / 2" + (f" {bonus:+d}" if bonus else "") + ")")

    def _mark_dirty(self, *_args):
        if not self._loading:
            self._set_dirty(True)
            self._update_power_title()

    def _set_dirty(self, dirty):
        self._dirty = dirty
        self.save_button.setEnabled(dirty)
        self.dirty_label.setText("Unsaved changes" if dirty else "")

    # ------------------------------------------------------------ actions
    def _collect(self):
        attributes = {attr: spin.value() for attr, spin in self.attr_spins.items()}
        modes = {attr: box.currentText() for attr, box in self.attr_modes.items()}
        powers = {power: spin.value() for power, spin in self.power_spins.items()}
        equipment = {slot: self.slot_boxes[slot].currentText().strip() for slot in EQUIPMENT_SLOTS}
        equipment["apetrechos"] = [
            text for text in (self.slot_boxes["apetrecho1"].currentText().strip(),
                              self.slot_boxes["apetrecho2"].currentText().strip()) if text
        ]
        custom = {}
        for row in range(self.dice_table.rowCount()):
            name = (self.dice_table.item(row, 0).text() if self.dice_table.item(row, 0) else "").strip()
            expr = (self.dice_table.item(row, 1).text() if self.dice_table.item(row, 1) else "").strip()
            mode = self.dice_table.cellWidget(row, 2)
            if name and expr:
                custom[name] = {"expr": expr, "modo": mode.currentText() if mode else "quantitativo"}
                button = self.dice_table.cellWidget(row, 3)
                spec = getattr(button, "attack_spec", None)
                if spec:
                    custom[name]["ataque"] = dict(spec)
                cost_item = self.dice_table.item(row, 4)
                cost_text = cost_item.text().strip() if cost_item else ""
                if cost_text:
                    try:
                        custom[name]["custo_fv"] = clean_fv_cost(cost_text)
                    except ValueError as exc:
                        raise ValueError(f"{name}: {exc}") from exc
                hit_item = self.dice_table.item(row, 5)
                hit_text = hit_item.text().strip() if hit_item else ""
                if hit_text:
                    try:
                        hit_text = clean_acerto(hit_text)
                    except ValueError as exc:
                        raise ValueError(f"{name} ACERTO: {exc}") from exc
                    if hit_text != DEFAULT_ACERTO:            # 1d20 is the default: not stored
                        custom[name]["acerto"] = hit_text
                kind = self.dice_table.cellWidget(row, 6)
                if kind is not None and kind.currentData() not in (None, "fisico"):
                    custom[name]["categoria"] = kind.currentData()
                on_hit_item = self.dice_table.item(row, 7)
                try:
                    on_hit = clean_on_hit(on_hit_item.text() if on_hit_item else "")
                except ValueError as exc:
                    raise ValueError(f"{name} {exc}") from exc
                if on_hit:
                    custom[name]["condicao"] = on_hit
                backfire = self.dice_table.cellWidget(row, 8)
                if backfire is not None and backfire.currentData():
                    custom[name]["si_mesmo"] = backfire.currentData()
        return attributes, modes, powers, equipment, custom

    def save(self):
        if not self._current:
            return
        sheet_id = self._current["id"]
        try:
            attributes, modes, powers, equipment, custom = self._collect()
        except ValueError as exc:
            QMessageBox.warning(self, "Ficha", str(exc))
            return
        bonus = self.movement_spin.value() if self.admin else None
        resistance = {kind: spin.value() for kind, spin in self.resist_spins.items()} if self.admin else None
        if not self.admin:
            equipment = None                  # (the INVENTÁRIO equips; 10.22)
        self.main._run(
            lambda: self.main.sheets.update_sheet(
                sheet_id, self.user_id, attributes=attributes, powers=powers, equipment=equipment,
                custom_dice=custom, modes=modes, movement_bonus=bonus, resistance=resistance),
            self._saved, "SAVING FICHA" if self.admin else "SENDING TO THE GM",
        )

    def _saved(self, result):
        self._set_dirty(False)
        if isinstance(result, dict):
            # 10.23: a player's change is a request: the ficha stays as it is until the GM accepts.
            if result.get("pending"):
                self.main.app_status_bar.showMessage(f"📨 SENT TO THE GM // {result.get('summary')}", 8000)
            else:
                self.main.app_status_bar.showMessage("Nothing changed", 4000)
        self.refresh()

    # ------------------------------------------------- 10.23: requests, why
    def _load_extras(self, sheet_id):
        """The ficha's request waiting for the GM, and WHY THESE NUMBERS."""
        main = self.main

        def load():
            requests = main.sheets.sheet_requests(self.user_id, history=0)
            explained = main.sheets.explain(sheet_id, self.user_id)
            waiting = main.sheets.requests_waiting() if self.admin else 0
            return requests, explained, waiting

        main._run(load, lambda result: self._show_extras(sheet_id, *result), "LOADING FICHA DETAILS", quiet=True,
                  queue=True)

    def _show_extras(self, sheet_id, requests, explained, waiting):
        if not self._current or self._current["id"] != sheet_id:
            return
        self.buttons["requests"].setText(f"📨 REQUESTS ({waiting})" if self.admin and waiting else
                                         "📨 REQUESTS" if self.admin else "📨 MY REQUESTS")
        mine = [request for request in requests.get("pending") or []
                if request.get("sheet_id") == sheet_id and int(request["requester_id"]) == self.user_id]
        self._my_request = mine[-1] if mine else None
        if self._my_request:
            self.request_label.setText(f"⏳ Waiting for the GM: {self._my_request['summary']}")
            self.request_row.show()
        else:
            self.request_row.hide()
        self.why_label.setText(why_html(explained))

    def _toggle_why(self, shown):
        self.why_label.setVisible(shown)
        self.why_toggle.setText("HIDE" if shown else "SHOW")

    def cancel_my_request(self):
        request = getattr(self, "_my_request", None)
        if not request:
            return
        self.main._run(lambda: self.main.sheets.cancel_request(request["id"], self.user_id),
                       lambda _r: self.refresh(quiet=True), "TAKING THE REQUEST BACK")

    def open_requests(self):
        dialog = SheetRequestsDialog(self, self.main, self.admin)
        dialog.exec()
        self.refresh(quiet=True)

    def pick_token(self):
        """10.22: PIN PICTURE of the selected ficha."""
        if not self._current:
            return
        sheet = self._current
        main = self.main
        profile = None
        try:
            profile = main._avatars.image(int(main.user["id"]))
        except Exception:                    # (no picture cache / no picture)
            profile = None
        dialog = TokenPickerDialog(self, sheet["name"], profile)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.result_b64 is None:
            return
        image = dialog.result_b64
        main._run(lambda: main.sheets.set_token(sheet["id"], self.user_id, image),
                  lambda _r: main.app_status_bar.showMessage(
                      "PIN PICTURE saved // it shows on the battle map" if image else
                      "PIN PICTURE removed // the pin shows the initials", 6000), "SAVING PIN PICTURE")

    def adjust(self, key, delta):
        if not self._current:
            return
        sheet_id = self._current["id"]
        vida, vontade = (delta, 0) if key == "vida" else (0, delta)
        # Every press counts (one sent while the last is on its way used to be dropped).
        run = getattr(self.main, "_run_step", self.main._run)
        run(
            lambda: self.main.sheets.adjust_stats(sheet_id, self.user_id, vida=vida, vontade=vontade),
            lambda _r: self.refresh(quiet=True), "UPDATING FICHA",
        )

    def roll(self, key):
        if not self._current:
            return
        if self._dirty:
            self.dirty_label.setText("Rolling the SAVED values: save first to roll your edits.")
        sheet_id = self._current["id"]
        main = self.main

        def do_roll():
            result = main.sheets.roll(sheet_id, key, self.user_id)
            main.battle.queue_general_roll(result)
            return result

        def shown(result):
            details = html.escape(", ".join(str(item) for item in result["details"]))
            self.roll_result.setText(
                f"🎲 {html.escape(result['name'])} — {html.escape(str(result['label']))} "
                f"({html.escape(str(result['expr']))}, {html.escape(str(result['modo']))}): "
                f"{details} → <b>{result['total']}</b>")
            self.roll_result.setTextFormat(Qt.TextFormat.RichText)
            self.roll_result.show()
            main._post_battle_events()

        main._run(do_roll, shown, "ROLLING")

    def add_die(self):
        self._add_die_row("novo_dado", "1d6", "quantitativo")
        self._mark_dirty()

    def remove_die(self):
        row = self.dice_table.currentRow()
        if row >= 0:
            self.dice_table.removeRow(row)
            self._mark_dirty()

    def roll_selected_die(self):
        row = self.dice_table.currentRow()
        item = self.dice_table.item(row, 0) if row >= 0 else None
        if item and item.text().strip():
            self.roll(item.text().strip().replace(" ", "_"))

    def new_sheet(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("New ficha (!ficha criar)")
        form = QFormLayout(dialog)
        name = QLineEdit()
        name.setPlaceholderText("one word, like on Discord")
        spins = {}
        limit = int(getattr(self, "_attribute_limit", DEFAULT_ATTRIBUTE_MAX))
        for attr in ATTRIBUTES:
            spin = QSpinBox()
            spin.setRange(0, limit)
            spins[attr] = spin
        owner = QLineEdit()
        owner.setPlaceholderText("Discord user id (blank = yours / NPC)")
        form.addRow("Name", name)
        for attr in ATTRIBUTES:
            form.addRow(ATTRIBUTE_LABELS[attr], spins[attr])
        if self.admin:
            form.addRow("Owner", owner)
        note = QLabel(f"Atributos de 0 a {limit} · VIDA = 10 + 10 × VIGOR · FV = 10 + 10 × MENTE\n"
                      "MOVIMENTO = 3 + (VIGOR + TÉCNICA) / 2 · NÚCLEO dá os pontos de poder")
        note.setObjectName("muted")
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = [spins[attr].value() for attr in ATTRIBUTES]
        owner_id = owner.text().strip() or None
        self.main._run(
            lambda: self.main.sheets.create_sheet(name.text(), *values, self.user_id, owner_discord_id=owner_id),
            self._saved, "CREATING FICHA" if self.admin else "SENDING TO THE GM",
        )

    def set_principal(self):
        if self._current:
            sheet_id = self._current["id"]
            self.main._run(lambda: self.main.sheets.set_principal(sheet_id, self.user_id),
                           lambda _r: self.refresh(), "SETTING PRINCIPAL")

    def delete_sheet(self):
        if not self._current:
            return
        question = (f"Delete {self._current['name']}? Discord loses it too." if self.admin else
                    f"Ask the GM to delete {self._current['name']}?")
        if QMessageBox.question(self, "Delete ficha", question) != QMessageBox.StandardButton.Yes:
            return
        sheet_id = self._current["id"]
        if self.admin:
            self._current = None
        self.main._run(lambda: self.main.sheets.delete_sheet(sheet_id, self.user_id),
                       self._saved, "DELETING FICHA" if self.admin else "SENDING TO THE GM")

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import the bot's fichas.json", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as handle:
                fichas = json.load(handle)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Import", f"Could not read that file: {exc}")
            return
        overwrite = QMessageBox.question(
            self, "Import", "Overwrite fichas that already exist with the file's version?\n"
            "(No = only add the new ones)",
        ) == QMessageBox.StandardButton.Yes

        def done(result):
            added, updated, skipped = result
            QMessageBox.information(self, "Import", f"Added {added}, updated {updated}, skipped {skipped}.")
            self.refresh()

        self.main._run(lambda: self.main.sheets.import_fichas(fichas, self.user_id, overwrite), done,
                       "IMPORTING FICHAS")

    def export_file(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export fichas (bot format)", "fichas.json", "JSON (*.json)")
        if not path:
            return

        def done(fichas):
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(fichas, handle, indent=4, ensure_ascii=False)
            self.main.app_status_bar.showMessage(f"Exported {len(fichas)} fichas", 6000)

        self.main._run(lambda: self.main.sheets.export_fichas(self.user_id), done, "EXPORTING FICHAS")

    def link_owners(self):
        main = self.main
        main._run(lambda: (main.sheets.discord_owners(self.user_id), main.operations.list_users()),
                  self._link_dialog, "LOADING DISCORD OWNERS")

    def _link_dialog(self, result):
        owners, users = result
        users = [dict(user) for user in users if user["active"]]
        dialog = QDialog(self)
        dialog.setWindowTitle("Link Discord owners to LSH accounts")
        form = QFormLayout(dialog)
        note = QLabel("Each Discord user who owns fichas can be linked to an LSH account. Then the "
                      "player sees their fichas here, gets pinged on their turn and can roll on Discord.")
        note.setWordWrap(True)
        form.addRow(note)
        boxes = {}
        for owner in owners:
            box = QComboBox()
            box.addItem("(not linked)", None)
            for user in users:
                box.addItem(f"{user['display_name']} ({user['username']})", int(user["id"]))
            if owner["user"]:
                box.setCurrentIndex(max(0, box.findData(int(owner["user"]["id"]))))
            form.addRow(f"{owner['discord_id']}\n{', '.join(owner['sheets'])}", box)
            boxes[owner["discord_id"]] = (box, owner["user"])
        if not owners:
            form.addRow(QLabel("No fichas have a Discord owner yet."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        picked = [box.currentData() for box, _linked in boxes.values() if box.currentData() is not None]
        if len(picked) != len(set(picked)):
            QMessageBox.warning(self, "Link Discord owners",
                                "One LSH account can be linked to only one Discord user. Nothing was saved.")
            return
        unlinks, links = [], []
        for discord_id, (box, linked) in boxes.items():
            chosen = box.currentData()
            before = int(linked["id"]) if linked else None
            if chosen == before:
                continue
            if before is not None:
                unlinks.append((before, ""))
            if chosen is not None:
                links.append((chosen, discord_id))
        # Unlink first: swapping two players' links used to clear one of them.
        changes = unlinks + links

        def apply():
            for user_id, discord_id in changes:
                self.main.sheets.set_discord_id(user_id, discord_id, self.user_id)
            return len(changes)

        self.main._run(apply, lambda _n: self.refresh(), "LINKING DISCORD")


def why_html(explained):
    """WHY THESE NUMBERS as rich text (``SheetService.explain``)."""
    if not explained:
        return ""
    esc = html.escape
    lines = []
    for row in explained.get("rows") or []:
        total = f" <b>{esc(str(row['total']))}</b>" if row.get("total") not in ("", None) else ""
        lines.append(f"<b>{esc(row['what'])}</b>{total} = " + "  ".join(
            f"<span style='color:#91a99b'>{esc(part)}</span>" if index == 0 else esc(part)
            for index, part in enumerate(row.get("parts") or [])))
    if explained.get("punch"):
        lines.append(esc(explained["punch"]))
    if explained.get("perks"):
        lines.append("<br><b>🔬 PERKS</b>")
        lines += [f"• <b>{esc(name)}</b> — {esc(text)}" for name, text in explained["perks"]]
    elif not explained.get("research"):
        lines.append("<br><span style='color:#91a99b'>🔬 Research perks count on the main ficha (★) only.</span>")
    if explained.get("items"):
        lines.append("<br><b>🎒 EQUIPPED</b>")
        lines += [f"• <b>{esc(name)}</b> — {esc(text)}" for name, text in explained["items"]]
    if explained.get("conditions"):
        lines.append("<br><b>⚔ IN THE BATTLE NOW</b>")
        lines += [f"• <span style='color:#ffb36b'>{esc(text)}</span>" for text in explained["conditions"]]
    return "<br>".join(lines)


def _local_time(text):
    """'2026-11-25T14:26:00+00:00' -> '25/11 11:26' (this PC's time)."""
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(text)).astimezone().strftime("%d/%m %H:%M")
    except (TypeError, ValueError):
        return str(text or "")[:16].replace("T", " ")


class SheetRequestsDialog(QDialog):
    """10.23: the GM's ficha requests (ACCEPT / DENY); a player's own."""

    def __init__(self, parent, main, admin):
        super().__init__(parent)
        self.main = main
        self.admin = admin
        self.user_id = int(main.user["id"])
        self.setWindowTitle("Ficha requests" if admin else "My ficha requests")
        self.resize(860, 520)
        layout = QVBoxLayout(self)
        self.title = QLabel("WAITING")
        self.title.setObjectName("fichaSection")
        layout.addWidget(self.title)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["WHO", "FICHA", "WHAT", "CHANGE", "WHEN"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        for column in (0, 1, 2, 4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 2)
        buttons = QHBoxLayout()
        self.note = QLineEdit()
        self.note.setPlaceholderText("a note for the player (optional)")
        self.note.setVisible(admin)
        buttons.addWidget(self.note, 1)
        self.accept_button = QPushButton("✔ ACCEPT")
        self.deny_button = QPushButton("✖ DENY")
        self.cancel_button = QPushButton("TAKE BACK")
        self.accept_button.clicked.connect(lambda: self._decide(True))
        self.deny_button.clicked.connect(lambda: self._decide(False))
        self.cancel_button.clicked.connect(self._cancel)
        for button in (self.accept_button, self.deny_button):
            button.setVisible(admin)
            buttons.addWidget(button)
        self.cancel_button.setVisible(not admin)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)
        done_title = QLabel("DECIDED (LATEST)")
        done_title.setObjectName("fichaSection")
        layout.addWidget(done_title)
        self.decided = QListWidget()
        layout.addWidget(self.decided, 1)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self._pending = []
        self.refresh()

    def refresh(self):
        self.main._run(lambda: self.main.sheets.sheet_requests(self.user_id), self._show, "LOADING REQUESTS")

    def _show(self, result):
        self._pending = list(result.get("pending") or [])
        kinds = {"EDIT": "change", "CREATE": "new ficha", "DELETE": "delete"}
        self.title.setText(f"WAITING ({len(self._pending)})")
        self.table.setRowCount(0)
        for request in self._pending:
            row = self.table.rowCount()
            self.table.insertRow(row)
            for column, text in enumerate((request.get("requester_name") or "?", request.get("sheet_name") or "",
                                           kinds.get(request["kind"], request["kind"]), request.get("summary") or "",
                                           _local_time(request.get("created_at")))):
                self.table.setItem(row, column, QTableWidgetItem(text))
        self.table.resizeRowsToContents()
        if self._pending:
            self.table.selectRow(0)
        self.decided.clear()
        for request in result.get("done") or []:
            mark = "✔" if request["status"] == "ACCEPTED" else "✖"
            note = f"  — “{request['note']}”" if request.get("note") else ""
            self.decided.addItem(f"{mark} {request.get('requester_name') or '?'} // {request.get('sheet_name')}: "
                              f"{request.get('summary')}{note}")
        for button in (self.accept_button, self.deny_button, self.cancel_button):
            button.setEnabled(bool(self._pending))

    def _selected(self):
        row = self.table.currentRow()
        return self._pending[row] if 0 <= row < len(self._pending) else None

    def _decide(self, accept):
        request = self._selected()
        if not request:
            return
        note = self.note.text()
        self.main._run(lambda: self.main.sheets.decide_request(request["id"], accept, self.user_id, note),
                       lambda _r: (self.note.clear(), self.refresh()),
                       "ACCEPTING REQUEST" if accept else "DENYING REQUEST")

    def _cancel(self):
        request = self._selected()
        if not request:
            return
        self.main._run(lambda: self.main.sheets.cancel_request(request["id"], self.user_id),
                       lambda _r: self.refresh(), "TAKING THE REQUEST BACK")

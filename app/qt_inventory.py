"""10.22 screens: the ficha's INVENTÁRIO, the GM's ITEM CATALOG and the
pin picture of a ficha (PIN PICTURE)."""
from __future__ import annotations


from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
    QHeaderView,
)

try:
    from .fichas import ATTACK_CATEGORIES, DEFAULT_ACERTO, RESISTANCE_LABELS, RESISTANCE_TYPES, SLOT_LABELS, \
        attack_text, clean_attack, on_hit_text, SELF_HIT, SELF_HIT_HELP
    from .inventory import BONUS_KEYS, KIND_LABELS, KINDS, MAX_DURATION, MAX_REACH, MAX_USES, \
        TEST_KEYS, WEARABLE_SLOTS
    from .qt_avatars import CropDialog, prepare_picture, round_avatar
    from .qt_targeting import AttackDialog
except ImportError:
    from fichas import ATTACK_CATEGORIES, DEFAULT_ACERTO, RESISTANCE_LABELS, RESISTANCE_TYPES, SLOT_LABELS, \
        attack_text, clean_attack, on_hit_text, SELF_HIT, SELF_HIT_HELP
    from inventory import BONUS_KEYS, KIND_LABELS, KINDS, MAX_DURATION, MAX_REACH, MAX_USES, \
        TEST_KEYS, WEARABLE_SLOTS
    from qt_avatars import CropDialog, prepare_picture, round_avatar
    from qt_targeting import AttackDialog

# The icon gallery of PIN PICTURE (drawn on a coloured disc).
TOKEN_ICONS = ("🐺", "🦅", "🐉", "🦊", "🐻", "🦁", "🐍", "🦂", "🕷", "🦇", "🐈", "🦈",
               "💀", "👁", "👻", "🤖", "👑", "🎭", "🔥", "⚡", "❄", "🌊", "🌙", "☀",
               "🗡", "🛡", "🎯", "🩸", "☠", "⚙", "💎", "🌿", "🍀", "⭐", "🪐", "🧠")
TOKEN_COLORS = ("#1e6b4a", "#2a4d8f", "#7a2430", "#6b4a1e", "#5a2a7a", "#20606b", "#3a3f3a", "#8a6d1e")


def icon_picture(icon, color, size=160):
    """An emoji on a coloured disc, as a QImage."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(QColor(color))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    font = QFont("Segoe UI Emoji")
    font.setPixelSize(int(size * 0.62))
    painter.setFont(font)
    painter.setPen(QColor("#f4f7f2"))
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, icon)
    painter.end()
    return image


class TokenPickerDialog(QDialog):
    """PIN PICTURE: an icon of the gallery on a colour, your profile picture
    or any picture (moved and zoomed like the profile picture)."""

    def __init__(self, parent, name, profile_image=None, current=None):
        super().__init__(parent)
        self.setWindowTitle(f"Pin picture // {name}")
        self.result_b64 = None          # '' = back to the initials
        self._image = current
        self._color = TOKEN_COLORS[0]
        self._icon = TOKEN_ICONS[0]
        layout = QVBoxLayout(self)
        hint = QLabel("How this ficha's pin looks on the battle map. The ring around it keeps the colour of "
                      "its side (player, ally, enemy).")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        top = QHBoxLayout()
        self.preview = QLabel()
        self.preview.setFixedSize(96, 96)
        top.addWidget(self.preview)
        tabs = QTabWidget()
        top.addWidget(tabs, 1)
        layout.addLayout(top)
        # icons
        icons = QWidget()
        grid = QGridLayout(icons)
        grid.setSpacing(3)
        for index, icon in enumerate(TOKEN_ICONS):
            button = QPushButton(icon)
            button.setFixedSize(38, 34)
            button.setStyleSheet("font-family: 'Segoe UI Emoji'; font-size: 15pt; padding: 0;")
            button.clicked.connect(lambda _c=False, i=icon: self._pick_icon(i))
            grid.addWidget(button, index // 12, index % 12)
        colors = QHBoxLayout()
        colors.addWidget(QLabel("COLOUR"))
        for color in TOKEN_COLORS:
            swatch = QPushButton()
            swatch.setFixedSize(26, 22)
            swatch.setStyleSheet(f"background: {color}; border: 1px solid #9aa79f;")
            swatch.clicked.connect(lambda _c=False, c=color: self._pick_color(c))
            colors.addWidget(swatch)
        other = QPushButton("…")
        other.setToolTip("Any colour")
        other.clicked.connect(self._any_color)
        colors.addWidget(other)
        colors.addStretch(1)
        grid.addLayout(colors, 4, 0, 1, 12)
        tabs.addTab(icons, "ICONS")
        # profile picture / file
        pictures = QWidget()
        column = QVBoxLayout(pictures)
        mine = QPushButton("👤 USE MY PROFILE PICTURE")
        mine.setEnabled(profile_image is not None and not profile_image.isNull())
        mine.setToolTip("Your PREFERENCES picture" if mine.isEnabled() else "You have no profile picture yet")
        mine.clicked.connect(lambda: self._crop(profile_image))
        column.addWidget(mine)
        upload = QPushButton("🖼 PICK A PICTURE…")
        upload.setToolTip("Any picture: move and zoom it under the circle")
        upload.clicked.connect(self._pick_file)
        column.addWidget(upload)
        column.addStretch(1)
        tabs.addTab(pictures, "PICTURE")
        buttons = QDialogButtonBox()
        save = buttons.addButton("SAVE", QDialogButtonBox.ButtonRole.AcceptRole)
        clear = buttons.addButton("INITIALS (no picture)", QDialogButtonBox.ButtonRole.DestructiveRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        save.clicked.connect(self._save)
        clear.clicked.connect(self._clear)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if self._image is None:
            self._image = icon_picture(self._icon, self._color)
        self._show()

    def _show(self):
        self.preview.setPixmap(round_avatar(self._image, "", 96))

    def _pick_icon(self, icon):
        self._icon = icon
        self._image = icon_picture(icon, self._color)
        self._show()

    def _pick_color(self, color):
        self._color = color
        self._image = icon_picture(self._icon, color)
        self._show()

    def _any_color(self):
        color = QColorDialog.getColor(QColor(self._color), self, "Pin colour")
        if color.isValid():
            self._pick_color(color.name())

    def _crop(self, image):
        if image is None or image.isNull():
            return
        dialog = CropDialog(image, self)
        dialog.setWindowTitle("Pin picture")
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._image = dialog.picture()
            self._show()

    def _pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Pin picture", "",
                                              "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        if path:
            image = QImage(path)
            if image.isNull():
                QMessageBox.warning(self, "Pin picture", "That file is not a picture LSH can read.")
                return
            self._crop(image)

    def _save(self):
        try:
            self.result_b64 = prepare_picture(self._image)
        except ValueError as exc:
            QMessageBox.warning(self, "Pin picture", str(exc))
            return
        self.accept()

    def _clear(self):
        self.result_b64 = ""
        self.accept()


# ------------------------------------------------------------- INVENTÁRIO
class InventoryPanel(QFrame):
    """The ficha's items: EQUIP / TAKE OFF, USE, LOAD (the Blood Revolver's
    blood), GIVE TO RESEARCH; the GM gives loot and removes items."""

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.main = view.main
        self.setObjectName("fichaCard")
        self._state = None
        layout = QVBoxLayout(self)
        head = QHBoxLayout()
        title = QLabel("INVENTÁRIO  ·  what this ficha has (only these can be equipped)")
        title.setObjectName("fichaSection")
        head.addWidget(title, 1)
        self.catalog_button = QPushButton("ITEM CATALOG")
        self.catalog_button.setToolTip("GM: make and edit the items (weapons, gear, consumables, custom items)")
        self.catalog_button.clicked.connect(self.open_catalog)
        head.addWidget(self.catalog_button)
        self.give_button = QPushButton("GIVE ITEM")
        self.give_button.setToolTip("GM: give this ficha an item of the catalog (mission loot)")
        self.give_button.clicked.connect(self.give)
        head.addWidget(self.give_button)
        # 10.24: bought ARSENAL items come straight in here (BUY); the STORAGE keeps the rest.
        self.storage_button = QPushButton("STORAGE")
        self.storage_button.setToolTip("RESOURCES > STORAGE: put items away (yours: safe, they don't wear out; "
                                       "the shared one: anyone takes and gives)")
        self.storage_button.clicked.connect(self.open_storage)
        head.addWidget(self.storage_button)
        layout.addLayout(head)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["ITEM", "TYPE", "QTY", "STATE", "WHAT IT DOES"])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(130)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.itemDoubleClicked.connect(lambda _item: self.toggle_equip())
        layout.addWidget(self.table)
        buttons = QHBoxLayout()
        self.equip_button = QPushButton("EQUIP")
        self.equip_button.clicked.connect(self.toggle_equip)
        self.use_button = QPushButton("USE")
        self.use_button.setToolTip("Use it up (one unit): its effect on this ficha")
        self.use_button.clicked.connect(self.use)
        self.load = QComboBox()
        self.load.setToolTip("What the item is loaded with (changing it may cost VIDA / FV)")
        self.load_button = QPushButton("LOAD")
        self.load_button.setToolTip("Change the load (the item's change cost is paid now)")
        self.load_button.clicked.connect(self.change_load)
        self.donate_button = QPushButton("GIVE TO RESEARCH")
        self.donate_button.setToolTip("Give it to research: its RESOURCES / DATA go to this ficha's player")
        self.donate_button.clicked.connect(self.donate)
        self.remove_button = QPushButton("REMOVE")
        self.remove_button.setToolTip("GM: take it out of the inventory")
        self.remove_button.clicked.connect(self.remove)
        for widget in (self.equip_button, self.use_button, self.load, self.load_button, self.donate_button,
                       self.remove_button):
            buttons.addWidget(widget)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.note = QLabel("")
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        for button in (self.catalog_button, self.give_button, self.remove_button):
            if not view.admin:
                button.hide()                 # (the GM's: never flashed at a player)
        self._selection_changed()

    # ------------------------------------------------------------ data
    def set_sheet(self, sheet_id):
        self._sheet_id = sheet_id
        admin = bool(self.view.admin)
        self.catalog_button.setVisible(admin)
        self.give_button.setVisible(admin)
        self.remove_button.setVisible(admin)
        if sheet_id is None:
            self.table.setRowCount(0)
            return
        actor = int(self.main.user["id"])
        self.main._run(lambda: self.main.inventory.inventory(sheet_id, actor), self._show, "LOADING INVENTORY",
                       quiet=True, queue=True)

    def reload(self):
        self.set_sheet(getattr(self, "_sheet_id", None))

    def _show(self, state):
        if state is None or state.get("sheet_id") != getattr(self, "_sheet_id", None):
            return
        self._state = state
        chosen = self._selected_id()
        self.table.setRowCount(0)
        for item in state["items"]:
            row = self.table.rowCount()
            self.table.insertRow(row)
            name = QTableWidgetItem(item["name"])
            name.setData(Qt.ItemDataRole.UserRole, item["id"])
            name.setToolTip(item.get("description") or "")
            bold = name.font()
            bold.setBold(True)
            name.setFont(bold)
            self.table.setItem(row, 0, name)
            kind = QTableWidgetItem(item.get("kind_label") or item["kind"])
            kind.setForeground(QColor("#8a9a90"))
            self.table.setItem(row, 1, kind)
            self.table.setItem(row, 2, QTableWidgetItem(str(item["quantity"])))
            status = "✔ EQUIPPED" if item["equipped"] else ""
            if item.get("load"):
                status = (status + " · " if status else "") + f"loaded: {item['load']}"
            if not item.get("active", True):
                status = (status + " · " if status else "") + "retired"
            if item.get("life"):
                status = (status + " · " if status else "") + item["life"]     # 10.23: uses / operations left
            self.table.setItem(row, 3, QTableWidgetItem(status))
            text = QTableWidgetItem(item.get("effect", item["text"]))
            text.setToolTip((item.get("description") or "") + ("\nFrom: " + item["source"] if item.get("source")
                                                              else ""))
            self.table.setItem(row, 4, text)
            if item["equipped"]:
                for column in range(5):
                    self.table.item(row, column).setForeground(QColor("#8ff0b6"))
        self.table.resizeColumnsToContents()
        account = state.get("research_account")
        self.note.setText("Empty: the GM gives items (mission loot) with GIVE ITEM." if not state["items"] else
                          ("Research pays " + account["display_name"] + "." if account else
                           "No player account is linked to this ficha: GIVE TO RESEARCH needs one."))
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).data(Qt.ItemDataRole.UserRole) == chosen:
                self.table.selectRow(row)
        self._selection_changed()

    def _selected_id(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _selected(self):
        wanted = self._selected_id()
        return next((item for item in (self._state or {}).get("items", []) if item["id"] == wanted), None)

    def _selection_changed(self):
        item = self._selected()
        self.equip_button.setEnabled(bool(item and item.get("slot")))
        self.equip_button.setText("TAKE OFF" if item and item["equipped"] else "EQUIP")
        self.use_button.setEnabled(bool(item and item["kind"] == "CONSUMIVEL"))
        loads = [entry["nome"] for entry in ((item or {}).get("spec") or {}).get("cargas") or []]
        self.load.clear()
        self.load.addItems(loads)
        if item and item.get("load"):
            self.load.setCurrentText(item["load"])
        self.load.setVisible(bool(loads))
        self.load_button.setVisible(bool(loads))
        swap = ((item or {}).get("spec") or {}).get("troca")
        self.load_button.setToolTip("Change the load" + (f": costs {swap}, paid now" if swap else ""))
        self.donate_button.setEnabled(bool(item and (item.get("research_resources") or item.get("research_data"))))
        if item:
            worth = [f"{item['research_resources']} RESOURCES" if item.get("research_resources") else "",
                     f"{item['research_data']} DATA" if item.get("research_data") else ""]
            worth = " + ".join(part for part in worth if part)
            self.donate_button.setToolTip(f"Give it to research: {worth} each" if worth
                                          else "Worth nothing to research (the GM sets it)")
        self.remove_button.setEnabled(item is not None)

    # --------------------------------------------------------- actions
    def _call(self, operation, label, done=None):
        def finished(result):
            if done is not None:
                done(result)
            self.reload()
            self.view.refresh(quiet=True)          # the ficha changed (slots, attacks, VIDA...)

        self.main._run(operation, finished, label)

    def toggle_equip(self):
        item = self._selected()
        if not item or not item.get("slot"):
            return
        actor = int(self.main.user["id"])
        self._call(lambda: self.main.inventory.equip(item["id"], actor, not item["equipped"]),
                   "TAKING IT OFF" if item["equipped"] else "EQUIPPING")

    def use(self):
        item = self._selected()
        if not item:
            return
        actor = int(self.main.user["id"])
        self._call(lambda: self.main.inventory.use_item(item["id"], actor), "USING ITEM",
                   lambda text: self.main.app_status_bar.showMessage(str(text), 8000))

    def change_load(self):
        item = self._selected()
        load = self.load.currentText()
        if not item or not load or load == item.get("load"):
            return
        swap = (item.get("spec") or {}).get("troca")
        if swap and QMessageBox.question(self, "Load", f"Load {item['name']} with {load}? It costs {swap} now.") \
                != QMessageBox.StandardButton.Yes:
            return
        actor = int(self.main.user["id"])
        self._call(lambda: self.main.inventory.set_load(item["id"], load, actor), "CHANGING THE LOAD",
                   lambda text: self.main.app_status_bar.showMessage(str(text), 8000))

    def donate(self):
        item = self._selected()
        if not item:
            return
        count = 1
        if item["quantity"] > 1:
            count, ok = QInputDialog.getInt(self, "Give to research", f"How many {item['name']}?", 1, 1,
                                            int(item["quantity"]))
            if not ok:
                return
        elif QMessageBox.question(self, "Give to research",
                                  f"Give {item['name']} to research? It leaves the inventory.") \
                != QMessageBox.StandardButton.Yes:
            return
        actor = int(self.main.user["id"])

        def done(result):
            parts = [f"+{result['resources']} RESOURCES" if result["resources"] else "",
                     f"+{result['data']} DATA" if result["data"] else ""]
            self.main.app_status_bar.showMessage(
                f"{item['name']} given to research: " + " ".join(p for p in parts if p)
                + f" for {result['account']}", 8000)

        self._call(lambda: self.main.inventory.donate_item(item["id"], count, actor), "GIVING TO RESEARCH", done)

    def remove(self):
        item = self._selected()
        if not item:
            return
        count = 1
        if item["quantity"] > 1:
            count, ok = QInputDialog.getInt(self, "Remove", f"How many {item['name']}?", 1, 1, int(item["quantity"]))
            if not ok:
                return
        elif QMessageBox.question(self, "Remove", f"Take {item['name']} out of this inventory?") \
                != QMessageBox.StandardButton.Yes:
            return
        actor = int(self.main.user["id"])
        self._call(lambda: self.main.inventory.remove_item(item["id"], count, actor), "REMOVING ITEM")

    def give(self):
        sheet_id = getattr(self, "_sheet_id", None)
        if sheet_id is None:
            return
        actor = int(self.main.user["id"])
        self.main._run(lambda: self.main.inventory.item_types(actor, include_inactive=False),
                       lambda types: self._give_dialog(sheet_id, types), "LOADING ITEMS")

    def _give_dialog(self, sheet_id, types):
        if not types:
            QMessageBox.information(self, "Give item", "The catalog is empty: make an item in 📚 ITEM CATALOG.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Give item (loot)")
        form = QFormLayout(dialog)
        box = QComboBox()
        for item in types:
            box.addItem(f"{item['name']}  ({item.get('kind_label') or item['kind']})", item["id"])
            box.setItemData(box.count() - 1, item["text"], Qt.ItemDataRole.ToolTipRole)
        form.addRow("ITEM", box)
        amount = QSpinBox()
        amount.setRange(1, 99)
        form.addRow("HOW MANY", amount)
        source = QLineEdit()
        source.setPlaceholderText("Where it came from (Loot: mission 4)")
        form.addRow("FROM", source)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        actor = int(self.main.user["id"])
        type_id, count, text = box.currentData(), amount.value(), source.text()
        self._call(lambda: self.main.inventory.give_item(sheet_id, type_id, count, actor, text), "GIVING ITEM")

    def open_catalog(self):
        ItemCatalogDialog(self.main, self).exec()
        self.reload()
        self.view.refresh(quiet=True)

    def open_storage(self):
        """RESOURCES > STORAGE, with this ficha picked."""
        main = self.main
        if not hasattr(main, "resources_tabs"):
            return
        main.nav.setCurrentRow(main.page_names.index("RESOURCES") if "RESOURCES" in main.page_names else 5)
        main.resources_tabs.setCurrentIndex(1)
        sheet_id = getattr(self, "_sheet_id", None)
        if sheet_id is not None:
            if main.storage_ficha.findData(sheet_id) < 0:
                main.storage_ficha.addItem("", sheet_id)
            main.storage_ficha.setCurrentIndex(main.storage_ficha.findData(sheet_id))
        window = self.window()
        if window is not main and hasattr(window, "accept"):
            window.accept()


# ------------------------------------------------------------ ITEM CATALOG
class ItemCatalogDialog(QDialog):
    """GM: every item (weapons, gear, gadgets, consumables, materials, and
    custom ones like the Blood Revolver) with what it does."""

    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.main = main
        self.setWindowTitle("ITEM CATALOG")
        self.resize(980, 640)
        self._types = []
        self._editing = None
        layout = QHBoxLayout(self)
        splitter = QSplitter()
        layout.addWidget(splitter)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._pick)
        left_layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        new = QPushButton("+ NEW ITEM")
        new.clicked.connect(self.new_item)
        row.addWidget(new)
        self.delete_button = QPushButton("DELETE")
        self.delete_button.setToolTip("Deleted when no ficha has it; otherwise retired (kept, no longer given)")
        self.delete_button.clicked.connect(self.delete_item)
        row.addWidget(self.delete_button)
        left_layout.addLayout(row)
        splitter.addWidget(left)
        right = QWidget()
        form = QFormLayout(right)
        self.name = QLineEdit()
        self.name.setMaxLength(100)           # 10.23.1: as long as an ARSENAL name
        form.addRow("NAME", self.name)
        self.kind = QComboBox()
        for kind in KINDS:
            self.kind.addItem(KIND_LABELS[kind], kind)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        form.addRow("KIND", self.kind)
        self.slot = QComboBox()
        for slot in WEARABLE_SLOTS:
            self.slot.addItem(SLOT_LABELS[slot], slot)
        self.slot_row_label = QLabel("WORN ON")
        form.addRow(self.slot_row_label, self.slot)
        self.description = QPlainTextEdit()
        self.description.setMaximumHeight(70)
        self.description.setPlaceholderText("What it is (the players read it)")
        form.addRow("DESCRIPTION", self.description)
        # attack
        self.attack_box = QFrame()
        attack = QGridLayout(self.attack_box)
        attack.setContentsMargins(0, 0, 0, 0)
        self.has_attack = QCheckBox("gives an attack when equipped")
        attack.addWidget(self.has_attack, 0, 0, 1, 4)
        self.dano = QLineEdit()
        self.dano.setPlaceholderText("DANO: 1d8, 2d6+TECNICA")
        self.acerto = QLineEdit()
        self.acerto.setPlaceholderText(f"ACERTO: {DEFAULT_ACERTO}+TECNICA")
        self.category = QComboBox()
        for key, label in ATTACK_CATEGORIES.items():
            self.category.addItem(label, key)
        self.cost = QLineEdit()
        self.cost.setPlaceholderText("COST: 1d3 FV / 2d3 VIDA, 1 FV")
        self.on_hit = QLineEdit()
        self.on_hit.setPlaceholderText("ON HIT: ENVENENADO 2")
        self.shape = QPushButton()
        self.shape.attack_spec = None
        self.shape.clicked.connect(self._edit_shape)
        self.self_hit = QComboBox()                       # 10.23: unstable weapons hit their user too
        for key, label in SELF_HIT.items():
            self.self_hit.addItem(label, key)
            self.self_hit.setItemData(self.self_hit.count() - 1, SELF_HIT_HELP[key], Qt.ItemDataRole.ToolTipRole)
        self.self_hit.setToolTip("Does it hit whoever uses it too? (a negative DANO heals them)")
        self.reach = QSpinBox()                           # 10.23.1: blades, a stun gun
        self.reach.setRange(0, MAX_REACH)
        self.reach.setSpecialValueText("any target")
        self.reach.setSuffix(" block(s)")
        self.reach.setToolTip("How far a target may be when it has no SHAPE: 1 = adjacent only (melee). "
                              "With a SHAPE, the shape's range counts.")
        for index, (label, widget) in enumerate((("DANO", self.dano), ("ACERTO", self.acerto),
                                                 ("TYPE", self.category), ("COST", self.cost),
                                                 ("ON HIT", self.on_hit), ("SHAPE", self.shape),
                                                 ("HITS YOU", self.self_hit), ("REACH", self.reach))):
            attack.addWidget(QLabel(label), 1 + index // 2, (index % 2) * 2)
            attack.addWidget(widget, 1 + index // 2, (index % 2) * 2 + 1)
        form.addRow("ATTACK", self.attack_box)
        # bonus
        self.bonus_box = QFrame()
        bonus = QGridLayout(self.bonus_box)
        bonus.setContentsMargins(0, 0, 0, 0)
        self.bonus_spins = {}
        names = {"vida": "+VIDA max", "fv": "+FV max", "movimento": "+MOVIMENTO", "acerto": "+ACERTO",
                 "iniciativa": "+INITIATIVE", "visao": "+SIGHT (fog)"}
        tips = {"visao": "Blocks more the fog clears around this ficha's pin (a flashlight)",
                "iniciativa": "Added to the initiative roll (a radio)"}
        for index, key in enumerate(BONUS_KEYS):
            spin = QSpinBox()
            spin.setRange(-50, 50)
            spin.setToolTip(tips.get(key, ""))
            bonus.addWidget(QLabel(names[key]), index // 4 * 2, index % 4)
            bonus.addWidget(spin, index // 4 * 2 + 1, index % 4)
            self.bonus_spins[key] = spin
        self.resist_spins = {}
        for index, kind in enumerate(RESISTANCE_TYPES):
            spin = QSpinBox()
            spin.setRange(0, 20)
            bonus.addWidget(QLabel("RES " + RESISTANCE_LABELS[kind]), 4, index)
            bonus.addWidget(spin, 5, index)
            self.resist_spins[kind] = spin
        self.test_spins = {}                              # 10.23.1: + an attribute's tests
        for index, attr in enumerate(TEST_KEYS):
            spin = QSpinBox()
            spin.setRange(-50, 50)
            spin.setToolTip(f"Added to {attr.upper()} tests (its dice: a notebook, +3 TÉCNICA)")
            bonus.addWidget(QLabel(f"+{attr.upper()} tests"), 6, index)
            bonus.addWidget(spin, 7, index)
            self.test_spins[attr] = spin
        self.immune = QLineEdit()
        self.immune.setPlaceholderText("IMMUNE TO: ENVENENADO, CEGO (conditions it keeps out: a gas mask)")
        bonus.addWidget(self.immune, 8, 0, 1, 4)
        form.addRow("WHILE EQUIPPED", self.bonus_box)
        # consumable
        self.use_box = QFrame()
        use = QHBoxLayout(self.use_box)
        use.setContentsMargins(0, 0, 0, 0)
        self.use_vida = QLineEdit()
        self.use_vida.setPlaceholderText("VIDA back: 2d4")
        self.use_fv = QLineEdit()
        self.use_fv.setPlaceholderText("FV back: 1d4")
        self.use_remove = QLineEdit()
        self.use_remove.setPlaceholderText("removes: ENVENENADO")
        for widget in (self.use_vida, self.use_fv, self.use_remove):
            use.addWidget(widget)
        form.addRow("WHEN USED", self.use_box)
        # special
        self.first_use = QLineEdit()
        self.first_use.setPlaceholderText("1d4 VIDA (paid the 1st time its attack is used in each battle)")
        form.addRow("1st USE / BATTLE", self.first_use)
        self.loads = QTableWidget(0, 4)
        self.loads.setHorizontalHeaderLabels(["LOAD", "+DANO", "ON HIT", "NOTE"])
        self.loads.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.loads.setMinimumHeight(118)
        self.loads.setMaximumHeight(160)
        self.loads.verticalHeader().hide()
        loads_box = QWidget()
        loads_layout = QVBoxLayout(loads_box)
        loads_layout.setContentsMargins(0, 0, 0, 0)
        loads_layout.addWidget(self.loads)
        loads_row = QHBoxLayout()
        add = QPushButton("+ LOAD")
        add.clicked.connect(lambda: self._add_load())
        rem = QPushButton("− LOAD")
        rem.clicked.connect(lambda: self.loads.removeRow(self.loads.currentRow()) if self.loads.currentRow() >= 0
                            else None)
        self.swap = QLineEdit()
        self.swap.setPlaceholderText("change cost: 1d4 VIDA")
        loads_row.addWidget(add)
        loads_row.addWidget(rem)
        loads_row.addWidget(QLabel("CHANGE COST"))
        loads_row.addWidget(self.swap, 1)
        loads_layout.addLayout(loads_row)
        form.addRow("LOADS", loads_box)
        worth = QHBoxLayout()
        self.research_resources = QSpinBox()
        self.research_resources.setRange(0, 999)
        self.research_data = QSpinBox()
        self.research_data.setRange(0, 999)
        worth.addWidget(QLabel("RESOURCES"))
        worth.addWidget(self.research_resources)
        worth.addWidget(QLabel("DATA"))
        worth.addWidget(self.research_data)
        worth.addStretch(1)
        form.addRow("TO RESEARCH", worth)
        life = QHBoxLayout()
        self.uses = QSpinBox()
        self.uses.setRange(0, MAX_USES)
        self.uses.setSpecialValueText("no limit")
        self.uses.setSuffix(" use(s)")
        self.uses.setToolTip("Uses of each unit: a 🧪 USE, or its attack used in a battle. The last use spends it.")
        self.lasts = QSpinBox()
        self.lasts.setRange(0, MAX_DURATION)
        self.lasts.setSpecialValueText("forever")
        self.lasts.setSuffix(" operation(s)")
        self.lasts.setToolTip("Operations it lasts once given: closing an operation ages the items of everyone "
                              "who took part. At 0 it is gone.")
        life.addWidget(QLabel("USES"))
        life.addWidget(self.uses)
        life.addWidget(QLabel("LASTS"))
        life.addWidget(self.lasts)
        life.addStretch(1)
        form.addRow("HOW LONG", life)                    # 10.23 (order.txt)
        self.active = QCheckBox("can be given")
        self.active.setChecked(True)
        form.addRow("", self.active)
        save = QPushButton("SAVE ITEM")
        save.clicked.connect(self.save)
        form.addRow(save)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")
        form.addRow(self.status)
        splitter.addWidget(right)
        splitter.setSizes([280, 700])
        self._show_shape()
        self.reload()
        self.new_item()

    # ------------------------------------------------------------ data
    def reload(self, select=None):
        actor = int(self.main.user["id"])
        self.main._run(lambda: self.main.inventory.item_types(actor), lambda types: self._fill(types, select),
                       "LOADING ITEMS")

    def _fill(self, types, select=None):
        self._types = list(types or [])
        self.list.blockSignals(True)
        self.list.clear()
        for item in self._types:
            entry = QListWidgetItem(f"{item['name']}  ·  {item.get('kind_label') or item['kind']}"
                                    + ("  ·  arsenal" if item.get("arsenal") else "")
                                    + ("" if item["active"] else "  (retired)")
                                    + (f"  ·  {item['owned']} owned" if item.get("owned") else ""))
            entry.setToolTip(item["text"] + ("\nSold in the ARSENAL as: " + ", ".join(item["arsenal"])
                                             + " (name, description, uses and how long it lasts stay the same "
                                             "on both)" if item.get("arsenal") else ""))
            entry.setData(Qt.ItemDataRole.UserRole, item["id"])
            self.list.addItem(entry)
        self.list.blockSignals(False)
        if select is not None:
            for row in range(self.list.count()):
                if self.list.item(row).data(Qt.ItemDataRole.UserRole) == select:
                    self.list.setCurrentRow(row)

    def _pick(self, row):
        if 0 <= row < len(self._types):
            self._load(self._types[row])

    def _kind_changed(self, *_args):
        kind = self.kind.currentData()
        worn = kind in ("ARMA", "EQUIPAMENTO", "APETRECHO")
        self.slot.setVisible(kind == "EQUIPAMENTO")
        self.slot_row_label.setVisible(kind == "EQUIPAMENTO")
        self.attack_box.setEnabled(worn)
        if kind == "ARMA":
            self.has_attack.setChecked(True)
        self.bonus_box.setEnabled(worn)
        self.use_box.setEnabled(kind == "CONSUMIVEL")

    def _show_shape(self):
        text = attack_text(self.shape.attack_spec)
        self.shape.setText(f"⌖ {text}" if text else "single target (click to aim it on the map)")

    def _edit_shape(self):
        dialog = AttackDialog(self, self.shape.attack_spec, self.name.text())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.shape.attack_spec = dialog.spec()
            self._show_shape()

    def _add_load(self, entry=None):
        entry = entry or {}
        row = self.loads.rowCount()
        self.loads.insertRow(row)
        try:
            on_hit = on_hit_text(entry.get("condicao"))
        except (ValueError, TypeError):
            on_hit = ""
        for column, value in enumerate((entry.get("nome", ""), entry.get("dano", ""), on_hit,
                                        entry.get("efeito", ""))):
            self.loads.setItem(row, column, QTableWidgetItem(str(value or "")))

    def new_item(self):
        self._editing = None
        self.list.clearSelection()
        self._load({"name": "", "kind": "ARMA", "slot": "", "description": "", "spec": {}, "research_resources": 0,
                    "research_data": 0, "active": True})
        self.status.setText("A new item. Weapons need a DANO; consumables what they do when USED.")

    def _load(self, item):
        self._editing = item.get("id")
        spec = item.get("spec") or {}
        self.name.setText(item.get("name", ""))
        self.kind.setCurrentIndex(max(0, self.kind.findData(item.get("kind"))))
        self.slot.setCurrentIndex(max(0, self.slot.findData(item.get("slot"))))
        self.description.setPlainText(item.get("description", ""))
        die = spec.get("ataque") or {}
        self.has_attack.setChecked(bool(die))
        self.dano.setText(die.get("expr", ""))
        self.acerto.setText(die.get("acerto", ""))
        self.category.setCurrentIndex(max(0, self.category.findData(die.get("categoria", "fisico"))))
        self.cost.setText(die.get("custo_fv", ""))
        try:
            self.on_hit.setText(on_hit_text(die.get("condicao")))
        except (ValueError, TypeError):
            self.on_hit.setText("")
        self.shape.attack_spec = clean_attack(die.get("ataque")) if die.get("ataque") else None
        self._show_shape()
        self.self_hit.setCurrentIndex(max(0, self.self_hit.findData(die.get("si_mesmo", ""))))
        self.uses.setValue(int(spec.get("usos") or 0))
        self.lasts.setValue(int(spec.get("duracao") or 0))
        bonus = spec.get("bonus") or {}
        for key, spin in self.bonus_spins.items():
            spin.setValue(int(bonus.get(key) or 0))
        for kind, spin in self.resist_spins.items():
            spin.setValue(int((bonus.get("resistencia") or {}).get(kind) or 0))
        for attr, spin in self.test_spins.items():
            spin.setValue(int((bonus.get("teste") or {}).get(attr) or 0))
        self.immune.setText(", ".join(bonus.get("imune") or []))
        self.reach.setValue(int(die.get("alcance_max") or 0))
        use = spec.get("uso") or {}
        self.use_vida.setText(use.get("vida", ""))
        self.use_fv.setText(use.get("fv", ""))
        self.use_remove.setText(use.get("remove", ""))
        self.first_use.setText(spec.get("primeiro_uso", ""))
        self.loads.setRowCount(0)
        for entry in spec.get("cargas") or []:
            self._add_load(entry)
        self.swap.setText(spec.get("troca", ""))
        self.research_resources.setValue(int(item.get("research_resources") or 0))
        self.research_data.setValue(int(item.get("research_data") or 0))
        self.active.setChecked(bool(item.get("active", True)))
        self._kind_changed()
        self.status.setText(item.get("text", ""))

    def _spec(self):
        kind = self.kind.currentData()
        spec = {}
        if self.has_attack.isChecked() and kind in ("ARMA", "EQUIPAMENTO", "APETRECHO"):
            spec["ataque"] = {"expr": self.dano.text(), "acerto": self.acerto.text(),
                              "categoria": self.category.currentData(), "custo_fv": self.cost.text(),
                              "condicao": self.on_hit.text(), "ataque": self.shape.attack_spec,
                              "si_mesmo": self.self_hit.currentData() or "", "alcance_max": self.reach.value()}
        bonus = {key: spin.value() for key, spin in self.bonus_spins.items() if spin.value()}
        resistance = {kind_: spin.value() for kind_, spin in self.resist_spins.items() if spin.value()}
        if resistance:
            bonus["resistencia"] = resistance
        tests = {attr: spin.value() for attr, spin in self.test_spins.items() if spin.value()}
        if tests:
            bonus["teste"] = tests
        if self.immune.text().strip():
            bonus["imune"] = self.immune.text()
        if bonus:
            spec["bonus"] = bonus
        if kind == "CONSUMIVEL":
            spec["uso"] = {"vida": self.use_vida.text(), "fv": self.use_fv.text(), "remove": self.use_remove.text()}
        if self.first_use.text().strip():
            spec["primeiro_uso"] = self.first_use.text()
        loads = []
        for row in range(self.loads.rowCount()):
            cells = [(self.loads.item(row, column).text() if self.loads.item(row, column) else "").strip()
                     for column in range(4)]
            if cells[0]:
                loads.append({"nome": cells[0], "dano": cells[1], "condicao": cells[2], "efeito": cells[3]})
        if loads:
            spec["cargas"] = loads
            spec["troca"] = self.swap.text()
        if self.uses.value():
            spec["usos"] = self.uses.value()
        if self.lasts.value():
            spec["duracao"] = self.lasts.value()
        return spec

    def save(self):
        actor = int(self.main.user["id"])
        values = dict(name=self.name.text(), kind=self.kind.currentData(), slot=self.slot.currentData(),
                      description=self.description.toPlainText(), spec=self._spec(),
                      research_resources=self.research_resources.value(), research_data=self.research_data.value(),
                      active=self.active.isChecked(), type_id=self._editing)

        def saved(type_id):
            self._editing = type_id
            self.status.setText("Saved. Fichas that have it equipped were updated.")
            self.reload(select=type_id)

        self.main._run(lambda: self.main.inventory.save_item_type(actor, **values), saved, "SAVING ITEM")

    def delete_item(self):
        if self._editing is None:
            return
        if QMessageBox.question(self, "Delete item", f"Delete {self.name.text()}?") != QMessageBox.StandardButton.Yes:
            return
        actor = int(self.main.user["id"])
        type_id = self._editing

        def done(result):
            self.status.setText("Deleted." if result == "deleted" else
                                "Retired: some fichas have it (they keep it); it can't be given any more.")
            self.reload()
            self.new_item()

        self.main._run(lambda: self.main.inventory.delete_item_type(actor, type_id), done, "DELETING ITEM")

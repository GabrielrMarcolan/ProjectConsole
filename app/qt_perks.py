"""✨ USAR PERK (10.19): the window a player uses their battle perks from.

Left: the perks as cards, grouped by tree (its colour), with what kind of
use it is (THE APP APPLIES IT / THE GM APPROVES / REACT! BOX) and whether
it's still available. Right: the perk, what happens when it's used, and
only the choices it needs (who it is used on, an option, an amount, a
condition, which test), its FV cost, and one clear button. ``result()``
is {key, target, choice, amount, note} or None.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

try:
    from .fichas import ATTRIBUTE_LABELS
    from .qt_research import tree_color
except ImportError:
    from fichas import ATTRIBUTE_LABELS
    from qt_research import tree_color

TIERS = {1: "I", 2: "II", 3: "III", 4: "IV"}
TARGET_LABELS = {
    "INIMIGO": "an enemy you can see", "ALIADO": "an ally", "ALIADO_ADJ": "an ally next to you",
    "ALIADO_OU_VOCE": "you or an ally next to you", "CAIDO_ADJ": "an ally down (0 VIDA) next to you",
    "CAIDO": "an ally down (0 VIDA)", "QUALQUER": "anyone up to {alcance} blocks away (the centre)",
}
GOOD = {"MARCADO", "SUPRESSÃO", "SIMBIOSE", "IMUNE", "VISÃO NO ESCURO", "RESPIRA NA ÁGUA", "PELE TÉRMICA",
        "FILTROS", "PROTEGIDO", "INSPIRADO", "INVISÍVEL"}


def _side(pin):
    return "ENEMY" if pin.get("kind") == "ENEMY" else "PARTY"


def _distance(a, b):
    return max(abs(int(a["grid_x"]) - int(b["grid_x"])), abs(int(a["grid_y"]) - int(b["grid_y"])))


def eligible(kind, me, pins, reach=4):
    """The pins a perk of target ``kind`` may be used on (the same rules the server checks)."""
    found = []
    for pin in pins:
        same, mine = _side(pin) == _side(me), pin["id"] == me["id"]
        down = pin.get("state") == "DEFEATED"
        near = _distance(me, pin) <= 1
        ok = {
            "INIMIGO": not same and not mine,
            "ALIADO": same and not mine,
            "ALIADO_ADJ": same and not mine and near,
            "ALIADO_OU_VOCE": mine or (same and near),
            "CAIDO_ADJ": same and not mine and near and down,
            "CAIDO": same and not mine and down,
            "QUALQUER": _distance(me, pin) <= reach,
        }.get(kind, False)
        if ok:
            found.append(pin)
    return found


def how_text(option):
    """One line: what kind of use this is."""
    if option.get("reaction") and not option.get("test"):
        return "REACT! BOX", "#6fd6ff"
    if option.get("direct"):
        return "THE APP APPLIES IT", "#54f5a1"
    if option.get("test"):
        return "GM APPROVES · +{0} ON A TEST".format(option.get("test_bonus") or 3), "#ffd54a"
    return "THE GM APPROVES", "#ffd54a"


class PerkCard(QFrame):
    """One perk in the list."""

    def __init__(self, option, parent=None):
        super().__init__(parent)
        self.setObjectName("perkCard")
        color = tree_color(option.get("tree"))
        used = option.get("left") == 0 and not option.get("test")
        self.setStyleSheet(
            f"QFrame#perkCard {{ background: rgba(255,255,255,8); border: 0; border-left: 4px solid {color};"
            " border-radius: 6px; }"
            " QLabel { background: transparent; }"
            " QLabel#perkCardName { font-weight: 700; font-size: 10.5pt; }"
            " QLabel#perkCardMeta { color: #8fa596; font-size: 8pt; }")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 7, 8, 7)
        layout.setSpacing(3)
        name = QLabel(option["name"])
        name.setObjectName("perkCardName")
        name.setWordWrap(True)
        if used:
            name.setStyleSheet("color: #6f7d74;")
        layout.addWidget(name)
        chips = QHBoxLayout()
        chips.setSpacing(5)
        label, tint = how_text(option)
        chips.addWidget(self._chip(label, tint))
        if option.get("limit"):
            chips.addWidget(self._chip("USED" if used else option["limit"].upper(),
                                       "#6f7d74" if used else "#c9d4cc"))
        if (option.get("spec") or {}).get("acao") == "padrao":
            chips.addWidget(self._chip("⚔ ACTION", "#ffb36b"))          # 10.20: costs the standard action
        cost = (option.get("spec") or {}).get("fv")
        if cost:
            chips.addWidget(self._chip(f"{cost} FV", "#8ab4ff"))
        chips.addStretch(1)
        layout.addLayout(chips)

    @staticmethod
    def _chip(text, color):
        chip = QLabel(text)
        chip.setStyleSheet(f"color: {color}; border: 1px solid {color}; border-radius: 7px; padding: 0 6px;"
                           " font-size: 7.5pt; font-weight: 600;")
        return chip


class PerkDialog(QDialog):
    def __init__(self, parent, pin, options, pins, accent="#54f5a1"):
        super().__init__(parent)
        self.setWindowTitle("✨ USAR PERK")
        self.resize(900, 560)
        self.me = dict(pin)
        self.pins = [dict(other) for other in pins or []]
        self.options = list(options or [])
        self.accent = accent
        self._result = None
        self.setStyleSheet(
            "QLabel#perkTitle { font-size: 17pt; font-weight: 700; }"
            " QLabel#perkTree { font-size: 9pt; font-weight: 600; }"
            " QLabel#perkSection { color: #8fa596; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }"
            " QLabel#perkWhy { color: #ffb36b; }"
            " QFrame#perkEffect { border-radius: 6px; }"
            " QListWidget#perkList { border: 0; background: transparent; }"
            " QListWidget#perkList::item { border: 0; padding: 2px 0; }"
            f" QListWidget#perkList::item:selected {{ background: rgba({QColor(accent).red()}, {QColor(accent).green()},"
            f" {QColor(accent).blue()}, 45); border-radius: 8px; }}"
            " QPushButton#perkChoice { padding: 5px 10px; border-radius: 12px; }"
            f" QPushButton#perkChoice:checked {{ background: {accent}; color: #06110b; font-weight: 700; }}"
            f" QPushButton#perkUse {{ background: {accent}; color: #06110b; font-weight: 700; padding: 8px 22px;"
            " border-radius: 6px; }"
            " QPushButton#perkUse:disabled { background: #2a332d; color: #6f7d74; }")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel(f"✨ USAR PERK  ·  {self.me.get('name', '?')}")
        title.setObjectName("perkTitle")
        header.addWidget(title, 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search a perk…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(220)
        self.search.textChanged.connect(self._fill_list)
        header.addWidget(self.search)
        outer.addLayout(header)
        free = sum(1 for option in self.options if option.get("left") != 0 or option.get("test"))
        summary = QLabel(f"{free} of {len(self.options)} ready now. The ones the app applies happen at once and "
                         "go to the log and to Discord; the GM still sees everything.")
        summary.setObjectName("muted")
        summary.setWordWrap(True)
        outer.addWidget(summary)
        body = QHBoxLayout()
        body.setSpacing(14)
        self.listing = QListWidget()
        self.listing.setObjectName("perkList")
        self.listing.setFixedWidth(300)
        self.listing.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.listing.currentItemChanged.connect(lambda *_args: self._show())
        body.addWidget(self.listing)
        detail = QVBoxLayout()
        detail.setSpacing(8)
        self.name = QLabel()
        self.name.setObjectName("perkTitle")
        self.name.setWordWrap(True)
        detail.addWidget(self.name)
        self.tree = QLabel()
        self.tree.setObjectName("perkTree")
        detail.addWidget(self.tree)
        self.effect_box = QFrame()
        self.effect_box.setObjectName("perkEffect")
        effect_layout = QVBoxLayout(self.effect_box)
        effect_layout.setContentsMargins(12, 10, 12, 10)
        self.effect = QLabel()
        self.effect.setWordWrap(True)
        self.effect.setTextFormat(Qt.TextFormat.PlainText)
        effect_layout.addWidget(self.effect)
        detail.addWidget(self.effect_box)
        section = QLabel("WHAT HAPPENS")
        section.setObjectName("perkSection")
        detail.addWidget(section)
        self.what = QLabel()
        self.what.setWordWrap(True)
        detail.addWidget(self.what)
        self.params = QWidget()
        self.params_layout = QVBoxLayout(self.params)
        self.params_layout.setContentsMargins(0, 4, 0, 0)
        self.params_layout.setSpacing(8)
        detail.addWidget(self.params)
        detail.addStretch(1)
        self.why = QLabel()
        self.why.setObjectName("perkWhy")
        self.why.setWordWrap(True)
        detail.addWidget(self.why)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("CANCEL")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.use = QPushButton("✨ USE IT")
        self.use.setObjectName("perkUse")
        self.use.clicked.connect(self._accept)
        buttons.addWidget(self.use)
        detail.addLayout(buttons)
        holder = QWidget()
        holder.setLayout(detail)
        holder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        body.addWidget(holder, 1)
        outer.addLayout(body, 1)
        self._fill_list()

    # ------------------------------------------------------------ the list
    def _fill_list(self, *_args):
        text = self.search.text().strip().casefold()
        chosen = self._option()
        self.listing.clear()
        trees, first = {}, None
        for option in self.options:
            if text and text not in option["name"].casefold() and text not in str(option.get("effect", "")).casefold():
                continue
            tree = str(option.get("tree") or "")
            if tree not in trees:
                header = QListWidgetItem(str(option.get("tree_name") or tree or "PERKS").upper())
                header.setFlags(Qt.ItemFlag.NoItemFlags)
                header.setForeground(QColor(tree_color(tree)))
                font = header.font()
                font.setBold(True)
                font.setPointSizeF(8.5)
                header.setFont(font)
                self.listing.addItem(header)
                trees[tree] = header
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, option["key"])
            card = PerkCard(option)
            item.setSizeHint(card.sizeHint())
            self.listing.addItem(item)
            self.listing.setItemWidget(item, card)
            ready = option.get("left") != 0 or option.get("test")
            if (chosen and option["key"] == chosen["key"]) or (first is None and ready and not chosen):
                first = item
        if first is None:
            first = next((self.listing.item(index) for index in range(self.listing.count())
                          if self.listing.item(index).data(Qt.ItemDataRole.UserRole)), None)
        if first is not None:
            self.listing.setCurrentItem(first)
        else:
            self._show()

    def _option(self):
        item = self.listing.currentItem() if hasattr(self, "listing") else None
        key = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        return next((option for option in self.options if option["key"] == key), None)

    # ------------------------------------------------------------ the detail
    @staticmethod
    def _discard(widget):
        widget.hide()                    # (gone at once, not only when Qt deletes it later)
        widget.setParent(None)
        widget.deleteLater()

    def _clear_params(self):
        while self.params_layout.count():
            child = self.params_layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                self._discard(widget)
            elif child.layout() is not None:
                while child.layout().count():
                    inner = child.layout().takeAt(0)
                    if inner.widget() is not None:
                        self._discard(inner.widget())

    def _label(self, text):
        label = QLabel(text)
        label.setObjectName("perkSection")
        self.params_layout.addWidget(label)

    def _choices(self, values, labels=None):
        row = QHBoxLayout()
        row.setSpacing(6)
        group = QButtonGroup(self)
        group.setExclusive(True)
        for index, value in enumerate(values):
            button = QPushButton(labels[index] if labels else str(value))
            button.setObjectName("perkChoice")
            button.setCheckable(True)
            button.value = value
            group.addButton(button)
            row.addWidget(button)
            if index == 0:
                button.setChecked(True)
        row.addStretch(1)
        self.params_layout.addLayout(row)
        return group

    def _show(self):
        option = self._option()
        self._clear_params()
        self.target_box = self.choice_group = self.amount = self.condition_box = self.note = None
        if option is None:
            for label in (self.name, self.tree, self.effect, self.what, self.why):
                label.setText("")
            self.use.setEnabled(False)
            return
        color = tree_color(option.get("tree"))
        spec = option.get("spec") or {}
        self.name.setText(option["name"])
        self.tree.setText(f"{str(option.get('tree_name') or '').upper()}  ·  TIER "
                          f"{TIERS.get(int(option.get('tier') or 0), '?')}"
                          + (f"  ·  {option['limit'].upper()}" if option.get("limit") else ""))
        self.tree.setStyleSheet(f"color: {color};")
        self.effect_box.setStyleSheet(f"QFrame#perkEffect {{ background: rgba(255,255,255,10);"
                                      f" border-left: 3px solid {color}; }}")
        self.effect.setText(option.get("effect") or "-")
        why = ""
        used = option.get("left") == 0 and not option.get("test")
        if option.get("reaction") and not option.get("test"):
            self.what.setText("Used inside a reaction: when you are attacked, pick it in the ⚔ REACT! box "
                              "(or !reagir).")
            why = "Not from here: it's in the REACT! box when an attack comes."
            self.use.setText("✨ USE IT")
        elif option.get("direct"):
            self.what.setText(spec.get("como") or "The app applies it now.")
            self.use.setText("✨ USE IT")
            why = self._direct_params(option, spec)
        elif option.get("test"):
            bonus = option.get("test_bonus") or 3
            self.what.setText(f"Ask the GM: when they approve, +{bonus} goes on your next roll of that test "
                              "(the roll buttons of your panel).")
            self.use.setText("ASK THE GM")
            self._label("WHICH TEST")
            attributes = list(option["test"])
            self.choice_group = self._choices(attributes, [ATTRIBUTE_LABELS.get(name, name) for name in attributes])
            self._note_field("What for? (e.g. 'resisting the explosion')")
        else:
            self.what.setText("Ask the GM: say how you use it; the GM approves or denies it.")
            self.use.setText("ASK THE GM")
            self._note_field("How / on whom?")
        if used:
            why = f"Already used ({option.get('limit')})."
        self.why.setText(why)
        self.use.setEnabled(not why)

    def _note_field(self, placeholder):
        self._label("NOTE FOR THE GM")
        self.note = QLineEdit()
        self.note.setMaxLength(200)
        self.note.setPlaceholderText(placeholder)
        self.params_layout.addWidget(self.note)

    def _direct_params(self, option, spec):
        """The choices a perk the app applies needs. Returns why it can't be used now ('' = it can)."""
        why = ""
        kind = spec.get("alvo")
        if kind:
            self._label("ON WHOM  ·  " + TARGET_LABELS.get(kind, kind).format(alcance=spec.get("alcance") or 4).upper())
            self.target_box = QComboBox()
            for pin in eligible(kind, self.me, self.pins, int(spec.get("alcance") or 4)):
                you = " (you)" if pin["id"] == self.me["id"] else ""
                state = f" · {pin['state']}" if pin.get("state") and pin.get("state") != "INTACT" else ""
                self.target_box.addItem(f"{pin['name']}{you}{state}", pin["id"])
            if not self.target_box.count():
                self.target_box.addItem("— nobody fits right now —", None)
                why = f"Nobody fits: it is used on {TARGET_LABELS.get(kind, kind).format(alcance=spec.get('alcance') or 4)}."
            self.params_layout.addWidget(self.target_box)
        if spec.get("escolhas"):
            self._label("PICK ONE")
            self.choice_group = self._choices(list(spec["escolhas"]))
        if spec.get("rolagem"):
            self._label("ON WHAT")
            self.choice_group = self._choices(["dano", "rolagem"], ["Your last hit that landed",
                                                                    "Your last roll (panel buttons)"])
        if spec.get("quantia"):
            low, high = spec["quantia"]
            self._label(f"HOW MUCH VIDA ({low}-{high})")
            self.amount = QSpinBox()
            self.amount.setRange(int(low), int(high))
            self.amount.setValue(int(high))
            self.amount.setSuffix(" VIDA")
            self.params_layout.addWidget(self.amount)
        if spec.get("condicao"):
            self._label("WHICH CONDITION")
            self.condition_box = QComboBox()
            self.params_layout.addWidget(self.condition_box)
            self._fill_conditions(spec)
            if self.target_box is not None:
                self.target_box.currentIndexChanged.connect(lambda _index, spec=spec: self._fill_conditions(spec))
        # 10.20: what it costs of the turn (1 movement, 1 standard action, free actions).
        actions = self.me.get("actions")
        if spec.get("acao") == "padrao":
            line = QLabel("⚔ Costs your STANDARD ACTION (on your own turn)")
            line.setStyleSheet("color: #ffb36b;")
            self.params_layout.addWidget(line)
            if not actions and not why:
                why = "On your own turn: it costs your standard action."
            elif actions and not actions.get("standard") and not why:
                why = "Your standard action is already used this turn."
        elif spec.get("extra"):
            line = QLabel("✨ A FREE ACTION on your own turn: gives one more standard action, only for "
                          + ("a power" if spec["extra"] == "poder" else "a weapon or an item"))
            line.setStyleSheet("color: #54f5a1;")
            self.params_layout.addWidget(line)
            if not actions and not why:
                why = "On your own turn."
        else:
            line = QLabel("✨ A FREE ACTION")
            line.setStyleSheet("color: #54f5a1;")
            self.params_layout.addWidget(line)
        cost = int(spec.get("fv") or 0)
        if cost:
            have = self.me.get("fv")
            line = QLabel(f"Costs {cost} FV" + (f" (you have {have})" if have is not None else ""))
            line.setStyleSheet("color: #8ab4ff;")
            self.params_layout.addWidget(line)
            if have is not None and int(have) < cost and not why:
                why = f"Not enough FV ({have} of {cost})."
        return why

    def _fill_conditions(self, spec):
        box = self.condition_box
        if box is None:
            return
        box.clear()
        holder = self.me
        if spec.get("condicao") == "ALVO" and self.target_box is not None and self.target_box.currentData() is not None:
            holder = next((pin for pin in self.pins if pin["id"] == self.target_box.currentData()), self.me)
        names = [entry["name"] for entry in holder.get("conditions") or [] if isinstance(entry, dict)]
        names.sort(key=lambda name: name in GOOD)
        if spec.get("condicao") == "VOCE":
            box.addItem("— none (just heal) —", "")
        for name in names:
            box.addItem(name, name)
        if not names and spec.get("condicao") != "VOCE":
            box.addItem("— no condition to remove —", None)

    # ------------------------------------------------------------ the answer
    def _accept(self):
        option = self._option()
        if option is None:
            return
        choice = None
        if self.choice_group is not None and self.choice_group.checkedButton() is not None:
            choice = self.choice_group.checkedButton().value
        if self.condition_box is not None:
            choice = self.condition_box.currentData()
            if choice is None:
                self.why.setText("Pick the condition.")
                return
        target = self.target_box.currentData() if self.target_box is not None else None
        if self.target_box is not None and target is None:
            return
        self._result = {"key": option["key"], "target": target, "choice": choice or None,
                        "amount": self.amount.value() if self.amount is not None else None,
                        "note": self.note.text() if self.note is not None else ""}
        self.accept()

    def result_args(self):
        return self._result


__all__ = ["PerkDialog", "eligible", "how_text"]

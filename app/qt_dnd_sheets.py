"""11.1 Phase 3a: the FICHAS page of a D&D 5e database. Editing changes the
form until SALVAR; PV, espaços, descansos and rolls act at once."""
from __future__ import annotations

import base64
import copy

from PySide6.QtCore import QBuffer, QIODevice, Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox,
    QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

try:
    from .database import is_admin_role
    from .qt_dnd_lists import ListsPanel
    from .systems.dnd5e import features, rules
    from .systems.dnd5e.content import Content
    from .systems.dnd5e.sheets import PLAY_KEYS, SheetService
except ImportError:
    from database import is_admin_role
    from qt_dnd_lists import ListsPanel
    from systems.dnd5e import features, rules
    from systems.dnd5e.content import Content
    from systems.dnd5e.sheets import PLAY_KEYS, SheetService

TEXT_LABELS = {"antecedente": "Antecedente", "alinhamento": "Alinhamento", "idiomas": "Idiomas e proficiências",
               "caracteristicas": "Características e talentos", "personalidade": "Personalidade", "notas": "Notas"}
ONE_LINE = ("antecedente", "alinhamento")


def _spin(low, high, width=70, zero=""):
    spin = QSpinBox()
    spin.setRange(low, high)
    spin.setFixedWidth(width)
    if zero:
        spin.setSpecialValueText(zero)
    return spin


class NewSheetDialog(QDialog):
    """Name, race, class and the six scores (standard array, points or dice)."""

    def __init__(self, parent=None, players=(), options=None):
        """``options``: the database's {"racas", "classes", "antecedentes"}."""
        super().__init__(parent)
        self.options = options or {}
        self.setWindowTitle("NOVA FICHA")
        form = QFormLayout(self)
        self.name = QLineEdit()
        form.addRow("Nome", self.name)
        self.owner = QComboBox()
        for user_id, name in players:
            self.owner.addItem(name, user_id)
        if players:
            form.addRow("Jogador", self.owner)
        self.race, self.klass = QComboBox(), QComboBox()
        for key, item in rules.RACES.items():
            self.race.addItem(item["nome"], key)
        for key, item in rules.CLASSES.items():
            self.klass.addItem(item["nome"], key)
        for combo, field in ((self.race, "racas"), (self.klass, "classes")):
            for item in self.options.get(field, ()):
                if item["source"] == "custom":
                    combo.addItem(item["name"], rules.own_key(item["name"]))
        self.background = QComboBox()
        self.background.addItem("—", None)
        for item in self.options.get("antecedentes", ()):
            self.background.addItem(item["name"], item["name"])
        form.addRow("Raça", self.race)
        form.addRow("Classe", self.klass)
        form.addRow("Antecedente", self.background)
        self.method = QComboBox()
        self.method.addItems(["Valores padrão (15 14 13 12 10 8)", "Compra de pontos (27)", "Rolar 4d6", "Livre"])
        self.method.currentIndexChanged.connect(self._method_changed)
        form.addRow("Atributos", self.method)
        grid = QGridLayout()
        self.scores = {}
        for column, (key, label) in enumerate(rules.ABILITIES.items()):
            grid.addWidget(QLabel(label[:3].upper()), 0, column)
            self.scores[key] = _spin(1, 30)
            self.scores[key].valueChanged.connect(self._preview)
            grid.addWidget(self.scores[key], 1, column)
        form.addRow(grid)
        self.extra_label = QLabel("+1 em atributos à escolha")
        self.extra = [QComboBox(), QComboBox(), QComboBox()]
        extra_row = QHBoxLayout()
        for combo in self.extra:
            for key, label in rules.ABILITIES.items():
                combo.addItem(label, key)
            combo.currentIndexChanged.connect(self._preview)
            extra_row.addWidget(combo)
        self.extra[0].setCurrentIndex(0)
        self.extra[1].setCurrentIndex(1)
        self.extra[2].setCurrentIndex(2)
        form.addRow(self.extra_label, extra_row)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        form.addRow(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self.race.currentIndexChanged.connect(self._preview)
        self._method_changed(0)

    def _method_changed(self, index):
        values = {0: rules.STANDARD_ARRAY, 1: (8,) * 6, 3: (10,) * 6}.get(index) or rules.roll_scores()
        for spin, value in zip(self.scores.values(), values):
            spin.setValue(value)
        self._preview()

    def data(self):
        """The new sheet's data; ValueError says what is wrong."""
        base = {key: spin.value() for key, spin in self.scores.items()}
        if self.method.currentIndex() == 0 and sorted(base.values()) != sorted(rules.STANDARD_ARRAY):
            raise ValueError("Use cada valor padrão uma vez: 15, 14, 13, 12, 10 e 8.")
        if self.method.currentIndex() == 1 and rules.point_cost(base) > 27:
            raise ValueError(f"A compra passou de 27 pontos ({rules.point_cost(base)}).")
        race, klass = self.race.currentData(), self.klass.currentData()
        info, own = self._race(), {"racas": {}, "classes": {}}
        chosen = [combo.currentData() for combo in self.extra[:info.get("escolhe", 0)]]
        made = {"raca": race, "classes": [{"classe": klass, "nivel": 1}],
                "atributos": rules.with_race(base, info, chosen)}
        if race not in rules.RACES:
            own["racas"][race] = info
            traits = info["tracos"]
        else:
            traits = features.RACES[race]
        if klass in rules.CLASSES:
            first = ", ".join(features.gained(klass, 1))
        else:
            own["classes"][klass] = self._option("classes", klass)
            first = own["classes"][klass]["niveis"].get("1", "")
        lines = [f"{self.race.currentText()}: {traits}", f"{self.klass.currentText()} 1: {first}"]
        background = next((item for item in self.options.get("antecedentes", ())
                           if item["name"] == self.background.currentData()), None)
        if background:
            made["antecedente"] = background["name"]
            made["pericias"] = {key: 1 for key in background["data"]["pericias"]}
            lines.append(f"{background['name']}: {background['data']['texto']}")
        return {**made, "proprias": own, "caracteristicas": "\n".join(lines)}

    def _option(self, field, key):
        return next(item["data"] for item in self.options[field] if rules.own_key(item["name"]) == key)

    def _race(self):
        key = self.race.currentData()
        return rules.RACES[key] if key in rules.RACES else self._option("racas", key)

    def _preview(self, *_args):
        if not hasattr(self, "buttons"):              # (still being built)
            return
        count = self._race().get("escolhe", 0) if self.race.currentData() else 0
        for index, widget in enumerate(self.extra):
            widget.setVisible(index < count)
        self.extra_label.setVisible(bool(count))
        try:
            scores = self.data()["atributos"]
            self.status.setText("Com a raça: " + "  ".join(f"{key.upper()} {value}" for key, value in scores.items()))
        except (ValueError, KeyError) as exc:
            self.status.setText(str(exc))

    def _accept(self):
        try:
            self.data()
            if not self.name.text().strip():
                raise ValueError("Dê um nome à ficha.")
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.accept()


class DndSheetsView(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.admin = is_admin_role(main.user["role"])
        self.user_id = int(main.user["id"])
        self.service = SheetService(main.db)
        self.sheet = None
        self.content, self.options = Content(main.db), {}
        self._sheets, self._loading, self._dirty, self._token = [], False, False, None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.refresh_button = self._button(bar, "ATUALIZAR", lambda: self.refresh())
        self.new_button = self._button(bar, "NOVA FICHA", self.new_sheet)
        self.principal_button = self._button(bar, "★ PRINCIPAL", self.make_principal)
        self.lock_button = self._button(bar, "TRANCAR", self.toggle_lock)
        self.delete_button = self._button(bar, "APAGAR", self.delete_sheet)
        self.level_button = self._button(bar, "SUBIR DE NÍVEL", self.level_up)
        self.image_button = self._button(bar, "IMAGEM DO PINO", self.pick_image)
        self.content_button = self._button(bar, "CONTEÚDO", self.open_content)
        self.content_button.setVisible(self.admin)
        if not self.admin:
            self.lock_button.hide()
        bar.addStretch(1)
        self.dirty_label = QLabel("")
        bar.addWidget(self.dirty_label)
        self.save_button = self._button(bar, "SALVAR", self.save)
        layout.addLayout(bar)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.list = QListWidget()
        self.list.setMaximumWidth(260)
        self.list.currentRowChanged.connect(self._picked)
        split.addWidget(self.list)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.body = QWidget()
        self.scroll.setWidget(self.body)
        split.addWidget(self.scroll)
        split.setStretchFactor(1, 1)
        layout.addWidget(split, 1)
        self._build(QVBoxLayout(self.body))
        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self._poll)
        self._fill(None)

    @staticmethod
    def _button(layout, text, action):
        button = QPushButton(text)
        button.clicked.connect(lambda _checked=False: action())
        layout.addWidget(button)
        return button

    # ------------------------------------------------------------ the form
    def _build(self, layout):
        self.title_label = QLabel("")
        self.title_label.setObjectName("title")
        layout.addWidget(self.title_label)
        play = QGroupBox("JOGO")
        box = QVBoxLayout(play)
        self.vitals_label = QLabel("")
        self.vitals_label.setWordWrap(True)
        box.addWidget(self.vitals_label)
        row = QHBoxLayout()
        self.amount = _spin(0, 9999)
        row.addWidget(self.amount)
        self.damage_button = self._button(row, "DANO", lambda: self._vitals("dano"))
        self.heal_button = self._button(row, "CURA", lambda: self._vitals("cura"))
        self.temp_button = self._button(row, "PV TEMP.", lambda: self._vitals("temp"))
        self.death_button = self._button(row, "TESTE CONTRA A MORTE", lambda: self.roll("morte"))
        row.addStretch(1)
        box.addLayout(row)
        row = QHBoxLayout()
        self.hit_die, self.hit_count = QComboBox(), _spin(0, 20)
        row.addWidget(QLabel("Dados de vida"))
        row.addWidget(self.hit_count)
        row.addWidget(self.hit_die)
        self.short_button = self._button(row, "DESCANSO CURTO", lambda: self._rest("curto"))
        self.long_button = self._button(row, "DESCANSO LONGO", lambda: self._rest("longo"))
        row.addStretch(1)
        box.addLayout(row)
        self.slots_box = QHBoxLayout()
        box.addLayout(self.slots_box)
        row = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItems(list(rules.ROLL_MODES))
        row.addWidget(QLabel("Rolar com"))
        row.addWidget(self.mode)
        self._button(row, "INICIATIVA", lambda: self.roll("iniciativa"))
        self.dice = QLineEdit()
        self.dice.setPlaceholderText("2d6+FOR")
        self.dice.setMaximumWidth(140)
        self.dice.returnPressed.connect(lambda: self.roll("dado", self.dice.text()))
        row.addWidget(self.dice)
        row.addStretch(1)
        box.addLayout(row)
        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        box.addWidget(self.result_label)
        layout.addWidget(play)

        abilities = QGroupBox("ATRIBUTOS E RESISTÊNCIAS")
        grid = QGridLayout(abilities)
        self.ability_spins, self.ability_rolls, self.save_rolls = {}, {}, {}
        for column, (key, label) in enumerate(rules.ABILITIES.items()):
            grid.addWidget(QLabel(label), 0, column)
            spin = _spin(1, 30)
            spin.valueChanged.connect(self._changed)
            self.ability_spins[key] = spin
            grid.addWidget(spin, 1, column)
            for store, kind, line in ((self.ability_rolls, "atributo", 2), (self.save_rolls, "save", 3)):
                button = QPushButton("")
                button.clicked.connect(lambda _c=False, kind=kind, key=key: self.roll(kind, key))
                store[key] = button
                grid.addWidget(button, line, column)
        layout.addWidget(abilities)

        skills = QGroupBox("PERÍCIAS")
        grid = QGridLayout(skills)
        self.skill_boxes, self.skill_rolls = {}, {}
        for index, (key, (label, _ability)) in enumerate(rules.SKILLS.items()):
            combo = QComboBox()
            combo.addItems(["—", "proficiente", "especialista"])
            combo.currentIndexChanged.connect(self._changed)
            button = QPushButton(label)
            button.clicked.connect(lambda _c=False, key=key: self.roll("pericia", key))
            self.skill_boxes[key], self.skill_rolls[key] = combo, button
            grid.addWidget(button, index % 6, (index // 6) * 2)
            grid.addWidget(combo, index % 6, (index // 6) * 2 + 1)
        layout.addWidget(skills)

        who = QGroupBox("PERSONAGEM")
        form = QFormLayout(who)
        self.race = QComboBox()
        for key, item in rules.RACES.items():
            self.race.addItem(item["nome"], key)
        self.race.currentIndexChanged.connect(self._changed)
        form.addRow("Raça", self.race)
        self.classes = QTableWidget(0, 3)
        self.classes.setHorizontalHeaderLabels(["Classe", "Nível", "Subclasse"])
        self.classes.setMinimumHeight(130)
        form.addRow("Classes", self.classes)
        row = QHBoxLayout()
        self._button(row, "+ CLASSE", self._add_class)
        self._button(row, "− CLASSE", self._remove_class)
        row.addStretch(1)
        form.addRow("", row)
        self.numbers = {}
        row = QHBoxLayout()
        for key, label, high, zero in (("xp", "XP", 9_999_999, ""), ("ca", "CA", 60, "auto"),
                                       ("pv_max", "PV máximo", 9999, "média"),
                                       ("deslocamento", "Deslocamento (m)", 99, "raça"), ("exaustao", "Exaustão", 6, "")):
            if key == "deslocamento":                       # (10,5 m)
                spin = QDoubleSpinBox()
                spin.setRange(0, high)
                spin.setDecimals(1)
                spin.setSingleStep(1.5)
                spin.setFixedWidth(90)
                spin.setSpecialValueText(zero)
            else:
                spin = _spin(0, high, 90, zero)
            spin.valueChanged.connect(self._changed)
            self.numbers[key] = spin
            row.addWidget(QLabel(label))
            row.addWidget(spin)
        self.inspiration = QCheckBox("Inspiração")
        self.inspiration.toggled.connect(self._changed)
        row.addWidget(self.inspiration)
        row.addStretch(1)
        form.addRow(row)
        layout.addWidget(who)

        attacks = QGroupBox("ATAQUES")
        box = QVBoxLayout(attacks)
        self.attacks = QTableWidget(0, 6)
        self.attacks.setHorizontalHeaderLabels(["Nome", "Atributo", "Proficiente", "Bônus", "Dano", "Tipo"])
        self.attacks.setMinimumHeight(150)
        self.attacks.itemChanged.connect(lambda _item: self._changed())
        box.addWidget(self.attacks)
        row = QHBoxLayout()
        self.attack_pick = QComboBox()
        self.attack_pick.setMinimumWidth(260)
        self.attack_pick.setToolTip("Os ataques salvos na ficha e as armas equipadas do inventário.")
        row.addWidget(self.attack_pick)
        self._button(row, "ATACAR", self._roll_attack)
        self._button(row, "+ ATAQUE", lambda: (self._add_attack({}), self._changed()))
        self._button(row, "− ATAQUE", self._remove_attack)
        row.addStretch(1)
        box.addLayout(row)
        layout.addWidget(attacks)

        self.lists = ListsPanel(self)
        layout.addWidget(self.lists)

        notes = QGroupBox("TEXTO")
        form = QFormLayout(notes)
        self.texts = {}
        for key, label in TEXT_LABELS.items():
            widget = QLineEdit() if key in ONE_LINE else QPlainTextEdit()
            if key not in ONE_LINE:
                widget.setFixedHeight(90)
            widget.textChanged.connect(self._changed)
            self.texts[key] = widget
            form.addRow(label, widget)
        layout.addWidget(notes)
        credit = QLabel(rules.ATTRIBUTION)
        credit.setObjectName("muted")
        credit.setWordWrap(True)
        layout.addWidget(credit)
        layout.addStretch(1)

    def _add_class(self, item=None):
        row = self.classes.rowCount()
        self.classes.insertRow(row)
        combo = QComboBox()
        for key, label in self._choices("classes").items():
            combo.addItem(label, key)
        item = item or {"classe": "guerreiro", "nivel": 1, "subclasse": ""}
        combo.setCurrentIndex(max(0, combo.findData(item["classe"])))
        level = _spin(1, 20)
        level.setValue(item["nivel"])
        subclass = QLineEdit(item["subclasse"])
        combo.currentIndexChanged.connect(self._changed)
        level.valueChanged.connect(self._changed)
        subclass.textChanged.connect(self._changed)
        for column, widget in enumerate((combo, level, subclass)):
            self.classes.setCellWidget(row, column, widget)
        self._changed()

    def _choices(self, field):
        """{key: name}: the SRD's, the GM's and the sheet's own races / classes."""
        base = rules.RACES if field == "racas" else rules.CLASSES
        made = {key: item["nome"] for key, item in base.items()}
        made.update({rules.own_key(item["name"]): item["name"] for item in self.options.get(field, ())
                     if item["source"] == "custom"})
        if self.sheet:
            made.update({key: item["nome"] for key, item in self.sheet["data"]["proprias"][field].items()})
        return made

    def _definitions(self, data):
        """The GM's races / classes the form now uses travel in the sheet."""
        own = data["proprias"]
        for field, keys in (("racas", [data["raca"]]), ("classes", [item["classe"] for item in data["classes"]])):
            for item in self.options.get(field, ()):
                key = rules.own_key(item["name"])
                if key in keys and key not in own[field] and item["source"] == "custom":
                    own[field][key] = item["data"]

    def _remove_class(self):
        if self.classes.rowCount() > 1:
            row = self.classes.currentRow()
            self.classes.removeRow(row if row >= 0 else self.classes.rowCount() - 1)
            self._changed()

    def _add_attack(self, item):
        row = self.attacks.rowCount()
        self.attacks.insertRow(row)
        self.attacks.setItem(row, 0, QTableWidgetItem(item.get("nome", "")))
        ability = QComboBox()
        for key in rules.ABILITIES:
            ability.addItem(key.upper(), key)
        ability.setCurrentIndex(max(0, ability.findData(item.get("atributo", "for"))))
        ability.currentIndexChanged.connect(self._changed)
        self.attacks.setCellWidget(row, 1, ability)
        proficient = QCheckBox()
        proficient.setChecked(bool(item.get("proficiente", True)))
        proficient.toggled.connect(self._changed)
        self.attacks.setCellWidget(row, 2, proficient)
        bonus = _spin(-20, 20)
        bonus.setValue(int(item.get("bonus", 0)))
        bonus.valueChanged.connect(self._changed)
        self.attacks.setCellWidget(row, 3, bonus)
        self.attacks.setItem(row, 4, QTableWidgetItem(item.get("dano", "1d8+FOR")))
        self.attacks.setItem(row, 5, QTableWidgetItem(item.get("tipo", "")))

    def _remove_attack(self):
        row = self.attacks.currentRow()
        if row >= 0:
            self.attacks.removeRow(row)
            self._changed()

    # ------------------------------------------------------------ loading
    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self, quiet=False):
        def load():
            options = {field: self.content.list(kind, self.user_id) for field, kind in (
                ("racas", "raca"), ("classes", "classe"), ("antecedentes", "antecedente"))}
            return self.service.list(self.user_id), options

        def loaded(result):
            sheets, self.options = result
            self._show(sheets)
        self.main._run(load, loaded, "CARREGANDO FICHAS", quiet=quiet, queue=True if quiet else None)

    def _poll(self):
        if self._dirty or not getattr(self.main.auth, "sessionActive", False):
            return

        def seen(token):
            if token != self._token:
                self._token = token
                self.refresh(quiet=True)
        self.main._poll("dnd-sheets", self.service.token, seen, "FICHAS")

    def _show(self, sheets):
        self._sheets = list(sheets)
        if self._dirty:                                    # (never over what is being typed)
            return
        wanted = self.sheet["id"] if self.sheet else None
        self._loading = True
        self.list.clear()
        for sheet in self._sheets:
            mark = ("★ " if sheet["principal"] else "") + ("🔒 " if sheet["locked"] else "")
            item = QListWidgetItem(f"{mark}{sheet['name']}\n{sheet['title']}")
            self.list.addItem(item)
        self._loading = False
        row = next((i for i, sheet in enumerate(self._sheets) if sheet["id"] == wanted),
                   0 if self._sheets else -1)
        self.list.setCurrentRow(row)
        self._fill(self._sheets[row] if row >= 0 else None)

    def _picked(self, row):
        if self._loading or not 0 <= row < len(self._sheets):
            return
        sheet = self._sheets[row]
        if self.sheet and sheet["id"] == self.sheet["id"]:
            return
        if self._dirty and QMessageBox.question(self, "Ficha não salva", "Descartar as mudanças desta ficha?") \
                != QMessageBox.StandardButton.Yes:
            self._loading = True
            self.list.setCurrentRow(next(i for i, s in enumerate(self._sheets) if s["id"] == self.sheet["id"]))
            self._loading = False
            return
        self._fill(sheet)

    def _updated(self, sheet):
        """An action's result: that sheet, as it is now."""
        for index, known in enumerate(self._sheets):
            if known["id"] == sheet["id"]:
                self._sheets[index] = sheet
        if self.sheet and self.sheet["id"] == sheet["id"]:
            if self._dirty:                       # (keep the edits; only the numbers in play change)
                mine, now = self.sheet["data"], sheet["data"]
                if mine["exaustao"] != now["exaustao"]:              # (a long rest)
                    spin = self.numbers["exaustao"]
                    if spin.value() == mine["exaustao"]:
                        spin.setValue(now["exaustao"])
                    mine["exaustao"] = now["exaustao"]
                # (someone else edited it too: the version stays, and SALVAR says so)
                if all(mine[key] == now[key] for key in now if key not in PLAY_KEYS):
                    self.sheet["version"] = sheet["version"]
                for key in PLAY_KEYS:
                    mine[key] = copy.deepcopy(now[key])
                self._fill_play()
            else:
                self._fill(sheet)

    def _fill(self, sheet):
        self.sheet = copy.deepcopy(sheet)
        self._loading = True
        self.body.setEnabled(sheet is not None)
        editable = bool(sheet and sheet["can_edit"])
        for button in (self.principal_button, self.lock_button):
            button.setEnabled(sheet is not None)
        self.image_button.setEnabled(sheet is not None)
        for button in (self.delete_button, self.save_button, self.level_button):
            button.setEnabled(editable)
        self.classes.setRowCount(0)
        self.attacks.setRowCount(0)
        if sheet is None:
            self.title_label.setText("Nenhuma ficha: use NOVA FICHA.")
            self.vitals_label.setText("")
            self.lists.fill(None)
        else:
            data = self.sheet["data"]
            self.lock_button.setText("DESTRANCAR" if sheet["locked"] else "TRANCAR")
            for key, spin in self.ability_spins.items():
                spin.setValue(data["atributos"][key])
            for key, combo in self.skill_boxes.items():
                combo.setCurrentIndex(data["pericias"].get(key, 0))
            self.race.clear()
            for key, label in self._choices("racas").items():
                self.race.addItem(label, key)
            self.race.setCurrentIndex(max(0, self.race.findData(data["raca"])))
            for item in data["classes"]:
                self._add_class(item)
            for key, spin in self.numbers.items():
                spin.setValue(data[key])
            self.inspiration.setChecked(data["inspiracao"])
            for item in data["ataques"]:
                self._add_attack(item)
            for key, widget in self.texts.items():
                widget.setText(data[key]) if key in ONE_LINE else widget.setPlainText(data[key])
            self._fill_play()
        self._loading = False
        self._set_dirty(False)

    def _fill_play(self):
        data = self.sheet["data"]
        d = rules.derived(data)
        self.title_label.setText(f"{self.sheet['name']} — {rules.title(data)}" +
                                 (" · trancada pelo mestre" if self.sheet["locked"] else ""))
        casting = "".join(f" · {rules.class_name(data, c['classe'])}: CD {c['cd']}, ataque {c['ataque']:+d}"
                          for c in d["conjuracao"])
        saves = data["testes_morte"]
        self.vitals_label.setText(
            f"<b>{d['estado']}</b> · PV {data['pv_atual']}/{d['pv_max']}"
            + (f" (+{data['pv_temp']} temp.)" if data["pv_temp"] else "")
            + f" · CA {d['ca']} · iniciativa {d['iniciativa']:+d} · {d['deslocamento']:g} m · proficiência "
            f"{d['proficiencia']:+d} · percepção passiva {d['percepcao_passiva']}{casting}"
            + (f" · morte: {saves['sucessos']} sucesso(s), {saves['falhas']} falha(s)" if not data["pv_atual"] else ""))
        for key in rules.ABILITIES:
            self.ability_rolls[key].setText(f"{d['mods'][key]:+d}")
            self.save_rolls[key].setText(f"resist. {d['saves'][key]:+d}" + (" ●" if d["saves_prof"][key] else ""))
        for key, button in self.skill_rolls.items():
            button.setText(f"{rules.SKILLS[key][0]} {d['pericias'][key]:+d}")
        self.lists.fill(self.sheet)
        picked = self.attack_pick.currentData()
        self.attack_pick.clear()
        for attack in rules.attacks(data):
            self.attack_pick.addItem(f"{attack['nome']} {attack['total']:+d} · {attack['dano']} {attack['tipo']}".rstrip(
                " ·"), attack["nome"])
        self.attack_pick.setCurrentIndex(max(0, self.attack_pick.findData(picked)))
        self.death_button.setEnabled(d["estado"] == "INCONSCIENTE")
        current = self.hit_die.currentData()
        self.hit_die.clear()
        for die, count in d["dados_vida"].items():
            self.hit_die.addItem(f"d{die} ({count - data['dados_vida_usados'].get(die, 0)}/{count})", die)
        self.hit_die.setCurrentIndex(max(0, self.hit_die.findData(current)))
        while self.slots_box.count():
            widget = self.slots_box.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()
        slots = [(circle, f"{circle}º", total, data["espacos_usados"][circle - 1])
                 for circle, total in enumerate(d["espacos"], 1)]
        if d["pacto"]:
            slots.append(("pacto", f"pacto ({d['pacto']['circulo']}º)", d["pacto"]["espacos"], data["pacto_usado"]))
        for circle, label, total, used in slots:
            button = QPushButton(f"{label}: {total - used}/{total}")
            button.setToolTip("Clique: gasta um espaço. Botão direito: devolve.")
            button.clicked.connect(lambda _c=False, circle=circle: self._slot(circle))
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(lambda _p, circle=circle: self._slot(circle, True))
            self.slots_box.addWidget(button)
        if slots:
            self.slots_box.addStretch(1)

    # ------------------------------------------------------------ editing
    def _changed(self, *_args):
        if self._loading or self.sheet is None or not self.sheet["can_edit"]:
            return
        self._set_dirty(True)

    def _set_dirty(self, dirty):
        self._dirty = dirty
        self.dirty_label.setText("Mudanças não salvas" if dirty else "")

    def collect(self):
        data = copy.deepcopy(self.sheet["data"])
        data["atributos"] = {key: spin.value() for key, spin in self.ability_spins.items()}
        data["pericias"] = {key: combo.currentIndex() for key, combo in self.skill_boxes.items()}
        data["raca"] = self.race.currentData()
        data["classes"] = [{"classe": self.classes.cellWidget(row, 0).currentData(),
                            "nivel": self.classes.cellWidget(row, 1).value(),
                            "subclasse": self.classes.cellWidget(row, 2).text()}
                           for row in range(self.classes.rowCount())]
        self._definitions(data)
        data.update({key: spin.value() for key, spin in self.numbers.items()})
        data["inspiracao"] = self.inspiration.isChecked()

        def cell(row, column):
            item = self.attacks.item(row, column)
            return item.text() if item else ""
        data["ataques"] = [{"nome": cell(row, 0), "atributo": self.attacks.cellWidget(row, 1).currentData(),
                            "proficiente": self.attacks.cellWidget(row, 2).isChecked(),
                            "bonus": self.attacks.cellWidget(row, 3).value(), "dano": cell(row, 4),
                            "tipo": cell(row, 5)} for row in range(self.attacks.rowCount())]
        for key, widget in self.texts.items():
            data[key] = widget.text() if key in ONE_LINE else widget.toPlainText()
        # A new level / CON raises the maximum: someone at full PV stays at full.
        if data["pv_atual"] >= rules.max_hp(self.sheet["data"]):
            data["pv_atual"] = None
        return rules.normalize(data)

    def save(self):
        if not self.sheet:
            return
        sheet_id, version, data = self.sheet["id"], self.sheet["version"], self.collect()
        base = copy.deepcopy(self.sheet["data"])

        def saved(sheet):
            self._set_dirty(False)
            self._updated(sheet)
            self.refresh(quiet=True)
        self.main._run(lambda: self.service.update(sheet_id, data, self.user_id, version, base), saved,
                       "SALVANDO FICHA")

    def new_sheet(self):
        players = ()
        if self.admin:
            with self.main.db.connect() as con:
                players = [(int(row["id"]), str(row["display_name"])) for row in con.execute(
                    "SELECT id, display_name FROM users WHERE active=1 ORDER BY display_name").fetchall()]
        dialog = NewSheetDialog(self, players, self.options)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name, data = dialog.name.text(), dialog.data()
        owner = dialog.owner.currentData() if players else None
        self.main._run(lambda: self.service.create(name, data, self.user_id, owner),
                       lambda _sheet: self.refresh(), "CRIANDO FICHA")

    def pick_image(self):
        if not self.sheet:
            return
        path, _kind = QFileDialog.getOpenFileName(self, "Imagem do pino (cancelar tira a atual)", "",
                                                  "Imagens (*.png *.jpg *.jpeg *.webp *.bmp)")
        encoded, sheet_id = "", self.sheet["id"]
        if path:
            image = QImage(path)
            if image.isNull():
                QMessageBox.warning(self, "Imagem", "Não consegui ler essa imagem.")
                return
            image = image.scaled(160, 160, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                 Qt.TransformationMode.SmoothTransformation)
            left, top = (image.width() - 160) // 2, (image.height() - 160) // 2
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            image.copy(left, top, 160, 160).save(buffer, "PNG")
            encoded = base64.b64encode(bytes(buffer.data())).decode("ascii")
        elif QMessageBox.question(self, "Imagem", "Tirar a imagem do pino?") != QMessageBox.StandardButton.Yes:
            return
        self.main._run(lambda: self.service.set_image(sheet_id, encoded, self.user_id), lambda _r: None, "IMAGEM DO PINO")

    def open_content(self):
        try:
            from .qt_dnd_content import ContentDialog
        except ImportError:
            from qt_dnd_content import ContentDialog
        ContentDialog(self.main).exec()
        self.refresh(quiet=True)

    def level_up(self):
        if not self.sheet:
            return
        if self._dirty:
            QMessageBox.information(self, "Subir de nível", "Salve a ficha primeiro.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("SUBIR DE NÍVEL")
        form = QFormLayout(dialog)
        klass, hp = QComboBox(), QComboBox()
        for key, label in self._choices("classes").items():
            klass.addItem(label, key)
        klass.setCurrentIndex(max(0, klass.findData(self.sheet["data"]["classes"][0]["classe"])))
        hp.addItems(["média", "rolar o dado"])
        form.addRow("Classe", klass)
        form.addRow("PV", hp)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.gain_level(klass.currentData(), hp.currentIndex() == 1)

    def gain_level(self, key, rolled=False):
        sheet_id = self.sheet["id"]
        definition = next((item["data"] for item in self.options.get("classes", ())
                           if item["source"] == "custom" and rules.own_key(item["name"]) == key), None)

        def done(result):
            self.result_label.setText(f"{result['sheet']['name']} — {result['texto']}")
            self._updated(result["sheet"])
            self.refresh(quiet=True)
        self.main._run(lambda: self.service.level_up(sheet_id, key, self.user_id, rolled, definition), done,
                       "SUBINDO DE NÍVEL")

    def make_principal(self):
        if self.sheet:
            sheet_id = self.sheet["id"]
            self.main._run(lambda: self.service.set_principal(sheet_id, self.user_id), lambda _s: self.refresh(),
                           "FICHA PRINCIPAL")

    def toggle_lock(self):
        if self.sheet:
            sheet_id, locked = self.sheet["id"], not self.sheet["locked"]
            self.main._run(lambda: self.service.set_locked(sheet_id, locked, self.user_id), lambda _s: self.refresh(),
                           "TRANCANDO FICHA")

    def delete_sheet(self):
        if not self.sheet or QMessageBox.question(
                self, "Apagar ficha", f"Apagar a ficha {self.sheet['name']}? Não dá para desfazer.") \
                != QMessageBox.StandardButton.Yes:
            return
        sheet_id = self.sheet["id"]

        def deleted(_result):
            self._set_dirty(False)
            self.sheet = None
            self.refresh()
        self.main._run(lambda: self.service.delete(sheet_id, self.user_id), deleted, "APAGANDO FICHA")

    # ------------------------------------------------------------ playing
    def _vitals(self, kind):
        if self.sheet:
            sheet_id, amount = self.sheet["id"], self.amount.value()

            def done(sheet):
                if sheet["aviso"]:
                    self.result_label.setText(f"{sheet['name']} — {sheet['aviso']}")
                self._updated(sheet)
            self.main._run_step(lambda: self.service.vitals(sheet_id, kind, amount, self.user_id), done, "PV")

    def _slot(self, circle, give_back=False):
        if self.sheet:
            sheet_id = self.sheet["id"]
            self.main._run_step(lambda: self.service.slot(sheet_id, circle, self.user_id, give_back), self._updated,
                                "ESPAÇO DE MAGIA")

    def _rest(self, kind):
        if not self.sheet:
            return
        sheet_id = self.sheet["id"]
        dice = {self.hit_die.currentData(): self.hit_count.value()} if kind == "curto" and self.hit_count.value() else {}

        def rested(result):
            self.result_label.setText(result["texto"])
            self.hit_count.setValue(0)
            self._updated(result["sheet"])
        self.main._run(lambda: self.service.rest(sheet_id, kind, self.user_id, dice), rested, "DESCANSO")

    def _roll_attack(self):
        if self.attack_pick.currentData():
            self.roll("ataque", self.attack_pick.currentData())

    def roll(self, kind, key=""):
        if not self.sheet:
            return
        sheet_id, mode, name = self.sheet["id"], self.mode.currentText(), self.sheet["name"]
        saved = " (valores salvos)" if self._dirty else ""

        def rolled(result):
            self.result_label.setText(f"{name} — {result['texto']}{saved}")
            if kind == "morte":
                self.refresh(quiet=True)
        self.main._run(lambda: self.service.roll(sheet_id, kind, key, self.user_id, mode), rolled, "ROLANDO")

"""11.1 Phase 3b: MAGIAS, INVENTÁRIO and RECURSOS of the D&D sheet. Everything
here acts at once (it isn't part of SALVAR)."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

try:
    from .systems.dnd5e import equipment, rules
except ImportError:
    from systems.dnd5e import equipment, rules

_ABILITY = {"": "—", **rules.ABILITIES}
_PROFICIENT = {"": "pela classe", "sim": "sim", "nao": "não"}
_ARMOR = {key: label for key, label in equipment.ARMOR_LABELS.items() if key != "escudo"}

# (field, label, kind, extra) of each dialog. kind: text, long, int, kg, bool, choice, props, prof
REACH_FORM = [("forma", "Área", "choice", {"": "— (escolhe o alvo)", "cone": "cone", "linha": "linha", "esfera": "esfera",
                                           "cubo": "cubo", "cilindro": "cilindro"}),
              ("tamanho", "Tamanho da área (m)", "kg", None),
              ("alcance_m", "Alcance em metros (0 = não confere)", "kg", None),
              ("alcance_longo", "Alcance longo (m; 0 = corpo a corpo)", "kg", None),
              ("condicao", "Deixa a condição", "text", None), ("rodadas", "Por quantas rodadas (0 = até tirar)", "int", (0, 99)),
              ("repete", "Repete a resistência no fim de cada turno", "bool", None)]
ITEM_FORM = [("nome", "Nome", "text", None), ("qtd", "Quantidade", "int", (0, 99999)), ("peso", "Peso de cada (kg)", "kg", None),
             ("requer_sintonia", "Precisa de sintonia", "bool", None), ("bonus_ca", "Bônus de CA", "int", (-10, 10)),
             ("bonus_saves", "Bônus nas resistências", "int", (-10, 10)), ("descricao", "Descrição", "long", None)]
WEAPON_FORM = [("dano", "Dano (1d8)", "text", None), ("tipo_dano", "Tipo de dano", "choice", {"": "—", **{
    key: key for key in rules.DAMAGE_TYPES}}), ("versatil", "Dano com duas mãos", "text", None),
               ("alcance", "Alcance", "text", None), ("categoria", "Categoria", "choice", equipment.WEAPON_LABELS),
               ("propriedades", "Propriedades", "props", equipment.PROPERTIES),
               ("proficiente", "Proficiente", "prof", _PROFICIENT), ("bonus", "Bônus mágico", "int", (-10, 10))]
ARMOR_FORM = [("categoria", "Categoria", "choice", _ARMOR), ("ca", "CA", "int", (0, 40)),
              ("for_min", "FOR mínima", "int", (0, 30)), ("furtividade_desv", "Desvantagem em Furtividade", "bool", None),
              ("bonus", "Bônus mágico", "int", (-10, 10))]
SHIELD_FORM = [("ca", "CA que soma", "int", (0, 40)), ("bonus", "Bônus mágico", "int", (-10, 10))]
SPELL_FORM = [("nome", "Nome", "text", None), ("circulo", "Círculo (0 = truque)", "int", (0, 9)),
              ("classe", "Da classe", "choice", {"": "a conjuradora", **{k: c["nome"] for k, c in rules.CLASSES.items()
                                                                        if c["conjura"]}}),
              ("atributo", "Ou pelo atributo", "choice", _ABILITY), ("sempre", "Sempre preparada", "bool", None),
              ("concentracao", "Concentração", "bool", None), ("ritual", "Ritual", "bool", None),
              ("ataque", "Faz ataque mágico", "bool", None), ("save", "Resistência do alvo", "choice", _ABILITY),
              ("meio", "Metade do dano se passar", "bool", None), ("dano", "Dano ou cura (8d6, 1d8+MOD)", "text", None),
              ("cura", "É cura", "bool", None), ("tipo_dano", "Tipo de dano", "choice", {"": "—", **{
                  key: key for key in rules.DAMAGE_TYPES}}), ("por_circulo", "A mais por círculo (1d6)", "text", None),
              ("escala", "Truque cresce com o nível", "bool", None),
              ("raios", "Raios / mísseis (0 = um efeito só)", "int", (0, 20)),
              ("raios_circulo", "Mais raios por círculo", "int", (0, 5)), ("escola", "Escola", "text", None),
              ("tempo", "Tempo de conjuração", "text", None), ("alcance", "Alcance", "text", None),
              ("componentes", "Componentes", "text", None), ("duracao", "Duração", "text", None),
              ("acao", "Custa", "choice", rules.CASTING), *(row for row in REACH_FORM if row[0] != "alcance_longo"),
              ("descricao", "Descrição", "long", None)]
FEATURE_FORM = [("nome", "Nome", "text", None), ("max", "Usos", "int", (1, 999)),
                ("descanso", "Volta no", "choice", rules.RECOVERY), ("descricao", "Descrição", "long", None)]
TITLES = {"inventario": "ITEM", "magias": "MAGIA", "recursos": "RECURSO"}
NEW = {"inventario": {"nome": "Novo"}, "magias": {"nome": "Nova"}, "recursos": {"nome": "Novo"}}


def form_of(field, entry):
    if field == "magias":
        return SPELL_FORM
    if field == "recursos":
        return FEATURE_FORM
    kind = {"arma": WEAPON_FORM, "armadura": ARMOR_FORM, "escudo": SHIELD_FORM}.get(entry["tipo"], [])
    return ITEM_FORM[:3] + kind + ITEM_FORM[3:]


def _whole(text):
    """A number typed in a text field, or None."""
    return int(text) if re.fullmatch(r"[+-]?[0-9]{1,6}", text) else None


class FormDialog(QDialog):
    """A form made of (field, label, kind, extra) rows over a dict."""

    def __init__(self, title, form_rows, data, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.entry = data
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self.fields, self.kinds = {}, {}
        self.extras = {}
        for name, label, kind, extra in form_rows:
            widget = self._widget(kind, extra, self.entry[name])
            self.fields[name], self.kinds[name], self.extras[name] = widget, kind, extra
            form.addRow(label, widget)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.resize(520, min(680, 130 + 34 * len(self.fields)))

    @staticmethod
    def _widget(kind, extra, value):
        if kind == "int":
            widget = QSpinBox()
            widget.setRange(*extra)
            widget.setValue(value)
        elif kind == "kg":
            widget = QDoubleSpinBox()
            widget.setRange(0, 9999)
            widget.setDecimals(3)
            widget.setValue(value)
        elif kind == "bool":
            widget = QCheckBox()
            widget.setChecked(value)
        elif kind in ("choice", "prof"):
            widget = QComboBox()
            for key, label in extra.items():
                widget.addItem(label, key)
            if kind == "prof":
                value = "" if value is None else "sim" if value else "nao"
            if widget.findData(value) < 0:               # (a damage type of the GM's own)
                widget.addItem(str(value), value)
            widget.setCurrentIndex(widget.findData(value))
        elif kind == "props":
            widget = QWidget()
            row = QVBoxLayout(widget)
            row.setContentsMargins(0, 0, 0, 0)
            widget.boxes = {}
            for key, label in extra.items():
                box = QCheckBox(label)
                box.setChecked(key in value)
                widget.boxes[key] = box
                row.addWidget(box)
        elif kind == "long":
            widget = QPlainTextEdit(value)
            widget.setMinimumHeight(90)
        elif kind == "words":
            widget = QLineEdit(", ".join(value))
        elif kind == "bonus":
            widget = QLineEdit(", ".join(f"{extra[key]} {number:+d}" for key, number in value.items()))
        elif kind == "optint":
            widget = QLineEdit("" if value is None else str(value))
        else:
            widget = QLineEdit(value)
        return widget

    @staticmethod
    def _bonuses(text, labels):
        """"Destreza +5, con 3" as {"des": 5, "con": 3}."""
        known = {rules.plain(name): key for key, label in labels.items() for name in (key, label)}
        result = {}
        for part in text.split(","):
            name, _space, number = part.strip().rpartition(" ")
            key = known.get(rules.plain(name))
            if key and _whole(number) is not None:
                result[key] = _whole(number)
        return result

    def values(self):
        result = {}
        for name, widget in self.fields.items():
            kind = self.kinds[name]
            if kind in ("int", "kg"):
                result[name] = widget.value()
            elif kind == "bool":
                result[name] = widget.isChecked()
            elif kind == "choice":
                result[name] = widget.currentData()
            elif kind == "prof":
                result[name] = {"": None, "sim": True, "nao": False}[widget.currentData()]
            elif kind == "props":
                result[name] = [key for key, box in widget.boxes.items() if box.isChecked()]
            elif kind == "long":
                result[name] = widget.toPlainText().strip()
            elif kind == "words":
                result[name] = [part.strip() for part in widget.text().split(",") if part.strip()]
            elif kind == "bonus":
                result[name] = self._bonuses(widget.text(), self.extras[name])
            elif kind == "optint":
                result[name] = _whole(widget.text().strip())
            else:
                result[name] = widget.text().strip()
        return result

    def _accept(self):
        if not self.fields["nome"].text().strip():
            self.fields["nome"].setPlaceholderText("Escreva um nome")
            self.fields["nome"].setFocus()
            return
        self.accept()


class EntryDialog(FormDialog):
    """Add or edit one line of a list of the sheet."""

    def __init__(self, field, entry=None, parent=None):
        entry = entry or {}
        made = rules.make_entry(field, {**NEW[field], **entry})
        super().__init__(("EDITAR " if entry.get("nome") else "NOVO: ") + TITLES[field], form_of(field, made), made, parent)
        if not entry.get("nome"):
            self.fields["nome"].setText("")

    def values(self):
        return {**{key: self.entry[key] for key in ("tipo", "modelo") if key in self.entry}, **super().values()}


class ListsPanel(QWidget):
    COLUMNS = {"inventario": ["Item", "Qtd", "Peso", "Equipado", "Sintonia", ""],
               "magias": ["Magia", "Círculo", "Preparada", "", ""],
               "recursos": ["Recurso", "Usos", "Volta no"]}
    CHECKS = {("inventario", 3): "equipar", ("inventario", 4): "sintonizar", ("magias", 2): "preparar"}

    def __init__(self, view):
        super().__init__()
        self.view, self.sheet, self._loading = view, None, False
        self.tables, self.infos, self.edit_buttons = {}, {}, []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        box = self._group(layout, "MAGIAS", "magias")
        self.prepared_label = QLabel("")
        self.prepared_label.setWordWrap(True)
        box.insertWidget(0, self.prepared_label)
        row = QHBoxLayout()
        self.circle = QComboBox()
        row.addWidget(QLabel("Espaço"))
        row.addWidget(self.circle)
        self.ritual = QCheckBox("ritual")
        row.addWidget(self.ritual)
        self.cast_button = self._button(row, "CONJURAR", self.cast)
        self.drop_button = self._button(row, "LARGAR CONCENTRAÇÃO", lambda: self.act("largar"))
        row.addStretch(1)
        self.edit_buttons.append(self._button(row, "+ DO CATÁLOGO", lambda: self.open_catalogue("magia")))
        self._entry_buttons(row, "magias", "+ MAGIA")
        box.addLayout(row)

        box = self._group(layout, "INVENTÁRIO", "inventario")
        self.load_label = QLabel("")
        self.load_label.setWordWrap(True)
        box.insertWidget(0, self.load_label)
        row = QHBoxLayout()
        self._button(row, "−1", lambda: self.change_quantity(-1))
        self._button(row, "+1", lambda: self.change_quantity(1))
        row.addStretch(1)
        self.edit_buttons.append(self._button(row, "+ DO CATÁLOGO", lambda: self.open_catalogue("item")))
        self.kind = QComboBox()
        for key, label in (("item", "item"), ("arma", "arma"), ("armadura", "armadura"), ("escudo", "escudo")):
            self.kind.addItem(label, key)
        row.addWidget(self.kind)
        self._entry_buttons(row, "inventario", "+ NOVO")
        box.addLayout(row)
        row = QHBoxLayout()
        self.purse_label = QLabel("")
        row.addWidget(self.purse_label)
        self.coin_amount = QSpinBox()
        self.coin_amount.setRange(0, 999_999)
        row.addWidget(self.coin_amount)
        self.coin_kind = QComboBox()
        self.coin_kind.addItems(list(rules.COINS))
        self.coin_kind.setCurrentText("po")
        row.addWidget(self.coin_kind)
        self._button(row, "GANHAR", lambda: self.change_coins(1))
        self._button(row, "GASTAR", lambda: self.change_coins(-1))
        row.addStretch(1)
        box.addLayout(row)

        box = self._group(layout, "RECURSOS (usos por descanso)", "recursos")
        row = QHBoxLayout()
        self._button(row, "USAR", self.use_feature)
        self._button(row, "DEVOLVER", lambda: self.use_feature(True))
        row.addStretch(1)
        self._entry_buttons(row, "recursos", "+ RECURSO")
        box.addLayout(row)

    # ------------------------------------------------------------ building
    def _button(self, layout, text, action):
        button = QPushButton(text)
        button.clicked.connect(lambda _checked=False: action())
        layout.addWidget(button)
        return button

    def _group(self, layout, title, field):
        group = QGroupBox(title)
        box = QVBoxLayout(group)
        table = QTableWidget(0, len(self.COLUMNS[field]))
        table.setHorizontalHeaderLabels(self.COLUMNS[field])
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.setMinimumHeight(170)
        table.itemChanged.connect(lambda item, field=field: self._checked(field, item))
        table.itemSelectionChanged.connect(lambda field=field: self._describe(field))
        box.addWidget(table)
        info = QLabel("")
        info.setWordWrap(True)
        info.setObjectName("muted")
        info.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(info)
        self.tables[field], self.infos[field] = table, info
        layout.addWidget(group)
        return box

    def _entry_buttons(self, row, field, add_text):
        self.edit_buttons += [self._button(row, add_text, lambda: self.add(field)),
                              self._button(row, "EDITAR", lambda: self.edit(field)),
                              self._button(row, "REMOVER", lambda: self.remove(field))]

    # ------------------------------------------------------------ showing
    def fill(self, sheet):
        self.sheet = sheet
        self._loading = True
        data = sheet["data"] if sheet else rules.normalize({})
        d = rules.derived(data)
        spells = sorted(data["magias"], key=lambda s: (s["circulo"], rules.plain(s["nome"])))
        rows = {
            "inventario": [[i["nome"], str(i["qtd"]), f"{i['peso'] * i['qtd']:g} kg", i["equipado"],
                            i["sintonizado"] if i["requer_sintonia"] else None, self._marks(i)]
                           for i in data["inventario"]],
            "magias": [[s["nome"], f"{s['circulo']}º" if s["circulo"] else "truque",
                        s["preparada"] if self._prepares(data, s) else None,
                        "concentração" if s["concentracao"] else "", "ritual" if s["ritual"] else ""]
                       for s in spells],
            "recursos": [[r["nome"], f"{r['max'] - r['usados']}/{r['max']}", rules.RECOVERY[r["descanso"]]]
                         for r in data["recursos"]],
        }
        shown = {**data, "magias": spells}
        for field, lines in rows.items():
            table, selected = self.tables[field], self.selected(field)
            table.setRowCount(0)
            table.setRowCount(len(lines))
            for row, cells in enumerate(lines):
                for column, value in enumerate(cells):
                    cell = QTableWidgetItem("" if isinstance(value, bool) or value is None else value)
                    if isinstance(value, bool):
                        cell.setFlags(cell.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        cell.setCheckState(Qt.CheckState.Checked if value else Qt.CheckState.Unchecked)
                    table.setItem(row, column, cell)
                number = shown[field][row]["id"]
                table.item(row, 0).setData(Qt.ItemDataRole.UserRole, number)
                if number == selected:
                    table.selectRow(row)
        limits = " · ".join(f"{rules.class_name(data, k)}: {v['usadas']}/{v['max']} preparadas"
                            for k, v in d["preparo"].items())
        holding = f"Concentrando em {data['concentracao']}" if data["concentracao"] else ""
        self.prepared_label.setText(" · ".join(text for text in (limits, holding) if text))
        self.prepared_label.setVisible(bool(self.prepared_label.text()))
        self.drop_button.setEnabled(bool(data["concentracao"]))
        self.load_label.setText(f"Carga {d['carga']:g}/{d['carga_max']:g} kg"
                                + "".join(f" · {text}" for text in d["avisos"]))
        self.purse_label.setText("  ".join(f"{key} {data['moedas'][key]}" for key in rules.COINS))
        picked = self.circle.currentData()
        self.circle.clear()
        self.circle.addItem("automático", None)
        for number in range(1, len(d["espacos"]) + 1):
            self.circle.addItem(f"{number}º círculo", number)
        if d["pacto"]:
            self.circle.addItem(f"pacto ({d['pacto']['circulo']}º)", "pacto")
        index = self.circle.findData(picked) if picked is not None else 0
        self.circle.setCurrentIndex(max(0, index))
        for button in self.edit_buttons:
            button.setEnabled(bool(sheet and sheet["can_edit"]))
        self._loading = False
        for field in self.tables:
            self._describe(field)

    @staticmethod
    def _prepares(data, spell):
        return bool(spell["circulo"]) and not spell["sempre"] and not spell["atributo"] \
            and bool(rules.prepares(data, rules._caster_class(data, spell)))

    @staticmethod
    def _marks(item):
        if item["tipo"] == "arma":
            return " ".join(text for text in (item["dano"], item["tipo_dano"], f"{item['bonus']:+d}" if item["bonus"]
                                              else "") if text)
        if item["tipo"] in ("armadura", "escudo"):
            sign = "+" if item["tipo"] == "escudo" else "CA "
            return f"{sign}{item['ca']}" + (f" {item['bonus']:+d}" if item["bonus"] else "")
        return ""

    def selected(self, field):
        table = self.tables[field]
        rows = table.selectionModel().selectedRows() if table.selectionModel() else []
        item = table.item(rows[0].row(), 0) if rows else None
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _entry(self, field):
        """The selected line, or None (it says so in the sheet's result line)."""
        number = self.selected(field)
        if self.sheet is None or number is None:
            self.view.result_label.setText(f"Escolha uma linha em {TITLES[field]}.")
            return None
        return rules.entry(self.sheet["data"], field, number)

    def _describe(self, field):
        if self._loading:
            return
        number, text = self.selected(field), ""
        if self.sheet is not None and number is not None:
            known = rules.entry(self.sheet["data"], field, number)
            parts = []
            if field == "magias":
                numbers = rules.spell_numbers(self.sheet["data"], known)
                parts = [known[key] for key in ("escola", "tempo", "alcance", "componentes", "duracao") if known[key]]
                if known["ataque"]:
                    parts.append(f"ataque {numbers['ataque']:+d}")
                if known["save"]:
                    parts.append(f"resistência de {rules.ABILITIES[known['save']]} CD {numbers['cd']}")
                if known["dano"]:
                    parts.append(f"{'cura' if known['cura'] else 'dano'} {known['dano']} {known['tipo_dano']}".strip())
            elif field == "inventario" and known["tipo"] == "arma":
                parts = [equipment.PROPERTIES[key] for key in known["propriedades"]] + [known["alcance"]]
            text = " · ".join(part for part in parts if part)
            if known["descricao"]:
                text += ("\n" if text else "") + known["descricao"]
        self.infos[field].setText(text)
        self.infos[field].setVisible(bool(text))

    # ------------------------------------------------------------ playing
    def act(self, action, step=False, refused=None, **args):
        if self.sheet is None:
            return
        view, sheet_id = self.view, self.sheet["id"]

        def done(result):
            if result["texto"]:
                view.result_label.setText(f"{result['sheet']['name']} — {result['texto']}")
            view._updated(result["sheet"])
        run = view.main._run_step if step else view.main._run
        run(lambda: view.service.act(sheet_id, action, view.user_id, **args), done, action.upper(), on_error=refused)

    def _checked(self, field, item):
        if self._loading or self.sheet is None:
            return
        action = self.CHECKS.get((field, item.column()))
        if action:
            number = self.tables[field].item(item.row(), 0).data(Qt.ItemDataRole.UserRole)
            self.act(action, step=True, refused=lambda: self.fill(self.sheet), entry_id=number,
                     on=item.checkState() == Qt.CheckState.Checked)

    def cast(self):
        known = self._entry("magias")
        if known:
            # (a cantrip or a ritual spends nothing: the slot picked doesn't matter)
            free = not known["circulo"] or self.ritual.isChecked()
            self.act("conjurar", nome=known["nome"], circulo=None if free else self.circle.currentData(),
                     ritual=self.ritual.isChecked(), modo=self.view.mode.currentText())

    def change_quantity(self, change):
        known = self._entry("inventario")
        if known:
            self.act("quantidade", step=True, entry_id=known["id"], mudanca=change)

    def change_coins(self, sign):
        if self.coin_amount.value():
            self.act("moedas", step=True, tipo=self.coin_kind.currentText(), mudanca=sign * self.coin_amount.value())

    def use_feature(self, give_back=False):
        known = self._entry("recursos")
        if known:
            self.act("recurso", step=True, entry_id=known["id"], devolver=give_back)

    # ------------------------------------------------------------ editing
    def _change(self, operation, label):
        self.view.main._run_step(operation, self.view._updated, label)

    def add(self, field):
        if self.sheet is None:
            return
        dialog = EntryDialog(field, {"tipo": self.kind.currentData()} if field == "inventario" else None, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            sheet_id, values = self.sheet["id"], dialog.values()
            self._change(lambda: self.view.service.add_entry(sheet_id, field, values, self.view.user_id), "ADICIONANDO")

    def open_catalogue(self, kind):
        if self.sheet is None:
            return
        try:
            from .qt_dnd_content import PickDialog
        except ImportError:
            from qt_dnd_content import PickDialog
        casters = [c["classe"] for c in rules.derived(self.sheet["data"])["conjuracao"]]
        PickDialog(self.view.main, kind, self.add_picked, casters[0] if casters and kind == "magia" else "").exec()

    def add_picked(self, kind, item):
        """One of the catalogue's entries goes to the sheet."""
        if self.sheet is None:
            return
        sheet_id, made = self.sheet["id"], {**item["data"], "nome": item["name"]}
        if kind == "magia":
            made["classe"] = next((c["classe"] for c in self.sheet["data"]["classes"]
                                   if c["classe"] in item["data"]["classes"]), "")
        self._change(lambda: self.view.service.add_entry(sheet_id, {"magia": "magias", "item": "inventario"}[kind], made,
                                                         self.view.user_id), "ADICIONANDO")

    def edit(self, field):
        known = self._entry(field)
        if not known:
            return
        dialog = EntryDialog(field, known, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            sheet_id, number, values = self.sheet["id"], known["id"], dialog.values()
            self._change(lambda: self.view.service.edit_entry(sheet_id, field, number, values, self.view.user_id),
                         "EDITANDO")

    def remove(self, field):
        known = self._entry(field)
        if known and QMessageBox.question(self, "Remover", f"Remover {known['nome']} da ficha?") \
                == QMessageBox.StandardButton.Yes:
            sheet_id, number = self.sheet["id"], known["id"]
            self._change(lambda: self.view.service.remove_entry(sheet_id, field, number, self.view.user_id), "REMOVENDO")

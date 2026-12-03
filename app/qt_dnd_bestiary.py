"""11.1 Phase 3c: the GM's D&D bestiary: list, stat block editor, and placing
monsters on the battle map."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPushButton, QSpinBox, QVBoxLayout,
)

try:
    from .qt_dnd_lists import REACH_FORM, FormDialog
    from .systems.dnd5e import monsters, rules
    from .systems.dnd5e.content import Bestiary
except ImportError:
    from qt_dnd_lists import REACH_FORM, FormDialog
    from systems.dnd5e import monsters, rules
    from systems.dnd5e.content import Bestiary

DAMAGE = {"": "—", **{key: key for key in rules.DAMAGE_TYPES}}
ACTION_FORM = [("nome", "Nome", "text", None), ("bonus", "Bônus de ataque (vazio = não ataca)", "optint", None),
               ("save", "Resistência do alvo", "choice", {"": "—", **rules.ABILITIES}), ("cd", "CD", "int", (1, 40)),
               ("meio", "Metade do dano se passar", "bool", None), ("dano", "Dano (2d6+4)", "text", None),
               ("tipo_dano", "Tipo", "choice", DAMAGE), ("dano2", "Dano extra", "text", None),
               ("tipo_dano2", "Tipo do extra", "choice", DAMAGE), *REACH_FORM,
               ("recarga", "Recarrega com (5 = 5 ou 6; 0 = sempre)", "int", (0, 6)),
               ("descricao", "Descrição", "long", None)]
BLOCK_FORM = [("nome", "Nome", "text", None), ("tamanho", "Tamanho", "choice", {key: key for key in monsters.SIZES}),
              ("tipo", "Tipo", "text", None), ("alinhamento", "Alinhamento", "text", None),
              ("nd", "Nível de desafio", "choice", {key: key for key in monsters.CHALLENGE_XP}),
              ("ca", "CA", "int", (0, 60)), ("pv", "PV (média)", "int", (1, 9999)),
              ("pv_dados", "PV em dados (2d8+2)", "text", None), ("deslocamento", "Deslocamento (m)", "kg", None),
              *[(key, label, "int", (1, 30)) for key, label in rules.ABILITIES.items()],
              ("saves", "Resistências (des 5, con 3)", "bonus", rules.ABILITIES),
              ("pericias", "Perícias (furtividade 6)", "bonus", {k: v[0] for k, v in rules.SKILLS.items()}),
              ("resistencias", "Resistente a (fogo, frio)", "words", None),
              ("vulnerabilidades", "Vulnerável a", "words", None), ("imunidades", "Imune a", "words", None),
              ("imune_condicoes", "Imune às condições", "words", None), ("sentidos", "Sentidos", "text", None),
              ("idiomas", "Idiomas", "text", None), ("tracos", "Traços", "long", None),
              ("reacoes", "Reações", "long", None), ("lendarias", "Ações lendárias", "long", None),
              ("descricao", "Descrição", "long", None)]


class MonsterDialog(FormDialog):
    """A stat block and its actions."""

    def __init__(self, name="", block=None, parent=None):
        block = monsters.normalize(block or {})
        super().__init__("MONSTRO", BLOCK_FORM, {**block, **block["atributos"], "nome": name}, parent)
        self.actions = [dict(known) for known in block["acoes"]]
        box = QVBoxLayout()
        box.addWidget(QLabel("AÇÕES"))
        self.action_list = QListWidget()
        self.action_list.setFixedHeight(130)
        self.action_list.itemDoubleClicked.connect(lambda _item: self.edit_action())
        box.addWidget(self.action_list)
        row = QHBoxLayout()
        for text, action in (("+ AÇÃO", self.add_action), ("EDITAR", self.edit_action), ("REMOVER", self.remove_action)):
            button = QPushButton(text)
            button.clicked.connect(lambda _c=False, action=action: action())
            row.addWidget(button)
        row.addStretch(1)
        box.addLayout(row)
        self.layout().insertLayout(1, box)
        self._fill()
        self.resize(560, 760)

    def _fill(self):
        self.action_list.clear()
        for known in self.actions:
            text = f"{known['bonus']:+d}" if known["bonus"] is not None else \
                f"CD {known['cd']} {known['save'].upper()}" if known["save"] else "texto"
            self.action_list.addItem(f"{known['nome']} · {text} · {known['dano']} {known['tipo_dano']}".rstrip(" ·"))

    def add_action(self):
        self._edit(monsters.action({"nome": "", "alcance_m": 1.5}), None)

    def edit_action(self):
        row = self.action_list.currentRow()
        if row >= 0:
            self._edit(self.actions[row], row)

    def _edit(self, known, row):
        dialog = FormDialog("AÇÃO", ACTION_FORM, known, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        made = monsters.action(dialog.values())
        if row is None:
            self.actions.append(made)
        else:
            self.actions[row] = made
        self._fill()

    def remove_action(self):
        row = self.action_list.currentRow()
        if row >= 0:
            del self.actions[row]
            self._fill()

    def result_data(self):
        """(name, block)"""
        values = self.values()
        return values["nome"], monsters.normalize({**values, "atributos": {key: values[key] for key in rules.ABILITIES},
                                                   "acoes": self.actions})


class BestiaryDialog(QDialog):
    """Pick, edit and place monsters (the SRD's and the GM's)."""

    def __init__(self, main, place, parent=None):
        """``place(name, **options)`` puts monsters on the map."""
        super().__init__(parent or main)
        self.main, self.place = main, place
        self.service, self.user_id = Bestiary(main.db), int(main.user["id"])
        self.monsters = []
        self.setWindowTitle("BESTIÁRIO")
        self.resize(560, 620)
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Procurar")
        self.search.textChanged.connect(lambda _text: self._filter())
        layout.addWidget(self.search)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _item: self.edit())
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        for text, action in (("+ MONSTRO", self.add), ("EDITAR", self.edit), ("COPIAR", self.copy),
                             ("APAGAR", self.delete)):
            button = QPushButton(text)
            button.clicked.connect(lambda _c=False, action=action: action())
            row.addWidget(button)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.count = QSpinBox()
        self.count.setRange(1, 20)
        self.kind = QComboBox()
        for key, label in (("ENEMY", "inimigo"), ("ALLY", "aliado")):
            self.kind.addItem(label, key)
        self.hidden, self.rolled = QCheckBox("escondido"), QCheckBox("rolar PV")
        self.place_button = QPushButton("COLOCAR NO MAPA")
        self.place_button.clicked.connect(lambda _c=False: self.place_selected())
        for widget in (self.count, self.kind, self.hidden, self.rolled, self.place_button):
            row.addWidget(widget)
        layout.addLayout(row)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.refresh()

    def refresh(self):
        self.main._run(lambda: self.service.list(self.user_id), self._show, "ABRINDO O BESTIÁRIO")

    def _show(self, found):
        self.monsters = list(found)
        self._filter()

    def _filter(self):
        wanted, current = rules.plain(self.search.text()), self.selected()
        self.shown = [m for m in self.monsters if wanted in rules.plain(m["name"] + " " + m["summary"])]
        self.list.clear()
        for known in self.shown:
            self.list.addItem(f"{known['name']}{' ✎' if known['source'] == 'custom' else ''}\n{known['summary']}")
        row = next((i for i, m in enumerate(self.shown) if current and m["name"] == current["name"]),
                   0 if self.shown else -1)
        self.list.setCurrentRow(row)

    def selected(self):
        row = self.list.currentRow()
        shown = getattr(self, "shown", [])
        return shown[row] if 0 <= row < len(shown) else None

    def _edit(self, name, block, monster_id=None, version=None):
        dialog = MonsterDialog(name, block, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            new_name, data = dialog.result_data()
            self.main._run(lambda: self.service.save(new_name, data, self.user_id, monster_id, version),
                           lambda _m: self.refresh(), "SALVANDO MONSTRO")

    def add(self):
        self._edit("", None)

    def edit(self):
        known = self.selected()
        if known:
            self._edit(known["name"], known["data"], known["id"], known["version"])

    def copy(self):
        known = self.selected()
        if known:
            self._edit(f"{known['name'][:52]} (cópia)", known["data"])

    def delete(self):
        known = self.selected()
        if known and known["id"] is None:
            QMessageBox.information(self, "Bestiário", "Os monstros do SRD não se apagam: edite, e a sua versão vale no lugar.")
        elif known and QMessageBox.question(self, "Apagar", f"Apagar {known['name']} do bestiário?") \
                == QMessageBox.StandardButton.Yes:
            self.main._run(lambda: self.service.delete(known["id"], self.user_id), lambda _r: self.refresh(),
                           "APAGANDO MONSTRO")

    def place_selected(self):
        known = self.selected()
        if known:
            self.place(known["name"], count=self.count.value(), kind=self.kind.currentData(),
                       hidden=self.hidden.isChecked(), roll_hp=self.rolled.isChecked())

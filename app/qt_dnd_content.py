"""11.1 Phase 3d: picking from the D&D content (SRD and the GM's) and the GM's
content editor."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit,
    QPushButton, QVBoxLayout,
)

try:
    from .qt_dnd_bestiary import MonsterDialog
    from .qt_dnd_lists import SPELL_FORM, FormDialog
    from .qt_dnd_lists import form_of as list_form
    from .systems.dnd5e import content, equipment, rules
    from .systems.dnd5e.content import Content
except ImportError:
    from qt_dnd_bestiary import MonsterDialog
    from qt_dnd_lists import SPELL_FORM, FormDialog
    from qt_dnd_lists import form_of as list_form
    from systems.dnd5e import content, equipment, rules
    from systems.dnd5e.content import Content

CLASS_LABELS = {key: item["nome"] for key, item in rules.CLASSES.items()}
SKILL_LABELS = {key: label for key, (label, _ability) in rules.SKILLS.items()}
WEAPON_LABELS = {"simples": "simples", "marcial": "marciais", **{k: w["nome"] for k, w in equipment.WEAPONS.items()}}
# The fields shown as words and what each word may be.
WORDS = {"classes": CLASS_LABELS, "pericias": SKILL_LABELS, "saves": rules.ABILITIES, "armas": WEAPON_LABELS,
         "armaduras": equipment.ARMOR_LABELS}
RACE_FORM = [("nome", "Nome", "text", None), ("bonus", "Bônus (des 2, car 1)", "bonus", rules.ABILITIES),
             ("escolhe", "+1 à escolha em quantos", "int", (0, 3)), ("deslocamento", "Deslocamento (m)", "kg", None),
             ("pv_por_nivel", "PV a mais por nível", "int", (0, 5)), ("pequeno", "Tamanho Pequeno", "bool", None),
             ("armas", "Proficiência com armas", "words", None), ("tracos", "Traços", "long", None)]
CLASS_FORM = [("nome", "Nome", "text", None), ("dado", "Dado de vida", "choice", {6: "d6", 8: "d8", 10: "d10", 12: "d12"}),
              ("saves", "Resistências (duas)", "words", None), ("n_pericias", "Quantas perícias", "int", (0, 18)),
              ("pericias", "Perícias", "words", None), ("subclasse", "Subclasse", "text", None),
              ("conjura", "Conjuração", "choice", {"": "não", "completa": "completa", "meia": "meia", "pacto": "pacto"}),
              ("atributo", "Atributo de conjuração", "choice", rules.ABILITIES),
              ("prepara", "Prepara magias", "choice", {0: "não (conhece)", 1: "atributo + nível", 2: "atributo + metade do nível"}),
              ("ritual", "Conjura rituais", "bool", None), ("armas", "Armas", "words", None),
              ("armaduras", "Armaduras (leve, media, pesada, escudo)", "words", None),
              ("niveis", "Características por nível (1: Nome; Nome)", "long", None)]
TEXT_FORMS = {"subclasse": [("nome", "Nome", "text", None), ("classe", "Classe", "text", None), ("texto", "Texto", "long", None)],
              "antecedente": [("nome", "Nome", "text", None), ("pericias", "Perícias", "words", None),
                              ("texto", "Texto", "long", None)],
              "talento": [("nome", "Nome", "text", None), ("texto", "Texto", "long", None)]}


def form_of(kind, data):
    if kind == "magia":
        return [row for row in SPELL_FORM if row[0] not in ("classe", "atributo", "sempre")] \
            + [("classes", "Classes", "words", None)]
    if kind == "item":
        return list_form("inventario", data)[:-1] + [("categoria_item", "Categoria", "text", None),
                                                    ("preco", "Preço", "text", None), list_form("inventario", data)[-1]]
    return RACE_FORM if kind == "raca" else CLASS_FORM if kind == "classe" else TEXT_FORMS[kind]


def _labels(keys, labels):
    return [labels.get(key, key) for key in keys]


def _keys(words, labels):
    known = {rules.plain(name): key for key, label in labels.items() for name in (key, label)}
    return [known.get(rules.plain(word), word) for word in words]


class _Browser(QDialog):
    """A searchable list of one kind of content, with the chosen one's text."""

    def __init__(self, main, title):
        super().__init__(main)
        self.main, self.user_id, self.service = main, int(main.user["id"]), Content(main.db)
        self.items, self.shown = [], []
        self.setWindowTitle(title)
        self.resize(620, 680)
        self.box = QVBoxLayout(self)
        self.top = QHBoxLayout()
        self.box.addLayout(self.top)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Procurar")
        self.search.textChanged.connect(lambda _text: self.show_items())
        self.box.addWidget(self.search)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(lambda _row: self._describe())
        self.box.addWidget(self.list, 3)
        self.info = QPlainTextEdit()
        self.info.setReadOnly(True)
        self.box.addWidget(self.info, 2)

    def load(self, kind):
        self.main._run(lambda: self.service.list(kind, self.user_id), self._loaded, "CARREGANDO CONTEÚDO")

    def _loaded(self, items):
        self.items = list(items)
        self.show_items()

    def accepts(self, _item):
        return True

    def show_items(self):
        wanted, current = rules.plain(self.search.text()), self.selected()
        self.shown = [item for item in self.items if self.accepts(item)
                      and wanted in rules.plain(item["name"] + " " + item["summary"])]
        self.list.clear()
        for item in self.shown:
            mark = " ✎" if item["source"] == "custom" else ""
            self.list.addItem(f"{item['name']}{mark}" + (f"\n{item['summary']}" if item["summary"] else ""))
        row = next((i for i, item in enumerate(self.shown) if current and item["name"] == current["name"]),
                   0 if self.shown else -1)
        self.list.setCurrentRow(row)
        self._describe()

    def selected(self):
        row = self.list.currentRow()
        return self.shown[row] if 0 <= row < len(self.shown) else None

    def _describe(self):
        item = self.selected()
        self.info.setPlainText(describe(item) if item else "")

    def _close_row(self):
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        self.box.addWidget(close)


def _action(a):
    parts = [f"{a['bonus']:+d}" if a["bonus"] is not None else "", f"CD {a['cd']} {a['save'].upper()}" if a["save"] else "",
             f"{a['dano']} {a['tipo_dano']}".strip(), f"{a['dano2']} {a['tipo_dano2']}".strip(),
             f"{a['forma']} de {a['tamanho']:g} m" if a["forma"] else "", a["condicao"],
             f"recarrega com {a['recarga']}+" if a["recarga"] else ""]
    return f"{a['nome']}: " + " · ".join(text for text in (*parts, a["descricao"]) if text)


def describe(item):
    data, kind = item["data"], item["kind"]
    if kind == "magia":
        head = " · ".join(text for text in (item["summary"], data["tempo"], data["alcance"], data["componentes"],
                                            data["duracao"]) if text)
        numbers = []
        if data["dano"]:
            numbers.append(f"{'cura' if data['cura'] else 'dano'} {data['dano']} {data['tipo_dano']}".strip()
                           + (f", +{data['por_circulo']} por círculo" if data["por_circulo"] else ""))
        if data["save"]:
            numbers.append(f"resistência de {rules.ABILITIES[data['save']]}")
        if data["forma"]:
            numbers.append(f"{data['forma']} de {data['tamanho']:g} m")
        return "\n".join(text for text in (head, " · ".join(numbers), "", data["descricao"]) if text is not None)
    if kind == "item":
        return f"{item['summary']}\n{data['peso']:g} kg\n\n{data['descricao']}"
    if kind == "raca":
        return f"{item['summary']}\n{data['deslocamento']:g} m\n\n{data['tracos']}"
    if kind == "classe":
        return item["summary"] + "\n\n" + "\n".join(f"{level}: {text}" for level, text in data["niveis"].items())
    if kind == "monstro":
        lines = [item["summary"], data["tracos"], *(_action(a) for a in data["acoes"]), data["reacoes"], data["lendarias"]]
        return "\n".join(text for text in lines if text)
    return data["texto"]


class PickDialog(_Browser):
    """Choose a spell or item for a sheet: ``picked(kind, item)``."""

    def __init__(self, main, kind, picked, classe=""):
        super().__init__(main, {"magia": "MAGIAS", "item": "ITENS"}[kind])
        self.kind, self.picked = kind, picked
        self.filter = QComboBox()
        self.filter.addItem("todas as classes" if kind == "magia" else "tudo", "")
        options = CLASS_LABELS if kind == "magia" else {key: key for key in (
            "arma", "armadura", "aventura", "ferramenta", "montaria e veículo", "mágico")}
        for key, label in options.items():
            self.filter.addItem(label, key)
        self.circle = QComboBox()
        self.circle.addItem("todos os círculos", None)
        for number in range(10):
            self.circle.addItem(f"{number}º círculo" if number else "truques", number)
        self.circle.setVisible(kind == "magia")
        self.filter.setCurrentIndex(max(0, self.filter.findData(classe)))
        for combo in (self.filter, self.circle):
            combo.currentIndexChanged.connect(lambda _index: self.show_items())
            self.top.addWidget(combo)
        button = QPushButton("ADICIONAR À FICHA")
        button.clicked.connect(lambda _checked=False: self.pick())
        self.list.itemDoubleClicked.connect(lambda _item: self.pick())
        self.box.addWidget(button)
        self._close_row()
        self.load(kind)

    def accepts(self, item):
        wanted, circle = self.filter.currentData(), self.circle.currentData()
        if self.kind == "item":
            return not wanted or item["data"]["categoria_item"] == wanted
        return (not wanted or wanted in item["data"]["classes"]) and (circle is None or item["data"]["circulo"] == circle)

    def pick(self):
        item = self.selected()
        if item:
            self.picked(self.kind, item)


class ContentDialog(_Browser):
    """GM: everything the database's D&D content has; add, edit, copy, delete."""

    def __init__(self, main):
        super().__init__(main, "CONTEÚDO")
        self.kind = QComboBox()
        for key, label in content.KINDS.items():
            self.kind.addItem(label, key)
        self.kind.currentIndexChanged.connect(lambda _index: self.load(self.kind.currentData()))
        self.top.addWidget(self.kind)
        row = QHBoxLayout()
        for text, action in (("+ NOVO", self.add), ("EDITAR", self.edit), ("COPIAR", self.copy), ("APAGAR", self.delete)):
            button = QPushButton(text)
            button.clicked.connect(lambda _checked=False, action=action: action())
            row.addWidget(button)
        self.box.addLayout(row)
        note = QLabel("✎ é o seu. Editar algo do SRD cria a sua versão, que vale no lugar; apagá-la traz o original de volta.")
        note.setWordWrap(True)
        self.credit = QLabel(rules.ATTRIBUTION)
        self.credit.setObjectName("muted")
        self.credit.setWordWrap(True)
        self.box.addWidget(note)
        self.box.addWidget(self.credit)
        self._close_row()
        self.load(self.kind.currentData())

    @staticmethod
    def flat(kind, name, data):
        """The entry as the form shows it."""
        made = {**data, "nome": name}
        for field, labels in WORDS.items():
            if field in made and isinstance(made[field], list):
                made[field] = _labels(made[field], labels)
        if kind == "classe":
            made["niveis"] = "\n".join(f"{level}: {text}" for level, text in data["niveis"].items())
        if kind == "subclasse":
            made["classe"] = CLASS_LABELS.get(data["classe"], data["classe"])
        return made

    @staticmethod
    def unflat(kind, values, original):
        made = {**original, **values}
        for field, labels in WORDS.items():
            if field in values and isinstance(values[field], list):
                made[field] = _keys(values[field], labels)
        if kind == "magia":
            own = {word if word in rules.CLASSES or word.startswith("x_") else rules.own_key(word)
                   for word in made["classes"]}
            made["classes"] = sorted(own)
        if kind == "classe":
            levels = {}
            for line in values["niveis"].splitlines():
                level, _colon, text = line.partition(":")
                if level.strip().isdigit():
                    levels[str(int(level))] = text.strip()
            made["niveis"] = levels
        if kind == "subclasse":
            made["classe"] = _keys([values["classe"]], CLASS_LABELS)[0]
        return made

    def _edit(self, name, data, entry_id=None, version=None):
        kind = self.kind.currentData()
        if kind == "monstro":
            dialog = MonsterDialog(name, data, self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            new_name, values = dialog.result_data()
        else:
            clean = content.normalize(kind, {**data, "nome": name or "Novo"})
            dialog = FormDialog(content.KINDS[kind].upper(), form_of(kind, clean), self.flat(kind, name, clean), self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            values = self.unflat(kind, dialog.values(), clean)
            new_name = values["nome"]
        self.main._run(lambda: self.service.save(kind, new_name, values, self.user_id, entry_id, version),
                       lambda _made: self.load(kind), "SALVANDO CONTEÚDO")

    def add(self):
        self._edit("", {})

    def edit(self):
        item = self.selected()
        if item:
            self._edit(item["name"], item["data"], item["id"], item["version"])

    def copy(self):
        item = self.selected()
        if item:
            self._edit(f"{item['name'][:50]} (cópia)", item["data"])

    def delete(self):
        item, kind = self.selected(), self.kind.currentData()
        if not item:
            return
        if item["id"] is None:
            QMessageBox.information(self, "Conteúdo", "O conteúdo do SRD não se apaga: edite-o, e a sua versão vale no lugar.")
        elif QMessageBox.question(self, "Apagar", f"Apagar {item['name']}?" + (
                " O original do SRD volta." if item["replaces"] else "")) == QMessageBox.StandardButton.Yes:
            self.main._run(lambda: self.service.delete(kind, item["id"], self.user_id), lambda _r: self.load(kind),
                           "APAGANDO CONTEÚDO")

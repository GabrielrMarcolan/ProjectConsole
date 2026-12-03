"""11.1 Phase 3c: the side panel of a D&D battle. The page itself (map, fog,
doors, turn order, log) is the shared one; this replaces its Motus boxes."""
from __future__ import annotations

import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

try:
    from .database import is_admin_role
    from .qt_dnd_bestiary import BestiaryDialog
    from .qt_dnd_content import describe
    from .systems.dnd5e import combat, monsters, rules
    from .systems.dnd5e.sheets import SheetService
except ImportError:
    from database import is_admin_role
    from qt_dnd_bestiary import BestiaryDialog
    from qt_dnd_content import describe
    from systems.dnd5e import combat, monsters, rules
    from systems.dnd5e.sheets import SheetService

COVERS = (("cobertura automática", None), ("sem cobertura", ""), ("meia (+2)", "meia"), ("três quartos (+5)", "tres_quartos"))
TAKE = (("correr", "CORRER"), ("desengajar", "DESENGAJAR"), ("esquivar", "ESQUIVAR"), ("ajudar", "AJUDAR"),
        ("esconder", "ESCONDER"), ("levantar", "LEVANTAR"))


class DndBattlePanel(QFrame):
    def __init__(self, main):
        super().__init__()
        self.main, self.board = main, main.battle_board
        self.admin, self.user_id = is_admin_role(main.user["role"]), int(main.user["id"])
        self.pin, self.aim = None, None
        self.targets = []                    # the targets picked one by one for a spell
        self.sheets = SheetService(main.db)
        self._buttons = {}
        self._signature = None
        self.setObjectName("battleMeBox")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(6)
        self.name_label, self.stats_label = QLabel("Escolha um pino no mapa."), QLabel("")
        self.name_label.setObjectName("battleMeName")
        for label in (self.name_label, self.stats_label):
            label.setWordWrap(True)
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)
        self.stats_label.setTextFormat(Qt.TextFormat.RichText)
        box.addWidget(self.name_label)
        box.addWidget(self.stats_label)
        self.initiative_button = self._button(box, "🎲  ROLAR INICIATIVA", main.roll_my_initiative)
        self.death_button = self._button(box, "TESTE CONTRA A MORTE", lambda: self._do(
            lambda battle, pin_id: battle.death_save(pin_id, self.user_id), "TESTE CONTRA A MORTE"))
        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        self.result_label.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self.result_label)

        self.acting = QWidget()
        act = QVBoxLayout(self.acting)
        act.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.mode, self.cover = QComboBox(), QComboBox()
        self.mode.addItems(list(rules.ROLL_MODES))
        for label, key in COVERS:
            self.cover.addItem(label, key)
        row.addWidget(self.mode)
        row.addWidget(self.cover)
        act.addLayout(row)
        self.reactions = QVBoxLayout()
        act.addLayout(self.reactions)
        act.addWidget(self._muted("ATAQUES E AÇÕES: escolha um e clique no alvo"))
        self.attacks = QVBoxLayout()
        act.addLayout(self.attacks)
        self.offhand = QCheckBox("segunda mão (ação bônus)")
        act.addWidget(self.offhand)
        self.spell_box = QWidget()
        spells = QVBoxLayout(self.spell_box)
        spells.setContentsMargins(0, 0, 0, 0)
        spells.addWidget(self._muted("MAGIAS"))
        self.spell, self.circle = QComboBox(), QComboBox()
        spells.addWidget(self.spell)
        row = QHBoxLayout()
        row.addWidget(self.circle)
        self.ritual, self.on_self = QCheckBox("ritual"), QCheckBox("em mim")
        row.addWidget(self.ritual)
        row.addWidget(self.on_self)
        spells.addLayout(row)
        self.several = QCheckBox("vários alvos (clique em cada um, depois CONJURAR de novo)")
        self.several.toggled.connect(lambda _on: self._forget_targets())
        spells.addWidget(self.several)
        self.cast_button = self._button(spells, "CONJURAR", self.start_cast)
        self.spell.currentIndexChanged.connect(lambda _index: self._forget_targets())
        act.addWidget(self.spell_box)
        act.addWidget(self._muted("OUTRAS AÇÕES"))
        self.bonus = QCheckBox("com a ação bônus")
        grid = QVBoxLayout()
        for start in range(0, len(TAKE), 3):
            row = QHBoxLayout()
            for key, label in TAKE[start:start + 3]:
                self._buttons[key] = self._button(row, label, lambda key=key: self.take(key))
            grid.addLayout(row)
        act.addLayout(grid)
        act.addWidget(self.bonus)
        row = QHBoxLayout()
        self.check = QComboBox()
        for key, label in rules.ABILITIES.items():
            self.check.addItem(label, ("atributo", key))
        for key, label in rules.ABILITIES.items():
            self.check.addItem(f"Resistência de {label}", ("save", key))
        for key, (label, _ability) in rules.SKILLS.items():
            self.check.addItem(label, ("pericia", key))
        row.addWidget(self.check, 1)
        self._button(row, "ROLAR", self.roll_check)
        act.addLayout(row)
        row = QHBoxLayout()
        self.amount, self.damage_type = QSpinBox(), QComboBox()
        self.amount.setRange(0, 9999)
        self.damage_type.addItem("—", "")
        for key in rules.DAMAGE_TYPES:
            self.damage_type.addItem(key, key)
        row.addWidget(self.amount)
        row.addWidget(self.damage_type)
        act.addLayout(row)
        row = QHBoxLayout()
        for key, label in (("dano", "DANO"), ("cura", "CURA"), ("temp", "PV TEMP.")):
            self._button(row, label, lambda key=key: self.apply(key))
        act.addLayout(row)
        box.addWidget(self.acting)
        self.block_button = self._button(box, "BLOCO DE ESTATÍSTICAS", self.open_block)
        self.block_button.hide()
        self.aim_label = self._muted("")
        box.addWidget(self.aim_label)
        if self.admin:
            self._button(box, "⏭  PRÓXIMO TURNO", main.next_battle_turn)
            self._button(box, "BESTIÁRIO", self.open_bestiary)
            self.shared = QCheckBox("Todos os jogadores veem esta batalha")
            self.shared.clicked.connect(lambda checked: self._share(checked))
            box.addWidget(self.shared)
        self.board.attackRequested.connect(self.fire)
        self.board.targetingCancelled.connect(self._cancelled)
        self.acting.hide()
        for button in (self.initiative_button, self.death_button):
            button.hide()

    @staticmethod
    def _button(layout, text, action):
        button = QPushButton(text)
        button.clicked.connect(lambda _checked=False: action())
        layout.addWidget(button)
        return button

    @staticmethod
    def _muted(text):
        label = QLabel(text)
        label.setObjectName("muted")
        label.setWordWrap(True)
        return label

    # ------------------------------------------------------------ showing
    def show_pin(self, selected):
        """The pin acting: the GM's selected one; a player's own."""
        state = self.main._battle_state or {}
        session = state.get("session") or {}
        own = [pin for pin in state.get("pins") or [] if pin.get("own")]
        if self.admin:
            pin = selected
            self.shared.setChecked(bool(session.get("shared")))
        else:
            pin = selected if selected and selected.get("own") else own[0] if own else None
        if self.aim and (pin is None or pin["id"] != self.aim["pin"]):
            self.cancel()
        if self.pin and (pin is None or pin["id"] != self.pin["id"]):
            self._forget_targets()
        self.pin = pin
        self.block_button.setVisible(bool(self.admin and ((pin or {}).get("dnd") or {}).get("bloco")))
        live = session.get("status") == "BATTLE"
        dnd = (pin or {}).get("dnd") or {}
        self.acting.setVisible(bool(pin and live and "ataques" in dnd))
        self.initiative_button.setVisible(bool(not self.admin and pin and pin.get("awaiting_roll")))
        self.death_button.setVisible(bool(live and dnd.get("estado") == "INCONSCIENTE"))
        if pin is None:
            self.name_label.setText("Escolha um pino no mapa.")
            self.stats_label.setText("")
            return
        self.name_label.setText(pin["name"])
        bits = []
        if pin.get("hp") is not None:
            bits.append(f"PV <b>{pin['hp']}</b>/{pin['max_hp']}"
                        + (f" (+{dnd['pv_temp']})" if dnd.get("pv_temp") else ""))
        if dnd.get("ca") is not None:
            bits.append(f"CA {dnd['ca']}")
        if pin.get("move_left") is not None:
            bits.append(f"{pin['move_left']} quadrados ({pin['move_left'] * rules.SQUARE:g} m)")
        turn = dnd.get("turno")
        lines = [" · ".join(bits)]
        if turn and live:
            lines.append(" · ".join(f"{label} {'usada' if turn[key] else 'livre'}" for key, label in (
                ("acao", "ação"), ("bonus", "bônus"), ("reacao", "reação"))) +
                (f" · mais {turn['ataques']} ataque(s)" if turn["ataques"] else ""))
        if dnd.get("concentracao"):
            lines.append("Concentrando em " + html.escape(dnd["concentracao"]))
        if dnd.get("estado") in ("INCONSCIENTE", "ESTÁVEL", "MORTO"):
            saves = dnd.get("testes_morte") or {"sucessos": 0, "falhas": 0}
            lines.append(f"{dnd['estado']} · {saves['sucessos']} sucesso(s), {saves['falhas']} falha(s)")
        if pin.get("conditions"):
            lines.append("<span style='color:#ffb36b'>" + "<br>".join(
                html.escape(entry["name"] + (f" — {combat.TEXT[entry['name']]}" if entry["name"] in combat.TEXT else ""))
                for entry in pin["conditions"]) + "</span>")
        self.stats_label.setText("<br>".join(line for line in lines if line))
        signature = repr((pin["id"], dnd.get("ataques"), dnd.get("magias"), dnd.get("oportunidades"),
                          dnd.get("espacos"), dnd.get("espacos_usados"), dnd.get("pacto"), dnd.get("pacto_usado"), live))
        if signature != self._signature:             # (a poll never resets what is being picked)
            self._signature = signature
            self._fill(dnd, state)

    @staticmethod
    def _clear(layout):
        while layout.count():
            widget = layout.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()

    def _fill(self, dnd, state):
        self._clear(self.attacks)
        self._clear(self.reactions)
        for known in dnd.get("ataques") or []:
            button = QPushButton(f"{known['nome']}{'  ⌖' if known['area'] else ''}   {known['texto']}")
            button.setStyleSheet("QPushButton { text-align: left; padding: 5px 8px; }")
            button.setToolTip(known.get("descricao") or "")
            button.clicked.connect(lambda _c=False, known=known: self.start_attack(known))
            self.attacks.addWidget(button)
        names = {pin["id"]: pin["name"] for pin in state.get("pins") or []}
        melee = next((a for a in dnd.get("ataques") or [] if a["corpo"]), None)
        for target in dnd.get("oportunidades") or []:
            if target in names and melee:
                button = QPushButton(f"⚔ ATAQUE DE OPORTUNIDADE: {names[target]}")
                button.clicked.connect(lambda _c=False, target=target, name=melee["nome"]: self._attack(
                    name, target, reacao=True))
                self.reactions.addWidget(button)
        picked, self_circle = self.spell.currentText(), self.circle.currentData()
        self.spell.clear()
        for known in dnd.get("magias") or []:
            self.spell.addItem(f"{known['nome']} ({known['circulo']}º)" if known["circulo"] else f"{known['nome']} (truque)",
                               known)
        self.spell.setCurrentIndex(max(0, self.spell.findText(picked)))
        self.spell_box.setVisible(bool(dnd.get("magias")))
        self.circle.clear()
        self.circle.addItem("espaço automático", None)
        for number, total in enumerate(dnd.get("espacos") or [], 1):
            self.circle.addItem(f"{number}º ({total - dnd['espacos_usados'][number - 1]}/{total})", number)
        if dnd.get("pacto"):
            self.circle.addItem(f"pacto ({dnd['pacto']['espacos'] - dnd['pacto_usado']}/{dnd['pacto']['espacos']})", "pacto")
        self.circle.setCurrentIndex(max(0, self.circle.findData(self_circle)) if self_circle is not None else 0)

    # ------------------------------------------------------------ aiming
    def _start(self, kind, ability, text, **data):
        if self.pin is None:
            return
        self.aim = {"pin": self.pin["id"], "kind": kind, **data}
        self.board.set_attack(self.pin["id"], ability)
        self.board.setFocus()
        self.aim_label.setText(f"🎯 {text}: clique no mapa (Esc cancela).")

    def cancel(self):
        aim, self.aim = self.aim, None
        self.aim_label.setText("")
        if aim and self.board.attack and self.board.attack[0] == aim["pin"]:
            self.board.set_attack(None, None)

    def _forget_targets(self):
        self.targets = []
        self.cast_button.setText("CONJURAR")

    def block_text(self):
        block = ((self.pin or {}).get("dnd") or {}).get("bloco")
        if not block:
            return ""
        return describe({"kind": "monstro", "data": block, "summary": monsters.summary(block)})

    def open_block(self):
        dialog = QDialog(self.main)
        dialog.setWindowTitle(self.pin["name"])
        dialog.resize(520, 620)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit(self.block_text())
        text.setReadOnly(True)
        layout.addWidget(text)
        dialog.exec()

    def _cancelled(self):
        self._forget_targets()
        self.aim = None
        self.aim_label.setText("")

    def start_attack(self, known):
        if known["area"]:
            self._start("acao", known["area"], known["nome"], nome=known["nome"], area=True)
        elif known["tipo"] == "save":
            self._start("acao", combat.target_ability(known["alcance"] or 60), known["nome"], nome=known["nome"])
        elif known["tipo"] == "ataque":
            self._start("ataque", combat.target_ability(known["alcance"] or 60), known["nome"], nome=known["nome"])
        else:
            self._do(lambda battle, pin_id: battle.action(pin_id, known["nome"], self.user_id), known["nome"])

    def start_cast(self):
        known = self.spell.currentData()
        if not known or self.pin is None:
            return
        data = {"nome": known["nome"], "circulo": self.circle.currentData() if known["circulo"]
                and not self.ritual.isChecked() else None, "ritual": self.ritual.isChecked()}
        if self.several.isChecked() and known["alvo"] and not known["area"]:
            if self.on_self.isChecked() and self.pin["id"] not in self.targets:
                self.targets.append(self.pin["id"])
            if self.targets and (self.aim is None or self.aim.get("kind") == "magia"):
                targets = list(self.targets)
                if self.aim is not None or self.on_self.isChecked() or targets:
                    self._forget_targets()
                    self.cancel()
                    self._cast(data, alvos=targets)
                    return
            self._start("magia", combat.target_ability(known["alcance"] or 60), known["nome"], several=True, **data)
            return
        if self.on_self.isChecked():
            self._cast(data, alvos=[self.pin["id"]])
        elif known["area"]:
            self._start("magia", known["area"], known["nome"], area=True, **data)
        elif known["alvo"]:
            self._start("magia", combat.target_ability(known["alcance"] or 60), known["nome"], **data)
        else:
            self._cast(data)

    def fire(self, x, y):
        """A tile was clicked while aiming."""
        aim = self.aim
        if not aim or not self.board.attack or self.board.attack[0] != aim["pin"]:
            return
        target = next((pin for pin in self.board.pins if (int(pin["grid_x"]), int(pin["grid_y"])) == (x, y)
                       and pin["id"] != aim["pin"]), None)
        if not aim.get("area") and target is None:
            self.result_label.setText("Não há ninguém aí.")
            return
        if aim.get("several"):
            if target["id"] not in self.targets:
                self.targets.append(target["id"])
            self.cast_button.setText(f"CONJURAR ({len(self.targets)})")
            self.board.set_attack(aim["pin"], self.board.attack[1])      # (keep aiming)
            return
        self.cancel()
        if aim["kind"] == "ataque":
            self._attack(aim["nome"], target["id"], secundaria=self.offhand.isChecked())
        elif aim["kind"] == "ajudar":
            self._do(lambda battle, pin_id: battle.take(pin_id, "ajudar", self.user_id, self.bonus.isChecked(),
                                                        target["id"]), "AJUDAR")
        else:
            where = {"aim": (x, y)} if aim.get("area") else {"alvos": [target["id"]]}
            if aim["kind"] == "acao":
                self._do(lambda battle, pin_id: battle.action(pin_id, aim["nome"], self.user_id, **where), aim["nome"])
            else:
                self._cast(aim, **where)

    # ------------------------------------------------------------ doing
    def _do(self, operation, label):
        if self.pin is None:
            return
        main, pin_id = self.main, self.pin["id"]

        def done(result):
            if isinstance(result, dict) and result.get("texto"):
                self.result_label.setText(result["texto"])
            main.load_session_state()
            main._post_battle_events()
        main._run_step(lambda: operation(main.battle, pin_id), done, label)

    def _attack(self, name, target_id, reacao=False, secundaria=False):
        mode, cover = self.mode.currentText(), self.cover.currentData()
        self._do(lambda battle, pin_id: battle.attack(pin_id, name, target_id, self.user_id, mode, cover, reacao,
                                                      secundaria), name)

    def _cast(self, data, alvos=(), aim=None):
        mode = self.mode.currentText()
        self._do(lambda battle, pin_id: battle.cast(pin_id, data["nome"], self.user_id, alvos, aim, data["circulo"],
                                                    data["ritual"], mode), data["nome"])

    def take(self, key):
        if key == "ajudar":
            self._start("ajudar", combat.target_ability(1), "AJUDAR")
            return
        bonus = self.bonus.isChecked()
        self._do(lambda battle, pin_id: battle.take(pin_id, key, self.user_id, bonus), key.upper())

    def roll_check(self):
        kind, key = self.check.currentData()
        mode = self.mode.currentText()
        self._do(lambda battle, pin_id: battle.check(pin_id, kind, key, self.user_id, mode), "ROLANDO")

    def apply(self, kind):
        amount, tipo = self.amount.value(), self.damage_type.currentData()
        if amount:
            self._do(lambda battle, pin_id: battle.apply(pin_id, kind, amount, self.user_id, tipo), kind.upper())

    # ------------------------------------------------------------ GM
    def _share(self, shared):
        session_id, main = self.main._session_id(), self.main
        if session_id is not None:
            main._battle_call(lambda: main.battle.set_shared(session_id, shared, self.user_id), "BATALHA")

    def open_bestiary(self):
        main, session_id = self.main, self.main._session_id()

        def place(name, **options):
            if session_id is None:
                self.result_label.setText("Crie ou escolha uma sessão primeiro.")
                return
            main._battle_call(lambda: main.battle.add_monsters(session_id, name, self.user_id, **options),
                              "COLOCANDO MONSTROS")
        BestiaryDialog(main, place).exec()

    def add_pin(self, session_id):
        """ADD PIN: a sheet, or a plain pin (monsters come from BESTIÁRIO)."""
        main, service = self.main, SheetService(self.main.db)
        main._run(lambda: service.list(self.user_id), lambda sheets: self._add_dialog(session_id, sheets),
                  "CARREGANDO FICHAS")

    def _add_dialog(self, session_id, sheets):
        dialog = AddPinDialog(sheets, self.main)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values, main = dialog.values(), self.main
        if values["sheet_id"] is not None:
            main._battle_call(lambda: main.battle.add_sheet(session_id, values["sheet_id"], self.user_id,
                                                            values["kind"], values["hidden"]), "PINO")
        else:
            main._battle_call(lambda: main.battle.add_pin(session_id, values["kind"], values["name"], self.user_id,
                                                          max_hp=values["hp"], hidden=values["hidden"]), "PINO")


class AddPinDialog(QDialog):
    def __init__(self, sheets, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PINO")
        form = QFormLayout(self)
        self.sheet, self.kind, self.name, self.hp = QComboBox(), QComboBox(), QLineEdit(), QSpinBox()
        for known in sheets:
            self.sheet.addItem(f"{known['name']} — {known['title']}", known["id"])
        self.sheet.addItem("(sem ficha)", None)
        for key, label in (("PLAYER", "jogador"), ("ALLY", "aliado"), ("ENEMY", "inimigo")):
            self.kind.addItem(label, key)
        self.hp.setRange(1, 9999)
        self.hp.setValue(10)
        self.hidden = QCheckBox("escondido dos jogadores")
        for label, widget in (("Ficha", self.sheet), ("Tipo", self.kind), ("Nome", self.name), ("PV", self.hp),
                              ("", self.hidden)):
            form.addRow(label, widget)
        self.sheet.currentIndexChanged.connect(lambda _i: self._changed())
        self._changed()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _changed(self):
        plain = self.sheet.currentData() is None
        self.name.setEnabled(plain)
        self.hp.setEnabled(plain)

    def _accept(self):
        if self.sheet.currentData() is None and not self.name.text().strip():
            self.name.setFocus()
            return
        self.accept()

    def values(self):
        return {"sheet_id": self.sheet.currentData(), "kind": self.kind.currentData(), "name": self.name.text().strip(),
                "hp": self.hp.value(), "hidden": self.hidden.isChecked()}

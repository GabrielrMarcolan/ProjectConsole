"""FICHAS attack editor: build an ability out of the targeting engine's
properties and try it on a small practice map before saving."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QSpinBox,
    QVBoxLayout, QWidget,
)

try:
    from .qt_session import EFFECT_COLORS, TARGET_COLORS
    from .targeting import (
        AFFECT_LABELS, AFFECTS, AIM_LABELS, AIM_MODES, AOE_LABELS, AOE_SHAPES, BASE, COLLISION_LABELS,
        COLLISIONS, EFFECT_LABELS, EFFECTS, KIND_FIELDS, KIND_LABELS, KINDS, MAX_DURATION, MAX_JUMPS, MAX_RANGE,
        MAX_SIZE, MAX_WIDTH, PRESETS, TRAJECTORIES, TRAJECTORY_LABELS, Board, ability_text, clean_ability,
        effect_cells, resolve, target_tiles,
    )
except ImportError:
    from qt_session import EFFECT_COLORS, TARGET_COLORS
    from targeting import (
        AFFECT_LABELS, AFFECTS, AIM_LABELS, AIM_MODES, AOE_LABELS, AOE_SHAPES, BASE, COLLISION_LABELS,
        COLLISIONS, EFFECT_LABELS, EFFECTS, KIND_FIELDS, KIND_LABELS, KINDS, MAX_DURATION, MAX_JUMPS, MAX_RANGE,
        MAX_SIZE, MAX_WIDTH, PRESETS, TRAJECTORIES, TRAJECTORY_LABELS, Board, ability_text, clean_ability,
        effect_cells, resolve, target_tiles,
    )

PRACTICE_COLS, PRACTICE_ROWS = 15, 11
PRACTICE_ORIGIN = (3, 5)
PRACTICE_PINS = [
    {"id": 1, "name": "You", "grid_x": 3, "grid_y": 5, "kind": "PLAYER"},
    {"id": 2, "name": "Enemy A", "grid_x": 8, "grid_y": 5, "kind": "ENEMY"},
    {"id": 3, "name": "Enemy B", "grid_x": 10, "grid_y": 4, "kind": "ENEMY"},
    {"id": 4, "name": "Enemy C", "grid_x": 11, "grid_y": 7, "kind": "ENEMY"},
    {"id": 5, "name": "Ally", "grid_x": 6, "grid_y": 3, "kind": "ALLY"},
]
PRACTICE_WALLS = {"6,6": "WALL", "6,7": "WALL", "6,8": "WALL", "11,2": "WALL", "12,2": "WALL"}
PIN_COLORS = {"PLAYER": "#2f7fe0", "ALLY": "#2fa866", "ENEMY": "#d03a3a"}
KIND_HINTS = {
    "PROJETIL": "A shot from your pin to a tile: stops at the first one it meets (or goes through). WIDTH makes it "
                "a wide shot; AREA makes it explode where it lands.",
    "LINHA": "A beam or a wave in the mouse's direction, up to RANGE blocks: hits everyone in its path. WIDTH 3+ "
             "= a wave (e.g. a water wave: RANGE 6, WIDTH 3).",
    "CONE": "Opens from you in the mouse's direction. SIZE = how far it reaches; RANGE = how far from you it "
            "starts (0 = from your own tile).",
    "AREA": "Lands on a tile in range and hits a shape around it (circle, square, cross ...) of SIZE.",
    "CORRENTE": "Hits someone in range, then jumps to the nearest others (JUMPS times, each up to JUMP DISTANCE).",
    "COLOCACAO": "Puts something on the map for some rounds: a zone, a trap or a barrier.",
}
# Settings that only matter for some values of another one.
FIELD_NEEDS = {
    "perfura": lambda spec: spec["colisao"] == "ATRAVESSA",
    "raio": lambda spec: spec["aoe"] not in ("UNICO", "TRAJETO") or spec["tipo"] == "CONE",
    "efeito": lambda spec: spec["duracao"] > 0,
    "colisao": lambda spec: spec["trajetoria"] == "RETA",
    "largura": lambda spec: spec["tipo"] in ("LINHA", "PROJETIL") or spec["aoe"] == "TRAJETO",
    "alcance_min": lambda spec: spec["mira"] != "DIRECAO",
}


def _alpha(name, alpha):
    color = QColor(name)
    color.setAlpha(alpha)
    return color


class TargetPreview(QWidget):
    """A practice map: the ability's valid tiles, and the trajectory /
    affected tiles of the tile under the mouse (the battle map's colours)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.spec = None
        self.aim = None
        self.board = Board(PRACTICE_COLS, PRACTICE_ROWS, PRACTICE_WALLS, PRACTICE_PINS)
        self.caster = PRACTICE_PINS[0]
        self.setMouseTracking(True)
        self.setMinimumSize(PRACTICE_COLS * 22, PRACTICE_ROWS * 22)
        self.setToolTip("Practice map: move the mouse to aim")

    def set_spec(self, spec):
        self.spec = clean_ability(spec)
        self.update()

    def _cell_size(self):
        return min(self.width() / PRACTICE_COLS, self.height() / PRACTICE_ROWS)

    def mouseMoveEvent(self, event):
        size = self._cell_size()
        cell = (int(event.position().x() // size), int(event.position().y() // size))
        cell = cell if 0 <= cell[0] < PRACTICE_COLS and 0 <= cell[1] < PRACTICE_ROWS else None
        if cell != self.aim:
            self.aim = cell
            self.update()

    def leaveEvent(self, event):
        self.aim = None
        self.update()
        super().leaveEvent(event)

    def shot(self):
        if not self.spec or self.aim is None:
            return None
        return resolve(PRACTICE_ORIGIN, self.spec, self.aim, self.board, self.caster)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = self._cell_size()

        def rect(cell, inset=0.0):
            return QRectF(cell[0] * size + inset, cell[1] * size + inset, size - 2 * inset, size - 2 * inset)

        def center(cell):
            return QPointF(cell[0] * size + size / 2, cell[1] * size + size / 2)

        painter.fillRect(QRectF(0, 0, PRACTICE_COLS * size, PRACTICE_ROWS * size), QColor("#0f1a14"))
        for key in PRACTICE_WALLS:
            x, y = (int(part) for part in key.split(","))
            painter.fillRect(rect((x, y)), QColor("#3b403b"))
        if self.spec:
            valid, blocked = target_tiles(PRACTICE_ORIGIN, self.spec, self.board, self.caster)
            for cell in valid:
                painter.fillRect(rect(cell, 2), _alpha(TARGET_COLORS["valid"], 55))
            for cell in blocked:
                painter.fillRect(rect(cell, 2), QBrush(_alpha(TARGET_COLORS["invalid"], 140),
                                                       Qt.BrushStyle.BDiagPattern))
        pen = QPen(QColor("#22392c"), 1)
        painter.setPen(pen)
        for col in range(PRACTICE_COLS + 1):
            painter.drawLine(QPointF(col * size, 0), QPointF(col * size, PRACTICE_ROWS * size))
        for row in range(PRACTICE_ROWS + 1):
            painter.drawLine(QPointF(0, row * size), QPointF(PRACTICE_COLS * size, row * size))
        shot = self.shot()
        if shot and shot["ok"]:
            lasting = effect_cells(shot, self.board)
            for cell in lasting:
                color = EFFECT_COLORS.get(shot["ability"]["efeito"], "#ffffff")
                painter.fillRect(rect(cell, 1), QBrush(_alpha(color, 120), Qt.BrushStyle.Dense4Pattern))
            if shot["ability"]["tipo"] != "COLOCACAO":
                for cell in shot["area"]:
                    painter.fillRect(rect(cell, 3), _alpha(TARGET_COLORS["affected"], 130))
            for cell in ([] if shot["ability"]["trajetoria"] == "ARCO"
                         else sorted(set(shot["path"]) | set(shot.get("swept") or ()))):
                if cell not in shot["area"]:
                    painter.fillRect(rect(cell, size * 0.36), _alpha(TARGET_COLORS["trajectory"], 170))
            start, end = center(PRACTICE_ORIGIN), center(shot["impact"])
            if start != end:
                path = QPainterPath(start)
                line_pen = QPen(QColor(TARGET_COLORS["trajectory"]), 2)
                if shot["ability"]["trajetoria"] == "ARCO":
                    middle = (start + end) / 2
                    path.quadTo(QPointF(middle.x(), middle.y() - max(size, (end - start).manhattanLength() * 0.35)),
                                end)
                    line_pen.setStyle(Qt.PenStyle.DashLine)
                else:
                    path.lineTo(end)
                painter.setPen(line_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
            painter.setPen(QPen(QColor(TARGET_COLORS["chain"]), 2))
            for here, there in shot["chain"]:
                painter.drawLine(center(here), center(there))
            painter.setPen(QPen(QColor(TARGET_COLORS["selected"]), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect(self.aim, 1))
        elif shot:
            painter.setPen(QPen(QColor(TARGET_COLORS["invalid_mark"]), 2))
            r = rect(self.aim, 4)
            painter.drawLine(r.topLeft(), r.bottomRight())
            painter.drawLine(r.topRight(), r.bottomLeft())
        hits = {pin["id"] for pin in (shot or {}).get("hits", [])} if shot and shot["ok"] else set()
        for pin in PRACTICE_PINS:
            cell = (pin["grid_x"], pin["grid_y"])
            painter.setBrush(QColor(PIN_COLORS[pin["kind"]]))
            painter.setPen(QPen(QColor("#ffffff") if pin["id"] in hits else QColor("#0b0f0d"),
                                2.5 if pin["id"] in hits else 1))
            painter.drawEllipse(center(cell), size * 0.33, size * 0.33)
        painter.end()


class AttackDialog(QDialog):
    """Edit one custom die's attack (``ataque``)."""

    def __init__(self, parent=None, spec=None, die_name=""):
        super().__init__(parent)
        self.setWindowTitle(f"Attack // {die_name}" if die_name else "Attack")
        self._loading = True
        ability = clean_ability(spec)
        layout = QHBoxLayout(self)
        left = QVBoxLayout()
        self.enabled = QCheckBox("ATTACK ON  (aimed on the battle map)")
        self.enabled.setToolTip("Off = a plain die that rolls against any target. Changing any field "
                                "below turns the attack on.")
        self.enabled.setStyleSheet(
            "QCheckBox { font-weight: 700; padding: 4px 0; }"
            "QCheckBox::indicator { width: 16px; height: 16px; border: 2px solid #4da3ff; "
            "border-radius: 3px; background: #050806; }"
            "QCheckBox::indicator:checked { background: #4da3ff; }"
        )
        left.addWidget(self.enabled)
        form = QFormLayout()
        self.kind = self._combo(KINDS, KIND_LABELS)
        self.kind.setToolTip("Delivery: a preset of the properties below (you can still change each one)")
        self.aim = self._combo(AIM_MODES, AIM_LABELS)
        self.range_spin = self._spin(0, MAX_RANGE, "Blocks from your pin (0 = from your own tile)")
        self.range_min = self._spin(0, MAX_RANGE, "Can't aim closer than this")
        self.trajectory = self._combo(TRAJECTORIES, TRAJECTORY_LABELS)
        self.collision = self._combo(COLLISIONS, COLLISION_LABELS)
        self.pierce = self._spin(0, MAX_JUMPS, "Goes through at most this many (0 = no limit)")
        self.aoe = self._combo(AOE_SHAPES, AOE_LABELS)
        self.size_spin = self._spin(0, MAX_SIZE, "Size of the area (0 = only the tile it lands on)")
        self.affects = self._combo(AFFECTS, AFFECT_LABELS)
        self.jumps = self._spin(0, MAX_JUMPS, "Chain: extra targets it jumps to")
        self.jump_distance = self._spin(0, MAX_RANGE, "Chain: blocks each jump may go")
        self.duration = self._spin(0, MAX_DURATION, "Rounds it stays on the map (0 = instant)")
        self.effect = self._combo(EFFECTS, EFFECT_LABELS)
        self.width_spin = self._spin(1, MAX_WIDTH, "Width of the shot in tiles: 1 = a line, 3 = a wave 3 tiles "
                                                   "wide (odd numbers, centred on the line)")
        self.width_spin.setSingleStep(2)
        self.kind_hint = QLabel("")
        self.kind_hint.setWordWrap(True)
        self.kind_hint.setObjectName("muted")
        self.fields = {"mira": self.aim, "alcance": self.range_spin, "alcance_min": self.range_min,
                       "trajetoria": self.trajectory, "largura": self.width_spin, "colisao": self.collision,
                       "perfura": self.pierce, "aoe": self.aoe, "raio": self.size_spin, "afeta": self.affects,
                       "saltos": self.jumps, "distancia_salto": self.jump_distance, "duracao": self.duration,
                       "efeito": self.effect}
        self.form = form
        form.addRow("TYPE", self.kind)
        form.addRow(self.kind_hint)
        for label, widget in (("AIM", self.aim), ("RANGE", self.range_spin), ("MIN RANGE", self.range_min),
                              ("TRAJECTORY", self.trajectory), ("WIDTH", self.width_spin),
                              ("COLLISION", self.collision), ("PIERCES", self.pierce), ("AREA", self.aoe),
                              ("SIZE", self.size_spin), ("AFFECTS", self.affects), ("CHAIN JUMPS", self.jumps),
                              ("JUMP DISTANCE", self.jump_distance), ("LASTS (ROUNDS)", self.duration),
                              ("LEAVES", self.effect)):
            form.addRow(label, widget)
        left.addLayout(form)
        self.all_options = QCheckBox("ALL OPTIONS (mix the types: every setting)")
        self.all_options.setToolTip("Off = only the settings this TYPE uses. On = every setting, to build "
                                    "something unusual (e.g. a projectile that leaves a zone).")
        self.all_options.setStyleSheet(
            "QCheckBox::indicator { width: 14px; height: 14px; border: 2px solid #4da3ff; "
            "border-radius: 3px; background: #050806; }"
            "QCheckBox::indicator:checked { background: #4da3ff; }"
        )
        left.addWidget(self.all_options)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setObjectName("muted")
        left.addWidget(self.summary)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        left.addWidget(buttons)
        layout.addLayout(left, 0)
        right = QVBoxLayout()
        title = QLabel("PRACTICE MAP — point the mouse to aim")
        title.setObjectName("muted")
        right.addWidget(title)
        self.preview = TargetPreview()
        right.addWidget(self.preview, 1)
        legend = QLabel(
            "<span style='color:#4da3ff'>■</span> range &nbsp; <span style='color:#ffd84d'>■</span> path &nbsp; "
            "<span style='color:#ff4d4d'>■</span> hit &nbsp; <span style='color:#9aa3a0'>▨</span> can't aim "
            "&nbsp; <span style='color:#ffffff'>□</span> target"
        )
        legend.setTextFormat(Qt.TextFormat.RichText)
        legend.setWordWrap(True)
        right.addWidget(legend)
        layout.addLayout(right, 1)
        self.enabled.setChecked(bool(ability))
        self._fill(ability or clean_ability({"tipo": "PROJETIL"}))
        # A saved attack that changed a setting its type doesn't show opens
        # with every setting visible (nothing hidden that is in use).
        self.all_options.setChecked(bool(ability) and self._uses_hidden(ability))
        self.enabled.toggled.connect(self._changed)
        self.all_options.toggled.connect(self._changed)
        self.kind.currentIndexChanged.connect(self._preset)
        for widget in (self.aim, self.trajectory, self.collision, self.aoe, self.affects, self.effect):
            widget.currentIndexChanged.connect(self._field_changed)
        for widget in (self.range_spin, self.range_min, self.pierce, self.size_spin, self.jumps, self.jump_distance,
                       self.duration, self.width_spin):
            widget.valueChanged.connect(self._field_changed)
        self._loading = False
        self._changed()
        screen = self.screen().availableGeometry() if self.screen() else None
        if screen is not None:
            hint = self.sizeHint()
            self.resize(min(hint.width(), int(screen.width() * 0.92)), min(hint.height(), int(screen.height() * 0.9)))

    @staticmethod
    def _combo(keys, labels):
        box = QComboBox()
        # Long labels must not make the dialog wider than a laptop screen.
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.setMinimumContentsLength(16)
        for key in keys:
            box.addItem(f"{key} — {labels[key]}" if labels[key].upper() != key else key, key)
        return box

    @staticmethod
    def _spin(low, high, tip):
        spin = QSpinBox()
        spin.setRange(low, high)
        spin.setToolTip(tip)
        return spin

    def _fill(self, ability):
        self._loading = True
        for box, key in ((self.kind, "tipo"), (self.aim, "mira"), (self.trajectory, "trajetoria"),
                         (self.collision, "colisao"), (self.aoe, "aoe"), (self.affects, "afeta"),
                         (self.effect, "efeito")):
            box.setCurrentIndex(max(0, box.findData(ability[key])))
        for spin, key in ((self.range_spin, "alcance"), (self.range_min, "alcance_min"), (self.pierce, "perfura"),
                          (self.size_spin, "raio"), (self.jumps, "saltos"), (self.jump_distance, "distancia_salto"),
                          (self.duration, "duracao"), (self.width_spin, "largura")):
            spin.setValue(int(ability[key]))
        self._loading = False

    def _preset(self, *_args):
        if self._loading:
            return
        kind = self.kind.currentData()
        self._fill(clean_ability({**BASE, **PRESETS[kind], "tipo": kind}))
        self._field_changed()

    def spec(self):
        """The ability as saved in the ficha (None = not an attack)."""
        if not self.enabled.isChecked():
            return None
        return clean_ability({
            "tipo": self.kind.currentData(), "mira": self.aim.currentData(), "alcance": self.range_spin.value(),
            "alcance_min": self.range_min.value(), "trajetoria": self.trajectory.currentData(),
            "colisao": self.collision.currentData(), "perfura": self.pierce.value(), "aoe": self.aoe.currentData(),
            "raio": self.size_spin.value(), "afeta": self.affects.currentData(), "saltos": self.jumps.value(),
            "distancia_salto": self.jump_distance.value(), "duracao": self.duration.value(),
            "efeito": self.effect.currentData(), "largura": self.width_spin.value(),
        })

    @staticmethod
    def _uses_hidden(ability):
        preset = clean_ability({"tipo": ability["tipo"]})
        shown = set(KIND_FIELDS[ability["tipo"]])
        return any(ability[key] != preset[key] for key in preset if key not in shown and key not in ("tipo", "origem"))

    def _visible_fields(self, spec):
        """The settings shown for this ability (its type's, minus the ones
        that do nothing with the other values)."""
        if self.all_options.isChecked():
            return set(self.fields)
        shown = set(KIND_FIELDS[spec["tipo"]])
        return {key for key in shown if FIELD_NEEDS.get(key, lambda _spec: True)(spec)}

    def _field_changed(self, *_args):
        """Editing any property means this die is an attack."""
        if self._loading:
            return
        if not self.enabled.isChecked():
            self.enabled.blockSignals(True)
            self.enabled.setChecked(True)
            self.enabled.blockSignals(False)
        self._changed()

    def _changed(self, *_args):
        if self._loading:
            return
        # Each type shows the settings it uses (a beam: range, width,
        # collision ...); ALL OPTIONS shows everything.
        kind = self.kind.currentData()
        self.kind_hint.setText(KIND_HINTS.get(kind, ""))
        current = self.spec() or clean_ability({"tipo": kind})
        current = clean_ability({**current, "tipo": kind})
        visible = self._visible_fields(current)
        for key, widget in self.fields.items():
            self.form.setRowVisible(widget, key in visible)
        spec = self.spec()
        if spec and spec["mira"] != self.aim.currentData():
            # The engine changed the aim (e.g. a range-0 cone aims by the
            # mouse direction): show what will really be saved.
            self.aim.blockSignals(True)
            self.aim.setCurrentIndex(max(0, self.aim.findData(spec["mira"])))
            self.aim.blockSignals(False)
        self.preview.set_spec(spec)
        self.summary.setText(ability_text(spec) if spec else "Not an attack: rolls against any target.")

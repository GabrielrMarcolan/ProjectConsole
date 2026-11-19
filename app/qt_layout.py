"""MAP EDITOR page (GM only, 10.13): design battle maps / encounters like in
a design app and load them into a battle.

Left: the tool palette (select, brush, erase, rectangle, room, line, fill,
eyedropper, pin, fog, pan) with the terrain and pin swatches. Centre: the
canvas (same look as the battle board). Right: PROPERTIES (the selected pin
or the map), LAYERS (show / hide, background picture, fog) and the LIBRARY
of saved layouts. Top: new / save / save as, undo / redo, zoom, map size,
LOAD INTO BATTLE and IMPORT FROM BATTLE.
"""
from __future__ import annotations

import base64
import copy
from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGraphicsRectItem, QGraphicsScene,
    QGraphicsView, QGraphicsPixmapItem, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSlider, QSpinBox, QTabWidget,
    QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

try:
    from .battle import DEFAULT_SPEED, MAX_COLS, MAX_ROWS, MIN_GRID
    from .layouts import MAX_LAYOUT_PINS
    from .qt_session import CELL, FLOOR, GRID_LINE, KIND_COLORS, TILE_COLORS, TokenItem
except ImportError:
    from battle import DEFAULT_SPEED, MAX_COLS, MAX_ROWS, MIN_GRID
    from layouts import MAX_LAYOUT_PINS
    from qt_session import CELL, FLOOR, GRID_LINE, KIND_COLORS, TILE_COLORS, TokenItem

# (key, shortcut, button text, tooltip)
TOOLS = (
    ("select", "V", "⬚  SELECT", "Select a pin, drag it to move it; Delete removes it (V)"),
    ("brush", "B", "🖌  BRUSH", "Paint the chosen terrain (B)"),
    ("erase", "E", "⌫  ERASE", "Back to plain floor (E)"),
    ("rect", "R", "▭  RECTANGLE", "Drag a filled rectangle of terrain (R)"),
    ("room", "O", "⬜  ROOM", "Drag a room: walls around, floor inside (O)"),
    ("line", "L", "╱  LINE", "Drag a straight line of terrain (L)"),
    ("fill", "F", "▦  FILL", "Fill the connected area under the mouse (F)"),
    ("pick", "I", "◉  PICK", "Pick the terrain under the mouse (I)"),
    ("pin", "P", "📍  PIN", "Click to place a pin of the chosen kind (P)"),
    ("fog", "G", "🌫  FOG", "Left button reveals, right button covers (G)"),
    ("pan", "H", "✋  PAN", "Drag to move around; the middle button pans with any tool (H)"),
)
TOOL_HINTS = {key: tip for key, _short, _text, tip in TOOLS}
TERRAINS = (("WALL", "WALL"), ("COVER", "COVER"), ("WATER", "WATER"), ("HAZARD", "HAZARD"))
PIN_KINDS = (("ENEMY", "ENEMY"), ("ALLY", "ALLY"), ("PLAYER", "PLAYER SPAWN"))
LAYERS = (("background", "Background picture"), ("terrain", "Terrain"), ("fog", "Fog of war"),
          ("pins", "Pins"), ("grid", "Grid lines"))
UNDO_LIMIT = 100


def empty_layout(name="New map", cols=16, rows=10):
    return {"id": None, "version": None, "name": name, "description": "", "notes": "", "cols": cols, "rows": rows,
            "tiles": {}, "pins": [], "fog": {"on": False, "revealed": []}, "background": "",
            "background_opacity": 70}


def swatch(color, round_=False):
    """A small coloured square / disc icon for the palette."""
    pixmap = QPixmap(14, 14)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#d8e6dc"), 1))
    painter.setBrush(QColor(color))
    if round_:
        painter.drawEllipse(1, 1, 12, 12)
    else:
        painter.drawRect(1, 1, 12, 12)
    painter.end()
    return QIcon(pixmap)


def line_cells(a, b):
    """Bresenham: the cells of a straight line from a to b."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err, cells = dx + dy, []
    while True:
        cells.append((x0, y0))
        if (x0, y0) == (x1, y1):
            return cells
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def rect_cells(a, b, outline=False):
    x0, x1 = sorted((a[0], b[0]))
    y0, y1 = sorted((a[1], b[1]))
    return [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)
            if not outline or x in (x0, x1) or y in (y0, y1)]


def fill_cells(tiles, start, cols, rows):
    """The connected cells (4 directions) with the same terrain as ``start``."""
    target = tiles.get(f"{start[0]},{start[1]}")
    seen, queue = {start}, deque([start])
    while queue:
        x, y = queue.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < cols and 0 <= ny < rows and (nx, ny) not in seen \
                    and tiles.get(f"{nx},{ny}") == target:
                seen.add((nx, ny))
                queue.append((nx, ny))
    return sorted(seen)


class LayoutCanvas(QGraphicsView):
    """The editing surface. The editor owns the model; the canvas draws it
    and turns mouse strokes into edits (``edited`` after each stroke)."""

    edited = Signal(str)                 # what was done (for the undo history)
    selectionChanged = Signal(int)       # pin index, -1 = none
    hovered = Signal(int, int)           # cell under the mouse (-1, -1 = off the map)
    picked = Signal(str)                 # eyedropper
    message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHints(self.renderHints() | QPainter.RenderHint.Antialiasing)
        self.setBackgroundBrush(QColor("#070b09"))
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setMinimumSize(360, 260)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.model = empty_layout()
        self.pixmap = None
        self.tool = "brush"
        self.terrain = "WALL"
        self.pin_kind = "ENEMY"
        self.brush_size = 1
        self.layers = {key: True for key, _label in LAYERS}
        self.selected = -1
        self._tile_items = {}
        self._fog_items = {}
        self._overlay = []
        self._stroke = None          # {"tool", "start", "button", "changed"}
        self._pan = None
        self._drag_pin = None
        self.zoom_changed = None     # callback(percent)

    # ------------------------------------------------------------- model
    def set_model(self, model, pixmap=None):
        self.model = model
        self.pixmap = pixmap
        self.selected = -1 if self.selected >= len(model["pins"]) else self.selected
        self.rebuild()

    def _revealed(self):
        return {str(cell) for cell in self.model["fog"].get("revealed") or []}

    def rebuild(self):
        self._scene.clear()
        self._tile_items, self._fog_items, self._overlay = {}, {}, []
        cols, rows = int(self.model["cols"]), int(self.model["rows"])
        self._scene.setSceneRect(0, 0, cols * CELL, rows * CELL)
        floor = QGraphicsRectItem(0, 0, cols * CELL, rows * CELL)
        floor.setBrush(FLOOR)
        floor.setPen(Qt.PenStyle.NoPen)
        self._scene.addItem(floor)
        if self.pixmap is not None and self.layers["background"]:
            scaled = self.pixmap.scaled(int(cols * CELL), int(rows * CELL), Qt.AspectRatioMode.IgnoreAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation)
            picture = QGraphicsPixmapItem(scaled)
            picture.setOpacity(max(0.1, min(1.0, int(self.model.get("background_opacity") or 70) / 100)))
            picture.setZValue(0.5)
            self._scene.addItem(picture)
        if self.layers["terrain"]:
            for key, tile in self.model["tiles"].items():
                x, y = (int(part) for part in key.split(","))
                self._paint_tile(x, y, tile)
        if self.layers["grid"]:
            pen = QPen(GRID_LINE, 1)
            pen.setCosmetic(True)
            for col in range(cols + 1):
                self._scene.addLine(col * CELL, 0, col * CELL, rows * CELL, pen).setZValue(2)
            for row in range(rows + 1):
                self._scene.addLine(0, row * CELL, cols * CELL, row * CELL, pen).setZValue(2)
        if self.layers["fog"] and self.model["fog"].get("on"):
            revealed = self._revealed()
            for y in range(rows):
                for x in range(cols):
                    if f"{x},{y}" not in revealed:
                        self._paint_fog(x, y, True)
        if self.layers["pins"]:
            for index, pin in enumerate(self.model["pins"]):
                spawn = pin["kind"] == "PLAYER" and not pin.get("sheet_id")
                token = TokenItem({"name": pin["name"], "kind": pin["kind"], "state": "INTACT",
                                   "hp": pin.get("max_hp"), "max_hp": pin.get("max_hp") if not spawn else None,
                                   "hidden": pin.get("hidden")}, "#54f5a1")
                token.selected = index == self.selected
                token.setPos(QPointF(int(pin["x"]) * CELL + CELL / 2, int(pin["y"]) * CELL + CELL / 2))
                if spawn:
                    token.setOpacity(0.7)
                self._scene.addItem(token)

    def _paint_tile(self, x, y, tile):
        old = self._tile_items.pop((x, y), None)
        if old is not None:
            self._scene.removeItem(old)
        if not tile or not self.layers["terrain"]:
            return
        item = QGraphicsRectItem(x * CELL, y * CELL, CELL, CELL)
        color = QColor(TILE_COLORS.get(tile, "#555555"))
        if self.pixmap is not None and self.layers["background"]:
            color.setAlpha(170)
        item.setBrush(QBrush(color, Qt.BrushStyle.Dense3Pattern if tile == "HAZARD" else Qt.BrushStyle.SolidPattern))
        item.setPen(Qt.PenStyle.NoPen)
        item.setZValue(1)
        self._scene.addItem(item)
        self._tile_items[(x, y)] = item

    def _paint_fog(self, x, y, covered):
        old = self._fog_items.pop((x, y), None)
        if old is not None:
            self._scene.removeItem(old)
        if not covered or not self.layers["fog"] or not self.model["fog"].get("on"):
            return
        item = QGraphicsRectItem(x * CELL, y * CELL, CELL, CELL)
        item.setBrush(QBrush(QColor(10, 14, 20, 150), Qt.BrushStyle.SolidPattern))
        item.setPen(QPen(QColor(90, 110, 140, 60), 0.5))
        item.setZValue(3)
        self._scene.addItem(item)
        self._fog_items[(x, y)] = item

    # ------------------------------------------------------------- edits
    def cell_at(self, scene_point):
        x, y = int(scene_point.x() // CELL), int(scene_point.y() // CELL)
        if 0 <= x < int(self.model["cols"]) and 0 <= y < int(self.model["rows"]) \
                and scene_point.x() >= 0 and scene_point.y() >= 0:
            return x, y
        return None

    def pin_at(self, cell):
        return next((index for index, pin in enumerate(self.model["pins"])
                     if (int(pin["x"]), int(pin["y"])) == tuple(cell)), -1)

    def _brush_cells(self, cell):
        size, (cx, cy) = self.brush_size, cell
        half = size // 2
        return [(x, y) for y in range(cy - half, cy - half + size) for x in range(cx - half, cx - half + size)
                if 0 <= x < int(self.model["cols"]) and 0 <= y < int(self.model["rows"])]

    def set_tiles(self, cells, tile):
        """Paint ``cells`` (tile None = floor). Pins standing there stop a
        wall. Returns how many cells changed."""
        changed = 0
        tiles = self.model["tiles"]
        for x, y in cells:
            key = f"{x},{y}"
            if tile == "WALL" and self.pin_at((x, y)) >= 0:
                continue                     # never wall a pin in
            if tiles.get(key) == tile or (tile is None and key not in tiles):
                continue
            if tile is None:
                tiles.pop(key, None)
            else:
                tiles[key] = tile
            self._paint_tile(x, y, tile)
            changed += 1
        return changed

    def set_fog_cells(self, cells, reveal):
        revealed = self._revealed()
        before = len(revealed)
        for x, y in cells:
            (revealed.add if reveal else revealed.discard)(f"{x},{y}")
            self._paint_fog(x, y, not reveal)
        self.model["fog"]["revealed"] = sorted(revealed)
        return before != len(revealed) or True

    def place_pin(self, cell):
        if len(self.model["pins"]) >= MAX_LAYOUT_PINS:
            self.message.emit(f"At most {MAX_LAYOUT_PINS} pins in a layout.")
            return
        if self.model["tiles"].get(f"{cell[0]},{cell[1]}") == "WALL":
            self.message.emit("A pin can't stand on a wall.")
            return
        if self.pin_at(cell) >= 0:
            self.select(self.pin_at(cell))
            return
        label = {"ENEMY": "Enemy", "ALLY": "Ally", "PLAYER": "Spawn"}[self.pin_kind]
        names = {pin["name"] for pin in self.model["pins"]}
        number = 1
        while f"{label} {number}" in names:
            number += 1
        self.model["pins"].append({"kind": self.pin_kind, "name": f"{label} {number}", "x": cell[0], "y": cell[1],
                                   "max_hp": 20 if self.pin_kind == "ENEMY" else 10, "preset_initiative": None,
                                   "hidden": False, "sheet_id": None, "move_speed": DEFAULT_SPEED})
        self.selected = len(self.model["pins"]) - 1
        self.rebuild()
        self.selectionChanged.emit(self.selected)
        self.edited.emit(f"place {label} {number}")

    def select(self, index):
        self.selected = index
        self.rebuild()
        self.selectionChanged.emit(index)

    def delete_selected(self):
        if 0 <= self.selected < len(self.model["pins"]):
            name = self.model["pins"].pop(self.selected)["name"]
            self.selected = -1
            self.rebuild()
            self.selectionChanged.emit(-1)
            self.edited.emit(f"delete {name}")

    def _show_overlay(self, cells, color="#ffd84d"):
        for item in self._overlay:
            self._scene.removeItem(item)
        self._overlay = []
        pen = QPen(QColor(color), 2)
        pen.setCosmetic(True)
        fill = QColor(color)
        fill.setAlpha(70)
        for x, y in cells:
            item = QGraphicsRectItem(x * CELL + 2, y * CELL + 2, CELL - 4, CELL - 4)
            item.setPen(pen)
            item.setBrush(fill)
            item.setZValue(8)
            self._scene.addItem(item)
            self._overlay.append(item)

    @staticmethod
    def _shape_cells(tool, start, end):
        if tool == "line":
            return line_cells(start, end)
        return rect_cells(start, end)

    # ------------------------------------------------------------- mouse
    def mousePressEvent(self, event):
        button = event.button()
        if button == Qt.MouseButton.MiddleButton or (self.tool == "pan" and button == Qt.MouseButton.LeftButton):
            self._pan = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        cell = self.cell_at(self.mapToScene(event.position().toPoint()))
        if cell is None:
            return
        left = button == Qt.MouseButton.LeftButton
        tool = self.tool
        if tool == "select" and left:
            index = self.pin_at(cell)
            self.select(index)
            self._drag_pin = index if index >= 0 else None
        elif tool == "pin" and left:
            self.place_pin(cell)
        elif tool == "pick":
            tile = self.model["tiles"].get(f"{cell[0]},{cell[1]}")
            self.picked.emit(tile or "")
        elif tool == "fill" and left:
            cells = fill_cells(self.model["tiles"], cell, int(self.model["cols"]), int(self.model["rows"]))
            if self.set_tiles(cells, self.terrain):
                self.edited.emit(f"fill {len(cells)} cells")
        elif tool in ("brush", "erase"):
            self._stroke = {"tool": tool, "start": cell, "changed": 0,
                            "tile": None if tool == "erase" or not left else self.terrain}
            self._stroke["changed"] += self.set_tiles(self._brush_cells(cell), self._stroke["tile"])
        elif tool == "fog":
            self._stroke = {"tool": tool, "start": cell, "changed": 1, "reveal": left}
            self.set_fog_cells(self._brush_cells(cell), left)
        elif tool in ("rect", "room", "line") and left:
            self._stroke = {"tool": tool, "start": cell, "end": cell}
            self._show_overlay(self._shape_cells(tool, cell, cell))

    def mouseMoveEvent(self, event):
        if self._pan is not None:
            delta = event.position().toPoint() - self._pan
            self._pan = event.position().toPoint()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            return
        cell = self.cell_at(self.mapToScene(event.position().toPoint()))
        self.hovered.emit(*(cell if cell else (-1, -1)))
        if cell is None or self._stroke is None:
            if cell is not None and self._drag_pin is not None:
                self._show_overlay([cell], "#ffffff")
            return
        tool = self._stroke["tool"]
        if tool in ("brush", "erase"):
            self._stroke["changed"] += self.set_tiles(self._brush_cells(cell), self._stroke["tile"])
        elif tool == "fog":
            self.set_fog_cells(self._brush_cells(cell), self._stroke["reveal"])
        elif tool in ("rect", "room", "line"):
            self._stroke["end"] = cell
            self._show_overlay(self._shape_cells(tool, self._stroke["start"], cell))

    def mouseReleaseEvent(self, event):
        if self._pan is not None:
            self._pan = None
            self.unsetCursor()
            return
        stroke, self._stroke = self._stroke, None
        cell = self.cell_at(self.mapToScene(event.position().toPoint()))
        if self._drag_pin is not None:
            index, self._drag_pin = self._drag_pin, None
            self._show_overlay([])
            pin = self.model["pins"][index]
            if cell is None or cell == (int(pin["x"]), int(pin["y"])):
                return
            if self.model["tiles"].get(f"{cell[0]},{cell[1]}") == "WALL" or self.pin_at(cell) >= 0:
                self.message.emit("That cell is a wall or taken.")
                return
            pin["x"], pin["y"] = cell
            self.rebuild()
            self.edited.emit(f"move {pin['name']}")
            return
        if stroke is None:
            return
        tool = stroke["tool"]
        if tool in ("brush", "erase") and stroke["changed"]:
            self.edited.emit("erase" if stroke["tile"] is None else f"paint {stroke['tile']}")
        elif tool == "fog":
            self.edited.emit("reveal fog" if stroke["reveal"] else "cover fog")
        elif tool in ("rect", "line"):
            self._show_overlay([])
            if self.set_tiles(self._shape_cells(tool, stroke["start"], stroke["end"]), self.terrain):
                self.edited.emit(f"{tool} of {self.terrain}")
        elif tool == "room":
            self._show_overlay([])
            outline = rect_cells(stroke["start"], stroke["end"], outline=True)
            inside = [cell for cell in rect_cells(stroke["start"], stroke["end"]) if cell not in set(outline)]
            if self.set_tiles(outline, "WALL") + self.set_tiles(inside, None):
                self.edited.emit("room")

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
            return
        if event.key() == Qt.Key.Key_Escape:
            self._stroke, self._drag_pin = None, None
            self._show_overlay([])
            self.select(-1)
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        steps = event.angleDelta().y()
        if steps:
            self.zoom(1.15 if steps > 0 else 1 / 1.15)
        event.accept()

    def zoom(self, factor):
        scale = self.transform().m11() * factor
        if 0.15 <= scale <= 5:
            self.scale(factor, factor)
            if self.zoom_changed:
                self.zoom_changed(int(round(self.transform().m11() * 100)))

    def fit(self):
        self.fitInView(self._scene.sceneRect().adjusted(-8, -8, 8, 8), Qt.AspectRatioMode.KeepAspectRatio)
        if self.zoom_changed:
            self.zoom_changed(int(round(self.transform().m11() * 100)))


class LayoutEditor(QWidget):
    """The whole MAP EDITOR page. ``main`` is the main window (its ``_run``
    worker, user, services and battle page)."""

    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.main = main
        self.model = empty_layout()
        self.pixmap = None
        self.saved_snapshot = None
        self.history, self.future = [], []
        self._sheets = []
        self._sessions = []
        self._library = []
        self._filling = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 10)
        layout.setSpacing(8)
        title = QLabel("MAP EDITOR")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        intro = QLabel("Design battle maps and encounters, save them as layouts and load one into a battle. "
                       "A PLAYER pin without a ficha is a spawn point: the operation's players come in there.")
        intro.setObjectName("muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addLayout(self._top_bar())
        body = QHBoxLayout()
        body.setSpacing(10)
        body.addWidget(self._palette())
        self.canvas = LayoutCanvas()
        self.canvas.edited.connect(self._edited)
        self.canvas.selectionChanged.connect(self._selection_changed)
        self.canvas.hovered.connect(self._hovered)
        self.canvas.picked.connect(self._picked)
        self.canvas.message.connect(self._flash)
        self.canvas.zoom_changed = lambda percent: self.zoom_label.setText(f"{percent}%")
        body.addWidget(self.canvas, 1)
        body.addWidget(self._side_panel())
        layout.addLayout(body, 1)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        layout.addWidget(self.status)
        for keys, action in (("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo), ("Ctrl+Shift+Z", self.redo),
                             ("Ctrl+S", self.save), ("Ctrl+N", self.new_layout)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(action)
        self._load_model(empty_layout(), None)
        self.set_tool("brush")

    # ---------------------------------------------------------------- build
    def _top_bar(self):
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.name_label = QLabel("")
        self.name_label.setObjectName("battleMeName")
        bar.addWidget(self.name_label)
        bar.addStretch(1)
        for text, tip, slot in (("NEW", "New empty map (Ctrl+N)", self.new_layout),
                                ("SAVE", "Save this layout (Ctrl+S)", self.save),
                                ("SAVE AS…", "Save a copy under another name", self.save_as)):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            bar.addWidget(button)
        self.undo_button = QPushButton("↶ UNDO")
        self.undo_button.setToolTip("Ctrl+Z")
        self.undo_button.clicked.connect(self.undo)
        self.redo_button = QPushButton("↷ REDO")
        self.redo_button.setToolTip("Ctrl+Y")
        self.redo_button.clicked.connect(self.redo)
        bar.addWidget(self.undo_button)
        bar.addWidget(self.redo_button)
        zoom_out = QPushButton("−")
        zoom_out.clicked.connect(lambda: self.canvas.zoom(1 / 1.25))
        self.zoom_label = QLabel("100%")
        zoom_in = QPushButton("+")
        zoom_in.clicked.connect(lambda: self.canvas.zoom(1.25))
        fit = QPushButton("FIT")
        fit.clicked.connect(lambda: self.canvas.fit())
        for widget in (zoom_out, self.zoom_label, zoom_in, fit):
            bar.addWidget(widget)
        bar.addWidget(QLabel("SIZE"))
        self.cols_spin = QSpinBox()
        self.cols_spin.setRange(MIN_GRID, MAX_COLS)
        self.rows_spin = QSpinBox()
        self.rows_spin.setRange(MIN_GRID, MAX_ROWS)
        resize = QPushButton("RESIZE")
        resize.setToolTip("Change the map size (what falls off the edge is dropped)")
        resize.clicked.connect(self.resize_map)
        for widget in (self.cols_spin, QLabel("×"), self.rows_spin, resize):
            bar.addWidget(widget)
        load = QPushButton("▶ LOAD INTO BATTLE")
        load.setObjectName("rollInitiative")
        load.clicked.connect(self._load_menu)
        bar.addWidget(load)
        importing = QPushButton("IMPORT FROM BATTLE")
        importing.setToolTip("Turn a battle map into a layout")
        importing.clicked.connect(self._import_menu)
        bar.addWidget(importing)
        return bar

    def _palette(self):
        box = QFrame()
        box.setObjectName("battleMeBox")
        box.setFixedWidth(170)
        # The chosen tool / terrain / pin kind stands out (the themes don't
        # style checked tool buttons).
        box.setStyleSheet("QToolButton { text-align: left; padding: 5px 8px; }"
                          "QToolButton:checked { background: palette(highlight); color: palette(highlighted-text);"
                          " font-weight: 700; }")
        column = QVBoxLayout(box)
        column.setContentsMargins(8, 8, 8, 8)
        column.setSpacing(4)
        heading = QLabel("TOOLS")
        heading.setObjectName("muted")
        column.addWidget(heading)
        self.tool_group = QButtonGroup(self)
        self.tool_buttons = {}
        for key, short, text, tip in TOOLS:
            button = QToolButton()
            button.setText(text)
            button.setToolTip(tip)
            button.setCheckable(True)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda _c=False, k=key: self.set_tool(k))
            self.tool_group.addButton(button)
            self.tool_buttons[key] = button
            column.addWidget(button)
            shortcut = QShortcut(QKeySequence(short), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda k=key: self.set_tool(k))
        heading = QLabel("TERRAIN")
        heading.setObjectName("muted")
        column.addWidget(heading)
        grid = QGridLayout()
        grid.setSpacing(3)
        self.terrain_group = QButtonGroup(self)
        self.terrain_buttons = {}
        for index, (key, label) in enumerate(TERRAINS):
            button = QToolButton()
            button.setText(label)
            button.setCheckable(True)
            button.setIcon(swatch(TILE_COLORS[key]))
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda _c=False, k=key: self.set_terrain(k))
            self.terrain_group.addButton(button)
            self.terrain_buttons[key] = button
            grid.addWidget(button, index // 2, index % 2)
        column.addLayout(grid)
        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("BRUSH"))
        self.brush_size = QSpinBox()
        self.brush_size.setRange(1, 5)
        self.brush_size.setSuffix(" cell(s)")
        self.brush_size.valueChanged.connect(lambda value: setattr(self.canvas, "brush_size", value))
        size_row.addWidget(self.brush_size, 1)
        column.addLayout(size_row)
        heading = QLabel("PINS")
        heading.setObjectName("muted")
        column.addWidget(heading)
        self.kind_group = QButtonGroup(self)
        self.kind_buttons = {}
        for key, label in PIN_KINDS:
            button = QToolButton()
            button.setText(label)
            button.setCheckable(True)
            button.setIcon(swatch(KIND_COLORS[key], round_=True))
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda _c=False, k=key: self.set_pin_kind(k))
            self.kind_group.addButton(button)
            self.kind_buttons[key] = button
            column.addWidget(button)
        column.addStretch(1)
        self.terrain_buttons["WALL"].setChecked(True)
        self.kind_buttons["ENEMY"].setChecked(True)
        return box

    def _side_panel(self):
        tabs = QTabWidget()
        tabs.setFixedWidth(300)
        # PROPERTIES: the selected pin, or the map.
        properties = QWidget()
        props = QVBoxLayout(properties)
        self.props_title = QLabel("MAP")
        self.props_title.setObjectName("battleMeName")
        props.addWidget(self.props_title)
        self.map_form = QWidget()
        form = QFormLayout(self.map_form)
        self.map_name = QLineEdit()
        self.map_name.setMaxLength(40)
        self.map_description = QLineEdit()
        self.map_description.setMaxLength(300)
        self.map_notes = QPlainTextEdit()
        self.map_notes.setPlaceholderText("GM notes: what happens here, waves, loot...")
        form.addRow("Name", self.map_name)
        form.addRow("Description", self.map_description)
        form.addRow("Notes", self.map_notes)
        self.map_name.editingFinished.connect(self._map_fields_changed)
        self.map_description.editingFinished.connect(self._map_fields_changed)
        self.map_notes.textChanged.connect(self._notes_changed)
        props.addWidget(self.map_form)
        self.pin_form = QWidget()
        pin_form = QFormLayout(self.pin_form)
        self.pin_name = QLineEdit()
        self.pin_name.setMaxLength(40)
        self.pin_kind = QComboBox()
        for key, label in PIN_KINDS:
            self.pin_kind.addItem(label, key)
        self.pin_hp = QSpinBox()
        self.pin_hp.setRange(1, 9999)
        self.pin_turn = QSpinBox()
        self.pin_turn.setRange(0, 99)
        self.pin_turn.setSpecialValueText("ROLL d20")
        self.pin_speed = QSpinBox()
        self.pin_speed.setRange(0, 30)
        self.pin_speed.setSuffix(" blocks")
        self.pin_hidden = QCheckBox("Hidden from players")
        self.pin_sheet = QComboBox()
        self.pin_sheet.setToolTip("Link a ficha (its VIDA and dice). A PLAYER pin without one is a spawn point.")
        for label, widget in (("Name", self.pin_name), ("Kind", self.pin_kind), ("Max HP", self.pin_hp),
                              ("Turn value", self.pin_turn), ("Movement", self.pin_speed), ("Ficha", self.pin_sheet),
                              ("", self.pin_hidden)):
            pin_form.addRow(label, widget)
        delete = QPushButton("DELETE PIN")
        delete.clicked.connect(lambda: self.canvas.delete_selected())
        pin_form.addRow("", delete)
        self.pin_name.editingFinished.connect(self._pin_fields_changed)
        for signal in (self.pin_kind.activated, self.pin_hp.editingFinished, self.pin_turn.editingFinished,
                       self.pin_speed.editingFinished, self.pin_sheet.activated, self.pin_hidden.clicked):
            signal.connect(self._pin_fields_changed)
        props.addWidget(self.pin_form)
        props.addStretch(1)
        tabs.addTab(properties, "PROPERTIES")
        # LAYERS: visibility, background picture, fog.
        layers = QWidget()
        column = QVBoxLayout(layers)
        heading = QLabel("SHOW / HIDE")
        heading.setObjectName("muted")
        column.addWidget(heading)
        self.layer_checks = {}
        for key, label in LAYERS:
            check = QCheckBox(label)
            check.setChecked(True)
            check.toggled.connect(lambda on, k=key: self._layer_toggled(k, on))
            column.addWidget(check)
            self.layer_checks[key] = check
        heading = QLabel("BACKGROUND PICTURE")
        heading.setObjectName("muted")
        column.addWidget(heading)
        row = QHBoxLayout()
        choose = QPushButton("CHOOSE…")
        choose.clicked.connect(self.choose_background)
        clear = QPushButton("REMOVE")
        clear.clicked.connect(self.clear_background)
        row.addWidget(choose)
        row.addWidget(clear)
        column.addLayout(row)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(10, 100)
        self.opacity.sliderReleased.connect(self._opacity_changed)
        self.opacity.valueChanged.connect(self._opacity_preview)
        column.addWidget(self.opacity)
        heading = QLabel("FOG OF WAR")
        heading.setObjectName("muted")
        column.addWidget(heading)
        self.fog_on = QCheckBox("Start the battle with fog on")
        self.fog_on.clicked.connect(self._fog_toggled)
        column.addWidget(self.fog_on)
        row = QHBoxLayout()
        reveal = QPushButton("REVEAL ALL")
        reveal.clicked.connect(lambda: self._fog_everything(True))
        cover = QPushButton("COVER ALL")
        cover.clicked.connect(lambda: self._fog_everything(False))
        row.addWidget(reveal)
        row.addWidget(cover)
        column.addLayout(row)
        column.addStretch(1)
        tabs.addTab(layers, "LAYERS")
        # LIBRARY: the saved layouts.
        library = QWidget()
        lib = QVBoxLayout(library)
        self.library_filter = QLineEdit()
        self.library_filter.setPlaceholderText("Search layouts…")
        self.library_filter.textChanged.connect(self._show_library)
        lib.addWidget(self.library_filter)
        self.library_list = QListWidget()
        self.library_list.itemDoubleClicked.connect(lambda item: self.open_layout(item.data(Qt.ItemDataRole.UserRole)))
        lib.addWidget(self.library_list, 1)
        row = QHBoxLayout()
        for text, slot in (("OPEN", lambda: self.open_layout(self._library_choice())),
                           ("DUPLICATE", self.duplicate_layout), ("DELETE", self.delete_layout)):
            button = QPushButton(text)
            button.clicked.connect(slot)
            row.addWidget(button)
        lib.addLayout(row)
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(self.refresh)
        lib.addWidget(refresh)
        tabs.addTab(library, "LIBRARY")
        self.side_tabs = tabs
        return tabs

    # -------------------------------------------------------------- state
    def _snapshot(self):
        return copy.deepcopy({key: value for key, value in self.model.items()})

    def _load_model(self, model, pixmap, saved=True):
        self.model = model
        self.pixmap = pixmap
        self.history, self.future = [], []
        self.canvas.selected = -1
        self.canvas.set_model(self.model, self.pixmap)
        self.saved_snapshot = copy.deepcopy(self._comparable()) if saved else None
        self._previous = self._snapshot()
        self._fill_map_form()
        self._selection_changed(-1)
        self.canvas.fit()
        self._update_chrome()

    def _comparable(self):
        return {key: value for key, value in self.model.items() if key not in ("id", "version")}

    @property
    def dirty(self):
        return self._comparable() != self.saved_snapshot

    def _edited(self, what):
        self.history.append((what, self._previous))
        self.history = self.history[-UNDO_LIMIT:]
        self.future = []
        self._previous = self._snapshot()
        self._update_chrome(f"{what}")

    def _commit(self, what):
        """A change made outside the canvas (properties, layers): redraw + undo step."""
        self.canvas.set_model(self.model, self.pixmap)
        self._edited(what)

    def undo(self):
        if not self.history:
            return
        what, before = self.history.pop()
        self.future.append((what, self._snapshot()))
        self._restore(before)
        self._update_chrome(f"undo {what}")

    def redo(self):
        if not self.future:
            return
        what, after = self.future.pop()
        self.history.append((what, self._snapshot()))
        self._restore(after)
        self._update_chrome(f"redo {what}")

    def _restore(self, snapshot):
        background = snapshot.get("background") or ""
        if background != self.model.get("background"):
            self.pixmap = self._pixmap_of(background)
        keep = {"id": self.model.get("id"), "version": self.model.get("version")}   # undo never "unsaves"
        self.model.clear()
        self.model.update(copy.deepcopy(snapshot))
        self.model.update(keep)
        self._previous = self._snapshot()
        self.canvas.set_model(self.model, self.pixmap)
        self._fill_map_form()
        self._selection_changed(self.canvas.selected)

    @staticmethod
    def _pixmap_of(background):
        if not background:
            return None
        pixmap = QPixmap()
        pixmap.loadFromData(base64.b64decode(background))
        return None if pixmap.isNull() else pixmap

    def _update_chrome(self, last=""):
        mark = "  ●" if self.dirty else ""
        self.name_label.setText(f"{self.model['name']}{mark}" + ("" if self.model.get("id") else "  (not saved)"))
        self.undo_button.setEnabled(bool(self.history))
        self.redo_button.setEnabled(bool(self.future))
        self.undo_button.setToolTip(f"Undo {self.history[-1][0]} (Ctrl+Z)" if self.history else "Nothing to undo")
        self.redo_button.setToolTip(f"Redo {self.future[-1][0]} (Ctrl+Y)" if self.future else "Nothing to redo")
        self.cols_spin.setValue(int(self.model["cols"]))
        self.rows_spin.setValue(int(self.model["rows"]))
        pins = self.model["pins"]
        enemies = sum(1 for pin in pins if pin["kind"] == "ENEMY")
        spawns = sum(1 for pin in pins if pin["kind"] == "PLAYER" and not pin.get("sheet_id"))
        self._counts = (f"{self.model['cols']}×{self.model['rows']} · {len(self.model['tiles'])} terrain cell(s) · "
                        f"{len(pins)} pin(s): {enemies} enemy, {spawns} spawn")
        self._last = last or getattr(self, "_last", "")
        self._show_status()

    def _show_status(self, cell=None):
        where = f"cell {cell[0]},{cell[1]}  ·  " if cell else ""
        hint = TOOL_HINTS.get(self.canvas.tool, "")
        done = f"  ·  last: {self._last}" if getattr(self, "_last", "") else ""
        self.status.setText(f"{where}{hint}  ·  {getattr(self, '_counts', '')}{done}")

    def _hovered(self, x, y):
        self._show_status((x, y) if x >= 0 else None)

    def _flash(self, text):
        self.main.app_status_bar.showMessage(f"MAP EDITOR // {text}", 5000)

    # ---------------------------------------------------------- tools
    def set_tool(self, key):
        self.canvas.tool = key
        self.tool_buttons[key].setChecked(True)
        self.canvas.setCursor(Qt.CursorShape.OpenHandCursor if key == "pan" else Qt.CursorShape.CrossCursor
                              if key != "select" else Qt.CursorShape.ArrowCursor)
        self._show_status()

    def set_terrain(self, key):
        self.canvas.terrain = key
        self.terrain_buttons[key].setChecked(True)
        if self.canvas.tool not in ("brush", "rect", "line", "fill"):
            self.set_tool("brush")

    def set_pin_kind(self, key):
        self.canvas.pin_kind = key
        self.kind_buttons[key].setChecked(True)
        self.set_tool("pin")

    def _picked(self, tile):
        if tile:
            self.set_terrain(tile)
        else:
            self.set_tool("erase")

    # ------------------------------------------------------ properties
    def _fill_map_form(self):
        self._filling = True
        try:
            self.map_name.setText(self.model["name"])
            self.map_description.setText(self.model.get("description") or "")
            if self.map_notes.toPlainText() != (self.model.get("notes") or ""):
                self.map_notes.setPlainText(self.model.get("notes") or "")
            self.opacity.setValue(int(self.model.get("background_opacity") or 70))
            self.fog_on.setChecked(bool(self.model["fog"].get("on")))
        finally:
            self._filling = False

    def _map_fields_changed(self):
        if self._filling:
            return
        name = " ".join(self.map_name.text().split()) or self.model["name"]
        description = self.map_description.text().strip()
        if (name, description) != (self.model["name"], self.model.get("description") or ""):
            self.model["name"], self.model["description"] = name, description
            self._commit("rename the map")

    def _notes_changed(self):
        if not self._filling:
            self.model["notes"] = self.map_notes.toPlainText()
            self._update_chrome()

    def _selection_changed(self, index):
        pin = self.model["pins"][index] if 0 <= index < len(self.model["pins"]) else None
        self.map_form.setVisible(pin is None)
        self.pin_form.setVisible(pin is not None)
        self.props_title.setText("MAP" if pin is None else f"PIN · {pin['name']}")
        if pin is None:
            return
        self._filling = True
        try:
            self.pin_name.setText(pin["name"])
            self.pin_kind.setCurrentIndex(max(0, self.pin_kind.findData(pin["kind"])))
            self.pin_hp.setValue(int(pin.get("max_hp") or 10))
            self.pin_turn.setValue(int(pin.get("preset_initiative") or 0))
            self.pin_speed.setValue(int(pin.get("move_speed") if pin.get("move_speed") is not None else DEFAULT_SPEED))
            self.pin_hidden.setChecked(bool(pin.get("hidden")))
            self._fill_sheet_choices(pin)
        finally:
            self._filling = False
        self.side_tabs.setCurrentIndex(0)

    def _fill_sheet_choices(self, pin):
        self.pin_sheet.clear()
        self.pin_sheet.addItem("— spawn point —" if pin["kind"] == "PLAYER" else "— no ficha —", None)
        for sheet in self._sheets:
            owner = f"  //  {sheet.get('owner_name')}" if sheet.get("owner_name") else ""
            self.pin_sheet.addItem(f"{sheet['name']}{owner}", int(sheet["id"]))
        index = self.pin_sheet.findData(pin.get("sheet_id"))
        if pin.get("sheet_id") and index < 0:
            self.pin_sheet.addItem(f"ficha #{pin['sheet_id']} (not found)", int(pin["sheet_id"]))
            index = self.pin_sheet.count() - 1
        self.pin_sheet.setCurrentIndex(max(0, index))

    def _pin_fields_changed(self, *_args):
        index = self.canvas.selected
        if self._filling or not 0 <= index < len(self.model["pins"]):
            return
        pin = self.model["pins"][index]
        changes = {
            "name": " ".join(self.pin_name.text().split()) or pin["name"],
            "kind": self.pin_kind.currentData(), "max_hp": self.pin_hp.value(),
            "preset_initiative": self.pin_turn.value() or None, "move_speed": self.pin_speed.value(),
            "hidden": self.pin_hidden.isChecked(), "sheet_id": self.pin_sheet.currentData(),
        }
        if all(pin.get(key) == value for key, value in changes.items()):
            return
        kind_changed = changes["kind"] != pin["kind"]
        pin.update(changes)
        self._commit(f"edit {pin['name']}")
        self.props_title.setText(f"PIN · {pin['name']}")
        if kind_changed:
            self._filling = True
            try:
                self._fill_sheet_choices(pin)
            finally:
                self._filling = False

    # --------------------------------------------------------- layers
    def _layer_toggled(self, key, on):
        self.canvas.layers[key] = on
        self.canvas.rebuild()

    def choose_background(self):
        path, _ = QFileDialog.getOpenFileName(self, "Map picture", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
        if path:
            self.set_background_image(QImage(path))

    def set_background_image(self, image):
        if image.isNull():
            QMessageBox.warning(self, "Map picture", "That file is not an image Qt can read.")
            return
        if max(image.width(), image.height()) > 1800:
            image = image.scaled(1800, 1800, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        self.model["background"] = self.main._encode_image(image, "JPEG", 82)
        self.pixmap = self._pixmap_of(self.model["background"])
        self._commit("set the picture")

    def clear_background(self):
        if self.model.get("background"):
            self.model["background"] = ""
            self.pixmap = None
            self._commit("remove the picture")

    def _opacity_preview(self, value):
        if not self._filling:
            self.model["background_opacity"] = int(value)
            self.canvas.set_model(self.model, self.pixmap)

    def _opacity_changed(self):
        if not self._filling:
            self._commit("picture opacity")

    def _fog_toggled(self, on):
        self.model["fog"]["on"] = bool(on)
        self._commit("fog on" if on else "fog off")

    def _fog_everything(self, reveal):
        cols, rows = int(self.model["cols"]), int(self.model["rows"])
        self.model["fog"]["revealed"] = [f"{x},{y}" for y in range(rows) for x in range(cols)] if reveal else []
        self._commit("reveal all" if reveal else "cover all")

    def resize_map(self):
        cols, rows = self.cols_spin.value(), self.rows_spin.value()
        if (cols, rows) == (int(self.model["cols"]), int(self.model["rows"])):
            return
        lost = [pin["name"] for pin in self.model["pins"] if int(pin["x"]) >= cols or int(pin["y"]) >= rows]
        if lost and QMessageBox.question(
                self, "Resize", f"{', '.join(lost)} would fall off the map and be removed. Resize anyway?"
        ) != QMessageBox.StandardButton.Yes:
            self.cols_spin.setValue(int(self.model["cols"]))
            self.rows_spin.setValue(int(self.model["rows"]))
            return
        self.model["cols"], self.model["rows"] = cols, rows
        self.model["tiles"] = {key: value for key, value in self.model["tiles"].items()
                               if int(key.split(",")[0]) < cols and int(key.split(",")[1]) < rows}
        self.model["pins"] = [pin for pin in self.model["pins"] if int(pin["x"]) < cols and int(pin["y"]) < rows]
        self.model["fog"]["revealed"] = [cell for cell in self.model["fog"].get("revealed") or []
                                         if int(cell.split(",")[0]) < cols and int(cell.split(",")[1]) < rows]
        self.canvas.selected = -1
        self._commit(f"resize to {cols}×{rows}")
        self.canvas.fit()

    # --------------------------------------------------------- files
    def _confirm_discard(self):
        if not self.dirty:
            return True
        return QMessageBox.question(self, "Unsaved changes", f"Discard the changes to {self.model['name']}?") \
            == QMessageBox.StandardButton.Yes

    def new_layout(self):
        if self._confirm_discard():
            self._load_model(empty_layout(), None)

    def _payload(self):
        return {key: value for key, value in self.model.items() if key not in ("id", "version")}

    def save(self, as_new=False):
        as_new = as_new is True          # (a button's clicked() passes False)
        actor = int(self.main.user["id"])
        layout_id = None if as_new or not self.model.get("id") else int(self.model["id"])
        payload, version = self._payload(), self.model.get("version")

        def done(saved):
            self.model["id"], self.model["version"] = saved["id"], saved["version"]
            self.saved_snapshot = copy.deepcopy(self._comparable())
            self._update_chrome(f"saved {saved['name']}")
            self._flash(f"SAVED {saved['name']}")
            self.refresh()

        def work():
            new_id = self.main.layouts.save_layout(payload, actor, layout_id, expected_version=version)
            return self.main.layouts.get_layout(new_id, actor)

        self.main._run(work, done, "SAVING LAYOUT")

    def save_as(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "Save as", "Name of the new layout", text=f"{self.model['name']} 2")
        if ok and name.strip():
            self.model["name"] = " ".join(name.split())[:40]
            self.model["id"], self.model["version"] = None, None
            self._fill_map_form()
            self.save(as_new=True)

    def open_layout(self, layout_id):
        if layout_id is None or not self._confirm_discard():
            return
        actor = int(self.main.user["id"])

        def done(layout):
            self._load_model(layout, self._pixmap_of(layout.get("background")))

        self.main._run(lambda: self.main.layouts.get_layout(layout_id, actor), done, "OPENING LAYOUT")

    def duplicate_layout(self):
        layout_id = self._library_choice()
        if layout_id is None:
            return
        actor = int(self.main.user["id"])
        self.main._run(lambda: self.main.layouts.duplicate_layout(layout_id, actor), lambda _id: self.refresh(),
                       "DUPLICATING LAYOUT")

    def delete_layout(self):
        layout_id = self._library_choice()
        if layout_id is None:
            return
        name = next((item["name"] for item in self._library if item["id"] == layout_id), "this layout")
        if QMessageBox.question(self, "Delete layout", f"Delete {name}? Battles made from it stay.") \
                != QMessageBox.StandardButton.Yes:
            return
        actor = int(self.main.user["id"])

        def done(_result):
            if self.model.get("id") == layout_id:
                self.model["id"], self.model["version"] = None, None
                self.saved_snapshot = None
                self._update_chrome("deleted from the library")
            self.refresh()

        self.main._run(lambda: self.main.layouts.delete_layout(layout_id, actor), done, "DELETING LAYOUT")

    def _library_choice(self):
        item = self.library_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def refresh(self):
        """Library, fichas (for the pin ficha box) and battles (for LOAD / IMPORT)."""
        actor = int(self.main.user["id"])

        def done(result):
            self._library, self._sheets, self._sessions = result
            self._show_library()
            if 0 <= self.canvas.selected < len(self.model["pins"]):
                self._selection_changed(self.canvas.selected)

        self.main._run(lambda: (self.main.layouts.list_layouts(actor), self.main.sheets.list_sheets(actor),
                                self.main.battle.list_sessions()), done, "LOADING LAYOUTS", quiet=True, queue=True)

    def _show_library(self, *_args):
        text = self.library_filter.text().strip().lower()
        chosen = self._library_choice()
        self.library_list.clear()
        for item in self._library:
            if text and text not in item["name"].lower() and text not in (item.get("description") or "").lower():
                continue
            row = QListWidgetItem(f"{item['name']}\n   {item['cols']}×{item['rows']} · {item['enemies']} enemy · "
                                  f"{item['spawns']} spawn" + (" · picture" if item.get("has_background") else ""))
            row.setToolTip(item.get("description") or "")
            row.setData(Qt.ItemDataRole.UserRole, item["id"])
            self.library_list.addItem(row)
            if item["id"] == chosen or (chosen is None and item["id"] == self.model.get("id")):
                self.library_list.setCurrentItem(row)

    # ------------------------------------------------------ battles
    def _load_menu(self):
        if not self.model.get("id") or self.dirty:
            QMessageBox.information(self, "Load into battle", "SAVE the layout first: the saved version is loaded.")
            return
        menu = QMenu(self)
        menu.addAction("As a NEW battle (operation players on the spawns)",
                       lambda: self.load_into_battle(None, True))
        menu.addAction("As a NEW battle (no players)", lambda: self.load_into_battle(None, False))
        setups = [row for row in self._sessions if row.get("status") != "BATTLE"]
        if setups:
            sub = menu.addMenu("Onto a battle in SETUP (replaces its map, keeps its pins)")
            for row in setups:
                sub.addAction(str(row["title"]), lambda sid=int(row["id"]): self.load_into_battle(sid, True))
        menu.exec(self.cursor().pos())

    def load_into_battle(self, session_id, with_players):
        actor = int(self.main.user["id"])
        layout_id = int(self.model["id"])

        def done(new_id):
            self._flash(f"{self.model['name']} loaded into a battle")
            self.main._select_session_next = int(new_id)
            self.main.nav.setCurrentRow(9)
            self.main.refresh_sessions()

        self.main._run(lambda: self.main.layouts.apply_layout(layout_id, actor, session_id=session_id,
                                                              with_players=with_players), done, "LOADING INTO BATTLE")

    def _import_menu(self):
        if not self._sessions:
            QMessageBox.information(self, "Import", "There are no battles to import yet.")
            return
        menu = QMenu(self)
        for row in self._sessions:
            menu.addAction(f"{row['title']}  //  {row['status']}",
                           lambda sid=int(row["id"]), title=str(row["title"]): self.import_battle(sid, title))
        menu.exec(self.cursor().pos())

    def import_battle(self, session_id, title):
        if not self._confirm_discard():
            return
        actor = int(self.main.user["id"])
        names = {item["name"].lower() for item in self._library}
        name, number = title[:34], 2
        while name.lower() in names:
            name, number = f"{title[:30]} {number}", number + 1

        def work():
            layout_id = self.main.layouts.layout_from_session(session_id, actor, name)
            return self.main.layouts.get_layout(layout_id, actor)

        def done(layout):
            self._load_model(layout, self._pixmap_of(layout.get("background")))
            self.refresh()

        self.main._run(work, done, "IMPORTING BATTLE")


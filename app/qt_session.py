"""Battle board: grid map, tiles and pins for battle sessions."""
from __future__ import annotations

import html

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QFrame, QGraphicsItem, QGraphicsPathItem, QGraphicsPixmapItem, QGraphicsPolygonItem,
    QGraphicsRectItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QToolButton, QVBoxLayout,
)

CELL = 48.0
CARRY_SCALE = 0.62     # a carried pin is drawn this small ...
CARRY_SHIFT = 0.34     # ... on this corner of its carrier (front: bottom right, back: top left)
KIND_COLORS = {"PLAYER": "#2f7fe0", "ALLY": "#2fa866", "ENEMY": "#d03a3a"}
STATE_COLORS = {"INTACT": None, "HURT": "#ff9d45", "DEFEATED": "#6f7d74"}
TILE_COLORS = {
    "WALL": "#3b403b",
    "DOOR": "#8a5a24",          # closed: blocks like a wall
    "DOOR_OPEN": "#3a2d1c",     # open: walk through
    "COVER": "#6b5a3a",
    "WATER": "#1f4f7a",
    "HAZARD": "#7a1f2a",
}
# 10.16: the GM's own terrains (TERRAIN TYPES): their colours come with the battle state.
TERRAIN_COLORS = {}
CUSTOM_TERRAIN_COLOR = "#5f6b3a"
TILE_LABELS = {"WALL": "WALL", "COVER": "HALF COVER", "WATER": "WATER", "HAZARD": "HAZARD", "DOOR": "DOOR (closed)",
               "DOOR_OPEN": "DOOR (open)"}


def tile_color(tile):
    """The colour a tile is painted with (built-in, the GM's terrain, or a
    plain olive for a terrain this map doesn't know any more)."""
    return TILE_COLORS.get(tile) or TERRAIN_COLORS.get(tile) or CUSTOM_TERRAIN_COLOR


def remember_terrains(terrains):
    """Keep the GM's terrain colours from a battle state."""
    for item in terrains or []:
        if isinstance(item, dict) and item.get("name") and item.get("color"):
            TERRAIN_COLORS[str(item["name"])] = str(item["color"])
STATIC_TAG = "layer"     # 10.24.1: the floor / tiles / grid / fog items kept between redraws
FLOOR = QColor("#0f1a14")
GRID_LINE = QColor("#22392c")
FOG_BRUSHES = ("FOG_REVEAL", "FOG_COVER")
PLACE_DOOR = "PLACE_DOOR"     # brush: a door of the chosen size from the clicked cell
# Targeting mode's visual states (the FICHAS attack preview uses them too).
TARGET_COLORS = {
    "valid": "#4da3ff",          # 1. tiles you may aim at
    "trajectory": "#ffd84d",     # 2. the path of the shot
    "affected": "#ff4d4d",       # 3. tiles it hits
    "affected_edge": "#ff9a9a",
    "invalid": "#9aa3a0",        # 4. in range but can't be aimed at (hatched)
    "invalid_mark": "#ff5c5c",   #    red cross under the mouse
    "selected": "#ffffff",       # 5. the chosen tile
    "chain": "#c58bff",
}
EFFECT_COLORS = {"ZONA": "#b05cff", "ARMADILHA": "#ff9f1c", "BARREIRA": "#5ce1ff"}


def _color(name, alpha):
    color = QColor(name)
    color.setAlpha(alpha)
    return color

try:
    from .battle import DEFAULT_SPEED, fog_of, movement_blockers, parse_cell, reachable_cells
    from .qt_fx import FX_TAG, BoardFx
    from .targeting import BLOCKING_TILES, Board, clean_ability, effect_cells, resolve, target_tiles
except ImportError:
    from battle import DEFAULT_SPEED, fog_of, movement_blockers, parse_cell, reachable_cells
    from qt_fx import FX_TAG, BoardFx
    from targeting import BLOCKING_TILES, Board, clean_ability, effect_cells, resolve, target_tiles


def _font(size, weight=QFont.Weight.Bold):
    font = QFont(QApplication.font())
    font.setPointSizeF(size)
    font.setWeight(weight)
    return font


class TokenItem(QGraphicsItem):
    """One pin: coloured disc, state ring, initials, name plate, HP bar."""

    RADIUS = 18.0

    def __init__(self, pin, accent):
        super().__init__()
        self.pin = dict(pin)
        self.accent = QColor(accent)
        self.selected = False
        self.current_turn = False
        self.picture = None          # 10.22: the ficha's pin picture (a QImage), else the initials
        self.carry = None            # 10.22: "front" / "back" when another pin carries this one
        self.carry_offset = None     # 10.23: where it sits on its carrier (it follows a drag)
        self.setZValue(5)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.name_font = _font(7.5)
        self.initials_font = _font(10)
        self.tag_font = _font(6.2)

    def boundingRect(self):
        return QRectF(-CELL, -CELL / 2 - 16, CELL * 2, CELL + 46)

    def paint(self, painter, _option, _widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pin = self.pin
        state = pin.get("state", "INTACT")
        kind_color = QColor(KIND_COLORS.get(pin.get("kind"), "#888888"))
        defeated = state == "DEFEATED"
        r = self.RADIUS
        if self.current_turn:
            glow = QColor(self.accent)
            glow.setAlpha(110)
            painter.setPen(QPen(glow, 7))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(0, 0), r + 6, r + 6)
        if self.selected:
            painter.setPen(QPen(QColor("#ffffff"), 1.6, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(0, 0), r + 3.5, r + 3.5)
        painter.setOpacity(0.55 if defeated else 1.0)
        fill = QColor("#3a3f3a") if defeated else kind_color.darker(150)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawEllipse(QPointF(0, 0), r, r)
        if self.picture is not None and not self.picture.isNull():
            # 10.22: the ficha's own picture inside the ring (the ring keeps the side's colour).
            clip = QPainterPath()
            clip.addEllipse(QPointF(0, 0), r - 1.2, r - 1.2)
            painter.save()
            painter.setClipPath(clip)
            painter.drawImage(QRectF(-r, -r, 2 * r, 2 * r), self.picture)
            painter.restore()
        ring_color = QColor(STATE_COLORS.get(state) or kind_color.lighter(140).name())
        ring = QPen(ring_color, 3.2)
        if state == "HURT":
            ring.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(ring)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(0, 0), r, r)
        if self.picture is None or self.picture.isNull():
            initials = "".join(part[0] for part in str(pin.get("name", "?")).split()[:2]).upper() or "?"
            painter.setFont(self.initials_font)
            painter.setPen(QColor("#f2f6f0"))
            painter.drawText(QRectF(-r, -r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, initials[:2])
        if defeated:
            painter.setPen(QPen(QColor("#e6e6e6"), 2.4))
            painter.drawLine(QPointF(-r * 0.6, -r * 0.6), QPointF(r * 0.6, r * 0.6))
            painter.drawLine(QPointF(-r * 0.6, r * 0.6), QPointF(r * 0.6, -r * 0.6))
        painter.setOpacity(1.0)
        if pin.get("own"):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#ffd54a"))
            painter.drawEllipse(QPointF(r * 0.72, -r * 0.72), 4, 4)
        if pin.get("hidden"):
            painter.setPen(QPen(QColor("#ffffff"), 1, Qt.PenStyle.DotLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(-r - 2, -r - 2, 2 * r + 4, 2 * r + 4))
        if pin.get("awaiting_roll"):
            # Waiting for this pin's initiative roll: gold "d20" badge.
            painter.setPen(QPen(QColor("#2a2105"), 1))
            painter.setBrush(QColor("#ffd54a"))
            badge = QRectF(-r * 0.72 - 9, -r * 0.72 - 7, 18, 12)
            painter.drawRoundedRect(badge, 3, 3)
            painter.setFont(self.tag_font)
            painter.setPen(QColor("#2a2105"))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, "d20")
        conditions = pin.get("conditions") or []
        if conditions:
            # Up to three condition tags above the token (ATO·2 = 2 rounds left).
            painter.setFont(self.tag_font)
            tag_metrics = QFontMetricsF(self.tag_font)
            tags = []
            for entry in conditions[:3]:
                text = str(entry.get("name", "?"))[:3]
                if entry.get("rounds"):
                    text += f"·{entry['rounds']}"
                tags.append(text)
            if len(conditions) > 3:
                tags.append(f"+{len(conditions) - 3}")
            widths = [tag_metrics.horizontalAdvance(tag) + 6 for tag in tags]
            x = -(sum(widths) + 2 * (len(widths) - 1)) / 2
            for tag, width in zip(tags, widths):
                rect = QRectF(x, -r - 15, width, 11)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(255, 157, 69, 225))
                painter.drawRoundedRect(rect, 3, 3)
                painter.setPen(QColor("#1d1206"))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, tag)
                x += width + 2
        # HP bar only when this viewer is allowed to know the numbers.
        y = r + 3
        if pin.get("hp") is not None and pin.get("max_hp"):
            fraction = max(0.0, min(1.0, int(pin["hp"]) / max(1, int(pin["max_hp"]))))
            bar = QRectF(-r, y, 2 * r, 4)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 180))
            painter.drawRect(bar)
            color = "#45db88" if fraction > 0.6 else "#e6c45a" if fraction > 0.3 else "#ff4d5a"
            painter.setBrush(QColor(color))
            painter.drawRect(QRectF(bar.left(), bar.top(), bar.width() * fraction, bar.height()))
            y += 6
        if pin.get("fv") is not None and pin.get("max_fv"):
            fraction = max(0.0, min(1.0, int(pin["fv"]) / max(1, int(pin["max_fv"]))))
            bar = QRectF(-r, y - 1, 2 * r, 3)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 180))
            painter.drawRect(bar)
            painter.setBrush(QColor("#4aa3ff"))
            painter.drawRect(QRectF(bar.left(), bar.top(), bar.width() * fraction, bar.height()))
            y += 4
        metrics = QFontMetricsF(self.name_font)
        label = str(pin.get("name", ""))
        width = min(CELL * 2 - 4, metrics.horizontalAdvance(label) + 10)
        plate = QRectF(-width / 2, y, width, metrics.height() + 2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(5, 9, 8, 215))
        painter.drawRoundedRect(plate, 3, 3)
        painter.setFont(self.name_font)
        painter.setPen(QColor("#eef4ef"))
        painter.drawText(
            plate, Qt.AlignmentFlag.AlignCenter,
            metrics.elidedText(label, Qt.TextElideMode.ElideRight, width - 6),
        )


class FloatingPanel(QFrame):
    """A small panel floating over a map (like the admin map's MAP KEY):
    drag it by its header, fold it with the - button. Its place is kept as a
    fraction of the map so it stays put when the window resizes;
    ``stateChanged(collapsed, x, y)`` fires after a move or fold."""

    stateChanged = Signal(bool, float, float)

    def __init__(self, title, content, parent, width=236):
        super().__init__(parent)
        self.setObjectName("floatingPanel")
        self.setStyleSheet(
            "QFrame#floatingPanel { background: rgba(5, 9, 8, 228); border: 1px solid rgba(255, 255, 255, 46);"
            " border-radius: 6px; }"
            " QLabel#floatingTitle { color: #9fb3a6; font-size: 8pt; font-weight: 700; letter-spacing: 1px;"
            " background: transparent; border: 0; }"
            " QToolButton#floatingFold { color: #eef4ef; background: rgba(255,255,255,18);"
            " border: 1px solid rgba(255,255,255,70); border-radius: 3px; padding: 0; }")
        self.content = content
        self.collapsed = False
        self.fraction = (1.0, 0.0)          # top-right of the map by default
        self._drag_offset = None
        self._drag_moved = False
        self._width = width
        self._content_height = 200
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 3, 6, 6)
        layout.setSpacing(3)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel(f"⠿  {title}")
        self.title.setObjectName("floatingTitle")
        self.title.setCursor(Qt.CursorShape.OpenHandCursor)
        self.title.setToolTip("Drag to move · click - to fold")
        header.addWidget(self.title, 1)
        self.fold = QToolButton()
        self.fold.setObjectName("floatingFold")
        self.fold.setText("–")
        self.fold.setFixedSize(18, 16)
        self.fold.setToolTip("Fold / unfold")
        self.fold.clicked.connect(lambda: self.set_collapsed(not self.collapsed))
        header.addWidget(self.fold)
        layout.addLayout(header)
        layout.addWidget(content)
        self.title.installEventFilter(self)
        # The map's viewport is resized after the view itself: follow it.
        viewport = getattr(parent, "viewport", None)
        self._watched = viewport() if callable(viewport) else parent
        self._watched.installEventFilter(self)
        self._apply_size()
        self.raise_()

    # ------------------------------------------------------------- size
    HEADER = 24

    def set_content_height(self, height):
        """How tall the content wants to be (capped by the map's height)."""
        self._content_height = max(40, int(height))
        self._apply_size()

    def _apply_size(self):
        if self.collapsed:
            self.setFixedSize(max(120, self.title.sizeHint().width() + 44), self.HEADER)
        else:
            area = self._area()
            room = max(80, area.height() - 16)
            self.setFixedSize(self._width, min(room, self.HEADER + 9 + self._content_height))
        self.content.setVisible(not self.collapsed)
        self.fold.setText("+" if self.collapsed else "–")
        self.place()

    def set_collapsed(self, collapsed, notify=True):
        collapsed = bool(collapsed)
        if collapsed == self.collapsed:
            return
        self.collapsed = collapsed
        self._apply_size()
        if notify:
            self.stateChanged.emit(self.collapsed, *self.fraction)

    # ------------------------------------------------------------ place
    def _area(self):
        parent = self.parentWidget()
        if parent is None:
            return self.rect()
        viewport = getattr(parent, "viewport", None)
        return viewport().geometry() if callable(viewport) else parent.rect()

    def place(self):
        area = self._area().adjusted(6, 6, -6, -6)
        free_x, free_y = max(0, area.width() - self.width()), max(0, area.height() - self.height())
        self.move(area.left() + round(free_x * self.fraction[0]), area.top() + round(free_y * self.fraction[1]))

    def set_fraction(self, x_fraction, y_fraction):
        self.fraction = (min(1.0, max(0.0, float(x_fraction))), min(1.0, max(0.0, float(y_fraction))))
        self.place()

    def eventFilter(self, watched, event):
        if watched is self._watched and event.type() == QEvent.Type.Resize:
            self._apply_size()
            return False
        if watched is self.title:
            kind = event.type()
            if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._drag_offset = event.globalPosition().toPoint() - self.pos()
                self._drag_moved = False
                self.title.setCursor(Qt.CursorShape.ClosedHandCursor)
                return True
            if kind == QEvent.Type.MouseMove and self._drag_offset is not None:
                area = self._area().adjusted(6, 6, -6, -6)
                target = event.globalPosition().toPoint() - self._drag_offset
                target.setX(min(max(area.left(), target.x()), max(area.left(), area.right() - self.width())))
                target.setY(min(max(area.top(), target.y()), max(area.top(), area.bottom() - self.height())))
                if target != self.pos():
                    self._drag_moved = True
                    self.move(target)
                return True
            if kind == QEvent.Type.MouseButtonRelease and self._drag_offset is not None:
                self._drag_offset = None
                self.title.setCursor(Qt.CursorShape.OpenHandCursor)
                if self._drag_moved:
                    area = self._area().adjusted(6, 6, -6, -6)
                    free_x = max(1, area.width() - self.width())
                    free_y = max(1, area.height() - self.height())
                    self.fraction = (min(1.0, max(0.0, (self.x() - area.left()) / free_x)),
                                     min(1.0, max(0.0, (self.y() - area.top()) / free_y)))
                    self.stateChanged.emit(self.collapsed, *self.fraction)
                return True
            if kind == QEvent.Type.MouseButtonDblClick:
                self.set_collapsed(not self.collapsed)
                return True
        return super().eventFilter(watched, event)

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_size()

    def wheelEvent(self, event):
        event.accept()                       # never zoom the map under the panel


class BattleBoard(QGraphicsView):
    """Grid map. Left-drag moves pins (when allowed) or paints with a brush."""

    pinSelected = Signal(object)
    pinMoved = Signal(int, int, int)
    tilesPainted = Signal(list, str)
    pinContextRequested = Signal(object, QPoint)
    moveRejected = Signal(str)
    aimChanged = Signal()
    attackRequested = Signal(int, int)   # a valid tile was clicked while aiming
    moveRequested = Signal(int, int, int)  # a player's move out of turn (the GM decides)
    targetingCancelled = Signal()
    pinDoubleClicked = Signal(int)       # a pin's details (the PIN pop-up)

    # PREFERENCES > BATTLE MAP MOUSE WHEEL (shared by every battle map).
    WHEEL_MODES = {
        "GOOGLE": "Google Maps style: wheel scrolls, Shift+wheel sideways, Ctrl+wheel zooms",
        "ZOOM": "Classic: wheel zooms at the mouse (Shift+wheel / Ctrl+wheel scroll)",
    }
    wheel_mode = "GOOGLE"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHints(self.renderHints() | QPainter.RenderHint.Antialiasing)
        self.setBackgroundBrush(QColor("#070b09"))
        self.setMinimumSize(320, 220)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.cols, self.rows = 16, 10
        self.tiles = {}
        self.tokens = {}
        self.accent = QColor("#54f5a1")
        self.admin = False
        self.viewer_id = None
        self.brush = None
        self.token_images = {}           # 10.22: sheet_id -> QImage (the fichas' pin pictures)
        self.door_shape = (2, False)     # PLACE DOOR: (cells, downwards) — the GM's door boxes
        self._brush_ghost = None         # 10.21: what the brush would paint, under the mouse
        self.context_cell = None
        self.selected_pin = None
        self.current_turn = None
        self._drag = None
        self._painted = []
        self._tile_items = {}
        self._fitted = False
        self._user_zoomed = False
        self.background = None
        self.background_opacity = 0.7
        self._background_serial = 0      # 10.24.1: bumped with each new image (the cached layer redraws)
        self._static_key = None          # 10.24.1: what the floor / tiles / grid / fog layer shows now
        self._drawn_tiles = {}           # (x, y) -> the tile drawn there
        self._fog_drawn = None           # the fog drawn (_fog_signature)
        self.fog = {"on": False, "revealed": set()}
        self._fog_layer = None           # 10.24.1: the fog, one shape
        self._fog_hatch = None
        self._layer_items = []           # the floor / image / grid lines (held while on the map)
        self._fog_cells = set()          # the cells it covers
        self._range_items = []
        self._attack_items = []
        self._preview_items = []
        self._effect_items = []
        self._valid = None
        self.attack = None          # (pin_id, ability) being aimed (targeting mode)
        self.aim = None             # tile under the mouse while aiming
        self.effects = []           # lasting zones / traps / barriers
        self.pins = []
        self.phase = "SETUP"
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.fx = BoardFx(self)          # 10.18: attacks, hits, reactions... animate
        self._fx_session = None

    # -------------------------------------------------------------- state
    def set_background(self, pixmap, opacity=70):
        """Image under the grid (a floor plan, a photo...). None clears it."""
        self.background = pixmap if pixmap is not None and not pixmap.isNull() else None
        self.background_opacity = max(0.1, min(1.0, int(opacity) / 100))
        self._background_serial += 1
    def set_token_images(self, images):
        """10.22: {sheet_id: QImage}; redraws the pins that show one."""
        self.token_images = dict(images or {})
        for token in self.tokens.values():
            sheet = token.pin.get("token_sheet") or token.pin.get("sheet_id")
            token.picture = self.token_images.get(sheet) if sheet else None
            token.update()

    def set_state(self, state, viewer_id):
        session = state["session"]
        old_pins, old_tiles = [dict(pin) for pin in self.pins], dict(self.tiles)
        same_battle = self._fx_session is not None and self._fx_session == session.get("id")
        self.admin = bool(state.get("admin"))
        self.viewer_id = viewer_id
        resized = (self.cols, self.rows) != (int(session["grid_cols"]), int(session["grid_rows"]))
        self.cols, self.rows = int(session["grid_cols"]), int(session["grid_rows"])
        self.tiles = dict(session.get("tiles") or {})
        remember_terrains(session.get("terrains"))
        self.fog = fog_of(session)
        self.current_turn = session.get("turn_pin_id") if session.get("status") == "BATTLE" else None
        self.phase = session.get("phase") or ("BATTLE" if session.get("status") == "BATTLE" else "SETUP")
        self.pins = list(state.get("pins") or [])
        self.effects = list(session.get("effects") or [])
        self._valid = None
        self._rebuild(self.pins)
        if resized or not self._fitted:
            self.fit()
        if same_battle and not resized:
            self.fx.changed(old_pins, old_tiles, CELL)
        self._fx_session = session.get("id")
        self.fx.play(session.get("id"), session.get("fx"))

    def clear_board(self):
        self.fx.stop()
        self._scene.clear()
        self._static_key, self._drawn_tiles, self._fog_drawn = None, {}, None
        self._layer_items, self._fog_hatch = [], None
        self.tokens, self._tile_items = {}, {}
        self._fog_layer, self._fog_cells, self._range_items, self.pins = None, set(), [], []
        self._attack_items, self._preview_items, self._effect_items = [], [], []

    def fit(self):
        self.fitInView(self._scene.sceneRect().adjusted(-8, -8, 8, 8), Qt.AspectRatioMode.KeepAspectRatio)
        self._fitted = True
        self._user_zoomed = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._user_zoomed:
            self.fit()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._user_zoomed:
            self.fit()

    def set_accent(self, color):
        self.accent = QColor(color)
        for token in self.tokens.values():
            token.accent = self.accent
            token.update()

    def can_move(self, pin):
        if pin.get("carried_by") is not None:
            return False                  # 10.23: carried: it rides on the carrier (DROP / GET DOWN first)
        return self.admin or (pin.get("own") and pin.get("kind") == "PLAYER")

    def _layer_key(self):
        """What the whole floor / image / tiles / grid / fog layer depends on (the tiles and the fog
        themselves are compared with what's drawn, cell by cell: see _rebuild)."""
        return (self.cols, self.rows, self.admin, self._background_serial, self.background_opacity,
                tuple(sorted(TERRAIN_COLORS.items())))

    def _fog_signature(self):
        return bool(self.fog["on"]), frozenset(self.fog["revealed"]) if self.fog["on"] else frozenset()

    def _rebuild(self, pins):
        # 10.24.1: the floor, the image, the tiles, the grid and the fog stay when none of them
        # changed (every poll redrew all of them: 1,200 fog squares on a 40x30 map, the image
        # rescaled each time), only the pins / zones / range / aim are drawn again.
        key = self._layer_key()
        keep = key == self._static_key
        # Everything else but the animations playing right now (they finish on their own).
        # (topLevelItem, not parentItem: on PySide6 6.12 parentItem() of a top-level item hands it
        # to Python, which deletes it as soon as nothing in Python holds it — the kept map vanished)
        for item in self._scene.items():
            if item.topLevelItem() is item and item.data(0) != FX_TAG and not (keep and item.data(1) == STATIC_TAG):
                self._scene.removeItem(item)
        self.tokens = {}
        self._range_items = []
        self._attack_items, self._preview_items, self._effect_items = [], [], []
        self._valid = None
        if not keep:
            self._tile_items, self._fog_layer, self._fog_cells, self._layer_items = {}, None, set(), []
            self._drawn_tiles = {}
            self._build_layer()
            self._static_key = key
        else:
            # Only the cells that changed (a brush stroke of the GM's, a door opened...: it used to
            # repaint the whole map), measured against what's drawn: a stroke drawn here that the
            # server refused goes too.
            wanted = {}
            for cell, tile in self.tiles.items():
                x, y = (int(part) for part in str(cell).split(","))
                if tile and tile != "FLOOR":
                    wanted[(x, y)] = tile
            for x, y in set(self._drawn_tiles) | set(wanted):
                if self._drawn_tiles.get((x, y)) != wanted.get((x, y)):
                    self._paint_tile_item(x, y, wanted.get((x, y), ""))
            if self._fog_drawn != self._fog_signature():
                self._paint_fog()
        self._place_pins(pins)

    def _build_layer(self):
        self._scene.setSceneRect(0, 0, self.cols * CELL, self.rows * CELL)
        floor = QGraphicsRectItem(0, 0, self.cols * CELL, self.rows * CELL)
        floor.setBrush(FLOOR)
        floor.setPen(Qt.PenStyle.NoPen)
        floor.setData(1, STATIC_TAG)
        self._scene.addItem(floor)
        self._layer_items = [floor]      # (held: see _rebuild)
        if self.background is not None:
            scaled = self.background.scaled(
                int(self.cols * CELL), int(self.rows * CELL),
                Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
            )
            picture = QGraphicsPixmapItem(scaled)
            picture.setOpacity(self.background_opacity)
            picture.setZValue(0.5)
            picture.setData(1, STATIC_TAG)
            self._scene.addItem(picture)
            self._layer_items.append(picture)
        for key, tile in self.tiles.items():
            x, y = (int(part) for part in key.split(","))
            self._paint_tile_item(x, y, tile)
        pen = QPen(GRID_LINE, 1)
        pen.setCosmetic(True)
        lines = [self._scene.addLine(col * CELL, 0, col * CELL, self.rows * CELL, pen) for col in range(self.cols + 1)]
        lines += [self._scene.addLine(0, row * CELL, self.cols * CELL, row * CELL, pen) for row in range(self.rows + 1)]
        for line in lines:
            line.setZValue(2)
            line.setData(1, STATIC_TAG)
        self._layer_items += lines
        self._paint_fog()

    def _place_pins(self, pins):
        carried = {}
        for pin in pins:
            carry = pin.get("carrying")
            if carry:
                carried[int(carry["pin"])] = carry.get("mode")
        for pin in pins:
            token = TokenItem(pin, self.accent)
            key = pin.get("token_sheet") or pin.get("sheet_id")      # (11.1: a D&D sheet's picture)
            token.picture = self.token_images.get(key) if key else None
            spot = self.cell_center(int(pin["grid_x"]), int(pin["grid_y"]))
            mode = carried.get(int(pin["id"]))
            if mode:
                # 10.22: carried: drawn small on the carrier, in front (princess) or behind (piggyback).
                token.carry = mode
                token.setScale(CARRY_SCALE)
                # 10.24: beside the carrier, on top (it was mostly under it: hard to click).
                token.carry_offset = QPointF(CELL * CARRY_SHIFT * (1 if mode == "COLO" else -1),
                                             CELL * CARRY_SHIFT * (1 if mode == "COLO" else -1))
                token.setPos(spot + token.carry_offset)
                token.setZValue(7)
            else:
                token.setPos(spot)
            token.selected = pin["id"] == self.selected_pin
            token.current_turn = pin["id"] == self.current_turn
            self._scene.addItem(token)
            self.tokens[pin["id"]] = token
        if self.selected_pin not in self.tokens:
            self.selected_pin = None
        self._show_effects()
        self._show_range()
        self._show_attack()

    # ---------------------------------------------------------- fog / range
    def _paint_fog(self):
        """The fog over every cell not revealed. 10.24.1: one shape (the GM's hatch inside it)
        instead of a square per cell: a 40x30 map in the fog was 1,200 items (2,400 for the GM)
        to draw again on every change and to paint on every frame."""
        self._fog_drawn = self._fog_signature()
        if self._fog_layer is not None and self._fog_layer.scene() is self._scene:
            self._scene.removeItem(self._fog_layer)
        self._fog_layer, self._fog_hatch = None, None
        self._fog_cells = set()
        if not self.fog["on"]:
            return
        revealed = self.fog["revealed"]
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        for y in range(self.rows):
            x = 0
            while x < self.cols:
                if f"{x},{y}" in revealed:
                    x += 1
                    continue
                start = x
                while x < self.cols and f"{x},{y}" not in revealed:
                    self._fog_cells.add((x, y))
                    x += 1
                path.addRect(QRectF(start * CELL, y * CELL, (x - start) * CELL, CELL))   # a row's run
        if not self._fog_cells:
            return
        item = QGraphicsPathItem(path)
        if self.admin:
            # The GM sees through the fog, shaded so it's clear what players don't see.
            item.setBrush(QBrush(QColor(0, 0, 0, 165), Qt.BrushStyle.SolidPattern))
            hatch = QGraphicsPathItem(path, item)
            hatch.setBrush(QBrush(QColor(150, 165, 158, 70), Qt.BrushStyle.BDiagPattern))
            hatch.setPen(Qt.PenStyle.NoPen)
            self._fog_hatch = hatch
        else:
            item.setBrush(QColor(3, 5, 4, 248))
        item.setPen(Qt.PenStyle.NoPen)
        item.setZValue(3)
        item.setData(1, STATIC_TAG)
        self._scene.addItem(item)
        self._fog_layer = item

    def range_pin(self):
        """The pin whose movement range is shown: the selected pin you may
        move, else your own pin while it's your turn."""
        if self.phase != "BATTLE":
            return None
        by_id = {pin["id"]: pin for pin in self.pins}
        selected = by_id.get(self.selected_pin)
        if selected and self.can_move(selected) and selected.get("state") != "DEFEATED":
            return selected
        current = by_id.get(self.current_turn)
        if current and current.get("own") and current.get("carried_by") is None:
            return current
        return None

    @staticmethod
    def move_budget(pin, on_turn):
        """Blocks the pin may still walk: what's left of its turn, else its speed."""
        speed = pin.get("move_speed")
        speed = DEFAULT_SPEED if speed is None else int(speed)
        if on_turn and pin.get("move_left") is not None:
            return max(0, int(pin["move_left"]))
        return speed

    def reach_for(self, pin, with_parity=False):
        """(turn start cell, {cell: cost}) measured from where the pin is now,
        with the blocks it has left (same rule as the server: every 2nd
        diagonal of the turn costs 2)."""
        on_turn = pin["id"] == self.current_turn
        start = parse_cell(pin.get("turn_origin")) if on_turn else None
        here = (int(pin["grid_x"]), int(pin["grid_y"]))
        blockers, occupied = movement_blockers(self.pins, pin)
        return start or here, reachable_cells(
            here, self.move_budget(pin, on_turn), self.cols, self.rows,
            self.walk_tiles(), blockers, occupied,
            diagonal_parity=int(pin.get("move_diag") or 0) if on_turn else 0, with_parity=with_parity,
            free_terrain=bool(pin.get("free_terrain")),
        )

    # ------------------------------------------------------------- attack
    # Targeting mode (Wakfu / Dofus style): the chosen ability starts at the
    # attacker's pin, valid tiles light up, the mouse previews the exact
    # trajectory and affected tiles, and a click on a valid tile casts it.
    # Everything is computed by targeting.resolve, the same code the server
    # runs to apply the attack.
    def set_attack(self, pin_id, spec):
        """Enter targeting mode for ``pin_id``'s ability ``spec`` (None
        leaves it)."""
        attack = (pin_id, clean_ability(spec)) if pin_id is not None and clean_ability(spec) else None
        if attack != self.attack:
            self.aim = None
        self.attack = attack
        self._valid = None
        self._show_range()
        self._show_attack()

    def aiming(self):
        """True while an ability is being aimed."""
        return bool(self.attack)

    def engine_board(self):
        pins = [pin for pin in self.pins if not pin.get("hidden")]
        return Board(self.cols, self.rows, self.tiles, pins, self.barrier_cells())

    def barrier_cells(self):
        return {(int(x), int(y)) for effect in self.effects if effect.get("kind") == "BARREIRA"
                for x, y in effect.get("cells") or []}

    def walk_tiles(self):
        """Tiles for movement: live barriers count as walls."""
        tiles = dict(self.tiles)
        for x, y in self.barrier_cells():
            tiles[f"{x},{y}"] = "WALL"
        return tiles

    def _caster(self):
        if not self.attack:
            return None
        return next((pin for pin in self.pins if pin["id"] == self.attack[0]), None)

    def target_cells(self):
        """(valid, blocked) tiles of the ability being aimed."""
        caster = self._caster()
        if caster is None:
            return set(), set()
        if self._valid is None:
            self._valid = target_tiles((int(caster["grid_x"]), int(caster["grid_y"])), self.attack[1],
                                       self.engine_board(), caster)
        return self._valid

    def preview(self):
        """targeting.resolve for the tile under the mouse (or None)."""
        caster = self._caster()
        if caster is None or self.aim is None:
            return None
        return resolve((int(caster["grid_x"]), int(caster["grid_y"])), self.attack[1], self.aim,
                       self.engine_board(), caster, ignore_range=False, empty_ok=True)

    def area_targets(self):
        """Pins the aimed ability would hit right now."""
        shot = self.preview()
        return list(shot["hits"]) if shot and shot["ok"] else []

    def can_fire_at(self, cell):
        """A tile the attack may be fired at: one lit up, or (10.22) an empty
        tile in range and in sight (a guess: someone hidden may be there)."""
        valid, _blocked = self.target_cells()
        if cell in valid:
            return True
        caster = self._caster()
        if caster is None or not self.attack:
            return False
        if getattr(self, "_valid_any", None) is None or self._valid_any[0] != self._valid:
            self._valid_any = (self._valid, target_tiles((int(caster["grid_x"]), int(caster["grid_y"])),
                                                         self.attack[1], self.engine_board(), caster,
                                                         empty_ok=True)[0])
        return cell in self._valid_any[1]

    def _aim_at(self, cell):
        if cell == self.aim:
            return
        self.aim = cell
        self._show_preview()
        self.aimChanged.emit()

    def cancel_targeting(self):
        if self.attack:
            self.set_attack(None, None)
            self.targetingCancelled.emit()

    def _clear_items(self, items):
        for item in items:
            if item.scene() is self._scene:
                self._scene.removeItem(item)
        items.clear()

    def _cell_rect(self, x, y, inset, brush, pen, z):
        item = QGraphicsRectItem(x * CELL + inset, y * CELL + inset, CELL - 2 * inset, CELL - 2 * inset)
        item.setBrush(brush)
        item.setPen(pen)
        item.setZValue(z)
        self._scene.addItem(item)
        return item

    def _show_attack(self):
        """Layer 1 + 4: valid range and the tiles you can't aim at."""
        self._clear_items(self._attack_items)
        self._show_preview()
        if not self.attack:
            return
        valid, blocked = self.target_cells()
        valid_fill, valid_edge = _color(TARGET_COLORS["valid"], 46), _color(TARGET_COLORS["valid"], 150)
        pen = QPen(valid_edge, 1, Qt.PenStyle.DotLine)
        pen.setCosmetic(True)
        for (x, y) in valid:
            self._attack_items.append(self._cell_rect(x, y, 3, valid_fill, pen, 2.6))
        bad = QBrush(_color(TARGET_COLORS["invalid"], 120), Qt.BrushStyle.BDiagPattern)
        for (x, y) in blocked:
            self._attack_items.append(self._cell_rect(x, y, 3, bad, Qt.PenStyle.NoPen, 2.6))

    def _show_preview(self):
        """Layers 2, 3 and 5: trajectory, affected tiles, chosen tile."""
        self._clear_items(self._preview_items)
        caster = self._caster()
        if caster is None or self.aim is None:
            return
        shot = self.preview()
        ax, ay = self.aim
        if not shot or not shot["ok"]:
            # Invalid target: a red cross on the tile under the mouse.
            pen = QPen(QColor(TARGET_COLORS["invalid_mark"]), 2.2)
            pen.setCosmetic(True)
            for a, b in (((4, 4), (CELL - 4, CELL - 4)), ((CELL - 4, 4), (4, CELL - 4))):
                line = self._scene.addLine(ax * CELL + a[0], ay * CELL + a[1], ax * CELL + b[0], ay * CELL + b[1], pen)
                line.setZValue(2.9)
                self._preview_items.append(line)
            return
        # What stays on the map (zone / trap / barrier, LASTS > 0) shows in
        # its own colour, like the FICHAS practice map: it used to be missing
        # here, and a PLACEMENT (no damage on the cast) looked like a hit.
        ability = shot["ability"]
        lasting = effect_cells(shot, self.engine_board())
        if lasting:
            color = EFFECT_COLORS.get(ability["efeito"], "#ffffff")
            stay_pen = QPen(QColor(color), 1.5, Qt.PenStyle.DashLine)
            stay_pen.setCosmetic(True)
            for (x, y) in lasting:
                self._preview_items.append(self._cell_rect(
                    x, y, 2, QBrush(_color(color, 120), Qt.BrushStyle.Dense4Pattern), stay_pen, 2.65))
        hit_fill = _color(TARGET_COLORS["affected"], 120)
        hit_pen = QPen(QColor(TARGET_COLORS["affected_edge"]), 1.5)
        hit_pen.setCosmetic(True)
        for (x, y) in ([] if ability["tipo"] == "COLOCACAO" else shot["area"]):
            self._preview_items.append(self._cell_rect(x, y, 4, hit_fill, hit_pen, 2.7))
        path_fill = _color(TARGET_COLORS["trajectory"], 150)
        lobbed = shot["ability"]["trajetoria"] == "ARCO"
        for (x, y) in ([] if lobbed else sorted(set(shot["path"]) | set(shot.get("swept") or ()))):
            if (x, y) not in shot["area"]:
                self._preview_items.append(self._cell_rect(x, y, CELL * 0.36, path_fill, Qt.PenStyle.NoPen, 2.75))
        start = self.cell_center(int(caster["grid_x"]), int(caster["grid_y"]))
        end = self.cell_center(*shot["impact"]) if shot["impact"] else start
        line_pen = QPen(QColor(TARGET_COLORS["trajectory"]), 2.4)
        line_pen.setCosmetic(True)
        if end != start:
            path = QPainterPath(start)
            if shot["ability"]["trajetoria"] == "ARCO":
                middle = (start + end) / 2
                lift = max(CELL, (end - start).manhattanLength() * 0.35)
                path.quadTo(QPointF(middle.x(), middle.y() - lift), end)
                line_pen.setStyle(Qt.PenStyle.DashLine)
            else:
                path.lineTo(end)
            item = QGraphicsPathItem(path)
            item.setPen(line_pen)
            item.setZValue(2.85)
            self._scene.addItem(item)
            self._preview_items.append(item)
        chain_pen = QPen(QColor(TARGET_COLORS["chain"]), 2.4)
        chain_pen.setCosmetic(True)
        for here, there in shot["chain"]:
            a, b = self.cell_center(*here), self.cell_center(*there)
            zig = QPainterPath(a)
            for step in range(1, 6):
                t = step / 6
                point = a + (b - a) * t
                normal = QPointF(-(b - a).y(), (b - a).x())
                size = (normal.x() ** 2 + normal.y() ** 2) ** 0.5 or 1
                zig.lineTo(point + normal / size * (6 if step % 2 else -6))
            zig.lineTo(b)
            item = QGraphicsPathItem(zig)
            item.setPen(chain_pen)
            item.setZValue(2.85)
            self._scene.addItem(item)
            self._preview_items.append(item)
        marker = self._cell_rect(ax, ay, 1, Qt.BrushStyle.NoBrush,
                                 QPen(QColor(TARGET_COLORS["selected"]), 2.5), 2.95)
        self._preview_items.append(marker)

    def _show_effects(self):
        """Lasting effects: zones, traps and barriers."""
        self._clear_items(self._effect_items)
        for effect in self.effects:
            kind = effect.get("kind")
            color = QColor(EFFECT_COLORS.get(kind, "#ffffff"))
            tip = f"{effect.get('name')} ({kind.lower()}) // {effect.get('owner_name')}"
            tip += f" // {effect.get('rounds_left', 0)} round(s) left"
            # The die and owner names come from players: Qt would read tags
            # in a tooltip as HTML.
            tip = "<p style='white-space:pre'>" + html.escape(tip) + "</p>"
            for x, y in effect.get("cells") or []:
                if kind == "ARMADILHA":
                    c = self.cell_center(x, y)
                    shape = QPolygonF([c + QPointF(0, -11), c + QPointF(11, 9), c + QPointF(-11, 9)])
                    item = QGraphicsPolygonItem(shape)
                    item.setBrush(_color(EFFECT_COLORS[kind], 170))
                    item.setPen(QPen(color, 1.5))
                else:
                    style = Qt.BrushStyle.Dense4Pattern if kind == "ZONA" else Qt.BrushStyle.SolidPattern
                    item = QGraphicsRectItem(x * CELL + 1, y * CELL + 1, CELL - 2, CELL - 2)
                    item.setBrush(QBrush(_color(EFFECT_COLORS.get(kind, "#ffffff"), 150), style))
                    pen = QPen(color, 1.5)
                    pen.setCosmetic(True)
                    item.setPen(pen)
                item.setToolTip(tip)
                item.setZValue(2.4)
                self._scene.addItem(item)
                self._effect_items.append(item)

    def _show_range(self):
        for item in self._range_items:
            self._scene.removeItem(item)
        self._range_items = []
        pin = self.range_pin()
        if pin is None or self.aiming():
            return   # while aiming, the attack's tiles replace the walking range
        origin, reach = self.reach_for(pin)
        fill = QColor(self.accent)
        fill.setAlpha(34)
        edge = QColor(self.accent)
        edge.setAlpha(90)
        pen = QPen(edge, 1)
        pen.setCosmetic(True)
        for (x, y) in reach:
            item = QGraphicsRectItem(x * CELL + 2, y * CELL + 2, CELL - 4, CELL - 4)
            item.setBrush(fill)
            item.setPen(pen if (x, y) != origin else QPen(QColor("#ffffff"), 1.5, Qt.PenStyle.DashLine))
            item.setZValue(2.5)
            self._scene.addItem(item)
            self._range_items.append(item)

    def _paint_tile_item(self, x, y, tile):
        old = self._tile_items.pop((x, y), None)
        if old is not None:
            self._scene.removeItem(old)
        self._drawn_tiles.pop((x, y), None)
        if not tile or tile == "FLOOR":
            return
        self._drawn_tiles[(x, y)] = tile           # 10.24.1: what the map shows (see _rebuild)
        item = QGraphicsRectItem(x * CELL, y * CELL, CELL, CELL)
        color = QColor(tile_color(tile))
        if self.background is not None:
            color.setAlpha(170)  # let the floor plan show through
        item.setBrush(QBrush(color, Qt.BrushStyle.Dense3Pattern if tile == "HAZARD" else Qt.BrushStyle.SolidPattern))
        item.setPen(Qt.PenStyle.NoPen)
        if tile in ("DOOR", "DOOR_OPEN"):
            # A door: solid and framed when closed, just a dashed frame when open.
            pen = QPen(QColor("#d9a35b"), 3, Qt.PenStyle.SolidLine if tile == "DOOR" else Qt.PenStyle.DashLine)
            item.setPen(pen)
            if tile == "DOOR_OPEN":
                color.setAlpha(90)
                item.setBrush(QBrush(color))
            item.setToolTip("Door (closed): blocks like a wall" if tile == "DOOR" else "Door (open)")
        item.setZValue(1)
        item.setData(1, STATIC_TAG)
        self._scene.addItem(item)
        self._tile_items[(x, y)] = item

    @staticmethod
    def cell_center(x, y):
        return QPointF(x * CELL + CELL / 2, y * CELL + CELL / 2)

    def cell_at(self, scene_point):
        x, y = int(scene_point.x() // CELL), int(scene_point.y() // CELL)
        if 0 <= x < self.cols and 0 <= y < self.rows:
            return x, y
        return None

    def token_at(self, scene_point):
        """The pin under the mouse. 10.23: the NEAREST one (a carrier and the
        one it carries share a tile: the first in the list used to win, so a
        click on the carrier grabbed the carried pin and its drag failed); a
        carried pin is drawn small, so it is hit only right on it."""
        # 10.24: a click right on a carried pin (drawn small, on top of its
        # carrier's corner) is that pin; anywhere else, the nearest full pin.
        for pin_id, token in self.tokens.items():
            if token.carry is not None:
                gap = token.pos() - scene_point
                if (gap.x() ** 2 + gap.y() ** 2) ** 0.5 <= TokenItem.RADIUS * CARRY_SCALE + 3:
                    return pin_id
        best, best_distance = None, None
        for pin_id, token in self.tokens.items():
            if token.carry is not None:
                continue
            distance = (token.pos() - scene_point).manhattanLength()
            if distance > TokenItem.RADIUS * 1.6:
                continue
            if best_distance is None or distance < best_distance:
                best, best_distance = pin_id, distance
        return best

    def _place_load(self, pin_id):
        """10.24: what ``pin_id`` carries sits on it again (after a drag, a
        snap to the tile or a refused move: it was left where the mouse let go)."""
        token = self.tokens.get(pin_id)
        load = ((token.pin.get("carrying") or {}).get("pin")) if token is not None else None
        if load in self.tokens and self.tokens[load].carry_offset is not None:
            self.tokens[load].setPos(token.pos() + self.tokens[load].carry_offset)

    def select_pin(self, pin_id):
        self.selected_pin = pin_id
        for key, token in self.tokens.items():
            token.selected = key == pin_id
            token.update()
        self._show_range()

    # ------------------------------------------------------------- events
    def wheelEvent(self, event):
        """GOOGLE (default, like a map site): Ctrl+wheel zooms (at the mouse),
        the wheel scrolls up/down, Shift+wheel scrolls sideways.
        ZOOM (the old way): the wheel zooms at the mouse; Shift+wheel scrolls
        sideways and Ctrl+wheel scrolls up/down."""
        modifiers = event.modifiers()
        delta = event.angleDelta()
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        zoom = (not ctrl and not shift) if BattleBoard.wheel_mode == "ZOOM" else ctrl
        if zoom:
            steps = delta.y() or delta.x()
            if steps:
                factor = 1.15 if steps > 0 else 1 / 1.15
                if 0.2 <= self.transform().m11() * factor <= 4:
                    self.scale(factor, factor)
                    self._user_zoomed = True
            event.accept()
            return
        # Qt already turns Shift+wheel into a sideways (x) delta on some
        # systems; handle both so it always scrolls sideways.
        sideways = shift or (not delta.y() and delta.x())
        bar = self.horizontalScrollBar() if sideways else self.verticalScrollBar()
        pixels = event.pixelDelta()
        pixels = (pixels.y() or pixels.x()) if not pixels.isNull() else 0
        if pixels:  # touchpads send exact pixel deltas
            bar.setValue(bar.value() - pixels)
        else:
            bar.setValue(bar.value() - int((delta.y() or delta.x()) / 120 * 60))
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.aiming():
            pin_id = self.token_at(self.mapToScene(event.position().toPoint()))
            if pin_id is not None:
                self.pinDoubleClicked.emit(pin_id)
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        point = self.mapToScene(event.position().toPoint())
        pin_id = self.token_at(point)
        if event.button() == Qt.MouseButton.RightButton and self.aiming():
            self.cancel_targeting()     # right-click leaves targeting mode
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self.context_cell = self.cell_at(point)        # (a door there: open / close it)
            self.previous_selection = self.selected_pin    # (10.22: "the selected pin carries this one")
            if pin_id is not None:
                self.select_pin(pin_id)
                self.pinSelected.emit(pin_id)
            self.pinContextRequested.emit(pin_id, event.globalPosition().toPoint())
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        if self.admin and self.brush:
            self._painted = []
            self._paint_at(point)
            event.accept()
            return
        if self.aiming():
            # Targeting mode: a click on a valid tile casts the ability.
            # Anywhere else selects / drags pins as usual.
            cell = self.cell_at(point)
            if cell is not None and self.can_fire_at(cell):
                self.aim = cell
                self._show_preview()
                self.attackRequested.emit(cell[0], cell[1])
                event.accept()
                return
        self.select_pin(pin_id)
        self.pinSelected.emit(pin_id)
        if pin_id is not None and self.can_move(self.tokens[pin_id].pin):
            self._drag = pin_id
            self._grab = self.tokens[pin_id].pos() - point     # 10.24: no jump to the mouse
            self.tokens[pin_id].setZValue(9)
        event.accept()

    def mouseMoveEvent(self, event):
        point = self.mapToScene(event.position().toPoint())
        if self._drag is not None:
            self.tokens[self._drag].setPos(point + getattr(self, "_grab", QPointF(0, 0)))
            self._place_load(self._drag)
        elif self.aiming():
            cell = self.cell_at(point)
            if cell is not None:
                self._aim_at(cell)   # live preview follows the mouse
        elif self.admin and self.brush and event.buttons() & Qt.MouseButton.LeftButton:
            self._paint_at(point)
        if self.admin and self.brush and self._drag is None and not self.aiming():
            self.show_brush_ghost(self.cell_at(point))
        elif self._brush_ghost is not None:
            self.show_brush_ghost(None)
        super().mouseMoveEvent(event)

    def brush_cells(self, cell):
        """The cells a click of the current brush changes at ``cell``."""
        if cell is None or not self.brush:
            return []
        if self.brush == PLACE_DOOR:
            size, down = self.door_shape
            cells = [(cell[0], cell[1] + step) if down else (cell[0] + step, cell[1]) for step in range(int(size))]
            return [(x, y) for x, y in cells if 0 <= x < self.cols and 0 <= y < self.rows]
        return [tuple(cell)]

    def show_brush_ghost(self, cell):
        """10.21: the brush's cells outlined under the mouse (GM, painting the battle map)."""
        if self._brush_ghost is not None:
            try:
                self._scene.removeItem(self._brush_ghost)
            except RuntimeError:          # (the scene was rebuilt)
                pass
            self._brush_ghost = None
        cells = self.brush_cells(cell)
        if not cells:
            return
        color = QColor({"FLOOR": "#ff6b6b", "FOG_REVEAL": "#d8e6dc", "FOG_COVER": "#6f7d8c",
                        PLACE_DOOR: TILE_COLORS.get("DOOR", "#8a5a2b")}.get(self.brush) or tile_color(self.brush))
        path = QPainterPath()
        for x, y in cells:
            path.addRect(QRectF(x * CELL + 1, y * CELL + 1, CELL - 2, CELL - 2))
        item = QGraphicsPathItem(path.simplified())
        pen = QPen(color.lighter(130), 1.5, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        fill = QColor(color)
        fill.setAlpha(70)
        item.setPen(pen)
        item.setBrush(fill)
        item.setZValue(8)
        self._scene.addItem(item)
        self._brush_ghost = item

    def mouseReleaseEvent(self, event):
        point = self.mapToScene(event.position().toPoint())
        if self._drag is not None:
            pin_id, self._drag = self._drag, None
            token = self.tokens[pin_id]
            token.setZValue(5)
            cell = self.cell_at(point)
            start = (int(token.pin["grid_x"]), int(token.pin["grid_y"]))
            rejected = ""
            if not self.admin and self.phase == "BATTLE" and cell is not None and cell != start:
                # Same rule the server applies: your turn, within your range.
                # Out of your turn the move goes to the GM as a request.
                if pin_id != self.current_turn:
                    token.setPos(self.cell_center(*start))
                    self._place_load(pin_id)
                    if self.tiles.get(f"{cell[0]},{cell[1]}") not in BLOCKING_TILES and cell not in self.barrier_cells():
                        self.moveRequested.emit(pin_id, cell[0], cell[1])
                    super().mouseReleaseEvent(event)
                    return
                if cell not in self.reach_for(token.pin)[1]:
                    left = self.move_budget(token.pin, True)
                    rejected = f"TOO FAR // {left} of {int(token.pin.get('move_speed') or 0)} blocks left this turn"
            if rejected or cell is None or self.tiles.get(f"{cell[0]},{cell[1]}") in BLOCKING_TILES:
                token.setPos(self.cell_center(*start))
                self._place_load(pin_id)
                if rejected:
                    self.moveRejected.emit(rejected)
            else:
                token.setPos(self.cell_center(*cell))
                self._place_load(pin_id)
                if cell != start:
                    step = self.reach_for(token.pin, with_parity=True)[1].get(cell)
                    token.pin["grid_x"], token.pin["grid_y"] = cell
                    for pin in self.pins:
                        if pin["id"] == pin_id:
                            pin["grid_x"], pin["grid_y"] = cell
                            if step is not None and pin_id == self.current_turn:
                                # Spend the blocks right away; the server confirms.
                                cost, parity = step
                                pin["move_left"] = max(0, self.move_budget(pin, True) - int(cost))
                                pin["move_diag"] = parity
                                token.pin["move_left"] = pin["move_left"]
                                token.pin["move_diag"] = parity
                    self._valid = None   # the attacker moved: aim again from there
                    self._show_range()
                    self._show_attack()
                    self.pinMoved.emit(pin_id, cell[0], cell[1])
        elif self._painted:
            cells, self._painted = self._painted, []
            self.tilesPainted.emit(cells, self.brush)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.aiming():
            self.cancel_targeting()
            event.accept()
            return
        super().keyPressEvent(event)

    def leaveEvent(self, event):
        if self._brush_ghost is not None:
            self.show_brush_ghost(None)
        if self.aiming() and self.aim is not None:
            self.aim = None
            self._show_preview()
            self.aimChanged.emit()
        super().leaveEvent(event)

    def _paint_at(self, point):
        cell = self.cell_at(point)
        if cell is None or list(cell) in self._painted:
            return
        if self.brush == PLACE_DOOR:
            if not self._painted:          # a door is placed from the first cell (its size is the GM's)
                self._painted.append(list(cell))
            return
        if self.brush in BLOCKING_TILES and any((int(pin["grid_x"]), int(pin["grid_y"])) == tuple(cell)
                                                for pin in self.pins):
            return                                # (the server keeps a pin's cell free of walls too)
        self._painted.append(list(cell))
        if self.brush in FOG_BRUSHES:
            key = f"{cell[0]},{cell[1]}"
            if self.brush == "FOG_REVEAL":
                self.fog["revealed"].add(key)
            else:
                self.fog["revealed"].discard(key)
            self._paint_fog()
            return
        tile = "" if self.brush == "FLOOR" else self.brush
        key = f"{cell[0]},{cell[1]}"
        if tile:
            self.tiles[key] = tile
        else:
            self.tiles.pop(key, None)
        self._paint_tile_item(cell[0], cell[1], tile)

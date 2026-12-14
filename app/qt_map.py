"""Image-backed Qt view for shared territory plots."""
from __future__ import annotations

import html
import math
import sys
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen,
    QPixmap, QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication, QGraphicsEllipseItem, QGraphicsItem, QGraphicsPixmapItem, QGraphicsSimpleTextItem,
    QGraphicsPolygonItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView,
    QLabel, QToolTip, QWidget,
)

try:
    from .map_rules import OWNER_COLORS  # (the logic layer's: phones get the same colours)
    from .operations import MAP_HEIGHT, MAP_WIDTH, point_in_polygon
except ImportError:
    from map_rules import OWNER_COLORS
    from operations import MAP_HEIGHT, MAP_WIDTH, point_in_polygon

OWNER_TAGS = {
    "NEUTRAL": "NEUTRAL",
    "LSH": "LSH",
    "ENEMY": "ENEMY",
    "GOVERNMENT": "GOV",
}
MISSION_COLORS = {
    "LOW": "#45db88",
    "MEDIUM": "#e6c45a",
    "HIGH": "#ff9d45",
    "EXTREME": "#ff4d5a",
}
PING_COLORS = {
    "auto": "#ff4d5a",
    "ping": "#4aa8ff",
    "manual": "#4aa8ff",
    "done": "#9fb3a6",
}
PING_LABELS = {
    "auto": "AUTO RECON",
    "ping": "MANUAL PING",
    "manual": "MANUAL INTEL",
    "mission": "MISSION",
    "done": "MISSION DONE",
}
PLATE = QColor(5, 9, 8, 232)
LIGHT_TEXT = QColor("#eef4ef")


def map_image_path():
    """The image LSH shipped before 11.0.0 (migration 46 stores it in the
    databases already in use; the map itself now shows the database's)."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "app" / "img" / "example_map.png"
    return Path(__file__).resolve().parents[1] / "img" / "example_map.png"


NO_MAP_TEXT = "NO MAP IMAGE YET\n\nthe GM sets one: ADMIN MAP → MAP IMAGE..."


def _mix(color, other, amount):
    """Blend ``amount`` of ``other`` into ``color``."""
    first, second = QColor(color), QColor(other)
    return QColor(
        round(first.red() + (second.red() - first.red()) * amount),
        round(first.green() + (second.green() - first.green()) * amount),
        round(first.blue() + (second.blue() - first.blue()) * amount),
    )


def _segment_distance(point, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    t = 0.0 if not length else max(0.0, min(1.0, (
        (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    ) / length))
    px, py = start[0] + t * dx, start[1] + t * dy
    return math.hypot(point[0] - px, point[1] - py)


def polygon_anchor(points):
    """Return a point well inside the polygon for its label and ping.

    Uses the area centroid when it falls inside; for concave shapes (an L or
    a crescent) the centroid can land outside, so fall back to the sampled
    interior point that is farthest from every edge.
    """
    pts = [(float(x), float(y)) for x, y in points]
    if not pts:
        return 0.0, 0.0
    mean = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    if len(pts) < 3:
        return mean
    area = cx = cy = 0.0
    for index, (x0, y0) in enumerate(pts):
        x1, y1 = pts[(index + 1) % len(pts)]
        cross = x0 * y1 - x1 * y0
        area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(area) > 1e-6:
        centroid = (cx / (3 * area), cy / (3 * area))
        if point_in_polygon(centroid, pts):
            return centroid
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    best, best_distance = None, -1.0
    steps = 14
    for i in range(1, steps):
        for j in range(1, steps):
            candidate = (
                min(xs) + (max(xs) - min(xs)) * i / steps,
                min(ys) + (max(ys) - min(ys)) * j / steps,
            )
            if not point_in_polygon(candidate, pts):
                continue
            distance = min(
                _segment_distance(candidate, pts[k], pts[(k + 1) % len(pts)])
                for k in range(len(pts))
            )
            if distance > best_distance:
                best, best_distance = candidate, distance
    return best or mean


def plot_owner(plot, admin):
    return str(
        plot.get("actual_owner") if admin else plot.get("owner", "NEUTRAL")
    ).upper()


def plot_color(plot, admin):
    """Owner colour; LSH plots may use their custom palette colour instead.

    A custom colour only ever applies while LSH holds the plot, so a lost
    or neutral plot always shows its normal faction colour.
    """
    owner = plot_owner(plot, admin)
    custom = QColor(str(plot.get("custom_color") or ""))
    if owner == "LSH" and custom.isValid():
        return custom
    return QColor(OWNER_COLORS.get(owner, OWNER_COLORS["NEUTRAL"]))


def mission_ping_kind(mission):
    """Which marker a plot's mission shows, or None when nothing is known."""
    if not mission:
        return None
    if not (mission.get("revealed") or mission.get("system_recon") or mission.get("manual_ping")):
        return None
    if mission.get("completed"):
        return "done"
    if mission.get("system_recon"):
        return "auto"
    if mission.get("manual_ping") and not mission.get("revealed"):
        return "ping"
    if str(mission.get("intel_level") or "").upper() == "MANUAL":
        return "manual"
    return "mission"


def mission_ping_color(mission):
    kind = mission_ping_kind(mission)
    if kind == "mission":
        return QColor(MISSION_COLORS.get(
            str(mission.get("relocation_risk") or "LOW").upper(), MISSION_COLORS["LOW"]
        ))
    return QColor(PING_COLORS.get(kind, "#45db88"))


def _ui_font(point_size, weight=QFont.Weight.Bold):
    font = QFont(QApplication.font())
    font.setPointSizeF(point_size)
    font.setWeight(weight)
    return font


class PlotShapeItem(QGraphicsPolygonItem):
    """Territory polygon with a dark backing stroke so edges read on any map."""

    def __init__(self, polygon, color):
        super().__init__(polygon)
        self.color = QColor(color)
        self.accent = QColor("#54f5a1")
        self.selected = False
        self.hovered = False

    def paint(self, painter, _option, _widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(self.color)
        fill.setAlpha(150 if self.selected else 135 if self.hovered else 98)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawPolygon(self.polygon())
        painter.setBrush(Qt.BrushStyle.NoBrush)
        backing = QPen(QColor(0, 0, 0, 170), 4.5)
        backing.setCosmetic(True)
        backing.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(backing)
        painter.drawPolygon(self.polygon())
        if self.selected:
            glow = QColor(self.accent)
            glow.setAlpha(90)
            halo = QPen(glow, 9)
            halo.setCosmetic(True)
            halo.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(halo)
            painter.drawPolygon(self.polygon())
        edge = QPen(
            self.accent if self.selected else _mix(self.color, "#ffffff", 0.25),
            3 if self.selected else 2.2 if self.hovered else 1.6,
        )
        edge.setCosmetic(True)
        edge.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(edge)
        painter.drawPolygon(self.polygon())


class PlotLabelItem(QGraphicsItem):
    """Name plate drawn at a constant screen size: dark plate, light text."""

    def __init__(self, name, tag, color, below_anchor=False):
        super().__init__()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.name = str(name)
        self.tag = str(tag)
        self.color = QColor(color)
        self.accent = QColor("#54f5a1")
        self.selected = False
        self.hovered = False
        self.compact = False
        self.below_anchor = below_anchor
        self.name_font = _ui_font(9.5)
        self.tag_font = _ui_font(7, QFont.Weight.DemiBold)
        self._name_height = QFontMetricsF(self.name_font).height()
        self._full_rect = self._plate_rect(with_tag=bool(self.tag))
        self._compact_rect = self._plate_rect(with_tag=False)
        self._rect = self._full_rect

    def _plate_rect(self, with_tag):
        name_metrics = QFontMetricsF(self.name_font)
        tag_metrics = QFontMetricsF(self.tag_font)
        width = max(
            name_metrics.horizontalAdvance(self.name),
            tag_metrics.horizontalAdvance(self.tag) if with_tag else 0,
        ) + 20
        height = name_metrics.height() + (tag_metrics.height() if with_tag else 0) + 8
        top = 15 if self.below_anchor else -height / 2
        return QRectF(-width / 2, top, width, height)

    def set_compact(self, compact):
        """Name only (zoomed out) or name plus owner/mission tag line."""
        compact = bool(compact) and bool(self.tag)
        if compact == self.compact:
            return
        self.prepareGeometryChange()
        self.compact = compact
        self._rect = self._compact_rect if compact else self._full_rect

    def boundingRect(self):
        return self._full_rect.adjusted(-3, -3, 3, 3)

    def paint(self, painter, _option, _widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        border = QColor(self.accent if self.selected else self.color)
        border.setAlpha(255 if self.selected or self.hovered else 190)
        painter.setPen(QPen(border, 2 if self.selected else 1.2))
        painter.setBrush(PLATE)
        painter.drawRoundedRect(self._rect, 4, 4)
        stripe = QRectF(self._rect.left() + 1.5, self._rect.top() + 3, 3, self._rect.height() - 6)
        painter.fillRect(stripe, self.color)
        text_left = self._rect.left() + 10
        text_width = self._rect.width() - 14
        painter.setFont(self.name_font)
        painter.setPen(LIGHT_TEXT)
        painter.drawText(
            QRectF(text_left, self._rect.top() + 4, text_width, self._name_height),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.name,
        )
        if self.tag and not self.compact:
            painter.setFont(self.tag_font)
            painter.setPen(_mix(self.color, "#ffffff", 0.35))
            painter.drawText(
                QRectF(
                    text_left, self._rect.top() + 4 + self._name_height,
                    text_width, self._rect.height() - self._name_height - 6,
                ),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.tag,
            )


class MissionPingItem(QGraphicsItem):
    """Radar-style mission marker with a pulsing ring, constant screen size."""

    RADIUS = 9.0

    def __init__(self, kind, color):
        super().__init__()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.kind = kind
        self.color = QColor(color)
        self.phase = 0.0
        self.animated = kind != "done"

    def boundingRect(self):
        return QRectF(-30, -30, 60, 60)

    def paint(self, painter, _option, _widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.RADIUS
        if self.animated:
            for offset in (0.0, 0.5):
                phase = (self.phase + offset) % 1.0
                ring = QColor(self.color)
                ring.setAlpha(round(200 * (1 - phase) ** 1.6))
                painter.setPen(QPen(ring, 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                radius = r + 18 * phase
                painter.drawEllipse(QPointF(0, 0), radius, radius)
        painter.setPen(QPen(QColor(0, 0, 0, 200), 4))
        painter.setBrush(PLATE)
        painter.drawEllipse(QPointF(0, 0), r, r)
        painter.setPen(QPen(self.color, 2))
        painter.drawEllipse(QPointF(0, 0), r, r)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.color)
        if self.kind == "auto":
            painter.drawEllipse(QPointF(0, 0), 2.6, 2.6)
            painter.setPen(QPen(self.color, 1.6))
            for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                painter.drawLine(QPointF(dx * 4.5, dy * 4.5), QPointF(dx * 7, dy * 7))
        elif self.kind == "ping":
            font = _ui_font(8.5)
            painter.setFont(font)
            painter.setPen(self.color)
            painter.drawText(QRectF(-r, -r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, "?")
        elif self.kind == "done":
            path = QPainterPath(QPointF(-4.2, 0.2))
            path.lineTo(-1.2, 3.4)
            path.lineTo(4.6, -3.4)
            painter.setPen(QPen(self.color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        else:
            diamond = QPolygonF([
                QPointF(0, -5), QPointF(5, 0), QPointF(0, 5), QPointF(-5, 0),
            ])
            painter.drawPolygon(diamond)


class MapLegend(QWidget):
    """Map key overlay: drag it by its header, fold it with the - button.

    ``stateChanged(collapsed, x_fraction, y_fraction)`` fires after a move or
    fold so the owner can remember it. The position is stored as a fraction
    of the free space in the map so it stays put when the window resizes.
    """

    stateChanged = Signal(bool, float, float)
    HEADER = 22

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.title_font = _ui_font(7.5)
        self.row_font = _ui_font(7.5, QFont.Weight.DemiBold)
        self.rows = [("fill", QColor(OWNER_COLORS[o]), OWNER_TAGS[o] if o != "GOVERNMENT" else "GOVERNMENT") for o in OWNER_COLORS]
        self.rows += [
            ("ping", "auto", "AUTO RECON"),
            ("ping", "ping", "MANUAL PING"),
            ("ping", "manual", "MANUAL INTEL"),
            ("ping", "mission", "MISSION (RISK)"),
            ("ping", "done", "COMPLETED"),
        ]
        metrics = QFontMetricsF(self.row_font)
        self._full_width = round(max(metrics.horizontalAdvance(row[2]) for row in self.rows) + 46)
        self._full_height = self.HEADER + 8 + 17 * len(self.rows)
        self._collapsed_width = round(QFontMetricsF(self.title_font).horizontalAdvance("MAP KEY") + 44)
        self.collapsed = False
        self.fraction = (0.0, 0.0)
        self._drag_offset = None
        self._drag_moved = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Drag to move the map key; click - to fold it")
        self._apply_size()

    # ------------------------------------------------------------- state
    def _apply_size(self):
        if self.collapsed:
            self.setFixedSize(self._collapsed_width, self.HEADER)
        else:
            self.setFixedSize(self._full_width, self._full_height)

    def _toggle_rect(self):
        return QRectF(self.width() - 22, 3, 17, 16)

    def set_collapsed(self, collapsed, notify=True):
        collapsed = bool(collapsed)
        if collapsed == self.collapsed:
            return
        self.collapsed = collapsed
        self._apply_size()
        self.place()
        self.update()
        if notify:
            self.stateChanged.emit(self.collapsed, *self.fraction)

    def _area(self):
        parent = self.parentWidget()
        if parent is None:
            return QRect(0, 0, self.width(), self.height())
        viewport = getattr(parent, "viewport", None)
        return viewport().geometry() if callable(viewport) else parent.rect()

    def place(self):
        """Position from the remembered fraction, clamped inside the map."""
        area = self._area().adjusted(6, 6, -6, -6)
        free_x = max(0, area.width() - self.width())
        free_y = max(0, area.height() - self.height())
        self.move(
            area.left() + round(free_x * min(1.0, max(0.0, self.fraction[0]))),
            area.top() + round(free_y * min(1.0, max(0.0, self.fraction[1]))),
        )

    def set_fraction(self, x_fraction, y_fraction):
        self.fraction = (
            min(1.0, max(0.0, float(x_fraction))), min(1.0, max(0.0, float(y_fraction)))
        )
        self.place()

    def _fraction_from_position(self):
        area = self._area().adjusted(6, 6, -6, -6)
        free_x = max(1, area.width() - self.width())
        free_y = max(1, area.height() - self.height())
        return (
            min(1.0, max(0.0, (self.x() - area.left()) / free_x)),
            min(1.0, max(0.0, (self.y() - area.top()) / free_y)),
        )

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        if self._toggle_rect().contains(event.position()):
            self.set_collapsed(not self.collapsed)
            event.accept()
            return
        self._drag_offset = event.position().toPoint()
        self._drag_moved = False
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_offset is None:
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if self._toggle_rect().contains(event.position())
                else Qt.CursorShape.OpenHandCursor
            )
            return
        area = self._area().adjusted(6, 6, -6, -6)
        target = self.mapToParent(event.position().toPoint()) - self._drag_offset
        target.setX(min(max(area.left(), target.x()), max(area.left(), area.right() - self.width())))
        target.setY(min(max(area.top(), target.y()), max(area.top(), area.bottom() - self.height())))
        if target != self.pos():
            self._drag_moved = True
            self.move(target)
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._drag_offset is not None:
            self._drag_offset = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if self._drag_moved:
                self.fraction = self._fraction_from_position()
                self.stateChanged.emit(self.collapsed, *self.fraction)
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.position().y() <= self.HEADER:
            self.set_collapsed(not self.collapsed)
        event.accept()

    def wheelEvent(self, event):
        event.accept()

    # ------------------------------------------------------------ paint
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(255, 255, 255, 40), 1))
        painter.setBrush(QColor(5, 9, 8, 220))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
        # Header with a grip and the fold button.
        painter.setPen(QColor(255, 255, 255, 60))
        for dot in range(3):
            painter.drawPoint(QPointF(7, 7 + dot * 4))
            painter.drawPoint(QPointF(10, 7 + dot * 4))
        painter.setFont(self.title_font)
        painter.setPen(QColor("#9fb3a6"))
        painter.drawText(
            QRectF(15, 0, self.width() - 40, self.HEADER),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "MAP KEY",
        )
        toggle = self._toggle_rect()
        painter.setPen(QPen(QColor(255, 255, 255, 70), 1))
        painter.setBrush(QColor(255, 255, 255, 18))
        painter.drawRoundedRect(toggle, 3, 3)
        painter.setPen(QPen(QColor("#eef4ef"), 1.6))
        middle = toggle.center()
        painter.drawLine(QPointF(middle.x() - 4, middle.y()), QPointF(middle.x() + 4, middle.y()))
        if self.collapsed:
            painter.drawLine(QPointF(middle.x(), middle.y() - 4), QPointF(middle.x(), middle.y() + 4))
            painter.end()
            return
        painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
        painter.drawLine(QPointF(6, self.HEADER), QPointF(self.width() - 6, self.HEADER))
        painter.setFont(self.row_font)
        y = self.HEADER + 4
        for kind, value, text in self.rows:
            center = QPointF(18, y + 7)
            if kind == "fill":
                fill = QColor(value)
                fill.setAlpha(170)
                painter.setPen(QPen(_mix(value, "#ffffff", 0.25), 1.4))
                painter.setBrush(fill)
                painter.drawRoundedRect(QRectF(center.x() - 7, center.y() - 5, 14, 10), 2, 2)
            else:
                ping = MissionPingItem(value, mission_ping_color(
                    {"revealed": True, "relocation_risk": "HIGH"}
                ) if value == "mission" else PING_COLORS[value])
                ping.animated = False
                painter.save()
                painter.translate(center)
                painter.scale(0.72, 0.72)
                ping.paint(painter, None)
                painter.restore()
            painter.setPen(LIGHT_TEXT)
            painter.drawText(
                QRectF(32, y, self.width() - 36, 15),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text,
            )
            y += 17
        painter.end()


class TerritoryMapCanvas(QGraphicsView):
    """Pan/zoom map with selectable territory and administrator polygon editing."""

    plotSelected = Signal(object)
    mapClicked = Signal(float, float)
    plotContextRequested = Signal(object, QPoint)
    saveDrawingRequested = Signal()
    drawingStateChanged = Signal(bool)

    def __init__(self, *, admin=False, parent=None):
        super().__init__(parent)
        self.admin = bool(admin)
        self.plots = []
        self.selected_plot_id = None
        self.hovered_plot_id = None
        self.drawing = False
        self.editing_boundary = False
        self.draw_points = []
        self.dragging_vertex = None
        self.accent = QColor("#54f5a1")
        self._did_initial_fit = False
        self._plots_signature = None
        self._plot_graphics = {}
        self._pings = []
        self._scene = QGraphicsScene(self)
        self._scene.setSceneRect(0, 0, MAP_WIDTH, MAP_HEIGHT)
        self.setScene(self._scene)
        # 11.0.0 Phase 2: the image comes from the database (set_map_image);
        # until there is one, a plain board with a hint.
        self.has_map_image = False
        self._image_item = QGraphicsPixmapItem()
        self._scene.addItem(self._image_item)
        self._no_map = QGraphicsSimpleTextItem(NO_MAP_TEXT)
        self._no_map.setBrush(QColor("#6f8a7c"))
        no_map_font = QFont()
        no_map_font.setPointSize(22)
        no_map_font.setBold(True)
        self._no_map.setFont(no_map_font)
        box = self._no_map.boundingRect()
        self._no_map.setPos((MAP_WIDTH - box.width()) / 2, (MAP_HEIGHT - box.height()) / 2)
        self._no_map.setZValue(0.1)
        self._scene.addItem(self._no_map)
        # Dim the bright base art so territory fills, names and pings read.
        self._dimmer = QGraphicsRectItem(0, 0, MAP_WIDTH, MAP_HEIGHT)
        self._dimmer.setPen(Qt.PenStyle.NoPen)
        self._dimmer.setZValue(0.5)
        self._scene.addItem(self._dimmer)
        self.set_map_dim(38)
        self.setRenderHints(
            self.renderHints()
            | QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setBackgroundBrush(QColor("#0d1511"))
        self.setMinimumSize(320, 220)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport().setMouseTracking(True)
        self.legend = MapLegend(self)
        self.draw_hint = QLabel(self)
        self.draw_hint.setObjectName("mapDrawHint")
        self.draw_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.draw_hint.setStyleSheet(
            "QLabel#mapDrawHint { background: rgba(5, 9, 8, 225); color: #eef4ef;"
            " border: 1px solid #54ddf5; border-radius: 4px; padding: 5px 10px;"
            " font-weight: 600; }"
        )
        self.draw_hint.hide()
        self._pulse = QTimer(self)
        self._pulse.setInterval(50)
        self._pulse.timeout.connect(self._advance_pulse)

    # ----------------------------------------------------------- appearance
    def set_map_image(self, data):
        """Show ``data`` (PNG/JPEG bytes) as the map, fitted into the map
        area without stretching; None or unreadable bytes: the placeholder."""
        pixmap = QPixmap()
        if data:
            pixmap.loadFromData(bytes(data))
        if pixmap.isNull():
            self._image_item.setPixmap(QPixmap())
            self.has_map_image = False
        else:
            if (pixmap.width(), pixmap.height()) != (MAP_WIDTH, MAP_HEIGHT):
                pixmap = pixmap.scaled(MAP_WIDTH, MAP_HEIGHT, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
            self._image_item.setPixmap(pixmap)
            self._image_item.setPos((MAP_WIDTH - pixmap.width()) / 2, (MAP_HEIGHT - pixmap.height()) / 2)
            self.has_map_image = True
        self._no_map.setVisible(not self.has_map_image)

    def map_image_pixmap(self):
        return self._image_item.pixmap()

    def set_map_dim(self, percent):
        self.map_dim = max(0, min(80, int(percent)))
        self._dimmer.setBrush(QColor(4, 8, 6, round(255 * self.map_dim / 100)))

    def set_accent(self, color):
        color = QColor(color)
        if not color.isValid():
            return
        self.accent = color
        for graphics in self._plot_graphics.values():
            graphics["shape"].accent = color
            if graphics["label"]:
                graphics["label"].accent = color
            graphics["shape"].update()
            if graphics["label"]:
                graphics["label"].update()

    def set_legend_visible(self, visible):
        self.legend.setVisible(bool(visible))

    def _place_overlays(self):
        area = self.viewport().geometry()
        self.legend.place()
        self.draw_hint.adjustSize()
        self.draw_hint.move(
            area.left() + max(10, (area.width() - self.draw_hint.width()) // 2),
            area.bottom() - self.draw_hint.height() - 10,
        )

    def _update_draw_hint(self):
        if not self.drawing:
            self.draw_hint.hide()
            return
        if self.editing_boundary:
            text = ("EDIT BOUNDARY  //  drag points  ·  right-click an edge to add a point"
                    "  ·  double-click a point to remove  ·  ENTER save  ·  ESC cancel")
        else:
            text = (f"DRAW PLOT  //  {len(self.draw_points)} points  ·  click to add  ·"
                    "  BACKSPACE undo  ·  ENTER save  ·  ESC cancel")
        self.draw_hint.setText(text)
        self.draw_hint.show()
        self.draw_hint.raise_()
        self._place_overlays()

    # ------------------------------------------------------------ lifecycle
    def showEvent(self, event):
        super().showEvent(event)
        if not self._did_initial_fit:
            self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
            self._did_initial_fit = True
        self._update_label_detail()
        self._place_overlays()
        self._sync_pulse()

    def hideEvent(self, event):
        self._pulse.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._did_initial_fit:
            self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
            self._update_label_detail()
        self._place_overlays()

    def _sync_pulse(self):
        if self.isVisible() and any(ping.animated for ping in self._pings):
            if not self._pulse.isActive():
                self._pulse.start()
        else:
            self._pulse.stop()

    def _advance_pulse(self):
        for ping in self._pings:
            if ping.animated:
                ping.phase = (ping.phase + 0.022) % 1.0
                ping.update()

    def render_snapshot(self, scale=2.0):
        """The whole map (base art, plots, names, pings) as a QImage."""
        from PySide6.QtGui import QImage
        rect = self._scene.sceneRect()
        image = QImage(
            round(rect.width() * scale), round(rect.height() * scale),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(QColor("#070b09"))
        painter = QPainter(image)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        self._scene.render(painter, QRectF(image.rect()), rect)
        painter.end()
        return image

    # ----------------------------------------------------------------- data
    @staticmethod
    def _signature(plots, admin):
        return repr([
            (
                plot.get("id"), plot.get("name"), plot.get("owner"),
                plot.get("actual_owner") if admin else None,
                plot.get("custom_color"), plot.get("polygon"),
                mission_ping_kind(plot.get("mission")),
                (plot.get("mission") or {}).get("title"),
                (plot.get("mission") or {}).get("relocation_risk"),
            )
            for plot in plots
        ])

    def set_plots(self, plots):
        plots = [dict(plot) for plot in plots]
        signature = self._signature(plots, self.admin)
        self.plots = plots
        self.selected_plot_id = (
            self.selected_plot_id
            if any(int(plot["id"]) == self.selected_plot_id for plot in self.plots)
            else None
        )
        if signature == self._plots_signature and self._plot_graphics:
            # Same picture as before (typical auto-refresh): only restyle.
            self._apply_plot_styles()
            return
        self._plots_signature = signature
        self._render_plots()

    def set_selected_plot(self, plot_id):
        self.selected_plot_id = int(plot_id) if plot_id is not None else None
        self._apply_plot_styles()

    def plot_at(self, point):
        return next(
            (
                plot for plot in reversed(self.plots)
                if point_in_polygon((point.x(), point.y()), plot["polygon"])
            ),
            None,
        )

    def focus_plot(self, plot_id):
        """Scroll the view so the plot is visible (keeps the current zoom)."""
        graphics = self._plot_graphics.get(int(plot_id)) if plot_id is not None else None
        if graphics:
            self.ensureVisible(graphics["shape"].boundingRect(), 40, 40)

    # -------------------------------------------------------------- drawing
    def start_drawing(self):
        if not self.admin:
            raise PermissionError("Administrator privileges are required.")
        self.drawing = True
        self.editing_boundary = False
        self.draw_points = []
        self.dragging_vertex = None
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setFocus()
        self._render_draft()
        self.drawingStateChanged.emit(True)

    def edit_boundary(self, plot):
        if not self.admin:
            raise PermissionError("Administrator privileges are required.")
        self.drawing = True
        self.editing_boundary = True
        self.draw_points = [tuple(point) for point in plot["polygon"]]
        self.selected_plot_id = int(plot["id"])
        self.dragging_vertex = None
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setFocus()
        self._apply_plot_styles()
        self._render_draft()
        self.drawingStateChanged.emit(True)

    def cancel_drawing(self):
        was_drawing = self.drawing
        self.drawing = False
        self.editing_boundary = False
        self.draw_points = []
        self.dragging_vertex = None
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self._render_draft()
        if was_drawing:
            self.drawingStateChanged.emit(False)

    def center_map(self):
        self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        self._update_label_detail()

    def zoom(self, direction):
        factor = 1.2 if direction > 0 else 1 / 1.2
        current = self.transform().m11()
        if 0.15 <= current * factor <= 5:
            self.scale(factor, factor)
        self._update_label_detail()

    # Below this zoom the tag line is hidden unless the plot is hovered or
    # selected, so a full map of plots stays readable instead of a pile-up.
    DETAIL_ZOOM = 1.05

    def _update_label_detail(self):
        zoomed_out = self.transform().m11() < self.DETAIL_ZOOM
        for plot_id, graphics in self._plot_graphics.items():
            label = graphics["label"]
            if label:
                focused = plot_id in (self.selected_plot_id, self.hovered_plot_id)
                label.set_compact(zoomed_out and not focused)

    # --------------------------------------------------------------- events
    def wheelEvent(self, event):
        self.zoom(1 if event.angleDelta().y() > 0 else -1)
        event.accept()

    def keyPressEvent(self, event):
        key = event.key()
        if self.drawing and key == Qt.Key.Key_Escape:
            self.cancel_drawing()
        elif self.drawing and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.saveDrawingRequested.emit()
        elif self.drawing and not self.editing_boundary and key == Qt.Key.Key_Backspace:
            if self.draw_points:
                self.draw_points.pop()
                self._render_draft()
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom(1)
        elif key == Qt.Key.Key_Minus:
            self.zoom(-1)
        elif key == Qt.Key.Key_F:
            self.center_map()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            point = self.mapToScene(event.position().toPoint())
            if self.admin and self.drawing:
                self._insert_vertex(point)
            elif not self.drawing:
                plot = self.plot_at(point)
                plot_id = int(plot["id"]) if plot else None
                if plot_id is not None and plot_id != self.selected_plot_id:
                    self.set_selected_plot(plot_id)
                    self.plotSelected.emit(plot_id)
                self.plotContextRequested.emit(
                    plot_id, event.globalPosition().toPoint()
                )
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            point = self.mapToScene(event.position().toPoint())
            if self.drawing and self.editing_boundary:
                vertex = self._nearest_vertex(point)
                if vertex is not None:
                    self.dragging_vertex = vertex
                event.accept()
                return
            if self.drawing:
                if 0 <= point.x() <= MAP_WIDTH and 0 <= point.y() <= MAP_HEIGHT:
                    self.draw_points.append((point.x(), point.y()))
                    self._render_draft()
                event.accept()
                return
            self._select_at(point)
            self._press_position = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.dragging_vertex is not None:
            point = self.mapToScene(event.position().toPoint())
            self.draw_points[self.dragging_vertex] = (
                min(MAP_WIDTH, max(0.0, point.x())),
                min(MAP_HEIGHT, max(0.0, point.y())),
            )
            self._render_draft()
            event.accept()
            return
        if not event.buttons() and not self.drawing:
            self._update_hover(event)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._set_hovered(None)
        QToolTip.hideText()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        self.dragging_vertex = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.admin and self.drawing and self.editing_boundary and len(self.draw_points) > 3:
            point = self.mapToScene(event.position().toPoint())
            vertex = self._nearest_vertex(point)
            if vertex is not None:
                self.draw_points.pop(vertex)
                self._render_draft()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    # ---------------------------------------------------------------- hover
    def _update_hover(self, event):
        point = self.mapToScene(event.position().toPoint())
        plot = self.plot_at(point)
        plot_id = int(plot["id"]) if plot else None
        if plot_id != self.hovered_plot_id:
            self._set_hovered(plot_id)
            if plot:
                QToolTip.showText(
                    event.globalPosition().toPoint(), self.plot_tooltip(plot), self.viewport()
                )
            else:
                QToolTip.hideText()

    def _set_hovered(self, plot_id):
        if plot_id == self.hovered_plot_id:
            return
        previous, self.hovered_plot_id = self.hovered_plot_id, plot_id
        for changed in (previous, plot_id):
            self._style_plot(changed)

    def plot_tooltip(self, plot):
        owner = plot_owner(plot, self.admin)
        color = plot_color(plot, self.admin).name()
        lines = [
            f"<b>{html.escape(str(plot.get('name', 'Plot')))}</b> &nbsp;#{int(plot['id'])}",
            f"<span style='color:{color}'>■</span> {OWNER_TAGS.get(owner, owner)}",
        ]
        if self.admin and str(plot.get("owner", "")).upper() != owner:
            lines.append(f"Players see: {html.escape(str(plot.get('owner', 'NEUTRAL')))}")
        mission = plot.get("mission")
        kind = mission_ping_kind(mission)
        if kind:
            title = mission.get("title") or "Intel pending"
            line = f"{PING_LABELS[kind]}: {html.escape(str(title))}"
            if mission.get("revealed") and mission.get("relocation_risk"):
                line += f" // RISK {html.escape(str(mission['relocation_risk']))}"
            lines.append(line)
        if self.admin:
            lines.append("<i>Right-click for actions</i>")
        return "<br>".join(lines)

    # ------------------------------------------------------------ selection
    def _select_at(self, point):
        selected = self.plot_at(point)
        plot_id = int(selected["id"]) if selected else None
        self.set_selected_plot(plot_id)
        self.plotSelected.emit(plot_id)
        self.mapClicked.emit(point.x(), point.y())

    def _nearest_vertex(self, point):
        if not self.draw_points:
            return None
        threshold = max(6.0, 12.0 / max(self.transform().m11(), 0.01))
        closest = min(
            range(len(self.draw_points)),
            key=lambda index: (self.draw_points[index][0] - point.x()) ** 2
            + (self.draw_points[index][1] - point.y()) ** 2,
        )
        x, y = self.draw_points[closest]
        return closest if (x - point.x()) ** 2 + (y - point.y()) ** 2 <= threshold**2 else None

    def _insert_vertex(self, point):
        if len(self.draw_points) < 2:
            return
        best = None
        for index, start in enumerate(self.draw_points):
            end = self.draw_points[(index + 1) % len(self.draw_points)]
            dx, dy = end[0] - start[0], end[1] - start[1]
            length_squared = dx * dx + dy * dy
            fraction = 0 if not length_squared else max(
                0,
                min(1, ((point.x() - start[0]) * dx + (point.y() - start[1]) * dy) / length_squared),
            )
            projected = (start[0] + fraction * dx, start[1] + fraction * dy)
            distance = (projected[0] - point.x()) ** 2 + (projected[1] - point.y()) ** 2
            if best is None or distance < best[0]:
                best = (distance, index, projected)
        threshold = max(6.0, 12.0 / max(self.transform().m11(), 0.01))
        if best and best[0] <= threshold**2:
            self.draw_points.insert(best[1] + 1, best[2])
            self._render_draft()

    # ------------------------------------------------------------ rendering
    def _label_tag(self, plot):
        owner = plot_owner(plot, self.admin)
        parts = [OWNER_TAGS.get(owner, owner)]
        if self.admin and str(plot.get("owner", "")).upper() != owner:
            parts.append(f"SEEN AS {OWNER_TAGS.get(str(plot.get('owner', '')).upper(), plot.get('owner'))}")
        kind = mission_ping_kind(plot.get("mission"))
        if kind:
            text = PING_LABELS[kind]
            mission = plot["mission"]
            if kind in ("mission", "manual") and mission.get("relocation_risk"):
                text += f" {str(mission['relocation_risk']).upper()}"
            parts.append(text)
        return "  ·  ".join(parts)

    def _render_plots(self):
        for item in self._scene.items():
            if item.data(0) == "plot":
                self._scene.removeItem(item)
        self._plot_graphics = {}
        self._pings = []
        for plot in self.plots:
            plot_id = int(plot["id"])
            polygon = QPolygonF([QPointF(float(x), float(y)) for x, y in plot["polygon"]])
            color = plot_color(plot, self.admin)
            shape = PlotShapeItem(polygon, color)
            shape.accent = self.accent
            shape.setData(0, "plot")
            shape.setData(1, plot_id)
            shape.setZValue(1)
            self._scene.addItem(shape)

            anchor = QPointF(*polygon_anchor(plot["polygon"]))
            mission = plot.get("mission")
            kind = mission_ping_kind(mission)
            ping = None
            if kind:
                ping = MissionPingItem(kind, mission_ping_color(mission))
                ping.phase = (plot_id * 0.37) % 1.0
                ping.setPos(anchor)
                ping.setZValue(4)
                ping.setData(0, "plot")
                self._scene.addItem(ping)
                self._pings.append(ping)
            label = None
            if self.admin or str(plot.get("owner", "")).upper() == "LSH":
                label = PlotLabelItem(
                    plot.get("name", ""), self._label_tag(plot), color,
                    below_anchor=ping is not None,
                )
                label.accent = self.accent
                label.setPos(anchor)
                label.setZValue(3)
                label.setData(0, "plot")
                self._scene.addItem(label)
            self._plot_graphics[plot_id] = {"shape": shape, "label": label, "ping": ping}
        self._apply_plot_styles()
        self._render_draft()
        self._sync_pulse()

    def _style_plot(self, plot_id):
        graphics = self._plot_graphics.get(plot_id) if plot_id is not None else None
        if not graphics:
            return
        selected = plot_id == self.selected_plot_id
        hovered = plot_id == self.hovered_plot_id
        shape, label = graphics["shape"], graphics["label"]
        shape.selected, shape.hovered = selected, hovered
        shape.setZValue(2 if selected else 1.5 if hovered else 1)
        shape.update()
        if label:
            label.selected, label.hovered = selected, hovered
            label.setZValue(3.5 if selected or hovered else 3)
            label.set_compact(
                self.transform().m11() < self.DETAIL_ZOOM and not (selected or hovered)
            )
            label.update()

    def _apply_plot_styles(self):
        for plot_id in self._plot_graphics:
            self._style_plot(plot_id)

    def _render_draft(self):
        for item in self._scene.items():
            if item.data(0) == "draft":
                self._scene.removeItem(item)
        self._update_draw_hint()
        if not self.draw_points:
            return
        polygon = QPolygonF([QPointF(x, y) for x, y in self.draw_points])
        draft = QGraphicsPolygonItem(polygon)
        draft.setData(0, "draft")
        draft.setBrush(QBrush(QColor(84, 221, 245, 60)) if len(self.draw_points) >= 3 else Qt.BrushStyle.NoBrush)
        pen = QPen(QColor("#54ddf5"), 2, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        draft.setPen(pen)
        draft.setZValue(10)
        self._scene.addItem(draft)
        scale = max(self.transform().m11(), 0.05)
        radius = 5 / scale
        for x, y in self.draw_points:
            vertex = QGraphicsEllipseItem(x - radius, y - radius, radius * 2, radius * 2)
            vertex.setData(0, "draft")
            vertex.setBrush(QBrush(QColor("#54ddf5")))
            outline = QPen(QColor("#070b09"), 1)
            outline.setCosmetic(True)
            vertex.setPen(outline)
            vertex.setZValue(11)
            self._scene.addItem(vertex)

"""RESEARCH page as a game-style skill tree.

One tree at a time, drawn left to right like a circuit board: the root,
its two branches, four specialisations and eight capstones, joined by
traces. Every node shows its state at a glance:

* RESEARCHED  - lit in the tree's colour, with a check mark;
* READY       - pulses, and "data" flows along the trace into it;
* NEEDS DATA  - the price shows in red;
* NEEDS ATTR  - a capstone costs 1 attribute point the main ficha lacks;
* IN THE LAB / LAB BUSY - only research started before 10.13 (now instant);
* LOCKED      - its parent isn't researched yet (padlock).

A node that finishes bursts once and the ones it unlocks sparkle. The
widgets here only draw: the page in qt_app talks to ResearchService.
"""
from __future__ import annotations

import html
import math
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

TIER_LABELS = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI"}
TREE_COLORS = {"bio": "#54f5a1", "pod": "#c58cff", "bsh": "#ff8a5c", "neu": "#5fd4ff", "cel": "#ff6fae"}
FALLBACK_TREE_COLOR = "#9fb3a8"
ACTIVE_COLOR = "#ffd54a"
WARN_COLOR = "#ff5c6a"
DEFAULT_THEME = {"bg": "#070b09", "panel": "#0d1511", "accent": "#54f5a1", "text": "#d9e7de",
                 "muted": "#91a99b", "line": "#20372a", "button": "#111e17"}
# Cosmetic only: a title for how much of the lab an agent has unlocked.
RANKS = ((0.0, "TRAINEE"), (0.01, "LAB ASSISTANT"), (0.10, "RESEARCHER"), (0.25, "SENIOR RESEARCHER"),
         (0.50, "LEAD SCIENTIST"), (0.75, "RESEARCH DIRECTOR"), (1.0, "MASTERMIND"))
BURST_SECONDS = 1.3
FRAME_MS = 40   # 25 frames a second, only while something moves
ATTRIBUTE_SHORT = {"vigor": "VIG", "tecnica": "TÉC", "mente": "MEN", "nucleo": "NÚC"}


# ------------------------------------------------------------------ state
def node_kind(node):
    """DONE, ACTIVE, READY (can start now), NEEDS_DATA, NEEDS_ATTR (the
    main ficha lacks the attribute point), BUSY (another project runs) or
    LOCKED (the parent isn't researched)."""
    status = str(node.get("status") or "").upper()
    if status in ("DONE", "ACTIVE", "LOCKED"):
        return status
    reason = str(node.get("reason") or "")
    if not reason:
        return "READY"
    if "DATA" in reason:
        return "NEEDS_DATA"
    if node.get("attr_cost") and reason.startswith("NEEDS 1 "):
        return "NEEDS_ATTR"
    if reason.startswith("LAB BUSY"):
        return "BUSY"
    return "LOCKED"


def research_rank(done, total):
    """(title, next title or None, researches still needed for it)."""
    total = max(1, int(total or 0))
    done = max(0, min(int(done or 0), total))
    current = 0
    for index, (threshold, _name) in enumerate(RANKS):
        if done >= math.ceil(threshold * total - 1e-9):
            current = index
    title = RANKS[current][1]
    if current + 1 < len(RANKS):
        threshold, name = RANKS[current + 1]
        return title, name, max(1, math.ceil(threshold * total - 1e-9) - done)
    return title, None, 0


def tree_color(tree):
    return TREE_COLORS.get(str(tree), FALLBACK_TREE_COLOR)


def tree_progress(nodes, tree):
    """(researched, total, ready to start) for one tree."""
    own = [node for node in nodes if node.get("tree") == tree]
    done = sum(1 for node in own if node_kind(node) == "DONE")
    ready = sum(1 for node in own if node_kind(node) == "READY")
    return done, len(own), ready


def tree_order(nodes):
    """Tree keys in display order (first appearance)."""
    seen = []
    for node in nodes:
        if node.get("tree") not in seen:
            seen.append(node.get("tree"))
    return seen


def tree_title(nodes, tree):
    root = next((node for node in nodes if node.get("tree") == tree and not node.get("parent_key")), None)
    return str(root["name"]) if root else str(tree).upper()


# ---------------------------------------------------------------- drawing
def _color(value, alpha=None):
    color = QColor(value)
    if alpha is not None:
        color.setAlphaF(max(0.0, min(1.0, float(alpha))))
    return color


def _faded(value, factor):
    """``value`` with its own opacity times ``factor`` (a faint watermark stays faint)."""
    color = QColor(value)
    color.setAlphaF(max(0.0, min(1.0, color.alphaF() * float(factor))))
    return color


def _mix(first, second, amount):
    a, b = QColor(first), QColor(second)
    t = max(0.0, min(1.0, float(amount)))
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


def _font(pixels, bold=False, spacing=0.0):
    font = QFont("Segoe UI")
    font.setPixelSize(max(7, int(round(pixels))))
    font.setBold(bold)
    if spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return font


def wrap_lines(metrics, text, width, max_lines):
    """Word-wrap ``text`` into at most ``max_lines`` lines of ``width``."""
    lines, current = [], ""
    for word in str(text or "").split():
        candidate = f"{current} {word}".strip()
        if not current or metrics.horizontalAdvance(candidate) <= width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + [" ".join(lines[max_lines - 1:])]
    return [metrics.elidedText(line, Qt.TextElideMode.ElideRight, width) for line in lines]


def hexagon(center, radius):
    """Flat top and bottom, pointed left and right (the traces meet the points)."""
    points = [QPointF(center.x() + radius * math.cos(math.radians(60 * i)),
                      center.y() + radius * math.sin(math.radians(60 * i))) for i in range(6)]
    path = QPainterPath()
    path.addPolygon(QPolygonF(points))
    path.closeSubpath()
    return path


def _round_pen(color, width):
    return QPen(QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def draw_emblem(painter, tree, rect, color, width=2.0):
    """A small line icon per tree (drawn, so it looks the same on every PC)."""
    painter.save()
    painter.setPen(_round_pen(color, width))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()

    def at(px, py):
        return QPointF(x + w * px, y + h * py)

    if tree == "bio":                                   # DNA helix
        for phase in (0.0, math.pi):
            path = QPainterPath()
            for step in range(33):
                t = step / 32
                point = at(0.5 + 0.30 * math.sin(t * 2.5 * math.pi + phase), 0.08 + 0.84 * t)
                path.moveTo(point) if step == 0 else path.lineTo(point)
            painter.drawPath(path)
        thin = _round_pen(color, max(1.0, width * 0.6))
        painter.setPen(thin)
        for t in (0.2, 0.4, 0.6, 0.8):
            offset = 0.30 * math.sin(t * 2.5 * math.pi)
            if abs(offset) > 0.08:
                painter.drawLine(at(0.5 - offset, 0.08 + 0.84 * t), at(0.5 + offset, 0.08 + 0.84 * t))
    elif tree == "pod":                                 # lightning
        bolt = QPolygonF([at(0.60, 0.04), at(0.22, 0.56), at(0.47, 0.56), at(0.36, 0.96),
                          at(0.80, 0.42), at(0.54, 0.42), at(0.68, 0.04)])
        painter.setBrush(_faded(color, 0.25))
        painter.drawPolygon(bolt)
    elif tree == "bsh":                                 # heartbeat in a ring
        painter.drawEllipse(at(0.5, 0.5), w * 0.44, h * 0.44)
        path = QPainterPath(at(0.12, 0.55))
        for px, py in ((0.32, 0.55), (0.40, 0.34), (0.50, 0.76), (0.58, 0.22), (0.66, 0.55), (0.88, 0.55)):
            path.lineTo(at(px, py))
        painter.drawPath(path)
    elif tree == "neu":                                 # a little neural net
        hub = at(0.5, 0.5)
        ends = [at(0.18, 0.22), at(0.84, 0.28), at(0.24, 0.82), at(0.80, 0.80)]
        for end in ends:
            painter.drawLine(hub, end)
        painter.drawLine(ends[0], ends[1])
        painter.setBrush(QColor(color))
        for point, size in [(hub, 0.13)] + [(end, 0.08) for end in ends]:
            painter.drawEllipse(point, w * size, h * size)
    elif tree == "cel":                                 # a cell
        painter.drawEllipse(at(0.5, 0.5), w * 0.44, h * 0.40)
        painter.setBrush(_faded(color, 0.35))
        painter.drawEllipse(at(0.56, 0.46), w * 0.15, h * 0.14)
        painter.setBrush(QColor(color))
        painter.setPen(Qt.PenStyle.NoPen)
        for px, py in ((0.30, 0.38), (0.34, 0.66), (0.70, 0.70)):
            painter.drawEllipse(at(px, py), w * 0.045, h * 0.045)
    else:
        painter.drawPath(hexagon(rect.center(), min(w, h) * 0.42))
    painter.restore()


def draw_lock(painter, center, size, color):
    painter.save()
    painter.setPen(_round_pen(color, max(1.2, size * 0.13)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(QRectF(center.x() - size * 0.42, center.y() - size * 0.04, size * 0.84, size * 0.6),
                            size * 0.1, size * 0.1)
    painter.drawArc(QRectF(center.x() - size * 0.27, center.y() - size * 0.5, size * 0.54, size * 0.9),
                    0, 180 * 16)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(QPointF(center.x(), center.y() + size * 0.24), size * 0.08, size * 0.08)
    painter.restore()


def draw_check(painter, center, size, color, width):
    painter.save()
    painter.setPen(_round_pen(color, width))
    path = QPainterPath(QPointF(center.x() - size * 0.42, center.y() + size * 0.02))
    path.lineTo(center.x() - size * 0.12, center.y() + size * 0.32)
    path.lineTo(center.x() + size * 0.46, center.y() - size * 0.30)
    painter.drawPath(path)
    painter.restore()


def draw_diamond(painter, center, size, color):
    """The DATA currency mark."""
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawPolygon(QPolygonF([QPointF(center.x(), center.y() - size), QPointF(center.x() + size * 0.72, center.y()),
                                   QPointF(center.x(), center.y() + size), QPointF(center.x() - size * 0.72, center.y())]))
    painter.restore()


def draw_star(painter, center, radius, color):
    points = []
    for i in range(10):
        r = radius if i % 2 == 0 else radius * 0.45
        angle = math.radians(-90 + 36 * i)
        points.append(QPointF(center.x() + r * math.cos(angle), center.y() + r * math.sin(angle)))
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawPolygon(QPolygonF(points))
    painter.restore()


def paint_orb(painter, center, radius, node, theme, now, capstone=False, hover=False):
    """The hexagon of one research, in its state."""
    kind = node_kind(node)
    color = tree_color(node.get("tree"))
    pulse = 0.5 + 0.5 * math.sin(now * 2 * math.pi / 1.6)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if kind in ("DONE", "READY", "ACTIVE"):
        glow_color = ACTIVE_COLOR if kind == "ACTIVE" else color
        strength = {"DONE": 0.32, "READY": 0.14 + 0.30 * pulse, "ACTIVE": 0.34}[kind]
        glow = QRadialGradient(center, radius * 2.2)
        glow.setColorAt(0.0, _color(glow_color, strength))
        glow.setColorAt(1.0, _color(glow_color, 0.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(center, radius * 2.2, radius * 2.2)
    if capstone:                                        # a second frame: the tree's last perks
        frame = {"DONE": _color(color, 0.85), "LOCKED": _color(theme["line"], 1.0)}.get(
            kind, _color(_mix(color, theme["bg"], 0.45), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(frame, max(1.0, radius * 0.06)))
        painter.drawPath(hexagon(center, radius * 1.24))
    shape = hexagon(center, radius)
    if kind == "DONE":
        fill = QLinearGradient(center.x(), center.y() - radius, center.x(), center.y() + radius)
        fill.setColorAt(0.0, _mix(color, "#ffffff", 0.28))
        fill.setColorAt(1.0, _mix(color, theme["bg"], 0.35))
        brush, outline, width = QBrush(fill), _mix(color, "#ffffff", 0.45), radius * 0.09
    elif kind == "ACTIVE":
        brush, outline, width = QBrush(_mix(ACTIVE_COLOR, theme["bg"], 0.82)), QColor(ACTIVE_COLOR), radius * 0.09
    elif kind == "LOCKED":
        brush, outline, width = QBrush(QColor(theme["panel"])), _mix(theme["line"], theme["muted"], 0.25), radius * 0.06
    else:
        brush = QBrush(_mix(color, theme["bg"], 0.86))
        outline = QColor(color) if kind == "READY" else _mix(color, theme["bg"], 0.5)
        width = radius * (0.10 if kind == "READY" else 0.06)
    if hover:
        outline = outline.lighter(135)
    painter.setBrush(brush)
    painter.setPen(QPen(outline, max(1.2, width)))
    painter.drawPath(shape)
    if kind == "DONE":
        draw_check(painter, center, radius * 0.9, theme["bg"], max(2.0, radius * 0.17))
    elif kind == "LOCKED":
        draw_lock(painter, center, radius * 0.78, _mix(theme["muted"], theme["bg"], 0.3))
    else:
        tier = TIER_LABELS.get(int(node.get("tier") or 1), str(node.get("tier")))
        painter.setFont(_font(radius * 0.72, bold=True))
        painter.setPen(QColor(ACTIVE_COLOR if kind == "ACTIVE" else color if kind == "READY"
                              else _mix(color, theme["muted"], 0.55)))
        painter.drawText(QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2),
                         Qt.AlignmentFlag.AlignCenter, tier)
    if kind == "ACTIVE":
        total = max(1, int(node.get("research_ops") or 1))
        left = max(0, int(node.get("ops_left") or 0))
        progress = max(0.04, min(1.0, (total - left) / total))
        ring = QRectF(center.x() - radius * 1.38, center.y() - radius * 1.38, radius * 2.76, radius * 2.76)
        thick = max(2.0, radius * 0.14)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(_color(ACTIVE_COLOR, 0.22), thick))
        painter.drawEllipse(ring)
        painter.setPen(QPen(QColor(ACTIVE_COLOR), thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring, 90 * 16, -int(progress * 360 * 16))
        sweep = (now * 150) % 360
        painter.setPen(QPen(_color("#ffffff", 0.6), max(1.0, thick * 0.45), Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        outer = ring.adjusted(-thick * 1.2, -thick * 1.2, thick * 1.2, thick * 1.2)
        painter.drawArc(outer, int(-sweep * 16), 46 * 16)
    painter.restore()


def paint_burst(painter, center, radius, color, age, small=False):
    """A finished research bursts; what it unlocked sparkles."""
    t = max(0.0, min(1.0, age / BURST_SECONDS))
    fade = 1.0 - t
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    reach = radius * ((1.6 if small else 2.6) * t + 1.0)
    painter.setPen(QPen(_color(color, 0.85 * fade), max(1.0, radius * 0.12 * fade)))
    painter.drawPath(hexagon(center, reach))
    if not small:
        painter.setPen(QPen(_color("#ffffff", 0.6 * fade), max(1.0, radius * 0.06)))
        painter.drawPath(hexagon(center, reach * 0.75))
    painter.setPen(Qt.PenStyle.NoPen)
    for index in range(6 if small else 12):
        angle = math.radians(index * (60 if small else 30) + 15)
        distance = radius * (1.1 + (1.8 if small else 3.0) * t)
        point = QPointF(center.x() + distance * math.cos(angle), center.y() + distance * math.sin(angle))
        painter.setBrush(_color("#ffffff" if index % 3 == 0 else color, fade))
        painter.drawEllipse(point, max(0.5, radius * 0.1 * fade), max(0.5, radius * 0.1 * fade))
    painter.restore()


class _Card:
    __slots__ = ("key", "node", "center", "radius", "plate", "depth", "capstone", "children")

    def __init__(self, key, node):
        self.key, self.node = key, node
        self.center, self.radius, self.plate = QPointF(), 0.0, QRectF()
        self.depth, self.capstone, self.children = 0, False, []

    def rect(self):
        return self.plate.united(QRectF(self.center.x() - self.radius, self.center.y() - self.radius,
                                        self.radius * 2, self.radius * 2))


# ----------------------------------------------------------------- canvas
class ResearchTreeCanvas(QWidget):
    """One research tree. Click a node to select it; double-click (or
    ENTER) asks to start it; arrow keys walk the tree."""

    nodeSelected = Signal(str)
    nodeActivated = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.theme = dict(DEFAULT_THEME)
        self._nodes = []
        self._tree = None
        self._selected = None
        self._hover = None
        self._cards = {}
        self._columns = 0
        self._layout_size = None
        self._bursts = {}
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)

    # ------------------------------------------------------------ api
    def sizeHint(self):
        return QSize(920, 580)

    def minimumSizeHint(self):
        return QSize(600, 440)

    def set_theme(self, theme):
        self.theme = {**DEFAULT_THEME, **dict(theme or {})}
        self.update()

    def set_nodes(self, nodes, celebrate=False):
        """New research state. ``celebrate``: the same agent as before, so
        what just finished bursts and what it unlocked sparkles."""
        nodes = [dict(node) for node in nodes or []]
        if celebrate and self._nodes:
            before = {node["node_key"]: node_kind(node) for node in self._nodes}
            now = time.monotonic()
            for node in nodes:
                key, kind = node["node_key"], node_kind(node)
                if kind == "DONE" and before.get(key) not in (None, "DONE"):
                    self._bursts[key] = (now, False)
                elif before.get(key) == "LOCKED" and kind != "LOCKED":
                    self._bursts.setdefault(key, (now + 0.35, True))   # right after its parent
        else:
            self._bursts.clear()
        self._nodes = nodes
        trees = tree_order(nodes)
        if self._tree not in trees:
            self._tree = trees[0] if trees else None
        self._layout_size = None
        if self._selected not in self._tree_keys():
            self._selected = self.default_selection()
        self._sync_timer()
        self.update()

    def nodes(self):
        return list(self._nodes)

    def set_tree(self, tree):
        if tree == self._tree:
            return
        self._tree = tree
        self._layout_size = None
        self._hover = None
        if self._selected not in self._tree_keys():
            self._selected = self.default_selection()
        self._sync_timer()
        self.update()

    def tree(self):
        return self._tree

    def selected_key(self):
        return self._selected

    def select(self, key, emit=False):
        if key is not None and key not in self._tree_keys():
            node = next((node for node in self._nodes if node["node_key"] == key), None)
            if node is None:
                return
            self.set_tree(node.get("tree"))
        self._selected = key
        self.update()
        if emit:
            self.nodeSelected.emit(key or "")

    def default_selection(self):
        """In the shown tree: the running project, else the first node you can
        start, else the next one to aim for, else the root."""
        own = [node for node in self._nodes if node.get("tree") == self._tree]
        for wanted in ("ACTIVE", "READY", "NEEDS_DATA", "NEEDS_ATTR", "BUSY"):
            found = next((node for node in own if node_kind(node) == wanted), None)
            if found:
                return found["node_key"]
        return own[0]["node_key"] if own else None

    def card_rect(self, key):
        """Where a node is drawn (for tests and tooltips)."""
        self._ensure_layout()
        card = self._cards.get(key)
        return card.rect() if card else QRectF()

    def is_animating(self):
        return self._timer.isActive()

    # --------------------------------------------------------- layout
    def _tree_keys(self):
        return {node["node_key"] for node in self._nodes if node.get("tree") == self._tree}

    def _scale(self):
        return max(0.8, min(1.5, min(self.width() / 920, self.height() / 580)))

    def _ensure_layout(self):
        size = (self.width(), self.height(), self._tree, len(self._nodes))
        if self._layout_size == size:
            return
        self._layout_size = size
        self._cards = {}
        own = [node for node in self._nodes if node.get("tree") == self._tree]
        by_key = {node["node_key"]: node for node in own}
        children, roots = {}, []
        for node in own:
            parent = node.get("parent_key")
            (children.setdefault(parent, []) if parent in by_key else roots).append(node["node_key"])
        leaves, depth, seen = [], {}, set()

        def visit(key, level):
            if key in seen:
                return
            seen.add(key)
            depth[key] = level
            kids = [kid for kid in children.get(key, []) if kid not in seen]
            if not kids:
                leaves.append(key)
            for kid in kids:
                visit(kid, level + 1)

        for root in roots:
            visit(root, 0)
        for node in own:                          # anything unreachable still shows
            visit(node["node_key"], 0)
        if not own:
            self._columns = 0
            return
        self._columns = max(depth.values()) + 1
        s = self._scale()
        margin, header = 16 * s, 26 * s
        content = QRectF(margin, margin + header, self.width() - 2 * margin, self.height() - 2 * margin - header)
        gap = max(22.0, 32 * s)
        card_w = (content.width() - gap * (self._columns - 1)) / self._columns
        slot = content.height() / max(1, len(leaves))
        card_h = max(40.0, min(74 * s, slot * 0.84))
        base = max(14.0, min(card_h * 0.42, card_w * 0.13, 30 * s))
        ys = {key: content.top() + slot * (index + 0.5) for index, key in enumerate(leaves)}

        def place(key):
            if key in ys:
                return ys[key]
            kids = [kid for kid in children.get(key, []) if depth.get(kid, -1) > depth[key]]
            ys[key] = sum(place(kid) for kid in kids) / len(kids) if kids else content.center().y()
            return ys[key]

        deepest = self._columns - 1
        for key in depth:
            place(key)
            card = _Card(key, by_key[key])
            card.depth = depth[key]
            card.capstone = depth[key] == deepest and deepest > 0 and not children.get(key)
            card.children = [kid for kid in children.get(key, []) if kid in depth]
            card.radius = base * (1.22 if card.depth == 0 else 1.08 if card.depth == 1 else 1.0)
            left = content.left() + card.depth * (card_w + gap)
            card.center = QPointF(left + card.radius * 1.3, ys[key])
            plate_left = card.center.x() + card.radius * 0.45
            card.plate = QRectF(plate_left, ys[key] - card_h / 2, left + card_w - plate_left, card_h)
            self._cards[key] = card

    def _trace(self, parent, child):
        start = QPointF(parent.plate.right(), parent.center.y())
        end = QPointF(child.center.x() - child.radius * (1.24 if child.capstone else 1.0), child.center.y())
        bus = start.x() + (end.x() - start.x()) * 0.5
        path = QPainterPath(start)
        path.lineTo(bus, start.y())
        path.lineTo(bus, end.y())
        path.lineTo(end)
        return path

    # ------------------------------------------------------- painting
    def paintEvent(self, _event):
        self._ensure_layout()
        now = time.monotonic()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme, s = self.theme, self._scale()
        self._paint_background(painter, theme, s)
        if not self._cards:
            painter.setPen(QColor(theme["muted"]))
            painter.setFont(_font(14 * s))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No research loaded yet.")
            return
        self._paint_columns(painter, theme, s)
        for card in self._cards.values():
            for kid in card.children:
                self._paint_trace(painter, card, self._cards[kid], theme, s, now)
        for card in self._cards.values():
            self._paint_plate(painter, card, theme, s, now)
            paint_orb(painter, card.center, card.radius, card.node, theme, now, card.capstone,
                      hover=card.key == self._hover)
            if card.key == self._selected:
                self._paint_reticle(painter, card, theme, s, now)
        for key, (start, small) in list(self._bursts.items()):
            card = self._cards.get(key)
            if card is not None and now >= start:
                paint_burst(painter, card.center, card.radius, tree_color(card.node.get("tree")),
                            now - start, small)

    def _paint_background(self, painter, theme, s):
        painter.fillRect(self.rect(), QColor(theme["bg"]))
        vignette = QRadialGradient(QPointF(self.width() * 0.35, self.height() * 0.5), max(self.width(), 1) * 0.8)
        vignette.setColorAt(0.0, _color(theme["panel"], 0.95))
        vignette.setColorAt(1.0, _color(theme["bg"], 1.0))
        painter.fillRect(self.rect(), QBrush(vignette))
        step = 22 * s
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_color(theme["line"], 0.55))
        y = step / 2
        while y < self.height():
            x = step / 2
            while x < self.width():
                painter.drawEllipse(QPointF(x, y), 0.9, 0.9)
                x += step
            y += step
        if self._tree:                                  # the tree's emblem as a watermark
            size = min(self.width(), self.height()) * 0.55
            mark = QRectF(self.width() - size * 0.95, self.height() - size * 0.95, size, size)
            draw_emblem(painter, self._tree, mark, _color(tree_color(self._tree), 0.07), max(2.0, size * 0.02))

    def _paint_columns(self, painter, theme, s):
        if not self._columns:
            return
        cards_by_depth = {}
        for card in self._cards.values():
            cards_by_depth.setdefault(card.depth, []).append(card)
        painter.setFont(_font(10 * s, bold=True, spacing=1.6 * s))
        for depth, cards in sorted(cards_by_depth.items()):
            left = min(card.center.x() - card.radius for card in cards)
            right = max(card.plate.right() for card in cards)
            band = QRectF(left - 6 * s, 10 * s, right - left + 12 * s, self.height() - 20 * s)
            if depth % 2 == 0:
                painter.fillRect(band, _color(theme["panel"], 0.35))
            tiers = {int(card.node.get("tier") or depth + 1) for card in cards}
            tier = TIER_LABELS.get(min(tiers), str(min(tiers)))
            label = f"TIER {tier}" + (" · ROOT" if depth == 0 else " · CAPSTONES" if all(c.capstone for c in cards)
                                      else "")
            painter.setPen(_color(theme["muted"], 0.8))
            painter.drawText(QRectF(band.left() + 4 * s, 14 * s, band.width(), 20 * s),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)

    def _paint_trace(self, painter, parent, child, theme, s, now):
        path = self._trace(parent, child)
        color = tree_color(parent.node.get("tree"))
        parent_kind, child_kind = node_kind(parent.node), node_kind(child.node)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if parent_kind == "DONE" and child_kind == "DONE":
            painter.setPen(QPen(_color(color, 0.22), 7 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            painter.drawPath(path)
            painter.setPen(QPen(QColor(color), 2.4 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            painter.drawPath(path)
            return
        if parent_kind == "DONE":                       # powered: data flows to what you can research
            live = child_kind in ("READY", "ACTIVE")
            flow_color = ACTIVE_COLOR if child_kind == "ACTIVE" else color
            pen = QPen(_color(flow_color, 0.55 if live else 0.32), 2.0 * s, Qt.PenStyle.CustomDashLine,
                       Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin)
            pen.setDashPattern([4, 3])
            if live:
                pen.setDashOffset(-(now * 9) % 7)
            painter.setPen(pen)
            painter.drawPath(path)
            if live:
                length = max(1.0, path.length())
                for index in range(3):
                    fraction = ((now * 70 * s / length) + index / 3) % 1.0
                    point = path.pointAtPercent(fraction)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(_color("#ffffff", 0.9))
                    painter.drawEllipse(point, 2.2 * s, 2.2 * s)
                    painter.setBrush(_color(flow_color, 0.35))
                    painter.drawEllipse(point, 5 * s, 5 * s)
            return
        painter.setPen(QPen(_color(theme["line"], 1.0), 1.4 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(path)

    def _paint_plate(self, painter, card, theme, s, now):
        node, plate = card.node, card.plate
        kind = node_kind(node)
        color = tree_color(node.get("tree"))
        pulse = 0.5 + 0.5 * math.sin(now * 2 * math.pi / 1.6)
        fill = QLinearGradient(plate.topLeft(), plate.bottomLeft())
        top = _mix(theme["panel"], color, 0.16 if card.key == self._selected else 0.07 if card.key == self._hover
                   else 0.0)
        fill.setColorAt(0.0, top)
        fill.setColorAt(1.0, _mix(theme["bg"], theme["panel"], 0.5))
        border = {
            "DONE": _color(color, 0.85),
            "ACTIVE": _color(ACTIVE_COLOR, 0.9),
            "READY": _color(color, 0.45 + 0.45 * pulse),
            "NEEDS_DATA": _color(_mix(color, theme["bg"], 0.55), 1.0),
            "NEEDS_ATTR": _color(_mix(color, theme["bg"], 0.55), 1.0),
            "BUSY": _color(_mix(color, theme["bg"], 0.55), 1.0),
        }.get(kind, _color(theme["line"], 1.0))
        painter.setBrush(QBrush(fill))
        painter.setPen(QPen(border, 1.3 * s))
        painter.drawRoundedRect(plate, 7 * s, 7 * s)
        if kind == "DONE":                              # a lit strip on the right edge
            painter.fillRect(QRectF(plate.right() - 4 * s, plate.top() + 6 * s, 2.5 * s, plate.height() - 12 * s),
                             _color(color, 0.85))
        text_left = card.center.x() + card.radius * (1.32 if card.capstone else 1.12) + 4 * s
        inner = QRectF(text_left, plate.top() + 5 * s, plate.right() - text_left - 9 * s, plate.height() - 10 * s)
        if inner.width() < 20:
            return
        meta_font = _font(10.5 * s, bold=True, spacing=0.4 * s)
        meta_height = QFontMetricsF(meta_font).height()
        name_font = _font(12.5 * s, bold=kind != "LOCKED")
        metrics = QFontMetricsF(name_font)
        lines = wrap_lines(metrics, node.get("name"), inner.width(),
                           max(1, int((inner.height() - meta_height) // metrics.height())))
        name_color = {"LOCKED": _mix(theme["muted"], theme["bg"], 0.25), "BUSY": QColor(theme["muted"]),
                      "NEEDS_DATA": QColor(theme["muted"]),
                      "NEEDS_ATTR": QColor(theme["muted"])}.get(kind, QColor(theme["text"]))
        painter.setFont(name_font)
        painter.setPen(name_color)
        block = metrics.height() * len(lines) + meta_height
        y = inner.top() + max(0.0, (inner.height() - block) / 2)
        for line in lines:
            painter.drawText(QRectF(inner.left(), y, inner.width(), metrics.height()),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)
            y += metrics.height()
        self._paint_meta(painter, node, kind, color, theme, QRectF(inner.left(), y, inner.width(), meta_height),
                         meta_font, s)

    def _paint_meta(self, painter, node, kind, color, theme, rect, font, s):
        cost = int(node.get("data_cost") or 0)
        attribute = ATTRIBUTE_SHORT.get(str(node.get("attr_cost") or ""))
        price = f"{cost} DATA" + (f" + 1 {attribute}" if attribute else "")
        short = f"{cost}D" + (f"+1 {attribute}" if attribute else "") if attribute else f"{cost} DATA"
        # (full text, short text for a narrow plate)
        if kind == "DONE":
            texts, ink, diamond = ("RESEARCHED", "DONE"), QColor(color), False
        elif kind == "ACTIVE":
            left = int(node.get("ops_left") or 0)
            texts = (f"LAB · {left} OP{'S' if left != 1 else ''} LEFT", f"{left} OP{'S' if left != 1 else ''} LEFT")
            ink, diamond = QColor(ACTIVE_COLOR), False
        elif kind == "READY":
            texts, ink, diamond = (price, short), QColor(color), True
        elif kind == "NEEDS_DATA":
            texts, ink, diamond = (f"{price} · NOT ENOUGH", short), QColor(WARN_COLOR), True
        elif kind == "NEEDS_ATTR":
            texts, ink, diamond = (f"{price} · NO {attribute}", short), QColor(WARN_COLOR), True
        elif kind == "BUSY":
            texts, ink, diamond = (f"{cost} DATA · LAB BUSY", f"{cost} DATA"), QColor(theme["muted"]), True
        else:
            texts, ink, diamond = ("LOCKED", "LOCKED"), _mix(theme["muted"], theme["bg"], 0.3), False
        painter.setFont(font)
        x = rect.left()
        if diamond:
            draw_diamond(painter, QPointF(x + 4 * s, rect.center().y()), 4.2 * s, ink)
            x += 12 * s
        painter.setPen(ink)
        metrics = QFontMetricsF(font)
        room = max(1.0, rect.right() - x)
        text = next((option for option in texts if metrics.horizontalAdvance(option) <= room), texts[-1])
        painter.drawText(QRectF(x, rect.top(), rect.right() - x, rect.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         metrics.elidedText(text, Qt.TextElideMode.ElideRight, room))

    def _paint_reticle(self, painter, card, theme, s, now):
        """Corner brackets around the selected node."""
        box = card.rect().adjusted(-7 * s, -7 * s, 7 * s, 7 * s)
        breathe = 1.5 * s * math.sin(now * 2 * math.pi / 2.2)
        box = box.adjusted(-breathe, -breathe, breathe, breathe)
        arm = 12 * s
        painter.save()
        painter.setPen(_round_pen(_mix(theme["accent"], "#ffffff", 0.3), 2.0 * s))
        for corner, dx, dy in ((box.topLeft(), 1, 1), (box.topRight(), -1, 1),
                               (box.bottomLeft(), 1, -1), (box.bottomRight(), -1, -1)):
            painter.drawLine(corner, QPointF(corner.x() + dx * arm, corner.y()))
            painter.drawLine(corner, QPointF(corner.x(), corner.y() + dy * arm))
        painter.restore()

    # ------------------------------------------------------ animation
    def _needs_animation(self):
        """Ready nodes pulse, the lab ring turns, bursts fly. A tree with none
        of those stays still (each frame also repaints the CRT overlay)."""
        if not self.isVisible():
            return False
        if self._bursts:
            return True
        return any(node.get("tree") == self._tree and node_kind(node) in ("READY", "ACTIVE") for node in self._nodes)

    def _sync_timer(self):
        if self._needs_animation():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def _tick(self):
        now = time.monotonic()
        for key, (start, small) in list(self._bursts.items()):
            if now - start > BURST_SECONDS:
                del self._bursts[key]
        self._sync_timer()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_size = None

    # --------------------------------------------------------- input
    def _card_at(self, point):
        self._ensure_layout()
        for card in self._cards.values():
            if card.rect().contains(QPointF(point)):
                return card
        return None

    def mouseMoveEvent(self, event):
        card = self._card_at(event.position())
        key = card.key if card else None
        if key != self._hover:
            self._hover = key
            self.setCursor(Qt.CursorShape.PointingHandCursor if card else Qt.CursorShape.ArrowCursor)
            if card:
                node = card.node
                # Escaped: a GM-edited name like '<b>x</b>' was drawn as HTML.
                tip = (f"<b>{html.escape(str(node.get('name') or ''))}</b>"
                       f"<br>{html.escape(str(node.get('effect') or ''))}")
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
            else:
                QToolTip.hideText()
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        card = self._card_at(event.position())
        if card is not None and event.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            self.select(card.key, emit=True)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        card = self._card_at(event.position())
        if card is not None and event.button() == Qt.MouseButton.LeftButton:
            self.select(card.key, emit=True)
            self.nodeActivated.emit(card.key)
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        self._ensure_layout()
        card = self._cards.get(self._selected)
        key = event.key()
        if card is None:
            super().keyPressEvent(event)
            return
        target = None
        if key == Qt.Key.Key_Left:
            parent = card.node.get("parent_key")
            target = parent if parent in self._cards else None
        elif key == Qt.Key.Key_Right and card.children:
            target = min(card.children, key=lambda kid: abs(self._cards[kid].center.y() - card.center.y()))
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            same = sorted((other for other in self._cards.values() if other.depth == card.depth),
                          key=lambda other: other.center.y())
            index = same.index(card) + (-1 if key == Qt.Key.Key_Up else 1)
            if 0 <= index < len(same):
                target = same[index].key
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.nodeActivated.emit(card.key)
            return
        if target:
            self.select(target, emit=True)
            return
        super().keyPressEvent(event)


# ------------------------------------------------------------------- tabs
class ResearchTreeTabs(QWidget):
    """One tab per tree: its emblem, name, progress, MASTERED star when it
    is complete, the lab's project and how many researches are ready."""

    treeChosen = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(66)
        self.theme = dict(DEFAULT_THEME)
        self._nodes = []
        self._current = None
        self._hover = None
        self._active_tree = None

    def sizeHint(self):
        return QSize(900, 70)

    def set_theme(self, theme):
        self.theme = {**DEFAULT_THEME, **dict(theme or {})}
        self.update()

    def set_nodes(self, nodes, active=None):
        self._nodes = [dict(node) for node in nodes or []]
        self._active_tree = (active or {}).get("tree") if active else None
        self.update()

    def set_current(self, tree):
        self._current = tree
        self.update()

    def trees(self):
        return tree_order(self._nodes)

    def tab_rect(self, tree):
        trees = self.trees()
        if tree not in trees:
            return QRectF()
        width = self.width() / max(1, len(trees))
        index = trees.index(tree)
        return QRectF(index * width + 3, 3, width - 6, self.height() - 6)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = self.theme
        for tree in self.trees():
            rect = self.tab_rect(tree)
            color = tree_color(tree)
            done, total, ready = tree_progress(self._nodes, tree)
            current = tree == self._current
            fill = _mix(theme["panel"], color, 0.16 if current else 0.08 if tree == self._hover else 0.0)
            painter.setBrush(fill)
            painter.setPen(QPen(_color(color, 0.9) if current else QColor(theme["line"]), 1.3))
            painter.drawRoundedRect(rect, 7, 7)
            if current:
                painter.fillRect(QRectF(rect.left() + 8, rect.top(), rect.width() - 16, 3), QColor(color))
            icon = QRectF(rect.left() + 9, rect.center().y() - 15, 30, 30)
            draw_emblem(painter, tree, icon, color if (current or done) else _mix(color, theme["muted"], 0.5), 1.8)
            text_left = icon.right() + 9
            badge_room = 54 if ready else (18 if done == total and total else 0)
            text = QRectF(text_left, rect.top() + 7, rect.right() - text_left - 8 - badge_room, rect.height() - 26)
            font = _font(11.5, bold=True)
            metrics = QFontMetricsF(font)
            lines = wrap_lines(metrics, tree_title(self._nodes, tree).upper(), max(10.0, text.width()), 2)
            painter.setFont(font)
            painter.setPen(QColor(theme["text"]) if current else QColor(theme["muted"]))
            y = text.top() + max(0.0, (text.height() - metrics.height() * len(lines)) / 2)
            for line in lines:
                painter.drawText(QRectF(text.left(), y, text.width(), metrics.height()),
                                 Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)
                y += metrics.height()
            bar = QRectF(text_left, rect.bottom() - 13, rect.right() - text_left - 48, 5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_color(theme["line"], 1.0))
            painter.drawRoundedRect(bar, 2.5, 2.5)
            if total:
                filled = QRectF(bar.left(), bar.top(), bar.width() * done / total, bar.height())
                painter.setBrush(QColor(color))
                painter.drawRoundedRect(filled, 2.5, 2.5)
            painter.setFont(_font(10.5, bold=True))
            painter.setPen(QColor(color) if done else QColor(theme["muted"]))
            painter.drawText(QRectF(bar.right() + 4, bar.center().y() - 8, 42, 16),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{done}/{total}")
            if done == total and total:
                draw_star(painter, QPointF(rect.right() - 14, rect.top() + 15), 8, ACTIVE_COLOR)
            elif ready:
                chip = QRectF(rect.right() - 58, rect.top() + 8, 50, 17)
                painter.setBrush(_color(color, 0.18))
                painter.setPen(QPen(_color(color, 0.8), 1))
                painter.drawRoundedRect(chip, 8.5, 8.5)
                painter.setFont(_font(9.5, bold=True))
                painter.setPen(QColor(color))
                painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, f"{ready} READY")
            if tree == self._active_tree:
                dot = QPointF(rect.left() + 9 + 30, rect.top() + 10)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(ACTIVE_COLOR))
                painter.drawEllipse(dot, 4, 4)

    def mouseMoveEvent(self, event):
        hover = next((tree for tree in self.trees() if self.tab_rect(tree).contains(event.position())), None)
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.CursorShape.PointingHandCursor if hover else Qt.CursorShape.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        tree = next((tree for tree in self.trees() if self.tab_rect(tree).contains(event.position())), None)
        if tree is not None and event.button() == Qt.MouseButton.LeftButton:
            self.set_current(tree)
            self.treeChosen.emit(tree)
        super().mousePressEvent(event)


# -------------------------------------------------------------------- hud
class ResearchHud(QWidget):
    """DATA wallet, the lab's project and the agent's lab rank."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(64)
        self.theme = dict(DEFAULT_THEME)
        self._state = {}

    def sizeHint(self):
        return QSize(900, 66)

    def set_theme(self, theme):
        self.theme = {**DEFAULT_THEME, **dict(theme or {})}
        self.update()

    def set_state(self, state):
        self._state = dict(state or {})
        self.update()

    def text(self):
        """What the HUD says, as plain text (tests, accessibility)."""
        state = self._state
        active = state.get("active")
        title, following, needed = research_rank(state.get("done"), state.get("total"))
        lab = (f"LAB: {active.get('name')} // {int(active.get('ops_left') or 0)} OPERATION(S) LEFT"
               if active else "RESEARCH IS INSTANT")
        rank = f"{title} // {state.get('done', 0)}/{state.get('total', 0)} RESEARCHED"
        if following:
            rank += f" // {needed} MORE TO {following}"
        return f"DATA: {state.get('data', 0)}   //   {lab}   //   {rank}"

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme, state = self.theme, self._state
        height = self.height() - 4
        widths = (0.22, 0.40, 0.38)
        x = 0.0
        boxes = []
        for share in widths:
            boxes.append(QRectF(x + 2, 2, self.width() * share - 6, height))
            x += self.width() * share
        for box in boxes:
            painter.setBrush(QColor(theme["panel"]))
            painter.setPen(QPen(QColor(theme["line"]), 1.2))
            painter.drawRoundedRect(box, 7, 7)
        label_font, big_font = _font(10, bold=True, spacing=1.5), _font(25, bold=True)

        # DATA wallet
        wallet = boxes[0]
        painter.setFont(label_font)
        painter.setPen(QColor(theme["muted"]))
        painter.drawText(wallet.adjusted(12, 6, -8, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, "DATA")
        draw_diamond(painter, QPointF(wallet.left() + 22, wallet.center().y() + 7), 9, theme["accent"])
        painter.setFont(big_font)
        painter.setPen(QColor(theme["accent"]))
        painter.drawText(QRectF(wallet.left() + 38, wallet.top() + 14, wallet.width() - 46, wallet.height() - 16),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(int(state.get("data") or 0)))

        # the lab
        lab = boxes[1]
        active = state.get("active")
        painter.setFont(label_font)
        painter.setPen(QColor(theme["muted"]))
        painter.drawText(lab.adjusted(12, 6, -8, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                         "LAB" + (" · RESEARCHING" if active else " · INSTANT"))
        body = QRectF(lab.left() + 12, lab.top() + 22, lab.width() - 24, lab.height() - 26)
        if active:
            total = max(1, int(active.get("research_ops") or 1))
            left = max(0, int(active.get("ops_left") or 0))
            name_font = _font(12.5, bold=True)
            painter.setFont(name_font)
            painter.setPen(QColor(ACTIVE_COLOR))
            name = QFontMetricsF(name_font).elidedText(str(active.get("name") or ""), Qt.TextElideMode.ElideRight,
                                                      body.width() * 0.62)
            painter.drawText(QRectF(body.left(), body.top(), body.width() * 0.64, 18),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            painter.setFont(_font(10.5, bold=True))
            painter.drawText(QRectF(body.left(), body.top(), body.width(), 18),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             f"{left} OPERATION{'S' if left != 1 else ''} LEFT")
            self._bar(painter, QRectF(body.left(), body.bottom() - 9, body.width(), 7), (total - left) / total,
                      ACTIVE_COLOR, theme, segments=total)
        else:
            painter.setFont(_font(12, bold=True))
            painter.setPen(QColor(theme["text"]))
            painter.drawText(body, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             "Pick a glowing research: it unlocks at once")

        # rank
        rank_box = boxes[2]
        done, total = int(state.get("done") or 0), int(state.get("total") or 0)
        title, following, needed = research_rank(done, total)
        painter.setFont(label_font)
        painter.setPen(QColor(theme["muted"]))
        painter.drawText(rank_box.adjusted(12, 6, -10, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                         "LAB RANK")
        painter.drawText(rank_box.adjusted(12, 6, -10, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
                         f"{done}/{total} RESEARCHED")
        body = QRectF(rank_box.left() + 12, rank_box.top() + 22, rank_box.width() - 24, rank_box.height() - 26)
        painter.setFont(_font(13, bold=True, spacing=0.8))
        painter.setPen(QColor(theme["accent"]))
        painter.drawText(QRectF(body.left(), body.top(), body.width(), 18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        if following:
            painter.setFont(_font(10, bold=True))
            painter.setPen(QColor(theme["muted"]))
            painter.drawText(QRectF(body.left(), body.top(), body.width(), 18),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             f"{needed} MORE TO {following}")
        self._bar(painter, QRectF(body.left(), body.bottom() - 9, body.width(), 7), done / max(1, total),
                  theme["accent"], theme)

    @staticmethod
    def _bar(painter, rect, fraction, color, theme, segments=0):
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme["line"]))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        fraction = max(0.0, min(1.0, float(fraction)))
        if fraction > 0:
            glow = QLinearGradient(rect.topLeft(), rect.topRight())
            glow.setColorAt(0.0, _mix(color, theme["bg"], 0.35))
            glow.setColorAt(1.0, QColor(color))
            painter.setBrush(QBrush(glow))
            painter.drawRoundedRect(QRectF(rect.left(), rect.top(), rect.width() * fraction, rect.height()),
                                    rect.height() / 2, rect.height() / 2)
        if segments and segments > 1:                   # one notch per operation
            painter.setPen(QPen(QColor(theme["panel"]), 2))
            for index in range(1, segments):
                x = rect.left() + rect.width() * index / segments
                painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
        painter.restore()


# ------------------------------------------------------------------ badge
class ResearchBadge(QWidget):
    """The selected research's hexagon, large, for the details panel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(92, 92)
        self.theme = dict(DEFAULT_THEME)
        self._node = None
        self._capstone = False

    def set_theme(self, theme):
        self.theme = {**DEFAULT_THEME, **dict(theme or {})}
        self.update()

    def set_node(self, node, capstone=False):
        self._node = dict(node) if node else None
        self._capstone = bool(capstone)
        self.update()

    def paintEvent(self, _event):
        if not self._node:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_orb(painter, QPointF(self.width() / 2, self.height() / 2), 27, self._node, self.theme,
                  time.monotonic(), self._capstone)

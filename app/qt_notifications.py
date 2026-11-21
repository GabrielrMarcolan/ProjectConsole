"""NOTIFICATIONS page look: category colours and icons, friendly times and
the painter for the list rows (cards grouped by day).

The list stays a QListWidget (keyboard, selection, accessibility); the
delegate only draws. Each item keeps a plain-text summary as its text.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

ROLE_NOTIFICATION = Qt.ItemDataRole.UserRole          # the notification dict
ROLE_HEADER = Qt.ItemDataRole.UserRole + 1            # a day-group label row

# category: (colour, label, action button, page index)
CATEGORY_STYLE = {
    "MESSAGE": ("#3d9df0", "MESSAGE", "OPEN MESSAGES", 4),
    "SQUAD": ("#5fd4ff", "SQUAD", "OPEN MESSAGES", 4),
    "RESEARCH": ("#c58cff", "RESEARCH", "OPEN RESEARCH", 11),
    "BATTLE": ("#ff5c6a", "BATTLE", "OPEN BATTLE", 9),
    "MISSION": ("#45db88", "MISSION", "OPEN OPERATIONS", 2),
    "ECONOMY": ("#e6c45a", "ECONOMY", "OPEN RESOURCES", 5),
    "ARSENAL": ("#ff8a5c", "ARSENAL", "OPEN ARSENAL", 5),
}


def category_style(category, accent="#54f5a1"):
    key = str(category or "SYSTEM").upper()
    return CATEGORY_STYLE.get(key, (accent, key or "SYSTEM", None, None))


# ------------------------------------------------------------------ time
def local_zone():
    """This PC's UTC offset right now (a fixed zone)."""
    return datetime.now().astimezone().tzinfo


def to_local(moment):
    """``moment`` in this PC's time. Windows refuses dates before 1970 (and
    very far ones) when asked for local time ("[Errno 22] Invalid
    argument"): those use today's offset instead."""
    try:
        return moment.astimezone() if moment.tzinfo else moment.replace(tzinfo=local_zone())
    except (OSError, OverflowError, ValueError):
        try:
            return moment.astimezone(local_zone()) if moment.tzinfo else moment.replace(tzinfo=local_zone())
        except (OverflowError, ValueError):
            return moment


def parse_time(value):
    try:
        moment = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def relative_time(value, now=None):
    """'just now', '5 min', '3 h', 'yesterday', 'Mon', 'Nov 09' (this PC's time)."""
    moment = parse_time(value)
    if moment is None:
        return str(value or "")
    now = now or datetime.now(timezone.utc)
    seconds = (now - moment).total_seconds()
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min"
    local, today = to_local(moment), to_local(now).date()
    if local.date() == today:
        return f"{int(seconds // 3600)} h"
    if local.date() == today - timedelta(days=1):
        return "yesterday"
    if (today - local.date()).days < 7:
        return local.strftime("%a")
    return local.strftime("%b %d")


def day_group(value, now=None):
    moment = parse_time(value)
    if moment is None:
        return "EARLIER"
    today = to_local(now or datetime.now(timezone.utc)).date()
    day = to_local(moment).date()
    if day >= today:
        return "TODAY"
    if day == today - timedelta(days=1):
        return "YESTERDAY"
    if (today - day).days < 7:
        return "THIS WEEK"
    return "EARLIER"


def full_time(value, now=None):
    """'Nov 18, 2026 · 02:41 PM (3 min ago)'."""
    moment = parse_time(value)
    if moment is None:
        return str(value or "")
    stamp = to_local(moment).strftime("%b %d, %Y · %I:%M %p")
    ago = relative_time(value, now)
    if ago in ("just now", "yesterday") or ago.endswith(("min", "h")):
        return f"{stamp} ({ago}{' ago' if ago.endswith(('min', 'h')) else ''})"
    return stamp


# ----------------------------------------------------------------- icons
def _pen(color, width):
    return QPen(QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def draw_category_icon(painter, category, rect, color):
    """A small line icon per category (drawn: the same on every PC)."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    width = max(1.4, rect.width() * 0.09)
    painter.setPen(_pen(color, width))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()

    def at(px, py):
        return QPointF(x + w * px, y + h * py)

    kind = str(category or "").upper()
    if kind == "MESSAGE":                                   # envelope
        painter.drawRoundedRect(QRectF(at(0.12, 0.24), at(0.88, 0.76)), w * 0.06, w * 0.06)
        path = QPainterPath(at(0.14, 0.28))
        path.lineTo(at(0.5, 0.54))
        path.lineTo(at(0.86, 0.28))
        painter.drawPath(path)
    elif kind == "SQUAD":                                   # two people
        for cx, scale in ((0.36, 1.0), (0.66, 0.85)):
            painter.drawEllipse(at(cx, 0.34), w * 0.11 * scale, h * 0.11 * scale)
            body = QPainterPath(at(cx - 0.2 * scale, 0.82))
            body.quadTo(at(cx, 0.44), at(cx + 0.2 * scale, 0.82))
            painter.drawPath(body)
    elif kind == "RESEARCH":                                # flask
        path = QPainterPath(at(0.40, 0.14))
        for px, py in ((0.40, 0.42), (0.18, 0.84), (0.82, 0.84), (0.60, 0.42), (0.60, 0.14)):
            path.lineTo(at(px, py))
        painter.drawPath(path)
        painter.drawLine(at(0.34, 0.14), at(0.66, 0.14))
        painter.drawLine(at(0.30, 0.64), at(0.70, 0.64))
    elif kind == "BATTLE":                                  # crossed swords
        painter.drawLine(at(0.2, 0.2), at(0.8, 0.8))
        painter.drawLine(at(0.8, 0.2), at(0.2, 0.8))
        painter.drawLine(at(0.62, 0.78), at(0.78, 0.62))
        painter.drawLine(at(0.22, 0.62), at(0.38, 0.78))
    elif kind == "MISSION":                                 # crosshair
        painter.drawEllipse(at(0.5, 0.5), w * 0.3, h * 0.3)
        for a, b in (((0.5, 0.08), (0.5, 0.3)), ((0.5, 0.7), (0.5, 0.92)),
                     ((0.08, 0.5), (0.3, 0.5)), ((0.7, 0.5), (0.92, 0.5))):
            painter.drawLine(at(*a), at(*b))
    elif kind == "ECONOMY":                                 # DATA diamond
        painter.drawPolygon(QPolygonF([at(0.5, 0.12), at(0.82, 0.5), at(0.5, 0.88), at(0.18, 0.5)]))
        painter.drawLine(at(0.18, 0.5), at(0.82, 0.5))
    elif kind == "ARSENAL":                                 # crate
        painter.drawRect(QRectF(at(0.16, 0.3), at(0.84, 0.84)))
        painter.drawLine(at(0.16, 0.48), at(0.84, 0.48))
        painter.drawLine(at(0.5, 0.48), at(0.5, 0.64))
        painter.drawLine(at(0.3, 0.3), at(0.4, 0.16))
        painter.drawLine(at(0.7, 0.3), at(0.6, 0.16))
        painter.drawLine(at(0.4, 0.16), at(0.6, 0.16))
    else:                                                   # bell
        path = QPainterPath(at(0.22, 0.72))
        path.cubicTo(at(0.3, 0.6), at(0.24, 0.2), at(0.5, 0.18))
        path.cubicTo(at(0.76, 0.2), at(0.7, 0.6), at(0.78, 0.72))
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(at(0.42, 0.84), at(0.58, 0.84))
    painter.restore()


def category_badge(category, size, accent="#54f5a1"):
    """A round badge pixmap with the category icon (for the details panel)."""
    color = category_style(category, accent)[0]
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    fill = QColor(color)
    fill.setAlphaF(0.16)
    painter.setPen(QPen(QColor(color), 1.5))
    painter.setBrush(fill)
    painter.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    pad = size * 0.24
    draw_category_icon(painter, category, QRectF(pad, pad, size - 2 * pad, size - 2 * pad), color)
    painter.end()
    return pixmap


# --------------------------------------------------------------- the rows
def _mix(first, second, amount):
    a, b = QColor(first), QColor(second)
    return QColor(round(a.red() + (b.red() - a.red()) * amount), round(a.green() + (b.green() - a.green()) * amount),
                  round(a.blue() + (b.blue() - a.blue()) * amount))


def _font(pixels, bold=False, spacing=0.0):
    font = QFont("Segoe UI")
    font.setPixelSize(int(pixels))
    font.setBold(bold)
    if spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return font


class NotificationDelegate(QStyledItemDelegate):
    """Draws a day header, or a card: category icon, bold title (unread),
    time on the right, an unread dot, and one line of preview."""

    ROW_HEIGHT = 64
    HEADER_HEIGHT = 30

    def __init__(self, theme, parent=None, avatar=None):
        super().__init__(parent)
        self.theme = theme            # callable -> current theme dict
        # callable(note, size) -> the sender's round picture (QPixmap) or
        # None: a message shows who sent it, like WhatsApp.
        self.avatar = avatar

    def sizeHint(self, option, index):
        width = option.rect.width() or 300
        return QSize(width, self.HEADER_HEIGHT if index.data(ROLE_HEADER) else self.ROW_HEIGHT)

    def paint(self, painter, option, index):
        theme = self.theme()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect)
        header = index.data(ROLE_HEADER)
        if header:
            painter.setFont(_font(11, bold=True, spacing=1.6))
            painter.setPen(QColor(theme["muted"]))
            text_rect = rect.adjusted(6, 8, -6, -2)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, header)
            width = QFontMetricsF(painter.font()).horizontalAdvance(header)
            line_y = text_rect.center().y()
            painter.setPen(QPen(QColor(theme["line"]), 1))
            painter.drawLine(QPointF(text_rect.left() + width + 10, line_y), QPointF(rect.right() - 6, line_y))
            painter.restore()
            return
        note = index.data(ROLE_NOTIFICATION) or {}
        unread = not note.get("read_at")
        color, label, _action, _page = category_style(note.get("category"), theme["accent"])
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        card = rect.adjusted(3, 3, -3, -3)
        base = _mix(theme["panel"], color, 0.07) if unread else QColor(theme["panel"])
        if selected:
            base = _mix(theme["panel"], theme["accent"], 0.16)
        elif hover:
            base = base.lighter(118)
        painter.setPen(QPen(QColor(theme["accent"]) if selected else QColor(theme["line"]), 1.2))
        painter.setBrush(base)
        painter.drawRoundedRect(card, 7, 7)
        if unread:                                    # a stripe in the category colour
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(QRectF(card.left(), card.top() + 6, 3.5, card.height() - 12), 1.5, 1.5)
        badge = QRectF(card.left() + 12, card.center().y() - 17, 34, 34)
        picture = self.avatar(note, 34) if self.avatar is not None else None
        if picture is not None and not picture.isNull():
            painter.drawPixmap(badge.topLeft(), picture)
            # the category on a small dot at the picture's corner
            dot = QRectF(badge.right() - 13, badge.bottom() - 13, 16, 16)
            painter.setPen(QPen(QColor(theme["panel"]), 2))
            painter.setBrush(QColor(color) if unread else _mix(color, theme["muted"], 0.4))
            painter.drawEllipse(dot)
            draw_category_icon(painter, note.get("category"), dot.adjusted(4, 4, -4, -4), QColor("#ffffff"))
        else:
            fill = QColor(color)
            fill.setAlphaF(0.18 if unread else 0.08)
            painter.setPen(QPen(QColor(color) if unread else _mix(color, theme["bg"], 0.45), 1.2))
            painter.setBrush(fill)
            painter.drawEllipse(badge)
            draw_category_icon(painter, note.get("category"), badge.adjusted(8, 8, -8, -8),
                               color if unread else _mix(color, theme["muted"], 0.4))
        left = badge.right() + 12
        right = card.right() - 12
        # time (and the unread dot) on the right of the first line
        time_font = _font(11.5, bold=unread)
        time_text = relative_time(note.get("created_at"))
        time_width = QFontMetricsF(time_font).horizontalAdvance(time_text)
        top = QRectF(left, card.top() + 9, right - left, 22)
        if unread:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme["accent"]))
            painter.drawEllipse(QPointF(right - 4, top.center().y()), 4, 4)
            right_text = right - 14
        else:
            right_text = right
        painter.setFont(time_font)
        painter.setPen(QColor(theme["accent"]) if unread else QColor(theme["muted"]))
        painter.drawText(QRectF(right_text - time_width, top.top(), time_width, top.height()),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, time_text)
        title_font = _font(13.5, bold=unread)
        painter.setFont(title_font)
        painter.setPen(QColor(theme["text"]) if unread else _mix(theme["text"], theme["muted"], 0.55))
        title_room = max(10.0, right_text - time_width - 10 - left)
        title = QFontMetricsF(title_font).elidedText(str(note.get("title") or "Notification"),
                                                    Qt.TextElideMode.ElideRight, title_room)
        painter.drawText(QRectF(left, top.top(), title_room, top.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        # second line: CATEGORY · preview
        second = QRectF(left, top.bottom() + 1, card.right() - 12 - left, 20)
        chip_font = _font(10.5, bold=True, spacing=0.8)
        chip_width = QFontMetricsF(chip_font).horizontalAdvance(label)
        painter.setFont(chip_font)
        painter.setPen(QColor(color) if unread else _mix(color, theme["muted"], 0.5))
        painter.drawText(QRectF(second.left(), second.top(), chip_width + 2, second.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
        preview = " ".join(str(note.get("body") or "").split())
        if preview:
            preview_font = _font(12)
            painter.setFont(preview_font)
            painter.setPen(QColor(theme["muted"]))
            start = second.left() + chip_width + 10
            room = max(10.0, second.right() - start)
            painter.drawText(QRectF(start, second.top(), room, second.height()),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             QFontMetricsF(preview_font).elidedText(preview, Qt.TextElideMode.ElideRight, room))
        painter.restore()

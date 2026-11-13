"""Small vector icons for arsenal items (drawn, no image files to ship).

``auto_icon(name)`` picks an icon from the item's name (Portuguese keywords,
matching the starter catalog); the GM can override it per item.
"""
from __future__ import annotations

import unicodedata

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap

ICON_CHOICES = (
    ("", "Auto (from name)"),
    ("gps", "Locator / GPS"),
    ("radio", "Radio / comms"),
    ("laptop", "Notebook"),
    ("mask", "Gas mask"),
    ("orb", "Energy / suppressor"),
    ("camera", "Camera"),
    ("pistol", "Firearm"),
    ("blade", "Blade"),
    ("armor", "Body armor"),
    ("flashlight", "Flashlight"),
    ("taser", "Shock weapon"),
    ("grenade", "Grenade"),
    ("kit", "Kit / box"),
)
ICON_KEYS = tuple(key for key, _label in ICON_CHOICES if key)

_KEYWORDS = (
    ("localizador", "gps"), ("gps", "gps"), ("positioning", "gps"),
    ("radio", "radio"), ("comunicacao", "radio"),
    ("notebook", "laptop"), ("laptop", "laptop"),
    ("mascara", "mask"), ("gas", "mask"),
    ("supressor", "orb"), ("energia", "orb"),
    ("camera", "camera"), ("dslr", "camera"),
    ("choque", "taser"), ("taser", "taser"),
    ("arma de fogo", "pistol"), ("calibre", "pistol"), ("pistola", "pistol"), ("rifle", "pistol"),
    ("arma branca", "blade"), ("faca", "blade"), ("espada", "blade"), ("lamina", "blade"),
    ("protecao", "armor"), ("colete", "armor"), ("armadura", "armor"),
    ("lanterna", "flashlight"),
    ("granada", "grenade"),
)


def _plain(text):
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    return text.lower()


def auto_icon(name):
    plain = _plain(name)
    for keyword, icon in _KEYWORDS:
        if keyword in plain:
            return icon
    return "kit"


def icon_for(item):
    chosen = str((item or {}).get("icon") or "").strip().lower()
    return chosen if chosen in ICON_KEYS else auto_icon((item or {}).get("name"))


def arsenal_icon(key, color, size=40, inactive=False):
    """A size x size pixmap: tinted tile + white line icon."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    tint = QColor(color)
    if inactive:
        tint = QColor("#5b6460")
    tile = QColor(tint)
    tile.setAlpha(46)
    painter.setPen(QPen(tint, 1.4))
    painter.setBrush(tile)
    painter.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), size * 0.18, size * 0.18)
    painter.translate(size / 2, size / 2)
    painter.scale(size / 40.0, size / 40.0)
    pen = QPen(QColor("#eef4ef") if not inactive else QColor("#9aa39e"), 2.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    _DRAW.get(key, _draw_kit)(painter, tint)
    painter.end()
    return pixmap


def _draw_gps(p, tint):
    path = QPainterPath()
    path.moveTo(0, 12)
    path.cubicTo(-12, -2, -10, -13, 0, -13)
    path.cubicTo(10, -13, 12, -2, 0, 12)
    p.drawPath(path)
    p.drawEllipse(QPointF(0, -4), 3.5, 3.5)


def _draw_radio(p, tint):
    p.drawRoundedRect(QRectF(-7, -6, 14, 18), 2, 2)
    p.drawLine(QPointF(4, -6), QPointF(6, -14))
    p.drawLine(QPointF(-3, 0), QPointF(3, 0))
    p.drawLine(QPointF(-3, 4), QPointF(3, 4))
    p.drawArc(QRectF(8, -14, 8, 8), -60 * 16, 120 * 16)


def _draw_laptop(p, tint):
    p.drawRoundedRect(QRectF(-10, -9, 20, 13), 1.5, 1.5)
    p.drawLine(QPointF(-13, 8), QPointF(13, 8))
    p.drawLine(QPointF(-10, 4), QPointF(-13, 8))
    p.drawLine(QPointF(10, 4), QPointF(13, 8))
    p.drawText(QRectF(-10, -9, 20, 13), Qt.AlignmentFlag.AlignCenter, ">_")


def _draw_mask(p, tint):
    path = QPainterPath()
    path.moveTo(-11, -6)
    path.cubicTo(-11, -14, 11, -14, 11, -6)
    path.cubicTo(11, 4, 6, 9, 0, 9)
    path.cubicTo(-6, 9, -11, 4, -11, -6)
    p.drawPath(path)
    p.drawEllipse(QPointF(-5, -4), 3, 3)
    p.drawEllipse(QPointF(5, -4), 3, 3)
    p.drawEllipse(QPointF(0, 11), 4, 3)


def _draw_orb(p, tint):
    p.drawEllipse(QPointF(0, 0), 8, 8)
    for angle in range(0, 360, 60):
        p.save()
        p.rotate(angle)
        p.drawLine(QPointF(11, 0), QPointF(14, 0))
        p.restore()
    p.setBrush(QColor("#eef4ef"))
    p.drawEllipse(QPointF(0, 0), 2.5, 2.5)


def _draw_camera(p, tint):
    p.drawRoundedRect(QRectF(-13, -7, 26, 17), 2.5, 2.5)
    p.drawRect(QRectF(-5, -11, 9, 4))
    p.drawEllipse(QPointF(0, 1.5), 5.5, 5.5)


def _draw_pistol(p, tint):
    path = QPainterPath()
    path.moveTo(-13, -6)
    path.lineTo(12, -6)
    path.lineTo(12, -1)
    path.lineTo(-2, -1)
    path.lineTo(-4, 10)
    path.lineTo(-10, 10)
    path.lineTo(-8, -1)
    path.lineTo(-13, -1)
    path.closeSubpath()
    p.drawPath(path)
    p.drawArc(QRectF(-4, -2, 6, 7), 180 * 16, 180 * 16)


def _draw_blade(p, tint):
    path = QPainterPath()
    path.moveTo(-10, 10)
    path.lineTo(8, -8)
    path.lineTo(12, -12)
    path.lineTo(10, -6)
    path.lineTo(-7, 12)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(-12, 6), QPointF(-5, 13))


def _draw_armor(p, tint):
    path = QPainterPath()
    path.moveTo(0, -13)
    path.lineTo(11, -8)
    path.lineTo(10, 3)
    path.cubicTo(8, 9, 3, 12, 0, 13)
    path.cubicTo(-3, 12, -8, 9, -10, 3)
    path.lineTo(-11, -8)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(0, -8), QPointF(0, 8))


def _draw_flashlight(p, tint):
    p.drawRect(QRectF(-12, -3, 12, 6))
    path = QPainterPath()
    path.moveTo(0, -3)
    path.lineTo(5, -7)
    path.lineTo(5, 7)
    path.lineTo(0, 3)
    p.drawPath(path)
    for dy in (-6, 0, 6):
        p.drawLine(QPointF(8, dy * 0.8), QPointF(13, dy * 1.4))


def _draw_taser(p, tint):
    path = QPainterPath()
    path.moveTo(3, -13)
    path.lineTo(-7, 2)
    path.lineTo(0, 2)
    path.lineTo(-3, 13)
    path.lineTo(8, -3)
    path.lineTo(1, -3)
    path.closeSubpath()
    p.drawPath(path)


def _draw_grenade(p, tint):
    p.drawEllipse(QPointF(0, 3), 9, 10)
    p.drawRect(QRectF(-3.5, -11, 7, 5))
    p.drawArc(QRectF(2, -15, 9, 9), 90 * 16, 180 * 16)
    p.drawLine(QPointF(-6, 3), QPointF(6, 3))


def _draw_kit(p, tint):
    p.drawRoundedRect(QRectF(-12, -7, 24, 18), 2, 2)
    p.drawRect(QRectF(-5, -11, 10, 4))
    p.drawLine(QPointF(0, -1), QPointF(0, 7))
    p.drawLine(QPointF(-4, 3), QPointF(4, 3))


_DRAW = {
    "gps": _draw_gps, "radio": _draw_radio, "laptop": _draw_laptop, "mask": _draw_mask,
    "orb": _draw_orb, "camera": _draw_camera, "pistol": _draw_pistol, "blade": _draw_blade,
    "armor": _draw_armor, "flashlight": _draw_flashlight, "taser": _draw_taser,
    "grenade": _draw_grenade, "kit": _draw_kit,
}

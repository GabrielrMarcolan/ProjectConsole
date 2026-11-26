"""The TURN ORDER panel's cards (10.20.1): who acts, in what order, how they
are, and what the one acting has left this turn — easy to read at a glance.

Each pin is a painted card: a disc in its side's colour (initials), its
name, its initiative, a state tag and HP bar (when the viewer may see HP),
its conditions; the pin acting now is highlighted with a slow glow and its
turn's actions (⚔ standard, 👣 blocks), the next one says NEXT, the downed
ones are greyed out. When the turn passes, the new card flashes.
"""
from __future__ import annotations

import functools
import math

from PySide6.QtCore import QRectF, QSize, Qt, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

KIND_COLORS = {"PLAYER": "#2f7fe0", "ALLY": "#2fa866", "ENEMY": "#d03a3a"}
STATE_COLORS = {"INTACT": "#54f5a1", "HURT": "#ff9d45", "DEFEATED": "#8a948e"}
STATE_LABELS = {"INTACT": "OK", "HURT": "HURT", "DEFEATED": "DOWN"}


@functools.lru_cache(maxsize=None)     # 10.24.1: built once (every card made them on every paint)
def _font(size, bold=False):
    font = QFont("Segoe UI")
    font.setPixelSize(int(size))
    font.setBold(bold)
    return font


class TurnCard(QWidget):
    """One pin of the turn order."""

    BASE_HEIGHT = 46
    NOW_HEIGHT = 64

    def __init__(self, pin, accent="#54f5a1", current=False, upcoming=False, show_turn_line=True, parent=None):
        super().__init__(parent)
        self.pin = dict(pin)
        self.accent = QColor(accent)
        self.current = bool(current)
        self.upcoming = bool(upcoming)
        self.show_turn_line = show_turn_line
        self.glow = 0.0            # 0..1, the slow pulse of the pin acting now
        self.flash = 0.0           # 1 -> 0 when the turn just passed to it
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumHeight(self.height_hint())

    def height_hint(self):
        return self.NOW_HEIGHT if self.current and self.pin.get("actions") and self.show_turn_line \
            else self.BASE_HEIGHT

    def sizeHint(self):
        return QSize(220, self.height_hint())

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pin = self.pin
        state = str(pin.get("state") or "INTACT")
        down = state == "DEFEATED"
        kind = QColor(KIND_COLORS.get(pin.get("kind"), "#888888"))
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -2)
        # Background: the one acting glows in the theme's accent.
        path = QPainterPath()
        path.addRoundedRect(rect, 7, 7)
        if self.current:
            fill = QColor(self.accent)
            fill.setAlpha(int(38 + 30 * self.glow + 90 * self.flash))
            painter.fillPath(path, fill)
            border = QColor(self.accent)
            border.setAlpha(int(150 + 100 * self.glow))
            painter.setPen(QPen(border, 1.6))
            painter.drawPath(path)
        else:
            painter.fillPath(path, QColor(255, 255, 255, 10 if not down else 4))
        # The side's colour as a thin bar on the left.
        bar = QColor(kind if not down else QColor("#5a625d"))
        painter.fillRect(QRectF(rect.left(), rect.top() + 6, 3, rect.height() - 12), bar)
        # The disc with the initials.
        cx, cy, radius = rect.left() + 22, rect.top() + 22, 14
        painter.setOpacity(0.45 if down else 1.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(kind.darker(140))
        painter.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))
        painter.setPen(QPen(QColor(STATE_COLORS.get(state, "#cccccc")), 2.2,
                            Qt.PenStyle.DashLine if state == "HURT" else Qt.PenStyle.SolidLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))
        initials = "".join(part[0] for part in str(pin.get("name") or "?").split()[:2]).upper() or "?"
        painter.setPen(QColor("#ffffff"))
        painter.setFont(_font(11, True))
        painter.drawText(QRectF(cx - radius, cy - radius, radius * 2, radius * 2), Qt.AlignmentFlag.AlignCenter,
                         initials)
        # The initiative badge (right).
        if pin.get("awaiting_roll"):
            badge = "🎲 ?"
        elif pin.get("initiative") is not None:
            badge = f"⚡{pin['initiative']}"
        else:
            badge = ""
        right = rect.right() - 6
        if badge:
            painter.setFont(_font(10, True))
            width = QFontMetrics(painter.font()).horizontalAdvance(badge) + 10
            badge_rect = QRectF(right - width, rect.top() + 7, width, 17)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 22))
            painter.drawRoundedRect(badge_rect, 8, 8)
            painter.setPen(QColor("#e8f0ea"))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge)
            right = badge_rect.left() - 4
        # NOW / NEXT tag.
        tag = "▶ NOW" if self.current else ("NEXT" if self.upcoming else "")
        if tag:
            painter.setFont(_font(9, True))
            width = QFontMetrics(painter.font()).horizontalAdvance(tag) + 10
            tag_rect = QRectF(right - width, rect.top() + 8, width, 15)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.accent if self.current else QColor(255, 255, 255, 30))
            painter.drawRoundedRect(tag_rect, 7, 7)
            painter.setPen(QColor("#06110b") if self.current else QColor("#c9d4cc"))
            painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, tag)
            right = tag_rect.left() - 4
        # The name.
        left = cx + radius + 9
        painter.setFont(_font(12, True))
        painter.setPen(QColor("#8a948e") if down else QColor("#eef4ef"))
        name = QFontMetrics(painter.font()).elidedText(str(pin.get("name") or "?"), Qt.TextElideMode.ElideRight,
                                                       int(max(20, right - left)))
        painter.drawText(QRectF(left, rect.top() + 5, right - left, 18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        # Second line: state tag, HP bar (if known), conditions.
        line_y = rect.top() + 26
        painter.setFont(_font(9, True))
        state_text = STATE_LABELS.get(state, state) + (" · HIDDEN" if pin.get("hidden") else "")
        painter.setPen(QColor(STATE_COLORS.get(state, "#cccccc")))
        state_width = QFontMetrics(painter.font()).horizontalAdvance(state_text)
        painter.drawText(QRectF(left, line_y, state_width + 2, 14), Qt.AlignmentFlag.AlignVCenter, state_text)
        x = left + state_width + 8
        if pin.get("hp") is not None and pin.get("max_hp"):
            share = max(0.0, min(1.0, float(pin["hp"]) / max(1.0, float(pin["max_hp"]))))
            bar_rect = QRectF(x, line_y + 4, 46, 6)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 25))
            painter.drawRoundedRect(bar_rect, 3, 3)
            painter.setBrush(QColor("#54f5a1" if share > 0.5 else "#ffb36b" if share > 0.25 else "#ff5a4d"))
            painter.drawRoundedRect(QRectF(bar_rect.left(), bar_rect.top(), bar_rect.width() * share, 6), 3, 3)
            painter.setFont(_font(9))
            painter.setPen(QColor("#9fb3a6"))
            hp_text = f"{pin['hp']}/{pin['max_hp']}"
            painter.drawText(QRectF(bar_rect.right() + 4, line_y, 52, 14), Qt.AlignmentFlag.AlignVCenter, hp_text)
            x = bar_rect.right() + 6 + QFontMetrics(painter.font()).horizontalAdvance(hp_text) + 6
        conditions = [str(entry.get("name")) for entry in pin.get("conditions") or [] if isinstance(entry, dict)]
        if conditions:
            painter.setFont(_font(9))
            painter.setPen(QColor("#ffb36b"))
            text = QFontMetrics(painter.font()).elidedText(" · ".join(conditions), Qt.TextElideMode.ElideRight,
                                                           int(max(10, rect.right() - 6 - x)))
            painter.drawText(QRectF(x, line_y, rect.right() - 6 - x, 14), Qt.AlignmentFlag.AlignVCenter, text)
        # The one acting: what's left of its turn.
        actions = pin.get("actions")
        if self.current and actions and self.show_turn_line:
            painter.setFont(_font(9, True))
            standard = "⚔ ACTION READY" if actions.get("standard") else "⚔ ACTION USED"
            extra = sum(int(count) for count in (actions.get("extra") or {}).values())
            parts = [standard] + ([f"+{extra} EXTRA"] if extra else [])
            if pin.get("move_left") is not None:
                parts.append(f"👣 {pin['move_left']} BLOCKS" + (" · RAN" if actions.get("ran") else ""))
            painter.setPen(self.accent if actions.get("standard") else QColor("#9fb3a6"))
            painter.drawText(QRectF(left, rect.top() + 42, rect.right() - left - 6, 14),
                             Qt.AlignmentFlag.AlignVCenter, "  ·  ".join(parts))
        painter.end()


class TurnPulse:
    """The slow glow of the card acting now (one animation for the panel)."""

    def __init__(self, owner):
        self.cards = []
        self.animation = QVariantAnimation(owner)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.setDuration(2400)
        self.animation.setLoopCount(-1)
        self.animation.valueChanged.connect(self._tick)
        self.flash = QVariantAnimation(owner)
        self.flash.setStartValue(1.0)
        self.flash.setEndValue(0.0)
        self.flash.setDuration(900)
        self.flash.setEasingCurve(QEasingCurve(QEasingCurve.Type.OutCubic))
        self.flash.valueChanged.connect(self._flash)

    def track(self, cards, flash=False):
        self.cards = [card for card in cards if card.current]
        if self.cards and self.animation.state() != QVariantAnimation.State.Running:
            self.animation.start()
        elif not self.cards:
            self.animation.stop()
        if flash and self.cards:
            self.flash.stop()
            self.flash.start()

    def _tick(self, value):
        glow = 0.5 - 0.5 * math.cos(float(value) * math.tau)
        for card in list(self.cards):
            try:
                card.glow = glow
                if card.isVisible():      # 10.24.1: another page / minimized: no repaint 60 times a second
                    card.update()
            except RuntimeError:          # (a card the list already deleted)
                self.cards.remove(card)

    def _flash(self, value):
        for card in list(self.cards):
            try:
                card.flash = float(value)
                card.update()
            except RuntimeError:
                self.cards.remove(card)


__all__ = ["TurnCard", "TurnPulse"]

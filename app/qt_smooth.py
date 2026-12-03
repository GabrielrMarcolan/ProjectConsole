"""Smooth scrolling (10.18): the mouse wheel glides the lists, tables,
texts and pages instead of jumping a few lines at a time.

``SmoothScroller`` is an application-wide event filter. A wheel turn over
a scrollable widget animates its scroll bar to the new place; more turns
while it moves go further. Lists scroll by pixels (not whole rows). The
battle map and the MAP EDITOR keep their own wheel (zoom / pan), and a
touchpad (which already scrolls smoothly) is left alone.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QAbstractItemView, QAbstractScrollArea, QApplication, QGraphicsView

PIXELS_PER_NOTCH = 110       # one click of the wheel
DURATION_MS = 220


class SmoothScroller(QObject):
    enabled = True               # PREFERENCES > Smooth scrolling

    def __init__(self, parent=None):
        super().__init__(parent)
        self._animations = {}    # scroll bar -> (animation, target)

    @staticmethod
    def _area_of(obj):
        """The scroll area whose viewport ``obj`` is (None for anything else)."""
        parent = obj.parent() if isinstance(obj, QObject) else None
        if isinstance(parent, QAbstractScrollArea) and obj is parent.viewport():
            return parent
        return None

    def eventFilter(self, obj, event):
        # (every event of the app: the class checks come first, they are cheap; event.type()
        # makes a Python enum each time, 10.24.1)
        if not isinstance(event, QWheelEvent):
            if isinstance(obj, QAbstractItemView) and event.type() == QEvent.Type.Polish:
                # Lists by pixel, so a scroll can stop between two rows.
                obj.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
                obj.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
                obj.verticalScrollBar().setSingleStep(18)
            return False
        if not self.enabled:
            return False
        area = self._area_of(obj)
        if area is None or isinstance(area, QGraphicsView):
            return False                         # the battle map / MAP EDITOR: zoom and pan
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return False                         # Ctrl+wheel: zoom where a widget has it
        if not event.pixelDelta().isNull():
            return False                         # a touchpad: already smooth
        delta = event.angleDelta()
        sideways = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier) or (
            abs(delta.x()) > abs(delta.y()))
        notches = (delta.x() or delta.y()) / 120.0 if sideways else delta.y() / 120.0
        if not notches:
            return False
        bar = area.horizontalScrollBar() if sideways else area.verticalScrollBar()
        if bar is None or bar.maximum() <= bar.minimum():
            return False                         # nothing to scroll here: the page around scrolls
        running = self._animations.get(bar)
        start = running[1] if running and self._running(running[0]) else bar.value()
        lines = max(1, QApplication.wheelScrollLines())
        step = PIXELS_PER_NOTCH * lines / 3
        target = int(round(min(bar.maximum(), max(bar.minimum(), start - notches * step))))
        if target == bar.value() and (not running or running[1] == target):
            return False                         # at the end: let the page around scroll
        self._glide(bar, target)
        event.accept()
        return True

    @staticmethod
    def _running(animation):
        try:
            return animation.state() == QPropertyAnimation.State.Running
        except RuntimeError:                     # already deleted (it stopped)
            return False

    def _glide(self, bar, target):
        running = self._animations.get(bar)
        if running is not None and self._running(running[0]):
            running[0].stop()                    # (deleted by Qt once stopped)
        animation = QPropertyAnimation(bar, b"value", self)
        animation.setDuration(DURATION_MS)
        animation.setStartValue(bar.value())
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve(QEasingCurve.Type.OutCubic))
        animation.finished.connect(lambda bar=bar: self._animations.pop(bar, None))
        # (a list closed while it glided: its entry goes on the next wheel turn)
        for other in [key for key, (anim, _t) in self._animations.items() if not self._running(anim)]:
            self._animations.pop(other, None)
        self._animations[bar] = (animation, target)
        # 10.24.1: deleted once it ends (or is replaced). Each wheel turn used to leave its
        # animation alive for good (300 turns: 300 objects; the app grew the more you scrolled).
        animation.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)


def install(app):
    """One scroller for the whole app (kept on the application)."""
    scroller = getattr(app, "_lsh_smooth_scroller", None)
    if scroller is None:
        scroller = SmoothScroller(app)
        app.installEventFilter(scroller)
        app._lsh_smooth_scroller = scroller
    return scroller


__all__ = ["SmoothScroller", "install"]

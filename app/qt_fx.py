"""Battle map animations (10.18): attacks fly from the attacker to the
target, hits shake the pin and float their damage, reactions, conditions,
perks, turns, rolls, defeats, moves and doors all get a short effect.

``BoardFx`` lives on a ``BattleBoard``. The server sends the battle's
recent events (``session["fx"]``: only safe kinds and fields); each new one
is played once, in order. Moves and doors come from comparing two states.
Every effect item is tagged ``FX_TAG`` so a board rebuild keeps it.
"""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QObject, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QBrush, QColor, QFont, QPainterPath, QPen
from PySide6.QtWidgets import (
    QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsPathItem, QGraphicsRectItem, QGraphicsSimpleTextItem,
)

FX_TAG = "fx"
FX_Z = 30
DAMAGE_COLOR = "#ff5a4d"
HEAL_COLOR = "#5dff9a"
POISON_COLOR = "#b6ff4d"
CONDITION_COLOR = "#ffb36b"
GOLD = "#ffd54a"
CYAN = "#6fd6ff"
MAX_NEW_EVENTS = 10          # a long backlog (an app that was closed) plays only its end
STEP_MS = 230                # between two events of the same update
REACTIONS = {"ESQUIVA": "💨 ESQUIVA", "BLOQUEIO": "🛡 BLOQUEIO", "CONTRA-ATAQUE": "🔁 CONTRA", "NENHUMA": ""}


def _ease(curve=QEasingCurve.Type.OutCubic):
    return QEasingCurve(curve)


class BoardFx(QObject):
    """The animations of one battle board."""

    enabled = True               # PREFERENCES > Battle map animations (every board)

    def __init__(self, board):
        super().__init__(board)
        self.board = board
        self._animations = set()
        self._last_id = None
        self._session = None
        self._floats = {}         # pin id -> floating texts on it right now (they stack)
        self.rng = random.Random()

    # ------------------------------------------------------------ helpers
    def _scene(self):
        return self.board.scene()

    def _add(self, item, z=FX_Z):
        item.setData(0, FX_TAG)
        item.setZValue(z)
        item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self._scene().addItem(item)
        return item

    @staticmethod
    def _drop(item):
        scene = item.scene()
        if scene is not None:
            scene.removeItem(item)

    def _animate(self, duration, step, done=None, delay=0, curve=QEasingCurve.Type.OutCubic):
        """Run ``step(t)`` with t going 0 -> 1 over ``duration`` ms."""
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(max(1, int(duration)))
        animation.setEasingCurve(_ease(curve))

        def tick(value):
            try:
                step(float(value))
            except RuntimeError:        # an item the board already deleted
                animation.stop()

        def finished():
            self._animations.discard(animation)
            if done is not None:
                try:
                    done()
                except RuntimeError:
                    pass

        def stopped(state, _old):
            # 10.24.1: gone once it stops (ended, stopped, or its item deleted). A finished one used to
            # stay a child of the board's fx for good, with its pins and shapes: every attack / move
            # of a long battle added some (a slower and slower, ever bigger app).
            if state == QAbstractAnimation.State.Stopped:
                self._animations.discard(animation)
                try:
                    animation.deleteLater()
                except RuntimeError:     # stopped by its own deletion (the board closed mid-animation)
                    pass

        def begin():
            if animation in self._animations:          # (not stopped meanwhile: see stop)
                animation.start()

        animation.valueChanged.connect(tick)
        animation.finished.connect(finished)
        animation.stateChanged.connect(stopped)
        self._animations.add(animation)
        if delay > 0:
            QTimer.singleShot(int(delay), self, begin)
        else:
            animation.start()
        return animation

    def stop(self):
        for animation in list(self._animations):
            try:
                animation.stop()
                animation.deleteLater()      # (one still waiting for its delay never started: no stateChanged)
            except RuntimeError:             # already deleted with the board
                pass
        self._animations.clear()
        self._floats.clear()

    def _token(self, name):
        """The token of the pin called ``name`` (None when it isn't drawn)."""
        if not name:
            return None
        for pin in self.board.pins:
            if pin.get("name") == name and pin["id"] in self.board.tokens:
                return self.board.tokens[pin["id"]]
        return None

    # ------------------------------------------------------------ effects
    def projectile(self, start, end, color, then=None, delay=0):
        """A glowing shot from ``start`` to ``end`` (scene points), a fading trail."""
        distance = math.hypot(end.x() - start.x(), end.y() - start.y())
        duration = min(520, 140 + distance * 0.9)
        glow = QColor(color)
        glow.setAlpha(90)
        shot = self._add(QGraphicsEllipseItem(-6, -6, 12, 12), FX_Z + 2)
        shot.setBrush(QColor(color).lighter(140))
        shot.setPen(QPen(glow, 6))
        shot.setPos(start)
        shot.setVisible(False)
        trail = self._add(QGraphicsLineItem(), FX_Z + 1)
        trail_pen = QPen(QColor(color), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        trail.setPen(trail_pen)
        trail.setVisible(False)

        def step(t):
            shot.setVisible(True)
            trail.setVisible(True)
            here = QPointF(start.x() + (end.x() - start.x()) * t, start.y() + (end.y() - start.y()) * t)
            shot.setPos(here)
            back = max(0.0, t - 0.35)
            tail = QPointF(start.x() + (end.x() - start.x()) * back, start.y() + (end.y() - start.y()) * back)
            trail.setLine(tail.x(), tail.y(), here.x(), here.y())
            trail.setOpacity(0.8)

        def landed():
            self._drop(shot)
            self._drop(trail)
            if then is not None:
                then()

        self._animate(duration, step, landed, delay, QEasingCurve.Type.InQuad)

    def slash(self, point, color, then=None, delay=0):
        """A melee hit: two quick crossing slashes on the target."""
        items = []
        for angle in (-35, 35):
            path = QPainterPath()
            path.moveTo(-16, 0)
            path.quadTo(0, -7, 16, 0)
            item = self._add(QGraphicsPathItem(path), FX_Z + 2)
            item.setPen(QPen(QColor(color).lighter(150), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            item.setRotation(angle)
            item.setPos(point)
            item.setScale(0.2)
            item.setVisible(False)
            items.append(item)

        def step(t):
            for index, item in enumerate(items):
                local = max(0.0, min(1.0, t * 2 - index * 0.5))
                item.setVisible(local > 0)
                item.setScale(0.3 + local * 1.1)
                item.setOpacity(1.0 - max(0.0, local - 0.6) / 0.4)

        def done():
            for item in items:
                self._drop(item)
            if then is not None:
                then()

        self._animate(300, step, done, delay)

    def burst(self, point, color, size=30, sparks=7, delay=0):
        """An impact: an expanding ring and a few sparks."""
        ring = self._add(QGraphicsEllipseItem(-1, -1, 2, 2), FX_Z + 1)
        ring.setPen(QPen(QColor(color), 3))
        ring.setBrush(Qt.BrushStyle.NoBrush)
        ring.setPos(point)
        ring.setVisible(False)
        dots = []
        for index in range(sparks):
            angle = (index / max(1, sparks)) * math.tau + self.rng.uniform(-0.3, 0.3)
            dot = self._add(QGraphicsEllipseItem(-2.2, -2.2, 4.4, 4.4), FX_Z + 1)
            dot.setBrush(QColor(color).lighter(130))
            dot.setPen(Qt.PenStyle.NoPen)
            dot.setPos(point)
            dot.setVisible(False)
            dots.append((dot, math.cos(angle), math.sin(angle), self.rng.uniform(0.7, 1.2)))

        def step(t):
            radius = 4 + size * t
            ring.setVisible(True)
            ring.setRect(-radius, -radius, radius * 2, radius * 2)
            ring.setOpacity(1.0 - t)
            for dot, dx, dy, speed in dots:
                dot.setVisible(True)
                dot.setPos(point.x() + dx * size * 0.9 * t * speed, point.y() + dy * size * 0.9 * t * speed)
                dot.setOpacity(1.0 - t)

        def done():
            self._drop(ring)
            for dot, *_rest in dots:
                self._drop(dot)

        self._animate(420, step, done, delay)

    def pulse(self, point, color, rings=1, size=26, delay=0):
        """Rings growing out of a pin (its turn, an attack coming, a perk)."""
        for index in range(rings):
            ring = self._add(QGraphicsEllipseItem(-1, -1, 2, 2), FX_Z)
            ring.setPen(QPen(QColor(color), 2.6))
            ring.setBrush(Qt.BrushStyle.NoBrush)
            ring.setPos(point)
            ring.setVisible(False)

            def step(t, ring=ring):
                radius = 18 + size * t
                ring.setVisible(True)
                ring.setRect(-radius, -radius, radius * 2, radius * 2)
                ring.setOpacity(0.9 * (1.0 - t))

            self._animate(650, step, lambda ring=ring: self._drop(ring), delay + index * 220)

    def float_text(self, token_or_point, text, color, size=11, delay=0):
        """Text rising from a pin and fading (damage, a reaction, a condition)."""
        if not text:
            return
        key = None
        if hasattr(token_or_point, "pin"):
            key = token_or_point.pin.get("id")
            point = token_or_point.pos()
        else:
            point = token_or_point
        stack = self._floats.get(key, 0) if key is not None else 0
        if key is not None:
            self._floats[key] = stack + 1
        item = self._add(QGraphicsSimpleTextItem(str(text)), FX_Z + 3)
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(int(size + 3))
        item.setFont(font)
        item.setBrush(QBrush(QColor(color)))
        item.setPen(QPen(QColor(0, 0, 0, 220), 0.9))
        width = item.boundingRect().width()
        base = QPointF(point.x() - width / 2, point.y() - 34 - stack * 15)
        item.setPos(base)
        item.setVisible(False)

        def step(t):
            item.setVisible(True)
            item.setPos(base.x(), base.y() - 26 * t)
            item.setOpacity(1.0 if t < 0.6 else 1.0 - (t - 0.6) / 0.4)
            pop = 1.0 + 0.25 * max(0.0, 1.0 - t * 6)
            item.setScale(pop)

        def done():
            self._drop(item)
            if key is not None:
                self._floats[key] = max(0, self._floats.get(key, 1) - 1)

        self._animate(1300, step, done, delay, QEasingCurve.Type.OutQuad)

    def shake(self, token, delay=0):
        """A pin that was hit wobbles for a moment."""
        base = token.pos()

        def step(t):
            if token.scene() is None:
                return
            amount = 4.5 * (1.0 - t)
            token.setPos(base.x() + math.sin(t * math.pi * 7) * amount, base.y())

        def done():
            if token.scene() is not None:
                token.setPos(base)

        self._animate(320, step, done, delay, QEasingCurve.Type.Linear)

    def slide(self, token, start, end):
        """A pin that moved glides from its old cell to the new one."""
        token.setPos(start)

        def step(t):
            if token.scene() is not None:
                token.setPos(start.x() + (end.x() - start.x()) * t, start.y() + (end.y() - start.y()) * t)

        def done():
            if token.scene() is not None:
                token.setPos(end)

        self._animate(min(650, 220 + 40 * math.hypot(end.x() - start.x(), end.y() - start.y()) / 48),
                      step, done, 0, QEasingCurve.Type.InOutCubic)

    def flash_cell(self, x, y, color, cell=48.0):
        item = self._add(QGraphicsRectItem(QRectF(x * cell, y * cell, cell, cell)), FX_Z - 2)
        item.setBrush(QColor(color))
        item.setPen(Qt.PenStyle.NoPen)

        def step(t):
            item.setOpacity(0.75 * (1.0 - t))

        self._animate(600, step, lambda: self._drop(item))

    def sparkle(self, point, color=GOLD, delay=0):
        """A perk: little stars rising around the pin."""
        stars = []
        for _index in range(9):
            star = self._add(QGraphicsSimpleTextItem("✦"), FX_Z + 2)
            font = QFont("Segoe UI")
            font.setPixelSize(self.rng.randint(9, 15))
            star.setFont(font)
            star.setBrush(QColor(color))
            start = QPointF(point.x() + self.rng.uniform(-20, 16), point.y() + self.rng.uniform(-6, 14))
            star.setPos(start)
            star.setVisible(False)
            stars.append((star, start, self.rng.uniform(18, 40)))

        def step(t):
            for star, start, rise in stars:
                star.setVisible(True)
                star.setPos(start.x(), start.y() - rise * t)
                star.setOpacity(1.0 - t)

        def done():
            for star, *_rest in stars:
                self._drop(star)

        self._animate(900, step, done, delay)

    # ------------------------------------------------------------ the events
    def play(self, session_id, events):
        """New events of this battle (``session["fx"]``) are played once."""
        events = [event for event in events or [] if isinstance(event, dict) and isinstance(event.get("id"), int)]
        newest = max((event["id"] for event in events), default=None)
        if session_id != self._session or self._last_id is None:
            # A battle just opened: what already happened isn't played again.
            self._session = session_id
            self._last_id = newest if newest is not None else 0
            return
        fresh = [event for event in events if event["id"] > self._last_id]
        if newest is not None:
            self._last_id = max(self._last_id, newest)
        if not self.enabled or not fresh:
            return
        for index, event in enumerate(fresh[-MAX_NEW_EVENTS:]):
            try:
                self._play_one(event, index * STEP_MS)
            except RuntimeError:
                pass

    def _play_one(self, event, delay):
        kind = event.get("kind")
        token = self._token(event.get("name"))
        if kind == "DAMAGE":
            self._damage(event, delay)
        elif token is None:
            return
        elif kind == "REACTION":
            label = REACTIONS.get(str(event.get("reaction") or "").upper(), str(event.get("reaction") or ""))
            if label:
                self.float_text(token, label + (" ✓" if event.get("won") else " ✗"),
                                CYAN if event.get("won") else "#c9d4cc", 10, delay)
                if str(event.get("reaction")).upper() == "BLOQUEIO":
                    self.pulse(token.pos(), CYAN, 1, 12, delay)
        elif kind == "REACT":
            target = self._token(event.get("target"))
            if target is not None:
                self.pulse(target.pos(), DAMAGE_COLOR, 2, 22, delay)
                self.float_text(target, "⚔ !", DAMAGE_COLOR, 12, delay)
        elif kind == "CONDITION":
            name = str(event.get("condition") or "")
            color = POISON_COLOR if name == "ENVENENADO" else CONDITION_COLOR
            self.float_text(token, name, color, 10, delay)
            self.pulse(token.pos(), color, 1, 14, delay)
        elif kind == "CONDITION_TICK":
            amount = int(event.get("total") or 0)
            healing = str(event.get("efeito") or "") == "CURA"
            color = HEAL_COLOR if healing else (POISON_COLOR if event.get("condition") == "ENVENENADO"
                                                else DAMAGE_COLOR)
            if amount:
                self.float_text(token, f"{'+' if healing else '-'}{amount}", color, 12, delay)
                if not healing:
                    self.shake(token, delay)
        elif kind == "DEFEATED":
            self.burst(token.pos(), "#ff2d2d", 44, 12, delay)
            self.float_text(token, "💀 DOWN", "#ff6b6b", 12, delay)
        elif kind == "PERK":
            self.sparkle(token.pos(), GOLD, delay)
            self.float_text(token, f"✨ {event.get('perk') or 'PERK'}", GOLD, 10, delay)
        elif kind == "TURN":
            self.pulse(token.pos(), self.board.accent.name(), 2, 30, delay)
        elif kind == "INITIATIVE":
            self.float_text(token, f"🎲 {event.get('roll')}", "#e8f0ea", 11, delay)
        elif kind == "SAVE":
            self.float_text(token, "SAVE ✓" if event.get("passed") else "SAVE ✗",
                            HEAL_COLOR if event.get("passed") else "#c9d4cc", 10, delay)

    def _damage(self, event, delay):
        attacker = self._token(event.get("name"))
        target = self._token(event.get("target"))
        if target is None:
            return
        try:
            total = int(event.get("total") or 0)
        except (TypeError, ValueError):
            total = 0
        healing = total < 0
        color = HEAL_COLOR if healing else DAMAGE_COLOR

        def impact():
            if healing:
                self.pulse(target.pos(), HEAL_COLOR, 1, 16)
                self.float_text(target, f"+{-total}", HEAL_COLOR, 13)
            elif total > 0:
                self.burst(target.pos(), color)
                self.shake(target)
                self.float_text(target, f"-{total}", color, 14)
            else:
                self.float_text(target, "0", "#c9d4cc", 12)

        if attacker is None or attacker is target:
            QTimer.singleShot(int(delay), self, impact)
            return
        start, end = attacker.pos(), target.pos()
        close = math.hypot(end.x() - start.x(), end.y() - start.y()) <= 48 * 1.5
        if close and not healing:
            self.slash(end, color, impact, delay)              # next to it: a melee hit
        else:
            self.projectile(start, end, color, impact, delay)

    # ------------------------------------------------------------ state changes
    def changed(self, old_pins, old_tiles, cell=48.0):
        """After a rebuild: pins that moved glide, doors that opened / closed flash."""
        if not self.enabled:
            return
        before = {pin["id"]: (int(pin["grid_x"]), int(pin["grid_y"])) for pin in old_pins or []
                  if "grid_x" in pin and "grid_y" in pin}
        for pin_id, token in self.board.tokens.items():
            old = before.get(pin_id)
            now = (int(token.pin["grid_x"]), int(token.pin["grid_y"]))
            if old is not None and old != now:
                start = QPointF(old[0] * cell + cell / 2, old[1] * cell + cell / 2)
                self.slide(token, start, token.pos())
        for key, tile in self.board.tiles.items():
            was = (old_tiles or {}).get(key)
            if tile in ("DOOR", "DOOR_OPEN") and was != tile:
                x, y = (int(part) for part in key.split(","))
                self.flash_cell(x, y, "#ffcf7a")


__all__ = ["BoardFx", "FX_TAG"]

"""Profile pictures (PREFERENCES), drawn round like WhatsApp: in the
messenger (contacts, chat header, group messages), on message notifications
and in the "new message" pop-up.

Someone without a picture gets their initials on a colour picked from their
name (always the same colour for the same name).

``AvatarCache`` keeps what the server sent ({user_id: version, picture}); the
database worker may ``absorb()`` into it, and the round pixmaps are only made
on the GUI thread, when asked for.
"""
from __future__ import annotations

import base64
import threading

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget,
)

PICTURE_SIZE = 160                    # what is stored: a 160x160 square
PICTURE_MAX_BYTES = 200 * 1024        # (the server's AVATAR_MAX_BYTES)

_PALETTE = ("#2f9e6f", "#3d7fd6", "#a463d6", "#d6604d", "#d69a2f", "#2f9fb3", "#c2477f", "#6f8f2f",
            "#5b6ee1", "#b8792f")


def initials(name):
    words = [word for word in str(name or "").replace("_", " ").replace(".", " ").split() if word]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[-1][0]).upper()


def name_color(name):
    text = str(name or "?").casefold()
    total = 0
    for char in text:
        total = (total * 31 + ord(char)) & 0xFFFFFFFF
    return _PALETTE[total % len(_PALETTE)]


def round_avatar(image, name, size, ring=None):
    """A ``size`` px round pixmap: the picture (QImage / QPixmap, cropped to
    a circle) or the initials on their colour. ``ring``: an outline colour."""
    size = max(8, int(size))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    circle = QRectF(0.5, 0.5, size - 1.0, size - 1.0)
    path = QPainterPath()
    path.addEllipse(circle)
    if image is not None and not image.isNull():
        source = image.toImage() if isinstance(image, QPixmap) else image
        side = min(source.width(), source.height())
        square = source.copy((source.width() - side) // 2, (source.height() - side) // 2, side, side)
        scaled = square.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
        painter.setClipPath(path)
        painter.drawImage(0, 0, scaled)
        painter.setClipping(False)
    else:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(name_color(name)))
        painter.drawEllipse(circle)
        font = QFont()
        font.setBold(True)
        font.setPixelSize(max(6, round(size * 0.38)))
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, initials(name))
    if ring:
        painter.setPen(QPen(QColor(ring), max(1.0, size / 28)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(circle.adjusted(0.5, 0.5, -0.5, -0.5))
    painter.end()
    return pixmap


def prepare_picture(image):
    """A picked image -> the base64 that is stored: the centre square,
    160x160, JPEG (PNG when it has transparency), under the size limit.
    Raises ValueError for an image Qt can't read."""
    if image is None or image.isNull():
        raise ValueError("That file is not a picture LSH can read (PNG, JPEG, BMP, GIF, WEBP).")
    side = min(image.width(), image.height())
    square = image.copy((image.width() - side) // 2, (image.height() - side) // 2, side, side)
    square = square.scaled(PICTURE_SIZE, PICTURE_SIZE, Qt.AspectRatioMode.IgnoreAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    attempts = [("PNG", -1)] if square.hasAlphaChannel() else []
    attempts += [("JPEG", 88), ("JPEG", 75), ("JPEG", 60)]
    for fmt, quality in attempts:
        picture = square
        if fmt == "JPEG" and picture.hasAlphaChannel():
            flat = QImage(picture.size(), QImage.Format.Format_RGB32)
            flat.fill(QColor("#101512"))
            painter = QPainter(flat)
            painter.drawImage(0, 0, picture)
            painter.end()
            picture = flat
        payload = QByteArray()
        buffer = QBuffer(payload)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        picture.save(buffer, fmt, quality)
        buffer.close()
        data = bytes(payload)
        if data and len(data) <= PICTURE_MAX_BYTES:
            return base64.b64encode(data).decode("ascii")
    raise ValueError("That picture is too big even after shrinking it.")


class CropView(QWidget):
    """The picture under a round window (like Discord): drag to move it,
    the wheel / the slider zooms. ``crop()`` -> the square inside the circle."""

    changed = Signal()
    SIDE = 300
    MAX_ZOOM = 5.0

    def __init__(self, image, parent=None):
        super().__init__(parent)
        self.image = image
        self.setFixedSize(self.SIDE, self.SIDE)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.zoom = 1.0
        self.center = QPointF(image.width() / 2, image.height() / 2)
        self._drag = None

    def _scale(self):
        base = max(self.SIDE / max(1, self.image.width()), self.SIDE / max(1, self.image.height()))
        return base * self.zoom

    def _clamp(self):
        half = self.SIDE / (2 * self._scale())
        x = min(max(self.center.x(), half), self.image.width() - half)
        y = min(max(self.center.y(), half), self.image.height() - half)
        self.center = QPointF(x, y)

    def set_zoom(self, zoom):
        self.zoom = max(1.0, min(self.MAX_ZOOM, float(zoom)))
        self._clamp()
        self.update()
        self.changed.emit()

    def crop(self):
        """The square seen inside the circle (in the picture's own pixels)."""
        side = self.SIDE / self._scale()
        left, top = self.center.x() - side / 2, self.center.y() - side / 2
        return self.image.copy(round(left), round(top), max(1, round(side)), max(1, round(side)))

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#05080a"))
        scale = self._scale()
        painter.save()
        painter.translate(self.SIDE / 2, self.SIDE / 2)
        painter.scale(scale, scale)
        painter.translate(-self.center.x(), -self.center.y())
        painter.drawImage(0, 0, self.image)
        painter.restore()
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        circle = QPainterPath()
        circle.addEllipse(QRectF(4, 4, self.SIDE - 8, self.SIDE - 8))
        painter.fillPath(outside.subtracted(circle), QColor(0, 0, 0, 160))
        painter.setPen(QPen(QColor("#54f5a1"), 2))
        painter.drawEllipse(QRectF(4, 4, self.SIDE - 8, self.SIDE - 8))
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._drag is None:
            return
        delta = event.position() - self._drag
        self._drag = event.position()
        scale = self._scale()
        self.center = QPointF(self.center.x() - delta.x() / scale, self.center.y() - delta.y() / scale)
        self._clamp()
        self.update()
        self.changed.emit()

    def mouseReleaseEvent(self, _event):
        self._drag = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120
        self.set_zoom(self.zoom * (1.12 ** steps))


class CropDialog(QDialog):
    """Fit a new profile picture before saving it: move and zoom it under
    the circle (like Discord). ``picture()`` -> the cropped QImage."""

    def __init__(self, image, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Profile picture")
        layout = QVBoxLayout(self)
        hint = QLabel("Drag the picture to move it; the wheel or the slider zooms. What is inside the circle "
                      "is your picture.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.view = CropView(image, self)
        layout.addWidget(self.view, 0, Qt.AlignmentFlag.AlignHCenter)
        row = QHBoxLayout()
        row.addWidget(QLabel("ZOOM"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(100, int(CropView.MAX_ZOOM * 100))
        self.slider.valueChanged.connect(lambda value: self.view.set_zoom(value / 100))
        self.view.changed.connect(lambda: self._sync_slider())
        row.addWidget(self.slider, 1)
        self.preview = QLabel()
        self.preview.setFixedSize(56, 56)
        row.addWidget(self.preview)
        layout.addLayout(row)
        self.view.changed.connect(self._show_preview)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._show_preview()

    def _sync_slider(self):
        self.slider.blockSignals(True)
        self.slider.setValue(round(self.view.zoom * 100))
        self.slider.blockSignals(False)

    def _show_preview(self):
        self.preview.setPixmap(round_avatar(self.view.crop(), "", 56))

    def picture(self):
        return self.view.crop()


class AvatarCache:
    """The pictures the server sent: {user_id: (version, base64)}. Safe to
    ``absorb()`` from the database worker; ``pixmap()`` on the GUI thread."""

    def __init__(self):
        self._lock = threading.Lock()
        self._raw = {}                    # user_id -> (version, image_b64)
        self._images = {}                 # (user_id, version) -> QImage or None
        self._rendered = {}               # (user_id, version, size, name, ring) -> QPixmap
        self.generation = 0               # goes up whenever a picture changed

    def known(self):
        with self._lock:
            return {uid: version for uid, (version, _data) in self._raw.items()}

    def has(self, user_id):
        with self._lock:
            return user_id is not None and int(user_id) in self._raw

    def absorb(self, pictures):
        """``OperationService.profile_pictures()`` -> the cache. Returns True
        when anything changed."""
        changed = False
        with self._lock:
            for uid, entry in (pictures or {}).items():
                try:
                    uid, version = int(uid), int((entry or {}).get("version") or 0)
                except (TypeError, ValueError, AttributeError):
                    continue
                data = str((entry or {}).get("image_b64") or "")
                if self._raw.get(uid) != (version, data):
                    self._raw[uid] = (version, data)
                    changed = True
                    # (the old version's decoded picture would stay forever)
                    for key in [key for key in self._images if key[0] == uid and key[1] != version]:
                        self._images.pop(key, None)
            if changed:
                self.generation += 1
        return changed

    def put(self, user_id, version, image_b64):
        return self.absorb({int(user_id): {"version": version, "image_b64": image_b64}})

    def image(self, user_id):
        """The decoded picture (QImage) or None (no picture / not loaded)."""
        if user_id is None:
            return None
        with self._lock:
            version, data = self._raw.get(int(user_id), (0, ""))
            key = (int(user_id), version)
            if key in self._images:
                return self._images[key]
        image = None
        if data:
            try:
                image = QImage.fromData(base64.b64decode(data))
            except (ValueError, TypeError):
                image = None
            if image is not None and image.isNull():
                image = None
        with self._lock:                    # (absorb() prunes this dict from the worker thread)
            self._images[key] = image
        return image

    def pixmap(self, user_id, name, size, ring=None, dpr=1.0):
        """``size`` logical px, sharp on a scaled (HiDPI) screen too."""
        with self._lock:
            version = self._raw.get(int(user_id), (0, ""))[0] if user_id is not None else 0
        dpr = max(1.0, float(dpr or 1.0))
        key = (user_id, version, int(size), str(name or ""), ring, round(dpr, 2))
        cached = self._rendered.get(key)
        if cached is None:
            if len(self._rendered) > 600:
                self._rendered.clear()
            cached = round_avatar(self.image(user_id), name, round(int(size) * dpr), ring)
            cached.setDevicePixelRatio(dpr)
            self._rendered[key] = cached
        return cached


class MessageToast(QFrame):
    """The "new message" pop-up in the window's bottom-right corner (like
    WhatsApp): the sender's picture, their name and the message. Click it
    to open the MESSENGER; it hides by itself after a few seconds."""

    clicked = Signal()
    SHOW_MS = 6000

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("messageToast")
        self.setStyleSheet(
            "QFrame#messageToast { background: rgba(8, 14, 12, 242); border: 1px solid rgba(84, 245, 161, 150);"
            " border-radius: 10px; }"
            " QLabel { background: transparent; border: 0; }"
            " QLabel#toastTitle { color: #eef4ef; font-weight: 700; }"
            " QLabel#toastBody { color: #b9c9be; }"
            " QLabel#toastHint { color: #6f8a7a; font-size: 8pt; }")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 10, 12, 10)
        layout.setSpacing(10)
        self.picture = QLabel()
        self.picture.setFixedSize(46, 46)
        layout.addWidget(self.picture, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = QLabel()
        self.title.setObjectName("toastTitle")
        self.title.setTextFormat(Qt.TextFormat.PlainText)        # names come from players
        self.body = QLabel()
        self.body.setObjectName("toastBody")
        self.body.setTextFormat(Qt.TextFormat.PlainText)
        self.body.setWordWrap(True)
        self.hint = QLabel("click to open MESSENGER")
        self.hint.setObjectName("toastHint")
        text.addWidget(self.title)
        text.addWidget(self.body)
        text.addWidget(self.hint)
        layout.addLayout(text, 1)
        self.setFixedWidth(330)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, pixmap, title, body):
        self.picture.setPixmap(pixmap)
        self.title.setText(str(title or "New message")[:80])
        preview = " ".join(str(body or "").split())
        self.body.setText(preview[:140] + ("…" if len(preview) > 140 else ""))
        self.adjustSize()
        self.place()
        self.show()
        self.raise_()
        self._timer.start(self.SHOW_MS)

    def place(self):
        parent = self.parentWidget()
        if parent is None:
            return
        margin = 22
        self.move(max(0, parent.width() - self.width() - margin),
                  max(0, parent.height() - self.height() - margin - 26))      # above the status bar

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.hide()
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


__all__ = ["AvatarCache", "CropDialog", "CropView", "MessageToast", "PICTURE_SIZE", "initials", "name_color", "prepare_picture",
           "round_avatar"]

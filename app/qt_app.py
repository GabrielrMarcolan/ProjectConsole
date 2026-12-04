"""PySide6 desktop interface using the existing database and operation services."""
from __future__ import annotations

import base64
import html
import json
import math
import sys
import random
import re
from pathlib import Path
import textwrap
import threading
import time
from collections import Counter

from PySide6.QtCore import (
    QEasingCurve, QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer,
    QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QIcon, QKeySequence, QShortcut, QMouseEvent, QMoveEvent, QResizeEvent, QShowEvent,
    QColor, QFont, QFontMetrics, QFontMetricsF, QImage, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap,
    QRadialGradient, QRegion,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractScrollArea,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGraphicsEffect,
    QHBoxLayout,
    QHeaderView,
    QColorDialog,
    QInputDialog,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QCompleter,
    QMenu,
    QProgressDialog,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QTabWidget,
    QSpinBox,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTabBar,
    QTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from datetime import datetime

try:
    from .database import CLEARANCES, CREDIT_GRADES, DIVISIONS, DOC_TYPES, USER_RANKS, is_admin_role
    from .operations import MAP_HEIGHT, MAP_WIDTH, MAX_ATTACHMENT_BYTES, REACTIONS, OperationService, OWNERS, SETTING_LABELS, setting_range
    from .map_rules import MANUAL_RECON_REASONS, announce_capture, map_actions_for
    from .template_samples import ALL_FIELDS_TEST_NAME, all_fields_test_template
    from .postgres_connection import (
        LIVE_HOST, default_connection_settings, load_app_preferences, save_app_preferences,
        save_remembered_login, saved_connection_settings, saved_password,
    )
    from .crt_sounds import CRTSounds
    from .migrations import suggested_arsenal_price
    from .research import TIER_LABELS, ResearchService
    from . import easter_eggs
    from .qt_icons import ICON_CHOICES, arsenal_icon, auto_icon, icon_for
    from .battle import (
        ATTRIBUTE_BUTTONS, CONDITION_PRESETS, BattleService, clean_condition_config, condition_summary,
        players_view,
    )
    from .fichas import ATTRIBUTE_LABELS, ATTRIBUTES, SheetService, attack_text, clean_attack, on_hit_text
    from .inventory import KIND_LABELS, KINDS, InventoryService, spec_text as item_spec_text
    from . import channel, db_registry, systems, updater
    from .perks import AUTO, PEDIDO, battle_mode, is_applied, needs_choice, perk_of, use_limit, use_spec
    from . import reactions as rx
    from .qt_fichas import FichasView
    from .qt_soundboard import SoundboardView
    from .qt_session import FloatingPanel
    from .qt_avatars import AvatarCache, CropDialog, MessageToast, prepare_picture, round_avatar
    from .qt_fx import BoardFx
    from .qt_perks import PerkDialog
    from .qt_turnorder import TurnCard, TurnPulse
    from . import qt_smooth as smooth_scroll
    from .qt_notifications import (
        ROLE_HEADER, ROLE_NOTIFICATION, NotificationDelegate, category_badge, category_style, day_group,
        full_time, to_local,
    )
    from .qt_research import (
        WARN_COLOR, ResearchBadge, ResearchHud, ResearchTreeCanvas, ResearchTreeTabs, node_kind, tree_color,
        tree_order, tree_title,
    )
    from .qt_session import BattleBoard, KIND_COLORS
    from .layouts import LayoutService
    from .qt_layout import LayoutEditor
    from .qt_map import (
        OWNER_COLORS, PING_LABELS, TerritoryMapCanvas, mission_ping_color,
        mission_ping_kind,
    )
except ImportError:
    from database import CLEARANCES, CREDIT_GRADES, DIVISIONS, DOC_TYPES, USER_RANKS, is_admin_role
    from operations import MAP_HEIGHT, MAP_WIDTH, MAX_ATTACHMENT_BYTES, REACTIONS, OperationService, OWNERS, SETTING_LABELS, setting_range
    from map_rules import MANUAL_RECON_REASONS, announce_capture, map_actions_for
    from template_samples import ALL_FIELDS_TEST_NAME, all_fields_test_template
    from postgres_connection import (
        LIVE_HOST, default_connection_settings, load_app_preferences, save_app_preferences,
        save_remembered_login, saved_connection_settings, saved_password,
    )
    from crt_sounds import CRTSounds
    from migrations import suggested_arsenal_price
    from research import TIER_LABELS, ResearchService
    import easter_eggs
    from qt_icons import ICON_CHOICES, arsenal_icon, auto_icon, icon_for
    from battle import (
        ATTRIBUTE_BUTTONS, CONDITION_PRESETS, BattleService, clean_condition_config, condition_summary,
        players_view,
    )
    from fichas import ATTRIBUTE_LABELS, ATTRIBUTES, SheetService, attack_text, clean_attack, on_hit_text
    from inventory import KIND_LABELS, KINDS, InventoryService, spec_text as item_spec_text
    import channel
    import db_registry
    import systems
    import updater
    from perks import AUTO, PEDIDO, battle_mode, is_applied, needs_choice, perk_of, use_limit, use_spec
    import reactions as rx
    from qt_fichas import FichasView
    from qt_soundboard import SoundboardView
    from qt_session import FloatingPanel
    from qt_avatars import AvatarCache, CropDialog, MessageToast, prepare_picture, round_avatar
    from qt_fx import BoardFx
    from qt_perks import PerkDialog
    from qt_turnorder import TurnCard, TurnPulse
    import qt_smooth as smooth_scroll
    from qt_notifications import (
        ROLE_HEADER, ROLE_NOTIFICATION, NotificationDelegate, category_badge, category_style, day_group,
        full_time, to_local,
    )
    from qt_research import (
        WARN_COLOR, ResearchBadge, ResearchHud, ResearchTreeCanvas, ResearchTreeTabs, node_kind, tree_color,
        tree_order, tree_title,
    )
    from qt_session import BattleBoard, KIND_COLORS
    from layouts import LayoutService
    from qt_layout import LayoutEditor
    from qt_map import (
        OWNER_COLORS, PING_LABELS, TerritoryMapCanvas, mission_ping_color,
        mission_ping_kind,
    )


def app_version():
    """The running build (set by qt_main from BUILD)."""
    return QApplication.applicationVersion() or "DEV"


def update_source_note(test_mode, dev, players_database):
    """11.0.13: where this LSH's updates come from (the UPDATES window)."""
    if test_mode:
        return "🧪 TEST COPY: updates are off here."
    if dev:
        return "DEV BUILD: updates are off here."
    text = "LSH updates itself from GitHub Releases (GabrielrMarcolan/ProjectConsole) when it opens."
    if not players_database:
        text += (" A GM's PUBLISH AN UPDATE counts only in the players' database (LSH (Tailscale)), "
                 "never in another game.")
    return text


def updates_enabled(test_mode, database=None):
    """11.0.0: updates are offered / installed / published only by the
    published build, outside the TEST COPY. The dev build never updates
    itself and never tells the players' PCs to update.
    11.0.10: and only on the players' database: since 11.0.0 anyone can host
    a game, and its GM could publish any program as "LSH 12.0" to everyone
    who joined it."""
    if database is not None:
        from urllib.parse import urlsplit
        try:
            host = urlsplit(str(getattr(database, "dsn", "") or "")).hostname or ""
        except ValueError:
            host = ""
        if host.lower() != LIVE_HOST.lower():
            return False
    return not test_mode and not channel.is_dev()


def login_title():
    return "LSH DATA BANK // SECURE ACCESS" + (" (DEV)" if channel.is_dev() else "")


class _EasterEggLoader(QObject):
    """Carries frames from the download thread back to the GUI thread."""
    finished = Signal(str, object, str)


BG = "#070b09"
PANEL = "#0d1511"
PANEL_ALT = "#111e17"
GREEN = "#54f5a1"
MUTED = "#91a99b"
TEXT = "#d9e7de"
LINE = "#20372a"
THEMES = {
    "Classic Green": {"bg": "#070b09", "panel": "#0d1511", "accent": "#54f5a1", "text": "#d9e7de", "muted": "#91a99b", "line": "#20372a", "button": "#111e17"},
    "Amber Terminal": {"bg": "#100a04", "panel": "#211307", "accent": "#ffbd59", "text": "#fff0d6", "muted": "#b99a72", "line": "#63390f", "button": "#321d0a"},
    "Ice Blue": {"bg": "#050c12", "panel": "#0a1923", "accent": "#75dfff", "text": "#e0f7ff", "muted": "#779eae", "line": "#16465b", "button": "#102633"},
    "Violet Neon": {"bg": "#0c0612", "panel": "#190d22", "accent": "#d6a0ff", "text": "#f1e3ff", "muted": "#a58bb7", "line": "#422054", "button": "#271335"},
    "Cyberpunk": {"bg": "#100611", "panel": "#1e0a20", "accent": "#ff65d4", "text": "#ffe7f9", "muted": "#b58aae", "line": "#532052", "button": "#30102f"},
    "Ruby Phosphor": {"bg": "#100506", "panel": "#210a0d", "accent": "#ff7785", "text": "#ffe8eb", "muted": "#b88a91", "line": "#5c1725", "button": "#341116"},
    "Monochrome": {"bg": "#08090a", "panel": "#141618", "accent": "#e7ecef", "text": "#ffffff", "muted": "#9ca7ae", "line": "#343b40", "button": "#202326"},
}


class CRTTextChromaEffect(QGraphicsEffect):
    """Tube-TV convergence error on the glyphs of a widget.

    The red and blue guns are misaligned horizontally, so every letter gets a
    red fringe on its left edge and a blue fringe on its right edge. The fringe
    follows the glyph shapes only: a mask is built from how far each pixel's
    brightness is from the widget's background toward its text color, so label
    backgrounds and boxes are never tinted.
    """

    RED_PHOSPHOR = (255, 40, 72)
    BLUE_PHOSPHOR = (40, 120, 255)

    def __init__(self, parent=None, amount=0):
        super().__init__(parent)
        self._mask_cache_key = None
        self._cached_red = QPixmap()
        self._cached_blue = QPixmap()
        self._cached_bloom = QPixmap()
        self._last_rebuild = 0.0
        self._settle_timer = None
        self._cached_scroll = None
        self._configure(amount)

    def _configure(self, amount):
        self.amount = max(0, min(100, int(amount)))
        # Scale the misconvergence with the glyph size: ~1px on body text so
        # it stays readable, up to 3px on large headings.
        widget = self.parent()
        line_height = (
            QFontMetrics(widget.font()).height()
            if isinstance(widget, QWidget) else 16
        )
        self.offset = max(1, min(3, round(
            line_height / 14 * (0.4 + 1.2 * self.amount / 100)
        )))
        # Convergence error on a tube is horizontal; keep the old attribute
        # name working for callers that still read it.
        # Diagonal misconvergence: red gun lands up-left, blue down-right.
        self.fringe_offset = QPoint(self.offset, self.offset)
        self.diagonal_offset = self.fringe_offset

    SETTLE_SECONDS = 0.15

    def set_amount(self, amount):
        self._configure(amount)
        self._mask_cache_key = None
        self._last_rebuild = 0.0
        self.update()

    def _schedule_settle(self):
        if self._settle_timer is None:
            self._settle_timer = QTimer(self)
            self._settle_timer.setSingleShot(True)
            self._settle_timer.timeout.connect(self.update)
        if not self._settle_timer.isActive():
            self._settle_timer.start(round(self.SETTLE_SECONDS * 1000) + 10)

    def boundingRectFor(self, rect):
        return rect.adjusted(-self.offset, -self.offset, self.offset, self.offset)

    @staticmethod
    def _gray_level(color):
        # Same weighting Qt uses when converting to Grayscale8.
        return (color.red() * 11 + color.green() * 16 + color.blue() * 5) // 32

    @classmethod
    def _glyph_alpha(cls, source, text_color):
        """Return an Alpha8 QImage that is opaque on glyph pixels only."""
        width, height = source.width(), source.height()
        if width <= 0 or height <= 0:
            return None
        flattened = QImage(width, height, QImage.Format.Format_RGB32)
        flattened.fill(Qt.GlobalColor.black)
        flatten_painter = QPainter(flattened)
        flatten_painter.drawImage(0, 0, source.toImage())
        flatten_painter.end()
        gray = flattened.convertToFormat(QImage.Format.Format_Grayscale8)
        stride = gray.bytesPerLine()
        raw = bytes(gray.constBits())[: stride * height]
        visible = raw if stride == width else b"".join(
            raw[row * stride: row * stride + width] for row in range(height)
        )
        # A strided sample is plenty to find the background level and keeps
        # big multi-line labels cheap to re-mask.
        sample = visible[:: max(1, len(visible) // 24000)]
        histogram = Counter(sample)
        background = histogram.most_common(1)[0][0]
        text = cls._gray_level(text_color)
        if abs(text - background) < 32:
            # Palette colour is unreliable (rich text, inherited styles):
            # fall back to the level that differs most from the background.
            floor = max(2, len(sample) // 500)
            candidates = [
                level for level, count in histogram.items() if count >= floor
            ]
            text = max(candidates, key=lambda level: abs(level - background))
        span = text - background
        if abs(span) < 16:
            return None
        lut = bytearray(256)
        for level in range(256):
            ratio = (level - background) / span
            lut[level] = round(255 * max(0.0, min(1.0, (ratio - 0.18) / 0.62)))
        alpha_bytes = raw.translate(bytes(lut))
        return QImage(
            alpha_bytes, width, height, stride, QImage.Format.Format_Alpha8
        ).copy()

    @staticmethod
    def _tinted(alpha, color, device_pixel_ratio, shift=0, carve=0.0):
        """Colour the glyph mask, shifted ``shift`` device pixels diagonally.

        ``carve`` removes that fraction of the unshifted glyph from the
        result, so the fringe shows beside each letter instead of washing
        over it.
        """
        tinted = QImage(alpha.size(), QImage.Format.Format_ARGB32_Premultiplied)
        tinted.fill(Qt.GlobalColor.transparent)
        painter = QPainter(tinted)
        painter.drawImage(shift, shift, alpha)
        if carve:
            painter.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_DestinationOut
            )
            painter.setOpacity(carve)
            painter.drawImage(0, 0, alpha)
            painter.setOpacity(1.0)
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn
        )
        painter.fillRect(tinted.rect(), color)
        painter.end()
        pixmap = QPixmap.fromImage(tinted)
        pixmap.setDevicePixelRatio(device_pixel_ratio)
        return pixmap

    def _content_key(self, pixmap):
        """What the glyphs look like, without re-reading every pixel.

        Qt hands the effect a new source pixmap whenever anything repaints
        over the widget (the CRT roll bar does that constantly), so the
        pixmap's own cache key is useless; key on the widget's content.
        """
        widget = self.parent()
        if isinstance(widget, QLabel):
            return (
                "label", widget.text(), widget.size().toTuple(),
                widget.font().key(), int(widget.alignment()), widget.isEnabled(),
                widget.styleSheet(),
            )
        if isinstance(widget, QPlainTextEdit):
            cursor = widget.textCursor()
            return (
                "text", widget.document().revision(), widget.size().toTuple(),
                widget.verticalScrollBar().value(),
                widget.horizontalScrollBar().value(),
                cursor.selectionStart(), cursor.selectionEnd(),
                widget.hasFocus(),
            )
        image = pixmap.toImage()
        return ("pixels", hash(bytes(image.constBits())[: image.sizeInBytes()]))

    def _text_color(self):
        widget = self.parent()
        if not isinstance(widget, QWidget):
            return QColor(Qt.GlobalColor.white)
        palette = widget.palette()
        if isinstance(widget, (QAbstractButton, QComboBox)):
            return palette.color(palette.ColorRole.ButtonText)
        if isinstance(widget, (QAbstractItemView, QPlainTextEdit, QTextEdit)):
            return palette.color(palette.ColorRole.Text)
        return palette.color(palette.ColorRole.WindowText)

    def _scroll_state(self):
        widget = self.parent()
        if isinstance(widget, QAbstractScrollArea):
            return (
                widget.horizontalScrollBar().value(),
                widget.verticalScrollBar().value(),
            )
        return None

    def draw(self, painter):
        offset = QPoint()
        pixmap = self.sourcePixmap(
            Qt.CoordinateSystem.LogicalCoordinates,
            offset,
            QGraphicsEffect.PixmapPadMode.PadToEffectiveBoundingRect,
        )
        if pixmap.isNull():
            return
        text_color = self._text_color()
        cache_key = (
            self._content_key(pixmap), pixmap.width(), pixmap.height(),
            text_color.rgba(), self.amount,
        )
        if cache_key != self._mask_cache_key:
            now = time.monotonic()
            if now - self._last_rebuild < self.SETTLE_SECONDS:
                # Content is changing fast. A hover or selection change keeps
                # the glyphs where they were, so the previous fringe still
                # fits; a scroll moves them, so show plain text until it
                # settles. Either way the fringe is rebuilt shortly after.
                same_layout = (
                    self._mask_cache_key is not None
                    and cache_key[1:3] == self._mask_cache_key[1:3]
                    and self._scroll_state() == self._cached_scroll
                )
                if same_layout and not self._cached_red.isNull():
                    self._paint_with_fringe(painter, offset, pixmap)
                else:
                    painter.drawPixmap(offset, pixmap)
                self._schedule_settle()
                return
            self._last_rebuild = now
            self._cached_scroll = self._scroll_state()
            strength = self.amount / 100
            alpha = self._glyph_alpha(pixmap, text_color)
            ratio = pixmap.devicePixelRatio()
            if alpha is None:
                self._cached_red = self._cached_blue = QPixmap()
                self._cached_bloom = QPixmap()
            else:
                shift = max(1, round(self.offset * ratio))
                fringe_alpha = round(95 + 125 * strength)
                self._cached_red = self._tinted(
                    alpha, QColor(*self.RED_PHOSPHOR, fringe_alpha), ratio,
                    shift=-shift, carve=0.8,
                )
                self._cached_blue = self._tinted(
                    alpha, QColor(*self.BLUE_PHOSPHOR, fringe_alpha), ratio,
                    shift=shift, carve=0.8,
                )
                bloom = QColor(text_color)
                bloom.setAlpha(round(60 * strength))
                self._cached_bloom = self._tinted(
                    alpha, bloom, ratio, shift=max(1, round(ratio))
                )
            self._mask_cache_key = cache_key
        self._paint_with_fringe(painter, offset, pixmap)

    def _paint_with_fringe(self, painter, offset, pixmap):
        painter.drawPixmap(offset, pixmap)
        if self._cached_red.isNull():
            return
        painter.save()
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_Screen
        )
        # Phosphor bleed first, then the misconverged red/blue guns.
        painter.drawPixmap(offset, self._cached_bloom)
        painter.drawPixmap(offset, self._cached_red)
        painter.drawPixmap(offset, self._cached_blue)
        painter.restore()
# Side menu order (order.txt: "reorganize the tabs"): the play loop first
# (operations -> map -> battle -> fichas -> research), then talking and
# records, then the GM's tools, PREFERENCES last. Pages keep their number
# (0 OVERVIEW ... 13 MAP EDITOR) everywhere in the code; only where they
# show in the menu changes.
NAV_ORDER = (0, 2, 3, 9, 10, 11, 4, 1, 5, 6, 13, 12, 7, 8)


class PageNav(QListWidget):
    """The side menu. Takes and gives PAGE numbers (``setCurrentRow(9)`` opens
    BATTLE wherever it is listed); ``pageChanged`` replaces currentRowChanged."""

    pageChanged = Signal(int)

    def __init__(self, order=NAV_ORDER, parent=None):
        super().__init__(parent)
        self.order = list(order)
        super().currentRowChanged.connect(lambda row: self.pageChanged.emit(self._page(row)))

    def _row(self, page):
        return self.order.index(page) if page in self.order else page

    def _page(self, row):
        return self.order[row] if 0 <= row < len(self.order) else row

    def add_pages(self, names):
        for page in self.order:
            super().addItem(QListWidgetItem(names[page]))

    def setCurrentRow(self, page):
        super().setCurrentRow(self._row(page))

    def currentRow(self):
        return self._page(super().currentRow())

    def item(self, page):
        return super().item(self._row(page))

    def setRowHidden(self, page, hidden):
        super().setRowHidden(self._row(page), hidden)

    def isRowHidden(self, page):
        return super().isRowHidden(self._row(page))


class FlowLayout(QLayout):
    """Lays widgets out left-to-right and wraps them onto new rows.

    Used for toolbar-style button rows so a narrow window wraps the buttons
    instead of forcing the whole window wider than the screen.
    """

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        # Qt asks heightForWidth many times per layout pass (for every
        # width it tries): each answer is kept until the items change.
        # Re-arranging on every ask made dragging the window edge crawl.
        self._height_cache = {}
        self._arranged_rect = None
        self.setContentsMargins(0, 0, 0, 0)

    def invalidate(self):
        self._height_cache.clear()
        self._arranged_rect = None
        super().invalidate()

    def addItem(self, item):
        self._items.append(item)
        self._height_cache.clear()

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        self._height_cache.clear()
        self._arranged_rect = None
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        height = self._height_cache.get(width)
        if height is None:
            height = self._height_cache[width] = self._arrange(QRect(0, 0, width, 0), apply=False)
        return height

    def setGeometry(self, rect):
        super().setGeometry(rect)
        if rect == self._arranged_rect:
            return                                   # same place, same items: nothing moves
        self._arranged_rect = QRect(rect)
        self._arrange(rect, apply=True)

    def _visible_items(self):
        return [item for item in self._items if not item.isEmpty()]

    def sizeHint(self):
        items = self._visible_items()
        margins = self.contentsMargins()
        width = sum(item.sizeHint().width() for item in items)
        width += self._spacing * max(0, len(items) - 1)
        height = max((item.sizeHint().height() for item in items), default=0)
        return QSize(
            width + margins.left() + margins.right(),
            height + margins.top() + margins.bottom(),
        )

    def minimumSize(self):
        size = QSize()
        for item in self._visible_items():
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(
            margins.left() + margins.right(), margins.top() + margins.bottom()
        )

    def _arrange(self, rect, apply):
        margins = self.contentsMargins()
        area = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        x, y, row_height = area.x(), area.y(), 0
        for item in self._visible_items():
            hint = item.sizeHint()
            width = min(hint.width(), max(1, area.width()))
            if x > area.x() and x + width > area.right() + 1:
                x = area.x()
                y += row_height + self._spacing
                row_height = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), QSize(width, hint.height())))
            x += width + self._spacing
            row_height = max(row_height, hint.height())
        return y + row_height - rect.y() + margins.bottom()


TEMPLATE_CONTEXT_FIELDS = frozenset({
    "title", "division", "clearance", "clearance_name", "created_by",
    "timestamp", "template_name",
})
_TEMPLATE_TOKEN = re.compile(r"\{\{|\}\}|\{([A-Za-z][A-Za-z0-9_]*)\}")


def render_template_body(pattern, values):
    """Fill the {key} placeholders of a template body. Any other brace text
    stays as written ('{{' / '}}' still mean one brace). str.format used to
    refuse '{Status: OK}' and crash on '{title.x}' (closing the form and
    losing what the player typed). An unknown {key} raises KeyError."""
    def replace(match):
        token = match.group(0)
        if token in ("{{", "}}"):
            return token[0]
        key = match.group(1)
        if key not in values:
            raise KeyError(key)
        return str(values[key])

    return _TEMPLATE_TOKEN.sub(replace, str(pattern))
DEFAULT_TEMPLATE_BODY_PATTERN = (
    "{title}\n\nDivision: {division}\n"
    "Clearance: {clearance} - {clearance_name}\n\n"
    "Prepared by {created_by} // {timestamp}"
)
CONSOLE_HELP = """AVAILABLE COMMANDS

NAVIGATION
  OPEN <destination>
    Destinations: WORKSPACE, MAP, ADMIN MAP, DOCUMENTS, OPERATIONS,
                  MESSAGES, RESOURCES, NOTIFICATIONS, ADMIN, PREFERENCES,
                  BATTLE, FICHAS, RESEARCH, SOUNDBOARD
  MAP [ADMIN]       Open the operations or administrator map
  OPERATION         Open operations
  MISSION(S)        Open mission tools
  ARSENAL           Open arsenal tools
  MESSAGES          Open conversations

DOCUMENT ARCHIVE
  LIST [TYPE|template name|ALL]  List accessible documents
  SEARCH <text>                  Search accessible documents
  READ <ID|title|filename|template:number>
  ADD [TYPE|TEMPLATE <name>]     Create a document
  TEMPLATE <name>                Create a document from a named template
  TEMPLATE [LIST|CREATE|EDIT <name>|DELETE]  Manage templates (clearance 4+)
  TEMPLATE ALLFIELDSTEST         Create the every-field-type test template (4+)
  EDIT <ID>                      Edit an accessible document
  DELETE <ID>                    Move a document to trash
  TRASH                          View deleted documents (admin)
  RESTORE <ID>                   Restore a document (admin)
  HISTORY <ID>                   View document history (admin)

SYSTEM
  STATUS | WHOAMI | REFRESH | VERSION
  DATABASE [CONNECT]             Show / live-check the database connection
  PREFERENCES                    Open visual theme and CRT controls
  THEME <name>                   Change visual theme
  CRT [ON|OFF|TOGGLE]            Toggle the tube-TV effect
  USERS | USER                   Open account management (clearance 4+)
  AUDIT_LOG                      View audit log (clearance 3+ or admin)
  DISCORD WEBHOOK                Configure webhooks
  CLEAR | LOGOUT | EXIT"""

# 11.0.0 Phase 2: what each OPEN destination / NAVIGATION line needs.
_HELP_DESTINATION_PAGES = {"MAP": 3, "ADMIN MAP": 3, "OPERATIONS": 2, "RESOURCES": 5, "RESEARCH": 11,
                           "BATTLE": 9}


def console_help(system):
    """CONSOLE_HELP without the commands and destinations ``system`` lacks."""
    if system.pages >= systems.ALL_PAGES and system.console >= systems.SYSTEM_COMMANDS:
        return CONSOLE_HELP
    missing = systems.SYSTEM_COMMANDS - system.console
    indent = " " * len("    Destinations: ")
    lines, destinations = [], None
    for line in CONSOLE_HELP.splitlines():
        if line.strip().startswith("Destinations:"):
            destinations = [line.split(":", 1)[1]]
            continue
        if destinations is not None and line.startswith(indent):
            destinations.append(line)
            continue
        if destinations is not None:          # the end of the destination list: write it again
            names = [name.strip() for part in destinations for name in part.split(",") if name.strip()]
            names = [name for name in names if _HELP_DESTINATION_PAGES.get(name, 0) in system.pages | {0}]
            rows = [", ".join(names[index:index + 5]) for index in range(0, len(names), 5)]
            lines.append("    Destinations: " + (",\n" + indent).join(rows))
            destinations = None
        first = line.strip().split(" ", 1)[0].replace("(S)", "") if line.startswith("  ") else ""
        if first in missing:
            continue
        lines.append(line)
    return "\n".join(lines)


def apply_system_pages(nav, system):
    """Hide the side-menu pages the database's game system doesn't have."""
    for page in systems.ALL_PAGES - system.pages:
        nav.setRowHidden(page, True)


ARSENAL_CATEGORY_COLORS = {
    "UTILIDADES": "#e6c45a",
    "COMBATE": "#ed4245",
    "CONTROLE": "#2ec4b6",
}
ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V"}
# 10.24: each tier has its colour (the badge on an arsenal item).
TIER_COLORS = {1: "#8fd19e", 2: "#5cc8ff", 3: "#c792ea", 4: "#ffb454", 5: "#ff5c7a"}
# 10.24: RESOURCES and DATA each have their colour, everywhere they show.
RES_COLOR, RES_BG = "#ffb347", "#3a2608"
DATA_COLOR, DATA_BG = "#3fd0ff", "#062b3a"


def money_html(resources=0, data=0, words=False, size=None, free="FREE"):
    """Coloured chips: RESOURCES amber, DATA cyan ('R 18' / 'D 2', or the full
    words). Rich text for a QLabel."""
    style = f" font-size: {size}px;" if size else ""
    chips = []
    for amount, short, word, color, back in ((resources, "R", "RESOURCES", RES_COLOR, RES_BG),
                                             (data, "D", "DATA", DATA_COLOR, DATA_BG)):
        if words or int(amount or 0):
            chips.append(f"<span style='background-color:{back}; color:{color}; font-weight:bold;{style}'>"
                         f"&nbsp;{word if words else short} {int(amount or 0)}&nbsp;</span>")
    return "&nbsp;".join(chips) or f"<b>{free}</b>"


def _branch(tier):
    try:
        return f"RAMIFICAÇÃO {ROMAN.get(int(tier), tier)}"
    except (TypeError, ValueError):
        return "RAMIFICAÇÃO ?"


class SmoothScroller(QObject):
    """Eased mouse-wheel scrolling for a scroll area, plus 'stick to the
    bottom' for chat transcripts: while the reader is at the newest message,
    late layout changes (wrapped text, image previews) keep it pinned there;
    scrolling up to read history releases it."""

    def __init__(self, area, step=110, duration=230, stick_bottom=False):
        super().__init__(area)
        self.area = area
        self.bar = area.verticalScrollBar()
        self.step = step
        self.stick = bool(stick_bottom)
        self._sticky_mode = bool(stick_bottom)
        self._target = None
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(duration)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(lambda value: self.bar.setValue(round(value)))
        self.animation.finished.connect(self._finished)
        area.viewport().installEventFilter(self)
        if self._sticky_mode:
            self.bar.rangeChanged.connect(self._range_changed)
            self.bar.sliderMoved.connect(self._user_moved)

    def _finished(self):
        self._target = None
        if self._sticky_mode:
            self.stick = self.bar.value() >= self.bar.maximum() - 24

    def _range_changed(self, _minimum, maximum):
        if self.stick:
            if self.animation.state() == QVariantAnimation.State.Running:
                self.animation.setEndValue(maximum)
                self._target = maximum
            else:
                self.bar.setValue(maximum)

    def _user_moved(self, value):
        self.stick = value >= self.bar.maximum() - 24

    def animate_to(self, value):
        value = max(self.bar.minimum(), min(self.bar.maximum(), int(value)))
        self.animation.stop()
        self._target = value
        self.animation.setStartValue(self.bar.value())
        self.animation.setEndValue(value)
        self.animation.start()

    def scroll_to_bottom(self, animated=True):
        self.stick = True
        if animated and self.area.isVisible():
            self.animate_to(self.bar.maximum())
        else:
            self.animation.stop()
            self.bar.setValue(self.bar.maximum())

    def eventFilter(self, watched, event):
        if event.type() != QEvent.Type.Wheel or event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return False
        pixels = event.pixelDelta().y()
        if pixels:  # touchpads already send smooth pixel deltas
            self.animation.stop()
            self._target = None
            self.bar.setValue(self.bar.value() - pixels)
        else:
            notches = event.angleDelta().y() / 120.0
            if not notches:
                return False
            base = self._target if self._target is not None else self.bar.value()
            self.animate_to(base - notches * self.step)
        if self._sticky_mode:
            goal = self._target if self._target is not None else self.bar.value()
            self.stick = goal >= self.bar.maximum() - 24
        event.accept()
        return True


def _exec_dialog(dialog):
    """Run a modal dialog, then free it. 10.24.1: made with the window as parent,
    every dialog opened (pin details, damage, conditions...) stayed alive with all
    its widgets for the whole session: memory, and a slower page change (the CRT
    text effect goes over every widget of the window)."""
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()


def _exec_menu(menu, position):
    """Show a right-click / pop-up menu, then free it. 10.24.1: a menu made with a
    parent lives as long as the parent: every right-click on a pin (a dozen
    actions each) stayed in memory for the whole session."""
    try:
        menu.exec(position)
    finally:
        menu.deleteLater()


def _hide_unless(widget, condition):
    """Hide a widget that is still being built. Calling setVisible(True) on a
    widget before it has a parent opens it as its own top-level window for a
    moment (the startup flicker), so visible widgets are simply left alone and
    appear with their page."""
    if not condition:
        widget.hide()


def _text_tip(text):
    """A tooltip showing ``text`` exactly. Qt guesses HTML in tooltips, so
    another player's message with tags in it would be rendered."""
    return "<p style='white-space:pre-wrap'>" + html.escape(str(text)) + "</p>"


def _plain(row):
    return dict(row) if row is not None else {}


class WindowTitleBar(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self._drag_offset = None
        self.setObjectName("windowTitleBar")
        self.setFixedHeight(38)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 8, 0)
        layout.setSpacing(6)
        self.title = QLabel(window.windowTitle())
        self.title.setObjectName("windowTitle")
        self.title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.title, 1)
        window.windowTitleChanged.connect(self.title.setText)
        self.minimize_button = QPushButton("_")
        self.minimize_button.setObjectName("minimizeButton")
        self.minimize_button.setToolTip("Minimize")
        self.minimize_button.clicked.connect(window.showMinimized)
        self.maximize_button = QPushButton("[]")
        self.maximize_button.setObjectName("maximizeButton")
        self.maximize_button.setToolTip("Maximize")
        self.maximize_button.clicked.connect(self._toggle_maximized)
        self.close_button = QPushButton("X")
        self.close_button.setObjectName("closeButton")
        self.close_button.setToolTip("Close")
        self.close_button.clicked.connect(window.close)
        for button in (
            self.minimize_button, self.maximize_button, self.close_button
        ):
            button.setFixedSize(38, 28)
            layout.addWidget(button)

    def _toggle_maximized(self):
        if self.window.isMaximized():
            self.window.showNormal()
        else:
            self.window.showMaximized()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window.windowHandle()
            if not handle or not handle.startSystemMove():
                self._drag_offset = (
                    event.globalPosition().toPoint() - self.window.frameGeometry().topLeft()
                )
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class CRTMonitorFrame(QWidget):
    """The window's outer casing: a tube-TV monitor around the screen.

    With the CRT display on, the window draws a plastic monitor case: the
    title bar sits in the top bezel, the screen (``window_shell``) sits in a
    bevelled recess, and a thicker bottom chin carries the badge, knobs and
    power LED. With it off the window is a plain flat rectangle.
    """

    MARGINS_ON = (26, 4, 26, 50)
    RECESS = 9
    # True while the window edge is being dragged: the casing skips its
    # anti-aliasing and glow so each step of the drag paints fast.
    live_resize = False

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("crtMonitor")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.monitor = False
        self.screen_widget = None
        self.accent = QColor("#54f5a1")
        self.background = QColor("#070b09")
        self.badge_font = QFont("Segoe UI", 12)
        self.badge_font.setWeight(QFont.Weight.Black)
        self.badge_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        self.small_font = QFont("Segoe UI", 7)
        self.small_font.setWeight(QFont.Weight.DemiBold)
        self.small_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)

    def set_monitor(self, enabled, accent=None, background=None):
        self.monitor = bool(enabled)
        if accent is not None:
            self.accent = QColor(accent)
        if background is not None:
            self.background = QColor(background)
        layout = self.layout()
        if layout is not None:
            layout.setContentsMargins(*(self.MARGINS_ON if self.monitor else (0, 0, 0, 0)))
            layout.setSpacing(self.RECESS + 3 if self.monitor else 0)
        self.update()

    def _corner_radius(self):
        window = self.window()
        if window is not None and (window.isMaximized() or window.isFullScreen()):
            return 0.0
        return 24.0

    def screen_rect(self):
        if self.screen_widget is None:
            return QRectF()
        return QRectF(self.screen_widget.geometry())

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, not self.live_resize)
        if not self.monitor:
            painter.fillRect(self.rect(), self.background)
            return
        bounds = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = self._corner_radius()
        inside = self.screen_rect()
        if not inside.isEmpty():
            # The screen itself is covered by the window's content: only the
            # bezel ring is painted (filling the whole window with gradients
            # on every step made dragging the window size slow).
            painter.setClipRegion(QRegion(self.rect()).subtracted(QRegion(inside.toRect())))

        # Plastic case: charcoal with a faint lift from the theme background.
        tint = QColor(self.background)
        top = QColor(
            54 + tint.red() // 12, 56 + tint.green() // 12, 51 + tint.blue() // 12
        )
        case = QLinearGradient(0, 0, 0, bounds.height())
        case.setColorAt(0.0, top)
        case.setColorAt(0.08, QColor(40, 42, 38))
        case.setColorAt(0.85, QColor(27, 28, 25))
        case.setColorAt(1.0, QColor(16, 17, 15))
        painter.setPen(QPen(QColor(0, 0, 0, 220), 1))
        painter.setBrush(case)
        painter.drawRoundedRect(bounds, radius, radius)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
        painter.drawRoundedRect(bounds.adjusted(1.5, 1.5, -1.5, -1.5), max(0, radius - 1.5), max(0, radius - 1.5))

        screen = self.screen_rect()
        if screen.isEmpty():
            return
        recess = screen.adjusted(-self.RECESS, -self.RECESS, self.RECESS, self.RECESS)
        # Outer lip of the recess catches light at the bottom (it's inset).
        painter.setPen(QPen(QColor(255, 255, 255, 26), 1.2))
        painter.drawRoundedRect(recess.adjusted(-1.5, -1.5, 1.5, 1.5), 22, 22)
        bevel = QLinearGradient(recess.topLeft(), recess.bottomLeft())
        bevel.setColorAt(0.0, QColor(6, 7, 6))
        bevel.setColorAt(0.5, QColor(14, 15, 13))
        bevel.setColorAt(1.0, QColor(30, 31, 28))
        painter.setPen(QPen(QColor(0, 0, 0, 230), 1))
        painter.setBrush(bevel)
        painter.drawRoundedRect(recess, 21, 21)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(4, 5, 4))
        painter.drawRoundedRect(screen.adjusted(-3, -3, 3, 3), 18, 18)
        # Light from the phosphor spilling onto the inside of the recess.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for spread in range(1, 7 if not self.live_resize else 1):
            spill = QColor(self.accent)
            spill.setAlpha(round(22 * (1 - spread / 7)))
            painter.setPen(QPen(spill, 1))
            painter.drawRoundedRect(
                screen.adjusted(-3 - spread, -3 - spread, 3 + spread, 3 + spread),
                18 + spread, 18 + spread,
            )

        # Bottom chin: badge, model plate, knobs, power LED.
        chin_top = recess.bottom() + 4
        chin = QRectF(
            bounds.left() + 28, chin_top, bounds.width() - 56, bounds.bottom() - chin_top - 4
        )
        if chin.height() < 18:
            return
        center_y = chin.center().y()
        badge = QRectF(chin.left(), chin.top(), 220, chin.height())
        painter.setFont(self.badge_font)
        painter.setPen(QColor(0, 0, 0, 200))
        painter.drawText(badge.translated(0, 1), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "LSH")
        badge_color = _mix_colors(self.accent, QColor(200, 204, 194), 0.55)
        painter.setPen(badge_color)
        painter.drawText(badge, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "LSH")
        lsh_width = QFontMetricsF(self.badge_font).horizontalAdvance("LSH ")
        painter.setFont(self.small_font)
        painter.setPen(QColor(150, 154, 145))
        painter.drawText(
            QRectF(chin.left() + lsh_width + 4, chin.top(), 200, chin.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "DATA BANK",
        )
        painter.setPen(QColor(110, 114, 106))
        painter.drawText(
            chin, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            "PHOSPHOR DISPLAY  //  MODEL CRT-84",
        )
        # Vent slots either side of the model plate.
        plate_width = QFontMetricsF(self.small_font).horizontalAdvance(
            "PHOSPHOR DISPLAY  //  MODEL CRT-84"
        )
        painter.setPen(Qt.PenStyle.NoPen)
        for side in (-1, 1):
            start = chin.center().x() + side * (plate_width / 2 + 18)
            for slot in range(5):
                x = start + side * slot * 7
                painter.setBrush(QColor(8, 9, 8))
                painter.drawRoundedRect(QRectF(x - 1.5, center_y - 6, 3, 12), 1.5, 1.5)
        # Power LED with glow.
        led = QPointF(chin.right() - 8, center_y)
        glow = QRadialGradient(led, 13)
        glow_color = QColor(self.accent)
        glow_color.setAlpha(120)
        glow.setColorAt(0.0, glow_color)
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setBrush(glow)
        painter.drawEllipse(led, 13, 13)
        painter.setBrush(_mix_colors(self.accent, QColor(255, 255, 255), 0.35))
        painter.setPen(QPen(QColor(0, 0, 0, 180), 1))
        painter.drawEllipse(led, 3.6, 3.6)
        painter.setFont(self.small_font)
        painter.setPen(QColor(130, 134, 126))
        painter.drawText(
            QRectF(led.x() - 64, chin.top(), 48, chin.height()),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "POWER",
        )
        # Two adjustment knobs.
        for index in range(2):
            knob = QPointF(led.x() - 92 - index * 30, center_y)
            body = QRadialGradient(knob + QPointF(-3, -3), 11)
            body.setColorAt(0.0, QColor(84, 86, 80))
            body.setColorAt(1.0, QColor(22, 23, 21))
            painter.setBrush(body)
            painter.setPen(QPen(QColor(0, 0, 0, 220), 1))
            painter.drawEllipse(knob, 8.5, 8.5)
            angle = math.radians(-60 + index * 110)
            painter.setPen(QPen(QColor(190, 194, 184, 200), 1.6))
            painter.drawLine(
                knob, knob + QPointF(math.cos(angle) * 6, math.sin(angle) * 6)
            )


def _mix_colors(color, other, amount):
    first, second = QColor(color), QColor(other)
    return QColor(
        round(first.red() + (second.red() - first.red()) * amount),
        round(first.green() + (second.green() - first.green()) * amount),
        round(first.blue() + (second.blue() - first.blue()) * amount),
    )


class CRTOverlay(QWidget):
    """Everything that happens on the glass of the tube.

    Static layer (rebuilt only when settings or size change): aperture-grille
    RGB stripes, scanlines, grain, curvature shading toward the rounded
    edges, edge colour fringing, a glass glare and the rounded screen corners.
    Animated (only small strips repaint): a slow rolling refresh bar and the
    occasional tracking glitch line. A power-on sweep plays when the display
    is switched on.
    """

    SCREEN_RADIUS = 16
    MAX_BOW = 14.0
    RECESS_COLOR = QColor(4, 5, 4)

    def __init__(
        self, parent=None, tint="#54f5a1", intensity=100,
        grain=40, vignette=50, chroma=25, scanlines=45,
        scanline_thickness=1, curvature=50,
    ):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.curvature = max(0, min(100, int(curvature)))
        self.tint = QColor(tint)
        self.intensity = max(30, min(160, int(intensity)))
        self.grain = max(0, min(100, int(grain)))
        self.vignette = max(0, min(100, int(vignette)))
        self.chroma = max(0, min(100, int(chroma)))
        self.scanlines = max(0, min(100, int(scanlines)))
        self.scanline_thickness = max(1, min(3, int(scanline_thickness)))
        self.rounded = True
        self.tracking_y = 0
        self.tracking_height = 46
        self.tracking_shift = 0
        self.glitch_y = -100
        self.glitch_height = 0
        self.glitch_shift = 0
        self.power = 1.0
        self._power_animation = None
        self._static_layer = QPixmap()
        self._grain_tile = QPixmap(128, 128)
        self._grain_tile.fill(Qt.GlobalColor.transparent)
        grain_painter = QPainter(self._grain_tile)
        grain_random = random.Random(217)
        for _ in range(3200):
            shade = grain_random.choice((220, 255))
            alpha = grain_random.randint(25, 100)
            grain_painter.fillRect(
                grain_random.randrange(128), grain_random.randrange(128),
                1, 1, QColor(shade, shade, shade, alpha),
            )
        grain_painter.end()
        self.timer = QTimer(self)
        self.timer.setInterval(90)
        self.timer.timeout.connect(self._advance_effect)
        # Rebuilding the glass (hundreds of curved scanlines) on every step
        # of a window resize made dragging the edge glitch: while the size
        # keeps changing the old layer is stretched, and it is rebuilt once
        # the drag pauses.
        self._rebuild_timer = QTimer(self)
        self._rebuild_timer.setSingleShot(True)
        self._rebuild_timer.setInterval(120)
        self._rebuild_timer.timeout.connect(self._rebuild_after_resize)
        self.hide()

    # ------------------------------------------------------------ animation
    def _band_rect(self):
        return QRect(0, self.tracking_y - 4, self.width(), self.tracking_height + 8)

    def _glitch_rect(self):
        return QRect(0, self.glitch_y - 1, self.width(), self.glitch_height + 3)

    def _advance_effect(self):
        old = self._band_rect().united(self._glitch_rect())
        height = max(1, self.height())
        # A slow, steady roll like a camera filming a tube; wraps at the end.
        self.tracking_y += 5
        if self.tracking_y > height:
            self.tracking_y = -self.tracking_height
        self.tracking_shift = random.randint(-2, 2)
        if random.random() < 0.06:
            self.glitch_y = random.randrange(height)
            self.glitch_height = random.randint(1, 3)
            self.glitch_shift = random.randint(-18, 18)
        else:
            self.glitch_y = -100
            self.glitch_height = 0
        self.update(old.united(self._band_rect()).united(self._glitch_rect()))

    def power_on(self):
        """Play the tube warm-up: a bright line that opens into the picture."""
        if self._power_animation is not None:
            self._power_animation.stop()
            self._power_animation.deleteLater()      # 10.24.1: (one left behind per power-on)
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(560)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        def step(value):
            self.power = float(value)
            self.update()

        animation.valueChanged.connect(step)
        animation.finished.connect(lambda: step(1.0))
        self._power_animation = animation
        self.power = 0.0
        animation.start()

    def showEvent(self, event):
        super().showEvent(event)
        self._rebuild_static_layer()
        self.timer.start()
        self.raise_()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._static_layer.isNull() or not self.isVisible():
            self._rebuild_static_layer()
        else:
            self._rebuild_timer.start()          # restarts on every step of the drag

    def _rebuild_after_resize(self):
        self._rebuild_static_layer()
        self.update()

    # -------------------------------------------------------- static layer
    def _radius(self):
        if not self.rounded:
            return 0
        return min(self.SCREEN_RADIUS, self.width() // 8, self.height() // 8)

    def _bow(self):
        """How far the glass bulges: edge midpoints vs. pulled-in corners."""
        if not self.rounded:
            return 0.0
        # A fixed amount per setting (not per size) so the content padding
        # that depends on it can't feed back into the window size.
        return min(self.MAX_BOW * self.curvature / 100, min(self.width(), self.height()) * 0.05)

    def _screen_path(self, inset=0.0):
        """Outline of the tube face: a "pillow" whose edges bow outward."""
        path = QPainterPath()
        rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        radius = max(0.0, self._radius() - inset)
        bow = self._bow()
        if bow < 0.5:
            path.addRoundedRect(rect, radius, radius)
            return path
        left, top, right, bottom = rect.left(), rect.top(), rect.right(), rect.bottom()
        cx, cy = rect.center().x(), rect.center().y()
        # Corners sit ``bow`` inside the rect; each edge is a curve whose
        # middle reaches the rect edge (quad midpoint = (p0 + 2c + p2) / 4).
        l, t, r, b = left + bow, top + bow, right - bow, bottom - bow
        path.moveTo(l + radius, t)
        path.quadTo(cx, top - bow, r - radius, t)
        path.quadTo(r, t, r, t + radius)
        path.quadTo(right + bow, cy, r, b - radius)
        path.quadTo(r, b, r - radius, b)
        path.quadTo(cx, bottom + bow, l + radius, b)
        path.quadTo(l, b, l, b - radius)
        path.quadTo(left - bow, cy, l, t + radius)
        path.quadTo(l, t, l + radius, t)
        path.closeSubpath()
        return path

    def _rebuild_static_layer(self, force=False):
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0:
            self._static_layer = QPixmap()
            return
        if (
            not force
            and self._static_layer.size().width() == width
            and self._static_layer.size().height() == height
        ):
            return
        self._static_layer = QPixmap(width, height)
        self._static_layer.fill(Qt.GlobalColor.transparent)
        painter = QPainter(self._static_layer)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        painter.setClipPath(self._screen_path())
        tint_wash = QColor(self.tint)
        tint_wash.setAlpha(10)
        painter.fillRect(rect, tint_wash)

        # Aperture grille: repeating R/G/B phosphor stripes.
        grille = QPixmap(3, 1)
        grille.fill(Qt.GlobalColor.transparent)
        grille_painter = QPainter(grille)
        grille_painter.fillRect(0, 0, 1, 1, QColor(255, 50, 60, 15))
        grille_painter.fillRect(1, 0, 1, 1, QColor(60, 255, 110, 11))
        grille_painter.fillRect(2, 0, 1, 1, QColor(70, 110, 255, 15))
        grille_painter.end()
        painter.drawTiledPixmap(rect, grille)

        if self.scanlines:
            line_spacing = self.scanline_thickness + 2
            painter.setPen(
                QPen(
                    QColor(0, 0, 0, round(105 * self.scanlines / 100)),
                    self.scanline_thickness,
                )
            )
            bow = self._bow()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if bow < 0.5:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                for y in range(2, height, line_spacing):
                    painter.drawLine(0, y, width, y)
            else:
                # Barrel curvature: lines bend away from the screen centre,
                # most at the top and bottom, flat through the middle.
                half = max(1.0, height / 2)
                for y in range(2, height, line_spacing):
                    sag = bow * (y - half) / half
                    line = QPainterPath(QPointF(0, y))
                    line.quadTo(width / 2, y + 2 * sag, width, y)
                    painter.drawPath(line)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if self.grain:
            painter.setOpacity(self.grain / 100)
            painter.drawTiledPixmap(rect, self._grain_tile)
            painter.setOpacity(1)

        if self.vignette:
            strength = self.vignette / 100
            gradient = QRadialGradient(rect.center(), max(width, height) * 0.72)
            gradient.setColorAt(0.0, QColor(0, 0, 0, 0))
            gradient.setColorAt(0.55, QColor(0, 0, 0, round(18 * strength)))
            gradient.setColorAt(1.0, QColor(0, 0, 0, round(150 * strength)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(gradient)
            painter.drawRect(rect)
            # Tube curvature: the picture falls off into the rounded edge.
            painter.setBrush(Qt.BrushStyle.NoBrush)
            depth = 16
            for step in range(depth):
                alpha = round(70 * strength * (1 - step / depth) ** 2)
                if alpha <= 0:
                    continue
                painter.setPen(QPen(QColor(0, 0, 0, alpha), 1.4))
                painter.drawPath(self._screen_path(step + 0.5))

        if self.chroma:
            chroma_alpha = round(80 * self.chroma / 100)
            gradient = QLinearGradient(0, 0, width, 0)
            gradient.setColorAt(0.0, QColor(255, 35, 60, chroma_alpha))
            gradient.setColorAt(0.35, QColor(255, 35, 60, 0))
            gradient.setColorAt(0.65, QColor(40, 90, 255, 0))
            gradient.setColorAt(1.0, QColor(40, 90, 255, chroma_alpha))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(gradient)
            painter.drawRect(rect)

        # Glass: soft phosphor bloom near the top-left plus a broad glare.
        glass = QRadialGradient(width * 0.18, height * 0.04, max(width, height) * 0.7)
        glass.setColorAt(0.0, QColor(self.tint.red(), self.tint.green(), self.tint.blue(), 26))
        glass.setColorAt(0.4, QColor(self.tint.red(), self.tint.green(), self.tint.blue(), 7))
        glass.setColorAt(0.75, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glass)
        painter.drawRect(rect)
        glare = QLinearGradient(0, 0, width * 0.55, height)
        glare.setColorAt(0.0, QColor(255, 255, 255, 0))
        glare.setColorAt(0.18, QColor(255, 255, 255, 16))
        glare.setColorAt(0.30, QColor(255, 255, 255, 4))
        glare.setColorAt(0.42, QColor(255, 255, 255, 0))
        painter.setBrush(glare)
        painter.drawRect(rect)
        if self.curvature:
            # Curved glass catches the room light as an arc across the top
            # and a dim counter-arc along the bottom.
            strength = self.curvature / 100
            arc = QRadialGradient(width / 2, height * 1.55, height * 1.62)
            arc.setColorAt(0.0, QColor(255, 255, 255, 0))
            arc.setColorAt(0.86, QColor(255, 255, 255, 0))
            arc.setColorAt(0.92, QColor(255, 255, 255, round(22 * strength)))
            arc.setColorAt(0.97, QColor(255, 255, 255, round(5 * strength)))
            arc.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setBrush(arc)
            painter.drawRect(rect)
            counter = QRadialGradient(width / 2, -height * 0.6, height * 1.62)
            counter.setColorAt(0.0, QColor(255, 255, 255, 0))
            counter.setColorAt(0.9, QColor(255, 255, 255, 0))
            counter.setColorAt(0.96, QColor(255, 255, 255, round(9 * strength)))
            counter.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setBrush(counter)
            painter.drawRect(rect)
            # Curvature also darkens the glass toward the bowed edges.
            edge = QRadialGradient(width / 2, height / 2, max(width, height) * 0.62)
            edge.setColorAt(0.0, QColor(0, 0, 0, 0))
            edge.setColorAt(0.75, QColor(0, 0, 0, 0))
            edge.setColorAt(1.0, QColor(0, 0, 0, round(70 * strength)))
            painter.setBrush(edge)
            painter.drawRect(rect)
        painter.setClipping(False)

        if self._radius():
            # Rounded tube corners: mask the square content corners with the
            # recess colour, then an anti-aliased rim and inner glass edge.
            outside = QPainterPath()
            outside.addRect(QRectF(rect))
            outside = outside.subtracted(self._screen_path())
            painter.fillPath(outside, self.RECESS_COLOR)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(0, 0, 0, 235), 2.5))
            painter.drawPath(self._screen_path(0.8))
            painter.setPen(QPen(QColor(255, 255, 255, 22), 1))
            painter.drawPath(self._screen_path(2.6))
        painter.end()

    def set_tint(self, color):
        tint = QColor(color)
        if not tint.isValid() or tint == self.tint:
            return
        self.tint = tint
        self._static_layer = QPixmap()
        self._rebuild_static_layer()
        self.update()

    def set_rounded(self, rounded):
        rounded = bool(rounded)
        if rounded != self.rounded:
            self.rounded = rounded
            self._rebuild_static_layer(force=True)
            self.update()

    def set_intensity(self, intensity):
        self.intensity = max(30, min(160, int(intensity)))
        self.update()

    def set_effect_levels(
        self, grain=None, vignette=None, chroma=None, scanlines=None,
        scanline_thickness=None, curvature=None,
    ):
        rebuild = False
        if curvature is not None:
            curvature = max(0, min(100, int(curvature)))
            rebuild |= curvature != self.curvature
            self.curvature = curvature
        if grain is not None:
            grain = max(0, min(100, int(grain)))
            rebuild |= grain != self.grain
            self.grain = grain
        if vignette is not None:
            vignette = max(0, min(100, int(vignette)))
            rebuild |= vignette != self.vignette
            self.vignette = vignette
        if chroma is not None:
            chroma = max(0, min(100, int(chroma)))
            rebuild |= chroma != self.chroma
            self.chroma = chroma
        if scanlines is not None:
            scanlines = max(0, min(100, int(scanlines)))
            if scanlines != self.scanlines:
                self.scanlines = scanlines
                rebuild = True
        if scanline_thickness is not None:
            scanline_thickness = max(1, min(3, int(scanline_thickness)))
            if scanline_thickness != self.scanline_thickness:
                self.scanline_thickness = scanline_thickness
                rebuild = True
        if rebuild:
            self._rebuild_static_layer(force=True)
        self.update()

    # --------------------------------------------------------------- paint
    def paintEvent(self, event):
        if self._static_layer.isNull():
            self._rebuild_static_layer()
        painter = QPainter(self)
        strength = 0.25 + (self.intensity - 30) / 130 * 0.75
        rect = event.rect()
        painter.setClipRect(rect)
        painter.setClipPath(self._screen_path(), Qt.ClipOperation.IntersectClip)
        painter.setOpacity(strength)
        band = QRect(
            self.tracking_shift, self.tracking_y, self.width(), self.tracking_height
        )
        if rect.intersects(band):
            roll = QLinearGradient(0, band.top(), 0, band.bottom())
            peak = QColor(self.tint)
            peak.setAlpha(round(26 * strength))
            edge = QColor(255, 255, 255, round(10 * strength))
            roll.setColorAt(0.0, QColor(0, 0, 0, 0))
            roll.setColorAt(0.55, peak)
            roll.setColorAt(0.8, edge)
            roll.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.fillRect(band.intersected(rect), roll)
        glitch = QRect(
            self.glitch_shift, self.glitch_y, self.width(), self.glitch_height
        )
        if self.glitch_height and rect.intersects(glitch):
            glitch_color = QColor(self.tint)
            glitch_color.setAlpha(round(55 * strength))
            painter.fillRect(glitch.intersected(rect), glitch_color)
            painter.fillRect(
                QRect(0, self.glitch_y + self.glitch_height, self.width(), 1)
                .intersected(rect),
                QColor(0, 0, 0, round(65 * strength)),
            )
        painter.setClipping(False)
        painter.setClipRect(rect)
        painter.setOpacity(strength)
        if self._static_layer.size() == self.size():
            painter.drawPixmap(rect, self._static_layer, rect)
        else:
            painter.drawPixmap(QRectF(self.rect()), self._static_layer,
                               QRectF(self._static_layer.rect()))   # stretched while resizing
        if self._radius():
            # Corners are the physical tube edge: always fully opaque.
            painter.setOpacity(1.0)
            outside = QPainterPath()
            outside.addRect(QRectF(self.rect()))
            outside = outside.subtracted(self._screen_path())
            painter.fillPath(outside, self.RECESS_COLOR)
        if self.power < 1.0:
            self._paint_power_on(painter)
        painter.end()

    def _paint_power_on(self, painter):
        painter.setOpacity(1.0)
        painter.setClipping(False)
        width, height = self.width(), self.height()
        value = self.power
        black = QColor(2, 3, 2)
        if value < 0.3:
            painter.fillRect(self.rect(), black)
            span = value / 0.3
            line_width = max(2, round(width * span))
            line = QRect((width - line_width) // 2, height // 2 - 1, line_width, 3)
            glow = QColor(self.tint).lighter(160)
            painter.fillRect(line.adjusted(0, -3, 0, 3), QColor(glow.red(), glow.green(), glow.blue(), 80))
            painter.fillRect(line, QColor(255, 255, 255, 235))
            return
        opening = (value - 0.3) / 0.7
        visible = round(height * opening)
        top = (height - visible) // 2
        painter.fillRect(QRect(0, 0, width, top), black)
        painter.fillRect(QRect(0, top + visible, width, height - top - visible), black)
        flash = QColor(255, 255, 255, round(150 * (1 - opening) ** 2))
        painter.fillRect(QRect(0, top, width, visible), flash)


class PlayerScreen(QWidget):
    """Map-only window for a second monitor / TV: the players' view."""

    def __init__(self, main_window):
        super().__init__(None, Qt.WindowType.Window)
        self.main = main_window
        self.setWindowTitle("LSH // PLAYER SCREEN")
        self.resize(1280, 800)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        header = QHBoxLayout()
        title = QLabel("LSH // OPERATIONS MAP")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        header.addWidget(self.status)
        self.mode = QComboBox()
        self.mode.addItems(["AUTO", "MAP", "BATTLE"])
        self.mode.setToolTip("AUTO shows the battle while one is live, otherwise the map")
        self.mode.currentIndexChanged.connect(lambda _i: self.refresh())
        header.addWidget(self.mode)
        hint = QLabel("F11 fullscreen")
        hint.setObjectName("muted")
        header.addWidget(hint)
        layout.addLayout(header)
        accent = main_window.themes.get(main_window._current_theme, THEMES["Classic Green"])["accent"]
        self.stack = QStackedWidget()
        self.canvas = TerritoryMapCanvas(admin=False)
        self.canvas.set_accent(accent)
        self.stack.addWidget(self.canvas)
        self.board = BattleBoard()
        self.board.set_accent(accent)
        self.stack.addWidget(self.board)
        layout.addWidget(self.stack, 1)
        self.title = title
        self._ticks = 0
        self._battle_token = None          # (session id, change token) of the battle shown
        self._battle_shown_at = 0.0
        self._background_version = None
        self.timer = QTimer(self)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(lambda: self.refresh(quiet=True))
        QShortcut(QKeySequence("F11"), self, activated=self.toggle_fullscreen)
        QShortcut(QKeySequence("Escape"), self, activated=self.showNormal)

    def toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.timer.stop()
        super().closeEvent(event)

    def _live_session_id(self):
        """The battle to show: the GM's selected live battle, else any live
        battle of the open operation (players: their own live battle)."""
        main = self.main
        if not is_admin_role(main.user["role"]):
            return main._live_battle_id
        state = main._battle_state or {}
        session = state.get("session") or {}
        if session.get("status") == "BATTLE":
            return session.get("id")
        for row in main.battle.list_sessions():
            if row["status"] == "BATTLE" and row.get("operation_id"):
                return int(row["id"])
        return None

    def refresh(self, quiet=False):
        main = self.main
        admin = is_admin_role(main.user["role"])
        user_id = int(main.user["id"])
        mode = self.mode.currentText()
        self._ticks += 1
        background_version = self._background_version
        shown = self._battle_token if self.stack.currentIndex() == 1 else None
        recent = time.monotonic() - self._battle_shown_at < BATTLE_FULL_RELOAD_SECONDS

        def load():
            session_id = self._live_session_id() if mode != "MAP" else None
            if session_id is not None:
                if quiet and recent and shown is not None and shown[0] == session_id \
                        and main.battle.session_version(session_id) == shown[1]:
                    # 10.24.1: nothing changed: one small query instead of the
                    # whole battle (about 15) every 3 s.
                    return "skip", None, None
                state = main.battle.session_state(session_id, user_id)
                if admin:
                    state = players_view(state)
                background = None
                if state["session"].get("background_version") != background_version:
                    background = main.battle.background(session_id, user_id) or {}
                return "battle", state, background
            if quiet and self._ticks % 3 and self.stack.currentIndex() == 0:
                return "skip", None, None  # the map only needs a refresh every ~9 s
            if admin:
                return ("map",) + main._player_view_plots()
            return "map", main.operations.list_plots(include_unrevealed=False, viewer_id=user_id), None

        def show(result):
            kind, payload, extra = result
            stamp = datetime.now().strftime("%H:%M:%S")
            if kind == "battle":
                import base64
                session = payload["session"]
                if extra is not None:
                    pixmap = None
                    if extra.get("image_b64"):
                        pixmap = QPixmap()
                        pixmap.loadFromData(base64.b64decode(extra["image_b64"]))
                    self.board.set_background(pixmap, int(extra.get("opacity") or 70))
                    self._background_version = session.get("background_version")
                self.board.set_state(payload, -1)
                self.stack.setCurrentIndex(1)
                self._battle_token = (session.get("id"), session.get("token"))
                self._battle_shown_at = time.monotonic()
                pins = {pin["id"]: pin for pin in payload["pins"]}
                current = pins.get(session.get("turn_pin_id"))
                phase = session.get("phase", "BATTLE")
                self.title.setText(f"⚔ {session['title'].upper()}")
                self.status.setText(
                    ("ROLLING INITIATIVE" if phase == "ROLLING"
                     else f"ROUND {session.get('battle_round')} // TURN: {current['name'] if current else '-'}")
                    + f"   ·   {stamp}"
                )
                return
            if kind == "skip":
                return
            plots, viewer = payload, extra
            self.canvas.set_plots(plots)
            self.stack.setCurrentIndex(0)
            self.title.setText("LSH // OPERATIONS MAP")
            self.status.setText(
                f"updated {stamp}" + (f"  //  view of {viewer}" if viewer else "")
            )

        if quiet and main._poll_lane():
            # 10.24.1: beside the GM's own requests (the GM's clicks used to
            # wait behind this every 3 s while the player screen was open). No stale
            # check: a GM clicking all the time must not keep the TV from updating;
            # what changed meanwhile shows at the next check (its version moved).
            main._poll("player-screen", load, show, "UPDATING PLAYER SCREEN")
            return
        main._run(load, show, "UPDATING PLAYER SCREEN", quiet=quiet, queue=True if quiet else None)


class BootScreen(QWidget):
    """Small black 'tube warming up' card shown while a remembered login
    connects, so no plain login form flashes before the CRT terminal."""

    def __init__(self, auth, accent="#54f5a1", background="#070b09"):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.SplashScreen)
        self.auth = auth
        self.setWindowTitle("LSH DATA BANK")
        self.setFixedSize(460, 170)
        self.setStyleSheet(
            f"QWidget {{ background: {background}; }}"
            f" QLabel {{ color: {accent}; background: transparent;"
            " font-family: Consolas, 'Courier New', monospace; }"
            f" QLabel#bootTitle {{ font-size: 20pt; font-weight: 800; letter-spacing: 6px; }}"
            f" QLabel#bootStatus {{ font-size: 9pt; letter-spacing: 1px; }}"
            f" QFrame#bootBorder {{ border: 1px solid {accent}; }}"
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        border = QFrame()
        border.setObjectName("bootBorder")
        outer.addWidget(border)
        layout = QVBoxLayout(border)
        layout.setContentsMargins(26, 22, 26, 20)
        title = QLabel("LSH // DATA BANK")
        title.setObjectName("bootTitle")
        layout.addWidget(title)
        layout.addStretch(1)
        self.status = QLabel("")
        self.status.setObjectName("bootStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self._cursor = True
        self._blink = QTimer(self)
        self._blink.setInterval(450)
        self._blink.timeout.connect(self._tick)
        self._blink.start()
        auth.statusChanged.connect(self._tick)
        self._tick()
        screen = QApplication.primaryScreen()
        if screen is not None:
            self.move(screen.availableGeometry().center() - self.rect().center())

    def _tick(self):
        self._cursor = not self._cursor
        text = str(getattr(self.auth, "status", "") or "BOOTING")
        self.status.setText("> " + text + (" _" if self._cursor else "  "))


class LoginWindow(QWidget):
    TEST_HELP = (
        "Copy of {source} made {made} UTC · {rows} rows · version {version}. Only on this PC: nothing here reaches "
        "the players (Discord posts are off).\n"
        "Sign in with any account of it (same passwords). Inside, 🧪 TEST TOOLS (bottom right) opens more windows "
        "as the players. CHOOSE DATABASE goes back.")

    def __init__(self, auth):
        super().__init__()
        self.auth = auth
        self.setWindowTitle(login_title())
        self.setMinimumSize(460, 480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(42, 34, 42, 30)
        layout.setSpacing(12)
        title = QLabel("LSH")
        title.setObjectName("title")
        layout.addWidget(title)
        subtitle = QLabel(f"DATA BANK // SECURE ACCESS // v{app_version()}")
        subtitle.setObjectName("eyebrow")
        layout.addWidget(subtitle)
        # 11.0.0: which database this login goes to, and the picker.
        database_row = QHBoxLayout()
        self.database_line = QLabel("")
        self.database_line.setWordWrap(True)
        self.choose = QPushButton("CHOOSE DATABASE")
        self.choose.clicked.connect(self.choose_database)
        database_row.addWidget(self.database_line, 1)
        database_row.addWidget(self.choose)
        layout.addLayout(database_row)
        self._picker_offered = False
        # 11.0.4: the MAIN DATABASE / TEST COPY switch is gone: a copy for
        # testing is made and opened in CHOOSE DATABASE (dev builds). On one,
        # this says so.
        self.mode_help = QLabel("")
        self.mode_help.setWordWrap(True)
        self.mode_help.setTextFormat(Qt.TextFormat.PlainText)
        self.mode_help.setStyleSheet("color: #ffb347;")
        self.mode_help.hide()
        layout.addWidget(self.mode_help)
        self.status = QLabel(auth.status)
        self.status.setWordWrap(True)
        self.status.setObjectName("status")
        layout.addWidget(self.status)

        self.username = QLineEdit()
        self.username.setPlaceholderText("Username")
        self.username.setClearButtonEnabled(True)
        preferences = load_app_preferences()
        self.username.setText(
            preferences["saved_username"] if preferences["remember_login"] else ""
        )
        layout.addWidget(self.username)
        self.display_name = QLineEdit()
        self.display_name.setPlaceholderText("Display name (initial administrator)")
        self.display_name.hide()
        layout.addWidget(self.display_name)
        self.password = QLineEdit()
        self.password.setPlaceholderText("Password")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.returnPressed.connect(self._submit)
        layout.addWidget(self.password)
        self.remember_login = QCheckBox("Remember login using Windows Credential Manager")
        self.remember_login.setChecked(preferences["remember_login"])
        layout.addWidget(self.remember_login)
        self.confirm = QLineEdit()
        self.confirm.setPlaceholderText("Confirm password (initial administrator)")
        self.confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm.hide()
        layout.addWidget(self.confirm)
        self.submit = QPushButton("AUTHENTICATE")
        self.submit.clicked.connect(self._submit)
        layout.addWidget(self.submit)
        self.configure = QPushButton("ADVANCED CONNECTION...")
        self.configure.clicked.connect(self._configure_database)
        layout.addWidget(self.configure)
        layout.addStretch(1)
        note = QLabel("Passwords are not stored by the application. Database credentials are saved in Windows Credential Manager.")
        note.setWordWrap(True)
        note.setObjectName("muted")
        layout.addWidget(note)
        auth.statusChanged.connect(self._refresh)
        auth.busyChanged.connect(self._refresh)
        self._pending_login = None
        auth.authenticated.connect(self._save_remembered_login)
        self._refresh()

    def choose_database(self):
        """11.0.0: the database picker (saved / found / create / join)."""
        try:
            from .qt_databases import DatabasePicker
        except ImportError:
            from qt_databases import DatabasePicker
        DatabasePicker(self.auth, self, on_advanced=self._configure_database).exec()
        self._refresh()

    def _offer_picker(self):
        """With no database configured, open the picker once, when the
        window is on screen (never for a window nobody sees). A saved one
        that can't be reached only shows its error (11.0.1)."""
        if (self.isVisible() and not self.auth.busy and not self._picker_offered
                and str(self.auth.status).startswith("DATABASE NOT CONFIGURED")):
            self._picker_offered = True
            QTimer.singleShot(0, self.choose_database)

    def showEvent(self, event):
        super().showEvent(event)
        self._offer_picker()

    def _database_text(self):
        if self._testing():
            source = (self._copy_info() or {}).get("source") or ""
            return "DATABASE: 🧪 TEST COPY" + (f" of {source}" if source else "")
        entry = db_registry.get_entry(db_registry.current_id()) if db_registry.current_id() else None
        if entry:
            return "DATABASE: " + db_registry.label(entry)
        return "DATABASE: none chosen"

    def _copy_info(self):
        try:
            return getattr(self.auth, "testCopyInfo", lambda: None)()
        except Exception:
            return None

    def _testing(self):
        """The TEST COPY is open."""
        return bool(getattr(self.auth, "testMode", False))

    def _refresh(self):
        testing = self._testing()
        info = self._copy_info() if testing else None
        busy = self.auth.busy
        self.database_line.setText(self._database_text())
        self.choose.setEnabled(not busy)
        self._offer_picker()
        if testing and info:
            made = str(info.get("made_at") or "")[:16].replace("T", " ")
            self.mode_help.setText(self.TEST_HELP.format(
                source=info.get("source") or "a database", made=made or "?", rows=info.get("rows") or "?",
                version=info.get("version") or "?"))
        self.mode_help.setVisible(bool(testing and info))
        self.status.setText(self.auth.status)
        self.status.setStyleSheet("color: #ffb347;" if testing or getattr(self.auth, "upgradePending", False)
                                  else "")
        bootstrap = self.auth.bootstrapRequired
        self.display_name.setVisible(bootstrap)
        self.confirm.setVisible(bootstrap)
        self.remember_login.setVisible(not bootstrap and not testing)
        self.submit.setEnabled(not busy)
        self.configure.setEnabled(not busy)
        self.submit.setText(
            "PLEASE WAIT..." if busy else
            "CREATE INITIAL ADMINISTRATOR" if bootstrap else
            "🧪 SIGN IN TO THE TEST COPY" if testing else
            "UPDATE THE DATABASE + SIGN IN (GM)" if getattr(self.auth, "upgradePending", False) else
            "AUTHENTICATE"
        )

    def _submit(self):
        if self.auth.busy:
            return
        if self._testing() and not self.auth.bootstrapRequired:
            self._pending_login = None              # (never remember a TEST COPY login)
            self.auth.login(self.username.text(), self.password.text())
            self.password.clear()
            return
        if getattr(self.auth, "upgradePending", False) and not self.auth.bootstrapRequired:
            answer = QMessageBox.question(
                self, "Update the main database?",
                f"This version updates the SHARED database ({self.auth.upgradeText}).\n\n"
                "After this, everyone has to install this version: the older one can't open the database "
                "any more.\n\nOnly the GM can do it.\n\nUpdate the database now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        if self.auth.bootstrapRequired:
            self.auth.createInitialAdmin(
                self.username.text(), self.display_name.text(),
                self.password.text(), self.confirm.text(),
            )
        else:
            self._pending_login = (
                self.username.text(), self.password.text(),
                self.remember_login.isChecked(),
            )
            self.auth.login(self.username.text(), self.password.text())
        self.password.clear()
        self.confirm.clear()

    def _save_remembered_login(self):
        if self._pending_login is None or getattr(self.auth, "testMode", False):
            self._pending_login = None              # (a TEST COPY login never touches the remembered one)
            return
        username, password, remember = self._pending_login
        self._pending_login = None
        try:
            save_remembered_login(username, password, remember)
        except ValueError as exc:
            QMessageBox.warning(
                self, "Login succeeded", f"Could not save the remembered login: {exc}"
            )

    def _configure_database(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("PostgreSQL connection")
        form = QFormLayout(dialog)
        defaults = {key: default_connection_settings()[key]
                    for key in ("host", "port", "database", "username")}
        saved_tls_mode = default_connection_settings()["sslmode"]
        saved_credential = ""
        profile_warning = ""
        try:
            saved = saved_connection_settings()
            if saved:
                from urllib.parse import urlsplit
                parsed = urlsplit(saved[0])
                defaults.update({
                    "host": parsed.hostname or defaults["host"],
                    "port": str(parsed.port or 5432),
                    "database": (parsed.path or "").lstrip("/") or defaults["database"],
                    "username": parsed.username or defaults["username"],
                })
                saved_tls_mode = str(saved[1])
                saved_credential = saved_password(defaults["username"]) or ""
        except (OSError, ValueError, TypeError) as exc:
            profile_warning = str(exc)
        if profile_warning:
            warning = QLabel(profile_warning)
            warning.setWordWrap(True)
            warning.setObjectName("status")
            form.addRow(warning)
        fields = {}
        for key in ("host", "port", "database", "username"):
            field = QLineEdit(defaults[key])
            fields[key] = field
            form.addRow(key.title(), field)
        password = QLineEdit()
        password.setEchoMode(QLineEdit.EchoMode.Password)
        password.setPlaceholderText("Database password (saved value is prefilled)")
        password.setText(saved_credential)
        form.addRow("Password", password)
        sslmode = QComboBox()
        sslmode.addItems(["verify-full", "verify-ca", "require"])
        sslmode.setCurrentText(saved_tls_mode)
        form.addRow("TLS mode", sslmode)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) == QDialog.DialogCode.Accepted:
            self.auth.configureDatabase(
                fields["host"].text(), fields["port"].text(),
                fields["database"].text(), fields["username"].text(),
                password.text(), sslmode.currentText(),
            )


# A custom die without an attack shape is still aimed on the map: a click
# on someone (any distance, over walls), then it rolls on them.
PICK_SOMEONE = {"tipo": "PROJETIL", "mira": "ALVO", "alcance": 60, "alcance_min": 1, "trajetoria": "ARCO",
                "colisao": "IGNORA", "aoe": "UNICO", "raio": 0}

UPDATE_CHECK_MS = 10 * 60 * 1000  # 10.22: how often a PC looks for a newer published version
RECENT_ACTIONS = 3                # 10.22: lines of the short log under the round
_RECENT_ICONS = (
    ("DEFEATED", "☠"), ("healed", "💚"), (" hit ", "💥"), ("damage", "💥"), ("strikes back", "↩"),
    ("ESQUIVA", "🛡"), ("BLOQUEIO", "🛡"), ("CONTRA", "🛡"), ("react", "🛡"), ("Pele de Aço", "🛡"),
    ("nothing there", "💨"), ("attacks", "⚔"), ("uses", "⚔"), ("tries", "⚔"), ("follows", "👣"),
    ("carries", "🫂"), ("puts", "⬇"), ("moves", "👣"), ("ROUND", "⏱"), ("turn", "⏱"), ("FV", "💡"),
)
GM_ONLY_MARK = "🔒 "               # (battle.GM_ONLY: lines only the GM's log shows)
_RECENT_SKIP = ("joined", "rolled initiative", "Waiting for initiative", "acts at", "may react to")


def recent_actions(log, count=RECENT_ACTIONS):
    """10.22: the battle's last actions, short: no time, an icon, cut to one
    line (setup lines like 'joined' are left out)."""
    lines = []
    for line in reversed(list(log or [])):
        text = str(line)
        secret = text.startswith(GM_ONLY_MARK)
        text = re.sub(r"^\d{1,2}:\d{2}\s+", "", text[len(GM_ONLY_MARK):] if secret else text).strip()
        if secret:
            text = re.sub(r"^\d{1,2}:\d{2}\s+", "", text).strip()
        if not text or any(word in text for word in _RECENT_SKIP):
            continue
        icon = "🔒" if secret else next((mark for word, mark in _RECENT_ICONS if word in text), "•")
        text = text.replace(" // ", " · ")
        if len(text) > 110:
            text = text[:108] + "…"
        lines.append(f"{icon} {text}")
        if len(lines) >= count:
            break
    return lines


BATTLE_FULL_RELOAD_SECONDS = 15   # 10.22: the battle reloads at least this often while watched
CHAT_RELOAD_SECONDS = 6           # 10.22: a conversation whose first load never came back loads again


class _QuietLabel(QLabel):
    """10.23: a hint line that hides itself while it has nothing to say."""

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))


# 10.24.1: what a TURN ORDER card shows (qt_turnorder.TurnCard): a change of any other field (a pin
# moved...) doesn't make the cards again.
TURN_CARD_FIELDS = ("id", "name", "kind", "state", "hp", "max_hp", "initiative", "conditions", "actions",
                    "move_left", "move_speed", "awaiting_roll", "hidden")


class MainWindow(QMainWindow):
    webhookError = Signal(str)

    def __init__(self, auth):
        super().__init__()
        self.auth = auth
        self.db = auth._db
        self.user = auth._user
        self.operations = OperationService(self.db)
        self.battle = systems.battle_service(self.db)
        self.operations._battles = self.battle
        self.dnd_panel = None                # 11.1: the side panel of a D&D battle
        self.sheets = SheetService(self.db, player_requests=True)    # 10.23: players ask the GM
        self.inventory = InventoryService(self.db)
        self.updates = updater.UpdateService(self.db)
        self.layouts = LayoutService(self.db)
        self.research = ResearchService(self.db)
        self._research_state = None
        self._research_view_user = None
        self._research_tree_key = None      # the skill tree on screen
        self._research_shown_for = None     # whose research is on screen (bursts only for the same agent)
        self.crt_sounds = CRTSounds()
        self._selected_document = None
        self._selected_conversation = None
        self._message_max_id = 0
        self._rows = {}
        self._map_detail_splitters = {}
        # Set before any page refresh can complete (refresh results read it).
        self._overview_notifications_loaded = False
        # 11.0.0 Phase 2: the database's game system (Motus Ultimatum for
        # every database made before 11.0.0) decides which pages exist.
        self.system = systems.system_of(self.db)
        self.setWindowTitle(f"LSH DATA BANK // {self.system.name.upper()} // OPERATIONS TERMINAL // v{app_version()}")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("lshMainWindow")
        # The window is opaque: a translucent one is a "layered" window on
        # Windows, redrawn in software on every step of a resize (it lagged,
        # flashed and jumped). The monitor's rounded corners are a window
        # mask instead (see _update_window_mask).
        self.resize(1280, 820)
        self._resize_cursor_edges = None
        self._overlays_pending = False
        self.monitor_frame = CRTMonitorFrame()
        monitor_layout = QVBoxLayout(self.monitor_frame)
        monitor_layout.setContentsMargins(0, 0, 0, 0)
        monitor_layout.setSpacing(0)
        self.title_bar = WindowTitleBar(self)
        monitor_layout.addWidget(self.title_bar)
        self.window_shell = QWidget()
        self.window_shell.setObjectName("crtShell")
        shell_layout = QVBoxLayout(self.window_shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        monitor_layout.addWidget(self.window_shell, 1)
        self.monitor_frame.screen_widget = self.window_shell
        self.crt_frame_header = QLabel("LSH // PHOSPHOR DISPLAY // MODEL CRT-84")
        self.crt_frame_header.setObjectName("crtFrameHeader")
        self.crt_frame_header.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.crt_frame_header.hide()
        shell_layout.addWidget(self.crt_frame_header)
        container = QWidget()
        self.workspace_tabs = QTabWidget()
        shell_layout.addWidget(self.workspace_tabs, 1)
        self.app_status_bar = QStatusBar()
        self.app_status_bar.setObjectName("appStatusBar")
        self.app_status_bar.setSizeGripEnabled(True)
        self.app_status_label = QLabel(auth.status)
        self.app_status_label.setObjectName("appStatus")
        self.app_status_bar.addPermanentWidget(self.app_status_label)
        # 10.22: UPDATES: the GM publishes the newest installer, every PC installs it from here.
        self.update_button = QPushButton("⬆ UPDATE")
        self.update_button.setStyleSheet("QPushButton { color: #10200f; background: #8ff0b6; font-weight: 800; "
                                         "padding: 1px 10px; border-radius: 3px; }")
        self.update_button.clicked.connect(self._update_dialog)
        self.update_button.hide()
        self.app_status_bar.addPermanentWidget(self.update_button)
        self.app_version_label = QPushButton(f"v{app_version()}")
        self.app_version_label.setObjectName("appStatus")
        self.app_version_label.setFlat(True)
        self.app_version_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.app_version_label.setStyleSheet("QPushButton { border: none; padding: 0 4px; background: transparent; }")
        self.app_version_label.setToolTip(f"LSH DATA BANK version // {self.system.name} // click: UPDATES")
        self.app_version_label.clicked.connect(self._update_dialog)
        self.app_status_bar.addPermanentWidget(self.app_version_label)
        self.test_mode = bool(getattr(auth, "testMode", False))
        if self.test_mode:
            # 10.22: never mistake the TEST COPY for the players' database.
            # 10.22.1: the name in the title tells the test windows apart, and
            # the GM's badge opens 🧪 TEST TOOLS (more windows, what to try).
            who = str(self.user.get("display_name") or self.user.get("username") or "")
            self.setWindowTitle(f"🧪 TEST COPY // {who} // LSH DATA BANK v{app_version()}")
            admin = is_admin_role(self.user.get("role"))
            self.test_copy_badge = QPushButton("🧪 TEST COPY // TEST TOOLS" if admin
                                               else f"🧪 TEST COPY // {who}")
            self.test_copy_badge.setStyleSheet(
                "QPushButton { color: #1a1206; background: #ffb347; font-weight: 800; padding: 1px 8px;"
                " border-radius: 3px; border: none; }")
            self.test_copy_badge.setToolTip(
                "A private copy of the database on this PC: the players don't see it.\n"
                + ("Click: open more windows as the players, and the list of what to try.\n" if admin else "")
                + "Sign out and CHOOSE DATABASE to play for real.")
            if admin:
                self.test_copy_badge.setCursor(Qt.CursorShape.PointingHandCursor)
                self.test_copy_badge.clicked.connect(self._test_tools)
            self.app_status_bar.addPermanentWidget(self.test_copy_badge)
        shell_layout.addWidget(self.app_status_bar)
        self.setCentralWidget(self.monitor_frame)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(220)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(18, 22, 18, 18)
        self.sidebar_logo = QLabel("LSH\nDATA BANK")
        self.sidebar_logo.setObjectName("title")
        side.addWidget(self.sidebar_logo)
        self.sidebar_version = QLabel(f"BUILD {app_version()}")
        self.sidebar_version.setObjectName("muted")
        side.addWidget(self.sidebar_version)
        self.sidebar_system = QLabel(self.system.name.upper())
        self.sidebar_system.setObjectName("muted")
        self.sidebar_system.setToolTip(self.system.description)
        side.addWidget(self.sidebar_system)
        self._sidebar_compact = None
        self.nav = PageNav()
        self.nav.setObjectName("nav")
        self.pages = QStackedWidget()
        preferences = load_app_preferences()
        self._display_preferences = preferences
        self._avatars = AvatarCache()             # profile pictures (messenger, notifications)
        BattleBoard.wheel_mode = preferences.get("map_wheel", "GOOGLE")
        BoardFx.enabled = bool(preferences.get("battle_animations", True))
        smooth_scroll.install(QApplication.instance()).enabled = bool(preferences.get("smooth_scroll", True))
        self.themes = {**THEMES, **preferences.get("custom_themes", {})}
        self._current_theme = preferences.get("crt_palette", "Classic Green")
        self.page_names = [
            "OVERVIEW", "DOCUMENTS", "OPERATIONS", "OPERATIONS MAP", "MESSAGES",
            "RESOURCES", "NOTIFICATIONS", "ADMINISTRATION", "PREFERENCES",
            "SESSION", "FICHAS", "RESEARCH", "SOUNDBOARD", "MAP EDITOR",
        ]
        if is_admin_role(self.user["role"]):
            self.page_names[3] = "ADMIN MAP"
        else:
            # Players never pick battles: BATTLE shows up only while the GM
            # runs one inside their open operation.
            self.page_names[9] = "BATTLE"
        self.page_names[4] = "MESSENGER"
        self.page_widgets = [
            self._overview_page(), self._documents_page(), self._operations_page(),
            self._map_page(), self._messages_page(), self._resources_page(),
            self._notifications_page(), self._admin_page(), self._preferences_page(),
            self._session_page(), self._fichas_page(), self._research_page(), self._soundboard_page(),
            self._layout_page(),
        ]
        for page in self.page_widgets:
            self.pages.addWidget(page)
        self.nav.add_pages(self.page_names)
        if not is_admin_role(self.user["role"]) and int(self.user["clearance"]) < 4:
            self.nav.setRowHidden(7, True)
        if not is_admin_role(self.user["role"]):
            self.nav.setRowHidden(9, True)
            self.nav.setRowHidden(12, True)  # SOUNDBOARD: GM only
            self.nav.setRowHidden(13, True)  # MAP EDITOR: GM only
        apply_system_pages(self.nav, self.system)
        side.addWidget(self.nav, 1)
        self.nav.pageChanged.connect(self._navigate)
        side.addWidget(QLabel(f"{self.user['display_name']} // {self.user['role']}"))
        logout = QPushButton("LOGOUT")
        logout.clicked.connect(self.auth.logout)
        side.addWidget(logout)
        layout.addWidget(self.sidebar)
        content = QVBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        self.page_title = QLabel("OVERVIEW")
        self.page_title.setObjectName("pageTitle")
        self.page_title.setContentsMargins(24, 16, 20, 16)
        # Every page already opens with its own section title + description,
        # so this bar only repeated it and cost ~50 px of height.
        self.page_title.hide()
        content.addWidget(self.page_title)
        content.addWidget(self.pages, 1)
        layout.addLayout(content, 1)
        self.workspace_tabs.addTab(container, "WORKSPACE")
        self.console_output = QPlainTextEdit()
        self.console_output.setReadOnly(True)
        self.console_output.setObjectName("consoleOutput")
        self.console_input = QLineEdit()
        self.console_input.setObjectName("consoleInput")
        self.console_input.setPlaceholderText("Enter HELP for commands")
        self.console_input.returnPressed.connect(self.execute_console_command)
        self._easter_egg = None
        self._easter_egg_loading = False
        self._easter_egg_timer = QTimer(self)
        self._easter_egg_timer.timeout.connect(self._easter_egg_tick)
        self._easter_egg_loader = _EasterEggLoader(self)
        self._easter_egg_loader.finished.connect(self._easter_egg_loaded)
        stop_egg = QShortcut(QKeySequence("Escape"), self.console_input)
        stop_egg.activated.connect(self._stop_easter_egg)
        console = QWidget()
        console_layout = QVBoxLayout(console)
        console_layout.setContentsMargins(22, 18, 22, 22)
        console_layout.addWidget(QLabel("LSH // COMMAND CONSOLE"))
        console_layout.addWidget(self.console_output, 1)
        command_row = QHBoxLayout()
        command_row.addWidget(QLabel(">"))
        command_row.addWidget(self.console_input, 1)
        console_layout.addLayout(command_row)
        self.workspace_tabs.addTab(console, "CONSOLE")
        self.crt_overlays = [
            CRTOverlay(
                self,
                self.themes.get(
                    self._current_theme, THEMES["Classic Green"]
                )["accent"],
                preferences["crt_intensity"],
                preferences["crt_grain"],
                preferences["crt_vignette"],
                preferences["crt_chroma"],
                preferences["crt_scanlines"],
                preferences["crt_scanline_thickness"],
                preferences.get("crt_curvature", 50),
            ),
        ]
        self._crt_enabled = preferences["crt_filter"]
        if self._crt_enabled:
            # Start with the tube dark: the first frame on screen is black
            # glass and the power-on sweep opens it, instead of the plain
            # UI appearing first and then blinking off and on.
            for overlay in self.crt_overlays:
                overlay.power = 0.0
        self._crt_text_chroma_effects = {}
        self._apply_crt_text_chroma(preferences["crt_text_chroma"])
        for page in (self, container, console, self.window_shell):
            page.installEventFilter(self)
        self.workspace_tabs.currentChanged.connect(self._workspace_tab_changed)
        self.webhookError.connect(
            lambda error: self.app_status_bar.showMessage(
                f"MISSION WEBHOOK FAILED // {error}", 10000
            )
        )
        self._set_crt_window_style(self._crt_enabled)
        self._position_crt_overlays()
        self.console_write("LSH DATA BANK // SECURE CONSOLE READY")
        self.console_write("Type HELP to list available commands.")
        self.nav.setCurrentRow(0)
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(2000)
        self.poll_timer.timeout.connect(self._poll_messages)
        self.poll_timer.start()
        # One cheap activity check (ids/counts only) replaces the old 30 s
        # full notification download; lists load only when something changed.
        self.notification_timer = QTimer(self)
        self.notification_timer.setInterval(10000)
        self.notification_timer.timeout.connect(self._poll_notifications)
        self.notification_timer.start()
        self._activity = {}
        self._online_user_ids = set()      # (filled by the first heartbeat / contact list)
        self._conversation_rows = []       # (filled when the messenger loads its contacts)
        self.presence_timer = QTimer(self)
        self.presence_timer.setInterval(5000)
        self.presence_timer.timeout.connect(self._heartbeat_presence)
        self.presence_timer.start()
        self.session_timer = QTimer(self)
        self.session_timer.setInterval(2000)
        self.session_timer.timeout.connect(self._poll_session)
        self.session_timer.start()
        self.map_refresh_timer = QTimer(self)
        self.map_refresh_timer.setInterval(8000)
        self.map_refresh_timer.timeout.connect(self._auto_refresh_map)
        self.map_refresh_timer.start()
        self._published_update = None
        self.update_timer = QTimer(self)
        self.update_timer.setInterval(UPDATE_CHECK_MS)
        self.update_timer.timeout.connect(self._check_update)
        self.update_timer.start()
        QTimer.singleShot(4000, self._check_update)
        QTimer.singleShot(1000, self._heartbeat_presence)
        self._overlay_pages = (self.workspace_tabs.widget(0), self.workspace_tabs.widget(1))
        QApplication.instance().installEventFilter(self)

    def _poll(self, key, operation, success, label="REFRESH", on_error=None):
        """10.22: run a background refresh on the refresh lane (beside the
        user's own request: see AuthController.run_poll). Without that lane
        (an older controller / the tests) it is a quiet request as before."""
        lane = getattr(self.auth, "run_poll", None)
        if lane is None:
            if getattr(self.auth, "busy", False):
                return False
            return self._run(operation, success, label, quiet=True, on_error=on_error)

        def failed(error):
            self.app_status_bar.showMessage(f"{label} FAILED // {error}", 5000)
            if on_error is not None:
                on_error()

        return lane(key, operation, success, failed)

    def _poll_latest(self, key, operation, success, label="REFRESH", stale=None):
        """10.24.1: ``_poll`` that never loses a call. A call made while the same refresh is still
        on its way (it used to be dropped: the board after a move came only with the next poll)
        runs again as soon as that one ends. ``stale()`` (a token): when it changed while the
        refresh ran — the user did something meanwhile — the result may predate it (a moved pin
        jumped back for 2 s): it isn't shown, the refresh runs again. Only the user's own actions
        change it, so this can't go on forever."""
        again = self.__dict__.setdefault("_poll_again", {})
        mark = stale() if stale is not None else None

        def finished(result):
            rerun = again.pop(key, None)
            if stale is not None and stale() != mark:
                self._poll_latest(key, *(rerun or (operation, success, label, stale)))
                return
            success(result)
            if rerun is not None:
                self._poll_latest(key, *rerun)

        def failed():
            rerun = again.pop(key, None)
            if rerun is not None:
                self._poll_latest(key, *rerun)

        if self._poll(key, operation, finished, label, on_error=failed) is False and self._poll_lane() \
                and key in getattr(self.auth, "_polls", {}):
            again[key] = (operation, success, label, stale)
            return False
        return True

    def _user_acted(self):
        """10.24.1: the user's own requests, counted when sent and when done (see _poll_latest)."""
        self._user_actions = getattr(self, "_user_actions", 0) + 1

    # ------------------------------------------------------------ 10.22 UPDATES
    def _test_tools(self):
        """10.22.1 🧪 TEST TOOLS (GM, on the TEST COPY only)."""
        if not getattr(self, "test_mode", False) or not is_admin_role(self.user.get("role")):
            return
        dialog = getattr(self, "_test_tools_dialog", None)
        if dialog is None:
            try:
                from .qt_test_tools import TestToolsDialog
            except ImportError:
                from qt_test_tools import TestToolsDialog
            dialog = TestToolsDialog(self, self.db, self.user, self._run)
            self._test_tools_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _check_update(self):
        if not getattr(self.auth, "sessionActive", False) or not updates_enabled(getattr(self, "test_mode", False),
                                                                                         self.db):
            return
        self._poll("update-check", self.updates.published, self._update_found, "CHECKING FOR UPDATES")

    def _update_found(self, info):
        self._published_update = info
        newer = bool(info) and updater.is_newer(info["version"], app_version())
        self.update_button.setVisible(newer and updates_enabled(getattr(self, "test_mode", False), self.db))
        if newer:
            self.update_button.setText(f"⬆ UPDATE {info['version']}")
            self.update_button.setToolTip(f"LSH {info['version']} is out" + (f": {info['notes']}" if info.get("notes")
                                                                             else "") + "\nClick to install it")
            if getattr(self, "_announced_update", None) != info["version"]:
                self._announced_update = info["version"]
                self.app_status_bar.showMessage(f"⬆ LSH {info['version']} IS OUT // click UPDATE (bottom right)",
                                                12000)

    def _update_dialog(self):
        info = self._published_update
        admin = is_admin_role(self.user["role"])
        dialog = QDialog(self)
        dialog.setWindowTitle("UPDATES")
        layout = QVBoxLayout(dialog)
        newer = bool(info) and updater.is_newer(info["version"], app_version())
        text = f"This PC: LSH {app_version()}\n"
        if info:
            text += (f"Published by the GM: LSH {info['version']}" + (f" ({info['published_at'][:10]})"
                                                                    if info.get("published_at") else "")
                     + (f"\n{info['notes']}" if info.get("notes") else "")
                     + ("\n\nA newer version is ready: INSTALL downloads it, checks it and installs it; LSH "
                        "closes and opens again by itself." if newer else "\n\nYou have the newest version."))
        else:
            text += "No update published yet."
        text += "\n\n" + update_source_note(getattr(self, "test_mode", False), channel.is_dev(),
                                             updates_enabled(False, self.db))
        allowed = updates_enabled(getattr(self, "test_mode", False), self.db)
        label = QLabel(text)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(label)
        buttons = QHBoxLayout()
        if newer and allowed:
            install = QPushButton(f"⬇ INSTALL {info['version']}")
            install.clicked.connect(lambda: (dialog.accept(), self._install_update(info)))
            buttons.addWidget(install)
        if allowed:
            check = QPushButton("CHECK NOW")
            check.clicked.connect(lambda: (dialog.accept(), self._check_update()))
            buttons.addWidget(check)
        if admin and allowed:
            publish = QPushButton("📢 PUBLISH AN UPDATE…")
            publish.setToolTip("Tell every PC where the new installer is (Google Drive, a tailnet PC, a shared folder)")
            publish.clicked.connect(lambda: (dialog.accept(), self._publish_update_dialog()))
            buttons.addWidget(publish)
            if info:
                withdraw = QPushButton("WITHDRAW")
                withdraw.setToolTip("Stop offering it")
                withdraw.clicked.connect(lambda: (dialog.accept(), self._run(
                    lambda: self.updates.withdraw(int(self.user["id"])),
                    lambda _r: self._update_found(None), "WITHDRAWING THE UPDATE")))
                buttons.addWidget(withdraw)
        close = QPushButton("CLOSE")
        close.clicked.connect(dialog.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        _exec_dialog(dialog)

    def _publish_update_dialog(self):
        info = self._published_update or {}
        dialog = QDialog(self)
        dialog.setWindowTitle("PUBLISH AN UPDATE")
        dialog.resize(620, 0)
        form = QFormLayout(dialog)
        hint = QLabel(
            "1. Build the new version (dist-X\\LSH-Setup.exe) and test it in the dev build.\n"
            "2. Put LSH-Setup.exe where every PC can get it: Google Drive (share: anyone with the link), a PC "
            "on the tailnet serving it (http://pc.tailXXXX.ts.net:8000/LSH-Setup.exe) or a shared folder "
            "(\\\\PC\\lsh\\LSH-Setup.exe).\n"
            "3. Pick the same file here (its SHA-256 makes sure every PC installs exactly it), paste the link, "
            "PUBLISH.\nRemember: a version that changes the database needs everyone on it.")
        hint.setWordWrap(True)
        form.addRow(hint)
        version = QLineEdit(info.get("version") if updater.is_newer(info.get("version"), app_version())
                            else app_version())
        form.addRow("VERSION", version)
        link = QLineEdit(info.get("url", ""))
        link.setPlaceholderText("https://drive.google.com/file/d/…/view?usp=sharing")
        form.addRow("LINK", link)
        digest = QLineEdit(info.get("sha256", ""))
        digest.setPlaceholderText("computed from the file")
        size = {"value": int(info.get("size") or 0)}
        pick = QPushButton("PICK THE FILE (LSH-Setup.exe)…")

        def picked():
            path, _ = QFileDialog.getOpenFileName(dialog, "LSH-Setup.exe", "", "Installer (*.exe)")
            if not path:
                return
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                value, length = updater.copy_for_publishing(path)
            except (ValueError, OSError, updater.DownloadError) as exc:
                QMessageBox.warning(dialog, "Publish", str(exc))
                return
            finally:
                QApplication.restoreOverrideCursor()
            digest.setText(value)
            size["value"] = length
            match = re.search(r"dist-(\d+\.\d+\.\d+)", path.replace("\\", "/"))
            if match:
                version.setText(match.group(1))

        pick.clicked.connect(picked)
        row = QHBoxLayout()
        row.addWidget(digest, 1)
        row.addWidget(pick)
        form.addRow("SHA-256", row)
        notes = QLineEdit(info.get("notes", ""))
        notes.setPlaceholderText("What is new (shown to the players)")
        form.addRow("NOTES", notes)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("📢 PUBLISH")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        if not digest.text().strip() and QMessageBox.question(
                self, "Publish", "No SHA-256: the PCs can't check that the download is really your installer. "
                                 "Publish anyway?") != QMessageBox.StandardButton.Yes:
            return
        actor = int(self.user["id"])
        values = (version.text(), link.text(), digest.text(), notes.text(), size["value"])
        self._run(lambda: self.updates.publish(actor, *values),
                  lambda _r: (self.app_status_bar.showMessage(f"📢 LSH {values[0]} published // the PCs see it within "
                                                              "10 minutes (or CHECK NOW)", 10000),
                              self._check_update()), "PUBLISHING THE UPDATE")

    def _install_update(self, info):
        """Download, check (SHA-256) and run the published installer; LSH
        closes and the installer opens the new version."""
        target = updater.download_folder() / f"LSH-Setup-{info['version']}.exe"
        state = {"done": 0, "total": int(info.get("size") or 0), "error": None, "finished": False, "cancel": False,
                 "phase": "download"}

        def work():
            try:
                updater.download(info["url"], target,
                                 progress=lambda done, total: state.update(done=done, total=total or state["total"]),
                                 cancelled=lambda: state["cancel"])
                state["phase"] = "verify"
                updater.verify(target, info.get("sha256", ""))
            except Exception as exc:                      # (shown to the user below)
                state["error"] = str(exc)
            state["finished"] = True

        progress = QProgressDialog(f"Downloading LSH {info['version']}…", "Cancel", 0, 1000, self)
        progress.setWindowTitle("UPDATE")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.canceled.connect(lambda: state.update(cancel=True))
        worker = threading.Thread(target=work, daemon=True)
        timer = QTimer(progress)

        def tick():
            total = state["total"]
            if total:
                progress.setValue(min(999, int(1000 * state["done"] / total)))
            progress.setLabelText(("Checking the file…" if state["phase"] == "verify" else
                                   f"Downloading LSH {info['version']}… {state['done'] // 1_000_000} MB"
                                   + (f" of {total // 1_000_000} MB" if total else "")))
            if not state["finished"]:
                return
            timer.stop()
            progress.close()
            if state["error"]:
                if not state["cancel"]:
                    QMessageBox.warning(self, "Update", state["error"])
                return
            if QMessageBox.question(self, "Update", f"LSH {info['version']} is ready. Install it now? LSH closes "
                                                    "and opens again by itself.") \
                    != QMessageBox.StandardButton.Yes:
                return
            try:
                updater.launch_installer(target)
            except (OSError, updater.DownloadError) as exc:
                QMessageBox.warning(self, "Update", f"Couldn't start the installer: {exc}\nIt is in {target}.")
                return
            QApplication.quit()

        timer.timeout.connect(tick)
        timer.start(200)
        worker.start()
        progress.show()

    def _poll_lane(self):
        return getattr(self.auth, "run_poll", None) is not None

    def _heartbeat_presence(self):
        if not getattr(self.auth, "sessionActive", False):
            return
        self._poll("presence", self._heartbeat_and_get_presence, self._presence_updated,
                   "UPDATING ONLINE PRESENCE")

    def _presence_updated(self, result):
        online_user_ids, account = result
        if account is not None and not self._refresh_account(account):
            return
        self._online_user_ids = set(online_user_ids)
        if self.nav.currentRow() == 3:
            self._update_attendee_presence(self._online_user_ids)
        elif self.nav.currentRow() == 4:
            self._update_conversation_presence(self._online_user_ids)

    def _heartbeat_and_get_presence(self):
        return self.operations.heartbeat(int(self.user["id"]), stale_after=15)

    # What the session keeps of the account: refreshed with every heartbeat,
    # so a clearance / division / role change applies within seconds (the
    # document list filters on these) instead of at the next login.
    ACCOUNT_FIELDS = ("display_name", "rank", "credit_grade", "division", "clearance", "role")

    def _refresh_account(self, account):
        """False (and logged out) when the account was disabled or removed
        while logged in; it used to keep full access until LSH was closed."""
        if not account or not account.get("active"):
            if getattr(self, "_account_closed", False):
                return False
            self._account_closed = True
            QMessageBox.warning(self, "Account disabled",
                                "This account was disabled by an administrator. You have been logged out.")
            self.auth.logout()
            return False
        for field in self.ACCOUNT_FIELDS:
            if field in account:
                self.user[field] = account[field]
        return True

    def _navigate(self, index):
        if 0 <= index < self.pages.count():
            self.pages.setCurrentIndex(index)
            self.page_title.setText(self.page_names[index])
            self._apply_crt_text_chroma(self._crt_text_chroma_amount())
            if index == 1:
                self.refresh_documents()
            elif index == 2:
                self.refresh_operations()
            elif index == 3:
                self.refresh_map()
            elif index == 4:
                self.refresh_conversations()
            elif index == 5:
                self.refresh_resources()
            elif index == 6:
                self.refresh_notifications()
            elif index == 7:
                self.refresh_users()
            elif index == 0:
                self.refresh_operations()
            elif index == 9:
                self.refresh_sessions()
            elif index == 10:
                self.refresh_fichas()
            elif index == 11:
                self.refresh_research()
            elif index == 12 and is_admin_role(self.user["role"]):
                self.soundboard_view.refresh()
            elif index == 13 and is_admin_role(self.user["role"]):
                self.layout_editor.refresh()

    # ------------------------------------------------------------ easter eggs
    def _play_easter_egg(self, kind):
        if self._easter_egg is not None or self._easter_egg_loading:
            self.console_write("A signal is already playing. Type STOP (or press ESC).")
            return
        self._easter_egg_loading = True
        self.console_write(f"{easter_eggs.EGGS[kind]['title']} // TUNING IN...")
        cache = easter_eggs.CACHE_DIR / easter_eggs.EGGS[kind]["cache"]
        if not cache.exists():
            self.console_write("First play downloads the frames once (a few seconds); later plays work offline.")
        loader = self._easter_egg_loader

        def work():
            try:
                frames = easter_eggs.load_frames(kind)
            except Exception as exc:  # noqa: BLE001 - shown in the console
                loader.finished.emit(kind, None, str(exc) or type(exc).__name__)
            else:
                loader.finished.emit(kind, frames, "")

        threading.Thread(target=work, name="lsh-easter-egg", daemon=True).start()

    def _easter_egg_loaded(self, kind, frames, error):
        self._easter_egg_loading = False
        if error or not frames:
            self.console_write(f"[SIGNAL LOST] {error or 'no frames'} // connect to the internet once and try again.")
            return
        self.workspace_tabs.setCurrentIndex(1)
        output = self.console_output
        egg = easter_eggs.EGGS[kind]
        sample = frames[:: max(1, len(frames) // 40)]
        width = max(max(map(len, frame.split("\n"))) for frame in sample)
        height = max(frame.count("\n") + 1 for frame in sample) + 2
        saved = {"text": output.toPlainText(), "font": output.font(), "wrap": output.lineWrapMode(),
                 "sheet": output.styleSheet()}
        font = QFont("Consolas")
        font.setStyleHint(QFont.StyleHint.Monospace)
        viewport = output.viewport().size()
        size = 12.0
        while size > 3:
            font.setPointSizeF(size)
            metrics = QFontMetricsF(font)
            if (metrics.horizontalAdvance("M") * width <= viewport.width() - 8
                    and metrics.lineSpacing() * height <= viewport.height() - 8):
                break
            size -= 0.5
        output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        output.setFont(font)
        # The theme stylesheet pins the console at 11pt; this widget's own
        # sheet wins over it while the signal plays.
        output.setStyleSheet(f"font-family: Consolas, monospace; font-size: {size:g}pt;")
        self._easter_egg = {"frames": frames, "fps": egg["fps"], "title": egg["title"],
                            "start": time.monotonic(), "shown": -1, "saved": saved}
        self._easter_egg_timer.start(max(10, int(1000 / egg["fps"] / 2)))
        self._easter_egg_tick()

    def _easter_egg_tick(self):
        egg = self._easter_egg
        if egg is None:
            self._easter_egg_timer.stop()
            return
        frames = egg["frames"]
        index = easter_eggs.frame_at(time.monotonic() - egg["start"], egg["fps"], len(frames))
        if index is None:
            self._stop_easter_egg(finished=True)
            return
        if index == egg["shown"]:
            return
        egg["shown"] = index
        self.console_output.setPlainText(
            f"{egg['title']} // FRAME {index + 1}/{len(frames)} // ESC or STOP to end\n\n{frames[index]}"
        )

    def _stop_easter_egg(self, finished=False):
        egg = self._easter_egg
        if egg is None:
            return
        self._easter_egg = None
        self._easter_egg_timer.stop()
        output = self.console_output
        saved = egg["saved"]
        output.setStyleSheet(saved["sheet"])
        output.setFont(saved["font"])
        output.setLineWrapMode(saved["wrap"])
        output.setPlainText(saved["text"])
        output.verticalScrollBar().setValue(output.verticalScrollBar().maximum())
        self.console_write("[END OF TRANSMISSION]" if finished else "[SIGNAL STOPPED]")

    def console_write(self, text):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.console_output.appendPlainText(f"[{stamp}] {text}")

    def execute_console_command(self):
        command = self.console_input.text().strip()
        if not command:
            return
        self.console_input.clear()
        parts = command.split(maxsplit=1)
        action = parts[0].upper()
        argument = parts[1].strip() if len(parts) > 1 else ""
        if self._easter_egg is not None:
            # Any command ends the signal and gives the console back.
            self._stop_easter_egg()
            if action == "STOP":
                return
        self.console_write(f"> {command}")
        if action in systems.SYSTEM_COMMANDS and action not in self.system.console:
            self.console_write(f"{action} is not part of {self.system.name}.")
        elif action in ("HELP", "?"):
            self.console_write(console_help(self.system))
        elif action == "VERSION":
            self.console_write(f"LSH DATA BANK // VERSION {app_version()} // {self.system.name}")
        elif action == "STOP":
            self.console_write("Nothing is playing.")
        elif action == "STATUS":
            self.console_write(f"VERSION {app_version()} // {self.system.name}")
            self.console_write(self.auth.status)
            self.console_write(self.operation_status.text())
        elif action == "DATABASE":
            if argument.upper() in ("CONNECT", "STATUS", "TEST", "PING"):
                self._console_database_probe()
            elif argument:
                self.console_write("Usage: DATABASE [STATUS|CONNECT]")
            else:
                self.console_write(
                    f"DATABASE // {'CONNECTED' if self.db else 'DISCONNECTED'} // {self.auth.status}"
                )
                self.console_write("Run DATABASE CONNECT for a live connection check.")
        elif action == "WHOAMI":
            self.console_write(
                f"{self.user['display_name']} // {self.user['role']} // "
                f"CLEARANCE {self.user['clearance']} // {self.user.get('division') or 'GENERAL'}"
            )
        elif action == "OPEN":
            destinations = {
                "WORKSPACE": ("workspace", None),
                "MAP": ("page", 3),
                "ADMIN MAP": ("admin_map", None),
                "DOCUMENTS": ("page", 1),
                "OPERATIONS": ("page", 2),
                "MESSAGES": ("page", 4),
                "RESOURCES": ("page", 5),
                "NOTIFICATIONS": ("page", 6),
                "ADMIN": ("admin", 7),
                "PREFERENCES": ("page", 8),
                "SESSION": ("page", 9),
                "BATTLE": ("page", 9),
                "FICHAS": ("page", 10),
                "FICHA": ("page", 10),
                "RESEARCH": ("page", 11),
                "SOUNDBOARD": ("page", 12),
                "MUSIC": ("page", 12),
            }
            destination, row = destinations.get(
                argument.upper(), (None, None)
            )
            if destination is None:
                self.console_write("Unknown workspace. Type HELP for destinations.")
            elif (3 if destination == "admin_map" else row) not in self.system.pages | {None}:
                self.console_write(f"{argument.upper()} is not part of {self.system.name}.")
            elif destination == "admin_map":
                if is_admin_role(self.user["role"]):
                    self.nav.setCurrentRow(3)
                    self.workspace_tabs.setCurrentIndex(0)
                else:
                    self.console_write("ACCESS DENIED // administrator role required")
            elif destination == "workspace":
                self.workspace_tabs.setCurrentIndex(0)
            elif row is not None and self.nav.isRowHidden(row) and destination == "page":
                self.console_write("ACCESS DENIED // that workspace is not available to you")
            elif destination == "admin":
                if (
                    not is_admin_role(self.user["role"])
                    and int(self.user["clearance"]) < 4
                ):
                    self.console_write("ACCESS DENIED // administrator clearance required")
                else:
                    self.nav.setCurrentRow(row)
                    self.workspace_tabs.setCurrentIndex(0)
            else:
                self.nav.setCurrentRow(row)
                self.workspace_tabs.setCurrentIndex(0)
        elif action == "MAP":
            if argument.upper() == "ADMIN":
                if is_admin_role(self.user["role"]):
                    self.nav.setCurrentRow(3)
                    self.workspace_tabs.setCurrentIndex(0)
                else:
                    self.console_write("ACCESS DENIED // administrator role required")
            elif argument:
                self.console_write("Usage: MAP [ADMIN]")
            else:
                self.nav.setCurrentRow(3)
                self.workspace_tabs.setCurrentIndex(0)
        elif action in ("OPERATION", "OPERATIONS"):
            self.workspace_tabs.setCurrentIndex(0)
            self.nav.setCurrentRow(2)
        elif action in ("MISSION", "MISSIONS"):
            if is_admin_role(self.user["role"]):
                self.open_mission_bank()
            else:
                self.workspace_tabs.setCurrentIndex(0)
                self.nav.setCurrentRow(2)
        elif action == "ARSENAL":
            if is_admin_role(self.user["role"]):
                self.open_arsenal_admin()
            else:
                self.workspace_tabs.setCurrentIndex(0)
                self.nav.setCurrentRow(5)
        elif action == "MESSAGES":
            self.workspace_tabs.setCurrentIndex(0)
            self.nav.setCurrentRow(4)
        elif action in easter_eggs.ALIASES:
            self._play_easter_egg(easter_eggs.ALIASES[action])
        elif action == "LIST":
            if argument.upper() == "USERS":
                if is_admin_role(self.user["role"]) or int(self.user["clearance"]) >= 4:
                    self.workspace_tabs.setCurrentIndex(0)
                    self.nav.setCurrentRow(7)
                else:
                    self.console_write("ACCESS DENIED // administrator clearance required")
            else:
                self._list_console_documents(argument)
        elif action == "SEARCH":
            if not argument:
                self.console_write("Usage: SEARCH <text>")
            elif argument.upper() == "ALL":
                self._list_console_documents("ALL")
            else:
                self._run(
                    lambda: self.db.list_documents(
                        self.user, query=argument, limit=200
                    ),
                    lambda rows: self._write_document_listing(rows, "SEARCH RESULTS"),
                    "SEARCHING DOCUMENTS",
                )
        elif action == "READ":
            if not argument:
                self.console_write("Usage: READ <ID|title|template:number>")
            else:
                self._run(
                    lambda: self._resolve_document_reference(argument.strip("\"'")),
                    self._show_document,
                    "READING DOCUMENT",
                )
        elif action == "ADD":
            if argument.upper().startswith("TEMPLATE "):
                template_name = argument[9:].strip()
                self._run(
                    lambda: next(
                        (
                            template for template in self.db.list_templates()
                            if template["name"].casefold() == template_name.casefold()
                        ),
                        None,
                    ),
                    self._create_from_named_template,
                    "LOADING DOCUMENT TEMPLATE",
                )
            elif argument and argument.upper() not in DOC_TYPES:
                self.console_write("Usage: ADD [document type|TEMPLATE <name>]")
            else:
                self.create_document(argument.upper() if argument else None)
        elif action == "TEMPLATE":
            self._console_template_command(argument)
        elif action == "EDIT":
            if argument.isdigit():
                self._run(
                    lambda: self._get_accessible_document(int(argument)),
                    self._edit_document_record,
                    "LOADING DOCUMENT",
                )
            else:
                self.console_write("Usage: EDIT <document ID>")
        elif action == "DELETE":
            if argument.isdigit():
                document_id = int(argument)
                self._run(
                    lambda: self.db.delete_document(
                        document_id, int(self.user["id"])
                    ),
                    lambda _result: self.refresh_documents(),
                    "DELETING DOCUMENT",
                )
            else:
                self.console_write("Usage: DELETE <document ID>")
        elif action == "TRASH":
            self.open_document_trash()
        elif action == "RESTORE":
            if not is_admin_role(self.user["role"]):
                self.console_write("ACCESS DENIED // administrator role required")
            elif not argument.isdigit():
                self.console_write("Usage: RESTORE <document ID>")
            else:
                self._run(
                    lambda: self.db.restore_document(
                        int(argument), int(self.user["id"])
                    ),
                    lambda restored: self.console_write(
                        "Document restored." if restored else "No deleted document with that ID."
                    ),
                    "RESTORING DOCUMENT",
                )
        elif action in ("USER", "USERS"):
            if is_admin_role(self.user["role"]) or int(self.user["clearance"]) >= 4:
                self.workspace_tabs.setCurrentIndex(0)
                self.nav.setCurrentRow(7)
            else:
                self.console_write("ACCESS DENIED // administrator clearance required")
        elif action == "REFRESH":
            self._refresh_all()
            self.console_write("Refresh requested.")
        elif action == "THEME":
            index = self.theme_selector.findText(
                argument, Qt.MatchFlag.MatchFixedString
            )
            if index < 0:
                self.console_write("Unknown theme. Available: " + ", ".join(self.themes))
            else:
                self.theme_selector.setCurrentIndex(index)
                self.apply_selected_theme()
        elif action == "CRT":
            value = argument.upper()
            enabled = not self.crt_toggle.isChecked() if value in ("", "TOGGLE") else value in ("ON", "ENABLE", "ENABLED")
            if value not in ("", "TOGGLE", "ON", "ENABLE", "ENABLED", "OFF", "DISABLE", "DISABLED"):
                self.console_write("Usage: CRT [ON|OFF|TOGGLE]")
            else:
                self.crt_toggle.setChecked(enabled)
        elif action == "PREFERENCES":
            self.workspace_tabs.setCurrentIndex(0)
            self.nav.setCurrentRow(8)
        elif action == "CLEAR":
            self.console_output.clear()
        elif action in ("AUDIT_LOG", "AUDIT"):
            self.open_audit_log()
        elif action == "HISTORY":
            if not is_admin_role(self.user["role"]):
                self.console_write("ACCESS DENIED // administrator role required")
            elif not argument.isdigit():
                self.console_write("Usage: HISTORY <document ID>")
            else:
                self.show_document_history(int(argument))
        elif action == "DISCORD" and argument.upper() == "WEBHOOK":
            self.configure_webhooks()
        elif action == "LOGOUT":
            self.auth.logout()
        elif action in ("EXIT", "QUIT"):
            self.close()
        else:
            self.console_write("Unknown command. Type HELP for available commands.")

    def _get_accessible_document(self, document_id):
        document = self.db.get_document(document_id)
        if document is None or not self.db.can_access_document(self.user, document):
            # One message for both, like READ: "access denied" for an id that
            # doesn't exist was wrong, and telling them apart would let a
            # player probe which hidden document ids exist.
            raise PermissionError("Document not found or access denied.")
        return document

    def _resolve_document_reference(self, reference):
        reference = reference.strip().strip("\"'")
        document = None
        if reference.isdigit():
            document = self.db.get_document(int(reference))
        elif ":" in reference:
            template_name, separator, number = reference.rpartition(":")
            if separator and template_name.strip() and number.strip().isdigit():
                document = self.db.get_template_document(
                    template_name.strip(), int(number)
                )
        if document is None:
            candidates = self.db.list_documents(
                self.user, query=reference, limit=200
            )
            filename = (
                reference if reference.lower().endswith(".txt")
                else f"{reference}.txt"
            )
            exact = next(
                (
                    row for row in candidates
                    if row["title"].casefold() == reference.casefold()
                    or (
                        row["legacy_name"]
                        and row["legacy_name"].casefold()
                        in (reference.casefold(), filename.casefold())
                    )
                ),
                None,
            )
            if exact:
                document = self.db.get_document(int(exact["id"]))
        if not self.db.can_access_document(self.user, document):
            raise PermissionError("Document not found or access denied.")
        return document

    def _list_console_documents(self, argument):
        requested = argument.strip()
        doc_type = None
        template_name = None
        if requested and requested.upper() not in ("DOCUMENTS", "ALL"):
            normalized = requested.upper()
            if normalized in DOC_TYPES:
                doc_type = normalized
            else:
                def find_template():
                    return next(
                        (
                            template["name"]
                            for template in self.db.list_templates()
                            if template["name"].casefold() == requested.casefold()
                        ),
                        None,
                    )

                self._run(
                    find_template,
                    lambda name: self._load_console_document_list(
                        doc_type, name, requested
                    ),
                    "LOOKING UP DOCUMENT TEMPLATE",
                )
                return
        self._load_console_document_list(doc_type, template_name, requested)

    def _load_console_document_list(self, doc_type, template_name, requested):
        if requested and requested.upper() not in ("DOCUMENTS", "ALL") and not (
            doc_type or template_name
        ):
            self.console_write(
                "Unknown document type or template. Use LIST [type|template name]."
            )
            return
        self._run(
            lambda: self.db.list_documents(
                self.user, doc_type=doc_type, template_name=template_name,
                limit=500,
            ),
            lambda rows: self._write_document_listing(rows, "ACCESSIBLE DOCUMENTS"),
            "LOADING DOCUMENT LIST",
        )

    def _write_document_listing(self, rows, title):
        if not rows:
            self.console_write(f"{title} // NO MATCHES")
            return
        self.console_write(title)
        for row in rows:
            category = row["template_name"] or row["doc_type"]
            template_number = (
                f" #{row['template_number']}"
                if row["template_number"] is not None else ""
            )
            self.console_write(
                f"#{int(row['id']):04d} [{category}]{template_number} "
                f"{row['title']} // {row['division']} // L{row['clearance']}"
            )
        self.console_write(f"{len(rows)} DOCUMENT(S)")

    def _console_template_command(self, argument):
        """TEMPLATE [LIST|CREATE|EDIT <name>|DELETE|ALLFIELDSTEST|<name>]."""
        parts = argument.split(maxsplit=1)
        subcommand = parts[0].upper() if parts else "LIST"
        name = parts[1].strip().strip("\"'") if len(parts) > 1 else ""
        manager = is_admin_role(self.user["role"]) or int(self.user["clearance"]) >= 4
        manager_only = ("CREATE", "ADD", "EDIT", "DELETE", ALL_FIELDS_TEST_NAME)
        if subcommand in manager_only and not manager:
            self.console_write("ACCESS DENIED // template management requires clearance 4+")
            return
        if subcommand == "LIST":
            self.manage_templates() if manager else self.create_from_template()
        elif subcommand in ("CREATE", "ADD"):
            self._edit_template_dialog(None, lambda: self.console_write("TEMPLATE SAVED"))
        elif subcommand == "EDIT" and name:
            self._run(
                lambda: self._find_template(name),
                lambda template: (
                    self._edit_template_dialog(
                        template, lambda: self.console_write(f"TEMPLATE SAVED // {name}")
                    ) if template else self.console_write(
                        f"Template not found: {name}. Use TEMPLATE LIST."
                    )
                ),
                "LOADING DOCUMENT TEMPLATE",
            )
        elif subcommand in ("EDIT", "DELETE"):
            self.manage_templates()
        elif subcommand == ALL_FIELDS_TEST_NAME:
            sample = all_fields_test_template()
            self._run(
                lambda: self.db.save_template(
                    sample["name"], "CUSTOM", sample["fields"],
                    sample["body_pattern"], int(self.user["id"]),
                ),
                lambda _result: self.console_write(
                    "ALLFIELDSTEST template created or refreshed. "
                    "Run ADD TEMPLATE ALLFIELDSTEST to try every field type."
                ),
                "SAVING ALLFIELDSTEST TEMPLATE",
            )
        else:
            # TEMPLATE <name>: start a new document from that template.
            template_name = argument.strip().strip("\"'")
            self._run(
                lambda: self._find_template(template_name),
                self._create_from_named_template,
                "LOADING DOCUMENT TEMPLATE",
            )

    def _find_template(self, name):
        found = next(
            (
                template for template in self.db.list_templates()
                if str(template["name"]).casefold() == name.casefold()
            ),
            None,
        )
        return _plain(found) if found is not None else None

    def _console_database_probe(self):
        db = self.db

        def probe():
            started = datetime.now()
            with db.connect() as con:
                if getattr(db, "is_postgres", True):
                    row = con.execute(
                        "SELECT current_database(), current_user, current_setting('server_version')"
                    ).fetchone()
                else:
                    version = con.execute("SELECT sqlite_version()").fetchone()[0]
                    row = ("local SQLite file", "local", f"SQLite {version}")
            elapsed = (datetime.now() - started).total_seconds() * 1000
            return tuple(row), elapsed

        def report(result):
            (database, account, server), elapsed = result
            self.console_write(
                "DATABASE CONNECTION STATUS\n"
                "  Shared PostgreSQL: ONLINE\n"
                f"  Database: {database}\n"
                f"  Account: {account}\n"
                f"  Server: {server}\n"
                f"  Round trip: {elapsed:.0f} ms"
            )

        if db is None:
            self.console_write("DATABASE // DISCONNECTED // log out to enter connection settings.")
            return
        self.console_write("DATABASE // checking connection...")
        self._run(probe, report, "CHECKING DATABASE CONNECTION")

    def _create_from_named_template(self, template):
        if not template:
            self.console_write("Template not found. Use TEMPLATE LIST.")
            return
        self._template_document_dialog(template)

    def apply_selected_theme(self):
        name = self.theme_selector.currentText()
        try:
            save_app_preferences(crt_palette=name)
            install_styles(QApplication.instance(), name, self.themes)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Theme not saved", str(exc))
            return
        self._current_theme = name
        accent = self.themes[name]["accent"]
        for overlay in self.crt_overlays:
            overlay.set_tint(accent)
        self._set_crt_window_style(self._crt_enabled)
        self.console_write(f"VISUAL THEME SET // {name}")

    def create_custom_theme(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Create custom theme")
        dialog.resize(520, 500)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        name = QLineEdit()
        name.setPlaceholderText("My Theme")
        form.addRow("Theme name", name)
        theme = dict(self.themes.get(self._current_theme, THEMES["Classic Green"]))
        color_buttons = {}
        color_labels = {
            "bg": "Window background",
            "panel": "Panel background",
            "accent": "Accent / CRT phosphor",
            "text": "Primary text",
            "muted": "Secondary text",
            "line": "Borders",
            "button": "Button background",
        }

        def update_color(key, button):
            selected = QColorDialog.getColor(
                QColor(theme[key]), dialog, f"Choose {color_labels[key]}"
            )
            if selected.isValid():
                theme[key] = selected.name()
                button.setText(theme[key].upper())
                button.setStyleSheet(
                    f"background: {theme[key]}; color: {theme['text']}; "
                    f"border: 1px solid {theme['line']};"
                )

        for key, label in color_labels.items():
            button = QPushButton(theme[key].upper())
            button.clicked.connect(
                lambda _checked=False, color_key=key, picker=button:
                update_color(color_key, picker)
            )
            color_buttons[key] = button
            form.addRow(label, button)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.rejected.connect(dialog.reject)

        def save_theme():
            theme_name = name.text().strip()
            if not theme_name:
                QMessageBox.warning(dialog, "Theme name", "Enter a name for your theme.")
                return
            if theme_name in THEMES:
                QMessageBox.warning(
                    dialog, "Theme name",
                    "Choose a name that is not already used by a built-in theme.",
                )
                return
            if theme_name in self.themes and QMessageBox.question(
                dialog, "Replace custom theme",
                f"Replace the existing '{theme_name}' theme?",
            ) != QMessageBox.StandardButton.Yes:
                return
            custom_themes = dict(load_app_preferences().get("custom_themes", {}))
            custom_themes[theme_name] = dict(theme)
            try:
                save_app_preferences(custom_themes=custom_themes)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(dialog, "Theme not saved", str(exc))
                return
            self.themes[theme_name] = dict(theme)
            if self.theme_selector.findText(theme_name) < 0:
                self.theme_selector.addItem(theme_name)
            self.theme_selector.setCurrentText(theme_name)
            dialog.accept()
            self.apply_selected_theme()

        buttons.accepted.connect(save_theme)
        layout.addWidget(buttons)
        _exec_dialog(dialog)

    def delete_selected_theme(self):
        theme_name = self.theme_selector.currentText()
        if theme_name not in self.themes:
            return
        if theme_name in THEMES:
            QMessageBox.information(
                self, "Built-in theme",
                "Built-in themes cannot be deleted.",
            )
            return
        if QMessageBox.question(
            self, "Delete custom theme",
            f"Delete the custom theme '{theme_name}'?",
        ) != QMessageBox.StandardButton.Yes:
            return

        custom_themes = dict(load_app_preferences().get("custom_themes", {}))
        custom_themes.pop(theme_name, None)
        replacement = "Classic Green" if theme_name == self._current_theme else self._current_theme
        try:
            save_app_preferences(
                custom_themes=custom_themes, crt_palette=replacement
            )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Theme not deleted", str(exc))
            return

        self.themes.pop(theme_name, None)
        self.theme_selector.removeItem(self.theme_selector.findText(theme_name))
        self._current_theme = replacement
        self.theme_selector.setCurrentText(replacement)
        install_styles(QApplication.instance(), replacement, self.themes)
        accent = self.themes[replacement]["accent"]
        for overlay in self.crt_overlays:
            overlay.set_tint(accent)
        self._set_crt_window_style(self._crt_enabled)
        self.console_write(f"CUSTOM THEME DELETED // {theme_name}")

    def set_crt_filter(self, enabled):
        try:
            save_app_preferences(crt_filter=bool(enabled))
        except (OSError, ValueError) as exc:
            self.crt_toggle.blockSignals(True)
            self.crt_toggle.setChecked(not enabled)
            self.crt_toggle.blockSignals(False)
            QMessageBox.warning(self, "CRT preference not saved", str(exc))
            return
        self._crt_enabled = bool(enabled)
        if not enabled:
            self.crt_sounds.stop()
        self._apply_crt_text_chroma(
            self.crt_text_chroma_slider.value() if enabled else 0
        )
        self._set_crt_window_style(self._crt_enabled)
        self._position_crt_overlays()
        if enabled:
            self._crt_power_on()
        self.crt_toggle.setText("CRT DISPLAY: ON" if enabled else "CRT DISPLAY: OFF")
        self.console_write(
            "TUBE-TV CRT EFFECT ENABLED // HEAVY SCANLINES · ROLLING TRACKING · PHOSPHOR GRAIN · GLASS BEZEL"
            if enabled else "CRT EFFECT DISABLED // CLEAN DISPLAY"
        )

    def _crt_power_on(self):
        self._position_crt_overlays()
        for overlay in self.crt_overlays:
            if not overlay.isHidden():
                overlay.power_on()
        self._play_crt_sounds(power_on=True)

    def _play_crt_sounds(self, power_on=False):
        """Power-on thunk, then (optionally) the looping hum once it ends."""
        if not self._crt_enabled:
            self.crt_sounds.stop()
            return
        power = getattr(self, "crt_sound_power", None)
        hum = getattr(self, "crt_sound_hum", None)
        hum_on = bool(hum and hum.isChecked())
        if power_on and power and power.isChecked() and self.crt_sounds.power_on():
            if hum_on:
                QTimer.singleShot(750, self, lambda: self._crt_enabled and self.crt_sounds.start_hum())
            return
        if hum_on:
            if not self.crt_sounds.humming:
                self.crt_sounds.start_hum()
        else:
            self.crt_sounds.stop()

    def _set_map_wheel(self, _index=None):
        mode = self.map_wheel_selector.currentData() or "GOOGLE"
        BattleBoard.wheel_mode = mode
        try:
            save_app_preferences(map_wheel=mode)
        except (OSError, ValueError) as exc:
            self.app_status_bar.showMessage(f"Mouse wheel preference not saved: {exc}", 5000)
            return
        self.app_status_bar.showMessage(
            "Battle map: " + ("the wheel zooms." if mode == "ZOOM" else "the wheel scrolls, Ctrl+wheel zooms."),
            4000)

    def _set_confirm_attack(self, value):
        self._display_preferences["confirm_attack"] = bool(value)
        try:
            save_app_preferences(confirm_attack=bool(value))
        except (OSError, ValueError) as exc:
            self.app_status_bar.showMessage(f"Preference not saved: {exc}", 5000)

    def _confirm_attack(self, label, names):
        """The optional 'are you sure?' before an attack rolls (PREFERENCES)."""
        if not self._display_preferences.get("confirm_attack"):
            return True
        who = ", ".join(names) if names else "nobody (it only leaves its effect)"
        answer = QMessageBox.question(self, "Attack", f"Use {label} on {who}?",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.Yes)
        return answer == QMessageBox.StandardButton.Yes

    def _set_sound_pref(self, key, value):
        try:
            save_app_preferences(**{key: bool(value)})
        except (OSError, ValueError) as exc:
            self.app_status_bar.showMessage(f"Sound preference not saved: {exc}", 5000)
        if key == "crt_sound_power" and value and self._crt_enabled:
            self.crt_sounds.power_on()
            if self.crt_sound_hum.isChecked():
                QTimer.singleShot(750, self, lambda: self._crt_enabled and self.crt_sounds.start_hum())
        else:
            self._play_crt_sounds()

    def _position_crt_overlays(self, _index=None):
        if not hasattr(self, "crt_overlays"):
            return
        cover = getattr(self, "_resize_cover", None)
        if cover is not None and cover.isVisible():
            return                                # the pages are frozen for a resize
        screen = self.crt_screen_rect()
        for overlay in self.crt_overlays:
            needs_raise = False
            if overlay.parentWidget() is not self:
                overlay.setParent(self)
                needs_raise = True
            if overlay.geometry() != screen:
                overlay.setGeometry(screen)
                needs_raise = True
            should_show = self._crt_enabled
            if overlay.isHidden() == should_show:
                overlay.setVisible(should_show)
                needs_raise |= should_show
            if should_show and needs_raise and not overlay.isHidden():
                overlay.raise_()
        self._update_screen_padding()

    def _update_screen_padding(self):
        """Keep content clear of the curved glass corners in CRT mode."""
        pad = 0
        if self._crt_enabled and self.crt_overlays:
            overlay = self.crt_overlays[0]
            pad = math.ceil(overlay.MAX_BOW * overlay.curvature / 100) + 4
        margins = self.window_shell.layout().contentsMargins()
        if margins.left() != pad:
            self.window_shell.layout().setContentsMargins(pad, pad, pad, pad)

    def crt_screen_rect(self):
        """The tube's glass in window coordinates (what the overlay covers)."""
        return QRect(self.window_shell.mapTo(self, QPoint(0, 0)), self.window_shell.size())

    def _workspace_tab_changed(self, index):
        if index == 1:
            QTimer.singleShot(0, self.console_input.setFocus)
        self._apply_crt_text_chroma(self._crt_text_chroma_amount())

    def _set_crt_window_style(self, enabled):
        """CRT on: the whole window becomes a tube monitor. Off: flat window."""
        enabled = bool(enabled)
        theme = self.themes.get(self._current_theme, THEMES["Classic Green"])
        # The model plate now lives on the monitor's chin, not a header strip.
        self.crt_frame_header.setVisible(False)
        self.window_shell.setProperty("crtMode", enabled)
        self.monitor_frame.set_monitor(enabled, theme["accent"], theme["bg"])
        if enabled:
            self.window_shell.setStyleSheet(
                f"QWidget#crtShell {{ background: {theme['bg']}; }}"
            )
            self.title_bar.setFixedHeight(32)
            self.title_bar.setStyleSheet(
                "QWidget#windowTitleBar { background: transparent; border: 0; }"
                " QLabel#windowTitle { background: transparent; color: #9a9e94;"
                " font-size: 8pt; font-weight: 700; letter-spacing: 2px; }"
                " QPushButton#minimizeButton, QPushButton#maximizeButton,"
                " QPushButton#closeButton { background: #1b1c19; color: #a3a79c;"
                " border: 1px solid #070807; border-radius: 6px; }"
                " QPushButton#minimizeButton:hover, QPushButton#maximizeButton:hover"
                f" {{ color: {theme['accent']}; border-color: {theme['accent']}; }}"
                " QPushButton#closeButton:hover { background: #b8323e; color: #ffffff; }"
            )
        else:
            self.window_shell.setStyleSheet("")
            self.title_bar.setFixedHeight(38)
            self.title_bar.setStyleSheet("")
        self._update_window_mask()
        self.monitor_frame.update()
        if hasattr(self, "map_canvas"):
            self.map_canvas.set_accent(theme["accent"])
            self._show_selected_map_plot()
        if hasattr(self, "research_canvas"):
            self._apply_research_theme(theme)
        if hasattr(self, "notification_details"):
            # The details box is styled per notification: restyle it now (it
            # kept the old theme's colours until another one was picked).
            self._show_notification_detail(self.notification_list.currentRow())
            for view in (self.notification_list, self.overview_notifications):
                view.viewport().update()
        QTimer.singleShot(0, self._position_crt_overlays)

    def eventFilter(self, watched, event):
        # Every event of the app passes here. 10.24.1: sorted by the event's class first (cheap):
        # reading event.type() makes a Python enum each time, and opening a 100-message chat (600
        # new widgets: ~20,000 events) spent more time here than building it.
        if isinstance(event, QMouseEvent):
            kind = event.type()
            if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove) and isinstance(watched, QWidget) \
                    and (watched is self or (not watched.isWindow() and self.isAncestorOf(watched))):
                resizable = not (self.isMaximized() or self.isFullScreen())
                position = self.mapFromGlobal(event.globalPosition().toPoint())
                edges = self._resize_edges_at(position, self.size()) if resizable else Qt.Edge(0)
                if kind == QEvent.Type.MouseButtonPress and (
                    event.button() == Qt.MouseButton.LeftButton
                ) and edges:
                    handle = self.windowHandle()
                    if handle and handle.startSystemResize(edges):
                        self._set_resize_cursor(Qt.Edge(0))
                        self._edge_drag = True           # the next size steps are a drag: freeze the pages
                        return True
                if kind == QEvent.Type.MouseMove and event.buttons() == Qt.MouseButton.NoButton:
                    self._set_resize_cursor(edges)
            return False
        if isinstance(event, QResizeEvent):
            if watched is self.window_shell:
                self._queue_crt_overlays()
            elif watched in self._overlay_pages:
                QTimer.singleShot(0, self._position_crt_overlays)
            economy = getattr(self, "_economy_viewports", None)
            if economy and watched in economy:
                QTimer.singleShot(0, self, lambda target=economy[watched]: self._fit_economy_rows(target))
            if watched in self._map_detail_splitters:
                info = self._map_detail_splitters[watched]
                self._fit_info_panel(watched, info, info.toPlainText())
            return False
        if isinstance(event, QMoveEvent):
            if watched is self.window_shell:
                self._queue_crt_overlays()
            return False
        if isinstance(event, QShowEvent):
            if watched is self:
                QTimer.singleShot(
                    0, lambda: self._apply_crt_text_chroma(
                        self._crt_text_chroma_amount()
                    )
                )
                if self._crt_enabled and not getattr(self, "_powered_on", False):
                    self._powered_on = True
                    QTimer.singleShot(60, self._crt_power_on)
            elif watched in self._overlay_pages:
                QTimer.singleShot(0, self._position_crt_overlays)
            return False
        if watched is self:
            kind = event.type()
            if kind == QEvent.Type.WindowStateChange:
                self.monitor_frame.update()
            elif kind == QEvent.Type.Leave:
                self._set_resize_cursor(Qt.Edge(0))
        return False

    @staticmethod
    def _resize_edges_at(position, size, margin=7):
        edges = Qt.Edge(0)
        if position.x() <= margin:
            edges |= Qt.Edge.LeftEdge
        elif position.x() >= size.width() - margin:
            edges |= Qt.Edge.RightEdge
        if position.y() <= margin:
            edges |= Qt.Edge.TopEdge
        elif position.y() >= size.height() - margin:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _resize_cursor_shape(edges):
        horizontal = bool(edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
        vertical = bool(edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
        if horizontal and vertical:
            falling = edges in (Qt.Edge.TopEdge | Qt.Edge.LeftEdge, Qt.Edge.BottomEdge | Qt.Edge.RightEdge)
            return Qt.CursorShape.SizeFDiagCursor if falling else Qt.CursorShape.SizeBDiagCursor
        if horizontal:
            return Qt.CursorShape.SizeHorCursor
        if vertical:
            return Qt.CursorShape.SizeVerCursor
        return None

    def _set_resize_cursor(self, edges):
        """The resize arrows near an edge, as an override cursor so a child
        widget's own cursor can't flicker against it. Only touched when the
        edge under the mouse changes."""
        shape = self._resize_cursor_shape(edges)
        if shape == self._resize_cursor_edges:
            return
        if self._resize_cursor_edges is not None:
            QApplication.restoreOverrideCursor()
        if shape is not None:
            QApplication.setOverrideCursor(shape)
        self._resize_cursor_edges = shape

    def _update_sidebar_density(self):
        """Short windows: one-line logo and tighter rows so every page fits."""
        compact = self.height() < 860
        if compact == self._sidebar_compact:
            return
        self._sidebar_compact = compact
        self.sidebar_logo.setText("LSH // DATA BANK" if compact else "LSH\nDATA BANK")
        self.sidebar_logo.setStyleSheet("font-size: 14pt;" if compact else "")
        self.nav.setStyleSheet(
            "QListWidget#nav::item { padding: 6px 9px; }" if compact else ""
        )
        self.sidebar.layout().setContentsMargins(
            *((14, 12, 14, 12) if compact else (18, 22, 18, 18))
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        toast = getattr(self, "_message_toast", None)
        if toast is not None and toast.isVisible():
            toast.place()
        if self.isVisible() and event.oldSize().isValid() and event.oldSize() != event.size():
            self._live_resize_step()
        self._update_sidebar_density()
        self._update_window_mask()
        self._position_crt_overlays()
        self._queue_crt_overlays()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._update_window_mask()        # maximized: square, no mask
        elif event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._mark_open_chat_read()

    @staticmethod
    def _left_button_down():
        """The real state of the left mouse button (Qt's own can be stale
        after Windows' resize loop, which eats the release)."""
        if sys.platform == "win32":
            try:
                import ctypes
                return bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
            except (AttributeError, OSError):
                return False
        return False

    def _freeze_pages(self):
        """Dragging the window edge: show a snapshot of the screen instead
        of the pages, so each step only paints a picture (laying every page
        out again on each step, with toolbars re-wrapping as it shrank, made
        the drag jump and lag). The pages come back once, at the end."""
        if getattr(self, "_resize_cover", None) is not None and self._resize_cover.isVisible():
            return
        shell = self.window_shell
        layout = self.monitor_frame.layout()
        if layout is None or not shell.isVisible() or shell.width() < 2 or shell.height() < 2:
            return
        cover = getattr(self, "_resize_cover", None)
        if cover is None:
            cover = self._resize_cover = QLabel(self.monitor_frame)
            cover.setObjectName("resizeCover")
            cover.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            cover.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        theme = self.themes.get(self._current_theme, THEMES["Classic Green"])
        cover.setStyleSheet(f"QLabel#resizeCover {{ background: {theme['bg']}; }}")
        cover.setPixmap(shell.grab())
        # Same smallest size as the pages: the window can't shrink below
        # what they need and then jump when they come back.
        cover.setMinimumSize(shell.minimumSizeHint())
        self._resize_focus = QApplication.focusWidget()
        layout.replaceWidget(shell, cover)
        self.monitor_frame.screen_widget = cover
        cover.show()
        shell.hide()
        for overlay in getattr(self, "crt_overlays", ()):
            overlay.hide()

    def _thaw_pages(self):
        cover = getattr(self, "_resize_cover", None)
        if cover is None or not cover.isVisible():
            return
        layout = self.monitor_frame.layout()
        layout.replaceWidget(cover, self.window_shell)
        self.monitor_frame.screen_widget = self.window_shell
        self.window_shell.show()
        cover.hide()
        cover.clear()
        focus = getattr(self, "_resize_focus", None)
        self._resize_focus = None
        if focus is not None:
            try:
                if focus.isVisible():
                    focus.setFocus()
            except RuntimeError:          # gone meanwhile
                pass
        self._position_crt_overlays()

    def _live_resize_step(self):
        """A step of dragging the window edge: until it pauses, paint light
        (no phosphor text fringe -- it re-renders every label off-screen on
        each step -- and a plain casing), then everything comes back."""
        if getattr(self, "_edge_drag", False):
            self._freeze_pages()
        timer = getattr(self, "_live_resize_timer", None)
        if timer is None:
            timer = self._live_resize_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(300)
            timer.timeout.connect(self._live_resize_done)
        if not self.monitor_frame.live_resize:
            self.monitor_frame.live_resize = True
            for effect in tuple(getattr(self, "_crt_text_chroma_effects", {}).values()):
                try:
                    effect.setEnabled(False)
                except RuntimeError:          # its widget is gone
                    pass
        timer.start()

    def _live_resize_done(self):
        if getattr(self, "_edge_drag", False) and self._left_button_down():
            self._live_resize_timer.start()      # still holding the edge: not the end yet
            return
        self._edge_drag = False
        self._thaw_pages()
        self.monitor_frame.live_resize = False
        for effect in tuple(getattr(self, "_crt_text_chroma_effects", {}).values()):
            try:
                effect.setEnabled(True)
            except RuntimeError:          # its widget is gone
                pass
        self.monitor_frame.update()

    def _update_window_mask(self):
        """Rounded corners of the CRT monitor casing (normal window only)."""
        frame = getattr(self, "monitor_frame", None)
        if frame is None or not frame.monitor or self.isMaximized() or self.isFullScreen():
            if not self.mask().isEmpty():
                self.clearMask()
            return
        radius = frame._corner_radius()
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), radius, radius)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def _queue_crt_overlays(self):
        """One overlay re-layout per batch of resize events (a drag sends
        dozens; each used to queue its own)."""
        if self._overlays_pending:
            return
        self._overlays_pending = True

        def run():
            self._overlays_pending = False
            self._position_crt_overlays()

        QTimer.singleShot(0, self, run)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._position_crt_overlays)
        QTimer.singleShot(80, self._position_crt_overlays)
        QTimer.singleShot(
            0, lambda: self._apply_crt_text_chroma(self._crt_text_chroma_amount())
        )

    @staticmethod
    def _page(title, description=""):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 8, 24, 24)
        if title:
            heading = QLabel(title)
            heading.setObjectName("sectionTitle")
            if description:
                # 10.23 (order.txt: "too much eye-dirtying info, the players know how to
                # play"): the page's explanation is the title's tooltip.
                heading.setToolTip(description)
            layout.addWidget(heading)
        elif description:
            note = QLabel(description)
            note.setWordWrap(True)
            note.setObjectName("muted")
            layout.addWidget(note)
        return page, layout

    def _overview_page(self):
        page, layout = self._page("OPERATIONS TERMINAL", "Connected to the shared PostgreSQL database. Database requests run in background workers.")
        self.overview_status = QLabel()
        self.overview_status.setObjectName("status")
        layout.addWidget(self.overview_status)
        row = QHBoxLayout()
        for label, click in (
            ("DOCUMENTS", lambda: self.nav.setCurrentRow(1)),
            ("OPERATIONS", lambda: self.nav.setCurrentRow(2)),
            ("MESSAGES", lambda: self.nav.setCurrentRow(4)),
        ):
            button = QPushButton(label)
            button.setMinimumHeight(60)
            button.clicked.connect(click)
            row.addWidget(button)
        layout.addLayout(row)
        self.overview_info = QLabel()
        self.overview_info.setWordWrap(True)
        self.overview_info.setObjectName("muted")
        layout.addWidget(self.overview_info)
        notification_header = QHBoxLayout()
        notification_header.addWidget(QLabel("NOTIFICATIONS"))
        notification_header.addStretch(1)
        self.overview_notifications_button = QPushButton("OPEN NOTIFICATIONS")
        self.overview_notifications_button.clicked.connect(
            lambda: self.nav.setCurrentRow(6)
        )
        notification_header.addWidget(self.overview_notifications_button)
        layout.addLayout(notification_header)
        self.overview_notifications = QListWidget()
        self.overview_notifications.setFixedHeight(3 * NotificationDelegate.ROW_HEIGHT + 16)   # three whole cards
        self.overview_notifications.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.overview_notifications.setItemDelegate(
            NotificationDelegate(lambda: self.themes.get(self._current_theme, THEMES["Classic Green"]),
                                 self.overview_notifications, avatar=self._notification_avatar))
        self.overview_notifications.itemDoubleClicked.connect(
            lambda _item: self.nav.setCurrentRow(6)
        )
        layout.addWidget(self.overview_notifications)
        quick_links = QHBoxLayout()
        for label, destination in (
            ("RESOURCES and ARSENAL", 5),
            ("NOTIFICATIONS", 6),
        ):
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, row=destination: self.nav.setCurrentRow(row))
            quick_links.addWidget(button)
        layout.addLayout(quick_links)
        layout.addStretch(1)
        return page

    def _documents_page(self):
        page, layout = self._page(
            "DOCUMENT ARCHIVE",
            "Search and manage documents permitted by your role, division, and clearance.",
        )
        search_row = QHBoxLayout()
        self.doc_search = QLineEdit()
        self.doc_search.setPlaceholderText("Search documents")
        self.doc_search.returnPressed.connect(self.refresh_documents)
        search_row.addWidget(self.doc_search, 1)
        search = QPushButton("SEARCH")
        search.clicked.connect(self.refresh_documents)
        search_row.addWidget(search)
        layout.addLayout(search_row)
        controls = FlowLayout()
        add = QPushButton("NEW DOCUMENT")
        add.clicked.connect(self.create_document)
        controls.addWidget(add)
        edit = QPushButton("EDIT")
        edit.clicked.connect(self.edit_document)
        controls.addWidget(edit)
        delete = QPushButton("DELETE")
        delete.clicked.connect(self.delete_document)
        controls.addWidget(delete)
        from_template = QPushButton("NEW FROM TEMPLATE")
        from_template.clicked.connect(self.create_from_template)
        controls.addWidget(from_template)
        templates = QPushButton("MANAGE TEMPLATES")
        templates.clicked.connect(self.manage_templates)
        _hide_unless(templates, is_admin_role(self.user["role"]) or int(self.user["clearance"]) >= 4)
        controls.addWidget(templates)
        trash = QPushButton("TRASH / RESTORE")
        trash.clicked.connect(self.open_document_trash)
        _hide_unless(trash, is_admin_role(self.user["role"]))
        controls.addWidget(trash)
        import_legacy = QPushButton("IMPORT LEGACY .TXT")
        _hide_unless(import_legacy, is_admin_role(self.user["role"]))
        import_legacy.clicked.connect(self.import_legacy_documents)
        controls.addWidget(import_legacy)
        layout.addLayout(controls)
        self.documents_table = self._table(
            ["ID", "TITLE", "TYPE", "TEMPLATE", "NUMBER", "DIVISION", "CLEARANCE", "UPDATED"]
        )
        self.documents_table.cellDoubleClicked.connect(lambda *_: self.open_document())
        layout.addWidget(self.documents_table, 1)
        self.documents_table.itemSelectionChanged.connect(
            lambda: self._select_row(self.documents_table, "document")
        )
        return page

    def _operations_page(self):
        page, layout = self._page(
            "OPERATIONS",
            "Operation, BP, mission, and territory actions use the existing server-side rules and permissions.",
        )
        controls = FlowLayout()
        for text, callback in (
            ("REFRESH", self.refresh_operations),
            ("OPEN OPERATIONS MAP", lambda: self.nav.setCurrentRow(3)),
            ("START OPERATION", self.start_operation),
            ("CLOSE OPERATION", self.close_operation),
            ("JOIN REQUEST", self.request_operation_join),
            ("LEAVE OPERATION", self.leave_operation),
            ("REVIEW JOIN REQUESTS", self.review_operation_requests),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            if text == "REVIEW JOIN REQUESTS":
                _hide_unless(button, is_admin_role(self.user["role"]))
            controls.addWidget(button)
        layout.addLayout(controls)

        # Active operation card: status line, briefing, BP.
        card = QFrame()
        card.setObjectName("settingsPanel")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 10, 14, 10)
        self.operation_status = QLabel()
        self.operation_status.setObjectName("operationStatus")
        card_layout.addWidget(self.operation_status)
        self.operations_overview = QLabel()
        self.operations_overview.setWordWrap(True)
        self.operations_overview.setTextFormat(Qt.TextFormat.RichText)
        card_layout.addWidget(self.operations_overview)
        self.point_status = QLabel()
        self.point_status.setWordWrap(True)
        self.point_status.setObjectName("muted")
        card_layout.addWidget(self.point_status)
        layout.addWidget(card)

        tables = QSplitter(Qt.Orientation.Horizontal)
        tables.setChildrenCollapsible(False)
        history_panel = QWidget()
        history_layout = QVBoxLayout(history_panel)
        history_layout.setContentsMargins(0, 0, 0, 0)
        history_layout.addWidget(QLabel("OPERATION HISTORY"))
        self.operation_history_table = self._table(
            ["ID", "OPERATION", "STATUS", "ATTENDEES", "STARTED"]
        )
        history_header = self.operation_history_table.horizontalHeader()
        history_header.setStretchLastSection(False)
        history_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        history_layout.addWidget(self.operation_history_table, 1)
        tables.addWidget(history_panel)
        log_panel = QWidget()
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(0, 0, 0, 0)
        self.action_log_heading = QLabel("ACTION LOG // LATEST FIRST")
        log_layout.addWidget(self.action_log_heading)
        self.action_log_table = self._table(
            ["OP", "TIME", "BY", "ACTION", "PLOT", "BP", "DETAILS"]
        )
        log_layout.addWidget(self.action_log_table, 1)
        self.action_log_note = QLabel(
            "The action log is visible to the GM and to attendees of the running operation."
        )
        self.action_log_note.setObjectName("muted")
        self.action_log_note.setWordWrap(True)
        log_layout.addWidget(self.action_log_note)
        tables.addWidget(log_panel)
        tables.setStretchFactor(0, 2)
        tables.setStretchFactor(1, 3)
        layout.addWidget(tables, 1)
        return page

    def _map_page(self):
        page, layout = self._page(
            "ADMIN MAP" if is_admin_role(self.user["role"]) else "OPERATIONS MAP",
            "Choose a territory from the map or list, review its details, then perform an operation action.",
        )
        top_controls = QHBoxLayout()
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(self.refresh_map)
        top_controls.addWidget(refresh)
        center = QPushButton("CENTER MAP")
        center.clicked.connect(lambda: self.map_canvas.center_map())
        top_controls.addWidget(center)
        self.map_bp_status = QLabel("BP // LOADING")
        self.map_bp_status.setObjectName("mapBpBalance")
        top_controls.addWidget(self.map_bp_status, 1)
        self.map_legend_toggle = QPushButton("KEY")
        self.map_legend_toggle.setCheckable(True)
        self.map_legend_toggle.setChecked(True)
        self.map_legend_toggle.setToolTip("Show or hide the map key")
        top_controls.addWidget(self.map_legend_toggle)
        top_controls.addWidget(QLabel("DIM"))
        self.map_dim_slider = QSlider(Qt.Orientation.Horizontal)
        self.map_dim_slider.setRange(0, 70)
        self.map_dim_slider.setFixedWidth(90)
        self.map_dim_slider.setToolTip("Darken the base map so territories and labels stand out")
        top_controls.addWidget(self.map_dim_slider)
        self.map_admin_tools_toggle = QPushButton("ADMIN TOOLS")
        self.map_admin_tools_toggle.setCheckable(True)
        self.map_admin_tools_toggle.setToolTip(
            "Show the plot drawing / owner toolbar. Everything here is also on the map's right-click menu."
        )
        _hide_unless(self.map_admin_tools_toggle, is_admin_role(self.user["role"]))
        top_controls.addWidget(self.map_admin_tools_toggle)
        layout.addLayout(top_controls)
        admin = is_admin_role(self.user["role"])
        tools = FlowLayout()
        self.map_search = QLineEdit()
        self.map_search.setPlaceholderText("Find plot...")
        self.map_search.setClearButtonEnabled(True)
        self.map_search.setMinimumWidth(200)
        self.map_search_completer = QCompleter([])
        self.map_search_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.map_search_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.map_search.setCompleter(self.map_search_completer)
        self.map_search.returnPressed.connect(self.find_map_plot)
        self.map_search_completer.activated.connect(lambda _text: self.find_map_plot())
        tools.addWidget(self.map_search)
        snapshot = QPushButton("SNAPSHOT")
        snapshot.setToolTip("Save the whole map with labels as a PNG")
        snapshot.clicked.connect(self.save_map_snapshot)
        tools.addWidget(snapshot)
        player_screen = QPushButton("PLAYER SCREEN")
        player_screen.setToolTip("Map-only window for a second monitor / TV (F11 = fullscreen)")
        player_screen.clicked.connect(self.open_player_screen)
        tools.addWidget(player_screen)
        self.map_view_as_player = QPushButton("VIEW AS PLAYER")
        self.map_view_as_player.setCheckable(True)
        self.map_view_as_player.setToolTip("Show exactly what players see right now")
        _hide_unless(self.map_view_as_player, admin)
        self.map_view_as_player.toggled.connect(self._toggle_view_as_player)
        tools.addWidget(self.map_view_as_player)
        self.map_undo_button = QPushButton("UNDO")
        self.map_undo_button.setEnabled(False)
        _hide_unless(self.map_undo_button, admin)
        self.map_undo_button.clicked.connect(self.undo_map_change)
        tools.addWidget(self.map_undo_button)
        # 11.0.0 Phase 2: the map image is the database's; the GM sets it.
        self.map_image_button = QPushButton("MAP IMAGE...")
        self.map_image_button.setToolTip("Choose the map picture everyone sees (PNG or JPEG, up to 8 MB; "
                                         f"best at {MAP_WIDTH}x{MAP_HEIGHT}). Plots stay where they are.")
        _hide_unless(self.map_image_button, admin)
        self.map_image_button.clicked.connect(self.choose_map_image)
        tools.addWidget(self.map_image_button)
        layout.addLayout(tools)
        self._map_undo = []
        self._view_as_player = False

        controls = QHBoxLayout()
        controls.addWidget(QLabel("ACTION"))
        self.map_action = QComboBox()
        # 12.x phones: the list and its admin-only entry are map_rules' (shared with
        # phones). Default costs here; refresh_map loads the real ones from the DB.
        default_actions = map_actions_for(is_admin_role(self.user["role"]))
        for entry in default_actions:
            self.map_action.addItem(entry["label"], entry["code"])
        self._apply_map_actions(default_actions)
        controls.addWidget(self.map_action, 1)
        self.map_npc = QComboBox()
        self.map_npc.addItem("PLAYER BP", None)
        _hide_unless(self.map_npc, is_admin_role(self.user["role"]))
        controls.addWidget(self.map_npc)
        action = QPushButton("PERFORM ACTION")
        action.clicked.connect(self.perform_map_action)
        controls.addWidget(action)
        layout.addLayout(controls)
        self.map_bp_status.setToolTip(
            "Player BP is operation-only; NPC BP reserves persist between operations."
        )
        self.map_admin_controls = QWidget()
        admin_controls = QGridLayout(self.map_admin_controls)
        admin_controls.setContentsMargins(0, 0, 0, 0)
        admin_buttons = (
            ("DRAW PLOT", self.begin_map_drawing),
            ("EDIT BOUNDARY", self.edit_map_boundary),
            ("SAVE BOUNDARY", self.save_map_boundary),
            ("CANCEL EDIT", self.cancel_map_drawing),
        )
        for column, (label, callback) in enumerate(admin_buttons):
            button = QPushButton(label)
            button.clicked.connect(callback)
            admin_controls.addWidget(button, 0, column)
        for column, (label, callback) in enumerate((
            ("RENAME / COLOR", self.edit_map_plot),
            ("MANUAL NEIGHBORS", self.edit_map_neighbors),
            ("COLOR PALETTE", self.open_color_palette),
        )):
            button = QPushButton(label)
            button.clicked.connect(callback)
            admin_controls.addWidget(button, 1, column)
        self.map_owner = QComboBox()
        self.map_owner.addItems(list(OWNERS))
        # Row 2: owner picker. SET OWNER used to share cell (0, 3) with
        # CANCEL EDIT, so the two buttons were drawn on top of each other.
        admin_controls.addWidget(QLabel("SET TERRITORY OWNER"), 2, 0)
        admin_controls.addWidget(self.map_owner, 2, 1)
        set_owner = QPushButton("SET OWNER")
        set_owner.clicked.connect(self.set_map_owner)
        admin_controls.addWidget(set_owner, 2, 2)
        self.map_admin_controls.setVisible(False)
        self.map_admin_tools_toggle.toggled.connect(
            lambda visible: (
                self.map_admin_controls.setVisible(visible),
                self.map_admin_tools_toggle.setText(
                    "HIDE ADMIN TOOLS" if visible else "ADMIN TOOLS"
                ),
            )
        )
        layout.addWidget(self.map_admin_controls)

        map_split = QSplitter(Qt.Orientation.Horizontal)
        self.map_splitter = map_split
        map_split.installEventFilter(self)
        self.map_canvas = TerritoryMapCanvas(admin=is_admin_role(self.user["role"]))
        self.map_canvas.plotSelected.connect(self.select_map_plot)
        self.map_canvas.plotContextRequested.connect(self._map_context_menu)
        self.map_canvas.saveDrawingRequested.connect(self.save_map_boundary)
        self.map_canvas.drawingStateChanged.connect(self._map_drawing_changed)
        undo_shortcut = QShortcut(QKeySequence.StandardKey.Undo, self.map_canvas)
        undo_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        undo_shortcut.activated.connect(self.undo_map_change)
        self.map_legend_toggle.toggled.connect(self.map_canvas.set_legend_visible)
        legend = self.map_canvas.legend
        legend.set_fraction(
            self._display_preferences.get("map_key_x", 0.0),
            self._display_preferences.get("map_key_y", 0.0),
        )
        legend.set_collapsed(self._display_preferences.get("map_key_collapsed", False), notify=False)
        legend.stateChanged.connect(self._save_map_key_state)
        self.map_dim_slider.setValue(self.map_canvas.map_dim)
        self.map_dim_slider.valueChanged.connect(self.map_canvas.set_map_dim)
        self.map_details = QTextBrowser()
        self.map_details.setObjectName("mapDetails")
        self.map_details.setOpenLinks(False)
        self.map_details.setPlaceholderText("Select a plot on the map to inspect its territory and mission status.")
        self.map_side_tabs = QTabWidget()
        self.map_side_tabs.setObjectName("mapSideTabs")
        self.map_side_tabs.setMinimumWidth(280)
        self.map_side_tabs.setUsesScrollButtons(True)
        self.map_side_tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.map_side_tabs.tabBar().setExpanding(False)
        self.map_side_tabs.addTab(self.map_details, "DETAILS")
        plot_list_page = QWidget()
        plot_list_layout = QVBoxLayout(plot_list_page)
        plot_list_layout.setContentsMargins(8, 8, 8, 8)
        plot_list_layout.addWidget(QLabel("Select a row to locate a territory on the map."))
        self.plots_table = self._table(["ID", "PLOT", "OWNER", "COLOR", "MISSION"])
        self.plots_table.itemSelectionChanged.connect(
            self.select_map_table_row
        )
        plot_list_layout.addWidget(self.plots_table, 1)
        if is_admin_role(self.user["role"]):
            self.delete_plot_button = QPushButton("DELETE SELECTED PLOT")
            self.delete_plot_button.setEnabled(False)
            self.delete_plot_button.clicked.connect(
                lambda _checked=False: self.delete_map_plot()
            )
            self.plots_table.itemSelectionChanged.connect(
                lambda: self.delete_plot_button.setEnabled(
                    self.plots_table.currentRow() >= 0
                )
            )
            plot_list_layout.addWidget(self.delete_plot_button)
        self.map_side_tabs.addTab(plot_list_page, "PLOTS")
        attendee_page = QWidget()
        attendee_layout = QVBoxLayout(attendee_page)
        attendee_layout.setContentsMargins(8, 8, 8, 8)
        attendee_layout.addWidget(QLabel("INVITED / PRESENT USERS AND OPERATION BP"))
        self.map_attendees_table = self._table(
            ["ID", "ATTENDEE", "USERNAME", "BP", "PRESENCE"]
        )
        self.map_attendees_table.setColumnHidden(0, True)
        attendee_layout.addWidget(self.map_attendees_table, 1)
        self.map_side_tabs.addTab(attendee_page, "ATTENDEES")
        map_split.addWidget(self.map_canvas)
        map_split.addWidget(self.map_side_tabs)
        self.map_splitter = map_split
        map_split.setStretchFactor(0, 3)
        map_split.setStretchFactor(1, 1)
        map_split.setChildrenCollapsible(False)
        map_split.setSizes([760, 300])
        layout.addWidget(map_split, 3)
        return page

    def _messages_page(self):
        page, layout = self._page(
            "MESSENGER",
            "Chat with contacts, groups, and squads.",
        )
        banner = QFrame()
        banner.setObjectName("messengerBanner")
        banner_layout = QHBoxLayout(banner)
        banner_layout.setContentsMargins(14, 8, 14, 8)
        logo = QLabel("✉")
        logo.setObjectName("messengerLogo")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        banner_layout.addWidget(logo)
        self.messenger_title = QLabel("MESSENGER")
        self.messenger_title.setObjectName("messengerTitle")
        banner_layout.addWidget(self.messenger_title)
        banner_layout.addStretch(1)
        self.messenger_account_status = QLabel("● ONLINE")
        self.messenger_account_status.setObjectName("messengerOnline")
        self.messenger_account_status.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        banner_layout.addWidget(self.messenger_account_status)
        layout.addWidget(banner)

        controls = FlowLayout()
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(self.refresh_conversations)
        controls.addWidget(refresh)
        dm = QPushButton("NEW MESSAGE")
        dm.clicked.connect(self.create_dm)
        controls.addWidget(dm)
        group = QPushButton("NEW GROUP")
        group.clicked.connect(self.create_group_chat)
        controls.addWidget(group)
        squads = QPushButton("SQUADS")
        squads.clicked.connect(self.open_squads)
        controls.addWidget(squads)
        members = QPushButton("VIEW MEMBERS")
        members.clicked.connect(self.show_conversation_members)
        controls.addWidget(members)
        leave = QPushButton("LEAVE GROUP / SQUAD")
        leave.clicked.connect(self.leave_conversation)
        controls.addWidget(leave)
        delete = QPushButton("DELETE GROUP / SQUAD")
        delete.clicked.connect(self.delete_conversation)
        controls.addWidget(delete)
        layout.addLayout(controls)
        split = QSplitter(Qt.Orientation.Horizontal)
        contact_panel = QWidget()
        contact_panel.setObjectName("messengerContacts")
        contact_layout = QVBoxLayout(contact_panel)
        contact_layout.setContentsMargins(8, 8, 8, 8)
        contact_heading = QLabel("MY CONTACTS")
        contact_heading.setObjectName("messengerSectionHeading")
        contact_heading.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        contact_layout.addWidget(contact_heading)
        self.conversation_summary = QLabel("Contacts and recent conversations")
        self.conversation_summary.setObjectName("muted")
        contact_layout.addWidget(self.conversation_summary)
        self.conversation_search = QLineEdit()
        self.conversation_search.setPlaceholderText("Search contacts or conversations")
        self.conversation_search.textChanged.connect(self._filter_conversations)
        contact_layout.addWidget(self.conversation_search)
        self.conversation_list = QListWidget()
        self.conversation_list.setObjectName("messengerContactList")
        self.conversation_list.currentRowChanged.connect(self.open_conversation)
        self.conversation_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.conversation_list.setIconSize(QSize(34, 34))           # everyone's picture
        self.conversation_list.verticalScrollBar().setSingleStep(18)
        self._contact_scroller = SmoothScroller(self.conversation_list, step=90)
        contact_layout.addWidget(self.conversation_list, 1)
        split.addWidget(contact_panel)
        chat_panel = QWidget()
        chat_panel.setObjectName("messengerChat")
        chat = QVBoxLayout(chat_panel)
        chat.setContentsMargins(12, 0, 0, 0)
        chat_header = QFrame()
        chat_header.setObjectName("messengerChatHeader")
        chat_header_layout = QHBoxLayout(chat_header)
        chat_header_layout.setContentsMargins(12, 8, 12, 8)
        self.chat_avatar = QLabel("💬")
        self.chat_avatar.setObjectName("messengerAvatar")
        self.chat_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chat_header_layout.addWidget(self.chat_avatar)
        title_status = QVBoxLayout()
        self.chat_title = QLabel("Select a conversation")
        self.chat_title.setTextFormat(Qt.TextFormat.PlainText)   # group names come from players
        self.chat_title.setObjectName("messengerChatTitle")
        title_status.addWidget(self.chat_title)
        self.chat_presence = QLabel("Select a conversation to view messages.")
        self.chat_presence.setObjectName("messengerChatPresence")
        self.chat_presence.setProperty("online", False)
        title_status.addWidget(self.chat_presence)
        self.chat_typing = QLabel("")
        self.chat_typing.setTextFormat(Qt.TextFormat.PlainText)
        self.chat_typing.setObjectName("messengerTyping")
        self.chat_typing.hide()
        title_status.addWidget(self.chat_typing)
        chat_header_layout.addLayout(title_status, 1)
        chat.addWidget(chat_header)
        self.message_scroll = QScrollArea()
        self.message_scroll.setWidgetResizable(True)
        self.message_scroll.setObjectName("messageTranscript")
        self._new_message_container()
        self.message_bubble_layout.addStretch(1)
        self.message_scroll.setWidget(self.message_contents)
        self.message_scroll.verticalScrollBar().setSingleStep(24)
        self.message_scroller = SmoothScroller(self.message_scroll, stick_bottom=True)
        chat.addWidget(self.message_scroll, 1)
        self._pending_attachments = []
        self.pending_attachment_row = QWidget()
        self.pending_attachment_layout = QHBoxLayout(self.pending_attachment_row)
        self.pending_attachment_layout.setContentsMargins(0, 0, 0, 0)
        self.pending_attachment_layout.setSpacing(6)
        self.pending_attachment_row.hide()
        chat.addWidget(self.pending_attachment_row)
        send_row = QHBoxLayout()
        attach = QPushButton("ATTACH")
        attach.setToolTip("Attach images or files (up to 4, 8 MB each)")
        attach.clicked.connect(self.attach_files)
        send_row.addWidget(attach)
        self.message_input = QLineEdit()
        self.message_input.setMaxLength(4000)
        self.message_input.setPlaceholderText("Write a message")
        self.message_input.returnPressed.connect(self.send_message)
        self.message_input.textEdited.connect(self._publish_typing)
        send_row.addWidget(self.message_input, 1)
        send = QPushButton("SEND")
        send.clicked.connect(self.send_message)
        send_row.addWidget(send)
        chat.addLayout(send_row)
        split.addWidget(chat_panel)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        layout.addWidget(split, 1)
        return page

    def _admin_page(self):
        page, layout = self._page(
            "ADMINISTRATION",
            "User access is managed through the existing clearance-aware database service.",
        )
        controls = FlowLayout()
        refresh = QPushButton("REFRESH USERS")
        refresh.clicked.connect(self.refresh_users)
        controls.addWidget(refresh)
        create = QPushButton("CREATE USER")
        create.clicked.connect(self.create_user)
        controls.addWidget(create)
        deactivate = QPushButton("DEACTIVATE SELECTED")
        deactivate.clicked.connect(self.deactivate_user)
        controls.addWidget(deactivate)
        edit_user = QPushButton("EDIT SELECTED")
        edit_user.clicked.connect(self.edit_user)
        controls.addWidget(edit_user)
        admin_map = QPushButton("OPEN ADMIN MAP")
        admin_map.clicked.connect(lambda: self.nav.setCurrentRow(3))
        _hide_unless(admin_map, is_admin_role(self.user["role"]))
        controls.addWidget(admin_map)
        layout.addLayout(controls)
        if is_admin_role(self.user["role"]):
            mission_bank = QPushButton("MISSION BANK")
            mission_bank.clicked.connect(self.open_mission_bank)
            layout.addWidget(mission_bank)
            campaign = QPushButton("CAMPAIGN / MISSION TOOLS")
            campaign.clicked.connect(self.open_campaign_tools)
            layout.addWidget(campaign)
            arsenal_admin = QPushButton("ARSENAL CATALOG / ACCESS RULES")
            arsenal_admin.clicked.connect(self.open_arsenal_admin)
            layout.addWidget(arsenal_admin)
            webhooks = QPushButton("DISCORD WEBHOOKS")
            webhooks.clicked.connect(self.configure_webhooks)
            layout.addWidget(webhooks)
        self.users_table = self._table(
            ["ID", "USERNAME", "DISPLAY NAME", "RANK", "CREDIT GRADE", "DIVISION", "CLEARANCE", "ROLE", "ACTIVE"]
        )
        self.users_table.itemSelectionChanged.connect(
            lambda: self._select_row(self.users_table, "user")
        )
        layout.addWidget(self.users_table, 1)
        return page

    def open_audit_log(self):
        if not is_admin_role(self.user["role"]) and int(self.user["clearance"]) < 3:
            QMessageBox.warning(self, "Access denied", "Audit log access requires clearance level 3.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("System audit log")
        dialog.resize(900, 600)
        layout = QVBoxLayout(dialog)
        output = QPlainTextEdit()
        output.setReadOnly(True)
        layout.addWidget(output, 1)
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(lambda: self._run(
            self._read_audit_log,
            lambda rows: output.setPlainText(self._format_audit_log(rows)),
            "LOADING AUDIT LOG",
        ))
        layout.addWidget(refresh)
        refresh.click()
        _exec_dialog(dialog)

    def _read_audit_log(self):
        with self.db.connect() as con:
            return con.execute(
                """SELECT u.username, u.role, audit_log.actor_id, audit_log.action,
                          audit_log.object_type, audit_log.object_id, audit_log.details,
                          audit_log.created_at, d.clearance AS doc_clearance, d.division AS doc_division
                   FROM audit_log
                   LEFT JOIN users u ON u.id = audit_log.actor_id
                   LEFT JOIN documents d ON audit_log.object_type = 'document' AND d.id = audit_log.object_id
                   ORDER BY audit_log.id DESC
                   LIMIT 100"""   # newest first: times from PCs in other zones sorted wrong as text
            ).fetchall()

    def _audit_document_visible(self, row):
        if is_admin_role(self.user["role"]):
            return True
        entry = _plain(row)
        if entry.get("doc_clearance") is None:
            return False          # no longer exists (purged): can't tell, keep it hidden
        return self.db.can_access_document(self.user, {
            "clearance": entry["doc_clearance"], "division": entry.get("doc_division"), "deleted_at": None})

    def _format_audit_log(self, rows):
        lines = []
        viewer_role = str(self.user["role"]).upper()
        for row in rows:
            role = str(row["role"] or "").upper()
            details = str(row["details"] or "")
            if role == "MOON" and viewer_role != "MOON":
                actor = "CLASSIFIED"
                details = details.replace("role=MOON", "role=CLASSIFIED")
            else:
                if viewer_role != "MOON":
                    details = details.replace("role=MOON", "role=CLASSIFIED")
                actor = row["username"] or ("SYSTEM" if row["role"] is None else "Unknown")
            object_ref = ""
            if row["object_type"] is not None:
                object_ref = f" // {row['object_type']} #{row['object_id']}"
            if row["object_type"] == "document" and not self._audit_document_visible(row):
                # Its title and clearance were readable here by anyone with
                # clearance 3, though READ won't even confirm such a document exists.
                object_ref, details = " // document #—", "details classified (above your clearance or division)"
            lines.append(
                f"[{row['created_at']}] {actor}: {row['action']}{object_ref}"
                + (f" // {details}" if details else "")
            )
        return "\n".join(lines) if lines else "No audit records found."

    def configure_webhooks(self):
        if not is_admin_role(self.user["role"]):
            return
        try:
            from .discord_webhooks import get_webhook_url, save_webhook_url, test_webhook
        except ImportError:
            from discord_webhooks import get_webhook_url, save_webhook_url, test_webhook
        dialog = QDialog(self)
        dialog.setWindowTitle("Discord webhook configuration")
        form = QFormLayout(dialog)
        mission_url = QLineEdit(get_webhook_url("missions"))
        mission_url.setEchoMode(QLineEdit.EchoMode.Password)
        mission_url.setPlaceholderText("Leave blank to disable")
        developer_url = QLineEdit(get_webhook_url("developer"))
        developer_url.setEchoMode(QLineEdit.EchoMode.Password)
        developer_url.setPlaceholderText("Leave blank to disable")
        battle_url = QLineEdit(get_webhook_url("battle"))
        battle_url.setEchoMode(QLineEdit.EchoMode.Password)
        battle_url.setPlaceholderText("Leave blank to disable")
        battle_url.setToolTip(
            "Battle feed: start, initiative, turn pings (@player), rolls, defeats and the end. "
            "Posted by this (GM) app, so rolls made on any player's PC reach Discord."
        )
        form.addRow("Mission / player webhook", mission_url)
        form.addRow("Developer updates webhook", developer_url)
        form.addRow("Battle / dice webhook", battle_url)
        try:
            from .discord_webhooks import capture_posts_enabled, set_capture_posts
        except ImportError:
            from discord_webhooks import capture_posts_enabled, set_capture_posts
        captures = QCheckBox("Post LSH captures / losses to the mission webhook")
        captures.setChecked(capture_posts_enabled())
        captures.toggled.connect(lambda value: set_capture_posts(value))
        form.addRow(captures)
        note = QLabel("Webhook URLs are stored on this PC, for this database only (each game posts to its own "
                      "Discord channels). Test messages are sent asynchronously.")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QHBoxLayout()
        save = QPushButton("SAVE")
        test = QPushButton("SAVE AND SEND TEST")
        close = QPushButton("CLOSE")
        for button in (save, test, close):
            buttons.addWidget(button)
        form.addRow(buttons)

        def save_configuration(send_test=False):
            mission = mission_url.text().strip()
            developer = developer_url.text().strip()
            battle = battle_url.text().strip()

            def operation():
                save_webhook_url(mission, "missions")
                save_webhook_url(developer, "developer")
                save_webhook_url(battle, "battle")
                sent = []
                if send_test and battle and test_webhook(battle, "battle"):
                    sent.append("battle")
                if send_test and mission and test_webhook(mission, "missions"):
                    sent.append("mission")
                if send_test and developer and test_webhook(developer, "developer"):
                    sent.append("developer")
                return sent

            def saved(sent):
                message = "Webhook settings saved."
                if send_test:
                    message += (
                        " Test message dispatch requested for: " + ", ".join(sent) + "."
                        if sent else " No test message was dispatched."
                    )
                QMessageBox.information(dialog, "Discord webhooks", message)

            self._run(operation, saved, "SAVING DISCORD WEBHOOKS")

        save.clicked.connect(lambda: save_configuration())
        test.clicked.connect(lambda: save_configuration(send_test=True))
        close.clicked.connect(dialog.accept)
        _exec_dialog(dialog)

    def open_campaign_tools(self):
        if not is_admin_role(self.user["role"]):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Campaign administration")
        dialog.resize(780, 620)
        layout = QVBoxLayout(dialog)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        settings_page = QWidget()
        settings_form = QFormLayout(settings_page)
        settings_fields = {}
        settings_labels = {
            key: label for key, label in SETTING_LABELS.items()
            if key not in ("auto_recon_cost", "manual_recon_cost")
        }
        settings_page.setProperty("settingsFields", settings_fields)
        tabs.addTab(settings_page, "POINT / RELOCATION RULES")

        npc_page = QWidget()
        npc_layout = QVBoxLayout(npc_page)
        npc_table = self._table(["ID", "NPC", "BASE POINTS"])
        npc_layout.addWidget(npc_table, 1)
        npc_controls = QHBoxLayout()
        add_npc = QPushButton("ADD / UPDATE NPC")
        npc_controls.addWidget(add_npc)
        save_npc = QPushButton("SAVE SELECTED BALANCE")
        npc_controls.addWidget(save_npc)
        npc_layout.addLayout(npc_controls)
        tabs.addTab(npc_page, "NPC POINTS")

        placement_page = QWidget()
        placement_layout = QVBoxLayout(placement_page)
        placement_note = QLabel("Government intervention placements are generated and fixed when an operation starts.")
        placement_note.setWordWrap(True)
        placement_layout.addWidget(placement_note)
        placement_rows = QListWidget()
        placement_layout.addWidget(placement_rows, 1)
        refresh_placements = QPushButton("VIEW ACTIVE PLACEMENTS")
        placement_layout.addWidget(refresh_placements)
        tabs.addTab(placement_page, "GOVERNMENT")

        bottom = QHBoxLayout()
        save_settings = QPushButton("SAVE SETTINGS")
        def persist_settings():
            values = {key: field.value() for key, field in settings_fields.items()}
            self._run(
                lambda: self.operations.save_settings(values, int(self.user["id"])),
                lambda _result: QMessageBox.information(dialog, "Settings", "Campaign settings saved."),
                "SAVING CAMPAIGN SETTINGS",
            )
        save_settings.clicked.connect(persist_settings)
        mission_bank = QPushButton("MISSION BANK")
        mission_bank.clicked.connect(self.open_mission_bank)
        enemies = QPushButton("ENEMY REGISTER")
        enemies.clicked.connect(self.open_enemy_registry)
        bottom.addWidget(save_settings)
        bottom.addWidget(mission_bank)
        bottom.addWidget(enemies)
        bottom.addStretch(1)
        close = QPushButton("CLOSE")
        close.clicked.connect(dialog.accept)
        bottom.addWidget(close)
        layout.addLayout(bottom)
        save_settings.setEnabled(False)

        def loaded_settings(values):
            for key, label in settings_labels.items():
                field = QSpinBox()
                # Same limits as the server (FV regen is on/off: 0 or 1).
                field.setRange(*setting_range(key))
                field.setValue(int(values.get(key, setting_range(key)[0])))
                settings_fields[key] = field
                settings_form.addRow(label, field)
            save_settings.setEnabled(True)

        def loaded_npcs(rows):
            self._set_table(npc_table, rows, ["id", "name", "balance"], "npc")

        def add_npc_dialog():
            name, ok = QInputDialog.getText(dialog, "NPC points", "NPC name:")
            if not ok or not name.strip():
                return
            balance, ok = QInputDialog.getInt(dialog, "NPC points", "Base points:", 0, 0, 1000000)
            if not ok:
                return
            self._run(
                lambda: self.operations.set_npc_points(name, balance, int(self.user["id"])),
                lambda _result: self._run(self.operations.npc_point_balances, loaded_npcs, "LOADING NPC POINTS"),
                "SAVING NPC POINTS",
            )

        def save_npc_balance():
            row = npc_table.currentRow()
            if row < 0:
                QMessageBox.information(dialog, "NPC points", "Select an NPC first.")
                return
            name = npc_table.item(row, 1).text()
            balance, ok = QInputDialog.getInt(
                dialog, "NPC points", f"Base points for {name}:", int(npc_table.item(row, 2).text()), 0, 1000000
            )
            if ok:
                self._run(
                    lambda: self.operations.set_npc_points(name, balance, int(self.user["id"])),
                    lambda _result: self._run(self.operations.npc_point_balances, loaded_npcs, "LOADING NPC POINTS"),
                    "SAVING NPC POINTS",
                )

        def load_placements():
            self._run(
                lambda: self.operations.government_intervention(int(self.user["id"])),
                lambda rows: (
                    placement_rows.clear(),
                    placement_rows.addItems([f"{row['name']} // #{row['id']}" for row in rows] or ["No active placements."]),
                ),
                "LOADING GOVERNMENT PLACEMENTS",
            )

        add_npc.clicked.connect(add_npc_dialog)
        save_npc.clicked.connect(save_npc_balance)
        refresh_placements.clicked.connect(load_placements)
        self._run(
            lambda: (self.operations.settings(), self.operations.npc_point_balances()),
            lambda result: (loaded_settings(result[0]), loaded_npcs(result[1])),
            "LOADING CAMPAIGN SETTINGS",
        )
        _exec_dialog(dialog)

    def open_mission_bank(self):
        if not is_admin_role(self.user["role"]):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Operation mission bank")
        dialog.resize(780, 520)
        layout = QVBoxLayout(dialog)
        missions = QListWidget()
        layout.addWidget(missions, 1)
        controls = QHBoxLayout()
        for label, callback in (
            ("NEW", lambda: self.edit_bank_mission(None, load)),
            ("EDIT", lambda: edit_selected()),
            ("DELETE", lambda: delete_selected()),
            ("REFRESH", lambda: load()),
        ):
            button = QPushButton(label)
            controls.addWidget(button)
            if label == "NEW":
                create_button = button
            elif label == "EDIT":
                edit_button = button
            elif label == "DELETE":
                delete_button = button
            else:
                refresh_button = button
        close = QPushButton("CLOSE")
        controls.addWidget(close)
        layout.addLayout(controls)
        state = {"rows": []}

        def load():
            self._run(
                self.operations.mission_bank,
                lambda rows: self._populate_mission_bank(missions, state, rows),
                "LOADING MISSION BANK",
            )

        def edit_selected():
            row = missions.currentRow()
            if row >= 0:
                self._run(
                    lambda: self.operations.bank_mission_details(int(state["rows"][row]["id"])),
                    lambda mission: self.edit_bank_mission(mission, load),
                    "LOADING MISSION DETAILS",
                )

        def delete_selected():
            row = missions.currentRow()
            if row < 0:
                return
            mission_id = int(state["rows"][row]["id"])
            if QMessageBox.question(dialog, "Delete mission", "Remove this mission from the bank?") != QMessageBox.StandardButton.Yes:
                return
            self._run(
                lambda: self.operations.delete_bank_mission(mission_id, int(self.user["id"])),
                lambda _result: load(),
                "DELETING BANK MISSION",
            )

        create_button.clicked.connect(lambda: self.edit_bank_mission(None, load))
        edit_button.clicked.connect(edit_selected)
        delete_button.clicked.connect(delete_selected)
        refresh_button.clicked.connect(load)
        close.clicked.connect(dialog.accept)
        load()
        _exec_dialog(dialog)

    @staticmethod
    def _populate_mission_bank(widget, state, rows):
        state["rows"] = [_plain(row) for row in rows]
        widget.clear()
        for row in rows:
            status = "ARCHIVED" if row.get("archived_at") else "AVAILABLE"
            widget.addItem(
                f"#{row['id']} // {status} // {row['danger']} // {row['title']}"
            )

    def edit_bank_mission(self, existing, on_saved):
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit mission bank entry" if existing else "Create mission bank entry")
        dialog.resize(760, 760)
        form = QFormLayout(dialog)
        title = QLineEdit(str(existing.get("title", "")) if existing else "")
        description = QPlainTextEdit(str(existing.get("description", "")) if existing else "")
        threats = QPlainTextEdit(str(existing.get("threats", "")) if existing else "")
        team = QLineEdit(str(existing.get("recommended_team", "")) if existing else "")
        intel = QPlainTextEdit(str(existing.get("intel", "")) if existing else "")
        rewards = QLineEdit(str(existing.get("rewards", "")) if existing else "")
        inference = QPlainTextEdit(str(existing.get("inferential_report", "")) if existing else "")
        danger = QComboBox()
        danger.addItems(["LOW", "MEDIUM", "HIGH", "EXTREME"])
        relocation = QComboBox()
        relocation.addItems(["LOW", "MEDIUM", "HIGH", "EXTREME"])
        if existing:
            danger.setCurrentText(str(existing.get("danger", "LOW")))
            relocation.setCurrentText(str(existing.get("relocation_risk", "LOW")))
        image = QLineEdit(str(existing.get("image_url", "")) if existing else "")
        thumbnail = QLineEdit(str(existing.get("thumbnail_url", "")) if existing else "")
        enemies = QListWidget()
        enemy_state = {"rows": []}

        def populate_enemies(rows):
            enemy_state["rows"] = [_plain(row) for row in rows]
            enemies.clear()
            current_ids = set()
            if existing:
                try:
                    current_ids = {int(item["id"]) for item in json.loads(existing.get("enemy_entries_json") or "[]")}
                except (json.JSONDecodeError, TypeError, ValueError):
                    current_ids = set()
            for enemy in rows:
                item = QListWidgetItem(f"{enemy['name']} // {enemy['category']}")
                item.setData(Qt.ItemDataRole.UserRole, int(enemy["id"]))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if int(enemy["id"]) in current_ids else Qt.CheckState.Unchecked)
                enemies.addItem(item)

        for label, widget in (
            ("Title", title), ("Briefing", description), ("Danger", danger),
            ("Threats", threats), ("Recommended team", team), ("Intel", intel),
            ("Rewards", rewards), ("Relocation risk", relocation),
            ("Inferential report", inference), ("Image URL", image),
            ("Thumbnail URL", thumbnail), ("Enemy entries", enemies),
        ):
            form.addRow(label, widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(False)
        self._run(
            self.operations.enemy_registry,
            lambda rows: (
                populate_enemies(rows),
                buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(True),
            ),
            "LOADING ENEMY REGISTER",
        )
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        enemy_ids = [
            int(enemies.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(enemies.count())
            if enemies.item(index).checkState() == Qt.CheckState.Checked
        ]
        values = (
            title.text(), description.toPlainText(), danger.currentText(),
            threats.toPlainText(), team.text(), intel.toPlainText(), rewards.text(),
            int(self.user["id"]), relocation.currentText(), inference.toPlainText(),
            enemy_ids, {}, 0, 0, 0, image.text(), thumbnail.text(),
        )
        if existing:
            operation = lambda: self.operations.update_bank_mission(
                int(existing["id"]), *values
            )
        else:
            operation = lambda: self.operations.create_bank_mission(*values)
        self._run(operation, lambda _result: on_saved(), "SAVING MISSION BANK ENTRY")

    def open_enemy_registry(self):
        if not is_admin_role(self.user["role"]):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Enemy registry")
        dialog.resize(760, 540)
        layout = QVBoxLayout(dialog)
        table = self._table(["ID", "NAME", "CATEGORY", "EQUIPMENT", "NOTES"])
        layout.addWidget(table, 1)
        controls = QHBoxLayout()
        add = QPushButton("ADD / UPDATE")
        delete = QPushButton("DELETE")
        refresh = QPushButton("REFRESH")
        close = QPushButton("CLOSE")
        for button in (add, delete, refresh, close):
            controls.addWidget(button)
        layout.addLayout(controls)

        def load():
            self._run(
                self.operations.enemy_registry,
                lambda rows: self._set_table(table, rows, ["id", "name", "category", "equipment", "notes"], "enemy"),
                "LOADING ENEMY REGISTER",
            )

        def save_enemy():
            row = table.currentRow()
            initial = [table.item(row, index).text() for index in range(1, 5)] if row >= 0 else ["", "ARMED", "", ""]
            name, ok = QInputDialog.getText(dialog, "Enemy register", "Name:", text=initial[0])
            if not ok:
                return
            category, ok = QInputDialog.getItem(dialog, "Enemy register", "Category:", ["ARMED", "VEHICLE", "SUPERHUMAN", "OTHER"], 0, False)
            if not ok:
                return
            equipment, ok = QInputDialog.getText(dialog, "Enemy register", "Equipment:", text=initial[2])
            if not ok:
                return
            notes, ok = QInputDialog.getText(dialog, "Enemy register", "Notes:", text=initial[3])
            if not ok:
                return
            self._run(
                lambda: self.operations.save_enemy(name, category, equipment, notes, int(self.user["id"])),
                lambda _result: load(),
                "SAVING ENEMY ENTRY",
            )

        def delete_enemy():
            row = table.currentRow()
            if row < 0:
                return
            enemy_id = int(table.item(row, 0).text())
            if QMessageBox.question(dialog, "Delete enemy", "Delete this registry entry?") == QMessageBox.StandardButton.Yes:
                self._run(
                    lambda: self.operations.delete_enemy(enemy_id, int(self.user["id"])),
                    lambda _result: load(),
                    "DELETING ENEMY ENTRY",
                )

        add.clicked.connect(save_enemy)
        delete.clicked.connect(delete_enemy)
        refresh.clicked.connect(load)
        close.clicked.connect(dialog.accept)
        load()
        _exec_dialog(dialog)

    def open_arsenal_admin(self):
        if not is_admin_role(self.user["role"]):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Arsenal catalog and access")
        dialog.resize(900, 600)
        layout = QVBoxLayout(dialog)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        catalog_page = QWidget()
        catalog_layout = QVBoxLayout(catalog_page)
        table = self._table(["ID", "NAME", "CATEGORY", "BRANCH", "GRADE", "RESOURCES", "DATA", "LASTS", "ACTIVE", "DESCRIPTION"])
        catalog_layout.addWidget(table, 1)
        catalog_buttons = QHBoxLayout()
        create = QPushButton("NEW ITEM")
        edit = QPushButton("EDIT SELECTED")
        delete = QPushButton("DELETE SELECTED")
        delete.setEnabled(False)
        refresh = QPushButton("REFRESH")
        for button in (create, edit, delete, refresh):
            catalog_buttons.addWidget(button)
        catalog_layout.addLayout(catalog_buttons)
        table.itemSelectionChanged.connect(
            lambda: delete.setEnabled(table.currentRow() >= 0)
        )
        tabs.addTab(catalog_page, "CATALOG")

        access_page = QWidget()
        access_form = QFormLayout(access_page)
        access_fields = {}
        save_access = QPushButton("SAVE TIER REQUIREMENTS")
        save_access.setEnabled(False)
        access_form.addRow(save_access)

        def persist_access():
            values = {tier: combo.currentText() for tier, combo in access_fields.items()}
            self._run(
                lambda: [
                    self.operations.set_arsenal_tier_grade_requirement(
                        tier, grade, int(self.user["id"])
                    )
                    for tier, grade in values.items()
                ],
                lambda _result: load_items(),
                "SAVING ARSENAL ACCESS",
            )

        save_access.clicked.connect(persist_access)
        tabs.addTab(access_page, "TIER ACCESS")

        # How many items of each tier a grade may hold at once (∞ = no limit).
        limits_page = QWidget()
        limits_layout = QVBoxLayout(limits_page)
        limits_note = QLabel(
            "Items of each tier an operator of that grade can hold at once. "
            "0 = none, ∞ = no limit. Worn-out or removed items free the slot."
        )
        limits_note.setObjectName("muted")
        limits_note.setWordWrap(True)
        limits_layout.addWidget(limits_note)
        limits_grid = QGridLayout()
        limit_spins = {}
        for column, tier in enumerate(range(1, 6), start=1):
            limits_grid.addWidget(QLabel(_branch(tier)), 0, column)
        for row_index, grade in enumerate(CREDIT_GRADES, start=1):
            limits_grid.addWidget(QLabel(grade), row_index, 0)
            for column, tier in enumerate(range(1, 6), start=1):
                spin = QSpinBox()
                spin.setRange(-1, 50)
                spin.setSpecialValueText("∞")
                spin.setValue(-1)
                limit_spins[(grade, tier)] = spin
                limits_grid.addWidget(spin, row_index, column)
        limits_layout.addLayout(limits_grid)
        save_limits = QPushButton("SAVE GRADE LIMITS")
        save_limits.setEnabled(False)
        limits_layout.addWidget(save_limits)
        limits_layout.addStretch(1)

        def show_limits(rows):
            for spin in limit_spins.values():
                spin.setValue(-1)
            for row in rows:
                spin = limit_spins.get((str(row["credit_grade"]).upper(), int(row["tier"])))
                if spin is not None:
                    spin.setValue(int(row["max_items"]))
            save_limits.setEnabled(True)

        def persist_limits():
            values = {key: spin.value() for key, spin in limit_spins.items()}
            self._run(
                lambda: [
                    self.operations.set_arsenal_grade_tier_limit(
                        grade, tier, None if value < 0 else value, int(self.user["id"])
                    )
                    for (grade, tier), value in values.items()
                ],
                lambda _result: (self.app_status_bar.showMessage("GRADE LIMITS SAVED", 5000), self.refresh_resources()),
                "SAVING GRADE LIMITS",
            )

        save_limits.clicked.connect(persist_limits)
        tabs.addTab(limits_page, "GRADE LIMITS")

        def load_items():
            self._run(
                lambda: self.operations.arsenal_items(include_inactive=True),
                show_items,
                "LOADING ARSENAL CATALOG",
            )

        def show_items(rows):
            records = [_plain(row) for row in rows]
            catalog_records.clear()
            catalog_records.update({int(row["id"]): row for row in records})
            self._set_table(
                table,
                [{**row, "branch": _branch(row.get("tier")),
                  "lasts": f"{row['durability_ops']} OPS" if row.get("durability_ops") else "FOREVER",
                  "active_text": "YES" if row.get("active") else "NO"} for row in records],
                ["id", "name", "category", "branch", "required_grade", "resource_cost",
                 "data_cost", "lasts", "active_text", "description"],
                "arsenal_admin",
            )
            for row_index in range(table.rowCount()):        # 10.24: RESOURCES amber, DATA cyan
                for column, color in ((5, RES_COLOR), (6, DATA_COLOR)):
                    cell = table.item(row_index, column)
                    if cell is not None:
                        cell.setForeground(QColor(color))

        catalog_records = {}

        def edit_item(new=False):
            # (The button's clicked(bool) used to arrive here as "existing",
            # so EDIT SELECTED always opened an empty form and saved a copy.)
            if new:
                self._arsenal_item_form(None, load_items)
                return
            row = table.currentRow()
            if row < 0:
                QMessageBox.information(dialog, "Arsenal", "Select an item to edit.")
                return
            record = catalog_records.get(int(table.item(row, 0).text()))
            self._arsenal_item_form(record, load_items)

        def delete_item():
            row = table.currentRow()
            if row < 0:
                QMessageBox.information(
                    dialog, "Arsenal", "Select an item to delete."
                )
                return
            item_id = int(table.item(row, 0).text())
            item_name = table.item(row, 1).text()
            answer = QMessageBox.question(
                dialog,
                "Delete arsenal item",
                f"Delete '{item_name}' from the arsenal catalog? "
                "Items in operator loadouts or saved presets cannot be deleted.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self._run(
                lambda: self.operations.delete_arsenal_item(
                    item_id, int(self.user["id"])
                ),
                lambda _result: load_items(),
                "DELETING ARSENAL ITEM",
            )

        create.clicked.connect(lambda _checked=False: edit_item(new=True))
        edit.clicked.connect(lambda _checked=False: edit_item())
        delete.clicked.connect(delete_item)
        refresh.clicked.connect(load_items)
        self._run(
            lambda: (
                self.operations.arsenal_tier_grade_requirements(),
                self.operations.arsenal_items(include_inactive=True),
                self.operations.arsenal_grade_tier_limits(),
            ),
            lambda result: (
                self._populate_tier_requirements(access_form, access_fields, result[0]),
                show_items(result[1]),
                show_limits(result[2]),
                save_access.setEnabled(True),
            ),
            "LOADING ARSENAL CATALOG",
        )
        _exec_dialog(dialog)

    @staticmethod
    def _populate_tier_requirements(form, fields, values):
        for tier in range(1, 6):
            combo = QComboBox()
            combo.addItems(CREDIT_GRADES)
            combo.setCurrentText(values[tier])
            fields[tier] = combo
            form.addRow(f"Tier {tier} minimum credit grade", combo)

    def _resources_page(self):
        page, outer_layout = self._page(
            "RESOURCES and ARSENAL",
            "Your Resources/Data, the arsenal (put a loadout together in the cart, then BUY) and your STORAGE.",
        )
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.addLayout(layout, 1)
        self.economy_status = QLabel()
        self.economy_status.setObjectName("status")
        layout.addWidget(self.economy_status)
        controls = FlowLayout()
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(self.refresh_resources)
        controls.addWidget(refresh)
        admin = is_admin_role(self.user["role"])
        self.new_arsenal_item_button = QPushButton("+ NEW ARSENAL ITEM")
        self.new_arsenal_item_button.clicked.connect(lambda: self.edit_arsenal_item(None))
        _hide_unless(self.new_arsenal_item_button, admin)
        controls.addWidget(self.new_arsenal_item_button)
        catalog = QPushButton("CATALOG / ACCESS RULES")
        catalog.clicked.connect(self.open_arsenal_admin)
        _hide_unless(catalog, admin)
        controls.addWidget(catalog)
        admin_adjust = QPushButton("ADMIN: ADJUST OPERATOR BALANCE")
        admin_adjust.clicked.connect(self.admin_adjust_economy)
        _hide_unless(admin_adjust, admin)
        controls.addWidget(admin_adjust)
        layout.addLayout(controls)
        # 10.24 (order.txt): two tabs: the ARSENAL with its cart, and the STORAGE.
        self.resources_tabs = QTabWidget()
        self.resources_tabs.setObjectName("resourcesTabs")
        layout.addWidget(self.resources_tabs, 1)
        shop = QWidget()
        shop_layout = QVBoxLayout(shop)
        shop_layout.setContentsMargins(0, 6, 0, 0)
        tables = QSplitter(Qt.Orientation.Horizontal)
        tables.setChildrenCollapsible(False)
        shop_layout.addWidget(tables, 1)
        self.resources_tabs.addTab(shop, "ARSENAL")
        self.resources_tabs.addTab(self._storage_tab(), "STORAGE")
        self.resources_tabs.currentChanged.connect(
            lambda index: self.refresh_storage() if index == 1 else None)

        arsenal_panel = QFrame()
        arsenal_panel.setObjectName("settingsPanel")
        arsenal_layout = QVBoxLayout(arsenal_panel)
        arsenal_layout.addWidget(QLabel("AVAILABLE ARSENAL"))
        filters = FlowLayout()
        self.arsenal_filter_buttons = {}
        self._arsenal_filter = "ALL"
        for key in ("ALL", "UTILIDADES", "COMBATE", "CONTROLE"):
            chip = QPushButton(key if key != "ALL" else "TODOS")
            chip.setCheckable(True)
            chip.setChecked(key == "ALL")
            color = ARSENAL_CATEGORY_COLORS.get(key)
            if color:
                chip.setStyleSheet(
                    f"QPushButton {{ border-left: 4px solid {color}; padding: 5px 10px; }}"
                    f" QPushButton:checked {{ border-color: {color}; color: {color}; }}"
                )
            else:
                chip.setStyleSheet("QPushButton { padding: 5px 10px; }")
            chip.clicked.connect(lambda _checked=False, value=key: self._set_arsenal_filter(value))
            self.arsenal_filter_buttons[key] = chip
            filters.addWidget(chip)
        arsenal_layout.addLayout(filters)
        # 10.24: the tiers at a glance: a chip per tier (and a badge on every item).
        tiers = FlowLayout()
        tiers.addWidget(QLabel("TIER"))
        self.arsenal_tier_buttons = {}
        self._arsenal_tier = 0
        for tier in range(0, 6):
            chip = QPushButton("ALL" if not tier else ROMAN[tier])
            chip.setCheckable(True)
            chip.setChecked(tier == 0)
            color = TIER_COLORS.get(tier)
            chip.setStyleSheet(
                (f"QPushButton {{ border-bottom: 3px solid {color}; padding: 4px 10px; font-weight: bold; }}"
                 f" QPushButton:checked {{ border-color: {color}; color: {color}; }}") if color
                else "QPushButton { padding: 4px 10px; }")
            chip.setToolTip("Every tier" if not tier else f"{_branch(tier)} only")
            chip.clicked.connect(lambda _checked=False, value=tier: self._set_arsenal_tier(value))
            self.arsenal_tier_buttons[tier] = chip
            tiers.addWidget(chip)
        arsenal_layout.addLayout(tiers)
        # 10.24: and by what the item is (its type in the INVENTÁRIO).
        types = FlowLayout()
        types.addWidget(QLabel("TYPE"))
        self.arsenal_type_buttons = {}
        self._arsenal_type = "ALL"
        for kind in ("ALL",) + tuple(KINDS):
            chip = QPushButton("ALL" if kind == "ALL" else KIND_LABELS.get(kind, kind))
            chip.setCheckable(True)
            chip.setChecked(kind == "ALL")
            chip.setStyleSheet("QPushButton { padding: 4px 10px; }")
            chip.clicked.connect(lambda _checked=False, value=kind: self._set_arsenal_type(value))
            self.arsenal_type_buttons[kind] = chip
            types.addWidget(chip)
        arsenal_layout.addLayout(types)
        self.arsenal_list = QListWidget()
        self.arsenal_list.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.arsenal_list.setObjectName("arsenalList")
        self.arsenal_list.currentItemChanged.connect(
            lambda current, _previous: self._select_economy_item(
                current, "arsenal"
            )
        )
        self.arsenal_list.itemDoubleClicked.connect(
            lambda _item: self.acquire_item()
        )
        arsenal_layout.addWidget(self.arsenal_list, 1)
        self.acquire_item_button = QPushButton("SELECT AN ITEM TO ADD TO THE CART")
        self.acquire_item_button.setEnabled(False)
        self.acquire_item_button.clicked.connect(
            lambda _checked=False: self.acquire_item()
        )
        arsenal_layout.addWidget(self.acquire_item_button)
        tables.addWidget(arsenal_panel)

        loadout_panel = QFrame()
        loadout_panel.setObjectName("settingsPanel")
        loadout_layout = QVBoxLayout(loadout_panel)
        loadout_layout.addWidget(QLabel("MY LOADOUT (THE CART)"))
        cart_hint = QLabel("Adding and removing is free: nothing is paid until BUY. BUY pays the total, puts "
                           "the items in the ficha's INVENTÁRIO (they go to battle with it) and empties the cart.")
        cart_hint.setObjectName("muted")
        cart_hint.setWordWrap(True)
        loadout_layout.addWidget(cart_hint)
        self.loadout_list = QListWidget()
        self.loadout_list.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.loadout_list.setObjectName("loadoutList")
        self._economy_viewports = {
            **getattr(self, "_economy_viewports", {}),       # (the STORAGE tab's lists)
            self.arsenal_list.viewport(): self.arsenal_list,
            self.loadout_list.viewport(): self.loadout_list,
        }
        self.loadout_list.currentItemChanged.connect(
            lambda current, _previous: self._select_economy_item(
                current, "loadout"
            )
        )
        self.loadout_list.itemDoubleClicked.connect(
            lambda _item: self.release_item()
        )
        loadout_layout.addWidget(self.loadout_list, 1)
        self.release_item_button = QPushButton(
            "SELECT A CART ITEM TO REMOVE"
        )
        self.release_item_button.setEnabled(False)
        self.release_item_button.clicked.connect(
            lambda _checked=False: self.release_item()
        )
        loadout_layout.addWidget(self.release_item_button)
        self.cart_total_label = QLabel("TOTAL: —")
        self.cart_total_label.setObjectName("cartTotal")
        self.cart_total_label.setWordWrap(True)
        self.cart_total_label.setStyleSheet("font-weight: bold; font-size: 13px; padding: 4px 0;")
        loadout_layout.addWidget(self.cart_total_label)
        buy_row = FlowLayout()
        buy_row.addWidget(QLabel("BUY FOR"))
        self.buy_for = QComboBox()
        self.buy_for.setMinimumWidth(160)
        self.buy_for.setToolTip("Whose INVENTÁRIO the items go into (or your STORAGE, kept safe for later).")
        buy_row.addWidget(self.buy_for)
        self.buy_cart_button = QPushButton("BUY")
        self.buy_cart_button.setObjectName("primary")
        self.buy_cart_button.clicked.connect(self.buy_cart)
        buy_row.addWidget(self.buy_cart_button)
        self.empty_cart_button = QPushButton("EMPTY CART")
        self.empty_cart_button.setToolTip("Takes everything out of the cart (free: nothing was paid).")
        self.empty_cart_button.clicked.connect(self.empty_cart)
        buy_row.addWidget(self.empty_cart_button)
        loadout_layout.addLayout(buy_row)
        loadout_heading = FlowLayout()
        self.save_standard_loadout_button = QPushButton("SAVE THE CART AS MY STANDARD LOADOUT")
        self.save_standard_loadout_button.setToolTip("Keeps this cart's items as your standard loadout "
                                                     "(nothing is bought).")
        self.save_standard_loadout_button.clicked.connect(self.save_standard_loadout)
        loadout_heading.addWidget(self.save_standard_loadout_button)
        self.apply_standard_loadout_button = QPushButton("PUT MY STANDARD LOADOUT IN THE CART")
        self.apply_standard_loadout_button.setToolTip(
            "Fills the cart with your standard loadout: what you're missing of it (what your fichas already "
            "carry is left out). Free: BUY pays for it.")
        self.apply_standard_loadout_button.clicked.connect(self.apply_standard_loadout)
        loadout_heading.addWidget(self.apply_standard_loadout_button)
        loadout_layout.addLayout(loadout_heading)
        self.standard_loadout_status = QLabel("STANDARD LOADOUT PRESET")
        self.standard_loadout_status.setObjectName("muted")
        self.standard_loadout_status.setWordWrap(True)
        loadout_layout.addWidget(self.standard_loadout_status)
        tables.addWidget(loadout_panel)
        for viewport in self._economy_viewports:
            viewport.installEventFilter(self)
        tables.setStretchFactor(0, 3)
        tables.setStretchFactor(1, 2)
        return page

    def _storage_tab(self):
        """10.24 (order.txt): a STORAGE for each player (safe: nothing in it
        wears out) and a SHARED one anyone takes from and gives to."""
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 6, 0, 0)
        head = FlowLayout()
        head.addWidget(QLabel("FICHA"))
        self.storage_ficha = QComboBox()
        self.storage_ficha.setMinimumWidth(180)
        self.storage_ficha.currentIndexChanged.connect(lambda _index: self._storage_ficha_changed())
        head.addWidget(self.storage_ficha)
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(self.refresh_storage)
        head.addWidget(refresh)
        layout.addLayout(head)
        hint = QLabel("Put items away between operations: in MY STORAGE they're safe and don't wear out; "
                      "the SHARED STORAGE is everyone's (anyone takes, anyone gives). Not in the middle of "
                      "a battle.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        columns = QSplitter(Qt.Orientation.Horizontal)
        columns.setChildrenCollapsible(False)
        layout.addWidget(columns, 1)
        self.storage_lists = {}
        for key, title in (("inventory", "IN THE FICHA'S INVENTÁRIO"), ("mine", "MY STORAGE"),
                           ("shared", "SHARED STORAGE")):
            panel = QFrame()
            panel.setObjectName("settingsPanel")
            panel_layout = QVBoxLayout(panel)
            label = QLabel(title)
            panel_layout.addWidget(label)
            listing = QListWidget()
            listing.setObjectName(f"storage_{key}")
            listing.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            panel_layout.addWidget(listing, 1)
            columns.addWidget(panel)
            self.storage_lists[key] = listing
            self._economy_viewports = {**getattr(self, "_economy_viewports", {}), listing.viewport(): listing}
            listing.viewport().installEventFilter(self)
        self.storage_inventory_title = columns.widget(0).findChild(QLabel)
        return tab

    def _fichas_page(self):
        page, layout = self._page(
            "FICHAS",
            "Character sheets shared with the Discord bot: !ficha, !stats, !poder, !equipamentos and "
            "!dados edit these same sheets. Rolls made here also go to the Discord battle channel."
            if self.system.key == "motus" else
            "D&D 5e: the same sheets the Discord bot shows (!ficha, !stats, !dados, !rolar, !descanso).",
        )
        if self.system.key == "dnd5e":               # 11.1: each game system has its own sheets
            try:
                from .qt_dnd_sheets import DndSheetsView
            except ImportError:
                from qt_dnd_sheets import DndSheetsView
            self.fichas_view = DndSheetsView(self)
        else:
            self.fichas_view = FichasView(self)
        layout.addWidget(self.fichas_view, 1)
        return page

    def _soundboard_page(self):
        page, layout = self._page(
            "SOUNDBOARD",
            "The Discord bot's music: collections (the same ones !sb shows), live controls for the bot in your "
            "voice channel, and the battle music it plays when you start and end a battle.",
        )
        self.soundboard_view = SoundboardView(self)
        layout.addWidget(self.soundboard_view, 1)
        return page

    def refresh_fichas(self):
        self.fichas_view.refresh()

    def save_discord_id(self):
        """GM only: type a Discord ID directly (players link with a code)."""
        value = self.discord_id_input.text().strip()
        user_id = int(self.user["id"])

        def saved(_result):
            self.user["discord_id"] = value or None
            self.discord_id_status.setText(
                "Linked: your fichas, turn pings and !iniciativa now use this ID." if value
                else "Discord ID removed.")

        self._run(lambda: self.sheets.set_discord_id(user_id, value, user_id), saved, "SAVING DISCORD ID")

    def unlink_discord(self):
        user_id = int(self.user["id"])

        def done(_result):
            self.user["discord_id"] = None
            self.discord_id_input.setText("")
            self.discord_id_status.setText("Discord unlinked. Use LINK DISCORD to link it again.")

        self._run(lambda: self.sheets.set_discord_id(user_id, "", user_id), done, "UNLINKING DISCORD")

    def link_discord(self):
        """A one-use code to type on Discord: the bot confirms who you are
        (typing an ID let anyone claim someone else's fichas)."""
        user_id = int(self.user["id"])

        def shown(code):
            self.discord_id_status.setText(
                f"Your code: {code}   —   on Discord type  !vincular {code}  (in any channel or in a "
                "DM to the bot). It works once, for 10 minutes.")
            self.discord_id_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self._discord_link_checks = 120          # every 5 s for 10 minutes
            self._discord_link_timer.start()

        self._run(lambda: self.sheets.create_link_code(user_id), shown, "CREATING LINK CODE")

    def _check_discord_link(self):
        self._discord_link_checks = getattr(self, "_discord_link_checks", 0) - 1
        if self._discord_link_checks <= 0:
            self._discord_link_timer.stop()
            return
        user_id = int(self.user["id"])

        def linked(row):
            value = str((row or {}).get("discord_id") or "") if row else ""
            if value and value != str(self.user.get("discord_id") or ""):
                self._discord_link_timer.stop()
                self.user["discord_id"] = value
                self.discord_id_input.setText(value)
                self.discord_id_status.setText(
                    "Linked on Discord: your fichas, turn pings and !iniciativa now use this account.")
                if hasattr(self, "fichas_view"):
                    self.fichas_view.refresh(quiet=True)

        self._run(lambda: _plain(self.db.get_user(user_id)), linked, "CHECKING DISCORD LINK", quiet=True)

    # ----------------------------------------------- profile pictures
    def _absorb_pictures(self, user_ids):
        """(database worker) Download the pictures of these users that
        changed since the last look. Never breaks the load it rides on."""
        try:
            return self._avatars.absorb(self.operations.profile_pictures(user_ids, self._avatars.known()))
        except Exception:                                    # noqa: BLE001 (a picture is never worth an error)
            return False

    def _avatar(self, user_id, name, size, ring=None):
        dpr = self.devicePixelRatioF() if hasattr(self, "devicePixelRatioF") else 1.0
        return self._avatars.pixmap(user_id, name, size, ring, dpr)

    def _own_name(self):
        return str(self.user.get("display_name") or self.user.get("username") or "?")

    def _show_own_picture(self):
        preview = getattr(self, "profile_picture_preview", None)
        if preview is None:
            return
        user_id = int(self.user["id"])
        preview.setPixmap(self._avatar(user_id, self._own_name(), 84, "#54f5a1"))
        self.remove_picture_button.setEnabled(self._avatars.image(user_id) is not None)

    def choose_profile_picture(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Profile picture", "", "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        if not path:
            return
        image = QImage(path)
        if image.isNull():
            QMessageBox.warning(self, "Profile picture",
                                "That file is not a picture LSH can read (PNG, JPEG, BMP, GIF, WEBP).")
            return
        if max(image.width(), image.height()) > 2000:            # (a huge photo: smooth to move around)
            image = image.scaled(2000, 2000, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        # Fit it under the circle first (move / zoom), like Discord.
        crop = CropDialog(image, self)
        if crop.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            data = prepare_picture(crop.picture())
        except ValueError as exc:
            QMessageBox.warning(self, "Profile picture", str(exc))
            return
        user_id = int(self.user["id"])

        def saved(version):
            self._avatars.put(user_id, version, data)
            self._refresh_avatar_views()
            self._load_picture_history()
            self.app_status_bar.showMessage("PROFILE PICTURE SAVED // everyone sees it in the messenger", 5000)

        self._run(lambda: self.operations.set_profile_picture(user_id, data), saved, "SAVING PROFILE PICTURE")

    # 10.17: your previous pictures (click one to use it again).
    def _load_picture_history(self):
        if getattr(self, "picture_history_layout", None) is None:
            return
        user_id = int(self.user["id"])
        self._run(lambda: self.operations.profile_picture_history(user_id), self._show_picture_history,
                  "LOADING YOUR PICTURES", quiet=True)

    def _show_picture_history(self, history):
        self._clear_layout(self.picture_history_layout)
        history = list(history or [])
        self.picture_history_title.setVisible(bool(history))
        for entry in history:
            image = QImage.fromData(base64.b64decode(entry["image_b64"] or ""))
            button = QToolButton()
            button.setIcon(QIcon(round_avatar(image, self._own_name(), 44,
                                              "#54f5a1" if entry.get("current") else None)))
            button.setIconSize(QSize(44, 44))
            button.setAutoRaise(True)
            button.setToolTip(("YOUR PICTURE NOW" if entry.get("current") else "Click: use this picture again")
                              + f"\n{self._message_time(entry.get('created_at'))} · right-click: forget it")
            button.clicked.connect(lambda _c=False, item=entry: self._use_old_picture(item))
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda _pos, item=entry, widget=button: self._old_picture_menu(item, widget))
            self.picture_history_layout.addWidget(button)

    def _use_old_picture(self, entry):
        if entry.get("current"):
            return
        user_id = int(self.user["id"])

        def used(result):
            version, data = result
            self._avatars.put(user_id, version, data)
            self._refresh_avatar_views()
            self._load_picture_history()
            self.app_status_bar.showMessage("PROFILE PICTURE // an old one is back", 5000)

        self._run(lambda: self.operations.use_old_profile_picture(user_id, entry["id"]), used,
                  "USING AN OLD PICTURE")

    def _old_picture_menu(self, entry, widget):
        menu = QMenu(self)
        use = menu.addAction("Use this picture", lambda: self._use_old_picture(entry))
        use.setEnabled(not entry.get("current"))
        user_id = int(self.user["id"])
        menu.addAction("Forget it (remove from the history)", lambda: self._run(
            lambda: self.operations.delete_old_profile_picture(user_id, entry["id"]),
            lambda _result: self._load_picture_history(), "FORGETTING A PICTURE"))
        _exec_menu(menu, widget.mapToGlobal(widget.rect().bottomLeft()))

    def remove_profile_picture(self):
        user_id = int(self.user["id"])

        def removed(version):
            self._avatars.put(user_id, version, "")
            self._refresh_avatar_views()
            self.app_status_bar.showMessage("PROFILE PICTURE REMOVED // your initials show", 5000)

        self._run(lambda: self.operations.remove_profile_picture(user_id), removed, "REMOVING PROFILE PICTURE")

    def _set_flag_preference(self, key, value, apply):
        """An on / off preference: used at once, saved for next time."""
        apply()
        self._display_preferences[key] = bool(value)
        try:
            save_app_preferences(**{key: bool(value)})
        except (OSError, ValueError) as exc:
            self.app_status_bar.showMessage(f"Preference not saved: {exc}", 5000)

    def _set_message_popups(self, value):
        self._display_preferences["message_popups"] = bool(value)
        try:
            save_app_preferences(message_popups=bool(value))
        except (OSError, ValueError) as exc:
            self.app_status_bar.showMessage(f"Preference not saved: {exc}", 5000)

    def _refresh_avatar_views(self):
        """A picture changed (or arrived): redraw everywhere it shows."""
        self._show_own_picture()
        if hasattr(self, "conversation_list"):
            rows = {int(row["id"]): row for row in getattr(self, "_conversation_rows", [])}
            for index in range(self.conversation_list.count()):
                item = self.conversation_list.item(index)
                row = rows.get(int(item.data(Qt.ItemDataRole.UserRole)))
                if row:
                    item.setIcon(QIcon(self._conversation_avatar(row)))
            if self._selected_conversation is not None:
                self._set_chat_header(self._selected_conversation)
        for label, user_id, name in list(getattr(self, "_bubble_avatars", [])):
            try:
                label.setPixmap(self._avatar(user_id, name, 30))
            except RuntimeError:                              # its chat was closed meanwhile
                pass
        for widget in (getattr(self, "notification_list", None), getattr(self, "overview_notifications", None)):
            if widget is not None:
                widget.viewport().update()
        if hasattr(self, "notification_list") and self.notification_list.currentRow() >= 0:
            self._show_notification_detail(self.notification_list.currentRow())

    def _conversation_avatar(self, row, size=34):
        """A DM: the other person's picture (green ring = online). A group /
        squad: its initials."""
        if row.get("conversation_type") == "DM" and row.get("dm_user_id") is not None:
            online = int(row["dm_user_id"]) in getattr(self, "_online_user_ids", set())
            return self._avatar(int(row["dm_user_id"]), row.get("dm_name") or "?", size,
                                "#54f5a1" if online else None)
        return self._avatar(None, self._conversation_name(row), size)

    def _notification_avatar(self, note, size):
        """A message's notification: its sender's picture."""
        if not note or note.get("actor_id") is None:
            return None
        return self._avatar(int(note["actor_id"]), note.get("actor_name") or "?", size)

    def _maybe_message_toast(self):
        """WhatsApp-like: a new message pops up with the sender's picture
        (unless you're reading the messenger, or turned it off)."""
        rows = list(getattr(self, "_notification_rows", []))
        newest = max((int(note["id"]) for note in rows), default=0)
        seen = getattr(self, "_toast_seen_id", None)
        self._toast_seen_id = max(newest, seen or 0)
        if seen is None:
            return                                   # first look after login: what was there, not new
        fresh = [note for note in rows if int(note["id"]) > seen and not note.get("read_at")
                 and str(note.get("category") or "").upper() in ("MESSAGE", "SQUAD")]
        if not fresh:
            return
        if not self.isActiveWindow():
            QApplication.alert(self, 0)                     # the taskbar button flashes
        if not self._display_preferences.get("message_popups", True):
            return
        if self.nav.currentRow() == 4 and self.isActiveWindow():
            return                                   # already in the messenger
        note = max(fresh, key=lambda item: int(item["id"]))
        title = str(note.get("actor_name") or note.get("title") or "New message")
        if len(fresh) > 1:
            title += f"  (+{len(fresh) - 1} more)"
        picture = (self._notification_avatar(note, 46)
                   or self._avatar(None, title, 46))
        toast = getattr(self, "_message_toast", None)
        if toast is None:
            toast = self._message_toast = MessageToast(self)
            toast.clicked.connect(lambda: self.nav.setCurrentRow(4))
        toast.show_message(picture, title, note.get("body") or note.get("title"))

    def _preferences_page(self):
        page, layout = self._page(
            "PREFERENCES",
            "Choose your visual theme and tune the full-window CRT display.",
        )
        # Your profile picture: everyone sees it in the messenger and on
        # your messages' notifications (like WhatsApp).
        picture_box = QFrame()
        picture_box.setObjectName("settingsPanel")
        picture_layout = QHBoxLayout(picture_box)
        self.profile_picture_preview = QLabel()
        self.profile_picture_preview.setObjectName("profilePicturePreview")
        self.profile_picture_preview.setFixedSize(84, 84)
        picture_layout.addWidget(self.profile_picture_preview, 0, Qt.AlignmentFlag.AlignTop)
        picture_text = QVBoxLayout()
        picture_text.addWidget(QLabel("PROFILE PICTURE"))
        picture_hint = QLabel("Shown next to your name in the messenger and on the notifications of your "
                              "messages. Without one, your initials show.")
        picture_hint.setObjectName("muted")
        picture_hint.setWordWrap(True)
        picture_text.addWidget(picture_hint)
        picture_buttons = QHBoxLayout()
        choose_picture = QPushButton("CHOOSE PICTURE…")
        choose_picture.setToolTip("PNG, JPEG, BMP, GIF or WEBP: the middle square is used")
        choose_picture.clicked.connect(self.choose_profile_picture)
        picture_buttons.addWidget(choose_picture)
        self.remove_picture_button = QPushButton("REMOVE")
        self.remove_picture_button.clicked.connect(self.remove_profile_picture)
        picture_buttons.addWidget(self.remove_picture_button)
        picture_buttons.addStretch(1)
        picture_text.addLayout(picture_buttons)
        self.message_popups_box = QCheckBox("Pop-up with the sender's picture when a message arrives")
        self.message_popups_box.setChecked(bool(self._display_preferences.get("message_popups", True)))
        self.message_popups_box.toggled.connect(self._set_message_popups)
        picture_text.addWidget(self.message_popups_box)
        self.picture_history_title = QLabel("PREVIOUS PICTURES  ·  click one to use it again")
        self.picture_history_title.setObjectName("muted")
        self.picture_history_title.hide()
        picture_text.addWidget(self.picture_history_title)
        history_row = QWidget()
        self.picture_history_layout = QHBoxLayout(history_row)
        self.picture_history_layout.setContentsMargins(0, 0, 0, 0)
        self.picture_history_layout.setSpacing(4)
        self.picture_history_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        picture_text.addWidget(history_row)
        picture_layout.addLayout(picture_text, 1)
        layout.addWidget(picture_box)
        self._show_own_picture()
        QTimer.singleShot(0, self._load_picture_history)
        discord_box = QFrame()
        discord_box.setObjectName("settingsPanel")
        discord_layout = QVBoxLayout(discord_box)
        discord_layout.addWidget(QLabel("DISCORD (links your fichas, turn pings and !iniciativa)"))
        discord_row = QHBoxLayout()
        gm = is_admin_role(self.user["role"])
        self.discord_id_input = QLineEdit(str(self.user.get("discord_id") or ""))
        # Players can't type an ID (anyone could claim someone else's Discord
        # and its fichas): LINK DISCORD gives a code the bot confirms.
        self.discord_id_input.setReadOnly(not gm)
        self.discord_id_input.setPlaceholderText(
            "Discord: Settings > Advanced > Developer Mode, then right-click your name > Copy User ID"
            if gm else "Not linked yet: press LINK DISCORD")
        discord_row.addWidget(self.discord_id_input, 1)
        link_discord = QPushButton("LINK DISCORD")
        link_discord.setToolTip("Get a code to type on Discord (!vincular CODE): the bot links the account "
                                "that typed it to you.")
        link_discord.clicked.connect(self.link_discord)
        discord_row.addWidget(link_discord)
        if gm:
            save_discord = QPushButton("SAVE DISCORD ID")
            save_discord.clicked.connect(self.save_discord_id)
            discord_row.addWidget(save_discord)
        else:
            unlink = QPushButton("UNLINK")
            unlink.clicked.connect(self.unlink_discord)
            discord_row.addWidget(unlink)
        discord_layout.addLayout(discord_row)
        self.discord_id_status = QLabel("")
        self.discord_id_status.setObjectName("muted")
        self.discord_id_status.setWordWrap(True)
        self.discord_id_status.setTextFormat(Qt.TextFormat.PlainText)
        discord_layout.addWidget(self.discord_id_status)
        self._discord_link_timer = QTimer(self)
        self._discord_link_timer.setInterval(5000)
        self._discord_link_timer.timeout.connect(self._check_discord_link)
        layout.addWidget(discord_box)
        theme_box = QFrame()
        theme_box.setObjectName("settingsPanel")
        theme_layout = QVBoxLayout(theme_box)
        theme_layout.addWidget(QLabel("VISUAL THEME"))
        theme_row = QHBoxLayout()
        self.theme_selector = QComboBox()
        self.theme_selector.addItems(self.themes)
        self.theme_selector.setCurrentText(self._current_theme)
        apply_theme = QPushButton("APPLY THEME")
        apply_theme.clicked.connect(self.apply_selected_theme)
        create_theme = QPushButton("CREATE THEME")
        create_theme.clicked.connect(self.create_custom_theme)
        delete_theme = QPushButton("DELETE THEME")
        delete_theme.clicked.connect(self.delete_selected_theme)
        theme_row.addWidget(self.theme_selector, 1)
        theme_row.addWidget(apply_theme)
        theme_row.addWidget(create_theme)
        theme_row.addWidget(delete_theme)
        theme_layout.addLayout(theme_row)
        layout.addWidget(theme_box)

        wheel_box = QFrame()
        wheel_box.setObjectName("settingsPanel")
        wheel_layout = QVBoxLayout(wheel_box)
        wheel_layout.addWidget(QLabel("BATTLE MAP MOUSE WHEEL"))
        self.map_wheel_selector = QComboBox()
        for key, text in BattleBoard.WHEEL_MODES.items():
            self.map_wheel_selector.addItem(text, key)
        self.map_wheel_selector.setCurrentIndex(
            max(0, self.map_wheel_selector.findData(BattleBoard.wheel_mode)))
        self.map_wheel_selector.currentIndexChanged.connect(self._set_map_wheel)
        wheel_layout.addWidget(self.map_wheel_selector)
        self.confirm_attack_box = QCheckBox("Ask \"are you sure?\" after clicking an attack's target")
        self.confirm_attack_box.setToolTip("On: clicking a target on the battle map asks before rolling. "
                                           "Off: the click rolls at once.")
        self.confirm_attack_box.setChecked(bool(self._display_preferences.get("confirm_attack", False)))
        self.confirm_attack_box.toggled.connect(self._set_confirm_attack)
        wheel_layout.addWidget(self.confirm_attack_box)
        self.battle_animations_box = QCheckBox("Battle map animations (attacks fly, hits shake, numbers float)")
        self.battle_animations_box.setChecked(BoardFx.enabled)
        self.battle_animations_box.toggled.connect(
            lambda value: self._set_flag_preference("battle_animations", value, lambda: setattr(BoardFx, "enabled",
                                                                                                bool(value))))
        wheel_layout.addWidget(self.battle_animations_box)
        self.smooth_scroll_box = QCheckBox("Smooth scrolling (the mouse wheel glides lists and pages)")
        self.smooth_scroll_box.setChecked(smooth_scroll.install(QApplication.instance()).enabled)
        self.smooth_scroll_box.toggled.connect(
            lambda value: self._set_flag_preference(
                "smooth_scroll", value,
                lambda: setattr(smooth_scroll.install(QApplication.instance()), "enabled", bool(value))))
        wheel_layout.addWidget(self.smooth_scroll_box)
        layout.addWidget(wheel_box)

        crt_box = QFrame()
        crt_box.setObjectName("settingsPanel")
        crt_layout = QVBoxLayout(crt_box)
        crt_header = QHBoxLayout()
        crt_header.addWidget(QLabel("TUBE-TV CRT EFFECT"))
        self.crt_toggle = QPushButton(
            "CRT DISPLAY: ON" if self._display_preferences["crt_filter"]
            else "CRT DISPLAY: OFF"
        )
        self.crt_toggle.setCheckable(True)
        self.crt_toggle.setChecked(self._display_preferences["crt_filter"])
        self.crt_toggle.toggled.connect(self.set_crt_filter)
        crt_header.addWidget(self.crt_toggle)
        self.crt_sound_power = QCheckBox("Power-on sound")
        self.crt_sound_power.setChecked(self._display_preferences.get("crt_sound_power", False))
        self.crt_sound_power.toggled.connect(lambda value: self._set_sound_pref("crt_sound_power", value))
        crt_header.addWidget(self.crt_sound_power)
        self.crt_sound_hum = QCheckBox("Tube hum")
        self.crt_sound_hum.setChecked(self._display_preferences.get("crt_sound_hum", False))
        self.crt_sound_hum.toggled.connect(lambda value: self._set_sound_pref("crt_sound_hum", value))
        crt_header.addWidget(self.crt_sound_hum)
        crt_header.addStretch(1)
        crt_layout.addLayout(crt_header)

        self._crt_preferences_timer = QTimer(self)
        self._crt_preferences_timer.setSingleShot(True)
        self._crt_preferences_timer.timeout.connect(
            self.save_crt_display_preferences
        )
        self._saved_crt_settings = {
            key: self._display_preferences[key]
            for key in (
                "crt_intensity", "crt_grain", "crt_vignette",
                "crt_chroma", "crt_scanlines", "crt_scanline_thickness",
                "crt_text_chroma", "crt_curvature",
            )
        }
        self.crt_intensity_slider, self.crt_intensity_label = (
            self._make_crt_control(crt_layout, "Effect strength", "crt_intensity", 30, 160)
        )
        self.crt_grain_slider, self.crt_grain_label = self._make_crt_control(
            crt_layout, "Film grain", "crt_grain", 0, 100
        )
        self.crt_vignette_slider, self.crt_vignette_label = self._make_crt_control(
            crt_layout, "Edge vignette", "crt_vignette", 0, 100
        )
        self.crt_chroma_slider, self.crt_chroma_label = self._make_crt_control(
            crt_layout, "Chroma blend", "crt_chroma", 0, 100
        )
        self.crt_scanlines_slider, self.crt_scanlines_label = self._make_crt_control(
            crt_layout, "Scanlines", "crt_scanlines", 0, 100
        )
        self.crt_scanline_thickness_slider, self.crt_scanline_thickness_label = (
            self._make_crt_control(
                crt_layout, "Scanline thickness", "crt_scanline_thickness", 1, 3,
                suffix=" px",
            )
        )
        self.crt_text_chroma_slider, self.crt_text_chroma_label = self._make_crt_control(
            crt_layout, "Letter chroma", "crt_text_chroma", 0, 100
        )
        self.crt_curvature_slider, self.crt_curvature_label = self._make_crt_control(
            crt_layout, "Screen curvature", "crt_curvature", 0, 100
        )
        hint = QLabel(
            "Film grain adds analog texture; scanlines add horizontal bands; vignette "
            "darkens the edges; chroma blend adds screen color fringing; letter chroma "
            "adds a diagonal phosphor fringe to text; screen curvature bulges the glass."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        crt_layout.addWidget(hint)
        layout.addWidget(crt_box)

        audit_log = QPushButton("OPEN AUDIT LOG")
        audit_log.clicked.connect(self.open_audit_log)
        _hide_unless(audit_log, 
            is_admin_role(self.user["role"]) or int(self.user["clearance"]) >= 3
        )
        layout.addWidget(audit_log, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        return page

    def _make_crt_control(
        self, parent_layout, title, setting, minimum, maximum, suffix="%"
    ):
        row = QHBoxLayout()
        label = QLabel(title)
        label.setMinimumWidth(130)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setValue(self._display_preferences[setting])
        slider.setMaximumWidth(260)
        value_label = QLabel(f"{slider.value()}{suffix}")
        value_label.setMinimumWidth(42)
        row.addWidget(label)
        if setting == "crt_intensity":
            row.addWidget(QLabel("WEAKER"))
        row.addWidget(slider)
        if setting == "crt_intensity":
            row.addWidget(QLabel("STRONGER"))
        row.addWidget(value_label)
        row.addStretch(1)
        parent_layout.addLayout(row)
        slider.valueChanged.connect(
            lambda value, key=setting, display=value_label, unit=suffix:
            self._set_crt_control_value(key, value, display, unit)
        )
        slider.sliderReleased.connect(self.save_crt_display_preferences)
        return slider, value_label

    def _set_crt_control_value(self, setting, value, display, suffix="%"):
        display.setText(f"{value}{suffix}")
        for overlay in self.crt_overlays:
            if setting == "crt_intensity":
                overlay.set_intensity(value)
            elif setting == "crt_text_chroma":
                self._apply_crt_text_chroma(value)
            else:
                overlay.set_effect_levels(**{
                    {
                        "crt_grain": "grain",
                        "crt_vignette": "vignette",
                        "crt_chroma": "chroma",
                        "crt_scanlines": "scanlines",
                        "crt_scanline_thickness": "scanline_thickness",
                        "crt_curvature": "curvature",
                    }[setting]: value
                })
                if setting == "crt_curvature":
                    self._update_screen_padding()
        self._crt_preferences_timer.start(250)

    def save_crt_display_preferences(self):
        self._crt_preferences_timer.stop()
        values = {
            "crt_intensity": self.crt_intensity_slider.value(),
            "crt_grain": self.crt_grain_slider.value(),
            "crt_vignette": self.crt_vignette_slider.value(),
            "crt_chroma": self.crt_chroma_slider.value(),
            "crt_scanlines": self.crt_scanlines_slider.value(),
            "crt_scanline_thickness": self.crt_scanline_thickness_slider.value(),
            "crt_text_chroma": self.crt_text_chroma_slider.value(),
            "crt_curvature": self.crt_curvature_slider.value(),
        }
        try:
            save_app_preferences(**values)
        except (OSError, ValueError) as exc:
            controls = (
                self.crt_intensity_slider, self.crt_grain_slider,
                self.crt_vignette_slider, self.crt_chroma_slider,
                self.crt_scanlines_slider, self.crt_scanline_thickness_slider,
                self.crt_text_chroma_slider, self.crt_curvature_slider,
            )
            for control in controls:
                control.blockSignals(True)
            for setting, control in zip(values, controls):
                control.setValue(self._saved_crt_settings[setting])
            for control in controls:
                control.blockSignals(False)
            self.crt_intensity_label.setText(
                f"{self._saved_crt_settings['crt_intensity']}%"
            )
            self.crt_grain_label.setText(
                f"{self._saved_crt_settings['crt_grain']}%"
            )
            self.crt_vignette_label.setText(
                f"{self._saved_crt_settings['crt_vignette']}%"
            )
            self.crt_chroma_label.setText(
                f"{self._saved_crt_settings['crt_chroma']}%"
            )
            self.crt_scanlines_label.setText(
                f"{self._saved_crt_settings['crt_scanlines']}%"
            )
            self.crt_scanline_thickness_label.setText(
                f"{self._saved_crt_settings['crt_scanline_thickness']} px"
            )
            self.crt_text_chroma_label.setText(
                f"{self._saved_crt_settings['crt_text_chroma']}%"
            )
            self.crt_curvature_label.setText(
                f"{self._saved_crt_settings['crt_curvature']}%"
            )
            for overlay in self.crt_overlays:
                overlay.set_intensity(self._saved_crt_settings["crt_intensity"])
                overlay.set_effect_levels(
                    grain=self._saved_crt_settings["crt_grain"],
                    vignette=self._saved_crt_settings["crt_vignette"],
                    chroma=self._saved_crt_settings["crt_chroma"],
                    scanlines=self._saved_crt_settings["crt_scanlines"],
                    scanline_thickness=self._saved_crt_settings[
                        "crt_scanline_thickness"
                    ],
                    curvature=self._saved_crt_settings["crt_curvature"],
                )
            self._apply_crt_text_chroma(
                self._saved_crt_settings["crt_text_chroma"]
                if self._crt_enabled else 0
            )
            QMessageBox.warning(self, "CRT preferences not saved", str(exc))
            return
        self._saved_crt_settings = values

    def _apply_crt_text_chroma(self, amount):
        amount = max(0, min(100, int(amount))) if self._crt_enabled else 0
        if amount == 0:
            self._clear_crt_text_chroma()
            return
        candidates = [
            widget for widget in self.findChildren(QWidget)
            if widget.isVisible()
            and self._takes_letter_chroma(widget)
            and not self.title_bar.isAncestorOf(widget)
        ]
        candidate_set = set(candidates)
        visible_labels = set()
        for widget in candidates:
            # A fringe inside a fringed container would be doubled.
            parent = widget.parentWidget()
            nested = False
            while parent is not None and parent is not self:
                if parent in candidate_set:
                    nested = True
                    break
                parent = parent.parentWidget()
            if nested:
                continue
            visible_labels.add(widget)
            effect = self._crt_text_chroma_effects.get(widget)
            if effect is None:
                if widget.graphicsEffect() is not None:
                    continue
                effect = CRTTextChromaEffect(widget, amount)
                widget.setGraphicsEffect(effect)
                self._crt_text_chroma_effects[widget] = effect
            else:
                effect.set_amount(amount)
        for widget in tuple(self._crt_text_chroma_effects):
            if widget not in visible_labels:
                self._remove_crt_text_chroma(widget)

    @staticmethod
    def _takes_letter_chroma(widget):
        """Text you read gets the phosphor fringe; text you type does not."""
        if isinstance(widget, QLabel):
            return bool(widget.text().strip())
        if isinstance(widget, QAbstractButton):
            return bool(widget.text().strip()) and widget.objectName() not in (
                "minimizeButton", "maximizeButton", "closeButton",
            )
        if isinstance(widget, (QPlainTextEdit, QTextEdit)):
            return widget.isReadOnly()
        if isinstance(widget, QComboBox):
            return not widget.isEditable()
        return isinstance(widget, (QAbstractItemView, QTabBar))

    def _crt_text_chroma_amount(self):
        slider = getattr(self, "crt_text_chroma_slider", None)
        return slider.value() if slider is not None else self._display_preferences[
            "crt_text_chroma"
        ]

    def _remove_crt_text_chroma(self, widget):
        effect = self._crt_text_chroma_effects.pop(widget, None)
        if effect is None:
            return
        if widget.graphicsEffect() is effect:
            widget.setGraphicsEffect(None)

    def _clear_crt_text_chroma(self):
        for label in tuple(self._crt_text_chroma_effects):
            self._remove_crt_text_chroma(label)

    # ================================================================ session
    def _session_page(self):
        admin = is_admin_role(self.user["role"])
        page, layout = self._page(
            "BATTLE SESSION" if admin else "BATTLE",
            ("Prepare battles here: ADD PIN for the characters, BESTIÁRIO for the monsters. Players get BATTLE in their "
             "menu while they have a pin on it (or the GM shares it). Enemy HP stays GM-only."
             if admin else "The live battle: roll your initiative, drag your pin and act on your turn.")
            if self.system.key == "dnd5e" else
            "Prepare battles here. START BATTLE needs an open operation: the operation's players then "
            "get BATTLE in their menu, roll their own initiative and see the map live. Enemy HP stays GM-only."
            if admin else
            "Your operation's live battle. Roll your initiative, drag your pin (gold dot) and roll your "
            "dice; the GM runs the turns. Rolls also go to Discord.",
        )
        self._live_battle_id = None
        self._battle_bg_version = None
        self._battle_sheet_rows = []

        # Banner: what's happening right now (everyone).
        self.battle_banner = QFrame()
        self.battle_banner.setObjectName("battleBanner")
        banner = QHBoxLayout(self.battle_banner)
        banner.setContentsMargins(14, 8, 14, 8)
        banner_text = QVBoxLayout()
        self.battle_banner_title = QLabel("NO BATTLE")
        self.battle_banner_title.setObjectName("battleBannerTitle")
        self.battle_banner_turn = QLabel("")
        self.battle_banner_turn.setObjectName("battleBannerTurn")
        self.battle_banner_turn.setWordWrap(True)
        # Ficha / pin names come from players: never read them as HTML.
        self.battle_banner_title.setTextFormat(Qt.TextFormat.PlainText)
        self.battle_banner_turn.setTextFormat(Qt.TextFormat.PlainText)
        banner_text.addWidget(self.battle_banner_title)
        banner_text.addWidget(self.battle_banner_turn)
        # 10.22: the last few actions, short, under the round (it covers nothing on the map).
        self.battle_recent = QLabel("")
        self.battle_recent.setObjectName("battleRecent")
        self.battle_recent.setTextFormat(Qt.TextFormat.PlainText)
        self.battle_recent.setStyleSheet("font-family: Consolas, 'Courier New', monospace; font-size: 8.5pt; "
                                         "color: rgba(214, 236, 222, 0.86); background: transparent;")
        self.battle_recent.setToolTip("The last actions of this battle (📜 LOG has everything)")
        self.battle_recent.hide()
        banner_text.addWidget(self.battle_recent)
        banner.addLayout(banner_text, 1)
        fit = QPushButton("FIT MAP")
        banner.addWidget(fit, 0, Qt.AlignmentFlag.AlignTop)
        log_button = QPushButton("📜 LOG")
        log_button.setToolTip("Everything that happened in this battle")
        log_button.clicked.connect(self._open_battle_log)
        banner.addWidget(log_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.battle_banner)

        # GM: sessions toolbar.
        self.session_gm_bar = QWidget()
        top = FlowLayout(self.session_gm_bar)
        top.setContentsMargins(0, 0, 0, 0)
        self.session_selector = QComboBox()
        self.session_selector.setMinimumWidth(260)
        self.session_selector.currentIndexChanged.connect(lambda _index: self._session_changed())
        top.addWidget(self.session_selector)
        for text, callback in (
            ("REFRESH", self.refresh_sessions),
            ("NEW SESSION", self.create_session),
            ("MAP SIZE / NAME", self.resize_session),
            ("BACKGROUND", self._battle_background_menu),
            ("FOG OF WAR", self._battle_fog_menu),
            ("CONDITIONS", self._condition_types_dialog),
            ("TERRAINS", self._terrain_types_dialog),
            ("DELETE SESSION", self.delete_session),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            top.addWidget(button)
        _hide_unless(self.session_gm_bar, admin)
        layout.addWidget(self.session_gm_bar)

        self.session_controls = QWidget()
        bar = FlowLayout(self.session_controls)
        bar.setContentsMargins(0, 0, 0, 0)
        self.session_status = QLabel("NO SESSION SELECTED")
        self.session_status.setTextFormat(Qt.TextFormat.PlainText)
        self.session_status.setObjectName("operationStatus")
        bar.addWidget(self.session_status)
        self.session_admin_buttons = []
        self.session_buttons = {}
        for key, text, callback in (
            ("start", "START BATTLE", self.start_battle),
            ("missing", "ROLL MISSING", self.roll_missing_initiative),
            ("next", "NEXT TURN", self.next_battle_turn),
            ("end", "END BATTLE", self.end_battle),
            ("add", "ADD PIN", self.add_battle_pin),
        ):
            button = QPushButton(text)
            button.clicked.connect(callback)
            _hide_unless(button, admin)
            self.session_admin_buttons.append(button)
            self.session_buttons[key] = button
            bar.addWidget(button)
        self.session_buttons["missing"].setToolTip("Roll 1d20 for every player who has not rolled yet")
        self.session_brush = QComboBox()
        for label, value in (
            ("MOVE PINS", None), ("PAINT WALL", "WALL"), ("PAINT HALF COVER", "COVER"),
            ("PAINT WATER", "WATER"), ("PAINT HAZARD", "HAZARD"), ("PLACE DOOR", "PLACE_DOOR"),
            ("ERASE TILES", "FLOOR"),
            ("REVEAL FOG", "FOG_REVEAL"), ("COVER WITH FOG", "FOG_COVER"),
        ):
            self.session_brush.addItem(label, value)
        self._brush_base = self.session_brush.count()
        self.session_brush.setItemData(2, "HALF COVER (a fence, crates): attacks go through it, but a straight shot "
                                          "across it rolls its ACERTO twice and keeps the worse",
                                       Qt.ItemDataRole.ToolTipRole)
        _hide_unless(self.session_brush, admin)
        bar.addWidget(self.session_brush)
        # 10.17: a door of 1-6 cells, sideways or downwards; right-click it to open / close.
        self.door_size = QSpinBox()
        self.door_size.setRange(1, 6)
        self.door_size.setValue(2)
        self.door_size.setPrefix("DOOR ")
        self.door_size.setSuffix(" cell(s)")
        self.door_size.setToolTip("PLACE DOOR: how many cells long the door is")
        self.door_vertical = QComboBox()
        self.door_vertical.addItem("→ sideways", False)
        self.door_vertical.addItem("↓ downwards", True)
        self.door_vertical.setToolTip("PLACE DOOR: it goes from the clicked cell to the right, or down")
        for widget in (self.door_size, self.door_vertical):
            widget.setVisible(False)
            bar.addWidget(widget)
        self.session_brush.currentIndexChanged.connect(
            lambda _index: [widget.setVisible(admin and self.session_brush.currentData() == "PLACE_DOOR")
                            for widget in (self.door_size, self.door_vertical)])
        _hide_unless(self.session_controls, admin)
        layout.addWidget(self.session_controls)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        self.battle_board = BattleBoard()
        fit.clicked.connect(self.battle_board.fit)
        self.session_brush.currentIndexChanged.connect(
            lambda _index: (setattr(self.battle_board, "brush", self.session_brush.currentData()),
                            self.battle_board.show_brush_ghost(None))
        )
        # 10.21: the brush preview draws the whole door (its size / direction).
        door_shape = lambda *_a: setattr(self.battle_board, "door_shape",  # noqa: E731
                                         (self.door_size.value(), bool(self.door_vertical.currentData())))
        self.door_size.valueChanged.connect(door_shape)
        self.door_vertical.currentIndexChanged.connect(door_shape)
        door_shape()
        self.battle_board.pinSelected.connect(self._show_battle_pin)
        self.battle_board.pinMoved.connect(self._battle_pin_moved)
        self.battle_board.moveRequested.connect(self._battle_pin_moved)
        self.battle_board.tilesPainted.connect(self._battle_tiles_painted)
        self.battle_board.pinContextRequested.connect(self._battle_pin_menu)
        self.battle_board.pinDoubleClicked.connect(self._open_pin_window)
        self.battle_board.moveRejected.connect(self._battle_move_rejected)
        split.addWidget(self.battle_board)

        side_panel = QWidget()
        side_layout = QVBoxLayout(side_panel)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(8)
        side_panel.setMinimumWidth(270)

        # GM: players' damage rolls waiting for ACCEPT / DENY.
        self.battle_requests_box = QFrame()
        self.battle_requests_box.setObjectName("battleMeBox")
        requests = QVBoxLayout(self.battle_requests_box)
        requests.setContentsMargins(12, 10, 12, 10)
        requests.setSpacing(6)
        self.battle_requests_title = QLabel("DAMAGE REQUESTS")
        self.battle_requests_title.setObjectName("battleMeName")
        requests.addWidget(self.battle_requests_title)
        self.battle_requests_list = QWidget()
        self.battle_requests_layout = QVBoxLayout(self.battle_requests_list)
        self.battle_requests_layout.setContentsMargins(0, 0, 0, 0)
        self.battle_requests_layout.setSpacing(6)
        requests.addWidget(self.battle_requests_list)
        self.battle_requests_box.hide()
        side_layout.addWidget(self.battle_requests_box)
        self._seen_request_ids = set()

        # GM: COMMAND -- act with any pin (the GM has no character of their
        # own): pick it on the map or in the list (or follow the turn), then
        # pick an attack and click the target. A pin without a ficha uses
        # attacks the GM saves on it.
        self.battle_cmd_box = QFrame()
        self.battle_cmd_box.setObjectName("battleMeBox")
        command = QVBoxLayout(self.battle_cmd_box)
        command.setContentsMargins(12, 10, 12, 10)
        command.setSpacing(6)
        command_head = QHBoxLayout()
        command_title = QLabel("⚔ COMMAND")
        command_title.setObjectName("battleMeName")
        command_head.addWidget(command_title)
        self.battle_cmd_follow = QCheckBox("Follow the turn")
        self.battle_cmd_follow.setChecked(True)
        self.battle_cmd_follow.setToolTip("When an enemy's or ally's turn starts, command it")
        command_head.addStretch(1)
        command_head.addWidget(self.battle_cmd_follow)
        command.addLayout(command_head)
        self.battle_cmd_pick = QComboBox()
        self.battle_cmd_pick.setToolTip("The pin you act with (or click it on the map)")
        self.battle_cmd_pick.activated.connect(self._command_picked)
        command.addWidget(self.battle_cmd_pick)
        self.battle_cmd_card = QLabel("Click a pin on the map to command it.")
        self.battle_cmd_card.setWordWrap(True)
        self.battle_cmd_card.setTextFormat(Qt.TextFormat.RichText)
        command.addWidget(self.battle_cmd_card)
        self.battle_cmd_hp = QWidget()
        hp_quick = FlowLayout(self.battle_cmd_hp, spacing=3)       # wraps instead of being cut off
        hp_label = QLabel("HP")
        hp_label.setObjectName("muted")
        hp_quick.addWidget(hp_label)
        for delta in (-10, -5, -1, 1, 5, 10):
            button = QPushButton(f"{delta:+d}")
            button.setObjectName("vitalButton")
            button.clicked.connect(lambda _c=False, value=delta: self._battle_quick_hp(value))
            hp_quick.addWidget(button)
        command.addWidget(self.battle_cmd_hp)
        self.battle_cmd_rolls, self._update_cmd_rolls = self._build_roll_bar(
            lambda: self.battle_board.selected_pin
        )
        command.addWidget(self.battle_cmd_rolls)
        self.battle_cmd_attacks = QWidget()
        attacks_layout = QVBoxLayout(self.battle_cmd_attacks)
        attacks_layout.setContentsMargins(0, 0, 0, 0)
        attacks_layout.setSpacing(4)
        attacks_title = QLabel("ATTACKS — pick one, then click the target on the map")
        attacks_title.setObjectName("muted")
        attacks_title.setWordWrap(True)
        attacks_layout.addWidget(attacks_title)
        self.battle_cmd_attack_list = QWidget()
        self.battle_cmd_attack_layout = QVBoxLayout(self.battle_cmd_attack_list)
        self.battle_cmd_attack_layout.setContentsMargins(0, 0, 0, 0)
        self.battle_cmd_attack_layout.setSpacing(3)
        attacks_layout.addWidget(self.battle_cmd_attack_list)
        new_attack = QPushButton("+ NEW ATTACK")
        new_attack.setToolTip("Save an attack on this pin: name, ACERTO, DANO, type and an optional shape")
        new_attack.clicked.connect(lambda _c=False: self._edit_npc_attack(None))
        attacks_layout.addWidget(new_attack)
        self.battle_cmd_aim_info = QLabel("")
        self.battle_cmd_aim_info.setWordWrap(True)
        self.battle_cmd_aim_info.setObjectName("muted")
        attacks_layout.addWidget(self.battle_cmd_aim_info)
        command.addWidget(self.battle_cmd_attacks)
        command_turn = QPushButton("⏭  NEXT TURN")
        command_turn.clicked.connect(self.next_battle_turn)
        command.addWidget(command_turn)
        self.battle_cmd_next = command_turn
        self.battle_cmd_box.hide()
        side_layout.addWidget(self.battle_cmd_box)
        self._npc_aim = None                 # {"pin": id, "attack": saved attack} while aiming one
        self._cmd_last_turn = None
        self._cmd_pick_signature = None
        self.battle_board.attackRequested.connect(self._npc_fire)
        self.battle_board.targetingCancelled.connect(self._npc_cancelled)
        self.battle_board.aimChanged.connect(self._npc_aim_preview)

        # Player: attacks on your pin waiting for your reaction (10.13).
        self.battle_react_box = QFrame()
        self.battle_react_box.setObjectName("battleMeBox")
        react = QVBoxLayout(self.battle_react_box)
        react.setContentsMargins(12, 10, 12, 10)
        react.setSpacing(6)
        self.battle_react_title = QLabel("⚔ REACT!")
        self.battle_react_title.setObjectName("battleMeName")
        react.addWidget(self.battle_react_title)
        self.battle_react_list = QWidget()
        self.battle_react_layout = QVBoxLayout(self.battle_react_list)
        self.battle_react_layout.setContentsMargins(0, 0, 0, 0)
        self.battle_react_layout.setSpacing(8)
        react.addWidget(self.battle_react_list)
        self.battle_react_box.hide()
        side_layout.addWidget(self.battle_react_box)

        # "You": the viewer's own pin, initiative button and dice.
        self.battle_me_box = QFrame()
        self.battle_me_box.setObjectName("battleMeBox")
        me = QVBoxLayout(self.battle_me_box)
        me.setContentsMargins(12, 10, 12, 10)
        self.battle_me_name = QLabel("")
        self.battle_me_name.setTextFormat(Qt.TextFormat.PlainText)
        self.battle_me_name.setObjectName("battleMeName")
        self.battle_me_stats = QLabel("")
        self.battle_me_stats.setWordWrap(True)
        self.battle_me_stats.setTextFormat(Qt.TextFormat.RichText)
        me.addWidget(self.battle_me_name)
        me.addWidget(self.battle_me_stats)
        # Players keep their own VIDA / FV here (same as the bot's !stats buttons).
        self.battle_me_vitals = QWidget()
        vitals = QGridLayout(self.battle_me_vitals)
        vitals.setContentsMargins(0, 2, 0, 2)
        vitals.setHorizontalSpacing(4)
        vitals.setVerticalSpacing(4)
        self._battle_vital_buttons = {}
        for row, (stat, label) in enumerate((("vida", "VIDA"), ("fv", "FV"))):
            name = QLabel(label)
            name.setObjectName("muted")
            vitals.addWidget(name, row, 0)
            for column, delta in enumerate((-5, -1, 1, 5), start=1):
                button = QPushButton(f"{delta:+d}")
                button.setObjectName("vitalButton")
                button.setToolTip(f"{label} {delta:+d}")
                button.clicked.connect(
                    lambda _c=False, key=stat, value=delta: self._adjust_my_vitals(key, value)
                )
                vitals.addWidget(button, row, column)
                self._battle_vital_buttons[(stat, delta)] = button
        me.addWidget(self.battle_me_vitals)
        # SAVE buttons for conditions you can shake off (on your turn).
        self.battle_me_saves = QWidget()
        self.battle_me_saves_layout = FlowLayout(self.battle_me_saves)
        self.battle_me_saves_layout.setContentsMargins(0, 0, 0, 0)
        me.addWidget(self.battle_me_saves)
        self.battle_roll_initiative = QPushButton("🎲  ROLL INITIATIVE (1d20)")
        self.battle_roll_initiative.setObjectName("rollInitiative")
        self.battle_roll_initiative.clicked.connect(self.roll_my_initiative)
        me.addWidget(self.battle_roll_initiative)
        # Situational research perks: a request the GM approves (order.txt).
        self.battle_use_perk = QPushButton("✨  USAR PERK")
        self.battle_use_perk.setObjectName("vitalButton")
        self.battle_use_perk.setToolTip("Ask the GM to use one of your situational research perks now")
        self.battle_use_perk.clicked.connect(self.use_my_perk)
        self.battle_use_perk.hide()
        me.addWidget(self.battle_use_perk)
        # 10.16: perks the player uses without the GM.
        self.battle_dash = QPushButton("🏃  CORRER (STANDARD ACTION: MOVE AGAIN)")
        self.battle_dash.setObjectName("vitalButton")
        self.battle_dash.setToolTip("Spend your standard action on moving: all your blocks once more this turn "
                                    "(no attack then).")
        self.battle_dash.clicked.connect(self.run_my_pin)
        self.battle_dash.hide()
        me.addWidget(self.battle_dash)
        self.battle_aura = QPushButton("🌿  AURA: OFF")
        self.battle_aura.setObjectName("vitalButton")
        self.battle_aura.setCheckable(True)
        self.battle_aura.setToolTip("Aura de Regeneração: a free action. While ON, allies up to 2 blocks away heal "
                                    "at their turn start, and it costs you 1d3 FV at the start of each of your turns.")
        self.battle_aura.clicked.connect(self.toggle_my_aura)
        self.battle_aura.hide()
        me.addWidget(self.battle_aura)
        self.battle_reforco = QPushButton("🦴  REFORÇO ÓSSEO")
        self.battle_reforco.setObjectName("vitalButton")
        self.battle_reforco.setToolTip("Reforço Ósseo (1x per battle): undo up to 3 × VIGOR of the last hit you took")
        self.battle_reforco.clicked.connect(self.use_my_reforco)
        self.battle_reforco.hide()
        me.addWidget(self.battle_reforco)
        self.battle_me_rolls, self._update_me_rolls = self._build_roll_bar(
            lambda: (self._own_battle_pin() or {}).get("id")
        )
        me.addWidget(self.battle_me_rolls)
        self.battle_me_box.hide()
        side_layout.addWidget(self.battle_me_box)

        # TURN ORDER: a panel floating over the map (drag it, fold it).
        self.turn_order_list = QListWidget()
        self.turn_order_list.setWordWrap(True)
        self.turn_order_list.setFrameShape(QFrame.Shape.NoFrame)
        self.turn_order_list.setStyleSheet("QListWidget { background: transparent; border: 0; }"
                                           " QListWidget::item { border: 0; padding: 0; }"
                                           " QListWidget::item:selected { background: transparent; }")
        self.turn_order_list.setSpacing(2)
        self.turn_order_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.turn_order_list.setToolTip("Click: find the pin · double-click: its details")
        self.turn_order_list.itemClicked.connect(
            lambda item: self._focus_battle_pin(item.data(Qt.ItemDataRole.UserRole))
        )
        self.turn_order_list.itemDoubleClicked.connect(
            lambda item: self._open_pin_window(item.data(Qt.ItemDataRole.UserRole))
        )
        self.turn_order_panel = FloatingPanel("TURN ORDER", self.turn_order_list, self.battle_board, width=250)
        self._turn_pulse = TurnPulse(self)
        self.turn_order_panel.set_fraction(self._display_preferences.get("turn_panel_x", 1.0),
                                           self._display_preferences.get("turn_panel_y", 0.0))
        self.turn_order_panel.set_collapsed(self._display_preferences.get("turn_panel_collapsed", False),
                                            notify=False)
        self.turn_order_panel.stateChanged.connect(self._save_turn_panel_state)
        pin_scroll = QScrollArea()
        pin_scroll.setWidgetResizable(True)
        pin_scroll.setFrameShape(QFrame.Shape.NoFrame)
        pin_page = QWidget()
        pin_layout = QVBoxLayout(pin_page)
        self.battle_pin_card = QLabel("Select a pin on the map.")
        self.battle_pin_card.setWordWrap(True)
        self.battle_pin_card.setTextFormat(Qt.TextFormat.RichText)
        pin_layout.addWidget(self.battle_pin_card)
        self.battle_pin_rolls, self._update_pin_rolls = self._build_roll_bar(
            lambda: self.battle_board.selected_pin
        )
        self.battle_pin_rolls.hide()
        pin_layout.addWidget(self.battle_pin_rolls)
        self.battle_pin_controls = QWidget()
        controls = QVBoxLayout(self.battle_pin_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        hp_row = QHBoxLayout()
        hp_row.addWidget(QLabel("HP"))
        self.battle_hp = QSpinBox()
        self.battle_hp.setRange(0, 9999)
        hp_row.addWidget(self.battle_hp)
        hp_row.addWidget(QLabel("/"))
        self.battle_max_hp = QSpinBox()
        self.battle_max_hp.setRange(1, 9999)
        hp_row.addWidget(self.battle_max_hp)
        controls.addLayout(hp_row)
        quick = QHBoxLayout()
        for delta in (-10, -5, -1, 1, 5, 10):
            button = QPushButton(f"{delta:+d}")
            button.setStyleSheet("QPushButton { padding: 4px 6px; }")
            button.clicked.connect(lambda _checked=False, value=delta: self._battle_quick_hp(value))
            quick.addWidget(button)
        controls.addLayout(quick)
        init_row = QHBoxLayout()
        init_row.addWidget(QLabel("ENEMY TURN VALUE"))
        self.battle_preset = QSpinBox()
        self.battle_preset.setRange(0, 99)
        self.battle_preset.setSpecialValueText("ROLL d20")
        self.battle_preset.setToolTip("Leave on ROLL d20 to roll at battle start")
        init_row.addWidget(self.battle_preset)
        controls.addLayout(init_row)
        move_row = QHBoxLayout()
        move_row.addWidget(QLabel("MOVE PER TURN"))
        self.battle_move_speed = QSpinBox()
        self.battle_move_speed.setRange(0, 30)
        self.battle_move_speed.setSuffix(" blocks")
        self.battle_move_speed.setToolTip(
            "Blocks this pin can walk on its turn; each block walked comes off it (water costs 2). "
            "With a ficha this is the ficha's MOVIMENTO."
        )
        move_row.addWidget(self.battle_move_speed)
        controls.addLayout(move_row)
        sheet_row = QHBoxLayout()
        sheet_row.addWidget(QLabel("FICHA"))
        self.battle_sheet = QComboBox()
        self.battle_sheet.setToolTip(
            "Link a Discord ficha: the pin's HP becomes the ficha's VIDA (shared with !stats) "
            "and its owner can roll its dice."
        )
        sheet_row.addWidget(self.battle_sheet, 1)
        controls.addLayout(sheet_row)
        self.battle_hidden = QCheckBox("Hidden from players")
        controls.addWidget(self.battle_hidden)
        # Once the GM touches a field, the 3 s refresh must not put the server
        # values back while they're still editing (their edit was lost).
        self._pin_editor_base, self._pin_editor_dirty, self._filling_pin_editor = {}, None, False
        for signal in (self.battle_hp.valueChanged, self.battle_max_hp.valueChanged,
                       self.battle_preset.valueChanged, self.battle_move_speed.valueChanged):
            signal.connect(self._pin_editor_touched)
        self.battle_hidden.clicked.connect(self._pin_editor_touched)
        self.battle_sheet.activated.connect(self._pin_editor_touched)
        conditions_title = QLabel("CONDITIONS (click one to remove)")
        conditions_title.setObjectName("muted")
        controls.addWidget(conditions_title)
        self.battle_conditions_box = QWidget()
        self.battle_conditions_layout = FlowLayout(self.battle_conditions_box)
        self.battle_conditions_layout.setContentsMargins(0, 0, 0, 0)
        controls.addWidget(self.battle_conditions_box)
        add_condition = QHBoxLayout()
        self.battle_condition_name = QComboBox()
        self.battle_condition_name.setEditable(True)
        self.battle_condition_name.addItems(self._condition_presets())
        self.battle_condition_name.setToolTip("Presets, or your own from CONDITIONS (damage per turn, saves...)")
        self.battle_condition_name.currentIndexChanged.connect(self._condition_choice_changed)
        add_condition.addWidget(self.battle_condition_name, 1)
        self.battle_condition_rounds = QSpinBox()
        self.battle_condition_rounds.setRange(0, 99)
        self.battle_condition_rounds.setValue(2)
        self.battle_condition_rounds.setSpecialValueText("∞")
        self.battle_condition_rounds.setSuffix(" rd")
        self.battle_condition_rounds.setToolTip(
            "Rounds it lasts (∞ = until removed). Your own conditions count the pin's turns."
        )
        add_condition.addWidget(self.battle_condition_rounds)
        condition_button = QPushButton("ADD")
        condition_button.clicked.connect(self._add_battle_condition)
        add_condition.addWidget(condition_button)
        controls.addLayout(add_condition)
        # 10.17: where it came from: someone on the map (their poison counts for Contágio / Necrose)
        # or the GM's own words (a trap, gas, an item).
        self.battle_condition_origin = QComboBox()
        self.battle_condition_origin.setEditable(True)
        self.battle_condition_origin.addItem("", None)
        self.battle_condition_origin.lineEdit().setPlaceholderText("FROM: pick someone, or type (gás, armadilha...)")
        self.battle_condition_origin.setToolTip(
            "The condition's origin: someone on the map, or type your own (a trap, gas, an item). Optional.")
        controls.addWidget(self.battle_condition_origin)
        pin_buttons = QHBoxLayout()
        save_pin = QPushButton("SAVE PIN")
        save_pin.clicked.connect(self._save_battle_pin)
        delete_pin = QPushButton("DELETE PIN")
        delete_pin.clicked.connect(self._delete_battle_pin)
        pin_buttons.addWidget(save_pin)
        pin_buttons.addWidget(delete_pin)
        controls.addLayout(pin_buttons)
        self.battle_pin_controls.setVisible(False)
        pin_layout.addWidget(self.battle_pin_controls)
        pin_layout.addStretch(1)
        pin_scroll.setWidget(pin_page)
        # The PIN details: a window of their own (double-click a pin).
        self._pin_window = QDialog(self)
        self._pin_window.setWindowTitle("Pin")
        self._pin_window.setWindowFlag(Qt.WindowType.Tool)
        pin_window_layout = QVBoxLayout(self._pin_window)
        pin_window_layout.setContentsMargins(8, 8, 8, 8)
        pin_window_layout.addWidget(pin_scroll)
        self._pin_window.resize(340, 560)
        self.battle_log = QListWidget()
        self.battle_log.setWordWrap(True)
        # The LOG: a window of its own (📜 LOG in the banner).
        self._log_window = QDialog(self)
        self._log_window.setWindowTitle("Battle log")
        self._log_window.setWindowFlag(Qt.WindowType.Tool)
        log_window_layout = QVBoxLayout(self._log_window)
        log_window_layout.setContentsMargins(8, 8, 8, 8)
        log_window_layout.addWidget(self.battle_log)
        self._log_window.resize(460, 520)
        side_layout.addStretch(1)
        # The action boxes scroll instead of being cut off.
        side_scroll = QScrollArea()
        side_scroll.setWidget(side_panel)
        side_scroll.setWidgetResizable(True)
        side_scroll.setFrameShape(QFrame.Shape.NoFrame)
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side_scroll.setMinimumWidth(286)
        self.battle_side_scroll = side_scroll
        split.addWidget(side_scroll)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        split.setSizes([900, 340])
        layout.addWidget(split, 1)
        self._battle_state = None
        self._battle_version = None
        if self.system.key == "dnd5e":
            try:
                from .qt_dnd_battle import DndBattlePanel
            except ImportError:
                from qt_dnd_battle import DndBattlePanel
            self.dnd_panel = DndBattlePanel(self)
            side_layout.insertWidget(0, self.dnd_panel)
            self.battle_sheet.setEnabled(False)          # (a Motus ficha)
        return page

    def _build_roll_bar(self, pin_getter):  # noqa: C901 (one widget, its closures)
        """Ficha dice buttons (VIGOR / TÉCNICA / MENTE / NÚCLEO, custom dice,
        plain d20) for the pin ``pin_getter()`` returns."""
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(4)
        grid = QGridLayout()
        grid.setSpacing(4)
        buttons = {}
        for index, (key, label) in enumerate(ATTRIBUTE_BUTTONS):
            button = QPushButton(label)
            button.setStyleSheet("QPushButton { padding: 5px 6px; }")
            button.clicked.connect(lambda _c=False, k=key: self._battle_roll(pin_getter(), k, result))
            grid.addWidget(button, index // 2, index % 2)
            buttons[key] = button
        layout.addLayout(grid)
        custom_row = QHBoxLayout()
        custom = QComboBox()
        custom.setToolTip("The ficha's custom dice (!dados add). In battle: choose one, then click the "
                          "target on the map (an attack ⌖ aims its shape; any other die, someone).")
        custom_row.addWidget(custom, 1)
        roll_custom = QPushButton("ROLL")
        current = {"pin": None, "armed": True}

        def chosen_attack():
            return ((current["pin"] or {}).get("attacks") or {}).get(custom.currentData())

        def aim_spec():
            """What the chosen die aims on the map: its attack shape, or (a
            die without one) a click on someone, any distance."""
            if not custom.currentData():
                return None
            return chosen_attack() or PICK_SOMEONE

        def is_live():
            return (self._battle_state or {}).get("session", {}).get("status") == "BATTLE"

        def targeting_here():
            board = self.battle_board
            return bool(board.attack and current["pin"] and board.attack[0] == current["pin"]["id"])

        def sync_board():
            """Targeting mode on the map for the chosen attack (if armed)."""
            pin, attack = current["pin"], aim_spec()
            board = self.battle_board
            if pin and attack and is_live() and current["armed"] and box.isVisible():
                if not targeting_here() or board.attack[1] != clean_attack(attack):
                    board.set_attack(pin["id"], attack)
            elif targeting_here():
                board.set_attack(None, None)
            if attack and is_live():
                roll_custom.setText("✕ CANCEL" if targeting_here() else "🎯 AIM")
                roll_custom.setToolTip("Leave targeting mode (Esc / right-click on the map)" if targeting_here()
                                       else "Choose the target on the map")
            else:
                roll_custom.setText("ROLL")
                roll_custom.setToolTip("")
            just_roll.setVisible(bool(attack) and is_live() and not chosen_attack())
            legend.setVisible(targeting_here())
            show_area()

        def roll_chosen():
            key = custom.currentData()
            if not key:
                return
            if aim_spec() and is_live():
                current["armed"] = not targeting_here()
                sync_board()
                if current["armed"]:
                    self.battle_board.setFocus()
                return
            self._battle_roll(pin_getter(), key, result, target.currentData())

        def fire(x, y):
            """A valid tile was clicked in targeting mode: cast it there."""
            if not targeting_here() or not box.isVisible():
                return
            key = custom.currentData()
            if not key:
                return
            label = custom.currentText().split("  ")[0].strip() or key
            if chosen_attack():
                shot = self.battle_board.preview()
                names = [other["name"] for other in (shot or {}).get("hits") or []] if shot and shot["ok"] else []
                if not self._confirm_attack(label, names):
                    return                    # still aiming: click another target
                current["armed"] = False      # one cast, then targeting ends
                self._battle_roll(pin_getter(), key, result, area=True, aim=(x, y))
            else:
                caster = current["pin"] or {}
                picked = [other for other in self.battle_board.engine_board().pins_at((x, y))
                          if other["id"] != caster.get("id") and other.get("state") != "DEFEATED"]
                if not picked:
                    # 10.22: an empty tile: a guess (someone hidden may be there).
                    if not self._confirm_attack(label, [f"the empty tile {x},{y}"]):
                        return
                    current["armed"] = False
                    self._battle_roll(pin_getter(), key, result, None, aim=(x, y), cell=True)
                    sync_board()
                    return
                if not self._confirm_attack(label, [picked[0]["name"]]):
                    return
                current["armed"] = False
                self._battle_roll(pin_getter(), key, result, picked[0]["id"])
            sync_board()

        def cancelled():
            if current["pin"] and aim_spec():
                current["armed"] = False
                sync_board()

        self.battle_board.attackRequested.connect(fire)
        self.battle_board.targetingCancelled.connect(cancelled)
        roll_custom.clicked.connect(lambda _c=False: roll_chosen())
        custom_row.addWidget(roll_custom)
        just_roll = QPushButton("🎲")
        just_roll.setToolTip("Roll this die without a target (no damage)")
        just_roll.setStyleSheet("QPushButton { padding: 5px 8px; }")
        just_roll.clicked.connect(lambda _c=False: custom.currentData() and self._battle_roll(
            pin_getter(), custom.currentData(), result, None))
        just_roll.hide()
        custom_row.addWidget(just_roll)
        d20 = QPushButton("d20")
        d20.clicked.connect(lambda _c=False: self._battle_roll(pin_getter(), "d20", result))
        custom_row.addWidget(d20)
        layout.addLayout(custom_row)
        # Custom dice are weapons/powers: pick a target and the total comes
        # off its VIDA. Attribute rolls are checks and never deal damage.
        target_row = QHBoxLayout()
        target_label = QLabel("TARGET")
        target_label.setObjectName("muted")
        target_row.addWidget(target_label)
        target = QComboBox()
        target.setToolTip("Custom dice roll as damage against this pin (attributes never do damage)")
        target_row.addWidget(target, 1)
        area_info = _QuietLabel("")
        area_info.setWordWrap(True)
        area_info.setObjectName("muted")
        area_info.hide()
        target_row.addWidget(area_info, 1)
        layout.addLayout(target_row)
        legend = QLabel(
            "<span style='color:#4da3ff'>■</span> range &nbsp; "
            "<span style='color:#ffd84d'>■</span> path &nbsp; "
            "<span style='color:#ff4d4d'>■</span> hit &nbsp; "
            "<span style='color:#9aa3a0'>▨</span> can't aim &nbsp; "
            "<span style='color:#ffffff'>□</span> target"
        )
        legend.setObjectName("muted")
        legend.setTextFormat(Qt.TextFormat.RichText)
        legend.hide()
        layout.addWidget(legend)
        result = QLabel("")
        result.setObjectName("rollResult")
        result.setWordWrap(True)
        result.hide()
        layout.addWidget(result)

        def refresh_targets():
            """In battle every custom die is aimed on the map (the old target
            list stays hidden; it only keeps the pin list for no-battle rolls)."""
            pin = current["pin"]
            admin = bool((self._battle_state or {}).get("admin"))
            chosen = target.currentData()
            target.blockSignals(True)
            target.clear()
            target.addItem("— no damage (just roll) —", None)
            live = is_live()
            for other in (self._battle_state or {}).get("pins", []):
                if not pin or other["id"] == pin.get("id") or other.get("state") == "DEFEATED":
                    continue
                target.addItem(f"{other['name']}  //  {other['kind']}", other["id"])
            index = target.findData(chosen)
            target.setCurrentIndex(index if index >= 0 else 0)
            target.blockSignals(False)
            aimed = custom.count() > 0 and live          # every die: the target is clicked on the map
            show_target = False
            target.setVisible(show_target)
            target_label.setVisible(show_target)        # 10.23: no lone "AIM" label
            area_info.setVisible(aimed and bool(area_info.text()))
            target_label.setText("AIM 🎯" if aimed else "TARGET")
            target.setToolTip(
                "Custom dice roll as damage against this pin (attributes never do damage)"
                + ("\nPlayers' damage waits for the GM to accept it." if not admin else "")
            )
            sync_board()

        def show_area():
            """What the ability under the mouse would do (or how to aim)."""
            attack = chosen_attack()
            if not aim_spec() or not is_live():
                return
            if not attack:
                if not targeting_here():
                    area_info.setText("")
                    return
                under = [other["name"] for other in self.battle_board.area_targets()]
                area_info.setText(("ON: " + ", ".join(under) + " — click to roll.") if under
                                  else "Click someone on the map to roll on them · Esc cancels.")
                return
            how = attack_text(attack)
            if not targeting_here():
                area_info.setText(how)
                return
            session = (self._battle_state or {}).get("session") or {}
            out_of_turn = session.get("turn_pin_id") != (current["pin"] or {}).get("id")
            if not (self._battle_state or {}).get("admin") and out_of_turn:
                how += "\n⏳ Not your turn: casting it sends a request to the GM."
            shot = self.battle_board.preview()
            if shot is None:
                area_info.setText(f"{how}\nPoint at the map · click a blue tile to attack · Esc cancels.")
            elif not shot["ok"]:
                area_info.setText(f"{how}\n✖ {shot['error']}")
            else:
                hits = [other["name"] for other in shot["hits"]]
                lasting = shot["ability"]["duracao"]
                text = ("HITS: " + ", ".join(hits)) if hits and shot["ability"]["tipo"] != "COLOCACAO" else (
                    "nobody here" if not lasting else "")
                if lasting:
                    word = {"ZONA": "zone", "ARMADILHA": "trap", "BARREIRA": "barrier"}[shot["ability"]["efeito"]]
                    text = (text + " · " if text else "") + f"leaves a {word} for {lasting} round(s)"
                area_info.setText(f"{how}\n{text} — click to cast.")

        self.battle_board.aimChanged.connect(show_area)

        def update(pin):
            if (pin or {}).get("id") != (current["pin"] or {}).get("id"):
                # Not aiming until the player picks a die (or presses AIM):
                # a click on the map must never roll by surprise.
                current["armed"] = False
            current["pin"] = pin
            attributes = (pin or {}).get("attributes") or {}
            rolls = (pin or {}).get("attribute_dice") or {}
            for key, button in buttons.items():
                button.setVisible(bool(attributes))
                if attributes:
                    # The ficha's real roll (research bonuses / extra dice included).
                    button.setText(f"{ATTRIBUTE_LABELS[key]} ({rolls.get(key) or f'{int(attributes.get(key, 0)) + 1}d20'})")
            chosen_die = custom.currentData()
            custom.blockSignals(True)
            custom.clear()
            attacks = (pin or {}).get("attacks") or {}
            fv_costs = (pin or {}).get("fv_costs") or {}
            dice_info = (pin or {}).get("dice_info") or {}
            for name in (pin or {}).get("custom_dice") or []:
                info = dice_info.get(name) or {}
                label = f"{name}  ⌖" if name in attacks else name
                if info.get("padrao"):
                    label = "👊 " + label + "  (adjacent)"
                if info.get("acerto"):
                    label += f"   🎯 {info['acerto']} → 💥 {info['dano']}"       # attack first, then damage
                elif info.get("dano"):
                    label += f"   {'💚' if info.get('cura') else '💥'} {info['dano']}"
                if fv_costs.get(name):
                    cost = str(fv_costs[name])
                    label += f"  ({cost})" if any(word in cost for word in ("FV", "VIDA")) else f"  ({cost} FV)"
                custom.addItem(label, name)
                tips = [attack_text(attacks[name])] if name in attacks else []
                if info.get("acerto"):
                    kind = {"poder": "PODER", "arma": "ARMA"}.get(info.get("categoria"), "FÍSICO")
                    tips.insert(0, f"{kind}: rolls ACERTO {info['acerto']} first (the target may react), "
                                   f"then DANO {info['dano']}")
                if fv_costs.get(name):
                    cost = str(fv_costs[name])
                    tips.append(f"Costs {cost}" + ("" if any(word in cost for word in ("FV", "VIDA")) else " FV")
                                + " each time it is used")
                if tips:
                    custom.setItemData(custom.count() - 1, " · ".join(tips), Qt.ItemDataRole.ToolTipRole)
            index = custom.findData(chosen_die)
            custom.setCurrentIndex(index if index >= 0 else (0 if custom.count() else -1))
            custom.blockSignals(False)
            custom.setVisible(custom.count() > 0)
            roll_custom.setVisible(custom.count() > 0)
            refresh_targets()

        def die_changed(_index):
            current["armed"] = True       # choosing an attack enters targeting mode
            refresh_targets()

        custom.currentIndexChanged.connect(die_changed)
        return box, update

    def _session_id(self):
        if not is_admin_role(self.user["role"]):
            return self._live_battle_id
        value = self.session_selector.currentData()
        return int(value) if value is not None else None

    def refresh_sessions(self):
        if not is_admin_role(self.user["role"]):
            if self._live_battle_id is not None:
                self.load_session_state(self._live_battle_id)
            else:
                self._show_no_battle()
            return
        user_id = int(self.user["id"])
        self._run(
            lambda: (self.battle.list_sessions(), self.sheets.list_sheets(user_id)),
            self._show_session_list, "LOADING SESSIONS",
        )

    def _layout_page(self):
        """MAP EDITOR (GM): battle maps / encounters as reusable layouts."""
        self.layout_editor = LayoutEditor(self)
        return self.layout_editor

    def _show_session_list(self, result):
        if isinstance(result, tuple):
            rows, sheets = result
            self._battle_sheet_rows = list(sheets or [])
        else:
            rows = result
        current = self._session_id()
        if getattr(self, "_select_session_next", None) is not None:
            # A layout was just loaded into a battle: show that one.
            current, self._select_session_next = self._select_session_next, None
        self.session_selector.blockSignals(True)
        self.session_selector.clear()
        for row in rows:
            row = _plain(row)
            label = f"{row['title']}  //  {row['status']}"
            if row["status"] == "BATTLE":
                label += f"  //  ROUND {row.get('battle_round') or 1}" if row.get("battle_round") else "  //  ROLLING"
            self.session_selector.addItem(label, int(row["id"]))
        index = self.session_selector.findData(current)
        self.session_selector.setCurrentIndex(index if index >= 0 else (0 if rows else -1))
        self.session_selector.blockSignals(False)
        self.battle_sheet.blockSignals(True)
        chosen_sheet = self.battle_sheet.currentData()
        self.battle_sheet.clear()
        self.battle_sheet.addItem("(no ficha)", None)
        for sheet in self._battle_sheet_rows:
            owner = f"  //  {sheet.get('owner_name')}" if sheet.get("owner_name") else ""
            self.battle_sheet.addItem(f"{sheet['name']}{owner}", int(sheet["id"]))
        self.battle_sheet.setCurrentIndex(max(0, self.battle_sheet.findData(chosen_sheet)))
        self.battle_sheet.blockSignals(False)
        self._session_changed()

    def _show_no_battle(self):
        self._battle_state = None
        self._battle_version = None
        self.battle_board.clear_board()
        self.battle_banner_title.setText("NO LIVE BATTLE")
        self.battle_banner_turn.setText(
            "Create or pick a session above." if is_admin_role(self.user["role"])
            else "When the GM starts a battle in your operation it appears here."
        )
        self.session_status.setText("NO SESSION // the GM can create one")
        self.turn_order_list.clear()
        self.turn_order_panel.hide()
        self.battle_log.clear()
        self.battle_me_box.hide()

    def _session_changed(self):
        self._battle_version = None
        self._battle_bg_version = None
        session_id = self._session_id()
        if session_id is None:
            self._show_no_battle()
            return
        self.load_session_state(session_id)

    def load_session_state(self, session_id=None, quiet=False):
        session_id = session_id or self._session_id()
        if session_id is None:
            return
        user_id = int(self.user["id"])
        # 10.24.1: loads are numbered; one that ends after a newer one (the refresh lane and the
        # request lane run side by side) is old news and isn't drawn over it.
        self._battle_load_seq = getattr(self, "_battle_load_seq", 0) + 1
        seq = self._battle_load_seq

        def show(state):
            if seq < getattr(self, "_battle_shown_seq", 0) or self._own_moves_out():
                return
            self._battle_shown_seq = seq
            self._show_session_state(state)

        if quiet and self._poll_lane():
            self._poll_latest("battle-state", lambda: self.battle.session_state(session_id, user_id),
                              show, "LOADING SESSION", stale=lambda: getattr(self, "_user_actions", 0))
            return
        self._run(
            lambda: self.battle.session_state(session_id, user_id),
            show, "LOADING SESSION", quiet=quiet, queue=True if quiet else None,
        )

    def _poll_session(self):
        session_id = self._session_id() if hasattr(self, "session_selector") else None
        # Players in a live battle keep polling from any page (and minimized)
        # so "your turn" still reaches them; the GM polls on the page.
        watching = self.nav.currentRow() == 9 and self.workspace_tabs.currentIndex() == 0
        if not is_admin_role(self.user["role"]) and self._live_battle_id is not None:
            watching = True
        if (
            session_id is None or not watching
            or (getattr(self.auth, "busy", False) and not self._poll_lane())
            or not getattr(self.auth, "sessionActive", False)
            or self.battle_board._drag is not None
        ):
            return

        def checked(version):
            loaded = getattr(self, "_battle_loaded_at", None)
            stale = loaded is None or time.monotonic() - loaded > BATTLE_FULL_RELOAD_SECONDS
            if version is None:
                if not is_admin_role(self.user["role"]) and session_id == self._live_battle_id:
                    # 10.24.1: the GM deleted the live battle: each 2 s poll used to load it
                    # again and pop "Battle session not found." until the 10 s activity check.
                    self._live_battle_changed(None)
                else:
                    self.refresh_sessions()
            elif "battle-state" in getattr(self.auth, "_polls", {}):
                return              # a load is on its way (10.24.1: the next check looks again)
            elif version != self._battle_version or stale or self._battle_state is None \
                    or (self._battle_state.get("session") or {}).get("id") != session_id:
                # 10.22: also every 15 s regardless: a missed change (a player
                # left on round 1 until they restarted) heals by itself.
                self.load_session_state(session_id, quiet=True)
                self._post_battle_events()

        self._poll("battle-version", lambda: self.battle.session_version(session_id), checked,
                   "CHECKING SESSION")

    def _show_session_state(self, state):
        if state is None:
            return
        if state["session"]["id"] != self._session_id():
            # The user picked another session while this one was loading (its
            # own load was dropped as a repeat): load the one now selected.
            if self._session_id() is not None:
                self.load_session_state(quiet=True)
            return
        self._battle_state = state
        self._battle_loaded_at = time.monotonic()
        session = state["session"]
        user_id = int(self.user["id"])
        background_version = session.get("background_version")
        if background_version != self._battle_bg_version and session.get("id") is not None:
            self._battle_bg_version = background_version
            self._load_battle_background(session["id"])
        self._battle_version = self._version_token(session)
        self.battle_board.set_state(state, user_id)
        self._sync_token_images(state)
        pins = {pin["id"]: pin for pin in state["pins"]}
        phase = session.get("phase") or ("BATTLE" if session["status"] == "BATTLE" else "SETUP")
        current = pins.get(session.get("turn_pin_id"))
        own = self._own_battle_pin()
        self.battle_banner_title.setText(
            f"⚔ {session['title'].upper()}"
            + (f"  //  ROUND {session.get('battle_round')}" if phase == "BATTLE" else "")
        )
        if phase == "ROLLING":
            waiting = [pin["name"] for pin in state["pins"] if pin.get("awaiting_roll")]
            turn_text = "ROLLING INITIATIVE // waiting for: " + (", ".join(waiting) or "-")
        elif phase == "BATTLE":
            turn_text = f"TURN: {current['name'] if current else '-'}"
            if current and own and current["id"] == own["id"]:
                left = own.get("move_left")
                speed = int(own.get("move_speed") or 0)
                turn_text = f"▶ YOUR TURN  //  {speed if left is None else int(left)} of {speed} blocks left"
                turn_key = (session["id"], session.get("battle_round"), current["id"])
                if turn_key != getattr(self, "_alerted_turn", None):
                    self._alerted_turn = turn_key
                    self._your_turn_alert(session["title"])
        else:
            turn_text = "SETUP // not started"
        operation = state.get("operation") or {}
        self.battle_banner_turn.setToolTip(f"OPERATION: {operation.get('title', '')}" if operation else "")
        self.battle_banner_turn.setText(turn_text)
        self.session_status.setText(f"{session['title'].upper()} // {phase}")
        admin = bool(state.get("admin"))
        if admin:
            index = self.session_selector.findData(session["id"])
            if index >= 0:
                label = f"{session['title']}  //  " + (
                    f"BATTLE  //  ROUND {session.get('battle_round')}" if phase == "BATTLE"
                    else "BATTLE  //  ROLLING" if phase == "ROLLING" else "SETUP")
                self.session_selector.setItemText(index, label)
            self.session_buttons["start"].setEnabled(phase == "SETUP")
            self.session_buttons["missing"].setEnabled(phase == "ROLLING")
            self.session_buttons["next"].setEnabled(phase == "BATTLE")
            self.session_buttons["end"].setEnabled(phase != "SETUP")
            if phase == "SETUP" and not state.get("active_operation_id") and self.dnd_panel is None:
                self.session_buttons["start"].setToolTip("Open an operation first (OPERATIONS page).")
            else:
                self.session_buttons["start"].setToolTip("")
        ordered = [pins[pin_id] for pin_id in state["order"] if pin_id in pins]
        waiting = [pin for pin in state["pins"] if pin.get("awaiting_roll")]
        listed = ordered + [pin for pin in waiting if pin not in ordered]
        if not listed:
            listed = sorted(state["pins"], key=lambda pin: (pin["kind"], pin["name"]))
        # 10.20.1: cards (qt_turnorder): who acts now glows, NEXT, state / HP / conditions, what's left of the turn.
        turn = session.get("turn_pin_id") if phase == "BATTLE" else None
        alive = [pin for pin in listed if pin.get("state") != "DEFEATED"]
        upcoming = None
        if turn is not None and any(pin["id"] == turn for pin in alive) and len(alive) > 1:
            index = next(i for i, pin in enumerate(alive) if pin["id"] == turn)
            upcoming = alive[(index + 1) % len(alive)]["id"]
        accent = self.themes.get(self._current_theme, THEMES["Classic Green"]).get("accent", "#54f5a1")
        changed = turn is not None and turn != getattr(self, "_turn_card_last", None)
        self._turn_card_last = turn
        # 10.24.1: the cards are made again only when one of them changed (every poll rebuilt
        # them all: a card is a widget, 24 pins = 24 new widgets each time, the main part of the lag).
        cards_key = (accent, turn, upcoming, json.dumps(
            [{field: pin.get(field) for field in TURN_CARD_FIELDS} for pin in listed], sort_keys=True, default=str))
        if cards_key != getattr(self, "_turn_cards_key", None) or self.turn_order_list.count() != len(listed):
            self._turn_cards_key = cards_key
            self.turn_order_list.clear()
            cards = []
            for pin in listed:
                entry = QListWidgetItem()
                entry.setData(Qt.ItemDataRole.UserRole, pin["id"])
                entry.setToolTip(f"{pin['name']} · {pin['kind']} · {pin['state']}"
                                 + (f" · {pin['hp']}/{pin['max_hp']} HP" if pin.get("hp") is not None else "")
                                 + "\nClick: find the pin · double-click: its details")
                card = TurnCard(pin, accent, current=pin["id"] == turn, upcoming=pin["id"] == upcoming)
                entry.setSizeHint(QSize(200, card.height_hint() + 4))
                self.turn_order_list.addItem(entry)
                self.turn_order_list.setItemWidget(entry, card)
                cards.append(card)
            self._turn_pulse.track(cards, flash=changed)
        round_now = int(session.get("battle_round") or 0)
        self.turn_order_panel.title.setText(
            "⠿  TURN ORDER" + (f"  ·  ROUND {round_now}" if phase == "BATTLE" and round_now else
                               "  ·  ROLLING INITIATIVE" if phase == "ROLLING" else ""))
        if changed:
            current_row = next((row for row, pin in enumerate(listed) if pin["id"] == turn), None)
            if current_row is not None:
                self.turn_order_list.scrollToItem(self.turn_order_list.item(current_row),
                                                  QAbstractItemView.ScrollHint.PositionAtCenter)
        self.turn_order_panel.show()
        self.turn_order_panel.raise_()
        self._fit_turn_order()
        log = [str(line) for line in session.get("log") or []]
        if log != getattr(self, "_battle_log_lines", None) or self.battle_log.count() != len(log):
            self._battle_log_lines = log          # 10.24.1: refilled only when a line came in
            self.battle_log.clear()
            for line in reversed(log):
                self.battle_log.addItem(line)
        recent = recent_actions(session.get("log") or [], RECENT_ACTIONS) if phase != "SETUP" else []
        self.battle_recent.setText("\n".join(recent))
        self.battle_recent.setVisible(bool(recent))
        self._show_me_box(own, phase)
        self._show_damage_requests(state)
        self._show_reactions(state)
        if admin:
            self._battle_condition_types = list(state.get("condition_types") or [])
            self._fill_condition_choices()
            self._fill_brush_terrains(session.get("terrains") or [])
            self._fill_condition_origins(state.get("pins") or [])
            turn = session.get("turn_pin_id") if session.get("status") == "BATTLE" else None
            if turn != self._cmd_last_turn:
                self._cmd_last_turn = turn
                acting = next((pin for pin in state.get("pins") or [] if pin["id"] == turn), None)
                # An enemy's / ally's turn: the GM commands it (a player's pin is theirs).
                if acting and acting["kind"] != "PLAYER" and self.battle_cmd_follow.isChecked():
                    self.battle_board.select_pin(acting["id"])
                    token = self.battle_board.tokens.get(acting["id"])
                    if token is not None:
                        self.battle_board.ensureVisible(token)
        self._show_battle_pin(self.battle_board.selected_pin)

    def _your_turn_alert(self, title=""):
        """It's your turn: beep, flash the banner and the taskbar button
        (works while the app is minimized or on another page)."""
        QApplication.alert(self, 0)
        if self.crt_sounds.your_turn():
            QTimer.singleShot(700, self, lambda: self._crt_enabled and self.crt_sounds.start_hum())
        self.app_status_bar.showMessage(f"▶ YOUR TURN // {title}".rstrip(" /"), 10000)
        if self.nav.currentRow() != 9 or self.workspace_tabs.currentIndex() != 0:
            self.nav.item(9).setText("▶ YOUR TURN // BATTLE")
            QTimer.singleShot(15000, self, lambda: self.nav.item(9).setText(
                "⚔ BATTLE // LIVE" if self._live_battle_id is not None else self.page_names[9]))
        flashes = {"left": 8}

        def blink():
            on = flashes["left"] % 2 == 0
            self.battle_banner.setProperty("alert", on)
            self.battle_banner.style().unpolish(self.battle_banner)
            self.battle_banner.style().polish(self.battle_banner)
            flashes["left"] -= 1
            if flashes["left"] >= 0:
                QTimer.singleShot(260, self, blink)
            else:
                self.battle_banner.setProperty("alert", False)
                self.battle_banner.style().unpolish(self.battle_banner)
                self.battle_banner.style().polish(self.battle_banner)

        blink()

    def _sync_token_images(self, state):
        """10.22: the fichas' pin pictures, downloaded only when one changed."""
        cache = getattr(self, "_token_cache", None)
        if cache is None:
            cache = self._token_cache = {}
        wanted = {int(pin.get("token_sheet") or pin["sheet_id"]): int(pin["token_version"])
                  for pin in state.get("pins") or []
                  if (pin.get("token_sheet") or pin.get("sheet_id")) and pin.get("token_version")}
        for sheet_id in [key for key in cache if key not in wanted]:
            cache.pop(sheet_id)
        missing = {sheet_id: version for sheet_id, version in wanted.items()
                   if (cache.get(sheet_id) or (None,))[0] != version}
        self.battle_board.set_token_images({key: image for key, (_v, image) in cache.items()})
        if not missing:
            return
        known = {key: version for key, (version, _image) in cache.items()}

        def absorb(found):
            for sheet_id, entry in (found or {}).items():
                image = QImage()
                try:
                    image.loadFromData(base64.b64decode(entry["image"]))
                except (ValueError, TypeError):
                    continue
                if not image.isNull():
                    cache[int(sheet_id)] = (int(entry["version"]), image)
            self.battle_board.set_token_images({key: image for key, (_v, image) in cache.items()})

        if self.dnd_panel is not None:
            sheets = self.dnd_panel.sheets
            load = lambda: sheets.images({key: known.get(key, 0) for key in missing})  # noqa: E731
        else:
            load = lambda: self.sheets.tokens(list(missing), known)  # noqa: E731
        self._poll("pin-pictures", load, absorb, "LOADING PIN PICTURES")

    @staticmethod
    def _version_token(session):
        return session.get("token")

    def _own_battle_pin(self):
        state = self._battle_state or {}
        return next((pin for pin in state.get("pins", []) if pin.get("own")), None)

    def _show_me_box(self, pin, phase):
        if not pin or self.dnd_panel is not None:
            self.battle_me_box.hide()
            return
        self.battle_me_box.show()
        self.battle_me_name.setText(f"YOU // {pin['name']}")
        # 10.23: in the fight the app keeps VIDA / FV (the GM fixes them): no ± rows on the player's panel.
        self.battle_me_vitals.setVisible(phase != "BATTLE")
        parts = ["<b style='color:#ff6b6b'>DOWN</b>"] if pin.get("state") == "DEFEATED" else []
        if pin.get("hp") is not None:
            parts.append(f"VIDA {pin['hp']}/{pin['max_hp']}")
        if pin.get("fv") is not None:
            parts.append(f"FV {pin['fv']}/{pin['max_fv']}")
        if pin.get("initiative") is None and phase != "SETUP":
            parts.append("no initiative yet")
        lines = [" · ".join(parts)]
        actions = pin.get("actions")
        if actions:
            # 10.20: 1 movement action, 1 standard action, free actions.
            lines.append(self._actions_line(actions, pin))
        for entry in pin.get("conditions") or []:
            detail = entry.get("summary") or (f"{entry['rounds']} rd" if entry.get("rounds") else "")
            if entry.get("from"):
                detail = (detail + " · " if detail else "") + f"from {entry['from']}"
            lines.append(f"<span style='color:#ffb36b'>{html.escape(entry['name'])}</span>"
                         + (f" <span style='color:#91a99b'>— {html.escape(detail)}</span>" if detail else ""))
        state = self._battle_state or {}
        mine = [request for request in state.get("requests") or [] if request.get("pin_id") == pin["id"]]
        for request in mine:
            if request.get("kind") == "MOVE":
                what = html.escape(request["label"])
            elif request.get("kind") == "PERK":
                what = f"✨ {html.escape(request['label'])}"
            else:
                hit = ((request.get("payload") or {}).get("reacao") or {}).get("acerto") \
                    or (request.get("payload") or {}).get("acerto") or {}
                waits = bool((request.get("payload") or {}).get("rolagem")) \
                    and not (request.get("payload") or {}).get("dano_rolado")
                what = (f"{html.escape(request['label'])} → {html.escape(request['target_name'])}: "
                        + (f"🎯 {int(hit.get('total') or 0)} → " if hit else "")
                        + ("💥 after the reaction" if waits else f"💥 {request['total']}"))
            late = " (out of turn)" if request.get("kind") in ("MOVE", "ACTION") else ""
            reaction = (request.get("payload") or {}).get("reacao") or {}
            if reaction.get("estado") == "AGUARDANDO" and reaction.get("quem") == "JOGADOR":
                who = f"{request['target_name']}'s reaction (ACERTO {reaction['acerto']['total']})"
                lines.append(f"<span style='color:#ffd54a'>⏳ {what} — waiting for {html.escape(who)}</span>")
                continue
            if reaction.get("estado") == "FEITA":
                what += f" · {html.escape(str(reaction.get('texto') or ''))}"
            lines.append(f"<span style='color:#ffd54a'>⏳ {what}{late} — waiting for the GM</span>")
        if not pin.get("sheet_id"):
            lines.append("<span style='color:#91a99b'>No ficha linked: only d20 rolls.</span>")
        self.battle_me_stats.setText("<br>".join(lines))
        self._clear_layout(self.battle_me_saves_layout)
        session = state.get("session") or {}
        my_turn = phase == "BATTLE" and session.get("turn_pin_id") == pin["id"]
        has_saves = False
        for entry in pin.get("conditions") or []:
            save = (entry.get("custom") or {}).get("save")
            if not save or not my_turn:
                continue
            has_saves = True
            tried = entry.get("save_round") == session.get("battle_round")
            dice = ATTRIBUTE_LABELS.get(save["dados"], save["dados"])
            button = QPushButton(f"🛡 SAVE {entry['name']} ({dice} ≥ {save['cd']})")
            button.setObjectName("vitalButton")
            button.setEnabled(not tried)
            button.setToolTip("Already tried this round" if tried else "Roll to shake it off (once per round)")
            button.clicked.connect(lambda _c=False, name=entry["name"]: self._roll_condition_save(pin["id"], name))
            self.battle_me_saves_layout.addWidget(button)
        self.battle_me_saves.setVisible(has_saves)
        has_fv = pin.get("fv") is not None
        for (stat, _delta), button in self._battle_vital_buttons.items():
            button.setEnabled(stat == "vida" or has_fv)
        self.battle_roll_initiative.setVisible(bool(pin.get("awaiting_roll")) and phase != "SETUP")
        self.battle_use_perk.setVisible(phase == "BATTLE" and bool(pin.get("sheet_id")))
        self.battle_dash.setVisible(phase == "BATTLE" and bool(actions) and bool(actions.get("standard"))
                                    and not actions.get("ran") and pin.get("state") != "DEFEATED")
        aura = pin.get("aura")
        self.battle_aura.setVisible(phase == "BATTLE" and isinstance(aura, dict))
        if isinstance(aura, dict):
            self.battle_aura.setChecked(bool(aura.get("on")))
            self.battle_aura.setText("🌿  AURA: ON (1d3 FV / turn)" if aura.get("on") else "🌿  AURA: OFF")
        undo = int(pin.get("reforco") or 0)
        self.battle_reforco.setVisible(phase == "BATTLE" and undo > 0)
        self.battle_reforco.setText(f"🦴  REFORÇO ÓSSEO: UNDO {undo} OF THE LAST HIT")
        self._update_me_rolls(pin)

    def _load_battle_background(self, session_id):
        user_id = int(self.user["id"])

        def show(background):
            import base64
            pixmap = None
            opacity = 70
            if background:
                pixmap = QPixmap()
                pixmap.loadFromData(base64.b64decode(background["image_b64"]))
                opacity = int(background.get("opacity") or 70)
            self.battle_board.set_background(pixmap, opacity)
            if self._battle_state:
                self.battle_board.set_state(self._battle_state, user_id)

        self._run(lambda: self.battle.background(session_id, user_id), show,
                  "LOADING MAP IMAGE", quiet=True, queue=True)

    def _battle_background_menu(self):
        session_id = self._session_id()
        if session_id is None:
            QMessageBox.information(self, "Background", "Create or select a session first.")
            return
        menu = QMenu(self)
        menu.addAction("Choose image (floor plan, photo)...", self._choose_battle_background)
        menu.addAction("Image opacity...", self._battle_background_opacity)
        menu.addAction("Remove image", lambda: self._battle_call(
            lambda: self.battle.set_background(session_id, "", int(self.user["id"])), "REMOVING IMAGE"))
        _exec_menu(menu, self.cursor().pos())

    def _choose_battle_background(self):
        session_id = self._session_id()
        path, _ = QFileDialog.getOpenFileName(
            self, "Battle map image", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)"
        )
        if not path or session_id is None:
            return
        image = QImage(path)
        if image.isNull():
            QMessageBox.warning(self, "Background", "That file is not an image Qt can read.")
            return
        if max(image.width(), image.height()) > 1800:
            image = image.scaled(1800, 1800, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        encoded = self._encode_image(image, "JPEG", 82)
        actor = int(self.user["id"])
        self._battle_call(lambda: self.battle.set_background(session_id, encoded, actor), "UPLOADING MAP IMAGE")

    def _battle_background_opacity(self):
        session_id = self._session_id()
        if session_id is None:
            return
        value, ok = QInputDialog.getInt(self, "Image opacity", "Opacity (10-100 %)", 70, 10, 100, 5)
        if ok:
            actor = int(self.user["id"])
            self._battle_call(lambda: self.battle.set_background_opacity(session_id, value, actor),
                              "UPDATING IMAGE")

    def _battle_pin(self, pin_id):
        state = self._battle_state or {}
        return next((pin for pin in state.get("pins", []) if pin["id"] == pin_id), None)

    def _open_battle_log(self):
        self._log_window.show()
        self._log_window.raise_()
        self._log_window.activateWindow()

    def _open_pin_window(self, pin_id):
        """The pin's details (and the GM's editor) in a window of its own."""
        if pin_id is None:
            return
        self.battle_board.select_pin(pin_id)
        self._show_battle_pin(pin_id)
        pin = self._battle_pin(pin_id) or {}
        self._pin_window.setWindowTitle(f"Pin // {pin.get('name', '')}")
        self._pin_window.show()
        self._pin_window.raise_()
        self._pin_window.activateWindow()

    def _save_turn_panel_state(self, collapsed, x_fraction, y_fraction):
        try:
            save_app_preferences(turn_panel_collapsed=bool(collapsed), turn_panel_x=round(float(x_fraction), 4),
                                 turn_panel_y=round(float(y_fraction), 4))
        except (OSError, ValueError) as exc:
            self.app_status_bar.showMessage(f"Turn order position not saved: {exc}", 5000)

    def _fit_turn_order(self):
        """The floating TURN ORDER is as tall as its list (up to the map)."""
        rows = self.turn_order_list.count()
        self.turn_order_list.doItemsLayout()
        height = sum(max(self.turn_order_list.sizeHintForRow(index),
                         self.turn_order_list.visualItemRect(self.turn_order_list.item(index)).height())
                     for index in range(rows)) + 2 * self.turn_order_list.frameWidth() + 4 * rows + 8
        self.turn_order_panel.set_content_height(height if rows else 40)

    def _focus_battle_pin(self, pin_id):
        self.battle_board.select_pin(pin_id)
        self._show_battle_pin(pin_id)
        token = self.battle_board.tokens.get(pin_id)
        if token is not None:
            self.battle_board.centerOn(token)

    def _show_battle_pin(self, pin_id):
        pin = self._battle_pin(pin_id)
        if self.dnd_panel is not None:
            self.dnd_panel.show_pin(pin)
        admin = is_admin_role(self.user["role"])
        if not pin:
            self.battle_pin_card.setText("Select a pin on the map.")
            self.battle_pin_controls.setVisible(False)
            self.battle_pin_rolls.setVisible(False)
            if admin:
                self._show_command(None)
            return
        color = KIND_COLORS.get(pin["kind"], "#cccccc")
        state_color = {"INTACT": "#45db88", "HURT": "#ff9d45", "DEFEATED": "#9fb3a6"}[pin["state"]]
        owner = pin.get("user_name") or ""
        if pin.get("sheet_name"):
            owner = (owner + " // " if owner else "") + f"ficha {pin['sheet_name']}"
        lines = [
            f"<div style='font-size:13pt; font-weight:700; color:{color}'>{html.escape(pin['name'])}</div>",
            f"<div>{pin['kind']}" + (f" // {html.escape(str(owner))}" if owner else "") + "</div>",
            f"<div style='color:{state_color}; font-weight:700'>{pin['state']}</div>",
        ]
        if pin.get("hp") is not None:
            lines.append(f"<div>HP {pin['hp']} / {pin['max_hp']}</div>")
        if pin.get("fv") is not None:
            lines.append(f"<div>FV {pin['fv']} / {pin['max_fv']}</div>")
        if pin.get("awaiting_roll"):
            lines.append("<div style='color:#ffd54a'>Waiting for initiative roll</div>")
        elif pin.get("initiative") is not None:
            roll = f" (rolled {pin['roll']})" if pin.get("roll") is not None else ""
            lines.append(f"<div>Initiative {pin['initiative']}{roll}</div>")
        if pin.get("actions"):
            lines.append(f"<div>{self._actions_line(pin['actions'], pin)}</div>")      # its turn: what's left
        for entry in pin.get("conditions") or []:
            detail = entry.get("summary") or (f"{entry['rounds']} rd" if entry.get("rounds") else "")
            if entry.get("from"):
                detail = (detail + " · " if detail else "") + f"from {entry['from']}"
            lines.append(f"<div style='color:#ffb36b'>{html.escape(entry['name'])}"
                         + (f" <span style='color:#91a99b'>— {html.escape(detail)}</span>" if detail else "")
                         + "</div>")
        if pin.get("move_left") is not None:
            lines.append(f"<div>Blocks left this turn: {pin['move_left']} / {pin.get('move_speed')}</div>")
        if pin.get("own"):
            lines.append("<div style='color:#ffd54a'>Your pin: drag it to move.</div>")
        self.battle_pin_card.setText("".join(lines))
        self.battle_pin_controls.setVisible(admin)
        if admin:
            # The GM acts with the COMMAND box; this tab only edits the pin.
            self.battle_pin_rolls.setVisible(False)
            self._update_pin_rolls(None)
            self._show_command(pin)
            self.battle_max_hp.setEnabled(not pin.get("sheet_id"))
            self.battle_preset.setEnabled(pin["kind"] == "ENEMY")
            if getattr(self, "_pin_editor_dirty", None) != pin["id"]:
                base = {
                    "id": pin["id"], "hp": int(pin.get("hp", 0)), "max_hp": int(pin.get("max_hp", 1)),
                    "preset_initiative": int(pin.get("preset_initiative") or 0),
                    "move_speed": int(pin.get("move_speed") if pin.get("move_speed") is not None else 5),
                    "hidden": bool(pin.get("hidden")), "sheet_id": pin.get("sheet_id"),
                }
                self._filling_pin_editor = True
                try:
                    self.battle_hp.setValue(base["hp"])
                    self.battle_max_hp.setValue(base["max_hp"])
                    self.battle_preset.setValue(base["preset_initiative"])
                    self.battle_move_speed.setValue(base["move_speed"])
                    self.battle_hidden.setChecked(base["hidden"])
                    index = self.battle_sheet.findData(base["sheet_id"])
                    self.battle_sheet.setCurrentIndex(index if index >= 0 else 0)
                finally:
                    self._filling_pin_editor = False
                self._pin_editor_base, self._pin_editor_dirty = base, None
            self._clear_layout(self.battle_conditions_layout)
            for entry in pin.get("conditions") or []:
                chip = QPushButton(entry["name"] + (f" · {entry['rounds']}" if entry.get("rounds") else " · ∞"))
                chip.setObjectName("conditionChip")
                chip.setToolTip((entry.get("summary") or "Click to remove")
                                + (f" · from {entry['from']}" if entry.get("from") else ""))
                chip.clicked.connect(
                    lambda _c=False, pid=pin["id"], item=entry: self._condition_chip_menu(pid, item)
                )
                self.battle_conditions_layout.addWidget(chip)

    def _condition_chip_menu(self, pin_id, entry):
        actor = int(self.user["id"])
        menu = QMenu(self)
        if entry.get("summary"):
            menu.addAction(entry["summary"]).setEnabled(False)
        if entry.get("from"):
            menu.addAction(f"From: {entry['from']}").setEnabled(False)
        if entry.get("summary") or entry.get("from"):
            menu.addSeparator()
        if (entry.get("custom") or {}).get("save"):
            menu.addAction("Roll its save now", lambda: self._roll_condition_save(pin_id, entry["name"]))
        menu.addAction("Remove", lambda: self._battle_call(
            lambda: self.battle.remove_condition(pin_id, entry["name"], actor), "REMOVING CONDITION"))
        _exec_menu(menu, self.cursor().pos())

    def _roll_condition_save(self, pin_id, name):
        actor = int(self.user["id"])

        def done(passed):
            self.app_status_bar.showMessage(
                f"SAVE vs {name} // {'PASSED — it ended' if passed else 'FAILED'}", 8000)
            self.load_session_state(quiet=True)
            self._post_battle_events()

        self._run(lambda: self.battle.roll_save(pin_id, name, actor), done, "ROLLING SAVE")

    def _fill_brush_terrains(self, terrains):
        """The GM's terrains as PAINT entries after the built-in ones."""
        combo = self.session_brush
        wanted = [str(item.get("name")) for item in terrains if item.get("name")]
        have = [combo.itemData(index) for index in range(self._brush_base, combo.count())]
        if have == wanted:
            return
        current = combo.currentData()
        combo.blockSignals(True)
        while combo.count() > self._brush_base:
            combo.removeItem(self._brush_base)
        for name in wanted:
            combo.addItem(f"PAINT {name}", name)
            combo.setItemData(combo.count() - 1, f"{name}: difficult terrain (2 blocks per step)",
                              Qt.ItemDataRole.ToolTipRole)
        index = combo.findData(current)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.blockSignals(False)
        self.battle_board.brush = combo.currentData()

    def _terrain_types_dialog(self):
        """GM: the difficult terrains (LAMA, GELO, ESCOMBROS...): a name and a
        colour; all cost 2 blocks per step (Adaptação Orgânica: 1)."""
        actor = int(self.user["id"])
        dialog = QDialog(self)
        dialog.setWindowTitle("TERRAIN TYPES")
        dialog.resize(440, 380)
        layout = QVBoxLayout(dialog)
        intro = QLabel("Your own difficult terrains. Each one is painted with its colour and costs 2 blocks per "
                       "step, like WATER (Adaptação Orgânica walks them for 1).")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        listing = QListWidget()
        layout.addWidget(listing, 1)
        row = QHBoxLayout()
        name = QLineEdit()
        name.setMaxLength(20)
        name.setPlaceholderText("Name (e.g. LAMA)")
        row.addWidget(name, 1)
        color = QPushButton()
        color.chosen = "#6b8e23"

        def show_color():
            color.setText(color.chosen)
            color.setStyleSheet(f"background: {color.chosen}; color: #ffffff;")

        def pick_color():
            picked = QColorDialog.getColor(QColor(color.chosen), dialog, "Terrain colour")
            if picked.isValid():
                color.chosen = picked.name()
                show_color()

        color.clicked.connect(pick_color)
        show_color()
        row.addWidget(color)
        layout.addLayout(row)
        buttons = QHBoxLayout()
        new = QPushButton("NEW")
        new.setToolTip("Start a new terrain (nothing selected)")
        add = QPushButton("SAVE")
        add.setToolTip("Saves the selected terrain, or adds a new one when none is selected")
        remove = QPushButton("DELETE")
        remove.setToolTip("Deletes the selected terrain: the tiles painted with it become floor")
        close = QPushButton("CLOSE")
        for button in (new, add, remove, close):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        types = []

        def fill(result):
            types[:] = result or []
            listing.clear()
            for item in types:
                entry = QListWidgetItem(item["name"])
                entry.setIcon(self._swatch_icon(item["color"]))
                entry.setData(Qt.ItemDataRole.UserRole, item["id"])
                listing.addItem(entry)

        def reload(_result=None):
            self._run(lambda: self.battle.terrain_types(actor), fill, "LOADING TERRAINS", quiet=True)
            self.load_session_state(quiet=True)
            editor = getattr(self, "layout_editor", None)
            if editor is not None:
                editor.refresh()

        def selected():
            item = listing.currentItem()
            found = next((t for t in types if item and t["id"] == item.data(Qt.ItemDataRole.UserRole)), None)
            if found:
                name.setText(found["name"])
                color.chosen = found["color"]
                show_color()

        def start_new():
            listing.clearSelection()
            listing.setCurrentItem(None)
            name.clear()
            name.setFocus()

        def save():
            item = listing.currentItem()
            type_id = item.data(Qt.ItemDataRole.UserRole) if item is not None and item.isSelected() else None
            text, chosen = name.text(), color.chosen
            self._run(lambda: self.battle.save_terrain_type(text, chosen, actor, type_id), reload, "SAVING TERRAIN")

        def delete():
            item = listing.currentItem()
            if item is None:
                return
            type_id = item.data(Qt.ItemDataRole.UserRole)
            self._run(lambda: self.battle.delete_terrain_type(type_id, actor), reload, "DELETING TERRAIN")

        listing.currentItemChanged.connect(lambda *_args: selected())
        new.clicked.connect(start_new)
        add.clicked.connect(save)
        remove.clicked.connect(delete)
        close.clicked.connect(dialog.accept)
        reload()
        _exec_dialog(dialog)

    @staticmethod
    def _swatch_icon(color):
        pixmap = QPixmap(14, 14)
        pixmap.fill(QColor(color))
        return QIcon(pixmap)

    def _condition_presets(self):
        if self.system.key != "dnd5e":
            return CONDITION_PRESETS
        try:
            from .systems.dnd5e.combat import CONDITIONS
        except ImportError:
            from systems.dnd5e.combat import CONDITIONS
        return CONDITIONS

    def _fill_condition_choices(self):
        """Presets + the GM's own condition types in the ADD box."""
        combo = self.battle_condition_name
        text = combo.currentText()
        custom = getattr(self, "_battle_condition_types", [])
        own = {item["name"] for item in custom}
        # (a preset the GM gave rules to, like ENVENENADO since 10.15, is listed once: with its rules)
        presets = [name for name in self._condition_presets() if name not in own]
        names = presets + [item["name"] for item in custom]
        existing = [combo.itemText(index) for index in range(combo.count())]
        if existing == names:
            return
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(names)
        for index, item in enumerate(custom, start=len(presets)):
            combo.setItemData(index, item["summary"], Qt.ItemDataRole.ToolTipRole)
        combo.setCurrentText(text)
        combo.blockSignals(False)

    def _condition_choice_changed(self, _index):
        name = self.battle_condition_name.currentText().strip().upper()
        for item in getattr(self, "_battle_condition_types", []):
            if item["name"] == name:
                self.battle_condition_rounds.setValue(int(item["config"].get("turnos") or 0))
                return

    def _add_battle_condition(self):
        pin_id = self.battle_board.selected_pin
        name = self.battle_condition_name.currentText().strip()
        if pin_id is None or not name:
            return
        rounds = self.battle_condition_rounds.value() or None
        actor = int(self.user["id"])
        by, origem = self._condition_origin()
        self._battle_call(lambda: self.battle.add_condition(pin_id, name, rounds, actor, by=by, origem=origem),
                          "ADDING CONDITION")

    def _condition_origin(self):
        """(pin id, None) when a pin of the list is picked, (None, text) for
        the GM's own words, (None, None) for no origin."""
        combo = self.battle_condition_origin
        text = combo.currentText().strip()
        if not text:
            return None, None
        index = combo.findText(text)
        if index > 0 and combo.itemData(index) is not None:
            return int(combo.itemData(index)), None
        return None, text

    def _fill_condition_origins(self, pins):
        combo = self.battle_condition_origin
        wanted = [(str(pin.get("name") or "?"), pin["id"]) for pin in pins]
        have = [(combo.itemText(index), combo.itemData(index)) for index in range(1, combo.count())]
        if have == wanted:
            return
        text = combo.currentText()
        combo.blockSignals(True)
        while combo.count() > 1:
            combo.removeItem(1)
        for name, pin_id in wanted:
            combo.addItem(name, pin_id)
        combo.setEditText(text)
        combo.blockSignals(False)

    def _battle_roll(self, pin_id, key, result_label, target_id=None, area=False, aim=None, cell=False):
        if pin_id is None:
            return
        actor = int(self.user["id"])
        aim = aim if aim is not None else self.battle_board.aim

        def shown(roll):
            details = ", ".join(str(item) for item in roll["details"])
            text = f"🎲 {roll['label']} ({roll['expr']}, {roll['modo']}): {details} → {roll['total']}"
            hit = roll.get("acerto_roll")
            later = roll.get("total") is None              # rolled after the reaction
            if hit:
                # Attack first; the target reacts; then the damage.
                text = (f"🎯 ACERTO {hit['total']} ({hit['expr']}: {', '.join(str(d) for d in hit['details'])})\n"
                        + (f"💥 DANO {roll['label']} ({roll['expr']}): rolled "
                           + ("if the GM accepts" if roll.get("out_of_turn") else "after the reaction")
                           if later else f"💥 DANO {roll['label']} ({roll['expr']}): {details} → {roll['total']}"))
            if roll.get("placed"):
                text = f"📍 {roll['label']} placed"
            if roll.get("missed"):
                text = f"💨 {roll['label']} at the {roll['target']}: nothing there"
            if roll.get("cost_text"):
                text += f"  💡 {roll['cost_text']}"
            elif roll.get("fv_cost"):
                text += f"  💡 -{roll['fv_cost']} FV"
            effect = roll.get("effect")
            if effect:
                word = {"ZONA": "zone", "ARMADILHA": "trap", "BARREIRA": "barrier"}.get(effect["kind"], "effect")
                text += f"  📍 {word} on {effect['cells']} tile(s) for {effect['rounds']} round(s)"
            if roll.get("out_of_turn"):
                text += ("  ⏳ NOT YOUR TURN // sent to the GM: nothing happens (no FV, no damage) "
                         "unless they ACCEPT")
            elif roll.get("placed") or roll.get("missed"):
                pass
            elif later and roll.get("pending"):
                text += f"  ⏳ attack on {roll['target']} sent to the GM: reaction first, then the damage"
            elif later:
                text += f"  ⏳ {roll['target']} reacts first, then the damage is rolled"
            elif roll.get("area") and roll.get("pending"):
                text += f"  ⏳ {roll['total']} damage to {roll['target']} sent to the GM (waiting for ACCEPT)"
            elif roll.get("area"):
                down = [name for name, state in (roll.get("states") or {}).items() if state == "DEFEATED"]
                text += f"  💥 {roll['total']} damage to {roll['target']}"
                if down:
                    text += " — DEFEATED: " + ", ".join(down)
            elif roll.get("target") and roll.get("pending"):
                text += f"  ⏳ {roll['total']} damage to {roll['target']} sent to the GM (waiting for ACCEPT)"
            elif roll.get("target"):
                text += f"  💥 {roll['total']} damage to {roll['target']}"
                if roll.get("state") == "DEFEATED":
                    text += " — DEFEATED"
            result_label.setText(text)
            result_label.show()
            self.load_session_state(quiet=True)
            self._post_battle_events()

        if area or cell:
            self._run(lambda: self.battle.damage_roll(pin_id, key, None, actor, aim=aim), shown, "ROLLING AREA DAMAGE")
        elif target_id is not None and key not in dict(ATTRIBUTE_BUTTONS) and key != "d20":
            self._run(lambda: self.battle.damage_roll(pin_id, key, target_id, actor), shown, "ROLLING DAMAGE")
        else:
            self._run(lambda: self.battle.roll_for_pin(pin_id, key, actor), shown, "ROLLING")

    def _adjust_my_vitals(self, stat, delta):
        """Clicks are summed for a moment and sent as one change, so tapping
        -1 three times quickly really takes 3 (and is one log line)."""
        if not self._own_battle_pin():
            return
        pending = getattr(self, "_pending_vitals", None)
        if pending is None:
            pending = self._pending_vitals = {"vida": 0, "fv": 0}
            QTimer.singleShot(350, self, self._send_my_vitals)
        pending[stat] += int(delta)
        total = ", ".join(f"{key.upper()} {value:+d}" for key, value in pending.items() if value)
        self.app_status_bar.showMessage(f"SENDING {total}" if total else "", 1500)

    def _send_my_vitals(self):
        pending, self._pending_vitals = getattr(self, "_pending_vitals", None) or {}, None
        pin = self._own_battle_pin()
        if not pin or not any(pending.values()):
            return
        actor = int(self.user["id"])
        changes = {key: value for key, value in pending.items() if value}

        def done(result):
            self.load_session_state(quiet=True)
            self._post_battle_events()
            if result.get("state") == "DEFEATED":
                self.app_status_bar.showMessage("YOU ARE DOWN // VIDA 0", 6000)

        self._run_step(lambda: self.battle.adjust_vitals(pin["id"], actor, **changes), done, "UPDATING VIDA / FV")

    def _battle_move_rejected(self, message):
        self.app_status_bar.showMessage(message, 5000)

    def _battle_fog_menu(self):
        session_id = self._session_id()
        if session_id is None:
            QMessageBox.information(self, "Fog of war", "Create or select a session first.")
            return
        session = (self._battle_state or {}).get("session") or {}
        fog_on = bool((session.get("fog") or {}).get("on"))
        actor = int(self.user["id"])
        menu = QMenu(self)
        menu.addAction("Turn fog OFF" if fog_on else "Turn fog ON (players only see revealed cells)",
                       lambda: self._battle_call(lambda: self.battle.set_fog(session_id, actor, on=not fog_on),
                                                 "UPDATING FOG"))
        menu.addAction("Reveal the whole map", lambda: self._battle_call(
            lambda: self.battle.set_fog(session_id, actor, everything=True), "REVEALING MAP"))
        menu.addAction("Cover the whole map", lambda: self._battle_call(
            lambda: self.battle.set_fog(session_id, actor, everything=False), "COVERING MAP"))
        menu.addSeparator()
        hint = menu.addAction("Tip: brush REVEAL FOG / COVER WITH FOG paints cells")
        hint.setEnabled(False)
        _exec_menu(menu, self.cursor().pos())

    def roll_my_initiative(self):
        pin = self._own_battle_pin()
        if not pin:
            return
        actor = int(self.user["id"])

        def rolled(value):
            self.app_status_bar.showMessage(f"INITIATIVE // you rolled {value}", 8000)
            self.load_session_state(quiet=True)

        self._run(lambda: self.battle.roll_initiative(pin["id"], actor), rolled, "ROLLING INITIATIVE")

    @staticmethod
    def _actions_line(actions, pin):
        """'⚔ STANDARD: READY · 👣 4 BLOCKS LEFT' for the pin on its turn."""
        standard = ("<span style='color:#54f5a1'>⚔ STANDARD: READY</span>" if actions.get("standard")
                    else "<span style='color:#91a99b'>⚔ STANDARD: USED</span>")
        extra = actions.get("extra") or {}
        extras = " · ".join(f"<span style='color:#ffd54a'>+1 {'POWER' if kind == 'poder' else 'WEAPON / ITEM'}"
                            "</span>" for kind, count in extra.items() for _ in range(int(count)))
        left = pin.get("move_left")
        move = f"👣 {left} BLOCK(S) LEFT" + (" (RAN)" if actions.get("ran") else "") if left is not None else ""
        return " · ".join(part for part in (standard, extras, move) if part)

    def run_my_pin(self):
        """🏃 CORRER: the standard action spent on moving all the blocks again."""
        pin = self._own_battle_pin()
        if not pin:
            return
        actor = int(self.user["id"])
        self._battle_call(lambda: self.battle.dash(pin["id"], actor), "RUNNING")

    def toggle_my_aura(self):
        pin = self._own_battle_pin()
        if not pin:
            return
        on, actor = self.battle_aura.isChecked(), int(self.user["id"])
        self._battle_call(lambda: self.battle.set_aura(pin["id"], on, actor), "SWITCHING THE AURA")

    def use_my_reforco(self):
        pin = self._own_battle_pin()
        if not pin:
            return
        actor = int(self.user["id"])
        self._battle_call(lambda: self.battle.use_reforco(pin["id"], actor), "REFORÇO ÓSSEO")

    def use_my_perk(self):
        pin = self._own_battle_pin()
        if not pin:
            return
        actor = int(self.user["id"])
        self._run(lambda: self.battle.perk_options(pin["id"], actor),
                  lambda options: self._perk_dialog(pin, options), "LOADING PERKS")

    def _perk_dialog(self, pin, options):
        """10.19: the ✨ USAR PERK window (qt_perks.PerkDialog)."""
        if not options:
            QMessageBox.information(
                self, "USAR PERK",
                "No battle perks to use yet: research them on the RESEARCH page. They work on your main "
                "ficha (★).")
            return
        theme = self.themes.get(self._current_theme, THEMES["Classic Green"])
        state = self._battle_state or {}
        mine = next((other for other in state.get("pins") or [] if other.get("id") == pin["id"]), pin)
        dialog = PerkDialog(self, mine, options, state.get("pins") or [], theme.get("accent", "#54f5a1"))
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted or not dialog.result_args():
            return
        args, actor = dialog.result_args(), int(self.user["id"])

        def done(result):
            if result.get("pending"):
                message = "PERK // waiting for the GM"
            else:
                message = "PERK // " + (result.get("text") or "used")
            self.app_status_bar.showMessage(message[:160], 9000)
            self.load_session_state(quiet=True)
            self._post_battle_events()

        self._run(lambda: self.battle.request_perk(pin["id"], args["key"], args["note"], actor,
                                                   target_pin_id=args["target"], choice=args["choice"],
                                                   amount=args["amount"]),
                  done, "USING A PERK")

    def roll_missing_initiative(self):
        session_id = self._session_id()
        if session_id is None:
            return
        actor = int(self.user["id"])
        self._battle_call(lambda: self.battle.roll_missing(session_id, actor), "ROLLING FOR MISSING PLAYERS")

    def _post_battle_events(self):
        """GM app: post queued battle events (any player's rolls included) to
        the battle webhook. Without a webhook they are just marked done."""
        if not is_admin_role(self.user["role"]) or not getattr(self.auth, "sessionActive", True):
            return
        try:
            from .discord_webhooks import get_webhook_url, send_battle_events
        except ImportError:
            from discord_webhooks import get_webhook_url, send_battle_events
        actor = int(self.user["id"])
        url = get_webhook_url("battle")

        def posted(events):
            if events and url:
                send_battle_events(events, on_error=self.webhookError.emit, url=url)

        if self._poll_lane():
            # 10.24.1: beside the GM's own clicks (on the request lane every GM click waited for it:
            # it runs after each change of the board and every 10 s).
            self._poll_latest("battle-events", lambda: self.battle.claim_events(actor), posted,
                              "POSTING BATTLE EVENTS")
            return
        self._run(lambda: self.battle.claim_events(actor), posted, "POSTING BATTLE EVENTS",
                  quiet=True, queue=True)

    def _battle_call(self, operation, label):
        def done(_result):
            self.load_session_state()
            self._post_battle_events()

        self._run(operation, done, label)

    def _battle_quick_hp(self, delta):
        pin_id = self.battle_board.selected_pin
        if pin_id is None:
            return
        actor = int(self.user["id"])

        def done(_result):
            self.load_session_state()
            self._post_battle_events()

        self._run_step(lambda: self.battle.adjust_hp(pin_id, delta, actor), done, "UPDATING HP")

    def _save_battle_pin(self):
        pin_id = self.battle_board.selected_pin
        if pin_id is None:
            return
        actor = int(self.user["id"])
        pin = self._battle_pin(pin_id) or {}
        base = self._pin_editor_base if self._pin_editor_base.get("id") == pin_id else {}
        edited = {
            "hp": self.battle_hp.value(),
            "max_hp": self.battle_max_hp.value(),
            "preset_initiative": self.battle_preset.value(),
            "hidden": self.battle_hidden.isChecked(),
            "sheet_id": self.battle_sheet.currentData(),
        }
        # Only what the GM changed: saving "hidden" used to also write the HP
        # shown when the fields were filled, undoing damage taken since.
        changes = {key: value for key, value in edited.items() if key not in base or base[key] != value}
        if "preset_initiative" in changes:
            changes["preset_initiative"] = changes["preset_initiative"] or None
        if changes.get("sheet_id") and changes["sheet_id"] != pin.get("sheet_id"):
            # Newly linked: the ficha's VIDA wins, don't push the old HP into it.
            changes.pop("hp", None)
        speed = self.battle_move_speed.value()
        old_speed = int(base.get("move_speed", pin.get("move_speed") if pin.get("move_speed") is not None else 5))
        self._pin_editor_dirty = None

        def save():
            if changes:
                self.battle.update_pin(pin_id, actor, **changes)
            if speed != old_speed:
                self.battle.set_move_speed(pin_id, speed, actor)

        self._battle_call(save, "SAVING PIN")

    def _pin_editor_touched(self, *_args):
        if not self._filling_pin_editor:
            self._pin_editor_dirty = self._pin_editor_base.get("id")

    def _delete_battle_pin(self):
        pin = self._battle_pin(self.battle_board.selected_pin)
        if not pin:
            return
        if QMessageBox.question(
            self, "Delete pin", f"Remove {pin['name']} from the map?",
        ) != QMessageBox.StandardButton.Yes:
            return
        actor = int(self.user["id"])
        self._battle_call(lambda: self.battle.delete_pin(pin["id"], actor), "DELETING PIN")

    def _battle_pin_moved(self, pin_id, x, y):
        actor = int(self.user["id"])
        # 10.24.1: moves on their way (see _own_moves_out)
        self._moves_out = getattr(self, "_moves_out", 0) + 1
        self._moves_sent_at = time.monotonic()

        def landed():
            self._moves_out = max(0, getattr(self, "_moves_out", 1) - 1)

        def moved(result):
            landed()
            if (result or {}).get("pending"):
                self.app_status_bar.showMessage(
                    "⏳ NOT YOUR TURN // move request sent to the GM (ACCEPT / DENY)", 6000)
            self.load_session_state(quiet=True)

        # Each drag counts: a 2nd pin dragged while the 1st move was still
        # being saved used to be dropped (and jumped back).
        # A refused move (too far, another pin there...) changes nothing on
        # the server, so no poll would ever redraw it: the pin stayed where it
        # was dropped. Reload to put it back.
        self._run_step(lambda: self.battle.move_pin(pin_id, x, y, actor), moved, "MOVING PIN",
                       on_error=lambda: (landed(), self.load_session_state(quiet=True)))

    def _own_moves_out(self):
        """10.24.1: the user's own pin moves still on their way. Meanwhile the board isn't redrawn:
        a quick walk of several steps went one request at a time and each one's reload drew the
        pin back on the step the server had reached (it jumped back and forth). The last move's
        reload draws it. (15 s at most: a move that never came back doesn't freeze the board.)"""
        return getattr(self, "_moves_out", 0) > 0 and time.monotonic() - getattr(self, "_moves_sent_at", 0) < 15

    def _battle_tiles_painted(self, cells, tile):
        session_id, actor = self._session_id(), int(self.user["id"])
        if session_id is None:
            return
        if tile == "PLACE_DOOR":
            if not cells:
                return
            (x, y), size = cells[0], self.door_size.value()
            vertical = bool(self.door_vertical.currentData())
            self._run_step(
                lambda: self.battle.place_door(session_id, x, y, size, vertical, actor),
                lambda _result: self.load_session_state(quiet=True),
                "PLACING DOOR", on_error=lambda: self.load_session_state(quiet=True),
            )
            return
        if tile in ("FOG_REVEAL", "FOG_COVER"):
            self._run_step(   # every brush stroke counts (a quick 2nd one was dropped)
                lambda: self.battle.set_fog(session_id, actor, cells=cells, reveal=tile == "FOG_REVEAL"),
                lambda _result: self.load_session_state(quiet=True),
                "UPDATING FOG", on_error=lambda: self.load_session_state(quiet=True),
            )
            return
        def painted(result):
            if (result or {}).get("skipped"):
                self.app_status_bar.showMessage(
                    f"MAP // {len(result['skipped'])} cell(s) with a pin on them stayed free (a wall would trap it)",
                    6000)
            self.load_session_state(quiet=True)

        self._run_step(
            lambda: self.battle.set_tiles(session_id, cells, tile, actor),
            painted, "PAINTING MAP", on_error=lambda: self.load_session_state(quiet=True),
        )

    def _move_together_actions(self, menu, mover, other):
        """10.22: FOLLOW / CARRY (piggyback, princess) / DROP, done by ``mover``
        (towards ``other``, the pin clicked; None: only mover's own)."""
        actor = int(self.user["id"])
        if mover is None:
            return
        name = mover["name"]
        if mover.get("carrying"):
            load = self._battle_pin(mover["carrying"]["pin"])
            menu.addAction(f"⬇ {name}: put {load['name'] if load else 'them'} down", lambda: self._battle_call(
                lambda: self.battle.drop(mover["id"], actor), "DROPPING"))
        if mover.get("carried_by"):
            menu.addAction(f"⬇ {name}: get down", lambda: self._battle_call(
                lambda: self.battle.drop(mover["id"], actor), "GETTING DOWN"))
        if mover.get("following"):
            leader = self._battle_pin(mover["following"])
            menu.addAction(f"✋ {name}: stop following {leader['name'] if leader else ''}".rstrip(),
                           lambda: self._battle_call(lambda: self.battle.set_follow(mover["id"], None, actor),
                                                     "STOP FOLLOWING"))
        if other is None or other["id"] == mover["id"]:
            return
        menu.addAction(f"👣 {name} follows {other['name']}", lambda: self._battle_call(
            lambda: self.battle.set_follow(mover["id"], other["id"], actor), "FOLLOWING"))
        if not mover.get("carrying") and not mover.get("carried_by") and not other.get("carried_by") \
                and not other.get("carrying"):
            carry = menu.addMenu(f"🫂 {name} carries {other['name']}")
            carry.setToolTip("Stand next to them. The carrier walks fewer blocks (less with more VIGOR)")
            carry.addAction("on the back (piggyback: hands free)", lambda: self._battle_call(
                lambda: self.battle.carry(mover["id"], other["id"], "COSTAS", actor), "CARRYING"))
            carry.addAction("in the arms (princess: in front, no weapon / punch)", lambda: self._battle_call(
                lambda: self.battle.carry(mover["id"], other["id"], "COLO", actor), "CARRYING"))

    def _battle_pin_menu(self, pin_id, global_pos):
        if not is_admin_role(self.user["role"]):
            # 10.22: players: follow / carry with their own pin.
            own = self._own_battle_pin()
            pin = self._battle_pin(pin_id)
            if own is None or pin is None:
                return
            menu = QMenu(self)
            self._move_together_actions(menu, own, pin)
            if not menu.isEmpty():
                _exec_menu(menu, global_pos)
            return
        menu = QMenu(self)
        pin = self._battle_pin(pin_id)
        actor = int(self.user["id"])
        cell = getattr(self.battle_board, "context_cell", None)
        door = self.battle_board.tiles.get(f"{cell[0]},{cell[1]}") if cell else None
        session_id = self._session_id()
        if door in ("DOOR", "DOOR_OPEN") and session_id is not None:
            menu.addAction("🚪 Open door" if door == "DOOR" else "🚪 Close door", lambda: self._battle_call(
                lambda: self.battle.toggle_door(session_id, cell[0], cell[1], actor), "DOOR"))
            menu.addSeparator()
        if pin:
            menu.addAction(f"{pin['name']} // {pin['state']}").setEnabled(False)
            menu.addSeparator()
            menu.addAction("📌 Details / edit…", lambda: self._open_pin_window(pin["id"]))
            for label, delta in (("Damage 1", -1), ("Damage 5", -5), ("Heal 1", 1), ("Heal 5", 5)):
                menu.addAction(label, lambda d=delta: self._battle_quick_hp(d))
            menu.addAction("Defeat (0 HP)", lambda: self._battle_call(
                lambda: self.battle.update_pin(pin["id"], actor, hp=0), "UPDATING HP"))
            menu.addAction("Full heal", lambda: self._battle_call(
                lambda: self.battle.update_pin(pin["id"], actor, hp=pin["max_hp"]), "UPDATING HP"))
            conditions = menu.addMenu("Add condition")
            custom_types = getattr(self, "_battle_condition_types", [])
            for name in [name for name in self._condition_presets()
                         if name not in {item["name"] for item in custom_types}]:
                conditions.addAction(name, lambda n=name: self._battle_call(
                    lambda: self.battle.add_condition(pin["id"], n, 2, actor), "ADDING CONDITION"))
            custom_types = getattr(self, "_battle_condition_types", [])
            if custom_types:
                conditions.addSeparator()
                for item in custom_types:
                    action = conditions.addAction(f"{item['name']}  //  {item['summary']}", lambda t=item: self._battle_call(
                        lambda: self.battle.add_condition(pin["id"], t["name"], t["config"].get("turnos"), actor),
                        "ADDING CONDITION"))
                    action.setToolTip(item["config"].get("descricao") or item["summary"])
            menu.addAction(
                "Reveal to players" if pin.get("hidden") else "Hide from players",
                lambda: self._battle_call(
                    lambda: self.battle.update_pin(pin["id"], actor, hidden=not pin.get("hidden")),
                    "UPDATING PIN"),
            )
            # 10.22: follow / carry: the selected pin (or this one) with the one right-clicked.
            together = menu.addMenu("👣 Follow / carry")
            before = getattr(self.battle_board, "previous_selection", None)
            selected = self._battle_pin(before) if before not in (None, pin["id"]) else None
            self._move_together_actions(together, pin, None)
            if selected is not None:
                together.addSeparator()
                self._move_together_actions(together, selected, pin)
            others = [other for other in (self._battle_state or {}).get("pins", []) if other["id"] != pin["id"]]
            if others:
                follow = together.addMenu(f"{pin['name']} follows…")
                for other in others:
                    follow.addAction(other["name"], lambda o=other: self._battle_call(
                        lambda: self.battle.set_follow(pin["id"], o["id"], actor), "FOLLOWING"))
            if together.isEmpty():
                together.addAction("(select another pin first, then right-click this one)").setEnabled(False)
            menu.addSeparator()
            menu.addAction("Delete pin...", self._delete_battle_pin)
        else:
            menu.addAction("Add pin...", self.add_battle_pin)
        _exec_menu(menu, global_pos)

    # ------------------------------------------------- damage requests (GM)
    def _show_damage_requests(self, state):
        """GM: one row per player damage roll waiting for ACCEPT / DENY."""
        requests = list(state.get("requests") or []) if state.get("admin") else []
        # A reaction arriving changes the row too (same request id).
        shown = tuple((request["id"], ((request.get("payload") or {}).get("reacao") or {}).get("estado"))
                      for request in requests)
        if shown == getattr(self, "_shown_request_ids", None):
            return  # same list: keep any amount the GM is typing
        self._shown_request_ids = shown
        ids = {request["id"] for request in requests}
        self._request_amounts = {rid: value for rid, value in getattr(self, "_request_amounts", {}).items()
                                 if rid in ids}
        self._clear_layout(self.battle_requests_layout)
        self.battle_requests_box.setVisible(bool(requests))
        if not requests:
            return
        self.battle_requests_title.setText(f"REQUESTS & REACTIONS ({len(requests)})")
        new = {request["id"] for request in requests} - self._seen_request_ids
        self._seen_request_ids |= {request["id"] for request in requests}
        if new:
            QApplication.alert(self, 0)
            # 10.20.2: an ally (a pin the GM answers for) attacked: the GM picks its reaction here.
            yours = [request["target_name"] for request in requests if request["id"] in new
                     and ((request.get("payload") or {}).get("reacao") or {}).get("estado") == "AGUARDANDO"
                     and ((request.get("payload") or {}).get("reacao") or {}).get("quem") == "MESTRE"]
            self.app_status_bar.showMessage(
                f"⚔ {', '.join(dict.fromkeys(yours))} attacked // pick the reaction in the battle panel, then ACCEPT"
                if yours else f"⚔ {len(new)} new player request(s) // ACCEPT or DENY in the battle panel", 8000)
        pin_names = {int(pin["id"]): pin["name"] for pin in state.get("pins") or []}
        for request in requests:
            row = QWidget()
            line = QGridLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setHorizontalSpacing(4)
            details = ", ".join(str(item) for item in request.get("details") or [])
            kind = request.get("kind") or "DAMAGE"
            payload = request.get("payload") or {}
            if kind == "MOVE":
                body = (f"<b>{html.escape(request['pin_name'])}</b> — <span style='color:#ffd54a'>OUT OF TURN"
                        f"</span><br>wants to move to {int(payload.get('x', 0))},{int(payload.get('y', 0))}")
            elif kind == "PERK":
                note = str(payload.get("note") or "")
                body = (f"<b>{html.escape(request['pin_name'])}</b> — <span style='color:#c79bff'>✨ PERK</span>"
                        f"<br>wants to use <b>{html.escape(request['label'])}</b>: "
                        f"{html.escape(str(payload.get('effect') or ''))}"
                        + (f"<br><i>“{html.escape(note)}”</i>" if note else ""))
            else:
                names = [pin_names.get(int(pid), "?") for pid in payload.get("targets") or []]
                who = ", ".join(names) if kind == "ACTION" else request["target_name"]
                hit = (payload.get("reacao") or {}).get("acerto") or payload.get("acerto") or {}
                # The DANO is rolled after the reaction (ACTION: when you accept).
                waits = bool(payload.get("rolagem")) and not payload.get("dano_rolado")
                damage = (f"<br>💥 {html.escape(request['label'])} ({html.escape(request['expr'])}): "
                          + ("<i>rolled when you accept</i>" if waits and kind == "ACTION"
                             else "<i>rolled after the reaction</i>" if waits
                             else f"{html.escape(details)} → <b>{request['total']}</b>"))
                body = (f"<b>{html.escape(request['pin_name'])}</b> → <b>{html.escape(who or '—')}</b>"
                        + ("  <span style='color:#ffd54a'>OUT OF TURN</span>" if kind == "ACTION" else "")
                        + ("  <span style='color:#f0a030'>YOUR ATTACK</span>" if kind == "ATTACK" else "")
                        + (f"<br>🎯 ACERTO <b>{int(hit.get('total') or 0)}</b> ({html.escape(str(hit.get('expr') or ''))})"
                           if hit else "")
                        + damage)
                if kind == "ACTION" and payload.get("cells"):
                    body += f"<br>also leaves an effect on {len(payload['cells'])} tile(s)"
                body += self._reaction_text(payload.get("reacao"), request["target_name"])
            text = QLabel(body)
            text.setTextFormat(Qt.TextFormat.RichText)
            text.setWordWrap(True)
            line.addWidget(text, 0, 0, 1, 3)
            amount = QSpinBox()
            # Negative = healing (a "-1d6" die rolls below 0): the box used to
            # clamp it to 0, so ACCEPT healed nothing.
            amount.setRange(-9999, 9999)
            # An amount the GM typed survives a new request arriving (the
            # list is rebuilt then).
            reaction = payload.get("reacao") or {}
            rolled = int(reaction["dano"]) if reaction.get("estado") == "FEITA" else request["total"]
            amount.setValue(int(self._request_amounts.get(request["id"], rolled)))
            amount.setSuffix(" dmg")
            amount.setToolTip("Change it before accepting to apply another amount (negative heals)")
            amount.valueChanged.connect(
                lambda value, rid=request["id"]: self._request_amounts.__setitem__(rid, value))
            # Not rolled yet: nothing to change (it's rolled after the reaction).
            amount.setVisible(kind not in ("MOVE", "PERK")
                              and not (payload.get("rolagem") and not payload.get("dano_rolado")))
            picker = self._gm_reaction_picker(request, state) if (
                reaction.get("estado") == "AGUARDANDO" and reaction.get("quem") == "MESTRE") else None
            if picker is not None:
                line.addWidget(picker["widget"], 1, 0, 1, 3)          # (picked before ACCEPT: above it)
            line.addWidget(amount, 2, 0)
            accept = QPushButton("ACCEPT" if not (reaction.get("estado") == "AGUARDANDO"
                                                  and reaction.get("quem") == "JOGADOR") else "ACCEPT (no reaction)")
            # Only an amount the GM typed overrides the roll / the reaction.
            accept.clicked.connect(lambda _c=False, rid=request["id"], pick=picker: self._resolve_damage_request(
                rid, True, self._request_amounts.get(rid), **(pick["values"]() if pick else {})))
            line.addWidget(accept, 2, 1)
            deny = QPushButton("CANCEL" if kind == "ATTACK" else "DENY")
            deny.clicked.connect(lambda _c=False, rid=request["id"]: self._resolve_damage_request(rid, False))
            line.addWidget(deny, 2, 2)
            self.battle_requests_layout.addWidget(row)
        if len(requests) > 1:
            # An area attack makes one request per pin hit: answer them at once.
            ids = [request["id"] for request in requests]
            everything = QHBoxLayout()
            accept_all = QPushButton(f"ACCEPT ALL ({len(ids)})")
            accept_all.clicked.connect(lambda _c=False: self._resolve_damage_requests(ids, True))
            deny_all = QPushButton("DENY ALL")
            deny_all.clicked.connect(lambda _c=False: self._resolve_damage_requests(ids, False))
            everything.addWidget(accept_all)
            everything.addWidget(deny_all)
            holder = QWidget()
            holder.setLayout(everything)
            self.battle_requests_layout.addWidget(holder)

    def _resolve_damage_requests(self, request_ids, accept):
        """ACCEPT ALL / DENY ALL with each row's amount (the roll, or what the
        GM typed in it: edits used to be ignored here); ones already answered
        elsewhere are skipped."""
        actor = int(self.user["id"])
        amounts = {rid: getattr(self, "_request_amounts", {}).get(rid) for rid in request_ids}

        def resolve():
            for request_id in request_ids:
                try:
                    self.battle.resolve_damage_request(request_id, accept, actor, amount=amounts[request_id])
                except ValueError:
                    continue

        self._battle_call(resolve, "APPLYING DAMAGE" if accept else "DENYING DAMAGE")

    @staticmethod
    def _reaction_text(reaction, target_name):
        """The reaction part of a hit request row (GM and attacker)."""
        reaction = reaction or {}
        if not reaction.get("acerto"):
            return ""
        text = ""                                   # (the ACERTO line itself comes before the DANO)
        state = reaction.get("estado")
        if state == "AGUARDANDO" and reaction.get("quem") == "JOGADOR":
            text += (f"<br><span style='color:#ffd54a'>⏳ waiting for {html.escape(target_name)}'s reaction"
                     "</span>")
        elif state == "AGUARDANDO":
            text += (f"<br><span style='color:#ffd54a'>⚔ you react for {html.escape(target_name)}: pick it below,"
                     " then ACCEPT</span>")
        elif state == "FEITA":
            text += f"<br><span style='color:#7fd8a8'>{html.escape(str(reaction.get('texto') or ''))}</span>"
        elif state == "SEM" and reaction.get("motivo"):
            text += f"<br><span style='color:#91a99b'>no reaction: {html.escape(str(reaction['motivo']))}</span>"
        return text

    def _gm_reaction_picker(self, request, state):
        """GM: the reaction of an NPC that was hit (+ its strike back)."""
        target = next((pin for pin in state.get("pins") or [] if pin["id"] == request["target_pin_id"]), {})
        holder = QWidget()
        stack = QVBoxLayout(holder)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(2)
        line = QWidget()
        row = QHBoxLayout(line)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        stack.addWidget(line)
        # 10.20.2: an ally with a ficha: its reaction perks (Pele de Aço = a reaction of its own).
        perks = list(request.get("reaction_perks") or [])
        steel = next((perk for perk in perks if perk["key"] == "bsh_resistencia"), None)
        ticks = []
        if any(perk["key"] != "bsh_resistencia" for perk in perks):
            ticks_line = QWidget()
            ticks_row = QHBoxLayout(ticks_line)
            ticks_row.setContentsMargins(0, 0, 0, 0)
            for perk in perks:
                if perk["key"] == "bsh_resistencia":
                    continue
                check = QCheckBox(("⚡ " if perk["key"] == "neu_instintiva" else "🧮 ") + perk["name"])
                check.setToolTip("ESQUIVA / BLOQUEIO works without rolling (1x per battle)"
                                 if perk["key"] == "neu_instintiva" else "+3 on this reaction (1x per battle)")
                check.perk_key = perk["key"]
                ticks_row.addWidget(check)
                ticks.append(check)
            ticks_row.addStretch(1)
            stack.addWidget(ticks_line)
        label = QLabel("REACTION")
        label.setObjectName("muted")
        row.addWidget(label)
        choice = QComboBox()
        for key, text in (("NENHUMA", "none"), ("ESQUIVA", "💨 ESQUIVA"), ("BLOQUEIO", "🛡 BLOQUEIO"),
                          ("CONTRA", "🔁 CONTRA-ATAQUE")):
            choice.addItem(text, key)
        if steel:
            choice.addItem(f"🛡 {steel['name'].upper()} (½ damage, no roll)", "PELE")
        row.addWidget(choice, 1)
        dice = QComboBox()
        for name in target.get("custom_dice") or []:
            dice.addItem(name, name)
        dice.setToolTip("The attack it strikes back with")
        amount = QSpinBox()
        amount.setRange(0, 9999)
        amount.setSuffix(" back")
        amount.setToolTip("Damage of its strike back (it has no ficha)")
        row.addWidget(dice)
        row.addWidget(amount)
        has_dice = bool(target.get("custom_dice"))

        def changed(_index=0):
            counter = choice.currentData() == "CONTRA"
            dice.setVisible(counter and has_dice)
            amount.setVisible(counter and not target.get("sheet_id"))
            for check in ticks:
                check.setEnabled(choice.currentData() in ("ESQUIVA", "BLOQUEIO")
                                 or (choice.currentData() == "CONTRA" and check.perk_key != "neu_instintiva"))

        choice.currentIndexChanged.connect(changed)
        changed()

        def values():
            picked = choice.currentData()
            if picked == "NENHUMA":
                return {}
            if picked == "PELE":
                return {"reaction": "BLOQUEIO", "perks": ["bsh_resistencia"]}
            out = {"reaction": picked}
            used = [check.perk_key for check in ticks if check.isChecked() and check.isEnabled()]
            if used:
                out["perks"] = used
            if picked == "CONTRA":
                if has_dice:
                    out["counter_key"] = dice.currentData()
                elif not target.get("sheet_id"):
                    out["counter_amount"] = amount.value()
            return out

        return {"widget": holder, "values": values}

    def _resolve_damage_request(self, request_id, accept, amount=None, **reaction):
        actor = int(self.user["id"])
        self._battle_call(
            lambda: self.battle.resolve_damage_request(request_id, accept, actor, amount=amount, **reaction),
            # Per request: a double click on the same one is still ignored,
            # but ACCEPT on another request right after is no longer dropped.
            f"{'APPLYING' if accept else 'DENYING'} REQUEST #{request_id}",
        )

    # ------------------------------------------------------- reactions
    def _show_reactions(self, state):
        """Player: attacks on your pin that wait for your reaction."""
        reactions = list(state.get("reactions") or [])
        shown = tuple(item["id"] for item in reactions)
        if shown == getattr(self, "_shown_reaction_ids", None):
            return                                        # keep the counter die the player picked
        self._shown_reaction_ids = shown
        self._clear_layout(self.battle_react_layout)
        self.battle_react_box.setVisible(bool(reactions))
        if not reactions:
            return
        new = set(shown) - getattr(self, "_seen_reaction_ids", set())
        self._seen_reaction_ids = getattr(self, "_seen_reaction_ids", set()) | set(shown)
        if new:
            QApplication.alert(self, 0)
            self.app_status_bar.showMessage("⚔ YOU ARE ATTACKED // pick your reaction in the battle panel", 10000)
        self.battle_react_title.setText(f"⚔ REACT! ({len(reactions)})")
        for item in reactions:
            box = QWidget()
            grid = QGridLayout(box)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(4)
            text = QLabel(f"<b>{html.escape(item['attacker'])}</b> attacks <b>{html.escape(item['target'])}</b>"
                          f" with <b>{html.escape(item['label'])}</b><br>"
                          "<span style='color:#9fb3a6'>Listen to the GM's description, then pick.</span>"
                          + ("<br><span style='color:#ffd54a'>2nd reaction this round: costs 2 FV</span>"
                             if item.get("second") else ""))
            text.setTextFormat(Qt.TextFormat.RichText)
            text.setWordWrap(True)
            grid.addWidget(text, 0, 0, 1, 2)
            options = item.get("options") or {}
            dodge = options.get("ESQUIVA", {}).get("value", 8)
            block = options.get("BLOQUEIO", {}).get("value", 8)
            counter = options.get("CONTRA", {}).get("value", 8)
            # Just the numbers: the value, and (in brackets) the value when its
            # test (VIGOR for ESQUIVA, TÉCNICA for BLOQUEIO) comes out 15+.
            boost = rx.TEST_BONUS
            buttons = (
                ("ESQUIVA", f"💨 ESQUIVA {dodge} ({dodge + boost})",
                 f"{dodge}, or {dodge + boost} if your VIGOR test comes out 15+. Works: no damage.", 1, 0),
                ("BLOQUEIO", f"🛡 BLOQUEIO {block} ({block + boost})",
                 f"{block}, or {block + boost} if your TÉCNICA test comes out 15+. Works: damage ÷ 2 − VIGOR. "
                 "Fails: damage − (1 + VIGOR ÷ 2)", 2, 0),
                ("CONTRA", f"🔁 CONTRA {counter}", "You take the hit; if it works you strike back", 3, 0),
                ("NENHUMA", "😶 NO REACTION", "Keep your reaction for later this round", 4, 0),
            )
            dice = QComboBox()
            for name in item.get("counter_dice") or []:
                dice.addItem(f"strike back with {name}", name)
            # Research used inside the reaction (1x por batalha each).
            boosts = []
            steel = [perk for perk in item.get("perks") or [] if perk["key"] == "bsh_resistencia"]
            if steel:
                # Pele de Aço (10.16): a reaction of its own, no roll, the damage halved.
                button = QPushButton(f"🛡 {steel[0]['name'].upper()}  ·  ½ DAMAGE, NO ROLL")
                button.setToolTip("Your reaction this round: nothing is rolled, the hit's damage is halved "
                                  "(1x per battle)")
                button.clicked.connect(lambda _c=False, rid=item["id"]: self._react(
                    rid, "BLOQUEIO", None, ["bsh_resistencia"]))
                grid.addWidget(button, 8, 0, 1, 2)
                if item.get("spent"):
                    button.setEnabled(False)
                    button.setToolTip(item["spent"])
            for index, perk in enumerate(perk for perk in item.get("perks") or [] if perk["key"] != "bsh_resistencia"):
                tip = ("Your ESQUIVA or BLOQUEIO works without rolling (1x per battle)"
                       if perk["key"] == "neu_instintiva" else "+3 on this reaction (1x per battle)")
                check = QCheckBox(("⚡ " if perk["key"] == "neu_instintiva" else "🧮 ") + perk["name"])
                check.setToolTip(tip)
                check.perk_key = perk["key"]
                grid.addWidget(check, 6 + index // 2, index % 2)
                boosts.append(check)
            for key, label, tip, row, column in buttons:
                button = QPushButton(label)
                button.setToolTip(tip)
                button.clicked.connect(lambda _c=False, rid=item["id"], choice=key, pick=dice, ticks=boosts: self._react(
                    rid, choice, pick.currentData() if choice == "CONTRA" else None,
                    [check.perk_key for check in ticks if check.isChecked()]))
                if key == "CONTRA" and not item.get("counter_dice"):
                    button.setEnabled(False)
                    button.setToolTip("You need an attack (custom die) to strike back with")
                if item.get("spent") and key != "NENHUMA":
                    button.setEnabled(False)
                    button.setToolTip(item["spent"])
                grid.addWidget(button, row, column, 1, 2)          # one per row: nothing cut off
            if item.get("counter_dice"):
                grid.addWidget(dice, 5, 0, 1, 2)
            help_text = QLabel(item["spent"] if item.get("spent") else
                               "ESQUIVA: no damage · BLOQUEIO: less damage, even if it fails · CONTRA: take the "
                               "hit, then strike back · (n) = with 15+ on the test")
            help_text.setObjectName("muted")
            help_text.setWordWrap(True)
            help_text.setStyleSheet("font-size: 8pt;")
            grid.addWidget(help_text, 8, 0, 1, 2)
            self.battle_react_layout.addWidget(box)

    def _react(self, request_id, choice, counter_key=None, perks=()):
        actor = int(self.user["id"])

        def done(result):
            self.app_status_bar.showMessage(f"⚔ {result.get('texto', '')}"
                                            + ("" if result.get("applied") else " // the GM applies it"), 10000)
            self._shown_reaction_ids = None
            self.load_session_state(quiet=True)
            self._post_battle_events()

        perks = list(perks or [])
        self._run(lambda: self.battle.react(request_id, choice, actor, counter_key=counter_key, perks=perks), done,
                  f"REACTING #{request_id}")

    # ------------------------------------------------ GM: COMMAND (10.13.1)
    def _show_command(self, pin):
        """The GM's COMMAND box for the selected pin: its card, its dice (a
        ficha) or the attacks saved on it."""
        state = self._battle_state or {}
        if not state.get("session") or self.dnd_panel is not None:
            self.battle_cmd_box.hide()
            return
        self.battle_cmd_box.show()
        pins = state.get("pins") or []
        order = {"ENEMY": 0, "ALLY": 1, "PLAYER": 2}
        listed = sorted(pins, key=lambda other: (order.get(other["kind"], 3), other["name"].lower()))
        signature = [(other["id"], other["name"], other["kind"], other.get("hp"), other.get("max_hp"))
                     for other in listed]
        if signature != self._cmd_pick_signature:
            self._cmd_pick_signature = signature
            self.battle_cmd_pick.blockSignals(True)
            self.battle_cmd_pick.clear()
            self.battle_cmd_pick.addItem("— pick a pin —", None)
            for other in listed:
                hp = f" · {other['hp']}/{other['max_hp']} HP" if other.get("hp") is not None else ""
                self.battle_cmd_pick.addItem(f"{other['name']} · {other['kind'].lower()}{hp}", other["id"])
            self.battle_cmd_pick.blockSignals(False)
        self.battle_cmd_pick.setCurrentIndex(max(0, self.battle_cmd_pick.findData((pin or {}).get("id"))))
        session = state.get("session") or {}
        live = session.get("status") == "BATTLE"
        if self._npc_aim and (pin is None or self._npc_aim["pin"] != pin["id"]):
            self._npc_cancel_aim()
        if pin is None:
            self.battle_cmd_card.setText("")
            for widget in (self.battle_cmd_hp, self.battle_cmd_rolls, self.battle_cmd_attacks):
                widget.hide()
            self._update_cmd_rolls(None)
            return
        color = KIND_COLORS.get(pin["kind"], "#cccccc")
        lines = [f"<span style='font-size:12pt; font-weight:700; color:{color}'>{html.escape(pin['name'])}</span>"
                 f" <span style='color:#91a99b'>{pin['kind'].lower()}</span>"]
        bits = []
        if pin.get("hp") is not None:
            bits.append(f"HP <b>{pin['hp']}</b>/{pin['max_hp']}")
        if pin.get("fv") is not None:
            bits.append(f"FV {pin['fv']}/{pin['max_fv']}")
        if pin.get("move_left") is not None:
            bits.append(f"{pin['move_left']} blocks left")
        if pin.get("state") == "DEFEATED":
            bits.append("<span style='color:#9fb3a6'>DEFEATED</span>")
        if bits:
            lines.append(" · ".join(bits))
        if live and session.get("turn_pin_id") == pin["id"]:
            lines.append("<span style='color:#ffd54a; font-weight:700'>▶ ITS TURN</span>")
        if pin.get("conditions"):
            lines.append("<span style='color:#ffb36b'>" + html.escape(", ".join(
                entry["name"] for entry in pin["conditions"])) + "</span>")
        if pin["kind"] == "PLAYER" and pin.get("user_name"):
            lines.append(f"<span style='color:#91a99b'>{html.escape(pin['user_name'])}'s pin: they act on their "
                         "turn; you can still roll for it.</span>")
        self.battle_cmd_card.setText("<br>".join(lines))
        self.battle_cmd_hp.show()
        has_ficha = bool(pin.get("sheet_id"))
        self.battle_cmd_rolls.setVisible(has_ficha)
        self._update_cmd_rolls(pin if has_ficha else None)
        self.battle_cmd_attacks.setVisible(not has_ficha)
        if not has_ficha:
            self._fill_npc_attacks(pin, live)

    def _command_picked(self, _index):
        pin_id = self.battle_cmd_pick.currentData()
        if pin_id is None:
            return
        self.battle_board.select_pin(pin_id)
        token = self.battle_board.tokens.get(pin_id)
        if token is not None:
            self.battle_board.centerOn(token)
        self._show_battle_pin(pin_id)

    def _fill_npc_attacks(self, pin, live):
        signature = (pin["id"], repr(pin.get("npc_attacks")), live, repr(self._npc_aim))
        if getattr(self, "_npc_list_signature", None) == signature:
            return
        self._npc_list_signature = signature
        self._clear_layout(self.battle_cmd_attack_layout)
        attacks = pin.get("npc_attacks") or []
        if not attacks:
            empty = QLabel("No attacks yet: + NEW ATTACK (e.g. Garra, ACERTO 1d20+3, DANO 2d6).")
            empty.setObjectName("muted")
            empty.setWordWrap(True)
            self.battle_cmd_attack_layout.addWidget(empty)
        for index, attack in enumerate(attacks):
            shape = attack.get("ataque")
            text = f"{attack['nome']}{'  ⌖' if shape else ''}   🎯 {attack['acerto']} → 💥 {attack['dano']}"
            button = QPushButton(text)
            button.setCheckable(True)
            button.setChecked(bool(self._npc_aim and self._npc_aim["pin"] == pin["id"]
                                   and self._npc_aim["index"] == index))
            button.setEnabled(live)
            tip = {"poder": "PODER", "arma": "ARMA"}.get(attack.get("categoria"), "FÍSICO")
            tip += " · " + (attack_text(shape) if shape else "single target: click someone")
            button.setToolTip(tip + "\nRight-click: edit / delete" + ("" if live else "\n(attacks are for a live battle)"))
            button.setStyleSheet("QPushButton { text-align: left; padding: 5px 8px; }")
            button.clicked.connect(lambda _c=False, pid=pin["id"], i=index: self._npc_aim_toggle(pid, i))
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda _pos, i=index, b=button: self._npc_attack_menu(i, b))
            self.battle_cmd_attack_layout.addWidget(button)
        self._npc_aim_preview()

    def _npc_pin(self):
        return self._battle_pin(self.battle_board.selected_pin)

    def _npc_aim_toggle(self, pin_id, index):
        if self._npc_aim and self._npc_aim["pin"] == pin_id and self._npc_aim["index"] == index:
            self._npc_cancel_aim()
            return
        pin = self._battle_pin(pin_id) or {}
        attacks = pin.get("npc_attacks") or []
        if index >= len(attacks):
            return
        attack = attacks[index]
        self._npc_aim = {"pin": pin_id, "index": index, "attack": attack}
        self.battle_board.set_attack(pin_id, attack.get("ataque") or PICK_SOMEONE)
        self.battle_board.setFocus()
        self._npc_list_signature = None
        self._show_command(pin)

    def _npc_cancel_aim(self):
        aim, self._npc_aim = self._npc_aim, None
        if aim and self.battle_board.attack and self.battle_board.attack[0] == aim["pin"]:
            self.battle_board.set_attack(None, None)
        self._npc_list_signature = None
        self.battle_cmd_aim_info.setText("")

    def _npc_cancelled(self):
        if self._npc_aim:
            self._npc_aim = None
            self._npc_list_signature = None
            self._show_command(self._npc_pin())

    def _npc_aim_preview(self):
        """What the attack being aimed would hit (under the mouse)."""
        self.battle_cmd_aim_info.setVisible(bool(self._npc_aim))
        if not self._npc_aim:
            self.battle_cmd_aim_info.setText("")
            return
        attack = self._npc_aim["attack"]
        shot = self.battle_board.preview()
        if shot is None:
            text = "Point at the map and click the target · Esc / right-click cancels."
        elif not shot["ok"]:
            text = f"✖ {shot['error']}"
        else:
            names = [other["name"] for other in shot["hits"]]
            text = ("HITS: " + ", ".join(names) + " — click to attack.") if names else "Nobody there."
        self.battle_cmd_aim_info.setText(f"🎯 {attack['nome']}: {text}")

    def _npc_fire(self, x, y):
        """A target was clicked while aiming a saved attack: roll it."""
        aim = self._npc_aim
        board = self.battle_board
        if not aim or not board.attack or board.attack[0] != aim["pin"]:
            return
        attack = aim["attack"]
        shape = attack.get("ataque")
        target_id = None
        if shape:
            shot = board.preview()
            names = [other["name"] for other in (shot or {}).get("hits") or []] if shot and shot["ok"] else []
        else:
            picked = [other for other in board.engine_board().pins_at((x, y))
                      if other["id"] != aim["pin"] and other.get("state") != "DEFEATED"]
            if not picked:
                return
            target_id, names = picked[0]["id"], [picked[0]["name"]]
        if not self._confirm_attack(attack["nome"], names):
            return                                       # still aiming
        self._npc_cancel_aim()
        actor = int(self.user["id"])
        pin_id = aim["pin"]

        def done(result):
            what = f"⚔ {result['label']}"
            if result.get("acerto") is not None:
                what += f": ACERTO {result['acerto']}"
            if result.get("total") is not None:
                what += f", {result['total']} damage"
            if result.get("targets"):
                what += " → " + ", ".join(result["targets"])
            self.app_status_bar.showMessage(what + (" // waiting for the reaction (an ally's: pick it in REQUESTS & REACTIONS), then the damage is rolled"
                                                    if result.get("waiting") else ""), 10000)
            self.load_session_state(quiet=True)
            self._post_battle_events()

        self._run(lambda: self.battle.npc_attack(
            pin_id, target_id, attack["nome"], attack["acerto"], attack["dano"], actor,
            aim=(x, y) if shape else None, ataque=shape, categoria=attack.get("categoria", "fisico"),
            condicao=attack.get("condicao")),
            done, "NPC ATTACK")

    def _npc_attack_menu(self, index, button):
        menu = QMenu(self)
        menu.addAction("Edit", lambda: self._edit_npc_attack(index))
        menu.addAction("Duplicate", lambda: self._edit_npc_attack(index, copy=True))
        menu.addAction("Delete", lambda: self._delete_npc_attack(index))
        _exec_menu(menu, button.mapToGlobal(button.rect().bottomLeft()))

    def _save_npc_attacks(self, pin_id, attacks, label="SAVING ATTACKS"):
        actor = int(self.user["id"])
        self._npc_list_signature = None
        self._run(lambda: self.battle.set_npc_attacks(pin_id, attacks, actor),
                  lambda _result: self.load_session_state(quiet=True), label)

    def _delete_npc_attack(self, index):
        pin = self._npc_pin()
        if not pin:
            return
        attacks = list(pin.get("npc_attacks") or [])
        if index < len(attacks):
            del attacks[index]
            self._npc_cancel_aim()
            self._save_npc_attacks(pin["id"], attacks, "DELETING ATTACK")

    def _edit_npc_attack(self, index, copy=False):
        """Dialog: one saved attack of the selected pin (new when ``index``
        is None)."""
        pin = self._npc_pin()
        if not pin:
            return
        attacks = list(pin.get("npc_attacks") or [])
        current = dict(attacks[index]) if index is not None and index < len(attacks) else {}
        if copy:
            current["nome"] = (current.get("nome") or "Ataque")[:26] + " (2)"
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Attack // {pin['name']}")
        form = QFormLayout(dialog)
        name = QLineEdit(current.get("nome", ""))
        name.setMaxLength(30)
        name.setPlaceholderText("Garra, Tiro, Bola de fogo...")
        acerto = QLineEdit(current.get("acerto", ""))
        acerto.setPlaceholderText("1d20+3 (blank = 1d20)")
        acerto.setToolTip("To hit: the target reacts against it")
        dano = QLineEdit(current.get("dano", ""))
        dano.setPlaceholderText("2d6+1 (negative heals)")
        kind = QComboBox()
        for key, text in (("fisico", "FÍSICO"), ("arma", "ARMA"), ("poder", "PODER")):
            kind.addItem(text, key)
        kind.setCurrentIndex(max(0, kind.findData(current.get("categoria", "fisico"))))
        kind.setToolTip("Which RESISTÊNCIA / research applies against it")
        shape_state = {"spec": current.get("ataque")}
        shape_button = QPushButton("")

        def show_shape():
            spec = shape_state["spec"]
            shape_button.setText(("⌖ " + attack_text(spec)) if spec else "single target (click someone) — change…")

        def edit_shape():
            try:
                from .qt_targeting import AttackDialog
            except ImportError:
                from qt_targeting import AttackDialog
            editor = AttackDialog(dialog, shape_state["spec"], name.text() or "attack")
            if editor.exec() == QDialog.DialogCode.Accepted:
                shape_state["spec"] = editor.spec()
                show_shape()

        shape_button.clicked.connect(edit_shape)
        show_shape()
        on_hit = QLineEdit(on_hit_text(current.get("condicao")))
        on_hit.setPlaceholderText("ENVENENADO 2 (blank = none)")
        on_hit.setToolTip("ON HIT: the condition it leaves on whoever it hits, and for how many rounds. "
                          "Its origin is this pin.")
        form.addRow("NAME", name)
        form.addRow("ACERTO", acerto)
        form.addRow("DANO", dano)
        form.addRow("TYPE", kind)
        form.addRow("SHAPE", shape_button)
        form.addRow("ON HIT", on_hit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        entry = {"nome": name.text(), "acerto": acerto.text(), "dano": dano.text(),
                 "categoria": kind.currentData()}
        if shape_state["spec"]:
            entry["ataque"] = shape_state["spec"]
        if on_hit.text().strip():
            entry["condicao"] = on_hit.text()
        if index is None or copy:
            attacks.append(entry)
        else:
            attacks[index] = entry
        self._npc_cancel_aim()
        self._save_npc_attacks(pin["id"], attacks)

    # ------------------------------------------------ condition types (GM)
    def _condition_types_dialog(self):
        """Editor for the GM's own conditions: what they do each turn, how
        long they last and how to shake them off."""
        actor = int(self.user["id"])
        dialog = QDialog(self)
        dialog.setWindowTitle("Conditions")
        dialog.resize(760, 520)
        outer = QHBoxLayout(dialog)
        left = QVBoxLayout()
        listing = QListWidget()
        left.addWidget(listing, 1)
        new_button = QPushButton("NEW")
        left.addWidget(new_button)
        outer.addLayout(left, 1)

        right = QVBoxLayout()
        form = QFormLayout()
        name = QLineEdit()
        name.setMaxLength(24)
        name.setPlaceholderText("SANGRANDO")
        form.addRow("Name", name)
        effect = QComboBox()
        for label, value in (("Nothing (just a marker)", "NENHUM"), ("Damage each turn", "DANO"),
                             ("Healing each turn", "CURA")):
            effect.addItem(label, value)
        form.addRow("Each turn", effect)
        fixed = QSpinBox()
        fixed.setRange(0, 999)
        form.addRow("Fixed amount", fixed)
        dice = QLineEdit()
        dice.setPlaceholderText("1d4  (empty = no dice)")
        form.addRow("Dice", dice)
        mode = QComboBox()
        mode.addItem("quantitativo (sum the dice)", "quantitativo")
        mode.addItem("qualitativo (best die)", "qualitativo")
        form.addRow("Dice mode", mode)
        turns = QSpinBox()
        turns.setRange(0, 99)
        turns.setSpecialValueText("∞  until saved / removed")
        turns.setSuffix(" turns")
        turns.setToolTip("Counts the affected pin's own turns")
        form.addRow("Lasts", turns)
        save_on = QCheckBox("Can be shaken off with a save")
        form.addRow("Save", save_on)
        save_dice = QComboBox()
        save_dice.setEditable(True)
        for key in ATTRIBUTES:
            save_dice.addItem(f"{ATTRIBUTE_LABELS[key]} (ficha)", key)
        save_dice.addItem("1d20", "1d20")
        save_dice.setToolTip("An attribute uses the pin's ficha dice; or type dice like 1d20+2")
        form.addRow("Save roll", save_dice)
        save_target = QSpinBox()
        save_target.setRange(1, 999)
        save_target.setValue(12)
        save_target.setPrefix("≥ ")
        form.addRow("Save needs", save_target)
        save_auto = QCheckBox("Roll it by itself at the end of each of its turns")
        save_auto.setToolTip("Off: the player presses SAVE on their turn (once per round)")
        form.addRow("", save_auto)
        notes = QLineEdit()
        notes.setMaxLength(200)
        form.addRow("Notes", notes)
        right.addLayout(form)
        summary = QLabel("")
        summary.setObjectName("muted")
        summary.setWordWrap(True)
        right.addWidget(summary)
        right.addStretch(1)
        buttons = QHBoxLayout()
        save_button = QPushButton("SAVE")
        delete_button = QPushButton("DELETE")
        close_button = QPushButton("CLOSE")
        buttons.addWidget(save_button)
        buttons.addWidget(delete_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        right.addLayout(buttons)
        outer.addLayout(right, 2)
        editing = {"id": None, "types": []}

        def config():
            save = None
            if save_on.isChecked():
                chosen = save_dice.currentData() if save_dice.currentText() == save_dice.itemText(
                    save_dice.currentIndex()) else None
                save = {"dados": chosen or save_dice.currentText().strip() or "1d20",
                        "cd": save_target.value(), "auto": save_auto.isChecked()}
            return {"efeito": effect.currentData(), "fixo": fixed.value(), "dados": dice.text().strip(),
                    "modo": mode.currentData(), "turnos": turns.value() or None, "save": save,
                    "descricao": notes.text().strip()}

        def preview(*_args):
            amount_on = effect.currentData() != "NENHUM"
            for widget in (fixed, dice, mode):
                widget.setEnabled(amount_on)
            for widget in (save_dice, save_target, save_auto):
                widget.setEnabled(save_on.isChecked())
            try:
                cleaned = clean_condition_config(config())
                summary.setText(condition_summary(cleaned, cleaned["turnos"]))
            except ValueError as exc:
                summary.setText(f"⚠ {exc}")

        def show(item):
            item = item or {"id": None, "name": "", "config": clean_condition_config({})}
            editing["id"] = item["id"]
            cfg = item["config"]
            name.setText(item["name"])
            effect.setCurrentIndex(max(0, effect.findData(cfg["efeito"])))
            fixed.setValue(int(cfg["fixo"]))
            dice.setText(cfg["dados"])
            mode.setCurrentIndex(max(0, mode.findData(cfg["modo"])))
            turns.setValue(int(cfg["turnos"] or 0))
            save = cfg.get("save")
            save_on.setChecked(bool(save))
            if save:
                index = save_dice.findData(save["dados"])
                if index >= 0:
                    save_dice.setCurrentIndex(index)
                else:
                    save_dice.setEditText(save["dados"])
                save_target.setValue(int(save["cd"]))
                save_auto.setChecked(bool(save.get("auto")))
            else:
                save_auto.setChecked(False)
            notes.setText(cfg.get("descricao") or "")
            delete_button.setEnabled(item["id"] is not None)
            preview()

        def load(select_id=None):
            def loaded(types):
                editing["types"] = list(types)
                self._battle_condition_types = list(types)
                self._fill_condition_choices()
                listing.blockSignals(True)
                listing.clear()
                for item in types:
                    entry = QListWidgetItem(f"{item['name']}\n   {item['summary']}")
                    entry.setData(Qt.ItemDataRole.UserRole, item["id"])
                    listing.addItem(entry)
                listing.blockSignals(False)
                chosen = next((item for item in types if item["id"] == select_id), None)
                if chosen:
                    listing.setCurrentRow(types.index(chosen))
                show(chosen)

            self._run(lambda: self.battle.list_condition_types(actor), loaded, "LOADING CONDITIONS")

        def picked(row):
            if 0 <= row < len(editing["types"]):
                show(editing["types"][row])

        def save_clicked():
            data, type_id = config(), editing["id"]
            label = name.text()
            self._run(lambda: self.battle.save_condition_type(label, data, actor, type_id=type_id),
                      lambda new_id: load(new_id), "SAVING CONDITION")

        def delete_clicked():
            if editing["id"] is None:
                return
            if QMessageBox.question(
                dialog, "Delete condition",
                f"Delete {name.text()}? Pins that already have it keep it until it ends.",
            ) != QMessageBox.StandardButton.Yes:
                return
            type_id = editing["id"]
            self._run(lambda: self.battle.delete_condition_type(type_id, actor), lambda _r: load(), "DELETING CONDITION")

        for widget in (effect, mode, save_dice):
            widget.currentIndexChanged.connect(preview)
        for widget in (fixed, turns, save_target):
            widget.valueChanged.connect(preview)
        for widget in (dice, notes, name):
            widget.textChanged.connect(preview)
        save_dice.editTextChanged.connect(preview)
        save_on.toggled.connect(preview)
        save_auto.toggled.connect(preview)
        listing.currentRowChanged.connect(picked)
        new_button.clicked.connect(lambda: (listing.clearSelection(), show(None)))
        save_button.clicked.connect(save_clicked)
        delete_button.clicked.connect(delete_clicked)
        close_button.clicked.connect(dialog.accept)
        show(None)
        load()
        _exec_dialog(dialog)


    def create_session(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("New battle session")
        form = QFormLayout(dialog)
        title = QLineEdit()
        title.setPlaceholderText("Warehouse raid")
        cols, rows = QSpinBox(), QSpinBox()
        cols.setRange(4, 40)
        cols.setValue(16)
        rows.setRange(4, 30)
        rows.setValue(10)
        form.addRow("Name", title)
        form.addRow("Map width (cells)", cols)
        form.addRow("Map height (cells)", rows)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        values = (title.text(), cols.value(), rows.value(), int(self.user["id"]))

        def created(session_id):
            self._pending_session = session_id
            user_id = int(self.user["id"])
            self._run(lambda: (self.battle.list_sessions(), self.sheets.list_sheets(user_id)),
                      self._select_new_session, "LOADING SESSIONS")

        self._run(lambda: self.battle.create_session(*values), created, "CREATING SESSION")

    def _select_new_session(self, rows):
        self._show_session_list(rows)
        index = self.session_selector.findData(getattr(self, "_pending_session", None))
        if index >= 0:
            self.session_selector.setCurrentIndex(index)

    def resize_session(self):
        state = self._battle_state
        if not state:
            return
        session = state["session"]
        dialog = QDialog(self)
        dialog.setWindowTitle("Map size / name")
        form = QFormLayout(dialog)
        title = QLineEdit(session["title"])
        cols, rows = QSpinBox(), QSpinBox()
        cols.setRange(4, 40)
        cols.setValue(int(session["grid_cols"]))
        rows.setRange(4, 30)
        rows.setValue(int(session["grid_rows"]))
        form.addRow("Name", title)
        form.addRow("Map width (cells)", cols)
        form.addRow("Map height (cells)", rows)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        values = (int(session["id"]), cols.value(), rows.value(), int(self.user["id"]), title.text())
        self._run(lambda: self.battle.resize_session(*values),
                  lambda _result: self.refresh_sessions(), "RESIZING MAP")

    def delete_session(self):
        session_id = self._session_id()
        if session_id is None:
            return
        if QMessageBox.question(
            self, "Delete session", "Delete this battle session and all its pins?",
        ) != QMessageBox.StandardButton.Yes:
            return
        actor = int(self.user["id"])
        self._run(lambda: self.battle.delete_session(session_id, actor),
                  lambda _result: self.refresh_sessions(), "DELETING SESSION")

    def add_battle_pin(self):
        session_id = self._session_id()
        if session_id is None:
            QMessageBox.information(self, "Session", "Create or select a session first.")
            return
        if self.dnd_panel is not None:
            self.dnd_panel.add_pin(session_id)
            return
        user_id = int(self.user["id"])
        self._run(lambda: (self.operations.list_users(), self.sheets.list_sheets(user_id)),
                  lambda result: self._add_pin_dialog(session_id, *result), "LOADING PLAYERS")

    def _add_pin_dialog(self, session_id, users, sheets=()):
        dialog = QDialog(self)
        dialog.setWindowTitle("Add pin")
        form = QFormLayout(dialog)
        kind = QComboBox()
        kind.addItems(["ENEMY", "PLAYER", "ALLY"])
        name = QLineEdit()
        player = QComboBox()
        player.addItem("(not linked)", None)
        users_by_discord = {}
        for user in users:
            user = _plain(user)
            if user.get("active", True):
                player.addItem(str(user.get("display_name") or user.get("username")), int(user["id"]))
                if user.get("discord_id"):
                    users_by_discord[str(user["discord_id"])] = int(user["id"])
        sheet = QComboBox()
        sheet.addItem("(no ficha)", None)
        sheets_by_id = {}
        for row in sheets or []:
            sheets_by_id[int(row["id"])] = row
            owner = f"  //  {row.get('owner_name')}" if row.get("owner_name") else ""
            sheet.addItem(f"{row['name']}{owner}", int(row["id"]))
        sheet.setToolTip("Discord ficha: HP = the ficha's VIDA, shared with !stats")
        max_hp = QSpinBox()
        max_hp.setRange(1, 9999)
        max_hp.setValue(10)
        preset = QSpinBox()
        preset.setRange(0, 99)
        preset.setSpecialValueText("ROLL d20")
        hidden = QCheckBox("Hidden from players (reveal later)")
        count = QSpinBox()
        count.setRange(1, 12)
        count.setToolTip("Add several copies at once, numbered (Thug 1, Thug 2...)")

        def kind_changed(value):
            is_enemy = value == "ENEMY"
            preset.setEnabled(is_enemy)
            hidden.setEnabled(True)
            player.setEnabled(value == "PLAYER")
            count.setEnabled(value != "PLAYER" and sheet.currentData() is None)

        def player_changed(_index):
            if kind.currentText() == "PLAYER" and player.currentData() is not None and not name.text():
                name.setText(player.currentText())

        def sheet_changed(_index):
            chosen = sheets_by_id.get(sheet.currentData())
            max_hp.setEnabled(chosen is None)
            count.setEnabled(chosen is None and kind.currentText() != "PLAYER")
            if chosen is None:
                return
            data = chosen.get("data") or {}
            max_hp.setValue(int(data.get("vida") or 10))
            if not name.text():
                name.setText(chosen["name"])
            owner_user = users_by_discord.get(str(chosen.get("owner_discord_id") or ""))
            if owner_user is not None:
                kind.setCurrentText("PLAYER")
                player.setCurrentIndex(max(0, player.findData(owner_user)))

        kind.currentTextChanged.connect(kind_changed)
        player.currentIndexChanged.connect(player_changed)
        sheet.currentIndexChanged.connect(sheet_changed)
        kind_changed(kind.currentText())
        for label, widget in (
            ("Type", kind), ("Ficha", sheet), ("Name", name), ("Player account", player),
            ("Max HP", max_hp), ("Enemy turn value", preset), ("How many", count), ("", hidden),
        ):
            form.addRow(label, widget)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        actor = int(self.user["id"])
        base = name.text().strip() or kind.currentText().title()
        sheet_id = sheet.currentData()
        copies = count.value() if kind.currentText() != "PLAYER" and sheet_id is None else 1
        values = dict(
            kind=kind.currentText(), max_hp=max_hp.value(),
            user_id=player.currentData() if kind.currentText() == "PLAYER" else None,
            preset_initiative=(preset.value() or None) if kind.currentText() == "ENEMY" else None,
            hidden=hidden.isChecked(), sheet_id=sheet_id,
        )

        def add_all():
            return [
                self.battle.add_pin(
                    session_id, values["kind"], base if copies == 1 else f"{base} {number}", actor,
                    max_hp=values["max_hp"], user_id=values["user_id"],
                    preset_initiative=values["preset_initiative"], hidden=values["hidden"],
                    sheet_id=values["sheet_id"],
                )
                for number in range(1, copies + 1)
            ]

        self._battle_call(add_all, "ADDING PIN")

    def start_battle(self):
        session_id = self._session_id()
        if session_id is None:
            return
        actor = int(self.user["id"])
        self._battle_call(lambda: self.battle.start_battle(session_id, actor), "STARTING BATTLE")
        self.turn_order_panel.set_collapsed(False)

    def next_battle_turn(self):
        session_id = self._session_id()
        if session_id is None:
            return
        actor = int(self.user["id"])
        self._battle_call(lambda: self.battle.next_turn(session_id, actor), "NEXT TURN")

    def end_battle(self):
        session_id = self._session_id()
        if session_id is None:
            return
        actor = int(self.user["id"])
        self._battle_call(lambda: self.battle.end_battle(session_id, actor), "ENDING BATTLE")

    def open_mission_battle(self, plot_id):
        """Map right-click: a battle map with the mission's recon enemies and
        the open operation's players (with their principal ficha)."""
        actor = int(self.user["id"])

        def opened(result):
            session_id, created = result
            self.app_status_bar.showMessage(
                "MISSION BATTLE MAP READY // place pins, then START BATTLE" if created
                else "THIS MISSION ALREADY HAS A BATTLE MAP // opened it", 8000)
            self.nav.setCurrentRow(9)
            user_id = int(self.user["id"])

            def listed(rows_and_sheets):
                self._show_session_list(rows_and_sheets)
                index = self.session_selector.findData(int(session_id))
                if index >= 0:
                    self.session_selector.setCurrentIndex(index)

            self._run(lambda: (self.battle.list_sessions(), self.sheets.list_sheets(user_id)),
                      listed, "OPENING SESSION")

        self._run(lambda: self.battle.create_from_mission(int(plot_id), actor), opened,
                  "OPENING MISSION BATTLE")

    def _live_battle_changed(self, live):
        """Players: BATTLE appears in the menu while their operation's battle
        is live and disappears when it ends."""
        if is_admin_role(self.user["role"]):
            return
        new_id = int(live["id"]) if live else None
        old_id = self._live_battle_id
        self._live_battle_id = new_id
        self.nav.setRowHidden(9, new_id is None or 9 not in self.system.pages)
        if new_id is not None:
            self.nav.item(9).setText("⚔ BATTLE // LIVE")
            self.nav.item(9).setForeground(QColor("#ff6b6b"))
            if new_id != old_id:
                self.app_status_bar.showMessage(
                    f"BATTLE STARTED: {live.get('title', '')} // open BATTLE in the menu", 15000)
                self._battle_version = None
                self._battle_bg_version = None
                if self.nav.currentRow() == 9:
                    self.load_session_state(new_id)
        elif old_id is not None:
            self.app_status_bar.showMessage("BATTLE ENDED", 8000)
            self._show_no_battle()
            if self.nav.currentRow() == 9:
                self.nav.setCurrentRow(0)

    # ------------------------------------------------------------ research
    RESEARCH_KIND_LABELS = {"DONE": "RESEARCHED", "ACTIVE": "IN THE LAB", "READY": "READY",
                            "NEEDS_DATA": "NEEDS DATA", "NEEDS_ATTR": "NEEDS AN ATTRIBUTE POINT",
                            "BUSY": "LAB BUSY", "LOCKED": "LOCKED"}

    @staticmethod
    def _research_price(node):
        """'4 DATA + 1 VIGOR' (or '2 DATA')."""
        attribute = str(node.get("attr_cost") or "")
        return f"{int(node['data_cost'])} DATA" + (
            f" + 1 {ATTRIBUTE_LABELS[attribute]}" if attribute in ATTRIBUTE_LABELS else "")

    def _research_page(self):
        page, layout = self._page(
            "RESEARCH",
            "Your agent's skill trees. Spend DATA to research a node: it needs the one before it and it is done "
            "at once. Tier IV capstones also cost 1 point of an attribute from your main ficha (★). "
            "Glowing nodes are ready: double-click one to unlock it.",
        )
        admin = is_admin_role(self.user["role"])
        top = QHBoxLayout()
        self.research_hud = ResearchHud()
        top.addWidget(self.research_hud, 1)
        controls = QVBoxLayout()
        self.research_user = QComboBox()
        self.research_user.setToolTip("GM: whose research to look at")
        self.research_user.setMinimumWidth(170)
        self.research_user.currentIndexChanged.connect(self._research_user_changed)
        controls.addWidget(self.research_user)
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(lambda: self.refresh_research())
        controls.addWidget(refresh)
        top.addLayout(controls)
        layout.addLayout(top)
        # Only once it sits in the page: shown parentless, it flashed as its own window.
        self.research_user.setVisible(admin)
        self.research_tabs = ResearchTreeTabs()
        self.research_tabs.treeChosen.connect(self._research_tree_chosen)
        layout.addWidget(self.research_tabs)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.research_canvas = ResearchTreeCanvas()
        self.research_canvas.nodeSelected.connect(lambda _key: self._show_research_detail())
        self.research_canvas.nodeActivated.connect(self._research_node_activated)
        canvas_scroll = QScrollArea()
        canvas_scroll.setWidgetResizable(True)
        canvas_scroll.setFrameShape(QFrame.Shape.NoFrame)
        canvas_scroll.setWidget(self.research_canvas)
        split.addWidget(canvas_scroll)
        # Details: the information scrolls, the buttons stay at the bottom
        # (on a small screen the texts used to squeeze into each other).
        self.research_details = QFrame()
        self.research_details.setObjectName("researchDetails")
        outer = QVBoxLayout(self.research_details)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)
        info = QWidget()
        info.setObjectName("researchInfo")
        detail_layout = QVBoxLayout(info)
        detail_layout.setContentsMargins(14, 12, 14, 8)
        detail_layout.setSpacing(6)
        info_scroll = QScrollArea()
        info_scroll.setWidgetResizable(True)
        info_scroll.setFrameShape(QFrame.Shape.NoFrame)
        info_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        info_scroll.setWidget(info)
        outer.addWidget(info_scroll, 1)
        head = QHBoxLayout()
        self.research_badge = ResearchBadge()
        head.addWidget(self.research_badge, 0, Qt.AlignmentFlag.AlignTop)
        titles = QVBoxLayout()
        self.research_name = QLabel("Select a research")
        self.research_name.setObjectName("sectionTitle")
        self.research_name.setWordWrap(True)
        self.research_meta = QLabel("")
        self.research_meta.setObjectName("muted")
        self.research_meta.setWordWrap(True)
        titles.addWidget(self.research_name)
        titles.addWidget(self.research_meta)
        titles.addStretch(1)
        head.addLayout(titles, 1)
        detail_layout.addLayout(head)
        perk_title = QLabel("PERK")
        perk_title.setObjectName("eyebrow")
        detail_layout.addWidget(perk_title)
        self.research_effect = QLabel("")
        self.research_effect.setObjectName("researchPerk")
        self.research_effect.setWordWrap(True)
        detail_layout.addWidget(self.research_effect)
        requirements_title = QLabel("REQUIREMENTS")
        requirements_title.setObjectName("eyebrow")
        detail_layout.addWidget(requirements_title)
        self.research_requirements = QLabel("")
        self.research_requirements.setTextFormat(Qt.TextFormat.RichText)
        self.research_requirements.setWordWrap(True)
        detail_layout.addWidget(self.research_requirements)
        self.research_status = QLabel("")
        self.research_status.setWordWrap(True)
        self.research_status.setObjectName("status")
        detail_layout.addWidget(self.research_status)
        self.research_unlocks_title = QLabel("UNLOCKS")
        self.research_unlocks_title.setObjectName("eyebrow")
        detail_layout.addWidget(self.research_unlocks_title)
        self.research_unlocks = QLabel("")
        self.research_unlocks.setTextFormat(Qt.TextFormat.RichText)
        self.research_unlocks.setWordWrap(True)
        detail_layout.addWidget(self.research_unlocks)
        detail_layout.addStretch(1)
        # GM-edited names / perks are text, never markup.
        for label in (self.research_name, self.research_meta, self.research_effect, self.research_status):
            label.setTextFormat(Qt.TextFormat.PlainText)
        actions = QWidget()
        actions.setObjectName("researchActions")
        actions_layout = QVBoxLayout(actions)
        actions_layout.setContentsMargins(14, 6, 14, 12)
        actions_layout.setSpacing(6)
        self.research_start = QPushButton("START RESEARCH")
        self.research_start.setObjectName("researchStart")
        self.research_start.setMinimumHeight(46)
        self.research_start.clicked.connect(self._start_selected_research)
        actions_layout.addWidget(self.research_start)
        if admin:
            note = QLabel("GM: GRANT / REVOKE act on the agent picked above (free, no DATA). "
                          "PERKS LIST shows every finished research to apply.")
            note.setObjectName("muted")
            note.setWordWrap(True)
            actions_layout.addWidget(note)
            gm_grid = QGridLayout()
            gm_grid.setSpacing(6)
            for index, (label, slot) in enumerate((
                    ("GRANT", self._grant_research), ("REVOKE", self._revoke_research),
                    ("EDIT", self._edit_research_node), ("PERKS LIST", self._show_research_perks))):
                button = QPushButton(label)
                button.clicked.connect(slot)
                gm_grid.addWidget(button, index // 2, index % 2)
            actions_layout.addLayout(gm_grid)
        outer.addWidget(actions)
        self.research_details.setMinimumWidth(280)
        split.addWidget(self.research_details)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        split.setSizes([900, 360])
        layout.addWidget(split, 1)
        self._apply_research_theme(self.themes.get(self._current_theme, THEMES["Classic Green"]))
        return page

    def _apply_research_theme(self, theme):
        for widget in (self.research_hud, self.research_tabs, self.research_canvas, self.research_badge):
            widget.set_theme(theme)
        hover = QColor(theme["accent"]).lighter(112).name()
        self.research_start.setStyleSheet(
            f"QPushButton#researchStart {{ background: {theme['accent']}; color: {theme['bg']};"
            " font-size: 11pt; font-weight: 700; letter-spacing: 1px; border: 0; border-radius: 6px;"
            f" padding: 8px 14px; }} QPushButton#researchStart:hover {{ background: {hover}; }}"
            f" QPushButton#researchStart:disabled {{ background: {theme['button']}; color: {theme['muted']};"
            f" border: 1px solid {theme['line']}; }}"
        )
        self.research_details.setStyleSheet(
            f"QFrame#researchDetails {{ background: {theme['panel']}; border: 1px solid {theme['line']};"
            " border-radius: 8px; }"
            " QFrame#researchDetails QAbstractScrollArea, QFrame#researchDetails QAbstractScrollArea > QWidget,"
            f" QWidget#researchInfo, QWidget#researchActions {{ background: {theme['panel']}; border: 0; }}"
        )
        self._show_research_detail()

    def _research_target(self):
        return int(self._research_view_user or self.user["id"])

    def _research_user_changed(self, _index=None):
        value = self.research_user.currentData()
        if value is not None and int(value) != self._research_target():
            self._research_view_user = int(value)
            self.refresh_research()

    def refresh_research(self, quiet=False):
        target = self._research_target()
        admin = is_admin_role(self.user["role"])
        return self._run(
            lambda: (self.research.research_state(target),
                     [_plain(row) for row in self.operations.list_users() if row["active"]] if admin else []),
            lambda result: self._show_research(result, target),
            "LOADING RESEARCH",
            quiet=quiet,
        )

    def _show_research(self, result, target=None):
        if target is not None and target != self._research_target():
            # The GM picked another agent while this one loaded (that load was
            # skipped as "already running"): don't show A's tree under B.
            self.refresh_research()
            return
        state, users = result
        # Same agent as on screen: what just finished bursts on the tree.
        celebrate = isinstance(self._research_state, dict) and self._research_shown_for == target
        self._research_state = state
        self._research_shown_for = target
        if users:
            self.research_user.blockSignals(True)
            self.research_user.clear()
            for row in users:
                self.research_user.addItem(f"AGENT: {row['display_name']}", int(row["id"]))
            self.research_user.setCurrentIndex(max(0, self.research_user.findData(self._research_target())))
            self.research_user.blockSignals(False)
        nodes = state.get("nodes") or []
        trees = tree_order(nodes)
        if self._research_tree_key not in trees:
            # Open on the running project's tree, else one with something to start.
            active = state.get("active") or {}
            ready = next((node["tree"] for node in nodes if node_kind(node) == "READY"), None)
            self._research_tree_key = active.get("tree") or ready or (trees[0] if trees else None)
        self.research_hud.set_state(state)
        self.research_tabs.set_nodes(nodes, state.get("active"))
        self.research_tabs.set_current(self._research_tree_key)
        self.research_canvas.set_tree(self._research_tree_key)
        self.research_canvas.set_nodes(nodes, celebrate=celebrate)
        self._show_research_detail()

    def _research_tree_chosen(self, tree):
        self._research_tree_key = tree
        self.research_tabs.set_current(tree)
        self.research_canvas.set_tree(tree)
        self.research_canvas.select(self.research_canvas.default_selection())
        self._show_research_detail()

    def _research_node_activated(self, key):
        self.research_canvas.select(key)
        self._show_research_detail()
        if self.research_start.isEnabled():
            self._start_selected_research()

    def _selected_research(self):
        canvas = getattr(self, "research_canvas", None)
        key = canvas.selected_key() if canvas is not None else None
        if key is None or not isinstance(self._research_state, dict):
            return None
        return next((node for node in self._research_state.get("nodes") or [] if node["node_key"] == key), None)

    def _show_research_detail(self):
        if not hasattr(self, "research_start"):
            return
        node = self._selected_research()
        own = self._research_target() == int(self.user["id"])
        state = self._research_state if isinstance(self._research_state, dict) else {}
        active = state.get("active")
        theme = self.themes.get(self._current_theme, THEMES["Classic Green"])
        if node is None:
            self.research_badge.set_node(None)
            self.research_name.setText("Select a research")
            for label in (self.research_meta, self.research_effect, self.research_requirements,
                          self.research_status, self.research_unlocks):
                label.setText("")
            self.research_effect.setStyleSheet("")
            self.research_start.setText("START RESEARCH")
            self.research_start.setEnabled(False)
            return
        nodes = state.get("nodes") or []
        by_key = {other["node_key"]: other for other in nodes}
        kind = node_kind(node)
        color = tree_color(node.get("tree"))
        capstone = bool(node.get("parent_key")) and not any(
            other.get("parent_key") == node["node_key"] for other in nodes)
        self.research_badge.set_node(node, capstone)
        self.research_name.setText(node["name"])
        tier = TIER_LABELS.get(int(node["tier"]), str(node["tier"]))
        perk_kind = perk_of(node["node_key"])["tipo"]
        how = ("AUTOMATIC" if is_applied(node["node_key"]) else "AUTOMATIC IN BATTLE (COMING)") \
            if perk_kind == AUTO else ("ASK THE GM WHEN YOU USE IT" if perk_kind == PEDIDO else "DECIDED WITH THE GM")
        mode = battle_mode(node["node_key"])
        once = {"batalha": ", 1x PER BATTLE", "operacao": ", 1x PER OPERATION"}.get(use_limit(node["node_key"]), "")
        if mode == "ALVO":
            # Used on someone picked in ✨ USAR PERK; the app applies it (10.16). (It said "the enemy"
            # for the ally perks too: Engenharia Celular, Simbiose, Purgar...)
            whom = {"INIMIGO": "THE ENEMY", "ALIADO": "THE ALLY", "ALIADO_ADJ": "THE ALLY NEXT TO YOU",
                    "ALIADO_OU_VOCE": "YOU OR AN ALLY NEXT TO YOU", "CAIDO_ADJ": "THE ALLY DOWN NEXT TO YOU",
                    "CAIDO": "THE ALLY THAT IS DOWN", "QUALQUER": "THE CENTRE"}.get(
                use_spec(node["node_key"]).get("alvo"), "WHO")
            if node["node_key"] == "cel_cicatrizacao":
                once = ", ONCE PER ALLY PER BATTLE"
            target = f"PICK {whom} IN ✨ USAR PERK{once}: THE APP APPLIES IT"
            how = f"AUTOMATIC + {target}" if perk_kind == AUTO else target
        elif mode == "DIRETO":
            # 10.19: used in ✨ USAR PERK and applied by the app at once.
            how = f"USE IT IN ✨ USAR PERK{once}: THE APP APPLIES IT"
        elif mode == "TESTE":
            # The GM approves; the app adds the bonus to the next roll of that test.
            how += " + ✨ USAR PERK: THE GM APPROVES, +3 ON YOUR NEXT ROLL OF THAT TEST"
        elif perk_kind == AUTO and perk_of(node["node_key"]).get("pedido"):
            how += f" + THE REST: ASK THE GM (✨ USAR PERK{once})"
        if mode == "REACAO":
            how = ("PICK IT IN THE REACT! BOX (1x PER BATTLE)" if node["node_key"] == "bsh_resistencia"
                   else "TICK IT WHEN YOU REACT (1x PER BATTLE)")
            if node["node_key"] in ("neu_calculo",):
                how += " + ✨ USAR PERK: +3 ON A MENTE / TÉCNICA TEST (THE GM APPROVES)"
        elif mode == "BOTAO":
            how = "YOUR 🦴 BUTTON IN BATTLE, AFTER A HIT (1x PER BATTLE)"
        elif mode == "LIGA":
            how = "SWITCH IT ON / OFF IN BATTLE (🌿 AURA, FREE; 1d3 FV PER TURN WHILE ON)"
        self.research_meta.setText(
            f"{tree_title(nodes, node['tree']).upper()}  ·  TIER {tier}" + ("  ·  CAPSTONE" if capstone else "")
            + f"  ·  {self.RESEARCH_KIND_LABELS.get(kind, kind)}  ·  {how}"
        )
        self.research_effect.setText(node["effect"] or "-")
        panel, ink = QColor(theme["panel"]), QColor(color)
        tint = QColor(round(panel.red() * 0.85 + ink.red() * 0.15), round(panel.green() * 0.85 + ink.green() * 0.15),
                      round(panel.blue() * 0.85 + ink.blue() * 0.15)).name()
        self.research_effect.setStyleSheet(
            f"QLabel#researchPerk {{ background: {tint}; border-left: 3px solid {color}; border-radius: 4px;"
            f" padding: 10px 12px; color: {theme['text']}; font-size: 11pt; }}"
        )
        cost, data = int(node["data_cost"]), int(state.get("data") or 0)
        attribute = str(node.get("attr_cost") or "")
        ficha = state.get("ficha")

        def line(passed, text):
            mark, mark_color = ("✓", "#54f5a1") if passed else ("✕", WARN_COLOR)
            return (f"<div style='margin: 3px 0;'><span style='color: {mark_color}; font-weight: 700;'>{mark}</span>"
                    f"&nbsp;&nbsp;{html.escape(text)}</div>")

        rows = []
        parent = by_key.get(node.get("parent_key"))
        if kind == "DONE":
            rows.append(line(True, "Researched."))
        elif kind == "ACTIVE":
            left = int(node["ops_left"] or 0)
            rows.append(line(True, f"In the lab: done after {left} more operation(s) close."))
        else:
            if parent is not None:
                rows.append(line(node_kind(parent) == "DONE", f"{parent['name']} researched"))
            rows.append(line(data >= cost, f"{cost} DATA (you have {data})"))
            if attribute in ATTRIBUTE_LABELS:
                label = ATTRIBUTE_LABELS[attribute]
                if ficha:
                    have = int(ficha["atributos"].get(attribute, 0))
                    rows.append(line(have >= 1, f"1 {label} from your main ficha {ficha['name']} "
                                                f"(it has {have}; it goes down by 1)"))
                else:
                    rows.append(line(False, f"1 {label} from your main ficha: link your Discord and create one"))
            if active and active.get("node_key") != node["node_key"]:
                rows.append(line(False, f"Lab busy: {active['name']} is running"))
            rows.append(f"<div style='margin: 3px 0; color: {theme['muted']};'>•&nbsp;&nbsp;"
                        "Instant: done the moment you unlock it.</div>")
        self.research_requirements.setText("".join(rows))
        status = {
            "DONE": "RESEARCHED.",
            "ACTIVE": f"RUNNING - {int(node['ops_left'] or 0)} OPERATION(S) LEFT.",
            "READY": "READY! Double-click the node or press UNLOCK NOW." if own else "READY for this agent.",
            "NEEDS_DATA": f"{max(0, cost - data)} MORE DATA NEEDED.",
            "NEEDS_ATTR": f"Your main ficha needs at least 1 {ATTRIBUTE_LABELS.get(attribute, '')}.",
            "BUSY": "Finish or cancel the running research first.",
            "LOCKED": f"Research {parent['name'] if parent else 'the one before it'} first.",
        }.get(kind, "")
        self.research_status.setText(status)
        # What this one opens up next (planning a path through the tree).
        children = [other for other in nodes if other.get("parent_key") == node["node_key"]]
        if children:
            self.research_unlocks_title.setText("UNLOCKS")
            self.research_unlocks.setText("".join(
                f"<div style='margin: 4px 0;'><span style='color: {tree_color(child.get('tree'))};"
                f" font-weight: 700;'>{html.escape(child['name'])}</span>"
                f"<br><span style='color: {theme['muted']};'>{html.escape(child.get('effect') or '-')}</span></div>"
                for child in children))
        else:
            self.research_unlocks_title.setText("CAPSTONE" if capstone else "UNLOCKS")
            self.research_unlocks.setText(
                f"<span style='color: {theme['muted']};'>The end of this branch: "
                "nothing comes after it.</span>" if capstone else "")
        can_start = own and kind == "READY"
        self.research_start.setEnabled(can_start)
        if kind == "DONE" and needs_choice(node["node_key"]) == "poder" and not node.get("choice"):
            # (Intensidade researched before 10.19: its power isn't picked yet)
            self.research_start.setEnabled(own or is_admin_role(self.user["role"]))
            self.research_start.setText("PICK THE POWER")
        elif can_start:
            self.research_start.setText(f"UNLOCK NOW  ·  {self._research_price(node)}")
        else:
            self.research_start.setText({
                "DONE": "RESEARCHED", "ACTIVE": "IN THE LAB", "LOCKED": "LOCKED", "BUSY": "LAB BUSY",
                "NEEDS_DATA": f"NEED {max(0, cost - data)} MORE DATA",
                "NEEDS_ATTR": f"NEED 1 {ATTRIBUTE_LABELS.get(attribute, 'POINT')}",
            }.get(kind, "UNLOCK"))

    def _start_selected_research(self):
        node = self._selected_research()
        if node is None:
            return
        if node_kind(node) == "DONE" and needs_choice(node["node_key"]) == "poder" and not node.get("choice"):
            choice = self._research_choice(node)
            if not choice:
                return
            target, actor = self._research_target(), int(self.user["id"])
            self._run(lambda: self.research.set_choice(target, node["node_key"], choice, actor),
                      lambda _result: self.refresh_research(), "PICKING THE POWER")
            return
        attribute = str(node.get("attr_cost") or "")
        ficha = (self._research_state or {}).get("ficha") or {}
        paid = (f"\n\nYour main ficha {ficha.get('name', '')} loses 1 {ATTRIBUTE_LABELS[attribute]} "
                f"({int(ficha.get('atributos', {}).get(attribute, 0))} → "
                f"{max(0, int(ficha.get('atributos', {}).get(attribute, 0)) - 1)}). You can raise it again later."
                if attribute in ATTRIBUTE_LABELS else "")
        answer = QMessageBox.question(
            self, "Unlock research",
            f"Spend {self._research_price(node)} on {node['name']}?\n\nIt is done at once.{paid}",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        choice = self._research_choice(node)
        if choice is False:
            return
        user_id = int(self.user["id"])

        def started(status):
            self.app_status_bar.showMessage(
                f"RESEARCH COMPLETE // {node['name']}" if status == "DONE"
                else f"RESEARCH STARTED // {node['name']}", 8000)
            self.refresh_research()

        self._run(lambda: self.research.start_research(user_id, node["node_key"], choice), started,
                  "STARTING RESEARCH")

    def _research_choice(self, node):
        """The attribute a node like Aprimoramento Hereditário raises (None
        when it asks nothing, False when the player cancels)."""
        if needs_choice(node["node_key"]) == "poder":
            # Intensidade: one of your PODER dice (FICHAS, TYPE = PODER) gets +2 damage, +1 range.
            powers = list(((self._research_state or {}).get("ficha") or {}).get("poderes") or [])
            if not powers:
                QMessageBox.information(self, node["name"], "Your main ficha (★) has no PODER die yet: on the "
                                        "FICHAS page, set a die's TYPE to PODER first.")
                return False
            picked, ok = QInputDialog.getItem(self, node["name"], "Which power gets +2 damage and +1 range?",
                                              powers, 0, False)
            return picked if ok and picked in powers else False
        if needs_choice(node["node_key"]) != "atributo":
            return None
        labels = [ATTRIBUTE_LABELS[key] for key in ATTRIBUTES]
        picked, ok = QInputDialog.getItem(self, node["name"], "Which attribute (its limit and value go up 1)?",
                                          labels, 0, False)
        return ATTRIBUTES[labels.index(picked)] if ok and picked in labels else False

    def _grant_research(self):
        node = self._selected_research()
        if node is None:
            return
        choice = self._research_choice(node)
        if choice is False:
            return
        target, actor = self._research_target(), int(self.user["id"])
        self._run(lambda: self.research.grant_research(target, node["node_key"], actor, choice),
                  lambda _result: self.refresh_research(), "GRANTING RESEARCH")

    def _revoke_research(self):
        node = self._selected_research()
        if node is None:
            return
        answer = QMessageBox.question(
            self, "Revoke research",
            f"Remove {node['name']} and everything researched under it from this agent? No DATA is returned.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        target, actor = self._research_target(), int(self.user["id"])
        self._run(lambda: self.research.revoke_research(target, node["node_key"], actor),
                  lambda _result: self.refresh_research(), "REVOKING RESEARCH")

    def _edit_research_node(self):
        node = self._selected_research()
        if node is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit research")
        dialog.resize(520, 360)
        form = QFormLayout(dialog)
        name = QLineEdit(node["name"])
        effect = QPlainTextEdit(node["effect"] or "")
        cost = QSpinBox()
        cost.setRange(0, 50)
        cost.setSuffix(" DATA")
        cost.setValue(int(node["data_cost"]))
        attribute = QComboBox()
        attribute.addItem("none (DATA only)", "")
        for key in ATTRIBUTES:
            attribute.addItem(f"+ 1 {ATTRIBUTE_LABELS[key]} from the main ficha", key)
        attribute.setCurrentIndex(max(0, attribute.findData(str(node.get("attr_cost") or ""))))
        for label, widget in (("Name", name), ("Perk", effect), ("Cost", cost), ("Also costs", attribute)):
            form.addRow(label, widget)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        values = (name.text(), effect.toPlainText(), cost.value())
        attr_cost = attribute.currentData() or ""
        actor = int(self.user["id"])
        self._run(lambda: self.research.save_node(node["node_key"], *values, actor, attr_cost=attr_cost),
                  lambda _result: self.refresh_research(), "SAVING RESEARCH")

    def _show_research_perks(self):
        actor = int(self.user["id"])
        self._run(lambda: self.research.researched_perks(actor), self._research_perks_dialog,
                  "LOADING RESEARCH PERKS")

    def _research_perks_dialog(self, rows):
        dialog = QDialog(self)
        dialog.setWindowTitle("Research perks to apply")
        dialog.resize(900, 520)
        layout = QVBoxLayout(dialog)
        table = QTableWidget()
        table.setColumnCount(4)
        table.setHorizontalHeaderLabels(["AGENT", "RESEARCH", "STATUS", "PERK"])
        table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            status = "DONE" if row["status"] == "DONE" else f"RUNNING ({int(row['ops_left'] or 0)} op left)"
            for column, value in enumerate((row["display_name"], row["name"], status, row["effect"])):
                table.setItem(index, column, QTableWidgetItem(str(value or "")))
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(table, 1)
        if not rows:
            layout.addWidget(QLabel("Nobody has researched anything yet."))
        close = QPushButton("CLOSE")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        _exec_dialog(dialog)

    def _notifications_page(self):
        page, layout = self._page(
            "NOTIFICATIONS",
            "Your alerts, newest first. Unread ones are bright, with a dot; opening one marks it read.",
        )
        controls = QHBoxLayout()
        self.notification_filter_buttons = {}
        for key, label in (("ALL", "ALL"), ("UNREAD", "UNREAD")):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setObjectName("notificationFilter")
            button.clicked.connect(lambda _checked=False, key=key: self._set_notification_filter(key))
            controls.addWidget(button)
            self.notification_filter_buttons[key] = button
        controls.addStretch(1)
        refresh = QPushButton("REFRESH")
        refresh.clicked.connect(self.refresh_notifications)
        controls.addWidget(refresh)
        mark_read = QPushButton("MARK ALL READ")
        mark_read.clicked.connect(self.mark_all_notifications_read)
        controls.addWidget(mark_read)
        layout.addLayout(controls)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.notification_list = QListWidget()
        self.notification_list.setObjectName("notificationList")
        self.notification_list.setMouseTracking(True)
        self.notification_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.notification_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.notification_list.setItemDelegate(
            NotificationDelegate(lambda: self.themes.get(self._current_theme, THEMES["Classic Green"]),
                                 self.notification_list, avatar=self._notification_avatar))
        self.notification_list.currentRowChanged.connect(self._show_notification_detail)
        self.notification_list.itemClicked.connect(self._notification_clicked)
        split.addWidget(self.notification_list)
        details = QFrame()
        details.setObjectName("notificationDetails")
        self.notification_details = details
        detail_layout = QVBoxLayout(details)
        detail_layout.setContentsMargins(18, 16, 18, 16)
        detail_layout.setSpacing(10)
        head = QHBoxLayout()
        self.notification_badge = QLabel()
        self.notification_badge.setFixedSize(52, 52)
        head.addWidget(self.notification_badge, 0, Qt.AlignmentFlag.AlignTop)
        titles = QVBoxLayout()
        self.notification_title = QLabel("Select a notification")
        self.notification_title.setObjectName("sectionTitle")
        self.notification_title.setWordWrap(True)
        self.notification_category = QLabel("")
        self.notification_category.setObjectName("notificationMeta")
        self.notification_category.setWordWrap(True)
        self.notification_created = QLabel("")
        self.notification_created.setObjectName("muted")
        titles.addWidget(self.notification_title)
        titles.addWidget(self.notification_category)
        titles.addWidget(self.notification_created)
        head.addLayout(titles, 1)
        detail_layout.addLayout(head)
        self.notification_body = QLabel("")
        self.notification_body.setObjectName("notificationBody")
        self.notification_body.setWordWrap(True)
        self.notification_body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.notification_body.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        # Bodies quote other players' chat messages (and titles their names):
        # '<h1>oi</h1>' was drawn as a heading. Text, never markup.
        for label in (self.notification_title, self.notification_body):
            label.setTextFormat(Qt.TextFormat.PlainText)
        body_scroll = QScrollArea()
        body_scroll.setObjectName("notificationBodyScroll")
        body_scroll.setWidgetResizable(True)
        body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body_box = QWidget()
        body_box.setObjectName("notificationBodyBox")
        body_layout = QVBoxLayout(body_box)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.addWidget(self.notification_body)
        body_layout.addStretch(1)                 # the message sits at the top, sized to its text
        body_scroll.setWidget(body_box)
        detail_layout.addWidget(body_scroll, 1)
        actions = QHBoxLayout()
        self.notification_action = QPushButton("")
        self.notification_action.setObjectName("notificationAction")
        self.notification_action.clicked.connect(self._open_notification_page)
        self.notification_mark = QPushButton("MARK READ")
        self.notification_mark.clicked.connect(self.mark_notification_read)
        actions.addWidget(self.notification_action)
        actions.addWidget(self.notification_mark)
        actions.addStretch(1)
        detail_layout.addLayout(actions)
        split.addWidget(details)
        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 6)
        split.setSizes([520, 620])
        layout.addWidget(split, 1)
        self._notification_filter = "ALL"
        self._notification_rows = []
        self._set_notification_filter("ALL", reload=False)
        return page

    def _set_notification_filter(self, key, reload=True):
        self._notification_filter = key
        for name, button in getattr(self, "notification_filter_buttons", {}).items():
            button.setChecked(name == key)
        if reload:
            self._fill_notification_list()

    def _notification_style_sheet(self, color):
        theme = self.themes.get(self._current_theme, THEMES["Classic Green"])
        tint = QColor(theme["panel"])
        ink = QColor(color)
        tint = QColor(round(tint.red() * 0.88 + ink.red() * 0.12), round(tint.green() * 0.88 + ink.green() * 0.12),
                      round(tint.blue() * 0.88 + ink.blue() * 0.12)).name()
        return (
            f"QFrame#notificationDetails {{ background: {theme['panel']}; border: 1px solid {theme['line']};"
            " border-radius: 8px; }"
            " QFrame#notificationDetails QScrollArea, QFrame#notificationDetails QWidget#qt_scrollarea_viewport,"
            " QWidget#notificationBodyBox { background: transparent; border: 0; }"
            f" QLabel#notificationBody {{ background: {tint}; border-left: 3px solid {color}; border-radius: 6px;"
            f" padding: 14px 16px; color: {theme['text']}; font-size: 12pt; }}"
            f" QLabel#notificationMeta {{ color: {color}; font-weight: 700; letter-spacing: 1px; }}"
            f" QPushButton#notificationAction {{ border: 1px solid {color}; color: {color}; font-weight: 700;"
            " padding: 7px 14px; }"
        )

    def _notification_clicked(self, item):
        """Opening an unread one marks it read (quietly)."""
        notification = item.data(ROLE_NOTIFICATION) if item else None
        if not notification or notification.get("read_at"):
            return
        notification_id = int(notification["id"])
        self._run(
            lambda: self.operations.mark_notifications_read(int(self.user["id"]), [notification_id]),
            lambda _result: self.refresh_notifications(quiet=True),
            f"UPDATING NOTIFICATION #{notification_id}", quiet=True,
        )

    def _open_notification_page(self):
        notification = next((note for note in self._notification_rows
                             if int(note["id"]) == int(self._rows.get("notification") or -1)), None)
        theme = self.themes.get(self._current_theme, THEMES["Classic Green"])
        page = category_style(notification.get("category"), theme["accent"])[3] if notification else None
        if page is not None:
            self.nav.setCurrentRow(page)

    @staticmethod
    def _table(headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)
        return table

    def _select_row(self, table, key):
        selected = table.selectionModel().selectedRows()
        if not selected:
            self._rows[key] = None
        else:
            row = selected[0].row()
            item = table.item(row, 0)
            self._rows[key] = (
                item.data(Qt.ItemDataRole.UserRole) if item else None
            )
        if key == "arsenal" and hasattr(self, "acquire_item_button"):
            item = table.item(selected[0].row(), 1) if selected else None
            self.acquire_item_button.setEnabled(
                self._rows[key] is not None
            )
            self.acquire_item_button.setText(
                f"ACQUIRE: {item.text()}" if item else "SELECT AN ITEM TO ACQUIRE"
            )
        elif key == "loadout" and hasattr(self, "release_item_button"):
            item = table.item(selected[0].row(), 1) if selected else None
            self.release_item_button.setEnabled(
                self._rows[key] is not None
            )
            self.release_item_button.setText(
                f"REMOVE: {item.text()}" if item
                else "SELECT A LOADOUT ITEM TO REMOVE"
            )

    def _select_economy_item(self, item, key):
        self._rows[key] = (
            item.data(Qt.ItemDataRole.UserRole) if item else None
        )
        if key == "arsenal":
            button = getattr(self, "acquire_item_button", None)
            if button is not None:
                button.setEnabled(item is not None)
                button.setText(
                    f"ADD TO THE CART: {item.text().splitlines()[0]}" if item
                    else "SELECT AN ITEM TO ADD TO THE CART"
                )
        elif key == "loadout":
            button = getattr(self, "release_item_button", None)
            if button is not None:
                button.setEnabled(item is not None)
                button.setText(
                    f"REMOVE FROM THE CART: {item.text().splitlines()[0]}" if item
                    else "SELECT A CART ITEM TO REMOVE"
                )

    @staticmethod
    def _add_economy_list_item(
        list_widget, record_id, title, details, action_text, action,
        description="", accent=None, enabled=True, extra_actions=(), icon=None,
        dimmed=False, badge=None, price="", effect="",
    ):
        entry = QListWidgetItem()
        entry.setData(Qt.ItemDataRole.UserRole, record_id)
        entry.setText(title)
        entry.setForeground(QColor(0, 0, 0, 0))    # (the row widget shows it; never drawn under it)
        row = QFrame()
        row.setObjectName("economyItemRow")
        if accent:
            row.setStyleSheet(f"QFrame#economyItemRow {{ border-left: 4px solid {accent}; }}")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(10, 8, 10, 8)
        if icon is not None:
            icon_label = QLabel()
            icon_label.setObjectName("arsenalIcon")
            icon_label.setPixmap(icon)
            icon_label.setFixedSize(icon.size())
            row_layout.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)
        text_column = QVBoxLayout()
        name_label = QLabel(title)
        name_label.setWordWrap(True)
        name_label.setObjectName("economyItemName")
        name_style = "font-size: 15px; font-weight: bold;"          # 10.24: the name leads the row
        name_label.setStyleSheet(name_style + (f" color: {accent};" if accent else ""))
        detail_label = QLabel(details)
        detail_label.setObjectName("muted")
        detail_label.setWordWrap(True)
        text_column.addWidget(name_label)
        if effect:
            # 10.24: what it does in the INVENTÁRIO (its attack, bonuses, uses...).
            does = QLabel(effect)
            does.setObjectName("itemEffect")
            does.setWordWrap(True)
            does.setStyleSheet("font-size: 12px;")
            text_column.addWidget(does)
        if description:
            body = QLabel(description)
            body.setWordWrap(True)
            text_column.addWidget(body)
        text_column.addWidget(detail_label)
        row_layout.addLayout(text_column, 1)
        right = QVBoxLayout()                      # 10.24: tier, price, then the buttons, in one column
        right.setSpacing(4)
        if badge:
            # the tier, big and in its colour, top right
            text, color = badge
            tier_label = QLabel(f"TIER {text}")
            tier_label.setObjectName("tierBadge")
            tier_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tier_label.setMinimumWidth(64)
            tier_label.setToolTip(f"Tier {text}")
            tier_label.setStyleSheet(f"QLabel#tierBadge {{ border: 2px solid {color}; color: {color}; "
                                     "border-radius: 6px; font-weight: bold; font-size: 13px; padding: 1px 6px; }")
            right.addWidget(tier_label, 0, Qt.AlignmentFlag.AlignRight)
        if price:
            price_label = QLabel(price)
            price_label.setObjectName("itemPrice")
            price_label.setTextFormat(Qt.TextFormat.RichText)
            price_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            right.addWidget(price_label, 0, Qt.AlignmentFlag.AlignRight)
        action_button = QPushButton(action_text)
        action_button.setMinimumWidth(96)
        action_button.setEnabled(enabled)
        action_button.clicked.connect(
            lambda _checked=False, item_id=record_id: action(item_id)
        )
        right.addWidget(action_button)
        for extra_text, extra_action in extra_actions:
            extra = QPushButton(extra_text)
            extra.clicked.connect(
                lambda _checked=False, item_id=record_id, run=extra_action: run(item_id)
            )
            right.addWidget(extra)
        right.addStretch(1)
        row_layout.addLayout(right)
        if dimmed:
            # Still readable, just quieter: players see what they can work toward.
            row.setProperty("locked", True)
            faded = QColor(accent or GREEN)
            faded.setAlphaF(0.55)
            name_label.setStyleSheet(name_style + f" color: {faded.name(QColor.NameFormat.HexArgb)};")
            if icon is not None:
                dim_icon = QPixmap(icon.size())
                dim_icon.fill(Qt.GlobalColor.transparent)
                painter = QPainter(dim_icon)
                painter.setOpacity(0.45)
                painter.drawPixmap(0, 0, icon)
                painter.end()
                icon_label.setPixmap(dim_icon)
            row.setStyleSheet(
                row.styleSheet() + " QFrame#economyItemRow QLabel { color: rgba(170, 185, 176, 0.55); }"
                + (f" QFrame#economyItemRow QLabel#economyItemName {{ color: {faded.name(QColor.NameFormat.HexArgb)}; }}")
            )
        elif not enabled:
            row.setProperty("inactive", True)
            name_label.setStyleSheet("color: #6f7d74; text-decoration: line-through;")
        entry.setSizeHint(row.sizeHint())
        list_widget.addItem(entry)
        list_widget.setItemWidget(entry, row)

    def _set_table(self, table, rows, columns, key=None):
        table.setRowCount(len(rows))
        if key:
            self._rows[key] = None
        for row_index, row in enumerate(rows):
            record = _plain(row)
            for col_index, column in enumerate(columns):
                value = record.get(column, "")
                item = QTableWidgetItem("" if value is None else str(value))
                if col_index == 0:
                    item.setData(Qt.ItemDataRole.UserRole, record.get("id"))
                table.setItem(row_index, col_index, item)
        if table.rowCount():
            table.selectRow(0)

    def _run(self, operation, success, label="REQUEST FAILED", quiet=False, queue=None, on_error=None):
        """Run ``operation`` on the database worker.

        Only one request runs at a time. A user action that arrives while a
        background poll is running is queued and runs as soon as the worker
        is free instead of being dropped. A repeat of the request that is
        already running or queued (same label, e.g. a double-clicked SEND) is
        ignored so it can't run twice. ``quiet`` requests (polls) never touch
        the status bar and are not queued, unless ``queue=True`` asks for a
        silent request that must still run (a newer one with the same label
        replaces the queued one).
        """
        if queue is None:
            queue = not quiet
        if not quiet:
            self.app_status_bar.showMessage(label)
            self._user_acted()

        def done(result):
            self._running_request_label = None
            if not quiet:
                self._user_acted()
            try:
                success(result)
            except RuntimeError as error:
                if "already deleted" not in str(error):
                    raise
                # (it answered a dialog / list closed meanwhile: nothing left to show it in)
            finally:
                if not quiet:
                    self.app_status_bar.showMessage("READY", 3000)
                self._schedule_request_drain()

        def failed(error):
            self._running_request_label = None
            if not quiet:
                self._user_acted()
            try:
                if on_error is not None:
                    on_error()
                if quiet:
                    self.app_status_bar.showMessage(f"{label} FAILED // {error}", 5000)
                else:
                    QMessageBox.warning(self, "Request failed", str(error))
                    self.app_status_bar.showMessage("REQUEST FAILED", 5000)
            finally:
                self._schedule_request_drain()

        if self.auth.run_background(operation, done, failed):
            self._running_request_label = label
            return True
        if not queue or not getattr(self.auth, "busy", False):
            if not quiet:
                self.app_status_bar.showMessage(
                    "Another database request is still running", 3000
                )
            return False
        pending = getattr(self, "_request_queue", None)
        if pending is None:
            pending = self._request_queue = []
        if quiet:
            # Silent background work: the newest request wins.
            pending[:] = [item for item in pending if item[2] != label]
            pending.append((operation, success, label, True, on_error))
            self._schedule_request_drain()
            return False
        if label == getattr(self, "_running_request_label", None) or any(
            item[2] == label for item in pending
        ):
            self.app_status_bar.showMessage(f"ALREADY RUNNING // {label}", 3000)
            return False
        pending.append((operation, success, label, False, on_error))
        self.app_status_bar.showMessage(
            f"QUEUED // {label} // runs when the current request finishes", 4000
        )
        self._schedule_request_drain()
        return False

    def _run_step(self, operation, success, label, on_error=None):
        """For step buttons (-5 VIDA, +1 FV...): every press must count, so a
        press made while the previous one is still on its way is queued
        instead of being dropped as a repeat (-5 three times used to take 5)."""
        self._step_counter = getattr(self, "_step_counter", 0) + 1
        return self._run(operation, success, f"{label} #{self._step_counter}", on_error=on_error)

    def _schedule_request_drain(self):
        if getattr(self, "_request_queue", None):
            QTimer.singleShot(0, self, self._drain_request_queue)

    def _drain_request_queue(self):
        pending = getattr(self, "_request_queue", None)
        if not pending or getattr(self.auth, "busy", False):
            if pending and not getattr(self, "_drain_retry_scheduled", False):
                # Covers workers that finish without a callback reaching us.
                self._drain_retry_scheduled = True

                def retry():
                    self._drain_retry_scheduled = False
                    self._drain_request_queue()

                QTimer.singleShot(250, self, retry)
            return
        operation, success, label, quiet, *rest = pending[0]
        if self._run(operation, success, label, quiet=quiet, queue=False, on_error=rest[0] if rest else None):
            pending.pop(0)
        elif getattr(self.auth, "busy", False):
            self._schedule_request_drain()
        else:
            # The worker refused while idle (e.g. signed out): give up.
            pending.clear()

    def _refresh_all(self):
        """Console REFRESH: documents + operations in one database request.

        It used to hand _show_operations a 3-item tuple (it unpacks 4+), so
        REFRESH always crashed once the result came back.
        """
        query = self.doc_search.text().strip()
        user = self.user
        self._run(
            lambda: (
                self.db.list_documents(user, query=query or None, limit=200),
                self._load_operations_payload(),
            ),
            lambda result: (
                self._set_table(
                    self.documents_table, result[0],
                    ["id", "title", "doc_type", "template_name", "template_number",
                     "division", "clearance", "updated_at"],
                    "document",
                ),
                self._show_operations(result[1]),
            ),
            "REFRESHING WORKSPACE",
        )

    def refresh_documents(self):
        query = self.doc_search.text().strip()

        def show(rows):
            if self.doc_search.text().strip() != query:
                # A newer search was typed while this one ran (and was
                # dropped as a repeat): run that one instead.
                self.refresh_documents()
                return
            self._set_table(
                self.documents_table, rows,
                ["id", "title", "doc_type", "template_name", "template_number", "division", "clearance", "updated_at"],
                "document",
            )

        self._run(
            lambda: self.db.list_documents(self.user, query=query or None, limit=200),
            show,
            "LOADING DOCUMENTS",
        )

    def import_legacy_documents(self):
        if not is_admin_role(self.user["role"]):
            QMessageBox.warning(
                self, "Access denied", "Administrator privileges are required."
            )
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Select the previous app's lore folder"
        )
        if not folder:
            return
        lore_path = Path(folder)
        self._run(
            lambda: self.db.import_lore(lore_path),
            lambda imported: (
                QMessageBox.information(
                    self, "Legacy archive import",
                    f"Imported {imported} new text document(s). Existing records were kept.",
                ),
                self.refresh_documents(),
            ),
            "IMPORTING LEGACY DOCUMENTS",
        )

    def _document_dialog(self, existing=None, doc_type=None):
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit document" if existing else "New document")
        dialog.resize(720, 760)
        form = QFormLayout(dialog)
        title = QLineEdit(str(existing["title"]) if existing else "")
        kind = QComboBox()
        kind.addItems(DOC_TYPES)
        if existing:
            kind.setCurrentText(existing["doc_type"])
        elif doc_type:
            kind.setCurrentText(doc_type)
        division = QComboBox()
        division.addItems(["GENERAL", *DIVISIONS])
        if existing:
            division.setCurrentText(existing["division"])
            kind.setEnabled(False)
            division.setEnabled(False)
        clearance = QSpinBox()
        clearance.setRange(1, 5 if is_admin_role(self.user["role"]) else int(self.user["clearance"]))
        clearance.setValue(int(existing["clearance"]) if existing else min(3, int(self.user["clearance"])))
        created_at = QLineEdit(str(existing["created_at"]) if existing else "")
        created_at.setPlaceholderText("ISO-8601 timestamp")
        body = QPlainTextEdit(str(existing["body"]) if existing else "")
        typed_fields = {}
        typed_labels = {}
        specs = {
            "PERSONNEL": (
                ("personnel_code", "Personnel code", "text"),
                ("full_name", "Full name", "text"),
                ("personnel_rank", "Rank", "rank"),
                ("ability", "Ability / notes", "text"),
                ("credits", "Requisition credits", "number"),
            ),
            "EXPERIMENT": (
                ("project_name", "Project", "text"),
                ("report_number", "Report number", "text"),
                ("subject", "Subject", "text"),
                ("ability_classification", "Ability classification", "text"),
                ("experiment_status", "Status", "text"),
            ),
            "MISSION": (
                ("mission_code", "Mission code", "text"),
                ("mission_status", "Status", "text"),
                ("allocation", "Requisition allocation", "number"),
            ),
            "REPORT": (
                ("report_number", "Report number", "text"),
                ("operator_name", "Operator", "text"),
                ("subject", "Subject", "text"),
                ("report_status", "Status", "text"),
            ),
        }
        for doc_type, fields in specs.items():
            for key, label, widget_type in fields:
                if widget_type == "number":
                    widget = QSpinBox()
                    widget.setRange(0, 1000000)
                elif widget_type == "rank":
                    widget = QComboBox()
                    widget.addItems(["RECRUTA", "AGENTE", "AGENTE ESPECIAL", "AGENTE CHEFE", "ESPECIALISTA", "SUPERINTENDENTE"])
                else:
                    widget = QLineEdit()
                    if key.endswith("_status"):
                        widget.setText("DRAFT" if doc_type == "REPORT" else "PLANNED")
                    elif key == "operator_name":
                        widget.setText(str(self.user.get("display_name", "")))
                typed_fields[key] = widget
                label_widget = QLabel(label)
                typed_labels[key] = label_widget
                form.addRow(label_widget, widget)
                label_widget.hide()
                widget.hide()
        form.addRow("Title", title)
        form.addRow("Type", kind)
        form.addRow("Division", division)
        form.addRow("Clearance", clearance)
        if existing:
            form.addRow("Created at", created_at)
        form.addRow("Body", body)

        def update_typed_fields(doc_type):
            visible = {field[0] for field in specs.get(doc_type, ())}
            for key, widget in typed_fields.items():
                widget.setVisible(key in visible)
                typed_labels[key].setVisible(key in visible)

        kind.currentTextChanged.connect(update_typed_fields)
        update_typed_fields(kind.currentText())
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        values = (
            title.text().strip(), kind.currentText(), division.currentText(),
            clearance.value(), body.toPlainText(), created_at.text().strip(),
        )
        if existing:
            opened_version = dict(existing).get("updated_at")

            def saved(overwritten):
                self.refresh_documents()
                if overwritten:
                    # Two people editing at once: the other save used to be
                    # replaced without a word.
                    QMessageBox.information(
                        self, "Document saved",
                        f"Saved. {overwritten} also saved this document while you had it open: "
                        "your text replaced theirs. Their version is kept in the document's "
                        "VERSION HISTORY.",
                    )

            self._run(
                lambda: self.db.edit_document(
                    int(existing["id"]), values[0], values[4], values[3],
                    int(self.user["id"]), created_at=values[5], expected_updated_at=opened_version,
                ),
                saved,
                "SAVING DOCUMENT",
            )
        else:
            extra = {}
            for key, widget in typed_fields.items():
                if isinstance(widget, QSpinBox):
                    extra[key] = widget.value()
                elif isinstance(widget, QComboBox):
                    extra[key] = widget.currentText()
                else:
                    extra[key] = widget.text().strip()

            def create():
                actor_id = int(self.user["id"])
                with self.db.connect() as con:
                    doc_id = self.db.create_document(
                        values[0], values[1], values[2], values[3], values[4],
                        actor_id, connection=con,
                    )
                    if values[1] == "PERSONNEL":
                        self.db.add_personnel(
                            doc_id, extra["personnel_code"], extra["full_name"],
                            values[2], extra["personnel_rank"], extra["ability"],
                            actor_id, values[3], extra["credits"], connection=con,
                        )
                    elif values[1] == "EXPERIMENT":
                        self.db.add_experiment(
                            doc_id, extra["project_name"], extra["report_number"],
                            extra["subject"], extra["ability_classification"],
                            extra["experiment_status"], actor_id, connection=con,
                        )
                    elif values[1] == "MISSION":
                        self.db.add_mission(
                            doc_id, extra["mission_code"], extra["mission_status"],
                            extra["allocation"], actor_id, connection=con,
                        )
                    elif values[1] == "REPORT":
                        self.db.add_report(
                            doc_id, extra["report_number"], extra["operator_name"],
                            extra["subject"], extra["report_status"], actor_id,
                            connection=con,
                        )
                return doc_id

            self._run(create, lambda _result: self.refresh_documents(), "CREATING DOCUMENT")

    def create_document(self, doc_type=None):
        self._document_dialog(doc_type=doc_type)

    def _selected_document_record(self):
        row = self.documents_table.currentRow()
        if row < 0:
            return None
        return int(self.documents_table.item(row, 0).text())

    def open_document(self):
        doc_id = self._selected_document_record()
        if doc_id is None:
            return
        self._run(
            lambda: self._get_accessible_document(doc_id),
            self._show_document,
            "LOADING DOCUMENT",
        )

    def _show_document(self, doc):
        if not doc:
            QMessageBox.information(self, "Document", "This document is no longer available.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(str(doc["title"]))
        dialog.resize(760, 620)
        layout = QVBoxLayout(dialog)
        info = QLabel(
            f"{doc['doc_type']} // {doc['division']} // CLEARANCE {doc['clearance']} // "
            f"CREATED {doc['created_at']}"
        )
        info.setObjectName("muted")
        layout.addWidget(info)
        body = QPlainTextEdit(str(doc["body"]))
        body.setReadOnly(True)
        layout.addWidget(body, 1)
        if is_admin_role(self.user["role"]):
            history = QPushButton("VERSION HISTORY")
            history.clicked.connect(
                lambda: self.show_document_history(int(doc["id"]))
            )
            layout.addWidget(history)
        close = QPushButton("CLOSE")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        _exec_dialog(dialog)

    def show_document_history(self, document_id):
        if not is_admin_role(self.user["role"]):
            QMessageBox.warning(self, "Access denied", "Administrator privileges are required.")
            return

        def show_history(rows):
            dialog = QDialog(self)
            dialog.setWindowTitle(f"Document history // #{document_id}")
            dialog.resize(640, 420)
            layout = QVBoxLayout(dialog)
            history = QPlainTextEdit()
            history.setReadOnly(True)
            history.setPlainText(
                "\n".join(
                    f"Version #{row['id']} // {row['changed_at']} // {row['title']}"
                    for row in rows
                ) or "No previous versions."
            )
            layout.addWidget(history, 1)
            close = QPushButton("CLOSE")
            close.clicked.connect(dialog.accept)
            layout.addWidget(close)
            _exec_dialog(dialog)

        self._run(
            lambda: self.db.history(document_id),
            show_history,
            "LOADING DOCUMENT HISTORY",
        )

    def edit_document(self):
        doc_id = self._selected_document_record()
        if doc_id is None:
            return
        self._run(
            lambda: self._get_accessible_document(doc_id),
            self._edit_document_record,
            "LOADING DOCUMENT",
        )

    def _edit_document_record(self, doc):
        if not doc:
            QMessageBox.information(self, "Document", "This document is no longer available.")
            return
        if int(self.user["clearance"]) < int(doc["clearance"]) and not is_admin_role(self.user["role"]):
            QMessageBox.warning(self, "Access denied", "You cannot edit a document above your clearance.")
            return
        self._document_dialog(doc)

    def delete_document(self):
        doc = self._selected_document_record()
        if not doc:
            return
        if QMessageBox.question(self, "Delete document", f"Move '{doc['title']}' to trash?") != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.db.delete_document(int(doc["id"]), int(self.user["id"])),
            lambda _result: self.refresh_documents(),
            "DELETING DOCUMENT",
        )

    def open_document_trash(self):
        if not is_admin_role(self.user["role"]):
            QMessageBox.warning(self, "Access denied", "Administrator privileges are required.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Document trash")
        dialog.resize(780, 500)
        layout = QVBoxLayout(dialog)
        table = self._table(["ID", "TITLE", "TYPE", "DIVISION", "CLEARANCE", "DELETED"])
        layout.addWidget(table, 1)
        buttons = QHBoxLayout()
        refresh = QPushButton("REFRESH")
        restore = QPushButton("RESTORE SELECTED")
        close = QPushButton("CLOSE")
        buttons.addWidget(refresh)
        buttons.addWidget(restore)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        state = {"rows": []}

        def load():
            self._run(
                lambda: (self.db.purge_expired_deleted_documents(), self.db.list_deleted_documents())[1],
                lambda rows: (state.update(rows=rows), self._set_table(
                    table, rows, ["id", "title", "doc_type", "division", "clearance", "deleted_at"]
                )),
                "LOADING TRASH",
            )

        def restore_selected():
            row = table.currentRow()
            if row < 0:
                QMessageBox.information(dialog, "Trash", "Select a document to restore.")
                return
            doc_id = int(table.item(row, 0).text())
            self._run(
                lambda: self.db.restore_document(doc_id, int(self.user["id"])),
                lambda restored: (load(), self.refresh_documents()) if restored else QMessageBox.information(
                    dialog, "Trash", "That document is no longer in the trash."
                ),
                "RESTORING DOCUMENT",
            )

        refresh.clicked.connect(load)
        restore.clicked.connect(restore_selected)
        close.clicked.connect(dialog.accept)
        load()
        _exec_dialog(dialog)

    def manage_templates(self):
        if not is_admin_role(self.user["role"]) and int(self.user["clearance"]) < 4:
            QMessageBox.warning(self, "Access denied", "Template management requires clearance level 4 or higher.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Document templates")
        dialog.resize(600, 460)
        layout = QVBoxLayout(dialog)
        templates = QListWidget()
        layout.addWidget(templates, 1)
        controls = QHBoxLayout()
        create = QPushButton("NEW TEMPLATE")
        edit = QPushButton("EDIT SELECTED")
        delete = QPushButton("DELETE SELECTED")
        controls.addWidget(create)
        controls.addWidget(edit)
        controls.addWidget(delete)
        layout.addLayout(controls)
        state = {"rows": []}

        def load():
            self._run(
                self.db.list_templates,
                lambda rows: self._populate_template_list(templates, state, rows),
                "LOADING TEMPLATES",
            )

        create.clicked.connect(lambda: self._edit_template_dialog(None, load))

        def edit_selected():
            row = templates.currentRow()
            if row >= 0:
                self._edit_template_dialog(state["rows"][row], load)

        def delete_selected():
            row = templates.currentRow()
            if row < 0:
                QMessageBox.information(dialog, "Templates", "Select a template first.")
                return
            template = state["rows"][row]
            if QMessageBox.question(dialog, "Delete template", f"Delete template '{template['name']}'?") != QMessageBox.StandardButton.Yes:
                return
            self._run(
                lambda: self.db.delete_template(template["name"], int(self.user["id"])),
                lambda _result: load(),
                "DELETING TEMPLATE",
            )

        edit.clicked.connect(edit_selected)
        delete.clicked.connect(delete_selected)
        load()
        _exec_dialog(dialog)

    @staticmethod
    def _populate_template_list(widget, state, rows):
        state["rows"] = [_plain(row) for row in rows]
        widget.clear()
        for template in rows:
            widget.addItem(f"{template['name']} // {template['doc_type']}")

    def _edit_template_dialog(self, existing, on_saved):
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit document template" if existing else "Create document template")
        dialog.resize(940, 780)
        root = QVBoxLayout(dialog)
        form = QFormLayout()
        name = QLineEdit(str(existing["name"]) if existing else "")
        kind = QComboBox()
        kind.addItems([*DOC_TYPES, "CUSTOM"])
        if existing:
            kind.setCurrentText(str(existing["doc_type"]))
        form.addRow("Template name", name)
        form.addRow("Category", kind)
        root.addLayout(form)

        fields = [
            _plain(field) for field in (existing.get("fields", []) if existing else [])
            if str(field.get("key", "")).casefold() != "body"
        ]
        field_list = QListWidget()
        pattern = QPlainTextEdit(
            str(existing.get("body_pattern", "")) if existing else
            DEFAULT_TEMPLATE_BODY_PATTERN
        )
        pattern.setPlaceholderText(
            "Write the document body; use FIELD to insert a built-in or template field."
        )
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setPlaceholderText("Sample body preview")

        def display_fields():
            field_list.clear()
            for field in fields:
                required = " // REQUIRED" if field.get("required") else ""
                field_list.addItem(
                    f"{field.get('label', field['key'])}  "
                    f"{{{field['key']}}}  [{field.get('type', 'text')}]{required}"
                )
            preview.setPlainText(self._template_preview(fields, pattern.toPlainText()))

        fields_panel = QWidget()
        fields_layout = QVBoxLayout(fields_panel)
        fields_layout.setContentsMargins(0, 0, 0, 0)
        fields_layout.addWidget(QLabel("TEMPLATE FIELDS"))
        fields_layout.addWidget(field_list, 1)
        field_buttons = QHBoxLayout()
        add_field = QPushButton("ADD FIELD")
        edit_field = QPushButton("EDIT FIELD")
        remove_field = QPushButton("REMOVE FIELD")
        for button in (add_field, edit_field, remove_field):
            field_buttons.addWidget(button)
        fields_layout.addLayout(field_buttons)

        body_panel = QWidget()
        body_layout = QVBoxLayout(body_panel)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_title = QHBoxLayout()
        body_title.addWidget(QLabel("DOCUMENT BODY"))
        insert_field = QPushButton("FIELD")
        body_title.addStretch(1)
        body_title.addWidget(insert_field)
        body_layout.addLayout(body_title)
        body_layout.addWidget(pattern, 1)
        body_layout.addWidget(QLabel("SAMPLE PREVIEW"))
        body_layout.addWidget(preview, 1)

        panes = QSplitter(Qt.Orientation.Horizontal)
        panes.addWidget(fields_panel)
        panes.addWidget(body_panel)
        panes.setStretchFactor(0, 1)
        panes.setStretchFactor(1, 2)
        root.addWidget(panes, 1)

        def add_or_edit_field(index=None):
            original = fields[index] if index is not None else None
            field = self._template_field_dialog(original)
            if field is None:
                return
            duplicate = any(
                row["key"].casefold() == field["key"].casefold()
                for position, row in enumerate(fields) if position != index
            )
            if duplicate:
                QMessageBox.warning(
                    dialog, "Duplicate field",
                    f"A field named '{field['key']}' already exists.",
                )
                return
            if index is None:
                fields.append(field)
            else:
                fields[index] = field
            display_fields()

        add_field.clicked.connect(lambda: add_or_edit_field())
        edit_field.clicked.connect(
            lambda: add_or_edit_field(field_list.currentRow())
            if field_list.currentRow() >= 0 else None
        )

        def remove_selected_field():
            index = field_list.currentRow()
            if index >= 0:
                fields.pop(index)
                display_fields()

        remove_field.clicked.connect(remove_selected_field)
        pattern.textChanged.connect(
            lambda: preview.setPlainText(
                self._template_preview(fields, pattern.toPlainText())
            )
        )

        def insert_field_placeholder():
            options = [("title", "Document title")]
            options.extend(
                (field["key"], field.get("label", field["key"])) for field in fields
            )
            options.extend([
                ("template_name", "Template name"),
                ("created_by", "Created by"),
                ("timestamp", "Current timestamp"),
                ("clearance", "Clearance number"),
                ("clearance_name", "Clearance name"),
            ])
            labels = [f"{label}  {{{key}}}" for key, label in options]
            selected, ok = QInputDialog.getItem(
                dialog, "Insert field", "Choose a field to insert", labels, 0, False
            )
            if not ok:
                return
            key = options[labels.index(selected)][0]
            pattern.insertPlainText("{" + key + "}")

        insert_field.clicked.connect(insert_field_placeholder)
        display_fields()
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.rejected.connect(dialog.reject)
        root.addWidget(buttons)
        def validate_and_accept():
            template_name = name.text().strip()
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", template_name):
                QMessageBox.warning(
                    dialog, "Invalid template name",
                    "Use a name beginning with a letter and containing only letters, numbers, or underscores.",
                )
                return
            if not fields:
                QMessageBox.warning(
                    dialog, "Template fields", "Add at least one template field."
                )
                return
            if not pattern.toPlainText().strip():
                QMessageBox.warning(
                    dialog, "Document body", "The document body cannot be empty."
                )
                return
            unknown_fields = self._unknown_template_fields(
                fields, pattern.toPlainText()
            )
            if unknown_fields:
                QMessageBox.warning(
                    dialog, "Unknown fields",
                    "These fields are not available in this template: "
                    f"{', '.join(unknown_fields)}. Use FIELD to insert an existing field.",
                )
                return
            if sum(field.get("type") == "document_number" for field in fields) > 1:
                QMessageBox.warning(
                    dialog, "Document number",
                    "A template can contain only one document-number field.",
                )
                return
            dialog.accept()

        buttons.accepted.connect(validate_and_accept)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        values = (name.text(), kind.currentText(), fields, pattern.toPlainText())
        self._run(
            lambda: self.db.save_template(
                values[0], values[1], values[2], values[3],
                int(self.user["id"]),
            ),
            lambda _result: on_saved(),
            "SAVING TEMPLATE",
        )

    def _template_field_dialog(self, existing=None):
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit template field" if existing else "Add template field")
        dialog.resize(520, 500)
        form = QFormLayout(dialog)
        key = QLineEdit(str(existing.get("key", "")) if existing else "")
        label = QLineEdit(str(existing.get("label", "")) if existing else "")
        field_type = QComboBox()
        field_type.addItems([
            "text", "multiline", "number", "choice", "document_number",
        ])
        field_type.setCurrentText(
            str(existing.get("type", "text")) if existing else "text"
        )
        options = QPlainTextEdit(
            "\n".join(str(option) for option in existing.get("options", []))
            if existing else ""
        )
        options.setPlaceholderText("One choice per line")
        default = QLineEdit(str(existing.get("default", "")) if existing else "")
        required = QCheckBox("Required")
        required.setChecked(bool(existing.get("required")) if existing else False)
        indent = QComboBox()
        indent.addItems(["0", "2", "4", "8"])
        indent.setCurrentText(str(existing.get("indent", 0)) if existing else "0")
        form.addRow("Field key", key)
        form.addRow("Display label", label)
        form.addRow("Field type", field_type)
        form.addRow("Choice options", options)
        form.addRow("Sample / default value", default)
        form.addRow("Text indentation", indent)
        form.addRow(required)
        options.setVisible(field_type.currentText() == "choice")
        field_type.currentTextChanged.connect(
            lambda value: options.setVisible(value == "choice")
        )
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        form.addRow(buttons)
        buttons.rejected.connect(dialog.reject)
        field_result = {"value": None}

        def save_field():
            key_text = key.text().strip()
            label_text = label.text().strip()
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", key_text) or key_text.casefold() == "body":
                QMessageBox.warning(
                    dialog, "Invalid field key",
                    "Use letters, numbers, and underscores; the key must start with a letter. 'body' is reserved.",
                )
                return
            if not label_text:
                QMessageBox.warning(dialog, "Missing label", "A display label is required.")
                return
            field = {
                **(_plain(existing) if existing else {}),
                "key": key_text,
                "label": label_text,
                "type": field_type.currentText(),
                "required": required.isChecked(),
            }
            default_value = default.text().strip()
            if default_value:
                field["default"] = default_value
            else:
                field.pop("default", None)
            if field_type.currentText() == "choice":
                choices = list(dict.fromkeys(
                    line.strip() for line in options.toPlainText().splitlines()
                    if line.strip()
                ))
                if not choices:
                    QMessageBox.warning(
                        dialog, "Missing choices", "Add at least one choice option."
                    )
                    return
                field["options"] = choices
                if default_value and default_value not in choices:
                    QMessageBox.warning(
                        dialog, "Invalid default",
                        "The default choice must match one of the listed options.",
                    )
                    return
            else:
                field.pop("options", None)
            if field_type.currentText() in ("text", "multiline"):
                field["indent"] = int(indent.currentText())
            else:
                field.pop("indent", None)
            field_result["value"] = field
            dialog.accept()

        buttons.accepted.connect(save_field)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return None
        return field_result["value"]

    @staticmethod
    def _template_preview(fields, pattern):
        samples = {
            "title": "Sample Document Title",
            "division": "GENERAL",
            "clearance": "2",
            "clearance_name": "RESTRICTED",
            "template_name": "SAMPLE_TEMPLATE",
            "created_by": "Sample Author",
            "timestamp": "04/11/2026 03:00 PM",
        }
        for field in fields:
            key = field["key"]
            field_type = field.get("type", "text")
            if field_type == "choice":
                options = field.get("options", [])
                samples[key] = field.get("default") or (
                    options[0] if options else f"[{key}_SAMPLE]"
                )
            elif field_type == "number":
                samples[key] = field.get("default") or "42"
            elif field_type == "document_number":
                samples[key] = field.get("default") or "42"
            elif field_type == "multiline":
                samples[key] = (
                    field.get("default")
                    or f"Sample {field.get('label', key)}\nSecond sample line."
                )
            else:
                samples[key] = field.get("default") or f"Sample {field.get('label', key)}"
            indent = int(field.get("indent", 0) or 0)
            if indent and str(samples[key]):
                samples[key] = textwrap.indent(
                    str(samples[key]), " " * indent,
                    lambda line: bool(line.strip()),
                )

        def replace_placeholder(match):
            key = match.group(1)
            return str(samples.get(key, f"[{key}_MISSING]"))

        return re.sub(r"\{([A-Za-z][A-Za-z0-9_]*)\}", replace_placeholder, pattern)

    @staticmethod
    def _unknown_template_fields(fields, pattern):
        available = TEMPLATE_CONTEXT_FIELDS | {
            str(field.get("key", "")) for field in fields
        }
        referenced = set(re.findall(r"\{([A-Za-z][A-Za-z0-9_]*)\}", pattern))
        return sorted(referenced - available)

    def create_from_template(self):
        self._run(self.db.list_templates, self._choose_document_template, "LOADING TEMPLATES")

    def _choose_document_template(self, templates):
        if not templates:
            QMessageBox.information(self, "Templates", "No document templates are available.")
            return
        labels = [f"{row['name']} // {row['doc_type']}" for row in templates]
        selected, ok = QInputDialog.getItem(self, "New from template", "Template", labels, 0, False)
        if not ok:
            return
        template = _plain(templates[labels.index(selected)])
        self._template_document_dialog(template)

    def _template_document_dialog(self, template):
        doc_type = template["doc_type"] if template["doc_type"] in DOC_TYPES else "GENERAL"
        dialog = QDialog(self)
        dialog.setWindowTitle(f"New document // {template['name']}")
        dialog.resize(760, 720)
        form = QFormLayout(dialog)
        title = QLineEdit()
        division = QComboBox()
        if doc_type == "PERSONNEL":
            allowed_divisions = (
                list(DIVISIONS) if is_admin_role(self.user["role"])
                else ([self.user["division"]] if self.user.get("division") in DIVISIONS else [])
            )
            if not allowed_divisions:
                QMessageBox.warning(
                    self, "Personnel document",
                    "Assign this account to a division before creating personnel records.",
                )
                return
        else:
            allowed_divisions = ["GENERAL", *DIVISIONS] if is_admin_role(self.user["role"]) else [
                "GENERAL", *([self.user["division"]] if self.user.get("division") in DIVISIONS else [])
            ]
        division.addItems(allowed_divisions)
        default_division = self.user.get("division")
        if default_division in allowed_divisions:
            division.setCurrentText(default_division)
        clearance = QSpinBox()
        clearance.setRange(1, int(self.user["clearance"]))
        clearance.setValue(min(3, int(self.user["clearance"])))
        form.addRow("Document title", title)
        form.addRow("Division", division)
        form.addRow("Clearance", clearance)
        timestamp = QLineEdit(datetime.now().astimezone().isoformat(timespec="seconds"))
        timestamp.setPlaceholderText("ISO-8601 timestamp")
        form.addRow("Timestamp", timestamp)
        fields = {}
        for field in template["fields"]:
            key = str(field.get("key", "")).strip()
            if not key or key in {"title", "division", "clearance", "body", "created_by", "timestamp"}:
                continue
            field_type = field.get("type", "text")
            if field_type == "document_number":
                widget = QSpinBox()
                required = bool(field.get("required"))
                widget.setRange(1 if required else 0, 2147483647)
                try:
                    default = int(field.get("default", 1 if required else 0))
                except (TypeError, ValueError):
                    default = 1 if required else 0
                widget.setValue(max(1, default) if required else max(0, default))
            elif field_type == "choice":
                widget = QComboBox()
                widget.addItems([str(item) for item in field.get("options", [])])
                if field.get("default"):
                    widget.setCurrentText(str(field["default"]))
            elif field_type == "multiline":
                widget = QPlainTextEdit()
                widget.setPlainText(str(field.get("default", "")))
            elif field_type == "number":
                widget = QSpinBox()
                widget.setRange(0, 1000000000)
                try:
                    widget.setValue(int(field.get("default", 0)))
                except (TypeError, ValueError):
                    widget.setValue(0)
            else:
                widget = QLineEdit(str(field.get("default", "")))
            fields[key] = (field, widget)
            form.addRow(str(field.get("label") or key), widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        values = {
            "title": title.text().strip(),
            "division": division.currentText(),
            "clearance": clearance.value(),
            "clearance_name": CLEARANCES[clearance.value()],
            "created_by": self.user["display_name"],
            "timestamp": timestamp.text().strip(),
            "template_name": template["name"],
        }
        for key, (field, widget) in fields.items():
            value = widget.value() if isinstance(widget, QSpinBox) else (
                widget.currentText() if isinstance(widget, QComboBox) else (
                    widget.toPlainText() if isinstance(widget, QPlainTextEdit) else widget.text()
                )
            )
            if field.get("required") and not str(value).strip():
                QMessageBox.warning(self, "Required field", f"{field.get('label') or key} is required.")
                return
            values[key] = value
            indent = int(field.get("indent", 0) or 0)
            if indent and str(value):
                values[key] = textwrap.indent(
                    str(value), " " * indent,
                    lambda line: bool(line.strip()),
                )
        try:
            body = render_template_body(template["body_pattern"], values)
        except KeyError as exc:
            QMessageBox.warning(self, "Template body error",
                                f"The template uses a field it doesn't have: {exc}. Ask its author to fix it.")
            return
        number_field = next(
            (field for field in template["fields"] if field.get("type") == "document_number"),
            None,
        )
        document_number = values.get(number_field["key"]) if number_field else None

        def create_templated_document():
            actor_id = int(self.user["id"])
            with self.db.connect() as con:
                document_id = self.db.create_document(
                    values["title"], doc_type, values["division"],
                    values["clearance"], body, actor_id,
                    template_name=template["name"],
                    template_number=document_number or None,
                    created_at=values["timestamp"],
                    connection=con,
                )
                if doc_type == "EXPERIMENT":
                    self.db.add_experiment(
                        document_id,
                        values.get("project_name", values.get("project", template["name"])),
                        values.get("report_number", values.get("report_no", "")),
                        values.get("subject", ""),
                        values.get("ability_classification", values.get("ability", "")),
                        str(values.get("experiment_status", values.get("status", "PLANNED"))).upper(),
                        actor_id, connection=con,
                    )
                elif doc_type == "MISSION":
                    self.db.add_mission(
                        document_id,
                        values.get("mission_code", template["name"]),
                        str(values.get("mission_status", values.get("status", "PLANNED"))).upper(),
                        int(values.get("allocation", 0) or 0),
                        actor_id, connection=con,
                    )
                elif doc_type == "REPORT":
                    self.db.add_report(
                        document_id,
                        values.get("report_number", values.get("report_no", "")),
                        values.get("operator_name", values.get("operator", self.user["display_name"])),
                        values.get("subject", ""),
                        str(values.get("report_status", values.get("status", "DRAFT"))).upper(),
                        actor_id, connection=con,
                    )
            return document_id

        self._run(
            create_templated_document,
            lambda _result: self.refresh_documents(),
            "CREATING DOCUMENT FROM TEMPLATE",
        )

    def refresh_users(self):
        self._run(
            self.db.list_users,
            lambda rows: self._set_table(
                self.users_table, rows,
                ["id", "username", "display_name", "rank", "credit_grade", "division", "clearance", "role", "active"],
                "user",
            ),
            "LOADING USERS",
        )

    def refresh_resources(self):
        user_id = int(self.user["id"])
        # The GM also sees deactivated items so they can be edited back on.
        include_inactive = is_admin_role(self.user["role"])

        def load():
            # 12.x: why an item is locked / over budget comes from the logic (the phone shows the same).
            offer = self.operations.arsenal_offer(user_id, include_inactive=include_inactive)
            return (
                self.operations.economy_balances(user_id),
                offer,
                self.operations.user_loadout(user_id),
                self.operations.standard_loadout(user_id),
                offer["tier_grades"],
                self.operations.arsenal_limits_for(user_id),
                self._own_fichas(user_id),
            )

        self._run(load, self._show_resources, "LOADING RESOURCES")

    def _own_fichas(self, user_id):
        """The viewer's own fichas (★ first), for BUY FOR."""
        try:
            return self.inventory.my_fichas(user_id, own_only=True)
        except (ValueError, PermissionError):
            return []

    @staticmethod
    def _price_text(resources, data):
        parts = [f"R {int(resources)}"] if int(resources or 0) else []
        parts += [f"D {int(data)}"] if int(data or 0) else []
        return " · ".join(parts) or "FREE"

    def _show_resources(self, result):
        balance, offer, loadout, preset = result[:4]
        balance = _plain(balance)
        tier_grades = result[4] if len(result) > 4 else {}
        limits = result[5] if len(result) > 5 else {"caps": {}, "used": {}}
        fichas = result[6] if len(result) > 6 else []
        own_grade = str(balance.get("credit_grade") or "RECRUTA").upper()
        have_r, have_d = int(balance.get("resources_balance") or 0), int(balance.get("data_balance") or 0)
        self.economy_status.setTextFormat(Qt.TextFormat.RichText)
        self.economy_status.setText(
            f"CREDIT GRADE: <b>{html.escape(str(balance['credit_grade']))}</b>&nbsp;&nbsp;&nbsp;"
            + money_html(have_r, have_d, words=True, size=15)
        )
        self._rows["arsenal"] = None
        self.arsenal_list.clear()
        admin = is_admin_role(self.user["role"])
        if not isinstance(offer, dict):
            # (plain arsenal rows, e.g. from a test: the logic still decides the locks)
            offer = self.operations._arsenal_offer_for(
                offer, own_grade, have_r, have_d, tier_grades, limits["caps"], limits["used"], admin)
        self._arsenal_records = {}
        for item in offer["items"]:
            item_id = int(item["id"])
            self._arsenal_records[item_id] = item
            category = str(item.get("category") or "UTILIDADES").upper()
            active = bool(item.get("active", True))
            tier = int(item.get("tier") or 1)
            # Items you can't get right now stay listed but dimmed, with why
            # (arsenal_offer: 10.24 money doesn't lock an item, the cart is free; BUY checks the total).
            required, locked = item["required_grade"], item["locked"]
            durability = int(item.get("durability_ops") or 0)
            uses = int(item.get("uses") or 0)
            details = "  ·  ".join([
                f"{category}",
                f"GRADE {required}",
                f"LASTS {durability} OPERATION{'S' if durability != 1 else ''}" if durability else "PERMANENT",
                *([f"{uses} USE{'S' if uses != 1 else ''}"] if uses else []),
                *([f"YOU HAVE {item['tier_used']}/{item['tier_cap']} OF TIER {ROMAN.get(tier, tier)}"]
                  if item["tier_cap"] is not None else []),
                *([] if active else ["INACTIVE"]),
                *([f"LOCKED: {locked}"] if locked else []),
                *(["MORE THAN YOU HAVE"] if item["over_budget"] else []),
            ])
            # (what it does and the NEW badge come from the logic: the phone shows the same)
            effect = item["effect"]
            title = str(item.get("name", "Unnamed item"))
            if item["is_new"]:
                title = f"★ NEW  ·  {title}"
            self._add_economy_list_item(
                self.arsenal_list, item_id, title,
                details, "ADD", self.acquire_item,
                description=str(item.get("description") or ""),
                accent=ARSENAL_CATEGORY_COLORS.get(category),
                enabled=active and not locked,
                extra_actions=(("EDIT", self.edit_arsenal_item),) if admin else (),
                icon=arsenal_icon(icon_for(item), ARSENAL_CATEGORY_COLORS.get(category, GREEN), 40, not active),
                dimmed=bool(locked),
                badge=(ROMAN.get(tier, str(tier)), TIER_COLORS.get(tier, GREEN)),
                price=money_html(item.get("resource_cost"), item.get("data_cost"), size=13),
                effect=effect,
            )
            entry = self.arsenal_list.item(self.arsenal_list.count() - 1)
            entry.setData(Qt.ItemDataRole.UserRole + 1, category)
            entry.setData(Qt.ItemDataRole.UserRole + 2, tier)
            entry.setData(Qt.ItemDataRole.UserRole + 3, str(item.get("item_kind") or ""))
            entry.setToolTip(str(item.get("description", "")))
        self._apply_arsenal_filter()
        self._rows["loadout"] = None
        self.loadout_list.clear()
        # line prices, TOTAL and NOT ENOUGH come from the logic (the phone shows the same)
        summary = self.operations.cart_summary([_plain(row) for row in loadout], have_r, have_d)
        cart = summary["rows"]
        for item in cart:
            category = str(item.get("category") or "UTILIDADES").upper()
            tier = int(item.get("tier") or 1)
            quantity = int(item.get("quantity") or 0)
            durability = int(item.get("durability_ops") or 0)
            self._add_economy_list_item(
                self.loadout_list,
                int(item["id"]),
                str(item.get("name", "Unnamed item")) + (f"  ×{quantity}" if quantity > 1 else ""),
                f"{category}  ·  {self._price_text(item.get('resource_cost'), item.get('data_cost'))} EACH"
                + (f"  ·  LASTS {durability} OPERATION{'S' if durability != 1 else ''}" if durability
                   else "  ·  PERMANENT")
                + ("" if item.get("active", 1) else "  ·  NO LONGER SOLD"),
                "−",
                self.release_item,
                accent=ARSENAL_CATEGORY_COLORS.get(category),
                icon=arsenal_icon(icon_for(item), ARSENAL_CATEGORY_COLORS.get(category, GREEN), 32),
                extra_actions=(("+", self.acquire_item),),
                badge=(ROMAN.get(tier, str(tier)), TIER_COLORS.get(tier, GREEN)),
                price=money_html(item["line_resources"], item["line_data"], size=13),
            )
        total_r, total_d = summary["total"]["resources"], summary["total"]["data"]
        short = summary["short"]
        self.cart_total_label.setTextFormat(Qt.TextFormat.RichText)
        if cart:
            self.cart_total_label.setText(
                "TOTAL&nbsp; " + money_html(total_r, total_d, words=True, size=14)
                + f"&nbsp;&nbsp; <span style='font-weight:normal'>you have <span style='color:{RES_COLOR}'>"
                  f"{have_r}</span> · <span style='color:{DATA_COLOR}'>{have_d}</span></span>"
                + ("<br><span style='color:#ff6b6b'>NOT ENOUGH: remove something before BUY</span>"
                   if short else ""))
        else:
            self.cart_total_label.setText("THE CART IS EMPTY: ADD items from the arsenal.")
        self.cart_total_label.setStyleSheet("font-weight: bold; font-size: 13px; padding: 4px 0;")
        self.buy_cart_button.setEnabled(bool(cart) and not short)
        self.empty_cart_button.setEnabled(bool(cart))
        self.buy_cart_button.setText(f"BUY ({self._price_text(total_r, total_d)})" if cart else "BUY")
        wanted = self.buy_for.currentData()
        self.buy_for.blockSignals(True)
        self.buy_for.clear()
        for ficha in fichas:
            self.buy_for.addItem(("★ " if ficha.get("main") else "") + f"{ficha['name']}'s INVENTÁRIO", ficha["id"])
        self.buy_for.addItem("MY STORAGE", 0)
        index = self.buy_for.findData(wanted) if wanted is not None else -1
        self.buy_for.setCurrentIndex(max(0, index))
        self.buy_for.blockSignals(False)
        caps, used = limits["caps"], limits["used"]
        slots = "  ·  ".join(
            f"{_branch(tier)}: {used.get(tier, 0)}/{caps[tier]}"
            for tier in sorted(caps) if caps[tier] or used.get(tier)
        )
        standard = [_plain(row) for row in preset]
        if standard:
            std_r, std_d = self.operations.cart_total(standard)
            count = sum(int(row.get("quantity") or 0) for row in standard)
            status = (f"STANDARD LOADOUT: {count} ITEM(S) · " + money_html(std_r, std_d) + " FOR ALL OF IT: "
                      + html.escape(", ".join(f"{row['name']}" + (f" ×{row['quantity']}" if int(row['quantity']) > 1
                                                                   else "") for row in standard)))
        else:
            status = "NO STANDARD LOADOUT SAVED"
        self.standard_loadout_status.setTextFormat(Qt.TextFormat.RichText)
        self.standard_loadout_status.setText(
            status
            + (f"<br>YOU CARRY + CART, BY TIER ({own_grade}): {slots}" if caps and not admin
               else ("<br>NO TIER LIMITS FOR " + own_grade if not admin else ""))
        )
        self._fit_economy_rows(self.arsenal_list)
        self._fit_economy_rows(self.loadout_list)
        self._apply_crt_text_chroma(self._crt_text_chroma_amount())

    # ------------------------------------------------------------ 10.24: STORAGE
    def refresh_storage(self):
        if not hasattr(self, "storage_lists"):
            return
        user_id = int(self.user["id"])
        wanted = self.storage_ficha.currentData()

        def load():
            fichas = self.inventory.my_fichas(user_id)
            pick = wanted if any(ficha["id"] == wanted for ficha in fichas) else (fichas[0]["id"] if fichas else None)
            inventory = self.inventory.inventory(pick, user_id) if pick is not None else None
            return fichas, pick, inventory, self.inventory.storage(user_id)

        self._run(load, self._show_storage, "LOADING THE STORAGE")

    def _storage_ficha_changed(self):
        if getattr(self, "_storage_filling", False):
            return
        self.refresh_storage()

    def _show_storage(self, result):
        fichas, pick, inventory, storage = result
        self._storage_filling = True
        self.storage_ficha.clear()
        for ficha in fichas:
            self.storage_ficha.addItem(("★ " if ficha.get("main") else "") + ficha["name"], ficha["id"])
        if pick is not None:
            self.storage_ficha.setCurrentIndex(max(0, self.storage_ficha.findData(pick)))
        self._storage_filling = False
        name = inventory["sheet_name"] if inventory else ""
        if self.storage_inventory_title is not None:
            self.storage_inventory_title.setText(f"IN {name.upper()}'S INVENTÁRIO" if name
                                                 else "NO FICHA LINKED (PREFERENCES > LINK DISCORD)")
        self._storage_rows = {}
        lists = self.storage_lists
        for listing in lists.values():
            listing.clear()
        for item in (inventory or {}).get("items", []):
            self._storage_rows[("inventory", item["id"])] = item
            self._add_economy_list_item(
                lists["inventory"], item["id"], self._storage_title(item), self._storage_details(item),
                "MINE", lambda row_id: self.store_item(row_id, False),
                extra_actions=(("SHARED", lambda row_id: self.store_item(row_id, True)),),
            )
        for key in ("mine", "shared"):
            for item in storage[key]:
                self._storage_rows[(key, item["id"])] = item
                details = self._storage_details(item) + (
                    f"  |  FROM {item['added_by']}" if key == "shared" and item.get("added_by") else "")
                self._add_economy_list_item(
                    lists[key], item["id"], self._storage_title(item), details,
                    "TAKE ▸", lambda storage_id, where=key: self.take_from_storage(storage_id, where),
                    enabled=pick is not None,
                )
        for key, listing in lists.items():
            if not listing.count():
                listing.addItem({"inventory": "(nothing in the inventory)", "mine": "(empty: MINE puts an item here)",
                                 "shared": "(empty: anyone can SHARE an item)"}[key])
            self._fit_economy_rows(listing)
        self._apply_crt_text_chroma(self._crt_text_chroma_amount())

    @staticmethod
    def _storage_title(item):
        return f"{item['name']}" + (f"  ×{item['quantity']}" if int(item.get("quantity") or 1) > 1 else "") + (
            "  (equipped)" if item.get("equipped") else "")

    @staticmethod
    def _storage_details(item):
        parts = [str(item.get("kind_label") or item.get("kind") or "")]
        if item.get("life"):
            parts.append(item["life"])
        load = (item.get("state") or {}).get("carga") if isinstance(item.get("state"), dict) else ""
        if load:
            parts.append(f"loaded: {load}")
        return "  |  ".join(part for part in parts if part)

    def _storage_quantity(self, item, verb):
        quantity = int(item.get("quantity") or 1)
        if quantity <= 1:
            return 1
        value, ok = QInputDialog.getInt(self, "STORAGE", f"How many {item['name']} to {verb}?",
                                        quantity, 1, quantity)
        return value if ok else 0

    def store_item(self, row_id, shared):
        item = getattr(self, "_storage_rows", {}).get(("inventory", row_id))
        if item is None:
            return
        quantity = self._storage_quantity(item, "put in the shared storage" if shared else "put in your storage")
        if not quantity:
            return
        user_id = int(self.user["id"])
        self._run(lambda: self.inventory.store_item(row_id, quantity, user_id, shared),
                  lambda text: (self.app_status_bar.showMessage(f"{text}", 7000), self.refresh_storage()),
                  "PUTTING IT AWAY")

    def take_from_storage(self, storage_id, where):
        item = getattr(self, "_storage_rows", {}).get((where, storage_id))
        sheet_id = self.storage_ficha.currentData()
        if item is None or sheet_id is None:
            return
        quantity = self._storage_quantity(item, "take")
        if not quantity:
            return
        user_id = int(self.user["id"])
        self._run(lambda: self.inventory.take_from_storage(storage_id, sheet_id, quantity, user_id),
                  lambda text: (self.app_status_bar.showMessage(f"{text}", 7000), self.refresh_storage()),
                  "TAKING IT OUT")

    @staticmethod
    def _is_new_item(created_at, days=7):
        """Items the GM added in the last week get a NEW badge (the rule lives in the logic)."""
        return OperationService.is_new_arsenal_item(created_at, days=days)

    @staticmethod
    def _fit_economy_rows(list_widget):
        """Size each row for the list's real width so wrapped text isn't cut."""
        width = max(120, list_widget.viewport().width() - 4)
        # The item style adds padding + a border around each row widget.
        chrome = 10
        for index in range(list_widget.count()):
            entry = list_widget.item(index)
            row = list_widget.itemWidget(entry)
            if row is None:
                continue
            inner = width - chrome
            height = row.heightForWidth(inner) if row.hasHeightForWidth() else -1
            entry.setSizeHint(QSize(width, max(height, row.minimumSizeHint().height()) + chrome))

    def _set_arsenal_filter(self, category):
        self._arsenal_filter = category
        for key, chip in self.arsenal_filter_buttons.items():
            chip.setChecked(key == category)
        self._apply_arsenal_filter()

    def _set_arsenal_tier(self, tier):
        self._arsenal_tier = int(tier)
        for key, chip in self.arsenal_tier_buttons.items():
            chip.setChecked(key == self._arsenal_tier)
        self._apply_arsenal_filter()

    def _set_arsenal_type(self, kind):
        self._arsenal_type = kind
        for key, chip in self.arsenal_type_buttons.items():
            chip.setChecked(key == kind)
        self._apply_arsenal_filter()

    def _apply_arsenal_filter(self):
        wanted = getattr(self, "_arsenal_filter", "ALL")
        tier = getattr(self, "_arsenal_tier", 0)
        kind = getattr(self, "_arsenal_type", "ALL")
        for index in range(self.arsenal_list.count()):
            entry = self.arsenal_list.item(index)
            if tier and entry.data(Qt.ItemDataRole.UserRole + 2) != tier:
                entry.setHidden(True)
                continue
            if kind != "ALL" and entry.data(Qt.ItemDataRole.UserRole + 3) != kind:
                entry.setHidden(True)
                continue
            category = entry.data(Qt.ItemDataRole.UserRole + 1)
            entry.setHidden(wanted != "ALL" and category != wanted)

    def edit_arsenal_item(self, item_id=None, on_saved=None):
        """Create (item_id None) or edit an arsenal item; GM only."""
        if not is_admin_role(self.user["role"]):
            return
        existing = None
        if item_id is not None:
            existing = getattr(self, "_arsenal_records", {}).get(int(item_id))
            if existing is None:
                self._run(
                    lambda: next(
                        (_plain(row) for row in self.operations.arsenal_items(include_inactive=True)
                         if int(row["id"]) == int(item_id)), None,
                    ),
                    lambda row: self._arsenal_item_form(row, on_saved) if row else None,
                    "LOADING ARSENAL ITEM",
                )
                return
        self._arsenal_item_form(existing, on_saved)

    def _arsenal_item_form(self, existing, on_saved=None, catalog=None):
        if catalog is None and getattr(self, "inventory", None) is not None:
            actor = int(self.user["id"])
            self._run(lambda: self.inventory.item_types(actor, include_inactive=False),
                      lambda types: self._arsenal_item_form(existing, on_saved, list(types or [])),
                      "LOADING ITEMS")
            return
        existing = dict(existing or {})
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit arsenal item" if existing else "New arsenal item")
        dialog.resize(520, 480)
        form = QFormLayout(dialog)
        name = QLineEdit(str(existing.get("name", "")))
        description = QPlainTextEdit(str(existing.get("description", "")))
        category = QComboBox()
        for key, color in ARSENAL_CATEGORY_COLORS.items():
            category.addItem(key, key)
            category.setItemData(category.count() - 1, QColor(color), Qt.ItemDataRole.ForegroundRole)
        category.setCurrentIndex(max(0, category.findData(str(existing.get("category") or "UTILIDADES").upper())))
        branch = QComboBox()
        for tier in range(1, 6):
            branch.addItem(_branch(tier), tier)
        branch.setCurrentIndex(max(0, branch.findData(int(existing.get("tier", 1) or 1))))
        resources = QSpinBox()
        resources.setRange(0, 1000000000)
        resources.setValue(int(existing.get("resource_cost", 0) or 0))
        data = QSpinBox()
        data.setRange(0, 1000000000)
        data.setValue(int(existing.get("data_cost", 0) or 0))
        active = QCheckBox("Available to operators")
        active.setChecked(bool(int(existing.get("active", 1) or 0)) if existing else True)
        durability = QSpinBox()
        durability.setRange(0, 99)
        durability.setSpecialValueText("forever")
        durability.setSuffix(" operation(s)")
        durability.setValue(int(existing.get("durability_ops", 0) or 0))
        durability.setToolTip("How many operations the item lasts after it is acquired (0 = forever).")
        uses = QSpinBox()                                  # 10.23: in the ficha's INVENTÁRIO
        uses.setRange(0, 99)
        uses.setSpecialValueText("no limit")
        uses.setSuffix(" use(s)")
        uses.setValue(int(existing.get("uses", 0) or 0))
        uses.setToolTip("Uses of each copy once it is in a ficha's INVENTÁRIO: a USE, or its attack in a "
                        "battle. The last one spends the copy (it leaves the loadout).")
        becomes = QComboBox()
        becomes.addItem("— an APETRECHO made for it (no attack / bonus) —", None)
        for item in catalog or []:
            becomes.addItem(f"{item['name']}  ·  {item['text']}"[:90], item["id"])
        becomes.setCurrentIndex(max(0, becomes.findData(existing.get("item_type_id"))))
        becomes.setToolTip("What it is in the ficha's INVENTÁRIO: an ITEM CATALOG item gives its attack and "
                           "bonuses (a weapon, armour...)")
        icon = QComboBox()
        for key, label in ICON_CHOICES:
            icon.addItem(label, key)
        icon.setCurrentIndex(max(0, icon.findData(str(existing.get("icon") or ""))))
        preview = QLabel()

        def update_preview(*_args):
            key = icon.currentData() or auto_icon(name.text())
            color = ARSENAL_CATEGORY_COLORS.get(category.currentData(), GREEN)
            preview.setPixmap(arsenal_icon(key, color, 48))

        for signal in (icon.currentIndexChanged, category.currentIndexChanged, name.textChanged):
            signal.connect(update_preview)
        update_preview()
        icon_row = QHBoxLayout()
        icon_row.addWidget(preview)
        icon_row.addWidget(icon, 1)
        suggested = QLabel()
        suggested.setObjectName("muted")
        use_suggested = QPushButton("USE")
        use_suggested.setToolTip("Fill the costs with the suggested price")

        def suggestion():
            return suggested_arsenal_price(int(branch.currentData() or 1), durability.value())

        def update_suggestion(*_args):
            res, dat = suggestion()
            suggested.setText(f"{res} RESOURCES" + (f" + {dat} DATA (permanent)" if dat else ""))

        def apply_suggestion():
            res, dat = suggestion()
            resources.setValue(res)
            data.setValue(dat)

        use_suggested.clicked.connect(apply_suggestion)
        branch.currentIndexChanged.connect(update_suggestion)
        durability.valueChanged.connect(update_suggestion)
        update_suggestion()
        if not existing:
            apply_suggestion()
        suggested_row = QHBoxLayout()
        suggested_row.addWidget(suggested, 1)
        suggested_row.addWidget(use_suggested)
        for label, widget in (
            ("Name", name), ("Category", category), ("Branch", branch),
            ("Description", description), ("Lasts", durability), ("Uses", uses), ("In the inventory", becomes),
            ("Resource cost", resources),
            ("Data cost", data), ("Active", active),
        ):
            form.addRow(label, widget)
        form.addRow("Suggested price", suggested_row)
        form.addRow("Icon", icon_row)
        note = QLabel("The credit grade needed comes from the branch (CATALOG / ACCESS RULES). "
                      "Suggested price: the branch sets the base, lasting longer costs more, "
                      "and a permanent item also costs DATA.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        item_id = int(existing["id"]) if existing.get("id") is not None else None
        values = (
            name.text(), description.toPlainText(), int(branch.currentData()),
            active.isChecked(), resources.value(), data.value(), category.currentData(),
            icon.currentData() or "", durability.value(), uses.value(), becomes.currentData(),
        )
        self._run(
            lambda: self.operations.save_arsenal_item(
                values[0], values[1], values[2], "", values[3], values[4], values[5],
                2147483647, int(self.user["id"]), item_id=item_id, category=values[6],
                icon=values[7], durability_ops=values[8], uses=values[9], item_type_id=values[10],
            ),
            lambda _result: (self.refresh_resources(), on_saved and on_saved()),
            "SAVING ARSENAL ITEM",
        )

    def acquire_item(self, item_id=None):
        """ADD one to the cart (free)."""
        item_id = item_id if item_id is not None else self._rows.get("arsenal")
        if item_id is None:
            QMessageBox.information(self, "Arsenal", "Select an active item first.")
            return
        self._run(
            lambda: self.operations.acquire_arsenal_item(int(self.user["id"]), int(item_id)),
            lambda _result: self.refresh_resources(),
            "ADDING TO THE CART",
        )

    def release_item(self, item_id=None):
        """REMOVE one from the cart (free: nothing was paid, no question asked)."""
        item_id = item_id if item_id is not None else self._rows.get("loadout")
        if item_id is None:
            QMessageBox.information(self, "Cart", "Select a cart item first.")
            return
        self._run(
            lambda: self.operations.release_arsenal_item(int(self.user["id"]), int(item_id)),
            lambda _result: self.refresh_resources(),
            "UPDATING THE CART",
        )

    def empty_cart(self):
        user_id = int(self.user["id"])
        self._run(lambda: self.operations.clear_cart(user_id), lambda _result: self.refresh_resources(),
                  "EMPTYING THE CART")

    def buy_cart(self):
        """BUY: pay the cart's total; the items go into the ficha picked in BUY FOR."""
        user_id = int(self.user["id"])
        sheet_id = self.buy_for.currentData()
        where = self.buy_for.currentText() or "your STORAGE"
        if QMessageBox.question(
            self, "Buy",
            f"{self.buy_cart_button.text().replace('BUY ', 'Pay ')} and put everything in {where}?\n\n"
            "The cart empties.",
        ) != QMessageBox.StandardButton.Yes:
            return

        def done(result):
            self.app_status_bar.showMessage(
                f"BOUGHT ({self._price_text(result['resources'], result['data'])}) → {result['where']}: "
                + ", ".join(result["items"]), 9000)
            self.refresh_resources()

        self._run(lambda: self.operations.buy_cart(user_id, sheet_id), done, "BUYING")

    def save_standard_loadout(self):
        user_id = int(self.user["id"])
        self._run(
            lambda: self.operations.save_standard_loadout(user_id),
            lambda count: (self.refresh_resources(), self.app_status_bar.showMessage(
                f"STANDARD LOADOUT SAVED // {count} ITEM TYPE(S)", 6000)),
            "SAVING STANDARD LOADOUT",
        )

    def apply_standard_loadout(self):
        user_id = int(self.user["id"])

        def done(result):
            self.refresh_resources()
            text = (f"STANDARD LOADOUT IN THE CART: {result['added']} ITEM(S)" if result["added"]
                    else "NOTHING MISSING FROM THE STANDARD LOADOUT")
            if result.get("owned"):
                text += f" ({result['owned']} carried or in the cart already)"
            if result.get("skipped"):
                text += " // LEFT OUT: " + result["skipped"][0]
            self.app_status_bar.showMessage(text + ". BUY pays for it.", 9000)

        self._run(lambda: self.operations.apply_standard_loadout(user_id), done, "FILLING THE CART")

    def admin_adjust_economy(self):
        if not is_admin_role(self.user["role"]):
            return
        self._run(self.operations.economy_balances, self._choose_economy_adjustment, "LOADING OPERATORS")

    def _choose_economy_adjustment(self, users):
        if not users:
            QMessageBox.information(self, "Economy", "No active operators are available.")
            return
        labels = [f"{row['display_name']} ({row['username']})" for row in users]
        selected, ok = QInputDialog.getItem(self, "Adjust balance", "Operator", labels, 0, False)
        if not ok:
            return
        target = users[labels.index(selected)]
        currency, ok = QInputDialog.getItem(
            self, "Adjust balance", "Currency", ["RESOURCES", "DATA"], 0, False
        )
        if not ok:
            return
        amount, ok = QInputDialog.getInt(
            self, "Adjust balance", "Signed amount (negative to subtract)", 1, -1000000, 1000000
        )
        if not ok:
            return
        reason, ok = QInputDialog.getText(self, "Adjust balance", "Reason")
        if not ok:
            return
        self._run(
            lambda: self.operations.adjust_economy(
                int(target["id"]), currency, amount, reason, int(self.user["id"])
            ),
            lambda _balance: self.refresh_resources(),
            "UPDATING BALANCE",
        )

    def refresh_notifications(self, quiet=False):
        user_id = int(self.user["id"])
        def load():
            rows = self.operations.notifications(user_id)
            self._absorb_pictures({int(row["actor_id"]) for row in rows if row["actor_id"] is not None})
            return rows, self.operations.unread_notification_count(user_id)

        return self._run(
            load,
            self._show_notifications,
            "LOADING NOTIFICATIONS",
            quiet=quiet,
        )

    @staticmethod
    def _notification_time(value):
        value = str(value or "")
        try:
            return to_local(datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )).strftime("%b %d, %Y  %I:%M %p")
        except ValueError:
            return value or "Time unavailable"

    def _show_notifications(self, result):
        rows, unread = result
        self._notification_rows = [_plain(row) for row in rows]
        self._notification_unread = int(unread or 0)
        self._fill_notification_list()
        self._maybe_message_toast()
        self.nav.item(6).setText(f"NOTIFICATIONS ({unread})" if unread else "NOTIFICATIONS")
        self.overview_notifications_button.setText(
            f"OPEN NOTIFICATIONS // {unread} UNREAD" if unread
            else "OPEN NOTIFICATIONS"
        )
        self.overview_notifications.clear()
        if not rows:
            empty = QListWidgetItem("You're all caught up. New alerts will appear here.")
            empty.setData(ROLE_HEADER, empty.text())
            self.overview_notifications.addItem(empty)
        for notification in self._notification_rows[:5]:
            status = "NEW" if not notification.get("read_at") else "READ"
            category = str(notification.get("category", "SYSTEM")).upper()
            body = str(notification.get("body", "")).strip()
            item = QListWidgetItem(
                f"{status}  |  {category}  |  "
                f"{notification.get('title', 'Notification')}\n"
                f"{self._notification_time(notification.get('created_at'))}"
                + (f"  |  {body}" if body else "")
            )
            item.setData(ROLE_NOTIFICATION, notification)      # drawn as the same card
            self.overview_notifications.addItem(item)
        self._apply_crt_text_chroma(self._crt_text_chroma_amount())

    def _fill_notification_list(self):
        """Cards grouped by day (TODAY / YESTERDAY / THIS WEEK / EARLIER)."""
        rows = list(getattr(self, "_notification_rows", []))
        unread_rows = [note for note in rows if not note.get("read_at")]
        buttons = getattr(self, "notification_filter_buttons", {})
        if buttons:
            buttons["ALL"].setText(f"ALL ({len(rows)})")
            buttons["UNREAD"].setText(f"UNREAD ({len(unread_rows)})")
        shown = unread_rows if self._notification_filter == "UNREAD" else rows
        previous = self._rows.get("notification")
        self.notification_list.blockSignals(True)
        self.notification_list.clear()
        selected_row = first_row = -1
        group = None
        for notification in shown:
            day = day_group(notification.get("created_at"))
            if day != group:
                group = day
                header = QListWidgetItem(day)
                header.setData(ROLE_HEADER, day)
                header.setFlags(Qt.ItemFlag.NoItemFlags)
                self.notification_list.addItem(header)
            category = str(notification.get("category", "SYSTEM")).upper()
            status = "NEW" if not notification.get("read_at") else "READ"
            title = str(notification.get("title", "Notification"))
            body = str(notification.get("body", "")).strip()
            preview = " ".join(body.split())
            if len(preview) > 100:
                preview = preview[:97].rstrip() + "..."
            # Plain text kept on the item (screen readers, copy, tests); the
            # delegate draws the card.
            item = QListWidgetItem("\n".join(
                [title, f"{status}  |  {category}", self._notification_time(notification.get("created_at"))]
                + ([preview] if preview else [])))
            item.setToolTip(_text_tip(body or title))
            item.setData(ROLE_NOTIFICATION, notification)
            self.notification_list.addItem(item)
            row = self.notification_list.count() - 1
            if first_row < 0:
                first_row = row
            if int(notification["id"]) == int(previous or -1):
                selected_row = row
        if not shown:
            empty = QListWidgetItem("Nothing unread: you're all caught up." if rows else
                                    "No notifications yet. New alerts will appear here.")
            empty.setData(ROLE_HEADER, empty.text())
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.notification_list.addItem(empty)
        if first_row >= 0:
            self.notification_list.setCurrentRow(selected_row if selected_row >= 0 else first_row)
        self.notification_list.blockSignals(False)
        self._show_notification_detail(self.notification_list.currentRow())

    def _show_notification_detail(self, row):
        item = self.notification_list.item(row) if row >= 0 else None
        notification = item.data(ROLE_NOTIFICATION) if item else None
        self._rows["notification"] = (
            int(notification["id"]) if notification else None
        )
        theme = self.themes.get(self._current_theme, THEMES["Classic Green"])
        category = str((notification or {}).get("category") or "SYSTEM").upper()
        color, label, action, _page = category_style(category, theme["accent"])
        self.notification_details.setStyleSheet(self._notification_style_sheet(color))
        sender_picture = self._notification_avatar(notification, 52) if notification else None
        self.notification_badge.setPixmap(sender_picture if sender_picture is not None
                                          else category_badge(category, 52, theme["accent"]) if notification
                                          else QPixmap())
        self.notification_title.setText(
            notification.get("title", "Select a notification")
            if notification else "Select a notification"
        )
        self.notification_category.setText(
            (
                f"{'NEW — UNREAD' if not notification.get('read_at') else 'READ'}"
                f"  |  {label}"
            ) if notification else ""
        )
        self.notification_body.setText(
            str(notification.get("body", "")) if notification else
            "Select an alert from the list to read its full message."
        )
        self.notification_created.setText(
            ("Received  " + full_time(notification.get("created_at"))) if notification else ""
        )
        self.notification_action.setText(action or "")
        self.notification_action.setVisible(bool(notification and action))
        self.notification_mark.setVisible(bool(notification and not notification.get("read_at")))

    def mark_notification_read(self):
        notification_id = self._rows.get("notification")
        if notification_id is None:
            QMessageBox.information(self, "Notifications", "Select a notification first.")
            return
        self._run(
            lambda: self.operations.mark_notifications_read(
                int(self.user["id"]), [int(notification_id)]
            ),
            lambda _result: self.refresh_notifications(),
            f"UPDATING NOTIFICATION #{notification_id}",
        )

    def mark_all_notifications_read(self):
        self._run(
            lambda: self.operations.mark_notifications_read(int(self.user["id"])),
            lambda _result: self.refresh_notifications(),
            "UPDATING NOTIFICATIONS",
        )

    def _grades_you_can_give(self, keep=None):
        """Credit grades this account may hand out: all for the GM, up to
        your own for a clearance-4 manager (plus the one being kept)."""
        if is_admin_role(self.user["role"]):
            return list(CREDIT_GRADES)
        own = str(self.user.get("credit_grade") or CREDIT_GRADES[0]).upper()
        grades = list(CREDIT_GRADES[:CREDIT_GRADES.index(own) + 1]) if own in CREDIT_GRADES else [CREDIT_GRADES[0]]
        if keep in CREDIT_GRADES and keep not in grades:
            grades.append(keep)
        return grades

    def create_user(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Create operator account")
        form = QFormLayout(dialog)
        username = QLineEdit()
        display = QLineEdit()
        password = QLineEdit()
        password.setEchoMode(QLineEdit.EchoMode.Password)
        rank = QComboBox()
        rank.addItems(["AGENTE", "AGENTE ESPECIAL", "COMANDANTE", "ESPECIALISTA", "TENENTE", "CAPITÃO"])
        grade = QComboBox()
        grade.addItems(self._grades_you_can_give())
        division = QComboBox()
        division.addItems(["", *DIVISIONS])
        clearance = QSpinBox()
        clearance.setRange(1, 5 if is_admin_role(self.user["role"]) else int(self.user["clearance"]))
        role = QComboBox()
        role.addItems(["AGENT", "ADMIN", "MOON"] if is_admin_role(self.user["role"]) else ["AGENT"])
        for label, widget in (
            ("Username", username), ("Display name", display), ("Password (10+ characters)", password),
            ("Rank", rank), ("Credit grade", grade), ("Division", division),
            ("Clearance", clearance), ("Role", role),
        ):
            form.addRow(label, widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        values = (
            username.text(), display.text(), password.text(), rank.currentText(),
            division.currentText() or None, clearance.value(), role.currentText(),
            int(self.user["id"]), grade.currentText(),
        )
        self._run(
            lambda: self.db.create_user(
                values[0], values[1], values[2], values[3], values[4],
                values[5], values[6], values[7], values[8],
            ),
            lambda _result: self.refresh_users(),
            "CREATING USER",
        )

    def deactivate_user(self):
        row = self.users_table.currentRow()
        if row < 0:
            return
        user_id = int(self.users_table.item(row, 0).text())
        username = self.users_table.item(row, 1).text()
        if QMessageBox.question(self, "Deactivate user", f"Deactivate {username}?") != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.db.deactivate_user(user_id, int(self.user["id"])),
            lambda _result: self.refresh_users(),
            "DEACTIVATING USER",
        )

    def edit_user(self):
        row = self.users_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Users", "Select an account to edit.")
            return
        user_id = int(self.users_table.item(row, 0).text())
        self._run(
            lambda: self.db.get_user(user_id),
            self._show_edit_user,
            "LOADING ACCOUNT",
        )

    def _show_edit_user(self, target):
        if not target:
            QMessageBox.information(self, "Users", "That account is no longer available.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Edit account // {target['username']}")
        form = QFormLayout(dialog)
        display = QLineEdit(str(target["display_name"]))
        rank = QComboBox()
        rank.addItems(USER_RANKS)
        rank.setCurrentText(str(target["rank"]))
        grade = QComboBox()
        grade.addItems(self._grades_you_can_give(keep=str(target["credit_grade"])))
        grade.setCurrentText(str(target["credit_grade"]))
        division = QComboBox()
        division.addItems(["", *DIVISIONS])
        division.setCurrentText(str(target["division"] or ""))
        clearance = QSpinBox()
        clearance.setRange(1, 5 if is_admin_role(self.user["role"]) else int(self.user["clearance"]))
        clearance.setValue(int(target["clearance"]))
        role = QComboBox()
        role.addItems(["AGENT", "ADMIN", "MOON"] if is_admin_role(self.user["role"]) else ["AGENT"])
        role.setCurrentText(str(target["role"]))
        password = QLineEdit()
        password.setEchoMode(QLineEdit.EchoMode.Password)
        password.setPlaceholderText("Leave blank to keep current password")
        for label, widget in (
            ("Display name", display), ("Rank", rank), ("Credit grade", grade),
            ("Division", division), ("Clearance", clearance), ("Role", role),
            ("New password (optional)", password),
        ):
            form.addRow(label, widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        values = (
            display.text(), rank.currentText(), grade.currentText(),
            division.currentText() or None, clearance.value(),
            role.currentText(), password.text(),
        )
        self._run(
            lambda: self.db.update_user(
                int(target["id"]), values[0], values[1], values[2], values[3],
                values[4], int(self.user["id"]), password=values[6], role=values[5],
            ),
            lambda _result: self.refresh_users(),
            "UPDATING ACCOUNT",
        )

    def _load_operations_payload(self):
        """Worker-thread data for the Operations page (see _show_operations)."""
        admin = is_admin_role(self.user["role"])
        user_id = int(self.user["id"])
        # The GM sees the running operation in full even when not listed as
        # an attendee (the map already did this; this page did not).
        active = (
            self.operations.active_operation() if admin
            else self.operations.active_operation(user_id)
        )
        show_log = admin or bool(active and active.get("present"))
        return (
            active,
            self.operations.list_operations(),
            self.operations.point_balances(user_id),
            self.operations.npc_point_balances() if admin else [],
            self.operations.action_history(60) if show_log else None,
        )

    def refresh_operations(self):
        self._run(self._load_operations_payload, self._show_operations, "LOADING OPERATIONS")

    def _show_operations(self, result):
        active, history, balances, npc_balances = result[:4]
        actions = result[4] if len(result) > 4 else None
        admin = is_admin_role(self.user["role"])
        self._operation_history = [_plain(row) for row in history]
        participant = bool(active) and (active.get("present") or (admin and "present" not in active))
        if active and participant:
            self.operation_status.setText(f"ACTIVE // {active.get('title') or 'OPERATION'}")
        elif active:
            self.operation_status.setText("AN OPERATION IS ACTIVE // YOU ARE NOT A PARTICIPANT")
        else:
            self.operation_status.setText("NO ACTIVE OPERATION")
        self.operations_overview.setText(self._operation_briefing_html(active if participant else None))
        self._set_table(
            self.operation_history_table,
            [
                {**row, "started": str(row.get("created_at") or "")[:16].replace("T", " ")}
                for row in self._operation_history
            ],
            ["id", "title", "status", "attendee_count", "started"],
        )
        self.operation_history_table.clearSelection()
        if actions is None:
            self.action_log_table.setRowCount(0)
            self.action_log_note.setText(
                "Join the running operation to see its action log."
            )
        else:
            log_rows = []
            for row in actions:
                record = _plain(row)
                record["when"] = str(record.get("created_at") or "")[:16].replace("T", " ")
                record["action_name"] = str(record.get("action") or "").replace("_", " ")
                log_rows.append(record)
            self._set_table(
                self.action_log_table, log_rows,
                ["operation_id", "when", "display_name", "action_name",
                 "plot_name", "points_spent", "details"],
            )
            self.action_log_table.clearSelection()
            self.action_log_note.setText(
                f"{len(log_rows)} most recent actions across operations."
                if log_rows else "No actions recorded yet."
            )
        balances = [_plain(row) for row in balances]
        player_text = "PLAYER BP (current operation): " + ", ".join(
            f"{row.get('display_name', row.get('username', row.get('user_id')))}: {row.get('balance', 0)} BP"
            for row in balances
        )
        if not balances:
            player_text += "No player balances."
        if npc_balances:
            player_text += "\nNPC BP (persistent GM reserve): " + ", ".join(
                f"{row['name']}: {row['balance']} BP" for row in npc_balances
            )
        self.point_status.setText(player_text)
        self.overview_status.setText(self.operation_status.text())
        self.overview_info.setText(self.point_status.text())
        if not self._overview_notifications_loaded:
            self._overview_notifications_loaded = True
            self.refresh_notifications()

    def _operation_briefing_html(self, active):
        theme = self.themes.get(self._current_theme, THEMES["Classic Green"])
        muted, text = theme["muted"], theme["text"]
        if not active:
            return (
                f"<span style='color:{muted}'>Open the Operations Map to act on territory. "
                "Player BP resets when an operation closes; NPC BP is a GM reserve.</span>"
            )
        esc = html.escape
        leader = active.get("leader") or active.get("leader_npc")
        attendees = active.get("attendees") or []
        parts = [
            f"<span style='color:{muted}'>LEADER</span> "
            f"<span style='color:{text}'>{esc(str(_plain(leader).get('display_name') if leader else 'none'))}</span>"
            f" &nbsp;&nbsp; <span style='color:{muted}'>ATTENDEES</span> "
            f"<span style='color:{text}'>{len(attendees)}</span>"
        ]
        mission = active.get("system_mission")
        if mission:
            mission = _plain(mission)
            parts.append(
                f"<span style='color:{muted}'>SYSTEM MISSION</span> "
                f"<span style='color:{text}'><b>{esc(str(mission.get('title') or '-'))}</b>"
                f" @ {esc(str(mission.get('plot_name') or '?'))}"
                f" // RISK {esc(str(mission.get('relocation_risk') or '?'))}</span>"
            )
        return "<br>".join(parts)

    def start_operation(self):
        if not is_admin_role(self.user["role"]):
            QMessageBox.warning(self, "Access denied", "Only administrators can start operations.")
            return
        self._run(
            lambda: (
                self.operations.operation_start_blocker(),
                [_plain(row) for row in self.operations.list_users() if row["active"]],
                [_plain(row) for row in self.operations.squads()],
                [_plain(row) for row in self.operations.available_mission_bank()],
                [_plain(row) for row in self.operations.npc_point_balances()],
            ),
            self._show_start_operation,
            "LOADING USERS",
        )

    def _show_start_operation(self, records):
        blocker, users, squads, missions, npcs = records
        if blocker:
            # No mission = nothing to play: say so before the setup dialog.
            QMessageBox.information(self, "Can't start an operation", blocker)
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Start operation")
        dialog.resize(640, 760)
        form = QFormLayout(dialog)
        title = QLineEdit()
        form.addRow("Operation name", title)
        attendees = QListWidget()
        for user in users:
            item = QListWidgetItem(f"{user['display_name']} ({user['username']})")
            item.setData(Qt.ItemDataRole.UserRole, int(user["id"]))
            item.setCheckState(Qt.CheckState.Checked)
            attendees.addItem(item)
        form.addRow("Invited / present users", attendees)
        squad_list = QListWidget()
        for squad in squads:
            item = QListWidgetItem(f"{squad['name']} // {squad['member_count']} MEMBERS")
            item.setData(Qt.ItemDataRole.UserRole, int(squad["id"]))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            squad_list.addItem(item)
        form.addRow("Include squads", squad_list)
        leader = QComboBox()
        leader.addItem("No named leader", ("none", None))
        for user in users:
            leader.addItem(f"PLAYER // {user['display_name']}", ("player", int(user["id"])))
        for npc in npcs:
            leader.addItem(f"NPC // {npc['name']}", ("npc", int(npc["id"])))
        form.addRow("Operation leader", leader)
        auto_mission = QComboBox()
        manual_mission = QComboBox()
        auto_mission.addItem("None", None)
        manual_mission.addItem("None", None)
        for mission in missions:
            text = f"#{mission['id']} // {mission['danger']} // {mission['title']}"
            auto_mission.addItem(text, int(mission["id"]))
            manual_mission.addItem(text, int(mission["id"]))
        form.addRow("Automatic mission", auto_mission)
        form.addRow("Manual mission", manual_mission)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return
        selected = [
            attendees.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(attendees.count())
            if attendees.item(index).checkState() == Qt.CheckState.Checked
        ]
        selected_squads = [
            squad_list.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(squad_list.count())
            if squad_list.item(index).checkState() == Qt.CheckState.Checked
        ]
        leader_kind, leader_value = leader.currentData()
        operation_title = title.text()
        automatic_mission = auto_mission.currentData()
        manual_mission = manual_mission.currentData()
        self._run(
            lambda: self._start_operation_with_webhook(
                operation_title, selected, selected_squads, leader_kind,
                leader_value, automatic_mission, manual_mission,
            ),
            self._operation_started,
            "STARTING OPERATION",
        )

    def _start_operation_with_webhook(
        self, title, user_ids, squad_ids, leader_kind, leader_value,
        automatic_mission, manual_mission,
    ):
        operation_id = self.operations.start_operation(
            title, user_ids, int(self.user["id"]),
            squad_ids=squad_ids,
            leader_id=leader_value if leader_kind == "player" else None,
            leader_npc_id=leader_value if leader_kind == "npc" else None,
            auto_mission_template_id=automatic_mission,
            manual_mission_template_id=manual_mission,
        )
        active = self.operations.active_operation()
        missions = self.operations.operation_briefing_missions(operation_id)
        balances = self.operations.operation_economy_summary(operation_id)
        try:
            from .discord_webhooks import send_webhook
        except ImportError:
            from discord_webhooks import send_webhook
        configured = send_webhook(
            "operation_briefing",
            {
                "missions": missions,
                **balances,
                "operation_title": (active or {}).get("title") or title,
            },
            on_error=self.webhookError.emit,
        )
        return operation_id, configured

    def _operation_started(self, result):
        _operation_id, webhook_configured = result
        if webhook_configured:
            self.app_status_bar.showMessage(
                "OPERATION STARTED // MISSION BRIEFING SENT TO WEBHOOK", 8000
            )
        else:
            self.app_status_bar.showMessage(
                "OPERATION STARTED // MISSION WEBHOOK IS NOT CONFIGURED", 10000
            )
        self.refresh_operations()

    def close_operation(self):
        if not is_admin_role(self.user["role"]):
            QMessageBox.warning(self, "Access denied", "Only administrators can close operations.")
            return
        if QMessageBox.question(self, "Close operation", "Close the active operation?") != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.operations.close_operation(int(self.user["id"])),
            lambda _result: self.refresh_operations(),
            "CLOSING OPERATION",
        )

    def request_operation_join(self):
        self._run(self.operations.list_operations, self._choose_join_operation, "LOADING OPERATIONS")

    def _choose_join_operation(self, operations):
        operations = [row for row in operations if str(row["status"]).upper() == "ACTIVE"]
        if not operations:
            QMessageBox.information(self, "Operations", "No active operations are available to join.")
            return
        labels = [f"{row['id']} // {row['title']} // {row['status']}" for row in operations]
        selected, ok = QInputDialog.getItem(self, "Request to join", "Operation", labels, 0, False)
        if not ok:
            return
        operation_id = int(selected.split(" // ", 1)[0])
        request_text, ok = QInputDialog.getText(
            self, "Request to join", "Briefly explain your request:"
        )
        if not ok:
            return
        self._run(
            lambda: self.operations.request_to_join_operation(
                operation_id, int(self.user["id"]), request_text
            ),
            lambda _result: QMessageBox.information(self, "Request submitted", "Your request was submitted."),
            "SENDING JOIN REQUEST",
        )

    def leave_operation(self):
        if QMessageBox.question(
            self, "Leave operation", "Leave the active operation?"
        ) != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.operations.leave_operation(int(self.user["id"])),
            lambda _result: self.refresh_operations(),
            "LEAVING OPERATION",
        )

    def review_operation_requests(self):
        if not is_admin_role(self.user["role"]):
            return

        def show_requests(rows):
            if not rows:
                QMessageBox.information(self, "Join requests", "There are no pending operation requests.")
                return
            labels = [
                f"#{row['id']} // {row['display_name']} // {row['title']} // {row['request_text']}"
                for row in rows
            ]
            selected, ok = QInputDialog.getItem(
                self, "Pending operation requests", "Request", labels, 0, False
            )
            if not ok:
                return
            request = rows[labels.index(selected)]
            approve = QMessageBox.question(
                self, "Review request", "Approve this request? Choose No to reject it."
            ) == QMessageBox.StandardButton.Yes
            self._run(
                lambda: self.operations.respond_operation_request(
                    int(request["id"]), int(self.user["id"]), approve
                ),
                lambda _result: self.refresh_operations(),
                f"REVIEWING JOIN REQUEST #{request['id']}",
            )

        self._run(
            lambda: self.operations.pending_operation_requests(int(self.user["id"])),
            show_requests,
            "LOADING JOIN REQUESTS",
        )

    def _player_view_plots(self, active=None):
        """Plots exactly as a player sees them (worker thread).

        Uses the first attendee of the running operation, so revealed intel
        matches what the table sees; without one, a non-attendee's view.
        Returns (plots, viewer_name).
        """
        if active is None:
            active = self.operations.active_operation()
        attendees = sorted(
            (_plain(person) for person in (active or {}).get("attendees", [])),
            key=lambda person: str(person.get("display_name", "")).casefold(),
        )
        if attendees:
            viewer = attendees[0]
            return (
                self.operations.list_plots(include_unrevealed=False, viewer_id=int(viewer["id"])),
                str(viewer.get("display_name") or viewer.get("username") or "player"),
            )
        return (
            # A non-attendee viewer gets no operation intel, like such a player.
            self.operations.list_plots(include_unrevealed=False, viewer_id=int(self.user["id"])),
            "a player outside the operation",
        )

    def _load_map_image(self, shown):
        """11.0.0 Phase 2 (worker thread): the map image is the database's.
        (stamp, bytes) when its stamp differs from ``shown``, else None. A
        failure keeps the image on screen (the plots still load)."""
        try:
            stamp = self.operations.map_image_stamp()
            return None if stamp == shown else (stamp, self.operations.map_image())
        except Exception:
            return None

    def _show_map_image(self, loaded):
        if not loaded or loaded[0] == getattr(self, "_map_image_stamp", None):
            return
        self._map_image_stamp, self._map_image_bytes = loaded
        self.map_canvas.set_map_image(self._map_image_bytes)
        screen = getattr(self, "_player_screen", None)
        if screen is not None:
            screen.canvas.set_map_image(self._map_image_bytes)

    def choose_map_image(self):
        path, _filter = QFileDialog.getOpenFileName(self, "Map image", "", "Images (*.png *.jpg *.jpeg)")
        if not path:
            return
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            QMessageBox.warning(self, "Map image", f"Couldn't read that file: {exc}")
            return
        actor = int(self.user["id"])
        self._run(lambda: self.operations.set_map_image(actor, data),
                  lambda stamp: (self._show_map_image((stamp, data)),
                                 self.app_status_bar.showMessage("MAP IMAGE SET // everyone sees it on their "
                                                                 "next map refresh", 6000)),
                  "SETTING THE MAP IMAGE")

    def refresh_map(self, quiet=False):
        user_id = int(self.user["id"])
        admin = is_admin_role(self.user["role"])
        view_as_player = admin and getattr(self, "_view_as_player", False)
        shown_image = getattr(self, "_map_image_stamp", None)
        image = []
        actions = []

        def load():
            image.append(self._load_map_image(shown_image))     # (same request: no extra round trip)
            actions.append(self.operations.map_actions(user_id))  # costs follow the GM's settings
            active = (
                self.operations.active_operation() if admin
                else self.operations.active_operation(user_id)
            )
            if view_as_player:
                plots, viewer = self._player_view_plots(active)
                self._view_as_name = viewer
            else:
                plots = self.operations.list_plots(include_unrevealed=admin, viewer_id=user_id)
            return (
                plots,
                self.operations.npc_point_balances() if admin else [],
                self.operations.point_balances(user_id),
                active,
                self.operations.online_user_ids(stale_after=25),
            )

        def show(result):
            if image:
                self._show_map_image(image[-1])
            if actions:
                self._apply_map_actions(actions[-1])
            self._show_map_plots(result)

        if quiet and self._poll_lane():
            # 10.24.1: the 8 s refresh goes on the refresh lane, so a click on
            # the map no longer waits ("QUEUED") behind it; a result read
            # before the user's own action is not drawn over it.
            return self._poll_latest("map-plots", load, show, "LOADING PLOTS",
                                     stale=lambda: getattr(self, "_user_actions", 0))
        return self._run(load, show, "LOADING PLOTS", quiet=quiet)

    def _apply_map_actions(self, actions):
        """Labels (with the real BP costs) and the disabled entries of the ACTION
        combo from map_actions(); the selection stays where it was."""
        for index, entry in enumerate(actions or ()):
            if index >= self.map_action.count() or self.map_action.itemData(index) != entry["code"]:
                continue
            self.map_action.setItemText(index, entry["label"])
            self.map_action.model().item(index).setEnabled(bool(entry["enabled"]))
            self.map_action.setItemData(index, entry["reason"], Qt.ItemDataRole.ToolTipRole)

    def _toggle_view_as_player(self, enabled):
        self._view_as_player = bool(enabled)
        self.map_canvas.admin = not enabled and is_admin_role(self.user["role"])
        self.map_canvas._plots_signature = None
        if enabled:
            self.map_canvas.cancel_drawing()
            self.map_admin_tools_toggle.setChecked(False)
        self.map_admin_tools_toggle.setEnabled(not enabled)
        self.map_view_as_player.setText("EXIT PLAYER VIEW" if enabled else "VIEW AS PLAYER")
        self.refresh_map()

    def find_map_plot(self):
        text = self.map_search.text().strip().casefold()
        if not text:
            return
        plots = getattr(self, "_map_plots_by_id", {})
        match = next(
            (plot for plot in plots.values() if str(plot.get("name", "")).casefold() == text),
            None,
        ) or next(
            (plot for plot in plots.values() if text in str(plot.get("name", "")).casefold()),
            None,
        )
        if not match:
            self.app_status_bar.showMessage(f"NO PLOT MATCHES '{self.map_search.text()}'", 4000)
            return
        self.select_map_plot(int(match["id"]))
        self.map_canvas.focus_plot(int(match["id"]))
        self.map_canvas.setFocus()

    def save_map_snapshot(self):
        default = Path.home() / "Pictures" / f"lsh-map-{datetime.now():%Y%m%d-%H%M}.png"
        path, _filter = QFileDialog.getSaveFileName(
            self, "Save map snapshot", str(default), "PNG image (*.png)"
        )
        if not path:
            return
        image = self.map_canvas.render_snapshot()
        if image.save(path):
            self.app_status_bar.showMessage(f"MAP SNAPSHOT SAVED // {path}", 6000)
        else:
            QMessageBox.warning(self, "Snapshot", f"Could not save {path}.")

    def open_player_screen(self):
        screen = getattr(self, "_player_screen", None)
        if screen is None:
            screen = PlayerScreen(self)
            screen.canvas.set_map_image(getattr(self, "_map_image_bytes", None))
            self._player_screen = screen
        screen.show()
        screen.raise_()
        screen.activateWindow()
        screen.refresh()

    # ----------------------------------------------------------------- undo
    def _remember_map_state(self, plot_id, label):
        """Snapshot a plot before a GM edit so UNDO can put it back."""
        plot = getattr(self, "_map_plots_by_id", {}).get(int(plot_id))
        if not plot:
            return
        self._map_undo.append({
            "plot_id": int(plot_id),
            "label": label,
            "name": plot.get("name"),
            "color": plot.get("custom_color") or "",
            "owner": None if plot.get("intervention_plot_id") is not None
            else str(plot.get("owner") or "NEUTRAL").upper(),
            "polygon": [tuple(point) for point in plot.get("polygon") or []],
        })
        del self._map_undo[:-20]
        self._update_undo_button()

    def _update_undo_button(self):
        if not hasattr(self, "map_undo_button"):
            return
        last = self._map_undo[-1] if self._map_undo else None
        self.map_undo_button.setEnabled(last is not None)
        self.map_undo_button.setText(f"UNDO: {last['label']}" if last else "UNDO")

    def undo_map_change(self):
        if not self._map_undo or not is_admin_role(self.user["role"]):
            return
        entry = self._map_undo.pop()
        self._update_undo_button()
        actor = int(self.user["id"])

        def restore():
            current = next(
                (_plain(row) for row in self.operations.list_plots(True, actor)
                 if int(row["id"]) == entry["plot_id"]), None,
            )
            if current is None:
                raise ValueError("That plot no longer exists.")
            if entry["owner"] and str(current.get("owner", "")).upper() != entry["owner"]:
                self.operations.set_owner(entry["plot_id"], entry["owner"], actor)
            if entry["polygon"] and [tuple(p) for p in current.get("polygon") or []] != entry["polygon"]:
                self.operations.update_plot_boundary(entry["plot_id"], entry["polygon"], actor)
            color = entry["color"] if entry["owner"] in (None, "LSH") else ""
            self.operations.update_plot_details(entry["plot_id"], entry["name"], color, actor)

        self._run(
            restore,
            lambda _result: (
                self.app_status_bar.showMessage(f"UNDONE // {entry['label']}", 5000),
                self.refresh_map(),
            ),
            "UNDOING MAP CHANGE",
        )

    def _auto_refresh_map(self):
        """Keep the map live during play so everyone sees captures and pings."""
        if (
            self.workspace_tabs.currentIndex() != 0
            or self.nav.currentRow() != 3
            or not self.isVisible()
            or (getattr(self.auth, "busy", False) and not self._poll_lane())
            or "map-plots" in getattr(self.auth, "_polls", {})
            or not getattr(self.auth, "sessionActive", False)
            or self.map_canvas.drawing
        ):
            return
        self.refresh_map(quiet=True)

    def _populate_npc_selector(self, selector, rows):
        selected_id = selector.currentData()
        selector.blockSignals(True)
        selector.clear()
        selector.addItem("PLAYER BP", None)
        for npc in rows:
            selector.addItem(
                f"NPC // {npc['name']} // {npc['balance']} BP",
                int(npc["id"]),
            )
        index = selector.findData(selected_id)
        selector.setCurrentIndex(index if index >= 0 else 0)
        selector.blockSignals(False)

    def _selected_npc_id(self, selector):
        value = selector.currentData()
        return int(value) if value is not None else None

    def _show_map_plots(self, result):
        rows, npc_rows, player_balances, active_operation, online_user_ids = result
        self._map_plots_by_id = {int(row["id"]): _plain(row) for row in rows}
        self.map_search_completer.model().setStringList(
            sorted(str(plot.get("name", "")) for plot in self._map_plots_by_id.values())
        ) if hasattr(self.map_search_completer.model(), "setStringList") else None
        self.map_canvas.set_plots(rows)
        if is_admin_role(self.user["role"]):
            self._populate_npc_selector(self.map_npc, npc_rows)
        attendees = active_operation.get("attendees", []) if active_operation else []
        self._map_attendee_ids = {int(_plain(person)["id"]) for person in attendees}
        self._map_operation_active = bool(
            active_operation and active_operation.get("status") == "ACTIVE"
        )
        attendee_rows = []
        for person in attendees:
            person = _plain(person)
            attendee_rows.append({
                "id": person["id"],
                "display_name": person.get("display_name", ""),
                "username": person.get("username", ""),
                "balance": int(person.get("balance") or 0),
                "presence": (
                    "ONLINE" if int(person["id"]) in online_user_ids else "OFFLINE"
                ),
            })
        self._set_table(
            self.map_attendees_table, attendee_rows,
            ["id", "display_name", "username", "balance", "presence"],
        )
        self.map_attendees_table.setColumnHidden(0, True)
        if not attendees:
            self.map_attendees_table.setRowCount(1)
            self.map_attendees_table.setItem(
                0, 1, QTableWidgetItem("No invited attendees in an active operation.")
            )
        if active_operation and active_operation.get("status") == "ACTIVE":
            if is_admin_role(self.user["role"]):
                attendees = active_operation.get("attendees", [])
                total = sum(int(row["balance"] or 0) for row in attendees)
                self.map_bp_status.setText(
                    f"PLAYER OPERATION BP // {total} TOTAL ACROSS {len(attendees)} ATTENDEES"
                )
            elif active_operation.get("present"):
                user_id = int(self.user["id"])
                balance = next(
                    (int(row["balance"]) for row in player_balances
                     if int(row["id"]) == user_id),
                    0,
                )
                self.map_bp_status.setText(f"YOUR OPERATION BP // {balance} BP")
            else:
                self.map_bp_status.setText("YOUR OPERATION BP // NOT ASSIGNED")
        else:
            self.map_bp_status.setText("NO ACTIVE OPERATION // PLAYER BP: 0")
        if getattr(self, "_view_as_player", False):
            self.map_bp_status.setText(
                f"PLAYER VIEW // as {getattr(self, '_view_as_name', 'a player')}"
            )
        selected_plot = self._rows.get("plot")
        table_rows = []
        for row in rows:
            record = _plain(row)
            mission = record.get("mission") or {}
            kind = mission_ping_kind(mission)
            record["owner_shown"] = (
                record.get("actual_owner", record.get("owner"))
                if is_admin_role(self.user["role"]) else record.get("owner")
            )
            record["mission_label"] = (
                f"{PING_LABELS[kind]}: {mission.get('title') or 'intel pending'}"
                if kind else ""
            )
            table_rows.append(record)
        self.plots_table.blockSignals(True)
        self._set_table(
            self.plots_table, table_rows,
            ["id", "name", "owner_shown", "custom_color", "mission_label"], "plot",
        )
        self.plots_table.clearSelection()
        self.plots_table.blockSignals(False)
        # A refresh must not move the selection (it used to jump to row 0).
        self._rows["plot"] = None
        if selected_plot is not None and int(selected_plot) in self._map_plots_by_id:
            self.select_map_plot(int(selected_plot))
        else:
            self.map_canvas.set_selected_plot(None)
            self._show_selected_map_plot()
        if hasattr(self, "delete_plot_button"):
            self.delete_plot_button.setEnabled(self._rows.get("plot") is not None)

    def select_map_plot(self, plot_id):
        if plot_id is None:
            self.plots_table.blockSignals(True)
            self.plots_table.clearSelection()
            self.plots_table.blockSignals(False)
            self._rows["plot"] = None
            self.map_canvas.set_selected_plot(None)
            self._show_selected_map_plot()
            return
        for row in range(self.plots_table.rowCount()):
            item = self.plots_table.item(row, 0)
            if item and int(item.data(Qt.ItemDataRole.UserRole)) == int(plot_id):
                self.plots_table.selectRow(row)
                self._rows["plot"] = int(plot_id)
                self.map_canvas.set_selected_plot(plot_id)
                self._show_selected_map_plot()
                return
        self._rows["plot"] = None
        self.map_canvas.set_selected_plot(None)
        self._show_selected_map_plot()

    def select_map_table_row(self):
        self._select_row(self.plots_table, "plot")
        plot_id = self._rows.get("plot")
        self.map_canvas.set_selected_plot(plot_id)
        self._show_selected_map_plot()

    def _manual_recon_state(self, plot_id):
        """Last known manual-recon availability for this plot, or None."""
        cached = getattr(self, "_manual_recon", None)
        if cached and plot_id is not None and cached.get("plot_id") == int(plot_id):
            return cached
        return None

    def _check_manual_recon(self, plot_id, force=False):
        """Ask the server (quietly) whether manual recon is possible here."""
        if plot_id is None:
            return
        cached = self._manual_recon_state(plot_id)
        if cached and not force and time.monotonic() - cached.get("checked", 0) < 30:
            return
        user_id = int(self.user["id"])
        plot_id = int(plot_id)

        def checked(result):
            state = dict(_plain(result) if result is not None else {})
            state.update(plot_id=plot_id, checked=time.monotonic())
            self._manual_recon = state
            if self._rows.get("plot") == plot_id:
                self._show_selected_map_plot(check=False)

        self._run(
            lambda: self.operations.manual_recon_availability(user_id, plot_id),
            checked, "CHECKING MANUAL RECON", quiet=True, queue=True,
        )

    def _show_selected_map_plot(self, check=True):
        plot = getattr(self, "_map_plots_by_id", {}).get(self._rows.get("plot"))
        if not plot:
            self.map_details.clear()
            return
        if check:
            self._check_manual_recon(int(plot["id"]))
        admin = is_admin_role(self.user["role"])
        if admin:
            self.map_owner.setCurrentText(str(plot.get("owner", "NEUTRAL")))
        self.map_details.setHtml(self._plot_details_html(plot, admin))

    def _plot_details_html(self, plot, admin):
        """Readable plot card: theme text colours, owner chips, sections."""
        esc = html.escape
        theme = self.themes.get(self._current_theme, THEMES["Classic Green"])
        text, muted, accent = theme["text"], theme["muted"], theme["accent"]

        def chip(owner):
            owner = str(owner or "NEUTRAL").upper()
            color = OWNER_COLORS.get(owner, OWNER_COLORS["NEUTRAL"])
            return f"<span style='color:{color}; font-weight:700'>&#9632; {esc(owner)}</span>"

        def row(label, value):
            return (
                f"<tr><td style='color:{muted}; padding:2px 10px 2px 0'>{esc(label)}</td>"
                f"<td style='color:{text}; padding:2px 0'>{value}</td></tr>"
            )

        def heading(label):
            return (
                f"<div style='margin-top:10px; color:{muted}; font-size:8pt;"
                f" font-weight:700'>{label}</div>"
            )

        parts = [
            f"<div style='font-size:13pt; font-weight:700; color:{accent}'>"
            f"{esc(str(plot.get('name', 'Plot')))}"
            f"<span style='color:{muted}; font-size:9pt'>  #{int(plot['id'])}</span></div>",
            "<table cellspacing='0'>",
        ]
        actual = plot.get("actual_owner", plot.get("owner", "NEUTRAL"))
        if admin:
            parts.append(row("OWNER", chip(actual)))
            if str(plot.get("owner", "")).upper() != str(actual).upper():
                parts.append(row("PLAYERS SEE", chip(plot.get("owner"))))
        else:
            parts.append(row("OWNER", chip(plot.get("owner"))))
        parts.append("</table>")
        mission = plot.get("mission")
        kind = mission_ping_kind(mission)
        parts.append(heading("MISSION"))
        if not mission:
            parts.append(f"<div style='color:{text}'>No active mission.</div>")
        else:
            color = mission_ping_color(mission).name() if kind else muted
            status = PING_LABELS.get(kind, "UNKNOWN") if kind else "NO INTEL"
            parts.append(f"<div style='color:{color}; font-weight:700'>&#9670; {esc(status)}</div>")
            if mission.get("revealed"):
                risk = str(mission.get("relocation_risk") or "Unknown")
                risk_color = mission_ping_color({"revealed": True, "relocation_risk": risk}).name()
                parts.append("<table cellspacing='0'>")
                parts.append(row("TITLE", f"<b>{esc(str(mission.get('title') or '-'))}</b>"))
                parts.append(row("DANGER", esc(str(mission.get("danger") or "Unknown"))))
                parts.append(row(
                    "RELOCATION RISK",
                    f"<span style='color:{risk_color}; font-weight:700'>{esc(risk)}</span>",
                ))
                if mission.get("recommended_team"):
                    parts.append(row("TEAM", esc(str(mission["recommended_team"]))))
                if mission.get("completed"):
                    parts.append(row(
                        "STATUS", "Completed" + (" // extracted" if mission.get("extracted") else "")
                    ))
                parts.append("</table>")
                for title, key in (
                    ("BRIEFING", "description"), ("THREATS", "threats"),
                    ("INTEL", "intel"), ("REWARDS", "rewards"),
                ):
                    value = str(mission.get(key) or "").strip()
                    if value:
                        parts.append(heading(title))
                        parts.append(
                            f"<div style='color:{text}'>{esc(value).replace(chr(10), '<br>')}</div>"
                        )
            else:
                parts.append(
                    f"<div style='color:{text}'>Mission intel is hidden. Recon the plot "
                    "or the owning faction to reveal details.</div>"
                )
        recon = self._manual_recon_state(plot.get("id"))
        parts.append(heading("MANUAL RECON"))
        if recon is None:
            parts.append(f"<div style='color:{muted}'>Checking...</div>")
        else:
            available = bool(recon.get("available"))
            reason = MANUAL_RECON_REASONS.get(str(recon.get("reason")), str(recon.get("reason")))
            color = OWNER_COLORS["LSH"] if available else "#ff9d45"
            parts.append(
                f"<div style='color:{color}; font-weight:700'>"
                f"{'&#9679; ' if available else '&#9675; '}{esc(reason)}</div>"
            )
        if admin:
            parts.append(
                f"<div style='margin-top:12px; color:{muted}; font-size:8pt'>"
                "Right-click a plot on the map for owner, boundary and action shortcuts.</div>"
            )
        return "".join(parts)

    def _save_map_key_state(self, collapsed, x_fraction, y_fraction):
        try:
            save_app_preferences(
                map_key_collapsed=bool(collapsed),
                map_key_x=round(float(x_fraction), 4),
                map_key_y=round(float(y_fraction), 4),
            )
        except (OSError, ValueError) as exc:
            self.app_status_bar.showMessage(f"Map key position not saved: {exc}", 5000)

    def _map_drawing_changed(self, drawing):
        self.app_status_bar.showMessage(
            "MAP EDIT MODE // ENTER save - ESC cancel" if drawing else "MAP EDIT ENDED", 4000
        )

    def _map_context_menu(self, plot_id, global_pos):
        """Right-click menu: everything you can do to a plot, in one place."""
        if getattr(self, "_view_as_player", False):
            menu = QMenu(self)
            menu.addAction("Exit player view", lambda: self.map_view_as_player.setChecked(False))
            _exec_menu(menu, global_pos)
            return
        menu = self._build_map_context_menu(plot_id)
        _exec_menu(menu, global_pos)

    def _build_map_context_menu(self, plot_id):
        admin = is_admin_role(self.user["role"])
        plot = getattr(self, "_map_plots_by_id", {}).get(plot_id) if plot_id is not None else None
        menu = QMenu(self)
        menu.setObjectName("mapContextMenu")
        if plot:
            header = menu.addAction(f"{plot.get('name', 'Plot')}  //  #{plot_id}")
            header.setEnabled(False)
            menu.addSeparator()
            actions = menu.addMenu("Operation action")
            for index in range(self.map_action.count()):
                code = self.map_action.itemData(index)
                if code in ("recon_government", "recon_enemy"):
                    continue
                if code == "complete_mission" and not admin:
                    continue
                entry = actions.addAction(self.map_action.itemText(index))
                if code == "manual_recon":
                    recon = self._manual_recon_state(plot_id)
                    if recon is not None and not recon.get("available"):
                        entry.setEnabled(False)
                        entry.setText(
                            f"{self.map_action.itemText(index)}  ({MANUAL_RECON_REASONS.get(str(recon.get('reason')), recon.get('reason'))})"
                        )
                entry.triggered.connect(
                    lambda _checked=False, i=index: self._map_action_from_menu(i)
                )
            if admin:
                owner_menu = menu.addMenu("Set owner")
                current = str(plot.get("owner", "NEUTRAL")).upper()
                for owner in OWNERS:
                    entry = owner_menu.addAction(owner)
                    entry.setCheckable(True)
                    entry.setChecked(owner == current)
                    entry.triggered.connect(
                        lambda _checked=False, value=owner: self._set_map_owner_to(plot_id, value)
                    )
                if plot.get("mission"):
                    menu.addAction("⚔ Battle map for this mission",
                                   lambda: self.open_mission_battle(plot_id))
                menu.addSeparator()
                menu.addAction("Rename / color...", self.edit_map_plot)
                menu.addAction("Edit boundary", self.edit_map_boundary)
                menu.addAction("Manual neighbors...", self.edit_map_neighbors)
                menu.addSeparator()
                menu.addAction("Delete plot...", self.delete_map_plot)
        else:
            recon = menu.addMenu("Faction recon")
            for index in range(self.map_action.count()):
                if self.map_action.itemData(index) in ("recon_government", "recon_enemy"):
                    entry = recon.addAction(self.map_action.itemText(index))
                    entry.triggered.connect(
                        lambda _checked=False, i=index: self._map_action_from_menu(i)
                    )
            if admin:
                menu.addAction("Draw new plot", self.begin_map_drawing)
                menu.addAction("Color palette...", self.open_color_palette)
        menu.addSeparator()
        if admin:
            menu.addAction("Mission bank...", self.open_mission_bank)
        menu.addAction("Refresh map", self.refresh_map)
        menu.addAction("Fit map to view", self.map_canvas.center_map)
        return menu

    def _map_action_from_menu(self, index):
        self.map_action.setCurrentIndex(index)
        self.perform_map_action()

    def _set_map_owner_to(self, plot_id, owner):
        plot = getattr(self, "_map_plots_by_id", {}).get(int(plot_id)) or {}
        before = str(plot.get("actual_owner") or plot.get("owner") or "").upper()
        self._remember_map_state(plot_id, f"owner of {plot.get('name', 'plot')}")

        # A manual owner change is usually the GM fixing the map, not a
        # capture in play: only post it to Discord when asked to.
        announce = False
        if before != str(owner).upper() and "LSH" in (before, str(owner).upper()):
            from_discord = QMessageBox.question(
                self, "Post to Discord?",
                f"LSH {'gains' if str(owner).upper() == 'LSH' else 'loses'} {plot.get('name', 'this plot')}.\n\n"
                "Announce it on the missions channel? (No = just fix the map.)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            announce = from_discord == QMessageBox.StandardButton.Yes

        def done(_result):
            if announce:
                self._announce_capture(plot.get("name"), before, owner, plot_id)
            self.refresh_map()

        self._run(
            lambda: self.operations.set_owner(int(plot_id), owner, int(self.user["id"])),
            done,
            f"SETTING OWNER {owner}",
        )

    def _announce_capture(self, plot_name, before, after, plot_id=None):
        # The rule (only LSH gains / losses) is map_rules', shared with phones.
        if announce_capture(plot_name, before, after, plot_id, on_error=self.webhookError.emit):
            self.app_status_bar.showMessage("CAPTURE POSTED TO DISCORD", 4000)

    @staticmethod
    def _fit_info_panel(splitter, info, text):
        available = splitter.width()
        if available <= 0:
            return
        widest_line = max(
            (info.fontMetrics().horizontalAdvance(line) for line in text.splitlines()),
            default=0,
        )
        preferred = max(280, widest_line + 44)
        panel_width = min(preferred, max(280, int(available * 0.52)))
        splitter.setSizes([max(240, available - panel_width), panel_width])

    def _save_dialog_map_boundary(self, canvas, selected, parent, reload):
        points = list(canvas.draw_points)
        if len(points) < 3:
            QMessageBox.information(parent, "Plot boundary", "Add at least three boundary points.")
            return
        actor_id = int(self.user["id"])
        plot = selected["rows"].get(selected["id"]) if canvas.editing_boundary else None
        operation = (
            lambda: self.operations.update_plot_boundary(int(plot["id"]), points, actor_id)
            if plot else self.operations.create_plot(self.operations.next_plot_name(), points, actor_id)
        )
        self._run(
            operation,
            lambda _result: (canvas.cancel_drawing(), reload()),
            "SAVING MAP BOUNDARY",
        )

    def _selected_map_plot(self):
        plot_id = self._rows.get("plot")
        return getattr(self, "_map_plots_by_id", {}).get(plot_id)

    def begin_map_drawing(self):
        self.map_canvas.start_drawing()
        self.app_status_bar.showMessage(
            "Click the map to add polygon vertices, then save the plot."
        )

    def edit_map_boundary(self):
        plot = self._selected_map_plot()
        if not plot:
            QMessageBox.information(self, "Select a plot", "Select a plot to edit its boundary.")
            return
        self.map_canvas.edit_boundary(plot)

    def cancel_map_drawing(self):
        self.map_canvas.cancel_drawing()

    def save_map_boundary(self):
        points = list(self.map_canvas.draw_points)
        if len(points) < 3:
            QMessageBox.information(self, "Plot boundary", "Add at least three boundary points.")
            return
        plot = self._selected_map_plot() if self.map_canvas.editing_boundary else None
        actor_id = int(self.user["id"])
        if plot:
            self._remember_map_state(int(plot["id"]), f"boundary of {plot.get('name', 'plot')}")
            operation = lambda: self.operations.update_plot_boundary(
                int(plot["id"]), points, actor_id,
            )
        else:
            operation = lambda: self.operations.create_plot(
                self.operations.next_plot_name(), points, actor_id,
            )

        def saved(_result):
            self.map_canvas.cancel_drawing()
            self.refresh_map()

        self._run(operation, saved, "SAVING MAP BOUNDARY")

    def set_map_owner(self):
        plot = self._selected_map_plot()
        if not plot:
            QMessageBox.information(self, "Select a plot", "Select a plot before changing its owner.")
            return
        self._set_map_owner_to(int(plot["id"]), self.map_owner.currentText())

    def edit_map_plot(self):
        plot = self._selected_map_plot()
        if not plot:
            QMessageBox.information(self, "Select a plot", "Select a plot before editing its name or color.")
            return
        self._run(
            self.operations.saved_colors,
            lambda rows: self._plot_style_dialog(plot, rows),
            "LOADING COLOR PALETTE",
        )

    def open_color_palette(self):
        self._run(
            self.operations.saved_colors,
            lambda rows: self._plot_style_dialog(None, rows),
            "LOADING COLOR PALETTE",
        )

    @staticmethod
    def _swatch_style(color):
        color = QColor(color)
        text = "#05080a" if color.lightnessF() > 0.55 else "#f2f6f0"
        return (
            f"QPushButton {{ background: {color.name()}; color: {text};"
            " border: 1px solid #05080a; border-radius: 4px; padding: 6px 10px;"
            " font-weight: 700; }"
            " QPushButton:hover { border: 2px solid #ffffff; }"
        )

    def _plot_style_dialog(self, plot, palette_rows):
        """Rename / recolour a plot and manage the shared colour palette.

        With ``plot`` None it is a palette manager only.
        """
        dialog = QDialog(self)
        dialog.setWindowTitle(
            f"Plot // {plot.get('name', 'Plot')}" if plot else "Plot color palette"
        )
        dialog.resize(560, 440)
        layout = QVBoxLayout(dialog)
        state = {"color": str((plot or {}).get("custom_color") or ""), "rows": list(palette_rows)}
        lsh = bool(plot) and str(plot.get("owner", "")).upper() == "LSH"
        default_color = OWNER_COLORS["LSH"]
        name = None
        if plot:
            form = QFormLayout()
            name = QLineEdit(str(plot.get("name", "")))
            form.addRow("Plot name", name)
            layout.addLayout(form)
            current_row = QHBoxLayout()
            current_row.addWidget(QLabel("Plot color"))
            current = QPushButton()
            current.setEnabled(False)
            current_row.addWidget(current, 1)
            custom = QPushButton("CUSTOM COLOR...")
            reset = QPushButton("USE DEFAULT")
            current_row.addWidget(custom)
            current_row.addWidget(reset)
            layout.addLayout(current_row)
            if not lsh:
                note = QLabel(
                    "Custom colors apply only while LSH holds a plot; this plot shows its "
                    "faction color. You can still manage the palette below."
                )
                note.setObjectName("muted")
                note.setWordWrap(True)
                layout.addWidget(note)
                custom.setEnabled(False)
                reset.setEnabled(False)

            def show_current():
                value = state["color"] or default_color
                current.setText(
                    f"{state['color'].upper()}" if state["color"] else f"DEFAULT ({default_color})"
                )
                current.setStyleSheet(self._swatch_style(value))

            def choose_custom():
                chosen = QColorDialog.getColor(
                    QColor(state["color"] or default_color), dialog, "Plot color"
                )
                if chosen.isValid():
                    state["color"] = chosen.name().upper()
                    show_current()

            def use_default():
                state["color"] = ""
                show_current()

            custom.clicked.connect(choose_custom)
            reset.clicked.connect(use_default)
            show_current()

        heading = QLabel("SHARED COLOR PALETTE")
        heading.setObjectName("eyebrow")
        layout.addWidget(heading)
        hint = QLabel(
            "Click a color to use it. Deleting a palette color returns the plots painted "
            "with it to their normal color; re-saving a name with a new color repaints them."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        swatch_host = QWidget()
        swatches = FlowLayout(swatch_host)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(swatch_host)
        layout.addWidget(scroll, 1)
        empty = QLabel("No saved colors yet.")
        empty.setObjectName("muted")
        layout.addWidget(empty)
        palette_buttons = QHBoxLayout()
        save_color = QPushButton("SAVE COLOR TO PALETTE...")
        palette_buttons.addWidget(save_color)
        palette_buttons.addStretch(1)
        layout.addLayout(palette_buttons)

        def render_palette(rows):
            state["rows"] = [_plain(row) for row in rows]
            while swatches.count():
                item = swatches.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            for row in state["rows"]:
                holder = QWidget()
                holder_layout = QHBoxLayout(holder)
                holder_layout.setContentsMargins(0, 0, 0, 0)
                holder_layout.setSpacing(2)
                use = QPushButton(f"{row['name']}  {str(row['hex_color']).upper()}")
                use.setStyleSheet(self._swatch_style(row["hex_color"]))
                use.setEnabled(lsh)
                use.setToolTip("Use this color" if lsh else "Only LSH plots use custom colors")
                use.clicked.connect(
                    lambda _checked=False, value=row["hex_color"]: (
                        state.__setitem__("color", str(value).upper()), show_current()
                    )
                )
                remove = QPushButton("×")
                remove.setFixedSize(28, use.sizeHint().height())
                remove.setStyleSheet("QPushButton { padding: 0px; font-size: 13pt; font-weight: 700; }")
                remove.setToolTip(f"Delete {row['name']} from the palette")
                remove.clicked.connect(
                    lambda _checked=False, entry=row: delete_color(entry)
                )
                holder_layout.addWidget(use)
                holder_layout.addWidget(remove)
                swatches.addWidget(holder)
            empty.setVisible(not state["rows"])

        def reload_palette(message=None):
            self._run(
                self.operations.saved_colors,
                lambda rows: (render_palette(rows), message and self.app_status_bar.showMessage(message, 6000)),
                "LOADING COLOR PALETTE",
            )

        def delete_color(entry):
            answer = QMessageBox.question(
                dialog, "Delete palette color",
                f"Delete '{entry['name']}' ({entry['hex_color']})? Plots painted with it "
                "go back to their normal color.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            if state["color"].upper() == str(entry["hex_color"]).upper():
                state["color"] = ""
                if plot:
                    show_current()

            def deleted(result):
                reset_count = int((result or {}).get("reset_plots", 0))
                reload_palette(
                    f"PALETTE COLOR DELETED // {reset_count} plot(s) back to normal color"
                )
                self.refresh_map()

            self._run(
                lambda: self.operations.delete_saved_color(int(entry["id"]), int(self.user["id"])),
                deleted, "DELETING PALETTE COLOR",
            )

        def save_to_palette():
            initial = QColor(state["color"] or default_color)
            if not plot or not state["color"]:
                chosen = QColorDialog.getColor(initial, dialog, "Palette color")
                if not chosen.isValid():
                    return
                initial = chosen
            label, accepted = QInputDialog.getText(
                dialog, "Save palette color", f"Name for {initial.name().upper()}:"
            )
            if not accepted or not label.strip():
                return
            color_value = initial.name().upper()

            def saved(result):
                count = int((result or {}).get("recoloured_plots", 0))
                reload_palette(
                    f"PALETTE COLOR SAVED // {label.strip()}"
                    + (f" // {count} plot(s) repainted" if count else "")
                )
                if count:
                    self.refresh_map()

            self._run(
                lambda: self.operations.add_saved_color(label.strip(), color_value, int(self.user["id"])),
                saved, "SAVING PALETTE COLOR",
            )

        save_color.clicked.connect(save_to_palette)
        if not plot:
            def show_current():
                return None
        render_palette(state["rows"])

        if plot:
            buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
            )
        else:
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted or not plot:
            return
        new_name = name.text().strip()
        if not new_name:
            QMessageBox.warning(self, "Plot", "Plot name is required.")
            return
        color_value = state["color"] if lsh else ""
        plot_id = int(plot["id"])
        self._remember_map_state(plot_id, f"rename/color of {plot.get('name', 'plot')}")
        self._run(
            lambda: self.operations.update_plot_details(
                plot_id, new_name, color_value, int(self.user["id"]),
            ),
            lambda _result: self.refresh_map(),
            "UPDATING PLOT",
        )

    def delete_map_plot(self):
        if not is_admin_role(self.user["role"]):
            QMessageBox.warning(
                self, "Access denied",
                "Only administrators can delete map plots.",
            )
            return
        plot = self._selected_map_plot()
        if not plot:
            QMessageBox.information(
                self, "Select a plot", "Select a plot before deleting it."
            )
            return
        plot_id = int(plot["id"])
        plot_name = str(plot.get("name", f"#{plot_id}"))
        answer = QMessageBox.question(
            self,
            "Delete map plot",
            f"Delete plot '{plot_name}'? Plots with mission or operation "
            "history cannot be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.operations.delete_plot(plot_id, int(self.user["id"])),
            lambda _result: self.refresh_map(),
            "DELETING MAP PLOT",
        )

    def edit_map_neighbors(self):
        plot = self._selected_map_plot()
        if not plot:
            QMessageBox.information(self, "Select a plot", "Select a plot before editing its neighbors.")
            return
        plot_id = int(plot["id"])

        def show_neighbors(result):
            rows, existing = result
            dialog = QDialog(self)
            dialog.setWindowTitle(f"Manual neighbors // {plot['name']}")
            layout = QVBoxLayout(dialog)
            choices = QListWidget()
            for other in rows:
                other_id = int(other["id"])
                if other_id == plot_id:
                    continue
                entry = QListWidgetItem(f"{other['name']}  //  #{other_id}")
                entry.setData(Qt.ItemDataRole.UserRole, other_id)
                entry.setFlags(entry.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                entry.setCheckState(
                    Qt.CheckState.Checked if other_id in existing else Qt.CheckState.Unchecked
                )
                choices.addItem(entry)
            layout.addWidget(choices)
            buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
            )
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
                return
            changes = [
                (int(choices.item(index).data(Qt.ItemDataRole.UserRole)),
                 choices.item(index).checkState() == Qt.CheckState.Checked)
                for index in range(choices.count())
            ]
            self._run(
                lambda: [
                    self.operations.set_manual_adjacency(plot_id, other_id, int(self.user["id"]), linked)
                    for other_id, linked in changes
                ],
                lambda _result: self.app_status_bar.showMessage("NEIGHBORS SAVED", 3000),
                "SAVING MANUAL NEIGHBORS",
            )

        self._run(
            lambda: (
                self.operations.list_plots(include_unrevealed=True),
                self.operations.manual_adjacency(plot_id),
            ),
            show_neighbors,
            "LOADING MAP NEIGHBORS",
        )

    def perform_map_action(self):
        action = self.map_action.currentData()
        npc_id = (
            self._selected_npc_id(self.map_npc)
            if is_admin_role(self.user["role"]) else None
        )
        if (
            is_admin_role(self.user["role"]) and npc_id is None
            and action != "complete_mission"
            and getattr(self, "_map_operation_active", False)
            and int(self.user["id"]) not in getattr(self, "_map_attendee_ids", {int(self.user["id"])})
        ):
            QMessageBox.information(
                self, "Choose who acts",
                "You are not an attendee of this operation, so PLAYER BP can't pay for it.\n"
                "Pick an NPC in the BP box next to ACTION to act for a faction.",
            )
            self.map_npc.setFocus()
            if self.map_npc.count() > 1:
                self.map_npc.showPopup()
            return
        if action in ("recon_government", "recon_enemy"):
            faction = "GOVERNMENT" if action == "recon_government" else "ENEMY"
            operation = lambda: self.operations.faction_recon(
                faction, int(self.user["id"]), npc_id=npc_id
            )
            self._run(operation, lambda result: self._action_complete(result), f"RECONNING {faction}")
            return
        plot = self._selected_map_plot()
        if not plot:
            QMessageBox.information(self, "Select a plot", "Select a plot before performing this action.")
            return
        plot_id = int(plot["id"])
        recon = self._manual_recon_state(plot_id)
        if action == "manual_recon" and recon is not None and not recon.get("available"):
            QMessageBox.information(
                self, "Manual recon unavailable",
                MANUAL_RECON_REASONS.get(str(recon.get("reason")), str(recon.get("reason"))) + ".",
            )
            return
        if action == "manual_recon":
            operation = lambda: self.operations.recon(
                plot_id, int(self.user["id"]), manual=True, npc_id=npc_id
            )
        elif action == "complete_mission":
            if not is_admin_role(self.user["role"]):
                QMessageBox.warning(self, "Access denied", "Only administrators can complete missions.")
                return
            territory_name = self._ask_conquest_name(self, plot)
            if territory_name is None:
                return
            operation = lambda: self.operations.complete_mission(
                plot_id, int(self.user["id"]), npc_id=npc_id, territory_name=territory_name
            )
        elif action in ("conquer", "defend"):
            success = True
            if action == "defend":
                success = QMessageBox.question(
                    self, "Defense result", "Did the defense succeed?"
                ) == QMessageBox.StandardButton.Yes
            operation = lambda: self.operations.perform_territory_action(
                plot_id, int(self.user["id"]), action.upper(), success=success,
                npc_id=npc_id,
            )
        else:
            operation = lambda: self.operations.extract_plot(
                plot_id, int(self.user["id"]), npc_id=npc_id
            )
        def completed(result):
            # The conquest renames the plot after its mission: the hook posts the new
            # name (the same call the phone service makes after its conquests).
            if action == "conquer" and self.operations.announce_capture(
                result, dict(plot, id=plot_id), int(self.user["id"]), on_error=self.webhookError.emit,
            ):
                self.app_status_bar.showMessage("CAPTURE POSTED TO DISCORD", 4000)
            self._action_complete(result)

        self._run(
            operation,
            completed,
            f"PERFORMING {action.replace('_', ' ').upper()}",
        )

    @staticmethod
    def _ask_conquest_name(parent, plot):
        """GM completing a mission: what the plot is called once LSH conquers
        it. Pre-filled with the mission title (just OK); empty keeps the
        plot's current name. None = cancelled."""
        plot = plot or {}
        title = str((plot.get("mission") or {}).get("title") or "").strip()
        current = str(plot.get("name") or "").strip()
        name, ok = QInputDialog.getText(
            parent, "Complete mission",
            "Name for this plot when LSH conquers it\n"
            f"(current name: {current or '-'}; leave empty to keep it):",
            QLineEdit.EchoMode.Normal, title or current,
        )
        return name.strip() if ok else None

    def _action_complete(self, result):
        # Any map action can change what manual recon allows: re-check.
        self._manual_recon = None
        if isinstance(result, dict):
            details = ", ".join(f"{key}: {value}" for key, value in result.items())
            self.app_status_bar.showMessage(details, 8000)
        self.refresh_map()

    def refresh_conversations(self):
        user_id = int(self.user["id"])
        purge_due = time.monotonic() - getattr(self, "_last_message_purge", -1e9) > 600
        if purge_due:
            self._last_message_purge = time.monotonic()

        def load_conversations():
            if purge_due:
                # 30-day chat retention (the old client did this on open;
                # the Qt client never did, so old messages piled up).
                self.operations.purge_expired_messages()
            return self._conversation_payload(user_id)

        ticket = self._unread_ticket()
        self._run(load_conversations, lambda result: self._show_conversations(result, ticket),
                  "LOADING CONVERSATIONS")

    def _conversation_payload(self, user_id):
        rows = self.operations.conversations(user_id)
        result = (
            rows,
            self.operations.online_user_ids(stale_after=25),
            self.operations.conversation_unread_summaries(user_id),
        )
        self._absorb_pictures([user_id] + [row["dm_user_id"] for row in rows if row["dm_user_id"] is not None])
        return result

    def _show_conversations(self, result, ticket=None):
        rows, online_user_ids, unread_summaries = result
        self._online_user_ids = set(online_user_ids)
        self._conversation_rows = [_plain(row) for row in rows]
        if ticket is not None and ticket < getattr(self, "_unread_shown_ticket", 0):
            unread_summaries = getattr(self, "_conversation_unread_summaries", None) or unread_summaries
        else:
            self._unread_shown_ticket = ticket or getattr(self, "_unread_shown_ticket", 0)
        self._conversation_unread_summaries = unread_summaries
        self._set_message_badge(unread_summaries)
        previous = self._selected_conversation
        self.conversation_list.blockSignals(True)
        self.conversation_list.clear()
        for item in self._conversation_rows:
            unread_count = int(
                unread_summaries.get(int(item["id"]), {}).get("unread_count", 0)
            )
            entry = QListWidgetItem()
            entry.setData(Qt.ItemDataRole.UserRole, int(item["id"]))
            entry.setData(
                Qt.ItemDataRole.UserRole + 1,
                item.get("conversation_type", "CHAT"),
            )
            entry.setData(Qt.ItemDataRole.UserRole + 2, unread_count)
            entry.setText(self._conversation_item_text(item, unread_summaries))
            entry.setIcon(QIcon(self._conversation_avatar(item)))
            self._style_conversation_item(entry, item)
            self.conversation_list.addItem(entry)
            if int(item["id"]) == previous:
                self.conversation_list.setCurrentItem(entry)
        self.conversation_list.blockSignals(False)
        online_count = sum(
            1 for row in self._conversation_rows
            if row.get("conversation_type") == "DM"
            and int(row.get("dm_user_id") or -1) in self._online_user_ids
        )
        self.conversation_summary.setText(
            f"{online_count} contact(s) online // {len(rows)} recent conversations"
        )
        self._filter_conversations(self.conversation_search.text())
        if self.conversation_list.currentRow() < 0 and self.conversation_list.count():
            self.conversation_list.setCurrentRow(0)
        self._show_own_picture()

    @staticmethod
    def _conversation_name(row):
        kind = row.get("conversation_type", "CHAT")
        return row.get("name") or row.get("dm_name") or f"{kind} #{row['id']}"

    def _conversation_item_text(self, row, unread_summaries=None):
        kind = row.get("conversation_type", "CHAT")
        name = self._conversation_name(row)
        if kind == "DM":
            online = int(row.get("dm_user_id") or -1) in getattr(
                self, "_online_user_ids", set()
            )
            entry_text = f"{'🟢' if online else '⚪'}  {name}  // {'ONLINE' if online else 'OFFLINE'}"
        elif kind == "SQUAD":
            entry_text = f"🛡️  SQUAD // {name}"
        else:
            entry_text = f"👥  GROUP // {name}"
        summaries = (
            getattr(self, "_conversation_unread_summaries", {})
            if unread_summaries is None else unread_summaries
        )
        unread = summaries.get(int(row["id"]), {})
        unread_count = int(unread.get("unread_count", 0))
        if unread_count:
            entry_text += f"\n🔴 {unread_count} NEW"
            timestamp = unread.get("latest_unread_at")
            if timestamp:
                # Was shown raw: '2026-11-18T06:12:00-03:00', in the sender's zone.
                entry_text += f"  // {self._message_time(timestamp)}"
        elif row.get("last_message_at"):
            entry_text += f"\nLAST MESSAGE  // {self._message_time(row['last_message_at'])}"
        return entry_text

    def _style_conversation_item(self, item, row):
        kind = row.get("conversation_type", "CHAT")
        online = (
            kind == "DM"
            and int(row.get("dm_user_id") or -1)
            in getattr(self, "_online_user_ids", set())
        )
        item.setForeground(QColor("#54f5a1" if online else "#d9e7de"))

    def _update_conversation_presence(self, online_user_ids):
        self._online_user_ids = set(online_user_ids)
        rows_by_id = {int(row["id"]): row for row in self._conversation_rows}
        for index in range(self.conversation_list.count()):
            item = self.conversation_list.item(index)
            row = rows_by_id.get(int(item.data(Qt.ItemDataRole.UserRole)))
            if row:
                item.setText(self._conversation_item_text(row))
                item.setIcon(QIcon(self._conversation_avatar(row)))      # (the online ring)
                self._style_conversation_item(item, row)
        online_count = sum(
            1 for row in self._conversation_rows
            if row.get("conversation_type") == "DM"
            and int(row.get("dm_user_id") or -1) in self._online_user_ids
        )
        self.conversation_summary.setText(
            f"{online_count} contact(s) online // {len(self._conversation_rows)} recent conversations"
        )
        if self._selected_conversation is not None:
            self._set_chat_header(self._selected_conversation)

    def _update_attendee_presence(self, online_user_ids):
        for index in range(self.map_attendees_table.rowCount()):
            user_item = self.map_attendees_table.item(index, 0)
            presence_item = self.map_attendees_table.item(index, 4)
            if not user_item or not presence_item:
                continue
            user_id = int(user_item.data(Qt.ItemDataRole.UserRole))
            presence_item.setText(
                "ONLINE" if user_id in online_user_ids else "OFFLINE"
            )

    def _update_unread_summaries(self, summaries):
        self._conversation_unread_summaries = summaries
        self._set_message_badge(summaries)
        # (the badge check also runs before the messenger was ever opened: no list yet)
        rows_by_id = {int(row["id"]): row for row in getattr(self, "_conversation_rows", [])}
        unknown = frozenset(int(key) for key in summaries or {}) - set(rows_by_id)
        if unknown and self.nav.currentRow() == 4 and unknown != getattr(self, "_conversations_reloaded_for", None):
            # 10.24.1: someone started a chat with you (a DM, a new group) while the
            # messenger was open: it only showed after leaving the page and coming back.
            self._conversations_reloaded_for = unknown
            self.refresh_conversations()
        for index in range(self.conversation_list.count()):
            item = self.conversation_list.item(index)
            conversation_id = int(item.data(Qt.ItemDataRole.UserRole))
            row = rows_by_id.get(conversation_id)
            if not row:
                continue
            summary = summaries.get(conversation_id, {})
            unread_count = int(summary.get("unread_count", 0))
            item.setData(Qt.ItemDataRole.UserRole + 2, unread_count)
            item.setText(self._conversation_item_text(row, summaries))

    def _filter_conversations(self, text):
        query = text.strip().casefold()
        for index in range(self.conversation_list.count()):
            item = self.conversation_list.item(index)
            item.setHidden(query not in item.text().casefold())

    def open_conversation(self, row):
        if row < 0:
            return
        item = self.conversation_list.item(row)
        conversation_id = int(item.data(Qt.ItemDataRole.UserRole))
        self._selected_conversation = conversation_id
        self._message_max_id = None   # polls wait for this conversation's first load
        self._conversation_load_started = time.monotonic()
        self.chat_typing.hide()
        self._set_chat_header(conversation_id)
        self._run(*self._chat_load(conversation_id), "LOADING MESSAGES")

    def _chat_load(self, conversation_id):
        """(operation, success) loading a chat. 10.24.1: opening a chat marks it read, but the
        MESSENGER badge and the chat's unread count kept the old number until the next new
        message somewhere: the load brings the new counts back."""
        ticket = self._unread_ticket()
        user_id = int(self.user["id"])

        def load():
            rows = self._load_conversation_messages(conversation_id)
            return rows, self.operations.conversation_unread_summaries(user_id)

        def show(result):
            rows, unread = result
            self._show_messages(rows, conversation_id)
            self._apply_unread(unread, ticket)

        return load, show

    def _unread_ticket(self):
        """A number for a request that will bring unread counts, taken when it starts."""
        self._unread_tickets = getattr(self, "_unread_tickets", 0) + 1
        return self._unread_tickets

    def _apply_unread(self, summaries, ticket):
        """Show unread counts unless newer ones (a request started later) are already shown.
        10.24.1: the chat poll, the badge check and the contact list each bring them; one read
        before you opened a chat, arriving last, put the old number back on the badge."""
        if summaries is None or ticket < getattr(self, "_unread_shown_ticket", 0):
            return
        self._unread_shown_ticket = ticket
        self._update_unread_summaries(summaries)

    def _load_conversation_messages(self, conversation_id):
        messages = self.operations.messages(
            conversation_id, int(self.user["id"])
        )
        self._absorb_pictures({int(_plain(row)["sender_id"]) for row in messages})
        self.operations.mark_conversation_read(
            conversation_id, int(self.user["id"])
        )
        return messages

    def _show_messages(self, rows, conversation_id=None):
        current = self._selected_conversation
        if conversation_id is not None and conversation_id != current:
            # Another conversation was clicked while this one loaded (its own
            # load was skipped as "already running"): these messages used to
            # be shown under the new conversation's name. Load that one now.
            if current is not None:
                self._run(*self._chat_load(current), "LOADING MESSAGES")
            return
        self._message_max_id = 0
        for row in rows:
            message = _plain(row)
            self._message_max_id = max(self._message_max_id, int(message["id"]))
        self._render_message_bubbles(rows)
        if self._selected_conversation is not None:
            self._set_chat_header(self._selected_conversation)

    def _set_chat_header(self, conversation_id):
        row = next(
            (row for row in self._conversation_rows
             if int(row["id"]) == int(conversation_id)),
            None,
        )
        if not row:
            self.chat_title.setText("Select a conversation")
            self.chat_presence.setText("")
            self.chat_avatar.setText("✉")
            return
        kind = row.get("conversation_type", "CHAT")
        self.chat_title.setText(self._conversation_name(row))
        if kind == "DM":
            online = int(row.get("dm_user_id") or -1) in self._online_user_ids
            self.chat_presence.setText("● ONLINE" if online else "● OFFLINE")
            self.chat_presence.setProperty("online", online)
        elif kind == "SQUAD":
            self.chat_presence.setText("SQUAD CONVERSATION")
            self.chat_presence.setProperty("online", False)
        else:
            self.chat_presence.setText("GROUP CONVERSATION")
            self.chat_presence.setProperty("online", False)
        self.chat_avatar.setPixmap(self._conversation_avatar(row, 42))
        self.chat_presence.style().unpolish(self.chat_presence)
        self.chat_presence.style().polish(self.chat_presence)

    @staticmethod
    def _clear_layout(layout):
        """Remove and delete everything in a layout, nested layouts included."""
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            elif item.layout() is not None:
                MainWindow._clear_layout(item.layout())

    @staticmethod
    def _message_time(value):
        """Sender's ISO timestamp -> this PC's local time, e.g. 13/11 09:00."""
        text = str(value or "")
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return text
        if moment.tzinfo is not None:
            moment = to_local(moment)          # (a date before 1970 crashed on Windows)
        today = datetime.now(moment.tzinfo).date() if moment.tzinfo else datetime.now().date()
        return moment.strftime("%H:%M") if moment.date() == today else moment.strftime("%d/%m %H:%M")

    def _new_message_container(self):
        self.message_contents = QWidget()
        self.message_bubble_layout = QVBoxLayout(self.message_contents)
        self.message_bubble_layout.setContentsMargins(10, 12, 10, 12)
        self.message_bubble_layout.setSpacing(8)

    def _render_message_bubbles(self, rows, append=False):
        if not hasattr(self, "_reaction_bars"):
            self._reaction_bars = {}
        old_container = None
        if not append:
            # 10.24.1: the chat is built in a new container off screen, put in at once, and the old
            # one goes whole. Opening a 100-message chat used to take ~0.5 s: each of its ~600
            # widgets was added on screen and each old one removed one by one (~21,000 events).
            old_container = self.message_scroll.takeWidget()
            self._new_message_container()
            self._reaction_bars = {}
            self._reactions_shown = {}
            self._bubble_avatars = []
            self._last_bubble_sender = None
        elif self.message_bubble_layout.count():
            self.message_bubble_layout.takeAt(
                self.message_bubble_layout.count() - 1
            )
        if not hasattr(self, "_bubble_avatars"):
            self._bubble_avatars = []
        conversation = next((row for row in getattr(self, "_conversation_rows", [])
                             if int(row["id"]) == int(self._selected_conversation or -1)), {})
        group_chat = bool(conversation) and conversation.get("conversation_type") != "DM"

        for row in rows:
            message = _plain(row)
            own_message = int(message["sender_id"]) == int(self.user["id"])
            bubble = QFrame()
            bubble.setObjectName("ownMessage" if own_message else "receivedMessage")
            bubble.setMaximumWidth(560)
            bubble_layout = QVBoxLayout(bubble)
            bubble_layout.setContentsMargins(12, 8, 12, 8)
            bubble_layout.setSpacing(3)
            sender = QLabel(
                "You" if own_message else str(message.get("display_name", "Contact"))
            )
            sender.setObjectName("messageSender")
            # Other people's text: never read as HTML (a message with
            # <span style="font-size:300px"> used to be rendered for everyone).
            sender.setTextFormat(Qt.TextFormat.PlainText)
            body = QLabel(str(message.get("message_text", "")))
            body.setTextFormat(Qt.TextFormat.PlainText)
            body.setObjectName("messageBody")
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            timestamp = QLabel(self._message_time(message.get("created_at", "")))
            timestamp.setToolTip(str(message.get("created_at", "")))
            timestamp.setObjectName("messageTimestamp")
            bubble_layout.addWidget(sender)
            bubble_layout.addWidget(body)
            _hide_unless(body, bool(str(message.get("message_text") or "").strip()))
            for attachment in message.get("attachments") or []:
                bubble_layout.addWidget(self._attachment_widget(attachment))
            bubble_layout.addWidget(timestamp, 0, Qt.AlignmentFlag.AlignRight)
            bubble.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            message_id = int(message["id"])
            bubble.customContextMenuRequested.connect(
                lambda pos, mid=message_id, widget=bubble: self._reaction_menu(mid, widget.mapToGlobal(pos))
            )
            row_layout = QHBoxLayout()
            row_layout.setContentsMargins(0, 0, 0, 0)
            column = QVBoxLayout()
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            column.addWidget(bubble)
            reactions = QWidget()
            reactions.setObjectName("messageReactions")
            reaction_layout = QHBoxLayout(reactions)
            reaction_layout.setContentsMargins(4, 0, 4, 0)
            reaction_layout.setSpacing(4)
            self._reaction_bars[message_id] = reaction_layout
            self._fill_reaction_bar(message_id, message.get("reactions") or [], own_message)
            column.addWidget(reactions, 0, Qt.AlignmentFlag.AlignRight if own_message else Qt.AlignmentFlag.AlignLeft)
            sender_id = int(message["sender_id"])
            if own_message:
                row_layout.addStretch(1)
                row_layout.addLayout(column)
            else:
                if group_chat:
                    # Like WhatsApp: who wrote it, on the first of their run.
                    picture = QLabel()
                    picture.setObjectName("messageAvatar")
                    picture.setFixedSize(30, 30)
                    if getattr(self, "_last_bubble_sender", None) != sender_id:
                        name = str(message.get("display_name") or "?")
                        picture.setPixmap(self._avatar(sender_id, name, 30))
                        self._bubble_avatars.append((picture, sender_id, name))
                    row_layout.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
                    row_layout.addSpacing(6)
                row_layout.addLayout(column)
                row_layout.addStretch(1)
            self._last_bubble_sender = sender_id
            self.message_bubble_layout.addLayout(row_layout)
        self.message_bubble_layout.addStretch(1)
        if not append:
            self.message_scroll.setWidget(self.message_contents)
            if old_container is not None:
                old_container.deleteLater()
        # Opening a chat, or your own new message, always lands on the newest
        # message; incoming messages follow only if you were already at the
        # bottom (reading history is not interrupted). The scroller keeps it
        # pinned while image previews and wrapped text finish laying out.
        own_new = any(int(_plain(row)["sender_id"]) == int(self.user["id"]) for row in rows)
        if not append or own_new or self.message_scroller.stick:
            self.message_scroller.stick = True
            animated = bool(append)
            QTimer.singleShot(0, self, lambda: self.message_scroller.scroll_to_bottom(animated))
        elif rows:
            self.app_status_bar.showMessage("NEW MESSAGE BELOW ▼", 3000)

    def send_message(self):
        attachments = list(getattr(self, "_pending_attachments", []))
        if self._selected_conversation is None or (
            not self.message_input.text().strip() and not attachments
        ):
            return
        text = self.message_input.text()
        conversation_id = self._selected_conversation
        user_id = int(self.user["id"])
        after_id = self._message_max_id

        def send():
            self.operations.send_message(conversation_id, user_id, text, attachments)
            if after_id is None:
                return None
            # 10.24.1: only what is new (yours + anything that came meanwhile):
            # it used to reload the last 100 messages and rebuild every bubble.
            rows = self.operations.messages_after(conversation_id, user_id, after_id)
            if rows:
                self.operations.mark_conversation_read(conversation_id, user_id)
            return rows

        self._run(
            send,
            lambda rows: self._after_send(text, attachments, rows, conversation_id),
            "SENDING MESSAGE" if not attachments else "SENDING FILES",
        )

    # ------------------------------------------------------ attachments
    def attach_files(self):
        if self._selected_conversation is None:
            QMessageBox.information(self, "Messenger", "Open a conversation first.")
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Attach files", "",
            "Images and files (*.png *.jpg *.jpeg *.gif *.webp *.bmp *.pdf *.txt *.zip *.*)",
        )
        for path in paths:
            try:
                self._add_pending_attachment(Path(path))
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Attach", f"{Path(path).name}: {exc}")
        self._render_pending_attachments()

    def _add_pending_attachment(self, path):
        import base64
        import mimetypes
        if len(self._pending_attachments) >= 4:
            raise ValueError("At most 4 files per message.")
        data = path.read_bytes()
        if len(data) > MAX_ATTACHMENT_BYTES:
            raise ValueError("Files must be under 8 MB.")
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        thumb = ""
        image = QImage.fromData(data)
        if not image.isNull():
            thumb = self._encode_image(image.scaled(
                280, 280, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            ), "JPEG", 80)
        self._pending_attachments.append({
            "file_name": path.name, "mime_type": mime, "size_bytes": len(data),
            "data_b64": base64.b64encode(data).decode("ascii"), "thumb_b64": thumb,
        })

    @staticmethod
    def _encode_image(image, fmt="JPEG", quality=82):
        import base64
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        payload = QByteArray()
        buffer = QBuffer(payload)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if fmt == "JPEG" and image.hasAlphaChannel():
            flat = QImage(image.size(), QImage.Format.Format_RGB32)
            flat.fill(QColor("#0b0f0d"))
            painter = QPainter(flat)
            painter.drawImage(0, 0, image)
            painter.end()
            image = flat
        image.save(buffer, fmt, quality)
        buffer.close()
        return base64.b64encode(bytes(payload)).decode("ascii")

    def _render_pending_attachments(self):
        self._clear_layout(self.pending_attachment_layout)
        for index, item in enumerate(self._pending_attachments):
            chip = QPushButton(f"✕  📎 {item['file_name']}  ({self._file_size(item['size_bytes'])})")
            chip.setToolTip("Remove from this message")
            chip.clicked.connect(lambda _checked=False, i=index: self._remove_pending_attachment(i))
            self.pending_attachment_layout.addWidget(chip)
        self.pending_attachment_layout.addStretch(1)
        self.pending_attachment_row.setVisible(bool(self._pending_attachments))

    def _remove_pending_attachment(self, index):
        if 0 <= index < len(self._pending_attachments):
            self._pending_attachments.pop(index)
        self._render_pending_attachments()

    @staticmethod
    def _file_size(size):
        size = int(size or 0)
        if size >= 1024 * 1024:
            return f"{size / (1024 * 1024):.1f} MB"
        return f"{max(1, size // 1024)} KB"

    def _attachment_widget(self, attachment):
        import base64
        name = str(attachment.get("file_name") or "file")
        attachment_id = int(attachment["id"])
        thumb = attachment.get("thumb_b64") or ""
        if thumb:
            pixmap = QPixmap()
            pixmap.loadFromData(base64.b64decode(thumb))
            if not pixmap.isNull():
                button = QPushButton()
                button.setObjectName("attachmentImage")
                button.setIcon(pixmap)
                button.setIconSize(pixmap.size())
                button.setFlat(True)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.setToolTip(_text_tip(f"{name} // click to open, right-click to save"))
                button.clicked.connect(lambda _c=False: self._open_attachment(attachment_id, name))
                button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                button.customContextMenuRequested.connect(
                    lambda _pos: self._open_attachment(attachment_id, name, save_as=True)
                )
                return button
        button = QPushButton(f"📎 {name}  ({self._file_size(attachment.get('size_bytes'))})")
        button.setObjectName("attachmentFile")
        button.setToolTip("Click to open, right-click to save")
        button.clicked.connect(lambda _c=False: self._open_attachment(attachment_id, name))
        button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        button.customContextMenuRequested.connect(
            lambda _pos: self._open_attachment(attachment_id, name, save_as=True)
        )
        return button

    # Clicking an attachment opens it with Windows' default program: for these
    # that means RUNNING it. They are saved instead (the user decides).
    RUNNABLE_EXTENSIONS = {
        ".exe", ".com", ".bat", ".cmd", ".msi", ".msp", ".msix", ".appx", ".scr", ".pif", ".cpl", ".dll",
        ".lnk", ".url", ".scf", ".inf", ".reg", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".ps1",
        ".psm1", ".psd1", ".hta", ".jar", ".msc", ".gadget", ".application", ".appref-ms", ".chm",
        ".iso", ".img", ".vhd", ".vhdx", ".xll", ".docm", ".xlsm", ".pptm", ".dotm", ".xltm", ".py",
        ".pyw", ".sh", ".settingcontent-ms", ".library-ms", ".search-ms",
    }

    @classmethod
    def _runs_when_opened(cls, name):
        return Path(str(name).strip().rstrip(". ")).suffix.lower() in cls.RUNNABLE_EXTENSIONS

    def _open_attachment(self, attachment_id, name, save_as=False):
        target = None
        if not save_as and self._runs_when_opened(name):
            QMessageBox.warning(
                self, "File not opened",
                f"{name} is a program or script: opening it would run it on this PC.\n"
                "Choose where to save it instead (only run it if you trust it).")
            save_as = True
        if save_as:
            target, _ = QFileDialog.getSaveFileName(self, "Save file", name)
            if not target:
                return
        user_id = int(self.user["id"])

        def done(result):
            import base64
            import os
            import tempfile
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            data = base64.b64decode(result["data_b64"])
            path = Path(target) if target else (
                Path(tempfile.gettempdir()) / "LSHDataBank" / "attachments"
                / f"{attachment_id}_{Path(result['file_name']).name}"
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            if target:
                self.app_status_bar.showMessage(f"Saved {path.name}", 5000)
            elif not os.environ.get("QT_QPA_PLATFORM") == "offscreen":
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

        self._run(lambda: self.operations.attachment_data(attachment_id, user_id), done, "DOWNLOADING FILE")

    # -------------------------------------------------------- reactions
    def _fill_reaction_bar(self, message_id, reactions, own_message=False):
        layout = getattr(self, "_reaction_bars", {}).get(int(message_id))
        if layout is None:
            return
        # 10.24.1: when anyone reacted, every bar of the chat (up to 100 messages)
        # was emptied and rebuilt; only the ones that changed are now.
        shown = self.__dict__.setdefault("_reactions_shown", {})
        if shown.get(int(message_id), (None, None))[0] is layout and shown[int(message_id)][1] == reactions:
            return
        shown[int(message_id)] = (layout, reactions)
        self._clear_layout(layout)
        for entry in reactions:
            button = QPushButton(f"{entry['emoji']} {entry['count']}")
            button.setObjectName("reactionChip")
            button.setCheckable(True)
            button.setChecked(bool(entry.get("mine")))
            button.setToolTip(", ".join(entry.get("names") or []))
            button.clicked.connect(
                lambda _c=False, emoji=entry["emoji"], mid=int(message_id): self.toggle_reaction(mid, emoji)
            )
            layout.addWidget(button)
        add = QPushButton("☺+")
        add.setObjectName("reactionAdd")
        add.setToolTip("React")
        add.clicked.connect(
            lambda _c=False, mid=int(message_id), widget=add: self._reaction_menu(
                mid, widget.mapToGlobal(widget.rect().bottomLeft()))
        )
        layout.addWidget(add)

    def _reaction_menu(self, message_id, global_pos):
        menu = QMenu(self)
        for emoji in REACTIONS:
            menu.addAction(emoji, lambda e=emoji: self.toggle_reaction(message_id, e))
        _exec_menu(menu, global_pos)

    def toggle_reaction(self, message_id, emoji):
        user_id = int(self.user["id"])
        self._run(
            lambda: self.operations.toggle_reaction(message_id, user_id, emoji),
            lambda summary: self._fill_reaction_bar(message_id, summary),
            # Per message + emoji: a quick reaction on ANOTHER message used to
            # replace this one in the queue (only the last one was saved).
            f"REACTING {message_id} {emoji}", quiet=True, queue=True,
        )

    def _publish_typing(self, text):
        """Tell the other members we're typing (at most every 3 s)."""
        conversation_id = self._selected_conversation
        if conversation_id is None:
            return
        typing = bool(text.strip())
        now = time.monotonic()
        last = getattr(self, "_typing_published", (None, False, 0.0))
        if last[:2] == (conversation_id, typing) and now - last[2] < 3:
            return
        self._typing_published = (conversation_id, typing, now)
        user_id = int(self.user["id"])
        # 10.24.1: on the refresh lane: pressing Enter right after typing used to
        # wait behind this ("QUEUED // SENDING MESSAGE").
        if self._poll("typing", lambda: self.operations.set_typing(conversation_id, user_id, typing),
                      lambda _result: None, "UPDATING TYPING") is False:
            self._typing_published = last          # not sent: the next key press tries again

    def _show_typing(self, names):
        names = [str(_plain(row).get("display_name") or "") for row in names or []]
        names = [name for name in names if name]
        if not names:
            self.chat_typing.hide()
            return
        who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        self.chat_typing.setText(f"{who} {'is' if len(names) == 1 else 'are'} typing...")
        self.chat_typing.show()

    def _after_send(self, sent_text=None, sent_attachments=None, new_rows=None, conversation_id=None):
        # Only what was SENT leaves the box: text typed (or files attached)
        # while the message was on its way used to be wiped with it.
        current = self.message_input.text()
        if sent_text is None or current == sent_text:
            self.message_input.clear()
        elif current.startswith(sent_text):
            self.message_input.setText(current[len(sent_text):].lstrip())
        if sent_attachments is None:
            self._pending_attachments = []
        else:
            sent_ids = {id(item) for item in sent_attachments}
            self._pending_attachments = [item for item in getattr(self, "_pending_attachments", [])
                                         if id(item) not in sent_ids]
        self._render_pending_attachments()
        self._typing_published = (None, False, 0.0)
        if new_rows is not None and conversation_id is not None \
                and conversation_id == self._selected_conversation and self._message_max_id is not None:
            self._append_new_messages(new_rows, conversation_id)
        else:
            self.open_conversation(self.conversation_list.currentRow())

    def _append_new_messages(self, rows, conversation_id):
        """Add the messages not on screen yet. 10.24.1: a poll that left before a
        reload / a send and came back after it drew the same messages twice."""
        shown = self._message_max_id
        rows = [row for row in rows or [] if int(_plain(row)["id"]) > shown]
        if not rows:
            return
        self._message_max_id = max(int(_plain(row)["id"]) for row in rows)
        self._render_message_bubbles(rows, append=True)
        latest_message = _plain(rows[-1])
        for conversation in self._conversation_rows:
            if int(conversation["id"]) == conversation_id:
                conversation["last_message_at"] = latest_message["created_at"]
                break

    def _mark_open_chat_read(self):
        """The window is looked at again: the open chat's messages that arrived
        while it was in the background count as read now."""
        try:
            conversation_id = self._selected_conversation
            if (
                conversation_id is None
                or self.nav.currentRow() != 4
                or self.workspace_tabs.currentIndex() != 0
                or not getattr(self.auth, "sessionActive", False)
            ):
                return
            user_id = int(self.user["id"])
        except (AttributeError, TypeError, KeyError):
            return                                     # still being built / signed out
        self._run(
            lambda: self.operations.mark_conversation_read(conversation_id, user_id),
            lambda _result: self._refresh_message_badge(),
            "MARKING MESSAGES READ", quiet=True, queue=True,   # never dropped behind a user request
        )

    def _poll_messages(self):
        if (
            self.workspace_tabs.currentIndex() != 0
            or self.nav.currentRow() != 4
            or (getattr(self.auth, "busy", False) and not self._poll_lane())
            or not getattr(self.auth, "sessionActive", False)
        ):
            return
        conversation_id = self._selected_conversation
        after_id = self._message_max_id
        if conversation_id is not None and after_id is None:
            # Still loading the conversation just opened. 10.22: a load that
            # failed or was dropped left the chat frozen until it was opened
            # again ("leave the messenger and come back"): load it again.
            started = getattr(self, "_conversation_load_started", None)
            if started is None or time.monotonic() - started > CHAT_RELOAD_SECONDS:
                self._conversation_load_started = time.monotonic()
                self._poll("messages-load", *self._chat_load(conversation_id), "LOADING MESSAGES")
            return
        user_id = int(self.user["id"])

        known_latest = getattr(self, "_message_token", None)
        known_reactions = getattr(self, "_reactions_token", {}).get(conversation_id)
        ticket = self._unread_ticket()
        mark_read = bool(self.isActiveWindow())      # read only when seen (GUI thread: the poll runs in a worker)

        def poll():
            result = self.operations.message_poll(
                user_id, conversation_id, after_id, known_latest, known_reactions,
                mark_read=mark_read,
            )
            senders = {int(_plain(row)["sender_id"]) for row in result.get("messages") or []}
            if senders - set(self._avatars.known()):
                self._absorb_pictures(senders)            # someone new in the chat
            return result

        def update(result):
            rows, unread = result["messages"], result["unread"]
            self._message_token = result["latest_message_id"]
            if conversation_id is not None and result.get("reactions_token") is not None:
                if not hasattr(self, "_reactions_token"):
                    self._reactions_token = {}
                self._reactions_token[conversation_id] = result["reactions_token"]
            if conversation_id == self._selected_conversation and result.get("reactions") is not None:
                for message_id in list(getattr(self, "_reaction_bars", {})):
                    self._fill_reaction_bar(message_id, result["reactions"].get(message_id, []))
            if conversation_id == self._selected_conversation:
                self._show_typing(result["typing"])
            if conversation_id == self._selected_conversation and rows and self._message_max_id is not None:
                self._append_new_messages(rows, conversation_id)
            if rows and not mark_read and self.isActiveWindow():
                self._mark_open_chat_read()       # this poll left while inactive; the window came back meanwhile
            if unread is not None:
                self._apply_unread(unread, ticket)

        def failed(error=None):
            self.app_status_bar.showMessage(
                "Message refresh failed" + (f": {error}" if error else ""), 5000
            )

        if self._poll_lane():
            self.auth.run_poll("messages", poll, update, failed)
        else:
            self.auth.run_background(poll, update, failed)

    def _poll_notifications(self):
        if (getattr(self.auth, "busy", False) and not self._poll_lane())                 or not getattr(self.auth, "sessionActive", False):
            return
        # Background poll: no status-bar flash and, if the database drops,
        # no modal error dialog. Only ids and counts travel unless they moved.
        user_id = int(self.user["id"])
        self._poll("activity", lambda: self.operations.activity_snapshot(user_id), self._activity_changed,
                   "CHECKING ACTIVITY")

    def _activity_changed(self, snapshot):
        previous, self._activity = self._activity, dict(snapshot or {})
        if "live_battle" in (snapshot or {}):
            self._live_battle_changed(snapshot.get("live_battle"))
        if is_admin_role(self.user["role"]):
            self._post_battle_events()
        if not previous:
            # First look after login: baseline + fill the badges.
            self._refresh_message_badge()
            self.refresh_notifications(quiet=True)
            return
        if snapshot.get("chats") != previous.get("chats") and self.nav.currentRow() == 4:
            self.refresh_conversations()      # 10.24.1: added to a chat (or left one) while the messenger is open
        if snapshot.get("latest_message_id") != previous.get("latest_message_id"):
            if self.nav.currentRow() != 4:
                self.app_status_bar.showMessage("NEW MESSAGE // open MESSENGER", 6000)
            self._refresh_message_badge()
        if (
            snapshot.get("latest_notification_id") != previous.get("latest_notification_id")
            or snapshot.get("unread_notifications") != previous.get("unread_notifications")
        ):
            if snapshot.get("latest_notification_id", 0) > previous.get("latest_notification_id", 0):
                self.app_status_bar.showMessage("NEW NOTIFICATION", 6000)
                if self.nav.currentRow() == 11:
                    # "Research complete" (an operation closed): the open tree
                    # used to keep showing it running until REFRESH.
                    self.refresh_research(quiet=True)
            self.refresh_notifications(quiet=True)

    def _refresh_message_badge(self):
        user_id = int(self.user["id"])
        ticket = self._unread_ticket()
        show = lambda summaries: self._apply_unread(summaries, ticket)   # noqa: E731
        if self._poll_lane():          # 10.24.1: beside the user's own request (it waited for it / took its slot)
            self._poll_latest("message-badge", lambda: self.operations.conversation_unread_summaries(user_id),
                              show, "CHECKING UNREAD MESSAGES")
            return
        self._run(
            lambda: self.operations.conversation_unread_summaries(user_id),
            show, "CHECKING UNREAD MESSAGES", quiet=True,
        )

    def _set_message_badge(self, summaries):
        total = sum(int((value or {}).get("unread_count", 0)) for value in (summaries or {}).values())
        self.nav.item(4).setText(f"MESSENGER ({total})" if total else "MESSENGER")

    def create_dm(self):
        self._run(self.operations.list_users, self._choose_dm_user, "LOADING USERS")

    def _choose_dm_user(self, rows):
        contacts = [row for row in rows if int(row["id"]) != int(self.user["id"]) and row["active"]]
        labels = [f"{row['display_name']} ({row['username']})" for row in contacts]
        if not labels:
            QMessageBox.information(self, "Messages", "No other active users are available.")
            return
        selected, ok = QInputDialog.getItem(self, "New direct message", "Contact", labels, 0, False)
        if not ok:
            return
        index = labels.index(selected)
        self._run(
            lambda: self.operations.dm_conversation(int(self.user["id"]), int(contacts[index]["id"])),
            lambda _result: self.refresh_conversations(),
            "OPENING CONVERSATION",
        )

    def _select_user_ids(self, title, users, exclude=()):
        excluded = set(map(int, exclude))
        available = [row for row in users if int(row["id"]) not in excluded and row["active"]]
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        layout = QVBoxLayout(dialog)
        choices = QListWidget()
        for user in available:
            item = QListWidgetItem(f"{user['display_name']} ({user['username']})")
            item.setData(Qt.ItemDataRole.UserRole, int(user["id"]))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            choices.addItem(item)
        layout.addWidget(choices)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if _exec_dialog(dialog) != QDialog.DialogCode.Accepted:
            return None
        return [
            int(choices.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(choices.count())
            if choices.item(index).checkState() == Qt.CheckState.Checked
        ]

    def create_group_chat(self):
        self._run(
            self.db.list_users,
            lambda users: self._create_group_chat_with_users(users),
            "LOADING USERS",
        )

    def _create_group_chat_with_users(self, users):
        name, ok = QInputDialog.getText(self, "New group chat", "Group name:")
        if not ok:
            return
        members = self._select_user_ids(
            "Choose group members", users, exclude=(int(self.user["id"]),)
        )
        if members is None:
            return
        self._run(
            lambda: self.operations.create_group_chat(
                name, int(self.user["id"]), members
            ),
            lambda _result: self.refresh_conversations(),
            "CREATING GROUP CHAT",
        )

    def open_squads(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Squads")
        dialog.resize(640, 450)
        layout = QVBoxLayout(dialog)
        squads = QListWidget()
        layout.addWidget(squads, 1)
        controls = QHBoxLayout()
        refresh = QPushButton("REFRESH")
        create = QPushButton("CREATE SQUAD")
        request = QPushButton("REQUEST TO JOIN")
        review = QPushButton("REVIEW MY REQUESTS")
        controls.addWidget(refresh)
        controls.addWidget(create)
        controls.addWidget(request)
        controls.addWidget(review)
        layout.addLayout(controls)
        state = {"rows": []}

        def load():
            self._run(
                lambda: self.operations.squads(int(self.user["id"])),
                lambda rows: self._populate_squads(squads, state, rows),
                "LOADING SQUADS",
            )

        def create_squad():
            if not is_admin_role(self.user["role"]) and int(self.user["clearance"]) < 4:
                QMessageBox.warning(self, "Access denied", "Squad creation requires clearance level 4 or administrator role.")
                return
            self._run(self.db.list_users, lambda users: self._create_squad_with_users(users, load), "LOADING USERS")

        def request_join():
            row = squads.currentRow()
            if row < 0:
                QMessageBox.information(dialog, "Squads", "Select a squad first.")
                return
            squad = state["rows"][row]
            text, ok = QInputDialog.getText(dialog, "Request squad membership", "Request message:")
            if not ok:
                return
            self._run(
                lambda: self.operations.request_squad_join(
                    int(squad["id"]), int(self.user["id"]), text
                ),
                lambda _result: QMessageBox.information(dialog, "Squads", "Request submitted."),
                "SENDING SQUAD REQUEST",
            )

        def review_requests():
            self._run(
                lambda: self.operations.pending_squad_requests(int(self.user["id"])),
                lambda rows: self._review_squad_request_rows(rows, load),
                "LOADING SQUAD REQUESTS",
            )

        refresh.clicked.connect(load)
        create.clicked.connect(create_squad)
        request.clicked.connect(request_join)
        review.clicked.connect(review_requests)
        self._squad_dialogs = getattr(self, "_squad_dialogs", [])
        self._squad_dialogs.append(dialog)
        dialog.finished.connect(lambda _result, item=dialog: self._forget_squad_dialog(item))
        load()
        dialog.show()

    @staticmethod
    def _populate_squads(widget, state, rows):
        state["rows"] = [_plain(row) for row in rows]
        widget.clear()
        for row in rows:
            membership = "MEMBER" if int(row["is_member"]) else "OPEN"
            widget.addItem(f"{row['name']} // {row['member_count']} MEMBERS // {membership}")

    def _forget_squad_dialog(self, dialog):
        if dialog in getattr(self, "_squad_dialogs", []):
            self._squad_dialogs.remove(dialog)
        dialog.deleteLater()

    def _create_squad_with_users(self, users, on_saved):
        name, ok = QInputDialog.getText(self, "Create squad", "Squad name:")
        if not ok:
            return
        members = self._select_user_ids("Choose squad members", users)
        if members is None:
            return
        creator_id = int(self.user["id"])
        if not is_admin_role(self.user["role"]):
            members.append(creator_id)
        members = sorted(set(members))
        if not members:
            QMessageBox.information(self, "Squad", "Select at least one squad member.")
            return
        eligible_users = [
            row for row in users
            if int(row["id"]) in members
        ]
        labels = [f"{row['display_name']} ({row['username']})" for row in eligible_users]
        leader_label, ok = QInputDialog.getItem(
            self, "Squad leader", "Operations leader", labels, 0, False
        )
        if not ok:
            return
        leader_id = int(eligible_users[labels.index(leader_label)]["id"])
        self._run(
            lambda: self.operations.create_squad(name, creator_id, members, leader_id),
            lambda _result: (self.refresh_conversations(), on_saved()),
            "CREATING SQUAD",
        )

    def _review_squad_request_rows(self, rows, on_saved):
        if not rows:
            QMessageBox.information(self, "Squad requests", "There are no pending requests for your squads.")
            return
        labels = [
            f"#{row['id']} // {row['squad_name']} // {row['display_name']} // {row['request_text']}"
            for row in rows
        ]
        selected, ok = QInputDialog.getItem(self, "Squad requests", "Request", labels, 0, False)
        if not ok:
            return
        request = rows[labels.index(selected)]
        approve = QMessageBox.question(
            self, "Review squad request", "Approve this membership request? No rejects it."
        ) == QMessageBox.StandardButton.Yes
        self._run(
            lambda: self.operations.respond_squad_join(
                int(request["id"]), int(self.user["id"]), approve
            ),
            lambda _result: on_saved(),
            f"REVIEWING SQUAD REQUEST #{request['id']}",
        )

    def _selected_conversation_id(self):
        item = self.conversation_list.currentItem()
        return int(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def show_conversation_members(self):
        conversation_id = self._selected_conversation_id()
        if conversation_id is None:
            QMessageBox.information(self, "Messages", "Select a conversation first.")
            return
        self._run(
            lambda: self.operations.conversation_members(
                conversation_id, int(self.user["id"])
            ),
            lambda rows: QMessageBox.information(
                self, "Conversation members",
                "\n".join(f"{row['display_name']} ({row['username']})" for row in rows),
            ),
            "LOADING CONVERSATION MEMBERS",
        )

    def leave_conversation(self):
        item = self.conversation_list.currentItem()
        conversation_id = self._selected_conversation_id()
        if not item or conversation_id is None:
            QMessageBox.information(self, "Messages", "Select a group or squad first.")
            return
        if not item.text().startswith(("GROUP //", "SQUAD //")):
            QMessageBox.information(self, "Messages", "Only group chats and squads can be left.")
            return
        if QMessageBox.question(self, "Leave conversation", "Leave this group or squad?") != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.operations.leave_conversation(conversation_id, int(self.user["id"])),
            lambda _result: self.refresh_conversations(),
            "LEAVING CONVERSATION",
        )

    def delete_conversation(self):
        item = self.conversation_list.currentItem()
        conversation_id = self._selected_conversation_id()
        if not item or conversation_id is None:
            QMessageBox.information(self, "Messages", "Select a group or squad first.")
            return
        if not item.text().startswith(("GROUP //", "SQUAD //")):
            QMessageBox.information(self, "Messages", "Only groups and squads can be deleted.")
            return
        if QMessageBox.question(self, "Delete conversation", "Permanently delete this group or squad and its messages?") != QMessageBox.StandardButton.Yes:
            return
        self._run(
            lambda: self.operations.delete_conversation(conversation_id, int(self.user["id"])),
            lambda _result: self.refresh_conversations(),
            "DELETING CONVERSATION",
        )

    def closeEvent(self, event):
        self.crt_sounds.stop()
        self.poll_timer.stop()
        self.notification_timer.stop()
        self.presence_timer.stop()
        QApplication.instance().removeEventFilter(self)
        super().closeEvent(event)


def _scrollbar_colors(accent, line):
    """(handle, handle on hover) of the scroll bars: the theme's accent, see-through."""
    color = QColor(accent) if QColor(accent).isValid() else QColor(line)
    return (f"rgba({color.red()}, {color.green()}, {color.blue()}, 85)",
            f"rgba({color.red()}, {color.green()}, {color.blue()}, 190)")


def install_styles(app: QApplication, theme_name="Classic Green", themes=None):
    app.setStyle("Fusion")
    theme = (themes or THEMES).get(theme_name, THEMES["Classic Green"])
    bg, panel = theme["bg"], theme["panel"]
    accent, text, muted, line, button = (
        theme["accent"], theme["text"], theme["muted"], theme["line"], theme["button"]
    )
    handle, handle_hover = _scrollbar_colors(accent, line)
    app.setStyleSheet(f"""
        QWidget {{ background: {bg}; color: {text}; font-family: 'Segoe UI'; font-size: 10pt; }}
        QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 1px 2px 0; border: 0; }}
        QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0 2px 1px 2px; border: 0; }}
        QScrollBar::handle:vertical {{ background: {handle}; min-height: 32px; border-radius: 4px;
            margin: 0 2px 0 2px; }}
        QScrollBar::handle:horizontal {{ background: {handle}; min-width: 32px; border-radius: 4px;
            margin: 2px 0 2px 0; }}
        QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover,
        QScrollBar::handle:vertical:pressed, QScrollBar::handle:horizontal:pressed {{ background: {handle_hover}; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: 0; background: none; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
        QAbstractScrollArea::corner {{ background: transparent; border: 0; }}
        QMainWindow#lshMainWindow, QWidget#crtMonitor {{ background: transparent; }}
        QLabel {{ background: transparent; }}
        #sidebar {{ background: {panel}; border-right: 1px solid {line}; }}
        #title {{ color: {accent}; font-size: 24pt; font-weight: 700; }}
        #windowTitleBar {{ background: {panel}; border-bottom: 1px solid {line}; }}
        #windowTitle {{ color: {accent}; font-size: 9pt; font-weight: 600; }}
        QPushButton#minimizeButton, QPushButton#maximizeButton, QPushButton#closeButton {{
            border: 0; border-radius: 2px; padding: 0; background: transparent;
        }}
        QPushButton#minimizeButton:hover, QPushButton#maximizeButton:hover {{
            background: {button}; color: {accent};
        }}
        QPushButton#closeButton:hover {{ background: #b8323e; color: #ffffff; }}
        #pageTitle {{ background: {panel}; border-bottom: 1px solid {line}; font-size: 12pt; font-weight: 600; }}
        #sectionTitle {{ color: {accent}; font-size: 15pt; font-weight: 600; }}
        #mapBpBalance {{ color: {accent}; background: {panel}; border: 1px solid {line}; border-radius: 4px; padding: 9px 14px; font-size: 11pt; font-weight: 700; }}
        QFrame#settingsPanel {{ background: {panel}; border: 1px solid {line}; border-radius: 5px; }}
        QFrame#settingsPanel QLabel {{ background: transparent; }}
        QSlider::groove:horizontal {{ height: 6px; background: {line}; border-radius: 3px; }}
        QSlider::handle:horizontal {{ width: 14px; margin: -5px 0; border-radius: 7px; background: {accent}; }}
        QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 3px; }}
        QTabWidget#mapSideTabs::pane {{ border: 1px solid {line}; }}
        QTabWidget#mapSideTabs QTabBar::tab {{ padding: 5px 8px; margin-right: 2px; }}
        #messengerBanner {{ background: {panel}; border: 1px solid {line}; border-top: 3px solid #1687d9; }}
        #messengerBanner QLabel, #messengerContacts QLabel, #messengerChatHeader QLabel {{ background: transparent; }}
        #messengerLogo {{ color: #1687d9; font-size: 20pt; font-weight: 700; }}
        #messengerTitle {{ color: #1687d9; font-size: 12pt; font-weight: 700; }}
        #messengerOnline {{ color: #32c96a; font-weight: 700; }}
        #messengerContacts {{ background: {panel}; border: 1px solid {line}; }}
        #messengerSectionHeading {{ color: #1687d9; font-weight: 700; }}
        QListWidget#messengerContactList::item {{ padding: 12px 8px; border-bottom: 1px solid {line}; }}
        QListWidget#messengerContactList::item:selected {{ background: {button}; border-left: 3px solid #1687d9; }}
        #messengerChatHeader {{ background: {panel}; border-bottom: 2px solid #1687d9; }}
        #messengerAvatar {{ color: #1687d9; font-size: 22pt; min-width: 42px; }}
        #messengerChatTitle {{ color: {accent}; font-size: 11pt; font-weight: 600; }}
        #messengerChatPresence {{ color: {muted}; font-size: 9pt; }}
        #messengerChatPresence[online="true"] {{ color: #32c96a; }}
        #messengerTyping {{ color: #1687d9; font-size: 9pt; font-style: italic; }}
        #eyebrow {{ color: {muted}; letter-spacing: 2px; }}
        #status {{ color: #d2a85d; }}
        #operationStatus {{ color: {accent}; font-size: 12pt; font-weight: 700; }}
        #appStatus {{ color: {accent}; font-size: 9pt; padding: 0 8px; }}
        #muted {{ color: {muted}; }}
        QPlainTextEdit#consoleOutput, QLineEdit#consoleInput {{ background: #050806; color: {accent}; border: 1px solid {line}; font-family: Consolas, monospace; font-size: 11pt; }}
        QTabWidget::pane {{ border: 1px solid {line}; }}
        QTabBar::tab {{ background: {panel}; color: {muted}; padding: 9px 18px; border: 1px solid {line}; }}
        QTabBar::tab:selected {{ color: {accent}; background: {button}; border-bottom-color: {accent}; }}
        QListWidget#nav {{ border: 0; background: transparent; outline: 0; }}
        QListWidget#nav::item {{ padding: 11px 9px; border-radius: 4px; color: {muted}; }}
        QListWidget#nav::item:selected {{ background: {button}; color: {accent}; }}
        QListWidget#arsenalList::item, QListWidget#loadoutList::item {{
            padding: 3px; border-bottom: 1px solid {line};
        }}
        QListWidget#arsenalList::item:selected,
        QListWidget#loadoutList::item:selected {{
            background: {button}; border: 1px solid {accent};
        }}
        QFrame#economyItemRow {{ background: {panel}; }}
        QLabel#economyItemName {{ color: {accent}; font-weight: 600; }}
        QScrollArea#messageTranscript {{ border: 1px solid {line}; background: {bg}; }}
        QFrame#ownMessage {{ background: {button}; border: 1px solid {accent}; border-radius: 10px; }}
        QFrame#receivedMessage {{ background: {panel}; border: 1px solid {line}; border-radius: 10px; }}
        QLabel#messageSender {{ color: {accent}; font-weight: 600; }}
        QLabel#messageTimestamp {{ color: {muted}; font-size: 8pt; }}
        QLabel#messageBody {{ background: transparent; }}
        QPushButton#reactionChip {{ padding: 1px 8px; border-radius: 10px; background: {panel}; font-size: 9pt; }}
        QPushButton#reactionChip:checked {{ border-color: {accent}; color: {accent}; background: {button}; }}
        QPushButton#reactionAdd {{ padding: 1px 7px; border-radius: 10px; color: {muted}; background: transparent; border: 1px dashed {line}; font-size: 8pt; }}
        QPushButton#attachmentImage {{ padding: 3px; border: 1px solid {line}; background: {bg}; }}
        QPushButton#attachmentFile {{ text-align: left; padding: 5px 9px; }}
        QFrame#battleBanner {{ background: {panel}; border: 1px solid {line}; border-left: 4px solid {accent}; }}
        QLabel#battleBannerTitle {{ color: {accent}; font-size: 15pt; font-weight: 700; }}
        QLabel#battleBannerTurn {{ color: {text}; font-size: 11pt; font-weight: 600; }}
        QFrame#battleBanner[alert="true"] {{ background: {accent}; border-color: {accent}; }}
        QFrame#battleBanner[alert="true"] QLabel {{ color: {bg}; }}
        QPushButton#vitalButton {{ padding: 3px 4px; min-width: 34px; }}
        QFrame#battleMeBox {{ background: {panel}; border: 1px solid {accent}; border-radius: 6px; }}
        QLabel#battleMeName {{ color: {accent}; font-size: 12pt; font-weight: 700; }}
        QPushButton#rollInitiative {{ background: {accent}; color: {bg}; font-weight: 700; padding: 10px; }}
        QPushButton#rollInitiative:hover {{ color: {bg}; border-color: {text}; }}
        QPushButton#conditionChip {{ padding: 2px 8px; border-radius: 9px; color: #ffb36b; border-color: #8a5a2a; font-size: 8pt; }}
        QFrame#fichaCard {{ background: {panel}; border: 1px solid {line}; border-radius: 6px; }}
        QLabel#fichaName {{ color: {accent}; font-size: 16pt; font-weight: 700; }}
        QLabel#fichaSection {{ color: {muted}; font-weight: 700; letter-spacing: 1px; }}
        QLabel#rollResult {{ color: {accent}; font-weight: 600; padding: 6px; border: 1px dashed {line}; }}
        QPushButton {{ background: {button}; color: {text}; border: 1px solid {line}; border-radius: 4px; padding: 8px 12px; }}
        QPushButton:hover {{ border-color: {accent}; color: {accent}; }}
        QPushButton:disabled {{ color: #557363; }}
        QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QListWidget, QTableWidget {{ background: {panel}; border: 1px solid {line}; border-radius: 3px; padding: 6px; selection-background-color: {button}; }}
        QHeaderView::section {{ background: {button}; color: {muted}; border: 0; border-bottom: 1px solid {line}; padding: 7px; }}
        QTableWidget {{ gridline-color: {line}; }}
        QStatusBar#appStatusBar {{
            background: {panel}; color: {muted}; border-top: 1px solid {line};
            min-height: 24px; padding-left: 6px;
        }}
        QStatusBar#appStatusBar::item {{ border: 0; }}
    """)

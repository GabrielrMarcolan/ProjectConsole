
import sys
import tkinter as tk
from pathlib import Path
from tkinter import font, messagebox
from tkinter.scrolledtext import ScrolledText
import ctypes
import re
import textwrap
import threading
import urllib.request
import urllib.parse
import concurrent.futures
import gzip
import json
import time
import random
from datetime import datetime
from PIL import Image, ImageSequence

APP_NAME = "LSH DATA BANK"
BUILD = "10.1.5"



# ============================================================
# COLORS
# ============================================================

BG = "#070B09"
PANEL = "#0D1511"
PANEL_LIGHT = "#111E17"

GREEN = "#54F5A1"
GREEN_DIM = "#2D9B69"
CYAN = "#54DDF5"
WHITE = "#D9E7DE"
MUTED = "#779587"
YELLOW = "#F0CA70"
RED = "#FF6868"
FIELD_VALUE = "#D9E7DE"

TYPE_DELAY = 15
TYPE_BATCH_SIZE = 3

# On Windows, custom chrome delegates movement to the OS with an asynchronous
# WM_NCLBUTTONDOWN post. Do not use SendMessage here: its synchronous native
# move loop re-enters the Tk callback and was unstable for secondary dialogs.

# ============================================================
# FILE PATHS
# ============================================================

if getattr(sys, "frozen", False):
    # PyInstaller: files bundled inside the executable.
    BASE_DIR = Path(sys._MEIPASS) / "app"
else:
    BASE_DIR = Path(__file__).resolve().parent

LORE_DIR = BASE_DIR / "lore"

from database import (
    ADMIN_ROLES, LSHDatabase, DIVISIONS, RANKS, USER_RANKS,
    CREDIT_GRADES, CLEARANCES, DOC_TYPES, is_admin_role,
)
from postgres_connection import (
    PostgreSQLConnectionError, check_postgresql_connection, connection_settings,
    is_allowed_without_database, load_app_preferences, save_app_preferences,
    remembered_login, save_remembered_login,
)
from setup_wizard import show_database_setup
if __package__:
    from .map_view import MapWindow, StandaloneAdminTools
    from .operations import OperationService
else:
    from map_view import MapWindow, StandaloneAdminTools
    from operations import OperationService


def get_database(connection_state_callback=None, initialize=False):
    dsn, sslmode, sslrootcert = connection_settings()
    if not dsn:
        return None
    return LSHDatabase(
        dsn=dsn,
        sslmode=sslmode,
        sslrootcert=sslrootcert,
        initialize=initialize,
        connection_state_callback=connection_state_callback,
    )


def safe_database_error(exc):
    if isinstance(exc, (PostgreSQLConnectionError, ValueError)):
        return str(exc)
    if getattr(exc, "sqlstate", None) == "42501":
        return "The PostgreSQL role lacks permission to create or access application tables in its schema."
    return f"Database operation failed ({type(exc).__name__})."


def get_icon_path():
    """Return the bundled app icon in both source and PyInstaller builds."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "icon.ico"
    return Path(__file__).resolve().parent.parent / "icon.ico"


def apply_window_icon(window):
    """Give every Tk/Toplevel window the same icon as the main application."""
    icon_path = get_icon_path()
    if icon_path.is_file():
        try:
            window.iconbitmap(str(icon_path))
        except tk.TclError:
            # Some platforms/window managers do not support .ico files.
            pass


class CRTDisplayEffect:
    """Click-through CRT raster and application-wide phosphor color themes."""
    COLOR_KEY = "#ff00ff"
    PALETTES = {
        "Classic Green": dict(BG="#070B09", PANEL="#0D1511", PANEL_LIGHT="#111E17", GREEN="#54F5A1", GREEN_DIM="#2D9B69", CYAN="#54DDF5", WHITE="#D9E7DE", MUTED="#779587", YELLOW="#F0CA70", RED="#FF6868", FIELD_VALUE="#D9E7DE", line="#07110B", glow="#244B32", roll="#8CFFB0", trail="#4DBB78"),
        "Amber Terminal": dict(BG="#100A04", PANEL="#211307", PANEL_LIGHT="#321D0A", GREEN="#FFBD59", GREEN_DIM="#B87528", CYAN="#FFE0A1", WHITE="#FFF0D6", MUTED="#B99A72", YELLOW="#FFE16B", RED="#FF7468", FIELD_VALUE="#FFF0D6", line="#1A0F05", glow="#63390F", roll="#FFF0B0", trail="#E9A447"),
        "Ice Blue": dict(BG="#050C12", PANEL="#0A1923", PANEL_LIGHT="#102633", GREEN="#75DFFF", GREEN_DIM="#3186A5", CYAN="#A9F1FF", WHITE="#E0F7FF", MUTED="#779EAE", YELLOW="#F6D77A", RED="#FF788C", FIELD_VALUE="#E0F7FF", line="#06121A", glow="#16465B", roll="#D2FAFF", trail="#51BBD8"),
        "Violet Neon": dict(BG="#0C0612", PANEL="#190D22", PANEL_LIGHT="#271335", GREEN="#D6A0FF", GREEN_DIM="#8B55B7", CYAN="#8DEBFF", WHITE="#F1E3FF", MUTED="#A58BB7", YELLOW="#F9D27C", RED="#FF779D", FIELD_VALUE="#F1E3FF", line="#100817", glow="#422054", roll="#F4D8FF", trail="#AD69D8"),
        "Cyberpunk": dict(BG="#100611", PANEL="#1E0A20", PANEL_LIGHT="#30102F", GREEN="#FF65D4", GREEN_DIM="#B43D91", CYAN="#58F4FF", WHITE="#FFE7F9", MUTED="#B58AAE", YELLOW="#F8E56B", RED="#FF625F", FIELD_VALUE="#FFE7F9", line="#14071A", glow="#532052", roll="#FFF0FC", trail="#F05CCB"),
        "Ruby Phosphor": dict(BG="#100506", PANEL="#210A0D", PANEL_LIGHT="#341116", GREEN="#FF7785", GREEN_DIM="#B33C4C", CYAN="#FFB3C1", WHITE="#FFE8EB", MUTED="#B88A91", YELLOW="#FFD477", RED="#FF514F", FIELD_VALUE="#FFE8EB", line="#18070A", glow="#5C1725", roll="#FFDDE3", trail="#E6536B"),
        "Monochrome": dict(BG="#08090A", PANEL="#141618", PANEL_LIGHT="#202326", GREEN="#E7ECEF", GREEN_DIM="#8D969D", CYAN="#C1D8E5", WHITE="#FFFFFF", MUTED="#9CA7AE", YELLOW="#F2D58A", RED="#FF7777", FIELD_VALUE="#FFFFFF", line="#090B0D", glow="#343B40", roll="#FFFFFF", trail="#AEBBC3"),
    }
    THEME_KEYS = ("BG", "PANEL", "PANEL_LIGHT", "GREEN", "GREEN_DIM", "CYAN", "WHITE", "MUTED", "YELLOW", "RED", "FIELD_VALUE")

    def __init__(self, root):
        self.root, self.enabled, self.animations = root, False, False
        self.palette = "Classic Green"
        self.overlay = self.canvas = None
        self._window_overlays = {}
        self._last_size = None
        self._roll_y = 0
        self._roll_items = []
        self._after_id = None
        self._animation_after_id = None
        self._animation_frame = 0
        self._foreground_hwnd = None
        self._active_target = None
        self._last_overlay_geometry = None
        self._bound_windows = set()
        self._last_window_scan = 0.0
        # Do not create native overlay windows or start a polling loop unless
        # the user explicitly enables the CRT filter in Preferences.

    def _create_overlay(self):
        """Create a separate click-through CRT layer for every app window.

        A single overlay cannot cover two independently moving top-levels. The
        old active-window model therefore made the effect appear to jump between
        the console and Operations. Each window now owns a lightweight layer.
        """
        try:
            self._ensure_overlay(self.root)
            self._bind_toplevel_events()
            self._after_id = self.root.after(1200, self._tick)
        except (tk.TclError, AttributeError, OSError):
            self.overlay = self.canvas = None

    def _ensure_overlay(self, target):
        key = id(target)
        if key in self._window_overlays:
            return self._window_overlays[key]
        overlay = tk.Toplevel(self.root)
        try:
            overlay.transient(target)
        except tk.TclError:
            pass
        overlay.withdraw()
        overlay.overrideredirect(True)
        overlay.configure(bg=self.COLOR_KEY)
        overlay.attributes("-transparentcolor", self.COLOR_KEY)
        canvas = tk.Canvas(overlay, bg=self.COLOR_KEY, bd=0, highlightthickness=0,
                           relief="flat", takefocus=False)
        canvas.pack(fill="both", expand=True)
        overlay.update_idletasks()
        hwnd = int(overlay.winfo_id())
        user32 = ctypes.windll.user32
        get_long, set_long = user32.GetWindowLongPtrW, user32.SetWindowLongPtrW
        get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        set_long.restype = ctypes.c_ssize_t
        user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetAncestor.restype = ctypes.c_void_p
        user32.SetLayeredWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_ubyte, ctypes.c_uint]
        hwnd = user32.GetAncestor(hwnd, 2) or hwnd
        # Layered + click-through + toolwindow + no-activate.
        set_long(hwnd, -20, get_long(hwnd, -20) | 0x00080000 | 0x00000020 | 0x00000080 | 0x08000000)
        # A much lighter raster tint than the previous 82/255 opacity.
        user32.SetLayeredWindowAttributes(hwnd, 0x00FF00FF, 38, 0x00000003)
        self._window_overlays[key] = (target, overlay, canvas, None)
        if target is self.root:
            self.overlay, self.canvas = overlay, canvas
        return self._window_overlays[key]

    def _bind_toplevel_events(self):
        """Bind geometry/focus events once per app window for immediate tracking."""
        try:
            windows = self._all_toplevels()
        except tk.TclError:
            return
        for window in windows:
            if window is self.overlay:
                continue
            key = id(window)
            if key in self._bound_windows:
                continue
            try:
                window.bind("<Configure>", self._on_window_configure, add="+")
                window.bind("<FocusIn>", self._on_window_focus, add="+")
                window.bind("<Map>", self._on_window_focus, add="+")
                self._bound_windows.add(key)
            except tk.TclError:
                pass

    def _window_is_foreground(self, window):
        if sys.platform != "win32":
            return True
        try:
            user32 = ctypes.windll.user32
            user32.GetForegroundWindow.restype = ctypes.c_void_p
            user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            user32.GetAncestor.restype = ctypes.c_void_p
            foreground = user32.GetForegroundWindow()
            if not foreground:
                return False
            fg_root = user32.GetAncestor(foreground, 2) or foreground
            hwnd = int(window.winfo_id())
            window_root = user32.GetAncestor(hwnd, 2) or hwnd
            return window_root == fg_root
        except (AttributeError, OSError, tk.TclError, ValueError):
            return False

    def _position_overlay(self, target):
        """Keep the target's own transparent CRT layer aligned to that window."""
        if not self.enabled or target is None:
            return
        try:
            if not target.winfo_exists():
                return
            if not target.winfo_viewable():
                existing = self._window_overlays.get(id(target))
                if existing:
                    try: existing[1].withdraw()
                    except tk.TclError: pass
                return
            entry = self._ensure_overlay(target)
            _target, overlay, canvas, last_geometry = entry
            x, y = target.winfo_rootx(), target.winfo_rooty()
            width, height = target.winfo_width(), target.winfo_height()
            if width <= 1 or height <= 1:
                return
            geometry = (x, y, width, height, self.palette)
            if geometry != last_geometry:
                overlay.geometry(f"{width}x{height}+{x}+{y}")
                if not overlay.winfo_viewable():
                    overlay.deiconify()
                if last_geometry is None or geometry[2:] != last_geometry[2:]:
                    self._draw(width, height, canvas)
                self._window_overlays[id(target)] = (target, overlay, canvas, geometry)
            self._active_target = target
        except tk.TclError:
            self._window_overlays.pop(id(target), None)

    def _on_window_configure(self, event):
        try:
            window = event.widget
            if self.enabled and window is not self.overlay and isinstance(window, (tk.Tk, tk.Toplevel)):
                self._position_overlay(window)
        except (tk.TclError, AttributeError):
            pass

    def _on_window_focus(self, event=None):
        if not self.enabled:
            return
        try:
            widget = event.widget if event is not None else None
            if widget is None:
                return
            try:
                window = widget.winfo_toplevel()
            except tk.TclError:
                return
            if not isinstance(window, (tk.Tk, tk.Toplevel)):
                return
            if window is not self.overlay and self._window_is_foreground(window):
                # FocusIn identifies the actual Tk top-level being interacted
                # with. Keep it selected during subsequent owner Configure events.
                self._active_target = window
                self._position_overlay(window)
        except (tk.TclError, AttributeError):
            pass

    def _all_toplevels(self):
        """Recursively find all Tk top-levels, including nested/modal dialogs."""
        result=[self.root]; seen=set()
        def walk(widget):
            try: children=widget.winfo_children()
            except tk.TclError: return
            for child in children:
                if id(child) in seen: continue
                seen.add(id(child))
                if isinstance(child,tk.Toplevel) and all(child is not item[1] for item in self._window_overlays.values()): result.append(child)
                if all(child is not item[1] for item in self._window_overlays.values()): walk(child)
        walk(self.root)
        return result

    def _apply_ui_palette(self, name):
        palette = self.PALETTES.get(name, self.PALETTES["Classic Green"])
        # Map every known palette color back to its semantic role so switching
        # palettes works repeatedly, not just from the original green theme.
        color_roles = {}
        for theme in self.PALETTES.values():
            for role in self.THEME_KEYS:
                color_roles.setdefault(theme[role].lower(), role)
        # Legacy accent literals used by older command-window widgets map to
        # semantic roles as well, so those controls change theme too.
        color_roles.update({"#26382e": "PANEL_LIGHT", "#24553d": "GREEN_DIM",
                            "#172b20": "PANEL_LIGHT", "#24553d": "GREEN_DIM",
                            "#1d4733": "GREEN_DIM", "#b9d5c4": "WHITE",
                            "#ffffff": "WHITE", "#183728": "PANEL_LIGHT",
                            "#294b39": "GREEN_DIM", "#ff6868": "RED",
                            "#ff69b4": "GREEN", "#c69aff": "CYAN"})
        new = {role: palette[role] for role in self.THEME_KEYS}
        globals().update(new)

        # These modules keep their own constants. Update them too, so windows
        # created AFTER changing the palette use the selected colors at creation.
        module_aliases = {
            "map_view": {"BG": "BACKGROUND", "WHITE": "TEXT", "FIELD_VALUE": "TEXT"},
            "setup_wizard": {"BG": "BG"},
        }
        for module_name, aliases in module_aliases.items():
            for loaded_name, module in tuple(sys.modules.items()):
                if loaded_name == module_name or loaded_name.endswith("." + module_name):
                    for role in self.THEME_KEYS:
                        target_name = aliases.get(role, role)
                        if hasattr(module, target_name):
                            try:
                                setattr(module, target_name, new[role])
                            except (AttributeError, TypeError):
                                pass

        def recolor(widget):
            try:
                if isinstance(widget, tk.Canvas):
                    for item in widget.find_all():
                        cfg = widget.itemconfig(item)
                        changes = {}
                        for option in ("fill", "outline", "activefill", "activeoutline"):
                            if option in cfg:
                                current = str(cfg[option][-1]).lower()
                                role = color_roles.get(current)
                                if role:
                                    changes[option] = new[role]
                        if changes:
                            try: widget.itemconfigure(item, **changes)
                            except tk.TclError: pass
                if isinstance(widget, tk.Text):
                    for tag in widget.tag_names():
                        try:
                            cfg = widget.tag_configure(tag)
                            changes = {}
                            for option in ("foreground", "background"):
                                if option in cfg:
                                    role = color_roles.get(str(cfg[option][-1]).lower())
                                    if role: changes[option] = new[role]
                            if changes: widget.tag_configure(tag, **changes)
                        except tk.TclError: pass
                for option in ("bg", "background", "fg", "foreground", "activebackground",
                               "activeforeground", "highlightbackground", "highlightcolor",
                               "insertbackground", "selectbackground", "selectforeground",
                               "disabledforeground", "troughcolor"):
                    try:
                        role = color_roles.get(str(widget.cget(option)).lower())
                        if role: widget.configure(**{option: new[role]})
                    except (tk.TclError, TypeError): pass
                for child in widget.winfo_children(): recolor(child)
            except tk.TclError:
                pass

        for top in self._all_toplevels():
            recolor(top)
        self._last_size = None
        for target, _overlay, canvas, _geometry in tuple(self._window_overlays.values()):
            try:
                width, height = target.winfo_width(), target.winfo_height()
                if width > 1 and height > 1:
                    self._draw(width, height, canvas)
                    self._window_overlays[id(target)] = (target, _overlay, canvas, None)
            except tk.TclError:
                pass

    def configure(self, enabled=None, animations=None, palette=None):
        if enabled is not None: self.enabled=bool(enabled)
        if animations is not None: self.animations=bool(animations)
        if palette in self.PALETTES:
            changed=palette != self.palette; self.palette=palette
            if changed: self._apply_ui_palette(palette); self._last_size=None
        if not self.enabled:
            self._last_overlay_geometry = None
            for timer_name in ("_after_id", "_animation_after_id"):
                timer_id = getattr(self, timer_name, None)
                if timer_id is not None:
                    try: self.root.after_cancel(timer_id)
                    except tk.TclError: pass
                    setattr(self, timer_name, None)
            for _target, overlay, _canvas, _geometry in self._window_overlays.values():
                try: overlay.withdraw()
                except tk.TclError: pass
        elif sys.platform == "win32":
            # Start tracking lazily on first enable, and restart it after the
            # user re-enables the filter. No hidden 700 ms polling while off.
            if self._after_id is None:
                self._create_overlay()
            for target in self._all_toplevels():
                self._position_overlay(target)
            if self.animations and self._animation_after_id is None:
                self._animation_after_id = self.root.after(180, self._animate_tick)
            elif not self.animations:
                if self._animation_after_id is not None:
                    try: self.root.after_cancel(self._animation_after_id)
                    except tk.TclError: pass
                    self._animation_after_id = None
                for _target, _overlay, canvas, _geometry in self._window_overlays.values():
                    try: canvas.delete("crt-motion")
                    except tk.TclError: pass

    def _active_window(self):
        if sys.platform == "win32":
            try:
                user32 = ctypes.windll.user32
                user32.GetForegroundWindow.restype = ctypes.c_void_p
                user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                user32.GetAncestor.restype = ctypes.c_void_p
                foreground = user32.GetForegroundWindow()
                if foreground:
                    fg_root = user32.GetAncestor(foreground, 2) or foreground
                    if foreground == self._foreground_hwnd:
                        cached = self._active_target
                        try:
                            if cached is not None and cached.winfo_exists() and cached.winfo_viewable() and cached is not self.overlay:
                                hwnd = int(cached.winfo_id())
                                root_hwnd = user32.GetAncestor(hwnd, 2) or hwnd
                                if root_hwnd == fg_root:
                                    return cached
                        except (tk.TclError, OSError, ValueError):
                            pass
                    self._foreground_hwnd = foreground
                    windows = self._all_toplevels()
                    # First pass: exact native top-level match. The old code
                    # accepted the root ancestor on its first pass, so the main
                    # window often stole the overlay from Operations/Messages.
                    for window in windows:
                        if window is self.overlay:
                            continue
                        try:
                            if not window.winfo_exists() or not window.winfo_viewable(): continue
                            hwnd = int(window.winfo_id())
                            if hwnd == foreground:
                                self._active_target = window
                                return window
                        except (tk.TclError, OSError, ValueError):
                            continue
                    # Second pass: compare root HWNDs, preferring the most recently
                    # focused top-level if several Tk wrappers share native ancestry.
                    candidates = []
                    for window in windows:
                        if window is self.overlay:
                            continue
                        try:
                            if not window.winfo_exists() or not window.winfo_viewable(): continue
                            hwnd = int(window.winfo_id())
                            root_hwnd = user32.GetAncestor(hwnd, 2) or hwnd
                            if root_hwnd == fg_root:
                                candidates.append(window)
                        except (tk.TclError, OSError, ValueError):
                            continue
                    if candidates:
                        self._active_target = candidates[-1]
                        return self._active_target
                    self._active_target = None
                    return None
            except (tk.TclError, AttributeError, OSError):
                pass
        try:
            focused = self.root.focus_get()
            return focused.winfo_toplevel() if focused is not None else self.root
        except tk.TclError:
            return self.root

    def _draw(self, width, height, canvas=None):
        canvas = canvas or self.canvas
        if canvas is None:
            return
        canvas.delete("crt")
        palette = self.PALETTES.get(self.palette, self.PALETTES["Classic Green"])

        # Dense but inexpensive raster: a single canvas primitive per scanline.
        for y in range(2, height, 4):
            canvas.create_line(0, y, width, y, fill=palette["line"], width=1, tags=("crt",))

        # Subtle glass edge and vignette. These are visual cues; a true CRT
        # barrel warp requires transforming the rendered pixels, not an overlay.
        edge = palette["line"]
        for inset in (2, 5, 9):
            canvas.create_rectangle(inset, inset, max(inset, width-inset),
                                    max(inset, height-inset), outline=edge,
                                    width=1, tags=("crt",))
        corner = min(34, max(12, min(width, height)//18))
        for x, y, start, extent in (
            (0, 0, 0, 90), (width, 0, 90, 90),
            (width, height, 180, 90), (0, height, 270, 90),
        ):
            canvas.create_arc(x-corner, y-corner, x+corner, y+corner,
                              start=start, extent=extent, style="arc",
                              outline=edge, width=2, tags=("crt",))

        # A faint static phosphor/chroma fringe. Kept sparse so it does not
        # obscure small terminal text or create a constant RGB halo.
        for y in range(18, height, 47):
            x = (y * 17) % max(1, width-70)
            canvas.create_line(x, y, x+28, y, fill="#FF5365", width=1,
                               tags=("crt",))
            canvas.create_line(x+2, y+1, x+30, y+1, fill="#43DFFF", width=1,
                               tags=("crt",))

    def _animate_tick(self):
        """Draw occasional low-cost VHS tracking artifacts, never a full redraw."""
        try:
            if not self.enabled or not self.animations or not self.root.winfo_exists():
                self._animation_after_id = None
                return
            self._animation_frame += 1
            for _target, _overlay, canvas, _geometry in tuple(self._window_overlays.values()):
                try:
                    if not canvas.winfo_exists() or not canvas.winfo_viewable():
                        continue
                    canvas.delete("crt-motion")
                    width = max(1, canvas.winfo_width())
                    height = max(1, canvas.winfo_height())
                    # Most frames are calm; every few frames a short tracking tear appears.
                    if random.random() < 0.32:
                        band_y = random.randint(8, max(9, height-10))
                        band_h = random.choice((1, 2, 3, 5))
                        offset = random.randint(-10, 18)
                        canvas.create_rectangle(0, band_y, width, band_y+band_h,
                                                fill="#D9E7DE", outline="",
                                                stipple="gray50", tags=("crt-motion",))
                        canvas.create_line(max(0, offset), band_y-1,
                                            min(width, width//2+offset), band_y-1,
                                            fill="#FF5268", width=1, tags=("crt-motion",))
                        canvas.create_line(max(0, offset+3), band_y+band_h,
                                            min(width, width//2+offset+3), band_y+band_h,
                                            fill="#42DFFF", width=1, tags=("crt-motion",))
                    # Tiny bursts of horizontal RF noise, limited to a few fragments.
                    if random.random() < 0.22:
                        for _ in range(3):
                            y = random.randint(4, max(5, height-5))
                            x = random.randint(0, max(0, width-90))
                            length = random.randint(12, min(90, width))
                            color = random.choice(("#FF5365", "#43DFFF", "#D9E7DE"))
                            canvas.create_line(x, y, min(width, x+length), y,
                                               fill=color, width=1, tags=("crt-motion",))
                except tk.TclError:
                    continue
            self._animation_after_id = self.root.after(180, self._animate_tick)
        except tk.TclError:
            self._animation_after_id = None

    def _tick(self):
        try:
            if not self.root.winfo_exists():
                return
            if time.monotonic() - self._last_window_scan >= 2.5:
                self._bind_toplevel_events()
                self._last_window_scan = time.monotonic()
            if self.enabled:
                live = {}
                for target in self._all_toplevels():
                    if target is self.overlay:
                        continue
                    key = id(target)
                    live[key] = target
                    self._position_overlay(target)
                # Hide overlays for closed/unmapped windows without touching the
                # layers belonging to other visible windows.
                for key, (target, overlay, canvas, geometry) in tuple(self._window_overlays.items()):
                    if key not in live:
                        try: overlay.withdraw()
                        except tk.TclError: pass
                        self._window_overlays.pop(key, None)
                # Root aliases remain valid after palette updates.
            else:
                for _target, overlay, _canvas, _geometry in self._window_overlays.values():
                    try:
                        if overlay.winfo_viewable(): overlay.withdraw()
                    except tk.TclError:
                        pass
            if self._after_id is None:
                self._after_id = self.root.after(1200, self._tick)
        except tk.TclError:
            self._after_id = None

    def close(self):
        for timer_name in ("_after_id", "_animation_after_id"):
            timer_id = getattr(self, timer_name, None)
            if timer_id is not None:
                try: self.root.after_cancel(timer_id)
                except tk.TclError: pass
                setattr(self, timer_name, None)
        for _target, overlay, _canvas, _geometry in tuple(self._window_overlays.values()):
            try: overlay.destroy()
            except tk.TclError: pass
        self._window_overlays.clear()
        self.overlay = self.canvas = None


def ensure_main_window_in_taskbar(window, main=True, resizable=True):
    """Apply a native captionless Windows frame to an LSH top-level.

    Keep all windows as genuine Windows top-levels (never overrideredirect on
    Windows). The main window gets a taskbar button; transient dialogs get the
    tool-window style and remain owned by their parent. This preserves native
    move/resize/focus behavior while Tk draws the LSH title bar.
    """
    if sys.platform != "win32":
        return
    try:
        window.update_idletasks()
        hwnd = int(window.winfo_id())
        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetAncestor.restype = ctypes.c_void_p
        user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.SetWindowPos.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, ctypes.c_uint,
        ]
        user32.SetWindowPos.restype = ctypes.c_int

        # Resolve from this widget's HWND, not the window title: multiple app
        # instances can have identical dialog titles.
        top_hwnd = user32.GetAncestor(hwnd, 2) or hwnd
        GWL_STYLE = -16
        GWL_EXSTYLE = -20
        WS_CAPTION = 0x00C00000
        WS_BORDER = 0x00800000
        WS_DLGFRAME = 0x00400000
        WS_THICKFRAME = 0x00040000
        WS_MINIMIZEBOX = 0x00020000
        WS_MAXIMIZEBOX = 0x00010000
        WS_SYSMENU = 0x00080000
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_WINDOWEDGE = 0x00000100
        WS_EX_CLIENTEDGE = 0x00000200

        style = user32.GetWindowLongPtrW(top_hwnd, GWL_STYLE)
        # Keep the normal native window lifecycle, removing only the caption.
        # Main window remains resizable/minimizable/maximizable; dialog sizing
        # follows its requested resizable flag.
        # Remove the entire native caption/frame; Tk draws the themed title bar.
        # Keep WS_THICKFRAME separately for native resizing.
        style &= ~(WS_CAPTION | WS_BORDER | WS_DLGFRAME)
        # Keep the custom borderless maximize behavior: the main window may
        # cover the taskbar when maximized. Native thick-frame styling caused
        # an unwanted white strip along the top on some Windows configurations.
        style &= ~WS_THICKFRAME
        style |= WS_SYSMENU
        if main:
            style |= WS_MINIMIZEBOX | WS_MAXIMIZEBOX
        else:
            style &= ~(WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
        user32.SetWindowLongPtrW(top_hwnd, GWL_STYLE, style)
        exstyle = user32.GetWindowLongPtrW(top_hwnd, GWL_EXSTYLE)
        # These extended edge styles can leave a bright native strip even
        # after WS_CAPTION/WS_BORDER are removed. Tk's custom chrome supplies
        # the visible border instead.
        exstyle &= ~(WS_EX_WINDOWEDGE | WS_EX_CLIENTEDGE)
        if main:
            exstyle = (exstyle & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        else:
            exstyle = (exstyle & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW
        user32.SetWindowLongPtrW(top_hwnd, GWL_EXSTYLE, exstyle)

        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020
        user32.SetWindowPos(
            top_hwnd, None, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        # Windows 11 can leave a thin bright DWM border around captionless
        # windows. Match it to the LSH background so there is no white streak.
        try:
            dwmapi = ctypes.windll.dwmapi
            border_color = ctypes.c_int(0x00090B07)  # Match the native resize border to the LSH background
            caption_color = ctypes.c_int(0x00090B07)
            dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(top_hwnd), 34,
                                         ctypes.byref(border_color), ctypes.sizeof(border_color))
            dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(top_hwnd), 35,
                                         ctypes.byref(caption_color), ctypes.sizeof(caption_color))
        except (AttributeError, OSError, TypeError):
            pass
    except (AttributeError, OSError, tk.TclError, ValueError):
        # Non-fatal: retain a usable application if a Windows API is unavailable.
        pass


def activate_modal_dialog(dialog, parent=None):
    """Map and activate a themed dialog before applying its modal grab.

    A grab by itself does not raise a Windows window. Activating only after the
    form is fully built avoids dialogs opening behind the main terminal or
    stealing input before their widgets exist.
    """
    try:
        dialog.update_idletasks()
        if parent is not None and parent.winfo_exists():
            try:
                dialog.transient(parent)
            except tk.TclError:
                pass
            dialog.lift(parent)
        else:
            dialog.lift()
        dialog.deiconify()
        # A native Windows Toplevel may be above its owner without being the
        # active foreground window.  Force activation before installing the
        # grab so keyboard input cannot remain attached to the owner.
        if sys.platform == "win32":
            dialog.focus_force()
        else:
            dialog.focus_set()
        dialog.grab_set()
    except tk.TclError:
        pass


def _raise_dialog_if_alive(dialog, parent=None):
    try:
        if not dialog.winfo_exists():
            return
        if parent is not None and parent.winfo_exists():
            dialog.lift(parent)
        else:
            dialog.lift()
        # Don't force focus here - allow user to interact with form inputs
    except tk.TclError:
        pass


def close_modal_dialog(dialog, parent=None):
    """Release any Tk grab before closing a modal and return input to its parent.

    Custom overrideredirect windows can occasionally leave a stale grab on
    Windows. That makes the main window appear frozen: clicks and even the
    custom close button are routed to the now-hidden dialog. Always release
    the grab explicitly and restore parent focus after the dialog is gone.
    """
    try:
        if dialog.winfo_exists():
            try:
                dialog.grab_release()
            except tk.TclError:
                pass
            dialog.destroy()
    except tk.TclError:
        pass

    if parent is not None:
        def restore_parent():
            try:
                if not parent.winfo_exists():
                    return
                # Release any stale grab that might be on the parent
                try:
                    grabbed = parent.grab_current()
                    if grabbed is not None and grabbed.winfo_toplevel() is parent:
                        grabbed.grab_release()
                except tk.TclError:
                    pass
                # Restore the parent without overriding an active playback
                # lock.  Re-enabling the command entry here used to make it
                # possible to type while the archive typewriter was running,
                # especially after Alt+Tab returned to the application.
                parent.lift()
                parent.focus_force()
                # A nested form (validation, template field editor, etc.)
                # temporarily replaces its parent's grab. Restore that modal
                # boundary after the child is destroyed; otherwise the main
                # window becomes clickable behind the still-open form.
                if isinstance(parent, tk.Toplevel):
                    try:
                        parent.grab_set()
                    except tk.TclError:
                        pass
                app = getattr(parent, "_lsh_application", None)
                if app is not None:
                    try:
                        if app.is_typing:
                            app.command_entry.configure(state="disabled")
                        else:
                            app.command_entry.configure(state="normal")
                            app.command_entry.focus_force()
                    except (tk.TclError, AttributeError):
                        pass
            except (tk.TclError, AttributeError):
                pass
        try:
            restore_parent()
        except (tk.TclError, AttributeError):
            pass

def apply_custom_chrome(window, title, main=False, resizable=True):
    """Replace the OS title bar with an LSH-styled title bar and controls."""
    try:
        # Windows dialogs must remain native top-levels.  An overrideredirect
        # Toplevel is omitted from normal ownership/activation, which makes a
        # modal appear behind the main window after Alt+Tab and can strand its
        # grab.  The Win32 frame helper removes the native caption after map;
        # only non-Windows child dialogs use Tk's lightweight chrome.
        use_native_frame = sys.platform == "win32"
        window.overrideredirect(False if (main or use_native_frame) else True)
    except tk.TclError:
        return

    bar = tk.Frame(window, bg=PANEL, height=36,
                   highlightbackground=GREEN_DIM, highlightthickness=1)
    bar.pack(side="top", fill="x")
    bar.pack_propagate(False)

    brand = tk.Label(bar, text="⬡  LSH  //  " + title.upper(),
                     bg=PANEL, fg=GREEN, font=("Consolas", 9, "bold"),
                     anchor="w", padx=12)
    brand.pack(side="left", fill="both", expand=True)
    if sys.platform == "win32" and not main:
        try:
            window.attributes("-alpha", 0.0)
        except tk.TclError:
            pass

    # The main window starts locked; LSHApplication unlocks it once boot is done.
    window._lsh_drag_locked = bool(main)

    def drag_is_locked():
        if getattr(window, "_lsh_drag_locked", False):
            return True
        # Also block moving while the typewriter/archive playback is running.
        app = getattr(window, "_lsh_application", None)
        return bool(app is not None and getattr(app, "is_typing", False))

    def start_drag(event):
        if event.widget not in (bar, brand):
            return "break"
        if drag_is_locked():
            return "break"

        # Let Windows run its native move loop so DWM handles redraws instead
        # of Tk repeatedly relocating a captionless window with geometry().
        # PostMessageW is deliberately asynchronous; SendMessageW would enter
        # the modal move loop inside this Tk callback and previously crashed
        # some secondary windows during repeated dragging.
        if sys.platform == "win32":
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                user32.GetAncestor.restype = ctypes.c_void_p
                user32.ReleaseCapture.argtypes = []
                user32.ReleaseCapture.restype = ctypes.c_int
                user32.PostMessageW.argtypes = [
                    ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
                ]
                user32.PostMessageW.restype = ctypes.c_int
                hwnd = user32.GetAncestor(ctypes.c_void_p(window.winfo_id()), 2)
                if hwnd:
                    # WM_NCLBUTTONDOWN / HTCAPTION asks the OS to own movement.
                    user32.ReleaseCapture()
                    posted = user32.PostMessageW(hwnd, 0x00A1, 2, 0)
                    if posted:
                        window._lsh_native_drag = True
                        return "break"
            except (AttributeError, OSError, tk.TclError, ValueError):
                # Keep the app usable if a Windows API is unavailable.
                pass

        # Safe fallback for non-Windows systems or failed native dispatch.
        window._lsh_native_drag = False
        window._lsh_drag_x = event.x_root - window.winfo_x()
        window._lsh_drag_y = event.y_root - window.winfo_y()
        return "break"

    def drag_window(event):
        """Use native Windows movement; Tk geometry is only a fallback."""
        if getattr(window, "_lsh_native_drag", False):
            return "break"
        if drag_is_locked() or getattr(window, "_lsh_drag_x", None) is None:
            return "break"
        try:
            if window.winfo_exists():
                x = event.x_root - window._lsh_drag_x
                y = event.y_root - window._lsh_drag_y
                window.geometry(f"+{x}+{y}")
        except (tk.TclError, AttributeError):
            window._lsh_drag_x = None
            window._lsh_drag_y = None
        return "break"

    def end_drag(_event=None):
        window._lsh_drag_x = None
        window._lsh_drag_y = None
        window._lsh_native_drag = False

    for item in (bar, brand):
        item.bind("<ButtonPress-1>", start_drag)
        # Windows' asynchronous native move loop provides smooth redraws;
        # other platforms retain direct Tk geometry movement.
        item.bind("<B1-Motion>", drag_window)
        item.bind("<ButtonRelease-1>", end_drag)
        if main:
            item.bind("<Double-Button-1>",
                      lambda _e: None if drag_is_locked() else toggle_maximize())

    def control(text, command, hover=PANEL_LIGHT, fg=WHITE, width=4):
        button = tk.Label(bar, text=text, bg=PANEL, fg=fg,
                          font=("Consolas", 11, "bold"), width=width,
                          cursor="hand2")
        button.pack(side="right", fill="y")
        button.bind("<Enter>", lambda _e: button.configure(bg=hover))
        button.bind("<Leave>", lambda _e: button.configure(bg=PANEL))
        button.bind("<Button-1>", lambda _e: command())
        return button

    def close_window():
        try:
            if window.winfo_exists():
                callback = getattr(window, "_lsh_close_callback", None)
                if callback is not None:
                    callback()
                else:
                    close_modal_dialog(window, getattr(window, "master", None))
        except tk.TclError:
            pass

    if main:
        state = {"maximized": False, "geometry": None}

        def toggle_maximize():
            if drag_is_locked():
                # For main window, allow toggle_maximize to work even when locked
                # This ensures that clicking/dragging on the topbar can unmaximize
                if sys.platform == "win32" and getattr(window, "_lsh_main_window", False):
                    try:
                        if state["maximized"]:
                            window.state('normal')
                            state["maximized"] = False
                            state["geometry"] = None
                        else:
                            try:
                                window.state('zoomed')
                            except tk.TclError:
                                # Fallback for cases where 'zoomed' fails
                                state["geometry"] = window.geometry()
                            state["maximized"] = True
                    except tk.TclError:
                        pass
                return
            if not state["maximized"]:
                state["maximized"] = True
                try:
                    window.state('zoomed')
                except tk.TclError:
                    # Fallback for cases where 'zoomed' fails - preserve geometry for unmaximize
                    state["geometry"] = window.geometry()
            else:
                try:
                    window.state('normal')
                except tk.TclError:
                    pass
                if state["geometry"]:
                    window.geometry(state["geometry"])
                state["maximized"] = False

        def minimize_window():
            try:
                window.iconify()
            except tk.TclError:
                pass

        # Apply the correct native frame after mapping and after restores.
        def refresh_native_frame():
            try:
                if window.winfo_exists():
                    ensure_main_window_in_taskbar(window, main=True, resizable=resizable)
                    window.attributes("-alpha", 1.0)
            except tk.TclError:
                pass

        # Apply the native captionless frame once after Tk creates the HWND.
        # Rewriting Win32 styles repeatedly on Map/restore caused intermittent
        # crashes while the user was moving or maximizing the window.
        window.after_idle(refresh_native_frame)

        control("×", close_window, hover="#7B2929", fg=RED)
        control("□", toggle_maximize, hover=GREEN_DIM)
        control("—", minimize_window, hover=PANEL_LIGHT)
    else:
        control("×", close_window, hover="#7B2929", fg=RED)
        if sys.platform == "win32":
            def refresh_dialog_frame():
                try:
                    if window.winfo_exists():
                        ensure_main_window_in_taskbar(window, main=False, resizable=resizable)
                        window.attributes("-alpha", 1.0)
                except tk.TclError:
                    pass
            # Apply styles after Windows maps the native HWND; applying them
            # before mapping can leave the OS caption visible above our titlebar.
            window.bind("<Map>", lambda _event: window.after_idle(refresh_dialog_frame), add="+")

    if resizable:
        # Borderless resize targets: broad enough to grab, but kept at the
        # outermost edge so they do not cover form controls or scrollbars.
        # Custom borderless maximize behavior is intentional (may cover taskbar).
        handles = []
        specs = [
            ("n", "sb_v_double_arrow", dict(relx=0, rely=0, relwidth=1, height=2)),
            ("s", "sb_v_double_arrow", dict(relx=0, rely=1, relwidth=1, height=2, y=-2)),
            ("w", "sb_h_double_arrow", dict(relx=0, rely=0, relheight=1, width=2)),
            ("e", "sb_h_double_arrow", dict(relx=1, rely=0, relheight=1, width=2, x=-2)),
            ("sw", "size_ne_sw", dict(relx=0, rely=1, width=8, height=8, y=-8)),
            ("se", "size_nw_se", dict(relx=1, rely=1, width=8, height=8, x=-8, y=-8)),
        ]
        def begin_resize(event, direction):
            window._lsh_resize_direction = direction
            window._lsh_resize_x = event.x_root
            window._lsh_resize_y = event.y_root
            window._lsh_resize_w = window.winfo_width()
            window._lsh_resize_h = window.winfo_height()
            window._lsh_resize_left = window.winfo_rootx()
            window._lsh_resize_top = window.winfo_rooty()
            return "break"
        def move_resize(event):
            direction = getattr(window, "_lsh_resize_direction", "")
            if not direction:
                return
            dx = event.x_root - window._lsh_resize_x
            dy = event.y_root - window._lsh_resize_y
            try:
                min_w, min_h = window.minsize()
            except (tk.TclError, TypeError):
                min_w, min_h = 480, 300
            x, y = window._lsh_resize_left, window._lsh_resize_top
            w, h = window._lsh_resize_w, window._lsh_resize_h
            if "e" in direction: w = max(int(min_w), w + dx)
            if "s" in direction: h = max(int(min_h), h + dy)
            if "w" in direction:
                nw = max(int(min_w), w - dx); x += w - nw; w = nw
            if "n" in direction:
                nh = max(int(min_h), h - dy); y += h - nh; h = nh
            try:
                window.geometry(f"{w}x{h}+{x}+{y}")
            except tk.TclError:
                pass
        def end_resize(_event=None):
            window._lsh_resize_direction = ""
        for direction, cursor, place_args in specs:
            handle = tk.Frame(window, bg=window.cget("bg"), cursor=cursor,
                              bd=0, highlightthickness=0)
            handle.place(**place_args)
            handle.bind("<ButtonPress-1>", lambda e, d=direction: begin_resize(e, d))
            handle.bind("<B1-Motion>", move_resize)
            handle.bind("<ButtonRelease-1>", end_resize)
            handles.append(handle)
        window._lsh_resize_handles = handles

    window.bind("<Alt-F4>", lambda _e: close_window())
    return bar

# ============================================================
# THEMED MODAL WINDOWS
# ============================================================

class LSHForm:
    """Compact, themed form matching the LSH terminal palette."""
    def __init__(self, parent, title, subtitle, fields, width=720, height=620,
                 body_pattern=None, body_context=None):
        self.parent = parent
        self.fields = fields
        self.result = None
        self.widgets = {}
        self.body_pattern = body_pattern
        self.body_context = body_context or {}
        self._body_user_edited = False
        self.dialog = tk.Toplevel(parent)
        self.dialog.title(f"LSH // {title}")
        apply_window_icon(self.dialog)
        self.dialog.configure(bg=BG)
        apply_custom_chrome(self.dialog, title, resizable=True)
        self.dialog.transient(parent)
        self.dialog.resizable(True, True)
        self.dialog.geometry(f"{width}x{height}")
        self.dialog.minsize(min(width, 560), min(height, 420))
        self.dialog.protocol("WM_DELETE_WINDOW", self.cancel)
        # Ensure dialog regains proper focus when Alt+Tabbed back to
        self.dialog.bind("<FocusIn>", lambda e: self._refocus_dialog_first_input())

        outer = tk.Frame(self.dialog, bg=BG, padx=16, pady=14)
        outer.pack(fill="both", expand=True)
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(1, weight=1)
        banner = tk.Frame(outer, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1)
        banner.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        tk.Label(banner, text="⬡  LSH DATA BANK", bg=PANEL, fg=GREEN,
                 font=("Consolas", 14, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        tk.Label(banner, text=title.upper(), bg=PANEL, fg=CYAN,
                 font=("Consolas", 10, "bold")).pack(anchor="w", padx=14)
        tk.Label(banner, text=subtitle, bg=PANEL, fg=MUTED,
                 font=("Consolas", 8), wraplength=width-60, justify="left").pack(anchor="w", padx=14, pady=(4, 12))

        # Keep the form actions permanently visible while the fields scroll.
        # The banner and footer stay outside the canvas; only the form body moves.
        content_shell = tk.Frame(outer, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1)
        content_shell.grid(row=1, column=0, sticky="nsew")
        canvas = tk.Canvas(content_shell, bg=PANEL, highlightthickness=0, bd=0)
        # Custom canvas scrollbar: no Windows-native scrollbar theme leaks into
        # the LSH interface. It is hidden whenever the form fits without scrolling.
        scrollbar = tk.Canvas(content_shell, width=14, bg=BG, highlightthickness=0, bd=0)
        canvas.configure(yscrollcommand=lambda first, last: _set_form_thumb(first, last))
        canvas.pack(side="left", fill="both", expand=True)
        content = tk.Frame(canvas, bg=PANEL)
        content_window = canvas.create_window((0, 0), window=content, anchor="nw")
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=1)
        scroll_state = {"first": 0.0, "last": 1.0, "top": 0, "bottom": 1, "drag_y": None, "drag_first": 0.0}

        def _draw_form_thumb(_event=None):
            h = max(1, scrollbar.winfo_height())
            scrollbar.delete("all")
            scrollbar.create_rectangle(0, 0, 14, h, fill=BG, outline=BG)
            if scroll_state["last"] - scroll_state["first"] >= .999:
                top, bottom = 0, h
            else:
                top = int(scroll_state["first"] * h)
                bottom = max(top + min(30, h), int(scroll_state["last"] * h))
                bottom = min(h, bottom)
            scroll_state["top"], scroll_state["bottom"] = top, bottom
            scrollbar.create_rectangle(3, top + 2, 11, max(top + 3, bottom - 2),
                                       fill=GREEN_DIM, outline=GREEN_DIM, tags="thumb")

        def _set_form_thumb(first, last):
            try:
                scroll_state["first"], scroll_state["last"] = float(first), float(last)
                overflowing = float(last) - float(first) < .999
                if overflowing:
                    if not scrollbar.winfo_manager():
                        scrollbar.pack(side="right", fill="y")
                else:
                    if scrollbar.winfo_manager():
                        scrollbar.pack_forget()
                _draw_form_thumb()
            except (tk.TclError, ValueError):
                pass

        def _form_scroll_to_pointer(event):
            h = max(1, scrollbar.winfo_height())
            span = max(.001, scroll_state["last"] - scroll_state["first"])
            canvas.yview_moveto(max(0.0, min(1.0, event.y / h - span / 2)))

        def _form_scroll_press(event):
            if scroll_state["top"] <= event.y <= scroll_state["bottom"]:
                scroll_state["drag_y"] = event.y
                scroll_state["drag_first"] = scroll_state["first"]
            else:
                canvas.yview_scroll(-1 if event.y < scroll_state["top"] else 1, "pages")

        def _form_scroll_drag(event):
            if scroll_state["drag_y"] is not None:
                h = max(1, scrollbar.winfo_height())
                canvas.yview_moveto(max(0.0, min(1.0, scroll_state["drag_first"] + (event.y - scroll_state["drag_y"]) / h)))

        scrollbar.bind("<Configure>", _draw_form_thumb)
        scrollbar.bind("<Button-1>", _form_scroll_press)
        scrollbar.bind("<B1-Motion>", _form_scroll_drag)
        scrollbar.bind("<ButtonRelease-1>", lambda _e: scroll_state.update(drag_y=None))
        scrollbar.bind("<Enter>", lambda _e: scrollbar.itemconfigure("thumb", fill=GREEN, outline=GREEN))
        scrollbar.bind("<Leave>", lambda _e: scrollbar.itemconfigure("thumb", fill=GREEN_DIM, outline=GREEN_DIM))

        def _sync_form_scroll(_event=None):
            try:
                canvas.configure(scrollregion=canvas.bbox("all"))
                canvas.itemconfigure(content_window, width=canvas.winfo_width())
                # Re-evaluate after Tk has laid out all children, especially on
                # small dialogs and when the user resizes a form.
                self.dialog.after_idle(lambda: _set_form_thumb(*canvas.yview()))
            except tk.TclError:
                pass
        content.bind("<Configure>", _sync_form_scroll)
        canvas.bind("<Configure>", _sync_form_scroll)
        def _form_mousewheel(event):
            if getattr(event, "delta", 0):
                delta = int(event.delta)
                units = int(-delta / 120) if abs(delta) >= 120 else (-1 if delta > 0 else 1 if delta < 0 else 0)
                if units:
                    canvas.yview_scroll(units, "units")
            elif getattr(event, "num", None) == 4:
                canvas.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                canvas.yview_scroll(1, "units")
            return "break"
        self._form_scroll_bindings = []
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            funcid = self.dialog.bind(sequence, _form_mousewheel, add="+")
            self._form_scroll_bindings.append((sequence, funcid))
        row, col = 0, 0
        for field in fields:
            key = field["key"]
            label = field.get("label", key.replace("_", " ").title())
            kind = field.get("type", "text")
            if kind == "text" and field.get("large_text"):
                kind = "multiline"
            span = field.get("span", 1)
            if span == 2:
                if col == 1:
                    row += 1
                col = 0
                grid_row, grid_col = row, 0
                row += 1
            else:
                grid_row, grid_col = row, col
                if col == 1:
                    row += 1
                    col = 0
                else:
                    col = 1
            cell = tk.Frame(content, bg=PANEL, padx=12, pady=7)
            cell.grid(row=grid_row, column=grid_col, columnspan=2 if span == 2 else 1,
                      sticky="nsew", padx=0, pady=0)
            field_header = tk.Frame(cell, bg=PANEL)
            field_header.pack(fill="x", pady=(0, 5))
            tk.Label(field_header, text=label.upper(), bg=PANEL, fg=CYAN,
                     font=("Consolas", 8, "bold"), anchor="w").pack(side="left")
            if key == "body" and body_pattern is not None:
                tk.Button(field_header, text="REFRESH BODY",
                          command=self._refresh_generated_body, bg=PANEL_LIGHT,
                          fg=WHITE, activebackground=GREEN_DIM, relief="flat",
                          font=("Consolas", 8, "bold"), padx=8, pady=3,
                          cursor="hand2").pack(side="right")
            if kind == "checkbox":
                variable = tk.BooleanVar(value=bool(field.get("default", False)))
                widget = tk.Checkbutton(
                    cell, text=label, variable=variable, bg=PANEL, fg=WHITE,
                    activebackground=PANEL, activeforeground=GREEN, selectcolor=BG,
                    font=("Consolas", 9), relief="flat", bd=0, cursor="hand2",
                    anchor="w", justify="left", wraplength=max(220, width - 110),
                )
                widget.pack(anchor="w")
                self.widgets[key] = (kind, variable)
            elif kind == "multiline":
                widget = ScrolledText(cell, height=field.get("height", 8), bg=BG, fg=WHITE,
                                      insertbackground=GREEN, selectbackground=GREEN_DIM,
                                      font=("Consolas", 9), wrap="word", relief="flat", bd=0,
                                      undo=True)
                style_scrollbar(widget)
                widget.pack(fill="both", expand=True)
                widget.insert("1.0", field.get("default", ""))
            elif kind == "choice":
                value = tk.StringVar(value=str(field.get("default", "")))
                options = field.get("options", [])
                widget = tk.OptionMenu(cell, value, *(options or [""]))
                widget.configure(bg=PANEL_LIGHT, fg=WHITE, activebackground=GREEN_DIM,
                                 activeforeground=WHITE, relief="flat", bd=0, highlightthickness=0,
                                 anchor="w", font=("Consolas", 9))
                widget["menu"].configure(bg=PANEL_LIGHT, fg=WHITE, activebackground=GREEN_DIM,
                                          activeforeground=WHITE, font=("Consolas", 9))
                widget.pack(fill="x")
                self.widgets[key] = (kind, value)
            else:
                show = "*" if kind == "password" else ""
                widget = tk.Entry(cell, bg=BG, fg=WHITE, insertbackground=GREEN,
                                  selectbackground=GREEN_DIM, relief="flat", bd=0,
                                  font=("Consolas", 10), show=show, takefocus=1)
                widget.pack(fill="x", ipady=7, ipadx=8)
                widget.insert(0, str(field.get("default", "")))
                self.widgets[key] = (kind, widget)
                if kind == "password" and field.get("show_toggle", True):
                    visible = tk.BooleanVar(value=False)
                    def toggle_password(entry=widget, state=visible):
                        entry.configure(show="" if state.get() else "*")
                    tk.Checkbutton(
                        cell, text="SHOW PASSWORD", variable=visible,
                        command=toggle_password, bg=PANEL, fg=MUTED,
                        activebackground=PANEL, activeforeground=GREEN,
                        selectcolor=BG, font=("Consolas", 8),
                        relief="flat", bd=0, cursor="hand2"
                    ).pack(anchor="w", pady=(5, 0))
            if kind == "multiline":
                self.widgets[key] = (kind, widget)

        footer = tk.Frame(outer, bg=BG)
        # Keep footer controls clear of the custom bottom-right resize grip.
        # NOTE: `outer` already lays out its children with grid(), and Tk does not
        # allow pack() and grid() in the same container (it raises a TclError, which
        # left the dialog half-built with no CONFIRM/CANCEL buttons). Use grid here.
        footer.grid(row=2, column=0, sticky="ew", pady=(12, 0), padx=(0, 30))
        tk.Label(footer, text="SECURE LOCAL SESSION  //  REQUIRED FIELDS MARKED *",
                 bg=BG, fg=MUTED, font=("Consolas", 7)).pack(side="left", pady=8)
        tk.Button(footer, text="CANCEL", command=self.cancel, bg=PANEL_LIGHT, fg=WHITE,
                  activebackground="#26382E", activeforeground=WHITE, relief="flat",
                  font=("Consolas", 9, "bold"), padx=16, pady=8, cursor="hand2").pack(side="right", padx=(8, 0))
        tk.Button(footer, text="CONFIRM  ›", command=self.accept, bg=GREEN_DIM, fg=WHITE,
                  activebackground=GREEN, activeforeground=BG, relief="flat",
                  font=("Consolas", 9, "bold"), padx=16, pady=8, cursor="hand2").pack(side="right")
        self.dialog.bind("<Escape>", lambda _e: self.cancel())
        self.dialog.bind("<Return>", self._handle_return)
        self.dialog.bind("<Control-Return>", lambda _e: self.accept())
        self._bind_body_pattern_updates()
        if body_pattern is not None:
            self._refresh_generated_body()
        self.dialog.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.dialog.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.dialog.winfo_height()) // 2)
        x = min(max(0, x), max(0, self.dialog.winfo_screenwidth() - self.dialog.winfo_width()))
        y = min(max(0, y), max(0, self.dialog.winfo_screenheight() - self.dialog.winfo_height()))
        self.dialog.geometry(f"+{x}+{y}")
        activate_modal_dialog(self.dialog, self.parent)
        first = next((v[1] for k, v in self.widgets.items()
                      if v[0] in ("text", "password", "number", "document_number", "multiline")), None)
        if first is not None:
            self.dialog.after(75, lambda w=first: w.focus_set() if w.winfo_exists() else None)

    def _refocus_dialog_first_input(self):
        """Restore focus to the first input field when dialog gains focus."""
        try:
            # If dialog is iconic, deiconify it
            if self.dialog.state() == 'iconic':
                self.dialog.deiconify()
            # Check if the currently focused widget is already an input field
            focused = self.dialog.focus_get()
            if focused is not None:
                # Check if the focused widget is one of our input fields
                for widget_info in self.widgets.values():
                    widget = widget_info[1]
                    is_same_widget = focused == widget
                    try:
                        is_child_widget = str(focused).startswith(str(widget) + ".")
                    except (AttributeError, tk.TclError):
                        is_child_widget = False
                    if (widget_info[0] in ("text", "password", "number", "document_number", "multiline")
                            and (is_same_widget or is_child_widget)):
                        # Already an input field has focus, do nothing
                        return
            # If not, set focus to the first input field
            first = next((v[1] for k, v in self.widgets.items()
                          if v[0] in ("text", "password", "number", "document_number", "multiline")), None)
            if first is not None and first.winfo_exists():
                first.focus_set()
        except (tk.TclError, StopIteration):
            pass

    def accept(self):
        values = {}
        for field in self.fields:
            key = field["key"]
            kind, widget = self.widgets[key]
            if kind == "multiline":
                value = widget.get("1.0", "end-1c")
            elif kind == "checkbox":
                value = bool(widget.get())
            elif kind == "choice":
                value = widget.get()
            else:
                value = widget.get()
            if field.get("required") and not str(value).strip():
                self.show_error(f"{field.get('label', key)} is required.")
                return
            if kind in ("number", "document_number") and str(value).strip():
                try:
                    value = int(value)
                except ValueError:
                    self.show_error(f"{field.get('label', key)} must be a whole number.")
                    return
                if kind == "document_number" and value < 1:
                    self.show_error(f"{field.get('label', key)} must be a positive document number.")
                    return
                if field.get("min") is not None and value < field["min"]:
                    self.show_error(f"{field.get('label', key)} must be at least {field['min']}.")
                    return
                if field.get("max") is not None and value > field["max"]:
                    self.show_error(f"{field.get('label', key)} must be no more than {field['max']}.")
                    return
            values[key] = value
        self.result = values
        self._unbind_form_mousewheel()
        close_modal_dialog(self.dialog, self.parent)

    def _handle_return(self, _event=None):
        if isinstance(self.dialog.focus_get(), tk.Text):
            return "break"
        self.accept()
        return "break"

    def _bind_body_pattern_updates(self):
        if self.body_pattern is None or "body" not in self.widgets:
            return
        for key, (kind, widget) in self.widgets.items():
            if key == "body":
                widget.bind("<KeyRelease>", self._mark_body_user_edited, add="+")
                widget.bind("<<Paste>>", self._mark_body_user_edited, add="+")
                widget.bind("<<Cut>>", self._mark_body_user_edited, add="+")
            elif kind == "choice":
                widget.trace_add("write", lambda *_args: self._schedule_body_refresh())
            elif kind in ("multiline", "text", "password", "number", "document_number"):
                widget.bind("<KeyRelease>", lambda _event: self._schedule_body_refresh(), add="+")
                widget.bind("<FocusOut>", lambda _event: self._schedule_body_refresh(), add="+")

    def _mark_body_user_edited(self, _event=None):
        self._body_user_edited = True

    def _schedule_body_refresh(self):
        if self.body_pattern is None or self._body_user_edited:
            return
        try:
            self.dialog.after_idle(self._refresh_generated_body)
        except tk.TclError:
            pass

    def _refresh_generated_body(self):
        body_widget = self.widgets.get("body", (None, None))[1]
        if body_widget is None or self.body_pattern is None:
            return
        context = {}
        for key, (kind, widget) in self.widgets.items():
            if key == "body":
                continue
            if kind == "multiline":
                context[key] = widget.get("1.0", "end-1c")
            else:
                context[key] = widget.get()
        context.update(self.body_context)
        if "clearance" in context:
            try:
                clearance = int(str(context["clearance"]).split(" - ", 1)[0].strip())
                context["clearance"] = clearance
                context["clearance_name"] = CLEARANCES.get(clearance, "")
            except ValueError:
                context["clearance_name"] = ""
        if "template_name" in context and "division" in context:
            context["database_path"] = (
                f"{context['division']}/{context['template_name'].upper().replace(' ', '_')}"
            )
        rendered = render_body_pattern(self.body_pattern, context, self.fields)
        self._body_user_edited = False
        body_widget.delete("1.0", "end")
        body_widget.insert("1.0", rendered)
        body_widget.edit_modified(False)

    def _unbind_form_mousewheel(self):
        # Avoid leaving this form's scrolling callback active after it closes.
        for sequence, funcid in getattr(self, "_form_scroll_bindings", []):
            try:
                self.dialog.unbind(sequence, funcid)
            except (tk.TclError, AttributeError):
                pass
        self._form_scroll_bindings = []

    def show_error(self, message):
        error = tk.Toplevel(self.dialog)
        error.title("LSH // VALIDATION")
        apply_window_icon(error)
        error.configure(bg=PANEL)
        apply_custom_chrome(error, "VALIDATION", resizable=False)
        error.transient(self.dialog)
        tk.Label(error, text="INPUT REQUIRES ATTENTION", bg=PANEL, fg=YELLOW,
                 font=("Consolas", 10, "bold")).pack(anchor="w", padx=16, pady=(16, 8))
        tk.Label(error, text=message, bg=PANEL, fg=WHITE, font=("Consolas", 9),
                 wraplength=340, justify="left").pack(anchor="w", padx=16, pady=(0, 14))
        tk.Button(error, text="OK", command=lambda: close_modal_dialog(error, self.dialog), bg=GREEN_DIM, fg=WHITE,
                  relief="flat", padx=20, pady=6).pack(anchor="e", padx=16, pady=(0, 14))
        error.protocol("WM_DELETE_WINDOW", lambda: close_modal_dialog(error, self.dialog))
        error.geometry("380x150")
        activate_modal_dialog(error, self.dialog)
        error.wait_window()
        try:
            if self.dialog.winfo_exists():
                self.dialog.grab_set()
                self.dialog.focus_set()
        except tk.TclError:
            pass

    def cancel(self):
        self.result = None
        self._unbind_form_mousewheel()
        close_modal_dialog(self.dialog, self.parent)

    def show(self):
        self.parent.wait_window(self.dialog)
        # wait_window may return before Windows has completed focus changes.
        # Focus restoration is handled by close_modal_dialog.
        try:
            pass
        except tk.TclError:
            pass
        return self.result


def themed_form(parent, title, subtitle, fields, width=720, height=620,
                body_pattern=None, body_context=None):
    return LSHForm(parent, title, subtitle, fields, width, height,
                   body_pattern=body_pattern, body_context=body_context).show()


def render_body_pattern(pattern, context, fields=()):
    context = dict(context)
    for field in fields:
        indent = int(field.get("indent", 0) or 0)
        key = field.get("key")
        if indent and key in context:
            prefix = " " * indent
            context[key] = textwrap.indent(str(context[key]), prefix, lambda line: bool(line.strip()))
    return re.sub(
        r"\{([a-zA-Z][a-zA-Z0-9_]*)\}",
        lambda match: str(context.get(match.group(1), "")),
        pattern,
    )


def all_fields_test_template():
    """Return a representative template for exercising every custom field type."""
    return {
        "name": "ALLFIELDSTEST",
        "fields": [
            {"key": "text_unindented", "label": "Text (0 spaces)", "type": "text",
             "default": "Single line, no indentation"},
            {"key": "text_indent_2", "label": "Text (2 spaces)", "type": "text",
             "default": "Single line, two spaces", "indent": 2},
            {"key": "text_indent_4", "label": "Text (4 spaces)", "type": "text",
             "default": "Single line, four spaces", "indent": 4},
            {"key": "text_indent_8", "label": "Text (8 spaces)", "type": "text",
             "default": "Single line, eight spaces", "indent": 8},
            {"key": "large_text_unindented", "label": "Large text (0 spaces)",
             "type": "multiline", "default": "First line\nSecond line", "height": 5},
            {"key": "large_text_indent_2", "label": "Large text (2 spaces)",
             "type": "multiline", "default": "First line\nSecond line", "height": 5, "indent": 2},
            {"key": "large_text_indent_4", "label": "Large text (4 spaces)",
             "type": "multiline", "default": "First line\nSecond line", "height": 5, "indent": 4},
            {"key": "large_text_indent_8", "label": "Large text (8 spaces)",
             "type": "multiline", "default": "First line\nSecond line", "height": 5, "indent": 8},
            {"key": "quantity", "label": "Whole number", "type": "number", "default": "42"},
            {"key": "record_number", "label": "Document number",
             "type": "document_number", "required": True},
            {"key": "classification", "label": "Choice",
             "type": "choice", "options": ["STANDARD", "RESTRICTED", "CONFIDENTIAL",
                                            "CLASSIFIED", "TOP SECRET"],
             "default": "RESTRICTED"},
            {"key": "optional_choice", "label": "Choice (empty default)",
             "type": "choice", "options": ["Option A", "Option B", "Option C"],
             "default": ""},
        ],
        "body_pattern": (
            "ALL FIELD TYPES TEST\n"
            "Text (0): {text_unindented}\n"
            "Text (2): {text_indent_2}\n"
            "Text (4): {text_indent_4}\n"
            "Text (8): {text_indent_8}\n"
            "Large text (0): {large_text_unindented}\n"
            "Large text (2): {large_text_indent_2}\n"
            "Large text (4): {large_text_indent_4}\n"
            "Large text (8): {large_text_indent_8}\n"
            "Number: {quantity}\n"
            "Document number: {record_number}\n"
            "Choice: {classification}\n"
            "Choice (empty default): {optional_choice}\n"
            "Timestamp: {timestamp}\n"
        ),
    }


def format_document_body(body, width=88):
    formatted = []
    for line in body.splitlines():
        if not line.strip():
            formatted.append("")
            continue
        indentation = line[:len(line) - len(line.lstrip(" "))]
        content = line[len(indentation):]
        wrapper = textwrap.TextWrapper(
            width=max(width, len(indentation) + 1),
            initial_indent=indentation,
            subsequent_indent=indentation,
            break_long_words=False,
            break_on_hyphens=False,
        )
        formatted.append(wrapper.fill(content))
    return "\n".join(formatted)


def audit_display_identity(username, role, details, viewer_role):
    """Hide the MOON role and actor identity from other audit-log viewers."""
    details = details or ""
    if str(role).upper() == "MOON" and str(viewer_role).upper() != "MOON":
        return "CLASSIFIED", details.replace("role=MOON", "role=CLASSIFIED")
    if str(viewer_role).upper() != "MOON":
        details = details.replace("role=MOON", "role=CLASSIFIED")
    return username or ("SYSTEM" if role is None else "Unknown"), details


def find_duplicate_field_key(fields, key, editing_index=None):
    key_folded = key.casefold()
    return next(
        (index for index, field in enumerate(fields)
         if index != editing_index and str(field.get("key", "")).casefold() == key_folded),
        None,
    )


class TemplateBuilderForm:
    """A graphical template builder for creating reusable document templates."""

    def __init__(self, parent, title="Template Builder", existing_template=None):
        self.parent = parent
        self.result = None
        self.existing_template = existing_template
        self.fields = []  # List of field dicts
        self.body_pattern = ""

        # Load existing template if editing
        if existing_template:
            self.fields = []
            for saved_field in existing_template.get("fields", []):
                if str(saved_field.get("key", "")).casefold() == "body":
                    continue
                field = dict(saved_field)
                if field.get("large_text"):
                    field["type"] = "multiline"
                field.pop("large_text", None)
                self.fields.append(field)
            self.body_pattern = existing_template.get("body_pattern", "")

        self.dialog = tk.Toplevel(parent)
        self.dialog.title(f"LSH // {title}")
        apply_window_icon(self.dialog)
        self.dialog.configure(bg=BG)
        apply_custom_chrome(self.dialog, title, resizable=True)
        self.dialog.transient(parent)
        self.dialog.resizable(True, True)
        self.dialog.geometry("980x800")
        self.dialog.minsize(760, 600)
        self.dialog.protocol("WM_DELETE_WINDOW", self.cancel)

        # Create UI
        self._create_widgets()
        self._load_initial_data()

        # Center dialog
        self.dialog.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.dialog.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.dialog.winfo_height()) // 2)
        x = min(max(0, x), max(0, self.dialog.winfo_screenwidth() - self.dialog.winfo_width()))
        y = min(max(0, y), max(0, self.dialog.winfo_screenheight() - self.dialog.winfo_height()))
        self.dialog.geometry(f"+{x}+{y}")
        activate_modal_dialog(self.dialog, self.parent)

        # Focus first field
        self.dialog.after(100, self._focus_first_field)

    def _create_widgets(self):
        """Create a compact, scrollable builder with a fixed action footer."""
        main_frame = tk.Frame(self.dialog, bg=BG)
        main_frame.pack(fill="both", expand=True, padx=10, pady=10)
        main_frame.grid_rowconfigure(2, weight=1)
        main_frame.grid_columnconfigure(0, weight=1)

        title_label = tk.Label(main_frame, text="Document Template Name *",
                               bg=BG, fg=CYAN, font=("Consolas", 10, "bold"),
                               anchor="w")
        title_label.grid(row=0, column=0, sticky="ew", pady=(0, 2))

        self.name_entry = tk.Entry(main_frame, bg=PANEL, fg=WHITE,
                                   insertbackground=GREEN, relief="flat", bd=0,
                                   font=("Consolas", 11), takefocus=1,
                                   cursor="xterm")
        self.name_entry.grid(row=1, column=0, sticky="ew", pady=(0, 10), ipady=5)
        self.name_entry.bind("<Button-1>", lambda _event: self.name_entry.focus_force())

        content_shell = tk.Frame(main_frame, bg=PANEL,
                                 highlightbackground=GREEN_DIM, highlightthickness=1)
        content_shell.grid(row=2, column=0, sticky="nsew")
        content_shell.grid_rowconfigure(0, weight=1)
        content_shell.grid_columnconfigure(0, weight=1)
        content_shell.grid_columnconfigure(1, weight=0)

        canvas = tk.Canvas(content_shell, bg=PANEL, highlightthickness=0, bd=0)
        scrollbar = tk.Canvas(content_shell, width=14, bg=BG,
                              highlightthickness=0, bd=0)
        canvas.grid(row=0, column=0, sticky="nsew")
        content = tk.Frame(canvas, bg=PANEL)
        content_window = canvas.create_window((0, 0), window=content, anchor="nw")
        scroll_state = {"first": 0.0, "last": 1.0, "top": 0, "bottom": 1,
                        "drag_y": None, "drag_first": 0.0}

        def draw_scrollbar(_event=None):
            height = max(1, scrollbar.winfo_height())
            scrollbar.delete("all")
            scrollbar.create_rectangle(0, 0, 14, height, fill=BG, outline=BG)
            if scroll_state["last"] - scroll_state["first"] >= 0.999:
                top, bottom = 0, height
            else:
                minimum = min(30, height)
                top = int(scroll_state["first"] * height)
                bottom = min(height, max(top + minimum, int(scroll_state["last"] * height)))
                top = max(0, min(top, bottom - minimum))
            scroll_state["top"], scroll_state["bottom"] = top, bottom
            scrollbar.create_rectangle(3, top + 2, 11, max(top + 3, bottom - 2),
                                       fill=GREEN_DIM, outline=GREEN_DIM, tags="thumb")

        def set_scrollbar(first, last):
            try:
                scroll_state["first"], scroll_state["last"] = float(first), float(last)
                if scroll_state["last"] - scroll_state["first"] < 0.999:
                    scrollbar.grid(row=0, column=1, sticky="ns")
                else:
                    scrollbar.grid_remove()
                draw_scrollbar()
            except (tk.TclError, ValueError):
                pass

        def press_scrollbar(event):
            if scroll_state["top"] <= event.y <= scroll_state["bottom"]:
                scroll_state["drag_y"] = event.y
                scroll_state["drag_first"] = scroll_state["first"]
            else:
                canvas.yview_scroll(-1 if event.y < scroll_state["top"] else 1, "pages")

        def drag_scrollbar(event):
            if scroll_state["drag_y"] is not None:
                height = max(1, scrollbar.winfo_height())
                canvas.yview_moveto(max(0.0, min(1.0,
                    scroll_state["drag_first"] + (event.y - scroll_state["drag_y"]) / height)))

        scrollbar.bind("<Configure>", draw_scrollbar)
        scrollbar.bind("<Button-1>", press_scrollbar)
        scrollbar.bind("<B1-Motion>", drag_scrollbar)
        scrollbar.bind("<ButtonRelease-1>", lambda _event: scroll_state.update(drag_y=None))
        scrollbar.bind("<Enter>", lambda _event: scrollbar.itemconfigure("thumb", fill=GREEN, outline=GREEN))
        scrollbar.bind("<Leave>", lambda _event: scrollbar.itemconfigure("thumb", fill=GREEN_DIM, outline=GREEN_DIM))
        canvas.configure(yscrollcommand=set_scrollbar)

        def sync_content(_event=None):
            try:
                canvas.configure(scrollregion=canvas.bbox("all"))
                canvas.itemconfigure(content_window, width=max(1, canvas.winfo_width()))
                self.dialog.after_idle(lambda: set_scrollbar(*canvas.yview()))
            except tk.TclError:
                pass

        content.bind("<Configure>", sync_content)
        canvas.bind("<Configure>", sync_content)

        def scroll_content(event):
            if getattr(event, "delta", 0):
                delta = int(event.delta)
                units = int(-delta / 120) if abs(delta) >= 120 else (-1 if delta > 0 else 1 if delta < 0 else 0)
                if units:
                    canvas.yview_scroll(units, "units")
            elif getattr(event, "num", None) == 4:
                canvas.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                canvas.yview_scroll(1, "units")
            return "break"

        self._template_scroll_bindings = []
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self._template_scroll_bindings.append((sequence, self.dialog.bind(sequence, scroll_content, add="+")))

        fields_frame = tk.Frame(content, bg=PANEL,
                                highlightbackground=GREEN_DIM, highlightthickness=1)
        fields_frame.pack(fill="x", pady=(0, 10))
        fields_header = tk.Frame(fields_frame, bg=PANEL_LIGHT, height=34)
        fields_header.pack(fill="x")
        fields_header.pack_propagate(False)
        tk.Label(fields_header, text="Template Fields", bg=PANEL_LIGHT, fg=GREEN,
                 font=("Consolas", 10, "bold"), anchor="w").pack(side="left", padx=10)
        tk.Button(fields_header, text="+ ADD FIELD", command=self._add_field_dialog,
                  bg=GREEN_DIM, fg=WHITE, activebackground=GREEN,
                  relief="flat", font=("Consolas", 9, "bold"),
                  padx=12, pady=5, cursor="hand2").pack(side="right", padx=10, pady=3)

        list_frame = tk.Frame(fields_frame, bg=PANEL)
        list_frame.pack(fill="both", expand=True, padx=5, pady=(4, 3))
        self.fields_listbox = tk.Listbox(list_frame, bg=BG, fg=WHITE,
                                         selectbackground=GREEN_DIM,
                                         selectforeground=WHITE, relief="flat", bd=0,
                                         font=("Consolas", 9), activestyle="none",
                                         exportselection=False, takefocus=1)
        self.fields_listbox.pack(side="left", fill="both", expand=True)
        fields_scrollbar = create_themed_scrollbar(list_frame, self.fields_listbox)
        fields_scrollbar.pack(side="right", fill="y")

        field_btn_frame = tk.Frame(fields_frame, bg=PANEL, height=42)
        field_btn_frame.pack(fill="x", padx=5, pady=(0, 4))
        field_btn_frame.pack_propagate(False)
        self.edit_button = tk.Button(field_btn_frame, text="EDIT SELECTED", command=self._edit_field,
                                     bg=PANEL_LIGHT, fg=WHITE, activebackground=GREEN_DIM,
                                     relief="flat", font=("Consolas", 9, "bold"),
                                     padx=14, pady=6, cursor="hand2", state="disabled")
        self.edit_button.pack(side="left", padx=(0, 5))
        self.remove_button = tk.Button(field_btn_frame, text="REMOVE SELECTED", command=self._remove_field,
                                       bg=PANEL_LIGHT, fg=WHITE, activebackground="#7B2929",
                                       relief="flat", font=("Consolas", 9, "bold"),
                                       padx=14, pady=6, cursor="hand2", state="disabled")
        self.remove_button.pack(side="left", padx=5)

        body_frame = tk.Frame(content, bg=PANEL, height=190,
                              highlightbackground=GREEN_DIM, highlightthickness=1)
        body_frame.pack(fill="x", pady=(0, 10))
        body_frame.pack_propagate(False)
        body_header = tk.Frame(body_frame, bg=PANEL_LIGHT, height=34)
        body_header.pack(fill="x")
        body_header.pack_propagate(False)
        tk.Label(body_header, text="Body Pattern", bg=PANEL_LIGHT, fg=GREEN,
                 font=("Consolas", 10, "bold"), anchor="w").pack(side="left", padx=10)
        tk.Button(body_header, text="INSERT PLACEHOLDER", command=self._insert_placeholder_menu,
                  bg=GREEN_DIM, fg=WHITE, activebackground=GREEN,
                  activeforeground=BG, highlightthickness=1,
                  highlightbackground=GREEN_DIM,
                  relief="flat", font=("Consolas", 8, "bold"),
                  padx=10, pady=5, cursor="hand2").pack(side="right", padx=10, pady=3)
        body_text_frame = tk.Frame(body_frame, bg=PANEL)
        body_text_frame.pack(fill="both", expand=True, padx=5, pady=(4, 5))
        self.body_text = tk.Text(body_text_frame, bg=BG, fg=WHITE,
                                 insertbackground=GREEN, relief="flat", bd=0,
                                 font=("Consolas", 10), wrap="word", undo=True,
                                 takefocus=1)
        self.body_text.pack(side="left", fill="both", expand=True)
        body_scrollbar = create_themed_scrollbar(body_text_frame, self.body_text)
        body_scrollbar.pack(side="right", fill="y")

        preview_frame = tk.Frame(content, bg=PANEL, height=165,
                                 highlightbackground=GREEN_DIM, highlightthickness=1)
        preview_frame.pack(fill="x", pady=(0, 10))
        preview_frame.pack_propagate(False)
        preview_header = tk.Frame(preview_frame, bg=PANEL_LIGHT, height=34)
        preview_header.pack(fill="x")
        preview_header.pack_propagate(False)
        tk.Label(preview_header, text="Preview (with sample data)", bg=PANEL_LIGHT, fg=GREEN,
                 font=("Consolas", 10, "bold"), anchor="w").pack(side="left", padx=10)
        preview_text_frame = tk.Frame(preview_frame, bg=PANEL)
        preview_text_frame.pack(fill="both", expand=True, padx=5, pady=(4, 5))
        self.preview_text = tk.Text(preview_text_frame, bg=BG, fg=WHITE,
                                    relief="flat", bd=0, font=("Consolas", 9),
                                    wrap="word", state="disabled")
        self.preview_text.pack(side="left", fill="both", expand=True)
        preview_scrollbar = create_themed_scrollbar(preview_text_frame, self.preview_text)
        preview_scrollbar.pack(side="right", fill="y")

        button_frame = tk.Frame(main_frame, bg=BG, height=54)
        button_frame.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        button_frame.grid_propagate(False)
        tk.Button(button_frame, text="CANCEL", command=self.cancel,
                  bg=PANEL_LIGHT, fg=WHITE, activebackground="#26382E",
                  relief="flat", font=("Consolas", 9, "bold"),
                  padx=24, pady=9, width=12, cursor="hand2").pack(side="right", padx=(10, 5))
        tk.Button(button_frame, text="SAVE TEMPLATE", command=self.save,
                  bg=GREEN_DIM, fg=WHITE, activebackground=GREEN,
                  relief="flat", font=("Consolas", 9, "bold"),
                  padx=24, pady=9, width=14, cursor="hand2").pack(side="right", padx=5)

        self.fields_listbox.bind("<<ListboxSelect>>", lambda _event: self._on_field_select())
        self.fields_listbox.bind("<Double-Button-1>", lambda _event: self._edit_field())
        self.fields_listbox.bind("<Return>", lambda _event: self._edit_field())
        self.body_text.bind("<<Modified>>", lambda _event: self._update_preview())
        self.body_text.bind("<KeyRelease>", lambda _event: self._update_preview())

    def _load_initial_data(self):
        """Load initial data into the UI."""
        # Load template name
        if self.existing_template:
            self.name_entry.insert(0, self.existing_template.get("name", ""))

        # Load fields into listbox
        for field in self.fields:
            self._add_field_to_listbox(field)

        # Load body pattern
        if self.body_pattern:
            self.body_text.insert("1.0", self.body_pattern)
            self._update_preview()

    def _focus_first_field(self):
        """Focus the template name without stealing later mouse focus."""
        if self.name_entry.winfo_exists():
            self.name_entry.focus_force()

    def _add_field_to_listbox(self, field):
        """Add a field representation to the listbox."""
        self.fields_listbox.insert(tk.END, self._field_display(field))

    def _on_field_select(self):
        """Enable field actions only while a valid list item is selected."""
        state = "normal" if self.fields_listbox.curselection() else "disabled"
        for button in (getattr(self, "edit_button", None),
                       getattr(self, "remove_button", None)):
            if button is not None:
                button.configure(state=state)

    def _open_field_dialog(self, index=None):
        """Add a field or edit an existing field in the same modal form."""
        editing = index is not None
        original = dict(self.fields[index]) if editing else {}
        title = "Edit Field" if editing else "Add Field"
        dialog = tk.Toplevel(self.dialog)
        dialog.title(title)
        apply_window_icon(dialog)
        dialog.configure(bg=BG)
        apply_custom_chrome(dialog, title, resizable=False)
        dialog.transient(self.dialog)
        dialog.resizable(False, False)
        dialog.geometry("560x560")

        form = tk.Frame(dialog, bg=BG, padx=16, pady=12)
        form.pack(fill="both", expand=True)
        form.columnconfigure(0, weight=1)

        def add_label(text, row):
            tk.Label(form, text=text, bg=BG, fg=CYAN,
                     font=("Consolas", 9, "bold"), anchor="w").grid(
                         row=row, column=0, sticky="ew", pady=(4, 2))

        add_label("Field Key *", 0)
        key_entry = tk.Entry(form, bg=PANEL, fg=WHITE, insertbackground=GREEN,
                             relief="flat", bd=0, font=("Consolas", 10),
                             takefocus=1, cursor="xterm")
        key_entry.grid(row=1, column=0, sticky="ew", ipady=6, pady=(0, 5))
        key_entry.insert(0, str(original.get("key", "")))

        add_label("Field Label *", 2)
        label_entry = tk.Entry(form, bg=PANEL, fg=WHITE, insertbackground=GREEN,
                               relief="flat", bd=0, font=("Consolas", 10),
                               takefocus=1, cursor="xterm")
        label_entry.grid(row=3, column=0, sticky="ew", ipady=6, pady=(0, 5))
        label_entry.insert(0, str(original.get("label", "")))

        add_label("Field Type *", 4)
        type_var = tk.StringVar(value=original.get("type", "text"))
        type_frame = tk.Frame(form, bg=BG)
        type_frame.grid(row=5, column=0, sticky="ew", pady=(0, 5))
        field_types = (("Text", "text"), ("Large Text", "multiline"),
                       ("Number", "number"),
                       ("Document Number", "document_number"),
                       ("Choice (Options)", "choice"))
        for radio_index, (text, value) in enumerate(field_types):
            tk.Radiobutton(type_frame, text=text, variable=type_var, value=value,
                           bg=BG, fg=WHITE, activebackground=BG,
                           activeforeground=GREEN, selectcolor=BG,
                           font=("Consolas", 9), takefocus=1).grid(
                               row=radio_index // 2, column=radio_index % 2, sticky="w",
                               padx=(0, 14), pady=2)

        options_frame = tk.Frame(form, bg=PANEL,
                                 highlightbackground=GREEN_DIM, highlightthickness=1)
        tk.Label(options_frame, text="Options (comma-separated)", bg=PANEL_LIGHT,
                 fg=CYAN, font=("Consolas", 9, "bold"), anchor="w").pack(
                     fill="x", padx=10, pady=(5, 2))
        options_entry = tk.Entry(options_frame, bg=BG, fg=WHITE,
                                 insertbackground=GREEN, relief="flat", bd=0,
                                 font=("Consolas", 10), takefocus=1)
        options_entry.pack(fill="x", padx=10, pady=(0, 10), ipady=6)
        options_entry.insert(0, ", ".join(original.get("options", [])))

        def toggle_options(*_args):
            if type_var.get() == "choice":
                options_frame.grid(row=6, column=0, sticky="ew", pady=(0, 5))
            else:
                options_frame.grid_remove()

        type_var.trace_add("write", toggle_options)
        toggle_options()

        add_label("Default value", 7)
        default_frame = tk.Frame(form, bg=BG)
        default_frame.grid(row=8, column=0, sticky="ew", pady=(0, 5))
        default_entry = tk.Entry(default_frame, bg=PANEL, fg=WHITE,
                                 insertbackground=GREEN, relief="flat", bd=0,
                                 font=("Consolas", 10), takefocus=1, cursor="xterm")
        default_entry.pack(fill="x", ipady=6)
        default_entry.insert(0, str(original.get("default", "")))
        default_choice = tk.StringVar(value=str(original.get("default", "")))
        default_menu = tk.OptionMenu(default_frame, default_choice, "")
        default_menu.configure(
            bg=PANEL_LIGHT, fg=WHITE, activebackground=GREEN_DIM,
            activeforeground=WHITE, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=GREEN_DIM,
            font=("Consolas", 9), cursor="hand2",
        )
        default_menu["menu"].configure(
            bg=PANEL_LIGHT, fg=WHITE, activebackground=GREEN_DIM,
            activeforeground=WHITE, font=("Consolas", 9), relief="flat", bd=0,
        )

        def update_choice_defaults(*_args):
            choices = list(dict.fromkeys(
                item.strip() for item in options_entry.get().split(",") if item.strip()
            ))
            menu = default_menu["menu"]
            menu.delete(0, "end")
            menu.add_command(label="(leave empty)", command=lambda: default_choice.set(""))
            for choice in choices:
                menu.add_command(label=choice, command=lambda value=choice: default_choice.set(value))
            if default_choice.get() not in choices:
                default_choice.set("")
            if type_var.get() == "choice":
                default_entry.pack_forget()
                default_menu.pack(fill="x")
            else:
                default_menu.pack_forget()
                default_entry.pack(fill="x", ipady=6)

        type_var.trace_add("write", update_choice_defaults)
        options_entry.bind("<KeyRelease>", update_choice_defaults, add="+")
        update_choice_defaults()

        indent_var = tk.BooleanVar(value=bool(original.get("indent", 0)))
        indent_width = tk.StringVar(value=str(original.get("indent", 4) or 4))

        text_options = tk.Frame(form, bg=BG)
        text_options.grid(row=9, column=0, sticky="ew", pady=(4, 2))
        indent_check = tk.Checkbutton(
            text_options, text="Indent field in document", variable=indent_var,
            bg=BG, fg=WHITE, activebackground=BG, activeforeground=GREEN,
            selectcolor=BG, font=("Consolas", 9), takefocus=1,
        )
        indent_check.pack(side="left")
        indent_width_label = tk.Label(
            text_options, text="Spaces", bg=BG, fg=MUTED,
            font=("Consolas", 8),
        )
        indent_width_label.pack(side="left", padx=(10, 4))
        indent_menu = tk.OptionMenu(text_options, indent_width, "2", "4", "8")
        indent_menu.configure(
            bg=PANEL_LIGHT, fg=WHITE, activebackground=GREEN_DIM,
            activeforeground=WHITE, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=GREEN_DIM,
            font=("Consolas", 9), cursor="hand2",
        )
        indent_menu["menu"].configure(
            bg=PANEL_LIGHT, fg=WHITE, activebackground=GREEN_DIM,
            activeforeground=WHITE, font=("Consolas", 9),
            relief="flat", bd=0,
        )
        indent_menu.pack(side="left")

        def update_text_options(*_args):
            if type_var.get() in ("text", "multiline"):
                text_options.grid()
            else:
                text_options.grid_remove()

        type_var.trace_add("write", update_text_options)
        update_text_options()

        required_var = tk.BooleanVar(value=bool(original.get("required", False)))
        tk.Checkbutton(form, text="Required", variable=required_var, bg=BG,
                       fg=WHITE, activebackground=BG, activeforeground=GREEN,
                       selectcolor=BG, font=("Consolas", 9), takefocus=1).grid(
                           row=11, column=0, sticky="w", pady=(5, 8))

        buttons = tk.Frame(form, bg=BG)
        buttons.grid(row=12, column=0, sticky="ew", pady=(8, 0))
        buttons.columnconfigure(0, weight=1)

        def finish():
            import re
            key = key_entry.get().strip()
            label = label_entry.get().strip()
            if not key or not label:
                messagebox.showerror("Error", "Field key and label are required", parent=dialog)
                return
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*", key):
                messagebox.showerror(
                    "Error",
                    "Field key must start with a letter and contain only letters, numbers, and underscores",
                    parent=dialog,
                )
                return
            if key.casefold() == "body":
                messagebox.showerror("Error", "'body' is reserved; use the Body Pattern editor instead.", parent=dialog)
                return
            if find_duplicate_field_key(self.fields, key, index) is not None:
                messagebox.showerror("Error", f"A field with key '{key}' already exists", parent=dialog)
                return
            field = {"key": key, "label": label, "type": type_var.get(),
                     "required": bool(required_var.get())}
            if type_var.get() in ("text", "multiline") and indent_var.get():
                field["indent"] = int(indent_width.get())
            default = (default_choice.get().strip() if field["type"] == "choice"
                       else default_entry.get().strip())
            if default:
                field["default"] = default
            if field["type"] == "choice":
                options = [item.strip() for item in options_entry.get().split(",") if item.strip()]
                if not options:
                    messagebox.showerror("Error", "At least one option is required for choice fields", parent=dialog)
                    return
                field["options"] = options
            if editing:
                for key_name in ("height", "span", "min", "max"):
                    if key_name in original:
                        field[key_name] = original[key_name]
                self.fields[index] = field
                self.fields_listbox.delete(index)
                self.fields_listbox.insert(index, self._field_display(field))
                self.fields_listbox.selection_set(index)
                self.fields_listbox.activate(index)
            else:
                self.fields.append(field)
                self._add_field_to_listbox(field)
                new_index = self.fields_listbox.size() - 1
                self.fields_listbox.selection_set(new_index)
                self.fields_listbox.activate(new_index)
            self._on_field_select()
            self._update_preview()
            close_modal_dialog(dialog, self.dialog)

        tk.Button(buttons, text="CANCEL", command=lambda: close_modal_dialog(dialog, self.dialog),
                  bg=PANEL_LIGHT, fg=WHITE, activebackground="#26382E",
                  relief="flat", font=("Consolas", 9, "bold"),
                  padx=22, pady=9, width=12, cursor="hand2").pack(side="right", padx=(10, 0))
        tk.Button(buttons, text="SAVE FIELD", command=finish, bg=GREEN_DIM,
                  fg=WHITE, activebackground=GREEN, activeforeground=BG,
                  relief="flat", font=("Consolas", 9, "bold"),
                  padx=22, pady=9, width=14, cursor="hand2").pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", lambda: close_modal_dialog(dialog, self.dialog))
        dialog.bind("<Escape>", lambda _event: close_modal_dialog(dialog, self.dialog))
        dialog.bind("<Return>", lambda _event: finish())
        activate_modal_dialog(dialog, self.dialog)
        dialog.after(75, lambda: key_entry.focus_force() if key_entry.winfo_exists() else None)
        dialog.wait_window()

    def _add_field_dialog(self):
        self._open_field_dialog()

    def _edit_field(self):
        selection = self.fields_listbox.curselection()
        if not selection:
            messagebox.showinfo("Info", "Please select a field to edit", parent=self.dialog)
            return
        self._open_field_dialog(selection[0])

    def _field_display(self, field):
        """Return the listbox representation for a field."""
        field_type = field.get("type", "text")
        label = field.get("label", field.get("key", ""))
        required = " (req)" if field.get("required") else ""
        if field_type == "choice":
            return f"{label}: choice [{', '.join(field.get('options', []))}]{required}"
        if field_type == "document_number":
            return f"{label}: document number{required}"
        return f"{label}: {field_type}{required}"

    def _remove_field(self):
        """Remove the selected field and keep selection state consistent."""
        selection = self.fields_listbox.curselection()
        if not selection:
            messagebox.showinfo("Info", "Please select a field to remove", parent=self.dialog)
            return
        index = selection[0]
        field = self.fields[index]
        if not messagebox.askyesno("Confirm Remove",
                                      f"Remove field '{field.get('label')}'?",
                                      parent=self.dialog):
            return
        self.fields.pop(index)
        self.fields_listbox.delete(index)
        if self.fields_listbox.size():
            next_index = min(index, self.fields_listbox.size() - 1)
            self.fields_listbox.selection_set(next_index)
            self.fields_listbox.activate(next_index)
        self._on_field_select()
        self._update_preview()

    def _insert_placeholder_menu(self):
        """Open a themed menu of body-pattern placeholders."""
        menu = tk.Menu(
            self.dialog, tearoff=0, bg=PANEL_LIGHT, fg=WHITE,
            activebackground=GREEN_DIM, activeforeground=WHITE,
            font=("Consolas", 9), relief="flat", bd=0,
        )
        options = [("title", "DOCUMENT TITLE")]
        options.extend((field["key"], field.get("label", field["key"]).upper())
                       for field in self.fields)
        options.append(("timestamp", "CURRENT TIMESTAMP"))
        for key, label in options:
            menu.add_command(
                label=f"{{{key}}}  {label}",
                command=lambda value=key: self._insert_text("{" + value + "}"),
            )
        menu.tk_popup(self.dialog.winfo_pointerx(), self.dialog.winfo_pointery())

    def _insert_text(self, text):
        """Insert text at current cursor position in body text."""
        try:
            pos = self.body_text.index(tk.INSERT)
            self.body_text.insert(pos, text)
            self.body_text.edit_modified(True)  # Trigger modified event
            self._update_preview()
        except tk.TclError:
            pass

    def _update_preview(self):
        """Update the preview text with sample data."""
        try:
            # Get current body pattern
            pattern = self.body_text.get("1.0", tk.END).strip()
            if not pattern:
                self._set_preview_text("No body pattern defined")
                return

            # Create sample data
            sample_data = {}
            for field in self.fields:
                key = field["key"]
                ftype = field.get("type", "text")
                if ftype == "text":
                    sample_data[key] = f"Sample {field.get('label', key)}"
                elif ftype == "multiline":
                    sample_data[key] = f"Sample multiline text for {field.get('label', key)}\nSecond line of sample."
                elif ftype == "number":
                    sample_data[key] = "42"
                elif ftype == "choice":
                    opts = field.get("options", [])
                    default = field.get("default")
                    sample_data[key] = default if default in opts else (opts[0] if opts else "Option1")
                else:
                    sample_data[key] = f"Sample {key}"
            sample_data["timestamp"] = datetime.now().strftime("%d/%m/%Y %I:%M %p")

            # Add default samples for common fields if not present
            if "title" not in sample_data:
                sample_data["title"] = "Sample Document Title"
            if "body" not in sample_data:
                sample_data["body"] = "This is sample body text.\nIt can have multiple lines.\n\nWith a blank line."

            import re
            preview = pattern
            placeholders = re.findall(r'\{([a-zA-Z][a-zA-Z0-9_]*)\}', pattern)
            for placeholder in set(placeholders):
                key = placeholder
                if key in sample_data:
                    preview = preview.replace("{" + key + "}", str(sample_data[key]))
                else:
                    preview = preview.replace("{" + key + "}", f"[{key}_MISSING]")

            self._set_preview_text(preview)
        except Exception as e:
            self._set_preview_text(f"Preview error: {str(e)}")

    def _set_preview_text(self, text):
        """Set the preview text content."""
        self.preview_text.config(state="normal")
        self.preview_text.delete("1.0", tk.END)
        self.preview_text.insert("1.0", text)
        self.preview_text.config(state="disabled")

    def save(self):
        """Save the template."""
        # Validate name
        name = self.name_entry.get().strip()
        if not name:
            messagebox.showerror("Error", "Template name is required", parent=self.dialog)
            return

        import re
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9_]*$", name):
            messagebox.showerror("Error", "Template name must start with a letter and contain only letters, numbers, and underscores", parent=self.dialog)
            return

        # The command handler owns database writes and rename duplicate checks.
        if not self.fields:
            messagebox.showerror("Error", "Add at least one field to the template", parent=self.dialog)
            return

        body_pattern = self.body_text.get("1.0", tk.END).strip()
        if not body_pattern:
            messagebox.showerror("Error", "Enter a body pattern before saving", parent=self.dialog)
            return

        # Prepare result
        self.result = {
            "name": name,
            "fields": self.fields.copy(),
            "body_pattern": body_pattern
        }

        close_modal_dialog(self.dialog, self.parent)

    def cancel(self):
        """Cancel the template builder."""
        self.result = None
        close_modal_dialog(self.dialog, self.parent)

    def show(self):
        """Show the dialog and return result."""
        self.parent.wait_window(self.dialog)
        # close_modal_dialog() restores the parent and command-entry focus.
        # Do not schedule a later focus_set() on the toplevel here: on Windows
        # that races the restore and leaves keyboard input on an invisible
        # window after Alt+Tab.
        return self.result


def themed_confirm(parent, title, message):
    dialog = tk.Toplevel(parent)
    dialog.title(f"LSH // {title}")
    apply_window_icon(dialog)
    dialog.configure(bg=BG)
    apply_custom_chrome(dialog, title, resizable=False)
    dialog.transient(parent)
    dialog.resizable(False, False)
    result = {"value": False}
    panel = tk.Frame(dialog, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1, padx=20, pady=18)
    panel.pack(fill="both", expand=True, padx=14, pady=14)
    tk.Label(panel, text="⬡  SECURITY CONFIRMATION", bg=PANEL, fg=YELLOW,
             font=("Consolas", 11, "bold")).pack(anchor="w", pady=(0, 10))
    tk.Label(panel, text=message, bg=PANEL, fg=WHITE, font=("Consolas", 9),
             wraplength=420, justify="left").pack(anchor="w", fill="x", pady=(0, 18))
    buttons = tk.Frame(panel, bg=PANEL)
    buttons.pack(fill="x")
    def finish(value):
        result["value"] = value
        close_modal_dialog(dialog, parent)
    tk.Button(buttons, text="CANCEL", command=lambda: finish(False), bg=PANEL_LIGHT, fg=WHITE,
              relief="flat", padx=16, pady=7).pack(side="right", padx=(8, 0))
    tk.Button(buttons, text="CONFIRM", command=lambda: finish(True), bg=GREEN_DIM, fg=WHITE,
              relief="flat", padx=16, pady=7).pack(side="right")
    dialog.protocol("WM_DELETE_WINDOW", lambda: finish(False))
    dialog.geometry("500x220")
    activate_modal_dialog(dialog, parent)
    dialog.wait_window()
    return result["value"]


def themed_notice(parent, title, message, warning=False):
    dialog = tk.Toplevel(parent)
    dialog.title(f"LSH // {title}")
    apply_window_icon(dialog)
    dialog.configure(bg=BG)
    apply_custom_chrome(dialog, title, resizable=False)
    dialog.transient(parent)
    panel = tk.Frame(dialog, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1, padx=18, pady=16)
    panel.pack(fill="both", expand=True, padx=14, pady=14)
    tk.Label(panel, text=title.upper(), bg=PANEL, fg=YELLOW if warning else CYAN,
             font=("Consolas", 10, "bold")).pack(anchor="w", pady=(0, 8))
    tk.Label(panel, text=message, bg=PANEL, fg=WHITE, font=("Consolas", 9),
             wraplength=390, justify="left").pack(anchor="w", fill="x", pady=(0, 14))
    tk.Button(panel, text="OK", command=lambda: close_modal_dialog(dialog, parent), bg=GREEN_DIM, fg=WHITE,
              relief="flat", padx=20, pady=7).pack(anchor="e")
    dialog.protocol("WM_DELETE_WINDOW", lambda: close_modal_dialog(dialog, parent))
    dialog.geometry("440x190")
    activate_modal_dialog(dialog, parent)
    dialog.wait_window()


def style_scrollbar(widget):
    """Replace Tk's Windows-native scrollbar with a fully custom LSH canvas bar.

    Classic Tk scrollbars can still inherit Windows' native rendering and ignore
    their requested colors. Drawing the track and thumb on a Canvas makes the
    appearance consistent in Python runs and packaged Windows builds.
    """
    old_bar = getattr(widget, "vbar", None)
    frame = getattr(widget, "frame", None)
    if old_bar is None or frame is None:
        return

    try:
        old_bar.destroy()
        bar = tk.Canvas(
            frame, width=12, bg=BG, highlightthickness=0, bd=0,
            relief="flat", cursor="arrow",
        )
        bar.pack(side="right", fill="y")
        widget.vbar = bar

        state = {"first": 0.0, "last": 1.0, "drag_y": None, "drag_first": 0.0}
        thumb = {"top": 0.0, "bottom": 1.0}

        def redraw(_event=None):
            height = max(1, bar.winfo_height())
            bar.delete("all")
            bar.create_rectangle(0, 0, 12, height, fill=BG, outline=BG, tags="track")
            if state["last"] - state["first"] >= 0.999:
                top, bottom = 0, height
            else:
                min_thumb = min(28, height)
                top = int(state["first"] * height)
                bottom = max(top + min_thumb, int(state["last"] * height))
                bottom = min(height, bottom)
                top = max(0, min(top, bottom - min_thumb))
            thumb["top"], thumb["bottom"] = top, bottom
            # Narrow inset gives the scrollbar a deliberate terminal look.
            bar.create_rectangle(3, top + 2, 9, max(top + 3, bottom - 2),
                                 fill=GREEN_DIM, outline=GREEN_DIM, tags="thumb")

        def set_thumb(first, last):
            try:
                state["first"] = float(first)
                state["last"] = float(last)
                redraw()
            except (ValueError, tk.TclError):
                pass

        def move_to_pointer(event):
            height = max(1, bar.winfo_height())
            span = max(0.001, state["last"] - state["first"])
            fraction = (event.y / height) - span / 2
            widget.yview_moveto(max(0.0, min(1.0, fraction)))

        def press(event):
            if thumb["top"] <= event.y <= thumb["bottom"]:
                state["drag_y"] = event.y
                state["drag_first"] = state["first"]
                bar.configure(cursor="hand2")
            else:
                height = max(1, bar.winfo_height())
                if event.y < thumb["top"]:
                    widget.yview_scroll(-1, "pages")
                else:
                    widget.yview_scroll(1, "pages")

        def drag(event):
            if state["drag_y"] is None:
                return
            height = max(1, bar.winfo_height())
            delta = (event.y - state["drag_y"]) / height
            widget.yview_moveto(max(0.0, min(1.0, state["drag_first"] + delta)))

        def release(_event):
            state["drag_y"] = None
            bar.configure(cursor="arrow")

        bar.configure(cursor="arrow")
        bar.bind("<Configure>", redraw)
        bar.bind("<Button-1>", press)
        bar.bind("<B1-Motion>", drag)
        bar.bind("<ButtonRelease-1>", release)
        bar.bind("<Enter>", lambda _e: bar.itemconfigure("thumb", fill=GREEN, outline=GREEN))
        bar.bind("<Leave>", lambda _e: bar.itemconfigure("thumb", fill=GREEN_DIM, outline=GREEN_DIM))
        widget.configure(yscrollcommand=set_thumb)
        bar.bind("<MouseWheel>", lambda e: widget.yview_scroll(int(-1 * (e.delta / 120)), "units"))
        redraw()
    except tk.TclError:
        # A scrollbar styling failure must never prevent the archive from opening.
        pass


def create_themed_scrollbar(parent, widget, width=12):
    """Create a themed vertical scrollbar for a Listbox, Text, or Canvas."""
    bar = tk.Canvas(parent, width=width, bg=BG, highlightthickness=0, bd=0,
                    relief="flat", cursor="arrow")
    state = {"first": 0.0, "last": 1.0, "drag_y": None, "drag_first": 0.0}
    thumb = {"top": 0, "bottom": 1}

    def redraw(_event=None):
        height = max(1, bar.winfo_height())
        bar.delete("all")
        bar.create_rectangle(0, 0, width, height, fill=BG, outline=BG)
        if state["last"] - state["first"] >= 0.999:
            top, bottom = 0, height
        else:
            minimum = min(28, height)
            top = int(state["first"] * height)
            bottom = max(top + minimum, int(state["last"] * height))
            bottom = min(height, bottom)
            top = max(0, min(top, bottom - minimum))
        thumb["top"], thumb["bottom"] = top, bottom
        bar.create_rectangle(3, top + 2, width - 3, max(top + 3, bottom - 2),
                             fill=GREEN_DIM, outline=GREEN_DIM, tags="thumb")

    def set_thumb(first, last):
        try:
            state["first"], state["last"] = float(first), float(last)
            redraw()
        except (ValueError, tk.TclError):
            pass

    def press(event):
        if thumb["top"] <= event.y <= thumb["bottom"]:
            state["drag_y"] = event.y
            state["drag_first"] = state["first"]
            bar.configure(cursor="hand2")
        else:
            widget.yview_scroll(-1 if event.y < thumb["top"] else 1, "pages")

    def drag(event):
        if state["drag_y"] is None:
            return
        height = max(1, bar.winfo_height())
        delta = (event.y - state["drag_y"]) / height
        widget.yview_moveto(max(0.0, min(1.0, state["drag_first"] + delta)))

    def release(_event=None):
        state["drag_y"] = None
        bar.configure(cursor="arrow")

    def jump_to_pointer(event):
        height = max(1, bar.winfo_height())
        span = max(0.001, state["last"] - state["first"])
        widget.yview_moveto(max(0.0, min(1.0, event.y / height - span / 2)))

    widget.configure(yscrollcommand=set_thumb)
    bar.bind("<Configure>", redraw)
    bar.bind("<Button-1>", press)
    bar.bind("<B1-Motion>", drag)
    bar.bind("<ButtonRelease-1>", release)
    bar.bind("<Double-Button-1>", jump_to_pointer)
    bar.bind("<MouseWheel>", lambda event: widget.yview_scroll(
        int(-event.delta / 120) or (-1 if event.delta > 0 else 1), "units"))
    bar.bind("<Enter>", lambda _event: bar.itemconfigure("thumb", fill=GREEN, outline=GREEN))
    bar.bind("<Leave>", lambda _event: bar.itemconfigure("thumb", fill=GREEN_DIM, outline=GREEN_DIM))
    return bar

# ============================================================
# MAIN APPLICATION
# ============================================================

class LSHApplication:

    def __init__(self, root):
        self.root = root
        self.root._lsh_application = self
        self.root.title(f"{APP_NAME} // OPERATIONS TERMINAL")
        self.root.geometry("1050x720")
        self.root.minsize(760, 520)
        self.root.configure(bg=BG)
        apply_custom_chrome(self.root, "OPERATIONS TERMINAL", main=True, resizable=True)

        self.is_typing = False
        self.animation_id = None
        self.pending_text = ""
        self.pending_tags = []
        self.pending_index = 0
        self.command_history = []
        self.command_history_index = None
        self.command_history_draft = ""
        self.db = None
        self.database_connected = False
        self.current_user = None
        self._startup_connection_pending = True
        self.storage_status_label = None
        self.external_signal_label = None
        self.notifications_status_label = None

        self.setup_fonts()
        self.build_interface()
        self.crt_effect = CRTDisplayEffect(self.root)
        try:
            display_preferences = load_app_preferences()
            self.crt_effect.configure(
                enabled=display_preferences.get("crt_filter", False),
                animations=display_preferences.get("crt_animations", True),
                palette=display_preferences.get("crt_palette", "Classic Green"),
            )
        except Exception:
            self.crt_effect.configure(enabled=False)
        self.update_storage_status()

        # Ensure command entry gets focus and is enabled when main window gains focus
        # This helps with Alt+Tab focus restoration issues
        self.root.bind("<FocusIn>", lambda e: self._ensure_command_entry_ready())

        self.root.protocol("WM_DELETE_WINDOW", self.close_application)
        self.root._lsh_close_callback = self.close_application
        self.root.after(350, self.boot_sequence)
        # Schedule periodic storage status updates (every 30 seconds)
        self.root.after(30000, self._update_storage_periodically)
        self.root.after(12000, self._update_notifications_periodically)
        self.root.after(30000, self._update_user_presence_periodically)

    def _update_user_presence_periodically(self):
        try:
            if self.current_user and self.db and self.database_connected:
                OperationService(self.db).mark_online(self.current_user["id"])
        except Exception:
            pass
        try:
            if self.root.winfo_exists():
                self.root.after(30000, self._update_user_presence_periodically)
        except Exception:
            pass

    def _update_storage_periodically(self):
        if self.database_connected:
            try:
                check_postgresql_connection()
                self.db.purge_expired_deleted_documents()
            except (PostgreSQLConnectionError, ValueError) as exc:
                self.write(f"[WARNING] PostgreSQL is unavailable: {exc}\n", "warning")
                self.set_database_connection_state(False)
            except Exception as exc:
                self.write(
                    f"[ERROR] Shared database maintenance failed ({type(exc).__name__}).\n",
                    "error",
                )
        self.update_storage_status()
        self.root.after(30000, self._update_storage_periodically)

    def _update_notifications_periodically(self):
        try:
            label = getattr(self, "notifications_status_label", None)
            if label and label.winfo_exists():
                if not self.database_connected or not self.db or not self.current_user:
                    label.configure(text="LOCKED" if not self.current_user else "UNAVAILABLE", fg=YELLOW)
                else:
                    count = OperationService(self.db).unread_notification_count(self.current_user["id"])
                    label.configure(text=f"{count} UNREAD" if count else "CLEAR", fg=RED if count else GREEN)
        except Exception:
            try:
                if self.notifications_status_label:
                    self.notifications_status_label.configure(text="UNAVAILABLE", fg=YELLOW)
            except tk.TclError:
                pass
        try:
            self.root.after(12000, self._update_notifications_periodically)
        except tk.TclError:
            pass

    def set_database_connection_state(self, connected):
        self.database_connected = bool(connected)
        if not self.database_connected:
            self.current_user = None
            self.update_session_display()
        if self.external_signal_label:
            self.external_signal_label.configure(
                text="ONLINE" if self.database_connected else "NO CONTACT",
                fg=GREEN if self.database_connected else RED,
            )
        if not self.database_connected and self.storage_status_label:
            self.storage_status_label.configure(text="NO CONTACT", fg=RED)

    def unlock_window_drag(self):
        try:
            self.root._lsh_drag_locked = False
        except tk.TclError:
            pass

    # --------------------------------------------------------
    # FONTS
    # --------------------------------------------------------

    def setup_fonts(self):
        self.font_title = font.Font(
            family="Consolas",
            size=19,
            weight="bold",
        )

        self.font_normal = font.Font(
            family="Consolas",
            size=10,
        )

        self.font_small = font.Font(
            family="Consolas",
            size=9,
        )

        self.font_archive = font.Font(
            family="Consolas",
            size=10,
        )

    # --------------------------------------------------------
    # INTERFACE
    # --------------------------------------------------------

    def build_interface(self):
        self.container = tk.Frame(self.root, bg=BG)
        self.container.pack(
            fill="both",
            expand=True,
            padx=18,
            pady=14,
        )

        # Use grid for the main sections.
        # Only the archive row expands vertically.
        self.container.columnconfigure(0, weight=1)
        self.container.rowconfigure(2, weight=1)

        # ================= HEADER =================

        header = tk.Frame(
            self.container,
            bg=PANEL,
            highlightbackground=GREEN_DIM,
            highlightthickness=1,
        )
        header.grid(
            row=0,
            column=0,
            sticky="ew",
            pady=(0, 12),
        )

        header_left = tk.Frame(header, bg=PANEL)
        header_left.pack(
            side="left",
            padx=18,
            pady=15,
        )

        tk.Label(
            header_left,
            text="⬡  LSH DATA BANK",
            font=self.font_title,
            bg=PANEL,
            fg=GREEN,
        ).pack(anchor="w")

        tk.Label(
            header_left,
            text=f"SECURE TERMINAL INTERFACE  //  BUILD {BUILD}",
            font=self.font_small,
            bg=PANEL,
            fg=CYAN,
        ).pack(anchor="w", pady=(5, 0))

        self.connection_label = tk.Label(
            header,
            text="● INITIALIZING",
            font=self.font_small,
            bg=PANEL,
            fg=YELLOW,
        )
        self.connection_label.pack(
            side="right",
            padx=18,
        )

        # ================= STATUS DASHBOARD =================

        dashboard = tk.Frame(self.container, bg=BG)
        dashboard.grid(
            row=1,
            column=0,
            sticky="ew",
            pady=(0, 12),
        )

        self.create_status_card(
            dashboard, "DIVISIONS", "NOMINAL", GREEN
        )
        self.storage_status_label = self.create_status_card(
            dashboard, "STORAGE", "0%", CYAN
        )
        self.create_status_card(
            dashboard, "NAVIGATION", "ONLINE", GREEN
        )
        self.external_signal_label = self.create_status_card(
            dashboard, "EXTERNAL SIGNAL", "NO CONTACT", RED
        )
        self.notifications_status_label = self.create_status_card(
            dashboard, "NOTIFICATIONS", "LOCKED", YELLOW
        )
        for widget in (self.notifications_status_label, self.notifications_status_label.master):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _event: self.messages_command())

        # ================= ARCHIVE AREA =================

        archive_frame = tk.Frame(
            self.container,
            bg=PANEL,
            highlightbackground=GREEN_DIM,
            highlightthickness=1,
        )
        archive_frame.grid(
            row=2,
            column=0,
            sticky="nsew",
        )

        archive_frame.columnconfigure(0, weight=1)
        archive_frame.rowconfigure(1, weight=1)

        archive_header = tk.Frame(
            archive_frame,
            bg=PANEL_LIGHT,
        )
        archive_header.grid(
            row=0,
            column=0,
            sticky="ew",
        )

        session_panel = tk.Frame(archive_header, bg=PANEL_LIGHT)
        session_panel.pack(side="left", fill="x", expand=True, padx=(14, 8), pady=8)

        tk.Label(
            session_panel,
            text="ACTIVE OPERATOR",
            font=("Consolas", 8, "bold"),
            bg=PANEL_LIGHT,
            fg=MUTED,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        self.session_name_label = tk.Label(
            session_panel,
            text="SESSION LOCKED",
            font=("Consolas", 11, "bold"),
            bg=PANEL_LIGHT,
            fg=WHITE,
            anchor="w",
        )
        self.session_name_label.grid(row=1, column=0, sticky="w", pady=(2, 0))

        self.session_meta_label = tk.Label(
            session_panel,
            text="Authenticate with LOGIN to identify yourself",
            font=("Consolas", 8),
            bg=PANEL_LIGHT,
            fg=MUTED,
            anchor="w",
        )
        self.session_meta_label.grid(row=2, column=0, sticky="w", pady=(2, 0))

        clearance_panel = tk.Frame(
            archive_header,
            bg=PANEL_LIGHT,
            highlightbackground=GREEN_DIM,
            highlightthickness=1,
        )
        clearance_panel.pack(side="right", padx=(8, 12), pady=8)

        self.clearance_level_label = tk.Label(
            clearance_panel,
            text="L—",
            font=("Consolas", 15, "bold"),
            bg=PANEL_LIGHT,
            fg=GREEN,
            padx=10,
            pady=1,
        )
        self.clearance_level_label.pack(side="left")

        clearance_text_frame = tk.Frame(clearance_panel, bg=PANEL_LIGHT)
        clearance_text_frame.pack(side="left", padx=(0, 10), pady=4)
        tk.Label(
            clearance_text_frame,
            text="CLEARANCE",
            font=("Consolas", 7, "bold"),
            bg=PANEL_LIGHT,
            fg=MUTED,
            anchor="w",
        ).pack(anchor="w")
        self.clearance_name_label = tk.Label(
            clearance_text_frame,
            text="NOT AUTHENTICATED",
            font=("Consolas", 8, "bold"),
            bg=PANEL_LIGHT,
            fg=WHITE,
            anchor="w",
        )
        self.clearance_name_label.pack(anchor="w", pady=(2, 0))

        self.archive_status = tk.Label(
            archive_header,
            text="SYSTEM LOG",
            font=self.font_small,
            bg=PANEL_LIGHT,
            fg=GREEN,
            padx=12,
        )
        self.archive_status.pack(side="right")

        self.output = ScrolledText(
            archive_frame,
            bg=BG,
            fg=WHITE,
            insertbackground=GREEN,
            selectbackground=GREEN_DIM,
            selectforeground=WHITE,
            font=self.font_archive,
            wrap="word",
            relief="flat",
            borderwidth=0,
            padx=16,
            pady=14,
            spacing1=2,
            spacing3=3,
            state="disabled",
        )
        style_scrollbar(self.output)
        self.output.grid(
            row=1,
            column=0,
            sticky="nsew",
            padx=2,
            pady=2,
        )

        self.configure_text_styles()

        # ================= COMMAND INPUT =================

        command_frame = tk.Frame(
            self.container,
            bg=PANEL,
            highlightbackground=GREEN_DIM,
            highlightthickness=1,
        )
        command_frame.grid(
            row=3,
            column=0,
            sticky="ew",
            pady=(12, 0),
        )

        tk.Label(
            command_frame,
            text="LSH >",
            font=("Consolas", 11, "bold"),
            bg=PANEL,
            fg=GREEN,
        ).pack(
            side="left",
            padx=(12, 8),
            pady=12,
        )

        self.command_entry = tk.Entry(
            command_frame,
            bg=PANEL,
            fg=WHITE,
            insertbackground=GREEN,
            font=self.font_normal,
            relief="flat",
            bd=0,
        )
        self.command_entry.pack(
            side="left",
            fill="x",
            expand=True,
            padx=(0, 12),
            pady=12,
        )
        self.command_entry.bind(
            "<Return>",
            self.handle_command,
        )
        self.command_entry.bind("<Up>", self._recall_command)
        self.command_entry.bind("<Down>", self._recall_command)

        # ================= FOOTER =================

        tk.Label(
            self.container,
            text=(
                "LSH SECURE NETWORK  //  "
                "AUTHORIZED PERSONNEL ONLY"
            ),
            font=("Consolas", 8),
            bg=BG,
            fg=MUTED,
        ).grid(
            row=4,
            column=0,
            sticky="ew",
            pady=(9, 0),
        )

        self.command_entry.focus_set()
        self.update_session_display()

    def update_session_display(self):
        """Refresh the operator identity and clearance badge in the archive header."""
        user = self.current_user
        if not user:
            self.session_name_label.configure(text="SESSION LOCKED", fg=WHITE)
            self.session_meta_label.configure(
                text="Authenticate with LOGIN to identify yourself", fg=MUTED
            )
            self.clearance_level_label.configure(text="L—", fg=MUTED)
            self.clearance_name_label.configure(text="NOT AUTHENTICATED", fg=MUTED)
            return

        display_name = (user.get("display_name") or user.get("username") or "UNKNOWN OPERATOR").strip()
        clearance = int(user.get("clearance", 1))
        clearance_name = CLEARANCES.get(clearance, "UNKNOWN")
        division = user.get("division") or "UNASSIGNED"
        rank = user.get("rank") or "UNRANKED"
        role = user.get("role") or "AGENT"

        self.session_name_label.configure(text=display_name.upper(), fg=GREEN)
        self.session_meta_label.configure(
            text=f"@{user.get('username', 'unknown')}  //  {rank}  //  GRADE: {user.get('credit_grade', 'RECRUTA')}  //  {division}  //  {role}",
            fg=CYAN,
        )
        self.clearance_level_label.configure(text=f"L{clearance}", fg=GREEN if clearance >= 4 else CYAN)
        self.clearance_name_label.configure(text=clearance_name, fg=WHITE)

    def update_storage_status(self):
        if not self.storage_status_label:
            return

        if not self.database_connected or not self.db:
            self.storage_status_label.configure(text="NO CONTACT", fg=RED)
            return

        try:
            db_size = self.db.storage_size()
        except Exception as exc:
            self.set_database_connection_state(False)
            self.write(
                f"[ERROR] Could not read shared database storage ({type(exc).__name__}).\n",
                "error",
            )
            return
        storage_percentage = db_size / (1024 ** 3) * 100
        if db_size >= 1024 * 1024:
            size_display = f"{db_size / (1024 * 1024):.1f} MB"
        else:
            size_display = f"{db_size / 1024:.1f} KB"
        self.storage_status_label.configure(
            text=f"{size_display} ({storage_percentage:.1f}%)",
            fg=CYAN,
        )

    # --------------------------------------------------------
    # TEXT STYLES
    # --------------------------------------------------------

    def configure_text_styles(self):
        # General system messages
        self.output.tag_configure(
            "system",
            foreground=GREEN,
        )

        self.output.tag_configure(
            "info",
            foreground=CYAN,
        )

        self.output.tag_configure(
            "warning",
            foreground=YELLOW,
        )

        self.output.tag_configure(
            "error",
            foreground=RED,
        )

        self.output.tag_configure(
            "success",
            foreground=GREEN,
            font=("Consolas", 10, "bold"),
        )

        # Default lore paragraphs
        self.output.tag_configure(
            "lore",
            foreground=WHITE,
            spacing1=2,
            spacing3=5,
        )

        # Main research section headings
        self.output.tag_configure(
            "section",
            foreground=GREEN,
            font=("Consolas", 12, "bold"),
            spacing1=14,
            spacing3=7,
        )

        # Report IDs and document subsections
        self.output.tag_configure(
            "report",
            foreground=CYAN,
            font=("Consolas", 11, "bold"),
            spacing1=10,
            spacing3=5,
        )

        # Metadata labels and values
        self.output.tag_configure(
            "field_label",
            foreground=CYAN,
            font=("Consolas", 10, "bold"),
        )

        self.output.tag_configure(
            "field_value",
            foreground=FIELD_VALUE,
        )

        # Procedures and lists
        self.output.tag_configure(
            "procedure",
            foreground=WHITE,
            lmargin1=18,
            lmargin2=32,
            spacing1=2,
            spacing3=5,
        )

        # Quoted text and blockquotes
        self.output.tag_configure(
            "quote",
            foreground=WHITE,
            lmargin1=18,
            lmargin2=24,
            spacing1=3,
            spacing3=5,
        )

        # Decorative dividers
        self.output.tag_configure(
            "separator",
            foreground=GREEN_DIM,
            font=("Consolas", 10),
            spacing1=5,
            spacing3=5,
        )

        # Conclusions and archive completion messages
        self.output.tag_configure(
            "conclusion",
            foreground=GREEN,
            font=("Consolas", 10, "bold"),
            lmargin1=12,
            spacing1=2,
            spacing3=4,
        )

        # Existing document header styles
        self.output.tag_configure(
            "heading",
            foreground=CYAN,
            font=("Consolas", 11, "bold"),
            spacing1=8,
            spacing3=5,
        )

        self.output.tag_configure(
            "metadata",
            foreground=WHITE,
        )

    # --------------------------------------------------------
    # STATUS CARDS
    # --------------------------------------------------------

    def create_status_card(self, parent, label, value, color):
        card = tk.Frame(
            parent,
            bg=PANEL,
            highlightbackground=GREEN_DIM,
            highlightthickness=1,
        )

        card.pack(
            side="left",
            fill="both",
            expand=True,
            padx=(0, 8),
        )

        tk.Label(
            card,
            text=label,
            font=("Consolas", 8),
            bg=PANEL,
            fg=MUTED,
        ).pack(
            anchor="w",
            padx=10,
            pady=(9, 4),
        )

        value_label = tk.Label(
            card,
            text=value,
            font=("Consolas", 11, "bold"),
            bg=PANEL,
            fg=color,
        )
        value_label.pack(
            anchor="w",
            padx=10,
            pady=(0, 10),
        )

        return value_label

    # --------------------------------------------------------
    # TEXT OUTPUT HELPERS
    # --------------------------------------------------------

    def write(self, text, tag=None):
        self.output.configure(state="normal")

        if tag:
            self.output.insert("end", text, tag)
        else:
            self.output.insert("end", text)

        self.output.see("end")
        self.output.configure(state="disabled")

    def _play_console_easter_egg(self, kind):
        """Play complete cached ASCII animations, downloading source data on first use."""
        if getattr(self, "_easter_egg_running", False):
            self.write("[INFO] An ASCII easter egg is already running.\n", "info")
            return
        self._easter_egg_running = True
        kind = "BADAPPLE" if kind == "BADAPPLE" else "RICKROLL"
        cache_dir = Path.home() / ".lsh_data_bank" / "easter_eggs"
        cache_path = cache_dir / ("bad_apple_full_frames.json.gz" if kind == "BADAPPLE" else "rickroll_frames.py")
        url = "https://raw.githubusercontent.com/johnsoupir/ASCII_Rickroll/main/Python/frames.py"
        title = "BAD APPLE // FULL ASCII SIGNAL" if kind == "BADAPPLE" else "NEVER GONNA GIVE YOU UP // FULL ASCII SIGNAL"
        self.stop_typewriter()
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("end", f"\n{title}\n\nLoading full frame sequence...\n"
                                  "First use downloads and caches the ASCII animation; later plays work offline.\n"
                                  "Bad Apple loads every ASCII frame from the source frame directory.\n")
        self.output.see("end")
        self.output.configure(state="disabled")

        def load_frames():
            try:
                cache_dir.mkdir(parents=True, exist_ok=True)
                def fetch_bytes(source_url, limit=30 * 1024 * 1024):
                    last_error = None
                    for attempt in range(3):
                        try:
                            request = urllib.request.Request(
                                source_url, headers={"User-Agent": "LSH-Data-Bank/10.0.28"}
                            )
                            with urllib.request.urlopen(request, timeout=25) as response:
                                data = response.read(limit + 1)
                            if len(data) > limit:
                                raise ValueError("ASCII animation source exceeded the 30 MB safety limit.")
                            return data
                        except Exception as error:
                            last_error = error
                            if attempt < 2:
                                time.sleep(0.4 * (attempt + 1))
                    raise last_error

                if kind == "RICKROLL":
                    if not cache_path.exists() or cache_path.stat().st_size == 0:
                        cache_path.write_bytes(fetch_bytes(url))
                    source = cache_path.read_text(encoding="utf-8", errors="replace")
                    match = re.search(r'FRAMES\s*=\s*"""(.*?)"""', source, re.DOTALL)
                    if not match:
                        raise ValueError("The Rickroll frame data could not be parsed.")
                    lines = match.group(1).strip("\n").splitlines()
                    if len(lines) < 36:
                        raise ValueError("The Rickroll frame data is incomplete.")
                    frames = [("\n".join(lines[offset:offset + 36]), 115)
                              for offset in range(0, len(lines) - 35, 36)]
                else:
                    if cache_path.exists() and cache_path.stat().st_size:
                        with gzip.open(cache_path, "rt", encoding="utf-8") as cached:
                            ascii_frames = json.load(cached)
                    else:
                        tree_url = "https://api.github.com/repos/trung-kieen/bad-apple-ascii/git/trees/main?recursive=1"
                        tree_data = json.loads(fetch_bytes(tree_url).decode("utf-8"))
                        paths = sorted(
                            item["path"] for item in tree_data.get("tree", [])
                            if item.get("type") == "blob" and item.get("path", "").startswith("frames-ascii/")
                        )
                        if tree_data.get("truncated") or not paths:
                            raise ValueError("Could not retrieve the complete Bad Apple ASCII frame list.")
                        if len(paths) > 20000:
                            raise ValueError("Bad Apple frame count exceeded the safety limit.")
                        ascii_frames = [None] * len(paths)
                        total_bytes = 0
                        completed = 0
                        def fetch_frame(index_path):
                            index, frame_path = index_path
                            frame_url = "https://raw.githubusercontent.com/trung-kieen/bad-apple-ascii/main/" + urllib.parse.quote(frame_path)
                            return index, fetch_bytes(frame_url, limit=64 * 1024)
                        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
                            futures = [pool.submit(fetch_frame, item) for item in enumerate(paths)]
                            for future in concurrent.futures.as_completed(futures):
                                index, payload = future.result()
                                total_bytes += len(payload)
                                if total_bytes > 30 * 1024 * 1024:
                                    raise ValueError("Bad Apple ASCII frame data exceeded the 30 MB cache limit.")
                                ascii_frames[index] = payload.decode("utf-8", errors="replace").rstrip("\r\n")
                                completed += 1
                                if completed % 100 == 0 or completed == len(paths):
                                    self.root.after(0, lambda done=completed, total=len(paths): update_loading(done, total))
                        with gzip.open(cache_path, "wt", encoding="utf-8") as cached:
                            json.dump(ascii_frames, cached, ensure_ascii=False, separators=(",", ":"))
                    frames = [(frame, 24) for frame in ascii_frames if frame]
                    if not frames:
                        raise ValueError("The Bad Apple animation contained no ASCII frames.")
                self.root.after(0, lambda: play_frames(frames))
            except Exception as exc:
                self.root.after(0, lambda error=str(exc): fail(error))

        def update_loading(done, total):
            try:
                if self.root.winfo_exists() and self._easter_egg_running:
                    self.output.configure(state="normal")
                    self.output.delete("1.0", "end")
                    self.output.insert("end", f"\n{title}\n\nDownloading complete ASCII sequence: {done:,}/{total:,} frames\n")
                    self.output.see("end")
                    self.output.configure(state="disabled")
            except tk.TclError:
                pass

        def fail(error):
            self._easter_egg_running = False
            self.write(f"\n[ASCII SIGNAL FAILED] {error}\n"
                       "Connect to the internet once and run the command again.\n", "error")

        def play_frames(frames, index=0):
            try:
                if not self.root.winfo_exists():
                    self._easter_egg_running = False
                    return
                if index >= len(frames):
                    self._easter_egg_running = False
                    self.write("\n[END OF TRANSMISSION]\n", "info")
                    return
                frame, delay = frames[index]
                self.output.configure(state="normal")
                self.output.delete("1.0", "end")
                self.output.insert("end", f"\n{title}  // FRAME {index + 1}/{len(frames)}\n\n{frame}\n")
                self.output.see("end")
                self.output.configure(state="disabled")
                self.root.after(delay, lambda: play_frames(frames, index + 1))
            except tk.TclError:
                self._easter_egg_running = False

        threading.Thread(target=load_frames, name="lsh-ascii-easter-egg", daemon=True).start()

    def _recall_command(self, event):
        if not self.command_history:
            return "break"
        if event.keysym == "Up":
            if self.command_history_index is None:
                self.command_history_draft = self.command_entry.get()
                self.command_history_index = len(self.command_history)
            if self.command_history_index > 0:
                self.command_history_index -= 1
            recalled = self.command_history[self.command_history_index]
        else:
            if self.command_history_index is None:
                return "break"
            self.command_history_index += 1
            if self.command_history_index >= len(self.command_history):
                self.command_history_index = None
                recalled = self.command_history_draft
            else:
                recalled = self.command_history[self.command_history_index]
        self.command_entry.delete(0, tk.END)
        self.command_entry.insert(0, recalled)
        self.command_entry.icursor(tk.END)
        return "break"

    def clear_output(self):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.configure(state="disabled")

    def _activate_database(self):
        database = get_database(
            connection_state_callback=self.set_database_connection_state,
            initialize=False,
        )
        if database is None:
            raise ValueError("PostgreSQL is not configured. Run DATABASE CONNECT to set it up.")
        database.initialize()
        database.import_lore(LORE_DIR)
        self.db = database
        self.set_database_connection_state(True)
        self._ensure_initial_administrator()
        self.update_storage_status()
        if self._startup_connection_pending:
            self._startup_connection_pending = False
            self._auto_login_if_remembered()

    def _auto_login_if_remembered(self):
        try:
            saved = remembered_login()
        except ValueError as exc:
            self.write(f"[WARNING] Remembered login unavailable: {exc}\n", "warning")
            return
        if not saved:
            return
        username, password = saved
        user = self.db.authenticate(username, password)
        if not user:
            self.write("[WARNING] Remembered login was rejected; sign in manually.\n", "warning")
            return
        self._complete_login(user)
        self.write("[SECURITY] Remembered operator session restored from Windows Credential Manager.\n", "success")

    def _complete_login(self, user):
        self.current_user = user
        try:
            OperationService(self.db).mark_online(user["id"])
        except Exception:
            pass
        self.update_session_display()
        self.db.audit_event(user["id"], "LOGIN", "user", user["id"], "successful login")
        self.write(f"[SECURITY] Authenticated: {user['display_name']} // {user['role']}\n", "success")
        self.write(
            f"[SECURITY] Rank: {user['rank']} | Division: "
            f"{user['division'] or 'UNASSIGNED'} | Clearance: {user['clearance']}\n",
            "info",
        )

    def _ensure_initial_administrator(self):
        while self.db.user_count() == 0:
            values = themed_form(
                self.root,
                "Initial Administrator Setup",
                "Create the first administrator for the shared PostgreSQL database.",
                [
                    {"key": "username", "label": "Administrator username *", "required": True},
                    {"key": "display", "label": "Display name *", "required": True},
                    {"key": "password", "label": "Password (at least 10 characters) *", "type": "password", "required": True},
                    {"key": "confirm", "label": "Confirm password *", "type": "password", "required": True},
                ],
                width=560,
                height=490,
            )
            if values is None:
                self.write("[WARNING] No shared administrator account exists yet.\n", "warning")
                return
            if len(values["password"]) < 10 or values["password"] != values["confirm"]:
                themed_notice(
                    self.root,
                    "Administrator Setup",
                    "Passwords must match and contain at least 10 characters.",
                    warning=True,
                )
                continue
            try:
                self.db.create_user(
                    values["username"],
                    values["display"],
                    values["password"],
                    rank="CAPITÃO",
                    division=None,
                    clearance=5,
                    role="ADMIN",
                    credit_grade="SUPERINTENDENTE",
                )
                self.write("[SUCCESS] Shared administrator account created.\n", "success")
            except Exception as exc:
                self.write(f"[ERROR] Could not create administrator: {exc}\n", "error")
                return

    def database_command(self, argument=""):
        action = argument.strip().upper() or "STATUS"
        if action == "STATUS":
            try:
                dsn, _sslmode, _sslrootcert = connection_settings()
            except ValueError as exc:
                self.set_database_connection_state(False)
                self.write(f"[ERROR] {exc}\n", "error")
                return
            if not dsn:
                self.set_database_connection_state(False)
                self.write(
                    "\nDATABASE CONNECTION STATUS\n"
                    "  Shared PostgreSQL: NOT CONFIGURED\n"
                    "  External signal: NO CONTACT\n"
                    "  Run DATABASE CONNECT to enter connection settings.\n",
                    "warning",
                )
                return
            try:
                info = check_postgresql_connection()
                if not self.database_connected or not self.db:
                    self._activate_database()
                else:
                    self.update_storage_status()
            except Exception as exc:
                self.set_database_connection_state(False)
                self.write(
                    f"[ERROR] PostgreSQL is unavailable: {safe_database_error(exc)} "
                    "Run DATABASE CONNECT to retry.\n",
                    "error",
                )
                return
            self.write(
                "\nDATABASE CONNECTION STATUS\n"
                "  Active application storage: SHARED POSTGRESQL\n"
                "  External signal: ONLINE\n"
                f"  Database: {info.database}\n"
                f"  Account: {info.username}\n"
                f"  Server: {info.server_version}\n",
                "success",
            )
        elif action == "CONNECT":
            try:
                try:
                    dsn, _sslmode, _sslrootcert = connection_settings()
                except ValueError as exc:
                    if "LSH_DATABASE_SSLMODE" in str(exc):
                        raise
                    dsn = ""
                if not dsn:
                    info = show_database_setup(self.root)
                    if info is None:
                        self.set_database_connection_state(False)
                        self.write("[WARNING] Setup cancelled; external signal remains NO CONTACT.\n", "warning")
                        return
                else:
                    info = check_postgresql_connection()
                self._activate_database()
            except Exception as exc:
                self.set_database_connection_state(False)
                self.write(
                    f"[ERROR] PostgreSQL connection failed: {safe_database_error(exc)} "
                    "Run DATABASE CONNECT to retry.\n",
                    "error",
                )
                return
            self.write(
                "[SUCCESS] Shared PostgreSQL application storage is connected.\n"
                f"  Database: {info.database}\n"
                f"  Account: {info.username}\n"
                f"  Server: {info.server_version}\n",
                "success",
            )
        else:
            self.write("[INFO] DATABASE STATUS | DATABASE CONNECT\n", "info")

    # --------------------------------------------------------
    # BOOT SEQUENCE
    # --------------------------------------------------------

    def boot_sequence(self):
        self.clear_output()

        self.boot_messages = [
            (
                "[SYSTEM] Initializing data interface...",
                "system",
            ),
            (
                "[SYSTEM] Preparing shared archive interface...",
                "info",
            ),
            (
                "[SYSTEM] Waiting for shared database connection...",
                "system",
            ),
            (
                "[WARNING] External signal: NO CONTACT.",
                "warning",
            ),
            (
                "[SYSTEM] Use DATABASE STATUS or DATABASE CONNECT to retry.",
                "warning",
            ),
            (
                "[SYSTEM] LSH terminal ready.",
                "success",
            ),
        ]

        self.boot_index = 0
        self.animate_boot_message()

    def animate_boot_message(self):
        if self.boot_index >= len(self.boot_messages):
            self.write(
                "\nDATABASE STATUS | DATABASE CONNECT | EXIT\n",
                "info",
            )
            try:
                if load_app_preferences()["auto_connect"]:
                    self.root.after_idle(lambda: self.database_command("CONNECT"))
            except ValueError as exc:
                self.write(f"[ERROR] Application preferences unavailable: {exc}\n", "error")

            self.connection_label.configure(
                text="● ONLINE",
                fg=GREEN,
            )

            self.archive_status.configure(
                text="SYSTEM READY",
            )

            self.command_entry.focus_set()
            # Boot finished and native frame styling has long since been applied:
            # it is now safe to let the user move/maximize the window.
            self.root.after(600, self.unlock_window_drag)
            return

        message, tag = self.boot_messages[self.boot_index]
        self.write(message + "\n", tag)

        self.boot_index += 1
        self.root.after(
            450,
            self.animate_boot_message,
        )

    # --------------------------------------------------------
    # LORE FORMATTING
    # --------------------------------------------------------

    def lore_tag_for_line(self, line):
        stripped = line.strip()
        upper = stripped.upper()

        if not stripped:
            return "lore"

        # Decorative archive separators
        if stripped in {
            "**_**...-",
            "**_**...-;",
            "_=_",
            "**_",
            "_=_=",
        }:
            return "separator"

        if (
            stripped.startswith("**_")
            or stripped.startswith("_=_")
        ):
            return "separator"

        # Lines made entirely of decorative characters
        if (
            len(stripped) >= 2
            and all(char in "=_-*." for char in stripped)
        ):
            return "separator"

        # Report heading must be checked before generic brackets.
        if upper.startswith("[ REPORT #"):
            return "report"

        # Research sections
        if stripped.startswith("[") and stripped.endswith("]"):
            return "section"

        # Subsection headings
        if upper in {
            "RESULTS:",
            "CONCLUSION:",
            "EXPERIMENTAL PROCEDURES:",
            "PROCEDURES:",
        }:
            return "report"

        # Archive completion markers
        if stripped.startswith(">"):
            return "conclusion"

        # Experimental procedure list
        if stripped.startswith("- "):
            return "procedure"

        # Metadata fields
        metadata_fields = (
            "PESQUISA DIVISION",
            "ACCESS LEVEL:",
            "ACESS LEVEL:",
            "DATABASE:",
            "STATUS:",
            "AREA OF RESEARCH:",
            "RESEARCH GOAL:",
            "TIMESTAMP:",
            "OPERATOR:",
            "OPERATION:",
            "DOCUMENT:",
            "DESCRIPTION:",
            "SUBJECT:",
            "ABILITY CLASSIFICATION:",
            "SECURITY:",
            "ARCHIVE FILE:",
        )

        if upper.startswith(metadata_fields):
            return "field"

        return "lore"

    def format_lore_line(self, line):
        """
        Return styled segments for one original line.

        Source text is never modified. Formatting is applied
        only when the archive is displayed.
        """
        tag = self.lore_tag_for_line(line)

        if tag == "field":
            # Style metadata labels separately from their values.
            colon_index = line.find(":")

            if colon_index != -1:
                label = line[:colon_index + 1]
                value = line[colon_index + 1:]

                return [
                    (label, "field_label"),
                    (value, "field_value"),
                ]

        if tag == "procedure":
            # Preserve the original dash while adding indentation.
            return [(line, "procedure")]

        if tag == "conclusion":
            return [(line, "conclusion")]

        if line.lstrip().startswith('"'):
            return [(line, "quote")]

        return [(line, tag)]

    # --------------------------------------------------------
    # TYPEWRITER ANIMATION
    # --------------------------------------------------------

    def start_typewriter(self, content):
        self.stop_typewriter()

        self.is_typing = True
        self.pending_text = content
        self.pending_tags = []
        self.pending_index = 0

        # Build the display styles without changing the file.
        for line in content.splitlines(keepends=True):
            segments = self.format_lore_line(line)

            for segment_text, tag in segments:
                self.pending_tags.extend(
                    [tag] * len(segment_text)
                )

        # Defensive fallback if the content has no lines.
        if len(self.pending_tags) != len(self.pending_text):
            self.pending_tags = ["lore"] * len(
                self.pending_text
            )

        self.command_entry.configure(state="disabled")
        self.archive_status.configure(text="PLAYBACK ACTIVE")

        self.animate_character()

    def animate_character(self):
        if not self.is_typing:
            return

        end_index = min(
            self.pending_index + TYPE_BATCH_SIZE,
            len(self.pending_text),
        )

        while self.pending_index < end_index:
            tag = self.pending_tags[self.pending_index]
            run_end = self.pending_index + 1

            # Group consecutive characters with the same tag.
            while (
                run_end < end_index
                and self.pending_tags[run_end] == tag
            ):
                run_end += 1

            chunk = self.pending_text[
                self.pending_index:run_end
            ]

            self.write(chunk, tag)
            self.pending_index = run_end

        if self.pending_index < len(self.pending_text):
            self.animation_id = self.root.after(
                TYPE_DELAY,
                self.animate_character,
            )
        else:
            self.is_typing = False
            self.animation_id = None

            self.command_entry.configure(state="normal")
            self.command_entry.focus_set()

            self.archive_status.configure(
                text="ARCHIVE LOADED",
            )

            self.write(
                "\n\n[END OF ARCHIVE]\n",
                "success",
            )

    def stop_typewriter(self):
        if self.animation_id is not None:
            try:
                self.root.after_cancel(self.animation_id)
            except tk.TclError:
                pass

            self.animation_id = None

        self.is_typing = False

    # --------------------------------------------------------
    # ARCHIVE READER
    # --------------------------------------------------------

    def require_login(self):
        if self.current_user is None:
            self.write("[SECURITY] Login required. Type LOGIN first.\n", "warning")
            return False
        account = self.db.get_user(self.current_user["id"])
        if account is None or not account["active"]:
            self.current_user = None
            self.update_session_display()
            self.write("[SECURITY] This account is disabled. The session has been locked.\n", "error")
            return False
        updated_account = dict(account)
        changed = any(
            self.current_user.get(key) != updated_account[key]
            for key in ("display_name", "rank", "credit_grade", "division", "clearance", "role")
        )
        self.current_user.update(updated_account)
        if changed:
            self.update_session_display()
        return True

    def read_lore(self, identifier):
        if not self.require_login():
            return
        if not identifier:
            self.write("[WARNING] Usage: READ <document ID, title, filename, or template:number>\n", "warning")
            return
        query = identifier.strip()
        if query.lower().endswith(".txt"):
            legacy = query
        else:
            legacy = query + ".txt"
        doc = None
        if query.isdigit():
            doc = self.db.get_document(int(query))
        if doc is None and ":" in query:
            template_name, separator, number_text = query.rpartition(":")
            if separator and template_name.strip() and number_text.strip().isdigit():
                doc = self.db.get_template_document(template_name.strip(), int(number_text))
        if doc is None:
            candidates = self.db.list_documents(self.current_user, query=query)
            exact = [row for row in candidates if row["title"].casefold() == query.casefold()
                     or (row["legacy_name"] and row["legacy_name"].casefold() in (query.casefold(), legacy.casefold()))]
            if exact:
                doc = self.db.get_document(exact[0]["id"])
        if doc is None:
            self.write("[WARNING] Document not found or access denied.\n", "warning")
            return
        if not self.db.can_access_document(self.current_user, doc):
            self.write("[SECURITY] Clearance or division access denied.\n", "error")
            self.db.audit_event(None, "ACCESS_DENIED", "document", doc["id"],
                                f"user={self.current_user['username']}")
            return
        self.clear_output()
        self.archive_status.configure(text="ACCESS GRANTED")
        self.write("LSH DATA BANK\n", "system")
        self.write(f"{doc['division']} DIVISION // CLASSIFIED ARCHIVE\n\n", "info")
        self.write("=" * 58 + "\n", "metadata")
        self.write(doc["title"].upper() + "\n", "heading")
        self.write("=" * 58 + "\n\n", "metadata")
        self.write(f"DOCUMENT ID: {doc['id']}\n", "metadata")
        if doc["template_number"] is not None:
            self.write(
                f"TEMPLATE: {doc['template_name']} // DOCUMENT NUMBER: {doc['template_number']}\n",
                "metadata",
            )
        self.write(f"TYPE: {doc['doc_type']} // CLEARANCE: {doc['clearance']} ({CLEARANCES[doc['clearance']]})\n\n", "warning")
        self.start_typewriter(format_document_body(doc["body"]))

    def login(self):
        try:
            preferences = load_app_preferences()
        except ValueError as exc:
            self.write(f"[ERROR] Could not load application preferences: {exc}\n", "error")
            return
        values = themed_form(self.root, "Operator Authentication",
                             "Authenticate to access clearance-controlled archives.", [
            {"key": "username", "label": "Username *", "required": True,
             "default": preferences["saved_username"]},
            {"key": "password", "label": "Password *", "type": "password", "show_toggle": True, "required": True},
            {"key": "remember_login", "label": "Remember login",
             "help": "Stores this account password in Windows Credential Manager.",
             "type": "checkbox", "default": preferences["remember_login"]},
        ], width=500, height=430)
        if not values:
            self.write("[SYSTEM] Login cancelled.\n", "warning")
            return
        user = self.db.authenticate(values["username"], values["password"])
        if not user:
            self.write("[SECURITY] Invalid credentials or inactive account.\n", "error")
            return
        try:
            save_remembered_login(
                values["username"], values["password"], values["remember_login"]
            )
        except ValueError as exc:
            self.write(f"[ERROR] Login succeeded, but remember-login could not be saved: {exc}\n", "error")
        self._complete_login(user)
        # Restore command entry focus after login dialog closes
        self.restore_command_input()

    def preferences_command(self):
        try:
            preferences = load_app_preferences()
            values = themed_form(
                self.root,
                "Application Preferences",
                "Startup, credentials, and optional CRT display effects for this Windows account.",
                [
                    {"key": "auto_connect", "label": "Auto-connect to database at startup",
                     "type": "checkbox", "default": preferences["auto_connect"]},
                    {"key": "remember_login", "label": "Remember login",
                     "help": "Uses Windows Credential Manager for the password.",
                     "type": "checkbox", "default": preferences["remember_login"]},
                    {"key": "crt_filter", "label": "Enable tube-TV / CRT filter",
                     "help": "Applies scanlines and a full interface color theme across LSH windows. Windows only.",
                     "type": "checkbox", "default": preferences.get("crt_filter", False)},
                    {"key": "crt_palette", "label": "Phosphor color palette",
                     "help": "Changes panels, backgrounds, accents, text, scanlines, and animated phosphor shine together.",
                     "type": "choice", "options": list(CRTDisplayEffect.PALETTES),
                     "default": preferences.get("crt_palette", "Classic Green")},
                    {"key": "crt_animations", "label": "Animate VHS tracking / noise",
                     "help": "Adds occasional moving tracking tears and brief RF noise. Disable for a static CRT look.",
                     "type": "checkbox", "default": preferences.get("crt_animations", True)},
                ],
                width=620,
                height=520,
            )
            if values is None:
                return
            save_app_preferences(
                auto_connect=values["auto_connect"],
                crt_filter=values["crt_filter"],
                crt_animations=values["crt_animations"],
                crt_palette=values["crt_palette"],
            )
            if hasattr(self, "crt_effect"):
                self.crt_effect.configure(
                    enabled=values["crt_filter"],
                    animations=values["crt_animations"],
                    palette=values["crt_palette"],
                )
            if not values["remember_login"]:
                save_remembered_login(
                    preferences["saved_username"], "", False
                )
            else:
                save_app_preferences(remember_login=True)
            self.write("[SUCCESS] Application preferences saved for this Windows account.\n", "success")
        except Exception as exc:
            self.write(f"[ERROR] Could not save application preferences: {exc}\n", "error")

    def restore_command_input(self):
        """Restore command-entry focus after a modal closes on Windows."""
        try:
            if not self.root.winfo_exists():
                return
            # No modal should remain once login() returns. Release only a grab
            # owned by a child; never disturb the playback lock on the entry.
            try:
                grabbed = self.root.grab_current()
                if grabbed is not None and grabbed.winfo_toplevel() is not self.root:
                    grabbed.grab_release()
            except tk.TclError:
                pass
            if self.is_typing:
                self.command_entry.configure(state="disabled")
                return
            self.command_entry.configure(state="normal")
            self.root.deiconify()
            self.root.lift()
            self.root.update_idletasks()
            if sys.platform == "win32":
                try:
                    hwnd = int(self.root.winfo_id())
                    user32 = ctypes.windll.user32
                    user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                    user32.GetAncestor.restype = ctypes.c_void_p
                    top_hwnd = user32.GetAncestor(hwnd, 2) or hwnd
                    user32.SetForegroundWindow(top_hwnd)
                except (AttributeError, OSError, tk.TclError, ValueError):
                    pass
            self.root.focus_force()
            self.command_entry.focus_force()
        except tk.TclError:
            pass

    def _ensure_command_entry_ready(self):
        """Ensure command entry is enabled without breaking playback locking."""
        try:
            # A modal child owns the grab while it is open.  Do not let a
            # FocusIn delivered to the parent steal focus back from that form.
            grabbed = self.root.grab_current()
            if grabbed is not None and grabbed.winfo_toplevel() is not self.root:
                # Windows can restore the owner instead of its modal child.
                # Raise the grabbed dialog again rather than focusing the
                # command entry behind it.
                modal = grabbed.winfo_toplevel()
                _raise_dialog_if_alive(modal, self.root)
                try:
                    modal.focus_force()
                except tk.TclError:
                    pass
                return
            # FocusIn is also delivered when Windows restores the application
            # from Alt+Tab.  It must not turn the disabled command entry back on
            # while the typewriter callback is still consuming archive text.
            if self.is_typing:
                self.command_entry.configure(state="disabled")
                return
            self.command_entry.configure(state="normal")
            self.command_entry.focus_set()
            # Recover from an interrupted callback only when playback is marked
            # active but no animation is currently running.
            if (self.archive_status.cget("text") == "PLAYBACK ACTIVE"
                and not self.is_typing
                and hasattr(self, "pending_text") and self.pending_text):
                self.start_typewriter(self.pending_text)
        except (tk.TclError, AttributeError):
            pass

    def list_documents_command(self, argument=""):
        if not self.require_login():
            return
        argument = argument.strip().upper()
        show_all = False
        doc_type = None
        template_name = None

        # Parse arguments: can be "ALL", a document type, or empty
        if argument == "ALL":
            show_all = True
        elif argument:
            # Check if it's a valid document type
            if argument not in DOC_TYPES:
                template = self.db.get_template(argument)
                if not template:
                    self.write("[WARNING] LIST accepts a document type, ALL, or saved template name.\n", "warning")
                    return
                template_name = template["name"]
            else:
                doc_type = argument

        if show_all:
            # Show all documents in database (no access controls) - visible to all users
            rows = self.db.list_all_documents(doc_type=doc_type, template_name=template_name)
            title = "ALL DOCUMENTS (DATABASE OVERVIEW)"
        else:
            # Show only documents accessible to current user
            rows = self.db.list_documents(self.current_user, doc_type=doc_type,
                                          template_name=template_name)
            title = f"ACCESSIBLE DOCUMENTS // TEMPLATE: {template_name}" if template_name else "ACCESSIBLE DOCUMENTS"

        if not rows:
            self.write(f"[INFO] No documents found.\n", "info")
            return
        self.write(f"\n{title}\n", "heading")
        for row in rows:
            self.write(self._document_listing_line(row), "lore")
        self.write(f"\n{len(rows)} document(s).\n", "info")

    @staticmethod
    def _document_listing_line(row):
        category = row["template_name"] or row["doc_type"]
        line = f"  #{row['id']:04d}  [{category}]"
        if row["template_number"] is not None:
            line += f" #{row['template_number']}"
        return f"{line} {row['title']} // {row['division']} // L{row['clearance']}\n"

    def search_documents_command(self, query):
        if not self.require_login():
            return
        if not query:
            self.write("[WARNING] Usage: SEARCH <text>\n", "warning")
            return

        query_upper = query.strip().upper()
        show_all = False
        search_query = None

        if query_upper == "ALL":
            show_all = True
        else:
            show_all = False
            search_query = query.strip()

        if show_all:
            # Search all documents in database (no access controls) - visible to all users
            rows = self.db.list_all_documents(query=search_query)
            title = "SEARCH RESULTS (ALL DOCUMENTS)"
        else:
            # Search only documents accessible to current user
            rows = self.db.list_documents(self.current_user, query=search_query)
            title = "SEARCH RESULTS (ACCESSIBLE DOCUMENTS)"

        if not rows:
            self.write("[INFO] No matches found.\n", "info")
            return
        self.write(f"\n{title}\n", "heading")
        for row in rows:
            self.write(self._document_listing_line(row), "lore")

    def ask_multiline(self, title, prompt, initialvalue=""):
        """A small multiline editor for long lore bodies."""
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        apply_window_icon(dialog)
        dialog.configure(bg=PANEL)
        apply_custom_chrome(dialog, title, resizable=True)
        dialog.transient(self.root)
        dialog.geometry("640x430")
        dialog.minsize(480, 300)
        tk.Label(dialog, text=prompt, bg=PANEL, fg=CYAN,
                 font=("Consolas", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(12, 6))
        editor = ScrolledText(dialog, bg=BG, fg=WHITE, insertbackground=GREEN,
                              font=("Consolas", 10), wrap="word", undo=True)
        style_scrollbar(editor)
        editor.pack(fill="both", expand=True, padx=12, pady=6)
        if initialvalue:
            editor.insert("1.0", initialvalue)
        result = {"value": None}
        buttons = tk.Frame(dialog, bg=PANEL)
        buttons.pack(fill="x", padx=12, pady=(6, 12))
        def accept():
            result["value"] = editor.get("1.0", "end-1c")
            close_modal_dialog(dialog, self.root)
        def cancel():
            close_modal_dialog(dialog, self.root)
        tk.Button(buttons, text="CANCEL", command=cancel, bg=PANEL_LIGHT, fg=WHITE,
                  activebackground=GREEN_DIM, relief="flat", padx=12).pack(side="right", padx=(6, 0))
        tk.Button(buttons, text="SAVE", command=accept, bg=GREEN_DIM, fg=WHITE,
                  activebackground=GREEN, relief="flat", padx=12).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        activate_modal_dialog(dialog, self.root)
        self.root.wait_window(dialog)
        return result["value"]

    def template_command(self, argument=""):
        """Create reusable, user-defined document patterns independently of built-in types.

        Commands: TEMPLATE LIST | TEMPLATE CREATE/ADD | TEMPLATE EDIT <name> |
        TEMPLATE DELETE <name>. A template being created is not considered a
        duplicate; only an existing name is excluded from duplicate validation
        while editing that same template.
        """
        if not self.require_login():
            return
        parts = argument.strip().split(maxsplit=1)
        action = parts[0].upper() if parts else "LIST"
        name_arg = parts[1].strip() if len(parts) > 1 else ""
        if action == "ALLFIELDSTEST":
            sample = all_fields_test_template()
            try:
                self.db.save_template(
                    sample["name"], "CUSTOM", sample["fields"],
                    sample["body_pattern"], self.current_user["id"],
                )
                self.write(
                    "[SUCCESS] ALLFIELDSTEST template created or refreshed. "
                    "Run ADD TEMPLATE ALLFIELDSTEST to exercise each field type.\n",
                    "success",
                )
            except Exception as exc:
                self.write(f"[ERROR] Could not prepare all-fields test: {exc}\n", "error")
            return
        if action == "LIST":
            items = self.db.list_templates()
            if not items:
                self.write("[INFO] No custom templates yet. Run TEMPLATE CREATE.\n", "info")
            else:
                self.write("SAVED DOCUMENT TEMPLATES\n" + "\n".join(f"  {i['name']}" for i in items) + "\n", "info")
            return
        if action == "DELETE":
            if not name_arg:
                self.write("[WARNING] Usage: TEMPLATE DELETE <name>\n", "warning")
                return
            if self.db.delete_template(name_arg, self.current_user["id"]):
                self.write(f"[SUCCESS] Template '{name_arg}' deleted.\n", "success")
            else:
                self.write("[WARNING] Template not found.\n", "warning")
            return
        if action == "ADD":
            action = "CREATE"
        if action not in ("CREATE", "EDIT"):
            self.write("[INFO] TEMPLATE LIST | TEMPLATE CREATE/ADD | TEMPLATE EDIT <name> | TEMPLATE DELETE <name> | TEMPLATE ALLFIELDSTEST\n", "info")
            return
        existing = self.db.get_template(name_arg) if action == "EDIT" and name_arg else None
        if action == "EDIT" and not existing:
            self.write("[WARNING] Template not found. Use TEMPLATE LIST.\n", "warning")
            return

        # Use the graphical template builder for CREATE and EDIT
        template_form = TemplateBuilderForm(self.root,
                                          "Edit Template" if action == "EDIT" else "Create Template",
                                          existing_template=existing)
        values = template_form.show()

        if not values:
            self.write("[SYSTEM] Template editing cancelled.\n", "warning")
            return

        new_name = values["name"].strip()
        # Creating ignores any similarly named built-in document type. When
        # editing, the existing template itself is excluded from duplicate checks.
        duplicate = self.db.get_template(new_name)
        if duplicate and (not existing or duplicate["name"].casefold() != existing["name"].casefold()):
            self.write("[WARNING] A template with that name already exists. Choose another name.\n", "warning")
            return
        try:
            self.db.save_template(new_name, "CUSTOM", values["fields"], values["body_pattern"], self.current_user["id"])
            if existing and new_name.casefold() != existing["name"].casefold():
                self.db.delete_template(existing["name"], self.current_user["id"])
            self.write(f"[SUCCESS] Template '{new_name}' saved. Use ADD to create a document from it.\n", "success")
        except Exception as exc:
            self.write(f"[ERROR] Could not save template: {exc}\n", "error")

    @staticmethod
    def _parse_template_fields(spec):
        parsed = []
        for line_no, line in enumerate(spec.splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = [part.strip() for part in line.split("|", 3)]
            if len(parts) < 3:
                raise ValueError(f"Line {line_no}: use key | label | type | required/default")
            key, label, type_spec = parts[:3]
            rule = parts[3].strip() if len(parts) > 3 else ""
            default = ""
            required = "required" in rule.lower()
            if type_spec.lower().startswith("choice:"):
                kind = "choice"
                options = [v.strip() for v in type_spec.split(":", 1)[1].split(",") if v.strip()]
                if not options:
                    raise ValueError(f"Line {line_no}: choice needs comma-separated options.")
                default = rule.split("default=", 1)[1].strip() if "default=" in rule else options[0]
                field = {"key": key, "label": label, "type": kind, "options": options, "default": default, "required": required}
            else:
                kind = type_spec.lower()
                if kind not in ("text", "multiline", "number", "document_number"):
                    raise ValueError(f"Line {line_no}: type must be text, multiline, number, document_number, or choice:Option1,Option2.")
                if "default=" in rule:
                    default = rule.split("default=", 1)[1].strip()
                field = {"key": key, "label": label, "type": kind, "default": default, "required": required}
                if kind == "multiline":
                    field["height"] = 5
                    field["span"] = 2
            parsed.append(field)
        if not parsed:
            raise ValueError("Add at least one field to the template.")
        return parsed

    @staticmethod
    def _template_fields_to_spec(fields):
        lines = []
        for field in fields:
            kind = field.get("type", "text")
            if kind == "choice":
                kind = "choice:" + ",".join(field.get("options", []))
            rule = "required" if field.get("required") else ""
            if field.get("default") not in (None, ""):
                rule = (rule + " " if rule else "") + "default=" + str(field["default"])
            lines.append(f"{field['key']} | {field.get('label', field['key'])} | {kind} | {rule}")
        return "\n".join(lines)

    def _create_from_template(self, template):
        user = self.current_user
        dtype = template["doc_type"] if template["doc_type"] in DOC_TYPES else "GENERAL"
        division = user.get("division") if user.get("division") in DIVISIONS else "GENERAL"
        division_options = ([division] if dtype == "PERSONNEL" and division in DIVISIONS else
                            ([*DIVISIONS, "GENERAL"] if is_admin_role(user.get("role")) else [division, "GENERAL"]))
        if dtype == "PERSONNEL" and division not in DIVISIONS:
            self.write("[SECURITY] Assign this account to a division before creating personnel records.\n", "error")
            return
        clearance_options = [f"{level} - {CLEARANCES[level]}" for level in range(1, int(user["clearance"]) + 1)]
        fields = [
            {"key": "title", "label": "Document title *", "required": True, "span": 2},
            {"key": "division", "label": "Division *", "type": "choice", "options": division_options, "default": division, "required": True},
            {"key": "clearance", "label": "Document clearance *", "type": "choice", "options": clearance_options, "default": clearance_options[-1], "required": True},
            {"key": "timestamp", "label": "Timestamp *",
             "default": datetime.now().strftime("%d/%m/%Y %I:%M %p"), "required": True},
        ]
        for item in template["fields"]:
            # Reserve metadata names so a template cannot override access controls.
            if item["key"] in {"title", "division", "clearance", "body", "created_by", "timestamp", "clearance_name", "database_path"}:
                continue
            field = dict(item)
            if field.get("key") == "operator" and not field.get("default"):
                field["default"] = user["display_name"]
            fields.append(field)
        fields.append({"key": "body", "label": "Document body *", "type": "multiline",
                       "height": 12, "span": 2, "required": True})
        number_field = next(
            (field for field in template["fields"] if field.get("type") == "document_number"),
            None,
        )
        number_key = number_field["key"] if number_field else None
        values = themed_form(self.root, f"Add // {template['name']}",
                             f"Template: {template['name']} // Type: {dtype} // Clearance is limited to your own authorization.",
                             fields, width=900, height=820,
                             body_pattern=template["body_pattern"],
                             body_context={
                                 "created_by": user["display_name"],
                                 "template_name": template["name"],
                             })
        if not values:
            self.write("[SYSTEM] Document creation cancelled.\n", "warning")
            return
        level = int(values["clearance"].split(" - ", 1)[0])
        if level > int(user["clearance"]):
            self.write("[SECURITY] Document clearance exceeds your authorization.\n", "error")
            return
        try:
            template_number = values.get(number_key) if number_key else None
            if template_number == "":
                template_number = None
            did = self.db.create_document(values["title"], dtype, values["division"], level,
                                          values["body"], user["id"],
                                          template_name=template["name"],
                                          template_number=template_number,
                                          created_at=values["timestamp"])
            # Populate structured tables where the template supplies compatible fields.
            v = values
            if dtype == "EXPERIMENT":
                self.db.add_experiment(did, v.get("project", v.get("experiment", template["name"])), v.get("report_no", ""),
                                       v.get("subject", ""), v.get("ability_classification", v.get("ability", "")),
                                       v.get("status", "PLANNED").upper(), user["id"])
            elif dtype == "REPORT":
                self.db.add_report(did, v.get("report_no", ""), v.get("operator", user["display_name"]),
                                   v.get("subject", ""), v.get("status", "DRAFT").upper(), user["id"])
            elif dtype == "MISSION":
                self.db.add_mission(did, v.get("mission_code", template["name"]), v.get("status", "PLANNED").upper(),
                                    int(v.get("allocation", 0) or 0), user["id"])
            self.write(f"[SUCCESS] Document #{did} created from template '{template['name']}'.\n", "success")
        except Exception as exc:
            self.write(f"[ERROR] Could not create document from template: {exc}\n", "error")

    def add_document_command(self, argument):
        if not self.require_login():
            return
        raw_argument = argument.strip()
        # Templates are opt-in. Plain ADD always opens the traditional document
        # type selector and then the normal metadata/body form.
        if not raw_argument:
            templates = self.db.list_templates()
            choices = ["Built-in: GENERAL", "Built-in: PERSONNEL", "Built-in: EXPERIMENT", "Built-in: MISSION", "Built-in: REPORT"]
            choices += ["Template: " + item["name"] for item in templates]
            selected = themed_form(self.root, "Add Document", "Choose a built-in form or one of your reusable templates.", [
                {"key": "document_pattern", "label": "Document pattern *", "type": "choice", "options": choices, "default": choices[0], "required": True}
            ], width=600, height=340)
            if selected:
                choice = selected["document_pattern"]
                if choice.startswith("Template: "):
                    self._create_from_template(self.db.get_template(choice[len("Template: "):]))
                else:
                    self.add_document_command(choice.split(": ", 1)[1])
            return
        if raw_argument.upper().startswith("TEMPLATE "):
            template = self.db.get_template(raw_argument[9:].strip())
            if not template:
                self.write("[WARNING] Template not found. Use TEMPLATE LIST to see saved templates.\n", "warning")
                return
            self._create_from_template(template)
            return
        dtype = raw_argument.upper()
        if dtype not in DOC_TYPES:
            self.write("[WARNING] Usage: ADD <GENERAL|PERSONNEL|EXPERIMENT|MISSION|REPORT>\n", "warning")
            return

        user_is_admin = is_admin_role(self.current_user["role"])
        user_division = self.current_user.get("division")
        if user_is_admin:
            division_options = list(DIVISIONS) if dtype == "PERSONNEL" else [*DIVISIONS, "GENERAL"]
        elif dtype == "PERSONNEL":
            division_options = [user_division] if user_division in DIVISIONS else []
        elif user_division in DIVISIONS:
            division_options = [user_division, "GENERAL"]
        else:
            division_options = ["GENERAL"]
        if not division_options:
            self.write("[SECURITY] Assign this account to a division before creating personnel records.\n", "error")
            return
        if user_division in division_options:
            default_division = user_division
        elif dtype != "PERSONNEL" and "GENERAL" in division_options:
            default_division = "GENERAL"
        else:
            default_division = division_options[0]
        own_clearance = int(self.current_user["clearance"])
        allowed_clearances = [f"{level} - {CLEARANCES[level]}" for level in range(1, own_clearance + 1)]
        fields = [
            {"key": "title", "label": "Document title *", "required": True, "span": 2},
            {"key": "division", "label": "Division *", "type": "choice",
             "options": division_options, "default": default_division, "required": True},
            {"key": "clearance", "label": "Document clearance (up to your authorization) *", "type": "choice",
             "options": allowed_clearances, "default": allowed_clearances[-1], "required": True},
        ]
        if dtype == "PERSONNEL":
            fields += [
                {"key": "code", "label": "Personnel code *", "required": True},
                {"key": "name", "label": "Full name *", "default": "", "required": True},
                {"key": "rank", "label": "Rank *", "type": "choice", "options": list(RANKS), "default": "RECRUTA", "required": True},
                {"key": "ability", "label": "Ability", "default": ""},
            ]
        elif dtype == "EXPERIMENT":
            fields += [
                {"key": "project", "label": "Project / experiment name *", "required": True},
                {"key": "report_no", "label": "Report number"},
                {"key": "subject", "label": "Subject"},
                {"key": "ability", "label": "Ability classification"},
                {"key": "status", "label": "Status *", "default": "PLANNED", "required": True},
            ]
        elif dtype == "MISSION":
            fields += [
                {"key": "mission_code", "label": "Mission code *", "required": True},
                {"key": "status", "label": "Status *", "default": "PLANNED", "required": True},
                {"key": "allocation", "label": "Requisition-credit allocation", "type": "number", "default": "0", "min": 0},
            ]
        elif dtype == "REPORT":
            fields += [
                {"key": "report_no", "label": "Report number *", "required": True},
                {"key": "operator", "label": "Operator *", "default": self.current_user["display_name"], "required": True},
                {"key": "subject", "label": "Subject"},
                {"key": "status", "label": "Status *", "default": "DRAFT", "required": True},
            ]
        fields.append({
            "key": "timestamp",
            "label": "Timestamp *",
            "default": datetime.now().strftime("%d/%m/%Y %I:%M %p"),
            "required": True,
        })
        body_patterns = {
            "GENERAL": "GENERAL RECORD\nTitle: {title}\nTimestamp: {timestamp}\nDivision: {division}\nClearance: {clearance} - {clearance_name}\n\n",
            "PERSONNEL": "PERSONNEL RECORD\nTitle: {title}\nTimestamp: {timestamp}\nCode: {code}\nName: {name}\nDivision: {division}\nRank: {rank}\nAbility: {ability}\nClearance: {clearance} - {clearance_name}\n\n",
            "EXPERIMENT": "EXPERIMENT RECORD\nTitle: {title}\nTimestamp: {timestamp}\nProject: {project}\nReport: {report_no}\nSubject: {subject}\nAbility classification: {ability}\nStatus: {status}\nDivision: {division}\nClearance: {clearance} - {clearance_name}\n\n",
            "MISSION": "MISSION RECORD\nTitle: {title}\nTimestamp: {timestamp}\nMission code: {mission_code}\nStatus: {status}\nAllocation: {allocation}\nDivision: {division}\nClearance: {clearance} - {clearance_name}\n\n",
            "REPORT": "REPORT RECORD\nTitle: {title}\nTimestamp: {timestamp}\nReport number: {report_no}\nOperator: {operator}\nSubject: {subject}\nStatus: {status}\nDivision: {division}\nClearance: {clearance} - {clearance_name}\n\n",
        }
        fields.append({"key": "body", "label": "Document body *", "type": "multiline",
                       "height": 9, "span": 2, "required": True})
        values = themed_form(self.root, f"Create {dtype.title()} Record",
                             f"New archive entry // TYPE: {dtype} // Complete the metadata and document body below.",
                             fields, width=790, height=760,
                             body_pattern=body_patterns[dtype])
        if not values:
            self.write("[SYSTEM] Document creation cancelled.\n", "warning")
            return
        division = values["division"].strip().upper()
        if dtype == "PERSONNEL" and division not in DIVISIONS:
            self.write("[WARNING] New personnel must be assigned to CONQUISTA, PESQUISA, or RECONHECIMENTO. GENERAL is only for legacy imports.\n", "warning")
            return
        try:
            clearance = int(values["clearance"].split(" - ", 1)[0])
            did = self.db.create_document(values["title"].strip(), dtype, division, clearance,
                                          values["body"], self.current_user["id"],
                                          created_at=values["timestamp"])
            if dtype == "PERSONNEL":
                self.db.add_personnel(did, values["code"], values["name"], division,
                                      values["rank"], values.get("ability", ""), self.current_user["id"])
            elif dtype == "EXPERIMENT":
                self.db.add_experiment(did, values["project"], values.get("report_no", ""),
                                       values.get("subject", ""), values.get("ability", ""),
                                       values["status"].strip().upper(), self.current_user["id"])
            elif dtype == "MISSION":
                self.db.add_mission(did, values["mission_code"], values["status"].strip().upper(),
                                    values.get("allocation", 0), self.current_user["id"])
            elif dtype == "REPORT":
                self.db.add_report(did, values["report_no"], values["operator"],
                                   values.get("subject", ""), values["status"].strip().upper(),
                                   self.current_user["id"])
        except Exception as exc:
            self.write(f"[ERROR] Could not create {dtype.lower()} document: {exc}\n", "error")
            return
        self.write(f"[SUCCESS] Document #{did} created.\n", "success")

    def edit_document_command(self, argument):
        if not self.require_login():
            return
        if not is_admin_role(self.current_user["role"]):
            self.write("[SECURITY] Administrator privileges required to edit documents.\n", "error")
            return
        if not argument.isdigit():
            self.write("[WARNING] Usage: EDIT <document ID>\n", "warning")
            return
        doc = self.db.get_document(int(argument))
        if not doc:
            self.write("[WARNING] Document not found.\n", "warning")
            return
        
        clearance_options = [f"{level} - {CLEARANCES[level]}" for level in range(1, 6)]
        try:
            initial_timestamp = datetime.fromisoformat(doc["created_at"]).astimezone().strftime(
                "%d/%m/%Y %I:%M %p"
            )
        except (TypeError, ValueError):
            initial_timestamp = datetime.now().strftime("%d/%m/%Y %I:%M %p")
        
        values = themed_form(self.root, "Edit Archive Record",
                             f"Document #{doc['id']:04d} // Update metadata and content.", [
            {"key": "title", "label": "Document title *", "default": doc["title"], "required": True, "span": 2},
            {"key": "clearance", "label": "Document Clearance *", "type": "choice", 
             "options": clearance_options, "default": f"{doc['clearance']} - {CLEARANCES[doc['clearance']]}", "required": True},
            {"key": "timestamp", "label": "Timestamp *", "default": initial_timestamp, "required": True},
            {"key": "body", "label": "Document body *", "type": "multiline", "default": doc["body"], "height": 15, "span": 2, "required": True},
        ], width=790, height=750)
        
        if not values:
            return
        
        try:
            # Parse clearance back to integer
            clearance_val = int(values["clearance"].split(" - ", 1)[0])
            self.db.edit_document(
                doc["id"], values["title"].strip(), values["body"], clearance_val,
                self.current_user["id"], created_at=values["timestamp"],
            )
            self.write(f"[SUCCESS] Document #{doc['id']} updated.\n", "success")
        except Exception as exc:
            self.write(f"[ERROR] Edit failed: {exc}\n", "error")

    def delete_document_command(self, argument):
        if not self.require_login():
            return
        if not is_admin_role(self.current_user["role"]):
            self.write("[SECURITY] Administrator privileges required to delete documents.\n", "error")
            return
        if not argument.isdigit():
            self.write("[WARNING] Usage: DELETE <document ID>\n", "warning")
            return
        doc_id = int(argument)
        if not self.db.get_document(doc_id):
            self.write("[WARNING] Document not found.\n", "warning")
            return
        try:
            self.db.delete_document(doc_id, self.current_user["id"])
            self.write(f"[SUCCESS] Document #{doc_id} moved to trash. It will be permanently deleted after 15 days.\n",
                       "success")
        except Exception as exc:
            self.write(f"[ERROR] Delete failed: {exc}\n", "error")

    def create_user_command(self):
        if not self.require_login():
            return
        is_admin = is_admin_role(self.current_user["role"])
        actor_clearance = int(self.current_user["clearance"])
        if not is_admin and actor_clearance < 4:
            self.write("[SECURITY] Account creation requires administrator privileges or clearance level 4 or higher.\n", "error")
            return
        clearance_max = 5 if is_admin else actor_clearance
        role_options = ["AGENT", *ADMIN_ROLES] if is_admin else ["AGENT"]
        values = themed_form(self.root, "Create Operator Account",
                             "Set the operator's command position, credit grade, and information clearance independently.", [
            {"key": "username", "label": "Username *", "required": True},
            {"key": "display", "label": "Display name *", "required": True},
            {"key": "password", "label": "Initial password (10+ characters) *", "type": "password", "required": True},
            {"key": "division", "label": "Division", "type": "choice", "options": ["UNASSIGNED", *DIVISIONS], "default": "UNASSIGNED"},
            {"key": "rank", "label": "Rank *", "type": "choice", "options": list(USER_RANKS), "default": "AGENTE", "required": True},
            {"key": "credit_grade", "label": "Credit score / grade *", "type": "choice", "options": list(CREDIT_GRADES), "default": "RECRUTA", "required": True},
            {"key": "clearance", "label": "Access level *", "type": "choice", "options": [f"{level} - {CLEARANCES[level]}" for level in range(1, clearance_max + 1)], "default": "1 - STANDARD", "required": True},
            {"key": "role", "label": "Role *", "type": "choice", "options": role_options, "default": "AGENT", "required": True},
        ], width=650, height=680)
        if not values:
            return
        if len(values["password"]) < 10:
            self.write("[ERROR] Password must contain at least 10 characters. Account not created.\n", "error")
            return
        division = values["division"] if values["division"] != "UNASSIGNED" else None
        try:
            uid = self.db.create_user(values["username"], values["display"], values["password"],
                                      values["rank"], division,
                                      int(values["clearance"].split(" - ", 1)[0]), values["role"],
                                      self.current_user["id"], values["credit_grade"])
            self.write(f"[SUCCESS] User created with internal ID {uid}.\n", "success")
        except Exception as exc:
            self.write(f"[ERROR] Could not create user: {exc}\n", "error")

    def users_command(self, argument=""):
        if not self.require_login():
            return
        parts = argument.strip().split(maxsplit=1)
        action = parts[0].upper() if parts else "LIST"
        target = parts[1].strip() if len(parts) > 1 else ""
        if action in ("LIST", ""):
            if not is_admin_role(self.current_user["role"]) and int(self.current_user["clearance"]) < 4:
                self.write("[SECURITY] User listing requires administrator privileges or clearance level 4 or higher.\n", "error")
                return
            self.write("\nREGISTERED USERS\n", "heading")
            for user in self.db.list_users():
                self.write(
                    f"  #{user['id']:04d} {user['username']} // {user['rank']} // "
                    f"GRADE:{user['credit_grade']} // {user['division'] or 'UNASSIGNED'} // "
                    f"L{user['clearance']} // {user['role']} // "
                    f"{'ACTIVE' if user['active'] else 'DISABLED'}\n",
                    "lore",
                )
        elif action == "ADD":
            self.create_user_command()
        elif action == "EDIT":
            self.edit_user_command(target)
        elif action in ("DELETE", "DISABLE"):
            self.deactivate_user_command(target)
        else:
            self.write(
                "[INFO] USERS [LIST|ADD|EDIT <id>|DELETE <id>] "
                "(USER is an alias).\n",
                "info",
            )

    def edit_user_command(self, argument):
        if not self.require_login():
            return
        if not argument.isdigit():
            self.write("[WARNING] Usage: USERS EDIT <user ID>\n", "warning")
            return
        user = self.db.get_user(int(argument))
        if not user:
            self.write("[WARNING] User not found.\n", "warning")
            return
        is_admin = is_admin_role(self.current_user["role"])
        actor_clearance = int(self.current_user["clearance"])
        if not is_admin and actor_clearance < 4:
            self.write("[SECURITY] User editing requires administrator privileges or clearance level 4 or higher.\n", "error")
            return
        if not is_admin and (
            is_admin_role(user["role"]) or int(user["clearance"]) > actor_clearance
        ):
            self.write("[SECURITY] You may only edit non-administrator users up to your own clearance.\n", "error")
            return

        clearance_max = 5 if is_admin else actor_clearance
        fields = [
            {"key": "display", "label": "Display name *", "default": user["display_name"], "required": True},
            {"key": "password", "label": "New password (leave blank to keep current)", "type": "password"},
            {"key": "division", "label": "Division", "type": "choice",
             "options": ["UNASSIGNED", *DIVISIONS], "default": user["division"] or "UNASSIGNED"},
            {"key": "rank", "label": "Rank *", "type": "choice",
             "options": list(USER_RANKS), "default": user["rank"], "required": True},
            {"key": "credit_grade", "label": "Credit score / grade *", "type": "choice",
             "options": list(CREDIT_GRADES), "default": user["credit_grade"], "required": True},
            {"key": "clearance", "label": "Access level *", "type": "choice",
             "options": [f"{level} - {CLEARANCES[level]}" for level in range(1, clearance_max + 1)],
             "default": f"{user['clearance']} - {CLEARANCES[user['clearance']]}", "required": True},
        ]
        if is_admin:
            fields.append({
                "key": "role", "label": "Role *", "type": "choice",
                "options": ["AGENT", *ADMIN_ROLES], "default": user["role"], "required": True,
            })
        values = themed_form(
            self.root, f"Edit User // {user['username']}",
            f"Account #{user['id']:04d} // Clearance changes cannot exceed your authority.",
            fields, width=640, height=700,
        )
        if not values:
            return
        password = values["password"]
        if password and len(password) < 10:
            self.write("[ERROR] Password must contain at least 10 characters. User was not updated.\n", "error")
            return
        try:
            self.db.update_user(
                user["id"], values["display"], values["rank"], values["credit_grade"],
                None if values["division"] == "UNASSIGNED" else values["division"],
                int(values["clearance"].split(" - ", 1)[0]), self.current_user["id"],
                password=password or None, role=values.get("role"),
            )
            self.write(f"[SUCCESS] User #{user['id']} updated.\n", "success")
        except Exception as exc:
            self.write(f"[ERROR] Could not update user: {exc}\n", "error")

    def deactivate_user_command(self, argument):
        if not self.require_login():
            return
        if not argument.isdigit():
            self.write("[WARNING] Usage: USERS DELETE <user ID>\n", "warning")
            return
        user = self.db.get_user(int(argument))
        if not user:
            self.write("[WARNING] User not found.\n", "warning")
            return
        is_admin = is_admin_role(self.current_user["role"])
        actor_clearance = int(self.current_user["clearance"])
        if not is_admin and actor_clearance < 4:
            self.write("[SECURITY] User deletion requires administrator privileges or clearance level 4 or higher.\n", "error")
            return
        if not is_admin and (
            is_admin_role(user["role"]) or int(user["clearance"]) > actor_clearance
        ):
            self.write("[SECURITY] You may only disable non-administrator users up to your own clearance.\n", "error")
            return
        if user["id"] == self.current_user["id"]:
            self.write("[SECURITY] You cannot disable your own account.\n", "error")
            return
        if not themed_confirm(
            self.root, "Disable User",
            f"Disable login for '{user['username']}'? Documents and audit history will be retained.",
        ):
            return
        try:
            self.db.deactivate_user(user["id"], self.current_user["id"])
            self.write(
                f"[SUCCESS] User '{user['username']}' disabled. Documents and audit history were retained.\n",
                "success",
            )
        except Exception as exc:
            self.write(f"[ERROR] Could not disable user: {exc}\n", "error")

    def map_command(self):
        if not self.require_login():
            return
        if not is_admin_role(self.current_user["role"]):
            self.write("[SECURITY] MAP is available to administrators only. Use OPERATION for the player map.\n", "error")
            return
        try:
            MapWindow(
                self.root, self.db, self.current_user, admin_map=True,
                chrome=apply_custom_chrome,
            )
        except Exception as exc:
            self.write(f"[ERROR] Could not open administrator map: {exc}\n", "error")

    def admin_tools_command(self, tool):
        if not self.require_login():
            return
        is_admin = is_admin_role(self.current_user["role"])
        if tool == "missions" and not is_admin:
            self.write("[SECURITY] Administrator privileges are required.\n", "error")
            return
        try:
            tools_window = StandaloneAdminTools(
                self.root, self.db, self.current_user, chrome=apply_custom_chrome
            )
            if tool == "missions":
                tools_window.open_missions()
            else:
                tools_window.open_arsenal()
            self.write(f"[SUCCESS] Opened standalone {tool} tools.\n", "success")
        except Exception as exc:
            self.write(f"[ERROR] Could not open {tool} tools: {exc}\n", "error")

    def discord_webhook_command(self):
        if not self.require_login():
            return
        if not is_admin_role(self.current_user["role"]):
            self.write("[SECURITY] Administrator privileges are required.\n", "error")
            return
        try:
            from discord_webhooks import get_webhook_url, save_webhook_url, test_webhook
            values = themed_form(
                self.root, "Discord Webhook Configuration",
                "Separate endpoints: mission notifications for players, and development/update notifications. Leave a field blank to disable that channel.",
                [
                    {"key": "missions_url", "label": "Mission / player webhook URL", "default": get_webhook_url("missions")},
                    {"key": "developer_url", "label": "Developer updates webhook URL", "default": get_webhook_url("developer")},
                ], width=760, height=500,
            )
            if values is None:
                return
            save_webhook_url(values["missions_url"], "missions")
            save_webhook_url(values["developer_url"], "developer")
            if values["missions_url"].strip():
                test_webhook(values["missions_url"].strip())
            if values["developer_url"].strip():
                test_webhook(values["developer_url"].strip(), channel="developer")
            self.write("[SUCCESS] Mission/player and developer webhook endpoints saved separately.\n", "success")
        except Exception as exc:
            self.write(f"[ERROR] Discord webhook configuration failed: {exc}\n", "error")

    def operation_command(self):
        if not self.require_login():
            return
        try:
            MapWindow(
                self.root, self.db, self.current_user, chrome=apply_custom_chrome
            )
        except Exception as exc:
            self.write(f"[ERROR] Could not open operations: {exc}\n", "error")

    def messages_command(self):
        if not self.require_login():
            return
        try:
            MapWindow.open_messages(
                self.root, self.db, self.current_user, chrome=apply_custom_chrome
            )
        except Exception as exc:
            self.write(f"[ERROR] Could not open messages: {exc}\n", "error")

    # COMMAND PROCESSING
    # --------------------------------------------------------

    def handle_command(self, event=None):
        if self.is_typing:
            return "break"
        command = self.command_entry.get().strip()
        self.command_entry.delete(0, "end")
        if not command:
            return "break"
        # LOGIN commands may contain credentials in older invocation formats.
        if command.split(maxsplit=1)[0].upper() != "LOGIN":
            self.command_history.append(command)
            if len(self.command_history) > 500:
                del self.command_history[:-500]
        self.command_history_index = None
        self.command_history_draft = ""
        self.write(f"\nLSH > {command}\n", "system")
        parts = command.split(maxsplit=1)
        action = parts[0].upper()
        argument = parts[1].strip() if len(parts) > 1 else ""

        if not self.database_connected and not is_allowed_without_database(command):
            self.write(
                "[NO CONTACT] Shared PostgreSQL is unavailable. Only DATABASE STATUS, "
                "DATABASE CONNECT, or EXIT can be used.\n",
                "error",
            )
            return "break"

        if action in ("BADAPPLE", "BAD-APPLE", "RICKROLL", "RICK-ROLL"):
            self._play_console_easter_egg("BADAPPLE" if action in ("BADAPPLE", "BAD-APPLE") else "RICKROLL")
        elif action == "HELP":
            map_help = (
                "  MAP                          Open administrator map (work in progress)\n"
                if self.current_user and is_admin_role(self.current_user["role"]) else ""
            )
            self.write(
                "\nAVAILABLE COMMANDS\n"
                "  HELP                         Show commands\n"
                "  STATUS                       Display system status\n"
                "  DATABASE [STATUS|CONNECT]    Check or retry shared PostgreSQL\n"
                "  LOGIN / LOGOUT               Authenticate / end session\n"
                "  WHOAMI                       Show current account\n"
                "  OPERATION                    Open operations map (work in progress)\n"
                "  MISSION / MISSIONS           Open global mission authoring tools (admin)\n"
                "  ARSENAL                      Open operator loadout; admins manage the catalogue\n"
                "  DISCORD WEBHOOK              Configure separate mission + developer webhooks (admin)\n"
                + map_help +
                "  MESSAGES                     Open direct, group, and squad messages\n"
                "  PREFERENCES                  Configure startup and remembered login\n"
                "  LIST [TYPE|TEMPLATE|ALL]     List documents, optionally by template\n"
                "  SEARCH <text|ALL>            Search documents\n"
                "  READ <ID|title|filename|template:number> Open an archive\n"
                "  ADD [TYPE]                   Create a document\n"
                "  TEMPLATE [LIST|CREATE|EDIT|DELETE] Manage templates\n"
                "  EDIT <ID>                    Edit a document (admin)\n"
                "  DELETE <ID>                  Move a document to 15-day trash (admin)\n"
                "  TRASH                        List recoverable deleted documents (admin)\n"
                "  RESTORE <ID>                 Restore a document from trash (admin)\n"
                "  HISTORY <ID>                 Show edit history\n"
                "  USERS [LIST|ADD|EDIT <id>|DELETE <id>] Manage accounts\n"
                "  USER  [LIST|ADD|EDIT <id>|DELETE <id>] Alias for USERS\n"
                "  User management requires admin or clearance level 4+\n"
                "  AUDIT_LOG                    View system logs (admin or clearance 3+)\n"
                "  CLEAR                        Clear the display\n"
                "  EXIT                         Close the application\n\n",
                "info",
            )
        elif action == "STATUS":
            self.update_storage_status()
            if self.database_connected and self.db:
                db_size = self.db.storage_size()
                storage_percentage = db_size / (1024 ** 3) * 100
                size_display = f"{db_size / 1024:.1f} KB" if db_size < 1024 ** 2 else f"{db_size / 1024 ** 2:.1f} MB"
                bar_length = 20
                filled_length = min(bar_length, int(bar_length * storage_percentage / 100))
                bar = "█" * filled_length + "░" * (bar_length - filled_length)
                storage_text = f"SHARED POSTGRESQL ({size_display} / ~1.0 GB)"
                usage_text = f"{storage_percentage:.1f}% [{bar}]"
            else:
                storage_text = "NO CONTACT"
                usage_text = "Unavailable"
            self.write(
                f"\nDATABANK STATUS\n  Divisions:        {len(DIVISIONS)}\n"
                f"  Storage:          {storage_text}\n"
                f"  Usage:            {usage_text}\n  Navigation:       ONLINE\n"
                f"  Session:          {self.current_user['username'] if self.current_user else 'LOCKED'}\n"
                f"  External signal:  {'ONLINE' if self.database_connected else 'NO CONTACT'}\n\n",
                "success" if self.database_connected else "warning",
            )
        elif action == "DATABASE":
            self.database_command(argument)
        elif action == "LOGIN":
            self.login()
        elif action == "LOGOUT":
            if self.current_user:
                self.db.audit_event(self.current_user["id"], "LOGOUT", "user", self.current_user["id"], "session ended")
            self.current_user = None
            self.update_session_display()
            self.write("[SECURITY] Session locked.\n", "success")
        elif action == "WHOAMI":
            if self.current_user:
                u = self.current_user
                self.write(f"\nUSER: {u['username']} // {u['display_name']}\nRANK: {u['rank']}\nCREDIT GRADE: {u['credit_grade']}\nDIVISION: {u['division'] or 'UNASSIGNED'}\nCLEARANCE: {u['clearance']} ({CLEARANCES[u['clearance']]})\nROLE: {u['role']}\n\n", "info")
            else:
                self.write("[SECURITY] No active session.\n", "warning")
        elif action == "OPERATION":
            self.operation_command()
        elif action == "MAP":
            self.map_command()
        elif action in ("MISSION", "MISSIONS"):
            self.admin_tools_command("missions")
        elif action == "ARSENAL":
            self.admin_tools_command("arsenal")
        elif action == "DISCORD":
            if argument.upper() == "WEBHOOK":
                self.discord_webhook_command()
            else:
                self.write("[WARNING] Usage: DISCORD WEBHOOK\n", "warning")
        elif action == "MESSAGES":
            self.messages_command()
        elif action == "PREFERENCES":
            self.preferences_command()
        elif action == "LIST":
            self.list_documents_command(argument)
        elif action == "SEARCH":
            self.search_documents_command(argument)
        elif action in ("READ", "OPEN"):
            self.read_lore(argument)
        elif action == "ADD":
            self.add_document_command(argument)
        elif action == "TEMPLATE":
            self.template_command(argument)
        elif action == "EDIT":
            self.edit_document_command(argument)
        elif action == "DELETE":
            self.delete_document_command(argument)
        elif action == "TRASH":
            if not self.require_login():
                pass
            elif not is_admin_role(self.current_user["role"]):
                self.write("[SECURITY] Administrator privileges required.\n", "error")
            else:
                try:
                    self.db.purge_expired_deleted_documents()
                    items = self.db.list_deleted_documents()
                    if not items:
                        self.write("[INFO] Trash is empty.\n", "info")
                    else:
                        self.write("\nTRASH // Documents are permanently removed after 15 days\n", "heading")
                        for item in items:
                            self.write(f"  #{item['id']:04d} [{item['doc_type']}] {item['title']} // deleted {item['deleted_at']}\n",
                                       "lore")
                except Exception as exc:
                    self.write(f"[ERROR] Could not read trash: {exc}\n", "error")
        elif action == "RESTORE":
            if not self.require_login():
                pass
            elif not is_admin_role(self.current_user["role"]):
                self.write("[SECURITY] Administrator privileges required.\n", "error")
            elif not argument.isdigit():
                self.write("[WARNING] Usage: RESTORE <document ID>\n", "warning")
            else:
                try:
                    if self.db.restore_document(int(argument), self.current_user["id"]):
                        self.write(f"[SUCCESS] Document #{argument} restored from trash.\n", "success")
                    else:
                        self.write("[WARNING] Document not found in trash.\n", "warning")
                except Exception as exc:
                    self.write(f"[ERROR] Restore failed: {exc}\n", "error")
        elif action == "HISTORY":
            if not self.require_login():
                pass
            elif not is_admin_role(self.current_user["role"]):
                self.write("[SECURITY] Administrator privileges required.\n", "error")
            elif not argument.isdigit():
                self.write("[WARNING] Usage: HISTORY <document ID>\n", "warning")
            else:
                rows = self.db.history(int(argument))
                self.write("\nDOCUMENT VERSION HISTORY\n", "heading")
                for row in rows:
                    self.write(f"  Version #{row['id']} // {row['changed_at']} // {row['title']}\n", "lore")
                if not rows:
                    self.write("  No previous versions.\n", "info")
        elif action in ("USER", "USERS"):
            self.users_command(argument)
        elif action == "CLEAR":
            self.stop_typewriter()
            self.clear_output()
            self.archive_status.configure(text="SYSTEM LOG")
            self.command_entry.configure(state="normal")
            self.command_entry.focus_set()
        elif action == "EXIT":
            self.write("[SYSTEM] Disconnecting from LSH...\n", "warning")
            self.root.after(500, self.close_application)
        elif action == "AUDIT_LOG":
            if not self.require_login():
                return "break"
            if not is_admin_role(self.current_user["role"]) and self.current_user["clearance"] < 3:
                self.write("[SECURITY] Access denied: Requires administrator role or clearance level 3 or higher.\n",
                           "error")
                return "break"
            self.output.configure(state="normal")
            self.output.delete("1.0", tk.END)
            self.output.insert("1.0", "Audit Log Viewer:\n\n")
            self.output.configure(state="disabled")

            with self.db.connect() as con:
                audit_logs = con.execute("""SELECT u.username, u.role, audit_log.actor_id,
                                                  audit_log.action, audit_log.details,
                                                  audit_log.created_at
                                           FROM audit_log
                                           LEFT JOIN users u ON u.id = audit_log.actor_id
                                           ORDER BY audit_log.created_at DESC
                                           LIMIT 100""").fetchall()
                if audit_logs:
                    for log in audit_logs:
                        actor_name, details = audit_display_identity(
                            log["username"], log["role"], log["details"],
                            self.current_user["role"],
                        )
                        self.output.configure(state="normal")
                        self.output.insert("end", f"[{log['created_at']}] {actor_name}: {log['action']} - {details}\n")
                        self.output.configure(state="disabled")
                else:
                    self.output.configure(state="normal")
                    self.output.insert("end", "No audit logs found.\n")
                    self.output.configure(state="disabled")

            self.write("Audit log view completed.\n", "info")
        else:
            self.write("[WARNING] Unknown command. Type HELP.\n", "warning")
        return "break"

    # SHUTDOWN
    # --------------------------------------------------------

    def close_application(self):
        self.stop_typewriter()
        try:
            if getattr(self, "crt_effect", None):
                self.crt_effect.close()
        except Exception:
            pass
        try:
            if self.current_user and self.db:
                OperationService(self.db).mark_offline(self.current_user["id"])
        except Exception:
            pass

        try:
            if self.db:
                self.db.close()
        except Exception:
            pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass


# ============================================================
# APPLICATION ENTRY POINT
# ============================================================

def main():
    root = tk.Tk()
    root.withdraw()
    if sys.platform == "win32":
        try:
            root.attributes("-alpha", 0.0)
        except tk.TclError:
            pass

    apply_window_icon(root)

    LSHApplication(root)
    root.deiconify()
    if sys.platform == "win32":
        root.update()
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

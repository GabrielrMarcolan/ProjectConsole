
import sys
import tkinter as tk
from pathlib import Path
from tkinter import font, messagebox
from tkinter.scrolledtext import ScrolledText
import ctypes
import os

APP_NAME = "LSH DATA BANK"
BUILD = "8.30.0"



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

# ============================================================
# FILE PATHS
# ============================================================

if getattr(sys, "frozen", False):
    # PyInstaller: files bundled inside the executable.
    BASE_DIR = Path(sys._MEIPASS) / "app"
else:
    BASE_DIR = Path(__file__).resolve().parent

LORE_DIR = BASE_DIR / "lore"

from database import LSHDatabase, DIVISIONS, RANKS, USER_RANKS, CREDIT_GRADES, CLEARANCES, DOC_TYPES


def get_data_dir():
    """Writable per-user location; never write data into PyInstaller _MEIPASS."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "LSHDataBank"


def get_database():
    return LSHDatabase(get_data_dir() / "lsh_databank.sqlite3")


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
        user32.GetParent.argtypes = [ctypes.c_void_p]
        user32.GetParent.restype = ctypes.c_void_p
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

        # Tk's winfo_id() can refer to an inner client HWND. Resolve the
        # real Win32 top-level HWND by the exact native title first; this is
        # the HWND whose non-client caption Windows actually paints.
        target_title = str(window.title())
        user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        user32.FindWindowW.restype = ctypes.c_void_p
        top_hwnd = user32.FindWindowW(None, target_title)
        
        if not top_hwnd:
            # Fallback: try to find the window by PID and title match
            import os
            from ctypes import wintypes
            target_pid = os.getpid()
            found = {"hwnd": None}
            EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
            user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
            user32.GetWindowTextW.argtypes = [wintypes.HWND, ctypes.LPWSTR, ctypes.c_int]
            
            def _find_top_level(candidate, _lparam):
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(candidate, ctypes.byref(pid))
                if pid.value != target_pid:
                    return True
                length = user32.GetWindowTextLengthW(candidate)
                if length <= 0:
                    return True
                buff = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(candidate, buff, length + 1)
                if buff.value == target_title:
                    found["hwnd"] = candidate
                    return False
                return True
            user32.EnumWindows(EnumWindowsProc(_find_top_level), 0)
            if found["hwnd"]:
                top_hwnd = found["hwnd"]
            else:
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
        # Do not retain WS_THICKFRAME: Windows 11 paints its own bright
        # non-client resize border even when DWMWA_BORDER_COLOR is ignored.
        # Resizing is handled by our custom LSH edge/corner grips instead.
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
        # Note: Periodic lifting removed to prevent focus interference with input fields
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

    # The main window starts locked; LSHApplication unlocks it once boot is done.
    window._lsh_drag_locked = bool(main)

    def drag_is_locked():
        if getattr(window, "_lsh_drag_locked", False):
            return True
        # Also block moving while the typewriter/archive playback is running.
        app = getattr(window, "_lsh_application", None)
        return bool(app is not None and getattr(app, "is_typing", False))

    def start_drag(event):
        # Check if we're dealing with a main window drag operation that should allow unmaximize
        is_main_window_main_drag = (
            hasattr(window, "_lsh_main_window") and
            getattr(window, "_lsh_main_window", False) and
            not drag_is_locked()  # Allow unmaximize even when normally locked
        )

        if not drag_is_locked() or is_main_window_main_drag:
            # For main window drag operations, we want to allow toggling maximization
            if is_main_window_main_drag:
                # Special handling for main window drag operations
                try:
                    if state["maximized"]:
                        window.state('normal')
                        state["maximized"] = False
                        state["geometry"] = None
                except tk.TclError:
                    pass
            else:
                # Normal behavior - don't allow drag if locked
                if drag_is_locked():
                    return "break"

        # Record drag start position
        window._lsh_drag_x = event.x_root - window.winfo_x()
        window._lsh_drag_y = event.y_root - window.winfo_y()

    def drag_window(event):
        # Geometry-based dragging is retained only for custom-framed dialogs;
        # the main Windows window uses native moving above for smooth redraw.
        if not drag_is_locked() and getattr(window, "_lsh_drag_x", None) is not None:
            x = event.x_root - window._lsh_drag_x
            y = event.y_root - window._lsh_drag_y
            window.geometry(f"+{x}+{y}")

    for item in (bar, brand):
        item.bind("<ButtonPress-1>", start_drag)
        if sys.platform != "win32":
            item.bind("<B1-Motion>", drag_window)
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
                except tk.TclError:
                    pass
            # One-time frame application is more stable than mutating HWND
            # styles again every time a modal window is mapped.
            window.after_idle(refresh_dialog_frame)

    if resizable:
        # Borderless resize targets: broad enough to grab, but kept at the
        # outermost edge so they do not cover form controls or scrollbars.
        # Native WS_THICKFRAME stays disabled to preserve the no-white-line fix.
        handles = []
        specs = [
            ("n", "sb_v_double_arrow", dict(relx=0, rely=0, relwidth=1, height=2)),
            ("s", "sb_v_double_arrow", dict(relx=0, rely=1, relwidth=1, height=2, y=-2)),
            ("w", "sb_h_double_arrow", dict(relx=0, rely=0, relheight=1, width=2)),
            ("e", "sb_h_double_arrow", dict(relx=1, rely=0, relheight=1, width=2, x=-2)),
            ("nw", "size_nw_se", dict(relx=0, rely=0, width=8, height=8)),
            ("ne", "size_ne_sw", dict(relx=1, rely=0, width=8, height=8, x=-8)),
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
            handle = tk.Frame(window, bg=BG, cursor=cursor, bd=0, highlightthickness=0)
            handle.place(**place_args)
            handle.bind("<ButtonPress-1>", lambda e, d=direction: begin_resize(e, d))
            handle.bind("<B1-Motion>", move_resize)
            handle.bind("<ButtonRelease-1>", end_resize)
            handles.append(handle)
        window._lsh_resize_handles = handles

    window.bind("<Alt-F4>", lambda _e: close_window())
    return bar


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
# THEMED MODAL WINDOWS
# ============================================================

class LSHForm:
    """Compact, themed form matching the LSH terminal palette."""
    def __init__(self, parent, title, subtitle, fields, width=720, height=620):
        self.parent = parent
        self.fields = fields
        self.result = None
        self.widgets = {}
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
                canvas.yview_scroll(int(-event.delta / 120) or (-1 if event.delta > 0 else 1), "units")
            elif getattr(event, "num", None) == 4:
                canvas.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                canvas.yview_scroll(1, "units")
        self._form_scroll_bindings = []
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            funcid = self.dialog.bind(sequence, _form_mousewheel, add="+")
            self._form_scroll_bindings.append((sequence, funcid))
        row, col = 0, 0
        for field in fields:
            key = field["key"]
            label = field.get("label", key.replace("_", " ").title())
            kind = field.get("type", "text")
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
            tk.Label(cell, text=label.upper(), bg=PANEL, fg=CYAN,
                     font=("Consolas", 8, "bold"), anchor="w").pack(fill="x", pady=(0, 5))
            if kind == "multiline":
                widget = ScrolledText(cell, height=field.get("height", 8), bg=BG, fg=WHITE,
                                      insertbackground=GREEN, selectbackground="#24553D",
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
                show = ""
                widget = tk.Entry(cell, bg=BG, fg=WHITE, insertbackground=GREEN,
                                  selectbackground="#24553D", relief="flat", bd=0,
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
        self.dialog.bind("<Return>", lambda _e: self.accept())
        self.dialog.bind("<Control-Return>", lambda _e: self.accept())
        self.dialog.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.dialog.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.dialog.winfo_height()) // 2)
        self.dialog.geometry(f"+{x}+{y}")
        activate_modal_dialog(self.dialog, self.parent)
        first = next((v[1] for k, v in self.widgets.items() if v[0] in ("text", "password", "number")), None)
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
                    if widget_info[0] in ("text", "password", "number") and widget_info[1] == focused:
                        # Already an input field has focus, do nothing
                        return
            # If not, set focus to the first input field
            first = next((v[1] for k, v in self.widgets.items() if v[0] in ("text", "password", "number")), None)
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
            elif kind == "choice":
                value = widget.get()
            else:
                value = widget.get()
            if field.get("required") and not str(value).strip():
                self.show_error(f"{field.get('label', key)} is required.")
                return
            if kind == "number" and str(value).strip():
                try:
                    value = int(value)
                except ValueError:
                    self.show_error(f"{field.get('label', key)} must be a whole number.")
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


def themed_form(parent, title, subtitle, fields, width=720, height=620):
    return LSHForm(parent, title, subtitle, fields, width, height).show()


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
            self.fields = existing_template.get("fields", []).copy()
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
                canvas.yview_scroll(int(-event.delta / 120) or (-1 if event.delta > 0 else 1), "units")
            elif getattr(event, "num", None) == 4:
                canvas.yview_scroll(-1, "units")
            elif getattr(event, "num", None) == 5:
                canvas.yview_scroll(1, "units")

        self._template_scroll_bindings = []
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self._template_scroll_bindings.append((sequence, self.dialog.bind(sequence, scroll_content, add="+")))

        fields_frame = tk.Frame(content, bg=PANEL,
                                highlightbackground=GREEN_DIM, highlightthickness=1)
        fields_frame.pack(fill="x", pady=(0, 10))
        # fields_frame.pack_propagate(False)  # Removed to allow natural resizing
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

        field_btn_frame = tk.Frame(fields_frame, bg=PANEL)
        field_btn_frame.pack(fill="x", padx=5, pady=(0, 4))
        field_btn_frame.pack_propagate(False)
        self.edit_button = tk.Button(field_btn_frame, text="EDIT SELECTED", command=self._edit_field,
                                     bg=PANEL_LIGHT, fg=WHITE, activebackground=GREEN_DIM,
                                     relief="flat", font=("Consolas", 8, "bold"),
                                     padx=12, pady=4, cursor="hand2", state="disabled")
        self.edit_button.pack(side="left", padx=(0, 5))
        self.remove_button = tk.Button(field_btn_frame, text="REMOVE SELECTED", command=self._remove_field,
                                       bg=PANEL_LIGHT, fg=WHITE, activebackground="#7B2929",
                                       relief="flat", font=("Consolas", 8, "bold"),
                                       padx=12, pady=4, cursor="hand2", state="disabled")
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
        # The old 400x300 dialog put its action row below the client area,
        # especially after selecting Choice.  Leave a real footer hit area.
        dialog.geometry("540x500")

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
        for text, value in (("Text", "text"), ("Number", "number"),
                            ("Multiple Line", "multiline"),
                            ("Choice (Options)", "choice")):
            tk.Radiobutton(type_frame, text=text, variable=type_var, value=value,
                           bg=BG, fg=WHITE, activebackground=BG,
                           activeforeground=GREEN, selectcolor=BG,
                           font=("Consolas", 9), takefocus=1).pack(
                               side="left", padx=(0, 14))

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
        default_entry = tk.Entry(form, bg=PANEL, fg=WHITE, insertbackground=GREEN,
                                 relief="flat", bd=0, font=("Consolas", 10),
                                 takefocus=1, cursor="xterm")
        default_entry.grid(row=8, column=0, sticky="ew", ipady=6, pady=(0, 5))
        default_entry.insert(0, str(original.get("default", "")))

        required_var = tk.BooleanVar(value=bool(original.get("required", False)))
        tk.Checkbutton(form, text="Required", variable=required_var, bg=BG,
                       fg=WHITE, activebackground=BG, activeforeground=GREEN,
                       selectcolor=BG, font=("Consolas", 9), takefocus=1).grid(
                           row=9, column=0, sticky="w", pady=(5, 8))

        buttons = tk.Frame(form, bg=BG)
        buttons.grid(row=10, column=0, sticky="ew", pady=(8, 0))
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
            key_folded = key.casefold()
            if any(i != index and str(field.get("key", "")).casefold() == key_folded
                   for i, field in enumerate(self.fields)):
                messagebox.showerror("Error", f"A field with key '{key}' already exists", parent=dialog)
                return
            field = {"key": key, "label": label, "type": type_var.get(),
                     "required": bool(required_var.get())}
            default = default_entry.get().strip()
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
        """Show menu to insert a placeholder into body pattern."""
        # Create a simple menu
        menu = tk.Menu(self.dialog, tearoff=0)
        menu.add_command(label="Insert {title}",
                        command=lambda: self._insert_text("{title}"))
        menu.add_command(label="Insert {body}",
                        command=lambda: self._insert_text("{body}"))
        menu.add_separator()

        # Add field placeholders
        if self.fields:
            menu.add_separator()
            # Tk menus do not provide add_label; use a disabled command as a
            # non-interactive section heading instead.
            menu.add_command(label="Field Placeholders:", state="disabled")
            for field in self.fields:
                placeholder = "{" + field["key"] + "}"
                menu.add_command(label=placeholder,
                               command=lambda p=placeholder: self._insert_text(p))

        # Try to show the menu near the cursor
        try:
            menu.tk_popup(self.dialog.winfo_pointerx(), self.dialog.winfo_pointery())
        finally:
            menu.grab_release()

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
                    sample_data[key] = opts[0] if opts else "Option1"
                else:
                    sample_data[key] = f"Sample {key}"

            # Add default samples for common fields if not present
            if "title" not in sample_data:
                sample_data["title"] = "Sample Document Title"
            if "body" not in sample_data:
                sample_data["body"] = "This is sample body text.\nIt can have multiple lines.\n\nWith a blank line."

            # Simple placeholder replacement (basic implementation)
            import re
            preview = pattern
            # Find all {field} placeholders
            placeholders = re.findall(r'\{([a-zA-Z][a-zA-Z0-9_]*)\}', pattern)
            for placeholder in set(placeholders):  # Unique placeholders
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

        # Duplicate checks belong to template_command, which owns the database
        # session and can also handle a rename during EDIT.  Keeping database
        # access out of this view avoids the old undefined self.db failure.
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
        self.db = get_database()
        self.db.import_lore(LORE_DIR)
        self.current_user = None
        self.storage_status_label = None

        self.setup_fonts()
        self.build_interface()

        # Ensure command entry gets focus and is enabled when main window gains focus
        # This helps with Alt+Tab focus restoration issues
        self.root.bind("<FocusIn>", lambda e: self._ensure_command_entry_ready())

        self.root.protocol("WM_DELETE_WINDOW", self.close_application)
        self.root._lsh_close_callback = self.close_application
        # One delayed pass covers Windows builds that expose the final HWND
        # only after the first map.  Reapplying Win32 styles at several timers
        # made restore/maximize races possible while the user was moving the
        # window; apply_custom_chrome already schedules the initial idle pass.
        if sys.platform == "win32":
            self.root.after(120, self._refresh_native_frame)
        self.root.after(350, self.boot_sequence)
        # Schedule periodic storage status updates (every 30 seconds)
        self.root.after(30000, self._update_storage_periodically)

    def _update_storage_periodically(self):
        """Periodically update the storage status."""
        self.update_storage_status()
        # Schedule next update
        self.root.after(30000, self._update_storage_periodically)

    def unlock_window_drag(self):
        try:
            self.root._lsh_drag_locked = False
        except tk.TclError:
            pass

    def _refresh_native_frame(self):
        """Reapply the Windows frame style after the main window is mapped."""
        try:
            if self.root.winfo_exists():
                ensure_main_window_in_taskbar(self.root, main=True, resizable=True)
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
        self.create_status_card(
            dashboard, "EXTERNAL SIGNAL", "NO CONTACT", RED
        )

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

        # The old "CLASSIFIED ARCHIVE VIEWER" placeholder is replaced with
        # a compact operator identity panel that updates on login/logout.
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
            bg="#172B20",
            highlightbackground=GREEN_DIM,
            highlightthickness=1,
        )
        clearance_panel.pack(side="right", padx=(8, 12), pady=8)

        self.clearance_level_label = tk.Label(
            clearance_panel,
            text="L—",
            font=("Consolas", 15, "bold"),
            bg="#172B20",
            fg=GREEN,
            padx=10,
            pady=1,
        )
        self.clearance_level_label.pack(side="left")

        clearance_text_frame = tk.Frame(clearance_panel, bg="#172B20")
        clearance_text_frame.pack(side="left", padx=(0, 10), pady=4)
        tk.Label(
            clearance_text_frame,
            text="CLEARANCE",
            font=("Consolas", 7, "bold"),
            bg="#172B20",
            fg=MUTED,
            anchor="w",
        ).pack(anchor="w")
        self.clearance_name_label = tk.Label(
            clearance_text_frame,
            text="NOT AUTHENTICATED",
            font=("Consolas", 8, "bold"),
            bg="#172B20",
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
            selectbackground="#24553D",
            selectforeground="#FFFFFF",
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
        """Update the storage status card with actual database size and usage percentage."""
        if not self.storage_status_label:
            return

        try:
            from pathlib import Path
            import os

            db_path = get_data_dir() / 'lsh_databank.sqlite3'
            db_size = db_path.stat().st_size if db_path.exists() else 0

            # Format size in human readable format
            def format_size(size_bytes):
                if size_bytes == 0:
                    return "0B"
                size_names = ["B", "KB", "MB", "GB", "TB"]
                i = 0
                while size_bytes >= 1024.0 and i < len(size_names) - 1:
                    size_bytes /= 1024.0
                    i += 1
                if i == 0:
                    return f"{int(size_bytes)}{size_names[i]}"
                else:
                    return f"{size_bytes:.1f}{size_names[i]}"

            formatted_size = format_size(db_size)

            # Calculate storage percentage (assuming 1GB max for display purposes)
            # This can be adjusted based on expected maximum database size
            max_size = 1024 * 1024 * 1024  # 1GB
            storage_percentage = (db_size / max_size) * 100 if max_size > 0 else 0

            # Format the display text
            if db_size >= 1024 * 1024:  # If >= 1MB, show in MB
                size_display = f"{db_size / (1024 * 1024):.1f} MB"
            else:  # Show in KB
                size_display = f"{db_size / 1024:.1f} KB"

            self.storage_status_label.configure(text=f"{size_display} ({storage_percentage:.1f}%)")
        except Exception:
            # If there's an error, show an error indicator
            self.storage_status_label.configure(text="ERROR")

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
            foreground="#B9D5C4",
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
            foreground="#B9D5C4",
        )

    # --------------------------------------------------------
    # STATUS CARDS
    # --------------------------------------------------------

    def create_status_card(self, parent, label, value, color):
        card = tk.Frame(
            parent,
            bg=PANEL,
            highlightbackground="#1D4733",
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

    def clear_output(self):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.configure(state="disabled")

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
                "[SYSTEM] Loading classified archives...",
                "info",
            ),
            (
                "[SYSTEM] Establishing secure connection...",
                "system",
            ),
            (
                "[WARNING] External signal unavailable.",
                "warning",
            ),
            (
                "[SYSTEM] Authentication required before archive access.",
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
                "\nType HELP to view available commands.\n",
                "info",
            )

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
        return True

    def read_lore(self, identifier):
        if not self.require_login():
            return
        if not identifier:
            self.write("[WARNING] Usage: READ <document ID, title, or legacy filename>\n", "warning")
            return
        query = identifier.strip()
        if query.lower().endswith(".txt"):
            legacy = query
        else:
            legacy = query + ".txt"
        doc = None
        if query.isdigit():
            doc = self.db.get_document(int(query))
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
        self.write(f"TYPE: {doc['doc_type']} // CLEARANCE: {doc['clearance']} ({CLEARANCES[doc['clearance']]})\n\n", "warning")
        self.start_typewriter(doc["body"])

    def login(self):
        values = themed_form(self.root, "Operator Authentication",
                             "Authenticate to access clearance-controlled archives.", [
            {"key": "username", "label": "Username *", "required": True},
            {"key": "password", "label": "Password *", "type": "password", "show_toggle": True, "required": True},
        ], width=500, height=390)
        if not values:
            self.write("[SYSTEM] Login cancelled.\n", "warning")
            return
        user = self.db.authenticate(values["username"], values["password"])
        if not user:
            self.write("[SECURITY] Invalid credentials or inactive account.\n", "error")
            return
        self.current_user = user
        self.update_session_display()
        self.db.audit_event(user["id"], "LOGIN", "user", user["id"], "successful login")
        self.write(f"[SECURITY] Authenticated: {user['display_name']} // {user['role']}\n", "success")
        self.write(f"[SECURITY] Rank: {user['rank']} | Division: {user['division'] or 'UNASSIGNED'} | Clearance: {user['clearance']}\n", "info")
        # Restore command entry focus after login dialog closes
        self.restore_command_input()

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

        # Parse arguments: can be "ALL", a document type, or empty
        if argument == "ALL":
            show_all = True
        elif argument:
            # Check if it's a valid document type
            if argument not in DOC_TYPES:
                self.write("[WARNING] LIST accepts GENERAL, PERSONNEL, EXPERIMENT, MISSION, or REPORT.\n", "warning")
                return
            doc_type = argument

        if show_all:
            # Show all documents in database (no access controls) - visible to all users
            rows = self.db.list_all_documents(doc_type=doc_type)
            title = "ALL DOCUMENTS (DATABASE OVERVIEW)"
        else:
            # Show only documents accessible to current user
            rows = self.db.list_documents(self.current_user, doc_type=doc_type)
            title = "ACCESSIBLE DOCUMENTS"

        if not rows:
            self.write(f"[INFO] No documents found.\n", "info")
            return
        self.write(f"\n{title}\n", "heading")
        for row in rows:
            self.write(f"  #{row['id']:04d}  [{row['doc_type']}] {row['title']} // {row['division']} // L{row['clearance']}\n", "lore")
        self.write(f"\n{len(rows)} document(s).\n", "info")

    def search_documents_command(self, query):
        if not self.require_login():
            return
        if not query:
            self.write("[WARNING] Usage: SEARCH <text>\n", "warning")
            return

        query_upper = query.strip().upper()
        show_all = False
        search_query = None

        # Check if user wants to search all documents (now available to all users)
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
            self.write(f"  #{row['id']:04d}  [{row['doc_type']}] {row['title']} // {row['division']} // L{row['clearance']}\n", "lore")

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

        Commands: TEMPLATE LIST | TEMPLATE CREATE | TEMPLATE EDIT <name> |
        TEMPLATE DELETE <name>. A template being created is not considered a
        duplicate; only an existing name is excluded from duplicate validation
        while editing that same template.
        """
        if not self.require_login():
            return
        parts = argument.strip().split(maxsplit=1)
        action = parts[0].upper() if parts else "LIST"
        name_arg = parts[1].strip() if len(parts) > 1 else ""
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
        if action not in ("CREATE", "EDIT"):
            self.write("[INFO] TEMPLATE LIST | TEMPLATE CREATE | TEMPLATE EDIT <name> | TEMPLATE DELETE <name>\n", "info")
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
                if kind not in ("text", "multiline", "number"):
                    raise ValueError(f"Line {line_no}: type must be text, multiline, number, or choice:Option1,Option2.")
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
                            ([*DIVISIONS, "GENERAL"] if user.get("role") == "ADMIN" else [division, "GENERAL"]))
        if dtype == "PERSONNEL" and division not in DIVISIONS:
            self.write("[SECURITY] Assign this account to a division before creating personnel records.\n", "error")
            return
        clearance_options = [f"{level} - {CLEARANCES[level]}" for level in range(1, int(user["clearance"]) + 1)]
        fields = [
            {"key": "title", "label": "Document title *", "required": True, "span": 2},
            {"key": "division", "label": "Division *", "type": "choice", "options": division_options, "default": division, "required": True},
            {"key": "clearance", "label": "Document clearance *", "type": "choice", "options": clearance_options, "default": clearance_options[-1], "required": True},
        ]
        for item in template["fields"]:
            # Reserve metadata names so a template cannot override access controls.
            if item["key"] in {"title", "division", "clearance", "created_by", "timestamp", "clearance_name", "database_path"}:
                continue
            field = dict(item)
            if field.get("key") == "operator" and not field.get("default"):
                field["default"] = user["display_name"]
            fields.append(field)
        values = themed_form(self.root, f"Add // {template['name']}",
                             f"Template: {template['name']} // Type: {dtype} // Clearance is limited to your own authorization.",
                             fields, width=900, height=820)
        if not values:
            self.write("[SYSTEM] Document creation cancelled.\n", "warning")
            return
        level = int(values["clearance"].split(" - ", 1)[0])
        if level > int(user["clearance"]):
            self.write("[SECURITY] Document clearance exceeds your authorization.\n", "error")
            return
        context = dict(values)
        context.update({"division": values["division"], "clearance": level,
                        "clearance_name": CLEARANCES[level], "timestamp": __import__("datetime").datetime.now().strftime("%d/%m/%Y %I:%M %p"),
                        "database_path": f"{values['division']}/{template['name'].upper().replace(' ', '_')}",
                        "created_by": user["display_name"]})
        import re
        pattern = template["body_pattern"]
        body = re.sub(r"\{([a-zA-Z][a-zA-Z0-9_]*)\}", lambda m: str(context.get(m.group(1), "")), pattern)
        try:
            did = self.db.create_document(values["title"], dtype, values["division"], level, body, user["id"])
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

        user_is_admin = self.current_user["role"] == "ADMIN"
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
        fields.append({"key": "body", "label": "Document body *", "type": "multiline", "height": 9, "span": 2, "required": True})
        values = themed_form(self.root, f"Create {dtype.title()} Record",
                             f"New archive entry // TYPE: {dtype} // Complete the metadata and document body below.",
                             fields, width=790, height=760)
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
                                          values["body"], self.current_user["id"])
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
        if self.current_user["role"] != "ADMIN":
            self.write("[SECURITY] Administrator privileges required to edit documents.\n", "error")
            return
        if not argument.isdigit():
            self.write("[WARNING] Usage: EDIT <document ID>\n", "warning")
            return
        doc = self.db.get_document(int(argument))
        if not doc:
            self.write("[WARNING] Document not found.\n", "warning")
            return
        
        # Added Clearance selection to the form
        clearance_options = [f"{level} - {CLEARANCES[level]}" for level in range(1, 6)]
        
        values = themed_form(self.root, "Edit Archive Record",
                             f"Document #{doc['id']:04d} // Update metadata and content.", [
            {"key": "title", "label": "Document title *", "default": doc["title"], "required": True, "span": 2},
            {"key": "clearance", "label": "Document Clearance *", "type": "choice", 
             "options": clearance_options, "default": f"{doc['clearance']} - {CLEARANCES[doc['clearance']]}", "required": True},
            {"key": "body", "label": "Document body *", "type": "multiline", "default": doc["body"], "height": 15, "span": 2, "required": True},
        ], width=790, height=750)
        
        if not values:
            return
        
        try:
            # Parse clearance back to integer
            clearance_val = int(values["clearance"].split(" - ", 1)[0])
            self.db.edit_document(doc["id"], values["title"].strip(), values["body"], clearance_val, self.current_user["id"])
            self.write(f"[SUCCESS] Document #{doc['id']} updated.\n", "success")
        except Exception as exc:
            self.write(f"[ERROR] Edit failed: {exc}\n", "error")

    def create_user_command(self):
        if not self.require_login():
            return
        if self.current_user["role"] != "ADMIN":
            self.write("[SECURITY] Administrator privileges required.\n", "error")
            return
        values = themed_form(self.root, "Create Operator Account",
                             "Set the operator's command position, credit grade, and information clearance independently.", [
            {"key": "username", "label": "Username *", "required": True},
            {"key": "display", "label": "Display name *", "required": True},
            {"key": "password", "label": "Initial password (10+ characters) *", "type": "password", "required": True},
            {"key": "division", "label": "Division", "type": "choice", "options": ["UNASSIGNED", *DIVISIONS], "default": "UNASSIGNED"},
            {"key": "rank", "label": "Rank *", "type": "choice", "options": list(USER_RANKS), "default": "AGENTE", "required": True},
            {"key": "credit_grade", "label": "Credit score / grade *", "type": "choice", "options": list(CREDIT_GRADES), "default": "RECRUTA", "required": True},
            {"key": "clearance", "label": "Access level *", "type": "choice", "options": ["1 - STANDARD", "2 - RESTRICTED", "3 - CONFIDENTIAL", "4 - CLASSIFIED", "5 - TOP SECRET"], "default": "1 - STANDARD", "required": True},
            {"key": "role", "label": "Role *", "type": "choice", "options": ["AGENT", "ADMIN"], "default": "AGENT", "required": True},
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

    # COMMAND PROCESSING
    # --------------------------------------------------------

    def handle_command(self, event=None):
        if self.is_typing:
            return "break"
        command = self.command_entry.get().strip()
        self.command_entry.delete(0, "end")
        if not command:
            return "break"
        self.write(f"\nLSH > {command}\n", "system")
        parts = command.split(maxsplit=1)
        action = parts[0].upper()
        argument = parts[1].strip() if len(parts) > 1 else ""

        if action == "HELP":
            self.write(
                "\nAVAILABLE COMMANDS\n"
                "  HELP                         Show commands\n"
                "  STATUS                       Display system status\n"
                "  LOGIN / LOGOUT               Authenticate / end session\n"
                "  WHOAMI                       Show current account\n"
                "  LIST [TYPE|ALL]              List documents\n"
                "  SEARCH <text|ALL>            Search documents\n"
                "  READ <ID|title|filename>     Open an archive\n"
                "  ADD [TYPE]                   Create a document\n"
                "  TEMPLATE [LIST|CREATE|EDIT|DELETE] Manage templates\n"
                "  EDIT <ID>                    Edit a document (admin)\n"
                "  DELETE <ID>                  Soft-delete a document (admin)\n"
                "  HISTORY <ID>                 Show edit history\n"
                "  USERS                        List accounts (admin)\n"
                "  USER ADD                     Create an account (admin)\n"
                "  AUDIT_LOG                    View system logs (Clearance 3+)\n" # Added this
                "  CLEAR                        Clear the display\n"
                "  EXIT                         Close the application\n\n",
                "info",
            )
        elif action == "STATUS":
            # Update storage status label first
            self.update_storage_status()

            db_path = get_data_dir() / 'lsh_databank.sqlite3'
            db_size = db_path.stat().st_size if db_path.exists() else 0

            # Format size in human readable format
            def format_size(size_bytes):
                if size_bytes == 0:
                    return "0B"
                size_names = ["B", "KB", "MB", "GB", "TB"]
                i = 0
                while size_bytes >= 1024.0 and i < len(size_names) - 1:
                    size_bytes /= 1024.0
                    i += 1
                if i == 0:
                    return f"{int(size_bytes)}{size_names[i]}"
                else:
                    return f"{size_bytes:.1f}{size_names[i]}"

            formatted_size = format_size(db_size)

            # Calculate storage percentage (assuming 1GB max for display purposes)
            max_size = 1024 * 1024 * 1024  # 1GB
            storage_percentage = (db_size / max_size) * 100 if max_size > 0 else 0

            # Create a simple text-based progress bar
            bar_length = 20
            filled_length = int(bar_length * storage_percentage / 100)
            bar = '█' * filled_length + '░' * (bar_length - filled_length)

            self.write(
                f"\nDATABANK STATUS\n  Divisions:        {len(DIVISIONS)}\n"
                f"  Storage:          LOCAL SQLITE ({formatted_size} / ~1.0 GB)\n"
                f"  Usage:            {storage_percentage:.1f}% [{bar}]\n  Navigation:       ONLINE\n"
                f"  Session:          {self.current_user['username'] if self.current_user else 'LOCKED'}\n"
                f"  Database:         {db_path}\n\n",
                "success",
            )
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
        elif action == "HISTORY":
            if not self.require_login():
                pass
            elif self.current_user["role"] != "ADMIN":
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
        elif action == "USERS":
            if not self.require_login():
                pass
            elif self.current_user["role"] != "ADMIN":
                self.write("[SECURITY] Administrator privileges required.\n", "error")
            else:
                self.write("\nREGISTERED USERS\n", "heading")
                for user in self.db.list_users():
                    self.write(f"  #{user['id']:04d} {user['username']} // {user['rank']} // GRADE:{user['credit_grade']} // {user['division'] or 'UNASSIGNED'} // L{user['clearance']} // {user['role']} // {'ACTIVE' if user['active'] else 'DISABLED'}\n", "lore")
        elif action == "USER" and argument.upper() == "ADD":
            self.create_user_command()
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
            self.output.configure(state="normal")
            self.output.delete("1.0", tk.END)
            self.output.insert("1.0", "Audit Log Viewer (Clearance Level 3+):\n\n")
            self.output.configure(state="disabled")

            if self.current_user and self.current_user["clearance"] >= 3:
                with self.db.connect() as con:
                    audit_logs = con.execute("""SELECT actor_id, action, details, created_at
                                              FROM audit_log
                                              ORDER BY created_at DESC
                                              LIMIT 100""").fetchall()

                    if audit_logs:
                        for log in audit_logs:
                            actor = con.execute("SELECT username FROM users WHERE id=?", (log[0],)).fetchone()
                            actor_name = actor["username"] if actor else "Unknown"
                            self.output.configure(state="normal")
                            self.output.insert("end", f"[{log[3]}] {actor_name}: {log[1]} - {log[2]}\n")
                            self.output.configure(state="disabled")
                    else:
                        self.output.configure(state="normal")
                        self.output.insert("end", "No audit logs found.\n")
                        self.output.configure(state="disabled")
            else:
                self.output.configure(state="normal")
                self.output.insert("end", "Access denied: Requires clearance level 3 or higher.\n")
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
            self.root.destroy()
        except tk.TclError:
            pass


# ============================================================
# APPLICATION ENTRY POINT
# ============================================================

def main():
    root = tk.Tk()

    apply_window_icon(root)

    database = get_database()
    database.import_lore(LORE_DIR)
    if database.user_count() == 0:
        while database.user_count() == 0:
            values = themed_form(root, "Initial Administrator Setup",
                                 "First launch detected. Create the administrator account that controls this local databank.", [
                {"key": "username", "label": "Administrator username *", "required": True},
                {"key": "display", "label": "Display name *", "required": True},
                {"key": "password", "label": "Password (at least 10 characters) *", "type": "password", "required": True},
                {"key": "confirm", "label": "Confirm password *", "type": "password", "required": True},
            ], width=560, height=490)
            if values is None:
                root.destroy()
                return
            if len(values["password"]) < 10:
                themed_notice(root, "Password Too Short", "Choose a password with at least 10 characters. No account was created.", warning=True)
                continue
            if values["password"] != values["confirm"]:
                themed_notice(root, "Passwords Do Not Match", "The two passwords are different. No account was created.", warning=True)
                continue
            try:
                database.create_user(values["username"], values["display"], values["password"],
                                     rank="CAPTAIN", division=None, clearance=5, role="ADMIN",
                                     credit_grade="SUPERINTENDENTE")
            except Exception as exc:
                themed_notice(root, "Setup Failed", f"Could not create administrator: {exc}\nPlease try again.", warning=True)
                continue

    LSHApplication(root)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

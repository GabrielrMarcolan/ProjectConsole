
import sys
import tkinter as tk
from pathlib import Path
from tkinter import font
from tkinter.scrolledtext import ScrolledText
import ctypes
import os

APP_NAME = "LSH DATA BANK"
BUILD = "8.4.0"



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

from database import LSHDatabase, DIVISIONS, RANKS, CLEARANCES, DOC_TYPES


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
        self.dialog.transient(parent)
        self.dialog.resizable(True, True)
        self.dialog.geometry(f"{width}x{height}")
        self.dialog.minsize(min(width, 560), min(height, 420))
        self.dialog.grab_set()
        self.dialog.protocol("WM_DELETE_WINDOW", self.cancel)

        outer = tk.Frame(self.dialog, bg=BG, padx=16, pady=14)
        outer.pack(fill="both", expand=True)
        banner = tk.Frame(outer, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1)
        banner.pack(fill="x", pady=(0, 12))
        tk.Label(banner, text="⬡  LSH DATA BANK", bg=PANEL, fg=GREEN,
                 font=("Consolas", 14, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        tk.Label(banner, text=title.upper(), bg=PANEL, fg=CYAN,
                 font=("Consolas", 10, "bold")).pack(anchor="w", padx=14)
        tk.Label(banner, text=subtitle, bg=PANEL, fg=MUTED,
                 font=("Consolas", 8), wraplength=width-60, justify="left").pack(anchor="w", padx=14, pady=(4, 12))

        content = tk.Frame(outer, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1)
        content.pack(fill="both", expand=True)
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=1)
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
                                  selectbackground="#24553D", relief="flat", bd=0,
                                  font=("Consolas", 10), show=show)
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
        footer.pack(fill="x", pady=(12, 0))
        tk.Label(footer, text="SECURE LOCAL SESSION  //  REQUIRED FIELDS MARKED *",
                 bg=BG, fg=MUTED, font=("Consolas", 7)).pack(side="left", pady=8)
        tk.Button(footer, text="CANCEL", command=self.cancel, bg=PANEL_LIGHT, fg=WHITE,
                  activebackground="#26382E", activeforeground=WHITE, relief="flat",
                  font=("Consolas", 9, "bold"), padx=16, pady=8, cursor="hand2").pack(side="right", padx=(8, 0))
        tk.Button(footer, text="CONFIRM  ›", command=self.accept, bg=GREEN_DIM, fg=WHITE,
                  activebackground=GREEN, activeforeground=BG, relief="flat",
                  font=("Consolas", 9, "bold"), padx=16, pady=8, cursor="hand2").pack(side="right")
        self.dialog.bind("<Escape>", lambda _e: self.cancel())
        self.dialog.bind("<Control-Return>", lambda _e: self.accept())
        self.dialog.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.dialog.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.dialog.winfo_height()) // 2)
        self.dialog.geometry(f"+{x}+{y}")
        first = next((v[1] for k, v in self.widgets.items() if v[0] in ("text", "password", "number")), None)
        if first is not None:
            first.focus_set()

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
        self.dialog.destroy()

    def show_error(self, message):
        error = tk.Toplevel(self.dialog)
        error.title("LSH // VALIDATION")
        apply_window_icon(error)
        error.configure(bg=PANEL)
        error.transient(self.dialog)
        error.grab_set()
        tk.Label(error, text="INPUT REQUIRES ATTENTION", bg=PANEL, fg=YELLOW,
                 font=("Consolas", 10, "bold")).pack(anchor="w", padx=16, pady=(16, 8))
        tk.Label(error, text=message, bg=PANEL, fg=WHITE, font=("Consolas", 9),
                 wraplength=340, justify="left").pack(anchor="w", padx=16, pady=(0, 14))
        tk.Button(error, text="OK", command=error.destroy, bg=GREEN_DIM, fg=WHITE,
                  relief="flat", padx=20, pady=6).pack(anchor="e", padx=16, pady=(0, 14))
        error.geometry("380x150")
        error.wait_window()

    def cancel(self):
        self.result = None
        self.dialog.destroy()

    def show(self):
        self.parent.wait_window(self.dialog)
        return self.result


def themed_form(parent, title, subtitle, fields, width=720, height=620):
    return LSHForm(parent, title, subtitle, fields, width, height).show()


def themed_confirm(parent, title, message):
    dialog = tk.Toplevel(parent)
    dialog.title(f"LSH // {title}")
    apply_window_icon(dialog)
    dialog.configure(bg=BG)
    dialog.transient(parent)
    dialog.resizable(False, False)
    dialog.grab_set()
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
        dialog.destroy()
    tk.Button(buttons, text="CANCEL", command=lambda: finish(False), bg=PANEL_LIGHT, fg=WHITE,
              relief="flat", padx=16, pady=7).pack(side="right", padx=(8, 0))
    tk.Button(buttons, text="CONFIRM", command=lambda: finish(True), bg=GREEN_DIM, fg=WHITE,
              relief="flat", padx=16, pady=7).pack(side="right")
    dialog.protocol("WM_DELETE_WINDOW", lambda: finish(False))
    dialog.geometry("500x220")
    dialog.wait_window()
    return result["value"]


def themed_notice(parent, title, message, warning=False):
    dialog = tk.Toplevel(parent)
    dialog.title(f"LSH // {title}")
    apply_window_icon(dialog)
    dialog.configure(bg=BG)
    dialog.transient(parent)
    dialog.grab_set()
    panel = tk.Frame(dialog, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1, padx=18, pady=16)
    panel.pack(fill="both", expand=True, padx=14, pady=14)
    tk.Label(panel, text=title.upper(), bg=PANEL, fg=YELLOW if warning else CYAN,
             font=("Consolas", 10, "bold")).pack(anchor="w", pady=(0, 8))
    tk.Label(panel, text=message, bg=PANEL, fg=WHITE, font=("Consolas", 9),
             wraplength=390, justify="left").pack(anchor="w", fill="x", pady=(0, 14))
    tk.Button(panel, text="OK", command=dialog.destroy, bg=GREEN_DIM, fg=WHITE,
              relief="flat", padx=20, pady=7).pack(anchor="e")
    dialog.geometry("440x190")
    dialog.wait_window()


# ============================================================
# MAIN APPLICATION
# ============================================================

class LSHApplication:

    def __init__(self, root):
        self.root = root
        self.root.title(f"{APP_NAME} // OPERATIONS TERMINAL")
        self.root.geometry("1050x720")
        self.root.minsize(760, 520)
        self.root.configure(bg=BG)

        self.is_typing = False
        self.animation_id = None
        self.pending_text = ""
        self.pending_tags = []
        self.pending_index = 0
        self.db = get_database()
        self.db.import_lore(LORE_DIR)
        self.current_user = None

        self.setup_fonts()
        self.build_interface()

        self.root.protocol("WM_DELETE_WINDOW", self.close_application)
        self.root.after(350, self.boot_sequence)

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
        self.create_status_card(
            dashboard, "STORAGE", "57.2%", CYAN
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
            text=f"@{user.get('username', 'unknown')}  //  {rank}  //  {division}  //  {role}",
            fg=CYAN,
        )
        self.clearance_level_label.configure(text=f"L{clearance}", fg=GREEN if clearance >= 4 else CYAN)
        self.clearance_name_label.configure(text=clearance_name, fg=WHITE)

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

        tk.Label(
            card,
            text=value,
            font=("Consolas", 11, "bold"),
            bg=PANEL,
            fg=color,
        ).pack(
            anchor="w",
            padx=10,
            pady=(0, 10),
        )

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
            self.db.audit(None, "ACCESS_DENIED", "document", doc["id"],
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
        self.db.audit(user["id"], "LOGIN", "user", user["id"], "successful login")
        self.write(f"[SECURITY] Authenticated: {user['display_name']} // {user['role']}\n", "success")
        self.write(f"[SECURITY] Rank: {user['rank']} | Division: {user['division'] or 'UNASSIGNED'} | Clearance: {user['clearance']}\n", "info")

    def list_documents_command(self, argument=""):
        if not self.require_login():
            return
        dtype = argument.strip().upper() if argument.strip() else None
        if dtype and dtype not in DOC_TYPES:
            self.write("[WARNING] LIST accepts GENERAL, PERSONNEL, EXPERIMENT, MISSION, or REPORT.\n", "warning")
            return
        rows = self.db.list_documents(self.current_user, doc_type=dtype)
        if not rows:
            self.write("[INFO] No accessible documents found.\n", "info")
            return
        self.write("\nACCESSIBLE DOCUMENTS\n", "heading")
        for row in rows:
            self.write(f"  #{row['id']:04d}  [{row['doc_type']}] {row['title']} // {row['division']} // L{row['clearance']}\n", "lore")
        self.write(f"\n{len(rows)} document(s).\n", "info")

    def search_documents_command(self, query):
        if not self.require_login():
            return
        if not query:
            self.write("[WARNING] Usage: SEARCH <text>\n", "warning")
            return
        rows = self.db.list_documents(self.current_user, query=query)
        if not rows:
            self.write("[INFO] No accessible matches.\n", "info")
            return
        self.write("\nSEARCH RESULTS\n", "heading")
        for row in rows:
            self.write(f"  #{row['id']:04d}  [{row['doc_type']}] {row['title']} // {row['division']} // L{row['clearance']}\n", "lore")

    def ask_multiline(self, title, prompt, initialvalue=""):
        """A small multiline editor for long lore bodies."""
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        apply_window_icon(dialog)
        dialog.configure(bg=PANEL)
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("640x430")
        dialog.minsize(480, 300)
        tk.Label(dialog, text=prompt, bg=PANEL, fg=CYAN,
                 font=("Consolas", 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(12, 6))
        editor = ScrolledText(dialog, bg=BG, fg=WHITE, insertbackground=GREEN,
                              font=("Consolas", 10), wrap="word", undo=True)
        editor.pack(fill="both", expand=True, padx=12, pady=6)
        if initialvalue:
            editor.insert("1.0", initialvalue)
        result = {"value": None}
        buttons = tk.Frame(dialog, bg=PANEL)
        buttons.pack(fill="x", padx=12, pady=(6, 12))
        def accept():
            result["value"] = editor.get("1.0", "end-1c")
            dialog.destroy()
        def cancel():
            dialog.destroy()
        tk.Button(buttons, text="CANCEL", command=cancel, bg=PANEL_LIGHT, fg=WHITE,
                  activebackground=GREEN_DIM, relief="flat", padx=12).pack(side="right", padx=(6, 0))
        tk.Button(buttons, text="SAVE", command=accept, bg=GREEN_DIM, fg=WHITE,
                  activebackground=GREEN, relief="flat", padx=12).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        self.root.wait_window(dialog)
        return result["value"]

    def add_document_command(self, argument):
        if not self.require_login():
            return
        if self.current_user["role"] != "ADMIN":
            self.write("[SECURITY] Administrator privileges required to create documents.\n", "error")
            return
        dtype = argument.strip().upper() or "GENERAL"
        if dtype not in DOC_TYPES:
            self.write("[WARNING] Usage: ADD <GENERAL|PERSONNEL|EXPERIMENT|MISSION|REPORT>\n", "warning")
            return

        default_division = "CONQUISTA" if dtype == "PERSONNEL" else "GENERAL"
        fields = [
            {"key": "title", "label": "Document title *", "required": True, "span": 2},
            {"key": "division", "label": "Division *", "type": "choice",
             "options": list(DIVISIONS) if dtype == "PERSONNEL" else ["CONQUISTA", "PESQUISA", "RECONHECIMENTO", "GENERAL"],
             "default": default_division, "required": True},
            {"key": "clearance", "label": "Clearance level *", "type": "choice",
             "options": ["1 - STANDARD", "2 - RESTRICTED", "3 - CONFIDENTIAL", "4 - CLASSIFIED", "5 - TOP SECRET"],
             "default": "2 - RESTRICTED", "required": True},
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
        values = themed_form(self.root, "Edit Archive Record",
                             f"Document #{doc['id']:04d} // Previous versions are retained automatically.", [
            {"key": "title", "label": "Document title *", "default": doc["title"], "required": True, "span": 2},
            {"key": "body", "label": "Document body *", "type": "multiline", "default": doc["body"], "height": 15, "span": 2, "required": True},
        ], width=790, height=700)
        if not values:
            return
        try:
            self.db.edit_document(doc["id"], values["title"].strip(), values["body"], self.current_user["id"])
            self.write(f"[SUCCESS] Document #{doc['id']} updated. Previous version retained in history.\n", "success")
        except Exception as exc:
            self.write(f"[ERROR] Edit failed: {exc}\n", "error")

    def delete_document_command(self, argument):
        if not self.require_login():
            return
        if self.current_user["role"] != "ADMIN":
            self.write("[SECURITY] Administrator privileges required to delete documents.\n", "error")
            return
        if not argument.isdigit():
            self.write("[WARNING] Usage: DELETE <document ID>\n", "warning")
            return
        doc = self.db.get_document(int(argument))
        if not doc:
            self.write("[WARNING] Document not found.\n", "warning")
            return
        if not themed_confirm(self.root, "Confirm Archive Deletion",
                              f"Archive #{doc['id']} — {doc['title']} will be hidden from normal listings, not permanently erased. Continue?"):
            return
        self.db.delete_document(doc["id"], self.current_user["id"])
        self.write(f"[SUCCESS] Document #{doc['id']} moved to deleted archive state.\n", "success")

    def create_user_command(self):
        if not self.require_login():
            return
        if self.current_user["role"] != "ADMIN":
            self.write("[SECURITY] Administrator privileges required.\n", "error")
            return
        values = themed_form(self.root, "Create Operator Account",
                             "Provision a new account. Clearance and rank are independent permissions.", [
            {"key": "username", "label": "Username *", "required": True},
            {"key": "display", "label": "Display name *", "required": True},
            {"key": "password", "label": "Initial password (10+ characters) *", "type": "password", "required": True},
            {"key": "division", "label": "Division", "type": "choice", "options": ["UNASSIGNED", *DIVISIONS], "default": "UNASSIGNED"},
            {"key": "rank", "label": "Rank *", "type": "choice", "options": list(RANKS), "default": "RECRUTA", "required": True},
            {"key": "clearance", "label": "Clearance level *", "type": "choice", "options": ["1 - STANDARD", "2 - RESTRICTED", "3 - CONFIDENTIAL", "4 - CLASSIFIED", "5 - TOP SECRET"], "default": "1 - STANDARD", "required": True},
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
                                      self.current_user["id"])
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
                "  LIST [TYPE]                  List accessible documents\n"
                "  SEARCH <text>                Search accessible documents\n"
                "  READ <ID|title|filename>     Open an archive\n"
                "  ADD <TYPE>                   Create a document (admin)\n"
                "  EDIT <ID>                    Edit a document (admin)\n"
                "  DELETE <ID>                  Soft-delete a document (admin)\n"
                "  HISTORY <ID>                 Show edit history\n"
                "  USERS                        List accounts (admin)\n"
                "  USER ADD                     Create an account (admin)\n"
                "  CLEAR                        Clear the display\n"
                "  EXIT                         Close the application\n\n"
                "TYPES: GENERAL, PERSONNEL, EXPERIMENT, MISSION, REPORT\n",
                "info",
            )
        elif action == "STATUS":
            self.write(
                f"\nDATABANK STATUS\n  Divisions:        {len(DIVISIONS)}\n"
                f"  Storage:          LOCAL SQLITE\n  Navigation:       ONLINE\n"
                f"  Session:          {self.current_user['username'] if self.current_user else 'LOCKED'}\n"
                f"  Database:         {get_data_dir() / 'lsh_databank.sqlite3'}\n\n",
                "success",
            )
        elif action == "LOGIN":
            self.login()
        elif action == "LOGOUT":
            if self.current_user:
                self.db.audit(self.current_user["id"], "LOGOUT", "user", self.current_user["id"], "session ended")
            self.current_user = None
            self.update_session_display()
            self.write("[SECURITY] Session locked.\n", "success")
        elif action == "WHOAMI":
            if self.current_user:
                u = self.current_user
                self.write(f"\nUSER: {u['username']} // {u['display_name']}\nRANK: {u['rank']}\nDIVISION: {u['division'] or 'UNASSIGNED'}\nCLEARANCE: {u['clearance']} ({CLEARANCES[u['clearance']]})\nROLE: {u['role']}\n\n", "info")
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
                    self.write(f"  #{user['id']:04d} {user['username']} // {user['rank']} // {user['division'] or 'UNASSIGNED'} // L{user['clearance']} // {user['role']} // {'ACTIVE' if user['active'] else 'DISABLED'}\n", "lore")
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
                                     rank="SUPERINTENDENTE", division=None, clearance=5, role="ADMIN")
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

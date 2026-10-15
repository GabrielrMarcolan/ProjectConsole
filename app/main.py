
import sys
import tkinter as tk
from pathlib import Path
from tkinter import font
from tkinter.scrolledtext import ScrolledText
from tkinter import simpledialog, messagebox
import ctypes
import os

APP_NAME = "LSH DATA BANK"
BUILD = "8.2.0"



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
        username = simpledialog.askstring("LSH Authentication", "Username:", parent=self.root)
        if not username:
            self.write("[SYSTEM] Login cancelled.\n", "warning")
            return
        password = simpledialog.askstring("LSH Authentication", "Password:", show="*", parent=self.root)
        if password is None:
            self.write("[SYSTEM] Login cancelled.\n", "warning")
            return
        user = self.db.authenticate(username, password)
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
        title = simpledialog.askstring("New document", "Document title:", parent=self.root)
        if not title:
            return
        default_division = "CONQUISTA" if dtype == "PERSONNEL" else "GENERAL"
        division = simpledialog.askstring("New document", "Division (CONQUISTA, PESQUISA, RECONHECIMENTO, GENERAL):", initialvalue=default_division, parent=self.root)
        if not division:
            return
        division = division.strip().upper()
        if dtype == "PERSONNEL" and division not in DIVISIONS:
            self.write("[WARNING] New personnel must be assigned to CONQUISTA, PESQUISA, or RECONHECIMENTO. GENERAL is only for legacy imports.\n", "warning")
            return
        clearance = simpledialog.askinteger("New document", "Clearance level (1–5):", initialvalue=2, minvalue=1, maxvalue=5, parent=self.root)
        if clearance is None:
            return
        body = self.ask_multiline("New document", "Document body (plain text):")
        if body is None:
            return
        try:
            did = self.db.create_document(title, dtype, division, clearance, body, self.current_user["id"])
        except Exception as exc:
            self.write(f"[ERROR] Could not create document: {exc}\n", "error")
            return
        if dtype == "PERSONNEL":
            code = simpledialog.askstring("Personnel record", "Personnel code (e.g. G-095):", parent=self.root)
            name = simpledialog.askstring("Personnel record", "Full name:", initialvalue=title, parent=self.root)
            rank = simpledialog.askstring("Personnel record", "Rank:", initialvalue="RECRUTA", parent=self.root)
            ability = simpledialog.askstring("Personnel record", "Ability:", parent=self.root)
            if code and name and rank:
                try:
                    self.db.add_personnel(did, code, name, division, rank.strip().upper(), ability or "", self.current_user["id"])
                except Exception as exc:
                    self.write(f"[WARNING] Document saved, but personnel fields need correction: {exc}\n", "warning")
        elif dtype == "EXPERIMENT":
            project = simpledialog.askstring("Experiment record", "Project / experiment name:", initialvalue=title, parent=self.root)
            report_no = simpledialog.askstring("Experiment record", "Report number (optional):", parent=self.root)
            subject = simpledialog.askstring("Experiment record", "Subject (optional):", parent=self.root)
            ability = simpledialog.askstring("Experiment record", "Ability classification (optional):", parent=self.root)
            status = simpledialog.askstring("Experiment record", "Status:", initialvalue="PLANNED", parent=self.root)
            if project and status:
                try:
                    self.db.add_experiment(did, project, report_no or "", subject or "", ability or "", status.strip().upper(), self.current_user["id"])
                except Exception as exc:
                    self.write(f"[WARNING] Document saved, but experiment fields need correction: {exc}\n", "warning")
        elif dtype == "MISSION":
            mission_code = simpledialog.askstring("Mission record", "Mission code:", parent=self.root)
            status = simpledialog.askstring("Mission record", "Status:", initialvalue="PLANNED", parent=self.root)
            allocation = simpledialog.askinteger("Mission record", "Requisition-credit allocation:", initialvalue=0, minvalue=0, parent=self.root)
            if mission_code and status and allocation is not None:
                try:
                    self.db.add_mission(did, mission_code, status.strip().upper(), allocation, self.current_user["id"])
                except Exception as exc:
                    self.write(f"[WARNING] Document saved, but mission fields need correction: {exc}\n", "warning")
        elif dtype == "REPORT":
            report_no = simpledialog.askstring("Report record", "Report number:", parent=self.root)
            operator = simpledialog.askstring("Report record", "Operator:", initialvalue=self.current_user["display_name"], parent=self.root)
            subject = simpledialog.askstring("Report record", "Subject (optional):", parent=self.root)
            status = simpledialog.askstring("Report record", "Status:", initialvalue="DRAFT", parent=self.root)
            if report_no and operator and status:
                try:
                    self.db.add_report(did, report_no, operator, subject or "", status.strip().upper(), self.current_user["id"])
                except Exception as exc:
                    self.write(f"[WARNING] Document saved, but report fields need correction: {exc}\n", "warning")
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
        title = simpledialog.askstring("Edit document", "Title:", initialvalue=doc["title"], parent=self.root)
        if not title:
            return
        body = self.ask_multiline("Edit document", "Replace document body:", initialvalue=doc["body"])
        if body is None:
            return
        try:
            self.db.edit_document(doc["id"], title, body, self.current_user["id"])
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
        if not messagebox.askyesno("Confirm archive deletion", f"Archive #{doc['id']} — {doc['title']} will be hidden, not permanently erased. Continue?", parent=self.root):
            return
        self.db.delete_document(doc["id"], self.current_user["id"])
        self.write(f"[SUCCESS] Document #{doc['id']} moved to deleted archive state.\n", "success")

    def create_user_command(self):
        if not self.require_login():
            return
        if self.current_user["role"] != "ADMIN":
            self.write("[SECURITY] Administrator privileges required.\n", "error")
            return
        username = simpledialog.askstring("Create user", "Username:", parent=self.root)
        if not username:
            return
        display = simpledialog.askstring("Create user", "Display name:", initialvalue=username, parent=self.root)
        if not display:
            return
        password = simpledialog.askstring("Create user", "Initial password (10+ characters):", show="*", parent=self.root)
        if password is None:
            return
        division = simpledialog.askstring("Create user", "Division (CONQUISTA, PESQUISA, RECONHECIMENTO; blank = unassigned):", parent=self.root)
        if division is None:
            return
        division = division.strip().upper() or None
        rank = simpledialog.askstring("Create user", "Rank:", initialvalue="RECRUTA", parent=self.root)
        if not rank:
            return
        clearance = simpledialog.askinteger("Create user", "Clearance (1–5):", initialvalue=1, minvalue=1, maxvalue=5, parent=self.root)
        if clearance is None:
            return
        role = simpledialog.askstring("Create user", "Role (AGENT or ADMIN):", initialvalue="AGENT", parent=self.root)
        if not role:
            return
        try:
            uid = self.db.create_user(username, display, password, rank.strip().upper(), division,
                                      clearance, role.strip().upper(), self.current_user["id"])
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

    if getattr(sys, "frozen", False):
        # When running as a PyInstaller executable
        icon_path = Path(sys._MEIPASS) / "icon.ico"
    else:
        # When running main.py directly from the app folder
        icon_path = Path(__file__).resolve().parent.parent / "icon.ico"

    if icon_path.is_file():
        try:
            root.iconbitmap(str(icon_path))
        except tk.TclError:
            pass

    database = get_database()
    database.import_lore(LORE_DIR)
    if database.user_count() == 0:
        messagebox.showinfo(
            "Initial administrator setup",
            "This is the first launch. Create the initial administrator account.\n"
            "The password must contain at least 10 characters.\n"
            "If a field is invalid, setup will let you try again.",
            parent=root,
        )
        while database.user_count() == 0:
            username = simpledialog.askstring("Initial administrator", "Administrator username:", parent=root)
            if username is None:
                root.destroy()
                return
            display = simpledialog.askstring("Initial administrator", "Display name:", initialvalue=username or "", parent=root)
            if display is None:
                root.destroy()
                return
            password = simpledialog.askstring("Initial administrator", "Password (at least 10 characters):", show="*", parent=root)
            if password is None:
                root.destroy()
                return
            confirm = simpledialog.askstring("Initial administrator", "Confirm password:", show="*", parent=root)
            if confirm is None:
                root.destroy()
                return

            if not username.strip() or not display.strip():
                messagebox.showerror("Invalid account", "Username and display name cannot be blank. Please try again.", parent=root)
                continue
            if len(password) < 10:
                messagebox.showerror("Password too short", "Choose a password with at least 10 characters. Your account has not been created; please try again.", parent=root)
                continue
            if password != confirm:
                messagebox.showerror("Passwords do not match", "The two passwords are different. Please try again.", parent=root)
                continue
            try:
                database.create_user(username, display, password, rank="SUPERINTENDENTE",
                                     division=None, clearance=5, role="ADMIN")
            except Exception as exc:
                messagebox.showerror("Setup failed", f"Could not create administrator: {exc}\nPlease try again.", parent=root)
                continue

    LSHApplication(root)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

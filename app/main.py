
import sys
import tkinter as tk
from pathlib import Path
from tkinter import font
from tkinter.scrolledtext import ScrolledText
import ctypes

APP_NAME = "LSH DATA BANK"
BUILD = "7.3.1"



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

        tk.Label(
            archive_header,
            text="  CLASSIFIED ARCHIVE VIEWER",
            font=self.font_small,
            bg=PANEL_LIGHT,
            fg=CYAN,
            anchor="w",
            pady=10,
        ).pack(
            side="left",
            fill="x",
            expand=True,
        )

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
                "[SYSTEM] Security clearance: LEVEL 01",
                "success",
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

    def read_lore(self, filename):
        if not filename:
            self.write(
                "[WARNING] Usage: READ <filename>\n",
                "warning",
            )
            return

        # Add the extension when omitted.
        if not filename.lower().endswith(".txt"):
            filename += ".txt"

        # Only allow a filename, not a path.
        if (
            Path(filename).name != filename
            or filename in {".", ".."}
        ):
            self.write(
                "[ERROR] Invalid archive identifier.\n",
                "error",
            )
            return

        path = LORE_DIR / filename

        if (
            path.suffix.lower() != ".txt"
            or not path.is_file()
        ):
            self.write(
                "[WARNING] Archive not found or access denied.\n",
                "warning",
            )
            return

        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            self.write(
                f"[ERROR] Failed to read archive: {error}\n",
                "error",
            )
            return

        archive_name = path.stem.replace("_", " ").upper()

        self.clear_output()
        self.archive_status.configure(text="ACCESS GRANTED")

        self.write("LSH DATA BANK\n", "system")
        self.write(
            "PESQUISA DIVISION // CLASSIFIED ARCHIVE\n\n",
            "info",
        )

        self.write("=" * 58 + "\n", "metadata")
        self.write(archive_name + "\n", "heading")
        self.write("=" * 58 + "\n\n", "metadata")

        self.write(
            f"ARCHIVE FILE: {path.stem}\n",
            "metadata",
        )

        self.write(
            "SECURITY: LEVEL 01 // RESTRICTED\n\n",
            "warning",
        )

        self.start_typewriter(content)

    # --------------------------------------------------------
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
                "  HELP              Show available commands\n"
                "  STATUS            Display system status\n"
                "  READ/OPEN < ? >   Open a lore archive\n"
                "  CLEAR             Clear the display\n"
                "  EXIT              Close the application\n\n",
                "info",
            )

        elif action == "STATUS":
            self.write(
                "\nDATABANK STATUS\n"
                "  Divisions:        NOMINAL\n"
                "  Storage:          57.2%\n"
                "  Navigation:       ONLINE\n"
                "  External signal:  NO CONTACT\n\n",
                "success",
            )

        elif action in ("READ", "OPEN"):
            self.read_lore(argument)

        elif action == "CLEAR":
            self.stop_typewriter()
            self.clear_output()
            self.archive_status.configure(text="SYSTEM LOG")
            self.command_entry.configure(state="normal")
            self.command_entry.focus_set()

        elif action == "EXIT":
            self.write(
                "[SYSTEM] Disconnecting from LSH...\n",
                "warning",
            )
            self.root.after(500, self.close_application)

        else:
            self.write(
                "[WARNING] Unknown command. Type HELP.\n",
                "warning",
            )

        return "break"

    # --------------------------------------------------------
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

    root.iconbitmap(str(icon_path))

    LSHApplication(root)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

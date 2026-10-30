"""Interactive plot map and tabletop operation controls."""
from __future__ import annotations

import math
import sys
import time
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from PIL import Image, ImageTk

if __package__:
    from .discord_webhooks import send_webhook
else:
    from discord_webhooks import send_webhook

if __package__:
    from .operations import (
        OWNERS,
        RISKS,
        SETTING_LABELS,
        OperationService,
        point_in_polygon,
    )
else:
    from operations import (
        OWNERS,
        RISKS,
        SETTING_LABELS,
        OperationService,
        point_in_polygon,
    )

BACKGROUND = "#070B09"
PANEL = "#0D1511"
PANEL_LIGHT = "#111E17"
TEXT = "#D9E7DE"
MUTED = "#779587"
GREEN = "#54F5A1"
GREEN_DIM = "#2D9B69"
CYAN = "#54DDF5"
YELLOW = "#F0CA70"
<<<<<<< HEAD
MAP_REFRESH_INTERVAL_MS = 30_000  # Reduce repeated remote database reads for distant clients.
=======
MAP_REFRESH_INTERVAL_MS = 10_000  # Avoid expensive full-map redraws every few seconds.
>>>>>>> 3a29af469b198e76813c9fb68860059f2e94e3d2
OWNER_COLORS = {
    "NEUTRAL": "#E8D942",
    "LSH": "#35E3A3",
    "ENEMY": "#F04C4C",
    "GOVERNMENT": "#A66EF0",
}
OWNER_LABELS = {
    "NEUTRAL": "Unconquered",
    "LSH": "LSH",
    "ENEMY": "Enemy",
    "GOVERNMENT": "Government",
}


class LSHScrollbar(tk.Canvas):
    """Compact LSH-themed vertical scrollbar for Windows custom dialogs."""
    def __init__(self, parent, command, **kwargs):
        super().__init__(parent, width=12, highlightthickness=0, bd=0,
                         bg=BACKGROUND, **kwargs)
        self.command = command
        self.first, self.last = 0.0, 1.0
        self.drag_y = None
        self.thumb_top, self.thumb_bottom = 0, 1
        self.bind("<Configure>", self._draw)
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", lambda _e: setattr(self, "drag_y", None))

    def set(self, first, last):
        self.first, self.last = float(first), float(last)
        self._draw()

    def _draw(self, _event=None):
        self.delete("all")
        height = max(1, self.winfo_height())
        self.create_rectangle(3, 0, 9, height, fill=PANEL, outline="")
        span = max(0.08, self.last - self.first)
        self.thumb_top = int(self.first * height)
        self.thumb_bottom = min(height, max(self.thumb_top + 22, int((self.first + span) * height)))
        self.create_rectangle(2, self.thumb_top, 10, self.thumb_bottom,
                              fill=GREEN_DIM, outline=GREEN_DIM, tags=("thumb",))

    def _press(self, event):
        if self.thumb_top <= event.y <= self.thumb_bottom:
            self.drag_y = event.y
        else:
            fraction = max(0.0, min(1.0, event.y / max(1, self.winfo_height())))
            self.command("moveto", fraction)
            self.drag_y = event.y

    def _drag(self, event):
        if self.drag_y is None:
            return
        delta = event.y - self.drag_y
        self.drag_y = event.y
        self.command("moveto", max(0.0, min(1.0, self.first + delta / max(1, self.winfo_height()))))


class MapWindow:
    def __init__(self, parent, database, user, admin_map=False, chrome=None):
        self.parent = parent
        self.chrome = chrome
        self.user = dict(user)
        self.admin = str(self.user.get("role", "")).upper() in ("ADMIN", "MOON")
        self.admin_map = bool(admin_map)
        if self.admin_map and not self.admin:
            raise PermissionError("Administrator privileges are required.")
        self.service = OperationService(database)
        self.selected_plot = None
        self.drawing = False
        self.editing_boundary = False
        self.dragging_vertex = None
        self.draw_points = []
        self.drawing_plot_id = None
        self.plot_items = {}
        self.zoom_scale = 1.0
        self._image_cache = {}
        self._pan_start = None
        self._scaled_image = None
        self.map_offset_x = 0
        self.map_offset_y = 0
        self.npc_var = None
        self.npc_menu = None
        self.npc_ids = {}
        self.start_operation_button = None
        self.request_join_button = None
        self.manual_recon_button = None
        self._starting_operation = False

        self.window = tk.Toplevel(parent)
        self.window.title(
            "LSH // ADMIN MAP (WIP)" if self.admin_map else "LSH // OPERATIONS (WIP)"
        )
        self.window.configure(bg=BACKGROUND)
        if self.chrome:
            self.chrome(
                self.window,
                "ADMINISTRATOR MAP" if self.admin_map else "OPERATIONS MAP",
                resizable=True,
            )
        width = max(760, min(1280, parent.winfo_screenwidth() - 60))
        height = max(540, min(850, parent.winfo_screenheight() - 90))
        x = max(0, (parent.winfo_screenwidth() - width) // 2)
        y = max(0, (parent.winfo_screenheight() - height) // 2)
        self.window.geometry(f"{width}x{height}+{x}+{y}")
        self.window.minsize(min(760, width), min(540, height))
        self.window.transient(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)

        self._build()
        self.refresh()
        try: self.service.mark_online(self.user["id"])
        except Exception: pass
        self.window.after(30000, self._presence_heartbeat)
        self.window.after(MAP_REFRESH_INTERVAL_MS, self._refresh_periodically)

    @classmethod
    def open_messages(cls, parent, database, user, chrome=None):
        window = cls.__new__(cls)
        window.parent = parent
        window.window = parent
        window.user = dict(user)
        window.admin = str(window.user.get("role", "")).upper() in ("ADMIN", "MOON")
        window.admin_map = False
        window.chrome = chrome
        window.service = OperationService(database)
        window._social_dialog = None
        window._active_conversation_id = None
        window.conversation_rows = None
        window.message_canvas = None
        window.message_rows = None
        window.message_entry = None
        window.open_social_hub()
        return window._social_dialog

    def _option_menu(self, parent, variable, *values):
        menu = tk.OptionMenu(parent, variable, *values)
        menu.configure(bg=PANEL_LIGHT, fg=TEXT, activebackground=PANEL_LIGHT,
                       activeforeground=GREEN, relief="flat", bd=0,
                       highlightthickness=1, highlightbackground=GREEN_DIM,
                       font=("Consolas", 9), anchor="w")
        menu["menu"].configure(bg=PANEL, fg=TEXT, activebackground=GREEN_DIM,
                               activeforeground=GREEN, relief="flat",
                               font=("Consolas", 9), bd=0)
        return menu

    def _button(self, parent, label, command, color=GREEN):
        return tk.Button(
            parent,
            text=label,
            command=command,
            bg=PANEL_LIGHT,
            fg=color,
            activebackground=PANEL_LIGHT,
            activeforeground=TEXT,
            relief="flat",
            font=("Consolas", 9, "bold"),
            padx=9,
            pady=7,
            cursor="hand2",
        )

    def _build(self):
        header = tk.Frame(self.window, bg=PANEL, padx=12, pady=9)
        header.pack(fill="x", padx=10, pady=(10, 6))
        tk.Label(
            header,
            text="LSH // ADMIN MAP // WIP" if self.admin_map else "LSH // OPERATIONS MAP // WIP",
            bg=PANEL, fg=GREEN,
            font=("Consolas", 14, "bold"),
        ).pack(side="left")
        self.operation_label = tk.Label(
            header, text="NO ACTIVE OPERATION", bg=PANEL, fg=YELLOW,
            font=("Consolas", 9, "bold"),
        )
        self.operation_label.pack(side="right")

        toolbar = tk.Frame(self.window, bg=BACKGROUND)
        toolbar.pack(fill="x", padx=10, pady=(0, 6))
        toolbar_grid = tk.Frame(toolbar, bg=BACKGROUND)
        toolbar_grid.pack(fill="x")
        toolbar_buttons = [("CENTER MAP", self.center_map, CYAN)]
        if self.admin_map:
            if self.admin:
                toolbar_buttons.extend([
                    ("DRAW PLOT", self.begin_drawing, GREEN),
                    ("STARTER POLYGON", self.make_starter_polygon, CYAN),
                    ("SAVE PLOT", self.save_plot, GREEN),
                    ("CANCEL EDIT", self.cancel_drawing, YELLOW),
                    ("VIEW GOV PLACEMENTS", self.government_intervention, "#C69AFF"),
                    ("ECONOMY / ARSENAL", self.manage_economy_arsenal, GREEN),
                    ("NPC POINTS", self.edit_npc_points, CYAN),
                    ("POINT SETTINGS", self.edit_settings, CYAN),
                ])
        else:
            toolbar_buttons.extend([
                ("OPERATION HISTORY", self.list_operations, CYAN),
                ("REQUEST TO JOIN", self.request_operation, CYAN),
                ("LEAVE OPERATION", self.leave_operation, YELLOW),
                ("MESSAGES / SQUADS", self.open_social_hub, GREEN),
                ("MY RESOURCES / LOADOUT", self.open_player_economy, CYAN),
            ])
            if self.admin:
                toolbar_buttons.extend([
                    ("START OPERATION", self.start_operation, CYAN),
                    ("CLOSE OPERATION", self.close_operation, YELLOW),
                    ("ADMIN MAP", self.open_admin_map, CYAN),
                    ("JOIN REQUESTS", self.review_operation_requests, YELLOW),
                ])
        toolbar_columns = 4
        for column in range(toolbar_columns):
            toolbar_grid.columnconfigure(column, weight=1, uniform="toolbar")
        for index, (label, command, color) in enumerate(toolbar_buttons):
            button = self._button(toolbar_grid, label, command, color)
            button.grid(row=index // toolbar_columns, column=index % toolbar_columns,
                        sticky="ew", padx=3, pady=2)
            if label == "START OPERATION":
                self.start_operation_button = button
            if label == "REQUEST TO JOIN":
                self.request_join_button = button

        body = tk.Frame(self.window, bg=BACKGROUND)
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)

        map_frame = tk.Frame(body, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1)
        map_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.canvas = tk.Canvas(
            map_frame, bg=PANEL, highlightthickness=0, xscrollincrement=30,
            yscrollincrement=30,
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        map_frame.rowconfigure(0, weight=1)
        map_frame.columnconfigure(0, weight=1)

        if getattr(sys, "frozen", False):
            image_path = Path(sys._MEIPASS) / "app" / "img" / "example_map.png"
        else:
            image_path = Path(__file__).resolve().parent.parent / "img" / "example_map.png"
        try:
            self.map_source = Image.open(image_path).convert("RGBA")
        except (tk.TclError, OSError) as exc:
            raise RuntimeError(f"Could not load map image '{image_path}': {exc}") from exc
        self.zoom_scale = min(
            1.0,
            min(1000, self.map_source.width) / self.map_source.width,
            min(690, self.map_source.height) / self.map_source.height,
        )
        self.canvas.configure(
            width=min(1000, self.map_source.width),
            height=min(690, self.map_source.height),
            scrollregion=(0, 0, self.map_source.width, self.map_source.height),
        )
        self._render_map()
        self.canvas.bind("<Button-1>", self.on_map_click)
        self.canvas.bind("<Double-Button-1>", self.delete_polygon_vertex)
        self.canvas.bind("<B1-Motion>", self.on_map_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_map_release)
        self.canvas.bind("<MouseWheel>", self.on_mouse_wheel)
        self.canvas.bind("<Button-4>", lambda event: self.zoom_at(event, 1))
        self.canvas.bind("<Button-5>", lambda event: self.zoom_at(event, -1))
        self.canvas.bind("<ButtonPress-2>", self._pan_start_event)
        self.canvas.bind("<B2-Motion>", self._pan_motion_event)
        self.canvas.bind("<ButtonPress-3>", self._right_press_event)
        self.canvas.bind("<B3-Motion>", self._right_motion_event)
        self.canvas.bind("<Double-Button-3>", self._delete_plot_by_double_right_click)

        side_shell = tk.Frame(body, bg=PANEL, width=282)
        side_shell.grid(row=0, column=1, sticky="ns")
        side_shell.grid_propagate(False)
        side_canvas = tk.Canvas(side_shell, bg=PANEL, width=280, highlightthickness=0, bd=0)
        side_scrollbar = LSHScrollbar(side_shell, command=side_canvas.yview)
        side_canvas.configure(yscrollcommand=side_scrollbar.set)
        side_scrollbar.pack(side="right", fill="y")
        side_canvas.pack(side="left", fill="both", expand=True)
        side = tk.Frame(side_canvas, bg=PANEL, width=260, padx=12, pady=12)
        side_window = side_canvas.create_window((0, 0), window=side, anchor="nw", tags=("side-content",))
        side.bind("<Configure>", lambda _event: side_canvas.configure(scrollregion=side_canvas.bbox("all")))
        side_canvas.bind("<Configure>", lambda event: side_canvas.itemconfigure(side_window, width=event.width))
        tk.Label(side, text="SELECTED PLOT", bg=PANEL, fg=CYAN,
                 font=("Consolas", 10, "bold")).pack(anchor="w")
        self.plot_label = tk.Label(
            side, text="Select a plot to see its territory and intel.",
            bg=PANEL_LIGHT, fg=TEXT, justify="left", anchor="nw",
            wraplength=228, font=("Consolas", 9), padx=9, pady=9,
            highlightbackground="#294B39", highlightthickness=1,
        )
        self.plot_label.pack(fill="x", anchor="w", pady=(6, 10))

        if self.admin_map:
            self._button(side, "MISSION AUTHORING", self.create_bank_mission, CYAN).pack(fill="x", pady=3)
            self._button(side, "MISSION BANK", self.create_bank_mission, CYAN).pack(fill="x", pady=3)
            self._button(side, "EDIT BOUNDARY", self.edit_boundary, YELLOW).pack(fill="x", pady=3)
            self._button(side, "RENAME / COLOR", self.edit_plot_details, CYAN).pack(fill="x", pady=3)
            self._button(side, "MANUAL NEIGHBORS", self.edit_adjacency, CYAN).pack(fill="x", pady=3)
            owner_frame = tk.Frame(side, bg=PANEL)
            owner_frame.pack(fill="x", pady=(8, 3))
            self.owner_var = tk.StringVar(value="LSH")
            self._option_menu(owner_frame, self.owner_var, *OWNERS).pack(side="left", fill="x", expand=True)
            self._button(owner_frame, "SET OWNER", self.set_owner).pack(side="right", padx=(5, 0))

        if not self.admin_map:
            if self.admin:
                tk.Label(side, text="GM ACTING NPC", bg=PANEL, fg=YELLOW,
                         font=("Consolas", 9, "bold")).pack(anchor="w", pady=(8, 2))
                self.npc_var = tk.StringVar(value="")
                self.npc_menu = self._option_menu(side, self.npc_var, "")
                self.npc_menu.pack(fill="x", pady=(0, 4))
            tk.Label(side, text="MISSIONS", bg=PANEL, fg=CYAN,
                     font=("Consolas", 10, "bold")).pack(anchor="w", pady=(10, 3))
            self.missions_label = tk.Label(
                side, text="Mission briefings appear here when an operation is open.",
                bg=PANEL_LIGHT, fg=TEXT, justify="left", anchor="nw",
                wraplength=228, font=("Consolas", 9), padx=9, pady=9,
                highlightbackground="#294B39", highlightthickness=1,
            )
            self.missions_label.pack(fill="x", anchor="w")
            tk.Label(side, text="OPERATION ACTIONS", bg=PANEL, fg=CYAN,
                     font=("Consolas", 10, "bold")).pack(anchor="w", pady=(10, 4))
            self.action_buttons = []
            for label, command in (
                ("MANUAL RECON // MISSION (1 BP)", lambda: self.recon(True)),
                ("RECON // GOVERNMENT", lambda: self.recon_faction("GOVERNMENT")),
                ("RECON // ENEMY ORG", lambda: self.recon_faction("ENEMY")),
                ("COMPLETE MISSION", self.complete_selected_mission),
                ("CONQUER PLOT", lambda: self.territory_action("CONQUER")),
                ("DEFEND LSH PLOT", lambda: self.territory_action("DEFEND")),
                ("EXTRACT PLOT", self.extract_selected_plot),
            ):
                button = self._button(side, label, command)
                button.pack(fill="x", pady=2)
                self.action_buttons.append((label, button))
                if label == "MANUAL RECON // MISSION (1 BP)":
                    self.manual_recon_button = button
            self.recon_info_label = tk.Label(
                side,
                text="MANUAL: reveals one Mission Bank mission for 1 BP; selected plot is the recon location, not necessarily the mission plot.\nFACTION: Government or Enemy recon reveals that faction's plots for 1 BP. AUTO recon is free at operation start.",
                bg=PANEL, fg=MUTED, justify="left", anchor="nw", wraplength=228,
                font=("Consolas", 8), padx=2, pady=5,
            )
            self.recon_info_label.pack(fill="x", anchor="w", pady=(3, 7))
            tk.Label(side, text="POINT BALANCES", bg=PANEL, fg=CYAN,
                     font=("Consolas", 10, "bold")).pack(anchor="w", pady=(9, 3))
            self.points_label = tk.Label(side, text="", bg=PANEL, fg=TEXT,
                                         justify="left", anchor="nw", font=("Consolas", 8))
            self.points_label.pack(fill="x", anchor="w")
            self.history = tk.Listbox(
                side, bg=BACKGROUND, fg=TEXT, selectbackground=GREEN_DIM,
                relief="flat", height=5, font=("Consolas", 8), activestyle="none",
            )
            self.history.pack(fill="both", expand=True, pady=(5, 0))
        self.help_label = tk.Label(
            self.window,
            text="Wheel: zoom map / scroll panels  |  Yellow = neutral  |  Green = LSH  |  Red = Enemy / AUTO recon  |  Purple = Government  |  Blue = MANUAL recon",
            bg=BACKGROUND, fg=MUTED, font=("Consolas", 8), anchor="w",
        )
        self.help_label.pack(fill="x", padx=12, pady=(0, 8))

        # Bind scrolling to every widget in the side panel, not just its frame.
        # Tkinter mouse-wheel events do not bubble from labels/buttons to parents.
        def bind_side_wheel(widget):
            def wheel(event):
                if getattr(event, "num", None) == 4:
                    amount = -1
                elif getattr(event, "num", None) == 5:
                    amount = 1
                else:
                    delta = int(getattr(event, "delta", 0) or 0)
                    amount = -1 if delta > 0 else 1 if delta < 0 else 0
                    if abs(delta) >= 120:
                        amount *= max(1, abs(delta) // 120)
                if amount:
                    side_canvas.yview_scroll(amount, "units")
                return "break"
            widget.bind("<MouseWheel>", wheel, add="+")
            widget.bind("<Button-4>", wheel, add="+")
            widget.bind("<Button-5>", wheel, add="+")
            for child in widget.winfo_children():
                bind_side_wheel(child)

        bind_side_wheel(side)

    def _make_scaled_image(self):
        width = max(1, int(self.map_source.width * self.zoom_scale))
        height = max(1, int(self.map_source.height * self.zoom_scale))
        key = (width, height)
        self._scaled_image = self._image_cache.get(key)
        if self._scaled_image is None:
            resized = self.map_source.resize((width, height), Image.Resampling.BILINEAR)
            self._scaled_image = ImageTk.PhotoImage(resized, master=self.window)
            self._image_cache[key] = self._scaled_image
            while len(self._image_cache) > 4:
                self._image_cache.pop(next(iter(self._image_cache)))
        return self._scaled_image

    @staticmethod
    def _blend_color(foreground, background, opacity=0.30):
        """Blend hex colors so canvas polygons look translucent without stipple dots."""
        try:
            fg = tuple(int(foreground[i:i + 2], 16) for i in (1, 3, 5))
            bg = tuple(int(background[i:i + 2], 16) for i in (1, 3, 5))
            mixed = tuple(round(f * opacity + b * (1 - opacity)) for f, b in zip(fg, bg))
            return "#{:02X}{:02X}{:02X}".format(*mixed)
        except (TypeError, ValueError):
            return foreground

    def _render_map(self):
        scale = self.zoom_scale
        try:
            visual_signature = (
                round(scale, 5), self.canvas.winfo_width(), self.canvas.winfo_height(),
                int(self.selected_plot["id"]) if self.selected_plot else None,
                tuple((int(plot["id"]), str(plot.get("name", "")),
                       tuple(tuple(round(float(v), 3) for v in point) for point in plot.get("polygon", ())),
                       str(plot.get("owner", "NEUTRAL")), plot.get("custom_color"),
                       (plot.get("mission") or {}).get("revealed"),
                       (plot.get("mission") or {}).get("manual_ping"),
                       (plot.get("mission") or {}).get("system_recon"),
                       (plot.get("mission") or {}).get("relocation_risk"),
                       (plot.get("mission") or {}).get("title")) for plot in getattr(self, "plots", ())),
                bool(self.drawing), bool(self.editing_boundary),
                tuple(tuple(point) for point in self.draw_points),
            )
            if visual_signature == getattr(self, "_last_render_signature", None):
                return
            self._last_render_signature = visual_signature
        except (tk.TclError, TypeError, ValueError, KeyError):
            pass
        image = self._make_scaled_image()
        width, height = image.width(), image.height()
        viewport_width = max(1, self.canvas.winfo_width())
        viewport_height = max(1, self.canvas.winfo_height())
        self.map_offset_x = max(0, (viewport_width - width) // 2)
        self.map_offset_y = max(0, (viewport_height - height) // 2)
        self.canvas.delete("all")
        self.canvas.create_image(
            self.map_offset_x, self.map_offset_y, image=image, anchor="nw", tags=("map",)
        )
        self.canvas.configure(
            scrollregion=(0, 0, max(width + self.map_offset_x, viewport_width),
                          max(height + self.map_offset_y, viewport_height))
        )
        self.plot_items.clear()
        for plot in getattr(self, "plots", []):
            points = [
                coordinate * scale + (self.map_offset_x if axis % 2 == 0 else self.map_offset_y)
                for point in plot["polygon"] for axis, coordinate in enumerate(point)
            ]
            selected = bool(self.selected_plot and self.selected_plot["id"] == plot["id"])
            owner = str(plot.get("actual_owner") if self.admin_map else plot.get("owner", "NEUTRAL")).upper()
            # Faction ownership must remain immediately recognizable even when a plot
            # previously had a custom palette color. Selected plots use the pink highlight.
            base_color = OWNER_COLORS[owner] if owner in ("ENEMY", "GOVERNMENT") else (
                plot.get("custom_color") or OWNER_COLORS.get(owner, OWNER_COLORS["NEUTRAL"])
            )
            color = "#FF69B4" if selected else base_color
            mission = plot.get("mission")
            marker = (
                "  • [AUTO]" if mission and mission.get("system_recon")
                else "  • [MANUAL PING]" if mission and mission.get("manual_ping") and not mission.get("revealed")
                else "  • [MANUAL]" if mission and mission.get("revealed") and str(mission.get("intel_recon_type") or "").upper() == "MANUAL"
                else "  • [MISSION]" if mission and mission.get("revealed") else ""
            )
            item = self.canvas.create_polygon(
                *points, fill=color, stipple="", outline=color,
                width=0,
                tags=("plot",),
            )
            self.plot_items[item] = plot
            cx = (
                sum(point[0] for point in plot["polygon"]) / len(plot["polygon"]) * scale
                + self.map_offset_x
            )
            cy = (
                sum(point[1] for point in plot["polygon"]) / len(plot["polygon"]) * scale
                + self.map_offset_y
            )
            show_name = self.admin_map or plot["owner"] == "LSH"
            self.canvas.create_text(
                cx, cy, text=f"{plot['name']}{marker}" if show_name else "",
                fill=TEXT,
                font=("Consolas", max(7, int(9 * min(scale, 1.5))), "bold"),
                tags=("plot",),
            )
            if mission and (mission.get("revealed") or mission.get("system_recon") or mission.get("manual_ping")):
                self.canvas.create_oval(
                    cx - 6, cy - 6, cx + 6, cy + 6,
                    fill=("#ED4245" if mission.get("system_recon") else
                          "#3498DB" if mission.get("manual_ping") or str(mission.get("intel_level") or "").upper() == "MANUAL" else
                          {"LOW": GREEN, "MEDIUM": YELLOW, "HIGH": "#FF9D45", "EXTREME": "#FF4D5A"}.get(
                              mission.get("relocation_risk"), GREEN
                          )),
                    outline="#101010", tags=("plot",),
                )
        self._draw_draft()

    def _on_canvas_configure(self, event):
        size = (event.width, event.height)
        if getattr(self, "_last_canvas_size", None) != size:
            self._last_canvas_size = size
            self._render_map()

    def _draw_draft(self):
        self.canvas.delete("draft")
        scale = self.zoom_scale
        if not self.draw_points:
            return
        coords = [
            coordinate * scale + (self.map_offset_x if axis % 2 == 0 else self.map_offset_y)
            for point in self.draw_points for axis, coordinate in enumerate(point)
        ]
        if len(self.draw_points) >= 3:
            self.canvas.create_polygon(
                *coords, fill=CYAN, stipple="", outline=CYAN,
                width=1, tags=("draft",),
            )
        elif len(self.draw_points) > 1:
            self.canvas.create_line(*coords, fill=CYAN, width=2, tags=("draft",))
        for index, (x, y) in enumerate(self.draw_points):
            x, y = x * scale + self.map_offset_x, y * scale + self.map_offset_y
            radius = 6 if self.editing_boundary else 3
            self.canvas.create_oval(
                x - radius, y - radius, x + radius, y + radius,
                fill=CYAN, outline=BACKGROUND, tags=("draft", f"vertex-{index}"),
            )

    def _operation_access(self, active):
        return bool(
            active and any(int(row["id"]) == int(self.user["id"])
                           for row in active["attendees"])
        )

    def refresh(self):
        """Load shared operation data off the Tk thread, then update widgets once."""
        if getattr(self, "_refresh_in_progress", False):
            self._refresh_pending = True
            return
        self._refresh_in_progress = True
        self._refresh_pending = False
        viewer_id = self.user["id"]
        include_unrevealed = self.admin_map
        admin = self.admin
        is_moon = str(self.user.get("role", "")).upper() == "MOON"
        selected_plot_id = self.selected_plot.get("id") if self.selected_plot else None

        def load_data():
            try:
                plots = self.service.list_plots(
                    include_unrevealed=include_unrevealed, viewer_id=viewer_id
                )
                active = self.service.active_operation(None if admin else viewer_id)
                present = bool(active and (admin or self._operation_access(active)))
                briefing = (
                    self.service.operation_briefing_missions(active["id"])
                    if active and present and not include_unrevealed else ()
                )
                npc_rows = self.service.npc_point_balances() if admin and not include_unrevealed else ()
                point_balances = (
                    self.service.point_balances(viewer_id if is_moon else None)
                    if not include_unrevealed else ()
                )
                history = self.service.action_history(12) if present and not include_unrevealed else ()
                manual_state = (
                    self.service.manual_recon_availability(viewer_id, selected_plot_id)
                    if present and not include_unrevealed
                    else {"available": False, "reason": "NO_OPERATION"}
                )
                data = {
                    "plots": plots, "active": active, "briefing": briefing,
                    "npc_rows": npc_rows, "point_balances": point_balances,
                    "history": history, "manual_state": manual_state,
                    "error": None,
                }
            except Exception as exc:
                data = {"error": exc}

            def apply_result():
                try:
                    if not self.window.winfo_exists():
                        return
                    if data["error"] is None:
                        self._apply_refresh_data(data)
                    else:
                        try:
                            self.help_label.configure(text=f"Shared map refresh failed: {data['error']}")
                        except (tk.TclError, AttributeError):
                            pass
                finally:
                    self._refresh_in_progress = False
                    if self._refresh_pending:
                        self._refresh_pending = False
                        try:
                            self.window.after(100, self.refresh)
                        except tk.TclError:
                            pass
            try:
                self.window.after(0, apply_result)
            except tk.TclError:
                self._refresh_in_progress = False

        threading.Thread(target=load_data, name="LSH-map-refresh", daemon=True).start()

    def _apply_refresh_data(self, data):
        self.plots = data["plots"]
        self._manual_recon_done = False
        active = data["active"]
        self._manual_recon_done = bool(active and active.get("manual_recon_done"))
        if active and active.get("system_mission"):
            for plot in self.plots:
                if plot["id"] == active["system_mission"]["plot_id"] and plot["mission"]:
                    plot["mission"].update(
                        title=active["system_mission"]["title"],
                        description=active["system_mission"]["description"],
                        danger=active["system_mission"]["danger"],
                        relocation_risk=active["system_mission"]["relocation_risk"],
                        revealed=True,
                        intel_level="AUTO",
                        system_recon=True,
                    )
        if self.selected_plot:
            self.selected_plot = next(
                (plot for plot in self.plots if plot["id"] == self.selected_plot["id"]), None
            )
        self._render_map()
        if self.start_operation_button:
            self.start_operation_button.configure(state="disabled" if active or self._starting_operation else "normal")
        if self.admin_map:
            self.operation_label.configure(text="ADMINISTRATOR MAP SETUP")
            self.show_plot()
            return
        if self.npc_menu:
            npc_rows = data["npc_rows"]
            old_selection = self.npc_var.get()
            self.npc_ids = {row["name"]: int(row["id"]) for row in npc_rows}
            menu = self.npc_menu["menu"]
            menu.delete(0, "end")
            for npc_name in self.npc_ids:
                menu.add_command(
                    label=npc_name,
                    command=lambda value=npc_name: self.npc_var.set(value),
                )
            self.npc_var.set(old_selection if old_selection in self.npc_ids else "")
        if active:
            present = self._operation_access(active) or bool(self.admin)
            if present:
                attendees = ", ".join(
                    f"{row['display_name']} ({row['balance']} BP)" for row in active["attendees"]
                )
                leader = active.get("leader")
                leader_npc = active.get("leader_npc")
                leader_name = leader["display_name"] if leader else (leader_npc["display_name"] if leader_npc else None)
                self.operation_label.configure(
                    text=f"ACTIVE: {active['title']}  //  "
                    + (f"LEADER: {leader_name}  //  " if leader_name else "")
                    + attendees
                )
            else:
                self.operation_label.configure(text="ACTIVE OPERATION // NOT MARKED PRESENT")
            if not present:
                briefing = "NOT MARKED PRESENT\nAsk the administrator to include you in this operation."
            else:
<<<<<<< HEAD
                mission_rows = data["briefing"]
=======
                mission_rows = self.service.operation_briefing_missions(active["id"])
>>>>>>> 3a29af469b198e76813c9fb68860059f2e94e3d2
                if not mission_rows:
                    briefing = "NO MISSIONS IN BRIEFING\nNo auto recon or carried-over reports are available yet."
                else:
                    status_labels = {"AUTO": "AUTO RECON", "MANUAL": "MANUAL RECON", "PENDING": "PENDING OBJECTIVES", "MISSION": "MISSION"}
                    cards = []
                    for mission_row in mission_rows:
                        status = status_labels.get(mission_row.get("briefing_type"), "MISSION")
                        card = (
                            f"[{status}] {mission_row['title']}\n"
                            f"Plot: {mission_row['plot_name']}  |  Danger: {mission_row['danger']}\n"
                            f"Relocation: {mission_row['relocation_risk']}"
                        )
                        if mission_row.get("description") and mission_row.get("briefing_type") in ("AUTO", "MANUAL"):
                            description = str(mission_row["description"]).strip()
                            if len(description) > 170:
                                description = description[:167].rstrip() + "..."
                            card += f"\n{description}"
                        if mission_row.get("briefing_type") == "PENDING":
                            pending = []
                            if mission_row.get("plot_owner") != "LSH":
                                pending.append("conquest")
                            if not mission_row.get("extracted_at"):
                                pending.append("extraction")
                            if pending:
                                card += "\nStill needed: " + " + ".join(pending)
                        cards.append(card)
                    briefing = "\n\n".join(cards)
            self.missions_label.configure(text=briefing)
        else:
            self.operation_label.configure(text="NO ACTIVE OPERATION")
            self.missions_label.configure(text="NO ACTIVE OPERATION\nMission briefings appear here when an operation is open.")
            present = False
        self._present_in_active_operation = present
        if self.request_join_button:
            if not active:
                self.request_join_button.configure(text="NO ACTIVE OP TO JOIN", state="disabled")
            elif self._operation_access(active):
                self.request_join_button.configure(text="ALREADY IN OPERATION", state="disabled")
            else:
                self.request_join_button.configure(text="REQUEST TO JOIN", state="normal")
<<<<<<< HEAD
        self._update_action_button_states(data.get("manual_state"))
=======
        self._update_action_button_states()
>>>>>>> 3a29af469b198e76813c9fb68860059f2e94e3d2
        point_lines = [
            f"{row['display_name']}: {row['balance']} BP"
            for row in data["point_balances"]
        ]
        if self.admin and present:
            point_lines.extend(
                f"NPC {row['name']}: {row['balance']} BP"
                for row in data["npc_rows"]
            )
        self.points_label.configure(
            text=("\n".join(point_lines) or "No players or NPCs") if present
            else "Visible to present players only."
        )
        self.history.delete(0, tk.END)
        for row in data["history"] if present else ():
            self.history.insert(
                tk.END,
                f"{row['display_name']}: {({'FACTION_RECON': 'FACTION RECON (all plots) · 1 BP', 'MANUAL_RECON': 'MANUAL RECON · 1 BP', 'AUTO_RECON': 'AUTO RECON · FREE'}.get(row['action'], row['action'].replace('_', ' ')))}"
                + (f" / {row['plot_name']}" if row["plot_name"] and row["action"] != "FACTION_RECON" else ""),
            )
        self.show_plot()

    def _update_action_button_states(self, manual_state=None):
        present = bool(getattr(self, "_present_in_active_operation", False))
<<<<<<< HEAD
        if manual_state is None:
            manual_state = {"available": False, "reason": "NO_OPERATION"}
            if present:
                try:
                    manual_state = self.service.manual_recon_availability(
                        self.user["id"], self.selected_plot["id"] if self.selected_plot else None
                    )
                except Exception:
                    manual_state = {"available": False, "reason": "NO_OPERATION"}
=======
        manual_state = {"available": False, "reason": "NO_OPERATION"}
        if present:
            try:
                manual_state = self.service.manual_recon_availability(
                    self.user["id"], self.selected_plot["id"] if self.selected_plot else None
                )
            except Exception:
                manual_state = {"available": False, "reason": "NO_OPERATION"}
>>>>>>> 3a29af469b198e76813c9fb68860059f2e94e3d2

        manual_labels = {
            "NO_OPERATION": "RECON UNAVAILABLE // NO OP",
            "USED": "MANUAL RECON // USED THIS OP",
            "SELECT_PLOT": "SELECT PLOT // MANUAL RECON",
            "PLOT_UNAVAILABLE": "RECON UNAVAILABLE // ADJACENCY",
            "NO_MISSION": "MANUAL MISSION // PENDING",
            "NO_DESTINATION": "MANUAL MISSION // PENDING",
            "EXISTING_MANUAL": "MANUAL MISSION ACTIVE",
            "AVAILABLE": "MANUAL RECON // 1 BP",
        }
        for label, widget in getattr(self, "action_buttons", []):
            plot = self.selected_plot
            mission = plot.get("mission") if plot else None
            actionable = present
            display_label = label
            if label == "MANUAL RECON // MISSION (1 BP)":
                reason = manual_state.get("reason", "NO_OPERATION")
                display_label = manual_labels.get(reason, "MANUAL RECON // 1 BP")
                actionable = present and bool(manual_state.get("available"))
                if reason == "NO_OPERATION":
                    display_label = "RECON UNAVAILABLE // NO OP"
                widget.configure(text=display_label)
                if hasattr(self, "recon_info_label"):
                    if reason == "NO_MISSION":
                        info = "No unused Mission Bank entry is available for manual recon. Add a mission in MISSION BANK and retry; it can be assigned during this operation."
                    elif reason == "NO_DESTINATION":
                        info = "A manual mission is ready, but no unoccupied neutral plot adjacent to LSH is available to place it."
                    elif reason == "EXISTING_MANUAL":
                        info = "A manually reconned mission is still active. It stays in operation briefings until relocation succeeds; manual recon becomes available after it disappears."
                    elif reason == "USED":
                        info = "Manual recon has already been used this operation. It becomes available again when the next operation starts."
                    elif reason == "SELECT_PLOT":
                        info = "Select an adjacent plot for the recon action. The plot does not need to contain the mission."
                    elif reason == "PLOT_UNAVAILABLE":
                        info = "Select a plot adjacent to LSH territory. The mission itself may be located on another plot."
                    elif reason == "NO_OPERATION":
                        info = "Recon is unavailable without an active operation and an assigned participant/GM."
                    else:
                        info = "Manual recon spends 1 BP and selects one Mission Bank mission. It appears in the next operation, stays in briefings until it relocates, then disappears completely."
                    self.recon_info_label.configure(text=info)
            elif label in ("RECON // GOVERNMENT", "RECON // ENEMY ORG"):
                actionable = present
                if not present:
                    display_label = "RECON UNAVAILABLE // NO OP"
                widget.configure(text=display_label)
            elif label == "COMPLETE MISSION":
                if not self.admin:
                    display_label = "ADMIN ONLY // COMPLETE MISSION"
                widget.configure(text=display_label)
                actionable = actionable and self.admin and bool(
                    mission and mission.get("revealed") and not mission.get("completed")
                )
            elif label == "CONQUER PLOT":
                actionable = actionable and bool(
                    plot and plot["owner"] != "LSH" and mission and mission.get("completed")
                )
            elif label == "DEFEND LSH PLOT":
                actionable = actionable and bool(plot and plot["owner"] == "LSH")
            elif label == "EXTRACT PLOT":
                actionable = actionable and bool(
                    plot and plot["owner"] == "LSH" and mission
                    and mission.get("completed") and not mission.get("extracted")
                )
            try:
                widget.configure(state="normal" if actionable else "disabled")
            except tk.TclError:
                pass

    def _presence_heartbeat(self):
        try:
            if not self.window.winfo_exists(): return
            self.service.mark_online(self.user["id"])
            self.window.after(30000, self._presence_heartbeat)
        except (tk.TclError, Exception):
            return

    def _refresh_periodically(self):
        try:
            if not self.window.winfo_exists():
                return
            self.refresh()
            self.window.after(MAP_REFRESH_INTERVAL_MS, self._refresh_periodically)
        except tk.TclError:
            return
        except Exception as exc:
            self.help_label.configure(text=f"Shared map refresh failed: {exc}")
            self.window.after(MAP_REFRESH_INTERVAL_MS, self._refresh_periodically)

    def on_map_click(self, event):
        scale = self.zoom_scale
        self._pan_start = (event.x, event.y)
        self.canvas.scan_mark(event.x, event.y)
        point = (
            (self.canvas.canvasx(event.x) - self.map_offset_x) / scale,
            (self.canvas.canvasy(event.y) - self.map_offset_y) / scale,
        )
        if self.drawing:
            if self.editing_boundary:
                screen_point = (
                    point[0] * scale + self.map_offset_x,
                    point[1] * scale + self.map_offset_y,
                )
                candidates = [
                    (math.dist(screen_point, (
                        x * scale + self.map_offset_x, y * scale + self.map_offset_y
                    )), index)
                    for index, (x, y) in enumerate(self.draw_points)
                ]
                if candidates and min(candidates)[0] <= 14:
                    self.dragging_vertex = min(candidates)[1]
            else:
                self.draw_points.append(point)
            self._draw_draft()
            return
        self.selected_plot = next(
            (plot for plot in reversed(self.plots) if point_in_polygon(point, plot["polygon"])),
            None,
        )
        # Selection is purely local UI state; avoid querying PostgreSQL and rebuilding
        # operation history/balances for every mouse click. The normal timer refreshes data.
        self._render_map()
        self.show_plot()
        self._update_action_button_states()

    def delete_polygon_vertex(self, event):
        """Delete the nearest polygon vertex on double-click while editing."""
        if not (self.drawing and self.editing_boundary):
            return "break"
        if len(self.draw_points) <= 3:
            messagebox.showinfo(
                "Minimum polygon size",
                "A polygon must retain at least three vertices.",
                parent=self.window,
            )
            return "break"
        scale = self.zoom_scale
        point = (self.canvas.canvasx(event.x), self.canvas.canvasy(event.y))
        candidates = []
        for index, (x, y) in enumerate(self.draw_points):
            sx = x * scale + self.map_offset_x
            sy = y * scale + self.map_offset_y
            candidates.append((math.dist(point, (sx, sy)), index))
        if candidates:
            distance, index = min(candidates)
            if distance <= 16:
                del self.draw_points[index]
                self._draw_draft()
                self.help_label.configure(
                    text=f"Vertex removed. {len(self.draw_points)} vertices remain; SAVE PLOT to apply."
                )
        return "break"

    def add_polygon_vertex(self, event):
        if not self.drawing or len(self.draw_points) < 2:
            return
        scale = self.zoom_scale
        point = (
            (self.canvas.canvasx(event.x) - self.map_offset_x) / scale,
            (self.canvas.canvasy(event.y) - self.map_offset_y) / scale,
        )
        best = None
        for index, start in enumerate(self.draw_points):
            end = self.draw_points[(index + 1) % len(self.draw_points)]
            dx, dy = end[0] - start[0], end[1] - start[1]
            divisor = dx * dx + dy * dy
            fraction = 0 if not divisor else max(
                0, min(1, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / divisor)
            )
            projection = (start[0] + fraction * dx, start[1] + fraction * dy)
            distance = math.dist(point, projection) * scale
            if best is None or distance < best[0]:
                best = (distance, index, projection)
        if best and best[0] <= 16:
            self.draw_points.insert(best[1] + 1, best[2])
            self._draw_draft()

    def on_map_drag(self, event):
        if self.dragging_vertex is not None:
            scale = self.zoom_scale
            point = (
                min(1374, max(0, (self.canvas.canvasx(event.x) - self.map_offset_x) / scale)),
                min(831, max(0, (self.canvas.canvasy(event.y) - self.map_offset_y) / scale)),
            )
            self.draw_points[self.dragging_vertex] = point
            self._draw_draft()
            return
        if not self.drawing and self._pan_start:
            if math.dist(self._pan_start, (event.x, event.y)) > 4:
                self.canvas.scan_dragto(event.x, event.y, gain=1)

    def on_map_release(self, _event):
        self.dragging_vertex = None
        self._pan_start = None

    def on_mouse_wheel(self, event):
        direction = 1 if event.delta > 0 else -1
        notches = max(1, min(3, abs(event.delta) // 120 or 1))
        for _ in range(notches):
            self.zoom_at(event, direction)

    def center_map(self):
        """Center the scaled map in the visible canvas without changing zoom."""
        self._render_map()
        self.canvas.update_idletasks()
        region = self.canvas.cget("scrollregion").split()
        if len(region) == 4:
            width = max(1.0, float(region[2]) - float(region[0]))
            height = max(1.0, float(region[3]) - float(region[1]))
            view_w = max(1, self.canvas.winfo_width())
            view_h = max(1, self.canvas.winfo_height())
            self.canvas.xview_moveto(max(0.0, min(1.0, (width - view_w) / (2 * width))))
            self.canvas.yview_moveto(max(0.0, min(1.0, (height - view_h) / (2 * height))))

    def zoom_at(self, event, direction):
        old_scale = self.zoom_scale
        image_x = (self.canvas.canvasx(event.x) - self.map_offset_x) / old_scale
        image_y = (self.canvas.canvasy(event.y) - self.map_offset_y) / old_scale
        # Keep a practical lower bound: extreme zoom-out made plots impossible to
        # select and encouraged repeated redraws while the map was nearly invisible.
        self.zoom_scale = min(
            3.0, max(0.20, old_scale * (1.12 if direction > 0 else 1 / 1.12))
        )
        self._render_map()
        self.canvas.update_idletasks()
        target_x = image_x * self.zoom_scale + self.map_offset_x - event.x
        target_y = image_y * self.zoom_scale + self.map_offset_y - event.y
        region = self.canvas.cget("scrollregion").split()
        region_width = max(1, float(region[2]) - float(region[0]))
        region_height = max(1, float(region[3]) - float(region[1]))
        self.canvas.xview_moveto(max(0, min(1, target_x / region_width)))
        self.canvas.yview_moveto(max(0, min(1, target_y / region_height)))

    def _pan_start_event(self, event):
        self.canvas.scan_mark(event.x, event.y)

    def _pan_motion_event(self, event):
        self.canvas.scan_dragto(event.x, event.y, gain=1)

    def _delete_plot_by_double_right_click(self, event):
        """Safe admin-only polygon deletion shortcut, with an explicit confirmation."""
        if not self.admin_map or not self.admin or self.drawing:
            return "break"
        point = (
            (self.canvas.canvasx(event.x) - self.map_offset_x) / self.zoom_scale,
            (self.canvas.canvasy(event.y) - self.map_offset_y) / self.zoom_scale,
        )
        plot = next(
            (candidate for candidate in reversed(self.plots)
             if point_in_polygon(point, candidate["polygon"])),
            None,
        )
        if plot is None:
            return "break"
        if not messagebox.askyesno(
            "Delete plot",
            f"Delete plot {plot['name']} (#{plot['id']})?\n\n"
            "This is only allowed when the plot has no missions or operation history.",
            parent=self.window,
        ):
            return "break"
        try:
            self.service.delete_plot(plot["id"], self.user["id"])
            self.selected_plot = None
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Could not delete plot", str(exc), parent=self.window)
        return "break"

    def _right_press_event(self, event):
        if self.drawing:
            self.add_polygon_vertex(event)
        else:
            self.canvas.scan_mark(event.x, event.y)
        return "break"

    def _right_motion_event(self, event):
        if not self.drawing:
            self.canvas.scan_dragto(event.x, event.y, gain=1)

    def show_plot(self):
        plot = self.selected_plot
        if not plot:
            self.plot_label.configure(text="NO PLOT SELECTED\nClick a plot on the map to inspect it.")
            if not self.admin_map:
                self._update_action_button_states()
            return
        mission = plot.get("mission")
        plot_name = plot["name"] if self.admin_map or plot["owner"] == "LSH" else "UNIDENTIFIED PLOT"
        lines = [plot_name, f"TERRITORY  {OWNER_LABELS[plot['owner']].upper()}"]
        if self.admin_map and mission:
            lines.extend([
                "", "ACTIVE MISSION", str(mission.get("title") or "Untitled mission"),
                f"Danger: {mission.get('danger', 'UNKNOWN')}  |  Risk: {mission.get('relocation_risk', 'UNKNOWN')}",
                f"Completed: {'Yes' if mission.get('completed') else 'No'}  |  Extracted: {'Yes' if mission.get('extracted') else 'No'}",
            ])
        elif mission and mission.get("revealed"):
            lines.extend([
                "", "MISSION INTEL", str(mission.get("title") or "Untitled mission"),
                f"Danger: {mission.get('danger', 'UNKNOWN')}  |  Relocation: {mission.get('relocation_risk', 'UNKNOWN')}",
                f"Status: {'Completed' if mission.get('completed') else 'Active'}  |  Extraction: {'Done' if mission.get('extracted') else 'Pending'}",
            ])
            if str(mission.get("intel_level") or "").upper() == "MANUAL":
                if mission.get("threats"):
                    lines.extend(["", "THREATS", str(mission["threats"])])
                if mission.get("intel"):
                    lines.extend(["", "FINDINGS", str(mission["intel"])])
                if mission.get("inferential_report"):
                    lines.extend(["", "INFERENCE", str(mission["inferential_report"])])
                if mission.get("rewards"):
                    lines.extend(["", "REWARDS", str(mission["rewards"])])
        elif self.admin_map:
            lines.extend(["", "NO ACTIVE MISSION"])
        else:
            lines.extend(["", "MISSION INTEL PENDING", "Use manual or automatic recon to reveal mission details."])
        self.plot_label.configure(text="\n".join(lines))
        if self.admin_map:
            self.owner_var.set(plot["owner"])
        else:
            self._update_action_button_states()

    def begin_drawing(self):
        self.drawing = True
        self.editing_boundary = False
        self.draw_points = []
        self.drawing_plot_id = None
        self.selected_plot = None
        self.help_label.configure(
            text="Click to add boundary points, then SAVE PLOT. Zoom with the mouse wheel; starter polygons and saved vertices can be molded by dragging."
        )
        self._render_map()

    def make_starter_polygon(self):
        self.drawing = True
        self.editing_boundary = True
        self.draw_points = [(627, 365), (747, 365), (747, 465), (627, 465)]
        self.drawing_plot_id = None
        self.selected_plot = None
        self.help_label.configure(
            text="Drag the starter polygon's vertices into place, then SAVE PLOT."
        )
        self._render_map()

    def edit_boundary(self):
        if not self.selected_plot:
            messagebox.showinfo("Select a plot", "Select a plot before editing its boundary.", parent=self.window)
            return
        self.drawing = True
        self.editing_boundary = True
        self.drawing_plot_id = self.selected_plot["id"]
        self.draw_points = [tuple(point) for point in self.selected_plot["polygon"]]
        self.help_label.configure(
            text=f"Drag {self.selected_plot['name']}'s vertices to mold the boundary, then SAVE PLOT."
        )
        self._render_map()

    def cancel_drawing(self):
        self.drawing = False
        self.editing_boundary = False
        self.dragging_vertex = None
        self.draw_points = []
        self.drawing_plot_id = None
        self.help_label.configure(
            text="Wheel: zoom at cursor  |  Left/middle/right drag: move map  |  Right-click a boundary to add a vertex  |  Yellow = unconquered  |  Green = LSH  |  Red = Enemy  |  Purple = Government"
        )
        self.refresh()

    def save_plot(self):
        if not self.admin:
            return
        if len(self.draw_points) < 3:
            messagebox.showwarning("Plot boundary", "Draw at least three boundary points.", parent=self.window)
            return
        name = self.service.next_plot_name() if self.drawing_plot_id is None else self.selected_plot["name"]
        try:
            if self.drawing_plot_id is not None:
                plot_id = self.drawing_plot_id
                self.service.update_plot_boundary(plot_id, self.draw_points, self.user["id"])
            else:
                plot_id = self.service.create_plot(name, self.draw_points, self.user["id"])
            self.selected_plot = {"id": plot_id}
            self.cancel_drawing()
        except Exception as exc:
            messagebox.showerror("Could not save plot", str(exc), parent=self.window)

    def set_owner(self):
        if not self.selected_plot:
            messagebox.showinfo("Select a plot", "Select a map plot first.", parent=self.window)
            return
        try:
            self.service.set_owner(self.selected_plot["id"], self.owner_var.get(), self.user["id"])
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Could not update territory", str(exc), parent=self.window)

    def edit_adjacency(self):
        if not self.selected_plot:
            messagebox.showinfo("Select a plot", "Select a plot before editing its neighbors.", parent=self.window)
            return
        dialog = self._dialog("Manual neighbors", 420, 520)
        tk.Label(dialog, text=f"EXPLICIT NEIGHBORS // {self.selected_plot['name']}",
                 bg=BACKGROUND, fg=CYAN, font=("Consolas", 10, "bold")).pack(
                     anchor="w", padx=16, pady=(14, 8))
        rows = [plot for plot in self.service.list_plots(include_unrevealed=True)
                if plot["id"] != self.selected_plot["id"]]
        current = self.service.manual_adjacency(self.selected_plot["id"])
        variables = {}
        for plot in rows:
            variable = tk.BooleanVar(value=plot["id"] in current)
            variables[plot["id"]] = variable
            tk.Checkbutton(
                dialog, text=f"{plot['name']}  //  #{plot['id']}", variable=variable,
                bg=BACKGROUND, fg=TEXT, activebackground=BACKGROUND,
                activeforeground=GREEN, selectcolor=PANEL, font=("Consolas", 9),
            ).pack(anchor="w", padx=16, pady=2)

        def save():
            try:
                for plot in rows:
                    self.service.set_manual_adjacency(
                        self.selected_plot["id"], plot["id"], self.user["id"],
                        variables[plot["id"]].get(),
                    )
                dialog.destroy()
            except Exception as exc:
                messagebox.showerror("Could not update neighbors", str(exc), parent=dialog)

        self._button(dialog, "SAVE NEIGHBORS", save).pack(anchor="e", padx=16, pady=12)

    def edit_plot_details(self):
        if not self.selected_plot:
            messagebox.showinfo("Select a plot", "Select a plot before editing its name or color.", parent=self.window)
            return
        name = self._ask_text(
            "Plot name", "Name this plot:", self.selected_plot["name"]
        )
        if name is None:
            return
        conquered = str(self.selected_plot.get("owner", "")).upper() == "LSH"
        color = (self.choose_color(
            self.selected_plot.get("custom_color") or OWNER_COLORS[self.selected_plot["owner"]]
        ) if conquered else None)
        if conquered and color is None:
            return
        if not conquered:
            color = ""
        try:
            plot_id = self.selected_plot["id"]
            self.service.update_plot_details(plot_id, name, color, self.user["id"])
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Could not update plot", str(exc), parent=self.window)

    def choose_color(self, initial):
        dialog = self._dialog("RGB color", 470, 520)
        result = {"color": None}
        color = tk.StringVar(value=initial.upper())
        channels = [tk.IntVar() for _ in range(3)]
        preview = tk.Label(dialog, text="COLOR PREVIEW", bg=initial, fg="#101010",
                           font=("Consolas", 11, "bold"), height=3)
        preview.pack(fill="x", padx=16, pady=(16, 10))
        entry = tk.Entry(dialog, textvariable=color, bg=PANEL, fg=TEXT,
                         insertbackground=GREEN, relief="flat", font=("Consolas", 12))
        entry.pack(fill="x", padx=16, ipady=6)
        names = ("RED", "GREEN", "BLUE")

        def sync_from_hex(*_):
            value = color.get().strip()
            if len(value) == 7 and value.startswith("#"):
                try:
                    rgb = tuple(int(value[index:index + 2], 16) for index in (1, 3, 5))
                except ValueError:
                    return
                for variable, channel in zip(channels, rgb):
                    variable.set(channel)
                preview.configure(bg=value)

        def sync_from_rgb(_value=None):
            rgb = tuple(variable.get() for variable in channels)
            value = "#{:02X}{:02X}{:02X}".format(*rgb)
            color.set(value)
            preview.configure(bg=value)

        color.trace_add("write", sync_from_hex)
        for name, variable in zip(names, channels):
            tk.Label(dialog, text=name, bg=BACKGROUND, fg=CYAN,
                     font=("Consolas", 9, "bold")).pack(anchor="w", padx=16, pady=(8, 0))
            tk.Scale(dialog, from_=0, to=255, orient="horizontal", variable=variable,
                     command=sync_from_rgb, bg=BACKGROUND, fg=TEXT, troughcolor=PANEL,
                     highlightthickness=0, showvalue=True).pack(fill="x", padx=16)
        sync_from_hex()
        palette = tk.Frame(dialog, bg=BACKGROUND)
        palette.pack(fill="x", padx=16, pady=(8, 2))

        def refresh_palette():
            for child in palette.winfo_children():
                child.destroy()
            for saved in self.service.saved_colors():
                row = tk.Frame(palette, bg=BACKGROUND)
                row.pack(fill="x", pady=2)
                self._button(
                    row, f"{saved['name']} {saved['hex_color']}",
                    lambda value=saved["hex_color"]: color.set(value),
                    saved["hex_color"],
                ).pack(side="left", fill="x", expand=True)
                self._button(
                    row, "DELETE",
                    lambda color_id=saved["id"]: delete_palette_color(color_id),
                    YELLOW,
                ).pack(side="right", padx=(5, 0))

        def delete_palette_color(color_id):
            if not messagebox.askyesno(
                "Delete saved color", "Remove this color from the saved palette?", parent=dialog
            ):
                return
            try:
                self.service.delete_saved_color(color_id, self.user["id"])
                refresh_palette()
            except Exception as exc:
                messagebox.showerror("Could not delete color", str(exc), parent=dialog)

        def save_palette():
            name = self._ask_text("Save color", "Palette color name:", parent=dialog)
            if not name:
                return
            try:
                self.service.add_saved_color(name, color.get(), self.user["id"])
                refresh_palette()
            except Exception as exc:
                messagebox.showerror("Could not save color", str(exc), parent=dialog)

        refresh_palette()
        buttons = tk.Frame(dialog, bg=BACKGROUND)
        buttons.pack(fill="x", padx=16, pady=14)

        def accept(clear=False):
            value = "" if clear else color.get().strip().upper()
            if value:
                try:
                    if len(value) != 7 or not value.startswith("#"):
                        raise ValueError
                    tuple(int(value[index:index + 2], 16) for index in (1, 3, 5))
                except ValueError:
                    messagebox.showerror("Invalid color", "Use a six-digit #RRGGBB color.", parent=dialog)
                    return
            result["color"] = value
            dialog.destroy()

        self._button(buttons, "USE COLOR", accept).pack(side="right")
        self._button(buttons, "SAVE COLOR", save_palette, CYAN).pack(side="right", padx=6)
        self._button(buttons, "USE DEFAULT", lambda: accept(True), YELLOW).pack(side="right", padx=6)
        self._button(buttons, "CANCEL", dialog.destroy, YELLOW).pack(side="left")
        dialog.grab_set()
        self.window.wait_window(dialog)
        return result["color"]

    def open_admin_map(self):
        if not self.admin:
            return
        existing = getattr(self, "admin_window", None)
        if existing and existing.window.winfo_exists():
            existing.window.lift()
            return
        self.admin_window = MapWindow(
            self.parent, self.service.db, self.user, admin_map=True, chrome=self.chrome
        )

    def _confirm_window(self, title, eyebrow, description, confirm_label, confirm_color, on_confirm, details=None):
        """Compact, themed confirmation window used for consequential operation actions."""
        dialog = self._dialog(title, 500, 330 if not details else 390)
        dialog.resizable(False, False)
        top = tk.Frame(dialog, bg=confirm_color, height=4)
        top.pack(fill="x")
        body = tk.Frame(dialog, bg=PANEL, padx=20, pady=16)
        body.pack(fill="both", expand=True, padx=12, pady=12)
        tk.Label(body, text=eyebrow.upper(), bg=PANEL, fg=confirm_color,
                 font=("Consolas", 12, "bold")).pack(anchor="w")
        tk.Label(body, text=description, bg=PANEL, fg=TEXT, justify="left", anchor="w",
                 wraplength=420, font=("Consolas", 9)).pack(fill="x", pady=(10, 12))
        if details:
            tk.Label(body, text=details, bg=PANEL_LIGHT, fg=CYAN, justify="left", anchor="w",
                     wraplength=410, padx=10, pady=9, font=("Consolas", 9),
                     highlightbackground="#294B39", highlightthickness=1).pack(fill="x", pady=(0, 12))
        controls = tk.Frame(body, bg=PANEL)
        controls.pack(fill="x", side="bottom")
        def confirm():
            dialog.destroy()
            on_confirm()
        self._button(controls, "CANCEL", dialog.destroy, MUTED).pack(side="right")
        self._button(controls, confirm_label, confirm, confirm_color).pack(side="right", padx=(0, 8))
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()
        dialog.focus_force()
        return dialog

    def _dialog(self, title, width=700, height=650):
        dialog = tk.Toplevel(self.window)
        dialog.title(f"LSH // {title}")
        dialog.configure(bg=BACKGROUND)
        if self.chrome:
            self.chrome(dialog, title.upper(), resizable=True)
        dialog.transient(self.window)
        width = min(width, self.window.winfo_screenwidth() - 80)
        height = min(height, self.window.winfo_screenheight() - 100)
        self.window.update_idletasks()
        x = max(0, self.window.winfo_rootx() + (self.window.winfo_width() - width) // 2)
        y = max(0, self.window.winfo_rooty() + (self.window.winfo_height() - height) // 2)
        dialog.geometry(f"{width}x{height}+{x}+{y}")
        def wheel_scroll(event):
            try:
                widget = event.widget
                # Only handle widgets inside this dialog; map-window wheel behavior is untouched.
                current = widget
                inside = False
                while current is not None:
                    if current == dialog:
                        inside = True; break
                    current = getattr(current, "master", None)
                if not inside:
                    return
                if isinstance(widget, (tk.Text, tk.Listbox)):
                    return  # Tk's class binding already scrolls these directly.
                current = widget
                while current is not None and current != dialog:
                    if isinstance(current, (tk.Text, tk.Listbox)):
                        current.yview_scroll(-1 if event.delta > 0 else 1, "units")
                        return "break"
                    if isinstance(current, tk.Canvas):
                        current.yview_scroll(-1 if event.delta > 0 else 1, "units")
                        return "break"
                    current = getattr(current, "master", None)
            except tk.TclError:
                return
        dialog.bind("<MouseWheel>", wheel_scroll, add="+")
        dialog.bind("<Button-4>", lambda event: wheel_scroll(type("Wheel", (), {"widget": event.widget, "delta": 120})()), add="+")
        dialog.bind("<Button-5>", lambda event: wheel_scroll(type("Wheel", (), {"widget": event.widget, "delta": -120})()), add="+")
        return dialog

    def _ask_decision(self, title, prompt, parent=None, allow_cancel=True):
        owner = parent or self.window
        dialog = self._dialog(title, 520, 250)
        dialog.transient(owner)
        result = {"value": None}
        tk.Label(dialog, text=title.upper(), bg=PANEL, fg=CYAN,
                 font=("Consolas", 11, "bold"), padx=16, pady=12).pack(fill="x", padx=10, pady=(10, 6))
        tk.Label(dialog, text=prompt, bg=BACKGROUND, fg=TEXT, wraplength=480,
                 justify="left", font=("Consolas", 9)).pack(fill="both", expand=True, padx=16, pady=8)
        footer = tk.Frame(dialog, bg=BACKGROUND); footer.pack(fill="x", padx=16, pady=14)
        def choose(value):
            result["value"] = value
            dialog.destroy()
        if allow_cancel:
            self._button(footer, "CANCEL", lambda: choose(None), YELLOW).pack(side="right", padx=(6, 0))
        self._button(footer, "REJECT / NO", lambda: choose(False), YELLOW).pack(side="right", padx=(6, 0))
        self._button(footer, "APPROVE / YES", lambda: choose(True), GREEN).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", lambda: choose(None))
        dialog.grab_set()
        owner.wait_window(dialog)
        return result["value"]

    def _ask_text(self, title, prompt, initial="", parent=None):
        owner = parent or self.window
        dialog = self._dialog(title, 440, 210)
        dialog.transient(owner)
        result = {"value": None}
        tk.Label(
            dialog, text=prompt, bg=BACKGROUND, fg=CYAN,
            font=("Consolas", 9, "bold"), wraplength=400, justify="left",
        ).pack(anchor="w", padx=16, pady=(18, 8))
        entry = tk.Entry(
            dialog, bg=PANEL, fg=TEXT, insertbackground=GREEN,
            relief="flat", font=("Consolas", 10),
        )
        entry.pack(fill="x", padx=16, ipady=7)
        entry.insert(0, initial)

        def accept(_event=None):
            result["value"] = entry.get()
            dialog.destroy()

        buttons = tk.Frame(dialog, bg=BACKGROUND)
        buttons.pack(fill="x", padx=16, pady=14)
        self._button(buttons, "CANCEL", dialog.destroy, YELLOW).pack(side="right")
        self._button(buttons, "CONFIRM", accept).pack(side="right", padx=(0, 6))
        entry.bind("<Return>", accept)
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        dialog.grab_set()
        entry.focus_set()
        owner.wait_window(dialog)
        return result["value"]

    def start_operation(self):
        if self._starting_operation:
            return
        try:
            if self.service.active_operation():
                if self.start_operation_button:
                    self.start_operation_button.configure(state="disabled")
                messagebox.showinfo("Operation already active", "Close the current operation before starting another.", parent=self.window)
                return
        except Exception:
            pass
        self._starting_operation = True
        if self.start_operation_button:
            self.start_operation_button.configure(state="disabled")
        try:
            users = self.service.list_users()
        except Exception as exc:
            self._starting_operation = False
            if self.start_operation_button: self.start_operation_button.configure(state="normal")
            messagebox.showerror("Could not prepare operation", str(exc), parent=self.window)
            return
        all_active_users = [user for user in users if user["active"]]
        active_users = list(all_active_users)
        dialog = self._dialog("Start operation", 650, 760)
        dialog.protocol("WM_DELETE_WINDOW", lambda: (setattr(self, "_starting_operation", False), dialog.destroy(), self.refresh()))
        title_bar = tk.Frame(dialog, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1)
        title_bar.pack(fill="x", padx=10, pady=(10, 6))
        tk.Label(title_bar, text="OPERATION CONTROL // NEW DEPLOYMENT", bg=PANEL, fg=GREEN,
                 font=("Consolas", 12, "bold"), padx=12, pady=10).pack(anchor="w")
        tk.Label(dialog, text="OPERATION NAME", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 9, "bold")).pack(anchor="w", padx=16, pady=(8, 4))
        name = tk.Entry(dialog, bg=PANEL, fg=TEXT, insertbackground=GREEN,
                        relief="flat", highlightthickness=1,
                        highlightbackground=GREEN_DIM, highlightcolor=GREEN,
                        font=("Consolas", 10))
        name.pack(fill="x", padx=16, ipady=7)
        list_shell = tk.Frame(dialog, bg=BACKGROUND)
        list_shell.pack(fill="both", expand=True, padx=10, pady=(5, 0))
        canvas = tk.Canvas(list_shell, bg=BACKGROUND, highlightthickness=0)
        # Custom LSH scrollbar: avoid the native Windows scrollbar theme and
        # keep the entire operation setup form visually consistent.
        scrollbar = tk.Canvas(list_shell, width=12, bg=BACKGROUND,
                              highlightthickness=0, bd=0, relief="flat")
        scrollbar_state = {"first": 0.0, "last": 1.0, "drag_y": None, "drag_first": 0.0}
        scrollbar_thumb = {"top": 0, "bottom": 1}
        def redraw_scrollbar(_event=None):
            h = max(1, scrollbar.winfo_height())
            scrollbar.delete("all")
            scrollbar.create_rectangle(0, 0, 12, h, fill=BACKGROUND, outline=BACKGROUND)
            first, last = scrollbar_state["first"], scrollbar_state["last"]
            if last - first >= 0.999:
                top, bottom = 0, h
            else:
                top = int(first * h)
                bottom = min(h, max(top + 24, int(last * h)))
                top = max(0, min(top, bottom - 24))
            scrollbar_thumb.update(top=top, bottom=bottom)
            scrollbar.create_rectangle(3, top + 2, 9, max(top + 3, bottom - 2),
                                       fill=GREEN_DIM, outline=GREEN_DIM, tags="thumb")
        def set_scrollbar(first, last):
            try:
                scrollbar_state["first"], scrollbar_state["last"] = float(first), float(last)
                redraw_scrollbar()
            except (ValueError, tk.TclError):
                pass
        def scrollbar_press(event):
            if scrollbar_thumb["top"] <= event.y <= scrollbar_thumb["bottom"]:
                scrollbar_state["drag_y"] = event.y
                scrollbar_state["drag_first"] = scrollbar_state["first"]
            else:
                canvas.yview_scroll(-1 if event.y < scrollbar_thumb["top"] else 1, "pages")
        def scrollbar_drag(event):
            if scrollbar_state["drag_y"] is None:
                return
            h = max(1, scrollbar.winfo_height())
            delta = (event.y - scrollbar_state["drag_y"]) / h
            canvas.yview_moveto(max(0.0, min(1.0, scrollbar_state["drag_first"] + delta)))
        def scrollbar_release(_event=None):
            scrollbar_state["drag_y"] = None
        scrollbar.bind("<Configure>", redraw_scrollbar)
        scrollbar.bind("<Button-1>", scrollbar_press)
        scrollbar.bind("<B1-Motion>", scrollbar_drag)
        scrollbar.bind("<ButtonRelease-1>", scrollbar_release)
        scrollbar.bind("<Enter>", lambda _e: scrollbar.itemconfigure("thumb", fill=GREEN, outline=GREEN))
        scrollbar.bind("<Leave>", lambda _e: scrollbar.itemconfigure("thumb", fill=GREEN_DIM, outline=GREEN_DIM))
        content = tk.Frame(canvas, bg=BACKGROUND)
        content_id = canvas.create_window((0, 0), window=content, anchor="nw")
        canvas.configure(yscrollcommand=set_scrollbar)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        content.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(content_id, width=event.width),
        )
        canvas.bind(
            "<MouseWheel>",
            lambda event: canvas.yview_scroll(-1 * (event.delta // 120), "units"),
        )
        try:
            available_templates = self.service.available_mission_bank()
        except Exception:
            available_templates = []
        template_labels = {
            f"#{row['id']} // {row['title']} [{row['danger']}]": int(row['id'])
            for row in available_templates
        }
        auto_random_label = "RANDOM // AUTOMATIC MISSION"
        manual_random_label = "RANDOM // MANUAL MISSION IF AVAILABLE"
        manual_none_label = "NONE // SKIP EXTRA MANUAL MISSION"
        mission_pick_frame = tk.Frame(content, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1)
        mission_pick_frame.pack(fill="x", padx=12, pady=(10, 5))
        tk.Label(mission_pick_frame, text="MISSION ALLOCATION // OPTIONAL OVERRIDE", bg=PANEL,
                 fg=CYAN, font=("Consolas", 9, "bold"), padx=8, pady=5).pack(anchor="w")
        tk.Label(mission_pick_frame, text="Automatic mission", bg=PANEL, fg=TEXT,
                 font=("Consolas", 8, "bold")).pack(anchor="w", padx=8, pady=(3, 1))
        auto_var = tk.StringVar(value=auto_random_label)
        auto_menu = self._option_menu(mission_pick_frame, auto_var, auto_random_label, *template_labels)
        auto_menu.configure(bg=BACKGROUND, fg=TEXT, activebackground=PANEL_LIGHT,
                            activeforeground=GREEN, relief="flat", bd=0, highlightthickness=0)
        auto_menu["menu"].configure(bg=PANEL, fg=TEXT, activebackground=PANEL_LIGHT, activeforeground=GREEN)
        auto_menu.pack(fill="x", padx=8, pady=(0, 5))
        tk.Label(mission_pick_frame, text="Manual-recon mission", bg=PANEL, fg=TEXT,
                 font=("Consolas", 8, "bold")).pack(anchor="w", padx=8, pady=(3, 1))
        manual_var = tk.StringVar(value=manual_random_label)
        manual_menu = self._option_menu(
            mission_pick_frame, manual_var, manual_random_label, manual_none_label, *template_labels
        )
        manual_menu.configure(bg=BACKGROUND, fg=TEXT, activebackground=PANEL_LIGHT,
                              activeforeground=GREEN, relief="flat", bd=0, highlightthickness=0)
        manual_menu["menu"].configure(bg=PANEL, fg=TEXT, activebackground=PANEL_LIGHT, activeforeground=GREEN)
        manual_menu.pack(fill="x", padx=8, pady=(0, 7))
        tk.Label(mission_pick_frame,
                 text="Leave RANDOM selected for normal random allocation. A template can only be bound to one active plot.",
                 bg=PANEL, fg=MUTED, font=("Consolas", 8), wraplength=560, justify="left").pack(
                     anchor="w", padx=8, pady=(0, 6))

        tk.Label(content, text="ALL ACTIVE USERS // UNCHECK TO MARK ABSENT",
                 bg=PANEL, fg=CYAN, font=("Consolas", 9, "bold"), padx=8, pady=6).pack(
                     anchor="w", padx=16, pady=(12, 4))
        selected = {}
        for user in active_users:
            variable = tk.BooleanVar(value=True)
            selected[user["id"]] = variable
            tk.Checkbutton(
                content,
                text=f"{user['display_name']}  //  {user['username']}",
                variable=variable, bg=BACKGROUND, fg=TEXT,
                activebackground=PANEL, activeforeground=GREEN,
                selectcolor=PANEL_LIGHT, font=("Consolas", 9),
                relief="flat", bd=0, padx=6, pady=2,
            ).pack(anchor="w", padx=16, pady=1)
        tk.Label(content, text="Uncheck users who will not participate. All active accounts are included by default.",
                 bg=BACKGROUND, fg=MUTED, font=("Consolas", 8), wraplength=590,
                 justify="left").pack(anchor="w", padx=16, pady=(5, 2))
        leader_var = tk.StringVar(value="No leader selected")
        leader_ids = {f"PLAYER // {user['display_name']}  //  @{user['username']}": user["id"] for user in active_users}
        leader_npc_ids = {f"NPC // {row['name']}": int(row["id"]) for row in self.service.npc_point_balances()}
        leader_options = ["No leader selected", *leader_ids, *leader_npc_ids]
        tk.Label(content, text="OPERATION LEADER // PLAYER OR ADMIN NPC", bg=PANEL, fg=CYAN,
                 font=("Consolas", 9, "bold"), padx=8, pady=6).pack(anchor="w", fill="x", padx=8, pady=(10, 3))
        leader_menu = self._option_menu(content, leader_var, *leader_options)
        leader_menu.configure(bg=PANEL, fg=TEXT, activebackground=PANEL_LIGHT,
                              activeforeground=GREEN, highlightthickness=1,
                              highlightbackground=GREEN_DIM, relief="flat", bd=0)
        leader_menu["menu"].configure(bg=PANEL, fg=TEXT, activebackground=PANEL_LIGHT,
                                       activeforeground=GREEN)
        leader_menu.pack(anchor="w", padx=16, pady=(2, 6))
        tk.Label(content, text="Choose the operation leader from the users selected above, or select an admin NPC.",
                 bg=BACKGROUND, fg=MUTED, font=("Consolas", 8), wraplength=600,
                 justify="left").pack(anchor="w", padx=16, pady=(5, 0))

        def save():
            start_button.configure(state="disabled")
            try:
                player_ids = {uid for uid, variable in selected.items() if variable.get()}
                leader_choice = leader_var.get()
                auto_choice = auto_var.get()
                manual_choice = manual_var.get()
                self.service.start_operation(
                    name.get(), player_ids, self.user["id"],
                    leader_id=leader_ids.get(leader_choice),
                    leader_npc_id=leader_npc_ids.get(leader_choice),
                    auto_mission_template_id=template_labels.get(auto_choice),
                    manual_mission_template_id=(
                        0 if manual_choice == manual_none_label else template_labels.get(manual_choice)
                    ),
                )
                active = self.service.active_operation()
                if active:
                    missions = self.service.operation_briefing_missions(active["id"])
                    balances = self.service.operation_economy_summary(active["id"])
                    send_webhook("operation_briefing", {"missions": missions, **balances, "operation_title": active.get("title", "Operation")})
                self._starting_operation = False
                dialog.destroy()
                self.refresh()
            except Exception as exc:
                self._starting_operation = False
                start_button.configure(state="normal")
                messagebox.showerror("Could not start operation", str(exc), parent=dialog)
                self.refresh()

        buttons = tk.Frame(dialog, bg=BACKGROUND)
        buttons.pack(fill="x", padx=16, pady=14)
        start_button = self._button(buttons, "START", save)
        start_button.pack(side="right")
        self._button(buttons, "CANCEL", lambda: (setattr(self, "_starting_operation", False), dialog.destroy(), self.refresh()), YELLOW).pack(side="right", padx=6)
        name.focus_set()

    def list_operations(self):
        try:
            rows = self.service.list_operations()
            dialog = self._dialog("Operation history", 760, 520)
            dialog.minsize(650, 420)
            tk.Label(dialog, text="OPERATION HISTORY  //  LAST 50", bg=BACKGROUND, fg=CYAN,
                     font=("Consolas", 12, "bold")).pack(anchor="w", padx=16, pady=(14, 5))
            tk.Label(dialog, text="Select an entry to inspect its status, date, and participant count.",
                     bg=BACKGROUND, fg=MUTED, font=("Consolas", 9)).pack(anchor="w", padx=16, pady=(0, 10))
            body = tk.Frame(dialog, bg=BACKGROUND)
            body.pack(fill="both", expand=True, padx=16, pady=(0, 8))
<<<<<<< HEAD
            listing = tk.Listbox(body, bg=PANEL_LIGHT, fg=TEXT, selectbackground=GREEN_DIM,
=======
            listing = tk.Listbox(body, bg=PANEL_LIGHT, fg=TEXT, selectbackground="#24553D",
>>>>>>> 3a29af469b198e76813c9fb68860059f2e94e3d2
                                 selectforeground=GREEN, relief="flat", bd=0,
                                 font=("Consolas", 9), activestyle="none", height=12)
            listing.pack(fill="both", expand=True)
            detail = tk.Label(dialog, text="No operations have been recorded.", bg=PANEL_LIGHT,
                              fg=TEXT, justify="left", anchor="nw", padx=10, pady=8,
                              font=("Consolas", 9), wraplength=690)
            detail.pack(fill="x", padx=16, pady=(0, 10))
            for row in rows:
                listing.insert(tk.END, f"#{row['id']:>4}  [{row['status']}]  {row['title']}  ·  {row['attendee_count']} participants")
            def select_row(_event=None):
                selection = listing.curselection()
                if not selection:
                    return
                row = rows[selection[0]]
                detail.configure(text=(
                    f"{row['title']}\nOperation ID: #{row['id']}\nStatus: {row['status']}\n"
                    f"Participants: {row['attendee_count']}\nCreated: {row['created_at']}"
                ))
            listing.bind("<<ListboxSelect>>", select_row)
            if rows:
                listing.selection_set(0)
                select_row()
            self._button(dialog, "CLOSE", dialog.destroy, YELLOW).pack(anchor="e", padx=16, pady=(0, 14))
        except Exception as exc:
            messagebox.showerror("Could not list operations", str(exc), parent=self.window)

    def request_operation(self):
        try:
            active = self.service.active_operation()
            if not active:
                raise ValueError("There is no active operation to request to join.")
            request_text = self._ask_text(
                "Request to join", "Why should you be added to the active operation?"
            )
            if request_text is None:
                return
            self.service.request_to_join_operation(active["id"], self.user["id"], request_text)
            self.operation_label.configure(text="JOIN REQUEST SENT", fg=GREEN)
        except Exception as exc:
            messagebox.showerror("Could not request to join", str(exc), parent=self.window)

    def leave_operation(self):
        def leave():
            try:
                self.service.leave_operation(self.user["id"])
                self.refresh()
            except Exception as exc:
                messagebox.showerror("Could not leave operation", str(exc), parent=self.window)
        self._confirm_window(
            "LEAVE OPERATION", "WITHDRAW FROM ACTIVE OPERATION",
            "You will be removed from the active operation and its participant list. Any unspent BP remains governed by the operation's normal rules.",
            "LEAVE OPERATION", YELLOW, leave,
        )

    def review_operation_requests(self):
        try:
            requests = [dict(row) for row in self.service.pending_operation_requests(self.user["id"])]
            dialog = self._dialog("JOIN REQUESTS", 720, 480)
            dialog.minsize(620, 400)
            tk.Label(dialog, text="JOIN REQUESTS  //  ADMIN REVIEW", bg=BACKGROUND, fg=CYAN,
                     font=("Consolas", 12, "bold")).pack(anchor="w", padx=16, pady=(14, 4))
            tk.Label(dialog, text="Select a request to inspect it, then approve or reject.",
                     bg=BACKGROUND, fg=MUTED, font=("Consolas", 9)).pack(anchor="w", padx=16, pady=(0, 10))
            main = tk.Frame(dialog, bg=BACKGROUND)
            main.pack(fill="both", expand=True, padx=16, pady=(0, 10))
            main.columnconfigure(0, weight=1); main.columnconfigure(1, weight=2); main.rowconfigure(0, weight=1)
<<<<<<< HEAD
            listing = tk.Listbox(main, bg=PANEL_LIGHT, fg=TEXT, selectbackground=GREEN_DIM,
=======
            listing = tk.Listbox(main, bg=PANEL_LIGHT, fg=TEXT, selectbackground="#24553D",
>>>>>>> 3a29af469b198e76813c9fb68860059f2e94e3d2
                                 selectforeground=GREEN, relief="flat", bd=0,
                                 font=("Consolas", 9), activestyle="none", exportselection=False)
            listing.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
            detail = tk.Label(main, text="No pending requests.", bg=PANEL, fg=TEXT,
                              justify="left", anchor="nw", padx=12, pady=12,
                              font=("Consolas", 9), wraplength=360)
            detail.grid(row=0, column=1, sticky="nsew")
            current = {"index": None}
            for request in requests:
                listing.insert(tk.END, f"{request['display_name']}  ·  {request['title']}")
            def select_request(_event=None):
                selection = listing.curselection()
                if not selection:
                    current["index"] = None
                    return
                current["index"] = selection[0]
                request = requests[selection[0]]
                detail.configure(text=(f"REQUESTER\n{request['display_name']}\n\n"
                                       f"OPERATION\n{request['title']}  ·  #{request['operation_id']}\n\n"
                                       f"MESSAGE\n{request['request_text'] or '(No message provided.)'}"))
            listing.bind("<<ListboxSelect>>", select_request)
            if requests:
                listing.selection_set(0); select_request()
            else:
                detail.configure(text="✓  NO PENDING REQUESTS\n\nAll join requests have been reviewed.")
            actions = tk.Frame(dialog, bg=BACKGROUND)
            actions.pack(fill="x", padx=16, pady=(0, 14))
            def respond(approve):
                index = current["index"]
                if index is None:
                    return
                request = requests[index]
                try:
                    self.service.respond_operation_request(request["id"], self.user["id"], approve)
                    dialog.destroy()
                    self.refresh_operation_request_window()
                except Exception as exc:
                    messagebox.showerror("Could not review request", str(exc), parent=dialog)
            self._button(actions, "CLOSE", dialog.destroy, MUTED).pack(side="right")
            self._button(actions, "REJECT", lambda: respond(False), YELLOW).pack(side="right", padx=6)
            self._button(actions, "APPROVE", lambda: respond(True), GREEN).pack(side="right")
            if not requests:
                for child in actions.winfo_children():
                    if child.cget("text") in ("REJECT", "APPROVE"):
                        child.configure(state="disabled")
            dialog.grab_set()
        except Exception as exc:
            messagebox.showerror("Could not review requests", str(exc), parent=self.window)

    def refresh_operation_request_window(self):
        self.review_operation_requests()

    def _select_users(self, title, exclude=()):
        """Pick recipients with explicit All / Selected lists and + / - controls."""
        excluded = set(map(int, exclude))
        users = [row for row in self.service.list_users()
                 if row["active"] and int(row["id"]) not in excluded]
        dialog = self._dialog(title, 760, 520)
        dialog.minsize(650, 440)
        tk.Label(
            dialog, text="CHOOSE RECIPIENTS", bg=BACKGROUND, fg=CYAN,
            font=("Consolas", 11, "bold"),
        ).pack(anchor="w", padx=16, pady=(14, 8))

        content = tk.Frame(dialog, bg=BACKGROUND)
        content.pack(fill="both", expand=True, padx=16, pady=4)
        content.columnconfigure(0, weight=1)
        content.columnconfigure(2, weight=1)
        content.rowconfigure(1, weight=1)
        tk.Label(content, text="ALL USERS", bg=BACKGROUND, fg=MUTED,
                 font=("Consolas", 9, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 5))
        tk.Label(content, text="SELECTED", bg=BACKGROUND, fg=MUTED,
                 font=("Consolas", 9, "bold")).grid(row=0, column=2, sticky="w", pady=(0, 5))

        list_style = dict(
            selectmode="extended", bg=PANEL, fg=TEXT,
            selectbackground=GREEN_DIM, selectforeground=TEXT,
            relief="flat", borderwidth=0, font=("Consolas", 9),
            activestyle="none", exportselection=False,
        )
        all_list = tk.Listbox(content, **list_style)
        selected_list = tk.Listbox(content, **list_style)
        all_list.grid(row=1, column=0, sticky="nsew")
        selected_list.grid(row=1, column=2, sticky="nsew")
        controls = tk.Frame(content, bg=BACKGROUND, padx=10)
        controls.grid(row=1, column=1, sticky="ns")
        all_users = {int(user["id"]): user for user in users}
        available_ids = [int(user["id"]) for user in users]
        selected_ids = []

        def label_for(user_id):
            user = all_users[user_id]
            return f"{user['display_name']}  //  @{user['username']}"

        def redraw():
            all_list.delete(0, tk.END)
            selected_list.delete(0, tk.END)
            for user_id in available_ids:
                all_list.insert(tk.END, label_for(user_id))
            for user_id in selected_ids:
                selected_list.insert(tk.END, label_for(user_id))

        def add_selected(_event=None):
            indexes = list(all_list.curselection())
            if not indexes:
                return
            moved = [available_ids[index] for index in indexes]
            for user_id in moved:
                if user_id not in selected_ids:
                    selected_ids.append(user_id)
                if user_id in available_ids:
                    available_ids.remove(user_id)
            redraw()
            if selected_ids:
                selected_list.selection_set(max(0, len(selected_ids) - len(moved)), tk.END)

        def remove_selected(_event=None):
            indexes = list(selected_list.curselection())
            if not indexes:
                return
            moved = [selected_ids[index] for index in indexes]
            for user_id in moved:
                if user_id in selected_ids:
                    selected_ids.remove(user_id)
                if user_id not in available_ids:
                    available_ids.append(user_id)
            available_ids.sort(key=lambda uid: (str(all_users[uid]['display_name']).casefold(), uid))
            redraw()

        self._button(controls, "+  ADD", add_selected, GREEN).pack(fill="x", pady=(80, 8))
        self._button(controls, "−  REMOVE", remove_selected, YELLOW).pack(fill="x", pady=8)
        all_list.bind("<Double-Button-1>", add_selected)
        selected_list.bind("<Double-Button-1>", remove_selected)
        redraw()

        result = {"ids": None}
        footer = tk.Frame(dialog, bg=BACKGROUND)
        footer.pack(fill="x", padx=16, pady=12)
        tk.Label(footer, text="Tip: double-click a user to move them between lists.",
                 bg=BACKGROUND, fg=MUTED, font=("Consolas", 8)).pack(side="left")

        def accept():
            result["ids"] = list(selected_ids)
            dialog.destroy()

        self._button(footer, "CANCEL", dialog.destroy, YELLOW).pack(side="right", padx=(8, 0))
        self._button(footer, "CONFIRM SELECTION", accept, GREEN).pack(side="right")
        self.window.wait_window(dialog)
        return result["ids"]

    def _choose_user(self, title, users):
        if not users:
            raise ValueError("Choose at least one user before selecting a leader.")
        dialog = self._dialog(title, 400, 180)
        labels = {
            f"{user['display_name']}  //  @{user['username']}": int(user["id"])
            for user in users
        }
        choice = tk.StringVar(value=next(iter(labels)))
        self._option_menu(dialog, choice, *labels).pack(fill="x", padx=16, pady=(22, 10))
        result = {"id": None}

        def accept():
            result["id"] = labels[choice.get()]
            dialog.destroy()

        self._button(dialog, "CONFIRM", accept).pack(anchor="e", padx=16, pady=12)
        self.window.wait_window(dialog)
        return result["id"]

    def create_squad(self):
        name = self._ask_text("Create squad", "Squad name:")
        if not name:
            return
        creator_id = int(self.user["id"])
        is_admin = str(self.user.get("role", "")).upper() in ("ADMIN", "MOON")
        chosen_ids = self._select_users(
            "Squad members", exclude=(creator_id,) if is_admin else ()
        )
        if chosen_ids is None:
            return
        users_by_id = {
            int(row["id"]): row for row in self.service.list_users() if row["active"]
        }
        members = set(chosen_ids)
        if not is_admin:
            members.add(creator_id)
        candidates = [users_by_id[user_id] for user_id in members if user_id in users_by_id]
        try:
            leader = self._choose_user("Choose squad operations leader", candidates)
            if leader is None:
                return
            squad_id = self.service.create_squad(name, creator_id, chosen_ids, leader)
            self._refresh_conversations_if_open()

        except Exception as exc:
            messagebox.showerror("Could not create squad", str(exc), parent=self.window)

    def request_squad_membership(self):
        try:
            squads = [row for row in self.service.squads(self.user["id"]) if not row["is_member"]]
            if not squads:
                messagebox.showinfo("Join a squad", "No squads are available to join.", parent=self.window)
                return
            labels = {f"#{row['id']} // {row['name']} ({row['member_count']} members)": row for row in squads}
            chooser = self._dialog("Request squad membership", 520, 190)
            selected = tk.StringVar(value=next(iter(labels)))
            tk.Label(chooser, text="SELECT SQUAD", bg=BACKGROUND, fg=CYAN,
                     font=("Consolas", 9, "bold")).pack(anchor="w", padx=16, pady=(18, 6))
            self._option_menu(chooser, selected, *labels.keys()).pack(fill="x", padx=16)
            selected_result = {"squad": None}
            def confirm_squad():
                selected_result["squad"] = labels[selected.get()]
                chooser.destroy()
            buttons = tk.Frame(chooser, bg=BACKGROUND); buttons.pack(fill="x", padx=16, pady=14)
            self._button(buttons, "CANCEL", chooser.destroy, YELLOW).pack(side="right")
            self._button(buttons, "CONTINUE", confirm_squad).pack(side="right", padx=(0, 6))
            self.window.wait_window(chooser)
            squad = selected_result["squad"]
            if squad is None:
                return
            request_text = self._ask_text(
                "Squad request", "Write a short reason for joining:"
            )
            if request_text is None:
                return
            self.service.request_squad_join(squad["id"], self.user["id"], request_text)
            self.operation_label.configure(text=f"SQUAD REQUEST SENT // {squad['name']}", fg=GREEN)
        except Exception as exc:
            messagebox.showerror("Could not request membership", str(exc), parent=self.window)

    def review_squad_requests(self):
        try:
            rows = self.service.pending_squad_requests(self.user["id"])
            if not rows:
                messagebox.showinfo("Squad requests", "There are no pending requests.",
                                    parent=self.window)
                return
            row = rows[0]
            answer = self._ask_decision(
                f"Squad request // {row['squad_name']}",
                f"{row['display_name']} requests to join:\n\n{row['request_text']}\n\nChoose approve, reject, or cancel to leave pending.",
                parent=self.window, allow_cancel=True,
            )
            if answer is not None:
                self.service.respond_squad_join(row["id"], self.user["id"], answer)
                self._refresh_conversations_if_open()
                self.review_squad_requests()
        except Exception as exc:
            messagebox.showerror("Could not review squad requests", str(exc), parent=self.window)

    def create_group_chat(self):
        name = self._ask_text("New group", "Group name:")
        if not name:
            return
        members = self._select_users("Group members", exclude=(self.user["id"],))
        if members is None:
            return
        try:
            self.service.create_group_chat(name, self.user["id"], members)
            self._refresh_conversations_if_open()

        except Exception as exc:
            messagebox.showerror("Could not create group", str(exc), parent=self.window)

    def create_dm(self):
        users = [row for row in self.service.list_users()
                 if row["active"] and int(row["id"]) != int(self.user["id"])]
        if not users:
            messagebox.showinfo("Direct message", "There are no other active users.", parent=self.window)
            return
        recipient = self._choose_user("Direct message recipient", users)
        if recipient is None:
            return
        try:
            conversation_id = self.service.dm_conversation(self.user["id"], recipient)
            self._load_conversation(conversation_id)
            self._refresh_conversations_if_open()
        except Exception as exc:
            messagebox.showerror("Could not open direct message", str(exc), parent=self.window)

    def _purge_messages_safely(self):
        try:
            self.service.purge_expired_messages()
        except Exception:
            # Cleanup is best-effort; an unavailable DB must not prevent the
            # messenger from opening. The next cleanup attempt can retry.
            pass

    def open_social_hub(self):
        existing = getattr(self, "_social_dialog", None)
        if existing:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    return
            except tk.TclError:
                pass
        # Expired-message cleanup must not block opening the messenger UI.
        threading.Thread(
            target=lambda: self._purge_messages_safely(),
            name="LSH-message-cleanup", daemon=True,
        ).start()
        dialog = self._dialog("Messages and squads", 1020, 680)
        dialog.minsize(780, 520)

        top = tk.Frame(dialog, bg=PANEL, padx=12, pady=9)
        top.pack(fill="x", padx=12, pady=(10, 8))
        tk.Label(
            top, text="LSH // MESSENGER", bg=PANEL, fg=GREEN,
            font=("Consolas", 13, "bold"),
        ).pack(side="left", padx=(2, 16))
        self.notification_button = self._button(top, "NOTIFICATIONS", self.open_notifications, YELLOW)
        self.notification_button.pack(side="left", padx=3)
        self._update_notification_badge()
        self._button(top, "NEW DM", self.create_dm, CYAN).pack(side="left", padx=3)
        self._button(top, "NEW GROUP", self.create_group_chat, CYAN).pack(side="left", padx=3)
        self._button(top, "CREATE SQUAD", self.create_squad, GREEN).pack(side="left", padx=3)
        self._button(top, "REQUEST SQUAD", self.request_squad_membership, CYAN).pack(side="left", padx=3)
        self._button(top, "SQUAD REQUESTS", self.review_squad_requests, YELLOW).pack(side="right", padx=3)

        content = tk.Frame(dialog, bg=BACKGROUND)
        content.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        content.rowconfigure(0, weight=1)
        content.columnconfigure(0, weight=0, minsize=250)
        content.columnconfigure(1, weight=1)

        sidebar = tk.Frame(
            content, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1,
            width=260,
        )
        sidebar.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        sidebar.grid_propagate(False)
        tk.Label(
            sidebar, text="CONTACTS", bg=PANEL, fg=CYAN,
            font=("Consolas", 10, "bold"), anchor="w",
        ).pack(fill="x", padx=12, pady=(12, 7))
        self.conversation_search = tk.StringVar()
        search = tk.Entry(
            sidebar, textvariable=self.conversation_search, bg=BACKGROUND, fg=TEXT,
            insertbackground=GREEN, relief="flat", font=("Consolas", 9),
        )
        search.pack(fill="x", padx=10, pady=(0, 9), ipady=6)
        search.insert(0, "")
        self.conversation_search.trace_add("write", self._search_conversations)

        self.conversation_canvas = tk.Canvas(
            sidebar, bg=PANEL, highlightthickness=0, bd=0,
        )
        self.conversation_canvas.pack(fill="both", expand=True, padx=(0, 3), pady=(0, 6))
        self.conversation_rows = tk.Frame(self.conversation_canvas, bg=PANEL)
        self._conversation_window = self.conversation_canvas.create_window(
            (0, 0), window=self.conversation_rows, anchor="nw",
        )
        self.conversation_rows.bind(
            "<Configure>",
            lambda _event: self.conversation_canvas.configure(
                scrollregion=self.conversation_canvas.bbox("all")
            ),
        )
        self.conversation_canvas.bind(
            "<Configure>",
            lambda event: self.conversation_canvas.itemconfigure(
                self._conversation_window, width=event.width
            ),
        )
        self.conversation_canvas.bind("<MouseWheel>", self._scroll_conversations)
        self.conversation_canvas.bind(
            "<Button-4>", lambda _event: self.conversation_canvas.yview_scroll(-3, "units")
        )
        self.conversation_canvas.bind(
            "<Button-5>", lambda _event: self.conversation_canvas.yview_scroll(3, "units")
        )
        self.conversation_rows.bind("<MouseWheel>", self._scroll_conversations)
        self.conversation_rows.bind(
            "<Button-4>", lambda _event: self.conversation_canvas.yview_scroll(-3, "units")
        )
        self.conversation_rows.bind(
            "<Button-5>", lambda _event: self.conversation_canvas.yview_scroll(3, "units")
        )

        message_frame = tk.Frame(
            content, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1,
        )
        message_frame.grid(row=0, column=1, sticky="nsew")
        message_frame.rowconfigure(1, weight=1)
        message_frame.columnconfigure(0, weight=1)

        self.chat_header = tk.Frame(message_frame, bg=PANEL_LIGHT, padx=14, pady=10)
        self.chat_header.grid(row=0, column=0, sticky="ew")
        self.chat_avatar = tk.Label(
            self.chat_header, text="LSH", bg="#183728", fg=GREEN,
            font=("Consolas", 10, "bold"), width=5, height=2,
        )
        self.chat_avatar.pack(side="left", padx=(0, 10))
        chat_title_frame = tk.Frame(self.chat_header, bg=PANEL_LIGHT)
        chat_title_frame.pack(side="left", fill="x", expand=True)
        self.chat_title = tk.Label(
            chat_title_frame, text="SELECT A CONVERSATION", bg=PANEL_LIGHT, fg=TEXT,
            font=("Consolas", 10, "bold"), anchor="w",
        )
        self.chat_title.pack(fill="x")
        self.chat_subtitle = tk.Label(
            chat_title_frame, text="SECURE LSH CHANNEL", bg=PANEL_LIGHT, fg=MUTED,
            font=("Consolas", 8), anchor="w",
        )
        self.chat_subtitle.pack(fill="x", pady=(3, 0))
        self._button(self.chat_header, "MEMBERS", self.show_conversation_members, CYAN).pack(
            side="right", padx=(8, 0)
        )
        self._button(self.chat_header, "LEAVE", self.leave_active_conversation, YELLOW).pack(
            side="right", padx=(8, 0)
        )
        self._button(self.chat_header, "DELETE", self.delete_active_conversation, "#FF6868").pack(
            side="right", padx=(8, 0)
        )
        self.active_channel_badge = tk.Label(
            self.chat_header, text="● ACTIVE CHANNEL", bg=PANEL_LIGHT, fg=GREEN,
            font=("Consolas", 8, "bold"),
        )
        self.active_channel_badge.pack(side="right", padx=(8, 0))
        transcript_shell = tk.Frame(message_frame, bg=BACKGROUND)
        transcript_shell.grid(row=1, column=0, sticky="nsew", padx=8, pady=8)
        transcript_shell.rowconfigure(0, weight=1)
        transcript_shell.columnconfigure(0, weight=1)
        self.message_canvas = tk.Canvas(
            transcript_shell, bg=BACKGROUND, highlightthickness=0, bd=0,
        )
        self.message_canvas.grid(row=0, column=0, sticky="nsew")
        self.message_rows = tk.Frame(self.message_canvas, bg=BACKGROUND)
        self._message_window = self.message_canvas.create_window(
            (0, 0), window=self.message_rows, anchor="nw",
        )
        self.message_rows.bind("<Configure>", self._resize_message_transcript)
        self.message_canvas.bind(
            "<Configure>",
            lambda event: self.message_canvas.itemconfigure(
                self._message_window, width=max(1, event.width - 8)
            ),
        )
        for widget in (self.message_canvas, self.message_rows):
            widget.bind("<MouseWheel>", self._scroll_message_transcript)
            widget.bind("<Button-4>", lambda _event: self.message_canvas.yview_scroll(-3, "units"))
            widget.bind("<Button-5>", lambda _event: self.message_canvas.yview_scroll(3, "units"))
        self._placeholder_frame = tk.Frame(transcript_shell, bg=BACKGROUND)
        self._placeholder_frame.grid(row=0, column=0, sticky="nsew")
        self._clock_label = tk.Label(
            self._placeholder_frame, text="00:00:00", bg=BACKGROUND, fg=GREEN,
            font=("Consolas", 34, "bold"),
        )
        self._clock_label.place(relx=0.5, rely=0.45, anchor="center")
        tk.Label(
            self._placeholder_frame, text="LSH // SECURE OPERATIONS NETWORK",
            bg=BACKGROUND, fg=MUTED, font=("Consolas", 9, "bold"),
        ).place(relx=0.5, rely=0.55, anchor="center")
        self._update_placeholder_clock()

        composer = tk.Frame(message_frame, bg=PANEL_LIGHT, padx=10, pady=9)
        composer.grid(row=2, column=0, sticky="ew")
        self._composer_frame = composer
        composer.columnconfigure(0, weight=1)
        self.message_entry = tk.Entry(
            composer, bg=BACKGROUND, fg=TEXT, insertbackground=GREEN,
            relief="flat", font=("Consolas", 10),
        )
        self.message_entry.grid(row=0, column=0, sticky="ew", ipady=8, padx=(0, 8))
        self.message_entry.bind("<Return>", self.send_chat_message)
        self.message_entry.bind("<KeyRelease>", self._typing_key_release)
        self.message_entry.bind("<FocusOut>", self._typing_focus_out)
        self.send_button = self._button(
            composer, "SEND  ➤", self.send_chat_message, GREEN
        )
        self.send_button.grid(row=0, column=1, sticky="e")
        self.message_entry.configure(state="disabled")
        self.send_button.configure(state="disabled")
        composer.grid_remove()

        self._social_dialog = dialog
        self._active_conversation_id = None
        self._last_message_id = 0
        self._conversation_ids = []
        self._last_presence_heartbeat = 0.0
        self._populate_conversations()
        self._schedule_chat_refresh(dialog)

    def _refresh_conversations_if_open(self):
        if getattr(self, "conversation_rows", None):
            try:
                if self.conversation_rows.winfo_exists():
                    self._populate_conversations()
            except tk.TclError:
                pass

    def _search_conversations(self, *_):
        try:
            self._populate_conversations()
        except Exception as exc:
            if getattr(self, "chat_subtitle", None):
                self.chat_subtitle.configure(
                    text=f"CONTACTS UNAVAILABLE: {exc}", fg="#FF6868"
                )

    def _schedule_chat_refresh(self, dialog):
        try:
            if dialog.winfo_exists():
                # Remote PostgreSQL writes on every five-second UI poll were
                # needlessly blocking the Tk event loop for Tailscale clients.
                now = time.monotonic()
                if now - getattr(self, "_last_presence_heartbeat", 0.0) >= 30:
                    try:
                        self.service.mark_online(self.user["id"])
                        self._last_presence_heartbeat = now
                    except Exception:
                        pass
                self._populate_conversations()
                if now - getattr(self, "_last_notification_poll", 0.0) >= 20:
                    self._update_notification_badge()
                    self._last_notification_poll = now
                if self._active_conversation_id is not None:
                    self._load_conversation(
                        self._active_conversation_id, show_error=False
                    )
                    conversation = next(
                        (row for row in self._conversation_rows_data
                         if int(row["id"]) == self._active_conversation_id),
                        None,
                    )
                    if conversation:
                        self.chat_subtitle.configure(
                            text=f"{conversation['conversation_type']} // SECURE LSH CHANNEL",
                            fg=MUTED,
                        )
                    try:
                        typing = self.service.typing_users(self._active_conversation_id, self.user["id"])
                        names = [str(row["display_name"]) for row in typing]
                        if names:
                            self.chat_subtitle.configure(
                                text=", ".join(names[:3]) + ("…" if len(names) > 3 else "") + " typing…",
                                fg=CYAN,
                            )
                    except Exception:
                        pass
                # A 10-second poll keeps chat responsive while halving remote
                # query frequency compared with the old 5-second interval.
                dialog.after(10000, lambda: self._schedule_chat_refresh(dialog))
        except tk.TclError:
            return
        except Exception as exc:
            try:
                if dialog.winfo_exists():
                    if getattr(self, "chat_subtitle", None):
                        self.chat_subtitle.configure(
                            text=f"REFRESH FAILED: {exc}", fg="#FF6868"
                        )
                    dialog.after(15000, lambda: self._schedule_chat_refresh(dialog))
            except tk.TclError:
                return

    def _populate_conversations(self):
        active_id = getattr(self, "_active_conversation_id", None)
        if not getattr(self, "conversation_rows", None):
            return
        search_term = (
            self.conversation_search.get().strip().casefold()
            if hasattr(self, "conversation_search") else ""
        )
        rows = list(self.service.conversations(self.user["id"]))
        if search_term:
            rows = [
                row for row in rows
                if search_term in (
                    str(row["dm_name"] or "") if row["conversation_type"] == "DM"
                    else str(row["name"] or "")
                ).casefold()
            ]
        self._conversation_rows_data = rows
        try: online_ids = self.service.online_user_ids()
        except Exception: online_ids = set()
        signature = (
            tuple(sorted(online_ids)), search_term,
            active_id,
            tuple(
                (int(row["id"]), row["conversation_type"], row["name"], row["dm_name"])
                for row in rows
            ),
        )
        if signature == getattr(self, "_conversation_render_signature", None):
            return
        # Only rebuild widgets when the rendered conversation list actually changes.
        # Destroying children before checking the signature caused contacts to vanish
        # on the next periodic refresh while the cached signature stayed unchanged.
        for child in self.conversation_rows.winfo_children():
            child.destroy()
        self._conversation_ids = []
        self._conversation_render_signature = signature
        if not rows:
            tk.Label(
                self.conversation_rows,
                text="NO MATCHING CONVERSATIONS" if search_term else "NO CONVERSATIONS YET",
                bg=PANEL, fg=MUTED, font=("Consolas", 8), anchor="w",
            ).pack(fill="x", padx=12, pady=12)
            return
        for group_name, kinds in (
            ("DIRECT MESSAGES", ("DM",)),
            ("GROUPS & SQUADS", ("GROUP", "SQUAD")),
        ):
            matching = [row for row in rows if row["conversation_type"] in kinds]
            if not matching:
                continue
            tk.Label(
                self.conversation_rows, text=group_name, bg=PANEL, fg=MUTED,
                font=("Consolas", 8, "bold"), anchor="w",
            ).pack(fill="x", padx=12, pady=(7, 4))
            for row in matching:
                kind = row["conversation_type"]
                name = (
                    str(row["dm_name"] or "Unknown operator")
                    if kind == "DM" else str(row["name"] or kind.title())
                )
                conversation_id = int(row["id"])
                self._conversation_ids.append(conversation_id)
                selected = conversation_id == active_id
                card = tk.Frame(
                    self.conversation_rows,
                    bg="#183728" if selected else PANEL,
                    highlightbackground=GREEN_DIM if selected else PANEL,
                    highlightthickness=1 if selected else 0,
                    cursor="hand2",
                )
                card.pack(fill="x", padx=6, pady=2)
                avatar = tk.Label(
                    card, text=(name[:1] or "?").upper(),
                    bg=GREEN_DIM if selected else PANEL_LIGHT,
                    fg=GREEN if selected else CYAN,
                    font=("Consolas", 10, "bold"), width=3, height=2,
                )
                avatar.pack(side="left", padx=(7, 8), pady=5)
                text_frame = tk.Frame(card, bg=card["bg"])
                text_frame.pack(side="left", fill="x", expand=True, pady=6)
                title = tk.Label(
                    text_frame, text=name, bg=card["bg"], fg=TEXT,
                    font=("Consolas", 9, "bold"), anchor="w",
                )
                title.pack(fill="x")
                presence_text = ("● ONLINE" if kind == "DM" and row["dm_user_id"] is not None and int(row["dm_user_id"]) in online_ids else ("○ OFFLINE" if kind == "DM" else kind))
                presence_color = GREEN if presence_text == "● ONLINE" else (MUTED if kind == "DM" else MUTED)
                subtitle = tk.Label(
                    text_frame, text=presence_text, bg=card["bg"], fg=presence_color,
                    font=("Consolas", 7), anchor="w",
                )
                subtitle.pack(fill="x", pady=(2, 0))
                for widget in (card, avatar, text_frame, title, subtitle):
                    widget.bind(
                        "<Button-1>",
                        lambda _event, cid=conversation_id: self._toggle_conversation(cid),
                    )
                    widget.bind("<MouseWheel>", self._scroll_conversations)
                    widget.bind(
                        "<Button-4>",
                        lambda _event: self.conversation_canvas.yview_scroll(-3, "units"),
                    )
                    widget.bind(
                        "<Button-5>",
                        lambda _event: self.conversation_canvas.yview_scroll(3, "units"),
                    )
        if active_id in self._conversation_ids:
            self._conversation_ids.remove(active_id)
            self._conversation_ids.insert(0, active_id)

    def _resize_message_transcript(self, _event=None):
        self.message_canvas.configure(scrollregion=self.message_canvas.bbox("all"))

    def _scroll_conversations(self, event):
        if getattr(event, "delta", 0):
            self.conversation_canvas.yview_scroll(
                -1 * (event.delta // 120 or (1 if event.delta > 0 else -1)), "units"
            )
        return "break"

    def _scroll_message_transcript(self, event):
        if getattr(event, "delta", 0):
            self.message_canvas.yview_scroll(
                -1 * (event.delta // 120 or (1 if event.delta > 0 else -1)), "units"
            )
        return "break"

    def _update_placeholder_clock(self):
        try:
            if getattr(self, "_clock_label", None) and self._clock_label.winfo_exists():
                from datetime import datetime
                self._clock_label.configure(text=datetime.now().strftime("%H:%M:%S"))
                self._clock_label.after(1000, self._update_placeholder_clock)
        except tk.TclError:
            return

    def _show_chat_placeholder(self, text=None):
        if getattr(self, "_placeholder_frame", None):
            self._placeholder_frame.grid()
        if getattr(self, "active_channel_badge", None):
            self.active_channel_badge.pack_forget()
        for child in self.message_rows.winfo_children():
            child.destroy()
        if getattr(self, "_composer_frame", None):
            self._composer_frame.grid_remove()
        if getattr(self, "chat_title", None):
            self.chat_title.configure(text="NO CONVERSATION SELECTED")
            self.chat_subtitle.configure(text="SELECT A CHANNEL TO BEGIN", fg=MUTED)
            self.chat_avatar.configure(text="◷")
        self._active_conversation_id = None
        self._last_message_id = 0
        if getattr(self, "message_entry", None):
            self.message_entry.configure(state="disabled")
        if getattr(self, "send_button", None):
            self.send_button.configure(state="disabled")

    def leave_active_conversation(self):
        conversation_id = getattr(self, "_active_conversation_id", None)
        if conversation_id is None:
            messagebox.showinfo("No conversation selected", "Select a group or squad first.", parent=self._social_dialog)
            return
        conversation = next((row for row in self.service.conversations(self.user["id"])
                             if int(row["id"]) == int(conversation_id)), None)
        if not conversation or conversation["conversation_type"] not in ("GROUP", "SQUAD"):
            messagebox.showinfo("Cannot leave", "Only groups and squads can be left.", parent=self._social_dialog)
            return
        if not messagebox.askyesno("Leave channel", "Leave this group or squad?", parent=self._social_dialog):
            return
        try:
            self.service.leave_conversation(conversation_id, self.user["id"])
            self._show_chat_placeholder()
            self._populate_conversations()
        except Exception as exc:
            messagebox.showerror("Could not leave channel", str(exc), parent=self._social_dialog)

    def delete_active_conversation(self):
        conversation_id = getattr(self, "_active_conversation_id", None)
        if conversation_id is None:
            messagebox.showinfo("No conversation selected", "Select a group or squad first.", parent=self._social_dialog)
            return
        conversation = next((row for row in self.service.conversations(self.user["id"])
                             if int(row["id"]) == int(conversation_id)), None)
        if not conversation or conversation["conversation_type"] not in ("GROUP", "SQUAD"):
            messagebox.showinfo("Cannot delete", "Only groups and squads can be deleted.", parent=self._social_dialog)
            return
        if not messagebox.askyesno("Delete channel", "Permanently delete this group or squad and its messages?",
                                   icon="warning", parent=self._social_dialog):
            return
        try:
            self.service.delete_conversation(conversation_id, self.user["id"])
            self._show_chat_placeholder()
            self._populate_conversations()
        except Exception as exc:
            messagebox.showerror("Could not delete channel", str(exc), parent=self._social_dialog)

    def show_conversation_members(self):
        conversation_id = getattr(self, "_active_conversation_id", None)
        if conversation_id is None:
            messagebox.showinfo(
                "No conversation selected", "Select a group or squad first.",
                parent=self._social_dialog,
            )
            return
        try:
            members = self.service.conversation_members(conversation_id, self.user["id"])
        except Exception as exc:
            messagebox.showerror("Could not load members", str(exc), parent=self._social_dialog)
            return
        dialog = self._dialog("Conversation members", 420, 480)
        tk.Label(dialog, text="CHANNEL ROSTER", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 12, "bold")).pack(anchor="w", padx=16, pady=(16, 8))
        body = tk.Frame(dialog, bg=PANEL)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        if not members:
            tk.Label(body, text="No members found.", bg=PANEL, fg=MUTED,
                     font=("Consolas", 9)).pack(anchor="w", padx=12, pady=12)
        for member in members:
            name = str(member["display_name"] or member["username"])
            detail = "  //  ".join(
                value for value in (str(member["division"] or ""), str(member["rank"] or "")) if value
            )
            row = tk.Frame(body, bg=PANEL_LIGHT, padx=10, pady=8)
            row.pack(fill="x", padx=8, pady=4)
            tk.Label(row, text=name, bg=PANEL_LIGHT, fg=TEXT,
                     font=("Consolas", 10, "bold")).pack(anchor="w")
            tk.Label(row, text=detail or "LSH MEMBER", bg=PANEL_LIGHT, fg=MUTED,
                     font=("Consolas", 8)).pack(anchor="w", pady=(3, 0))

    def _append_message_bubble(self, row):
        mine = int(row.get("sender_id", -1)) == int(self.user["id"])
        outer = tk.Frame(self.message_rows, bg=BACKGROUND)
        outer.pack(fill="x", padx=8, pady=5)
        bubble = tk.Frame(
            outer,
            bg="#183728" if mine else PANEL,
            highlightbackground=GREEN_DIM if mine else PANEL_LIGHT,
            highlightthickness=1,
            padx=10, pady=7,
        )
        bubble.pack(side="right" if mine else "left", padx=(38, 0) if mine else (0, 38))
        author = "YOU" if mine else str(row["display_name"]).upper()
        tk.Label(
            bubble, text=f"{author}  //  {row['created_at']}",
            bg=bubble["bg"], fg=GREEN if mine else CYAN,
            font=("Consolas", 7, "bold"), anchor="w",
        ).pack(anchor="w", fill="x")
        tk.Label(
            bubble, text=row["message_text"], bg=bubble["bg"], fg=TEXT,
            justify="left", anchor="w", wraplength=440,
            font=("Consolas", 9),
        ).pack(anchor="w", fill="x", pady=(4, 0))
        for widget in (outer, bubble, *bubble.winfo_children()):
            widget.bind("<MouseWheel>", self._scroll_message_transcript)
            widget.bind("<Button-4>", lambda _event: self.message_canvas.yview_scroll(-3, "units"))
            widget.bind("<Button-5>", lambda _event: self.message_canvas.yview_scroll(3, "units"))

    def _toggle_conversation(self, conversation_id):
        if self._active_conversation_id == int(conversation_id):
            self._show_chat_placeholder()
            self._populate_conversations()
            return "break"
        self._load_conversation(conversation_id)
        return "break"

    def _load_conversation(self, conversation_id, show_error=True):
        if not getattr(self, "message_canvas", None):
            return
        try:
            if not self.message_canvas.winfo_exists():
                return
            conversation_id = int(conversation_id)
            changed = conversation_id != self._active_conversation_id
            if changed:
                rows = self.service.messages(conversation_id, self.user["id"])
            else:
                rows = self.service.messages_after(
                    conversation_id, self.user["id"], self._last_message_id
                )
            if changed:
                self._active_conversation_id = conversation_id
                self._last_message_id = 0
                if getattr(self, "_placeholder_frame", None):
                    self._placeholder_frame.grid_remove()
                if getattr(self, "active_channel_badge", None):
                    self.active_channel_badge.pack(side="right", padx=(8, 0))
                for child in self.message_rows.winfo_children():
                    child.destroy()
                self._composer_frame.grid()
                self._populate_conversations()
                self.message_entry.configure(state="normal")
                self.send_button.configure(state="normal")
                self.message_entry.focus_set()
                conversation = next(
                    (row for row in getattr(self, "_conversation_rows_data", [])
                     if int(row["id"]) == conversation_id),
                    None,
                )
                if conversation:
                    kind = str(conversation["conversation_type"])
                    name = (
                        str(conversation["dm_name"] or "Unknown operator")
                        if kind == "DM" else str(conversation["name"] or kind.title())
                    )
                    self.chat_title.configure(text=name.upper())
                    self.chat_subtitle.configure(text=f"{kind} // SECURE LSH CHANNEL")
                    self.chat_avatar.configure(text=(name[:2] or "LSH").upper())
            for row in rows:
                self._append_message_bubble(row)
                self._last_message_id = max(self._last_message_id, int(row["id"]))
            if rows:
                self.message_canvas.update_idletasks()
                self.message_canvas.yview_moveto(1.0)
        except tk.TclError:
            return
        except Exception as exc:
            if show_error and self._social_dialog and self._social_dialog.winfo_exists():
                messagebox.showerror(
                    "Could not load messages", str(exc), parent=self._social_dialog
                )
            elif self._social_dialog and self._social_dialog.winfo_exists():
                self.chat_subtitle.configure(
                    text=f"MESSAGES UNAVAILABLE: {exc}", fg="#FF6868"
                )

    def send_chat_message(self, _event=None):
        conversation_id = getattr(self, "_active_conversation_id", None)
        if conversation_id is None:
            return "break"
        if not self.message_entry.get().strip():
            return "break"
        try:
            self.service.send_message(
                conversation_id, self.user["id"], self.message_entry.get()
            )
            self.message_entry.delete(0, "end")
            self.service.set_typing(conversation_id, self.user["id"], False)
            self._update_notification_badge()
            self._load_conversation(conversation_id)
        except Exception as exc:
            if self._social_dialog and self._social_dialog.winfo_exists():
                messagebox.showerror("Could not send message", str(exc), parent=self._social_dialog)
        return "break"

    def _update_notification_badge(self):
        button = getattr(self, "notification_button", None)
        if not button:
            return
        try:
            count = self.service.unread_notification_count(self.user["id"])
            button.configure(text=f"NOTIFICATIONS ({count})" if count else "NOTIFICATIONS",
                             fg="#FF6868" if count else YELLOW)
        except Exception:
            pass

    def open_notifications(self):
        dialog = self._dialog("Notifications", 620, 520)
        outer = tk.Frame(dialog, bg=BACKGROUND, padx=14, pady=12)
        outer.pack(fill="both", expand=True)
        tk.Label(outer, text="INCOMING / SYSTEM NOTIFICATIONS", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 10, "bold")).pack(anchor="w", pady=(0, 8))
        rows = self.service.notifications(self.user["id"], limit=100)
        listing = tk.Listbox(outer, bg=PANEL, fg=TEXT, selectbackground=GREEN_DIM,
                             relief="flat", font=("Consolas", 9), activestyle="none")
        listing.pack(fill="both", expand=True)
        for row in rows:
            status = "NEW" if not row["read_at"] else "READ"
            listing.insert("end", f"[{status}] {row['created_at']} // {row['title']}")
        detail = tk.Text(outer, height=5, bg=PANEL, fg=TEXT, insertbackground=GREEN,
                         relief="flat", wrap="word", font=("Consolas", 9))
        detail.pack(fill="x", pady=(8, 0))
        def show_detail(_event=None):
            selection = listing.curselection()
            if not selection:
                return
            row = rows[selection[0]]
            detail.configure(state="normal")
            detail.delete("1.0", "end")
            detail.insert("1.0", f"{row['title']}\n{row['body']}\nCategory: {row['category']}\nCreated: {row['created_at']}")
            detail.configure(state="disabled")
        listing.bind("<<ListboxSelect>>", show_detail)
        def mark_read():
            selected = listing.curselection()
            ids = [int(rows[i]["id"]) for i in selected] if selected else None
            self.service.mark_notifications_read(self.user["id"], ids)
            dialog.destroy()
            self._update_notification_badge()
        self._button(outer, "MARK SELECTED READ  /  NONE = ALL", mark_read, GREEN).pack(anchor="e", pady=(8, 0))
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)

    def _typing_key_release(self, event=None):
        if event and getattr(event, "keysym", "") in ("Return", "Escape", "Tab"):
            return
        conversation_id = getattr(self, "_active_conversation_id", None)
        if conversation_id is not None:
            try:
                self.service.set_typing(conversation_id, self.user["id"], bool(self.message_entry.get().strip()))
            except Exception:
                pass

    def _typing_focus_out(self, _event=None):
        conversation_id = getattr(self, "_active_conversation_id", None)
        if conversation_id is not None:
            try:
                self.service.set_typing(conversation_id, self.user["id"], False)
            except Exception:
                pass

    def open_player_economy(self):
        dialog = self._dialog("Resources / Data / Arsenal", 780, 650)
        outer = tk.Frame(dialog, bg=BACKGROUND, padx=14, pady=12)
        outer.pack(fill="both", expand=True)
        balance = self.service.economy_balances(self.user["id"])
        tk.Label(outer, text=f"OPERATOR: {balance['display_name']}  //  CREDIT GRADE: {balance['credit_grade']}\nRESOURCES: {balance['resources_balance']}     DATA: {balance['data_balance']}",
                 bg=BACKGROUND, fg=GREEN, justify="left", font=("Consolas", 10, "bold")).pack(anchor="w", pady=(0, 10))
        tk.Label(outer, text="AVAILABLE ARSENAL — ACQUIRE ITEMS WITH RESOURCES / DATA", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 9, "bold")).pack(anchor="w")
        listing = tk.Listbox(outer, bg=PANEL, fg=TEXT, selectbackground=GREEN_DIM, relief="flat",
                             font=("Consolas", 9), activestyle="none", height=12)
        listing.pack(fill="both", expand=True, pady=(6, 8))
        items = list(self.service.arsenal_items())
        tier_grades = self.service.arsenal_tier_grade_requirements()
        for item in items:
            item_grade = str(item["required_grade"]).upper()
            tier_grade = tier_grades.get(int(item["tier"]), "RECRUTA")
            effective_grade = max((item_grade, tier_grade), key=lambda grade: self.service.CREDIT_GRADES.index(grade))
            listing.insert("end", f"T{item['tier']} // {item['name']} // grade {effective_grade} // R{item['resource_cost']} D{item['data_cost']}")
        tk.Label(outer, text="MY LOADOUT", bg=BACKGROUND, fg=CYAN, font=("Consolas", 9, "bold")).pack(anchor="w")
        loadout = tk.Listbox(outer, bg=PANEL, fg=TEXT, selectbackground=GREEN_DIM, relief="flat",
                             font=("Consolas", 9), activestyle="none", height=5)
        loadout.pack(fill="both", expand=True, pady=(6, 8))
        def refresh_loadout():
            loadout.delete(0, "end")
            for item in self.service.user_loadout(self.user["id"]):
                loadout.insert("end", f"#{item['id']} // T{item['tier']} {item['name']} x{item['quantity']}")
        def acquire():
            selected = listing.curselection()
            if not selected:
                return
            try:
                self.service.acquire_arsenal_item(self.user["id"], items[selected[0]]["id"])
                refresh_loadout()

            except Exception as exc:
                messagebox.showerror("Arsenal", str(exc), parent=dialog)
        def release():
            selected = loadout.curselection()
            if not selected:
                return
            row = self.service.user_loadout(self.user["id"])[selected[0]]
            if self.service.release_arsenal_item(self.user["id"], row["id"]):
                refresh_loadout()
        preset_row = tk.Frame(outer, bg=BACKGROUND)
        preset_row.pack(fill="x", pady=(0, 6))
        def save_standard():
            try:
                count = self.service.save_standard_loadout(self.user["id"])
                preset_status.configure(text=f"STANDARD LOADOUT SAVED // {count} ITEMS")
            except Exception as exc:
                messagebox.showerror("Standard loadout", str(exc), parent=dialog)
        def apply_standard():
            try:
                count = self.service.apply_standard_loadout(self.user["id"])
                refresh_loadout()
                preset_status.configure(text=f"STANDARD LOADOUT APPLIED // {count} ITEMS")
            except Exception as exc:
                messagebox.showerror("Standard loadout", str(exc), parent=dialog)
        self._button(preset_row, "SAVE CURRENT AS STANDARD", save_standard, CYAN).pack(side="left")
        self._button(preset_row, "APPLY STANDARD LOADOUT", apply_standard, GREEN).pack(side="left", padx=(6, 0))
        preset_status = tk.Label(outer, text="STANDARD LOADOUT PRESET", bg=BACKGROUND, fg=MUTED,
                                 font=("Consolas", 8, "bold"))
        preset_status.pack(anchor="w", pady=(0, 6))
        controls = tk.Frame(outer, bg=BACKGROUND)
        controls.pack(fill="x")
        self._button(controls, "ACQUIRE SELECTED", acquire, GREEN).pack(side="left", padx=(0, 6))
        self._button(controls, "REMOVE FROM LOADOUT", release, YELLOW).pack(side="left")
        refresh_loadout()
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)

    def manage_economy_arsenal(self):
        if not self.admin:
            messagebox.showerror("Access denied", "Administrator privileges are required.", parent=self.window)
            return
        dialog = self._dialog("Economy / Arsenal Administration", 900, 760)
        outer = tk.Frame(dialog, bg=BACKGROUND, padx=14, pady=12)
        outer.pack(fill="both", expand=True)
        tk.Label(outer, text="RESOURCES / DATA BALANCE ADJUSTMENTS", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 10, "bold")).pack(anchor="w")
        accounts = list(self.service.economy_balances())
        people = tk.Listbox(outer, bg=PANEL, fg=TEXT, selectbackground=GREEN_DIM, relief="flat", height=6,
                            font=("Consolas", 9), activestyle="none")
        people.pack(fill="x", pady=(6, 8))
        for account in accounts:
            people.insert("end", f"{account['display_name']} // {account['credit_grade']} // R{account['resources_balance']} D{account['data_balance']}")
        form = tk.Frame(outer, bg=PANEL, padx=10, pady=8)
        form.pack(fill="x")
        currency = tk.StringVar(value="RESOURCES")
        self._option_menu(form, currency, "RESOURCES", "DATA").pack(side="left", padx=4)
        amount = tk.Entry(form, bg=BACKGROUND, fg=TEXT, insertbackground=GREEN, relief="flat", width=10)
        amount.insert(0, "10")
        amount.pack(side="left", padx=4, ipady=5)
        reason = tk.Entry(form, bg=BACKGROUND, fg=TEXT, insertbackground=GREEN, relief="flat")
        reason.insert(0, "GM adjustment")
        reason.pack(side="left", fill="x", expand=True, padx=4, ipady=5)
        def adjust():
            selected = people.curselection()
            if not selected:
                messagebox.showinfo("Economy", "Select an operator first.", parent=dialog); return
            try:
                value = int(amount.get().strip())
                self.service.adjust_economy(accounts[selected[0]]["id"], currency.get(), value, reason.get(), self.user["id"])
                messagebox.showinfo("Economy", "Balance adjustment saved.", parent=dialog)
                dialog.destroy()
                self.manage_economy_arsenal()
            except Exception as exc:
                messagebox.showerror("Economy", str(exc), parent=dialog)
        self._button(form, "APPLY +/-", adjust, GREEN).pack(side="right", padx=4)
        tk.Label(outer, text="ARSENAL CATALOGUE", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 10, "bold")).pack(anchor="w", pady=(12, 4))
        catalog = list(self.service.arsenal_items(include_inactive=True))
        catalog_list = tk.Listbox(outer, bg=PANEL, fg=TEXT, selectbackground=GREEN_DIM, relief="flat", height=5,
                                  font=("Consolas", 9), activestyle="none")
        catalog_list.pack(fill="x", pady=(0, 6))
        for item in catalog:
            catalog_list.insert("end", f"{'ON' if item['active'] else 'OFF'} // T{item['tier']} // {item['name']} // {item['required_grade']} // R{item['resource_cost']} D{item['data_cost']}")
        grid = tk.Frame(outer, bg=BACKGROUND)
        grid.pack(fill="x")
        fields = {}
        specs = (("name", "Item name", "Field Kit"), ("description", "Description", "General-purpose kit"),
                 ("tier", "Catalogue tier (access is configured by tier)", "1"),
                 ("resources", "Resource cost", "0"), ("data", "Data cost", "0"))
        for index, (key, label, default) in enumerate(specs):
            cell = tk.Frame(grid, bg=BACKGROUND)
            cell.grid(row=index // 2, column=index % 2, sticky="ew", padx=4, pady=3)
            grid.columnconfigure(index % 2, weight=1)
            tk.Label(cell, text=label, bg=BACKGROUND, fg=MUTED, font=("Consolas", 8)).pack(anchor="w")
            entry = tk.Entry(cell, bg=PANEL, fg=TEXT, insertbackground=GREEN, relief="flat")
            entry.insert(0, default)
            entry.pack(fill="x", ipady=5)
            fields[key] = entry
        active_var = tk.IntVar(value=1)
        tk.Checkbutton(grid, text="ACTIVE", variable=active_var, bg=BACKGROUND, fg=GREEN, selectcolor=PANEL,
                       activebackground=BACKGROUND).grid(row=4, column=0, sticky="w", padx=4, pady=4)
        def save_item():
            try:
                selected = catalog_list.curselection()
                item_id = catalog[selected[0]]["id"] if selected else None
                selected_tier = int(fields["tier"].get())
                tier_grade = self.service.arsenal_tier_grade_requirements()[selected_tier]
                self.service.save_arsenal_item(fields["name"].get(), fields["description"].get(), selected_tier,
                    tier_grade, active_var.get(), fields["resources"].get(), fields["data"].get(),
                    2147483647, self.user["id"], item_id=item_id)
                messagebox.showinfo("Arsenal", "Item saved.", parent=dialog)
                dialog.destroy(); self.manage_economy_arsenal()
            except Exception as exc:
                messagebox.showerror("Arsenal", str(exc), parent=dialog)
        def load_item(_event=None):
            selected = catalog_list.curselection()
            if not selected: return
            item = catalog[selected[0]]
            for key, value in (("name",item["name"]),("description",item["description"]),("tier",item["tier"]),
                               ("resources",item["resource_cost"]),("data",item["data_cost"])):
                fields[key].delete(0,"end"); fields[key].insert(0,str(value))
            active_var.set(int(item["active"]))
        catalog_list.bind("<<ListboxSelect>>", load_item)
        self._button(outer, "SAVE ITEM / UPDATE SELECTED", save_item, GREEN).pack(anchor="e", pady=(8, 4))
        self._button(outer, "CONFIGURE CREDIT GRADE BY TIER", self.edit_grade_loadout_profiles, CYAN).pack(anchor="e", pady=(2, 4))
        tk.Label(outer, text="LOADOUT RULE: no weight, tier-count, or per-item quantity caps. Each tier has one configurable minimum credit grade inherited by all its items. Purchases also require sufficient Resources / Data.",
                 bg=BACKGROUND, fg=MUTED, font=("Consolas", 8), wraplength=680,
                 justify="left").pack(anchor="w", pady=(8, 0))
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)

    def edit_grade_loadout_profiles(self):
        dialog = self._dialog("Arsenal tier access // credit grade", 660, 390)
        outer = tk.Frame(dialog, bg=BACKGROUND, padx=14, pady=12)
        outer.pack(fill="both", expand=True)
        tk.Label(outer, text="MINIMUM CREDIT GRADE REQUIRED BY ITEM TIER", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 10, "bold")).pack(anchor="w", pady=(0, 8))
        tk.Label(outer, text="These are the only credit-grade access thresholds: every item in a tier inherits that tier's minimum. They are not inventory limits. There are no weight, tier-count, or quantity caps.",
                 bg=BACKGROUND, fg=MUTED, font=("Consolas", 8), wraplength=620, justify="left").pack(anchor="w", pady=(0, 14))
        saved = self.service.arsenal_tier_grade_requirements()
        choices = {}
        for tier in range(1, 6):
            row = tk.Frame(outer, bg=PANEL, padx=10, pady=7)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=f"TIER {tier}", bg=PANEL, fg=GREEN, font=("Consolas", 9, "bold"), width=12, anchor="w").pack(side="left")
            variable = tk.StringVar(value=saved[tier])
            menu = tk.OptionMenu(row, variable, *self.service.CREDIT_GRADES)
            menu.configure(bg=BACKGROUND, fg=TEXT, activebackground=PANEL_LIGHT, activeforeground=GREEN,
                           highlightthickness=0, relief="flat", bd=0, width=24)
            menu.pack(side="left", padx=8)
            choices[tier] = variable
        def save_profiles():
            try:
                for tier, variable in choices.items():
                    self.service.set_arsenal_tier_grade_requirement(tier, variable.get(), self.user["id"])
                messagebox.showinfo("Arsenal access", "Tier credit-grade requirements saved.", parent=dialog)
                dialog.destroy()
            except Exception as exc:
                messagebox.showerror("Arsenal access", str(exc), parent=dialog)
        self._button(outer, "SAVE TIER REQUIREMENTS", save_profiles, GREEN).pack(anchor="e", pady=(12, 0))
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)

    def manage_enemy_registry(self):
        dialog = self._dialog("Enemy register // catalogue", 650, 560)
        outer = tk.Frame(dialog, bg=BACKGROUND, padx=14, pady=12)
        outer.pack(fill="both", expand=True)
        tk.Label(outer, text="REGISTER ENEMIES, VEHICLES, AND SUPERNATURAL ENTITIES", bg=PANEL, fg=CYAN,
                 font=("Consolas", 10, "bold"), padx=8, pady=8).pack(fill="x")
        listing = tk.Listbox(outer, height=8, bg=PANEL, fg=TEXT, selectbackground=GREEN_DIM, relief="flat")
        listing.pack(fill="both", expand=True, pady=(8, 8))
        rows = []
        def refresh():
            listing.delete(0, tk.END); rows.clear()
            for row in self.service.enemy_registry():
                rows.append(int(row["id"]))
                listing.insert(tk.END, f"{row['name']}  //  {row['category']}  //  {row['equipment']}")
        fields = {}
        for key, label in (("name", "NAME"), ("equipment", "EQUIPMENT / WEAPONS"), ("notes", "NOTES")):
            tk.Label(outer, text=label, bg=BACKGROUND, fg=CYAN, font=("Consolas", 8, "bold")).pack(anchor="w")
            entry = tk.Entry(outer, bg=PANEL, fg=TEXT, insertbackground=GREEN, relief="flat")
            entry.pack(fill="x", ipady=4, pady=(1, 4)); fields[key] = entry
        category = tk.StringVar(value="ARMED")
        menu = tk.OptionMenu(outer, category, "ARMED", "VEHICLE", "SUPERHUMAN", "OTHER")
        menu.configure(bg=PANEL, fg=TEXT, activebackground=PANEL_LIGHT, activeforeground=GREEN, relief="flat", bd=0)
        menu.pack(anchor="w", pady=(2, 8))
        def save():
            try:
                self.service.save_enemy(fields["name"].get(), category.get(), fields["equipment"].get(), fields["notes"].get(), self.user["id"])
                refresh()
            except Exception as exc: messagebox.showerror("Enemy register", str(exc), parent=dialog)
        def delete():
            selected = listing.curselection()
            if not selected: return
            try: self.service.delete_enemy(rows[selected[0]], self.user["id"]); refresh()
            except Exception as exc: messagebox.showerror("Enemy register", str(exc), parent=dialog)
        actions = tk.Frame(outer, bg=BACKGROUND); actions.pack(fill="x")
        self._button(actions, "SAVE / UPDATE ENTRY", save).pack(side="left")
        self._button(actions, "DELETE SELECTED", delete, YELLOW).pack(side="left", padx=6)
        self._button(actions, "CLOSE", dialog.destroy, CYAN).pack(side="right")
        refresh()
        dialog.grab_set()
        self.window.wait_window(dialog)

    def create_bank_mission(self):
        if not self.admin:
            messagebox.showerror("Administrator privileges required", "Only administrators can create or edit mission templates.", parent=self.window)
            return
        dialog = self._dialog("Mission bank // authoring", 1080, 820)
        outer = tk.Frame(dialog, bg=BACKGROUND, padx=16, pady=12)
        outer.pack(fill="both", expand=True)
        bank_frame = tk.Frame(outer, bg=PANEL, padx=8, pady=6)
        bank_frame.pack(fill="x", pady=(0, 8))
        tk.Label(bank_frame, text="EXISTING BANK ENTRIES", bg=PANEL, fg=CYAN,
                 font=("Consolas", 9, "bold")).pack(anchor="w")
        bank_list = tk.Listbox(bank_frame, height=3, bg=BACKGROUND, fg=TEXT,
                               selectbackground=GREEN_DIM, relief="flat",
                               font=("Consolas", 9), activestyle="none")
        bank_list.pack(side="left", fill="x", expand=True, pady=(5, 0))
        bank_ids = []

        def refresh_bank_list():
            bank_list.delete(0, tk.END)
            bank_ids.clear()
            for item in self.service.mission_bank():
                bank_ids.append(int(item["id"]))
                bank_list.insert(tk.END, f"#{item['id']}  [{item['danger']}]  {item['title']}")

        def delete_bank_entry():
            selection = bank_list.curselection()
            if not selection:
                messagebox.showinfo("Mission bank", "Select a bank entry to delete.", parent=dialog)
                return
            mission_id = bank_ids[selection[0]]
            if not messagebox.askyesno(
                "Delete bank entry", "Delete this template from future operation selection?\n"
                "Already-created missions will remain unchanged.", parent=dialog
            ):
                return
            try:
                self.service.delete_bank_mission(mission_id, self.user["id"])
                refresh_bank_list()
            except Exception as exc:
                messagebox.showerror("Could not delete mission", str(exc), parent=dialog)

        self._button(bank_frame, "DELETE", delete_bank_entry, YELLOW).pack(side="right", padx=(8, 0), pady=(5, 0))
        self._button(bank_frame, "LOAD / EDIT", lambda: load_bank_entry(), CYAN).pack(side="right", padx=(8, 0), pady=(5, 0))
        refresh_bank_list()
        preview_panel = tk.Frame(outer, bg=PANEL, padx=10, pady=8, width=300)
        preview_panel.pack(side="right", fill="y", padx=(10, 0))
        preview_panel.pack_propagate(False)
        tk.Label(preview_panel, text="PLAYER WEBHOOK PREVIEW", bg=PANEL, fg=CYAN,
                 font=("Consolas", 9, "bold")).pack(anchor="w")
        preview_scroll = tk.Canvas(preview_panel, bg=BACKGROUND, highlightthickness=0, bd=0)
        preview_scroll.pack(fill="both", expand=True, pady=(6, 6))
        preview_inner = tk.Frame(preview_scroll, bg=BACKGROUND)
        preview_window = preview_scroll.create_window((0, 0), window=preview_inner, anchor="nw")
        preview_inner.bind("<Configure>", lambda _e: preview_scroll.configure(scrollregion=preview_scroll.bbox("all")))
        preview_scroll.bind("<Configure>", lambda e: preview_scroll.itemconfigure(preview_window, width=e.width))
        tk.Label(preview_panel, text="Preview is local only; saving sends the template to the developer webhook.",
                 bg=PANEL, fg=MUTED, font=("Consolas", 8), wraplength=270, justify="left").pack(anchor="w")
        def refresh_webhook_preview():
            try:
                from .discord_webhooks import build_payload
            except ImportError:
                from discord_webhooks import build_payload
            def current_value(key):
                widget = entries.get(key)
                if widget is None: return ""
                return widget.get("1.0", "end-1c") if isinstance(widget, tk.Text) else widget.get()
            payload = build_payload("mission_available", {
                "title": current_value("title"), "description": current_value("description"),
                "danger": {"BAIXO":"LOW", "MÉDIO":"MEDIUM", "ALTO":"HIGH", "ALTÍSSIMO":"EXTREME"}.get(choices["danger"].get(), "MEDIUM"),
                "threats": current_value("threats"), "recommended_team": current_value("recommended_team"),
                "intel": current_value("intel"), "inferential_report": current_value("inferential_report"),
                "rewards": current_value("rewards"),
                "relocation_risk": {"BAIXO":"LOW", "MÉDIO":"MEDIUM", "ALTO":"HIGH", "ALTÍSSIMO":"EXTREME"}.get(choices["relocation_risk"].get(), "LOW"),
                "enemy_entries_json": __import__("json").dumps((selected_enemy_data()[2] if all(
                    (not var.get()) or (qty.get().strip().isdigit() and int(qty.get().strip()) >= 1)
                    for enemy_id, var in enemy_vars.items() for qty in [enemy_qty_entries[enemy_id]]
                ) else []), ensure_ascii=False),
                "image_url": image_entries.get("image_url").get(),
                "thumbnail_url": image_entries.get("thumbnail_url").get(),
            })
            for child in preview_inner.winfo_children(): child.destroy()
            tk.Label(preview_inner, text="LSH OPERATIONS  •  MESSAGE", bg=BACKGROUND, fg="#FFFFFF",
                     font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x", pady=(0, 4))
            for line in payload.get("content", "").splitlines():
                if line.strip():
                    tk.Label(preview_inner, text=line, bg=BACKGROUND, fg="#DCDDDE", wraplength=260,
                             justify="left", anchor="w", font=("Segoe UI", 8)).pack(fill="x", pady=1)
            embed = (payload.get("embeds") or [{}])[0]
            card = tk.Frame(preview_inner, bg="#2B2D31", highlightbackground="#ED4245", highlightthickness=0, padx=10, pady=8)
            card.pack(fill="x", pady=(8, 4))
            tk.Label(card, text="CCTV  •  MISSION REPORT", bg="#2B2D31", fg="#B5BAC1",
                     font=("Segoe UI", 8), anchor="w").pack(fill="x")
            tk.Label(card, text=embed.get("title", "Mission title") or "Mission title", bg="#2B2D31", fg="#FFFFFF",
                     font=("Segoe UI", 10, "bold"), anchor="w", justify="left", wraplength=245).pack(fill="x", pady=(5, 5))
            for paragraph in embed.get("description", "").split("\n"):
                if not paragraph.strip():
                    tk.Frame(card, bg="#2B2D31", height=3).pack(fill="x")
                    continue
                tk.Label(card, text=paragraph.replace("**", "").replace("```diff", "").replace("```", ""),
                         bg="#2B2D31", fg="#DBDEE1", font=("Segoe UI", 8), anchor="w", justify="left",
                         wraplength=245).pack(fill="x", pady=1)
            if embed.get("image"):
                tk.Label(card, text="[ EMBED IMAGE ]\n" + embed["image"].get("url", ""), bg="#202225", fg="#B5BAC1",
                         font=("Segoe UI", 8), wraplength=240, justify="left", padx=6, pady=8).pack(fill="x", pady=(6, 2))
            if embed.get("thumbnail"):
                tk.Label(card, text="Thumbnail URL: " + embed["thumbnail"].get("url", ""), bg="#2B2D31", fg="#B5BAC1",
                         font=("Segoe UI", 7), wraplength=240, justify="left").pack(fill="x", pady=(4, 0))
            tk.Label(card, text=embed.get("footer", {}).get("text", ""), bg="#2B2D31", fg="#949BA4",
                     font=("Segoe UI", 7), anchor="w", wraplength=245, justify="left").pack(fill="x", pady=(7, 0))
        self._button(preview_panel, "REFRESH PREVIEW", refresh_webhook_preview, CYAN).pack(fill="x", pady=(0, 6))
        canvas = tk.Canvas(outer, bg=BACKGROUND, highlightthickness=0)
        scrollbar = LSHScrollbar(outer, command=canvas.yview)
        form = tk.Frame(canvas, bg=BACKGROUND)
        form.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=form, anchor="nw", tags=("form",))
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure("form", width=e.width))
        entries = {}
        for key, label, multiline, height in (
            ("title", "Mission title", False, 0),
            ("description", "Mission briefing / objective", True, 4),
            ("threats", "PERICULOSIDADE / THREATS — one item per line", True, 3),
            ("recommended_team", "RECOMMENDED TEAM SIZE (e.g. 1 agent / 2–3 agents / squad)", True, 2),
            ("intel", "Recon report / observed findings", True, 3),
            ("inferential_report", "Inferential report / analyst assessment", True, 3),
            ("rewards", "Rewards — list each reward on its own line", True, 3),
        ):
            if key == "intel":
                tk.Frame(form, bg=CYAN, height=1).pack(fill="x", pady=(12, 5))
                tk.Label(form, text="AFTER MISSION // REPORT, INFERENCE & REWARDS", bg=PANEL, fg=YELLOW,
                         font=("Consolas", 10, "bold"), padx=7, pady=6).pack(fill="x", pady=(0, 5))
            label_row = tk.Frame(form, bg=BACKGROUND)
            label_row.pack(fill="x", pady=(6, 2))
            tk.Label(label_row, text=label, bg=BACKGROUND, fg=CYAN,
                     font=("Consolas", 9, "bold")).pack(side="left", anchor="w")
            widget = tk.Text(form, height=height, bg=PANEL, fg=TEXT,
                             insertbackground=GREEN, relief="flat", wrap="word",
                             font=("Consolas", 9)) if multiline else (
                tk.Entry(form, bg=PANEL, fg=TEXT, insertbackground=GREEN, relief="flat")
            )
            if multiline and key in ("threats", "intel", "inferential_report", "rewards"):
                def add_line(target=widget):
                    target.insert("insert", "\n")
                    target.focus_set()
                self._button(label_row, "+ LINE", add_line, GREEN).pack(side="right", padx=(6, 0))
            widget.pack(fill="x", ipady=5 if not multiline else 0)
            entries[key] = widget
        tk.Label(form, text="RECON REGISTER // SELECT ENTITIES AND SET QUANTITY", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 9, "bold")).pack(anchor="w", pady=(8, 2))
        enemy_rows = []
        enemy_vars = {}
        enemy_qty_entries = {}
        enemy_register_frame = tk.Frame(form, bg=PANEL, padx=5, pady=4)
        enemy_register_frame.pack(fill="x")
        def refresh_enemy_choices(selected_quantities=None):
            selected_quantities = selected_quantities or {}
            for child in enemy_register_frame.winfo_children(): child.destroy()
            enemy_rows.clear(); enemy_vars.clear(); enemy_qty_entries.clear()
            for enemy in self.service.enemy_registry():
                enemy_id = int(enemy["id"])
                row = tk.Frame(enemy_register_frame, bg=PANEL)
                row.pack(fill="x", pady=2)
                variable = tk.BooleanVar(value=enemy_id in selected_quantities)
                tk.Checkbutton(row, text=f"{enemy['name']}  //  {enemy['category']}", variable=variable,
                               bg=PANEL, fg=TEXT, selectcolor=BACKGROUND, activebackground=PANEL,
                               activeforeground=GREEN, anchor="w").pack(side="left", fill="x", expand=True)
                tk.Label(row, text="QTY", bg=PANEL, fg=MUTED, font=("Consolas", 8)).pack(side="left", padx=(6, 3))
                quantity = tk.Entry(row, width=5, bg=BACKGROUND, fg=TEXT, insertbackground=GREEN,
                                    relief="flat", justify="center")
                quantity.insert(0, str(max(1, int(selected_quantities.get(enemy_id, 1)))))
                quantity.pack(side="right", ipady=3)
                enemy_rows.append(enemy_id); enemy_vars[enemy_id] = variable; enemy_qty_entries[enemy_id] = quantity
        def selected_enemy_data():
            ids, quantities, snapshots = [], {}, []
            for enemy in self.service.enemy_registry():
                enemy_id = int(enemy["id"])
                if not enemy_vars.get(enemy_id) or not enemy_vars[enemy_id].get(): continue
                try: quantity = int(enemy_qty_entries[enemy_id].get())
                except (ValueError, TypeError): raise ValueError(f"Enter a whole-number quantity for {enemy['name']}.")
                if quantity < 1: raise ValueError(f"Quantity for {enemy['name']} must be at least 1.")
                ids.append(enemy_id); quantities[enemy_id] = quantity
                snapshots.append({"name": enemy["name"], "category": enemy["category"], "equipment": enemy["equipment"],
                                  "notes": enemy["notes"], "quantity": quantity})
            return ids, quantities, snapshots
        refresh_enemy_choices()
        self._button(form, "MANAGE ENEMY REGISTER", lambda: (self.manage_enemy_registry(), refresh_enemy_choices()), CYAN).pack(anchor="w", pady=(4, 8))
        count_entries = {}  # Numeric recon categories are intentionally removed.
        image_entries = {}
        for key, label in (("image_url", "DISCORD EMBED IMAGE URL"), ("thumbnail_url", "DISCORD EMBED THUMBNAIL URL")):
            tk.Label(form, text=label, bg=BACKGROUND, fg=CYAN, font=("Consolas", 9, "bold")).pack(anchor="w", pady=(5, 2))
            entry = tk.Entry(form, bg=PANEL, fg=TEXT, insertbackground=GREEN, relief="flat")
            entry.pack(fill="x", ipady=4)
            image_entries[key] = entry

        choices = {}
        risk_labels = {"LOW": "BAIXO", "MEDIUM": "MÉDIO", "HIGH": "ALTO", "EXTREME": "ALTÍSSIMO"}
        for key, label, default in (("danger", "PERICULOSIDADE", "MEDIUM"),
                                    ("relocation_risk", "RISCO DE REALOCAÇÃO (DADO DO BANCO)", "LOW")):
            tk.Label(form, text=label, bg=BACKGROUND, fg=CYAN,
                     font=("Consolas", 9, "bold")).pack(anchor="w", pady=(8, 2))
            variable = tk.StringVar(value=risk_labels[default])
            menu = tk.OptionMenu(form, variable, *risk_labels.values())
            menu.configure(bg=PANEL, fg=TEXT, activebackground=PANEL_LIGHT, activeforeground=GREEN,
                           highlightthickness=1, highlightbackground=GREEN_DIM, relief="flat", bd=0)
            menu["menu"].delete(0, "end")
            for risk in RISKS:
                menu["menu"].add_command(label=risk_labels[risk], command=lambda val=risk, var=variable: var.set(risk_labels[val]))
            menu.pack(anchor="w")
            choices[key] = variable
        editing = {"id": None}
        def load_bank_entry(_event=None):
            selection = bank_list.curselection()
            if not selection:
                messagebox.showinfo("Mission template", "Select a template from the list first.", parent=dialog)
                return
            item = self.service.bank_mission_details(bank_ids[selection[0]])
            if not item: return
            editing["id"] = int(item["id"])
            for key, widget in entries.items():
                content = str(item.get(key) or "")
                if isinstance(widget, tk.Text): widget.delete("1.0", "end"); widget.insert("1.0", content)
                else: widget.delete(0, "end"); widget.insert(0, content)
            for key in ("danger", "relocation_risk"):
                choices[key].set(risk_labels.get(str(item.get(key) or "LOW").upper(), "BAIXO"))
            for key, widget in image_entries.items():
                widget.delete(0, "end"); widget.insert(0, str(item.get(key) or ""))
            try: saved_enemies = __import__("json").loads(item.get("enemy_entries_json") or "[]")
            except (ValueError, TypeError): saved_enemies = []
            quantities_by_id = {}
            registry = self.service.enemy_registry()
            for enemy in registry:
                saved = next((entry for entry in saved_enemies if isinstance(entry, dict) and entry.get("name") == enemy["name"]), None)
                if saved: quantities_by_id[int(enemy["id"])] = max(1, int(saved.get("quantity") or 1))
            refresh_enemy_choices(quantities_by_id)
            for enemy_id in quantities_by_id: enemy_vars[enemy_id].set(True)
            save_button.configure(text="UPDATE MISSION TEMPLATE")

        tk.Label(form, text=f"Mission bank entries available: {len(self.service.mission_bank())}",
                 bg=BACKGROUND, fg=MUTED, font=("Consolas", 8)).pack(anchor="w", pady=(8, 0))

        def value(key):
            widget = entries[key]
            return widget.get("1.0", "end-1c") if isinstance(widget, tk.Text) else widget.get()

        def save():
            try:
                args = dict(
                    title=value("title"), description=value("description"), danger={v:k for k,v in risk_labels.items()}[choices["danger"].get()],
                    threats=value("threats"), recommended_team=value("recommended_team"), intel=value("intel"),
                    rewards=value("rewards"), actor_id=self.user["id"],
                    relocation_risk={v:k for k,v in risk_labels.items()}[choices["relocation_risk"].get()], inferential_report=value("inferential_report"),
                    enemy_ids=selected_enemy_data()[0], enemy_quantities=selected_enemy_data()[1],
                    recon_vehicle_count=0, recon_armed_count=0, recon_superhuman_count=0,
                    image_url=image_entries["image_url"].get(), thumbnail_url=image_entries["thumbnail_url"].get(),
                )
                if editing["id"]:
                    mission_id = self.service.update_bank_mission(editing["id"], **args)
                    event_label = "Mission template updated"
                else:
                    mission_id = self.service.create_bank_mission(**args)
                    event_label = "Mission template created"
                send_webhook("mission_template_saved", {
                    "title": args["title"], "description": args["description"],
                    "danger": args["danger"], "relocation_risk": args["relocation_risk"],
                    "rewards": args["rewards"], "mission_id": mission_id,
                    "status": event_label,
                }, channel="developer")
                dialog.destroy()
                if not getattr(self, "_standalone_admin_tool", False):
                    self.refresh()

            except Exception as exc:
                messagebox.showerror("Could not save mission", str(exc), parent=dialog)

        actions = tk.Frame(form, bg=BACKGROUND)
        actions.pack(fill="x", pady=(12, 8))
        save_button = self._button(actions, "SAVE MISSION TEMPLATE", save)
        save_button.pack(side="right")
        def new_template():
            editing["id"] = None
            bank_list.selection_clear(0, "end")
            for widget in entries.values():
                if isinstance(widget, tk.Text): widget.delete("1.0", "end")
                else: widget.delete(0, "end")
            choices["danger"].set("MÉDIO"); choices["relocation_risk"].set("BAIXO")
            for widget in image_entries.values(): widget.delete(0, "end")
            refresh_enemy_choices()
            save_button.configure(text="SAVE MISSION TEMPLATE")
        self._button(actions, "NEW TEMPLATE", new_template, CYAN).pack(side="left")

    def close_operation(self):
        def close():
            try:
                self.service.close_operation(self.user["id"])
                self.refresh()
            except Exception as exc:
                messagebox.showerror("Could not close operation", str(exc), parent=self.window)
        self._confirm_window(
            "CLOSE OPERATION", "END ACTIVE OPERATION",
            "This closes the current operation for everyone. Unspent player BP expires, and the next operation will run mission relocation and cooldown checks.",
            "CLOSE OPERATION", YELLOW, close,
            details="STATUS  //  ACTIVE → CLOSED\nNEXT  //  RELOCATION + NEW BRIEFING",
        )

    def create_mission(self):
        """Compatibility entry point: mission authoring is global, never plot-bound."""
        self.create_bank_mission()

    def edit_settings(self):
        settings = self.service.settings()
        dialog = self._dialog("Point settings", 620, 500)
        form = tk.Frame(dialog, bg=BACKGROUND, padx=16, pady=14)
        form.pack(fill="both", expand=True)
        entries = {}
        for key, label in SETTING_LABELS.items():
            if key in ("auto_recon_cost", "manual_recon_cost"):
                continue  # Recon costs are intentionally fixed at 1 BP.
            tk.Label(form, text=label, bg=BACKGROUND, fg=CYAN,
                     font=("Consolas", 9, "bold")).pack(anchor="w", pady=(8, 3))
            entry = tk.Entry(form, bg=PANEL, fg=TEXT, insertbackground=GREEN, relief="flat")
            entry.insert(0, str(settings[key]))
            entry.pack(fill="x", ipady=5)
            entries[key] = entry

        def save():
            try:
                self.service.save_settings(
                    {key: entry.get() for key, entry in entries.items()}, self.user["id"]
                )
                dialog.destroy()
                messagebox.showinfo("Saved", "Operation point and relocation settings saved.", parent=self.window)
            except Exception as exc:
                messagebox.showerror("Could not save settings", str(exc), parent=dialog)

        self._button(form, "SAVE SETTINGS", save).pack(anchor="e", pady=(14, 0))

    def edit_npc_points(self):
        rows = list(self.service.npc_point_balances())
        dialog = self._dialog("NPC point balances", 520, 440)
        tk.Label(
            dialog, text="NPC base-point balances start at zero. Save any number of entries.",
            bg=BACKGROUND, fg=MUTED, font=("Consolas", 9), wraplength=480,
        ).pack(anchor="w", padx=16, pady=(14, 8))
        entries = []
        list_frame = tk.Frame(dialog, bg=BACKGROUND)
        list_frame.pack(fill="both", expand=True, padx=16)

        def add_row(name="", balance=0):
            row = tk.Frame(list_frame, bg=BACKGROUND)
            row.pack(fill="x", pady=3)
            name_entry = tk.Entry(row, bg=PANEL, fg=TEXT, insertbackground=GREEN, relief="flat")
            name_entry.insert(0, name)
            name_entry.pack(side="left", fill="x", expand=True, ipady=5)
            balance_entry = tk.Entry(row, width=8, bg=PANEL, fg=TEXT,
                                     insertbackground=GREEN, relief="flat")
            balance_entry.insert(0, str(balance))
            balance_entry.pack(side="left", padx=(8, 0), ipady=5)
            entries.append((name_entry, balance_entry))

        for row in rows:
            add_row(row["name"], row["balance"])
        add_row()
        self._button(dialog, "ADD NPC", lambda: add_row()).pack(anchor="w", padx=16, pady=6)

        def save():
            try:
                for name_entry, balance_entry in entries:
                    if name_entry.get().strip():
                        self.service.set_npc_points(
                            name_entry.get(), balance_entry.get(), self.user["id"]
                        )
                dialog.destroy()
            except Exception as exc:
                messagebox.showerror("Could not save NPC points", str(exc), parent=dialog)

        self._button(dialog, "SAVE BALANCES", save).pack(anchor="e", padx=16, pady=12)

    def recon_faction(self, faction):
        label = "GOVERNMENT" if faction == "GOVERNMENT" else "ENEMY ORGANIZATION"
        if not messagebox.askyesno(
            f"Faction reconnaissance // {label}",
            f"Spend one recon action to reveal every {label.lower()} plot for this operation?\n\n"
            "This is not limited to neighboring plots.", parent=self.window,
        ):
            return
        try:
            result = self.service.faction_recon(
                faction, self.user["id"], npc_id=self._selected_npc_id() if self.admin else None
            )
            self.refresh()
            messagebox.showinfo(
                "Faction recon complete",
                f"{label} reconnaissance complete.\n"
                f"Plots revealed: {result['plots_revealed']}\nBP spent: {result['cost']}",
                parent=self.window,
            )
        except Exception as exc:
            messagebox.showerror("Faction recon unavailable", str(exc), parent=self.window)

    def recon(self, manual):
        if not self.selected_plot:
            messagebox.showinfo("Select a plot", "Select a plot before recon.", parent=self.window)
            return
        try:
            npc_id = self._selected_npc_id() if self.admin else None
            result = self.service.recon(
                self.selected_plot["id"], self.user["id"], manual, npc_id=npc_id
            )
            self.refresh()
            if manual:
                self._show_manual_recon_success(result)
            else:
                messagebox.showinfo(
                    "Automatic recon complete",
                    "Automatic mission recon is complete. It is free, and its location can shift when it relocates.",
                    parent=self.window,
                )
        except Exception as exc:
            messagebox.showerror("Recon unavailable", str(exc), parent=self.window)

    def _show_manual_recon_success(self, result):
        """Purpose-built success informer for the one-per-operation manual recon."""
        dialog = tk.Toplevel(self.window)
        dialog.title("MANUAL RECON // SUCCESS")
        dialog.configure(bg=BACKGROUND)
        if self.chrome:
            self.chrome(dialog, "MANUAL RECON // SUCCESS", resizable=False)
        dialog.transient(self.window)
        dialog.resizable(False, False)
        width, height = 470, 300
        self.window.update_idletasks()
        x = self.window.winfo_rootx() + max(0, (self.window.winfo_width() - width) // 2)
        y = self.window.winfo_rooty() + max(0, (self.window.winfo_height() - height) // 2)
        dialog.geometry(f"{width}x{height}+{x}+{y}")

        tk.Frame(dialog, bg=CYAN, height=4).pack(fill="x")
        body = tk.Frame(dialog, bg=PANEL, padx=22, pady=18)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="✓  MANUAL RECON SUCCESSFUL", bg=PANEL, fg=GREEN,
                 font=("Consolas", 15, "bold")).pack(anchor="w")
        tk.Label(body, text="INTEL ACQUIRED  //  1 BP SPENT", bg=PANEL, fg=CYAN,
                 font=("Consolas", 10, "bold")).pack(anchor="w", pady=(8, 12))
        tk.Label(body, text="SYSTEM STATUS  //  NEXT OPERATION PREPARATION", bg=PANEL_LIGHT, fg=CYAN,
                 font=("Consolas", 10, "bold"), justify="left", anchor="w",
                 wraplength=410, padx=10, pady=10,
                 highlightbackground="#294B39", highlightthickness=1).pack(fill="x")
        tk.Label(body,
                 text="Manual recon request recorded. The mission details remain undisclosed. When the NEXT operation opens, the system will use the administrator's preselected mission, or randomly select an available Mission Bank mission if none was chosen.",
                 bg=PANEL, fg=MUTED, font=("Consolas", 9), justify="left", anchor="w",
                 wraplength=410).pack(fill="x", pady=(12, 14))
        self._button(body, "ACKNOWLEDGE", dialog.destroy, GREEN).pack(anchor="e")
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.bind("<Return>", lambda _event: dialog.destroy())
        dialog.grab_set()
        dialog.focus_force()

    def territory_action(self, action):
        if not self.selected_plot:
            messagebox.showinfo("Select a plot", "Select a plot first.", parent=self.window)
            return
        action = str(action).upper()
        if action == "CONQUER":
            plot = self.selected_plot
            mission = plot.get("mission") or {}
            if not mission.get("completed"):
                messagebox.showinfo("Mission required", "Complete this plot's mission as an administrator before conquering it.", parent=self.window)
                return
            cost = self.service.settings().get("conquer_cost", 1)
            def conquer():
                try:
                    outcome = self.service.perform_territory_action(
                        plot["id"], self.user["id"], "CONQUER", True,
                        npc_id=self._selected_npc_id() if self.admin else None,
                    )
                    self.refresh()
                    messagebox.showinfo("Plot conquered", f"{plot.get('name', 'Plot')} is now controlled by LSH.\nBP spent: {outcome['cost']}.", parent=self.window)
                except Exception as exc:
                    messagebox.showerror("Conquest unavailable", str(exc), parent=self.window)
            self._confirm_window(
                "CONQUER PLOT", "MISSION COMPLETE // CONQUEST GUARANTEED",
                "The mission is complete, so conquest is automatic. This action does not roll for success; it transfers the plot to LSH and spends the configured conquest BP.",
                "CONQUER", GREEN, conquer,
                details=f"PLOT  //  {plot.get('name', 'Selected plot')}\nMISSION  //  {mission.get('title', 'Completed mission')}\nCOST  //  {cost} BP",
            )
            return
        result = messagebox.askyesnocancel(
            f"{action.title()} resolution",
            f"Did the GM rule this {action.lower()} successful?\n\n"
            "Yes = success. No = failure; points are still spent. Cancel = take no action.",
            parent=self.window,
        )
        if result is None:
            return
        try:
            outcome = self.service.perform_territory_action(
                self.selected_plot["id"], self.user["id"], action, result,
                npc_id=self._selected_npc_id() if self.admin else None,
            )
            self.refresh()
            messagebox.showinfo(
                f"{action.title()} recorded",
                f"{'Success' if outcome['success'] else 'Failure'} recorded. {outcome['cost']} BP spent.",
                parent=self.window,
            )
        except Exception as exc:
            messagebox.showerror(f"{action.title()} unavailable", str(exc), parent=self.window)

    def complete_selected_mission(self):
        if not self.admin:
            messagebox.showinfo("Administrator action", "Only an administrator can complete missions.", parent=self.window)
            return
        if not self.selected_plot:
            return
        plot = self.selected_plot
        mission = plot.get("mission")
        if not mission or not mission.get("revealed"):
            messagebox.showinfo("Recon required", "Recon a mission before completing it.", parent=self.window)
            return
        if mission.get("completed"):
            messagebox.showinfo("Already complete", "This mission is already complete and remains on this plot until conquest and extraction are resolved.", parent=self.window)
            return
        def complete():
            try:
                outcome = self.service.complete_mission(plot["id"], self.user["id"], True)
                mission_data = self.service.mission_details_for_plot(plot["id"]) or dict(mission)
                mission_data = dict(mission_data)
                mission_data.update({
                    "plot_name": plot.get("name", "Unknown plot"),
                    "plot_owner": plot.get("actual_owner", plot.get("owner")),
                    "outcome": "SUCCESS",
                })
                send_webhook("mission_resolved", mission_data)
                self.refresh()
                messagebox.showinfo(
                    "Mission completed",
                    "Mission marked complete. It will remain on this plot until the plot is conquered and extraction is resolved. No BP was spent.",
                    parent=self.window,
                )
            except Exception as exc:
                messagebox.showerror("Could not complete mission", str(exc), parent=self.window)
        self._confirm_window(
            "COMPLETE MISSION", "ADMINISTRATOR RESOLUTION",
            "Mark this mission as completed. Completion is an admin-only status action and costs 0 BP. The mission stays on this exact plot in completed mode until conquest and extraction are both resolved.",
            "MARK COMPLETE", GREEN, complete,
            details=f"MISSION  //  {mission.get('title', 'Untitled mission')}\nPLOT  //  {plot.get('name', 'Selected plot')}\nCOST  //  0 BP",
        )

    def extract_selected_plot(self):
        if not self.selected_plot:
            return
        plot = self.selected_plot
        mission = plot.get("mission") or {}
        if plot.get("owner") != "LSH" or not mission.get("completed") or mission.get("extracted"):
            messagebox.showinfo("Extraction unavailable", "Extraction requires an LSH-conquered plot with a completed, not-yet-extracted mission.", parent=self.window)
            return
        cost = self.service.settings().get("extraction_cost", 1)
        def extract():
            try:
                outcome = self.service.extract_plot(
                    plot["id"], self.user["id"],
                    npc_id=self._selected_npc_id() if self.admin else None,
                )
                self.refresh()
                messagebox.showinfo("Extraction complete", f"Extraction recorded successfully.\nBP spent: {outcome['cost']}.", parent=self.window)
            except Exception as exc:
                messagebox.showerror("Could not extract plot", str(exc), parent=self.window)
        self._confirm_window(
            "EXTRACT PLOT", "SECURE MISSION ASSET",
            "Confirm extraction of this completed mission from LSH territory. Extraction is always recorded as successful when the prerequisites are met, and it spends the configured extraction BP.",
            "EXTRACT", CYAN, extract,
            details=f"PLOT  //  {plot.get('name', 'Selected plot')}\nMISSION  //  {mission.get('title', 'Completed mission')}\nCOST  //  {cost} BP",
        )

    def _selected_npc_id(self):
        if not self.npc_var or self.npc_var.get() not in self.npc_ids:
            raise ValueError("Select an NPC with a point balance before taking a GM action.")
        return self.npc_ids[self.npc_var.get()]

    def government_intervention(self):
        try:
            plots = self.service.government_intervention(self.user["id"])
            messagebox.showinfo(
                "Government intervention",
                "These randomly selected Government placements stay fixed for this operation:\n\n"
                + ("\n".join(plot["name"] for plot in plots) or "No placements."),
                parent=self.window,
            )
        except Exception as exc:
            messagebox.showerror("Intervention unavailable", str(exc), parent=self.window)


class StandaloneAdminTools(MapWindow):
    """Reuse the themed mission/Arsenal dialogs without opening a map window."""
    def __init__(self, parent, database, user, chrome=None):
        self.parent = parent
        self.chrome = chrome
        self.user = dict(user)
        self.admin = str(self.user.get("role", "")).upper() in ("ADMIN", "MOON")
        self.admin_map = True
        self.service = OperationService(database)
        self.window = parent
        self._standalone_admin_tool = True

    def open_missions(self):
        if not self.admin:
            raise PermissionError("Administrator privileges are required.")
        self.create_bank_mission()

    def open_arsenal(self):
        if self.admin:
            self.manage_economy_arsenal()
        else:
            self.open_player_economy()

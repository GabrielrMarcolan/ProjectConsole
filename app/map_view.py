"""Interactive plot map and tabletop operation controls."""
from __future__ import annotations

import math
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from PIL import Image, ImageTk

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
        width = min(1280, max(900, parent.winfo_screenwidth() - 60))
        height = min(850, max(640, parent.winfo_screenheight() - 90))
        x = max(0, (parent.winfo_screenwidth() - width) // 2)
        y = max(0, (parent.winfo_screenheight() - height) // 2)
        self.window.geometry(f"{width}x{height}+{x}+{y}")
        self.window.minsize(min(900, width), min(640, height))
        self.window.transient(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)

        self._build()
        self.refresh()
        self.window.after(10000, self._refresh_periodically)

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

    def _button(self, parent, label, command, color=GREEN):
        return tk.Button(
            parent,
            text=label,
            command=command,
            bg=PANEL_LIGHT,
            fg=color,
            activebackground="#26382E",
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
        if self.admin_map:
            if self.admin:
                self._button(toolbar, "DRAW PLOT", self.begin_drawing).pack(side="left", padx=5)
                self._button(toolbar, "STARTER POLYGON", self.make_starter_polygon, CYAN).pack(side="left", padx=5)
                self._button(toolbar, "SAVE PLOT", self.save_plot).pack(side="left", padx=5)
                self._button(toolbar, "CANCEL EDIT", self.cancel_drawing, YELLOW).pack(side="left", padx=5)
                self._button(toolbar, "VIEW GOV PLACEMENTS", self.government_intervention, "#C69AFF").pack(side="left", padx=5)
                self._button(toolbar, "POINT SETTINGS", self.edit_settings, CYAN).pack(side="right", padx=5)
                self._button(toolbar, "NPC POINTS", self.edit_npc_points, CYAN).pack(side="right", padx=5)
        else:
            self._button(toolbar, "OPERATIONS", self.list_operations, CYAN).pack(side="left", padx=5)
            self._button(toolbar, "REQUEST TO JOIN", self.request_operation, CYAN).pack(side="left", padx=5)
            self._button(toolbar, "LEAVE OPERATION", self.leave_operation, YELLOW).pack(side="left", padx=5)
            self._button(toolbar, "MESSAGES / SQUADS", self.open_social_hub, GREEN).pack(side="left", padx=5)
            if self.admin:
                self._button(toolbar, "START OPERATION", self.start_operation, CYAN).pack(side="left", padx=(0, 5))
                self._button(toolbar, "CLOSE OPERATION", self.close_operation, YELLOW).pack(side="left", padx=5)
                self._button(toolbar, "ADMIN MAP", self.open_admin_map, CYAN).pack(side="left", padx=5)
                self._button(toolbar, "JOIN REQUESTS", self.review_operation_requests, YELLOW).pack(side="right", padx=5)

        body = tk.Frame(self.window, bg=BACKGROUND)
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)

        map_frame = tk.Frame(body, bg=PANEL, highlightbackground="#24553D", highlightthickness=1)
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
        self.canvas.bind("<B1-Motion>", self.on_map_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_map_release)
        self.canvas.bind("<MouseWheel>", self.on_mouse_wheel)
        self.canvas.bind("<Button-4>", lambda event: self.zoom_at(event, 1))
        self.canvas.bind("<Button-5>", lambda event: self.zoom_at(event, -1))
        self.canvas.bind("<ButtonPress-2>", self._pan_start_event)
        self.canvas.bind("<B2-Motion>", self._pan_motion_event)
        self.canvas.bind("<ButtonPress-3>", self._right_press_event)
        self.canvas.bind("<B3-Motion>", self._right_motion_event)

        side = tk.Frame(body, bg=PANEL, width=260, padx=12, pady=12)
        side.grid(row=0, column=1, sticky="ns")
        side.grid_propagate(False)
        tk.Label(side, text="SELECTED PLOT", bg=PANEL, fg=CYAN,
                 font=("Consolas", 10, "bold")).pack(anchor="w")
        self.plot_label = tk.Label(side, text="Click a plot to inspect it.",
                                   bg=PANEL, fg=TEXT, justify="left",
                                   wraplength=230, font=("Consolas", 9))
        self.plot_label.pack(fill="x", anchor="w", pady=(6, 10))

        if self.admin_map:
            self._button(side, "CREATE MISSION", self.create_mission, CYAN).pack(fill="x", pady=3)
            self._button(side, "MISSION BANK", self.create_bank_mission, CYAN).pack(fill="x", pady=3)
            self._button(side, "EDIT BOUNDARY", self.edit_boundary, YELLOW).pack(fill="x", pady=3)
            self._button(side, "RENAME / COLOR", self.edit_plot_details, CYAN).pack(fill="x", pady=3)
            self._button(side, "MANUAL NEIGHBORS", self.edit_adjacency, CYAN).pack(fill="x", pady=3)
            owner_frame = tk.Frame(side, bg=PANEL)
            owner_frame.pack(fill="x", pady=(8, 3))
            self.owner_var = tk.StringVar(value="LSH")
            tk.OptionMenu(owner_frame, self.owner_var, *OWNERS).pack(side="left", fill="x", expand=True)
            self._button(owner_frame, "SET OWNER", self.set_owner).pack(side="right", padx=(5, 0))

        if not self.admin_map:
            if self.admin:
                tk.Label(side, text="GM ACTING NPC", bg=PANEL, fg=YELLOW,
                         font=("Consolas", 9, "bold")).pack(anchor="w", pady=(8, 2))
                self.npc_var = tk.StringVar(value="")
                self.npc_menu = tk.OptionMenu(side, self.npc_var, "")
                self.npc_menu.pack(fill="x", pady=(0, 4))
            tk.Label(side, text="MISSIONS", bg=PANEL, fg=CYAN,
                     font=("Consolas", 10, "bold")).pack(anchor="w", pady=(10, 3))
            self.missions_label = tk.Label(
                side, text="No active operation briefing.", bg=PANEL, fg=TEXT,
                justify="left", anchor="nw", wraplength=260, font=("Consolas", 8),
            )
            self.missions_label.pack(fill="x", anchor="w")
            tk.Label(side, text="OPERATION ACTIONS", bg=PANEL, fg=CYAN,
                     font=("Consolas", 10, "bold")).pack(anchor="w", pady=(10, 4))
            self.action_buttons = []
            for label, command in (
                ("AUTO RECON", lambda: self.recon(False)),
                ("MANUAL RECON", lambda: self.recon(True)),
                ("COMPLETE MISSION", self.complete_selected_mission),
                ("CONQUER PLOT", lambda: self.territory_action("CONQUER")),
                ("DEFEND LSH PLOT", lambda: self.territory_action("DEFEND")),
                ("EXTRACT PLOT", self.extract_selected_plot),
            ):
                button = self._button(side, label, command)
                button.pack(fill="x", pady=2)
                self.action_buttons.append((label, button))
            tk.Label(side, text="POINT BALANCES", bg=PANEL, fg=CYAN,
                     font=("Consolas", 10, "bold")).pack(anchor="w", pady=(9, 3))
            self.points_label = tk.Label(side, text="", bg=PANEL, fg=TEXT,
                                         justify="left", anchor="nw", font=("Consolas", 8))
            self.points_label.pack(fill="x", anchor="w")
            self.history = tk.Listbox(
                side, bg=BACKGROUND, fg=TEXT, selectbackground="#24553D",
                relief="flat", height=5, font=("Consolas", 8), activestyle="none",
            )
            self.history.pack(fill="both", expand=True, pady=(5, 0))
        self.help_label = tk.Label(
            self.window,
            text="Mouse wheel: zoom at cursor  |  Yellow = unconquered  |  Green = LSH  |  Red = Enemy  |  Purple = Government",
            bg=BACKGROUND, fg=MUTED, font=("Consolas", 8), anchor="w",
        )
        self.help_label.pack(fill="x", padx=12, pady=(0, 8))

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

    def _render_map(self):
        scale = self.zoom_scale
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
            color = "#FF69B4" if self.selected_plot and self.selected_plot["id"] == plot["id"] else (
                plot.get("custom_color") or OWNER_COLORS[plot["owner"]]
            )
            mission = plot.get("mission")
            marker = (
                "  • SYSTEM MISSION" if mission and mission.get("system_recon")
                else "  • MISSION" if mission and mission["revealed"] else ""
            )
            item = self.canvas.create_polygon(
                *points, fill=color, stipple="gray50", outline=color,
                width=3 if self.selected_plot and self.selected_plot["id"] == plot["id"] else 2,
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
                fill="#101010",
                font=("Consolas", max(7, int(9 * min(scale, 1.5))), "bold"),
                tags=("plot",),
            )
            if mission and (mission.get("revealed") or mission.get("system_recon")):
                self.canvas.create_oval(
                    cx - 6, cy - 6, cx + 6, cy + 6,
                    fill={"LOW": GREEN, "MEDIUM": YELLOW, "HIGH": "#FF6868"}.get(
                        mission.get("relocation_risk"), GREEN
                    ),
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
                *coords, fill=CYAN, stipple="gray25", outline=CYAN,
                width=2, tags=("draft",),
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
        self.plots = self.service.list_plots(
            include_unrevealed=self.admin, viewer_id=self.user["id"]
        )
        active = self.service.active_operation(
            None if self.admin else self.user["id"]
        )
        if active and active.get("system_mission"):
            for plot in self.plots:
                if plot["id"] == active["system_mission"]["plot_id"] and plot["mission"]:
                    plot["mission"].update(
                        title=active["system_mission"]["title"],
                        description=active["system_mission"]["description"],
                        danger=active["system_mission"]["danger"],
                        relocation_risk=active["system_mission"]["relocation_risk"],
                        revealed=True,
                        intel_level="SYSTEM",
                        system_recon=True,
                    )
        if self.selected_plot:
            self.selected_plot = next(
                (plot for plot in self.plots if plot["id"] == self.selected_plot["id"]), None
            )
        self._render_map()
        if self.admin_map:
            self.operation_label.configure(text="ADMINISTRATOR MAP SETUP")
            self.show_plot()
            return
        if self.npc_menu:
            npc_rows = self.service.npc_point_balances()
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
                self.operation_label.configure(
                    text=f"ACTIVE: {active['title']}  //  "
                    + (f"LEADER: {leader['display_name']}  //  " if leader else "")
                    + attendees
                )
            else:
                self.operation_label.configure(text="ACTIVE OPERATION // NOT MARKED PRESENT")
            if present and active.get("system_mission"):
                mission = active["system_mission"]
                briefing = (
                    f"SYSTEM AUTO-RECON // {mission['plot_name']}\n"
                    f"{mission['title']}\n{mission['description']}\n"
                    f"Danger: {mission['danger']} // Relocation: {mission['relocation_risk']}"
                )
            else:
                briefing = (
                    "You were not marked present for this operation."
                    if not present else "No mission was available for system auto-recon."
                )
            known = [
                f"{plot['name']}: {plot['mission']['title']} "
                f"({plot['mission']['relocation_risk']})"
                for plot in self.plots
                if present and plot["mission"] and plot["mission"]["revealed"]
            ]
            self.missions_label.configure(
                text=briefing + ("\n\nRECON REPORTS\n" + "\n".join(known) if known else "")
            )
        else:
            self.operation_label.configure(text="NO ACTIVE OPERATION")
            self.missions_label.configure(text="No active operation briefing.")
            present = False
        for button in self.action_buttons:
            label, widget = button
            plot = self.selected_plot
            mission = plot.get("mission") if plot else None
            actionable = present
            if label in ("AUTO RECON", "MANUAL RECON"):
                actionable = actionable and bool(plot)
            elif label == "COMPLETE MISSION":
                actionable = actionable and bool(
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
            widget.configure(state="normal" if actionable else "disabled")
        point_lines = [
            f"{row['display_name']}: {row['balance']} BP"
            for row in self.service.point_balances()
        ]
        if self.admin and present:
            point_lines.extend(
                f"NPC {row['name']}: {row['balance']} BP"
                for row in self.service.npc_point_balances()
            )
        self.points_label.configure(
            text=("\n".join(point_lines) or "No players or NPCs") if present
            else "Visible to present players only."
        )
        self.history.delete(0, tk.END)
        for row in self.service.action_history(12) if present else ():
            self.history.insert(
                tk.END,
                f"{row['display_name']}: {row['action'].replace('_', ' ')}"
                + (f" / {row['plot_name']}" if row["plot_name"] else ""),
            )
        self.show_plot()

    def _refresh_periodically(self):
        try:
            if not self.window.winfo_exists():
                return
            self.refresh()
            self.window.after(10000, self._refresh_periodically)
        except tk.TclError:
            return
        except Exception as exc:
            self.help_label.configure(text=f"Shared map refresh failed: {exc}")
            self.window.after(10000, self._refresh_periodically)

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
        self.refresh()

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

    def zoom_at(self, event, direction):
        old_scale = self.zoom_scale
        image_x = (self.canvas.canvasx(event.x) - self.map_offset_x) / old_scale
        image_y = (self.canvas.canvasy(event.y) - self.map_offset_y) / old_scale
        self.zoom_scale = min(
            3.0, max(0.1, old_scale * (1.12 if direction > 0 else 1 / 1.12))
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
            self.plot_label.configure(text="Click a plot to inspect it.")
            return
        mission = plot["mission"]
        plot_name = plot["name"] if self.admin_map or plot["owner"] == "LSH" else "UNIDENTIFIED PLOT"
        text = f"{plot_name}\nTerritory: {OWNER_LABELS[plot['owner']]}\n"
        if self.admin_map and mission:
            text += (
                f"Active mission: {mission['title']}\n"
                f"Danger: {mission['danger']} // Relocation: {mission['relocation_risk']}\n"
                f"Completed: {'YES' if mission.get('completed') else 'NO'} // "
                f"Extracted: {'YES' if mission.get('extracted') else 'NO'}"
            )
        elif mission and mission["revealed"]:
            text += (
                f"Mission intel: {mission['title']}\n"
                f"Danger: {mission['danger']} // Relocation: {mission['relocation_risk']}"
            )
            if mission.get("intel_level") == "MANUAL":
                text += f"\nThreats: {mission.get('threats') or 'No additional findings'}"
                text += f"\nFindings: {mission.get('intel') or 'No additional findings'}"
                text += f"\nRewards: {mission.get('rewards') or 'Unknown'}"
            text += (
                f"\nMission completed: {'YES' if mission.get('completed') else 'NO'}"
                f"\nPlot extracted: {'YES' if mission.get('extracted') else 'NO'}"
            )
        elif self.admin_map:
            text += "No active mission"
        else:
            text += "Mission intel: pending recon"
        self.plot_label.configure(text=text)
        if self.admin_map:
            self.owner_var.set(plot["owner"])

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
        color = self.choose_color(
            self.selected_plot.get("custom_color") or OWNER_COLORS[self.selected_plot["owner"]]
        )
        if color is None:
            return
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
        return dialog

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
        users = self.service.list_users()
        all_active_users = [user for user in users if user["active"]]
        active_users = [
            user for user in users
            if user["active"] and str(user["role"]).upper() not in ("ADMIN", "MOON")
        ]
        squads = self.service.squads()
        dialog = self._dialog("Start operation", 650, 760)
        tk.Label(dialog, text="OPERATION NAME", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 9, "bold")).pack(anchor="w", padx=16, pady=(14, 4))
        name = tk.Entry(dialog, bg=PANEL, fg=TEXT, insertbackground=GREEN, relief="flat")
        name.pack(fill="x", padx=16, ipady=6)
        list_shell = tk.Frame(dialog, bg=BACKGROUND)
        list_shell.pack(fill="both", expand=True, padx=10, pady=(5, 0))
        canvas = tk.Canvas(list_shell, bg=BACKGROUND, highlightthickness=0)
        scrollbar = tk.Scrollbar(list_shell, orient="vertical", command=canvas.yview)
        content = tk.Frame(canvas, bg=BACKGROUND)
        content_id = canvas.create_window((0, 0), window=content, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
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
        tk.Label(content, text="INDIVIDUAL PLAYERS // EACH PRESENT USER GETS +1 BP",
                 bg=BACKGROUND, fg=CYAN, font=("Consolas", 9, "bold")).pack(
                     anchor="w", padx=16, pady=(12, 4))
        selected = {}
        for user in active_users:
            variable = tk.BooleanVar(value=False)
            selected[user["id"]] = variable
            tk.Checkbutton(
                content,
                text=f"{user['display_name']}  //  {user['username']}",
                variable=variable, bg=BACKGROUND, fg=TEXT,
                activebackground=BACKGROUND, activeforeground=GREEN,
                selectcolor=PANEL, font=("Consolas", 9),
            ).pack(anchor="w", padx=16, pady=1)
        tk.Label(content, text="PRESENT SQUADS", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 9, "bold")).pack(anchor="w", padx=16, pady=(10, 3))
        selected_squads = {}
        for squad in squads:
            variable = tk.BooleanVar(value=False)
            selected_squads[squad["id"]] = variable
            tk.Checkbutton(
                content, text=f"{squad['name']}  //  {squad['member_count']} members",
                variable=variable, bg=BACKGROUND, fg=TEXT,
                activebackground=BACKGROUND, activeforeground=GREEN,
                selectcolor=PANEL, font=("Consolas", 9),
            ).pack(anchor="w", padx=16, pady=1)
        tk.Label(content, text="ABSENT SQUAD MEMBERS // CHECK TO EXCLUDE",
                 bg=BACKGROUND, fg=YELLOW, font=("Consolas", 9, "bold")).pack(
                     anchor="w", padx=16, pady=(10, 3))
        excluded = {}
        for user in all_active_users:
            variable = tk.BooleanVar(value=False)
            excluded[user["id"]] = variable
            tk.Checkbutton(
                content, text=user["display_name"], variable=variable,
                bg=BACKGROUND, fg=TEXT, activebackground=BACKGROUND,
                activeforeground=YELLOW, selectcolor=PANEL, font=("Consolas", 9),
            ).pack(anchor="w", padx=16, pady=1)
        leader_var = tk.StringVar(value="No leader selected")
        leader_ids = {
            f"{user['display_name']}  //  @{user['username']}": user["id"]
            for user in all_active_users
        }
        tk.Label(content, text="OPERATION LEADER", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 9, "bold")).pack(anchor="w", padx=16, pady=(10, 3))
        tk.OptionMenu(content, leader_var, "No leader selected", *leader_ids).pack(
            anchor="w", padx=16
        )
        tk.Label(content, text="Choose the squad leader or another present player; admins receive no player BP.",
                 bg=BACKGROUND, fg=MUTED, font=("Consolas", 8), wraplength=600,
                 justify="left").pack(anchor="w", padx=16, pady=(5, 0))

        def save():
            try:
                player_ids = {
                    uid for uid, variable in selected.items() if variable.get()
                }
                self.service.start_operation(
                    name.get(), player_ids, self.user["id"],
                    squad_ids=[sid for sid, variable in selected_squads.items() if variable.get()],
                    excluded_user_ids=[uid for uid, variable in excluded.items() if variable.get()],
                    leader_id=leader_ids.get(leader_var.get()),
                )
                dialog.destroy()
                self.refresh()
            except Exception as exc:
                messagebox.showerror("Could not start operation", str(exc), parent=dialog)

        buttons = tk.Frame(dialog, bg=BACKGROUND)
        buttons.pack(fill="x", padx=16, pady=14)
        self._button(buttons, "START", save).pack(side="right")
        self._button(buttons, "CANCEL", dialog.destroy, YELLOW).pack(side="right", padx=6)
        name.focus_set()

    def list_operations(self):
        try:
            rows = self.service.list_operations()
            text = "\n".join(
                f"#{row['id']}  {row['title']}  //  {row['status']}  //  "
                f"{row['attendee_count']} participants  //  {row['created_at']}"
                for row in rows
            ) or "No operations have been recorded."
            messagebox.showinfo("Operation history", text, parent=self.window)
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
            messagebox.showinfo("Request sent", "Your request was sent to the administrators.",
                                parent=self.window)
        except Exception as exc:
            messagebox.showerror("Could not request to join", str(exc), parent=self.window)

    def leave_operation(self):
        if not messagebox.askyesno("Leave operation", "Leave the active operation?",
                                   parent=self.window):
            return
        try:
            self.service.leave_operation(self.user["id"])
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Could not leave operation", str(exc), parent=self.window)

    def review_operation_requests(self):
        try:
            requests = self.service.pending_operation_requests(self.user["id"])
            if not requests:
                messagebox.showinfo("Join requests", "There are no pending requests.",
                                    parent=self.window)
                return
            request = requests[0]
            answer = messagebox.askyesnocancel(
                f"Join request // {request['title']}",
                f"{request['display_name']} requests to join:\n\n{request['request_text']}\n\n"
                "Yes = approve; No = reject; Cancel = leave pending.",
                parent=self.window,
            )
            if answer is not None:
                self.service.respond_operation_request(request["id"], self.user["id"], answer)
                self.review_operation_requests()
        except Exception as exc:
            messagebox.showerror("Could not review requests", str(exc), parent=self.window)

    def _select_users(self, title, exclude=()):
        excluded = set(map(int, exclude))
        users = [row for row in self.service.list_users()
                 if row["active"] and int(row["id"]) not in excluded]
        dialog = self._dialog(title, 430, 500)
        tk.Label(dialog, text="SELECT USERS", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 10, "bold")).pack(anchor="w", padx=16, pady=(14, 6))
        listing = tk.Listbox(
            dialog, selectmode="multiple", bg=PANEL, fg=TEXT,
            selectbackground="#24553D", relief="flat", font=("Consolas", 9),
        )
        listing.pack(fill="both", expand=True, padx=16, pady=5)
        for user in users:
            listing.insert(tk.END, f"{user['display_name']}  //  {user['username']}")
        result = {"ids": None}

        def accept():
            indices = listing.curselection()
            result["ids"] = [int(users[index]["id"]) for index in indices]
            dialog.destroy()

        self._button(dialog, "SELECT", accept).pack(anchor="e", padx=16, pady=12)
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
        tk.OptionMenu(dialog, choice, *labels).pack(fill="x", padx=16, pady=(22, 10))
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
            messagebox.showinfo("Squad created", f"Squad #{squad_id} is ready.", parent=self.window)
        except Exception as exc:
            messagebox.showerror("Could not create squad", str(exc), parent=self.window)

    def request_squad_membership(self):
        try:
            squads = [row for row in self.service.squads(self.user["id"]) if not row["is_member"]]
            if not squads:
                messagebox.showinfo("Join a squad", "No squads are available to join.", parent=self.window)
                return
            labels = [f"{row['id']}  //  {row['name']}  ({row['member_count']} members)" for row in squads]
            selected = self._ask_text(
                "Request squad membership", "Enter a squad ID:\n" + "\n".join(labels)
            )
            if selected is None:
                return
            squad = next((row for row in squads if str(row["id"]) == selected.strip()), None)
            if not squad:
                raise ValueError("Enter one of the listed squad IDs.")
            request_text = self._ask_text(
                "Squad request", "Write a short reason for joining:"
            )
            if request_text is None:
                return
            self.service.request_squad_join(squad["id"], self.user["id"], request_text)
            messagebox.showinfo("Request sent", "Your squad request was sent.", parent=self.window)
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
            answer = messagebox.askyesnocancel(
                f"Squad request // {row['squad_name']}",
                f"{row['display_name']} requests to join:\n\n{row['request_text']}\n\n"
                "Yes = approve; No = reject; Cancel = leave pending.",
                parent=self.window,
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
            messagebox.showinfo("Group created", "The group is ready in Messages.", parent=self.window)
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

    def open_social_hub(self):
        existing = getattr(self, "_social_dialog", None)
        if existing:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    return
            except tk.TclError:
                pass
        try:
            self.service.purge_expired_messages()
        except Exception as exc:
            messagebox.showerror(
                "Could not maintain message history", str(exc), parent=self.window
            )
            return
        dialog = self._dialog("Messages and squads", 1020, 680)
        dialog.minsize(780, 520)

        top = tk.Frame(dialog, bg=PANEL, padx=12, pady=9)
        top.pack(fill="x", padx=12, pady=(10, 8))
        tk.Label(
            top, text="LSH // MESSENGER", bg=PANEL, fg=GREEN,
            font=("Consolas", 13, "bold"),
        ).pack(side="left", padx=(2, 16))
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
            content, bg=PANEL, highlightbackground="#24553D", highlightthickness=1,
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
            content, bg=PANEL, highlightbackground="#24553D", highlightthickness=1,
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
        tk.Label(
            self.chat_header, text="● ACTIVE CHANNEL", bg=PANEL_LIGHT, fg=GREEN,
            font=("Consolas", 8, "bold"),
        ).pack(side="right", padx=(8, 0))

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
        self._show_chat_placeholder()

        composer = tk.Frame(message_frame, bg=PANEL_LIGHT, padx=10, pady=9)
        composer.grid(row=2, column=0, sticky="ew")
        composer.columnconfigure(0, weight=1)
        self.message_entry = tk.Entry(
            composer, bg=BACKGROUND, fg=TEXT, insertbackground=GREEN,
            relief="flat", font=("Consolas", 10),
        )
        self.message_entry.grid(row=0, column=0, sticky="ew", ipady=8, padx=(0, 8))
        self.message_entry.bind("<Return>", self.send_chat_message)
        self.send_button = self._button(
            composer, "SEND  ➤", self.send_chat_message, GREEN
        )
        self.send_button.grid(row=0, column=1, sticky="e")
        self.message_entry.configure(state="disabled")
        self.send_button.configure(state="disabled")

        self._social_dialog = dialog
        self._active_conversation_id = None
        self._last_message_id = 0
        self._conversation_ids = []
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
                self._populate_conversations()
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
                dialog.after(5000, lambda: self._schedule_chat_refresh(dialog))
        except tk.TclError:
            return
        except Exception as exc:
            try:
                if dialog.winfo_exists():
                    if getattr(self, "chat_subtitle", None):
                        self.chat_subtitle.configure(
                            text=f"REFRESH FAILED: {exc}", fg="#FF6868"
                        )
                    dialog.after(10000, lambda: self._schedule_chat_refresh(dialog))
            except tk.TclError:
                return

    def _populate_conversations(self):
        active_id = getattr(self, "_active_conversation_id", None)
        if not getattr(self, "conversation_rows", None):
            return
        for child in self.conversation_rows.winfo_children():
            child.destroy()
        self._conversation_ids = []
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
        signature = (
            search_term,
            active_id,
            tuple(
                (int(row["id"]), row["conversation_type"], row["name"], row["dm_name"])
                for row in rows
            ),
        )
        if signature == getattr(self, "_conversation_render_signature", None):
            return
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
                    bg="#24553D" if selected else PANEL_LIGHT,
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
                subtitle = tk.Label(
                    text_frame, text=kind, bg=card["bg"], fg=MUTED,
                    font=("Consolas", 7), anchor="w",
                )
                subtitle.pack(fill="x", pady=(2, 0))
                for widget in (card, avatar, text_frame, title, subtitle):
                    widget.bind(
                        "<Button-1>",
                        lambda _event, cid=conversation_id: self._load_conversation(cid),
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

    def _show_chat_placeholder(self, text="Choose a contact to open a conversation.\nYour LSH channels appear here."):
        for child in self.message_rows.winfo_children():
            child.destroy()
        tk.Label(
            self.message_rows,
            text=text,
            bg=BACKGROUND, fg=MUTED, justify="center",
            font=("Consolas", 10), pady=24,
        ).pack(fill="x", padx=20, pady=80)

    def _append_message_bubble(self, row):
        mine = int(row.get("sender_id", -1)) == int(self.user["id"])
        outer = tk.Frame(self.message_rows, bg=BACKGROUND)
        outer.pack(fill="x", padx=8, pady=5)
        bubble = tk.Frame(
            outer,
            bg="#183728" if mine else PANEL,
            highlightbackground=GREEN_DIM if mine else "#26382E",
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
                self._show_chat_placeholder(
                    "No messages yet.\nStart the conversation."
                )
                self._populate_conversations()
                self.message_entry.configure(state="normal")
                self.send_button.configure(state="normal")
                self.message_entry.focus_set()
                conversation = next(
                    (row for row in self.service.conversations(self.user["id"])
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
            self._load_conversation(conversation_id)
        except Exception as exc:
            if self._social_dialog and self._social_dialog.winfo_exists():
                messagebox.showerror("Could not send message", str(exc), parent=self._social_dialog)
        return "break"

    def create_bank_mission(self):
        dialog = self._dialog("Mission bank entry", 700, 700)
        form = tk.Frame(dialog, bg=BACKGROUND, padx=16, pady=12)
        form.pack(fill="both", expand=True)
        entries = {}
        for key, label, multiline, height in (
            ("title", "Mission title", False, 0),
            ("description", "Mission briefing", True, 4),
            ("threats", "Threats / entities", True, 3),
            ("recommended_team", "Recommended team", False, 0),
            ("intel", "Manual recon findings", True, 3),
            ("rewards", "Rewards", True, 2),
        ):
            tk.Label(form, text=label, bg=BACKGROUND, fg=CYAN,
                     font=("Consolas", 9, "bold")).pack(anchor="w", pady=(5, 2))
            widget = tk.Text(form, height=height, bg=PANEL, fg=TEXT,
                             insertbackground=GREEN, relief="flat", wrap="word") if multiline else (
                tk.Entry(form, bg=PANEL, fg=TEXT, insertbackground=GREEN, relief="flat")
            )
            widget.pack(fill="x", ipady=5 if not multiline else 0)
            entries[key] = widget
        danger = tk.StringVar(value="MEDIUM")
        tk.Label(form, text="Mission danger", bg=BACKGROUND, fg=CYAN,
                 font=("Consolas", 9, "bold")).pack(anchor="w", pady=(8, 2))
        tk.OptionMenu(form, danger, *RISKS).pack(anchor="w")
        tk.Label(form, text=f"Bank entries available: {len(self.service.mission_bank())}",
                 bg=BACKGROUND, fg=MUTED, font=("Consolas", 8)).pack(anchor="w", pady=(8, 0))

        def value(key):
            widget = entries[key]
            return widget.get("1.0", "end-1c") if isinstance(widget, tk.Text) else widget.get()

        def save():
            try:
                self.service.create_bank_mission(
                    value("title"), value("description"), danger.get(),
                    value("threats"), value("recommended_team"), value("intel"),
                    value("rewards"), self.user["id"],
                )
                dialog.destroy()
                messagebox.showinfo("Mission bank", "Mission saved for future operations.",
                                    parent=self.window)
            except Exception as exc:
                messagebox.showerror("Could not save mission", str(exc), parent=dialog)

        self._button(form, "SAVE TO MISSION BANK", save).pack(anchor="e", pady=(10, 0))
    def close_operation(self):
        if not messagebox.askyesno("Close operation", "Close the active operation?", parent=self.window):
            return
        try:
            self.service.close_operation(self.user["id"])
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Could not close operation", str(exc), parent=self.window)

    def create_mission(self):
        if not self.selected_plot:
            messagebox.showinfo("Select a plot", "Select a plot before creating a mission.", parent=self.window)
            return
        dialog = self._dialog("Mission maker", 760, 790)
        form = tk.Frame(dialog, bg=BACKGROUND, padx=16, pady=12)
        form.pack(fill="both", expand=True)
        form.columnconfigure(0, weight=1)
        entries = {}

        def add_entry(key, label, multiline=False, height=4):
            tk.Label(form, text=label, bg=BACKGROUND, fg=CYAN,
                     font=("Consolas", 9, "bold")).pack(anchor="w", pady=(4, 3))
            if multiline:
                widget = tk.Text(
                    form, height=height, bg=PANEL, fg=TEXT, insertbackground=GREEN,
                    relief="flat", wrap="word", font=("Consolas", 9),
                )
            else:
                widget = tk.Entry(form, bg=PANEL, fg=TEXT, insertbackground=GREEN, relief="flat")
            widget.pack(fill="x", ipady=5 if not multiline else 0)
            entries[key] = widget

        add_entry("title", f"Mission title // Plot: {self.selected_plot['name']}")
        add_entry("description", "Mission briefing", True, 4)
        add_entry("threats", "Threats / observed entities", True, 3)
        add_entry("intel", "Manual reconnaissance findings", True, 3)
        add_entry("rewards", "Rewards", True, 2)
        add_entry("recommended_team", "Recommended team")
        choices = {}
        for key, label, default in (
            ("danger", "Mission danger", "MEDIUM"),
        ):
            tk.Label(form, text=label, bg=BACKGROUND, fg=CYAN,
                     font=("Consolas", 9, "bold")).pack(anchor="w", pady=(6, 2))
            variable = tk.StringVar(value=default)
            tk.OptionMenu(form, variable, *RISKS).pack(anchor="w")
            choices[key] = variable

        def value(key):
            widget = entries[key]
            return widget.get("1.0", "end-1c") if isinstance(widget, tk.Text) else widget.get()

        def save():
            try:
                self.service.create_mission(
                    self.selected_plot["id"], value("title"), value("description"),
                    choices["danger"].get(), value("threats"),
                    value("recommended_team"), value("intel"), value("rewards"),
                    "LOW", self.user["id"],
                )
                dialog.destroy()
                self.refresh()
            except Exception as exc:
                messagebox.showerror("Could not save mission", str(exc), parent=dialog)

        self._button(form, "SAVE MISSION", save).pack(anchor="e", pady=(10, 0))

    def edit_settings(self):
        settings = self.service.settings()
        dialog = self._dialog("Point settings", 620, 500)
        form = tk.Frame(dialog, bg=BACKGROUND, padx=16, pady=14)
        form.pack(fill="both", expand=True)
        entries = {}
        for key, label in SETTING_LABELS.items():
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
            detail = (
                "Manual recon reports faction presence and any detailed mission findings."
                if manual else "Auto recon provides the basic mission briefing."
            )
            messagebox.showinfo(
                "Recon queued",
                f"Recon spent {result['cost']} BP. Government/Enemy position findings are visible "
                f"during this operation; mission reports carry into the next operation.\n\n{detail}",
                parent=self.window,
            )
        except Exception as exc:
            messagebox.showerror("Recon unavailable", str(exc), parent=self.window)

    def territory_action(self, action):
        if not self.selected_plot:
            messagebox.showinfo("Select a plot", "Select a plot first.", parent=self.window)
            return
        result = messagebox.askyesnocancel(
            f"{action.title()} resolution",
            f"Did the GM rule this {action.lower()} successful?\n\n"
            "Yes = success (conquer changes plot to LSH).\nNo = failed; points are still spent.\nCancel = take no action.",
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
                f"{'Success' if outcome['success'] else 'Failure'} recorded. "
                f"{outcome['cost']} BP spent.",
                parent=self.window,
            )
        except Exception as exc:
            messagebox.showerror(f"{action.title()} unavailable", str(exc), parent=self.window)

    def complete_selected_mission(self):
        if not self.selected_plot:
            return
        mission = self.selected_plot.get("mission")
        if not mission or not mission.get("revealed"):
            messagebox.showinfo(
                "Recon required", "Recon a mission before attempting to complete it.",
                parent=self.window,
            )
            return
        result = messagebox.askyesnocancel(
            "Mission resolution",
            "Did the GM rule this mission successful?\n\n"
            "Yes = mark the mission completed. No = record failure. "
            "Cancel = take no action.",
            parent=self.window,
        )
        if result is None:
            return
        try:
            outcome = self.service.complete_mission(
                self.selected_plot["id"], self.user["id"], result,
                npc_id=self._selected_npc_id() if self.admin else None,
            )
            self.refresh()
            messagebox.showinfo(
                "Mission resolution",
                "Mission completed; this plot can now be conquered."
                if outcome["success"] else "Mission failure recorded; no points were spent.",
                parent=self.window,
            )
        except Exception as exc:
            messagebox.showerror("Could not complete mission", str(exc), parent=self.window)

    def extract_selected_plot(self):
        if not self.selected_plot:
            return
        if not messagebox.askyesno(
            "Extract plot", "Record extraction of this conquered plot and spend its BP cost?",
            parent=self.window,
        ):
            return
        try:
            outcome = self.service.extract_plot(
                self.selected_plot["id"], self.user["id"],
                npc_id=self._selected_npc_id() if self.admin else None,
            )
            self.refresh()
            messagebox.showinfo(
                "Extraction recorded", f"Extraction succeeded. {outcome['cost']} BP spent.",
                parent=self.window,
            )
        except Exception as exc:
            messagebox.showerror("Could not extract plot", str(exc), parent=self.window)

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

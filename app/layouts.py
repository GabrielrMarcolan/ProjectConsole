"""MAP EDITOR (10.13, order.txt): the GM designs battle maps / encounters as
reusable templates and loads one into a battle.

A template (``battle_layouts``) is a grid size, terrain tiles, fog, a
background picture and pins (enemies, allies, player spawn points), plus
notes. Loading it creates a new battle map, or replaces the map of a battle
still in SETUP. A PLAYER pin without a ficha is a SPAWN POINT: the players of
the open operation come in there with their main ficha (extra ones go to a
free cell, unused spawns are dropped).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

try:
    from .battle import (
        DEFAULT_SPEED, MAX_BACKGROUND_BYTES, MAX_COLS, MAX_ROWS, MIN_GRID, PIN_KINDS, TILE_TYPES, BattleService,
        clean_npc_attacks, clean_terrain_name, fog_of, tiles_of, BLOCKING_TILES,
    )
    from .database import is_admin_role
    from .fichas import ficha_data
except ImportError:
    from battle import (
        DEFAULT_SPEED, MAX_BACKGROUND_BYTES, MAX_COLS, MAX_ROWS, MIN_GRID, PIN_KINDS, TILE_TYPES, BattleService,
        clean_npc_attacks, clean_terrain_name, fog_of, tiles_of, BLOCKING_TILES,
    )
    from database import is_admin_role
    from fichas import ficha_data

MAX_LAYOUT_PINS = 80
MAX_NAME = 40
MAX_DESCRIPTION = 300
MAX_NOTES = 2000


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _int(value, low, high, default=None, what="value"):
    if value in (None, ""):
        if default is None:
            raise ValueError(f"Missing {what}.")
        return default
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{what} must be a whole number.") from None
    if not low <= number <= high:
        raise ValueError(f"{what} must be between {low} and {high}.")
    return number


def _cell(value, cols, rows):
    """'x,y' / [x, y] / (x, y) -> (x, y) inside the grid, else None."""
    try:
        if isinstance(value, str):
            x, y = (int(part) for part in value.split(","))
        else:
            x, y = int(value[0]), int(value[1])
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    return (x, y) if 0 <= x < cols and 0 <= y < rows else None


def clean_layout(data):
    """Validate a template from the editor. Returns the stored form:
    {name, description, cols, rows, tiles {'x,y': TYPE}, pins [...],
    fog {on, revealed ['x,y']}, notes, background, background_opacity}."""
    if not isinstance(data, dict):
        raise ValueError("A layout is a set of fields.")
    name = " ".join(str(data.get("name") or "").split())
    if not name or len(name) > MAX_NAME:
        raise ValueError(f"Give the layout a name (max {MAX_NAME} characters).")
    description = str(data.get("description") or "").strip()[:MAX_DESCRIPTION]
    notes = str(data.get("notes") or "").strip()[:MAX_NOTES]
    cols = _int(data.get("cols"), MIN_GRID, MAX_COLS, what="Width")
    rows = _int(data.get("rows"), MIN_GRID, MAX_ROWS, what="Height")
    tiles = {}
    raw_tiles = data.get("tiles") if isinstance(data.get("tiles"), dict) else {}
    for key, tile in raw_tiles.items():
        tile = str(tile or "").upper()
        cell = _cell(key, cols, rows)
        if cell is None or tile in ("", "FLOOR"):
            continue
        if tile not in TILE_TYPES:
            try:
                tile = clean_terrain_name(tile)          # 10.16: one of the GM's TERRAIN TYPES
            except ValueError:
                raise ValueError(f"Unknown tile type {tile}.") from None
        tiles[f"{cell[0]},{cell[1]}"] = tile
    pins, taken = [], {}
    raw_pins = data.get("pins") if isinstance(data.get("pins"), list) else []
    if len(raw_pins) > MAX_LAYOUT_PINS:
        raise ValueError(f"At most {MAX_LAYOUT_PINS} pins in a layout.")
    for raw in raw_pins:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or "").upper()
        if kind not in PIN_KINDS:
            raise ValueError("Pin type must be PLAYER, ALLY or ENEMY.")
        pin_name = " ".join(str(raw.get("name") or "").split())
        if not pin_name or len(pin_name) > MAX_NAME:
            raise ValueError(f"Every pin needs a name (max {MAX_NAME} characters).")
        cell = _cell((raw.get("x"), raw.get("y")), cols, rows)
        if cell is None:
            raise ValueError(f"{pin_name} is outside the map.")
        if tiles.get(f"{cell[0]},{cell[1]}") in BLOCKING_TILES:
            raise ValueError(f"{pin_name} stands on a wall ({cell[0]},{cell[1]}).")
        if cell in taken:
            raise ValueError(f"{pin_name} and {taken[cell]} are on the same cell ({cell[0]},{cell[1]}).")
        taken[cell] = pin_name
        preset = raw.get("preset_initiative")
        pins.append({
            "kind": kind, "name": pin_name, "x": cell[0], "y": cell[1],
            "max_hp": _int(raw.get("max_hp"), 1, 9999, 10, f"{pin_name}'s max HP"),
            "preset_initiative": None if preset in (None, "", 0, "0") else _int(
                preset, 1, 99, what=f"{pin_name}'s turn value"),
            "hidden": bool(raw.get("hidden")),
            "sheet_id": int(raw["sheet_id"]) if str(raw.get("sheet_id") or "").isdigit() else None,
            "move_speed": _int(raw.get("move_speed"), 0, 30, DEFAULT_SPEED, f"{pin_name}'s movement"),
            "attacks": clean_npc_attacks(raw.get("attacks")),
        })
    fog_raw = data.get("fog") if isinstance(data.get("fog"), dict) else {}
    revealed = set()
    for value in fog_raw.get("revealed") or []:
        cell = _cell(value, cols, rows)
        if cell is not None:
            revealed.add(f"{cell[0]},{cell[1]}")
    background = str(data.get("background") or "")
    if len(background) * 3 // 4 > MAX_BACKGROUND_BYTES:
        raise ValueError("That image is too large (max 3 MB after compression).")
    return {
        "name": name, "description": description, "notes": notes, "cols": cols, "rows": rows,
        "tiles": tiles, "pins": pins, "fog": {"on": bool(fog_raw.get("on")), "revealed": sorted(revealed)},
        "background": background,
        "background_opacity": _int(data.get("background_opacity"), 10, 100, 70, "Background opacity"),
    }


class LayoutService:
    def __init__(self, database):
        self.db = database

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _admin(con, actor_id):
        row = con.execute("SELECT id, role, active FROM users WHERE id=?", (int(actor_id),)).fetchone()
        if not row or not row["active"] or not is_admin_role(row["role"]):
            raise PermissionError("Only the GM uses the map editor.")
        return row

    @staticmethod
    def _row(con, layout_id):
        row = con.execute("SELECT * FROM battle_layouts WHERE id=?", (int(layout_id),)).fetchone()
        if not row:
            raise ValueError("That layout no longer exists.")
        return dict(row)

    @staticmethod
    def _pack(row, full=True):
        try:
            body = json.loads(row["layout_json"] or "{}")
        except (TypeError, ValueError):
            body = {}
        body = body if isinstance(body, dict) else {}
        pins = body.get("pins") if isinstance(body.get("pins"), list) else []
        packed = {
            "id": int(row["id"]), "name": row["name"], "description": row["description"],
            "cols": int(row["grid_cols"]), "rows": int(row["grid_rows"]), "updated_at": row["updated_at"],
            "version": int(row["version"]), "pin_count": len(pins),
            "tile_count": len(body.get("tiles") or {}), "has_background": bool(row["background_b64"]),
            "spawns": sum(1 for pin in pins if pin.get("kind") == "PLAYER" and not pin.get("sheet_id")),
            "enemies": sum(1 for pin in pins if pin.get("kind") == "ENEMY"),
        }
        if full:
            packed.update({
                "tiles": body.get("tiles") or {}, "pins": pins, "notes": body.get("notes") or "",
                "fog": body.get("fog") or {"on": False, "revealed": []},
                "background": row["background_b64"] or "", "background_opacity": int(row["background_opacity"]),
            })
        return packed

    def _clash(self, con, name, layout_id=None):
        for row in con.execute("SELECT id, name FROM battle_layouts").fetchall():
            if row["name"].strip().lower() == name.lower() and int(row["id"]) != int(layout_id or 0):
                raise ValueError(f"There is already a layout called {row['name']}.")

    def _write(self, con, layout, actor_id, layout_id=None, expected_version=None):
        body = json.dumps({"tiles": layout["tiles"], "pins": layout["pins"], "fog": layout["fog"],
                           "notes": layout["notes"]}, ensure_ascii=False)
        self._clash(con, layout["name"], layout_id)
        if layout_id is None:
            return int(con.execute(
                """INSERT INTO battle_layouts(name,description,grid_cols,grid_rows,layout_json,background_b64,
                       background_opacity,created_by,created_at,updated_at,updated_by)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                (layout["name"], layout["description"], layout["cols"], layout["rows"], body, layout["background"],
                 layout["background_opacity"], int(actor_id), _now(), _now(), int(actor_id)),
            ).fetchone()[0])
        row = self._row(con, layout_id)
        if expected_version is not None and int(row["version"]) != int(expected_version):
            raise ValueError("Someone else saved this layout meanwhile: reopen it (your edits stay in the editor "
                             "if you SAVE AS a new name).")
        con.execute(
            """UPDATE battle_layouts SET name=?, description=?, grid_cols=?, grid_rows=?, layout_json=?,
                   background_b64=?, background_opacity=?, updated_at=?, updated_by=?, version=version+1
               WHERE id=?""",
            (layout["name"], layout["description"], layout["cols"], layout["rows"], body, layout["background"],
             layout["background_opacity"], _now(), int(actor_id), int(layout_id)),
        )
        return int(layout_id)

    # --------------------------------------------------------------- CRUD
    def list_layouts(self, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            return [self._pack(dict(row), full=False) for row in con.execute(
                "SELECT * FROM battle_layouts ORDER BY LOWER(name)").fetchall()]

    def get_layout(self, layout_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            return self._pack(self._row(con, layout_id))

    def save_layout(self, data, actor_id, layout_id=None, expected_version=None):
        """Create (``layout_id`` None) or overwrite a layout. Returns its id."""
        layout = clean_layout(data)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            return self._write(con, layout, actor_id, layout_id, expected_version)

    def delete_layout(self, layout_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._row(con, layout_id)
            con.execute("DELETE FROM battle_layouts WHERE id=?", (int(layout_id),))

    def duplicate_layout(self, layout_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            layout = self._pack(self._row(con, layout_id))
            names = {row["name"].strip().lower() for row in con.execute("SELECT name FROM battle_layouts").fetchall()}
            base = layout["name"][:MAX_NAME - 9]
            name, number = f"{base} (copy)", 2
            while name.lower() in names:
                name, number = f"{base} (copy {number})", number + 1
            return self._write(con, clean_layout({**layout, "name": name}), actor_id)

    def layout_from_session(self, session_id, actor_id, name):
        """SAVE AS LAYOUT on a battle map: its size, terrain, fog, picture and
        pins. Players' pins become spawn points (the next battle has its own
        players); enemies / allies keep their ficha."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            session = con.execute("SELECT * FROM battle_sessions WHERE id=?", (int(session_id),)).fetchone()
            if not session:
                raise ValueError("That battle no longer exists.")
            session = dict(session)
            background = con.execute("SELECT image_b64, opacity FROM battle_backgrounds WHERE session_id=?",
                                     (int(session_id),)).fetchone()
            pins, spawn = [], 0
            for row in con.execute("SELECT * FROM battle_pins WHERE session_id=? ORDER BY id",
                                   (int(session_id),)).fetchall():
                pin = dict(row)
                max_hp = int(pin["max_hp"])
                if pin.get("sheet_id"):
                    sheet = con.execute("SELECT data_json FROM character_sheets WHERE id=?",
                                        (int(pin["sheet_id"]),)).fetchone()
                    if sheet:
                        max_hp = int(ficha_data(sheet["data_json"])["vida"])
                if pin["kind"] == "PLAYER":
                    spawn += 1
                    pins.append({"kind": "PLAYER", "name": f"Spawn {spawn}", "x": pin["grid_x"], "y": pin["grid_y"],
                                 "max_hp": max_hp})
                    continue
                pins.append({"kind": pin["kind"], "name": pin["name"], "x": pin["grid_x"], "y": pin["grid_y"],
                             "max_hp": max_hp, "preset_initiative": pin.get("preset_initiative"),
                             "hidden": bool(pin["hidden"]), "sheet_id": pin.get("sheet_id"),
                             "move_speed": pin.get("move_speed"), "attacks": pin.get("attacks_json") or []})
            fog = fog_of(session)
            layout = clean_layout({
                "name": name, "description": f"Saved from the battle {session['title']}",
                "cols": session["grid_cols"], "rows": session["grid_rows"], "tiles": tiles_of(session["tiles_json"]),
                "pins": pins, "fog": {"on": fog["on"], "revealed": sorted(fog["revealed"])},
                "background": background["image_b64"] if background else "",
                "background_opacity": background["opacity"] if background else 70,
            })
            return self._write(con, layout, actor_id)

    # --------------------------------------------------- into a battle
    def apply_layout(self, layout_id, actor_id, session_id=None, title=None, with_players=True):
        """Load a layout: a NEW battle map (``session_id`` None) or the map
        of a battle still in SETUP (its pins stay; the template's are added).
        Returns the battle's id."""
        battle = BattleService(self.db)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            layout = self._pack(self._row(con, layout_id))
            cols, rows, tiles = layout["cols"], layout["rows"], dict(layout["tiles"])
            fog = json.dumps({"on": bool(layout["fog"].get("on")), "revealed": list(layout["fog"].get("revealed") or [])})
            title = " ".join(str(title or layout["name"]).split())[:80]
            if session_id is None:
                session_id = int(con.execute(
                    """INSERT INTO battle_sessions(title,grid_cols,grid_rows,tiles_json,fog_json,created_by,
                           created_at,updated_at) VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
                    (title, cols, rows, json.dumps(tiles), fog, int(actor_id), _now(), _now()),
                ).fetchone()[0])
            else:
                session = con.execute("SELECT * FROM battle_sessions WHERE id=?", (int(session_id),)).fetchone()
                if not session:
                    raise ValueError("That battle no longer exists.")
                if session["status"] == "BATTLE":
                    raise ValueError("That battle is running: end it first, or load the layout as a new battle.")
                con.execute("UPDATE battle_sessions SET grid_cols=?, grid_rows=?, tiles_json=?, fog_json=?, title=? "
                            "WHERE id=?", (cols, rows, json.dumps(tiles), fog, title, int(session_id)))
                con.execute("DELETE FROM battle_effects WHERE session_id=?", (int(session_id),))
                battle._pull_pins_inside(con, int(session_id), cols, rows, tiles)
            con.execute("DELETE FROM battle_backgrounds WHERE session_id=?", (int(session_id),))
            if layout["background"]:
                con.execute("INSERT INTO battle_backgrounds(session_id,image_b64,opacity,updated_at) VALUES(?,?,?,?)",
                            (int(session_id), layout["background"], layout["background_opacity"], _now()))
            con.execute("UPDATE battle_sessions SET background_version=background_version+1 WHERE id=?",
                        (int(session_id),))
            taken = {(int(row["grid_x"]), int(row["grid_y"])) for row in con.execute(
                "SELECT grid_x, grid_y FROM battle_pins WHERE session_id=?", (int(session_id),)).fetchall()}
            linked = {int(row["sheet_id"]) for row in con.execute(
                "SELECT sheet_id FROM battle_pins WHERE session_id=? AND sheet_id IS NOT NULL",
                (int(session_id),)).fetchall()}

            def free_cell(preferred=None):
                if preferred is not None and preferred not in taken:
                    return preferred
                for y in range(rows):
                    for x in range(cols):
                        if (x, y) not in taken and tiles.get(f"{x},{y}") not in BLOCKING_TILES:
                            return x, y
                raise ValueError("The map is full: no free cell for every pin.")

            def place(kind, name, cell, max_hp, hp=None, preset=None, hidden=False, sheet_id=None, user_id=None,
                      speed=DEFAULT_SPEED, attacks=()):
                taken.add(cell)
                con.execute(
                    """INSERT INTO battle_pins(session_id,kind,name,user_id,grid_x,grid_y,hp,max_hp,preset_initiative,
                           hidden,created_at,updated_at,sheet_id,move_speed,attacks_json)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (int(session_id), kind, name[:40], user_id, cell[0], cell[1], max_hp if hp is None else hp,
                     max_hp, preset, int(bool(hidden)), _now(), _now(), sheet_id, int(speed),
                     json.dumps(list(attacks or []), ensure_ascii=False)),
                )

            spawns = []
            for pin in layout["pins"]:
                cell = (int(pin["x"]), int(pin["y"]))
                if pin["kind"] == "PLAYER" and not pin.get("sheet_id"):
                    spawns.append(cell)
                    continue
                sheet = con.execute("SELECT * FROM character_sheets WHERE id=?",
                                    (int(pin["sheet_id"]),)).fetchone() if pin.get("sheet_id") else None
                if sheet is not None and int(sheet["id"]) in linked:
                    continue                                # that ficha is already on this map
                hp = max_hp = int(pin["max_hp"])
                if sheet is not None:
                    data = ficha_data(sheet["data_json"])
                    hp, max_hp = int(data["vida_atual"]), int(data["vida"])
                    linked.add(int(sheet["id"]))
                place(pin["kind"], pin["name"], free_cell(cell), max_hp, hp, pin.get("preset_initiative"),
                      pin.get("hidden"), int(sheet["id"]) if sheet is not None else None,
                      # (0 = can't move, e.g. a turret: "or" turned it into the default)
                      speed=DEFAULT_SPEED if pin.get("move_speed") is None else pin["move_speed"],
                      attacks=pin.get("attacks") or [])
            placed_players = 0
            if with_players:
                operation_id = battle._active_operation_id(con)
                players = con.execute(
                    """SELECT u.id, u.display_name, u.discord_id FROM operation_attendees a
                       JOIN users u ON u.id=a.user_id WHERE a.operation_id=? ORDER BY u.display_name""",
                    (operation_id,),
                ).fetchall() if operation_id else []
                for player in players:
                    sheet = None
                    if player["discord_id"]:
                        owned = [dict(row) for row in con.execute(
                            "SELECT * FROM character_sheets WHERE owner_discord_id=? ORDER BY id",
                            (str(player["discord_id"]),)).fetchall()]
                        sheet = next((row for row in owned if ficha_data(row["data_json"]).get("principal")),
                                     owned[0] if owned else None)
                    if sheet is not None and int(sheet["id"]) in linked:
                        continue
                    if sheet is None and con.execute(
                            "SELECT 1 FROM battle_pins WHERE session_id=? AND user_id=?",
                            (int(session_id), int(player["id"]))).fetchone():
                        continue
                    while spawns and spawns[0] in taken:
                        spawns.pop(0)
                    cell = free_cell(spawns.pop(0) if spawns else None)
                    if sheet is not None:
                        data = ficha_data(sheet["data_json"])
                        place("PLAYER", sheet["name"], cell, int(data["vida"]), int(data["vida_atual"]),
                              sheet_id=int(sheet["id"]), user_id=int(player["id"]))
                        linked.add(int(sheet["id"]))
                    else:
                        place("PLAYER", str(player["display_name"]), cell, 20, user_id=int(player["id"]))
                    placed_players += 1
            BattleService._reveal_around_players(con, session_id)
            BattleService._touch(con, session_id, [f"Map loaded from the layout {layout['name']}"
                                                   + (f" ({placed_players} player(s) placed)" if placed_players else "")])
            return int(session_id)

"""Shared campaign-map and tabletop operation rules."""
from __future__ import annotations

import json
import math
import random
import re
from datetime import datetime, timezone

if __package__:
    from .database import is_admin_role
else:
    from database import is_admin_role

MAP_WIDTH = 1374
MAP_HEIGHT = 831
OWNERS = ("NEUTRAL", "LSH", "ENEMY", "GOVERNMENT")
RISKS = ("LOW", "MEDIUM", "HIGH")
SETTING_LABELS = {
    "auto_recon_cost": "Auto recon base-point cost",
    "manual_recon_cost": "Manual recon base-point cost",
    "defend_cost": "Defend base-point cost",
    "conquer_cost": "Conquer base-point cost",
    "extraction_cost": "Extraction base-point cost",
    "relocation_low_chance": "Relocation chance at LOW risk (%)",
    "relocation_medium_chance": "Relocation chance at MEDIUM risk (%)",
    "relocation_high_chance": "Relocation chance at HIGH risk (%)",
    "government_interventions_per_operation": "Government interventions each operation",
}
RISK_CHANCE_KEYS = {
    "LOW": "relocation_low_chance",
    "MEDIUM": "relocation_medium_chance",
    "HIGH": "relocation_high_chance",
}


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def normalize_polygon(points):
    if not isinstance(points, (list, tuple)) or len(points) < 3:
        raise ValueError("A plot needs at least three boundary points.")
    normalized = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("Plot points must be coordinate pairs.")
        x, y = float(point[0]), float(point[1])
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("Plot coordinates must be finite numbers.")
        if not (0 <= x <= MAP_WIDTH and 0 <= y <= MAP_HEIGHT):
            raise ValueError("Plot boundary is outside the map image.")
        if not normalized or (x, y) != normalized[-1]:
            normalized.append((x, y))
    if len(normalized) > 1 and normalized[0] == normalized[-1]:
        normalized.pop()
    if len(normalized) < 3:
        raise ValueError("A plot needs at least three distinct boundary points.")
    area = abs(sum(
        normalized[i][0] * normalized[(i + 1) % len(normalized)][1]
        - normalized[(i + 1) % len(normalized)][0] * normalized[i][1]
        for i in range(len(normalized))
    )) / 2
    edges = [
        (normalized[index], normalized[(index + 1) % len(normalized)])
        for index in range(len(normalized))
    ]
    for index, (start, end) in enumerate(edges):
        for other_index in range(index + 1, len(edges)):
            if other_index in ((index + 1) % len(edges), (index - 1) % len(edges)):
                continue
            other_start, other_end = edges[other_index]
            if _segments_intersect(start, end, other_start, other_end):
                raise ValueError("Plot boundary lines cannot cross or overlap.")
    if area < 4:
        raise ValueError("The plot boundary is too small to be a usable map area.")
    return normalized


def point_in_polygon(point, polygon):
    x, y = point
    inside = False
    for index, (x1, y1) in enumerate(polygon):
        x2, y2 = polygon[(index + 1) % len(polygon)]
        if (y1 > y) != (y2 > y):
            crossing_x = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < crossing_x:
                inside = not inside
    return inside


def _orientation(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_intersect(a, b, c, d):
    epsilon = 1e-8
    return (
        _orientation(a, b, c) * _orientation(a, b, d) <= epsilon
        and _orientation(c, d, a) * _orientation(c, d, b) <= epsilon
        and max(min(a[0], b[0]), min(c[0], d[0])) <= min(max(a[0], b[0]), max(c[0], d[0])) + epsilon
        and max(min(a[1], b[1]), min(c[1], d[1])) <= min(max(a[1], b[1]), max(c[1], d[1])) + epsilon
    )


def _point_segment_distance(point, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    if dx == 0 and dy == 0:
        return math.dist(point, start)
    fraction = max(0, min(1, (
        (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    ) / (dx * dx + dy * dy)))
    projection = (start[0] + fraction * dx, start[1] + fraction * dy)
    return math.dist(point, projection)


def plots_are_adjacent(first, second, tolerance=7):
    """Treat plots sharing or nearly sharing a drawn boundary as neighbors."""
    a = normalize_polygon(first)
    b = normalize_polygon(second)
    for index, start_a in enumerate(a):
        end_a = a[(index + 1) % len(a)]
        for other_index, start_b in enumerate(b):
            end_b = b[(other_index + 1) % len(b)]
            if _segments_intersect(start_a, end_a, start_b, end_b):
                return True
            if min(
                _point_segment_distance(start_a, start_b, end_b),
                _point_segment_distance(end_a, start_b, end_b),
                _point_segment_distance(start_b, start_a, end_a),
                _point_segment_distance(end_b, start_a, end_a),
            ) <= tolerance:
                return True
    return False


class OperationService:
    def __init__(self, database):
        self.db = database

    @staticmethod
    def _admin(con, actor_id):
        actor = con.execute(
            "SELECT id, role, active FROM users WHERE id=?", (actor_id,)
        ).fetchone()
        if not actor or not actor["active"] or not is_admin_role(actor["role"]):
            raise PermissionError("Administrator privileges are required.")
        return actor

    def list_plots(self, include_unrevealed=False, viewer_id=None):
        with self.db.connect() as con:
            active = con.execute("SELECT id FROM operations WHERE status='ACTIVE'").fetchone()
            operation_id = int(active["id"]) if active else 0
            if viewer_id is not None and active:
                attendee = con.execute(
                    "SELECT 1 FROM operation_attendees WHERE operation_id=? AND user_id=?",
                    (operation_id, int(viewer_id)),
                ).fetchone()
                if not attendee:
                    operation_id = 0
            if include_unrevealed and viewer_id is not None:
                actor = con.execute(
                    "SELECT role, active FROM users WHERE id=?", (int(viewer_id),)
                ).fetchone()
                if not actor or not actor["active"] or not is_admin_role(actor["role"]):
                    raise PermissionError("Administrator privileges are required.")
            visibility = (
                "CASE WHEN gi.plot_id IS NOT NULL THEN 'GOVERNMENT' ELSE p.owner END"
                if include_unrevealed else
                """CASE
                    WHEN gi.plot_id IS NOT NULL AND (i.plot_id IS NULL OR i.visible_from_operation_id>?) THEN 'NEUTRAL'
                    WHEN gi.plot_id IS NOT NULL THEN 'GOVERNMENT'
                    WHEN p.owner IN ('ENEMY','GOVERNMENT') AND (i.plot_id IS NULL OR i.visible_from_operation_id>?) THEN 'NEUTRAL'
                    ELSE p.owner END"""
            )
            visibility_args = () if include_unrevealed else (operation_id, operation_id)
            rows = con.execute(
                f"""SELECT p.*, {visibility} AS visible_owner,
                          m.id AS mission_id, m.title AS mission_title,
                          m.description AS mission_description, m.danger AS mission_danger,
                          m.threats AS mission_threats, m.recommended_team AS mission_team,
                          m.intel AS mission_intel, m.rewards AS mission_rewards,
                          m.relocation_risk AS mission_relocation_risk,
                          m.recon_count AS mission_recon_count,
                          m.completed_at AS mission_completed_at,
                          m.extracted_at AS mission_extracted_at,
                          COALESCE(mi.recon_type, smr.recon_type) AS intel_recon_type
                   FROM map_plots p
                   LEFT JOIN map_missions m ON m.plot_id=p.id AND m.active=1
                   LEFT JOIN government_interventions gi
                     ON gi.plot_id=p.id AND gi.operation_id=?
                   LEFT JOIN map_plot_intel i ON i.plot_id=p.id AND (
                       i.owner_at_recon=p.owner OR
                       (gi.plot_id IS NOT NULL AND i.owner_at_recon='GOVERNMENT'
                        AND i.operation_id=gi.operation_id))
                   LEFT JOIN map_mission_intel mi ON mi.mission_id=m.id
                    AND mi.visible_from_operation_id<=?
                    AND mi.discovered_operation_id=(
                        SELECT MAX(mi2.discovered_operation_id) FROM map_mission_intel mi2
                        WHERE mi2.mission_id=m.id AND mi2.visible_from_operation_id<=?)
                   LEFT JOIN operation_mission_reports smr
                     ON smr.mission_id=m.id AND smr.operation_id=? AND smr.recon_type='SYSTEM'
                   ORDER BY p.id""",
                (*visibility_args, operation_id, operation_id, operation_id, operation_id),
            ).fetchall()
            result = []
            for row in rows:
                plot = dict(row)
                plot["polygon"] = json.loads(plot.pop("polygon_json"))
                plot["owner"] = plot.pop("visible_owner")
                if plot["mission_id"] is None:
                    plot["mission"] = None
                else:
                    mission = {
                        "id": plot["mission_id"],
                        "recon_count": plot["mission_recon_count"],
                        "revealed": bool(include_unrevealed or plot["intel_recon_type"]),
                        "intel_level": plot["intel_recon_type"],
                        "system_recon": plot["intel_recon_type"] == "SYSTEM",
                    }
                    if mission["revealed"]:
                        mission.update(
                            title=plot["mission_title"], description=plot["mission_description"],
                            danger=plot["mission_danger"],
                            relocation_risk=plot["mission_relocation_risk"],
                            recommended_team=plot["mission_team"],
                            completed=bool(plot["mission_completed_at"]),
                            extracted=bool(plot["mission_extracted_at"]),
                        )
                        if include_unrevealed or plot["intel_recon_type"] == "MANUAL":
                            mission.update(
                                threats=plot["mission_threats"], intel=plot["mission_intel"],
                                rewards=plot["mission_rewards"],
                            )
                    plot["mission"] = mission
                for key in (
                    "mission_id", "mission_title", "mission_description", "mission_danger",
                    "mission_threats", "mission_team", "mission_intel", "mission_rewards",
                    "mission_relocation_risk", "mission_recon_count", "mission_completed_at",
                    "mission_extracted_at", "intel_recon_type",
                ):
                    plot.pop(key)
                result.append(plot)
            return result

    def set_manual_adjacency(self, plot_id, adjacent_plot_id, actor_id, linked=True):
        plot_id, adjacent_plot_id = int(plot_id), int(adjacent_plot_id)
        if plot_id == adjacent_plot_id:
            raise ValueError("A plot cannot be linked as its own neighbor.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            for first, second in ((plot_id, adjacent_plot_id), (adjacent_plot_id, plot_id)):
                if linked:
                    con.execute(
                        "INSERT INTO operation_plot_adjacency(plot_id,adjacent_plot_id) VALUES(?,?) ON CONFLICT DO NOTHING",
                        (first, second),
                    )
                else:
                    con.execute(
                        "DELETE FROM operation_plot_adjacency WHERE plot_id=? AND adjacent_plot_id=?",
                        (first, second),
                    )

    def add_saved_color(self, name, color, actor_id):
        name, color = str(name).strip(), str(color).strip().upper()
        if not name or not re.fullmatch(r"#[0-9A-F]{6}", color):
            raise ValueError("Enter a palette name and a valid #RRGGBB color.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            con.execute(
                "INSERT INTO operation_saved_colors(name,hex_color,created_by) VALUES(?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET hex_color=excluded.hex_color",
                (name, color, actor_id),
            )

    def saved_colors(self):
        with self.db.connect() as con:
            return con.execute(
                "SELECT id,name,hex_color FROM operation_saved_colors ORDER BY name"
            ).fetchall()

    def delete_saved_color(self, color_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                "DELETE FROM operation_saved_colors WHERE id=? RETURNING id",
                (int(color_id),),
            )
            if not cursor.fetchone():
                raise ValueError("Saved color not found.")

    def create_bank_mission(
        self, title, description, danger, threats="", recommended_team="",
        intel="", rewards="", actor_id=None,
    ):
        title, description, danger = str(title).strip(), str(description).strip(), str(danger).upper()
        if not title or not description or danger not in RISKS:
            raise ValueError("Mission title, briefing, and valid danger are required.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                """INSERT INTO operation_mission_bank
                   (title,description,danger,threats,recommended_team,intel,rewards,created_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?) RETURNING id""",
                (title, description, danger, str(threats).strip(), str(recommended_team).strip(),
                 str(intel).strip(), str(rewards).strip(), actor_id, now_iso()),
            )
            return int(cursor.fetchone()[0])

    def mission_bank(self):
        with self.db.connect() as con:
            return con.execute(
                "SELECT id,title,danger FROM operation_mission_bank ORDER BY id"
            ).fetchall()

    def delete_bank_mission(self, mission_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                "DELETE FROM operation_mission_bank WHERE id=? RETURNING id",
                (int(mission_id),),
            )
            if not cursor.fetchone():
                raise ValueError("Mission bank entry not found.")

    def create_plot(self, name, points, actor_id):
        name = str(name).strip()
        if not name:
            raise ValueError("Plot name is required.")
        polygon = normalize_polygon(points)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cur = con.execute(
                """INSERT INTO map_plots(name, polygon_json, created_by, updated_at)
                   VALUES(?,?,?,?) RETURNING id""",
                (name, json.dumps(polygon), actor_id, now_iso()),
            )
            return int(cur.fetchone()[0])

    def next_plot_name(self):
        with self.db.connect() as con:
            rows = con.execute("SELECT name FROM map_plots").fetchall()
            numbers = [int(row["name"]) for row in rows if str(row["name"]).isdigit()]
            return str(max(numbers, default=0) + 1)

    def update_plot_boundary(self, plot_id, points, actor_id):
        polygon = normalize_polygon(points)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                "UPDATE map_plots SET polygon_json=?, updated_at=? WHERE id=? RETURNING id",
                (json.dumps(polygon), now_iso(), int(plot_id)),
            )
            if not cursor.fetchone():
                raise ValueError("Plot not found.")

    def update_plot_details(self, plot_id, name, custom_color, actor_id):
        name = str(name).strip()
        color = str(custom_color).strip()
        if not name:
            raise ValueError("Plot name is required.")
        if color and not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise ValueError("Plot color must be a six-digit hex color (for example #FF69B4).")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                "UPDATE map_plots SET name=?, custom_color=?, updated_at=? "
                "WHERE id=? RETURNING id",
                (name, color or None, now_iso(), int(plot_id)),
            )
            if not cursor.fetchone():
                raise ValueError("Plot not found.")

    def set_owner(self, plot_id, owner, actor_id):
        owner = str(owner).upper()
        if owner not in OWNERS:
            raise ValueError("Unknown territory owner.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                "UPDATE map_plots SET owner=?, updated_at=? WHERE id=? RETURNING id",
                (owner, now_iso(), int(plot_id)),
            )
            if not cursor.fetchone():
                raise ValueError("Plot not found.")
            con.execute("DELETE FROM map_plot_intel WHERE plot_id=?", (int(plot_id),))

    def create_mission(
        self, plot_id, title, description, danger, threats="", recommended_team="",
        intel="", rewards="", relocation_risk="LOW", actor_id=None,
    ):
        title = str(title).strip()
        description = str(description).strip()
        danger, relocation_risk = str(danger).upper(), str(relocation_risk).upper()
        if not title or not description:
            raise ValueError("Mission title and description are required.")
        if danger not in RISKS or relocation_risk not in RISKS:
            raise ValueError("Danger and relocation risk must be LOW, MEDIUM, or HIGH.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            plot = con.execute("SELECT id FROM map_plots WHERE id=?", (int(plot_id),)).fetchone()
            if not plot:
                raise ValueError("Select a saved plot before creating a mission.")
            if con.execute(
                "SELECT 1 FROM map_missions WHERE plot_id=? AND active=1",
                (int(plot_id),),
            ).fetchone():
                raise ValueError("This plot already has an active mission.")
            cursor = con.execute(
                """INSERT INTO map_missions
                   (plot_id,title,description,danger,threats,recommended_team,intel,
                    rewards,relocation_risk,created_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                (
                    int(plot_id), title, description, danger, str(threats).strip(),
                    str(recommended_team).strip(), str(intel).strip(),
                    str(rewards).strip(), relocation_risk, actor_id, now_iso(),
                ),
            )
            return int(cursor.fetchone()[0])

    def list_users(self):
        return self.db.list_users()

    def squads(self, user_id=None):
        with self.db.connect() as con:
            return con.execute(
                """SELECT s.id,s.name,s.created_by,s.leader_id,COUNT(m.user_id) AS member_count,
                          MAX(CASE WHEN mine.user_id IS NOT NULL THEN 1 ELSE 0 END) AS is_member
                   FROM operation_squads s LEFT JOIN operation_squad_members m ON m.squad_id=s.id
                   LEFT JOIN operation_squad_members mine
                     ON mine.squad_id=s.id AND mine.user_id=?
                   GROUP BY s.id ORDER BY s.name""",
                (int(user_id) if user_id is not None else -1,),
            ).fetchall()

    def create_squad(self, name, creator_id, member_ids, leader_id):
        name, creator_id, leader_id = str(name).strip(), int(creator_id), int(leader_id)
        members = set(map(int, member_ids))
        with self.db.connect() as con:
            creator = con.execute(
                "SELECT clearance,role,active FROM users WHERE id=?", (creator_id,)
            ).fetchone()
            if not creator or not creator["active"]:
                raise PermissionError("An active user is required.")
            admin_creator = is_admin_role(creator["role"])
            if not admin_creator and int(creator["clearance"]) < 4:
                raise PermissionError("Creating squads requires clearance level 4 or higher.")
            if admin_creator and creator_id in members:
                raise ValueError("An administrator-created squad cannot include its creator.")
            if not admin_creator:
                members.add(creator_id)
            if not name or not members or leader_id not in members:
                raise ValueError("Choose a squad name, members, and a member as operations leader.")
            placeholders = ",".join("?" for _ in members)
            active = con.execute(
                f"SELECT id FROM users WHERE active=1 AND id IN ({placeholders})",
                list(members),
            ).fetchall()
            if len(active) != len(members):
                raise ValueError("Squad members must be active accounts.")
            squad = con.execute(
                """INSERT INTO operation_squads(name,created_by,leader_id,created_at)
                   VALUES(?,?,?,?) RETURNING id""",
                (name, creator_id, leader_id, now_iso()),
            )
            squad_id = int(squad.fetchone()[0])
            chat = con.execute(
                """INSERT INTO message_conversations
                   (conversation_type,name,squad_id,created_by,created_at)
                   VALUES('SQUAD',?,?,?,?) RETURNING id""",
                (name, squad_id, creator_id, now_iso()),
            )
            chat_id = int(chat.fetchone()[0])
            for user_id in members:
                con.execute(
                    "INSERT INTO operation_squad_members(squad_id,user_id,joined_at) VALUES(?,?,?)",
                    (squad_id, user_id, now_iso()),
                )
                con.execute(
                    "INSERT INTO conversation_members(conversation_id,user_id,joined_at) VALUES(?,?,?)",
                    (chat_id, user_id, now_iso()),
                )
            return squad_id

    def request_squad_join(self, squad_id, user_id, request_text):
        request_text = str(request_text).strip()
        if not request_text:
            raise ValueError("Write a short request message.")
        with self.db.connect() as con:
            actor = con.execute(
                "SELECT active FROM users WHERE id=?", (int(user_id),)
            ).fetchone()
            if not actor or not actor["active"]:
                raise PermissionError("An active account is required to request squad membership.")
            if con.execute(
                "SELECT 1 FROM operation_squad_members WHERE squad_id=? AND user_id=?",
                (int(squad_id), int(user_id)),
            ).fetchone():
                raise ValueError("You are already a member of this squad.")
            if con.execute(
                "SELECT 1 FROM squad_join_requests WHERE squad_id=? AND user_id=? AND status='PENDING'",
                (int(squad_id), int(user_id)),
            ).fetchone():
                raise ValueError("You already have a pending request for this squad.")
            con.execute(
                "INSERT INTO squad_join_requests(squad_id,user_id,request_text,created_at) VALUES(?,?,?,?)",
                (int(squad_id), int(user_id), request_text, now_iso()),
            )

    def respond_squad_join(self, request_id, actor_id, approve):
        with self.db.connect() as con:
            request = con.execute(
                """SELECT r.*,s.created_by FROM squad_join_requests r
                   JOIN operation_squads s ON s.id=r.squad_id WHERE r.id=?""",
                (int(request_id),),
            ).fetchone()
            if not request or request["status"] != "PENDING":
                raise ValueError("Pending squad request not found.")
            if int(request["created_by"]) != int(actor_id):
                raise PermissionError("Only the squad creator can review this request.")
            con.execute(
                "UPDATE squad_join_requests SET status=? WHERE id=?",
                ("APPROVED" if approve else "REJECTED", int(request_id)),
            )
            if approve:
                con.execute(
                    "INSERT INTO operation_squad_members(squad_id,user_id,joined_at) VALUES(?,?,?)",
                    (request["squad_id"], request["user_id"], now_iso()),
                )
                chat = con.execute(
                    "SELECT id FROM message_conversations WHERE squad_id=?",
                    (request["squad_id"],),
                ).fetchone()
                con.execute(
                    "INSERT INTO conversation_members(conversation_id,user_id,joined_at) VALUES(?,?,?)",
                    (chat["id"], request["user_id"], now_iso()),
                )

    def pending_squad_requests(self, actor_id):
        with self.db.connect() as con:
            return con.execute(
                """SELECT r.id,r.squad_id,r.request_text,s.name AS squad_name,
                          u.display_name
                   FROM squad_join_requests r
                   JOIN operation_squads s ON s.id=r.squad_id
                   JOIN users u ON u.id=r.user_id
                   WHERE s.created_by=? AND r.status='PENDING' ORDER BY r.id""",
                (int(actor_id),),
            ).fetchall()

    def request_to_join_operation(self, operation_id, user_id, request_text):
        request_text = str(request_text).strip()
        if not request_text:
            raise ValueError("Write a short request message.")
        with self.db.connect() as con:
            actor = con.execute(
                "SELECT active FROM users WHERE id=?", (int(user_id),)
            ).fetchone()
            if not actor or not actor["active"]:
                raise PermissionError("An active account is required to request operation access.")
            operation = con.execute(
                "SELECT status FROM operations WHERE id=?", (int(operation_id),)
            ).fetchone()
            if not operation or operation["status"] != "ACTIVE":
                raise ValueError("That operation is not open for requests.")
            if con.execute(
                "SELECT 1 FROM operation_attendees WHERE operation_id=? AND user_id=?",
                (int(operation_id), int(user_id)),
            ).fetchone():
                raise ValueError("You are already participating in this operation.")
            if con.execute(
                "SELECT 1 FROM operation_join_requests WHERE operation_id=? AND user_id=? AND status='PENDING'",
                (int(operation_id), int(user_id)),
            ).fetchone():
                raise ValueError("You already have a pending request for this operation.")
            if con.execute(
                "SELECT 1 FROM operation_join_requests WHERE operation_id=? AND user_id=? AND status='APPROVED'",
                (int(operation_id), int(user_id)),
            ).fetchone():
                raise ValueError("You have already left or joined this operation; re-entry is not available.")
            con.execute(
                "INSERT INTO operation_join_requests(operation_id,user_id,request_text,created_at) VALUES(?,?,?,?)",
                (int(operation_id), int(user_id), request_text, now_iso()),
            )

    def list_operations(self):
        with self.db.connect() as con:
            return con.execute(
                """SELECT o.id,o.title,o.status,o.created_at,
                          COUNT(a.user_id) AS attendee_count
                   FROM operations o LEFT JOIN operation_attendees a ON a.operation_id=o.id
                   GROUP BY o.id ORDER BY o.id DESC LIMIT 50"""
            ).fetchall()

    def pending_operation_requests(self, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            return con.execute(
                """SELECT r.id,r.operation_id,r.request_text,o.title,
                          u.id AS user_id,u.display_name
                   FROM operation_join_requests r
                   JOIN operations o ON o.id=r.operation_id
                   JOIN users u ON u.id=r.user_id
                   WHERE r.status='PENDING' AND o.status='ACTIVE' ORDER BY r.id"""
            ).fetchall()

    def respond_operation_request(self, request_id, actor_id, approve):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            request = con.execute(
                "SELECT * FROM operation_join_requests WHERE id=? AND status='PENDING'",
                (int(request_id),),
            ).fetchone()
            if not request:
                raise ValueError("Pending operation request not found.")
            con.execute(
                "UPDATE operation_join_requests SET status=? WHERE id=?",
                ("APPROVED" if approve else "REJECTED", int(request_id)),
            )
            if approve:
                user = con.execute(
                    "SELECT role,active FROM users WHERE id=?", (request["user_id"],)
                ).fetchone()
                if not user or not user["active"]:
                    raise ValueError("That account is no longer active.")
                receives_points = not is_admin_role(user["role"])
                con.execute(
                    "INSERT INTO operation_attendees(operation_id,user_id,points_awarded) VALUES(?,?,?)",
                    (request["operation_id"], request["user_id"], int(receives_points)),
                )
                if receives_points:
                    con.execute(
                        """INSERT INTO operation_points(user_id,balance) VALUES(?,1)
                           ON CONFLICT(user_id) DO UPDATE SET balance=operation_points.balance+1""",
                        (request["user_id"],),
                    )

    def leave_operation(self, user_id):
        with self.db.connect() as con:
            operation = con.execute(
                "SELECT id FROM operations WHERE status='ACTIVE'"
            ).fetchone()
            if not operation:
                raise ValueError("There is no active operation.")
            cursor = con.execute(
                "DELETE FROM operation_attendees WHERE operation_id=? AND user_id=? RETURNING user_id",
                (operation["id"], int(user_id)),
            )
            if not cursor.fetchone():
                raise ValueError("You are not participating in the active operation.")

    def create_group_chat(self, name, creator_id, member_ids):
        name = str(name).strip()
        members = set(map(int, member_ids)) | {int(creator_id)}
        if not name or len(members) < 2:
            raise ValueError("A group needs a name and at least one other user.")
        with self.db.connect() as con:
            placeholders = ",".join("?" for _ in members)
            active = con.execute(
                f"SELECT id FROM users WHERE active=1 AND id IN ({placeholders})",
                list(members),
            ).fetchall()
            if len(active) != len(members):
                raise ValueError("All group members must be active accounts.")
            cursor = con.execute(
                """INSERT INTO message_conversations(conversation_type,name,created_by,created_at)
                   VALUES('GROUP',?,?,?) RETURNING id""",
                (name, int(creator_id), now_iso()),
            )
            conversation_id = int(cursor.fetchone()[0])
            for user_id in members:
                con.execute(
                    "INSERT INTO conversation_members(conversation_id,user_id,joined_at) VALUES(?,?,?)",
                    (conversation_id, user_id, now_iso()),
                )
            return conversation_id

    def dm_conversation(self, user_id, recipient_id):
        first, second = sorted((int(user_id), int(recipient_id)))
        if first == second:
            raise ValueError("Choose another user for a direct message.")
        with self.db.connect() as con:
            active_users = con.execute(
                "SELECT id FROM users WHERE active=1 AND id IN (?,?)", (first, second)
            ).fetchall()
            if len(active_users) != 2:
                raise ValueError("Direct messages require two active user accounts.")
            match = con.execute(
                """SELECT c.id FROM message_conversations c
                   JOIN conversation_members a ON a.conversation_id=c.id AND a.user_id=?
                   JOIN conversation_members b ON b.conversation_id=c.id AND b.user_id=?
                   WHERE c.conversation_type='DM'
                     AND (SELECT COUNT(*) FROM conversation_members x WHERE x.conversation_id=c.id)=2
                   LIMIT 1""",
                (first, second),
            ).fetchone()
            if match:
                return int(match["id"])
            cursor = con.execute(
                """INSERT INTO message_conversations(conversation_type,created_by,created_at)
                   VALUES('DM',?,?) RETURNING id""",
                (first, now_iso()),
            )
            conversation_id = int(cursor.fetchone()[0])
            for member in (first, second):
                con.execute(
                    "INSERT INTO conversation_members(conversation_id,user_id,joined_at) VALUES(?,?,?)",
                    (conversation_id, member, now_iso()),
                )
            return conversation_id

    def conversations(self, user_id):
        with self.db.connect() as con:
            return con.execute(
                """SELECT c.id,c.conversation_type,c.name,
                          (SELECT u.display_name FROM conversation_members other
                           JOIN users u ON u.id=other.user_id
                           WHERE other.conversation_id=c.id AND other.user_id<>?
                           ORDER BY other.user_id LIMIT 1) AS dm_name
                   FROM conversation_members mine
                   JOIN message_conversations c ON c.id=mine.conversation_id
                   WHERE mine.user_id=? ORDER BY c.id DESC""",
                (int(user_id), int(user_id)),
            ).fetchall()

    def send_message(self, conversation_id, sender_id, message):
        message = str(message).strip()
        if not message or len(message) > 4000:
            raise ValueError("Messages must contain 1 to 4000 characters.")
        with self.db.connect() as con:
            if not con.execute(
                "SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?",
                (int(conversation_id), int(sender_id)),
            ).fetchone():
                raise PermissionError("You are not a member of this conversation.")
            con.execute(
                "INSERT INTO user_messages(conversation_id,sender_id,message_text,created_at) VALUES(?,?,?,?)",
                (int(conversation_id), int(sender_id), message, now_iso()),
            )

    def messages(self, conversation_id, user_id, limit=100):
        with self.db.connect() as con:
            if not con.execute(
                "SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?",
                (int(conversation_id), int(user_id)),
            ).fetchone():
                raise PermissionError("You are not a member of this conversation.")
            return con.execute(
                """SELECT m.id,m.sender_id,m.message_text,m.created_at,u.display_name
                   FROM user_messages m JOIN users u ON u.id=m.sender_id
                   WHERE m.conversation_id=? ORDER BY m.id DESC LIMIT ?""",
                (int(conversation_id), max(1, min(int(limit), 300))),
            ).fetchall()[::-1]

    def messages_after(self, conversation_id, user_id, after_id):
        with self.db.connect() as con:
            if not con.execute(
                "SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?",
                (int(conversation_id), int(user_id)),
            ).fetchone():
                raise PermissionError("You are not a member of this conversation.")
            return con.execute(
                """SELECT m.id,m.sender_id,m.message_text,m.created_at,u.display_name
                   FROM user_messages m JOIN users u ON u.id=m.sender_id
                   WHERE m.conversation_id=? AND m.id>?
                   ORDER BY m.id LIMIT 100""",
                (int(conversation_id), int(after_id)),
            ).fetchall()

    def purge_expired_messages(self):
        with self.db.connect() as con:
            if self.db.is_postgres:
                con.execute(
                    """DELETE FROM user_messages
                       WHERE created_at::timestamptz < NOW() - INTERVAL '30 days'"""
                )
            else:
                con.execute(
                    "DELETE FROM user_messages WHERE julianday(created_at)<julianday('now','-30 days')"
                )

    def active_operation(self, viewer_id=None):
        with self.db.connect() as con:
            operation = con.execute(
                "SELECT * FROM operations WHERE status='ACTIVE'"
            ).fetchone()
            if not operation:
                return None
            result = dict(operation)
            if viewer_id is not None:
                attendee = con.execute(
                    """SELECT 1 FROM operation_attendees
                       WHERE operation_id=? AND user_id=?""",
                    (result["id"], int(viewer_id)),
                ).fetchone()
                if not attendee:
                    return {
                        "id": result["id"],
                        "title": None,
                        "status": result["status"],
                        "attendees": [],
                        "system_mission": None,
                        "present": False,
                    }
                result["present"] = True
            result["attendees"] = con.execute(
                """SELECT u.id, u.display_name, u.username, p.balance
                   FROM operation_attendees a
                   JOIN users u ON u.id=a.user_id
                   LEFT JOIN operation_points p ON p.user_id=u.id
                   WHERE a.operation_id=? ORDER BY u.display_name""",
                (result["id"],),
            ).fetchall()
            result["leader"] = con.execute(
                "SELECT id,display_name FROM users WHERE id=?",
                (result["leader_id"],),
            ).fetchone() if result.get("leader_id") else None
            actor = con.execute(
                "SELECT role FROM users WHERE id=?", (int(viewer_id),)
            ).fetchone() if viewer_id is not None else None
            result["government_plot_ids"] = (
                [
                    int(row["plot_id"]) for row in con.execute(
                        "SELECT plot_id FROM government_interventions WHERE operation_id=?",
                        (result["id"],),
                    ).fetchall()
                ]
                if actor and is_admin_role(actor["role"]) else []
            )
            if result.get("auto_mission_id"):
                result["system_mission"] = con.execute(
                    """SELECT m.title, m.description, m.danger, m.relocation_risk,
                              m.plot_id, p.name AS plot_name
                       FROM map_missions m JOIN map_plots p ON p.id=m.plot_id
                       WHERE m.id=?""",
                    (result["auto_mission_id"],),
                ).fetchone()
            else:
                result["system_mission"] = None
            return result

    def start_operation(self, title, user_ids, actor_id, squad_ids=(), excluded_user_ids=(), leader_id=None):
        title = str(title).strip()
        selected = set(int(user_id) for user_id in user_ids)
        excluded = {int(user_id) for user_id in excluded_user_ids}
        selected_squads = set(map(int, squad_ids))
        if not title:
            raise ValueError("Operation name is required.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            if con.execute("SELECT 1 FROM operations WHERE status='ACTIVE'").fetchone():
                raise ValueError("Close the active operation before starting another.")
            squad_leaders = []
            for squad_id in selected_squads:
                members = con.execute(
                    """SELECT m.user_id FROM operation_squad_members m
                       JOIN users u ON u.id=m.user_id
                       WHERE m.squad_id=? AND u.active=1""",
                    (squad_id,),
                ).fetchall()
                selected.update(int(row["user_id"]) for row in members)
                squad = con.execute(
                    "SELECT leader_id FROM operation_squads WHERE id=?", (squad_id,)
                ).fetchone()
                if not squad:
                    raise ValueError("Selected squad was not found.")
                squad_leaders.append(int(squad["leader_id"]))
            selected.difference_update(excluded)
            if not selected:
                raise ValueError("Select at least one present player.")
            placeholders = ",".join("?" for _ in selected)
            valid = con.execute(
                f"SELECT id,role FROM users WHERE active=1 AND id IN ({placeholders})",
                list(selected),
            ).fetchall()
            if len(valid) != len(selected):
                raise ValueError("One or more selected player accounts are inactive or missing.")
            if (leader_id is None and len(squad_leaders) == 1
                    and squad_leaders[0] in selected):
                leader_id = squad_leaders[0]
            if leader_id is not None and int(leader_id) not in selected:
                raise ValueError("The operation leader must be present.")
            cursor = con.execute(
                "INSERT INTO operations(title,created_by,created_at,leader_id) VALUES(?,?,?,?) RETURNING id",
                (title, actor_id, now_iso(), int(leader_id) if leader_id is not None else None),
            )
            operation_id = int(cursor.fetchone()[0])
            settings = self._settings(con)
            for mission in con.execute(
                "SELECT id,relocation_risk FROM map_missions WHERE active=1 AND recon_count>0"
            ).fetchall():
                risk = str(mission["relocation_risk"]).upper()
                if random.randrange(100) < settings[RISK_CHANCE_KEYS[risk]]:
                    con.execute(
                        "UPDATE map_missions SET active=0,relocated_at=?,last_relocation_operation_id=? WHERE id=? AND active=1",
                        (now_iso(), operation_id, mission["id"]),
                    )
                else:
                    next_risk = RISKS[min(RISKS.index(risk) + 1, len(RISKS) - 1)]
                    con.execute(
                        "UPDATE map_missions SET relocation_risk=?,last_relocation_operation_id=? WHERE id=? AND active=1",
                        (next_risk, operation_id, mission["id"]),
                    )
            for user in valid:
                user_id = int(user["id"])
                pays = not is_admin_role(user["role"])
                con.execute(
                    "INSERT INTO operation_attendees(operation_id,user_id,points_awarded) VALUES(?,?,?)",
                    (operation_id, user_id, int(pays)),
                )
                if pays:
                    con.execute(
                        "INSERT INTO operation_points(user_id,balance) VALUES(?,1) "
                        "ON CONFLICT(user_id) DO UPDATE SET balance=operation_points.balance+1",
                        (user_id,),
                    )
            intervention_count = settings.get("government_interventions_per_operation", 5)
            targets = con.execute(
                "SELECT id FROM map_plots WHERE owner NOT IN ('LSH','ENEMY') ORDER BY id"
            ).fetchall()
            previous = con.execute(
                """SELECT plot_id FROM government_interventions
                   WHERE operation_id=(SELECT MAX(id) FROM operations WHERE id<>?)""",
                (operation_id,),
            ).fetchall()
            previous_ids = {int(row["plot_id"]) for row in previous}
            fresh_targets = [row for row in targets if int(row["id"]) not in previous_ids]
            if len(fresh_targets) >= intervention_count:
                targets = fresh_targets
            random.shuffle(targets)
            for target in targets[:intervention_count]:
                con.execute(
                    "INSERT INTO government_interventions(operation_id,plot_id) VALUES(?,?)",
                    (operation_id, target["id"]),
                )
            available_plots = []
            for plot_row in con.execute(
                """SELECT p.id,p.polygon_json FROM map_plots p
                   LEFT JOIN map_missions m ON m.plot_id=p.id AND m.active=1
                   WHERE p.owner='NEUTRAL' AND m.id IS NULL"""
            ).fetchall():
                plot = {"id": int(plot_row["id"]), "polygon": json.loads(plot_row["polygon_json"])}
                try:
                    self._require_adjacent(con, plot)
                    available_plots.append(plot)
                except ValueError:
                    continue
            auto_mission_id = None
            bank = con.execute("SELECT * FROM operation_mission_bank").fetchall()
            if bank and available_plots:
                bank_mission = random.choice(bank)
                target_plot = random.choice(available_plots)
                created = con.execute(
                    """INSERT INTO map_missions
                       (plot_id,title,description,danger,threats,recommended_team,intel,rewards,
                        relocation_risk,created_by,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                    (target_plot["id"],bank_mission["title"],bank_mission["description"],
                     bank_mission["danger"],bank_mission["threats"],bank_mission["recommended_team"],
                     bank_mission["intel"],bank_mission["rewards"],"LOW",bank_mission["created_by"],now_iso()),
                )
                auto_mission_id = int(created.fetchone()[0])
            if auto_mission_id is None:
                active_missions = con.execute(
                    """SELECT m.id FROM map_missions m JOIN map_plots p ON p.id=m.plot_id
                       WHERE m.active=1 AND p.owner='NEUTRAL'"""
                ).fetchall()
                adjacent_missions = []
                for row in active_missions:
                    mission_plot = self._plot(con, con.execute(
                        "SELECT plot_id FROM map_missions WHERE id=?", (row["id"],)
                    ).fetchone()["plot_id"])
                    try:
                        self._require_adjacent(con, mission_plot)
                        adjacent_missions.append(row)
                    except ValueError:
                        continue
                if adjacent_missions:
                    auto_mission_id = int(random.choice(adjacent_missions)["id"])
            if auto_mission_id is not None:
                con.execute(
                    "UPDATE map_missions SET recon_count=recon_count+1,last_auto_recon_operation_id=? WHERE id=?",
                    (operation_id, auto_mission_id),
                )
                con.execute("UPDATE operations SET auto_mission_id=? WHERE id=?", (auto_mission_id, operation_id))
                con.execute(
                    "INSERT INTO operation_mission_reports(operation_id,mission_id,recon_type,discovered_by) VALUES(?,?,'SYSTEM',?)",
                    (operation_id, auto_mission_id, actor_id),
                )
            return operation_id

    def close_operation(self, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                "UPDATE operations SET status='CLOSED', closed_at=? "
                "WHERE status='ACTIVE' RETURNING id",
                (now_iso(),),
            )
            if not cursor.fetchone():
                raise ValueError("There is no active operation.")

    def point_balances(self):
        with self.db.connect() as con:
            return con.execute(
                """SELECT u.id, u.display_name, u.username, COALESCE(p.balance,0) AS balance
                   FROM users u LEFT JOIN operation_points p ON p.user_id=u.id
                   WHERE u.active=1 AND UPPER(u.role) NOT IN ('ADMIN','MOON')
                   ORDER BY u.display_name"""
            ).fetchall()

    def npc_point_balances(self):
        with self.db.connect() as con:
            return con.execute(
                """SELECT n.id, n.name, COALESCE(p.balance,0) AS balance
                   FROM operation_npcs n
                   LEFT JOIN operation_npc_points p ON p.npc_id=n.id
                   ORDER BY n.name"""
            ).fetchall()

    def set_npc_points(self, name, balance, actor_id):
        name = str(name).strip()
        try:
            balance = int(balance)
        except (TypeError, ValueError) as exc:
            raise ValueError("NPC base points must be a whole number.") from exc
        if not name:
            raise ValueError("NPC name is required.")
        if balance < 0:
            raise ValueError("NPC base-point balance cannot be negative.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            con.execute(
                """INSERT INTO operation_npcs(name,created_by,created_at)
                   VALUES(?,?,?) ON CONFLICT DO NOTHING""",
                (name, actor_id, now_iso()),
            )
            npc = con.execute(
                "SELECT id FROM operation_npcs WHERE LOWER(name)=LOWER(?)", (name,)
            ).fetchone()
            con.execute(
                """INSERT INTO operation_npc_points(npc_id,balance) VALUES(?,?)
                   ON CONFLICT(npc_id) DO UPDATE SET balance=excluded.balance""",
                (npc["id"], balance),
            )

    def settings(self):
        with self.db.connect() as con:
            return self._settings(con)

    def manual_adjacency(self, plot_id):
        with self.db.connect() as con:
            return {
                int(row["adjacent_plot_id"])
                for row in con.execute(
                    "SELECT adjacent_plot_id FROM operation_plot_adjacency WHERE plot_id=?",
                    (int(plot_id),),
                ).fetchall()
            }

    @staticmethod
    def _settings(con):
        return {
            row["key"]: int(row["value"])
            for row in con.execute("SELECT key,value FROM operation_settings").fetchall()
        }

    def save_settings(self, settings, actor_id):
        unknown = set(settings) - set(SETTING_LABELS)
        if unknown:
            raise ValueError("Unknown operation setting.")
        values = {}
        for key, value in settings.items():
            try:
                value = int(value)
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{SETTING_LABELS[key]} must be a whole number.") from exc
            maximum = 100 if key.startswith("relocation_") else 1000
            if value < 0 or value > maximum:
                raise ValueError(f"{SETTING_LABELS[key]} must be between 0 and {maximum}.")
            values[key] = value
        with self.db.connect() as con:
            self._admin(con, actor_id)
            for key, value in values.items():
                con.execute(
                    """INSERT INTO operation_settings(key,value) VALUES(?,?)
                       ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                    (key, value),
                )

    def _plot(self, con, plot_id):
        row = con.execute("SELECT * FROM map_plots WHERE id=?", (int(plot_id),)).fetchone()
        if not row:
            raise ValueError("Plot not found.")
        plot = dict(row)
        plot["polygon"] = json.loads(plot.pop("polygon_json"))
        return plot

    def _require_adjacent(self, con, plot):
        lsh_plots = con.execute(
            "SELECT id, polygon_json FROM map_plots WHERE owner='LSH' AND id<>?",
            (plot["id"],),
        ).fetchall()
        manual_ids = {
            int(row["adjacent_plot_id"])
            for row in con.execute(
                "SELECT adjacent_plot_id FROM operation_plot_adjacency WHERE plot_id=?",
                (plot["id"],),
            ).fetchall()
        }
        if any(int(row["id"]) in manual_ids for row in lsh_plots):
            return
        if not any(
            plots_are_adjacent(plot["polygon"], json.loads(row["polygon_json"]))
            for row in lsh_plots
        ):
            raise ValueError("Recon and territory actions are limited to plots next to LSH territory.")

    def _require_participant(self, con, user_id):
        operation = con.execute(
            "SELECT id FROM operations WHERE status='ACTIVE'"
        ).fetchone()
        if not operation:
            raise ValueError("An administrator must start an operation first.")
        attendee = con.execute(
            """SELECT 1 FROM operation_attendees
               WHERE operation_id=? AND user_id=?""",
            (operation["id"], int(user_id)),
        ).fetchone()
        if not attendee:
            raise PermissionError("Only players marked present for the active operation may act.")
        return int(operation["id"])

    def _require_npc_participant(self, con, actor_id, npc_id):
        self._admin(con, actor_id)
        operation = con.execute(
            "SELECT id FROM operations WHERE status='ACTIVE'"
        ).fetchone()
        if not operation:
            raise ValueError("An administrator must start an operation first.")
        npc = con.execute(
            """SELECT n.id,n.name,p.balance FROM operation_npcs n
               JOIN operation_npc_points p ON p.npc_id=n.id WHERE n.id=?""",
            (int(npc_id),),
        ).fetchone()
        if not npc:
            raise ValueError("Choose an NPC with an assigned base-point balance.")
        return int(operation["id"]), npc

    def _spend_and_record(self, con, operation_id, user_id, plot_id, action, cost, details, mission_id=None):
        cursor = con.execute(
            """UPDATE operation_points SET balance=balance-?
               WHERE user_id=? AND balance>=? RETURNING balance""",
            (cost, int(user_id), cost),
        )
        if not cursor.fetchone():
            raise ValueError(
                f"{action.replace('_', ' ').title()} costs {cost} base point(s); "
                "your balance is too low."
            )
        con.execute(
            """INSERT INTO operation_actions
               (operation_id,user_id,plot_id,mission_id,action,points_spent,details,created_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (
                operation_id, int(user_id), int(plot_id), mission_id,
                action, cost, details, now_iso(),
            ),
        )

    def _spend_npc_and_record(
        self, con, operation_id, actor_id, npc, plot_id, action, cost, details, mission_id=None,
    ):
        cursor = con.execute(
            """UPDATE operation_npc_points SET balance=balance-?
               WHERE npc_id=? AND balance>=? RETURNING balance""",
            (cost, int(npc["id"]), cost),
        )
        if not cursor.fetchone():
            raise ValueError(
                f"{action.replace('_', ' ').title()} costs {cost} base point(s); "
                f"{npc['name']}'s balance is too low."
            )
        con.execute(
            """INSERT INTO operation_actions
               (operation_id,user_id,plot_id,mission_id,action,points_spent,details,created_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (
                operation_id, int(actor_id), int(plot_id), mission_id, action,
                cost, f"acting_npc={npc['name']}; {details}", now_iso(),
            ),
        )

    def recon(self, plot_id, user_id, manual=False, npc_id=None):
        action = "MANUAL_RECON" if manual else "AUTO_RECON"
        cost_key = "manual_recon_cost" if manual else "auto_recon_cost"
        with self.db.connect() as con:
            npc = None
            if npc_id is None:
                operation_id = self._require_participant(con, user_id)
            else:
                operation_id, npc = self._require_npc_participant(con, user_id, npc_id)
            plot = self._plot(con, plot_id)
            self._require_adjacent(con, plot)
            mission = con.execute(
                "SELECT * FROM map_missions WHERE plot_id=? AND active=1",
                (plot["id"],),
            ).fetchone()
            faction = plot["owner"] if plot["owner"] in ("ENEMY", "GOVERNMENT") else None
            if not faction and con.execute(
                """SELECT 1 FROM government_interventions
                   WHERE operation_id=? AND plot_id=?""",
                (operation_id, plot["id"]),
            ).fetchone():
                faction = "GOVERNMENT"
            if not mission and (not manual or not faction):
                raise ValueError("No active mission is registered on this plot; recon cannot proceed.")
            settings = self._settings(con)
            if mission:
                update = con.execute(
                    """UPDATE map_missions SET recon_count=recon_count+1
                       WHERE id=? AND active=1 RETURNING recon_count""",
                    (mission["id"],),
                ).fetchone()
                if not update:
                    raise ValueError("This mission was relocated or reconned by another player.")
            recon_type = "MANUAL" if manual else "AUTO"
            details = (
                f"mission={mission['title'] if mission else 'NONE'}; "
                f"manual={int(manual)}; detected_faction={faction or 'NONE'}"
            )
            cost = settings[cost_key]
            if npc:
                self._spend_npc_and_record(
                    con, operation_id, user_id, npc, plot["id"], action, cost, details,
                    mission_id=mission["id"] if mission else None,
                )
            else:
                self._spend_and_record(
                    con, operation_id, user_id, plot["id"], action, cost, details,
                    mission_id=mission["id"] if mission else None,
                )
            if mission:
                con.execute(
                    """INSERT INTO map_mission_intel
                       (mission_id,discovered_operation_id,visible_from_operation_id,recon_type,discovered_by)
                       VALUES(?,?,?,?,?)
                       ON CONFLICT(mission_id,discovered_operation_id) DO UPDATE SET
                           visible_from_operation_id=excluded.visible_from_operation_id,
                           recon_type=CASE WHEN excluded.recon_type='MANUAL'
                                           THEN 'MANUAL' ELSE map_mission_intel.recon_type END,
                           discovered_by=excluded.discovered_by""",
                    (mission["id"], operation_id, operation_id, recon_type, int(user_id)),
                )
            if manual and faction:
                con.execute(
                    """INSERT INTO map_plot_intel
                       (plot_id,owner_at_recon,discovered_by,operation_id,discovered_at,
                        visible_from_operation_id)
                       VALUES(?,?,?,?,?,?)
                       ON CONFLICT(plot_id) DO UPDATE SET
                           owner_at_recon=excluded.owner_at_recon,
                           discovered_by=excluded.discovered_by,
                           operation_id=excluded.operation_id,
                           discovered_at=excluded.discovered_at,
                           visible_from_operation_id=excluded.visible_from_operation_id""",
                    (plot["id"], faction, int(user_id), operation_id, now_iso(), operation_id),
                )
            return {"queued": True, "cost": cost}

    def perform_territory_action(self, plot_id, user_id, action, success, npc_id=None):
        action = str(action).upper()
        if action not in ("CONQUER", "DEFEND"):
            raise ValueError("Unknown territory action.")
        with self.db.connect() as con:
            npc = None
            if npc_id is None:
                operation_id = self._require_participant(con, user_id)
            else:
                operation_id, npc = self._require_npc_participant(con, user_id, npc_id)
            plot = self._plot(con, plot_id)
            if action == "CONQUER" and plot["owner"] == "LSH":
                raise ValueError("This plot is already controlled by LSH.")
            mission = None
            if action == "CONQUER":
                mission = con.execute(
                    """SELECT id,title,completed_at FROM map_missions
                       WHERE plot_id=? AND active=1 ORDER BY id DESC LIMIT 1""",
                    (plot["id"],),
                ).fetchone()
                if not mission:
                    raise ValueError("A plot can only be conquered after completing its mission.")
                if not mission["completed_at"]:
                    raise ValueError("Complete the reconned mission before conquering this plot.")
            if action == "DEFEND":
                if plot["owner"] != "LSH":
                    raise ValueError("Only an LSH-controlled plot can be defended.")
                threats = con.execute(
                    """SELECT polygon_json FROM map_plots WHERE owner IN ('ENEMY','GOVERNMENT')
                       UNION ALL
                       SELECT p.polygon_json FROM government_interventions g
                       JOIN map_plots p ON p.id=g.plot_id
                       WHERE g.operation_id=?""",
                    (operation_id,),
                ).fetchall()
                manual_threat_ids = {
                    int(row["adjacent_plot_id"])
                    for row in con.execute(
                        "SELECT adjacent_plot_id FROM operation_plot_adjacency WHERE plot_id=?",
                        (plot["id"],),
                    ).fetchall()
                }
                threat_ids = {
                    int(row["id"]) for row in con.execute(
                        """SELECT id FROM map_plots WHERE owner IN ('ENEMY','GOVERNMENT')
                           UNION SELECT p.id FROM government_interventions g
                           JOIN map_plots p ON p.id=g.plot_id WHERE g.operation_id=?""",
                        (operation_id,),
                    ).fetchall()
                }
                if not (manual_threat_ids & threat_ids) and not any(
                    plots_are_adjacent(plot["polygon"], json.loads(row["polygon_json"]))
                    for row in threats
                ):
                    raise ValueError("There is no adjacent Enemy or Government plot to defend against.")
            else:
                self._require_adjacent(con, plot)
            settings = self._settings(con)
            cost = settings["conquer_cost" if action == "CONQUER" else "defend_cost"]
            details = f"result={'SUCCESS' if success else 'FAILED'}; owner_before={plot['owner']}"
            if npc:
                self._spend_npc_and_record(
                    con, operation_id, user_id, npc, plot["id"], action, cost, details,
                )
            else:
                self._spend_and_record(
                    con, operation_id, user_id, plot["id"], action, cost, details,
                )
            if action == "CONQUER" and success:
                territory_name = mission["title"] if mission else plot["name"]
                duplicate = con.execute(
                    "SELECT 1 FROM map_plots WHERE LOWER(name)=LOWER(?) AND id<>?",
                    (territory_name, plot["id"]),
                ).fetchone()
                if duplicate:
                    territory_name = f"{territory_name} ({plot['id']})"
                changed = con.execute(
                    """UPDATE map_plots SET owner='LSH', name=?, updated_at=?
                       WHERE id=? AND owner=? RETURNING id""",
                    (territory_name, now_iso(), plot["id"], plot["owner"]),
                )
                if not changed.fetchone():
                    raise ValueError("Plot ownership changed before the conquest was recorded.")
                con.execute("DELETE FROM map_plot_intel WHERE plot_id=?", (plot["id"],))
            return {"success": bool(success), "cost": cost, "owner": "LSH" if action == "CONQUER" and success else plot["owner"]}

    def complete_mission(self, plot_id, user_id, success, npc_id=None):
        with self.db.connect() as con:
            if npc_id is None:
                operation_id = self._require_participant(con, user_id)
                npc = None
            else:
                operation_id, npc = self._require_npc_participant(con, user_id, npc_id)
            mission = con.execute(
                """SELECT id,completed_at FROM map_missions
                   WHERE plot_id=? AND active=1 ORDER BY id DESC LIMIT 1""",
                (int(plot_id),),
            ).fetchone()
            if not mission:
                raise ValueError("There is no active mission on this plot.")
            recon = con.execute(
                """SELECT 1 FROM operation_mission_reports
                   WHERE mission_id=? AND operation_id<=? AND recon_type='SYSTEM'
                   UNION ALL
                   SELECT 1 FROM map_mission_intel
                   WHERE mission_id=? AND (
                       discovered_operation_id=? OR visible_from_operation_id<=?)
                   LIMIT 1""",
                (mission["id"], operation_id, mission["id"], operation_id, operation_id),
            ).fetchone()
            if not recon:
                raise ValueError("Recon the mission and wait for its report before completion.")
            if mission["completed_at"]:
                raise ValueError("This mission has already been completed.")
            if success:
                cursor = con.execute(
                    """UPDATE map_missions SET completed_at=?,completed_by=?
                       WHERE id=? AND completed_at IS NULL RETURNING id""",
                    (now_iso(), int(user_id), mission["id"]),
                )
                if not cursor.fetchone():
                    raise ValueError("This mission was completed by another participant.")
            details = f"result={'SUCCESS' if success else 'FAILED'}"
            if npc:
                details = f"acting_npc={npc['name']}; {details}"
            con.execute(
                """INSERT INTO operation_actions
                   (operation_id,user_id,plot_id,mission_id,action,points_spent,details,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (operation_id, int(user_id), int(plot_id), mission["id"],
                 "COMPLETE_MISSION", 0, details, now_iso()),
            )
            return {"success": bool(success), "mission_id": int(mission["id"])}

    def extract_plot(self, plot_id, user_id, npc_id=None):
        with self.db.connect() as con:
            if npc_id is None:
                operation_id = self._require_participant(con, user_id)
                npc = None
            else:
                operation_id, npc = self._require_npc_participant(con, user_id, npc_id)
            plot = self._plot(con, plot_id)
            if plot["owner"] != "LSH":
                raise ValueError("A plot must be conquered by LSH before it can be extracted.")
            mission = con.execute(
                """SELECT id,completed_at,extracted_at FROM map_missions
                   WHERE plot_id=? ORDER BY id DESC LIMIT 1""",
                (int(plot_id),),
            ).fetchone()
            if not mission or not mission["completed_at"]:
                raise ValueError("Complete the plot's mission before extraction.")
            if mission["extracted_at"]:
                raise ValueError("This plot has already been extracted.")
            cost = self._settings(con)["extraction_cost"]
            if npc:
                self._spend_npc_and_record(
                    con, operation_id, user_id, npc, plot["id"], "EXTRACT", cost,
                    "result=SUCCESS", mission_id=mission["id"],
                )
            else:
                self._spend_and_record(
                    con, operation_id, user_id, plot["id"], "EXTRACT", cost,
                    "result=SUCCESS", mission_id=mission["id"],
                )
            cursor = con.execute(
                """UPDATE map_missions SET extracted_at=?,extracted_by=?
                   WHERE id=? AND extracted_at IS NULL RETURNING id""",
                (now_iso(), int(user_id), mission["id"]),
            )
            if not cursor.fetchone():
                raise ValueError("This plot was extracted by another participant.")
            return {"success": True, "cost": cost, "mission_id": int(mission["id"])}

    def government_intervention(self, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            operation = con.execute(
                "SELECT id FROM operations WHERE status='ACTIVE'"
            ).fetchone()
            if not operation:
                raise ValueError("Start an operation before relocating Government interventions.")
            return [
                dict(row) for row in con.execute(
                    """SELECT p.id,p.name FROM government_interventions g
                       JOIN map_plots p ON p.id=g.plot_id
                       WHERE g.operation_id=? ORDER BY p.id""",
                    (operation["id"],),
                ).fetchall()
            ]

    def action_history(self, limit=50):
        with self.db.connect() as con:
            return con.execute(
                """SELECT a.*, u.display_name, p.name AS plot_name
                   FROM operation_actions a
                   JOIN users u ON u.id=a.user_id
                   LEFT JOIN map_plots p ON p.id=a.plot_id
                   ORDER BY a.id DESC LIMIT ?""",
                (int(limit),),
            ).fetchall()

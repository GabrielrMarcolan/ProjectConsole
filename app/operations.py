"""Shared campaign-map and tabletop operation rules."""
from __future__ import annotations

import json
import math
import random
import re
import time
from datetime import datetime, timezone, timedelta

if __package__:
    from . import systems
    from .arsenal_icons import icon_for
    from .map_rules import MANUAL_RECON_REASONS, map_actions_for
    from .map_rules import announce_capture as _post_capture
    from .database import is_admin_role
    from .battle import BattleService
    from .research import advance_research
else:
    import systems
    from arsenal_icons import icon_for
    from map_rules import MANUAL_RECON_REASONS, map_actions_for
    from map_rules import announce_capture as _post_capture
    from database import is_admin_role
    from battle import BattleService
    from research import advance_research

MAP_WIDTH = 1374
_ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V"}
REACTIONS = ("👍", "❤️", "😂", "😮", "😢", "🔥", "🎲", "💀")
MAX_ATTACHMENTS = 4
# Profile pictures: a small square PNG / JPEG (the app sends 160x160).
AVATAR_MAX_BYTES = 200 * 1024
AVATAR_HISTORY = 12          # previous profile pictures kept per person (10.17)
AVATAR_FORMATS = ((b"\x89PNG\r\n\x1a\n", "PNG"), (b"\xff\xd8\xff", "JPEG"))
MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024
MAX_MAP_IMAGE_BYTES = 8 * 1024 * 1024   # 11.0.0: the GM's operations map image
PNG_MAGIC = AVATAR_FORMATS[0][0]
MAP_HEIGHT = 831
OWNERS = ("NEUTRAL", "LSH", "ENEMY", "GOVERNMENT")
RISKS = ("LOW", "MEDIUM", "HIGH", "EXTREME")
ENEMY_CATEGORIES = ("ARMED", "VEHICLE", "SUPERHUMAN", "OTHER")   # the enemy register's categories
NPC_POINTS_MAX = 1_000_000          # the PC NPC POINTS dialog's highest balance
# Uniform answers for a map / bank target that is gone (the PC and the phone routes).
PLOT_GONE = "That territory is no longer on the map."
MISSION_GONE = "That mission is no longer in the bank."
# The mission bank's fields (save_bank_mission): name -> value a new entry starts with.
BANK_FIELDS = {
    "title": "", "description": "", "danger": "LOW", "threats": "", "recommended_team": "", "intel": "",
    "rewards": "", "relocation_risk": "LOW", "inferential_report": "", "image_url": "", "thumbnail_url": "",
    "enemy_ids": (), "enemy_quantities": None,
}
SETTING_LABELS = {
    "auto_recon_cost": "Auto recon base-point cost (fixed at 0 BP)",
    "manual_recon_cost": "Manual recon base-point cost (fixed at 1 BP)",
    "defend_cost": "Defend base-point cost",
    "conquer_cost": "Conquer base-point cost",
    "extraction_cost": "Extraction base-point cost",
    "relocation_low_chance": "Relocation chance at LOW risk (%)",
    "relocation_medium_chance": "Relocation chance at MEDIUM risk (%)",
    "relocation_high_chance": "Relocation chance at HIGH risk (%)",
    "relocation_extreme_chance": "Relocation chance at EXTREME risk (%)",
    "government_interventions_per_operation": "Government interventions each operation",
    "fv_regen_per_turn": "Battle: FV regained each own turn, 1d2 + NÚCLEO/2 (1 = on, 0 = off)",
    "attribute_max": "Fichas: highest value of every attribute (1 to 20)",
}


def setting_range(key):
    """(lowest, highest) a campaign setting may be."""
    if key.startswith("relocation_"):
        return 0, 100
    if key == "fv_regen_per_turn":
        return 0, 1
    if key == "attribute_max":
        return 1, 20
    return 0, 1000
RISK_CHANCE_KEYS = {
    "LOW": "relocation_low_chance",
    "MEDIUM": "relocation_medium_chance",
    "HIGH": "relocation_high_chance",
    "EXTREME": "relocation_extreme_chance",
}


def _check_length(text, limit, what):
    """Names show up in every member's lists, headers and Discord posts: a
    pasted wall of text used to be accepted as a group / squad / plot name."""
    if len(text) > limit:
        raise ValueError(f"{what} can have at most {limit} characters.")


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


MAX_REWARD = 1_000_000


def parse_economy_rewards(value):
    """Parse optional mechanical rewards like RESOURCES=12;DATA=4.

    Empty/descriptive reward text remains narrative-only. If a reward begins
    with a currency key, malformed or negative values are rejected.
    """
    text = str(value or "").strip()
    if not text or not re.match(r"(?i)^(RESOURCES|DATA)\s*=", text):
        return {}
    rewards = {}
    for part in text.split(";"):
        match = re.fullmatch(r"\s*(RESOURCES|DATA)\s*=\s*(\d+)\s*", part, flags=re.IGNORECASE)
        if not match:
            raise ValueError("Structured rewards must use RESOURCES=amount;DATA=amount (whole non-negative numbers).")
        key, amount = match.group(1).upper(), int(match.group(2))
        if amount > MAX_REWARD:
            # A typo like DATA=5000000000 used to save fine and then make the
            # mission impossible to complete (the balance can't hold it).
            raise ValueError(f"A reward can be at most {MAX_REWARD:,} {key}.")
        if key in rewards:
            raise ValueError(f"Duplicate {key} reward.")
        rewards[key] = amount
    return rewards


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


def stored_polygon(text):
    """A plot's stored polygon_json, or [] when it can't be read (not JSON,
    wrong shape): one broken plot must not take the map down for everyone."""
    try:
        points = json.loads(text) if isinstance(text, str) else text
        normalize_polygon(points)
    except (TypeError, ValueError):
        return []
    return [list(point) for point in points]


def plots_are_adjacent(first, second, tolerance=7):
    """Treat plots sharing or nearly sharing a drawn boundary as neighbors.
    A plot whose boundary can't be read is nobody's neighbor."""
    try:
        a = normalize_polygon(first)
        b = normalize_polygon(second)
    except (TypeError, ValueError):
        return False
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
    # START OPERATION refuses when no mission could be placed. Old test
    # fixtures start operations on bare maps and switch this off.
    require_mission = True

    def __init__(self, database):
        self.db = database

    @staticmethod
    def _add_conversation_member(con, conversation_id, user_id):
        joined_at = now_iso()
        con.execute(
            "INSERT INTO conversation_members(conversation_id,user_id,joined_at) VALUES(?,?,?)",
            (int(conversation_id), int(user_id), joined_at),
        )
        last_message_id = con.execute(
            "SELECT COALESCE(MAX(id),0) FROM user_messages WHERE conversation_id=?",
            (int(conversation_id),),
        ).fetchone()[0]
        con.execute(
            """INSERT INTO conversation_read_state(
                   conversation_id,user_id,last_read_message_id,updated_at)
               VALUES(?,?,?,?)
               ON CONFLICT(conversation_id,user_id) DO UPDATE SET
                   last_read_message_id=excluded.last_read_message_id,
                   updated_at=excluded.updated_at""",
            (int(conversation_id), int(user_id), int(last_message_id), joined_at),
        )

    @staticmethod
    def _admin(con, actor_id):
        actor = con.execute(
            "SELECT id, role, active FROM users WHERE id=?", (actor_id,)
        ).fetchone()
        if not actor or not actor["active"] or not is_admin_role(actor["role"]):
            raise PermissionError("Administrator privileges are required.")
        return actor

    # ------------------------------------------------------------------
    # Persistent Resources/Data economy, configurable Arsenal, notifications
    # ------------------------------------------------------------------
    CREDIT_GRADES = ("RECRUTA", "AGENTE", "AGENTE ESPECIAL", "AGENTE CHEFE", "ESPECIALISTA", "SUPERINTENDENTE")

    def economy_balances(self, viewer_id=None):
        with self.db.connect() as con:
            if viewer_id is None:
                return con.execute(
                    """SELECT u.id,u.username,u.display_name,u.credit_grade,
                              COALESCE(e.resources_balance,0) AS resources_balance,
                              COALESCE(e.data_balance,0) AS data_balance
                       FROM users u LEFT JOIN user_economy e ON e.user_id=u.id
                       WHERE u.active=1 ORDER BY lower(u.display_name)"""
                ).fetchall()
            row = con.execute(
                """SELECT u.id,u.username,u.display_name,u.credit_grade,
                          COALESCE(e.resources_balance,0) AS resources_balance,
                          COALESCE(e.data_balance,0) AS data_balance
                   FROM users u LEFT JOIN user_economy e ON e.user_id=u.id WHERE u.id=?""",
                (int(viewer_id),),
            ).fetchone()
            return row

    def adjust_economy(self, user_id, currency, amount, reason, actor_id):
        currency = str(currency).upper()
        amount = int(amount)
        reason = str(reason).strip()
        if currency not in ("RESOURCES", "DATA"):
            raise ValueError("Currency must be RESOURCES or DATA.")
        if amount == 0 or not reason or len(reason) > 500:
            raise ValueError("Enter a non-zero amount and a short reason.")
        if abs(amount) > MAX_REWARD:
            # (1,000,000,000 twice overflowed the balance column on the live
            # database: a raw "integer out of range" error.)
            raise ValueError(f"Adjust at most {MAX_REWARD:,} at a time.")
        column = "resources_balance" if currency == "RESOURCES" else "data_balance"
        with self.db.connect() as con:
            self._admin(con, actor_id)
            target = con.execute("SELECT id FROM users WHERE id=? AND active=1", (int(user_id),)).fetchone()
            if not target:
                raise ValueError("The selected operator is not active.")
            con.execute(
                "INSERT INTO user_economy(user_id,updated_at) VALUES(?,?) ON CONFLICT(user_id) DO NOTHING",
                (int(user_id), now_iso()),
            )
            cursor = con.execute(
                f"UPDATE user_economy SET {column}={column}+?,updated_at=? WHERE user_id=? AND {column}+?>=0 RETURNING {column}",
                (amount, now_iso(), int(user_id), amount),
            )
            updated = cursor.fetchone()
            if not updated:
                raise ValueError("That adjustment would make the balance negative.")
            con.execute(
                "INSERT INTO economy_ledger(user_id,currency,amount,reason,actor_id,created_at) VALUES(?,?,?,?,?,?)",
                (int(user_id), currency, amount, reason, int(actor_id), now_iso()),
            )
            con.execute(
                "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                (int(user_id), f"{currency.title()} balance updated", f"{amount:+d} — {reason}", "ECONOMY", now_iso()),
            )
            return int(updated[0])

    def economy_history(self, user_id, limit=50):
        with self.db.connect() as con:
            return con.execute(
                "SELECT id,currency,amount,reason,created_at FROM economy_ledger WHERE user_id=? ORDER BY id DESC LIMIT ?",
                (int(user_id), max(1, min(int(limit), 200))),
            ).fetchall()

    ARSENAL_CATEGORIES = ("UTILIDADES", "COMBATE", "CONTROLE")

    def arsenal_items(self, include_inactive=False):
        with self.db.connect() as con:
            where = "" if include_inactive else "WHERE a.active=1"
            # 10.24: with its catalog item (what it does: attack, bonuses, slot).
            return con.execute(
                f"""SELECT a.*, t.kind AS item_kind, t.slot AS item_slot, t.spec_json AS item_spec
                    FROM arsenal_items a LEFT JOIN item_types t ON t.id=a.item_type_id {where}
                    ORDER BY CASE a.category WHEN 'UTILIDADES' THEN 1 WHEN 'COMBATE' THEN 2
                             WHEN 'CONTROLE' THEN 3 ELSE 4 END, a.tier, a.name"""
            ).fetchall()

    def save_arsenal_item(self, name, description, tier, required_grade, active,
                          resource_cost, data_cost, max_per_user, actor_id, item_id=None,
                          category=None, icon=None, durability_ops=None, uses=None, item_type_id=False):
        """``durability_ops``: operations the item lasts once acquired
        (0 = forever; None keeps the item's current value). 10.23: ``uses``
        (uses of each copy in the INVENTÁRIO; 0 = no limit) and
        ``item_type_id`` (the catalog item it is in the INVENTÁRIO: its attack
        and bonuses; None = made for it; False = keep) — None keeps both."""
        name, description = str(name).strip(), str(description).strip()
        icon = str(icon or "").strip().lower()[:20]
        category = str(category or "UTILIDADES").strip().upper()
        if category not in self.ARSENAL_CATEGORIES:
            raise ValueError("Category must be UTILIDADES, COMBATE or CONTROLE.")
        tier, resource_cost, data_cost, max_per_user = map(int, (tier, resource_cost, data_cost, max_per_user))
        required_grade = str(required_grade).upper().strip()
        if not name or len(name) > 100 or len(description) > 2000:
            raise ValueError("Enter an item name (max 100 characters) and description (max 2000).")
        if not 1 <= tier <= 5:
            raise ValueError("Choose a tier from I–V.")
        required_grade = self.arsenal_tier_grade_requirements()[tier]
        if min(resource_cost, data_cost) < 0 or max_per_user < 1:
            raise ValueError("Costs cannot be negative and per-user limit must be at least 1.")
        if durability_ops is not None:
            durability_ops = int(durability_ops)
            if not 0 <= durability_ops <= 99:
                raise ValueError("Durability must be 0 (forever) to 99 operations.")
        if uses is not None:
            uses = int(uses)
            if not 0 <= uses <= 99:
                raise ValueError("Uses must be 0 (no limit) to 99.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            if item_type_id not in (False, None) and not con.execute(
                    "SELECT 1 FROM item_types WHERE id=?", (int(item_type_id),)).fetchone():
                raise ValueError("That catalog item is gone: pick another (or none).")
            before = con.execute("SELECT item_type_id FROM arsenal_items WHERE id=?",
                                 (int(item_id),)).fetchone() if item_id else None
            old_type = before["item_type_id"] if before else None
            new_id = self._save_arsenal_row(con, item_id, name, description, tier, required_grade, active,
                                            resource_cost, data_cost, max_per_user, actor_id, category, icon,
                                            durability_ops)
            if uses is not None:
                con.execute("UPDATE arsenal_items SET uses=? WHERE id=?", (uses, new_id))
            if item_type_id is not False:
                con.execute("UPDATE arsenal_items SET item_type_id=? WHERE id=?",
                            (int(item_type_id) if item_type_id is not None else None, new_id))
            # 10.23.1: every ARSENAL item is a catalog item too (made / kept in line).
            row = con.execute("SELECT * FROM arsenal_items WHERE id=?", (int(new_id),)).fetchone()
            linked = _sync_catalog(con, dict(row), strict=True)
            if old_type and int(old_type) != int(linked["id"]):
                _resync(con, old_type)                    # (the one it shared that catalog item with)
            return new_id

    def _save_arsenal_row(self, con, item_id, name, description, tier, required_grade, active, resource_cost,
                          data_cost, max_per_user, actor_id, category, icon, durability_ops):
        if True:
            if item_id and not con.execute("SELECT 1 FROM arsenal_items WHERE id=?", (int(item_id),)).fetchone():
                # (deleted meanwhile, e.g. from another GM window: it used to crash on the save)
                raise ValueError("That arsenal item was deleted meanwhile: REFRESH and make it again.")
            if item_id:
                duplicate = con.execute(
                    "SELECT 1 FROM arsenal_items WHERE LOWER(name)=LOWER(?) AND id<>?",
                    (name, int(item_id)),
                ).fetchone()
                if duplicate:
                    raise ValueError(f'An arsenal item named "{name}" already exists.')
                con.execute(
                    "UPDATE arsenal_items SET name=?,description=?,tier=?,required_grade=?,active=?,resource_cost=?,data_cost=?,max_per_user=?,category=?,icon=? WHERE id=?",
                    (name, description, tier, required_grade, int(bool(active)), resource_cost, data_cost, max_per_user, category, icon, int(item_id)),
                )
                if durability_ops is not None:
                    con.execute("UPDATE arsenal_items SET durability_ops=? WHERE id=?", (durability_ops, int(item_id)))
                    # Forever now = bought copies stop wearing out; a new limit
                    # starts counting for copies that had none (10.24: in the
                    # fichas and the STORAGES).
                    _inv("_follow_duration")(con, int(item_id), durability_ops)
                return int(item_id)
            if con.execute(
                "SELECT 1 FROM arsenal_items WHERE LOWER(name)=LOWER(?)", (name,)
            ).fetchone():
                raise ValueError(f'An arsenal item named "{name}" already exists.')
            cur = con.execute(
                "INSERT INTO arsenal_items(name,description,tier,required_grade,active,resource_cost,data_cost,max_per_user,created_by,category,icon,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
                (name, description, tier, required_grade, int(bool(active)), resource_cost, data_cost, max_per_user, int(actor_id), category, icon, now_iso()),
            )
            new_id = int(cur.fetchone()[0])
            if durability_ops:
                con.execute("UPDATE arsenal_items SET durability_ops=? WHERE id=?", (durability_ops, new_id))
            if active:
                # "What's new": every player hears about a new arsenal item.
                for row in con.execute("SELECT id, role FROM users WHERE active=1").fetchall():
                    if is_admin_role(row["role"]):
                        continue
                    con.execute(
                        "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                        (int(row["id"]), f"NEW IN THE ARSENAL: {name}"[:180],
                         f"{category} // tier {tier}. {description}"[:1000], "ARSENAL", now_iso()),
                    )
            return new_id

    def delete_arsenal_item(self, item_id, actor_id):
        item_id = int(item_id)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            item = con.execute(
                "SELECT id,name FROM arsenal_items WHERE id=?", (item_id,)
            ).fetchone()
            if not item:
                raise ValueError("Arsenal item not found.")
            preset_count = con.execute(
                "SELECT COUNT(*) FROM user_loadout_presets WHERE item_id=?",
                (item_id,),
            ).fetchone()[0]
            if preset_count:
                raise ValueError(
                    "This item is in saved standard loadouts. "
                    "Deactivate it instead to preserve those records."
                )
            # 10.24: carts drop it; bought copies stay (as ordinary items of the catalog).
            con.execute("DELETE FROM user_loadout WHERE item_id=?", (item_id,))
            for table in ("sheet_items", "storage_items"):
                con.execute(f"UPDATE {table} SET arsenal_item_id=NULL WHERE arsenal_item_id=?", (item_id,))
            linked = con.execute("SELECT item_type_id FROM arsenal_items WHERE id=?", (item_id,)).fetchone()
            con.execute("DELETE FROM arsenal_items WHERE id=?", (item_id,))
            # 10.23.1: its catalog item goes too, unless a ficha has it or another arsenal item uses it.
            type_id = linked["item_type_id"] if linked else None
            still_used = type_id and any(
                con.execute(f"SELECT 1 FROM {table} WHERE item_type_id=? LIMIT 1", (int(type_id),)).fetchone()
                for table in ("sheet_items", "storage_items", "arsenal_items"))
            if type_id and not still_used:
                con.execute("DELETE FROM item_types WHERE id=?", (int(type_id),))
            elif type_id:
                _resync(con, type_id)

    def arsenal_tier_limits(self):
        with self.db.connect() as con:
            return con.execute("SELECT tier,max_items FROM arsenal_tier_limits ORDER BY tier").fetchall()

    def arsenal_grade_tier_limits(self):
        with self.db.connect() as con:
            return con.execute(
                "SELECT credit_grade,tier,max_items FROM arsenal_grade_tier_limits ORDER BY CASE credit_grade "
                "WHEN 'RECRUTA' THEN 1 WHEN 'AGENTE' THEN 2 WHEN 'AGENTE ESPECIAL' THEN 3 "
                "WHEN 'AGENTE CHEFE' THEN 4 WHEN 'ESPECIALISTA' THEN 5 WHEN 'SUPERINTENDENTE' THEN 6 ELSE 99 END,tier"
            ).fetchall()

    def _grade_index(self, grade):
        grade = str(grade or "").upper()
        return self.CREDIT_GRADES.index(grade) if grade in self.CREDIT_GRADES else 0

    def required_grade_for(self, item, tier_requirements):
        """The grade an operator needs: the stricter of the item's own grade
        and its tier's grade (the item card shows this same value)."""
        tier_grade = tier_requirements.get(int(item["tier"] or 1), "RECRUTA")
        own_grade = str(item["required_grade"] or "RECRUTA").upper()
        return max((tier_grade, own_grade), key=self._grade_index)

    def arsenal_tier_grade_requirements(self):
        defaults = {1: "RECRUTA", 2: "AGENTE", 3: "AGENTE ESPECIAL", 4: "AGENTE CHEFE", 5: "ESPECIALISTA"}
        with self.db.connect() as con:
            rows = con.execute("SELECT tier,required_grade FROM arsenal_tier_grade_requirements ORDER BY tier").fetchall()
        saved = {int(row["tier"]): str(row["required_grade"]) for row in rows}
        return {tier: saved.get(tier, grade) for tier, grade in defaults.items()}

    def set_arsenal_tier_grade_requirement(self, tier, required_grade, actor_id):
        tier, required_grade = int(tier), str(required_grade).upper().strip()
        if tier not in range(1, 6) or required_grade not in self.CREDIT_GRADES:
            raise ValueError("Choose a valid tier and credit grade.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            con.execute("""INSERT INTO arsenal_tier_grade_requirements(tier,required_grade,updated_by,updated_at)
                VALUES(?,?,?,?) ON CONFLICT(tier) DO UPDATE SET required_grade=excluded.required_grade,
                updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
                (tier, required_grade, int(actor_id), now_iso()))
            con.execute("UPDATE arsenal_items SET required_grade=? WHERE tier=?", (required_grade, tier))

    def set_arsenal_grade_tier_limit(self, credit_grade, tier, max_items, actor_id):
        """How many items of ``tier`` a grade may hold at once; ``None`` =
        no limit."""
        credit_grade, tier = str(credit_grade).upper().strip(), int(tier)
        max_items = None if max_items is None or int(max_items) < 0 else int(max_items)
        if credit_grade not in self.CREDIT_GRADES or tier not in range(1, 6) or (
                max_items is not None and max_items > 50):
            raise ValueError("Choose a valid credit grade, Tier I–V, and limit from 0–50.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            if max_items is None:
                con.execute("DELETE FROM arsenal_grade_tier_limits WHERE credit_grade=? AND tier=?",
                            (credit_grade, tier))
                return
            con.execute(
                "INSERT INTO arsenal_grade_tier_limits(credit_grade,tier,max_items,updated_by,updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(credit_grade,tier) DO UPDATE SET max_items=excluded.max_items,updated_by=excluded.updated_by,updated_at=excluded.updated_at",
                (credit_grade, tier, max_items, int(actor_id), now_iso()),
            )

    @staticmethod
    def _grade_caps(con, grade):
        return {
            int(row["tier"]): int(row["max_items"]) for row in con.execute(
                "SELECT tier,max_items FROM arsenal_grade_tier_limits WHERE credit_grade=?",
                (str(grade or "").upper(),),
            ).fetchall()
        }

    @staticmethod
    def _tier_usage(con, user_id):
        """{tier: items}: what the operator carries (ARSENAL items in their
        fichas, 10.24) plus what is in the cart. The STORAGE doesn't count."""
        usage = dict(_inv("owned_arsenal_tiers")(con, user_id))
        for row in con.execute(
            "SELECT i.tier,l.quantity FROM user_loadout l JOIN arsenal_items i ON i.id=l.item_id WHERE l.user_id=?",
            (int(user_id),),
        ).fetchall():
            usage[int(row["tier"])] = usage.get(int(row["tier"]), 0) + int(row["quantity"])
        return usage

    def arsenal_limits_for(self, user_id):
        """{'grade', 'caps': {tier: max}, 'used': {tier: held}} for the
        ARSENAL page (why an item is locked)."""
        with self.db.connect() as con:
            user = con.execute("SELECT credit_grade FROM users WHERE id=?", (int(user_id),)).fetchone()
            grade = str(user["credit_grade"] if user else "RECRUTA").upper()
            return {"grade": grade, "caps": self._grade_caps(con, grade), "used": self._tier_usage(con, user_id)}

    @staticmethod
    def tier_limit_reason(tier, grade, caps, used):
        """'' when one more item of ``tier`` fits, else the reason."""
        tier = int(tier or 1)
        if tier not in caps:
            return ""
        cap, held = int(caps[tier]), int(used.get(tier, 0))
        if held < cap:
            return ""
        if cap == 0:
            return f"{grade} CAN'T HOLD RAMIFICAÇÃO {_ROMAN.get(tier, tier)} ITEMS"
        return f"RAMIFICAÇÃO {_ROMAN.get(tier, tier)} FULL ({held}/{cap} FOR {grade})"

    def arsenal_offer(self, user_id, include_inactive=False):
        """12.x phones: the ARSENAL as ``user_id`` sees it (the PC RESOURCES
        page and the phone show this): {'grade', 'resources', 'data',
        'items': [item + 'required_grade', 'locked' ('' = free, else why),
        'over_budget' ("MORE THAN YOU HAVE"), 'tier_used', 'tier_cap' (None =
        no limit shown)], 'tier_grades': {tier: grade}}. An admin (role read
        here) sees nothing locked or over budget."""
        with self.db.connect() as con:
            user = con.execute("SELECT role FROM users WHERE id=?", (int(user_id),)).fetchone()
        if not user:
            raise ValueError("The operator is unavailable.")
        balance = self.economy_balances(user_id)
        limits = self.arsenal_limits_for(user_id)
        return self._arsenal_offer_for(
            self.arsenal_items(include_inactive=include_inactive), balance["credit_grade"],
            balance["resources_balance"], balance["data_balance"], self.arsenal_tier_grade_requirements(),
            limits["caps"], limits["used"], is_admin_role(user["role"]),
        )

    NEW_ITEM_DAYS = 7

    @staticmethod
    def is_new_arsenal_item(created_at, now=None, days=NEW_ITEM_DAYS):
        """Items the GM added in the last week get a NEW badge (the RESOURCES
        page's "★ NEW" and the phone's)."""
        if not created_at:
            return False
        try:
            moment = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
        except ValueError:
            return False
        if now is None:
            now = datetime.now(moment.tzinfo) if moment.tzinfo else datetime.now()
        elif (now.tzinfo is None) != (moment.tzinfo is None):
            # (one naive, one aware: compare both as UTC wall clocks)
            now = now.replace(tzinfo=None) if moment.tzinfo is None else now.replace(tzinfo=timezone.utc)
        return (now - moment).days < days

    @staticmethod
    def arsenal_effect_text(item):
        """What an arsenal item does, from its catalog item (``item_kind``,
        ``item_slot``, ``item_spec``): 'ARMA: hit ..., damage ...'; '' without
        one. Uses and duration are left out (the detail line shows them)."""
        kind = item.get("item_kind")
        if not kind:
            return ""
        try:
            spec = json.loads(item.get("item_spec") or "{}")
        except (TypeError, ValueError):
            spec = {}
        if not isinstance(spec, dict):
            spec = {}
        spec = {key: value for key, value in spec.items() if key not in ("usos", "duracao")}
        text = _inv("spec_text")(kind, item.get("item_slot") or "", spec)
        parts = text.split(" · ", 1)
        return parts[0] + (": " + parts[1] if len(parts) > 1 else "")    # 'ARMA: hit ..., damage ...'

    def _arsenal_offer_for(self, items, grade, resources, data, tier_grades, caps, used, admin, now=None):
        """``arsenal_offer`` from already-loaded pieces (no database):
        the grade needed, why an item is locked (grade first, then the tier
        limit; inactive items never), and "MORE THAN YOU HAVE" (not locked
        and a cost above the balance: money doesn't lock, the cart is free).
        ``active`` is a bool; ``effect`` is what it does (``arsenal_effect_text``),
        ``is_new`` the NEW badge (active and added in the last week) and
        ``icon_key`` the icon drawn for it (``arsenal_icons.icon_for``: the GM's
        choice, else from the name; ``icon`` stays the GM's raw choice, '' = auto)."""
        grade = str(grade or "RECRUTA").upper()
        resources, data = int(resources or 0), int(data or 0)
        caps, used = caps or {}, used or {}
        offered = []
        for row in items:
            item = dict(row)
            item["active"] = bool(item.get("active", True))
            tier = int(item.get("tier") or 1)
            required = (
                self.required_grade_for(item, tier_grades) if tier_grades
                else str(item.get("required_grade") or "RECRUTA").upper()
            )
            locked = ""
            if item["active"] and not admin:
                tier_full = self.tier_limit_reason(item.get("tier"), grade, caps, used)
                if self._grade_index(grade) < self._grade_index(required):
                    locked = f"NEEDS GRADE {required}"
                elif tier_full:
                    locked = tier_full
            cap = None if admin else caps.get(tier)
            over_budget = not locked and not admin and (
                int(item.get("resource_cost") or 0) > resources or int(item.get("data_cost") or 0) > data)
            item.update(
                required_grade=required, locked=locked, over_budget=bool(over_budget),
                tier_used=None if cap is None else int(used.get(tier, 0)),
                tier_cap=None if cap is None else int(cap),
                effect=self.arsenal_effect_text(item),
                is_new=bool(item["active"] and self.is_new_arsenal_item(item.get("created_at"), now)),
                icon_key=icon_for(item),
            )
            offered.append(item)
        return {"grade": grade, "resources": resources, "data": data, "items": offered,
                "tier_grades": dict(tier_grades or {})}

    def user_loadout(self, user_id):
        """10.24: the CART (the loadout being put together: free until BUY)."""
        with self.db.connect() as con:
            return con.execute(
                """SELECT i.id,i.name,i.description,i.tier,i.required_grade,i.resource_cost,i.data_cost,
                          i.category,i.icon,i.durability_ops,i.uses,i.item_type_id,i.active,l.quantity
                   FROM user_loadout l JOIN arsenal_items i ON i.id=l.item_id
                   WHERE l.user_id=? ORDER BY i.category,i.tier,i.name""", (int(user_id),)
            ).fetchall()

    cart = user_loadout

    @staticmethod
    def cart_total(rows):
        """(RESOURCES, DATA) for cart / standard loadout rows (price × quantity)."""
        rows = [dict(row) for row in rows]
        resources = sum(int(row.get("resource_cost") or 0) * int(row.get("quantity") or 0) for row in rows)
        data = sum(int(row.get("data_cost") or 0) * int(row.get("quantity") or 0) for row in rows)
        return resources, data

    @staticmethod
    def cart_summary(rows, resources, data):
        """The cart as the RESOURCES page shows it (no database): {'rows': [row +
        'line_resources', 'line_data' (unit price × quantity)], 'total':
        {'resources', 'data'}, 'short': the cart is not empty and its TOTAL is
        more than ``resources`` / ``data`` ("NOT ENOUGH": BUY is off)}. Rows no
        longer sold still count (BUY refuses them by name). Each row also gets
        ``icon_key`` (``arsenal_icons.icon_for``, as the arsenal list)."""
        lines = []
        for row in rows:
            line = dict(row)
            quantity = int(line.get("quantity") or 0)
            line["line_resources"] = int(line.get("resource_cost") or 0) * quantity
            line["line_data"] = int(line.get("data_cost") or 0) * quantity
            line["icon_key"] = icon_for(line)
            lines.append(line)
        total_r = sum(line["line_resources"] for line in lines)
        total_d = sum(line["line_data"] for line in lines)
        short = bool(lines) and (total_r > int(resources or 0) or total_d > int(data or 0))
        return {"rows": lines, "total": {"resources": total_r, "data": total_d}, "short": short}

    def clear_cart(self, user_id):
        with self.db.connect() as con:
            con.execute("DELETE FROM user_loadout WHERE user_id=?", (int(user_id),))

    def buy_cart(self, user_id, sheet_id=None):
        """💳 BUY: pays the cart's TOTAL, puts every item in a ficha's
        INVENTÁRIO (``sheet_id``; None = the main ficha ★; 0 = the STORAGE)
        and empties the cart. Returns {items, resources, data, where}."""
        try:
            from .inventory import _account_fichas, _life, main_ficha, put_in_storage, put_units, sync_arsenal_item
        except ImportError:
            from inventory import _account_fichas, _life, main_ficha, put_in_storage, put_units, sync_arsenal_item
        with self.db.connect() as con:
            self.db.lock_user_economy(con, user_id)
            user = con.execute("SELECT credit_grade,active,display_name FROM users WHERE id=?",
                               (int(user_id),)).fetchone()
            if not user or not user["active"]:
                raise ValueError("The operator is unavailable.")
            cart = [dict(row) for row in con.execute(
                "SELECT i.*, l.quantity AS wanted FROM user_loadout l JOIN arsenal_items i ON i.id=l.item_id "
                "WHERE l.user_id=? ORDER BY i.category, i.tier, i.name", (int(user_id),)).fetchall()]
            if not cart:
                raise ValueError("The cart is empty: ADD items from the arsenal first.")
            grade = str(user["credit_grade"]).upper()
            requirements = self.arsenal_tier_grade_requirements()
            for item in cart:
                if not item["active"]:
                    raise ValueError(f"{item['name']} is no longer sold: REMOVE it from the cart.")
                required = self.required_grade_for(item, requirements)
                if self._grade_index(grade) < self._grade_index(required):
                    raise PermissionError(f"{item['name']} requires credit grade {required}: REMOVE it.")
            caps, used = self._grade_caps(con, grade), self._tier_usage(con, user_id)
            for tier, cap in caps.items():
                if used.get(tier, 0) > cap:
                    raise PermissionError(f"{_branch_name(tier)}: {grade} carries at most {cap} "
                                          f"({used.get(tier, 0)} with the cart). REMOVE some first.")
            if sheet_id is None:
                target = main_ficha(con, user_id)
            elif int(sheet_id) == 0:
                target = None
            else:
                if int(sheet_id) not in _account_fichas(con, user_id):
                    raise PermissionError("Buy for one of your own fichas.")
                row = con.execute("SELECT id, name FROM character_sheets WHERE id=?", (int(sheet_id),)).fetchone()
                target = {"id": int(row["id"]), "name": row["name"]}
            resources = sum(int(item["resource_cost"] or 0) * int(item["wanted"]) for item in cart)
            data = sum(int(item["data_cost"] or 0) * int(item["wanted"]) for item in cart)
            con.execute("INSERT INTO user_economy(user_id,updated_at) VALUES(?,?) ON CONFLICT(user_id) DO NOTHING",
                        (int(user_id), now_iso()))
            balances = con.execute("SELECT resources_balance,data_balance FROM user_economy WHERE user_id=?",
                                   (int(user_id),)).fetchone()
            if int(balances["resources_balance"]) < resources or int(balances["data_balance"]) < data:
                raise ValueError(f"The cart costs RESOURCES {resources} · DATA {data}; you have RESOURCES "
                                 f"{balances['resources_balance']} · DATA {balances['data_balance']}. "
                                 "REMOVE something.")
            con.execute("UPDATE user_economy SET resources_balance=resources_balance-?,data_balance=data_balance-?,"
                        "updated_at=? WHERE user_id=?", (resources, data, now_iso(), int(user_id)))
            names = []
            for item in cart:
                kind = sync_arsenal_item(con, item)
                uses, duration = _life(kind["spec_json"])
                uses = int(item.get("uses") or 0) or uses
                ops = int(item.get("durability_ops") or 0) or duration
                if target is None:
                    put_in_storage(con, int(user_id), kind["id"], int(item["wanted"]), uses, ops, item["id"], "{}",
                                   int(user_id))
                else:
                    put_units(con, target["id"], kind, int(item["wanted"]), uses, ops, item["id"], "ARSENAL")
                names.append(item["name"] + (f" ×{item['wanted']}" if int(item["wanted"]) > 1 else ""))
            reason = ("Arsenal: " + ", ".join(names))[:300]
            for currency, amount in (("RESOURCES", -resources), ("DATA", -data)):
                if amount:
                    con.execute("INSERT INTO economy_ledger(user_id,currency,amount,reason,created_at) "
                                "VALUES(?,?,?,?,?)", (int(user_id), currency, amount, reason, now_iso()))
            con.execute("DELETE FROM user_loadout WHERE user_id=?", (int(user_id),))
            if target is not None:
                try:
                    from .inventory import sync_sheet_items
                except ImportError:
                    from inventory import sync_sheet_items
                sync_sheet_items(con, target["id"], "APP:ITEMS")
            where = f"{target['name']}'s INVENTÁRIO" if target else "your STORAGE"
            con.execute("INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                        (int(user_id), "Arsenal purchase", (f"Into {where}: " + ", ".join(names))[:1000],
                         "ARSENAL", now_iso()))
            return {"items": names, "resources": resources, "data": data, "where": where,
                    "sheet": target["name"] if target else None}

    def acquire_arsenal_item(self, user_id, item_id):
        """🛒 ADD one to the cart (10.24: free; BUY pays). The grade and its
        tier limits are checked now so the cart never holds what can't be bought."""
        with self.db.connect() as con:
            self.db.lock_user_economy(con, user_id)
            user = con.execute("SELECT credit_grade,active FROM users WHERE id=?", (int(user_id),)).fetchone()
            item = con.execute("SELECT * FROM arsenal_items WHERE id=? AND active=1", (int(item_id),)).fetchone()
            if not user or not user["active"] or not item:
                raise ValueError("The operator or item is unavailable.")
            grade = str(user["credit_grade"]).upper()
            required = self.required_grade_for(item, self.arsenal_tier_grade_requirements())
            if self._grade_index(grade) < self._grade_index(required):
                raise PermissionError(f"{item['name']} requires credit grade {required}.")
            reason = self.tier_limit_reason(
                item["tier"], grade, self._grade_caps(con, grade), self._tier_usage(con, user_id)
            )
            if reason:
                raise PermissionError(f"{item['name']}: {reason}. Remove an item of that tier first "
                                      "(from the cart, or put one you carry in the STORAGE).")
            held = con.execute("SELECT quantity FROM user_loadout WHERE user_id=? AND item_id=?",
                               (int(user_id), int(item_id))).fetchone()
            if held and int(held["quantity"]) >= 99:
                raise ValueError("99 of one item in the cart is the most.")
            con.execute(
                "INSERT INTO user_loadout(user_id,item_id,quantity,updated_at) VALUES(?,?,1,?) "
                "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=user_loadout.quantity+1,"
                "updated_at=excluded.updated_at",
                (int(user_id), int(item_id), now_iso()),
            )
            return True

    add_to_cart = acquire_arsenal_item

    def release_arsenal_item(self, user_id, item_id):
        """REMOVE one from the cart (free: nothing was paid)."""
        with self.db.connect() as con:
            row = con.execute("SELECT quantity FROM user_loadout WHERE user_id=? AND item_id=?", (int(user_id), int(item_id))).fetchone()
            if not row:
                return False
            if int(row["quantity"]) <= 1:
                con.execute("DELETE FROM user_loadout WHERE user_id=? AND item_id=?", (int(user_id), int(item_id)))
            else:
                con.execute("UPDATE user_loadout SET quantity=quantity-1,updated_at=? WHERE user_id=? AND item_id=?", (now_iso(), int(user_id), int(item_id)))
            return True

    remove_from_cart = release_arsenal_item

    def create_notification(self, user_id, title, body="", category="GENERAL"):
        with self.db.connect() as con:
            con.execute("INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)", (int(user_id), str(title)[:180], str(body)[:1000], str(category)[:40], now_iso()))

    def notifications(self, user_id, unread_only=False, limit=50):
        with self.db.connect() as con:
            where = "AND read_at IS NULL" if unread_only else ""
            return con.execute(f"SELECT id,title,body,category,created_at,read_at,actor_id,(SELECT u.display_name FROM users u WHERE u.id=user_notifications.actor_id) AS actor_name FROM user_notifications WHERE user_id=? {where} ORDER BY id DESC LIMIT ?", (int(user_id), max(1, min(int(limit), 100)))).fetchall()

    # ------------------------------------------------- profile pictures
    @staticmethod
    def _clean_avatar(image_b64):
        import base64
        import binascii
        text = "".join(str(image_b64 or "").split())
        try:
            data = base64.b64decode(text, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("That picture could not be read.") from None
        if not data:
            raise ValueError("That picture is empty.")
        if len(data) > AVATAR_MAX_BYTES:
            raise ValueError(f"Profile pictures must be under {AVATAR_MAX_BYTES // 1024} KB.")
        if not any(data.startswith(magic) for magic, _name in AVATAR_FORMATS):
            raise ValueError("Profile pictures must be PNG or JPEG.")
        return base64.b64encode(data).decode("ascii")

    def _store_avatar(self, user_id, image_b64):
        with self.db.connect() as con:
            if not con.execute("SELECT 1 FROM users WHERE id=?", (int(user_id),)).fetchone():
                raise ValueError("That user does not exist.")
            row = con.execute(
                """INSERT INTO user_avatars(user_id,version,image_b64,updated_at) VALUES(?,1,?,?)
                   ON CONFLICT(user_id) DO UPDATE SET version=user_avatars.version+1,
                       image_b64=excluded.image_b64, updated_at=excluded.updated_at
                   RETURNING version""",
                (int(user_id), image_b64, now_iso()),
            ).fetchone()
            if image_b64:
                self._remember_avatar(con, user_id, image_b64)
            return int(row[0])

    @staticmethod
    def _remember_avatar(con, user_id, image_b64):
        """10.17: every picture you set goes on top of your history (the same
        picture is kept once; the last AVATAR_HISTORY are kept)."""
        con.execute("DELETE FROM user_avatar_history WHERE user_id=? AND image_b64=?", (int(user_id), image_b64))
        con.execute("INSERT INTO user_avatar_history(user_id,image_b64,created_at) VALUES(?,?,?)",
                    (int(user_id), image_b64, now_iso()))
        old = [int(row["id"]) for row in con.execute(
            "SELECT id FROM user_avatar_history WHERE user_id=? ORDER BY id DESC", (int(user_id),)).fetchall()
        ][AVATAR_HISTORY:]
        for history_id in old:
            con.execute("DELETE FROM user_avatar_history WHERE id=?", (history_id,))

    def profile_picture_history(self, user_id):
        """Your previous pictures, newest first: [{id, image_b64, created_at,
        current}] (only yours)."""
        with self.db.connect() as con:
            current = con.execute("SELECT image_b64 FROM user_avatars WHERE user_id=?", (int(user_id),)).fetchone()
            current = current["image_b64"] if current else ""
            return [{"id": int(row["id"]), "image_b64": row["image_b64"], "created_at": row["created_at"],
                     "current": bool(current) and row["image_b64"] == current}
                    for row in con.execute(
                        "SELECT id, image_b64, created_at FROM user_avatar_history WHERE user_id=? ORDER BY id DESC",
                        (int(user_id),)).fetchall()]

    def use_old_profile_picture(self, user_id, history_id):
        """Put one of your previous pictures back. Returns (version, image_b64)."""
        with self.db.connect() as con:
            row = con.execute("SELECT image_b64 FROM user_avatar_history WHERE id=? AND user_id=?",
                              (int(history_id), int(user_id))).fetchone()
        if not row:
            raise ValueError("That picture is not in your history any more.")
        return self._store_avatar(user_id, row["image_b64"]), row["image_b64"]

    def delete_old_profile_picture(self, user_id, history_id):
        """Forget one of your previous pictures (your current one stays)."""
        with self.db.connect() as con:
            con.execute("DELETE FROM user_avatar_history WHERE id=? AND user_id=?", (int(history_id), int(user_id)))

    def set_profile_picture(self, user_id, image_b64):
        """Your own picture (PNG / JPEG, base64). Returns its new version."""
        return self._store_avatar(user_id, self._clean_avatar(image_b64))

    def remove_profile_picture(self, user_id):
        """Back to the initials. The version still goes up, so everyone's
        app drops the old picture."""
        return self._store_avatar(user_id, "")

    def profile_pictures(self, user_ids, known=None):
        """{user_id: {"version", "image_b64"}} for the given users, leaving
        out the ones whose version the caller already has (``known`` =
        {user_id: version}). No row = version 0, no picture."""
        ids = sorted({int(value) for value in user_ids or () if value is not None})[:500]
        if not ids:
            return {}
        known = {int(key): int(value) for key, value in (known or {}).items()}
        placeholders = ",".join("?" for _ in ids)
        with self.db.connect() as con:
            versions = {int(row["user_id"]): int(row["version"]) for row in con.execute(
                f"SELECT user_id,version FROM user_avatars WHERE user_id IN ({placeholders})", ids).fetchall()}
            changed = [uid for uid in ids if known.get(uid, -1) != versions.get(uid, 0)]
            if not changed:
                return {}
            images = {}
            fetch = [uid for uid in changed if versions.get(uid, 0)]
            if fetch:
                marks = ",".join("?" for _ in fetch)
                images = {int(row["user_id"]): str(row["image_b64"] or "") for row in con.execute(
                    f"SELECT user_id,image_b64 FROM user_avatars WHERE user_id IN ({marks})", fetch).fetchall()}
            return {uid: {"version": versions.get(uid, 0), "image_b64": images.get(uid, "")} for uid in changed}

    def unread_notification_count(self, user_id):
        with self.db.connect() as con:
            return int(con.execute("SELECT COUNT(*) FROM user_notifications WHERE user_id=? AND read_at IS NULL", (int(user_id),)).fetchone()[0])

    def mark_notifications_read(self, user_id, notification_ids=None):
        with self.db.connect() as con:
            if notification_ids:
                ids = [int(value) for value in notification_ids]
                placeholders = ",".join("?" for _ in ids)
                con.execute(f"UPDATE user_notifications SET read_at=? WHERE user_id=? AND id IN ({placeholders}) AND read_at IS NULL", (now_iso(), int(user_id), *ids))
            else:
                con.execute("UPDATE user_notifications SET read_at=? WHERE user_id=? AND read_at IS NULL", (now_iso(), int(user_id)))

    def set_typing(self, conversation_id, user_id, typing=True):
        with self.db.connect() as con:
            allowed = con.execute("SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?", (int(conversation_id), int(user_id))).fetchone()
            if not allowed:
                raise PermissionError("You are not a member of this conversation.")
            if typing:
                # UTC on purpose: typing_users compares these as text, and
                # local offsets (Brazil vs Florida) made that comparison wrong.
                con.execute("INSERT INTO typing_presence(conversation_id,user_id,updated_at) VALUES(?,?,?) ON CONFLICT(conversation_id,user_id) DO UPDATE SET updated_at=excluded.updated_at", (int(conversation_id), int(user_id), datetime.now(timezone.utc).isoformat(timespec="seconds")))
            else:
                con.execute("DELETE FROM typing_presence WHERE conversation_id=? AND user_id=?", (int(conversation_id), int(user_id)))

    def typing_users(self, conversation_id, viewer_id):
        with self.db.connect() as con:
            return con.execute(
                """SELECT u.display_name FROM typing_presence t JOIN users u ON u.id=t.user_id
                   JOIN conversation_members cm ON cm.user_id=t.user_id AND cm.conversation_id=t.conversation_id
                   WHERE t.conversation_id=? AND t.user_id<>? AND t.updated_at>=? ORDER BY lower(u.display_name)""",
                (int(conversation_id), int(viewer_id), (datetime.now(timezone.utc) - timedelta(seconds=8)).isoformat(timespec="seconds")),
            ).fetchall()

    def list_plots(self, include_unrevealed=False, viewer_id=None):
        with self.db.connect() as con:
            active = con.execute("SELECT id FROM operations WHERE status='ACTIVE'").fetchone()
            operation_id = int(active["id"]) if active else 0
            actor = None
            if include_unrevealed and viewer_id is not None:
                actor = con.execute(
                    "SELECT role, active FROM users WHERE id=?", (int(viewer_id),)
                ).fetchone()
                if not actor or not actor["active"] or not is_admin_role(actor["role"]):
                    raise PermissionError("Administrator privileges are required.")
            if viewer_id is not None and active:
                attendee = con.execute(
                    "SELECT 1 FROM operation_attendees WHERE operation_id=? AND user_id=?",
                    (operation_id, int(viewer_id)),
                ).fetchone()
                # Admin Map is allowed to inspect current hidden placements even
                # when the GM is not listed as an operation attendee.
                if not attendee and not (include_unrevealed and actor and is_admin_role(actor["role"])):
                    operation_id = 0
            visibility = (
                "CASE WHEN gi.plot_id IS NOT NULL THEN 'GOVERNMENT' ELSE p.owner END"
                if include_unrevealed else
                """CASE
                    WHEN gi.plot_id IS NOT NULL AND i.plot_id IS NULL THEN 'NEUTRAL'
                    WHEN gi.plot_id IS NOT NULL THEN 'GOVERNMENT'
                    WHEN p.owner IN ('ENEMY','GOVERNMENT') AND i.plot_id IS NULL THEN 'NEUTRAL'
                    ELSE p.owner END"""
            )
            visibility_args = ()
            rows = con.execute(
                f"""SELECT p.*, {visibility} AS visible_owner,
                          gi.plot_id AS intervention_plot_id,
                          m.id AS mission_id, m.title AS mission_title,
                          m.description AS mission_description, m.danger AS mission_danger,
                          m.threats AS mission_threats, m.recommended_team AS mission_team,
                          m.intel AS mission_intel, m.rewards AS mission_rewards,
                          m.inferential_report AS mission_inferential_report,
                          m.relocation_risk AS mission_relocation_risk,
                          m.recon_count AS mission_recon_count,
                          m.enemy_entries_json AS mission_enemy_entries_json,
                          m.recon_vehicle_count AS mission_recon_vehicle_count,
                          m.recon_armed_count AS mission_recon_armed_count,
                          m.recon_superhuman_count AS mission_recon_superhuman_count,
                          m.image_url AS mission_image_url, m.thumbnail_url AS mission_thumbnail_url,
                          m.completed_at AS mission_completed_at,
                          m.extracted_at AS mission_extracted_at,
                          mip.mission_id AS manual_ping_mission_id,
                          COALESCE(mi.recon_type, smr.recon_type) AS intel_recon_type
                   FROM map_plots p
                   LEFT JOIN map_missions m ON m.plot_id=p.id AND m.active=1
                       AND NOT (m.completed_at IS NOT NULL AND p.owner='LSH' AND m.extracted_at IS NOT NULL) AND (
                       NOT EXISTS (SELECT 1 FROM operations active_op WHERE active_op.status='ACTIVE')
                       OR m.id=(SELECT active_op.auto_mission_id FROM operations active_op WHERE active_op.status='ACTIVE' LIMIT 1)
                       OR (m.completed_at IS NOT NULL AND (p.owner<>'LSH' OR m.extracted_at IS NULL))
                       OR ({str(not include_unrevealed).upper()} AND EXISTS (SELECT 1 FROM map_mission_intel ping_i
                           WHERE ping_i.mission_id=m.id AND ping_i.recon_type='MANUAL'
                             AND ping_i.discovered_operation_id=(SELECT active_ping.id FROM operations active_ping WHERE active_ping.status='ACTIVE' LIMIT 1)))
                       OR m.id=(SELECT MAX(manual_m.id) FROM map_missions manual_m
                           JOIN map_mission_intel manual_i ON manual_i.mission_id=manual_m.id
                           WHERE manual_m.active=1 AND manual_m.completed_at IS NULL AND manual_i.recon_type='MANUAL'
                             AND manual_i.visible_from_operation_id<=(SELECT id FROM operations WHERE status='ACTIVE' LIMIT 1))
                   )
                   LEFT JOIN government_interventions gi
                     ON gi.plot_id=p.id AND gi.operation_id=?
                   LEFT JOIN map_plot_intel i ON i.plot_id=p.id AND i.operation_id=? AND (
                       i.owner_at_recon=p.owner OR
                       (gi.plot_id IS NOT NULL AND i.owner_at_recon='GOVERNMENT'
                        AND i.operation_id=gi.operation_id))
                   -- Manual intel stays attached to its active mission until successful relocation.
                   LEFT JOIN map_mission_intel mi ON mi.mission_id=m.id
                    AND mi.visible_from_operation_id<=?
                    AND (mi.recon_type='MANUAL' OR mi.discovered_operation_id IN (
                        ?, (SELECT MAX(prev.id) FROM operations prev
                            WHERE prev.status='CLOSED' AND prev.id < ?)))
                    AND mi.discovered_operation_id=(
                        SELECT MAX(mi2.discovered_operation_id) FROM map_mission_intel mi2
                        WHERE mi2.mission_id=m.id AND mi2.visible_from_operation_id<=?
                          AND (mi2.recon_type='MANUAL' OR mi2.discovered_operation_id IN (
                            ?, (SELECT MAX(prev2.id) FROM operations prev2
                                WHERE prev2.status='CLOSED' AND prev2.id < ?))))
                   LEFT JOIN operation_mission_reports smr
                     ON smr.mission_id=m.id AND smr.operation_id=? AND smr.recon_type IN ('SYSTEM','AUTO')
                   LEFT JOIN map_mission_intel mip
                     ON mip.mission_id=m.id AND mip.recon_type='MANUAL'
                    AND (mip.discovered_operation_id=? OR mip.visible_from_operation_id<=?)
                   ORDER BY p.id""",
                (*visibility_args, operation_id, operation_id, operation_id, operation_id, operation_id,
                 operation_id, operation_id, operation_id, operation_id, operation_id, operation_id),
            ).fetchall()
            result = []
            for row in rows:
                plot = dict(row)
                plot["polygon"] = stored_polygon(plot.pop("polygon_json"))
                if not plot["polygon"]:
                    continue   # its boundary can't be read: leave it off the map
                plot["actual_owner"] = (
                    "GOVERNMENT" if plot.get("intervention_plot_id") is not None
                    else str(plot.get("owner", "NEUTRAL")).upper()
                )
                plot["owner"] = plot.pop("visible_owner")
                if not include_unrevealed:
                    # Players get only what they may see: the true owner and
                    # the Government intervention marker used to be sent too
                    # (the OPERATIONS MAP window even printed "OWNER:
                    # GOVERNMENT" for a plot shown as NEUTRAL).
                    plot["actual_owner"] = plot["owner"]
                    plot.pop("intervention_plot_id", None)
                if plot["mission_id"] is None:
                    plot["mission"] = None
                else:
                    mission = {
                        "id": plot["mission_id"],
                        "recon_count": plot["mission_recon_count"],
                        "manual_ping": bool(plot.get("manual_ping_mission_id")),
                        "revealed": bool(include_unrevealed or plot["intel_recon_type"]),
                        "intel_level": plot["intel_recon_type"],
                        "system_recon": plot["intel_recon_type"] in ("SYSTEM", "AUTO"),
                    }
                    if mission["revealed"]:
                        mission.update(
                            title=plot["mission_title"], description=plot["mission_description"],
                            danger=plot["mission_danger"],
                            enemy_entries_json=plot["mission_enemy_entries_json"],
                            recon_vehicle_count=plot["mission_recon_vehicle_count"],
                            recon_armed_count=plot["mission_recon_armed_count"],
                            recon_superhuman_count=plot["mission_recon_superhuman_count"],
                            image_url=plot["mission_image_url"], thumbnail_url=plot["mission_thumbnail_url"],
                            relocation_risk=plot["mission_relocation_risk"],
                            recommended_team=plot["mission_team"],
                            completed=bool(plot["mission_completed_at"]),
                            extracted=bool(plot["mission_extracted_at"]),
                        )
                        if include_unrevealed or plot["intel_recon_type"] == "MANUAL":
                            mission.update(
                                threats=plot["mission_threats"], intel=plot["mission_intel"],
                                rewards=plot["mission_rewards"],
                                inferential_report=plot["mission_inferential_report"],
                            )
                    plot["mission"] = mission
                for key in (
                    "mission_id", "mission_title", "mission_description", "mission_danger",
                    "mission_threats", "mission_team", "mission_intel", "mission_rewards",
                    "mission_inferential_report", "mission_relocation_risk", "mission_recon_count",
                    "mission_enemy_entries_json", "mission_recon_vehicle_count", "mission_recon_armed_count",
                    "mission_recon_superhuman_count", "mission_image_url", "mission_thumbnail_url", "mission_completed_at",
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
            found = con.execute("SELECT COUNT(*) FROM map_plots WHERE id IN (?,?)",
                                (plot_id, adjacent_plot_id)).fetchone()[0]
            if linked and int(found) != 2:
                # A plot deleted while the dialog was open: was a raw
                # "FOREIGN KEY constraint failed".
                raise ValueError("One of those plots no longer exists. Refresh the map.")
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

    def set_neighbours(self, plot_id, neighbour_ids, actor_id):
        """The GM's Manual neighbors dialog in one save: exactly ``neighbour_ids``
        become the plot's manual neighbours (both directions); links to any other
        plot are removed. Every id must be another plot on the map. Returns
        {"added": [ids], "removed": [ids]}."""
        plot_id = int(plot_id)
        wanted = {int(value) for value in neighbour_ids}
        if plot_id in wanted:
            raise ValueError("A plot cannot be linked as its own neighbor.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            lock = " FOR UPDATE" if getattr(self.db, "is_postgres", False) else ""
            if not con.execute("SELECT id FROM map_plots WHERE id=?" + lock, (plot_id,)).fetchone():
                raise ValueError(PLOT_GONE)
            if wanted:
                ids = sorted(wanted)
                found = con.execute(
                    f"SELECT COUNT(*) FROM map_plots WHERE id IN ({','.join('?' for _ in ids)})", ids,
                ).fetchone()[0]
                if int(found) != len(ids):
                    raise ValueError("One of those plots no longer exists. Refresh the map.")
            linked = con.execute(
                "SELECT plot_id, adjacent_plot_id FROM operation_plot_adjacency WHERE plot_id=? OR adjacent_plot_id=?",
                (plot_id, plot_id),
            ).fetchall()
            current = {int(row["adjacent_plot_id"]) if int(row["plot_id"]) == plot_id else int(row["plot_id"])
                       for row in linked}
            removed = sorted(current - wanted)
            for other in removed:
                con.execute(
                    "DELETE FROM operation_plot_adjacency WHERE (plot_id=? AND adjacent_plot_id=?) "
                    "OR (plot_id=? AND adjacent_plot_id=?)",
                    (plot_id, other, other, plot_id),
                )
            mine = {int(row["adjacent_plot_id"]) for row in linked if int(row["plot_id"]) == plot_id}
            theirs = {int(row["plot_id"]) for row in linked if int(row["adjacent_plot_id"]) == plot_id}
            added = sorted(wanted - (mine & theirs))
            for other in added:
                for first, second in ((plot_id, other), (other, plot_id)):
                    con.execute(
                        "INSERT INTO operation_plot_adjacency(plot_id,adjacent_plot_id) VALUES(?,?) "
                        "ON CONFLICT DO NOTHING", (first, second),
                    )
            return {"added": sorted(wanted - current), "removed": removed}

    def restore_plot(self, plot_id, snapshot, actor_id):
        """UNDO of a GM map edit: put back a plot_snapshot (campaign_gm) in one
        save, changing only what differs from the stored plot: the owner (None
        = an intervention plot: left alone), the boundary, the name and custom
        colour (kept only when the plot ends up LSH's). Returns {"changed": [...]}."""
        plot_id = int(plot_id)
        snapshot = snapshot or {}
        owner = snapshot.get("owner")
        owner = str(owner).upper() if owner else None
        if owner is not None and owner not in OWNERS:
            raise ValueError("Unknown territory owner.")
        polygon = normalize_polygon(snapshot["polygon"]) if snapshot.get("polygon") else None
        name = str(snapshot.get("name") or "").strip()
        if not name:
            raise ValueError("Plot name is required.")
        _check_length(name, 100, "A plot name")
        color = str(snapshot.get("custom_color") or "").strip()
        if color and not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise ValueError("Plot color must be a six-digit hex color (for example #FF69B4).")
        changed = []
        with self.db.connect() as con:
            self._admin(con, actor_id)
            lock = " FOR UPDATE" if getattr(self.db, "is_postgres", False) else ""
            row = con.execute(
                "SELECT name, owner, custom_color, polygon_json FROM map_plots WHERE id=?" + lock, (plot_id,),
            ).fetchone()
            if not row:
                raise ValueError(PLOT_GONE)
            stored_owner = str(row["owner"] or "NEUTRAL").upper()
            stored_color = row["custom_color"] or ""
            if owner is not None and owner != stored_owner:
                con.execute("UPDATE map_plots SET owner=?, updated_at=? WHERE id=?", (owner, now_iso(), plot_id))
                con.execute("DELETE FROM map_plot_intel WHERE plot_id=?", (plot_id,))
                stored_owner = owner
                if owner != "LSH":
                    stored_color = ""           # (set_owner drops the colour of a non-LSH plot)
                    con.execute("UPDATE map_plots SET custom_color=NULL WHERE id=?", (plot_id,))
                changed.append("owner")
            if polygon is not None and [tuple(p) for p in stored_polygon(row["polygon_json"])] != polygon:
                con.execute("UPDATE map_plots SET polygon_json=?, updated_at=? WHERE id=?",
                            (json.dumps(polygon), now_iso(), plot_id))
                changed.append("boundary")
            if stored_owner != "LSH":
                color = ""
            if name != row["name"] or color != stored_color:
                if con.execute("SELECT id FROM map_plots WHERE LOWER(name)=LOWER(?) AND id<>?",
                               (name, plot_id)).fetchone():
                    raise ValueError(f'A plot named "{name}" already exists. Names are case-insensitive.')
                con.execute("UPDATE map_plots SET name=?, custom_color=?, updated_at=? WHERE id=?",
                            (name, color or None, now_iso(), plot_id))
                changed.append("details")
        return {"plot_id": plot_id, "changed": changed}

    def add_saved_color(self, name, color, actor_id):
        """Save (or re-colour) a named palette colour.

        Re-colouring an existing entry also repaints the plots that were
        painted with its old colour, so the palette stays the source of truth.
        """
        name, color = str(name).strip(), str(color).strip().upper()
        if not name or not re.fullmatch(r"#[0-9A-F]{6}", color):
            raise ValueError("Enter a palette name and a valid #RRGGBB color.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            previous = con.execute(
                "SELECT hex_color FROM operation_saved_colors WHERE LOWER(name)=LOWER(?)",
                (name,),
            ).fetchone()
            con.execute(
                "INSERT INTO operation_saved_colors(name,hex_color,created_by) VALUES(?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET hex_color=excluded.hex_color",
                (name, color, actor_id),
            )
            recoloured = 0
            old_color = str(previous["hex_color"]).upper() if previous else ""
            if old_color and old_color != color:
                recoloured = len(con.execute(
                    "UPDATE map_plots SET custom_color=?, updated_at=? "
                    "WHERE UPPER(custom_color)=? RETURNING id",
                    (color, now_iso(), old_color),
                ).fetchall())
            return {"recoloured_plots": recoloured}

    def saved_colors(self):
        with self.db.connect() as con:
            return con.execute(
                "SELECT id,name,hex_color FROM operation_saved_colors ORDER BY name"
            ).fetchall()

    def delete_saved_color(self, color_id, actor_id):
        """Remove a palette colour; plots painted with it go back to normal.

        Plots only fall back when no other palette entry still uses the same
        colour. Returns how many plots were reset to their owner colour.
        """
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                "DELETE FROM operation_saved_colors WHERE id=? RETURNING hex_color",
                (int(color_id),),
            )
            deleted = cursor.fetchone()
            if not deleted:
                raise ValueError("Saved color not found.")
            color = str(deleted["hex_color"]).upper()
            still_saved = con.execute(
                "SELECT 1 FROM operation_saved_colors WHERE UPPER(hex_color)=?",
                (color,),
            ).fetchone()
            if still_saved:
                return {"reset_plots": 0}
            reset = con.execute(
                "UPDATE map_plots SET custom_color=NULL, updated_at=? "
                "WHERE UPPER(custom_color)=? RETURNING id",
                (now_iso(), color),
            ).fetchall()
            return {"reset_plots": len(reset)}

    def enemy_registry(self):
        with self.db.connect() as con:
            return con.execute("SELECT id,name,category,equipment,notes FROM enemy_registry ORDER BY name").fetchall()

    def save_enemy(self, name, category="ARMED", equipment="", notes="", actor_id=None):
        name = str(name or "").strip()
        category = str(category or "ARMED").strip().upper()
        if not name:
            raise ValueError("Enemy name is required.")
        _check_length(name, 80, "An enemy name")
        if category not in ENEMY_CATEGORIES:
            raise ValueError("Choose a valid enemy category.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cur = con.execute("""INSERT INTO enemy_registry(name,category,equipment,notes,created_by,created_at)
                VALUES(?,?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET category=excluded.category,
                equipment=excluded.equipment,notes=excluded.notes RETURNING id""",
                (name, category, str(equipment or "").strip(), str(notes or "").strip(), actor_id, now_iso()))
            return int(cur.fetchone()[0])

    def delete_enemy(self, enemy_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            con.execute("DELETE FROM enemy_registry WHERE id=?", (int(enemy_id),))

    def _enemy_snapshot(self, con, enemy_ids, enemy_quantities=None):
        ids = sorted({int(value) for value in (enemy_ids or [])})
        if not ids:
            return "[]"
        quantities = {int(key): max(1, int(value)) for key, value in (enemy_quantities or {}).items()}
        placeholders = ",".join("?" for _ in ids)
        rows = con.execute(f"SELECT id,name,category,equipment,notes FROM enemy_registry WHERE id IN ({placeholders}) ORDER BY name", ids).fetchall()
        snapshot = []
        for row in rows:
            item = dict(row)
            item["quantity"] = quantities.get(int(item.pop("id")), 1)
            snapshot.append(item)
        return json.dumps(snapshot, ensure_ascii=False)

    def create_bank_mission(
        self, title, description, danger, threats="", recommended_team="",
        intel="", rewards="", actor_id=None, relocation_risk="LOW", inferential_report="",
        enemy_ids=(), enemy_quantities=None, recon_vehicle_count=0, recon_armed_count=0, recon_superhuman_count=0,
        image_url="", thumbnail_url="",
    ):
        title, description, danger = str(title).strip(), str(description).strip(), str(danger).upper()
        relocation_risk = str(relocation_risk).upper()
        if not title or not description or danger not in RISKS or relocation_risk not in RISKS:
            raise ValueError("Mission title, briefing, danger, and relocation risk are required.")
        counts = [0, 0, 0]  # Recon quantities are represented only by selected register entries.
        parse_economy_rewards(rewards)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            enemy_json = self._enemy_snapshot(con, enemy_ids, enemy_quantities)
            cursor = con.execute(
                """INSERT INTO operation_mission_bank
                   (title,description,danger,threats,recommended_team,intel,rewards,
                    relocation_risk,inferential_report,created_by,created_at,enemy_entries_json,
                    recon_vehicle_count,recon_armed_count,recon_superhuman_count,image_url,thumbnail_url)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                (title, description, danger, str(threats).strip(), str(recommended_team).strip(),
                 str(intel).strip(), str(rewards).strip(), relocation_risk,
                 str(inferential_report).strip(), actor_id, now_iso(), enemy_json, *counts,
                 str(image_url or "").strip(), str(thumbnail_url or "").strip()),
            )
            return int(cursor.fetchone()[0])

    def bank_mission_details(self, mission_id):
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM operation_mission_bank WHERE id=?", (int(mission_id),)).fetchone()
            return dict(row) if row else None

    def update_bank_mission(
        self, mission_id, title, description, danger, threats="", recommended_team="",
        intel="", rewards="", actor_id=None, relocation_risk="LOW", inferential_report="",
        enemy_ids=(), enemy_quantities=None, recon_vehicle_count=0, recon_armed_count=0, recon_superhuman_count=0,
        image_url="", thumbnail_url="",
    ):
        title, description = str(title).strip(), str(description).strip()
        danger, relocation_risk = str(danger).upper(), str(relocation_risk).upper()
        if not title or not description or danger not in RISKS or relocation_risk not in RISKS:
            raise ValueError("Mission title, briefing, danger, and relocation risk are required.")
        counts = [0, 0, 0]  # Recon quantities are represented only by selected register entries.
        parse_economy_rewards(rewards)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            enemy_json = self._enemy_snapshot(con, enemy_ids, enemy_quantities)
            cur = con.execute("""UPDATE operation_mission_bank SET title=?,description=?,danger=?,threats=?,
                recommended_team=?,intel=?,rewards=?,relocation_risk=?,inferential_report=?,enemy_entries_json=?,
                recon_vehicle_count=?,recon_armed_count=?,recon_superhuman_count=?,image_url=?,thumbnail_url=?
                WHERE id=? RETURNING id""",
                (title, description, danger, str(threats).strip(), str(recommended_team).strip(), str(intel).strip(),
                 str(rewards).strip(), relocation_risk, str(inferential_report).strip(), enemy_json, *counts,
                 str(image_url or "").strip(), str(thumbnail_url or "").strip(), int(mission_id)))
            if not cur.fetchone(): raise ValueError("Mission template not found.")
            return int(mission_id)

    def save_bank_mission(self, actor_id, mission_id=None, **fields):
        """Create (mission_id None) or edit a mission bank entry by field name
        (BANK_FIELDS). Editing: a field not sent keeps the stored value, read in
        the same save; the enemy entries are re-read from the register only
        when enemy_ids is sent. Same checks as create/update_bank_mission."""
        unknown = set(fields) - set(BANK_FIELDS)
        if unknown:
            raise ValueError("Unknown mission field: " + ", ".join(sorted(unknown)) + ".")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            stored = None
            if mission_id is not None:
                lock = " FOR UPDATE" if getattr(self.db, "is_postgres", False) else ""
                stored = con.execute("SELECT * FROM operation_mission_bank WHERE id=?" + lock,
                                     (int(mission_id),)).fetchone()
                if not stored:
                    raise ValueError(MISSION_GONE)
            values = {}
            for key, default in BANK_FIELDS.items():
                if key in fields:
                    values[key] = fields[key]
                elif stored is not None and key not in ("enemy_ids", "enemy_quantities"):
                    values[key] = stored[key] if stored[key] is not None else default
                else:
                    values[key] = default
            title, description = str(values["title"]).strip(), str(values["description"]).strip()
            danger, relocation_risk = str(values["danger"]).upper(), str(values["relocation_risk"]).upper()
            if not title or not description or danger not in RISKS or relocation_risk not in RISKS:
                raise ValueError("Mission title, briefing, danger, and relocation risk are required.")
            parse_economy_rewards(values["rewards"])
            if stored is not None and "enemy_ids" not in fields:
                enemy_json = stored["enemy_entries_json"] or "[]"
            else:
                enemy_json = self._enemy_snapshot(con, values["enemy_ids"], values["enemy_quantities"])
            row = (title, description, danger, str(values["threats"]).strip(),
                   str(values["recommended_team"]).strip(), str(values["intel"]).strip(),
                   str(values["rewards"]).strip(), relocation_risk, str(values["inferential_report"]).strip(),
                   enemy_json, 0, 0, 0,  # (recon quantities live in the selected register entries)
                   str(values["image_url"] or "").strip(), str(values["thumbnail_url"] or "").strip())
            if stored is None:
                cursor = con.execute(
                    """INSERT INTO operation_mission_bank
                       (title,description,danger,threats,recommended_team,intel,rewards,
                        relocation_risk,inferential_report,enemy_entries_json,
                        recon_vehicle_count,recon_armed_count,recon_superhuman_count,image_url,thumbnail_url,
                        created_by,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                    (*row, actor_id, now_iso()),
                )
                return int(cursor.fetchone()[0])
            con.execute("""UPDATE operation_mission_bank SET title=?,description=?,danger=?,threats=?,
                recommended_team=?,intel=?,rewards=?,relocation_risk=?,inferential_report=?,enemy_entries_json=?,
                recon_vehicle_count=?,recon_armed_count=?,recon_superhuman_count=?,image_url=?,thumbnail_url=?
                WHERE id=?""", (*row, int(mission_id)))
            return int(mission_id)

    def mission_bank(self):
        with self.db.connect() as con:
            return con.execute(
                "SELECT id,title,danger,archived_at FROM operation_mission_bank ORDER BY id"
            ).fetchall()

    def available_mission_bank(self):
        """Return templates that do not currently have an active plot binding."""
        with self.db.connect() as con:
            return con.execute("""SELECT b.id,b.title,b.danger FROM operation_mission_bank b
                WHERE b.archived_at IS NULL
                  AND NOT EXISTS (SELECT 1 FROM map_missions m WHERE m.template_id=b.id AND m.active=1)
                ORDER BY b.id""").fetchall()

    def delete_bank_mission(self, mission_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                "DELETE FROM operation_mission_bank WHERE id=? RETURNING id",
                (int(mission_id),),
            )
            if not cursor.fetchone():
                raise ValueError("Mission bank entry not found.")

    def create_standalone_mission(
        self, title, description, danger, threats="", recommended_team="", intel="",
        rewards="", actor_id=None, relocation_risk="LOW", inferential_report="",
        enemy_ids=(), recon_vehicle_count=0, recon_armed_count=0, recon_superhuman_count=0,
        image_url="", thumbnail_url="",
    ):
        title, description = str(title).strip(), str(description).strip()
        danger, relocation_risk = str(danger).upper(), str(relocation_risk).upper()
        if not title or not description:
            raise ValueError("Mission title and briefing are required.")
        if danger not in RISKS or relocation_risk not in RISKS:
            raise ValueError("Danger and relocation risk must be LOW, MEDIUM, HIGH, or EXTREME.")
        parse_economy_rewards(rewards)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            enemy_json = self._enemy_snapshot(con, enemy_ids)
            counts = [int(recon_vehicle_count), int(recon_armed_count), int(recon_superhuman_count)]
            if any(value < 0 for value in counts):
                raise ValueError("Recon counts cannot be negative.")
            cursor = con.execute(
                """INSERT INTO standalone_missions
                   (title,description,danger,threats,recommended_team,intel,inferential_report,
                    rewards,relocation_risk,created_by,created_at,enemy_entries_json,
                    recon_vehicle_count,recon_armed_count,recon_superhuman_count,image_url,thumbnail_url)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                (title, description, danger, str(threats).strip(), str(recommended_team).strip(),
                 str(intel).strip(), str(inferential_report).strip(), str(rewards).strip(),
                 relocation_risk, actor_id, now_iso(), enemy_json, *counts,
                 str(image_url or "").strip(), str(thumbnail_url or "").strip()),
            )
            return int(cursor.fetchone()[0])

    def standalone_missions(self):
        with self.db.connect() as con:
            return con.execute(
                "SELECT id,title,description,danger,status,created_at FROM standalone_missions ORDER BY id DESC"
            ).fetchall()

    def save_standard_loadout(self, user_id):
        """The cart becomes the standard loadout (10.24: nothing is bought)."""
        with self.db.connect() as con:
            rows = con.execute("SELECT item_id,quantity FROM user_loadout WHERE user_id=?", (int(user_id),)).fetchall()
            if not rows:
                raise ValueError("Put the items in the cart first: SAVE keeps the cart as your standard loadout.")
            con.execute("DELETE FROM user_loadout_presets WHERE user_id=?", (int(user_id),))
            for row in rows:
                con.execute(
                    "INSERT INTO user_loadout_presets(user_id,item_id,quantity,updated_at) VALUES(?,?,?,?)",
                    (int(user_id), int(row["item_id"]), int(row["quantity"]), now_iso()),
                )
            return len(rows)

    def standard_loadout(self, user_id):
        with self.db.connect() as con:
            return con.execute(
                """SELECT i.id,i.name,i.tier,i.resource_cost,i.data_cost,i.active,p.quantity
                   FROM user_loadout_presets p
                   JOIN arsenal_items i ON i.id=p.item_id WHERE p.user_id=? ORDER BY i.tier,i.name""",
                (int(user_id),),
            ).fetchall()

    def apply_standard_loadout(self, user_id):
        """The standard loadout into the cart (free): what you're missing of
        it (what your fichas already carry and what is in the cart already
        count; the cart keeps what it had). Returns {added, owned, skipped}:
        BUY pays for it."""
        with self.db.connect() as con:
            preset = con.execute(
                "SELECT item_id,quantity FROM user_loadout_presets WHERE user_id=?", (int(user_id),)
            ).fetchall()
            if not preset:
                raise ValueError("No standard loadout has been saved yet.")
            owned = _inv("owned_arsenal_counts")(con, user_id)
            in_cart = {int(r["item_id"]): int(r["quantity"]) for r in con.execute(
                "SELECT item_id, quantity FROM user_loadout WHERE user_id=?", (int(user_id),)).fetchall()}
        added, already, skipped = 0, 0, []
        for row in preset:
            have = owned.get(int(row["item_id"]), 0) + in_cart.get(int(row["item_id"]), 0)
            missing = int(row["quantity"]) - have
            already += min(int(row["quantity"]), have)
            for _copy in range(max(0, missing)):
                try:
                    # Same checks as ADD: deactivated items, the grade, its tier limits.
                    self.acquire_arsenal_item(user_id, int(row["item_id"]))
                    added += 1
                except (ValueError, PermissionError) as exc:
                    skipped.append(str(exc))
                    break
        if not added and skipped:
            raise ValueError(skipped[0])
        return {"added": added, "owned": already, "skipped": skipped}

    def create_plot(self, name, points, actor_id):
        name = str(name).strip()
        if not name:
            raise ValueError("Plot name is required.")
        _check_length(name, 100, "A plot name")
        polygon = normalize_polygon(points)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            if con.execute("SELECT 1 FROM map_plots WHERE LOWER(name)=LOWER(?)", (name,)).fetchone():
                raise ValueError(f'A plot named "{name}" already exists. Names are case-insensitive.')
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
        _check_length(name, 100, "A plot name")
        if color and not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise ValueError("Plot color must be a six-digit hex color (for example #FF69B4).")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            plot_id = int(plot_id)
            current_plot = con.execute("SELECT owner FROM map_plots WHERE id=?", (plot_id,)).fetchone()
            if not current_plot:
                raise ValueError("Plot not found.")
            if str(current_plot["owner"]).upper() != "LSH" and color:
                raise PermissionError("Plot colors can only be customized after the plot is conquered by LSH.")
            existing = con.execute(
                "SELECT id FROM map_plots WHERE LOWER(name)=LOWER(?) AND id<>?",
                (name, plot_id),
            ).fetchone()
            if existing:
                raise ValueError(f'A plot named "{name}" already exists. Names are case-insensitive.')
            cursor = con.execute(
                "UPDATE map_plots SET name=?, custom_color=?, updated_at=? "
                "WHERE id=? RETURNING id",
                (name, color or None, now_iso(), plot_id),
            )
            if not cursor.fetchone():
                raise ValueError("Plot not found.")

    def delete_plot(self, plot_id, actor_id):
        """Delete an unused plot without erasing mission or operation history."""
        plot_id = int(plot_id)
        with self.db.connect() as con:
            self._admin(con, actor_id)
            if not con.execute("SELECT 1 FROM map_plots WHERE id=?", (plot_id,)).fetchone():
                raise ValueError("Plot not found.")
            dependencies = (
                ("map_missions", "SELECT 1 FROM map_missions WHERE plot_id=? LIMIT 1"),
                ("operation_actions", "SELECT 1 FROM operation_actions WHERE plot_id=? LIMIT 1"),
                ("government_interventions", "SELECT 1 FROM government_interventions WHERE plot_id=? LIMIT 1"),
                ("map_plot_intel", "SELECT 1 FROM map_plot_intel WHERE plot_id=? LIMIT 1"),
            )
            for label, query in dependencies:
                if con.execute(query, (plot_id,)).fetchone():
                    raise ValueError(
                        f"This plot cannot be deleted because it has {label.replace('_', ' ')}. "
                        "Preserving operation history takes priority over deletion."
                    )
            con.execute(
                "DELETE FROM operation_plot_adjacency WHERE plot_id=? OR adjacent_plot_id=?",
                (plot_id, plot_id),
            )
            con.execute("DELETE FROM map_plots WHERE id=?", (plot_id,))

    def set_owner(self, plot_id, owner, actor_id):
        owner = str(owner).upper()
        if owner not in OWNERS:
            raise ValueError("Unknown territory owner.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                "UPDATE map_plots SET owner=?, custom_color=CASE WHEN ?='LSH' THEN custom_color ELSE NULL END, updated_at=? WHERE id=? RETURNING id",
                (owner, owner, now_iso(), int(plot_id)),
            )
            if not cursor.fetchone():
                raise ValueError("Plot not found.")
            con.execute("DELETE FROM map_plot_intel WHERE plot_id=?", (int(plot_id),))

    def create_mission(
        self, plot_id, title, description, danger, threats="", recommended_team="",
        intel="", rewards="", relocation_risk="LOW", actor_id=None, inferential_report="",
    ):
        title = str(title).strip()
        description = str(description).strip()
        danger, relocation_risk = str(danger).upper(), str(relocation_risk).upper()
        if not title or not description:
            raise ValueError("Mission title and description are required.")
        if danger not in RISKS or relocation_risk not in RISKS:
            raise ValueError("Danger and relocation risk must be LOW, MEDIUM, HIGH, or EXTREME.")
        parse_economy_rewards(rewards)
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
                    rewards,relocation_risk,inferential_report,created_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                (
                    int(plot_id), title, description, danger, str(threats).strip(),
                    str(recommended_team).strip(), str(intel).strip(),
                    str(rewards).strip(), relocation_risk, str(inferential_report).strip(),
                    actor_id, now_iso(),
                ),
            )
            return int(cursor.fetchone()[0])

    def mark_online(self, user_id):
        """Refresh the active-session heartbeat for a user."""
        with self.db.connect() as con:
            row = con.execute("SELECT active FROM users WHERE id=?", (int(user_id),)).fetchone()
            if not row or not row["active"]:
                return False
            con.execute("INSERT INTO user_presence(user_id,last_seen) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET last_seen=excluded.last_seen",
                        (int(user_id), float(time.time())))
            return True

    def heartbeat(self, user_id, stale_after=15):
        """10.24.1: the window's 5 s heartbeat in ONE transaction (it was three: mark online, read the
        account, list who's online — each a commit / round trip to the server).
        Returns (online user ids, the account as get_user gives it, or {} when it's gone)."""
        cutoff = float(time.time()) - max(15, int(stale_after))
        with self.db.connect() as con:
            account = con.execute(
                """SELECT id,username,display_name,rank,credit_grade,division,
                          clearance,role,active,discord_id
                   FROM users WHERE id=?""", (int(user_id),)).fetchone()
            account = dict(account) if account else {}
            if account.get("active"):
                con.execute("INSERT INTO user_presence(user_id,last_seen) VALUES(?,?) ON CONFLICT(user_id) "
                            "DO UPDATE SET last_seen=excluded.last_seen", (int(user_id), float(time.time())))
            online = {int(row["user_id"]) for row in con.execute(
                "SELECT p.user_id FROM user_presence p JOIN users u ON u.id=p.user_id WHERE u.active=1 AND p.last_seen>=?",
                (cutoff,)).fetchall()}
            return online, account

    # ------------------------------------------------------------------
    # 11.0.0 Phase 2: the operations map image lives in the database
    # ------------------------------------------------------------------
    def map_image_stamp(self):
        """A token that changes whenever the map image changes ("" for none):
        cheap, so the map can ask every refresh."""
        with self.db.connect() as con:
            row = con.execute("SELECT token FROM campaign_assets WHERE key='map_image'").fetchone()
        return str(row["token"]) if row else ""

    def map_image(self):
        """The map image's bytes (PNG or JPEG), or None before the GM sets one."""
        import base64
        with self.db.connect() as con:
            row = con.execute("SELECT data_b64 FROM campaign_assets WHERE key='map_image'").fetchone()
        return base64.b64decode(row["data_b64"]) if row else None

    def set_map_image(self, actor_id, data):
        """The GM sets the operations map image. Returns its new stamp."""
        import base64
        import uuid
        data = bytes(data or b"")
        if not any(data.startswith(magic) for magic, _kind in AVATAR_FORMATS):
            raise ValueError("The map image must be a PNG or JPEG file.")
        if len(data) > MAX_MAP_IMAGE_BYTES:
            raise ValueError(f"That image is too large (max {MAX_MAP_IMAGE_BYTES // (1024 * 1024)} MB).")
        token = uuid.uuid4().hex
        with self.db.connect() as con:
            self._admin(con, actor_id)
            con.execute(
                "INSERT INTO campaign_assets(key,data_b64,token,updated_at) VALUES('map_image',?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET data_b64=excluded.data_b64, token=excluded.token, "
                "updated_at=excluded.updated_at",
                (base64.b64encode(data).decode("ascii"), token, now_iso()))
        return token

    def online_user_ids(self, stale_after=120):
        cutoff = float(time.time()) - max(15, int(stale_after))
        with self.db.connect() as con:
            return {int(row["user_id"]) for row in con.execute(
                "SELECT p.user_id FROM user_presence p JOIN users u ON u.id=p.user_id WHERE u.active=1 AND p.last_seen>=?",
                (cutoff,)).fetchall()}

    def mark_offline(self, user_id):
        with self.db.connect() as con:
            con.execute("DELETE FROM user_presence WHERE user_id=?", (int(user_id),))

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
        _check_length(name, 60, "A squad name")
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
            if con.execute("SELECT 1 FROM operation_squads WHERE LOWER(name)=LOWER(?)", (name,)).fetchone():
                # Was a raw database error ("UNIQUE constraint failed").
                raise ValueError(f'A squad named "{name}" already exists.')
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
                self._add_conversation_member(con, chat_id, user_id)
            return squad_id

    def request_squad_join(self, squad_id, user_id, request_text):
        request_text = str(request_text).strip()
        if not request_text:
            raise ValueError("Write a short request message.")
        _check_length(request_text, 500, "A request message")
        with self.db.connect() as con:
            actor = con.execute(
                "SELECT active FROM users WHERE id=?", (int(user_id),)
            ).fetchone()
            if not actor or not actor["active"]:
                raise PermissionError("An active account is required to request squad membership.")
            if not con.execute("SELECT 1 FROM operation_squads WHERE id=?", (int(squad_id),)).fetchone():
                # Deleted while the list was open: was a raw database error.
                raise ValueError("That squad no longer exists.")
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
                """SELECT r.*,s.created_by AS reviewer,s.leader_id FROM squad_join_requests r
                   JOIN operation_squads s ON s.id=r.squad_id WHERE r.id=?""",
                (int(request_id),),
            ).fetchone()
            if not request or request["status"] != "PENDING":
                raise ValueError("Pending squad request not found.")
            actor = con.execute("SELECT role, active FROM users WHERE id=?", (int(actor_id),)).fetchone()
            # The creator, the squad's current leader or the GM: with only the
            # creator, a disabled creator left every request stuck forever.
            if not actor or not actor["active"] or not (
                    int(request["reviewer"]) == int(actor_id)
                    or int(request["leader_id"] or 0) == int(actor_id)
                    or is_admin_role(actor["role"])):
                raise PermissionError("Only the squad creator, its leader or the GM can review this request.")
            con.execute(
                "UPDATE squad_join_requests SET status=? WHERE id=?",
                ("APPROVED" if approve else "REJECTED", int(request_id)),
            )
            already = con.execute(
                "SELECT 1 FROM operation_squad_members WHERE squad_id=? AND user_id=?",
                (request["squad_id"], request["user_id"]),
            ).fetchone()
            if approve and not already:
                requester = con.execute("SELECT active FROM users WHERE id=?", (request["user_id"],)).fetchone()
                if not requester or not requester["active"]:
                    raise ValueError("That account is no longer active.")
                con.execute(
                    "INSERT INTO operation_squad_members(squad_id,user_id,joined_at) VALUES(?,?,?)",
                    (request["squad_id"], request["user_id"], now_iso()),
                )
                chat = con.execute(
                    "SELECT id FROM message_conversations WHERE squad_id=?",
                    (request["squad_id"],),
                ).fetchone()
                self._add_conversation_member(con, chat["id"], request["user_id"])

    def pending_squad_requests(self, actor_id):
        with self.db.connect() as con:
            return con.execute(
                """SELECT r.id,r.squad_id,r.request_text,s.name AS squad_name,
                          u.display_name
                   FROM squad_join_requests r
                   JOIN operation_squads s ON s.id=r.squad_id
                   JOIN users u ON u.id=r.user_id
                   WHERE r.status='PENDING' AND (s.created_by=? OR s.leader_id=? OR EXISTS (
                       SELECT 1 FROM users me WHERE me.id=? AND UPPER(me.role) IN ('ADMIN','MOON')))
                   ORDER BY r.id""",
                (int(actor_id), int(actor_id), int(actor_id)),
            ).fetchall()

    def request_to_join_operation(self, operation_id, user_id, request_text):
        request_text = str(request_text).strip()
        if not request_text:
            raise ValueError("Write a short request message.")
        _check_length(request_text, 500, "A request message")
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
                raise ValueError("You are already participating in this operation; join requests are disabled while assigned.")
            if con.execute(
                """SELECT 1 FROM operation_attendees a JOIN operations o ON o.id=a.operation_id
                   WHERE o.status='ACTIVE' AND a.user_id=? LIMIT 1""",
                (int(user_id),),
            ).fetchone():
                raise ValueError("You are already assigned to an active operation and cannot request to join another.")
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
            operation = con.execute("SELECT status FROM operations WHERE id=?",
                                    (int(request["operation_id"]),)).fetchone()
            if approve and (not operation or operation["status"] != "ACTIVE"):
                # A list left open after the close: the player got a seat in a
                # closed operation and 1 BP that carried into the next one.
                # (The request then drops off the list: it only shows active operations.)
                raise ValueError("That operation has already closed.")
            con.execute(
                "UPDATE operation_join_requests SET status=? WHERE id=?",
                ("APPROVED" if approve else "REJECTED", int(request_id)),
            )
            attending = con.execute(
                "SELECT 1 FROM operation_attendees WHERE operation_id=? AND user_id=?",
                (request["operation_id"], request["user_id"]),
            ).fetchone()
            if approve and not attending:   # added meanwhile: no 2nd seat / point
                user = con.execute(
                    "SELECT role,active FROM users WHERE id=?", (request["user_id"],)
                ).fetchone()
                if not user or not user["active"]:
                    raise ValueError("That account is no longer active.")
                # Same rule as START OPERATION: only ADMIN plays without BP. MOON
                # (the stealth operator) gets BP like a player; joining late used
                # to give it none, which also gave it away.
                receives_points = str(user["role"]).upper() != "ADMIN"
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
            # Remember it, so a request to come back is refused for everyone
            # (an original attendee could leave and rejoin for another point).
            if not con.execute(
                "SELECT 1 FROM operation_join_requests WHERE operation_id=? AND user_id=? AND status='APPROVED'",
                (operation["id"], int(user_id)),
            ).fetchone():
                con.execute(
                    "INSERT INTO operation_join_requests(operation_id,user_id,request_text,status,created_at) "
                    "VALUES(?,?,?,'APPROVED',?)",
                    (operation["id"], int(user_id), "(left the operation)", now_iso()),
                )
            con.execute(
                "UPDATE operation_join_requests SET status='REJECTED' WHERE operation_id=? AND user_id=? "
                "AND status='PENDING'", (operation["id"], int(user_id)),
            )

    def create_group_chat(self, name, creator_id, member_ids):
        name = str(name).strip()
        members = set(map(int, member_ids)) | {int(creator_id)}
        if not name or len(members) < 2:
            raise ValueError("A group needs a name and at least one other user.")
        _check_length(name, 60, "A group name")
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
                self._add_conversation_member(con, conversation_id, user_id)
            return conversation_id

    def leave_conversation(self, conversation_id, user_id):
        """Leave a GROUP or SQUAD channel; direct messages cannot be left independently."""
        with self.db.connect() as con:
            conversation = con.execute(
                "SELECT id,conversation_type,squad_id FROM message_conversations WHERE id=?",
                (int(conversation_id),),
            ).fetchone()
            if not conversation:
                raise ValueError("Conversation not found.")
            kind = str(conversation["conversation_type"])
            if kind not in ("GROUP", "SQUAD"):
                raise ValueError("Direct messages cannot be left from this menu.")
            member = con.execute(
                "DELETE FROM conversation_members WHERE conversation_id=? AND user_id=? RETURNING user_id",
                (int(conversation_id), int(user_id)),
            ).fetchone()
            if not member:
                raise PermissionError("You are not a member of this conversation.")
            con.execute("DELETE FROM typing_presence WHERE conversation_id=? AND user_id=?",
                        (int(conversation_id), int(user_id)))
            if kind == "SQUAD" and conversation["squad_id"] is not None:
                squad_id = int(conversation["squad_id"])
                con.execute("DELETE FROM operation_squad_members WHERE squad_id=? AND user_id=?", (squad_id, int(user_id)))
                squad = con.execute("SELECT leader_id FROM operation_squads WHERE id=?", (squad_id,)).fetchone()
                remaining = con.execute(
                    "SELECT user_id FROM operation_squad_members WHERE squad_id=? ORDER BY joined_at,user_id",
                    (squad_id,),
                ).fetchall()
                if not remaining:
                    # The last one out: the squad, its chat and its messages go
                    # (this used to fail on the messages still pointing at it).
                    OperationService._purge_squad(con, squad_id)
                elif squad and int(squad["leader_id"]) == int(user_id):
                    con.execute("UPDATE operation_squads SET leader_id=? WHERE id=?", (int(remaining[0]["user_id"]), squad_id))
            elif not con.execute("SELECT 1 FROM conversation_members WHERE conversation_id=? LIMIT 1",
                                 (int(conversation_id),)).fetchone():
                # Nobody is left to read it: don't keep the group forever.
                OperationService._purge_conversation(con, int(conversation_id))

    def delete_conversation(self, conversation_id, actor_id):
        """Delete a group as its creator, or a squad as its leader; admins may delete either."""
        with self.db.connect() as con:
            conversation = con.execute(
                "SELECT id,conversation_type,created_by,squad_id FROM message_conversations WHERE id=?",
                (int(conversation_id),),
            ).fetchone()
            if not conversation or conversation["conversation_type"] not in ("GROUP", "SQUAD"):
                raise ValueError("Only group chats and squads can be deleted here.")
            actor = con.execute("SELECT role,active FROM users WHERE id=?", (int(actor_id),)).fetchone()
            if not actor or not actor["active"]:
                raise PermissionError("An active account is required.")
            admin = is_admin_role(actor["role"])
            if conversation["conversation_type"] == "GROUP":
                allowed = admin or int(conversation["created_by"]) == int(actor_id)
            else:
                squad = con.execute("SELECT leader_id FROM operation_squads WHERE id=?", (conversation["squad_id"],)).fetchone()
                allowed = admin or (squad and int(squad["leader_id"]) == int(actor_id))
            if not allowed:
                raise PermissionError("Only the group creator, squad leader, or an administrator can delete it.")
            if conversation["conversation_type"] == "SQUAD" and conversation["squad_id"] is not None:
                OperationService._purge_squad(con, int(conversation["squad_id"]))
            else:
                OperationService._purge_conversation(con, int(conversation_id))

    @staticmethod
    def _purge_conversation(con, conversation_id):
        """Remove a chat and everything pointing at it. typing_presence too: a
        "typing..." row left by someone who closed the app mid-message used
        to make the chat impossible to delete."""
        for table in ("typing_presence", "conversation_read_state", "conversation_members"):
            con.execute(f"DELETE FROM {table} WHERE conversation_id=?", (int(conversation_id),))
        OperationService._delete_message_children(con, "conversation_id=?", (int(conversation_id),))
        con.execute("DELETE FROM user_messages WHERE conversation_id=?", (int(conversation_id),))
        con.execute("DELETE FROM message_conversations WHERE id=?", (int(conversation_id),))

    @staticmethod
    def _purge_squad(con, squad_id):
        """Remove a squad, its join requests and every chat tied to it (safe
        even if an older DB has more than one)."""
        con.execute("DELETE FROM squad_join_requests WHERE squad_id=?", (int(squad_id),))
        con.execute("DELETE FROM operation_squad_members WHERE squad_id=?", (int(squad_id),))
        for row in con.execute("SELECT id FROM message_conversations WHERE squad_id=?", (int(squad_id),)).fetchall():
            OperationService._purge_conversation(con, int(row["id"]))
        con.execute("DELETE FROM operation_squads WHERE id=?", (int(squad_id),))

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
                self._add_conversation_member(con, conversation_id, member)
            return conversation_id

    def conversations(self, user_id):
        with self.db.connect() as con:
            return con.execute(
                """SELECT c.id,c.conversation_type,c.name,c.created_by,c.squad_id,
                          (SELECT u.display_name FROM conversation_members other
                           JOIN users u ON u.id=other.user_id
                           WHERE other.conversation_id=c.id AND other.user_id<>?
                           ORDER BY other.user_id LIMIT 1) AS dm_name,
                          (SELECT u.id FROM conversation_members other
                           JOIN users u ON u.id=other.user_id
                           WHERE other.conversation_id=c.id AND other.user_id<>?
                           ORDER BY other.user_id LIMIT 1) AS dm_user_id
                          ,(SELECT m.created_at FROM user_messages m
                            WHERE m.conversation_id=c.id ORDER BY m.id DESC LIMIT 1) AS last_message_at
                   FROM conversation_members mine
                   JOIN message_conversations c ON c.id=mine.conversation_id
                   WHERE mine.user_id=? ORDER BY c.id DESC""",
                (int(user_id), int(user_id), int(user_id)),
            ).fetchall()

    @staticmethod
    def _latest_visible_message_id(con, user_id):
        return int(con.execute(
            """SELECT COALESCE(MAX(m.id),0) FROM user_messages m
               JOIN conversation_members cm ON cm.conversation_id=m.conversation_id
               WHERE cm.user_id=?""",
            (int(user_id),),
        ).fetchone()[0] or 0)

    def activity_snapshot(self, user_id):
        """Cheap change detector for badges: 3 small queries, 1 connection.

        Clients compare the ids with what they saw last and only download
        lists when something actually changed.
        """
        with self.db.connect() as con:
            latest_message = self._latest_visible_message_id(con, user_id)
            row = con.execute(
                """SELECT COALESCE(MAX(id),0) AS latest,
                          COALESCE(SUM(CASE WHEN read_at IS NULL THEN 1 ELSE 0 END),0) AS unread
                   FROM user_notifications WHERE user_id=?""",
                (int(user_id),),
            ).fetchone()
            chats = con.execute(
                "SELECT COUNT(*) AS n, COALESCE(MAX(conversation_id),0) AS latest FROM conversation_members WHERE user_id=?",
                (int(user_id),),
            ).fetchone()
            snapshot = {
                "latest_message_id": latest_message,
                "latest_notification_id": int(row["latest"] or 0),
                "unread_notifications": int(row["unread"] or 0),
                # 10.24.1: the chats you're in (a new group with no message yet never showed up)
                "chats": f"{int(chats['n'] or 0)}:{int(chats['latest'] or 0)}",
                "live_battle": None,
            }
            try:
                snapshot["live_battle"] = self._battle_service().live_battle_on(con, user_id)
            except PermissionError:
                pass
            return snapshot

    def _battle_service(self):
        """The battle service of the database's system (read once: it never changes)."""
        service = getattr(self, "_battles", None)
        if service is None:
            service = self._battles = systems.battle_service(self.db)
        return service

    def message_poll(self, user_id, conversation_id=None, after_id=0, known_latest=None,
                     known_reactions=None, mark_read=True):
        """Everything the open chat needs per tick, on one connection.

        ``mark_read=False`` (the window is not the active one) returns the same
        data but leaves the chat unread.

        When nothing new exists anywhere (``known_latest`` unchanged) this is
        just the change check plus the typing lookup.
        """
        user_id = int(user_id)
        with self.db.connect() as con:
            latest = self._latest_visible_message_id(con, user_id)
            changed = known_latest is None or int(known_latest) != latest
            result = {"latest_message_id": latest, "messages": [], "unread": None, "typing": [],
                      "reactions_token": None, "reactions": None}
            if conversation_id is not None:
                conversation_id = int(conversation_id)
                if not con.execute(
                    "SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?",
                    (conversation_id, user_id),
                ).fetchone():
                    raise PermissionError("You are not a member of this conversation.")
                if changed:
                    rows = con.execute(
                        """SELECT m.id,m.sender_id,m.message_text,m.created_at,u.display_name
                           FROM user_messages m JOIN users u ON u.id=m.sender_id
                           WHERE m.conversation_id=? AND m.id>?
                           ORDER BY m.id LIMIT 100""",
                        (conversation_id, int(after_id)),
                    ).fetchall()
                    result["messages"] = self._decorate_messages(con, rows, user_id)
                    if rows and mark_read:
                        con.execute(
                            """INSERT INTO conversation_read_state(
                                   conversation_id,user_id,last_read_message_id,updated_at)
                               VALUES(?,?,?,?)
                               ON CONFLICT(conversation_id,user_id) DO UPDATE SET
                                   last_read_message_id=excluded.last_read_message_id,
                                   updated_at=excluded.updated_at""",
                            (conversation_id, user_id, int(rows[-1]["id"]), now_iso()),
                        )
                token = self._reactions_token(con, conversation_id)
                result["reactions_token"] = token
                if known_reactions is not None and token != known_reactions:
                    recent = [int(row["id"]) for row in con.execute(
                        "SELECT id FROM user_messages WHERE conversation_id=? ORDER BY id DESC LIMIT 300",
                        (conversation_id,),
                    ).fetchall()]
                    result["reactions"] = self._reaction_summary(con, recent, user_id)
                result["typing"] = con.execute(
                    """SELECT u.display_name FROM typing_presence t JOIN users u ON u.id=t.user_id
                       WHERE t.conversation_id=? AND t.user_id<>? AND t.updated_at>=?
                       ORDER BY lower(u.display_name)""",
                    (conversation_id, user_id,
                     (datetime.now(timezone.utc) - timedelta(seconds=8)).isoformat(timespec="seconds")),
                ).fetchall()
            if changed:
                result["unread"] = self._unread_summaries(con, user_id)
            return result

    def conversation_unread_summaries(self, user_id):
        with self.db.connect() as con:
            return self._unread_summaries(con, user_id)

    @staticmethod
    def _unread_summaries(con, user_id):
        # The newest message is the highest id: MAX(created_at) compared the
        # senders' local times as text, so in a Brazil-Florida chat it could
        # pick an older message.
        rows = con.execute(
            """SELECT cm.conversation_id,COUNT(m.id) AS unread_count,
                      MAX(m.id) AS latest_unread_id
               FROM conversation_members cm
               LEFT JOIN conversation_read_state rs
                 ON rs.conversation_id=cm.conversation_id AND rs.user_id=cm.user_id
               LEFT JOIN user_messages m
                 ON m.conversation_id=cm.conversation_id
                AND m.id>COALESCE(rs.last_read_message_id,0)
                AND m.sender_id<>cm.user_id
               WHERE cm.user_id=?
               GROUP BY cm.conversation_id""",
            (int(user_id),),
        ).fetchall()
        latest_ids = [int(row["latest_unread_id"]) for row in rows if row["latest_unread_id"]]
        times = {}
        if latest_ids:
            placeholders = ",".join("?" for _ in latest_ids)
            times = {int(row["id"]): row["created_at"] for row in con.execute(
                f"SELECT id, created_at FROM user_messages WHERE id IN ({placeholders})", latest_ids,
            ).fetchall()}
        return {
            int(row["conversation_id"]): {
                "unread_count": int(row["unread_count"] or 0),
                "latest_unread_at": times.get(int(row["latest_unread_id"] or 0)),
            }
            for row in rows
        }

    def mark_conversation_read(self, conversation_id, user_id):
        with self.db.connect() as con:
            if not con.execute(
                "SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?",
                (int(conversation_id), int(user_id)),
            ).fetchone():
                raise PermissionError("You are not a member of this conversation.")
            last_message = con.execute(
                "SELECT COALESCE(MAX(id),0) FROM user_messages WHERE conversation_id=?",
                (int(conversation_id),),
            ).fetchone()[0]
            con.execute(
                """INSERT INTO conversation_read_state(
                       conversation_id,user_id,last_read_message_id,updated_at)
                   VALUES(?,?,?,?)
                   ON CONFLICT(conversation_id,user_id) DO UPDATE SET
                       last_read_message_id=excluded.last_read_message_id,
                       updated_at=excluded.updated_at""",
                (int(conversation_id), int(user_id), int(last_message), now_iso()),
            )
            return int(last_message)

    def conversation_members(self, conversation_id, viewer_id):
        """Return roster details only when the requesting user belongs to the channel."""
        with self.db.connect() as con:
            allowed = con.execute(
                "SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?",
                (int(conversation_id), int(viewer_id)),
            ).fetchone()
            if not allowed:
                raise PermissionError("You are not a member of this conversation.")
            return con.execute(
                """SELECT u.id, u.username, u.display_name, u.division, u.rank
                   FROM conversation_members cm JOIN users u ON u.id=cm.user_id
                   WHERE cm.conversation_id=? ORDER BY lower(u.display_name), lower(u.username)""",
                (int(conversation_id),),
            ).fetchall()

    @staticmethod
    def _delete_message_children(con, where_sql, params):
        """Attachments and reactions go before the messages they belong to."""
        for table in ("message_attachments", "message_reactions"):
            con.execute(
                f"DELETE FROM {table} WHERE message_id IN (SELECT id FROM user_messages WHERE {where_sql})",
                tuple(params),
            )

    def send_message(self, conversation_id, sender_id, message, attachments=()):
        """Send text and/or up to 4 files (8 MB each). Returns the message id.

        ``attachments`` items: file_name, mime_type, data_b64 and optionally
        thumb_b64 (a small preview the chat shows without downloading)."""
        message = str(message or "").strip()
        attachments = list(attachments or [])
        if len(attachments) > MAX_ATTACHMENTS:
            raise ValueError(f"At most {MAX_ATTACHMENTS} files per message.")
        if (not message and not attachments) or len(message) > 4000:
            raise ValueError("Messages must contain 1 to 4000 characters.")
        cleaned = []
        for item in attachments:
            data_b64 = str(item.get("data_b64") or "")
            size = len(data_b64) * 3 // 4
            if not data_b64 or size > MAX_ATTACHMENT_BYTES:
                raise ValueError("Each file must be under 8 MB.")
            name = str(item.get("file_name") or "file").replace("\\", "/").split("/")[-1][:120] or "file"
            cleaned.append((name, str(item.get("mime_type") or "application/octet-stream")[:100],
                            int(item.get("size_bytes") or size), str(item.get("thumb_b64") or "")[:200_000],
                            data_b64))
        with self.db.connect() as con:
            if not con.execute(
                "SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?",
                (int(conversation_id), int(sender_id)),
            ).fetchone():
                raise PermissionError("You are not a member of this conversation.")
            message_id = int(con.execute(
                "INSERT INTO user_messages(conversation_id,sender_id,message_text,created_at) VALUES(?,?,?,?) RETURNING id",
                (int(conversation_id), int(sender_id), message, now_iso()),
            ).fetchone()[0])
            for name, mime, size, thumb, data_b64 in cleaned:
                con.execute(
                    "INSERT INTO message_attachments(message_id,file_name,mime_type,size_bytes,thumb_b64,data_b64,created_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (message_id, name, mime, size, thumb, data_b64, now_iso()),
                )
            preview = message[:240] or ("📎 " + ", ".join(entry[0] for entry in cleaned))[:240]
            sender = con.execute("SELECT display_name FROM users WHERE id=?", (int(sender_id),)).fetchone()
            for member in con.execute("SELECT user_id FROM conversation_members WHERE conversation_id=? AND user_id<>?", (int(conversation_id), int(sender_id))).fetchall():
                con.execute(
                    "INSERT INTO user_notifications(user_id,title,body,category,created_at,actor_id) "
                    "VALUES(?,?,?,?,?,?)",
                    (int(member["user_id"]), f"Message from {sender['display_name']}", preview, "MESSAGE", now_iso(),
                     int(sender_id)),
                )
            return message_id

    @staticmethod
    def _require_member(con, conversation_id, user_id):
        if not con.execute(
            "SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?",
            (int(conversation_id), int(user_id)),
        ).fetchone():
            raise PermissionError("You are not a member of this conversation.")

    @staticmethod
    def _reaction_summary(con, message_ids, viewer_id):
        """message_id -> [{emoji, count, mine, names}] for the given messages."""
        ids = [int(value) for value in message_ids]
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        summary = {}
        for row in con.execute(
            f"""SELECT r.message_id, r.emoji, r.user_id, u.display_name FROM message_reactions r
                JOIN users u ON u.id=r.user_id WHERE r.message_id IN ({placeholders})
                ORDER BY r.created_at, r.user_id""",
            ids,
        ).fetchall():
            entries = summary.setdefault(int(row["message_id"]), [])
            entry = next((item for item in entries if item["emoji"] == row["emoji"]), None)
            if entry is None:
                entry = {"emoji": row["emoji"], "count": 0, "mine": False, "names": []}
                entries.append(entry)
            entry["count"] += 1
            entry["names"].append(row["display_name"])
            entry["mine"] = entry["mine"] or int(row["user_id"]) == int(viewer_id)
        return summary

    def _decorate_messages(self, con, rows, viewer_id):
        """Plain dicts with their attachments (metadata + preview) and reactions."""
        messages = [dict(row) for row in rows]
        ids = [int(message["id"]) for message in messages]
        attachments = {}
        if ids:
            placeholders = ",".join("?" for _ in ids)
            for row in con.execute(
                f"""SELECT id,message_id,file_name,mime_type,size_bytes,thumb_b64
                    FROM message_attachments WHERE message_id IN ({placeholders}) ORDER BY id""",
                ids,
            ).fetchall():
                attachments.setdefault(int(row["message_id"]), []).append(dict(row))
        reactions = self._reaction_summary(con, ids, viewer_id)
        for message in messages:
            message["attachments"] = attachments.get(int(message["id"]), [])
            message["reactions"] = reactions.get(int(message["id"]), [])
        return messages

    @staticmethod
    def _reactions_token(con, conversation_id):
        row = con.execute(
            """SELECT COUNT(*) AS total, COALESCE(MAX(r.created_at),'') AS latest
               FROM message_reactions r JOIN user_messages m ON m.id=r.message_id
               WHERE m.conversation_id=?""",
            (int(conversation_id),),
        ).fetchone()
        return f"{row['total']}:{row['latest']}"

    def toggle_reaction(self, message_id, user_id, emoji):
        """Add the reaction, or take it back when it is already yours."""
        if emoji not in REACTIONS:
            raise ValueError("Unknown reaction.")
        with self.db.connect() as con:
            row = con.execute("SELECT conversation_id FROM user_messages WHERE id=?", (int(message_id),)).fetchone()
            if not row:
                raise ValueError("That message no longer exists.")
            self._require_member(con, row["conversation_id"], user_id)
            exists = con.execute(
                "SELECT 1 FROM message_reactions WHERE message_id=? AND user_id=? AND emoji=?",
                (int(message_id), int(user_id), emoji),
            ).fetchone()
            if exists:
                con.execute(
                    "DELETE FROM message_reactions WHERE message_id=? AND user_id=? AND emoji=?",
                    (int(message_id), int(user_id), emoji),
                )
            else:
                # UTC: the reactions token compares these as text, and local
                # offsets (Brazil vs Florida) made a new reaction look older.
                con.execute(
                    "INSERT INTO message_reactions(message_id,user_id,emoji,created_at) VALUES(?,?,?,?)",
                    (int(message_id), int(user_id), emoji, datetime.now(timezone.utc).isoformat(timespec="seconds")),
                )
            return self._reaction_summary(con, [message_id], user_id).get(int(message_id), [])

    def attachment_data(self, attachment_id, user_id):
        """The full file of one attachment (members of the chat only)."""
        with self.db.connect() as con:
            row = con.execute(
                """SELECT a.file_name, a.mime_type, a.data_b64, m.conversation_id
                   FROM message_attachments a JOIN user_messages m ON m.id=a.message_id WHERE a.id=?""",
                (int(attachment_id),),
            ).fetchone()
            if not row:
                raise ValueError("That file no longer exists.")
            self._require_member(con, row["conversation_id"], user_id)
            return {"file_name": row["file_name"], "mime_type": row["mime_type"], "data_b64": row["data_b64"]}

    def messages(self, conversation_id, user_id, limit=100):
        with self.db.connect() as con:
            if not con.execute(
                "SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?",
                (int(conversation_id), int(user_id)),
            ).fetchone():
                raise PermissionError("You are not a member of this conversation.")
            rows = con.execute(
                """SELECT m.id,m.sender_id,m.message_text,m.created_at,u.display_name
                   FROM user_messages m JOIN users u ON u.id=m.sender_id
                   WHERE m.conversation_id=? ORDER BY m.id DESC LIMIT ?""",
                (int(conversation_id), max(1, min(int(limit), 300))),
            ).fetchall()[::-1]
            return self._decorate_messages(con, rows, user_id)

    def messages_after(self, conversation_id, user_id, after_id):
        with self.db.connect() as con:
            if not con.execute(
                "SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?",
                (int(conversation_id), int(user_id)),
            ).fetchone():
                raise PermissionError("You are not a member of this conversation.")
            rows = con.execute(
                """SELECT m.id,m.sender_id,m.message_text,m.created_at,u.display_name
                   FROM user_messages m JOIN users u ON u.id=m.sender_id
                   WHERE m.conversation_id=? AND m.id>?
                   ORDER BY m.id LIMIT 100""",
                (int(conversation_id), int(after_id)),
            ).fetchall()
            return self._decorate_messages(con, rows, user_id)

    def purge_expired_messages(self):
        with self.db.connect() as con:
            if self.db.is_postgres:
                expired = "created_at::timestamptz < NOW() - INTERVAL '30 days'"
            else:
                expired = "julianday(created_at)<julianday('now','-30 days')"
            self._delete_message_children(con, expired, ())
            con.execute(f"DELETE FROM user_messages WHERE {expired}")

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
            result["manual_recon_done"] = bool(con.execute(
                "SELECT 1 FROM operation_actions WHERE operation_id=? AND action='MANUAL_RECON' LIMIT 1",
                (result["id"],),
            ).fetchone())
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
            result["leader_npc"] = con.execute(
                "SELECT id,name AS display_name FROM operation_npcs WHERE id=?",
                (result.get("leader_npc_id"),),
            ).fetchone() if result.get("leader_npc_id") else None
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

    def start_operation(self, title, user_ids, actor_id, squad_ids=(), excluded_user_ids=(), leader_id=None, leader_npc_id=None,
                        auto_mission_template_id=None, manual_mission_template_id=None):
        title = str(title).strip()
        selected = set(int(user_id) for user_id in user_ids)
        excluded = {int(user_id) for user_id in excluded_user_ids}
        selected_squads = set(map(int, squad_ids))
        if not title:
            raise ValueError("Operation name is required.")
        _check_length(title, 120, "The operation name")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            if con.execute("SELECT 1 FROM operations WHERE status='ACTIVE'").fetchone():
                raise ValueError("Close the active operation before starting another.")
            previous_auto_row = con.execute(
                "SELECT id,auto_mission_id,manual_mission_template_id FROM operations WHERE status='CLOSED' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            previous_operation_id = int(previous_auto_row["id"]) if previous_auto_row else None
            previous_auto_mission_id = (
                int(previous_auto_row["auto_mission_id"])
                if previous_auto_row and previous_auto_row["auto_mission_id"] is not None else None
            )
            # BP is an operation allowance, never a persistent wallet. Clear any
            # balances left by older builds before awarding this operation's points.
            con.execute("UPDATE operation_points SET balance=0 WHERE balance<>0")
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
            if leader_npc_id is not None:
                npc = con.execute("SELECT id FROM operation_npcs WHERE id=?", (int(leader_npc_id),)).fetchone()
                if not npc:
                    raise ValueError("The selected NPC leader was not found.")
                if leader_id is not None:
                    raise ValueError("Choose either a player leader or an NPC leader, not both.")
            cursor = con.execute(
                "INSERT INTO operations(title,created_by,created_at,leader_id,leader_npc_id) VALUES(?,?,?,?,?) RETURNING id",
                (title, actor_id, now_iso(), int(leader_id) if leader_id is not None else None,
                 int(leader_npc_id) if leader_npc_id is not None else None),
            )
            operation_id = int(cursor.fetchone()[0])
            settings = self._settings(con)
            # Completed missions leave the active map once both conquest and extraction are done.
            resolved_manual_templates = con.execute(
                """SELECT DISTINCT m.template_id FROM map_missions m JOIN map_plots p ON p.id=m.plot_id
                   JOIN map_mission_intel mi ON mi.mission_id=m.id
                   WHERE m.active=1 AND m.completed_at IS NOT NULL AND p.owner='LSH'
                     AND m.extracted_at IS NOT NULL AND mi.recon_type='MANUAL' AND m.template_id IS NOT NULL"""
            ).fetchall()
            con.execute(
                """UPDATE map_missions SET active=0 WHERE active=1 AND completed_at IS NOT NULL
                   AND extracted_at IS NOT NULL AND plot_id IN (SELECT id FROM map_plots WHERE owner='LSH')"""
            )
            for template_row in resolved_manual_templates:
                con.execute(
                    "UPDATE operation_mission_bank SET archived_at=COALESCE(archived_at,?) WHERE id=?",
                    (now_iso(), template_row["template_id"]),
                )
            for mission in con.execute(
                "SELECT id,plot_id,relocation_risk FROM map_missions WHERE active=1 AND recon_count>0 AND completed_at IS NULL"
            ).fetchall():
                risk = str(mission["relocation_risk"]).upper()
                chance = settings.get(RISK_CHANCE_KEYS.get(risk, "relocation_high_chance"), 75)
                if random.randrange(100) < chance:
                    is_manual = bool(con.execute(
                        "SELECT 1 FROM map_mission_intel WHERE mission_id=? AND recon_type='MANUAL' LIMIT 1",
                        (mission["id"],),
                    ).fetchone())
                    if is_manual:
                        # A manually reconned mission is spent: it disappears entirely
                        # on relocation and its template is retired, never re-instantiated.
                        con.execute(
                            "UPDATE map_missions SET active=0,relocated_at=?,last_relocation_operation_id=? WHERE id=? AND active=1",
                            (now_iso(), operation_id, mission["id"]),
                        )
                        con.execute("DELETE FROM map_mission_intel WHERE mission_id=?", (mission["id"],))
                        con.execute("DELETE FROM operation_mission_reports WHERE mission_id=?", (mission["id"],))
                        continue
                    # Automatic missions move to another eligible neutral plot.
                    destination_rows = con.execute(
                        """SELECT p.id,p.polygon_json FROM map_plots p LEFT JOIN map_missions m
                           ON m.plot_id=p.id AND m.active=1
                           WHERE m.id IS NULL AND p.owner='NEUTRAL' AND p.id<>?
                           ORDER BY p.id""", (mission["plot_id"],)
                    ).fetchall()
                    destinations = []
                    for destination_row in destination_rows:
                        destination_plot = {"id": int(destination_row["id"]),
                                            "polygon": stored_polygon(destination_row["polygon_json"])}
                        try:
                            self._require_adjacent(con, destination_plot)
                            destinations.append(destination_plot)
                        except ValueError:
                            continue
                    if destinations:
                        target = random.choice(destinations)
                        con.execute(
                            """UPDATE map_missions SET plot_id=?,relocation_risk='LOW',recon_count=0,
                               last_auto_recon_operation_id=NULL,relocated_at=?,last_relocation_operation_id=?
                               WHERE id=? AND active=1""",
                            (target["id"], now_iso(), operation_id, mission["id"]),
                        )
                        con.execute("DELETE FROM map_mission_intel WHERE mission_id=?", (mission["id"],))
                        con.execute("DELETE FROM operation_mission_reports WHERE mission_id=?", (mission["id"],))
                    else:
                        next_risk = RISKS[min(RISKS.index(risk) + 1, len(RISKS) - 1)]
                        con.execute("UPDATE map_missions SET relocation_risk=? WHERE id=? AND active=1",
                                    (next_risk, mission["id"]))
                else:
                    next_risk = RISKS[min(RISKS.index(risk) + 1, len(RISKS) - 1)]
                    con.execute(
                        "UPDATE map_missions SET relocation_risk=? WHERE id=? AND active=1",
                        (next_risk, mission["id"]),
                    )
            for user in valid:
                user_id = int(user["id"])
                # MOON is a stealth operator: keep administrator powers, but
                # award normal operation BP exactly as for an ordinary player.
                pays = str(user["role"]).upper() != "ADMIN"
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
                "SELECT id FROM map_plots WHERE owner='NEUTRAL' ORDER BY id"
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
                plot = {"id": int(plot_row["id"]), "polygon": stored_polygon(plot_row["polygon_json"])}
                try:
                    self._require_adjacent(con, plot)
                    available_plots.append(plot)
                except ValueError:
                    continue
            auto_mission_id = None
            # Mission Bank entries are templates, not map placements. An operation
            # has one automatic mission at most and one hidden manual candidate at most.
            # Normalize legacy/excess active placements so an operation has one AUTO,
            # at most one carried MANUAL, plus completed missions with pending objectives.
            manual_keep_row = con.execute(
                """SELECT m.id FROM map_missions m JOIN map_mission_intel mi ON mi.mission_id=m.id
                   WHERE m.active=1 AND m.completed_at IS NULL AND mi.recon_type='MANUAL'
                     AND mi.visible_from_operation_id<=?
                   ORDER BY m.id DESC LIMIT 1""",
                (operation_id,),
            ).fetchone()
            manual_keep_id = int(manual_keep_row["id"]) if manual_keep_row else None
            auto_keep_id = None
            if previous_auto_mission_id is not None:
                previous_auto = con.execute(
                    """SELECT m.id,m.plot_id,m.active,m.completed_at,p.owner,p.polygon_json
                       FROM map_missions m JOIN map_plots p ON p.id=m.plot_id WHERE m.id=?""",
                    (previous_auto_mission_id,),
                ).fetchone()
                if (previous_auto and previous_auto["active"] and not previous_auto["completed_at"]
                        and previous_auto["owner"] == "NEUTRAL" and previous_auto_mission_id != manual_keep_id):
                    previous_plot = {"id": int(previous_auto["plot_id"]),
                                     "polygon": stored_polygon(previous_auto["polygon_json"])}
                    try:
                        self._require_adjacent(con, previous_plot)
                        auto_keep_id = previous_auto_mission_id
                    except ValueError:
                        auto_keep_id = None
            if auto_keep_id is None:
                candidate_rows = con.execute(
                    """SELECT m.id,m.plot_id,p.polygon_json FROM map_missions m
                       JOIN map_plots p ON p.id=m.plot_id
                       WHERE m.active=1 AND m.completed_at IS NULL AND p.owner='NEUTRAL'
                         AND NOT EXISTS (SELECT 1 FROM map_mission_intel mi
                           WHERE mi.mission_id=m.id AND mi.recon_type='MANUAL'
                             AND mi.visible_from_operation_id<=?)
                       ORDER BY m.id""",
                    (operation_id,),
                ).fetchall()
                eligible_existing = []
                for candidate_row in candidate_rows:
                    candidate_plot = {"id": int(candidate_row["plot_id"]),
                                      "polygon": stored_polygon(candidate_row["polygon_json"])}
                    try:
                        self._require_adjacent(con, candidate_plot)
                        eligible_existing.append(int(candidate_row["id"]))
                    except ValueError:
                        continue
                if eligible_existing:
                    auto_keep_id = random.choice(eligible_existing)
            keep_ids = {value for value in (auto_keep_id, manual_keep_id) if value is not None}
            if keep_ids:
                placeholders = ",".join("?" for _ in keep_ids)
                con.execute(
                    f"UPDATE map_missions SET active=0 WHERE active=1 AND completed_at IS NULL AND id NOT IN ({placeholders})",
                    list(keep_ids),
                )
            else:
                con.execute("UPDATE map_missions SET active=0 WHERE active=1 AND completed_at IS NULL")

            bank = con.execute("""SELECT b.* FROM operation_mission_bank b
                WHERE b.archived_at IS NULL
                  AND NOT EXISTS (SELECT 1 FROM map_missions m WHERE m.template_id=b.id AND m.active=1)
                ORDER BY b.id""").fetchall()
            bank_by_id = {int(row["id"]): row for row in bank}
            if auto_mission_template_id is not None:
                auto_mission_template_id = int(auto_mission_template_id)
                if auto_mission_template_id not in bank_by_id:
                    raise ValueError("The selected automatic mission is unavailable or already assigned to a plot.")
            if manual_mission_template_id not in (None, 0):
                manual_mission_template_id = int(manual_mission_template_id)
                if manual_mission_template_id not in bank_by_id:
                    raise ValueError("The selected manual mission is unavailable or already assigned to a plot.")
                if manual_mission_template_id == auto_mission_template_id:
                    raise ValueError("Automatic and manual missions must use different templates.")

            previous_manual_action = None
            if previous_operation_id is not None:
                previous_manual_action = con.execute(
                    "SELECT user_id FROM operation_actions WHERE operation_id=? AND action='MANUAL_RECON' ORDER BY id DESC LIMIT 1",
                    (previous_operation_id,),
                ).fetchone()
            deferred_template_id = None
            if previous_manual_action:
                previous_manual_template_id = (
                    int(previous_auto_row["manual_mission_template_id"])
                    if previous_auto_row["manual_mission_template_id"] is not None else None
                )
                if previous_manual_template_id not in (None, 0) and previous_manual_template_id in bank_by_id:
                    deferred_template_id = previous_manual_template_id
                elif previous_manual_template_id != 0:
                    # None, or the GM deleted / used the stored template since:
                    # the recon was paid for, so it still finds a free mission
                    # (a deleted template used to leave it with nothing).
                    deferred_candidates = [row for row in bank
                                           if int(row["id"]) != int(auto_mission_template_id or -1)]
                    if deferred_candidates:
                        deferred_template_id = int(random.choice(deferred_candidates)["id"])
                if deferred_template_id is not None and deferred_template_id == auto_mission_template_id:
                    alternatives = [row for row in bank
                                    if int(row["id"]) != int(auto_mission_template_id or -1)]
                    deferred_template_id = int(random.choice(alternatives)["id"]) if alternatives else None

            def bind_template(template, plot):
                created = con.execute(
                    """INSERT INTO map_missions
                       (plot_id,title,description,danger,threats,recommended_team,intel,rewards,
                        relocation_risk,inferential_report,created_by,created_at,template_id,enemy_entries_json,
                        recon_vehicle_count,recon_armed_count,recon_superhuman_count,image_url,thumbnail_url)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                    (plot["id"], template["title"], template["description"], template["danger"],
                     template["threats"], template["recommended_team"], template["intel"], template["rewards"],
                     template["relocation_risk"], template["inferential_report"], template["created_by"], now_iso(),
                     template["id"], template["enemy_entries_json"], template["recon_vehicle_count"],
                     template["recon_armed_count"], template["recon_superhuman_count"],
                     template["image_url"], template["thumbnail_url"]),
                )
                return int(created.fetchone()[0])

            def eligible_free_plots():
                free_rows = con.execute(
                    """SELECT p.id,p.polygon_json FROM map_plots p
                       LEFT JOIN map_missions m ON m.plot_id=p.id AND m.active=1
                       WHERE p.owner='NEUTRAL' AND m.id IS NULL ORDER BY p.id"""
                ).fetchall()
                eligible = []
                for row in free_rows:
                    candidate = {"id": int(row["id"]), "polygon": stored_polygon(row["polygon_json"])}
                    try:
                        self._require_adjacent(con, candidate)
                        eligible.append(candidate)
                    except ValueError:
                        continue
                return eligible

            available_plots = eligible_free_plots()
            active_candidates = con.execute(
                """SELECT m.id,m.plot_id FROM map_missions m JOIN map_plots p ON p.id=m.plot_id
                   WHERE m.active=1 AND m.completed_at IS NULL AND p.owner='NEUTRAL'
                     AND NOT EXISTS (SELECT 1 FROM map_mission_intel mi
                         WHERE mi.mission_id=m.id AND mi.recon_type='MANUAL'
                           AND mi.visible_from_operation_id<=(SELECT id FROM operations WHERE status='ACTIVE' LIMIT 1))
                   ORDER BY m.id""")
            adjacent = []
            for row in active_candidates:
                try:
                    self._require_adjacent(con, self._plot(con, row["plot_id"]))
                    adjacent.append(row)
                except ValueError:
                    continue
            if auto_mission_template_id is not None:
                if not available_plots:
                    raise ValueError("No eligible adjacent neutral plot is available for the selected automatic mission.")
                auto_mission_id = bind_template(bank_by_id[auto_mission_template_id], random.choice(available_plots))
            elif adjacent:
                # Keep the automatic mission moving between eligible plots when it relocates.
                auto_mission_id = int(random.choice(adjacent)["id"])
            else:
                auto_candidates = [row for row in bank
                                   if int(row["id"]) != int(manual_mission_template_id or -1)
                                   and int(row["id"]) != int(deferred_template_id or -1)]
                if auto_candidates and available_plots:
                    auto_mission_id = bind_template(random.choice(auto_candidates), random.choice(available_plots))
            # A successful manual recon is only a queued request during its original
            # operation. Resolve its mission when the following operation opens, so
            # the recon success dialog never needs to reveal or even create the mission.
            if previous_manual_action and deferred_template_id is not None:
                deferred_template = bank_by_id.get(int(deferred_template_id))
                deferred_plots = eligible_free_plots()
                if deferred_template is not None and deferred_plots:
                    deferred_plot = random.choice(deferred_plots)
                    deferred_mission_id = bind_template(deferred_template, deferred_plot)
                    con.execute("UPDATE map_missions SET recon_count=1 WHERE id=?", (deferred_mission_id,))
                    con.execute(
                        """INSERT INTO map_mission_intel
                           (mission_id,discovered_operation_id,visible_from_operation_id,recon_type,discovered_by)
                           VALUES(?,?,?,?,?)""",
                        (deferred_mission_id, previous_operation_id, operation_id, 'MANUAL',
                         int(previous_manual_action["user_id"])),
                    )
                    con.execute(
                        "INSERT INTO operation_mission_reports(operation_id,mission_id,recon_type,discovered_by) VALUES(?,?,'MANUAL',?)",
                        (operation_id, deferred_mission_id, int(previous_manual_action["user_id"])),
                    )

            # Select a hidden manual candidate only after the automatic mission has
            # been allocated, so one bank entry cannot become both mission types.
            if manual_mission_template_id == 0:
                manual_template = None
            elif (manual_mission_template_id is not None
                  and int(manual_mission_template_id) != int(deferred_template_id or -1)):
                manual_template = bank_by_id[manual_mission_template_id]
            else:
                manual_candidates = con.execute(
                    """SELECT b.* FROM operation_mission_bank b
                       WHERE b.archived_at IS NULL
                         AND NOT EXISTS (SELECT 1 FROM map_missions m WHERE m.template_id=b.id AND m.active=1)
                       ORDER BY b.id"""
                ).fetchall()
                manual_template = random.choice(manual_candidates) if manual_candidates else None
            if self.require_mission and auto_mission_id is None and not con.execute(
                "SELECT 1 FROM map_missions WHERE active=1 AND completed_at IS NULL LIMIT 1"
            ).fetchone():
                # An operation is played around its mission: without one there is
                # nothing to recon, conquer or battle. Everything above rolls back.
                raise ValueError(self._no_mission_reason(con))
            stored_manual_template_id = int(manual_template["id"]) if manual_template else None
            con.execute("UPDATE operations SET manual_mission_template_id=? WHERE id=?",
                        (stored_manual_template_id, operation_id))
            if auto_mission_id is not None:
                con.execute(
                    "UPDATE map_missions SET recon_count=recon_count+1,last_auto_recon_operation_id=? WHERE id=?",
                    (operation_id, auto_mission_id),
                )
                con.execute("UPDATE operations SET auto_mission_id=? WHERE id=?", (auto_mission_id, operation_id))
                con.execute(
                    "INSERT INTO operation_mission_reports(operation_id,mission_id,recon_type,discovered_by) VALUES(?,?,'AUTO',?)",
                    (operation_id, auto_mission_id, actor_id),
                )
            return operation_id

    @staticmethod
    def _no_mission_reason(con):
        if not con.execute("SELECT 1 FROM operation_mission_bank WHERE archived_at IS NULL LIMIT 1").fetchone():
            return ("No missions: the Mission Bank is empty. Create one (OPERATIONS > MISSION BANK > NEW) "
                    "before starting an operation.")
        return ("No mission can be placed: every Mission Bank entry is already on the map or archived, "
                "or no neutral plot borders LSH territory. Add a mission or free a plot first.")

    def operation_start_blocker(self):
        """Why START OPERATION can't run right now (None = it can)."""
        with self.db.connect() as con:
            if con.execute("SELECT 1 FROM operations WHERE status='ACTIVE'").fetchone():
                return "Close the active operation before starting another."
            if con.execute(
                "SELECT 1 FROM map_missions WHERE active=1 AND completed_at IS NULL LIMIT 1"
            ).fetchone() or con.execute(
                """SELECT 1 FROM operation_mission_bank b WHERE b.archived_at IS NULL
                   AND NOT EXISTS (SELECT 1 FROM map_missions m WHERE m.template_id=b.id AND m.active=1)
                   LIMIT 1"""
            ).fetchone():
                return None
            return self._no_mission_reason(con)

    def operation_economy_summary(self, operation_id):
        with self.db.connect() as con:
            row = con.execute("""SELECT COALESCE(SUM(e.data_balance),0) AS data,
                       COALESCE(SUM(e.resources_balance),0) AS resources
                FROM operation_attendees a LEFT JOIN user_economy e ON e.user_id=a.user_id
                WHERE a.operation_id=?""", (int(operation_id),)).fetchone()
            return {"data": int(row["data"] or 0), "resources": int(row["resources"] or 0)}

    def mission_details_for_plot(self, plot_id):
        with self.db.connect() as con:
            row = con.execute("""SELECT m.*,p.name AS plot_name,p.owner AS plot_owner,
                       m.completed_at,m.extracted_at FROM map_missions m JOIN map_plots p ON p.id=m.plot_id
                WHERE m.plot_id=? AND m.active=1 ORDER BY m.id DESC LIMIT 1""", (int(plot_id),)).fetchone()
            return dict(row) if row else None

    def operation_briefing_missions(self, operation_id):
        """Return at most one auto mission, one carried manual mission, and unresolved completions."""
        with self.db.connect() as con:
            rows = con.execute("""SELECT m.*,p.name AS plot_name,p.owner AS plot_owner,
                       CASE WHEN m.completed_at IS NOT NULL AND (p.owner<>'LSH' OR m.extracted_at IS NULL)
                                THEN 'PENDING'
                            WHEN o.auto_mission_id=m.id THEN 'AUTO'
                            WHEN m.id=(SELECT MAX(manual_m.id) FROM map_missions manual_m
                                JOIN map_mission_intel manual_i ON manual_i.mission_id=manual_m.id
                                WHERE manual_m.active=1 AND manual_m.completed_at IS NULL AND manual_i.recon_type='MANUAL'
                             AND manual_i.visible_from_operation_id<=(SELECT id FROM operations WHERE status='ACTIVE' LIMIT 1)) THEN 'MANUAL'
                            ELSE 'MISSION' END AS briefing_type
                FROM map_missions m JOIN map_plots p ON p.id=m.plot_id
                LEFT JOIN operations o ON o.id=?
                WHERE m.active=1 AND NOT (m.completed_at IS NOT NULL AND p.owner='LSH' AND m.extracted_at IS NOT NULL) AND (
                    o.auto_mission_id=m.id
                    OR m.id=(SELECT MAX(manual_m.id) FROM map_missions manual_m
                        JOIN map_mission_intel manual_i ON manual_i.mission_id=manual_m.id
                        WHERE manual_m.active=1 AND manual_m.completed_at IS NULL AND manual_i.recon_type='MANUAL'
                             AND manual_i.visible_from_operation_id<=(SELECT id FROM operations WHERE status='ACTIVE' LIMIT 1))
                    OR (m.completed_at IS NOT NULL AND (p.owner<>'LSH' OR m.extracted_at IS NULL))
                )
                ORDER BY CASE WHEN m.completed_at IS NOT NULL AND (p.owner<>'LSH' OR m.extracted_at IS NULL)
                              THEN 2 WHEN o.auto_mission_id=m.id THEN 0 ELSE 1 END, m.id""",
                (int(operation_id),)).fetchall()
            return [dict(row) for row in rows]

    def close_operation(self, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            cursor = con.execute(
                "UPDATE operations SET status='CLOSED', closed_at=? "
                "WHERE status='ACTIVE' RETURNING id",
                (now_iso(),),
            )
            closed = cursor.fetchone()
            if not closed:
                raise ValueError("There is no active operation.")
            # Battles of this operation end with it (players lose the map).
            BattleService.end_battles_for_operation(con, int(closed[0]))
            self._wear_loadouts(con, int(closed[0]))
            # The lab works between sessions: running research moves one step.
            advance_research(con)
            # Unspent player BP expires when the operation closes; GM-managed NPC reserves persist.
            con.execute("UPDATE operation_points SET balance=0 WHERE balance<>0")

    @staticmethod
    def _wear_loadouts(con, operation_id):
        """Everyone who took part in the operation used their kit once: items
        with a durability lose one operation; at 0 one copy breaks. 10.24:
        that is the fichas' INVENTÁRIO (bought ARSENAL items are in it)."""
        attendees = [int(row["user_id"]) for row in con.execute(
            "SELECT user_id FROM operation_attendees WHERE operation_id=?", (int(operation_id),)
        ).fetchall()]
        _inv("wear_items")(con, attendees)

    def point_balances(self, viewer_id=None):
        """List player BP while keeping MOON hidden except to the MOON operator."""
        with self.db.connect() as con:
            return con.execute(
                """SELECT u.id, u.display_name, u.username, COALESCE(p.balance,0) AS balance
                   FROM users u LEFT JOIN operation_points p ON p.user_id=u.id
                   WHERE u.active=1 AND (
                       UPPER(u.role) NOT IN ('ADMIN','MOON')
                       OR (UPPER(u.role)='MOON' AND u.id=?)
                   )
                   ORDER BY u.display_name""",
                (int(viewer_id) if viewer_id is not None else -1,),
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
        if balance > NPC_POINTS_MAX:
            raise ValueError("NPC base-point balance cannot be more than 1,000,000.")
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
            minimum, maximum = setting_range(key)
            if value < minimum or value > maximum:
                raise ValueError(f"{SETTING_LABELS[key]} must be between {minimum} and {maximum}.")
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
        plot["polygon"] = stored_polygon(plot.pop("polygon_json"))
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
            plots_are_adjacent(plot["polygon"], stored_polygon(row["polygon_json"]))
            for row in lsh_plots
        ):
            raise ValueError("Recon and territory actions are limited to plots next to LSH territory.")

    def _lock_operation(self, con, operation_id):
        """PostgreSQL: hold the operation row so 'once per operation' checks
        can't both pass when two players act at the same moment."""
        if getattr(self.db, "is_postgres", False):
            con.execute("SELECT id FROM operations WHERE id=? FOR UPDATE", (int(operation_id),))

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

    def map_actions(self, user_id):
        """The map ACTION list this person sees (the PC combo, for phones too):
        [{"code","label","cost","enabled","reason"}]. COMPLETE MISSION is
        disabled, with the PC's tooltip as reason, unless the person is an
        active administrator. CONQUER / DEFEND / EXTRACT cost (and say in
        their label) what the GM's settings charge."""
        with self.db.connect() as con:
            user = con.execute("SELECT role, active FROM users WHERE id=?", (int(user_id),)).fetchone()
            settings = self._settings(con)
        return map_actions_for(bool(user and user["active"] and is_admin_role(user["role"])), settings)

    def announce_capture(self, result, plot_before, actor_id=None, on_error=None, send=None):
        """After a CONQUER: post the capture to Discord when LSH gained the
        plot (the PC's rule; result = perform_territory_action's answer,
        plot_before = the plot as the actor saw it). The post uses the plot's
        new name. True when queued; never raises (on_error, default: logged).
        actor_id is accepted for the callers' symmetry; it is not used."""
        if not isinstance(result, dict) or not result.get("success"):
            return False
        plot_before = plot_before or {}
        return _post_capture(
            result.get("name") or plot_before.get("name"),
            plot_before.get("actual_owner") or plot_before.get("owner"), "LSH",
            result.get("plot_id") or plot_before.get("id"), on_error=on_error, send=send,
        )

    def manual_recon_availability(self, user_id, plot_id=None):
        """Explain whether this operation can spend its one manual-recon action."""
        with self.db.connect() as con:
            operation = con.execute(
                "SELECT id,manual_mission_template_id FROM operations WHERE status='ACTIVE'"
            ).fetchone()
            if not operation:
                return {"available": False, "reason": "NO_OPERATION"}
            operation_id = int(operation["id"])
            if con.execute(
                "SELECT 1 FROM operation_actions WHERE operation_id=? AND action='MANUAL_RECON' LIMIT 1",
                (operation_id,),
            ).fetchone():
                return {"available": False, "reason": "USED"}
            if con.execute(
                """SELECT 1 FROM map_missions m JOIN map_mission_intel mi ON mi.mission_id=m.id
                   WHERE m.active=1 AND m.completed_at IS NULL AND mi.recon_type='MANUAL' LIMIT 1"""
            ).fetchone():
                return {"available": False, "reason": "EXISTING_MANUAL"}
            if plot_id is None:
                return {"available": False, "reason": "SELECT_PLOT"}
            try:
                selected_plot = self._plot(con, plot_id)
                self._require_adjacent(con, selected_plot)
            except ValueError:
                return {"available": False, "reason": "PLOT_UNAVAILABLE"}

            # Mission/template selection and placement are deliberately deferred
            # until the next operation starts. Recon is a request, not a placement.
            return {"available": True, "reason": "AVAILABLE"}

    def recon(self, plot_id, user_id, manual=False, npc_id=None):
        action = "MANUAL_RECON" if manual else "AUTO_RECON"
        with self.db.connect() as con:
            npc = None
            if npc_id is None:
                operation_id = self._require_participant(con, user_id)
            else:
                operation_id, npc = self._require_npc_participant(con, user_id, npc_id)
            plot = self._plot(con, plot_id)
            self._require_adjacent(con, plot)
            if manual:
                self._lock_operation(con, operation_id)   # two players at once: one manual recon
                if con.execute(
                    "SELECT 1 FROM operation_actions WHERE operation_id=? AND action='MANUAL_RECON' LIMIT 1",
                    (operation_id,),
                ).fetchone():
                    raise ValueError("A manual mission has already been reconned this operation. The button will be available again next operation.")
                if con.execute(
                    """SELECT 1 FROM map_missions m JOIN map_mission_intel mi ON mi.mission_id=m.id
                       WHERE m.active=1 AND m.completed_at IS NULL AND mi.recon_type='MANUAL' LIMIT 1"""
                ).fetchone():
                    raise ValueError("A manually reconned mission is still active. Manual recon becomes available after that mission relocates.")

                # Manual recon spends the point now but deliberately does not
                # instantiate or disclose a mission until the next operation starts.
                cost = 1
                details = "manual=1; mission=DEFERRED; status=PREPARE_FOR_NEXT_OPERATION"
                if npc:
                    self._spend_npc_and_record(
                        con, operation_id, user_id, npc, plot["id"], action, cost, details,
                        mission_id=None,
                    )
                else:
                    self._spend_and_record(
                        con, operation_id, user_id, plot["id"], action, cost, details,
                        mission_id=None,
                    )
                return {"queued": True, "cost": cost, "mission_title": None,
                        "mission_plot_name": None, "pending_next_operation": True}
            else:
                mission = con.execute(
                    """SELECT * FROM map_missions WHERE plot_id=? AND active=1
                       AND (last_relocation_operation_id IS NULL OR last_relocation_operation_id<>?)""",
                    (plot["id"], operation_id),
                ).fetchone()
            if mission is None and not manual and con.execute(
                    "SELECT 1 FROM map_missions WHERE plot_id=? AND active=1", (plot["id"],)).fetchone():
                # Its mission relocated here this operation (hidden until the
                # next one): recon used to create a 2nd mission on the plot and
                # failed with a raw "UNIQUE constraint" error.
                raise ValueError("Recon found nothing new on this plot this operation. Try again next operation.")
            if mission is None and not manual:
                templates = con.execute("""SELECT b.* FROM operation_mission_bank b
                    WHERE b.archived_at IS NULL
                      AND NOT EXISTS (SELECT 1 FROM map_missions m WHERE m.template_id=b.id AND m.active=1)
                    ORDER BY b.id""").fetchall()
                if templates:
                    template = random.choice(templates)
                    created = con.execute(
                        """INSERT INTO map_missions
                           (plot_id,title,description,danger,threats,recommended_team,intel,rewards,
                            relocation_risk,inferential_report,created_by,created_at,template_id,enemy_entries_json,
                            recon_vehicle_count,recon_armed_count,recon_superhuman_count,image_url,thumbnail_url)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                        (plot["id"],template["title"],template["description"],template["danger"],
                         template["threats"],template["recommended_team"],template["intel"],template["rewards"],
                         template["relocation_risk"],template["inferential_report"],template["created_by"],now_iso(),template["id"],
                         template["enemy_entries_json"],template["recon_vehicle_count"],template["recon_armed_count"],
                         template["recon_superhuman_count"],template["image_url"],template["thumbnail_url"]),
                    )
                    mission = con.execute("SELECT * FROM map_missions WHERE id=?", (int(created.fetchone()[0]),)).fetchone()
            faction = plot["owner"] if plot["owner"] in ("ENEMY", "GOVERNMENT") else None
            if not faction and con.execute(
                """SELECT 1 FROM government_interventions
                   WHERE operation_id=? AND plot_id=?""",
                (operation_id, plot["id"]),
            ).fetchone():
                faction = "GOVERNMENT"
            if not mission:
                if manual:
                    raise ValueError("There is no separate manual mission assigned for this operation. Ask the administrator to select one or make another mission available in the Mission Bank.")
                raise ValueError("No active mission is registered on this plot. Use RECON // GOVERNMENT or RECON // ENEMY ORG for faction-wide reconnaissance.")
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
            cost = 1 if manual else 0  # Automatic recon is free; manual recon costs one BP.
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
                    (mission["id"], operation_id, operation_id + 1 if manual else operation_id, recon_type, int(user_id)),
                )
            return {"queued": True, "cost": cost,
                    "mission_title": mission["title"] if mission else None,
                    "mission_plot_name": con.execute("SELECT name FROM map_plots WHERE id=?", (mission["plot_id"],)).fetchone()["name"] if mission else None}

    def faction_recon(self, faction, user_id, npc_id=None):
        """Spend one recon action to reveal every plot belonging to one faction for this operation."""
        faction = str(faction).upper()
        if faction not in ("GOVERNMENT", "ENEMY"):
            raise ValueError("Faction recon supports GOVERNMENT or ENEMY.")
        with self.db.connect() as con:
            if npc_id is None:
                operation_id = self._require_participant(con, user_id)
                npc = None
            else:
                operation_id, npc = self._require_npc_participant(con, user_id, npc_id)
            if faction == "GOVERNMENT":
                rows = con.execute(
                    "SELECT id FROM map_plots WHERE owner='GOVERNMENT' UNION "
                    "SELECT plot_id AS id FROM government_interventions WHERE operation_id=?",
                    (operation_id,),
                ).fetchall()
            else:
                rows = con.execute("SELECT id FROM map_plots WHERE owner='ENEMY'").fetchall()
            plot_ids = sorted({int(row["id"]) for row in rows})
            if not plot_ids:
                raise ValueError(f"No {faction.lower()} plots exist to reveal.")
            self._lock_operation(con, operation_id)
            known = {int(row["plot_id"]) for row in con.execute(
                "SELECT plot_id FROM map_plot_intel WHERE operation_id=? AND owner_at_recon=?",
                (operation_id, faction),
            ).fetchall()}
            if set(plot_ids) <= known:
                # It used to charge 1 BP again for revealing nothing new.
                raise ValueError(f"Every {faction.lower()} plot is already revealed this operation.")
            cost = 1  # Faction-wide recon is one action and costs one BP.
            details = f"faction={faction}; plots_revealed={len(plot_ids)}"
            # The action ledger requires a plot reference, so anchor the single cost to
            # the first revealed plot while recording all revealed plots in intel.
            if npc:
                self._spend_npc_and_record(
                    con, operation_id, user_id, npc, plot_ids[0], "FACTION_RECON", cost, details
                )
            else:
                self._spend_and_record(
                    con, operation_id, user_id, plot_ids[0], "FACTION_RECON", cost, details
                )
            for plot_id in plot_ids:
                con.execute(
                    """INSERT INTO map_plot_intel
                       (plot_id,owner_at_recon,discovered_by,operation_id,discovered_at,visible_from_operation_id)
                       VALUES(?,?,?,?,?,?)
                       ON CONFLICT(plot_id) DO UPDATE SET owner_at_recon=excluded.owner_at_recon,
                         discovered_by=excluded.discovered_by,operation_id=excluded.operation_id,
                         discovered_at=excluded.discovered_at,
                         visible_from_operation_id=excluded.visible_from_operation_id""",
                    (plot_id, faction, int(user_id), operation_id, now_iso(), operation_id),
                )
            return {"faction": faction, "cost": cost, "plots_revealed": len(plot_ids)}

    def perform_territory_action(self, plot_id, user_id, action, success=True, npc_id=None):
        action = str(action).upper()
        if action == "CONQUER":
            success = True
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
                    """SELECT id,title,completed_at,territory_name FROM map_missions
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
                    plots_are_adjacent(plot["polygon"], stored_polygon(row["polygon_json"]))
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
                chosen = mission["territory_name"] if mission else None
                if chosen is None:
                    territory_name = mission["title"] if mission else plot["name"]
                else:
                    # The GM chose it when completing the mission ('' = keep).
                    territory_name = chosen or plot["name"]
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
                con.execute(
                    """DELETE FROM map_plot_intel
                       WHERE plot_id=? AND NOT EXISTS (
                           SELECT 1 FROM government_interventions
                           WHERE operation_id=? AND plot_id=?
                       )""",
                    (plot["id"], operation_id, plot["id"]),
                )
            conquered = action == "CONQUER" and success
            return {"success": bool(success), "cost": cost, "owner": "LSH" if conquered else plot["owner"],
                    "plot_id": int(plot["id"]), "name": territory_name if conquered else plot["name"]}

    def complete_mission(self, plot_id, user_id, success=True, npc_id=None, territory_name=None):
        """Administrators mark a reconned mission complete; this action spends no BP.
        ``territory_name``: what the plot is called once LSH conquers it
        ('' = keep the plot's name, None = the mission title)."""
        if territory_name is not None:
            territory_name = " ".join(str(territory_name).split())
            if len(territory_name) > 100:
                raise ValueError("The plot name can have at most 100 characters.")
        with self.db.connect() as con:
            self._admin(con, user_id)
            operation = con.execute("SELECT id FROM operations WHERE status='ACTIVE'").fetchone()
            if not operation:
                raise ValueError("There is no active operation.")
            operation_id = int(operation["id"])
            npc = None
            success = True
            mission = con.execute(
                """SELECT m.id,m.title,m.rewards,m.completed_at,m.template_id,p.name AS plot_name
                   FROM map_missions m JOIN map_plots p ON p.id=m.plot_id
                   WHERE m.plot_id=? AND m.active=1 ORDER BY m.id DESC LIMIT 1""",
                (int(plot_id),),
            ).fetchone()
            if not mission:
                raise ValueError("There is no active mission on this plot.")
            recon = con.execute(
                """SELECT 1 FROM operation_mission_reports
                   WHERE mission_id=? AND operation_id<=? AND recon_type IN ('SYSTEM','AUTO')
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
                completed_at = now_iso()
                cursor = con.execute(
                    """UPDATE map_missions SET completed_at=?,completed_by=?,territory_name=?
                       WHERE id=? AND completed_at IS NULL RETURNING id""",
                    (completed_at, int(user_id), territory_name, mission["id"]),
                )
                if not cursor.fetchone():
                    raise ValueError("This mission was completed by another participant.")
                rewards = parse_economy_rewards(mission["rewards"])
                if rewards:
                    attendees = con.execute(
                        "SELECT user_id FROM operation_attendees WHERE operation_id=?",
                        (operation_id,),
                    ).fetchall()
                    for attendee in attendees:
                        reward_user_id = int(attendee["user_id"])
                        con.execute(
                            "INSERT INTO user_economy(user_id,updated_at) VALUES(?,?) ON CONFLICT(user_id) DO NOTHING",
                            (reward_user_id, now_iso()),
                        )
                        for currency, amount in rewards.items():
                            column = "resources_balance" if currency == "RESOURCES" else "data_balance"
                            con.execute(
                                f"UPDATE user_economy SET {column}={column}+?,updated_at=? WHERE user_id=?",
                                (amount, now_iso(), reward_user_id),
                            )
                            if amount:
                                con.execute(
                                    "INSERT INTO economy_ledger(user_id,currency,amount,reason,actor_id,created_at) VALUES(?,?,?,?,?,?)",
                                    (reward_user_id, currency, amount, f"Mission reward: {mission['title']}", int(user_id), now_iso()),
                                )
                        con.execute(
                            "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                            (reward_user_id, "Mission rewards granted", f"{mission['title']}: " + ", ".join(f"{key.title()} +{value}" for key, value in rewards.items()), "ECONOMY", now_iso()),
                        )
                if mission["template_id"] is not None:
                    con.execute(
                        """UPDATE operation_mission_bank SET archived_at=COALESCE(archived_at,?)
                           WHERE id=?""",
                        (completed_at, mission["template_id"]),
                    )
                admins = [
                    int(row["id"])
                    for row in con.execute(
                        "SELECT id,role FROM users WHERE active=1"
                    ).fetchall()
                    if is_admin_role(row["role"])
                ]
                archived_text = (
                    " Its Mission Bank entry is archived for reference."
                    if mission["template_id"] is not None
                    else " Its completed record remains in mission history."
                )
                for admin_id in admins:
                    con.execute(
                        """INSERT INTO user_notifications
                           (user_id,title,body,category,created_at)
                           VALUES(?,?,?,?,?)""",
                        (
                            admin_id,
                            "Mission completed",
                            f'{mission["title"]} on {mission["plot_name"]} was marked complete.'
                            f"{archived_text}",
                            "MISSION",
                            completed_at,
                        ),
                    )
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


def _inv(name):
    """A function of inventory.py (imported late: it imports this module's neighbours)."""
    try:
        from . import inventory
    except ImportError:
        import inventory
    return getattr(inventory, name)


def _branch_name(tier):
    return f"RAMIFICAÇÃO {_ROMAN.get(int(tier), tier)}"


def _sync_catalog(con, arsenal, strict=False):
    """10.23.1: the ARSENAL item -> its catalog item (inventory.sync_arsenal_item)."""
    try:
        from .inventory import sync_arsenal_item
    except ImportError:
        from inventory import sync_arsenal_item
    return sync_arsenal_item(con, arsenal, strict=strict)


def _resync(con, type_id):
    try:
        from .inventory import resync_links
    except ImportError:
        from inventory import resync_links
    resync_links(con, type_id)

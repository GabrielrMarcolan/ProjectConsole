"""The GM form rules (no Qt): who is a GM / a user manager, and the choices the GM
dialogs offer (user create/edit, arsenal item, research node, economy adjust).

The PC dialogs (qt_app) and the phone endpoints (app/mobile) both read these, so the
two offer the same lists, in the same order, with the same ranges. Storage rules stay
where they were: LSHDatabase.create_user/update_user/deactivate_user keep the user
limits (last administrator, managers up to their own clearance and grade), and
OperationService/ResearchService keep their own checks on save."""
from __future__ import annotations

try:
    from .arsenal_icons import ICON_CHOICES
    from .database import CREDIT_GRADES, DIVISIONS, USER_RANKS, is_admin_role
    from .fichas import ATTRIBUTE_LABELS, ATTRIBUTES
    from .migrations import suggested_arsenal_price
    from .research import MAX_COST as RESEARCH_MAX_COST
except ImportError:
    from arsenal_icons import ICON_CHOICES
    from database import CREDIT_GRADES, DIVISIONS, USER_RANKS, is_admin_role
    from fichas import ATTRIBUTE_LABELS, ATTRIBUTES
    from migrations import suggested_arsenal_price
    from research import MAX_COST as RESEARCH_MAX_COST

ADMIN_REQUIRED = "Administrator privileges are required."
# (LSHDatabase._authorize_user_management's text: the db refuses the save the same way)
MANAGER_REQUIRED = "User management requires administrator privileges or clearance level 4 or higher."


def _field(row, key, default=None):
    """A user's column, from a dict or a db row (read by name, never iterated)."""
    if row is None:
        return default
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


# --- who ------------------------------------------------------------------------

def is_admin(user):
    return user is not None and is_admin_role(_field(user, "role"))


def require_admin(user):
    """Raise the PC's PermissionError unless ``user`` is the GM (ADMIN / MOON)."""
    if not is_admin(user):
        raise PermissionError(ADMIN_REQUIRED)


def can_manage_users(user):
    """The GM, or a clearance-4+ manager (the ADMINISTRATION page's USERS)."""
    if user is None:
        return False
    if is_admin(user):
        return True
    try:
        return int(_field(user, "clearance") or 0) >= 4
    except (TypeError, ValueError):
        return False


# --- users ----------------------------------------------------------------------

def grades_you_can_give(user, keep=None):
    """Credit grades this account may hand out: all for the GM, up to your own
    for a clearance-4 manager (plus the one being kept)."""
    if is_admin(user):
        return list(CREDIT_GRADES)
    own = str(_field(user, "credit_grade") or CREDIT_GRADES[0]).upper()
    grades = list(CREDIT_GRADES[:CREDIT_GRADES.index(own) + 1]) if own in CREDIT_GRADES else [CREDIT_GRADES[0]]
    if keep in CREDIT_GRADES and keep not in grades:
        grades.append(keep)
    return grades


def _shown(value, choices):
    """What a PC combo box showed after setCurrentText(value): the value when it is
    one of the choices, otherwise the first choice."""
    value = "" if value is None else str(value)
    return value if value in choices else choices[0]


def user_form(user, target=None):
    """The create (``target`` None) or edit account dialog's choices for ``user``.
    No password ever: create asks for one, edit leaves it blank to keep it."""
    if not can_manage_users(user):
        raise PermissionError(MANAGER_REQUIRED)
    admin = is_admin(user)
    ranks = list(USER_RANKS)
    grades = grades_you_can_give(user, keep=None if target is None else str(_field(target, "credit_grade")))
    divisions = ["", *DIVISIONS]
    clearance_max = 5 if admin else int(_field(user, "clearance"))
    roles = ["AGENT", "ADMIN", "MOON"] if admin else ["AGENT"]
    if target is None:
        defaults = {
            "username": "", "display_name": "", "rank": ranks[0], "credit_grade": grades[0],
            "division": "", "clearance": 1, "role": roles[0],
        }
    else:
        try:
            clearance = int(_field(target, "clearance"))
        except (TypeError, ValueError):
            clearance = 1
        defaults = {
            "display_name": str(_field(target, "display_name") or ""),
            "rank": _shown(_field(target, "rank"), ranks),
            "credit_grade": _shown(_field(target, "credit_grade"), grades),
            "division": _shown(_field(target, "division"), divisions),
            "clearance": min(max(1, clearance), clearance_max),      # (a spinbox clamps)
            "role": _shown(_field(target, "role"), roles),
        }
    return {
        "ranks": ranks, "grades": grades, "divisions": divisions,
        "clearance_min": 1, "clearance_max": clearance_max, "roles": roles, "defaults": defaults,
    }


# --- arsenal --------------------------------------------------------------------

_ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V"}
ARSENAL_TIERS = (1, 2, 3, 4, 5)
ARSENAL_COST_RANGE = (0, 1000000000)
ARSENAL_DURABILITY = {"min": 0, "max": 99, "zero": "forever", "suffix": " operation(s)"}
ARSENAL_USES = {"min": 0, "max": 99, "zero": "no limit", "suffix": " use(s)"}
MADE_FOR_IT = "— an APETRECHO made for it (no attack / bonus) —"
DEFAULT_CATEGORY = "UTILIDADES"


def branch_label(tier):
    try:
        return f"RAMIFICAÇÃO {_ROMAN.get(int(tier), tier)}"
    except (TypeError, ValueError):
        return "RAMIFICAÇÃO ?"


def suggested_price(tier, durability_ops):
    """(resources, data): the branch sets the base, lasting longer costs more, and a
    permanent item (0 = forever) also costs DATA."""
    return suggested_arsenal_price(tier, durability_ops)


def _active_item_types(ops):
    """The ITEM CATALOG's active items, as InventoryService.item_types(actor,
    include_inactive=False) lists them (same rows, same order)."""
    try:
        from .inventory import _type_row
    except ImportError:
        from inventory import _type_row
    with ops.db.connect() as con:
        rows = con.execute("SELECT * FROM item_types ORDER BY kind, LOWER(name)").fetchall()
    return [item for item in (_type_row(row) for row in rows) if item["active"]]


def arsenal_item_form(ops, catalog=None):
    """The new / edit arsenal item dialog's choices. ``catalog``: the active ITEM
    CATALOG items already loaded (the PC loads them off the UI thread); None reads them."""
    items = _active_item_types(ops) if catalog is None else list(catalog)
    resources, data = suggested_price(1, 0)
    return {
        "categories": [{"key": key, "label": key} for key in ops.ARSENAL_CATEGORIES],
        "branches": [{"tier": tier, "label": branch_label(tier)} for tier in ARSENAL_TIERS],
        "icons": [{"key": key, "label": label} for key, label in ICON_CHOICES],
        "becomes": [{"id": None, "label": MADE_FOR_IT}] + [
            {"id": item["id"], "label": f"{item['name']}  ·  {item['text']}"[:90]} for item in items
        ],
        "durability": dict(ARSENAL_DURABILITY),
        "uses": dict(ARSENAL_USES),
        "cost_range": list(ARSENAL_COST_RANGE),
        "defaults": {
            "name": "", "description": "", "category": DEFAULT_CATEGORY, "tier": 1, "active": True,
            "durability_ops": 0, "uses": 0, "item_type_id": None, "icon": "",
            "resource_cost": resources, "data_cost": data,   # (a new item starts at the suggested price)
        },
    }


# --- research -------------------------------------------------------------------

def research_node_form():
    """The GM's edit research dialog: the DATA cost range and what it also costs."""
    return {
        "cost_range": [0, RESEARCH_MAX_COST],
        "cost_suffix": " DATA",
        "attr_costs": [{"key": "", "label": "none (DATA only)"}] + [
            {"key": key, "label": f"+ 1 {ATTRIBUTE_LABELS[key]} from the main ficha"} for key in ATTRIBUTES
        ],
    }


# --- economy --------------------------------------------------------------------

ECONOMY_CURRENCIES = ("RESOURCES", "DATA")
ECONOMY_RANGE = (-1000000, 1000000)


def check_economy_adjust(currency, amount):
    """The adjust balance dialog's limits: a listed currency and a whole amount in
    ECONOMY_RANGE (the PC's spinbox never let anything else through). Returns
    (currency, amount); OperationService.adjust_economy keeps its own checks."""
    currency = str(currency or "").strip().upper()
    if currency not in ECONOMY_CURRENCIES:
        raise ValueError("Currency must be RESOURCES or DATA.")
    low, high = ECONOMY_RANGE
    wrong = ValueError(f"Enter a whole amount from {low:,} to {high:,}.")
    if isinstance(amount, bool) or not isinstance(amount, (int, str)):
        raise wrong
    try:
        value = int(str(amount).strip())
    except ValueError:
        raise wrong from None
    if not low <= value <= high:
        raise wrong
    return currency, value

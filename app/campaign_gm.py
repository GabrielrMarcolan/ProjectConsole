"""The GM's operations-map and campaign rules (no Qt).

What the PC OPERATIONS page and its campaign dialogs offer the GM -- the plot right-click
menu, VIEW AS PLAYER's viewer, the undo snapshot, the rename / colour dialog, the GM's map
action (who acts, the conquest name), set owner with its Discord prompt, START OPERATION's
form and briefing post, the campaign settings rows and the mission bank form -- lives here,
so the PC (qt_app) and the phone service (app/mobile) offer the same choices with the same
rules. The game rules and the GM checks stay in ``OperationService`` (``_admin``)."""
from __future__ import annotations

import json

try:
    from .database import is_admin_role
    from .map_rules import (
        MANUAL_RECON_REASONS, OWNER_COLORS, announce_capture, capture_announcement_applies, map_actions_for,
    )
    from .operations import (
        BANK_FIELDS, ENEMY_CATEGORIES, MISSION_GONE, NPC_POINTS_MAX, OWNERS, PLOT_GONE, RISKS, SETTING_LABELS,
        setting_range,
    )
except ImportError:
    from database import is_admin_role
    from map_rules import (
        MANUAL_RECON_REASONS, OWNER_COLORS, announce_capture, capture_announcement_applies, map_actions_for,
    )
    from operations import (
        BANK_FIELDS, ENEMY_CATEGORIES, MISSION_GONE, NPC_POINTS_MAX, OWNERS, PLOT_GONE, RISKS, SETTING_LABELS,
        setting_range,
    )

# (ENEMY_CATEGORIES, NPC_POINTS_MAX, PLOT_GONE and MISSION_GONE are re-exported for the phone routes.)

# Uniform answers for the other targets that can be gone (the phone routes use them).
REQUEST_GONE = "That request was already answered."
ENEMY_GONE = "That enemy is no longer in the register."

NEEDS_NPC_TITLE = "Choose who acts"
NEEDS_NPC_TEXT = ("You are not an attendee of this operation, so PLAYER BP can't pay for it.\n"
                  "Pick an NPC in the BP box next to ACTION to act for a faction.")
OUTSIDE_VIEWER = "a player outside the operation"
COLOR_ONLY_LSH = ("Custom colors apply only while LSH holds a plot; this plot shows its "
                  "faction color. You can still manage the palette below.")
FACTION_RECONS = ("recon_government", "recon_enemy")
HIDDEN_SETTINGS = ("auto_recon_cost", "manual_recon_cost")
BANK_FORM = (  # (key, label, kind) in the PC dialog's order
    ("title", "Title", "line"), ("description", "Briefing", "text"), ("danger", "Danger", "choice"),
    ("threats", "Threats", "text"), ("recommended_team", "Recommended team", "line"), ("intel", "Intel", "text"),
    ("rewards", "Rewards", "line"), ("relocation_risk", "Relocation risk", "choice"),
    ("inferential_report", "Inferential report", "text"), ("image_url", "Image URL", "line"),
    ("thumbnail_url", "Thumbnail URL", "line"),
)


def _plain(row):
    return dict(row) if row is not None else {}


def _is_admin(ops, actor_id):
    with ops.db.connect() as con:
        actor = con.execute("SELECT role, active FROM users WHERE id=?", (int(actor_id),)).fetchone()
    return bool(actor and actor["active"] and is_admin_role(actor["role"]))


def _require_admin(ops, actor_id):
    with ops.db.connect() as con:
        ops._admin(con, int(actor_id))


def _find(plots, plot_id):
    plot = next((_plain(row) for row in plots if int(row["id"]) == int(plot_id)), None)
    if plot is None:
        raise ValueError(PLOT_GONE)
    return plot


def _gm_plot(ops, actor_id, plot):
    """``plot`` as the GM map shows it: the dict itself, or loaded by id."""
    if isinstance(plot, dict):
        return plot
    return _find(ops.list_plots(include_unrevealed=True, viewer_id=int(actor_id)), plot)


# --- the plot right-click menu ------------------------------------------------------

def _entry(key, label, group=None, enabled=True, reason=None, checked=False):
    return {"key": key, "label": label, "group": group, "enabled": bool(enabled), "reason": reason,
            "checked": bool(checked)}


def plot_menu_entries(plot, admin, actions, recon=None):
    """The plot right-click menu as data (PC _build_map_context_menu): the operation
    actions (no faction recon; COMPLETE MISSION for the GM only; MANUAL RECON greyed
    with its reason), then for the GM: Set owner (the current one checked), the
    mission's battle map, rename / colour, boundary, neighbours, delete.
    actions = map_actions(); recon = manual_recon_availability() for this plot (None
    = not known yet: left enabled)."""
    entries = []
    for action in actions or ():
        code = action["code"]
        if code in FACTION_RECONS or (code == "complete_mission" and not admin):
            continue
        label, enabled, reason = action["label"], True, None
        if code == "manual_recon" and recon is not None and not recon.get("available"):
            reason = MANUAL_RECON_REASONS.get(str(recon.get("reason")), recon.get("reason"))
            label, enabled = f"{label}  ({reason})", False
        entries.append(_entry(f"action:{code}", label, "Operation action", enabled, reason))
    if admin:
        current = str(plot.get("owner", "NEUTRAL")).upper()
        entries.extend(_entry(f"owner:{owner}", owner, "Set owner", checked=owner == current) for owner in OWNERS)
        if plot.get("mission"):
            entries.append(_entry("battle_map", "⚔ Battle map for this mission"))
        entries.extend((_entry("rename", "Rename / color..."), _entry("boundary", "Edit boundary"),
                        _entry("neighbours", "Manual neighbors..."), _entry("delete", "Delete plot...")))
    return entries


def plot_menu(ops, actor_id, plot):
    """plot_menu_entries for ``actor_id`` on ``plot`` (a list_plots dict or an id),
    with fresh costs and manual-recon availability: [{key, label, enabled, reason,
    group, checked}]."""
    admin = _is_admin(ops, actor_id)
    if not isinstance(plot, dict):
        plot = _find(ops.list_plots(include_unrevealed=admin, viewer_id=int(actor_id)), plot)
    with ops.db.connect() as con:
        settings = ops._settings(con)
    recon = _plain(ops.manual_recon_availability(int(actor_id), int(plot["id"])))
    return plot_menu_entries(plot, admin, map_actions_for(admin, settings), recon)


# --- GM map / VIEW AS PLAYER --------------------------------------------------------

def player_view(ops, actor_id, active=None):
    """VIEW AS PLAYER (GM only): the plots exactly as the running operation's first
    attendee (by display name, casefold) sees them; without one, as the GM's own
    player view (no operation intel). {"plots", "viewer", "viewer_id"}.
    ``active`` = active_operation() when the caller already has it."""
    _require_admin(ops, actor_id)
    if active is None:
        active = ops.active_operation()
    attendees = sorted((_plain(person) for person in (active or {}).get("attendees", [])),
                       key=lambda person: str(person.get("display_name", "")).casefold())
    if attendees:
        viewer = attendees[0]
        return {"plots": ops.list_plots(include_unrevealed=False, viewer_id=int(viewer["id"])),
                "viewer": str(viewer.get("display_name") or viewer.get("username") or "player"),
                "viewer_id": int(viewer["id"])}
    return {"plots": ops.list_plots(include_unrevealed=False, viewer_id=int(actor_id)),
            "viewer": OUTSIDE_VIEWER, "viewer_id": int(actor_id)}


def gm_map(ops, actor_id):
    """The GM map (GM only): every plot with its real owner (owner / actual_owner),
    what players see (players_see: VIEW AS PLAYER's viewer; None when the plot is not
    on their map) and its mission. {"plots", "viewer", "viewer_id"}."""
    plots = [_plain(row) for row in ops.list_plots(include_unrevealed=True, viewer_id=int(actor_id))]
    view = player_view(ops, actor_id)
    seen = {int(row["id"]): str(row["owner"]) for row in view["plots"]}
    for plot in plots:
        plot["players_see"] = seen.get(int(plot["id"]))
    return {"plots": plots, "viewer": view["viewer"], "viewer_id": view["viewer_id"]}


# --- undo / set owner / style -------------------------------------------------------

def plot_snapshot(plot):
    """What UNDO puts back (OperationService.restore_plot): name, custom colour,
    owner (None for a Government intervention plot) and boundary."""
    return {
        "name": plot.get("name"),
        "custom_color": plot.get("custom_color") or "",
        "owner": None if plot.get("intervention_plot_id") is not None
        else str(plot.get("owner") or "NEUTRAL").upper(),
        "polygon": [[float(x), float(y)] for x, y in plot.get("polygon") or []],
    }


def set_owner(ops, plot_id, owner, actor_id, announce=False, plot=None, on_error=None, send=None):
    """Set owner (the GM's menu): the change, the undo snapshot taken before it, whether
    the Discord announcement applies (LSH gained or lost the plot) and whether it was
    posted (only when ``announce``: the GM said yes). ``plot`` = the plot as the GM saw
    it (default: read now)."""
    plot = _gm_plot(ops, actor_id, plot if plot is not None else plot_id)
    before = str(plot.get("actual_owner") or plot.get("owner") or "").upper()
    snapshot = plot_snapshot(plot)
    ops.set_owner(int(plot_id), owner, int(actor_id))
    applies = capture_announcement_applies(before, owner)
    announced = bool(announce and applies and announce_capture(
        plot.get("name"), before, owner, int(plot_id), on_error=on_error, send=send))
    return {"plot_id": int(plot_id), "owner": str(owner).upper(), "snapshot": snapshot,
            "announce_applies": applies, "announced": announced}


def plot_style_form(ops, plot):
    """The rename / colour dialog: name, colour (custom or "" = default), the default
    colour, the shared palette, and whether the colour can be chosen (only while LSH
    holds the plot; note says why not)."""
    lsh = str(plot.get("owner", "")).upper() == "LSH"
    return {
        "name": str(plot.get("name", "")),
        "color": str(plot.get("custom_color") or ""),
        "default_color": OWNER_COLORS["LSH"],
        "palette": [{"id": int(row["id"]), "name": row["name"], "hex_color": row["hex_color"]}
                    for row in ops.saved_colors()],
        "color_editable": lsh,
        "note": None if lsh else COLOR_ONLY_LSH,
    }


def save_plot_style(ops, plot_id, name, color, actor_id):
    """The rename / colour dialog's Save: the colour counts only while the plot (as the
    GM map shows it) is LSH's; otherwise the plot goes back to its faction colour.
    ``name`` / ``color`` None = keep the stored value (resolved in the same save);
    "" colour = clear it."""
    if name is not None:
        name = str(name).strip()
        if not name:
            raise ValueError("Plot name is required.")
    if color is not None:
        plot = _gm_plot(ops, actor_id, plot_id)
        color = str(color) if str(plot.get("owner", "")).upper() == "LSH" else ""
    else:
        _gm_plot(ops, actor_id, plot_id)        # (admin check / missing plot, as before)
    ops.update_plot_details(int(plot_id), name, color, int(actor_id))


# --- the GM's map action ------------------------------------------------------------

def not_attending(operation_active, attendee_ids, actor_id):
    """True when an operation runs and ``actor_id`` is not one of its attendees: the
    GM's PLAYER BP can't pay, so an NPC must act ("Choose who acts")."""
    return bool(operation_active) and int(actor_id) not in {int(value) for value in attendee_ids}


def gm_action_needs_npc(ops, actor_id):
    active = ops.active_operation()
    running = bool(active and active.get("status") == "ACTIVE")
    ids = [int(_plain(person)["id"]) for person in (active or {}).get("attendees", [])]
    return not_attending(running, ids, actor_id)


def conquest_name_default(plot):
    """COMPLETE MISSION's name prompt starts with the mission title, else the plot's name."""
    plot = plot or {}
    title = str((plot.get("mission") or {}).get("title") or "").strip()
    return title or str(plot.get("name") or "").strip()


def run_gm_action(ops, actor_id, plot_id, action, npc_id=None, success=True, territory_name=None,
                  announce=False, plot_before=None, on_error=None, send=None):
    """The GM's map ACTION after its prompts (PC perform_map_action): faction recon,
    manual recon, complete mission (with the territory name), conquer, defend (with its
    result) or extract, as the GM or as the NPC ``npc_id``; a conquest is posted to
    Discord when ``announce``. {"result", "announced"}."""
    actor_id = int(actor_id)
    if action in FACTION_RECONS:
        faction = "GOVERNMENT" if action == "recon_government" else "ENEMY"
        return {"result": ops.faction_recon(faction, actor_id, npc_id=npc_id), "announced": False}
    if action not in ("manual_recon", "complete_mission", "conquer", "defend", "extract"):
        raise ValueError("Unknown map action.")
    if plot_before is None:
        plot_before = _gm_plot(ops, actor_id, plot_id)
    plot_id = int(plot_id)
    if action == "manual_recon":
        result = ops.recon(plot_id, actor_id, manual=True, npc_id=npc_id)
    elif action == "complete_mission":
        result = ops.complete_mission(plot_id, actor_id, npc_id=npc_id, territory_name=territory_name)
    elif action in ("conquer", "defend"):
        result = ops.perform_territory_action(plot_id, actor_id, action.upper(),
                                              success=bool(success) if action == "defend" else True,
                                              npc_id=npc_id)
    else:
        result = ops.extract_plot(plot_id, actor_id, npc_id=npc_id)
    announced = bool(announce and action == "conquer" and ops.announce_capture(
        result, dict(plot_before, id=plot_id), actor_id, on_error=on_error, send=send))
    return {"result": result, "announced": announced}


# --- START OPERATION ----------------------------------------------------------------

def start_operation_form(ops):
    """START OPERATION's dialog: why it can't start (blocker: shown instead of the
    form), the active users (all pre-checked), the squads, the leader choices (none /
    player / NPC) and the free mission bank entries for the automatic and manual
    mission ("None" first)."""
    blocker = ops.operation_start_blocker()
    users = [_plain(row) for row in ops.list_users() if row["active"]]
    squads = [_plain(row) for row in ops.squads()]
    missions = [_plain(row) for row in ops.available_mission_bank()]
    npcs = [_plain(row) for row in ops.npc_point_balances()]
    leaders = [{"kind": "none", "id": None, "label": "No named leader"}]
    leaders += [{"kind": "player", "id": int(user["id"]), "label": f"PLAYER // {user['display_name']}"}
                for user in users]
    leaders += [{"kind": "npc", "id": int(npc["id"]), "label": f"NPC // {npc['name']}"} for npc in npcs]
    return {
        "blocker": blocker,
        "users": [{"id": int(user["id"]), "label": f"{user['display_name']} ({user['username']})",
                   "checked": True} for user in users],
        "squads": [{"id": int(squad["id"]), "label": f"{squad['name']} // {squad['member_count']} MEMBERS",
                    "checked": False} for squad in squads],
        "leaders": leaders,
        "missions": [{"id": None, "label": "None"}] + [
            {"id": int(mission["id"]), "label": f"#{mission['id']} // {mission['danger']} // {mission['title']}"}
            for mission in missions],
    }


def start_operation(ops, actor_id, values, on_error=None, send=None):
    """START OPERATION's OK: start it, then post the mission briefing to the GM's
    missions webhook (none configured: skipped). values: title, user_ids, squad_ids,
    leader_kind ("none" / "player" / "npc"), leader_id, auto_mission_id,
    manual_mission_id. {"operation_id", "posted", "payload", "error"}. send = the poster
    (default: discord_webhooks.send_webhook). Once the operation has started it stays
    started: a briefing that can't be built or sent gives posted False and its error
    (also sent to on_error, like the webhook's own failures), never an exception."""
    values = values or {}
    kind, leader = values.get("leader_kind") or "none", values.get("leader_id")
    title = values.get("title") or ""
    operation_id = ops.start_operation(
        title, values.get("user_ids") or [], int(actor_id),
        squad_ids=values.get("squad_ids") or [],
        leader_id=leader if kind == "player" else None,
        leader_npc_id=leader if kind == "npc" else None,
        auto_mission_template_id=values.get("auto_mission_id"),
        manual_mission_template_id=values.get("manual_mission_id"),
    )
    payload = None
    try:
        active = ops.active_operation()
        payload = {
            "missions": ops.operation_briefing_missions(operation_id),
            **ops.operation_economy_summary(operation_id),
            "operation_title": (active or {}).get("title") or title,
        }
        if send is None:
            try:
                from .discord_webhooks import send_webhook as send
            except ImportError:
                from discord_webhooks import send_webhook as send
        posted = send("operation_briefing", payload, on_error=on_error)
    except Exception as exc:  # noqa: BLE001  (a Discord problem never undoes the start)
        error = f"{type(exc).__name__}: {exc}"
        if on_error is not None:
            try:
                on_error(type(exc).__name__)
            except Exception:  # noqa: BLE001
                pass
        return {"operation_id": operation_id, "posted": False, "payload": payload, "error": error}
    return {"operation_id": operation_id, "posted": bool(posted), "payload": payload, "error": None}


# --- campaign -----------------------------------------------------------------------

def settings_form(ops):
    """POINT / RELOCATION RULES: [{key, label, min, max, value}] (the fixed recon costs
    are not shown)."""
    values = ops.settings()
    rows = []
    for key, label in SETTING_LABELS.items():
        if key in HIDDEN_SETTINGS:
            continue
        low, high = setting_range(key)
        rows.append({"key": key, "label": label, "min": low, "max": high, "value": int(values.get(key, low))})
    return rows


def bank_status(row):
    return "ARCHIVED" if _plain(row).get("archived_at") else "AVAILABLE"


def bank_row_label(row):
    """A mission bank list row: "#id // STATUS // danger // title"."""
    return f"#{row['id']} // {bank_status(row)} // {row['danger']} // {row['title']}"


def bank_form_fields(existing=None):
    """The mission bank dialog's fields with their values (an existing entry's, or a
    new one's); danger / relocation risk choose from RISKS."""
    existing = existing or {}
    fields = []
    for key, label, kind in BANK_FORM:
        value = existing.get(key)
        if kind == "choice":
            value = str(value or BANK_FIELDS[key])
            value = value if value in RISKS else RISKS[0]
        field = {"key": key, "label": label, "kind": kind, "value": "" if value is None else str(value)}
        if kind == "choice":
            field["choices"] = list(RISKS)
        fields.append(field)
    return fields


def bank_enemy_choices(existing, enemies):
    """The enemy register as checkable rows, the entry's stored enemies checked."""
    # The stored snapshot (OperationService._enemy_snapshot) keeps each enemy's name,
    # not its id (the register's names are unique); an id is honoured when present.
    ids, names = set(), set()
    try:
        stored = json.loads((existing or {}).get("enemy_entries_json") or "[]")
    except (json.JSONDecodeError, TypeError, ValueError):
        stored = []
    for item in stored if isinstance(stored, list) else ():
        if not isinstance(item, dict):
            continue
        if item.get("name") is not None:
            names.add(str(item["name"]))
        try:
            ids.add(int(item["id"]))
        except (KeyError, TypeError, ValueError):
            pass
    return [{"id": int(enemy["id"]), "label": f"{enemy['name']} // {enemy['category']}",
             "checked": int(enemy["id"]) in ids or str(enemy["name"]) in names}
            for enemy in enemies]


def bank_mission_form(ops, mission_id=None):
    """The mission bank NEW / EDIT dialog: title, fields, enemies (stored ones checked)
    and the entry's status (AVAILABLE / ARCHIVED; None for a new one)."""
    existing = None
    if mission_id is not None:
        existing = ops.bank_mission_details(int(mission_id))
        if not existing:
            raise ValueError(MISSION_GONE)
    return {
        "mission_id": int(mission_id) if mission_id is not None else None,
        "title": "Edit mission bank entry" if existing else "Create mission bank entry",
        "fields": bank_form_fields(existing),
        "enemies": bank_enemy_choices(existing, [_plain(row) for row in ops.enemy_registry()]),
        "status": bank_status(existing) if existing else None,
    }

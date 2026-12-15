"""11.x phones stage 7b-3: the GM's MAP and OPERATION endpoints of the phone service.

Each route calls the same logic the PC's map page calls (``campaign_gm`` / ``OperationService``) as the
signed-in user. Every handler checks the caller is a GM (``gm_forms.require_admin``, read fresh from the
database) BEFORE the body is read; the logic's own ``_admin`` checks stay as the second lock. A target that
is gone answers one uniform message (the logic's old texts are mapped here, in the route layer only).
Every plot write answers ``{snapshot}``: the plot as it was BEFORE the change (null for a new plot), what the
phone's UNDO stack sends back to ``restore``. The Discord posts (capture announcement, operation briefing)
go through the logic's functions with the real sender; tests replace ``capture_sender`` / ``briefing_sender``.
"""
from __future__ import annotations

import base64
import binascii
import functools
import logging
import math

from aiohttp import web

try:
    from .. import campaign_gm, gm_forms
    from ..map_rules import OWNER_COLORS
    from ..operations import MAP_HEIGHT, MAP_WIDTH, MAX_MAP_IMAGE_BYTES, OWNERS
except ImportError:
    import campaign_gm
    import gm_forms
    from map_rules import OWNER_COLORS
    from operations import MAP_HEIGHT, MAP_WIDTH, MAX_MAP_IMAGE_BYTES, OWNERS

try:
    from .chat import operations_for
    from .gm_battle import _message_of, _require_admin
    from .routes import Refused, body, game, invalid, json_id, jsonable, logic, route, text_id
    from .server import _flag as mark
except ImportError:
    from mobile.chat import operations_for
    from mobile.gm_battle import _message_of, _require_admin
    from mobile.routes import Refused, body, game, invalid, json_id, jsonable, logic, route, text_id
    from mobile.server import _flag as mark

log = logging.getLogger("lsh.mobile.gm_map")

MAX_POINTS = 500
MAX_IDS = 500
MAX_TEXT = 200
MAX_IMAGE_UPLOAD = 4 * math.ceil(MAX_MAP_IMAGE_BYTES / 3) + 64 * 1024     # (the logic's limit in base64 + JSON)
MAX_IMAGE_CHARS = MAX_IMAGE_UPLOAD - 1024
GM_ACTIONS = (*campaign_gm.FACTION_RECONS, "manual_recon", "complete_mission", "conquer", "defend", "extract")

# The logic's texts for a target that is gone -> the uniform ones (route layer only).
GONE = {
    "Plot not found.": campaign_gm.PLOT_GONE,
    "That plot no longer exists.": campaign_gm.PLOT_GONE,
    "Pending operation request not found.": campaign_gm.REQUEST_GONE,
    "Mission bank entry not found.": campaign_gm.MISSION_GONE,
    "Mission template not found.": campaign_gm.MISSION_GONE,
}

# The Discord senders; None = the real ones (the GM's saved webhook; none saved: skipped). Tests replace them.
capture_sender = None
briefing_sender = None


def keyed(ops, override, real):
    """The sender for this game: a test's ``override``; else ``real`` posting with the game's own
    webhooks (``ops.webhook_key``); None (the PC's open database) when the game has no key."""
    if override is not None:
        return override
    key = getattr(ops, "webhook_key", None)
    return None if key is None else functools.partial(real, key=key)


def _real(name):
    try:
        from .. import discord_webhooks
    except ImportError:
        import discord_webhooks
    return getattr(discord_webhooks, name)


def _log_webhook_error(error) -> None:
    log.warning("Discord post failed: %s", error)


async def run(fn, *args, **kwargs):
    """``routes.logic`` with the uniform missing-target texts."""
    try:
        return await logic(fn, *args, **kwargs)
    except Refused as refused:
        if refused.response.status == 400 and _message_of(refused) in GONE:
            raise invalid(GONE[_message_of(refused)]) from None
        raise


def flag(value, what: str) -> bool:
    if not isinstance(value, bool):
        raise invalid(f"Send {what} true or false.")
    return value


def text(value, what: str, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise invalid(f"{what} is not valid.")
    return value


def ids(value, what: str) -> list[int]:
    if not isinstance(value, list) or len(value) > MAX_IDS:
        raise invalid(f"{what} must be a list of ids.")
    return [json_id(item, what) for item in value]


def points(value) -> list:
    if not isinstance(value, list) or len(value) > MAX_POINTS:
        raise invalid("Send the boundary as a list of [x, y] points.")
    out = []
    for item in value:
        if (not isinstance(item, list) or len(item) != 2
                or any(isinstance(n, bool) or not isinstance(n, (int, float)) for n in item)):
            raise invalid("A boundary point is [x, y].")
        out.append([float(item[0]), float(item[1])])
    return out


def gm_plot(ops, uid: int, plot_id: int) -> dict:
    """The plot as the GM map shows it (real owner); the uniform message when it is gone."""
    for row in ops.list_plots(include_unrevealed=True, viewer_id=uid):
        if int(row["id"]) == plot_id:
            return dict(row)
    raise ValueError(campaign_gm.PLOT_GONE)


def snapshot_of(ops, uid: int, plot_id: int) -> dict:
    return campaign_gm.plot_snapshot(gm_plot(ops, uid, plot_id))


def map_view(ops, uid: int) -> dict:
    view = campaign_gm.gm_map(ops, uid)
    return {**view, "operation": ops.active_operation(), "image_stamp": ops.map_image_stamp(),
            "actions": ops.map_actions(uid), "next_plot_name": ops.next_plot_name(),
            "map": {"width": MAP_WIDTH, "height": MAP_HEIGHT}, "owners": list(OWNERS),
            "owner_colors": dict(OWNER_COLORS)}


def menu_flags(menu: list, plot: dict, needs_npc: bool) -> list:
    """What the phone must not work out itself: each owner entry says whether setting it posts a capture
    (announce_applies, from the plot's real owner as set_owner reads it), each action entry says whether
    an NPC must act (needs_npc) or may (choose_npc)."""
    before = str(plot.get("actual_owner") or plot.get("owner") or "").upper()
    out = []
    for entry in menu:
        entry = dict(entry)
        key = str(entry["key"])
        if key.startswith("owner:"):
            entry["announce_applies"] = bool(campaign_gm.capture_announcement_applies(before, key[6:]))
        elif key.startswith("action:"):
            required = needs_npc and key[7:] != "complete_mission"      # (as write_action: a mission is completed by the GM too)
            entry["needs_npc"] = required
            entry["choose_npc"] = True      # (the PC always offers the PLAYER BP / NPC box to an admin)
        out.append(entry)
    return out


def plot_detail(ops, uid: int, plot_id: int) -> dict:
    plot = gm_plot(ops, uid, plot_id)
    needs_npc = campaign_gm.gm_action_needs_npc(ops, uid)
    return {
        "plot": plot,
        "snapshot": campaign_gm.plot_snapshot(plot),
        "menu": menu_flags(campaign_gm.plot_menu(ops, uid, plot), plot, needs_npc),
        "style_form": campaign_gm.plot_style_form(ops, plot),
        "neighbours": sorted(ops.manual_adjacency(plot_id)),
        "gm_action_needs_npc": needs_npc,
        "npcs": [dict(row) for row in ops.npc_point_balances()],
        "conquest_name_default": campaign_gm.conquest_name_default(plot),
    }


def create_plot(ops, uid: int, polygon: list) -> dict:
    return {"id": ops.create_plot(ops.next_plot_name(), polygon, uid), "snapshot": None}


def write_boundary(ops, uid: int, plot_id: int, polygon: list) -> dict:
    snapshot = snapshot_of(ops, uid, plot_id)
    ops.update_plot_boundary(plot_id, polygon, uid)
    return {"snapshot": snapshot}


def write_style(ops, uid: int, plot_id: int, data: dict) -> dict:
    snapshot = snapshot_of(ops, uid, plot_id)
    # (an omitted field is None: the logic keeps the stored value, read in the same save)
    campaign_gm.save_plot_style(ops, plot_id, data.get("name"), data.get("color"), uid)
    return {"snapshot": snapshot}


def write_owner(ops, uid: int, plot_id: int, owner: str, announce: bool) -> dict:
    found = campaign_gm.set_owner(ops, plot_id, owner, uid, announce=announce,
                                  on_error=_log_webhook_error, send=keyed(ops, capture_sender, _real("send_capture")))
    return jsonable(found)


def write_neighbours(ops, uid: int, plot_id: int, neighbours: list) -> dict:
    snapshot = snapshot_of(ops, uid, plot_id)
    return {"snapshot": snapshot, **ops.set_neighbours(plot_id, neighbours, uid)}


def write_delete(ops, uid: int, plot_id: int) -> dict:
    snapshot = snapshot_of(ops, uid, plot_id)
    ops.delete_plot(plot_id, uid)
    return {"snapshot": snapshot}


def write_restore(ops, uid: int, plot_id: int, saved: dict) -> dict:
    snapshot = snapshot_of(ops, uid, plot_id)
    return {"snapshot": snapshot, **ops.restore_plot(plot_id, saved, uid)}


def write_action(ops, uid: int, plot_id: int, code: str, npc_id, success, territory_name, announce) -> dict:
    faction = code in campaign_gm.FACTION_RECONS
    before = None if faction else gm_plot(ops, uid, plot_id)
    if npc_id is None and code != "complete_mission" and campaign_gm.gm_action_needs_npc(ops, uid):
        raise ValueError(campaign_gm.NEEDS_NPC_TEXT)
    found = campaign_gm.run_gm_action(
        ops, uid, plot_id, code, npc_id=npc_id, success=True if success is None else success,
        territory_name=territory_name, announce=announce, plot_before=before,
        on_error=_log_webhook_error, send=keyed(ops, capture_sender, _real("send_capture")))
    return {"snapshot": None if before is None else campaign_gm.plot_snapshot(before), **found}


def operation_view(ops, uid: int) -> dict:
    return {"form": campaign_gm.start_operation_form(ops), "operation": ops.active_operation(),
            "requests": ops.pending_operation_requests(uid)}


def start_values(data: dict) -> dict:
    if isinstance(data.get("values"), dict):
        data = data["values"]
    kind = data.get("leader_kind", "none")
    if kind not in ("none", "player", "npc"):
        raise invalid("Choose no leader, a player or an NPC.")
    leader = data.get("leader_id")
    if kind != "none":
        leader = json_id(leader, "The operation leader")
    return {
        "title": text(data.get("title"), "The operation name", 120),
        "user_ids": ids(data.get("user_ids", []), "Operation members"),
        "squad_ids": ids(data.get("squad_ids", []), "Operation squads"),
        "leader_kind": kind, "leader_id": None if kind == "none" else leader,
        "auto_mission_id": None if data.get("auto_mission_id") is None
        else json_id(data["auto_mission_id"], "The automatic mission"),
        "manual_mission_id": None if data.get("manual_mission_id") is None
        else json_id(data["manual_mission_id"], "The manual mission"),
    }


def start(ops, uid: int, values: dict) -> dict:
    found = campaign_gm.start_operation(ops, uid, values, on_error=_log_webhook_error,
                                      send=keyed(ops, briefing_sender, _real("send_webhook")))
    out = {"operation_id": int(found["operation_id"]), "posted": bool(found.get("posted"))}
    if found.get("error"):
        out["error"] = str(found["error"])
    return out


def put_image(ops, uid: int, image: str) -> dict:
    try:
        data = base64.b64decode(image, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("That image is not valid.") from None
    return {"stamp": ops.set_map_image(uid, data)}


def add_gm_map_routes(app: web.Application, games: dict) -> None:
    """Mount the GM map / operation routes under /api/g/{game}/gm/ (bearer sessions; GMs only)."""

    async def gate(request):
        """(OperationService, user id): the caller is a GM, checked before any body is read."""
        binding, uid = game(games, request)
        await logic(_require_admin, binding.db, uid)
        return operations_for(binding), uid

    def pid_of(request) -> int:
        return text_id(request.match_info["pid"], "That territory")

    # ------------------------------------------------------------ the GM map
    @route
    async def get_map(request):
        ops, uid = await gate(request)
        return web.json_response(jsonable(await run(map_view, ops, uid)))

    @route
    async def get_player_view(request):
        ops, uid = await gate(request)
        return web.json_response(jsonable(await run(campaign_gm.player_view, ops, uid)))

    @route
    async def get_plot(request):
        ops, uid = await gate(request)
        return web.json_response(jsonable(await run(plot_detail, ops, uid, pid_of(request))))

    @route
    async def post_plot(request):
        ops, uid = await gate(request)
        polygon = points((await body(request)).get("points"))
        return web.json_response(jsonable(await run(create_plot, ops, uid, polygon)))

    @route
    async def put_boundary(request):
        ops, uid = await gate(request)
        pid = pid_of(request)
        polygon = points((await body(request)).get("points"))
        return web.json_response(jsonable(await run(write_boundary, ops, uid, pid, polygon)))

    @route
    async def put_style(request):
        ops, uid = await gate(request)
        pid = pid_of(request)
        data = await body(request)
        if "name" in data:
            data["name"] = text(data["name"], "The plot name", 100)
        if "color" in data:
            data["color"] = text(data["color"], "The color", 20)
        return web.json_response(jsonable(await run(write_style, ops, uid, pid, data)))

    @route
    async def put_owner(request):
        ops, uid = await gate(request)
        pid = pid_of(request)
        data = await body(request)
        owner = text(data.get("owner"), "The owner", 20).strip().upper()
        announce = flag(data.get("announce", False), "announce")
        return web.json_response(await run(write_owner, ops, uid, pid, owner, announce))

    @route
    async def put_neighbours(request):
        ops, uid = await gate(request)
        pid = pid_of(request)
        wanted = ids((await body(request)).get("ids"), "The neighbours")
        return web.json_response(jsonable(await run(write_neighbours, ops, uid, pid, wanted)))

    @route
    async def delete_plot(request):
        ops, uid = await gate(request)
        return web.json_response(jsonable(await run(write_delete, ops, uid, pid_of(request))))

    @route
    async def post_action(request):
        ops, uid = await gate(request)
        pid = pid_of(request)
        data = await body(request)
        code = data.get("action")
        if not isinstance(code, str) or code not in GM_ACTIONS:
            raise invalid("Choose a map action.")
        npc = None if data.get("npc_id") is None else json_id(data["npc_id"], "That NPC")
        success = None
        if code == "defend":
            success = flag(data.get("success"), "success")
        name = None
        if data.get("territory_name") is not None:
            name = text(data["territory_name"], "The territory name", 100)
        announce = flag(data.get("announce", False), "announce")
        return web.json_response(jsonable(await run(write_action, ops, uid, pid, code, npc, success, name,
                                                    announce)))

    @route
    async def post_restore(request):
        ops, uid = await gate(request)
        pid = pid_of(request)
        saved = (await body(request)).get("snapshot")
        if not isinstance(saved, dict):
            raise invalid("Send the plot snapshot.")
        saved = {
            "name": text(saved.get("name"), "The plot name", 100),
            "custom_color": text(saved.get("custom_color") or "", "The color", 20),
            "owner": None if saved.get("owner") is None else text(saved["owner"], "The owner", 20),
            "polygon": points(saved.get("polygon") or []),
        }
        return web.json_response(jsonable(await run(write_restore, ops, uid, pid, saved)))

    @route
    async def post_color(request):
        ops, uid = await gate(request)
        data = await body(request)
        color = text(data.get("color"), "The color", 20)
        name = text(data["name"], "The palette name", 60) if data.get("name") is not None else color.upper()
        return web.json_response(jsonable(await run(ops.add_saved_color, name, color, uid)))

    @route
    async def delete_color(request):
        ops, uid = await gate(request)
        color_id = text_id(request.match_info["cid"], "That color")
        return web.json_response(jsonable(await run(ops.delete_saved_color, color_id, uid)))

    @mark(_lsh_upload=MAX_IMAGE_UPLOAD)
    @route
    async def put_map_image(request):
        ops, uid = await gate(request)
        image = (await body(request)).get("image_b64")
        if not isinstance(image, str) or len(image) > MAX_IMAGE_CHARS:
            raise invalid(f"That image is too large (max {MAX_MAP_IMAGE_BYTES // (1024 * 1024)} MB).")
        return web.json_response(await run(put_image, ops, uid, image))

    # ------------------------------------------------------------ operations
    @route
    async def get_operation(request):
        ops, uid = await gate(request)
        return web.json_response(jsonable(await run(operation_view, ops, uid)))

    @route
    async def post_start(request):
        ops, uid = await gate(request)
        values = start_values(await body(request))
        return web.json_response(await run(start, ops, uid, values))

    @route
    async def post_close(request):
        ops, uid = await gate(request)
        await run(ops.close_operation, uid)
        return web.Response(status=204)

    @route
    async def post_request(request):
        ops, uid = await gate(request)
        rid = text_id(request.match_info["rid"], "That request")
        approve = flag((await body(request)).get("approve"), "approve")
        await run(ops.respond_operation_request, rid, uid, approve)
        return web.Response(status=204)

    base = "/api/g/{game}/gm/"
    router = app.router
    router.add_get(base + "map", get_map)
    router.add_get(base + "map/player-view", get_player_view)
    router.add_post(base + "map/plots", post_plot)
    router.add_get(base + "map/plots/{pid}", get_plot)
    router.add_put(base + "map/plots/{pid}/boundary", put_boundary)
    router.add_put(base + "map/plots/{pid}/style", put_style)
    router.add_put(base + "map/plots/{pid}/owner", put_owner)
    router.add_put(base + "map/plots/{pid}/neighbours", put_neighbours)
    router.add_delete(base + "map/plots/{pid}", delete_plot)
    router.add_post(base + "map/plots/{pid}/action", post_action)
    router.add_post(base + "map/plots/{pid}/restore", post_restore)
    router.add_post(base + "map/colors", post_color)
    router.add_delete(base + "map/colors/{cid}", delete_color)
    router.add_put(base + "map/image", put_map_image)
    router.add_get(base + "operation", get_operation)
    router.add_post(base + "operation/start", post_start)
    router.add_post(base + "operation/close", post_close)
    router.add_post(base + "operation/requests/{rid}", post_request)

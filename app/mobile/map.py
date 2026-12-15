"""12.x phones stage 5: the OPERATIONS MAP, the map actions, the action log, joining / leaving
the running operation and the SQUADS endpoints of the phone service.

Each route calls the same ``OperationService`` method the PC calls (``qt_app.refresh_map``,
``perform_map_action``, ``_load_operations_payload``, ``request_to_join_operation``,
``leave_operation`` and the SQUADS dialog), with the signed-in user's id; the logic decides
who may do what and spends the BP. Everyone, the GM too, gets the player view of the map
(fog of war: exactly what ``list_plots(include_unrevealed=False, viewer_id=uid)`` gives them;
nothing is joined in here). The GM's map tools (COMPLETE MISSION, acting for an NPC) stay on
the PC this stage: the service refuses them. This module only checks the JSON's shape, maps
the logic's errors (``routes.logic``) and makes the answers plain JSON (``routes.jsonable``).
"""
from __future__ import annotations

import base64
import logging

from aiohttp import web

try:
    from .. import map_rules
    from ..operations import AVATAR_FORMATS
except ImportError:
    import map_rules
    from operations import AVATAR_FORMATS

try:
    from .chat import operations_for
    from .routes import Refused, body, game, invalid, is_admin, json_id, jsonable, logic, route, text_id
    from .server import _error
except ImportError:
    from mobile.chat import operations_for
    from mobile.routes import Refused, body, game, invalid, is_admin, json_id, jsonable, logic, route, text_id
    from mobile.server import _error

log = logging.getLogger("lsh.mobile.map")

ONLINE_STALE_S = 25          # (as the PC map: online_user_ids(stale_after=25))
HISTORY_LIMIT = 60           # (as the PC OPERATIONS page's action log)
MAX_STAMP = 64
MAX_MEMBERS = 500
HISTORY_HIDDEN = "Join the running operation to see its action log."
SELECT_PLOT = "Select a plot before performing this action."
PLOT_ACTIONS = ("manual_recon", "conquer", "defend", "extract")
FACTIONS = {"recon_government": "GOVERNMENT", "recon_enemy": "ENEMY"}
GM_ONLY_ON_PC = "COMPLETE MISSION is done on the PC for now."
NPC_ON_PC = "Acting for an NPC is done on the PC for now."
MIMES = {"PNG": "image/png", "JPEG": "image/jpeg"}


def _forbidden(message: str) -> Refused:
    return Refused(_error(403, "forbidden", message))


def _log_webhook_error(error) -> None:
    log.warning("Discord capture post failed: %s", error)


def _text(value, what: str) -> str:
    if not isinstance(value, str):          # (the logic checks the length)
        raise invalid(f"Write {what}.")
    return value


def _flag(value, message: str) -> bool:
    if not isinstance(value, bool):
        raise invalid(message)
    return value


def _ids(value, what: str) -> list[int]:
    if not isinstance(value, list) or len(value) > MAX_MEMBERS:
        raise invalid(f"{what} must be a list of ids.")
    return [json_id(item, what) for item in value]


def _mime(data: bytes) -> str:
    for magic, kind in AVATAR_FORMATS:
        if data.startswith(magic):
            return MIMES[kind]
    return "application/octet-stream"


def map_state(ops, uid: int, plot_id) -> dict:
    """What the PC map loads for a player (``refresh_map``), plus the action list and the
    manual-recon availability for the selected plot (``_check_manual_recon``)."""
    recon = dict(ops.manual_recon_availability(uid, plot_id))
    reason = str(recon.get("reason"))
    return {
        "plots": ops.list_plots(include_unrevealed=False, viewer_id=uid),
        "balances": ops.point_balances(uid),
        "operation": ops.active_operation(uid),
        "online": sorted(ops.online_user_ids(stale_after=ONLINE_STALE_S)),
        "image_stamp": ops.map_image_stamp(),
        "actions": ops.map_actions(uid),
        "manual_recon": {"available": bool(recon.get("available")), "reason": reason,
                         "text": map_rules.MANUAL_RECON_REASONS.get(reason, reason), "plot_id": plot_id},
    }


def map_image(ops, shown: str) -> dict:
    """The map image unless the phone already has this stamp (``_load_map_image``). The stamp
    is read again after the bytes, so an image the GM replaced meanwhile is not sent under
    the old stamp."""
    for _attempt in range(3):
        stamp = ops.map_image_stamp()
        if not stamp:
            return {"stamp": ""}
        if stamp == shown:
            return {"unchanged": True, "stamp": stamp}
        data = ops.map_image()
        if data is None:
            return {"stamp": ""}
        if ops.map_image_stamp() == stamp:
            return {"stamp": stamp, "image_b64": base64.b64encode(data).decode("ascii"), "mime": _mime(data)}
    raise ValueError("The map image is changing. Try again.")


def perform(ops, uid: int, action: str, plot_id, success) -> dict:
    """``qt_app.perform_map_action`` for the signed-in player (no NPC): the logic call, then,
    after a conquest, the capture post exactly as the PC's ``completed`` does it (the plot as
    this player saw it on the map)."""
    if action in FACTIONS:
        return {"result": ops.faction_recon(FACTIONS[action], uid), "announced": False}
    if action == "manual_recon":
        return {"result": ops.recon(plot_id, uid, manual=True), "announced": False}
    if action == "extract":
        return {"result": ops.extract_plot(plot_id, uid), "announced": False}
    if action == "defend":
        return {"result": ops.perform_territory_action(plot_id, uid, "DEFEND", success=success),
                "announced": False}
    seen = next((plot for plot in ops.list_plots(include_unrevealed=False, viewer_id=uid)
                 if int(plot["id"]) == plot_id), {})
    result = ops.perform_territory_action(plot_id, uid, "CONQUER", success=True)
    try:
        try:
            from . import gm_map
        except ImportError:
            from mobile import gm_map
        announced = bool(ops.announce_capture(result, dict(seen, id=plot_id), uid, on_error=_log_webhook_error,
                                              send=gm_map.keyed(ops, None, gm_map._real("send_capture"))))
    except Exception as exc:  # noqa: BLE001  (never raises by contract; a post never fails the conquest)
        _log_webhook_error(type(exc).__name__)
        announced = False
    return {"result": result, "announced": announced}


def history(ops, uid: int, admin: bool) -> dict:
    """The OPERATIONS page's action log: the GM, or a player present in the running operation."""
    active = ops.active_operation(uid)
    if not (admin or (active and active.get("present"))):
        return {"visible": False, "entries": [], "message": HISTORY_HIDDEN}
    return {"visible": True, "entries": ops.action_history(HISTORY_LIMIT)}


def add_map_routes(app: web.Application, games: dict) -> None:
    """Mount the map / operation / squad routes under /api/g/{game}/ (all need a bearer
    session: the auth middleware is deny-by-default and none of these is marked public)."""

    def context(request):
        """(the game's OperationService, signed-in user id)."""
        binding, uid = game(games, request)
        return operations_for(binding), uid

    # ------------------------------------------------------------ map
    @route
    async def get_map(request):
        ops, uid = context(request)
        selected = request.query.get("plot")
        plot_id = None if selected is None else text_id(selected, "That plot")
        return web.json_response(jsonable(await logic(map_state, ops, uid, plot_id)))

    @route
    async def get_image(request):
        ops, _uid = context(request)
        shown = request.query.get("stamp", "")
        if len(shown) > MAX_STAMP:
            shown = ""
        return web.json_response(await logic(map_image, ops, shown))

    @route
    async def action(request):
        ops, uid = context(request)
        data = await body(request)
        code = data.get("action")
        if data.get("npc_id") is not None:
            raise _forbidden(NPC_ON_PC)
        if code == "complete_mission":
            raise _forbidden(GM_ONLY_ON_PC if is_admin(request) else map_rules.COMPLETE_MISSION_REASON)
        if not isinstance(code, str) or code not in (*FACTIONS, *PLOT_ACTIONS):
            raise invalid("Choose a map action.")
        plot_id = success = None
        if code in PLOT_ACTIONS:
            if data.get("plot_id") is None:
                raise invalid(SELECT_PLOT)
            plot_id = json_id(data.get("plot_id"), "That plot")
        if code == "defend":
            # The PC asks the acting player "Did the defense succeed?"; the phone sends the answer.
            success = _flag(data.get("success"), "Say whether the defense succeeded.")
        return web.json_response(jsonable(await logic(perform, ops, uid, code, plot_id, success)))

    @route
    async def get_history(request):
        ops, uid = context(request)
        return web.json_response(jsonable(await logic(history, ops, uid, is_admin(request))))

    # ------------------------------------------------------------ operation
    @route
    async def join_operation(request):
        ops, uid = context(request)
        data = await body(request)
        operation_id = json_id(data.get("operation_id"), "That operation")
        text = _text(data.get("text"), "a short request message")
        await logic(ops.request_to_join_operation, operation_id, uid, text)
        return web.Response(status=204)

    @route
    async def leave_operation(request):
        ops, uid = context(request)
        await logic(ops.leave_operation, uid)
        return web.Response(status=204)

    # ------------------------------------------------------------ squads
    @route
    async def list_squads(request):
        ops, uid = context(request)
        return web.json_response({"squads": jsonable(await logic(ops.squads, uid))})

    @route
    async def create_squad(request):
        ops, uid = context(request)
        data = await body(request)
        name = _text(data.get("name"), "a squad name")
        members = _ids(data.get("member_ids"), "Squad members")
        leader = json_id(data.get("leader_id"), "The operations leader")
        return web.json_response({"id": await logic(ops.create_squad, name, uid, members, leader)})

    @route
    async def join_squad(request):
        ops, uid = context(request)
        squad_id = text_id(request.match_info["sid"], "That squad")
        data = await body(request)
        text = _text(data.get("text"), "a short request message")
        await logic(ops.request_squad_join, squad_id, uid, text)
        return web.Response(status=204)

    @route
    async def squad_requests(request):
        ops, uid = context(request)
        return web.json_response({"requests": jsonable(await logic(ops.pending_squad_requests, uid))})

    @route
    async def review_squad_request(request):
        ops, uid = context(request)
        request_id = text_id(request.match_info["rid"], "That request")
        data = await body(request)
        accept = _flag(data.get("accept"), "Send accept true or false.")
        await logic(ops.respond_squad_join, request_id, uid, accept)
        return web.Response(status=204)

    base = "/api/g/{game}/"
    router = app.router
    router.add_get(base + "map", get_map)
    router.add_get(base + "map/image", get_image)
    router.add_post(base + "map/action", action)
    router.add_get(base + "map/history", get_history)
    router.add_post(base + "operation/join", join_operation)
    router.add_post(base + "operation/leave", leave_operation)
    router.add_get(base + "squads", list_squads)
    router.add_post(base + "squads", create_squad)
    router.add_post(base + "squads/{sid}/join", join_squad)
    router.add_get(base + "squads/requests", squad_requests)
    router.add_post(base + "squads/requests/{rid}", review_squad_request)

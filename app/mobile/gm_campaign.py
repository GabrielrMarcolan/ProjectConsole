"""11.x phones stage 7b-3: the GM's CAMPAIGN endpoints (settings, NPC points, government intervention, mission
bank, enemy register) and the AUDIT LOG of the phone service.

Same rules as ``gm_map``: every campaign handler checks the caller is a GM BEFORE the body is read; a target
that is gone answers one uniform message. ``GET audit`` has no GM gate: it uses ``audit.read_log``'s own
access rule (an active GM, or clearance 3 and up), exactly the PC's. Settings, the bank and the enemy register
have no change token in ``live.py``: the phone refetches those screens when it opens them.
"""
from __future__ import annotations

from aiohttp import web

try:
    from .. import audit, campaign_gm
    from ..operations import BANK_FIELDS, ENEMY_CATEGORIES, NPC_POINTS_MAX
except ImportError:
    import audit
    import campaign_gm
    from operations import BANK_FIELDS, ENEMY_CATEGORIES, NPC_POINTS_MAX

try:
    from .chat import operations_for
    from .gm_battle import _require_admin
    from .gm_map import ids, run, text
    from .routes import body, game, invalid, json_id, jsonable, logic, route, text_id
except ImportError:
    from mobile.chat import operations_for
    from mobile.gm_battle import _require_admin
    from mobile.gm_map import ids, run, text
    from mobile.routes import body, game, invalid, json_id, jsonable, logic, route, text_id

MAX_LONG = 4000
MAX_URL = 500
MAX_AUDIT = 500
BANK_KEYS = tuple(key for key, _label, _kind in campaign_gm.BANK_FORM)
_LIMITS = {"title": 200, "recommended_team": 500, "rewards": 500, "image_url": MAX_URL, "thumbnail_url": MAX_URL,
           "danger": 20, "relocation_risk": 20}


def campaign_view(ops) -> dict:
    return {"settings": campaign_gm.settings_form(ops), "npc_points": ops.npc_point_balances(),
            "npc_points_max": NPC_POINTS_MAX}


def save_settings(ops, uid: int, values: dict) -> dict:
    ops.save_settings(values, uid)
    return {"settings": campaign_gm.settings_form(ops)}


def bank_list(ops) -> dict:
    rows = []
    for row in ops.mission_bank():
        row = dict(row)
        rows.append({"id": int(row["id"]), "title": row["title"], "danger": row["danger"],
                     "status": campaign_gm.bank_status(row), "label": campaign_gm.bank_row_label(row)})
    return {"missions": rows}


def bank_fields(data: dict) -> dict:
    fields = {}
    for key, value in data.items():
        if key == "enemy_ids":
            fields[key] = ids(value, "The enemies")
        elif key in BANK_KEYS:
            fields[key] = text(value, f"The {key.replace('_', ' ')}", _LIMITS.get(key, MAX_LONG))
        else:
            raise invalid(f"Unknown mission field: {key}.")
    return fields


def delete_enemy(ops, uid: int, enemy_id: int) -> None:
    if not any(int(row["id"]) == enemy_id for row in ops.enemy_registry()):
        raise ValueError(campaign_gm.ENEMY_GONE)
    ops.delete_enemy(enemy_id, uid)


def enemies(ops) -> dict:
    return {"enemies": ops.enemy_registry(), "categories": list(ENEMY_CATEGORIES)}


def audit_view(db, uid: int, limit: int) -> dict:
    rows = audit.read_log(db, uid, limit)
    return {"rows": rows, "lines": [audit.format_line(row) for row in rows], "text": audit.format_log(rows)}


def add_gm_campaign_routes(app: web.Application, games: dict) -> None:
    """Mount the GM campaign routes under /api/g/{game}/gm/campaign and GET /api/g/{game}/audit."""

    async def gate(request):
        binding, uid = game(games, request)
        await logic(_require_admin, binding.db, uid)
        return operations_for(binding), uid

    @route
    async def get_campaign(request):
        ops, _uid = await gate(request)
        return web.json_response(jsonable(await run(campaign_view, ops)))

    @route
    async def put_settings(request):
        ops, uid = await gate(request)
        data = await body(request)
        allowed = {row["key"] for row in campaign_gm.settings_form(ops)}
        if not data or any(key not in allowed for key in data):
            raise invalid("Unknown operation setting.")
        for key, value in data.items():
            if isinstance(value, bool) or not isinstance(value, int):
                raise invalid("A setting is a whole number.")
        values = data
        return web.json_response(jsonable(await run(save_settings, ops, uid, values)))

    @route
    async def put_npc_points(request):
        ops, uid = await gate(request)
        data = await body(request)
        name = text(data.get("name"), "The NPC name", 80)
        balance = data.get("balance")
        if isinstance(balance, bool) or not isinstance(balance, int):
            raise invalid("NPC base points must be a whole number.")
        await run(ops.set_npc_points, name, balance, uid)
        return web.json_response(jsonable({"npc_points": await run(ops.npc_point_balances)}))

    @route
    async def post_government(request):
        ops, uid = await gate(request)
        return web.json_response({"plots": jsonable(await run(ops.government_intervention, uid))})

    # ------------------------------------------------------------ mission bank
    @route
    async def get_bank(request):
        ops, _uid = await gate(request)
        return web.json_response(jsonable(await run(bank_list, ops)))

    @route
    async def get_bank_form(request):
        ops, _uid = await gate(request)
        raw = request.query.get("id")
        mission = None if raw is None else text_id(raw, "That mission")
        return web.json_response(jsonable(await run(campaign_gm.bank_mission_form, ops, mission)))

    @route
    async def post_bank(request):
        ops, uid = await gate(request)
        fields = bank_fields(await body(request))
        return web.json_response({"id": await run(lambda: ops.save_bank_mission(uid, None, **fields))})

    @route
    async def put_bank(request):
        ops, uid = await gate(request)
        mission = text_id(request.match_info["mid"], "That mission")
        fields = bank_fields(await body(request))
        return web.json_response({"id": await run(lambda: ops.save_bank_mission(uid, mission, **fields))})

    @route
    async def delete_bank(request):
        ops, uid = await gate(request)
        await run(ops.delete_bank_mission, text_id(request.match_info["mid"], "That mission"), uid)
        return web.Response(status=204)

    # ------------------------------------------------------------ enemy register
    @route
    async def get_enemies(request):
        ops, _uid = await gate(request)
        return web.json_response(jsonable(await run(enemies, ops)))

    @route
    async def post_enemy(request):
        ops, uid = await gate(request)
        data = await body(request)
        name = text(data.get("name"), "The enemy name", 80)
        category = text(data.get("category", "ARMED"), "The category", 20)
        equipment = text(data.get("equipment", ""), "The equipment", MAX_LONG)
        notes = text(data.get("notes", ""), "The notes", MAX_LONG)
        return web.json_response({"id": await run(ops.save_enemy, name, category, equipment, notes, uid)})

    @route
    async def delete_enemy_route(request):
        ops, uid = await gate(request)
        await run(delete_enemy, ops, uid, text_id(request.match_info["eid"], "That enemy"))
        return web.Response(status=204)

    # ------------------------------------------------------------ audit log
    @route
    async def get_audit(request):
        binding, uid = game(games, request)
        raw = request.query.get("limit")
        limit = audit.LIMIT if raw is None else min(text_id(raw, "The limit"), MAX_AUDIT)
        return web.json_response(jsonable(await run(audit_view, binding.db, uid, limit)))

    base = "/api/g/{game}/"
    router = app.router
    router.add_get(base + "gm/campaign", get_campaign)
    router.add_put(base + "gm/campaign/settings", put_settings)
    router.add_put(base + "gm/campaign/npc-points", put_npc_points)
    router.add_post(base + "gm/campaign/government", post_government)
    router.add_get(base + "gm/campaign/bank", get_bank)
    router.add_get(base + "gm/campaign/bank/form", get_bank_form)       # (before bank/{mid})
    router.add_post(base + "gm/campaign/bank", post_bank)
    router.add_put(base + "gm/campaign/bank/{mid}", put_bank)
    router.add_delete(base + "gm/campaign/bank/{mid}", delete_bank)
    router.add_get(base + "gm/campaign/enemies", get_enemies)
    router.add_post(base + "gm/campaign/enemies", post_enemy)
    router.add_delete(base + "gm/campaign/enemies/{eid}", delete_enemy_route)
    router.add_get(base + "audit", get_audit)

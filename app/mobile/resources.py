"""12.x phones stage 4: the RESOURCES endpoints of the phone service (the arsenal, the cart and
BUY, the standard loadout, the economy history) and a ficha's INVENTÁRIO and the STORAGE.

Each route calls the same logic the PC calls, with the signed-in user's id: the RESOURCES page
(``qt_app.refresh_resources`` and its cart / BUY / standard loadout handlers) on the game's
``OperationService``, and the INVENTÁRIO panel (``qt_inventory.InventoryPanel``) and the
STORAGE page (``qt_app.refresh_storage``, ``store_item``, ``take_from_storage``) on one
``InventoryService`` per game. Why an item is locked, totals and who may touch which row all
come from the logic; this module only checks the JSON's shape, maps the logic's errors
(``routes.logic``) and makes the answers plain JSON (``routes.jsonable``).
"""
from __future__ import annotations

from aiohttp import web

try:
    from .. import inventory
    from ..arsenal_icons import icon_for
except ImportError:
    import inventory
    from arsenal_icons import icon_for

try:
    from .chat import operations_for
    from .routes import body, game, invalid, is_admin, json_id, jsonable, logic, route, text_id
except ImportError:
    from mobile.chat import operations_for
    from mobile.routes import body, game, invalid, is_admin, json_id, jsonable, logic, route, text_id

HISTORY_LIMIT = 50            # (as economy_history's default)
MAX_LOAD = 80


def inventory_for(binding) -> "inventory.InventoryService":
    """One InventoryService per game binding (a new one if the binding's database changed)."""
    service = binding.inventory
    if service is None or service.db is not binding.db:
        service = binding.inventory = inventory.InventoryService(binding.db)
    return service


def with_icons(ops, rows):
    """INVENTÁRIO / STORAGE rows for the phone: each gets ``icon_key`` (the icon of the arsenal
    item it came from, as the arsenal list draws it; a row from no arsenal item: from its name, as
    ``arsenal_icons.icon_for``) and ``icon_category`` (that arsenal item's category, '' without one)."""
    arsenal = {int(item["id"]): dict(item) for item in ops.arsenal_items(include_inactive=True)}
    for row in rows:
        source = arsenal.get(int(row.get("arsenal_item_id") or 0))
        row["icon_key"] = icon_for(source if source else {"name": row.get("name")})
        row["icon_category"] = str((source or {}).get("category") or "").upper()
    return rows


def _quantity(value) -> int:
    """A JSON whole number (the logic checks its range)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise invalid("Quantity must be a whole number.")
    return value


def _flag(value, what: str) -> bool:
    if not isinstance(value, bool):
        raise invalid(f"Send {what} true or false.")
    return value


def add_resource_routes(app: web.Application, games: dict) -> None:
    """Mount the arsenal / inventory / storage routes under /api/g/{game}/ (all need a bearer
    session: the auth middleware is deny-by-default and none of these is marked public)."""

    def context(request):
        """(the game's OperationService, its InventoryService, signed-in user id)."""
        binding, uid = game(games, request)
        return operations_for(binding), inventory_for(binding), uid

    def row_id(request) -> int:
        return text_id(request.match_info["row"], "That item")

    # ------------------------------------------------------------ arsenal + cart
    @route
    async def arsenal(request):
        ops, service, uid = context(request)
        # The GM also sees deactivated items (as refresh_resources).
        include_inactive = is_admin(request)

        def own_fichas():
            # as qt_app._own_fichas: the viewer's own fichas (★ first), for BUY FOR
            try:
                return service.my_fichas(uid, own_only=True)
            except (ValueError, PermissionError):
                return []

        def load():
            offer = ops.arsenal_offer(uid, include_inactive=include_inactive)
            # line prices, TOTAL and NOT ENOUGH (short: BUY off) as the RESOURCES page shows them
            summary = ops.cart_summary(ops.user_loadout(uid), offer["resources"], offer["data"])
            standard = [dict(row) for row in ops.standard_loadout(uid)]
            std_r, std_d = ops.cart_total(standard)
            return jsonable({
                "offer": offer, "cart": summary["rows"], "cart_total": summary["total"],
                "cart_short": summary["short"], "standard": standard, "standard_total": {"resources": std_r, "data": std_d},
                "limits": ops.arsenal_limits_for(uid), "fichas": own_fichas()})
        return web.json_response(await logic(load))

    async def item_id(request) -> int:
        return json_id((await body(request)).get("item_id"), "That item")

    @route
    async def cart_add(request):
        ops, _, uid = context(request)
        await logic(ops.acquire_arsenal_item, uid, await item_id(request))
        return web.Response(status=204)

    @route
    async def cart_remove(request):
        ops, _, uid = context(request)
        await logic(ops.release_arsenal_item, uid, await item_id(request))
        return web.Response(status=204)

    @route
    async def cart_clear(request):
        ops, _, uid = context(request)
        await logic(ops.clear_cart, uid)
        return web.Response(status=204)

    @route
    async def buy(request):
        ops, _, uid = context(request)
        sheet_id = (await body(request)).get("sheet_id")
        # None = the main ficha (★), 0 = the STORAGE, else one of the player's fichas (the logic checks)
        if not (sheet_id is None or (type(sheet_id) is int and sheet_id == 0)):
            sheet_id = json_id(sheet_id, "That ficha")
        return web.json_response({"result": jsonable(await logic(ops.buy_cart, uid, sheet_id))})

    @route
    async def standard_save(request):
        ops, _, uid = context(request)
        return web.json_response({"result": jsonable(await logic(ops.save_standard_loadout, uid))})

    @route
    async def standard_apply(request):
        ops, _, uid = context(request)
        return web.json_response({"result": jsonable(await logic(ops.apply_standard_loadout, uid))})

    @route
    async def history(request):
        ops, _, uid = context(request)
        rows = await logic(ops.economy_history, uid, limit=HISTORY_LIMIT)
        return web.json_response({"history": jsonable(rows)})

    # ------------------------------------------------------------ INVENTÁRIO
    @route
    async def sheet_inventory(request):
        ops, service, uid = context(request)
        sid = text_id(request.match_info["sid"], "That ficha")

        def load():
            result = service.inventory(sid, uid)
            with_icons(ops, result["items"])
            return result
        return web.json_response(jsonable(await logic(load)))

    @route
    async def equip(request):
        _, service, uid = context(request)
        rid = row_id(request)
        equipped = _flag((await body(request)).get("equipped"), "equipped")
        return web.json_response({"result": jsonable(await logic(service.equip, rid, uid, equipped))})

    @route
    async def use(request):
        _, service, uid = context(request)
        rid = row_id(request)
        return web.json_response({"result": jsonable(await logic(service.use_item, rid, uid))})

    @route
    async def load(request):
        _, service, uid = context(request)
        rid = row_id(request)
        # the load's name, as the PC's picker sends it (qt_inventory.change_load)
        wanted = (await body(request)).get("load")
        if not isinstance(wanted, str) or not wanted or len(wanted) > MAX_LOAD:
            raise invalid("Pick one of the item's loads.")
        return web.json_response({"result": jsonable(await logic(service.set_load, rid, wanted, uid))})

    @route
    async def donate(request):
        _, service, uid = context(request)
        rid = row_id(request)
        quantity = _quantity((await body(request)).get("quantity"))
        return web.json_response({"result": jsonable(await logic(service.donate_item, rid, quantity, uid))})

    @route
    async def store(request):
        _, service, uid = context(request)
        rid = row_id(request)
        data = await body(request)
        quantity = _quantity(data.get("quantity"))
        shared = _flag(data.get("shared"), "shared")
        return web.json_response({"result": jsonable(
            await logic(service.store_item, rid, quantity, uid, shared))})

    # ------------------------------------------------------------ STORAGE
    @route
    async def storage(request):
        ops, service, uid = context(request)

        def load():
            # + the fichas TAKE can put items in, as the PC's STORAGE page lists them
            # (qt_app.refresh_storage: my_fichas, the GM gets every ficha in name order)
            rows = service.storage(uid)
            with_icons(ops, rows["mine"] + rows["shared"])
            return {**rows, "fichas": service.my_fichas(uid)}
        return web.json_response(jsonable(await logic(load)))

    @route
    async def take(request):
        _, service, uid = context(request)
        storage_id = text_id(request.match_info["id"], "That item")
        data = await body(request)
        sheet_id = json_id(data.get("sheet_id"), "That ficha")
        quantity = _quantity(data.get("quantity"))
        return web.json_response({"result": jsonable(
            await logic(service.take_from_storage, storage_id, sheet_id, quantity, uid))})

    base = "/api/g/{game}/"
    router = app.router
    router.add_get(base + "arsenal", arsenal)
    router.add_post(base + "arsenal/cart/add", cart_add)
    router.add_post(base + "arsenal/cart/remove", cart_remove)
    router.add_post(base + "arsenal/cart/clear", cart_clear)
    router.add_post(base + "arsenal/buy", buy)
    router.add_post(base + "arsenal/standard/save", standard_save)
    router.add_post(base + "arsenal/standard/apply", standard_apply)
    router.add_get(base + "economy/history", history)
    router.add_get(base + "sheets/{sid}/inventory", sheet_inventory)
    router.add_post(base + "inventory/{row}/equip", equip)
    router.add_post(base + "inventory/{row}/use", use)
    router.add_post(base + "inventory/{row}/load", load)
    router.add_post(base + "inventory/{row}/donate", donate)
    router.add_post(base + "inventory/{row}/store", store)
    router.add_get(base + "storage", storage)
    router.add_post(base + "storage/{id}/take", take)

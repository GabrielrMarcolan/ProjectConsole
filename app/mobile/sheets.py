"""12.x phones stage 3: the sheet (ficha) endpoints of the phone service.

Each route calls the same ``SheetService`` method the PC's FICHAS page calls
(``qt_fichas.FichasView``), with the signed-in user's id, on one
``SheetService(db, player_requests=True)`` per game (as ``qt_app.py`` builds it): a player's
edit, new ficha or delete becomes a request to the GM, and the logic checks who may do
what. A roll is also queued for Discord through the game's battle service, as the PC does
(``main.battle.queue_general_roll``). This module only checks the shape of the JSON and maps
the logic's errors (``routes.logic``): ``PermissionError`` -> 403, ``ValueError`` -> 400.
"""
from __future__ import annotations

from aiohttp import web

try:
    from .. import fichas, systems
except ImportError:
    import fichas
    import systems

try:
    from .routes import body, game, invalid, logic, route, text_id
    from .server import USER_KEY, _flag
except ImportError:
    from mobile.routes import body, game, invalid, logic, route, text_id
    from mobile.server import USER_KEY, _flag

# The pin picture route: the largest picture the logic takes (base64 text), plus room for the JSON.
MAX_TOKEN_UPLOAD = fichas.SheetService.MAX_TOKEN_BYTES + 64 * 1024
MAX_KEY = 60
MAX_NOTE = 2000
MAX_STAT_BITS = 31            # (a ± of VIDA / FV: the PC sends ±1)
GM_FIELDS = ("equipment", "movement_bonus", "resistance")


def sheets_for(binding) -> "fichas.SheetService":
    """One SheetService per game binding (a new one if the binding's database changed)."""
    service = binding.sheets
    if service is None or service.db is not binding.db:
        service = binding.sheets = fichas.SheetService(binding.db, player_requests=True)
    return service


def battle_for(binding):
    """The game's battle service (the PC's ``main.battle``), made on first use."""
    battle = binding.battle
    if battle is None or getattr(battle, "db", None) is not binding.db:
        battle = binding.battle = systems.battle_service(binding.db)
    return battle


def _object(value, what: str):
    """A JSON object or None (left out)."""
    if value is not None and not isinstance(value, dict):
        raise invalid(f"{what} must be an object.")
    return value


def _stat(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value.bit_length() > MAX_STAT_BITS:
        raise invalid(f"{label} must be a whole number.")
    return value


def _custom_dice(value):
    value = _object(value, "The custom dice")
    for spec in (value or {}).values():
        if not isinstance(spec, (dict, str, int, float)) or isinstance(spec, bool):
            raise invalid("Each custom die must be an object.")
    return value


def _keep_attacks(service, sid: int, uid: int, dice):
    """A die sent without ``ataque`` keeps the stored shape (the phone's editor leaves it out when it did not
    touch it); one sent with ``ataque`` (a shape, or null / {} to clear it) is saved through the same
    ``clean_attack`` rule as the PC's sheet editor (fichas.update_sheet)."""
    if not dice or all(not isinstance(spec, dict) or "ataque" in spec for spec in dice.values()):
        return dice
    stored = ((service.get_sheet(sid, uid).get("data") or {}).get("dados") or {}).get("custom") or {}
    kept = {}
    for name, spec in dice.items():
        if isinstance(spec, dict) and "ataque" not in spec:
            old = stored.get(str(name).strip().replace(" ", "_")[:30])
            if isinstance(old, dict) and old.get("ataque"):
                spec = {**spec, "ataque": old["ataque"]}
        kept[name] = spec
    return kept


def clean_dice_attacks(sheet) -> None:
    """The phone's die editor shows what the PC editor shows: each die's ``ataque`` through
    ``clean_attack`` (legacy shapes converted; null stays null; one that cannot be read, null)."""
    custom = (((sheet or {}).get("data") or {}).get("dados") or {}).get("custom")
    if not isinstance(custom, dict):
        return
    for spec in custom.values():
        if isinstance(spec, dict) and spec.get("ataque") is not None:
            try:
                spec["ataque"] = fichas.clean_attack(spec["ataque"]) if isinstance(spec["ataque"], dict) else None
            except (ValueError, TypeError):
                spec["ataque"] = None


def _equipment(value):
    value = _object(value, "The equipment")
    if value is not None and "apetrechos" in value and not isinstance(value["apetrechos"], list):
        raise invalid("The apetrechos must be a list.")
    return value


def _movement_bonus(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value.bit_length() > MAX_STAT_BITS:
        raise invalid("The movement bonus must be a whole number.")
    return value


def _is_admin(request) -> bool:
    """The signed-in user is a GM (their role as the auth check just read it)."""
    return bool(request[USER_KEY]["is_admin"])


def _discord_linked(db, user_id: int) -> bool:
    """As the PC's FICHAS page (refresh): the user's Discord id is set."""
    with db.connect() as con:
        row = con.execute("SELECT discord_id FROM users WHERE id=?", (int(user_id),)).fetchone()
    return bool(row is not None and str(row["discord_id"] or "").strip())


def add_sheet_routes(app: web.Application, games: dict) -> None:
    """Mount the sheet routes under /api/g/{game}/ (all need a bearer session: the auth
    middleware is deny-by-default and none of these is marked public)."""

    def context(request):
        """(the game binding, its SheetService, signed-in user id)."""
        binding, uid = game(games, request)
        return binding, sheets_for(binding), uid

    def sheet_id(request) -> int:
        return text_id(request.match_info["sid"], "That sheet")

    @route
    async def list_sheets(request):
        binding, service, uid = context(request)
        admin = _is_admin(request)

        def load():
            # as FichasView.refresh (+ the GM's REQUESTS count, _load_extras)
            return {"sheets": service.list_sheets(uid), "version": service.sheets_version(),
                    "attribute_limit": service.attribute_limit(),
                    "discord_linked": _discord_linked(binding.db, uid),
                    "requests_waiting": service.requests_waiting() if admin else 0}
        return web.json_response(await logic(load))

    @route
    async def get_sheet(request):
        _, service, uid = context(request)
        sid = sheet_id(request)

        def load():
            # as FichasView._load_extras: my request still waiting for this ficha, and WHY
            sheet = service.get_sheet(sid, uid)
            clean_dice_attacks(sheet)
            requests = service.sheet_requests(uid, history=0)
            mine = [item for item in requests.get("pending") or []
                    if item.get("sheet_id") == sid and int(item["requester_id"]) == uid]
            return {"sheet": sheet, "explain": service.explain(sid, uid),
                    "my_request": mine[-1] if mine else None}
        return web.json_response(await logic(load))

    @route
    async def create(request):
        _, service, uid = context(request)
        data = await body(request)
        name = data.get("name")
        if not isinstance(name, str):
            raise invalid("Sheet names are one word (no spaces), like on Discord: !ficha criar <nome>.")
        owner = data.get("owner_discord_id")
        if owner is not None and (isinstance(owner, bool) or not isinstance(owner, (str, int))):
            raise invalid("A Discord ID is a long number.")
        result = await logic(service.create_sheet, name, data.get("vigor"), data.get("tecnica"),
                             data.get("mente"), data.get("nucleo"), uid, owner_discord_id=owner)
        return web.json_response({"result": result})

    @route
    async def update(request):
        _, service, uid = context(request)
        sid = sheet_id(request)
        data = await body(request)
        args = {"attributes": _object(data.get("attributes"), "The attributes"),
                "powers": _object(data.get("powers"), "The pontos de poder"),
                "custom_dice": _custom_dice(data.get("custom_dice")),
                "modes": _object(data.get("modes"), "The modes"),
                "equipment": _equipment(data.get("equipment")),
                "movement_bonus": _movement_bonus(data.get("movement_bonus")),
                "resistance": _object(data.get("resistance"), "The resistance")}

        if not _is_admin(request):
            # as FichasView.save: a player sends no equipment / movement bonus / resistance
            args.update(dict.fromkeys(GM_FIELDS))

        def save():
            args["custom_dice"] = _keep_attacks(service, sid, uid, args["custom_dice"])
            return service.update_sheet(sid, uid, **args)
        return web.json_response({"result": await logic(save)})

    @route
    async def adjust(request):
        _, service, uid = context(request)
        sid = sheet_id(request)
        data = await body(request)
        vida = _stat(data.get("vida", 0), "VIDA")
        vontade = _stat(data.get("vontade", 0), "FORÇA DE VONTADE")
        vida_atual, vontade_atual = await logic(service.adjust_stats, sid, uid, vida=vida, vontade=vontade)
        return web.json_response({"vida_atual": vida_atual, "forca_vontade_atual": vontade_atual})

    @route
    async def roll(request):
        binding, service, uid = context(request)
        sid = sheet_id(request)
        key = (await body(request)).get("key")
        if not isinstance(key, str) or not key.strip() or len(key) > MAX_KEY:
            raise invalid("That attribute or custom die does not exist.")

        def run():
            # as FichasView.roll: the roll also goes to Discord
            result = service.roll(sid, key, uid)
            battle_for(binding).queue_general_roll(result)
            return result
        return web.json_response(await logic(run))

    @route
    async def principal(request):
        _, service, uid = context(request)
        sid = sheet_id(request)
        await logic(service.set_principal, sid, uid)
        return web.Response(status=204)

    @route
    async def delete(request):
        _, service, uid = context(request)
        sid = sheet_id(request)
        return web.json_response({"result": await logic(service.delete_sheet, sid, uid)})

    @_flag(_lsh_upload=MAX_TOKEN_UPLOAD)
    @route
    async def token(request):
        _, service, uid = context(request)
        sid = sheet_id(request)
        image = (await body(request)).get("image_b64")
        if not isinstance(image, str):
            raise invalid("That isn't a picture.")
        await logic(service.set_token, sid, uid, image)
        return web.Response(status=204)

    @route
    async def requests(request):
        _, service, uid = context(request)
        return web.json_response(await logic(service.sheet_requests, uid, history=10))

    @route
    async def cancel(request):
        _, service, uid = context(request)
        rid = text_id(request.match_info["rid"], "That request")
        await logic(service.cancel_request, rid, uid)
        return web.Response(status=204)

    @route
    async def decide(request):
        _, service, uid = context(request)
        rid = text_id(request.match_info["rid"], "That request")
        data = await body(request)
        accept, note = data.get("accept"), data.get("note", "")
        if not isinstance(accept, bool):
            raise invalid("Send accept true or false.")
        if note is None:
            note = ""
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            raise invalid("The note must be text.")
        await logic(service.decide_request, rid, accept, uid, note=note)
        return web.Response(status=204)

    base = "/api/g/{game}/"
    router = app.router
    router.add_get(base + "sheets", list_sheets)
    router.add_post(base + "sheets", create)
    router.add_get(base + "sheets/{sid}", get_sheet)
    router.add_post(base + "sheets/{sid}/update", update)
    router.add_post(base + "sheets/{sid}/adjust", adjust)
    router.add_post(base + "sheets/{sid}/roll", roll)
    router.add_post(base + "sheets/{sid}/principal", principal)
    router.add_post(base + "sheets/{sid}/delete", delete)
    router.add_post(base + "sheets/{sid}/token", token)
    router.add_get(base + "sheet-requests", requests)
    router.add_post(base + "sheet-requests/{rid}/cancel", cancel)
    router.add_post(base + "sheet-requests/{rid}/decide", decide)

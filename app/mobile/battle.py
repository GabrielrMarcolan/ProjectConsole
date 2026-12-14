"""12.x phones stage 6: the TACTICAL BATTLE (player side) endpoints of the phone service.

Each route calls the same ``BattleService`` method the PC battle page calls (``qt_app``:
``load_session_state``, ``move_pin``, ``damage_roll``, ``roll_for_pin``, ``roll_save``,
``dash``, ``_react``, ``set_aura``, ``use_reforco``, ``perk_options`` / ``request_perk``)
with the signed-in user's id; the logic decides who may do what. A player sees exactly what
``session_state(session_id, uid)`` gives them (hidden and fogged pins, enemy HP and the GM's
presets never leave it: nothing else is queried here), and the reach / aim previews come
from the same state (``BattleService.reach`` / ``preview``). The GM's battle tools live in gm_battle.py (stage 7b-2).
"""
from __future__ import annotations

from aiohttp import web

try:
    from .routes import Refused, body, game, invalid, is_admin, json_id, jsonable, logic, route, text_id
    from .server import _error
    from .sheets import battle_for, sheets_for
except ImportError:
    from mobile.routes import Refused, body, game, invalid, is_admin, json_id, jsonable, logic, route, text_id
    from mobile.server import _error
    from mobile.sheets import battle_for, sheets_for

MAX_KEY = 60
MAX_NOTE = 200
MAX_PERKS = 20
MAX_KNOWN = 200
MAX_COORD = 10000
NO_BATTLE = "There is no live battle for you right now."
AIM_OFF_BOARD = "That cell is outside the board."
GM_ONLY = "That is a GM tool: it stays on the PC."


def _coord(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_COORD:
        raise invalid(f"{what} is not valid.")
    return value


def _cell_number(text: str) -> int:
    """A cell number from a query string (digits only, 0 allowed)."""
    if not (text.isascii() and text.isdigit() and len(text) <= 5):
        raise invalid("The aim is not valid.")
    return _coord(int(text), "The aim")


def _text(value, what: str, limit: int = MAX_KEY) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise invalid(f"{what} is not valid.")
    return value


def _optional_id(value, what: str):
    return None if value is None else json_id(value, what)


def _aim(data: dict):
    """(x, y) from ``aim: {x, y}`` or None when it is left out."""
    aim = data.get("aim")
    if aim is None:
        return None
    if not isinstance(aim, dict):
        raise invalid("The aim must be a cell {x, y}.")
    return (_coord(aim.get("x"), "The aim"), _coord(aim.get("y"), "The aim"))


def _known(text: str) -> dict:
    """``known=12:3,15:1``: the pin pictures (sheet id : version) the phone already has."""
    found = {}
    for part in text.split(",")[:MAX_KNOWN]:
        if not part:
            continue
        sheet, _, version = part.partition(":")
        if not (sheet.isascii() and sheet.isdigit() and version.isascii() and version.isdigit()
                and len(sheet) < 19 and len(version) < 19):
            raise invalid("The known pictures list is not valid.")
        found[int(sheet)] = int(version)
    return found


def live_session(battle, uid: int) -> int:
    """The id of the viewer's live battle (``live_battle_for``), or the logic-style refusal."""
    live = battle.live_battle_for(uid)
    if not live:
        raise ValueError(NO_BATTLE)
    return int(live["id"])


def check_aim(battle, uid: int, aim, state=None) -> None:
    """The aim must be a cell inside the live battle's board (400 ``invalid`` otherwise);
    ``state`` is the viewer's ``session_state`` when the caller already built it."""
    if state is None:
        state = battle.session_state(live_session(battle, uid), uid)
    session = state["session"]
    if not (0 <= aim[0] < int(session["grid_cols"]) and 0 <= aim[1] < int(session["grid_rows"])):
        raise ValueError(AIM_OFF_BOARD)


def battle_view(battle, sheets, uid: int, known: dict, shown: str) -> dict:
    """What the PC loads for a player: the live battle's ``session_state`` for this viewer,
    its change token, the reactions / requests waiting on them, the pin pictures the phone
    does not have yet (``SheetService.tokens``) and the terrain types for drawing."""
    live = battle.live_battle_for(uid)
    if not live:
        return {"battle": None}
    session_id = int(live["id"])
    version = battle.session_version(session_id)
    if shown and version == shown:
        return {"battle": live, "unchanged": True, "version": version}
    state = battle.session_state(session_id, uid)
    sheet_ids = [pin["sheet_id"] for pin in state["pins"] if pin.get("sheet_id") and pin.get("token_version")]
    return {
        "battle": live,
        "version": version,
        "state": state,
        "pending": {"reactions": state["reactions"], "requests": state["requests"]},
        "tokens": sheets.tokens(sheet_ids, known),
        "terrain_types": battle.terrain_types(uid),
    }


def add_battle_routes(app: web.Application, games: dict) -> None:
    """Mount the battle routes under /api/g/{game}/battle (all need a bearer session: the auth
    middleware is deny-by-default and none of these is marked public)."""

    def context(request, play=True):
        """(the game's BattleService, signed-in user id, the binding). A GM is refused on every
        route but the read of the board: the GM's powers stay on the PC (as the map routes do)."""
        binding, uid = game(games, request)
        if play and is_admin(request):
            raise Refused(_error(403, "forbidden", GM_ONLY))
        return battle_for(binding), uid, binding

    def pin_of(data: dict) -> int:
        return json_id(data.get("pin_id"), "That pin")

    @route
    async def get_battle(request):
        battle, uid, binding = context(request, play=False)
        shown = request.query.get("version", "")[:200]
        known = _known(request.query.get("known", ""))
        found = await logic(battle_view, battle, sheets_for(binding), uid, known, shown)
        return web.json_response(jsonable(found))

    @route
    async def get_background(request):
        battle, uid, _binding = context(request, play=False)

        def work():
            return {"background": battle.background(live_session(battle, uid), uid)}
        return web.json_response(jsonable(await logic(work)))

    @route
    async def get_reach(request):
        battle, uid, _binding = context(request)
        pin_id = text_id(request.query.get("pin", ""), "That pin")

        def work():
            return battle.reach(live_session(battle, uid), pin_id, uid)
        return web.json_response(jsonable(await logic(work)))

    @route
    async def get_preview(request):
        battle, uid, _binding = context(request)
        pin_id = text_id(request.query.get("pin", ""), "That pin")
        key = _text(request.query.get("key"), "That attack")
        x, y = request.query.get("x"), request.query.get("y")
        if (x is None) != (y is None):
            raise invalid("Send both x and y, or neither.")
        aim = None if x is None else (_cell_number(x), _cell_number(y))

        def work():
            session_id = live_session(battle, uid)
            state = battle.session_state(session_id, uid)          # (built once: bounds check and preview)
            if aim is not None:
                check_aim(battle, uid, aim, state)
            return battle.preview(session_id, pin_id, key, aim, uid, state=state)
        return web.json_response(jsonable(await logic(work)))

    @route
    async def move(request):
        battle, uid, _binding = context(request)
        data = await body(request)
        pin_id = pin_of(data)
        x, y = _coord(data.get("x"), "The cell"), _coord(data.get("y"), "The cell")
        return web.json_response(jsonable(await logic(battle.move_pin, pin_id, x, y, uid)))

    @route
    async def attack(request):
        battle, uid, _binding = context(request)
        data = await body(request)
        pin_id = pin_of(data)
        key = _text(data.get("key"), "That attack")
        target = _optional_id(data.get("target_pin_id"), "That target")
        aim = _aim(data)
        extra = {} if aim is None else {"aim": aim}

        def work():
            if aim is not None:
                check_aim(battle, uid, aim)
            return battle.damage_roll(pin_id, key, target, uid, **extra)
        return web.json_response(jsonable(await logic(work)))

    @route
    async def dash(request):
        battle, uid, _binding = context(request)
        data = await body(request)
        return web.json_response(jsonable(await logic(battle.dash, pin_of(data), uid)))

    @route
    async def react(request):
        battle, uid, _binding = context(request)
        data = await body(request)
        request_id = json_id(data.get("request_id"), "That request")
        reaction = _text(data.get("reaction"), "That reaction")
        counter = data.get("counter_key")
        counter = None if counter is None else _text(counter, "That counter attack")
        perks = data.get("perks", [])
        if not isinstance(perks, list) or len(perks) > MAX_PERKS:
            raise invalid("The perks must be a list.")
        perks = [_text(item, "That perk") for item in perks]
        found = await logic(battle.react, request_id, reaction, uid, counter_key=counter,
                            perks=perks)       # (never a typed counter damage: that is the GM's, on the PC)
        return web.json_response(jsonable(found))

    @route
    async def initiative(request):
        battle, uid, _binding = context(request)
        data = await body(request)
        return web.json_response(jsonable(await logic(battle.roll_initiative, pin_of(data), uid)))

    @route
    async def save(request):
        battle, uid, _binding = context(request)
        data = await body(request)
        condition = _text(data.get("condition"), "That condition")
        return web.json_response(jsonable(await logic(battle.roll_save, pin_of(data), condition, uid)))

    @route
    async def roll(request):
        battle, uid, _binding = context(request)
        data = await body(request)
        key = _text(data.get("key"), "That die")
        return web.json_response(jsonable(await logic(battle.roll_for_pin, pin_of(data), key, uid)))

    @route
    async def get_perks(request):
        battle, uid, _binding = context(request)
        pin_id = text_id(request.query.get("pin", ""), "That pin")
        return web.json_response({"perks": jsonable(await logic(battle.perk_options, pin_id, uid))})

    @route
    async def use_perk(request):
        battle, uid, _binding = context(request)
        data = await body(request)
        key = _text(data.get("key"), "That perk")
        note = data.get("note", "")
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            raise invalid("The note is too long.")
        target = _optional_id(data.get("target_pin_id"), "That target")
        choice = data.get("choice")
        if choice is not None:
            choice = _text(choice, "That choice", MAX_NOTE)
        amount = data.get("amount")
        if amount is not None and (isinstance(amount, bool) or not isinstance(amount, int)
                                   or not 0 <= amount <= 1_000_000):
            raise invalid("The amount is not valid.")
        found = await logic(battle.request_perk, pin_of(data), key, note, uid, target_pin_id=target,
                            choice=choice, amount=amount)
        return web.json_response(jsonable(found))

    @route
    async def aura(request):
        battle, uid, _binding = context(request)
        data = await body(request)
        on = data.get("on")
        if not isinstance(on, bool):
            raise invalid("Send on true or false.")
        return web.json_response(jsonable(await logic(battle.set_aura, pin_of(data), on, uid)))

    @route
    async def reforco(request):
        battle, uid, _binding = context(request)
        data = await body(request)
        return web.json_response(jsonable(await logic(battle.use_reforco, pin_of(data), uid)))

    base = "/api/g/{game}/battle"
    router = app.router
    router.add_get(base, get_battle)
    router.add_get(base + "/background", get_background)
    router.add_get(base + "/reach", get_reach)
    router.add_get(base + "/preview", get_preview)
    router.add_post(base + "/move", move)
    router.add_post(base + "/attack", attack)
    router.add_post(base + "/dash", dash)
    router.add_post(base + "/react", react)
    router.add_post(base + "/initiative", initiative)
    router.add_post(base + "/save", save)
    router.add_post(base + "/roll", roll)
    router.add_get(base + "/perks", get_perks)
    router.add_post(base + "/perk", use_perk)
    router.add_post(base + "/aura", aura)
    router.add_post(base + "/reforco", reforco)

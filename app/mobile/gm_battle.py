"""11.x phones stage 7b-2: the GM's tactical BATTLE endpoints of the phone service.

Each route calls the same ``BattleService`` method / ``battle_gm`` rule the PC's BATTLE page calls, as
the signed-in user. Every handler checks the caller is a GM (``gm_forms.require_admin``, read fresh
from the database) BEFORE the body is read; the logic's own ``_admin`` checks stay as the second
lock. A session / pin / request that is gone answers one uniform message (the logic's own texts for
them are mapped here, in the route layer only).
"""
from __future__ import annotations

import json

from aiohttp import web

try:
    from .. import battle_gm, gm_forms, targeting
except ImportError:
    import battle_gm
    import gm_forms
    import targeting

try:
    from .battle import _known
    from .routes import Refused, body, game, invalid, json_id, jsonable, logic, route, text_id
    from .server import _flag as mark
    from .sheets import battle_for, sheets_for
except ImportError:
    from mobile.battle import _known
    from mobile.routes import Refused, body, game, invalid, json_id, jsonable, logic, route, text_id
    from mobile.server import _flag as mark
    from mobile.sheets import battle_for, sheets_for

MAX_CELLS = 400
MAX_TEXT = 200
MAX_IDS = 200
MAX_COORD = 10000
MAX_BACKGROUND_UPLOAD = 4_600_000        # (the logic's 3 MB limit in base64 plus the JSON around it)
MAX_BACKGROUND_CHARS = 4_550_000
# The logic's texts for a target that is gone -> the uniform ones (route layer only).
_GONE = {
    "Battle session not found.": battle_gm.SESSION_GONE,
    "Pin not found.": battle_gm.PIN_GONE,
    "That damage request no longer exists.": battle_gm.REQUEST_GONE,
    "That damage request was already answered.": battle_gm.REQUEST_GONE,
}
_MENU_PIN_KEYS = ("adjust_hp", "update_pin", "add_condition", "drop", "set_follow", "carry", "delete_pin")


def _whole(value, what: str, low: int | None = None, high: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or (low is not None and value < low) \
            or (high is not None and value > high):
        raise invalid(f"{what} is not valid.")
    return value


def _text(value, what: str, limit: int = MAX_TEXT, required: bool = True) -> str:
    if not isinstance(value, str) or (required and not value.strip()) or len(value) > limit:
        raise invalid(f"{what} is not valid.")
    return value


def _flag(value, what: str) -> bool:
    if not isinstance(value, bool):
        raise invalid(f"Send {what} true or false.")
    return value


def _scalar(value, what: str):
    if value is not None and (isinstance(value, (dict, list)) or isinstance(value, float)
                              or (isinstance(value, str) and len(value) > MAX_TEXT)):
        raise invalid(f"{what} is not valid.")
    return value


def _object(value, what: str) -> dict:
    if not isinstance(value, dict):
        raise invalid(f"{what} must be an object.")
    return value


def _cells(value) -> list:
    if not isinstance(value, list) or not value or len(value) > MAX_CELLS:
        raise invalid(f"Send 1 to {MAX_CELLS} cells.")
    out = []
    for cell in value:
        if not isinstance(cell, list) or len(cell) != 2:
            raise invalid("A cell is [x, y].")
        out.append((_whole(cell[0], "The cell", 0, MAX_COORD), _whole(cell[1], "The cell", 0, MAX_COORD)))
    return out


def _aim(data: dict):
    aim = data.get("aim")
    if aim is None:
        return None
    if not isinstance(aim, dict):
        raise invalid("The aim must be a cell {x, y}.")
    return (_whole(aim.get("x"), "The aim", 0, MAX_COORD), _whole(aim.get("y"), "The aim", 0, MAX_COORD))


def _optional_id(value, what: str):
    return None if value is None else json_id(value, what)


def _message_of(refused: Refused) -> str:
    try:
        return str(json.loads(refused.response.text)["message"])
    except (ValueError, KeyError, TypeError):
        return ""


async def run(fn, *args, **kwargs):
    """``routes.logic`` with the uniform missing-target texts."""
    try:
        return await logic(fn, *args, **kwargs)
    except Refused as refused:
        if refused.response.status == 400 and _message_of(refused) in _GONE:
            raise invalid(_GONE[_message_of(refused)]) from None
        raise


def _answer(value):
    return web.json_response({"result": jsonable(value)})


def _require_admin(db, uid) -> None:
    row = db.get_user(uid)
    if row is None or not row["active"]:
        raise PermissionError("An active authenticated user is required.")
    gm_forms.require_admin(dict(row))


def session_of_pin(battle, pin_id: int) -> int:
    with battle.db.connect() as con:
        try:
            return int(battle._pin(con, pin_id)["session_id"])
        except ValueError:
            raise ValueError(battle_gm.PIN_GONE) from None


def need_session(battle, session_id: int) -> None:
    if battle.session_version(session_id) is None:
        raise ValueError(battle_gm.SESSION_GONE)


def gm_state(battle, uid: int, session_id: int) -> dict:
    return battle.session_state(session_id, uid)


def pin_in(state: dict, pin_id: int) -> dict:
    pin = next((item for item in state["pins"] if int(item["id"]) == int(pin_id)), None)
    if pin is None:
        raise ValueError(battle_gm.PIN_GONE)
    return pin


def board(battle, binding, uid: int, session_id: int, known: dict, shown: str) -> dict:
    version = battle.session_version(session_id)
    if version is None:
        raise ValueError(battle_gm.SESSION_GONE)
    if shown and version == shown:
        return {"version": version, "unchanged": True}
    state = battle.session_state(session_id, uid)
    terrains = battle.terrain_types(uid)
    rows = battle_gm.request_rows(state)
    accept, deny = battle_gm.bulk_labels(len(rows))
    sheet_ids = [pin["sheet_id"] for pin in state["pins"] if pin.get("sheet_id") and pin.get("token_version")]
    return {
        "version": version, "state": state,
        "tokens": sheets_for(binding).tokens(sheet_ids, known),
        "terrain_types": terrains,
        "condition_choices": battle_gm.condition_choices(binding.system, state.get("condition_types") or []),
        "brushes": battle_gm.brushes(terrains),
        "door_form": battle_gm.door_form(),
        "fog_menu": battle_gm.fog_menu(state["session"]),
        "requests": rows,
        "session_form": battle_gm.session_form(),
        "bulk": {"enabled": len(rows) > 1, "accept_label": accept, "deny_label": deny},
    }


def add_gm_battle_routes(app: web.Application, games: dict) -> None:
    """Mount the GM battle routes under /api/g/{game}/gm/battle (bearer sessions; GMs only)."""

    async def gate(request):
        """(binding, BattleService, user id): the caller is a GM, checked before any body is read."""
        binding, uid = game(games, request)
        await logic(_require_admin, binding.db, uid)
        return binding, battle_for(binding), uid

    def pid_of(request) -> int:
        return text_id(request.match_info["pid"], "That pin")

    def sid_of(request) -> int:
        return text_id(request.match_info["sid"], "That battle session")

    # ------------------------------------------------------------ sessions
    @route
    async def list_sessions(request):
        _binding, battle, _uid = await gate(request)
        return web.json_response(jsonable({"sessions": await run(battle.list_sessions),
                                           "form": battle_gm.session_form()}))

    @route
    async def create_session(request):
        _binding, battle, uid = await gate(request)
        data = await body(request)
        title = _text(data.get("title"), "The name", 80)
        cols, rows = _whole(data.get("cols"), "The width"), _whole(data.get("rows"), "The height")
        return web.json_response({"id": await run(battle.create_session, title, cols, rows, uid)})

    @route
    async def edit_session(request):
        _binding, battle, uid = await gate(request)
        sid = sid_of(request)
        data = await body(request)
        title = None if "title" not in data else _text(data["title"], "The name", 80)
        cols = None if "cols" not in data else _whole(data["cols"], "The width")
        rows = None if "rows" not in data else _whole(data["rows"], "The height")
        await run(battle.resize_session, sid, cols, rows, uid, title=title)
        return web.Response(status=204)

    @route
    async def delete_session(request):
        _binding, battle, uid = await gate(request)
        await run(battle.delete_session, sid_of(request), uid)
        return web.Response(status=204)

    def action(method_name):
        @route
        async def handler(request):
            _binding, battle, uid = await gate(request)
            return _answer(await run(getattr(battle, method_name), sid_of(request), uid))
        return handler

    @route
    async def from_mission(request):
        _binding, battle, uid = await gate(request)
        plot = json_id((await body(request)).get("plot_id"), "That plot")
        found = await run(battle.create_from_mission, plot, uid)
        session_id, created = found
        return web.json_response({"session_id": int(session_id), "created": bool(created),
                                  "message": battle_gm.mission_battle_message(created)})

    # ------------------------------------------------------------ the board
    @route
    async def get_board(request):
        binding, battle, uid = await gate(request)
        sid = sid_of(request)
        shown = request.query.get("version", "")[:200]
        known = _known(request.query.get("known", ""))
        return web.json_response(jsonable(await run(board, battle, binding, uid, sid, known, shown)))

    @route
    async def get_background(request):
        _binding, battle, uid = await gate(request)
        return web.json_response(jsonable(await run(battle.background, sid_of(request), uid)))

    @route
    async def get_reach(request):
        _binding, battle, uid = await gate(request)
        sid = sid_of(request)
        pin = text_id(request.query.get("pin", ""), "That pin")
        return web.json_response(jsonable(await run(battle.reach, sid, pin, uid)))

    @route
    async def get_preview(request):
        _binding, battle, uid = await gate(request)
        sid = sid_of(request)
        pin = text_id(request.query.get("pin", ""), "That pin")
        key = _text(request.query.get("key"), "That attack", 60)
        x, y = request.query.get("x"), request.query.get("y")
        if (x is None) != (y is None):
            raise invalid("Send both x and y, or neither.")
        aim = None if x is None else (text_id_zero(x), text_id_zero(y))

        def work():
            state = battle.session_state(sid, uid)
            if aim is not None:
                check_aim(state, aim)
            return battle.preview(sid, pin, key, aim, uid, state=state)
        return web.json_response(jsonable(await run(work)))

    def text_id_zero(text: str) -> int:
        if not (text.isascii() and text.isdigit() and len(text) <= 5):
            raise invalid("The aim is not valid.")
        return _whole(int(text), "The aim", 0, MAX_COORD)

    def check_aim(state, aim) -> None:
        session = state["session"]
        if not (0 <= aim[0] < int(session["grid_cols"]) and 0 <= aim[1] < int(session["grid_rows"])):
            raise ValueError("That cell is outside the board.")

    # ------------------------------------------------------------ map edits
    @route
    async def tiles(request):
        _binding, battle, uid = await gate(request)
        sid = sid_of(request)
        data = await body(request)
        cells = _cells(data.get("cells"))
        tile = _text(data.get("tile", ""), "The tile", 40, required=False)
        result = await run(battle.set_tiles, sid, cells, tile, uid)
        return web.json_response(jsonable({"skipped": result["skipped"],
                                           "message": battle_gm.paint_message(result)}))

    @route
    async def fog(request):
        _binding, battle, uid = await gate(request)
        sid = sid_of(request)
        data = await body(request)
        if "key" in data:
            key = _text(data["key"], "That fog action", 40)

            def work():
                return battle.set_fog(sid, uid, **battle_gm.fog_args(key))
        else:
            cells, reveal = _cells(data.get("cells")), _flag(data.get("reveal"), "reveal")

            def work():
                return battle.set_fog(sid, uid, cells=cells, reveal=reveal)
        return _answer(await run(work))

    @route
    async def place_door(request):
        _binding, battle, uid = await gate(request)
        sid = sid_of(request)
        data = await body(request)
        x, y = _whole(data.get("x"), "The cell", 0, MAX_COORD), _whole(data.get("y"), "The cell", 0, MAX_COORD)
        size = _whole(data.get("size"), "The door size")
        vertical = _flag(data.get("vertical"), "vertical")
        return _answer(await run(battle.place_door, sid, x, y, size, vertical, uid))

    @route
    async def toggle_door(request):
        _binding, battle, uid = await gate(request)
        sid = sid_of(request)
        data = await body(request)
        x, y = _whole(data.get("x"), "The cell", 0, MAX_COORD), _whole(data.get("y"), "The cell", 0, MAX_COORD)
        return _answer(await run(battle.toggle_door, sid, x, y, uid))

    @mark(_lsh_upload=MAX_BACKGROUND_UPLOAD)
    @route
    async def put_background(request):
        _binding, battle, uid = await gate(request)
        sid = sid_of(request)
        data = await body(request)
        image = data.get("image_b64", "")
        if not isinstance(image, str) or len(image) > MAX_BACKGROUND_CHARS:
            raise invalid("That image is too large (max 3 MB after compression).")
        opacity = _whole(data.get("opacity", 70), "The opacity")

        def work():
            return battle.set_background(sid, image, uid, opacity=opacity)
        await run(work)
        return web.Response(status=204)

    @route
    async def put_opacity(request):
        _binding, battle, uid = await gate(request)
        sid = sid_of(request)
        opacity = _whole((await body(request)).get("opacity"), "The opacity")

        def work():
            need_session(battle, sid)
            battle.set_background_opacity(sid, opacity, uid)
        await run(work)
        return web.Response(status=204)

    # ------------------------------------------------------------ pins
    @route
    async def pin_form(request):
        binding, battle, uid = await gate(request)
        sid = sid_of(request)

        def work():
            need_session(battle, sid)
            return battle_gm.add_pin_form(binding.db.list_users(), sheets_for(binding).list_sheets(uid))
        return web.json_response(jsonable(await run(work)))

    ADD_KEYS = ("kind", "name", "sheet_id", "copies", "max_hp", "preset_initiative", "user_id", "hidden")

    @route
    async def add_pins(request):
        _binding, battle, uid = await gate(request)
        sid = sid_of(request)
        data = await body(request)
        unknown = set(data) - set(ADD_KEYS)
        if unknown:
            raise invalid(f"Unknown fields: {', '.join(sorted(map(str, unknown)))}.")
        values = {key: _scalar(value, key) for key, value in data.items()}

        def work():
            need_session(battle, sid)
            return battle_gm.add_pins(battle, sid, uid, values)
        return web.json_response({"ids": await run(work)})

    @route
    async def pin_menu(request):
        binding, battle, uid = await gate(request)
        pid = pid_of(request)
        cell = request.query.get("cell")
        if cell is not None:
            parts = cell.split(",")
            if len(parts) != 2 or not all(p.isascii() and p.isdigit() and len(p) <= 5 for p in parts):
                raise invalid("The cell is not valid.")
            cell = (int(parts[0]), int(parts[1]))
        selected = request.query.get("selected")
        selected = None if selected in (None, "") else text_id(selected, "That pin")

        def work():
            state = gm_state(battle, uid, session_of_pin(battle, pid))
            pin_in(state, pid)
            return {"items": battle_gm.pin_menu(state, pid, cell=cell, selected_id=selected,
                                                system_key=binding.system)}
        return web.json_response(jsonable(await run(work)))

    @route
    async def pin_action(request):
        _binding, battle, uid = await gate(request)
        pid = pid_of(request)
        data = await body(request)
        key = _text(data.get("key"), "That action", 40)
        args = _object(data.get("args", {}), "The args")
        args = {str(name): _scalar(value, name) for name, value in args.items()}
        if key in _MENU_PIN_KEYS:
            if key in ("drop", "set_follow", "carry") and args.get("pin_id") is not None:
                pass                                      # (a two-pin menu entry names its own mover)
            else:
                args["pin_id"] = pid                      # (the action is for the pin in the path)
        return _answer(await run(battle_gm.run_menu_action, battle, uid, key, args))

    @route
    async def edit_pin(request):
        _binding, battle, uid = await gate(request)
        pid = pid_of(request)
        sent = await body(request)
        for key, value in sent.items():
            if key == "hidden":
                _flag(value, "hidden")
            elif key == "sheet_id":
                if value is not None:
                    _whole(value, "The ficha", 0)
            elif key in battle_gm.PIN_FIELDS:
                _whole(value, f"{key}")
        return web.json_response(jsonable(await run(battle_gm.save_pin, battle, pid, uid, sent)))

    @route
    async def move_pin(request):
        _binding, battle, uid = await gate(request)
        pid = pid_of(request)
        data = await body(request)
        x, y = _whole(data.get("x"), "The cell", 0, MAX_COORD), _whole(data.get("y"), "The cell", 0, MAX_COORD)
        return _answer(await run(battle.move_pin, pid, x, y, uid))

    @route
    async def hp(request):
        _binding, battle, uid = await gate(request)
        pid = pid_of(request)
        delta = _whole((await body(request)).get("delta"), "The amount", -100000, 100000)
        return _answer(await run(battle.adjust_hp, pid, delta, uid))

    @route
    async def vitals(request):
        _binding, battle, uid = await gate(request)
        pid = pid_of(request)
        data = await body(request)
        vida = _whole(data.get("vida", 0), "VIDA", -100000, 100000)
        fv = _whole(data.get("fv", 0), "FV", -100000, 100000)
        return _answer(await run(battle.adjust_vitals, pid, uid, vida=vida, fv=fv))

    @route
    async def add_condition(request):
        binding, battle, uid = await gate(request)
        pid = pid_of(request)
        data = await body(request)
        name = _text(data.get("name"), "The condition", 40)
        by = _optional_id(data.get("by"), "The origin")
        origem = data.get("origem")
        if origem is not None:
            origem = _text(origem, "The origin", 80)
        has_rounds = "rounds" in data
        rounds = data.get("rounds")
        if rounds is not None:
            rounds = _whole(rounds, "The rounds", 0, 99)

        def work():
            when = rounds
            if not has_rounds:                            # (the PC's default for that condition)
                choices = battle_gm.condition_choices(binding.system, battle.list_condition_types(uid))
                wanted = name.strip().upper()
                when = next((c["rounds"] for c in choices if c["name"].upper() == wanted),
                            battle_gm.PIN_MENU_ROUNDS)
            return battle.add_condition(pid, name, when, uid, by=by, origem=origem)
        return _answer(await run(work))

    @route
    async def remove_condition(request):
        _binding, battle, uid = await gate(request)
        pid = pid_of(request)
        name = _text(request.match_info["name"], "The condition", 40)
        return _answer(await run(battle.remove_condition, pid, name, uid))

    @route
    async def roll_save(request):
        _binding, battle, uid = await gate(request)
        pid = pid_of(request)
        name = _text((await body(request)).get("condition"), "That condition", 60)
        passed = await run(battle.roll_save, pid, name, uid)
        return web.json_response({"passed": bool(passed), "message": battle_gm.save_message(name, passed)})

    @route
    async def delete_pin(request):
        _binding, battle, uid = await gate(request)
        await run(battle.delete_pin, pid_of(request), uid)
        return web.Response(status=204)

    @route
    async def pin_roll(request):
        _binding, battle, uid = await gate(request)
        pid = pid_of(request)
        key = _text((await body(request)).get("key"), "That die", 60)
        return web.json_response(jsonable(await run(battle.roll_for_pin, pid, key, uid)))

    @route
    async def pin_attack(request):
        _binding, battle, uid = await gate(request)
        pid = pid_of(request)
        data = await body(request)
        key = _text(data.get("key"), "That attack", 60)
        target = _optional_id(data.get("target_pin_id"), "That target")
        aim = _aim(data)
        extra = {} if aim is None else {"aim": aim}

        def work():
            if aim is not None:
                check_aim(gm_state(battle, uid, session_of_pin(battle, pid)), aim)
            return battle.damage_roll(pid, key, target, uid, **extra)
        return web.json_response(jsonable(await run(work)))

    # ------------------------------------------------------------ NPC attacks
    def attack_entry(data: dict):
        """(the stored entry, keep_shape): an ``ataque`` in the entry replaces the shape (cleaned as the PC's
        attack editor does; null clears it); left out, the stored one stays."""
        entry = _object(data.get("entry"), "The attack")
        name = _text(entry.get("name"), "The attack name", 30)
        category = _text(entry.get("categoria", "fisico"), "The type", 20)
        shape = None
        if "ataque" in entry:
            raw = entry["ataque"]
            if raw is not None and not isinstance(raw, dict):
                raise invalid("The attack shape must be an object.")
            try:
                shape = targeting.clean_ability(raw)
            except (ValueError, TypeError) as exc:
                raise invalid(str(exc)) from None
        return battle_gm.npc_attack_entry(
            name, _text(entry.get("acerto", ""), "ACERTO", 80, required=False),
            _text(entry.get("dano", ""), "DANO", 80, required=False), category, shape,
            on_hit=_text(entry.get("on_hit", ""), "ON HIT", 80, required=False)), "ataque" not in entry

    def attack_index(request) -> int:
        raw = request.match_info["index"]
        if not (raw.isascii() and raw.isdigit() and len(raw) <= 3):
            raise invalid("That attack is not valid.")
        return int(raw)

    @route
    async def get_attacks(request):
        _binding, battle, uid = await gate(request)
        pid = pid_of(request)

        def work():
            state = gm_state(battle, uid, session_of_pin(battle, pid))
            pin = pin_in(state, pid)
            live = state["session"].get("status") == "BATTLE"
            return {"attacks": battle_gm.npc_attack_rows(pin, live), "form": battle_gm.npc_attack_form(),
                    "live": live, "empty_text": battle_gm.NPC_ATTACKS_EMPTY}
        return web.json_response(jsonable(await run(work)))

    @route
    async def add_attack(request):
        _binding, battle, uid = await gate(request)
        pid = pid_of(request)
        entry, keep = attack_entry(await body(request))
        saved = await run(battle.edit_npc_attack, pid, None, entry, uid, keep_shape=keep)
        return web.json_response({"attacks": jsonable(saved)})

    @route
    async def edit_attack(request):
        _binding, battle, uid = await gate(request)
        pid, index = pid_of(request), attack_index(request)
        data = await body(request)
        expected = _text(data.get("expected_name"), "That attack", 30)
        copy = _flag(data.get("copy", False), "copy")
        entry, keep = attack_entry(data)
        saved = await run(battle.edit_npc_attack, pid, index, entry, uid, expected_name=expected,
                          copy=copy, keep_shape=keep)
        return web.json_response({"attacks": jsonable(saved)})

    @route
    async def delete_attack(request):
        _binding, battle, uid = await gate(request)
        pid, index = pid_of(request), attack_index(request)
        name = _text(request.query.get("name"), "That attack", 30)
        await run(battle.edit_npc_attack, pid, index, None, uid, expected_name=name)
        return web.Response(status=204)

    @route
    async def fire_attack(request):
        _binding, battle, uid = await gate(request)
        pid, index = pid_of(request), attack_index(request)
        data = await body(request)
        expected = _text(data.get("expected_name"), "That attack", 30)
        target = _optional_id(data.get("target_pin_id"), "That target")
        aim = _aim(data)

        def work():
            if aim is not None:
                check_aim(gm_state(battle, uid, session_of_pin(battle, pid)), aim)
            return battle.fire_npc_attack(pid, index, expected, target, aim, uid)
        result = await run(work)
        return web.json_response({"result": jsonable(result), "message": battle_gm.npc_attack_message(result)})

    # ------------------------------------------------------------ requests
    @route
    async def resolve(request):
        _binding, battle, uid = await gate(request)
        rid = text_id(request.match_info["rid"], "That request")
        data = await body(request)
        accept = _flag(data.get("accept"), "accept")
        amount = data.get("amount")
        if amount is not None:
            amount = _whole(amount, "The amount", 0, 1_000_000)
        choice = data.get("choice")
        if choice is not None:
            choice = _text(choice, "That reaction", 20)
        dice = data.get("dice")
        if dice is not None:
            dice = _text(dice, "That attack", 60)
        counter = data.get("counter_amount")
        if counter is not None:
            counter = _whole(counter, "The strike back", 0, 1_000_000)
        perks = data.get("perks", [])
        if not isinstance(perks, list) or len(perks) > 20:
            raise invalid("The perks must be a list.")
        perks = [_text(item, "That perk", 60) for item in perks]

        def work():
            extra = {}
            if accept and choice not in (None, "", "NENHUMA"):
                with battle.db.connect() as con:
                    row = con.execute("SELECT session_id FROM battle_damage_requests WHERE id=? AND status='PENDING'",
                                      (rid,)).fetchone()
                if row is None:
                    raise ValueError(battle_gm.REQUEST_GONE)
                state = gm_state(battle, uid, int(row[0]))
                found = next((r for r in battle_gm.request_rows(state) if int(r["id"]) == rid), None)
                if found is None:
                    raise ValueError(battle_gm.REQUEST_GONE)
                if found["picker"] is None:
                    raise ValueError("That request takes no reaction pick.")
                extra = battle_gm.picker_values(found["picker"], choice, dice, counter, perks)
            return battle.resolve_damage_request(rid, accept, uid, amount=amount if accept else None, **extra)
        return _answer(await run(work))

    @route
    async def resolve_all(request):
        _binding, battle, uid = await gate(request)
        data = await body(request)
        ids = data.get("ids")
        if not isinstance(ids, list) or not ids or len(ids) > MAX_IDS:
            raise invalid("Send the request ids.")
        ids = [json_id(item, "That request") for item in ids]
        accept = _flag(data.get("accept"), "accept")
        raw = _object(data.get("amounts", {}), "The amounts")
        amounts = {}
        for key, value in raw.items():
            if value is not None:
                amounts[text_id(str(key), "That request")] = _whole(value, "The amount", 0, 1_000_000)
        return web.json_response(jsonable(await run(battle_gm.resolve_all, battle, uid, ids, accept, amounts)))

    # ------------------------------------------------------------ terrain and condition types
    @route
    async def list_terrain(request):
        _binding, battle, uid = await gate(request)
        return web.json_response(jsonable({"types": await run(battle.terrain_types, uid),
                                           "form": battle_gm.terrain_type_form()}))

    @route
    async def save_terrain(request):
        _binding, battle, uid = await gate(request)
        type_id = text_id(request.match_info["tid"], "That terrain") if "tid" in request.match_info else None
        data = await body(request)
        name = None if "name" not in data and type_id else _text(data.get("name"), "The name", 20)
        color = None if "color" not in data and type_id else _text(data.get("color"), "The colour", 20)

        def work():
            nonlocal name, color
            if type_id is not None and (name is None or color is None):
                old = next((t for t in battle.terrain_types(uid) if t["id"] == type_id), None)
                if old is None:
                    raise ValueError("That terrain type no longer exists.")
                name, color = name or old["name"], color or old["color"]
            return battle.save_terrain_type(name, color, uid, type_id=type_id)
        return web.json_response({"id": await run(work)})

    @route
    async def delete_terrain(request):
        _binding, battle, uid = await gate(request)
        await run(battle.delete_terrain_type, text_id(request.match_info["tid"], "That terrain"), uid)
        return web.Response(status=204)

    @route
    async def list_conditions(request):
        _binding, battle, uid = await gate(request)
        types = await run(battle.list_condition_types, uid)
        return web.json_response(jsonable({
            "types": [{**item, "values": battle_gm.condition_values(item)} for item in types],
            "form": battle_gm.condition_type_form(), "defaults": battle_gm.condition_values(None)}))

    @route
    async def save_condition(request):
        _binding, battle, uid = await gate(request)
        type_id = text_id(request.match_info["tid"], "That condition") if "tid" in request.match_info else None
        data = await body(request)
        name = None if "name" not in data and type_id else _text(data.get("name"), "The name", 24)
        sent = _object(data.get("values", {}), "The values")
        sent = {str(key): _scalar(value, key) for key, value in sent.items()}

        def work():
            if type_id is not None:
                old = next((t for t in battle.list_condition_types(uid) if t["id"] == type_id), None)
                if old is None:
                    raise ValueError("That condition type no longer exists.")
                base = battle_gm.condition_values(old)
            else:
                old, base = None, battle_gm.condition_values(None)
            merged = {**base, **sent}
            return battle.save_condition_type(name if name is not None else old["name"],
                                              battle_gm.condition_config(merged), uid, type_id=type_id)
        return web.json_response({"id": await run(work)})

    @route
    async def delete_condition(request):
        _binding, battle, uid = await gate(request)
        await run(battle.delete_condition_type, text_id(request.match_info["tid"], "That condition"), uid)
        return web.Response(status=204)

    base = "/api/g/{game}/gm/battle"
    r = app.router
    r.add_get(base + "/sessions", list_sessions)
    r.add_post(base + "/sessions", create_session)
    r.add_post(base + "/from-mission", from_mission)
    r.add_get(base + "/terrain-types", list_terrain)
    r.add_post(base + "/terrain-types", save_terrain)
    r.add_put(base + "/terrain-types/{tid}", save_terrain)
    r.add_delete(base + "/terrain-types/{tid}", delete_terrain)
    r.add_get(base + "/condition-types", list_conditions)
    r.add_post(base + "/condition-types", save_condition)
    r.add_put(base + "/condition-types/{tid}", save_condition)
    r.add_delete(base + "/condition-types/{tid}", delete_condition)
    r.add_post(base + "/requests/resolve-all", resolve_all)
    r.add_post(base + "/requests/{rid}/resolve", resolve)
    r.add_get(base + "/pins/{pid}/menu", pin_menu)
    r.add_post(base + "/pins/{pid}/action", pin_action)
    r.add_put(base + "/pins/{pid}", edit_pin)
    r.add_delete(base + "/pins/{pid}", delete_pin)
    r.add_post(base + "/pins/{pid}/move", move_pin)
    r.add_post(base + "/pins/{pid}/hp", hp)
    r.add_post(base + "/pins/{pid}/vitals", vitals)
    r.add_post(base + "/pins/{pid}/conditions", add_condition)
    r.add_delete(base + "/pins/{pid}/conditions/{name}", remove_condition)
    r.add_post(base + "/pins/{pid}/save", roll_save)
    r.add_post(base + "/pins/{pid}/roll", pin_roll)
    r.add_post(base + "/pins/{pid}/attack", pin_attack)
    r.add_get(base + "/pins/{pid}/attacks", get_attacks)
    r.add_post(base + "/pins/{pid}/attacks", add_attack)
    r.add_put(base + "/pins/{pid}/attacks/{index}", edit_attack)
    r.add_delete(base + "/pins/{pid}/attacks/{index}", delete_attack)
    r.add_post(base + "/pins/{pid}/attacks/{index}/fire", fire_attack)
    r.add_put(base + "/{sid}", edit_session)
    r.add_delete(base + "/{sid}", delete_session)
    r.add_get(base + "/{sid}", get_board)
    r.add_get(base + "/{sid}/background", get_background)
    r.add_put(base + "/{sid}/background", put_background)
    r.add_put(base + "/{sid}/background/opacity", put_opacity)
    r.add_get(base + "/{sid}/reach", get_reach)
    r.add_get(base + "/{sid}/preview", get_preview)
    r.add_post(base + "/{sid}/tiles", tiles)
    r.add_post(base + "/{sid}/fog", fog)
    r.add_post(base + "/{sid}/doors", place_door)
    r.add_post(base + "/{sid}/doors/toggle", toggle_door)
    r.add_get(base + "/{sid}/pins/form", pin_form)
    r.add_post(base + "/{sid}/pins", add_pins)
    for verb, method_name in (("start", "start_battle"), ("next", "next_turn"), ("roll-missing", "roll_missing"),
                              ("end", "end_battle")):
        r.add_post(base + f"/{{sid}}/{verb}", action(method_name))

"""12.x phones stage 7b-1: the GM endpoints of the phone service (people and economy).

Each route calls the same logic the PC's ADMINISTRATION / RESOURCES / ITEM CATALOG / RESEARCH GM
screens call, as the signed-in user, read fresh from the database on every call so a demoted user
loses access at once. Who may do what is decided there (``LSHDatabase``' user limits,
``OperationService`` / ``InventoryService`` / ``ResearchService`` actor checks, ``gm_forms``);
this module only checks the JSON's shape and maps the logic's errors (``routes.logic``).

Passwords come in the request body of create / edit only: they are handed to the database call
and nothing else (never logged, never put in an answer). A target that is missing (or, for a
manager, out of reach) answers one uniform message, so a write cannot tell hidden from missing.
"""
from __future__ import annotations

import asyncio
import json

from aiohttp import web

try:
    from .. import gm_forms, inventory
except ImportError:
    import gm_forms
    import inventory

try:
    from .chat import operations_for
    from .research import research_for
    from .resources import inventory_for
    from .routes import Refused, body, game, invalid, json_id, jsonable, logic, route, text_id
    from .server import SESSIONS_KEY, _error
    from .sheets import sheets_for
except ImportError:
    from mobile.chat import operations_for
    from mobile.research import research_for
    from mobile.resources import inventory_for
    from mobile.routes import Refused, body, game, invalid, json_id, jsonable, logic, route, text_id
    from mobile.server import SESSIONS_KEY, _error
    from mobile.sheets import sheets_for

USER_GONE = "That account is no longer available."
PHONE_GONE = "That phone session is no longer available."
MAX_TEXT = 4000
MAX_KEY = 60
MAX_PASSWORD = 1024
# (the db's texts for a target that cannot be reached: a manager must not tell them from a missing one)
_UNREACHABLE = ("User not found.",)


def _gone(message: str) -> Refused:
    return Refused(_error(403, "forbidden", message))


# What the PC's own dialogs say when a required value is left empty.
_BLANK = {"The reason": "Enter a non-zero amount and a short reason.",
          "The username": "Username and display name are required.",
          "The display name": "Display name is required."}


def _text(value, what: str, required: bool = True) -> str:
    if not isinstance(value, str):
        raise invalid(f"{what} must be text.")
    if required and not value.strip():
        raise invalid(_BLANK.get(what, f"{what} is required."))
    if len(value) > MAX_TEXT:
        raise invalid(f"{what} is too long.")
    return value


def _whole(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise invalid(f"{what} must be a whole number.")
    return value


def _flag(value, what: str) -> bool:
    if not isinstance(value, bool):
        raise invalid(f"Send {what} true or false.")
    return value


def _object(value, what: str) -> dict:
    if not isinstance(value, dict):
        raise invalid(f"{what} must be an object.")
    return value


def suggested_prices() -> dict:
    """The new / edit item form's suggested price for every branch x durability it offers:
    {tier: [[resources, data], ...]} indexed by the durability in operations (0 = forever)."""
    top = gm_forms.ARSENAL_DURABILITY["max"]
    return {str(tier): [list(gm_forms.suggested_price(tier, ops)) for ops in range(top + 1)]
            for tier in gm_forms.ARSENAL_TIERS}


def add_gm_routes(app: web.Application, games: dict) -> None:
    """Mount the GM routes under /api/g/{game}/ (all need a bearer session: the auth middleware is
    deny-by-default and none of these is marked public)."""

    def context(request):
        """(the game binding, its database, signed-in user id)."""
        binding, uid = game(games, request)
        return binding, binding.db, uid

    def current(db, uid) -> dict:
        row = db.get_user(uid)
        if row is None or not row["active"]:
            raise PermissionError("An active authenticated user is required.")
        return dict(row)

    def manager(db, uid) -> dict:
        user = current(db, uid)
        if not gm_forms.can_manage_users(user):
            raise PermissionError(gm_forms.MANAGER_REQUIRED)
        return user

    def admin(db, uid) -> dict:
        user = current(db, uid)
        gm_forms.require_admin(user)
        return user

    def path_id(request, key: str, what: str) -> int:
        return text_id(request.match_info[key], what)

    def reachable(db, target_id):
        """The target's row, or the uniform refusal when it is missing (an account out of a
        manager's reach is no secret, USERS lists everyone: the db refuses it in its own words)."""
        target = db.get_user(target_id)
        if target is None:
            raise _gone(USER_GONE)
        return target

    async def write_user(fn):
        """A user write: the db's "can't reach it" answers become the uniform one."""
        try:
            return await logic(fn)
        except Refused as refused:
            if refused.response.status in (400, 403) and _message(refused) in _UNREACHABLE:
                raise _gone(USER_GONE) from None
            raise

    def _message(refused: Refused) -> str:
        try:
            return str(json.loads(refused.response.text)["message"])
        except (ValueError, KeyError, TypeError):
            return ""

    # ------------------------------------------------------------ the GM menu
    @route
    async def index(request):
        binding, db, uid = context(request)

        def load():
            user = manager(db, uid)
            admin_user = gm_forms.is_admin(user)
            pending = {"sheet_requests": 0, "squad_requests": 0}
            if admin_user:
                pending = {"sheet_requests": int(sheets_for(binding).requests_waiting()),
                           "squad_requests": len(operations_for(binding).pending_squad_requests(uid))}
            return {"is_admin": admin_user, "can_manage_users": True, "pending": pending}
        return web.json_response(await logic(load))

    # ------------------------------------------------------------ users
    @route
    async def users(request):
        _, db, uid = context(request)
        await logic(manager, db, uid)          # (who may come in is decided before the body is read)

        def load():
            manager(db, uid)
            return jsonable({"users": db.list_users()})
        return web.json_response(await logic(load))

    @route
    async def user_form(request):
        _, db, uid = context(request)
        await logic(manager, db, uid)          # (who may come in is decided before the body is read)
        raw = request.query.get("target")
        target_id = None if raw is None else text_id(raw, "That account")

        def load():
            user = manager(db, uid)
            target = None if target_id is None else dict(reachable(db, target_id))
            return jsonable(gm_forms.user_form(user, target))
        return web.json_response(await logic(load))

    def _account(data: dict, create: bool) -> dict:
        """The account fields of a create / edit body (their values are the logic's to judge)."""
        fields = {
            "display_name": _text(data.get("display_name"), "The display name"),
            "rank": _text(data.get("rank"), "The rank"),
            "credit_grade": _text(data.get("credit_grade"), "The credit grade"),
            "division": _text(data.get("division", ""), "The division", required=False),
            "clearance": _whole(data.get("clearance"), "Clearance"),
            "role": _text(data.get("role"), "The role"),
        }
        password = data.get("password")
        if create and password is None:
            password = ""                  # (a missing password gets the PC's "10+ characters" refusal)
        if password not in (None, ""):
            if not isinstance(password, str):
                raise invalid("The password must be text.")
            if len(password) > MAX_PASSWORD:
                raise invalid("The password is too long.")
        # create: handed through as is (the db refuses a short or blank one); edit: blank keeps the old one
        fields["password"] = password if create else (password or None)
        return fields

    @route
    async def user_create(request):
        _, db, uid = context(request)
        await logic(manager, db, uid)          # (who may come in is decided before the body is read)
        data = await body(request)
        username = _text(data.get("username"), "The username")
        fields = _account(data, create=True)
        new_id = await logic(lambda: db.create_user(
            username, fields["display_name"], fields["password"], fields["rank"],
            fields["division"] or None, fields["clearance"], fields["role"], uid, fields["credit_grade"]))
        return web.json_response({"id": int(new_id)})

    @route
    async def user_edit(request):
        _, db, uid = context(request)
        await logic(manager, db, uid)          # (who may come in is decided before the body is read)
        target_id = path_id(request, "id", "That account")
        fields = _account(await body(request), create=False)

        def save():
            manager(db, uid)
            reachable(db, target_id)
            db.update_user(target_id, fields["display_name"], fields["rank"], fields["credit_grade"],
                           fields["division"] or None, fields["clearance"], uid,
                           password=fields["password"], role=fields["role"])
        await write_user(save)
        return web.Response(status=204)

    @route
    async def user_deactivate(request):
        _, db, uid = context(request)
        await logic(manager, db, uid)          # (who may come in is decided before the body is read)
        sessions = request.app[SESSIONS_KEY]
        target_id = path_id(request, "id", "That account")

        def disable():
            manager(db, uid)
            reachable(db, target_id)
            db.deactivate_user(target_id, uid)
        await write_user(disable)
        # (their tokens die now, not after the idle days; an open socket ends at its next recheck)
        await asyncio.to_thread(sessions.revoke_user, request.match_info["game"], target_id)
        return web.Response(status=204)

    # ------------------------------------------------------------ phone sessions
    @route
    async def user_phones(request):
        _, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        sessions = request.app[SESSIONS_KEY]
        target_id = path_id(request, "id", "That account")
        game_id = request.match_info["game"]

        def load():
            admin(db, uid)
            if db.get_user(target_id) is None:
                raise _gone(USER_GONE)
            return [{"id": int(row["id"]), "device": row["device"], "created": row["created_at"],
                     "created_at": row["created_at"], "last_seen": row["last_seen"]}
                    for row in sessions.list(game_id) if int(row["user_id"]) == target_id]
        try:
            phones = await asyncio.to_thread(load)
        except PermissionError as exc:
            raise Refused(_error(403, "forbidden", str(exc))) from None
        return web.json_response({"phones": phones})

    @route
    async def phone_revoke(request):
        _, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        sessions = request.app[SESSIONS_KEY]
        sid = path_id(request, "sid", "That phone session")
        game_id = request.match_info["game"]

        def revoke():
            admin(db, uid)
            if not any(int(row["id"]) == sid for row in sessions.list(game_id)):
                raise _gone(PHONE_GONE)
            sessions.revoke(sid)
        try:
            await asyncio.to_thread(revoke)
        except PermissionError as exc:
            raise Refused(_error(403, "forbidden", str(exc))) from None
        return web.Response(status=204)

    # ------------------------------------------------------------ economy
    @route
    async def economy(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)

        def load():
            admin(db, uid)
            return jsonable({"balances": operations_for(binding).economy_balances(),
                             "currencies": list(gm_forms.ECONOMY_CURRENCIES),
                             "range": list(gm_forms.ECONOMY_RANGE)})
        return web.json_response(await logic(load))

    @route
    async def economy_adjust(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        data = await body(request)
        user_id = json_id(data.get("user_id"), "That operator")
        reason = _text(data.get("reason"), "The reason")

        def adjust():
            admin(db, uid)
            currency, amount = gm_forms.check_economy_adjust(data.get("currency"), data.get("amount"))
            return currency, operations_for(binding).adjust_economy(user_id, currency, amount, reason, uid)
        currency, balance = await logic(adjust)
        return web.json_response({"currency": currency, "balance": int(balance)})

    @route
    async def economy_history(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        target_id = path_id(request, "uid", "That operator")

        def load():
            admin(db, uid)
            if db.get_user(target_id) is None:
                raise _gone(USER_GONE)
            return jsonable({"history": operations_for(binding).economy_history(target_id)})
        return web.json_response(await logic(load))

    # ------------------------------------------------------------ arsenal catalog
    @route
    async def arsenal(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)

        def load():
            admin(db, uid)
            ops = operations_for(binding)
            offer = ops.arsenal_offer(uid, include_inactive=True)
            return jsonable({
                "items": offer["items"], "tier_grades": offer["tier_grades"],
                "tier_limits": ops.arsenal_tier_limits(), "grade_limits": ops.arsenal_grade_tier_limits(),
                "credit_grades": list(ops.CREDIT_GRADES), "form": gm_forms.arsenal_item_form(ops),
                "suggested_prices": suggested_prices()})
        return web.json_response(await logic(load))

    def _item(data: dict) -> dict:
        icon = data.get("icon", "")
        return {
            "name": _text(data.get("name"), "The name"),
            "description": _text(data.get("description", ""), "The description", required=False),
            "category": _text(data.get("category"), "The category"),
            "tier": _whole(data.get("tier"), "The branch"),
            "active": _flag(data.get("active"), "active"),
            "resource_cost": _whole(data.get("resource_cost"), "The RESOURCES cost"),
            "data_cost": _whole(data.get("data_cost"), "The DATA cost"),
            "durability_ops": _whole(data.get("durability_ops", 0), "The durability"),
            "uses": _whole(data.get("uses", 0), "The uses"),
            "icon": _text(icon, "The icon", required=False),
        }

    def _becomes(data: dict, missing):
        """item_type_id: null = made for it, an id = that catalog item, absent = ``missing``."""
        if "item_type_id" not in data:
            return missing
        value = data["item_type_id"]
        return None if value is None else json_id(value, "That catalog item")

    def _save_item(binding, uid, fields, becomes, item_id=None):
        return operations_for(binding).save_arsenal_item(
            fields["name"], fields["description"], fields["tier"], "", fields["active"],
            fields["resource_cost"], fields["data_cost"], 2147483647, uid, item_id=item_id,
            category=fields["category"], icon=fields["icon"], durability_ops=fields["durability_ops"],
            uses=fields["uses"], item_type_id=becomes)          # (max per user: as the PC sends it)

    @route
    async def arsenal_create(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        data = await body(request)
        fields, becomes = _item(data), _becomes(data, None)

        def save():
            admin(db, uid)
            return _save_item(binding, uid, fields, becomes)
        return web.json_response({"id": int(await logic(save))})

    @route
    async def arsenal_edit(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        item_id = path_id(request, "id", "That item")
        data = await body(request)
        fields, becomes = _item(data), _becomes(data, False)

        def save():
            admin(db, uid)
            return _save_item(binding, uid, fields, becomes, item_id)
        return web.json_response({"id": int(await logic(save))})

    @route
    async def arsenal_delete(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        item_id = path_id(request, "id", "That item")

        def delete():
            admin(db, uid)
            operations_for(binding).delete_arsenal_item(item_id, uid)
        await logic(delete)
        return web.Response(status=204)

    @route
    async def tier_grade(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        data = await body(request)
        tier = _whole(data.get("tier"), "The branch")
        grade = _text(data.get("required_grade"), "The credit grade")

        def save():
            admin(db, uid)
            operations_for(binding).set_arsenal_tier_grade_requirement(tier, grade, uid)
        await logic(save)
        return web.Response(status=204)

    @route
    async def grade_limit(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        data = await body(request)
        grade = _text(data.get("credit_grade"), "The credit grade")
        tier = _whole(data.get("tier"), "The branch")
        limit = data.get("max_items")
        if limit is not None:
            limit = _whole(limit, "The limit")          # (null = no limit)

        def save():
            admin(db, uid)
            operations_for(binding).set_arsenal_grade_tier_limit(grade, tier, limit, uid)
        await logic(save)
        return web.Response(status=204)

    # ------------------------------------------------------------ item catalog, give / remove
    @route
    async def item_types(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)

        def load():
            admin(db, uid)
            return jsonable({"items": inventory_for(binding).item_types(uid, include_inactive=True),
                             **_type_choices()})
        return web.json_response(await logic(load))

    def _type_choices() -> dict:
        """The editor's choices (the PC's lists): kinds (+ whether a NEW one can be made without its spec,
        which the phone never edits) and the slots an EQUIPAMENTO is worn on."""
        def needs_spec(kind):
            try:
                inventory.clean_spec(kind, inventory.WEARABLE_SLOTS[0], {})
            except ValueError:
                return True
            return False
        return {
            "kinds": [{"key": k, "label": inventory.KIND_LABELS[k], "needs_spec": needs_spec(k)}
                      for k in inventory.KINDS],
            "slots": [{"key": s, "label": inventory.SLOT_LABELS[s]} for s in inventory.WEARABLE_SLOTS],
        }

    def _type(data: dict, edit: bool = False) -> dict:
        # (an edit without "spec" keeps the stored one; the phone never edits it)
        keep = edit and "spec" not in data
        spec = data.get("spec", {})
        return {
            "keep_spec": keep,
            "name": _text(data.get("name"), "The name"),
            "kind": _text(data.get("kind"), "The kind"),
            "slot": _text(data.get("slot", ""), "The slot", required=False),
            "description": _text(data.get("description", ""), "The description", required=False),
            "spec": {} if keep else _object(spec, "The spec"),
            "research_resources": _whole(data.get("research_resources", 0), "RESOURCES for research"),
            "research_data": _whole(data.get("research_data", 0), "DATA for research"),
            "active": _flag(data.get("active", True), "active"),
        }

    def _save_type(binding, uid, fields, type_id=None):
        return inventory_for(binding).save_item_type(
            uid, fields["name"], fields["kind"], fields["slot"], fields["description"], fields["spec"],
            fields["research_resources"], fields["research_data"], fields["active"], type_id=type_id,
            keep_spec=fields["keep_spec"])

    @route
    async def item_type_create(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        fields = _type(await body(request))

        def save():
            admin(db, uid)
            return _save_type(binding, uid, fields)
        return web.json_response({"id": int(await logic(save))})

    @route
    async def item_type_edit(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        type_id = path_id(request, "id", "That item")
        fields = _type(await body(request), edit=True)

        def save():
            admin(db, uid)
            return _save_type(binding, uid, fields, type_id)
        return web.json_response({"id": int(await logic(save))})

    @route
    async def item_type_delete(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        type_id = path_id(request, "id", "That item")

        def delete():
            admin(db, uid)
            return inventory_for(binding).delete_item_type(uid, type_id)
        return web.json_response({"result": await logic(delete)})

    @route
    async def give(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        sheet_id = path_id(request, "sid", "That ficha")
        data = await body(request)
        type_id = json_id(data.get("type_id"), "That item")
        quantity = _whole(data.get("quantity"), "Quantity")
        source = _text(data.get("source", ""), "The source", required=False)

        def hand_over():
            admin(db, uid)
            return inventory_for(binding).give_item(sheet_id, type_id, quantity, uid, source)
        return web.json_response({"row": int(await logic(hand_over))})

    @route
    async def remove(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        row = path_id(request, "row", "That item")
        quantity = _whole((await body(request)).get("quantity"), "Quantity")

        def take():
            admin(db, uid)
            inventory_for(binding).remove_item(row, quantity, uid)
        await logic(take)
        return web.Response(status=204)

    # ------------------------------------------------------------ research GM
    def node_key(value) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_KEY:
            raise invalid("That research does not exist.")
        return value

    @route
    async def research_state(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        raw = request.query.get("user")
        target_id = text_id(raw, "That account") if raw is not None else None

        def load():
            admin(db, uid)
            subject = uid if target_id is None else target_id
            target = db.get_user(subject)
            if target is None or not target["active"]:
                raise _gone(USER_GONE)
            return jsonable(research_for(binding).research_state(subject))
        return web.json_response(await logic(load))

    @route
    async def research_form(request):
        _, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)

        def load():
            admin(db, uid)
            return jsonable(gm_forms.research_node_form())
        return web.json_response(await logic(load))

    @route
    async def research_grant(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        data = await body(request)
        user_id = json_id(data.get("user_id"), "That account")
        key = node_key(data.get("node_key"))
        choice = data.get("choice")
        if choice is not None and (not isinstance(choice, str) or len(choice) > MAX_KEY):
            raise invalid("Pick what the research asks for.")

        def grant():
            admin(db, uid)
            target = db.get_user(user_id)
            if target is None or not target["active"]:
                raise _gone(USER_GONE)
            research_for(binding).grant_research(user_id, key, uid, choice)
        await logic(grant)
        return web.Response(status=204)

    @route
    async def research_revoke(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        data = await body(request)
        user_id = json_id(data.get("user_id"), "That account")
        key = node_key(data.get("node_key"))

        def revoke():
            admin(db, uid)
            target = db.get_user(user_id)
            if target is None or not target["active"]:
                raise _gone(USER_GONE)
            research_for(binding).revoke_research(user_id, key, uid)
        await logic(revoke)
        return web.Response(status=204)

    @route
    async def research_node(request):
        binding, db, uid = context(request)
        await logic(admin, db, uid)          # (who may come in is decided before the body is read)
        key = node_key(request.match_info["key"])
        data = await body(request)
        name = _text(data.get("name"), "The name")
        effect = _text(data.get("effect", ""), "The perk text", required=False)
        data_cost = _whole(data.get("data_cost"), "The DATA cost")
        attr_cost = _text(data.get("attr_cost", ""), "The attribute cost", required=False)

        def save():
            admin(db, uid)
            with db.connect() as con:      # (PostgreSQL's update does not report an unmatched row)
                if con.execute("SELECT 1 FROM research_nodes WHERE node_key=?", (key,)).fetchone() is None:
                    raise ValueError("That research does not exist.")
            research_for(binding).save_node(key, name, effect, data_cost, uid, attr_cost)
        await logic(save)
        return web.Response(status=204)

    base = "/api/g/{game}/"
    router = app.router
    router.add_get(base + "gm", index)
    router.add_get(base + "gm/users", users)
    router.add_get(base + "gm/users/form", user_form)                # (before gm/users/{id})
    router.add_post(base + "gm/users", user_create)
    router.add_put(base + "gm/users/{id}", user_edit)
    router.add_post(base + "gm/users/{id}/deactivate", user_deactivate)
    router.add_get(base + "gm/users/{id}/phones", user_phones)
    router.add_post(base + "gm/phones/{sid}/revoke", phone_revoke)
    router.add_get(base + "gm/economy", economy)
    router.add_post(base + "gm/economy/adjust", economy_adjust)
    router.add_get(base + "gm/economy/{uid}/history", economy_history)
    router.add_get(base + "gm/arsenal", arsenal)
    router.add_post(base + "gm/arsenal/items", arsenal_create)
    router.add_put(base + "gm/arsenal/items/{id}", arsenal_edit)
    router.add_delete(base + "gm/arsenal/items/{id}", arsenal_delete)
    router.add_put(base + "gm/arsenal/tier-grade", tier_grade)
    router.add_put(base + "gm/arsenal/grade-limit", grade_limit)
    router.add_get(base + "gm/item-types", item_types)
    router.add_post(base + "gm/item-types", item_type_create)
    router.add_put(base + "gm/item-types/{id}", item_type_edit)
    router.add_delete(base + "gm/item-types/{id}", item_type_delete)
    router.add_post(base + "gm/sheets/{sid}/give", give)
    router.add_post(base + "gm/inventory/{row}/remove", remove)
    router.add_get(base + "gm/research", research_state)
    router.add_get(base + "gm/research/form", research_form)         # (before gm/research/{...})
    router.add_post(base + "gm/research/grant", research_grant)
    router.add_post(base + "gm/research/revoke", research_revoke)
    router.add_put(base + "gm/research/nodes/{key}", research_node)

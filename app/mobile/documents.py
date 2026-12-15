"""12.x phones stage 7a: the DOCUMENTS endpoints of the phone service.

Each route calls the same logic the PC's DOCUMENTS screen calls (``documents.py`` for the rules,
``LSHDatabase`` for the storage) as the signed-in user, read fresh from the database on every
call so a demoted or moved user loses access at once. Who may open / create / template / see
history or trash is decided there; this module only checks the JSON's shape and maps the logic's
errors (``routes.logic``): ``PermissionError`` -> 403, ``ValueError`` -> 400.
"""
from __future__ import annotations

from aiohttp import web

try:
    from .. import database
    from .. import documents as rules
except ImportError:
    import database
    import documents as rules

try:
    from .routes import body, game, invalid, jsonable, logic, route, text_id
except ImportError:
    from mobile.routes import body, game, invalid, jsonable, logic, route, text_id

LIST_LIMIT = 200              # (the PC list's own limit)
MAX_QUERY = 200


def saved_notice(overwritten):
    """The PC's text after a save that replaced someone else's (qt_app's "Document saved" box)."""
    if not overwritten:
        return None
    return (f"Saved. {overwritten} also saved this document while you had it open: "
            "your text replaced theirs. Their version is kept in the document's "
            "VERSION HISTORY.")


def _display_name(db, user_id):
    """The display name behind a user-id column (updated_by, changed_by); None when unknown."""
    if user_id is None:
        return None
    try:
        row = db.get_user(int(user_id))
    except (TypeError, ValueError):
        return None
    return None if row is None else str(row["display_name"])


def _text(value, what: str, required: bool = True) -> str:
    if not isinstance(value, str):
        raise invalid(f"{what} must be text.")
    if required and not value.strip():
        raise invalid(f"{what} is required.")
    return value


def _clearance(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise invalid("Clearance must be a whole number.")
    return value


def _object(value, what: str) -> dict:
    if not isinstance(value, dict):
        raise invalid(f"{what} must be an object.")
    return value


def add_document_routes(app: web.Application, games: dict) -> None:
    """Mount the documents / templates routes under /api/g/{game}/ (all need a bearer session:
    the auth middleware is deny-by-default and none of these is marked public)."""

    def context(request):
        """(the game's database, signed-in user id)."""
        binding, uid = game(games, request)
        return binding.db, uid

    def current(db, uid):
        """The signed-in user's row, fresh (a dict; the rules read ``.get``)."""
        row = db.get_user(uid)
        if row is None or not row["active"]:
            raise PermissionError("An active authenticated user is required.")
        return dict(row)

    def doc_id(request) -> int:
        return text_id(request.match_info["id"], "That document")

    def template_name(request) -> str:
        return request.match_info["name"]

    # ------------------------------------------------------------ documents
    @route
    async def listing(request):
        db, uid = context(request)
        query = request.query
        for key in ("q", "type", "template"):
            if len(query.get(key, "")) > MAX_QUERY:
                raise invalid("That search is too long.")

        def load():
            user = current(db, uid)
            rows = db.list_documents(user, doc_type=query.get("type") or None, query=query.get("q") or None,
                                     template_name=query.get("template") or None, limit=LIST_LIMIT)
            return jsonable({"documents": rows, "can_manage_templates": rules.can_manage_templates(user),
                             "is_admin": database.is_admin_role(user["role"])})
        return web.json_response(await logic(load))

    @route
    async def form(request):
        db, uid = context(request)
        return web.json_response(jsonable(await logic(lambda: rules.document_form(current(db, uid)))))

    @route
    async def resolve(request):
        db, uid = context(request)
        reference = _text(request.query.get("ref"), "The reference")
        if len(reference) > MAX_QUERY:
            raise invalid("That reference is too long.")
        return web.json_response({"document": jsonable(await logic(
            lambda: rules.resolve_document_reference(db, current(db, uid), reference)))})

    @route
    async def read(request):
        db, uid = context(request)
        did = doc_id(request)
        def load():
            document = dict(rules.get_accessible_document(db, current(db, uid), did))
            document["updated_by_name"] = _display_name(db, document.get("updated_by"))
            return document
        return web.json_response({"document": jsonable(await logic(load))})

    @route
    async def create(request):
        db, uid = context(request)
        data = await body(request)
        title = _text(data.get("title"), "The title")
        doc_type = _text(data.get("doc_type"), "The type")
        division = _text(data.get("division"), "The division")
        clearance = _clearance(data.get("clearance"))
        text = _text(data.get("body"), "The body")
        extra = _object(data.get("extra", {}), "The extra fields")
        new_id = await logic(lambda: rules.create_typed_document(
            db, current(db, uid), title, doc_type, division, clearance, text, extra))
        return web.json_response({"id": int(new_id)})

    @route
    async def edit(request):
        db, uid = context(request)
        did = doc_id(request)
        data = await body(request)
        title = _text(data.get("title"), "The title")
        text = _text(data.get("body"), "The body")
        clearance = _clearance(data.get("clearance"))
        created_at = data.get("created_at")
        expected = data.get("expected_updated_at")
        for value, what in ((created_at, "The date"), (expected, "The version")):
            if value is not None:
                _text(value, what, required=False)
        # an empty text is "not sent": it must neither fake nor disable the conflict notice
        created_at = created_at or None
        expected = expected or None

        overwritten = await logic(lambda: rules.edit_document(
            db, current(db, uid), did, title, text, clearance, created_at, expected))
        return web.json_response({"overwritten": overwritten, "notice": saved_notice(overwritten)})

    @route
    async def remove(request):
        db, uid = context(request)
        did = doc_id(request)
        await logic(lambda: rules.delete_document(db, current(db, uid), did))
        return web.Response(status=204)

    @route
    async def history(request):
        db, uid = context(request)
        did = doc_id(request)
        def load():
            rows = []
            for row in rules.document_history(db, current(db, uid), did):
                item = dict(row)
                item["changed_by_name"] = _display_name(db, item.get("changed_by"))
                rows.append(item)
            return rows
        return web.json_response({"history": jsonable(await logic(load))})

    @route
    async def trash(request):
        db, uid = context(request)
        return web.json_response({"documents": jsonable(await logic(
            lambda: rules.trash(db, current(db, uid))))})

    @route
    async def restore(request):
        db, uid = context(request)
        did = doc_id(request)
        return web.json_response({"restored": bool(await logic(
            lambda: rules.restore_document(db, current(db, uid), did)))})

    # ------------------------------------------------------------ templates
    def found(db, name):
        template = db.get_template(name)
        if template is None:
            raise ValueError("Template not found.")
        return template

    @route
    async def templates(request):
        db, uid = context(request)

        def load():
            current(db, uid)
            return db.list_templates()
        return web.json_response({"templates": jsonable(await logic(load))})

    @route
    async def template_form(request):
        db, uid = context(request)
        name = template_name(request)
        return web.json_response(jsonable(await logic(
            lambda: rules.template_form(current(db, uid), found(db, name)))))

    @route
    async def template_create(request):
        db, uid = context(request)
        name = template_name(request)
        data = await body(request)
        title = _text(data.get("title"), "The title")
        division = _text(data.get("division"), "The division")
        clearance = _clearance(data.get("clearance"))
        timestamp = data.get("timestamp", "")
        if not isinstance(timestamp, str):
            raise invalid("The timestamp must be text.")
        values = _object(data.get("values", {}), "The values")

        def make():
            user = current(db, uid)
            return rules.create_from_template(db, user, found(db, name)["name"], title, division,
                                              clearance, timestamp, values)
        return web.json_response({"id": int(await logic(make))})

    @route
    async def template_save(request):
        db, uid = context(request)
        name = template_name(request)
        data = await body(request)
        doc_type = _text(data.get("doc_type"), "The type")
        fields = data.get("fields")
        if not isinstance(fields, list) or not all(isinstance(field, dict) for field in fields):
            raise invalid("The fields must be a list of objects.")
        pattern = _text(data.get("body_pattern"), "The body")

        def save():
            current(db, uid)
            return rules.save_template(db, uid, name, doc_type, fields, pattern)
        return web.json_response({"id": int(await logic(save))})

    @route
    async def template_delete(request):
        db, uid = context(request)
        name = template_name(request)

        def delete():
            current(db, uid)
            return db.delete_template(name, uid)
        return web.json_response({"deleted": bool(await logic(delete))})

    base = "/api/g/{game}/"
    router = app.router
    router.add_get(base + "docs", listing)
    router.add_get(base + "docs/form", form)               # (before docs/{id})
    router.add_get(base + "docs/resolve", resolve)
    router.add_get(base + "docs/trash", trash)
    router.add_post(base + "docs/trash/{id}/restore", restore)
    router.add_post(base + "docs", create)
    router.add_get(base + "docs/{id}", read)
    router.add_put(base + "docs/{id}", edit)
    router.add_delete(base + "docs/{id}", remove)
    router.add_get(base + "docs/{id}/history", history)
    router.add_get(base + "templates", templates)
    router.add_get(base + "templates/{name}/form", template_form)
    router.add_post(base + "templates/{name}/documents", template_create)
    router.add_put(base + "templates/{name}", template_save)
    router.add_delete(base + "templates/{name}", template_delete)

"""11.0.20 phones stage 7c: the GM's DISCORD WEBHOOKS, every player's LINK DISCORD and the attack form.

* ``gm/discord`` (GET status / PUT save): the GM only, checked BEFORE the body is read. The phone sees which
  channels have a webhook (set / not set), never a URL: no answer, log line or error text carries one.
* ``me/discord`` (GET / DELETE) and ``me/discord/code`` (POST): the caller's own account, as the PC's FICHAS
  page (a player gets a one-use code to type on Discord; a player can only unlink themself).
* ``attack-form``: the attack shape editor's fields and delivery types (``targeting.attack_form``).
"""
from __future__ import annotations

from aiohttp import web

try:
    from .. import discord_webhooks, targeting
    from ..fichas import LINK_CODE_MINUTES
except ImportError:
    import discord_webhooks
    import targeting
    from fichas import LINK_CODE_MINUTES

try:
    from .gm_battle import _require_admin
    from .routes import body, game, invalid, logic, route
    from .sheets import _discord_linked, sheets_for
except ImportError:
    from mobile.gm_battle import _require_admin
    from mobile.routes import body, game, invalid, logic, route
    from mobile.sheets import _discord_linked, sheets_for

CHANNELS = ("missions", "developer", "battle")
MAX_URL = 600


def clean_values(data: dict) -> tuple[dict, bool]:
    """(the channels to save, whether to send a test). Types are checked without echoing a value."""
    unknown = set(data) - {*CHANNELS, "captures", "test"}
    if unknown:
        raise invalid("Unknown Discord setting.")
    values = {}
    for key in CHANNELS:
        if key in data:
            if not isinstance(data[key], str) or len(data[key]) > MAX_URL:
                raise invalid(f"The {key} webhook must be text.")
            values[key] = data[key]
    for key in ("captures", "test"):
        if key in data and not isinstance(data[key], bool):
            raise invalid(f"Send {key} true or false.")
    if "captures" in data:
        values["captures"] = data["captures"]
    return values, bool(data.get("test", False))


def save(values: dict, test: bool, key=None) -> dict:
    sent = discord_webhooks.save_webhooks(values, test, key)
    return {"sent": list(sent), "status": discord_webhooks.webhook_status(key)}


def add_discord_routes(app: web.Application, games: dict) -> None:
    """Mount the routes under /api/g/{game}/ (all need a bearer session)."""

    async def gate(request):
        binding, uid = game(games, request)
        await logic(_require_admin, binding.db, uid)
        return binding, uid

    @route
    async def get_webhooks(request):
        binding, _uid = await gate(request)
        return web.json_response(await logic(discord_webhooks.webhook_status, getattr(binding, "webhooks", None)))

    @route
    async def put_webhooks(request):
        binding, _uid = await gate(request)
        values, test = clean_values(await body(request))
        return web.json_response(await logic(save, values, test, getattr(binding, "webhooks", None)))

    @route
    async def get_link(request):
        binding, uid = game(games, request)
        return web.json_response({"linked": await logic(_discord_linked, binding.db, uid)})

    @route
    async def post_code(request):
        binding, uid = game(games, request)
        code = await logic(sheets_for(binding).create_link_code, uid)
        return web.json_response({"code": code, "minutes": LINK_CODE_MINUTES})

    @route
    async def delete_link(request):
        binding, uid = game(games, request)
        await logic(sheets_for(binding).set_discord_id, uid, "", uid)
        return web.Response(status=204)

    @route
    async def get_attack_form(request):
        game(games, request)
        return web.json_response(targeting.attack_form(None))

    base = "/api/g/{game}/"
    router = app.router
    router.add_get(base + "gm/discord", get_webhooks)
    router.add_put(base + "gm/discord", put_webhooks)
    router.add_get(base + "me/discord", get_link)
    router.add_post(base + "me/discord/code", post_code)
    router.add_delete(base + "me/discord", delete_link)
    router.add_get(base + "attack-form", get_attack_form)

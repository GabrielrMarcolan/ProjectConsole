"""12.x phones stage 4: the RESEARCH endpoints of the phone service.

Each route calls the same ``ResearchService`` method the PC's RESEARCH page calls
(``qt_app.refresh_research`` / ``_start_selected_research``), for the signed-in player
themselves, on one ``ResearchService`` per game. Every node's status and why it can't be
started (``reason``) come from the logic, which also refuses a start without a needed choice;
this module only checks the JSON's shape and maps the logic's errors (``routes.logic``).
"""
from __future__ import annotations

from aiohttp import web

try:
    from .. import research as research_logic
except ImportError:
    import research as research_logic

try:
    from .routes import body, game, invalid, jsonable, logic, route
except ImportError:
    from mobile.routes import body, game, invalid, jsonable, logic, route

MAX_KEY = 60
MAX_CHOICE = 60               # (the logic takes up to 30 for a power, an attribute's key for an attribute)


def research_for(binding) -> "research_logic.ResearchService":
    """One ResearchService per game binding (a new one if the binding's database changed)."""
    service = binding.research
    if service is None or service.db is not binding.db:
        service = binding.research = research_logic.ResearchService(binding.db)
    return service


def _node_key(value) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_KEY:
        raise invalid("That research does not exist.")
    return value


def _choice(value, required: bool):
    if value is None and not required:
        return None
    if not isinstance(value, str) or len(value) > MAX_CHOICE:
        raise invalid("Pick what the research asks for.")
    return value


def add_research_routes(app: web.Application, games: dict) -> None:
    """Mount the research routes under /api/g/{game}/ (all need a bearer session: the auth
    middleware is deny-by-default and none of these is marked public)."""

    def context(request):
        """(the game's ResearchService, signed-in user id = the research target)."""
        binding, uid = game(games, request)
        return research_for(binding), uid

    @route
    async def state(request):
        service, uid = context(request)
        return web.json_response(jsonable(await logic(service.research_state, uid)))

    @route
    async def start(request):
        service, uid = context(request)
        data = await body(request)
        key = _node_key(data.get("node_key"))
        choice = _choice(data.get("choice"), required=False)
        return web.json_response({"result": jsonable(await logic(service.start_research, uid, key, choice))})

    @route
    async def choice(request):
        service, uid = context(request)
        data = await body(request)
        key = _node_key(data.get("node_key"))
        picked = _choice(data.get("choice"), required=True)
        return web.json_response({"result": jsonable(
            await logic(service.set_choice, uid, key, picked, actor_id=uid))})

    base = "/api/g/{game}/"
    router = app.router
    router.add_get(base + "research", state)
    router.add_post(base + "research/start", start)
    router.add_post(base + "research/choice", choice)

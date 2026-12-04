"""12.x phones: helpers shared by the endpoint modules (chat.py, sheets.py, resources.py, research.py).

A handler wrapped in ``route`` may raise ``Refused`` to answer with its response. ``logic``
runs a logic-layer call in ``asyncio.to_thread`` and maps its errors to JSON, as the PC
shows them: ``PermissionError`` -> 403 ``forbidden``, ``ValueError`` -> 400 ``invalid``.
"""
from __future__ import annotations

import asyncio
import datetime
import decimal
import functools

from aiohttp import web

try:
    from .server import USER_KEY, _error, _json_object, _ready, _state_error
except ImportError:
    from mobile.server import USER_KEY, _error, _json_object, _ready, _state_error

MAX_ID_DIGITS = 18


class Refused(Exception):
    """Raised inside a handler to answer with ``response`` instead."""

    def __init__(self, response: web.Response):
        super().__init__(response.status)
        self.response = response


def invalid(message: str) -> Refused:
    return Refused(_error(400, "invalid", message))


def route(fn):
    @functools.wraps(fn)
    async def handler(request):
        try:
            return await fn(request)
        except Refused as refused:
            return refused.response
    return handler


async def logic(fn, *args, **kwargs):
    """Run a logic call off the loop; its PermissionError / ValueError become JSON answers."""
    try:
        return await asyncio.to_thread(fn, *args, **kwargs)
    except PermissionError as exc:
        raise Refused(_error(403, "forbidden", str(exc))) from None
    except ValueError as exc:
        raise Refused(_error(400, "invalid", str(exc))) from None


def jsonable(value):
    """A logic answer as plain JSON: rows / mappings become dicts with text keys (``tier_grades``
    has int keys), datetimes / dates their ISO text and Decimals numbers (PostgreSQL rows)."""
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return int(value) if value.is_finite() and value == value.to_integral_value() else float(value)
    if hasattr(value, "keys") and not isinstance(value, (str, bytes)):
        return {str(key): jsonable(value[key]) for key in value.keys()}       # (a database row)
    return value


def is_admin(request) -> bool:
    """The signed-in user is a GM (their role as the auth check just read it)."""
    return bool(request[USER_KEY]["is_admin"])


def json_id(value, what: str) -> int:
    """A positive int from a JSON body (not a bool, not a string)."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0 or value.bit_length() > 63:
        raise invalid(f"{what} is not valid.")
    return value


def text_id(value: str, what: str) -> int:
    """A positive int from a path or query string (digits only)."""
    if not (value.isascii() and value.isdigit() and len(value) <= MAX_ID_DIGITS):
        raise invalid(f"{what} is not valid.")
    return json_id(int(value), what)


async def body(request) -> dict:
    """The request's JSON object ({} when there is no body)."""
    if not request.body_exists:
        return {}
    found = await _json_object(request)
    if found is None:
        raise invalid("Send a JSON object.")
    return found


def game(games: dict, request):
    """(the request's ready game binding, signed-in user id)."""
    binding = games.get(request.match_info["game"])
    if binding is None:
        raise Refused(_error(404, "unknown_game", "There is no such game on this PC."))
    if not _ready(binding):      # (it went offline after the auth check)
        raise Refused(_state_error(binding))
    return binding, int(request[USER_KEY]["id"])

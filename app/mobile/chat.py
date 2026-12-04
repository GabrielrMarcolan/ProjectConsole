"""12.x phones stage 2: the chat endpoints of the phone service.

Each route calls the same ``OperationService`` method the PC's chat screen calls (qt_app.py),
with the signed-in user's id; the logic layer checks who may do what. This module only reads
the request, converts rows to plain dicts and maps the logic's errors to JSON:
``PermissionError`` -> 403 ``forbidden``, ``ValueError`` -> 400 ``invalid`` (both carry the
logic's player-facing message). Every database call runs in ``asyncio.to_thread``.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import functools
import math

from aiohttp import web

try:
    from .. import operations
except ImportError:
    import operations

try:
    from .server import USER_KEY, _error, _flag, _json_object, _ready, _state_error
except ImportError:
    from mobile.server import USER_KEY, _error, _flag, _json_object, _ready, _state_error

MAX_THUMB_CHARS = 200_000          # (send_message keeps this much of a preview)
# The one route that takes files (send a message): room for the most files the logic allows,
# each at its largest in base64 with its preview, plus 1 MiB for the text and the JSON.
MAX_UPLOAD = (operations.MAX_ATTACHMENTS
              * (4 * math.ceil(operations.MAX_ATTACHMENT_BYTES / 3) + MAX_THUMB_CHARS)
              + 1024 * 1024)
MAX_TEXT = 4000
MAX_AVATAR_IDS = 500
MAX_ID_DIGITS = 18
PRESENCE_STALE_S = 15
NOTIFICATION_LIMIT = 50
USER_FIELDS = ("id", "username", "display_name", "rank", "division", "role")
CONVERSATION_FIELDS = ("id", "name", "dm_name", "dm_user_id", "squad_id", "created_by", "last_message_at")


def operations_for(binding) -> "operations.OperationService":
    """One OperationService per game binding (a new one if the binding's database changed)."""
    ops = binding.ops
    if ops is None or ops.db is not binding.db:
        ops = binding.ops = operations.OperationService(binding.db)
    return ops


class _Refused(Exception):
    """Raised inside a handler to answer with ``response`` instead."""

    def __init__(self, response: web.Response):
        super().__init__(response.status)
        self.response = response


def _invalid(message: str) -> _Refused:
    return _Refused(_error(400, "invalid", message))


def _route(fn):
    @functools.wraps(fn)
    async def handler(request):
        try:
            return await fn(request)
        except _Refused as refused:
            return refused.response
    return handler


async def _logic(fn, *args, **kwargs):
    """Run a logic call off the loop; its PermissionError / ValueError become JSON answers."""
    try:
        return await asyncio.to_thread(fn, *args, **kwargs)
    except PermissionError as exc:
        raise _Refused(_error(403, "forbidden", str(exc))) from None
    except ValueError as exc:
        raise _Refused(_error(400, "invalid", str(exc))) from None


def _json_id(value, what: str) -> int:
    """A positive int from a JSON body (not a bool, not a string)."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0 or value.bit_length() > 63:
        raise _invalid(f"{what} is not valid.")
    return value


def _text_id(value: str, what: str) -> int:
    """A positive int from a path or query string (digits only)."""
    if not (value.isascii() and value.isdigit() and len(value) <= MAX_ID_DIGITS):
        raise _invalid(f"{what} is not valid.")
    return _json_id(int(value), what)


def _id_list(value, what: str) -> list[int]:
    if not isinstance(value, list):
        raise _invalid(f"{what} must be a list of ids.")
    return [_json_id(item, what) for item in value]


async def _body(request) -> dict:
    """The request's JSON object ({} when there is no body)."""
    if not request.body_exists:
        return {}
    body = await _json_object(request)
    if body is None:
        raise _invalid("Send a JSON object.")
    return body


def _plain(row) -> dict:
    return dict(row)


def _clean_attachments(value) -> list[dict]:
    """Only the fields the PC sends (the size is worked out from the data). A file that is
    not base64 is refused, and a preview that is not base64 is dropped: the PC decodes both."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise _invalid("Attachments must be a list.")
    cleaned = []
    for item in value:
        if not isinstance(item, dict):
            raise _invalid("Each attachment must be an object.")
        entry = {}
        for key in ("file_name", "mime_type", "data_b64", "thumb_b64"):
            field = item.get(key)
            if field is not None and not isinstance(field, str):
                raise _invalid("That file could not be read.")
            if field is not None:
                entry[key] = field
        cleaned.append(entry)
    return cleaned


def _check_base64(attachments: list[dict]) -> None:
    """(runs in a worker thread: the files can be megabytes) The size the chat shows is the
    decoded file's, as the PC sends it (the logic would estimate it from the base64)."""
    for entry in attachments:
        if entry.get("data_b64"):
            try:
                entry["size_bytes"] = len(base64.b64decode(entry["data_b64"], validate=True))
            except (binascii.Error, ValueError):
                raise ValueError("That file could not be read.") from None
        if entry.get("thumb_b64"):
            try:
                base64.b64decode(entry["thumb_b64"], validate=True)
            except (binascii.Error, ValueError):
                entry["thumb_b64"] = ""


def _known_versions(raw: str) -> dict[int, int]:
    known = {}
    for pair in filter(None, raw.split(",")):
        user_id, sep, version = pair.partition(":")
        if not sep or not version.isascii() or not version.isdigit() or len(version) > MAX_ID_DIGITS:
            raise _invalid("That picture list is not valid.")
        known[_text_id(user_id, "That picture list")] = int(version)
    if len(known) > MAX_AVATAR_IDS:
        raise _invalid("That picture list is too long.")
    return known


def add_chat_routes(app: web.Application, games: dict) -> None:
    """Mount the chat routes under /api/g/{game}/ (all need a bearer session: the auth
    middleware is deny-by-default and none of these is marked public)."""

    def context(request):
        """(OperationService, signed-in user id) for the request's game."""
        binding = games.get(request.match_info["game"])
        if binding is None:
            raise _Refused(_error(404, "unknown_game", "There is no such game on this PC."))
        if not _ready(binding):      # (it went offline after the auth check)
            raise _Refused(_state_error(binding))
        return operations_for(binding), int(request[USER_KEY]["id"])

    @_route
    async def meta(request):
        context(request)
        return web.json_response({"reactions": list(operations.REACTIONS),
                                  "max_attachments": operations.MAX_ATTACHMENTS,
                                  "max_attachment_bytes": operations.MAX_ATTACHMENT_BYTES,
                                  "max_text": MAX_TEXT})

    @_route
    async def users(request):
        ops, _ = context(request)
        rows = await _logic(ops.list_users)
        return web.json_response({"users": [{key: row[key] for key in USER_FIELDS}
                                            for row in map(_plain, rows) if row["active"]]})

    @_route
    async def conversations(request):
        ops, uid = context(request)

        def load():
            return ops.conversations(uid), ops.conversation_unread_summaries(uid)
        rows, unread = await _logic(load)
        answer = []
        for row in map(_plain, rows):
            item = {"id": row["id"], "type": row["conversation_type"]}
            item.update({key: row[key] for key in CONVERSATION_FIELDS[1:]})
            summary = unread.get(int(row["id"])) or {}
            item["unread_count"] = int(summary.get("unread_count") or 0)
            item["latest_unread_at"] = summary.get("latest_unread_at")
            answer.append(item)
        return web.json_response({"conversations": answer})

    @_route
    async def open_dm(request):
        ops, uid = context(request)
        other = _json_id((await _body(request)).get("user_id"), "That user")
        return web.json_response({"id": await _logic(ops.dm_conversation, uid, other)})

    @_route
    async def create_group(request):
        ops, uid = context(request)
        body = await _body(request)
        name = body.get("name")
        if not isinstance(name, str):
            raise _invalid("A group needs a name and at least one other user.")
        members = _id_list(body.get("member_ids"), "The group members")
        return web.json_response({"id": await _logic(ops.create_group_chat, name, uid, members)})

    @_route
    async def get_messages(request):
        ops, uid = context(request)
        cid = _text_id(request.match_info["cid"], "That conversation")
        raw_after = request.query.get("after")
        after = None if raw_after is None else (
            0 if raw_after == "0" else _text_id(raw_after, "That message"))

        def load():
            # as the PC: opening a chat marks it read (_load_conversation_messages); a poll
            # only when it brought messages (one arriving in between stays unread)
            rows = ops.messages(cid, uid) if after is None else ops.messages_after(cid, uid, after)
            if after is None or rows:
                ops.mark_conversation_read(cid, uid)
            return rows
        rows = await _logic(load)
        return web.json_response({"messages": [_plain(row) for row in rows]})

    @_flag(_lsh_upload=True)
    @_route
    async def send(request):
        ops, uid = context(request)
        cid = _text_id(request.match_info["cid"], "That conversation")
        body = await _body(request)
        text = body.get("text", "")
        if text is None:
            text = ""
        if not isinstance(text, str):
            raise _invalid("Messages must contain 1 to 4000 characters.")
        attachments = _clean_attachments(body.get("attachments"))

        def run():
            _check_base64(attachments)
            return ops.send_message(cid, uid, text, attachments)
        return web.json_response({"id": await _logic(run)})

    @_route
    async def mark_read(request):
        ops, uid = context(request)
        cid = _text_id(request.match_info["cid"], "That conversation")
        return web.json_response({"last_read_message_id": await _logic(ops.mark_conversation_read, cid, uid)})

    @_route
    async def typing(request):
        ops, uid = context(request)
        cid = _text_id(request.match_info["cid"], "That conversation")
        flag = (await _body(request)).get("typing")
        if not isinstance(flag, bool):
            raise _invalid("Send typing true or false.")
        await _logic(ops.set_typing, cid, uid, flag)
        return web.Response(status=204)

    @_route
    async def members(request):
        ops, uid = context(request)
        cid = _text_id(request.match_info["cid"], "That conversation")
        rows = await _logic(ops.conversation_members, cid, uid)
        return web.json_response({"members": [_plain(row) for row in rows]})

    @_route
    async def leave(request):
        ops, uid = context(request)
        cid = _text_id(request.match_info["cid"], "That conversation")
        await _logic(ops.leave_conversation, cid, uid)
        return web.Response(status=204)

    @_route
    async def delete(request):
        ops, uid = context(request)
        cid = _text_id(request.match_info["cid"], "That conversation")
        await _logic(ops.delete_conversation, cid, uid)
        return web.Response(status=204)

    @_route
    async def react(request):
        ops, uid = context(request)
        mid = _text_id(request.match_info["mid"], "That message")
        emoji = (await _body(request)).get("emoji")
        if not isinstance(emoji, str):
            raise _invalid("Unknown reaction.")
        return web.json_response({"reactions": await _logic(ops.toggle_reaction, mid, uid, emoji)})

    @_route
    async def attachment(request):
        ops, uid = context(request)
        aid = _text_id(request.match_info["aid"], "That file")
        data = await _logic(ops.attachment_data, aid, uid)
        return web.json_response({key: data[key] for key in ("file_name", "mime_type", "data_b64")})

    @_route
    async def notifications(request):
        ops, uid = context(request)
        unread_only = request.query.get("unread") == "1"

        def load():
            return (ops.notifications(uid, unread_only=unread_only, limit=NOTIFICATION_LIMIT),
                    ops.unread_notification_count(uid))
        rows, count = await _logic(load)
        return web.json_response({"notifications": [_plain(row) for row in rows], "unread": count})

    @_route
    async def notifications_read(request):
        ops, uid = context(request)
        body = await _body(request)
        if "ids" in body:
            ids = _id_list(body["ids"], "The notifications")
            if ids:                     # (an empty list marks nothing: the logic reads it as "all")
                await _logic(ops.mark_notifications_read, uid, ids)
        else:
            await _logic(ops.mark_notifications_read, uid)
        return web.Response(status=204)

    @_route
    async def presence(request):
        ops, uid = context(request)
        online, _account = await _logic(ops.heartbeat, uid, stale_after=PRESENCE_STALE_S)
        return web.json_response({"online": sorted(int(value) for value in online)})

    @_route
    async def avatars(request):
        ops, _ = context(request)
        ids = [_text_id(value, "That picture list")
               for value in filter(None, request.query.get("ids", "").split(","))]
        if len(ids) > MAX_AVATAR_IDS:
            raise _invalid("That picture list is too long.")
        known = _known_versions(request.query.get("known", ""))
        pictures = await _logic(ops.profile_pictures, ids, known) if ids else {}
        return web.json_response({"pictures": {str(user_id): {"version": int(entry["version"]),
                                                              "image_b64": entry["image_b64"]}
                                               for user_id, entry in pictures.items()}})

    base = "/api/g/{game}/"
    router = app.router
    router.add_get(base + "chat/meta", meta)
    router.add_get(base + "users", users)
    router.add_get(base + "chat/conversations", conversations)
    router.add_post(base + "chat/dm", open_dm)
    router.add_post(base + "chat/groups", create_group)
    router.add_get(base + "chat/c/{cid}/messages", get_messages)
    router.add_post(base + "chat/c/{cid}/messages", send)
    router.add_post(base + "chat/c/{cid}/read", mark_read)
    router.add_post(base + "chat/c/{cid}/typing", typing)
    router.add_get(base + "chat/c/{cid}/members", members)
    router.add_post(base + "chat/c/{cid}/leave", leave)
    router.add_post(base + "chat/c/{cid}/delete", delete)
    router.add_post(base + "chat/messages/{mid}/reactions", react)
    router.add_get(base + "chat/attachments/{aid}", attachment)
    router.add_get(base + "notifications", notifications)
    router.add_post(base + "notifications/read", notifications_read)
    router.add_post(base + "presence", presence)
    router.add_get(base + "avatars", avatars)

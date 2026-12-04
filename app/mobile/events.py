"""In-memory event bus of the phone service: recent events per game, fanned out to
subscribed phones. Used only from the service's asyncio loop (not thread-safe)."""
from __future__ import annotations

import asyncio
from collections import deque
from typing import Iterable


class _Game:
    def __init__(self, capacity: int, start_id: int = 0):
        self.ring: deque = deque(maxlen=capacity)  # (id, users|None, event dict)
        self.last_id = start_id
        self.subscribers: list[tuple[int, asyncio.Queue]] = []


class EventBus:
    def __init__(self, capacity: int = 500, start_id: int = 0):
        """``start_id``: each game's ids start at ``start_id + 1``. The service passes the
        start time in ms, so ids keep growing across restarts and a phone's old cursor
        falls below the ring (it resyncs)."""
        self.capacity = capacity
        self.start_id = start_id
        self._games: dict[str, _Game] = {}

    def publish(self, game_id: str, type: str, data: dict,
                users: Iterable[int] | None = None, notify: dict | None = None) -> int:
        game = self._games.get(game_id)
        if game is None:
            game = self._games[game_id] = _Game(self.capacity, self.start_id)
        game.last_id += 1
        event = {"id": game.last_id, "type": type, "data": data, "notify": notify}
        audience = None if users is None else frozenset(users)
        game.ring.append((game.last_id, audience, event))
        for user_id, queue in list(game.subscribers):
            if audience is None or user_id in audience:
                queue.put_nowait(dict(event))
        return game.last_id

    def since(self, game_id: str, after: int, user_id: int) -> list[dict] | None:
        """Events with id > after visible to the user; None when events the caller has
        not seen were dropped from the ring (the phone must resync)."""
        game = self._games.get(game_id)
        if game is None or not game.ring:
            # (a cursor from before this start belongs to a previous run: resync)
            return None if 0 < after < self.start_id else []
        oldest = game.ring[0][0]
        base = self.start_id
        if oldest > base + 1 and after < oldest - 1:      # (the ring overflowed past the caller)
            return None
        if 0 < after < base:                              # (a cursor from a previous run)
            return None
        return [dict(event) for event_id, audience, event in game.ring
                if event_id > after and (audience is None or user_id in audience)]

    def latest(self, game_id: str) -> int:
        """The id of the game's newest event (0 when it has none); creates no state."""
        game = self._games.get(game_id)
        return self.start_id if game is None else game.last_id

    def subscribe(self, game_id: str, user_id: int) -> asyncio.Queue:
        game = self._games.get(game_id)
        if game is None:
            game = self._games[game_id] = _Game(self.capacity, self.start_id)
        queue: asyncio.Queue = asyncio.Queue()
        game.subscribers.append((user_id, queue))
        return queue

    def unsubscribe(self, game_id: str, queue) -> None:
        game = self._games.get(game_id)
        if game is None:
            return
        game.subscribers = [(u, q) for u, q in game.subscribers if q is not queue]

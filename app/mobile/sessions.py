"""Phone sessions: tokens handed to signed-in phones, kept hashed in the phone service's own
SQLite file (never in the game database)."""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from .. import channel
except ImportError:
    import channel

IDLE_DAYS = 60
REFRESH_SECONDS = 60
_COLUMNS = "id, game_id, user_id, device, created_at, last_seen"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


class SessionStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as con:
            con.execute("PRAGMA journal_mode=WAL")
            with con:
                con.execute(
                    "CREATE TABLE IF NOT EXISTS sessions ("
                    "id INTEGER PRIMARY KEY, game_id TEXT NOT NULL, user_id INTEGER NOT NULL, "
                    "token_hash TEXT NOT NULL UNIQUE, device TEXT NOT NULL, created_at TEXT NOT NULL, "
                    "last_seen TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0)")

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        return con

    def create(self, game_id: str, user_id: int, device: str) -> str:
        token = secrets.token_urlsafe(32)
        now = _stamp(datetime.now(timezone.utc))
        with closing(self._connect()) as con, con:
            con.execute("INSERT INTO sessions (game_id, user_id, token_hash, device, created_at, last_seen) "
                        "VALUES (?, ?, ?, ?, ?, ?)", (game_id, int(user_id), _hash(token), device, now, now))
        return token

    def resolve(self, game_id: str, token: str, now: datetime | None = None) -> dict | None:
        now = now or datetime.now(timezone.utc)
        with closing(self._connect()) as con, con:
            row = con.execute(f"SELECT {_COLUMNS} FROM sessions WHERE token_hash=? AND game_id=? AND revoked=0",
                              (_hash(token or ""), game_id)).fetchone()
            if row is None:
                return None
            seen = datetime.fromisoformat(row["last_seen"])
            if now - seen > timedelta(days=IDLE_DAYS):
                return None
            result = dict(row)
            if now - seen >= timedelta(seconds=REFRESH_SECONDS):
                result["last_seen"] = _stamp(now)
                con.execute("UPDATE sessions SET last_seen=? WHERE id=?", (result["last_seen"], row["id"]))
            return result

    def list(self, game_id: str) -> list[dict]:
        with closing(self._connect()) as con:
            rows = con.execute(f"SELECT {_COLUMNS} FROM sessions WHERE game_id=? AND revoked=0 "
                               "ORDER BY last_seen DESC, id DESC", (game_id,)).fetchall()
        return [dict(r) for r in rows]

    def revoke(self, session_id: int) -> None:
        with closing(self._connect()) as con, con:
            con.execute("UPDATE sessions SET revoked=1 WHERE id=?", (int(session_id),))

    def revoke_user(self, game_id: str, user_id: int) -> int:
        with closing(self._connect()) as con, con:
            return con.execute("UPDATE sessions SET revoked=1 WHERE game_id=? AND user_id=? AND revoked=0",
                               (game_id, int(user_id))).rowcount


def default_store() -> SessionStore:
    return SessionStore(channel.app_data_folder() / "mobile" / "sessions.sqlite3")

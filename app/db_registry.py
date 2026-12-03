"""11.0.0: the databases this PC knows (the login screen's SAVED list).

``databases.json`` in the channel's settings folder lists them (no
secrets); each one's password is in Windows Credential Manager under the
entry's id. Choosing one writes it into the single "current connection"
(``postgres_connection.save_connection_settings``), so everything that
connects (``connection_settings()``) works as before.

Kinds: "hosted" (on this PC's LSH host), "joined" (an invite code),
"manual" (ADVANCED connection settings, e.g. the Tailscale setup).
"""
from __future__ import annotations

import json
import os
import socket
import uuid
from datetime import datetime, timezone
from pathlib import Path

try:
    from . import channel, systems
    from .postgres_connection import forget_connection_settings, save_connection_settings
    from . import postgres_connection
except ImportError:
    import channel
    import systems
    from postgres_connection import forget_connection_settings, save_connection_settings
    import postgres_connection

KEYRING_NAME = "LSH DATA BANK database"
FIELDS = ("id", "name", "system", "host", "port", "database", "username", "sslmode", "cert_file", "fingerprint",
          "kind", "last_used", "hosts")      # hosts: every address of a joined game's invite (11.0.8)
SYSTEM_LABELS = {"": "?", **{s.key: s.name for s in systems.all_systems()}}


def registry_path() -> Path:
    return channel.app_data_folder() / "databases.json"


def certs_folder() -> Path:
    return channel.app_data_folder() / "certs"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")   # (two picks in one second)


def _load():
    try:
        data = json.loads(registry_path().read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("entries"), list):
            # 11.0.8: a hand-edited / damaged line is skipped (it crashed the picker)
            data["entries"] = [item for item in data["entries"]
                               if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]]
            return data
    except (OSError, ValueError):
        pass
    return {"current": None, "entries": []}


def _store(data):
    path = registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, path)


def _keyring():
    import keyring
    return keyring, channel.keyring_service(KEYRING_NAME)


def list_entries() -> list:
    return sorted(_load()["entries"], key=lambda item: str(item.get("last_used") or ""), reverse=True)


def get_entry(entry_id):
    return next((item for item in _load()["entries"] if item.get("id") == entry_id), None)


def current_id():
    data = _load()
    current = data.get("current")
    return current if any(item.get("id") == current for item in data["entries"]) else None


def save_entry(entry: dict, password: str) -> dict:
    """Add (or replace, same id) an entry; the password goes to Credential Manager."""
    entry = {key: entry.get(key, "") for key in FIELDS}
    entry["id"] = entry["id"] or uuid.uuid4().hex
    entry["port"] = int(entry["port"] or 5432)
    entry["last_used"] = entry["last_used"] or _now()
    keyring, service = _keyring()
    keyring.set_password(service, entry["id"], password)
    data = _load()
    data["entries"] = [item for item in data["entries"] if item.get("id") != entry["id"]] + [entry]
    _store(data)
    return entry


def update_entry(entry_id, **fields):
    data = _load()
    for item in data["entries"]:
        if item.get("id") == entry_id:
            item.update({key: value for key, value in fields.items() if key in FIELDS and key != "id"})
    _store(data)
    return get_entry(entry_id)


def entry_password(entry_id):
    keyring, service = _keyring()
    return keyring.get_password(service, entry_id)


def write_certificate(entry_id, pem: str) -> str:
    folder = certs_folder()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{entry_id}.crt"
    path.write_text(pem, encoding="ascii")
    return str(path)


def remove_entry(entry_id):
    entry = get_entry(entry_id)
    data = _load()
    data["entries"] = [item for item in data["entries"] if item.get("id") != entry_id]
    was_current = data.get("current") == entry_id
    if was_current:
        data["current"] = None
    if data.get("standard") == entry_id:
        data["standard"] = None
    _store(data)
    if was_current:
        forget_connection_settings()             # (or LSH keeps connecting to it)
    keyring, service = _keyring()
    try:
        keyring.delete_password(service, entry_id)
    except Exception:            # (nothing stored)
        pass
    for cert in {str(certs_folder() / f"{entry_id}.crt"), (entry or {}).get("cert_file") or ""}:
        if cert and Path(cert).parent == certs_folder():
            Path(cert).unlink(missing_ok=True)


def standard_id():
    """11.0.1: the database LSH opens at every start (None: none set)."""
    data = _load()
    standard = data.get("standard")
    return standard if any(item.get("id") == standard for item in data["entries"]) else None


def default_id():
    """The standard database; with none set, the players' game (the saved
    connection from before 11.0.0), else the one in use."""
    standard = standard_id()
    if standard is not None:
        return standard
    players = next((entry["id"] for entry in list_entries()
                    if entry.get("host") == postgres_connection.LIVE_HOST), None)
    return players or current_id()


def set_standard(entry_id):
    data = _load()
    data["standard"] = entry_id
    _store(data)


def prepare_startup():
    """11.0.1: before LSH connects: list the connection from before 11.0.0,
    then go back to the standard database (``default_id`` the first time).
    Opening another game lasts until LSH is closed."""
    adopt_saved_connection()
    standard = default_id()
    if standard is not None and standard != standard_id():
        set_standard(standard)
    if standard is not None and standard != current_id():
        try:
            select_entry(standard)
        except ValueError:                       # (its password is gone: keep the one in use)
            pass


def mark_current(entry_id):
    data = _load()
    data["current"] = entry_id
    for item in data["entries"]:
        if item.get("id") == entry_id:
            item["last_used"] = _now()
    _store(data)


def moved_hosts(found, reachable=None, fetch=None):
    """11.0.0 Phase 2: joined games whose host is at a new address, as
    [(entry id, address, port)]. Asks the network: run it on a worker.
    A scan answer proves nothing (anyone on the network can copy it), so a
    game moves only when its saved address no longer answers (a working VPN
    address is never traded for a LAN one) and the new address completes a
    TLS handshake with the pinned certificate. Changes nothing."""
    try:
        from . import invites
    except ImportError:
        import invites
    reachable = reachable or _reachable
    fetch = fetch or invites.fetch_server_certificate
    moves = []
    entries = [entry for entry in list_entries() if entry.get("kind") == "joined" and entry.get("fingerprint")]
    for item in found or []:
        for entry in entries:
            if (entry["fingerprint"] != item.fingerprint or entry.get("database") != item.database
                    or (entry.get("host"), int(entry.get("port") or 0)) == (item.address, int(item.port))
                    or any(move[0] == entry["id"] for move in moves)
                    or reachable(entry.get("host"), entry.get("port"))):
                continue
            try:
                same = invites.fingerprint(fetch(item.address, item.port)) == entry["fingerprint"]
            except OSError:                         # (unreachable, or no TLS)
                continue
            if same:
                moves.append((entry["id"], str(item.address), int(item.port)))
    return moves


def move_entry(entry_id, host, port):
    """Save a ``moved_hosts`` result (the current connection follows too)."""
    updated = update_entry(entry_id, host=str(host), port=int(port))
    if updated and current_id() == entry_id and entry_password(entry_id):
        select_entry(entry_id)
    return updated


def follow_host(entry_id):
    """11.0.8: a joined game whose saved address doesn't answer moves to
    another address of its invite that does (home Wi-Fi / VPN). The pinned
    certificate still guards the connection. True when it moved. Asks the
    network: run it on a worker."""
    entry = get_entry(entry_id)
    others = [str(host) for host in (entry or {}).get("hosts") or [] if str(host) != (entry or {}).get("host")]
    if not entry or entry.get("kind") != "joined" or not others or _reachable(entry["host"], entry["port"]):
        return False
    found = next((host for host in others if _reachable(host, entry["port"])), None)
    if found is None:
        return False
    move_entry(entry_id, found, entry["port"])
    return True


def adopt_saved_connection():
    """11.0.0: a PC that played before 11.0.0 has one saved connection
    (postgresql.json + its password) and no list yet: that connection becomes
    the first saved game, and the current one ("LSH (Tailscale)" for the
    players' database). Does nothing once the list has anything."""
    if list_entries():
        return None
    try:
        settings = json.loads(postgres_connection._settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    host, username = str(settings.get("host") or ""), str(settings.get("username") or "")
    if not host or not username:
        return None
    try:
        password = postgres_connection.saved_password(username)
    except ValueError:                                   # (Credential Manager unreadable)
        return None
    if not password:
        return None
    database = str(settings.get("database") or "")
    name = "LSH (Tailscale)" if host == postgres_connection.LIVE_HOST else f"{database} ({host})"
    entry = save_entry({"name": name, "system": "motus", "host": host, "port": int(settings.get("port") or 5432),
                        "database": database, "username": username,
                        "sslmode": str(settings.get("sslmode") or "verify-full"), "cert_file": "",
                        "fingerprint": "", "kind": "manual"}, password)
    mark_current(entry["id"])
    return get_entry(entry["id"])


def select_entry(entry_id):
    """Make it the database LSH connects to."""
    entry = get_entry(entry_id)
    if entry is None:
        raise ValueError("That database is no longer in the list.")
    password = entry_password(entry_id)
    if not password:
        raise ValueError("Its password is missing from Windows Credential Manager: join it again.")
    save_connection_settings(entry["host"], entry["port"], entry["database"], entry["username"], password,
                             entry["sslmode"] or "verify-full", entry["cert_file"] or "")
    mark_current(entry_id)


def entry_database(entry_id):
    """An LSHDatabase for a saved entry, without making it current and
    without initializing it (the caller decides what it may do)."""
    try:
        from .database import LSHDatabase
        from .postgres_connection import install_root_certificate
    except ImportError:
        from database import LSHDatabase
        from postgres_connection import install_root_certificate
    return _open(get_entry(entry_id), entry_password(entry_id), LSHDatabase, install_root_certificate)


def _published_folder():
    return channel.app_data_folder().parent / channel.STABLE_FOLDER


def published_entries() -> list:
    """11.0.5: dev only: the published LSH's saved databases on this PC (dev
    may only copy them, read-only, with the GM's login)."""
    if not channel.is_dev():
        return []
    try:
        data = json.loads((_published_folder() / "databases.json").read_text(encoding="utf-8"))
        entries = [item for item in data["entries"] if isinstance(item, dict) and item.get("id")]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return sorted(entries, key=lambda item: str(item.get("last_used") or ""), reverse=True)


def published_entry(entry_id):
    return next((item for item in published_entries() if item["id"] == entry_id), None)


def published_database(entry_id):
    """One of ``published_entries`` as an LSHDatabase, never initialized."""
    try:
        from .database import LSHDatabase
        from .postgres_connection import install_root_certificate
    except ImportError:
        from database import LSHDatabase
        from postgres_connection import install_root_certificate
    import keyring
    return _open(published_entry(entry_id), keyring.get_password(KEYRING_NAME, entry_id), LSHDatabase,
                 install_root_certificate)


def _open(entry, password, LSHDatabase, install_root_certificate):
    from urllib.parse import quote
    if not entry or not password:
        raise ValueError("That database (or its saved password) is no longer on this PC.")
    dsn = (f"postgresql://{quote(entry['username'], safe='')}:{quote(password, safe='')}"
           f"@{entry['host']}:{int(entry['port'])}/{quote(entry['database'], safe='')}")
    return LSHDatabase(dsn=dsn, sslmode=entry["sslmode"] or "verify-full",
                       sslrootcert=entry["cert_file"] or install_root_certificate(), initialize=False)


def _reachable(host, port, timeout=2):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def entry_from_invite(invite, address=None, port=None) -> dict:
    """``address`` / ``port``: where the game was just found on the network
    (11.0.9: the code's addresses may be old, the router gave the GM's PC
    another one); else the code's first address that answers."""
    if address:
        host = str(address)
    else:
        host = next((item for item in invite.hosts if _reachable(item, invite.port)), invite.hosts[0])
    return {"name": invite.name, "system": invite.system, "host": host, "port": int(port or invite.port),
            "database": invite.database, "username": invite.username, "sslmode": "verify-ca", "cert_file": "",
            "fingerprint": invite.fingerprint, "kind": "joined", "hosts": list(dict.fromkeys([host, *invite.hosts]))}


def manual_entry(host, port, database, username, sslmode) -> dict:
    return {"name": f"{database} @ {host}", "system": "", "host": host, "port": int(port), "database": database,
            "username": username, "sslmode": sslmode, "cert_file": "", "fingerprint": "", "kind": "manual"}


def matching_entry(host, port, database, username):
    """The saved game with this host / port / database / login, or None.
    11.0.9: also the open game typed at another address (ADVANCED shows its
    settings, and the GM's PC got a new address): same database and login."""
    def same(item):
        return item.get("database") == database and item.get("username") == username
    exact = next((item for item in list_entries() if same(item) and item.get("host") == host
                  and int(item.get("port") or 0) == int(port)), None)
    current = get_entry(current_id())
    return exact or (current if current and same(current) else None)


def remember_manual(host, port, database, username, password, sslmode) -> dict:
    """ADVANCED settings just saved: list them too (one entry per host/database/login).
    11.0.8: settings of a game already listed (joined, hosted) change that one
    (it used to become a second, "manual" one without its certificate)."""
    same = matching_entry(host, port, database, username)
    entry = ({**same, "host": host, "port": int(port), "sslmode": sslmode} if same
             else manual_entry(host, port, database, username, sslmode))
    saved = save_entry(entry, password)
    mark_current(saved["id"])
    return saved


def label(entry) -> str:
    return f"{entry.get('name') or entry.get('database')}  ·  {SYSTEM_LABELS.get(entry.get('system') or '', '?')}"

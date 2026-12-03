"""11.0.0: the build channel.

"stable" is the build the players get. "dev" is the test build: it keeps
its own settings folder and Windows Credential Manager entries, so it never
sees the players' database connection or remembered login, and it refuses
to sign in to a database it didn't create (see ``may_open``).

``check_version.py`` reads the CHANNEL line below as text and compares it
with ``AppChannel`` in LSH-Installer.iss.
"""
from __future__ import annotations

import os
from pathlib import Path

CHANNEL = "dev"

STABLE_FOLDER = "LSHDataBank"


def is_dev() -> bool:
    return CHANNEL == "dev"


def data_folder_name() -> str:
    return STABLE_FOLDER + "-dev" if is_dev() else STABLE_FOLDER


def app_data_folder() -> Path:
    """This PC's LSH settings folder for the running channel."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / data_folder_name()


def keyring_service(name: str) -> str:
    """The Credential Manager service name for the running channel."""
    return f"{name} (dev)" if is_dev() else name


def may_open(db_channel: str | None, schema_version: int) -> bool:
    """May this build initialize, sign in to and write to a database?
    Always in stable. In dev only a database the dev build created
    (``lsh_instance.created_by_channel``), or an empty one it is creating."""
    if not is_dev():
        return True
    return int(schema_version or 0) == 0 or db_channel == "dev"

"""10.22 UPDATES: the GM publishes where the new installer is; every PC sees
"update available", downloads it, checks it and installs it.

order.txt: "the admin can place a url from google drive where i distribute so
the others autodownload from the link the installer, or perhaps an
auto-updater in some other way, we have tailscale".

The link can be:
* a Google Drive share link (https://drive.google.com/file/d/<id>/view...):
  it is turned into its direct download, the "can't scan for viruses" page of
  a big file included;
* any http(s) address, e.g. a PC on the tailnet serving the file
  (http://gm-pc.tail1234.ts.net:8000/LSH-Setup.exe);
* a shared folder / file path (\\\\GM-PC\\lsh\\LSH-Setup.exe).

The GM's app computes the installer's SHA-256 when publishing; a download
that doesn't match it is never run. The installer runs silently and LSH
restarts by itself.
"""
from __future__ import annotations

import hashlib
import html
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

try:
    from . import channel, process_env
    from .database import is_admin_role
except ImportError:
    import channel
    import process_env
    from database import is_admin_role

KEYS = ("update_version", "update_url", "update_sha256", "update_notes", "update_size", "update_published_at")
USER_AGENT = "LSH-Updater/1"
MIN_SIZE = 1_000_000              # an installer is bigger than this (a web page is not)
MAX_SIZE = 600_000_000
CHUNK = 256 * 1024
DRIVE_ID_RES = (re.compile(r"drive\.google\.com/file/d/([\w-]{10,})"),
                re.compile(r"drive\.google\.com/(?:open|uc)\?(?:.*&)?id=([\w-]{10,})"),
                re.compile(r"drive\.usercontent\.google\.com/download\?(?:.*&)?id=([\w-]{10,})"))
INSTALLER_ARGS = ("/SILENT", "/SP-", "/NOCANCEL", "/CLOSEAPPLICATIONS", "/NORESTART")
LAUNCH_DELAY = 3                 # seconds for this LSH to close before the installer starts


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def version_tuple(text):
    """'10.22.0' -> (10, 22, 0); junk -> ()."""
    parts = re.findall(r"\d+", str(text or ""))[:4]
    return tuple(int(part) for part in parts)


def is_newer(published, current):
    return bool(version_tuple(published)) and version_tuple(published) > version_tuple(current)


def drive_id(url):
    for pattern in DRIVE_ID_RES:
        match = pattern.search(str(url or ""))
        if match:
            return match.group(1)
    return None


def direct_url(url):
    """The address that gives the file itself (a Drive link -> its download)."""
    file_id = drive_id(url)
    if file_id:
        return f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    return str(url or "").strip()


def clean_link(url):
    """The link the GM typed, checked. Raises ValueError."""
    url = str(url or "").strip().strip('"')
    if not url:
        raise ValueError("Paste the link of the installer (Google Drive, a tailnet address or a shared folder).")
    if len(url) > 600:
        raise ValueError("That link is too long.")
    scheme = urlsplit(url).scheme.lower()
    if scheme in ("http", "https"):
        return url
    if url.startswith("\\\\") or re.match(r"^[A-Za-z]:[\\/]", url):
        return url                                   # a shared folder / a path
    raise ValueError("Use an https:// / http:// link (Google Drive, a tailnet PC) or a shared path \\\\PC\\folder\\"
                     "LSH-Setup.exe.")


def file_sha256(path, progress=None):
    digest = hashlib.sha256()
    total = os.path.getsize(path)
    done = 0
    with open(path, "rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
            done += len(block)
            if progress:
                progress(done, total)
    return digest.hexdigest()


class UpdateService:
    """Where the newest installer is (app_settings, the GM's)."""

    def __init__(self, database):
        self.db = database

    def published(self):
        """{version, url, sha256, notes, size, published_at} or None."""
        with self.db.connect() as con:
            rows = con.execute(
                "SELECT key, value FROM app_settings WHERE key IN (" + ",".join("?" for _ in KEYS) + ")",
                KEYS).fetchall()
        values = {str(row["key"]): str(row["value"] or "") for row in rows}
        if not values.get("update_version") or not values.get("update_url"):
            return None
        return {"version": values["update_version"], "url": values["update_url"],
                "sha256": values.get("update_sha256", "").lower(), "notes": values.get("update_notes", ""),
                "size": int(values.get("update_size") or 0), "published_at": values.get("update_published_at", "")}

    def publish(self, actor_id, version, url, sha256="", notes="", size=0):
        if not version_tuple(version):
            raise ValueError("Write the version of that installer (10.22.0).")
        url = clean_link(url)
        sha256 = str(sha256 or "").strip().lower()
        if sha256 and not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError("The SHA-256 is 64 letters 0-9 / a-f (PICK THE FILE computes it).")
        with self.db.connect() as con:
            row = con.execute("SELECT role, active FROM users WHERE id=?", (int(actor_id),)).fetchone()
            if not row or not row["active"] or not is_admin_role(row["role"]):
                raise PermissionError("Only the GM publishes updates.")
            values = {"update_version": ".".join(str(part) for part in version_tuple(version)),
                      "update_url": url, "update_sha256": sha256, "update_notes": " ".join(str(notes).split())[:300],
                      "update_size": str(max(0, int(size or 0))), "update_published_at": _now()}
            for key, value in values.items():
                if con.execute("SELECT 1 FROM app_settings WHERE key=?", (key,)).fetchone():
                    con.execute("UPDATE app_settings SET value=?, updated_at=? WHERE key=?", (value, _now(), key))
                else:
                    con.execute("INSERT INTO app_settings(key, value, updated_at) VALUES(?,?,?)",
                                (key, value, _now()))
        return values

    def withdraw(self, actor_id):
        with self.db.connect() as con:
            row = con.execute("SELECT role, active FROM users WHERE id=?", (int(actor_id),)).fetchone()
            if not row or not row["active"] or not is_admin_role(row["role"]):
                raise PermissionError("Only the GM publishes updates.")
            con.execute("DELETE FROM app_settings WHERE key IN (" + ",".join("?" for _ in KEYS) + ")", KEYS)


# ------------------------------------------------------------- download
class DownloadError(RuntimeError):
    pass


def _drive_confirm(page, response_url):
    """Google Drive's "can't scan this file for viruses" page: its form."""
    form = re.search(r'<form[^>]+id="download-form"[^>]+action="([^"]+)"', page) or \
        re.search(r'<form[^>]+action="([^"]+)"[^>]*>', page)
    if not form:
        return None
    action = html.unescape(form.group(1))
    fields = dict(re.findall(r'<input[^>]+type="hidden"[^>]+name="([^"]+)"[^>]+value="([^"]*)"', page))
    if not fields:
        return None
    if action.startswith("/"):
        parts = urlsplit(response_url)
        action = f"{parts.scheme}://{parts.netloc}{action}"
    return action + ("&" if "?" in action else "?") + urlencode(fields)


def download(url, target, progress=None, cancelled=lambda: False, opener=urlopen):
    """Fetch the installer at ``url`` into ``target``. Raises DownloadError."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    source = str(url or "").strip()
    if source.startswith("\\\\") or re.match(r"^[A-Za-z]:[\\/]", source):
        if not os.path.isfile(source):
            raise DownloadError(f"Can't reach {source} (is the shared folder open to this PC?).")
        total = os.path.getsize(source)
        done = 0
        with open(source, "rb") as reader, open(partial, "wb") as writer:
            while True:
                if cancelled():
                    raise DownloadError("Cancelled.")
                block = reader.read(CHUNK)
                if not block:
                    break
                writer.write(block)
                done += len(block)
                if progress:
                    progress(done, total)
        os.replace(partial, target)
        return target
    address = direct_url(source)
    for _attempt in range(3):
        request = Request(address, headers={"User-Agent": USER_AGENT})
        try:
            response = opener(request, timeout=30)
        except Exception as exc:                       # (URLError, HTTPError, timeouts...)
            raise DownloadError(f"Can't download it: {exc}") from exc
        with response:
            kind = str(response.headers.get("Content-Type", "")).lower()
            if "text/html" in kind:
                page = response.read(400_000).decode("utf-8", "replace")
                follow = _drive_confirm(page, getattr(response, "url", address) or address)
                if follow and follow != address:
                    address = follow
                    continue
                raise DownloadError("The link gives a web page, not the installer: share the file as \"anyone "
                                    "with the link\" (Google Drive), or check the address.")
            total = int(response.headers.get("Content-Length") or 0)
            if total and total > MAX_SIZE:
                raise DownloadError("That file is far too big to be the installer.")
            done = 0
            with open(partial, "wb") as writer:
                while True:
                    if cancelled():
                        raise DownloadError("Cancelled.")
                    block = response.read(CHUNK)
                    if not block:
                        break
                    writer.write(block)
                    done += len(block)
                    if done > MAX_SIZE:
                        raise DownloadError("That file is far too big to be the installer.")
                    if progress:
                        progress(done, total)
        os.replace(partial, target)
        return target
    raise DownloadError("Google Drive kept answering with a page instead of the file.")


def verify(path, sha256="", progress=None):
    """Raises DownloadError unless ``path`` looks like the published installer."""
    path = Path(path)
    size = path.stat().st_size if path.is_file() else 0
    if size < MIN_SIZE:
        raise DownloadError("What came down is not the installer (too small).")
    with open(path, "rb") as handle:
        if handle.read(2) != b"MZ":
            raise DownloadError("What came down is not a Windows installer.")
    if sha256:
        found = file_sha256(path, progress)
        if found.lower() != sha256.lower():
            raise DownloadError("The file doesn't match the one the GM published (SHA-256): it was not run. "
                                "Ask the GM to publish it again.")
    return True


def download_folder():
    return Path(tempfile.gettempdir()) / "LSH-Update"


def launch_installer(path):
    """Run the installer silently (it closes LSH, replaces it and opens the
    new version). The caller quits the app right after."""
    if os.name != "nt":
        raise DownloadError("The installer runs on Windows.")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(installer_command(path), close_fds=True, creationflags=flags,
                     env=process_env.independent())          # (11.0.19: see process_env)


def installer_command(path):
    """The command line that waits a few seconds (the setup removes the old
    version, which it can't while this LSH is still closing) and then runs the
    setup silently.

    11.0.15: one string, given to Windows as it is. It was a list, and Python
    escaped the quotes inside the cmd /c text as \\" , which cmd.exe doesn't
    understand: the setup never started, LSH closed, and the next opening
    downloaded it again. cmd /s /c drops only the outer pair of quotes."""
    switches = " ".join(INSTALLER_ARGS)
    return f'cmd.exe /d /s /c "ping -n {LAUNCH_DELAY + 1} 127.0.0.1 >nul & "{path}" {switches}"'


# ------------------------------------------------- 11.0.17: hand-over locks
# Named Windows mutexes, the same names as in LSH-Installer.iss: every LSH
# window holds the window lock (the setup waits until none is left before it
# removes the old version), and the setup holds the setup lock while it runs
# (LSH quits once it sees it; an LSH opened meanwhile says so and closes).
_SYNCHRONIZE = 0x00100000


def gui_mutex_name():
    return "LSHDataBankGUI" + ("Dev" if channel.is_dev() else "")


def setup_mutex_name():
    return "LSHDataBankSetup" + ("Dev" if channel.is_dev() else "")


def _kernel32():
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    kernel32.OpenMutexW.argtypes = (ctypes.c_uint32, ctypes.c_bool, ctypes.c_wchar_p)
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    return kernel32


def hold_mutex(name):
    """A handle that keeps the named lock until it is released (or LSH closes);
    None where there are no Windows locks."""
    if os.name != "nt":
        return None
    try:
        return _kernel32().CreateMutexW(None, False, name) or None
    except (OSError, AttributeError):
        return None


def release_mutex(handle):
    if handle and os.name == "nt":
        try:
            _kernel32().CloseHandle(handle)
        except (OSError, AttributeError):
            pass


def mutex_exists(name):
    if os.name != "nt":
        return False
    try:
        kernel32 = _kernel32()
        handle = kernel32.OpenMutexW(_SYNCHRONIZE, False, name)
    except (OSError, AttributeError):
        return False
    if not handle:
        return False
    kernel32.CloseHandle(handle)
    return True


def copy_for_publishing(path):
    """(sha256, size) of the installer the GM picks to publish."""
    path = Path(path)
    if not path.is_file():
        raise ValueError("Pick the LSH-Setup.exe file.")
    verify(path)
    return file_sha256(path), path.stat().st_size


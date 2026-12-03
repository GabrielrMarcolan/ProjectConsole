"""11.0.12: a published LSH updates itself from the repo's GitHub Releases.

When LSH opens it asks GitHub for the repo's latest release. A release
carries ``LSH-Setup_X.Y.Z.exe`` (and ``LSH_X.Y.Z.exe``, the program without
an installer); when X.Y.Z is newer than this LSH, qt_auto_update downloads
the setup, checks it against the SHA-256 GitHub reports for it and installs
it. Only someone logged into the repo's GitHub account can publish there
(publish-release.bat). Dev builds and runs from source never update.

Anything that goes wrong here (no internet, GitHub's rate limit, a release
that doesn't look right) is silent: LSH just opens.
"""
from __future__ import annotations

import json
import os
import re
import sys
from urllib.request import Request, urlopen

try:
    from . import channel
    from .updater import MAX_SIZE, MIN_SIZE, is_newer
except ImportError:
    import channel
    from updater import MAX_SIZE, MIN_SIZE, is_newer

REPO = "GabrielrMarcolan/ProjectConsole"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
USER_AGENT = "LSH-Updater/2"
TIMEOUT = 4
_VERSION = r"\d+(?:\.\d+){1,3}"
_SETUP_RE = re.compile(rf"^LSH-Setup_({_VERSION})\.exe$")
_TAG_RE = re.compile(rf"^v?({_VERSION})$")
_DIGEST_RE = re.compile(r"^sha256:([0-9a-fA-F]{64})$")


def asset_names(version):
    """The published files of ``version``: (setup, program)."""
    return f"LSH-Setup_{version}.exe", f"LSH_{version}.exe"


def enabled(environ=None):
    """Only a published (stable, frozen) LSH updates itself."""
    environ = os.environ if environ is None else environ
    if str(environ.get("LSH_NO_AUTO_UPDATE", "")).strip() not in ("", "0"):
        return False
    return not channel.is_dev() and bool(getattr(sys, "frozen", False))


def parse_release(data):
    """{version, url, sha256, size, name, notes, published_at} of a GitHub
    release, or None when it isn't one LSH should install."""
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    tag = _TAG_RE.match(str(data.get("tag_name") or "").strip())
    if not tag:
        return None
    for asset in data.get("assets") or ():
        if not isinstance(asset, dict):
            continue
        name = _SETUP_RE.match(str(asset.get("name") or ""))
        if not name:
            continue
        if name.group(1) != tag.group(1):
            return None                                      # (a setup that isn't this release's version)
        url = str(asset.get("browser_download_url") or "")
        digest = _DIGEST_RE.match(str(asset.get("digest") or ""))
        size = asset.get("size")
        if not url.startswith(DOWNLOAD_PREFIX) or not digest or isinstance(size, bool) \
                or not isinstance(size, int) or not MIN_SIZE <= size <= MAX_SIZE:
            return None
        return {"version": tag.group(1), "url": url, "sha256": digest.group(1).lower(), "size": size,
                "name": asset["name"], "notes": str(data.get("body") or "")[:2000],
                "published_at": str(data.get("published_at") or "")}
    return None


def latest_release(opener=urlopen, timeout=TIMEOUT):
    """The repo's latest release (parse_release), or None (never raises)."""
    request = Request(LATEST_URL, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    try:
        with opener(request, timeout=timeout) as response:
            data = json.loads(response.read(2_000_000).decode("utf-8"))
    except Exception:                       # (offline, 403 rate limit, timeouts, not JSON...)
        return None
    return parse_release(data)


def newer_release(current, opener=urlopen):
    """The latest release when it is newer than ``current``, else None."""
    info = latest_release(opener)
    return info if info and is_newer(info["version"], current) else None

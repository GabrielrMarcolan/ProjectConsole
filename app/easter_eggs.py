"""Console easter eggs: BADAPPLE and RICKROLL as ASCII animations.

The frames are not shipped with the app. The first play downloads them once
and keeps a small compressed cache in ~/.lsh_data_bank/easter_eggs, so later
plays start at once and work offline.

Faster than the legacy console: Bad Apple came from ~6,500 separate frame
downloads; now it is one archive (~30 MB, a few seconds) read in memory.
Playback follows the clock, so a slow PC skips frames instead of drifting
out of time.
"""
from __future__ import annotations

import gzip
import io
import json
import re
import time
import urllib.request
import zipfile
from pathlib import Path

CACHE_DIR = Path.home() / ".lsh_data_bank" / "easter_eggs"
DOWNLOAD_LIMIT = 64 * 1024 * 1024

EGGS = {
    "BADAPPLE": {
        "title": "BAD APPLE // FULL ASCII SIGNAL",
        "url": "https://codeload.github.com/trung-kieen/bad-apple-ascii/zip/refs/heads/main",
        # Same file name/format as the legacy console, so an old cache is reused.
        "cache": "bad_apple_full_frames.json.gz",
        "fps": 30.0,
    },
    "RICKROLL": {
        "title": "NEVER GONNA GIVE YOU UP // FULL ASCII SIGNAL",
        "url": "https://raw.githubusercontent.com/johnsoupir/ASCII_Rickroll/main/Python/frames.py",
        "cache": "rickroll_frames.json.gz",
        "legacy_cache": "rickroll_frames.py",
        "fps": 1000 / 115,
    },
}
ALIASES = {"BADAPPLE": "BADAPPLE", "BAD-APPLE": "BADAPPLE", "RICKROLL": "RICKROLL", "RICK-ROLL": "RICKROLL"}
RICKROLL_FRAME_LINES = 36


def _fetch(url, limit=DOWNLOAD_LIMIT):
    last_error = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "LSH-Data-Bank"})
            with urllib.request.urlopen(request, timeout=60) as response:
                data = response.read(limit + 1)
            if len(data) > limit:
                raise ValueError("The animation download is larger than expected.")
            return data
        except Exception as error:  # noqa: BLE001 - retried, then raised
            last_error = error
            if attempt < 2:
                time.sleep(0.5 * (attempt + 1))
    raise last_error


def bad_apple_frames_from_zip(data):
    """Frames from the repository archive: frames-ascii/out0001.jpg.txt ..."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = [name for name in archive.namelist()
                 if "/frames-ascii/" in name and name.endswith(".txt")]

        def number(name):
            found = re.search(r"(\d+)", name.rsplit("/", 1)[-1])
            return int(found.group(1)) if found else 0

        frames = [archive.read(name).decode("utf-8", errors="replace").rstrip("\r\n")
                  for name in sorted(names, key=number)]
    # Blank frames are real (an all-black or all-white screen): keep them so
    # the animation keeps its length and timing.
    frames = [frame.replace("\r\n", "\n") or " " for frame in frames]
    if not any(frame.strip() for frame in frames):
        raise ValueError("The Bad Apple archive had no ASCII frames.")
    return frames


def rickroll_frames_from_source(source):
    match = re.search(r'FRAMES\s*=\s*"""(.*?)"""', source, re.DOTALL)
    if not match:
        raise ValueError("The Rickroll frame data could not be read.")
    lines = match.group(1).strip("\n").splitlines()
    if len(lines) < RICKROLL_FRAME_LINES:
        raise ValueError("The Rickroll frame data is incomplete.")
    return ["\n".join(lines[offset:offset + RICKROLL_FRAME_LINES])
            for offset in range(0, len(lines) - RICKROLL_FRAME_LINES + 1, RICKROLL_FRAME_LINES)]


def _read_cache(path):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as cached:
            frames = json.load(cached)
        if isinstance(frames, list) and frames and all(isinstance(frame, str) for frame in frames):
            return [frame or " " for frame in frames]
    except (OSError, ValueError, EOFError):
        pass
    return None


def _write_cache(path, frames):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as cached:
        json.dump(frames, cached, ensure_ascii=False, separators=(",", ":"))
    temporary.replace(path)


def load_frames(kind, cache_dir=None, fetch=_fetch):
    """Return the frame list for ``kind``, downloading it on first use."""
    egg = EGGS[kind]
    cache_dir = Path(cache_dir or CACHE_DIR)
    cache_path = cache_dir / egg["cache"]
    frames = _read_cache(cache_path) if cache_path.exists() else None
    if frames:
        return frames
    if kind == "BADAPPLE":
        frames = bad_apple_frames_from_zip(fetch(egg["url"]))
    else:
        legacy = cache_dir / egg["legacy_cache"]
        if legacy.exists() and legacy.stat().st_size:
            source = legacy.read_text(encoding="utf-8", errors="replace")
        else:
            source = fetch(egg["url"]).decode("utf-8", errors="replace")
        frames = rickroll_frames_from_source(source)
    try:
        _write_cache(cache_path, frames)
    except OSError:
        pass  # plays anyway; it just downloads again next time
    return frames


def frame_at(elapsed_seconds, fps, count):
    """Index of the frame to show after ``elapsed_seconds`` (None = finished)."""
    index = int(max(0.0, elapsed_seconds) * fps)
    return index if index < count else None

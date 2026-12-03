# GitHub Auto-Update Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A published LSH checks the public repo's latest GitHub Release when it opens and, if it is a newer version, downloads that setup, checks it and installs it by itself.

**Architecture:** `app/github_updates.py` (no Qt) reads `releases/latest` from the GitHub API and validates it. `app/qt_auto_update.py` runs that check on a thread when the app opens and drives a progress window (LATER skips this launch). It reuses `updater.download / verify / launch_installer`. Publishing gets `publish-release.bat` (`gh release create`) and versioned file names.

**Tech Stack:** Python 3.14, PySide6, urllib, GitHub REST API (`/repos/{owner}/{repo}/releases/latest`, asset `digest` = `sha256:<hex>`), Inno Setup, `gh` CLI.

**Spec:** the approved design in the conversation of 2026-12-03 (no file):
- Use GitHub Releases, not files committed to git.
- Compare by version, not date.
- Published files are named `LSH-Setup_X.Y.Z.exe` and `LSH_X.Y.Z.exe`; the installed program stays `LSH.exe`.
- Check on open (stable only), quietly, with a 3–4 s timeout.
- If newer: show a window "Updating to X…" with a progress bar and LATER (this launch only), check the SHA-256, install silently and reopen.
- Publish through `publish-release.bat`, which the user runs.

## Global Constraints
- Dev builds (`channel.is_dev()`) and runs from source never check or update.
- The headless host (`--host`) and the TEST window (ticket) never check.
- Nothing is installed without a SHA-256 match against the release asset's `digest`. A release without a digest is ignored.
- The download URL must start with `https://github.com/GabrielrMarcolan/ProjectConsole/releases/download/`.
- No network failure, rate limit or bad JSON ever stops LSH from opening. They are silent.
- `dist-published\LSH.exe` keeps its name, because the GM's "LSH host" startup entry points at it.
- Never commit or push. No co-author lines anywhere.

## Review Focus
- GitHub unreachable or answering 403 (rate limit): LSH opens normally with no message.
- The latest release is an older version or the same version: nothing happens.
- The download is cut off or the hash differs: an error message, nothing runs, LSH keeps working.
- The user presses LATER mid-download: the download stops and nothing runs.
- A release whose asset name doesn't match its tag (`v11.0.12` with `LSH-Setup_11.0.13.exe`) is ignored.

---

### Task 1: `github_updates` (release lookup)

**Files:** Create `app/github_updates.py`; Test `tests/test_github_updates_1112.py`

**Interfaces — Produces:**
- `REPO = "GabrielrMarcolan/ProjectConsole"`, `LATEST_URL`, `DOWNLOAD_PREFIX`
- `asset_names(version) -> (setup, exe)`
- `parse_release(data: dict) -> dict | None`, where the dict is `{version, url, sha256, size, name, notes, published_at}`
- `latest_release(opener=urlopen, timeout=4) -> dict | None`
- `newer_release(current, opener=urlopen) -> dict | None`
- `enabled(environ=os.environ) -> bool`

- [ ] Tests: a valid release parses; it is rejected when the digest is missing or not sha256, the URL is off-repo, the asset name and tag disagree, it is a draft or prerelease, or the size is under 1 MB. `latest_release` returns None on URLError, HTTP 403 and bad JSON. `newer_release` returns None for the same or an older version. `enabled` is False in dev, when not frozen, and when `LSH_NO_AUTO_UPDATE=1`.
- [ ] Run; expect ImportError (RED). Implement. Run; expect OK.

### Task 2: the window on open

**Files:** Create `app/qt_auto_update.py`; Modify `app/qt_main.py` (start it after the login window exists); Test `tests/test_github_updates_1112.py`

**Interfaces — Consumes:** Task 1. `updater.download(url, target, progress, cancelled)`, `updater.verify(path, sha256)`, `updater.launch_installer(path)`.
**Produces:** `AutoUpdater(parent=None, current=app_version(), lookup=newer_release, fetch=updater.download, check=updater.verify, launch=updater.launch_installer, quit=QApplication.quit)` with `.start()`. Its `state` is one of "checking" / "none" / "downloading" / "launched" / "later" / "failed".

- [ ] Tests, with fakes and offscreen Qt:
  - newer, then download OK, then verify OK: `launch` is called once and `quit` is called.
  - LATER during the download: `state` is "later" and `launch` is never called.
  - verify fails: "failed", no launch.
  - no newer release: "none", and no window opens.
- [ ] RED, implement, GREEN. In `qt_main.main()`, call `AutoUpdater(login).start()` only when `github_updates.enabled()` and there is no test ticket.

### Task 3: Publishing

**Files:** Modify `publish-dist.bat`; Create `publish-release.bat`; Test `tests/test_github_updates_1112.py` (script checks)

- [ ] `publish-dist.bat`:
  - copies `dist-dev\LSH-Setup.exe` to `dist-published\LSH-Setup_<v>.exe`;
  - deletes any other `dist-published\LSH-Setup*.exe`;
  - keeps `LSH.exe`.
- [ ] `publish-release.bat`:
  - reads `dist-published\VERSION.txt` and refuses a dev build;
  - needs `gh`, and stops if the release `v<v>` already exists;
  - copies `LSH.exe` to `%TEMP%\LSH-release\LSH_<v>.exe`;
  - runs `gh release create v<v> <setup> <exe> --title "LSH <v>" --latest`, with notes from the optional `release-notes.txt`, otherwise a default line.
- [ ] Tests: both scripts name the versioned files, and `publish-release.bat` refuses "dev".

### Task 4: Version, docs, build

- [ ] Bump to 11.0.12: qt_main BUILD, build.bat, LSH-Installer.iss, test_dev_channel_1100, the version line of docs/GUIA-DO-JOGADOR.md.
- [ ] README: a download link to `releases/latest`. README-DEV: an 11.0.12 section. Checklist: 11.0.12 items.
- [ ] Run the full suite and build the dev version. Smoke-test that the dev exe opens and does not call GitHub.

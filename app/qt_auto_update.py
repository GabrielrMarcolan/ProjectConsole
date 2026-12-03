"""11.0.12: when a published LSH opens, it updates itself from GitHub.

A thread asks github_updates for a newer release (nothing is shown while it
looks, nor when there is none). The file is checked against the release's
SHA-256 before the installer runs silently; LSH closes and the installer opens
the new version.

11.0.13: one LSH window downloads at a time (``updating.lock`` in the download
folder; two windows used to write the same file), and the setups of earlier
updates are deleted (87 MB each, they stayed in %TEMP% for ever).

11.0.14: the update window stays on top (after a remembered login it hid behind
the terminal and LSH seemed to close by itself).

11.0.15: the update window blocks LSH until it is done (or LATER).

11.0.17:
* LSH asks first (Yes / No), every time a newer version exists. 11.0.14's "don't
  try the same update again for a day" is gone: it also hid the update from an
  LSH the user had downgraded on purpose.
* LSH doesn't close the moment the setup is started: it shows "Starting the
  installer…" until the setup runs (its window lock, see updater.setup_mutex_name).
  The setup shows its own window at once and waits for every LSH window to
  close, so something is on screen from LSH closing until the new one opens.

11.0.19: the question is only the question (no list of changes), and the setup
no longer inherits this LSH's _MEI folder (see process_env).
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

try:
    from . import github_updates, updater
except ImportError:
    import github_updates
    import updater


LOCK_NAME = "updating.lock"
STALE_LOCK = 30 * 60                     # seconds: a lock this old was left by an LSH that crashed
SETUP_WAIT = 20.0                        # seconds LSH waits for the setup to show up before it closes anyway


def _app_version():
    return QApplication.applicationVersion() or ""


def _warn(text):
    QMessageBox.warning(None, "LSH update", text)


def ask_text(release, current):
    """11.0.19: only the question (the release's list of changes is not shown)."""
    return f"LSH {release['version']} is available (you have {current}).\n\nUpdate now?"


def _ask(release, current):
    """Yes / No: install ``release`` now?"""
    box = QMessageBox(QMessageBox.Icon.Question, "LSH update", ask_text(release, current),
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.Yes)
    box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    box.setWindowModality(Qt.WindowModality.ApplicationModal)
    return box.exec() == QMessageBox.StandardButton.Yes


def _setup_started():
    return updater.mutex_exists(updater.setup_mutex_name())


class AutoUpdater(QObject):
    """state: checking -> none | asking -> declined | downloading -> later | failed
    | installing -> launched."""

    def __init__(self, parent=None, current=None, lookup=github_updates.newer_release, fetch=updater.download,
                 check=updater.verify, launch=updater.launch_installer, quit=None, notify=_warn, folder=None,
                 ask=_ask, setup_started=_setup_started, setup_wait=SETUP_WAIT):
        super().__init__(parent)
        self.current = current
        self.lookup, self.fetch, self.check, self.launch = lookup, fetch, check, launch
        self.quit = quit or QApplication.quit
        self.notify = notify
        self.ask = ask
        self.setup_started = setup_started
        self.setup_wait = float(setup_wait)
        self.folder = Path(folder) if folder else updater.download_folder()
        self.state = "idle"
        self.release = None
        self.dialog = None
        self._current = ""
        self._job = {}
        self._locked = False
        self._installing_since = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._tick)

    def start(self):
        self.state = "checking"
        current = self._current = self.current or _app_version()
        job = self._job = {"done": False, "result": None}

        def look():
            try:
                job["result"] = self.lookup(current)
            except Exception:                    # (never keeps LSH from opening)
                job["result"] = None
            job["done"] = True

        threading.Thread(target=look, daemon=True).start()
        self._timer.start()

    def _tick(self):
        job = self._job
        if self.state == "checking":
            if not job.get("done"):
                return
            found = job["result"]
            if not found:
                self._finish("none")
                return
            self.state = "asking"                # (the question runs its own event loop: no ticks meanwhile)
            self._timer.stop()
            try:
                yes = bool(self.ask(found, self._current))
            except Exception:
                yes = False
            if not yes:
                self._finish("declined")
                return
            self._download(found)
        elif self.state == "downloading":
            if self.dialog is not None:
                total = job.get("total") or self.release.get("size") or 0
                if total:
                    self.dialog.setValue(min(999, int(1000 * job.get("bytes", 0) / total)))
                self.dialog.setLabelText("Checking the file…" if job.get("phase") == "verify" else
                                         f"Updating LSH to {self.release['version']}… "
                                         f"{job.get('bytes', 0) // 1_000_000} of {total // 1_000_000} MB")
            if not job.get("done"):
                return
            if job.get("error"):
                self._close_dialog()
                self._finish("failed")
                self.notify(f"LSH {self.release['version']} couldn't be installed: {job['error']}\n"
                            "LSH opens as it is; it asks again the next time it opens.")
                return
            try:
                self.launch(job["target"])
            except Exception as exc:
                self._close_dialog()
                self._finish("failed")
                self.notify(f"Couldn't start the installer: {exc}\nIt is in {job['target']}.")
                return
            self._installing()
        elif self.state == "installing":
            try:
                started = bool(self.setup_started())
            except Exception:
                started = False
            if started or time.monotonic() - self._installing_since > self.setup_wait:
                self._close_dialog()
                self._finish("launched")
                self.quit()

    def _installing(self):
        """The setup was started: LSH stays on screen until the setup shows up."""
        self.state = "installing"
        self._installing_since = time.monotonic()
        if self.dialog is not None:
            try:
                self.dialog.canceled.disconnect(self._later)
            except (RuntimeError, TypeError):
                pass
            self.dialog.setCancelButton(None)
            self.dialog.setRange(0, 0)               # (a busy bar)
            self.dialog.setLabelText(f"Starting the installer of LSH {self.release['version']}…\n"
                                     "LSH closes and opens again by itself.")

    def _take_lock(self):
        """True when this LSH may download (no other window is doing it)."""
        lock = self.folder / LOCK_NAME
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            try:
                if time.time() - lock.stat().st_mtime > STALE_LOCK:
                    lock.unlink()
            except FileNotFoundError:
                pass
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except OSError:                          # (FileExistsError: another window is downloading it)
            return False
        with os.fdopen(handle, "w") as stream:
            stream.write(str(os.getpid()))
        self._locked = True
        return True

    def _release_lock(self):
        if self._locked:
            self._locked = False
            try:
                (self.folder / LOCK_NAME).unlink()
            except OSError:
                pass

    def _clear_old_downloads(self, keep):
        for old in self.folder.glob("LSH-Setup*"):
            if old.name != keep:
                try:
                    old.unlink()
                except OSError:                  # (in use: left for the next time)
                    pass

    def _download(self, release):
        self.release = release
        if not self._take_lock():
            self._finish("none")
            return
        self.state = "downloading"
        target = self.folder / release["name"]
        self._clear_old_downloads(target.name)
        job = self._job = {"done": False, "error": None, "bytes": 0, "total": release.get("size") or 0,
                           "phase": "download", "target": target, "cancel": False}
        dialog = QProgressDialog(f"Updating LSH to {release['version']}…", "LATER", 0, 1000)
        dialog.setWindowTitle("LSH update")
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.canceled.connect(self._later)
        self.dialog = dialog
        dialog.show()

        def work():
            try:
                self.fetch(release["url"], target,
                           progress=lambda done, total: job.update(bytes=done, total=total or job["total"]),
                           cancelled=lambda: job["cancel"])
                if job["cancel"]:
                    return
                job["phase"] = "verify"
                self.check(target, release["sha256"])
            except Exception as exc:              # (shown by _tick unless LATER was pressed)
                job["error"] = str(exc) or exc.__class__.__name__
            finally:
                job["done"] = True

        threading.Thread(target=work, daemon=True).start()
        self._timer.start()

    def _later(self):
        if self.state != "downloading":
            return
        self._job["cancel"] = True
        self._close_dialog()
        self._finish("later")

    def _close_dialog(self):
        dialog, self.dialog = self.dialog, None
        if dialog is not None:
            try:
                dialog.canceled.disconnect(self._later)
            except (RuntimeError, TypeError):
                pass
            dialog.close()
            dialog.deleteLater()

    def _finish(self, state):
        self.state = state
        self._timer.stop()
        self._release_lock()

"""11.0.12: a published LSH updates itself from the repo's GitHub Releases."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import github_updates  # noqa: E402

DIGEST = "a" * 64


def release(tag="v11.0.12", name="LSH-Setup_11.0.12.exe", digest="sha256:" + DIGEST, size=87_000_000,
            url=None, **extra):
    asset = {"name": name, "size": size, "digest": digest,
             "browser_download_url": url or f"{github_updates.DOWNLOAD_PREFIX}{tag}/{name}"}
    data = {"tag_name": tag, "draft": False, "prerelease": False, "body": "Novidades",
            "published_at": "2026-12-03T12:00:00Z",
            "assets": [{"name": "LSH_11.0.12.exe", "size": 63_000_000, "digest": "sha256:" + "b" * 64,
                        "browser_download_url": f"{github_updates.DOWNLOAD_PREFIX}{tag}/LSH_11.0.12.exe"}, asset]}
    data.update(extra)
    return data


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def answering(payload):
    def opener(request, timeout=None):
        opener.requests.append((request, timeout))
        if isinstance(payload, Exception):
            raise payload
        return _Response(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
    opener.requests = []
    return opener


class ParseReleaseTests(unittest.TestCase):
    def test_a_release_with_its_setup_is_read(self):
        info = github_updates.parse_release(release())
        self.assertEqual(info["version"], "11.0.12")
        self.assertEqual(info["sha256"], DIGEST)
        self.assertEqual(info["name"], "LSH-Setup_11.0.12.exe")
        self.assertEqual(info["size"], 87_000_000)
        self.assertTrue(info["url"].startswith(github_updates.DOWNLOAD_PREFIX))
        self.assertEqual(info["notes"], "Novidades")

    def test_releases_that_cant_be_trusted_are_ignored(self):
        for data in (release(digest=None), release(digest="md5:" + DIGEST), release(digest="sha256:xyz"),
                     release(url="https://evil.example/LSH-Setup_11.0.12.exe"),
                     release(url="https://github.com/someone/else/releases/download/v11.0.12/LSH-Setup_11.0.12.exe"),
                     release(name="LSH-Setup_11.0.13.exe"), release(draft=True), release(prerelease=True),
                     release(size=1000), release(name="LSH-Setup.exe"), {"tag_name": "v11.0.12", "assets": []},
                     {}, [], "junk"):
            with self.subTest(data=str(data)[:90]):
                self.assertIsNone(github_updates.parse_release(data))

    def test_versioned_names(self):
        self.assertEqual(github_updates.asset_names("11.0.12"), ("LSH-Setup_11.0.12.exe", "LSH_11.0.12.exe"))


class LatestReleaseTests(unittest.TestCase):
    def test_asks_the_repo_with_a_short_timeout(self):
        opener = answering(release())
        self.assertEqual(github_updates.latest_release(opener)["version"], "11.0.12")
        request, timeout = opener.requests[0]
        self.assertEqual(request.full_url, github_updates.LATEST_URL)
        self.assertIn("GabrielrMarcolan/ProjectConsole", request.full_url)
        self.assertLessEqual(timeout, 5)

    def test_no_internet_or_a_rate_limit_is_silent(self):
        for failure in (URLError("offline"), HTTPError(github_updates.LATEST_URL, 403, "rate limit", {}, None),
                        TimeoutError(), OSError("reset"), b"<html>not json"):
            with self.subTest(failure=repr(failure)[:40]):
                self.assertIsNone(github_updates.latest_release(answering(failure)))

    def test_only_a_newer_version_is_offered(self):
        opener = answering(release())
        self.assertEqual(github_updates.newer_release("11.0.11", opener)["version"], "11.0.12")
        self.assertIsNone(github_updates.newer_release("11.0.12", opener))
        self.assertIsNone(github_updates.newer_release("11.1.0", opener))


class EnabledTests(unittest.TestCase):
    def test_only_a_published_exe_updates_itself(self):
        with patch.object(github_updates.channel, "is_dev", return_value=False), \
                patch.object(github_updates.sys, "frozen", True, create=True):
            self.assertTrue(github_updates.enabled({}))
            self.assertFalse(github_updates.enabled({"LSH_NO_AUTO_UPDATE": "1"}))
        with patch.object(github_updates.channel, "is_dev", return_value=True), \
                patch.object(github_updates.sys, "frozen", True, create=True):
            self.assertFalse(github_updates.enabled({}))
        with patch.object(github_updates.channel, "is_dev", return_value=False):
            if hasattr(github_updates.sys, "frozen"):
                self.skipTest("running frozen")
            self.assertFalse(github_updates.enabled({}))                  # (from source)


class _UpdaterHarness(unittest.TestCase):
    """An AutoUpdater with fakes for the network, the installer and quitting."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def make(self, found=True, fetch=None, check=None, folder=None):
        import tempfile
        import qt_auto_update
        calls = {"launch": [], "quit": 0, "notify": [], "fetch": 0}
        info = github_updates.parse_release(release()) if found else None

        def default_fetch(url, target, progress=None, cancelled=lambda: False):
            calls["fetch"] += 1
            Path(target).write_bytes(b"MZ" + b"0" * 10)
            if progress:
                progress(12, 12)
            return target

        updater = qt_auto_update.AutoUpdater(
            current="11.0.11", lookup=lambda current: info, fetch=fetch or default_fetch,
            check=check or (lambda path, sha256: True), launch=lambda path: calls["launch"].append(path),
            quit=lambda: calls.__setitem__("quit", calls["quit"] + 1),
            notify=lambda text: calls["notify"].append(text), folder=folder or Path(tempfile.mkdtemp()),
            ask=lambda found, current: True, setup_started=lambda: True)      # (11.0.17: Yes; the setup runs)
        return updater, calls

    def run_until_done(self, updater, seconds=5):
        import time
        end = time.time() + seconds
        while updater.state in ("checking", "asking", "downloading", "installing") and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)
        return updater.state

class AutoUpdaterTests(_UpdaterHarness):
    """The window LSH shows when it opens and the repo has a newer version."""

    def test_a_newer_version_is_downloaded_checked_and_installed(self):
        checked = []
        updater, calls = self.make(check=lambda path, sha256: checked.append(sha256) or True)
        updater.start()
        self.assertEqual(self.run_until_done(updater), "launched")
        self.assertEqual(checked, [DIGEST])
        self.assertEqual(len(calls["launch"]), 1)
        self.assertTrue(str(calls["launch"][0]).endswith("LSH-Setup_11.0.12.exe"))
        self.assertEqual(calls["quit"], 1)

    def test_nothing_newer_shows_nothing(self):
        updater, calls = self.make(found=False)
        updater.start()
        self.assertEqual(self.run_until_done(updater), "none")
        self.assertIsNone(updater.dialog)
        self.assertEqual((calls["fetch"], calls["launch"], calls["quit"], calls["notify"]), (0, [], 0, []))

    def test_later_stops_the_download_and_runs_nothing(self):
        import threading
        release_gate = threading.Event()

        def slow_fetch(url, target, progress=None, cancelled=lambda: False):
            while not cancelled():
                release_gate.wait(0.01)
            raise github_updates_download_error("Cancelled.")

        updater, calls = self.make(fetch=slow_fetch)
        updater.start()
        import time
        end = time.time() + 5
        while updater.dialog is None and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)
        from PySide6.QtWidgets import QPushButton
        later = [b for b in updater.dialog.findChildren(QPushButton) if b.text() == "LATER"]
        self.assertEqual(len(later), 1)
        later[0].click()
        self.assertEqual(self.run_until_done(updater), "later")
        time.sleep(0.1)
        self.app.processEvents()
        self.assertEqual((calls["launch"], calls["quit"], calls["notify"]), ([], 0, []))

    def test_a_file_that_fails_the_check_is_never_run(self):
        def bad_check(path, sha256):
            raise github_updates_download_error("The file doesn't match.")

        updater, calls = self.make(check=bad_check)
        updater.start()
        self.assertEqual(self.run_until_done(updater), "failed")
        self.assertEqual((calls["launch"], calls["quit"]), ([], 0))
        self.assertEqual(len(calls["notify"]), 1)
        self.assertIn("match", calls["notify"][0])


class AutoUpdaterFolderTests(_UpdaterHarness):
    """11.0.13: the download folder (%TEMP%\LSH-Update) and two LSH windows open at once."""

    def folder(self):
        import shutil
        import tempfile
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        return folder

    def test_old_downloads_are_removed(self):
        folder = self.folder()
        for name in ("LSH-Setup_11.0.5.exe", "LSH-Setup_11.0.9.exe.part", "LSH-Setup-10.22.0.exe"):
            (folder / name).write_bytes(b"MZ" + b"0" * 100)
        (folder / "notes.txt").write_text("mine")
        updater, calls = self.make(folder=folder)
        updater.start()
        self.assertEqual(self.run_until_done(updater), "launched")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["LSH-Setup_11.0.12.exe", "notes.txt"])

    def test_a_second_window_doesnt_download_it_again(self):
        import threading
        import time
        folder = self.folder()
        go = threading.Event()

        def slow_fetch(url, target, progress=None, cancelled=lambda: False):
            go.wait(5)
            Path(target).write_bytes(b"MZ")
            return target

        first, first_calls = self.make(fetch=slow_fetch, folder=folder)
        first.start()
        end = time.time() + 5
        while first.state != "downloading" and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)
        second, second_calls = self.make(folder=folder)
        second.start()
        self.assertEqual(self.run_until_done(second), "none")
        self.assertEqual((second_calls["fetch"], second_calls["launch"]), (0, []))
        go.set()
        self.assertEqual(self.run_until_done(first), "launched")
        self.assertEqual(len(first_calls["launch"]), 1)

    def test_a_lock_left_by_a_crash_doesnt_block_updates_for_ever(self):
        import os
        import time
        folder = self.folder()
        lock = folder / "updating.lock"
        lock.write_text("1234")
        old = time.time() - 3 * 3600
        os.utime(lock, (old, old))
        updater, calls = self.make(folder=folder)
        updater.start()
        self.assertEqual(self.run_until_done(updater), "launched")

    def test_later_or_a_failure_lets_the_next_opening_try_again(self):
        folder = self.folder()

        def bad_check(path, sha256):
            raise github_updates_download_error("The file doesn't match.")

        updater, calls = self.make(check=bad_check, folder=folder)
        updater.start()
        self.assertEqual(self.run_until_done(updater), "failed")
        self.assertFalse((folder / "updating.lock").exists())


class StartupTests(unittest.TestCase):
    def test_lsh_starts_the_check_only_when_it_may_update(self):
        import qt_main
        started = []

        class FakeUpdater:
            def start(self):
                started.append(self)

        with patch.object(qt_main, "_auto_updater_class", return_value=FakeUpdater),                 patch.object(github_updates, "enabled", return_value=False):
            self.assertIsNone(qt_main._start_auto_update())
        self.assertEqual(started, [])
        with patch.object(qt_main, "_auto_updater_class", return_value=FakeUpdater),                 patch.object(github_updates, "enabled", return_value=True):
            self.assertIs(qt_main._start_auto_update(), started[0])

    def test_a_broken_check_never_keeps_lsh_from_opening(self):
        import qt_main
        with patch.object(github_updates, "enabled", side_effect=RuntimeError("boom")):
            self.assertIsNone(qt_main._start_auto_update())


class PublishScriptTests(unittest.TestCase):
    """publish-dist.bat names the setup by version; publish-release.bat puts it on GitHub."""

    def run_release(self, version_line, files=("LSH.exe", "LSH-Setup_{v}.exe")):
        import shutil
        import subprocess
        import tempfile
        folder = Path(tempfile.mkdtemp(prefix="lsh-release-test-"))
        self.addCleanup(shutil.rmtree, folder, True)
        shutil.copy(ROOT / "publish-release.bat", folder)
        published = folder / "dist-published"
        published.mkdir()
        version = version_line.split()[0]
        for name in files:
            (published / name.format(v=version)).write_bytes(b"MZ")
        (published / "VERSION.txt").write_text(version_line + "\n", encoding="ascii")
        env = {**os.environ, "LSH_RELEASE_DRY_RUN": "1"}
        result = subprocess.run(["cmd", "/c", str(folder / "publish-release.bat")], input="Y\n", text=True,
                                capture_output=True, env=env, timeout=60, cwd=folder)
        return result.returncode, result.stdout + result.stderr

    @unittest.skipUnless(os.name == "nt", "Windows batch file")
    def test_a_stable_build_is_released_with_versioned_names(self):
        code, output = self.run_release("11.0.12 - the last version given to the players")
        self.assertEqual(code, 0, output)
        self.assertIn('gh release create "v11.0.12"', output)
        self.assertIn("LSH-Setup_11.0.12.exe", output)
        self.assertIn("LSH_11.0.12.exe", output)
        self.assertIn("--latest", output)
        self.assertIn(github_updates.REPO, output)

    @unittest.skipUnless(os.name == "nt", "Windows batch file")
    def test_a_dev_build_or_a_missing_setup_is_refused(self):
        code, output = self.run_release("11.0.12 dev - test build")
        self.assertNotEqual(code, 0)
        self.assertNotIn("gh release create", output)
        code, output = self.run_release("11.0.12 - the last version", files=("LSH.exe",))
        self.assertNotEqual(code, 0)
        self.assertNotIn("gh release create", output)

    def test_publish_dist_keeps_lsh_exe_and_names_the_setup_by_version(self):
        text = (ROOT / "publish-dist.bat").read_text(encoding="utf-8")
        self.assertIn(r'"dist-published\LSH.exe"', text)            # (the GM's host starts this file)
        self.assertIn("LSH-Setup_%VERSION%.exe", text)
        self.assertNotIn(r'copy /y "dist-dev\LSH-Setup.exe" "dist-published\LSH-Setup.exe"', text)


class PublishDistTests(unittest.TestCase):
    """11.0.13: publish-dist.bat refused while dist-published\LSH.exe ran, and the GM's
    LSH host always runs from it (the "LSH host" startup entry)."""

    @unittest.skipUnless(os.name == "nt", "Windows batch file")
    def test_a_running_published_exe_is_moved_aside_and_replaced(self):
        import shutil
        import subprocess
        import tempfile
        folder = Path(tempfile.mkdtemp(prefix="lsh-publish-test-"))
        shutil.copy(ROOT / "publish-dist.bat", folder)
        (folder / "dist-dev").mkdir()
        (folder / "dist-published").mkdir()
        (folder / "dist-dev" / "LSH.exe").write_bytes(b"MZ new build")
        (folder / "dist-dev" / "LSH-Setup.exe").write_bytes(b"MZ new setup")
        (folder / "dist-dev" / "VERSION.txt").write_text("11.0.13 stable - test build\n", encoding="ascii")
        (folder / "dist-published" / "LSH-Setup.exe").write_bytes(b"MZ old setup")
        running = folder / "dist-published" / "LSH.exe"
        shutil.copy(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "ping.exe", running)
        host = subprocess.Popen([str(running), "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            result = subprocess.run(["cmd", "/c", str(folder / "publish-dist.bat")], input="\n", text=True,
                                    capture_output=True, timeout=60, cwd=folder)
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertIsNone(host.poll())                                   # (the host still runs)
            self.assertEqual(running.read_bytes(), b"MZ new build")
            published = sorted(p.name for p in (folder / "dist-published").iterdir())
            self.assertIn("LSH-Setup_11.0.13.exe", published)
            self.assertNotIn("LSH-Setup.exe", published)
            self.assertEqual(len([n for n in published if n.startswith("LSH-previous-")]), 1, published)
            self.assertTrue((folder / "dist-published" / "VERSION.txt").read_text().startswith("11.0.13 "))
        finally:
            host.kill()
            host.wait()
        # the next publish deletes the old copy once it no longer runs
        result = subprocess.run(["cmd", "/c", str(folder / "publish-dist.bat")], input="\n", text=True,
                                capture_output=True, timeout=60, cwd=folder)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertFalse([p for p in (folder / "dist-published").iterdir() if p.name.startswith("LSH-previous-")])
        shutil.rmtree(folder, True)


def github_updates_download_error(text):
    import updater
    return updater.DownloadError(text)


if __name__ == "__main__":
    unittest.main()

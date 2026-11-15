import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from app import easter_eggs


def _bad_apple_zip(count=3):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        # Stored out of order on purpose: frames must come back in number order.
        for number in reversed(range(1, count + 1)):
            archive.writestr(f"bad-apple-ascii-main/frames-ascii/out{number:04d}.jpg.txt",
                             f"frame {number}\r\n@@@@\r\n")
        archive.writestr("bad-apple-ascii-main/bad_apple.mp4", b"not a frame")
        archive.writestr("bad-apple-ascii-main/frames-bad-apple/out0001.jpg", b"jpg")
    return buffer.getvalue()


class EasterEggFrameTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.cache = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_bad_apple_is_one_download_then_cached(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return _bad_apple_zip(3)

        frames = easter_eggs.load_frames("BADAPPLE", self.cache, fetch)
        self.assertEqual(frames, ["frame 1\n@@@@", "frame 2\n@@@@", "frame 3\n@@@@"])
        self.assertEqual(len(calls), 1)
        self.assertTrue((self.cache / "bad_apple_full_frames.json.gz").exists())
        # Second play: offline, from the cache.
        self.assertEqual(easter_eggs.load_frames("BADAPPLE", self.cache, lambda url: 1 / 0), frames)

    def test_rickroll_splits_36_line_frames_and_reuses_the_legacy_cache(self):
        lines = [f"line {index}" for index in range(72)]
        (self.cache / "rickroll_frames.py").write_text('FRAMES = """' + "\n".join(lines) + '"""', encoding="utf-8")
        frames = easter_eggs.load_frames("RICKROLL", self.cache, lambda url: 1 / 0)
        self.assertEqual(len(frames), 2)
        self.assertEqual(frames[1].splitlines()[0], "line 36")

    def test_a_broken_cache_downloads_again(self):
        (self.cache / "bad_apple_full_frames.json.gz").write_bytes(b"garbage")
        frames = easter_eggs.load_frames("BADAPPLE", self.cache, lambda url: _bad_apple_zip(2))
        self.assertEqual(len(frames), 2)

    def test_playback_follows_the_clock(self):
        self.assertEqual(easter_eggs.frame_at(0, 30, 100), 0)
        self.assertEqual(easter_eggs.frame_at(1.0, 30, 100), 30)   # a slow PC skips, never drifts
        self.assertIsNone(easter_eggs.frame_at(4.0, 30, 100))     # finished


try:
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app import qt_app
except ImportError:  # pragma: no cover - Qt missing
    qt_app = None


@unittest.skipIf(qt_app is None, "PySide6 not installed")
class EasterEggConsoleTests(unittest.TestCase):
    def test_console_plays_and_stop_restores_the_console(self):
        app = QApplication.instance() or QApplication([])
        host = qt_app.QWidget()
        # Just the console pieces of MainWindow, without a database.
        window = type("W", (), {})()
        window.console_output = qt_app.QPlainTextEdit(host)
        window.console_output.resize(800, 600)
        window.console_output.setPlainText("[10:00:00] > HELP")
        window.workspace_tabs = qt_app.QTabWidget(host)
        window.workspace_tabs.addTab(qt_app.QWidget(), "WORKSPACE")
        window.workspace_tabs.addTab(qt_app.QWidget(), "CONSOLE")
        window._easter_egg = None
        window._easter_egg_loading = True
        window._easter_egg_timer = qt_app.QTimer()
        for name in ("_easter_egg_loaded", "_easter_egg_tick", "_stop_easter_egg", "console_write"):
            setattr(window, name, getattr(qt_app.MainWindow, name).__get__(window))
        window._easter_egg_loaded("RICKROLL", ["A\nB", "C\nD"], "")
        self.assertIn("FRAME 1/2", window.console_output.toPlainText())
        self.assertEqual(window.workspace_tabs.currentIndex(), 1)
        window._stop_easter_egg()
        text = window.console_output.toPlainText()
        self.assertTrue(text.startswith("[10:00:00] > HELP"))
        self.assertIn("[SIGNAL STOPPED]", text)
        self.assertIsNone(window._easter_egg)
        window._easter_egg_loaded("BADAPPLE", None, "offline")
        self.assertIn("[SIGNAL LOST] offline", window.console_output.toPlainText())
        app.processEvents()


if __name__ == "__main__":
    unittest.main()

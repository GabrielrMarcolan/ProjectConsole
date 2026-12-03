"""11.0.14: the update window stays in sight. (11.0.14's "don't retry for a day" tests left in
11.0.17: LSH asks Yes / No every time instead, see test_update_flow_1117.)"""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_github_updates_1112 import DIGEST, _UpdaterHarness  # noqa: E402,F401


class UpdateWindowTests(_UpdaterHarness):
    def test_the_update_window_stays_on_top(self):
        import threading
        from PySide6.QtCore import Qt
        go = threading.Event()

        def slow_fetch(url, target, progress=None, cancelled=lambda: False):
            go.wait(5)
            Path(target).write_bytes(b"MZ")
            return target

        updater, calls = self.make(fetch=slow_fetch)
        updater.start()
        end = time.time() + 5
        while updater.dialog is None and time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(updater.dialog.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        # 11.0.15: LSH can't be used while the update downloads (it closed under the user's hands)
        self.assertEqual(updater.dialog.windowModality(), Qt.WindowModality.ApplicationModal)
        go.set()
        self.assertEqual(self.run_until_done(updater), "launched")


if __name__ == "__main__":
    unittest.main()

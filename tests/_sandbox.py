"""The tests never read or write the real app settings (preferences.json,
postgresql.json in %LOCALAPPDATA%\\LSHDataBank): each test run gets an empty
folder of its own, so the tests see the defaults (e.g. confirm_attack off)
whatever the user picked in PREFERENCES, and leave the user's file alone."""
import atexit
import os
import shutil
import tempfile

if not os.environ.get("LSH_TEST_SANDBOX"):
    _folder = tempfile.mkdtemp(prefix="lsh-test-settings-")
    os.environ["LSH_TEST_SANDBOX"] = _folder
    os.environ["LOCALAPPDATA"] = _folder
    os.environ["XDG_DATA_HOME"] = _folder
    atexit.register(shutil.rmtree, _folder, True)

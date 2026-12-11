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

# 11.0.20: nor the real HKCU Run key (the phone service's "LSH phones" entry is not under
# LOCALAPPDATA). mobile.config skips the registry while this is set.
os.environ.setdefault("LSH_NO_AUTOSTART", "1")

# 11.0.13: nor the real Windows Credential Manager (a stable test run wrote the
# players' saved passwords). Every process that imports this gets a memory keyring.
try:
    import keyring
    from keyring.backend import KeyringBackend
    from keyring.errors import PasswordDeleteError
except ImportError:                      # (keyring not installed: nothing to protect)
    keyring = None

if keyring is not None:
    class _MemoryKeyring(KeyringBackend):
        priority = 1

        def __init__(self):
            super().__init__()
            self.values = {}

        def get_password(self, service, username):
            return self.values.get((service, username))

        def set_password(self, service, username, password):
            self.values[(service, username)] = password

        def delete_password(self, service, username):
            if self.values.pop((service, username), None) is None:
                raise PasswordDeleteError("No such password.")

    if type(keyring.get_keyring()).__name__ != "_MemoryKeyring":
        keyring.set_keyring(_MemoryKeyring())

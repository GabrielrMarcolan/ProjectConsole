"""11.0.13: the tests never read or write the real Windows Credential Manager.

The sandbox moved the settings folders aside but not the keyring: in a stable
test run (every stable build runs the suite as stable) a test saving a
password wrote the players' real "LSH DATA BANK PostgreSQL" entry."""
try:
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import unittest

import keyring


class SandboxKeyringTests(unittest.TestCase):
    def test_the_keyring_is_a_memory_one(self):
        backend = keyring.get_keyring()
        self.assertEqual(type(backend).__name__, "_MemoryKeyring")
        keyring.set_password("LSH DATA BANK PostgreSQL", "sandbox-check", "x")
        self.assertEqual(keyring.get_password("LSH DATA BANK PostgreSQL", "sandbox-check"), "x")
        keyring.delete_password("LSH DATA BANK PostgreSQL", "sandbox-check")
        self.assertIsNone(keyring.get_password("LSH DATA BANK PostgreSQL", "sandbox-check"))
        with self.assertRaises(keyring.errors.PasswordDeleteError):
            keyring.delete_password("LSH DATA BANK PostgreSQL", "sandbox-check")


if __name__ == "__main__":
    unittest.main()

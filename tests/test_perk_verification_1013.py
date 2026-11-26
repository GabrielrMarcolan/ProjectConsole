"""Step 11: every research perk works in play (see perk_checks_1013.py)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from perk_checks_1013 import PERKS, check  # noqa: E402


class EveryPerkWorksTests(unittest.TestCase):
    def test_all_75_perks(self):
        self.assertEqual(len(PERKS), 75)           # 10.23: Contra-Ataque Paciente is inside Resposta Instantânea
        for key in PERKS:
            with self.subTest(perk=key):
                ok, note = check(key)
                self.assertTrue(ok, f"{key}: {note}")


if __name__ == "__main__":
    unittest.main()

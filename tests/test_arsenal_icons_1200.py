"""12.x phones polish 1: which icon an arsenal item gets moved from qt_icons to the
pure ``arsenal_icons`` (the phone service sends the key). These pin the keys the
PC drew before the move (the starter catalog, the GM's override)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import os
import subprocess
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import arsenal_icons  # noqa: E402
from arsenal_icons import ICON_CHOICES, ICON_KEYS, auto_icon, icon_for  # noqa: E402
from migrations import ARSENAL_STARTER_CATALOG  # noqa: E402

# (what qt_icons.icon_for gave for each starter item before the move)
STARTER = {
    "Ponto Localizador Global": "gps",
    "Ponto Eletrônico de Comunicação via Rádio": "radio",
    "Untraceable Notebook Balance Air": "laptop",
    "Máscara de Gás Facial": "mask",
    "Supressor de Energia Escura": "orb",
    "Câmera DSLR Rikochet Air": "camera",
    "Arma de Fogo de Pequeno Calibre": "pistol",
    "Arma Branca Leve": "blade",
    "Arma de Fogo de Médio Calibre": "pistol",
    "Arma Branca Mediana": "blade",
    "Arma de Fogo de Grosso Calibre": "pistol",
    "Arma Branca Pesada": "blade",
    "Proteção Corporal Leve": "armor",
    "Lanterna Tática": "flashlight",
    "Proteção Corporal Mediana": "armor",
    "Arma de Choque": "taser",
    "Proteção Corporal Pesada": "armor",
    "Granada de Sinestesia": "grenade",
}


class ArsenalIconTests(unittest.TestCase):
    def test_the_starter_catalog_keeps_its_icons(self):
        self.assertEqual({name for _c, _t, name, _d in ARSENAL_STARTER_CATALOG}, set(STARTER))
        for name, key in STARTER.items():
            self.assertEqual(icon_for({"name": name}), key, name)
            self.assertEqual(icon_for({"name": name, "icon": ""}), key, name)

    def test_the_gm_choice_wins_and_an_unknown_one_is_ignored(self):
        self.assertEqual(icon_for({"name": "Lanterna Tática", "icon": "grenade"}), "grenade")
        self.assertEqual(icon_for({"name": "Lanterna Tática", "icon": " Grenade "}), "grenade")
        self.assertEqual(icon_for({"name": "Lanterna Tática", "icon": "rocket"}), "flashlight")

    def test_no_keyword_means_kit(self):
        self.assertEqual(auto_icon("Badge"), "kit")
        self.assertEqual(icon_for({}), "kit")
        self.assertEqual(icon_for(None), "kit")

    def test_choices_and_keys(self):
        self.assertEqual(ICON_CHOICES[0], ("", "Auto (from name)"))
        self.assertEqual(ICON_KEYS, ("gps", "radio", "laptop", "mask", "orb", "camera", "pistol", "blade",
                                     "armor", "flashlight", "taser", "grenade", "kit"))

    def test_qt_icons_re_exports_the_same_rule_and_draws_every_key(self):
        import qt_icons
        self.assertIs(qt_icons.icon_for, icon_for)
        self.assertIs(qt_icons.auto_icon, auto_icon)
        self.assertIs(qt_icons.ICON_CHOICES, ICON_CHOICES)
        self.assertIs(qt_icons.ICON_KEYS, ICON_KEYS)
        self.assertEqual(set(qt_icons._DRAW), set(ICON_KEYS))

    def test_the_rule_needs_no_qt(self):
        code = "import sys, arsenal_icons; print('PySide6' in sys.modules)"
        out = subprocess.run([sys.executable, "-c", code], cwd=str(Path(arsenal_icons.__file__).parent),
                             capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "False")


if __name__ == "__main__":
    unittest.main()

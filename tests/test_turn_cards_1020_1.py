"""10.20.1: the TURN ORDER cards, and the REACT box saying when only NO
REACTION is left (a 2nd hit in the same round)."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from perk_checks_1013 import Env  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.qt_turnorder import TurnCard, TurnPulse  # noqa: E402

APP = QApplication.instance() or QApplication([])


class TurnCardTests(unittest.TestCase):
    def pin(self, **extra):
        pin = {"id": 1, "name": "Kai Storm", "kind": "PLAYER", "state": "HURT", "initiative": 17,
               "hp": 7, "max_hp": 20, "conditions": [{"name": "Veneno"}], "move_left": 4,
               "actions": {"standard": True, "extra": {"poder": 1}, "ran": False}}
        pin.update(extra)
        return pin

    def test_cards_paint_every_kind_of_pin(self):
        for extra, current in (({}, True), ({}, False), ({"state": "DEFEATED", "hp": 0}, False),
                               ({"hp": None, "max_hp": None, "actions": None}, True),
                               ({"awaiting_roll": True, "initiative": None, "name": ""}, False),
                               ({"conditions": [{"name": "x" * 200}], "name": "Y" * 120}, True)):
            card = TurnCard(self.pin(**extra), "#54f5a1", current=current, upcoming=not current)
            card.resize(card.sizeHint())
            image = card.grab()                       # paints it
            self.assertFalse(image.isNull())

    def test_only_the_one_acting_has_the_taller_card_and_the_pulse(self):
        now = TurnCard(self.pin(), current=True)
        later = TurnCard(self.pin(), current=False)
        self.assertGreater(now.height_hint(), later.height_hint())
        pulse = TurnPulse(None)
        pulse.track([now, later], flash=True)
        self.assertEqual(pulse.cards, [now])
        pulse._tick(0.5)
        self.assertAlmostEqual(now.glow, 1.0)
        self.assertEqual(later.glow, 0.0)
        pulse.track([later])
        self.assertEqual(pulse.cards, [])


class SpentReactionTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(["pod_multi"])
        self.fight = self.env.battle()

    def tearDown(self):
        self.env.close()

    def reactions(self):
        return self.fight.session_state(self.env.session, self.env.kai)["reactions"]

    def test_a_second_hit_in_the_round_only_offers_no_reaction(self):
        env, fight = self.env, self.fight
        fight.npc_attack(env.thug, env.kai_pin, "Garra", "1d20+3", "1d6", env.gm)
        fight.npc_attack(env.thug, env.kai_pin, "Garra", "1d20+3", "1d6", env.gm)
        first, second = self.reactions()[:2]
        self.assertEqual(first["spent"], "")
        self.assertEqual(second["spent"], "")
        fight.react(first["id"], "esquiva", env.kai)
        left = self.reactions()
        self.assertEqual(len(left), 1)
        self.assertIn("NO REACTION", left[0]["spent"])
        fight.react(left[0]["id"], "nenhuma", env.kai)          # still allowed
        self.assertEqual(self.reactions(), [])


if __name__ == "__main__":
    unittest.main()

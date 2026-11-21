"""10.20 (order.txt): a turn has 1 movement action, 1 standard action (an
attack, a perk "como ação", or CORRER: all the blocks again) and free
actions; the perks are balanced on it."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from perk_checks_1013 import Env  # noqa: E402

from app.perks import USE_SPECS  # noqa: E402


class TurnActionTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(["pod_multi", "cel", "neu_simultaneo", "bsh_supressao"])
        self.fight = self.env.battle()                     # Kai's turn (initiative 20), round 1

    def tearDown(self):
        self.env.close()

    def kai(self, viewer=None):
        state = self.fight.session_state(self.env.session, viewer or self.env.kai)
        return next(pin for pin in state["pins"] if pin["id"] == self.env.kai_pin)

    def test_one_attack_per_turn_and_the_gm_is_never_blocked(self):
        env, fight = self.env, self.fight
        self.assertEqual(self.kai()["actions"], {"standard": True, "extra": {}, "ran": False})
        fight.damage_roll(env.kai_pin, "soco", env.thug, env.kai)
        with self.assertRaisesRegex(ValueError, "already used the standard action"):
            fight.damage_roll(env.kai_pin, "pistola", env.thug, env.kai)
        fight.damage_roll(env.kai_pin, "pistola", env.thug, env.gm)            # the GM decides
        self.assertFalse(self.kai(env.gm)["actions"]["standard"])                # (still used: the GM was not charged twice)
        fight.next_turn(env.session, env.gm)                                   # Zed's turn
        self.assertIsNone(self.kai()["actions"])                               # not Kai's turn: no counter
        fight.next_turn(env.session, env.gm)                                   # Thug / Ally...
        while fight.session_state(env.session, env.gm)["session"]["turn_pin_id"] != env.kai_pin:
            fight.next_turn(env.session, env.gm)
        self.assertTrue(self.kai()["actions"]["standard"])                     # a new turn: back

    def test_correr_moves_all_the_blocks_again(self):
        env, fight = self.env, self.fight
        speed = self.kai()["move_left"]
        self.assertEqual(fight.dash(env.kai_pin, env.kai), 2 * speed)
        self.assertEqual(self.kai()["move_left"], 2 * speed)
        with self.assertRaisesRegex(ValueError, "already ran"):
            fight.dash(env.kai_pin, env.kai)
        with self.assertRaisesRegex(ValueError, "standard action"):
            fight.damage_roll(env.kai_pin, "soco", env.thug, env.kai)            # ran instead of acting
        fight.move_pin(env.kai_pin, 2 + speed + 1, 2, env.kai)                    # more than one move's worth
        self.assertEqual(self.kai()["grid_x"], 2 + speed + 1)

    def test_a_denied_attack_gives_the_action_back(self):
        env, fight = self.env, self.fight
        fight.damage_roll(env.kai_pin, "soco", env.thug, env.kai)
        request = fight.pending_requests(env.gm)[-1]
        fight.resolve_damage_request(request["id"], False, env.gm)
        self.assertTrue(self.kai()["actions"]["standard"])

    def test_extra_actions_from_the_perks(self):
        env, fight = self.env, self.fight
        fight.damage_roll(env.kai_pin, "soco", env.thug, env.kai)
        fight.request_perk(env.kai_pin, "pod_multi", "", env.kai)               # +1 for a power
        with self.assertRaisesRegex(ValueError, "standard action"):
            fight.damage_roll(env.kai_pin, "pistola", env.thug, env.kai)        # not a power
        fight.damage_roll(env.kai_pin, "raio", env.thug, env.kai)               # the power: fine
        fv = env.data()["forca_vontade_atual"]
        fight.request_perk(env.kai_pin, "neu_simultaneo", "", env.kai)          # +1 for a weapon, 2 FV
        self.assertEqual(env.data()["forca_vontade_atual"], fv - 2)
        with self.assertRaisesRegex(ValueError, "once per turn"):
            fight.request_perk(env.kai_pin, "neu_simultaneo", "", env.kai)
        fight.damage_roll(env.kai_pin, "pistola", env.thug, env.kai)

    def test_como_acao_perks_cost_it_free_ones_dont(self):
        env, fight = self.env, self.fight
        fight.adjust_hp(env.ally, -5, env.gm)
        fight.request_perk(env.kai_pin, "bsh_supressao", "", env.kai, target_pin_id=env.thug)   # free
        self.assertTrue(self.kai()["actions"]["standard"])
        fight.request_perk(env.kai_pin, "cel", "", env.kai, target_pin_id=env.ally, amount=1)   # costs it
        self.assertFalse(self.kai()["actions"]["standard"])
        with self.assertRaisesRegex(ValueError, "standard action"):
            fight.request_perk(env.kai_pin, "cel", "", env.kai, target_pin_id=env.ally, amount=1)
        fight.next_turn(env.session, env.gm)
        with self.assertRaisesRegex(ValueError, "own turn"):
            fight.request_perk(env.kai_pin, "cel", "", env.kai, target_pin_id=env.ally, amount=1)

    def test_the_perk_table(self):
        standard = {key for key, spec in USE_SPECS.items() if spec.get("acao") == "padrao"}
        self.assertEqual(standard, {"bio_tecidos", "cel", "cel_cicatrizacao", "cel_profunda", "cel_tecidual",
                                    "cel_orgaos", "cel_estrutural", "cel_atmosferica", "cel_biologica",
                                    "cel_patogenos"})
        self.assertEqual((USE_SPECS["pod_multi"]["extra"], USE_SPECS["neu_simultaneo"]["extra"]), ("poder", "arma"))


if __name__ == "__main__":
    unittest.main()

"""10.20.2 (order.txt): "as an admin i couldnt react for when the allies got
attacked" — the GM's own attack on an ALLY waits for the GM's reaction."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from perk_checks_1013 import Env  # noqa: E402


class GmReactsForAllies(unittest.TestCase):
    def setUp(self):
        self.env = Env(["pod_multi"])
        self.fight = self.env.battle()

    def tearDown(self):
        self.env.close()

    def waiting(self):
        return [request for request in self.fight.pending_requests(self.env.gm)
                if (request["payload"].get("reacao") or {}).get("estado") == "AGUARDANDO"]

    def test_an_enemy_hitting_an_ally_waits_for_the_gms_reaction(self):
        env, fight = self.env, self.fight
        before = env.hp(env.ally)
        result = fight.npc_attack(env.thug, env.ally, "Garra", "1", "5", env.gm)
        self.assertTrue(result["waiting"])
        self.assertEqual(env.hp(env.ally), before)                    # not hit yet
        request = self.waiting()[0]
        self.assertEqual(request["payload"]["reacao"]["quem"], "MESTRE")
        self.assertEqual(request["target_pin_id"], env.ally)
        fight.resolve_damage_request(request["id"], True, env.gm, reaction="ESQUIVA")
        self.assertEqual(self.waiting(), [])
        log = "\n".join(fight.session_state(env.session, env.gm)["session"]["log"])
        self.assertIn("ESQUIVA", log)
        self.assertEqual(env.hp(env.ally), before)                    # ACERTO 1: the dodge works

    def test_the_gm_can_also_react_from_the_react_call(self):
        env, fight = self.env, self.fight
        fight.npc_attack(env.thug, env.ally, "Garra", "1", "5", env.gm)
        request = self.waiting()[0]
        result = fight.react(request["id"], "nenhuma", env.gm)
        self.assertTrue(result["applied"])
        self.assertEqual(self.waiting(), [])

    def test_players_still_react_themselves_and_enemies_are_still_hit_at_once(self):
        env, fight = self.env, self.fight
        fight.npc_attack(env.thug, env.kai_pin, "Garra", "1", "5", env.gm)
        self.assertEqual(self.waiting()[0]["payload"]["reacao"]["quem"], "JOGADOR")
        before = env.hp(env.thug)
        fight.npc_attack(env.ally, env.thug, "Soco", "30", "4", env.gm)
        self.assertEqual(env.hp(env.thug), before - 4)
        self.assertEqual(len(self.waiting()), 1)                       # (only Kai's)


class GmUsesAnAllysReactionPerks(unittest.TestCase):
    """An ALLY played by the GM (a ficha on the GM's own account, with its research): the GM may use its
    Pele de Aço."""

    def test_pele_de_aco_for_an_ally(self):
        env = Env(["bsh_resistencia"])
        try:
            fight = env.battle()
            with env.db.connect() as con:                       # Kai's account is a GM's now
                con.execute("UPDATE users SET role='ADMIN' WHERE id=?", (env.kai,))
                con.execute("UPDATE battle_pins SET kind='ALLY', user_id=NULL WHERE id=?", (env.kai_pin,))
            fight.npc_attack(env.thug, env.kai_pin, "Garra", "30", "10", env.gm)
            request = next(item for item in fight.session_state(env.session, env.gm)["requests"]
                           if item["target_pin_id"] == env.kai_pin)
            self.assertEqual(request["payload"]["reacao"]["quem"], "MESTRE")
            self.assertIn("bsh_resistencia", [perk["key"] for perk in request["reaction_perks"]])
            before = env.hp(env.kai_pin)
            fight.resolve_damage_request(request["id"], True, env.gm, reaction="BLOQUEIO",
                                         perks=["bsh_resistencia"])
            self.assertLessEqual(before - env.hp(env.kai_pin), 5)        # halved (then the usual reductions)
            log = "\n".join(fight.session_state(env.session, env.gm)["session"]["log"])
            self.assertIn("Pele de Aço — no roll", log)
            again = fight.npc_attack(env.thug, env.kai_pin, "Garra", "30", "10", env.gm)
            self.assertFalse(again["waiting"])                           # already reacted this round: hit now
            with env.db.connect() as con:                                # (a new round)
                con.execute("UPDATE battle_pins SET reactions_used=0 WHERE id=?", (env.kai_pin,))
            again = fight.npc_attack(env.thug, env.kai_pin, "Garra", "30", "10", env.gm)
            self.assertTrue(again["waiting"])
            request = next(item for item in fight.session_state(env.session, env.gm)["requests"]
                           if item["target_pin_id"] == env.kai_pin)
            self.assertNotIn("bsh_resistencia", [perk["key"] for perk in request["reaction_perks"]])  # 1x
        finally:
            env.close()


if __name__ == "__main__":
    unittest.main()

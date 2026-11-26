"""10.6.0: player vision clears fog, area attacks (circle / cone) and the
END BATTLE report."""
import tempfile
import unittest
from pathlib import Path

from app.battle import BattleService, vision_cells
from app.targeting import Board, resolve, target_tiles
from app.database import LSHDatabase
from app.discord_webhooks import build_battle_payload
from app.fichas import SheetService, attack_text, clean_attack
from app.operations import OperationService

# These fixtures start operations on bare maps with no Mission Bank.
OperationService.require_mission = False


class _Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        value = self.values.pop(0)
        assert low <= value <= high, (value, low, high)
        return value


class AreaShapeTests(unittest.TestCase):
    def test_area_specs_are_cleaned(self):
        cone = clean_attack({"area": "cone", "raio": 4, "alcance": 9})
        self.assertEqual((cone["tipo"], cone["aoe"], cone["raio"]), ("CONE", "CONE", 4))
        aura = clean_attack({"area": "CIRCULO", "raio": 2})
        self.assertEqual((aura["tipo"], aura["alcance"], aura["raio"]), ("AREA", 0, 2))
        self.assertIn("círculo 1", attack_text({"alcance": 6, "area": "circulo", "raio": 1}))
        self.assertIsNone(clean_attack({"area": "triangle"}))

    def test_vision_is_round_and_walls_block_it(self):
        seen = vision_cells((5, 5), 12, 12, {})
        self.assertIn((8, 5), seen)
        self.assertIn((7, 7), seen)
        self.assertNotIn((8, 8), seen)              # a circle, not a square
        walled = vision_cells((5, 5), 12, 12, {"6,4": "WALL", "6,5": "WALL", "6,6": "WALL"})
        self.assertIn((6, 5), walled)               # you see the wall itself
        self.assertNotIn((7, 5), walled)            # not what is right behind it

    def test_circle_lands_in_range_and_cone_points_at_the_click(self):
        spec = {"alcance": 4, "area": "CIRCULO", "raio": 1}
        board = Board(10, 8, {})
        hit = resolve((0, 0), spec, (3, 0), board)["area"]
        self.assertEqual({(2, 0), (3, 0), (4, 0), (3, 1), (2, 1), (4, 1)} <= hit, True)
        self.assertIn("range", resolve((0, 0), spec, (7, 0), board)["error"])
        self.assertFalse(resolve((0, 0), spec, None, board)["ok"])
        cone = resolve((0, 4), {"area": "CONE", "raio": 3}, (5, 4), board)["area"]
        self.assertEqual(cone, {(1, 4), (1, 3), (1, 5), (2, 4), (2, 3), (2, 5),
                                (3, 4), (3, 3), (3, 5), (3, 2), (3, 6)})
        self.assertNotIn((0, 4), cone)              # not the attacker
        # Any tile around the pin gives the cone a direction.
        self.assertIn((0, 1), target_tiles((0, 4), {"area": "CONE", "raio": 3}, board)[0])


class AreaAndVisionBattleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "area.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.raiva = self.db.create_user("raiva", "Raiva", "secure-password-456", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.raiva, "566326788955832331", self.gm)
        self.sheets.import_fichas({
            "Raiva": {"dono": 566326788955832331, "principal": True,
                      "atributos": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
                      "vida": 60, "vida_atual": 60, "forca_vontade": 50, "forca_vontade_atual": 50,
                      "dados": {"custom": {
                          "explosao": {"expr": "1d6", "modo": "quantitativo",
                                       "ataque": {"alcance": 4, "area": "CIRCULO", "raio": 1}},
                          "sopro": {"expr": "1d6", "modo": "quantitativo", "ataque": {"area": "CONE", "raio": 3}},
                      }}},
        }, self.gm)
        self.sheet_id = self.sheets.list_sheets(self.gm)[0]["id"]
        self.operations = OperationService(self.db)
        self.operations.start_operation("Op", [self.raiva], self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def live(self, *dice):
        """Raiva (0,0) acts first; Thug (1,0), Brute (3,1), Far (9,7)."""
        self.battle = BattleService(self.db, rng=_Dice(12, *dice))
        self.session = self.battle.create_session("Docas", 10, 8, self.gm)
        pin = self.battle.add_pin(self.session, "PLAYER", "Raiva", self.gm, sheet_id=self.sheet_id, x=0, y=0)
        ids = [self.battle.add_pin(self.session, "ENEMY", name, self.gm, max_hp=10, preset_initiative=1, x=x, y=y)
               for name, x, y in (("Thug", 1, 0), ("Brute", 3, 1), ("Far", 9, 7))]
        self.battle.start_battle(self.session, self.gm)
        self.battle.roll_initiative_for_discord("566326788955832331")
        return pin, ids

    def hp(self, pin_id):
        state = self.battle.session_state(self.session, self.gm)
        return next(p for p in state["pins"] if p["id"] == pin_id)["hp"]

    def test_player_area_attack_sends_one_request_per_pin_hit(self):
        # One ACERTO for the attack; each one hit reacts, then its DANO is rolled.
        pin, (thug, brute, far) = self.live(10, 4, 3)
        roll = self.battle.damage_roll(pin, "explosao", None, self.raiva, aim=(2, 1))
        self.assertTrue(roll["pending"])
        self.assertEqual(sorted(roll["targets"]), ["Brute", "Thug"])   # not Raiva, not Far
        self.assertIsNone(roll["total"])
        requests = self.battle.session_state(self.session, self.gm)["requests"]
        self.assertEqual(sorted(r["target_name"] for r in requests), ["Brute", "Thug"])
        self.assertEqual({r["total"] for r in requests}, {0})           # nothing rolled before the reactions
        for request in sorted(requests, key=lambda r: r["target_name"] != "Thug"):
            self.battle.resolve_damage_request(request["id"], True, self.gm)
        self.assertEqual((self.hp(thug), self.hp(brute), self.hp(far)), (6, 7, 10))
        # 10.22: a shot at an empty tile is a miss that still needs the action (already spent here).
        with self.assertRaisesRegex(ValueError, "standard action"):
            self.battle.damage_roll(pin, "explosao", None, self.raiva, aim=(0, 4))

    def test_gm_cone_applies_at_once_and_the_report_counts_it(self):
        pin, (thug, brute, far) = self.live(10, 6, 10, 5)     # ACERTO, then DANO, each cone
        roll = self.battle.damage_roll(pin, "sopro", None, self.gm, aim=(5, 0))
        self.assertFalse(roll["pending"])
        self.assertEqual(sorted(roll["targets"]), ["Brute", "Thug"])
        self.assertEqual(self.hp(thug), 4)
        self.battle.damage_roll(pin, "sopro", None, self.gm, aim=(5, 0))   # 5 more: Thug down
        self.battle.end_battle(self.session, self.gm)
        end = next(e for e in self.battle.claim_events(self.gm, limit=50) if e["kind"] == "END")
        report = end["payload"]["report"]
        self.assertEqual(report["damage"], [{"name": "Raiva", "total": 22}])  # (6 + 5) x 2 pins
        self.assertEqual(report["down"], ["Thug", "Brute"])
        text = build_battle_payload(end)["embeds"][0]["description"]
        self.assertIn("Raiva** — 22", text)
        self.assertIn("💀 Thug", text)

    def test_fog_clears_around_player_pins(self):
        pin, (thug, brute, far) = self.live()
        self.battle.set_fog(self.session, self.gm, on=True)
        seen = [p["name"] for p in self.battle.session_state(self.session, self.raiva)["pins"]]
        self.assertEqual(sorted(seen), ["Brute", "Raiva", "Thug"])       # Far is in the fog
        state = self.battle.session_state(self.session, self.gm)
        self.assertIn("3,0", state["session"]["fog"]["revealed"])
        self.assertNotIn("9,7", state["session"]["fog"]["revealed"])
        self.battle.move_pin(pin, 3, 2, self.raiva)
        revealed = self.battle.session_state(self.session, self.gm)["session"]["fog"]["revealed"]
        self.assertIn("6,2", revealed)                                    # new cells around the move
        self.assertIn("0,0", revealed)                                    # what was seen stays seen


if __name__ == "__main__":
    unittest.main()

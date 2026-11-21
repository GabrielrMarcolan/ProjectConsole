"""10.5.0: attack ranges on custom dice, GM approval of damage, movement
budget from the ficha, and GM-made conditions (damage per turn, saves)."""
import tempfile
import unittest
from pathlib import Path

from app.battle import BattleService, clean_condition_config, condition_summary
from app.targeting import Board, target_tiles
from app.database import LSHDatabase
from app.fichas import SheetService, clean_attack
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


class AttackShapeTests(unittest.TestCase):
    def test_no_attack_means_no_range_limit(self):
        self.assertIsNone(clean_attack(None))
        self.assertIsNone(clean_attack({"alcance": 0}))

    def test_straight_attacks_need_line_of_sight(self):
        board = Board(6, 6, {"2,0": "WALL"})
        valid, blocked = target_tiles((0, 0), {"alcance": 4}, board)
        self.assertIn((1, 0), valid)
        self.assertIn((2, 0), blocked)       # the wall
        self.assertIn((3, 0), blocked)       # behind it
        self.assertIn((2, 1), valid)         # any direction now, not just 8 lines
        self.assertNotIn((0, 5), valid)      # past the range

    def test_old_curving_attacks_become_lobbed(self):
        board = Board(12, 8, {"4,1": "WALL", "4,2": "WALL", "4,3": "WALL"})
        lobbed, _ = target_tiles((3, 2), {"alcance": 6, "curva": True, "lateral": 2}, board)
        straight, _ = target_tiles((3, 2), {"alcance": 6}, board)
        self.assertIn((6, 2), lobbed)
        self.assertNotIn((6, 2), straight)


class ConditionConfigTests(unittest.TestCase):
    def test_config_is_validated_and_summarised(self):
        config = clean_condition_config({"efeito": "dano", "fixo": 2, "dados": "1d4", "turnos": 3,
                                         "save": {"dados": "VIGOR", "cd": 12, "auto": True}})
        self.assertEqual(config["save"], {"dados": "vigor", "cd": 12, "auto": True})
        self.assertEqual(condition_summary(config, 3), "1d4+2 dano/turno · 3 turno(s) · save VIGOR ≥ 12 (auto)")
        with self.assertRaises(ValueError):
            clean_condition_config({"efeito": "DANO", "dados": "lots"})
        self.assertEqual(clean_condition_config({"efeito": "DANO"})["efeito"], "NENHUM")  # nothing to deal
        self.assertIn("até passar no save", condition_summary(clean_condition_config({"save": {"cd": 10}})))


class BattleRulesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "rules.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.raiva = self.db.create_user("raiva", "Raiva", "secure-password-456", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.raiva, "566326788955832331", self.gm)
        self.sheets.import_fichas({
            "Raiva": {"dono": 566326788955832331, "principal": True,
                      "atributos": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
                      "vida": 60, "vida_atual": 38, "forca_vontade": 50, "forca_vontade_atual": 50,
                      "dados": {"custom": {
                          "faca": {"expr": "1d4", "modo": "quantitativo", "ataque": {"alcance": 1}},
                          "fogo": {"expr": "2d3", "modo": "quantitativo"},
                      }}},
        }, self.gm)
        self.sheet_id = self.sheets.list_sheets(self.gm)[0]["id"]
        self.operations = OperationService(self.db)
        self.operations.start_operation("Op", [self.raiva], self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def live(self, *dice):
        """Raiva at (0,0) acts first (initiative 12), Thug at (1,0)."""
        self.battle = BattleService(self.db, rng=_Dice(12, *dice))
        self.battle._spend_action = lambda *_args, **_kwargs: None   # (10.20's 1 attack per turn: its own tests)
        self.session = self.battle.create_session("Docas", 10, 8, self.gm)
        pin = self.battle.add_pin(self.session, "PLAYER", "Raiva", self.gm, sheet_id=self.sheet_id)
        enemy = self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, max_hp=20, preset_initiative=1)
        self.battle.start_battle(self.session, self.gm)
        self.battle.roll_initiative_for_discord("566326788955832331")
        return pin, enemy

    def pin(self, pin_id, viewer=None):
        state = self.battle.session_state(self.session, viewer or self.gm)
        return next(p for p in state["pins"] if p["id"] == pin_id)

    def test_attack_range_is_checked_for_players(self):
        pin, enemy = self.live(10, 3)                      # ACERTO now; the DANO after the reaction
        faca = self.pin(pin, self.raiva)["attacks"]["faca"]
        self.assertEqual((faca["tipo"], faca["alcance"]), ("PROJETIL", 1))
        roll = self.battle.damage_roll(pin, "faca", enemy, self.raiva)     # adjacent: in range
        self.assertTrue(roll["pending"])
        self.battle.move_pin(enemy, 5, 5, self.gm)
        with self.assertRaisesRegex(ValueError, "(?i)out of range"):
            self.battle.damage_roll(pin, "faca", enemy, self.raiva)
        far = self.battle.damage_roll(pin, "fogo", enemy, self.raiva)      # no ataque field: any range
        self.assertEqual((far["pending"], far["acerto"], far["total"]), (True, 3, None))

    def test_gm_denies_or_changes_the_damage(self):
        pin, enemy = self.live(10, 12)                     # two ACERTOs; no DANO rolled yet
        first = self.battle.damage_roll(pin, "faca", enemy, self.raiva)
        second = self.battle.damage_roll(pin, "faca", enemy, self.raiva)
        self.assertIsNone(self.battle.resolve_damage_request(first["request_id"], False, self.gm))
        self.battle.resolve_damage_request(second["request_id"], True, self.gm, amount=7)
        self.assertEqual(self.pin(enemy)["hp"], 13)
        log = " ".join(self.battle.session_state(self.session, self.gm)["session"]["log"])
        self.assertIn("GM denied Raiva's faca on Thug", log)
        self.assertIn("7 damage (set by the GM)", log)          # typed: nothing was rolled
        self.assertEqual(self.battle.session_state(self.session, self.gm)["requests"], [])

    def test_gm_damage_applies_at_once_and_end_battle_drops_pending(self):
        pin, enemy = self.live(10, 2, 10, 1)               # the GM's hit rolls its ACERTO first too
        self.assertEqual(self.battle.damage_roll(pin, "faca", enemy, self.gm)["state"], "HURT")
        self.assertEqual(self.pin(enemy)["hp"], 18)
        self.battle.damage_roll(pin, "faca", enemy, self.raiva)
        self.battle.end_battle(self.session, self.gm)
        self.assertEqual(self.battle.session_state(self.session, self.gm)["requests"], [])
        self.assertEqual(self.battle.pending_requests(self.gm), [])

    def test_movement_comes_from_the_ficha(self):
        with self.assertRaisesRegex(PermissionError, "only the GM"):          # 3 + (5 + 2) // 2 = 6
            self.sheets.update_sheet(self.sheet_id, self.raiva, movement=3)
        self.sheets.update_sheet(self.sheet_id, self.gm, movement=3)        # bonus -3
        pin, _enemy = self.live()
        self.assertEqual((self.pin(pin)["move_speed"], self.pin(pin)["move_left"]), (3, 3))
        self.battle.move_pin(pin, 0, 2, self.raiva)
        self.assertEqual(self.pin(pin, self.raiva)["move_left"], 1)
        with self.assertRaisesRegex(ValueError, "1 of 3 blocks"):
            self.battle.move_pin(pin, 0, 4, self.raiva)
        self.battle.set_move_speed(pin, 4, self.gm)                        # GM: stored in the ficha
        data = self.sheets.get_sheet(self.sheet_id, self.gm)["data"]
        self.assertEqual((data["movimento"], data["movimento_bonus"]), (4, -2))
        with self.assertRaises(ValueError):
            self.sheets.update_sheet(self.sheet_id, self.gm, movement=99)

    def test_custom_condition_deals_damage_and_ends_on_a_save(self):
        # dice after initiative: auto save 5 (fail), damage 1d4 = 3, manual save 18 (pass)
        pin, _enemy = self.live(5, 3, 18)
        self.battle.save_condition_type(
            "Sangrando", {"efeito": "DANO", "fixo": 1, "dados": "1d4", "turnos": 3,
                          "save": {"dados": "1d20", "cd": 15, "auto": True}}, self.gm)
        with self.assertRaisesRegex(ValueError, "already"):
            self.battle.save_condition_type("SANGRANDO", {}, self.gm)
        with self.assertRaises(PermissionError):
            self.battle.save_condition_type("X", {}, self.raiva)
        self.battle.add_condition(pin, "sangrando", 3, self.gm)
        self.battle.next_turn(self.session, self.gm)    # Raiva's turn ends: auto save 5 fails, 3 -> 2
        entry = self.pin(pin)["conditions"][0]
        self.assertEqual((entry["name"], entry["rounds"]), ("SANGRANDO", 2))
        self.battle.next_turn(self.session, self.gm)    # Raiva's turn starts: 1 + 3 damage
        self.assertEqual(self.pin(pin)["hp"], 34)
        self.assertTrue(self.battle.roll_save(pin, "SANGRANDO", self.raiva))   # 18 >= 15
        self.assertEqual(self.pin(pin)["conditions"], [])
        kinds = [event["kind"] for event in self.battle.claim_events(self.gm)]
        self.assertIn("CONDITION_TICK", kinds)
        self.assertEqual(kinds.count("SAVE"), 2)

    def test_condition_until_saved_and_one_save_per_round(self):
        pin, enemy = self.live(2, 15)
        self.battle.save_condition_type("PRESO", {"save": {"dados": "1d20", "cd": 10}}, self.gm)
        self.battle.add_condition(pin, "PRESO", None, self.gm)
        self.assertFalse(self.battle.roll_save(pin, "PRESO", self.raiva))      # 2 < 10
        with self.assertRaisesRegex(ValueError, "already"):
            self.battle.roll_save(pin, "PRESO", self.raiva)
        self.battle.next_turn(self.session, self.gm)                           # no auto save: stays
        with self.assertRaisesRegex(PermissionError, "your turn"):
            self.battle.roll_save(pin, "PRESO", self.raiva)
        self.assertEqual([c["name"] for c in self.pin(pin)["conditions"]], ["PRESO"])
        self.assertTrue(self.battle.roll_save(pin, "PRESO", self.gm))          # the GM may, any time: 15
        self.assertEqual(self.pin(pin)["conditions"], [])
        del enemy


if __name__ == "__main__":
    unittest.main()

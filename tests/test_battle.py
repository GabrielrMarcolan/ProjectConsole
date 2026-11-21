import json
import tempfile
import unittest
from pathlib import Path

from app.battle import (
    BattleService, clean_conditions, initiative_order, pin_state, players_view, reachable_cells,
)
from app.database import LSHDatabase
from app.fichas import SheetService
from app.operations import OperationService

# These fixtures start operations on bare maps with no Mission Bank.
OperationService.require_mission = False


class _Dice:
    """Deterministic dice: returns the queued values in order."""

    def __init__(self, *values):
        self.values = list(values)
        self.rolled = []

    def randint(self, low, high):
        value = self.values.pop(0)
        assert low <= value <= high
        self.rolled.append(value)
        return value


class BattleServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "battle.sqlite3")
        self.gm = self.db.create_user("gm", "Game Master", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.vex = self.db.create_user("vex", "Vex", "secure-password-456", rank="AGENTE")
        self.rook = self.db.create_user("rook", "Rook", "secure-password-789", rank="AGENTE")
        self.dice = _Dice(17, 4, 11, 9, 20, 20, 20)
        self.battle = BattleService(self.db, rng=self.dice)
        self.operations = OperationService(self.db)
        self.session = self.battle.create_session("Warehouse", 12, 8, self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def open_operation(self, attendees=None):
        # Operations need at least one player; the GM never counts as one here.
        return self.operations.start_operation("Night raid", list(attendees or [self.vex]), self.gm)

    def test_states_follow_hp(self):
        self.assertEqual(pin_state(10, 10), "INTACT")
        self.assertEqual(pin_state(4, 10), "HURT")
        self.assertEqual(pin_state(0, 10), "DEFEATED")
        self.assertEqual(pin_state(-3, 10), "DEFEATED")

    def test_only_gm_can_create_and_edit(self):
        with self.assertRaises(PermissionError):
            self.battle.create_session("Nope", 8, 8, self.vex)
        with self.assertRaises(PermissionError):
            self.battle.add_pin(self.session, "ENEMY", "Thug", self.vex)
        pin = self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, max_hp=12)
        with self.assertRaises(PermissionError):
            self.battle.adjust_hp(pin, -5, self.vex)
        with self.assertRaises(PermissionError):
            self.battle.start_battle(self.session, self.vex)

    def test_battle_needs_an_open_operation(self):
        self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm)
        with self.assertRaisesRegex(ValueError, "operation"):
            self.battle.start_battle(self.session, self.gm)

    def test_players_only_see_live_battles_of_their_operation(self):
        self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, preset_initiative=3)
        with self.assertRaises(PermissionError):  # setup: GM only
            self.battle.session_state(self.session, self.vex)
        self.open_operation([self.vex])
        self.assertIsNone(self.battle.live_battle_for(self.vex))
        self.battle.start_battle(self.session, self.gm)
        self.assertEqual(self.battle.live_battle_for(self.vex)["id"], self.session)
        self.assertIsNone(self.battle.live_battle_for(self.rook))  # not in the operation
        with self.assertRaises(PermissionError):
            self.battle.session_state(self.session, self.rook)
        self.assertEqual(self.operations.activity_snapshot(self.vex)["live_battle"]["id"], self.session)
        notes = self.operations.notifications(self.vex)
        self.assertTrue(any("BATTLE STARTED" in row["title"] for row in notes))
        self.operations.close_operation(self.gm)  # closing ends the battle
        self.assertIsNone(self.battle.live_battle_for(self.vex))
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["status"], "SETUP")

    def test_players_never_see_enemy_hp_or_hidden_pins(self):
        self.open_operation([self.vex])
        enemy = self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, max_hp=12, preset_initiative=15)
        self.battle.add_pin(self.session, "ENEMY", "Sniper", self.gm, max_hp=8, hidden=True)
        self.battle.add_pin(self.session, "PLAYER", "Vex", self.gm, max_hp=20, user_id=self.vex)
        self.battle.adjust_hp(enemy, -5, self.gm)
        self.battle.start_battle(self.session, self.gm)
        player_view = self.battle.session_state(self.session, self.vex)
        names = {pin["name"]: pin for pin in player_view["pins"]}
        self.assertNotIn("Sniper", names)
        self.assertEqual(names["Thug"]["state"], "HURT")
        self.assertNotIn("hp", names["Thug"])
        self.assertNotIn("max_hp", names["Thug"])
        self.assertNotIn("preset_initiative", names["Thug"])
        self.assertEqual(names["Vex"]["hp"], 20)
        self.assertTrue(names["Vex"]["own"])
        gm_view = self.battle.session_state(self.session, self.gm)
        gm_names = {pin["name"]: pin for pin in gm_view["pins"]}
        self.assertEqual(gm_names["Thug"]["hp"], 7)
        self.assertIn("Sniper", gm_names)

    def test_linked_players_roll_their_own_initiative(self):
        self.open_operation([self.vex])
        thug = self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, preset_initiative=15)
        goblin = self.battle.add_pin(self.session, "ENEMY", "Goblin", self.gm)
        vex = self.battle.add_pin(self.session, "PLAYER", "Vex", self.gm, user_id=self.vex)
        ally = self.battle.add_pin(self.session, "ALLY", "Medic", self.gm)
        self.assertIsNone(self.battle.start_battle(self.session, self.gm))
        # Thug used its preset; Goblin and Medic rolled 17 and 4; Vex waits.
        self.assertEqual(self.dice.rolled, [17, 4])
        state = self.battle.session_state(self.session, self.vex)
        self.assertEqual(state["session"]["phase"], "ROLLING")
        self.assertTrue(next(p for p in state["pins"] if p["id"] == vex)["awaiting_roll"])
        with self.assertRaises(PermissionError):
            self.battle.roll_initiative(vex, self.rook)
        with self.assertRaises(ValueError):
            self.battle.next_turn(self.session, self.gm)
        self.assertEqual(self.battle.roll_initiative(vex, self.vex), 11)
        with self.assertRaisesRegex(ValueError, "already rolled"):
            self.battle.roll_initiative(vex, self.vex)
        state = self.battle.session_state(self.session, self.gm)
        self.assertEqual(state["order"], [goblin, thug, vex, ally])
        self.assertEqual(state["session"]["turn_pin_id"], goblin)
        self.assertEqual(state["session"]["battle_round"], 1)
        self.assertIn("Thug acts at 15", " ".join(state["session"]["log"]))

    def test_initiative_rolls_hold_the_battle_on_postgresql(self):
        # The last two players rolling at the same moment each saw the other
        # still waiting: nobody started round 1. Rolls now lock the battle row
        # (PostgreSQL) before reading who is still waiting.
        statements = []

        class _Recording:
            def __init__(self, con):
                self.con = con

            def execute(self, sql, params=()):
                statements.append(sql)
                return self.con.execute(sql.replace(" FOR UPDATE", ""), params)

            def __getattr__(self, name):
                return getattr(self.con, name)

        real = self.db

        class _Postgres:
            is_postgres = True

            def connect(self):
                statements.append("-- connect")
                outer = real.connect()

                class _Context:
                    def __enter__(self):
                        return _Recording(outer.__enter__())

                    def __exit__(self, *exc):
                        return outer.__exit__(*exc)
                return _Context()

        self.open_operation([self.vex])
        vex = self.battle.add_pin(self.session, "PLAYER", "Vex", self.gm, user_id=self.vex)
        self.battle.add_pin(self.session, "PLAYER", "Rook", self.gm, user_id=self.rook)
        self.battle.start_battle(self.session, self.gm)
        locked = BattleService(_Postgres(), rng=_Dice(12, 7))
        locked.roll_initiative(vex, self.vex)
        lock = "SELECT id FROM battle_sessions WHERE id=? FOR UPDATE"
        self.assertIn(lock, statements)
        reads_after_lock = statements[statements.index(lock) + 1:]
        self.assertTrue(any("FROM battle_pins" in sql for sql in reads_after_lock))   # re-read under the lock
        statements.clear()
        locked.roll_missing(self.session, self.gm)
        self.assertEqual(statements.count(lock), 1)
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["battle_round"], 1)
        # HP is read and written back under the same lock, in one transaction
        # (an enemy's hit and the player's own change at once kept only one).
        statements.clear()
        before = next(p for p in self.battle.session_state(self.session, self.gm)["pins"] if p["id"] == vex)["hp"]
        locked.adjust_hp(vex, -3, self.gm)
        self.assertEqual(statements.count(lock), 1)
        after = next(p for p in self.battle.session_state(self.session, self.gm)["pins"] if p["id"] == vex)["hp"]
        self.assertEqual(after, before - 3)
        # Conditions too: read, change and write in ONE transaction under the
        # lock (ADD read in one and wrote in another, so a NEXT TURN tick
        # in between was lost).
        statements.clear()
        locked.add_condition(vex, "ATORDOADO", 2, self.gm)
        self.assertEqual(statements.count("-- connect"), 1)
        self.assertLess(statements.index(lock), next(i for i, sql in enumerate(statements)
                                                     if sql.startswith("UPDATE battle_pins SET conditions_json")))
        statements.clear()
        locked.remove_condition(vex, "ATORDOADO", self.gm)
        self.assertEqual(statements.count("-- connect"), 1)

    def test_gm_can_roll_for_missing_players(self):
        self.open_operation([self.vex])
        self.battle.add_pin(self.session, "PLAYER", "Vex", self.gm, user_id=self.vex)
        self.battle.add_pin(self.session, "PLAYER", "Rook", self.gm, user_id=self.rook)
        self.battle.start_battle(self.session, self.gm)
        self.battle.roll_missing(self.session, self.gm)
        state = self.battle.session_state(self.session, self.gm)
        self.assertEqual(state["session"]["phase"], "BATTLE")
        self.assertEqual(len(state["order"]), 2)

    def test_hp_never_goes_below_zero(self):
        thug = self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, max_hp=20)
        self.battle.update_pin(thug, self.gm, hp=-12)                 # the GM's HP box allowed -999
        self.battle.adjust_hp(thug, -50, self.gm)
        pin = next(p for p in self.battle.session_state(self.session, self.gm)["pins"] if p["id"] == thug)
        self.assertEqual((pin["hp"], pin["state"]), (0, "DEFEATED"))

    def test_turns_skip_defeated_and_advance_rounds(self):
        self.open_operation()
        dice = _Dice(10, 12)
        battle = BattleService(self.db, rng=dice)
        a = battle.add_pin(self.session, "PLAYER", "Vex", self.gm)  # unlinked: rolls now
        b = battle.add_pin(self.session, "ENEMY", "Thug", self.gm, preset_initiative=5)
        c = battle.add_pin(self.session, "ALLY", "Medic", self.gm)
        self.assertEqual(battle.start_battle(self.session, self.gm), c)  # 12, 10, 5
        battle.update_pin(a, self.gm, hp=0)
        self.assertEqual(battle.next_turn(self.session, self.gm), b)  # Vex is defeated
        self.assertEqual(battle.next_turn(self.session, self.gm), c)
        state = battle.session_state(self.session, self.gm)
        self.assertEqual(state["session"]["battle_round"], 2)
        self.assertIn("Vex is DEFEATED", " ".join(state["session"]["log"]))

    def test_conditions_count_down_each_round(self):
        self.open_operation()
        battle = BattleService(self.db, rng=_Dice(10, 5))
        a = battle.add_pin(self.session, "ALLY", "Medic", self.gm)
        battle.add_pin(self.session, "ENEMY", "Thug", self.gm)
        battle.add_condition(a, "atordoado", 1, self.gm)
        battle.add_condition(a, "Protegido", None, self.gm)
        battle.start_battle(self.session, self.gm)
        battle.next_turn(self.session, self.gm)
        battle.next_turn(self.session, self.gm)  # round 2: ATORDOADO expires
        pin = next(p for p in battle.session_state(self.session, self.gm)["pins"] if p["id"] == a)
        self.assertEqual([(c["name"], c["rounds"]) for c in pin["conditions"]], [("PROTEGIDO", None)])
        self.assertIn("ATORDOADO ended", " ".join(battle.session_state(self.session, self.gm)["session"]["log"]))
        self.assertEqual(clean_conditions(["x", {"name": " ", "rounds": 2}]), [{"name": "X", "rounds": None}])

    def test_players_move_only_their_own_pin_and_not_into_walls(self):
        self.open_operation([self.vex, self.rook])
        vex = self.battle.add_pin(self.session, "PLAYER", "Vex", self.gm, user_id=self.vex)
        rook = self.battle.add_pin(self.session, "PLAYER", "Rook", self.gm, user_id=self.rook)
        with self.assertRaises(PermissionError):  # not live yet
            self.battle.move_pin(vex, 3, 3, self.vex)
        self.battle.start_battle(self.session, self.gm)
        self.battle.move_pin(vex, 3, 3, self.vex)
        with self.assertRaises(PermissionError):
            self.battle.move_pin(rook, 4, 4, self.vex)
        self.battle.set_tile(self.session, 5, 5, "WALL", self.gm)
        with self.assertRaises(ValueError):
            self.battle.move_pin(vex, 5, 5, self.vex)
        with self.assertRaises(ValueError):
            self.battle.move_pin(vex, 99, 0, self.vex)

    def test_version_changes_on_every_edit(self):
        before = self.battle.session_version(self.session)
        self.battle.set_tile(self.session, 1, 1, "COVER", self.gm)
        self.assertNotEqual(self.battle.session_version(self.session), before)
        self.assertEqual(
            self.battle.session_state(self.session, self.gm)["session"]["tiles"], {"1,1": "COVER"}
        )

    def test_resize_pulls_pins_back_onto_the_board(self):
        pin = self.battle.add_pin(self.session, "ALLY", "Medic", self.gm, x=11, y=7)
        self.battle.resize_session(self.session, 6, 5, self.gm)
        state = self.battle.session_state(self.session, self.gm)
        moved = next(p for p in state["pins"] if p["id"] == pin)
        self.assertEqual((moved["grid_x"], moved["grid_y"]), (5, 4))

    def test_resize_never_stacks_pins_or_puts_them_on_walls(self):
        # Shrinking clamped every pin to the edge: two pins past it (or one
        # next to a pin already on the edge) ended up on the same cell.
        edge = self.battle.add_pin(self.session, "ALLY", "Edge", self.gm, x=3, y=2)
        far = [self.battle.add_pin(self.session, "ENEMY", f"Far{i}", self.gm, x=8 + i, y=2) for i in range(3)]
        self.battle.set_tile(self.session, 3, 1, "WALL", self.gm)
        self.battle.resize_session(self.session, 4, 4, self.gm)
        pins = {p["id"]: (p["grid_x"], p["grid_y"]) for p in self.battle.session_state(self.session, self.gm)["pins"]}
        self.assertEqual(pins[edge], (3, 2))                       # already inside: stays
        cells = [pins[pin] for pin in far]
        self.assertEqual(len(set(cells) | {(3, 2)}), 4)           # nobody shares a cell
        self.assertNotIn((3, 1), cells)                            # nor stands on the wall
        self.assertTrue(all(0 <= x < 4 and 0 <= y < 4 for x, y in cells))
        self.assertIn((3, 3), cells)                               # the nearest free cells

    def test_initiative_tie_breaks_players_first(self):
        pins = [
            {"id": 1, "kind": "ENEMY", "initiative": 10, "roll": 10},
            {"id": 2, "kind": "PLAYER", "initiative": 10, "roll": 10},
            {"id": 3, "kind": "ALLY", "initiative": 10, "roll": 10},
        ]
        self.assertEqual([p["id"] for p in initiative_order(pins)], [2, 3, 1])

    def test_background_is_stored_and_versioned(self):
        before = self.battle.session_version(self.session)
        self.battle.set_background(self.session, "aGVsbG8=", self.gm, opacity=40)
        self.assertNotEqual(self.battle.session_version(self.session), before)
        self.assertEqual(self.battle.background(self.session, self.gm)["opacity"], 40)
        self.battle.set_background(self.session, "", self.gm)
        self.assertIsNone(self.battle.background(self.session, self.gm))


class FichaBattleIntegrationTests(unittest.TestCase):
    """Discord fichas: shared HP, rolls, Discord initiative and the event queue."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "fichas.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.raiva = self.db.create_user("raiva", "Raiva", "secure-password-456", rank="AGENTE")
        self.sheets = SheetService(self.db, rng=_Dice(3, 15, 9, 1, 2))
        self.sheets.set_discord_id(self.raiva, "566326788955832331", self.gm)
        self.sheets.import_fichas({
            "Raiva": {"dono": 566326788955832331, "principal": True,
                      "atributos": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
                      "vida": 60, "vida_atual": 38, "forca_vontade": 50, "forca_vontade_atual": 50,
                      "movimento_bonus": -1,   # 3 + (5 + 2) // 2 - 1 = 5 blocks
                      "dados": {"custom": {"fogo": {"expr": "2d3", "modo": "quantitativo"}}}},
            "Npc": {"dono": None, "atributos": {"vigor": 0, "tecnica": 0, "mente": 0, "nucleo": 0}},
        }, self.gm)
        self.sheet_id = next(s["id"] for s in self.sheets.list_sheets(self.gm) if s["name"] == "Raiva")
        self.battle = BattleService(self.db, rng=_Dice(12, 3, 2))
        self.operations = OperationService(self.db)
        self.session = self.battle.create_session("Docas", 10, 8, self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def test_players_only_see_their_own_fichas(self):
        self.assertEqual([s["name"] for s in self.sheets.list_sheets(self.raiva)], ["Raiva"])
        self.assertEqual(len(self.sheets.list_sheets(self.gm)), 2)
        npc = next(s["id"] for s in self.sheets.list_sheets(self.gm) if s["name"] == "Npc")
        with self.assertRaises(PermissionError):
            self.sheets.get_sheet(npc, self.raiva)

    def test_rules_match_the_bot(self):
        self.sheets.update_sheet(self.sheet_id, self.raiva, attributes={"vigor": 2})
        data = self.sheets.get_sheet(self.sheet_id, self.raiva)["data"]
        self.assertEqual((data["vida"], data["vida_atual"]), (30, 38))  # 10 + 10*2; current kept (sobrevida)
        self.assertEqual(data["dados"]["vigor"]["expr"], "3d20")
        with self.assertRaisesRegex(ValueError, "At most 3 points in one power"):
            self.sheets.update_sheet(self.sheet_id, self.raiva, powers={"emissor": 4, "acumulador": 2})
        with self.assertRaisesRegex(ValueError, "Only 5 pontos de poder"):
            self.sheets.update_sheet(self.sheet_id, self.raiva, powers={"emissor": 3, "acumulador": 3})
        with self.assertRaises(ValueError):
            self.sheets.update_sheet(self.sheet_id, self.raiva, equipment={"apetrechos": ["a", "b", "c"]})
        roll = self.sheets.roll(self.sheet_id, "vigor", self.raiva)  # 3d20 qualitativo: best of 3, 15, 9
        self.assertEqual(roll["total"], 15)
        self.assertEqual(self.sheets.adjust_stats(self.sheet_id, self.raiva, vida=-99), (0, 50))

    def test_battle_hp_is_the_ficha_vida_both_ways(self):
        self.operations.start_operation("Op", [self.raiva], self.gm)
        pin = self.battle.add_pin(self.session, "PLAYER", "Raiva", self.gm, sheet_id=self.sheet_id)
        enemy = self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, preset_initiative=1)
        before = self.battle.session_version(self.session)
        self.battle.adjust_hp(pin, -8, self.gm)  # app damage -> ficha
        self.assertEqual(self.sheets.get_sheet(self.sheet_id, self.raiva)["data"]["vida_atual"], 30)
        self.sheets.adjust_stats(self.sheet_id, self.raiva, vida=5)  # "Discord" heal -> board
        self.assertNotEqual(self.battle.session_version(self.session), before)
        self.battle.start_battle(self.session, self.gm)
        mine = next(p for p in self.battle.session_state(self.session, self.raiva)["pins"] if p["id"] == pin)
        self.assertEqual((mine["hp"], mine["max_hp"], mine["fv"]), (35, 60, 50))
        self.assertTrue(mine["own"] and mine["awaiting_roll"])
        self.assertEqual(self.battle.roll_initiative_for_discord("566326788955832331"), 12)
        with self.assertRaises(ValueError):
            self.battle.roll_initiative_for_discord("566326788955832331")
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["turn_pin_id"], pin)
        roll = self.battle.roll_for_pin(pin, "fogo", self.raiva)  # 2d3 quantitativo
        self.assertEqual(roll["total"], 5)
        self.assertTrue(self.battle.log_discord_roll("566326788955832331", "Raiva rolou VIGOR: 18"))
        events = self.battle.claim_events(self.gm)
        kinds = [event["kind"] for event in events]
        self.assertEqual(kinds[:4], ["START", "INITIATIVE", "ORDER", "TURN"])
        self.assertIn("ROLL", kinds)
        turn = next(event for event in events if event["kind"] == "TURN")
        self.assertEqual(turn["payload"]["mention"], "566326788955832331")
        self.assertNotIn("hp", json.dumps([e["payload"] for e in events]))  # never leaks HP
        self.assertEqual(self.battle.claim_events(self.gm), [])  # posted exactly once
        with self.assertRaises(PermissionError):
            self.battle.claim_events(self.raiva)
        self.assertIn("Thug", [p["name"] for p in self.battle.session_state(self.session, self.raiva)["pins"]])
        del enemy

    def test_discord_link_is_unique_and_validated(self):
        with self.assertRaises(ValueError):
            self.sheets.set_discord_id(self.gm, "566326788955832331", self.gm)
        with self.assertRaises(ValueError):
            self.sheets.set_discord_id(self.gm, "not-a-number", self.gm)
        with self.assertRaises(PermissionError):
            self.sheets.set_discord_id(self.gm, "1", self.raiva)
        added, updated, skipped = self.sheets.import_fichas({"Raiva": {"dono": 1}}, self.gm)
        self.assertEqual((added, updated, skipped), (0, 0, 1))
        exported = self.sheets.export_fichas(self.gm)
        self.assertEqual(exported["Raiva"]["vida"], 60)


class BattleUpgradeTests(FichaBattleIntegrationTests):
    """10.4.0: player VIDA/FV, damage from custom dice, fog, movement, mission maps."""

    def live(self):
        self.operations.start_operation("Op", [self.raiva], self.gm)
        pin = self.battle.add_pin(self.session, "PLAYER", "Raiva", self.gm, sheet_id=self.sheet_id)
        enemy = self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, max_hp=20, preset_initiative=1)
        self.battle.start_battle(self.session, self.gm)
        self.battle.roll_initiative_for_discord("566326788955832331")  # 12: Raiva acts first
        return pin, enemy

    def test_movement_range_counts_walls_water_and_enemies(self):
        tiles = {"1,0": "WALL", "1,1": "WALL", "0,2": "WATER"}
        reach = reachable_cells((0, 0), 2, 5, 5, tiles)
        self.assertNotIn((1, 0), reach)                     # wall
        self.assertEqual(reach[(0, 1)], 1)
        self.assertNotIn((0, 2), reach)                     # water costs 2: 1 + 2 > 2
        self.assertEqual(reachable_cells((0, 0), 3, 5, 5, tiles)[(0, 2)], 3)
        self.assertNotIn((2, 0), reach)                     # behind the wall, too far round
        blocked = reachable_cells((0, 0), 3, 5, 1, {}, blockers={(1, 0)})
        self.assertEqual(set(blocked), {(0, 0)})            # an enemy blocks the corridor
        self.assertNotIn((2, 0), reachable_cells((0, 0), 3, 5, 1, {}, occupied={(2, 0)}))

    def test_diagonals_alternate_one_and_two_blocks(self):
        reach = reachable_cells((0, 0), 5, 10, 10, {})
        self.assertEqual(reach[(5, 0)], 5)                  # straight: 5 blocks
        self.assertEqual(reach[(3, 3)], 4)                  # diagonals cost 1, 2, 1
        self.assertNotIn((4, 4), reach)                     # 4 diagonals = 6 > 5
        self.assertNotIn((5, 5), reach)                     # never farther than straight
        self.assertEqual(reach[(4, 3)], 5)                  # 3 diagonals + 1 straight
        # The parity carries over between moves of the same turn.
        self.assertEqual(reachable_cells((0, 0), 5, 10, 10, {}, diagonal_parity=1)[(1, 1)], 2)
        with_parity = reachable_cells((0, 0), 5, 10, 10, {}, with_parity=True)
        self.assertEqual(with_parity[(1, 1)], (1, 1))
        self.assertEqual(with_parity[(2, 2)], (3, 0))

    def test_moving_one_diagonal_at_a_time_costs_the_same(self):
        pin, _enemy = self.live()
        state = next(p for p in self.battle.session_state(self.session, self.raiva)["pins"] if p["id"] == pin)
        x, y = int(state["grid_x"]), int(state["grid_y"])
        dy = 1 if y + 2 < 8 else -1
        self.battle.move_pin(pin, x + 1, y + dy, self.raiva)   # 1st diagonal: 1
        self.battle.move_pin(pin, x + 2, y + 2 * dy, self.raiva)   # 2nd diagonal: 2
        mine = next(p for p in self.battle.session_state(self.session, self.raiva)["pins"] if p["id"] == pin)
        self.assertEqual(mine["move_left"], 2)

    def test_a_move_request_past_a_shrunk_map_edge_is_refused(self):
        pin, _enemy = self.live()
        self.battle.move_pin(pin, 9, 7, self.gm)
        self.battle.next_turn(self.session, self.gm)              # the Thug's turn
        asked = self.battle.move_pin(pin, 8, 6, self.raiva)       # out of turn: a request
        with self.db.connect() as con:                            # a zone in the far corner
            con.execute(
                "INSERT INTO battle_effects(session_id,owner_pin_id,kind,name,expr,modo,cells_json,afeta,"
                "expires_round,created_at) VALUES(?,?,'ZONA','Fogo','1d4','quantitativo',?,'TODOS',9,?)",
                (self.session, pin, json.dumps([[1, 1], [8, 6]]), "2026-01-01T00:00:00+00:00"),
            )
        self.battle.resize_session(self.session, 6, 6, self.gm)   # (8, 6) is gone
        with self.assertRaisesRegex(ValueError, "outside the map"):
            self.battle.resolve_damage_request(asked["request_id"], True, self.gm)
        with self.db.connect() as con:
            cells = json.loads(con.execute("SELECT cells_json FROM battle_effects").fetchone()[0])
        self.assertEqual(cells, [[1, 1]])

    def test_players_move_on_their_turn_within_range(self):
        pin, enemy = self.live()
        self.battle.move_pin(pin, 3, 2, self.raiva)           # 4 of 5 blocks (around the Thug, 2 diagonals = 1+2)
        mine = next(p for p in self.battle.session_state(self.session, self.raiva)["pins"] if p["id"] == pin)
        self.assertEqual((mine["move_speed"], mine["move_left"]), (5, 1))
        self.battle.move_pin(pin, 4, 2, self.raiva)           # the last block
        with self.assertRaisesRegex(ValueError, "Too far"):
            self.battle.move_pin(pin, 5, 2, self.raiva)       # budget used up
        self.battle.move_pin(pin, 9, 7, self.gm)              # the GM is never limited
        self.battle.next_turn(self.session, self.gm)          # Thug's turn now
        asked = self.battle.move_pin(pin, 8, 7, self.raiva)       # out of turn: a request for the GM
        self.assertTrue(asked["pending"])
        mine = next(p for p in self.battle.session_state(self.session, self.gm)["pins"] if p["id"] == pin)
        self.assertEqual((mine["grid_x"], mine["grid_y"]), (9, 7))   # not moved yet
        self.battle.resolve_damage_request(asked["request_id"], True, self.gm)
        mine = next(p for p in self.battle.session_state(self.session, self.gm)["pins"] if p["id"] == pin)
        self.assertEqual((mine["grid_x"], mine["grid_y"]), (8, 7))
        self.battle.move_pin(pin, 7, 7, self.raiva)               # asked again, still the Thug's turn...
        self.assertEqual(len(self.battle.session_state(self.session, self.gm)["requests"]), 1)
        self.battle.next_turn(self.session, self.gm)              # ...but now it's Raiva's turn: moot
        self.assertEqual(self.battle.session_state(self.session, self.gm)["requests"], [])
        self.battle.set_move_speed(pin, 2, self.gm)
        state = self.battle.session_state(self.session, self.raiva)
        self.assertEqual(next(p for p in state["pins"] if p["id"] == pin)["move_speed"], 2)
        del enemy

    def test_players_control_their_own_vida_and_fv(self):
        pin, enemy = self.live()
        result = self.battle.adjust_vitals(pin, self.raiva, vida=-5, fv=-3)
        self.assertEqual((result["hp"], result["fv"]), (33, 47))
        data = self.sheets.get_sheet(self.sheet_id, self.raiva)["data"]
        self.assertEqual((data["vida_atual"], data["forca_vontade_atual"]), (33, 47))  # Discord sees it
        with self.assertRaises(PermissionError):
            self.battle.adjust_vitals(enemy, self.raiva, vida=-5)
        with self.assertRaisesRegex(ValueError, "FV"):
            self.battle.adjust_vitals(enemy, self.gm, fv=1)
        log = self.battle.session_state(self.session, self.gm)["session"]["log"]
        self.assertTrue(any("Raiva: VIDA -5 FV -3" in line for line in log))

    def test_damage_comes_only_from_custom_dice(self):
        pin, enemy = self.live()
        self.battle.rng.values = [10, 3, 2]                   # an attack: ACERTO 10 first, then 2d3
        with self.assertRaisesRegex(ValueError, "custom dice"):
            self.battle.damage_roll(pin, "vigor", enemy, self.raiva)
        roll = self.battle.damage_roll(pin, "fogo", enemy, self.raiva)
        self.assertTrue(roll["pending"])                      # waits for the GM
        self.assertEqual(roll["acerto"], 10)
        self.assertIsNone(roll["total"])                      # the 2d3 is rolled after Thug's reaction
        self.assertTrue(roll["damage_after_reaction"])
        gm_state = self.battle.session_state(self.session, self.gm)
        self.assertEqual(next(p for p in gm_state["pins"] if p["id"] == enemy)["hp"], 20)
        self.assertEqual([r["target_name"] for r in gm_state["requests"]], ["Thug"])
        self.assertEqual(len(self.battle.session_state(self.session, self.raiva)["requests"]), 1)
        with self.assertRaises(PermissionError):
            self.battle.resolve_damage_request(roll["request_id"], True, self.raiva)
        self.assertEqual(self.battle.resolve_damage_request(roll["request_id"], True, self.gm), "HURT")
        with self.assertRaisesRegex(ValueError, "already"):
            self.battle.resolve_damage_request(roll["request_id"], False, self.gm)
        gm_view = next(p for p in self.battle.session_state(self.session, self.gm)["pins"] if p["id"] == enemy)
        self.assertEqual(gm_view["hp"], 15)
        events = self.battle.claim_events(self.gm)
        damage = next(e for e in events if e["kind"] == "DAMAGE")
        self.assertEqual(damage["payload"]["target"], "Thug")
        self.assertNotIn("hp", json.dumps(damage["payload"]))

    def test_fog_hides_enemies_and_rooms_from_players(self):
        pin, enemy = self.live()
        self.battle.move_pin(enemy, 9, 7, self.gm)           # out of the player's sight
        self.battle.set_tiles(self.session, [[7, 6]], "WALL", self.gm)
        self.battle.set_fog(self.session, self.gm, on=True)
        names = [p["name"] for p in self.battle.session_state(self.session, self.raiva)["pins"]]
        self.assertEqual(names, ["Raiva"])                    # the player always sees themself
        self.assertNotIn("7,6", self.battle.session_state(self.session, self.raiva)["session"]["tiles"])
        self.assertIn("Thug", [p["name"] for p in self.battle.session_state(self.session, self.gm)["pins"]])
        gm_state = self.battle.session_state(self.session, self.gm)
        self.assertNotIn("Thug", [p["name"] for p in players_view(gm_state)["pins"]])
        thug = next(p for p in gm_state["pins"] if p["id"] == enemy)
        self.battle.set_fog(self.session, self.gm, cells=[[thug["grid_x"], thug["grid_y"]]])
        self.assertIn("Thug", [p["name"] for p in self.battle.session_state(self.session, self.raiva)["pins"]])
        self.battle.set_fog(self.session, self.gm, everything=True)
        self.assertEqual(self.battle.session_state(self.session, self.raiva)["session"]["tiles"], {"7,6": "WALL"})
        with self.assertRaises(PermissionError):
            self.battle.set_fog(self.session, self.raiva, on=False)

    def test_mission_opens_a_battle_with_its_enemies_and_players(self):
        self.operations.start_operation("Op", [self.raiva], self.gm)
        with self.db.connect() as con:
            plot = con.execute(
                "INSERT INTO map_plots(name,polygon_json,owner,created_by,updated_at) "
                "VALUES('12','[[0,0],[1,0],[1,1]]','NEUTRAL',?,'2026-11-13') RETURNING id", (self.gm,),
            ).fetchone()[0]
            con.execute(
                "INSERT INTO map_missions(plot_id,title,description,danger,relocation_risk,created_at,"
                "enemy_entries_json) VALUES(?,'Galpão','x','LOW','LOW','2026-11-13',?)",
                (plot, json.dumps([{"name": "Criminoso Armado", "quantity": 3, "category": "ARMED"},
                                   {"name": "Blindado", "quantity": 1, "category": "VEHICLE"}])),
            )
        session, created = self.battle.create_from_mission(plot, self.gm)
        self.assertTrue(created)
        pins = self.battle.session_state(session, self.gm)["pins"]
        names = sorted(p["name"] for p in pins)
        self.assertEqual(names, ["Blindado", "Criminoso Armado 1", "Criminoso Armado 2",
                                 "Criminoso Armado 3", "Raiva"])
        raiva = next(p for p in pins if p["name"] == "Raiva")
        self.assertEqual((raiva["sheet_id"], raiva["hp"]), (self.sheet_id, 38))
        self.assertEqual(next(p for p in pins if p["name"] == "Blindado")["max_hp"], 50)
        self.assertEqual(self.battle.create_from_mission(plot, self.gm), (session, False))  # reused
        with self.assertRaises(PermissionError):
            self.battle.create_from_mission(plot, self.raiva)


if __name__ == "__main__":
    unittest.main()

"""10.10.0: the tactical targeting engine (order.txt) and VIDA / FV over the
maximum (sobrevida)."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.battle import BattleService
from app.database import LSHDatabase
from app.fichas import SheetService, attack_text, clean_attack
from app.operations import OperationService
from app.targeting import (Board, ability_text, clean_ability, distance, effect_cells, line, resolve,
                           target_tiles)

OperationService.require_mission = False


def pins(*spots):
    """(id, x, y, kind) -> pin dicts; id 1 is the caster."""
    return [{"id": pin_id, "grid_x": x, "grid_y": y, "kind": kind, "name": f"P{pin_id}"}
            for pin_id, x, y, kind in spots]


class AbilityConfigTests(unittest.TestCase):
    def test_presets_fill_defaults_and_every_property_can_change(self):
        fireball = clean_ability({"tipo": "PROJETIL", "alcance": 8})
        self.assertEqual((fireball["mira"], fireball["trajetoria"], fireball["colisao"], fireball["aoe"]),
                         ("CELULA", "RETA", "PARA", "UNICO"))
        explosive = clean_ability({"tipo": "PROJETIL", "alcance": 8, "aoe": "CIRCULO", "raio": 3})
        self.assertEqual((explosive["alcance"], explosive["raio"]), (8, 3))   # range and AoE independent
        self.assertEqual(clean_ability({"tipo": "CORRENTE", "mira": "CELULA"})["mira"], "ALVO")
        self.assertEqual(clean_ability({"tipo": "COLOCACAO", "duracao": 0})["duracao"], 1)
        self.assertIsNone(clean_ability({"tipo": "NOPE"}))
        self.assertIsNone(clean_ability(None))
        self.assertEqual(clean_ability({"tipo": "AREA", "alcance": 999})["alcance"], 60)

    def test_old_specs_are_converted(self):
        self.assertEqual(clean_attack({"alcance": 6})["tipo"], "PROJETIL")
        curve = clean_attack({"alcance": 4, "curva": True, "lateral": 2})
        self.assertEqual((curve["trajetoria"], curve["colisao"]), ("ARCO", "IGNORA"))
        circle = clean_attack({"alcance": 4, "area": "CIRCULO", "raio": 0})
        self.assertEqual((circle["tipo"], circle["alcance"], circle["aoe"], circle["raio"]), ("AREA", 4, "CIRCULO", 0))
        self.assertEqual(clean_attack({"alcance": 4, "area": "CIRCULO"})["raio"], 1)
        cone = clean_attack({"area": "CONE", "raio": 4, "alcance": 9})
        self.assertEqual((cone["tipo"], cone["raio"]), ("CONE", 4))
        self.assertIsNone(clean_attack({"alcance": 0}))
        self.assertEqual(attack_text({"area": "CONE", "raio": 4}), "cone de 4")
        self.assertIn("alcance 6", ability_text({"alcance": 6}))

    def test_distance_uses_the_movement_rule(self):
        self.assertEqual(distance((0, 0), (3, 0)), 3)
        self.assertEqual(distance((0, 0), (2, 2)), 3)   # diagonals alternate 1 / 2
        self.assertEqual(line((0, 0), (3, 0)), [(1, 0), (2, 0), (3, 0)])


class TargetingEngineTests(unittest.TestCase):
    def setUp(self):
        self.pins = pins((1, 0, 0, "PLAYER"), (2, 3, 0, "ENEMY"), (3, 5, 0, "ENEMY"),
                         (4, 5, 2, "ENEMY"), (5, 1, 2, "ALLY"))
        self.board = Board(10, 8, {"2,4": "WALL"}, self.pins)
        self.me = self.pins[0]

    def shot(self, spec, aim, **kw):
        return resolve((0, 0), spec, aim, self.board, self.me, **kw)

    def test_valid_and_blocked_tiles_come_from_range_and_line_of_sight(self):
        valid, blocked = target_tiles((0, 0), {"tipo": "PROJETIL", "alcance": 6}, self.board, self.me)
        self.assertIn((6, 0), valid)
        self.assertNotIn((0, 0), valid)               # alcance_min 1
        self.assertIn((2, 4), blocked)                # the wall
        self.assertIn((2, 5), blocked)                # behind it: no line of sight
        self.assertNotIn((7, 0), valid | blocked)     # out of range
        lobbed, hidden = target_tiles((0, 0), {"tipo": "AREA", "alcance": 6}, self.board, self.me)
        self.assertIn((2, 5), lobbed)                 # ARCO flies over the wall
        self.assertEqual(hidden, {(2, 4)})
        targets, _ = target_tiles((0, 0), {"tipo": "CORRENTE"}, self.board, self.me)
        self.assertEqual(targets, {(3, 0), (5, 0), (1, 2)})   # only tiles with someone ((5,2) is 6 away)

    def test_projectile_stops_at_the_first_pin(self):
        shot = self.shot({"tipo": "PROJETIL", "alcance": 8}, (6, 0))
        self.assertEqual(shot["path"], [(1, 0), (2, 0), (3, 0)])
        self.assertEqual([pin["id"] for pin in shot["hits"]], [2])
        piercing = self.shot({"tipo": "PROJETIL", "alcance": 8, "colisao": "ATRAVESSA"}, (6, 0))
        self.assertEqual([pin["id"] for pin in piercing["hits"]], [2, 3])
        one = self.shot({"tipo": "PROJETIL", "alcance": 8, "colisao": "ATRAVESSA", "perfura": 1}, (6, 0))
        self.assertEqual(one["impact"], (3, 0))

    def test_aoe_is_around_the_destination_not_the_caster(self):
        shot = self.shot({"tipo": "AREA", "alcance": 6, "raio": 1}, (5, 1))
        self.assertIn((5, 1), shot["area"])
        self.assertNotIn((0, 0), shot["area"])
        self.assertEqual(sorted(pin["id"] for pin in shot["hits"]), [3, 4])
        far = self.shot({"tipo": "AREA", "alcance": 6, "raio": 1}, (9, 7))
        self.assertFalse(far["ok"])
        self.assertIn("range", far["error"])
        self.assertTrue(self.shot({"tipo": "AREA", "alcance": 6, "raio": 1}, (9, 7), ignore_range=True)["ok"])

    def test_beam_and_cone_follow_the_mouse_direction(self):
        beam = self.shot({"tipo": "LINHA", "alcance": 5}, (1, 0))
        self.assertEqual(beam["path"], [(1, 0), (2, 0), (3, 0), (4, 0), (5, 0)])
        self.assertEqual([pin["id"] for pin in beam["hits"]], [2, 3])
        cone = self.shot({"tipo": "CONE", "raio": 3}, (4, 1))
        self.assertIn((3, 0), cone["area"])
        self.assertNotIn((0, 0), cone["area"])
        self.assertEqual([pin["id"] for pin in cone["hits"]], [2])

    def test_chain_jumps_between_targets(self):
        shot = self.shot({"tipo": "CORRENTE", "alcance": 5, "saltos": 2, "distancia_salto": 3}, (3, 0))
        self.assertEqual([pin["id"] for pin in shot["hits"]], [2, 3, 4])
        self.assertEqual(shot["chain"], [((3, 0), (5, 0)), ((5, 0), (5, 2))])
        short = self.shot({"tipo": "CORRENTE", "alcance": 5, "saltos": 2, "distancia_salto": 1}, (3, 0))
        self.assertEqual([pin["id"] for pin in short["hits"]], [2])

    def test_affects_filter(self):
        shot = self.shot({"tipo": "AREA", "alcance": 6, "raio": 2, "afeta": "INIMIGOS"}, (1, 1))
        self.assertNotIn(5, [pin["id"] for pin in shot["hits"]])
        allies = self.shot({"tipo": "AREA", "alcance": 6, "raio": 2, "afeta": "ALIADOS"}, (1, 1))
        self.assertEqual([pin["id"] for pin in allies["hits"]], [5])

    def test_barriers_never_land_on_someone(self):
        shot = self.shot({"tipo": "COLOCACAO", "efeito": "BARREIRA", "aoe": "PERPENDICULAR", "raio": 1,
                          "alcance": 4}, (2, 2))
        self.assertTrue(shot["ok"])
        cells = effect_cells(shot, self.board)
        self.assertEqual(len(cells), 3)
        blocked = Board(10, 8, {}, self.pins, barriers=cells)
        self.assertFalse(resolve((0, 0), {"tipo": "PROJETIL", "alcance": 8}, (4, 4), blocked, self.me)["ok"])


class EngineEdgeTests(unittest.TestCase):
    def test_direction_shots_stop_at_the_map_edge(self):
        board = Board(6, 4, {}, [])
        me = {"id": 1, "kind": "PLAYER", "grid_x": 4, "grid_y": 1}
        shot = resolve((4, 1), {"tipo": "LINHA", "alcance": 8}, (5, 1), board, me)
        self.assertEqual((shot["path"], shot["impact"]), ([(5, 1)], (5, 1)))
        self.assertTrue(all(board.inside(cell) for cell in shot["area"]))
        zone = resolve((4, 1), {"tipo": "LINHA", "alcance": 8, "duracao": 2}, (5, 3), board, me)
        self.assertTrue(all(board.inside(cell) for cell in effect_cells(zone, board)))

    def test_effects_never_land_on_walls(self):
        board = Board(8, 3, {"3,1": "WALL"}, [])
        me = {"id": 1, "kind": "PLAYER", "grid_x": 0, "grid_y": 1}
        lobbed = {"tipo": "COLOCACAO", "mira": "DIRECAO", "trajetoria": "ARCO", "alcance": 3, "duracao": 2}
        shot = resolve((0, 1), lobbed, (5, 1), board, me)
        self.assertEqual(shot["impact"], (3, 1))                 # it "lands" on the wall...
        self.assertEqual(effect_cells(shot, board), set())       # ...so nothing is placed

    def test_cleaning_twice_changes_nothing(self):
        for raw in ({"tipo": "CORRENTE", "alcance": 0, "alcance_min": 3},
                    {"tipo": "PROJETIL", "mira": "ALVO", "alcance": 0, "alcance_min": 2},
                    {"tipo": "CONE", "raio": 0}):
            once = clean_ability(raw)
            self.assertEqual(clean_ability(once), once)


class _Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        value = self.values.pop(0)
        assert low <= value <= high, (value, low, high)
        return value


class EngineBattleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "engine.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.raiva = self.db.create_user("raiva", "Raiva", "secure-password-456", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.raiva, "566326788955832331", self.gm)
        self.sheets.import_fichas({
            "Raiva": {"dono": 566326788955832331, "principal": True,
                      "atributos": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
                      "vida": 60, "vida_atual": 60, "forca_vontade": 50, "forca_vontade_atual": 50,
                      "dados": {"custom": {
                          "flecha": {"expr": "1d6", "ataque": {"tipo": "PROJETIL", "alcance": 8}},
                          "veneno": {"expr": "1d4", "ataque": {"tipo": "AREA", "alcance": 6, "raio": 1,
                                                                "duracao": 2, "efeito": "ZONA"}},
                          "armadilha": {"expr": "1d6", "ataque": {"tipo": "COLOCACAO", "alcance": 4,
                                                                   "efeito": "ARMADILHA", "duracao": 3}},
                          "muro": {"expr": "1d1", "ataque": {"tipo": "COLOCACAO", "alcance": 4,
                                                              "efeito": "BARREIRA", "duracao": 1}},
                      }}},
        }, self.gm)
        self.sheet_id = self.sheets.list_sheets(self.gm)[0]["id"]
        self.operations = OperationService(self.db)
        self.operations.start_operation("Op", [self.raiva], self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def live(self, *dice):
        """Raiva (0,0) acts first; Thug (3,0), Brute (5,0)."""
        self.battle = BattleService(self.db, rng=_Dice(12, *dice))
        self.battle._spend_action = lambda *_args, **_kwargs: None   # (10.20's 1 attack per turn: its own tests)
        self.db_setting_off()
        self.session = self.battle.create_session("Docas", 10, 8, self.gm)
        pin = self.battle.add_pin(self.session, "PLAYER", "Raiva", self.gm, sheet_id=self.sheet_id, x=0, y=0)
        ids = [self.battle.add_pin(self.session, "ENEMY", name, self.gm, max_hp=10, preset_initiative=1, x=x, y=y)
               for name, x, y in (("Thug", 3, 0), ("Brute", 5, 0))]
        self.battle.start_battle(self.session, self.gm)
        self.battle.roll_initiative_for_discord("566326788955832331")
        return pin, ids

    def db_setting_off(self):
        with self.db.connect() as con:
            con.execute("UPDATE operation_settings SET value=0 WHERE key='fv_regen_per_turn'")

    def hp(self, pin_id):
        state = self.battle.session_state(self.session, self.gm)
        return next(p for p in state["pins"] if p["id"] == pin_id)["hp"]

    def test_projectile_hits_the_first_pin_on_the_line(self):
        pin, (thug, brute) = self.live(10, 4, 10, 2)             # every hit: ACERTO first, then DANO
        roll = self.battle.damage_roll(pin, "flecha", None, self.gm, aim=(7, 0))
        self.assertEqual(roll["targets"], ["Thug"])
        self.assertEqual((self.hp(thug), self.hp(brute)), (6, 10))
        missed = self.battle.damage_roll(pin, "flecha", None, self.gm, aim=(0, 5))   # 10.22: a miss, not an error
        self.assertTrue(missed["missed"])
        self.assertEqual(missed["targets"], [])
        # Picking a target from the list aims at its tile.
        roll = self.battle.damage_roll(pin, "flecha", brute, self.raiva)
        self.assertEqual(roll["targets"], ["Thug"])           # Thug is in the way
        self.assertTrue(roll["pending"])

    def test_poison_zone_hurts_who_starts_a_turn_inside_then_fades(self):
        pin, (thug, brute) = self.live(10, 2, 3)              # ACERTO 10, DANO 2, the zone's tick 3
        roll = self.battle.damage_roll(pin, "veneno", None, self.gm, aim=(4, 0))
        self.assertEqual(sorted(roll["targets"]), ["Brute", "Thug"])
        self.assertEqual(roll["effect"]["kind"], "ZONA")
        state = self.battle.session_state(self.session, self.raiva)
        self.assertEqual(state["session"]["effects"][0]["kind"], "ZONA")
        self.assertEqual((self.hp(thug), self.hp(brute)), (8, 8))
        self.battle.next_turn(self.session, self.gm)          # Thug's turn: 3 from the zone
        self.assertEqual(self.hp(thug), 5)

    def test_trap_springs_once_and_barrier_blocks(self):
        pin, (thug, brute) = self.live(5)
        placed = self.battle.damage_roll(pin, "armadilha", None, self.gm, aim=(2, 1))
        self.assertTrue(placed["placed"])
        self.battle.move_pin(thug, 2, 1, self.gm)
        self.assertEqual(self.hp(thug), 5)
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["effects"], [])
        self.battle.damage_roll(pin, "muro", None, self.gm, aim=(1, 1))
        with self.assertRaisesRegex(ValueError, "barrier"):
            self.battle.move_pin(pin, 1, 1, self.raiva)
        self.battle.end_battle(self.session, self.gm)
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["effects"], [])

    def test_two_pins_on_one_tile_are_both_hit_and_new_stacking_is_refused(self):
        pin, (thug, brute) = self.live(2, 3)
        with self.assertRaisesRegex(ValueError, "Another pin"):
            self.battle.move_pin(brute, 3, 0, self.gm)          # onto the Thug
        with self.db.connect() as con:   # stacked anyway (older data): the Brute on the Thug (3,0)
            con.execute("UPDATE battle_pins SET grid_x=3, grid_y=0 WHERE id=?", (brute,))
        roll = self.battle.damage_roll(pin, "veneno", None, self.gm, aim=(3, 0))
        self.assertEqual(sorted(roll["targets"]), ["Brute", "Thug"])   # the 2nd used to be immune

    def test_gm_can_accept_a_request_as_healing(self):
        pin, (thug, brute) = self.live(10, 4)                    # ACERTO 10, then DANO 4
        self.adjust = self.battle.adjust_hp(thug, -6, self.gm)           # Thug at 4
        roll = self.battle.damage_roll(pin, "flecha", None, self.raiva, aim=(3, 0))
        self.battle.resolve_damage_request(roll["request_id"], True, self.gm, amount=-3)
        self.assertEqual(self.hp(thug), 7)                               # negative = heals (was clamped to 0)
        self.battle.end_battle(self.session, self.gm)
        end = [e for e in self.battle.claim_events(self.gm, limit=100) if e["kind"] == "END"][-1]
        raiva = next(row for row in end["payload"]["report"]["damage"] if row["name"] == "Raiva")
        self.assertEqual(raiva["total"], 0)                              # healing isn't "-3 damage dealt"
        from app.discord_webhooks import build_battle_payload
        heal = build_battle_payload({"kind": "DAMAGE", "payload": {"name": "Raiva", "target": "Ana",
                                                                   "label": "cura", "total": -4}})
        self.assertIn("+4 de VIDA", heal["embeds"][0]["description"])

    def test_deleting_the_pin_whose_turn_it_is_passes_the_turn_on(self):
        pin, (thug, brute) = self.live()
        order = [p["id"] for p in self.battle.session_state(self.session, self.gm)["pins"]]
        self.battle.next_turn(self.session, self.gm)
        current = self.battle.session_state(self.session, self.gm)["session"]["turn_pin_id"]
        state = self.battle.session_state(self.session, self.gm)
        ids = [p["id"] for p in sorted(state["pins"], key=lambda p: state["order"].index(p["id"]))]             if state.get("order") else order
        following = ids[(ids.index(current) + 1) % len(ids)]
        self.battle.delete_pin(current, self.gm)
        after = self.battle.session_state(self.session, self.gm)["session"]
        self.assertEqual(after["turn_pin_id"], following)        # not "nobody", not back to the top

    def test_out_of_turn_actions_wait_for_the_gm(self):
        pin, (thug, brute) = self.live(10, 4, 10, 10, 6)   # each try: ACERTO; its DANO when the GM accepts
        self.battle.next_turn(self.session, self.gm)          # the Thug's turn: Raiva is out of turn
        tried = self.battle.damage_roll(pin, "flecha", None, self.raiva, aim=(3, 0))
        self.assertTrue(tried["pending"] and tried["out_of_turn"])
        self.assertEqual(self.hp(thug), 10)                   # nothing happened yet
        request = self.battle.session_state(self.session, self.gm)["requests"][0]
        self.assertEqual((request["kind"], request["total"]), ("ACTION", 0))   # not rolled yet
        self.assertIsNone(tried["total"])
        self.battle.resolve_damage_request(request["id"], True, self.gm)
        self.assertEqual(self.hp(thug), 6)                    # accepted: applied straight away
        # A zone tried out of turn is only placed when the GM accepts it.
        tried = self.battle.damage_roll(pin, "veneno", None, self.raiva, aim=(4, 0))
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["effects"], [])
        self.battle.resolve_damage_request(tried["request_id"], False, self.gm)
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["effects"], [])
        self.assertEqual(self.hp(brute), 10)
        tried = self.battle.damage_roll(pin, "veneno", None, self.raiva, aim=(4, 0))
        self.battle.resolve_damage_request(tried["request_id"], True, self.gm, amount=1)
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["effects"][0]["kind"], "ZONA")
        self.assertEqual((self.hp(thug), self.hp(brute)), (5, 9))
        # Attribute checks are free any time.
        import random
        self.battle.rng = random.Random(1)
        self.assertIn("total", self.battle.roll_for_pin(pin, "vigor", self.raiva))

    def test_a_downed_player_cant_attack_or_move(self):
        pin, (thug, brute) = self.live(10, 4)
        self.sheets.adjust_stats(self.sheet_id, self.gm, vida=0, vontade=50, absolute=True)
        with self.assertRaisesRegex(PermissionError, "down"):
            self.battle.damage_roll(pin, "flecha", None, self.raiva, aim=(3, 0))
        with self.assertRaisesRegex(PermissionError, "down"):
            self.battle.move_pin(pin, 1, 1, self.raiva)
        self.battle.damage_roll(pin, "flecha", None, self.gm, aim=(3, 0))     # the GM still can

    def test_broken_stored_battle_data_never_locks_the_battle(self):
        pin, (thug, brute) = self.live(2, 3)
        self.battle.damage_roll(pin, "veneno", None, self.gm, aim=(4, 0))       # a zone under both enemies
        for table, column, value in (("battle_sessions", "tiles_json", '[1,2]'),
                                     ("battle_sessions", "fog_json", '"x"'),
                                     ("battle_pins", "conditions_json", '{"a":1}'),
                                     ("battle_effects", "expr", "not dice")):
            with self.db.connect() as con:
                con.execute(f"UPDATE {table} SET {column}=?", (value,))
        state = self.battle.session_state(self.session, self.raiva)             # the screen still opens
        self.assertEqual(state["session"]["tiles"], {})
        self.battle.next_turn(self.session, self.gm)                             # the Thug stands in the zone
        state = self.battle.session_state(self.session, self.gm)
        self.assertEqual(state["session"]["effects"], [])                        # unreadable dice: it faded
        self.assertTrue(any("can't be read" in line for line in state["session"]["log"]))
        with self.db.connect() as con:
            con.execute("UPDATE battle_sessions SET tiles_json='not json at all'")
        self.battle.move_pin(thug, 4, 1, self.gm)

    def test_deleting_a_pin_or_session_drops_its_pending_requests(self):
        pin, (thug, brute) = self.live(10, 4, 10, 2, 10, 3)      # ACERTO, then DANO, each
        self.battle.damage_roll(pin, "flecha", None, self.raiva, aim=(3, 0))
        self.battle.damage_roll(pin, "flecha", None, self.raiva, aim=(3, 0))
        self.assertEqual(len(self.battle.pending_requests(self.gm)), 2)
        self.battle.delete_pin(thug, self.gm)
        self.assertEqual(self.battle.pending_requests(self.gm), [])
        self.battle.damage_roll(pin, "flecha", None, self.raiva, aim=(5, 0))
        self.battle.delete_session(self.session, self.gm)
        self.assertEqual(self.battle.pending_requests(self.gm), [])


class TargetingModeQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def board(self):
        from app.qt_session import BattleBoard
        board = BattleBoard()
        board.resize(700, 500)
        board.set_state({"admin": False, "pins": [
            {"id": 1, "name": "Me", "kind": "PLAYER", "grid_x": 1, "grid_y": 1, "own": True, "state": "INTACT"},
            {"id": 2, "name": "Thug", "kind": "ENEMY", "grid_x": 5, "grid_y": 1, "state": "INTACT"},
        ], "session": {"grid_cols": 10, "grid_rows": 6, "tiles": {}, "fog": {"on": False, "revealed": []},
                       "status": "BATTLE", "turn_pin_id": 1,
                       "effects": [{"id": 9, "name": "muro", "kind": "BARREIRA", "cells": [[2, 2]],
                                    "owner_name": "Me", "rounds_left": 1}]}}, 7)
        return board

    def test_dragging_out_of_turn_sends_a_move_request(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        board = self.board()
        board.current_turn = 2                                  # the Thug's turn
        asked, moved = [], []
        board.moveRequested.connect(lambda *args: asked.append(args))
        board.pinMoved.connect(lambda *args: moved.append(args))

        def mouse(kind, cell):
            point = QPointF(board.mapFromScene(board.cell_center(*cell)))
            return QMouseEvent(kind, point, point, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                               Qt.KeyboardModifier.NoModifier)

        board.mousePressEvent(mouse(QMouseEvent.Type.MouseButtonPress, (1, 1)))
        board.mouseReleaseEvent(mouse(QMouseEvent.Type.MouseButtonRelease, (3, 3)))
        self.assertEqual((asked, moved), ([(1, 3, 3)], []))
        self.assertEqual(board.cell_at(board.tokens[1].pos()), (1, 1))   # snapped back until the GM accepts

    def test_hover_previews_and_click_casts(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QKeyEvent, QMouseEvent
        board = self.board()
        board.set_attack(1, {"tipo": "PROJETIL", "alcance": 8})
        self.assertTrue(board.aiming())
        board._aim_at((7, 1))
        self.assertEqual([pin["name"] for pin in board.area_targets()], ["Thug"])
        self.assertTrue(board._preview_items)
        fired = []
        board.attackRequested.connect(lambda x, y: fired.append((x, y)))
        point = board.mapFromScene(QPointF(7 * 48 + 24, 1 * 48 + 24))
        press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(point), QPointF(point),
                            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        board.mousePressEvent(press)
        self.assertEqual(fired, [(7, 1)])
        self.assertNotIn((2, 2), board.reach_for(board.pins[0])[1])     # the barrier blocks walking
        cancelled = []
        board.targetingCancelled.connect(lambda: cancelled.append(True))
        board.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        self.assertEqual((board.aiming(), cancelled), (False, [True]))

    def test_attack_dialog_round_trip(self):
        from app.qt_targeting import AttackDialog
        dialog = AttackDialog(None, {"alcance": 4, "area": "CIRCULO", "raio": 2}, "explosao")
        self.assertEqual((dialog.spec()["tipo"], dialog.spec()["raio"]), ("AREA", 2))
        dialog.kind.setCurrentIndex(dialog.kind.findData("CORRENTE"))
        self.assertEqual(dialog.spec()["saltos"], 2)              # the preset filled the chain
        dialog.enabled.setChecked(False)
        self.assertIsNone(dialog.spec())

    def test_attack_dialog_fields_are_never_locked(self):
        # A plain die: every field can be clicked, and editing one turns the
        # attack on (the old dialog greyed everything out behind a checkbox).
        from app.qt_targeting import AttackDialog
        dialog = AttackDialog(None, None, "soco")
        self.assertIsNone(dialog.spec())
        for widget in (dialog.kind, dialog.aim, dialog.range_spin, dialog.size_spin, dialog.duration,
                       dialog.effect, dialog.jumps, dialog.pierce):
            self.assertTrue(widget.isEnabled())
        dialog.range_spin.setValue(3)
        self.assertEqual(dialog.spec()["alcance"], 3)
        self.assertTrue(callable(dialog.size))                  # QWidget.size() is not shadowed


class SobrevidaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "over.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.sheets = SheetService(self.db)
        self.sheet_id = self.sheets.create_sheet("Kai", 1, 1, 1, 1, self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def test_vida_and_fv_can_go_over_the_max(self):
        self.assertEqual(self.sheets.adjust_stats(self.sheet_id, self.gm, vida=7, vontade=4), (27, 24))
        self.assertEqual(self.sheets.adjust_stats(self.sheet_id, self.gm, vida=-99, vontade=-99), (0, 0))
        battle = BattleService(self.db)
        session = battle.create_session("S", 8, 8, self.gm)
        pin = battle.add_pin(session, "PLAYER", "Kai", self.gm, sheet_id=self.sheet_id)
        battle.adjust_vitals(pin, self.gm, vida=30, fv=30)
        data = self.sheets.get_sheet(self.sheet_id, self.gm)["data"]
        self.assertEqual((data["vida_atual"], data["forca_vontade_atual"]), (30, 30))


if __name__ == "__main__":
    unittest.main()

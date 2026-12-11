"""11.0.20 (stage 6): the battle board's rules live in app/battle_view.py
(no Qt, no database) so the phone service gives the same reach and aim
previews as the PC board.

``OldBoardRules`` below is a frozen copy of the rule methods BattleBoard
had before the move (qt_session.py, 11.0.19): every board here is computed
with it, with the new module, and with the real (offscreen) BattleBoard,
and all three must agree cell for cell."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))      # the project root: app.*

from PySide6.QtWidgets import QApplication  # noqa: E402

from app import battle_view as rules  # noqa: E402
from app.battle import (  # noqa: E402
    DEFAULT_SPEED, BattleService, fog_of, movement_blockers, parse_cell, reachable_cells,
)
from app.database import LSHDatabase  # noqa: E402
from app.fichas import SheetService  # noqa: E402
from app.operations import OperationService  # noqa: E402
from app.qt_session import BattleBoard  # noqa: E402
from app.targeting import BLOCKING_TILES, Board, clean_ability, resolve, target_tiles  # noqa: E402

OperationService.require_mission = False

RAIVA_DISCORD = "566326788955832331"
OTHER_DISCORD = "566326788955832999"
ATTACKS = {
    "raio": {"tipo": "LINHA", "alcance": 6},
    "onda": {"tipo": "LINHA", "alcance": 6, "largura": 3},
    "sopro": {"area": "CONE", "raio": 3},
    "explosao": {"alcance": 4, "area": "CIRCULO", "raio": 1},
    "corrente": {"tipo": "CORRENTE", "alcance": 5, "saltos": 2, "distancia_salto": 4},
    "tiro": {"tipo": "PROJETIL", "alcance": 8},
    "lanca": {"tipo": "PROJETIL", "alcance": 8, "colisao": "ATRAVESSA"},
    "muro": {"tipo": "COLOCACAO", "alcance": 4, "duracao": 2, "efeito": "BARREIRA", "aoe": "QUADRADO", "raio": 1},
}
PICK_SOMEONE = {"tipo": "PROJETIL", "mira": "ALVO", "alcance": 60, "alcance_min": 1, "trajetoria": "ARCO",
                "colisao": "IGNORA", "aoe": "UNICO", "raio": 0}


class OldBoardRules:
    """BattleBoard's rule methods as they were before 11.0.20 (verbatim)."""

    def __init__(self, state, selected_pin=None, attack=None, aim=None):
        session = state["session"]
        self.admin = bool(state.get("admin"))
        self.cols, self.rows = int(session["grid_cols"]), int(session["grid_rows"])
        self.tiles = dict(session.get("tiles") or {})
        self.fog = fog_of(session)
        self.current_turn = session.get("turn_pin_id") if session.get("status") == "BATTLE" else None
        self.phase = session.get("phase") or ("BATTLE" if session.get("status") == "BATTLE" else "SETUP")
        self.pins = list(state.get("pins") or [])
        self.effects = list(session.get("effects") or [])
        self.selected_pin = selected_pin
        self.attack = (attack[0], clean_ability(attack[1])) if attack else None
        self.aim = aim
        self._valid = None

    def can_move(self, pin):
        if pin.get("carried_by") is not None:
            return False
        return self.admin or (pin.get("own") and pin.get("kind") == "PLAYER")

    def range_pin(self):
        if self.phase != "BATTLE":
            return None
        by_id = {pin["id"]: pin for pin in self.pins}
        selected = by_id.get(self.selected_pin)
        if selected and self.can_move(selected) and selected.get("state") != "DEFEATED":
            return selected
        current = by_id.get(self.current_turn)
        if current and current.get("own") and current.get("carried_by") is None:
            return current
        return None

    @staticmethod
    def move_budget(pin, on_turn):
        speed = pin.get("move_speed")
        speed = DEFAULT_SPEED if speed is None else int(speed)
        if on_turn and pin.get("move_left") is not None:
            return max(0, int(pin["move_left"]))
        return speed

    def reach_for(self, pin, with_parity=False):
        on_turn = pin["id"] == self.current_turn
        start = parse_cell(pin.get("turn_origin")) if on_turn else None
        here = (int(pin["grid_x"]), int(pin["grid_y"]))
        blockers, occupied = movement_blockers(self.pins, pin)
        return start or here, reachable_cells(
            here, self.move_budget(pin, on_turn), self.cols, self.rows,
            self.walk_tiles(), blockers, occupied,
            diagonal_parity=int(pin.get("move_diag") or 0) if on_turn else 0, with_parity=with_parity,
            free_terrain=bool(pin.get("free_terrain")),
        )

    def engine_board(self):
        pins = [pin for pin in self.pins if not pin.get("hidden")]
        return Board(self.cols, self.rows, self.tiles, pins, self.barrier_cells())

    def barrier_cells(self):
        return {(int(x), int(y)) for effect in self.effects if effect.get("kind") == "BARREIRA"
                for x, y in effect.get("cells") or []}

    def walk_tiles(self):
        tiles = dict(self.tiles)
        for x, y in self.barrier_cells():
            tiles[f"{x},{y}"] = "WALL"
        return tiles

    def _caster(self):
        if not self.attack:
            return None
        return next((pin for pin in self.pins if pin["id"] == self.attack[0]), None)

    def target_cells(self):
        caster = self._caster()
        if caster is None:
            return set(), set()
        if self._valid is None:
            self._valid = target_tiles((int(caster["grid_x"]), int(caster["grid_y"])), self.attack[1],
                                       self.engine_board(), caster)
        return self._valid

    def preview(self):
        caster = self._caster()
        if caster is None or self.aim is None:
            return None
        return resolve((int(caster["grid_x"]), int(caster["grid_y"])), self.attack[1], self.aim,
                       self.engine_board(), caster, ignore_range=False, empty_ok=True)

    def area_targets(self):
        shot = self.preview()
        return list(shot["hits"]) if shot and shot["ok"] else []

    def can_fire_at(self, cell):
        valid, _blocked = self.target_cells()
        if cell in valid:
            return True
        caster = self._caster()
        if caster is None or not self.attack:
            return False
        if getattr(self, "_valid_any", None) is None or self._valid_any[0] != self._valid:
            self._valid_any = (self._valid, target_tiles((int(caster["grid_x"]), int(caster["grid_y"])),
                                                         self.attack[1], self.engine_board(), caster,
                                                         empty_ok=True)[0])
        return cell in self._valid_any[1]

    def release(self, pin, cell):
        """mouseReleaseEvent's decision for a dropped pin: (verdict, message)."""
        start = (int(pin["grid_x"]), int(pin["grid_y"]))
        rejected = ""
        if not self.admin and self.phase == "BATTLE" and cell is not None and cell != start:
            if pin["id"] != self.current_turn:
                if self.tiles.get(f"{cell[0]},{cell[1]}") not in BLOCKING_TILES and cell not in self.barrier_cells():
                    return "REQUEST", ""
                return "WAIT", ""
            if cell not in self.reach_for(pin)[1]:
                left = self.move_budget(pin, True)
                rejected = f"TOO FAR // {left} of {int(pin.get('move_speed') or 0)} blocks left this turn"
        if rejected:
            return "TOO_FAR", rejected
        if cell is None or self.tiles.get(f"{cell[0]},{cell[1]}") in BLOCKING_TILES:
            return "BLOCKED", ""
        return "MOVE", ""


def shot_key(shot):
    """A resolve() answer in a comparable shape."""
    if shot is None:
        return None
    return (shot["ok"], shot["error"], tuple(shot["path"]), shot["impact"], tuple(sorted(shot["area"])),
            tuple(pin["id"] for pin in shot["hits"]), tuple(shot["chain"]), tuple(sorted(shot.get("swept") or ())))


class _HighRng:
    def randint(self, low, high):
        return high

    def random(self):
        return 0.99

    def choice(self, items):
        return items[0]

    def shuffle(self, items):
        return None


class BattleViewTests(unittest.TestCase):
    """Raiva (player, its turn, moved one block) on a 12x10 map with walls,
    a closed and an open door, water, cover, a hazard, a barrier, fog on the
    right edge; allies, enemies (one hidden, one in the fog, one down) and
    another player's pin."""

    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "view.sqlite3")
        db = self.db
        self.gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.raiva = db.create_user("raiva", "Raiva", "secure-password-456", rank="AGENTE")
        self.other = db.create_user("other", "Other", "secure-password-789", rank="AGENTE")
        self.sheets = SheetService(db)
        self.sheets.set_discord_id(self.raiva, RAIVA_DISCORD, self.gm)
        self.sheets.set_discord_id(self.other, OTHER_DISCORD, self.gm)
        dice = {name: {"expr": "1d6", "modo": "quantitativo", "ataque": spec} for name, spec in ATTACKS.items()}
        dice["soco"] = {"expr": "1d4", "modo": "quantitativo"}
        self.sheets.import_fichas({
            "Raiva": {"dono": int(RAIVA_DISCORD), "principal": True,
                      "atributos": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
                      "vida": 60, "vida_atual": 60, "forca_vontade": 50, "forca_vontade_atual": 50,
                      "dados": {"custom": dice}},
        }, self.gm)
        self.sheet_id = self.sheets.list_sheets(self.gm)[0]["id"]
        OperationService(db).start_operation("Op", [self.raiva, self.other], self.gm)
        battle = self.battle = BattleService(db, rng=_HighRng())
        sid = self.session = battle.create_session("Docas", 12, 10, self.gm)
        battle.set_tiles(sid, [(5, 2), (5, 3), (5, 4)], "WALL", self.gm)
        battle.set_tiles(sid, [(10, 2)], "WALL", self.gm)                 # in the fog
        battle.set_tiles(sid, [(5, 5)], "DOOR", self.gm)
        battle.set_tiles(sid, [(5, 6)], "DOOR_OPEN", self.gm)
        battle.set_tiles(sid, [(3, 5), (3, 6)], "WATER", self.gm)
        battle.set_tiles(sid, [(4, 7)], "COVER", self.gm)
        battle.set_tiles(sid, [(2, 7)], "HAZARD", self.gm)
        self.pins = {
            "raiva": battle.add_pin(sid, "PLAYER", "Raiva", self.gm, sheet_id=self.sheet_id, x=2, y=5),
            "other": battle.add_pin(sid, "PLAYER", "Other", self.gm, user_id=self.other, x=1, y=1),
            "ally": battle.add_pin(sid, "ALLY", "Ally", self.gm, preset_initiative=1, x=2, y=3),
            "thug": battle.add_pin(sid, "ENEMY", "Thug", self.gm, preset_initiative=1, x=6, y=5),
            "brute": battle.add_pin(sid, "ENEMY", "Brute", self.gm, preset_initiative=1, x=7, y=4),
            "imp": battle.add_pin(sid, "ENEMY", "Imp", self.gm, preset_initiative=1, x=8, y=6),
            "ghost": battle.add_pin(sid, "ENEMY", "Ghost", self.gm, preset_initiative=1, hidden=True, x=7, y=6),
            "far": battle.add_pin(sid, "ENEMY", "Far", self.gm, preset_initiative=1, x=10, y=8),
            "down": battle.add_pin(sid, "ENEMY", "Down", self.gm, max_hp=10, hp=0, preset_initiative=1, x=4, y=4),
        }
        battle.set_fog(sid, self.gm, on=True, cells=[(x, y) for x in range(9) for y in range(10)])
        battle.start_battle(sid, self.gm)
        battle.roll_initiative_for_discord(RAIVA_DISCORD)
        battle.roll_initiative_for_discord(OTHER_DISCORD)
        for _ in range(12):
            if battle.session_state(sid, self.gm)["session"].get("turn_pin_id") == self.pins["raiva"]:
                break
            battle.next_turn(sid, self.gm)
        state = battle.session_state(sid, self.gm)
        self.assertEqual(state["session"]["phase"], "BATTLE")
        self.assertEqual(state["session"]["turn_pin_id"], self.pins["raiva"])
        battle.move_pin(self.pins["raiva"], 2, 6, self.raiva)               # one block spent

    def tearDown(self):
        self.temp.cleanup()

    # ------------------------------------------------------------- helpers
    def states(self):
        """GM's and Raiva's views (+ a barrier the board knows about)."""
        out = {}
        for name, viewer in (("gm", self.gm), ("raiva", self.raiva), ("other", self.other)):
            state = self.battle.session_state(self.session, viewer)
            state["session"]["effects"] = list(state["session"].get("effects") or []) + [
                {"id": 99, "name": "Muro", "kind": "BARREIRA", "cells": [[1, 6], [1, 7]], "owner_pin_id": 0}]
            out[name] = state
        return out

    def specs(self, state, pin):
        attacks = dict(pin.get("attacks") or {})
        attacks["(pick)"] = PICK_SOMEONE
        return attacks

    def board_for(self, state, viewer):
        board = BattleBoard()
        board.set_state(copy.deepcopy(state), viewer)
        return board

    def assert_same_reach(self, state, viewer):
        board = self.board_for(state, viewer)
        view = rules.view_of(state)
        for pin in state["pins"]:
            old = OldBoardRules(state)
            self.assertEqual(rules.can_move(pin, view.admin), old.can_move(pin), pin["name"])
            self.assertEqual(board.can_move(pin), old.can_move(pin))
            for on_turn in (True, False):
                self.assertEqual(rules.move_budget(pin, on_turn), old.move_budget(pin, on_turn))
                self.assertEqual(BattleBoard.move_budget(pin, on_turn), old.move_budget(pin, on_turn))
            for parity in (False, True):
                expected = old.reach_for(pin, with_parity=parity)
                self.assertEqual(rules.reach_for(state, pin, with_parity=parity), expected, pin["name"])
                self.assertEqual(board.reach_for(pin, with_parity=parity), expected, pin["name"])
            for selected in [None] + [other["id"] for other in state["pins"]]:
                old = OldBoardRules(state, selected_pin=selected)
                expected = (old.range_pin() or {}).get("id")
                self.assertEqual((rules.range_pin(state, selected) or {}).get("id"), expected)
                board.select_pin(selected)
                self.assertEqual((board.range_pin() or {}).get("id"), expected)
            for x in range(-1, view.cols + 1):
                for y in range(-1, view.rows + 1):
                    cell = (x, y) if 0 <= x < view.cols and 0 <= y < view.rows else None
                    self.assertEqual(rules.move_verdict(state, pin, cell), OldBoardRules(state).release(pin, cell),
                                     (pin["name"], cell))
        self.assertEqual(rules.barrier_cells(state), OldBoardRules(state).barrier_cells())
        self.assertEqual(rules.walk_tiles(state), OldBoardRules(state).walk_tiles())
        self.assertEqual(board.walk_tiles(), OldBoardRules(state).walk_tiles())

    def assert_same_aim(self, state, viewer, caster_names):
        board = self.board_for(state, viewer)
        view = rules.view_of(state)
        by_name = {pin["name"]: pin for pin in state["pins"]}
        for name in caster_names:
            caster = by_name[name]
            if caster["kind"] == "PLAYER":
                self.assertEqual(len(self.specs(state, caster)), len(ATTACKS) + 1)   # every shape is tried
            for key, spec in self.specs(state, caster).items():
                old = OldBoardRules(state, attack=(caster["id"], spec))
                board.set_attack(caster["id"], spec)
                valid = old.target_cells()
                self.assertEqual(rules.target_cells(state, caster, spec), valid, key)
                self.assertEqual(board.target_cells(), valid, key)
                for x in range(view.cols):
                    for y in range(view.rows):
                        old = OldBoardRules(state, attack=(caster["id"], spec), aim=(x, y))
                        board.aim = (x, y)
                        where = (name, key, (x, y))
                        expected = shot_key(old.preview())
                        self.assertEqual(shot_key(rules.preview(state, caster, spec, (x, y))), expected, where)
                        self.assertEqual(shot_key(board.preview()), expected, where)
                        hits = [pin["id"] for pin in old.area_targets()]
                        self.assertEqual([pin["id"] for pin in rules.area_targets(state, caster, spec, (x, y))],
                                         hits, where)
                        self.assertEqual([pin["id"] for pin in board.area_targets()], hits, where)
                        fire = old.can_fire_at((x, y))
                        self.assertEqual(rules.can_fire_at(state, caster, spec, (x, y)), fire, where)
                        self.assertEqual(board.can_fire_at((x, y)), fire, where)
                        reason = rules.fire_reason(state, caster, spec, (x, y))
                        self.assertEqual(reason == "", fire, (where, reason))
            board.set_attack(None, None)
        # no attack: nothing to aim
        self.assertIsNone(rules.preview(state, None, ATTACKS["tiro"], (1, 1)))
        self.assertEqual(rules.target_cells(state, None, ATTACKS["tiro"]), (set(), set()))
        self.assertFalse(rules.can_fire_at(state, None, ATTACKS["tiro"], (1, 1)))

    # --------------------------------------------------------------- tests
    def test_reach_matches_the_old_board_for_gm_and_players(self):
        states = self.states()
        self.assert_same_reach(states["gm"], self.gm)
        self.assert_same_reach(states["raiva"], self.raiva)
        self.assert_same_reach(states["other"], self.other)

    def test_aim_matches_the_old_board(self):
        states = self.states()
        self.assert_same_aim(states["raiva"], self.raiva, ["Raiva"])
        self.assert_same_aim(states["gm"], self.gm, ["Raiva", "Thug"])

    def test_reach_rules_on_the_board(self):
        """Today's answers, written down (walls, doors, water, pins, fog, barrier, budget)."""
        state = self.states()["raiva"]
        raiva = next(pin for pin in state["pins"] if pin["name"] == "Raiva")
        self.assertEqual((raiva["grid_x"], raiva["grid_y"]), (2, 6))
        speed = int(raiva["move_speed"])
        self.assertEqual(rules.move_budget(raiva, True), speed - 1)            # one block walked
        self.assertEqual(rules.move_budget(raiva, False), speed)
        origin, reach = rules.reach_for(state, raiva)
        self.assertEqual(origin, (2, 5))                                       # where the turn started
        self.assertNotIn((5, 5), reach)                                        # closed door
        self.assertNotIn((5, 3), reach)                                        # wall
        self.assertNotIn((1, 6), reach)                                        # barrier
        self.assertNotIn((2, 3), reach)                                        # the ally stands there
        self.assertNotIn((6, 5), reach)                                        # an enemy
        self.assertEqual(reach.get((3, 6)), 2)                                 # water costs 2
        self.assertIn((5, 6), reach)                                           # open door
        names = {pin["name"] for pin in state["pins"]}
        self.assertNotIn("Ghost", names)                                       # hidden
        self.assertNotIn("Far", names)                                         # in the fog
        self.assertNotIn("10,2", state["session"]["tiles"])                    # fogged wall unknown
        self.assertEqual(rules.range_pin(state, None)["id"], raiva["id"])      # its turn: range shown
        other = next(pin for pin in state["pins"] if pin["name"] == "Other")
        self.assertFalse(rules.can_move(other, False))
        self.assertEqual(rules.move_verdict(state, raiva, (5, 5)), ("TOO_FAR",
                         f"TOO FAR // {speed - 1} of {speed} blocks left this turn"))
        self.assertEqual(rules.move_verdict(state, raiva, (2, 7))[0], "MOVE")
        other_state = self.states()["other"]
        mine = next(pin for pin in other_state["pins"] if pin["name"] == "Other")
        self.assertEqual(rules.move_verdict(other_state, mine, (1, 2)), ("REQUEST", ""))
        self.assertEqual(rules.move_verdict(other_state, mine, (5, 2)), ("WAIT", ""))

    def test_aim_rules_on_the_board(self):
        state = self.states()["raiva"]
        raiva = next(pin for pin in state["pins"] if pin["name"] == "Raiva")
        ids = {pin["name"]: pin["id"] for pin in state["pins"]}
        spec = raiva["attacks"]["explosao"]
        shot = rules.preview(state, raiva, spec, (3, 4))
        self.assertTrue(shot["ok"])
        self.assertNotIn(ids["Down"], [pin["id"] for pin in shot["hits"]])   # down: never hit
        self.assertIn(ids["Ally"], [pin["id"] for pin in shot["hits"]])
        far = rules.preview(state, raiva, spec, (8, 6))
        self.assertFalse(far["ok"])
        self.assertIn("range", far["error"])
        self.assertFalse(rules.can_fire_at(state, raiva, spec, (8, 6)))
        self.assertIn("range", rules.fire_reason(state, raiva, spec, (8, 6)))
        # A plain die: any visible pin, or an empty tile (a guess); never a hidden one's id.
        pick = rules.PICK_SOMEONE
        self.assertTrue(rules.can_fire_at(state, raiva, pick, (6, 5)))
        self.assertEqual(rules.pick_target(state, raiva, (6, 5)), ids["Thug"])
        self.assertIsNone(rules.pick_target(state, raiva, (7, 6)))            # the hidden Ghost
        self.assertIsNone(rules.pick_target(state, raiva, (2, 6)))            # yourself
        self.assertIsNone(rules.pick_target(state, raiva, (4, 4)))            # down
        self.assertTrue(rules.can_fire_at(state, raiva, pick, (7, 6)))        # an empty tile: a guess

    def test_pick_someone_is_the_pc_constant(self):
        from app import qt_app
        self.assertEqual(clean_ability(qt_app.PICK_SOMEONE), clean_ability(PICK_SOMEONE))
        self.assertIs(qt_app.PICK_SOMEONE, rules.PICK_SOMEONE)

    # ------------------------------------------------------ service wrappers
    def test_service_reach_and_preview(self):
        sid, raiva = self.session, self.pins["raiva"]
        reach = self.battle.reach(sid, raiva, self.raiva)
        state = self.battle.session_state(sid, self.raiva)
        pin = next(p for p in state["pins"] if p["id"] == raiva)
        origin, cells = rules.reach_for(state, pin)
        self.assertEqual(reach["pin_id"], raiva)
        self.assertEqual(reach["origin"], list(origin))
        self.assertEqual(sorted((x, y, cost) for x, y, cost in reach["cells"]),
                         sorted((x, y, cost) for (x, y), cost in cells.items()))
        self.assertTrue(reach["movable"])
        self.assertTrue(reach["shown"])
        self.assertEqual(reach["budget"], rules.move_budget(pin, True))
        # the GM may ask for any pin; another player may not ask for Raiva's
        self.assertEqual(self.battle.reach(sid, raiva, self.gm)["pin_id"], raiva)
        with self.assertRaises(PermissionError):
            self.battle.reach(sid, raiva, self.other)
        with self.assertRaises(PermissionError):
            self.battle.preview(sid, raiva, "explosao", (3, 4), self.other)
        with self.assertRaisesRegex(ValueError, "Pin not found"):
            self.battle.reach(sid, self.pins["ghost"], self.raiva)            # hidden: not in the view
        with self.assertRaisesRegex(ValueError, "Pin not found"):
            self.battle.reach(sid, 999999, self.raiva)

        answer = self.battle.preview(sid, raiva, "explosao", (3, 4), self.raiva)
        spec = pin["attacks"]["explosao"]
        valid, blocked = rules.target_cells(state, pin, spec)
        self.assertEqual(answer["valid"], sorted([x, y] for x, y in valid))
        self.assertEqual(answer["blocked"], sorted([x, y] for x, y in blocked))
        shot = rules.preview(state, pin, spec, (3, 4))
        self.assertTrue(answer["can_fire"])
        self.assertEqual(answer["reason"], "")
        self.assertTrue(answer["shot"]["ok"])
        self.assertEqual(answer["shot"]["area"], sorted([x, y] for x, y in shot["area"]))
        self.assertEqual([hit["id"] for hit in answer["shot"]["hits"]], [p["id"] for p in shot["hits"]])
        self.assertEqual(answer["aim"], [3, 4])
        # out of range: a reason, nothing to fire
        answer = self.battle.preview(sid, raiva, "explosao", (8, 6), self.raiva)
        self.assertFalse(answer["can_fire"])
        self.assertIn("range", answer["reason"])
        # no aim yet: the tiles only
        answer = self.battle.preview(sid, raiva, "sopro", None, self.raiva)
        self.assertIsNone(answer["shot"])
        self.assertTrue(answer["valid"])
        # a die without an attack shape: pick someone; the hidden Ghost never shows
        answer = self.battle.preview(sid, raiva, "soco", (7, 6), self.raiva)
        self.assertTrue(answer["can_fire"])
        self.assertIsNone(answer["target"])
        self.assertEqual([hit["id"] for hit in answer["shot"]["hits"]], [])
        answer = self.battle.preview(sid, raiva, "soco", (6, 5), self.raiva)
        self.assertEqual(answer["target"], self.pins["thug"])
        with self.assertRaisesRegex(ValueError, "attack"):
            self.battle.preview(sid, raiva, "nope", (3, 4), self.raiva)
        # the JSON layer can send it as is
        from app.mobile import routes
        import json
        json.dumps(routes.jsonable(self.battle.preview(sid, raiva, "corrente", (6, 5), self.raiva)))
        json.dumps(routes.jsonable(self.battle.reach(sid, raiva, self.raiva)))


if __name__ == "__main__":
    unittest.main()

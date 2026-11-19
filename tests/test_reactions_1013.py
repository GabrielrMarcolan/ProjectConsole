"""10.13 step 8: ACERTO + DANO on every attack, and the reactions
(ESQUIVA / BLOQUEIO / CONTRA-ATAQUE) against it."""
import tempfile
import unittest
from pathlib import Path

from app import reactions as rx
from app.battle import BattleService
from app.database import LSHDatabase
from app.fichas import SheetService, attack_info
from app.operations import OperationService

OperationService.require_mission = False


class _Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        value = self.values.pop(0)
        assert low <= value <= high, (value, low, high)
        return value


class ReactionMathTests(unittest.TestCase):
    def test_values_and_damage(self):
        attrs = {"vigor": 2, "tecnica": 3}
        dodge = rx.defense(rx.ESQUIVA, attrs, {}, None, _Dice(15))          # VIGOR test 15: +5
        self.assertEqual(dodge["value"], 8 + 3 + 5)
        block = rx.defense(rx.BLOQUEIO, attrs, {"bloqueio": 3}, None, _Dice(14))   # 14 < 15
        self.assertEqual(block["value"], 8 + 2 + 3)
        self.assertEqual(rx.defense(rx.CONTRA, attrs, {}, None, None)["value"], 8 + 5 // 2)
        self.assertEqual(rx.outcome(rx.ESQUIVA, 12, 12, 9, attrs, {}), (True, 0))         # a tie: defender
        self.assertEqual(rx.outcome(rx.ESQUIVA, 11, 12, 9, attrs, {}), (False, 9))
        self.assertEqual(rx.outcome(rx.BLOQUEIO, 13, 12, 9, attrs, {}), (True, 9 // 2 - 2))
        self.assertEqual(rx.outcome(rx.BLOQUEIO, 11, 12, 9, attrs, {}), (False, 9 - (1 + 1)))
        self.assertEqual(rx.outcome(rx.BLOQUEIO, 11, 12, 2, attrs, {"bloqueio_falha": 1}), (False, 1))   # min 1
        self.assertEqual(rx.outcome(rx.CONTRA, 20, 12, 9, attrs, {}), (True, 9))          # takes the hit
        self.assertEqual(rx.outcome(rx.ESQUIVA, 20, 12, -4, attrs, {}), (True, -4))       # healing untouched
        self.assertEqual(rx.parse_reaction("Bloqueio"), rx.BLOQUEIO)
        with self.assertRaises(ValueError):
            rx.parse_reaction("fugir")

    def test_flanking_needs_opposite_sides(self):
        me = {"id": 1, "kind": "PLAYER", "grid_x": 3, "grid_y": 3}
        left = {"id": 2, "kind": "ENEMY", "grid_x": 2, "grid_y": 3, "hp": 5}
        right = {"id": 3, "kind": "ENEMY", "grid_x": 4, "grid_y": 3, "hp": 5}
        above = {"id": 4, "kind": "ENEMY", "grid_x": 3, "grid_y": 2, "hp": 5}
        self.assertEqual({p["id"] for p in rx.flankers(me, [me, left, right])}, {2, 3})
        self.assertEqual(rx.flankers(me, [me, left, above]), [])                 # not opposite
        self.assertEqual(rx.flankers(me, [me, left, {**right, "hp": 0}]), [])    # down: doesn't count
        self.assertEqual(rx.flankers(me, [me, left, {**right, "kind": "ALLY"}]), [])

    def test_acerto_bonus_from_research(self):
        self.assertEqual(rx.acerto_bonus({"dt_poder": 3, "dt_distancia": 2}, "poder", True), 5)
        self.assertEqual(rx.acerto_bonus({"dt_poder": 3, "dt_distancia": 2}, "arma", False), 0)


class ReactionBattleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "react.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.kai = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        self.zed = self.db.create_user("zed", "Zed", "secure-password-789", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.kai, "42", self.gm)
        self.sheets.set_discord_id(self.zed, "43", self.gm)
        self.kai_sheet = self.sheets.create_sheet("Kai", 2, 2, 1, 1, self.kai)          # VIDA 30
        self.zed_sheet = self.sheets.create_sheet("Zed", 1, 3, 1, 1, self.zed)          # VIDA 20
        self.sheets.update_sheet(self.kai_sheet, self.kai, custom_dice={
            "soco": {"expr": "1d6", "acerto": "1d20+VIGOR"}})
        self.sheets.update_sheet(self.zed_sheet, self.zed, custom_dice={"faca": {"expr": "1d4", "categoria": "arma"}})
        OperationService(self.db).start_operation("Op", [self.kai, self.zed], self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def live(self, *dice):
        """Kai (15) acts, then Zed (10), then Thug (1, no ficha)."""
        self.battle = BattleService(self.db, rng=_Dice(15, 10, *dice))
        self.session = self.battle.create_session("Docas", 10, 8, self.gm)
        self.kai_pin = self.battle.add_pin(self.session, "PLAYER", "Kai", self.gm, sheet_id=self.kai_sheet)
        self.zed_pin = self.battle.add_pin(self.session, "PLAYER", "Zed", self.gm, sheet_id=self.zed_sheet)
        self.thug = self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, max_hp=20, preset_initiative=1)
        self.battle.start_battle(self.session, self.gm)
        self.battle.roll_initiative_for_discord("42")
        self.battle.roll_initiative_for_discord("43")

    def vida(self, sheet_id):
        return self.sheets.get_sheet(sheet_id, self.gm)["data"]["vida_atual"]

    def hp(self, pin_id):
        state = self.battle.session_state(self.session, self.gm)
        return next(p for p in state["pins"] if p["id"] == pin_id)["hp"]

    def log(self):
        return "\n".join(self.battle.session_state(self.session, self.gm)["session"]["log"])

    def test_ficha_keeps_the_acerto_formula_and_type(self):
        data = self.sheets.get_sheet(self.kai_sheet, self.gm)["data"]
        self.assertEqual(data["dados"]["custom"]["soco"], {"expr": "1d6", "modo": "quantitativo", "acerto": "1d20+VIGOR"})
        self.assertEqual(attack_info(data, "soco")["expr"], "1d20+2")
        zed = self.sheets.get_sheet(self.zed_sheet, self.gm)["data"]
        self.assertEqual((attack_info(zed, "faca")["acerto"], attack_info(zed, "faca")["category"]), ("1d20", "arma"))
        with self.assertRaises(ValueError):
            self.sheets.update_sheet(self.kai_sheet, self.kai, custom_dice={"x": {"expr": "1d6", "acerto": "lots"}})
        with self.assertRaises(ValueError):
            self.sheets.update_sheet(self.kai_sheet, self.kai, custom_dice={"x": {"expr": "1d6", "categoria": "magia"}})

    def test_attack_first_then_damage(self):
        self.live(17, 4)                                    # ACERTO 17 is rolled BEFORE the DANO 4
        pin = next(p for p in self.battle.session_state(self.session, self.kai)["pins"] if p["id"] == self.kai_pin)
        self.assertEqual(pin["dice_info"]["soco"], {"acerto": "1d20+2", "dano": "1d6", "categoria": "fisico",
                                                    "cura": False})
        self.assertEqual(pin["attribute_dice"]["vigor"], "3d20")
        roll = self.battle.damage_roll(self.kai_pin, "soco", self.thug, self.gm)
        self.assertEqual((roll["acerto"], roll["total"]), (19, 4))
        self.assertTrue(roll["text"].startswith("🎯 ACERTO 19 (1d20+2) → "))
        damage = next(e for e in self.battle.claim_events(self.gm, limit=50) if e["kind"] == "DAMAGE")
        self.assertEqual(damage["payload"]["acerto"], 19)

    def test_gm_attack_waits_for_the_players_dodge(self):
        # Garra: ACERTO 1d20+2 (10) = 12 first, then DANO 2d4 (3+3). Kai's VIGOR test 3d20: 15 -> ESQUIVA 15.
        self.live(10, 3, 3, 15, 2, 3,
                  5, 2, 2)                                          # 2nd Garra: no reaction left
        waiting = self.battle.npc_attack(self.thug, self.kai_pin, "Garra", "1d20+2", "2d4", self.gm)
        self.assertEqual((waiting["acerto"], waiting["total"], waiting["waiting"]), (12, 6, True))
        self.assertEqual(self.vida(self.kai_sheet), 30)                   # nothing yet
        mine = self.battle.session_state(self.session, self.kai)["reactions"]
        self.assertEqual([(r["attacker"], r["acerto"]) for r in mine], [("Thug", 12)])
        self.assertEqual(mine[0]["options"]["ESQUIVA"]["value"], 10)     # 8 + TÉCNICA 2, before the test
        self.assertNotIn("total", mine[0])                                # the damage stays secret
        self.assertEqual(self.battle.session_state(self.session, self.zed)["reactions"], [])
        with self.assertRaises(PermissionError):
            self.battle.react(mine[0]["id"], "esquiva", self.zed)         # not Zed's to answer
        done = self.battle.react(mine[0]["id"], "esquiva", self.kai)
        self.assertEqual((done["venceu"], done["dano"], done["applied"]), (True, 0, True))
        self.assertEqual(self.vida(self.kai_sheet), 30)
        self.assertIn("Kai: ESQUIVA 15 vs ACERTO 12 — works · damage 6 → 0", self.log())
        again = self.battle.npc_attack(self.thug, self.kai_pin, "Garra", "1d20+2", "2d4", self.gm)
        self.assertFalse(again["waiting"])                                # one reaction per round
        self.assertEqual(self.vida(self.kai_sheet), 26)
        for _ in range(3):                                                # back to Kai's turn: reaction again
            self.battle.next_turn(self.session, self.gm)
        with self.db.connect() as con:
            used = con.execute("SELECT reactions_used FROM battle_pins WHERE id=?", (self.kai_pin,)).fetchone()[0]
        self.assertEqual(used, 0)
        with self.db.connect() as con:
            kinds = [row["kind"] for row in con.execute("SELECT kind FROM battle_events ORDER BY id").fetchall()]
        self.assertIn("REACT", kinds)
        self.assertIn("REACTION", kinds)

    def test_player_hits_an_npc_and_the_gm_blocks_for_it(self):
        # soco: DANO 1d6 (6), ACERTO 1d20+VIGOR (9+2 = 11). Thug blocks: TÉCNICA 1d20 (16) -> 8+0+5 = 13.
        self.live(9, 6, 16)                                  # ACERTO 9, DANO 6, block test 16
        roll = self.battle.damage_roll(self.kai_pin, "soco", self.thug, self.kai)
        self.assertEqual((roll["pending"], roll["acerto"]), (True, 11))
        request = self.battle.pending_requests(self.gm)[0]
        self.assertEqual(request["payload"]["reacao"]["quem"], "MESTRE")
        self.assertEqual(self.battle.session_state(self.session, self.kai)["reactions"], [])
        self.battle.resolve_damage_request(request["id"], True, self.gm, reaction="BLOQUEIO")
        self.assertEqual(self.hp(self.thug), 20 - 6 // 2)
        self.assertIn("Thug: BLOQUEIO 13 vs ACERTO 11 — works · damage 6 → 3", self.log())

    def test_player_vs_player_counter_attack(self):
        # Kai's soco on Zed: DANO 4, ACERTO 5+2 = 7. Zed CONTRA: 8 + (1+3)/2 = 10 -> strikes back, faca 1d4 = 3.
        self.live(5, 4, 3)                                   # ACERTO 5, DANO 4, strike back 3
        roll = self.battle.damage_roll(self.kai_pin, "soco", self.zed_pin, self.kai)
        request_id = roll["request_id"]
        with self.assertRaisesRegex(ValueError, "Pick the attack"):
            self.battle.react(request_id, "contra", self.zed)
        done = self.battle.react(request_id, "contra", self.zed, counter_key="faca")
        self.assertEqual((done["venceu"], done["dano"], done["contra"]["total"], done["applied"]), (True, 4, 3, False))
        self.assertEqual(self.vida(self.zed_sheet), 20)                   # a player's attack: the GM accepts
        self.battle.resolve_damage_request(request_id, True, self.gm)
        self.assertEqual((self.vida(self.zed_sheet), self.vida(self.kai_sheet)), (16, 27))
        self.assertIn("Zed strikes back at Kai with faca: 3 damage", self.log())

    def test_flanked_loses_the_reaction_on_a_failed_tecnica_test(self):
        # Garra 1d4 (4), ACERTO 1d20 (10). Kai flanked: TÉCNICA 3d20 (3, 4, 5) < 10 -> no ESQUIVA.
        self.live(10, 4, 3, 4, 5)
        brute = self.battle.add_pin(self.session, "ENEMY", "Brute", self.gm, max_hp=10, preset_initiative=2)
        self.battle.move_pin(self.kai_pin, 3, 3, self.gm)
        self.battle.move_pin(self.thug, 2, 3, self.gm)
        self.battle.move_pin(brute, 4, 3, self.gm)
        self.battle.npc_attack(self.thug, self.kai_pin, "Garra", "1d20", "1d4", self.gm)
        request = self.battle.session_state(self.session, self.kai)["reactions"][0]
        done = self.battle.react(request["id"], "esquiva", self.kai)
        self.assertEqual((done["usada"], done["dano"]), ("NENHUMA", 4))
        self.assertEqual(done["flanco"]["dt"], 10)
        self.assertEqual(self.vida(self.kai_sheet), 26)
        self.assertIn("is flanked by", self.log())

    def test_hidden_attacker_and_the_gm_not_waiting(self):
        self.live(7, 2, 9, 3)                                # ACERTO first, then DANO, twice
        self.battle.update_pin(self.thug, self.gm, hidden=True)
        hit = self.battle.npc_attack(self.thug, self.kai_pin, "Tiro", "1d20", "1d4", self.gm)
        self.assertFalse(hit["waiting"])                                  # can't react to what you can't see
        self.assertEqual(self.vida(self.kai_sheet), 28)
        self.battle.update_pin(self.thug, self.gm, hidden=False)
        self.battle.npc_attack(self.thug, self.kai_pin, "Tiro", "1d20", "1d4", self.gm)
        request = self.battle.pending_requests(self.gm)[0]
        self.assertEqual(request["kind"], "ATTACK")
        self.battle.resolve_damage_request(request["id"], True, self.gm)  # the GM doesn't wait: no reaction
        self.assertEqual(self.vida(self.kai_sheet), 25)
        self.assertIn("Kai doesn't react", self.log())

    def test_reacting_from_discord(self):
        self.live(10, 4, 20, 1, 1)                                        # VIGOR test 20: ESQUIVA 15
        with self.assertRaisesRegex(ValueError, "Nenhum ataque"):
            self.battle.react_for_discord("42", "esquiva")
        self.battle.npc_attack(self.thug, self.kai_pin, "Garra", "1d20", "1d4", self.gm)
        done = self.battle.react_for_discord("42", "esquiva")
        self.assertEqual((done["label"], done["venceu"], done["applied"]), ("Garra", True, True))


if __name__ == "__main__":
    unittest.main()


class ReactionPerkTests(ReactionBattleTests):
    """Step 9: research that changes reactions."""

    def grant(self, key):
        from app.research import ResearchService
        ResearchService(self.db).grant_research(self.kai, key, self.gm)
        data = self.sheets.get_sheet(self.kai_sheet, self.gm)["data"]
        self.sheets.adjust_stats(self.kai_sheet, self.gm, vida=data["vida_atual"], vontade=data["forca_vontade"],
                                 absolute=True)                                     # full FV: no regen roll

    def place(self):
        self.battle.move_pin(self.kai_pin, 3, 3, self.gm)
        self.battle.move_pin(self.thug, 2, 3, self.gm)

    def at(self, pin_id):
        pin = next(p for p in self.battle.session_state(self.session, self.gm)["pins"] if p["id"] == pin_id)
        return pin["grid_x"], pin["grid_y"]

    def waiting(self):
        return self.battle.session_state(self.session, self.kai)["reactions"]

    def test_reacao_instintiva_dodges_without_rolling_and_steps_away(self):
        self.grant("neu_instintiva")
        self.live(10, 3, 3, 4, 2, 2)                    # ACERTO 10 / Garra 6; then 4 / 4 with no reaction left
        self.place()
        self.battle.npc_attack(self.thug, self.kai_pin, "Garra", "1d20", "2d4", self.gm)
        mine = self.waiting()[0]
        self.assertEqual([p["key"] for p in mine["perks"]], ["neu_instintiva"])
        with self.assertRaisesRegex(ValueError, "ESQUIVA or BLOQUEIO"):
            self.battle.react(mine["id"], "contra", self.kai, counter_key="soco", perks=["neu_instintiva"])
        done = self.battle.react(mine["id"], "esquiva", self.kai, perks=["neu_instintiva"])
        self.assertEqual((done["venceu"], done["dano"], self.at(self.kai_pin)), (True, 0, (4, 3)))
        self.assertIn("works without rolling (Reação Instintiva", self.log())
        options = {o["key"]: o for o in self.battle.perk_options(self.kai_pin, self.kai)}
        self.assertEqual(options["neu_instintiva"]["left"], 0)                    # 1x por batalha
        self.battle.npc_attack(self.thug, self.kai_pin, "Garra", "1d20", "2d4", self.gm)
        self.assertEqual(self.vida(self.kai_sheet), 26)

    def test_reacao_instintiva_block_pushes_the_attacker(self):
        self.grant("neu_instintiva")
        self.live(10, 3, 3)
        self.place()
        self.battle.npc_attack(self.thug, self.kai_pin, "Garra", "1d20", "2d4", self.gm)
        done = self.battle.react(self.waiting()[0]["id"], "bloqueio", self.kai, perks=["neu_instintiva"])
        self.assertEqual((done["dano"], self.at(self.thug)), (6 // 2 - 2, (1, 3)))
        self.assertEqual(self.vida(self.kai_sheet), 29)

    def test_processamento_second_reaction_costs_fv_and_consciencia_total_sees_hidden(self):
        self.grant("neu_percepcao")                     # + Processamento Acelerado on the way
        self.live(10, 4, 1, 1, 1,                       # 1st: ESQUIVA 8+2 = 10 vs 10, a tie: works
                  15, 4, 20, 1, 1,                      # 2nd: BLOQUEIO 8+2+5 = 15 vs 15: works
                  9, 3)                                 # 3rd: no reaction left
        self.battle.update_pin(self.thug, self.gm, hidden=True)
        self.battle.npc_attack(self.thug, self.kai_pin, "Garra", "1d20", "1d4", self.gm)
        self.assertEqual(len(self.waiting()), 1)        # hidden, but Consciência Total reacts
        self.battle.react(self.waiting()[0]["id"], "esquiva", self.kai)
        fv = self.sheets.get_sheet(self.kai_sheet, self.gm)["data"]["forca_vontade_atual"]
        self.battle.npc_attack(self.thug, self.kai_pin, "Garra", "1d20", "1d4", self.gm)
        self.assertTrue(self.waiting()[0]["second"])
        done = self.battle.react(self.waiting()[0]["id"], "bloqueio", self.kai)
        self.assertEqual((done["segunda"], done["dano"]), (True, 0))
        self.assertEqual(self.sheets.get_sheet(self.kai_sheet, self.gm)["data"]["forca_vontade_atual"], fv - 2)
        self.battle.npc_attack(self.thug, self.kai_pin, "Garra", "1d20", "1d4", self.gm)
        self.assertEqual(self.waiting(), [])
        self.assertEqual(self.vida(self.kai_sheet), 27)

    def test_calculo_instantaneo_adds_3_once(self):
        self.live(12, 4, 1, 1, 1)
        self.battle.npc_attack(self.thug, self.kai_pin, "Garra", "1d20", "1d4", self.gm)
        with self.assertRaisesRegex(ValueError, "isn't available"):
            self.battle.react(self.waiting()[0]["id"], "esquiva", self.kai, perks=["neu_calculo"])
        self.grant("neu_calculo")
        done = self.battle.react(self.waiting()[0]["id"], "esquiva", self.kai, perks=["neu_calculo"])
        self.assertEqual((done["defesa"]["value"], done["venceu"]), (8 + 2 + 3, True))   # 10 alone loses to 12
        options = {o["key"]: o for o in self.battle.perk_options(self.kai_pin, self.kai)}
        self.assertEqual(options["neu_calculo"]["left"], 0)


class ReactionPanelQtTests(unittest.TestCase):
    """The player's REACT! box and the GM's NPC reaction picker."""

    @classmethod
    def setUpClass(cls):
        import os
        import sys
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from PySide6.QtWidgets import QApplication
        cls.application = QApplication.instance() or QApplication([])

    def test_react_buttons_and_gm_picker(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QPushButton
        from qt_app import MainWindow
        from test_qt_battle_fichas_messenger import _player_auth
        from test_qt_app import _Auth
        reaction = {"id": 9, "attacker": "Thug", "target": "Kai", "target_pin_id": 7, "label": "Garra",
                    "acerto": 13, "acerto_expr": "1d20+3", "counter_dice": ["soco"],
                    "options": {"ESQUIVA": {"value": 11}, "BLOQUEIO": {"value": 10}, "CONTRA": {"value": 10}}}
        window = MainWindow(_player_auth())
        try:
            window._show_reactions({"reactions": [reaction]})
            self.assertFalse(window.battle_react_box.isHidden())
            buttons = {b.text(): b for b in window.battle_react_list.findChildren(QPushButton)}
            self.assertIn("💨 ESQUIVA 11 (+5 if VIGOR test ≥ 15)", buttons)
            with patch.object(window, "_run") as run:
                buttons["🔁 CONTRA 10"].click()
                self.assertEqual(run.call_args.args[2], "REACTING #9")
            window._show_reactions({"reactions": []})
            self.assertTrue(window.battle_react_box.isHidden())
        finally:
            window.close()
        window = MainWindow(_Auth())
        try:
            request = {"id": 5, "target_pin_id": 3}
            picker = window._gm_reaction_picker(request, {"pins": [{"id": 3, "name": "Thug"}]})   # no ficha
            combo = next(child for child in picker["widget"].children() if hasattr(child, "findData")
                         and child.findData("CONTRA") >= 0)
            self.assertEqual(picker["values"](), {})                                     # none
            combo.setCurrentIndex(combo.findData("CONTRA"))
            self.assertEqual(picker["values"](), {"reaction": "CONTRA", "counter_amount": 0})
            text = window._reaction_text({"acerto": {"total": 11, "expr": "1d20+2"}, "estado": "AGUARDANDO",
                                          "quem": "JOGADOR"}, "Kai")
            self.assertIn("waiting for Kai's reaction", text)
        finally:
            window.close()

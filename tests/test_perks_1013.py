"""10.13: research perks applied by the app (main ficha + battle)."""
import random
import tempfile
import unittest
from pathlib import Path

from app.battle import BattleService
from app.database import LSHDatabase
from app.fichas import SheetService, dice_for, ficha_rules
from app.operations import OperationService
from app.perks import AUTO, MESTRE, PEDIDO, PERKS, is_applied, perk_totals
from app.research import RESEARCH_NODES, ResearchService

OperationService.require_mission = False


class _Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        value = self.values.pop(0)
        assert low <= value <= high, (value, low, high)
        return value


class PerkTableTests(unittest.TestCase):
    def test_every_research_node_has_a_perk_entry(self):
        keys = {node[0] for node in RESEARCH_NODES}
        self.assertEqual(set(PERKS), keys)
        self.assertTrue(all(perk["tipo"] in (AUTO, PEDIDO, MESTRE) for perk in PERKS.values()))

    def test_replacing_perks_take_the_best_not_the_sum(self):
        totals = perk_totals([("pod_estimulo", ""), ("pod_amplificacao", ""), ("bio_recuperacao", ""),
                              ("bio_eficiencia", ""), ("bio", ""), ("bsh", "")])
        self.assertEqual(totals["dano_poder"], 2)                       # +2 replaces +1
        self.assertEqual(totals["cura_fim"], [2, "2d4+VIGOR*2"])         # (10.15: Recuperação has no end heal)
        self.assertEqual((totals["vida"], totals["fv"]), (7, 2))         # sums
        self.assertTrue(is_applied("bio") and is_applied("bio_recuperacao") and not is_applied("bio_tecidos"))
        self.assertTrue(is_applied("bio_osseo"))                         # 10.16: the player's own button


class PerksOnTheFichaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "perks.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.kai = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.kai, "42", self.gm)
        self.main = self.sheets.create_sheet("Kai", 2, 2, 1, 1, self.kai)          # ★ (the first)
        self.alt = self.sheets.create_sheet("Alt", 0, 0, 0, 0, self.kai)
        self.research = ResearchService(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def data(self, sheet_id):
        return self.sheets.get_sheet(sheet_id, self.gm)["data"]

    def grant(self, key, choice=None):
        self.research.grant_research(self.kai, key, self.gm, choice)

    def test_vida_fv_and_movement_go_onto_the_main_ficha_only(self):
        self.grant("bio_otimizacao")                       # bio +4, cadeira +6, +1 MOVIMENTO
        self.grant("bsh_genetica")                         # bsh +3 VIDA +2 FV, genética +5 FV
        main = self.data(self.main)
        self.assertEqual((main["vida"], main["forca_vontade"], main["movimento"]), (30 + 13, 20 + 7, 6))
        self.assertIn("+13 VIDA", ficha_rules(main)["research"])
        self.assertEqual(self.data(self.alt)["pesquisa"], {})
        self.sheets.set_principal(self.alt, self.kai)      # the perks move with the star
        self.assertEqual(self.data(self.main)["vida"], 30)
        self.assertEqual(self.data(self.alt)["vida"], 10 + 13)

    def test_no_perk_levels_an_attribute_up(self):
        self.grant("bio_muscular")                         # bio +4, cadeira +6, 13 VIDA per VIGOR
        data = self.data(self.main)
        self.assertEqual((data["atributos"]["vigor"], data["vida"]), (2, 10 + 26 + 10))
        self.assertEqual(ficha_rules(data, 4)["attribute_caps"]["vigor"], 4)
        with self.assertRaisesRegex(ValueError, "pick the attribute"):
            self.grant("bsh_hereditario")
        self.grant("bsh_hereditario", "mente")             # MENTE rolls one die more
        data = self.data(self.main)
        self.assertEqual((data["atributos"]["mente"], dice_for(data, "mente")[1], data["forca_vontade"]),
                         (1, "3d20", 20 + 2 + 5))            # bsh +2, genética +5 FV; MENTE still 1
        self.grant("bio_mutacional")                       # 12 pontos max, +1 now
        rules = ficha_rules(self.data(self.main))
        self.assertEqual((rules["power_points"], rules["power_total_cap"]), (2, 12))
        self.grant("bio_mutacional")                       # already done: no second point
        self.assertEqual(ficha_rules(self.data(self.main))["power_points"], 2)

    def test_test_bonuses_go_into_the_attribute_dice(self):
        self.grant("neu_interface")                        # +2 TÉCNICA
        data = self.data(self.main)
        self.assertEqual(dice_for(data, "tecnica")[1], "3d20+2")
        self.assertEqual(data["dados"]["tecnica"]["expr"], "3d20+2")   # stored: the bot rolls it too
        self.grant("bsh_expressao")                        # +2 on the highest (VIGOR and TÉCNICA tie at 2)
        data = self.data(self.main)
        self.assertEqual((dice_for(data, "vigor")[1], dice_for(data, "tecnica")[1], dice_for(data, "mente")[1]),
                         ("3d20+2", "3d20+4", "2d20"))

    def test_pod_expansao_gives_a_point_and_raises_the_caps(self):
        self.grant("pod_expansao")
        rules = ficha_rules(self.data(self.main))
        self.assertEqual((rules["power_points"], rules["power_total_cap"], rules["power_per_type"]), (2, 11, 4))

    def test_revoke_takes_the_perks_away(self):
        self.grant("bio_cadeira")
        self.research.revoke_research(self.kai, "bio", self.gm)
        self.assertEqual((self.data(self.main)["vida"], self.data(self.main)["pesquisa"]), (30, {}))

    def test_research_follows_the_discord_link(self):
        self.grant("bio")
        self.sheets.set_discord_id(self.kai, "", self.kai)  # unlinked: the ficha isn't theirs any more
        self.assertEqual(self.data(self.main)["vida"], 30)
        self.sheets.set_discord_id(self.kai, "42", self.gm)
        self.assertEqual(self.data(self.main)["vida"], 34)


class PerksInBattleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "battle.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.kai = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.kai, "42", self.gm)
        self.sheet = self.sheets.create_sheet("Kai", 2, 2, 1, 2, self.kai)
        research = ResearchService(self.db)
        for key in ("neu_reflexos", "bio_recuperacao", "bio_metabolismo"):
            research.grant_research(self.kai, key, self.gm)
        OperationService(self.db).start_operation("Op", [self.kai], self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def test_initiative_fv_regen_and_healing_after_the_battle(self):
        ResearchService(self.db).grant_research(self.kai, "bio_eficiencia", self.gm)
        battle = BattleService(self.db, rng=_Dice(12, 1, 2, 3, 4))   # 1: turn-start regen (FV 20 of 25)
        session = battle.create_session("Docas", 8, 8, self.gm)
        pin = battle.add_pin(session, "PLAYER", "Kai", self.gm, sheet_id=self.sheet)
        battle.add_pin(session, "ENEMY", "Thug", self.gm, max_hp=20, preset_initiative=1)
        battle.start_battle(session, self.gm)
        battle.roll_initiative_for_discord("42")                       # 12 + 2 (Reflexos)
        state = battle.session_state(session, self.gm)
        mine = next(p for p in state["pins"] if p["id"] == pin)
        self.assertEqual((mine["roll"], mine["initiative"]), (12, 14))
        self.sheets.adjust_stats(self.sheet, self.gm, vida=5, vontade=5, absolute=True)
        with self.db.connect() as con:
            events = []
            battle._regen_fv(con, session, battle._pin(con, pin), events)       # 1d2 (2) + NÚCLEO/2 (1) + 1
        self.assertEqual(self.sheets.get_sheet(self.sheet, self.gm)["data"]["forca_vontade_atual"], 9)
        battle.end_battle(session, self.gm)          # Eficiência 2d4 (3+4) + 2 × VIGOR 2, + VIGOR (Recuperação)
        data = self.sheets.get_sheet(self.sheet, self.gm)["data"]
        self.assertEqual(data["vida_atual"], 5 + 7 + 4 + 2)
        self.assertEqual(data["forca_vontade_atual"], 9 + data["forca_vontade"] // 2)   # + half the max FV


class UsarPerkTests(unittest.TestCase):
    """Situational perks: the player asks, the GM approves or denies."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "usar.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.kai = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        self.other = self.db.create_user("zed", "Zed", "secure-password-789", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.kai, "42", self.gm)
        self.sheet = self.sheets.create_sheet("Kai", 2, 2, 1, 2, self.kai)
        research = ResearchService(self.db)
        for key in ("bsh_selecao", "bio_estrutural"):     # 1x por batalha; no limit (situational part)
            research.grant_research(self.kai, key, self.gm)
        OperationService(self.db).start_operation("Op", [self.kai, self.other], self.gm)
        self.battle = BattleService(self.db, rng=_Dice(12, 1, 1, 1, 1))
        self.session = self.battle.create_session("Docas", 8, 8, self.gm)
        self.pin = self.battle.add_pin(self.session, "PLAYER", "Kai", self.gm, sheet_id=self.sheet)
        self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, max_hp=20, preset_initiative=1)

    def tearDown(self):
        self.temp.cleanup()

    def test_ask_approve_and_the_once_per_battle_limit(self):
        with self.assertRaisesRegex(ValueError, "during a battle"):
            self.battle.request_perk(self.pin, "bsh_selecao", "", self.kai)
        self.battle.start_battle(self.session, self.gm)
        options = {option["key"]: option for option in self.battle.perk_options(self.pin, self.kai)}
        self.assertEqual(set(options), {"bsh_selecao", "bio_estrutural"})
        self.assertEqual((options["bsh_selecao"]["limit"], options["bsh_selecao"]["left"]), ("1x por batalha", 1))
        self.assertIsNone(options["bio_estrutural"]["left"])
        with self.assertRaises(PermissionError):
            self.battle.perk_options(self.pin, self.other)
        # A test bonus: the GM approves it (10.19: then +3 goes on the next VIGOR roll).
        asked = self.battle.request_perk(self.pin, "bio_estrutural", "resisting the blast", self.kai, choice="vigor")
        self.assertTrue(asked["pending"])
        request = self.battle.pending_requests(self.gm)[0]
        self.assertEqual((request["kind"], request["label"]), ("PERK", "Aprimoramento Estrutural"))
        self.assertEqual(self.battle.resolve_damage_request(asked["request_id"], True, self.gm), "APPROVED")
        self.assertIn("Kai uses Aprimoramento Estrutural: resisting the blast (approved by the GM)",
                      "\n".join(self.battle.session_state(self.session, self.gm)["session"]["log"]))
        with self.db.connect() as con:
            kinds = [row["kind"] for row in con.execute("SELECT kind FROM battle_events").fetchall()]
        self.assertIn("PERK", kinds)
        # Seleção Genética: the app applies it (10.19), 1x per battle.
        with self.assertRaisesRegex(ValueError, "haven't rolled"):
            self.battle.request_perk(self.pin, "bsh_selecao", "", self.kai, choice="rolagem")
        self.battle.rng = random.Random(3)                       # (the fixed dice above are used up)
        self.battle.roll_for_pin(self.pin, "vigor", self.kai)
        used = self.battle.request_perk(self.pin, "bsh_selecao", "", self.kai, choice="rolagem")
        self.assertFalse(used["pending"])
        self.assertIn("rerolled", used["text"])
        with self.assertRaisesRegex(ValueError, "already used"):
            self.battle.request_perk(self.pin, "bsh_selecao", "", self.kai, choice="rolagem")
        denied = self.battle.request_perk(self.pin, "bio_estrutural", "", self.kai)       # no limit
        self.assertIsNone(self.battle.resolve_damage_request(denied["request_id"], False, self.gm))
        again = self.battle.request_perk(self.pin, "bio_estrutural", "", self.kai)
        self.assertTrue(again["pending"])
        self.battle.end_battle(self.session, self.gm)                  # a new battle: 1x again
        self.battle.start_battle(self.session, self.gm)
        options = {option["key"]: option for option in self.battle.perk_options(self.pin, self.kai)}
        self.assertEqual(options["bsh_selecao"]["left"], 1)

    def test_options_come_in_skill_tree_order(self):
        self.battle.start_battle(self.session, self.gm)
        options = self.battle.perk_options(self.pin, self.kai)
        self.assertEqual([(o["key"], o["tree"], o["tier"]) for o in options],
                         [("bio_estrutural", "bio", 3), ("bsh_selecao", "bsh", 3)])
        self.assertEqual(options[0]["tree_name"], "Bioengenharia Experimental")

    def test_perk_on_discord(self):
        tree = self.battle.discord_perks("42")
        done = {node["key"]: node for node in tree["nodes"] if node["done"]}
        self.assertEqual(set(done), {"bio", "bio_cadeira", "bio_estrutural", "bsh", "bsh_genetica", "bsh_selecao"})
        self.assertEqual((done["bsh_selecao"]["kind"], done["bio"]["kind"]), ("USAR", "AUTO"))
        self.assertEqual(len(tree["nodes"]), 75)   # 10.23: back to 5 x 15
        self.assertIsNone(tree["battle"])                                   # not fighting yet
        self.assertIsNone(self.battle.discord_perks("999"))                 # no LSH account
        with self.assertRaisesRegex(ValueError, "não está numa batalha"):
            self.battle.request_perk_for_discord("42", "bsh_selecao")
        self.battle.start_battle(self.session, self.gm)
        tree = self.battle.discord_perks("42")
        self.assertEqual((tree["battle"]["pin"], len(tree["battle"]["options"])), ("Kai", 2))
        asked = self.battle.request_perk_for_discord("42", "bio_estrutural", "vigor falling")
        self.assertEqual((asked["pending"], asked["pin"]), (True, "Kai"))
        payload = self.battle.pending_requests(self.gm)[0]["payload"]
        self.assertEqual((payload["note"], payload["teste"]), ("vigor falling", "vigor"))
        with self.assertRaisesRegex(ValueError, "Ligue sua conta"):
            self.battle.request_perk_for_discord("999", "bsh_selecao")

    def test_only_researched_situational_perks_on_the_main_ficha(self):
        self.battle.start_battle(self.session, self.gm)
        with self.assertRaisesRegex(ValueError, "isn't researched"):
            self.battle.request_perk(self.pin, "bio_tecidos", "", self.kai)
        with self.assertRaisesRegex(ValueError, "isn't researched"):
            self.battle.request_perk(self.pin, "bsh", "", self.kai)        # AUTO: nothing to ask
        alt = self.sheets.create_sheet("Alt", 0, 0, 0, 0, self.kai)
        self.sheets.set_principal(alt, self.kai)                           # perks moved to Alt
        self.assertEqual(self.battle.perk_options(self.pin, self.kai), [])


if __name__ == "__main__":
    unittest.main()

"""10.19 (order.txt): the perks do what they say (the app applies them),
the new ✨ USAR PERK window, and battle-session flows around them."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sandbox  # noqa: E402,F401
from perk_checks_1013 import Env  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.perks import PERKS, PEDIDO, TEST_BONUS, USE_SPECS, battle_mode  # noqa: E402
from app.qt_perks import PerkDialog, eligible  # noqa: E402
from app.research import ResearchService  # noqa: E402


class TableTests(unittest.TestCase):
    def test_every_battle_perk_has_an_automatic_use(self):
        """No perk used in battle is left only to the GM, but Aprimoramento de Poder (decided with the GM)."""
        for key, perk in PERKS.items():
            if perk["tipo"] == PEDIDO:
                self.assertIn(battle_mode(key), ("ALVO", "DIRETO", "REACAO", "TESTE"), key)
        self.assertEqual(PERKS["pod_aplicacao"]["tipo"], "MESTRE")


class SessionFlowTests(unittest.TestCase):
    def test_perks_come_back_in_a_new_battle_and_nothing_is_left_over(self):
        env = Env(["pod_eficiencia", "cel_adaptacao", "cel_orgaos", "bsh_ambiental", "bio_estrutural"])
        try:
            fight = env.battle()
            kai = env.kai_pin
            fight.request_perk(kai, "pod_eficiencia", "", env.kai)
            fight.request_perk(kai, "cel_adaptacao", "", env.kai)
            fight.request_perk(kai, "cel_orgaos", "", env.kai, target_pin_id=env.ally)
            fight.request_perk(kai, "bsh_ambiental", "", env.kai, choice="PELE")
            asked = fight.request_perk(kai, "bio_estrutural", "", env.kai, choice="vigor")
            fight.resolve_damage_request(asked["request_id"], True, env.gm)
            with self.assertRaisesRegex(ValueError, "already used"):
                fight.request_perk(kai, "pod_eficiencia", "", env.kai)
            fight.end_battle(env.session, env.gm)
            state = fight.session_state(env.session, env.gm)
            for pin in state["pins"]:
                self.assertEqual([c["name"] for c in pin["conditions"] if c["name"] in
                                  ("SIMBIOSE", "PELE TÉRMICA")], [], pin["name"])
            with env.db.connect() as con:
                self.assertEqual(fight._flags(fight._pin(con, kai)), {})          # toxina, free power, +3...
            fight.start_battle(env.session, env.gm)
            options = {o["key"]: o for o in fight.perk_options(kai, env.kai)}
            self.assertEqual(options["pod_eficiencia"]["left"], 1)                   # 1x per battle: back
        finally:
            env.close()

    def test_reaction_perks_stay_in_the_react_box_but_calculo_also_gives_a_test(self):
        env = Env(["neu_calculo", "neu_instintiva"])
        try:
            fight = env.battle()
            with self.assertRaisesRegex(ValueError, "REACT!"):
                fight.request_perk(env.kai_pin, "neu_instintiva", "", env.kai)
            asked = fight.request_perk(env.kai_pin, "neu_calculo", "", env.kai, choice="técnica")
            self.assertTrue(asked["pending"])
            fight.resolve_damage_request(asked["request_id"], True, env.gm)
            options = {o["key"]: o for o in fight.perk_options(env.kai_pin, env.kai)}
            self.assertEqual(options["neu_calculo"]["left"], 1)          # the reaction's 1x is still there
            roll = fight.roll_for_pin(env.kai_pin, "tecnica", env.kai)
            self.assertIn("+3", roll["expr"])
            self.assertNotIn("+3", fight.roll_for_pin(env.kai_pin, "tecnica", env.kai)["expr"])   # once
        finally:
            env.close()

    def test_discord_words(self):
        env = Env(["cel", "cel_biologica", "bsh_ambiental"])
        try:
            fight = env.battle()
            fight._spend_action = lambda *_args, **_kwargs: None    # (several actions in one turn)
            fight.adjust_hp(env.ally, -8, env.gm)
            before = env.hp(env.ally)
            fight.request_perk(env.kai_pin, "cel", "Ally 2", env.kai)                 # '!perk engenharia | Ally 2'
            self.assertEqual(env.hp(env.ally), before + 2)
            fight.add_condition(env.kai_pin, "CEGO", 2, env.gm)
            fight.request_perk(env.kai_pin, "cel_biologica", "kai CEGO", env.kai)
            self.assertEqual(env.pin(env.kai_pin)["conditions"], [])
            fight.request_perk(env.kai_pin, "bsh_ambiental", "filtros", env.kai)
            self.assertIn("FILTROS", [c["name"] for c in env.pin(env.kai_pin)["conditions"]])
        finally:
            env.close()

    def test_a_deleted_link_and_immunity(self):
        env = Env(["cel_orgaos", "cel_patogenos", "cel_atmosferica"])
        try:
            fight = env.battle()
            fight._spend_action = lambda *_args, **_kwargs: None    # (several actions in one turn)
            fight.request_perk(env.kai_pin, "cel_patogenos", "", env.kai, target_pin_id=env.ally)
            fight.request_perk(env.kai_pin, "cel_atmosferica", "", env.kai, target_pin_id=env.ally)
            self.assertNotIn("ENVENENADO", [c["name"] for c in env.pin(env.ally)["conditions"]])   # immune
            self.assertIn("ENVENENADO", [c["name"] for c in env.pin(env.kai_pin)["conditions"]])
            fight.request_perk(env.kai_pin, "cel_orgaos", "", env.kai, target_pin_id=env.ally)
            fight.delete_pin(env.kai_pin, env.gm)                              # the one linked leaves
            before = env.hp(env.ally)
            fight.npc_attack(env.thug, env.ally, "Garra", "30", "6", env.gm)
            env.gm_reacts()
            self.assertEqual(before - env.hp(env.ally), 6)                     # all of it, no crash
        finally:
            env.close()

    def test_no_vida_thrown_away(self):
        """10.19.1: Engenharia Celular on an ally at full VIDA took yours for nothing."""
        env = Env(["cel"])
        try:
            fight = env.battle()
            before = env.hp(env.kai_pin)
            with self.assertRaisesRegex(ValueError, "full VIDA"):
                fight.request_perk(env.kai_pin, "cel", "", env.kai, target_pin_id=env.ally, amount=5)
            self.assertEqual(env.hp(env.kai_pin), before)
            fight.adjust_hp(env.ally, -2, env.gm)
            fight.request_perk(env.kai_pin, "cel", "", env.kai, target_pin_id=env.ally, amount=5)
            self.assertEqual(env.hp(env.kai_pin), before - 2)                  # only what it could take
        finally:
            env.close()

    def test_discord_messages_say_what_happened(self):
        """10.19.2: app-applied perks aren't 'aprovado pelo mestre', Pele de Aço isn't a rolled block,
        a condition says where it came from."""
        import json
        from app.discord_webhooks import build_battle_payload
        env = Env(["bsh_resistencia", "cel_atmosferica", "bio_estrutural"])
        try:
            fight = env.battle()
            fight.request_perk(env.kai_pin, "cel_atmosferica", "", env.kai, target_pin_id=env.thug)
            asked = fight.request_perk(env.kai_pin, "bio_estrutural", "x", env.kai, choice="vigor")
            fight.resolve_damage_request(asked["request_id"], True, env.gm)
            fight.add_condition(env.ally, "CEGO", 2, env.gm, origem="granada de luz")
            fight.npc_attack(env.thug, env.kai_pin, "Garra", "11", "6", env.gm)
            item = fight.session_state(env.session, env.kai)["reactions"][0]
            fight.react(item["id"], "bloqueio", env.kai, perks=["bsh_resistencia"])
            with env.db.connect() as con:
                rows = con.execute("SELECT kind, payload_json FROM battle_events WHERE kind IN "
                                   "('PERK','CONDITION','REACTION') ORDER BY id").fetchall()
            texts = [build_battle_payload({"kind": row["kind"], "payload": json.loads(row["payload_json"])})
                     ["embeds"][0]["description"] for row in rows]
            perks = [text for text in texts if "usou" in text]
            self.assertNotIn("aprovado", perks[0])                              # Nuvem de Esporos: the app
            self.assertIn("aprovado pelo mestre", perks[1])                      # the GM approved the +3
            self.assertTrue(any("CEGO" in text and "de **granada de luz**" in text for text in texts))
            self.assertTrue(any("ENVENENADO" in text and "de **Kai**" in text for text in texts))
            steel = next(text for text in texts if "Pele de Aço" in text)
            self.assertIn("sem rolar", steel)
            self.assertNotIn("ACERTO", steel)
        finally:
            env.close()

    def test_an_unknown_on_hit_condition_is_refused(self):
        """10.19.3: ON HIT 'ENVENEADO' (a typo) did nothing in battle, silently."""
        env = Env()
        try:
            dice = dict(env.data()["dados"]["custom"])
            dice["toxina"] = {"expr": "1d4", "condicao": "ENVENEADO 2"}
            with self.assertRaisesRegex(ValueError, "no condition called ENVENEADO"):
                env.sheets.update_sheet(env.kai_sheet, env.kai, custom_dice=dice)
            dice["toxina"]["condicao"] = "ENVENENADO 2"
            env.sheets.update_sheet(env.kai_sheet, env.kai, custom_dice=dice)        # a real one: fine
            fight = env.battle()
            with self.assertRaisesRegex(ValueError, "no condition called"):
                fight.set_npc_attacks(env.thug, [{"nome": "Ferrão", "dano": "2", "condicao": "VENENO 2"}], env.gm)
            with self.assertRaisesRegex(ValueError, "no condition called"):
                fight.npc_attack(env.thug, env.ally, "Ferrão", "30", "2", env.gm, condicao="VENENO 2")
            fight.save_condition_type("VENENO", {"efeito": "DANO", "fixo": 1}, env.gm)      # the GM makes it
            fight.npc_attack(env.thug, env.ally, "Ferrão", "30", "2", env.gm, condicao="VENENO 2")
        finally:
            env.close()

    def test_the_ficha_lists_every_research_effect(self):
        """10.19.3: the PESQUISA line (FICHAS, !ficha) left out the battle effects."""
        from app.fichas import normalize_ficha
        from app.perks import PERKS, perk_totals, summary
        everything = perk_totals([(key, "raio" if key == "pod_alternativa" else "vigor") for key in PERKS])
        text = summary(everything)
        for words in ("de dano com poderes", "dano físico recebido", "aura de cura", "Intensidade", "névoa",
                      "através de paredes", "empurrões", "veneno e gás"):
            self.assertIn(words, text)
        old = normalize_ficha({"pesquisa": {"dano_arma": 2, "resumo": "an old, shorter line"}})
        self.assertEqual(old["pesquisa"]["resumo"], "+2 de dano com armas")                # worked out again

    def test_closing_a_database_twice(self):
        env = Env()
        try:
            env.db.close()
            env.db.close()                                   # (exit hook + logout: no error)
        finally:
            env.close()

    def test_nobody_down_uses_perks(self):
        env = Env(["pod_multi"])
        try:
            fight = env.battle()
            fight.adjust_hp(env.kai_pin, -999, env.gm)
            with self.assertRaisesRegex(ValueError, "down"):
                fight.request_perk(env.kai_pin, "pod_multi", "", env.kai)
        finally:
            env.close()

    def test_intensidade_picked_later(self):
        env = Env()
        try:
            research = ResearchService(env.db)
            with env.db.connect() as con:          # researched before 10.19: no power picked
                con.execute("INSERT INTO user_research(user_id,node_key,status,ops_left,data_spent,started_at,"
                            "completed_at,choice) VALUES(?,?,'DONE',0,0,'x','x','')", (env.kai, "pod_alternativa"))
            node = next(n for n in research.research_state(env.kai)["nodes"] if n["node_key"] == "pod_alternativa")
            self.assertEqual(node["choice"], "")
            self.assertEqual(research.research_state(env.kai)["ficha"]["poderes"], ["bomba", "raio"])
            research.set_choice(env.kai, "pod_alternativa", "raio")
            self.assertEqual(env.data()["pesquisa"]["intensidade"], "raio")
            with self.assertRaisesRegex(ValueError, "only the GM"):
                research.set_choice(env.kai, "pod_alternativa", "bomba")
            research.set_choice(env.kai, "pod_alternativa", "bomba", env.gm)
            self.assertEqual(env.data()["pesquisa"]["intensidade"], "bomba")
        finally:
            env.close()


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.env = Env(["cel", "bsh_resistencia", "bsh_ambiental", "cel_estrutural", "bio_estrutural"])
        self.fight = self.env.battle()
        state = self.fight.session_state(self.env.session, self.env.kai)
        self.pins = state["pins"]
        self.me = next(p for p in self.pins if p["id"] == self.env.kai_pin)
        self.dialog = PerkDialog(None, self.me, self.fight.perk_options(self.env.kai_pin, self.env.kai), self.pins)

    def tearDown(self):
        self.dialog.close()
        self.env.close()

    def pick(self, key):
        for index in range(self.dialog.listing.count()):
            item = self.dialog.listing.item(index)
            if item.data(0x0100) == key:
                self.dialog.listing.setCurrentItem(item)
                return
        self.fail(key)

    def test_targets_and_the_answer(self):
        self.pick("cel")
        names = [self.dialog.target_box.itemText(i) for i in range(self.dialog.target_box.count())]
        self.assertEqual(names, ["Ally"])                                   # next to Kai, same side
        self.assertTrue(self.dialog.use.isEnabled())
        self.dialog.amount.setValue(2)
        self.dialog._accept()
        self.assertEqual(self.dialog.result_args(), {"key": "cel", "target": self.env.ally, "choice": None,
                                                     "amount": 2, "note": ""})

    def test_what_cant_be_used_says_why(self):
        self.pick("bsh_resistencia")
        self.assertFalse(self.dialog.use.isEnabled())
        self.assertIn("REACT!", self.dialog.why.text())
        self.pick("cel_estrutural")                                         # nobody is down
        self.assertFalse(self.dialog.use.isEnabled())
        self.assertIn("Nobody fits", self.dialog.why.text())
        self.pick("bio_estrutural")
        self.assertEqual(self.dialog.use.text(), "ASK THE GM")
        self.pick("bsh_ambiental")
        self.assertEqual(len(self.dialog.choice_group.buttons()), 4)

    def test_eligible_rules(self):
        me = {"id": 1, "kind": "PLAYER", "grid_x": 2, "grid_y": 2}
        pins = [me, {"id": 2, "kind": "ENEMY", "grid_x": 3, "grid_y": 2, "state": "HURT"},
                {"id": 3, "kind": "ALLY", "grid_x": 2, "grid_y": 3, "state": "DEFEATED"},
                {"id": 4, "kind": "PLAYER", "grid_x": 7, "grid_y": 7, "state": "INTACT"}]
        ids = lambda kind: [pin["id"] for pin in eligible(kind, me, pins)]   # noqa: E731
        self.assertEqual(ids("INIMIGO"), [2])
        self.assertEqual(ids("ALIADO"), [3, 4])
        self.assertEqual(ids("ALIADO_ADJ"), [3])
        self.assertEqual(ids("ALIADO_OU_VOCE"), [1, 3])
        self.assertEqual(ids("CAIDO"), [3])
        self.assertEqual(ids("QUALQUER"), [1, 2, 3])


if __name__ == "__main__":
    unittest.main()

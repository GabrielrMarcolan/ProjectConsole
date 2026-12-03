"""11.0.7: bugs found reading the D&D code (each test failed before its fix)."""
import _sandbox  # noqa: F401
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import channel  # noqa: E402
from systems.dnd5e import combat, content, equipment, rules  # noqa: E402
from test_dnd5e_battle import DRAGON, GOBLIN, Base, Dice  # noqa: E402
import test_dnd5e_battle as fixtures  # noqa: E402

TOUGH = {**GOBLIN, "ca": 5, "pv": 200, "pv_dados": ""}


def sheet(**data):
    return rules.normalize({"classes": [{"classe": "guerreiro", "nivel": 1}], **data})


class RulesTests(unittest.TestCase):
    def test_one_advantage_cancels_any_number_of_disadvantages(self):
        small = sheet(raca="gnomo", exaustao=3, inventario=[{**equipment.make("espada_grande"), "equipado": True}])
        self.assertEqual(rules.roll(small, "ataque", "Espada grande", "vantagem", Dice(10, 3, 3))["modo"], "normal")
        armor = sheet(exaustao=1, inventario=[{**equipment.make("placas"), "equipado": True}])
        self.assertEqual(rules.roll(armor, "pericia", "furtividade", "vantagem", Dice(10))["modo"], "normal")

    def test_exhaustion_is_in_every_saving_throw(self):
        tired = sheet(exaustao=3, magias=[{"nome": "Bênção", "circulo": 1, "concentracao": True}], concentracao="Bênção")
        self.assertFalse(rules.concentration_save(tired, 5, Dice(15, 3))["manteve"])
        dying = sheet(exaustao=3, pv_atual=0)
        self.assertEqual(rules.death_save(dying, Dice(15, 3))["natural"], 3)

    def test_odd_data(self):
        self.assertEqual(sheet(ataques=[{"nome": "X", "atributo": []}])["ataques"][0]["atributo"], "for")
        self.assertEqual(content.normalize("antecedente", {"nome": "X", "pericias": [[], "arcanismo"]})["pericias"], ["arcanismo"])

    def test_the_speed_takes_half_metres(self):
        self.assertEqual(rules.derived(sheet(deslocamento=10.5))["deslocamento"], 10.5)
        own = {"racas": {"x_lesma": {"nome": "Lesma", "deslocamento": 1.5}}}
        slow = sheet(raca="x_lesma", proprias=own, inventario=[{**equipment.make("placas"), "equipado": True}],
                     atributos={"for": 8})
        self.assertGreaterEqual(rules.derived(slow)["deslocamento"], 0)

    def test_a_spell_keeps_its_own_class_when_edited_again(self):
        from qt_dnd_content import ContentDialog
        data = content.normalize("magia", {"nome": "Z", "classes": ["x_xama", "mago"]})
        values = {"nome": "Z", "classes": ContentDialog.flat("magia", "Z", data)["classes"]}
        self.assertEqual(ContentDialog.unflat("magia", values, data)["classes"], ["mago", "x_xama"])

    def test_a_number_typed_wrong_is_no_crash(self):
        from qt_dnd_lists import FormDialog
        self.assertEqual(FormDialog._bonuses("for +-5, des 3", rules.ABILITIES), {"des": 3})


@unittest.skipUnless(channel.is_dev(), "D&D 5e is in dev builds only")
class HuntTests(Base):
    def condition(self, pin_id, *names):
        with self.db.connect() as con:
            con.execute("UPDATE battle_pins SET conditions_json=? WHERE id=?",
                        (json.dumps([{"name": name} for name in names]), pin_id))

    def mage(self, *spells, **data):
        self.fight(TOUGH, classes=[{"classe": "mago", "nivel": 5}], atributos={"int": 16, "con": 14, "des": 14},
                   magias=[{"preparada": True, **spell} for spell in spells], **data)

    def test_rays_with_nobody_to_hit(self):
        self.mage({"nome": "Luzes", "circulo": 0, "raios": 3},
                  {"nome": "Chuva", "circulo": 1, "raios": 3, "dano": "1d4", "forma": "esfera", "tamanho": 3, "alcance_m": 30})
        self.battle.cast(self.lia, "Luzes", self.ana)
        self.dice(1, 1, 1)
        self.battle.cast(self.lia, "Chuva", self.gm, aim=(18, 10))

    def test_the_caster_does_not_hear_of_hidden_pins(self):
        self.mage({"nome": "Bola", "circulo": 3, "save": "des", "meio": True, "dano": "2d6", "tipo_dano": "fogo",
                   "forma": "esfera", "tamanho": 6, "alcance_m": 45})
        self.battle.update_pin(self.foe, self.gm, hidden=True)
        self.put(self.foe, 12, 5)
        self.dice(2, 2, 3)
        result = self.battle.cast(self.lia, "Bola", self.ana, aim=(13, 5))
        self.assertLess(self.pin(self.foe)["hp"], 200)                          # (it was there)
        self.assertNotIn("Monstro", result["texto"])
        self.assertEqual(result["dano"], 0)

    def test_a_natural_20_against_death_gives_the_turn_back(self):
        self.fight(TOUGH)
        self.battle.apply(self.lia, "dano", 12, self.gm)
        self.battle.next_turn(self.session, self.gm)
        self.battle.next_turn(self.session, self.gm)
        self.dice(20)
        self.battle.death_save(self.lia, self.ana)
        pin = self.pin(self.lia)
        self.assertEqual((pin["hp"], pin["dnd"]["turno"]["acao"], pin["move_left"]), (1, False, 6))
        self.dice(10, 4)
        self.battle.attack(self.lia, "Espada longa", self.foe, self.ana)

    def test_the_second_hand_keeps_a_negative_modifier(self):
        self.fight(TOUGH, atributos={"for": 6, "des": 8, "con": 14},
                   inventario=[{**equipment.make("clava"), "equipado": True}])
        self.dice(15, 3)
        self.assertEqual(self.battle.attack(self.lia, "Clava", self.foe, self.ana)["dano"], 1)
        self.dice(15, 3)
        self.assertEqual(self.battle.attack(self.lia, "Clava", self.foe, self.ana, secundaria=True)["dano"], 1)

    def test_a_players_save_feels_the_conditions(self):
        self.fight(TOUGH)
        self.condition(self.lia, "PARALISADO")
        with self.assertRaisesRegex(ValueError, "automática"):
            self.battle.check(self.lia, "save", "des", self.ana)
        self.condition(self.lia, "IMPEDIDO")
        self.dice(15, 3)
        self.assertEqual(self.battle.check(self.lia, "save", "des", self.ana)["total"], 5)
        self.condition(self.lia)
        self.dice(15)
        self.assertEqual(self.battle.check(self.lia, "save", "des", self.ana)["total"], 17)

    def test_poisoned_with_advantage_is_a_normal_check(self):
        self.fight(TOUGH)
        data = self.data()
        data["exaustao"] = 1
        self.sheets.update(self.sheet["id"], data, self.gm, self.sheets.get(self.sheet["id"], self.gm)["version"])
        self.condition(self.lia, "ENVENENADO")
        self.dice(11)
        self.assertEqual(self.battle.check(self.lia, "atributo", "for", self.ana, "vantagem")["total"], 14)

    def test_an_opportunity_attack_is_melee(self):
        self.fight(TOUGH, hero_first=False)
        self.battle.move_pin(self.foe, 9, 5, self.gm)
        self.assertEqual(self.pin(self.lia)["dnd"]["oportunidades"], [self.foe])
        with self.assertRaisesRegex(ValueError, "corpo a corpo"):
            self.battle.attack(self.lia, "Arco longo", self.foe, self.ana, reacao=True)
        self.dice(15, 4)
        self.battle.attack(self.lia, "Espada longa", self.foe, self.ana, reacao=True)

    def test_a_touch_spell_on_the_paralysed_is_critical(self):
        self.mage({"nome": "Toque", "circulo": 0, "escala": False, "ataque": True, "dano": "1d8", "tipo_dano": "necrótico",
                   "alcance_m": 1.5})
        self.condition(self.foe, "PARALISADO")
        self.dice(10, 10, 5, 6)
        self.assertEqual(self.battle.cast(self.lia, "Toque", self.ana, alvos=[self.foe])["dano"], 11)

    def test_a_typed_hp_is_that_hp(self):
        self.fight(TOUGH)
        self.battle.apply(self.lia, "temp", 10, self.gm)
        self.battle.update_pin(self.lia, self.gm, hp=5)
        self.assertEqual(self.pin(self.lia)["hp"], 5)
        self.battle.update_pin(self.lia, self.gm, hp_delta=-3)                    # (damage: the temporary ones first)
        self.assertEqual((self.pin(self.lia)["hp"], self.data()["pv_temp"]), (5, 7))

    def test_scales_are_not_ammunition(self):
        self.fight(TOUGH, inventario=[{**equipment.make("funda"), "equipado": True}, {"nome": "Balança de mercador", "qtd": 1}])
        self.put(self.foe, 9, 5)
        self.dice(15, 2)
        self.battle.attack(self.lia, "Funda", self.foe, self.ana)
        self.assertEqual(self.data()["inventario"][1]["qtd"], 1)
        found = [name for name in ("Flechas", "Flecha", "Flechas (20)", "Flecha +1", "Flecha de prata", "Flecha Assassina",
                                   "Balança", "Balas de funda") if combat.is_ammunition(name, "flecha")
                 or combat.is_ammunition(name, "bala")]
        self.assertEqual(found, ["Flechas", "Flecha", "Flechas (20)", "Flecha +1", "Flecha de prata", "Balas de funda"])

    def test_the_exhausted_roll_initiative_with_disadvantage(self):
        hero = self.hero(exaustao=1)
        pin = self.battle.add_sheet(self.session, hero["id"], self.gm)
        self.battle.start_battle(self.session, self.gm)
        self.dice(15, 3)
        self.battle.roll_initiative(pin, self.ana)
        self.assertEqual(self.pin(pin)["initiative"], 5)

    def test_someone_who_cannot_act_does_not_disturb_the_archer(self):
        self.fight(TOUGH)
        kind = self.bestiary.save("Outro", TOUGH, self.gm)
        self.dice(5)
        far = self.battle.add_monsters(self.session, kind["name"], self.gm)[0]
        self.put(far, 12, 6)
        self.condition(self.foe, "INCAPACITADO")
        self.dice(15, 2)
        self.assertEqual(self.battle.attack(self.lia, "Arco longo", far, self.ana, cobertura="")["modo"], "normal")

    def test_a_deleted_sheet_takes_its_picture(self):
        hero = self.hero()
        self.sheets.set_image(hero["id"], "iVBORw0KGgo=", self.ana)
        self.sheets.delete(hero["id"], self.ana)
        with self.db.connect() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) AS n FROM system_content WHERE kind='imagem'").fetchone()["n"], 0)


@unittest.skipUnless(channel.is_dev(), "D&D 5e is in dev builds only")
class HuntPageTests(Base):
    setUpClass = fixtures.PageTests.__dict__["setUpClass"]
    _window = fixtures.PageTests._window

    def test_a_text_action_is_used_at_once(self):
        self.fight(DRAGON, hero_first=False)
        window = self._window(self.gm, "ADMIN")
        window.refresh_sessions()
        window._show_battle_pin(self.foe)
        panel = window.dnd_panel
        panel.start_attack(next(a for a in panel.pin["dnd"]["ataques"] if a["nome"] == "Rugido"))
        self.assertFalse(window.battle_board.aiming())
        self.assertIn("usa Rugido", panel.result_label.text())

    def test_a_dagger_makes_opportunity_attacks_and_is_thrown(self):
        self.fight(TOUGH, hero_first=False, inventario=[{**equipment.make("adaga"), "equipado": True}])
        self.battle.move_pin(self.foe, 9, 5, self.gm)
        window = self._window(self.ana)
        window._live_battle_changed({"id": self.session, "title": "Caverna"})
        window.load_session_state(self.session)
        window._show_battle_pin(None)
        panel = window.dnd_panel
        self.assertEqual(panel.reactions.count(), 1)
        panel.start_attack(panel.pin["dnd"]["ataques"][0])                      # (and is thrown)
        self.assertEqual(window.battle_board.attack[1]["alcance"], 12)

    def _editing(self):
        made = self.hero(exaustao=2)
        window = self._window(self.ana)
        view = window.fichas_view
        view._show(self.sheets.list(self.ana))
        view.texts["notas"].setPlainText("minhas notas")
        self.assertTrue(view._dirty)
        return made, view

    def test_damage_while_editing_does_not_undo_the_gms_change(self):
        made, view = self._editing()
        data = self.sheets.get(made["id"], self.gm)["data"]
        data["atributos"]["for"] = 20
        self.sheets.update(made["id"], data, self.gm, made["version"])
        view.amount.setValue(3)
        view._vitals("dano")
        with patch("qt_app.QMessageBox.warning", create=True), patch("qt_app.QMessageBox.critical", create=True):
            view.save()
        self.assertEqual(self.sheets.get(made["id"], self.gm)["data"]["atributos"]["for"], 20)

    def test_a_rest_while_editing_is_kept(self):
        made, view = self._editing()
        view._rest("longo")
        view.save()
        data = self.sheets.get(made["id"], self.gm)["data"]
        self.assertEqual((data["exaustao"], data["notas"]), (1, "minhas notas"))

    def test_the_speed_is_typed_in_half_metres(self):
        _made, view = self._editing()
        view.numbers["deslocamento"].setValue(10.5)
        self.assertEqual(view.collect()["deslocamento"], 10.5)


if __name__ == "__main__":
    unittest.main()

"""11.1 Phase 3c: the D&D bestiary and battles on the shared board."""
import _sandbox  # noqa: F401
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import channel  # noqa: E402
import systems  # noqa: E402
from battle import BattleService  # noqa: E402
from database import LSHDatabase  # noqa: E402
from systems.dnd5e import combat, equipment, monsters, rules  # noqa: E402
from systems.dnd5e.battle import DndBattleService  # noqa: E402
from systems.dnd5e.content import Bestiary  # noqa: E402
from systems.dnd5e.sheets import SheetService  # noqa: E402


class Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        value = self.values.pop(0)
        assert low <= value <= high, (low, value, high)
        return value


GOBLIN = {"tamanho": "Pequeno", "tipo": "humanoide", "ca": 15, "pv": 7, "pv_dados": "2d6", "deslocamento": 9, "nd": "1/4",
          "atributos": {"for": 8, "des": 14, "con": 10, "int": 10, "sab": 8, "car": 8},
          "acoes": [{"nome": "Cimitarra", "bonus": 4, "alcance_m": 1.5, "dano": "1d6+2", "tipo_dano": "cortante"},
                    {"nome": "Arco curto", "bonus": 4, "alcance_m": 24, "alcance_longo": 96, "dano": "1d6+2",
                     "tipo_dano": "perfurante"}]}
DRAGON = {"ca": 18, "pv": 150, "nd": "10", "deslocamento": 12, "imunidades": "fogo", "imune_condicoes": ["caído"],
          "atributos": {"for": 20, "des": 10, "con": 18}, "saves": {"des": 4},
          "acoes": [{"nome": "Sopro", "save": "des", "cd": 15, "meio": True, "dano": "4d6", "tipo_dano": "fogo",
                     "forma": "cone", "tamanho": 9, "recarga": 5, "condicao": "caído", "rodadas": 1},
                    {"nome": "Mordida", "bonus": 10, "alcance_m": 3, "dano": "2d10+5", "tipo_dano": "perfurante",
                     "dano2": "2d6", "tipo_dano2": "fogo"},
                    {"nome": "Rugido", "descricao": "Todos ouvem."}]}


class PureTests(unittest.TestCase):
    def test_stat_blocks(self):
        block = monsters.normalize(GOBLIN)
        self.assertEqual(monsters.normalize(block), block)
        d = monsters.numbers(block)
        self.assertEqual((d["ca"], d["iniciativa"], d["quadrados"], d["xp"], d["proficiencia"]), (15, 2, 6, 50, 2))
        self.assertEqual(monsters.numbers(monsters.normalize({"nd": "17"}))["proficiencia"], 6)
        self.assertEqual(monsters.roll_hp(block, Dice(3, 4)), 7)
        self.assertEqual(monsters.roll_hp(monsters.normalize({"pv": 9, "pv_dados": "x"})), 9)
        self.assertEqual(monsters.numbers(monsters.normalize(DRAGON))["saves"]["des"], 4)
        for junk in (None, [], {"acoes": "x", "atributos": 3, "nd": [], "resistencias": 5},
                     {"acoes": [None, {"nome": ""}, {"nome": "A", "bonus": "x"}, {"nome": "a"}], "deslocamento": float("nan")}):
            made = monsters.normalize(junk)
            self.assertEqual(monsters.normalize(made), made)
            monsters.numbers(made)

    def test_attack_modes(self):
        def mode(mine=(), theirs=(), far=1, ranged=False, **extra):
            return combat.attack_mode("normal", set(mine), set(theirs), far, ranged, **extra)[0]
        self.assertEqual(mode(), "normal")
        self.assertEqual(mode(["CEGO"]), "desvantagem")
        self.assertEqual(mode(["INVISÍVEL"]), "vantagem")
        self.assertEqual(mode([], ["PARALISADO"]), "vantagem")
        self.assertEqual(mode([], ["CAÍDO"], 1), "vantagem")
        self.assertEqual(mode([], ["CAÍDO"], 5, True), "desvantagem")
        self.assertEqual(mode(["CEGO"], ["CEGO"]), "normal")                # (they cancel out)
        self.assertEqual(mode(ranged=True, hostile_near=True), "desvantagem")
        self.assertEqual(mode(long_range=True, helped=True), "normal")
        self.assertEqual(mode(exhaustion=3), "desvantagem")
        self.assertIsNone(combat.save_mode("normal", {"PARALISADO"}, "des"))
        self.assertEqual(combat.save_mode("normal", {"PARALISADO"}, "sab"), "normal")
        self.assertEqual(combat.save_mode("normal", set(), "des", dodging=True), "vantagem")

    def test_typed_damage(self):
        self.assertEqual(combat.typed_damage(9, "fogo", ["fogo"]), (4, "resistente"))
        self.assertEqual(combat.typed_damage(9, "fogo", [], ["fogo"]), (18, "vulnerável"))
        self.assertEqual(combat.typed_damage(9, "fogo", [], [], ["fogo"])[0], 0)
        self.assertEqual(combat.typed_damage(9, "frio", ["fogo"]), (9, ""))
        self.assertEqual(combat.typed_damage(9, "frio", have={"PETRIFICADO"})[0], 4)

    def test_shapes(self):
        self.assertEqual(combat.ability_of({"forma": "cone", "tamanho": 9})["raio"], 6)
        ball = combat.ability_of({"forma": "esfera", "tamanho": 6, "alcance_m": 45})
        self.assertEqual((ball["tipo"], ball["raio"], ball["alcance"], ball["aoe"]), ("AREA", 4, 30, "CIRCULO"))
        self.assertEqual(combat.ability_of({"forma": "cubo", "tamanho": 4.5})["raio"], 1)
        self.assertEqual(combat.ability_of({"forma": "linha", "tamanho": 30})["alcance"], 20)
        self.assertIsNone(combat.ability_of({"forma": ""}))

    def test_exhaustion(self):
        def sheet(level):
            return rules.normalize({"classes": [{"classe": "guerreiro", "nivel": 1}], "exaustao": level})
        self.assertEqual(rules.roll(sheet(1), "atributo", "for", rng=Dice(15, 3))["natural"], 3)
        self.assertEqual(rules.roll(sheet(1), "save", "for", rng=Dice(15))["natural"], 15)
        self.assertEqual(rules.roll(sheet(3), "save", "for", rng=Dice(15, 3))["natural"], 3)
        self.assertEqual([rules.derived(sheet(n))["deslocamento"] for n in (1, 2, 5)], [9.0, 4.5, 0.0])
        self.assertEqual((rules.max_hp(sheet(3)), rules.max_hp(sheet(4))), (10, 5))
        self.assertEqual(rules.state(sheet(6)), "MORTO")
        tired = sheet(2)
        rules.long_rest(tired)
        self.assertEqual(tired["exaustao"], 1)

    def test_weapon_reach(self):
        data = rules.normalize({"inventario": [{**equipment.make(k), "equipado": True}
                                               for k in ("alabarda", "adaga", "arco_longo")]})
        by_name = {a["nome"]: a for a in rules.attacks(data)}
        self.assertEqual((by_name["Alabarda"]["alcance"], by_name["Alabarda"]["distancia"]), (2, None))
        self.assertEqual((by_name["Adaga"]["alcance"], by_name["Adaga"]["distancia"]), (1, (4, 12)))
        self.assertEqual((by_name["Arco longo"]["alcance"], by_name["Arco longo"]["distancia"]), (0, (30, 120)))


@unittest.skipUnless(channel.is_dev(), "D&D 5e is in dev builds only")
class Base(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="lsh-dndb-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.db = LSHDatabase(os.path.join(self.folder, "dnd.db"))
        self.addCleanup(self.db.close)
        self.db.set_instance_name("Masmorra", "dnd5e")
        self.gm = self.db.create_user("gm", "GM", "a-long-password", rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = self.db.create_user("ana", "Ana", "a-long-password", rank="AGENTE")
        self.bob = self.db.create_user("bob", "Bob", "a-long-password", rank="AGENTE")
        self.sheets, self.bestiary = SheetService(self.db), Bestiary(self.db)
        self.battle = DndBattleService(self.db, rng=Dice())
        self.session = self.battle.create_session("Caverna", 20, 12, self.gm)

    def dice(self, *values):
        self.battle.rng = Dice(*values)

    def hero(self, name="Lia", owner=None, **data):
        base = {"classes": [{"classe": "guerreiro", "nivel": 1}], "atributos": {"for": 16, "des": 14, "con": 14},
                "inventario": [{**equipment.make("espada_longa"), "equipado": True},
                               {**equipment.make("arco_longo"), "equipado": True}, {"nome": "Flechas", "qtd": 2}]}
        return self.sheets.create(name, {**base, **data}, owner or self.ana)

    def put(self, pin_id, x, y):
        with self.db.connect() as con:
            con.execute("UPDATE battle_pins SET grid_x=?, grid_y=? WHERE id=?", (x, y, pin_id))

    def pin(self, pin_id, viewer=None):
        state = self.battle.session_state(self.session, viewer or self.gm)
        return next((p for p in state["pins"] if p["id"] == pin_id), None)

    def fight(self, monster=GOBLIN, hero_first=True, **data):
        """Lia next to one monster, the fight on, the first one's turn."""
        self.sheet = self.hero(**data)
        kind = self.bestiary.save("Monstro", monster, self.gm)
        self.lia = self.battle.add_sheet(self.session, self.sheet["id"], self.gm)
        self.foe = self.battle.add_monsters(self.session, kind["name"], self.gm)[0]
        self.put(self.lia, 5, 5)
        self.put(self.foe, 6, 5)
        self.dice(1 if hero_first else 20, 18 if hero_first else 2)
        self.battle.start_battle(self.session, self.gm)
        self.battle.roll_initiative(self.lia, self.ana)

    def data(self):
        return self.sheets.get(self.sheet["id"], self.gm)["data"]

    def log(self, viewer=None):
        return "\n".join(self.battle.session_state(self.session, viewer or self.gm)["session"]["log"])


class BestiaryTests(Base):
    def test_the_gm_keeps_it(self):
        made = self.bestiary.save("Goblin", GOBLIN, self.gm)
        self.assertEqual([m["name"] for m in self.bestiary.list(self.gm) if m["source"] == "custom"], ["Goblin"])
        with self.assertRaises(ValueError):
            self.bestiary.save("GOBLIN", {}, self.gm)
        changed = self.bestiary.save("Goblin Chefe", {**GOBLIN, "pv": 21}, self.gm, made["id"], made["version"])
        self.assertEqual((changed["name"], changed["data"]["pv"]), ("Goblin Chefe", 21))
        with self.assertRaises(ValueError):
            self.bestiary.save("X", GOBLIN, self.gm, made["id"], made["version"])           # (edited meanwhile)
        for call in (lambda: self.bestiary.list(self.ana), lambda: self.bestiary.save("X", {}, self.ana),
                     lambda: self.bestiary.delete(made["id"], self.ana)):
            with self.assertRaises(PermissionError):
                call()
        self.bestiary.delete(made["id"], self.gm)
        self.assertEqual([m for m in self.bestiary.list(self.gm) if m["source"] == "custom"], [])

    def test_placing(self):
        kind = self.bestiary.save("Gobo", GOBLIN, self.gm)
        self.battle.rng = Dice(1, 1, 6, 6)
        first, second = self.battle.add_monsters(self.session, kind["name"], self.gm, count=2, roll_hp=True)
        self.assertEqual([(self.pin(i)["name"], self.pin(i)["max_hp"]) for i in (first, second)],
                         [("Gobo", 2), ("Gobo 2", 12)])
        self.bestiary.delete(kind["id"], self.gm)
        self.assertEqual(self.pin(first)["dnd"]["ca"], 15)                                   # (its own copy)
        with self.assertRaises(ValueError):
            self.battle.add_monsters(self.session, kind["name"], self.gm)
        self.battle.delete_pin(first, self.gm)
        self.battle.delete_session(self.session, self.gm)
        with self.db.connect() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) AS n FROM system_pins").fetchone()["n"], 0)


class BattleTests(Base):
    def test_the_service_of_each_system(self):
        self.assertIsInstance(systems.battle_service(self.db), DndBattleService)
        self.db.set_instance_name("Mesa", "motus")
        self.assertIs(type(systems.battle_service(self.db)), BattleService)

    def test_no_operation_is_needed_and_initiative_uses_dexterity(self):
        self.fight()
        state = self.battle.session_state(self.session, self.gm)
        self.assertEqual((state["session"]["phase"], state["session"]["turn_pin_id"]), ("BATTLE", self.lia))
        self.assertEqual((self.pin(self.lia)["initiative"], self.pin(self.foe)["initiative"]), (20, 3))
        self.assertEqual(self.pin(self.lia)["move_left"], 6)                                 # (9 m)

    def test_who_sees_it(self):
        self.assertIsNone(self.battle.live_battle_for(self.ana))
        self.fight()
        self.assertEqual(self.battle.live_battle_for(self.ana)["id"], self.session)
        self.assertIsNone(self.battle.live_battle_for(self.bob))
        with self.assertRaises(PermissionError):
            self.battle.session_state(self.session, self.bob)
        self.battle.set_shared(self.session, True, self.gm)
        self.assertEqual(self.battle.live_battle_for(self.bob)["id"], self.session)
        foe = self.pin(self.foe, self.ana)
        self.assertNotIn("hp", foe)
        self.assertNotIn("ca", foe["dnd"])
        self.assertNotIn("bloco", foe["dnd"])
        self.assertIn("ataques", self.pin(self.lia, self.ana)["dnd"])
        self.assertNotIn("ataques", self.pin(self.lia, self.bob)["dnd"])
        with self.assertRaises(PermissionError):
            self.battle.set_shared(self.session, False, self.ana)

    def test_a_hit_and_a_miss(self):
        self.fight()
        self.dice(10, 4)
        result = self.battle.attack(self.lia, "Espada longa", self.foe, self.ana)            # 10 + 5 vs 15
        self.assertEqual((result["acertou"], result["dano"]), (True, 7))
        self.assertEqual(self.pin(self.foe)["hp"], 0)
        self.assertIn("7 cortante", self.log(self.ana))
        with self.assertRaisesRegex(ValueError, "já usou a ação"):
            self.battle.attack(self.lia, "Espada longa", self.foe, self.ana)
        self.dice(2)
        self.assertFalse(self.battle.attack(self.lia, "Espada longa", self.foe, self.gm)["acertou"])   # (the GM may)

    def test_turns_and_owners(self):
        self.fight(hero_first=False)
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["turn_pin_id"], self.foe)
        for call in (lambda: self.battle.attack(self.lia, "Espada longa", self.foe, self.ana),
                     lambda: self.battle.take(self.lia, "correr", self.ana)):
            with self.assertRaises(ValueError):
                call()
        with self.assertRaises(PermissionError):
            self.battle.attack(self.lia, "Espada longa", self.foe, self.bob)
        with self.assertRaises(PermissionError):
            self.battle.move_pin(self.lia, 5, 6, self.ana)

    def test_extra_attack(self):
        self.fight(classes=[{"classe": "guerreiro", "nivel": 5}])
        self.dice(2, 2)
        self.battle.attack(self.lia, "Espada longa", self.foe, self.ana)
        self.assertEqual(self.pin(self.lia)["dnd"]["turno"]["ataques"], 1)
        self.battle.attack(self.lia, "Espada longa", self.foe, self.ana)
        with self.assertRaises(ValueError):
            self.battle.attack(self.lia, "Espada longa", self.foe, self.ana)

    def test_the_other_hand(self):
        self.fight(inventario=[{**equipment.make("adaga"), "equipado": True}])
        with self.assertRaises(ValueError):
            self.battle.attack(self.lia, "Adaga", self.foe, self.ana, secundaria=True)
        self.dice(2, 15, 3)
        self.battle.attack(self.lia, "Adaga", self.foe, self.ana)
        result = self.battle.attack(self.lia, "Adaga", self.foe, self.ana, secundaria=True)
        self.assertEqual(result["dano"], 3)                                                  # (no modifier)
        with self.assertRaises(ValueError):
            self.battle.attack(self.lia, "Adaga", self.foe, self.ana, secundaria=True)

    def test_range_cover_walls_and_ammunition(self):
        self.fight()
        self.put(self.foe, 11, 5)
        with self.assertRaisesRegex(ValueError, "Fora do alcance"):
            self.battle.attack(self.lia, "Espada longa", self.foe, self.ana)
        self.battle.set_tiles(self.session, [(8, 5)], "WALL", self.gm)
        with self.assertRaisesRegex(ValueError, "linha de visão"):
            self.battle.attack(self.lia, "Arco longo", self.foe, self.ana)
        self.battle.set_tiles(self.session, [(8, 5)], "COVER", self.gm)
        self.dice(12)                                                                        # 12 + 4 = 16 vs 15 + 2
        result = self.battle.attack(self.lia, "Arco longo", self.foe, self.ana)
        self.assertEqual((result["acertou"], result["cobertura"]), (False, 2))
        self.assertEqual(self.data()["inventario"][2]["qtd"], 1)                             # (an arrow flew)
        self.dice(12, 5)
        self.assertTrue(self.battle.attack(self.lia, "Arco longo", self.foe, self.gm, cobertura="")["acertou"])
        with self.assertRaisesRegex(ValueError, "sem Flechas"):
            self.battle.attack(self.lia, "Arco longo", self.foe, self.gm)

    def test_shooting_with_an_enemy_beside_you(self):
        self.fight()
        self.dice(18, 3)
        result = self.battle.attack(self.lia, "Arco longo", self.foe, self.ana)
        self.assertEqual(result["modo"], "desvantagem")
        self.assertFalse(result["acertou"])

    def test_a_critical_against_the_paralysed(self):
        self.fight()
        self.battle.add_condition(self.foe, "PARALISADO", 1, self.gm)
        self.dice(5, 12, 3, 4)
        result = self.battle.attack(self.lia, "Espada longa", self.foe, self.ana)
        self.assertEqual((result["modo"], result["critico"], result["dano"]), ("vantagem", True, 10))

    def test_monsters_hurt_heroes_and_break_concentration(self):
        self.fight(hero_first=False, classes=[{"classe": "mago", "nivel": 3}],
                   magias=[{"nome": "Teia", "circulo": 2, "concentracao": True, "preparada": True}], concentracao="Teia")
        self.dice(15, 5, 2)
        result = self.battle.attack(self.foe, "Cimitarra", self.lia, self.gm)
        self.assertEqual(result["dano"], 7)
        self.assertEqual((self.data()["pv_atual"], self.data()["concentracao"]), (20 - 7, ""))
        self.assertIn("perdeu", self.log(self.ana))
        self.assertEqual(self.pin(self.lia)["hp"], 13)

    def test_dying(self):
        self.fight(pv_atual=3)
        self.battle.adjust_hp(self.lia, -3, self.gm)
        self.assertEqual(self.pin(self.lia)["dnd"]["estado"], "INCONSCIENTE")
        with self.assertRaises(ValueError):
            self.battle.attack(self.lia, "Espada longa", self.foe, self.ana)
        self.dice(8)
        self.battle.death_save(self.lia, self.ana)
        self.assertEqual(self.data()["testes_morte"]["falhas"], 1)
        with self.assertRaises(ValueError):
            self.battle.death_save(self.lia, self.ana)                                       # (one a turn)
        self.battle.next_turn(self.session, self.gm)
        self.dice(10, 15, 1, 1)
        self.battle.attack(self.foe, "Cimitarra", self.lia, self.gm)                         # (a hit from beside: critical)
        self.assertEqual(self.data()["testes_morte"]["falhas"], 3)
        self.assertEqual(self.pin(self.lia)["dnd"]["estado"], "MORTO")
        self.assertIn("morreu", self.log())
        self.battle.next_turn(self.session, self.gm)
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["turn_pin_id"], self.foe)

    def test_a_dying_hero_still_has_turns(self):
        self.fight()
        self.battle.adjust_hp(self.lia, -99, self.gm)
        self.battle.adjust_hp(self.lia, 99, self.gm)
        self.battle.adjust_hp(self.lia, -12, self.gm)
        self.battle.next_turn(self.session, self.gm)
        self.battle.next_turn(self.session, self.gm)
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["turn_pin_id"], self.lia)
        self.assertIn("teste contra a morte", self.log())

    def test_breath_saves_recharge_and_immunities(self):
        self.fight(DRAGON, hero_first=False, pv_max=60)
        self.assertEqual(self.pin(self.foe)["dnd"]["ataques"][0]["area"]["tipo"], "CONE")
        self.dice(5, 5, 5, 5, 3)
        self.battle.action(self.foe, "Sopro", self.gm, aim=(4, 5))
        self.assertEqual(self.data()["pv_atual"], 40)
        self.assertIn("CAÍDO", [c["name"] for c in self.pin(self.lia)["conditions"]])
        with self.assertRaisesRegex(ValueError, "recarregou"):
            self.battle.action(self.foe, "Sopro", self.gm, aim=(4, 5))
        self.battle.next_turn(self.session, self.gm)
        self.dice(5)
        self.battle.next_turn(self.session, self.gm)                                         # (5-6: it is back)
        self.assertEqual(self.pin(self.foe)["dnd"]["turno"]["recarga"], [])
        self.battle.add_condition(self.lia, "IMPEDIDO", 1, self.gm)
        self.dice(1, 1, 1, 1, 18, 2)                                                         # (disadvantage on DES)
        self.battle.action(self.foe, "Sopro", self.gm, aim=(4, 5))
        self.assertEqual(self.data()["pv_atual"], 36)
        self.battle.apply(self.foe, "dano", 30, self.gm, "fogo")
        self.assertEqual(self.pin(self.foe)["hp"], 150)
        self.dice()
        self.battle.action(self.foe, "Rugido", self.gm)
        self.assertIn("Rugido", self.log())

    def test_two_damage_types_and_reach(self):
        self.fight(DRAGON, hero_first=False, pv_max=60)
        self.put(self.foe, 7, 5)
        self.dice(10, 4, 4, 1, 1)
        self.assertEqual(self.battle.attack(self.foe, "Mordida", self.lia, self.gm)["dano"], 15)

    def _mage(self, **extra):
        self.fight(classes=[{"classe": "mago", "nivel": 5}], atributos={"int": 16, "con": 14, "des": 14}, magias=[
            {"nome": "Bola de Fogo", "circulo": 3, "preparada": True, "save": "des", "meio": True, "dano": "8d6",
             "tipo_dano": "fogo", "forma": "esfera", "tamanho": 6, "alcance_m": 45},
            {"nome": "Raio de Fogo", "circulo": 0, "ataque": True, "dano": "1d10", "tipo_dano": "fogo", "alcance_m": 36},
            {"nome": "Curar", "circulo": 1, "preparada": True, "cura": True, "dano": "1d8+MOD", "alcance_m": 1.5},
            {"nome": "Escudo", "circulo": 1, "preparada": True, "acao": "reacao"},
            {"nome": "Imobilizar", "circulo": 2, "preparada": True, "save": "sab", "condicao": "paralisado", "rodadas": 10,
             "concentracao": True, "alcance_m": 18, "repete": True}], **extra)

    def test_an_area_spell(self):
        self._mage()
        self.put(self.foe, 12, 5)
        self.dice(*[2] * 8, 3)                                                               # (the goblin: 3 + 2 vs 14)
        self.battle.cast(self.lia, "Bola de Fogo", self.ana, aim=(13, 5))
        self.assertEqual(self.pin(self.foe)["hp"], 0)
        self.assertEqual(self.data()["espacos_usados"], [0, 0, 1])
        self.assertTrue(self.pin(self.lia)["dnd"]["turno"]["acao"])
        with self.assertRaises(ValueError):
            self.battle.cast(self.lia, "Bola de Fogo", self.ana, aim=(13, 5))
        self.assertEqual(self.data()["espacos_usados"], [0, 0, 1])                           # (refused: nothing spent)
        with self.assertRaises(ValueError):
            self.battle.cast(self.lia, "Bola de Fogo", self.gm)                              # (no aim)

    def test_your_own_fireball_burns_you(self):
        self._mage()
        self.put(self.foe, 9, 5)
        self.dice(*[2] * 8, 3, 18)                                                           # (the goblin fails, Lia passes)
        before = self.data()["pv_atual"]
        self.battle.cast(self.lia, "Bola de Fogo", self.ana, aim=(8, 5))
        self.assertEqual(self.data()["pv_atual"], before - 8)

    def test_a_burst_from_you_spares_you(self):
        self.fight({**DRAGON, "acoes": [{"nome": "Onda", "save": "con", "cd": 10, "dano": "2d6", "tipo_dano": "trovejante",
                                         "forma": "esfera", "tamanho": 6}]}, hero_first=False)
        self.dice(1, 1, 1)
        self.battle.action(self.foe, "Onda", self.gm, aim=(6, 5))
        self.assertEqual((self.data()["pv_atual"], self.pin(self.foe)["hp"]), (10, 150))

    def test_a_spell_of_several_rays_is_one_cast(self):
        self.fight(classes=[{"classe": "bruxo", "nivel": 5}], atributos={"car": 16, "con": 14}, magias=[
            {"nome": "Rajada", "circulo": 0, "ataque": True, "raios": 1, "escala": False, "dano": "1d10", "tipo_dano": "energia"},
            {"nome": "Raios", "circulo": 2, "ataque": True, "raios": 3, "raios_circulo": 1, "dano": "2d6", "tipo_dano": "fogo",
             "preparada": True}])
        kind = self.bestiary.save("Outro", {**GOBLIN, "pv": 50}, self.gm)
        self.dice(5)
        other = self.battle.add_monsters(self.session, kind["name"], self.gm)[0]
        self.put(other, 8, 5)
        self.put(self.foe, 9, 5)
        self.dice(15, 4, 18, 6)                             # two rays at level 5: both hit
        self.battle.cast(self.lia, "Rajada", self.ana, alvos=[self.foe, other])
        self.assertEqual((self.pin(self.foe)["hp"], self.pin(other)["hp"]), (3, 44))
        self.battle.next_turn(self.session, self.gm)
        self.battle.next_turn(self.session, self.gm)
        self.battle.next_turn(self.session, self.gm)
        self.dice(15, 1, 1, 2, 1, 1, 15, 1, 1, 15, 2, 2)    # four rays at the 3rd circle (the pact's): hit, miss, hit, hit
        self.battle.cast(self.lia, "Raios", self.ana, alvos=[other])
        self.assertEqual(self.pin(other)["hp"], 44 - 2 - 2 - 4)
        self.assertEqual(self.data()["pacto_usado"], 1)

    def test_missiles_split_among_targets(self):
        self.fight(classes=[{"classe": "mago", "nivel": 3}], magias=[
            {"nome": "Mísseis", "circulo": 1, "preparada": True, "raios": 3, "raios_circulo": 1, "dano": "1d4+1",
             "tipo_dano": "energia"}])
        kind = self.bestiary.save("Outro", {**GOBLIN, "pv": 50}, self.gm)
        self.dice(5)
        other = self.battle.add_monsters(self.session, kind["name"], self.gm)[0]
        self.dice(1, 2, 3, 4)
        self.battle.cast(self.lia, "Mísseis", self.ana, alvos=[self.foe, other], circulo=2)
        self.assertEqual((self.pin(self.foe)["hp"], self.pin(other)["hp"]), (7 - 2 - 4, 50 - 3 - 5))

    def test_losing_concentration_frees_the_targets(self):
        self._mage()
        self.dice(5)
        self.battle.cast(self.lia, "Imobilizar", self.ana, alvos=[self.foe])
        self.assertIn("PARALISADO", [c["name"] for c in self.pin(self.foe)["conditions"]])
        self.dice(1)
        self.battle.apply(self.lia, "dano", 4, self.gm)
        self.assertEqual(self.data()["concentracao"], "")
        self.assertEqual(self.pin(self.foe)["conditions"], [])

    def test_dropping_concentration_on_the_sheet_frees_them_at_the_turn(self):
        self._mage()
        self.dice(5)
        self.battle.cast(self.lia, "Imobilizar", self.ana, alvos=[self.foe])
        self.sheets.act(self.sheet["id"], "largar", self.ana)
        self.battle.next_turn(self.session, self.gm)
        self.dice(5)
        self.battle.next_turn(self.session, self.gm)
        self.assertEqual(self.pin(self.foe)["conditions"], [])

    def test_saves_repeat_at_the_end_of_the_turn(self):
        self._mage()
        self.dice(5)
        self.battle.cast(self.lia, "Imobilizar", self.ana, alvos=[self.foe])
        self.battle.next_turn(self.session, self.gm)                   # (the goblin's turn, paralysed)
        self.dice(5)                                                   # 5 - 1 vs 14: still held
        self.battle.next_turn(self.session, self.gm)
        self.assertIn("PARALISADO", [c["name"] for c in self.pin(self.foe)["conditions"]])
        self.battle.next_turn(self.session, self.gm)
        self.dice(18)
        self.battle.next_turn(self.session, self.gm)
        self.assertEqual(self.pin(self.foe)["conditions"], [])
        self.assertIn("passou", self.log())

    def test_a_blessing_for_several(self):
        self.fight(magias=[{"nome": "Bênção", "circulo": 1, "preparada": True, "condicao": "abençoado", "concentracao": True}],
                   classes=[{"classe": "clerigo", "nivel": 1}])
        rui = self.battle.add_sheet(self.session, self.hero("Rui", self.bob)["id"], self.gm)
        self.battle.cast(self.lia, "Bênção", self.ana, alvos=[self.lia, rui])
        for pin in (self.lia, rui):
            self.assertIn("ABENÇOADO", [c["name"] for c in self.pin(pin)["conditions"]])

    def test_a_big_battle_takes_few_queries(self):
        self.fight()
        kind = self.bestiary.save("Outro", GOBLIN, self.gm)
        self.dice(*[5] * 20)
        self.battle.add_monsters(self.session, kind["name"], self.gm, count=15)
        for name in ("Rui", "Nia", "Zed"):
            self.battle.add_sheet(self.session, self.hero(name, self.bob)["id"], self.gm)
        count = []
        real = self.db.connect
        from contextlib import contextmanager

        class Counting:
            def __init__(self, con):
                self.con = con

            def execute(self, sql, *args):
                count.append(sql)
                return self.con.execute(sql, *args)

            def __getattr__(self, name):
                return getattr(self.con, name)

        @contextmanager
        def connect():
            with real() as con:
                yield Counting(con)
        with patch.object(self.db, "connect", connect):
            self.battle.session_state(self.session, self.gm)
            self.assertLess(len(count), 40, len(count))
            count.clear()
            self.dice(15, 4)
            self.battle.attack(self.lia, "Espada longa", self.foe, self.ana)
            self.assertLess(len(count), 60, len(count))

    def test_discord_sees_the_battle_and_rolls_initiative(self):
        self.sheet = self.hero()
        with self.db.connect() as con:
            con.execute("UPDATE users SET discord_id='42' WHERE id=?", (self.ana,))
        kind = self.bestiary.save("Monstro", GOBLIN, self.gm)
        lia = self.battle.add_sheet(self.session, self.sheet["id"], self.gm)
        self.battle.add_monsters(self.session, kind["name"], self.gm)
        self.assertIsNone(self.battle.public_status())
        self.assertIsNone(self.battle.live_battle_overview())
        self.dice(5, 12)
        self.battle.start_battle(self.session, self.gm)
        status = self.battle.public_status()
        self.assertEqual((status["title"], status["waiting"]), ("Caverna", ["Lia"]))
        self.assertNotIn("hp", status["pins"][0])
        self.assertIn("42", self.battle.live_battle_overview()["discord_ids"])
        self.assertEqual(self.battle.roll_initiative_for_discord("42"), 12)
        self.assertEqual(self.pin(lia)["initiative"], 14)
        with self.assertRaises(ValueError):
            self.battle.roll_initiative_for_discord("42")

    def test_a_refused_spell_spends_nothing(self):
        self._mage(espacos_usados=[4, 3, 2])
        with self.assertRaises(ValueError):
            self.battle.cast(self.lia, "Bola de Fogo", self.ana, aim=(9, 5))
        self.assertFalse(self.pin(self.lia)["dnd"]["turno"]["acao"])

    def test_an_attack_spell(self):
        self._mage()
        self.put(self.foe, 12, 5)
        self.dice(8, 3, 4)                                                                   # (8 + 6 < 15)
        self.battle.cast(self.lia, "Raio de Fogo", self.ana, alvos=[self.foe])
        self.assertEqual(self.pin(self.foe)["hp"], 7)
        self.dice(9, 3, 4)
        self.battle.cast(self.lia, "Raio de Fogo", self.gm, alvos=[self.foe])
        self.assertEqual(self.pin(self.foe)["hp"], 0)
        with self.assertRaises(ValueError):
            self.battle.cast(self.lia, "Raio de Fogo", self.gm)

    def test_healing_reaction_and_condition_spells(self):
        self._mage(pv_atual=10)
        self.dice(5)
        self.battle.cast(self.lia, "Curar", self.ana, alvos=[self.lia])
        self.assertEqual(self.data()["pv_atual"], 18)
        self.battle.next_turn(self.session, self.gm)
        self.battle.cast(self.lia, "Escudo", self.ana)                                       # (a reaction: off turn)
        with self.assertRaisesRegex(ValueError, "reação"):
            self.battle.cast(self.lia, "Escudo", self.ana)
        self.battle.next_turn(self.session, self.gm)
        self.dice(5)
        self.battle.cast(self.lia, "Imobilizar", self.ana, alvos=[self.foe])
        self.assertIn("PARALISADO", [c["name"] for c in self.pin(self.foe)["conditions"]])
        self.assertEqual(self.pin(self.lia)["dnd"]["concentracao"], "Imobilizar")

    def test_other_actions(self):
        self.fight()
        self.battle.take(self.lia, "correr", self.ana)
        self.assertEqual(self.pin(self.lia)["move_left"], 12)
        self.battle.move_pin(self.lia, 5, 11, self.ana)
        self.assertEqual(self.pin(self.lia)["move_left"], 6)
        self.battle.move_pin(self.lia, 5, 6, self.ana)
        with self.assertRaises(ValueError):
            self.battle.take(self.lia, "esquivar", self.ana)
        self.battle.take(self.lia, "desengajar", self.ana, bonus=True)
        with self.assertRaises(ValueError):
            self.battle.take(self.lia, "voar", self.ana)

    def test_dodging(self):
        self.fight()
        self.battle.take(self.lia, "esquivar", self.ana)
        self.battle.next_turn(self.session, self.gm)
        self.dice(19, 3)
        self.assertFalse(self.battle.attack(self.foe, "Cimitarra", self.lia, self.gm)["acertou"])

    def test_helping(self):
        self.fight()
        rui = self.battle.add_sheet(self.session, self.hero("Rui", self.bob)["id"], self.gm)
        self.put(rui, 5, 4)
        self.battle.take(self.lia, "ajudar", self.ana, alvo=rui)
        self.dice(3, 15, 1)
        self.assertEqual(self.battle.attack(rui, "Espada longa", self.foe, self.gm)["modo"], "vantagem")
        self.dice(3)
        self.assertEqual(self.battle.attack(rui, "Espada longa", self.foe, self.gm)["modo"], "normal")

    def test_standing_up(self):
        self.fight(hero_first=False)
        self.battle.add_condition(self.lia, "CAÍDO", None, self.gm)
        self.battle.next_turn(self.session, self.gm)
        self.assertEqual(self.pin(self.lia)["move_left"], 3)
        self.battle.take(self.lia, "levantar", self.ana)
        self.assertEqual((self.pin(self.lia)["move_left"], self.pin(self.lia)["conditions"]), (3, []))
        self.assertFalse(self.pin(self.lia)["dnd"]["turno"]["acao"])

    def test_opportunity_attacks(self):
        self.fight()
        self.battle.move_pin(self.lia, 5, 8, self.ana)
        self.assertEqual(self.pin(self.foe)["dnd"]["oportunidades"], [self.lia])
        self.dice(15, 2)
        self.battle.attack(self.foe, "Cimitarra", self.lia, self.gm, reacao=True)
        self.assertEqual(self.data()["pv_atual"], 12 - 4)
        self.assertEqual(self.pin(self.foe)["dnd"]["oportunidades"], [])
        self.assertTrue(self.pin(self.foe)["dnd"]["turno"]["reacao"])
        self.assertFalse(self.pin(self.foe)["dnd"]["turno"]["acao"])

    def test_disengaging_avoids_them(self):
        self.fight()
        self.battle.take(self.lia, "desengajar", self.ana)
        self.battle.move_pin(self.lia, 5, 8, self.ana)
        self.assertEqual(self.pin(self.foe)["dnd"]["oportunidades"], [])
        with self.assertRaises(ValueError):
            self.battle.attack(self.lia, "Espada longa", self.foe, self.ana, reacao=True)

    def test_conditions_stop_people(self):
        self.fight()
        self.battle.add_condition(self.lia, "AGARRADO", 2, self.gm)
        with self.assertRaises(ValueError):
            self.battle.move_pin(self.lia, 5, 6, self.ana)
        self.battle.add_condition(self.lia, "ATORDOADO", 2, self.gm)
        with self.assertRaisesRegex(ValueError, "não pode agir"):
            self.battle.attack(self.lia, "Espada longa", self.foe, self.ana)

    def test_hidden_pins(self):
        self.fight()
        kind = self.bestiary.save("Espião", GOBLIN, self.gm)
        spy = self.battle.add_monsters(self.session, kind["name"], self.gm, hidden=True)[0]
        self.put(spy, 5, 4)
        with self.assertRaisesRegex(ValueError, "não vê"):
            self.battle.attack(self.lia, "Espada longa", spy, self.ana)
        self.dice(2)
        self.battle.attack(spy, "Cimitarra", self.lia, self.gm)
        self.assertNotIn("Espião", self.log(self.ana))
        self.assertIn("Espião", self.log(self.gm))
        with self.db.connect() as con:
            self.assertFalse([r for r in con.execute("SELECT payload_json FROM battle_events").fetchall()
                              if "Espião" in r["payload_json"]])

    def test_hit_points_by_hand(self):
        self.fight(pv_atual=8)
        self.battle.apply(self.lia, "temp", 5, self.ana)
        self.battle.apply(self.lia, "dano", 6, self.ana, "fogo")
        self.assertEqual((self.data()["pv_temp"], self.data()["pv_atual"]), (0, 7))
        self.battle.apply(self.lia, "cura", 99, self.gm)
        self.assertEqual(self.data()["pv_atual"], 12)
        with self.assertRaises(PermissionError):
            self.battle.apply(self.foe, "dano", 5, self.ana)
        with self.assertRaises(ValueError):
            self.battle.apply(self.lia, "dano", -5, self.ana)
        self.battle.update_pin(self.lia, self.gm, hp=4, name="Lia A.")
        self.assertEqual((self.data()["pv_atual"], self.pin(self.lia)["name"]), (4, "Lia A."))
        self.battle.adjust_hp(self.foe, -3, self.gm)
        self.assertEqual(self.pin(self.foe)["hp"], 4)

    def test_checks(self):
        self.fight()
        self.dice(10)
        self.assertEqual(self.battle.check(self.lia, "atributo", "for", self.ana)["total"], 13)
        self.battle.add_condition(self.lia, "ENVENENADO", 1, self.gm)
        self.dice(10, 3)
        self.assertEqual(self.battle.check(self.lia, "atributo", "for", self.ana)["total"], 6)
        self.dice(10)
        self.battle.check(self.foe, "pericia", "furtividade", self.gm)
        self.assertNotIn("Furtividade", self.log(self.ana))                                  # (an enemy's is the GM's)

    def test_the_change_token_follows_the_sheets(self):
        self.fight()
        before = self.battle.session_version(self.session)
        self.assertEqual(self.battle.session_state(self.session, self.gm)["session"]["token"], before)
        self.sheets.vitals(self.sheet["id"], "dano", 1, self.ana)
        self.assertNotEqual(self.battle.session_version(self.session), before)

    def test_a_deleted_sheet_leaves_a_plain_pin(self):
        self.fight()
        self.sheets.delete(self.sheet["id"], self.ana)
        self.assertEqual(self.pin(self.lia)["dnd"]["tipo"], "pino")
        self.battle.next_turn(self.session, self.gm)
        self.battle.end_battle(self.session, self.gm)

    def test_one_pin_per_sheet_and_joining_late(self):
        self.fight()
        with self.assertRaises(ValueError):
            self.battle.add_sheet(self.session, self.sheet["id"], self.gm)
        kind = self.bestiary.save("Reforço", GOBLIN, self.gm)
        self.dice(10)
        late = self.battle.add_monsters(self.session, kind["name"], self.gm)[0]
        self.assertEqual(self.pin(late)["initiative"], 12)

    def test_ending(self):
        self.fight()
        self.battle.end_battle(self.session, self.gm)
        self.assertIsNone(self.battle.live_battle_for(self.ana))
        self.assertIsNone(self.pin(self.lia)["initiative"])
        with self.assertRaises(ValueError):
            self.battle.attack(self.lia, "Espada longa", self.foe, self.gm)

    def test_discord_never_hears_motus_commands(self):
        from discord_webhooks import build_battle_payload
        self.fight()
        events = self.battle.claim_events(self.gm)
        texts = "\n".join(str(build_battle_payload(event)) for event in events)
        self.assertIn("BATALHA INICIADA", texts)
        self.assertNotIn("!iniciativa", texts)
        self.assertNotIn("!correr", texts)


class PageTests(Base):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _window(self, user, role="AGENT"):
        db = self.db

        class _Auth:
            _db = db
            _user = {"id": user, "username": "u", "role": role, "clearance": 5 if role == "ADMIN" else 1,
                     "display_name": "U", "rank": "AGENTE"}
            status = "DATABASE ONLINE"
            sessionActive = True
            busy = False

            def run_background(self, operation, success, failure):
                try:
                    result = operation()
                except Exception as exc:
                    failure(exc)
                else:
                    success(result)
                return True

            def logout(self):
                pass
        from qt_app import MainWindow
        window = MainWindow(_Auth())
        self.addCleanup(window.close)
        window.battle.rng = self.battle.rng
        return window

    def test_the_gm_runs_a_fight_from_the_page(self):
        self.fight()
        window = self._window(self.gm, "ADMIN")
        self.assertIsInstance(window.battle, DndBattleService)
        self.assertFalse(window.nav.isRowHidden(9))
        window.refresh_sessions()
        panel = window.dnd_panel
        window.battle_board.select_pin(self.foe)
        window._show_battle_pin(self.foe)
        self.assertEqual(panel.name_label.text(), "Monstro")
        self.assertFalse(panel.acting.isHidden())
        self.assertEqual(panel.attacks.count(), 2)
        self.assertTrue(window.battle_me_box.isHidden())
        self.assertTrue(window.battle_cmd_box.isHidden())
        known = panel.pin["dnd"]["ataques"][0]
        panel.start_attack(known)
        self.assertTrue(window.battle_board.aiming())
        window.battle.rng = Dice(15, 4)
        panel.fire(5, 5)
        self.assertFalse(window.battle_board.aiming())
        self.assertEqual(self.data()["pv_atual"], 6)
        self.assertIn("acertou", panel.result_label.text())
        panel.start_attack(known)
        panel.fire(0, 0)
        self.assertIn("ninguém", panel.result_label.text())
        window.battle_board.cancel_targeting()
        self.assertIsNone(panel.aim)
        panel._share(True)
        self.assertTrue(window._battle_state["session"]["shared"])
        self.assertIn("CAÍDO", [window.battle_condition_name.itemText(i)
                                for i in range(window.battle_condition_name.count())])

    def test_a_player_casts_from_the_page(self):
        self.fight(classes=[{"classe": "mago", "nivel": 3}], magias=[
            {"nome": "Mísseis", "circulo": 1, "preparada": True, "dano": "3d4+3", "tipo_dano": "energia"}])
        window = self._window(self.ana)
        window._live_battle_changed({"id": self.session, "title": "Caverna"})
        window.load_session_state(self.session)
        panel = window.dnd_panel
        window._show_battle_pin(None)
        self.assertEqual(panel.pin["id"], self.lia)
        panel.circle.setCurrentIndex(panel.circle.findData(2))
        panel.start_cast()
        self.assertTrue(window.battle_board.aiming())
        window.battle.rng = Dice(1, 1, 1)
        panel.fire(6, 5)
        self.assertEqual(self.pin(self.foe)["hp"], 1)
        self.assertEqual(self.data()["espacos_usados"], [0, 1])
        self.assertFalse(hasattr(panel, "shared"))

    def test_several_targets_are_picked_one_by_one(self):
        self.fight(classes=[{"classe": "mago", "nivel": 3}], magias=[
            {"nome": "Mísseis", "circulo": 1, "preparada": True, "raios": 3, "dano": "1d4+1", "tipo_dano": "energia"}])
        kind = self.bestiary.save("Outro", {**GOBLIN, "pv": 50}, self.gm)
        self.dice(5)
        other = self.battle.add_monsters(self.session, kind["name"], self.gm)[0]
        self.put(other, 8, 5)
        window = self._window(self.ana)
        window._live_battle_changed({"id": self.session, "title": "Caverna"})
        window.load_session_state(self.session)
        panel = window.dnd_panel
        window._show_battle_pin(None)
        panel.several.setChecked(True)
        panel.start_cast()
        panel.fire(6, 5)
        panel.fire(8, 5)
        self.assertEqual(self.pin(other)["hp"], 50)                    # (nothing yet)
        self.assertIn("2", panel.cast_button.text())
        window.battle.rng = Dice(1, 1, 1)
        panel.start_cast()
        self.assertEqual((self.pin(self.foe)["hp"], self.pin(other)["hp"]), (7 - 4, 50 - 2))
        self.assertEqual(panel.cast_button.text(), "CONJURAR")

    def test_the_gm_reads_the_stat_block(self):
        self.fight(DRAGON)
        window = self._window(self.gm, "ADMIN")
        window.refresh_sessions()
        window.battle_board.select_pin(self.foe)
        window._show_battle_pin(self.foe)
        self.assertIn("Sopro", window.dnd_panel.block_text())
        self.assertFalse(window.dnd_panel.block_button.isHidden())
        window._show_battle_pin(self.lia)
        self.assertTrue(window.dnd_panel.block_button.isHidden())

    def test_the_monster_editor(self):
        from qt_dnd_bestiary import ACTION_FORM, BestiaryDialog, MonsterDialog
        from qt_dnd_lists import FormDialog
        for block in (GOBLIN, DRAGON):
            made = monsters.normalize(block)
            dialog = MonsterDialog("Nome", made)
            self.assertEqual(dialog.result_data(), ("Nome", made))
            for known in made["acoes"]:
                self.assertEqual(monsters.action(FormDialog("A", ACTION_FORM, known).values()), known)
        self.bestiary.save("Zzgobo", GOBLIN, self.gm)
        window = self._window(self.gm, "ADMIN")
        placed = []
        dialog = BestiaryDialog(window, lambda name, **options: placed.append((name, options)))
        dialog.search.setText("zzgob")
        dialog.count.setValue(3)
        dialog.place_selected()
        self.assertEqual(placed, [("Zzgobo", {"count": 3, "kind": "ENEMY", "hidden": False, "roll_hp": False})])
        dialog.search.setText("qqq")
        dialog.place_selected()
        self.assertEqual(len(placed), 1)

    def test_adding_pins(self):
        from qt_dnd_battle import AddPinDialog
        made = self.hero()
        dialog = AddPinDialog(self.sheets.list(self.gm))
        self.assertEqual(dialog.values()["sheet_id"], made["id"])
        dialog.sheet.setCurrentIndex(1)
        dialog.name.setText("Barril")
        values = dialog.values()
        self.battle.add_pin(self.session, values["kind"], values["name"], self.gm, max_hp=values["hp"])
        window = self._window(self.gm, "ADMIN")
        window.refresh_sessions()
        self.assertEqual(len(window._battle_state["pins"]), 1)
        window._show_battle_pin(window._battle_state["pins"][0]["id"])
        self.assertEqual(window.dnd_panel.name_label.text(), "Barril")

    def test_motus_keeps_its_own_boxes(self):
        self.db.set_instance_name("Mesa", "motus")
        window = self._window(self.gm, "ADMIN")
        self.assertIsNone(window.dnd_panel)
        self.assertIs(type(window.battle), BattleService)


if __name__ == "__main__":
    unittest.main()

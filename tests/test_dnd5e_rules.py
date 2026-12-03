"""11.1 Phase 3a: the D&D 5e (2014) rules core."""
import _sandbox  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from systems.dnd5e import rules  # noqa: E402


class Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        value = self.values.pop(0)
        assert low <= value <= high, (low, value, high)
        return value


def sheet(**changes):
    data = {"raca": "humano", "classes": [{"classe": "guerreiro", "nivel": 1}],
            "atributos": {"for": 16, "des": 14, "con": 15, "int": 8, "sab": 12, "car": 10}}
    data.update(changes)
    return rules.normalize(data)


class NumbersTests(unittest.TestCase):
    def test_modifiers_and_proficiency(self):
        self.assertEqual([rules.modifier(v) for v in (1, 8, 9, 10, 11, 15, 20, 30)], [-5, -1, -1, 0, 0, 2, 5, 10])
        self.assertEqual([rules.proficiency(n) for n in (1, 4, 5, 8, 9, 12, 13, 16, 17, 20)],
                         [2, 2, 3, 3, 4, 4, 5, 5, 6, 6])

    def test_level_by_xp(self):
        self.assertEqual([rules.level_for_xp(x) for x in (0, 299, 300, 6499, 6500, 354999, 355000)],
                         [1, 1, 2, 4, 5, 19, 20])

    def test_content(self):
        self.assertEqual(len(rules.SKILLS), 18)
        self.assertEqual(len(rules.RACES), 9)
        self.assertEqual(len(rules.CLASSES), 12)
        for key, item in rules.CLASSES.items():
            self.assertIn(item["dado"], (6, 8, 10, 12), key)
            self.assertEqual(len(item["saves"]), 2, key)
            self.assertTrue(all(skill in rules.SKILLS for skill in item["pericias"]), key)
            self.assertGreaterEqual(len(item["pericias"]), item["n_pericias"], key)

    def test_derived_numbers(self):
        d = rules.derived(sheet(pericias={"atletismo": 1, "furtividade": 2, "percepcao": 1}))
        self.assertEqual((d["nivel"], d["proficiencia"]), (1, 2))
        self.assertEqual(d["mods"], {"for": 3, "des": 2, "con": 2, "int": -1, "sab": 1, "car": 0})
        self.assertEqual(d["saves"]["for"], 5)               # fighter: FOR and CON
        self.assertEqual(d["saves"]["des"], 2)
        self.assertEqual(d["pericias"]["atletismo"], 5)
        self.assertEqual(d["pericias"]["furtividade"], 6)    # expertise
        self.assertEqual(d["pericias"]["arcanismo"], -1)
        self.assertEqual(d["percepcao_passiva"], 13)
        self.assertEqual((d["iniciativa"], d["ca"], d["pv_max"]), (2, 12, 12))
        self.assertEqual(d["deslocamento"], 9.0)

    def test_hit_points_by_level_and_multiclass(self):
        self.assertEqual(rules.derived(sheet(classes=[{"classe": "guerreiro", "nivel": 5}]))["pv_max"],
                         10 + 4 * 6 + 5 * 2)
        mixed = sheet(classes=[{"classe": "guerreiro", "nivel": 2}, {"classe": "mago", "nivel": 3}])
        d = rules.derived(mixed)
        self.assertEqual(d["pv_max"], 10 + 6 + 3 * 4 + 5 * 2)
        self.assertEqual(d["nivel"], 5)
        self.assertEqual(d["dados_vida"], {"10": 2, "6": 3})
        self.assertEqual(sorted(k for k, v in d["saves_prof"].items() if v), ["con", "for"])   # (the first class's)
        self.assertEqual(rules.derived(sheet(pv_max=40))["pv_max"], 40)                        # (rolled by hand)
        weak = sheet(atributos={"con": 1}, classes=[{"classe": "mago", "nivel": 3}])
        self.assertGreaterEqual(rules.derived(weak)["pv_max"], 3)                              # (1 per level at least)

    def test_spell_slots(self):
        def slots(*classes):
            return rules.derived(sheet(classes=[{"classe": c, "nivel": n} for c, n in classes]))["espacos"]
        self.assertEqual(slots(("mago", 1)), [2])
        self.assertEqual(slots(("mago", 5)), [4, 3, 2])
        self.assertEqual(slots(("mago", 20)), [4, 3, 3, 3, 3, 2, 2, 1, 1])
        self.assertEqual(slots(("paladino", 1)), [])
        self.assertEqual(slots(("paladino", 2)), [2])
        self.assertEqual(slots(("paladino", 5)), [4, 2])
        self.assertEqual(slots(("guerreiro", 20)), [])
        self.assertEqual(slots(("clerigo", 3), ("patrulheiro", 3)), [4, 3])      # 3 + 3 // 2 = 4
        self.assertEqual(slots(("guerreiro", 5), ("patrulheiro", 3)), [3])       # (one caster: its own table)
        warlock = rules.derived(sheet(classes=[{"classe": "bruxo", "nivel": 5}]))
        self.assertEqual((warlock["espacos"], warlock["pacto"]), ([], {"espacos": 2, "circulo": 3}))
        caster = rules.derived(sheet(classes=[{"classe": "clerigo", "nivel": 1}]))["conjuracao"]
        self.assertEqual(caster, [{"classe": "clerigo", "atributo": "sab", "cd": 11, "ataque": 3}])

    def test_bad_data_becomes_a_playable_sheet(self):
        for junk in ({}, None, [], {"classes": "x", "atributos": 3, "pericias": {"voar": 9, "percepcao": 7}},
                     {"classes": [{"classe": "ninja", "nivel": 900}], "atributos": {"for": 999, "des": "oi"}},
                     {"pv_atual": float("nan"), "xp": -5, "testes_morte": {"sucessos": 99}}):
            data = rules.normalize(junk)
            d = rules.derived(data)
            self.assertGreaterEqual(d["nivel"], 1)
            self.assertLessEqual(d["nivel"], 20)
            self.assertEqual(rules.normalize(data), data)           # (stable)


class RollTests(unittest.TestCase):
    def test_d20(self):
        roll = rules.roll_d20(5, rng=Dice(12))
        self.assertEqual((roll["natural"], roll["total"], roll["critico"], roll["falha"]), (12, 17, False, False))
        self.assertTrue(rules.roll_d20(5, rng=Dice(20))["critico"])
        self.assertTrue(rules.roll_d20(5, rng=Dice(1))["falha"])
        self.assertEqual(rules.roll_d20(0, "vantagem", Dice(4, 15))["natural"], 15)
        self.assertEqual(rules.roll_d20(0, "desvantagem", Dice(4, 15))["natural"], 4)
        with self.assertRaises(ValueError):
            rules.roll_d20(0, "sorte", Dice(4))

    def test_damage_and_critical(self):
        mods = {"for": 3, "prof": 2}
        self.assertEqual(rules.roll_damage("1d8+FOR", mods, rng=Dice(5))["total"], 8)
        crit = rules.roll_damage("1d8+FOR", mods, critical=True, rng=Dice(5, 6))
        self.assertEqual(crit["total"], 14)                         # (two dice, the modifier once)
        self.assertEqual(rules.roll_damage("2d6 - 1", mods, rng=Dice(1, 1))["total"], 1)
        self.assertEqual(rules.roll_damage("1d4-5", mods, rng=Dice(1))["total"], 0)      # (never negative)
        for bad in ("", "FOO", "1d8+", "200d6", "1d8;1", "d" * 80, "1d0"):
            with self.assertRaises(ValueError, msg=bad):
                rules.roll_damage(bad, mods, rng=Dice())

    def test_named_rolls(self):
        data = sheet(pericias={"furtividade": 2},
                     ataques=[{"nome": "Espada longa", "atributo": "for", "proficiente": True, "dano": "1d8+FOR",
                               "tipo": "cortante", "bonus": 1}])
        self.assertEqual(rules.roll(data, "atributo", "for", rng=Dice(10))["total"], 13)
        self.assertEqual(rules.roll(data, "save", "con", rng=Dice(10))["total"], 14)
        self.assertEqual(rules.roll(data, "pericia", "furtividade", rng=Dice(10))["total"], 16)
        self.assertEqual(rules.roll(data, "iniciativa", rng=Dice(10))["total"], 12)
        attack = rules.roll(data, "ataque", "Espada longa", rng=Dice(20, 3, 4))
        self.assertEqual((attack["total"], attack["critico"], attack["dano"]["total"]), (26, True, 10))
        self.assertIn("CRÍTICO", attack["texto"])
        self.assertEqual(rules.roll(data, "dado", "2d6+3", rng=Dice(2, 5))["total"], 10)
        with self.assertRaises(ValueError):
            rules.roll(data, "pericia", "voar")
        with self.assertRaises(ValueError):
            rules.roll(data, "ataque", "nada")

    def test_names_people_type_are_found(self):
        self.assertEqual(rules.find_roll(sheet(), "Força"), ("atributo", "for"))
        self.assertEqual(rules.find_roll(sheet(), "percepcao"), ("pericia", "percepcao"))
        self.assertEqual(rules.find_roll(sheet(), "Lidar com Animais"), ("pericia", "lidar_animais"))
        self.assertEqual(rules.find_roll(sheet(), "save des"), ("save", "des"))
        self.assertEqual(rules.find_roll(sheet(), "resistência sabedoria"), ("save", "sab"))
        self.assertEqual(rules.find_roll(sheet(), "iniciativa"), ("iniciativa", ""))
        self.assertEqual(rules.find_roll(sheet(), "morte"), ("morte", ""))
        self.assertEqual(rules.find_roll(sheet(), "3d6+1"), ("dado", "3d6+1"))
        self.assertIsNone(rules.find_roll(sheet(), "banana"))


class LifeTests(unittest.TestCase):
    def test_damage_takes_temporary_points_first(self):
        data = sheet(pv_atual=10, pv_temp=4)
        rules.damage(data, 6)
        self.assertEqual((data["pv_temp"], data["pv_atual"]), (0, 8))

    def test_dropping_and_dying(self):
        data = sheet(pv_atual=5)
        rules.damage(data, 9)
        self.assertEqual((data["pv_atual"], rules.state(data)), (0, "INCONSCIENTE"))
        rules.damage(data, 1)
        self.assertEqual(data["testes_morte"]["falhas"], 1)
        rules.damage(data, 1, critical=True)
        self.assertEqual((data["testes_morte"]["falhas"], rules.state(data)), (3, "MORTO"))

    def test_massive_damage_kills(self):
        data = sheet(pv_atual=5)                                     # (12 max)
        rules.damage(data, 17)
        self.assertEqual(rules.state(data), "MORTO")
        survives = sheet(pv_atual=5)
        rules.damage(survives, 16)
        self.assertEqual(rules.state(survives), "INCONSCIENTE")

    def test_healing(self):
        data = sheet(pv_atual=0, testes_morte={"sucessos": 1, "falhas": 2})
        rules.heal(data, 99)
        self.assertEqual((data["pv_atual"], data["testes_morte"]), (12, {"sucessos": 0, "falhas": 0}))
        dead = sheet(pv_atual=0, testes_morte={"falhas": 3})
        with self.assertRaises(ValueError):
            rules.heal(dead, 5)
        for bad in (-1, "x", None):
            with self.assertRaises(ValueError):
                rules.damage(data, bad)

    def test_death_saves(self):
        data = sheet(pv_atual=0)
        self.assertEqual(rules.death_save(data, Dice(10))["resultado"], "sucesso")
        self.assertEqual(rules.death_save(data, Dice(9))["resultado"], "falha")
        rules.death_save(data, Dice(1))
        self.assertEqual(rules.state(data), "MORTO")
        lucky = sheet(pv_atual=0)
        rules.death_save(lucky, Dice(20))
        self.assertEqual(lucky["pv_atual"], 1)
        stable = sheet(pv_atual=0)
        for _ in range(3):
            rules.death_save(stable, Dice(15))
        self.assertEqual(rules.state(stable), "ESTÁVEL")
        with self.assertRaises(ValueError):
            rules.death_save(stable, Dice(15))
        with self.assertRaises(ValueError):
            rules.death_save(sheet(pv_atual=5), Dice(15))

    def test_temporary_points_do_not_stack(self):
        data = sheet(pv_atual=5, pv_temp=6)
        rules.temporary(data, 4)
        self.assertEqual(data["pv_temp"], 6)
        rules.temporary(data, 9)
        self.assertEqual(data["pv_temp"], 9)


class RestTests(unittest.TestCase):
    def test_short_rest_spends_hit_dice(self):
        data = sheet(classes=[{"classe": "guerreiro", "nivel": 3}], pv_atual=1)
        result = rules.short_rest(data, {"10": 2}, Dice(4, 7))
        self.assertEqual(result["curado"], 4 + 2 + 7 + 2)
        self.assertEqual((data["pv_atual"], data["dados_vida_usados"]), (16, {"10": 2}))
        with self.assertRaises(ValueError):
            rules.short_rest(data, {"10": 2}, Dice(1, 1))
        with self.assertRaises(ValueError):
            rules.short_rest(data, {"6": 1}, Dice(1))

    def test_short_rest_gives_the_pact_back_only(self):
        data = sheet(classes=[{"classe": "bruxo", "nivel": 3}, {"classe": "mago", "nivel": 1}], pv_atual=5,
                     espacos_usados=[1], pacto_usado=2)
        rules.short_rest(data, {})
        self.assertEqual((data["pacto_usado"], data["espacos_usados"][0]), (0, 1))

    def test_long_rest(self):
        data = sheet(classes=[{"classe": "mago", "nivel": 5}], pv_atual=1, pv_temp=3, espacos_usados=[4, 2, 1],
                     dados_vida_usados={"6": 5})
        rules.long_rest(data)
        d = rules.derived(data)
        self.assertEqual((data["pv_atual"], data["pv_temp"]), (d["pv_max"], 0))
        self.assertFalse(any(data["espacos_usados"]))
        self.assertEqual(data["dados_vida_usados"], {"6": 3})        # (half the level back: 2)
        with self.assertRaises(ValueError):
            rules.long_rest(sheet(pv_atual=0))

    def test_slots(self):
        data = sheet(classes=[{"classe": "mago", "nivel": 3}])
        rules.use_slot(data, 2)
        rules.use_slot(data, 2)
        with self.assertRaises(ValueError):
            rules.use_slot(data, 2)
        with self.assertRaises(ValueError):
            rules.use_slot(data, 3)
        rules.use_slot(data, 2, give_back=True)
        self.assertEqual(data["espacos_usados"][:2], [0, 1])


class CreationTests(unittest.TestCase):
    def test_race_bonuses(self):
        base = {"for": 15, "des": 14, "con": 13, "int": 12, "sab": 10, "car": 8}
        self.assertEqual(rules.with_race(base, "humano"), {k: v + 1 for k, v in base.items()})
        self.assertEqual(rules.with_race(base, "anao")["con"], 15)
        self.assertEqual(rules.with_race(base, "anao")["sab"], 11)                 # (hill dwarf)
        half = rules.with_race(base, "meio_elfo", ["for", "con"])
        self.assertEqual((half["car"], half["for"], half["con"]), (10, 16, 14))
        for bad in (["for"], ["for", "for"], ["car", "for"]):
            with self.assertRaises(ValueError):
                rules.with_race(base, "meio_elfo", bad)

    def test_point_buy(self):
        self.assertEqual(rules.point_cost({"for": 15, "des": 15, "con": 15, "int": 8, "sab": 8, "car": 8}), 27)
        with self.assertRaises(ValueError):
            rules.point_cost({"for": 16})

    def test_rolled_scores(self):
        self.assertEqual(rules.roll_scores(Dice(*([6, 5, 4, 1] * 6))), [15] * 6)

    def test_attribution(self):
        self.assertIn("CC BY 4.0", rules.ATTRIBUTION)
        self.assertIn("System Reference Document", rules.ATTRIBUTION)


if __name__ == "__main__":
    unittest.main()

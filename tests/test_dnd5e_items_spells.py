"""11.1 Phase 3b: D&D inventory, spells and features with uses (pure rules)."""
import _sandbox  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from systems.dnd5e import equipment, rules  # noqa: E402


class Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        value = self.values.pop(0)
        assert low <= value <= high, (low, value, high)
        return value


def sheet(**changes):
    data = {"raca": "humano", "classes": [{"classe": "guerreiro", "nivel": 1}],
            "atributos": {"for": 16, "des": 14, "con": 14, "int": 10, "sab": 12, "car": 10}}
    data.update(changes)
    return rules.normalize(data)


def item(key, **changes):
    return {**equipment.make(key), "equipado": True, **changes}


class EquipmentTests(unittest.TestCase):
    def test_catalogue(self):
        self.assertEqual(len(equipment.WEAPONS), 37)
        self.assertEqual(len(equipment.ARMOR), 13)                    # (12 and the shield)
        for key, weapon in equipment.WEAPONS.items():
            self.assertIn(weapon["categoria"], ("simples", "marcial"), key)
            self.assertTrue(set(weapon["propriedades"]) <= set(equipment.PROPERTIES), key)
            self.assertTrue(weapon["dano"] == "" or weapon["tipo_dano"] in rules.DAMAGE_TYPES, key)
        made = equipment.make("espada_longa")
        self.assertEqual((made["nome"], made["dano"], made["versatil"], made["peso"]),
                         ("Espada longa", "1d8", "1d10", 1.5))
        self.assertEqual(equipment.make("placas")["ca"], 18)
        with self.assertRaises(ValueError):
            equipment.make("sabre de luz")

    def test_armor_class(self):
        def ca(*items, **changes):
            return rules.derived(sheet(inventario=list(items), **changes))["ca"]
        self.assertEqual(ca(), 12)
        self.assertEqual(ca(item("couro")), 13)
        self.assertEqual(ca(item("peitoral"), atributos={"des": 18}), 16)            # (medium: DES up to +2)
        self.assertEqual(ca(item("cota_de_malha"), atributos={"des": 8}), 16)
        self.assertEqual(ca(item("cota_de_malha"), item("escudo", bonus=1)), 19)
        self.assertEqual(ca(item("placas", equipado=False)), 12)
        self.assertEqual(ca(item("placas"), ca=15), 15)                              # (typed by hand)
        ring = {"nome": "Anel de Proteção", "equipado": True, "bonus_ca": 1, "bonus_saves": 1, "requer_sintonia": True}
        self.assertEqual(ca(ring), 12)                                               # (not attuned)
        self.assertEqual(ca({**ring, "sintonizado": True}), 13)
        d = rules.derived(sheet(inventario=[{**ring, "sintonizado": True}]))
        self.assertEqual(d["saves"]["sab"], 2)

    def test_unarmored_defense(self):
        self.assertEqual(rules.derived(sheet(classes=[{"classe": "barbaro", "nivel": 1}]))["ca"], 14)
        monk = [{"classe": "monge", "nivel": 1}]
        self.assertEqual(rules.derived(sheet(classes=monk))["ca"], 13)
        self.assertEqual(rules.derived(sheet(classes=monk, inventario=[item("escudo")]))["ca"], 14)  # (10+2, shield)

    def test_heavy_armor_and_warnings(self):
        weak = sheet(atributos={"for": 10}, inventario=[item("placas")])
        d = rules.derived(weak)
        self.assertEqual(d["deslocamento"], 6.0)
        self.assertTrue(any("FOR 15" in text for text in d["avisos"]))
        mage_sheet = rules.derived(sheet(classes=[{"classe": "mago", "nivel": 1}], inventario=[item("placas")]))
        self.assertTrue(any("proficiência" in text for text in mage_sheet["avisos"]))
        self.assertFalse(rules.derived(sheet(inventario=[item("placas")]))["avisos"])

    def test_stealth_in_noisy_armor(self):
        loud = sheet(inventario=[item("cota_de_malha")])
        self.assertEqual(rules.roll(loud, "pericia", "furtividade", rng=Dice(15, 4))["natural"], 4)
        self.assertEqual(rules.roll(loud, "pericia", "furtividade", "vantagem", Dice(15))["natural"], 15)

    def test_weight(self):
        d = rules.derived(sheet(inventario=[item("placas"), {"nome": "Corda", "qtd": 2, "peso": 5}],
                                moedas={"po": 100}))
        self.assertEqual(d["carga"], 32.5 + 10 + 1)
        self.assertEqual(d["carga_max"], 120)
        over = rules.derived(sheet(atributos={"for": 1}, inventario=[{"nome": "Cofre", "peso": 50}]))
        self.assertTrue(any("carga" in text for text in over["avisos"]))

    def test_weapon_attacks(self):
        def attack(data, name):
            return next(a for a in rules.attacks(data) if a["nome"] == name)
        data = sheet(inventario=[item("espada_longa", bonus=1), item("arco_longo"), item("adaga", equipado=False)])
        sword = attack(data, "Espada longa")
        self.assertEqual((sword["total"], sword["dano"], sword["tipo"]), (6, "1d8+FOR+1", "cortante"))
        self.assertEqual(attack(data, "Espada longa (duas mãos)")["dano"], "1d10+FOR+1")
        self.assertEqual((attack(data, "Arco longo")["total"], attack(data, "Arco longo")["dano"]), (4, "1d8+DES"))
        self.assertNotIn("Adaga", [a["nome"] for a in rules.attacks(data)])
        quick = sheet(atributos={"for": 8, "des": 18}, inventario=[item("rapieira")])
        self.assertEqual(attack(quick, "Rapieira")["dano"], "1d8+DES")               # (acuidade: the best)
        wizard = sheet(classes=[{"classe": "mago", "nivel": 1}], inventario=[item("espada_longa"), item("adaga")])
        self.assertEqual(attack(wizard, "Espada longa")["total"], 3)                 # (not proficient)
        self.assertEqual(attack(wizard, "Adaga")["total"], 5)
        elf = sheet(raca="elfo", classes=[{"classe": "mago", "nivel": 1}], inventario=[item("espada_longa")])
        self.assertEqual(attack(elf, "Espada longa")["total"], 5)
        mixed = sheet(classes=[{"classe": "mago", "nivel": 1}, {"classe": "guerreiro", "nivel": 1}],
                      inventario=[item("espada_longa")])
        self.assertEqual(attack(mixed, "Espada longa")["total"], 5)
        forced = sheet(inventario=[item("espada_longa", proficiente=False)])
        self.assertEqual(attack(forced, "Espada longa")["total"], 3)
        unattuned = sheet(inventario=[item("espada_longa", bonus=3, requer_sintonia=True)])
        self.assertEqual(attack(unattuned, "Espada longa")["total"], 5)

    def test_weapon_rolls(self):
        data = sheet(inventario=[item("espada_longa")])
        roll = rules.roll(data, "ataque", "espada longa", rng=Dice(20, 3, 4))
        self.assertEqual((roll["total"], roll["dano"]["total"]), (25, 10))
        self.assertEqual(rules.find_roll(data, "espada longa"), ("ataque", "Espada longa"))
        small = sheet(raca="halfling", inventario=[item("machado_grande")])
        roll = rules.roll(small, "ataque", "Machado grande", rng=Dice(18, 5, 6))
        self.assertEqual(roll["natural"], 5)                                         # (heavy weapon, Small)
        self.assertIsNone(rules.roll(sheet(inventario=[item("rede")]), "ataque", "Rede", rng=Dice(10)).get("dano"))

    def test_playing_with_the_inventory(self):
        data = sheet(inventario=[equipment.make("placas"), equipment.make("couro"), {"nome": "Poção", "qtd": 2}] +
                     [{"nome": f"Anel {n}", "requer_sintonia": True} for n in range(4)])
        plate, leather, potion, *rings = [entry["id"] for entry in data["inventario"]]
        rules.equip(data, plate, True)
        rules.equip(data, leather, True)
        worn = [entry["nome"] for entry in data["inventario"] if entry["equipado"]]
        self.assertEqual(worn, ["Couro"])                                            # (one armour at a time)
        for ring in rings[:3]:
            rules.attune(data, ring, True)
        with self.assertRaises(ValueError):
            rules.attune(data, rings[3], True)
        with self.assertRaises(ValueError):
            rules.attune(data, potion, True)
        rules.quantity(data, potion, -2)
        self.assertEqual(rules.entry(data, "inventario", potion)["qtd"], 0)
        with self.assertRaises(ValueError):
            rules.quantity(data, potion, -1)
        rules.coins(data, "po", 15)
        with self.assertRaises(ValueError):
            rules.coins(data, "po", -16)
        with self.assertRaises(ValueError):
            rules.coins(data, "real", 5)
        with self.assertRaises(ValueError):
            rules.equip(data, 999, True)


def spell(nome, circulo=1, **changes):
    return {"nome": nome, "circulo": circulo, "preparada": True, **changes}


def mage(level=5, *spells, **changes):
    return sheet(classes=[{"classe": "mago", "nivel": level}], magias=list(spells),
                 atributos={"int": 16, "con": 14}, **changes)


class SpellTests(unittest.TestCase):
    def test_slots_and_upcasting(self):
        data = mage(5, spell("Mãos Flamejantes", dano="3d6", por_circulo="1d6", tipo_dano="fogo", save="des", meio=True))
        result = rules.cast(data, "mãos flamejantes", rng=Dice(1, 2, 3))
        self.assertEqual((result["dano"]["total"], data["espacos_usados"]), (6, [1, 0, 0]))
        self.assertIn("CD 14", result["texto"])
        self.assertIn("metade", result["texto"])
        result = rules.cast(data, "Mãos Flamejantes", 3, rng=Dice(1, 1, 1, 1, 1))
        self.assertEqual((result["dano"]["total"], data["espacos_usados"]), (5, [1, 0, 1]))
        for circle in (9, 0, -1):
            with self.assertRaises(ValueError):
                rules.cast(data, "Mãos Flamejantes", circle)
        fly = mage(5, spell("Voo", 3))
        with self.assertRaises(ValueError):
            rules.cast(fly, "Voo", 2)                                                # (below its circle)
        with self.assertRaises(ValueError):
            rules.cast(fly, "Desejo")

    def test_a_failed_cast_spends_nothing(self):
        data = mage(1, spell("Mãos", dano="banana"), spell("Sono", preparada=False),
                    spell("Teia", 1, concentracao=True, dano="1d"))
        for name in ("Mãos", "Sono", "Teia"):
            with self.assertRaises(ValueError):
                rules.cast(data, name)
        self.assertEqual((data["espacos_usados"], data["concentracao"]), ([0], ""))

    def test_attack_spells_and_criticals(self):
        data = mage(5, spell("Raio", 0, dano="1d10", tipo_dano="fogo", ataque=True))
        hit = rules.cast(data, "Raio", rng=Dice(20, 1, 2, 3, 4))                     # (2d10 at level 5, doubled)
        self.assertEqual((hit["total"], hit["dano"]["total"]), (26, 10))
        self.assertEqual(data["espacos_usados"], [0, 0, 0])

    def test_cantrips_grow(self):
        for level, dice in ((1, 1), (4, 1), (5, 2), (10, 2), (11, 3), (17, 4)):
            data = mage(level, spell("Raio", 0, dano="1d10"))
            self.assertEqual(rules.cast(data, "Raio", rng=Dice(*[1] * dice))["dano"]["total"], dice)
        fixed = mage(17, spell("Luz", 0, dano="1d4", escala=False))
        self.assertEqual(rules.cast(fixed, "Luz", rng=Dice(2))["dano"]["total"], 2)

    def test_healing_uses_the_casting_ability(self):
        cleric = sheet(classes=[{"classe": "clerigo", "nivel": 1}], atributos={"sab": 16},
                       magias=[spell("Curar Ferimentos", dano="1d8+MOD", cura=True)])
        result = rules.cast(cleric, "Curar Ferimentos", rng=Dice(5))
        self.assertEqual(result["dano"]["total"], 8)
        self.assertIn("cura 8", result["texto"])

    def test_preparing(self):
        data = mage(1, *[spell(f"Magia {n}", preparada=False) for n in range(5)], spell("Truque", 0, preparada=False))
        self.assertEqual(rules.derived(data)["preparo"], {"mago": {"max": 4, "usadas": 0}})
        ids = [entry["id"] for entry in data["magias"]]
        for entry_id in ids[:4]:
            rules.prepare(data, entry_id, True)
        with self.assertRaises(ValueError):
            rules.prepare(data, ids[4], True)
        rules.cast(data, "Truque")                                                   # (cantrips are always ready)
        bard = sheet(classes=[{"classe": "bardo", "nivel": 1}], magias=[spell("Sono", preparada=False)])
        rules.cast(bard, "Sono")                                                     # (known spells aren't prepared)
        self.assertEqual(rules.derived(bard)["preparo"], {})
        domain = sheet(classes=[{"classe": "clerigo", "nivel": 1}], magias=[spell("Bênção", preparada=False, sempre=True)])
        rules.cast(domain, "Bênção")
        self.assertEqual(rules.derived(domain)["preparo"]["clerigo"]["usadas"], 0)

    def test_rituals(self):
        data = mage(1, spell("Alarme", ritual=True, preparada=False), spell("Sono"))
        result = rules.cast(data, "Alarme", ritual=True)
        self.assertEqual(data["espacos_usados"], [0])
        self.assertIn("ritual", result["texto"])
        with self.assertRaises(ValueError):
            rules.cast(data, "Sono", ritual=True)
        sorcerer = sheet(classes=[{"classe": "feiticeiro", "nivel": 1}], magias=[spell("Alarme", ritual=True)])
        with self.assertRaises(ValueError):
            rules.cast(sorcerer, "Alarme", ritual=True)

    def test_pact_magic(self):
        data = sheet(classes=[{"classe": "bruxo", "nivel": 5}], atributos={"car": 16},
                     magias=[spell("Bruxaria", dano="1d6", por_circulo="1d6")])
        self.assertEqual(rules.cast(data, "Bruxaria", rng=Dice(1, 1, 1))["circulo"], 3)     # (pact slots: 3rd circle)
        self.assertEqual(data["pacto_usado"], 1)
        rules.cast(data, "Bruxaria", "pacto", rng=Dice(1, 1, 1))
        with self.assertRaises(ValueError):
            rules.cast(data, "Bruxaria")
        both = sheet(classes=[{"classe": "bruxo", "nivel": 1}, {"classe": "mago", "nivel": 1}],
                     magias=[spell("Sono", classe="mago")])
        rules.cast(both, "Sono", 1)
        self.assertEqual((both["espacos_usados"], both["pacto_usado"]), ([1], 0))
        rules.cast(both, "Sono", "pacto")
        self.assertEqual(both["pacto_usado"], 1)

    def test_concentration(self):
        data = mage(5, spell("Voo", 3, concentracao=True), spell("Teia", 2, concentracao=True))
        rules.cast(data, "Teia")
        result = rules.cast(data, "Voo")
        self.assertEqual(data["concentracao"], "Voo")
        self.assertIn("Teia", result["texto"])
        kept = rules.concentration_save(data, 30, Dice(13))                          # (CD 15; CON +2)
        self.assertEqual((kept["cd"], data["concentracao"]), (15, "Voo"))
        lost = rules.concentration_save(data, 5, Dice(7))
        self.assertEqual((lost["cd"], data["concentracao"]), (10, ""))
        self.assertIn("perdeu", lost["texto"])
        rules.cast(data, "Teia")
        rules.damage(data, 500)
        self.assertEqual(data["concentracao"], "")                                   # (0 PV ends it)
        self.assertIsNone(rules.concentration_save(data, 5, Dice(7)))

    def test_the_fallen_cast_nothing(self):
        data = mage(5, spell("Voo", 3), pv_atual=0)
        with self.assertRaises(ValueError):
            rules.cast(data, "Voo")

    def test_rays_outside_a_battle(self):
        data = mage(5, spell("Raios", 2, ataque=True, raios=3, raios_circulo=1, dano="2d6"))
        result = rules.cast(data, "Raios", 3, rng=Dice(10, 1, 1, 20, 1, 1, 1, 1, 5, 2, 2, 6, 3, 3))
        self.assertEqual([r["dano"]["total"] for r in result["raios"]], [2, 4, 4, 6])
        self.assertTrue(result["raios"][1]["critico"])
        self.assertEqual(data["espacos_usados"], [0, 0, 1])
        self.assertIn("4 raios", result["texto"])
        for level, count in ((4, 1), (5, 2), (11, 3), (17, 4)):
            data = mage(level, spell("Rajada", 0, ataque=True, raios=1, escala=False, dano="1d10"))
            self.assertEqual(len(rules.cast(data, "Rajada", rng=Dice(*[10, 1] * count))["raios"]), count)

    def test_a_spell_of_no_class_uses_its_own_ability(self):
        data = sheet(magias=[spell("Luz", 0, save="des", atributo="car")], atributos={"car": 18})
        self.assertIn("CD 14", rules.cast(data, "Luz")["texto"])


class FeatureTests(unittest.TestCase):
    def test_uses_come_back_on_their_rest(self):
        data = sheet(recursos=[{"nome": "Retomar o Fôlego", "max": 1, "descanso": "curto"},
                               {"nome": "Fúria", "max": 2, "descanso": "longo"},
                               {"nome": "Desejo da Lâmpada", "max": 1, "descanso": "nunca"}])
        for known in list(data["recursos"]):
            rules.use_feature(data, known["id"])
        with self.assertRaises(ValueError):
            rules.use_feature(data, data["recursos"][0]["id"])
        rules.short_rest(data)
        self.assertEqual([e["usados"] for e in data["recursos"]], [0, 1, 1])
        rules.long_rest(data)
        self.assertEqual([e["usados"] for e in data["recursos"]], [0, 0, 1])
        rules.use_feature(data, data["recursos"][2]["id"], give_back=True)
        with self.assertRaises(ValueError):
            rules.use_feature(data, data["recursos"][2]["id"], give_back=True)

    def test_a_long_rest_ends_concentration(self):
        data = mage(5, spell("Voo", 3, concentracao=True))
        rules.cast(data, "Voo")
        rules.long_rest(data)
        self.assertEqual(data["concentracao"], "")


class StoredDataTests(unittest.TestCase):
    def test_old_sheets_open_empty(self):
        data = sheet()
        self.assertEqual((data["inventario"], data["magias"], data["recursos"], data["concentracao"]), ([], [], [], ""))
        self.assertEqual(data["moedas"], {"pc": 0, "pp": 0, "pe": 0, "po": 0, "pl": 0})

    def test_junk_is_cleaned_and_stable(self):
        for junk in ({"inventario": "x", "magias": 3, "recursos": None, "moedas": []},
                     {"inventario": [None, 5, {"nome": ""}, {"nome": "A", "qtd": -3, "peso": float("nan"), "id": "z"},
                                     {"nome": "B", "peso": float("inf"), "id": 1}, {"nome": "C", "id": 1},
                                     {"nome": "E", "id": 10 ** 12}, {"nome": "F", "id": 10 ** 9},
                                     {"nome": "D", "tipo": "arma", "dano": ["x"], "propriedades": "leve", "ca": {}}]},
                     {"magias": [{"nome": "X", "circulo": 99, "save": "sorte", "dano": None, "classe": ["mago"]}],
                      "concentracao": ["Voo"]},
                     {"recursos": [{"nome": "R", "max": "muitos", "usados": 50, "descanso": 3}],
                      "moedas": {"po": -5, "pc": "x", "btc": 9}}):
            data = rules.normalize(junk)
            self.assertEqual(rules.normalize(data), data)
            rules.derived(data)
            rules.attacks(data)
            for field in ("inventario", "magias", "recursos"):
                ids = [known["id"] for known in data[field]]
                self.assertEqual(len(ids), len(set(ids)))

    def test_only_three_attunements_are_kept(self):
        data = sheet(inventario=[{"nome": f"Anel {n}", "requer_sintonia": True, "sintonizado": True} for n in range(5)])
        self.assertEqual(sum(known["sintonizado"] for known in data["inventario"]), 3)

    def test_concentration_on_a_removed_spell_ends(self):
        data = mage(5, spell("Voo", 3, concentracao=True))
        rules.cast(data, "Voo")
        data["magias"] = []
        self.assertEqual(rules.normalize(data)["concentracao"], "")


if __name__ == "__main__":
    unittest.main()

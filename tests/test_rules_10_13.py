"""10.13 rules: attribute limit, MOVIMENTO from VIGOR + TÉCNICA, pontos de
poder earned like experience."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from database import LSHDatabase  # noqa: E402
from fichas import (  # noqa: E402
    SheetService, base_movement, change_attributes, ficha_rules, movement_of, normalize_ficha, set_powers,
    spend_attribute,
)
from operations import OperationService  # noqa: E402


class AttributeLimitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "rules.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.kai = self.db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.operations = OperationService(self.db)
        self.sheets.set_discord_id(self.kai, "42", self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def data(self, sheet_id):
        return self.sheets.get_sheet(sheet_id, self.gm)["data"]

    def test_new_fichas_respect_the_gm_limit(self):
        self.assertEqual(self.sheets.attribute_limit(), 4)
        with self.assertRaisesRegex(ValueError, "between 0 and 4"):
            self.sheets.create_sheet("Kai", 5, 0, 0, 0, self.kai)
        sheet = self.sheets.create_sheet("Kai", 4, 4, 0, 2, self.kai)
        with self.assertRaisesRegex(ValueError, "VIGOR goes up to 4"):
            self.sheets.update_sheet(sheet, self.kai, attributes={"vigor": 5})
        self.operations.save_settings({"attribute_max": 6}, self.gm)        # the GM raises it
        self.sheets.update_sheet(sheet, self.kai, attributes={"vigor": 6})
        self.assertEqual(self.data(sheet)["atributos"]["vigor"], 6)
        for bad in (0, 21):
            with self.assertRaisesRegex(ValueError, "between 1 and 20"):
                self.operations.save_settings({"attribute_max": bad}, self.gm)

    def test_values_from_before_the_limit_may_stay_or_go_down(self):
        self.sheets.import_fichas({"Old": {"dono": 42, "atributos": {"vigor": 8, "tecnica": 1, "mente": 0,
                                                                     "nucleo": 6}}}, self.gm)
        sheet = self.sheets.list_sheets(self.gm)[0]["id"]
        self.sheets.update_sheet(sheet, self.kai, attributes={"vigor": 8, "mente": 1})   # unchanged: fine
        self.sheets.update_sheet(sheet, self.kai, attributes={"vigor": 7})
        with self.assertRaisesRegex(ValueError, "VIGOR goes up to 4"):
            self.sheets.update_sheet(sheet, self.kai, attributes={"vigor": 8})
        self.assertEqual(self.data(sheet)["vida"], 80)

    def test_research_never_raises_the_limit(self):
        # Only the GM levels attributes up (a stray "limites" from an old
        # 10.13 test build changes nothing).
        data = normalize_ficha({"atributos": {"vigor": 4}, "pesquisa": {"limites": {"vigor": 1}}})
        self.assertEqual(ficha_rules(data, 4)["attribute_caps"]["vigor"], 4)
        with self.assertRaises(ValueError):
            change_attributes(data, {"vigor": 5}, 4)


class MovementTests(unittest.TestCase):
    def test_movement_is_three_plus_half_vigor_and_tecnica(self):
        self.assertEqual(base_movement({"vigor": 0, "tecnica": 0}), 3)
        self.assertEqual(base_movement({"vigor": 1, "tecnica": 0}), 3)
        self.assertEqual(base_movement({"vigor": 1, "tecnica": 1}), 4)
        self.assertEqual(base_movement({"vigor": 4, "tecnica": 4}), 7)
        self.assertEqual(movement_of({"atributos": {"vigor": 2, "tecnica": 2}, "movimento_bonus": 1}), 6)
        self.assertEqual(movement_of({"atributos": {"vigor": 0, "tecnica": 0}, "movimento_bonus": -9}), 0)
        # An old ficha with "movimento": 5 typed in now follows the formula.
        self.assertEqual(normalize_ficha({"atributos": {"vigor": 2, "tecnica": 0}, "movimento": 9})["movimento"], 4)

    def test_raising_vigor_moves_farther(self):
        data = normalize_ficha({"atributos": {"vigor": 0, "tecnica": 0}})
        change_attributes(data, {"vigor": 2, "tecnica": 2})
        self.assertEqual(data["movimento"], 5)


class PowerPointTests(unittest.TestCase):
    def fresh(self, nucleo=0):
        data = normalize_ficha({"atributos": {"nucleo": nucleo}})
        data.pop("pontos_poder")
        data.pop("nucleo_visto")
        data.update(normalize_ficha(data))
        return data

    def test_points_accumulate_like_experience(self):
        data = self.fresh(2)
        self.assertEqual(data["pontos_poder"], 2)
        change_attributes(data, {"nucleo": 4})
        self.assertEqual(data["pontos_poder"], 4)
        change_attributes(data, {"nucleo": 1})                 # going down keeps them
        self.assertEqual(data["pontos_poder"], 4)
        change_attributes(data, {"nucleo": 4})                 # every rise counts: +3
        self.assertEqual(data["pontos_poder"], 7)
        spend_attribute(data, "nucleo")                        # research pays with NÚCLEO: kept
        self.assertEqual((data["atributos"]["nucleo"], data["pontos_poder"]), (3, 7))
        change_attributes(data, {"nucleo": 4})                 # earning it back gives a point
        self.assertEqual(data["pontos_poder"], 8)
        change_attributes(data, {"nucleo": 0})
        change_attributes(data, {"nucleo": 4})                 # capped at 10 in total
        self.assertEqual(data["pontos_poder"], 10)

    def test_ten_in_total_and_three_per_power(self):
        data = self.fresh(0)
        data["pontos_poder"] = 12
        self.assertEqual(ficha_rules(data)["power_points"], 10)
        set_powers(data, {"emissor": 3, "intensificador": 3, "manipulador": 3, "acumulador": 1})
        with self.assertRaisesRegex(ValueError, "Only 10"):
            set_powers(data, {"emissor": 3, "intensificador": 3, "manipulador": 3, "acumulador": 2})
        with self.assertRaisesRegex(ValueError, "At most 3"):
            set_powers(data, {"emissor": 4})
        data["pesquisa"] = {"por_tipo": 1, "pontos_poder": 1}   # Expansão de Manifestação
        set_powers(data, {"emissor": 4, "intensificador": 3, "manipulador": 3, "acumulador": 1})

    def test_old_fichas_keep_their_poderes(self):
        data = normalize_ficha({"atributos": {"nucleo": 2},
                                "poderes": {"emissor": 5, "intensificador": 0, "manipulador": 0, "acumulador": 0}})
        self.assertEqual(data["pontos_poder"], 5)
        set_powers(data, {"emissor": 5})                       # unchanged: allowed
        set_powers(data, {"emissor": 4})                       # down: allowed
        with self.assertRaises(ValueError):
            set_powers(data, {"emissor": 5})                   # back above 3: no


class AttributeDiceTests(unittest.TestCase):
    """Custom dice, FV costs and condition dice may name attributes."""

    def test_names_become_the_rollers_values(self):
        from fichas import clean_fv_cost, dice_for, fv_cost_range, resolve_attributes, rolar_expr
        import random
        attrs = {"vigor": 3, "tecnica": 1, "mente": 4, "nucleo": 2}
        self.assertEqual(resolve_attributes("1d2+VIGOR", attrs), "1d2+3")
        self.assertEqual(resolve_attributes("NÚCLEOd4+Mente/2-téc*2", attrs), "2d4+2-2")
        self.assertEqual(resolve_attributes("1d6+vig", {}), "1d6+0")              # no ficha: 0
        self.assertEqual(rolar_expr("1d2+VIGOR", "quantitativo", random.Random(1), attrs)[1], 4)
        for bad in ("1d2+FORCA", "VIGORR", "vigor+"):
            with self.assertRaises(ValueError):
                rolar_expr(bad)
        ficha = normalize_ficha({"atributos": attrs, "dados": {"custom": {"soco": {"expr": "1d4+VIGOR"}}}})
        self.assertEqual(dice_for(ficha, "soco")[1], "1d4+3")
        self.assertEqual(clean_fv_cost("1+MENTE/2"), "1+mente/2")
        self.assertEqual(fv_cost_range("1+MENTE/2", attrs), (3, 3))

    def test_a_ficha_saves_and_rolls_an_attribute_die(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = LSHDatabase(Path(temp.name) / "dice.sqlite3")
        gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)

        class Dice:
            def randint(self, low, high):
                return high

        sheets = SheetService(db, rng=Dice())
        sheet = sheets.create_sheet("Npc", 3, 0, 0, 0, gm)
        sheets.update_sheet(sheet, gm, custom_dice={"soco": {"expr": "1d2+VIGOR", "custo_fv": "MENTE+1"}})
        self.assertEqual(sheets.get_sheet(sheet, gm)["data"]["dados"]["custom"]["soco"]["expr"], "1d2+VIGOR")
        self.assertEqual(sheets.roll(sheet, "soco", gm)["total"], 5)               # 2 + VIGOR 3


if __name__ == "__main__":
    unittest.main()

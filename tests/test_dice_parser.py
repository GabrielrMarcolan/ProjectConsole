"""The dice parser shared (in behaviour) by the app and the Discord bot."""
import random
import unittest
from pathlib import Path

from app.fichas import clean_fv_cost, rolar_expr


class _Fixed:
    """Every die shows ``value`` (capped by its faces)."""

    def __init__(self, value):
        self.value = value

    def randint(self, low, high):
        return min(high, self.value)


class DiceParserTests(unittest.TestCase):
    def roll(self, expr, modo="quantitativo", value=3):
        return rolar_expr(expr, modo, _Fixed(value))[1]

    def test_terms_keep_their_own_sign(self):
        self.assertEqual(self.roll("d20"), 3)              # was a flat 20
        self.assertEqual(self.roll("1D8"), 3)              # was a flat 9
        self.assertEqual(self.roll("2d6-1d4"), 3)          # 6 - 3 (was 6 - 1 + 3)
        self.assertEqual(self.roll("-2+1d6"), 1)
        self.assertEqual(self.roll("3d6+2"), 11)
        self.assertEqual(self.roll("1d4-1"), 2)
        self.assertEqual(self.roll("2d20+1", "qualitativo"), 4)    # best die + flat

    def test_junk_is_refused(self):
        for expr in ("", "2x5", "fogo", "1d", "d", "1d6+"):
            with self.assertRaises(ValueError, msg=expr):
                rolar_expr(expr, "quantitativo", random.Random(0))
        with self.assertRaises(ValueError):
            rolar_expr("101d6")

    def test_fv_cost_dice_roll_as_dice(self):
        self.assertEqual(clean_fv_cost("d4"), "d4")
        self.assertEqual(self.roll(clean_fv_cost("d4"), value=2), 2)   # was a flat 4


class BrokenFichaTests(unittest.TestCase):
    """One bad ficha must not crash the battle screen / FICHAS page."""

    def test_broken_values_fall_back_instead_of_crashing(self):
        from app.battle import clean_conditions
        from app.fichas import dice_for, normalize_ficha
        broken = {"atributos": {"vigor": "abc", "mente": None, "tecnica": 2.9, "nucleo": [1]},
                  "vida": "NaN", "vida_atual": "", "forca_vontade": {}, "poderes": "x", "equipamentos": 7,
                  "dados": {"vigor": None, "tecnica": [1, 2],
                            "custom": {"velho": "2d6", "lixo": True, "sem_expr": {},
                                       "ataque_ruim": {"expr": "1d6", "ataque": {"alcance": "longe"},
                                                       "custo_fv": "muito"}}}}
        data = normalize_ficha(broken)
        self.assertEqual((data["atributos"]["vigor"], data["atributos"]["tecnica"]), (0, 2))
        self.assertEqual((data["vida"], data["vida_atual"]), (10, 10))
        self.assertEqual(dice_for(data, "velho")[1], "2d6")            # the oldest format: just the roll
        self.assertNotIn("lixo", data["dados"]["custom"])
        self.assertNotIn("ataque", data["dados"]["custom"]["ataque_ruim"])   # a plain die now
        self.assertNotIn("custo_fv", data["dados"]["custom"]["ataque_ruim"])
        for junk in (None, 5, "x", [7, True, [1]], [{"name": 3}], [{"name": "fogo", "rounds": "abc"}]):
            clean_conditions(junk)
        self.assertEqual(clean_conditions([{"name": "fogo", "rounds": "abc"}]), [{"name": "FOGO", "rounds": None}])

    def test_a_good_ficha_is_untouched(self):
        from app.fichas import normalize_ficha
        good = {"dono": 42, "principal": True, "atributos": {"vigor": 2, "tecnica": 1, "mente": 3, "nucleo": 2},
                "vida": 30, "vida_atual": 38, "forca_vontade": 40, "forca_vontade_atual": 12,
                "dados": {"custom": {"fogo": {"expr": "2d6", "modo": "quantitativo", "custo_fv": "1d4",
                                              "ataque": {"tipo": "PROJETIL", "alcance": 5}}}}}
        data = normalize_ficha(good)
        self.assertEqual((data["vida_atual"], data["forca_vontade_atual"], data["principal"]), (38, 12, True))
        self.assertEqual(data["dados"]["custom"]["fogo"], good["dados"]["custom"]["fogo"])


BOT = Path(__file__).resolve().parents[2] / "discord-bot" / "main.py"


@unittest.skipUnless(BOT.is_file(), "discord-bot folder not found")
class BotParserMatchesTests(unittest.TestCase):
    def test_bot_parser_reads_signs_too(self):
        source = BOT.read_text(encoding="utf-8")
        start = source.index("TERMO_RE = ")
        end = source.index("\ndef criar_ficha_json")
        namespace = {"re": __import__("re"), "MAX_DADOS": 100, "MAX_FACES": 1000, "random": _Fixed(3)}
        exec(source[start:end], namespace)
        self.assertEqual(namespace["rolar_expr"]("2d6-1d4")[1], 3)
        self.assertEqual(namespace["rolar_expr"]("d20+1")[1], 4)


if __name__ == "__main__":
    unittest.main()

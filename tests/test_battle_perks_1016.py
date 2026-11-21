"""10.16 (order.txt answers on the 10.15 checklist): half cover, the perks
the app now applies itself (Contágio / Necrose through an attack that
poisons, Leitura de Campo's mark, Supressão, Pele de Aço, Reforço Ósseo,
the aura switch) and the GM's own difficult terrains."""
import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from perk_checks_1013 import Env  # noqa: E402

from app.battle import (DIFFICULT_COST, MARK, SUPPRESSION, BattleService, clean_terrain_name,  # noqa: E402
                        reachable_cells, tile_move_cost)
from app.fichas import clean_on_hit, on_hit_text  # noqa: E402
from app.layouts import clean_layout  # noqa: E402
from app.migrations import _battle_perks_and_terrains  # noqa: E402
from app.research import RESEARCH_NODES  # noqa: E402
from app.research_texts_1015 import TEXTS_10_15  # noqa: E402

NODES = {key: (name, effect) for key, _tree, _parent, _tier, name, effect in RESEARCH_NODES}


class OnHitTests(unittest.TestCase):
    def test_parsing(self):
        self.assertEqual(clean_on_hit("envenenado 2"), {"nome": "ENVENENADO", "rodadas": 2})
        self.assertEqual(clean_on_hit({"nome": "Queimando", "rodadas": None}), {"nome": "QUEIMANDO", "rodadas": None})
        self.assertEqual(clean_on_hit("sangrando"), {"nome": "SANGRANDO", "rodadas": None})
        for empty in ("", None, "-", "nenhuma"):
            self.assertIsNone(clean_on_hit(empty))
        for bad in ("ENVENENADO 99", "X" * 30):
            with self.assertRaises(ValueError):
                clean_on_hit(bad)
        self.assertEqual(on_hit_text({"nome": "ENVENENADO", "rodadas": 2}), "ENVENENADO 2")

    def test_a_die_keeps_it_on_the_ficha(self):
        env = Env()
        try:
            dice = dict(env.data()["dados"]["custom"])
            dice["toxina"] = {"expr": "1d4", "condicao": "ENVENENADO 2", "custo_fv": "1"}
            env.sheets.update_sheet(env.kai_sheet, env.kai, custom_dice=dice)
            self.assertEqual(env.data()["dados"]["custom"]["toxina"]["condicao"],
                             {"nome": "ENVENENADO", "rodadas": 2})
        finally:
            env.close()


class CoverAndMarkTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(["neu_multidirecional"])
        self.fight = self.env.battle()
        # Kai (2,2) attacked by Thug from (5,2): a fence at (4,2) between them.
        self.fight.move_pin(self.env.zed_pin, 7, 6, self.env.gm)
        self.fight.move_pin(self.env.thug, 5, 2, self.env.gm)
        self.fight.set_tiles(self.env.session, [(4, 2)], "COVER", self.env.gm)

    def tearDown(self):
        self.env.close()

    def waiting(self):
        return self.fight.session_state(self.env.session, self.env.kai)["reactions"]

    def acerto_of(self, who=None):
        request = self.fight.pending_requests(self.env.gm)[-1]
        return request["payload"]["reacao"]["acerto"]

    def test_half_cover_rolls_the_acerto_twice_and_keeps_the_worse(self):
        self.fight.npc_attack(self.env.thug, self.env.kai_pin, "Tiro", "1d20", "4", self.env.gm)
        acerto = self.acerto_of()
        self.assertEqual(len(acerto["desvantagem"]), 2)
        self.assertEqual(acerto["total"], min(acerto["desvantagem"]))

    def test_a_lobbed_attack_flies_over_it(self):
        shape = {"tipo": "AREA", "trajetoria": "ARCO", "alcance": 6, "raio": 0}
        self.fight.npc_attack(self.env.thug, self.env.kai_pin, "Granada", "1d20", "4", self.env.gm,
                              aim=(2, 2), ataque=shape)
        self.assertNotIn("desvantagem", self.acerto_of())

    def test_no_cover_in_between_no_disadvantage(self):
        self.fight.set_tiles(self.env.session, [(4, 2)], "FLOOR", self.env.gm)
        self.fight.npc_attack(self.env.thug, self.env.kai_pin, "Tiro", "1d20", "4", self.env.gm)
        self.assertNotIn("desvantagem", self.acerto_of())

    def test_leitura_de_campo_marks_an_enemy(self):
        used = self.fight.request_perk(self.env.kai_pin, "neu_multidirecional", "", self.env.kai,
                                       target_pin_id=self.env.thug)
        self.assertFalse(used["pending"])                                 # no GM needed
        thug = self.env.pin(self.env.thug)
        self.assertEqual([(c["name"], c.get("by")) for c in thug["conditions"]], [(MARK, self.env.kai_pin)])
        with self.assertRaisesRegex(ValueError, "already used"):
            self.fight.request_perk(self.env.kai_pin, "neu_multidirecional", "", self.env.kai,
                                    target_pin_id=self.env.thug)
        # The Ally (Kai's side) attacks Thug through the fence: +2, no disadvantage.
        self.fight.move_pin(self.env.ally, 3, 2, self.env.gm)
        self.fight.set_tiles(self.env.session, [(4, 2)], "COVER", self.env.gm)
        with self.env.db.connect() as con:
            session = self.fight._session(con, self.env.session)
            got = self.fight._acerto_against(con, session, self.fight._pin(con, self.env.ally),
                                             self.fight._pin(con, self.env.thug),
                                             {"total": 10, "expr": "1d20", "details": []})
        self.assertEqual(got["total"], 12)
        self.assertNotIn("desvantagem", got)
        # It can't be used on someone of your own side, and ends with the battle.
        self.fight.end_battle(self.env.session, self.env.gm)
        self.assertEqual(self.env.pin(self.env.thug)["conditions"], [])

    def test_the_mark_by_name_from_discord(self):
        with self.assertRaisesRegex(ValueError, "pick who"):
            self.fight.request_perk(self.env.kai_pin, "neu_multidirecional", "nobody", self.env.kai)
        with self.assertRaisesRegex(ValueError, "on an enemy"):
            self.fight.request_perk(self.env.kai_pin, "neu_multidirecional", "", self.env.kai,
                                    target_pin_id=self.env.ally)
        used = self.fight.request_perk(self.env.kai_pin, "neu_multidirecional", "thug", self.env.kai)
        self.assertEqual(used["target"], "Thug")


class SuppressionTests(unittest.TestCase):
    def test_half_damage_from_that_enemy_only_and_not_on_top_of_pele_de_aco(self):
        env = Env(["bsh_supressao", "bsh_resistencia"])
        try:
            fight = env.battle(seed=5)
            fight.request_perk(env.kai_pin, "bsh_supressao", "", env.kai, target_pin_id=env.thug)
            entry = next(c for c in env.pin(env.kai_pin)["conditions"] if c["name"] == SUPPRESSION)
            self.assertTrue(2 <= entry["rounds"] <= 4 and entry["by"] == env.thug)          # 2d2 rounds
            with env.db.connect() as con:
                kai, thug, ally = (fight._pin(con, pid) for pid in (env.kai_pin, env.thug, env.ally))
                self.assertEqual(fight._adjust_hit(con, thug, kai, 10, "poder", []), 5)
                self.assertEqual(fight._adjust_hit(con, ally, kai, 10, "poder", []), 10)   # someone else
                self.assertEqual(fight._adjust_hit(con, thug, kai, 10, "poder", [], halved=True), 10)
            fight.end_battle(env.session, env.gm)
            self.assertEqual(env.pin(env.kai_pin)["conditions"], [])
        finally:
            env.close()


class AuraSwitchTests(unittest.TestCase):
    def test_off_by_default_on_heals_and_costs_fv_off_when_out_of_fv(self):
        env = Env(["cel_continua"])
        try:
            fight = env.battle()
            fight.adjust_hp(env.ally, -5, env.gm)
            with env.db.connect() as con:
                fight._aura_heal(con, env.session, fight._pin(con, env.ally), [])
            self.assertEqual(env.hp(env.ally), 15)                          # off: nothing
            self.assertEqual(env.pin(env.kai_pin)["aura"], {"on": False})
            fight.set_aura(env.kai_pin, True, env.kai)
            with env.db.connect() as con:
                fight._aura_heal(con, env.session, fight._pin(con, env.ally), [])
            self.assertEqual(env.hp(env.ally), 17)
            fv = env.data()["forca_vontade_atual"]
            with env.db.connect() as con:
                fight._aura_upkeep(con, fight._pin(con, env.kai_pin), events := [])
            self.assertTrue(1 <= fv - env.data()["forca_vontade_atual"] <= 3)
            env.sheets.adjust_stats(env.kai_sheet, env.gm, vontade=0, absolute=True)
            with env.db.connect() as con:
                fight._aura_upkeep(con, fight._pin(con, env.kai_pin), events)
            self.assertEqual(env.pin(env.kai_pin)["aura"], {"on": False})
            self.assertIn("goes off", events[-1])
            with self.assertRaisesRegex(ValueError, "No FV"):
                fight.set_aura(env.kai_pin, True, env.kai)
            with self.assertRaises(PermissionError):
                fight.set_aura(env.kai_pin, True, env.zed)                  # someone else's
        finally:
            env.close()

    def test_without_the_perk(self):
        env = Env()
        try:
            fight = env.battle()
            with self.assertRaisesRegex(ValueError, "doesn't have"):
                fight.set_aura(env.kai_pin, True, env.kai)
            self.assertIsNone(env.pin(env.kai_pin)["aura"])
            self.assertEqual(env.pin(env.kai_pin)["reforco"], 0)
        finally:
            env.close()


class ReforcoTests(unittest.TestCase):
    def test_the_button_shows_what_it_would_undo(self):
        env = Env(["bio_osseo"])
        try:
            fight = env.battle()
            self.assertEqual(env.pin(env.kai_pin)["reforco"], 0)             # no hit yet
            with env.db.connect() as con:
                fight._after_hit(con, fight._pin(con, env.thug), fight._pin(con, env.kai_pin), 9, None, [])
            self.assertEqual(env.pin(env.kai_pin)["reforco"], 6)              # 3 × VIGOR 2 of the 9
            hp = env.hp(env.kai_pin)
            self.assertEqual(fight.use_reforco(env.kai_pin, env.kai), 6)
            self.assertEqual(env.hp(env.kai_pin), hp + 6)
            self.assertEqual(env.pin(env.kai_pin)["reforco"], 0)
        finally:
            env.close()


class TerrainTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(["bsh_adaptacao"])
        self.fight = self.env.battle()

    def tearDown(self):
        self.env.close()

    def test_gm_terrains_are_difficult_and_follow_renames(self):
        gm = self.env.gm
        mud = self.fight.save_terrain_type("Lama", "#6b4f2a", gm)
        with self.assertRaisesRegex(ValueError, "already"):
            self.fight.save_terrain_type("LAMA", "#000000", gm)
        for bad in ("WALL", "x", "lama!", "half cover"):
            with self.assertRaises(ValueError):
                clean_terrain_name(bad)
        with self.assertRaises(PermissionError):
            self.fight.save_terrain_type("Gelo", "#ffffff", self.env.kai)
        with self.assertRaisesRegex(ValueError, "Unknown tile"):
            self.fight.set_tiles(self.env.session, [(4, 4)], "GELO", gm)
        self.fight.set_tiles(self.env.session, [(4, 4), (5, 5)], "LAMA", gm)
        state = self.fight.session_state(self.env.session, self.env.kai)
        self.assertEqual(state["session"]["terrains"], [{"name": "LAMA", "color": "#6b4f2a"}])
        self.assertEqual(state["session"]["tiles"]["4,4"], "LAMA")
        self.assertEqual((tile_move_cost("LAMA"), tile_move_cost("WATER"), tile_move_cost("COVER"),
                          tile_move_cost(None)), (DIFFICULT_COST, 2, 1, 1))
        tiles = {f"{x},{y}": "LAMA" for x in range(6) for y in range(6)}
        slow = reachable_cells((0, 0), 4, 6, 6, tiles)
        free = reachable_cells((0, 0), 4, 6, 6, tiles, free_terrain=True)
        self.assertLess(len(slow), len(free))
        self.fight.save_terrain_type("Lodo", "#7a5c33", gm, type_id=mud)            # rename: the map follows
        self.assertEqual(self.fight.session_state(self.env.session, gm)["session"]["tiles"]["4,4"],
                         "LODO")
        self.fight.delete_terrain_type(mud, gm)                                     # delete: back to floor
        self.assertNotIn("4,4", self.fight.session_state(self.env.session, gm)["session"]["tiles"])

    def test_layouts_keep_gm_terrains(self):
        layout = clean_layout({"name": "Pântano", "cols": 8, "rows": 8, "tiles": {"1,1": "lama", "2,2": "COVER"}})
        self.assertEqual(layout["tiles"], {"1,1": "LAMA", "2,2": "COVER"})
        with self.assertRaises(ValueError):
            clean_layout({"name": "X", "cols": 8, "rows": 8, "tiles": {"1,1": "???"}})


class MigrationTests(unittest.TestCase):
    def test_new_texts_and_the_terrain_table(self):
        env = Env()
        try:
            with env.db.connect() as con:
                for key, (name, effect) in TEXTS_10_15.items():
                    con.execute("UPDATE research_nodes SET name=?, effect=? WHERE node_key=?", (name, effect, key))
                con.execute("UPDATE research_nodes SET effect='Do mestre.' WHERE node_key='bsh_resistencia'")
                _battle_perks_and_terrains(con, False)
                nodes = {r["node_key"]: (r["name"], r["effect"]) for r in con.execute(
                    "SELECT node_key, name, effect FROM research_nodes").fetchall()}
                con.execute("SELECT COUNT(*) FROM battle_terrain_types").fetchone()
            self.assertEqual(nodes["bio_osseo"], NODES["bio_osseo"])
            self.assertEqual(nodes["bsh_resistencia"][1], "Do mestre.")             # the GM's edit stays
            for key, old in TEXTS_10_15.items():
                self.assertNotEqual(NODES[key], old, key)                           # each one really changed
        finally:
            env.close()


if __name__ == "__main__":
    unittest.main()

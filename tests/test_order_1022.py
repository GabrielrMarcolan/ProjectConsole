"""10.22 (order.txt): the TEST COPY, the refresh lane, modular costs, the
standard punch, attacks at empty tiles, Contra-Ataque Paciente, the
INVENTÁRIO (weapons, buffs, loot, consumables, research, the Blood
Revolver), pin pictures, follow / carry, the short battle log, UPDATES."""
import base64
import hashlib
import io
import os
import random
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401

from app import discord_webhooks  # noqa: E402
from app import updater  # noqa: E402
from app.database import LSHDatabase  # noqa: E402
from app.fichas import SheetService, clean_fv_cost, cost_range, ficha_data  # noqa: E402
from app.inventory import InventoryService  # noqa: E402
from app.migrations import MIGRATIONS, apply_migrations  # noqa: E402
from app.test_copy import copy_info, make_test_copy, pending_upgrade  # noqa: E402
from perk_checks_1013 import Env, check  # noqa: E402


class TestCopyTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def test_the_copy_has_the_data_and_the_new_version(self):
        main = LSHDatabase(self.folder / "main.sqlite3")
        gm = main.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.assertTrue(gm)
        info = make_test_copy(main, self.folder / "copy.sqlite3")
        self.assertEqual(info["version"], MIGRATIONS[-1].version)
        copy = LSHDatabase(self.folder / "copy.sqlite3")
        self.assertEqual(copy.authenticate("gm", "secure-password-123")["username"], "gm")
        copy.create_user("tester", "T", "secure-password-999", rank="AGENTE")     # writes go to the copy only
        self.assertIsNone(main.authenticate("tester", "secure-password-999"))
        self.assertEqual(copy_info(self.folder / "copy.sqlite3")["source_version"], str(MIGRATIONS[-1].version))

    def test_an_older_main_database_is_copied_and_updated_but_never_touched(self):
        path = self.folder / "old.sqlite3"
        con = sqlite3.connect(path)
        con.row_factory = sqlite3.Row
        apply_migrations(con, False, up_to=40)
        con.commit()
        con.close()
        old = LSHDatabase(path, initialize=False)
        self.assertEqual(pending_upgrade(old), (40, MIGRATIONS[-1].version))       # the app won't update it alone
        info = make_test_copy(old, self.folder / "copy.sqlite3")
        self.assertEqual((info["source_version"], info["version"]), ("40", MIGRATIONS[-1].version))
        self.assertEqual(pending_upgrade(LSHDatabase(path, initialize=False)), (40, MIGRATIONS[-1].version))

    def test_discord_is_off_on_a_copy(self):
        discord_webhooks.suspend("TEST COPY")
        try:
            self.assertEqual(discord_webhooks._post("https://discord.com/api/webhooks/1/x", {"content": "hi"}), 204)
        finally:
            discord_webhooks.suspend("")
        self.assertFalse(discord_webhooks.suspended())


class CostTests(unittest.TestCase):
    def test_parts_take_vida_and_fv(self):
        self.assertEqual(clean_fv_cost("1d4"), "1d4")                               # old costs stay as they were
        self.assertEqual(clean_fv_cost("2d3 VIDA, 1d3 FV, 3d3+VIGOR FV"), "2d3 VIDA, 1d3 FV, 3d3+vigor FV")
        ranges = cost_range("2d3 VIDA, 1d3 FV, 3d3+VIGOR FV", {"vigor": 2})
        self.assertEqual(ranges, {"FV": (6, 14), "VIDA": (2, 6)})
        with self.assertRaises(ValueError):
            clean_fv_cost("2d3 OURO")

    def test_a_vida_cost_is_paid_in_battle(self):
        env = Env()
        try:
            env.sheets.update_sheet(env.kai_sheet, env.kai, custom_dice={
                "sangue": {"expr": "1d4", "custo_fv": "2 VIDA, 1 FV"}})
            fight = env.battle()
            before = env.data()
            roll = fight.damage_roll(env.kai_pin, "sangue", env.thug, env.gm)
            after = env.data()
            self.assertEqual(before["vida_atual"] - after["vida_atual"], 2)
            self.assertEqual(before["forca_vontade_atual"] - after["forca_vontade_atual"], 1)
            self.assertIn("−2 VIDA", roll["cost_text"])
            env.sheets.adjust_stats(env.kai_sheet, env.gm, vida=2, vontade=after["forca_vontade_atual"], absolute=True)
            with self.assertRaisesRegex(ValueError, "knock"):
                fight.damage_roll(env.kai_pin, "sangue", env.thug, env.gm)
        finally:
            env.close()


class PunchAndEmptyTileTests(unittest.TestCase):
    def test_everyone_can_punch_an_adjacent_target_and_it_is_never_saved(self):
        env = Env()
        try:
            fight = env.battle()
            zed = env.pin(env.zed_pin)
            self.assertIn("Soco", zed["custom_dice"])                               # Zed has no punch of his own
            self.assertTrue(zed["dice_info"]["Soco"]["padrao"])
            with self.assertRaisesRegex(ValueError, "Too far"):
                fight.damage_roll(env.zed_pin, "Soco", env.thug, env.zed)
            with env.db.connect() as con:
                con.execute("UPDATE battle_pins SET grid_x=4, grid_y=2 WHERE id=?", (env.zed_pin,))
                con.execute("UPDATE battle_sessions SET turn_pin_id=? WHERE id=?", (env.zed_pin, env.session))
            roll = fight.damage_roll(env.zed_pin, "Soco", env.thug, env.zed)
            self.assertTrue(roll["pending"])
            self.assertNotIn("Soco", env.data(env.zed_sheet)["dados"]["custom"])     # not one of the fichas' dice
            kai = env.pin(env.kai_pin)
            self.assertIn("Soco_padrão", kai["custom_dice"])                        # Kai's own "soco" stays his
        finally:
            env.close()

    def test_an_empty_tile_is_a_miss_and_a_hidden_enemy_there_is_hit(self):
        env = Env()
        try:
            fight = env.battle()
            missed = fight.damage_roll(env.kai_pin, "pistola", None, env.kai, aim=(5, 5))
            self.assertTrue(missed["missed"])
            fight.update_pin(env.thug, env.gm, hidden=True)
            with env.db.connect() as con:
                con.execute("UPDATE battle_pins SET grid_x=4, grid_y=6 WHERE id=?", (env.thug,))
                con.execute("UPDATE battle_pins SET flags_json='{}' WHERE id=?", (env.kai_pin,))
            guess = fight.damage_roll(env.kai_pin, "soco", None, env.kai, aim=(4, 6))   # a plain die at a tile
            self.assertEqual(guess["target"], "?")                                  # the name stays hidden
            self.assertTrue(guess["pending"])
            requests = fight.pending_requests(env.gm)
            self.assertTrue(any(request["target_pin_id"] == env.thug for request in requests))
            log = fight.session_state(env.session, env.kai)["session"]["log"]
            self.assertFalse(any("Thug" in line for line in log[-3:]), log[-3:])
        finally:
            env.close()


class CounterPerkTests(unittest.TestCase):
    def test_resposta_instantanea_has_the_patient_counter(self):
        ok, note = check("neu_instantanea")
        self.assertTrue(ok, note)


def _gm_and_kai():
    folder = Path(tempfile.mkdtemp())
    db = LSHDatabase(folder / "inv.sqlite3")
    gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
    kai = db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
    sheets = SheetService(db)
    sheets.set_discord_id(kai, "42", gm)
    sheet = sheets.create_sheet("Kai", 2, 3, 2, 1, kai)
    return db, gm, kai, sheets, sheet


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.db, self.gm, self.kai, self.sheets, self.sheet = _gm_and_kai()
        self.inv = InventoryService(self.db, rng=random.Random(3))

    def data(self):
        return self.sheets.get_sheet(self.sheet, self.kai)["data"]

    def test_weapons_and_gear_give_their_attack_and_buffs_only_when_equipped(self):
        vest = self.inv.save_item_type(self.gm, "Colete Tático", "EQUIPAMENTO", "torso", spec={
            "bonus": {"vida": 5, "movimento": -1, "acerto": 1, "resistencia": {"arma": 2}}}, research_resources=3)
        base = self.data()
        row = self.inv.give_item(self.sheet, vest, 1, self.gm, "Loot: mission 2")
        self.assertEqual(self.data()["vida"], base["vida"])                         # not equipped yet
        self.inv.equip(row, self.kai)
        data = self.data()
        self.assertEqual((data["vida"], data["movimento"]), (base["vida"] + 5, base["movimento"] - 1))
        self.assertEqual(data["equipamentos"]["torso"], "Colete Tático")
        from app.fichas import item_resistance
        self.assertEqual(item_resistance(data, "arma"), 2)
        self.inv.equip(row, self.kai, False)
        self.assertEqual(self.data()["vida"], base["vida"])
        self.assertIsNone(self.data()["equipamentos"]["torso"])

    def test_players_only_equip_what_the_ficha_has(self):
        with self.assertRaises(PermissionError):
            self.sheets.update_sheet(self.sheet, self.kai, equipment={"arma": "Bazuca"})
        self.sheets.update_sheet(self.sheet, self.gm, equipment={"arma": "Faca velha"})   # the GM may type
        self.assertEqual(self.data()["equipamentos"]["arma"], "Faca velha")

    def test_the_blood_revolver(self):
        revolver = next(item for item in self.inv.item_types(self.gm) if item["name"] == "Revólver de Sangue")
        row = self.inv.give_item(self.sheet, revolver["id"], 1, self.gm)
        self.inv.equip(row, self.kai)
        die = self.data()["dados"]["custom"]["Revólver de Sangue"]
        self.assertEqual((die["expr"], die["custo_item"]), ("1d8", "1d4 VIDA"))
        # its attack survives the FICHAS editor saving the other dice
        self.sheets.update_sheet(self.sheet, self.kai, custom_dice={"chute": {"expr": "1d4"}})
        self.assertIn("Revólver de Sangue", self.data()["dados"]["custom"])
        before = self.data()["vida_atual"]
        text = self.inv.set_load(row, "Sangue Ácido", self.kai)                     # changing the blood costs VIDA
        self.assertLess(self.data()["vida_atual"], before)
        self.assertIn("Sangue Ácido", text)
        die = self.data()["dados"]["custom"]["Revólver de Sangue"]
        self.assertEqual((die["expr"], die["condicao"]["nome"]), ("1d8+1d4", "ENVENENADO"))

    def test_the_first_use_in_each_battle_costs_once(self):
        env = Env()
        try:
            inv = InventoryService(env.db, rng=random.Random(1))
            revolver = next(item for item in inv.item_types(env.gm) if item["name"] == "Revólver de Sangue")
            inv.equip(inv.give_item(env.kai_sheet, revolver["id"], 1, env.gm), env.gm)
            fight = env.battle()
            first = fight.damage_roll(env.kai_pin, "Revólver de Sangue", None, env.gm, aim=(3, 2))
            self.assertIn("VIDA", first["cost_text"])
            self.assertIn("1st use", first["cost_text"])
            again = fight.damage_roll(env.kai_pin, "Revólver de Sangue", None, env.gm, aim=(3, 2))
            self.assertNotIn("VIDA", again.get("cost_text") or "")
        finally:
            env.close()

    def test_use_and_give_to_research(self):
        kit = self.inv.save_item_type(self.gm, "Kit Médico", "CONSUMIVEL", spec={"uso": {"vida": "5"}},
                                      research_resources=2, research_data=1)
        row = self.inv.give_item(self.sheet, kit, 3, self.gm)
        self.sheets.adjust_stats(self.sheet, self.gm, vida=-8)
        before = self.data()["vida_atual"]
        self.assertIn("+5 VIDA", self.inv.use_item(row, self.kai))
        self.assertEqual(self.data()["vida_atual"], before + 5)
        result = self.inv.donate_item(row, 2, self.kai)
        self.assertEqual((result["resources"], result["data"]), (4, 2))
        with self.db.connect() as con:
            money = con.execute("SELECT resources_balance, data_balance FROM user_economy WHERE user_id=?",
                                (self.kai,)).fetchone()
            self.assertEqual((money[0], money[1]), (4, 2))
            self.assertIsNone(con.execute("SELECT 1 FROM sheet_items WHERE id=?", (row,)).fetchone())

    def test_only_the_gm_makes_and_gives_items_and_retires_owned_ones(self):
        with self.assertRaises(PermissionError):
            self.inv.save_item_type(self.kai, "Hack", "MATERIAL")
        ore = self.inv.save_item_type(self.gm, "Minério", "MATERIAL", research_data=1)
        with self.assertRaises(PermissionError):
            self.inv.give_item(self.sheet, ore, 1, self.kai)
        self.inv.give_item(self.sheet, ore, 1, self.gm)
        self.assertEqual(self.inv.delete_item_type(self.gm, ore), "retired")
        with self.assertRaises(ValueError):
            self.inv.save_item_type(self.gm, "Espada", "ARMA")                      # a weapon needs a DANO


class TokenTests(unittest.TestCase):
    def test_pin_pictures(self):
        db, gm, kai, sheets, sheet = _gm_and_kai()
        png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 64).decode()
        with self.assertRaises(ValueError):
            sheets.set_token(sheet, kai, base64.b64encode(b"<html>").decode())
        sheets.set_token(sheet, kai, png)
        found = sheets.tokens([sheet])
        self.assertEqual(found[sheet]["image"], png)
        self.assertEqual(sheets.tokens([sheet], {sheet: found[sheet]["version"]}), {})   # only when it changed
        zed = db.create_user("zed", "Zed", "secure-password-789", rank="AGENTE")
        with self.assertRaises(PermissionError):
            sheets.set_token(sheet, zed, png)


class CarryFollowTests(unittest.TestCase):
    def test_carry_follow_and_drop(self):
        from app.battle import carry_penalty
        self.assertEqual((carry_penalty("COSTAS", 0), carry_penalty("COSTAS", 4), carry_penalty("COLO", 2)),
                         (4, 0, 3))
        env = Env()
        try:
            fight = env.battle()
            speed = env.pin(env.kai_pin)["move_speed"]
            with self.assertRaisesRegex(ValueError, "won't let you"):
                fight.carry(env.kai_pin, env.thug, "COLO", env.kai)               # an enemy on its feet
            fight.carry(env.kai_pin, env.ally, "COSTAS", env.kai)
            self.assertEqual(env.pin(env.kai_pin)["move_speed"], max(1, speed - carry_penalty("COSTAS", 2)))
            with self.assertRaisesRegex(ValueError, "carried"):
                fight.move_pin(env.ally, 5, 5, env.gm)
            fight.move_pin(env.kai_pin, 2, 4, env.kai)
            ally = env.pin(env.ally)
            self.assertEqual((ally["grid_x"], ally["grid_y"]), (2, 4))
            fight.drop(env.kai_pin, env.kai)
            ally = env.pin(env.ally)
            self.assertNotEqual((ally["grid_x"], ally["grid_y"]), (2, 4))
            self.assertIsNone(ally["carried_by"])
            fight.set_follow(env.zed_pin, env.kai_pin, env.gm)
            fight.move_pin(env.kai_pin, 1, 6, env.gm)
            zed = env.pin(env.zed_pin)
            self.assertLessEqual(max(abs(zed["grid_x"] - 1), abs(zed["grid_y"] - 6)), 1)
            fight.move_pin(env.zed_pin, zed["grid_x"], max(0, zed["grid_y"] - 1), env.gm)   # walks alone: stops
            self.assertIsNone(env.pin(env.zed_pin)["following"])
        finally:
            env.close()


class CarryAcrossTheBattleEnd(unittest.TestCase):
    def test_closing_the_operation_puts_the_load_down(self):
        from app.operations import OperationService
        env = Env()
        try:
            fight = env.battle()
            fight.carry(env.kai_pin, env.ally, "COSTAS", env.gm)
            OperationService(env.db).close_operation(env.gm)               # it ends the battle too
            ally, kai = env.pin(env.ally), env.pin(env.kai_pin)
            self.assertNotEqual((ally["grid_x"], ally["grid_y"]), (kai["grid_x"], kai["grid_y"]))
            self.assertIsNone(ally["carried_by"])
        finally:
            env.close()


class RecentLogTests(unittest.TestCase):
    def test_short_lines(self):
        from qt_app import recent_actions
        lines = recent_actions(["19:51  Kai joined (player)", "19:52  Kai hit Thug with soco: 4 damage // -3 FV",
                                "19:53  Thug is DEFEATED"], 3)
        self.assertEqual(lines, ["☠ Thug is DEFEATED", "💥 Kai hit Thug with soco: 4 damage · -3 FV"])


class _Response(io.BytesIO):
    def __init__(self, data, kind="application/octet-stream", url=""):
        super().__init__(data)
        self.headers = {"Content-Type": kind, "Content-Length": str(len(data))}
        self.url = url

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class UpdaterTests(unittest.TestCase):
    def test_links_and_versions(self):
        link = "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view?usp=sharing"
        self.assertEqual(updater.direct_url(link),
                         "https://drive.usercontent.google.com/download?id=1AbCdEfGhIjKlMnOp&export=download&confirm=t")
        self.assertTrue(updater.is_newer("10.22.1", "10.22.0"))
        self.assertFalse(updater.is_newer("10.9.0", "10.22.0"))
        self.assertEqual(updater.clean_link(r"\\GM-PC\lsh\LSH-Setup.exe"), r"\\GM-PC\lsh\LSH-Setup.exe")
        with self.assertRaises(ValueError):
            updater.clean_link("ftp://x")

    def test_only_the_gm_publishes(self):
        db, gm, kai, _sheets, _sheet = _gm_and_kai()
        service = updater.UpdateService(db)
        with self.assertRaises(PermissionError):
            service.publish(kai, "10.22.0", "https://example.com/LSH-Setup.exe")
        service.publish(gm, "10.22.0", "https://example.com/LSH-Setup.exe", "a" * 64, "New items")
        self.assertEqual(service.published()["version"], "10.22.0")
        service.withdraw(gm)
        self.assertIsNone(service.published())

    def test_download_checks_the_file(self):
        folder = Path(tempfile.mkdtemp())
        payload = b"MZ" + os.urandom(updater.MIN_SIZE)
        digest = hashlib.sha256(payload).hexdigest()
        # Google Drive's "can't scan for viruses" page first, then the file.
        page = ('<form id="download-form" action="https://drive.usercontent.google.com/download" method="get">'
                '<input type="hidden" name="id" value="1AbCdEfGhIjKlMnOp"><input type="hidden" name="uuid" '
                'value="u-1"></form>').encode()
        answers = [_Response(page, "text/html; charset=utf-8", "https://drive.usercontent.google.com/download"),
                   _Response(payload)]
        asked = []

        def opener(request, timeout=0):
            asked.append(request.full_url)
            return answers.pop(0)

        target = updater.download("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view", folder / "s.exe",
                                  opener=opener)
        self.assertIn("uuid=u-1", asked[-1])
        self.assertTrue(updater.verify(target, digest))
        with self.assertRaises(updater.DownloadError):
            updater.verify(target, "b" * 64)
        local = folder / "share.exe"
        local.write_bytes(payload)
        copied = updater.download(str(local).replace("/", "\\") if os.name == "nt" else str(local), folder / "c.exe")
        self.assertEqual(copied.read_bytes(), payload)


class PollLaneTests(unittest.TestCase):
    def test_a_refresh_runs_beside_a_request(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from app.qt_auth import AuthController
        auth = AuthController()
        auth._workers.waitForDone(5000)
        QCoreApplication.processEvents()
        auth._db, auth._user = object(), {"id": 1}
        results = []
        self.assertTrue(auth.run_background(lambda: 1, results.append))
        self.assertTrue(auth.busy)
        self.assertTrue(auth.run_poll("battle", lambda: 2, results.append))      # not blocked by the request
        self.assertFalse(auth.run_poll("battle", lambda: 3, results.append))     # one per key at a time
        auth._workers.waitForDone(5000)
        for _ in range(20):
            QCoreApplication.processEvents()
        self.assertEqual(sorted(results), [1, 2])
        self.assertFalse(auth.busy)


if __name__ == "__main__":
    unittest.main()

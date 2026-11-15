"""The Discord bot's bridge (discord-bot/lsh_bridge.py) against a temp database.

Skipped when the bot folder is not next to ProjectConsole."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

from app.battle import BattleService
from app.database import LSHDatabase
from app.fichas import SheetService
from app.operations import OperationService

# These fixtures start operations on bare maps with no Mission Bank.
OperationService.require_mission = False

BRIDGE = Path(__file__).resolve().parents[2] / "discord-bot" / "lsh_bridge.py"


class _Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        return self.values.pop(0)


@unittest.skipUnless(BRIDGE.is_file(), "discord-bot folder not found")
class DiscordBridgeTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("lsh_bridge_under_test", BRIDGE)
        self.bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.bridge)
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "bridge.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.player = self.db.create_user("p", "Player", "secure-password-456", rank="AGENTE")
        self.battle = BattleService(self.db, rng=_Dice(9, 14))
        # Point the bridge at the temp database and temp files instead of the
        # real ones (its fichas.json mirror must never touch the bot's file).
        self.bridge.FICHAS_FILE = Path(self.temp.name) / "fichas.json"
        self.bridge.PENDING_FILE = Path(self.temp.name) / "fichas.pending"
        self.bridge._state.update(tried=True, db=self.db, sheets=SheetService(self.db), battle=self.battle)

    def tearDown(self):
        self.temp.cleanup()

    def test_fichas_json_mirrors_the_database_and_offline_edits_are_pushed(self):
        import json
        ficha = {"dono": 42, "atributos": {"vigor": 1, "tecnica": 0, "mente": 0, "nucleo": 1},
                 "vida": 20, "vida_atual": 20, "forca_vontade": 10, "forca_vontade_atual": 10}
        self.bridge.save_fichas({"Kai": ficha})
        mirrored = json.loads(self.bridge.FICHAS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(mirrored["Kai"]["vida_atual"], 20)                 # the JSON follows the DB
        # The bot edited fichas.json while the database was down -> marked pending.
        self.bridge.FICHAS_FILE.write_text(json.dumps({"Kai": dict(ficha, vida_atual=3)}), encoding="utf-8")
        self.bridge.mark_pending()
        db = self.bridge._state["db"]
        self.bridge._state.update(db=None, tried=True, retry_at=0.0)
        self.bridge._connect = lambda: True  # reconnect is simulated: run the push directly
        self.bridge._state["db"] = db
        self.assertEqual(self.bridge._push_pending(), 1)
        self.assertFalse(self.bridge.PENDING_FILE.exists())
        self.assertEqual(SheetService(self.db).list_sheets(self.gm)[0]["data"]["vida_atual"], 3)  # file won
        self.assertEqual(self.bridge._push_pending(), 0)                    # nothing pending anymore

    def test_failed_database_write_falls_back_without_losing_the_edit(self):
        class Broken:
            def connect(self):
                raise OSError("database down")
        self.bridge._state["db"] = Broken()
        self.assertFalse(self.bridge.save_fichas({"Kai": {"dono": 1}}))     # bot then writes the file

    def test_fichas_round_trip_and_only_changed_sheets_are_written(self):
        self.assertEqual(self.bridge.load_fichas(), {})
        ficha = {"dono": 42, "atributos": {"vigor": 1, "tecnica": 0, "mente": 0, "nucleo": 1},
                 "vida": 20, "vida_atual": 20, "forca_vontade": 10, "forca_vontade_atual": 10}
        self.assertTrue(self.bridge.save_fichas({"Kai": ficha}))
        fichas = self.bridge.load_fichas()
        self.assertEqual(fichas["Kai"]["vida_atual"], 20)
        # The app changes HP meanwhile; the bot then saves an unrelated ficha.
        sheets = SheetService(self.db)
        sheet_id = sheets.list_sheets(self.gm)[0]["id"]
        sheets.adjust_stats(sheet_id, self.gm, vida=-5)
        fichas["Novo"] = dict(ficha, dono=7)
        self.bridge.save_fichas(fichas)
        self.assertEqual(sheets.get_sheet(sheet_id, self.gm)["data"]["vida_atual"], 15)  # not overwritten
        fichas = self.bridge.load_fichas()
        del fichas["Novo"]
        self.bridge.save_fichas(fichas)
        self.assertEqual(set(self.bridge.load_fichas()), {"Kai"})

    def test_initiative_and_battle_summary_from_discord(self):
        sheets = SheetService(self.db)
        sheets.import_fichas({"Kai": {"dono": 42, "atributos": {"vigor": 1, "tecnica": 0, "mente": 0, "nucleo": 0}}}, self.gm)
        OperationService(self.db).start_operation("Op", [self.player], self.gm)
        session = self.battle.create_session("Docas", 8, 8, self.gm)
        self.battle.add_pin(session, "PLAYER", "Kai", self.gm, sheet_id=sheets.list_sheets(self.gm)[0]["id"])
        self.battle.add_pin(session, "ENEMY", "Thug", self.gm, max_hp=10)
        self.battle.start_battle(session, self.gm)
        title, lines = self.bridge.battle_summary()
        self.assertIn("rolando iniciativa", title)
        self.assertIn("Kai", lines[0])
        self.assertEqual(self.bridge.roll_initiative(43), (False, "Você não tem iniciativa para rolar agora."))
        self.assertEqual(self.bridge.roll_initiative(42), (True, "🎲 Iniciativa: **14**"))
        title, lines = self.bridge.battle_summary()
        self.assertIn("Rodada 1", title)
        self.assertNotIn("HP", " ".join(lines))
        self.assertTrue(self.bridge.log_roll(42, "VIGOR (2d20): 17"))

    def test_sync_loop_inputs_sheet_token_and_battle_music_people(self):
        sheets = SheetService(self.db)
        before = self.bridge.sheets_token()
        sheets.import_fichas({"Kai": {"dono": 42, "atributos": {"vigor": 1, "tecnica": 0, "mente": 0, "nucleo": 0}}}, self.gm)
        self.assertNotEqual(self.bridge.sheets_token(), before)  # !stats panels refresh on this
        self.assertIsNone(self.bridge.live_battle())
        sheets.set_discord_id(self.gm, "900", self.gm)
        OperationService(self.db).start_operation("Op", [self.player], self.gm)
        session = self.battle.create_session("Docas", 8, 8, self.gm)
        self.battle.add_pin(session, "PLAYER", "Kai", self.gm, sheet_id=sheets.list_sheets(self.gm)[0]["id"])
        self.battle.start_battle(session, self.gm)
        live = self.bridge.live_battle()
        self.assertEqual((live["id"], live["discord_ids"]), (session, ["42", "900"]))
        self.battle.end_battle(session, self.gm)
        self.assertIsNone(self.bridge.live_battle())


if __name__ == "__main__":
    unittest.main()

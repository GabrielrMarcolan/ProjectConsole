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

    def test_an_empty_database_never_empties_the_backup(self):
        import json
        backup = json.dumps({"Kai": {"dono": 1}})
        self.bridge.FICHAS_FILE.write_text(backup, encoding="utf-8")
        self.assertEqual(self.bridge.load_fichas(), {})
        self.assertEqual(self.bridge.FICHAS_FILE.read_text(encoding="utf-8"), backup)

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

    def test_a_players_command_becomes_a_request_to_the_gm(self):
        """10.23: !ficha editar / !poder / !dados by a player: a request, nothing written."""
        sheets = SheetService(self.db)
        sheets.set_discord_id(self.player, "77", self.gm)
        sheet = sheets.create_sheet("Kai", 1, 1, 1, 1, self.player)
        fichas = self.bridge.load_fichas()
        fichas["Kai"]["atributos"]["vigor"] = 3
        fichas["Kai"]["dados"]["custom"]["raio"] = {"expr": "2d4", "modo": "quantitativo"}
        ok, text = self.bridge.request_changes(77, fichas)
        self.assertTrue(ok, text)
        self.assertIn("VIGOR 1 → 3", text)
        self.assertEqual(sheets.get_sheet(sheet, self.gm)["data"]["atributos"]["vigor"], 1)
        waiting = sheets.sheet_requests(self.gm)["pending"]
        self.assertEqual(len(waiting), 1)
        sheets.decide_request(waiting[0]["id"], True, self.gm)
        data = sheets.get_sheet(sheet, self.gm)["data"]
        self.assertEqual((data["atributos"]["vigor"], "raio" in data["dados"]["custom"]), (3, True))
        fichas = self.bridge.load_fichas()
        fichas["Novo"] = dict(fichas["Kai"], principal=False)
        ok, text = self.bridge.request_changes(77, fichas)
        self.assertIn("new ficha Novo", text)
        ok, text = self.bridge.request_changes(999, self.bridge.load_fichas())
        self.assertFalse(ok)                                       # no LSH account linked to that Discord

    def test_a_slow_command_does_not_undo_changes_made_meanwhile(self):
        ficha = {"dono": 42, "atributos": {"vigor": 1, "tecnica": 0, "mente": 0, "nucleo": 1},
                 "vida": 20, "vida_atual": 20, "forca_vontade": 10, "forca_vontade_atual": 10}
        self.assertTrue(self.bridge.save_fichas({"Kai": ficha, "Mei": dict(ficha, dono=7)}))
        slow = self.bridge.load_fichas()                # a command reads, then waits on Discord...
        sheets = SheetService(self.db)
        kai = next(row for row in sheets.list_sheets(self.gm) if row["name"] == "Kai")
        sheets.adjust_stats(kai["id"], self.gm, vida=-5)         # ...the app hurts Kai meanwhile
        self.bridge.load_fichas()                       # ...and a panel refresh reads the new data
        slow["Mei"]["vida_atual"] = 11                  # the slow command only touches Mei
        self.assertTrue(self.bridge.save_fichas(slow))
        now = {row["name"]: row["data"] for row in sheets.list_sheets(self.gm)}
        self.assertEqual((now["Kai"]["vida_atual"], now["Mei"]["vida_atual"]), (15, 11))   # Kai not undone

    def test_deleting_a_ficha_leaves_its_pins_with_the_current_vida(self):
        ficha = {"dono": 42, "atributos": {"vigor": 1, "tecnica": 0, "mente": 0, "nucleo": 1},
                 "vida": 20, "vida_atual": 20, "forca_vontade": 10, "forca_vontade_atual": 10}
        self.bridge.save_fichas({"Kai": ficha, "Mei": dict(ficha)})
        sheets = SheetService(self.db)
        ids = {row["name"]: row["id"] for row in sheets.list_sheets(self.gm)}
        session = self.battle.create_session("Docas", 8, 8, self.gm)
        kai = self.battle.add_pin(session, "PLAYER", "Kai", self.gm, sheet_id=ids["Kai"], x=0, y=0)
        mei = self.battle.add_pin(session, "PLAYER", "Mei", self.gm, sheet_id=ids["Mei"], x=1, y=0)
        sheets.adjust_stats(ids["Kai"], self.gm, vida=-7)      # changed outside the battle
        sheets.adjust_stats(ids["Mei"], self.gm, vida=+4)      # sobrevida
        sheets.delete_sheet(ids["Kai"], self.gm)               # deleted in the app
        fichas = self.bridge.load_fichas()
        del fichas["Mei"]                                       # deleted from Discord
        self.bridge.save_fichas(fichas)
        pins = {p["id"]: p for p in self.battle.session_state(session, self.gm)["pins"]}
        self.assertEqual((pins[kai]["hp"], pins[kai]["max_hp"]), (13, 20))
        self.assertEqual((pins[mei]["hp"], pins[mei]["max_hp"]), (24, 20))

    def test_linking_a_pin_to_a_ficha_keeps_the_fichas_vida(self):
        ficha = {"dono": 42, "atributos": {"vigor": 1, "tecnica": 0, "mente": 0, "nucleo": 1},
                 "vida": 20, "vida_atual": 17, "forca_vontade": 10, "forca_vontade_atual": 10}
        self.bridge.save_fichas({"Kai": ficha})
        sheet_id = SheetService(self.db).list_sheets(self.gm)[0]["id"]
        session = self.battle.create_session("Docas", 8, 8, self.gm)
        pin = self.battle.add_pin(session, "PLAYER", "Kai", self.gm, max_hp=10, x=0, y=0)
        self.battle.update_pin(pin, self.gm, sheet_id=sheet_id, max_hp=10)     # what the GM panel sends
        self.assertEqual(SheetService(self.db).list_sheets(self.gm)[0]["data"]["vida_atual"], 17)
        state = next(p for p in self.battle.session_state(session, self.gm)["pins"] if p["id"] == pin)
        self.assertEqual((state["hp"], state["max_hp"]), (17, 20))
        self.battle.update_pin(pin, self.gm, hp=12)                              # GM sets HP on purpose
        self.assertEqual(SheetService(self.db).list_sheets(self.gm)[0]["data"]["vida_atual"], 12)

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

    def test_vincular_links_the_account_that_made_the_code(self):
        self.bridge._connect = lambda: True
        code = SheetService(self.db).create_link_code(self.player)
        ok, message = self.bridge.link_account(code, 4242)
        self.assertTrue(ok)
        self.assertIn("Player", message)
        self.assertEqual(dict(self.db.get_user(self.player))["discord_id"], "4242")
        self.assertFalse(self.bridge.link_account(code, 4242)[0])      # once only
        self.assertFalse(self.bridge.link_account("ZZZZZZ", 4242)[0])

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


class BotUsesThePlayersConnectionTests(unittest.TestCase):
    def test_a_dev_source_tree_still_gives_the_bot_the_players_connection(self):
        """11.0.0: the bot imports the app from the source tree, usually on
        the dev channel: it must still read the players' saved connection
        (else it falls back to fichas.json, which later overwrites the database)."""
        import sys as _sys
        from unittest import mock
        bot = Path(__file__).resolve().parents[2] / "discord-bot"
        if not (bot / "lsh_bridge.py").is_file():
            self.skipTest("the bot isn't next to the app")
        for folder in (str(Path(__file__).resolve().parents[1] / "app"), str(bot)):
            if folder not in _sys.path:
                _sys.path.insert(0, folder)
        import channel
        import lsh_bridge
        seen = []

        def settings():
            seen.append(channel.CHANNEL)
            return "", "verify-full", ""
        fresh = dict(lsh_bridge._state, tried=False, db=None, retry_at=0.0)
        with mock.patch.object(channel, "CHANNEL", "dev"), mock.patch.dict(lsh_bridge._state, fresh), \
                mock.patch.dict("os.environ", {"LSH_BRIDGE": ""}), \
                mock.patch("postgres_connection.connection_settings", settings), \
                mock.patch("db_registry.default_id", return_value=None):
            self.assertFalse(lsh_bridge._connect())
        self.assertEqual(seen, ["stable"])

    def test_the_bot_stays_on_the_standard_database(self):
        """Opening another game in the app (a test one) used to move the bot there."""
        import sys as _sys
        from unittest import mock
        bot = Path(__file__).resolve().parents[2] / "discord-bot"
        if not (bot / "lsh_bridge.py").is_file():
            self.skipTest("the bot isn't next to the app")
        for folder in (str(Path(__file__).resolve().parents[1] / "app"), str(bot)):
            if folder not in _sys.path:
                _sys.path.insert(0, folder)
        import channel
        import lsh_bridge
        opened = []

        class Stop(Exception):
            pass

        def database(entry_id):
            opened.append(entry_id)
            raise Stop
        fresh = dict(lsh_bridge._state, tried=False, db=None, retry_at=0.0)
        with mock.patch.object(channel, "CHANNEL", "dev"), mock.patch.dict(lsh_bridge._state, fresh), \
                mock.patch.dict("os.environ", {"LSH_BRIDGE": "", "LSH_DATABASE_URL": ""}), \
                mock.patch("postgres_connection.connection_settings", side_effect=AssertionError("the open game")), \
                mock.patch("db_registry.default_id", return_value="players"), \
                mock.patch("db_registry.entry_database", database):
            self.assertFalse(lsh_bridge._connect())
        self.assertEqual(opened, ["players"])


if __name__ == "__main__":
    unittest.main()

"""One broken stored value (a hand-edited / cut-off file or row) must not
lock anybody out: the app still starts, the map / templates / fichas still
load, and the bot still reads its fichas."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import postgres_connection
from app.battle import BattleService
from app.database import LSHDatabase
from app.fichas import SheetService, ficha_data
from app.operations import OperationService, plots_are_adjacent, stored_polygon

BOT = Path(__file__).resolve().parents[2] / "discord-bot"


class BrokenPreferencesTests(unittest.TestCase):
    def test_broken_preferences_file_reads_as_defaults_and_can_be_saved_over(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "preferences.json"
            with mock.patch.object(postgres_connection, "_preferences_path", return_value=path):
                defaults = postgres_connection.load_app_preferences()
                for text in ('{"crt_palette": "Ice', "null", "[]", "5", "�\x00", ""):
                    path.write_text(text, encoding="utf-8")
                    self.assertEqual(postgres_connection.load_app_preferences(), defaults, text)
                path.write_bytes(b"\xff\xfe\x00broken")
                self.assertEqual(postgres_connection.load_app_preferences(), defaults)
                postgres_connection.save_app_preferences(map_wheel="ZOOM")   # repairs the file
                self.assertEqual(postgres_connection.load_app_preferences()["map_wheel"], "ZOOM")

    def test_flags_only_accept_real_true_false(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "preferences.json"
            path.write_text(json.dumps({"auto_connect": "false", "remember_login": True,
                                        "saved_username": None, "crt_animations": 0}), encoding="utf-8")
            with mock.patch.object(postgres_connection, "_preferences_path", return_value=path):
                values = postgres_connection.load_app_preferences()
            self.assertIs(values["auto_connect"], False)
            self.assertIs(values["remember_login"], True)
            self.assertEqual(values["saved_username"], "")
            self.assertIs(values["crt_animations"], True)

    def test_saved_connection_that_is_not_an_object_is_a_readable_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "postgresql.json"
            path.write_text("[1, 2]", encoding="utf-8")
            with mock.patch.object(postgres_connection, "_settings_path", return_value=path):
                with self.assertRaisesRegex(ValueError, "could not be read"):
                    postgres_connection.saved_connection_settings()


class BrokenRowsTests(unittest.TestCase):
    def setUp(self):
        self._require_mission = OperationService.require_mission
        OperationService.require_mission = False
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "broken.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.pl = self.db.create_user("raiva", "Raiva", "secure-password-456", rank="AGENTE")
        self.ops = OperationService(self.db)

    def tearDown(self):
        OperationService.require_mission = self._require_mission
        self.folder.cleanup()

    def _set(self, sql, *args):
        with self.db.connect() as con:
            con.execute(sql, args)

    def test_a_broken_plot_stays_off_the_map_and_doesnt_block_recon(self):
        base = self.ops.create_plot("Base", [(10, 10), (30, 10), (30, 30), (10, 30)], self.gm)
        north = self.ops.create_plot("North", [(30, 10), (50, 10), (50, 30), (30, 30)], self.gm)
        broken = self.ops.create_plot("Broken", [(60, 60), (80, 60), (80, 80)], self.gm)
        self.ops.set_owner(base, "LSH", self.gm)
        self.ops.set_owner(broken, "LSH", self.gm)
        self.ops.create_mission(north, "Resgate", "desc", "MEDIUM", "", "", "", "", "LOW", self.gm)
        self._set("UPDATE map_plots SET polygon_json='not json' WHERE id=?", broken)
        names = {plot["name"] for plot in self.ops.list_plots(include_unrevealed=True, viewer_id=self.gm)}
        self.assertEqual(names, {"Base", "North"})
        self.ops.start_operation("Op", [self.pl], self.gm)
        self.ops.recon(north, self.pl)   # its broken LSH neighbour doesn't get in the way
        self.assertEqual(stored_polygon("[[1, 2]]"), [])
        self.assertFalse(plots_are_adjacent([[1, 1]], [(10, 10), (30, 10), (30, 30)]))

    def test_a_broken_template_or_condition_type_doesnt_break_the_lists(self):
        self.db.save_template("Relatorio", "CUSTOM", [{"key": "nome", "label": "Nome", "type": "text"}],
                              "{nome}", self.gm)
        for text in ("not json", "5", '[5, {"label": "no key"}]'):
            self._set("UPDATE document_templates SET fields_json=?", text)
            self.assertEqual(self.db.list_templates()[0]["fields"], [])
            self.assertEqual(self.db.get_template("Relatorio")["fields"], [])
        battle = BattleService(self.db)
        battle.save_condition_type("VENENO", {"dano": "1d4"}, self.gm)
        session = battle.create_session("Docas", 10, 8, self.gm)
        pin = battle.add_pin(session, "ENEMY", "Thug", self.gm, max_hp=20, x=2, y=2)
        self._set("UPDATE battle_condition_types SET config_json='not json'")
        self.assertEqual(battle.list_condition_types(self.gm), [])
        with self.assertRaisesRegex(ValueError, "can't be read"):
            battle.add_condition(pin, "VENENO", 2, self.gm)

    def test_deleting_a_template_needs_clearance_4_like_saving_one(self):
        self.db.save_template("Relatorio", "CUSTOM", [{"key": "nome", "label": "Nome", "type": "text"}],
                              "{nome}", self.gm)
        with self.assertRaises(PermissionError):
            self.db.delete_template("Relatorio", self.pl)
        self.assertIsNotNone(self.db.get_template("Relatorio"))
        self.assertTrue(self.db.delete_template("Relatorio", self.gm))

    def test_a_broken_ficha_row_reads_as_empty_everywhere(self):
        sheets = SheetService(self.db)
        sheets.import_fichas({"Raiva": {"vida": 60, "vida_atual": 60}, "Ok": {"vida": 30}}, self.gm)
        self._set("UPDATE character_sheets SET data_json='not json' WHERE name='Raiva'")
        self.assertEqual(ficha_data("not json"), ficha_data("{}"))
        self.assertEqual(len(sheets.list_sheets(self.gm)), 2)
        battle = BattleService(self.db)
        session = battle.create_session("Docas", 10, 8, self.gm)
        sheet_id = next(s["id"] for s in sheets.list_sheets(self.gm) if s["name"] == "Raiva")
        battle.add_pin(session, "PLAYER", "Raiva", self.gm, sheet_id=sheet_id, x=1, y=1)
        battle.session_state(session, self.gm)

        sys.path.insert(0, str(BOT))
        try:
            import lsh_bridge
        finally:
            sys.path.remove(str(BOT))
        with mock.patch.dict(lsh_bridge._state, {"db": self.db}), \
                mock.patch.object(lsh_bridge, "_connect", return_value=True), \
                mock.patch.object(lsh_bridge, "_write_mirror"):
            fichas = lsh_bridge.load_fichas()
            self.assertEqual(set(fichas), {"Raiva", "Ok"})
            self.assertEqual(fichas["Ok"]["vida"], 30)
            self.assertTrue(lsh_bridge.save_fichas(fichas))


class DiscordLinkCodeTests(unittest.TestCase):
    """Players link Discord with a code the bot confirms: typing an id let
    anyone claim someone else's Discord account and its fichas."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "link.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = self.db.create_user("ana", "Ana", "secure-password-456", rank="AGENTE")
        self.bob = self.db.create_user("bob", "Bob", "secure-password-789", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.import_fichas({"Raiva": {"dono": 111, "vida": 60}}, self.gm)

    def tearDown(self):
        self.folder.cleanup()

    def discord_of(self, user_id):
        return dict(self.db.get_user(user_id))["discord_id"]

    def test_a_player_cant_type_someone_elses_discord_id(self):
        with self.assertRaisesRegex(PermissionError, "LINK DISCORD"):
            self.sheets.set_discord_id(self.bob, "111", self.bob)      # Ana's Discord, not his
        self.assertEqual(self.sheets.list_sheets(self.bob), [])        # no access to Raiva
        self.sheets.set_discord_id(self.ana, "111", self.gm)           # the GM still can
        self.sheets.set_discord_id(self.ana, "", self.ana)             # and anyone may unlink

    def test_the_code_links_whoever_typed_it_once(self):
        code = self.sheets.create_link_code(self.ana)
        self.assertEqual(self.sheets.redeem_link_code(code.lower(), "111"), "Ana")   # !vincular on Discord
        self.assertEqual(self.discord_of(self.ana), "111")
        self.assertEqual([s["name"] for s in self.sheets.list_sheets(self.ana)], ["Raiva"])
        with self.assertRaisesRegex(ValueError, "inválido"):
            self.sheets.redeem_link_code(code, "222")                   # works only once

    def test_expired_codes_and_taken_accounts_are_refused(self):
        code = self.sheets.create_link_code(self.bob)
        with self.db.connect() as con:
            con.execute("UPDATE discord_link_codes SET expires_at='2000-01-01T00:00:00+00:00'")
        with self.assertRaisesRegex(ValueError, "expirado"):
            self.sheets.redeem_link_code(code, "222")
        self.sheets.set_discord_id(self.ana, "111", self.gm)
        code = self.sheets.create_link_code(self.bob)
        with self.assertRaisesRegex(ValueError, "Ana"):
            self.sheets.redeem_link_code(code, "111")                   # Ana's Discord stays hers
        self.assertIsNone(self.discord_of(self.bob))

    def test_a_disabled_account_doesnt_keep_the_discord_account(self):
        # The player's old account was disabled and a new one made: !vincular
        # said "already linked to Ana, ask the GM" and the GM got the same.
        self.sheets.set_discord_id(self.ana, "111", self.gm)
        self.db.deactivate_user(self.ana, self.gm)
        code = self.sheets.create_link_code(self.bob)
        self.assertEqual(self.sheets.redeem_link_code(code, "111"), "Bob")
        self.assertIsNone(self.discord_of(self.ana))
        self.assertEqual(self.sheets.discord_owners(self.gm)[0]["user"]["id"], self.bob)

    def test_swapping_two_links_in_the_owner_dialog_keeps_both(self):
        source = (Path(__file__).resolve().parents[1] / "app" / "qt_fichas.py").read_text(encoding="utf-8")
        self.assertIn("changes = unlinks + links", source)
        self.assertIn("One LSH account can be linked to only one Discord user.", source)

    def test_bot_message_cleanup_is_per_channel_and_music_commands_are_safe(self):
        source = (BOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("fila = filas.setdefault(canal, deque())", source)      # per channel
        self.assertIn("while len(fila) > MANTER_MSGS:", source)               # keeps 3, not 2
        self.assertIn("await stop_playback(interaction.guild_id)", source)    # /stop clears the soundboard
        self.assertEqual(source.count("Use this command in a server (voice works there)."), 5)   # no DM crash

    def test_the_bot_has_the_vincular_command(self):
        source = (BOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("async def vincular(ctx, codigo: str = None):", source)
        self.assertIn("lsh_bridge.link_account, codigo, ctx.author.id", source)
        bridge = (BOT / "lsh_bridge.py").read_text(encoding="utf-8")
        self.assertIn('_state["sheets"].redeem_link_code(code, str(discord_id))', bridge)


class FichaOwnerTests(unittest.TestCase):
    def test_moving_a_main_ficha_to_another_owner_doesnt_give_them_two(self):
        with tempfile.TemporaryDirectory() as folder:
            db = LSHDatabase(Path(folder) / "main.sqlite3")
            gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
            sheets = SheetService(db)
            mine = sheets.create_sheet("Raiva", 1, 1, 1, 1, gm, owner_discord_id="111")    # 111's main
            theirs = sheets.create_sheet("Kai", 1, 1, 1, 1, gm, owner_discord_id="222")   # 222's main
            sheets.update_sheet(mine, gm, owner_discord_id="222")
            main = [s["name"] for s in sheets.list_sheets(gm) if s["data"]["principal"]]
            self.assertEqual(main, ["Kai"])                       # not Kai AND Raiva
            sheets.delete_sheet(theirs, gm)
            sheets.update_sheet(mine, gm, owner_discord_id="333")
            self.assertTrue(sheets.get_sheet(mine, gm)["data"]["principal"])   # 333's only ficha

    def test_deleting_the_main_ficha_passes_the_star_on(self):
        # The owner was left without a main ficha: !ficha / !stats without a
        # name answered "Você não tem ficha principal definida".
        with tempfile.TemporaryDirectory() as folder:
            db = LSHDatabase(Path(folder) / "heir.sqlite3")
            gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
            sheets = SheetService(db)
            main = sheets.create_sheet("Raiva", 1, 1, 1, 1, gm, owner_discord_id="111")
            second = sheets.create_sheet("Kai", 1, 1, 1, 1, gm, owner_discord_id="111")
            other = sheets.create_sheet("Zed", 1, 1, 1, 1, gm, owner_discord_id="222")
            self.assertFalse(sheets.get_sheet(second, gm)["data"]["principal"])
            sheets.delete_sheet(main, gm)
            self.assertTrue(sheets.get_sheet(second, gm)["data"]["principal"])
            self.assertTrue(sheets.get_sheet(other, gm)["data"]["principal"])     # someone else's: untouched
            sheets.delete_sheet(second, gm)                                       # the last one: nothing to pass on
            npc = sheets.create_sheet("Capanga", 1, 1, 1, 1, gm)                  # the GM's, no Discord owner
            with self.assertRaisesRegex(ValueError, "no Discord owner"):
                sheets.set_principal(npc, gm)                                     # used to do nothing, silently
        source = (BOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('fichas[herdeira]["principal"] = True', source)           # !ficha deletar does the same

    def test_owner_in_quotes_is_still_the_owner(self):
        self.assertEqual(ficha_data('{"dono": "566326788955832331"}')["dono"], 566326788955832331)
        self.assertIsNone(ficha_data('{"dono": null}')["dono"])
        with tempfile.TemporaryDirectory() as folder:
            db = LSHDatabase(Path(folder) / "owner.sqlite3")
            gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
            SheetService(db).import_fichas({"Raiva": {"dono": "566326788955832331", "vida": 60}}, gm)
            with db.connect() as con:   # an older row saved as text
                con.execute("UPDATE character_sheets SET data_json=?",
                            (json.dumps({"dono": "566326788955832331", "vida": 60}),))
            sys.path.insert(0, str(BOT))
            try:
                import lsh_bridge
            finally:
                sys.path.remove(str(BOT))
            with mock.patch.dict(lsh_bridge._state, {"db": db}), \
                    mock.patch.object(lsh_bridge, "_connect", return_value=True), \
                    mock.patch.object(lsh_bridge, "_write_mirror"):
                self.assertEqual(lsh_bridge.load_fichas()["Raiva"]["dono"], 566326788955832331)

    def test_a_new_ficha_differing_only_in_case_doesnt_overwrite_the_other(self):
        with tempfile.TemporaryDirectory() as folder:
            db = LSHDatabase(Path(folder) / "case.sqlite3")
            gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
            SheetService(db).import_fichas({"Raiva": {"dono": 111, "vida": 60, "vida_atual": 60}}, gm)
            sys.path.insert(0, str(BOT))
            try:
                import lsh_bridge
            finally:
                sys.path.remove(str(BOT))
            with mock.patch.dict(lsh_bridge._state, {"db": db}), \
                    mock.patch.object(lsh_bridge, "_connect", return_value=True), \
                    mock.patch.object(lsh_bridge, "_write_mirror"), mock.patch("builtins.print"):
                fichas = lsh_bridge.load_fichas()
                fichas["raiva"] = {"dono": 222, "vida": 5, "vida_atual": 5}   # someone else's 'raiva'
                lsh_bridge.save_fichas(fichas)
            with db.connect() as con:
                rows = con.execute("SELECT name, owner_discord_id, data_json FROM character_sheets").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]["name"], str(rows[0]["owner_discord_id"])), ("Raiva", "111"))
            self.assertEqual(json.loads(rows[0]["data_json"])["vida"], 60)
        source = (BOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("for n in fichas if n.casefold() == nome.casefold()", source)   # !ficha criar

    def test_the_bot_never_pings_everyone_from_player_text(self):
        # "!ficha criar @everyone" echoed the name back and pinged the server.
        source = (BOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("discord.AllowedMentions(everyone=False, roles=False, users=True", source)
        self.assertIn("allowed_mentions=NO_MASS_PINGS)", source)

    def test_bot_attack_with_curve_is_stored_the_way_the_app_reads_it(self):
        # "!dados ataque X dado 6 curva 2" said "curva 2 p/ lado"; the app has
        # no sideways limit and plays it as a lobbed shot. Now both agree.
        source = (BOT / "main.py").read_text(encoding="utf-8")
        namespace = {}
        exec(source[source.index("# !dados ataque: os tipos"):source.index("\ndef acerto_do_dado")], namespace)
        self.assertEqual(namespace["montar_ataque"](["6", "curva"])["trajetoria"], "ARCO")
        self.assertEqual(namespace["montar_ataque"](["6", "curva"])["colisao"], "IGNORA")
        self.assertNotIn("curva {int(ataque.get('lateral')", source)
        self.assertNotIn("ctx.author.guild_permissions", source)   # DMs: no guild permissions
        from app.targeting import ability_text
        self.assertIn("por cima", ability_text(
            {"tipo": "PROJETIL", "alcance": 6, "trajetoria": "ARCO", "colisao": "IGNORA"}))

    def test_a_corrupt_fichas_json_is_copied_before_it_can_be_overwritten(self):
        import os
        import shutil
        import time
        source = (BOT / "main.py").read_text(encoding="utf-8")
        start = source.index("_FICHAS_CORROMPIDAS = set()")
        end = source.index("\ndef salvar_fichas")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fichas.json"
            path.write_text('{"Raiva": {"vida": 6', encoding="utf-8")
            bridge = mock.Mock()
            bridge.load_fichas.return_value = None          # the database is down
            namespace = {"os": os, "json": json, "shutil": shutil, "time": time,
                         "lsh_bridge": bridge, "FICHAS_FILE": str(path)}
            exec(source[start:end], namespace)
            with mock.patch("builtins.print"):
                self.assertEqual(namespace["carregar_fichas"](), {})
                self.assertEqual(namespace["carregar_fichas"](), {})
            copies = list(Path(folder).glob("fichas.json.corrompido-*"))
            self.assertEqual(len(copies), 1)
            self.assertEqual(copies[0].read_text(encoding="utf-8"), '{"Raiva": {"vida": 6')


if __name__ == "__main__":
    unittest.main()

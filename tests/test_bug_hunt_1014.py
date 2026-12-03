"""Bugs found by the 10.14 bug hunt (fuzzers + a UI crawl), kept fixed."""
import tempfile
import unittest
from pathlib import Path

from app.database import LSHDatabase
from app.discord_webhooks import build_developer_payload
from app.fichas import SheetService, change_attributes, normalize_ficha


class BugHuntTests(unittest.TestCase):
    def test_attributes_that_are_not_numbers_are_refused_with_a_message(self):
        # None / "abc" / infinity crashed with TypeError / OverflowError (the
        # bot and the app only show ValueError messages).
        for junk in (None, "abc", float("inf"), float("nan"), [], True):
            data = normalize_ficha({"atributos": {"vigor": 2}})
            with self.assertRaisesRegex(ValueError, "whole number"):
                change_attributes(data, {"vigor": junk})
            self.assertEqual(data["atributos"]["vigor"], 2)
        data = normalize_ficha({"atributos": {"vigor": 2}})
        change_attributes(data, {"vigor": "3"})
        self.assertEqual(data["atributos"]["vigor"], 3)

    def test_gm_briefing_webhook_skips_broken_entries(self):
        payload = build_developer_payload("operation_briefing", {
            "operation_title": "Docas", "missions": [1, 2.5, None, "x", {"title": "Resgate", "plot_name": "B4"}]})
        text = payload["embeds"][0]["description"]
        self.assertIn("Resgate", text)
        payload = build_developer_payload("operation_briefing", {"missions": 7})
        self.assertIn("No mission reports", payload["embeds"][0]["description"])


class SheetJunkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "s.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-456", rank="AGENTE", role="ADMIN", clearance=5)
        self.kai = self.db.create_user("kai", "Kai", "secure-password-123", rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.kai, "42", self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def test_typed_numbers_that_are_not_numbers_get_a_message(self):
        with self.assertRaisesRegex(ValueError, "VIGOR must be a whole number"):
            self.sheets.create_sheet("Kai", "abc", 0, 0, 0, self.kai)
        with self.assertRaisesRegex(ValueError, "NÚCLEO must be a whole number"):
            self.sheets.create_sheet("Kai", 1, 1, 1, float("inf"), self.kai)
        sheet = self.sheets.create_sheet("Kai", "2", 1, 1, 1, self.kai)
        sheet_id = sheet["id"] if isinstance(sheet, dict) else sheet
        for junk in (None, "x", float("inf"), True):
            with self.assertRaisesRegex(ValueError, "VIDA must be a whole number"):
                self.sheets.adjust_stats(sheet_id, self.kai, vida=junk)
        vida, _fv = self.sheets.adjust_stats(sheet_id, self.kai, vida="-3")
        self.assertGreaterEqual(vida, 0)
        with self.assertRaisesRegex(ValueError, "Movement"):
            self.sheets.update_sheet(sheet_id, self.kai, movement=float("inf"))
        with self.assertRaisesRegex(ValueError, "Pontos de poder"):
            self.sheets.update_sheet(sheet_id, self.kai, powers="lots")


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "d.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-456", rank="AGENTE", role="ADMIN", clearance=5)
        self.user = dict(self.db.get_user(self.gm))

    def tearDown(self):
        self.temp.cleanup()

    def test_an_edit_cannot_empty_the_title_or_the_body(self):
        doc = self.db.create_document("Relatório", "GENERAL", "GENERAL", 1, "texto", self.gm)
        for title, body in (("", "texto"), ("   ", "texto"), ("Relatório", ""), ("Relatório", "  \t ")):
            with self.assertRaisesRegex(ValueError, "Title and document body are required"):
                self.db.edit_document(doc, title, body, 1, self.gm)
        self.assertEqual(self.db.get_document(doc)["title"], "Relatório")

    def test_search_takes_percent_and_underscore_literally(self):
        a = self.db.create_document("Lucro 100%", "GENERAL", "GENERAL", 1, "x", self.gm)
        b = self.db.create_document("arquivo_7", "GENERAL", "GENERAL", 1, "y", self.gm)
        c = self.db.create_document("Outro", "GENERAL", "GENERAL", 1, "z", self.gm)
        ids = lambda query: {row["id"] for row in self.db.list_documents(self.user, query=query)}
        self.assertEqual(ids("%"), {a})
        self.assertEqual(ids("_"), {b})
        self.assertEqual(ids("0%"), {a})
        self.assertEqual(ids("outro"), {c})
        self.assertEqual({row["id"] for row in self.db.list_all_documents(query="_")}, {b})


if __name__ == "__main__":
    unittest.main()


class BotHelpTests(unittest.TestCase):
    def test_every_comandos_section_fits_a_discord_embed_field(self):
        # The "🎲 Dados" section grew over Discord's 1024-character limit for
        # an embed field: Discord refused the whole message and !comandos
        # answered nothing.
        import ast
        bot = Path(__file__).resolve().parents[2] / "discord-bot" / "main.py"
        if not bot.is_file():
            self.skipTest("discord-bot folder not found")
        tree = ast.parse(bot.read_text(encoding="utf-8"))
        comandos = next(node for node in ast.walk(tree)
                        if isinstance(node, ast.AsyncFunctionDef) and node.name == "comandos")
        sizes = {}
        for call in ast.walk(comandos):
            if isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "add_field":
                fields = {kw.arg: kw.value for kw in call.keywords}
                name, value = ast.literal_eval(fields["name"]), ast.literal_eval(fields["value"])
                shown = "\n".join(line.strip() for line in value.strip().splitlines())
                sizes[name] = len(shown)
        self.assertGreaterEqual(len(sizes), 8)
        for name, size in sizes.items():
            self.assertLessEqual(size, 1024, name)
        self.assertLessEqual(sum(sizes.values()) + sum(len(n) for n in sizes) + len("📖 Lista de Comandos"), 6000)


class LayoutRoundTripTests(unittest.TestCase):
    def test_a_pin_that_cannot_move_stays_that_way_when_the_layout_is_loaded(self):
        # LOAD INTO BATTLE turned movement 0 (a turret) into the default 6.
        from app.battle import BattleService
        from app.layouts import LayoutService
        with tempfile.TemporaryDirectory() as folder:
            db = LSHDatabase(Path(folder) / "l.sqlite3")
            gm = db.create_user("gm", "GM", "secure-password-456", rank="AGENTE", role="ADMIN", clearance=5)
            layouts = LayoutService(db)
            layout = layouts.save_layout({"name": "Torre", "cols": 8, "rows": 8, "pins": [
                {"kind": "ENEMY", "name": "Torreta", "x": 4, "y": 4, "max_hp": 30, "move_speed": 0},
                {"kind": "ENEMY", "name": "Guarda", "x": 2, "y": 2, "max_hp": 10, "move_speed": 4}]}, gm)
            session = layouts.apply_layout(layout, gm, with_players=False)
            pins = {pin["name"]: pin for pin in BattleService(db).session_state(session, gm)["pins"]}
            self.assertEqual((pins["Torreta"]["move_speed"], pins["Guarda"]["move_speed"]), (0, 4))
            again = layouts.get_layout(layouts.layout_from_session(session, gm, "Torre 2"), gm)
            self.assertEqual({pin["name"]: pin["move_speed"] for pin in again["pins"]}, {"Torreta": 0, "Guarda": 4})


class OldDateTests(unittest.TestCase):
    def test_documents_and_times_before_1970_work(self):
        # Windows refuses local time before 1970: a lore document dated 1950
        # couldn't be saved ("[Errno 22] Invalid argument").
        from app.database import normalize_document_timestamp
        from app.qt_notifications import day_group, full_time, relative_time
        self.assertTrue(normalize_document_timestamp("01/01/1950 10:00").startswith("1950-01-01T10:00:00"))
        self.assertTrue(normalize_document_timestamp("1912-04-15T02:20:00").startswith("1912-04-15T02:20:00"))
        for value in ("1950-06-01T10:00:00-03:00", "0001-01-01T00:00:00", "9999-12-31T23:59:59+14:00"):
            relative_time(value), day_group(value), full_time(value)
        with tempfile.TemporaryDirectory() as folder:
            db = LSHDatabase(Path(folder) / "d.sqlite3")
            gm = db.create_user("gm", "GM", "secure-password-456", rank="AGENTE", role="ADMIN", clearance=5)
            doc = db.create_document("Diário 1950", "GENERAL", "GENERAL", 1, "texto", gm,
                                     created_at="01/01/1950 10:00")
            self.assertTrue(db.get_document(doc)["created_at"].startswith("1950-01-01"))
            db.edit_document(doc, "Diário 1950", "texto 2", 1, gm, created_at="02/01/1950 11:00 AM")
            self.assertTrue(db.get_document(doc)["created_at"].startswith("1950-01-02T11:00"))


class BotOfflineFichasTests(unittest.TestCase):
    def test_old_or_broken_fichas_json_is_completed_not_crashed_on(self):
        # Without the database the bot reads fichas.json as it is: fichas of
        # an old bot version (no equipamentos / dados / poderes...) broke
        # !ficha, !fichas, !stats, !dados and !equipamentos.
        import importlib.util
        import json
        import os
        import sys
        try:
            import discord  # noqa: F401
            import yt_dlp  # noqa: F401
        except ImportError:
            self.skipTest("discord.py not installed")
        bot_dir = Path(__file__).resolve().parents[2] / "discord-bot"
        if not (bot_dir / "main.py").is_file():
            self.skipTest("discord-bot folder not found")
        # (the bot keeps its voice_debug.log open)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            folder = Path(folder)
            for name in ("main.py", "lsh_bridge.py", "dnd5e.py"):
                text = (bot_dir / name).read_text(encoding="utf-8")
                (folder / name).write_text(text.replace("\nbot.run(TOKEN)", "\n# bot.run(TOKEN)"), encoding="utf-8")
            (folder / "fichas.json").write_text(json.dumps({
                "Velha": {"dono": "1001", "atributos": {"vigor": 2, "mente": 1}, "vida_atual": 25,
                          "dados": {"custom": {"soco": "1d6", "lixo": 3}}},
                "Lista": [1, 2, 3],
            }), encoding="utf-8")
            old_env = {key: os.environ.get(key) for key in ("LSH_BRIDGE", "DISCORD_TOKEN")}
            os.environ.update(LSH_BRIDGE="off", DISCORD_TOKEN="x")
            sys.path.insert(0, str(folder))
            try:
                spec = importlib.util.spec_from_file_location("bot_main_offline", folder / "main.py")
                bot = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(bot)
                fichas = bot.carregar_fichas()
            finally:
                sys.path.remove(str(folder))
                sys.modules.pop("lsh_bridge", None)
                sys.modules.pop("dnd5e", None)
                for key, value in old_env.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value
            self.assertEqual(list(fichas), ["Velha"])                       # "Lista" isn't a ficha
            velha = fichas["Velha"]
            self.assertEqual((velha["dono"], velha["vida"], velha["vida_atual"], velha["forca_vontade"]),
                             (1001, 30, 25, 20))
            self.assertIn("torso", velha["equipamentos"])
            self.assertEqual(velha["dados"]["custom"], {"soco": {"expr": "1d6", "mod": 0, "modo": "quantitativo"}})
            self.assertEqual(velha["poderes"]["emissor"], 0)
            self.assertTrue(any(name.startswith("fichas.json.corrompido-") for name in os.listdir(folder)))


class BotHelpWordsTests(unittest.TestCase):
    def test_the_help_words_the_bot_promises_work(self):
        # !comandos says "!dados help (ou !dados comandos)", but only "help"
        # answered: "!dados comandos" fell through to the normal command.
        import ast
        bot = Path(__file__).resolve().parents[2] / "discord-bot" / "main.py"
        if not bot.is_file():
            self.skipTest("discord-bot folder not found")
        source = bot.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for name in ("dados", "ficha"):
            body = ast.get_source_segment(source, next(
                node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef) and node.name == name))
            self.assertIn('"comandos"', body, name)
            self.assertIn(f"!{name} help (ou !{name} comandos)", source)

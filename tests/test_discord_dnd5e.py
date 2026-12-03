"""11.1 Phase 3a: the Discord bot follows the database's game system.

Skipped when the bot folder is not next to ProjectConsole."""
import _sandbox  # noqa: F401
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import channel  # noqa: E402
from battle import BattleService  # noqa: E402
from database import LSHDatabase  # noqa: E402
from fichas import SheetService as MotusSheets  # noqa: E402
from systems.dnd5e import rules  # noqa: E402
from systems.dnd5e.sheets import SheetService  # noqa: E402

BOT = Path(__file__).resolve().parents[2] / "discord-bot"


def _module(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", BOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        return self.values.pop(0)


@unittest.skipUnless((BOT / "dnd5e.py").is_file() and channel.is_dev(), "no discord-bot folder / not a dev build")
class Base(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="lsh-botdnd-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.db = LSHDatabase(os.path.join(self.folder, "dnd.db"))
        self.addCleanup(self.db.close)
        self.db.set_instance_name("Masmorra", "dnd5e")
        self.gm = self.db.create_user("gm", "GM", "a-long-password", rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = self.db.create_user("ana", "Ana", "a-long-password", rank="AGENTE")
        with self.db.connect() as con:
            con.execute("UPDATE users SET discord_id='42' WHERE id=?", (self.ana,))
        self.service = SheetService(self.db)
        self.bot = _module("dnd5e")

    def say(self, command, text="", who="42"):
        return self.bot.responder(self.service, rules, who, command, text)


class CommandTests(Base):
    def test_which_commands_belong_to_which_system(self):
        decide = self.bot.decidir
        self.assertEqual(decide("dnd5e", "ficha"), "responder")
        self.assertIn("Motus Ultimatum", decide("dnd5e", "perk"))
        for shared in ("sb", "vincular", "ping", "limpar", "musicabatalha"):
            self.assertIsNone(decide("dnd5e", shared))
            self.assertIsNone(decide("motus", shared))
        for motus in ("ficha", "perk", "dados", "stats"):
            self.assertIsNone(decide("motus", motus))
            self.assertIsNone(decide(None, motus))               # (no database: as before)
        self.assertIn("D&D 5e", decide("motus", "rolar"))
        self.assertIn("D&D 5e", decide("motus", "recurso"))
        self.assertEqual(decide("dnd5e", "equipamentos"), "responder")
        self.assertIsNone(decide("motus", "equipamentos"))

    def test_an_unlinked_account_is_told_how(self):
        self.assertIn("!vincular", self.say("ficha", who="99"))

    def test_create_show_and_list(self):
        self.assertIn("!ficha criar", self.say("ficha"))
        made = self.say("ficha", 'criar "Lia Alta" mago "alto elfo"')
        self.assertIn("Raça não encontrada", made)
        made = self.say("ficha", 'criar "Lia Alta" Mago elfo 8 14 13 15 12 10')
        self.assertIn("Lia Alta — Elfo (alto elfo) · Mago 1", made)
        self.assertIn("**INT** 16 (+3)", made)
        self.assertIn("CD 13", made)
        self.assertIn("★ **Lia Alta**", self.say("fichas"))
        self.assertIn("Lia Alta", self.say("ficha"))
        self.assertIn("Lia Alta", self.say("ficha", '"lia alta"'))
        self.assertIn("São seis valores", self.say("ficha", "criar Bia mago elfo 8 8"))
        self.assertIn("Já existe", self.say("ficha", 'criar "LIA ALTA" mago elfo'))

    def test_half_elf_scores(self):
        self.assertIn("+1 em FOR e DES", self.say("ficha", "criar Rui bardo meio-elfo"))

    def test_edit(self):
        self.say("ficha", "criar Lia guerreiro humano")
        self.assertIn("**FOR** 18 (+4)", self.say("ficha", "editar Lia for 18"))
        self.assertIn("CA 17", self.say("ficha", "editar Lia ca 17"))
        self.assertIn("10.5 m", self.say("ficha", "editar Lia deslocamento 10,5"))          # (11.0.7: half metres)
        self.assertIn("Guerreiro 5", self.say("ficha", "nivel Lia guerreiro 5"))
        self.assertIn("Mago 2", self.say("ficha", "nivel Lia mago 2"))
        self.assertIn("nível total", self.say("ficha", "nivel Lia mago 19"))
        self.assertIn("Furtividade", self.say("ficha", "pericia Lia furtividade 1"))
        self.assertIn("❌", self.say("ficha", "editar Lia sorte 3"))
        self.assertIn("❌", self.say("ficha", "editar Lia for muito"))

    def test_rolls(self):
        self.say("ficha", "criar Lia guerreiro humano 16 14 13 8 10 12")
        self.service.rng = Dice(10)
        self.assertIn("= 13", self.say("rolar", "força"))
        self.service.rng = Dice(3, 18)
        self.assertIn("= 18", self.say("rolar", "percepção vantagem"))
        self.service.rng = Dice(3, 18)
        self.assertIn("= 5", self.say("dados", "roll save des desvantagem"))
        self.service.rng = Dice(4, 2)
        self.assertIn("= 9", self.say("rolar", "2d6 + FOR"))
        self.assertIn("Não sei rolar", self.say("rolar", "banana"))
        self.assertIn("Percepção", self.say("dados"))

    def test_life_rest_and_slots(self):
        self.say("ficha", "criar Lia mago humano 8 14 13 15 12 10")       # (PV 6 + 2)
        self.assertIn("PV 3/8 · FERIDO", self.say("stats", "dano 5"))
        self.assertIn("PV 5/8", self.say("stats", "cura 2"))
        self.assertIn("+4 temp", self.say("stats", "temp 4"))
        self.assertIn("1º 1/2", self.say("magia", "1"))
        self.assertIn("1º 2/2", self.say("magia", "1 devolver"))
        self.assertIn("pacto", self.say("magia", "pacto").lower())
        self.service.rng = Dice(1)
        self.assertIn("+3 PV", self.say("descanso", "curto 1"))
        self.assertIn("Não sobram", self.say("descanso", "curto 1"))
        self.assertIn("8/8", self.say("descanso", "longo"))
        self.assertIn("❌", self.say("stats", "dano x"))

    def _mage(self):
        return self.service.create("Lia", {
            "classes": [{"classe": "mago", "nivel": 5}], "atributos": {"int": 16, "con": 14, "for": 12},
            "magias": [{"nome": "Mísseis Mágicos", "circulo": 1, "preparada": True, "dano": "3d4+3",
                        "tipo_dano": "energia", "por_circulo": "1d4+1"},
                       {"nome": "Voo", "circulo": 3, "preparada": True, "concentracao": True},
                       {"nome": "Alarme", "circulo": 1, "ritual": True},
                       {"nome": "Raio de Fogo", "circulo": 0, "ataque": True, "dano": "1d10", "tipo_dano": "fogo"}],
            "inventario": [{"nome": "Adaga", "tipo": "arma", "dano": "1d4", "modelo": "adaga", "equipado": True},
                           {"nome": "Poção de Cura", "qtd": 2}, {"nome": "Anel", "requer_sintonia": True}],
            "recursos": [{"nome": "Recuperação Arcana", "max": 1}], "moedas": {"po": 10}}, self.ana)

    def test_spells(self):
        self._mage()
        listed = self.say("magia")
        for text in ("Mísseis Mágicos", "Raio de Fogo", "1º 4/4", "preparadas 2/8"):
            self.assertIn(text, listed)
        self.service.rng = Dice(1, 1, 1)
        self.assertIn("dano 6 energia", self.say("magia", "mísseis mágicos"))
        self.service.rng = Dice(1, 1, 1, 1, 1)
        self.assertIn("(3º círculo)", self.say("magia", '"misseis magicos" 3'))
        self.service.rng = Dice(5, 17, 1, 2)
        self.assertIn("23", self.say("magia", "raio de fogo vantagem"))
        self.assertIn("(ritual)", self.say("magia", "alarme ritual"))
        self.assertIn("não está preparada", self.say("magia", "alarme"))
        self.assertIn("concentração", self.say("magia", "voo"))
        self.assertIn("Concentrando em Voo", self.say("stats"))
        self.service.rng = Dice(2)
        self.assertIn("perdeu", self.say("stats", "dano 4"))
        self.say("magia", "largar")
        self.assertIn("❌", self.say("magia", "desejo"))
        self.assertIn("❌", self.say("magia", "voo 9"))
        self.assertIn("1º", self.say("magia", "1"))                              # (a slot by hand, as before)

    def test_inventory_and_features(self):
        self._mage()
        listed = self.say("equipamentos")
        for text in ("Adaga", "2× Poção de Cura", "po 10", "Carga"):
            self.assertIn(text, listed)
        self.assertIn("Adaga", self.say("dados"))
        self.service.rng = Dice(10, 4)
        self.assertIn("🎲", self.say("rolar", "adaga"))
        self.assertIn("1× Poção", self.say("equipamentos", "usar poção de cura"))
        self.assertIn("❌", self.say("equipamentos", "usar poção de cura 5"))
        self.assertIn("guardou", self.say("equipamentos", "desequipar adaga"))
        self.assertIn("equipou", self.say("equipamentos", "equipar adaga"))
        self.assertIn("sintonizou", self.say("equipamentos", "sintonizar anel"))
        self.assertIn("po 7", self.say("equipamentos", "moedas po -3"))
        self.assertIn("❌", self.say("equipamentos", "moedas po muitas"))
        self.assertIn("❌", self.say("equipamentos", "equipar coroa"))
        self.assertIn("❌", self.say("equipamentos", "equipar"))
        self.assertIn("0/1", self.say("recurso", "recuperação arcana"))
        self.assertIn("❌", self.say("recurso", "recuperação arcana"))
        self.assertIn("1/1", self.say("recurso", "recuperação arcana devolver"))
        self.assertIn("Recuperação Arcana 1/1", self.say("recurso"))

    def test_initiative_and_the_battle(self):
        from systems.dnd5e.battle import DndBattleService
        battle = DndBattleService(self.db, rng=Dice(5, 15))
        self.service.batalha = battle
        self.assertIn("Nenhuma batalha", self.say("batalha"))
        self.assertIn("❌", self.say("iniciativa"))
        sheet = self._mage()
        session = battle.create_session("Caverna", 10, 10, self.gm)
        battle.add_sheet(session, sheet["id"], self.gm)
        battle.add_monsters(session, "Goblin", self.gm)
        battle.start_battle(session, self.gm)
        self.assertIn("Lia", self.say("batalha"))
        self.assertIn("15", self.say("iniciativa"))
        shown = self.say("batalha")
        self.assertIn("Goblin", shown)
        self.assertNotIn("7", shown.split("Goblin")[1].split("\n")[0].replace("17", ""))          # (no enemy PV)
        self.assertEqual(self.bot.decidir("dnd5e", "batalha"), "responder")
        self.assertIsNone(self.bot.decidir("motus", "batalha"))

    def test_the_bridge_uses_the_systems_battles(self):
        from systems.dnd5e.battle import DndBattleService
        bridge = _module("lsh_bridge")
        bridge._state.update(tried=True, db=self.db, sheets=None, battle=None)
        self.assertIsInstance(bridge._battle_service(self.db), DndBattleService)
        self.assertIsNotNone(bridge.dnd_service().batalha)

    def test_long_lists_fit_a_discord_message(self):
        made = self._mage()
        data = made["data"]
        data["magias"] += [{"nome": f"Magia de nome bem comprido {n}", "circulo": n % 9} for n in range(150)]
        data["inventario"] += [{"nome": f"Item de nome bem comprido {n}"} for n in range(150)]
        self.service.update(made["id"], data, self.ana, made["version"])
        for command in ("magia", "equipamentos", "ficha", "stats", "dados"):
            self.assertLess(len(self.say(command)), 2000, command)

    def test_the_gm_sees_everyone_and_players_do_not(self):
        self.service.create("Kor", {}, self.gm)
        self.assertIn("Nenhuma ficha chamada Kor", self.say("ficha", "Kor"))
        with self.db.connect() as con:
            con.execute("UPDATE users SET discord_id='7' WHERE id=?", (self.gm,))
        self.say("ficha", "criar Lia mago humano")
        self.assertIn("Lia", self.say("ficha", "Lia", who="7"))

    def test_replies_fit_a_discord_message(self):
        self.assertLess(len(self.say("comandos")), 2000)
        self.say("ficha", "criar Lia mago humano")
        self.assertLess(len(self.say("dados")), 2000)


class BridgeTests(Base):
    def setUp(self):
        super().setUp()
        self.bridge = _module("lsh_bridge")
        self.bridge.FICHAS_FILE = Path(self.folder) / "fichas.json"
        self.bridge.PENDING_FILE = Path(self.folder) / "fichas.pending"
        self.bridge._state.update(tried=True, db=self.db, sheets=MotusSheets(self.db), battle=BattleService(self.db))

    def test_the_bridge_knows_the_system(self):
        self.assertEqual(self.bridge.system_key(), "dnd5e")
        motus = LSHDatabase(os.path.join(self.folder, "motus.db"))
        self.addCleanup(motus.close)
        self.bridge._state.update(db=motus)
        self.assertEqual(self.bridge.system_key(), "motus")

    def test_an_unreadable_system_is_never_taken_for_motus(self):
        backup = json.dumps({"Kai": {"dono": 1}})
        self.bridge.FICHAS_FILE.write_text(backup, encoding="utf-8")
        with patch.object(self.db, "instance_info", side_effect=RuntimeError("timeout")):
            key = self.bridge.system_key()
            self.assertNotIn(key, (None, "motus"))
            self.assertEqual(self.bridge.load_fichas(), {})
            self.assertIn("tente de novo", self.bot.decidir(key, "ficha"))
            self.assertIsNone(self.bot.decidir(key, "sb"))
        self.assertEqual(self.bridge.FICHAS_FILE.read_text(encoding="utf-8"), backup)
        self.assertEqual(self.bridge.system_key(), "dnd5e")          # (read again as soon as it answers)

    def test_without_a_database_the_last_system_is_remembered(self):
        self.assertEqual(self.bridge.system_key(), "dnd5e")
        self.bridge._state.update(db=None, retry_at=float("inf"))
        self.assertEqual(self.bridge.system_key(), "dnd5e")          # (never Motus commands on a D&D game)
        self.assertIsNone(self.bridge.dnd_service())

    def test_motus_sheets_never_reach_a_dnd_database_nor_the_reverse(self):
        backup = json.dumps({"Kai": {"dono": 1}})
        self.bridge.FICHAS_FILE.write_text(backup, encoding="utf-8")
        self.bridge.PENDING_FILE.write_text("x", encoding="utf-8")
        self.assertEqual(self.bridge.load_fichas(), {})
        self.assertEqual(self.bridge._push_pending(), 0)
        self.assertTrue(self.bridge.save_fichas({"Kai": {"dono": 1}}))
        self.assertEqual(self.bridge.FICHAS_FILE.read_text(encoding="utf-8"), backup)     # (the backup is whole)
        self.assertTrue(self.bridge.PENDING_FILE.exists())                                # (kept for the Motus database)
        with self.db.connect() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM character_sheets").fetchone()[0], 0)

    def test_live_panels_see_dnd_changes(self):
        service = self.bridge.dnd_service()
        before = self.bridge.sheets_token()
        service.create("Lia", {}, self.ana)
        self.assertNotEqual(self.bridge.sheets_token(), before)

    def test_soundboard_collections_are_the_same_in_every_system(self):
        from soundboard import SoundboardService
        self.bridge._state.update(soundboard=SoundboardService(self.db), sb_ready=False, sb_ready_at=0.0)
        data = {"1": {"collections": {"Combate": {"owner": "42", "songs": [{"title": "A", "url": "https://x/a"}]}}}}
        self.assertTrue(self.bridge.soundboard_seed(data, "Combate"))
        loaded = self.bridge.soundboard_load(["1"])
        self.assertIn("Combate", loaded["1"]["collections"])


class MainTests(unittest.TestCase):
    """main.py connects to Discord when imported: its text is checked."""

    @unittest.skipUnless((BOT / "main.py").is_file(), "discord-bot folder not found")
    def test_main_routes_commands_by_system(self):
        import ast
        source = (BOT / "main.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        names = {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.assertTrue({"comando_do_sistema", "rolar", "descanso", "magia", "_espelhar_soundboard"} <= names)

    @unittest.skipUnless((BOT / "main.py").is_file(), "discord-bot folder not found")
    def test_the_real_bot_answers_by_system(self):
        import asyncio
        try:
            import discord  # noqa: F401
            import yt_dlp  # noqa: F401
        except ImportError:
            self.skipTest("discord.py not installed")
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        for name in ("main.py", "lsh_bridge.py", "dnd5e.py"):
            text = (BOT / name).read_text(encoding="utf-8")
            (folder / name).write_text(text.replace("\nbot.run(TOKEN)", "\n# bot.run(TOKEN)"), encoding="utf-8")
        with patch.dict(os.environ, {"LSH_BRIDGE": "off", "DISCORD_TOKEN": "x"}):
            sys.path.insert(0, str(folder))
            try:
                spec = importlib.util.spec_from_file_location("bot_main_dnd", folder / "main.py")
                main = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(main)
            finally:
                sys.path.remove(str(folder))
                sys.modules.pop("lsh_bridge", None)
                sys.modules.pop("dnd5e", None)

        class Ctx:
            prefix = "!"

            def __init__(self, content):
                self.sent = []
                self.message = type("M", (), {"content": content})()
                self.author = type("A", (), {"id": 42})()
                self.command = main.bot.get_command(content[1:].split()[0])

            async def send(self, text, **extra):
                self.sent.append((text, extra))

        def run(content, system, service=None):
            ctx = Ctx(content)
            self.assertIsNotNone(ctx.command, content)
            with patch.object(main.lsh_bridge, "system_key", return_value=system), \
                    patch.object(main.lsh_bridge, "dnd_service", return_value=service), \
                    patch.object(main.lsh_bridge, "dnd_rules", return_value=rules), \
                    patch.object(main.dnd5e, "responder", side_effect=lambda s, r, who, c, t: f"{c}|{t}"):
                try:
                    passed = asyncio.run(main.comando_do_sistema(ctx))
                except main.OutroSistema:
                    passed = False
            return passed, ctx.sent
        self.assertEqual(run("!ficha Kai", "motus"), (True, []))
        self.assertEqual(run("!ficha Kai", None), (True, []))
        passed, sent = run("!ficha Lia", "dnd5e", object())
        self.assertFalse(passed)
        self.assertEqual(sent[0][0], "ficha|Lia")
        passed, sent = run("!stats", "dnd5e", object())
        self.assertEqual((passed, sent[0][0]), (False, "stats|"))
        self.assertIn("view", sent[0][1])
        self.assertIn("Motus", run("!perk", "dnd5e", object())[1][0][0])
        self.assertIn("não está conectado", run("!ficha", "dnd5e", None)[1][0][0])
        self.assertEqual(run("!sb", "dnd5e", object()), (True, []))
        self.assertIn("D&D 5e", run("!rolar força", "motus")[1][0][0])
        ctx = Ctx("!ficha")
        asyncio.run(main.on_command_error(ctx, main.OutroSistema()))
        self.assertEqual(ctx.sent, [])                              # (already answered: no second message)

    @unittest.skipUnless((BOT / "main.py").is_file(), "discord-bot folder not found")
    def test_the_soundboard_copy_is_never_emptied(self):
        import ast
        source = (BOT / "main.py").read_text(encoding="utf-8")
        node = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef)
                    and n.name == "_espelhar_soundboard")
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "soundboard.json")
        space = {"json": json, "os": os, "SOUNDBOARD_FILE": path}
        exec(compile(ast.Module([node], []), "main.py", "exec"), space)
        full = {"1": {"collections": {"Combate": {"songs": []}}}}
        space["_espelhar_soundboard"](full)
        self.assertEqual(json.loads(Path(path).read_text(encoding="utf-8")), full)
        space["_espelhar_soundboard"]({"1": {"collections": {}}})
        space["_espelhar_soundboard"]({})
        self.assertEqual(json.loads(Path(path).read_text(encoding="utf-8")), full)
        with patch("builtins.open", side_effect=OSError("full disk")):
            space["_espelhar_soundboard"]({"1": {"collections": {"Nova": {"songs": []}}}})      # (never breaks !sb)


if __name__ == "__main__":
    unittest.main()

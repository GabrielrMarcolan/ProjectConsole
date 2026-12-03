"""11.1 Phase 3d: the SRD content, the GM's own content, level up."""
import _sandbox  # noqa: F401
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import channel  # noqa: E402
from database import LSHDatabase  # noqa: E402
from systems.dnd5e import combat, content, equipment, features, monsters, rules  # noqa: E402
from systems.dnd5e.battle import DndBattleService  # noqa: E402
from systems.dnd5e.content import Bestiary, Content  # noqa: E402
from systems.dnd5e.sheets import SheetService  # noqa: E402


class Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        value = self.values.pop(0)
        assert low <= value <= high, (low, value, high)
        return value


class SrdTests(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(len(content.builtin("magia")), 319)
        self.assertEqual(len(content.builtin("monstro")), 334)
        self.assertGreater(len(content.builtin("item")), 590)               # (548 and the weapons and armour)
        self.assertEqual(len(content.builtin("subclasse")), 12)

    def test_every_entry_is_clean_and_every_formula_rolls(self):
        mods = {**{key: 3 for key in rules.ABILITIES}, "prof": 2, "mod": 3}
        for kind in ("magia", "item", "monstro"):
            for name, entry in content.builtin(kind).values():
                self.assertEqual(content.normalize(kind, entry), entry, name)
                self.assertLessEqual(len(name), 60)
                self.assertTrue(content.summary(kind, entry), name)
        for name, spell in content.builtin("magia").values():
            for formula in (spell["dano"], spell["por_circulo"]):
                if formula:
                    rules.roll_damage(formula, mods)
            self.assertIn("Texto original (SRD 5.1)", spell["descricao"], name)
            self.assertTrue(spell["escola"] and spell["tempo"] and spell["alcance"] and spell["duracao"], name)
            if spell["circulo"]:
                self.assertTrue(spell["classes"], name)
            if spell["condicao"]:
                self.assertIn(spell["condicao"], combat.CONDITIONS, name)
            combat.ability_of(spell)
        for name, block in content.builtin("monstro").values():
            self.assertTrue(block["tipo"] and block["pv"], name)
            monsters.roll_hp(block)
            for known in block["acoes"]:
                for formula in (known["dano"], known["dano2"]):
                    if formula:
                        rules.roll_damage(formula, mods)
                if known["condicao"]:
                    self.assertIn(known["condicao"], combat.CONDITIONS, name)

    def test_known_values(self):
        goblin = content.builtin("monstro")["goblin"][1]
        self.assertEqual((goblin["ca"], goblin["pv"], goblin["nd"], goblin["pericias"]), (15, 7, "1/4", {"furtividade": 6}))
        self.assertEqual([a["nome"] for a in goblin["acoes"]], ["Cimitarra", "Arco Curto"])
        dragon = content.builtin("monstro")["dragao vermelho adulto"][1]
        breath = monsters.find_action(dragon, "Sopro de Fogo")
        self.assertEqual((breath["cd"], breath["dano"], breath["forma"], breath["tamanho"], breath["recarga"], breath["meio"]),
                         (21, "18d6", "cone", 18.0, 5, True))
        self.assertEqual(dragon["imunidades"], ["fogo"])
        ball = content.builtin("magia")["bola de fogo"][1]
        self.assertEqual((ball["circulo"], ball["dano"], ball["por_circulo"], ball["save"], ball["meio"], ball["forma"],
                          ball["tamanho"], ball["alcance_m"], ball["classes"]),
                         (3, "8d6", "1d6", "des", True, "esfera", 6.0, 45.0, ["feiticeiro", "mago"]))
        cure = content.builtin("magia")["curar ferimentos"][1]
        self.assertEqual((cure["cura"], cure["dano"], cure["por_circulo"]), (True, "1d8+MOD", "1d8"))
        ring = content.builtin("item")[rules.plain("Anel de Proteção")][1]
        self.assertEqual((ring["requer_sintonia"], ring["bonus_ca"], ring["bonus_saves"]), (True, 1, 1))
        rope = content.builtin("item")[rules.plain("Corda de cânhamo (15 m)")][1]
        self.assertEqual((rope["peso"], rope["preco"]), (5.0, "1 po"))

    def test_spells_cast_from_the_catalogue(self):
        names = ["Bola de Fogo", "Mísseis Mágicos", "Curar Ferimentos", "Cura Completa", "Raio de Fogo"]
        sheet = rules.normalize({"classes": [{"classe": "mago", "nivel": 17}], "atributos": {"int": 16}, "magias": [
            {**content.builtin("magia")[rules.plain(n)][1], "preparada": True} for n in names]})
        self.assertEqual(rules.cast(sheet, "Bola de Fogo", 5, rng=Dice(*[1] * 10))["dano"]["total"], 10)
        self.assertEqual([r["dano"]["total"] for r in rules.cast(sheet, "Mísseis Mágicos", 3, rng=Dice(*[1] * 5))["raios"]],
                         [2] * 5)
        self.assertEqual(rules.cast(sheet, "Curar Ferimentos", 9, rng=Dice(*[1] * 9))["dano"]["total"], 12)
        self.assertEqual(rules.cast(sheet, "Cura Completa", 8)["dano"]["total"], 90)
        self.assertEqual(rules.cast(sheet, "Raio de Fogo", rng=Dice(10, 1, 1, 1, 1))["dano"]["total"], 4)

    def test_rays_and_repeated_saves_in_the_srd(self):
        known = {name: content.builtin("magia")[rules.plain(name)][1] for name in (
            "Rajada Mística", "Raio Ardente", "Mísseis Mágicos", "Imobilizar Pessoa", "Bola de Fogo")}
        self.assertEqual([(s["raios"], s["raios_circulo"]) for s in known.values()],
                         [(1, 0), (3, 1), (3, 1), (0, 0), (0, 0)])
        self.assertEqual([s["repete"] for s in known.values()], [False, False, False, True, False])
        ghoul = content.builtin("monstro")["carnical"][1]
        self.assertTrue(monsters.find_action(ghoul, "Garras")["repete"])

    def test_dragons_breathe_far(self):
        dragon = content.builtin("monstro")["dragao vermelho anciao"][1]
        breath = monsters.find_action(dragon, "Sopro de Fogo")
        from targeting import clean_ability
        self.assertEqual(clean_ability(combat.ability_of(breath))["raio"], 18)      # (27 m)

    def test_class_features(self):
        self.assertIn("Fúria", features.gained("barbaro", 1))
        self.assertEqual(features.gained("mago", 4), ["Incremento no Valor de Habilidade"])
        self.assertEqual(features.gained("guerreiro", 6), ["Incremento no Valor de Habilidade"])
        self.assertEqual(features.gained("ninja", 1), [])
        self.assertEqual(set(features.CLASSES), set(rules.CLASSES))
        self.assertEqual(set(features.RACES), set(rules.RACES))


RACE = {"nome": "Tabaxi", "bonus": {"des": 2, "car": 1}, "deslocamento": 9, "pequeno": False, "armas": ["adaga"],
        "tracos": "Agilidade Felina"}
KLASS = {"nome": "Artífice", "dado": 8, "saves": ["con", "int"], "n_pericias": 2, "pericias": ["arcanismo", "historia"],
         "conjura": "meia", "atributo": "int", "prepara": 2, "ritual": True, "armas": ["simples"],
         "armaduras": ["leve", "media", "escudo"], "niveis": {"1": "Engenhocas; Conjuração", "2": "Infusões"}}


class OwnContentRulesTests(unittest.TestCase):
    def sheet(self, **extra):
        return rules.normalize({
            "raca": rules.own_key("Tabaxi"), "classes": [{"classe": rules.own_key("Artífice"), "nivel": 5}],
            "atributos": {"for": 10, "des": 16, "con": 14, "int": 16},
            "proprias": {"racas": {rules.own_key("Tabaxi"): RACE}, "classes": {rules.own_key("Artífice"): KLASS,
                                                                              rules.own_key("Outra"): KLASS}}, **extra})

    def test_numbers(self):
        data = self.sheet()
        d = rules.derived(data)
        self.assertEqual(rules.title(data), "Tabaxi · Artífice 5")
        self.assertEqual((d["nivel"], d["pv_max"], d["espacos"], d["dados_vida"]), (5, 8 + 2 + 4 * 7, [4, 2], {"8": 5}))
        self.assertEqual(d["saves"]["int"], 3 + 3)
        self.assertEqual(d["conjuracao"], [{"classe": rules.own_key("Artífice"), "atributo": "int", "cd": 14, "ataque": 6}])
        self.assertEqual(d["preparo"], {rules.own_key("Artífice"): {"max": 5, "usadas": 0}})
        self.assertEqual(list(data["proprias"]["classes"]), [rules.own_key("Artífice")])     # (only what it uses)
        self.assertEqual(rules.normalize(data), data)
        self.assertEqual(rules.class_name(data, rules.own_key("Artífice")), "Artífice")

    def test_proficiencies_and_rituals(self):
        data = self.sheet(inventario=[{**equipment.make("maca"), "equipado": True}, {**equipment.make("placas"), "equipado": True}],
                          magias=[{"nome": "Alarme", "circulo": 1, "ritual": True, "preparada": True}])
        self.assertEqual(rules.attacks(data)[0]["total"], 0 + 3)
        self.assertTrue(any("proficiência" in text for text in rules.derived(data)["avisos"]))
        rules.cast(data, "Alarme", ritual=True)

    def test_missing_definitions_fall_back(self):
        data = rules.normalize({"raca": "x_tabaxi", "classes": [{"classe": "x_artifice", "nivel": 3}]})
        self.assertEqual((data["raca"], data["classes"][0]["classe"]), ("humano", "guerreiro"))
        for junk in ({"proprias": 5}, {"proprias": {"racas": [], "classes": {"x_a": 3}}, "classes": [{"classe": "x_a"}]},
                     {"proprias": {"classes": {"x_a": {"dado": "x", "saves": 9, "niveis": []}}}, "classes": [{"classe": "x_a"}]}):
            made = rules.normalize(junk)
            self.assertEqual(rules.normalize(made), made)
            rules.derived(made)

    def test_race_bonuses(self):
        base = {key: 10 for key in rules.ABILITIES}
        self.assertEqual(rules.with_race(base, rules.race_def(RACE))["des"], 12)
        choosing = rules.race_def({**RACE, "escolhe": 1})
        self.assertEqual(rules.with_race(base, choosing, ["for"])["for"], 11)
        with self.assertRaises(ValueError):
            rules.with_race(base, choosing, ["des"])


@unittest.skipUnless(channel.is_dev(), "D&D 5e is in dev builds only")
class Base(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="lsh-dndc-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.db = LSHDatabase(os.path.join(self.folder, "dnd.db"))
        self.addCleanup(self.db.close)
        self.db.set_instance_name("Masmorra", "dnd5e")
        self.gm = self.db.create_user("gm", "GM", "a-long-password", rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = self.db.create_user("ana", "Ana", "a-long-password", rank="AGENTE")
        self.content, self.sheets = Content(self.db), SheetService(self.db)


class ContentTests(Base):
    def names(self, kind, who=None):
        return {item["name"]: item for item in self.content.list(kind, who or self.gm)}

    def test_everyone_reads_and_only_the_gm_writes(self):
        self.assertIn("Bola de Fogo", self.names("magia", self.ana))
        with self.assertRaises(PermissionError):
            self.content.list("monstro", self.ana)
        with self.assertRaises(PermissionError):
            self.content.save("magia", "X", {}, self.ana)
        with self.assertRaises(ValueError):
            self.content.list("feitiço", self.gm)

    def test_own_entries_replace_and_give_back(self):
        made = self.content.save("magia", "Bola de Fogo", {"circulo": 2, "dano": "6d6"}, self.gm)
        shown = self.names("magia")
        self.assertEqual((len(shown), shown["Bola de Fogo"]["data"]["dano"], shown["Bola de Fogo"]["replaces"]),
                         (319, "6d6", True))
        with self.assertRaises(ValueError):
            self.content.save("magia", "BOLA DE FOGO", {}, self.gm)
        changed = self.content.save("magia", "Bola de Fogo", {"circulo": 2, "dano": "7d6"}, self.gm, made["id"], made["version"])
        with self.assertRaises(ValueError):
            self.content.save("magia", "Bola de Fogo", {}, self.gm, made["id"], made["version"])      # (edited meanwhile)
        with self.assertRaises(PermissionError):
            self.content.delete("magia", changed["id"], self.ana)
        self.content.delete("magia", changed["id"], self.gm)
        self.assertEqual(self.names("magia")["Bola de Fogo"]["data"]["dano"], "8d6")
        with self.assertRaises(ValueError):
            self.content.delete("magia", None, self.gm)

    def test_every_kind_is_kept(self):
        for kind, data in (("magia", {"circulo": 1}), ("item", {"peso": 2}), ("monstro", {"pv": 5}), ("raca", RACE),
                           ("classe", KLASS), ("subclasse", {"classe": "mago", "texto": "T"}),
                           ("antecedente", {"pericias": ["historia"], "texto": "T"}), ("talento", {"texto": "T"})):
            made = self.content.save(kind, "Coisa Nova", data, self.gm)
            self.assertIn("Coisa Nova", self.names(kind), kind)
            self.assertEqual(content.normalize(kind, made["data"]), made["data"])
        self.assertEqual(self.names("raca")["Coisa Nova"]["data"]["bonus"], {"des": 2, "car": 1})

    def test_srd_monsters_go_to_the_map(self):
        battle = DndBattleService(self.db, rng=Dice())
        session = battle.create_session("M", 10, 10, self.gm)
        pin = battle.add_monsters(session, "goblin", self.gm)[0]
        shown = next(p for p in battle.session_state(session, self.gm)["pins"] if p["id"] == pin)
        self.assertEqual((shown["name"], shown["hp"], shown["dnd"]["ca"]), ("Goblin", 7, 15))
        with self.assertRaises(ValueError):
            battle.add_monsters(session, "Monstro Que Não Existe", self.gm)

    def test_a_players_sheet_with_the_gms_race_and_class(self):
        self.content.save("raca", "Tabaxi", RACE, self.gm)
        self.content.save("classe", "Artífice", KLASS, self.gm)
        made = self.sheets.create("Gato", {"raca": rules.own_key("Tabaxi"), "classes": [
            {"classe": rules.own_key("Artífice"), "nivel": 1}]}, self.ana)
        self.assertEqual(made["title"], "Tabaxi · Artífice 1")
        for item in self.content.list("raca", self.gm) + self.content.list("classe", self.gm):
            self.content.delete(item["kind"], item["id"], self.gm)
        kept = self.sheets.update(made["id"], {**made["data"], "xp": 10}, self.ana, made["version"])
        self.assertEqual(kept["title"], "Tabaxi · Artífice 1")                       # (the sheet keeps its own copy)

    def test_level_up(self):
        made = self.sheets.create("Lia", {"classes": [{"classe": "guerreiro", "nivel": 1}], "atributos": {"con": 14}}, self.ana)
        up = self.sheets.level_up(made["id"], "guerreiro", self.ana)
        self.assertEqual((up["sheet"]["data"]["classes"][0]["nivel"], up["sheet"]["derived"]["pv_max"]), (2, 12 + 8))
        self.assertEqual(up["sheet"]["data"]["pv_atual"], 20)
        self.assertIn("Surto de Ação", up["texto"])
        self.assertIn("Surto de Ação", up["sheet"]["data"]["caracteristicas"])
        self.sheets.rng = Dice(3)
        up = self.sheets.level_up(made["id"], "guerreiro", self.ana, rolar=True)
        self.assertEqual(up["sheet"]["derived"]["pv_max"], 20 + 3 + 2)
        up = self.sheets.level_up(made["id"], "mago", self.ana)                       # (multiclass)
        self.assertEqual(up["sheet"]["title"], "Humano · Guerreiro 3 / Mago 1")
        self.assertEqual(up["sheet"]["derived"]["pv_max"], 25 + 4 + 2)
        self.sheets.set_locked(made["id"], True, self.gm)
        with self.assertRaises(PermissionError):
            self.sheets.level_up(made["id"], "mago", self.ana)
        with self.assertRaises(ValueError):
            self.sheets.level_up(made["id"], "ninja", self.gm)
        top = self.sheets.create("Max", {"classes": [{"classe": "mago", "nivel": 20}]}, self.ana)
        with self.assertRaises(ValueError):
            self.sheets.level_up(top["id"], "mago", self.ana)


class PageTests(Base):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _window(self, user, role="AGENT"):
        db = self.db

        class _Auth:
            _db = db
            _user = {"id": user, "username": "u", "role": role, "clearance": 5 if role == "ADMIN" else 1,
                     "display_name": "U", "rank": "AGENTE"}
            status = "DATABASE ONLINE"

            def run_background(self, operation, success, failure):
                try:
                    result = operation()
                except Exception as exc:
                    failure(exc)
                else:
                    success(result)
                return True

            def logout(self):
                pass
        from qt_app import MainWindow
        window = MainWindow(_Auth())
        self.addCleanup(window.close)
        return window

    def test_picking_spells_and_items(self):
        from qt_dnd_content import PickDialog
        made = self.sheets.create("Lia", {"classes": [{"classe": "mago", "nivel": 3}]}, self.ana)
        window = self._window(self.ana)
        view = window.fichas_view
        view._show(self.sheets.list(self.ana))
        dialog = PickDialog(window, "magia", view.lists.add_picked, classe="mago")
        self.assertEqual(dialog.filter.currentData(), "mago")
        self.assertTrue(all("mago" in item["data"]["classes"] for item in dialog.shown))
        dialog.filter.setCurrentIndex(0)
        self.assertEqual(len(dialog.shown), 319)
        dialog.search.setText("misseis")
        self.assertEqual([item["name"] for item in dialog.shown], ["Mísseis Mágicos"])
        self.assertIn("dardos", dialog.info.toPlainText())
        dialog.pick()
        self.assertEqual(self.sheets.get(made["id"], self.ana)["data"]["magias"][0]["raios"], 3)
        items = PickDialog(window, "item", view.lists.add_picked)
        items.search.setText("poção de cura")
        items.pick()
        self.assertTrue(self.sheets.get(made["id"], self.ana)["data"]["inventario"])

    def test_the_editor(self):
        from qt_dnd_content import ContentDialog, form_of
        from qt_dnd_lists import FormDialog
        window = self._window(self.gm, "ADMIN")
        dialog = ContentDialog(window)
        for index in range(dialog.kind.count()):
            dialog.kind.setCurrentIndex(index)
            kind = dialog.kind.currentData()
            for item in dialog.shown[:3]:
                if kind == "monstro":
                    continue
                form = FormDialog("X", form_of(kind, item["data"]), dialog.flat(kind, item["name"], item["data"]))
                again = dialog.unflat(kind, form.values(), item["data"])
                self.assertEqual(content.normalize(kind, {**again, "nome": item["name"]}),
                                 content.normalize(kind, {**item["data"], "nome": item["name"]}), (kind, item["name"]))
        self.content.save("raca", "Tabaxi", RACE, self.gm)
        self.content.save("classe", "Artífice", KLASS, self.gm)
        for kind in ("raca", "classe"):
            dialog.kind.setCurrentIndex(dialog.kind.findData(kind))
            item = next(i for i in dialog.shown if i["source"] == "custom")
            form = FormDialog("X", form_of(kind, item["data"]), dialog.flat(kind, item["name"], item["data"]))
            self.assertEqual(content.normalize(kind, {**dialog.unflat(kind, form.values(), item["data"]), "nome": item["name"]}),
                             item["data"])
        self.assertIn("CC BY 4.0", dialog.credit.text())

    def test_new_sheets_and_the_form_know_the_gms_content(self):
        self.content.save("raca", "Tabaxi", RACE, self.gm)
        self.content.save("classe", "Artífice", KLASS, self.gm)
        from qt_dnd_sheets import NewSheetDialog
        dialog = NewSheetDialog(None, (), {"racas": self.content.list("raca", self.ana),
                                           "classes": self.content.list("classe", self.ana),
                                           "antecedentes": self.content.list("antecedente", self.ana)})
        dialog.race.setCurrentIndex(dialog.race.findData(rules.own_key("Tabaxi")))
        dialog.klass.setCurrentIndex(dialog.klass.findData(rules.own_key("Artífice")))
        dialog.background.setCurrentIndex(dialog.background.findText("Acólito"))
        data = dialog.data()
        self.assertEqual(data["atributos"]["des"], 14 + 2)
        made = self.sheets.create("Gato", data, self.ana)
        self.assertEqual(made["title"], "Tabaxi · Artífice 1")
        self.assertEqual(made["data"]["pericias"], {"intuicao": 1, "religiao": 1})
        self.assertIn("Engenhocas", made["data"]["caracteristicas"])
        self.assertIn("Agilidade Felina", made["data"]["caracteristicas"])
        window = self._window(self.ana)
        window.fichas_view._show(self.sheets.list(self.ana))
        self.assertEqual(window.fichas_view.collect(), made["data"])
        self.assertEqual(window.fichas_view.race.currentText(), "Tabaxi")


if __name__ == "__main__":
    unittest.main()

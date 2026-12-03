"""11.1 Phase 3a: D&D sheets in the database (owner, GM, lock, rolls)."""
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
from systems.dnd5e.sheets import SheetConflict, SheetService  # noqa: E402


class Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        return self.values.pop(0)


@unittest.skipUnless(channel.is_dev(), "D&D 5e is in dev builds only")
class Base(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="lsh-dnd-")
        self.db = LSHDatabase(os.path.join(self.folder, "dnd.db"))
        self.db.set_instance_name("Masmorra", "dnd5e")
        self.gm = self.db.create_user("gm", "GM", "a-long-password", rank="AGENTE", role="ADMIN", clearance=5)
        self.ana = self.db.create_user("ana", "Ana", "a-long-password", rank="AGENTE")
        self.bob = self.db.create_user("bob", "Bob", "a-long-password", rank="AGENTE")
        self.service = SheetService(self.db)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.folder, ignore_errors=True)

    def make(self, name="Lia", actor=None, **data):
        return self.service.create(name, data or {"classes": [{"classe": "mago", "nivel": 3}]}, actor or self.ana)


@unittest.skipUnless(channel.is_dev(), "D&D 5e is in dev builds only")
class SheetTests(Base):
    def test_players_see_their_own_and_the_gm_sees_all(self):
        mine = self.make()
        self.make("Kor", self.bob)
        self.assertEqual([s["name"] for s in self.service.list(self.ana)], ["Lia"])
        self.assertEqual([s["name"] for s in self.service.list(self.gm)], ["Kor", "Lia"])
        with self.assertRaises(PermissionError):
            self.service.get(mine["id"], self.bob)
        self.assertEqual(mine["derived"]["nivel"], 3)
        self.assertTrue(mine["principal"])                          # (the first one is the main sheet)

    def test_names(self):
        self.make()
        for bad in ("", "   ", "lia", "LIA", "x" * 61):
            with self.assertRaises(ValueError, msg=bad):
                self.make(bad, self.bob)

    def test_the_gm_makes_a_sheet_for_a_player(self):
        made = self.service.create("Kor", {}, self.gm, owner_user_id=self.bob)
        self.assertEqual([s["id"] for s in self.service.list(self.bob)], [made["id"]])
        with self.assertRaises(PermissionError):
            self.service.create("Mia", {}, self.ana, owner_user_id=self.bob)

    def test_edits_lock_and_conflicts(self):
        made = self.make()
        changed = self.service.update(made["id"], {**made["data"], "xp": 900}, self.ana, made["version"])
        self.assertEqual((changed["data"]["xp"], changed["version"]), (900, made["version"] + 1))
        with self.assertRaises(SheetConflict):
            self.service.update(made["id"], made["data"], self.ana, made["version"])
        with self.assertRaises(PermissionError):
            self.service.update(made["id"], made["data"], self.bob, changed["version"])
        with self.assertRaises(PermissionError):
            self.service.set_locked(made["id"], True, self.ana)
        locked = self.service.set_locked(made["id"], True, self.gm)
        with self.assertRaises(PermissionError):
            self.service.update(made["id"], made["data"], self.ana, locked["version"])
        self.assertEqual(self.service.vitals(made["id"], "dano", 3, self.ana)["data"]["pv_atual"], 11)   # (play goes on)
        self.service.update(made["id"], made["data"], self.gm, locked["version"] + 1)

    def test_life_slots_and_rests(self):
        made = self.make()                                          # (mago 3, CON 10: 6 + 4 + 4)
        self.assertEqual(made["derived"]["pv_max"], 14)
        self.assertEqual(self.service.vitals(made["id"], "dano", 5, self.ana)["data"]["pv_atual"], 9)
        self.assertEqual(self.service.vitals(made["id"], "cura", 2, self.ana)["data"]["pv_atual"], 11)
        self.assertEqual(self.service.vitals(made["id"], "temp", 6, self.ana)["data"]["pv_temp"], 6)
        self.assertEqual(self.service.slot(made["id"], 1, self.ana)["data"]["espacos_usados"], [1, 0])
        self.assertEqual(self.service.slot(made["id"], "pacto", self.ana, error_ok=True)["erro"],
                         "A ficha não tem Magia de Pacto.")
        self.service.rest(made["id"], "longo", self.ana)
        rested = self.service.get(made["id"], self.ana)["data"]
        self.assertEqual((rested["pv_atual"], rested["espacos_usados"]), (14, [0, 0]))
        with self.assertRaises(ValueError):
            self.service.vitals(made["id"], "explodir", 1, self.ana)
        with self.assertRaises(PermissionError):
            self.service.vitals(made["id"], "dano", 1, self.bob)

    def test_rolls(self):
        made = self.make(classes=[{"classe": "ladino", "nivel": 1}], pericias={"furtividade": 2})
        self.service.rng = Dice(10)
        self.assertEqual(self.service.roll(made["id"], "pericia", "furtividade", self.ana)["total"], 14)
        self.service.vitals(made["id"], "dano", 8, self.ana)
        self.service.rng = Dice(15)
        self.assertIn("sucesso", self.service.roll(made["id"], "morte", "", self.ana)["texto"])
        self.assertEqual(self.service.get(made["id"], self.ana)["data"]["testes_morte"]["sucessos"], 1)
        with self.assertRaises(PermissionError):
            self.service.roll(made["id"], "atributo", "for", self.bob)

    def test_lists(self):
        made = self.make()
        made = self.service.add_entry(made["id"], "magias", {"nome": "Sono", "circulo": 1}, self.ana)
        made = self.service.add_entry(made["id"], "recursos", {"nome": "Recuperação", "max": 2}, self.ana)
        made = self.service.add_entry(made["id"], "inventario", {"nome": "Corda", "qtd": 2, "peso": 5}, self.ana)
        rope, sleep = made["data"]["inventario"][0]["id"], made["data"]["magias"][0]["id"]
        for field, entry in (("magias", {"nome": "SONO"}), ("recursos", {"nome": "recuperacao"}),
                             ("inventario", {"nome": " "}), ("ataques", {"nome": "x"})):
            with self.assertRaises(ValueError, msg=field):
                self.service.add_entry(made["id"], field, entry, self.ana)
        self.service.act(made["id"], "preparar", self.ana, entry_id=sleep, on=True)
        changed = self.service.edit_entry(made["id"], "magias", sleep, {"nome": "Sono Profundo", "circulo": 1,
                                                                       "concentracao": True}, self.ana)
        self.assertTrue(changed["data"]["magias"][0]["preparada"])           # (an edit keeps what play set)
        self.service.act(made["id"], "conjurar", self.ana, nome="sono profundo")
        renamed = self.service.edit_entry(made["id"], "magias", sleep, {"nome": "Sono", "circulo": 1,
                                                                       "concentracao": True}, self.ana)
        self.assertEqual(renamed["data"]["concentracao"], "Sono")            # (still concentrating on it)
        gone = self.service.remove_entry(made["id"], "inventario", rope, self.ana)
        self.assertEqual(gone["data"]["inventario"], [])
        for call in (lambda: self.service.edit_entry(made["id"], "inventario", rope, {"nome": "X"}, self.ana),
                     lambda: self.service.remove_entry(made["id"], "inventario", rope, self.ana),
                     lambda: self.service.act(made["id"], "explodir", self.ana)):
            with self.assertRaises(ValueError):
                call()
        for call in (lambda: self.service.add_entry(made["id"], "magias", {"nome": "X"}, self.bob),
                     lambda: self.service.act(made["id"], "moedas", self.bob, tipo="po", mudanca=5)):
            with self.assertRaises(PermissionError):
                call()

    def test_a_locked_sheet_plays_but_gains_nothing(self):
        made = self.make(inventario=[{"nome": "Poção", "qtd": 2}], moedas={"po": 10},
                         recursos=[{"nome": "Fúria", "max": 2}])
        potion, rage = made["data"]["inventario"][0]["id"], made["data"]["recursos"][0]["id"]
        self.service.set_locked(made["id"], True, self.gm)
        self.service.act(made["id"], "quantidade", self.ana, entry_id=potion, mudanca=-1)
        self.service.act(made["id"], "moedas", self.ana, tipo="po", mudanca=-4)
        self.service.act(made["id"], "recurso", self.ana, entry_id=rage)
        self.service.act(made["id"], "equipar", self.ana, entry_id=potion, on=True)
        for action, args in (("quantidade", {"entry_id": potion, "mudanca": 1}),
                             ("moedas", {"tipo": "po", "mudanca": 1})):
            with self.assertRaises(PermissionError):
                self.service.act(made["id"], action, self.ana, **args)
        for call in (lambda: self.service.add_entry(made["id"], "inventario", {"nome": "Espada"}, self.ana),
                     lambda: self.service.edit_entry(made["id"], "inventario", potion, {"nome": "X"}, self.ana),
                     lambda: self.service.remove_entry(made["id"], "inventario", potion, self.ana)):
            with self.assertRaises(PermissionError):
                call()
        given = self.service.act(made["id"], "moedas", self.gm, tipo="po", mudanca=50)["sheet"]
        self.assertEqual((given["data"]["moedas"]["po"], given["data"]["inventario"][0]["qtd"]), (56, 1))

    def test_casting_and_concentration_on_damage(self):
        made = self.make(atributos={"int": 16, "con": 14}, classes=[{"classe": "mago", "nivel": 5}],
                         magias=[{"nome": "Voo", "circulo": 3, "preparada": True, "concentracao": True}])
        cast = self.service.act(made["id"], "conjurar", self.ana, nome="Voo")
        self.assertIn("Voo (3º círculo)", cast["texto"])
        self.assertEqual(cast["sheet"]["data"]["concentracao"], "Voo")
        self.service.vitals(made["id"], "temp", 5, self.ana)
        self.service.rng = Dice(3)
        hit = self.service.vitals(made["id"], "dano", 4, self.ana)            # (temporary PV don't avoid the save)
        self.assertIn("perdeu", hit["aviso"])
        self.assertEqual(hit["data"]["concentracao"], "")
        self.assertEqual(self.service.vitals(made["id"], "dano", 1, self.ana)["aviso"], "")
        self.service.act(made["id"], "largar", self.ana)
        with self.assertRaises(ValueError):
            self.service.act(made["id"], "conjurar", self.ana, nome="Desejo")
        self.assertEqual(self.service.get(made["id"], self.ana)["data"]["espacos_usados"], [0, 0, 1])

    def test_main_sheet_and_delete(self):
        first, second = self.make(), self.make("Nia")
        self.assertFalse(second["principal"])
        self.service.set_principal(second["id"], self.ana)
        self.assertEqual([s["name"] for s in self.service.list(self.ana) if s["principal"]], ["Nia"])
        with self.assertRaises(PermissionError):
            self.service.delete(first["id"], self.bob)
        self.service.delete(second["id"], self.ana)
        self.assertEqual([s["name"] for s in self.service.list(self.ana)], ["Lia"])

    def test_discord(self):
        with self.db.connect() as con:
            con.execute("UPDATE users SET discord_id='42' WHERE id=?", (self.ana,))
        self.make()
        self.assertEqual(self.service.user_for_discord("42"), self.ana)
        self.assertIsNone(self.service.user_for_discord("43"))
        self.assertEqual(self.service.main_sheet(self.ana)["name"], "Lia")
        self.assertIsNone(self.service.main_sheet(self.bob))
        self.assertEqual(self.service.find("lia", self.ana)["name"], "Lia")
        self.assertIsNone(self.service.find("lia", self.bob))

    def test_broken_stored_sheets_open(self):
        made = self.make()
        with self.db.connect() as con:
            con.execute("UPDATE system_sheets SET data_json='{{{' WHERE id=?", (made["id"],))
        self.assertEqual(self.service.get(made["id"], self.ana)["derived"]["nivel"], 1)


@unittest.skipUnless(channel.is_dev(), "D&D 5e is in dev builds only")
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

    def test_a_dnd_database_has_the_dnd_sheet_page(self):
        from qt_dnd_sheets import DndSheetsView
        made = self.make()
        window = self._window(self.ana)
        self.assertEqual(window.system.key, "dnd5e")
        view = window.fichas_view
        self.assertIsInstance(view, DndSheetsView)
        view._show(self.service.list(self.ana))
        self.assertEqual(view.sheet["id"], made["id"])
        self.assertIn("14", view.vitals_label.text())
        self.assertEqual(view.ability_spins["for"].value(), 10)
        view.ability_spins["con"].setValue(14)
        self.assertEqual(view.collect()["atributos"]["con"], 14)
        self.assertEqual(len(view.skill_boxes), 18)

    def test_editing_never_loses_what_the_page_does_not_show(self):
        made = self.make(classes=[{"classe": "mago", "nivel": 3}], espacos_usados=[2, 1], xp=950, notas="segredo",
                         ataques=[{"nome": "Adaga", "dano": "1d4+DES", "tipo": "perfurante", "atributo": "des"}])
        window = self._window(self.ana)
        window.fichas_view._show(self.service.list(self.ana))
        self.assertEqual(window.fichas_view.collect(), made["data"])

    def _page(self, made, user=None):
        window = self._window(user or self.ana, "ADMIN" if user == self.gm else "AGENT")
        window.fichas_view._show(self.service.list(user or self.ana))
        self.assertEqual(window.fichas_view.sheet["id"], made["id"])
        return window.fichas_view

    def _full(self):
        from systems.dnd5e import equipment
        return self.make(
            classes=[{"classe": "mago", "nivel": 3}], atributos={"int": 16, "for": 12},
            inventario=[{**equipment.make("adaga"), "equipado": True}, {"nome": "Poção", "qtd": 3},
                        {"nome": "Anel", "requer_sintonia": True}], moedas={"po": 7},
            magias=[{"nome": "Sono", "circulo": 1, "preparada": True}, {"nome": "Voo", "circulo": 2,
                                                                       "concentracao": True}],
            recursos=[{"nome": "Recuperação Arcana", "max": 1}])

    def test_the_lists_are_shown_and_played(self):
        from PySide6.QtCore import Qt
        made = self._full()
        view = self._page(made)
        panel = view.lists
        self.assertEqual([panel.tables[f].rowCount() for f in ("inventario", "magias", "recursos")], [3, 2, 1])
        self.assertIn("Adaga", view.attack_pick.itemText(0))
        self.assertIn("po 7", panel.purse_label.text())
        self.assertIn("1/6", panel.prepared_label.text())
        panel.tables["magias"].item(1, 2).setCheckState(Qt.CheckState.Checked)       # (preparing Voo)
        self.assertTrue(self.service.get(made["id"], self.ana)["data"]["magias"][1]["preparada"])
        panel.tables["magias"].selectRow(1)
        panel.cast()
        self.assertEqual(view.sheet["data"]["concentracao"], "Voo")
        self.assertIn("Voo", panel.prepared_label.text())
        self.assertIn("Voo", view.result_label.text())
        panel.tables["inventario"].selectRow(1)
        panel.change_quantity(-1)
        panel.change_quantity(-1)
        self.assertEqual(view.sheet["data"]["inventario"][1]["qtd"], 1)
        self.assertEqual(panel.tables["inventario"].currentRow(), 1)                 # (the selection stays)
        panel.tables["inventario"].item(0, 3).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(view.attack_pick.count(), 0)
        panel.tables["recursos"].selectRow(0)
        panel.use_feature()
        self.assertEqual(view.sheet["data"]["recursos"][0]["usados"], 1)
        panel.coin_amount.setValue(3)
        panel.coin_kind.setCurrentText("po")
        panel.change_coins(-1)
        self.assertEqual(view.sheet["data"]["moedas"]["po"], 4)

    def test_a_refused_check_goes_back(self):
        from unittest.mock import patch
        from PySide6.QtCore import Qt
        made = self.make(inventario=[{"nome": f"Anel {n}", "requer_sintonia": True, "sintonizado": n < 3}
                                     for n in range(4)])
        panel = self._page(made).lists
        with patch("qt_app.QMessageBox.warning") as warning:
            panel.tables["inventario"].item(3, 4).setCheckState(Qt.CheckState.Checked)
        warning.assert_called_once()
        self.assertEqual(panel.tables["inventario"].item(3, 4).checkState(), Qt.CheckState.Unchecked)

    def test_playing_never_loses_what_is_being_typed(self):
        made = self._full()
        view = self._page(made)
        view.ability_spins["con"].setValue(15)
        view.lists.tables["inventario"].selectRow(1)
        view.lists.change_quantity(-1)
        self.assertEqual(view.ability_spins["con"].value(), 15)
        view.save()
        stored = self.service.get(made["id"], self.ana)["data"]
        self.assertEqual((stored["atributos"]["con"], stored["inventario"][1]["qtd"]), (15, 2))

    def test_saving_over_a_battle_keeps_both(self):
        made = self._full()
        view = self._page(made)
        view.ability_spins["con"].setValue(15)
        self.service.vitals(made["id"], "dano", 2, self.gm)            # (a hit meanwhile, in the battle)
        view.save()
        stored = self.service.get(made["id"], self.ana)["data"]
        self.assertEqual(stored["atributos"]["con"], 15)
        self.assertEqual(stored["pv_atual"], made["data"]["pv_atual"] - 2)
        self.assertFalse(view._dirty)

    def test_two_people_editing_the_form_still_conflict(self):
        from unittest.mock import patch
        made = self._full()
        view = self._page(made)
        view.ability_spins["con"].setValue(15)
        self.service.update(made["id"], {**made["data"], "xp": 300}, self.gm, made["version"])
        with patch("qt_app.QMessageBox.warning") as warning:
            view.save()
        warning.assert_called_once()
        self.assertEqual(self.service.get(made["id"], self.ana)["data"]["atributos"]["con"], 10)
        self.assertTrue(view._dirty)                                   # (what was typed is still there)

    def test_spells_are_listed_by_circle(self):
        made = self.make(magias=[{"nome": "Voo", "circulo": 3}, {"nome": "Luz", "circulo": 0}, {"nome": "Alarme", "circulo": 1}])
        table = self._page(made).lists.tables["magias"]
        self.assertEqual([table.item(row, 0).text() for row in range(3)], ["Luz", "Alarme", "Voo"])

    def test_the_pin_picture(self):
        made = self.make()
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        self.service.set_image(made["id"], png, self.ana)
        self.assertEqual(self.service.images({made["id"]: 0})[made["id"]]["image"], png)
        version = self.service.images({made["id"]: 0})[made["id"]]["version"]
        self.assertEqual(self.service.images({made["id"]: version}), {})     # (only what changed)
        with self.assertRaises(PermissionError):
            self.service.set_image(made["id"], png, self.bob)
        with self.assertRaises(ValueError):
            self.service.set_image(made["id"], "x" * 2_000_000, self.ana)
        with self.assertRaises(ValueError):
            self.service.set_image(made["id"], "não é imagem", self.ana)
        self.service.set_image(made["id"], "", self.ana)
        self.assertEqual(self.service.images({made["id"]: 0}), {})

    def test_editing_the_form_keeps_the_lists(self):
        made = self._full()
        self.assertEqual(self._page(made).collect(), made["data"])

    def test_entry_dialogs(self):
        from qt_dnd_lists import EntryDialog
        made = self._full()
        for field in ("inventario", "magias", "recursos"):
            for known in made["data"][field]:
                dialog = EntryDialog(field, known)
                self.assertEqual({**known, **dialog.values()}, known, (field, known["nome"]))
            blank = EntryDialog(field, {"tipo": "arma"} if field == "inventario" else None)
            blank.fields["nome"].setText("Coisa")
            saved = self.service.add_entry(made["id"], field, blank.values(), self.ana)
            self.assertEqual(saved["data"][field][-1]["nome"], "Coisa")

    def test_a_locked_sheets_lists_are_played_only(self):
        made = self._full()
        self.service.set_locked(made["id"], True, self.gm)
        panel = self._page(made).lists
        self.assertFalse(any(button.isEnabled() for button in panel.edit_buttons))
        self.assertTrue(panel.cast_button.isEnabled())

    def test_damage_says_what_happened_to_the_concentration(self):
        made = self.make(classes=[{"classe": "mago", "nivel": 3}], concentracao="Voo",
                         magias=[{"nome": "Voo", "circulo": 2, "preparada": True, "concentracao": True}])
        view = self._page(made)
        view.service.rng = Dice(2)
        view.amount.setValue(3)
        view._vitals("dano")
        self.assertIn("perdeu", view.result_label.text())

    def test_a_locked_sheet_is_read_only_for_the_player(self):
        made = self.make()
        self.service.set_locked(made["id"], True, self.gm)
        window = self._window(self.ana)
        window.fichas_view._show(self.service.list(self.ana))
        self.assertFalse(window.fichas_view.save_button.isEnabled())
        self.assertTrue(window.fichas_view.damage_button.isEnabled())

    def test_motus_keeps_its_own_page(self):
        from qt_fichas import FichasView
        self.db.set_instance_name("Mesa", "motus")
        self.assertIsInstance(self._window(self.gm, "ADMIN").fichas_view, FichasView)


if __name__ == "__main__":
    unittest.main()

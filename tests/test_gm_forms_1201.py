"""11.0.20 phones stage 7b-1: the GM form rules live in app/gm_forms.py (no Qt), so the
PC dialogs (users, arsenal item, research node, economy adjust) and the phone endpoints
offer the same choices. These pin what the PC dialogs offered before the move."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from database import CREDIT_GRADES, DIVISIONS, LSHDatabase  # noqa: E402
from inventory import InventoryService  # noqa: E402
from migrations import suggested_arsenal_price  # noqa: E402
from operations import OperationService  # noqa: E402
import gm_forms  # noqa: E402

PASSWORD = "secure-password-000"
ADMIN_TEXT = "Administrator privileges are required."
CREATE_RANKS = ["AGENTE", "AGENTE ESPECIAL", "COMANDANTE", "ESPECIALISTA", "TENENTE", "CAPITÃO"]


class GmFormTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "x.sqlite3")
        self.gm = self._user("gm", role="ADMIN", clearance=5, grade="SUPERINTENDENTE")
        self.moon = self._user("moon", role="MOON", clearance=1)
        self.boss = self._user("boss", clearance=4, grade="AGENTE")
        self.l3 = self._user("ana", clearance=3, grade="ESPECIALISTA")
        self.l5_agent = self._user("high", clearance=5)

    def tearDown(self):
        self.folder.cleanup()

    def _user(self, username, role="AGENT", clearance=1, grade="RECRUTA", rank="AGENTE", division=None):
        uid = self.db.create_user(username, username.title(), PASSWORD, rank=rank, role=role,
                                  clearance=clearance, division=division, credit_grade=grade)
        return dict(self.db.get_user(uid))

    def _fresh(self, user):
        return dict(self.db.get_user(int(user["id"])))

    # --- who is a GM / a manager ----------------------------------------------
    def test_require_admin(self):
        for user in (self.gm, self.moon):
            gm_forms.require_admin(user)                  # no error
        for user in (self.boss, self.l3, self.l5_agent, None):
            with self.assertRaises(PermissionError) as caught:
                gm_forms.require_admin(user)
            self.assertEqual(str(caught.exception), ADMIN_TEXT)

    def test_can_manage_users(self):
        self.assertTrue(gm_forms.can_manage_users(self.gm))
        self.assertTrue(gm_forms.can_manage_users(self.moon))     # admin role, clearance 1
        self.assertTrue(gm_forms.can_manage_users(self.boss))
        self.assertTrue(gm_forms.can_manage_users(self.l5_agent))
        self.assertFalse(gm_forms.can_manage_users(self.l3))
        self.assertFalse(gm_forms.can_manage_users(None))

    # --- credit grades --------------------------------------------------------
    def test_grades_admin_gets_all(self):
        self.assertEqual(gm_forms.grades_you_can_give(self.gm), list(CREDIT_GRADES))
        self.assertEqual(gm_forms.grades_you_can_give(self.moon, keep="RECRUTA"), list(CREDIT_GRADES))

    def test_grades_manager_up_to_own_for_each_grade(self):
        for index, grade in enumerate(CREDIT_GRADES):
            user = dict(self.boss, credit_grade=grade)
            self.assertEqual(gm_forms.grades_you_can_give(user), list(CREDIT_GRADES[:index + 1]), grade)
        # unknown / missing grade: RECRUTA only (as the PC)
        self.assertEqual(gm_forms.grades_you_can_give(dict(self.boss, credit_grade="???")), ["RECRUTA"])
        self.assertEqual(gm_forms.grades_you_can_give(dict(self.boss, credit_grade=None)), ["RECRUTA"])
        no_grade = {key: value for key, value in self.boss.items() if key != "credit_grade"}
        self.assertEqual(gm_forms.grades_you_can_give(no_grade), ["RECRUTA"])
        self.assertEqual(gm_forms.grades_you_can_give(dict(self.boss, credit_grade="agente")),
                         ["RECRUTA", "AGENTE"])

    def test_grades_keep(self):
        boss = self.boss                                   # AGENTE
        self.assertEqual(gm_forms.grades_you_can_give(boss, keep="ESPECIALISTA"),
                         ["RECRUTA", "AGENTE", "ESPECIALISTA"])
        self.assertEqual(gm_forms.grades_you_can_give(boss, keep="RECRUTA"), ["RECRUTA", "AGENTE"])
        self.assertEqual(gm_forms.grades_you_can_give(boss, keep="NOPE"), ["RECRUTA", "AGENTE"])
        self.assertEqual(gm_forms.grades_you_can_give(boss, keep=None), ["RECRUTA", "AGENTE"])

    # --- user form ------------------------------------------------------------
    def test_user_form_admin_create(self):
        form = gm_forms.user_form(self.gm)
        self.assertEqual(form["ranks"], CREATE_RANKS)
        self.assertEqual(form["grades"], list(CREDIT_GRADES))
        self.assertEqual(form["divisions"], ["", *DIVISIONS])
        self.assertEqual((form["clearance_min"], form["clearance_max"]), (1, 5))
        self.assertEqual(form["roles"], ["AGENT", "ADMIN", "MOON"])
        self.assertEqual(form["defaults"], {
            "username": "", "display_name": "", "rank": "AGENTE", "credit_grade": "RECRUTA",
            "division": "", "clearance": 1, "role": "AGENT",
        })
        self.assertNotIn("password", str(form).lower())
        self.assertEqual(gm_forms.user_form(self.moon)["clearance_max"], 5)   # admin role, not clearance

    def test_user_form_manager_create(self):
        form = gm_forms.user_form(self.boss)
        self.assertEqual(form["ranks"], CREATE_RANKS)
        self.assertEqual(form["grades"], ["RECRUTA", "AGENTE"])
        self.assertEqual(form["clearance_max"], 4)
        self.assertEqual(form["roles"], ["AGENT"])
        self.assertEqual(gm_forms.user_form(self.l5_agent)["clearance_max"], 5)

    def test_user_form_edit(self):
        target = self._user("zed", clearance=3, grade="ESPECIALISTA", rank="TENENTE", division="PESQUISA")
        form = gm_forms.user_form(self.boss, target)
        self.assertEqual(form["ranks"], CREATE_RANKS)
        self.assertEqual(form["grades"], ["RECRUTA", "AGENTE", "ESPECIALISTA"])   # kept
        self.assertEqual(form["defaults"], {
            "display_name": "Zed", "rank": "TENENTE", "credit_grade": "ESPECIALISTA",
            "division": "PESQUISA", "clearance": 3, "role": "AGENT",
        })
        # what the PC's combos/spinbox showed for values outside the lists: the first
        # choice / the clamped clearance
        odd = dict(target, rank="RECRUTA", division=None, clearance=5, role="ADMIN")
        self.assertEqual(gm_forms.user_form(self.boss, odd)["defaults"], {
            "display_name": "Zed", "rank": "AGENTE", "credit_grade": "ESPECIALISTA",
            "division": "", "clearance": 4, "role": "AGENT",
        })
        admin_edit = gm_forms.user_form(self.gm, dict(target, role="MOON"))
        self.assertEqual(admin_edit["defaults"]["role"], "MOON")

    def test_user_form_refuses_non_managers(self):
        with self.assertRaises(PermissionError) as caught:
            gm_forms.user_form(self.l3)
        self.assertEqual(str(caught.exception),
                         "User management requires administrator privileges or clearance level 4 or higher.")

    # --- the db keeps its own limits (Review Focus 3) -----------------------------
    def _refused(self, message, call):
        with self.assertRaises(PermissionError) as caught:
            call()
        self.assertEqual(str(caught.exception), message)

    def test_last_admin_cannot_lose_the_role(self):
        for other in (self.moon,):
            self.db.deactivate_user(int(other["id"]), int(self.gm["id"]))
        gm = self._fresh(self.gm)
        self._refused("The last active administrator role cannot be removed.",
                      lambda: self.db.update_user(int(gm["id"]), gm["display_name"], gm["rank"],
                                                  gm["credit_grade"], None, 5, int(gm["id"]), role="AGENT"))
        self.assertEqual(self._fresh(self.gm)["role"], "ADMIN")
        self._refused("You cannot disable your own account.",
                      lambda: self.db.deactivate_user(int(gm["id"]), int(gm["id"])))
        self.assertEqual(int(self._fresh(self.gm)["active"]), 1)

    def test_manager_limits(self):
        boss, target = int(self.boss["id"]), self._user("zed", clearance=2, grade="RECRUTA")
        tid = int(target["id"])
        self._refused("Only an administrator may manage administrator accounts.",
                      lambda: self.db.update_user(int(self.moon["id"]), "Moon", "AGENTE", "RECRUTA",
                                                  None, 1, boss))
        self._refused("Only an administrator may manage administrator accounts.",
                      lambda: self.db.deactivate_user(int(self.moon["id"]), boss))
        self._refused("You may only manage AGENT accounts up to your own clearance level.",
                      lambda: self.db.update_user(tid, "Zed", "AGENTE", "RECRUTA", None, 5, boss))
        self._refused("You may only manage AGENT accounts up to your own clearance level.",
                      lambda: self.db.update_user(tid, "Zed", "AGENTE", "RECRUTA", None, 2, boss,
                                                  role="ADMIN"))
        self._refused("You may give credit grades only up to your own (AGENTE).",
                      lambda: self.db.update_user(tid, "Zed", "AGENTE", "ESPECIALISTA", None, 2, boss))
        self._refused("You may manage users only up to your own clearance level.",
                      lambda: self.db.update_user(int(self.l5_agent["id"]), "High", "AGENTE", "RECRUTA",
                                                  None, 4, boss))
        self._refused("Clearance-level account creators may only create AGENT accounts "
                      "at or below their own clearance.",
                      lambda: self.db.create_user("new1", "New", PASSWORD, "AGENTE", None, 5, "AGENT", boss))
        self._refused("You may give credit grades only up to your own (AGENTE).",
                      lambda: self.db.create_user("new2", "New", PASSWORD, "AGENTE", None, 2, "AGENT", boss,
                                                  "ESPECIALISTA"))
        after = self._fresh(target)
        self.assertEqual((after["clearance"], after["credit_grade"], after["role"]), (2, "RECRUTA", "AGENT"))
        self.assertEqual(self._fresh(self.moon)["role"], "MOON")
        self.assertEqual(int(self._fresh(self.moon)["active"]), 1)
        self.assertEqual(int(self._fresh(self.l5_agent)["clearance"]), 5)
        usernames = [str(row["username"]) for row in self.db.list_users()]
        self.assertNotIn("new1", usernames)
        self.assertNotIn("new2", usernames)

    # --- arsenal item form ------------------------------------------------------
    def test_arsenal_item_form_choices(self):
        ops = OperationService(self.db)
        inventory = InventoryService(self.db)
        gm = int(self.gm["id"])
        inventory.save_item_type(gm, "Zz retired", "APETRECHO", active=False)
        inventory.save_item_type(gm, "Aa " + "x" * 120, "APETRECHO", description="long name")
        catalog = inventory.item_types(gm, include_inactive=False)
        self.assertIn("Zz retired", str(inventory.item_types(gm)))           # (it exists, retired)
        self.assertGreater(len(catalog), 1)
        form = gm_forms.arsenal_item_form(ops)
        self.assertEqual(form["categories"], [{"key": key, "label": key}
                                              for key in ("UTILIDADES", "COMBATE", "CONTROLE")])
        self.assertEqual(form["branches"], [{"tier": 1, "label": "RAMIFICAÇÃO I"},
                                            {"tier": 2, "label": "RAMIFICAÇÃO II"},
                                            {"tier": 3, "label": "RAMIFICAÇÃO III"},
                                            {"tier": 4, "label": "RAMIFICAÇÃO IV"},
                                            {"tier": 5, "label": "RAMIFICAÇÃO V"}])
        self.assertEqual(form["icons"][0], {"key": "", "label": "Auto (from name)"})
        self.assertEqual(form["icons"][-1], {"key": "kit", "label": "Kit / box"})
        self.assertEqual(len(form["icons"]), 14)
        self.assertEqual(form["becomes"][0],
                         {"id": None, "label": "— an APETRECHO made for it (no attack / bonus) —"})
        expected = [{"id": item["id"], "label": f"{item['name']}  ·  {item['text']}"[:90]} for item in catalog]
        self.assertEqual(form["becomes"][1:], expected)
        self.assertNotIn("Zz retired", str(form["becomes"]))
        self.assertTrue(any(len(entry["label"]) == 90 for entry in form["becomes"]))
        # the PC passes the catalog it loaded: the same list, no db read
        self.assertEqual(gm_forms.arsenal_item_form(ops, catalog)["becomes"], form["becomes"])
        self.assertEqual(gm_forms.arsenal_item_form(ops, [])["becomes"], form["becomes"][:1])
        self.assertEqual(form["durability"], {"min": 0, "max": 99, "zero": "forever", "suffix": " operation(s)"})
        self.assertEqual(form["uses"], {"min": 0, "max": 99, "zero": "no limit", "suffix": " use(s)"})
        self.assertEqual(form["cost_range"], [0, 1000000000])
        self.assertEqual(form["defaults"], {
            "name": "", "description": "", "category": "UTILIDADES", "tier": 1, "active": True,
            "durability_ops": 0, "uses": 0, "item_type_id": None, "icon": "",
            "resource_cost": 2, "data_cost": 1,
        })

    def test_suggested_price_is_the_pc_formula(self):
        for tier in range(0, 7):
            for ops in range(0, 100):
                self.assertEqual(gm_forms.suggested_price(tier, ops), suggested_arsenal_price(tier, ops))
        self.assertEqual(gm_forms.suggested_price(1, 0), (2, 1))
        self.assertEqual(gm_forms.suggested_price(3, 1), (2, 0))
        self.assertEqual(gm_forms.suggested_price(5, 7), (7, 0))

    # --- research node form ---------------------------------------------------------
    def test_research_node_form(self):
        form = gm_forms.research_node_form()
        self.assertEqual(form["cost_range"], [0, 50])
        self.assertEqual(form["cost_suffix"], " DATA")
        self.assertEqual(form["attr_costs"], [
            {"key": "", "label": "none (DATA only)"},
            {"key": "vigor", "label": "+ 1 VIGOR from the main ficha"},
            {"key": "tecnica", "label": "+ 1 TÉCNICA from the main ficha"},
            {"key": "mente", "label": "+ 1 MENTE from the main ficha"},
            {"key": "nucleo", "label": "+ 1 NÚCLEO from the main ficha"},
        ])

    # --- economy adjust ------------------------------------------------------------
    def test_economy_checks(self):
        self.assertEqual(gm_forms.ECONOMY_CURRENCIES, ("RESOURCES", "DATA"))
        self.assertEqual(gm_forms.ECONOMY_RANGE, (-1000000, 1000000))
        self.assertEqual(gm_forms.check_economy_adjust("RESOURCES", 5), ("RESOURCES", 5))
        self.assertEqual(gm_forms.check_economy_adjust("data", "-1000000"), ("DATA", -1000000))
        self.assertEqual(gm_forms.check_economy_adjust("DATA", 1000000), ("DATA", 1000000))
        for currency in ("GOLD", "", None):
            with self.assertRaises(ValueError) as caught:
                gm_forms.check_economy_adjust(currency, 5)
            self.assertEqual(str(caught.exception), "Currency must be RESOURCES or DATA.")
        for amount in (1000001, -1000001, "x", None, True, 2.5, "1.5"):
            with self.assertRaises(ValueError) as caught:
                gm_forms.check_economy_adjust("DATA", amount)
            self.assertEqual(str(caught.exception), "Enter a whole amount from -1,000,000 to 1,000,000.")

    # --- the PC reads them -----------------------------------------------------------
    def test_qt_app_uses_the_logic(self):
        try:
            import qt_app
        except Exception as exc:  # pragma: no cover - Qt not available
            self.skipTest(f"Qt unavailable: {exc}")
        self.assertIs(qt_app.gm_forms, gm_forms)
        source = (ROOT / "app" / "qt_app.py").read_text(encoding="utf-8")
        for stale in ('["AGENT", "ADMIN", "MOON"] if', '"none (DATA only)"', '["RESOURCES", "DATA"], 0',
                      "-1000000, 1000000", '"AGENTE ESPECIAL", "COMANDANTE"', "suggested_arsenal_price("):
            self.assertNotIn(stale, source, stale)


if __name__ == "__main__":
    unittest.main()

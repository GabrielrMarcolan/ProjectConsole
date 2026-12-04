"""12.x phones stage 4: why an arsenal item is locked / over budget lives in
the logic layer (``OperationService.arsenal_offer``), so the phone service and
the PC RESOURCES page show the same thing. These pin the texts the PC page
showed before the rule moved."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from database import LSHDatabase  # noqa: E402
from operations import OperationService  # noqa: E402

TIER_GRADES = {1: "RECRUTA", 2: "AGENTE", 3: "AGENTE ESPECIAL", 4: "AGENTE CHEFE", 5: "ESPECIALISTA"}


class ArsenalOfferTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "offer.sqlite3")
        db = self.db
        self.gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5,
                                 credit_grade="RECRUTA")
        self.kai = db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE", credit_grade="RECRUTA")
        self.ops = OperationService(db)
        self.ops.adjust_economy(self.kai, "RESOURCES", 5, "Grant", self.gm)
        self.ops.adjust_economy(self.kai, "DATA", 2, "Grant", self.gm)
        # name, description, tier, required_grade, active, R, D, max_per_user
        self.kit = self.ops.save_arsenal_item("Kit", "", 1, "", True, 1, 0, 5, self.gm)
        self.flare = self.ops.save_arsenal_item("Flare", "", 1, "", True, 10, 0, 5, self.gm)
        self.chip = self.ops.save_arsenal_item("Chip", "", 1, "", True, 0, 3, 5, self.gm)
        self.jammer = self.ops.save_arsenal_item("Jammer", "", 2, "", True, 50, 0, 5, self.gm)
        self.old = self.ops.save_arsenal_item("Old Rifle", "", 2, "", False, 50, 0, 5, self.gm)
        self.ops.set_arsenal_grade_tier_limit("RECRUTA", 1, 2, self.gm)
        self.ops.set_arsenal_grade_tier_limit("RECRUTA", 2, 0, self.gm)

    def tearDown(self):
        self.folder.cleanup()

    def by_id(self, offer):
        return {int(item["id"]): item for item in offer["items"]}

    def test_the_offer_carries_the_grade_balances_and_tier_grades(self):
        offer = self.ops.arsenal_offer(self.kai)
        self.assertEqual(offer["grade"], "RECRUTA")
        self.assertEqual((offer["resources"], offer["data"]), (5, 2))
        self.assertEqual(offer["tier_grades"], TIER_GRADES)
        kit = self.by_id(offer)[self.kit]
        self.assertEqual(kit["name"], "Kit")                       # the item's own fields stay
        self.assertEqual(kit["required_grade"], "RECRUTA")
        self.assertEqual(kit["locked"], "")
        self.assertFalse(kit["over_budget"])
        self.assertEqual((kit["tier_used"], kit["tier_cap"]), (0, 2))

    def test_a_recruta_needs_grade_agente_for_a_tier_two_item(self):
        jammer = self.by_id(self.ops.arsenal_offer(self.kai))[self.jammer]
        self.assertEqual(jammer["required_grade"], "AGENTE")
        # (RECRUTA also can't hold tier II: the grade reason comes first, as on the PC)
        self.assertEqual(jammer["locked"], "NEEDS GRADE AGENTE")
        self.assertFalse(jammer["over_budget"])                    # locked: no "MORE THAN YOU HAVE"
        self.assertEqual((jammer["tier_used"], jammer["tier_cap"]), (0, 0))

    def test_a_full_tier_gives_the_tier_limit_text(self):
        self.ops.acquire_arsenal_item(self.kai, self.kit)
        self.ops.acquire_arsenal_item(self.kai, self.kit)          # the cart counts: 2/2
        offer = self.by_id(self.ops.arsenal_offer(self.kai))
        self.assertEqual(offer[self.kit]["locked"], "RAMIFICAÇÃO I FULL (2/2 FOR RECRUTA)")
        self.assertEqual(offer[self.chip]["locked"], "RAMIFICAÇÃO I FULL (2/2 FOR RECRUTA)")
        self.assertEqual((offer[self.kit]["tier_used"], offer[self.kit]["tier_cap"]), (2, 2))
        self.assertFalse(offer[self.flare]["over_budget"])        # locked: no "MORE THAN YOU HAVE"

    def test_a_tier_the_grade_cannot_hold(self):
        self.ops.set_arsenal_grade_tier_limit("RECRUTA", 1, 0, self.gm)
        kit = self.by_id(self.ops.arsenal_offer(self.kai))[self.kit]
        self.assertEqual(kit["locked"], "RECRUTA CAN'T HOLD RAMIFICAÇÃO I ITEMS")

    def test_no_tier_limit_means_no_tier_numbers(self):
        self.ops.set_arsenal_grade_tier_limit("RECRUTA", 1, None, self.gm)
        kit = self.by_id(self.ops.arsenal_offer(self.kai))[self.kit]
        self.assertEqual(kit["locked"], "")
        self.assertIsNone(kit["tier_cap"])
        self.assertIsNone(kit["tier_used"])

    def test_more_than_you_have_is_over_budget_not_locked(self):
        offer = self.by_id(self.ops.arsenal_offer(self.kai))
        self.assertTrue(offer[self.flare]["over_budget"])          # R 10 > 5
        self.assertEqual(offer[self.flare]["locked"], "")
        self.assertTrue(offer[self.chip]["over_budget"])           # D 3 > 2
        self.assertEqual(offer[self.chip]["locked"], "")
        self.assertFalse(offer[self.kit]["over_budget"])           # R 1 <= 5
        self.ops.adjust_economy(self.kai, "RESOURCES", 5, "Grant", self.gm)
        flare = self.by_id(self.ops.arsenal_offer(self.kai))[self.flare]
        self.assertFalse(flare["over_budget"])                     # exactly the balance is enough

    def test_an_admin_sees_nothing_locked_or_over_budget(self):
        offer = self.ops.arsenal_offer(self.gm, include_inactive=True)
        self.assertEqual(offer["grade"], "RECRUTA")
        for item in offer["items"]:
            self.assertEqual(item["locked"], "", item["name"])
            self.assertFalse(item["over_budget"], item["name"])
            self.assertIsNone(item["tier_cap"], item["name"])      # the PC hides YOU HAVE x/y for the GM
            self.assertIsNone(item["tier_used"], item["name"])
        self.assertEqual(self.by_id(offer)[self.jammer]["required_grade"], "AGENTE")

    def test_the_admin_check_reads_the_role_from_the_database(self):
        with self.db.connect() as con:
            con.execute("UPDATE users SET role='AGENT' WHERE id=?", (self.gm,))
        jammer = self.by_id(self.ops.arsenal_offer(self.gm))[self.jammer]
        self.assertEqual(jammer["locked"], "NEEDS GRADE AGENTE")

    def test_inactive_items_only_when_asked(self):
        self.assertNotIn(self.old, self.by_id(self.ops.arsenal_offer(self.kai)))
        old = self.by_id(self.ops.arsenal_offer(self.kai, include_inactive=True))[self.old]
        self.assertFalse(old["active"])
        self.assertEqual(old["locked"], "")                        # inactive: never locked (as on the PC)
        self.assertTrue(old["over_budget"])                        # but still "MORE THAN YOU HAVE"

    def test_an_unknown_operator_is_refused(self):
        with self.assertRaises(ValueError):
            self.ops.arsenal_offer(9999)


class _Auth:
    status = "DATABASE ONLINE"

    def __init__(self, db, user):
        self._db, self._user, self.requests = db, user, []

    def run_background(self, operation, success, failure):
        self.requests.append((operation, success, failure))     # (run by the test, not a thread)
        return False

    def logout(self):
        pass


class ResourcesPageUsesTheOfferTests(unittest.TestCase):
    """The PC RESOURCES page loads ``arsenal_offer`` and shows the same texts."""

    def test_the_page_shows_the_logic_reasons(self):
        from PySide6.QtWidgets import QApplication, QLabel, QPushButton
        QApplication.instance() or QApplication([])
        from qt_app import MainWindow
        shop = ArsenalOfferTests("test_an_unknown_operator_is_refused")
        shop.setUp()
        self.addCleanup(shop.tearDown)
        with shop.db.connect() as con:
            user = dict(con.execute("SELECT * FROM users WHERE id=?", (shop.kai,)).fetchone())
        auth = _Auth(shop.db, user)
        window = MainWindow(auth)
        try:
            auth.requests.clear()
            window.refresh_resources()
            operation, success, _failure = next(
                request for request in auth.requests if "refresh_resources" in request[0].__qualname__)
            success(operation())
            rows = {}
            for index in range(window.arsenal_list.count()):
                widget = window.arsenal_list.itemWidget(window.arsenal_list.item(index))
                text = " ".join(label.text() for label in widget.findChildren(QLabel))
                add = next(b for b in widget.findChildren(QPushButton) if b.text() == "ADD")
                title = window.arsenal_list.item(index).text().split("·")[-1].strip()    # (after "★ NEW ·")
                if title in ("Kit", "Flare", "Chip", "Jammer", "Old Rifle"):          # (not the seeded arsenal)
                    rows[title] = (text, add)
            self.assertEqual(set(rows), {"Kit", "Flare", "Chip", "Jammer"})          # no inactive for a player
            self.assertIn("GRADE AGENTE", rows["Jammer"][0])
            self.assertIn("LOCKED: NEEDS GRADE AGENTE", rows["Jammer"][0])
            self.assertFalse(rows["Jammer"][1].isEnabled())
            self.assertIn("YOU HAVE 0/2 OF TIER I", rows["Kit"][0])
            self.assertIn("MORE THAN YOU HAVE", rows["Flare"][0])
            self.assertNotIn("LOCKED", rows["Flare"][0])
            self.assertTrue(rows["Flare"][1].isEnabled())
            self.assertNotIn("MORE THAN YOU HAVE", rows["Kit"][0])
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main()

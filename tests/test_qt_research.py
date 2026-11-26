"""The RESEARCH page drawn as a skill tree (app/qt_research.py + the page)."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from app.database import LSHDatabase
from app.research import ResearchService
from qt_app import MainWindow, THEMES
from qt_research import (
    ResearchHud, ResearchTreeCanvas, ResearchTreeTabs, node_kind, research_rank, tree_progress,
)


class _Auth:
    _db = object()
    _user = {"id": 1, "role": "AGENTE", "clearance": 2, "display_name": "Raiva"}
    status = "DATABASE ONLINE"
    busy = False
    sessionActive = True

    def __init__(self):
        self.requests = []

    def run_background(self, operation, success, failure):
        self.requests.append((operation, success, failure))
        return False

    def logout(self):
        pass


class _Lab:
    """A real research state: Raiva (id 2) has done the bio root and one
    branch, runs nothing, and holds 7 DATA."""

    def __init__(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "lab.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.me = self.db.create_user("raiva", "Raiva", "secure-password-456", rank="AGENTE")
        self.research = ResearchService(self.db)
        with self.db.connect() as con:
            con.execute("INSERT INTO user_economy(user_id,data_balance,resources_balance,updated_at) "
                        "VALUES(?,?,?,?)", (self.me, 7, 0, "2026-01-01T00:00:00+00:00"))
        self.research.grant_research(self.me, "bio_cadeira", self.gm)

    def state(self):
        return self.research.research_state(self.me)

    def legacy_active(self, key, ops_left=1):
        """A project started before 10.13 (research is instant now, but an
        old row may still say ACTIVE until migration 29 runs): paid, running."""
        with self.db.connect() as con:
            cost = int(con.execute("SELECT data_cost FROM research_nodes WHERE node_key=?", (key,)).fetchone()[0])
            con.execute("UPDATE user_economy SET data_balance=data_balance-? WHERE user_id=?", (cost, self.me))
            con.execute("INSERT INTO user_research(user_id,node_key,status,ops_left,data_spent,started_at) "
                        "VALUES(?,?,'ACTIVE',?,?,?)", (self.me, key, ops_left, cost, "2026-01-01T00:00:00+00:00"))

    def close(self):
        self.folder.cleanup()


class ResearchRulesTests(unittest.TestCase):
    def test_node_kinds_follow_status_and_reason(self):
        self.assertEqual(node_kind({"status": "DONE"}), "DONE")
        self.assertEqual(node_kind({"status": "ACTIVE"}), "ACTIVE")
        self.assertEqual(node_kind({"status": "LOCKED", "reason": "NEEDS X"}), "LOCKED")
        self.assertEqual(node_kind({"status": "OPEN", "reason": None}), "READY")
        self.assertEqual(node_kind({"status": "OPEN", "reason": "NEEDS 3 DATA (you have 1)"}), "NEEDS_DATA")
        self.assertEqual(node_kind({"status": "OPEN", "reason": "LAB BUSY (one project at a time)"}), "BUSY")
        self.assertEqual(node_kind({"status": "OPEN", "attr_cost": "vigor",
                                    "reason": "NEEDS 1 VIGOR (your main ficha Kai has 0)"}), "NEEDS_ATTR")
        self.assertEqual(node_kind({"status": "OPEN", "reason": "NEEDS 1 VIGOR (your main ficha Kai has 0)"}),
                         "LOCKED")

    def test_rank_titles_and_the_next_step(self):
        self.assertEqual(research_rank(0, 75), ("TRAINEE", "LAB ASSISTANT", 1))
        self.assertEqual(research_rank(1, 75), ("LAB ASSISTANT", "RESEARCHER", 7))
        self.assertEqual(research_rank(19, 75)[0], "SENIOR RESEARCHER")
        self.assertEqual(research_rank(75, 75), ("MASTERMIND", None, 0))
        self.assertEqual(research_rank(0, 0)[0], "TRAINEE")          # nothing loaded yet


class ResearchCanvasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.lab = _Lab()
        self.canvas = ResearchTreeCanvas()
        self.canvas.resize(920, 580)
        self.canvas.set_theme(THEMES["Classic Green"])
        self.canvas.set_tree("bio")
        self.canvas.set_nodes(self.lab.state()["nodes"])

    def tearDown(self):
        self.canvas.close()
        self.lab.close()

    def test_a_tree_is_laid_out_left_to_right_inside_the_widget(self):
        self.assertTrue(self.canvas.card_rect("bio").isValid())
        cards = self.canvas._cards
        self.assertEqual(len(cards), 15)
        for key, card in cards.items():
            rect = card.rect()
            self.assertTrue(rect.left() >= 0 and rect.right() <= 920 and rect.top() >= 0 and rect.bottom() <= 580,
                            key)
        self.assertLess(self.canvas.card_rect("bio").left(), self.canvas.card_rect("bio_cadeira").left())
        self.assertLess(self.canvas.card_rect("bio_cadeira").left(), self.canvas.card_rect("bio_estrutural").left())
        self.assertEqual(sum(1 for card in cards.values() if card.capstone), 8)
        rects = [card.rect() for card in cards.values()]
        self.assertFalse(any(a.intersects(b) for i, a in enumerate(rects) for b in rects[i + 1:]))   # no overlap

    def test_click_selects_double_click_activates_and_arrows_walk_the_tree(self):
        self.canvas.show()
        picked, started = [], []
        self.canvas.nodeSelected.connect(picked.append)
        self.canvas.nodeActivated.connect(started.append)
        target = self.canvas.card_rect("bio_estrutural").center().toPoint()
        QTest.mouseClick(self.canvas, Qt.MouseButton.LeftButton, pos=target)
        self.assertEqual(self.canvas.selected_key(), "bio_estrutural")
        self.assertEqual(picked[-1], "bio_estrutural")
        QTest.mouseDClick(self.canvas, Qt.MouseButton.LeftButton, pos=target)
        self.assertEqual(started, ["bio_estrutural"])
        QTest.keyClick(self.canvas, Qt.Key.Key_Left)
        self.assertEqual(self.canvas.selected_key(), "bio_cadeira")
        QTest.keyClick(self.canvas, Qt.Key.Key_Left)
        self.assertEqual(self.canvas.selected_key(), "bio")
        QTest.keyClick(self.canvas, Qt.Key.Key_Right)
        self.assertIn(self.canvas.selected_key(), ("bio_cadeira", "bio_estabilizacao"))
        QTest.keyClick(self.canvas, Qt.Key.Key_Return)
        self.assertEqual(len(started), 2)

    def test_what_just_finished_bursts_only_for_the_same_agent(self):
        self.lab.legacy_active("bio_estrutural")
        before = self.lab.state()["nodes"]
        self.canvas.set_nodes(before)
        self.lab.research.grant_research(self.lab.me, "bio_estrutural", self.lab.gm)
        after = self.lab.state()["nodes"]
        self.canvas.set_nodes(after, celebrate=True)
        self.assertIn("bio_estrutural", self.canvas._bursts)                  # it finished: burst
        self.assertTrue(self.canvas._bursts["bio_muscular"][1])               # what it opened: sparkle
        self.canvas.set_nodes(after, celebrate=False)                         # another agent's tree
        self.assertEqual(self.canvas._bursts, {})

    def test_every_tree_and_state_draws(self):
        lab = self.lab
        lab.legacy_active("bio_estrutural")
        nodes = lab.state()["nodes"]
        kinds = {node_kind(node) for node in nodes}
        self.assertTrue({"DONE", "ACTIVE", "BUSY", "LOCKED"} <= kinds)
        image = QImage(920, 580, QImage.Format.Format_ARGB32)
        for theme in ("Classic Green", "Amber Terminal", "Monochrome"):
            self.canvas.set_theme(THEMES[theme])
            for tree in ("bio", "pod", "bsh", "neu", "cel"):
                self.canvas.set_tree(tree)
                self.canvas.set_nodes(nodes)
                self.canvas.render(image)
        self.canvas.set_nodes([])                      # nothing loaded: a message, no crash
        self.canvas.render(image)

    def test_the_animation_runs_only_while_shown(self):
        self.canvas.show()
        QApplication.processEvents()
        self.assertTrue(self.canvas.is_animating())    # a ready node pulses
        self.lab.legacy_active("bio_estrutural")
        self.canvas.set_nodes(self.lab.state()["nodes"])
        self.canvas.set_tree("cel")                    # lab busy: nothing ready there, nothing moves
        self.assertFalse(self.canvas.is_animating())
        self.canvas.set_tree("bio")                    # the lab ring turns
        self.assertTrue(self.canvas.is_animating())
        self.canvas.hide()
        self.assertFalse(self.canvas.is_animating())


class ResearchTabsAndHudTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_tabs_show_progress_and_switch_trees(self):
        lab = _Lab()
        try:
            nodes = lab.state()["nodes"]
            self.assertEqual(tree_progress(nodes, "bio"), (2, 15, 3))      # root + 1 branch; 3 ready
            self.assertEqual(tree_progress(nodes, "pod"), (0, 15, 1))      # its root is ready
            tabs = ResearchTreeTabs()
            tabs.resize(1000, 70)
            tabs.set_nodes(nodes)
            tabs.set_current("bio")
            tabs.show()
            chosen = []
            tabs.treeChosen.connect(chosen.append)
            QTest.mouseClick(tabs, Qt.MouseButton.LeftButton, pos=tabs.tab_rect("neu").center().toPoint())
            self.assertEqual(chosen, ["neu"])
            tabs.grab()                                                     # draws
            tabs.close()
        finally:
            lab.close()

    def test_hud_says_data_lab_and_rank(self):
        lab = _Lab()
        try:
            lab.legacy_active("bio_estrutural")
            hud = ResearchHud()
            hud.resize(900, 66)
            hud.set_state(lab.state())
            text = hud.text()
            self.assertIn("DATA: 4", text)
            self.assertIn("Aprimoramento Estrutural // 1 OPERATION(S) LEFT", text)
            self.assertIn("LAB ASSISTANT // 2/75 RESEARCHED", text)     # 10.23: 5 x 15 again
            hud.grab()
            hud.close()
        finally:
            lab.close()


class ResearchPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.lab = _Lab()
        auth = _Auth()
        auth._user = {"id": self.lab.me, "role": "AGENTE", "clearance": 2, "display_name": "Raiva"}
        self.window = MainWindow(auth)

    def tearDown(self):
        self.window.close()
        self.lab.close()

    def show(self, state=None, target=None):
        self.window._show_research((state or self.lab.state(), []), target or self.lab.me)

    def test_ready_node_can_be_started_from_the_button_or_a_double_click(self):
        self.window._research_tree_key = "bio"
        self.show()
        self.window.research_canvas.select("bio_estrutural")
        self.window._show_research_detail()
        self.assertTrue(self.window.research_start.isEnabled())
        self.assertEqual(self.window.research_start.text(), "UNLOCK NOW  ·  3 DATA")
        self.assertIn("Instant", self.window.research_requirements.text())
        self.assertIn("UNLOCKS", self.window.research_unlocks_title.text())
        self.assertIn("Fortalecimento Muscular", self.window.research_unlocks.text())
        with patch("qt_app.QMessageBox.question", return_value=QMessageBox.StandardButton.No) as ask:
            self.window._research_node_activated("bio_estrutural")
        ask.assert_called_once()                                           # asked before spending DATA
        with patch("qt_app.QMessageBox.question") as ask:
            self.window._research_node_activated("bio_muscular")           # locked: nothing asked
        ask.assert_not_called()
        self.assertEqual(self.window.research_start.text(), "LOCKED")

    def test_a_part_automatic_perk_says_what_to_ask_for(self):
        """10.15 / 10.16: how each perk is used in battle is on the RESEARCH page."""
        cases = (("neu", "neu_multidirecional", "AUTOMATIC + PICK THE ENEMY IN ✨ USAR PERK, 1x PER BATTLE"),
                 ("bsh", "bsh_adaptacao", "AUTOMATIC + ✨ USAR PERK: THE GM APPROVES, +3 ON YOUR NEXT ROLL"),
                 ("bsh", "bsh_supressao", "PICK THE ENEMY IN ✨ USAR PERK, 1x PER BATTLE: THE APP APPLIES IT"),
                 ("bsh", "bsh_resistencia", "PICK IT IN THE REACT! BOX"),
                 ("bio", "bio_osseo", "YOUR 🦴 BUTTON IN BATTLE"),
                 ("cel", "cel_continua", "SWITCH IT ON / OFF"),
                 ("bio", "bio_otimizacao", "AUTOMATIC"))
        for tree, key, expected in cases:
            self.window._research_tree_key = tree
            self.show()
            self.window.research_canvas.select(key)
            self.window._show_research_detail()
            meta = self.window.research_meta.text()
            self.assertIn(expected, meta, key)
            if key == "bio_otimizacao":
                self.assertNotIn("USAR PERK", meta)

    def test_requirements_explain_why_not_and_escape_gm_text(self):
        state = self.lab.state()
        for node in state["nodes"]:
            if node["node_key"] == "bio_cadeira":
                node["name"] = "<b>Cadeira</b>"                            # a GM-edited name
        self.window._research_tree_key = "bio"
        self.show(state)
        self.window.research_canvas.select("bio_muscular")
        self.window._show_research_detail()
        self.assertFalse(self.window.research_start.isEnabled())
        self.assertIn("Research Aprimoramento Estrutural first", self.window.research_status.text())
        self.window.research_canvas.select("bio_estrutural")
        self.window._show_research_detail()
        self.assertIn("&lt;b&gt;Cadeira&lt;/b&gt; researched", self.window.research_requirements.text())
        self.window.research_canvas.select("bio_cadeira")
        self.window._show_research_detail()
        self.assertEqual(self.window.research_name.text(), "<b>Cadeira</b>")
        self.assertEqual(self.window.research_name.textFormat(), Qt.TextFormat.PlainText)   # shown as typed

    def test_a_new_notification_refreshes_the_open_research_page(self):
        # A research finishing when the GM closes the operation sends a
        # notification: the open tree used to keep showing it running.
        calls = []
        self.window._run = lambda operation, success, label, **_k: calls.append(label)
        for page, expected in ((11, True), (0, False)):
            self.window.nav.setCurrentRow(page)
            self.window._activity = {"latest_message_id": 0, "latest_notification_id": 3,
                                     "unread_notifications": 0}
            calls.clear()
            self.window._activity_changed({"latest_message_id": 0, "latest_notification_id": 4,
                                           "unread_notifications": 1})
            self.assertEqual("LOADING RESEARCH" in calls, expected, page)

    def test_the_gm_looking_at_an_agent_cant_start_for_them(self):
        auth = _Auth()
        auth._user = {"id": self.lab.gm, "role": "ADMIN", "clearance": 5, "display_name": "GM"}
        window = MainWindow(auth)
        try:
            window._research_view_user = self.lab.me
            window._research_tree_key = "bio"
            window._show_research((self.lab.state(), [{"id": self.lab.me, "display_name": "Raiva"}]),
                                  self.lab.me)
            window.research_canvas.select("bio_estrutural")
            window._show_research_detail()
            self.assertFalse(window.research_start.isEnabled())
            self.assertEqual(window.research_status.text(), "READY for this agent.")
        finally:
            window.close()

    def test_opens_on_the_running_projects_tree_and_tabs_switch(self):
        self.lab.research.start_research(self.lab.me, "pod")                # instant: done
        self.lab.legacy_active("pod_compreensao")                          # from before 10.13
        self.show()
        self.assertEqual(self.window._research_tree_key, "pod")
        self.assertEqual(self.window.research_canvas.selected_key(), "pod_compreensao")
        self.assertEqual(self.window.research_start.text(), "IN THE LAB")
        self.window._research_tree_chosen("cel")
        self.assertEqual(self.window.research_canvas.tree(), "cel")
        self.assertEqual(self.window.research_canvas.selected_key(), "cel")    # lab busy: its root
        self.assertEqual(self.window.research_start.text(), "LAB BUSY")


if __name__ == "__main__":
    unittest.main()

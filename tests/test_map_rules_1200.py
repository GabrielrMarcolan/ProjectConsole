"""12.x phones stage 5: the map rules the PC screen used to keep to itself
(the action list, the manual-recon reason texts and the Discord capture
rule) live in the logic layer, so the phone service and the PC share them."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

import map_rules  # noqa: E402
from database import LSHDatabase  # noqa: E402
from operations import OperationService  # noqa: E402

PC_ACTIONS = [
    ("MANUAL RECON // 1 BP", "manual_recon", 1),
    ("RECON GOVERNMENT // 1 BP total", "recon_government", 1),
    ("RECON ENEMY ORG // 1 BP total", "recon_enemy", 1),
    ("COMPLETE MISSION // free", "complete_mission", 0),
    ("CONQUER // 1 BP", "conquer", 1),
    ("DEFEND // 1 BP", "defend", 1),
    ("EXTRACT // 1 BP", "extract", 1),
]
ADMIN_ONLY = "Mission completion is reserved for administrators/DMs."


class MapActionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.tmp.name) / "map.sqlite3")
        self.ops = OperationService(self.db)
        self.gm = self.db.create_user("gm", "Game Master", "secure-password-123",
                                      rank="AGENTE", role="ADMIN", clearance=5)
        self.alice = self.db.create_user("alice", "Alice", "secure-password-456",
                                         rank="AGENTE", role="AGENT", clearance=2)

    def tearDown(self):
        self.tmp.cleanup()

    def test_player_list_matches_the_pc_with_complete_mission_disabled(self):
        actions = self.ops.map_actions(self.alice)
        self.assertEqual([(a["label"], a["code"], a["cost"]) for a in actions], PC_ACTIONS)
        for entry in actions:
            self.assertEqual(set(entry), {"code", "label", "cost", "enabled", "reason"})
            if entry["code"] == "complete_mission":
                self.assertFalse(entry["enabled"])
                self.assertEqual(entry["reason"], ADMIN_ONLY)
            else:
                self.assertTrue(entry["enabled"], entry["code"])
                self.assertIsNone(entry["reason"])

    def test_admin_list_has_everything_enabled(self):
        actions = self.ops.map_actions(self.gm)
        self.assertEqual([(a["label"], a["code"], a["cost"]) for a in actions], PC_ACTIONS)
        self.assertTrue(all(a["enabled"] and a["reason"] is None for a in actions))

    def test_role_read_from_database(self):
        with self.db.connect() as con:
            con.execute("UPDATE users SET role='ADMIN' WHERE id=?", (int(self.alice),))
        self.assertTrue(self.ops.map_actions(self.alice)[3]["enabled"])
        with self.db.connect() as con:
            con.execute("UPDATE users SET active=0 WHERE id=?", (int(self.gm),))
        self.assertFalse(self.ops.map_actions(self.gm)[3]["enabled"])   # disabled admin
        self.assertFalse(self.ops.map_actions(999999)[3]["enabled"])    # unknown user

    def test_lists_are_fresh_copies(self):
        first = self.ops.map_actions(self.alice)
        first[0]["label"] = "changed"
        self.assertEqual(self.ops.map_actions(self.alice)[0]["label"], PC_ACTIONS[0][0])


class ActionCostTests(unittest.TestCase):
    """Fix round 1: CONQUER / DEFEND / EXTRACT show what they really charge."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.tmp.name) / "costs.sqlite3")
        self.ops = OperationService(self.db)
        self.alice = self.db.create_user("alice", "Alice", "secure-password-456",
                                         rank="AGENTE", role="AGENT", clearance=2)
        self.gm = self.db.create_user("gm", "Game Master", "secure-password-123",
                                      rank="AGENTE", role="ADMIN", clearance=5)

    def tearDown(self):
        self.tmp.cleanup()

    def _set(self, **values):
        self.ops.save_settings(values, self.gm)

    def test_default_settings_keep_todays_labels(self):
        self.assertEqual([(a["label"], a["code"], a["cost"]) for a in self.ops.map_actions(self.alice)],
                         PC_ACTIONS)
        self.assertEqual([(a["label"], a["code"], a["cost"]) for a in map_rules.map_actions_for(False)],
                         PC_ACTIONS)

    def test_costs_and_labels_follow_the_settings(self):
        self._set(conquer_cost=3, defend_cost=2, extraction_cost=0)
        actions = {a["code"]: a for a in self.ops.map_actions(self.alice)}
        self.assertEqual((actions["conquer"]["cost"], actions["conquer"]["label"]), (3, "CONQUER // 3 BP"))
        self.assertEqual((actions["defend"]["cost"], actions["defend"]["label"]), (2, "DEFEND // 2 BP"))
        self.assertEqual((actions["extract"]["cost"], actions["extract"]["label"]), (0, "EXTRACT // free"))
        # The fixed ones do not move.
        self.assertEqual(actions["manual_recon"]["label"], "MANUAL RECON // 1 BP")
        self.assertEqual(actions["recon_enemy"]["label"], "RECON ENEMY ORG // 1 BP total")
        self.assertEqual(actions["complete_mission"]["label"], "COMPLETE MISSION // free")
        self.assertEqual(map_rules.COST_SETTINGS, {"conquer": "conquer_cost", "defend": "defend_cost",
                                                   "extract": "extraction_cost"})

    def test_label_cost_is_what_the_action_charges(self):
        self._set(conquer_cost=3)
        conquer = next(a for a in self.ops.map_actions(self.alice) if a["code"] == "conquer")
        with self.db.connect() as con:
            charged = self.ops._settings(con)["conquer_cost"]
        self.assertEqual(conquer["cost"], charged)


class PcComboTests(unittest.TestCase):
    """The PC combo shows the same list, refreshed with the map."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.application = QApplication.instance() or QApplication([])

    def test_combo_takes_the_loaded_costs_and_keeps_the_selection(self):
        from PySide6.QtCore import Qt
        from qt_app import MainWindow
        from test_qt_app import _Auth
        window = MainWindow(_Auth())
        try:
            self.assertEqual([window.map_action.itemText(i) for i in range(7)],
                             [label for label, _c, _n in PC_ACTIONS])
            window.map_action.setCurrentIndex(4)
            ops = window.operations
            player_list = map_rules.map_actions_for(False, {"conquer_cost": 3})
            with patch.object(ops, "map_actions", return_value=player_list) as loaded, \
                    patch.object(ops, "active_operation", return_value=None), \
                    patch.object(ops, "list_plots", return_value=[]), \
                    patch.object(ops, "npc_point_balances", return_value=[]), \
                    patch.object(ops, "point_balances", return_value=[]), \
                    patch.object(ops, "online_user_ids", return_value=set()), \
                    patch.object(window, "_load_map_image", return_value=None), \
                    patch.object(window, "_show_map_image"):
                window.refresh_map()
                operation, success, _failure = window.auth.requests[-1]
                success(operation())
            loaded.assert_called_once_with(1)
            self.assertEqual(window.map_action.count(), 7)
            self.assertEqual(window.map_action.itemText(4), "CONQUER // 3 BP")
            self.assertEqual(window.map_action.currentIndex(), 4)
            self.assertFalse(window.map_action.model().item(3).isEnabled())
            self.assertEqual(window.map_action.itemData(3, Qt.ItemDataRole.ToolTipRole), ADMIN_ONLY)
            window._apply_map_actions(map_rules.map_actions_for(True))
            self.assertTrue(window.map_action.model().item(3).isEnabled())
            self.assertEqual(window.map_action.itemText(4), "CONQUER // 1 BP")
        finally:
            window.close()


class ReasonTextTests(unittest.TestCase):
    def test_manual_recon_reasons_unchanged(self):
        self.assertEqual(map_rules.MANUAL_RECON_REASONS, {
            "AVAILABLE": "Available // 1 BP, once per operation",
            "NO_OPERATION": "No active operation",
            "USED": "Already used this operation",
            "EXISTING_MANUAL": "A manual-recon mission is still active on the map",
            "SELECT_PLOT": "Select a plot",
            "PLOT_UNAVAILABLE": "Plot must border LSH territory",
        })

    def test_operations_reexports_the_reasons(self):
        import operations
        self.assertIs(operations.MANUAL_RECON_REASONS, map_rules.MANUAL_RECON_REASONS)

    def test_qt_app_uses_the_logic_module_texts(self):
        code = ("import sys; sys.path.insert(0,'app'); import qt_app, map_rules; "
                "assert qt_app.MANUAL_RECON_REASONS is map_rules.MANUAL_RECON_REASONS")
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_map_rules_imports_without_qt(self):
        code = ("import sys; sys.path.insert(0,'app'); import map_rules; "
                "assert 'PySide6' not in sys.modules")
        result = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class AnnounceRuleTests(unittest.TestCase):
    def test_posts_only_when_lsh_gains_or_loses(self):
        with patch("discord_webhooks.send_capture", return_value=True) as send:
            self.assertTrue(map_rules.announce_capture("Docks", "NEUTRAL", "LSH", 7))
            self.assertEqual(send.call_args.args, ("Docks", True))
            self.assertEqual(send.call_args.kwargs["plot_id"], 7)
            self.assertTrue(map_rules.announce_capture("Docks", "lsh", "GOVERNMENT", 7))
            self.assertFalse(send.call_args.args[1])
            self.assertEqual(send.call_count, 2)
            self.assertFalse(map_rules.announce_capture("Docks", "LSH", "LSH", 7))
            self.assertFalse(map_rules.announce_capture("Docks", "NEUTRAL", "ENEMY", 7))
            self.assertFalse(map_rules.announce_capture("Docks", None, None))
            self.assertEqual(send.call_count, 2)

    def test_disabled_webhook_returns_false(self):
        with patch("discord_webhooks.send_capture", return_value=False):
            self.assertFalse(map_rules.announce_capture("Docks", "NEUTRAL", "LSH"))

    def test_on_error_is_passed_through_and_defaults_to_logging(self):
        errors = []
        with patch("discord_webhooks.send_capture", return_value=True) as send:
            map_rules.announce_capture("Docks", "NEUTRAL", "LSH", on_error=errors.append)
            send.call_args.kwargs["on_error"]("HTTP 500")
            map_rules.announce_capture("Docks", "NEUTRAL", "LSH")
            with self.assertLogs("lsh.map_rules", "WARNING") as logged:
                send.call_args.kwargs["on_error"]("HTTP 404")
        self.assertEqual(errors, ["HTTP 500"])
        self.assertIn("HTTP 404", logged.output[0])

    def test_send_failure_never_raises(self):
        errors = []
        with patch("discord_webhooks.send_capture", side_effect=RuntimeError("queue broke")):
            self.assertFalse(map_rules.announce_capture("Docks", "NEUTRAL", "LSH",
                                                        on_error=errors.append))
        self.assertEqual(errors, ["RuntimeError"])
        with patch("discord_webhooks.send_capture", side_effect=OSError("x")):
            with self.assertLogs("lsh.map_rules", "WARNING"):
                self.assertFalse(map_rules.announce_capture("Docks", "LSH", "ENEMY"))

    def test_service_hook_after_a_conquest(self):
        ops = OperationService(None)
        before = {"id": 7, "name": "12", "owner": "NEUTRAL", "actual_owner": "ENEMY"}
        with patch("discord_webhooks.send_capture", return_value=True) as send:
            # The conquest renames the plot after its mission: the new name is posted.
            result = {"success": True, "owner": "LSH", "plot_id": 7, "name": "Galpão"}
            self.assertTrue(ops.announce_capture(result, before, 3))
            self.assertEqual(send.call_args.args, ("Galpão", True))
            self.assertEqual(send.call_args.kwargs["plot_id"], 7)
            # No name / id in the result: the plot's own.
            self.assertTrue(ops.announce_capture({"success": True}, before, 3))
            self.assertEqual(send.call_args.args, ("12", True))
            self.assertEqual(send.call_args.kwargs["plot_id"], 7)
            # A failed conquest, or a plot LSH already held, posts nothing.
            self.assertFalse(ops.announce_capture({"success": False, "plot_id": 7}, before, 3))
            self.assertFalse(ops.announce_capture({"success": True}, dict(before, actual_owner="LSH"), 3))
            self.assertFalse(ops.announce_capture(None, before, 3))
            self.assertEqual(send.call_count, 2)


if __name__ == "__main__":
    unittest.main()

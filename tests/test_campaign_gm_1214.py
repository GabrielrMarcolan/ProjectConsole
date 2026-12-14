"""11.0.20 phones stage 7b-3: the GM's map and campaign rules live in app/campaign_gm.py and
app/audit.py (no Qt), plus a few OperationService calls, so the PC dialogs and the phone
endpoints offer the same menus, forms and answers. These pin what the PC did before the move
(plot menu, VIEW AS PLAYER's viewer, undo snapshot / restore, manual neighbours, the GM's
"choose who acts" check, START OPERATION's form and briefing, campaign settings, the mission
bank form and the audit log)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from database import LSHDatabase  # noqa: E402
from operations import ENEMY_CATEGORIES, OperationService  # noqa: E402
import audit  # noqa: E402
import campaign_gm  # noqa: E402
import map_rules  # noqa: E402

OperationService.require_mission = False
PASSWORD = "secure-password-000"
GONE = "That territory is no longer on the map."
SQUARE_A = [(0, 0), (100, 0), (100, 100), (0, 100)]
SQUARE_B = [(100, 0), (200, 0), (200, 100), (100, 100)]
SQUARE_C = [(500, 500), (600, 500), (600, 600), (500, 600)]


class _Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "cg.sqlite3")
        self.ops = OperationService(self.db)
        self.gm = self.db.create_user("gm", "GM", PASSWORD, rank="AGENTE", role="ADMIN", clearance=5)
        self.zed = self.db.create_user("zed", "Zed", PASSWORD, rank="AGENTE")
        self.amy = self.db.create_user("amy", "amy", PASSWORD, rank="AGENTE")
        self.a = self.ops.create_plot("Alpha", SQUARE_A, self.gm)
        self.b = self.ops.create_plot("Bravo", SQUARE_B, self.gm)
        self.c = self.ops.create_plot("Charlie", SQUARE_C, self.gm)
        self.ops.set_owner(self.a, "LSH", self.gm)

    def tearDown(self):
        self.temp.cleanup()

    def gm_plot(self, plot_id):
        return next(p for p in self.ops.list_plots(True, self.gm) if p["id"] == plot_id)

    def stored(self, plot_id):
        with self.db.connect() as con:
            return dict(con.execute("SELECT name, owner, custom_color, polygon_json FROM map_plots WHERE id=?",
                                    (plot_id,)).fetchone())


def _keys(entries):
    return [entry["key"] for entry in entries]


def _entry(entries, key):
    return next(entry for entry in entries if entry["key"] == key)


class PlotMenuTests(_Base):
    def test_admin_menu_without_mission(self):
        entries = campaign_gm.plot_menu(self.ops, self.gm, self.gm_plot(self.b))
        self.assertEqual(_keys(entries), [
            "action:manual_recon", "action:complete_mission", "action:conquer", "action:defend", "action:extract",
            "owner:NEUTRAL", "owner:LSH", "owner:ENEMY", "owner:GOVERNMENT",
            "rename", "boundary", "neighbours", "delete"])
        recon = _entry(entries, "action:manual_recon")
        self.assertEqual(recon, {"key": "action:manual_recon", "group": "Operation action",
                                 "label": "MANUAL RECON // 1 BP  (No active operation)", "enabled": False,
                                 "reason": "No active operation", "checked": False})
        self.assertEqual(_entry(entries, "action:conquer")["label"], "CONQUER // 1 BP")
        self.assertTrue(_entry(entries, "action:complete_mission")["enabled"])
        self.assertEqual([e["checked"] for e in entries if e["group"] == "Set owner"], [True, False, False, False])
        self.assertEqual([_entry(entries, k)["label"] for k in ("rename", "boundary", "neighbours", "delete")],
                         ["Rename / color...", "Edit boundary", "Manual neighbors...", "Delete plot..."])

    def test_mission_plot_has_battle_map_and_unrevealed_is_seen_by_gm(self):
        self.ops.create_mission(self.b, "Raid", "Hit the depot", "HIGH", actor_id=self.gm)
        entries = campaign_gm.plot_menu(self.ops, self.gm, self.b)            # (an id works too)
        self.assertIn("battle_map", _keys(entries))
        self.assertEqual(_entry(entries, "battle_map")["label"], "⚔ Battle map for this mission")
        self.assertLess(_keys(entries).index("owner:GOVERNMENT"), _keys(entries).index("battle_map"))
        self.assertLess(_keys(entries).index("battle_map"), _keys(entries).index("rename"))

    def test_intervention_plot_checks_government(self):
        op = self.ops.start_operation("Op", [self.zed], self.gm)
        with self.db.connect() as con:
            con.execute("DELETE FROM government_interventions")
            con.execute("INSERT INTO government_interventions(operation_id,plot_id) VALUES(?,?)", (op, self.c))
        entries = campaign_gm.plot_menu(self.ops, self.gm, self.gm_plot(self.c))
        self.assertTrue(_entry(entries, "owner:GOVERNMENT")["checked"])
        self.assertEqual(_entry(entries, "action:manual_recon")["reason"], "Plot must border LSH territory")

    def test_player_menu_has_only_actions(self):
        plot = next(p for p in self.ops.list_plots(False, self.zed) if p["id"] == self.b)
        entries = campaign_gm.plot_menu(self.ops, self.zed, plot)
        self.assertEqual(_keys(entries), ["action:manual_recon", "action:conquer", "action:defend",
                                          "action:extract"])

    def test_missing_plot(self):
        with self.assertRaisesRegex(ValueError, GONE):
            campaign_gm.plot_menu(self.ops, self.gm, 999)


class ViewTests(_Base):
    def test_player_view_uses_first_attendee_casefold(self):
        self.ops.start_operation("Op", [self.zed, self.amy], self.gm)
        view = campaign_gm.player_view(self.ops, self.gm)
        self.assertEqual((view["viewer"], view["viewer_id"]), ("amy", self.amy))
        self.assertEqual([p["id"] for p in view["plots"]], [self.a, self.b, self.c])
        self.assertNotIn("intervention_plot_id", view["plots"][0])

    def test_player_view_without_operation_is_the_gm(self):
        view = campaign_gm.player_view(self.ops, self.gm)
        self.assertEqual((view["viewer"], view["viewer_id"]), ("a player outside the operation", self.gm))

    def test_player_view_and_gm_map_are_admin_only(self):
        with self.assertRaises(PermissionError):
            campaign_gm.player_view(self.ops, self.zed)
        with self.assertRaises(PermissionError):
            campaign_gm.gm_map(self.ops, self.zed)

    def test_gm_map_carries_real_and_player_owner(self):
        self.ops.set_owner(self.c, "ENEMY", self.gm)
        view = campaign_gm.gm_map(self.ops, self.gm)
        plot = next(p for p in view["plots"] if p["id"] == self.c)
        self.assertEqual((plot["owner"], plot["actual_owner"], plot["players_see"]), ("ENEMY", "ENEMY", "NEUTRAL"))
        self.assertEqual(view["viewer"], "a player outside the operation")


class UndoTests(_Base):
    def test_snapshot_shape(self):
        self.ops.update_plot_details(self.a, "Alpha", "#AA1122", self.gm)
        snap = campaign_gm.plot_snapshot(self.gm_plot(self.a))
        self.assertEqual(snap, {"name": "Alpha", "custom_color": "#AA1122", "owner": "LSH",
                                "polygon": [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0]]})

    def test_restore_owner_and_colour(self):
        self.ops.update_plot_details(self.a, "Alpha", "#AA1122", self.gm)
        snap = campaign_gm.plot_snapshot(self.gm_plot(self.a))
        self.ops.set_owner(self.a, "ENEMY", self.gm)
        result = self.ops.restore_plot(self.a, snap, self.gm)
        self.assertEqual(result["changed"], ["owner", "details"])
        stored = self.stored(self.a)
        self.assertEqual((stored["owner"], stored["custom_color"]), ("LSH", "#AA1122"))

    def test_restore_changes_only_what_differs(self):
        snap = campaign_gm.plot_snapshot(self.gm_plot(self.b))
        self.assertEqual(self.ops.restore_plot(self.b, snap, self.gm)["changed"], [])
        self.ops.update_plot_boundary(self.b, [(100, 0), (250, 0), (250, 100), (100, 100)], self.gm)
        self.ops.update_plot_details(self.b, "Renamed", "", self.gm)
        self.assertEqual(self.ops.restore_plot(self.b, snap, self.gm)["changed"], ["boundary", "details"])
        stored = self.stored(self.b)
        self.assertEqual((stored["name"], json.loads(stored["polygon_json"])),
                         ("Bravo", [[100, 0], [200, 0], [200, 100], [100, 100]]))

    def test_colour_dropped_when_restored_owner_is_not_lsh(self):
        snap = {"name": "Bravo", "custom_color": "#AA1122", "owner": "ENEMY", "polygon": SQUARE_B}
        self.assertEqual(self.ops.restore_plot(self.b, snap, self.gm)["changed"], ["owner"])
        self.assertIsNone(self.stored(self.b)["custom_color"])

    def test_intervention_snapshot_keeps_owner(self):
        op = self.ops.start_operation("Op", [self.zed], self.gm)
        with self.db.connect() as con:
            con.execute("DELETE FROM government_interventions")
            con.execute("INSERT INTO government_interventions(operation_id,plot_id) VALUES(?,?)", (op, self.c))
        snap = campaign_gm.plot_snapshot(self.gm_plot(self.c))
        self.assertIsNone(snap["owner"])
        self.ops.update_plot_details(self.c, "Renamed", "", self.gm)
        self.assertEqual(self.ops.restore_plot(self.c, snap, self.gm)["changed"], ["details"])
        self.assertEqual(self.stored(self.c)["owner"], "NEUTRAL")

    def test_restore_refuses_missing_plot_and_players(self):
        snap = campaign_gm.plot_snapshot(self.gm_plot(self.c))
        with self.assertRaises(PermissionError):
            self.ops.restore_plot(self.c, snap, self.zed)
        with self.assertRaises(PermissionError):                       # (the GM check runs first)
            self.ops.restore_plot(self.c, {"name": "", "owner": "BOGUS", "polygon": [(0, 0)]}, self.zed)
        self.ops.delete_plot(self.c, self.gm)
        with self.assertRaisesRegex(ValueError, GONE):
            self.ops.restore_plot(self.c, snap, self.gm)


class OwnerAndStyleTests(_Base):
    def test_set_owner_returns_snapshot_and_announcement_rule(self):
        sent = []
        result = campaign_gm.set_owner(self.ops, self.b, "lsh", self.gm, announce=True,
                                       send=lambda *a, **k: sent.append(a) or True)
        self.assertEqual(result["snapshot"]["owner"], "NEUTRAL")
        self.assertTrue(result["announce_applies"])
        self.assertTrue(result["announced"])
        self.assertEqual(sent, [("Bravo", True)])
        self.assertEqual(self.stored(self.b)["owner"], "LSH")
        result = campaign_gm.set_owner(self.ops, self.c, "ENEMY", self.gm, announce=True,
                                       send=lambda *a, **k: sent.append(a) or True)
        self.assertEqual((result["announce_applies"], result["announced"]), (False, False))
        self.assertEqual(len(sent), 1)
        result = campaign_gm.set_owner(self.ops, self.a, "ENEMY", self.gm,
                                       send=lambda *a, **k: sent.append(a) or True)
        self.assertEqual((result["announce_applies"], result["announced"]), (True, False))
        with self.assertRaisesRegex(ValueError, GONE):
            campaign_gm.set_owner(self.ops, 999, "LSH", self.gm)

    def test_announcement_rule_is_map_rules(self):
        self.assertTrue(map_rules.capture_announcement_applies("NEUTRAL", "LSH"))
        self.assertTrue(map_rules.capture_announcement_applies("lsh", "ENEMY"))
        self.assertFalse(map_rules.capture_announcement_applies("LSH", "LSH"))
        self.assertFalse(map_rules.capture_announcement_applies("ENEMY", "GOVERNMENT"))

    def test_style_form(self):
        self.ops.add_saved_color("Rosa", "#FF69B4", self.gm)
        form = campaign_gm.plot_style_form(self.ops, self.gm_plot(self.a))
        self.assertEqual((form["name"], form["color"], form["default_color"], form["color_editable"]),
                         ("Alpha", "", map_rules.OWNER_COLORS["LSH"], True))
        self.assertEqual(form["palette"], [{"id": 1, "name": "Rosa", "hex_color": "#FF69B4"}])
        self.assertIsNone(form["note"])
        form = campaign_gm.plot_style_form(self.ops, self.gm_plot(self.b))
        self.assertFalse(form["color_editable"])
        self.assertTrue(form["note"].startswith("Custom colors apply only while LSH holds a plot"))

    def test_save_style_applies_colour_only_for_lsh(self):
        campaign_gm.save_plot_style(self.ops, self.a, " Alpha Base ", "#ff69b4", self.gm)
        self.assertEqual((self.stored(self.a)["name"], self.stored(self.a)["custom_color"]),
                         ("Alpha Base", "#ff69b4"))
        campaign_gm.save_plot_style(self.ops, self.b, "Bravo 2", "#FF69B4", self.gm)
        self.assertEqual((self.stored(self.b)["name"], self.stored(self.b)["custom_color"]), ("Bravo 2", None))
        with self.assertRaisesRegex(ValueError, "Plot name is required."):
            campaign_gm.save_plot_style(self.ops, self.a, "  ", "", self.gm)
        with self.assertRaisesRegex(ValueError, GONE):
            campaign_gm.save_plot_style(self.ops, 999, "X", "", self.gm)
        with self.assertRaises(PermissionError):
            campaign_gm.save_plot_style(self.ops, self.a, "X", "", self.zed)


class NeighbourTests(_Base):
    def test_diff_in_both_directions(self):
        result = self.ops.set_neighbours(self.a, [self.b, self.c], self.gm)
        self.assertEqual(result, {"added": [self.b, self.c], "removed": []})
        self.assertEqual(self.ops.manual_adjacency(self.a), {self.b, self.c})
        self.assertEqual(self.ops.manual_adjacency(self.b), {self.a})
        self.assertEqual(self.ops.set_neighbours(self.a, [self.c], self.gm), {"added": [], "removed": [self.b]})
        self.assertEqual(self.ops.manual_adjacency(self.a), {self.c})
        self.assertEqual(self.ops.manual_adjacency(self.b), set())
        self.assertEqual(self.ops.set_neighbours(self.a, [], self.gm), {"added": [], "removed": [self.c]})
        self.assertEqual(self.ops.manual_adjacency(self.c), set())

    def test_refusals(self):
        with self.assertRaises(PermissionError):
            self.ops.set_neighbours(self.a, [self.b], self.zed)
        with self.assertRaisesRegex(ValueError, "A plot cannot be linked as its own neighbor."):
            self.ops.set_neighbours(self.a, [self.a], self.gm)
        with self.assertRaisesRegex(ValueError, "One of those plots no longer exists. Refresh the map."):
            self.ops.set_neighbours(self.a, [self.b, 999], self.gm)
        self.assertEqual(self.ops.manual_adjacency(self.a), set())        # (nothing half-saved)
        with self.assertRaisesRegex(ValueError, GONE):
            self.ops.set_neighbours(999, [self.b], self.gm)


class GmActionTests(_Base):
    def test_attendee_check(self):
        self.assertFalse(campaign_gm.gm_action_needs_npc(self.ops, self.gm))
        self.ops.start_operation("Op", [self.zed], self.gm)
        self.assertTrue(campaign_gm.gm_action_needs_npc(self.ops, self.gm))
        self.ops.close_operation(self.gm)
        self.ops.start_operation("Op 2", [self.zed, self.gm], self.gm)
        self.assertFalse(campaign_gm.gm_action_needs_npc(self.ops, self.gm))

    def test_conquest_name_default(self):
        self.assertEqual(campaign_gm.conquest_name_default({"name": "Bravo", "mission": {"title": " Raid "}}), "Raid")
        self.assertEqual(campaign_gm.conquest_name_default({"name": "Bravo", "mission": None}), "Bravo")
        self.assertEqual(campaign_gm.conquest_name_default(None), "")

    def test_run_gm_action_conquer_announces_when_asked(self):
        self.ops.create_mission(self.b, "Raid", "Hit the depot", "LOW", actor_id=self.gm)
        self.ops.start_operation("Op", [self.gm], self.gm)
        with self.db.connect() as con:
            con.execute("INSERT INTO operation_points(user_id,balance) VALUES(?,5) "
                        "ON CONFLICT(user_id) DO UPDATE SET balance=5", (self.gm,))
        posted = []
        name = campaign_gm.conquest_name_default(self.gm_plot(self.b))
        self.assertEqual(name, "Raid")
        out = campaign_gm.run_gm_action(self.ops, self.gm, self.b, "complete_mission", territory_name="Raid Base",
                                        announce=True, send=lambda *a, **k: posted.append(a) or True)
        self.assertFalse(out["announced"])                       # (only a conquest is posted)
        out = campaign_gm.run_gm_action(self.ops, self.gm, self.b, "conquer", announce=True,
                                        send=lambda *a, **k: posted.append(a) or True)
        self.assertTrue(out["result"]["success"])
        self.assertTrue(out["announced"])
        self.assertEqual(posted, [("Raid Base", True)])
        self.assertEqual(self.stored(self.b)["owner"], "LSH")

    def test_run_gm_action_unknown_and_missing(self):
        with self.assertRaisesRegex(ValueError, "Unknown map action."):
            campaign_gm.run_gm_action(self.ops, self.gm, self.b, "teleport")
        with self.assertRaisesRegex(ValueError, GONE):
            campaign_gm.run_gm_action(self.ops, self.gm, 999, "conquer")


class StartOperationTests(_Base):
    def test_blocker_then_form(self):
        OperationService.require_mission = True
        try:
            form = campaign_gm.start_operation_form(self.ops)
            self.assertTrue(form["blocker"].startswith("No missions: the Mission Bank is empty."))
        finally:
            OperationService.require_mission = False
        self.ops.create_bank_mission("Raid", "Hit the depot", "HIGH", actor_id=self.gm)
        squad = self.ops.create_squad("Alfa", self.gm, [self.zed], self.zed)
        self.ops.set_npc_points("Vex", 3, self.gm)
        form = campaign_gm.start_operation_form(self.ops)
        self.assertIsNone(form["blocker"])
        self.assertEqual(form["users"], [
            {"id": self.gm, "label": "GM (gm)", "checked": True},
            {"id": self.zed, "label": "Zed (zed)", "checked": True},
            {"id": self.amy, "label": "amy (amy)", "checked": True},
        ])
        self.assertEqual(form["squads"], [{"id": squad, "label": "Alfa // 1 MEMBERS", "checked": False}])
        self.assertEqual(form["leaders"][0], {"kind": "none", "id": None, "label": "No named leader"})
        self.assertIn({"kind": "player", "id": self.zed, "label": "PLAYER // Zed"}, form["leaders"])
        self.assertEqual(form["leaders"][-1]["label"], "NPC // Vex")
        self.assertEqual(form["missions"], [{"id": None, "label": "None"}, {"id": 1, "label": "#1 // HIGH // Raid"}])

    def test_start_sends_briefing_once(self):
        calls = []

        def send(event, payload, on_error=None):
            calls.append((event, payload))
            return True

        out = campaign_gm.start_operation(self.ops, self.gm, {
            "title": "Night Watch", "user_ids": [self.zed], "leader_kind": "player", "leader_id": self.zed,
        }, send=send)
        self.assertEqual(out["posted"], True)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "operation_briefing")
        self.assertEqual(calls[0][1]["operation_title"], "Night Watch")
        self.assertEqual(set(calls[0][1]), {"missions", "data", "resources", "operation_title"})
        self.assertEqual(self.ops.active_operation()["leader_id"], self.zed)
        with self.assertRaisesRegex(ValueError, "Close the active operation before starting another."):
            campaign_gm.start_operation(self.ops, self.gm, {"title": "Again", "user_ids": []}, send=send)
        self.assertEqual(len(calls), 1)

    def test_briefing_failure_does_not_undo_the_start(self):
        reported = []

        def broken(*_a, **_k):
            raise OSError("no network")

        out = campaign_gm.start_operation(self.ops, self.gm, {"title": "Storm", "user_ids": [self.zed]},
                                          on_error=reported.append, send=broken)
        self.assertEqual((out["posted"], out["error"], reported), (False, "OSError: no network", ["OSError"]))
        self.assertEqual(self.ops.active_operation()["id"], out["operation_id"])
        ok = campaign_gm.start_operation  # (a normal start answers error None)
        self.ops.close_operation(self.gm)
        self.assertIsNone(ok(self.ops, self.gm, {"title": "Calm", "user_ids": [self.zed]}, send=lambda *a, **k: False)["error"])

    def test_start_refuses_players(self):
        with self.assertRaises(PermissionError):
            campaign_gm.start_operation(self.ops, self.zed, {"title": "X", "user_ids": []},
                                        send=lambda *a, **k: True)


class CampaignTests(_Base):
    def test_settings_rows(self):
        rows = campaign_gm.settings_form(self.ops)
        self.assertEqual([row["key"] for row in rows][:3], ["defend_cost", "conquer_cost", "extraction_cost"])
        self.assertEqual(len(rows), 10)
        self.assertNotIn("auto_recon_cost", [row["key"] for row in rows])
        relocation = next(row for row in rows if row["key"] == "relocation_low_chance")
        self.assertEqual((relocation["label"], relocation["min"], relocation["max"]),
                         ("Relocation chance at LOW risk (%)", 0, 100))
        attr = next(row for row in rows if row["key"] == "attribute_max")
        self.assertEqual((attr["min"], attr["max"]), (1, 20))
        self.assertIsInstance(attr["value"], int)

    def test_npc_points_range(self):
        self.ops.set_npc_points("Vex", 1_000_000, self.gm)
        with self.assertRaisesRegex(ValueError, "1,000,000"):
            self.ops.set_npc_points("Vex", 1_000_001, self.gm)
        with self.assertRaisesRegex(ValueError, "cannot be negative"):
            self.ops.set_npc_points("Vex", -1, self.gm)

    def test_enemy_categories(self):
        self.assertEqual(ENEMY_CATEGORIES, ("ARMED", "VEHICLE", "SUPERHUMAN", "OTHER"))

    def test_bank_form_and_partial_save(self):
        grunt = self.ops.save_enemy("Grunt", "ARMED", actor_id=self.gm)
        self.ops.save_enemy("Tank", "VEHICLE", actor_id=self.gm)
        new = campaign_gm.bank_mission_form(self.ops)
        self.assertEqual(new["title"], "Create mission bank entry")
        self.assertEqual([f["label"] for f in new["fields"]], [
            "Title", "Briefing", "Danger", "Threats", "Recommended team", "Intel", "Rewards", "Relocation risk",
            "Inferential report", "Image URL", "Thumbnail URL"])
        danger = next(f for f in new["fields"] if f["key"] == "danger")
        self.assertEqual((danger["choices"], danger["value"]), (["LOW", "MEDIUM", "HIGH", "EXTREME"], "LOW"))
        self.assertEqual(new["enemies"], [{"id": grunt, "label": "Grunt // ARMED", "checked": False},
                                          {"id": grunt + 1, "label": "Tank // VEHICLE", "checked": False}])
        mission = self.ops.save_bank_mission(self.gm, title="Raid", description="Hit it", danger="high",
                                             enemy_ids=[grunt])
        form = campaign_gm.bank_mission_form(self.ops, mission)
        self.assertEqual(form["title"], "Edit mission bank entry")
        self.assertEqual(form["status"], "AVAILABLE")
        self.assertEqual([e["checked"] for e in form["enemies"]], [True, False])
        self.assertEqual(next(f for f in form["fields"] if f["key"] == "danger")["value"], "HIGH")
        self.ops.save_bank_mission(self.gm, mission, threats="Snipers")
        details = self.ops.bank_mission_details(mission)
        self.assertEqual((details["title"], details["danger"], details["threats"]), ("Raid", "HIGH", "Snipers"))
        self.assertEqual([e["name"] for e in json.loads(details["enemy_entries_json"])], ["Grunt"])
        with self.assertRaisesRegex(ValueError, "That mission is no longer in the bank."):
            self.ops.save_bank_mission(self.gm, 999, title="X")
        with self.assertRaisesRegex(ValueError, "That mission is no longer in the bank."):
            campaign_gm.bank_mission_form(self.ops, 999)
        with self.assertRaisesRegex(ValueError, "Unknown mission field"):
            self.ops.save_bank_mission(self.gm, mission, colour="red")
        with self.assertRaises(PermissionError):
            self.ops.save_bank_mission(self.zed, mission, threats="x")
        with self.assertRaises(TypeError):
            self.ops.save_bank_mission(self.gm, mission, "positional")

    def test_create_and_update_share_the_save(self):
        grunt = self.ops.save_enemy("Grunt", "ARMED", actor_id=self.gm)
        mission = self.ops.create_bank_mission("Raid", "Hit it", "low", threats=" Dogs ", actor_id=self.gm,
                                               enemy_ids=[grunt], enemy_quantities={grunt: 3})
        row = self.ops.bank_mission_details(mission)
        self.assertEqual((row["danger"], row["threats"], row["created_by"]), ("LOW", "Dogs", self.gm))
        self.assertEqual(json.loads(row["enemy_entries_json"])[0]["quantity"], 3)
        self.ops.update_bank_mission(mission, "Raid 2", "Hit it", "HIGH", actor_id=self.gm)
        row = self.ops.bank_mission_details(mission)
        self.assertEqual((row["title"], row["threats"], row["enemy_entries_json"]), ("Raid 2", "", "[]"))
        with self.assertRaisesRegex(ValueError, "Mission template not found."):
            self.ops.update_bank_mission(999, "X", "Y", "LOW", actor_id=self.gm)
        with self.assertRaisesRegex(ValueError, "Mission title, briefing"):      # (still checked first)
            self.ops.create_bank_mission("", "Y", "LOW", actor_id=self.zed)
        with self.assertRaises(PermissionError):                       # (the phone path: GM check first)
            self.ops.save_bank_mission(self.zed, title="")


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "audit.sqlite3")
        self.gm = self.db.create_user("gm", "GM", PASSWORD, rank="AGENTE", role="ADMIN", clearance=5)
        self.moon = self.db.create_user("moon", "Moon", PASSWORD, rank="AGENTE", role="MOON", clearance=5)
        self.c3 = self.db.create_user("pesq", "Pesq", PASSWORD, rank="AGENTE", clearance=3, division="PESQUISA")
        self.c2 = self.db.create_user("low", "Low", PASSWORD, rank="AGENTE", clearance=2)
        open_doc = self.db.create_document("Relatorio aberto", "REPORT", "GENERAL", 2, "x", self.gm)
        secret = self.db.create_document("Projeto Omega", "REPORT", "GENERAL", 5, "x", self.gm)
        with self.db.connect() as con:
            con.execute("DELETE FROM audit_log")
            rows = [
                (None, "STARTUP", None, None, None, "2026-01-01 09:00"),
                (self.gm, "DOCUMENT_CREATE", "document", open_doc, "title=Relatorio aberto", "2026-01-01 10:00"),
                (self.gm, "DOCUMENT_CREATE", "document", secret, "title=Projeto Omega", "2026-01-01 11:00"),
                (self.gm, "DOCUMENT_CREATE", "document", 4242, "title=Apagado", "2026-01-01 12:00"),
                (self.moon, "USER_UPDATE", "user", self.moon, "role=MOON", "2026-01-01 13:00"),
                (self.gm, "USER_UPDATE", "user", self.moon, "username=moon; role=MOON", "2026-01-01 14:00"),
                (self.c2, "LOGIN", None, None, "", "2026-01-01 15:00"),
            ]
            for row in rows:
                con.execute("INSERT INTO audit_log(actor_id,action,object_type,object_id,details,created_at) "
                            "VALUES(?,?,?,?,?,?)", row)
        self.open_doc, self.secret = open_doc, secret

    def tearDown(self):
        self.temp.cleanup()

    def lines(self, viewer):
        return audit.format_log(audit.read_log(self.db, viewer))

    def test_admin_sees_everything_newest_first(self):
        self.assertEqual(self.lines(self.gm).splitlines(), [
            "[2026-01-01 15:00] low: LOGIN",
            f"[2026-01-01 14:00] gm: USER_UPDATE // user #{self.moon} // username=moon; role=CLASSIFIED",
            f"[2026-01-01 13:00] CLASSIFIED: USER_UPDATE // user #{self.moon} // role=CLASSIFIED",
            "[2026-01-01 12:00] gm: DOCUMENT_CREATE // document #4242 // title=Apagado",
            f"[2026-01-01 11:00] gm: DOCUMENT_CREATE // document #{self.secret} // title=Projeto Omega",
            f"[2026-01-01 10:00] gm: DOCUMENT_CREATE // document #{self.open_doc} // title=Relatorio aberto",
            "[2026-01-01 09:00] SYSTEM: STARTUP",
        ])

    def test_moon_sees_moon(self):
        lines = self.lines(self.moon).splitlines()
        self.assertEqual(lines[1], f"[2026-01-01 14:00] gm: USER_UPDATE // user #{self.moon} // username=moon; role=MOON")
        self.assertEqual(lines[2], f"[2026-01-01 13:00] moon: USER_UPDATE // user #{self.moon} // role=MOON")

    def test_clearance_three_hides_documents(self):
        lines = self.lines(self.c3).splitlines()
        hidden = "gm: DOCUMENT_CREATE // document #— // details classified (above your clearance or division)"
        self.assertEqual(lines[3], f"[2026-01-01 12:00] {hidden}")
        self.assertEqual(lines[4], f"[2026-01-01 11:00] {hidden}")
        self.assertEqual(lines[5], f"[2026-01-01 10:00] gm: DOCUMENT_CREATE // document #{self.open_doc}"
                                   " // title=Relatorio aberto")
        self.assertEqual(lines[2], f"[2026-01-01 13:00] CLASSIFIED: USER_UPDATE // user #{self.moon} // role=CLASSIFIED")

    def test_clearance_two_is_refused(self):
        with self.assertRaisesRegex(PermissionError, "Audit log access requires clearance level 3."):
            audit.read_log(self.db, self.c2)
        with self.assertRaises(PermissionError):
            audit.read_log(self.db, 31337)

    def test_limit_and_empty(self):
        self.assertEqual(len(audit.read_log(self.db, self.gm, limit=2)), 2)
        self.assertEqual(audit.format_log([]), "No audit records found.")
        self.assertEqual(audit.format_line({"created_at": "t", "actor": "gm", "action": "X", "object_ref": "",
                                            "details": ""}), "[t] gm: X")


if __name__ == "__main__":
    unittest.main()

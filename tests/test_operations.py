import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.database import LSHDatabase
from app.operations import OperationService, plots_are_adjacent

# These fixtures start operations on bare maps with no Mission Bank.
OperationService.require_mission = False


class OperationServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp_dir.name) / "operations.sqlite3")
        self.admin_id = self.db.create_user(
            "gm", "Game Master", "secure-password-123", rank="AGENTE",
            clearance=5, role="ADMIN"
        )
        self.player_id = self.db.create_user(
            "player", "Player One", "secure-password-456", rank="AGENTE"
        )
        self.service = OperationService(self.db)
        self.service.save_settings({"government_interventions_per_operation": 0}, self.admin_id)
        self.plot_ids = [
            self.service.create_plot("Base", [(10, 10), (30, 10), (30, 30), (10, 30)], self.admin_id),
            self.service.create_plot("North", [(30, 10), (50, 10), (50, 30), (30, 30)], self.admin_id),
            self.service.create_plot("East", [(50, 10), (70, 10), (70, 30), (50, 30)], self.admin_id),
        ]
        self.service.set_owner(self.plot_ids[0], "LSH", self.admin_id)
        self.service.set_owner(self.plot_ids[2], "ENEMY", self.admin_id)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _mission(self, plot_id=None):
        return self.service.create_mission(
            plot_id or self.plot_ids[1],
            "Resgate: Elfo Negro",
            "Possible supernatural creature moved to a warehouse.",
            "MEDIUM",
            "Armed criminals",
            "Invasion squad",
            "Black Chevrolet Astra; armed men",
            "Weapons and vehicles",
            "LOW",
            self.admin_id,
        )

    def test_enemy_registry_and_structured_mission_template_are_snapshotted(self):
        enemy_id = self.service.save_enemy("Homem armado", "ARMED", "Glock 17", "Possible accomplice", self.admin_id)
        template_id = self.service.create_bank_mission(
            "Resgate: Elfo Negro", "Recover the creature", "EXTREME",
            threats="Armed criminals.", recommended_team="Invasion squad",
            intel="Two vehicles seen.", rewards="DATA=2", actor_id=self.admin_id,
            relocation_risk="EXTREME", enemy_ids=[enemy_id], enemy_quantities={enemy_id: 2},
            image_url="https://example.com/mission.png", thumbnail_url="https://example.com/icon.png",
        )
        detail = self.service.bank_mission_details(template_id)
        self.assertEqual(detail["danger"], "EXTREME")
        self.assertEqual(detail["recon_armed_count"], 0)
        self.assertIn('"quantity": 2', detail["enemy_entries_json"])
        self.assertIn("Homem armado", detail["enemy_entries_json"])
        self.assertEqual(detail["image_url"], "https://example.com/mission.png")

    def test_global_template_is_bound_once_and_published_as_auto_recon(self):
        template_id = self.service.create_bank_mission(
            "Global template", "This template can appear on any plot", "MEDIUM",
            actor_id=self.admin_id,
        )
        operation_id = self.service.start_operation("Template assignment", [self.player_id], self.admin_id)
        with self.db.connect() as con:
            bound = con.execute("SELECT id,plot_id FROM map_missions WHERE template_id=? AND active=1", (template_id,)).fetchall()
        self.assertEqual(len(bound), 1)
        mission = self.service.mission_details_for_plot(bound[0]["plot_id"])
        self.assertEqual(mission["title"], "Global template")
        briefing = self.service.operation_briefing_missions(operation_id)
        self.assertTrue(any(row["briefing_type"] == "AUTO" for row in briefing))


    def test_one_global_template_cannot_be_bound_to_multiple_active_plots(self):
        template_id = self.service.create_bank_mission(
            "Unique global template", "Only one live copy", "MEDIUM", actor_id=self.admin_id,
        )
        self.service.start_operation("Single binding", [self.player_id], self.admin_id)
        with self.db.connect() as con:
            bound = con.execute(
                "SELECT id,plot_id,template_id FROM map_missions WHERE template_id=? AND active=1",
                (template_id,),
            ).fetchall()
        self.assertEqual(len(bound), 1)
        self.assertIsNotNone(bound[0]["plot_id"])
        self.assertEqual(bound[0]["template_id"], template_id)

    def test_deleting_palette_color_returns_plots_to_normal_color(self):
        self.service.add_saved_color("Blood", "#aa1122", self.admin_id)
        self.service.add_saved_color("Twin", "#00FF00", self.admin_id)
        self.service.update_plot_details(self.plot_ids[0], "Base", "#AA1122", self.admin_id)
        colors = {row["name"]: row["id"] for row in self.service.saved_colors()}
        result = self.service.delete_saved_color(colors["Blood"], self.admin_id)
        self.assertEqual(result["reset_plots"], 1)
        plot = next(p for p in self.service.list_plots(True, self.admin_id) if p["id"] == self.plot_ids[0])
        self.assertIsNone(plot["custom_color"])

    def test_palette_color_shared_by_two_names_keeps_plots_painted(self):
        self.service.add_saved_color("Blood", "#AA1122", self.admin_id)
        self.service.add_saved_color("Crimson", "#AA1122", self.admin_id)
        self.service.update_plot_details(self.plot_ids[0], "Base", "#AA1122", self.admin_id)
        colors = {row["name"]: row["id"] for row in self.service.saved_colors()}
        self.assertEqual(self.service.delete_saved_color(colors["Blood"], self.admin_id)["reset_plots"], 0)
        plot = next(p for p in self.service.list_plots(True, self.admin_id) if p["id"] == self.plot_ids[0])
        self.assertEqual(plot["custom_color"].upper(), "#AA1122")

    def test_recolouring_a_palette_entry_repaints_its_plots(self):
        self.service.add_saved_color("Blood", "#AA1122", self.admin_id)
        self.service.update_plot_details(self.plot_ids[0], "Base", "#AA1122", self.admin_id)
        result = self.service.add_saved_color("Blood", "#123456", self.admin_id)
        self.assertEqual(result["recoloured_plots"], 1)
        plot = next(p for p in self.service.list_plots(True, self.admin_id) if p["id"] == self.plot_ids[0])
        self.assertEqual(plot["custom_color"].upper(), "#123456")

    def test_typing_indicator_works_across_time_zones(self):
        """Typing stamps are compared as text, so they must all be UTC.

        A Brazil (UTC-3) typist used to look stale to a Florida (UTC-5)
        viewer's freshness check and vice versa.
        """
        from datetime import datetime, timedelta, timezone

        conversation_id = self.service.dm_conversation(self.player_id, self.admin_id)
        brazil = timezone(timedelta(hours=-3))
        real_datetime = datetime

        class BrazilClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return real_datetime.now(tz or brazil)

        with patch("app.operations.datetime", BrazilClock):
            self.service.set_typing(conversation_id, self.player_id, True)
        names = [row["display_name"] for row in self.service.typing_users(conversation_id, self.admin_id)]
        self.assertEqual(names, ["Player One"])
        with self.db.connect() as con:
            stamp = con.execute(
                "SELECT updated_at FROM typing_presence WHERE user_id=?", (self.player_id,)
            ).fetchone()[0]
        self.assertTrue(stamp.endswith("+00:00"), stamp)
        self.service.set_typing(conversation_id, self.player_id, False)
        self.assertEqual(self.service.typing_users(conversation_id, self.admin_id), [])

    def test_direct_message_conversation_includes_other_user_id_for_presence(self):
        conversation_id = self.service.dm_conversation(self.player_id, self.admin_id)
        rows = self.service.conversations(self.player_id)
        direct = next(row for row in rows if int(row["id"]) == conversation_id)
        self.assertEqual(int(direct["dm_user_id"]), self.admin_id)
        self.assertEqual(direct["dm_name"], "Game Master")

    def test_conversation_unread_count_and_read_marker(self):
        conversation_id = self.service.dm_conversation(self.player_id, self.admin_id)
        self.service.send_message(conversation_id, self.admin_id, "First unread")
        self.service.send_message(conversation_id, self.player_id, "Own message")
        self.service.send_message(conversation_id, self.admin_id, "Second unread")

        unread = self.service.conversation_unread_summaries(self.player_id)
        self.assertEqual(unread[conversation_id]["unread_count"], 2)
        self.assertIsNotNone(unread[conversation_id]["latest_unread_at"])

        self.service.mark_conversation_read(conversation_id, self.player_id)
        self.assertEqual(
            self.service.conversation_unread_summaries(self.player_id)[conversation_id]["unread_count"],
            0,
        )
        self.service.send_message(conversation_id, self.admin_id, "New unread")
        self.assertEqual(
            self.service.conversation_unread_summaries(self.player_id)[conversation_id]["unread_count"],
            1,
        )

    def test_latest_message_time_is_the_newest_message_in_mixed_time_zones(self):
        # Brazil wrote first (09:12 UTC), Florida answered (09:30 UTC): as text
        # '06:12-03:00' > '05:30-04:00', so the older message was shown as the latest.
        conversation_id = self.service.dm_conversation(self.player_id, self.admin_id)
        first = self.service.send_message(conversation_id, self.admin_id, "Brazil")
        second = self.service.send_message(conversation_id, self.admin_id, "Florida")
        with self.db.connect() as con:
            con.execute("UPDATE user_messages SET created_at=? WHERE id=?", ("2026-11-18T06:12:00-03:00", first))
            con.execute("UPDATE user_messages SET created_at=? WHERE id=?", ("2026-11-18T05:30:00-04:00", second))
        unread = self.service.conversation_unread_summaries(self.player_id)[conversation_id]
        self.assertEqual(unread["latest_unread_at"], "2026-11-18T05:30:00-04:00")
        row = next(r for r in self.service.conversations(self.player_id) if int(r["id"]) == conversation_id)
        self.assertEqual(row["last_message_at"], "2026-11-18T05:30:00-04:00")

    def test_new_squad_member_does_not_inherit_older_messages_as_unread(self):
        recruit_id = self.db.create_user(
            "recruit", "New Recruit", "secure-password-789", rank="AGENTE"
        )
        squad_id = self.service.create_squad(
            "Night Shift", self.admin_id, [self.player_id], self.player_id
        )
        with self.db.connect() as con:
            conversation_id = int(con.execute(
                "SELECT id FROM message_conversations WHERE squad_id=?",
                (squad_id,),
            ).fetchone()["id"])
        self.service.send_message(conversation_id, self.player_id, "Earlier briefing")
        self.service.request_squad_join(squad_id, recruit_id, "Requesting squad access.")
        with self.db.connect() as con:
            request_id = int(con.execute(
                "SELECT id FROM squad_join_requests WHERE squad_id=? AND user_id=?",
                (squad_id, recruit_id),
            ).fetchone()["id"])
        self.service.respond_squad_join(request_id, self.admin_id, True)

        unread = self.service.conversation_unread_summaries(recruit_id)
        self.assertEqual(unread[conversation_id]["unread_count"], 0)
        self.service.send_message(conversation_id, self.player_id, "New update")
        self.assertEqual(
            self.service.conversation_unread_summaries(recruit_id)[conversation_id]["unread_count"],
            1,
        )

    def test_presence_heartbeat_marks_user_online_then_offline(self):
        self.assertNotIn(self.player_id, self.service.online_user_ids())
        self.service.mark_online(self.player_id)
        self.assertIn(self.player_id, self.service.online_user_ids())
        self.service.mark_offline(self.player_id)
        self.assertNotIn(self.player_id, self.service.online_user_ids())

    def test_plot_color_customization_is_restricted_to_conquered_lsh_plots(self):
        with self.assertRaises(PermissionError):
            self.service.update_plot_details(self.plot_ids[1], "North", "#123456", self.admin_id)
        self.service.update_plot_details(self.plot_ids[0], "Base", "#123456", self.admin_id)
        plot = next(row for row in self.service.list_plots(include_unrevealed=True) if row["id"] == self.plot_ids[0])
        self.assertEqual(plot["custom_color"], "#123456")

    def test_npc_can_be_selected_as_operation_leader(self):
        self.service.set_npc_points("Field Commander", 3, self.admin_id)
        npc_id = next(row["id"] for row in self.service.npc_point_balances() if row["name"] == "Field Commander")
        operation_id = self.service.start_operation("NPC command", [self.player_id], self.admin_id, leader_npc_id=npc_id)
        active = self.service.active_operation()
        self.assertEqual(active["id"], operation_id)
        self.assertEqual(active["leader_npc"]["display_name"], "Field Commander")

    def test_plot_adjacency_detects_shared_and_nearby_edges(self):
        self.assertTrue(plots_are_adjacent(
            [(10, 10), (20, 10), (20, 20), (10, 20)],
            [(20, 10), (30, 10), (30, 20), (20, 20)],
        ))
        self.assertTrue(plots_are_adjacent(
            [(10, 10), (20, 10), (20, 20), (10, 20)],
            [(22, 10), (32, 10), (32, 20), (22, 20)],
        ))
        self.assertFalse(plots_are_adjacent(
            [(10, 10), (20, 10), (20, 20), (10, 20)],
            [(40, 10), (50, 10), (50, 20), (40, 20)],
        ))

    def test_manual_adjacency_allows_recon_when_geometry_is_not_adjacent(self):
        far_plot = self.service.create_plot(
            "Far plot", [(100, 100), (120, 100), (120, 120), (100, 120)], self.admin_id
        )
        self.service.set_manual_adjacency(far_plot, self.plot_ids[0], self.admin_id)
        self._mission(far_plot)
        self.service.start_operation("Manual adjacency", [self.player_id], self.admin_id)
        result = self.service.recon(far_plot, self.player_id)
        self.assertTrue(result["queued"])

    def test_structured_mission_rewards_are_granted_to_present_players_once(self):
        self.service.create_mission(
            self.plot_ids[1], "Data Recovery", "Recover the archive", "LOW",
            rewards="RESOURCES=5;DATA=3", actor_id=self.admin_id,
        )
        self.service.start_operation("Reward operation", [self.player_id], self.admin_id)
        # The operation start may system-recon the adjacent mission; if not, do a manual recon.
        try:
            result = self.service.complete_mission(self.plot_ids[1], self.admin_id, True)
        except ValueError as exc:
            if "Recon the mission" not in str(exc):
                raise
            self.service.recon(self.plot_ids[1], self.player_id)
            result = self.service.complete_mission(self.plot_ids[1], self.admin_id, True)
        self.assertTrue(result["success"])
        balance = self.service.economy_balances(self.player_id)
        self.assertEqual((balance["resources_balance"], balance["data_balance"]), (5, 3))
        self.assertEqual(self.service.unread_notification_count(self.player_id), 1)
        with self.assertRaisesRegex(ValueError, "already been completed"):
            self.service.complete_mission(self.plot_ids[1], self.admin_id, True)
        balance = self.service.economy_balances(self.player_id)
        self.assertEqual((balance["resources_balance"], balance["data_balance"]), (5, 3))

    def test_manual_recon_costs_one_bp_while_automatic_recon_is_free(self):
        self.service.create_plot("Northwest", [(0, 10), (10, 10), (10, 30), (0, 30)], self.admin_id)
        auto_id = self.service.create_bank_mission("Auto cost mission", "Automatic", "LOW", actor_id=self.admin_id)
        manual_id = self.service.create_bank_mission("Manual cost mission", "Manual", "LOW", actor_id=self.admin_id)
        self.service.start_operation("Recon cost rules", [self.player_id], self.admin_id,
                                     auto_mission_template_id=auto_id, manual_mission_template_id=manual_id)
        active = self.service.active_operation(self.player_id)
        auto_plot_id = active["system_mission"]["plot_id"]
        with patch("app.operations.random.randrange", return_value=99):
            automatic = self.service.recon(auto_plot_id, self.player_id, manual=False)
        self.assertEqual(automatic["cost"], 0)
        manual = self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        self.assertEqual(manual["cost"], 1)
        self.assertIsNone(manual["mission_title"])
        self.assertTrue(manual["pending_next_operation"])
        self.assertNotIn("Manual cost mission", [m["title"] for m in self.service.operation_briefing_missions(active["id"])])
        self.assertEqual(self.service.point_balances()[0]["balance"], 0)
        self.service.close_operation(self.admin_id)
        next_operation = self.service.start_operation("Manual cost next operation", [self.player_id], self.admin_id)
        self.assertIn("Manual cost mission", [m["title"] for m in self.service.operation_briefing_missions(next_operation)])

    def test_unspent_player_points_expire_when_operation_closes(self):
        self.service.start_operation("Point expiry", [self.player_id], self.admin_id)
        self.assertEqual(self.service.point_balances()[0]["balance"], 1)
        self.service.set_npc_points("Test NPC", 4, self.admin_id)
        self.service.close_operation(self.admin_id)
        self.assertEqual(self.service.point_balances()[0]["balance"], 0)
        # NPC balances are explicitly configured by the GM and are not player BP awards.
        self.assertEqual(self.service.npc_point_balances()[0]["balance"], 4)

    def test_new_operation_resets_legacy_unspent_points_before_award(self):
        with self.db.connect() as con:
            con.execute(
                "INSERT INTO operation_points(user_id,balance) VALUES(?,7) "
                "ON CONFLICT(user_id) DO UPDATE SET balance=7",
                (self.player_id,),
            )
        self.service.start_operation("No carryover", [self.player_id], self.admin_id)
        self.assertEqual(self.service.point_balances()[0]["balance"], 1)

    def test_start_operation_rejects_second_active_operation(self):
        self.service.start_operation("First operation", [self.player_id], self.admin_id)
        with self.assertRaisesRegex(ValueError, "Close the active operation"):
            self.service.start_operation("Duplicate operation", [self.player_id], self.admin_id)

    def test_operation_needs_a_mission_to_start(self):
        OperationService.require_mission = True
        try:
            self.assertIn("Mission Bank is empty", self.service.operation_start_blocker())
            with self.assertRaisesRegex(ValueError, "Mission Bank is empty"):
                self.service.start_operation("No mission", [self.player_id], self.admin_id)
            # Nothing of the refused start is kept.
            self.assertIsNone(self.service.active_operation(self.admin_id))
            self.service.create_bank_mission("Galpão", "Investigate", "LOW", actor_id=self.admin_id)
            self.assertIsNone(self.service.operation_start_blocker())
            self.service.start_operation("With mission", [self.player_id], self.admin_id)
            self.assertIsNotNone(self.service.active_operation(self.player_id)["system_mission"])
            self.assertIn("Close the active operation", self.service.operation_start_blocker())
        finally:
            OperationService.require_mission = False

    def test_operation_refused_when_no_plot_can_take_the_mission(self):
        OperationService.require_mission = True
        try:
            self.service.set_owner(self.plot_ids[1], "ENEMY", self.admin_id)
            self.service.create_bank_mission("Galpão", "Investigate", "LOW", actor_id=self.admin_id)
            with self.assertRaisesRegex(ValueError, "No mission can be placed"):
                self.service.start_operation("Blocked", [self.player_id], self.admin_id)
            self.assertIsNone(self.service.active_operation(self.admin_id))
        finally:
            OperationService.require_mission = False

    def test_new_plot_names_are_sequential_numbers(self):
        self.assertEqual(self.service.next_plot_name(), "1")
        self.service.create_plot(
            self.service.next_plot_name(),
            [(100, 100), (120, 100), (120, 120), (100, 120)],
            self.admin_id,
        )
        self.assertEqual(self.service.next_plot_name(), "2")

    def test_recon_report_is_available_for_completion_and_carries_forward(self):
        self.service.create_bank_mission(
            "Resgate: Elfo Negro", "Possible supernatural creature moved to a warehouse.", "MEDIUM",
            threats="Armed criminals", recommended_team="Invasion squad",
            intel="Black Chevrolet Astra; armed men", rewards="Weapons and vehicles",
            actor_id=self.admin_id,
        )
        self.service.start_operation("Friday session", [self.player_id], self.admin_id)
        auto_plot_id = self.service.active_operation(self.player_id)["system_mission"]["plot_id"]
        plot = next(plot for plot in self.service.list_plots() if plot["id"] == auto_plot_id)
        self.assertTrue(plot["mission"]["revealed"])
        self.assertEqual(plot["mission"]["title"], "Resgate: Elfo Negro")
        with patch("app.operations.random.randrange", return_value=99):
            result = self.service.recon(auto_plot_id, self.player_id)
        self.assertTrue(result["queued"])
        self.assertEqual(result["cost"], 0)
        plot = next(plot for plot in self.service.list_plots() if plot["id"] == auto_plot_id)
        self.assertTrue(plot["mission"]["revealed"])
        self.assertEqual(plot["mission"]["title"], "Resgate: Elfo Negro")
        self.assertEqual(self.service.point_balances()[0]["balance"], 1)
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            self.service.start_operation("Next session", [self.player_id], self.admin_id)
        plot = next(
            plot for plot in self.service.list_plots() if plot["id"] == self.plot_ids[1]
        )
        self.assertTrue(plot["mission"]["revealed"])
        self.assertEqual(plot["mission"]["title"], "Resgate: Elfo Negro")
        self.assertEqual(plot["mission"]["intel_level"], "AUTO")

    def test_manual_mission_recon_does_not_reveal_enemy_faction_and_carries_mission_forward(self):
        self.service.set_owner(self.plot_ids[1], "LSH", self.admin_id)
        self.service.create_plot("Northwest", [(0, 10), (10, 10), (10, 30), (0, 30)], self.admin_id)
        self.service.create_plot("North Upper", [(10, 30), (30, 30), (30, 50), (10, 50)], self.admin_id)
        auto_template = self.service.create_bank_mission("Automatic mission", "Auto", "LOW", actor_id=self.admin_id)
        manual_template = self.service.create_bank_mission(
            "Resgate: Elfo Negro", "Possible supernatural creature moved to a warehouse.", "MEDIUM",
            intel="Black Chevrolet Astra; armed men", rewards="Weapons and vehicles", actor_id=self.admin_id,
        )
        enemy_plot = next(
            plot for plot in self.service.list_plots()
            if plot["id"] == self.plot_ids[2]
        )
        self.assertEqual(enemy_plot["owner"], "NEUTRAL")
        gm_plot = next(
            plot for plot in self.service.list_plots(include_unrevealed=True)
            if plot["id"] == self.plot_ids[2]
        )
        self.assertEqual(gm_plot["owner"], "ENEMY")
        self.service.save_settings({"manual_recon_cost": 1}, self.admin_id)
        self.service.start_operation(
            "Friday session", [self.player_id], self.admin_id,
            auto_mission_template_id=auto_template, manual_mission_template_id=manual_template,
        )
        with patch("app.operations.random.randrange", return_value=99):
            result = self.service.recon(self.plot_ids[2], self.player_id, manual=True)
        self.assertTrue(result["queued"])
        enemy_plot = next(
            plot for plot in self.service.list_plots()
            if plot["id"] == self.plot_ids[2]
        )
        self.assertEqual(enemy_plot["owner"], "NEUTRAL")

        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            self.service.start_operation("Next session", [self.player_id], self.admin_id)
        mission_plot = next(
            plot for plot in self.service.list_plots()
            if plot.get("mission") and plot["mission"].get("title") == "Resgate: Elfo Negro"
        )
        self.assertEqual(mission_plot["owner"], "NEUTRAL")
        mission = mission_plot["mission"]
        self.assertEqual(mission["intel_level"], "MANUAL")
        self.assertEqual(mission["intel"], "Black Chevrolet Astra; armed men")
        self.assertEqual(mission["rewards"], "Weapons and vehicles")

    def test_mission_relocation_risk_advances_each_operation_and_can_relocate(self):
        self.service.create_plot("Northwest", [(0, 10), (10, 10), (10, 30), (0, 30)], self.admin_id)
        self._mission()
        with patch("app.operations.random.randrange", return_value=99):
            self.service.start_operation("First session", [self.player_id], self.admin_id)
        mission = next(
            plot["mission"] for plot in self.service.list_plots(include_unrevealed=True)
            if plot["id"] == self.plot_ids[1]
        )
        self.assertEqual(mission["relocation_risk"], "LOW")
        for title, expected in (("Second", "MEDIUM"), ("Third", "HIGH")):
            self.service.close_operation(self.admin_id)
            with patch("app.operations.random.randrange", return_value=99):
                self.service.start_operation(title, [self.player_id], self.admin_id)
            mission = next(
                plot["mission"] for plot in self.service.list_plots(include_unrevealed=True)
                if plot["id"] == self.plot_ids[1]
            )
            self.assertEqual(mission["relocation_risk"], expected)
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=0):
            self.service.start_operation("Final", [self.player_id], self.admin_id)
        with self.db.connect() as con:
            relocated = con.execute(
                "SELECT m.plot_id,p.owner,m.last_relocation_operation_id FROM map_missions m "
                "JOIN map_plots p ON p.id=m.plot_id WHERE m.title='Resgate: Elfo Negro' AND m.active=1"
            ).fetchall()
        self.assertEqual(len(relocated), 1)
        self.assertNotEqual(int(relocated[0]["plot_id"]), self.plot_ids[1])
        self.assertEqual(relocated[0]["owner"], "NEUTRAL")
        self.assertEqual(int(relocated[0]["last_relocation_operation_id"]), self.service.active_operation(self.player_id)["id"])

    def test_admin_can_assign_npc_points_and_plot_name_and_color(self):
        self.service.set_npc_points("Field Contact", 0, self.admin_id)
        self.service.set_npc_points("Field Contact", 7, self.admin_id)
        npc = self.service.npc_point_balances()[0]
        self.assertEqual((npc["name"], npc["balance"]), ("Field Contact", 7))
        self.service.set_owner(self.plot_ids[1], "LSH", self.admin_id)
        self.service.update_plot_details(
            self.plot_ids[1], "North District", "#FF69B4", self.admin_id
        )
        plot = next(
            plot for plot in self.service.list_plots(include_unrevealed=True)
            if plot["id"] == self.plot_ids[1]
        )
        self.assertEqual(plot["name"], "North District")
        self.assertEqual(plot["custom_color"], "#FF69B4")

    def test_plot_rename_rejects_case_insensitive_duplicate_with_clear_error(self):
        with self.assertRaisesRegex(ValueError, "case-insensitive"):
            self.service.update_plot_details(
                self.plot_ids[1], "bAsE", "", self.admin_id
            )

    def test_unused_plot_can_be_deleted_and_its_adjacency_is_removed(self):
        far_plot = self.service.create_plot(
            "Temporary", [(100, 100), (120, 100), (120, 120), (100, 120)], self.admin_id
        )
        self.service.set_manual_adjacency(far_plot, self.plot_ids[0], self.admin_id)
        self.service.delete_plot(far_plot, self.admin_id)
        self.assertNotIn(
            far_plot,
            [plot["id"] for plot in self.service.list_plots(include_unrevealed=True)],
        )
        self.assertNotIn(far_plot, self.service.manual_adjacency(self.plot_ids[0]))

    def test_plot_with_mission_cannot_be_deleted_to_preserve_history(self):
        self._mission(self.plot_ids[1])
        with self.assertRaisesRegex(ValueError, "map missions"):
            self.service.delete_plot(self.plot_ids[1], self.admin_id)
        self.assertTrue(any(
            plot["id"] == self.plot_ids[1]
            for plot in self.service.list_plots(include_unrevealed=True)
        ))

    def test_only_operation_attendees_can_see_operation_intel(self):
        spectator_id = self.db.create_user(
            "spectator", "Spectator", "secure-password-789", rank="AGENTE"
        )
        self.service.set_owner(self.plot_ids[1], "LSH", self.admin_id)
        self.service.create_plot("Northwest", [(0, 10), (10, 10), (10, 30), (0, 30)], self.admin_id)
        self.service.create_plot("Southwest", [(0, 30), (10, 30), (10, 50), (0, 50)], self.admin_id)
        auto_id = self.service.create_bank_mission(
            "Attendee automatic", "Automatic briefing", "LOW", actor_id=self.admin_id,
        )
        manual_id = self.service.create_bank_mission(
            "Attendee manual intel", "Confidential manual briefing", "LOW", actor_id=self.admin_id,
        )
        self.service.save_settings({"manual_recon_cost": 1}, self.admin_id)
        self.service.start_operation("Friday session", [self.player_id], self.admin_id,
                                     auto_mission_template_id=auto_id, manual_mission_template_id=manual_id)
        with patch("app.operations.random.randrange", return_value=99):
            self.service.recon(self.plot_ids[2], self.player_id, manual=True)
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            self.service.start_operation("Next session", [self.player_id], self.admin_id)

        attendee_plot = next(
            plot for plot in self.service.list_plots(viewer_id=self.player_id)
            if plot.get("mission") and plot["mission"].get("title") == "Attendee manual intel"
        )
        spectator_plot = next(
            plot for plot in self.service.list_plots(viewer_id=spectator_id)
            if plot["id"] == attendee_plot["id"]
        )
        self.assertEqual(attendee_plot["owner"], "NEUTRAL")
        self.assertEqual(attendee_plot["mission"]["intel_level"], "MANUAL")
        self.assertEqual(spectator_plot["owner"], "NEUTRAL")
        self.assertFalse(spectator_plot["mission"]["revealed"])
        self.assertFalse(self.service.active_operation(spectator_id)["present"])

    def test_manual_recon_can_allocate_a_mission_added_after_operation_started(self):
        self.service.start_operation("Manual mission added mid-operation", [self.player_id], self.admin_id)
        template_id = self.service.create_bank_mission(
            "Added mid-operation", "New intel should be usable immediately", "LOW", actor_id=self.admin_id
        )
        status = self.service.manual_recon_availability(self.player_id, self.plot_ids[1])
        self.assertTrue(status["available"])
        result = self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        self.assertTrue(result["queued"])
        with self.db.connect() as con:
            bound = con.execute(
                "SELECT id,plot_id,template_id FROM map_missions WHERE active=1 AND template_id=?",
                (template_id,),
            ).fetchone()
        self.assertIsNone(bound, "manual mission creation is deferred until the next operation")
        self.assertTrue(self.service.active_operation(self.player_id)["manual_recon_done"])
        self.assertNotIn("Added mid-operation", {
            row["title"] for row in self.service.operation_briefing_missions(
                self.service.active_operation()["id"]
            )
        })
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            next_operation = self.service.start_operation("Manual added next op", [self.player_id], self.admin_id)
        self.assertIn("Added mid-operation", {
            row["title"] for row in self.service.operation_briefing_missions(next_operation)
        })

    def test_recon_on_a_plot_whose_mission_just_relocated_there_doesnt_crash(self):
        # The mission that relocated here this operation is skipped by recon,
        # which then tried to create a 2nd mission on the plot: a raw
        # "UNIQUE constraint failed" error for the player.
        self.service.create_bank_mission("Spare", "s", "LOW", actor_id=self.admin_id)
        operation = self.service.start_operation("Op", [self.player_id], self.admin_id)
        self.service.create_bank_mission("Another", "a", "LOW", actor_id=self.admin_id)   # one recon could use
        with self.db.connect() as con:      # the mission on North arrived by relocation this operation
            con.execute("UPDATE map_missions SET last_relocation_operation_id=? WHERE plot_id=? AND active=1",
                        (operation, self.plot_ids[1]))
        with self.assertRaisesRegex(ValueError, "nothing new"):
            self.service.recon(self.plot_ids[1], self.player_id, manual=False)
        with self.db.connect() as con:
            count = con.execute("SELECT COUNT(*) FROM map_missions WHERE plot_id=? AND active=1",
                                (self.plot_ids[1],)).fetchone()[0]
        self.assertEqual(count, 1)

    def test_a_paid_manual_recon_still_finds_a_mission_when_its_template_was_deleted(self):
        # The GM deleted the operation's manual template after a player paid
        # 1 BP for the manual recon: the next operation created nothing.
        self.service.create_plot("South", [(10, 30), (30, 30), (30, 50), (10, 50)], self.admin_id)   # room for it
        auto = self.service.create_bank_mission("Auto", "a", "LOW", actor_id=self.admin_id)
        manual = self.service.create_bank_mission("Manual", "m", "LOW", actor_id=self.admin_id)
        self.service.create_bank_mission("Spare", "s", "LOW", actor_id=self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            self.service.start_operation("Op1", [self.player_id], self.admin_id,
                                         auto_mission_template_id=auto, manual_mission_template_id=manual)
        plot = next(p["id"] for p in self.service.list_plots(viewer_id=self.player_id)
                    if self.service.manual_recon_availability(self.player_id, p["id"])["available"])
        self.service.recon(plot, self.player_id, manual=True)
        self.service.delete_bank_mission(manual, self.admin_id)
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            self.service.start_operation("Op2", [self.player_id], self.admin_id)
        with self.db.connect() as con:
            found = con.execute(
                "SELECT m.title FROM map_missions m JOIN map_mission_intel i ON i.mission_id=m.id "
                "WHERE m.active=1 AND i.recon_type='MANUAL'").fetchall()
        self.assertEqual([row["title"] for row in found], ["Spare"])

    def test_faction_recon_can_find_enemy_without_a_mission_and_does_not_carry_over(self):
        self.service.set_owner(self.plot_ids[1], "LSH", self.admin_id)
        self.service.start_operation("Friday session", [self.player_id], self.admin_id)
        result = self.service.faction_recon("ENEMY", self.player_id)
        self.assertEqual(result["faction"], "ENEMY")
        self.assertEqual(result["cost"], 1)
        revealed = next(
            plot for plot in self.service.list_plots(viewer_id=self.player_id)
            if plot["id"] == self.plot_ids[2]
        )
        self.assertEqual(revealed["owner"], "ENEMY")
        self.service.close_operation(self.admin_id)
        self.service.start_operation("Next session", [self.player_id], self.admin_id)
        hidden = next(
            plot for plot in self.service.list_plots(viewer_id=self.player_id)
            if plot["id"] == self.plot_ids[2]
        )
        self.assertEqual(hidden["owner"], "NEUTRAL")

    def test_automatic_government_placements_never_select_enemy_territory(self):
        self.service.save_settings({"government_interventions_per_operation": 4}, self.admin_id)
        operation_id = self.service.start_operation(
            "Faction eligibility", [self.player_id], self.admin_id
        )
        with self.service.db.connect() as connection:
            placed_ids = {
                row["plot_id"] for row in connection.execute(
                    "SELECT plot_id FROM government_interventions WHERE operation_id=?",
                    (operation_id,),
                ).fetchall()
            }
        self.assertNotIn(self.plot_ids[2], placed_ids)
        self.assertNotIn(self.plot_ids[0], placed_ids)

    def test_conquest_spends_points_and_records_gm_success(self):
        self.service.save_settings({"conquer_cost": 1}, self.admin_id)
        self._mission()
        self.service.start_operation("Friday session", [self.player_id], self.admin_id)
        self.service.complete_mission(self.plot_ids[1], self.admin_id, True)
        # Conquest is guaranteed after admin completion; legacy false outcomes are ignored.
        outcome = self.service.perform_territory_action(
            self.plot_ids[1], self.player_id, "CONQUER", False
        )
        self.assertTrue(outcome["success"])
        self.assertEqual(outcome["owner"], "LSH")
        self.assertEqual(self.service.point_balances()[0]["balance"], 0)
        north = next(plot for plot in self.service.list_plots() if plot["id"] == self.plot_ids[1])
        self.assertEqual(north["owner"], "LSH")

    def test_conquering_completed_mission_preserves_current_government_intervention(self):
        self.service.save_settings(
            {"government_interventions_per_operation": 1}, self.admin_id
        )
        self._mission()
        with patch("app.operations.random.shuffle", side_effect=lambda rows: None):
            operation_id = self.service.start_operation(
                "Intervention and mission", [self.player_id], self.admin_id
            )
        with self.service.db.connect() as connection:
            target = connection.execute(
                "SELECT plot_id FROM government_interventions WHERE operation_id=?",
                (operation_id,),
            ).fetchone()
            connection.execute(
                "UPDATE operation_points SET balance=3 WHERE user_id=?",
                (self.player_id,),
            )
        self.assertEqual(int(target["plot_id"]), self.plot_ids[1])
        self.service.recon(self.plot_ids[1], self.player_id)
        self.service.faction_recon("GOVERNMENT", self.player_id)
        self.service.complete_mission(self.plot_ids[1], self.admin_id)
        self.service.perform_territory_action(
            self.plot_ids[1], self.player_id, "CONQUER"
        )

        plot = next(
            row for row in self.service.list_plots(viewer_id=self.player_id)
            if int(row["id"]) == self.plot_ids[1]
        )
        with self.service.db.connect() as connection:
            intervention = connection.execute(
                "SELECT 1 FROM government_interventions WHERE operation_id=? AND plot_id=?",
                (operation_id, self.plot_ids[1]),
            ).fetchone()
        self.assertIsNotNone(intervention)
        self.assertEqual(plot["owner"], "GOVERNMENT")
        self.assertEqual(plot["actual_owner"], "GOVERNMENT")

    def test_defense_requires_lsh_plot_adjacent_to_enemy_or_government(self):
        self.service.set_owner(self.plot_ids[1], "LSH", self.admin_id)
        self.service.start_operation("Friday session", [self.player_id], self.admin_id)
        result = self.service.perform_territory_action(
            self.plot_ids[1], self.player_id, "DEFEND", False
        )
        self.assertFalse(result["success"])
        self.assertEqual(result["owner"], "LSH")
        self.assertEqual(self.service.point_balances()[0]["balance"], 0)

    def test_government_intervention_randomly_claims_neutral_adjacent_plot(self):
        self.service.set_owner(self.plot_ids[2], "GOVERNMENT", self.admin_id)
        self.service.save_settings({"government_interventions_per_operation": 2}, self.admin_id)
        with patch("app.operations.random.shuffle", side_effect=lambda rows: None):
            self.service.start_operation("Friday session", [self.player_id], self.admin_id)
        plots = self.service.government_intervention(self.admin_id)
        # Interventions may target neutral plots only, never already government-owned plots.
        self.assertEqual(len(plots), 1)
        north = next(plot for plot in self.service.list_plots(include_unrevealed=True)
                     if plot["id"] == self.plot_ids[1])
        self.assertEqual(north["owner"], "GOVERNMENT")

    def test_mission_bank_is_reusable_and_auto_recon_assigns_adjacent_mission(self):
        self.service.create_bank_mission(
            "Bank rescue", "Find the missing contact.", "HIGH",
            "Hostile crew", "Two operatives", "Last seen near depot", "Safehouse access",
            self.admin_id,
        )
        operation_id = self.service.start_operation(
            "Bank operation", [self.player_id], self.admin_id
        )
        active = self.service.active_operation(self.player_id)
        self.assertEqual(active["id"], operation_id)
        self.assertEqual(active["system_mission"]["title"], "Bank rescue")
        self.assertEqual(len(self.service.mission_bank()), 1)
        north = next(plot for plot in self.service.list_plots(viewer_id=self.player_id)
                     if plot["id"] == self.plot_ids[1])
        self.assertTrue(north["mission"]["system_recon"])
        self.assertEqual(north["mission"]["intel_level"], "AUTO")

    def test_faction_recon_reveals_current_government_intervention(self):
        self.service.save_settings({"government_interventions_per_operation": 1}, self.admin_id)
        with patch("app.operations.random.shuffle", side_effect=lambda rows: None):
            self.service.start_operation("Government search", [self.player_id], self.admin_id)
        north = next(plot for plot in self.service.list_plots(viewer_id=self.player_id)
                     if plot["id"] == self.plot_ids[1])
        self.assertEqual(north["owner"], "NEUTRAL")
        # Nothing in a player's data gives the hidden owner away.
        self.assertEqual(north["actual_owner"], "NEUTRAL")
        self.assertNotIn("intervention_plot_id", north)
        enemy = next(plot for plot in self.service.list_plots(viewer_id=self.player_id)
                     if plot["id"] == self.plot_ids[2])
        self.assertEqual((enemy["owner"], enemy["actual_owner"]), ("NEUTRAL", "NEUTRAL"))
        gm_north = next(plot for plot in self.service.list_plots(True, self.admin_id)
                        if plot["id"] == self.plot_ids[1])
        self.assertEqual(gm_north["actual_owner"], "GOVERNMENT")                 # the GM still sees it
        self.service.faction_recon("GOVERNMENT", self.player_id)
        north = next(plot for plot in self.service.list_plots(viewer_id=self.player_id)
                     if plot["id"] == self.plot_ids[1])
        self.assertEqual(north["owner"], "GOVERNMENT")
        with self.service.db.connect() as con:                                # 1 BP left
            con.execute("UPDATE operation_points SET balance=1 WHERE user_id=?", (self.player_id,))
        with self.assertRaisesRegex(ValueError, "already revealed"):
            self.service.faction_recon("GOVERNMENT", self.player_id)          # nothing new to see
        balance = next(row["balance"] for row in self.service.point_balances(self.player_id)
                       if row["id"] == self.player_id)
        self.assertEqual(balance, 1)                                           # not charged

    def test_interventions_rotate_when_enough_plots_exist_and_stay_hidden(self):
        self.service.create_plot(
            "Extra neutral A", [(100, 100), (120, 100), (120, 120), (100, 120)], self.admin_id
        )
        self.service.create_plot(
            "Extra neutral B", [(140, 100), (160, 100), (160, 120), (140, 120)], self.admin_id
        )
        self.service.save_settings({"government_interventions_per_operation": 1}, self.admin_id)
        self.service.save_settings({"manual_recon_cost": 1}, self.admin_id)
        with patch("app.operations.random.shuffle", side_effect=lambda rows: None):
            first_id = self.service.start_operation(
                "First intervention", [self.player_id], self.admin_id
            )
        with self.service.db.connect() as connection:
            first_plot = connection.execute(
                "SELECT plot_id FROM government_interventions WHERE operation_id=?",
                (first_id,),
            ).fetchone()["plot_id"]
        self.assertEqual(self.service.active_operation(self.player_id)["government_plot_ids"], [])
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.shuffle", side_effect=lambda rows: None):
            second_id = self.service.start_operation(
                "Second intervention", [self.player_id], self.admin_id
            )
        with self.service.db.connect() as connection:
            second_plot = connection.execute(
                "SELECT plot_id FROM government_interventions WHERE operation_id=?",
                (second_id,),
            ).fetchone()["plot_id"]
        self.assertNotEqual(first_plot, second_plot)

    def test_admins_do_not_receive_player_base_points(self):
        self.service.start_operation(
            "GM and players", [self.admin_id, self.player_id], self.admin_id
        )
        self.assertEqual([row["id"] for row in self.service.point_balances()], [self.player_id])
        balances = {row["id"]: row["balance"] for row in self.service.point_balances()}
        self.assertEqual(balances[self.player_id], 1)

    def test_moon_operator_gets_player_bp_without_revealing_identity_to_other_viewers(self):
        moon_id = self.db.create_user(
            "moon", "Moon Operator", "moon-secure-password-123", rank="AGENTE", role="MOON", clearance=5,
        )
        self.service.start_operation(
            "Stealth operator test", [self.player_id, moon_id], self.admin_id,
        )
        public_balances = self.service.point_balances()
        self.assertEqual([row["id"] for row in public_balances], [self.player_id])
        moon_balances = self.service.point_balances(moon_id)
        moon_row = next(row for row in moon_balances if row["id"] == moon_id)
        self.assertEqual(moon_row["balance"], 1)
        self.assertNotIn(moon_id, [row["id"] for row in public_balances])

    def test_moon_joining_late_gets_bp_like_at_the_start(self):
        # Approving MOON's join request gave it no BP (every admin role was
        # skipped), unlike START OPERATION, so it stood out from the players.
        moon_id = self.db.create_user(
            "moon", "Moon Operator", "moon-secure-password-123", rank="AGENTE", role="MOON", clearance=5,
        )
        operation_id = self.service.start_operation("Late stealth", [self.player_id], self.admin_id)
        self.service.request_to_join_operation(operation_id, moon_id, "on my way")
        request = self.service.pending_operation_requests(self.admin_id)[0]["id"]
        self.service.respond_operation_request(request, self.admin_id, True)
        moon_row = next(row for row in self.service.point_balances(moon_id) if row["id"] == moon_id)
        self.assertEqual(moon_row["balance"], 1)

    def test_operation_briefing_only_shows_auto_manual_recon_and_pending_completed_missions(self):
        auto_template = self.service.create_bank_mission("Briefing auto", "Auto", "LOW", actor_id=self.admin_id)
        manual_template = self.service.create_bank_mission("Briefing manual", "Manual", "MEDIUM", actor_id=self.admin_id)
        self.service.create_plot("Northwest", [(0, 10), (10, 10), (10, 30), (0, 30)], self.admin_id)
        self.service.create_plot("Southwest", [(0, 30), (10, 30), (10, 50), (0, 50)], self.admin_id)
        pending_id = self._mission(self.plot_ids[1])
        operation_id = self.service.start_operation(
            "Filtered briefing", [self.player_id], self.admin_id,
            auto_mission_template_id=auto_template, manual_mission_template_id=manual_template,
        )
        with self.db.connect() as con:
            active = con.execute("SELECT auto_mission_id FROM operations WHERE id=?", (operation_id,)).fetchone()
            self.assertIsNotNone(active["auto_mission_id"])
            con.execute("UPDATE map_missions SET completed_at='2026-10-26T00:00:00+00:00' WHERE id=?", (pending_id,))
        missions = self.service.operation_briefing_missions(operation_id)
        self.assertEqual(sum(row["briefing_type"] == "AUTO" for row in missions), 1)
        self.assertEqual(sum(row["briefing_type"] == "MANUAL" for row in missions), 0)
        self.assertEqual(next(row for row in missions if row["id"] == pending_id)["briefing_type"], "PENDING")
        self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        self.assertEqual(sum(row["briefing_type"] == "AUTO" for row in
                             self.service.operation_briefing_missions(operation_id)), 1)
        self.assertEqual(sum(row["briefing_type"] == "MANUAL" for row in
                             self.service.operation_briefing_missions(operation_id)), 0)
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            next_operation = self.service.start_operation("Filtered briefing next op", [self.player_id], self.admin_id)
        next_missions = self.service.operation_briefing_missions(next_operation)
        self.assertEqual(sum(row["briefing_type"] == "AUTO" for row in next_missions), 1)
        self.assertEqual(sum(row["briefing_type"] == "MANUAL" for row in next_missions), 1)
        self.assertEqual(sum(row["briefing_type"] == "PENDING" for row in next_missions), 1)

    def test_manual_recon_can_only_be_used_once_per_operation_and_stays_in_briefing_until_relocated(self):
        self.service.create_plot("Northwest", [(0, 10), (10, 10), (10, 30), (0, 30)], self.admin_id)
        auto_template = self.service.create_bank_mission("Persistent auto", "Auto", "LOW", actor_id=self.admin_id)
        manual_template = self.service.create_bank_mission("Persistent manual", "Manual", "LOW", actor_id=self.admin_id)
        operation_id = self.service.start_operation(
            "Manual carryover", [self.player_id], self.admin_id,
            auto_mission_template_id=auto_template, manual_mission_template_id=manual_template,
        )
        self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        self.assertTrue(self.service.active_operation(self.player_id)["manual_recon_done"])
        self.assertNotIn("Persistent manual", {
            row["title"] for row in self.service.operation_briefing_missions(operation_id)
        })
        with self.assertRaisesRegex(ValueError, "already been reconned"):
            self.service.recon(self.plot_ids[1], self.player_id, manual=True)

        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            next_operation = self.service.start_operation("Manual still carried", [self.player_id], self.admin_id)
        briefing = self.service.operation_briefing_missions(next_operation)
        carried = next(row for row in briefing if row["title"] == "Persistent manual")
        self.assertEqual(carried["briefing_type"], "MANUAL")
        self.assertTrue(self.service.active_operation(self.player_id)["manual_recon_done"] is False)

    def test_manual_mission_disappears_permanently_when_relocation_succeeds(self):
        self.service.create_plot("Northwest", [(0, 10), (10, 10), (10, 30), (0, 30)], self.admin_id)
        self.service.create_plot("Southwest", [(0, 30), (10, 30), (10, 50), (0, 50)], self.admin_id)
        auto_id = self.service.create_bank_mission("Cycle auto", "Automatic mission", "LOW", actor_id=self.admin_id)
        manual_id = self.service.create_bank_mission("Spent manual", "One-use manual intel", "LOW", actor_id=self.admin_id)
        backup_id = self.service.create_bank_mission("Backup auto", "Alternate automatic mission", "LOW", actor_id=self.admin_id)
        first = self.service.start_operation(
            "Manual lifecycle 1", [self.player_id], self.admin_id,
            auto_mission_template_id=auto_id, manual_mission_template_id=manual_id,
        )
        self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        self.assertEqual([row["briefing_type"] for row in self.service.operation_briefing_missions(first)], ["AUTO"])
        self.assertEqual(sum(plot.get("mission") is not None for plot in
                             self.service.list_plots(include_unrevealed=True, viewer_id=self.admin_id)), 1)
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            second = self.service.start_operation("Manual lifecycle 2", [self.player_id], self.admin_id)
        second_briefing = self.service.operation_briefing_missions(second)
        self.assertEqual(sum(row["briefing_type"] == "AUTO" for row in second_briefing), 1)
        self.assertEqual(sum(row["briefing_type"] == "MANUAL" for row in second_briefing), 1)
        self.assertIn("Spent manual", {row["title"] for row in second_briefing})
        self.assertEqual(sum(plot.get("mission") is not None for plot in
                             self.service.list_plots(include_unrevealed=True, viewer_id=self.admin_id)), 2)
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=0):
            third = self.service.start_operation("Manual lifecycle 3", [self.player_id], self.admin_id)
        third_briefing = self.service.operation_briefing_missions(third)
        self.assertEqual(sum(row["briefing_type"] == "AUTO" for row in third_briefing), 1)
        self.assertFalse(any(row["title"] == "Spent manual" for row in third_briefing))
        with self.db.connect() as con:
            manual_rows = con.execute(
                "SELECT active,template_id FROM map_missions WHERE title='Spent manual' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            bank_entry = con.execute("SELECT id FROM operation_mission_bank WHERE id=?", (manual_id,)).fetchone()
        self.assertEqual(int(manual_rows["active"]), 0)
        self.assertIsNotNone(bank_entry, "Mission Bank templates remain reusable after a placed manual instance relocates away")
        self.assertNotIn("Spent manual", {
            plot["mission"].get("title") for plot in self.service.list_plots(include_unrevealed=True)
            if plot.get("mission")
        })

    def test_gm_can_spend_npc_points_without_being_an_operation_attendee(self):
        self.service.set_npc_points("Field Agent", 1, self.admin_id)
        self.service.save_settings({"conquer_cost": 1}, self.admin_id)
        self._mission()
        self.service.start_operation("NPC operation", [self.player_id], self.admin_id)
        self.service.complete_mission(
            self.plot_ids[1], self.admin_id, True,
            npc_id=self.service.npc_point_balances()[0]["id"],
        )
        npc_id = self.service.npc_point_balances()[0]["id"]
        outcome = self.service.perform_territory_action(
            self.plot_ids[1], self.admin_id, "CONQUER", True, npc_id=npc_id
        )
        self.assertTrue(outcome["success"])
        self.assertEqual(self.service.npc_point_balances()[0]["balance"], 0)
        self.assertEqual(
            self.service.active_operation(self.player_id)["attendees"][0]["balance"], 1
        )

    def test_manual_recon_ping_remains_visible_when_map_is_reopened_in_same_operation(self):
        self.service.create_plot("Southwest", [(10, 30), (30, 30), (30, 50), (10, 50)], self.admin_id)
        auto_id = self.service.create_bank_mission("Ping auto", "Automatic mission", "LOW", actor_id=self.admin_id)
        self.service.create_bank_mission("Ping persistence", "Hidden until next op", "LOW", actor_id=self.admin_id)
        manual_id = self.service.create_bank_mission("Ping manual", "Hidden until next op", "LOW", actor_id=self.admin_id)
        operation_id = self.service.start_operation("Manual ping persistence", [self.player_id], self.admin_id,
                                                    auto_mission_template_id=auto_id,
                                                    manual_mission_template_id=manual_id)
        self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        first = self.service.list_plots(include_unrevealed=False, viewer_id=self.player_id)
        ping_plots = [plot for plot in first if plot.get("mission") and plot["mission"].get("manual_ping")]
        self.assertEqual(len(ping_plots), 0, "the mission is not placed until the next operation")
        # Simulate closing/reopening the map window without closing the operation.
        second = self.service.list_plots(include_unrevealed=False, viewer_id=self.player_id)
        ping_plots_again = [plot for plot in second if plot.get("mission") and plot["mission"].get("manual_ping")]
        self.assertEqual(len(ping_plots_again), 0)
        self.service.close_operation(self.admin_id)
        next_operation = self.service.start_operation("Manual ping appears next op", [self.player_id], self.admin_id)
        ping_plots_next = [plot for plot in self.service.list_plots(include_unrevealed=False, viewer_id=self.player_id)
                           if plot.get("mission") and plot["mission"].get("manual_ping")]
        self.assertEqual(len(ping_plots_next), 1)
        self.assertEqual(sum(row["briefing_type"] == "MANUAL" for row in self.service.operation_briefing_missions(next_operation)), 1)
        self.assertTrue(ping_plots_next[0]["mission"]["revealed"])

    def test_manual_ping_persists_across_operations_until_manual_mission_relocates(self):
        self.service.create_plot("Southwest", [(10, 30), (30, 30), (30, 50), (10, 50)], self.admin_id)
        auto_id = self.service.create_bank_mission("Long-lived auto", "Auto", "LOW", actor_id=self.admin_id)
        manual_id = self.service.create_bank_mission("Long-lived manual", "Manual", "LOW", actor_id=self.admin_id)
        first = self.service.start_operation("Manual ping lifetime 1", [self.player_id], self.admin_id,
                                             auto_mission_template_id=auto_id,
                                             manual_mission_template_id=manual_id)
        self.service.recon(self.plot_ids[1], self.player_id, manual=True)

        def manual_ping_plots():
            return [plot for plot in self.service.list_plots(include_unrevealed=False, viewer_id=self.player_id)
                    if plot.get("mission") and plot["mission"].get("manual_ping")]

        self.assertEqual(len(manual_ping_plots()), 0, "manual recon only queues next-operation preparation")
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            second = self.service.start_operation("Manual ping lifetime 2", [self.player_id], self.admin_id)
        self.assertEqual(len(manual_ping_plots()), 1, "the carried manual mission should remain marked on the map")
        self.assertEqual(sum(row["briefing_type"] == "MANUAL" for row in
                             self.service.operation_briefing_missions(second)), 1)

        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            third = self.service.start_operation("Manual ping lifetime 3", [self.player_id], self.admin_id)
        self.assertEqual(len(manual_ping_plots()), 1, "the ping should not expire just because another operation began")
        self.assertEqual(sum(row["briefing_type"] == "MANUAL" for row in
                             self.service.operation_briefing_missions(third)), 1)

    def test_manual_template_is_available_again_after_placed_instance_relocates(self):
        self.service.create_plot("Northwest", [(0, 10), (10, 10), (10, 30), (0, 30)], self.admin_id)
        auto_id = self.service.create_bank_mission("Cooldown auto", "Auto", "LOW", actor_id=self.admin_id)
        manual_id = self.service.create_bank_mission("Reusable manual template", "Manual", "LOW", actor_id=self.admin_id)
        self.service.start_operation("Manual cooldown 1", [self.player_id], self.admin_id,
                                     auto_mission_template_id=auto_id, manual_mission_template_id=manual_id)
        self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=0):
            next_id = self.service.start_operation("Manual cooldown 2", [self.player_id], self.admin_id)
        briefing = self.service.operation_briefing_missions(next_id)
        self.assertTrue(any(row["title"] == "Reusable manual template" for row in briefing))
        state = self.service.manual_recon_availability(self.player_id, self.plot_ids[1])
        self.assertFalse(state["available"], state)
        self.assertEqual(state["reason"], "EXISTING_MANUAL")

    def test_only_admin_can_complete_mission_and_completion_spends_no_bp(self):
        self._mission()
        self.service.start_operation("Admin completion", [self.player_id], self.admin_id)
        self.service.recon(self.plot_ids[1], self.player_id)
        with self.assertRaises(PermissionError):
            self.service.complete_mission(self.plot_ids[1], self.player_id, True)
        before = self.service.active_operation(self.player_id)["attendees"][0]["balance"]
        result = self.service.complete_mission(self.plot_ids[1], self.admin_id, True)
        after = self.service.active_operation(self.player_id)["attendees"][0]["balance"]
        self.assertTrue(result["success"])
        self.assertEqual(before, after)
        admin_notification = self.service.notifications(self.admin_id)[0]
        self.assertEqual(admin_notification["title"], "Mission completed")
        self.assertIn("Resgate: Elfo Negro", admin_notification["body"])
        self.assertIn("mission history", admin_notification["body"])

    def test_completed_bank_mission_is_archived_and_notified_to_admin(self):
        template_id = self.service.create_bank_mission(
            "Archived rescue", "Recover the missing contact.", "LOW",
            actor_id=self.admin_id,
        )
        self.service.start_operation(
            "Archive completed mission", [self.player_id], self.admin_id,
            auto_mission_template_id=template_id,
        )
        with self.db.connect() as con:
            plot = con.execute(
                "SELECT plot_id FROM map_missions WHERE template_id=? AND active=1",
                (template_id,),
            ).fetchone()
        try:
            self.service.complete_mission(int(plot["plot_id"]), self.admin_id)
        except ValueError as exc:
            if "Recon the mission" not in str(exc):
                raise
            self.service.recon(int(plot["plot_id"]), self.player_id)
            self.service.complete_mission(int(plot["plot_id"]), self.admin_id)

        archived = self.service.bank_mission_details(template_id)
        self.assertTrue(archived["archived_at"])
        self.assertNotIn(
            template_id, {int(row["id"]) for row in self.service.available_mission_bank()}
        )
        self.assertTrue(any(
            "Archived rescue" in row["body"] and "archived for reference" in row["body"]
            for row in self.service.notifications(self.admin_id)
        ))

    def test_squad_clearance_leader_and_squad_membership_requests(self):
        high_clearance = self.db.create_user(
            "squadmaker", "Squad Maker", "secure-password-789", rank="AGENTE", clearance=4
        )
        squad_id = self.service.create_squad(
            "Night Team", high_clearance, [self.player_id], self.player_id
        )
        self.assertEqual(len(self.service.squads(high_clearance)), 1)
        with self.assertRaisesRegex(ValueError, "cannot include its creator"):
            self.service.create_squad("GM Team", self.admin_id, [self.admin_id], self.admin_id)
        self.service.request_squad_join(squad_id, self.admin_id, "Please add me.")
        request = self.service.pending_squad_requests(high_clearance)[0]
        self.service.respond_squad_join(request["id"], high_clearance, True)
        members = self.service.squads(self.admin_id)
        self.assertTrue(members[0]["is_member"])

    def test_squad_leader_is_used_as_operation_leader_by_default(self):
        high_clearance = self.db.create_user(
            "leadercreator", "Leader Creator", "secure-password-777",
            rank="AGENTE", clearance=4,
        )
        squad_id = self.service.create_squad(
            "Recon Team", high_clearance, [self.player_id], self.player_id
        )
        self.service.start_operation(
            "Squad operation", [], self.admin_id, squad_ids=[squad_id]
        )
        self.assertEqual(
            self.service.active_operation()["leader"]["id"], self.player_id
        )

    def test_operation_join_request_approval_and_leave(self):
        spectator = self.db.create_user(
            "spectator", "Spectator", "secure-password-abc", rank="AGENTE"
        )
        operation_id = self.service.start_operation(
            "Joinable session", [self.player_id], self.admin_id
        )
        with self.assertRaisesRegex(ValueError, "already participating"):
            self.service.request_to_join_operation(operation_id, self.player_id, "Already assigned.")
        self.service.request_to_join_operation(operation_id, spectator, "I am available.")
        request = self.service.pending_operation_requests(self.admin_id)[0]
        self.service.respond_operation_request(request["id"], self.admin_id, True)
        self.assertEqual(
            {row["id"] for row in self.service.active_operation()["attendees"]},
            {self.player_id, spectator},
        )
        self.service.leave_operation(spectator)
        self.assertNotIn(
            spectator,
            {row["id"] for row in self.service.active_operation()["attendees"]},
        )

    def test_direct_and_group_messages_are_membership_scoped(self):
        second = self.db.create_user(
            "second", "Second User", "secure-password-def", rank="AGENTE"
        )
        conversation_id = self.service.dm_conversation(self.player_id, second)
        self.assertEqual(
            self.service.dm_conversation(second, self.player_id), conversation_id
        )
        self.service.send_message(conversation_id, self.player_id, "Meet at the safehouse.")
        first_message = self.service.messages(conversation_id, self.player_id)[0]
        self.assertEqual(
            self.service.messages_after(conversation_id, self.player_id, first_message["id"]),
            [],
        )
        self.service.send_message(conversation_id, second, "Copy.")
        self.assertEqual(
            self.service.messages_after(conversation_id, self.player_id, first_message["id"])[0][
                "message_text"
            ],
            "Copy.",
        )
        self.assertEqual(
            self.service.messages(conversation_id, second)[0]["message_text"],
            "Meet at the safehouse.",
        )
        with self.assertRaisesRegex(PermissionError, "not a member"):
            self.service.messages(conversation_id, self.admin_id)
        group_id = self.service.create_group_chat("Field team", self.player_id, [second])
        self.service.send_message(group_id, second, "Confirmed.")
        self.assertEqual(len(self.service.messages(group_id, self.player_id)), 1)
        self.assertTrue(
            any(row["conversation_type"] == "GROUP"
                for row in self.service.conversations(self.player_id))
        )
        self.assertTrue(
            any(row["conversation_type"] == "DM"
                for row in self.service.conversations(self.player_id))
        )

    def test_mission_completion_and_extraction_follow_conquest_gates(self):
        self.service.start_operation("Mission flow", [self.player_id], self.admin_id)
        self._mission()
        with self.assertRaisesRegex(ValueError, "Recon the mission"):
            self.service.complete_mission(self.plot_ids[1], self.admin_id, True)
        with self.assertRaisesRegex(ValueError, "Complete the reconned mission"):
            self.service.perform_territory_action(
                self.plot_ids[1], self.player_id, "CONQUER", True
            )
        self.service.recon(self.plot_ids[1], self.player_id)
        self.service.complete_mission(self.plot_ids[1], self.admin_id, True)
        with self.assertRaisesRegex(ValueError, "must be conquered"):
            self.service.extract_plot(self.plot_ids[1], self.player_id)
        with self.service.db.connect() as connection:
            connection.execute(
                "UPDATE operation_points SET balance=4 WHERE user_id=?", (self.player_id,)
            )
        self.service.perform_territory_action(
            self.plot_ids[1], self.player_id, "CONQUER", True
        )
        extraction = self.service.extract_plot(self.plot_ids[1], self.player_id)
        self.assertEqual(extraction["cost"], 1)
        with self.assertRaisesRegex(ValueError, "already been extracted"):
            self.service.extract_plot(self.plot_ids[1], self.player_id)

    def test_gm_picks_the_conquered_plot_name_when_completing_the_mission(self):
        self.service.start_operation("Naming", [self.player_id], self.admin_id)
        self._mission()
        self.service.recon(self.plot_ids[1], self.player_id)
        self.service.complete_mission(self.plot_ids[1], self.admin_id, territory_name="  Porto   Norte ")
        with self.service.db.connect() as connection:
            connection.execute("UPDATE operation_points SET balance=4 WHERE user_id=?", (self.player_id,))
        result = self.service.perform_territory_action(self.plot_ids[1], self.player_id, "CONQUER")
        self.assertEqual(result["name"], "Porto Norte")
        with self.assertRaisesRegex(ValueError, "100 characters"):
            self.service.complete_mission(self.plot_ids[1], self.admin_id, territory_name="x" * 101)

    def test_empty_conquest_name_keeps_the_plot_name(self):
        self.service.start_operation("Keep name", [self.player_id], self.admin_id)
        self._mission()
        self.service.recon(self.plot_ids[1], self.player_id)
        self.service.complete_mission(self.plot_ids[1], self.admin_id, territory_name="")
        with self.service.db.connect() as connection:
            connection.execute("UPDATE operation_points SET balance=4 WHERE user_id=?", (self.player_id,))
        result = self.service.perform_territory_action(self.plot_ids[1], self.player_id, "CONQUER")
        self.assertEqual(result["name"], "North")

    def test_saved_colors_can_be_deleted_by_administrator(self):
        self.service.add_saved_color("Sunset", "#FF8800", self.admin_id)
        color_id = self.service.saved_colors()[0]["id"]
        self.service.delete_saved_color(color_id, self.admin_id)
        self.assertEqual(self.service.saved_colors(), [])

    def test_message_retention_removes_messages_older_than_thirty_days(self):
        second = self.db.create_user(
            "messagepeer", "Message Peer", "secure-password-ghi", rank="AGENTE"
        )
        conversation_id = self.service.dm_conversation(self.player_id, second)
        self.service.send_message(conversation_id, self.player_id, "Recent")
        with self.service.db.connect() as connection:
            connection.execute(
                "UPDATE user_messages SET created_at='2000-01-01T00:00:00+00:00'"
            )
        self.service.purge_expired_messages()
        self.assertEqual(self.service.messages(conversation_id, second), [])

    def test_only_admin_can_manage_map_and_only_attendees_can_act(self):
        with self.assertRaisesRegex(PermissionError, "Administrator"):
            self.service.set_owner(self.plot_ids[1], "LSH", self.player_id)
        self.service.start_operation("Friday session", [self.admin_id], self.admin_id)
        with self.assertRaisesRegex(PermissionError, "marked present"):
            self.service.recon(self.plot_ids[1], self.player_id)

    def test_polygon_input_is_validated(self):
        with self.assertRaisesRegex(ValueError, "at least three"):
            self.service.create_plot("Invalid", [(1, 1), (2, 2)], self.admin_id)
        with self.assertRaisesRegex(ValueError, "outside the map"):
            self.service.create_plot(
                "Outside", [(0, 0), (2000, 0), (2000, 20)], self.admin_id
            )
        with self.assertRaisesRegex(ValueError, "cannot cross"):
            self.service.create_plot(
                "Crossing", [(10, 10), (30, 30), (10, 30), (30, 10)], self.admin_id
            )


    def test_non_admin_cannot_start_or_close_operations(self):
        with self.assertRaisesRegex(PermissionError, "Administrator"):
            self.service.start_operation("Unauthorized", [self.player_id], self.player_id)
        self.service.start_operation("Admin started", [self.player_id], self.admin_id)
        with self.assertRaisesRegex(PermissionError, "Administrator"):
            self.service.close_operation(self.player_id)
        self.service.close_operation(self.admin_id)

    def test_manual_mission_recon_cannot_replace_faction_wide_recon(self):
        self.service.start_operation("Separate recon actions", [self.player_id], self.admin_id)
        queued = self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        self.assertTrue(queued["pending_next_operation"])
        with self.db.connect() as con:
            con.execute("UPDATE operation_points SET balance=balance+1 WHERE user_id=?", (self.player_id,))
        plot = next(row for row in self.service.list_plots(viewer_id=self.player_id)
                    if row["id"] == self.plot_ids[2])
        self.assertEqual(plot["owner"], "NEUTRAL")
        result = self.service.faction_recon("ENEMY", self.player_id)
        self.assertEqual(result["cost"], 1)
        plot = next(row for row in self.service.list_plots(viewer_id=self.player_id)
                    if row["id"] == self.plot_ids[2])
        self.assertEqual(plot["owner"], "ENEMY")

    def test_selected_auto_and_manual_templates_bind_to_distinct_plots(self):
        second_neutral = self.service.create_plot(
            "South", [(10, 30), (30, 30), (30, 50), (10, 50)], self.admin_id
        )
        auto_id = self.service.create_bank_mission("Chosen Auto", "Auto briefing", "LOW", actor_id=self.admin_id)
        manual_id = self.service.create_bank_mission("Chosen Manual", "Manual briefing", "HIGH", actor_id=self.admin_id)
        operation_id = self.service.start_operation(
            "Selected missions", [self.player_id], self.admin_id,
            auto_mission_template_id=auto_id, manual_mission_template_id=manual_id,
        )
        with self.db.connect() as con:
            bound = con.execute(
                "SELECT id,template_id,plot_id FROM map_missions WHERE active=1 AND template_id IN (?,?)",
                (auto_id, manual_id),
            ).fetchall()
            auto = con.execute("SELECT auto_mission_id FROM operations WHERE id=?", (operation_id,)).fetchone()
        self.assertEqual({int(row["template_id"]) for row in bound}, {auto_id})
        self.assertEqual(int(auto["auto_mission_id"]), next(
            int(row["id"]) for row in bound if int(row["template_id"]) == auto_id
        ))
        with self.db.connect() as con:
            op = con.execute("SELECT manual_mission_template_id FROM operations WHERE id=?", (operation_id,)).fetchone()
        self.assertEqual(int(op["manual_mission_template_id"]), manual_id)
        self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        with self.db.connect() as con:
            manual_rows = con.execute("SELECT id,template_id FROM map_missions WHERE active=1 AND template_id=?", (manual_id,)).fetchall()
        self.assertEqual(len(manual_rows), 0, "manual mission should not be instantiated until the next operation")
        self.service.close_operation(self.admin_id)
        next_operation = self.service.start_operation("Selected manual next operation", [self.player_id], self.admin_id)
        self.assertIn("Chosen Manual", [row["title"] for row in self.service.operation_briefing_missions(next_operation)])

    def test_admin_map_sees_unrevealed_government_interventions_without_attendance(self):
        self.service.save_settings({"government_interventions_per_operation": 1}, self.admin_id)
        with patch("app.operations.random.shuffle", side_effect=lambda rows: None):
            self.service.start_operation("Admin map visibility", [self.player_id], self.admin_id)
        admin_plots = self.service.list_plots(include_unrevealed=True, viewer_id=self.admin_id)
        self.assertTrue(any(plot.get("intervention_plot_id") is not None for plot in admin_plots))
        player_plots = self.service.list_plots(viewer_id=self.player_id)
        self.assertTrue(all(plot["owner"] != "GOVERNMENT" for plot in player_plots))

    def test_faction_recon_reveals_all_enemy_plots_without_adjacency(self):
        far_enemy = self.service.create_plot(
            "Far Enemy", [(300, 300), (320, 300), (320, 320), (300, 320)], self.admin_id
        )
        self.service.set_owner(far_enemy, "ENEMY", self.admin_id)
        self.service.save_settings({"manual_recon_cost": 1}, self.admin_id)
        self.service.start_operation("Faction recon", [self.player_id], self.admin_id)
        result = self.service.faction_recon("ENEMY", self.player_id)
        self.assertGreaterEqual(result["plots_revealed"], 2)
        plots = self.service.list_plots(viewer_id=self.player_id)
        owners = {plot["id"]: plot["owner"] for plot in plots}
        self.assertEqual(owners[self.plot_ids[2]], "ENEMY")
        self.assertEqual(owners[far_enemy], "ENEMY")

    def test_group_creator_can_delete_group_and_member_can_leave(self):
        other_id = self.db.create_user("other", "Other", "secure-password-789", rank="AGENTE")
        group_id = self.service.create_group_chat("Test group", self.player_id, [other_id])
        self.service.leave_conversation(group_id, other_id)
        self.assertEqual(len(self.service.conversation_members(group_id, self.player_id)), 1)
        self.service.delete_conversation(group_id, self.player_id)
        self.assertFalse(any(int(row["id"]) == group_id for row in self.service.conversations(self.player_id)))
    def test_mission_bank_carries_relocation_risk_and_inferential_report_into_operation(self):
        self.service.create_bank_mission(
            "Resgate: Elfo Negro", "Rescue briefing", "HIGH", "Armed hostiles",
            "Recon squad", "Vehicle seen near warehouse", "Research data",
            self.admin_id, relocation_risk="HIGH",
            inferential_report="The subject is likely being moved before dawn.",
        )
        self.service.start_operation("Structured mission", [self.player_id], self.admin_id)
        plot = next(p for p in self.service.list_plots(viewer_id=self.player_id) if p["mission"])
        self.assertEqual(plot["mission"]["relocation_risk"], "HIGH")
        # Inference is intentionally withheld from the system briefing until manual recon.
        self.assertNotIn("inferential_report", plot["mission"])
        self.service.close_operation(self.admin_id)

    def test_manual_recon_reveals_inferential_report(self):
        self.service.create_plot("Northwest", [(0, 10), (10, 10), (10, 30), (0, 30)], self.admin_id)
        auto_template = self.service.create_bank_mission("Auto evidence", "Automatic", "LOW", actor_id=self.admin_id)
        manual_template = self.service.create_bank_mission(
            "Evidence review", "Inspect the site", "MEDIUM", intel="A vehicle left the scene",
            rewards="Research Data", relocation_risk="MEDIUM", actor_id=self.admin_id,
            inferential_report="The target was likely transferred to the northern facility.",
        )
        self.service.save_settings({"manual_recon_cost": 1}, self.admin_id)
        self.service.start_operation(
            "Inference test", [self.player_id], self.admin_id,
            auto_mission_template_id=auto_template, manual_mission_template_id=manual_template,
        )
        with patch("app.operations.random.randrange", return_value=99):
            result = self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        self.assertIsNone(result["mission_title"])
        self.assertTrue(result["pending_next_operation"])
        self.assertFalse(any(p.get("mission") and p["mission"].get("title") == "Evidence review"
                             for p in self.service.list_plots(viewer_id=self.player_id)))
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            self.service.start_operation("Inference next op", [self.player_id], self.admin_id)
        plot = next(p for p in self.service.list_plots(viewer_id=self.player_id)
                    if p.get("mission") and p["mission"].get("title") == "Evidence review")
        self.assertEqual(plot["mission"]["inferential_report"],
                         "The target was likely transferred to the northern facility.")

    def test_deleting_squad_removes_conversation_before_squad_foreign_key_parent(self):
        member_ids = [self.player_id]
        squad_id = self.service.create_squad("Delete Me", self.admin_id, member_ids, self.player_id)
        with self.db.connect() as con:
            conversation = con.execute(
                "SELECT id FROM message_conversations WHERE squad_id=?", (squad_id,)
            ).fetchone()
        self.assertIsNotNone(conversation)
        self.service.delete_conversation(int(conversation["id"]), self.admin_id)
        with self.db.connect() as con:
            self.assertIsNone(con.execute("SELECT id FROM operation_squads WHERE id=?", (squad_id,)).fetchone())
            self.assertIsNone(con.execute("SELECT id FROM message_conversations WHERE id=?", (conversation["id"],)).fetchone())

    def test_manual_and_faction_recon_always_cost_one_bp_even_with_legacy_setting(self):
        self.service.save_settings({"manual_recon_cost": 9}, self.admin_id)
        self.service.create_plot("Northwest", [(0, 10), (10, 10), (10, 30), (0, 30)], self.admin_id)
        self.service.create_bank_mission("Auto BP mission", "Automatic", "LOW", actor_id=self.admin_id)
        self.service.create_bank_mission("One BP mission", "Briefing", "LOW", actor_id=self.admin_id)
        self.service.start_operation("Recon fixed cost", [self.player_id], self.admin_id)
        result = self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        self.assertEqual(result["cost"], 1)

    def test_government_intervention_never_targets_non_neutral_plots(self):
        self.service.set_owner(self.plot_ids[1], "GOVERNMENT", self.admin_id)
        self.service.set_owner(self.plot_ids[2], "ENEMY", self.admin_id)
        self.service.save_settings({"government_interventions_per_operation": 5}, self.admin_id)
        self.service.start_operation("Neutral-only intervention", [self.player_id], self.admin_id)
        selected = self.service.government_intervention(self.admin_id)
        self.assertTrue(all(row["id"] not in (self.plot_ids[1], self.plot_ids[2]) for row in selected))


if __name__ == "__main__":
    unittest.main()

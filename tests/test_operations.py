import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.database import LSHDatabase
from app.operations import OperationService, plots_are_adjacent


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

    def test_new_plot_names_are_sequential_numbers(self):
        self.assertEqual(self.service.next_plot_name(), "1")
        self.service.create_plot(
            self.service.next_plot_name(),
            [(100, 100), (120, 100), (120, 120), (100, 120)],
            self.admin_id,
        )
        self.assertEqual(self.service.next_plot_name(), "2")

    def test_recon_report_is_available_for_completion_and_carries_forward(self):
        self.service.start_operation("Friday session", [self.player_id], self.admin_id)
        with self.assertRaisesRegex(ValueError, "No active mission"):
            self.service.recon(self.plot_ids[1], self.player_id)
        self._mission()
        plot = next(
            plot for plot in self.service.list_plots() if plot["id"] == self.plot_ids[1]
        )
        self.assertFalse(plot["mission"]["revealed"])
        self.assertNotIn("title", plot["mission"])
        with patch("app.operations.random.randrange", return_value=99):
            result = self.service.recon(self.plot_ids[1], self.player_id)
        self.assertTrue(result["queued"])
        self.assertEqual(result["cost"], 1)
        plot = next(
            plot for plot in self.service.list_plots() if plot["id"] == self.plot_ids[1]
        )
        self.assertTrue(plot["mission"]["revealed"])
        self.assertEqual(plot["mission"]["title"], "Resgate: Elfo Negro")
        self.assertEqual(self.service.point_balances()[0]["balance"], 0)
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            self.service.start_operation("Next session", [self.player_id], self.admin_id)
        plot = next(
            plot for plot in self.service.list_plots() if plot["id"] == self.plot_ids[1]
        )
        self.assertTrue(plot["mission"]["revealed"])
        self.assertEqual(plot["mission"]["title"], "Resgate: Elfo Negro")
        self.assertEqual(plot["mission"]["intel_level"], "AUTO")

    def test_manual_recon_reveals_full_mission_and_faction_immediately(self):
        self.service.set_owner(self.plot_ids[1], "LSH", self.admin_id)
        self._mission(self.plot_ids[2])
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
        self.service.start_operation("Friday session", [self.player_id], self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            result = self.service.recon(self.plot_ids[2], self.player_id, manual=True)
        self.assertTrue(result["queued"])
        enemy_plot = next(
            plot for plot in self.service.list_plots()
            if plot["id"] == self.plot_ids[2]
        )
        self.assertEqual(enemy_plot["owner"], "ENEMY")

        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            self.service.start_operation("Next session", [self.player_id], self.admin_id)
        enemy_plot = next(
            plot for plot in self.service.list_plots()
            if plot["id"] == self.plot_ids[2]
        )
        self.assertEqual(enemy_plot["owner"], "ENEMY")
        mission = enemy_plot["mission"]
        self.assertEqual(mission["intel_level"], "MANUAL")
        self.assertEqual(mission["intel"], "Black Chevrolet Astra; armed men")
        self.assertEqual(mission["rewards"], "Weapons and vehicles")

    def test_mission_relocation_risk_advances_each_operation_and_can_relocate(self):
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
        with self.assertRaisesRegex(ValueError, "No active mission"):
            self.service.recon(self.plot_ids[1], self.player_id)

    def test_admin_can_assign_npc_points_and_plot_name_and_color(self):
        self.service.set_npc_points("Field Contact", 0, self.admin_id)
        self.service.set_npc_points("Field Contact", 7, self.admin_id)
        npc = self.service.npc_point_balances()[0]
        self.assertEqual((npc["name"], npc["balance"]), ("Field Contact", 7))
        self.service.update_plot_details(
            self.plot_ids[1], "North District", "#FF69B4", self.admin_id
        )
        plot = next(
            plot for plot in self.service.list_plots(include_unrevealed=True)
            if plot["id"] == self.plot_ids[1]
        )
        self.assertEqual(plot["name"], "North District")
        self.assertEqual(plot["custom_color"], "#FF69B4")

    def test_only_operation_attendees_can_see_operation_intel(self):
        spectator_id = self.db.create_user(
            "spectator", "Spectator", "secure-password-789", rank="AGENTE"
        )
        self.service.set_owner(self.plot_ids[1], "LSH", self.admin_id)
        self._mission(self.plot_ids[2])
        self.service.save_settings({"manual_recon_cost": 1}, self.admin_id)
        self.service.start_operation("Friday session", [self.player_id], self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            self.service.recon(self.plot_ids[2], self.player_id, manual=True)
        self.service.close_operation(self.admin_id)
        with patch("app.operations.random.randrange", return_value=99):
            self.service.start_operation("Next session", [self.player_id], self.admin_id)

        attendee_plot = next(
            plot for plot in self.service.list_plots(viewer_id=self.player_id)
            if plot["id"] == self.plot_ids[2]
        )
        spectator_plot = next(
            plot for plot in self.service.list_plots(viewer_id=spectator_id)
            if plot["id"] == self.plot_ids[2]
        )
        self.assertEqual(attendee_plot["owner"], "ENEMY")
        self.assertEqual(attendee_plot["mission"]["intel_level"], "MANUAL")
        self.assertEqual(spectator_plot["owner"], "NEUTRAL")
        self.assertFalse(spectator_plot["mission"]["revealed"])
        self.assertFalse(self.service.active_operation(spectator_id)["present"])

    def test_manual_recon_can_find_faction_without_a_mission(self):
        self.service.set_owner(self.plot_ids[1], "LSH", self.admin_id)
        self.service.save_settings({"manual_recon_cost": 1}, self.admin_id)
        self.service.start_operation("Friday session", [self.player_id], self.admin_id)
        result = self.service.recon(self.plot_ids[2], self.player_id, manual=True)
        self.assertTrue(result["queued"])
        self.assertEqual(result["cost"], 1)
        hidden = next(
            plot for plot in self.service.list_plots(viewer_id=self.player_id)
            if plot["id"] == self.plot_ids[2]
        )
        self.assertEqual(hidden["owner"], "ENEMY")
        self.service.close_operation(self.admin_id)
        self.service.start_operation("Next session", [self.player_id], self.admin_id)
        revealed = next(
            plot for plot in self.service.list_plots(viewer_id=self.player_id)
            if plot["id"] == self.plot_ids[2]
        )
        self.assertEqual(revealed["owner"], "ENEMY")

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
        self.service.complete_mission(self.plot_ids[1], self.player_id, True)
        outcome = self.service.perform_territory_action(
            self.plot_ids[1], self.player_id, "CONQUER", True
        )
        self.assertTrue(outcome["success"])
        self.assertEqual(outcome["owner"], "LSH")
        self.assertEqual(self.service.point_balances()[0]["balance"], 0)
        north = next(plot for plot in self.service.list_plots() if plot["id"] == self.plot_ids[1])
        self.assertEqual(north["owner"], "LSH")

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
        self.assertEqual(len(plots), 2)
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
        self.assertEqual(north["mission"]["intel_level"], "SYSTEM")

    def test_manual_recon_reveals_current_government_intervention(self):
        self.service.save_settings({"government_interventions_per_operation": 1}, self.admin_id)
        with patch("app.operations.random.shuffle", side_effect=lambda rows: None):
            self.service.start_operation("Government search", [self.player_id], self.admin_id)
        north = next(plot for plot in self.service.list_plots(viewer_id=self.player_id)
                     if plot["id"] == self.plot_ids[1])
        self.assertEqual(north["owner"], "NEUTRAL")
        self.service.save_settings({"manual_recon_cost": 1}, self.admin_id)
        self.service.recon(self.plot_ids[1], self.player_id, manual=True)
        north = next(plot for plot in self.service.list_plots(viewer_id=self.player_id)
                     if plot["id"] == self.plot_ids[1])
        self.assertEqual(north["owner"], "GOVERNMENT")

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
            self.service.complete_mission(self.plot_ids[1], self.player_id, True)
        with self.assertRaisesRegex(ValueError, "Complete the reconned mission"):
            self.service.perform_territory_action(
                self.plot_ids[1], self.player_id, "CONQUER", True
            )
        self.service.recon(self.plot_ids[1], self.player_id)
        self.service.complete_mission(self.plot_ids[1], self.player_id, True)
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


if __name__ == "__main__":
    unittest.main()

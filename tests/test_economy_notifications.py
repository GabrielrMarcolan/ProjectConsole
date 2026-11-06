import tempfile
import unittest
from pathlib import Path

from app.database import LSHDatabase
from app.operations import OperationService, parse_economy_rewards


class EconomyAndNotificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "economy.sqlite3")
        self.admin = self.db.create_user("gm", "Game Master", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.player = self.db.create_user("player", "Player", "secure-password-456", rank="AGENTE", credit_grade="AGENTE")
        self.other = self.db.create_user("other", "Other Player", "secure-password-789", rank="AGENTE")
        self.recruit = self.db.create_user("recruit", "Recruit", "secure-password-987", rank="RECRUTA", credit_grade="RECRUTA")
        self.service = OperationService(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def test_admin_adjustment_records_ledger_and_notification(self):
        self.service.adjust_economy(self.player, "RESOURCES", 25, "Mission preparation", self.admin)
        self.service.adjust_economy(self.player, "DATA", 8, "Recovered files", self.admin)
        balance = self.service.economy_balances(self.player)
        self.assertEqual((balance["resources_balance"], balance["data_balance"]), (25, 8))
        self.assertEqual(len(self.service.economy_history(self.player)), 2)
        self.assertEqual(self.service.unread_notification_count(self.player), 2)

    def test_negative_balance_adjustment_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "negative"):
            self.service.adjust_economy(self.player, "DATA", -1, "Invalid debit", self.admin)

    def test_arsenal_grade_cost_is_enforced_without_tier_or_quantity_caps(self):
        self.service.adjust_economy(self.player, "RESOURCES", 100, "Grant", self.admin)
        item_id = self.service.save_arsenal_item(
            "Field Kit", "Utility kit", 1, "AGENTE", True, 10, 0, 2, self.admin
        )
        self.service.set_arsenal_tier_limit(1, 1, self.admin)
        self.service.acquire_arsenal_item(self.player, item_id)
        self.assertEqual(self.service.user_loadout(self.player)[0]["quantity"], 1)
        self.service.acquire_arsenal_item(self.player, item_id)
        self.service.acquire_arsenal_item(self.player, item_id)
        self.assertEqual(self.service.user_loadout(self.player)[0]["quantity"], 3)
        balance = self.service.economy_balances(self.player)
        self.assertEqual(balance["resources_balance"], 70)

    def test_credit_grade_does_not_impose_loadout_quantity_or_tier_caps(self):
        self.service.adjust_economy(self.recruit, "RESOURCES", 100, "Starting funds", self.admin)
        item_id = self.service.save_arsenal_item(
            "Basic Kit", "Starter kit", 1, "RECRUTA", True, 0, 0, 5, self.admin
        )
        for _ in range(6):
            self.service.acquire_arsenal_item(self.recruit, item_id)
        self.assertEqual(self.service.user_loadout(self.recruit)[0]["quantity"], 6)

    def test_admin_can_delete_unused_arsenal_item(self):
        item_id = self.service.save_arsenal_item(
            "Disposable Beacon", "Unused item", 1, "RECRUTA",
            True, 0, 0, 1, self.admin,
        )
        self.service.delete_arsenal_item(item_id, self.admin)
        self.assertNotIn(
            item_id,
            [int(item["id"]) for item in self.service.arsenal_items(
                include_inactive=True
            )],
        )

    def test_arsenal_item_with_loadouts_or_presets_cannot_be_deleted(self):
        item_id = self.service.save_arsenal_item(
            "Protected Kit", "In use", 1, "RECRUTA",
            True, 0, 0, 1, self.admin,
        )
        self.service.acquire_arsenal_item(self.player, item_id)
        with self.assertRaisesRegex(ValueError, "Deactivate it instead"):
            self.service.delete_arsenal_item(item_id, self.admin)
        self.service.save_standard_loadout(self.player)
        self.service.release_arsenal_item(self.player, item_id)
        with self.assertRaisesRegex(ValueError, "Deactivate it instead"):
            self.service.delete_arsenal_item(item_id, self.admin)

    def test_only_admins_can_delete_arsenal_items(self):
        item_id = self.service.save_arsenal_item(
            "Admin Kit", "Admin only deletion", 1, "RECRUTA",
            True, 0, 0, 1, self.admin,
        )
        with self.assertRaises(PermissionError):
            self.service.delete_arsenal_item(item_id, self.player)

    def test_lower_credit_grade_cannot_acquire_restricted_item(self):
        item_id = self.service.save_arsenal_item(
            "Specialized Kit", "Restricted", 3, "ESPECIALISTA", True, 0, 0, 1, self.admin
        )
        with self.assertRaises(PermissionError):
            self.service.acquire_arsenal_item(self.player, item_id)

    def test_configured_tier_credit_grade_is_enforced_without_quantity_caps(self):
        item_id = self.service.save_arsenal_item(
            "Tier Three Item", "Tier access", 3, "RECRUTA", True, 0, 0, 1, self.admin
        )
        self.service.set_arsenal_tier_grade_requirement(3, "AGENTE ESPECIAL", self.admin)
        with self.assertRaises(PermissionError):
            self.service.acquire_arsenal_item(self.player, item_id)
        promoted = self.db.create_user("special", "Special Agent", "secure-password-111",
                                       rank="AGENTE ESPECIAL", credit_grade="AGENTE ESPECIAL")
        for _ in range(4): self.service.acquire_arsenal_item(promoted, item_id)
        self.assertEqual(self.service.user_loadout(promoted)[0]["quantity"], 4)

    def test_standalone_mission_is_independent_of_plot_and_operation(self):
        mission_id = self.service.create_standalone_mission(
            "Independent recovery", "Recover the archive", "HIGH",
            threats="Automated sentries", rewards="DATA=2", actor_id=self.admin,
        )
        rows = self.service.standalone_missions()
        self.assertEqual(rows[0]["id"], mission_id)
        self.assertEqual(rows[0]["title"], "Independent recovery")
        self.assertEqual(rows[0]["status"], "AVAILABLE")

    def test_standard_loadout_can_be_saved_and_reapplied(self):
        item_id = self.service.save_arsenal_item(
            "Standard Field Kit", "Basic kit", 1, "AGENTE", True, 0, 0, 3, self.admin
        )
        self.service.acquire_arsenal_item(self.player, item_id)
        self.assertEqual(self.service.save_standard_loadout(self.player), 1)
        self.service.release_arsenal_item(self.player, item_id)
        self.assertEqual(self.service.user_loadout(self.player), [])
        self.assertEqual(self.service.apply_standard_loadout(self.player), 1)
        self.assertEqual(self.service.user_loadout(self.player)[0]["name"], "Standard Field Kit")

    def test_message_generates_notifications_and_typing_presence(self):
        conversation = self.service.dm_conversation(self.player, self.other)
        self.service.set_typing(conversation, self.player, True)
        self.assertEqual(self.service.typing_users(conversation, self.other)[0]["display_name"], "Player")
        self.service.send_message(conversation, self.player, "Inbound message")
        notifications = self.service.notifications(self.other, unread_only=True)
        self.assertEqual(len(notifications), 1)
        self.assertIn("Player", notifications[0]["title"])
        self.service.mark_notifications_read(self.other)
        self.assertEqual(self.service.unread_notification_count(self.other), 0)

    def test_structured_reward_parser_and_narrative_rewards(self):
        self.assertEqual(parse_economy_rewards("RESOURCES=12;DATA=4"), {"RESOURCES": 12, "DATA": 4})
        self.assertEqual(parse_economy_rewards("Weapons and vehicles"), {})
        with self.assertRaisesRegex(ValueError, "Structured rewards"):
            parse_economy_rewards("RESOURCES=many")


if __name__ == "__main__":
    unittest.main()

"""Leaving / deleting chats cleans up everything pointing at them, and every
spend of one user's DATA / RESOURCES holds that user's economy row first."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.database import LSHDatabase
from app.operations import OperationService
from app.research import ResearchService


class ChatCleanupTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "chat.sqlite3")
        self.a = self.db.create_user("aaa", "A", "secure-password-456", rank="AGENTE", clearance=4)
        self.b = self.db.create_user("bbb", "B", "secure-password-789", rank="AGENTE", clearance=4)
        self.ops = OperationService(self.db)

    def tearDown(self):
        self.folder.cleanup()

    def _count(self, table):
        with self.db.connect() as con:
            return con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def _squad_chat(self):
        self.ops.create_squad("Alfa", self.a, [self.b], self.a)
        return next(c["id"] for c in self.ops.conversations(self.a) if c["conversation_type"] == "SQUAD")

    def test_the_last_one_out_of_a_squad_removes_it_with_its_messages(self):
        chat = self._squad_chat()
        self.ops.send_message(chat, self.a, "hello")
        self.ops.leave_conversation(chat, self.a)
        self.ops.leave_conversation(chat, self.b)   # used to fail: FOREIGN KEY constraint failed
        for table in ("operation_squads", "message_conversations", "user_messages", "conversation_members"):
            self.assertEqual(self._count(table), 0, table)

    def test_a_group_nobody_is_left_in_is_removed(self):
        group = self.ops.create_group_chat("G", self.a, [self.b])
        self.ops.send_message(group, self.a, "x")
        self.ops.leave_conversation(group, self.a)
        self.assertEqual(self._count("message_conversations"), 1)   # B is still there
        self.ops.leave_conversation(group, self.b)
        self.assertEqual((self._count("message_conversations"), self._count("user_messages")), (0, 0))

    def test_a_left_over_typing_marker_doesnt_block_deleting(self):
        group = self.ops.create_group_chat("G", self.a, [self.b])
        self.ops.set_typing(group, self.b, True)    # B closed the app mid-message
        self.ops.delete_conversation(group, self.a)
        chat = self._squad_chat()
        self.ops.set_typing(chat, self.b, True)
        self.ops.delete_conversation(chat, self.a)
        self.assertEqual((self._count("message_conversations"), self._count("typing_presence")), (0, 0))


class JoinRequestTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "requests.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.a = self.db.create_user("aaa", "A", "secure-password-456", rank="AGENTE", clearance=4)
        self.b = self.db.create_user("bbb", "B", "secure-password-789", rank="AGENTE", clearance=4)
        self.c = self.db.create_user("ccc", "C", "secure-password-000", rank="AGENTE", clearance=4)
        self.ops = OperationService(self.db)
        self._require_mission = OperationService.require_mission
        OperationService.require_mission = False

    def tearDown(self):
        OperationService.require_mission = self._require_mission
        self.folder.cleanup()

    def _one(self, sql, *args):
        with self.db.connect() as con:
            return con.execute(sql, args).fetchone()

    def test_names_have_a_sensible_length(self):
        # A pasted wall of text was accepted as a group name (every member's list).
        with self.assertRaisesRegex(ValueError, "at most 60"):
            self.ops.create_group_chat("x" * 61, self.b, [self.c])
        with self.assertRaisesRegex(ValueError, "at most 60"):
            self.ops.create_squad("y" * 61, self.a, [self.b], self.b)
        self.ops.create_group_chat("z" * 60, self.b, [self.c])

    def test_balance_adjustments_are_capped_like_rewards(self):
        # 1,000,000,000 twice overflowed the balance column on PostgreSQL.
        with self.assertRaisesRegex(ValueError, "at most 1,000,000"):
            self.ops.adjust_economy(self.b, "DATA", 1_000_000_000, "oops", self.gm)
        self.assertEqual(self.ops.adjust_economy(self.b, "DATA", 1_000_000, "big grant", self.gm), 1_000_000)

    def test_a_disabled_creator_doesnt_leave_join_requests_stuck(self):
        # Only the creator could review: with the creator disabled, nobody could.
        squad = self.ops.create_squad("Bravo", self.a, [self.b], self.b)     # A creates, B leads
        self.ops.request_squad_join(squad, self.c, "let me in")
        self.db.deactivate_user(self.a, self.gm)
        request = self.ops.pending_squad_requests(self.b)[0]["id"]            # the leader sees it
        self.assertEqual([r["id"] for r in self.ops.pending_squad_requests(self.gm)], [request])   # and the GM
        outsider = self.db.create_user("ddd", "D", "secure-password-111", rank="AGENTE")
        self.assertEqual(self.ops.pending_squad_requests(outsider), [])
        with self.assertRaises(PermissionError):
            self.ops.respond_squad_join(request, outsider, True)
        self.ops.respond_squad_join(request, self.b, True)
        self.assertIsNotNone(self._one("SELECT 1 FROM operation_squad_members WHERE squad_id=? AND user_id=?",
                                       squad, self.c))

    def test_a_disabled_account_isnt_added_to_a_squad(self):
        squad = self.ops.create_squad("Alfa", self.a, [self.b], self.b)
        self.ops.request_squad_join(squad, self.c, "let me in")
        request = self.ops.pending_squad_requests(self.a)[0]["id"]
        self.db.deactivate_user(self.c, self.gm)
        with self.assertRaisesRegex(ValueError, "no longer active"):
            self.ops.respond_squad_join(request, self.a, True)
        self.assertIsNone(self._one("SELECT 1 FROM operation_squad_members WHERE user_id=?", self.c))

    def test_approving_someone_already_in_the_operation_adds_nothing(self):
        operation = self.ops.start_operation("Op", [self.b], self.gm)
        self.ops.request_to_join_operation(operation, self.c, "pls")
        request = self.ops.pending_operation_requests(self.gm)[0]["id"]
        with self.db.connect() as con:
            con.execute("INSERT INTO operation_attendees(operation_id,user_id,points_awarded) VALUES(?,?,0)",
                        (operation, self.c))
        self.ops.respond_operation_request(request, self.gm, True)   # used to: UNIQUE constraint failed
        self.assertIsNone(self._one("SELECT balance FROM operation_points WHERE user_id=?", self.c))

    def test_approving_a_request_after_the_operation_closed_gives_nothing(self):
        operation = self.ops.start_operation("Op", [self.b], self.gm)
        self.ops.request_to_join_operation(operation, self.c, "pls")
        request = self.ops.pending_operation_requests(self.gm)[0]["id"]
        self.ops.close_operation(self.gm)
        with self.assertRaisesRegex(ValueError, "already closed"):
            self.ops.respond_operation_request(request, self.gm, True)
        self.assertIsNone(self._one("SELECT balance FROM operation_points WHERE user_id=?", self.c))
        self.assertIsNone(self._one("SELECT 1 FROM operation_attendees WHERE user_id=?", self.c))
        self.ops.respond_operation_request(request, self.gm, False)   # rejecting still works

    def test_leaving_an_operation_is_final_for_everyone(self):
        operation = self.ops.start_operation("Op", [self.b], self.gm)
        self.ops.leave_operation(self.b)
        with self.assertRaisesRegex(ValueError, "re-entry is not available"):
            self.ops.request_to_join_operation(operation, self.b, "back")


class SpendLockTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "spend.sqlite3")
        self.gm = self.db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.player = self.db.create_user("p1", "Player", "secure-password-456", rank="AGENTE")
        self.ops = OperationService(self.db)
        self.research = ResearchService(self.db)
        self.ops.adjust_economy(self.player, "DATA", 10, "Grant", self.gm)

    def tearDown(self):
        self.folder.cleanup()

    def test_research_and_arsenal_hold_the_users_economy_row(self):
        with mock.patch.object(self.db, "lock_user_economy", wraps=self.db.lock_user_economy) as lock:
            self.research.start_research(self.player, "neu")
            self.research.start_research(self.player, "neu_interface")
            self.research.start_research(self.player, "neu_expansao")
            item = self.ops.save_arsenal_item("Faca", "", 1, "RECRUTA", True, 0, 1, 1, self.gm)
            self.ops.acquire_arsenal_item(self.player, item)
        users = [call.args[1] for call in lock.call_args_list]
        self.assertEqual(len(users), 4)
        self.assertTrue(all(int(user) == self.player for user in users))

    def test_research_is_paid_once(self):
        self.research.start_research(self.player, "neu")
        with self.assertRaisesRegex(ValueError, "RESEARCHED"):
            self.research.start_research(self.player, "neu")
        self.assertEqual(self.research.research_state(self.player)["data"], 9)


if __name__ == "__main__":
    unittest.main()

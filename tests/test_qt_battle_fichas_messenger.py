"""10.3: player battle access, fichas page, arsenal icons, chat files/reactions."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import base64
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.battle import players_view  # noqa: E402
from app.database import LSHDatabase  # noqa: E402
from app.operations import OperationService  # noqa: E402
from qt_app import MainWindow  # noqa: E402
from qt_icons import auto_icon, icon_for  # noqa: E402
from test_qt_app import _Auth, _run_now  # noqa: E402

def _png_1px():
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    pixels = zlib.compress(bytes([0, 0x54, 0xF5, 0xA1]))
    png = bytes([0x89]) + b"PNG" + bytes([13, 10, 26, 10]) + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
    return base64.b64encode(png).decode()


PNG_1PX = _png_1px()


def _player_auth():
    auth = _Auth()
    auth._user = {"id": 2, "role": "PLAYER", "clearance": 2, "display_name": "P"}
    return auth


class MessengerServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "chat.sqlite3")
        self.a = self.db.create_user("ana", "Ana", "secure-password-123", rank="AGENTE")
        self.b = self.db.create_user("bob", "Bob", "secure-password-456", rank="AGENTE")
        self.c = self.db.create_user("cid", "Cid", "secure-password-789", rank="AGENTE")
        self.service = OperationService(self.db)
        self.chat = self.service.dm_conversation(self.a, self.b)

    def tearDown(self):
        self.temp.cleanup()

    def test_files_travel_with_previews_and_only_members_download(self):
        message_id = self.service.send_message(self.chat, self.a, "", [
            {"file_name": "C:\\maps\\docas.png", "mime_type": "image/png", "data_b64": PNG_1PX, "thumb_b64": PNG_1PX},
        ])
        rows = self.service.messages(self.chat, self.b)
        self.assertEqual(rows[0]["id"], message_id)
        attachment = rows[0]["attachments"][0]
        self.assertEqual(attachment["file_name"], "docas.png")
        self.assertNotIn("data_b64", attachment)  # list stays light
        self.assertEqual(self.service.attachment_data(attachment["id"], self.b)["data_b64"], PNG_1PX)
        with self.assertRaises(PermissionError):
            self.service.attachment_data(attachment["id"], self.c)
        with self.assertRaises(ValueError):
            self.service.send_message(self.chat, self.a, "", [])
        with self.assertRaises(ValueError):
            self.service.send_message(self.chat, self.a, "big", [{"file_name": "x", "data_b64": "A" * 12_000_000}])

    def test_reactions_toggle_and_the_poll_notices_them(self):
        message_id = self.service.send_message(self.chat, self.a, "boa")
        first = self.service.message_poll(self.b, self.chat, 0, None, None)
        token = first["reactions_token"]
        summary = self.service.toggle_reaction(message_id, self.b, "🔥")
        self.assertEqual(summary, [{"emoji": "🔥", "count": 1, "mine": True, "names": ["Bob"]}])
        polled = self.service.message_poll(self.a, self.chat, message_id, first["latest_message_id"], token)
        self.assertEqual(polled["reactions"][message_id][0]["count"], 1)
        self.assertFalse(polled["reactions"][message_id][0]["mine"])
        self.assertEqual(self.service.toggle_reaction(message_id, self.b, "🔥"), [])
        with self.assertRaises(ValueError):
            self.service.toggle_reaction(message_id, self.b, "🍕")
        with self.assertRaises(PermissionError):
            self.service.toggle_reaction(message_id, self.c, "👍")

    def test_deleting_a_conversation_removes_files_and_reactions_first(self):
        message_id = self.service.send_message(self.chat, self.a, "x", [{"file_name": "a.txt", "data_b64": "eA=="}])
        self.service.toggle_reaction(message_id, self.b, "👍")
        group = self.service.create_group_chat("Equipe", self.a, [self.b])
        self.service.send_message(group, self.a, "y", [{"file_name": "b.txt", "data_b64": "eQ=="}])
        self.service.delete_conversation(group, self.a)
        with self.db.connect() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM message_attachments").fetchone()[0], 1)
        self.service.purge_expired_messages()  # nothing expired; must not fail


class QtBattleFichasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_window_activation_marks_open_chat_read_once_and_only_with_a_chat(self):
        from types import SimpleNamespace
        from PySide6.QtCore import QEvent
        window = MainWindow(_player_auth())
        try:
            window.auth = SimpleNamespace(busy=False, sessionActive=True)
            window.nav.setCurrentRow(4)
            window.workspace_tabs.setCurrentIndex(0)
            marks, queued = [], []
            window.operations.mark_conversation_read = lambda *args: marks.append(args) or 0
            window._refresh_message_badge = lambda: None

            def fake_run(operation, success, label="", quiet=False, queue=None, on_error=None):
                queued.append(queue)
                success(operation())
                return True
            window._run = fake_run
            window.isActiveWindow = lambda: True
            event = QEvent(QEvent.Type.ActivationChange)

            window._selected_conversation = None
            window.changeEvent(event)
            self.assertEqual(marks, [])

            window._selected_conversation = 7
            window.changeEvent(event)
            self.assertEqual(len(marks), 1)
            self.assertEqual(marks[0][0], 7)
            self.assertEqual(queued, [True])        # never dropped behind a user request

            window.isActiveWindow = lambda: False
            window.changeEvent(event)
            self.assertEqual(len(marks), 1)
        finally:
            window.close()

    def test_poll_that_started_inactive_marks_read_when_window_is_active_on_return(self):
        from types import SimpleNamespace
        window = MainWindow(_player_auth())
        try:
            window.nav.setCurrentRow(4)
            window.workspace_tabs.setCurrentIndex(0)
            window._selected_conversation = 7
            window._message_max_id = 1
            calls = []
            window._mark_open_chat_read = lambda: calls.append(1)
            window._append_new_messages = lambda *_a: None
            window.operations.message_poll = lambda *_a, **_k: {
                "latest_message_id": 2, "messages": [{"id": 2, "sender_id": 1}],
                "unread": None, "typing": [], "reactions_token": None, "reactions": None,
            }
            window._absorb_pictures = lambda *_a: None
            window.auth = SimpleNamespace(busy=False, sessionActive=True, run_background=_run_now)
            window.isActiveWindow = lambda: False
            window._poll_messages()
            self.assertEqual(calls, [])             # still in the background

            real = window.isActiveWindow
            state = iter([False, True])             # inactive at start, active when the answer lands
            window.isActiveWindow = lambda: next(state)
            window._poll_messages()
            self.assertEqual(calls, [1])
        finally:
            window.close()

    def test_players_get_battle_in_the_menu_only_while_live(self):
        window = MainWindow(_player_auth())
        try:
            self.assertTrue(window.nav.isRowHidden(9))
            self.assertEqual(window.page_names[9], "BATTLE")
            self.assertTrue(window.session_gm_bar.isHidden())
            with patch.object(window, "load_session_state"):
                window._live_battle_changed({"id": 5, "title": "Docas"})
            self.assertFalse(window.nav.isRowHidden(9))
            self.assertIn("LIVE", window.nav.item(9).text())
            self.assertEqual(window._session_id(), 5)
            window.nav.setCurrentRow(9)
            with patch.object(window, "load_session_state"):
                window._live_battle_changed(None)
            self.assertTrue(window.nav.isRowHidden(9))
            self.assertEqual(window.nav.currentRow(), 0)
        finally:
            window.close()

    def test_own_pin_shows_roll_initiative_and_ficha_dice(self):
        window = MainWindow(_player_auth())
        try:
            window._live_battle_id = 3
            state = {
                "admin": False, "order": [9],
                "session": {"id": 3, "title": "Docas", "status": "BATTLE", "phase": "ROLLING",
                            "battle_round": 0, "grid_cols": 6, "grid_rows": 4, "tiles": {}, "log": [],
                            "version": 2, "token": "2:0:1", "background_version": 0},
                "pins": [
                    {"id": 7, "kind": "PLAYER", "name": "Raiva", "grid_x": 1, "grid_y": 1, "hp": 38,
                     "max_hp": 60, "fv": 50, "max_fv": 50, "state": "HURT", "hidden": False, "own": True,
                     "awaiting_roll": True, "sheet_id": 4, "attributes": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
                     "custom_dice": ["fogo"], "conditions": [{"name": "SANGRANDO", "rounds": 2}]},
                    {"id": 9, "kind": "ENEMY", "name": "Thug", "grid_x": 3, "grid_y": 2, "state": "INTACT",
                     "hidden": False, "own": False, "initiative": 12, "conditions": []},
                ],
            }
            window._show_session_state(state)
            self.assertFalse(window.battle_me_box.isHidden())
            self.assertFalse(window.battle_roll_initiative.isHidden())
            self.assertTrue(window.battle_use_perk.isHidden())           # still rolling: no perks yet
            fighting = {**state, "session": {**state["session"], "phase": "BATTLE", "battle_round": 1,
                                             "turn_pin_id": 9, "token": "2:0:2"},
                        "requests": [{"id": 5, "kind": "PERK", "pin_id": 7, "label": "Seleção Genética",
                                      "payload": {"note": "reroll"}}]}
            window._show_session_state(fighting)
            self.assertFalse(window.battle_use_perk.isHidden())
            self.assertIn("✨ Seleção Genética — waiting for the GM", window.battle_me_stats.text())
            options = [{"key": "bsh_selecao", "name": "Seleção Genética", "effect": "rerrola", "limit":
                        "1x por batalha", "left": 0},
                       {"key": "bio_estrutural", "name": "Aprimoramento Estrutural", "effect": "+3", "limit": "",
                        "left": None}]
            picked = {"key": "bio_estrutural", "target": None, "choice": "vigor", "amount": None, "note": "x"}
            with patch("qt_app.PerkDialog.exec", return_value=QDialog.DialogCode.Accepted), \
                    patch("qt_app.PerkDialog.result_args", return_value=picked), \
                    patch.object(window, "_run") as run:
                window._perk_dialog({"id": 7}, options)          # 10.19: the new window
                self.assertEqual(run.call_args.args[2], "USING A PERK")
            with patch("qt_app.QMessageBox.information") as told:
                window._perk_dialog({"id": 7}, [])
                told.assert_called_once()
            window._show_session_state(state)
            self.assertIn("ROLLING INITIATIVE", window.battle_banner_turn.text())
            texts = [b.text() for b in window.battle_me_rolls.findChildren(QPushButton)]
            self.assertIn("VIGOR (6d20)", texts)
            self.assertIn("SANGRANDO", window.battle_me_stats.text())
            self.assertEqual(window._battle_version, "2:0:1")
            with patch.object(window, "_run") as run:
                window.roll_my_initiative()
                self.assertEqual(run.call_args.args[2], "ROLLING INITIATIVE")
        finally:
            window.close()

    def test_gm_sees_battle_controls_by_phase(self):
        window = MainWindow(_Auth())
        try:
            window.session_selector.addItem("Docas", 3)
            state = {
                "admin": True, "order": [], "active_operation_id": None,
                "session": {"id": 3, "title": "Docas", "status": "SETUP", "phase": "SETUP",
                            "battle_round": 0, "grid_cols": 6, "grid_rows": 4, "tiles": {}, "log": [],
                            "version": 1, "token": "1:0:0", "background_version": 0},
                "pins": [{"id": 1, "kind": "ENEMY", "name": "Thug", "grid_x": 1, "grid_y": 1, "hp": 5,
                          "max_hp": 10, "state": "HURT", "hidden": False, "own": False,
                          "conditions": [{"name": "ATORDOADO", "rounds": 1}]}],
            }
            window._show_session_state(state)
            self.assertTrue(window.session_buttons["start"].isEnabled())
            self.assertFalse(window.session_buttons["next"].isEnabled())
            self.assertIn("operation", window.session_buttons["start"].toolTip())
            window.battle_board.select_pin(1)
            window._show_battle_pin(1)
            chips = [b.text() for b in window.battle_conditions_box.findChildren(QPushButton)]
            self.assertEqual(chips, ["ATORDOADO · 1"])
        finally:
            window.close()

    def test_players_view_hides_gm_only_data(self):
        state = {"admin": True, "order": [1, 2, 3], "session": {}, "pins": [
            {"id": 1, "kind": "ENEMY", "name": "A", "hp": 3, "max_hp": 9, "preset_initiative": 4},
            {"id": 2, "kind": "ENEMY", "name": "B", "hidden": True},
            {"id": 3, "kind": "PLAYER", "name": "C", "hp": 5, "max_hp": 5, "fv": 9, "own": True},
        ]}
        view = players_view(state)
        self.assertEqual(view["order"], [1, 3])
        self.assertNotIn("hp", view["pins"][0])
        self.assertNotIn("preset_initiative", view["pins"][0])
        self.assertNotIn("fv", view["pins"][1])
        self.assertFalse(view["admin"])
        # Lasting effects on the TV: like a player's own screen.
        state["session"] = {"fog": {"on": True, "revealed": ["1,1", "2,2"]}, "effects": [
            {"owner_pin_id": 1, "kind": "ARMADILHA", "cells": [[1, 1]], "expr": "1d6"},   # enemy trap
            {"owner_pin_id": 2, "kind": "ZONA", "cells": [[1, 1]], "expr": "1d4"},        # hidden owner
            {"owner_pin_id": 3, "kind": "ZONA", "cells": [[2, 2], [5, 5]], "expr": "1d4"},  # half in fog
        ], "tiles": {}}
        state["pins"][0].update(grid_x=1, grid_y=1)
        state["pins"][2].update(grid_x=2, grid_y=2)
        state["requests"] = [{"id": 9}]
        view = players_view(state)
        self.assertEqual([(e["owner_pin_id"], e["cells"]) for e in view["session"]["effects"]], [(3, [[2, 2]])])
        self.assertEqual(view["requests"], [])

    def test_messages_loaded_for_a_conversation_left_meanwhile_arent_shown(self):
        window = MainWindow(_Auth())
        try:
            window._conversation_rows = []
            window._selected_conversation = 2               # B was clicked while A loaded
            reloads = []
            window._run = lambda operation, success, label, **_k: reloads.append(label)
            with_a = [{"id": 7, "sender_id": 3, "message_text": "msg de A", "created_at": "2026-01-02T09:30:00+00:00",
                       "display_name": "Bob", "attachments": [], "reactions": []}]
            window._show_messages(with_a, 1)                 # A's result arrives late
            from PySide6.QtWidgets import QLabel
            texts = [label.text() for label in window.message_contents.findChildren(QLabel)]
            self.assertNotIn("msg de A", texts)
            self.assertEqual(reloads, ["LOADING MESSAGES"])   # B is loaded instead
            window._show_messages(with_a, 2)
            self.assertEqual(window._message_max_id, 7)
        finally:
            window.close()

    def test_every_press_of_a_vida_step_button_counts(self):
        window = MainWindow(_Auth())
        try:
            window.battle_board.selected_pin = 4
            calls = []
            window.auth.run_background = lambda *_a: False   # a request is still running
            window.auth.busy = True
            for _press in range(3):
                window._battle_quick_hp(-5)
            calls = [item[2] for item in getattr(window, "_request_queue", [])]
            self.assertEqual(len(calls), 3)                   # all queued, none dropped
            self.assertTrue(all(label.startswith("UPDATING HP #") for label in calls))
        finally:
            window.close()

    def test_quick_actions_on_different_things_all_go_through(self):
        window = MainWindow(_Auth())
        try:
            window.auth.run_background = lambda *_a: False   # a request is still running
            window.auth.busy = True
            window._battle_pin_moved(1, 2, 2)
            window._battle_pin_moved(2, 3, 3)                 # another enemy dragged right after
            window.toggle_reaction(10, "👍")
            window.toggle_reaction(11, "❤")                  # another message
            window._resolve_damage_request(5, True)
            window._resolve_damage_request(6, True)           # another request
            window._resolve_damage_request(6, True)           # double click: ignored
            labels = [item[2] for item in window._request_queue]
            self.assertEqual(sum(label.startswith("MOVING PIN") for label in labels), 2)
            self.assertEqual(sum(label.startswith("REACTING") for label in labels), 2)
            self.assertEqual(sum(label.startswith("APPLYING REQUEST") for label in labels), 2)
            window._rows["notification"] = 3
            window.mark_notification_read()
            window._rows["notification"] = 4                   # the next alert, right after
            window.mark_notification_read()
            labels = [item[2] for item in window._request_queue]
            self.assertEqual(sum(label.startswith("UPDATING NOTIFICATION #") for label in labels), 2)
        finally:
            window.close()

    def test_pin_editor_keeps_gm_edits_and_saves_only_what_changed(self):
        window = MainWindow(_Auth())
        try:
            def state(hp):
                pin = {"id": 5, "name": "Thug", "kind": "ENEMY", "state": "HURT", "hp": hp, "max_hp": 10,
                       "hidden": False, "sheet_id": None, "move_speed": 5, "preset_initiative": None,
                       "conditions": []}
                return {"session": {"id": 1}, "pins": [pin], "admin": True}
            window._battle_state = state(10)
            window._show_battle_pin(5)
            window.battle_hidden.click()                    # the GM ticks HIDDEN...
            window._battle_state = state(4)                 # ...a player hits the Thug meanwhile
            window._show_battle_pin(5)                      # the 3 s refresh arrives
            self.assertTrue(window.battle_hidden.isChecked())   # the GM's edit survives
            sent = {}
            window.battle_board.selected_pin = 5
            window.battle.update_pin = lambda pin_id, actor, **changes: sent.update(changes)
            window._battle_call = lambda operation, label: operation()
            window._save_battle_pin()
            self.assertEqual(sent, {"hidden": True})        # the old HP 10 is not written back
            window._show_battle_pin(5)
            self.assertEqual(window.battle_hp.value(), 4)   # after saving, fields follow the server again
        finally:
            window.close()

    def test_request_amounts_keep_edits_heal_and_count_in_accept_all(self):
        from PySide6.QtWidgets import QSpinBox
        window = MainWindow(_Auth())
        try:
            def request(rid, total):
                return {"id": rid, "kind": "DAMAGE", "pin_name": "Raiva", "target_name": "Ana", "label": "cura",
                        "expr": "-1d6", "details": [], "total": total, "payload": {}}
            state = {"admin": True, "pins": [], "requests": [request(1, -4), request(2, 5)]}
            window._show_damage_requests(state)
            boxes = window.battle_requests_box.findChildren(QSpinBox)
            self.assertEqual(boxes[0].value(), -4)              # healing isn't clamped to 0 any more
            boxes[1].setValue(2)                                # the GM lowers the 2nd one...
            state["requests"].append(request(3, 6))             # ...and a new request arrives
            window._show_damage_requests(state)
            from PySide6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)   # the old rows go
            boxes = window.battle_requests_box.findChildren(QSpinBox)
            self.assertEqual([box.value() for box in boxes], [-4, 2, 6])   # the edit survived
            sent = []
            window.battle.resolve_damage_request = lambda rid, accept, actor, amount=None: sent.append((rid, amount))
            window._battle_call = lambda operation, label: operation()
            window._resolve_damage_requests([1, 2, 3], True)
            self.assertEqual(sent, [(1, None), (2, 2), (3, None)])          # ACCEPT ALL uses the edit
        finally:
            window.close()

    def test_players_link_discord_with_a_code_not_by_typing_an_id(self):
        window = MainWindow(_player_auth())
        try:
            self.assertTrue(window.discord_id_input.isReadOnly())        # can't type someone else's id
            window._run = lambda operation, success, label, **_k: _run_now(operation, success, None)
            window.sheets = type("S", (), {"create_link_code": lambda self, uid: "K7Q2XB"})()
            window.link_discord()
            self.assertIn("!vincular K7Q2XB", window.discord_id_status.text())
            self.assertTrue(window._discord_link_timer.isActive())
            window.db = type("D", (), {"get_user": lambda self, uid: {"id": uid, "discord_id": "4242"}})()
            window.fichas_view.refresh = lambda **_k: None
            window._check_discord_link()                                 # the bot linked it meanwhile
            self.assertEqual(window.discord_id_input.text(), "4242")
            self.assertFalse(window._discord_link_timer.isActive())
        finally:
            window.close()
        gm = MainWindow(_Auth())
        try:
            self.assertFalse(gm.discord_id_input.isReadOnly())          # the GM may still type one
        finally:
            gm.close()

    def test_a_refused_pin_move_redraws_the_board(self):
        from unittest import mock
        window = MainWindow(_Auth())
        try:
            reloads = []
            window.load_session_state = lambda *a, **k: reloads.append(k)
            window.auth.run_background = lambda op, done, failed: (failed("Another pin is on that cell."), True)[1]
            with mock.patch("qt_app.QMessageBox.warning"):
                window._battle_pin_moved(1, 3, 3)
            self.assertEqual(len(reloads), 1)       # the pin goes back where the server has it
        finally:
            window.close()

    def test_late_session_or_search_result_loads_the_current_one(self):
        window = MainWindow(_Auth())
        try:
            calls = []
            window._run = lambda operation, success, label, **_k: calls.append((label, success))
            window._session_id = lambda: 7                       # session 7 is selected now
            window._battle_state = "untouched"
            window._show_session_state({"session": {"id": 3}, "pins": []})   # session 3 arrives late
            self.assertEqual(window._battle_state, "untouched")
            self.assertEqual([label for label, _s in calls], ["LOADING SESSION"])
            calls.clear()
            window.doc_search.setText("alpha")
            window.refresh_documents()
            window.doc_search.setText("alpha bravo")               # searched again meanwhile
            calls[0][1]([])                                      # "alpha" result arrives
            self.assertEqual([label for label, _s in calls], ["LOADING DOCUMENTS"] * 2)
        finally:
            window.close()

    def test_research_of_an_agent_left_meanwhile_isnt_shown(self):
        window = MainWindow(_Auth())
        try:
            window._research_view_user = 9                  # the GM now looks at agent 9
            reloads = []
            window._run = lambda operation, success, label, **_k: reloads.append(label)
            window._research_state = "untouched"
            window._show_research(({"nodes": []}, []), 5)    # agent 5's result arrives late
            self.assertEqual(window._research_state, "untouched")
            self.assertEqual(reloads, ["LOADING RESEARCH"])
        finally:
            window.close()

    def test_text_typed_while_a_message_is_sending_is_kept(self):
        window = MainWindow(_Auth())
        try:
            window._selected_conversation = None   # (open_conversation needs no data)
            sent_file, new_file = {"file_name": "a.png", "size_bytes": 10}, {"file_name": "b.png", "size_bytes": 10}
            window._pending_attachments = [sent_file, new_file]
            window.message_input.setText("oi tudo bem?")      # kept typing after "oi" was sent
            window._after_send("oi", [sent_file])
            self.assertEqual(window.message_input.text(), "tudo bem?")
            self.assertEqual(window._pending_attachments, [new_file])
            window.message_input.setText("outra coisa")         # cleared and rewritten meanwhile
            window._after_send("oi", [])
            self.assertEqual(window.message_input.text(), "outra coisa")
            window.message_input.setText("oi")
            window._after_send("oi", [new_file])
            self.assertEqual((window.message_input.text(), window._pending_attachments), ("", []))
        finally:
            window.close()

    def test_other_peoples_text_is_never_rendered_as_html(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel
        import qt_app
        window = MainWindow(_Auth())
        try:
            sneaky = 'oi <span style="font-size:300px">GRANDE</span> <img src="x">'
            window._render_message_bubbles([{
                "id": 1, "sender_id": 2, "message_text": sneaky, "created_at": "2026-01-02T09:30:00+00:00",
                "display_name": "<b>Bob</b>", "attachments": [], "reactions": []}])
            labels = window.message_contents.findChildren(QLabel)
            body = next(label for label in labels if label.objectName() == "messageBody")
            sender = next(label for label in labels if label.objectName() == "messageSender")
            self.assertEqual((body.text(), body.textFormat()), (sneaky, Qt.TextFormat.PlainText))
            self.assertEqual(sender.textFormat(), Qt.TextFormat.PlainText)
            for label in (window.chat_title, window.chat_typing, window.battle_me_name, window.session_status,
                          window.battle_banner_title, window.battle_banner_turn,
                          window.fichas_view.name_label, window.fichas_view.owner_label):
                self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
            self.assertNotIn("<b>", qt_app._text_tip("<b>x</b>"))
            board = window.battle_board
            board.set_state({"session": {"grid_cols": 4, "grid_rows": 4, "effects": [
                {"kind": "ZONA", "name": "<h1>Fogo</h1>", "owner_name": "<b>Bob</b>",
                 "rounds_left": 2, "cells": [[1, 1]]}]}, "pins": []}, 1)
            tip = board._effect_items[0].toolTip()
            self.assertIn("&lt;h1&gt;Fogo", tip)
            self.assertNotIn("<b>", tip)
        finally:
            window.close()

    def test_clicking_a_received_program_saves_it_instead_of_running_it(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        for name in ("mapa.exe", "foto.png.exe", "run.BAT", "x.ps1", "atalho.lnk", "evil.exe. "):
            self.assertTrue(MainWindow._runs_when_opened(name), name)
        for name in ("map.png", "notes.pdf", "som.mp3", "ficha.txt", "README"):
            self.assertFalse(MainWindow._runs_when_opened(name), name)
        window = MainWindow(_Auth())
        try:
            with patch.object(QMessageBox, "warning") as warned, \
                    patch.object(QFileDialog, "getSaveFileName", return_value=("", "")) as asked:
                window._open_attachment(6, "mapa.exe")          # cancelled save: nothing runs
                window._open_attachment(5, "map.png")           # a picture still opens on click
            warned.assert_called_once()
            asked.assert_called_once()
        finally:
            window.close()

    def test_chat_bubbles_show_files_and_reactions(self):
        window = MainWindow(_Auth())
        try:
            rows = [{"id": 1, "sender_id": 2, "message_text": "", "created_at": "2026-01-02T09:30:00+00:00",
                     "display_name": "Bob",
                     "attachments": [{"id": 5, "file_name": "map.png", "size_bytes": 900, "thumb_b64": PNG_1PX},
                                     {"id": 6, "file_name": "notes.pdf", "size_bytes": 2048, "thumb_b64": ""}],
                     "reactions": [{"emoji": "👍", "count": 2, "mine": True, "names": ["You", "Bob"]}]}]
            window._render_message_bubbles(rows)
            buttons = window.message_contents.findChildren(QPushButton)
            names = {b.objectName() for b in buttons}
            self.assertTrue({"attachmentImage", "attachmentFile", "reactionChip", "reactionAdd"} <= names)
            chip = next(b for b in buttons if b.objectName() == "reactionChip")
            self.assertEqual(chip.text(), "👍 2")
            self.assertTrue(chip.isChecked())
            window._fill_reaction_bar(1, [])
            self.application.processEvents()
            from PySide6.QtCore import QEvent
            self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
            remaining = [b for b in window.message_contents.findChildren(QPushButton) if b.objectName() == "reactionChip"]
            self.assertEqual(remaining, [])
        finally:
            window.close()

    def test_arsenal_cards_have_icons_and_new_badges(self):
        self.assertEqual(auto_icon("Arma de Fogo de Médio Calibre"), "pistol")
        self.assertEqual(auto_icon("Máscara de Gás Facial"), "mask")
        self.assertEqual(icon_for({"name": "Lanterna Tática", "icon": "grenade"}), "grenade")
        window = MainWindow(_Auth())
        try:
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            window._show_resources((
                {"credit_grade": "AGENTE", "resources_balance": 1, "data_balance": 1},
                [{"id": 4, "name": "Granada de Sinestesia", "tier": 3, "category": "CONTROLE",
                  "required_grade": "RECRUTA", "resource_cost": 0, "data_cost": 0, "active": True,
                  "created_at": now},
                 {"id": 5, "name": "Old Kit", "tier": 1, "category": "UTILIDADES",
                  "required_grade": "RECRUTA", "resource_cost": 0, "data_cost": 0, "active": True,
                  "created_at": "2020-01-01T00:00:00+00:00"}],
                [], [],
            ))
            first = window.arsenal_list.itemWidget(window.arsenal_list.item(0))
            self.assertTrue(first.findChildren(QLabel, "arsenalIcon"))
            self.assertIn("NEW", window.arsenal_list.item(0).text())
            self.assertNotIn("NEW", window.arsenal_list.item(1).text())
        finally:
            window.close()

    def test_fichas_page_lists_and_collects_a_sheet(self):
        window = MainWindow(_Auth())
        try:
            view = window.fichas_view
            header = view.dice_table.horizontalHeader()               # attack first, then damage
            self.assertEqual([view.dice_table.horizontalHeaderItem(header.logicalIndex(position)).text()
                              for position in range(view.dice_table.columnCount())],
                             ["NAME", "TYPE", "ACERTO", "DANO", "MODE", "ATTACK", "COST", "ON HIT", "HITS YOU"])
            sheet = {"id": 1, "name": "Raiva", "owner_discord_id": "5", "owner_name": "Flowerman",
                     "version": 3, "updated_by": "DISCORD", "editable": True, "data": {
                         "principal": True, "atributos": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
                         "vida": 60, "vida_atual": 38, "forca_vontade": 50, "forca_vontade_atual": 50,
                         "poderes": {"emissor": 0, "intensificador": 2, "manipulador": 1, "acumulador": 2},
                         "equipamentos": {"cabeca": None, "torso": None, "pernas": None, "botas": None,
                                          "luvas": None, "arma": "Glock", "apetrechos": ["Cinto_espacial"]},
                         "dados": {"vigor": {"modo": "qualitativo"}, "tecnica": {"modo": "qualitativo"},
                                   "mente": {"modo": "qualitativo"}, "nucleo": {"modo": "qualitativo"},
                                   "custom": {"fogo": {"expr": "2d3", "modo": "quantitativo"}}}}}
            view._show(([sheet], "1:3", ["Lanterna Tática"], None))
            self.assertIn("Raiva ★", view.sheet_list.item(0).text())
            self.assertEqual(view.vida_bar.format(), "38 / 60")
            self.assertIn("0 of 5", view.powers_title.text())
            self.assertFalse(view.save_button.isEnabled())
            self.assertEqual(view.attr_spins["vigor"].maximum(), 5)   # limit 4, but 5 from before stays
            view.attr_spins["vigor"].setValue(4)
            self.assertTrue(view.save_button.isEnabled())
            self.assertIn("= 6 blocos", view.movement_label.text())  # 3 + (4 + 2) // 2
            attributes, modes, powers, equipment, custom = view._collect()
            self.assertEqual(attributes["vigor"], 4)
            self.assertEqual(equipment["arma"], "Glock")
            self.assertEqual(equipment["apetrechos"], ["Cinto_espacial"])
            self.assertEqual(custom, {"fogo": {"expr": "2d3", "modo": "quantitativo"}})
            # 10.16: ON HIT (the condition the die leaves on whoever it hits).
            view.dice_table.item(0, 7).setText("envenenado 2")
            self.assertEqual(view._collect()[4]["fogo"]["condicao"], {"nome": "ENVENENADO", "rodadas": 2})
            view.dice_table.item(0, 7).setText("ENVENENADO 99")
            with self.assertRaisesRegex(ValueError, "fogo ON HIT"):
                view._collect()
            view.dice_table.item(0, 7).setText("")
            # +1 VIDA (or a reload) with that unsaved edit: the edit stays, the
            # bar moves (the whole editor used to refill and drop the edit).
            healed = {**sheet, "version": 4, "data": {**sheet["data"], "vida_atual": 39}}
            view._show(([healed], "1:4", ["Lanterna Tática"], None))
            self.assertEqual(view.attr_spins["vigor"].value(), 4)
            self.assertTrue(view.save_button.isEnabled())
            self.assertEqual(view.vida_bar.format(), "39 / 60")
            view._set_dirty(False)                                  # saved: a reload refills it all
            view._show(([healed], "1:4", ["Lanterna Tática"], None))
            self.assertEqual(view.attr_spins["vigor"].value(), 5)
        finally:
            window.close()


def _battle_state(admin, fog=None, phase="BATTLE", turn=7):
    return {
        "admin": admin, "order": [7, 9], "active_operation_id": 1,
        "session": {"id": 3, "title": "Docas", "status": "BATTLE", "phase": phase,
                    "battle_round": 1 if phase == "BATTLE" else 0, "turn_pin_id": turn,
                    "grid_cols": 8, "grid_rows": 6, "tiles": {"2,1": "WALL"}, "log": [],
                    "version": 2, "token": "2:0:1", "background_version": 0,
                    "fog": fog or {"on": False, "revealed": []}},
        "pins": [
            {"id": 7, "kind": "PLAYER", "name": "Raiva", "grid_x": 1, "grid_y": 1, "hp": 38,
             "max_hp": 60, "fv": 50, "max_fv": 50, "state": "HURT", "hidden": False, "own": not admin,
             "initiative": 15, "sheet_id": 4, "move_speed": 2, "turn_origin": "1,1",
             "attributes": {"vigor": 5, "tecnica": 2, "mente": 4, "nucleo": 5},
             "custom_dice": ["fogo"], "conditions": []},
            {"id": 9, "kind": "ENEMY", "name": "Thug", "grid_x": 5, "grid_y": 4, "state": "INTACT",
             "hidden": False, "own": False, "initiative": 12, "conditions": [], "move_speed": 6},
        ],
    }


class QtUpgrade104Tests(unittest.TestCase):
    """10.4: startup without stray windows, chat auto-scroll, dimmed arsenal,
    player VIDA/FV, damage targets, fog, movement range, your-turn alert."""

    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_building_the_window_opens_no_stray_windows(self):
        from PySide6.QtCore import QEvent, QObject

        shown = []

        class Spy(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Type.Show and getattr(obj, "isWindow", lambda: False)():
                    shown.append(type(obj).__name__)
                return False

        spy = Spy()
        self.application.installEventFilter(spy)
        try:
            for auth in (_Auth(), _player_auth()):
                window = MainWindow(auth)
                window.close()
        finally:
            self.application.removeEventFilter(spy)
        self.assertEqual(shown, [])  # buttons used to flash as their own windows at login

    def test_crt_starts_dark_for_the_power_on(self):
        window = MainWindow(_Auth())
        try:
            if window._crt_enabled:
                self.assertEqual(window.crt_overlays[0].power, 0.0)
        finally:
            window.close()

    def test_chat_sticks_to_the_newest_message(self):
        window = MainWindow(_Auth())
        try:
            rows = [{"id": i, "sender_id": 2, "message_text": f"line {i} " * 20, "display_name": "Bob",
                     "created_at": "2026-01-02T09:30:00+00:00", "attachments": [], "reactions": []}
                    for i in range(1, 40)]
            window.resize(1100, 700)
            window.show()
            window.nav.setCurrentRow(4)
            window._render_message_bubbles(rows)
            for _ in range(5):
                self.application.processEvents()
            self.assertGreater(window.message_scroll.verticalScrollBar().maximum(), 0)
            bar = window.message_scroll.verticalScrollBar()
            self.assertTrue(window.message_scroller.stick)
            window.message_scroller.scroll_to_bottom(animated=False)
            self.assertEqual(bar.value(), bar.maximum())
            # Reading history: an incoming message does not yank you down.
            bar.setValue(0)
            window.message_scroller._user_moved(0)
            self.assertFalse(window.message_scroller.stick)
            more = [dict(rows[0], id=99, message_text="new")]
            window._render_message_bubbles(more, append=True)
            self.assertFalse(window.message_scroller.stick)
            # Your own message always brings you to the bottom.
            window._render_message_bubbles([dict(rows[0], id=100, sender_id=1)], append=True)
            self.assertTrue(window.message_scroller.stick)
        finally:
            window.close()

    def test_items_you_cannot_get_are_dimmed_not_hidden(self):
        window = MainWindow(_player_auth())
        try:
            window._show_resources((
                {"credit_grade": "RECRUTA", "resources_balance": 2, "data_balance": 0},
                [{"id": 1, "name": "Kit", "tier": 1, "category": "UTILIDADES", "required_grade": "RECRUTA",
                  "resource_cost": 1, "data_cost": 0, "active": True},
                 {"id": 2, "name": "Colete", "tier": 3, "category": "COMBATE", "required_grade": "RECRUTA",
                  "resource_cost": 1, "data_cost": 0, "active": True},
                 {"id": 3, "name": "Drone", "tier": 1, "category": "CONTROLE", "required_grade": "RECRUTA",
                  "resource_cost": 5, "data_cost": 0, "active": True}],
                [], [], {1: "RECRUTA", 2: "AGENTE", 3: "AGENTE ESPECIAL", 4: "AGENTE CHEFE", 5: "ESPECIALISTA"},
            ))
            self.assertEqual(window.arsenal_list.count(), 3)  # nothing disappears
            rows = [window.arsenal_list.itemWidget(window.arsenal_list.item(i)) for i in range(3)]
            locked = [bool(row.property("locked")) for row in rows]
            self.assertEqual(locked, [False, True, False])     # 10.24: money doesn't lock (the cart is free)
            texts = [" ".join(l.text() for l in row.findChildren(QLabel)) for row in rows]
            self.assertIn("NEEDS GRADE AGENTE ESPECIAL", texts[1])
            self.assertIn("MORE THAN YOU HAVE", texts[2])
            buttons = [next(b for b in row.findChildren(QPushButton) if b.text() == "ADD") for row in rows]
            self.assertEqual([b.isEnabled() for b in buttons], [True, False, True])
        finally:
            window.close()

    def test_player_box_controls_vida_fv_and_damage_targets(self):
        window = MainWindow(_player_auth())
        try:
            window._live_battle_id = 3
            with patch.object(window, "_your_turn_alert") as alert:
                window._show_session_state(_battle_state(admin=False))
                alert.assert_called_once()
                window._show_session_state(_battle_state(admin=False))  # same turn: no second alert
                alert.assert_called_once()
            self.assertIn("YOUR TURN", window.battle_banner_turn.text())
            self.assertTrue(window.battle_me_vitals.isHidden())   # 10.23: in the fight the app keeps VIDA / FV
            with patch.object(window, "_run") as run:
                window._adjust_my_vitals("vida", -1)
                window._adjust_my_vitals("vida", -1)
                window._adjust_my_vitals("fv", 5)
                self.assertEqual(window._pending_vitals, {"vida": -2, "fv": 5})
                window._send_my_vitals()
                self.assertTrue(run.call_args.args[2].startswith("UPDATING VIDA / FV #"))
            combos = window.battle_me_rolls.findChildren(type(window.session_brush))
            target = next(c for c in combos if c.findData(9) >= 0)
            self.assertEqual(target.count(), 2)  # "no damage" + Thug
            with patch.object(window, "_run") as run:
                window._battle_roll(7, "fogo", QLabel(), 9)
                self.assertEqual(run.call_args.args[2], "ROLLING DAMAGE")
                window._battle_roll(7, "vigor", QLabel(), 9)  # attributes never deal damage
                self.assertEqual(run.call_args.args[2], "ROLLING")
        finally:
            window.close()

    def test_board_draws_fog_and_movement_range(self):
        from qt_session import BattleBoard

        board = BattleBoard()
        state = _battle_state(admin=False, fog={"on": True, "revealed": ["1,1", "2,2"]})
        board.set_state(state, 2)
        self.assertEqual(len(board._fog_cells), 8 * 6 - 2)
        self.assertIsNotNone(board._fog_layer)          # 10.24.1: one shape, not a square per cell
        origin, reach = board.reach_for(state["pins"][0])
        self.assertEqual(origin, (1, 1))
        self.assertNotIn((2, 1), reach)            # wall
        self.assertIn((3, 2), reach)               # 1 diagonal + 1 straight
        self.assertNotIn((3, 3), reach)            # 2 diagonals cost 1 + 2 = 3 > 2
        self.assertNotIn((4, 1), reach)            # 3 cells: too far
        self.assertTrue(board._range_items)        # own pin, its turn: range is drawn
        board.brush = "FOG_REVEAL"
        board.admin = True
        board._painted = []
        board._paint_at(board.cell_center(4, 4))
        self.assertIn("4,4", board.fog["revealed"])


if __name__ == "__main__":
    unittest.main()

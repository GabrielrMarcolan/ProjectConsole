"""10.3: player battle access, fichas page, arsenal icons, chat files/reactions."""
import base64
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.battle import players_view  # noqa: E402
from app.database import LSHDatabase  # noqa: E402
from app.operations import OperationService  # noqa: E402
from qt_app import MainWindow  # noqa: E402
from qt_icons import auto_icon, icon_for  # noqa: E402
from test_qt_app import _Auth  # noqa: E402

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
            view.attr_spins["vigor"].setValue(6)
            self.assertTrue(view.save_button.isEnabled())
            attributes, modes, powers, equipment, custom = view._collect()
            self.assertEqual(attributes["vigor"], 6)
            self.assertEqual(equipment["arma"], "Glock")
            self.assertEqual(equipment["apetrechos"], ["Cinto_espacial"])
            self.assertEqual(custom, {"fogo": {"expr": "2d3", "modo": "quantitativo"}})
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
            self.assertEqual(locked, [False, True, True])
            texts = [" ".join(l.text() for l in row.findChildren(QLabel)) for row in rows]
            self.assertIn("NEEDS GRADE AGENTE ESPECIAL", texts[1])
            self.assertIn("NOT ENOUGH RESOURCES", texts[2])
            buttons = [next(b for b in row.findChildren(QPushButton) if b.text() == "ACQUIRE") for row in rows]
            self.assertEqual([b.isEnabled() for b in buttons], [True, False, False])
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
            self.assertFalse(window.battle_me_vitals.isHidden())
            with patch.object(window, "_run") as run:
                window._adjust_my_vitals("vida", -1)
                window._adjust_my_vitals("vida", -1)
                window._adjust_my_vitals("fv", 5)
                self.assertEqual(window._pending_vitals, {"vida": -2, "fv": 5})
                window._send_my_vitals()
                self.assertEqual(run.call_args.args[2], "UPDATING VIDA / FV")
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
        self.assertEqual(len(board._fog_items), 8 * 6 - 2)
        origin, reach = board.reach_for(state["pins"][0])
        self.assertEqual(origin, (1, 1))
        self.assertNotIn((2, 1), reach)            # wall
        self.assertIn((3, 3), reach)               # 2 diagonal steps
        self.assertNotIn((4, 1), reach)            # 3 cells: too far
        self.assertTrue(board._range_items)        # own pin, its turn: range is drawn
        board.brush = "FOG_REVEAL"
        board.admin = True
        board._painted = []
        board._paint_at(board.cell_center(4, 4))
        self.assertIn("4,4", board.fog["revealed"])


if __name__ == "__main__":
    unittest.main()

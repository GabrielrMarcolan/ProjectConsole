"""10.24.1: the BATTLE page lagged. Every poll (and every change anyone made)
redrew the whole map (floor, image, tiles, grid, a square per fog cell), made
all the TURN ORDER cards again and refilled the log, on the window's thread;
the server read each ficha twice, one query per pin (a round trip each on the
real database), the heartbeat took three; the GM's clicks waited for the
battle events' upload; and a board load that ended after a newer one drew the
old board over it (a pin moved, jumped back, then forward again)."""
import collections
import contextlib
import gc
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.battle import BattleService  # noqa: E402
from app.database import LSHDatabase  # noqa: E402
from app.fichas import SheetService  # noqa: E402
from app.operations import OperationService  # noqa: E402
from qt_session import STATIC_TAG, BattleBoard  # noqa: E402
from test_qt_app import _Auth, _run_now  # noqa: E402
from test_qt_battle_fichas_messenger import _battle_state  # noqa: E402


def _app():
    return QApplication.instance() or QApplication([])


def _layer(board):
    return [item for item in board._scene.items() if item.parentItem() is None and item.data(1) == STATIC_TAG]


class BoardLayerTests(unittest.TestCase):
    def setUp(self):
        _app()
        self.board = BattleBoard()

    def test_a_poll_with_the_same_map_keeps_the_tiles_and_redraws_the_pins(self):
        state = _battle_state(admin=True)
        self.board.set_state(state, 1)
        layer = _layer(self.board)
        tile = self.board._tile_items[(2, 1)]
        token = self.board.tokens[7]
        state["pins"][0]["grid_x"] = 2           # a pin moved
        state["pins"][0]["grid_y"] = 2
        self.board.set_state(state, 1)
        self.assertIs(self.board._tile_items[(2, 1)], tile)
        self.assertEqual(set(map(id, _layer(self.board))), set(map(id, layer)))
        self.assertIsNot(self.board.tokens[7], token)
        self.assertEqual(self.board.tokens[7].pos(), self.board.cell_center(2, 2))
        self.assertEqual(len(self.board.tokens), 2)
        # The kept map stays on the board (on PySide6 6.12 it vanished at the 2nd poll: nothing in
        # Python held the floor / grid lines and parentItem() had handed them to Python).
        del layer, tile, token
        gc.collect()
        for _ in range(3):
            self.board.set_state(state, 1)
            gc.collect()
        self.assertEqual(len(_layer(self.board)), 1 + 1 + 9 + 7)     # floor, a wall, the grid lines
        state["session"]["fog"] = {"on": True, "revealed": ["1,1"]}
        self.board.admin = True
        for _ in range(3):
            self.board.set_state(state, 1)
            gc.collect()
        self.assertEqual(len(self.board._scene.items()), 1 + 1 + 16 + 2 + 2)   # + the fog and its hatch, 2 pins

    def test_a_changed_tile_redraws_the_layer(self):
        state = _battle_state(admin=True)
        self.board.set_state(state, 1)
        state["session"]["tiles"] = {"2,1": "WALL", "4,4": "WATER"}
        self.board.set_state(state, 1)
        self.assertIn((4, 4), self.board._tile_items)
        state["session"]["tiles"] = {}
        self.board.set_state(state, 1)
        self.assertEqual(self.board._tile_items, {})

    def test_a_painted_cell_redraws_that_cell_only(self):
        state = _battle_state(admin=True, fog={"on": True, "revealed": ["1,1"]})
        state["session"]["tiles"] = {"2,1": "WALL", "3,3": "WATER"}
        self.board.set_state(state, 1)
        wall, floor = self.board._tile_items[(2, 1)], self.board._layer_items[0]
        fog = self.board._fog_layer
        state["session"]["tiles"] = {"2,1": "WALL", "3,3": "HAZARD", "5,5": "WALL"}
        self.board.set_state(state, 1)
        self.assertIs(self.board._tile_items[(2, 1)], wall)            # untouched
        self.assertIs(self.board._layer_items[0], floor)
        self.assertIs(self.board._fog_layer, fog)                      # the fog didn't change
        self.assertEqual(self.board._drawn_tiles, {(2, 1): "WALL", (3, 3): "HAZARD", (5, 5): "WALL"})
        state["session"]["fog"] = {"on": True, "revealed": ["1,1", "5,5"]}
        self.board.set_state(state, 1)
        self.assertIsNot(self.board._fog_layer, fog)
        self.assertNotIn((5, 5), self.board._fog_cells)
        self.assertIs(self.board._tile_items[(2, 1)], wall)

    def test_a_fog_stroke_the_server_refused_is_undone(self):
        state = _battle_state(admin=True, fog={"on": True, "revealed": []})
        self.board.set_state(state, 1)
        self.board.brush = "FOG_REVEAL"
        self.board._painted = []
        self.board._paint_at(self.board.cell_center(4, 4))
        self.assertNotIn((4, 4), self.board._fog_cells)
        self.board.set_state(state, 1)                                 # the server kept it fogged
        self.assertIn((4, 4), self.board._fog_cells)

    def test_a_stroke_the_server_refused_is_undone_by_the_next_load(self):
        state = _battle_state(admin=True)
        self.board.set_state(state, 1)
        self.board.brush = "WATER"
        self.board._painted = []
        self.board._paint_at(self.board.cell_center(6, 5))
        self.assertIn((6, 5), self.board._tile_items)
        self.board.set_state(state, 1)            # the server has no water there
        self.assertNotIn((6, 5), self.board._tile_items)

    def test_a_new_map_image_redraws_the_layer(self):
        from PySide6.QtGui import QPixmap
        state = _battle_state(admin=True)
        self.board.set_state(state, 1)
        before = set(map(id, _layer(self.board)))
        picture = QPixmap(40, 30)
        picture.fill()
        self.board.set_background(picture, 50)
        self.board.set_state(state, 1)
        self.assertNotEqual(set(map(id, _layer(self.board))), before)
        self.assertTrue(any(item.zValue() == 0.5 for item in _layer(self.board)))       # the image

    def test_the_fog_is_one_shape_and_follows_the_brush(self):
        state = _battle_state(admin=False, fog={"on": True, "revealed": ["1,1", "2,2"]})
        self.board.set_state(state, 2)
        self.assertEqual(len(self.board._fog_cells), 8 * 6 - 2)
        fog_items = [item for item in _layer(self.board) if item.zValue() == 3]
        self.assertEqual(len(fog_items), 1)
        shape = fog_items[0].shape()
        self.assertFalse(shape.contains(self.board.cell_center(1, 1)))     # revealed
        self.assertTrue(shape.contains(self.board.cell_center(5, 5)))      # in the fog
        self.board.admin = True
        self.board.brush = "FOG_REVEAL"
        self.board._painted = []
        self.board._paint_at(self.board.cell_center(5, 5))
        self.assertNotIn((5, 5), self.board._fog_cells)
        fog_items = [item for item in self.board._scene.items() if item.parentItem() is None and item.zValue() == 3]
        self.assertEqual(len(fog_items), 1)
        self.assertFalse(fog_items[0].shape().contains(self.board.cell_center(5, 5)))
        state["session"]["fog"] = {"on": True, "revealed": [f"{x},{y}" for x in range(8) for y in range(6)]}
        self.board.set_state(state, 2)
        self.assertEqual(self.board._fog_cells, set())
        self.assertIsNone(self.board._fog_layer)

    def test_clearing_the_board_and_loading_again_works(self):
        state = _battle_state(admin=True, fog={"on": True, "revealed": []})
        self.board.set_state(state, 1)
        self.board.clear_board()
        self.board.set_state(state, 1)
        self.assertEqual(len(self.board._fog_cells), 48)
        self.assertIn((2, 1), self.board._tile_items)


class TurnCardsAndLogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        from qt_app import MainWindow
        self.window = MainWindow(_Auth())
        self.window._session_id = lambda: 3
        self.window._sync_token_images = lambda state: None

    def tearDown(self):
        self.window.close()

    def _card_widgets(self):
        listing = self.window.turn_order_list
        return [listing.itemWidget(listing.item(row)) for row in range(listing.count())]

    def test_a_pin_that_moved_keeps_the_cards_a_hurt_one_makes_them_again(self):
        state = _battle_state(admin=True)
        self.window._show_session_state(state)
        cards = self._card_widgets()
        self.assertEqual(len(cards), 2)
        state["pins"][0]["grid_x"] = 3
        self.window._show_session_state(state)
        self.assertEqual(self._card_widgets(), cards)
        state["pins"][0]["hp"] = 20
        self.window._show_session_state(state)
        self.assertNotEqual(self._card_widgets(), cards)
        self.assertEqual(self._card_widgets()[0].pin["hp"], 20)
        state["session"]["turn_pin_id"] = 9                          # the turn passed
        self.window._show_session_state(state)
        self.assertTrue(self._card_widgets()[1].current)

    def test_the_log_is_refilled_only_when_a_line_came_in(self):
        state = _battle_state(admin=True)
        state["session"]["log"] = ["12:00  Kai attacks", "12:01  Thug falls"]
        self.window._show_session_state(state)
        first = self.window.battle_log.item(0)
        self.assertEqual(first.text(), "12:01  Thug falls")
        self.window._show_session_state(state)
        self.assertIs(self.window.battle_log.item(0), first)
        state["session"]["log"] = state["session"]["log"] + ["12:02  Round 2"]
        self.window._show_session_state(state)
        self.assertEqual(self.window.battle_log.item(0).text(), "12:02  Round 2")
        self.assertEqual(self.window.battle_log.count(), 3)
        self.window._show_no_battle()
        self.window._show_session_state(state)
        self.assertEqual(self.window.battle_log.count(), 3)          # (cleared meanwhile: filled again)
        self.assertEqual(self.window.turn_order_list.count(), 2)


class PollLaneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        from qt_app import MainWindow
        self.window = MainWindow(_Auth())
        self.running = {}

        def run_poll(key, operation, success, failed):
            if key in self.running:
                return False
            self.running[key] = (operation, success, failed)
            return True

        self.window.auth = SimpleNamespace(run_poll=run_poll, _polls=self.running, busy=False,
                                           sessionActive=True, run_background=lambda *a: False)

    def tearDown(self):
        self.window.close()

    def finish(self, key, result):
        operation, success, _failed = self.running.pop(key)
        success(result)

    def test_a_load_running_when_the_user_acted_is_not_drawn_and_runs_again(self):
        shown = []
        self.window._show_session_state = shown.append
        self.window._session_id = lambda: 3
        self.window.load_session_state(3, quiet=True)          # a poll's load...
        self.window._user_acted()                              # ...the player's move lands meanwhile...
        self.window.load_session_state(3, quiet=True)          # ...and its own reload (it used to be dropped)
        self.finish("battle-state", "old")                      # the first one read the board before the move
        self.assertEqual(shown, [])
        self.assertIn("battle-state", self.running)             # asked again
        self.finish("battle-state", "new")
        self.assertEqual(shown, ["new"])
        self.assertNotIn("battle-state", self.running)

    def test_polls_asking_while_a_load_runs_never_starve_the_board(self):
        # (a first version dropped any result a newer call came in for: on a slow link, with a
        # load longer than the poll, nothing was ever drawn)
        shown = []
        self.window._show_session_state = shown.append
        self.window.load_session_state(3, quiet=True)
        for turn in range(5):
            self.window.load_session_state(3, quiet=True)      # asked again while it runs
            self.finish("battle-state", f"board {turn}")
        self.assertEqual(shown, [f"board {turn}" for turn in range(5)])

    def test_the_board_waits_for_the_players_own_moves(self):
        # A quick walk of several steps: each step's reload drew the pin back on the step the
        # server had reached (it jumped back and forth); the last move's reload draws it.
        shown = []
        self.window._show_session_state = shown.append
        self.window._session_id = lambda: 3
        moves = []
        self.window._run_step = lambda operation, success, label, on_error=None: moves.append((success, on_error))
        self.window._battle_pin_moved(7, 2, 1)
        self.window._battle_pin_moved(7, 3, 1)
        moves[0][0]({})                                         # 1st step saved, 2nd still on its way
        self.finish("battle-state", "pin on step 1")
        self.assertEqual(shown, [])
        moves[1][1]()                                           # the 2nd one refused: the pin goes back
        self.finish("battle-state", "pin on step 1")
        self.assertEqual(shown, ["pin on step 1"])
        self.window._battle_pin_moved(7, 4, 1)                  # one that never comes back...
        self.window._moves_sent_at -= 16
        self.window.load_session_state(3, quiet=True)
        self.finish("battle-state", "polled")
        self.assertEqual(shown[-1], "polled")                   # ...doesn't freeze the board

    def test_a_load_that_ends_after_a_newer_one_is_not_drawn(self):
        shown = []
        self.window._show_session_state = shown.append
        lanes = []
        self.window._run = lambda operation, success, label, **k: lanes.append(success) or True
        self.window.load_session_state(3, quiet=True)          # refresh lane (older)
        self.window.load_session_state(3)                      # request lane (newer: after a GM action)
        lanes[0]("after the action")
        self.finish("battle-state", "before the action")
        self.assertEqual(shown, ["after the action"])

    def test_battle_events_go_on_the_refresh_lane_and_none_is_lost(self):
        self.window.user["role"] = "ADMIN"
        sent = []
        import qt_app
        with unittest.mock.patch.object(qt_app, "is_admin_role", lambda role: True):
            calls = []
            self.window.battle.claim_events = lambda actor: calls.append(actor) or [{"id": len(calls)}]
            with unittest.mock.patch("discord_webhooks.get_webhook_url", lambda kind: "http://hook"), \
                    unittest.mock.patch("discord_webhooks.send_battle_events",
                                        lambda events, **k: sent.extend(events)):
                self.window._post_battle_events()
                self.window._post_battle_events()               # an action's events while the 1st runs
                self.assertIn("battle-events", self.running)
                self.finish("battle-events", [{"id": 1}])
                self.finish("battle-events", [{"id": 2}])
        self.assertEqual(sent, [{"id": 1}, {"id": 2}])          # both delivered (claimed = gone from the queue)


    def test_the_map_refresh_goes_on_the_lane_and_a_click_meanwhile_wins(self):
        # The 8 s map refresh took the request slot: a click on the map waited behind it
        # ("QUEUED"). It runs beside it now, and what it read before the click isn't drawn.
        shown = []
        self.window._show_map_plots = shown.append
        self.window.refresh_map(quiet=True)
        self.assertIn("map-plots", self.running)
        self.window._user_acted()                       # the GM captures a plot meanwhile
        self.finish("map-plots", "before the click")
        self.assertEqual(shown, [])
        self.finish("map-plots", "after the click")     # asked again by itself
        self.assertEqual(shown, ["after the click"])

    def test_the_map_refresh_does_not_wait_for_a_busy_request_slot(self):
        calls = []
        self.window.refresh_map = lambda quiet=False: calls.append(quiet)
        self.window.isVisible = lambda: True
        self.window.nav.currentRow = lambda: 3
        self.window.workspace_tabs.currentIndex = lambda: 0
        self.window.auth.busy = True                    # the user's own request is running
        self.window._auto_refresh_map()
        self.assertEqual(calls, [True])
        self.running["map-plots"] = None                # one already on its way: no second one
        self.window._auto_refresh_map()
        self.assertEqual(calls, [True])

class ServerRoundTripTests(unittest.TestCase):
    def setUp(self):
        self.db = LSHDatabase(Path(tempfile.mkdtemp()) / "lag.sqlite3")
        db = self.db
        self.gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        self.players = [db.create_user(f"p{i}", f"P{i}", "secure-password-456", rank="AGENTE") for i in range(4)]
        sheets = SheetService(db)
        OperationService.require_mission = False
        self.ops = OperationService(db)
        self.ops.start_operation("Op", self.players, self.gm)
        self.battle = BattleService(db)
        self.session = self.battle.create_session("Docas", 12, 9, self.gm)
        for i, user in enumerate(self.players):
            sheets.set_discord_id(user, str(70 + i), self.gm)
            sheet = sheets.create_sheet(f"Hero{i}", 2, 2, 1, 1, user)
            sheet = sheet["id"] if isinstance(sheet, dict) else sheet
            # (linked by the ficha only: the pin has no user, it's theirs through the Discord id)
            self.battle.add_pin(self.session, "PLAYER", f"Hero{i}", self.gm, sheet_id=sheet, x=i, y=0)
        self.battle.start_battle(self.session, self.gm)

    @contextlib.contextmanager
    def counting(self):
        seen = collections.Counter()
        real = LSHDatabase.connect

        @contextlib.contextmanager
        def connect(db):
            with real(db) as con:
                class Spy:
                    def execute(self, sql, *a, **k):
                        seen[" ".join(sql.split())] += 1
                        return con.execute(sql, *a, **k)

                    def __getattr__(self, name):
                        return getattr(con, name)
                yield Spy()

        with unittest.mock.patch.object(LSHDatabase, "connect", connect):
            yield seen

    def test_the_player_screen_loads_the_battle_only_when_it_changed(self):
        # The GM's PLAYER SCREEN loaded the whole battle every 3 s (about 15 queries, on the GM's
        # request slot): now one version check, and the battle only when something changed.
        _app()
        from qt_app import PlayerScreen
        loads = []
        real = self.battle.session_state
        battle = SimpleNamespace(session_state=lambda *a: loads.append(a) or real(*a),
                                 session_version=self.battle.session_version,
                                 background=self.battle.background, list_sessions=self.battle.list_sessions)
        main = SimpleNamespace(user={"id": self.gm, "role": "ADMIN"}, battle=battle, themes={},
                               _current_theme="Classic Green",
                               _battle_state={"session": {"id": self.session, "status": "BATTLE"}},
                               _poll_lane=lambda: False,
                               _run=lambda load, show, *a, **k: show(load()))
        screen = PlayerScreen(main)
        try:
            screen.refresh(quiet=True)
            self.assertEqual(len(loads), 1)
            self.assertEqual(screen.stack.currentIndex(), 1)
            with self.counting() as seen:
                for _ in range(3):
                    screen.refresh(quiet=True)
            self.assertEqual(len(loads), 1)                    # nothing changed: not loaded again
            self.assertEqual(sum(seen.values()), 3)            # one small query each
            self.battle.move_pin(self.battle.session_state(self.session, self.gm)["pins"][0]["id"],
                                 0, 1, self.gm)
            loads.clear()
            screen.refresh(quiet=True)
            self.assertEqual(len(loads), 1)                    # a pin moved: loaded
            screen.refresh()                                   # the REFRESH button always loads
            self.assertEqual(len(loads), 2)
        finally:
            screen.close()

    def test_the_board_reads_every_ficha_in_one_query(self):
        with self.counting() as seen:
            state = self.battle.session_state(self.session, self.players[1])
        per_pin = [sql for sql in seen if "FROM character_sheets WHERE id=?" in sql]
        self.assertEqual(per_pin, [])
        self.assertEqual(sum(n for sql, n in seen.items() if "FROM character_sheets" in sql), 1)
        own = {pin["name"]: pin["own"] for pin in state["pins"]}
        self.assertEqual(own, {"Hero0": False, "Hero1": True, "Hero2": False, "Hero3": False})
        mine = next(pin for pin in state["pins"] if pin["own"])
        self.assertIn("fv", mine)                                  # the owner's details still come
        self.assertNotIn("fv", next(pin for pin in state["pins"] if not pin["own"]))
        gm_state = self.battle.session_state(self.session, self.gm)
        self.assertTrue(all("fv" in pin for pin in gm_state["pins"]))

    def test_the_heartbeat_is_one_transaction(self):
        with self.counting():
            connects = []
            real = LSHDatabase.connect
            with unittest.mock.patch.object(LSHDatabase, "connect",
                                            lambda db: connects.append(1) or real(db)):
                online, account = self.ops.heartbeat(self.players[0])
        self.assertEqual(len(connects), 1)
        self.assertIn(self.players[0], online)
        self.assertEqual(account["id"], self.players[0])
        self.assertTrue(account["active"])
        with self.db.connect() as con:
            con.execute("UPDATE users SET active=0 WHERE id=?", (self.players[2],))
        online, account = self.ops.heartbeat(self.players[2])
        self.assertFalse(account["active"])
        self.assertNotIn(self.players[2], online)
        online, account = self.ops.heartbeat(99999)
        self.assertEqual(account, {})




class MessengerTests(unittest.TestCase):
    """10.24.1: sending reloaded the last 100 messages and rebuilt every bubble; a poll that left
    before a reload (or a send) and came back after it drew the same messages twice."""

    def setUp(self):
        _app()
        from qt_app import MainWindow
        from PySide6.QtWidgets import QListWidgetItem
        from PySide6.QtCore import Qt
        db = LSHDatabase(Path(tempfile.mkdtemp()) / "chat.sqlite3")
        self.me = db.create_user("me", "Me", "secure-password-123", rank="AGENTE")
        self.friend = db.create_user("ana", "Ana", "secure-password-456", rank="AGENTE")
        self.ops = OperationService(db)
        self.chat = self.ops.dm_conversation(self.me, self.friend)
        for text in ("one", "two", "three"):
            self.ops.send_message(self.chat, self.friend, text)
        auth = _Auth()
        auth._user = {"id": self.me, "role": "AGENT", "clearance": 2, "display_name": "Me"}
        self.window = window = MainWindow(auth)
        window.presence_timer.stop()
        window.operations = self.ops
        window._absorb_pictures = lambda ids: None
        self.loads = []
        real_load = window._load_conversation_messages
        window._load_conversation_messages = lambda cid: self.loads.append(cid) or real_load(cid)
        window._run = lambda operation, success, label="", **_k: success(operation())
        window._conversation_rows = [{"id": self.chat, "conversation_type": "DM", "name": None,
                                      "dm_name": "Ana", "dm_user_id": self.friend, "last_message_at": ""}]
        item = QListWidgetItem("Ana")
        item.setData(Qt.ItemDataRole.UserRole, self.chat)
        item.setData(Qt.ItemDataRole.UserRole + 1, "DM")
        window.conversation_list.addItem(item)
        window.conversation_list.setCurrentRow(0)          # (opens it)
        if not self.loads:
            window.open_conversation(0)

    def tearDown(self):
        self.window.close()

    def bodies(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QLabel
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)   # (bubbles cleared by a reload)
        return [label.text() for label in self.window.message_contents.findChildren(QLabel, "messageBody")]

    def test_sending_appends_the_new_message_without_reloading_the_chat(self):
        self.assertEqual(self.bodies(), ["one", "two", "three"])
        self.assertEqual(len(self.loads), 1)
        self.ops.send_message(self.chat, self.friend, "meanwhile")     # came while you typed
        self.window.message_input.setText("hello")
        self.window.send_message()
        self.assertEqual(len(self.loads), 1)                            # no full reload
        self.assertEqual(self.bodies(), ["one", "two", "three", "meanwhile", "hello"])
        self.assertEqual(self.ops.conversation_unread_summaries(self.me)[self.chat]["unread_count"], 0)

    def test_a_late_poll_never_draws_a_message_twice(self):
        window = self.window
        old_after = window._message_max_id
        self.ops.send_message(self.chat, self.friend, "four")
        late = self.ops.messages_after(self.chat, self.me, old_after)   # a poll that left before...
        window.open_conversation(0)                                     # ...a reload already drew "four"
        window._append_new_messages(late, self.chat)                    # ...and came back after it
        self.assertEqual(self.bodies(), ["one", "two", "three", "four"])

    def test_a_new_chat_shows_up_while_the_messenger_is_open(self):
        window = self.window
        window.nav.setCurrentRow(4)
        window._absorb_pictures = lambda ids: None
        window.operations.online_user_ids = lambda **_k: set()
        before = window.conversation_list.count()
        rook = self.ops.db.create_user("rook", "Rook", "secure-password-789", rank="AGENTE")
        new_chat = self.ops.dm_conversation(rook, self.me)          # Rook writes to you first
        self.ops.send_message(new_chat, rook, "hey")
        window._update_unread_summaries(self.ops.conversation_unread_summaries(self.me))   # the poll's counts
        self.assertEqual(window.conversation_list.count(), before + 1)
        names = [window.conversation_list.item(i).text() for i in range(window.conversation_list.count())]
        self.assertTrue(any("Rook" in name for name in names), names)

    def test_a_reaction_rebuilds_only_its_own_bar(self):
        window = self.window
        bars = sorted(window._reaction_bars)
        self.assertEqual(len(bars), 3)
        rebuilt = []
        real = window._clear_layout
        window._clear_layout = lambda layout: rebuilt.append(layout) or real(layout)
        summary = {mid: [] for mid in bars}
        summary[bars[1]] = [{"emoji": "👍", "count": 1, "mine": False, "names": ["Ana"]}]
        for mid in bars:                                   # what the poll does when the token moved
            window._fill_reaction_bar(mid, summary[mid])
        self.assertEqual(rebuilt, [window._reaction_bars[bars[1]]])
        rebuilt.clear()
        for mid in bars:                                   # nothing changed: nothing rebuilt
            window._fill_reaction_bar(mid, summary[mid])
        self.assertEqual(rebuilt, [])

    def test_opening_a_chat_clears_its_unread_count_and_the_badge(self):
        # It was marked read on the server, but the badge kept "MESSENGER (n)" until the next new
        # message somewhere (found by a two-window messenger fuzzer).
        window = self.window
        other = self.ops.dm_conversation(self.me, self.ops.db.create_user(
            "rook", "Rook", "secure-password-789", rank="AGENTE"))
        rook = [m for m in self.ops.conversation_members(other, self.me) if int(m["id"]) != self.me][0]["id"]
        self.ops.send_message(other, rook, "unread one")
        self.ops.send_message(other, rook, "unread two")
        window.refresh_conversations()
        self.assertEqual(window.nav.item(4).text(), "MESSENGER (2)")
        row = next(i for i in range(window.conversation_list.count())
                   if int(window.conversation_list.item(i).data(256)) == other)
        window.conversation_list.setCurrentRow(row)                   # read it
        self.assertEqual(window.nav.item(4).text(), "MESSENGER")

    def test_an_older_unread_count_arriving_last_is_not_shown(self):
        window = self.window
        old = window._unread_ticket()                                  # a badge check leaves...
        new = window._unread_ticket()                                  # ...then the chat is read
        window._apply_unread({self.chat: {"unread_count": 0}}, new)
        window._apply_unread({self.chat: {"unread_count": 3}}, old)   # the older answer lands last
        self.assertEqual(window.nav.item(4).text(), "MESSENGER")

    def test_a_new_group_without_messages_shows_up_at_the_activity_check(self):
        window = self.window
        window.nav.setCurrentRow(4)
        window.operations.online_user_ids = lambda **_k: set()
        window._activity = self.ops.activity_snapshot(self.me)        # the last check
        before = window.conversation_list.count()
        self.ops.create_group_chat("Squad talk", self.friend, [self.me])
        window._activity_changed(self.ops.activity_snapshot(self.me))
        self.assertEqual(window.conversation_list.count(), before + 1)


    def test_reopening_a_chat_swaps_its_whole_container(self):
        # (each old bubble was removed one by one on screen, then the new ones added on screen: a
        # 100-message chat took ~0.5 s to open; now it is built off screen and swapped at once)
        import shiboken6
        window = self.window
        old = window.message_contents
        window.open_conversation(0)
        self.assertIs(window.message_scroll.widget(), window.message_contents)
        self.assertIsNot(window.message_contents, old)
        self.assertEqual(self.bodies(), ["one", "two", "three"])      # (bodies() runs the deletions)
        self.assertFalse(shiboken6.isValid(old))

class BadgeBeforeMessengerTests(unittest.TestCase):
    def test_the_badge_check_works_before_the_messenger_was_ever_opened(self):
        # (the unread counts now also update the contact list: there is none yet on the first pages)
        from qt_app import MainWindow
        _app()
        window = MainWindow(_Auth())
        try:
            window._apply_unread({5: {"unread_count": 2}}, window._unread_ticket())
            self.assertEqual(window.nav.item(4).text(), "MESSENGER (2)")
        finally:
            window.close()

class DeletedBattleTests(unittest.TestCase):
    """10.24.1: the GM deleted a live battle: every player got "Battle session not found." each
    2 s (one dialog per poll) until the 10 s activity check noticed it."""

    def test_a_deleted_live_battle_closes_quietly_for_the_players(self):
        _app()
        from qt_app import MainWindow
        db = LSHDatabase(Path(tempfile.mkdtemp()) / "gone.sqlite3")
        gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
        ana = db.create_user("ana", "Ana", "secure-password-456", rank="AGENTE")
        sheets = SheetService(db)
        sheets.set_discord_id(ana, "42", gm)
        sheet = sheets.create_sheet("Kai", 2, 2, 1, 1, ana)
        sheet = sheet["id"] if isinstance(sheet, dict) else sheet
        OperationService.require_mission = False
        OperationService(db).start_operation("Op", [ana], gm)
        battle = BattleService(db)
        session = battle.create_session("Docas", 8, 6, gm)
        battle.add_pin(session, "PLAYER", "Kai", gm, sheet_id=sheet, x=1, y=1)
        battle.start_battle(session, gm)

        def run_now(operation, success, failure):
            try:
                result = operation()
            except Exception as error:      # noqa: BLE001
                failure(str(error))
                return True
            success(result)
            return True

        auth = _Auth()
        auth._db = db
        auth._user = {"id": ana, "role": "AGENT", "clearance": 2, "display_name": "Ana", "rank": "AGENTE"}
        auth.busy, auth.sessionActive, auth.run_background = False, True, run_now
        dialogs = []
        with unittest.mock.patch("qt_app.QMessageBox.warning", lambda *a, **k: dialogs.append(a)):
            window = MainWindow(auth)
            try:
                window._poll_notifications()
                window.nav.setCurrentRow(9)
                self.assertEqual(window._live_battle_id, session)
                battle.delete_session(session, gm)
                for _ in range(5):
                    window._poll_session()
                self.assertEqual(dialogs, [])
                self.assertIsNone(window._live_battle_id)
                self.assertTrue(window.nav.isRowHidden(9))
            finally:
                window.close()

class AnimationCleanupTests(unittest.TestCase):
    """The map's animations (attacks, hits, moves) stayed alive after they ended, each holding its
    pins and shapes: a long battle made the app bigger and slower."""

    def test_finished_and_stopped_animations_are_deleted(self):
        import time
        from PySide6.QtCore import QCoreApplication, QEvent, QVariantAnimation
        app = _app()
        board = BattleBoard()
        fx = board.fx
        seen = []
        for _ in range(5):
            fx._animate(5, seen.append)
        fx._animate(5000, seen.append)                   # stopped before its end...
        fx._animate(5, seen.append, delay=5000)          # ...and one still waiting for its delay
        end = time.monotonic() + 2
        while time.monotonic() < end and len(fx._animations) > 2:
            app.processEvents()
            time.sleep(0.005)
        fx.stop()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertTrue(seen)
        self.assertEqual(fx.findChildren(QVariantAnimation), [])
        self.assertEqual(fx._animations, set())


    def test_closing_the_board_mid_animation_raises_nothing(self):
        # (the 10.24.1 cleanup ran inside the animation's own deletion: "Internal C++ object
        # already deleted" each time a board closed while something moved)
        from PySide6.QtCore import QCoreApplication, QEvent
        _app()
        errors = []
        board = BattleBoard()
        board.fx._animate(5000, lambda value: None)
        board.fx._animate(5000, lambda value: None, delay=5000)
        with unittest.mock.patch.object(sys, "excepthook", lambda *exc: errors.append(exc)):
            board.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            QCoreApplication.processEvents()
        self.assertEqual(errors, [])

    def test_wheel_scrolling_glides_and_leaves_no_animation_behind(self):
        # Each wheel turn's glide stayed alive for good (300 turns: 300 objects).
        import time
        from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QPropertyAnimation, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QListWidget
        import qt_smooth
        app = _app()
        scroller = qt_smooth.SmoothScroller()
        box = QListWidget()
        box.addItems([f"row {i}" for i in range(300)])
        box.resize(200, 200)
        box.viewport().installEventFilter(scroller)
        box.show()
        for _ in range(20):
            event = QWheelEvent(QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(0, -120),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.NoScrollPhase, False)
            QCoreApplication.sendEvent(box.viewport(), event)
            end = time.monotonic() + 0.02
            while time.monotonic() < end:
                app.processEvents()
        end = time.monotonic() + 0.5
        while time.monotonic() < end and scroller._animations:
            app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertGreater(box.verticalScrollBar().value(), 0)
        self.assertEqual(scroller.findChildren(QPropertyAnimation), [])
        box.close()


class ClosedPopupTests(unittest.TestCase):
    """10.24.1: dialogs and right-click menus made with the window as parent lived as long as the
    window: every one the GM opened in a session stayed in memory (and in every page change's walk
    over the window's widgets)."""

    def test_closed_dialogs_and_menus_are_freed(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QDialog, QMenu
        from qt_app import MainWindow, _exec_menu
        _app()
        window = MainWindow(_Auth())
        try:
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            dialogs = len(window.findChildren(QDialog))
            menus = len(window.findChildren(QMenu))
            from PySide6.QtCore import QTimer
            with unittest.mock.patch.object(QDialog, "exec", return_value=QDialog.DialogCode.Rejected):
                for _ in range(5):
                    window.create_session()                    # opened and cancelled
            for _ in range(5):                                 # (a real menu: patching QMenu.exec crashes PySide)
                menu = QMenu(window)
                menu.addAction("Heal 5")
                QTimer.singleShot(30, menu.close)
                _exec_menu(menu, window.pos())
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.assertEqual(len(window.findChildren(QDialog)), dialogs)
            self.assertEqual(len(window.findChildren(QMenu)), menus)
        finally:
            window.close()

    def test_an_answer_for_a_closed_dialog_is_dropped_quietly(self):
        from PySide6.QtWidgets import QLabel
        from qt_app import MainWindow
        _app()
        window = MainWindow(_Auth())
        try:
            label = QLabel("waiting", window)
            label.deleteLater()
            from PySide6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            answers = []
            window.auth.run_background = _run_now
            window._run(lambda: "result", lambda result: (answers.append(result), label.setText(result)), "TEST")
            self.assertEqual(answers, ["result"])                # it ran, and the deleted label raised nothing
            self.assertEqual(window.app_status_bar.currentMessage(), "READY")
        finally:
            window.close()

if __name__ == "__main__":
    unittest.main()

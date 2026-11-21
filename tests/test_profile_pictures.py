"""order.txt: profile pictures (PREFERENCES) shown in the messenger and on
the notifications, like WhatsApp."""
try:                                   # never the user's real settings
    from tests import _sandbox  # noqa: F401
except ImportError:
    import _sandbox  # noqa: F401
import base64
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from PySide6.QtGui import QColor, QImage                         # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QLabel               # noqa: E402

from app.database import LSHDatabase                             # noqa: E402
from app.operations import AVATAR_MAX_BYTES, OperationService    # noqa: E402


def _picture_b64(color="#d6604d", size=160, fmt="PNG"):
    from qt_avatars import prepare_picture
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    if fmt == "PNG":
        return prepare_picture(image)
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    payload = QByteArray()
    buffer = QBuffer(payload)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, fmt)
    buffer.close()
    return base64.b64encode(bytes(payload)).decode("ascii")


class _App:
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])


class ProfilePictureServiceTests(_App, unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "pics.sqlite3")
        self.ana = self.db.create_user("ana", "Ana Lima", "secure-password-123", rank="AGENTE")
        self.bob = self.db.create_user("bob", "Bob", "secure-password-456", rank="AGENTE")
        self.service = OperationService(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def test_set_change_and_remove_only_send_what_changed(self):
        self.assertEqual(self.service.profile_pictures([self.ana, self.bob]),
                         {self.ana: {"version": 0, "image_b64": ""}, self.bob: {"version": 0, "image_b64": ""}})
        self.assertEqual(self.service.profile_pictures([self.ana, self.bob], {self.ana: 0, self.bob: 0}), {})
        red = _picture_b64()
        self.assertEqual(self.service.set_profile_picture(self.ana, red), 1)
        changed = self.service.profile_pictures([self.ana, self.bob], {self.ana: 0, self.bob: 0})
        self.assertEqual(changed, {self.ana: {"version": 1, "image_b64": red}})       # only Ana's
        blue = _picture_b64("#3d7fd6", fmt="JPEG")
        self.assertEqual(self.service.set_profile_picture(self.ana, blue), 2)
        self.assertEqual(self.service.remove_profile_picture(self.ana), 3)
        self.assertEqual(self.service.profile_pictures([self.ana], {self.ana: 2}),
                         {self.ana: {"version": 3, "image_b64": ""}})                 # everyone drops it
        self.assertEqual(self.service.profile_pictures([], {}), {})

    def test_only_small_png_or_jpeg(self):
        with self.assertRaisesRegex(ValueError, "PNG or JPEG"):
            self.service.set_profile_picture(self.ana, base64.b64encode(b"GIF89a....").decode())
        with self.assertRaisesRegex(ValueError, "could not be read"):
            self.service.set_profile_picture(self.ana, "not base64 at all!!")
        with self.assertRaisesRegex(ValueError, "empty"):
            self.service.set_profile_picture(self.ana, "")
        big = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * AVATAR_MAX_BYTES).decode()
        with self.assertRaisesRegex(ValueError, "under"):
            self.service.set_profile_picture(self.ana, big)
        with self.assertRaisesRegex(ValueError, "does not exist"):
            self.service.set_profile_picture(999, _picture_b64())

    def test_message_notifications_know_who_sent_them(self):
        chat = self.service.dm_conversation(self.ana, self.bob)
        self.service.send_message(chat, self.ana, "oi bob")
        note = self.service.notifications(self.bob)[0]
        self.assertEqual((note["category"], note["actor_id"], note["actor_name"]), ("MESSAGE", self.ana, "Ana Lima"))
        self.service.create_notification(self.bob, "Arsenal", "x", "ARSENAL")
        other = self.service.notifications(self.bob)[0]
        self.assertIsNone(other["actor_id"])                     # not from a person: its category icon


class AvatarDrawingTests(_App, unittest.TestCase):
    def test_initials_colour_and_picture(self):
        from qt_avatars import AvatarCache, initials, name_color, prepare_picture, round_avatar
        self.assertEqual((initials("Ana Lima"), initials("bob"), initials(""), initials("joao da silva")),
                         ("AL", "BO", "?", "JS"))
        self.assertEqual(name_color("Ana"), name_color("ana"))             # always the same colour
        pixmap = round_avatar(None, "Ana", 40)
        self.assertEqual((pixmap.width(), pixmap.height()), (40, 40))
        corner = pixmap.toImage().pixelColor(1, 1)
        self.assertEqual(corner.alpha(), 0)                                 # round: the corners are empty
        wide = QImage(400, 100, QImage.Format.Format_RGB32)
        wide.fill(QColor("#00ff00"))
        data = prepare_picture(wide)
        stored = QImage.fromData(base64.b64decode(data))
        self.assertEqual((stored.width(), stored.height()), (160, 160))    # the middle square
        with self.assertRaises(ValueError):
            prepare_picture(QImage())
        cache = AvatarCache()
        self.assertTrue(cache.absorb({7: {"version": 1, "image_b64": data}}))
        self.assertFalse(cache.absorb({7: {"version": 1, "image_b64": data}}))   # nothing new
        self.assertEqual(cache.known(), {7: 1})
        sharp = cache.pixmap(7, "Ana", 30, dpr=2.0)
        self.assertEqual((sharp.width(), sharp.devicePixelRatio()), (60, 2.0))
        center = cache.pixmap(7, "Ana", 30).toImage().pixelColor(15, 15)
        self.assertGreater(center.green(), 200)                             # the picture, not initials
        cache.absorb({7: {"version": 2, "image_b64": ""}})
        self.assertIsNone(cache.image(7))


class ProfilePictureQtTests(_App, unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        db = self.db = LSHDatabase(Path(self.temp.name) / "pics.sqlite3")
        self.ana = db.create_user("ana", "Ana Lima", "secure-password-123", rank="AGENTE")
        self.bob = db.create_user("bob", "Bob", "secure-password-456", rank="AGENTE")
        self.cid = db.create_user("cid", "Cid", "secure-password-789", rank="AGENTE")
        self.service = OperationService(db)
        ana = self.ana

        class _Auth:
            _db = db
            _user = {"id": ana, "role": "AGENT", "clearance": 2, "display_name": "Ana Lima", "username": "ana",
                     "rank": "AGENTE"}
            status = "DATABASE ONLINE"
            busy = False
            sessionActive = True

            def run_background(self, operation, success, failure):
                try:
                    result = operation()
                except Exception as exc:          # noqa: BLE001
                    failure(exc)
                    return True
                success(result)
                return True

            def logout(self):
                pass

        from qt_app import MainWindow
        self.window = MainWindow(_Auth())

    def tearDown(self):
        self.window.close()
        self.temp.cleanup()

    @staticmethod
    def flush():
        from PySide6.QtCore import QEvent
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)

    def pixel(self, pixmap, x, y):
        return pixmap.toImage().pixelColor(round(x * pixmap.devicePixelRatio()), round(y * pixmap.devicePixelRatio()))

    def test_preferences_saves_your_picture_and_everyone_sees_it(self):
        window = self.window
        self.assertFalse(window.remove_picture_button.isEnabled())         # initials for now
        path = Path(self.temp.name) / "me.png"
        image = QImage(300, 200, QImage.Format.Format_RGB32)
        image.fill(QColor("#0000ff"))
        image.save(str(path))
        # (10.17: the fitting window opens first; SAVE keeps the middle square)
        with patch("qt_app.QFileDialog.getOpenFileName", return_value=(str(path), "")), \
                patch("qt_app.CropDialog.exec", return_value=QDialog.DialogCode.Accepted):
            window.choose_profile_picture()
        self.assertTrue(window.remove_picture_button.isEnabled())
        self.assertGreater(self.pixel(window.profile_picture_preview.pixmap(), 42, 42).blue(), 200)
        bob_sees = self.service.profile_pictures([self.ana], {})[self.ana]
        self.assertEqual(bob_sees["version"], 1)
        window.remove_profile_picture()
        self.assertFalse(window.remove_picture_button.isEnabled())
        self.assertEqual(self.service.profile_pictures([self.ana], {self.ana: 1})[self.ana]["image_b64"], "")

    def test_messenger_contacts_header_and_group_bubbles(self):
        self.service.set_profile_picture(self.bob, _picture_b64("#ff0000"))
        dm = self.service.dm_conversation(self.ana, self.bob)
        group = self.service.create_group_chat("Equipe", self.ana, [self.bob, self.cid])
        self.service.send_message(group, self.bob, "um")
        self.service.send_message(group, self.bob, "dois")
        self.service.send_message(group, self.cid, "tres")
        window = self.window
        window.refresh_conversations()
        icons = {window.conversation_list.item(i).data(0x0100): window.conversation_list.item(i).icon()
                 for i in range(window.conversation_list.count())}
        self.assertFalse(icons[dm].isNull())
        bob_icon = icons[dm].pixmap(34, 34)
        self.assertGreater(self.pixel(bob_icon, 17, 17).red(), 200)        # Bob's red picture
        row = next(i for i in range(window.conversation_list.count())
                   if window.conversation_list.item(i).data(0x0100) == dm)
        window.conversation_list.setCurrentRow(row)
        self.flush()
        self.assertGreater(self.pixel(window.chat_avatar.pixmap(), 21, 21).red(), 200)
        self.assertEqual(window.message_contents.findChildren(QLabel, "messageAvatar"), [])   # a DM: no avatars
        row = next(i for i in range(window.conversation_list.count())
                   if window.conversation_list.item(i).data(0x0100) == group)
        window.conversation_list.setCurrentRow(row)
        self.flush()
        avatars = window.message_contents.findChildren(QLabel, "messageAvatar")
        self.assertEqual(len(avatars), 3)
        shown = [label for label in avatars if label.pixmap() is not None and not label.pixmap().isNull()]
        self.assertEqual(len(shown), 2)                       # Bob once (2 in a row), Cid once

    def test_notifications_show_the_sender_and_pop_up(self):
        self.service.set_profile_picture(self.bob, _picture_b64("#ff0000"))
        window = self.window
        window.refresh_notifications(quiet=True)              # (first look: nothing pops up)
        self.assertIsNone(getattr(window, "_message_toast", None))
        dm = self.service.dm_conversation(self.ana, self.bob)
        self.service.send_message(dm, self.bob, "chegou a encomenda?")
        window.nav.setCurrentRow(0)
        window.refresh_notifications(quiet=True)
        note = window._notification_rows[0]
        self.assertEqual(note["actor_id"], self.bob)
        picture = window._notification_avatar(note, 34)
        self.assertGreater(self.pixel(picture, 17, 17).red(), 200)
        toast = window._message_toast
        self.assertFalse(toast.isHidden())
        self.assertEqual(toast.title.text(), "Bob")
        self.assertIn("chegou a encomenda", toast.body.text())
        toast.clicked.emit()
        self.assertEqual(window.nav.currentRow(), 4)          # opens the messenger
        window.message_popups_box.setChecked(False)           # PREFERENCES: no pop-ups
        toast.hide()
        window.nav.setCurrentRow(0)
        self.service.send_message(dm, self.bob, "de novo")
        window.refresh_notifications(quiet=True)
        self.assertTrue(toast.isHidden())
        self.assertFalse(window._notification_avatar({"actor_id": None}, 34))


if __name__ == "__main__":
    unittest.main()

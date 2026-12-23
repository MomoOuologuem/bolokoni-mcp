"""Unit tests of the Linux server, with stand-ins for the desktop: nothing is clicked or typed.

Run with:  /usr/bin/python3 tests/test_linux.py   (skipped on the other systems)
"""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if sys.platform.startswith("linux"):
    os.environ.setdefault("BOLOKONI_OVERLAY", "off")
    from bolokoni_mcp import linux


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux")
class TestWindowNames(unittest.TestCase):
    def test_names_on_plasma(self):
        for name, app in (("org.kde.dolphin", "dolphin"), ("org.kde.konsole.desktop", "konsole"), ("brave-browser", "brave-browser"),
                          ("libreoffice-writer", "libreoffice-writer"), ("firefox-esr", "firefox-esr"), ("", "unknown"), (None, "unknown"),
                          ("brave-oktra.dev__-Default", "brave"), ("chrome-mail.google.com__mail_u_0-Profile_1", "chrome"),  # a page opened as an application
                          ("chromium-" + "abcdefghijklmnop" * 2 + "-Default", "chromium")):
            self.assertEqual(linux.kde_app_name(name), app)


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux")
class TestPlaceOfWindows(unittest.TestCase):
    """Where a window really is on Plasma: some applications count their shadow in the size they give."""
    FRAME, BUFFER = [426, 47, 828, 992], [410, 37, 860, 1034]

    def origin(self, said, toolkit, **window):
        row = {"id": "1", "pid": 7, "min": False, "on": True, "title": "Page - Brave", "frame": self.FRAME, "client": self.FRAME, "buffer": self.FRAME, **window}
        win = SimpleNamespace(get_process_id=lambda: 7, get_name=lambda: "Page - Brave")
        owner = SimpleNamespace(get_toolkit_name=lambda: toolkit)
        with mock.patch.object(linux, "kde_windows", lambda everything=False: [row]), mock.patch.object(linux, "outer_box", lambda w: said), \
                mock.patch.object(linux, "owner_of", lambda w: owner), mock.patch.object(linux, "desk", lambda: SimpleNamespace(at=(0, 0))):
            return linux.kde_origin(win)

    def test_with_its_shadow(self):
        for toolkit in ("Chromium", "GTK"):
            self.assertEqual(self.origin((0, 0, 860, 1034), toolkit, buffer=self.BUFFER), (410, 37))

    def test_without(self):
        self.assertEqual(self.origin((0, 0, 828, 992), "Chromium", buffer=self.BUFFER), (426, 47))
        self.assertEqual(self.origin((0, 0, 840, 986), "Qt", frame=[420, 36, 840, 1014], client=[420, 64, 840, 986], buffer=[420, 64, 840, 986]), (420, 64))

    def test_position_inside_the_shadow(self):
        self.assertEqual(self.origin((16, 10, 828, 992), "GTK", buffer=self.BUFFER), (410, 37))

    def test_another_window(self):
        self.assertIsNone(self.origin((0, 0, 300, 200), "Qt", title="Something else"))


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux")
class TestButtons(unittest.TestCase):
    """The hand of the user may be on the mouse: the pointer goes back as the button goes down, and as it goes up."""

    def press(self, pos, name="left"):
        said = []
        desk = SimpleNamespace(pos=pos, point=lambda x, y, wait=True: said.append(("point", x, y)), rcall=lambda what, kind, args: said.append((what, *args)))
        for down in (True, False):
            linux.Desktop.button(desk, name, down)
        return said

    def test_back_in_place(self):
        self.assertEqual(self.press((30.5, 40)), [("point", 30.5, 40), ("NotifyPointerButton", 0x110, True), ("point", 30.5, 40), ("NotifyPointerButton", 0x110, False)])

    def test_place_not_known(self):
        self.assertEqual(self.press(None, "right"), [("NotifyPointerButton", 0x111, True), ("NotifyPointerButton", 0x111, False)])

    def test_unknown_button(self):
        with self.assertRaises(linux.ToolError):
            self.press(None, "fourth")


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux")
class TestTyping(unittest.TestCase):
    def test_long_text_in_pieces(self):
        for s in ("", "short", "word " * 400, "a line of text\n" * 90, "x" * 2000, "one line\n" + "word " * 300 + "\nthe end"):
            parts = linux.pieces(s)
            self.assertEqual("".join(parts), s)
            for one, after in zip(parts, parts[1:]):
                self.assertTrue(after.startswith("\n") or one.endswith(" "), (one[-10:], after[:10]))

    def typed(self, front, caret):
        with mock.patch.object(linux, "desk", mock.Mock()), mock.patch.object(linux, "guard_self"), mock.patch.object(linux, "active_window", lambda: front), \
                mock.patch.object(linux, "write", lambda s, *_: f"Typed {len(s)} characters."), mock.patch.object(linux, "CARET", caret), \
                mock.patch.object(linux, "focus_note", lambda: ""):
            return linux.t_type({"text": "Mali"})[0]["text"]

    def test_nothing_has_the_keyboard(self):
        nobody, field = mock.Mock(last=None, note=""), mock.Mock(last=("a field", 4), note="")
        self.assertIn("Check it: no window", self.typed(None, nobody))
        self.assertEqual(self.typed(("Writer", "Untitled"), nobody), "Typed 4 characters.")  # it does not describe its text
        self.assertEqual(self.typed(None, field), "Typed 4 characters.")  # a search field of the desktop


if __name__ == "__main__":
    unittest.main()

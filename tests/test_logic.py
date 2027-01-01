"""Unit tests for bolokoni's pure logic: no desktop, no permissions needed.

Covers normalization, element matching and geometry helpers shared by both
platforms. Run with:  python3 tests/test_logic.py
"""
import ctypes
import os
import sys
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bolokoni_mcp import i18n
from bolokoni_mcp.util import ZoomView, norm, match_elements, best_rank_only, batch_step, is_grave, the_one, WEAK_ROLES, ROLE_KINDS

MAC = sys.platform == "darwin"  # its server can only be loaded there
if MAC:
    from bolokoni_mcp.macos import _matches as macos_matches
    from bolokoni_mcp.macos import KINDS as MACOS_KINDS, HOTKEYS as MACOS_HOTKEYS


class FakeElement:
    """Minimal stand-in for bolokoni_mcp.macos.Element with role/name/box."""

    def __init__(self, role, name, box=None):
        self.role = role
        self.name = name
        self.box = box
        self.enabled = True

    def describe(self):
        return f'{self.role} "{self.name}"'


class TestBatch(unittest.TestCase):
    def test_both_ways_to_write_a_step(self):
        self.assertEqual(batch_step({"action": "key", "keys": "a"}), ("key", {"keys": "a"}))
        for step in ({"tool": "window", "arguments": {"action": "close", "window": "x"}}, {"tool": "window", "action": "close", "window": "x"}):
            self.assertEqual(batch_step(step), ("window", {"action": "close", "window": "x"}))
        self.assertEqual(batch_step({"tool": "screenshot", "arguments": None}), ("screenshot", {}))

    @unittest.skipUnless(MAC, "macOS")
    def test_waits_for_what_a_step_brings(self):
        from bolokoni_mcp import macos
        tries, seen = [], []
        def click(args):
            tries.append(args)
            if len(tries) < 3:
                raise macos.NotThere("no element named 'OK'")
            return "clicked"
        def refuse(args):
            seen.append(args)
            raise ValueError("no")
        tools = {"click_element": (click,), "background": (refuse,)}
        with mock.patch.dict(macos.TOOLS, tools), mock.patch.object(macos, "REST", 0):
            out = macos.t_batch({"screenshot": False, "actions": [
                {"action": "click_element", "name": "OK"}, {"tool": "background", "arguments": {"action": "click", "window": "w"}}, {"action": "click_element"}]})
        self.assertEqual([c["text"] for c in out], ["1. clicked", "step 2 (background) failed: no; stopped"])
        self.assertEqual((len(tries), seen), (3, [{"action": "click", "window": "w"}]))  # another refusal is not tried again


class TestGrave(unittest.TestCase):
    """Buttons before which the user has a moment to say no."""

    def test_yes(self):
        for name in ("Send", "Delete…", "Supprimer", "ENVOYER", "Vider la corbeille", "Désinstaller", "Buy now", "Place your order", "Payer 12 €"):
            self.assertTrue(is_grave(name, "button"), name)
        self.assertTrue(is_grave("Send", "menu item"))

    def test_no(self):
        for name in ("Sender", "Ne pas envoyer", "Don’t Send", "Cancel", "Undo Delete", "Save", "Modifier", "", "Posture"):
            self.assertFalse(is_grave(name, "button"), name)
        self.assertFalse(is_grave("Delete", "text"))


@unittest.skipUnless(MAC, "macOS")
class TestUserFirst(unittest.TestCase):
    def patched(self, **k):
        from bolokoni_mcp import macos
        return macos, mock.patch.multiple(macos, **k)

    def test_whose_hand(self):
        macos, patch = self.patched(_since_input=lambda s, k: 0.2, _posted=time.monotonic() - 0.2)
        with patch:
            self.assertIsNone(macos._user_idle())  # what macOS last saw was a click of Bolokoni
        macos, patch = self.patched(_since_input=lambda s, k: 0.2, _posted=time.monotonic() - 5)
        with patch:
            self.assertEqual(macos._user_idle(), 0.2)

    def test_a_finger_at_rest_is_not_a_hand(self):
        macos, patch = self.patched(_since_input=lambda s, k: 0.0 if k in (29, 0xFFFFFFFF) else 8.0, _posted=0.0)
        with patch:
            self.assertEqual(macos._user_idle(), 8.0)

    def test_waits_then_goes_on(self):
        idle = iter((0.1, 0.5, 1.2))
        macos, patch = self.patched(_user_idle=lambda: next(idle), REST=1.0)
        with patch, mock.patch.object(macos.time, "sleep"):
            macos._yield()
        self.assertRaises(StopIteration, next, idle)

    def test_gives_up(self):
        macos, patch = self.patched(_user_idle=lambda: 0.0, REST=1.0, YIELD_MAX=0.0)
        with patch, self.assertRaisesRegex(RuntimeError, "nothing was done"):
            macos._yield()

    def test_pause(self):
        marks = []
        for idle, stops in ((None, False), (100.0, False), (0.0, True)):
            macos, patch = self.patched(_user_idle=lambda: idle, PAUSE=0.02)
            with patch, mock.patch.object(macos.COORD, "notes", lambda m, keep=False: marks.append(m)):
                if stops:
                    self.assertRaisesRegex(RuntimeError, "nothing was clicked", macos._warn, "Send", "button", (0, 0, 9, 9))
                else:
                    macos._warn("Send", "button", (0, 0, 9, 9))
                self.assertIn("Send", marks[-2][0]["text"])
                self.assertEqual(marks[-1], [])
                n = len(marks)
                macos._warn("Save", "button", (0, 0, 9, 9))
                self.assertEqual(len(marks), n)


class TestSameName(unittest.TestCase):
    """Several things with one name: Bolokoni says so instead of clicking the first."""

    def rows(self, *names):
        """A table: the name of a file, Edit, Delete."""
        items = [FakeElement("button", "Delete account", (500, 0, 600, 20))]
        for n, name in enumerate(names):
            y = 100 + 30 * n
            items += [FakeElement("text", name, (0, y, 90, y + 20)), FakeElement("button", "Edit", (100, y, 150, y + 20)), FakeElement("button", "Delete", (200, y, 260, y + 20))]
        return items, [e for e in items if e.name == "Delete"]

    def test_says_which(self):
        items, hits = self.rows("a.pdf", "b.pdf")
        with self.assertRaises(ValueError) as said:
            the_one(hits, "delete", items)
        self.assertIn('1. button "Delete", after "a.pdf"; 2. button "Delete", after "b.pdf"', str(said.exception))
        self.assertIn("nothing was clicked", str(said.exception))

    def test_nth(self):
        items, hits = self.rows("a.pdf", "b.pdf")
        self.assertIs(the_one(hits, "Delete", items, 2), hits[1])
        self.assertIs(the_one(hits, "Delete", items, 1.0), hits[0])
        for wrong in (0, 3, -1, 1.5, "2", True):
            self.assertRaises(ValueError, the_one, hits, "Delete", items, wrong)

    def test_one_thing_drawn_twice(self):
        link, button = FakeElement("link", "Buy", (0, 0, 100, 40)), FakeElement("button", "Buy", (10, 10, 90, 30))
        self.assertIs(the_one([link, button], "Buy"), link)

    def test_greyed_out_or_nowhere_does_not_count(self):
        items, hits = self.rows("a.pdf", "b.pdf", "c.pdf")
        hits[0].enabled, hits[2].box = False, None
        self.assertIs(the_one(hits, "Delete", items), hits[1])
        self.assertIs(the_one(hits[:1], "Delete", items), hits[0])

    def test_parts_of_names(self):
        a, b = FakeElement("button", "Save as", (0, 0, 100, 40)), FakeElement("button", "Save all", (10, 10, 90, 30))
        self.assertRaisesRegex(ValueError, "Save as.*Save all", the_one, [a, b], "Save", [a, b])


@unittest.skipUnless(MAC, "macOS")
class TestMovingTarget(unittest.TestCase):
    """What slides in, like a sheet or a list that opens, moves while the pointer is on its way to it."""

    def reach(self, box):
        from bolokoni_mcp import macos
        e = types.SimpleNamespace(node=types.SimpleNamespace(box=box), inside=(0, 0, 1000, 1000), describe=lambda: 'menu item "Mopti"')
        went = []
        with mock.patch.multiple(macos, _cover=lambda app, p: None, _guard_consent=lambda p: None, _cursor=lambda: macos.CGPoint(500, 500),
                                 _post_mouse=lambda kind, p, *more: went.append((p.x, p.y))):
            p = macos._go_to(object(), e)
        self.assertEqual(went[-1], (p.x, p.y))
        return p.x, p.y

    def test_followed(self):
        began = time.monotonic()
        self.assertEqual(self.reach(lambda: (200, 222 + min(22, round(40 * (time.monotonic() - began))), 122, 20)), (261, 254))

    def test_made_again_under_the_pointer(self):
        places = [(200, 222, 122, 20)]
        self.assertEqual(self.reach(lambda: places.pop() if places else None), (261, 232))


class TestNormalization(unittest.TestCase):
    """_norm folds accents, case and whitespace (shared util.norm)."""

    def test_plain(self):
        self.assertEqual(norm("Save As…"), "save as")
        self.assertEqual(norm("Downloads"), "downloads")

    def test_accents(self):
        self.assertEqual(norm("Enregistrer sous…"), "enregistrer sous")
        self.assertEqual(norm("Éléments"), "elements")

    def test_whitespace(self):
        self.assertEqual(norm("  Hello   World  "), "hello world")

    def test_empty(self):
        self.assertEqual(norm(""), "")
        self.assertEqual(norm(None), "")

    def test_punctuation(self):
        self.assertEqual(norm("File > Open"), "file > open")


@unittest.skipUnless(MAC, "macOS")
class TestElementMatching(unittest.TestCase):
    """_matches ranks elements: exact name > starts-with > contains."""

    def test_exact_name_wins(self):
        items = [
            FakeElement("button", "Quitter"),
            FakeElement("button", "Fermer"),
        ]
        found = macos_matches(items, "quitter", "button")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][1].name, "Quitter")

    def test_starts_with_also_matches(self):
        """'Quitter l'app' starts with 'quitter', so it also matches at rank 1."""
        items = [
            FakeElement("button", "Quitter"),
            FakeElement("button", "Quitter l'app"),
        ]
        found = macos_matches(items, "quitter", "button")
        names = [e.name for _r, e in found]
        self.assertEqual(names, ["Quitter", "Quitter l'app"])
        self.assertEqual(found[0][0], 0)
        self.assertEqual(found[1][0], 1)

    def test_starts_with(self):
        items = [
            FakeElement("button", "Ouvrir"),
            FakeElement("button", "Fermer"),
        ]
        found = macos_matches(items, "ouv", "button")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][1].name, "Ouvrir")

    def test_contains(self):
        items = [
            FakeElement("button", "Enregistrer"),
            FakeElement("button", "Exporter"),
        ]
        found = macos_matches(items, "regis", "button")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][1].name, "Enregistrer")

    def test_role_filter(self):
        items = [
            FakeElement("button", "Quitter"),
            FakeElement("menu item", "Quitter"),
        ]
        found = macos_matches(items, "quitter", "button")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][1].role, "button")

    def test_empty_query_returns_all(self):
        items = [
            FakeElement("button", "A"),
            FakeElement("button", "B"),
        ]
        found = macos_matches(items, "", "button")
        self.assertEqual(len(found), 2)

    def test_no_match(self):
        items = [FakeElement("button", "Quitter")]
        found = macos_matches(items, "zzz", "button")
        self.assertEqual(found, [])


@unittest.skipUnless(MAC, "macOS")
class TestRoleKinds(unittest.TestCase):
    """KINDS maps friendly role names to accessibility roles."""

    def test_button_kinds(self):
        self.assertEqual(MACOS_KINDS["push button"], "button")
        self.assertEqual(MACOS_KINDS["check box"], "checkbox")


@unittest.skipUnless(MAC, "macOS")
class TestHotkeys(unittest.TestCase):
    """HOTKEYS maps names to combos."""

    def test_known_hotkeys(self):
        self.assertEqual(MACOS_HOTKEYS["copy"], "cmd+c")
        self.assertEqual(MACOS_HOTKEYS["paste"], "cmd+v")
        self.assertEqual(MACOS_HOTKEYS["select all"], "cmd+a")

    def test_all_have_combos(self):
        for name, combo in MACOS_HOTKEYS.items():
            self.assertIsInstance(name, str)
            self.assertIsInstance(combo, str)
            self.assertIn("+", combo)  # all are modifier combos


class TestUtilNorm(unittest.TestCase):
    """Shared norm() folding."""

    def test_accents_and_case(self):
        self.assertEqual(norm("Save As…"), "save as")
        self.assertEqual(norm("Éléments"), "elements")

    def test_trailing_dot_stripped(self):
        self.assertEqual(norm("Enregistrer sous…"), "enregistrer sous")

    def test_none_and_empty(self):
        self.assertEqual(norm(None), "")
        self.assertEqual(norm(""), "")

    def test_signs_that_are_not_seen(self):
        self.assertEqual(norm("Fi\u200bre\u00adfox \u200eWeb"), "firefox web")
        self.assertEqual(norm("Fermer l\u2019onglet"), "fermer l'onglet")
        self.assertEqual(norm("Ouvrir\u00a0: Mali"), "ouvrir : mali")


class TestLanguagesOfWindows(unittest.TestCase):
    """What the settings of Windows say, with stand-ins for them."""

    def languages(self, listed, menus):
        key = mock.MagicMock()
        store = types.SimpleNamespace(HKEY_CURRENT_USER=1, OpenKey=mock.Mock(return_value=key) if listed else mock.Mock(side_effect=OSError),
                                      QueryValueEx=lambda k, name: (listed, 7))
        system = types.SimpleNamespace(kernel32=types.SimpleNamespace(GetUserDefaultUILanguage=lambda: menus))
        with mock.patch.dict(sys.modules, winreg=store), mock.patch.object(ctypes, "windll", system, create=True):
            return i18n._windows_languages()

    def test_the_list_of_the_user_comes_first(self):
        self.assertEqual(self.languages(["bm-Latn-ML", "fr-FR"], 0x0409), ["bm-Latn-ML", "fr-FR", "en_US"])

    def test_no_list(self):
        self.assertEqual(self.languages(None, 0x040C), ["fr_FR"])


class TestZoomView(unittest.TestCase):
    """Pixels of an enlarged image, brought back to those of the screenshot."""

    def setUp(self):
        self.zoom = ZoomView()
        self.zoom.shown((100, 50, 260, 150), (1280, 800))

    def test_its_pixels(self):
        got = self.zoom.plain("click", {"x": 640, "y": 400, "in_zoom": True, "button": "right"})
        self.assertEqual(got, {"x": 180, "y": 100, "button": "right"})
        got = self.zoom.plain("drag", {"from_x": 0, "from_y": 0, "to_x": 1280, "to_y": 800, "in_zoom": "true"})
        self.assertEqual(got, {"from_x": 100, "from_y": 50, "to_x": 260, "to_y": 150})

    def test_other_calls_are_left_alone(self):
        for name, args in (("click", {"x": 5, "y": 6}), ("click", {"x": 5, "y": 6, "in_zoom": False}), ("type_text", {"text": "x", "in_zoom": True})):
            self.assertEqual(self.zoom.plain(name, args), args)

    def test_mistakes(self):
        with self.assertRaises(ValueError):
            self.zoom.plain("click", {"x": 1281, "y": 10, "in_zoom": True})
        with self.assertRaises(ValueError):
            ZoomView().plain("click", {"x": 1, "y": 1, "in_zoom": True})

    def test_size(self):
        self.assertEqual(self.zoom.larger(320, 200), (1280, 800))
        self.assertEqual(self.zoom.larger(10, 4), (80, 32))  # eight times at most
        self.assertEqual(self.zoom.larger(2560, 100), (1280, 50))


class TestUtilMatchElements(unittest.TestCase):
    """Shared match_elements() ranking."""

    def test_exact_wins(self):
        items = [
            FakeElement("button", "Quitter"),
            FakeElement("button", "Fermer"),
        ]
        found = match_elements(items, "quitter", "button")
        self.assertEqual(found[0][1].name, "Quitter")

    def test_role_filter(self):
        items = [
            FakeElement("button", "Quitter"),
            FakeElement("menu item", "Quitter"),
        ]
        found = match_elements(items, "quitter", "button")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][1].role, "button")

    def test_best_rank_only(self):
        items = [
            FakeElement("button", "Quitter"),
            FakeElement("button", "Quitter l'app"),
            FakeElement("button", "Fermer"),
        ]
        found, best = best_rank_only(items, "quitter", "button")
        self.assertEqual(best, 0)
        names = [e.name for _r, e in found]
        self.assertIn("Quitter", names)
        self.assertIn("Quitter l'app", names)


if __name__ == "__main__":
    unittest.main()

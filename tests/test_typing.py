"""How the Windows backend types, against fields that behave like those of real applications: some lose letters, others change them
on purpose. Windows itself is replaced by a stand-in, so this runs on every system and touches nothing."""
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SHIFTED = dict(zip("1234567890-=[]\\;',./`", '!@#$%^&*()_+{}|:"<>?~'))
PHRASE = "Le Mali sera au Top de sa technologie"
LONG = "\n".join([PHRASE, "Élève à l’œuvre, ça coûte 25 € (100 % à 50) !", "Bolokɔni bɛ baara kɛ ni ɲɛgɛ ye", "ߒߞߏ ߓߊߙߊ", "if (a[0] != b[1]) { c = 'x\\y'; } // 32"] * 2)


def key_of(c):
    """The key of a character on an American keyboard, or None."""
    base = {v: k for k, v in SHIFTED.items()}.get(c, c.lower())
    return base if base in SHIFTED or base in "abcdefghijklmnopqrstuvwxyz \n\t\b" else None


class Clock:
    """Time that passes only when somebody waits."""
    now = 1000.0

    def monotonic(self):
        self.now += 0.0002
        return self.now

    time = perf_counter = monotonic

    def sleep(self, seconds):
        self.now += seconds


class Field:
    """A text field that takes everything as it comes."""
    tells = True

    def __init__(self, text="", selected=0):
        self.text, self.selected, self.pressed, self.last, self.count = text, selected, [], 0.0, 0

    def key(self, c):
        self.pressed.append(c)
        fast, self.last = CLOCK.now - self.last < 0.02, CLOCK.now
        self.count += 1
        if self.selected or c == "\b":
            self.text, self.selected = self.text[:len(self.text) - (self.selected or 1)], 0
        if c == "\b":
            pass
        else:
            self.take(c, fast)

    def take(self, c, fast):
        self.text += c

    def shows(self):
        """What is before the insertion point, or before what is selected."""
        return self.text[:len(self.text) - self.selected] if self.tells else None

    @property
    def erased(self):
        return self.pressed.count("\b")


CLOCK = Clock()
FIELD = Field()


def stand_in():
    """What the backend asks of Windows when it types."""
    fake = types.ModuleType("bolokoni_mcp.winapi")
    fake.__getattr__ = lambda name: mock.MagicMock(name=name)
    vk = {0x0D: "\n", 0x09: "\t", 0x08: "\b"}
    fake.foreground = lambda: 1
    fake.root_owner = lambda h: h
    fake.window = lambda h: {"hwnd": h, "app": "Cible", "title": "Essai", "exe": "cible.exe", "min": False}
    fake.class_of = lambda h: getattr(FIELD, "window", "Edit")
    fake.exists = fake.digested = fake.answers = lambda *_: True
    fake.out_of_reach = lambda h: False
    fake.caret = lambda: None
    fake.screen_size = lambda: (1920, 1080)
    fake.character = lambda c: FIELD.key(c)
    fake.key = lambda code, down: FIELD.key(vk[code]) if down else None
    fake.same_key = lambda a, b: a == b or (key_of(a) == key_of(b) if key_of(a) and key_of(b) else not key_of(a) and not key_of(b))
    fake.UI = types.SimpleNamespace(before_caret=lambda most=400: None if FIELD.shows() is None else FIELD.shows()[-most:],
                                    field_text=lambda most=400: None if FIELD.shows() is None else FIELD.shows()[-most:], not_a_field=lambda: None)
    return fake


def load():
    """The Windows backend, with the stand-in in place of its Windows layer, and its state in a folder of its own."""
    import bolokoni_mcp
    names = ("bolokoni_mcp.winapi", "bolokoni_mcp.windows")
    kept, attributes = {n: sys.modules.pop(n, None) for n in names}, {n: vars(bolokoni_mcp).pop(n, None) for n in ("winapi", "windows")}
    sys.modules[names[0]] = stand_in()
    try:
        with mock.patch.dict(os.environ, {"BOLOKONI_STATE_DIR": tempfile.mkdtemp(), "BOLOKONI_OVERLAY": "off"}):
            from bolokoni_mcp import windows
    finally:
        for n in names:
            sys.modules.pop(n, None)
            if kept[n]:
                sys.modules[n] = kept[n]
        for n, module in attributes.items():
            vars(bolokoni_mcp).pop(n, None)
            if module:
                setattr(bolokoni_mcp, n, module)
    windows.time = CLOCK
    return windows


WINDOWS = load()


class Typing(unittest.TestCase):
    def types(self, field, text, want=None, erased=0, **args):
        """Type in a field, and compare what it holds then with what is wanted."""
        global FIELD
        FIELD = field
        with mock.patch.object(sys, "stderr"):
            said = WINDOWS.t_type({"text": text, **args})
        self.assertEqual(field.text, text if want is None else want)
        if erased is not None:
            self.assertEqual(field.erased, erased)
        return said


class Faithful(Typing):
    """Nothing is ever erased where the letters arrive."""

    def test_simple_field(self):
        said = self.types(Field(), LONG)
        self.assertEqual(FIELD.pressed, list(LONG))
        self.assertNotIn("Check it", said)

    def test_after_what_was_there(self):
        self.types(Field("Bonjour. "), PHRASE, "Bonjour. " + PHRASE)
        self.types(Field("-" * 200), "-" * 60, "-" * 260)

    def test_in_place_of_what_is_selected(self):
        self.types(Field("Rapport", 7), "Rapport 2")
        self.types(Field("Le Rapport", 7), "Rapport 2", "Le Rapport 2")
        self.types(Field("Le Mali sera", 4), "Le Mali sera au Top", "Le Mali Le Mali sera au Top")

    def test_word_completed_by_the_field(self):
        class Address(Field):
            """Adds the end of a known address, selected."""
            def take(self, c, fast):
                super().take(c, fast)
                if len(self.text) > 1 and "oktra.dev".startswith(self.text):
                    self.text, self.selected = "oktra.dev", len("oktra.dev") - len(self.text)
        self.types(Address(), "oktr", "oktra.dev")
        self.types(Address(), "oktra.dev/mali")

    def test_letters_that_show_late(self):
        class Late(Field):
            def __init__(self):
                super().__init__()
                self.seen = []

            def take(self, c, fast):
                super().take(c, fast)
                self.seen.append((CLOCK.now + 0.7, len(self.text)))

            def shows(self):
                return self.text[:max([n for t, n in self.seen if t <= CLOCK.now], default=0)]
        self.types(Late(), LONG)

    def test_password_and_terminal(self):
        class Secret(Field):
            tells = False
        self.types(Secret(), "motdepasse")

        class NoEcho(Field):  # a password asked in a terminal, inside a page
            def shows(self):
                return ""
        self.types(NoEcho(), "motdepasse, et la suite")

        class Console(Field):
            window = "CASCADIA_HOSTING_WINDOW_CLASS"

            def shows(self):
                return "C:\\> " + self.text[::2]
        self.types(Console(), "dir /b")


class Lossy(Typing):
    """Letters that a field loses are typed again."""

    def test_lost_letters(self):
        class Loses(Field):
            def take(self, c, fast):
                if not (fast and self.count % 7 == 3):
                    super().take(c, fast)
        said = self.types(Loses(), LONG, erased=None)
        self.assertLess(FIELD.erased, 60)  # it slows down once it knows
        self.assertNotIn("Check it", said)
        self.types(Loses("déjà là "), PHRASE, "déjà là " + PHRASE, erased=None)
        self.types(Loses(), "-" * 300, erased=None)

    def test_last_letters_lost(self):
        class Forgets(Field):
            def take(self, c, fast):
                if self.count not in (19, 20):
                    super().take(c, fast)
        self.types(Forgets(), PHRASE, erased=0)  # nothing to erase, only to complete

    def test_wrong_shift(self):
        class Late(Field):  # Shift was already released when the application looked at it
            def take(self, c, fast):
                low = key_of(c)
                super().take(low if fast and self.count % 3 and low and c != low else c, fast)
        self.types(Late(), LONG, erased=None)
        self.assertGreater(FIELD.erased, 0)

    def test_letters_without_a_key_mixed_up(self):
        class Mixes(Field):
            other = "€"

            def take(self, c, fast):
                if key_of(c):
                    return super().take(c, fast)
                super().take(self.other if fast else c, fast)
                self.other = c
        self.types(Mixes(), LONG, erased=None)
        self.assertGreater(FIELD.erased, 0)

    def test_page_that_freezes(self):
        class Freezes(Field):
            """The browser answers, but the page is busy for three seconds: the keys wait."""
            def __init__(self):
                super().__init__()
                self.waiting, self.wakes = [], None

            def key(self, c):
                self.wakes = self.wakes or CLOCK.now + 3
                self.waiting.append(c)
                self.shows()

            def shows(self):
                if self.wakes and CLOCK.now > self.wakes:
                    for c in self.waiting:
                        super().key(c)
                    self.waiting = []
                return self.text
        self.types(Freezes(), LONG, erased=None)


class OwnWay(Typing):
    """What an application changes on purpose is left as it is."""

    def test_capital_at_the_beginning(self):
        class Capital(Field):
            def take(self, c, fast):
                super().take(c.upper() if not self.text.strip() or self.text.endswith(". ") else c, fast)
        self.types(Capital(), "le mali. sera au top", "Le mali. Sera au top")

    def test_everything_in_capitals(self):
        class Upper(Field):
            def take(self, c, fast):
                super().take(c.upper(), fast)
        self.types(Upper(), "ab 1234 md", "AB 1234 MD")

    def test_quotes_and_signs(self):
        class Typographer(Field):
            def take(self, c, fast):
                super().take(c, fast)
                for old, new in (("'", "\u2019"), (' "', " \u201c"), ('"', "\u201d"), ("->", "\u2192"), ("...", "\u2026"), (":)", "\U0001f60a"), ("(c)", "\u00a9"), ("1/2", "\u00bd"), ("teh ", "the ")):
                    self.text = self.text.replace(old, new)
        self.types(Typographer(), "l'un \"dit\" -> non... :) (c) 1/2 teh end", "l\u2019un \u201cdit\u201d \u2192 non\u2026 \U0001f60a \u00a9 \u00bd the end")

    def test_marks_of_a_notebook(self):
        class Notebook(Field):
            """- makes a list, # a title, ** bold letters."""
            def take(self, c, fast):
                super().take(c, fast)
                start, line = self.text[:self.text.rfind("\n") + 1], self.text[self.text.rfind("\n") + 1:]
                if line in ("- ", "# ", "1. ", "[] "):
                    self.text = start
                elif line.count("**") == 2 and line.endswith("**"):
                    self.text = start + line.replace("**", "")
        self.types(Notebook(), "# Titre\n- un\n- **deux** et trois\n1. quatre\n[] cinq", "Titre\nun\ndeux et trois\nquatre\ncinq")

    def test_field_that_refuses_letters(self):
        class Digits(Field):
            def take(self, c, fast):
                if c.isdigit():
                    super().take(c, fast)
        self.types(Digits(), "+223 70 00 00 01", "22370000001", erased=None)

        class Short(Field):
            def take(self, c, fast):
                if len(self.text) < 6:
                    super().take(c, fast)
        self.types(Short(), "Bamako, Mali", "Bamako")

        class Corrects(Field):
            def take(self, c, fast):
                super().take(c, fast)
                self.text = self.text.replace("mmm", "mm")
        self.types(Corrects(), "hmmmm, voyons cela de plus pr\u00e8s", "hmm, voyons cela de plus pr\u00e8s", erased=None)

    def test_completion(self):
        class Editor(Field):
            def take(self, c, fast):
                super().take(c, fast)
                self.text = self.text.replace("con.", "console.")
        self.types(Editor(), "con.log(1);", "console.log(1);")

    def test_message_sent_by_enter(self):
        class Chat(Field):
            sent = ()

            def take(self, c, fast):
                if c == "\n":
                    self.sent, self.text = self.sent + (self.text,), ""
                else:
                    super().take(c, fast)
        self.types(Chat(), "bonjour\nune question\n", "")
        self.assertEqual(FIELD.sent, ("bonjour", "une question"))


class Nowhere(Typing):
    def test_enter_is_not_pressed(self):
        class Page(Field):
            def shows(self):
                return "Un article"
        with self.assertRaisesRegex(RuntimeError, "Enter was not pressed"):
            self.types(Page("Un article"), "perdu\n")
        self.assertNotIn("\n", FIELD.pressed)

    def test_nothing_on_a_button(self):
        with mock.patch.object(WINDOWS.w.UI, "not_a_field", lambda: 'button "Payer"'), self.assertRaisesRegex(RuntimeError, 'nothing was typed.*button "Payer"'):
            self.types(Field(), "Bamako\n")
        self.assertEqual(FIELD.pressed, [])

    def test_a_window_comes_in_front(self):
        field = Field()
        with mock.patch.object(WINDOWS.w, "foreground", lambda: 2 if len(field.pressed) == 7 else 1), self.assertRaisesRegex(RuntimeError, "stopped after 7 of 37"):
            self.types(field, PHRASE)
        self.assertEqual(field.text, PHRASE[:7])


class Desk:
    """Windows that come and go after an application is opened: (from, to, handle, title, picture shown at the start?)."""

    def __init__(self, *plan, front=1, steals=()):
        self.plan, self.at, self.front, self.steals, self.asked = [(0, 1e9, 1, "Avant", False), *plan], None, front, list(steals), []

    def past(self):
        return CLOCK.now - self.at if self.at else -1

    def windows(self):
        return [{"hwnd": h, "app": "Bureau", "title": t, "exe": f"{h}.exe", "min": False} for a, b, h, t, _ in self.plan if h == 1 or a <= self.past() < b]

    def foreground(self):
        for when, h in list(self.steals):
            if self.past() >= when:
                self.front = h
                self.steals.remove((when, h))
        return self.front

    def bring_forward(self, h):
        self.asked.append(h)
        self.front = h
        return True

    def open(self, **args):
        with mock.patch.multiple(WINDOWS.w, create=True, windows=self.windows, foreground=self.foreground, bring_forward=self.bring_forward, put_start_away=lambda: False,
                                 window=lambda h: next((r for r in self.windows() if r["hwnd"] == h), None), applications=lambda: [("Tableur", "tableur")],
                                 launch=lambda target: setattr(self, "at", CLOCK.now) or True, is_splash=lambda h: any(p[2] == h and p[4] for p in self.plan)), \
                mock.patch.object(WINDOWS, "names_hint", lambda: ""):
            return WINDOWS.t_open_application({"name": "Tableur", **args})


class Opening(unittest.TestCase):
    def test_simple(self):
        desk = Desk((0.5, 1e9, 2, "Sans titre", False), steals=[(0.6, 2)])
        self.assertIn("Launched Tableur. Active window: Bureau - Sans titre", desk.open())
        self.assertEqual(desk.asked, [])

    def test_picture_first(self):
        desk = Desk((0.3, 2.5, 2, "", True), (2.4, 1e9, 3, "Sans titre", False), steals=[(0.3, 2), (2.6, 3)])
        self.assertIn("Sans titre", desk.open())
        self.assertGreater(desk.past(), 2.5)

    def test_window_that_stays_behind(self):
        desk = Desk((0.5, 1e9, 2, "Sans titre", False))
        self.assertIn("Sans titre", desk.open())
        self.assertEqual(desk.asked, [2])

    def test_the_window_before_comes_back(self):
        desk = Desk((0.5, 1e9, 2, "Sans titre", False), steals=[(0.6, 2), (0.8, 1)])
        self.assertIn("Sans titre", desk.open())
        self.assertEqual(desk.front, 2)

    def test_window_without_a_frame(self):
        desk = Desk((0.5, 1e9, 2, "Jeu", True), steals=[(0.6, 2)])
        self.assertIn("Launched Tableur. Active window: Bureau - Jeu", desk.open())

    def test_nothing_comes(self):
        self.assertIn("no window was seen yet", Desk().open(wait=2))


if __name__ == "__main__":
    unittest.main()

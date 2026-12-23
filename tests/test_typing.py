"""How the Windows backend types and clicks, against fields that behave like those of real applications: some lose letters, others change
them on purpose. Windows itself is replaced by a stand-in, so this runs on every system and touches nothing."""
import os
import random
import re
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
    tells = lines = True  # does it tell its text? is it one of the text boxes of Windows, with several lines?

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
    fake.many_lines = lambda: FIELD.lines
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
        with self.assertRaisesRegex(RuntimeError, "Enter was not pressed"):  # not the command that was meant
            self.types(Console(), "dir /b\n")

        class Again(Console):  # the same command, right, is a line above
            def shows(self):
                return "C:\\> dir /b\nnote.txt\n" + super().shows()
        with self.assertRaisesRegex(RuntimeError, "Enter was not pressed"):
            self.types(Again(), "dir /b\n")

    def test_console_that_opens(self):
        """It shows what was typed once it is ready. Its keys wait for it, in their order."""
        for ready in (0.4, 1.5, 60):
            class Opens(Field):
                window, since = "ConsoleWindowClass", CLOCK.now + ready

                def shows(self):
                    return "C:\\> " + self.text if CLOCK.now > self.since else ""
            self.assertNotIn("Check it", self.types(Opens(), "echo Le Mali sera au Top de sa technologie> note.txt\n"))

    def test_password_in_a_console(self):
        for shows in (lambda n: "Password: ", lambda n: "Password: " + "*" * n, lambda n: "C:\\> connexion motdepasse.txt\nPassword: "[:40 + n]):  # its question may still be coming
            class Asks(Field):
                window = "ConsoleWindowClass"

                def shows(self):
                    return shows(len(self.text))
            for text in ("motdepasse\n", "motdepasse"):
                said = self.types(Asks(), text)
                self.assertNotIn("Check it", said)
                self.assertIn("does not show it", said)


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

    def freezing(self, *spells, loses=lambda n: False):
        """The browser answers, but the page is busy at these times: (from, to), in seconds after the first letter. The keys wait."""
        class Freezes(Field):
            def __init__(self, text=""):
                super().__init__(text)
                self.waiting, self.first = [], None

            def key(self, c):
                self.first = self.first or CLOCK.now
                self.waiting.append(c)
                self.shows()

            def shows(self):
                if self.first and not any(a <= CLOCK.now - self.first < b for a, b in spells):
                    for c in self.waiting:
                        if not (loses(self.count) and CLOCK.now - self.last < 0.02):
                            super().key(c)
                        else:
                            self.count, self.last = self.count + 1, CLOCK.now
                    self.waiting = []
                return super().shows()
        return Freezes

    def test_page_that_freezes(self):
        for spells in ([(0, 1)], [(0, 3)], [(0.1, 3)], [(0.05, 2), (4, 6.5)], [(0.3, 3.5), (5, 8)]):
            with self.subTest(spells):
                self.types(self.freezing(*spells)(), LONG, erased=None)
                self.types(self.freezing(*spells)("d\u00e9j\u00e0 l\u00e0. "), PHRASE, "d\u00e9j\u00e0 l\u00e0. " + PHRASE, erased=None)

    def test_page_that_freezes_and_loses_letters(self):
        for spells in ([(0.05, 1)], [(0.1, 2.3)], [(0, 2)], [(0.2, 1.8), (3, 5)]):
            for every in (5, 7, 9):
                with self.subTest(spells=spells, every=every):
                    self.types(self.freezing(*spells, loses=lambda n: n % every == 3)(), LONG, erased=None)

    def test_new_line_that_shows_late(self):
        class Late(Field):
            """Each line begins a moment after Enter, and the first letters after it are lost."""
            broken = 0.0

            def take(self, c, fast):
                if c == "\n":
                    self.broken = CLOCK.now + 0.2
                super().take(c, fast)

            def shows(self):
                return self.text[:self.text.rfind("\n")] if CLOCK.now < self.broken else self.text
        self.types(Late(), LONG)


def in_chrome(text):
    """How Chrome and Edge tell the paragraphs of a rich text: a line break shows with the next letter only, and several as one."""
    body = text.rstrip("\n")
    return re.sub("\n+", "\n", body) + "\n" * (len(text) - len(body) > 1)


def in_firefox(text):
    """The same in Firefox: a line break does not show at all, unless there are several."""
    body = text.rstrip("\n")
    return re.sub("\n+", lambda m: "\n" * (len(m[0]) > 1), body) + "\n" * (len(text) - len(body) > 1)


def in_writer(text):
    """LibreOffice tells one paragraph at a time."""
    return text[text.rfind("\n") + 1:]


KINDS = {"text box": ("Edit", True, str), "unknown": ("Cible", False, str), "Chrome": ("Chrome_WidgetWin_1", False, in_chrome),
         "Firefox": ("MozillaWindowClass", False, in_firefox), "Writer": ("SALFRAME", False, in_writer)}


class Lines(Typing):
    """Line breaks, which applications do not all show."""

    def test_no_line_break_is_added(self):
        for name, (window, lines, told) in KINDS.items():
            for text in (LONG, "un\n\ndeux\ntrois\n\n\nquatre\ncinq", "\nun", "un\n\tdeux\n\n\ttrois", "un\ndeux\n"):
                for before in ("", "d\u00e9j\u00e0 l\u00e0", "un\n\n"):
                    with self.subTest(name, text=text, before=before):
                        class Kind(Field):
                            def shows(self):
                                return told(self.text)
                        Kind.window, Kind.lines = window, lines
                        self.assertNotIn("Check it", self.types(Kind(before), text, before + text))

    def test_lost_line_break(self):
        for name, (window, lines, told) in KINDS.items():
            for lost in ((2,), (1, 3)):
                with self.subTest(name, lost=lost):
                    class Loses(Field):
                        breaks = 0

                        def take(self, c, fast):
                            self.breaks += c == "\n"
                            if c != "\n" or self.breaks not in lost:
                                super().take(c, fast)

                        def shows(self):
                            return told(self.text)
                    Loses.window, Loses.lines = window, lines
                    if name == "Firefox" or name == "Writer":  # nothing tells
                        continue
                    if lines or lost == (2,):
                        self.assertNotIn("Check it", self.types(Loses(), LONG, erased=None))
                    else:  # the first one shows that Enter makes a new line there: before that, it is not pressed twice
                        self.assertIn("some line breaks are missing", self.types(Loses(), LONG, LONG.replace("\n", "", 1), erased=None))

    def test_enter_is_never_repeated_in_a_field_of_one_line(self):
        class Search(Field):
            """Enter searches, and the text stays."""
            lines = False

            def take(self, c, fast):
                if c != "\n":
                    super().take(c, fast)
        for window in ("Cible", "Chrome_WidgetWin_1", "MozillaWindowClass"):
            with self.subTest(window):
                Search.window = window
                said = self.types(Search(), "bamako\nkayes\ngao", "bamakokayesgao")
                self.assertEqual(FIELD.pressed.count("\n"), 2)
                self.assertEqual("Check it" in said, window == "Cible")  # a page may show no line break at all


class Whimsical(Field):
    """Loses letters, misses Shift, mixes the letters without a key, stops for seconds: as much as chance decides."""

    def __init__(self, chance, freezes, kind):
        super().__init__("d\u00e9j\u00e0 \u00e9crit. " if chance.random() < 0.4 else "")
        self.window, self.lines, self.told = KINDS[kind]
        self.start, self.chance, self.waiting, self.first, self.other = self.text, chance, [], None, "\u20ac"
        self.needs = chance.choice([0.008, 0.015, 0.03, 0.06])  # seconds for each letter
        self.loss, self.shift, self.mix = (chance.random() < 0.6 and chance.uniform(0.02, most) for most in (0.4, 0.5, 0.9))
        self.spells = [(a, a + chance.uniform(0.2, 3)) for a in (chance.uniform(0, 20 if n else 0.3) for n in range(freezes))]

    def key(self, c):
        self.first = self.first or CLOCK.now
        self.waiting.append(c)
        self.shows()

    def shows(self):
        if self.first and not any(a <= CLOCK.now - self.first < b for a, b in self.spells):
            waiting, self.waiting = self.waiting, []
            for c in waiting:
                fast, self.last = CLOCK.now - self.last < self.needs, CLOCK.now
                if fast and self.chance.random() < self.loss and (c != "\n" or self.lines):
                    continue
                low = key_of(c)
                if fast and low and self.chance.random() < self.shift:
                    c = low
                if fast and not low and self.chance.random() < self.mix:
                    c, self.other = self.other, c
                self.text = self.text[:-1] if c == "\b" else self.text + c
        return self.told(self.text)


class Chance(unittest.TestCase):
    def many(self, freezes, kind="text box", seeds=60):
        """(texts that are wrong in the end, without a word about it, right but with a false alarm), among many fields."""
        global FIELD
        wrong, silent, alarms = [], [], []
        for seed in range(seeds):
            FIELD = field = Whimsical(random.Random(seed), freezes, kind)
            with mock.patch.object(sys, "stderr"):
                try:
                    said = WINDOWS.t_type({"text": LONG})
                except RuntimeError as e:
                    said = f"Check it: {e}"
            CLOCK.now += 30
            field.shows()
            right = field.text == field.start + LONG
            if not right:
                wrong.append(seed)
            if ("Check it" in said) == right:
                (alarms if right else silent).append(seed)
        return wrong, silent, alarms

    def test_letters_lost(self):
        for kind in ("text box", "unknown", "Chrome", "Firefox"):
            with self.subTest(kind):
                self.assertEqual(self.many(0, kind), ([], [], []))

    def test_letters_lost_by_an_application_that_stops_for_seconds(self):
        for kind in ("text box", "unknown", "Chrome", "Firefox"):
            with self.subTest(kind):
                wrong, silent, alarms = self.many(2, kind)
                self.assertLess(len(wrong), 5, wrong)
                self.assertEqual(silent, [])  # at worst, the assistant is told
                self.assertLess(len(alarms), 5, alarms)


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

    def test_nothing_on_a_button_of_a_busy_application(self):
        asked = []

        def busy():
            asked.append(CLOCK.now)
            if len(asked) < 3:
                raise OSError("it cannot tell yet")
            return 'button "Payer"'
        with mock.patch.object(WINDOWS.w.UI, "not_a_field", busy), self.assertRaisesRegex(RuntimeError, 'nothing was typed.*button "Payer"'):
            self.types(Field(), "Bamako ")
        self.assertEqual(FIELD.pressed, [])

    def test_nothing_in_an_application_that_hangs(self):
        with mock.patch.object(WINDOWS.w, "digested", lambda *_: False), self.assertRaisesRegex(RuntimeError, "nothing was typed: Cible - Essai does not answer"):
            self.types(Field(), "Bamako")
        self.assertEqual(FIELD.pressed, [])

    def test_an_application_that_never_tells(self):
        with mock.patch.object(WINDOWS.w.UI, "not_a_field", mock.Mock(side_effect=OSError)):
            self.types(Field(), "Bamako")

    def test_a_window_comes_in_front(self):
        field = Field()
        with mock.patch.object(WINDOWS.w, "foreground", lambda: 2 if len(field.pressed) == 7 else 1), self.assertRaisesRegex(RuntimeError, "stopped after 7 of 37"):
            self.types(field, PHRASE)
        self.assertEqual(field.text, PHRASE[:7])


class Moving(unittest.TestCase):
    """What slides in, like a list that opens, moves while the pointer is on its way to it."""

    def reach(self, top, lives=1e9):
        began, went = CLOCK.now, []
        e = types.SimpleNamespace(away=False, node=None, box=None, describe=lambda: 'list item "Mopti"')
        place = lambda _: (200, round(top(CLOCK.now - began)), 122, 20) if CLOCK.now - began < lives else None

        def points(e):
            e.box = place(None)
            return [(e.box[0] + 61, e.box[1] + 10)]
        with mock.patch.multiple(WINDOWS.w, create=True, cursor=lambda: (700, 700), move=lambda x, y: went.append((x, y)), window_at=lambda x, y: 1), \
                mock.patch.multiple(WINDOWS.w.UI, create=True, points=points, place=place, is_at=lambda *_: True):
            at = WINDOWS.go_to(e, [1])
        self.assertEqual(went[-1], at)
        return at, CLOCK.now - began

    def test_a_list_that_opens(self):
        at, _ = self.reach(lambda t: 222 + min(22, 40 * t))
        self.assertEqual(at, (261, 254))

    def test_what_stands_still_takes_no_longer(self):
        at, took = self.reach(lambda t: 222)
        self.assertEqual(at, (261, 232))
        self.assertLess(took, 0.6)

    def test_what_never_stops(self):
        _, took = self.reach(lambda t: 222 + 40 * t)
        self.assertLess(took, 3)

    def test_what_a_page_makes_again_under_the_pointer(self):
        at, _ = self.reach(lambda t: 222, lives=0.05)
        self.assertEqual(at, (261, 232))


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

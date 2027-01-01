"""Bolokoni for Windows: MCP stdio server that lets an AI assistant use the desktop.

Nothing to install: the Python standard library, and what Windows itself has. user32 moves the mouse,
presses the keys and manages the windows; GDI and GDI+ take the images; UI Automation, made for screen
readers, names the buttons, fields and menus of the applications and tells where they are (winapi.py).

Positions are real pixels of the main screen, whatever the scale of the display.
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
import sys
import time

from . import __version__ as SERVER_VERSION, i18n
from . import winapi as w
from .agents import AGENT_TOOLS, INSTRUCTIONS as AGENT_INSTRUCTIONS, Coordinator, with_agent_tools
from .util import ZoomView, batch_step, match_elements, norm, the_one
from .workflow import SequenceEngine

MAX_WIDTH = int(os.environ.get("BOLOKONI_MAX_WIDTH", "1280"))
JPEG_QUALITY = float(os.environ.get("BOLOKONI_JPEG_QUALITY", "0.7"))
SETTLE = float(os.environ.get("BOLOKONI_SETTLE", "0.3"))
GLIDE = float(os.environ.get("BOLOKONI_GLIDE", "0.35"))  # longest pointer movement, in seconds

_scale = {"x": 0.0, "y": 0.0, "w": 0, "h": 0}  # screen pixels for one pixel of the last screenshot
_target = None  # last window in use that is not the assistant's
ZOOM = ZoomView()


def nap(seconds):
    """Wait, unless the user presses Esc."""
    end = time.monotonic() + seconds
    while True:
        COORD.breathe()
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(left, 0.03))


# --------------------------------------------------------------- images ----
def scale():
    """Coordinates given by the assistant are pixels of the last screenshot, or of one it would get now."""
    if not _scale["w"]:
        sw, sh = w.screen_size()
        width = min(MAX_WIDTH, sw)
        _scale.update(x=sw / width, y=sh / round(sh * width / sw), w=width, h=round(sh * width / sw))
    return _scale


def on_screen(x, y):
    """Screen position of a pixel of the screenshot: its middle."""
    s, x, y = scale(), float(x), float(y)
    if not (-0.5 <= x <= s["w"] and -0.5 <= y <= s["h"]):
        raise ValueError(f"({x:g},{y:g}) is outside the screenshot, which is {s['w']}x{s['h']}")
    sw, sh = w.screen_size()
    return min(sw - 1, int((x + 0.5) * s["x"])), min(sh - 1, int((y + 0.5) * s["y"]))


def in_image(x, y):
    s = scale()
    return int(x / s["x"]), int(y / s["y"])


def image(jpeg, text):
    return [{"type": "image", "data": base64.b64encode(jpeg).decode(), "mimeType": "image/jpeg"}, {"type": "text", "text": text}]


def t_screenshot(args):
    sw, sh = w.screen_size()
    width = max(200, min(int(args.get("max_width") or MAX_WIDTH), sw))
    height = round(sh * width / sw)
    lines = ""
    boxes = []
    if args.get("highlight"):
        try:
            shown = [e for e in elements(scope("")[1]) if e.enabled and e.box and not e.away and e.role not in WEAK and e.name != "unnamed field"][:60]
            boxes = [e.box for e in shown]
            lines = "\nHighlighted clickable elements:\n" + "\n".join(
                f"{i + 1}. {e.describe()} at ({int((e.box[0] + e.box[2] / 2) * width / sw)},{int((e.box[1] + e.box[3] / 2) * height / sh)})" for i, e in enumerate(shown))
        except (RuntimeError, ValueError, OSError) as e:
            lines = f"\n(highlight unavailable: {e})"
    cx, cy = w.cursor()
    jpeg = w.capture(0, 0, sw, sh, width, height, float(args.get("quality") or JPEG_QUALITY), dot=(cx, cy), boxes=boxes)
    _scale.update(x=sw / width, y=sh / height, w=width, h=height)
    px, py = in_image(cx, cy)
    note()
    return image(jpeg, f"Screenshot {width}x{height} px (screen {sw}x{sh}), cursor at ({px},{py}) shown as a red dot. "
                       "Use these pixel coordinates for actions, but click what has a visible name with click_element, which is exact." + lines)


def t_inspect(args):
    try:
        names = t_find_elements({})
    except (RuntimeError, ValueError, OSError) as e:
        names = f"(the elements cannot be read: {e})"
    return t_screenshot({**args, "highlight": True})[:1] + [{"type": "text", "text": names}]


def t_zoom(args):
    s, region = scale(), [float(v) for v in args["region"]]
    if len(region) != 4:
        raise ValueError("region is [x0, y0, x1, y1], in pixels of the last screenshot")
    x0, y0, x1, y1 = max(0.0, region[0]), max(0.0, region[1]), min(float(s["w"]), region[2]), min(float(s["h"]), region[3])
    if x1 - x0 < 1 or y1 - y0 < 1:
        raise ValueError("region is [x0, y0, x1, y1], in pixels of the last screenshot")
    left, top, right, bottom = (round(v) for v in (x0 * s["x"], y0 * s["y"], x1 * s["x"], y1 * s["y"]))
    size = ZOOM.larger(right - left, bottom - top)
    jpeg = w.capture(left, top, right - left, bottom - top, *size, 0.85)
    ZOOM.shown((left / s["x"] - 0.5, top / s["y"] - 0.5, right / s["x"] - 0.5, bottom / s["y"] - 0.5), size)  # on_screen() adds this half pixel
    return image(jpeg, f"Zoom of [{x0:g},{y0:g},{x1:g},{y1:g}], {size[0]}x{size[1]} px. To click something seen here, give its pixels in this "
                       "image with in_zoom=true; without it, coordinates are those of the screenshot.")


# ---------------------------------------------------------------- mouse ----
def glide(x, y):
    """Move the pointer to a place along the way, from where this agent last was: people can follow it."""
    start = COORD.place or w.cursor()
    far = math.hypot(x - start[0], y - start[1])
    slide(start, (x, y), min(GLIDE, 0.08 + far / 3000) if far > 3 else 0)


def slide(a, b, seconds):
    """Move the pointer from a to b, slowly at both ends."""
    start = time.monotonic()
    while time.monotonic() - start < seconds:
        t = (time.monotonic() - start) / seconds
        t = t * t * (3 - 2 * t)
        point(round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t))
        nap(1 / 60)
    point(*b)


def point(x, y):
    w.move(x, y)
    COORD.publish(x, y)


def click_at(x, y, button="left", clicks=1, held=()):
    glide(x, y)
    nap(0.04)
    try:
        for vk in held:
            w.key(vk, True)
        for _ in range(clicks):
            w.button(button, True, (x, y))
            time.sleep(0.02)
            w.button(button, False, (x, y))
            nap(0.05)
    finally:
        for vk in reversed(held):
            w.key(vk, False)


def modifiers(names):
    return [vk_of(m) for m in names or []]


def t_click(args):
    guard_self(on_screen(args["x"], args["y"]))
    before = w.foreground()
    shell = w.is_shell(w.window_at(*on_screen(args["x"], args["y"])))
    click_at(*on_screen(args["x"], args["y"]), args.get("button", "left"), max(1, min(int(args.get("clicks", 1)), 3)), modifiers(args.get("modifiers")))
    nap(0.15)
    said = f"Clicked at ({args['x']:g},{args['y']:g})." + note() + (names_hint() if w.foreground() != before else
           " If it missed, do not aim again: use click_element with the visible name.")
    if shell:
        anything()
    return said


def t_move(args):
    glide(*on_screen(args["x"], args["y"]))
    return f"Moved to ({args['x']:g},{args['y']:g})."


def t_drag(args):
    a, b = on_screen(args["from_x"], args["from_y"]), on_screen(args["to_x"], args["to_y"])
    guard_self(a)
    button, held = args.get("button", "left"), modifiers(args.get("modifiers"))
    glide(*a)
    nap(0.06)
    try:
        for vk in held:
            w.key(vk, True)
        w.button(button, True, a)
        nap(0.08)  # an application waits a little before it takes it for a drag
        w.digested(1.5)  # and a drawing program may need a second to begin its first line
        slide(a, b, max(0.2, min(5.0, float(args.get("duration", 0.4)))))
        nap(0.08)
    finally:
        w.button(button, False, b)
        for vk in reversed(held):
            w.key(vk, False)
    w.digested(1.5)
    nap(0.1)
    return "Dragged." + note()


def t_scroll(args):
    if args.get("x") is not None and args.get("y") is not None:
        glide(*on_screen(args["x"], args["y"]))
        nap(0.03)
    guard_self(w.cursor())
    way = args.get("direction") or "down"
    if way not in ("up", "down", "left", "right"):
        raise ValueError("direction must be up, down, left or right")
    for _ in range(max(1, min(int(args.get("amount", 3)), 50))):
        w.wheel(120 if way in ("up", "right") else -120, way in ("left", "right"))
        nap(0.02)
    nap(0.15)
    return f"Scrolled {way}."


def t_cursor_position(args):
    return "Pointer at ({},{}) in screenshot pixels.".format(*in_image(*w.cursor()))


# ------------------------------------------------------------- keyboard ----
KEYS = {"return": 0x0D, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
        "insert": 0x2D, "ins": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "page up": 0x21, "pgup": 0x21, "pagedown": 0x22, "page down": 0x22,
        "pgdn": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "option": 0x12,
        "altgr": 0xA5, "win": 0x5B, "windows": 0x5B, "super": 0x5B, "meta": 0x5B, "cmd": 0x5B, "command": 0x5B, "menu": 0x5D, "apps": 0x5D,
        "capslock": 0x14, "caps lock": 0x14, "numlock": 0x90, "scrolllock": 0x91, "print": 0x2C, "printscreen": 0x2C, "pause": 0x13,
        "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF, "playpause": 0xB3}
KEYS.update({f"f{i}": 0x6F + i for i in range(1, 25)})
KEYS.update({f"numpad{i}": 0x60 + i for i in range(10)})
MODIFIERS = (0x10, 0x11, 0x12, 0xA5, 0x5B)
HOTKEYS = {"copy": "ctrl+c", "paste": "ctrl+v", "cut": "ctrl+x", "select all": "ctrl+a", "undo": "ctrl+z", "redo": "ctrl+y", "print": "ctrl+p",
           "save": "ctrl+s", "save as": "ctrl+shift+s", "new": "ctrl+n", "open": "ctrl+o", "close": "ctrl+w", "close window": "alt+f4", "find": "ctrl+f",
           "switch app": "alt+tab", "start menu": "win", "search": "win+s", "run": "win+r", "show desktop": "win+d", "explorer": "win+e",
           "task manager": "ctrl+shift+esc", "screenshot selection": "win+shift+s"}


def vk_of(name):
    """Virtual key of a name or a character, on the keyboard layout in use."""
    n = str(name).strip()
    vk = KEYS.get(n.lower())
    if vk is None and len(n) == 1:
        vk = w.vk_of_char(n.lower())[0]
    if vk is None:
        raise ValueError(f"unknown key {name!r}")
    return vk


def combo(keys):
    """(modifiers, key) of 'ctrl+shift+t'; '+' itself is a key: 'ctrl++'."""
    parts = [p for p in keys.strip().lower().replace("++", "+plus").split("+") if p.strip()]
    parts = ["+" if p == "plus" else p for p in parts]
    if not parts:
        raise ValueError("give a key, for example 'return' or 'ctrl+c'")
    held, last = [vk_of(p) for p in parts[:-1]], parts[-1]
    if any(vk not in MODIFIERS for vk in held):
        raise ValueError(f"{keys!r}: only the last one may be an ordinary key")
    if len(last) == 1 and last not in KEYS:
        vk, level = w.vk_of_char(last)
        if vk is None:
            raise ValueError(f"the keyboard layout in use has no key for {last!r}: use type_text")
        # ctrl+1 is the key of 1 even where 1 needs Shift; ctrl+? needs it
        if not last.isalnum():
            held += [m for bit, m in ((1, 0x10), (2, 0x11), (4, 0x12)) if level & bit and m not in held]
        return held, vk
    return held, vk_of(last)


def press(held, vk):
    down = []
    try:
        for m in held:
            w.key(m, True)
            down.append(m)
            time.sleep(0.008)
        w.key(vk, True)
        time.sleep(0.012)
        w.key(vk, False)
    finally:
        for m in reversed(down):
            w.key(m, False)


def t_key(args):
    held, vk = combo(args.get("keys") or args.get("key") or "")
    system = vk == 0x5B or 0x5B in held or 0x12 in held and vk == 0x09  # these go to Windows, not to the window
    if not system:
        guard_self()
        same_window()
        arrive()
    for _ in range(max(1, min(int(args.get("repeat", 1)), 100))):
        press(held, vk)
        nap(0.02)
    nap(0.15)
    arrive()
    said = "Pressed." + note()
    if system:
        anything()
    return said


def t_hotkey(args):
    name, keys = args.get("name") or "", (args.get("keys") or "").strip()
    if name:
        keys = HOTKEYS.get(norm(name))
        if not keys:
            raise ValueError(f"unknown hotkey {name!r}. Known: " + ", ".join(sorted(HOTKEYS)))
    if not keys:
        raise ValueError("give 'name' (e.g. 'copy') or 'keys' (e.g. 'ctrl+c')")
    return t_key({"keys": keys, "repeat": args.get("repeat", 1)})


def arrive(settled=False):
    """Bring the cursor of the agent to where the next letter goes, when Windows can tell."""
    if not COORD.drawing():
        return
    at, still, end = w.caret(), 0, time.monotonic() + 2.5
    while settled and still < 2 and time.monotonic() < end:  # an application may write, and tell where, a little late
        nap(0.04)
        w.answers(w.foreground(), 1.0)
        was, at = at, w.caret()
        still = still + 1 if at == was else 0
    if at:
        COORD.glide(*at)


STROKES = {"\n": 0x0D, "\t": 0x09, "\b": 0x08}
CONSOLES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PuTTY", "mintty"}  # what they show is not a field, and a password shows nothing
MARKS = re.compile(r"\s*([-*+>#]+|\d+[.)]|\[[ xX]?\])\s+")  # what some editors turn into a list or a title at the beginning of a line


def t_type(args):
    guard_self()
    same_window()
    if args["text"].strip():
        in_a_field()
    writing = Writing(args["text"].replace("\r\n", "\n"), max(0.0, min(float(args.get("char_delay", 0.006)), 1.0)))
    arrive()
    said = writing.run()
    arrive(settled=True)
    return f"Typed {len(writing.text)} characters." + said + note()


class Writing:
    """A text on its way to the field in use. If the field tells what it holds, every few letters are compared with it: what the
    application lost, because it is late or too busy, is typed again, more slowly; what it changes on purpose is left as it is."""
    STEP = 20  # letters typed before looking

    def __init__(self, text, pause):
        self.text, self.pause, self.done = text, pause, 0
        self.front, self.drawn, self.look = w.foreground(), COORD.drawing(), time.monotonic() + 0.12
        kind, self.held = w.class_of(self.front), field_text()  # held: what was there before, None if the field does not tell
        self.console = kind in CONSOLES
        self.watching = not self.console
        self.page, self.silent = kind.startswith(("Chrome_", "Mozilla")), kind.startswith("Mozilla")  # see new_lines
        self.lines = w.many_lines()  # is it sure that this field shows its line breaks?
        self.hurt = self.proved = self.joined = self.parts = False  # it has lost letters; has shown some; has not shown a line break; tells one paragraph at a time
        self.hidden = False  # a console that does not show what is typed

    def run(self):
        while self.done < len(self.text):
            began = time.monotonic()
            was = before() if self.watching else None
            self.watching = self.watching and time.monotonic() - began < 0.25  # too slow to be asked all the time
            first = not self.done
            breaks = re.match("\n*", self.text[self.done:])[0]
            if breaks:
                first, (was, breaks) = True, self.enter(breaks, was)
            some = re.match("\t|[^\n\t]*", self.text[self.done:self.done + self.STEP])[0]
            for c in some:
                self.send(c)
                self.done += 1
            if self.watching and was is not None and some.strip("\t"):
                self.watching = self.mend(breaks, some, was, first)
            if self.drawn:
                self.follow()
        nap(0.06)
        w.digested()  # it may have stopped for a moment, for instance to load the letters of another script
        said = "" if self.text.endswith("\n") else self.trouble(self.text)
        return said or (" The console does not show it, as when it asks for a password." if self.hidden else "")

    def enter(self, breaks, was):
        """Line breaks. The last ones often send: not if the text went elsewhere.
        Returns what is before the letters that follow, and which line breaks should show with them."""
        if self.done and self.done + len(breaks) == len(self.text):
            trouble, was = self.trouble(self.text[:self.done]), None
            if trouble:
                raise RuntimeError(f"Enter was not pressed after the text.{trouble} Look at the screen: something else may have the keyboard")
        for c in breaks:
            self.send(c)
            self.done += 1
        end = time.monotonic() + 0.2
        while was is not None:
            now = before(len(was) + 80)
            if now is None or was not in now:
                self.parts = True
                return now, ""
            if now[now.rfind(was) + len(was):] if was else now:
                break
            if time.monotonic() > end:  # a web page shows a line break only with the next letter; an empty paragraph shows nothing
                return was, breaks if was or self.lines else ""
            nap(0.012)
        return was, breaks

    def send(self, c):
        now = w.foreground()
        if now != self.front and self.front and now and w.root_owner(now) != w.root_owner(self.front):  # a list of proposals under a field is fine
            raise RuntimeError(f"{line(w.window(now))} came in front while writing: stopped after {self.done} of {len(self.text)} characters. "
                               "Look at the screen before going on")
        if c in STROKES:
            press((), STROKES[c])
        else:
            w.character(c)
        if not w.digested():
            raise RuntimeError(f"{line(w.window(self.front))} does not answer any more: stopped after about {self.done} of {len(self.text)} characters. "
                               "Look at the screen before going on")
        nap(self.pause)
        if self.drawn and time.monotonic() >= self.look:
            self.follow()

    def follow(self):
        """Bring the cursor of the agent to where the text has got to."""
        began = time.monotonic()
        at = w.caret()
        if at:
            COORD.publish(*at)
        self.look = time.monotonic() + max(0.12, 4 * (time.monotonic() - began))  # a fifth of the time at most

    def new_lines(self, breaks, shows):
        """Are the line breaks there? A web page shows several as one, and Firefox often none at all."""
        return self.silent or shows[:len(shows) - len(bare(shows))].count("\n") >= (min(1, len(breaks)) if self.page else len(breaks))

    def mend(self, breaks, said, was, first=False):
        """Type again what the application lost of these line breaks and letters. False if it has its own way of writing: better not to insist.
        Enter is pressed again only where it is sure that it makes a new line."""
        last = None
        for turn in range(8):
            shows = shown(said, was, more=not turn)
            if shows is None:
                return True
            text, there = bare(shows), self.new_lines(breaks, shows)
            right = fits(shows, said, more=not turn)
            if right and (there or not self.lines):
                self.proved, self.joined = True, self.joined or not there
                self.lines = self.lines or bool(breaks) and there and not self.silent
                return True
            if shows == last and self.pause >= 0.1 or not (shows or turn or self.proved):  # a field may show nothing on purpose
                return False
            if not (turn or right or lost(text, said, first)):
                return True
            print(f"[bolokoni] {len(breaks + said)} letters came as {len(shows)}: the application had lost some", file=sys.stderr, flush=True)
            self.hurt, self.pause = True, max(2 * self.pause, 0.1 if shows == last else 0.03)
            last = shows
            if text and not there and self.lines:  # all of it again, from the line break
                gone, sure, rest = shows, "", breaks + said
            else:
                n = len(os.path.commonprefix((flat(text), flat(said))))
                gone, sure, rest = text[n:], said[:n], said[n:]
            for _ in gone:
                self.send("\b")
            if not gone:  # nothing to erase: is the end lost, or only late? One letter will tell
                self.send(rest[0])
                sure, rest = sure + rest[0], rest[1:]
            got = shown(sure, was, patience=3)
            if got is None or fits(got, sure):
                for c in rest:
                    self.send(c)
            elif got == shows:  # it takes no more letters, or does not erase
                return False
        return False

    def trouble(self, text):
        """Did the field get what was typed? A word for the assistant if not. The last line tells, unless letters were lost before."""
        last = re.split("[\n\t]", text)[-1]  # a tab may lead to another field, or cell
        want = text if self.hurt and not self.parts and "\t" not in text else last[-60:]
        if self.held is None or not want:
            return ""
        began, held = time.monotonic(), plain(self.held)
        while True:
            now = field_text(len(want) + 400)
            if now is None:
                return ""
            now = plain(now)
            since = now.rpartition(held[-40:])[2] if held else now  # what a console shows more than before
            if plain(want) in (since if self.console and plain(want) in held else now):
                return " Check it: some line breaks are missing." if self.joined and (self.lines or not self.page) else ""
            late = time.monotonic() - began  # the application may be a little late, and a console that opens much more
            if self.console and late > 0.5 and not in_part(since, plain(last)):
                self.hidden = True  # it asks for a password; or it is busy, and takes the keys later, in their order
                return ""
            if late > (3 if self.console else 0.5):
                break
            nap(0.06)
        wrong = next((x for x in want.split("\n") if plain(x) not in now), want)
        return f" Check it: the field does not show {wrong[-60:]!r}."


def flat(s):
    return s.replace("\u00a0", " ").replace("\u202f", " ").replace("\u2019", "'").replace("\u2018", "'")


def plain(s):
    """In one line, with single spaces."""
    return " ".join(flat(s or "").replace("\n", "").split())


def in_part(shows, said):
    """Is there at least a part of what was typed in what a console shows since? For a password it shows nothing, or stars."""
    return any(said[i:i + 3] in shows for i in range(max(1, len(said) - 2))) or bool(shows.strip()) and lost(shows.strip(), said, False)


def before(most=120):
    """What is before the insertion point, or None if the field does not tell."""
    try:
        return w.UI.before_caret(most)
    except OSError:
        return None


def alike(got, want):
    return len(got) == len(want) and all(a in (b, b.upper()) for a, b in zip(flat(got), flat(want)))  # a capital at the beginning of a sentence is fine


def bare(got):
    """Without the line breaks, or the tab, that came before these letters."""
    return got.lstrip("\n\t")


def fits(got, said, more=False):
    """more: the field may have completed what is typed."""
    return alike(bare(got)[:len(said)] if more else bare(got), said)


def shown(said, was, more=False, patience=0.0):
    """What the field shows after `was`, as soon as it is `said`, or else in the end. None if it does not tell.
    patience: how long to wait; otherwise until nothing moves any more."""
    last, calm, limit = None, 0.0, time.monotonic() + (patience or 4)
    while True:
        now = before(len(was) + 80)
        at = -1 if now is None else now.find(was)
        if at < 0:  # it does not tell any more, or what was there before has changed too
            return None
        got = now[at + len(was):]
        if fits(got, said, more):
            return got
        if got != last:  # letters that miss at the end may only be late
            last, calm = got, time.monotonic() + (0.3 if not fits(got, said[:len(bare(got))]) else 1.2 if got else 2.5)
        if time.monotonic() > (limit if patience else min(limit, calm)):
            return got
        nap(0.012)


def lost(shows, said, first):
    """Is it what was typed, less some letters or with the wrong Shift? Otherwise the application writes in its own way. first: at the beginning of a line."""
    rest, missing = iter(said), []

    def comes(a):
        for b in rest:
            if flat(a) == flat(b) or w.same_key(a, b):
                return True
            missing.append(b)
        return False
    if not all(comes(a) for a in shows):
        return False
    missing = "".join([*missing, *rest])
    left = missing.rstrip("*_`~")  # bold letters, code
    return not missing or bool(left) and not (first and MARKS.fullmatch(left))


def in_a_field():
    """Refuse to type where letters are lost, and where a space or Enter would press something."""
    there, end = None, time.monotonic() + 3
    for attempt in range(3):
        if not w.digested():  # it may not have dealt with the last click yet, and cannot tell what has the keyboard
            raise RuntimeError(f"nothing was typed: {line(w.window(w.foreground()))} does not answer. Wait a little, then look at the screen")
        try:
            there = w.UI.not_a_field()
            break
        except OSError:  # it does not tell, or not yet
            if time.monotonic() > end:
                break
            nap(0.1)
    if there:
        raise RuntimeError(f"nothing was typed: the keyboard is on {there}, not in a text field. Click the field first; if it is hidden, close what covers it. "
                           "To press keys there on purpose, use key")


def field_text(most=400):
    """What the field in use holds before the insertion point, or None if it does not tell."""
    try:
        return w.UI.field_text(most)
    except OSError:
        return None


# -------------------------------------------------------------- windows ----
def is_self(win):
    """The assistant's own window: acting there could answer its questions in place of the user."""
    return bool(win) and win["exe"].lower() == "claude.exe" and not os.environ.get("BOLOKONI_ALLOW_SELF")


def line(win):
    return "unknown" if not win else f"{win['app']} - {win['title']}" if win["title"] else win["app"]


def forward(win):
    """Put a window in front, or say what stays there."""
    if not w.bring_forward(win["hwnd"]):
        front = w.window(w.foreground())
        raise RuntimeError(f"Windows did not let {line(win)} come forward" + (f": {line(front)} stays in front. Look at it first" if front else ""))


def note():
    global _target
    win = w.window(w.foreground())
    if win and win["title"] and not is_self(win):
        _target = win["hwnd"]
    return f" Active window: {line(win)}."


def anything():
    """What was just done may bring another window in front, a little later: that will be no surprise."""
    global _target
    _target = None


def same_window():
    """Type nothing in a window that came in front by itself since the assistant last looked: it may be a console."""
    front, used = w.window(w.foreground()), w.window(_target) if _target and w.exists(_target) else None
    if front and used and front["exe"].lower() != used["exe"].lower() and w.root_owner(front["hwnd"]) != w.root_owner(_target):
        raise RuntimeError(f"{line(front)} has come in front of {line(used)}: nothing was typed. Look at the screen, or bring the right window forward (window, action focus)")


def guard_self(at=None):
    """Never act in the assistant's own window: go back to the window in use, or refuse. Nor where Windows would drop our input."""
    hwnd = w.window_at(*at) if at else w.foreground()
    if is_self(w.window(hwnd)):
        if at:
            raise RuntimeError("this place is in the window of the assistant itself. Bring another window forward first (window, action focus)")
        if not (_target and w.exists(_target) and w.bring_forward(_target)):
            raise RuntimeError("the window in front is the assistant's own. Bring another one forward first (window, action focus)")
        hwnd = _target
    reachable(hwnd)


def reachable(hwnd):
    if w.out_of_reach(hwnd):
        raise RuntimeError(f"{line(w.window(hwnd))} was started as administrator, and Bolokoni was not: Windows does not let it act there. "
                           "Ask the user to do this step, or to start the assistant as administrator")


def find_windows(want):
    rows, q = w.windows(), norm(want)
    exact = [r for r in rows if q in (norm(r["app"]), norm(r["title"]), norm(line(r)))]
    part = [r for r in rows if q in norm(r["app"]) or q in norm(r["title"])]
    return exact or part or [r for r in rows if q.replace(" ", "") in (r["exe"].lower(), r["exe"].lower().removesuffix(".exe"))]


def t_list_windows(args):
    note()
    front = w.root_owner(w.foreground())
    return "\n".join(("* " if w.root_owner(r["hwnd"]) == front else "  ") + line(r) + (" (minimized)" if r["min"] else "") for r in w.windows()) or "No window is open."


WINDOW_ACTIONS = ("focus", "close", "minimize", "maximize", "restore", "left", "right")


def t_window(args):
    act, want = norm(args.get("action") or "focus"), args.get("window") or args.get("app") or args.get("name") or ""
    if act not in WINDOW_ACTIONS:
        raise ValueError("action must be " + ", ".join(WINDOW_ACTIONS))
    if not norm(want):
        raise ValueError("give the window title or application name in 'window' (see list_windows)")
    hits = find_windows(want)
    if not hits:
        raise ValueError(f"no window matches {want!r}. Open windows: " + "; ".join(map(line, w.windows())))
    if act == "close" and len(hits) > 1:
        raise ValueError("several windows match, give the exact title: " + "; ".join(map(line, hits)))
    if act == "restore":
        hits.sort(key=lambda r: not r["min"])
    win = hits[0]
    if act != "focus" and is_self(win):
        raise ValueError("the window of the assistant itself cannot be changed with this tool")
    if act == "close":
        if w.close(win["hwnd"]):
            return "Closed." + note()
        w.bring_forward(win["hwnd"])
        return "Asked to close, but the window is still there: it may be asking for confirmation. Look before going on." + note()
    if act == "minimize":
        w.show(win["hwnd"], act)
        nap(0.3)
        return "Done." + note()
    if act != "focus":
        w.show(win["hwnd"], act)
    forward(win)
    nap(0.15)
    return "Done." + note() + (names_hint() if act == "focus" else "")


def t_frontmost_app(args):
    note()
    return line(w.window(w.foreground()))


def t_list_apps(args):
    return "\n".join(sorted({r["app"] for r in w.windows()})) or "No application has a window."


def t_open_application(args):
    name = str(args.get("name") or "").strip()
    if not name:
        raise ValueError("give the application name in 'name'")
    before = {r["hwnd"] for r in w.windows()}
    if any(c in name for c in "\\/:") and not (os.path.isfile(name) and name.lower().endswith((".exe", ".lnk", ".msc"))):
        raise ValueError("give the name of an application, as in the Start menu, or the path of a program. For a web address use open_url")
    q, apps = norm(name), w.applications()
    hits = [a for a in apps if norm(a[0]) == q] or [a for a in apps if norm(a[0]).startswith(q)] or [a for a in apps if q in norm(a[0])]
    if len({norm(a[0]) for a in hits}) > 1:
        raise ValueError("several applications match, be more precise: " + "; ".join(a[0] for a in hits[:12]))
    title, target = hits[0] if hits else (name, name)
    if not hits:  # not in the Start menu: a window already open, or a program by its file name
        open_now = find_windows(name)
        if open_now and w.bring_forward(open_now[0]["hwnd"]):
            return f"{line(open_now[0])} was open: it is in front now." + note() + names_hint()
    w.put_start_away()
    if not w.launch(target):
        raise ValueError(f"no application matches {name!r}")
    end, came = time.monotonic() + max(1.0, min(float(args.get("wait") or 15), 60.0)), None
    while time.monotonic() < end:
        nap(0.15)
        fresh = [r for r in w.windows() if r["hwnd"] not in before and not is_self(r)]
        solid = [r for r in fresh if time.monotonic() > end - 7 or not w.is_splash(r["hwnd"])]
        if solid:
            came = came or time.monotonic()
            if w.foreground() in [r["hwnd"] for r in solid] or time.monotonic() - came > 0.8 and w.bring_forward(solid[0]["hwnd"]):
                nap(0.3)
                if w.root_owner(w.foreground()) in before:  # the window that was in front came back
                    w.bring_forward(solid[0]["hwnd"])
                    nap(0.2)
                return f"Launched {title}." + note() + names_hint()
        elif not fresh and time.monotonic() > end - 9:  # an application with a single window shows it again
            mine = [r for r in find_windows(title) or find_windows(name) if not is_self(r)]
            if mine and w.bring_forward(mine[0]["hwnd"]):
                return f"{line(mine[0])} was open: it is in front now." + note() + names_hint()
    return f"Launched {title}, but " + (f"{line(fresh[0])} did not come in front." if came and fresh else "no window was seen yet. Use wait_for or screenshot.") + note()


def t_open_url(args):
    url = args["url"].strip()
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("only http and https addresses")
    if not w.launch(url):
        raise RuntimeError("no browser opened this address")
    nap(1.0)
    said = f"Opened {url}." + note()
    anything()
    return said


# ------------------------------------------------------------- elements ----
WEAK = frozenset({"text", "group", "image", "panel", "list", "table", "tree", "window", "title bar", "tool bar", "menu bar", "menu", "status bar",
                  "header", "tabs", "element", "document"})


def scope(app):
    """(window, handles to look in, name of the place). Menus and lists that are open come first."""
    want = norm(app)
    if want in ("desktop", "taskbar", "dock", "bureau", "barre des taches"):
        return None, w.shell_windows(), "the desktop"
    if want:
        hits = find_windows(app)
        if not hits:
            raise ValueError(f"no window matches {app!r}. Open windows: " + "; ".join(map(line, w.windows())))
        win = hits[0]
    else:
        win = w.window(w.foreground())
        if is_self(win):
            win = w.window(_target) if _target and w.exists(_target) else None
        if not win:
            raise RuntimeError("no application window is in front. Give 'app' (see list_windows), or app='desktop' for the taskbar")
    return win, places(win["hwnd"]), win["app"]


def places(hwnd):
    """Where to look for the elements of a window: its open menus and lists, then the question it asks, or itself."""
    hwnd = w.in_use(hwnd)
    return w.popups(hwnd) + [hwnd]


def elements(handles):
    out = []
    for h in handles:
        out += w.UI.elements(h)
    return out


def labels(found):
    """One line for each thing, without the texts that only repeat the name of a button."""
    known, lines = {norm(e.name) for e in found if e.role not in WEAK}, []
    for e in found:
        if e.role in WEAK:
            if norm(e.name) in known:
                continue
            known.add(norm(e.name))
        s = e.describe() + (" (out of view)" if e.away else "")
        if s not in lines:
            lines.append(s)
    return lines


_described = set()  # windows that have told at least once what they hold


def t_find_elements(args):
    def look():
        return [e for _r, e in match_elements(elements(hwnds), args.get("name") or "", args.get("role") or "")]
    hwnds = scope(args.get("app") or "")[1]
    found, end = look(), time.monotonic() + 1.5
    if not (args.get("name") or args.get("role") or hwnds[-1] in _described):
        while len(found) < 8 and time.monotonic() < end:  # one that has just opened may only know its title bar
            nap(0.15)
            found = look()
        _described.add(hwnds[-1])
    if not args.get("app"):
        note()
    seen = [e for e in found if not e.away]
    lines = labels(seen or found if args.get("name") else seen)
    if not lines:
        reachable(w.root_owner(scope(args.get("app") or "")[1][-1]))
        return "No matching element. The application may not describe its interface: use screenshot instead."
    return "\n".join(lines[:100]) + (f"\n... {len(lines) - 100} more, narrow with name or role" if len(lines) > 100 else "")


def names_hint():
    """What can be clicked by name in the window in front, to save a look at the screen."""
    try:
        win = w.window(w.foreground())
        if not win or is_self(win):
            return ""
        names = [e.name for e in w.UI.elements(w.in_use(win["hwnd"])) if e.role not in WEAK and e.enabled and not e.away and len(e.name) < 40 and e.name != "unnamed field"]
    except (OSError, RuntimeError, ValueError):
        return ""
    names = list(dict.fromkeys(names))
    return "\nclick_element can click these by name: " + " | ".join(names[:40]) + (" | ..." if len(names) > 40 else "") if names else ""


def pick(found, name, items=(), nth=None):
    """The one element meant by a name, among [(rank, element)]. items: all that was read."""
    best = found[0][0]
    hits = [e for r, e in found if r == best]
    hits = [e for e in hits if e.role not in WEAK] or hits
    hits = [e for e in hits if not e.away] or hits
    return the_one(hits, name, items, nth, lambda e: e.box and (e.box[0], e.box[1], e.box[0] + e.box[2], e.box[1] + e.box[3]))


def reveal(e):
    """Bring an element into view: its application does it, or else the wheel, turned over what holds it."""
    w.UI.scroll_to(e)
    nap(0.25)
    e.box = w.UI.place(e.node) or e.box
    hold = w.UI.holder(e)
    if not hold:
        return
    x, y, wide, high = hold
    sw, sh = w.screen_size()
    left, top, right, bottom = max(0, x), max(0, y), min(sw, x + wide), min(sh, y + high)
    if right - left < 8 or bottom - top < 8:
        return
    glide((left + right) // 2, (top + bottom) // 2)
    stuck, last = 0, None
    room = lambda shown, size: (shown - size) / 2 if shown > size else shown / 4
    for _ in range(100):
        box = w.UI.place(e.node)
        if not box:
            return
        dx, dy = box[0] + box[2] / 2 - (left + right) / 2, box[1] + box[3] / 2 - (top + bottom) / 2
        down = abs(dy) > room(bottom - top, box[3])
        stuck, last = stuck + 1 if box == last else 0, box
        if stuck > 3 or not down and abs(dx) <= room(right - left, box[2]):
            return
        far = dy if down else dx
        for _ in range(max(1, min(6, int(abs(far) / 150)))):  # large steps first
            w.wheel((-120 if far > 0 else 120) * (1 if down else -1), not down)
        nap(0.08)


def aim(e, handles):
    """A point of e that really is e: not hidden by a window, a bar or a neighbour."""
    if e.away:
        reveal(e)
    for attempt in range(6):  # a window sliding in, or a menu opening, is over in a second
        points = w.UI.points(e)
        if not points:
            raise RuntimeError(f"{e.describe()} is out of view: scroll to it first")
        cover = None
        for x, y in points:
            under = w.window_at(x, y)
            if under not in handles and w.root_owner(under) not in [w.root_owner(h) for h in handles]:
                cover = line(w.window(under))
                continue
            if w.UI.is_at(e, x, y):
                return x, y
        nap(0.2)
    if cover:
        raise RuntimeError(f"{cover} covers {e.describe()}: move or close it, or take a screenshot")
    return points[0]  # the application does not say what is where


def go_to(e, handles):
    """Take the pointer to e. What slides in, like a list that opens, moves while it is on its way: then follow it."""
    for attempt in range(8):
        at = aim(e, handles)
        aimed = e.box
        glide(*at)
        nap(0.04)
        now = w.UI.place(e.node)
        if not now or now == aimed:
            break
    return at


def t_click_element(args):
    name = args.get("name") or args.get("selector") or ""
    if not norm(name):
        raise ValueError('give the visible name, for example {"name": "Downloads"}')
    role, double = args.get("role") or "", bool(args.get("double"))
    win, handles, where = scope(args.get("app") or "")
    if is_self(win):
        raise ValueError("the application that runs the assistant cannot be operated with this tool")
    before = w.foreground()
    if win:
        forward(win)
        reachable(win["hwnd"])
        handles = places(win["hwnd"])
    items = elements(handles)
    found = match_elements(items, name, role)
    path = [p.strip() for p in name.split(">") if p.strip()]
    if len(path) > 1 and (not found or found[0][0] > 0):
        return choose(path, win, where)
    if not found:
        raise ValueError(f"no element named {name!r} in {where}. Use find_elements to see the names, or screenshot. "
                         "An item of a closed menu is chosen with its path: \"File > Save As...\"")
    e = pick(found, name, items, args.get("nth"))
    if not e.enabled:
        raise RuntimeError(f"{e.describe()} is greyed out: it cannot be clicked now")
    click_at(*go_to(e, handles), clicks=2 if double else 1)
    nap(0.35)
    more = "" if double or e.role not in ("list item", "tree item", "table row") or w.foreground() != before else \
        " A single click may only select it: use double=true to open it."
    said = f"Clicked {e.describe()} in {where}." + note() + more + (names_hint() if w.foreground() != before else "")
    if not win or double and win["exe"].lower() == "explorer.exe":  # the taskbar, the desktop, or a file that opens in its application
        anything()
    return said


def choose(path, win, where):
    """An item of a menu by its path, opening each menu on the way."""
    done = []
    for n, name in enumerate(path):
        end = time.monotonic() + 2.5
        while True:
            handles = places(win["hwnd"]) if win else w.shell_windows()
            for some in ([handles[:-1], handles] if n and len(handles) > 1 else [handles]):  # .NET describes what a menu holds with the window
                found = [(r, e) for r, e in match_elements(elements(some), name.rstrip(". \u2026")) if r < 2 and not e.away]
                found = [(r, e) for r, e in found if "menu item" in e.role] or found
                if found:
                    break
            if found:
                break
            if time.monotonic() > end:
                if done:
                    press((), 0x1B)
                raise ValueError(f"no {name!r} in " + (" > ".join(done) if done else where) + ". Use find_elements once the menu is open")
            nap(0.1)
        e = pick(found, name)
        if not e.enabled:
            for _ in done:
                press((), 0x1B)
            raise RuntimeError(f"{' > '.join(done + [e.name])} is greyed out")
        click_at(*go_to(e, handles))
        done.append(e.name)
        nap(0.25)
    nap(0.2)
    return f"Chose {' > '.join(done)} in {where}." + note()


def t_wait_for(args):
    name, win = args.get("name") or "", args.get("window") or ""
    if not norm(name) and not norm(win):
        raise ValueError("give 'name' (an element) or 'window' (a window title or application)")
    gone, limit, start = bool(args.get("gone")), max(1.0, min(60.0, float(args.get("timeout", 15)))), time.monotonic()
    while True:
        if win:
            hits = [line(r) for r in find_windows(win)]
        else:
            try:
                hits = [e.describe() for _r, e in match_elements(elements(scope(args.get("app") or "")[1]), name, args.get("role") or "") if not e.away]
            except (RuntimeError, ValueError, OSError):
                hits = []
        took = time.monotonic() - start
        if bool(hits) != gone:
            return f"{'Gone' if gone else 'Found: ' + '; '.join(dict.fromkeys(hits[:5]))} after {took:.1f} s." + note()
        if took > limit:
            raise RuntimeError(f"still {'there' if gone else 'not there'} after {limit:g} s: {win or name}")
        nap(0.2)


# ---------------------------------------------------------------- other ----
def t_wait(args):
    nap(max(0.0, min(float(args.get("seconds", 1)), 10.0)))
    return "Done."


def t_clipboard_read(args):
    return w.clipboard_get()


def t_clipboard_write(args):
    w.clipboard_set(args["text"])
    return "Clipboard set."


def t_status(args):
    sw, sh = w.screen_size()
    return json.dumps({"platform": "win32", "accessibility": True, "screen_recording": True, "screen_locked": w.locked(),
                       "administrator": w.elevated(), "screen": [sw, sh], "scale": w.display_scale(), "version": SERVER_VERSION})


def t_batch(args):
    out, done, actions = [], 0, args.get("actions") or []
    if not isinstance(actions, list) or not actions:
        raise ValueError("'actions' is a list of steps, for example [{\"action\": \"key\", \"keys\": \"ctrl+s\"}]")
    if len(actions) > 50:
        raise ValueError("at most 50 actions per batch")
    for i, step in enumerate(actions):
        name, step = batch_step(step)
        if name not in TOOLS or name in ("batch", "run_sequence"):
            out.append({"type": "text", "text": f"step {i + 1}: unknown action {name!r}; stopped"})
            break
        try:
            res = _call(name, step)
        except Exception as e:  # noqa: BLE001: said to the assistant, which decides
            out.append({"type": "text", "text": f"step {i + 1} ({name}) failed: {e}; stopped"})
            break
        done += 1
        out += [{**c, "text": f"{i + 1}. {c['text']}"} if c["type"] == "text" else c for c in res]
        nap(float(args.get("pause", 0.05)))
    if args.get("screenshot", True) and done == len(actions):
        nap(float(args.get("settle", SETTLE)))
        out += t_screenshot({})
    return out


def t_run_sequence(args):
    sequence = args.get("sequence")
    if not isinstance(sequence, list) or not sequence:
        raise ValueError("'sequence' must be a non-empty list of steps")
    if len(sequence) > 50:
        raise ValueError("50 steps at most.")
    eng = SequenceEngine(_call)
    out = []
    for r in eng.run(sequence):
        state = "[skipped]" if r.skipped else "[ok]" if r.ok else "[fail]"
        out.append({"type": "text", "text": f"{r.index}. {state} {r.action}" + (f": {r.error}" if not r.ok and not r.skipped else "")})
    return out + [{"type": "text", "text": eng.summary()}]


# ---------------------------------------------------------------- tools ----
_S, N, I, B = {"type": "string"}, {"type": "number"}, {"type": "integer"}, {"type": "boolean"}
XY = {"x": N, "y": N}
MODS = {"type": "array", "items": {"type": "string", "enum": ["ctrl", "shift", "alt", "win"]}}
AFTER = {"screenshot_after": {"type": "boolean", "description": "Return a fresh screenshot after the action"},
         "settle": {"type": "number", "description": f"Seconds to wait before that screenshot, default {SETTLE}"}}
IMAGE = {"max_width": {"type": "integer", "description": f"Max width, default {MAX_WIDTH}"},
         "quality": {"type": "number", "description": f"JPEG quality 0-1, default {JPEG_QUALITY}"}}

# (function, description, properties, required, read_only, screenshot_after)
TOOLS = {
    "screenshot": (t_screenshot, "Capture the main screen (JPEG). Later x/y coordinates refer to its pixels. The cursor is drawn as a red dot. "
                                 "Set highlight=true to draw red boxes around the clickable elements of the window in front.",
                   {**IMAGE, "highlight": B}, [], False, False),
    "inspect": (t_inspect, "Screenshot plus the list of the elements of the window in front, in a single call.", IMAGE, [], True, False),
    "zoom": (t_zoom, "Enlarged view of a region [x0,y0,x1,y1] of the last screenshot, to read small text, or to aim exactly at something "
                     "without a name: click it then with in_zoom=true.",
             {"region": {"type": "array", "items": N, "minItems": 4, "maxItems": 4}}, ["region"], False, False),
    "click": (t_click, "Click at (x,y) screenshot pixels.",
              {**XY, "button": {"type": "string", "enum": ["left", "right", "middle"]}, "clicks": {"type": "integer", "enum": [1, 2, 3]}, "modifiers": MODS},
              ["x", "y"], False, True),
    "move_mouse": (t_move, "Move the pointer to (x,y) screenshot pixels (hover).", XY, ["x", "y"], False, True),
    "drag": (t_drag, "Drag from one point to another (screenshot pixels).",
             {"from_x": N, "from_y": N, "to_x": N, "to_y": N, "button": {"type": "string", "enum": ["left", "right", "middle"]}, "modifiers": MODS, "duration": N},
             ["from_x", "from_y", "to_x", "to_y"], False, True),
    "scroll": (t_scroll, "Scroll, optionally after moving the pointer to (x,y).",
               {**XY, "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "amount": {"type": "integer", "description": "Notches of the wheel, default 3"}}, ["direction"], False, True),
    "type_text": (t_type, "Type text into the focused field (any Unicode; \\n presses Enter, \\t Tab).",
                  {"text": _S, "char_delay": N}, ["text"], False, True),
    "key": (t_key, "Press a key or combo: 'return', 'esc', 'tab', 'ctrl+c', 'ctrl+shift+t', 'win+r', 'f5', 'up'... Letters follow the keyboard layout in use.",
            {"keys": _S, "repeat": I}, ["keys"], False, True),
    "hotkey": (t_hotkey, "Press a named hotkey or a custom combo. Known names: " + ", ".join(sorted(HOTKEYS)) + ".",
               {"name": _S, "keys": _S, "repeat": I}, [], False, True),
    "cursor_position": (t_cursor_position, "Current pointer position in screenshot pixels.", {}, [], True, False),
    "open_application": (t_open_application, "Open an application by the name it has in the Start menu, or a program such as 'notepad'.",
                         {"name": _S, "wait": N}, ["name"], False, True),
    "open_url": (t_open_url, "Open an http(s) address in the default browser.", {"url": _S}, ["url"], False, True),
    "find_elements": (t_find_elements, "List the buttons, fields, menus and texts of the window in front, as text. Filter by name or role. "
                                       "app: another application, or 'desktop' for the taskbar and the icons. Faster than a screenshot.",
                      {"name": _S, "role": _S, "app": _S}, [], True, False),
    "click_element": (t_click_element, "Click a button, menu, link, file or field by its visible name, e.g. {\"name\": \"Downloads\"}. First choice for every "
                                       "click: it finds the exact position itself. An item of a closed menu is chosen by its path: \"File > Save As...\". "
                                       "Names are in the language of the interface. double=true opens files. "
                                       "nth: which one, if several have this name (1 is the first).",
                      {"name": _S, "role": _S, "app": _S, "double": B, "nth": {"type": "integer"}}, ["name"], False, True),
    "wait_for": (t_wait_for, "Wait until an element (name) or a window (window) appears, or disappears with gone=true. timeout in seconds, 60 at most.",
                 {"name": _S, "window": _S, "role": _S, "app": _S, "gone": B, "timeout": N}, [], True, True),
    "list_windows": (t_list_windows, "List open windows; * marks the one in use.", {}, [], True, False),
    "window": (t_window, "Act on an open window, given by its title or application name: focus, close, minimize, maximize, left or right "
                         "(half of the screen), restore.",
               {"window": _S, "action": {"type": "string", "enum": list(WINDOW_ACTIONS)}}, ["window"], False, True),
    "frontmost_app": (t_frontmost_app, "Application and title of the window in front.", {}, [], True, False),
    "list_apps": (t_list_apps, "Names of the applications that have a window.", {}, [], True, False),
    "wait": (t_wait, "Wait up to 10 seconds.", {"seconds": N}, [], True, True),
    "clipboard_read": (t_clipboard_read, "Read the clipboard text.", {}, [], True, False),
    "clipboard_write": (t_clipboard_write, "Set the clipboard text.", {"text": _S}, ["text"], False, False),
    "check_permissions": (t_status, "Same as status: Windows asks for no permission.", {}, [], True, False),
    "status": (t_status, "Session state: platform, screen size and scale, locked or not, server version.", {}, [], True, False),
    "batch": (t_batch, "Run several actions in ONE call, then return a screenshot (default). Each item is {\"action\": <tool name>, ...its arguments}, e.g. "
                       "[{\"action\":\"click_element\",\"name\":\"Search\"},{\"action\":\"type_text\",\"text\":\"hi\\n\"}]. For a tool that has an argument named action, write "
                       "{\"tool\":\"window\",\"arguments\":{\"action\":\"close\",...}}. Stops at the first failing step. "
                       "Much faster than one call per step: prefer it whenever you can predict the next steps.",
              {"actions": {"type": "array", "items": {"type": "object"}}, "screenshot": B, "settle": N, "pause": N}, ["actions"], False, True),
    "run_sequence": (t_run_sequence, "Execute a sequence of desktop actions with intelligence between steps: wait for elements before acting, skip missing ones, "
                                     "repeat, pause, and screenshot after each step. Each step is {\"action\": <tool>, \"args\": {...}, \"wait_for\": {...}, "
                                     "\"if_element\": {...}, \"repeat\": N, \"pause\": sec, \"screenshot_after\": bool, \"on_error\": \"stop\"|\"continue\"}.",
                     {"sequence": {"type": "array", "items": {"type": "object"}}}, ["sequence"], False, True),
}


def _tool_schema(name):
    _f, desc, props, required, read_only, after = TOOLS[name]
    props = {**props, **(ZOOM.PROP if name in ZOOM.TOOLS else {}), **(AFTER if after else {})}
    return {"name": name, "description": desc, "inputSchema": {"type": "object", "properties": props, "required": required},
            "annotations": {"readOnlyHint": read_only, "destructiveHint": not read_only}}


def _call(name, args):
    f, _d, _p, required, _ro, after = TOOLS[name]
    missing = [r for r in required if args.get(r) is None]
    if missing:
        raise ValueError("missing: " + ", ".join(missing))
    if name not in FREE and w.locked():
        raise RuntimeError("the session is locked, or Windows is asking for a permission: only the user can answer")
    res = f(ZOOM.plain(name, args))
    content = res if isinstance(res, list) else [{"type": "text", "text": str(res)}]
    if after and args.get("screenshot_after"):
        nap(float(args.get("settle", SETTLE)))
        content = content + t_screenshot({})
    return content


FREE = frozenset({"status", "check_permissions", "wait", "clipboard_read", "list_apps"})  # they work on a locked screen


# --------------------------------------------------------------- agents ----
def _save_view():
    return dict(_scale), _target, ZOOM.view


def _restore_view(view):
    global _target
    _scale.update(view[0])
    _target, ZOOM.view = view[1:]


def _locate(name, args):
    """Where a call is about to act, in screen pixels; the pointer if name is None."""
    if name is None:
        return w.cursor()
    if name in ("click", "move_mouse", "scroll") and args.get("x") is not None and args.get("y") is not None:
        return on_screen(args["x"], args["y"])
    if name == "drag":
        return on_screen(args["from_x"], args["from_y"])
    return None


COORD = Coordinator(_save_view, _restore_view, _locate, w.let_go, follows=True)


# ------------------------------------------------------------- JSON-RPC ----
def _write(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def _handle(req):
    method, params = req.get("method"), req.get("params") or {}
    if method == "initialize":
        COORD.hello(params)
        return {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "bolokoni", "version": SERVER_VERSION},
                "instructions": "Control this Windows computer. To click, use click_element with the visible name; to manage windows, use window. Only for "
                                "things without a name, take a screenshot and act with its pixel coordinates. find_elements is faster than a screenshot. "
                                "Each call costs the user several seconds of waiting, whatever it does: plan ahead and send all the steps you can predict in one batch." + AGENT_INSTRUCTIONS + i18n.instructions()}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": with_agent_tools([_tool_schema(n) for n in TOOLS])}
    if method == "tools/call":
        name = params.get("name")
        if name not in TOOLS and name not in AGENT_TOOLS:
            return {"content": [{"type": "text", "text": f"Error: unknown tool {name}"}], "isError": True}
        try:
            return {"content": COORD.call(name, params.get("arguments") or {}, lambda a: _call(name, a)), "isError": False}
        except Exception as e:  # noqa: BLE001: every failure is an answer for the assistant
            return {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True}
    raise NotImplementedError(method)


def main():
    w.real_pixels()
    w.short_sleeps()
    if sys.getwindowsversion().build < 19041 and not os.environ.get("BOLOKONI_OVERLAY_RECORD"):
        os.environ["BOLOKONI_OVERLAY"] = "off"  # before version 2004, Windows 10 cannot leave the drawings out of images
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8", newline="\n")
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except ValueError:
            continue
        rid = req.get("id")
        try:
            res = {"result": _handle(req)}
        except NotImplementedError as e:
            res = {"error": {"code": -32601, "message": f"Method not found: {e}"}}
        except Exception as e:  # noqa: BLE001
            res = {"error": {"code": -32603, "message": str(e)}}
        if rid is not None:
            _write({"jsonrpc": "2.0", "id": rid, **res})


if __name__ == "__main__":
    main()

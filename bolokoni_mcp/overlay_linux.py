"""Linux: the green border and the named cursors of overlay.py, for GNOME and KDE Plasma.

Wayland lets no ordinary window stay above the others or choose its place, so these are small
X11 windows without a frame, which both desktops keep on top. They let the mouse through and
never take the focus. KDE leaves them out of images; GNOME cannot, so there the server asks
for a clear screen before it takes one (see clear_screen). A mark of a few pixels in the corner
of the screen goes last and comes back first: an image without it shows nothing of ours. A busy
desktop may need half a second to get there.

Each window holds one picture, which is never drawn again: it is moved, faded, or replaced by
another window. GNOME 43 with Xwayland 22 gives the clicks to an X11 window that lets the mouse
through as soon as it is drawn again, and the application below would lose them.
"""
from __future__ import annotations

import glob
import math
import os
import time

from .agents import border_on, file_lock
from .i18n import language, say
from .overlay import ARROW, BREATH, GREEN, PALETTE, follow, pill, read_agents, read_screen

HIDE = "overlay.hide"
MARK = 35, 199, 92   # color of the mark: the green of the border, or nearly
CLASS = "bolokoni-overlay"  # of the windows, for the desktop
FILMED = bool(os.environ.get("BOLOKONI_OVERLAY_RECORD"))  # the user films the screen and wants to see them
HIDE_FOR = 1.5       # drawn again after this long, if the server that asked for an image does not say it has it
TICK = 16            # milliseconds
DEPTH = 34           # of the glow along the edges
COMES = 12           # ticks before a new window is at its place
AGAIN = 4, 24, 70    # when GNOME is told again that it lets the mouse through
FONT = "Sans"


def touch(path):
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(repr(time.time()))


def age(path):
    try:
        return time.time() - os.stat(path).st_mtime
    except OSError:
        return float("inf")


def clear_screen(folder):
    """Ask for the drawings to be taken off before an image. They are, once the mark is gone from it."""
    try:
        touch(os.path.join(folder, f"{HIDE}.{os.getpid()}"))
    except OSError:
        pass  # an image with our drawings is better than none


def image_taken(folder):
    """After clear_screen: they may come back."""
    try:
        os.unlink(os.path.join(folder, f"{HIDE}.{os.getpid()}"))
    except OSError:
        pass


def kwin_lock():
    """KWin numbers its scripts by how many there are: one program at a time, or two get the same number."""
    return file_lock(os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "bolokoni-kwin.lock"), 8)


def leave_out_of_images(folder):
    """KDE: keep our windows out of images from the moment they open, unless the user films. Returns how to stop."""
    from gi.repository import Gio, GLib
    name, path = CLASS, os.path.join(folder, "overlay.js")
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

        def ask(where, face, what, args=None):
            return bus.call_sync("org.kde.KWin", where, face, what, args, None, Gio.DBusCallFlags.NO_AUTO_START, 3000, None).unpack()
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write("function out(w) { if (String(w.resourceClass) === '%s' && w.excludeFromCapture !== undefined) w.excludeFromCapture = %s; }\n"
                    "workspace.windowAdded.connect(out); workspace.stackingOrder.forEach(out);\n" % (CLASS, "false" if FILMED else "true"))

        def stop():
            try:
                with kwin_lock():
                    ask("/Scripting", "org.kde.kwin.Scripting", "unloadScript", GLib.Variant("(s)", (name,)))
            except (GLib.Error, OSError):
                pass
        stop()  # the one of an overlay that was killed
        with kwin_lock():
            sid = ask("/Scripting", "org.kde.kwin.Scripting", "loadScript", GLib.Variant("(ss)", (path, name)))[0]
            ask(f"/Scripting/Script{sid}", "org.kde.kwin.Script", "run")
            time.sleep(0.15)  # it answers before the script really runs
        return stop
    except (GLib.Error, OSError):  # not KDE
        return lambda: None


def run(folder, at_least):
    os.environ["GDK_BACKEND"] = "x11"
    os.environ["NO_AT_BRIDGE"] = "1"  # not an application that agents could read or click
    os.environ["GTK_USE_PORTAL"] = "0"
    import cairo
    import gi
    for name, version in (("Gtk", "3.0"), ("Gdk", "3.0"), ("PangoCairo", "1.0")):
        gi.require_version(name, version)
    from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo
    GLib.set_prgname(CLASS)
    Gdk.set_program_class(CLASS)
    if not Gtk.init_check()[0]:
        return

    display = Gdk.Display.get_default()
    screen = display.get_default_screen()
    visual = screen.get_rgba_visual()
    if not visual or not screen.is_composited() or not display.supports_input_shapes():
        return  # opaque windows would hide the screen, and others would take the clicks
    area = (display.get_primary_monitor() or display.get_monitor(0)).get_geometry()
    W, H = area.width, area.height
    last = max((display.get_monitor(i).get_geometry() for i in range(display.get_n_monitors())), key=lambda g: (g.x + g.width, g.y + g.height))
    waiting = last.x + last.width - 1, last.y + last.height - 1  # nothing further right
    lang = language()
    nowhere = cairo.Region(cairo.RectangleInt(-9, -9, 1, 1))  # an empty one may be taken for the whole window
    speck = cairo.Region(cairo.RectangleInt(1, 0, 1, 1))
    scrap = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))  # to measure texts
    sheets, leaving, free = set(), [], []
    seen = {"agents": [], "next": 0.0, "alone": None, "shown": 0.0, "breath": 0.0, "hidden": False, "tick": 0}

    class Sheet:
        """A window with one picture. It opens in a corner, with one see-through pixel on the screen,
        and comes a little later: GNOME 43 does not look at the opacity of a window that opens, and
        forgets that it lets the mouse through when it is drawn, which only happens on the screen.
        Windows are used again rather than destroyed, which some versions of PyGObject do not survive."""

        def __init__(self, x, y, w, h, paint, level=1.0):
            self.win, self.at, self.level, self.ready = free.pop() if free else self.window(), (x, y), level, seen["tick"] + COMES
            self.again = [(seen["tick"] + n, region) for wait in AGAIN for n, region in ((wait, speck), (wait + 5, nowhere))]
            self.win.set_opacity(1)
            self.win.move_resize(*waiting, w, h)
            self.win.input_shape_combine_region(nowhere, 0, 0)
            picture = self.win.create_similar_surface(cairo.CONTENT_COLOR_ALPHA, w, h)
            paint(cairo.Context(picture))
            sheets.add(self)
            self.win.show()
            cr = Gdk.cairo_create(self.win)  # one copy, so the window is drawn once
            cr.set_operator(cairo.OPERATOR_SOURCE)
            cr.set_source_surface(picture)
            cr.paint()
            cr.get_target().flush()

        @staticmethod
        def window():
            a, has = Gdk.WindowAttr(), Gdk.WindowAttributesType
            a.window_type, a.wclass, a.visual = Gdk.WindowType.TEMP, Gdk.WindowWindowClass.INPUT_OUTPUT, visual
            a.x = a.y = 0
            a.width = a.height = 1
            a.wmclass_name = a.wmclass_class = CLASS
            win = Gdk.Window.new(None, a, has.X | has.Y | has.VISUAL | has.WMCLASS)
            win.set_title(CLASS)
            return win

        def come(self):
            if self.again and self.again[0][0] <= seen["tick"]:  # it only listens to a change, once per image
                self.win.input_shape_combine_region(self.again.pop(0)[1], 0, 0)
            if self.ready and self.ready <= seen["tick"]:
                self.ready = None
                self.light()
                self.win.move(area.x + self.at[0], area.y + self.at[1])

        def fade(self, level):
            if level != self.level:
                self.level = level
                self.light()

        def light(self):
            if not self.ready:
                self.win.set_opacity(0 if seen["hidden"] else self.level)

        def move(self, x, y):
            if (x, y) != self.at:
                self.at = x, y
                if not self.ready:
                    self.win.move(area.x + x, area.y + y)

        def close(self):
            sheets.discard(self)
            self.win.hide()
            free.append(self.win)

    class Label:
        """One line of text in a rounded box."""

        def __init__(self, s, size, fill, bold=False):
            self.fill, self.layout = fill, PangoCairo.create_layout(scrap)
            font = Pango.FontDescription(FONT + (" Bold" if bold else ""))
            font.set_absolute_size(size * Pango.SCALE)
            self.layout.set_font_description(font)
            self.layout.set_text(s if len(s) <= 90 else s[:89] + "…", -1)
            w, h = self.layout.get_pixel_size()
            self.w, self.h = w + 20, h + 6

        def paint(self, cr, x=0, y=0):
            r, w, h = (self.h - 1) / 2, self.w - 1, self.h - 1
            x, y = x + 0.5, y + 0.5
            cr.new_sub_path()
            cr.arc(x + w - r, y + r, r, -math.pi / 2, math.pi / 2)
            cr.arc(x + r, y + r, r, math.pi / 2, 3 * math.pi / 2)
            cr.close_path()
            cr.set_source_rgba(*self.fill)
            cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, 0.35)
            cr.set_line_width(1)
            cr.stroke()
            cr.move_to(x + 9.5, y + 2.5)
            cr.set_source_rgb(1, 1, 1)
            PangoCairo.update_layout(cr, self.layout)
            PangoCairo.show_layout(cr, self.layout)

    class Piece:
        """A picture that changes: a new window comes over the old one, which leaves a little later."""
        sheet = said = None

        def show(self, said, make):
            """said is what the picture says; nothing removes it. make() gives its new window."""
            if said != self.said:
                if self.sheet:
                    leaving.append((seen["tick"] + COMES + 2, self.sheet))
                self.said, self.sheet = said, make() if said else None

    class Pill(Piece):
        def __init__(self, size, fill, where, bold=False):
            self.look, self.where = (size, fill, bold), where

        def say(self, s, level=1.0):
            def make():
                label = Label(s, *self.look)
                return Sheet(*self.where(label.w, label.h), label.w, label.h, label.paint, level)
            self.show(s, make)
            if self.sheet:
                self.sheet.fade(level)

    class Cursor(Piece):
        def __init__(self, color):
            self.rgb = PALETTE[color % len(PALETTE)]
            self.at = None

        def say(self, a, x, y, quick):
            # it follows a movement closely, and glides to a new place otherwise
            step = 1.0 if quick or self.at is None else 0.25
            px, py = self.at or (x, y)
            px, py = px + (x - px) * step, py + (y - py) * step
            self.at = (x, y) if abs(px - x) + abs(py - y) < 1 else (px, py)
            place = round(self.at[0]) + 1, round(self.at[1]) + 1  # next to the pixel that is clicked, not over it
            name = ("● " if a["control"] else "") + a["name"]
            self.show((name, a["status"]), lambda: self.make(name, a["status"], place))
            self.sheet.move(*place)

        def make(self, name, status, place):
            labels = [(Label(name, 12, (*self.rgb, 1), bold=True), 14, 18)]
            if status:
                labels.append((Label(status, 11, (0.08, 0.08, 0.1, 0.85)), 14, 42))

            def paint(cr):
                cr.translate(1, 1)
                for i, (x, y) in enumerate(ARROW):
                    (cr.line_to if i else cr.move_to)(x, y)
                cr.close_path()
                cr.set_source_rgb(*(min(1, v * 1.25 + 0.1) for v in self.rgb))
                cr.fill_preserve()
                cr.set_source_rgb(1, 1, 1)
                cr.set_line_width(1.5)
                cr.set_line_join(cairo.LINE_JOIN_ROUND)
                cr.stroke()
                for label, x, y in labels:
                    label.paint(cr, x, y)
            return Sheet(*place, 16 + max(l.w for l, _x, _y in labels), 2 + max(y + l.h for l, _x, y in labels), paint)

    def edges():
        """Green glow along the sides of the screen: a solid line, then a fading green."""
        def glow(cr):
            for (x, y, w, h), (x0, y0, x1, y1) in (((0, 0, W, DEPTH), (0, 0, 0, DEPTH)), ((0, H - DEPTH, W, DEPTH), (0, H, 0, H - DEPTH)),
                                                   ((0, 0, DEPTH, H), (0, 0, DEPTH, 0)), ((W - DEPTH, 0, DEPTH, H), (W, 0, W - DEPTH, 0))):
                fade = cairo.LinearGradient(x0, y0, x1, y1)
                for at, alpha in ((0, 0.6), (0.5, 0.18), (1, 0)):
                    fade.add_color_stop_rgba(at, *GREEN, alpha)
                cr.set_source(fade)
                cr.rectangle(x, y, w, h)
                cr.fill()
            cr.set_source_rgb(*GREEN)
            cr.set_line_width(4)
            cr.rectangle(2, 2, W - 4, H - 4)
            cr.stroke()
        return [Sheet(x, y, w, h, lambda cr, x=x, y=y: (cr.translate(-x, -y), glow(cr)), 0.0)
                for x, y, w, h in ((0, 0, W, DEPTH), (0, H - DEPTH, W, DEPTH), (0, DEPTH, DEPTH, H - 2 * DEPTH), (W - DEPTH, DEPTH, DEPTH, H - 2 * DEPTH))]

    def dot(cr):
        cr.set_source_rgb(*(v / 255 for v in MARK))
        for box in ((1, 0, 1, 1), (0, 1, 2, 1)):  # the first pixel shows while the window waits
            cr.rectangle(*box)
        cr.fill()

    def hiding():
        """Make everything invisible while an image is taken. True while it is."""
        asked = any(age(path) < HIDE_FOR for path in glob.iglob(os.path.join(folder, HIDE + ".*")))
        if asked != seen["hidden"]:
            seen["hidden"] = asked
            for sheet in sorted(sheets, key=lambda s: (s is mark) == asked):  # the desktop does it in this order
                sheet.light()
            display.flush()
        return asked

    def tick():
        now = time.monotonic()
        if hiding():
            return True
        seen["tick"] += 1
        for sheet in list(sheets):
            sheet.come()
        while leaving and leaving[0][0] <= seen["tick"]:
            leaving.pop(0)[1].close()
        if now >= seen["next"]:
            seen["agents"], seen["next"] = read_agents(folder, lang=lang), now + 0.08
        agents = seen["agents"]
        moving = follow(agents, folder)
        active = bordered and any(a["active"] for a in agents)
        if bordered:
            seen["shown"] += ((1.0 if active else 0.0) - seen["shown"]) * 0.12  # fades in and out
            level = round(seen["shown"], 2) if seen["shown"] > 0.02 else 0.0
            title.say(say(lang, "using") if level else "", level)
            if now >= seen["breath"]:
                seen["breath"] = now + 0.06
                breath = 1.0 if still else 0.65 + 0.35 * math.cos(math.pi * now / BREATH)
                for side in border:
                    side.fade(round(level * breath, 2))
        if len(agents) < at_least:
            agents = []
        if agents or active:
            seen["alone"] = None
        elif seen["alone"] is None:
            seen["alone"] = now
        elif now - seen["alone"] > 5:
            Gtk.main_quit()
            return False
        size = read_screen(folder)
        fx, fy = (W / size[0], H / size[1]) if size else (1, 1)
        drawn = [a for a in agents if not a["behind"]]
        for key in set(cursors) - {a["key"] for a in drawn}:
            cursors.pop(key).show(None, None)
        for n, a in enumerate(drawn):
            if a["key"] not in cursors:
                cursors[a["key"]] = Cursor(a["color"])
            x, y = (a["at"][0] * fx, a["at"][1] * fy) if a["at"] else (24, 80 + 64 * (n % 10))
            cursors[a["key"]].say(a, max(0, min(W - 60, x)), max(0, min(H - 60, y)), moving and a["busy"])
        live.say(pill(agents, lang) if agents else "")
        display.flush()
        return True

    for path in glob.glob(os.path.join(folder, HIDE + "*")):
        try:
            os.unlink(path)
        except OSError:
            pass
    shown_again = leave_out_of_images(folder)
    try:
        bordered = border_on()
        border = edges() if bordered else []
        mark = Sheet(0, 0, 2, 2, dot)
        mark.ready -= 1  # before anything else
        title = Pill(13, (0.05, 0.48, 0.22, 1), lambda w, h: (round((W - w) / 2), 40), bold=True)
        live = Pill(12, (0.05, 0.05, 0.08, 0.88), lambda w, h: (20, H - 24 - h))
        still = not Gtk.Settings.get_default().get_property("gtk-enable-animations")
        cursors = {}
        screen.connect("size-changed", lambda *_a: Gtk.main_quit())  # the server starts another, with the new size
        GLib.timeout_add(TICK, tick)
        Gtk.main()
    finally:
        shown_again()

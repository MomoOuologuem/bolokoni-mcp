"""A breathing green border while Bolokoni uses the screen, and with several agents a
named, coloured cursor for each, with what it is doing. Drawn here on macOS, by
overlay_linux.py on Linux and by overlay_windows.py on Windows.

Runs as its own small process, started by agents.Coordinator, because the server
spends its time waiting on standard input. It only reads the shared state and draws:
the window ignores the mouse, never takes the focus, and asks to be left out of
screenshots. There is still one real pointer; the cursor of the agent at work follows
it, or the text being written, and the others stay where their agent last acted.
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from ctypes import c_bool, c_char_p, c_double, c_float, c_int, c_long, c_uint32, c_ulong, c_void_p

from .agents import border_on, file_lock, pid_alive, write_stop
from .i18n import language, number, say, to_nko

PALETTE = ((0.24, 0.35, 0.80), (0.76, 0.20, 0.24), (0.05, 0.52, 0.38), (0.62, 0.38, 0.02), (0.60, 0.20, 0.55),
           (0.03, 0.47, 0.67), (0.45, 0.27, 0.72), (0.25, 0.47, 0.05), (0.72, 0.27, 0.04), (0.35, 0.38, 0.45))
SHOW_IDLE = 600.0    # a cursor leaves after this long without a call
GREEN = (0.13, 0.77, 0.37)
BORDER_FOR = 20.0    # the border stays between two calls, while the assistant thinks
BREATH = 1.8         # seconds to breathe in, and as many to breathe out
ESC = 53
FRAME = 1 / 60        # while an agent is at work
STATUS_FOR = 2.0     # a finished action stays written this long
HEARD_FOR = 6.0      # and what was heard
ARROW = ((0, 0), (0, 19), (5, 14.5), (8.5, 22), (12, 20.5), (8.5, 13.2), (15, 13.2))


def read_agents(folder, alive=pid_alive, now=None, lang="en"):
    """Agents to draw. Written atomically by the servers, so no lock is needed."""
    try:
        with open(os.path.join(folder, "agents.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return []
    now, up, out = now or time.time(), {}, []
    lease = st.get("lease") or {}
    for key, a in sorted(st.get("agents", {}).items(), key=lambda kv: kv[1].get("color", 0)):
        pid = a["pid"]
        if pid not in up:
            up[pid] = alive(pid)
        if up[pid] and now - a["last"] < SHOW_IDLE:
            recent = a.get("busy") or now - a["last"] < STATUS_FOR
            out.append({"key": key, "name": a["name"], "color": a.get("color", 0), "at": a.get("at"),
                        "status": say(lang, *a["doing"]) if recent and a.get("doing") else "", "acts": a.get("acts", 0),
                        "active": not a.get("behind") and (bool(a.get("busy")) or now - a.get("used", 0) < BORDER_FOR), "used": a.get("used", 0),
                        "control": lease.get("key") == key and lease.get("until", 0) > now,
                        "busy": bool(a.get("busy")), "behind": bool(a.get("behind"))})
    return out


def follow(agents, folder):
    """Put the agent at work where it is right now. True if one is moving."""
    if not any(a["busy"] for a in agents):
        return False
    try:
        with open(os.path.join(folder, "cursor"), encoding="utf-8") as f:
            key, x, y, when = json.load(f)
    except (OSError, ValueError):
        return False
    for a in agents:
        if a["busy"] and a["key"] == key and when >= a["used"]:  # not a place from its action before
            a["at"] = [x, y]
            return True
    return False


def read_voice(folder, lang, ending="", now=None):
    """What to say to someone who is speaking to Bolokoni, or None. ending: how to stop."""
    try:
        with open(os.path.join(folder, "agents.json"), encoding="utf-8") as f:
            v = json.load(f)["voice"]
        if (now or time.time()) - v["time"] < (HEARD_FOR if v["state"] == "heard" else 90):
            return say(lang, v["state"], to_nko(v["text"]) if lang == "nqo" else v["text"]) + ("" if v["state"] == "heard" else ending)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def read_notes(folder, alive=pid_alive, now=None):
    """What an assistant shows the user: [(box, text)]."""
    try:
        with open(os.path.join(folder, "agents.json"), encoding="utf-8") as f:
            notes = json.load(f).get("notes") or []
        return [(tuple(map(float, m["box"])), str(m["text"])) for m in notes if m["until"] > (now or time.time()) and alive(m["pid"])]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def read_screen(folder):
    """(width, height) of the image that positions refer to, when the server gives it, or None."""
    try:
        with open(os.path.join(folder, "agents.json"), encoding="utf-8") as f:
            w, h = json.load(f)["screen"]
        return (w, h) if w > 0 and h > 0 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def pill(agents, lang="en"):
    acts, one = sum(a["acts"] for a in agents), 2 if lang == "fr" else 1  # French: 0 action, 1 action, 2 actions
    few = lambda n: n < one if lang == "fr" else n == one
    return "  ·  ".join((say(lang, "live"), say(lang, "agent" if few(len(agents)) else "agents", number(lang, len(agents))),
                         say(lang, "act" if few(acts) else "acts", number(lang, acts)))
                        + tuple(f"{a['name']} : {say(lang, 'behind')}" for a in agents if a.get("behind") and a.get("status")))


class CGPoint(ctypes.Structure):
    _fields_ = [("x", c_double), ("y", c_double)]


class CGSize(ctypes.Structure):
    _fields_ = [("width", c_double), ("height", c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [("origin", CGPoint), ("size", CGSize)]


def rect(x, y, w, h):
    return CGRect(CGPoint(x, y), CGSize(w, h))


class Cocoa:
    """The few system calls needed, without any package."""

    def __init__(self):
        fw = lambda n: ctypes.CDLL(f"/System/Library/Frameworks/{n}.framework/{n}")
        self.cf, self.cg = fw("CoreFoundation"), fw("CoreGraphics")
        self.kit, self.qc = fw("AppKit"), fw("QuartzCore")
        self.objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        self.objc.objc_getClass.restype = self.objc.sel_registerName.restype = c_void_p
        self.objc.objc_getClass.argtypes = self.objc.sel_registerName.argtypes = [c_char_p]
        self.objc.objc_autoreleasePoolPush.restype = c_void_p
        self.objc.objc_autoreleasePoolPop.argtypes = [c_void_p]
        self.addr = ctypes.cast(self.objc.objc_msgSend, c_void_p).value
        self.cg.CGMainDisplayID.restype = c_uint32
        self.cg.CGDisplayBounds.restype, self.cg.CGDisplayBounds.argtypes = CGRect, [c_uint32]
        self.cg.CGColorCreateGenericRGB.restype = c_void_p
        self.cg.CGColorCreateGenericRGB.argtypes = [c_double] * 4
        self.cg.CGPathCreateMutable.restype = c_void_p
        for f in ("CGPathMoveToPoint", "CGPathAddLineToPoint"):
            getattr(self.cg, f).argtypes = [c_void_p, c_void_p, c_double, c_double]
            getattr(self.cg, f).restype = None
        self.cg.CGPathCloseSubpath.argtypes = [c_void_p]
        self.cf.CFRunLoopRunInMode.argtypes = [c_void_p, c_double, c_bool]
        self.cf.CFRunLoopRunInMode.restype = c_int
        self.mode = c_void_p.in_dll(self.cf, "kCFRunLoopDefaultMode")
        self.font_key = c_void_p.in_dll(self.kit, "NSFontAttributeName")
        self.colors = {}

    def send(self, obj, sel, *args, res=c_void_p, types=()):
        f = ctypes.CFUNCTYPE(res, c_void_p, c_void_p, *types)(self.addr)
        return f(obj, self.objc.sel_registerName(sel.encode()), *args)

    def cls(self, name):
        return self.objc.objc_getClass(name.encode())

    def put(self, obj, sel, value, kind):
        self.send(obj, sel, value, res=None, types=(kind,))

    def string(self, s):
        return self.send(self.cls("NSString"), "stringWithUTF8String:", s.encode("utf-8", "replace"), types=(c_char_p,))

    def color(self, r, g, b, a=1.0):
        k = (r, g, b, a)
        if k not in self.colors:
            self.colors[k] = self.cg.CGColorCreateGenericRGB(*k)
        return self.colors[k]

    def layer(self, kind="CALayer", parent=None):
        lay = self.send(self.send(self.cls(kind), "alloc"), "init")
        self.put(lay, "setContentsScale:", 2.0, c_double)
        if parent:
            self.put(parent, "addSublayer:", lay, c_void_p)
        return lay


class Label:
    """Rounded box with one line of text."""

    def __init__(self, c, parent, size, fill):
        self.c, self.size, self.said = c, size, None
        self.font = c.send(c.send(c.cls("NSFont"), "systemFontOfSize:weight:", size, 0.3, types=(c_double, c_double)), "retain")
        self.box = c.layer(parent=parent)
        c.put(self.box, "setBackgroundColor:", fill, c_void_p)
        c.put(self.box, "setBorderColor:", c.color(1, 1, 1, 0.35), c_void_p)
        c.put(self.box, "setBorderWidth:", 1.0, c_double)
        c.put(self.box, "setCornerRadius:", (size + 9) / 2, c_double)
        self.text = c.layer("CATextLayer", self.box)
        c.put(self.text, "setFont:", self.font, c_void_p)
        c.put(self.text, "setFontSize:", float(size), c_double)
        c.put(self.text, "setForegroundColor:", c.color(1, 1, 1), c_void_p)

    def say(self, s, x, y, centered=False, wide=None):
        """wide: width of the screen, that the box must not leave."""
        c = self.c
        s = s if len(s) <= 90 else s[:89] + "…"
        c.put(self.box, "setHidden:", not s, c_bool)
        if not s or s == self.said:
            return
        self.said, ns = s, c.string(s)
        attrs = c.send(c.cls("NSDictionary"), "dictionaryWithObject:forKey:", self.font, c.font_key, types=(c_void_p, c_void_p))
        w = c.send(ns, "sizeWithAttributes:", attrs, res=CGSize, types=(c_void_p,)).width
        c.put(self.text, "setString:", ns, c_void_p)
        c.put(self.text, "setFrame:", rect(9, 3.5, w + 4, self.size + 5), CGRect)
        x = x - (w + 20) / 2 if centered else x
        x = max(4, min(wide - w - 24, x)) if wide else x
        c.put(self.box, "setFrame:", rect(x, y, w + 20, self.size + 9), CGRect)


class Cursor:
    def __init__(self, c, root, color):
        self.c, self.root = c, c.layer(parent=root)
        rgb = PALETTE[color % len(PALETTE)]
        arrow, path = c.layer("CAShapeLayer", self.root), c.cg.CGPathCreateMutable()
        for i, (x, y) in enumerate(ARROW):
            (c.cg.CGPathAddLineToPoint if i else c.cg.CGPathMoveToPoint)(path, None, x, y)
        c.cg.CGPathCloseSubpath(path)
        c.put(arrow, "setPath:", path, c_void_p)
        c.put(arrow, "setFillColor:", c.color(*(min(1, v * 1.25 + 0.1) for v in rgb)), c_void_p)
        c.put(arrow, "setStrokeColor:", c.color(1, 1, 1), c_void_p)
        c.put(arrow, "setLineWidth:", 1.5, c_double)
        self.name = Label(c, self.root, 12, c.color(*rgb))
        self.status = Label(c, self.root, 11, c.color(0.08, 0.08, 0.1, 0.85))

    def show(self, a, x, y):
        self.name.say(("● " if a["control"] else "") + a["name"], 14, 18)
        self.status.say(a["status"] or "", 14, 42)
        self.c.put(self.root, "setPosition:", CGPoint(x, y), CGPoint)  # glides: layers animate by themselves

    def remove(self):
        self.c.send(self.root, "removeFromSuperlayer", res=None)
        self.c.send(self.root, "release", res=None)


class Mark:
    """A ring around something, with a few words: the assistant shows, the user does."""

    def __init__(self, c, parent, box, text, w, h):
        self.c, self.root = c, c.layer(parent=parent)
        x0, y0, x1, y1 = box
        ring, gap = c.layer(parent=self.root), 7
        c.put(ring, "setFrame:", rect(x0 - gap, y0 - gap, x1 - x0 + 2 * gap, y1 - y0 + 2 * gap), CGRect)
        c.put(ring, "setBorderColor:", c.color(1.0, 0.45, 0.05), c_void_p)
        c.put(ring, "setBorderWidth:", 4.0, c_double)
        c.put(ring, "setCornerRadius:", min(16.0, (min(x1 - x0, y1 - y0) + 2 * gap) / 2), c_double)
        if text:
            below = y1 + gap + 8
            Label(c, self.root, 15, c.color(0.72, 0.27, 0.04)).say(text, (x0 + x1) / 2, below if below < h - 34 else max(4, y0 - gap - 34), True, w)

    def remove(self):
        self.c.send(self.root, "removeFromSuperlayer", res=None)
        self.c.send(self.root, "release", res=None)


class Border:
    """Green glow along the edges of the screen, breathing, with the title at the top."""

    def __init__(self, c, parent, w, h, title):
        self.c, self.shown, self.middle, full = c, False, w / 2, rect(0, 0, w, h)
        self.root = c.layer(parent=parent)
        c.put(self.root, "setFrame:", full, CGRect)
        c.put(self.root, "setOpacity:", 0.0, c_float)
        glow = c.layer(parent=self.root)
        c.put(glow, "setFrame:", full, CGRect)
        depth = 34.0
        for box, start, end in ((rect(0, 0, w, depth), (0.5, 0), (0.5, 1)), (rect(0, h - depth, w, depth), (0.5, 1), (0.5, 0)),
                                (rect(0, 0, depth, h), (0, 0.5), (1, 0.5)), (rect(w - depth, 0, depth, h), (1, 0.5), (0, 0.5))):
            edge = c.layer("CAGradientLayer", glow)
            colors = c.send(c.cls("NSMutableArray"), "array")
            for alpha in (0.6, 0.18, 0.0):
                c.put(colors, "addObject:", c.color(*GREEN, alpha), c_void_p)
            c.put(edge, "setColors:", colors, c_void_p)
            c.put(edge, "setStartPoint:", CGPoint(*start), CGPoint)
            c.put(edge, "setEndPoint:", CGPoint(*end), CGPoint)
            c.put(edge, "setFrame:", box, CGRect)
        line = c.layer(parent=glow)
        c.put(line, "setFrame:", full, CGRect)
        c.put(line, "setBorderColor:", c.color(*GREEN), c_void_p)
        c.put(line, "setBorderWidth:", 4.0, c_double)
        space = c.send(c.cls("NSWorkspace"), "sharedWorkspace")
        if not c.send(space, "accessibilityDisplayShouldReduceMotion", res=c_bool):
            self._breathe(glow)
        self.label = Label(c, self.root, 13, c.color(0.05, 0.48, 0.22))
        self.title(title)

    def title(self, s):
        self.label.say(s, self.middle, 32, centered=True)  # under the menu bar

    def _breathe(self, layer):
        c = self.c
        number = lambda v: c.send(c.cls("NSNumber"), "numberWithDouble:", v, types=(c_double,))
        a = c.send(c.cls("CABasicAnimation"), "animationWithKeyPath:", c.string("opacity"), types=(c_void_p,))
        c.put(a, "setFromValue:", number(1.0), c_void_p)
        c.put(a, "setToValue:", number(0.3), c_void_p)
        c.put(a, "setDuration:", BREATH, c_double)
        c.put(a, "setAutoreverses:", True, c_bool)
        c.put(a, "setRepeatCount:", float("inf"), c_float)
        ease = c.send(c.cls("CAMediaTimingFunction"), "functionWithName:", c.string("easeInEaseOut"), types=(c_void_p,))
        c.put(a, "setTimingFunction:", ease, c_void_p)
        c.send(layer, "addAnimation:forKey:", a, c.string("breath"), res=None, types=(c_void_p, c_void_p))

    def show(self, on):
        if on != self.shown:  # fades: layers animate by themselves
            self.shown = on
            self.c.put(self.root, "setOpacity:", float(on), c_float)


class EscKey:
    """Tells when the user presses Esc. Other keys are ignored, and none is changed or kept.

    An Esc sent by a program, such as the `key` tool of an agent, carries the number
    of its process; one from the keyboard carries 0."""

    def __init__(self, c, pressed):
        cg, cf = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"), c.cf
        self.cg, self.pressed, self.on = cg, pressed, None
        kind = ctypes.CFUNCTYPE(c_void_p, c_void_p, c_uint32, c_void_p, c_void_p)
        self.callback = kind(self._event)
        cg.CGEventTapCreate.restype = c_void_p
        cg.CGEventTapCreate.argtypes = [c_uint32, c_uint32, c_uint32, ctypes.c_uint64, kind, c_void_p]
        cg.CGEventGetIntegerValueField.restype = ctypes.c_int64
        cg.CGEventGetIntegerValueField.argtypes = [c_void_p, c_uint32]
        cg.CGEventTapEnable.restype, cg.CGEventTapEnable.argtypes = None, [c_void_p, c_bool]
        cg.CGPreflightListenEventAccess.restype = c_bool
        # without the permission, creating the tap would make macOS ask the user again and again
        self.tap = cg.CGEventTapCreate(1, 0, 1, 1 << 10, self.callback, None) if cg.CGPreflightListenEventAccess() else None
        if self.tap:
            cf.CFMachPortCreateRunLoopSource.restype = cf.CFRunLoopGetCurrent.restype = c_void_p
            cf.CFMachPortCreateRunLoopSource.argtypes = [c_void_p, c_void_p, c_long]
            cf.CFRunLoopAddSource.restype, cf.CFRunLoopAddSource.argtypes = None, [c_void_p] * 3
            cf.CFRunLoopAddSource(cf.CFRunLoopGetCurrent(), cf.CFMachPortCreateRunLoopSource(None, self.tap, 0), c.mode)
            self.listen(False)

    def listen(self, on):
        """Only listen while Bolokoni is at work."""
        if self.tap and on != self.on:
            self.on = on
            self.cg.CGEventTapEnable(self.tap, on)

    def _event(self, _proxy, kind, event, _info):
        if kind == 0xFFFFFFFE:  # macOS turned it off because we were slow
            self.on = None
        elif kind == 10 and is_users_esc(self.cg.CGEventGetIntegerValueField(event, 9),
                                         self.cg.CGEventGetIntegerValueField(event, 41)):
            self.pressed()
        return event


def is_users_esc(code, sender):
    return code == ESC and sender == 0


def main(folder, at_least=2):
    try:
        with file_lock(os.path.join(folder, "overlay.lock"), 0.5):  # one overlay for all servers
            if sys.platform == "darwin":
                _run(folder, at_least)
            else:
                if sys.platform == "win32":
                    from .overlay_windows import run
                else:
                    from .overlay_linux import run
                run(folder, at_least)
    except TimeoutError:
        pass


def _run(folder, at_least):
    c = Cocoa()
    pool = c.objc.objc_autoreleasePoolPush()
    app = c.send(c.cls("NSApplication"), "sharedApplication")
    c.send(app, "setActivationPolicy:", 1, res=c_bool, types=(c_long,))  # accessory: not in the Dock
    b = c.cg.CGDisplayBounds(c.cg.CGMainDisplayID())
    w, h = b.size.width, b.size.height
    win = c.send(c.send(c.cls("NSWindow"), "alloc"), "initWithContentRect:styleMask:backing:defer:",
                 rect(0, 0, w, h), 0, 2, False, types=(CGRect, c_ulong, c_ulong, c_bool))
    c.put(win, "setOpaque:", False, c_bool)
    c.put(win, "setHasShadow:", False, c_bool)
    c.put(win, "setBackgroundColor:", c.send(c.cls("NSColor"), "clearColor"), c_void_p)
    c.put(win, "setIgnoresMouseEvents:", True, c_bool)
    if not os.environ.get("BOLOKONI_OVERLAY_RECORD"):
        c.put(win, "setSharingType:", 0, c_ulong)        # left out of screenshots
    c.put(win, "setLevel:", 1000, c_long)                # over ordinary windows and menus
    c.put(win, "setCollectionBehavior:", 1 | 16 | 64 | 256, c_ulong)  # every Space, still, not in the window cycle, full screen
    view = c.send(win, "contentView")
    base = c.layer()
    c.put(view, "setLayer:", base, c_void_p)
    c.put(view, "setWantsLayer:", True, c_bool)
    c.put(win, "setAccessibilityElement:", False, c_bool)
    c.send(app, "finishLaunching", res=None)
    c.send(win, "orderFrontRegardless", res=None)
    root = c.layer(parent=base)                          # AppKit orients the layer of a view itself, not this one
    c.put(root, "setFrame:", rect(0, 0, w, h), CGRect)
    c.put(root, "setGeometryFlipped:", True, c_bool)     # y goes down, as in screen coordinates
    live = Label(c, root, 12, c.color(0.05, 0.05, 0.08, 0.88))
    lang = language()
    stop = [0.0]

    def pressed():
        stop[0] = time.time()
        write_stop(folder, stop[0])
    esc = EscKey(c, pressed)
    ending = "  ·  " + say(lang, "esc", "Esc") if esc.tap else ""
    using = say(lang, "using") + ending
    border = Border(c, root, w, h, using) if border_on() else None
    c.objc.objc_autoreleasePoolPop(pool)

    cursors, marks, notes, alone, seen, spoken, next_read = {}, {}, [], None, [], None, 0.0
    while True:
        pool = c.objc.objc_autoreleasePoolPush()
        if time.monotonic() >= next_read:
            seen, next_read = read_agents(folder, lang=lang), time.monotonic() + 0.08
            spoken, notes = read_voice(folder, lang, ending), read_notes(folder)
        agents, busy = seen, any(a["busy"] for a in seen)
        moving = follow(agents, folder)
        # layers glide by themselves: briefly when they follow a movement, or they would trail behind it
        c.send(c.cls("CATransaction"), "setAnimationDuration:", 0.05 if moving else 0.25, res=None, types=(c_double,))
        # an action cut short ends just after the key: that is not a new one
        active = border is not None and any(a["active"] and a["used"] > stop[0] + 1 for a in agents)
        if border:
            stopping = time.time() - stop[0] < 2.5
            border.title(say(lang, "stopped") if stopping else spoken or using)
            border.show(active or stopping)
            esc.listen(active)
        if len(agents) < at_least:
            agents = []  # one agent alone: the border is enough
        if agents or active or notes:
            alone = None
        elif alone is None:
            alone = time.monotonic()
        elif time.monotonic() - alone > 5:
            return
        for n in set(marks) - set(notes):
            marks.pop(n).remove()
        for n in notes:
            if n not in marks:
                marks[n] = Mark(c, root, *n, w, h)
        drawn = [a for a in agents if not a["behind"]]
        for key in set(cursors) - {a["key"] for a in drawn}:
            cursors.pop(key).remove()
        for n, a in enumerate(drawn):
            if a["key"] not in cursors:
                cursors[a["key"]] = Cursor(c, root, a["color"])
            # an agent that has not used the pointer yet waits in a column on the left
            x, y = a["at"] or (24, 80 + 64 * (n % 10))
            cursors[a["key"]].show(a, max(0, min(w - 60, x)), max(0, min(h - 60, y)))
        live.say(spoken if spoken and not border else pill(agents, lang) if agents else "", 20, h - 48)
        c.cf.CFRunLoopRunInMode(c.mode, FRAME if busy else 0.1, False)
        c.objc.objc_autoreleasePoolPop(pool)

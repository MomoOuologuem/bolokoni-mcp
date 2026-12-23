"""The X11 windows of a GNOME session (Xwayland): their exact place, title and state.

Wayland tells nothing about the windows of others, but many applications still use X11: Java,
Tk, Wine, a good part of the Electron ones, games. For those the X server knows everything, even
when they do not describe their interface, and GNOME follows the usual requests of a task bar.
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import POINTER, byref, c_char_p, c_int, c_long, c_uint, c_ulong, c_void_p

from .overlay_linux import CLASS as OVERLAY

SOURCE = 2           # requests made by the user through a tool, not by the application itself
HIDDEN_KINDS = ("DESKTOP", "DOCK", "MENU", "DROPDOWN_MENU", "POPUP_MENU", "TOOLTIP", "NOTIFICATION", "COMBO", "DND", "SPLASH")


class ClientMessage(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p), ("window", c_ulong),
                ("message_type", c_ulong), ("format", c_int), ("data", c_long * 5)]


class Event(ctypes.Union):
    _fields_ = [("client", ClientMessage), ("pad", c_long * 24)]


ON_ERROR = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)
_ignore = ON_ERROR(lambda _d, _e: 0)  # a window may close while we ask about it: the default handler would end the process


class X11:
    """One connection, opened when first needed."""

    def __init__(self):
        self.lib, self.d, self.atoms, self.lock = None, None, {}, threading.RLock()

    def open(self):
        """True if there is an X server to talk to."""
        if self.d:
            return True
        try:
            L = ctypes.CDLL("libX11.so.6")
        except OSError:
            return False
        for name, res, args in (
                ("XOpenDisplay", c_void_p, [c_char_p]), ("XDefaultRootWindow", c_ulong, [c_void_p]), ("XInternAtom", c_ulong, [c_void_p, c_char_p, c_int]),
                ("XGetAtomName", c_void_p, [c_void_p, c_ulong]), ("XFree", c_int, [c_void_p]), ("XFlush", c_int, [c_void_p]), ("XSync", c_int, [c_void_p, c_int]),
                ("XGetWindowProperty", c_int, [c_void_p, c_ulong, c_ulong, c_long, c_long, c_int, c_ulong, POINTER(c_ulong), POINTER(c_int),
                                               POINTER(c_ulong), POINTER(c_ulong), POINTER(c_void_p)]),
                ("XGetGeometry", c_int, [c_void_p, c_ulong, POINTER(c_ulong), POINTER(c_int), POINTER(c_int), POINTER(c_uint), POINTER(c_uint),
                                         POINTER(c_uint), POINTER(c_uint)]),
                ("XTranslateCoordinates", c_int, [c_void_p, c_ulong, c_ulong, c_int, c_int, POINTER(c_int), POINTER(c_int), POINTER(c_ulong)]),
                ("XSendEvent", c_int, [c_void_p, c_ulong, c_int, c_long, c_void_p]), ("XIconifyWindow", c_int, [c_void_p, c_ulong, c_int]),
                ("XSetErrorHandler", c_void_p, [ON_ERROR])):
            f = getattr(L, name)
            f.restype, f.argtypes = res, args
        L.XSetErrorHandler(_ignore)
        self.lib, self.d = L, L.XOpenDisplay(None)
        if not self.d:
            return False
        self.root = L.XDefaultRootWindow(self.d)
        return True

    def atom(self, name):
        if name not in self.atoms:
            self.atoms[name] = self.lib.XInternAtom(self.d, name.encode(), 0)
        return self.atoms[name]

    def prop(self, win, name):
        """Value of a property: a list of numbers, or bytes; None without it."""
        kind, form, n, more, data = c_ulong(), c_int(), c_ulong(), c_ulong(), c_void_p()
        if self.lib.XGetWindowProperty(self.d, win, self.atom(name), 0, 4096, 0, 0, byref(kind), byref(form), byref(n), byref(more), byref(data)):
            return None
        if not data.value:
            return None
        try:
            if form.value == 32:  # longs, whatever their size here
                return list(ctypes.cast(data, POINTER(c_ulong))[:n.value])
            return ctypes.string_at(data, n.value * form.value // 8)
        finally:
            self.lib.XFree(data)

    def names(self, atoms):
        out = []
        for a in atoms or []:
            p = self.lib.XGetAtomName(self.d, a)
            if p:
                out.append(ctypes.string_at(p).decode("latin-1"))
                self.lib.XFree(p)
        return out

    def text(self, win, *names):
        for name in names:
            v = self.prop(win, name)
            if isinstance(v, bytes) and v:
                try:
                    return v.decode("utf-8")
                except UnicodeDecodeError:
                    return v.decode("latin-1")
        return ""

    def place(self, win):
        """(x, y, width, height) of the inside of the window on the screen, without its title bar."""
        r, x, y, w, h, b, depth, child = c_ulong(), c_int(), c_int(), c_uint(), c_uint(), c_uint(), c_uint(), c_ulong()
        if not self.lib.XGetGeometry(self.d, win, byref(r), byref(x), byref(y), byref(w), byref(h), byref(b), byref(depth)):
            return None
        self.lib.XTranslateCoordinates(self.d, win, self.root, 0, 0, byref(x), byref(y), byref(child))
        return x.value, y.value, w.value, h.value

    def windows(self):
        """Windows of applications, the most recently raised last."""
        with self.lock:
            if not self.open():
                return []
            active, out = (self.prop(self.root, "_NET_ACTIVE_WINDOW") or [0])[0], []
            for win in self.prop(self.root, "_NET_CLIENT_LIST_STACKING") or []:
                box = self.place(win)
                kinds = [k.removeprefix("_NET_WM_WINDOW_TYPE_") for k in self.names(self.prop(win, "_NET_WM_WINDOW_TYPE"))]
                state = self.names(self.prop(win, "_NET_WM_STATE"))
                cls = [v for v in self.text(win, "WM_CLASS").split("\0") if v]
                if not box or (kinds and kinds[0] in HIDDEN_KINDS) or "_NET_WM_STATE_SKIP_TASKBAR" in state or OVERLAY in cls:
                    continue
                out.append({"id": win, "app": (cls[-1] if cls else "unknown").lower(), "title": self.text(win, "_NET_WM_NAME", "WM_NAME"),
                            "pid": (self.prop(win, "_NET_WM_PID") or [0])[0], "box": box, "on": win == active, "min": "_NET_WM_STATE_HIDDEN" in state})
            return out

    def _ask(self, win, message, *data):
        """A request to the window manager."""
        e = Event()
        e.client = ClientMessage(33, 0, 1, self.d, win, self.atom(message), 32, (c_long * 5)(*data, *(0,) * (5 - len(data))))
        self.lib.XSendEvent(self.d, self.root, 0, (1 << 20) | (1 << 19), byref(e))
        self.lib.XSync(self.d, 0)

    def act(self, win, action):
        """focus, minimize, maximize, restore or close. GNOME does it a little later."""
        with self.lock:
            if not self.open():
                return False
            wide, high = self.atom("_NET_WM_STATE_MAXIMIZED_HORZ"), self.atom("_NET_WM_STATE_MAXIMIZED_VERT")
            if action == "minimize":
                self.lib.XIconifyWindow(self.d, win, 0)
                self.lib.XSync(self.d, 0)
            elif action == "close":
                self._ask(win, "_NET_CLOSE_WINDOW", 0, SOURCE)
            else:
                self._ask(win, "_NET_ACTIVE_WINDOW", SOURCE, 0, 0)  # also brings it back from the dock
                if action == "maximize":
                    self._ask(win, "_NET_WM_STATE", 1, wide, high, SOURCE)
                elif action == "restore":
                    self._ask(win, "_NET_WM_STATE", 0, wide, high, SOURCE)
            return True

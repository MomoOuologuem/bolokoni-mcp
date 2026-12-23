"""The border and the cursors of overlay.py, on Windows.

Each drawing is a small window of its own: always on top, see-through, never in use, and the mouse goes
through it. Windows leaves them out of images (from version 2004 of Windows 10 on). Everything is drawn in
real pixels, larger on a scaled display.

A program that listens to the keyboard must say why: this one only looks for Esc, pressed by the user while
Bolokoni works, to stop it. Nothing else is looked at, kept or sent.
"""
from __future__ import annotations

import ctypes
import math
import os
import threading
import time
from ctypes import POINTER, Structure, byref, c_float, c_int, c_long, c_size_t, c_ubyte, c_uint, c_ulong, c_ushort, c_void_p as P, c_wchar_p, sizeof
from ctypes import wintypes as W

from . import winapi as w
from .agents import border_on, write_stop
from .i18n import language, say
from .overlay import ARROW, BREATH, GREEN, PALETTE, follow, pill, read_agents
from .winapi import POINT, _declare, gdi32, gdiplus, kernel32, user32

FILMED = bool(os.environ.get("BOLOKONI_OVERLAY_RECORD"))  # the user films the screen and wants to see them
DEPTH = 34           # of the glow along the edges
HOOK = ctypes.WINFUNCTYPE(c_size_t, c_int, W.WPARAM, W.LPARAM)
BY_A_PROGRAM = 0x12  # marks of a key that no hand has pressed


class KeyPressed(Structure):
    _fields_ = [("vk", c_ulong), ("scan", c_ulong), ("flags", c_ulong), ("time", c_ulong), ("extra", c_size_t)]


class Blend(Structure):
    _fields_ = [("op", c_ubyte), ("flags", c_ubyte), ("alpha", c_ubyte), ("format", c_ubyte)]


class BitmapInfo(Structure):
    _fields_ = [("size", c_ulong), ("width", c_long), ("height", c_long), ("planes", c_ushort), ("bits", c_ushort), ("rest", c_ulong * 6), ("colors", c_ulong * 3)]


class RectF(Structure):
    _fields_ = [("x", c_float), ("y", c_float), ("w", c_float), ("h", c_float)]


class PointF(Structure):
    _fields_ = [("x", c_float), ("y", c_float)]


_declare(user32, {
    "UpdateLayeredWindow": (W.BOOL, W.HWND, P, P, P, P, P, c_ulong, P, c_ulong), "SetWindowDisplayAffinity": (W.BOOL, W.HWND, c_ulong),
    "SetWindowLongPtrW": (c_size_t, W.HWND, c_int, c_size_t), "ShowWindow": (W.BOOL, W.HWND, c_int), "PeekMessageW": (W.BOOL, P, W.HWND, c_uint, c_uint, c_uint), "GetMessageW": (c_int, P, W.HWND, c_uint, c_uint),
    "DispatchMessageW": (c_size_t, P), "SetWindowsHookExW": (P, c_int, HOOK, P, c_ulong), "CallNextHookEx": (c_size_t, P, c_int, W.WPARAM, W.LPARAM)})
_declare(gdi32, {"CreateDIBSection": (P, P, P, c_uint, P, P, c_ulong)})
_declare(kernel32, {"GetModuleHandleW": (P, c_wchar_p)})
_declare(gdiplus, {
    "GdipCreateBitmapFromScan0": (c_int, c_int, c_int, c_int, c_int, P, P), "GdipGetImageGraphicsContext": (c_int, P, P), "GdipDeleteGraphics": (c_int, P),
    "GdipSetSmoothingMode": (c_int, P, c_int), "GdipSetTextRenderingHint": (c_int, P, c_int), "GdipCreateSolidFill": (c_int, c_ulong, P),
    "GdipDeleteBrush": (c_int, P), "GdipCreatePen1": (c_int, c_ulong, c_float, c_int, P), "GdipDeletePen": (c_int, P), "GdipSetPenLineJoin": (c_int, P, c_int),
    "GdipCreatePath": (c_int, c_int, P), "GdipDeletePath": (c_int, P), "GdipAddPathArc": (c_int, P, c_float, c_float, c_float, c_float, c_float, c_float),
    "GdipClosePathFigure": (c_int, P), "GdipFillPath": (c_int, P, P, P), "GdipDrawPath": (c_int, P, P, P), "GdipAddPathPolygon": (c_int, P, P, c_int),
    "GdipCreateFontFamilyFromName": (c_int, c_wchar_p, P, P), "GdipDeleteFontFamily": (c_int, P), "GdipCreateFont": (c_int, P, c_float, c_int, c_int, P),
    "GdipDeleteFont": (c_int, P), "GdipDrawString": (c_int, P, c_wchar_p, c_int, P, P, P, P), "GdipMeasureString": (c_int, P, c_wchar_p, c_int, P, P, P, P, P, P)})


def argb(color, alpha=1.0):
    return round(alpha * 255) << 24 | round(color[0] * 255) << 16 | round(color[1] * 255) << 8 | round(color[2] * 255)


class Canvas:
    """Draws on the pixels of a window, with smooth edges."""

    def __init__(self, width, height, pixels=None):
        self.image, self.g = P(), P()
        gdiplus.GdipCreateBitmapFromScan0(width, height, width * 4, 0xE200B, pixels, byref(self.image))
        gdiplus.GdipGetImageGraphicsContext(self.image, byref(self.g))
        gdiplus.GdipSetSmoothingMode(self.g, 4)
        gdiplus.GdipSetTextRenderingHint(self.g, 4)

    def close(self):
        gdiplus.GdipDeleteGraphics(self.g)
        gdiplus.GdipDisposeImage(self.image)

    def shape(self, path, fill, line=None, width=1.0):
        brush = P()
        gdiplus.GdipCreateSolidFill(fill, byref(brush))
        gdiplus.GdipFillPath(self.g, brush, path)
        gdiplus.GdipDeleteBrush(brush)
        if line is not None:
            pen = P()
            gdiplus.GdipCreatePen1(line, width, 2, byref(pen))
            gdiplus.GdipSetPenLineJoin(pen, 2)
            gdiplus.GdipDrawPath(self.g, pen, path)
            gdiplus.GdipDeletePen(pen)
        gdiplus.GdipDeletePath(path)

    @staticmethod
    def rounded(x, y, width, height):
        path, d = P(), height
        gdiplus.GdipCreatePath(0, byref(path))
        gdiplus.GdipAddPathArc(path, x + width - d, y, d, d, 270, 180)
        gdiplus.GdipAddPathArc(path, x, y, d, d, 90, 180)
        gdiplus.GdipClosePathFigure(path)
        return path

    @staticmethod
    def polygon(points):
        path = P()
        gdiplus.GdipCreatePath(0, byref(path))
        gdiplus.GdipAddPathPolygon(path, (PointF * len(points))(*[PointF(*p) for p in points]), len(points))
        return path


class Font:
    def __init__(self, size, bold, nko=False):
        family, self.font = P(), P()
        if gdiplus.GdipCreateFontFamilyFromName("Ebrima" if nko else "Segoe UI", None, byref(family)):  # Ebrima has N'Ko
            gdiplus.GdipCreateFontFamilyFromName("Arial", None, byref(family))
        gdiplus.GdipCreateFont(family, size, 1 if bold else 0, 2, byref(self.font))
        gdiplus.GdipDeleteFontFamily(family)


_fonts, _scrap = {}, None


def font(s, size, bold):
    key = size, bold, any("\u07c0" <= c <= "\u07ff" for c in s)
    if key not in _fonts:
        _fonts[key] = Font(*key)
    return _fonts[key].font


class Sheet:
    """A window with one picture."""
    every = set()

    def __init__(self, x, y, width, height, paint=None, level=1.0, pixels=None):
        self.at, self.size, self.level = (x, y), (width, height), level
        style = 0x20 | 0x8 | 0x80 | 0x08000000  # see-through for the mouse, on top, not in the taskbar, never in use
        self.hwnd = user32.CreateWindowExW(style, "STATIC", None, 0x80000000, x, y, width, height, None, None, None, None)
        if not self.hwnd:
            raise OSError("no window")
        if not FILMED and not user32.SetWindowDisplayAffinity(self.hwnd, 0x11):
            user32.DestroyWindow(self.hwnd)
            raise OSError("the drawings would be in every image")
        user32.SetWindowLongPtrW(self.hwnd, -20, style | 0x80000)  # see-through for the eye: only now, or Windows 10 refuses the line above
        self.dc, bits = gdi32.CreateCompatibleDC(None), P()
        info = BitmapInfo(40, width, -height, 1, 32)
        self.bitmap = gdi32.CreateDIBSection(self.dc, byref(info), 0, byref(bits), None, 0)
        self.old = gdi32.SelectObject(self.dc, self.bitmap)
        if pixels:
            ctypes.memmove(bits, pixels, len(pixels))
        else:
            canvas = Canvas(width, height, bits)
            paint(canvas)
            canvas.close()
        Sheet.every.add(self)
        self.light()
        user32.ShowWindow(self.hwnd, 4)

    def light(self):
        user32.UpdateLayeredWindow(self.hwnd, None, byref(POINT(*self.at)), byref(POINT(*self.size)), self.dc, byref(POINT(0, 0)), 0,
                                   byref(Blend(0, 0, max(0, min(255, round(self.level * 255))), 1)), 2)

    def fade(self, level):
        if level != self.level:
            self.level = level
            self.light()

    def move(self, x, y):
        if (x, y) != self.at:
            self.at = x, y
            self.on_top()

    def on_top(self):
        """Over menus that have opened since."""
        user32.SetWindowPos(self.hwnd, W.HWND(-1), *self.at, 0, 0, 0x1 | 0x10 | 0x200 | 0x400)

    def close(self):
        Sheet.every.discard(self)
        user32.DestroyWindow(self.hwnd)
        gdi32.SelectObject(self.dc, self.old)
        gdi32.DeleteObject(self.bitmap)
        gdi32.DeleteDC(self.dc)


class Label:
    """One line of text in a rounded box."""

    def __init__(self, s, size, fill, bold=False, zoom=1.0):
        global _scrap
        self.s, self.fill, self.zoom = s if len(s) <= 90 else s[:89] + "\u2026", argb(fill, fill[3]), zoom
        self.font = font(self.s, round(size * zoom, 1), bold)
        _scrap = _scrap or Canvas(1, 1)
        room, box = RectF(0, 0, 4000, 200), RectF()
        gdiplus.GdipMeasureString(_scrap.g, self.s, len(self.s), self.font, byref(room), None, byref(box), None, None)
        self.w, self.h = math.ceil(box.w + 14 * zoom), math.ceil(box.h + 5 * zoom)

    def paint(self, canvas, x=0, y=0):
        canvas.shape(canvas.rounded(x + 0.5, y + 0.5, self.w - 1.5, self.h - 1.5), self.fill, argb((1, 1, 1), 0.35))
        brush = P()
        gdiplus.GdipCreateSolidFill(0xFFFFFFFF, byref(brush))
        box = RectF(x + 7 * self.zoom, y + 2.5 * self.zoom, self.w + 20, self.h)
        gdiplus.GdipDrawString(canvas.g, self.s, len(self.s), self.font, byref(box), None, brush)
        gdiplus.GdipDeleteBrush(brush)


def glow(x, y, width, height, W_, H_, zoom):
    """Pixels of a part of the border: a solid green line, then a fading green."""
    depth = DEPTH * zoom

    def level(d):
        if d < 4 * zoom:
            return 1.0
        t = d / depth
        return max(0.0, 0.6 - 0.84 * t if t < 0.5 else 0.36 * (1 - t))
    across = [level(min(v, W_ - 1 - v)) for v in range(x, x + width)]
    down = [level(min(v, H_ - 1 - v)) for v in range(y, y + height)]
    colors = {}

    def pixel(a, b):
        alpha = 1 - (1 - a) * (1 - b)
        if alpha not in colors:
            colors[alpha] = bytes((round(GREEN[2] * alpha * 255), round(GREEN[1] * alpha * 255), round(GREEN[0] * alpha * 255), round(alpha * 255)))
        return colors[alpha]
    rows, edge, out = {}, min(width, math.ceil(depth)), []
    for b in down:
        if b not in rows:
            if width > 2 * edge:  # the middle is all the same
                rows[b] = (b"".join(pixel(a, b) for a in across[:edge]) + pixel(0.0, b) * (width - 2 * edge) + b"".join(pixel(a, b) for a in across[-edge:]))
            else:
                rows[b] = b"".join(pixel(a, b) for a in across)
        out.append(rows[b])
    return b"".join(out)


class Escape:
    """Tells when the user presses Esc. Keys that programs send, Bolokoni included, do not count."""

    def __init__(self, folder):
        self.folder, self.active, self.when, self.on = folder, False, 0.0, None
        threading.Thread(target=self._listen, daemon=True).start()
        end = time.monotonic() + 2
        while self.on is None and time.monotonic() < end:
            time.sleep(0.01)

    def _listen(self):
        @HOOK
        def key(code, kind, data):
            if code == 0 and self.active and kind in (0x100, 0x104):
                k = KeyPressed.from_address(data)
                if k.vk == 0x1B and not k.flags & BY_A_PROGRAM:
                    self.when = time.time()
                    threading.Thread(target=write_stop, args=(self.folder, self.when), daemon=True).start()  # the key must not wait
            return user32.CallNextHookEx(None, code, kind, data)
        hook, message = user32.SetWindowsHookExW(13, key, kernel32.GetModuleHandleW(None), 0), (c_ubyte * 64)()
        self.on = bool(hook)
        while hook and user32.GetMessageW(message, None, 0, 0) > 0:
            user32.DispatchMessageW(message)


def run(folder, at_least):
    w.real_pixels()
    w.short_sleeps()
    w.start_gdiplus()
    W_, H_ = w.screen_size()
    zoom, lang = w.display_scale(), language()
    seen = {"agents": [], "next": 0.0, "alone": None, "shown": 0.0, "breath": 0.0, "top": 0.0, "tick": 0}
    leaving = []

    class Piece:
        """A picture that changes: a new window comes over the old one, which leaves a little later."""
        sheet = said = None

        def show(self, said, make):
            if said != self.said:
                if self.sheet:
                    leaving.append((seen["tick"] + 2, self.sheet))
                self.said, self.sheet = said, make() if said else None

    class Pill(Piece):
        def __init__(self, size, fill, where, bold=False):
            self.look, self.where = (size, fill, bold, zoom), where

        def say(self, s, level=1.0):
            def make():
                label = Label(s, *self.look)
                return Sheet(*self.where(label.w, label.h), label.w, label.h, label.paint, level)
            self.show(s, make)
            if self.sheet:
                self.sheet.fade(level)

    class Cursor(Piece):
        def __init__(self, color):
            self.rgb, self.at = PALETTE[color % len(PALETTE)], None

        def say(self, a, x, y, quick):
            # it follows a movement closely, and glides to a new place otherwise
            step = 1.0 if quick or self.at is None else 0.25
            px, py = self.at or (x, y)
            px, py = px + (x - px) * step, py + (y - py) * step
            self.at = (x, y) if abs(px - x) + abs(py - y) < 1 else (px, py)
            place = round(self.at[0]) + 1, round(self.at[1]) + 1  # next to the pixel that is clicked, not over it
            name = ("\u25cf " if a["control"] else "") + a["name"]
            self.show((name, a["status"]), lambda: self.make(name, a["status"], place))
            self.sheet.move(*place)

        def make(self, name, status, place):
            labels = [(Label(name, 12, (*self.rgb, 1), True, zoom), round(14 * zoom), round(18 * zoom))]
            if status:
                labels.append((Label(status, 11, (0.08, 0.08, 0.1, 0.85), False, zoom), round(14 * zoom), round(42 * zoom)))

            def paint(canvas):
                fill = argb([min(1, v * 1.25 + 0.1) for v in self.rgb])
                canvas.shape(canvas.polygon([(1 + x * zoom, 1 + y * zoom) for x, y in ARROW]), fill, 0xFFFFFFFF, 1.5 * zoom)
                for label, x, y in labels:
                    label.paint(canvas, x, y)
            return Sheet(*place, round(16 * zoom) + max(l.w for l, _x, _y in labels), 2 + max(y + l.h for l, _x, y in labels), paint)

    def tick():
        now = time.monotonic()
        seen["tick"] += 1
        while leaving and leaving[0][0] <= seen["tick"]:
            leaving.pop(0)[1].close()
        if now >= seen["next"]:
            seen["agents"], seen["next"] = read_agents(folder, lang=lang), now + 0.08
        agents = seen["agents"]
        moving = follow(agents, folder)
        # an action cut short ends just after the key: that is not a new one
        active = bordered and any(a["active"] and a["used"] > esc.when + 1 for a in agents)
        esc.active = active
        if bordered:
            stopping = time.time() - esc.when < 2.5
            seen["shown"] += ((1.0 if active or stopping else 0.0) - seen["shown"]) * 0.12  # fades in and out
            level = round(seen["shown"], 2) if seen["shown"] > 0.02 else 0.0
            title.say((say(lang, "stopped") if stopping else using) if level else "", level)
            if now >= seen["breath"]:
                seen["breath"] = now + 0.05
                breath = 0.65 + 0.35 * math.cos(math.pi * now / BREATH)
                for side in border:
                    side.fade(round(level * breath, 2))
        if now >= seen["top"]:
            seen["top"] = now + 0.5
            for sheet in Sheet.every:
                sheet.on_top()
            if w.screen_size() != (W_, H_):
                return False  # the server starts another, with the new size
        if len(agents) < at_least:
            agents = []
        if agents or active:
            seen["alone"] = None
        elif seen["alone"] is None:
            seen["alone"] = now
        elif now - seen["alone"] > 5:
            return False
        drawn = [a for a in agents if not a["behind"]]
        for key in set(cursors) - {a["key"] for a in drawn}:
            cursors.pop(key).show(None, None)
        for n, a in enumerate(drawn):
            if a["key"] not in cursors:
                cursors[a["key"]] = Cursor(a["color"])
            x, y = a["at"] or (24 * zoom, (80 + 64 * (n % 10)) * zoom)
            cursors[a["key"]].say(a, max(0, min(W_ - 60, x)), max(0, min(H_ - 60, y)), moving and a["busy"])
        live.say(pill(agents, lang) if agents else "")
        return True

    bordered, cursors = border_on(), {}
    esc = Escape(folder)
    using = say(lang, "using") + ("  \u00b7  " + say(lang, "esc", "Esc") if esc.on else "")
    d = math.ceil(DEPTH * zoom)
    border = [Sheet(x, y, a, b, level=0.0, pixels=glow(x, y, a, b, W_, H_, zoom))
              for x, y, a, b in ((0, 0, W_, d), (0, H_ - d, W_, d), (0, d, d, H_ - 2 * d), (W_ - d, d, d, H_ - 2 * d))] if bordered else []
    title = Pill(13, (0.05, 0.48, 0.22, 1), lambda a, b: (round((W_ - a) / 2), round(40 * zoom)), bold=True)
    live = Pill(12, (0.05, 0.05, 0.08, 0.88), lambda a, b: (round(20 * zoom), H_ - round(60 * zoom) - b))
    message = (c_ubyte * 64)()
    while tick():
        while user32.PeekMessageW(message, None, 0, 0, 1):
            user32.DispatchMessageW(message)
        time.sleep(1 / 60)

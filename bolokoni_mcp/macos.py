"""Bolokoni for macOS: MCP stdio server that lets an AI assistant control this Mac.

Everything runs in-process through Quartz / ImageIO / AppKit via ctypes:
no subprocess per action, no third-party packages. Falls back to
`screencapture`/`sips` only if native capture fails.

Coordinates in every tool are pixels of the LAST full screenshot returned by
`screenshot`; the server converts them to screen points.

Speed features:
  * `batch`: run many actions in one call (optionally ending with a screenshot)
  * `screenshot_after`: any action tool can return a fresh screenshot
  * `zoom`: full-resolution crop of a region, to read small text

The app that launches this server (for example Claude Desktop) needs macOS permissions:
System Settings > Privacy & Security > Accessibility AND Screen Recording.
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.util
import json
import os
import subprocess
import sys
import tempfile
import time
from ctypes import (POINTER, byref, c_bool, c_char_p, c_double, c_int32,
                    c_int64, c_long, c_size_t, c_uint16, c_uint32, c_uint64,
                    c_ulong, c_void_p)

SERVER_NAME = "bolokoni"
MAX_WIDTH = int(os.environ.get("BOLOKONI_MAX_WIDTH", "1280"))
JPEG_QUALITY = float(os.environ.get("BOLOKONI_JPEG_QUALITY", "0.6"))
SETTLE = float(os.environ.get("BOLOKONI_SETTLE", "0.3"))

from . import __version__ as SERVER_VERSION  # noqa: E402

# ------------------------------------------------------------ frameworks ----
def _fw(name):
    return ctypes.cdll.LoadLibrary(f"/System/Library/Frameworks/{name}.framework/{name}")


_cg = _fw("ApplicationServices")
_cf = _fw("CoreFoundation")
_io = _fw("ImageIO")
_carbon = _fw("Carbon")
_objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
_fw("AppKit")


class CGPoint(ctypes.Structure):
    _fields_ = [("x", c_double), ("y", c_double)]


class CGSize(ctypes.Structure):
    _fields_ = [("width", c_double), ("height", c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [("origin", CGPoint), ("size", CGSize)]


def _sig(lib, name, res, *args):
    f = getattr(lib, name)
    f.restype, f.argtypes = res, list(args)
    return f


# CoreFoundation
CFRelease = _sig(_cf, "CFRelease", None, c_void_p)
CFDataCreateMutable = _sig(_cf, "CFDataCreateMutable", c_void_p, c_void_p, c_long)
CFDataGetLength = _sig(_cf, "CFDataGetLength", c_long, c_void_p)
CFDataGetBytePtr = _sig(_cf, "CFDataGetBytePtr", c_void_p, c_void_p)
CFStringCreateWithCString = _sig(_cf, "CFStringCreateWithCString", c_void_p, c_void_p, c_char_p, c_uint32)
CFNumberCreate = _sig(_cf, "CFNumberCreate", c_void_p, c_void_p, c_long, c_void_p)
CFDictionaryCreate = _sig(_cf, "CFDictionaryCreate", c_void_p, c_void_p, POINTER(c_void_p),
                          POINTER(c_void_p), c_long, c_void_p, c_void_p)
_kCFKeyCB = ctypes.addressof(ctypes.c_char.in_dll(_cf, "kCFTypeDictionaryKeyCallBacks"))
_kCFValCB = ctypes.addressof(ctypes.c_char.in_dll(_cf, "kCFTypeDictionaryValueCallBacks"))
_UTF8 = 0x08000100

# CoreGraphics: displays and images
CGMainDisplayID = _sig(_cg, "CGMainDisplayID", c_uint32)
CGDisplayBounds = _sig(_cg, "CGDisplayBounds", CGRect, c_uint32)
CGDisplayCreateImage = _sig(_cg, "CGDisplayCreateImage", c_void_p, c_uint32)
CGImageGetWidth = _sig(_cg, "CGImageGetWidth", c_size_t, c_void_p)
CGImageGetHeight = _sig(_cg, "CGImageGetHeight", c_size_t, c_void_p)
CGImageCreateWithImageInRect = _sig(_cg, "CGImageCreateWithImageInRect", c_void_p, c_void_p, CGRect)
CGImageRelease = _sig(_cg, "CGImageRelease", None, c_void_p)
CGColorSpaceCreateDeviceRGB = _sig(_cg, "CGColorSpaceCreateDeviceRGB", c_void_p)
CGColorSpaceRelease = _sig(_cg, "CGColorSpaceRelease", None, c_void_p)
CGBitmapContextCreate = _sig(_cg, "CGBitmapContextCreate", c_void_p, c_void_p, c_size_t, c_size_t,
                             c_size_t, c_size_t, c_void_p, c_uint32)
CGBitmapContextCreateImage = _sig(_cg, "CGBitmapContextCreateImage", c_void_p, c_void_p)
CGContextSetInterpolationQuality = _sig(_cg, "CGContextSetInterpolationQuality", None, c_void_p, c_int32)
CGContextDrawImage = _sig(_cg, "CGContextDrawImage", None, c_void_p, CGRect, c_void_p)
CGContextSetRGBFillColor = _sig(_cg, "CGContextSetRGBFillColor", None, c_void_p, c_double, c_double,
                                c_double, c_double)
CGContextSetRGBStrokeColor = _sig(_cg, "CGContextSetRGBStrokeColor", None, c_void_p, c_double,
                                  c_double, c_double, c_double)
CGContextSetLineWidth = _sig(_cg, "CGContextSetLineWidth", None, c_void_p, c_double)
CGContextFillEllipseInRect = _sig(_cg, "CGContextFillEllipseInRect", None, c_void_p, CGRect)
CGContextStrokeEllipseInRect = _sig(_cg, "CGContextStrokeEllipseInRect", None, c_void_p, CGRect)
CGContextRelease = _sig(_cg, "CGContextRelease", None, c_void_p)
CGPreflightScreenCaptureAccess = _sig(_cg, "CGPreflightScreenCaptureAccess", c_bool)
AXIsProcessTrusted = _sig(_cg, "AXIsProcessTrusted", c_bool)
CGSessionCopyCurrentDictionary = _sig(_cg, "CGSessionCopyCurrentDictionary", c_void_p)
CFDictionaryGetValue = _sig(_cf, "CFDictionaryGetValue", c_void_p, c_void_p, c_void_p)
CFBooleanGetValue = _sig(_cf, "CFBooleanGetValue", c_bool, c_void_p)

# ImageIO
CGImageDestinationCreateWithData = _sig(_io, "CGImageDestinationCreateWithData", c_void_p, c_void_p,
                                        c_void_p, c_size_t, c_void_p)
CGImageDestinationAddImage = _sig(_io, "CGImageDestinationAddImage", None, c_void_p, c_void_p, c_void_p)
CGImageDestinationFinalize = _sig(_io, "CGImageDestinationFinalize", c_bool, c_void_p)
_kQuality = c_void_p.in_dll(_io, "kCGImageDestinationLossyCompressionQuality").value

# CoreGraphics: events
CGEventSourceCreate = _sig(_cg, "CGEventSourceCreate", c_void_p, c_int32)
CGEventCreate = _sig(_cg, "CGEventCreate", c_void_p, c_void_p)
CGEventGetLocation = _sig(_cg, "CGEventGetLocation", CGPoint, c_void_p)
CGEventCreateMouseEvent = _sig(_cg, "CGEventCreateMouseEvent", c_void_p, c_void_p, c_uint32, CGPoint, c_uint32)
CGEventCreateKeyboardEvent = _sig(_cg, "CGEventCreateKeyboardEvent", c_void_p, c_void_p, c_uint16, c_bool)
CGEventCreateScrollWheelEvent = _sig(_cg, "CGEventCreateScrollWheelEvent", c_void_p, c_void_p, c_uint32,
                                     c_uint32, c_int32, c_int32)
CGEventKeyboardSetUnicodeString = _sig(_cg, "CGEventKeyboardSetUnicodeString", None, c_void_p, c_ulong,
                                       POINTER(c_uint16))
CGEventSetIntegerValueField = _sig(_cg, "CGEventSetIntegerValueField", None, c_void_p, c_uint32, c_int64)
CGEventSetFlags = _sig(_cg, "CGEventSetFlags", None, c_void_p, c_uint64)
CGEventPost = _sig(_cg, "CGEventPost", None, c_uint32, c_void_p)

# Carbon: keyboard layout (so shortcuts follow the user's layout, e.g. AZERTY)
TISCopyCurrentKeyboardLayoutInputSource = _sig(_carbon, "TISCopyCurrentKeyboardLayoutInputSource", c_void_p)
TISGetInputSourceProperty = _sig(_carbon, "TISGetInputSourceProperty", c_void_p, c_void_p, c_void_p)
LMGetKbdType = _sig(_carbon, "LMGetKbdType", ctypes.c_uint8)
UCKeyTranslate = _sig(_carbon, "UCKeyTranslate", c_int32, c_void_p, c_uint16, c_uint16, c_uint32, c_uint32,
                      c_uint32, POINTER(c_uint32), c_ulong, POINTER(c_ulong), POINTER(c_uint16))
_kTISUnicodeLayout = c_void_p.in_dll(_carbon, "kTISPropertyUnicodeKeyLayoutData").value

# Objective-C runtime (NSWorkspace for app info)
_objc.objc_getClass.restype = c_void_p
_objc.objc_getClass.argtypes = [c_char_p]
_objc.sel_registerName.restype = c_void_p
_objc.sel_registerName.argtypes = [c_char_p]
_msg = _objc.objc_msgSend


def _send(obj, sel, *args, restype=c_void_p, argtypes=()):
    _msg.restype = restype
    _msg.argtypes = [c_void_p, c_void_p, *argtypes]
    return _msg(obj, _objc.sel_registerName(sel.encode()), *args)


def _nsstr(obj):
    if not obj:
        return None
    s = _send(obj, "UTF8String", restype=c_char_p)
    return s.decode() if s else None


_SRC = CGEventSourceCreate(1)  # kCGEventSourceStateHIDSystemState

# ------------------------------------------------------------- geometry ----
def screen_points():
    r = CGDisplayBounds(CGMainDisplayID())
    return int(r.size.width), int(r.size.height)


_scale = {"x": 1.0, "y": 1.0, "w": None, "h": None}


def _pt(x, y):
    if _scale["w"] is None:
        return CGPoint(float(x), float(y))
    return CGPoint(float(x) * _scale["x"], float(y) * _scale["y"])


def _px(p):
    if _scale["w"] is None:
        return round(p.x), round(p.y)
    return round(p.x / _scale["x"]), round(p.y / _scale["y"])


def _screen_locked():
    d = CGSessionCopyCurrentDictionary()
    if not d:
        return False
    key = CFStringCreateWithCString(None, b"CGSSessionScreenIsLocked", _UTF8)
    try:
        v = CFDictionaryGetValue(d, key)
        return bool(v) and bool(CFBooleanGetValue(v))
    finally:
        CFRelease(key)
        CFRelease(d)


def _cursor():
    ev = CGEventCreate(None)
    p = CGEventGetLocation(ev)
    CFRelease(ev)
    return p


# ------------------------------------------------------------ capture ----
def _encode_jpeg(img, quality):
    data = CFDataCreateMutable(None, 0)
    uti = CFStringCreateWithCString(None, b"public.jpeg", _UTF8)
    q = c_double(quality)
    num = CFNumberCreate(None, 13, byref(q))  # kCFNumberDoubleType
    keys, vals = (c_void_p * 1)(_kQuality), (c_void_p * 1)(num)
    props = CFDictionaryCreate(None, keys, vals, 1, _kCFKeyCB, _kCFValCB)
    dest = CGImageDestinationCreateWithData(data, uti, 1, None)
    try:
        if not dest:
            raise RuntimeError("ImageIO: cannot create JPEG destination")
        CGImageDestinationAddImage(dest, img, props)
        if not CGImageDestinationFinalize(dest):
            raise RuntimeError("ImageIO: JPEG encode failed")
        return ctypes.string_at(CFDataGetBytePtr(data), CFDataGetLength(data))
    finally:
        for o in (dest, props, num, uti, data):
            if o:
                CFRelease(o)


def _render(img, out_w, out_h, cursor=None):
    """Scale img into an out_w x out_h bitmap; optionally mark the cursor."""
    cs = CGColorSpaceCreateDeviceRGB()
    ctx = CGBitmapContextCreate(None, out_w, out_h, 8, 0, cs, 5)  # NoneSkipLast
    CGColorSpaceRelease(cs)
    if not ctx:
        raise RuntimeError("cannot create bitmap context")
    try:
        CGContextSetInterpolationQuality(ctx, 3)  # high
        CGContextDrawImage(ctx, CGRect(CGPoint(0, 0), CGSize(out_w, out_h)), img)
        if cursor is not None:
            cx, cy = cursor[0], out_h - cursor[1]  # bitmap origin is bottom-left
            r = 7.0
            rect = CGRect(CGPoint(cx - r, cy - r), CGSize(2 * r, 2 * r))
            CGContextSetRGBFillColor(ctx, 1, 0.1, 0.1, 0.45)
            CGContextFillEllipseInRect(ctx, rect)
            CGContextSetRGBStrokeColor(ctx, 1, 1, 1, 0.9)
            CGContextSetLineWidth(ctx, 1.5)
            CGContextStrokeEllipseInRect(ctx, rect)
        return CGBitmapContextCreateImage(ctx)
    finally:
        CGContextRelease(ctx)


def _capture_fallback(width):
    if _screen_locked():
        raise RuntimeError("the screen is locked: ask the user to unlock the Mac")
    fd, path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    try:
        r = subprocess.run(["/usr/sbin/screencapture", "-x", "-C", "-t", "jpg", path],
                           capture_output=True, text=True, timeout=20)
        if r.returncode:
            raise RuntimeError("screen capture failed (Screen Recording permission?) "
                               + (r.stderr.strip() or ""))
        subprocess.run(["/usr/bin/sips", "--resampleWidth", str(width), "-s", "formatOptions",
                        str(int(JPEG_QUALITY * 100)), path], check=True, capture_output=True, timeout=20)
        out = subprocess.run(["/usr/bin/sips", "-g", "pixelWidth", "-g", "pixelHeight", path],
                             capture_output=True, text=True).stdout
        vals = {l.split(":")[0].strip(): int(l.split(":")[1]) for l in out.splitlines() if "pixel" in l}
        with open(path, "rb") as f:
            return f.read(), vals["pixelWidth"], vals["pixelHeight"]
    finally:
        os.unlink(path)


def _img_content(jpeg, text):
    return [{"type": "image", "data": base64.b64encode(jpeg).decode(), "mimeType": "image/jpeg"},
            {"type": "text", "text": text}]


def t_screenshot(args):
    pw, ph = screen_points()
    max_w = int(args.get("max_width") or MAX_WIDTH)
    quality = float(args.get("quality") or JPEG_QUALITY)
    img = CGDisplayCreateImage(CGMainDisplayID())
    if img:
        try:
            iw = CGImageGetWidth(img)
            w = max(200, min(max_w, iw))
            h = round(CGImageGetHeight(img) * w / iw)
            sx, sy = pw / w, ph / h
            c = _cursor()
            scaled = _render(img, w, h, cursor=(c.x / sx, c.y / sy))
        finally:
            CGImageRelease(img)
        try:
            jpeg = _encode_jpeg(scaled, quality)
        finally:
            CGImageRelease(scaled)
    else:
        jpeg, w, h = _capture_fallback(min(max_w, pw * 2))
    _scale.update(x=pw / w, y=ph / h, w=w, h=h)
    cx, cy = _px(_cursor())
    return _img_content(jpeg, f"Screenshot {w}x{h} px (screen {pw}x{ph} pt), cursor at ({cx},{cy}) "
                              "shown as a red dot. Use these pixel coordinates for actions.")


def t_zoom(args):
    """Full-resolution crop of a region given in last-screenshot pixels."""
    if _scale["w"] is None:
        raise RuntimeError("take a screenshot first")
    x0, y0, x1, y1 = (float(v) for v in args["region"])
    if x1 <= x0 or y1 <= y0:
        raise ValueError("region must be [x0, y0, x1, y1] with x1>x0 and y1>y0")
    img = CGDisplayCreateImage(CGMainDisplayID())
    if not img:
        raise RuntimeError("native capture unavailable (Screen Recording permission?)")
    try:
        pw, _ = screen_points()
        k = CGImageGetWidth(img) / pw  # image pixels per point (2 on Retina)
        rx, ry = x0 * _scale["x"] * k, y0 * _scale["y"] * k
        rw, rh = (x1 - x0) * _scale["x"] * k, (y1 - y0) * _scale["y"] * k
        crop = CGImageCreateWithImageInRect(img, CGRect(CGPoint(rx, ry), CGSize(rw, rh)))
    finally:
        CGImageRelease(img)
    if not crop:
        raise ValueError("region is outside the screen")
    try:
        cw, ch = CGImageGetWidth(crop), CGImageGetHeight(crop)
        max_w = int(args.get("max_width") or MAX_WIDTH)
        f = min(1.0, max_w / cw, max_w / ch)
        ow, oh = max(1, round(cw * f)), max(1, round(ch * f))
        out = _render(crop, ow, oh)
    finally:
        CGImageRelease(crop)
    try:
        jpeg = _encode_jpeg(out, max(JPEG_QUALITY, 0.8))
    finally:
        CGImageRelease(out)
    return _img_content(jpeg, f"Zoom of [{x0:.0f},{y0:.0f},{x1:.0f},{y1:.0f}] at {ow}x{oh} px. "
                              "Coordinates for actions still refer to the full screenshot.")


# --------------------------------------------------------------- mouse ----
_FLAGS = {"shift": 0x20000, "ctrl": 0x40000, "alt": 0x80000, "cmd": 0x100000, "fn": 0x800000}
_MOD_ALIASES = {"cmd": "cmd", "command": "cmd", "meta": "cmd", "super": "cmd", "win": "cmd",
                "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "option": "alt", "opt": "alt",
                "shift": "shift", "fn": "fn"}
_MOD_KEYCODES = {"cmd": 55, "shift": 56, "alt": 58, "ctrl": 59, "fn": 63}
_BUTTONS = {"left": (1, 2, 6, 0), "right": (3, 4, 7, 1), "middle": (25, 26, 27, 2)}


def _flags(mods):
    f = 0
    for m in mods or []:
        name = _MOD_ALIASES.get(str(m).lower())
        if not name:
            raise ValueError(f"unknown modifier {m!r}")
        f |= _FLAGS[name]
    return f


def _post_mouse(kind, p, button, clicks=1, flags=0):
    ev = CGEventCreateMouseEvent(_SRC, kind, p, button)
    if clicks:
        CGEventSetIntegerValueField(ev, 1, clicks)  # kCGMouseEventClickState
    if flags:
        CGEventSetFlags(ev, flags)
    CGEventPost(0, ev)
    CFRelease(ev)


def t_click(args):
    p = _pt(args["x"], args["y"])
    button = args.get("button", "left")
    down, up, _, btn = _BUTTONS[button]
    count = max(1, min(int(args.get("clicks", 1)), 3))
    flags = _flags(args.get("modifiers"))
    _post_mouse(5, p, 0)  # move first so hover state is right
    time.sleep(0.02)
    for n in range(1, count + 1):
        _post_mouse(down, p, btn, n, flags)
        time.sleep(0.01)
        _post_mouse(up, p, btn, n, flags)
        time.sleep(0.03)
    return f"{button} click x{count} at ({args['x']},{args['y']})"


def t_move(args):
    _post_mouse(5, _pt(args["x"], args["y"]), 0, 0)
    return f"moved to ({args['x']},{args['y']})"


def t_drag(args):
    a, b = _pt(args["from_x"], args["from_y"]), _pt(args["to_x"], args["to_y"])
    button = args.get("button", "left")
    down, up, dragged, btn = _BUTTONS[button]
    flags = _flags(args.get("modifiers"))
    _post_mouse(5, a, 0, 0)
    time.sleep(0.03)
    _post_mouse(down, a, btn, 1, flags)
    steps = max(8, int(max(abs(b.x - a.x), abs(b.y - a.y)) / 20))
    dur = float(args.get("duration", 0.3))
    for i in range(1, steps + 1):
        t = i / steps
        _post_mouse(dragged, CGPoint(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t), btn, 1, flags)
        time.sleep(dur / steps)
    _post_mouse(up, b, btn, 1, flags)
    return f"dragged ({args['from_x']},{args['from_y']}) -> ({args['to_x']},{args['to_y']})"


def t_scroll(args):
    if "x" in args and "y" in args:
        _post_mouse(5, _pt(args["x"], args["y"]), 0, 0)
        time.sleep(0.02)
    amount = max(1, min(int(args.get("amount", 3)), 50))
    d = args.get("direction", "down")
    dy = {"down": -3, "up": 3}.get(d, 0)
    dx = {"left": 3, "right": -3}.get(d, 0)
    if not (dx or dy):
        raise ValueError("direction must be up, down, left or right")
    for _ in range(amount):
        ev = CGEventCreateScrollWheelEvent(_SRC, 1, 2, dy, dx)  # line units
        CGEventPost(0, ev)
        CFRelease(ev)
        time.sleep(0.012)
    return f"scrolled {d} {amount}"


def t_cursor_position(args):
    x, y = _px(_cursor())
    return f"cursor at ({x},{y})"


# ------------------------------------------------------------ keyboard ----
_SPECIAL = {
    "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51,
    "esc": 53, "escape": 53, "fwd-delete": 117, "forwarddelete": 117, "del": 117,
    "home": 115, "end": 119, "pageup": 116, "page_up": 116, "pagedown": 121, "page_down": 121,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "arrowleft": 123, "arrowright": 124, "arrowdown": 125, "arrowup": 126,
    "capslock": 57, "help": 114, "kp_enter": 76,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100,
    "f9": 101, "f10": 109, "f11": 103, "f12": 111, "f13": 105, "f14": 107, "f15": 113,
    "f16": 106, "f17": 64, "f18": 79, "f19": 80, "f20": 90,
}
_US = {c: k for k, c in enumerate("asdfhgzxcv\0bqweryt123465=97-80]ou[ip\0lj'k;\\,/nm.") if c != "\0"}
_US["`"] = 50
_layout_cache = {"map": None, "t": 0.0}


def _layout_map():
    """char -> keycode for the current keyboard layout (refreshed every 30 s)."""
    if _layout_cache["map"] is not None and time.time() - _layout_cache["t"] < 30:
        return _layout_cache["map"]
    m = {}
    try:
        src = TISCopyCurrentKeyboardLayoutInputSource()
        data = TISGetInputSourceProperty(src, _kTISUnicodeLayout) if src else None
        if data:
            layout = CFDataGetBytePtr(data)
            kbd = LMGetKbdType()
            for code in range(128):
                dead, n = c_uint32(0), c_ulong(0)
                buf = (c_uint16 * 4)()
                if UCKeyTranslate(layout, code, 3, 0, kbd, 1, byref(dead), 4, byref(n), buf) == 0 and n.value:
                    ch = "".join(map(chr, buf[: n.value])).lower()
                    if ch and ch not in m and code not in (36, 48, 49, 51, 53, 76):
                        m[ch] = code
        if src:
            CFRelease(src)
    except Exception:
        m = {}
    _layout_cache.update(map=m or dict(_US), t=time.time())
    return _layout_cache["map"]


def _keycode(key):
    k = key.lower()
    if k in _SPECIAL:
        return _SPECIAL[k]
    if len(key) == 1:
        code = _layout_map().get(k, _US.get(k))
        if code is not None:
            return code
    raise ValueError(f"unknown key {key!r}")


def _post_key(code, down, flags=0):
    ev = CGEventCreateKeyboardEvent(_SRC, code, down)
    CGEventSetFlags(ev, flags)
    CGEventPost(0, ev)
    CFRelease(ev)


def t_key(args):
    """Press a key or combo like 'cmd+c', 'cmd+shift+4', 'return', 'f5'."""
    combo = args["keys"].strip()
    repeat = max(1, min(int(args.get("repeat", 1)), 100))
    parts = [p.strip() for p in combo.replace(" ", "").split("+")]
    if combo.endswith("++"):
        parts = parts[:-2] + ["+"]
    mods = [_MOD_ALIASES.get(p.lower()) for p in parts[:-1]]
    if None in mods:
        raise ValueError(f"unknown modifier in {combo!r}")
    code = _keycode(parts[-1])
    for _ in range(repeat):
        flags = 0
        for m in mods:
            flags |= _FLAGS[m]
            _post_key(_MOD_KEYCODES[m], True, flags)
        _post_key(code, True, flags)
        time.sleep(0.008)
        _post_key(code, False, flags)
        for m in reversed(mods):
            flags &= ~_FLAGS[m]
            _post_key(_MOD_KEYCODES[m], False, flags)
        time.sleep(0.015)
    return f"pressed {combo} x{repeat}"


def t_type(args):
    text = args["text"]
    delay = float(args.get("char_delay", 0.004))
    for ch in text:
        if ch == "\n":
            _post_key(36, True)
            _post_key(36, False)
        elif ch == "\t":
            _post_key(48, True)
            _post_key(48, False)
        else:
            units = ch.encode("utf-16-le")
            arr = (c_uint16 * (len(units) // 2)).from_buffer_copy(units)
            for down in (True, False):
                ev = CGEventCreateKeyboardEvent(_SRC, 0, down)
                CGEventKeyboardSetUnicodeString(ev, len(arr), arr)
                CGEventPost(0, ev)
                CFRelease(ev)
        time.sleep(delay)
    return f"typed {len(text)} chars"


# ---------------------------------------------------------------- apps ----
def _workspace():
    ws = _send(_objc.objc_getClass(b"NSWorkspace"), "sharedWorkspace")
    if not ws:
        raise RuntimeError("NSWorkspace unavailable")
    return ws


def t_frontmost_app(args):
    app = _send(_workspace(), "frontmostApplication")
    name = _nsstr(_send(app, "localizedName")) if app else None
    bid = _nsstr(_send(app, "bundleIdentifier")) if app else None
    return f"{name} ({bid})" if name else "unknown"


def t_list_apps(args):
    apps = _send(_workspace(), "runningApplications")
    n = _send(apps, "count", restype=c_ulong)
    names = []
    for i in range(n):
        a = _send(apps, "objectAtIndex:", c_ulong(i), argtypes=(c_ulong,))
        if _send(a, "activationPolicy", restype=c_long) == 0:  # regular apps
            names.append(_nsstr(_send(a, "localizedName")))
    return ", ".join(sorted(filter(None, names)))


def t_open_application(args):
    subprocess.run(["/usr/bin/open", "-a", args["name"]], check=True, capture_output=True, timeout=20)
    time.sleep(max(0.0, min(float(args.get("wait", 1.0)), 10.0)))
    return f"opened {args['name']}"


def t_open_url(args):
    url = args["url"]
    if not url.startswith(("http://", "https://")):
        raise ValueError("only http(s) URLs")
    subprocess.run(["/usr/bin/open", url], check=True, capture_output=True, timeout=20)
    return f"opened {url}"


def t_wait(args):
    s = max(0.0, min(float(args.get("seconds", 1)), 10.0))
    time.sleep(s)
    return f"waited {s}s"


def t_clipboard_read(args):
    return subprocess.run(["/usr/bin/pbpaste"], capture_output=True, text=True).stdout


def t_clipboard_write(args):
    subprocess.run(["/usr/bin/pbcopy"], input=args["text"], text=True, check=True)
    return "clipboard set"


def t_permissions(args):
    return json.dumps({
        "accessibility": bool(AXIsProcessTrusted()),
        "screen_recording": bool(CGPreflightScreenCaptureAccess()),
        "screen_locked": _screen_locked(),
        "screen_points": screen_points(),
        "version": SERVER_VERSION,
    })


# --------------------------------------------------------------- batch ----
def t_batch(args):
    out, done = [], 0
    actions = args.get("actions") or []
    if len(actions) > 50:
        raise ValueError("at most 50 actions per batch")
    for i, step in enumerate(actions):
        step = dict(step)
        name = step.pop("action", None)
        if name not in TOOLS or name == "batch":
            out.append({"type": "text", "text": f"step {i + 1}: unknown action {name!r}; stopped"})
            break
        try:
            res = TOOLS[name][0](step)
        except Exception as e:
            out.append({"type": "text", "text": f"step {i + 1} ({name}) failed: {e}; stopped"})
            break
        done += 1
        out.extend(res if isinstance(res, list) else [{"type": "text", "text": f"{i + 1}. {res}"}])
        time.sleep(float(args.get("pause", 0.05)))
    if args.get("screenshot", True) and done == len(actions):
        time.sleep(float(args.get("settle", SETTLE)))
        out.extend(t_screenshot({}))
    return out


# --------------------------------------------------------------- tools ----
XY = {"x": {"type": "number"}, "y": {"type": "number"}}
MODS = {"type": "array", "items": {"type": "string", "enum": ["cmd", "ctrl", "alt", "shift", "fn"]}}
AFTER = {"screenshot_after": {"type": "boolean", "description": "Return a fresh screenshot after the action"},
         "settle": {"type": "number", "description": f"Seconds to wait before that screenshot (default {SETTLE})"}}
ACTIONS = ("click", "move_mouse", "drag", "scroll", "type_text", "key", "open_application", "open_url")

TOOLS = {
    "screenshot": (t_screenshot, "Capture the main screen (JPEG). Later x/y coordinates refer to its pixels. "
                                 "The cursor is drawn as a red dot.",
                   {"max_width": {"type": "integer", "description": f"Max width, default {MAX_WIDTH}"},
                    "quality": {"type": "number", "description": f"JPEG quality 0-1, default {JPEG_QUALITY}"}}, []),
    "zoom": (t_zoom, "Full-resolution view of a region [x0,y0,x1,y1] of the last screenshot, to read small text.",
             {"region": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
              "max_width": {"type": "integer"}}, ["region"]),
    "click": (t_click, "Click at (x,y) screenshot pixels.",
              {**XY, "button": {"type": "string", "enum": ["left", "right", "middle"]},
               "clicks": {"type": "integer", "enum": [1, 2, 3]}, "modifiers": MODS}, ["x", "y"]),
    "move_mouse": (t_move, "Move the pointer to (x,y) screenshot pixels (hover).", XY, ["x", "y"]),
    "drag": (t_drag, "Drag from one point to another (screenshot pixels).",
             {"from_x": {"type": "number"}, "from_y": {"type": "number"}, "to_x": {"type": "number"},
              "to_y": {"type": "number"}, "button": {"type": "string", "enum": ["left", "right"]},
              "modifiers": MODS, "duration": {"type": "number"}},
             ["from_x", "from_y", "to_x", "to_y"]),
    "scroll": (t_scroll, "Scroll, optionally after moving the pointer to (x,y).",
               {**XY, "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "amount": {"type": "integer", "description": "Wheel ticks (3 lines each), default 3"}},
               ["direction"]),
    "type_text": (t_type, "Type text into the focused field (any Unicode; \\n presses Return, \\t Tab).",
                  {"text": {"type": "string"}, "char_delay": {"type": "number"}}, ["text"]),
    "key": (t_key, "Press a key or combo: 'return', 'esc', 'tab', 'cmd+c', 'cmd+shift+t', 'f5', 'up'... "
                   "Letters follow the current keyboard layout.",
            {"keys": {"type": "string"}, "repeat": {"type": "integer"}}, ["keys"]),
    "cursor_position": (t_cursor_position, "Current pointer position in screenshot pixels.", {}, []),
    "open_application": (t_open_application, "Open or focus an app by name (e.g. 'Safari', 'Finder').",
                         {"name": {"type": "string"}, "wait": {"type": "number"}}, ["name"]),
    "open_url": (t_open_url, "Open an http(s) URL in the default browser.", {"url": {"type": "string"}}, ["url"]),
    "frontmost_app": (t_frontmost_app, "Name and bundle id of the frontmost application.", {}, []),
    "list_apps": (t_list_apps, "Names of running apps with a Dock icon.", {}, []),
    "wait": (t_wait, "Wait up to 10 seconds.", {"seconds": {"type": "number"}}, []),
    "clipboard_read": (t_clipboard_read, "Read the clipboard text.", {}, []),
    "clipboard_write": (t_clipboard_write, "Set the clipboard text.", {"text": {"type": "string"}}, ["text"]),
    "check_permissions": (t_permissions, "Check Accessibility / Screen Recording permissions.", {}, []),
    "batch": (t_batch, "Run several actions in ONE call, then return a screenshot (default). Each item is "
                       "{\"action\": <tool name>, ...its arguments}, e.g. [{\"action\":\"click\",\"x\":10,\"y\":20},"
                       "{\"action\":\"type_text\",\"text\":\"hi\"},{\"action\":\"key\",\"keys\":\"return\"}]. "
                       "Stops at the first failing step. Prefer this when you can predict the next steps.",
              {"actions": {"type": "array", "items": {"type": "object"}},
               "screenshot": {"type": "boolean", "description": "Screenshot at the end, default true"},
               "settle": {"type": "number"}, "pause": {"type": "number", "description": "Seconds between steps"}},
              ["actions"]),
}
for _n in ACTIONS:
    TOOLS[_n][2].update(AFTER)


def _call(name, args):
    res = TOOLS[name][0](args)
    content = res if isinstance(res, list) else [{"type": "text", "text": str(res)}]
    if name in ACTIONS and args.get("screenshot_after"):
        time.sleep(float(args.get("settle", SETTLE)))
        content += t_screenshot({})
    return content


# ------------------------------------------------------------ JSON-RPC ----
def _write(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def _handle(req):
    method = req.get("method")
    if method == "initialize":
        return {
            "protocolVersion": req.get("params", {}).get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": "Control this Mac. Take a screenshot, then act with its pixel coordinates. "
                            "Use `batch` (or screenshot_after) to chain predictable steps in one call, "
                            "and `zoom` to read small text.",
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": d,
                           "inputSchema": {"type": "object", "properties": p, "required": r}}
                          for n, (_, d, p, r) in TOOLS.items()]}
    if method == "tools/call":
        params = req.get("params", {})
        name = params.get("name")
        if name not in TOOLS:
            return {"content": [{"type": "text", "text": f"Error: unknown tool {name}"}], "isError": True}
        try:
            return {"content": _call(name, params.get("arguments") or {}), "isError": False}
        except Exception as e:
            return {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True}
    if req.get("id") is None:
        return None  # notification
    raise NotImplementedError(method)


def main():
    _layout_map()  # warm up
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        rid = req.get("id")
        try:
            res = _handle(req)
            if rid is not None and res is not None:
                _write({"jsonrpc": "2.0", "id": rid, "result": res})
        except NotImplementedError as e:
            if rid is not None:
                _write({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {e}"}})
        except Exception as e:
            if rid is not None:
                _write({"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": str(e)}})


if __name__ == "__main__":
    main()

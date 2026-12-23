"""Bolokoni for Windows: MCP stdio server that lets an AI assistant control Windows.

Uses only the Python standard library and ctypes calls to the Win32 API:
user32, gdi32, kernel32, shell32. No third-party packages.

This module is a FIRST ITERATION written from a Mac: it has NOT been tested
on Windows. Expect rough edges — report any error so it can be fixed.

Covered so far: screenshot (BMP), click/move/drag/scroll (SendInput),
keyboard (SendInput + VkKeyScan), window listing (EnumWindows), open app
(ShellExecute), foreground window, clipboard, wait/status.
Tools not yet ported on Windows: find_elements, click_element, wait_for,
window actions, batch, list_apps, hotkey, zoom, cursor_position.
"""
from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import json
import subprocess
import sys
import time

from . import __version__ as SERVER_VERSION, i18n
from .agents import AGENT_TOOLS, INSTRUCTIONS as AGENT_INSTRUCTIONS, Coordinator, with_agent_tools  # noqa: E402
from .workflow import SequenceEngine  # noqa: E402

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
shell32 = ctypes.windll.shell32

# -------------------------------------------------------------- types -----
HWND = ctypes.wintypes.HWND
HDC = ctypes.wintypes.HDC
HBITMAP = ctypes.wintypes.HBITMAP
LPARAM = ctypes.wintypes.LPARAM
WPARAM = ctypes.wintypes.WPARAM
DWORD = ctypes.wintypes.DWORD
UINT = ctypes.wintypes.UINT
WORD = ctypes.wintypes.WORD
SHORT = ctypes.wintypes.SHORT
LONG = ctypes.wintypes.LONG
ULONG_PTR = ctypes.wintypes.ULONG_PTR


class POINT(ctypes.Structure):
    _fields_ = [("x", LONG), ("y", LONG)]


class RECT(ctypes.Structure):
    _fields_ = [("left", LONG), ("top", LONG), ("right", LONG), ("bottom", LONG)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", DWORD),
        ("biWidth", LONG),
        ("biHeight", LONG),
        ("biPlanes", WORD),
        ("biBitCount", WORD),
        ("biCompression", DWORD),
        ("biSizeImage", DWORD),
        ("biXPelsPerMeter", LONG),
        ("biYPelsPerMeter", LONG),
        ("biClrUsed", DWORD),
        ("biClrImportant", DWORD),
    ]


class BITMAPFILEHEADER(ctypes.Structure):
    _fields_ = [
        ("bfType", WORD),
        ("bfSize", DWORD),
        ("bfReserved1", WORD),
        ("bfReserved2", WORD),
        ("bfOffBits", DWORD),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", LONG),
        ("dy", LONG),
        ("mouseData", DWORD),
        ("dwFlags", DWORD),
        ("time", DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", WORD),
        ("wScan", WORD),
        ("dwFlags", DWORD),
        ("time", DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", DWORD),
        ("wParamL", WORD),
        ("wParamH", WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_input",)
    _fields_ = [("type", DWORD), ("_input", _INPUTUNION)]

# -------------------------------------------------------------- constants ---
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x0100
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

SW_SHOW = 5

CF_UNICODETEXT = 13

VK = {
    "back": 0x08, "tab": 0x09, "return": 0x0D, "enter": 0x0D,
    "shift": 0x10, "ctrl": 0x11, "control": 0x11, "alt": 0x12, "menu": 0x12,
    "capslock": 0x14, "escape": 0x1B, "space": 0x20,
    "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "insert": 0x2D, "delete": 0x2E,
    "lwin": 0x5B, "rwin": 0x5C, "apps": 0x5D,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74,
    "f6": 0x75, "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79,
    "f11": 0x7A, "f12": 0x7B,
    "numpad0": 0x60, "numpad1": 0x61, "numpad2": 0x62, "numpad3": 0x63,
    "numpad4": 0x64, "numpad5": 0x65, "numpad6": 0x66, "numpad7": 0x67,
    "numpad8": 0x68, "numpad9": 0x69,
}
for i in range(10):
    VK[str(i)] = 0x30 + i
for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    VK[c] = 0x41 + i

_WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, HWND, LPARAM)

# --------------------------------------------------------------- capture ----
def _screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)  # SM_CXSCREEN, SM_CYSCREEN


def t_screenshot(args):
    """Capture the primary screen as a BMP image (base64)."""
    w, h = _screen_size()
    hdc_screen = user32.GetDC(None)
    if not hdc_screen:
        raise RuntimeError("Cannot get screen DC")
    try:
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        if not hdc_mem:
            raise RuntimeError("Cannot create memory DC")
        try:
            hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
            if not hbmp:
                raise RuntimeError("Cannot create compatible bitmap")
            try:
                gdi32.SelectObject(hdc_mem, hbmp)
                if not gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, 0, 0, 0x00CC0020):  # SRCCOPY
                    raise RuntimeError("BitBlt failed")

                row_size = ((w * 24 + 31) // 32) * 4  # 24 bpp, row aligned to 4 bytes
                image_size = row_size * h
                bmi = BITMAPINFOHEADER()
                bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                bmi.biWidth = w
                bmi.biHeight = -h  # top-down
                bmi.biPlanes = 1
                bmi.biBitCount = 24
                bmi.biCompression = 0  # BI_RGB
                bmi.biSizeImage = image_size

                buf = ctypes.create_string_buffer(image_size)
                if not gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), 0):
                    raise RuntimeError("GetDIBits failed")

                fh = BITMAPFILEHEADER()
                fh.bfType = 0x4D42  # 'BM'
                fh.bfOffBits = ctypes.sizeof(BITMAPFILEHEADER) + ctypes.sizeof(BITMAPINFOHEADER)
                fh.bfSize = fh.bfOffBits + image_size

                header = ctypes.create_string_buffer(
                    ctypes.sizeof(BITMAPFILEHEADER) + ctypes.sizeof(BITMAPINFOHEADER)
                )
                ctypes.memmove(header, ctypes.byref(fh), ctypes.sizeof(BITMAPFILEHEADER))
                ctypes.memmove(
                    ctypes.addressof(header) + ctypes.sizeof(BITMAPFILEHEADER),
                    ctypes.byref(bmi),
                    ctypes.sizeof(BITMAPINFOHEADER),
                )

                data = header.raw + buf.raw
                b64 = base64.b64encode(data).decode()
            finally:
                gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc_mem)
        finally:
            user32.ReleaseDC(None, hdc_screen)
    except Exception:
        try:
            user32.ReleaseDC(None, hdc_screen)
        except Exception:
            pass
        raise

    return [
        {"type": "image", "data": b64, "mimeType": "image/bmp"},
        {"type": "text", "text": f"Screenshot {w}x{h} px (BMP). Coordinates are pixels of this screenshot. "
                                "Note: the Windows backend is a first iteration, not yet tested."},
    ]


def t_inspect(args):
    """Screenshot of the primary screen (BMP).  Element listing (find_elements)
    is not yet ported to the Windows backend, so this returns the image only."""
    max_w = int(args.get("max_width") or 1280)
    quality = int(args.get("quality") or 70)
    return t_screenshot({"max_width": max_w, "quality": quality})


# ---------------------------------------------------------------- input -----
def _send_input(inputs):
    n = len(inputs)
    arr = (INPUT * n)(*inputs)
    cb = ctypes.sizeof(INPUT)
    sent = user32.SendInput(n, arr, cb)
    if sent != n:
        raise RuntimeError(f"SendInput sent {sent}/{n} inputs")


def _mouse(flags, x=0, y=0, data=0):
    mi = MOUSEINPUT(dx=x, dy=y, mouseData=data, dwFlags=flags, time=0, dwExtraInfo=0)
    inp = INPUT(type=INPUT_MOUSE)
    inp._input.mi = mi
    _send_input([inp])


def _key_down(vk):
    scan = user32.MapVirtualKeyW(vk, 0)  # MAPVK_VK_TO_VSC
    ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=KEYEVENTF_SCANCODE, time=0, dwExtraInfo=0)
    inp = INPUT(type=INPUT_KEYBOARD)
    inp._input.ki = ki
    _send_input([inp])


def _key_up(vk):
    scan = user32.MapVirtualKeyW(vk, 0)
    ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
    inp = INPUT(type=INPUT_KEYBOARD)
    inp._input.ki = ki
    _send_input([inp])


def t_click(args):
    x = int(args["x"]); y = int(args["y"])
    button = args.get("button", "left")
    clicks = max(1, min(int(args.get("clicks", 1)), 3))
    mods = args.get("modifiers") or []

    sw, sh = _screen_size()
    ax = int(x * 65535 / max(sw - 1, 1))
    ay = int(y * 65535 / max(sh - 1, 1))

    down = {"left": MOUSEEVENTF_LEFTDOWN, "right": MOUSEEVENTF_RIGHTDOWN,
            "middle": MOUSEEVENTF_MIDDLEDOWN}[button]
    up = {"left": MOUSEEVENTF_LEFTUP, "right": MOUSEEVENTF_RIGHTUP,
          "middle": MOUSEEVENTF_MIDDLEUP}[button]

    for m in mods:
        vk = VK.get(str(m).lower())
        if vk is not None:
            _key_down(vk)

    _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, ax, ay)
    time.sleep(0.02)
    for _ in range(clicks):
        _mouse(down | MOUSEEVENTF_ABSOLUTE, ax, ay)
        time.sleep(0.01)
        _mouse(up | MOUSEEVENTF_ABSOLUTE, ax, ay)
        time.sleep(0.03)

    for m in reversed(mods):
        vk = VK.get(str(m).lower())
        if vk is not None:
            _key_up(vk)
    return f"{button} click x{clicks} at ({x},{y})"


def t_move(args):
    x = int(args["x"]); y = int(args["y"])
    sw, sh = _screen_size()
    ax = int(x * 65535 / max(sw - 1, 1))
    ay = int(y * 65535 / max(sh - 1, 1))
    _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, ax, ay)
    return f"moved to ({x},{y})"


def t_drag(args):
    x0, y0 = int(args["from_x"]), int(args["from_y"])
    x1, y1 = int(args["to_x"]), int(args["to_y"])
    sw, sh = _screen_size()
    ax0 = int(x0 * 65535 / max(sw - 1, 1)); ay0 = int(y0 * 65535 / max(sh - 1, 1))
    ax1 = int(x1 * 65535 / max(sw - 1, 1)); ay1 = int(y1 * 65535 / max(sh - 1, 1))
    _mouse(MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_ABSOLUTE, ax0, ay0)
    time.sleep(0.03)
    steps = max(8, int(max(abs(x1 - x0), abs(y1 - y0)) / 20))
    dur = float(args.get("duration", 0.3))
    for i in range(1, steps + 1):
        t = i / steps
        ax = int(ax0 + (ax1 - ax0) * t)
        ay = int(ay0 + (ay1 - ay0) * t)
        _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, ax, ay)
        time.sleep(dur / steps)
    _mouse(MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE, ax1, ay1)
    return f"dragged ({x0},{y0}) -> ({x1},{y1})"


def t_scroll(args):
    if "x" in args and "y" in args:
        t_move({"x": args["x"], "y": args["y"]})
        time.sleep(0.02)
    amount = max(1, min(int(args.get("amount", 3)), 50))
    direction = args.get("direction", "down")
    if direction in ("up", "down"):
        flags = MOUSEEVENTF_WHEEL
        delta = 120 if direction == "up" else -120
    else:
        flags = MOUSEEVENTF_HWHEEL
        delta = -120 if direction == "left" else 120
    for _ in range(amount):
        _mouse(flags, data=delta)
        time.sleep(0.012)
    return f"scrolled {direction} {amount}"


def t_type(args):
    text = args["text"]
    delay = float(args.get("char_delay", 0.004))
    for ch in text:
        if ch == "\n":
            _key_down(VK["return"]); _key_up(VK["return"])
        elif ch == "\t":
            _key_down(VK["tab"]); _key_up(VK["tab"])
        else:
            vk = user32.VkKeyScanW(ord(ch))
            if vk == -1:
                _key(0, ord(ch), KEYEVENTF_UNICODE)
            else:
                vk_code = vk & 0xFF
                shift = (vk >> 8) & 1
                if shift:
                    _key_down(VK["shift"])
                _key_down(vk_code)
                _key_up(vk_code)
                if shift:
                    _key_up(VK["shift"])
        time.sleep(delay)
    return f"typed {len(text)} chars"


def _key(vk, scan, flags):
    ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    inp = INPUT(type=INPUT_KEYBOARD)
    inp._input.ki = ki
    _send_input([inp])


def t_key(args):
    combo = args["keys"].strip()
    repeat = max(1, min(int(args.get("repeat", 1)), 100))
    parts = [p.strip() for p in combo.replace(" ", "").split("+")]
    if combo.endswith("++"):
        parts = parts[:-2] + ["+"]
    mods = []
    for p in parts[:-1]:
        vk = VK.get(p.lower())
        if vk is None:
            raise ValueError(f"unknown modifier {p!r}")
        mods.append(vk)
    last = parts[-1]
    vk = VK.get(last.lower())
    if vk is None and len(last) == 1:
        vk = user32.VkKeyScanW(ord(last)) & 0xFF
    if vk is None:
        raise ValueError(f"unknown key {last!r}")
    for _ in range(repeat):
        for m in mods:
            _key_down(m)
        _key_down(vk)
        _key_up(vk)
        for m in reversed(mods):
            _key_up(m)
        time.sleep(0.015)
    return f"pressed {combo} x{repeat}"


# ---------------------------------------------------------------- apps -----
def t_frontmost_app(args):
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return "unknown"
    length = user32.GetWindowTextLengthW(hwnd)
    title = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, title, length + 1)
    pid = DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return f"{title.value} (pid {pid.value})"


def _enum_windows_callback(hwnd, lParam):
    windows = ctypes.cast(lParam, ctypes.POINTER(ctypes.py_object)).contents.value
    if user32.IsWindowVisible(hwnd):
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            title = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title, length + 1)
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            windows.append({"hwnd": hwnd, "title": title.value, "class": cls.value})
    return True


def t_list_windows(args):
    windows = []
    proc = _WNDENUMPROC(_enum_windows_callback)
    user32.EnumWindows(
        proc, ctypes.cast(ctypes.pointer(ctypes.py_object(windows)), LPARAM)
    )
    lines = [f"{w['title']} ({w['class']})" for w in windows]
    return "\n".join(lines) or "no window is open"


def t_open_application(args):
    name = args["name"]
    wait = float(args.get("wait", 0.5))
    hinst = shell32.ShellExecuteW(None, "open", name, None, None, SW_SHOW)
    if int(hinst) <= 32:
        raise ValueError(f"cannot open {name!r}")
    time.sleep(max(0.0, min(wait, 10.0)))
    return f"opened {name}."


def t_wait(args):
    s = max(0.0, min(float(args.get("seconds", 1)), 10.0))
    time.sleep(s)
    return f"waited {s}s"


# ------------------------------------------------------------- clipboard --
def t_clipboard_read(args):
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        locked = kernel32.GlobalLock(handle)
        if not locked:
            return ""
        try:
            size = kernel32.GlobalSize(handle)
            return ctypes.string_at(locked, size).decode("utf-16-le", "replace")
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def t_clipboard_write(args):
    text = args["text"]
    if not user32.OpenClipboard(None):
        raise RuntimeError("Cannot open clipboard")
    try:
        user32.EmptyClipboard()
        encoded = text.encode("utf-16-le") + b"\0\0"
        handle = kernel32.GlobalAlloc(0x0042, len(encoded))  # GMEM_MOVEABLE | ZEROINIT
        if not handle:
            raise RuntimeError("GlobalAlloc failed")
        locked = kernel32.GlobalLock(handle)
        try:
            ctypes.memmove(locked, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(handle)
        user32.SetClipboardData(CF_UNICODETEXT, handle)
    finally:
        user32.CloseClipboard()
    return "clipboard set"


# --------------------------------------------------------------- status -----
def t_status(args):
    w, h = _screen_size()
    return json.dumps({
        "platform": "win32",
        "accessibility": True,   # Windows UI Automation is available by default
        "screen_recording": True,
        "screen_locked": False,
        "screen_points": [w, h],
        "version": SERVER_VERSION,
    })


def t_run_sequence(args):
    """Execute a sequence of desktop actions with intelligence between steps.

    Each step: {
        "action": <tool name>,                    # required
        "args": {…},                              # tool arguments
        "wait_for": {"name":…, "role":…, "app":…, "timeout": sec},
        "if_element": {"name":…, "role":…, "app":…, "timeout": sec},
        "repeat": N,                              # repeat this step N times
        "pause": sec,                             # wait after the step
        "screenshot_after": true,                 # screenshot after the step
        "on_error": "stop" | "continue",          # default: stop
    }
    """
    sequence = args.get("sequence")
    if not isinstance(sequence, list) or not sequence:
        raise ValueError("'sequence' must be a non-empty list of steps")
    if len(sequence) > 50:
        raise ValueError("50 steps at most.")

    def executor(name, tool_args):
        # _call raises on error and returns the content list directly.
        return _call(name, tool_args)

    eng = SequenceEngine(executor)
    results = eng.run(sequence)
    out = []
    for r in results:
        if r.skipped:
            out.append({"type": "text", "text": f"{r.index}. [skipped] {r.action}"})
        elif r.ok:
            out.append({"type": "text", "text": f"{r.index}. [ok] {r.action}"})
        else:
            out.append({"type": "text", "text": f"{r.index}. [fail] {r.action}: {r.error}"})
    out.append({"type": "text", "text": eng.summary()})
    return out


# --------------------------------------------------------------- tools -----
_S = {"type": "string"}
N = {"type": "number"}
I = {"type": "integer"}
B = {"type": "boolean"}
MODS = {"type": "array", "items": {"type": "string"}}

AFTER = {
    "screenshot_after": {"type": "boolean", "description": "Return a fresh screenshot after the action"},
    "settle": {"type": "number", "description": "Seconds to wait before that screenshot"},
}

NOT_YET = "not yet implemented on the Windows backend."

TOOLS = {
    "screenshot": (t_screenshot, "Capture the primary screen as a BMP image (base64). Windows backend: first iteration.",
                   {}, [], True, False),
    "inspect": (t_inspect, "Screenshot of the primary screen (BMP). Element listing (find_elements) is not yet ported to Windows.",
                {}, [], True, False),
    "click": (t_click, "Click at (x,y) screen pixels.",
              {"x": N, "y": N, "button": {"type": "string", "enum": ["left", "right", "middle"]},
               "clicks": I, "modifiers": MODS}, ["x", "y"], False, True),
    "move_mouse": (t_move, "Move the pointer to (x,y) screen pixels.", {"x": N, "y": N}, ["x", "y"], False, True),
    "drag": (t_drag, "Drag from one point to another (screen pixels).",
             {"from_x": N, "from_y": N, "to_x": N, "to_y": N,
              "button": {"type": "string", "enum": ["left", "right"]},
              "modifiers": MODS, "duration": N},
             ["from_x", "from_y", "to_x", "to_y"], False, True),
    "scroll": (t_scroll, "Scroll up/down/left/right.",
               {"x": N, "y": N, "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "amount": I}, [], False, True),
    "type_text": (t_type, "Type text into the focused field.",
                  {"text": _S, "char_delay": N}, ["text"], False, True),
    "key": (t_key, "Press a key or combo: 'return', 'esc', 'tab', 'ctrl+c', 'f5'...",
            {"keys": _S, "repeat": I}, ["keys"], False, True),
    "cursor_position": (lambda a: "cursor_position: " + NOT_YET, "Not available on Windows yet.", {}, [], True, False),
    "open_application": (t_open_application, "Open or focus an application by name.", {"name": _S}, ["name"], False, True),
    "open_url": (lambda a: subprocess.run(["cmd", "/c", "start", a["url"]], check=True).returncode or f"opened {a['url']}",
                 "Open a web address in the default browser.", {"url": _S}, ["url"], False, True),
    "find_elements": (lambda a: "find_elements: " + NOT_YET, "Not available on Windows yet.", {}, [], True, False),
    "click_element": (lambda a: "click_element: " + NOT_YET, "Not available on Windows yet.", {}, [], False, True),
    "wait_for": (lambda a: "wait_for: " + NOT_YET, "Not available on Windows yet.", {}, [], True, True),
    "list_windows": (t_list_windows, "List open windows as text.", {}, [], True, False),
    "window": (lambda a: "window actions: " + NOT_YET, "Not available on Windows yet.", {}, [], False, True),
    "frontmost_app": (t_frontmost_app, "Name and PID of the foreground window.", {}, [], True, False),
    "list_apps": (lambda a: "list_apps: " + NOT_YET, "Not available on Windows yet.", {}, [], True, False),
    "wait": (t_wait, "Wait up to 10 seconds.", {"seconds": N}, [], True, True),
    "clipboard_read": (t_clipboard_read, "Read the clipboard text.", {}, [], True, False),
    "clipboard_write": (t_clipboard_write, "Set the clipboard text.", {"text": _S}, ["text"], False, False),
    "check_permissions": (t_status, "Check session state (Windows reports permissions as available).", {}, [], True, False),
    "status": (t_status, "Session state: platform, screen size, server version.", {}, [], True, False),
    "batch": (lambda a: "batch: " + NOT_YET, "Not available on Windows yet.", {}, [], False, True),
    "run_sequence": (t_run_sequence, "Execute a sequence of desktop actions with intelligence between steps: "
                                     "wait for elements before acting, skip missing ones, repeat, pause, "
                                     "and screenshot after each step. Each step is "
                                     "{\"action\": <tool>, \"args\": {...}, \"wait_for\": {...}, "
                                     "\"if_element\": {...}, \"repeat\": N, \"pause\": sec, "
                                     "\"screenshot_after\": bool, \"on_error\": \"stop\"|\"continue\"}.",
                     {"sequence": {"type": "array", "items": {"type": "object"}}}, ["sequence"], False, True),
}


def _tool_schema(name):
    fn, desc, props, req, ro, after = TOOLS[name]
    p = dict(props)
    if after:
        p.update(AFTER)
    return {
        "name": name,
        "description": desc,
        "inputSchema": {"type": "object", "properties": p, "required": req},
        "annotations": {"readOnlyHint": ro, "destructiveHint": not ro},
    }


def _call(name, args):
    fn, desc, props, req, ro, after = TOOLS[name]
    missing = [r for r in req if r not in args]
    if missing:
        raise ValueError("Missing: " + ", ".join(missing))
    res = fn(args)
    content = res if isinstance(res, list) else [{"type": "text", "text": str(res)}]
    if after and args.get("screenshot_after"):
        time.sleep(float(args.get("settle", 0.3)))
        content += t_screenshot({})
    return content


COORD = Coordinator()  # coordinates are screen pixels: nothing to remember for each agent


# ------------------------------------------------------------ JSON-RPC -----
def _write(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main():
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
            method = req.get("method")
            if method == "initialize":
                COORD.hello(req.get("params"))
                res = {
                    "protocolVersion": req.get("params", {}).get("protocolVersion", "2025-06-18"),
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "bolokoni", "version": SERVER_VERSION},
                    "instructions": "Control this Windows computer. Use screenshot, click, move_mouse, drag, scroll, "
                                    "type_text, key, open_application, open_url, list_windows, frontmost_app, "
                                    "clipboard_read/write, wait. The Windows backend is a first iteration." + AGENT_INSTRUCTIONS + i18n.instructions(),
                }
            elif method == "ping":
                res = {}
            elif method == "tools/list":
                res = {"tools": with_agent_tools([_tool_schema(n) for n in TOOLS])}
            elif method == "tools/call":
                params = req.get("params", {})
                name = params.get("name")
                if name not in TOOLS and name not in AGENT_TOOLS:
                    res = {"content": [{"type": "text", "text": f"Error: unknown tool {name}"}], "isError": True}
                else:
                    try:
                        res = {"content": COORD.call(name, params.get("arguments") or {}, lambda a: _call(name, a)), "isError": False}
                    except Exception as e:
                        res = {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True}
            else:
                raise NotImplementedError(method)
            if rid is not None:
                _write({"jsonrpc": "2.0", "id": rid, "result": res})
        except NotImplementedError as e:
            if rid is not None:
                _write({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {e}"}})
        except Exception as e:
            if rid is not None:
                _write({"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": str(e)}})


if __name__ == "__main__":
    main()

"""Windows itself, through ctypes: screen, pointer, keyboard, windows, clipboard, Start menu and UI Automation.

Every call here is a public one of Windows 10 and later. Positions are real pixels.
"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import POINTER, Structure, Union, byref, c_double, c_int, c_long, c_longlong, c_short, c_size_t, c_ubyte, c_uint, c_ulong, c_ushort, c_void_p, c_wchar_p, sizeof
from ctypes import wintypes as W

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
gdiplus = ctypes.WinDLL("gdiplus")
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
version = ctypes.WinDLL("version")
ole32 = ctypes.WinDLL("ole32")
oleaut32 = ctypes.WinDLL("oleaut32")
oleacc = ctypes.WinDLL("oleacc")
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

ENUM = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
P = c_void_p


def _declare(dll, table):
    """name: (result, arguments...). Without this, ctypes cuts handles to 32 bits."""
    for name, (result, *args) in table.items():
        f = getattr(dll, name, None) if hasattr(dll, name) else None
        if f is not None:
            f.restype, f.argtypes = result, args


class GUID(Structure):
    _fields_ = [("a", c_ulong), ("b", c_ushort), ("c", c_ushort), ("d", c_ubyte * 8)]

    def __init__(self, text=None):
        super().__init__()
        if text:
            ole32.CLSIDFromString("{" + text + "}", byref(self))


class POINT(Structure):
    _fields_ = [("x", c_long), ("y", c_long)]


class RECT(Structure):
    _fields_ = [("left", c_long), ("top", c_long), ("right", c_long), ("bottom", c_long)]

    def box(self):
        return self.left, self.top, self.right - self.left, self.bottom - self.top


class MouseInput(Structure):
    _fields_ = [("dx", c_long), ("dy", c_long), ("data", c_ulong), ("flags", c_ulong), ("time", c_ulong), ("extra", c_size_t)]


class KeyInput(Structure):
    _fields_ = [("vk", c_ushort), ("scan", c_ushort), ("flags", c_ulong), ("time", c_ulong), ("extra", c_size_t)]


class _Either(Union):
    _fields_ = [("mouse", MouseInput), ("key", KeyInput)]


class Input(Structure):
    _anonymous_ = ("u",)
    _fields_ = [("kind", c_ulong), ("u", _Either)]


class GuiInfo(Structure):
    _fields_ = [("size", c_ulong), ("flags", c_ulong), ("active", W.HWND), ("focus", W.HWND), ("capture", W.HWND), ("menu", W.HWND),
                ("moving", W.HWND), ("caret", W.HWND), ("rect", RECT)]


class MonitorInfo(Structure):
    _fields_ = [("size", c_ulong), ("screen", RECT), ("work", RECT), ("flags", c_ulong)]


class ShellExecuteInfo(Structure):
    _fields_ = [("size", c_ulong), ("mask", c_ulong), ("hwnd", W.HWND), ("verb", c_wchar_p), ("file", c_wchar_p), ("parameters", c_wchar_p),
                ("directory", c_wchar_p), ("show", c_int), ("instance", P), ("ids", P), ("cls", c_wchar_p), ("key", P), ("hotkey", c_ulong),
                ("icon", P), ("process", P)]


class Variant(Structure):
    _fields_ = [("kind", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort), ("value", c_longlong), ("more", c_longlong)]


_declare(ole32, {"CLSIDFromString": (c_long, c_wchar_p, P), "CoInitializeEx": (c_long, P, c_ulong), "CoUninitialize": (None,),
                 "CoCreateInstance": (c_long, P, P, c_ulong, P, P), "CoTaskMemFree": (None, P),
                 "CreateStreamOnHGlobal": (c_long, P, W.BOOL, P), "GetHGlobalFromStream": (c_long, P, P)})
_declare(oleaut32, {"SysStringLen": (c_uint, P), "SysFreeString": (None, P), "VariantClear": (c_long, P),
                    "SafeArrayGetUBound": (c_long, P, c_uint, P), "SafeArrayAccessData": (c_long, P, P), "SafeArrayUnaccessData": (c_long, P),
                    "SafeArrayDestroy": (c_long, P)})
_declare(oleacc, {"ObjectFromLresult": (c_long, c_size_t, P, W.WPARAM, P)})
_declare(user32, {
    "SetProcessDpiAwarenessContext": (W.BOOL, P), "GetSystemMetrics": (c_int, c_int),
    "GetDC": (P, W.HWND), "ReleaseDC": (c_int, W.HWND, P), "FillRect": (c_int, P, P, P), "FrameRect": (c_int, P, P, P),
    "GetCursorPos": (W.BOOL, P), "SetCursorPos": (W.BOOL, c_int, c_int), "SendInput": (c_uint, c_uint, P, c_int),
    "VkKeyScanExW": (c_short, ctypes.c_wchar, P), "MapVirtualKeyExW": (c_uint, c_uint, c_uint, P), "ToUnicodeEx": (c_int, c_uint, c_uint, P, P, c_int, c_uint, P), "GetKeyState": (c_short, c_int),
    "GetKeyboardLayout": (P, c_ulong),
    "GetForegroundWindow": (W.HWND,), "SetForegroundWindow": (W.BOOL, W.HWND), "BringWindowToTop": (W.BOOL, W.HWND),
    "AllowSetForegroundWindow": (W.BOOL, c_ulong), "AttachThreadInput": (W.BOOL, c_ulong, c_ulong, W.BOOL),
    "GetWindowThreadProcessId": (c_ulong, W.HWND, P), "GetAncestor": (W.HWND, W.HWND, c_uint), "GetLastActivePopup": (W.HWND, W.HWND),
    "GetWindow": (W.HWND, W.HWND, c_uint), "WindowFromPoint": (W.HWND, POINT), "EnumWindows": (W.BOOL, ENUM, W.LPARAM),
    "EnumChildWindows": (W.BOOL, W.HWND, ENUM, W.LPARAM), "FindWindowW": (W.HWND, c_wchar_p, c_wchar_p),
    "FindWindowExW": (W.HWND, W.HWND, W.HWND, c_wchar_p, c_wchar_p), "GetShellWindow": (W.HWND,), "GetDesktopWindow": (W.HWND,),
    "SwitchToThisWindow": (None, W.HWND, W.BOOL), "IsWindow": (W.BOOL, W.HWND), "IsWindowVisible": (W.BOOL, W.HWND), "IsWindowEnabled": (W.BOOL, W.HWND), "IsIconic": (W.BOOL, W.HWND),
    "IsZoomed": (W.BOOL, W.HWND), "IsHungAppWindow": (W.BOOL, W.HWND), "GetWindowTextW": (c_int, W.HWND, P, c_int),
    "InternalGetWindowText": (c_int, W.HWND, P, c_int), "GetClassNameW": (c_int, W.HWND, P, c_int),
    "GetWindowLongPtrW": (c_size_t, W.HWND, c_int), "GetWindowRect": (W.BOOL, W.HWND, P), "ShowWindowAsync": (W.BOOL, W.HWND, c_int),
    "SetWindowPos": (W.BOOL, W.HWND, W.HWND, c_int, c_int, c_int, c_int, c_uint), "PostMessageW": (W.BOOL, W.HWND, c_uint, W.WPARAM, W.LPARAM),
    "MonitorFromWindow": (P, W.HWND, c_ulong), "MonitorFromPoint": (P, POINT, c_ulong), "GetMonitorInfoW": (W.BOOL, P, P), "GetGUIThreadInfo": (W.BOOL, c_ulong, P),
    "ClientToScreen": (W.BOOL, W.HWND, P), "OpenClipboard": (W.BOOL, W.HWND), "CloseClipboard": (W.BOOL,), "EmptyClipboard": (W.BOOL,),
    "GetClipboardData": (P, c_uint), "SetClipboardData": (P, c_uint, P), "IsClipboardFormatAvailable": (W.BOOL, c_uint),
    "CreateWindowExW": (W.HWND, c_ulong, c_wchar_p, c_wchar_p, c_ulong, c_int, c_int, c_int, c_int, W.HWND, P, P, P), "DestroyWindow": (W.BOOL, W.HWND),
    "SendMessageTimeoutW": (c_size_t, W.HWND, c_uint, W.WPARAM, W.LPARAM, c_uint, c_uint, P), "PeekMessageW": (W.BOOL, P, W.HWND, c_uint, c_uint, c_uint), "DispatchMessageW": (c_size_t, P),
    "OpenInputDesktop": (P, c_ulong, W.BOOL, c_ulong), "CloseDesktop": (W.BOOL, P), "GetUserObjectInformationW": (W.BOOL, P, c_int, P, c_ulong, P)})
_declare(gdi32, {
    "CreateCompatibleDC": (P, P), "CreateCompatibleBitmap": (P, P, c_int, c_int), "SelectObject": (P, P, P), "DeleteObject": (W.BOOL, P),
    "DeleteDC": (W.BOOL, P), "BitBlt": (W.BOOL, P, c_int, c_int, c_int, c_int, P, c_int, c_int, c_ulong),
    "StretchBlt": (W.BOOL, P, c_int, c_int, c_int, c_int, P, c_int, c_int, c_int, c_int, c_ulong), "SetStretchBltMode": (c_int, P, c_int),
    "SetBrushOrgEx": (W.BOOL, P, c_int, c_int, P), "CreateSolidBrush": (P, c_ulong), "Ellipse": (W.BOOL, P, c_int, c_int, c_int, c_int),
    "CreatePen": (P, c_int, c_int, c_ulong), "SetTextColor": (c_ulong, P, c_ulong), "SetBkColor": (c_ulong, P, c_ulong),
    "TextOutW": (W.BOOL, P, c_int, c_int, c_wchar_p, c_int), "GetStockObject": (P, c_int), "GdiFlush": (W.BOOL,)})
_declare(gdiplus, {"GdiplusStartup": (c_int, P, P, P), "GdipCreateBitmapFromHBITMAP": (c_int, P, P, P), "GdipDisposeImage": (c_int, P),
                   "GdipSaveImageToStream": (c_int, P, P, P, P)})
_declare(kernel32, {
    "OpenProcess": (P, c_ulong, W.BOOL, c_ulong), "CloseHandle": (W.BOOL, P), "GetCurrentProcess": (P,), "GetCurrentThreadId": (c_ulong,),
    "QueryFullProcessImageNameW": (W.BOOL, P, c_ulong, P, P), "GlobalAlloc": (P, c_uint, c_size_t), "GlobalLock": (P, P),
    "GlobalUnlock": (W.BOOL, P), "GlobalSize": (c_size_t, P), "GlobalFree": (P, P)})
_declare(advapi32, {"OpenProcessToken": (W.BOOL, P, c_ulong, P), "GetTokenInformation": (W.BOOL, P, c_int, P, c_ulong, P),
                    "GetSidSubAuthority": (POINTER(c_ulong), P, c_ulong), "GetSidSubAuthorityCount": (POINTER(c_ubyte), P)})
_declare(dwmapi, {"DwmGetWindowAttribute": (c_long, W.HWND, c_ulong, P, c_ulong)})
_declare(version, {"GetFileVersionInfoSizeW": (c_ulong, c_wchar_p, P), "GetFileVersionInfoW": (W.BOOL, c_wchar_p, c_ulong, c_ulong, P),
                   "VerQueryValueW": (W.BOOL, P, c_wchar_p, P, P)})
_declare(shell32, {"ShellExecuteExW": (W.BOOL, P), "IsUserAnAdmin": (W.BOOL,), "SHCreateItemFromParsingName": (c_long, c_wchar_p, P, P, P)})


def real_pixels():
    """Ask for real pixels: without this, Windows gives false positions as soon as the display is scaled."""
    if not (hasattr(user32, "SetProcessDpiAwarenessContext") and user32.SetProcessDpiAwarenessContext(P(-4))):  # per monitor, version 2
        user32.SetProcessDPIAware()


def short_sleeps():
    """Let sleeps of a few milliseconds last that long, and not up to 16 ms: movements are smooth and typing is regular."""
    ctypes.WinDLL("winmm").timeBeginPeriod(1)


def screen_size():
    """Real pixels of the main screen."""
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def animated():
    """False if the user turned the animation effects off."""
    on = W.BOOL(1)
    user32.SystemParametersInfoW(0x1042, 0, byref(on), 0)
    return bool(on.value)


def display_scale():
    """How much larger the main screen shows things: 1.5 for 150 %."""
    dpi = c_uint(96)
    try:
        ctypes.WinDLL("shcore").GetDpiForMonitor(P(user32.MonitorFromPoint(POINT(0, 0), 1)), 0, byref(dpi), byref(c_uint()))
    except (OSError, AttributeError):  # Windows 7 and 8
        pass
    return round(dpi.value / 96, 2)


# --------------------------------------------------------------- images ----
class _Startup(Structure):
    _fields_ = [("version", c_uint), ("callback", P), ("no_thread", W.BOOL), ("no_codecs", W.BOOL)]


_gdiplus = None


def start_gdiplus():
    global _gdiplus
    if _gdiplus is None:
        token = c_size_t()
        if gdiplus.GdiplusStartup(byref(token), byref(_Startup(1, None, False, False)), None):
            raise RuntimeError("GDI+ does not start")
        _gdiplus = token


def _jpeg(bitmap, quality):
    start_gdiplus()
    picture, stream, memory, size = P(), P(), P(), c_longlong()
    if gdiplus.GdipCreateBitmapFromHBITMAP(bitmap, None, byref(picture)):
        raise RuntimeError("the image cannot be read")
    try:
        ole32.CreateStreamOnHGlobal(None, True, byref(stream))
        stream = Com(stream.value)
        value = c_long(max(10, min(100, round(quality * 100))))
        # EncoderParameters: a count, then on a multiple of 8 a GUID, two numbers and a pointer
        head = (c_ubyte * 40)()
        ctypes.memmove(head, byref(c_uint(1)), 4)
        ctypes.memmove(byref(head, 8), byref(GUID("1D5BE4B5-FA4A-452D-9CDD-5DB35105E7EB")), 16)
        ctypes.memmove(byref(head, 24), byref((c_ulong * 2)(1, 4)), 8)
        ctypes.memmove(byref(head, 32), byref(P(ctypes.addressof(value))), sizeof(P))
        if gdiplus.GdipSaveImageToStream(picture, stream.at, byref(GUID("557CF401-1A04-11D3-9A73-0000F81EF32E")), head):
            raise RuntimeError("the image cannot be written")
        stream.do(5, (c_longlong, c_ulong, P), 0, 2, byref(size))  # Seek to the end
        ole32.GetHGlobalFromStream(stream.at, byref(memory))
        try:
            return ctypes.string_at(kernel32.GlobalLock(memory), size.value)
        finally:
            kernel32.GlobalUnlock(memory)
    finally:
        gdiplus.GdipDisposeImage(picture)


def capture(x, y, w, h, out_w, out_h, quality, dot=None, boxes=()):
    """JPEG of a part of the screen, brought to out_w x out_h. dot: a red mark there; boxes: numbered frames."""
    sx, sy = out_w / w, out_h / h
    screen = user32.GetDC(None)
    first, last = gdi32.CreateCompatibleDC(screen), gdi32.CreateCompatibleDC(screen)
    whole, small = gdi32.CreateCompatibleBitmap(screen, w, h), gdi32.CreateCompatibleBitmap(screen, out_w, out_h)
    old = gdi32.SelectObject(first, whole), gdi32.SelectObject(last, small)
    red, tools = 0x3030E8, []  # 0xBBGGRR
    try:
        if not gdi32.BitBlt(first, 0, 0, w, h, screen, x, y, 0x00CC0020):
            raise RuntimeError("Windows gives no image of the screen: the session is locked, or a permission is being asked for")
        gdi32.SetStretchBltMode(last, 4)  # HALFTONE: the average of the pixels
        gdi32.SetBrushOrgEx(last, 0, 0, None)
        gdi32.StretchBlt(last, 0, 0, out_w, out_h, first, 0, 0, w, h, 0x00CC0020)
        if boxes:
            brush, font = gdi32.CreateSolidBrush(red), gdi32.SelectObject(last, gdi32.GetStockObject(17))
            tools.append(brush)
            gdi32.SetTextColor(last, 0xFFFFFF)
            gdi32.SetBkColor(last, red)
            for n, (bx, by, bw, bh) in enumerate(boxes):
                left, top = round((bx - x) * sx), round((by - y) * sy)
                right, bottom = round((bx + bw - x) * sx), round((by + bh - y) * sy)
                for i in (0, 1):
                    user32.FrameRect(last, byref(RECT(left - i, top - i, right + i, bottom + i)), brush)
                gdi32.TextOutW(last, max(0, left), max(0, top - 13), str(n + 1), len(str(n + 1)))
            gdi32.SelectObject(last, font)
        if dot:
            cx, cy = round((dot[0] - x) * sx), round((dot[1] - y) * sy)
            tools += [gdi32.CreateSolidBrush(red), gdi32.CreatePen(0, 1, 0xFFFFFF)]
            was = gdi32.SelectObject(last, tools[-2]), gdi32.SelectObject(last, tools[-1])
            gdi32.Ellipse(last, cx - 5, cy - 5, cx + 6, cy + 6)
            for one in was:
                gdi32.SelectObject(last, one)
        gdi32.GdiFlush()
        gdi32.SelectObject(last, old[1])  # the encoder needs it out of its context
        return _jpeg(small, quality)
    finally:
        gdi32.SelectObject(first, old[0])
        gdi32.SelectObject(last, old[1])
        for one in tools + [whole, small]:
            gdi32.DeleteObject(one)
        gdi32.DeleteDC(first)
        gdi32.DeleteDC(last)
        user32.ReleaseDC(None, screen)


# ------------------------------------------------------ pointer and keys ----
_down = {}   # what is held by Bolokoni, and how to let it go: {name: Input}
BUTTONS = {"left": (0x02, 0x04), "right": (0x08, 0x10), "middle": (0x20, 0x40)}
EXTENDED = {*range(0x21, 0x29), 0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F, 0x90, 0xA3, 0xA5, *range(0xA6, 0xB8)}


def _send(*inputs):
    array = (Input * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), array, sizeof(Input)) != len(inputs):
        raise RuntimeError("Windows refused the action: the session is locked, or it is asking for a permission")


def _mouse(flags, dx=0, dy=0, data=0):
    return Input(0, _Either(mouse=MouseInput(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)))


def _key(vk, scan, flags):
    return Input(1, _Either(key=KeyInput(vk, scan, flags, 0, 0)))


def cursor():
    p = POINT()
    user32.GetCursorPos(byref(p))
    return p.x, p.y


def _to(x, y, flags=0):
    """Go to the middle of a real pixel, and do something with a button there in the same event."""
    vx, vy, vw, vh = (user32.GetSystemMetrics(n) for n in (76, 77, 78, 79))  # all the screens
    return _mouse(0x0001 | 0x8000 | 0x4000 | flags, ((x - vx) * 65536 + 32768) // vw, ((y - vy) * 65536 + 32768) // vh)


def move(x, y):
    """Move the pointer to a real pixel, exactly."""
    _send(_to(x, y))
    if cursor() != (x, y):
        user32.SetCursorPos(x, y)


def button(name, down, at=None):
    """at: the real pixel where the pointer was put. If the user has touched the mouse since, it goes back there at the same instant."""
    if user32.GetSystemMetrics(23):  # the user has exchanged the buttons
        name = {"left": "right", "right": "left"}.get(name, name)
    press, release = BUTTONS[name]
    if down:
        _down["button " + name] = _mouse(release)
    else:
        _down.pop("button " + name, None)
    flags = press if down else release
    _send(_to(*at, flags) if at and cursor() != tuple(at) else _mouse(flags))


def wheel(amount, sideways=False):
    _send(_mouse(0x1000 if sideways else 0x0800, data=amount))


def layout():
    """Keyboard layout of the window in front."""
    return user32.GetKeyboardLayout(user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None))


def key(vk, down):
    flags = (1 if vk in EXTENDED else 0) | (0 if down else 2)
    scan = user32.MapVirtualKeyExW(vk, 0, layout())
    if down:
        _down[vk] = _key(vk, scan, flags | 2)
    else:
        _down.pop(vk, None)
    _send(_key(vk, scan, flags))


_keys = {}


def _key_of(c):
    """(key, with Shift) of a character that the keyboard in use has, or None."""
    board = layout()
    if (board or 0) & 0x3FF in (0x04, 0x11, 0x12) or user32.GetKeyState(0x14) & 1:  # Chinese, Japanese, Korean; capitals locked
        return None
    if (board, c) not in _keys:
        vk, level = vk_of_char(c)
        if vk is not None and level in (0, 1):
            held, out = (c_ubyte * 256)(), ctypes.create_unicode_buffer(8)
            held[0x10] = 0x80 * level
            if user32.ToUnicodeEx(vk, user32.MapVirtualKeyExW(vk, 0, board), held, out, 8, 4, board) != 1 or out.value != c:  # an accent that waits for its letter
                vk = None
        _keys[board, c] = (vk, level) if vk is not None and level in (0, 1) else None
    return _keys[board, c]


def same_key(a, b):
    """The same letter, or one that a late application could take for it: the other one of its key, or, without a key, any other."""
    one, two = _key_of(a), _key_of(b)
    return a == b or (one[0] == two[0] if one and two else not one and not two)


def many_lines():
    """Is the field in use known to hold several lines? Only the usual text boxes of Windows can tell."""
    info = keyboard()
    return bool(info and info.focus) and "edit" in class_of(info.focus).lower() and bool(user32.GetWindowLongPtrW(info.focus, -16) & 4)


def character(c):
    """One character of any script: with its key if the keyboard has one, as a hand does, or else the character alone."""
    known = _key_of(c)
    if known:
        vk, shift = known
        scan = user32.MapVirtualKeyExW(vk, 0, layout())
        stroke = [_key(vk, scan, 0), _key(vk, scan, 2)]
        _send(*([_key(0x10, 0x2A, 0)] + stroke + [_key(0x10, 0x2A, 2)] if shift else stroke))
        return
    raw = c.encode("utf-16-le")
    units = [raw[i] | raw[i + 1] << 8 for i in range(0, len(raw), 2)]
    _send(*[_key(0, u, 4 | up) for up in (0, 2) for u in units] if len(units) == 1 else [_key(0, u, 4 | up) for u in units for up in (0, 2)])


def vk_of_char(c):
    """(key, modifiers) of a character on the layout in use: 1 Shift, 2 Ctrl, 4 Alt. (None, 0) if it has none."""
    code = user32.VkKeyScanExW(c, layout())
    return (None, 0) if code == -1 else (code & 0xFF, code >> 8 & 0xFF)


def let_go():
    """Release what an interrupted action was holding."""
    while _down:
        _name, up = _down.popitem()
        try:
            _send(up)
        except RuntimeError:
            pass


# -------------------------------------------------------------- windows ----
def _words(call, hwnd, size=512):
    buf = ctypes.create_unicode_buffer(size)
    call(hwnd, buf, size)
    return buf.value


def class_of(hwnd):
    return _words(user32.GetClassNameW, hwnd, 256)


def _pid(hwnd):
    pid = c_ulong()
    user32.GetWindowThreadProcessId(hwnd, byref(pid))
    return pid.value


def _cloaked(hwnd):
    """Is it kept out of sight: another virtual desktop, or an application put to sleep?"""
    v = c_int()
    return not dwmapi.DwmGetWindowAttribute(hwnd, 14, byref(v), 4) and bool(v.value)


def _visible(hwnd):
    return bool(user32.IsWindowVisible(hwnd)) and not _cloaked(hwnd)


def _all(parent=None):
    out = []

    @ENUM
    def one(hwnd, _):
        out.append(hwnd)
        return True
    if parent:
        user32.EnumChildWindows(parent, one, 0)
    else:
        user32.EnumWindows(one, 0)
    return out


def _path(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), c_ulong(1024)
        return buf.value if kernel32.QueryFullProcessImageNameW(h, 0, buf, byref(size)) else ""
    finally:
        kernel32.CloseHandle(h)


_names = {}


def _description(path):
    """The name a program gives itself, in the language of the user."""
    if path not in _names:
        name = os.path.splitext(os.path.basename(path))[0]
        size = version.GetFileVersionInfoSizeW(path, None) if path else 0
        data, value, length = ctypes.create_string_buffer(size or 1), P(), c_uint()
        if size and version.GetFileVersionInfoW(path, 0, size, data) and version.VerQueryValueW(data, "\\VarFileInfo\\Translation", byref(value), byref(length)):
            for i in range(length.value // 4):
                lang, page = (c_ushort * 2).from_address(value.value + 4 * i)
                text, n = P(), c_uint()
                if version.VerQueryValueW(data, f"\\StringFileInfo\\{lang:04x}{page:04x}\\FileDescription", byref(text), byref(n)) and n.value > 1:
                    said = ctypes.wstring_at(text.value, n.value).split("\0")[0].strip()
                    if said:
                        name = said
                        break
        _names[path] = name
    return _names[path]


def window(hwnd):
    """{hwnd, title, app, exe, min} of a window, or None."""
    if not hwnd or not user32.IsWindow(hwnd):
        return None
    pid, title = _pid(hwnd), _words(user32.InternalGetWindowText, hwnd).replace("\u200b", "")  # Edge puts one in its name
    if class_of(hwnd) == "ApplicationFrameWindow":  # a frame that Windows puts around a Store application
        inside = next((c for c in _all(hwnd) if class_of(c) == "Windows.UI.Core.CoreWindow"), None)
        pid = _pid(inside) if inside else pid
    path = _path(pid)
    return {"hwnd": hwnd, "title": title, "exe": os.path.basename(path), "app": _description(path) or title or "unknown",
            "min": bool(user32.IsIconic(hwnd))}


SYSTEM = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow",
          "Windows.Internal.Shell.TabProxyWindow", "ForegroundStaging", "MultitaskingViewFrame"}


def windows():
    """Windows that a person would call so, the one in front first."""
    out, front = [], foreground()
    for hwnd in _all():
        if not _visible(hwnd):
            continue
        style, rect = user32.GetWindowLongPtrW(hwnd, -20), RECT()
        if style & 0x80 and not style & 0x40000 or class_of(hwnd) in SYSTEM:  # a tool window is not in the taskbar either
            continue
        user32.GetWindowRect(hwnd, byref(rect))
        if rect.right - rect.left < 2 or rect.bottom - rect.top < 2:
            continue
        w = window(hwnd)
        if w and (w["title"] or hwnd == front and user32.GetWindowLongPtrW(hwnd, -16) & 0x80000):  # a browser may not have named its page yet
            out.append(w)
    return out


def foreground():
    return user32.GetForegroundWindow()


def exists(hwnd):
    return bool(user32.IsWindow(hwnd)) and _visible(hwnd)


def root_owner(hwnd):
    return user32.GetAncestor(hwnd, 3) if hwnd else None


def window_at(x, y):
    """Top window at a real pixel."""
    hwnd = user32.WindowFromPoint(POINT(x, y))
    return user32.GetAncestor(hwnd, 2) if hwnd else None


def keyboard():
    """What the thread of the window in front says of the keyboard: the part that has it, the insertion point. None if it says nothing."""
    info = GuiInfo(sizeof(GuiInfo))
    return info if user32.GetGUIThreadInfo(user32.GetWindowThreadProcessId(foreground(), None), byref(info)) else None


def digested(seconds=8.0):
    """Wait until the application has dealt with the keys sent so far. False if it hangs.
    Between two keys it answers the messages of other programs: three answers, and a key and its letter are behind it."""
    info = keyboard()
    hwnd, end = info.focus if info and info.focus else foreground(), time.monotonic() + seconds
    if not hwnd or all(answers(hwnd, seconds) for _ in range(3)):
        return True
    return time.monotonic() < end - 0.1 and not user32.IsHungAppWindow(hwnd)  # it refuses to answer, which does not mean that it hangs


def answers(hwnd, seconds):
    """Wait until the program of a window answers. False if it does not in this time: it is busy, or hangs."""
    return bool(hwnd and user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 2, round(seconds * 1000), byref(c_size_t())))


def in_use(hwnd):
    """The window itself, or the question it is asking: it does not answer to anything else meanwhile."""
    if user32.IsWindowEnabled(hwnd):
        return hwnd
    top = user32.GetLastActivePopup(root_owner(hwnd))
    return top if top and exists(top) and user32.IsWindowEnabled(top) else hwnd


START = {"searchhost.exe", "searchapp.exe", "searchui.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe"}


def put_start_away():
    """Close the Start menu, the search or a panel of the taskbar: while one is open, Windows lets no window come in front."""
    front = foreground()
    if not front or class_of(front) != "Windows.UI.Core.CoreWindow" or os.path.basename(_path(_pid(front))).lower() not in START:
        return False
    _send(_key(0x1B, 1, 0), _key(0x1B, 1, 2))
    _until(lambda: foreground() not in (None, 0, front) and not is_shell(foreground()), 0.8)  # Windows gives the keyboard back to the window that had it
    return True


def _pump(seconds):
    """Let the windows of this thread live for a moment."""
    message, end = (c_ubyte * 64)(), time.monotonic() + seconds
    while time.monotonic() < end:
        while user32.PeekMessageW(message, None, 0, 0, 1):
            user32.DispatchMessageW(message)
        time.sleep(0.005)


def _by_a_click(hwnd):
    """The last way, which Windows always accepts: a click on a tiny window of ours makes it the one in front, and it gives its place."""
    at, (sw, sh) = cursor(), screen_size()
    for x, y in ((at[0] - 3, at[1] - 3), (sw - 8, sh // 3), (0, sh // 3), (sw // 2, 0)):
        x, y = max(0, min(sw - 7, x)), max(0, min(sh - 7, y))
        mine = user32.CreateWindowExW(0x8 | 0x80, "STATIC", None, 0x80000000 | 0x10000000 | 0x100, x, y, 7, 7, None, None, None, None)
        try:
            _pump(0.03)
            if user32.WindowFromPoint(POINT(x + 3, y + 3)) != mine:  # something of Windows is over it
                continue
            move(x + 3, y + 3)
            button("left", True)
            button("left", False)
            _pump(0.08)
            user32.SetForegroundWindow(hwnd)
            _pump(0.05)
            return
        finally:
            user32.DestroyWindow(mine)
            move(*at)


def bring_forward(hwnd):
    """Put a window in front, with the keyboard. False if Windows does not let it."""
    if user32.IsIconic(hwnd):
        user32.ShowWindowAsync(hwnd, 9)
        _until(lambda: not user32.IsIconic(hwnd), 1.0)
    hwnd = in_use(hwnd)
    there = lambda: foreground() == hwnd or root_owner(foreground()) == hwnd  # one of its own dialogs is fine
    if there():
        return True
    late = put_start_away()
    for way in range(5):
        _send(_mouse(0))  # Windows lets a program change the window in front if it made the last input
        user32.AllowSetForegroundWindow(0xFFFFFFFF)
        if way == 1:  # the taskbar and the Start menu forbid it, until Alt is pressed; with another key, no menu opens
            _send(_key(0x12, 0x38, 0), _key(0xE8, 0, 0), _key(0xE8, 0, 2))
            user32.SetForegroundWindow(hwnd)
            _send(_key(0x12, 0x38, 2))
        elif way == 2:
            mine, theirs = kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(foreground(), None)
            joined = theirs and theirs != mine and user32.AttachThreadInput(mine, theirs, True)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            if joined:
                user32.AttachThreadInput(mine, theirs, False)
        elif way == 3:
            user32.SwitchToThisWindow(hwnd, True)
        elif way == 4:
            _by_a_click(hwnd)
        else:
            user32.SetForegroundWindow(hwnd)
        if _until(there, 0.4 if way else 0.25):
            if late:
                time.sleep(0.15)
            if there():
                return True
    return False


def is_splash(hwnd):
    """The picture that an application shows while it starts: a small window without a title bar, that nobody can size, close or put away."""
    style, (_x, _y, width, height), (sw, sh) = user32.GetWindowLongPtrW(hwnd, -16), frame(hwnd), screen_size()
    return style & 0x00C00000 != 0x00C00000 and not style & (0x00080000 | 0x00040000 | 0x00020000) and (width < 0.9 * sw or height < 0.9 * sh)


def _until(test, seconds):
    end = time.monotonic() + seconds
    while not test():
        if time.monotonic() >= end:
            return False
        time.sleep(0.015)
    return True


def frame(hwnd):
    """What is seen of a window: (x, y, width, height), without its shadow."""
    r = RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, 9, byref(r), sizeof(r)):
        user32.GetWindowRect(hwnd, byref(r))
    return r.box()


def work_area(hwnd):
    info = MonitorInfo(sizeof(MonitorInfo))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), byref(info))
    return info.work.box()


def show(hwnd, action):
    """minimize, maximize, restore, left or right. False if the window does not take that place."""
    if action == "minimize":
        user32.ShowWindowAsync(hwnd, 6)
        return _until(lambda: user32.IsIconic(hwnd), 1.5)
    if action == "maximize":
        user32.ShowWindowAsync(hwnd, 3)
        return _until(lambda: user32.IsZoomed(hwnd), 1.5)
    if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
        user32.ShowWindowAsync(hwnd, 9)
        _until(lambda: not user32.IsIconic(hwnd) and (action == "restore" or not user32.IsZoomed(hwnd)), 1.0)
        if action != "restore" and user32.IsZoomed(hwnd):  # it was maximized before it was put away
            user32.ShowWindowAsync(hwnd, 9)
            _until(lambda: not user32.IsZoomed(hwnd), 1.0)
    if action == "restore":
        return True
    time.sleep(0.1)
    x, y, w, h = work_area(hwnd)
    want = (x, y, w // 2, h) if action == "left" else (x + w // 2, y, w - w // 2, h)
    for _ in range(3):
        rect = RECT()
        user32.GetWindowRect(hwnd, byref(rect))
        rx, ry, rw, rh = rect.box()
        fx, fy, fw, fh = frame(hwnd)
        user32.SetWindowPos(hwnd, None, want[0] - (fx - rx), want[1] - (fy - ry), want[2] + rw - fw, want[3] + rh - fh, 0x4000 | 0x4 | 0x10)
        if _until(lambda: frame(hwnd) == want, 0.4):
            break
    return all(abs(a - b) <= 2 for a, b in zip(frame(hwnd), want))


def close(hwnd):
    """Ask a window to close. False if it is still there, for instance because it asks a question."""
    user32.PostMessageW(hwnd, 0x0010, 0, 0)
    _until(lambda: not exists(hwnd) or not user32.IsWindowEnabled(hwnd), 3.0)
    return not exists(hwnd)


PASSING = {"tooltips_class32", "IME", "MSCTFIME UI", "Default IME", "SysShadow", "Xaml_Tooltip", "CiceroUIWndFrame"}


def popups(hwnd):
    """Menus and lists that a window has open, which are windows of their own."""
    out, pid, mine, lists = [], _pid(hwnd), root_owner(hwnd), [None]
    while lists[-1] or len(lists) == 1:  # the list of a combo box: EnumWindows passes over it
        lists.append(user32.FindWindowExW(None, lists[-1], "ComboLBox", None))
    for h in dict.fromkeys([h for h in lists if h] + _all()):
        if h == hwnd or _pid(h) != pid or not _visible(h):
            continue
        cls, style, rect = class_of(h), user32.GetWindowLongPtrW(h, -16), RECT()
        if cls in PASSING or cls in SYSTEM or cls != "#32768" and style & 0x00C00000 == 0x00C00000:  # a title bar: a window
            continue
        user32.GetWindowRect(h, byref(rect))
        if rect.right - rect.left < 8 or rect.bottom - rect.top < 8:
            continue
        owner = root_owner(h)
        if owner == user32.GetDesktopWindow():  # the list of a combo box
            owner = h
        if owner not in (mine, h) and _visible(owner):  # of another window. The menus of .NET have an owner that is never shown
            continue
        if owner == h and cls not in ("#32768", "ComboLBox") and not user32.GetWindowLongPtrW(h, -20) & 0x88:  # neither a tool window nor on top
            continue
        out.append(h)
    return out


def is_shell(hwnd):
    """Is it the taskbar, the Start menu or the desktop?"""
    return bool(hwnd) and class_of(hwnd) in SYSTEM


def shell_windows():
    """Taskbar, Start menu and other panels of Windows, then the desktop."""
    out = []
    for h in _all():
        if class_of(h) in ("Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow", "TopLevelWindowForOverflowXamlIsland") and _visible(h):
            if os.path.basename(_path(_pid(h))).lower() not in ("textinputhost.exe",):
                out.append(h)
    out += [h for h in _all() if class_of(h) in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd") and _visible(h)]
    for h in [user32.GetShellWindow()] + [h for h in _all() if class_of(h) == "WorkerW"]:
        if h and user32.FindWindowExW(h, None, "SHELLDLL_DefView", None):
            out.append(h)
    return out


def _level(pid=None):
    """Level of trust of a process: 0x3000 for an administrator, or None if it does not even let us look."""
    process = kernel32.OpenProcess(0x1000, False, pid) if pid else P(kernel32.GetCurrentProcess())
    if not process:
        return None
    token, data, size = P(), (c_ubyte * 128)(), c_ulong()
    try:
        if not advapi32.OpenProcessToken(process, 8, byref(token)):
            return None
        try:
            if not advapi32.GetTokenInformation(token, 25, data, 128, byref(size)):
                return None
            sid = P.from_buffer(data)
            return advapi32.GetSidSubAuthority(sid, advapi32.GetSidSubAuthorityCount(sid)[0] - 1)[0]
        finally:
            kernel32.CloseHandle(token)
    finally:
        if pid:
            kernel32.CloseHandle(process)


def out_of_reach(hwnd):
    """Does it belong to a program started as administrator, while Bolokoni is not? Windows drops our input there, silently."""
    pid = _pid(hwnd) if hwnd else 0
    if not pid:
        return False
    mine, theirs = _level(), _level(pid)
    return mine is not None and mine < 0x3000 and (theirs is None or theirs > mine)


def elevated():
    return bool(shell32.IsUserAnAdmin())


def locked():
    """Is something else than the desktop on the screen: locked session, or a permission being asked for?"""
    h = user32.OpenInputDesktop(0, False, 1)
    if not h:
        return True
    try:
        name, size = ctypes.create_unicode_buffer(256), c_ulong()
        user32.GetUserObjectInformationW(h, 2, name, sizeof(name), byref(size))
        return name.value.lower() != "default"
    finally:
        user32.CloseDesktop(h)


# ------------------------------------------------------------ clipboard ----
class _Clipboard:
    """The clipboard, open; another program may be holding it for an instant."""

    def __enter__(self):
        self.owner = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, P(-3), None, None, None)
        for _ in range(60):
            if user32.OpenClipboard(self.owner):
                return self
            time.sleep(0.015)
        user32.DestroyWindow(self.owner)
        raise RuntimeError("another program keeps the clipboard")

    def __exit__(self, *_):
        user32.CloseClipboard()
        user32.DestroyWindow(self.owner)


def clipboard_get():
    with _Clipboard():
        h = user32.GetClipboardData(13) if user32.IsClipboardFormatAvailable(13) else None
        if not h:
            return ""
        at = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(at, kernel32.GlobalSize(h) // 2).split("\0")[0].replace("\r\n", "\n")
        finally:
            kernel32.GlobalUnlock(h)


def clipboard_set(text):
    raw = (text.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le")
    with _Clipboard():
        h = kernel32.GlobalAlloc(2, len(raw))
        ctypes.memmove(kernel32.GlobalLock(h), raw, len(raw))
        kernel32.GlobalUnlock(h)
        user32.EmptyClipboard()
        if not user32.SetClipboardData(13, h):  # Windows owns the memory from here on
            kernel32.GlobalFree(h)
            raise RuntimeError("Windows did not take the text")


# ------------------------------------------------------------------ COM ----
class Failed(OSError):
    """A call to another program that did not go well: it is busy, or what we asked about is gone."""


_methods = {}


class Com:
    """A COM object. Its methods are called by their number in its table, as its header file lists them."""
    __slots__ = ("at",)

    def __init__(self, at):
        self.at = at

    def do(self, number, types=(), *args):
        code = P.from_address(P.from_address(self.at).value + number * sizeof(P)).value
        f = _methods.get((code, types))
        if f is None:
            f = _methods[code, types] = ctypes.WINFUNCTYPE(c_long, P, *types)(code)
        result = f(self.at, *args)
        if result < 0:
            raise Failed(f"Windows answered {result & 0xFFFFFFFF:#x}")
        return result

    def get(self, number, types=(), *args):
        """An object that a method gives, or None."""
        out = P()
        self.do(number, types + (P,), *args, byref(out))
        return Com(out.value) if out.value else None

    def number(self, number, kind=c_int):
        out = kind()
        self.do(number, (P,), byref(out))
        return out.value

    def text(self, number):
        out = P()
        self.do(number, (P,), byref(out))
        return _bstr(out)

    def __del__(self):
        if self.at:
            at, self.at = self.at, None
            try:
                ctypes.WINFUNCTYPE(c_ulong, P)(P.from_address(P.from_address(at).value + 2 * sizeof(P)).value)(at)
            except (TypeError, AttributeError):  # Python is closing
                pass


def _bstr(p):
    """Text of a string that Windows gives us to keep, and to free."""
    if not p.value:
        return ""
    try:
        return ctypes.wstring_at(p.value, oleaut32.SysStringLen(p))
    finally:
        oleaut32.SysFreeString(p)


def create(clsid, iid):
    out = P()
    result = ole32.CoCreateInstance(byref(GUID(clsid)), None, 1, byref(GUID(iid)), byref(out))
    if result < 0:
        raise Failed(f"Windows answered {result & 0xFFFFFFFF:#x}")
    return Com(out.value)


# ----------------------------------------------------------- Start menu ----
def _apart(work):
    """work() in a thread of its own, as the programs of the shell want it."""
    out = []

    def run():
        ole32.CoInitializeEx(None, 2 | 4)
        try:
            out.append((True, work()))
        except Exception as e:  # noqa: BLE001: raised again below
            out.append((False, e))
        finally:
            ole32.CoUninitialize()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(20)
    if not out:
        raise RuntimeError("Windows does not answer")
    ok, value = out[0]
    if not ok:
        raise value
    return value


def applications():
    """[(name, what to launch)] of everything in the Start menu."""
    def work():
        folder = P()
        if shell32.SHCreateItemFromParsingName("shell:AppsFolder", None, byref(GUID("43826D1E-E718-42EE-BC55-A1E261C37BFE")), byref(folder)) < 0:
            return []
        folder, out, items = Com(folder.value), [], None
        items = folder.get(3, (P, P, P), None, byref(GUID("94F60519-2850-4924-AA5A-D15E84868039")), byref(GUID("70629033-E363-4A28-A567-0DB78006E6D7")))
        while True:
            one = P()
            if items.do(3, (c_ulong, P, P), 1, byref(one), None) or not one.value:
                return out
            one, said = Com(one.value), []
            for form in (0, 0x80018001):  # what is shown; the name inside the folder
                p = P()
                one.do(5, (c_ulong, P), form, byref(p))
                said.append(ctypes.wstring_at(p.value))
                ole32.CoTaskMemFree(p)
            out.append((said[0], "shell:AppsFolder\\" + said[1]))
    return _apart(work)


def launch(target):
    """Open an application, or a web address in the browser of the user."""
    def work():
        info = ShellExecuteInfo(sizeof(ShellExecuteInfo), 0x400 | 0x100, None, None, target, None, os.path.expanduser("~"), 1)
        return bool(shell32.ShellExecuteExW(byref(info)))
    _send(_mouse(0))
    user32.AllowSetForegroundWindow(0xFFFFFFFF)  # what opens may come in front
    return _apart(work)


# -------------------------------------------------------- UI Automation ----
ROLES = {50000: "button", 50001: "calendar", 50002: "check box", 50003: "combo box", 50004: "text field", 50005: "link", 50006: "image",
         50007: "list item", 50008: "list", 50009: "menu", 50010: "menu bar", 50011: "menu item", 50012: "progress bar", 50013: "radio button",
         50015: "slider", 50016: "spin button", 50017: "status bar", 50018: "tabs", 50019: "page tab", 50020: "text", 50021: "tool bar",
         50022: "tool tip", 50023: "tree", 50024: "tree item", 50025: "element", 50026: "group", 50028: "table", 50029: "table row",
         50030: "document", 50031: "button", 50032: "window", 50033: "panel", 50034: "header", 50035: "column header", 50036: "table", 50037: "title bar"}
FIELDS = ("text field", "combo box", "spin button", "document")
NAME, KIND, BOX, ENABLED, AWAY, FOCUSED, PASSWORD, VALUE, TOGGLED, SELECTED, HELP, CLASS = (
    30005, 30003, 30001, 30010, 30022, 30008, 30019, 30045, 30086, 30079, 30013, 30012)


class Element:
    """Something on the screen that an application describes."""
    __slots__ = ("node", "role", "name", "box", "enabled", "away", "flags")

    def describe(self):
        return f'{self.role} "{self.name}"' + (f" ({', '.join(self.flags)})" if self.flags else "")


class Automation:
    """UI Automation, made for screen readers: what applications show, by name."""
    LIMIT = 6000  # elements of a window

    def __init__(self):
        self.root, self.asked, self.awake = None, set(), set()  # awake: windows of LibreOffice that have answered

    def start(self):
        if self.root:
            return self.root
        ole32.CoInitializeEx(None, 0)
        try:
            self.root = create("E22AD333-B25F-460C-83D0-0581107395C9", "34723AFF-0C9D-49D0-9896-7AB52DF8CD8A")
            self.root.do(59, (W.BOOL,), False)     # looking must not move the keyboard
            self.root.do(61, (c_ulong,), 2000)     # an application that hangs must not hang us
            self.root.do(63, (c_ulong,), 8000)
        except Failed:
            self.root = create("FF48DBA4-60EF-4201-AA87-54103EEF594E", "30CBE57D-D9D0-452A-AB13-7AC5AC4825EE")
        self.shown = self.root.get(18)
        self.wanted = self.root.get(20)
        for p in (NAME, KIND, BOX, ENABLED, AWAY, FOCUSED, PASSWORD, VALUE, TOGGLED, SELECTED, HELP):
            self.wanted.do(3, (c_int,), p)
        self.walker = self.root.get(14)
        return self.root

    def value(self, node, prop, cached=False):
        """A property: text, number or None."""
        v = Variant()
        node.do(12 if cached else 10, (c_int, P), prop, byref(v))
        try:
            if v.kind == 8:
                return ctypes.wstring_at(v.value, oleaut32.SysStringLen(P(v.value))) if v.value else ""
            return {3: c_int(v.value & 0xFFFFFFFF).value, 11: bool(v.value & 0xFFFF)}.get(v.kind)
        finally:
            oleaut32.VariantClear(byref(v))

    def ready(self, hwnd):
        """May this window be asked what it holds? LibreOffice only learns to describe itself at the first question, and a window
        that was not finished by then stays silent for good. So the first one waits until it has its title and answers at once for a while."""
        kind, top = class_of(hwnd), root_owner(hwnd) or hwnd
        if hwnd in self.asked or not kind.startswith("SAL"):
            return True
        answer, end, busy = c_size_t(), time.monotonic() + 8, time.monotonic()
        while top not in self.awake:
            began = time.monotonic()
            if not user32.IsWindow(hwnd) or began > end:
                return False
            quick = user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 2, 1000, byref(answer)) and time.monotonic() - began < 0.05
            if not quick or not _words(user32.InternalGetWindowText, top):
                busy = time.monotonic()
            elif time.monotonic() - busy > 0.6:
                break
            time.sleep(0.02)
        self.asked.add(hwnd)
        end = time.monotonic() + (0 if kind == "SALTMPSUBFRAME" else 2)  # a menu says nothing by itself, its window tells what it holds
        while True:
            if user32.SendMessageTimeoutW(hwnd, 0x3D, 0, 0xFFFFFFFC, 2, 1000, byref(answer)) and answer.value:
                given = P()
                if oleacc.ObjectFromLresult(answer.value, byref(GUID("618736E0-3C3D-11CF-810C-00AA00389B71")), 0, byref(given)) >= 0 and given.value:
                    Com(given.value)  # let go of it at once
                self.awake.add(top)
                break
            if time.monotonic() >= end:
                break
            time.sleep(0.05)
        return True

    def elements(self, hwnd):
        """Everything a window describes."""
        root = self.start()
        if not self.ready(hwnd):
            raise RuntimeError(f"{(window(hwnd) or {'app': 'the application'})['app']} is still starting. Try again in a moment")
        end = time.monotonic() + 4
        while True:
            try:
                top = root.get(6, (W.HWND,), hwnd)
                found = top.get(8, (c_int, P, P), 7, self.shown.at, self.wanted.at)
                break
            except Failed as e:
                if not user32.IsWindow(hwnd):
                    return []
                if time.monotonic() > end:  # it was given 2 seconds at each try: a page that is still loading may need them
                    raise RuntimeError(f"{(window(hwnd) or {'app': 'the application'})['app']} does not answer. Use screenshot, or try again") from e
                time.sleep(0.3)
        out, rect, count = [], RECT(), found.number(3) if found else 0
        user32.GetWindowRect(hwnd, byref(rect))
        for i in range(min(count, self.LIMIT)):
            node = found.get(4, (c_int,), i)
            role = ROLES.get(node.number(53))
            if not role or role in ("tool tip",):
                continue
            e = self._element(node, role, rect)
            if e:
                if e.away and role == "menu item" and e.box[2] > 1 and e.box[3] > 1:  # .NET says so of nearly all that its open menus hold
                    menu = window_at(e.box[0] + e.box[2] // 2, e.box[1] + e.box[3] // 2)
                    e.away = not (menu and menu != hwnd and _pid(menu) == _pid(hwnd))
                out.append(e)
        return out

    def _element(self, node, role, window_rect):
        e, r = Element(), RECT()
        name = " ".join(node.text(55).split())
        secret = role == "text field" and node.number(67)
        if not name:
            name = " ".join(node.text(63).split())  # its help text
        if role in FIELDS and not name and not secret:
            held = self.value(node, VALUE, True)
            name = " ".join(held.split())[:80] if isinstance(held, str) else ""
        if not name:
            if role not in ("text field", "document"):
                return None
            name = "password" if secret else "unnamed field"
        node.do(75, (P,), byref(r))
        e.node, e.role, e.name, e.box = node, role, name[:200], r.box()
        e.enabled = bool(node.number(60))
        x, y, w, h = e.box
        e.away = bool(node.number(70)) or w < 1 or h < 1 or not (
            window_rect.left <= x + w / 2 < window_rect.right and window_rect.top <= y + h / 2 < window_rect.bottom)
        e.flags = [word for word, on in (("focused", node.number(58)), ("checked", role in ("check box", "button", "menu item") and self.value(node, TOGGLED, True) == 1),
                                         ("selected", role in ("page tab", "list item", "tree item", "table row", "radio button") and self.value(node, SELECTED, True))) if on]
        return e

    # ---- where to click
    def points(self, e):
        """Places on an element, the best first. Empty if it is out of view."""
        r, p, there = RECT(), POINT(), c_int()
        try:
            e.node.do(43, (P,), byref(r))
        except Failed:
            raise RuntimeError(f"{e.describe()} is gone") from None
        x, y, w, h = e.box = r.box()
        if w < 1 or h < 1:
            return []
        out = [(x + w // 2, y + h // 2)]
        if e.role in ("list item", "tree item", "table row"):  # its row may be wider than what answers to a click
            out.insert(0, (x + min(w // 2, max(12, h * 2)), y + h // 2))
        try:
            e.node.do(84, (P, P), byref(p), byref(there))
            if there.value and x <= p.x < x + w and y <= p.y < y + h:
                out.insert(1, (p.x, p.y))
        except Failed:
            pass
        out += [(x + w * a // 8, y + h * b // 8) for a, b in ((1, 4), (7, 4), (2, 2), (6, 2), (2, 6), (6, 6))]
        away = lambda q: not user32.WindowFromPoint(POINT(*q))
        return [q for q in dict.fromkeys(out) if not away(q)]

    def is_at(self, e, x, y):
        """Is it this element that answers at this place, or a part of it?"""
        try:
            hit = self.root.get(7, (POINT,), POINT(x, y))
            node = hit
            for _ in range(12):
                if not node:
                    break
                if self.same(node, e.node):
                    return True
                node = self.walker.get(3, (P,), node.at)
            node = e.node
            for _ in range(3):  # what is found is around it: this application does not go into details
                node = self.walker.get(3, (P,), node.at)
                if not node or node.number(21) in (50032, 50037):
                    break
                if self.same(node, hit):
                    return True
        except Failed:
            return True  # it cannot tell
        return False

    def same(self, a, b):
        out = c_int()
        self.root.do(3, (P, P, P), a.at, b.at, byref(out))
        return bool(out.value)

    def scroll_to(self, e):
        for pattern, iid, number in ((10017, "B488300F-D015-4F19-9C29-BB595E3645EF", 3),):
            try:
                found = e.node.get(14, (c_int, P), pattern, byref(GUID(iid)))
                if found:
                    found.do(number)
                    return True
            except Failed:
                pass
        try:
            e.node.do(3)
            return True
        except Failed:
            return False

    def place(self, node):
        """(x, y, width, height) of something now, or None if it is gone."""
        r = RECT()
        try:
            node.do(43, (P,), byref(r))
        except Failed:
            return None
        return r.box()

    def holder(self, e):
        """Place of what shows only a part of its content, when this element is in the part that is not shown."""
        x, y, w, h = e.box
        if w < 1 or h < 1:
            return None
        node, walker = e.node, self.root.get(16)
        for _ in range(24):
            try:
                node = walker.get(3, (P,), node.at)
            except Failed:
                return None
            box = self.place(node) if node else None
            if not box:
                return None
            if box[2] >= 20 and box[3] >= 20 and not (box[0] <= x + w / 2 < box[0] + box[2] and box[1] <= y + h / 2 < box[1] + box[3]):
                return box
        return None

    # ---- text
    def _writing(self):
        """(field that has the keyboard, its text or None)."""
        root = self.start()
        if not self.ready(foreground()):
            return None, None
        node = root.get(8)
        if not node or node.number(35):  # a password
            return node, None
        return node, node.get(14, (c_int, P), 10014, byref(GUID("32EBA289-3583-42C9-9C59-3B6D9A1E9B6A")))

    def not_a_field(self):
        """What has the keyboard, described, if letters are lost there, or if a space or Enter would press it. None if they may be welcome."""
        node, text = self._writing()
        kind = node.number(21) if node else 0
        if kind in (50000, 50002, 50005, 50011, 50013, 50019, 50031):  # button, box, link, menu item, choice, tab
            return f'{ROLES[kind]} "{self.value(node, NAME) or ""}"'
        if kind in (50006, 50020, 50026, 50032, 50033) and not text and self.value(node, 30024) in ("Chrome", "Gecko"):  # a page tells all its fields; a list may look for what is typed
            return f'{ROLES.get(kind, "part")} "{self.value(node, NAME) or ""}" of the page'
        return None

    def before_caret(self, most=400):
        """What is before the insertion point of the field in use, or before what is selected; None if it does not tell."""
        return self._before(self._writing()[1], most)

    def _before(self, text, most):
        chosen = text.get(5) if text else None
        if not chosen or chosen.number(3) < 1:
            return None
        start = chosen.get(4, (c_int,), 0).get(3)
        start.do(15, (c_int, P, c_int), 1, start.at, 0)  # what is selected goes away with the next letter, or completes the last one
        start.do(14, (c_int, c_int, c_int, P), 0, 0, -most, byref(c_int()))
        out = P()
        start.do(12, (c_int, P), most + 10, byref(out))
        return _bstr(out).replace("\r\n", "\n").replace("\r", "\n")

    def field_text(self, most=400):
        """The same, or else all that the field holds."""
        node, text = self._writing()
        held = self._before(text, most)
        if held is not None or not node or node.number(35):
            return held
        return self.value(node, VALUE) if node.number(21) in (50004, 50003, 50030) else None

    def caret(self):
        """Real position of the insertion point, or None."""
        _node, text = self._writing()
        chosen = text.get(5) if text else None
        if not chosen or chosen.number(3) < 1:
            return None
        start = chosen.get(4, (c_int,), 0).get(3)
        start.do(15, (c_int, P, c_int), 0, start.at, 1)
        moved = c_int()
        start.do(14, (c_int, c_int, c_int, P), 0, 0, -1, byref(moved))
        array, data, top = P(), P(), c_long(-1)
        start.do(10, (P,), byref(array))
        if not array.value:
            return None
        try:
            oleaut32.SafeArrayGetUBound(array, 1, byref(top))
            if top.value < 3:
                return None
            oleaut32.SafeArrayAccessData(array, byref(data))
            x, y, w, h = (c_double * 4).from_address(data.value + (top.value - 3) * 8)
            oleaut32.SafeArrayUnaccessData(array)
            return round(x + (w if moved.value else 0)), round(y + h / 2)
        finally:
            oleaut32.SafeArrayDestroy(array)


UI = Automation()


def caret():
    """Real position of the insertion point of the window in front, or None."""
    info = keyboard()
    if info and info.focus and class_of(info.focus).startswith("SAL"):
        # LibreOffice places it when an input method is about to compose letters. Never tell it that they are finished: it would replace what is selected
        user32.SendMessageTimeoutW(info.focus, 0x10D, 0, 0, 2, 200, byref(c_size_t()))
        info = keyboard()
    if info and info.caret and info.rect.bottom > info.rect.top:
        p = POINT(info.rect.left, (info.rect.top + info.rect.bottom) // 2)
        user32.ClientToScreen(info.caret, byref(p))
        return p.x, p.y
    try:
        return UI.caret()
    except OSError:
        return None

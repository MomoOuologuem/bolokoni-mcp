"""What this Windows does with menus of .NET, and how a window can come in front of the Start menu. Prints, checks nothing."""
import ctypes, os, sys, time
from ctypes import byref, c_int, c_ubyte, c_uint, c_ulong, c_void_p, wintypes as W
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_windows as L
from bolokoni_mcp import winapi as w
u = w.user32
u.RegisterHotKey.argtypes = [W.HWND, c_int, c_uint, c_uint]; u.UnregisterHotKey.argtypes = [W.HWND, c_int]
u.PeekMessageW.argtypes = [c_void_p, W.HWND, c_uint, c_uint, c_uint]; u.DispatchMessageW.argtypes = [c_void_p]
w.real_pixels()


def one(h):
    if not h: return "nothing"
    r = w.RECT(); u.GetWindowRect(h, byref(r)); x = w.window(h) or {}
    return f"{h:#x} {w.class_of(h)} {x.get('exe')} {x.get('title')!r} style {u.GetWindowLongPtrW(h, -16) & 0xFFFFFFFF:#010x} ex {u.GetWindowLongPtrW(h, -20) & 0xFFFFFFFF:#010x} at {r.box()} visible {bool(u.IsWindowVisible(h))} cloaked {w._cloaked(h)}"


def dump(hwnd, what):
    print(f"--- {what}; the window: {one(hwnd)}")
    pid, seen, h = w._pid(hwnd), w._all(), None
    while True:
        h = u.FindWindowExW(None, h, "ComboLBox", None)
        if not h: break
        if h not in seen: print("  not given by EnumWindows:", one(h)); seen.append(h)
    for h in seen:
        if w._pid(h) == pid and u.IsWindowVisible(h) and h != hwnd:
            print("  ", one(h), "| owner:", one(w.root_owner(h)))
    got = w.popups(hwnd); print("   popups():", [hex(h) for h in got])
    for h in got + [hwnd]:
        try: print("   elements of", hex(h), [(e.role, e.name, e.away, e.box) for e in w.UI.elements(h)][:9])
        except Exception as e: print("   ", e)
    for x, y in ((225, 187), (250, 330)):
        print("   under", (x, y), one(u.WindowFromPoint(w.POINT(x, y))))


def pump(seconds):
    m, end = (c_ubyte * 64)(), time.monotonic() + seconds
    while time.monotonic() < end:
        while u.PeekMessageW(m, None, 0, 0, 1): u.DispatchMessageW(m)
        time.sleep(0.005)


def tap(*vks):
    for v in vks: w.key(v, True)
    for v in reversed(vks): w.key(v, False)


def nudge(): w._send(w._mouse(0))
def plain(h): nudge(); u.SetForegroundWindow(h)
def alt(h): w._send(w._key(0x12, 0x38, 0), w._key(0xE8, 0, 0), w._key(0xE8, 0, 2)); u.SetForegroundWindow(h); w._send(w._key(0x12, 0x38, 2))
def alt_alone(h): w._send(w._key(0x12, 0x38, 0), w._key(0x12, 0x38, 2)); u.SetForegroundWindow(h)
def joined(h):
    mine, theirs = w.kernel32.GetCurrentThreadId(), u.GetWindowThreadProcessId(w.foreground(), None)
    nudge(); u.AttachThreadInput(mine, theirs, True); u.BringWindowToTop(h); u.SetForegroundWindow(h); u.AttachThreadInput(mine, theirs, False)
def switch(h): nudge(); u.SwitchToThisWindow(h, True)
def hotkey(h):
    ok = u.RegisterHotKey(None, 77, 0x4000, 0xE8); w._send(w._key(0xE8, 0, 0), w._key(0xE8, 0, 2))
    m, end, got = (c_ubyte * 64)(), time.monotonic() + 0.5, False
    while not got and time.monotonic() < end: got = bool(u.PeekMessageW(m, None, 0x312, 0x312, 1)); time.sleep(0.003)
    u.SetForegroundWindow(h); u.UnregisterHotKey(None, 77); return f"registered {bool(ok)} heard {got}"
def alt_esc(h): tap(0x12, 0x1B); pump(0.25); said = one(w.foreground())[:60]; nudge(); u.SetForegroundWindow(h); return "then " + said
def own_click(h):
    at = w.cursor(); sw, sh = w.screen_size()
    mine = u.CreateWindowExW(0x8 | 0x80, "STATIC", None, 0x80000000 | 0x10000000 | 0x100, sw - 40, sh // 3, 12, 12, None, None, None, None); pump(0.05)
    w.move(sw - 34, sh // 3 + 6); w.button("left", True); w.button("left", False); pump(0.15); said = one(w.foreground())[:70]
    u.SetForegroundWindow(h); pump(0.05); u.DestroyWindow(mine); w.move(*at); return "then " + said
def shrink(h): nudge(); u.ShowWindowAsync(h, 6); pump(0.35); u.ShowWindowAsync(h, 9); pump(0.3)
def by_uia(h): nudge(); w.UI.start().get(6, (W.HWND,), h).do(3)


b = L.Server()
app = L.App("forms", L.FORMS, "Cible Forms")
for name in ("Ville", "Fichier"):
    b("window", window="Cible Forms", action="focus"); b("click_element", name=name, app="Cible Forms"); time.sleep(0.5); dump(app.hwnd, name + " clicked"); b("key", keys="esc", repeat=2); time.sleep(0.3)
print("=== in front of the Start menu")
for state in ("open", "closed with Esc"):
    for way in (plain, alt, alt_alone, joined, switch, hotkey, alt_esc, own_click, shrink, by_uia):
        tap(0x5B); pump(1.6); front = w.foreground()
        if state != "open": tap(0x1B); pump(0.7); front = w.foreground()
        before = one(front)[:110]
        try: said = way(app.hwnd) or ""
        except Exception as e: said = repr(e)
        came = w._until(lambda: w.foreground() == app.hwnd, 0.6)
        print(f"{state:16} {way.__name__:10} {'CAME' if came else 'no  '} {said} | in front before: {before}" + ("" if came else f" | after: {one(w.foreground())[:90]}"), flush=True)
        if not came: tap(0x1B); pump(0.3); own_click(app.hwnd); pump(0.3)
app.close(); b.stop()

"""When does LibreOffice describe its windows, and where is its insertion point? Prints, checks nothing. Temporary."""
import ctypes, os, subprocess, sys, time, winreg
from ctypes import POINTER, byref, c_int, c_long, c_ulong, c_void_p, wintypes as W
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_windows as L
from bolokoni_mcp import winapi as w
u, UI = w.user32, w.UI
OFFICE = r"C:\Program Files\LibreOffice\program\soffice.exe"
oleacc = ctypes.WinDLL("oleacc")
oleacc.AccessibleObjectFromWindow.argtypes = [W.HWND, c_ulong, c_void_p, c_void_p]; oleacc.AccessibleObjectFromWindow.restype = c_long
T0 = time.monotonic()
def say(*a): print(f"{time.monotonic() - T0:6.1f}", *a, flush=True)
def safe(f):
    try: return f()
    except Exception as e: return f"<{type(e).__name__} {str(e)[:60]}>"


def msaa(hwnd, what=0xFFFFFFFC):
    p = c_void_p(); r = oleacc.AccessibleObjectFromWindow(hwnd, what, byref(w.GUID("618736E0-3C3D-11CF-810C-00AA00389B71")), byref(p))
    if r < 0 or not p.value: return f"none {r & 0xFFFFFFFF:#x}"
    a = w.Com(p.value); own = w.Variant(3, 0, 0, 0, 0, 0); role = w.Variant(); box = [c_long() for _ in range(4)]
    name = safe(lambda: a.do(10, (w.Variant, c_void_p), own, byref(s := c_void_p())) and "" or w._bstr(s))
    safe(lambda: a.do(13, (w.Variant, c_void_p), own, byref(role))); safe(lambda: a.do(22, (c_void_p,) * 4 + (w.Variant,), *[byref(b) for b in box], own))
    return f"role {role.value & 0xFFFFFFFF:#x} children {safe(lambda: a.number(8))} name {str(name)[:40]!r} at {[b.value for b in box]}"


def focused():
    n = UI.start().get(8)
    if not n: return "nothing"
    has = [k for k, p in (("text", 10014), ("text2", 10024), ("value", 10002), ("legacy", 10018), ("cell", 10007)) if not isinstance(safe(lambda: n.get(16, (c_int,), p)), (str, type(None)))]
    return f"{w.ROLES.get(n.number(21), n.number(21))} {n.text(23)[:40]!r} class {n.text(30)!r} by {n.text(40)!r} at {UI.place(n)} patterns {has}"


def show(tag, hwnd):
    t = time.monotonic(); e = safe(lambda: UI.elements(hwnd)); ms = (time.monotonic() - t) * 1000
    say(f"{tag}: {len(e) if isinstance(e, list) else e} elements in {ms:.0f} ms", [f"{x.role} {x.name[:18]}" for x in e][5:14] if isinstance(e, list) else "")
    t = time.monotonic(); at = safe(w.caret); say(f"   caret {at} in {(time.monotonic() - t) * 1000:.0f} ms | focus: {safe(focused)}")


def write(text):
    for c in text:
        if c == "\n": w.key(13, True); w.key(13, False)
        elif c == "\t": w.key(9, True); w.key(9, False)
        else: w.character(c)
        time.sleep(0.01)
    time.sleep(0.25)


def window_of(word, seconds=40): return L.until(lambda: L.window_named(word), seconds, 0.05)
def start(what):
    subprocess.Popen([OFFICE, what, "--norestore"]); h = window_of({"--writer": "Writer", "--calc": "Calc"}[what]); w.bring_forward(h); return h
def stop():
    subprocess.run(["taskkill", "/f", "/im", "soffice.bin", "/im", "soffice.exe"], capture_output=True); time.sleep(1.2)
def screen_reader(on): u.SystemParametersInfoW(0x47, int(on), None, 2)
def registry(on):
    if on:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\LibreOffice\Accessibility\AtToolSupport") as k: winreg.SetValueEx(k, "SupportAssistiveTechnology", 0, winreg.REG_SZ, "true")
    else:
        try: winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\LibreOffice\Accessibility\AtToolSupport")
        except OSError: pass


w.real_pixels(); print(L.screen(1600, 900)); time.sleep(1)
stop(); subprocess.Popen([OFFICE, "--writer", "--norestore"]); window_of("Writer", 90); time.sleep(4); stop()  # the very first start makes the profile
for name, before, touch in (("plain", None, 0), ("asked by hand first", None, 1), ("screen reader", lambda on: screen_reader(on), 0), ("registry", registry, 0)):
    say(f"=== Writer, {name}")
    if before: before(True)
    h = start("--writer")
    if touch:
        r = ctypes.c_size_t()
        for _ in range(3): say("   WM_GETOBJECT:", u.SendMessageTimeoutW(h, 0x3D, 0, 0xFFFFFFFC, 2, 3000, byref(r)), hex(r.value)); time.sleep(0.4)
    say("   MSAA:", msaa(h))
    for c in w._all(h)[:6]: say("   child", w.class_of(c), msaa(c))
    show("at once", h); time.sleep(1.5); show("later", h)
    write("Bonjour"); show("Bonjour", h); write(" le monde\nLigne deux"); show("two lines", h)
    w.key(0x11, True); w.key(0x4E, True); w.key(0x4E, False); w.key(0x11, False); time.sleep(1.8)
    second = w.foreground(); show("a second window", second); write("Encore"); show("typed there", second)
    stop()
    if before: before(False)
for name, before in (("plain", None), ("screen reader", screen_reader)):
    say(f"=== Calc, {name}")
    if before: before(True)
    h = start("--calc"); time.sleep(1); show("Calc", h)
    for t in ("Jour", "\t", "Awa", "\t", "Moussa", "\n", "Lundi"): write(t); say(repr(t), "caret", safe(w.caret), "| focus:", safe(focused))
    stop()
    if before: before(False)

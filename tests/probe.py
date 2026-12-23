"""Where is the insertion point of LibreOffice, and how fast may the Notepad of Windows 11 be typed in? Prints, checks nothing. Temporary."""
import ctypes, os, subprocess, sys, time
from ctypes import byref, c_int, c_long, c_size_t, c_ulong, c_void_p, wintypes as W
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


def gui():
    i = w.GuiInfo(ctypes.sizeof(w.GuiInfo)); u.GetGUIThreadInfo(u.GetWindowThreadProcessId(w.foreground(), None), byref(i)); return i
def caret_of(i):
    if not i.caret: return None
    p = w.POINT(i.rect.left, i.rect.top); u.ClientToScreen(i.caret, byref(p)); return (p.x, p.y, i.rect.right - i.rect.left, i.rect.bottom - i.rect.top)
def tell(h, m, wp=0, lp=0):
    r = c_size_t(); ok = u.SendMessageTimeoutW(h, m, wp, lp, 2, 1000, byref(r)); return f"{ok}/{r.value:#x}"
def by_ime():
    i = gui(); before = caret_of(i); t = time.monotonic(); a = tell(i.focus, 0x10D); at = caret_of(gui()); ms = (time.monotonic() - t) * 1000; b = tell(i.focus, 0x10E)
    return f"focus {w.class_of(i.focus) if i.focus else None} caret before {before} start {a} -> {at} ({ms:.1f} ms) end {b} -> {caret_of(gui())}", at


def ia2(hwnd):
    p = c_void_p(); r = oleacc.AccessibleObjectFromWindow(hwnd, 0xFFFFFFFC, byref(w.GUID("618736E0-3C3D-11CF-810C-00AA00389B71")), byref(p))
    if r < 0: return hex(r & 0xFFFFFFFF)
    a, s, o = w.Com(p.value), c_void_p(), c_void_p()
    try: a.do(0, (c_void_p, c_void_p), byref(w.GUID("6D5140C1-7436-11CE-8034-00AA006009FA")), byref(s))
    except w.Failed as e: return f"no service: {e}"
    s = w.Com(s.value)
    try: s.do(3, (c_void_p,) * 3, byref(w.GUID("618736E0-3C3D-11CF-810C-00AA00389B71")), byref(w.GUID("E89F726E-C4F4-4C19-BB19-B647D7FA8478")), byref(o))
    except w.Failed as e: return f"no IAccessible2: {e}"
    return f"IAccessible2 {w.Com(o.value).at:#x}"


def write(text, pause=0.01):
    for c in text:
        if c == "\n": w.key(13, True); w.key(13, False)
        elif c == "\t": w.key(9, True); w.key(9, False)
        else: w.character(c)
        time.sleep(pause)
    time.sleep(0.25)


def stop(): subprocess.run(["taskkill", "/f", "/im", "soffice.bin", "/im", "soffice.exe"], capture_output=True); time.sleep(1.2)
def start(what):
    subprocess.Popen([OFFICE, what, "--norestore"]); h = L.until(lambda: L.window_named({"--writer": "Writer", "--calc": "Calc"}[what]), 90, 0.05); time.sleep(1.5); w.bring_forward(h); return h


def look(name, at):
    sw, sh = w.screen_size(); L.picture(name, w.capture(0, 0, sw, sh, sw // 2, sh // 2, 0.7, dot=at and (at[0], at[1] + at[3] // 2)))


def chord(*keys):
    for k in keys: w.key(k, True)
    for k in reversed(keys): w.key(k, False)
    time.sleep(0.4)


def office():
    """Asking where the insertion point is must not touch what is selected."""
    say(start("--writer")); time.sleep(3); stop(); start("--writer")
    write("Un deux trois"); say("Writer, caret", w.caret())
    chord(0x11, 0x41); say("caret with everything selected", w.caret()); time.sleep(0.4); chord(0x11, 0x43); say("SELECTION KEPT" if w.clipboard_get().strip() == "Un deux trois" else "SELECTION LOST", repr(w.clipboard_get()))
    chord(0x23); write(" quatre"); chord(0x11, 0x41); w.caret(); chord(0x11, 0x43); say("text", repr(w.clipboard_get())); stop()
    start("--calc"); write("Jour\tAwa\n"); chord(0x26); say("Calc, caret on a full cell", w.caret()); time.sleep(0.4); chord(0x11, 0x43); say("CELL KEPT" if w.clipboard_get().strip() == "Jour" else "CELL LOST", repr(w.clipboard_get())); stop()


def notepad():
    text = "Le Mali sera au Top de sa technologie, 0123456789 (100 %) & \"oui\" ; if (a[0] != b{1}) \\ | ~\n\u00c9l\u00e8ve \u00e0 l\u2019\u0153uvre, \u00e7a co\u00fbte 25 \u20ac \u00ab d\u00e9j\u00e0 \u00bb\nBolok\u0254ni b\u025b baara k\u025b ni \u0272\u025bg\u025b ye\n\u07d2\u07de\u07cf \u07d3\u07ca\u07d9\u07ca\nfin"
    b = L.Server(BOLOKONI_OVERLAY="off"); b("open_application", name="Notepad"); b("window", window="Notepad", action="left")
    i = gui(); say("focus", w.class_of(i.focus) if i.focus else None, "in", w.class_of(w.foreground()), [w.class_of(c) for c in w._all(w.foreground())][:12], "layout", hex(w.layout() or 0))
    packet = lambda c: w._send(w._key(0, ord(c), 4), w._key(0, ord(c), 6))
    def once(name, send, pause):
        b("window", window="Notepad", action="focus"); b("key", keys="ctrl+a"); b("key", keys="delete"); time.sleep(0.3); t = time.monotonic()
        for c in text:
            if c == "\n": w.key(13, True); w.key(13, False); time.sleep(pause)
            else: send(c, pause)
        took = time.monotonic() - t; time.sleep(1.5); b("key", keys="ctrl+a"); b("key", keys="ctrl+c"); time.sleep(0.3); got = w.clipboard_get().replace("\r", "\n")
        say(f"{name}, {pause * 1000:.0f} ms: {'RIGHT' if got == text else 'WRONG'} in {took:.1f} s", "" if got == text else repr(got)[:230])
    def alone(c, pause): packet(c); time.sleep(pause)
    def real(c, pause): w.character(c); time.sleep(pause)
    def careful(c, pause):
        if w._key_of(c): w.character(c); time.sleep(0.006)
        else: time.sleep(pause); packet(c); time.sleep(pause)
    for name, send, pauses in (("characters alone", alone, (0.006, 0.03, 0.06)), ("real keys", real, (0.006, 0.02)), ("real keys, characters alone apart", careful, (0.015, 0.03, 0.06, 0.1))):
        for p in pauses: safe(lambda: once(name, send, p))
    L.picture("notepad"); b.stop()


w.real_pixels(); w.short_sleeps(); print(L.screen(1600, 900)); time.sleep(1)
{"office": office, "notepad": notepad}[sys.argv[1]]()

"""How may the Notepad of Windows 11 be typed in without losing a key? Prints, checks nothing. Temporary."""
import os, sys, time
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_windows as L
from bolokoni_mcp import winapi as w
T0 = time.monotonic()
def say(*a): print(f"{time.monotonic() - T0:6.1f}", *a, flush=True)
TEXT = "Le Mali sera au Top de sa technologie, 0123456789 (100 %) & \"oui\" ; if (a[0] != b{1}) \\ | ~\n\u00c9l\u00e8ve \u00e0 l\u2019\u0153uvre, \u00e7a co\u00fbte 25 \u20ac \u00ab d\u00e9j\u00e0 \u00bb\nBolok\u0254ni b\u025b baara k\u025b ni \u0272\u025bg\u025b ye\n\u07d2\u07de\u07cf \u07d3\u07ca\u07d9\u07ca\nfin"


def paced(times, pause, apart=False):
    """Wait for some answers after each key, then a pause. apart: Shift is held longer than its key."""
    def wait():
        for _ in range(times): w.answers(focus, 5)
    def one(c):
        if c == "\n": w.key(13, True); w.key(13, False)
        elif apart and w._key_of(c) and w._key_of(c)[1]:
            vk, scan = w._key_of(c)[0], w.user32.MapVirtualKeyExW(w._key_of(c)[0], 0, w.layout())
            w._send(w._key(0x10, 0x2A, 0)); wait(); time.sleep(0.004); w._send(w._key(vk, scan, 0), w._key(vk, scan, 2)); wait(); time.sleep(0.004); w._send(w._key(0x10, 0x2A, 2))
        else: w.character(c)
        wait(); time.sleep(pause)
    return one


w.real_pixels(); w.short_sleeps(); print(L.screen(1600, 900)); time.sleep(1)
b = L.Server(BOLOKONI_OVERLAY="off"); b("open_application", name="Notepad"); b("window", window="Notepad", action="left"); time.sleep(1)
focus = w.keyboard().focus; say("focus", w.class_of(focus))
WAYS = {"no wait, 6 ms": paced(0, 0.006), "1 answer, 6 ms": paced(1, 0.006), "3 answers, 6 ms": paced(3, 0.006), "3 answers, 12 ms": paced(3, 0.012), "3 answers, 20 ms": paced(3, 0.02),
        "no wait, 20 ms": paced(0, 0.02), "Shift apart, 3 answers, 6 ms": paced(3, 0.006, True), "Shift apart, 3 answers, 12 ms": paced(3, 0.012, True)}
mine = [k for i, k in enumerate(WAYS) if i % 2 == int(sys.argv[1])]
for turn in range(4):
    for name in mine:
        try:
            b("window", window="Notepad", action="focus"); b("key", keys="ctrl+a"); b("key", keys="delete"); time.sleep(0.3); t = time.monotonic()
            for c in TEXT: WAYS[name](c)
            took = time.monotonic() - t; time.sleep(1.0); shown = w.UI.field_text(); b("key", keys="ctrl+a"); b("key", keys="ctrl+c"); time.sleep(0.3); got = w.clipboard_get().replace("\r", "\n")
            say(f"{name}: {'RIGHT' if got == TEXT else 'WRONG'} in {1000 * took / len(TEXT):.0f} ms a letter", "" if got == TEXT else repr(got)[:200], "" if shown == got else f"| read as {(shown or '')[-60:]!r}")
        except Exception as e: say(name, type(e).__name__, str(e)[:200])
b.stop()

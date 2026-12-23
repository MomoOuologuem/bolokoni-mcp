"""Temporary. When does a new window of LibreOffice describe itself, and what brings it back when it does not?"""
import ctypes
import ctypes.wintypes
import os
import subprocess
import sys
import tempfile
import time
from ctypes import byref, c_int, c_size_t, c_void_p as P

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from bolokoni_mcp import winapi as w

SOFFICE = r"C:\Program Files\LibreOffice\program\soffice.exe"
BEGAN = time.monotonic()
u = w.user32


def say(*a):
    print(f"{time.monotonic() - BEGAN:6.1f}", *a, flush=True)


def client(hwnd, ms=1000):
    """Does the window give its accessible object? Its number, or 0."""
    answer = c_size_t()
    ok = u.SendMessageTimeoutW(hwnd, 0x3D, 0, 0xFFFFFFFC, 2, ms, byref(answer))
    if ok and answer.value:
        given = P()
        if w.oleacc.ObjectFromLresult(answer.value, byref(w.GUID("618736E0-3C3D-11CF-810C-00AA00389B71")), 0, byref(given)) >= 0 and given.value:
            w.Com(given.value)
        return answer.value
    return 0 if ok else -1


def count(hwnd):
    root = w.UI.start()
    t = time.monotonic()
    try:
        top = root.get(6, (w.W.HWND,), hwnd)
        found = top.get(8, (c_int, P, P), 7, w.UI.shown.at, w.UI.wanted.at)
        return found.number(3) if found else 0, round(time.monotonic() - t, 2)
    except OSError as e:
        return str(e), round(time.monotonic() - t, 2)


def frames():
    return [h for h in w._all() if w._visible(h) and w.class_of(h) == "SALFRAME"]


def key(vk):
    for up in (0, 2):
        u.keybd_event(vk, 0, up, 0)
        time.sleep(0.05)


def quiet(hwnd, need, limit=20):
    """Wait until the window answers at once for a while: it is done with its start."""
    end, since, worst = time.monotonic() + limit, time.monotonic(), 0
    while time.monotonic() < end:
        t, answer = time.monotonic(), c_size_t()
        u.SendMessageTimeoutW(hwnd, 0, 0, 0, 2, 2000, byref(answer))
        took = time.monotonic() - t
        if took > 0.05:
            since, worst = time.monotonic(), max(worst, took)
        if time.monotonic() - since > need:
            break
        time.sleep(0.01)
    return round(worst, 2)


KNOWN = {}  # numbers of the processes seen before


def ask(what, hwnd):
    t = time.monotonic()
    try:
        found = w.UI.elements(hwnd)
    except RuntimeError as e:
        found = []
        say(f"      {what}: {e}")
    took = time.monotonic() - t
    raw = count(hwnd)[0]
    say(f"      {what}: {len(found)} elements in {took:.2f} s, {raw} in all, {'GOOD' if isinstance(raw, int) and raw > 100 else 'WRONG'}")
    return found


def number(hwnd):
    pid = ctypes.wintypes.DWORD()
    u.GetWindowThreadProcessId(hwnd, byref(pid))
    return pid.value


def new_frame(before, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        hwnd = next((h for h in frames() if h not in before), None)
        if hwnd:
            return hwnd
        time.sleep(0.005)
    return None


def start(n, load, app):
    before, began = set(frames()), time.monotonic()
    folder = tempfile.mkdtemp()
    subprocess.Popen([SOFFICE, *([app] if app else []), "--norestore", "-env:UserInstallation=file:///" + folder.replace("\\", "/")])
    hwnd = new_frame(before, 60)
    pid = number(hwnd)
    again, KNOWN[pid] = KNOWN.get(pid), n
    say(f"#{n} {(app or 'home')[2:]:6} {'busy' if load else 'calm'} window after {time.monotonic() - began:4.1f} s, process {pid}" + (f" ALREADY SEEN at #{again}" if again else ""))
    ask("first question", hwnd)
    for _ in range(3):  # the tip of the day may be in front
        key(0x1B)
    w.bring_forward(hwnd)
    time.sleep(0.5)
    if app:
        for k, up in ((0x12, 0), (0x46, 0), (0x46, 2), (0x12, 2)):  # alt+F
            u.keybd_event(k, 0, up, 0)
        end = time.monotonic() + 3
        while time.monotonic() < end and not w.popups(hwnd):
            time.sleep(0.02)
        time.sleep(0.3)
        t = time.monotonic()
        menu = [len(w.UI.elements(h)) for h in w.popups(hwnd)]
        took = time.monotonic() - t
        t = time.monotonic()
        lines = [e.name + ("" if not e.away else " (away)") for e in w.UI.elements(hwnd) if e.role == "menu item"]
        say(f"      menu open: {menu} from itself in {took:.2f} s; from its window in {time.monotonic() - t:.2f} s: {len(lines)}: {', '.join(lines[:60])}".encode("ascii", "replace").decode())
        key(0x1B)
        key(0x1B)
        time.sleep(0.3)
    before = set(frames())
    for k, up in ((0x11, 0), (0x4E, 0), (0x4E, 2), (0x11, 2)):  # ctrl+N: another window of the same process, or the same one with a document
        u.keybd_event(k, 0, up, 0)
    second = new_frame(before, 6)
    if second:
        ask("a second window", second)
    else:
        time.sleep(1)
        ask(f"the same window, now {ascii(w.window(hwnd)['title'])}", hwnd)
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    end = time.monotonic() + 8
    while time.monotonic() < end and u.IsWindow(hwnd):
        time.sleep(0.1)
    time.sleep(0.5)


w.UI.start()
n = wrong = 0
while time.monotonic() - BEGAN < float(sys.argv[1]) and wrong < 3:
    for load, app in ((True, "--writer"), (False, "--calc"), (True, None), (False, "--writer"), (True, "--calc")):
        if time.monotonic() - BEGAN > float(sys.argv[1]):
            break
        n += 1
        busy = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(2 * os.cpu_count() if load else 0)]
        try:
            start(n, load, app)
        except Exception as e:
            wrong += 1
            say(f"#{n} error: {e!r}")
        for p in busy:
            p.kill()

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


def start(n, how, load, app="--writer"):
    before = set(frames())
    folder = tempfile.mkdtemp()
    subprocess.Popen([SOFFICE, app, "--norestore", "-env:UserInstallation=file:///" + folder.replace("\\", "/")])
    t0, hwnd = time.monotonic(), None
    while time.monotonic() - t0 < 60 and not hwnd:
        hwnd = next((h for h in frames() if h not in before), None)
        time.sleep(0.005)
    seen = time.monotonic()
    line = f"#{n} {app[2:]:6} {how:9} {'busy' if load else 'calm'} window after {seen - t0:4.1f} s"
    good = lambda: isinstance(count(hwnd)[0], int) and count(hwnd)[0] > 100
    if how == "bolokoni":
        t = time.monotonic()
        try:
            got = len(w.UI.elements(hwnd))
        except RuntimeError as e:
            got = str(e)
        say(line, f"| {got} elements in {time.monotonic() - t:.2f} s, {'GOOD' if good() else 'WRONG ' + str(count(hwnd))}", repr(w.window(hwnd)["title"].encode("ascii", "replace")))
        for _ in range(3):  # the tip of the day may be in front
            key(0x1B)
        w.bring_forward(hwnd)
        time.sleep(0.5)
        for keys in ((0x12, 0x46), (0x11, 0x4F)):  # alt+F, ctrl+O
            for k in keys:
                u.keybd_event(k, 0, 0, 0)
            for k in reversed(keys):
                u.keybd_event(k, 0, 2, 0)
            end = time.monotonic() + 3
            while time.monotonic() < end and not w.popups(hwnd) and w.in_use(hwnd) == hwnd:
                time.sleep(0.02)
            for h in w.popups(hwnd) or [w.in_use(hwnd)]:
                t = time.monotonic()
                try:
                    got = [e.name for e in w.UI.elements(h)]
                except RuntimeError as e:
                    got = [str(e)]
                say(f"      {'alt+F' if keys[0] == 0x12 else 'ctrl+O'}: {w.class_of(h)} {len(got)} elements in {time.monotonic() - t:.2f} s: {', '.join(got[:5])}".encode("ascii", "replace").decode())
            key(0x1B)
            key(0x1B)
            time.sleep(0.3)
    else:
        say(line, f"| asked at once: {count(hwnd)}")
        time.sleep(3)

        def other():
            u.ShowWindowAsync(hwnd, 6)
            time.sleep(0.7)
            u.ShowWindowAsync(hwnd, 9)

        def away():
            u.ShowWindowAsync(hwnd, 0)
            time.sleep(0.5)
            u.ShowWindowAsync(hwnd, 5)
        for name, act in (("waiting", lambda: None), ("Escape", lambda: key(0x1B)), ("F10", lambda: (key(0x79), time.sleep(0.5), key(0x1B))), ("minimized and back", other), ("hidden and shown", away),
                          ("a second window", lambda: subprocess.Popen([SOFFICE, app, "-env:UserInstallation=file:///" + folder.replace("\\", "/")]))):
            u.SetForegroundWindow(hwnd)
            act()
            time.sleep(1.5)
            say(f"      after {name}: object {client(hwnd)}, uia {count(hwnd)}")
            if good():
                break
    pid = ctypes.wintypes.DWORD()
    u.GetWindowThreadProcessId(hwnd, byref(pid))
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid.value)], capture_output=True)
    end = time.monotonic() + 8
    while time.monotonic() < end and u.IsWindow(hwnd):
        time.sleep(0.1)
    time.sleep(0.5)


w.UI.start()
n = wrong = 0
while time.monotonic() - BEGAN < float(sys.argv[1]) and wrong < 4:
    for load, how, app in ((True, "bolokoni", "--writer"), (False, "bolokoni", "--writer"), (True, "bolokoni", "--calc"), (False, "bolokoni", "--calc"), (n > 0 and n < 6, "spoiled", "--writer")):
        if time.monotonic() - BEGAN > float(sys.argv[1]) or how == "spoiled" and n > 12:
            continue
        n += 1
        busy = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(2 * os.cpu_count() if load else 0)]
        try:
            start(n, how, load, app)
        except Exception as e:
            wrong += 1
            say(f"#{n} {how}: {e!r}")
        for p in busy:
            p.kill()

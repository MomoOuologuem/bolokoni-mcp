"""What this Windows allows for the drawings: can they be left out of images, and how? Prints, checks nothing."""
import ctypes, os, sys, time
from ctypes import byref, c_int, c_long, c_ubyte, c_ulong, c_void_p, wintypes as W
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bolokoni_mcp import winapi as w, overlay_windows as o
u, g = w.user32, w.gdi32
w.real_pixels(); w.start_gdiplus()
dwm = ctypes.WinDLL("dwmapi")
g.GetPixel.argtypes = [c_void_p, c_int, c_int]; g.GetPixel.restype = c_ulong
u.SetWindowLongPtrW.argtypes = [W.HWND, c_int, ctypes.c_size_t]
u.SetLayeredWindowAttributes.argtypes = [W.HWND, c_ulong, c_ubyte, c_ulong]
u.GetWindowDisplayAffinity.argtypes = [W.HWND, c_void_p]
MAGENTA = 0xFF00FF


def pump(seconds):
    message, end = (c_ubyte * 64)(), time.monotonic() + seconds
    while time.monotonic() < end:
        while u.PeekMessageW(message, None, 0, 0, 1):
            u.DispatchMessageW(message)
        time.sleep(0.005)


def image(op=0x00CC0020):
    """What an image of the screen has in the middle of the test window."""
    screen = u.GetDC(None); dc = g.CreateCompatibleDC(screen); bmp = g.CreateCompatibleBitmap(screen, 300, 200); old = g.SelectObject(dc, bmp)
    began = time.perf_counter()
    g.BitBlt(dc, 0, 0, 300, 200, screen, 600, 400, op)
    took = time.perf_counter() - began
    v = g.GetPixel(dc, 150, 100)
    g.SelectObject(dc, old); g.DeleteObject(bmp); g.DeleteDC(dc); u.ReleaseDC(None, screen)
    return v == MAGENTA


class Drawn:
    def __init__(self, layered, before, how):
        ex = (0x80000 if layered else 0) | (0x20 if layered else 0) | 0x8 | 0x80 | 0x08000000
        self.h = u.CreateWindowExW(ex, "STATIC", None, 0x80000000, 600, 400, 300, 200, None, None, None, None)
        self.said = []
        if before: self.hide()
        if how == "later":
            r = u.SetWindowLongPtrW(self.h, -20, ex | 0x80000 | 0x20); self.said.append(f"layered later {bool(u.GetWindowLongPtrW(self.h, -20) & 0x80000)}")
        if how in ("picture", "later"): self.picture()
        if how == "alpha": self.said.append(f"alpha {u.SetLayeredWindowAttributes(self.h, 0, 255, 2)}")
        u.ShowWindow(self.h, 4)
        if how in ("alpha", "plain"): self.fill()
        if before is False: pump(0.1); self.hide()

    def hide(self, what=0x11):
        ctypes.set_last_error(0); ok = u.SetWindowDisplayAffinity(self.h, what); e = ctypes.get_last_error(); now = c_ulong()
        u.GetWindowDisplayAffinity(self.h, byref(now)); self.said.append(f"affinity {what:#x} {bool(ok)} error {e} now {now.value:#x}")

    def picture(self):
        self.dc, bits = g.CreateCompatibleDC(None), c_void_p()
        self.b = g.CreateDIBSection(self.dc, byref(o.BitmapInfo(40, 300, -200, 1, 32)), 0, byref(bits), None, 0); g.SelectObject(self.dc, self.b)
        ctypes.memmove(bits, b"\xff\x00\xff\xff" * 60000, 240000)
        ok = u.UpdateLayeredWindow(self.h, None, byref(w.POINT(600, 400)), byref(w.POINT(300, 200)), self.dc, byref(w.POINT(0, 0)), 0, byref(o.Blend(0, 0, 255, 1)), 2)
        self.said.append(f"picture {bool(ok)}")

    def fill(self):
        dc = u.GetDC(self.h); brush = g.CreateSolidBrush(MAGENTA); u.FillRect(dc, byref(w.RECT(0, 0, 300, 200)), brush); g.DeleteObject(brush); u.ReleaseDC(self.h, dc)


print("Windows", sys.getwindowsversion()[:3], "composition", end=" ")
on = c_int(); dwm.DwmIsCompositionEnabled(byref(on)); print(bool(on.value), "remote session", bool(u.GetSystemMetrics(0x1000)))
for name, layered, before, how in (("as now", True, True, "picture"), ("after its picture", True, False, "picture"), ("layered after", False, True, "later"),
                                   ("one alpha, before", True, True, "alpha"), ("one alpha, after", True, False, "alpha"), ("not layered", False, True, "plain"),
                                   ("nothing asked", True, None, "picture")):
    d = Drawn(layered, before, how); pump(0.35)
    print(f"{name:20} {'; '.join(d.said):95} in an image: {image()}, with CAPTUREBLT: {image(0x40CC0020)}")
    if name == "nothing asked":
        # how long does it take to be out of images once hidden?
        for way, off, back in (("ShowWindow", lambda: u.ShowWindow(d.h, 0), lambda: u.ShowWindow(d.h, 4)),
                               ("ShowWindowAsync", lambda: u.ShowWindowAsync(d.h, 0), lambda: u.ShowWindowAsync(d.h, 4)),
                               ("alpha 0", lambda: u.UpdateLayeredWindow(d.h, None, None, None, None, None, 0, byref(o.Blend(0, 0, 0, 1)), 2),
                                lambda: u.UpdateLayeredWindow(d.h, None, None, None, None, None, 0, byref(o.Blend(0, 0, 255, 1)), 2))):
            took = []
            for _ in range(6):
                began = time.perf_counter(); off()
                while image() and time.perf_counter() - began < 1: pump(0.001)
                took.append(1000 * (time.perf_counter() - began)); back(); pump(0.1)
            flush = []
            for _ in range(6):
                off(); pump(0.002); began = time.perf_counter(); dwm.DwmFlush(); flush.append((round(1000 * (time.perf_counter() - began)), image())); back(); pump(0.1)
            print(f"   {way}: gone from images after {[round(v) for v in took]} ms; after DwmFlush (ms, still there): {flush}")
    u.DestroyWindow(d.h); pump(0.05)

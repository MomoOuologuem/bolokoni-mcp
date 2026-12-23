"""Films a scene on a real Windows desktop: three agents search the web, write a summary and a work agenda, and open the folder.

    python tests/film_windows.py film.mp4 [--rehearse]

--rehearse goes on after an error, and prints what is on the screen at each step, to prepare the scene.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_windows as L  # noqa: E402
from bolokoni_mcp import winapi as w  # noqa: E402

REHEARSE = "--rehearse" in sys.argv
FOLDER = os.path.join(os.path.expanduser("~"), "Documents", "Veille IA")
T0 = time.monotonic()


def say(s):
    print(f"{time.monotonic() - T0:6.1f} {s}", flush=True)


class Agent:
    def __init__(self, server, name):
        self.server, self.name = server, name

    def __call__(self, tool, **args):
        began = time.monotonic()
        try:
            said = self.server(tool, agent=self.name, **args)
            word = "ok "
        except L.Refused as e:
            said, word = str(e), "ERR"
        say(f"{word} {self.name:9} {tool} {json.dumps(args, ensure_ascii=False)[:90]} ({time.monotonic() - began:.2f} s) {said[:260]!r}")
        if word == "ERR" and not REHEARSE:
            raise SystemExit("the scene stopped")
        return said


def look(b, name, words=True):
    """What is on the screen, for the one who prepares the scene."""
    if not REHEARSE:
        return
    L.picture(name)
    if words:
        try:
            said = b("find_elements", agent="Regard")
        except L.Refused as e:
            said = str(e)
        print(f"--- {name}: {len(said.splitlines())} elements\n" + "\n".join("    " + x[:150] for x in said.splitlines()[:70]), flush=True)


def part(name):
    def wrap(f):
        def run(*a):
            say(f"=== {name}")
            try:
                f(*a)
            except (Exception, SystemExit) as e:  # noqa: BLE001
                if not REHEARSE:
                    raise
                say(f"!!! {name}: {e!r}")
                print(traceback.format_exc()[-900:], flush=True)
                L.picture("accident-" + re.sub(r"\W+", "-", name))
        return run
    return wrap


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    w.real_pixels()
    print("screen:", L.screen(1600, 900), flush=True)
    time.sleep(1.5)
    print(f"Windows {sys.getwindowsversion()[:3]}, screen {w.screen_size()} at {w.display_scale():.2f}", flush=True)
    os.makedirs(FOLDER, exist_ok=True)
    names = sorted(a[0] for a in w.applications())
    print("Start menu:", " | ".join(names), flush=True)
    b = L.Server(BOLOKONI_OVERLAY_RECORD="1")
    awa, moussa, fatoumata = (Agent(b, n) for n in ("Awa", "Moussa", "Fatoumata"))
    out = open(os.path.join(L.WORK, "ffmpeg.txt"), "wb")
    film = subprocess.Popen(["ffmpeg", "-y", "-f", "gdigrab", "-framerate", "25", "-draw_mouse", "0", "-i", "desktop", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
                             "-pix_fmt", "yuv420p", sys.argv[1]], stdin=subprocess.PIPE, stdout=out, stderr=out)
    time.sleep(1.5)

    @part("web")
    def web():
        awa("open_application", name="Brave")
        look(b, "brave")
        awa("window", window="Brave", action="right")
        awa("click_element", name="Address and search bar", app="Brave")
        awa("type_text", text="google.com/?hl=fr\n")
        time.sleep(2.5)
        look(b, "google")
        awa("list_windows")
        awa("type_text", text="derni\u00e8res tendances de l\u2019IA dans le monde\n")
        time.sleep(3)
        look(b, "results")
        awa("scroll", x=960, y=420, direction="down", amount=5)
        time.sleep(0.5)
        look(b, "results-2")
        awa("click_element", name="Address and search bar", app="Brave")
        awa("type_text", text="news.google.com/search?q=intelligence artificielle tendances&hl=fr&gl=FR&ceid=FR:fr\n")
        time.sleep(4)
        look(b, "news")

    @part("writer")
    def writer():
        moussa("list_windows")
        moussa("open_application", name="LibreOffice Writer")
        moussa("window", window="Writer", action="left")
        look(b, "writer")
        moussa("list_windows")
        path = L.Follow()
        moussa("type_text", text="Tendances mondiales de l\u2019IA\n")
        print("   cursor while typing:", [(round(t - path.path[0][0], 2), x, y) for t, x, y in path.stop()][:60] if path.path else "none")
        path = L.Follow()
        moussa("type_text", text="1. Les agents passent \u00e0 l\u2019action : ils encha\u00eenent des t\u00e2ches enti\u00e8res dans plusieurs logiciels, sous contr\u00f4le humain.\n2. Deuxi\u00e8me ligne, avec \u00ab guillemets \u00bb et 25 %.\n")
        print("   cursor while typing:", [(round(t - path.path[0][0], 2), x, y) for t, x, y in path.stop()][:120] if path.path else "none")
        look(b, "writer-typed")
        moussa("key", keys="ctrl+s")
        time.sleep(1.2)
        look(b, "save-as")
        moussa("list_windows")
        moussa("type_text", text=os.path.join(FOLDER, "Tendances IA.docx") + "\n")
        time.sleep(1.5)
        look(b, "keep-format")
        moussa("list_windows")
        moussa("key", keys="enter")
        time.sleep(1.5)
        look(b, "writer-saved", False)
        print("files:", os.listdir(FOLDER))

    @part("calc")
    def calc():
        fatoumata("list_windows")
        fatoumata("open_application", name="LibreOffice Calc")
        fatoumata("window", window="Calc", action="left")
        look(b, "calc")
        fatoumata("list_windows")
        path = L.Follow()
        fatoumata("type_text", text="Agenda de travail\nJour\tAwa\tMoussa\tFatoumata\nLundi\tVeille IA\tR\u00e9daction\tPlanning\n")
        print("   cursor while typing:", [(round(t - path.path[0][0], 2), x, y) for t, x, y in path.stop()][:80] if path.path else "none")
        look(b, "calc-typed", False)
        fatoumata("key", keys="ctrl+s")
        time.sleep(1.2)
        fatoumata("type_text", text=os.path.join(FOLDER, "Agenda de travail.xlsx") + "\n")
        time.sleep(1.5)
        look(b, "calc-format", False)
        fatoumata("key", keys="enter")
        time.sleep(1.2)
        look(b, "calc-saved", False)
        print("files:", os.listdir(FOLDER))

    @part("explorer")
    def explorer():
        awa("list_windows")
        awa("open_application", name="File Explorer")
        awa("window", window="File Explorer", action="right")
        look(b, "explorer")
        awa("click_element", name="Documents", app="File Explorer", double=True)
        time.sleep(0.8)
        look(b, "documents")
        awa("click_element", name="Veille IA", app="Documents", double=True)
        time.sleep(0.8)
        look(b, "folder")
        awa("window", window="Veille IA", action="right")

    for f in (web, writer, calc, explorer):
        f()
    time.sleep(1)
    film.stdin.write(b"q")
    film.stdin.close()
    film.wait(20)
    out.close()
    print("ffmpeg:", open(out.name, encoding="utf-8", errors="replace").read()[-500:].replace("\r", "\n"))
    say("open: " + "; ".join(f"{x['app']} - {x['title']}" for x in w.windows()))
    shutil.copytree(FOLDER, "folder", dirs_exist_ok=True)
    b.stop()
    print("the server wrote:", open(b.errors, encoding="utf-8", errors="replace").read()[-1500:])


if __name__ == "__main__":
    main()

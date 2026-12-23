"""Films Bolokoni at work on a real Windows desktop, in less than a minute.

Awa searches Google for the trends of artificial intelligence, Moussa writes the summary in a Word document, Fatoumata
makes the work agenda and opens the folder. What they write was prepared beforehand, from sources that were read one by one.

    python tests/film_windows.py film.mp4 [--images]

--images also prints images of some moments, in base64, and what is on the screen when something goes wrong.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_windows as L  # noqa: E402
from bolokoni_mcp import winapi as w  # noqa: E402

OFFICE = r"C:\Program Files\LibreOffice\program\soffice.exe"
FOLDER = os.path.join(os.path.expanduser("~"), "Documents", "Veille IA")
SEARCH = "derni\u00e8res tendances de l\u2019IA dans le monde"
SECOND = "RobotsMali livres en bambara avec l\u2019IA"
TITLE = "Tendances mondiales de l\u2019IA, d\u00e9cembre 2026"
TRENDS = [
    ("Agents", "40 % des grandes entreprises les d\u00e9ploient \u00e0 grande \u00e9chelle, contre 27 % un an plus t\u00f4t (McKinsey)."),
    ("\u00c9tats-Unis et Chine", "l\u2019\u00e9cart entre leurs meilleurs mod\u00e8les n\u2019\u00e9tait plus que de 2,7 % en mars (Stanford)."),
    ("\u00c9nergie", "les centres de donn\u00e9es passeraient de 415 TWh en 2024 \u00e0 945 TWh en 2030 (AIE)."),
    ("R\u00e8gles", "depuis le 2 d\u00e9cembre, l\u2019Europe impose de marquer les contenus cr\u00e9\u00e9s par IA (Commission europ\u00e9enne)."),
    ("Langues africaines", "RobotsMali a produit plus de 100 livres pour enfants, surtout en bambara, avec l\u2019aide de l\u2019IA."),
]
AGENDA = [["Agenda de travail, du 4 au 8 janvier 2027"], ["Jour", "Matin", "Apr\u00e8s-midi", "Responsable"], ["Lundi", "Veille IA", "R\u00e9sum\u00e9", "Awa"],
          ["Mardi", "R\u00e9daction", "Relecture", "Moussa"], ["Mercredi", "R\u00e9union", "Planning", "Fatoumata"], ["Jeudi", "Formation", "Essais", "Awa"],
          ["Vendredi", "Bilan", "Envoi", "Moussa"]]
T0 = time.monotonic()


def say(s):
    print(f"{time.monotonic() - T0:6.1f} {s}", flush=True)


class Agent:
    """Speaks to Bolokoni under its own name, as an assistant does."""

    def __init__(self, server, name):
        self.server, self.name = server, name

    def __call__(self, tool, **args):
        began = time.monotonic()
        try:
            said = self.server(tool, agent=self.name, **args)
        except L.Refused as e:
            say(f"ERR {self.name:9} {tool} {json.dumps(args, ensure_ascii=False)[:90]}: {str(e)[:500]}")
            L.picture("accident")
            raise
        say(f"ok  {self.name:9} {tool} {json.dumps(args, ensure_ascii=False)[:90]} ({time.monotonic() - began:.2f} s) {said[:200]!r}")
        return said


def words_of(path, part, tag):
    """Texts of a Word or Excel file, one for each paragraph or cell."""
    with zipfile.ZipFile(path) as z:
        xml = z.read(part).decode()
    return ["".join(re.findall(r"<(?:w:)?t(?: [^>]*)?>([^<]*)</(?:w:)?t>", p)).replace("\u00a0", " ").replace("\u202f", " ") for p in re.findall(rf"<{tag}[ >].*?</{tag}>", xml, re.S)]


def close_all(exe):
    for x in w.windows():
        if x["exe"].lower() == exe:
            w.close(x["hwnd"])


class Checked(RuntimeError):
    """Google wants to know whether a person is there: only a person may answer, so the scene stops."""


def person_wanted(b):
    if "Validation de votre demande" in b("find_elements", name="Validation de votre demande", app="Brave") or "google.com/sorry" in b("list_windows"):
        L.picture("google-asks")
        raise Checked("Google asks who is there: the scene stops here, nothing is done to get past it")


def google(b):
    """The search box of Google, once its advertisement for Chrome is put away."""
    try:
        b("wait_for", window="Google - Brave", timeout=5)
    except L.Refused:  # Brave began with another page
        b("key", keys="ctrl+l")
        b("type_text", text="google.com/?hl=fr\n", char_delay=0.03)
    b("wait_for", name="Rech.", app="Brave", timeout=12)
    if "Ne pas utiliser Chrome" in b("find_elements", name="Ne pas utiliser Chrome", app="Brave"):
        b("click_element", name="Ne pas utiliser Chrome", app="Brave")
    b("click_element", name="Rech.", app="Brave")


def shields_presented():
    """Brave presents its shields once, in a bubble over the page: this new profile has seen it."""
    path = os.path.join(os.environ["LOCALAPPDATA"], "BraveSoftware", "Brave-Browser", "User Data", "Local State")
    with open(path, encoding="utf-8") as f:
        state = json.load(f)
    state.setdefault("brave", {}).setdefault("onboarding", {})["last_shields_icon_highlighted_time"] = str(int((time.time() + 11644473600) * 1e6))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f)


def ready(b):
    """What would take time in the film: the first start of each program, and what this machine had open."""
    for x in w.windows():  # the console of GitHub
        w.show(x["hwnd"], "minimize")
    os.makedirs(FOLDER, exist_ok=True)
    subprocess.Popen([OFFICE, "--writer", "--norestore"])
    L.until(lambda: L.window_named("Writer"), 90, 0.2)
    time.sleep(3)
    subprocess.run(["taskkill", "/f", "/im", "soffice.bin", "/im", "soffice.exe"], capture_output=True)
    time.sleep(1)
    subprocess.Popen([OFFICE, "--quickstart", "--nologo", "--norestore"])
    for first in (True, False):  # Brave welcomes its user the first time, then Google speaks of Chrome
        b("open_application", name="Brave")
        time.sleep(4)
        if not first:
            google(b)
            time.sleep(4)
            google(b)
        L.picture(f"ready-Brave-{first}")
        close_all("brave.exe")
        L.until(lambda: "brave.exe" not in subprocess.run(["tasklist"], capture_output=True, text=True).stdout.lower(), 8, 0.5)
        if first:
            shields_presented()
    b("open_application", name="File Explorer")
    time.sleep(1)
    close_all("explorer.exe")
    time.sleep(1)
    say("open: " + "; ".join(f"{x['app']} - {x['title']}" for x in w.windows() if not x["min"]))


def scene(awa, moussa, fatoumata):
    awa("open_application", name="Brave")
    awa("window", window="Brave", action="right")
    google(awa)
    awa("type_text", text=SEARCH + "\n", char_delay=0.025)
    awa("wait_for", window="monde - Recherche Google", timeout=10)
    time.sleep(1.2)
    person_wanted(awa)
    L.picture("search")
    for n in range(3):
        awa("scroll", x=960, y=430, direction="down", amount=6)
        time.sleep(0.9)
        L.picture(f"results-{n}")
    awa("click_element", name="Rech.", app="Brave")
    awa("key", keys="ctrl+a")
    awa("type_text", text=SECOND + "\n", char_delay=0.02)
    awa("wait_for", window="bambara", timeout=10)
    time.sleep(1.0)
    person_wanted(awa)
    L.picture("second-search")
    awa("scroll", x=960, y=430, direction="down", amount=2)
    time.sleep(0.8)

    moussa("list_windows")
    moussa("open_application", name="LibreOffice Writer")
    moussa("window", window="Writer", action="left")
    moussa("key", keys="ctrl+1")
    moussa("type_text", text=TITLE + "\n", char_delay=0.02)
    moussa("key", keys="shift+f12")
    path = L.Follow()
    for n, (name, words) in enumerate(TRENDS):
        moussa("key", keys="ctrl+b")
        moussa("type_text", text=name, char_delay=0.012)
        moussa("key", keys="ctrl+b")
        moussa("type_text", text=f" : {words}" + "\n" * (n + 1 < len(TRENDS)), char_delay=0.009)
    path = path.stop()
    say(f"the cursor of Moussa was seen at {len(path)} places on {len({y for _t, _x, y in path})} heights")
    L.picture("summary")
    moussa("key", keys="ctrl+s")
    moussa("wait_for", window="Save As", timeout=6)
    moussa("type_text", text=os.path.join(FOLDER, "Tendances IA.docx") + "\n")

    fatoumata("list_windows")
    fatoumata("open_application", name="LibreOffice Calc")
    fatoumata("window", window="Calc", action="left")
    path = L.Follow()
    fatoumata("type_text", text="\n".join("\t".join(r) for r in AGENDA) + "\n", char_delay=0.012)
    path = path.stop()
    say(f"the cursor of Fatoumata was seen at {len(path)} places on {len({y for _t, _x, y in path})} heights")
    for keys in ("ctrl+home", "shift+down", "shift+space", "ctrl+b"):  # the title and the heads of the columns
        fatoumata("key", keys=keys)
    L.picture("agenda")
    fatoumata("key", keys="ctrl+s")
    fatoumata("wait_for", window="Save As", timeout=6)
    fatoumata("type_text", text=os.path.join(FOLDER, "Agenda de travail.xlsx") + "\n")

    fatoumata("open_application", name="File Explorer")
    fatoumata("window", window="File Explorer", action="right")
    fatoumata("click_element", name="Documents", app="File Explorer", role="list item", double=True)
    fatoumata("click_element", name="Veille IA", app="Documents", double=True)
    time.sleep(0.6)
    L.picture("folder")
    fatoumata("click_element", name="Agenda de travail", app="Veille IA", double=True)
    time.sleep(1.3)
    fatoumata("click_element", name="Tendances IA", app="Veille IA", double=True)
    time.sleep(2.5)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    w.real_pixels()
    print("screen:", L.screen(1600, 900), flush=True)
    time.sleep(1.5)
    print(f"Windows {sys.getwindowsversion()[:3]}, screen {w.screen_size()} at {w.display_scale():.2f}", flush=True)
    first = L.Server(BOLOKONI_OVERLAY="off")
    ready(first)
    first.stop()
    b = L.Server(BOLOKONI_OVERLAY_RECORD="1", BOLOKONI_STATE_DIR=L.STATE + "-film")
    L.STATE += "-film"
    out = open(os.path.join(L.WORK, "ffmpeg.txt"), "wb")
    film = subprocess.Popen(["ffmpeg", "-y", "-f", "gdigrab", "-framerate", "30", "-draw_mouse", "0", "-i", "desktop", "-c:v", "libx264", "-preset", "ultrafast",
                             "-crf", "16", "-pix_fmt", "yuv420p", sys.argv[1]], stdin=subprocess.PIPE, stdout=out, stderr=out)
    time.sleep(1)
    began = time.monotonic()
    say("=== the scene starts")
    try:
        scene(*(Agent(b, n) for n in ("Awa", "Moussa", "Fatoumata")))
        done = True
    except (L.Refused, RuntimeError) as e:
        done = False
        say(f"!!! {e}")
    took = time.monotonic() - began
    film.stdin.write(b"q")
    film.stdin.close()
    film.wait(20)
    out.close()
    say(f"=== the scene lasted {took:.1f} s; open: " + "; ".join(f"{x['app']} - {x['title']}" for x in w.windows() if not x["min"]))
    print(open(out.name, encoding="utf-8", errors="replace").read()[-300:].replace("\r", "\n"))
    shutil.copytree(FOLDER, "folder", dirs_exist_ok=True)
    b.stop()
    L.group = "film"
    L.check("the whole scene was played", done)
    L.check("it lasts less than a minute", took < 58, f"{took:.1f} s")
    try:
        got = [p for p in words_of(os.path.join(FOLDER, "Tendances IA.docx"), "word/document.xml", "w:p") if p]
        L.check("the Word document holds the summary", got == [TITLE] + [f"{a} : {b}" for a, b in TRENDS], got)
        got = words_of(os.path.join(FOLDER, "Agenda de travail.xlsx"), "xl/sharedStrings.xml", "si")
        L.check("the Excel file holds the agenda", got == list(dict.fromkeys(c for r in AGENDA for c in r)), got)
    except (OSError, KeyError, zipfile.BadZipFile) as e:
        L.check("the two files can be read", False, repr(e))
    said = open(b.errors, encoding="utf-8", errors="replace").read()
    if said.strip():
        print("the server wrote:", said[-1500:])
    print(f"== {L.passed} ok, {len(L.failed)} failed")
    sys.exit(bool(L.failed))


if __name__ == "__main__":
    main()

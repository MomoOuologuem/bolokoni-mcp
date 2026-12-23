"""What do the fields of a web page say about line breaks? Prints, checks nothing. Temporary."""
import os, sys, time
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import live_windows as L
from bolokoni_mcp import winapi as w
L.PAGE = """<!doctype html><html lang="fr"><meta charset="utf-8"><title>Cible Web</title><style>body{font:18px sans-serif}div,textarea{border:1px solid;margin:8px;min-height:90px;width:600px}</style>
<p>Un essai</p><textarea aria-label="Zone A"></textarea><div contenteditable role=textbox aria-label="Zone B"></div>
<div contenteditable role=textbox aria-label="Zone C"><p><br></p></div><div contenteditable="plaintext-only" role=textbox aria-label="Zone D" style="white-space:pre-wrap"></div>
<div contenteditable role=textbox aria-label="Zone E" id=e></div><p>Fin</p>
<script>e.onkeydown=v=>{if(v.key=='Enter'){v.preventDefault();document.execCommand('insertLineBreak')}}</script>"""
w.real_pixels(); w.short_sleeps(); print(L.screen(1600, 900)); time.sleep(1)
b = L.Server(BOLOKONI_OVERLAY="off"); site = L.Site("page")


def key(c):
    if c in "\n\b":
        w.key(13 if c == "\n" else 8, True); w.key(13 if c == "\n" else 8, False)
    else:
        w.character(c)
    w.digested(); time.sleep(0.03)


def look(what):
    out, last = [], None
    for ms in (0, 60, 200, 500):
        time.sleep(ms / 1000)
        def ask(f, *a):
            try:
                return f(*a)
            except OSError as e:
                return f"<{e}>"[:60]
        now = (ask(w.UI.before_caret, 70), ask(w.UI.caret))
        if now != last:
            out.append(f"+{ms} ms {(now[0] or '')[-34:] if now[0] is not None else None!r} {now[1]}")
            last = now
    print(f"    {what:16}", " | ".join(out), flush=True)


places = [os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")]
find = lambda *path: next((p for p in (os.path.join(x, *path) for x in places) if os.path.isfile(p)), None)
prof = os.path.join(L.WORK, "firefox"); os.makedirs(prof, exist_ok=True)
with open(os.path.join(prof, "user.js"), "w") as f:
    f.write('user_pref("termsofuse.bypassNotification", true);user_pref("browser.preonboarding.enabled", false);user_pref("browser.aboutwelcome.enabled", false);user_pref("datareporting.policy.dataSubmissionEnabled", false);user_pref("browser.shell.checkDefaultBrowser", false);')
flags = ["--no-first-run", "--no-default-browser-check", "--disable-sync"]
for name, cmd in (("edge", [find("Microsoft", "Edge", "Application", "msedge.exe"), *flags, "--user-data-dir=" + os.path.join(L.WORK, "edge")]),
                  ("firefox", [find("Mozilla Firefox", "firefox.exe"), "-no-remote", "-profile", prof])):
    if not cmd[0] or name == "edge":
        print("no", name); continue
    print("=====", name, flush=True)
    L.subprocess.Popen(cmd + [site.url])
    b("wait_for", window="Cible Web", timeout=40); b("window", window="Cible Web", action="maximize"); time.sleep(1)
    try:
        print(b("wait_for", name="Zone A", app="Cible Web", timeout=30)[:100])
    except L.Refused as e:
        print(e, b("find_elements", app="Cible Web")[:1500], flush=True)
    for zone in "ABCDE":
        try:
            print("  zone", zone, b("click_element", name=f"Zone {zone}", app="Cible Web")[:60].replace("\n", " "), flush=True)
        except L.Refused as e:
            print("  zone", zone, str(e)[:200], flush=True); continue
        time.sleep(0.3); look("empty")
        for c in "ab": key(c)
        look("ab")
        key("\n"); look("ab, Enter")
        key("c"); look("ab, Enter, c")
        key("\n"); key("\n"); look("... 2 Enters")
        key("d"); look("... d")
        key("\b"); look("... Backspace"); key("\b"); look("... Backspace"); key("e"); look("... e")
    b("window", window="Cible Web", action="close"); time.sleep(1.5)
b.stop()

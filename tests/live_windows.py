"""Checks of Bolokoni on a real Windows desktop.

They open windows of their own, click and type in them through the server, and compare with what those windows
received. Do not use the computer meanwhile:

    python tests/live_windows.py              everything
    python tests/live_windows.py forms web    some groups
    python tests/live_windows.py --images     also print the images, in base64 (for a machine without a screen)
"""
import base64
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from ctypes import byref, c_int, c_uint, c_ulong, c_void_p
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bolokoni_mcp import winapi as w  # noqa: E402

IMAGES = "--images" in sys.argv
WORK = tempfile.mkdtemp(prefix="bolokoni-")
STATE = os.path.join(WORK, "state")
PHRASE = "Le Mali sera au Top de sa technologie"
LINES = [PHRASE, "\u00c9l\u00e8ve \u00e0 l\u2019\u0153uvre, \u00e7a co\u00fbte 25 \u20ac (100 %) & \u00ab d\u00e9j\u00e0 \u00bb !", "Bolok\u0254ni b\u025b baara k\u025b ni \u0272\u025bg\u025b ye",
         "\u07d2\u07de\u07cf \u07d3\u07ca\u07d9\u07ca", "if (a[0] != b{1}) { c = \"x\\y\"; } // #@~^`|<>", "The quick brown fox jumps over the lazy dog, 0123456789 times."]
passed, failed = 0, []
group = ""


# ---------------------------------------------------------------- tools ----
class Refused(Exception):
    """The server answered with an error."""


class Server:
    """Bolokoni itself, spoken to as an assistant does."""
    every = []

    def __init__(self, **env):
        self.errors = os.path.join(WORK, f"server{len(Server.every)}.err")
        self.p = subprocess.Popen([sys.executable, "-I", os.path.join(ROOT, "bolokoni.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=open(self.errors, "wb"), env={**os.environ, "BOLOKONI_STATE_DIR": STATE, "BOLOKONI_LANG": "fr", **env})
        self.n, self.took, self.images = 0, 0.0, []
        Server.every.append(self)
        self.ask("initialize", {"clientInfo": {"name": "live"}})

    def ask(self, method, params):
        self.n += 1
        self.p.stdin.write((json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n").encode())
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("the server ended: " + open(self.errors, encoding="utf-8", errors="replace").read()[-800:])
            got = json.loads(line)
            if got.get("id") == self.n:
                if "error" in got:
                    raise Refused(got["error"]["message"])
                return got["result"]

    def __call__(self, tool, **args):
        args.setdefault("agent", "Awa")
        began = time.perf_counter()
        r = self.ask("tools/call", {"name": tool, "arguments": args})
        self.took = time.perf_counter() - began
        self.images = [base64.b64decode(c["data"]) for c in r["content"] if c["type"] == "image"]
        said = "\n".join(c["text"] for c in r["content"] if c["type"] == "text")
        if r["isError"]:
            raise Refused(said)
        return said

    def stop(self):
        self.p.stdin.close()
        try:
            self.p.wait(5)
        except subprocess.TimeoutExpired:
            self.p.kill()


def check(what, ok, detail=""):
    global passed
    if ok:
        passed += 1
    else:
        failed.append(f"{group}: {what}")
    print(f"{'ok  ' if ok else 'FAIL'} {group}: {what}" + (f"  [{str(detail)[:420]}]" if detail != "" else ""), flush=True)
    return ok


def info(s):
    print(f"     {group}: {s}", flush=True)


def until(test, seconds=5.0, pause=0.03):
    end = time.monotonic() + seconds
    while True:
        got = test()
        if got or time.monotonic() > end:
            return got
        time.sleep(pause)


def picture(name, jpeg=None):
    """Keep an image, and print it if asked to."""
    if not IMAGES:
        return
    if jpeg is None:
        sw, sh = w.screen_size()
        jpeg = w.capture(0, 0, sw, sh, 1100, round(sh * 1100 / sw), 0.55, dot=w.cursor())
    data = base64.b64encode(jpeg).decode()
    for i in range(0, len(data), 6000):
        print(f"IMG {name} {i // 6000} {data[i:i + 6000]}", flush=True)


def window_named(title):
    return next((x["hwnd"] for x in w.windows() if title.lower() in x["title"].lower()), None)


def row(line):
    """What a window noted, or None for a line that is not complete."""
    try:
        return json.loads(line)
    except ValueError:
        return None


class App:
    """A window that notes what happens to it."""

    def __init__(self, name, script, title, *before):
        self.log = os.path.join(WORK, f"{name}.log")
        path = os.path.join(WORK, name + (".ps1" if "Add-Type" in script else ".py"))
        with open(path, "w", encoding="utf-8-sig" if path.endswith(".ps1") else "utf-8") as f:
            f.write(script)
        open(self.log, "w").close()
        command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path, self.log] if path.endswith(".ps1") else [sys.executable, path, self.log]
        self.output = os.path.join(WORK, name + ".out")
        out = open(self.output, "wb")
        self.p = subprocess.Popen([*before, *command], stdout=out, stderr=out, creationflags=0x08000000)
        self.hwnd = until(lambda: window_named(title), 40, 0.2)
        self.start = 0
        if not self.hwnd:
            raise RuntimeError(f"{title} did not open: " + open(self.output, encoding="utf-8", errors="replace").read()[-600:])
        time.sleep(0.5)

    def events(self, kind=None):
        with open(self.log, encoding="utf-8", errors="replace") as f:
            rows = [r for r in map(row, f.read().splitlines()) if r][self.start:]
        return [r for r in rows if kind in (None, r["e"])]

    def mark(self):
        self.start = 0
        self.start = len(self.events())

    def heard(self, kind, test=lambda e: True, seconds=8):  # the machine may stop for a few seconds
        return until(lambda: next((e for e in reversed(self.events(kind)) if test(e)), None), seconds)

    def close(self):
        self.p.kill()
        until(lambda: not w.exists(self.hwnd), 3)


def pixel(jpeg, x, y):
    """Colour (r, g, b) in an image."""
    w.start_gdiplus()
    path = os.path.join(WORK, "one.jpg")
    with open(path, "wb") as f:
        f.write(jpeg)
    image, color = c_void_p(), c_ulong()
    w.gdiplus.GdipCreateBitmapFromFile(ctypes.c_wchar_p(path), byref(image))
    w.gdiplus.GdipBitmapGetPixel(image, c_int(x), c_int(y), byref(color))
    w.gdiplus.GdipDisposeImage(image)
    return color.value >> 16 & 255, color.value >> 8 & 255, color.value & 255


def real(x, y, scale):
    """Screen pixel that is meant by a pixel of the screenshot."""
    return int((x + 0.5) * scale), int((y + 0.5) * scale)


class Hand(threading.Thread):
    """Somebody has a hand on the mouse: it pushes the pointer to the right and down all the time."""

    def __init__(self):
        super().__init__(daemon=True)
        self.over = threading.Event()
        self.start()

    def run(self):
        while not self.over.wait(0.008):
            w._send(w._mouse(0x0001, 2, 1))

    def stop(self):
        self.over.set()
        self.join()


class Follow(threading.Thread):
    """Notes every place of the agent's cursor."""

    def __init__(self):
        super().__init__(daemon=True)
        self.path, self.on = [], True
        self.start()

    def run(self):
        last = None
        while self.on:
            try:
                with open(os.path.join(STATE, "cursor"), encoding="utf-8") as f:
                    _who, x, y, _when = json.load(f)
                if (x, y) != last:
                    last = x, y
                    self.path.append((time.perf_counter(), x, y))
            except (OSError, ValueError):
                pass
            time.sleep(0.003)

    def stop(self):
        time.sleep(0.06)  # the last place
        self.on = False
        self.join(1)
        return self.path


# ---------------------------------------------------------- the windows ----
TK = r'''
import ctypes, json, sys, tkinter as tk
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
log = open(sys.argv[1], "a", encoding="utf-8", buffering=1)
def say(**k): log.write(json.dumps(k) + "\n")
r = tk.Tk(); r.title("Cible Tk"); r.geometry("1000x700+240+120")
c = tk.Canvas(r, bg="white", height=420); c.pack(fill="x")
t = tk.Text(r, height=10, font=("Segoe UI", 14), undo=True); t.pack(fill="both", expand=True)
for b in (1, 2, 3):
    c.bind(f"<ButtonPress-{b}>", lambda e, b=b: say(e="press", b=b, x=e.x_root, y=e.y_root, s=e.state))
    c.bind(f"<ButtonRelease-{b}>", lambda e, b=b: say(e="release", b=b, x=e.x_root, y=e.y_root))
c.bind("<Double-Button-1>", lambda e: say(e="double")); c.bind("<Triple-Button-1>", lambda e: say(e="triple"))
c.bind("<Motion>", lambda e: say(e="motion", x=e.x_root, y=e.y_root))
c.bind("<MouseWheel>", lambda e: say(e="wheel", d=e.delta))
r.bind("<Key>", lambda e: say(e="key", k=e.keysym, s=e.state))
def text(_=None):
    if t.edit_modified(): say(e="text", v=t.get("1.0", "end-1c")); t.edit_modified(False)
t.bind("<<Modified>>", text)
r.mainloop()
'''

SAY = r'''
param($log)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing, PresentationFramework, PresentationCore, WindowsBase
Add-Type -Namespace U -Name W -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr v); [DllImport("user32.dll")] public static extern bool GetCursorPos(int[] p);'
if (-not $env:BLURRED) { [void][U.W]::SetProcessDpiAwarenessContext([IntPtr]-4) }
function Say($e, $n, $v) {
  $p = New-Object int[] 2; [void][U.W]::GetCursorPos($p)
  [System.IO.File]::AppendAllText($log, (ConvertTo-Json -Compress @{ e = "$e"; n = "$n"; v = "$v"; x = $p[0]; y = $p[1] }) + "`n")
}
'''

FORMS = SAY + r'''
[System.Windows.Forms.Application]::EnableVisualStyles()
$f = New-Object System.Windows.Forms.Form -Property @{ Text = 'Cible Forms'; StartPosition = 'Manual'; Left = 160; Top = 60; Width = 900; Height = 640 }
$menu = New-Object System.Windows.Forms.MenuStrip
function Item($text) { $i = New-Object System.Windows.Forms.ToolStripMenuItem $text; $i.Add_Click({ param($s, $a) if (-not $s.HasDropDownItems) { Say 'menu' $s.Text } }); $i }
$file = Item '&Fichier'; $recent = Item 'R&écents'
foreach ($n in 'Bamako.txt', 'Kayes.txt') { [void]$recent.DropDownItems.Add((Item $n)) }
foreach ($i in (Item 'Nouveau'), (Item 'Enregistrer &sous...'), $recent, (Item 'Quitter')) { [void]$file.DropDownItems.Add($i) }
[void]$menu.Items.Add($file); [void]$menu.Items.Add((Item '&Aide'))
$f.MainMenuStrip = $menu; $f.Controls.Add($menu)
function Put($kind, $x, $y, $w, $h, $props) { $c = New-Object "System.Windows.Forms.$kind" -Property $props; $c.SetBounds($x, $y, $w, $h); $f.Controls.Add($c); $c }
$b = Put Button 20 40 110 32 @{ Text = 'Envoyer' }; $b.Add_Click({ Say 'click' 'Envoyer' })
$b = Put Button 140 40 110 32 @{ Text = 'Interdit'; Enabled = $false }
$b = Put Button 260 40 110 32 @{ Text = 'Question' }; $b.Add_Click({ $r = [System.Windows.Forms.MessageBox]::Show($f, 'Continuer ?', 'Question Forms', 'YesNo'); Say 'answer' $r })
$c = Put CheckBox 20 85 110 24 @{ Text = 'Accepter' }; $c.Add_CheckedChanged({ param($s, $a) Say 'check' $s.Text $s.Checked })
foreach ($n in 'Rouge', 'Vert') { $c = Put RadioButton (140 + 90 * ($n -eq 'Vert')) 85 80 24 @{ Text = $n }; $c.Add_CheckedChanged({ param($s, $a) if ($s.Checked) { Say 'radio' $s.Text } }) }
$c = Put Label 20 122 60 22 @{ Text = 'Nom' }; $c = Put TextBox 80 120 290 24 @{ AccessibleName = 'Nom' }; $c.Add_TextChanged({ param($s, $a) Say 'name' $s.Text })
$c = Put TextBox 80 150 290 24 @{ AccessibleName = 'Mot de passe'; UseSystemPasswordChar = $true }; $c.Add_TextChanged({ param($s, $a) Say 'secret' $s.Text.Length })
$c = Put ComboBox 80 180 290 24 @{ AccessibleName = 'Ville'; DropDownStyle = 'DropDownList' }; $c.Items.AddRange(@('Bamako', 'Ségou', 'Mopti', 'Tombouctou')); $c.Add_SelectedIndexChanged({ param($s, $a) Say 'city' $s.Text })
$notes = Put TextBox 20 215 520 370 @{ AccessibleName = 'Notes'; Multiline = $true; AcceptsReturn = $true; AcceptsTab = $true; Font = (New-Object System.Drawing.Font 'Segoe UI', 13) }; $notes.Add_TextChanged({ Say 'notes' $notes.Text })
$list = Put ListBox 390 40 150 160 @{ AccessibleName = 'Lignes' }; 1..40 | ForEach-Object { [void]$list.Items.Add("Ligne $_") }; $list.Add_SelectedIndexChanged({ Say 'line' $list.SelectedItem })
$tree = Put TreeView 555 40 150 160 @{}; $m = $tree.Nodes.Add('Mali'); foreach ($n in 'Gao', 'Kidal') { [void]$m.Nodes.Add($n) }; $m.Expand(); $tree.Add_AfterSelect({ param($s, $a) Say 'tree' $a.Node.Text })
$tabs = Put TabControl 555 215 310 150 @{}; foreach ($n in 'Un', 'Deux') { $p = New-Object System.Windows.Forms.TabPage $n; $q = New-Object System.Windows.Forms.Button -Property @{ Text = "Dans $n"; Left = 20; Top = 20; Width = 110 }; $q.Add_Click({ param($s, $a) Say 'click' $s.Text }); $p.Controls.Add($q); $tabs.TabPages.Add($p) }
$panel = Put Panel 555 380 310 200 @{ AutoScroll = $true; BorderStyle = 'FixedSingle' }; $q = New-Object System.Windows.Forms.Button -Property @{ Text = 'Tout en bas'; Left = 20; Top = 900; Width = 140 }; $q.Add_Click({ Say 'click' 'Tout en bas' }); $panel.Controls.Add($q)
$list.Add_MouseWheel({ param($s, $a) Say 'wheel' '' $a.Delta })
$run = Put Button 720 40 110 28 @{ Text = 'Fuyant' }; $run.Add_Click({ Say 'click' 'Fuyant' }); $timer = New-Object System.Windows.Forms.Timer -Property @{ Interval = 20 }
$timer.Add_Tick({ $p = [System.Windows.Forms.Cursor]::Position; if ([Math]::Abs($p.X - $script:from.X) + [Math]::Abs($p.Y - $script:from.Y) -gt 6) { $timer.Stop(); $run.Top += 45 } })
$c = Put Button 720 170 110 28 @{ Text = 'Armer' }; $c.Add_Click({ $script:from = [System.Windows.Forms.Cursor]::Position; $timer.Start(); Say 'click' 'Armer' })
$c = Put Button 720 135 110 28 @{ Text = 'Lent' }; $c.Add_Click({ Say 'click' 'Lent'; [System.Threading.Thread]::Sleep(3000) })
[System.Windows.Forms.Application]::Run($f)
'''

TWINS = SAY + r'''
[System.Windows.Forms.Application]::EnableVisualStyles()
$f = New-Object System.Windows.Forms.Form -Property @{ Text = 'Cible Doubles'; StartPosition = 'Manual'; Left = 200; Top = 100; Width = 460; Height = 200 }
function Put($kind, $x, $y, $w, $h, $props) { $c = New-Object "System.Windows.Forms.$kind" -Property $props; $c.SetBounds($x, $y, $w, $h); $f.Controls.Add($c); $c }
foreach ($n in 12, 13) {
  $y = 20 + 50 * ($n - 12)
  [void](Put Label 20 $y 100 24 @{ Text = "Facture $n" })
  foreach ($t in 'Modifier', 'Supprimer') { $b = Put Button (130 + 130 * ($t -eq 'Supprimer')) $y 110 32 @{ Text = $t; Tag = $n }; $b.Add_Click({ param($s, $a) Say 'click' $s.Text $s.Tag }) }
}
$f.Add_Activated({ Say 'front' '' '' })
$f.Add_FormClosed({ Say 'closed' '' '' })
[System.Windows.Forms.Application]::Run($f)
'''

WPF = SAY + r'''
$x = [xml]@'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" Title="Cible WPF" Width="900" Height="640" Left="200" Top="70" WindowStartupLocation="Manual">
 <DockPanel>
  <Menu DockPanel.Dock="Top"><MenuItem Header="_Fichier"><MenuItem Header="Nouveau"/><MenuItem Header="Enregistrer _sous..."/><MenuItem Header="Récents"><MenuItem Header="Gao.txt"/><MenuItem Header="Kidal.txt"/></MenuItem></MenuItem></Menu>
  <Grid><Grid.ColumnDefinitions><ColumnDefinition Width="3*"/><ColumnDefinition Width="2*"/></Grid.ColumnDefinitions>
   <StackPanel Margin="12"><WrapPanel><Button Content="Envoyer" Width="110" Height="32" Margin="0,0,8,8"/><Button Content="Interdit" IsEnabled="False" Width="110" Height="32" Margin="0,0,8,8"/><CheckBox Content="Accepter" VerticalAlignment="Center"/></WrapPanel>
    <ComboBox AutomationProperties.Name="Ville" Margin="0,0,0,8"><ComboBoxItem Content="Bamako"/><ComboBoxItem Content="Ségou"/><ComboBoxItem Content="Mopti"/></ComboBox>
    <PasswordBox AutomationProperties.Name="Mot de passe" Margin="0,0,0,8"/><TextBox AutomationProperties.Name="Notes" AcceptsReturn="True" AcceptsTab="True" Height="330" FontSize="17"/></StackPanel>
   <StackPanel Grid.Column="1" Margin="12"><ListBox Height="200" AutomationProperties.Name="Lignes"/><ScrollViewer Height="200" Margin="0,12,0,0"><StackPanel><Rectangle Height="900" Fill="Beige"/><Button Content="Tout en bas" Width="140" Height="32"/></StackPanel></ScrollViewer></StackPanel>
  </Grid></DockPanel></Window>
'@
$win = [System.Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader $x))
function Parts($o) { foreach ($c in [System.Windows.LogicalTreeHelper]::GetChildren($o)) { if ($c -is [System.Windows.DependencyObject]) { $c; Parts $c } } }
foreach ($c in Parts $win) {
  if ($c -is [System.Windows.Controls.MenuItem]) { $c.Add_Click({ param($s, $e) if (-not $s.HasItems) { Say 'menu' $s.Header } }) }
  elseif ($c -is [System.Windows.Controls.CheckBox]) { $c.Add_Click({ param($s, $e) Say 'check' $s.Content $s.IsChecked }) }
  elseif ($c -is [System.Windows.Controls.Button]) { $c.Add_Click({ param($s, $e) Say 'click' $s.Content }) }
  elseif ($c -is [System.Windows.Controls.ComboBox]) { $c.Add_SelectionChanged({ param($s, $e) Say 'city' $s.SelectedItem.Content }) }
  elseif ($c -is [System.Windows.Controls.PasswordBox]) { $c.Add_PasswordChanged({ param($s, $e) Say 'secret' $s.Password.Length }) }
  elseif ($c -is [System.Windows.Controls.TextBox]) { $c.Add_TextChanged({ param($s, $e) Say 'notes' $s.Text }) }
  elseif ($c -is [System.Windows.Controls.ListBox]) { 1..300 | ForEach-Object { [void]$c.Items.Add("Ligne $_") }; $c.Add_SelectionChanged({ param($s, $e) Say 'line' $s.SelectedItem }) }
}
[void]$win.ShowDialog()
'''

PAGE = """<!doctype html><html lang="fr"><meta charset="utf-8"><title>Cible Web</title>
<style>body{font:18px sans-serif;margin:24px;max-width:900px}button,input,select,textarea{font:inherit;margin:6px 0}#c{border:1px solid;display:block}</style>
<h1>Page d\u2019essai</h1><button id=b>Envoyer</button> <button disabled>Interdit</button> <a href="#suite">Vers la suite</a>
<p><label><input type=checkbox id=k> Accepter</label></p><p><label>Nom <input id=n size=40></label></p>
<p><label>Ville <select id=v><option>Bamako<option>S\u00e9gou<option>Mopti</select></label></p>
<p><label>Notes<br><textarea id=t rows=8 cols=70></textarea></label></p>
<div id=e contenteditable role=textbox aria-label="Brouillon" style="border:1px solid;min-height:60px;padding:6px"></div>
<div id=f contenteditable style="border:1px solid;min-height:40px;padding:6px"></div><div id=g tabindex=0 role=group aria-label="Carte">Une carte</div>
<canvas id=c width=600 height=200></canvas><div style="height:1800px"></div><h2 id=suite>La suite</h2><button id=z>Tout en bas</button><div style="height:300px"></div>
<script>
const say=(e,o)=>fetch('/log',{method:'POST',body:JSON.stringify({e,...o})});
const at=ev=>{const r=ev.target.getBoundingClientRect();return{dx:ev.clientX-(r.left+r.width/2),dy:ev.clientY-(r.top+r.height/2),w:r.width,h:r.height}};
for(const i of['b','z'])document.getElementById(i).onclick=ev=>say('click',{n:ev.target.textContent,...at(ev)});
b.onmousedown=ev=>say('down',at(ev));
k.onclick=ev=>say('check',{v:k.checked,...at(ev)});n.oninput=()=>say('name',{n:n.value});t.oninput=()=>say('notes',{n:t.value});
e.oninput=()=>say('draft',{n:e.innerText});f.oninput=()=>say('free',{n:f.innerText});v.onchange=()=>say('city',{n:v.value});c.onclick=ev=>say('canvas',{x:ev.offsetX,y:ev.offsetY,sx:ev.screenX,sy:ev.screenY,r:devicePixelRatio});
onscroll=()=>{clearTimeout(window.q);window.q=setTimeout(()=>say('scroll',{v:scrollY}),80)};say('open',{r:devicePixelRatio});
</script>"""


class Site(App):
    """The page above, served here."""

    def __init__(self, name):
        self.log = os.path.join(WORK, name + ".log")
        open(self.log, "w").close()
        self.start, site = 0, self

        class Answer(BaseHTTPRequestHandler):
            def do_GET(self):
                body = PAGE.encode()
                self.send_response(200 if self.path == "/" else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                row = self.rfile.read(int(self.headers["Content-Length"])).decode()
                with open(site.log, "a", encoding="utf-8") as f:
                    f.write(row + "\n")
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_):
                pass
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        self.url = f"http://127.0.0.1:{self.http.server_port}/"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


class Arrivals(threading.Thread):
    """Every window that comes in front or appears meanwhile, even for a moment."""

    def __init__(self):
        super().__init__(daemon=True)
        self.going, self.seen, self.began = True, [], time.monotonic()
        self.start()

    def run(self):
        front, known = w.foreground(), {x["hwnd"] for x in w.windows()}
        while self.going:
            for x in w.windows():
                if x["hwnd"] not in known:
                    known.add(x["hwnd"])
                    self.say("appears", x["hwnd"])
            if w.foreground() != front:
                front = w.foreground()
                self.say("in front", front)
            time.sleep(0.02)

    def say(self, what, hwnd):
        try:
            x = w.window(hwnd) or {"title": "?"}
            self.seen.append(f"{time.monotonic() - self.began:.2f} s {what}: {hwnd} {w.class_of(hwnd)} {x['title']!r} {w.frame(hwnd)} style {w.user32.GetWindowLongPtrW(hwnd, -16) & 0xFFFFFFFF:08X}"
                             + " (picture)" * w.is_splash(hwnd))
        except OSError as e:
            self.seen.append(f"{what}: {hwnd} {e}")

    def stop(self):
        self.going = False
        self.join(1)
        return self.seen


# --------------------------------------------------------------- checks ----
def typed_right(b, app, kind, where, lines=LINES):
    """Type lines, compare with what the window got, and follow the cursor meanwhile."""
    app.mark()
    text, follow = "\n".join(lines), Follow()
    said = b("type_text", text=text, agent="Awa")
    took, path = b.took, follow.stop()
    same = lambda v: (v or "").replace("\r\n", "\n").replace("\u00a0", " ").rstrip("\n") == text
    e = app.heard(kind, lambda e: same(e.get("n") if e.get("n") is not None else e.get("v")), 3)
    last = (app.events(kind) or [{}])[-1]
    check(f"text typed exactly in {where}", bool(e), "" if e else f"got {last.get('n') or last.get('v')!r}")
    check(f"no false alarm in {where}", ("Check it" in said) == (not e), said)
    info(f"{where}: {1000 * took / len(text):.1f} ms a character, cursor seen at {len(path)} places")
    return path, took


def describes(b, what, title, *names):
    """Does a window tell what it holds? A busy machine may need a second look."""
    said, looks, began = "", [], time.monotonic()
    while not all(n in said for n in names) and time.monotonic() - began < 12:
        said = b("find_elements", app=title)
        looks.append(f"{b.took * 1000:.0f} ms")
    check(what, all(n in said for n in names), f"looks: {', '.join(looks)}; {said[:300]!r}")


def group_basics(b):
    sw, sh = w.screen_size()
    st = json.loads(b("status"))
    check("status", st["screen"] == [sw, sh] and not st["screen_locked"], st)
    said = b("screenshot")
    check("screenshot", b.images and b.images[0][:2] == b"\xff\xd8" and f"screen {sw}x{sh}" in said, f"{len(b.images[0]) // 1024} KB in {b.took * 1000:.0f} ms, {said[:60]}")
    scale = sw / min(1280, sw)
    app = App("tk", TK, "Cible Tk")
    b("window", window="Cible Tk", action="focus", agent="Awa")
    picture("tk")
    x, y, _w, _h = w.frame(app.hwnd)
    spots = [(int((x + a) / scale), int((y + c) / scale)) for a, c in ((60, 80), (500, 200), (905, 330), (333, 111), (777, 401))]
    off = []
    for px, py in spots:
        app.mark()
        b("click", x=px, y=py, agent="Awa")
        e = app.heard("press") or {"x": -999, "y": -999}
        want = real(px, py, scale)
        off.append((e["x"] - want[0], e["y"] - want[1]))
    check("click exactly at a pixel", not any(a or c for a, c in off), off)
    off, hand = [], Hand()
    for px, py in spots:
        app.mark()
        b("click", x=px, y=py, agent="Awa")
        e, want = app.heard("press") or {"x": -999, "y": -999}, real(px, py, scale)
        off.append((e["x"] - want[0], e["y"] - want[1]))
    hand.stop()
    check("someone touches the mouse: the click hardly moves", all(abs(a) <= 4 and abs(c) <= 4 for a, c in off), off)  # Tk looks at the pointer a little later
    app.mark()
    b("click", x=spots[1][0], y=spots[1][1], button="right", modifiers=["ctrl"], agent="Awa")
    e = app.heard("press") or {}
    check("right button with Ctrl", e.get("b") == 3 and e.get("s", 0) & 4, e)
    app.mark()
    b("click", x=spots[1][0], y=spots[1][1], clicks=2, agent="Awa")
    check("double click", app.heard("double"))
    time.sleep(0.6)
    app.mark()
    b("click", x=spots[1][0], y=spots[1][1], clicks=3, agent="Awa")
    check("triple click", app.heard("triple"))
    app.mark()
    b("drag", from_x=spots[0][0], from_y=spots[0][1], to_x=spots[2][0], to_y=spots[2][1], agent="Awa")
    down, up = app.heard("press") or {}, app.heard("release") or {}
    want = real(*spots[0], scale), real(*spots[2], scale)
    check("drag from one pixel to another", ((down.get("x"), down.get("y")), (up.get("x"), up.get("y"))) == want, f"{want} got {down} {up}, {len(app.events('motion'))} moves")
    app.mark()
    b("scroll", x=spots[1][0], y=spots[1][1], direction="down", amount=4, agent="Awa")
    b("scroll", x=spots[1][0], y=spots[1][1], direction="up", amount=2, agent="Awa")
    until(lambda: len(app.events("wheel")) >= 6, 2)
    got = [e["d"] for e in app.events("wheel")]
    check("wheel", got == [-120] * 4 + [120] * 2, got)
    left, top = spots[1][0] - 50, spots[1][1] - 40
    said = b("zoom", region=[left, top, left + 100, top + 80], agent="Awa")
    zw, zh = map(int, re.search(r", (\d+)x(\d+) px", said).groups())
    off = []
    for a, c in ((0.1, 0.2), (0.5, 0.5), (0.93, 0.87)):
        app.mark()
        b("click", x=zw * a, y=zh * c, in_zoom=True, agent="Awa")
        e = app.heard("press") or {"x": -999, "y": -999}
        off.append((round(e["x"] - (left + 100 * a) * scale, 1), round(e["y"] - (top + 80 * c) * scale, 1)))
    check("click in an enlarged image", all(abs(v) <= 1.01 for o in off for v in o), off)
    b("click", x=int((x + 300) / scale), y=int((y + 560) / scale), agent="Awa")
    typed_right(b, app, "text", "a Tk field, without accessibility")
    app.mark()
    b("key", keys="ctrl+shift+f5", agent="Awa")
    e = app.heard("key", lambda e: e["k"] == "F5") or {}
    check("key combination", e.get("s", 0) & 5 == 5, e)
    app.mark()
    b("key", keys="ctrl+a", agent="Awa")
    b("type_text", text="fin", agent="Awa")
    app.close()
    before, h = c_ulong(), w.kernel32.OpenProcess(0x400, False, b.p.pid)
    gui = lambda: w.user32.GetGuiResources(c_void_p(h), 0)
    b("screenshot")
    before = gui()
    for _ in range(25):
        b("screenshot")
    check("images leave nothing behind", gui() <= before + 1, f"{before} then {gui()} GDI objects, last one in {b.took * 1000:.0f} ms")
    for s in ("Bolok\u0254ni \u07d2\u07de\u07cf \U0001F30D\nligne 2\t\u00e9", ""):
        b("clipboard_write", text=s)
        check(f"clipboard with {len(s)} characters", b("clipboard_read") == s)
    for bad, why in ((dict(tool="click", x=5000, y=10), "outside"), (dict(tool="key", keys="ctrl+nope"), "unknown key"), (dict(tool="window", window="n\u2019existe pas"), "no window matches"),
                     (dict(tool="open_url", url="file:///c:/windows/notepad.exe"), "only http"), (dict(tool="open_application", name="ms-settings:about"), "name of an application")):
        tool = bad.pop("tool")
        try:
            check(f"{tool} refuses {list(bad.values())[0]}", False, b(tool, **bad))
        except Refused as e:
            check(f"{tool} refuses {list(bad.values())[0]}", why in str(e), e)


def by_name(b, app, title, extra=()):
    """What every toolkit has: buttons, boxes, menus, lists, fields."""
    b("window", window=title, action="focus", agent="Awa")
    said = b("find_elements", app=title)
    took = b.took
    check("elements are described", all(n in said for n in ("Envoyer", "Accepter", "Notes")), f"{took * 1000:.0f} ms: {said[:300]!r}")
    x = next((e for e in w.UI.elements(app.hwnd) if e.name == "Envoyer" and e.role == "button"), None) if app.hwnd else None
    app.mark()
    said = b("click_element", name="Envoyer", app=title, agent="Awa")
    e = app.heard("click", lambda e: e["n"] == "Envoyer")
    where = ""
    if e and x and "x" in e:
        where = e["x"] - (x.box[0] + x.box[2] / 2), e["y"] - (x.box[1] + x.box[3] / 2)
    elif e and "dx" in e:
        where = round(e["dx"], 1), round(e["dy"], 1)
    check("button clicked, at its middle", e and (where == "" or all(abs(v) <= 1.5 for v in where)), f"off by {where}, {b.took:.2f} s: {said[:120]}" + ("" if e else f" {app.events()}"))
    app.mark()
    try:
        said = b("type_text", text="perdu ", agent="Awa")
    except Refused as e:
        said = str(e)
    check("nothing is typed on a button", "nothing was typed" in said and not app.heard("click", seconds=0.3), said)
    app.mark()
    b("click_element", name="Accepter", app=title, agent="Awa")
    check("box ticked", app.heard("check", lambda e: str(e["v"]).lower() == "true"))
    said = b("find_elements", app=title, name="Accepter")
    check("it is said to be ticked", "checked" in said, said)
    try:
        check("a greyed button is refused", False, b("click_element", name="Interdit", app=title, agent="Awa"))
    except Refused as e:
        check("a greyed button is refused", "greyed out" in str(e), e)
    app.mark()
    b("click_element", name="Ville", app=title, agent="Awa")
    try:
        b("click_element", name="Mopti", app=title, agent="Awa")
    except Refused as e:
        info(f"list of a combo box: {e}")
        picture(f"{group}-combo")
    check("choice in a combo box", app.heard("city", lambda e: e["n"] == "Mopti"), app.events("city"))
    app.mark()
    said = b("click_element", name="Tout en bas", app=title, agent="Awa")
    check("a button out of view is scrolled to", app.heard("click", lambda e: e["n"] == "Tout en bas"), said)


def group_forms(b, blurred=False):
    if blurred:
        os.environ["BLURRED"] = "1"
    app = App("forms", FORMS, "Cible Forms")
    os.environ.pop("BLURRED", None)
    by_name(b, app, "Cible Forms")
    picture(group)
    app.mark()
    b("click_element", name="Armer", app="Cible Forms", agent="Awa")
    said = b("click_element", name="Fuyant", app="Cible Forms", agent="Awa")
    check("a button that moves while the pointer is on its way", app.heard("click", lambda e: e["n"] == "Fuyant", 3), said)
    b("click_element", name="Lent", app="Cible Forms", agent="Awa")
    try:
        said = b("type_text", text="perdu", agent="Awa")
    except Refused as e:
        said = str(e)
    check("nothing is typed on a button, even if its application is busy", "nothing was typed" in said, f"{b.took:.1f} s: {said}")
    for path in ("Fichier > Nouveau", "Fichier > Enregistrer sous", "Fichier > R\u00e9cents > Kayes.txt"):
        app.mark()
        try:
            said = b("click_element", name=path, app="Cible Forms", agent="Awa")
        except Refused as e:
            said = e
            picture(f"{group}-menu")
            b("key", keys="esc", repeat=3)
        last = path.split(" > ")[-1]
        check(f"menu {path}", app.heard("menu", lambda e: last in e["n"].replace("&", "")), said)
    app.mark()
    b("click_element", name="Ligne 4", app="Cible Forms", agent="Awa")
    check("item of a list", app.heard("line", lambda e: e["n"] == "Ligne 4"), app.events("line"))
    app.mark()
    b("click_element", name="Ligne 33", app="Cible Forms", agent="Awa")
    check("item of a list, out of view", app.heard("line", lambda e: e["n"] == "Ligne 33"), app.events("line"))
    app.mark()
    b("click_element", name="Kidal", app="Cible Forms", agent="Awa")
    check("item of a tree", app.heard("tree", lambda e: e["n"] == "Kidal"), app.events("tree"))
    app.mark()
    b("click_element", name="Deux", role="tab", app="Cible Forms", agent="Awa")
    b("click_element", name="Dans Deux", app="Cible Forms", agent="Awa")
    check("page tab, then a button in it", app.heard("click", lambda e: e["n"] == "Dans Deux"))
    app.mark()
    b("click_element", name="Question", app="Cible Forms", agent="Awa")
    b("wait_for", window="Question Forms", agent="Awa")
    said = b("find_elements", app="Cible Forms")
    names = b("click_element", name="Yes" if '"Yes"' in said else "Oui", app="Cible Forms", agent="Awa")
    check("a question is answered from its window", app.heard("answer", lambda e: e["n"] == "Yes"), names)
    app.mark()
    b("click_element", name="Mot de passe", app="Cible Forms", agent="Awa")
    said = b("type_text", text="secret42", agent="Awa")
    check("password typed, and not repeated", app.heard("secret", lambda e: e["n"] == "8") and "secret42" not in said + b("find_elements", app="Cible Forms"), said)
    b("click_element", name="Notes", app="Cible Forms", agent="Awa")
    path, _ = typed_right(b, app, "notes", "a WinForms field")
    follows(path)
    picture(f"{group}-text")
    app.close()
    same_name(b)


def same_name(b):
    """Two buttons with one name: nobody guesses."""
    title = "Cible Doubles"
    app = App("twins", TWINS, title)
    b("window", window=title, action="focus", agent="Awa")
    app.mark()
    try:
        said, refused = b("click_element", name="Supprimer", app=title, agent="Awa"), False
    except Refused as e:
        said, refused = str(e), True
    check("two buttons with one name are listed, each with what is near it",
          refused and '1. button "Supprimer", after "Facture 12"; 2. button "Supprimer", after "Facture 13"' in said, said)
    check("and none is clicked", not app.heard("click", seconds=1), app.events("click"))
    for nth, bill in ((2, "13"), (1, "12")):
        app.mark()
        said = b("click_element", name="Supprimer", nth=nth, app=title, agent="Awa")
        app.heard("click")
        check(f"nth={nth} clicks that one, once", [(e["n"], e["v"]) for e in app.events("click")] == [("Supprimer", bill)], f"{app.events('click')} {said[:120]}")
    app.mark()
    try:
        said, refused = b("click_element", name="Supprimer", nth=3, app=title, agent="Awa"), False
    except Refused as e:
        said, refused = str(e), True
    check("nth=3 is refused, and nothing is clicked", refused and "nth is 3" in said and not app.heard("click", seconds=1), said)
    one_call(b, app, title)
    app.close()


def one_call(b, app, title):
    """Several steps in one batch, with a tool that has an argument named action."""
    window = lambda action: {"tool": "window", "arguments": {"window": title, "action": action}}
    press = lambda name, **more: {"action": "click_element", "name": name, "app": title, **more}
    b("window", window=title, action="minimize", agent="Awa")
    app.mark()
    said = b("batch", actions=[window("focus"), press("Absent"), window("close")], screenshot=False, agent="Awa")
    check("a batch stops at the step that fails", "step 2 (click_element) failed" in said and not app.heard("closed", seconds=1) and w.exists(app.hwnd), said)
    b("window", window=title, action="minimize", agent="Awa")
    app.mark()
    said = b("batch", actions=[window("focus"), press("Modifier", nth=2), window("close")], agent="Awa")
    app.heard("closed")
    kinds, clicks = [e["e"] for e in app.events()], [(e["n"], str(e["v"])) for e in app.events("click")]
    check("one batch brings the window forward, clicks, then closes it, each once and in order",
          kinds[:1] == ["front"] and kinds[-1:] == ["closed"] and kinds.count("closed") == 1 and clicks == [("Modifier", "13")] and until(lambda: not w.exists(app.hwnd)),
          f"{kinds} {clicks} {b.took:.1f} s {said}")
    check("and shows the screen at the end", len(b.images) == 1, len(b.images))


def follows(path):
    """Did the cursor of the agent go along the text, and end where it ends?"""
    at = w.caret()
    rows = {}
    for _t, x, y in path:
        rows.setdefault(round(y / 8), []).append(x)
    along = max((len(set(v)) for v in rows.values()), default=0)
    check("the cursor follows the text", len(path) >= 12 and along >= 4 and len(rows) >= len(LINES) - 1, f"{len(path)} places on {len(rows)} heights")
    check("the cursor ends where the text ends", at and path and abs(path[-1][1] - at[0]) <= 2 and abs(path[-1][2] - at[1]) <= 3, f"{path[-1][1:] if path else None}, text at {at}")


def group_wpf(b):
    app = App("wpf", WPF, "Cible WPF")
    by_name(b, app, "Cible WPF")
    picture("wpf")
    for path in ("Fichier > Nouveau", "Fichier > Enregistrer sous", "Fichier > R\u00e9cents > Gao.txt"):
        app.mark()
        try:
            said = b("click_element", name=path, app="Cible WPF", agent="Awa")
        except Refused as e:
            said = e
            picture("wpf-menu")
            b("key", keys="esc", repeat=3)
        last = path.split(" > ")[-1]
        check(f"menu {path}", app.heard("menu", lambda e: last in e["n"].replace("_", "")), said)
    app.mark()
    b("click_element", name="Ligne 5", app="Cible WPF", agent="Awa")
    check("item of a list", app.heard("line", lambda e: e["n"] == "Ligne 5"), app.events("line"))
    b("click_element", name="Notes", app="Cible WPF", agent="Awa")
    path, _ = typed_right(b, app, "notes", "a WPF field")
    follows(path)
    app.close()


def group_windows(b):
    app = App("forms2", FORMS, "Cible Forms")
    title, hwnd = "Cible Forms", app.hwnd
    wx, wy, ww, wh = w.work_area(hwnd)
    b("window", window=title, action="left", agent="Awa")
    check("left half", w.frame(hwnd) == (wx, wy, ww // 2, wh), (w.frame(hwnd), (wx, wy, ww, wh)))
    b("window", window=title, action="right", agent="Awa")
    check("right half", w.frame(hwnd) == (wx + ww // 2, wy, ww - ww // 2, wh), w.frame(hwnd))
    b("window", window=title, action="maximize", agent="Awa")
    check("maximized", w.user32.IsZoomed(hwnd))
    b("window", window=title, action="minimize", agent="Awa")
    check("minimized", w.user32.IsIconic(hwnd) and "(minimized)" in b("list_windows"))
    b("window", window=title, action="focus", agent="Awa")
    check("focus brings it back", not w.user32.IsIconic(hwnd) and w.foreground() == hwnd)
    b("window", window=title, action="restore", agent="Awa")
    check("restored", not w.user32.IsZoomed(hwnd))
    said = b("open_application", name="Notepad", agent="Awa")
    check("Notepad opens and is in front", "otepad" in said, f"{b.took:.1f} s: {said[:160]}")
    check("list of windows", b("list_windows").startswith("* ") and title in b("list_windows"), b("list_windows"))
    for k in range(4):
        b("window", window=title if k % 2 else "Notepad", action="focus", agent="Awa")
        if not check(f"back and forth {k + 1}", (w.foreground() == hwnd) == bool(k % 2), b("frontmost_app")):
            break
    for key in ("win", "win+s"):  # while the Start menu or the search is open, Windows lets no window come in front
        b("key", keys=key, agent="Awa")
        time.sleep(1.5)
        there = w.class_of(w.foreground())
        said = b("window", window=title, action="focus", agent="Awa")
        check(f"in front although {key} was pressed", w.foreground() == hwnd, f"{there}, {b.took:.2f} s: {said[:120]}")
        b("key", keys=key, agent="Awa")
        time.sleep(1.5)
        said = b("open_application", name="Notepad", agent="Awa")
        check(f"an application opens although {key} was pressed", "otepad" in b("frontmost_app"), f"{b.took:.2f} s: {said[:120]}")
        w.close(w.foreground())
        b("list_windows")
    b("window", window="Notepad", action="focus", agent="Awa")
    b("window", window="Notepad", action="right", agent="Awa")
    path = os.path.join(WORK, "couvert.txt")
    w.show(hwnd, "right")
    b("window", window="Notepad", action="focus", agent="Awa")
    b("window", window="Notepad", action="close", agent="Awa")
    b("window", window=title, action="close", agent="Awa")
    check("closed", not window_named(title), path and b("list_windows"))
    app.close()


def group_notepad(b):
    b("open_application", name="Notepad", agent="Awa")
    b("window", window="Notepad", action="left", agent="Awa")
    info(b("find_elements")[:500])
    text = "\n".join(LINES + [f"{i:02d} {PHRASE}" for i in range(1, 11)])
    b("clipboard_write", text="")
    follow = Follow()
    said = b("type_text", text=text, agent="Awa")
    took, path = b.took, follow.stop()
    picture("notepad")
    follows(path)
    b("key", keys="ctrl+a", agent="Awa")
    b("key", keys="ctrl+c", agent="Awa")
    got = b("clipboard_read").replace("\r", "\n")
    check("sixteen lines typed exactly", got == text, "" if got == text else f"{got!r}")
    check("no false alarm", "Check it" not in said, said)
    info(f"{1000 * took / len(text):.1f} ms a character, {len(text)} characters, {len(path)} places of the cursor")
    b("key", keys="end", agent="Awa")
    b("clipboard_write", text="coll\u00e9 " + LINES[3])
    b("hotkey", name="paste", agent="Awa")
    b("key", keys="ctrl+a", agent="Awa")
    b("hotkey", name="copy", agent="Awa")
    check("pasted", b("clipboard_read").endswith("coll\u00e9 " + LINES[3]))
    close_unsaved(b, "Notepad")


def close_unsaved(b, title):
    """Close a window that asks whether to save."""
    said = b("window", window=title, action="close", agent="Awa")
    if window_named(title):
        names = b("find_elements", app=title, role="button")
        picture("question")
        answer = next((n for n in ("Don't Save", "Don\u2019t save", "Don't save", "Ne pas enregistrer") if n.lower() in names.lower()), "Don't save")
        said = b("click_element", name=answer, app=title, agent="Awa")
    check(f"{title} closed without saving, through its question", until(lambda: not window_named(title), 4), said)


def group_office(b):
    """LibreOffice, which says where it writes only to who asks as an input method does."""
    if not os.path.isfile(r"C:\Program Files\LibreOffice\program\soffice.exe"):
        info("LibreOffice is not installed")
        return
    title, text = "LibreOffice Writer", "\n".join([PHRASE, LINES[2], LINES[3]] * 2)
    b("open_application", name=title, wait=60, agent="Awa")
    until(lambda: window_named(title), 60)
    time.sleep(3)
    b("window", window=title, action="focus", agent="Awa")
    b("key", keys="escape", agent="Awa")  # the tip of the day
    describes(b, "Writer describes itself", title, "File", "Format")
    try:
        b("click_element", name="File", role="menu item", app=title, agent="Awa")
        said = until(lambda: (lambda s: "Save As" in s and s)(b("find_elements", app=title, role="menu item")), 4)
        check("an open menu of Writer is described", said, f"{b.took:.1f} s: {(said or b('find_elements', app=title))[:500]!r}")
        picture("menu")
        said = b("click_element", name="Save As...", app=title, agent="Awa")
        check("a line of this menu opens its window", until(lambda: "Save As" in b("frontmost_app"), 5), said[:300])
    except Refused as e:
        check("the menus of Writer", False, e)
    for _ in range(3):
        b("key", keys="escape", agent="Awa")
    b("window", window=title, action="focus", agent="Awa")
    b("clipboard_write", text="")
    follow = Follow()
    b("type_text", text=text, agent="Awa")
    path = follow.stop()
    picture("writer")
    follows(path)
    b("key", keys="ctrl+a", agent="Awa")  # the cursor is placed after each key: what is selected must not suffer from it
    b("key", keys="ctrl+c", agent="Awa")
    got = until(lambda: b("clipboard_read"), 3).replace("\r", "\n").strip("\n")
    check("text typed exactly in Writer, and kept when it is selected", got == text, f"{got!r}")
    close_unsaved(b, title)
    title, text = "LibreOffice Calc", "Jour\tMatin\nLundi\tVeille"
    seen = Arrivals()
    said = b("open_application", name=title, wait=30, agent="Awa")
    time.sleep(1.5)
    info("; ".join(seen.stop()))
    check("Calc is open, or its tip of the day", re.search("Calc|Tip of the Day", said.split("Active window:")[-1]), said[:200])
    if "Tip of the Day" in b("frontmost_app"):
        info(b("find_elements", app="Tip of the Day")[:300])
        try:
            info("typed in the tip: " + b("type_text", text="Bamako", agent="Awa")[:200])
        except Refused as e:
            info(f"nothing typed in the tip: {e}")
        b("key", keys="escape", agent="Awa")
        until(lambda: "Calc" in b("frontmost_app"), 3)
    check("Calc is in front", "Calc" in b("frontmost_app"), b("frontmost_app"))
    b("clipboard_write", text="")
    follow = Follow()
    b("type_text", text=text + "\n", agent="Awa")
    path = follow.stop()
    check("the cursor goes from cell to cell", len({x for _t, x, _y in path}) > 3 and len({y for _t, _x, y in path}) > 2, f"{len(path)} places")
    for keys in ("ctrl+home", "shift+right", "shift+down", "ctrl+c"):
        b("key", keys=keys, agent="Awa")
    picture("calc")
    got = until(lambda: b("clipboard_read"), 3).replace("\r", "\n").strip("\n")
    check("cells typed exactly in Calc, and kept when they are selected", got == text, f"{got!r}")
    close_unsaved(b, title)


def group_console(b):
    """A command typed in a console, with Enter at its end."""
    terminal = shutil.which("wt")
    for name, command in (("Console", ["conhost.exe", "cmd.exe", "/k", "title Cible Console"]),
                          ("Terminal", terminal and [terminal, "-w", "new", "--title", "Cible Terminal", "--suppressApplicationTitle", "cmd.exe"])):
        if not command:
            info(f"no {name} here")
            continue
        file, title = os.path.join(WORK, name + ".txt"), "Cible " + name
        subprocess.Popen(command)
        if not check(f"{name} opens", until(lambda: window_named(title), 15)):
            continue
        b("window", window=title, action="focus", agent="Awa")
        try:
            said = b("type_text", text=f'echo {PHRASE}> "{file}"\n', agent="Awa")
        except Refused as e:
            said = f"refused: {e}"
        held = lambda path: os.path.exists(path) and open(path, encoding="utf-8", errors="replace").read()
        got = until(lambda: held(file), 5)
        check(f"{name}: the command was typed and run", (got or "").strip() == PHRASE, f"{got!r} {said}")
        picture(name)
        secret = os.path.join(WORK, name + "-secret.txt")
        try:
            b("type_text", text=f"\"{sys.executable}\" -c \"import getpass; open(r'{secret}', 'w').write(getpass.getpass())\"\n", agent="Awa")
            until(lambda: "Password" in (w.UI.field_text(200) or ""), 10)
            said = b("type_text", text="secret42\n", agent="Awa")
        except Refused as e:
            said = f"refused: {e}"
        check(f"{name}: a password that does not show", until(lambda: held(secret), 5) == "secret42" and "Check it" not in said, f"{b.took:.1f} s: {said}")
        b("window", window=title, action="close", agent="Awa")


def one_browser(b, name, command):
    global group
    group = name
    site = Site(name)
    if command:
        subprocess.Popen(command + [site.url], creationflags=0x08000000)
    else:
        info(b("open_url", url=site.url, agent="Awa"))
    site.hwnd = None
    if not check("the page opens", site.heard("open", seconds=40)):
        picture(name)
        return
    until(lambda: window_named("Cible Web"), 10)
    title = "Cible Web"
    b("window", window=title, action="maximize", agent="Awa")
    try:
        info(b("wait_for", name="Envoyer", app=title, timeout=20, agent="Awa"))
    except Refused as e:
        info(e)
    picture(name)
    by_name(b, site, title)
    hand, off = Hand(), []
    for _ in range(4):
        site.mark()
        b("click_element", name="Envoyer", app=title, agent="Awa")
        for e in site.heard("down") or {}, site.heard("click") or {}:
            off.append((round(e.get("dx", 99), 1), round(e.get("dy", 99), 1)))
    hand.stop()
    check("someone touches the mouse: the click hardly moves", all(abs(v) <= 4 for v in sum(off, ())), off)
    until(lambda: site.events("scroll"), 2)
    b("key", keys="ctrl+home", agent="Awa")
    time.sleep(0.5)
    site.mark()
    b("scroll", direction="down", amount=3, x=600, y=400, agent="Awa")
    check("the page scrolls", site.heard("scroll", lambda e: e["v"] > 100), site.events("scroll"))
    b("key", keys="ctrl+home", agent="Awa")
    time.sleep(0.5)
    for field, kind in (("Nom", "name"), ("Notes", "notes"), ("Brouillon", "draft")):
        b("click_element", name=field, role="text field", app=title, agent="Awa")
        path, _ = typed_right(b, site, kind, f"the field {field}", LINES[:1] if kind == "name" else LINES)
        if kind == "notes":
            follows(path)
    b("key", keys="tab", agent="Awa")
    typed_right(b, site, "free", "a place to write that has no name", LINES[:2])
    b("key", keys="tab", agent="Awa")
    try:
        check("nothing is typed on a part of the page that is not a field", False, b("type_text", text="perdu", agent="Awa"))
    except Refused as e:
        check("nothing is typed on a part of the page that is not a field", "nothing was typed" in str(e) and "Carte" in str(e), e)
    b("screenshot")
    picture(f"{name}-text")
    b("key", keys="ctrl+home", agent="Awa")
    b("click_element", name="Page d\u2019essai", app=title, agent="Awa")
    try:
        check("Enter is not pressed after a text that went nowhere", False, b("type_text", text="perdu\n", agent="Awa"))
    except Refused as e:
        check("Enter is not pressed after a text that went nowhere", "Enter was not pressed" in str(e), e)
    b("window", window=title, action="close", agent="Awa")
    site.http.shutdown()


def group_web(b):
    def web(b, name, command):
        try:
            one_browser(b, name, command)
        except Exception:  # noqa: BLE001: the other browsers still say something
            check("no accident", False, "")
            print(traceback.format_exc()[-1500:], flush=True)
            picture(f"accident-{name}")
            for x in w.windows():
                if x["exe"].lower() in ("msedge.exe", "chrome.exe", "firefox.exe"):
                    w.close(x["hwnd"])
            time.sleep(1.0)
    web(b, "default browser", None)
    places = [os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")]
    find = lambda *path: next((p for p in (os.path.join(x, *path) for x in places) if os.path.isfile(p)), None)
    edge, chrome, firefox = find("Microsoft", "Edge", "Application", "msedge.exe"), find("Google", "Chrome", "Application", "chrome.exe"), find("Mozilla Firefox", "firefox.exe")
    for name, path in (("edge", edge), ("chrome", chrome)):
        if path:
            web(b, name, [path, "--no-first-run", "--no-default-browser-check", "--disable-sync", f"--user-data-dir={os.path.join(WORK, name)}"])
    if firefox:
        profile = os.path.join(WORK, "firefox")
        os.makedirs(profile, exist_ok=True)
        with open(os.path.join(profile, "user.js"), "w") as f:
            f.write('user_pref("termsofuse.bypassNotification", true);user_pref("browser.preonboarding.enabled", false);user_pref("browser.aboutwelcome.enabled", false);user_pref("datareporting.policy.dataSubmissionEnabled", false);user_pref("browser.shell.checkDefaultBrowser", false);\n')
        web(b, "firefox", [firefox, "-no-remote", "-profile", profile])


def group_explorer(b):
    folder = os.path.join(WORK, "Dossier test")
    os.makedirs(os.path.join(folder, "Sous-dossier"), exist_ok=True)
    for n in ("Rapport.txt", "Photo \u00e9t\u00e9.txt"):
        with open(os.path.join(folder, n), "w") as f:
            f.write(n)
    subprocess.Popen(["explorer.exe", folder])
    b("wait_for", window="Dossier test", timeout=20, agent="Awa")
    b("window", window="Dossier test", action="focus", agent="Awa")
    describes(b, "files are described", "Dossier test", "Rapport", "Sous-dossier")
    picture("explorer")
    said = b("click_element", name="Rapport", role="list item", app="Dossier test", agent="Awa")
    check("a file is selected", "selected" in b("find_elements", name="Rapport", app="Dossier test"), said)
    said = b("click_element", name="Sous-dossier", app="Dossier test", double=True, agent="Awa")
    check("a folder opens with a double click", until(lambda: window_named("Sous-dossier"), 5), said)
    b("window", window="Sous-dossier", action="close", agent="Awa")
    said = b("find_elements", app="desktop")
    check("the taskbar is described", "Start" in said, f"{b.took * 1000:.0f} ms: {said[:400]!r}")
    said = b("click_element", name="Start", app="desktop", agent="Awa")
    time.sleep(1.2)
    front = w.window(w.foreground())
    check("the Start menu opens", front and "start" in (front["exe"] + front["app"] + front["title"]).lower() or "earch" in str(front), front)
    picture("start")
    b("key", keys="esc", agent="Awa")
    said = b("open_application", name="Paint", agent="Awa")
    info(said[:200])
    b("window", window="Paint", action="maximize", agent="Awa")
    time.sleep(1.0)
    scale = w.screen_size()[0] / min(1280, w.screen_size()[0])
    b("drag", from_x=300, from_y=330, to_x=420, to_y=390, duration=0.6, agent="Awa")
    took = b.took
    b("move_mouse", x=300, y=600)

    def dark():
        b("screenshot")
        return min(sum(pixel(b.images[0], 360 + i, 360 + j)) for i in (-1, 0, 1) for j in (-1, 0, 1))
    began = time.monotonic()
    found = until(lambda: dark() < 600, 3)
    check("a line drawn in Paint", found, f"darkest pixel there {dark()}, scale {scale}, drag {took:.1f} s, seen {time.monotonic() - began:.1f} s later")
    picture("paint")
    b("window", window="Paint", action="close", agent="Awa")
    if window_named("Paint"):
        said = b("find_elements", app="Paint", role="button")
        answer = next((n for n in ("Don't Save", "Don\u2019t save", "Don't save") if n.lower() in said.lower()), "Don't Save")
        b("click_element", name=answer, app="Paint", agent="Awa")
    b("open_application", name="Command Prompt", agent="Awa")
    out = os.path.join(WORK, "console.txt")
    b("type_text", text=f"echo {PHRASE}> \"{out}\"\n", agent="Awa")
    got = until(lambda: os.path.isfile(out) and open(out, encoding="oem").read().strip(), 5)
    check("a command typed in a console", got == PHRASE, got)
    picture("console")
    b("type_text", text="exit\n", agent="Awa")


def overlay_windows():
    """Windows of Bolokoni itself, with their place."""
    out = []
    for h in w._all():
        if w.class_of(h) == "Static" and w._visible(h) and w.user32.GetWindowLongPtrW(h, -20) & 0x80000:
            r = w.RECT()
            w.user32.GetWindowRect(h, byref(r))
            out.append(r.box())
    return out


def screen_pixel(x, y):
    """What is on the screen at a place, drawings included."""
    dc = w.user32.GetDC(None)
    try:
        w.gdi32.GetPixel.argtypes = [c_void_p, c_int, c_int]
        v = w.gdi32.GetPixel(dc, x, y)
        return v & 255, v >> 8 & 255, v >> 16 & 255
    finally:
        w.user32.ReleaseDC(None, dc)


def group_agents(b):
    sw, sh = w.screen_size()
    scale = sw / min(1280, sw)
    app = App("tk2", TK, "Cible Tk")
    b("window", window="Cible Tk", action="maximize", agent="Awa")
    b("screenshot", agent="Moussa")
    b("move_mouse", x=700, y=200, agent="Moussa")
    b("screenshot", agent="Awa")
    b("move_mouse", x=300, y=150, agent="Awa")
    drawn = until(lambda: overlay_windows(), 6)
    time.sleep(1.2)
    drawn = overlay_windows()
    check("the border, the title and the cursors are drawn", len(drawn) >= 8, drawn)
    check("one place for each agent", any(abs(x - 700 * scale) < 4 and abs(y - 200 * scale) < 4 for x, y, _w, _h in drawn) and any(abs(x - 300 * scale) < 4 for x, _y, _w, _h in drawn), drawn)
    b("screenshot", agent="Awa")
    edge = pixel(b.images[0], 1, 230)
    green = lambda c: c[1] > c[0] + 40 and c[1] > c[2] + 40
    check("the images are without the drawings", not green(edge), f"image {edge}, screen {screen_pixel(2, int(230 * scale))}")
    app.mark()
    b("click", x=2, y=200, agent="Awa")
    check("a click goes through the border", app.heard("press"), app.events())
    app.mark()
    b("click", x=700 + 40, y=200 + 28, agent="Awa")
    check("a click goes through the name of another agent", app.heard("press"), app.events())
    follow = Follow()
    b("move_mouse", x=1000, y=300, agent="Awa")
    path = follow.stop()
    check("the cursor follows the pointer", len(path) >= 8 and abs(path[-1][1] - 1000 * scale) < 2, f"{len(path)} places, last {path[-1][1:] if path else None}, {b.took:.2f} s")
    b("click", x=640, y=560, agent="Awa")
    try:
        check("an agent looks before it acts after another", False, b("click", x=100, y=100, agent="Moussa"))
    except Refused as e:
        check("an agent looks before it acts after another", "since you last looked" in str(e), e)
    films = Server(BOLOKONI_OVERLAY_RECORD="1", BOLOKONI_STATE_DIR=STATE + "2")
    films("window", window="Cible Tk", action="focus", agent="Awa")
    films("move_mouse", x=300, y=150, agent="Awa")
    films("screenshot", agent="Moussa")
    films("move_mouse", x=700, y=200, agent="Moussa")
    time.sleep(1.5)
    films("move_mouse", x=700, y=210, agent="Moussa")
    until(lambda: films("screenshot", agent="Moussa") and green(pixel(films.images[0], 1, 230)), 3)
    check("with BOLOKONI_OVERLAY_RECORD they are in the images", green(pixel(films.images[0], 1, 230)), pixel(films.images[0], 1, 230))
    picture("agents", films.images[0])
    x, y, _w, _h = w.frame(app.hwnd)
    films("click", x=int((x + 300) / scale), y=int((y + 600) / scale), agent="Moussa")
    films("type_text", text=PHRASE, agent="Moussa")
    films("screenshot", agent="Moussa")
    picture("agents-text", films.images[0])
    films.stop()
    time.sleep(0.5)
    app.close()


OWN_OVERLAY = ("import sys; sys.path.insert(0, sys.argv[1]); from bolokoni_mcp import overlay, overlay_windows as o; o.BY_A_PROGRAM = int(sys.argv[3]); "
               "overlay.main(sys.argv[2], 1)")


def group_esc(b):
    """Esc of the user: here a program has to press it, so this overlay is told to take it for a hand."""
    state = STATE + "3"
    os.makedirs(state, exist_ok=True)
    app = App("forms3", FORMS, "Cible Forms")
    for sent, stops in ((0x12, False), (0, True)):
        over = subprocess.Popen([sys.executable, "-I", "-c", OWN_OVERLAY, ROOT, state, str(sent)], creationflags=0x08000000)
        time.sleep(1.0)
        s = Server(BOLOKONI_STATE_DIR=state)
        s("window", window="Cible Forms", action="focus", agent="Awa")
        s("click_element", name="Notes", app="Cible Forms", agent="Awa")
        time.sleep(0.4)
        app.mark()
        pressed = []

        def esc():
            time.sleep(1.0)
            pressed.append(time.perf_counter())
            w.key(0x1B, True)
            w.key(0x1B, False)
        threading.Thread(target=esc, daemon=True).start()
        text = "0123456789" * 40
        try:
            said, refused = s("type_text", text=text, agent="Awa", char_delay=0.01), False
        except Refused as e:
            said, refused = str(e), True
        after = time.perf_counter() - pressed[0]
        got = len((app.events("notes") or [{"n": ""}])[-1]["n"])
        if stops:
            check("Esc of the user stops a long text", refused and "pressed Esc" in said and after < 1.0 and 10 < got < 400, f"after {after:.2f} s, {got} characters: {said[:80]}")
            try:
                check("nothing more is done afterwards", False, s("click", x=100, y=100, agent="Awa"))
            except Refused as e:
                check("nothing more is done afterwards", "pressed Esc" in str(e), e)
            picture("esc")
        else:
            check("Esc sent by a program does not stop anything", not refused, f"{got} characters: {said[:80]}")
        s.stop()
        over.kill()
        over.wait()
        w.bring_forward(app.hwnd)
        w.key(0x11, True), w.key(0x41, True), w.key(0x41, False), w.key(0x11, False), w.key(0x2E, True), w.key(0x2E, False)
    app.close()


def run_lower(command):
    """Start a program with the trust of an ordinary one, from an administrator."""
    class Label(ctypes.Structure):
        _fields_ = [("sid", c_void_p), ("flags", c_ulong)]

    class Startup(ctypes.Structure):
        _fields_ = [("size", c_ulong), ("p", c_void_p * 3), ("n", c_ulong * 8), ("s", ctypes.c_ushort * 2), ("q", c_void_p * 4)]
    a, token, lower, sid, started = ctypes.WinDLL("advapi32", use_last_error=True), c_void_p(), c_void_p(), c_void_p(), (c_void_p * 3)()
    ok = a.OpenProcessToken(c_void_p(w.kernel32.GetCurrentProcess()), c_ulong(0x8B), byref(token)) and a.DuplicateTokenEx(token, c_ulong(0x02000000), None, 2, 1, byref(lower))
    ok = ok and a.ConvertStringSidToSidW(ctypes.c_wchar_p("S-1-16-8192"), byref(sid))
    ok = ok and a.SetTokenInformation(lower, 25, byref(Label(sid, 0x20)), c_ulong(ctypes.sizeof(Label) + a.GetLengthSid(sid)))
    ok = ok and a.CreateProcessAsUserW(lower, None, ctypes.create_unicode_buffer(subprocess.list2cmdline(command)), None, None, False, c_ulong(0x08000000), None, None,
                                       byref(Startup(ctypes.sizeof(Startup))), started)
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())


LOWER = """
import json, subprocess, sys
root, out, hwnd = sys.argv[1:4]
sys.path.insert(0, root)
from bolokoni_mcp import winapi as w
p = subprocess.Popen([sys.executable, "-I", root + "/bolokoni.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=0x08000000)
got = {"level": w._level(), "out": w.out_of_reach(int(hwnd))}
for n, (tool, args) in enumerate((("window", {"window": "Cible Forms", "action": "focus"}), ("find_elements", {"app": "Cible Forms", "name": "Envoyer"}),
                                  ("click_element", {"app": "Cible Forms", "name": "Envoyer"}), ("type_text", {"text": "abc"}), ("key", {"keys": "tab"}))):
    p.stdin.write((json.dumps({"id": n, "method": "tools/call", "params": {"name": tool, "arguments": args}}) + "\\n").encode()); p.stdin.flush()
    got[tool] = json.loads(p.stdout.readline())["result"]["content"][0]["text"]
p.stdin.close()
open(out + ".tmp", "w", encoding="utf-8").write(json.dumps(got)); import os; os.replace(out + ".tmp", out)
"""


def group_reach(b):
    """A window of an administrator, seen from a server that is not one."""
    if not w.elevated():
        return info("not an administrator: nothing to compare")
    app = App("forms4", FORMS, "Cible Forms")
    out, code = os.path.join(WORK, "reach.txt"), os.path.join(WORK, "reach.py")
    with open(code, "w") as f:
        f.write(LOWER)
    run_lower([sys.executable, "-I", code, ROOT, out, str(app.hwnd)])
    got = json.loads(until(lambda: os.path.isfile(out) and open(out, encoding="utf-8").read(), 40) or "{}")
    check("a window of an administrator is out of reach of another program", got.get("out"), got.get("level"))
    for tool in ("click_element", "type_text", "key"):
        check(f"{tool} says so, and does nothing", "administrator" in got.get(tool, ""), got.get(tool, ""))
    info(f"the rest: {got.get('window', '')[:150]} / {got.get('find_elements', '')[:150]}")
    check("nothing reached that window", not app.events("click"), app.events())
    check("and within reach of an administrator", not w.out_of_reach(app.hwnd), w._level())
    app.close()


JAVA = """
import java.awt.event.*; import java.io.*; import java.nio.charset.StandardCharsets; import javax.swing.*;
public class Cible {
  static void say(String log, String s) { try (Writer w = new OutputStreamWriter(new FileOutputStream(log, true), StandardCharsets.UTF_8)) { w.write(s + "\\n"); } catch (IOException e) { } }
  static String q(String s) { StringBuilder b = new StringBuilder(); for (char c : s.toCharArray()) b.append(c < 32 || c > 126 || c == '"' || c == '\\\\' ? String.format("\\\\u%04x", (int) c) : "" + c); return b.toString(); }
  public static void main(String[] a) throws Exception { SwingUtilities.invokeAndWait(() -> {
    JFrame f = new JFrame("Cible Java"); f.setLayout(null); JButton b = new JButton("Envoyer"); b.setBounds(40, 40, 160, 40); f.add(b);
    JTextArea t = new JTextArea(); t.setBounds(40, 120, 700, 300); f.add(t);
    b.addMouseListener(new MouseAdapter() { public void mousePressed(MouseEvent e) { say(a[0], "{\\"e\\":\\"press\\",\\"x\\":" + e.getX() + ",\\"y\\":" + e.getY() + "}"); } });
    t.getDocument().addDocumentListener(new javax.swing.event.DocumentListener() { void n() { say(a[0], "{\\"e\\":\\"text\\",\\"n\\":\\"" + q(t.getText()) + "\\"}"); }
      public void insertUpdate(javax.swing.event.DocumentEvent e) { n(); } public void removeUpdate(javax.swing.event.DocumentEvent e) { n(); } public void changedUpdate(javax.swing.event.DocumentEvent e) { } });
    f.setBounds(200, 80, 820, 520); f.setDefaultCloseOperation(JFrame.EXIT_ON_CLOSE); f.setVisible(true); }); }
}
"""

QT = r'''
import json, sys
from PySide6 import QtCore, QtGui, QtWidgets as Q
log = open(sys.argv[1], "a", encoding="utf-8", buffering=1)
def say(e, n="", v="", **k): log.write(json.dumps(dict(e=e, n=n, v=v, **k)) + "\n")
app = Q.QApplication([]); win = Q.QMainWindow(); win.setWindowTitle("Cible Qt"); box = Q.QWidget(); lay = Q.QVBoxLayout(box); win.setCentralWidget(box)
menu = win.menuBar().addMenu("&Fichier"); recent = Q.QMenu("Récents")
for n in ("Nouveau", "Enregistrer &sous..."): menu.addAction(n, lambda n=n: say("menu", n))
menu.addMenu(recent); recent.addAction("Gao.txt", lambda: say("menu", "Gao.txt"))
b = Q.QPushButton("Envoyer"); b.clicked.connect(lambda: say("click", "Envoyer")); lay.addWidget(b)
d = Q.QPushButton("Interdit"); d.setEnabled(False); lay.addWidget(d)
c = Q.QCheckBox("Accepter"); c.toggled.connect(lambda v: say("check", "Accepter", v)); lay.addWidget(c)
v = Q.QComboBox(); v.setAccessibleName("Ville"); v.addItems(["Bamako", "Ségou", "Mopti"]); v.currentTextChanged.connect(lambda s: say("city", s)); lay.addWidget(v)
t = Q.QPlainTextEdit(); t.setAccessibleName("Notes"); t.textChanged.connect(lambda: say("notes", t.toPlainText())); f = t.font(); f.setPointSize(13); t.setFont(f); lay.addWidget(t)
area = Q.QScrollArea(); inner = Q.QWidget(); il = Q.QVBoxLayout(inner); il.addSpacing(900); z = Q.QPushButton("Tout en bas"); z.clicked.connect(lambda: say("click", "Tout en bas")); il.addWidget(z); area.setWidget(inner); area.setFixedHeight(120); lay.addWidget(area)
win.setGeometry(220, 110, 860, 640); win.show(); app.exec()
'''


def group_toolkits(b):
    try:
        import PySide6  # noqa: F401
    except ImportError:
        info("PySide6 is not installed: no Qt window")
    else:
        app = App("qt", QT, "Cible Qt")
        by_name(b, app, "Cible Qt")
        picture("qt")
        for path in ("Fichier > Nouveau", "Fichier > R\u00e9cents > Gao.txt"):
            app.mark()
            try:
                said = b("click_element", name=path, app="Cible Qt", agent="Awa")
            except Refused as e:
                said = e
                picture("qt-menu")
                b("key", keys="esc", repeat=3)
            check(f"Qt menu {path}", app.heard("menu", lambda e: path.split(" > ")[-1] in e["n"]), said)
        b("click_element", name="Notes", app="Cible Qt", agent="Awa")
        path, _ = typed_right(b, app, "notes", "a Qt field")
        follows(path)
        app.close()
    homes = [(int(m[1]), v) for k, v in os.environ.items() for m in [re.match(r"JAVA_HOME_(\d+)", k)] if m and int(m[1]) >= 11 and os.path.isdir(v)]
    home = max(homes)[1] if homes else None  # older ones do not start a source file
    if not home:
        return info("no Java here")
    source, log = os.path.join(WORK, "Cible.java"), os.path.join(WORK, "java.log")
    with open(source, "w", encoding="utf-8") as f:
        f.write(JAVA)
    open(log, "w").close()
    p = subprocess.Popen([os.path.join(home, "bin", "java.exe"), source, log], creationflags=0x08000000)
    app = App.__new__(App)
    app.log, app.p, app.start, app.hwnd = log, p, 0, until(lambda: window_named("Cible Java"), 40, 0.2)
    if not check("a Java window opens", app.hwnd, home):
        return
    b("window", window="Cible Java", action="focus", agent="Awa")
    info("Java describes: " + b("find_elements", app="Cible Java")[:300])
    picture("java")
    scale, frame = w.screen_size()[0] / min(1280, w.screen_size()[0]), w.RECT()
    w.user32.GetClientRect(c_void_p(app.hwnd), byref(frame))
    at = w.POINT(0, 0)
    w.user32.ClientToScreen(app.hwnd, byref(at))
    z = w.display_scale()
    px, py = int((at.x + 120 * z) / scale), int((at.y + 60 * z) / scale)
    b("click", x=px, y=py, agent="Awa")
    e, want = app.heard("press") or {"x": -99, "y": -99}, real(px, py, scale)
    off = e["x"] - (want[0] - at.x - 40 * z) / z, e["y"] - (want[1] - at.y - 40 * z) / z
    check("click exactly at a pixel in Java", all(abs(v) <= 1 for v in off), off)
    b("click", x=int((at.x + 300 * z) / scale), y=int((at.y + 250 * z) / scale), agent="Awa")
    typed_right(b, app, "text", "a Java field")
    app.close()


# ------------------------------------------------------------------ run ----
def screen(width, height):
    """Ask for a larger screen, on a machine that has none."""
    class Mode(ctypes.Structure):
        _fields_ = [("name", ctypes.c_wchar * 32), ("v", ctypes.c_ushort * 4), ("fields", c_ulong), ("u", ctypes.c_byte * 16), ("s", ctypes.c_short * 5), ("form", ctypes.c_wchar * 32),
                    ("log", ctypes.c_ushort), ("bits", c_ulong), ("width", c_ulong), ("height", c_ulong), ("rest", c_ulong * 10)]
    m = Mode()
    m.v[2] = ctypes.sizeof(Mode)
    w.user32.EnumDisplaySettingsW(None, c_uint(0xFFFFFFFF), byref(m))
    m.width, m.height, m.fields = width, height, 0x80000 | 0x100000
    return w.user32.ChangeDisplaySettingsW(byref(m), 0) == 0


GROUPS = {"basics": group_basics, "forms": group_forms, "wpf": group_wpf, "windows": group_windows, "notepad": group_notepad, "web": group_web, "explorer": group_explorer,
          "console": group_console, "office": group_office,
          "agents": group_agents, "esc": group_esc, "reach": group_reach, "toolkits": group_toolkits}


def main():
    global group
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    w.real_pixels()
    wanted = [a for a in sys.argv[1:] if not a.startswith("-")] or list(GROUPS)
    for a in sys.argv[1:]:
        if a.startswith("--screen="):
            width, height = map(int, a.split("=")[1].split("x"))
            print(f"screen {width}x{height}: {screen(width, height)}")
            time.sleep(1.5)
        if a.startswith("--scale="):  # steps above the scale that Windows recommends
            print(f"scale: {w.user32.SystemParametersInfoW(0x9F, int(a.split('=')[1]), None, 1)}")
            time.sleep(2.5)
    print(f"Windows {sys.getwindowsversion()[:3]}, Python {sys.version.split()[0]}, screen {w.screen_size()} at {w.display_scale():.2f}, administrator {w.elevated()}")
    print("open: " + "; ".join(f"{x['app']} - {x['title']}" for x in w.windows()), flush=True)
    b = Server()
    for name in wanted:
        group, began = name, time.monotonic()
        try:
            GROUPS[name](b)
        except Exception:  # noqa: BLE001: the other groups still say something
            check("no accident", False, "")
            print(traceback.format_exc()[-1800:], flush=True)
            try:
                picture(f"accident-{name}")
            except Exception as e:  # noqa: BLE001
                info(e)
            for title in ("Cible",):
                for x in w.windows():
                    if title in x["title"]:
                        w.close(x["hwnd"])
            if b.p.poll() is not None:
                b = Server()
        info(f"{time.monotonic() - began:.0f} s")
    for s in Server.every:
        if s.p.poll() is None:
            s.stop()
        said = open(s.errors, encoding="utf-8", errors="replace").read().strip()
        if said:
            print("the server wrote: " + said[-1500:])
    shutil.rmtree(WORK, ignore_errors=True)
    print(f"== {passed} ok, {len(failed)} failed" + "".join(f"\n   {f}" for f in failed))
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()

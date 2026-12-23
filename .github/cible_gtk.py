"""A window whose buttons slide down one row as soon as the pointer leaves the button "Armer": cible_gtk.py 3|4 LOG"""
import sys, time
import gi
V, LOG = int(sys.argv[1]), sys.argv[2]
sys.stderr = open(LOG.replace(".log", ".err"), "w", buffering=1)
gi.require_version("Gtk", f"{V}.0")
from gi.repository import GLib, Gtk
rows, state = [], {"armed": False}


def say(s):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(s + "\n")


def put(shift):
    for i, b in enumerate(rows):
        fixed.move(b, 420, 40 + 44 * i + shift)


def slide():
    t = min(1, (time.monotonic() - state["began"]) / 0.2)
    put(round(44 * t))
    return t < 1


def arm(_b):
    put(0)
    state["armed"] = True
    say("Armer")


def left(*_):
    if state["armed"]:
        state.update(armed=False, began=time.monotonic())
        GLib.timeout_add(10, slide)


def build(win):
    global fixed
    fixed = Gtk.Fixed()
    b = Gtk.Button(label="Armer")
    b.connect("clicked", arm)
    if V == 3:
        b.connect("leave-notify-event", lambda *_: left())
    else:
        c = Gtk.EventControllerMotion()
        c.connect("leave", left)
        b.add_controller(c)
    fixed.put(b, 30, 60)
    for name in ("Bamako", "S\u00e9gou", "Mopti", "Gao", "Kidal"):
        r = Gtk.Button(label=name)
        r.set_size_request(130, 40)
        r.connect("clicked", lambda _b, n=name: say(n))
        rows.append(r)
        fixed.put(r, 420, 0)
    put(0)
    win.set_title("Cible GTK")
    win.set_default_size(640, 360)
    if V == 3:
        win.add(fixed)
        win.show_all()
    else:
        win.set_child(fixed)
        win.present()


app = Gtk.Application(application_id=f"dev.bolokoni.Cible{V}")
app.connect("activate", lambda a: build(Gtk.ApplicationWindow(application=a)))
app.run([])

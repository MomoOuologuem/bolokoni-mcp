"""The window of Bolokoni: what the system allows, the assistants to connect, and a button to stop everything."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import clients  # noqa: E402  (also finds bolokoni_mcp)
from bolokoni_mcp import __version__, i18n  # noqa: E402
from bolokoni_mcp.agents import state_dir, write_stop  # noqa: E402

HELP = "https://github.com/MomoOuologuem/bolokoni-mcp#readme"
PANES = "x-apple.systempreferences:com.apple.preference.security?Privacy_"
TEXTS = {
    "en": {
        "about": "Lets your AI assistant use this computer",
        "system": "This computer", "assistants": "Your assistants",
        "accessibility": "Accessibility: click and type", "screen_recording": "Screen Recording: see the screen",
        "server": "Bolokoni server", "checking": "checking…", "works": "works", "fails": "does not start",
        "allowed": "allowed", "missing": "not allowed", "allow": "Allow…", "again": "Check again",
        "yes": "connected", "no": "not connected", "other": "connected to another copy", "unreadable": "settings cannot be read",
        "connect": "Connect", "update": "Use this one", "disconnect": "Disconnect",
        "none": "No assistant found. Install Claude, Codex, Cursor or another one, then open this window again.",
        "restart": "Done. Quit {} completely, then open it again.",
        "turn_on": "Turn on Bolokɔni in the settings. If macOS wants to quit it, choose Later.",
        "stop": "Stop Bolokoni", "stopped": "Bolokoni has stopped everywhere. To go on, tell your assistant.",
        "help": "Help", "move": "First drag Bolokoni into the Applications folder, and open it from there.",
        "failed": "This did not work: {}"},
    "fr": {
        "about": "Permet à votre assistant IA d’utiliser cet ordinateur",
        "system": "Cet ordinateur", "assistants": "Vos assistants",
        "accessibility": "Accessibilité : cliquer et écrire", "screen_recording": "Enregistrement de l’écran : voir l’écran",
        "server": "Serveur Bolokoni", "checking": "vérification…", "works": "fonctionne", "fails": "ne démarre pas",
        "allowed": "autorisé", "missing": "non autorisé", "allow": "Autoriser…", "again": "Vérifier",
        "yes": "connecté", "no": "non connecté", "other": "connecté à une autre copie", "unreadable": "réglages illisibles",
        "connect": "Connecter", "update": "Utiliser celle-ci", "disconnect": "Déconnecter",
        "none": "Aucun assistant trouvé. Installez Claude, Codex, Cursor ou un autre, puis rouvrez cette fenêtre.",
        "restart": "C’est fait. Quittez complètement {}, puis rouvrez-le.",
        "turn_on": "Activez Bolokɔni dans les réglages. Si macOS propose de le quitter, choisissez Plus tard.",
        "stop": "Arrêter Bolokoni", "stopped": "Bolokoni est arrêté partout. Pour continuer, dites-le à votre assistant.",
        "help": "Aide", "move": "Glissez d’abord Bolokoni dans le dossier Applications, puis ouvrez-le de là.",
        "failed": "Cela n’a pas marché : {}"},
}
GOOD, BAD, QUIET = "#22a35a", "#e0601a", "#858585"  # readable on a light and on a dark window


def words():
    """English, or French: also for those who read Bamanankan, until somebody translates this window."""
    return TEXTS["en" if i18n.language() == "en" else "fr"]


class Window:
    def __init__(self, tk, ttk):
        self.tk, self.ttk, self.t = tk, ttk, words()
        self.done, self.checks, self.busy = queue.Queue(), 0, False
        self.root = root = tk.Tk(className="Bolokoni")
        root.title("Bolokoni")
        root.resizable(False, False)
        if sys.platform.startswith("linux"):
            ttk.Style().theme_use("clam")
            root.configure(background=ttk.Style().lookup("TFrame", "background"))
        icon = os.path.join(os.path.dirname(os.path.realpath(__file__)), "icon.png")
        self.icon = tk.PhotoImage(file=icon)
        if sys.platform != "darwin":  # there, the application has its own
            root.iconphoto(True, self.icon)

        page = ttk.Frame(root, padding=20)
        page.grid(sticky="nsew")
        page.columnconfigure(0, weight=1)
        head = ttk.Frame(page)
        head.grid(sticky="w", pady=(0, 12))
        self.small = self.icon.subsample(2)
        ttk.Label(head, image=self.small).grid(row=0, column=0, rowspan=2, padx=(0, 12))
        ttk.Label(head, text=f"Bolokoni {__version__}", font=("TkDefaultFont", 18, "bold")).grid(row=0, column=1, sticky="sw")
        ttk.Label(head, text=self.t["about"], foreground=QUIET).grid(row=1, column=1, sticky="nw")

        self.rows = {}
        box = self.box(page, "system")
        self.row(box, "server", self.t["server"])
        self.rows["server"][1].configure(text=self.t["again"], command=self.check)
        self.wanted = ("accessibility", "screen_recording") if sys.platform == "darwin" else ()
        for key in self.wanted:
            self.row(box, key, self.t[key])

        box = self.box(page, "assistants")
        self.clients = [c for c in clients.clients() if c.here()]
        for c in self.clients:
            self.row(box, c.name, c.name)
        if not self.clients:
            ttk.Label(box, text=self.t["none"], wraplength=420).grid(sticky="w")

        self.note = ttk.Label(page, text="", wraplength=460, justify="left")
        self.note.grid(sticky="w", pady=(4, 12))
        foot = ttk.Frame(page)
        foot.grid(sticky="ew")
        foot.columnconfigure(0, weight=1)
        ttk.Button(foot, text=self.t["stop"], command=self.stop).grid(row=0, column=0, sticky="w")
        ttk.Button(foot, text=self.t["help"], command=lambda: webbrowser.open(HELP)).grid(row=0, column=1)

        self.show_clients()
        root.bind("<FocusIn>", lambda e: e.widget is root and self.show_clients())  # the settings may have changed meanwhile
        root.after(100, self.listen)
        if clients.passing():
            self.say(self.t["move"], BAD)
        self.check()

    def box(self, page, key):
        box = self.ttk.LabelFrame(page, text=self.t[key], padding=12)
        box.grid(sticky="ew", pady=(0, 12))
        box.columnconfigure(0, weight=1, minsize=260)
        box.columnconfigure(1, minsize=200)
        return box

    def row(self, box, key, text):
        n = box.grid_size()[1]
        self.ttk.Label(box, text=text).grid(row=n, column=0, sticky="w", pady=3)
        state = self.ttk.Label(box, text="", foreground=QUIET)
        state.grid(row=n, column=1, sticky="w", padx=8)
        button = self.ttk.Button(box, width=14)
        button.grid(row=n, column=2, sticky="e")
        self.rows[key] = state, button

    def mark(self, key, text, color=QUIET):
        self.rows[key][0].configure(text=text, foreground=color)

    def say(self, text, color=""):
        self.note.configure(text=text, foreground=color)

    # -- the server, asked in the background: it may take a while to start
    def check(self, tool="status"):
        if self.busy:
            return
        self.busy = True
        if not self.checks:
            for key in ("server", *self.wanted):
                self.mark(key, self.t["checking"])
            for key in self.wanted:
                self.rows[key][1].grid_remove()
        self.rows["server"][1].state(["disabled"])

        def work():
            try:
                self.done.put((clients.ask_server(tool), None))
            except Exception as e:
                self.done.put((None, e))
        threading.Thread(target=work, daemon=True).start()

    def listen(self):
        try:
            answer, error = self.done.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            self.rows["server"][1].state(["!disabled"])
            self.show_system(answer, error)
        self.root.after(100, self.listen)

    def show_system(self, answer, error):
        if error:
            self.checks = 0
            self.mark("server", self.t["fails"], BAD)
            for key in self.wanted:
                self.mark(key, "?")
            return self.say(self.t["failed"].format(error), BAD)
        self.mark("server", f"{self.t['works']} ({answer.get('version', __version__)})", GOOD)
        for key in self.wanted:
            yes, button = bool(answer.get(key)), self.rows[key][1]
            self.mark(key, self.t["allowed" if yes else "missing"], GOOD if yes else BAD)
            button.configure(text=self.t["allow"], command=lambda key=key: self.allow(key))
            button.grid_remove() if yes else button.grid()
        if all(answer.get(k) for k in self.wanted):
            if self.checks:
                self.say("")
            self.checks = 0
        elif self.checks:  # the user is in the settings: look again from time to time
            self.checks -= 1
            self.root.after(4000, lambda: self.check())

    def allow(self, key):
        """macOS puts Bolokɔni in its lists when asked by it. Only the user turns it on."""
        self.checks = 30
        self.say(self.t["turn_on"])
        self.check("check_permissions")
        subprocess.Popen(["/usr/bin/open", PANES + {"accessibility": "Accessibility", "screen_recording": "ScreenCapture"}[key]])

    # -- the assistants
    def show_clients(self):
        for c in self.clients:
            state, button = c.state(), self.rows[c.name][1]
            self.mark(c.name, self.t[state], {"yes": GOOD, "other": BAD, "unreadable": BAD}.get(state, QUIET))
            what = {"yes": "disconnect", "other": "update"}.get(state, "connect")
            button.configure(text=self.t[what], command=lambda c=c, off=state == "yes": self.change(c, off))
            button.state(["disabled" if state == "unreadable" or clients.passing() else "!disabled"])

    def change(self, client, off):
        try:
            client.disconnect() if off else client.connect()
            self.say(self.t["restart"].format(client.name))
        except (OSError, clients.Unreadable) as e:
            self.say(self.t["failed"].format(e), BAD)
        self.show_clients()

    def stop(self):
        try:
            os.makedirs(state_dir(), mode=0o700, exist_ok=True)
            write_stop(state_dir())
            self.say(self.t["stopped"], BAD)
        except OSError as e:
            self.say(self.t["failed"].format(e), BAD)


def main():
    if "--forget" in sys.argv:  # the application is being removed
        return clients.forget()
    import tkinter
    from tkinter import ttk
    window = Window(tkinter, ttk)
    if "--check" in sys.argv:  # for the tests of a package: open, wait for the server, say what the window shows, and close
        def look():
            if window.busy:
                return window.root.after(200, look)
            window.root.update()
            print(json.dumps({k: str(state.cget("text")) for k, (state, _) in window.rows.items()} | {"note": str(window.note.cget("text"))}))
            window.root.destroy()
        window.root.after(300, look)
    window.root.mainloop()


if __name__ == "__main__":
    main()

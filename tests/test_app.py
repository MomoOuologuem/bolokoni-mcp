"""The application: does it connect and disconnect the assistants without harming their settings? Only in a folder made for it."""
import json
import os
import stat
import sys
import tempfile
import time
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
import clients  # noqa: E402
import window  # noqa: E402

LINE = ["/Applications/Bolokoni.app/Contents/MacOS/bolokoni-mcp"]
WINDOWS = ["C:\\Program Files\\B\\python.exe", "-I", "C:\\é\\bolokoni.py"]


class Assistants(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = folder.name
        self.all = {c.name: c for c in clients.clients(self.home)}

    def write(self, name, text):
        path = self.all[name].path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return self.all[name]

    def read(self, c):
        with open(c.path, encoding="utf-8") as f:
            return f.read()

    def test_round_trip_everywhere(self):
        for c in self.all.values():
            with self.subTest(c.name):
                self.assertFalse(c.path.startswith(os.path.expanduser("~") + os.sep) and not self.home.startswith(os.path.expanduser("~")))
                self.assertEqual(c.state(LINE), "no")
                for line in (LINE, WINDOWS):
                    self.assertNotEqual(c.state(line), "yes")
                    c.connect(line)
                    self.assertEqual(c.state(line), "yes")
                self.assertEqual(c.state(LINE), "other")
                c.disconnect()
                self.assertEqual(c.state(LINE), "no")

    def test_only_those_used_here(self):
        self.assertFalse(any(c.here() for c in self.all.values()))
        self.write("Cursor", "{}")
        self.assertEqual([n for n, c in self.all.items() if c.here()], ["Cursor"])

    def test_json_keeps_the_rest(self):
        before = {"theme": "é", "mcpServers": {"x": {"command": "y"}, "bolokoni": {"command": "old", "args": ["a"], "env": {"BOLOKONI_LANG": "bm"}}}}
        c = self.write("Claude Desktop", json.dumps(before))
        os.chmod(c.path, 0o600)
        self.assertEqual(c.state(LINE), "other")
        c.connect(LINE)
        after = json.loads(self.read(c))
        self.assertEqual(after["mcpServers"].pop("bolokoni"), {"command": LINE[0], "args": [], "env": {"BOLOKONI_LANG": "bm"}})
        del before["mcpServers"]["bolokoni"]
        self.assertEqual(after, before)
        if sys.platform != "win32":
            self.assertEqual([stat.S_IMODE(os.stat(p).st_mode) for p in (c.path, c.path + ".before-bolokoni")], [0o600] * 2)
        self.assertEqual([f for f in os.listdir(os.path.dirname(c.path)) if f.startswith(".bolokoni")], [])

    def test_unreadable_is_left_alone(self):
        for name, text in (("VS Code", '{"servers": {} // mine\n}'), ("Cursor", '{"mcpServers": []}'), ("Cursor", "[1]")):
            c = self.write(name, text)
            self.assertEqual(c.state(LINE), "unreadable")
            self.assertRaises(clients.Unreadable, c.connect, LINE)
            self.assertRaises(clients.Unreadable, c.disconnect)
            self.assertEqual(self.read(c), text)

    def test_opencode_both_ways(self):
        other = {"type": "local", "command": ["x"]}
        for before, where in (({}, ["mcp"]), ({"mcp": {"other": other}}, ["mcp"]), ({"mcp": {"servers": {"other": other}}}, ["mcp", "servers"]),
                              ({"mcp": {"servers": other}}, ["mcp"]),  # a server with that name
                              ({"mcp": {"servers": {}, "bolokoni": {"command": ["old"]}}}, ["mcp"])):  # changed where it is
            with self.subTest(before):
                c = self.write("opencode", json.dumps(before))
                c.connect(WINDOWS)
                self.assertEqual(c.state(WINDOWS), "yes")
                place = json.loads(self.read(c))
                for key in where:
                    place = place[key]
                self.assertEqual(place["bolokoni"], {"type": "local", "command": WINDOWS})
                c.disconnect()
                self.assertNotIn("bolokoni", self.read(c))
                self.assertEqual("other" in self.read(c), "other" in json.dumps(before))

    def test_opencode_turned_off(self):
        for off in ({"enabled": False}, {"disabled": True}):
            c = self.write("opencode", json.dumps({"mcp": {"bolokoni": {"type": "local", "command": LINE, "environment": {"A": "b"}, **off}}}))
            self.assertEqual(c.state(LINE), "other")
            c.connect(LINE)
            self.assertEqual(json.loads(self.read(c))["mcp"]["bolokoni"], {"type": "local", "command": LINE, "environment": {"A": "b"}})

    def test_opencode_two_files(self):
        c = self.all["opencode"]
        json_, jsonc = c.files
        def put(path, text):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        def get(path):
            with open(path, encoding="utf-8") as f:
                return f.read()
        mine = '{\n  // "bolokoni": mine\n  "model": "https://a/b",\n}'
        put(jsonc, mine)
        c.connect(LINE)  # beside the comments, not over them
        self.assertEqual((get(jsonc), c.state(LINE), c.path), (mine, "yes", json_))
        put(json_, "{}")
        ours = '{"mcp": {"bolokoni": {"type": "local", "command": %s}}}' % json.dumps(LINE)
        put(jsonc, ours)
        self.assertEqual((c.state(LINE), c.path), ("yes", jsonc))
        put(json_, ours)
        c.disconnect()
        self.assertEqual((c.state(LINE), "bolokoni" in get(json_) + get(jsonc)), ("no", False))
        kept = '{"mcp": {"bolokoni": {"command": ["x"]}}} // mine'
        put(jsonc, kept)
        self.assertEqual(c.state(LINE), "unreadable")
        self.assertRaises(clients.Unreadable, c.connect, LINE)
        self.assertEqual(get(jsonc), kept)

    def test_toml_keeps_the_rest(self):
        before = ('model = "x"  # mine\nlist = [\n  "[mcp_servers.bolokoni]",\n]\n\n[mcp_servers.bolokoni]\ncommand = "old"\nargs = [\n  "a]",\n  "b",\n]\n'
                  'startup_timeout_sec = 60\n\n[mcp_servers.bolokoni.env]\nBOLOKONI_LANG = "bm"\n\n[mcp_servers.other]\ncommand = "z"\n')
        c = self.write("Codex", before)
        c.connect(WINDOWS)
        text = self.read(c)
        for kept in ('model = "x"  # mine', '  "[mcp_servers.bolokoni]",', "startup_timeout_sec = 60", 'BOLOKONI_LANG = "bm"', '[mcp_servers.other]\ncommand = "z"'):
            self.assertIn(kept, text)
        self.assertNotIn("old", text)
        self.assertNotIn('"a]"', text)
        self.assertEqual(c.state(WINDOWS), "yes")
        c.disconnect()
        self.assertEqual(self.read(c), 'model = "x"  # mine\nlist = [\n  "[mcp_servers.bolokoni]",\n]\n\n[mcp_servers.other]\ncommand = "z"\n')

    @unittest.skipIf(sys.platform == "win32", "links need a right there")
    def test_link_stays_a_link(self):
        real = os.path.join(self.home, "real.json")
        with open(real, "w") as f:
            f.write("{}")
        c = self.all["Cursor"]
        os.makedirs(os.path.dirname(c.path))
        os.symlink(real, c.path)
        c.connect(LINE)
        self.assertTrue(os.path.islink(c.path))
        with open(real) as f:
            self.assertIn("bolokoni", f.read())

    def test_forget_only_this_copy(self):
        self.all["Cursor"].connect(LINE)
        self.all["Codex"].connect(WINDOWS)
        clients.forget(LINE, self.home)
        self.assertEqual((self.all["Cursor"].state(LINE), self.all["Codex"].state(WINDOWS)), ("no", "yes"))


class Server(unittest.TestCase):
    def test_says_why_it_does_not_start(self):
        with self.assertRaisesRegex(OSError, "broken here"):
            clients.ask_server(line=[sys.executable, "-c", "import sys; sys.exit('broken here')"])

    @unittest.skipUnless(sys.platform == "darwin", "macOS")
    def test_not_from_a_place_that_will_not_last(self):
        inside = "/Bolokoni.app/Contents/Resources"
        for folder, passing in (("/Applications", False), ("/Users/a/Applications", False), ("/Volumes/Bolokoni", True),
                                ("/private/var/folders/x/AppTranslocation/y/d", True), ("/private/tmp/x", True), (os.path.expanduser("~/Downloads"), True)):
            self.assertEqual(clients.passing(folder + inside), passing, folder)
        self.assertEqual(clients.command("/Applications" + inside), LINE)

    def test_same_words_in_every_language(self):
        self.assertEqual(window.TEXTS["en"].keys(), window.TEXTS["fr"].keys())

    @unittest.skipUnless(sys.platform == "darwin" or os.environ.get("DISPLAY") or sys.platform == "win32", "no screen")
    def test_buttons(self):
        try:
            import tkinter
            from tkinter import ttk
        except ImportError:
            self.skipTest("tkinter is not installed")
        if tkinter.TkVersion < 8.6:
            self.skipTest("the Tk of Apple ends the process")
        asked = []
        answers = [{"version": "9", "accessibility": True, "screen_recording": False}]
        with tempfile.TemporaryDirectory() as home, \
                unittest.mock.patch.object(clients, "ask_server", lambda tool="status": asked.append(tool) or answers[-1]), \
                unittest.mock.patch.object(clients, "clients", lambda home_=None, known=clients.clients: known(home)), \
                unittest.mock.patch.object(window.subprocess, "Popen"), unittest.mock.patch.dict(os.environ, BOLOKONI_STATE_DIR=home):
            os.makedirs(os.path.join(home, ".cursor"))
            w = window.Window(tkinter, ttk)
            self.addCleanup(lambda: w.root.destroy())

            def settle():
                end = time.monotonic() + 5
                while w.busy and time.monotonic() < end:
                    w.root.update()
                    time.sleep(0.01)
            settle()
            state, button = w.rows["Cursor"]
            self.assertEqual(str(state.cget("text")), w.t["no"])
            button.invoke()
            self.assertEqual(str(state.cget("text")), w.t["yes"])
            self.assertTrue(os.path.exists(os.path.join(home, ".cursor", "mcp.json")))
            button.invoke()
            self.assertEqual(str(state.cget("text")), w.t["no"])
            if sys.platform == "darwin":
                self.assertEqual(str(w.rows["accessibility"][0].cget("text")), w.t["allowed"])
                w.rows["screen_recording"][1].invoke()
                answers.append({**answers[0], "screen_recording": True})
                settle()
                self.assertEqual(asked, ["status", "check_permissions"])
            w.stop()
            self.assertTrue(os.path.exists(os.path.join(home, "stop")))


if __name__ == "__main__":
    unittest.main()

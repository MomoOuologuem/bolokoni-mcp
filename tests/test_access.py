"""What macOS allows: in whose name it is asked, and the small application that holds it.

Nothing is asked of macOS or of the user here, and the desktop is not touched. The application made by these
tests is another one than yours, in a folder that is deleted."""
import contextlib
import io
import json
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bolokoni_mcp import access  # noqa: E402
from bolokoni_mcp.agents import pid_alive, write_stop  # noqa: E402

MAC = sys.platform == "darwin"
if MAC:
    from bolokoni_mcp import macos
TEST = {"CFBundleIdentifier": "io.github.momoouologuem.bolokoni.test"}


class WithApplication(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        for p in (mock.patch.dict(access.ABOUT, TEST), mock.patch.object(access, "FOLDER", cls.folder)):
            p.start()
            cls.addClassCleanup(p.stop)
        cls.app = access.ready()


@unittest.skipUnless(MAC, "macOS only")
class Application(WithApplication):
    def run_in(self, command, **k):
        env = {**os.environ, access.INSIDE: json.dumps(command) if isinstance(command, list) else command}
        return subprocess.run([access.applet(self.app)], capture_output=True, text=True, timeout=60, env=env, **k)

    def test_what_macos_shows(self):
        self.assertEqual(os.path.basename(self.app), "Bolokɔni.app")
        with open(os.path.join(self.app, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
        self.assertEqual((info["CFBundleName"], info["LSBackgroundOnly"]), ("Bolokɔni", True))
        self.assertEqual([k for k in info if k.endswith("UsageDescription")], [])  # it wants neither microphone nor contacts
        with open(os.path.join(self.app, "Contents", "Resources", info["CFBundleIconFile"] + ".icns"), "rb") as shown, open(access.ICON, "rb") as ours:
            self.assertEqual(shown.read(), ours.read())

    def test_macos_knows_it_even_made_again(self):
        said = subprocess.run(["/usr/bin/codesign", "-d", "-r-", self.app], capture_output=True, text=True).stdout
        self.assertEqual(said.strip(), f'designated => identifier "{TEST["CFBundleIdentifier"]}"')

    def test_runs_a_command(self):
        code = "import os, sys; print(input(), os.environ.get('BOLOKONI_INSIDE'), os.environ['WORD']); print('oops', file=sys.stderr); sys.exit(3)"
        with mock.patch.dict(os.environ, WORD="ɲɛgɛn ߒߞߏ"):
            p = self.run_in([sys.executable, "-I", "-c", code], input="I ni ce\n", encoding="utf-8")
        self.assertEqual((p.stdout, p.stderr.splitlines()[-1], p.returncode), ("I ni ce None ɲɛgɛn ߒߞߏ\n", "oops", 3))

    def test_ends_as_the_command_does(self):
        for command, code in ((["/bin/sh", "-c", "kill -9 $$"], 137), (["/no/such/program"], 70), ("not a command", 70), ("", 0)):
            self.assertEqual(self.run_in(command).returncode, code, command)

    def test_kept_as_it_is(self):
        made = os.stat(access.applet(self.app)).st_ino
        with mock.patch.object(access, "works", side_effect=AssertionError("already known")):
            self.assertEqual(access.ready(), self.app)
        with open(os.path.join(self.folder, "app.txt"), "w") as f:  # another macOS, or a lost note: tried again, not made again
            f.write("before")
        with mock.patch.object(access, "works", return_value=True) as tried:
            access.ready()
        self.assertEqual((tried.call_count, os.stat(access.applet(self.app)).st_ino), (1, made))

    def test_made_again(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(access, "works", return_value=True):
            app = os.path.join(folder, "Bolokɔni.app")
            shutil.copytree(self.app, app)
            script = os.path.join(app, "Contents", "Resources", "Scripts", "main.scpt")
            with open(script, "ab") as f:
                f.write(b"damaged")
            access.ready(folder)
            with open(script, "rb") as again, open(script.replace(folder, self.folder), "rb") as good:
                self.assertEqual(again.read(), good.read())
            made = os.stat(access.applet(app)).st_ino
            with mock.patch.object(access, "SCRIPT", access.SCRIPT + "\n// newer"):
                access.ready(folder)
            self.assertNotEqual(os.stat(access.applet(app)).st_ino, made)
            self.assertEqual(sorted(os.listdir(folder)), ["Bolokɔni.app", "app.lock", "app.txt"])

    def test_one_that_fails_is_not_used(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(access, "SCRIPT", "function run() {}"):
                with self.assertRaisesRegex(OSError, "does not work"):
                    access.ready(folder)
                with mock.patch.object(access, "works", side_effect=AssertionError("known to fail")), self.assertRaisesRegex(OSError, "does not work"):
                    access.ready(folder)  # not tried again at each start
                yesterday = time.time() - 90000
                os.utime(os.path.join(folder, "app.txt"), (yesterday, yesterday))
                with mock.patch.object(access, "works", return_value=True) as tried:
                    access.ready(folder)
                self.assertEqual(tried.call_count, 1)


@unittest.skipUnless(MAC, "macOS only")
class Server(WithApplication):
    """The real server, started by a program that macOS does not allow."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.root = os.path.join(cls.folder, "source")  # if yours is in Documents, macOS would ask you if the application may read there
        shutil.copytree(os.path.join(ROOT, "bolokoni_mcp"), os.path.join(cls.root, "bolokoni_mcp"), ignore=shutil.ignore_patterns("__pycache__"))

    START = ("import sys; sys.path.insert(0, sys.argv[1])\n"
             "from bolokoni_mcp import access\n"
             "from bolokoni_mcp.__main__ import main\n"
             "access.FOLDER, access.may_see, access.may_act = sys.argv[2], lambda: 'see' in sys.argv, lambda: 'act' in sys.argv\n"
             "access.ABOUT['CFBundleIdentifier'] = %r\n"
             "main()" % TEST["CFBundleIdentifier"])

    def start(self, *allowed, folder=None, cwd="/", **env):
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, True)
        env = {**os.environ, "BOLOKONI_STATE_DIR": state, "BOLOKONI_OVERLAY": "off", **env}
        p = subprocess.Popen([sys.executable, "-I", "-c", self.START, self.root, folder or self.folder, *allowed], cwd=cwd, env=env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        self.addCleanup(lambda: [f.close() for f in (p.stdin, p.stdout, p.stderr) if not f.closed])
        self.addCleanup(p.wait, 20)
        self.addCleanup(p.kill)
        return p

    def ask(self, p, method, **params):
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}) + "\n")
        p.stdin.flush()
        return json.loads(p.stdout.readline())["result"]

    def number(self, p):
        """The process that answers."""
        self.assertEqual(self.ask(p, "initialize", clientInfo={"name": "test"})["serverInfo"]["name"], "bolokoni")
        said = self.ask(p, "tools/call", name="agent_message", arguments={"action": "send", "to": "all", "text": "hello"})
        self.assertFalse(said["isError"], said)
        said = self.ask(p, "tools/call", name="agents", arguments={})["content"][0]["text"]
        return int(said.split("test-")[1].split()[0].rstrip(".,:;()"))

    def test_goes_on_inside(self):
        p = self.start()
        inner = self.number(p)
        self.assertNotEqual(inner, p.pid)
        self.assertTrue(access.path_of(p.pid).endswith("Bolokɔni.app/Contents/MacOS/applet"))
        self.assertEqual(access.responsible(inner), p.pid)  # macOS asks for the application
        p.stdin.close()
        self.assertEqual(p.wait(20), 0)
        self.assertEqual(p.stderr.read(), "")

    def test_started_from_any_folder(self):
        """The application is not in that folder: if macOS guards it, as it does Documents, nothing has to be asked."""
        with tempfile.TemporaryDirectory() as folder:
            p = self.start(cwd=folder, BOLOKONI_STATE_DIR="state")
            inner = self.number(p)
            where = subprocess.run(["/usr/sbin/lsof", "-a", "-d", "cwd", "-Fn", "-p", f"{p.pid},{inner}"], capture_output=True, text=True).stdout
            self.assertEqual([line for line in where.splitlines() if line[0] == "n"], ["n/", "n/"])
            self.assertIn("agents.json", os.listdir(os.path.join(folder, "state")))
            p.stdin.close()
            p.wait(20)

    def test_leaves_with_the_application(self):
        p = self.start()
        inner = self.number(p)
        p.send_signal(signal.SIGKILL)  # its input stays open: it has to notice by itself
        end = time.monotonic() + 10
        while pid_alive(inner) and time.monotonic() < end:
            time.sleep(0.02)
        self.assertFalse(pid_alive(inner))

    def test_stays_where_it_may_work(self):
        for allowed, env in ((("see", "act"), {}), ((), {"BOLOKONI_APP": "off"})):
            p = self.start(*allowed, **env)
            self.assertEqual(self.number(p), p.pid)
            p.stdin.close()
            self.assertEqual((p.wait(20), p.stderr.read()), (0, ""))

    def test_works_without_the_application(self):
        nowhere = os.path.join(access.ICON, "nowhere")  # a file is not a folder
        p = self.start(folder=nowhere)
        self.assertEqual(self.number(p), p.pid)
        p.stdin.close()
        p.wait(20)
        self.assertRegex(p.stderr.read(), r"^bolokoni: the application Bolokɔni cannot be used \(.+\)\. macOS will ask for \S+ instead\.\n$")


@unittest.skipUnless(MAC, "macOS only")
class SaidYes(unittest.TestCase):
    """The user allows Bolokoni while it runs: it goes on in a new process, and the assistant notices nothing."""
    # the server, with switches that are files, looked at when it starts, and an image of the screen that is a word
    FAKE = """
import json, os, sys
from bolokoni_mcp import access, macos
here = %r
act, see = (os.path.exists(here + name) for name in ("/act", "/see"))
access.may_act = macos.AXIsProcessTrusted = lambda: act
access.may_see = macos.CGPreflightScreenCaptureAccess = lambda: see
access.ask, macos._screen_locked = lambda: None, lambda: False
access.SERVE = f"import sys; sys.path.insert(0, sys.argv[1]); exec(open({here + '/fake.py'!r}).read()); main()"
access.LOOK = f"import os; print(*(int(os.path.exists({here!r} + name)) for name in ('/act', '/see')))"
def screenshot(args):
    macos._need_sight()
    macos._scale.update(x=1.5, y=1.5, w=1000, h=600)
    return "image"
def click(args):
    macos._need_access()
    p = macos._pt(args["x"], args["y"])
    return f"clicked {p.x:g} {p.y:g}"
def start(args):
    return str(os.getpid())
for name, f in (("screenshot", screenshot), ("click", click), ("cursor_position", start)):
    macos.TOOLS[name] = (f, *macos.TOOLS[name][1:])
def main():
    with open(here + "/starts", "a") as f:
        f.write("x")
    macos.main()
"""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        with open(os.path.join(self.dir, "fake.py"), "w", encoding="utf-8") as f:
            f.write(self.FAKE % self.dir)
        code = f"import sys; sys.path.insert(0, sys.argv[1]); exec(open({self.dir + '/fake.py'!r}).read()); main()"
        self.p = subprocess.Popen([sys.executable, "-I", "-c", code, ROOT], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8",
                                  env={**os.environ, "BOLOKONI_STATE_DIR": self.dir + "/state", "BOLOKONI_OVERLAY": "off"})
        self.addCleanup(lambda: [self.p.kill(), self.p.wait(20), self.p.stdin.close(), self.p.stdout.close()])

    def ask(self, *asked):
        """Several requests written at once, and their answers."""
        lines = [json.dumps({"jsonrpc": "2.0", "id": n, "method": m, "params": params}) for n, (m, params) in enumerate(asked)]
        self.p.stdin.write("\n".join(lines) + "\n")
        self.p.stdin.flush()
        return [json.loads(self.p.stdout.readline())["result"] for _ in asked]

    def tools(self, *calls):
        return [r["content"][0]["text"] for r in self.ask(*(("tools/call", {"name": n, "arguments": a}) for n, a in calls))]

    def allow(self, what):
        with open(os.path.join(self.dir, what), "w"):
            pass

    def starts(self):
        return os.path.getsize(os.path.join(self.dir, "starts"))

    def test_without_a_restart(self):
        self.ask(("initialize", {"clientInfo": {"name": "ɲɛgɛn"}}))
        self.assertIn('"screen_recording": false', self.tools(("status", {}))[0])
        self.assertIn("in: Accessibility, and in: Screen Recording", self.tools(("screenshot", {}))[0])
        self.assertIn("has not allowed", self.tools(("screenshot", {}))[0])  # not yet
        self.assertEqual(self.starts(), 1)
        self.allow("see")
        self.assertIn('"accessibility": false, "screen_recording": true', self.tools(("status", {}))[0])
        self.assertEqual(self.tools(("screenshot", {}))[0], "image")
        self.assertIn("in: Accessibility. ", self.tools(("click", {"x": 10, "y": 20}))[0])
        self.allow("act")
        # the three requests are written at once: two of them have been read already when the new process begins
        self.assertEqual(self.tools(("click", {"x": 10, "y": 20}), ("cursor_position", {}), ("agents", {}))[:2], ["clicked 15 30", str(self.p.pid)])
        self.assertIn(f"ɲɛgɛn-{self.p.pid}", self.tools(("agents", {}))[0])  # it has kept its name, and only one
        self.assertEqual(self.tools(("agents", {}))[0].count("ɲɛgɛn-"), 1)
        self.assertEqual(self.starts(), 3)  # one for each yes
        self.p.stdin.close()
        self.assertEqual(self.p.wait(20), 0)

    def test_esc_still_stops_it(self):
        self.ask(("initialize", {}))
        self.tools(("screenshot", {}))
        self.allow("see")
        write_stop(self.dir + "/state")
        self.assertIn("pressed Esc", self.tools(("screenshot", {}))[0])
        self.assertEqual(self.starts(), 1)


@unittest.skipUnless(MAC, "macOS only")
class Refusals(unittest.TestCase):
    """Without a permission macOS drops clicks and keys in silence, and gives an image without windows: Bolokoni has to say so."""

    def setUp(self):
        self.asked = []
        no = {"may_act": lambda: False, "may_see": lambda: False, "ask": lambda: self.asked.append(1), "program": lambda: ("Bolokɔni", "/x/Bolokɔni.app")}
        for p in (mock.patch.multiple(access, **no), mock.patch.multiple(
                macos, AXIsProcessTrusted=lambda: False, CGPreflightScreenCaptureAccess=lambda: False, _seen=False, _screen_locked=lambda: False,
                CGEventPost=self.never, CGEventPostToPid=self.never, CGDisplayCreateImage=self.never, CGWindowListCreateImage=self.never)):
            p.start()
            self.addCleanup(p.stop)

    def never(self, *_):
        raise AssertionError("macOS was not to be called")

    def test_acting(self):
        at = {"x": 5, "y": 5}
        for name, args in (("click", at), ("move_mouse", at), ("scroll", {"direction": "down"}), ("type_text", {"text": "a"}), ("key", {"keys": "return"}),
                           ("hotkey", {"name": "copy"}), ("drag", {"from_x": 1, "from_y": 1, "to_x": 5, "to_y": 5}), ("click_element", {"name": "OK"}),
                           ("find_elements", {}), ("window", {"window": "x", "action": "focus"}), ("background", {"action": "read", "window": "x"})):
            with self.assertRaisesRegex(RuntimeError, "macOS has not allowed Bolokɔni", msg=name):
                macos._call(name, args)
        self.assertEqual(len(self.asked), 11)

    def test_seeing(self):
        with mock.patch.dict(macos._scale, w=1280, h=800):
            for name, args in (("screenshot", {}), ("inspect", {}), ("zoom", {"region": [0, 0, 10, 10]})):
                with self.assertRaisesRegex(RuntimeError, "Screen Recording", msg=name):
                    macos._call(name, args)

    def test_a_batch_stops(self):
        said = macos._call("batch", {"actions": [{"action": "key", "keys": "a"}, {"action": "key", "keys": "b"}], "screenshot": False})
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0]["text"], r"^step 1 \(key\) failed: macOS has not allowed Bolokɔni")

    def test_long_after(self):
        """The user may take their time: a refusal looks again at what they have allowed."""
        access.refused()
        with mock.patch.object(access, "LOOK", "print(1, 1)"), mock.patch.object(access, "_until", 0):
            self.assertFalse(access.allowed_since())
            self.assertIn("in the meantime. Try again", access.refused())
            self.assertTrue(access.allowed_since())

    def test_the_place_is_kept(self):
        """A server that takes the place of another one does not ask itself again where to run."""
        with mock.patch.dict(os.environ, {access.KEPT: "9"}), mock.patch.object(access, "ready", side_effect=AssertionError("already decided")):
            os.environ.pop(access.HOST, None)
            self.assertIsNone(access.move_in())

    def test_the_state(self):
        for name, asks in (("status", 0), ("check_permissions", 1)):
            self.asked.clear()
            state = json.loads(macos._call(name, {})[0]["text"])
            self.assertEqual((state["accessibility"], state["screen_recording"], state["allowed_as"]), (False, False, "Bolokɔni"))
            self.assertEqual((len(self.asked), "to_do" in state), (asks, bool(asks)))
        with mock.patch.multiple(access, may_act=lambda: True, may_see=lambda: True):
            self.assertNotIn("to_do", json.loads(macos._call("check_permissions", {})[0]["text"]))
        self.assertEqual(len(self.asked), 1)

    def test_what_to_tell(self):
        said = access.refused()
        self.assertIn("Bolokɔni in: Accessibility, and in: Screen Recording", said)
        self.assertIn("Only the user can do this", said)
        self.assertNotIn("+", said)
        with mock.patch.multiple(access, may_act=lambda: True, program=lambda: ("node", "/usr/local/bin/node")):
            said = access.refused()
        self.assertIn("turn on node in: Screen Recording", said)
        self.assertIn("+ button: /usr/local/bin/node", said)
        self.assertNotIn("Accessibility", said)


@unittest.skipUnless(MAC, "macOS only")
class Names(unittest.TestCase):
    def test_what_macos_calls_it(self):
        for path, name, whole in (("/Applications/Claude.app/Contents/MacOS/Claude", "Claude", "/Applications/Claude.app"),
                                  ("/A.app/Contents/Frameworks/A Helper.app/Contents/MacOS/A Helper", "A Helper", "/A.app/Contents/Frameworks/A Helper.app"),
                                  ("/opt/python/bin/python3.12", "python3.12", "/opt/python/bin/python3.12")):
            with mock.patch.object(access, "path_of", lambda pid, path=path: path):
                self.assertEqual(access.program(), (name, whole))

    def test_the_assistant_is_above(self):
        access.above.cache_clear()
        self.addCleanup(access.above.cache_clear)
        with mock.patch.dict(os.environ, {access.HOST: "4242"}):
            above = access.above()
        self.assertLessEqual({os.getppid(), 4242}, above | {1})
        self.assertNotIn(os.getpid(), above)

        class App:
            def __init__(self, pid, bid=""):
                self.pid, self.bid = pid, bid
        with mock.patch.dict(os.environ):
            os.environ.pop("BOLOKONI_ALLOW_SELF", None)
            for app, host in ((App(4242), True), (App(999999), False), (App(999999, "com.anthropic.claudefordesktop"), True), (None, False)):
                self.assertEqual(macos._is_host(app), host)
            os.environ["BOLOKONI_ALLOW_SELF"] = "1"
            self.assertFalse(macos._is_host(App(4242)))

    def test_asks_once(self):
        calls = []
        access.ask.cache_clear()
        self.addCleanup(access.ask.cache_clear)
        with mock.patch.object(access, "_yes", lambda name: calls.append(name) or name == "AXIsProcessTrusted"), contextlib.redirect_stderr(io.StringIO()):
            access.ask()
            access.ask()
        self.assertEqual(calls, ["AXIsProcessTrusted", "CGPreflightScreenCaptureAccess", "CGRequestScreenCaptureAccess"])


if __name__ == "__main__":
    unittest.main()

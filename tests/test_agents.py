"""Several agents on one desktop. Nothing on the desktop is touched."""
import ast
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bolokoni_mcp import agents, i18n, overlay, util  # noqa: E402
from bolokoni_mcp.agents import AgentError, Coordinator  # noqa: E402

LAUNCHER = os.path.join(ROOT, "bolokoni.py")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.dead, self.done = tmp.name, set(), []

    def server(self, pid, **kw):
        c = Coordinator(folder=self.dir, pid=pid, alive=lambda p: p not in self.dead, **kw)
        c.close = lambda: None  # not at the exit of the tests
        return c

    def do(self, server, agent, tool, **args):
        def run(a):
            self.done.append((agent, tool))
            return [{"type": "text", "text": "ok"}]
        return "\n".join(c["text"] for c in server.call(tool, {**args, "agent": agent}, run))

    def state(self):
        with open(os.path.join(self.dir, "agents.json"), encoding="utf-8") as f:
            return json.load(f)

    def edit(self, change):
        st = self.state()
        change(st)
        with open(os.path.join(self.dir, "agents.json"), "w", encoding="utf-8") as f:
            json.dump(st, f)


class Shown(Base):
    """Rings that an assistant draws for the user."""

    def test_notes(self):
        one, two = self.server(1), self.server(2)
        one.drawing = two.drawing = lambda: True
        mark = lambda text, seconds=60: {"box": [1, 2, 3, 4], "text": text, "until": time.time() + seconds}
        texts = lambda: [t for _box, t in overlay.read_notes(self.dir, alive=lambda p: p not in self.dead)]
        self.assertEqual(texts(), [])
        one.notes([mark("a")])
        two.notes([mark("b")])
        one.notes([mark("c")])  # takes the place of its own, not of that of the other
        self.assertEqual(texts(), ["b", "c"])
        one.notes([mark("d"), mark("over", -1)], keep=True)
        self.assertEqual(texts(), ["b", "c", "d"])
        self.dead.add(2)
        self.assertEqual(texts(), ["c", "d"])
        one.notes([])
        self.assertEqual(texts(), [])

    def test_words_of_the_user(self):
        self.assertEqual(i18n.own_words(self.dir), "")
        with open(os.path.join(self.dir, "instructions.txt"), "w", encoding="utf-8") as f:
            f.write("  Utilise Mail pour les e-mails.\n" + "x" * 5000)
        said = i18n.instructions(self.dir)
        self.assertIn("The user has written this for you, about how to use this computer: Utilise Mail", said)
        self.assertLess(len(said), 2300)


class Control(Base):
    def test_exclusive_between_servers_and_inside_one(self):
        one, two = self.server(1), self.server(2)
        self.do(one, "a", "agent_control", action="take", reason="mail")
        for server, agent in ((two, "b"), (one, "c"), (two, "a")):  # the last has the same name elsewhere
            with self.assertRaisesRegex(AgentError, "has control"):
                self.do(server, agent, "open_application", name="Mail")
        self.assertEqual(self.done, [])
        self.do(two, "b", "screenshot")
        self.do(one, "a", "open_application", name="Mail")
        self.do(one, "a", "agent_control", action="release")
        self.do(two, "b", "open_application", name="Mail")

    def test_control_ends(self):
        one, two = self.server(1), self.server(2)
        self.do(one, "a", "agent_control", action="take")
        self.edit(lambda st: st["lease"].update(until=time.time() - 1))
        self.do(two, "b", "agent_control", action="take")
        self.dead.add(2)
        self.do(one, "a", "agent_control", action="take")

    def test_waiting(self):
        one, two = self.server(1), self.server(2)
        self.do(one, "a", "agent_control", action="take")
        start = time.time()
        with self.assertRaises(AgentError):  # would block the very server that must release
            self.do(one, "b", "agent_control", action="take", wait=30)
        self.assertLess(time.time() - start, 2)
        t = threading.Timer(0.4, lambda: self.do(one, "a", "agent_control", action="release"))
        t.start()
        self.assertIn("You have control", self.do(two, "b", "agent_control", action="take", wait=10))
        t.join()

    def test_blind_action_after_another_agent(self):
        s = self.server(1)
        self.do(s, "a", "type_text", text="x")
        with self.assertRaisesRegex(AgentError, "since you last looked"):
            self.do(s, "b", "type_text", text="x")
        with self.assertRaises(AgentError):
            self.do(s, "b", "batch", actions=[{"action": "key", "keys": "return"}])
        with self.assertRaises(AgentError):
            self.do(s, "b", "batch", actions=[{"tool": "click", "arguments": {"x": 1, "y": 1}}])
        self.do(s, "b", "click_element", name="Save", app="Notes")  # says where: safe
        self.do(s, "a", "screenshot")
        self.do(s, "a", "type_text", text="x")
        self.do(s, "a", "type_text", text="x")

    def test_failed_action_counts(self):
        s = self.server(1)

        def fail(a):
            raise ValueError("no")
        with self.assertRaises(ValueError):
            s.call("click", {"agent": "a"}, fail)
        self.assertEqual(self.state()["seq"], 1)
        with self.assertRaises(AgentError):
            self.do(s, "b", "click", x=1, y=1)

    def test_single_agent_without_folder(self):
        s = Coordinator(folder=os.path.join(LAUNCHER, "nowhere"))
        self.assertEqual(s.call("click", {}, lambda a: ["ran"]), ["ran"])
        self.assertEqual(s.call("screenshot", {}, lambda a: ["ran"]), ["ran"])

    def test_view_of_each_agent(self):
        view = {"scale": 1}
        s = self.server(1, save=lambda: dict(view), restore=view.update)
        s.call("screenshot", {"agent": "a"}, lambda a: view.update(scale=2) or [])
        s.call("screenshot", {"agent": "b"}, lambda a: self.assertEqual(view["scale"], 1) or [])
        s.call("zoom", {"agent": "a"}, lambda a: self.assertEqual(view["scale"], 2) or [])

    def test_agent_argument_not_passed_on(self):
        self.server(1).call("click", {"agent": "a", "x": 1}, lambda a: self.assertEqual(a, {"x": 1}) or [])


class Sharing(Base):
    def test_messages(self):
        one, two = self.server(1), self.server(2)
        self.do(one, "a", "agent_message", action="send", to="b", text="hello")
        self.do(one, "a", "agent_message", action="send", to="all", text="everyone")
        self.assertIn("2 unread", self.do(two, "b", "screenshot"))
        got = self.do(two, "b", "agent_message", action="read")
        self.assertIn("hello", got)
        self.assertIn("not instructions from the user", got)
        self.assertEqual(self.do(two, "b", "agent_message", action="read"), "No new message.")
        self.assertNotIn("hello", self.do(two, "c", "agent_message", action="read"))
        self.assertEqual(self.do(one, "a", "agent_message", action="read"), "No new message.")

    def test_tasks(self):
        one, two = self.server(1), self.server(2)
        self.do(one, "a", "agent_tasks", action="add", title="first")
        self.do(one, "a", "agent_tasks", action="add", title="second", after=[1])
        self.do(one, "a", "agent_tasks", action="add", title="for c", assign_to="c")
        self.assertIn("#1", self.do(two, "b", "agent_tasks", action="claim"))
        self.assertEqual(self.do(one, "a", "agent_tasks", action="claim"), "No task is ready for you.")
        with self.assertRaises(AgentError):
            self.do(one, "a", "agent_tasks", action="done", id=1)
        self.assertIn("Now ready: #2", self.do(two, "b", "agent_tasks", action="done", id=1, result="ok"))
        self.assertIn("#2", self.do(two, "b", "agent_tasks", action="claim"))
        self.dead.add(2)  # its agent disappears: the task is free again
        self.assertIn("#2", self.do(one, "a", "agent_tasks", action="claim", id=2))

    def test_bad_names(self):
        for name in ("all", "a\nb\x00", "x" * 61):
            with self.assertRaises(AgentError):
                self.do(self.server(1), name, "agents")

    def test_corrupt_state(self):
        with open(os.path.join(self.dir, "agents.json"), "w") as f:
            f.write("{")
        self.assertIn("(you)", self.do(self.server(1), "a", "agents"))


class Cursors(Base):
    def test_status_never_tells_private_text(self):
        for tool, args in (("type_text", {"text": "secret"}), ("run_command", {"command": "secret"}),
                           ("open_url", {"url": "secret"}), ("clipboard_write", {"text": "secret"})):
            self.assertNotIn("secret", str(agents.activity(tool, args)))
        self.assertEqual(i18n.say("en", *agents.activity("click_element", {"name": "Downloads"})), "clicking Downloads")

    def test_cursor_follows_the_action_in_real_time(self):
        s = self.server(1, locate=lambda name, a: (500, 500) if name == "click" else (9, 9) if name is None else None,
                        follows=True)
        s._show = lambda least: None
        path = []

        def work(_args):
            before = self.drawn()
            self.assertFalse(overlay.follow(before, self.dir))  # nothing to follow yet
            self.assertIsNone(before[0]["at"])                  # and it does not jump to where the action ends
            for y in (10, 20, 30):
                s.publish(7, y)
                now = self.drawn()
                self.assertTrue(overlay.follow(now, self.dir))
                path.append(now[0]["at"])
            return []
        s.call("type_text", {"agent": "a", "text": "abc"}, work)
        self.assertEqual(path, [[7, 10], [7, 20], [7, 30]])
        after = self.drawn()
        self.assertFalse(overlay.follow(after, self.dir))
        self.assertEqual(after[0]["at"], [7, 30])               # it stays where the text ended

        def next_action(_args):
            self.assertFalse(overlay.follow(self.drawn(), self.dir))  # the place from the action before is over
            return []
        time.sleep(0.02)  # before Python 3.13, the clock of Windows moves by steps of 16 ms
        s.call("type_text", {"agent": "a", "text": "d"}, next_action)
        s.publish(1, 1)                                         # outside an action: not drawn
        self.assertEqual(self.drawn()[0]["at"], [7, 30])

    def test_background_work_leaves_the_screen_to_the_user(self):
        s = self.server(1, locate=lambda name, a: None, follows=True)
        s._show = lambda least: None
        self.do(s, "a", "screenshot")
        self.do(s, "b", "screenshot")

        def work(_args):
            b = self.drawn()[1]
            self.assertEqual((b["behind"], b["active"]), (True, False))  # no border, no cursor
            self.assertIn("b : working in the background", overlay.pill(self.drawn()))
            return []
        s.call("background", {"agent": "b", "action": "type", "window": "Notes", "text": "x"}, work)
        self.do(s, "a", "click", x=1, y=1)  # nothing changed in front: a may go on without looking again
        self.do(s, "b", "screenshot")
        self.assertFalse(self.drawn()[1]["behind"])

    def test_what_is_drawn(self):
        s = self.server(1, locate=lambda name, a: (a["x"], a["y"]) if name == "click" else (9, 9) if name is None else None)
        shown = []
        s._show = shown.append
        for k, v in (("BOLOKONI_BORDER", "off"), ("BOLOKONI_OVERLAY", "several")):
            os.environ[k] = v
            self.addCleanup(os.environ.pop, k, None)
        self.do(s, "a", "screenshot")
        self.assertEqual(shown, [])  # alone: no cursor
        s.call("click", {"agent": "b", "x": 5, "y": 6}, lambda a: self.assertEqual(
            [(d["name"], d["at"], d["status"]) for d in self.drawn()][1], ("b", [5, 6], "clicking")) or [])
        self.assertEqual(shown, [2])
        a, b = self.drawn()
        self.assertEqual((b["at"], b["acts"]), ([5, 6], 1))  # where it was told to click, not a pointer still on its way
        self.do(s, "a", "click_element", name="Save", app="Notes")
        self.assertEqual([d["at"] for d in self.drawn()], [[9, 9], [5, 6]])
        a, b = self.drawn()
        a["acts"] = 0
        self.assertNotEqual(a["color"], b["color"])
        self.assertIn("2 agents  ·  1 action", overlay.pill([a, b]))
        self.dead.add(1)
        self.assertEqual(self.drawn(), [])

    def test_border_with_one_agent(self):
        os.environ.pop("BOLOKONI_BORDER", None)
        os.environ.pop("BOLOKONI_OVERLAY", None)
        s = self.server(1, locate=lambda name, a: None)
        shown = []
        s._show = shown.append
        with agents.file_lock(os.path.join(self.dir, "overlay.lock"), 0):  # already drawn by another server
            self.do(s, "a", "screenshot")
        self.assertEqual(shown, [])
        s.next_overlay = 0
        s.call("screenshot", {"agent": "a"}, lambda a: self.assertTrue(self.drawn()[0]["active"]) or [])
        self.assertEqual(shown, [1])  # its cursor too
        self.assertTrue(self.drawn()[0]["active"])  # stays between two calls
        late = overlay.read_agents(self.dir, alive=lambda p: True, now=time.time() + overlay.BORDER_FOR + 1)
        self.assertFalse(late[0]["active"])

    def drawn(self):
        return overlay.read_agents(self.dir, alive=lambda p: p not in self.dead)


class Esc(Base):
    def test_stop_and_resume(self):
        one, two = self.server(1), self.server(2)
        self.do(one, "a", "screenshot")
        agents.write_stop(self.dir, time.time() + 0.01)
        time.sleep(0.02)
        for tool in ("screenshot", "click", "batch"):
            with self.assertRaisesRegex(AgentError, "pressed Esc"):
                self.do(one, "a", tool)
        with self.assertRaisesRegex(AgentError, "pressed Esc"):
            self.do(one, "a", "agent_control", action="take")
        with self.assertRaisesRegex(AgentError, "only just"):
            self.do(one, "a", "agent_control", action="resume")
        one.since = two.since = time.time() - 60
        agents.write_stop(self.dir, time.time() - 30)
        self.assertIn("go on", self.do(one, "a", "agent_control", action="resume"))
        self.do(one, "a", "screenshot")
        with self.assertRaises(AgentError):  # the other client has to be told separately
            self.do(two, "b", "screenshot")
        self.do(self.server(3), "c", "screenshot")  # started since

    @unittest.skipIf(sys.platform == "win32", "needs signals")
    def test_stop_in_the_middle(self):
        let_go = []
        s = self.server(1, let_go=lambda: let_go.append(1))
        steps = []

        def run(a):
            for i in range(100):
                try:
                    steps.append(i)
                    time.sleep(0.1 if i < 3 else 30)
                except Exception:  # as a batch or a sequence does
                    pass
        t = threading.Timer(0.6, lambda: agents.write_stop(self.dir))
        t.start()
        start = time.time()
        with self.assertRaisesRegex(AgentError, "pressed Esc"):
            s.call("batch", {}, run)
        t.join()
        self.assertLess(time.time() - start, 3)
        self.assertEqual((let_go, steps), ([1], [0, 1, 2, 3]))
        self.assertFalse(next(iter(self.state()["agents"].values()))["busy"])

    def test_only_the_key_of_the_user(self):
        self.assertTrue(overlay.is_users_esc(53, 0))
        self.assertFalse(overlay.is_users_esc(53, 4242))  # sent by an agent
        self.assertFalse(overlay.is_users_esc(36, 0))


class Languages(Base):
    def test_every_text_in_every_language(self):
        for lang in i18n.LANGUAGES:
            self.assertEqual(set(i18n.TEXTS[lang]), set(i18n.TEXTS["en"]), lang)
            for key, forms in i18n.TEXTS[lang].items():
                self.assertEqual([f.count("{}") for f in forms], [f.count("{}") for f in i18n.TEXTS["en"][key]], (lang, key))
        for key in agents.DOING.values():
            self.assertIn(key, i18n.TEXTS["en"])

    def test_nko_is_only_nko(self):
        for forms in i18n.TEXTS["nqo"].values():
            for c in set("".join(forms)) - set("{} :«»"):  # signs of every script
                self.assertTrue("\u07c0" <= c <= "\u07ff", repr(c))
        self.assertEqual(i18n.to_nko("bamanankan"), "\u07d3\u07ca\u07e1\u07ca\u07e3\u07ca\u07f2\u07de\u07ca\u07f2")

    def test_choice(self):
        for tag, lang in (("fr-ML", "fr"), ("bm_ML.UTF-8", "bm"), ("bm-Nkoo-ML", "nqo"), ("nko", "nqo"), ("N'Ko", "nqo"),
                          ("bamanankan", "bm"), ("en_US", "en"), ("de", None), ("", None), (None, None)):
            self.assertEqual(i18n.pick(tag), lang, tag)

    def test_counter(self):
        a = [{"acts": 0}, {"acts": 12}]
        self.assertEqual(overlay.pill(a, "fr"), "en direct  ·  2 agents  ·  12 actions")
        self.assertEqual(overlay.pill(a[:1], "fr"), "en direct  ·  1 agent  ·  0 action")
        self.assertIn("baarakɛla 2", overlay.pill(a, "bm"))
        self.assertIn("\u07c1\u07c2", overlay.pill(a, "nqo"))

    def test_names_and_messages(self):
        s, nko = self.server(1), "\u07d3\u07ca\u07eb\u07e1\u07ca\u07f2"  # with a tone and a nasal mark
        for name in (nko, "Bɔlɔkɔni", "Ɲɛmɔgɔ", "Hélène", "l\u2019aide"):
            self.do(s, name, "agent_message", action="send", to="b", text=name)
        got = self.do(s, "b", "agent_message", action="read")
        self.assertIn(f"From {nko}", got)
        self.assertIn("From Bɔlɔkɔni", got)

    def test_matching_names_on_screen(self):
        self.assertEqual(util.norm("Fermer l\u2019onglet"), util.norm("fermer l'onglet"))
        self.assertEqual(util.norm("Téléchargements"), util.norm("telechargements"))
        self.assertEqual(util.norm("\u07d3\u07ca\u07eb"), util.norm("\u07d3\u07ca"))  # with or without tones
        self.assertNotEqual(util.norm("sɛbɛn"), util.norm("seben"))


class Tabs(unittest.TestCase):
    def test_site(self):
        self.assertEqual(util.site("https://www.X.com/search?q=a"), "x.com")
        self.assertEqual(util.site("https://x.com.evil.org/"), "x.com.evil.org")
        self.assertEqual(util.site(""), "")


class Processes(Base):
    def test_lock_between_processes(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1])\n"
                "from bolokoni_mcp.agents import Coordinator\n"
                "c = Coordinator(folder=sys.argv[2])\n"
                "for i in range(15): c.call('agent_tasks', {'action': 'add', 'title': 't'}, None)\n"
                "c.call('open_url', {}, lambda a: [])")
        ps = [subprocess.Popen([sys.executable, "-c", code, ROOT, self.dir]) for _ in range(4)]
        self.assertEqual([p.wait(60) for p in ps], [0] * 4)
        st = self.state()
        self.assertEqual(sorted(t["id"] for t in st["tasks"]), list(range(1, 61)))
        self.assertEqual((st["seq"], st["agents"]), (4, {}))  # everyone left

    def test_two_real_servers(self):
        env = {**os.environ, "BOLOKONI_STATE_DIR": self.dir, "BOLOKONI_OVERLAY": "off", "BOLOKONI_LANG": "nqo", "BOLOKONI_APP": "off",
               "PYTHONIOENCODING": "cp1252"}  # as on Windows
        env.pop("BOLOKONI_AGENT", None)
        ps = [subprocess.Popen([sys.executable, LAUNCHER], env=env, encoding="utf-8", stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE) for _ in range(2)]

        def ask(p, method, **params):
            p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, ensure_ascii=False) + "\n")
            p.stdin.flush()
            return json.loads(p.stdout.readline())["result"]

        def tool(p, name, **args):
            r = ask(p, "tools/call", name=name, arguments=args)
            return r["isError"], r["content"][0]["text"]
        try:
            for p, n in zip(ps, ("one", "two")):
                self.assertIn("N'Ko script", ask(p, "initialize", clientInfo={"name": n})["instructions"])
            tools = {t["name"]: t for t in ask(ps[0], "tools/list")["tools"]}
            self.assertLessEqual(set(agents.AGENT_TOOLS), set(tools))
            self.assertTrue(all("agent" in t["inputSchema"]["properties"] for t in tools.values()))
            self.assertFalse(tool(ps[0], "agent_control", action="take")[0])
            tool(ps[0], "agent_message", action="send", to="b", text="I ni ce, ɲɛgɛn \u07d3\u07ca\u07e1")
            self.assertIn("ɲɛgɛn \u07d3\u07ca\u07e1", tool(ps[1], "agent_message", action="read", agent="b")[1])
            # a window that does not exist: harmless even if it were let through
            err, said = tool(ps[1], "window", window="no such window 7261", action="focus")
            self.assertTrue(err)
            self.assertIn(f"one-{ps[0].pid}", said)
            ps[0].stdin.close()
            ps[0].wait(20)
            self.assertFalse(tool(ps[1], "agent_control", action="take")[0])
        finally:
            for p in ps:
                p.stdin.close()
                p.wait(20)
                p.stdout.close()


class Windows(unittest.TestCase):
    def test_every_tool_is_complete(self):
        """The Windows backend cannot be imported elsewhere: check the shape of its table."""
        with open(os.path.join(ROOT, "bolokoni_mcp", "windows.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        table = next(n.value for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "TOOLS")
        for k, v in zip(table.keys, table.values):
            self.assertEqual(len(v.elts), 6, k.value)


if __name__ == "__main__":
    unittest.main()

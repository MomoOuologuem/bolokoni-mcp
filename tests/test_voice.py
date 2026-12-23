"""The voice: orders, sentences, recorder, installation. No microphone is opened and nothing comes from the Internet."""
import array
import functools
import hashlib
import http.server
import importlib.util
import io
import json
import math
import os
import pickle
import plistlib
import random
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bolokoni_mcp import i18n, overlay, voice  # noqa: E402
from bolokoni_mcp.agents import Coordinator, Stopped, file_lock, write_stop  # noqa: E402

RATE = voice.RATE


@functools.lru_cache(maxsize=None)
def room(seconds, db=-62, seed=1):
    """The noise of a quiet room, as 16-bit samples."""
    r, a = random.Random(seed), 32768 * 10 ** (db / 20)
    return array.array("h", (int(max(-32768, min(32767, r.gauss(0, a)))) for _ in range(int(seconds * RATE)))).tobytes()


@functools.lru_cache(maxsize=None)
def speech(seconds, db=-25, seed=2):
    """Something with the rhythm of a voice: about four syllables a second."""
    r, a = random.Random(seed), 32768 * 10 ** (db / 20) * 1.4
    return array.array("h", (int(a * (0.12 + 0.88 * math.sin(math.pi * 4 * i / RATE) ** 2) * math.sin(2 * math.pi * 180 * i / RATE)
                                 + r.gauss(0, 20)) for i in range(int(seconds * RATE)))).tobytes()


def hear(*parts, patience=5, step=10240):
    s, pcm = voice.Sentence(patience), b"".join(parts)
    for at in range(0, len(pcm), step):
        if s.add(pcm[at:at + step]) not in ("waiting", "speaking"):
            break
    return s


class Orders(unittest.TestCase):
    def test_each_way_to_say_an_order_is_that_order(self):
        for n, (meaning, *ways) in enumerate(voice.ORDERS):
            for way in ways:
                self.assertEqual(voice.closest([way], voice.ORDERS), (n, True), meaning)

    def test_what_is_not_an_order(self):
        for said in ("sogo bɛ so kɔnɔ kabini kunun", "n b'a fɛ ka taa sugu la sini", ""):
            self.assertEqual(voice.closest([said], voice.ORDERS), (None, False), said)
        self.assertEqual(voice.closest([], voice.ORDERS), (None, False))
        self.assertEqual(voice.closest(["ɔwɔ"], ()), (None, False))

    def test_a_doubt_is_said(self):
        n, sure = voice.closest(["kumasen jɔ"], voice.ORDERS)
        self.assertEqual((voice.ORDERS[n][0], sure), ("Erase this sentence", False))
        self.assertIn("Not certain", voice.Voice.report(["kumasen jɔ"]))
        self.assertNotIn("Not certain", voice.Voice.report(["a jɔ"]))

    def test_two_orders_as_close_choose_none(self):
        self.assertEqual(voice.closest(["so da"], [("1", "so di"), ("2", "so du")]), (None, False))

    def test_letters(self):
        self.assertEqual(voice.letters("Bɛ́ɛ̀, Ɲi! ŋa_2"), "bɛɛɲiŋa2")
        self.assertLess(voice.distance("ɛ", "e"), voice.distance("ɛ", "k"))
        self.assertEqual(voice.distance("", "a"), 1.0)

    def test_noises_are_not_words(self):
        for written, said in (("<tag>", ""), ("<tag waati jumɛn don", "waati jumɛn don"), ("<ta an bɛ taa <g>", "an bɛ taa"), ("<a jɔ>", "a jɔ"),
                              ("tagama < kɛ", "tagama kɛ")):
            self.assertEqual(voice.words(written), said)

    def test_the_answer_expected_comes_before_the_orders(self):
        said = voice.Voice.report(["a jɔ"], [("a jɔra", "a jɔra"), ("ayi", "ayi")])
        self.assertIn("Closest expected sentence: a jɔra", said)
        self.assertNotIn("known order", said)
        self.assertEqual(voice.best_first(["x", "ayi"], [("ayi", "ayi")]), ["ayi", "x"])
        self.assertEqual(voice.best_first(["x", "y"], [("ayi", "ayi")]), ["x", "y"])

    def test_it_reminds_of_the_risks(self):
        for word in ("may be wrong", "somebody else", "clear yes"):
            self.assertIn(word, voice.Voice.report(["a jɔ"]))


class Sentences(unittest.TestCase):
    def kept(self, s):
        """(beginning, end) of what is kept, in seconds."""
        at = bytes(s.pcm).index(s.sound())
        return at / 2 / RATE, (at + len(s.sound())) / 2 / RATE

    def test_a_sentence_in_a_quiet_room(self):
        s = hear(room(1.5), speech(1.6), room(3))
        self.assertEqual(s.state, "heard")
        a, b = self.kept(s)
        self.assertTrue(0.8 < a < 1.5 and 3.1 < b < 4, (a, b))
        self.assertLess(len(s.pcm) / 2 / RATE, 3.1 + voice.Sentence.QUIET + 0.5)  # it does not wait longer than needed

    def test_somebody_who_speaks_at_once(self):
        s = hear(speech(0.9), room(3))
        self.assertEqual((s.state, s.first), ("heard", 0))

    def test_nobody(self):
        self.assertEqual(hear(room(7)).state, "silence")
        self.assertEqual(hear(bytes(7 * 2 * RATE)).state, "silence")
        self.assertEqual(hear(room(4)).state, "waiting")

    def test_a_noisy_room(self):
        self.assertEqual(hear(room(7, -38)).state, "silence")
        s = hear(room(2, -38), speech(1.5), room(3, -38, 3))
        self.assertEqual(s.state, "heard")
        self.assertTrue(1 < self.kept(s)[0] < 2.1)

    def test_knocks_are_not_words(self):
        knock = speech(0.12, -10)
        self.assertEqual(hear(room(1), knock, room(1.5, seed=3), knock, room(4, seed=4)).state, "silence")
        s = hear(room(1), knock, room(1.4, seed=3), speech(1), room(3, seed=4))
        self.assertEqual(s.state, "heard")
        self.assertGreater(self.kept(s)[0], 1.5)

    def test_pauses(self):
        s = hear(room(1), speech(1), room(0.7, seed=3), speech(1, seed=4), room(3, seed=5))
        self.assertGreater(self.kept(s)[1], 3.7)
        s = hear(room(1), speech(1), room(1.8, seed=3), speech(1, seed=4), room(3, seed=5))
        self.assertLess(self.kept(s)[1], 2.8)

    def test_a_radio_does_not_hold_it_for_ever(self):
        s = hear(room(0.5), speech(voice.LONGEST + 5))
        self.assertEqual(s.state, "heard")
        self.assertLess(len(s.sound()) / 2 / RATE, voice.LONGEST + 2)

    def test_the_size_of_the_pieces_does_not_matter(self):
        parts = room(1), speech(1.2), room(2, seed=3)
        self.assertEqual(hear(*parts).sound(), hear(*parts, step=777).sound())


class FakeMac:
    """In the place of the recorder: plays a sound faster than life into the file, as macOS does."""

    def __init__(self, folder, *states, sound=b""):
        self.folder, self.states, self.sound, self.opened, self.last, self.threads = folder, list(states), sound, 0, None, []

    def run(self, command, **_):
        assert command[0] == "/usr/bin/open", command
        self.opened += 1
        t = threading.Thread(target=self.record, args=(self.states.pop(0),))
        self.threads.append(t)
        t.start()
        return subprocess.CompletedProcess(command, 0, "", "")

    def say(self, ask, state, **more):
        self.last = state
        voice.write_json(os.path.join(self.folder, voice.SAID), {"id": ask["id"], "pid": os.getpid(), "time": time.time(), "state": state, **more})

    def record(self, state):
        path = os.path.join(self.folder, voice.ASK)
        ask = voice.read_json(path)
        if state == "asking":
            self.say(ask, "asking")
            time.sleep(0.5)
            return self.say(ask, "answered")
        if state != "listening":
            return self.say(ask, state, why="broken")
        with open(os.path.join(self.folder, voice.SOUND), "wb") as f:
            f.write(b"RIFF\0\0\0\0WAVEfmt \x10\0\0\0" + struct.pack("<HHIIHH", 1, 1, RATE, 2 * RATE, 2, 16) + b"FLLR" + struct.pack("<I", 4040)
                    + bytes(4040) + b"data\0\0\0\0" + speech(0.3, -5))  # the bell
            f.flush()
            self.say(ask, "listening", **{"from": 0.3})
            at, end = 0, time.monotonic() + 10
            while voice.read_json(path).get("id") == ask["id"] and time.monotonic() < end:
                f.write(self.sound[at:at + 20480] or bytes(20480))
                f.flush()
                at += 20480
                time.sleep(0.01)
        self.say(ask, "done")


EAR = r'''#!%s -I
import base64, json, os, sys
mode = open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "mode")).read()
if mode == "broken":
    raise ModuleNotFoundError("No module named 'numpy'")
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    seconds = len(base64.b64decode(json.loads(line)["pcm"])) / 32000
    if mode == "dies":
        sys.exit("out of memory")
    if mode == "coughs":  # before the sentence
        mode = "speaks"
        print(json.dumps({"ctc": "n", "tdt": ""}), flush=True)
        continue
    print(json.dumps({"ctc": "<tag> a jo" if mode == "speaks" else "", "tdt": "a jɔ" if mode == "speaks" else "<tag", "seconds": seconds}
                     if mode != "fails" else {"error": "ValueError: too short"}), flush=True)
'''


@unittest.skipIf(sys.platform == "win32", "the voice is not on Windows yet")
class Listening(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.shown = []
        self.voice = voice.Voice(tmp.name, lambda state, text="": self.shown.append((state, text)))
        self.addCleanup(self.voice.close)
        self.folder = self.voice.folder
        os.makedirs(os.path.join(self.folder, "python", "bin"))
        self.write(voice.MODEL, "model")
        self.write(os.path.join("python", "bin", "python"), EAR % os.path.realpath(sys.executable))
        os.chmod(voice.python_of(self.folder), 0o700)
        self.write("mode", "speaks")
        for name, value in (("MODEL_SIZE", 5), ("ASKING", 3.0), ("recorder_made", lambda folder: True)):
            p = mock.patch.object(voice, name, value)
            p.start()
            self.addCleanup(p.stop)

    def write(self, name, text):
        with open(os.path.join(self.folder, name), "w", encoding="utf-8") as f:
            f.write(text)

    def listen(self, *states, sound=room(1) + speech(1.2) + room(3, seed=3), **args):
        self.mac = FakeMac(self.folder, *states, sound=sound)
        run = subprocess.run
        with mock.patch.object(voice.subprocess, "run", lambda c, **k: self.mac.run(c, **k) if c[0] == "/usr/bin/open" else run(c, **k)):
            try:
                return self.voice.listen({"seconds": 4, **args})
            finally:
                for t in self.mac.threads:
                    t.join(5)
                self.assertEqual([f for f in (voice.ASK, voice.SOUND) if os.path.exists(os.path.join(self.folder, f))], [])  # nothing is kept

    def test_an_order(self):
        said = self.listen("listening")
        self.assertIn("Heard in Bamanankan: a jɔ\nAnother reading of the same sound: a jo\nClosest known order: a jɔ (Stop)", said)
        self.assertEqual(self.shown, [("listening", ""), (None, ""), ("heard", "a jɔ")])
        self.assertEqual(self.mac.last, "done")
        self.assertIn("Heard", self.listen("listening"))  # with the same ear

    def test_the_bell_is_not_heard(self):
        sizes, real = [], self.voice.understand
        self.voice.understand = lambda pcm: sizes.append(len(pcm) / 2 / RATE) or real(pcm)
        self.listen("listening", sound=speech(1.2) + room(3))
        self.assertTrue(1.1 < sizes[0] < 2, sizes)

    def test_nobody_speaks(self):
        self.assertEqual(self.listen("listening", sound=room(9)), "Nobody spoke in 4 s.")

    def test_a_sound_without_a_word(self):
        self.write("mode", "silent")
        self.assertIn("no word in it", self.listen("listening"))
        self.assertEqual(self.shown, [("listening", ""), (None, "")])

    def test_a_cough_before_the_sentence(self):
        self.write("mode", "coughs")
        self.assertIn("a jɔ", self.listen("listening", sound=room(0.3) + speech(0.4) + room(1.5) + speech(1.2) + room(3, seed=3)))

    def test_a_dead_microphone(self):
        with self.assertRaisesRegex(voice.VoiceError, "no sound at all.*Input"):
            self.listen("listening", sound=b"")

    def test_macos_asks_first(self):
        self.assertIn("a jɔ", self.listen("asking", "listening"))
        self.assertEqual(self.mac.opened, 2)
        self.assertIn(("asking", ""), self.shown)

    def test_the_question_stays_on_the_screen(self):
        with mock.patch.object(voice, "ASKING", 0.1), self.assertRaisesRegex(voice.VoiceError, "Tell them to allow it"):
            self.listen("asking", "listening")
        self.assertEqual(self.mac.opened, 1)
        voice.write_json(os.path.join(self.folder, voice.SAID), {"id": "x", "pid": os.getpid(), "time": time.time() - 5000, "state": "asking"})
        self.assertIn("a jɔ", self.listen("listening"))  # an old question is over

    def test_refused_or_broken(self):
        for state, why in (("denied", "System Settings"), ("failed", "broken")):
            with self.assertRaisesRegex(voice.VoiceError, why):
                self.listen(state)

    def test_esc_closes_the_microphone(self):
        def show(state, text=""):
            if state == "listening":
                raise Stopped
        self.voice.show = show
        with self.assertRaises(Stopped):
            self.listen("listening")
        self.assertEqual(self.mac.last, "done")

    def test_one_at_a_time(self):
        with file_lock(os.path.join(self.folder, "listen.lock"), 0), self.assertRaisesRegex(voice.VoiceError, "already listening"):
            self.listen("listening")

    def test_an_ear_that_stops(self):
        self.write("mode", "dies")
        with self.assertRaisesRegex(voice.VoiceError, "out of memory.*install=true"):
            self.listen("listening")
        self.write("mode", "fails")
        with self.assertRaisesRegex(voice.VoiceError, "too short"):
            self.listen("listening")
        self.voice.close()
        self.write("mode", "speaks")
        self.assertIn("a jɔ", self.listen("listening"))

    def test_the_model_leaves_the_memory(self):
        for sound in (speech(1.2) + room(3, seed=3), room(6)):  # even if nobody has spoken
            with mock.patch.object(voice, "KEEP_EAR", 0.1):
                self.listen("listening", sound=sound)
            end = time.time() + 5
            while self.voice.ear and time.time() < end:
                time.sleep(0.02)
            self.assertIsNone(self.voice.ear)

    def test_repairing(self):
        with mock.patch.object(self.voice, "start_install") as start:
            self.assertIn("a jɔ", self.listen("listening", install=True))  # nothing to repair
            start.assert_not_called()
            self.voice.close()
            self.write("mode", "broken")
            with self.assertRaisesRegex(voice.VoiceError, "numpy"):
                self.listen("listening")
            self.assertIn("has started", self.listen(install=True))
            start.assert_called_once()

    def test_not_installed(self):
        os.remove(os.path.join(self.folder, voice.MODEL))
        with mock.patch.object(self.voice, "start_install") as start:
            for args in ({}, {"install": "yes"}, {"install": False}):
                self.assertRegex(self.listen(**args), "not installed.*Ask the user")
            start.assert_not_called()
        voice.write_json(os.path.join(self.folder, "install.json"), {"state": "failed", "why": "no network"})
        self.assertIn("The last installation failed: no network.", self.listen())

    def test_while_it_is_being_installed(self):
        path = os.path.join(self.folder, "install.json")
        with file_lock(os.path.join(self.folder, "install.lock"), 0):
            voice.write_json(path, {"state": "running", "step": "tools"})
            self.assertIn("(preparing)", self.listen())
            voice.write_json(path, {"state": "running", "step": "model"})
            self.assertIn(" MB)", self.listen())
        self.assertIn("a jɔ", self.listen("listening"))  # cut short, with the computer perhaps: the note is not believed
        voice.write_json(path, {"state": "running", "step": "tools", "time": time.time()})
        self.assertIn("(preparing)", self.listen())  # about to begin


@unittest.skipUnless(os.path.exists("/usr/bin/curl"), "curl is not installed")
class Installing(unittest.TestCase):
    DATA = bytes(random.Random(5).randrange(256) for _ in range(200000))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.asked, test = tmp.name, [], self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.asked.append(self.headers.get("Range"))
                at = int(re.findall(r"\d+", self.headers.get("Range") or "0")[0])
                body = test.DATA[at:]
                if self.path == "/gone":
                    return self.send_error(404)
                self.send_response(206 if at else 200)
                self.send_header("Content-Length", str(len(body)))
                if at:
                    self.send_header("Content-Range", f"bytes {at}-{len(test.DATA) - 1}/{len(test.DATA)}")
                self.end_headers()
                self.wfile.write(body[:50000] if self.path == "/cut" and len(body) > 50000 else body)

            def log_message(self, *_):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/"
        p = mock.patch.object(voice.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)
        self.path = os.path.join(self.dir, voice.MODEL)

    def get(self, name="model", **expected):
        voice.get_model(self.dir, self.url + name, **{"size": len(self.DATA), "sha256": hashlib.sha256(self.DATA).hexdigest(), **expected})

    def read(self):
        with open(self.path, "rb") as f:
            return f.read()

    def test_download(self):
        self.get()
        self.assertEqual(self.read(), self.DATA)
        self.get()
        self.assertEqual(len(self.asked), 1)  # it is there: nothing more is asked
        self.assertEqual(os.listdir(self.dir), [voice.MODEL])

    def test_taken_up_where_it_was_cut(self):
        self.get("cut")
        self.assertEqual(self.read(), self.DATA)
        self.assertEqual(self.asked, [None, "bytes=50000-", "bytes=100000-", "bytes=150000-"])

    def test_another_file_is_refused_and_a_damaged_one_replaced(self):
        with self.assertRaisesRegex(voice.VoiceError, "not the expected model"):
            self.get(sha256="0" * 64)
        self.assertEqual(os.listdir(self.dir), [])
        with open(self.path, "wb") as f:
            f.write(bytes(len(self.DATA)))
        self.get()
        self.assertEqual(self.read(), self.DATA)

    def test_no_model_there(self):
        with self.assertRaisesRegex(voice.VoiceError, "could not be downloaded.*404"):
            self.get("gone")

    def test_steps(self):
        note = os.path.join(self.dir, "install.json")
        with mock.patch.multiple(voice, get_python=mock.DEFAULT, get_model=mock.DEFAULT, make_recorder=mock.DEFAULT) as did:
            voice.install(self.dir)
            self.assertEqual(voice.read_json(note), {"state": "done"})
            did["get_model"].side_effect = voice.VoiceError("no network")
            did["make_recorder"].reset_mock()
            voice.install(self.dir)
            self.assertEqual(voice.read_json(note), {"state": "failed", "why": "no network"})
            did["make_recorder"].assert_not_called()
            did["get_model"].side_effect = None
            with mock.patch.object(voice, "recorder_made", lambda folder: True):
                voice.install(self.dir)  # a repair: macOS must not have to ask again
            self.assertEqual(voice.read_json(note), {"state": "done"})
            did["make_recorder"].assert_not_called()

    def test_the_address_is_fixed(self):
        self.assertRegex(voice.MODEL_URL, r"^https://huggingface\.co/RobotsMali/.+/resolve/[0-9a-f]{40}/")


@unittest.skipUnless(sys.platform == "darwin", "macOS only")
class Recorder(unittest.TestCase):
    def test_it_asks_for_the_microphone_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(voice.recorder_made(d))
            voice.make_recorder(d, "fr")
            self.assertTrue(voice.recorder_made(d))
            with open(os.path.join(d, voice.RECORDER, "Contents", "Info.plist"), "rb") as f:
                info = plistlib.load(f)
            self.assertEqual({k: v for k, v in info.items() if k.endswith("UsageDescription")}, {"NSMicrophoneUsageDescription": voice.WHY["fr"]})
            with mock.patch.object(voice, "MADE", "newer"):
                self.assertFalse(voice.recorder_made(d))

    def test_the_tool(self):
        from bolokoni_mcp import macos
        tool = macos._tool_schema("listen")
        self.assertEqual(set(tool["inputSchema"]["properties"]), {"seconds", "expect", "install"})
        self.assertFalse(tool["annotations"]["readOnlyHint"])


class Screen(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.coord = Coordinator(folder=self.dir, pid=1, alive=lambda pid: True)
        self.coord.close = lambda: None

    def test_what_is_written(self):
        self.assertIsNone(overlay.read_voice(self.dir, "fr"))
        self.coord.voice("listening")
        self.assertEqual(overlay.read_voice(self.dir, "fr", " · Esc"), "Parlez, Bolokɔni vous écoute · Esc")
        self.coord.voice("heard", "a jɔ")
        self.assertEqual(overlay.read_voice(self.dir, "fr", " · Esc"), "Entendu : « a jɔ »")
        self.assertIn(i18n.to_nko("a jɔ"), overlay.read_voice(self.dir, "nqo"))
        self.assertIsNone(overlay.read_voice(self.dir, "fr", now=time.time() + 30))
        self.coord.voice(None)
        self.assertIsNone(overlay.read_voice(self.dir, "fr"))

    def test_every_language(self):
        for lang in ("en", "fr", "bm", "nqo"):
            for state in ("asking", "listening", "heard"):
                self.coord.voice(state, "a jɔ")
                self.assertTrue(overlay.read_voice(self.dir, lang))
            self.assertTrue(voice.WHY[lang])

    def test_esc_while_it_is_being_written(self):
        self.coord.running = True
        write_stop(self.dir, time.time() + 1)
        with self.assertRaises(Stopped):
            self.coord.voice("listening")
        self.assertFalse(self.coord.running)


@unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy is not installed")
class Model(unittest.TestCase):
    """A file from the Internet must not run anything."""

    def nemo(self, pkl, **data):
        archive, out = io.BytesIO(), io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("m/data.pkl", pkl)
            for key, value in data.items():
                z.writestr("m/data/" + key, value)
        with tarfile.open(fileobj=out, mode="w") as t:
            for name, body in (("./model_config.yaml", b"a: 1"), ("./x_tokenizer.vocab", "<unk>\t0\n▁a\t-1\n".encode()), ("./model_weights.ckpt", archive.getvalue())):
                info = tarfile.TarInfo(name)
                info.size = len(body)
                t.addfile(info, io.BytesIO(body))
        out.seek(0)
        return out

    def read(self, *a, **k):
        from bolokoni_mcp import ear
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "m.nemo")
            with open(path, "wb") as f:
                f.write(self.nemo(*a, **k).read())
            return ear.read_nemo(path)

    def test_code_is_refused(self):
        for evil in (b"cos\nsystem\n(S'touch /tmp/bolokoni-evil'\ntR.", b"cbuiltins\neval\n(S'1'\ntR.", b"ctorch\nload\n)R."):
            with self.assertRaisesRegex(pickle.UnpicklingError, "refused"):
                self.read(evil)

    def test_a_table_of_numbers(self):
        """{'w': 2 x 2 table, read in the storage "0" from its second number, column after column}"""
        pkl = (b"\x80\x02}q\x00X\x01\x00\x00\x00wctorch._utils\n_rebuild_tensor_v2\n((X\x07\x00\x00\x00storagectorch\nFloatStorage\nX\x01\x00\x00\x000"
               b"X\x03\x00\x00\x00cpuK\x05tQK\x01K\x02K\x02\x86K\x01K\x02\x86\x89ccollections\nOrderedDict\n)RtRs.")
        weights, config, pieces = self.read(pkl, **{"0": struct.pack("<5f", 9, 1, 2, 3, 4)})
        self.assertEqual(weights["w"].tolist(), [[1, 3], [2, 4]])
        self.assertEqual((config, pieces), ("a: 1", ["<unk>", "▁a"]))


if __name__ == "__main__":
    unittest.main()

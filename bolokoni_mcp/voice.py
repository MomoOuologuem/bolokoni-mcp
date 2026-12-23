"""Orders spoken in Bamanankan, understood on this Mac.

listen() records one sentence and gives it back as text, with the closest known order. The
sound never leaves the computer and is erased as soon as it has been understood.

Three things work together, and none is there until the user has asked for the voice:

- a small application, "Bolokɔni", made on this Mac by install(). macOS gives the microphone
  to applications, and refuses it to a Python started by an assistant: this one asks in its
  own name, once. It does nothing but record, when it finds a fresh request in its folder,
  and a sound says when the microphone opens and when it closes;
- ear.py, which turns the sound into text, with numpy in a Python environment of its own;
- the model of RobotsMali, "soloni", for Bamanankan (licence CC-BY 4.0).

They all live in the folder "voice" of Bolokoni. Deleting it removes the voice.
"""
from __future__ import annotations

import array
import base64
import hashlib
import json
import math
import os
import plistlib
import re
import secrets
import select
import shutil
import subprocess
import sys
import threading
import time
import unicodedata

from .agents import file_lock, pid_alive, replace
from .i18n import to_nko

MODEL = "soloni-114m-tdt-ctc-v3.nemo"
MODEL_URL = ("https://huggingface.co/RobotsMali/soloni-114m-tdt-ctc-v3/resolve/1fe9795ff73ce96e8eea13b85ab1d76f511e86e0/" + MODEL)
MODEL_SIZE = 455536640
MODEL_SHA256 = "5b2b9392ec740bf26b2fe930a4a256a9b369268706204a2ce6ef7a308f639b70"
NUMPY = "numpy>=1.26,<3"
ROOM = 1_000_000_000             # free space to have before installing

RATE = 16000
# an assistant often waits a minute for an answer, no more
PATIENCE, PATIENCE_MAX = 15.0, 30.0  # seconds to wait for the first word
LONGEST = 20.0                   # seconds of one sentence
ASKING = 40.0                    # seconds to wait for the answer of the user to macOS, about the microphone
ASKED = 600.0                    # the question itself stays on the screen this long
KEEP_EAR = 600.0                 # the model leaves the memory after this long without a word


class VoiceError(Exception):
    pass


# ---------------------------------------------------------------- orders ----
# What it means, then the ways to say it. Others are understood too: these only help to be sure.
ORDERS = (
    ("Open Chrome", "Chrome dayɛlɛ", "kɔrɔmu dayɛlɛ"),
    ("Close the window", "finɛtiri datugu"),
    ("Open my pictures", "ne ka jaw dayɛlɛ"),
    ("Write a letter", "lɛtɛrɛ dɔ sɛbɛn", "bataki dɔ sɛbɛn"),
    ("Read this text", "nin sɛbɛn in kalan"),
    ("Scroll down", "ɲɛ jigin"),
    ("Go back up", "yɛlɛ sanfɛ", "segin sanfɛ"),
    ("Copy this", "nin kopiye"),
    ("Save the work", "baara in mara"),
    ("Send the message", "bataki in ci", "cikan in ci"),
    ("Stop", "a jɔ"),
    ("Do it again", "segin a kan"),
    ("Wait a little", "dɔɔnin makɔnɔ"),
    ("Turn the sound up", "mankan bonya", "kumakan bonya"),
    ("Turn the sound down", "mankan dɔgɔya", "kumakan dɔgɔya"),
    ("Show me the screen", "ekaran jira n na"),
    ("What time is it?", "waati jumɛn don"),
    ("Erase this sentence", "kumasen in jɔsi"),
    ("Thank you, it is finished", "a banna, i ni ce"),
)
SURE, MAYBE = 0.2, 0.5           # share of the letters that differ
MARGIN = 0.08                    # two orders nearly as close: neither is chosen
ALIKE = {frozenset(p): 0.5 for p in ("eɛ", "oɔ", "nɲ", "nŋ", "ei", "ɛi", "ou", "ɔu", "gk", "bp", "dt", "sz", "cj", "rl")}


def letters(text):
    """Letters and digits only, in lower case, without accents. ɛ, ɔ, ɲ and ŋ are letters of their own."""
    text = unicodedata.normalize("NFD", text.lower())
    return re.sub(r"[\W_]", "", "".join(c for c in text if not unicodedata.combining(c)))


def words(text):
    """What was said. The model writes <tag> for a noise, at times only a part of it, and may put these signs around a word."""
    return " ".join(re.sub(r"<(?:tag?|ag|g|t)?(?!\w)|[<>]", " ", text).split())


def distance(a, b):
    """Share of the letters to change to go from one to the other. Sounds that are alike count for half."""
    a, b = letters(a), letters(b)
    if not a or not b:
        return 1.0
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            cost = 0 if x == y else ALIKE.get(frozenset((x, y)), 1)
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + cost)
    return row[-1] / max(len(a), len(b))


def closest(readings, orders):
    """(place of the closest order or None, True if there is no doubt). Each order is (meaning, ways to say it...)."""
    near = sorted((min(distance(r, way) for r in readings for way in ways), n) for n, (_, *ways) in enumerate(orders)) if readings else ()
    if not near or near[0][0] > MAYBE or len(near) > 1 and near[1][0] - near[0][0] < MARGIN:
        return None, False
    return near[0][1], near[0][0] <= SURE


def best_first(readings, orders):
    """The reading that looks most like an order comes first; as they are if none does."""
    if closest(readings, orders)[0] is None:
        return readings
    return sorted(readings, key=lambda r: min(distance(r, way) for _, *ways in orders for way in ways))


# -------------------------------------------------------------- sentence ----
class Sentence:
    """Finds one spoken sentence in a sound that is still being recorded.

    The noise of the room is what is heard most of the time: a voice is what stands out of it.
    Time is counted in the sound itself, not on the clock."""
    BLOCK = 2 * RATE // 25       # bytes in 40 ms
    ABOVE, LEAST = 8.0, -55.0    # decibels: over the noise, and at the very least
    QUIET = 1.1                  # seconds without a voice that end a sentence
    WORD = 0.2                   # a shorter sound is a knock or a click, not a word
    AROUND = 12, 15              # blocks kept before and after: the first and last sounds of a word may be soft

    def __init__(self, patience=PATIENCE):
        self.pcm, self.levels, self.patience = bytearray(), [], patience
        self.first = self.last = None    # first and last blocks with a voice
        self.after = 0                   # what comes before has been judged
        self.noise = False               # something was heard, without a word in it
        self.state = "waiting"

    def add(self, data):
        """Take more sound; the state becomes heard, or silence when nobody has spoken in time."""
        self.pcm += data
        while self.state in ("waiting", "speaking") and (len(self.levels) + 1) * self.BLOCK <= len(self.pcm):
            n = len(self.levels)
            x = array.array("h", bytes(self.pcm[n * self.BLOCK:(n + 1) * self.BLOCK]))
            if sys.byteorder == "big":
                x.byteswap()
            self.levels.append(10 * math.log10(sum(v * v for v in x) / len(x) / 32768 ** 2 + 1e-12))
            self._block(n)
        return self.state

    def _voices(self, n):
        """The blocks with a voice in the last three seconds. A loud block alone is a click."""
        near = range(max(0, n - 74), n + 1)
        noise = sorted(self.levels[k] for k in near)[len(near) * 15 // 100]
        loud = [self.levels[k] > max(self.LEAST, noise + self.ABOVE) for k in near]
        return [k for i, k in enumerate(near) if loud[i] and k >= self.after and (i and loud[i - 1] or i + 1 < len(near) and loud[i + 1])]

    def _block(self, n):
        second = RATE * 2 / self.BLOCK
        voices = self._voices(n)
        if voices:
            # earlier and earlier: the noise of the room is only known once somebody who spoke at once makes a pause
            self.first, self.last, self.state = min(voices[0], n if self.first is None else self.first), voices[-1], "speaking"
        if self.state == "speaking" and n - self.last > self.QUIET * second:
            if self.last - self.first + 1 < self.WORD * second:
                self.forget()
            else:
                self.state = "heard"
        if self.state == "speaking" and n - self.first > LONGEST * second:
            self.state = "heard"
        if self.state == "waiting" and n > self.patience * second:
            self.state = "silence"

    def forget(self):
        """What was heard was not a sentence: wait for the next one."""
        self.first, self.after, self.state = None, len(self.levels), "waiting"

    def sound(self):
        """The sentence alone, with a little of what surrounds it."""
        if self.first is None:
            return b""
        return bytes(self.pcm[max(0, self.first - self.AROUND[0]) * self.BLOCK:(self.last + 1 + self.AROUND[1]) * self.BLOCK])


# -------------------------------------------------------------- recorder ----
RECORDER = "Bolok\u0254ni.app"
ASK, SAID, SOUND = "ask.json", "recorder.json", "sound.wav"
# JavaScript for Automation, which macOS turns into an application. It records in its own folder, on a request
# a few seconds old, as long as this request and the program that made it are there: opened by hand, it does nothing.
SCRIPT = r"""
ObjC.import('AVFoundation');
ObjC.import('AppKit');
ObjC.bindFunction('kill', ['int', ['int', 'int']]);

function run() {
  const home = ObjC.unwrap($.NSBundle.mainBundle.bundlePath.stringByDeletingLastPathComponent) + '/';
  const request = () => {
    try {
      return JSON.parse(ObjC.unwrap($.NSString.stringWithContentsOfFileEncodingError(home + 'ask.json', 4, null)));
    } catch (e) { return {}; }
  };
  const ask = request();
  if (!(Math.abs(Date.now() / 1000 - ask.time) < 20)) return;
  const pid = Number($.NSProcessInfo.processInfo.processIdentifier);
  const say = (state, more) => $(JSON.stringify(Object.assign({id: ask.id, pid: pid, time: Date.now() / 1000, state: state}, more)))
    .writeToFileAtomicallyEncodingError(home + 'recorder.json', true, 4, null);
  const rest = s => $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(s));
  const alive = () => $.kill(ask.pid, 0) === 0;
  const wanted = () => request().id === ask.id && alive();
  const during = (seconds, more) => { for (const end = Date.now() + 1000 * seconds; Date.now() < end && more();) rest(0.05); };
  const erase = () => $.NSFileManager.defaultManager.removeItemAtPathError(home + 'sound.wav', null);
  const allowed = Number($.NSClassFromString('AVCaptureDevice').authorizationStatusForMediaType('soun'));
  const answered = () => {  // only a process born after the answer of the user sees it
    const here = Application.currentApplication();
    here.includeStandardAdditions = true;
    return here.doShellScript(`/usr/bin/osascript -l JavaScript -e 'ObjC.import("AVFoundation"); ` +
      `$.NSClassFromString("AVCaptureDevice").authorizationStatusForMediaType("soun")'`).trim() !== '0';
  };
  const ring = name => {
    const bell = $.NSSound.soundNamed(name);
    if (!bell.isNil()) bell.play;
    rest(0.35);
  };
  const recorder = () => {
    const form = $.NSMutableDictionary.alloc.init;
    form.setObjectForKey($.NSNumber.numberWithUnsignedInt(0x6c70636d), $.AVFormatIDKey);
    form.setObjectForKey($.NSNumber.numberWithDouble(16000), $.AVSampleRateKey);
    form.setObjectForKey($.NSNumber.numberWithInt(1), $.AVNumberOfChannelsKey);
    form.setObjectForKey($.NSNumber.numberWithInt(16), $.AVLinearPCMBitDepthKey);
    form.setObjectForKey($.NSNumber.numberWithBool(false), $.AVLinearPCMIsFloatKey);
    form.setObjectForKey($.NSNumber.numberWithBool(false), $.AVLinearPCMIsBigEndianKey);
    const problem = Ref();
    const r = $.AVAudioRecorder.alloc.initWithURLSettingsError($.NSURL.fileURLWithPath(home + 'sound.wav'), form, problem);
    if (r.isNil()) throw new Error(problem[0] ? ObjC.unwrap(problem[0].localizedDescription) : 'no recorder');
    return r;
  };
  try {
    if (allowed === 0) {  // recording is what makes macOS ask the user; its question leaves the screen with this application
      say('asking');
      const first = recorder();
      first.record;
      for (const end = Date.now() + 1000 * ask.asked; Date.now() < end && !answered();) rest(0.5);
      first.stop;
      erase();
      say('answered');
      return;
    }
    if (allowed !== 3) { say('denied'); return; }
    const r = recorder();
    if (!r.record) { say('failed', {why: 'the microphone does not start'}); return; }
    ring('Tink');  // once the microphone is open: the user may speak at once
    say('listening', {from: Number(r.currentTime)});
    during(Math.min(60, ask.seconds), wanted);
    r.stop;
    if (!alive()) erase();
    say('done');
    ring('Pop');
  } catch (e) { say('failed', {why: String(e.message || e)}); }
}
"""
MADE = hashlib.sha256(SCRIPT.encode()).hexdigest()[:12]  # when the recorder changes it is made again, and macOS asks again
WHY = {"en": "To hear your orders when the assistant listens. The sound stays on this Mac and is not kept.",
       "fr": "Pour entendre vos ordres quand l’assistant écoute. Le son reste sur ce Mac et n’est pas gardé.",
       "bm": "Walasa ka i ka cikanw lamɛn. I kumakan bɛ to nin ɔridinatɛri in kan, a tɛ mara."}
WHY["nqo"] = to_nko(WHY["bm"])


def recorder_made(folder):
    """Is the recorder there, and the one of this version?"""
    try:
        with open(os.path.join(folder, RECORDER, "Contents", "Info.plist"), "rb") as f:
            return plistlib.load(f).get("BolokoniMade") == MADE
    except Exception:  # absent or damaged
        return False


def make_recorder(folder, lang="en"):
    """The application that has the right to record. macOS knows it by its signature, new each time it is made."""
    app, new = os.path.join(folder, RECORDER), os.path.join(folder, "new.app")
    shutil.rmtree(new, ignore_errors=True)
    subprocess.run(["/usr/bin/osacompile", "-l", "JavaScript", "-o", new, "-"], input=SCRIPT, text=True, encoding="utf-8",
                   check=True, capture_output=True, timeout=60)
    path = os.path.join(new, "Contents", "Info.plist")
    with open(path, "rb") as f:
        info = plistlib.load(f)
    for key in [k for k in info if k.startswith("NS") and k.endswith("UsageDescription")]:
        del info[key]  # a script may ask for everything, this one only for the microphone
    info.update(CFBundleIdentifier="io.github.momoouologuem.bolokoni.voice", CFBundleName="Bolok\u0254ni", CFBundleDisplayName="Bolok\u0254ni",
                LSUIElement=True, NSMicrophoneUsageDescription=WHY[lang], BolokoniMade=MADE)
    with open(path, "wb") as f:
        plistlib.dump(info, f)
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", new], check=True, capture_output=True, timeout=60)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", new], check=True, capture_output=True, timeout=60)
    shutil.rmtree(app, ignore_errors=True)
    os.rename(new, app)


# --------------------------------------------------------------- install ----
def write_json(path, value):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)
    replace(tmp, path)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def size_of(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def python_of(folder):
    return os.path.join(folder, "python", "bin", "python")


def get_python(folder):
    """A Python environment of its own, with numpy. It is there only once it is complete."""
    python, check, new = python_of(folder), ["-I", "-c", "import numpy"], os.path.join(folder, "new")
    if os.path.exists(python) and subprocess.run([python, *check], capture_output=True, timeout=60).returncode == 0:
        return
    shutil.rmtree(new, ignore_errors=True)
    made = os.path.join(new, "bin", "python")
    for command in ([sys.executable, "-m", "venv", new],
                    [made, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-input", "--only-binary", ":all:", NUMPY],
                    [made, *check]):
        p = subprocess.run(command, capture_output=True, text=True, timeout=600)
        if p.returncode:
            raise VoiceError(f"numpy could not be installed: {(p.stderr or p.stdout).strip()[-300:]}")
    shutil.rmtree(os.path.join(folder, "python"), ignore_errors=True)
    os.rename(new, os.path.join(folder, "python"))


def fingerprint(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def get_model(folder, url=MODEL_URL, size=MODEL_SIZE, sha256=MODEL_SHA256):
    """The model, taken up where it was cut, and refused if it is not the very file that is expected."""
    path = os.path.join(folder, MODEL)
    if size_of(path) == size and fingerprint(path) == sha256:
        return
    part, why = path + ".part", ""
    for attempt in range(8):
        if attempt:
            time.sleep(min(30, 2 ** attempt))
        if size_of(part) < size:
            why = subprocess.run(["/usr/bin/curl", "--fail", "--silent", "--show-error", "--location", "--proto", "=" + url.split(":")[0],
                                  "--connect-timeout", "20", "--speed-limit", "500", "--speed-time", "60", "--continue-at", "-",
                                  "--output", part, url], capture_output=True, text=True).stderr
        if size_of(part) >= size:
            break
    else:
        raise VoiceError(f"the model could not be downloaded: {why.strip()[-200:] or 'the connection was cut'}. What has come is kept for next time")
    if fingerprint(part) != sha256:
        os.remove(part)
        raise VoiceError("the file received is not the expected model: it was erased")
    replace(part, path)


def install(folder, lang="en"):
    """Put the voice in place. Runs in a process of its own: a download is longer than an assistant waits."""
    note = os.path.join(folder, "install.json")
    try:
        with file_lock(os.path.join(folder, "install.lock"), 2):  # installing() may be looking
            try:
                for step, work in (("tools", lambda: get_python(folder)), ("model", lambda: get_model(folder)),
                                   ("recorder", lambda: recorder_made(folder) or make_recorder(folder, lang))):  # the right to record goes with it
                    write_json(note, {"state": "running", "step": step})
                    work()
                write_json(note, {"state": "done"})
            except (OSError, subprocess.SubprocessError, VoiceError) as e:
                said = getattr(e, "stderr", None)
                write_json(note, {"state": "failed", "why": (said if isinstance(said, str) and said else str(e)).strip()[-400:]})
    except TimeoutError:
        pass  # another one is at it


# ----------------------------------------------------------------- voice ----
QUESTION = ("macOS is asking the user, in a window on the screen, whether Bolok\u0254ni may use the microphone. Tell them to allow it, then listen "
            "again. It asks only once")


class Voice:
    """The listen tool. show(state, text) tells the screen what is going on: asking, listening, heard or None."""

    def __init__(self, folder, show=lambda state, text="": None, lang="en"):
        self.folder, self.show, self.lang = os.path.join(folder, "voice"), show, lang
        self.ear, self.timer, self.guard = None, None, threading.Lock()

    def _path(self, name):
        return os.path.join(self.folder, name)

    # ---- installing
    def missing(self):
        """Megabytes to download before the voice can be used."""
        model = self._path(MODEL)
        return ((0 if size_of(model) == MODEL_SIZE else (MODEL_SIZE - size_of(model + ".part")) // 10 ** 6 + 1)
                + (0 if os.path.exists(python_of(self.folder)) else 20))

    def installing(self):
        """What the installation is doing, in words, or None. A lock ends with its process, even if the computer is cut off."""
        if not os.path.isdir(self.folder):
            return None
        note = read_json(self._path("install.json"))
        try:
            with file_lock(self._path("install.lock"), 0):
                if time.time() - note.get("time", 0) > 10:  # it has had the time to begin
                    return None
        except TimeoutError:
            pass
        if note.get("step") == "model":
            return f"{max(size_of(self._path(MODEL)), size_of(self._path(MODEL + '.part'))) // 10 ** 6} of {MODEL_SIZE // 10 ** 6} MB"
        return "preparing"

    def start_install(self):
        if sys.platform != "darwin":
            raise VoiceError("the voice only works on macOS for now")
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        if self.missing() and shutil.disk_usage(self.folder).free < ROOM:
            raise VoiceError(f"there is not enough room on the disk: {ROOM / 1e9:g} GB must be free")
        write_json(self._path("install.json"), {"state": "running", "step": "tools", "time": time.time()})
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        code = "import sys; sys.path.insert(0, sys.argv[1]); from bolokoni_mcp.voice import install; install(sys.argv[2], sys.argv[3])"
        p = subprocess.Popen([sys.executable, "-I", "-c", code, root, self.folder, self.lang], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        threading.Thread(target=p.wait, daemon=True).start()

    # ---- understanding
    def _start_ear(self):
        if self.ear and self.ear.poll() is None:
            return
        self._stop_ear()
        code = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ear.py")
        with open(self._path("ear.log"), "wb") as log:
            self.ear = subprocess.Popen([python_of(self.folder), "-I", code, self._path(MODEL)], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=log)
        self.ear.fresh = True

    def _awake(self):
        """Wait until the model has been read."""
        if self.ear.fresh:
            self._line(60)
            self.ear.fresh = False

    def hears(self):
        """Is the part that understands the voice in working order?"""
        with self.guard:
            try:
                self._start_ear()
                self._awake()
                return True
            except (OSError, VoiceError):
                self._stop_ear()
                return False

    def _line(self, seconds):
        """One answer of the ear."""
        end, data = time.monotonic() + seconds, b""
        fd = self.ear.stdout.fileno()
        while not data.endswith(b"\n"):
            if not select.select([fd], [], [], max(0, end - time.monotonic()))[0]:
                raise VoiceError("the sound took too long to understand")
            more = os.read(fd, 65536)
            if not more:
                with open(self._path("ear.log"), encoding="utf-8", errors="replace") as f:
                    why = (f.read().strip().splitlines() or ["no reason given"])[-1][-200:]
                raise VoiceError(f"the part that understands the voice has stopped ({why}). Call listen with install=true to repair it")
            data += more
        return json.loads(data.decode("utf-8").splitlines()[-1])

    def understand(self, pcm):
        """The two readings of a sentence, one if they agree, or an empty list if there is no word in it."""
        with self.guard:
            try:
                self._start_ear()
                self._awake()
                self.ear.stdin.write(json.dumps({"pcm": base64.b64encode(pcm).decode()}).encode() + b"\n")
                self.ear.stdin.flush()
                said = self._line(60)
            except BaseException:  # cut short: its answer would be taken for that of the next sentence
                self._stop_ear()
                raise
        if "error" in said:
            raise VoiceError(f"the sound could not be understood: {said['error']}")
        return list(dict.fromkeys(s for s in (words(said["ctc"]), words(said["tdt"])) if len(letters(s)) > 1))  # one letter is a knock

    def _stop_ear(self):
        ear, self.ear = self.ear, None
        if ear:
            ear.kill()
            ear.wait()
            for pipe in (ear.stdin, ear.stdout):
                try:
                    pipe.close()
                except OSError:  # what it had not read yet
                    pass

    def close(self):
        with self.guard:
            self._stop_ear()

    def _rest(self):
        """Give the memory of the model back if nobody uses the voice for a while."""
        if self.timer:
            self.timer.cancel()
        self.timer = threading.Timer(KEEP_EAR, self.close)
        self.timer.daemon = True
        self.timer.start()

    # ---- recording
    def _sound(self):
        """What the file being recorded holds after its header, which macOS writes first."""
        try:
            with open(self._path(SOUND), "rb") as f:
                head = f.read(65536)
                at = head.find(b"data")
                if head[:4] != b"RIFF" or at < 0:
                    return b""
                f.seek(at + 8)
                return f.read()
        except OSError:
            return b""

    def _erase(self, *names):
        for name in names:
            try:
                os.remove(self._path(name))
            except OSError:
                pass

    def _asking(self):
        """Is the question of macOS about the microphone on the screen? It may come from a call before this one."""
        note = read_json(self._path(SAID))
        return note.get("state") == "asking" and time.time() - note["time"] < ASKED + 10 and pid_alive(note["pid"])

    def record(self, patience):
        """(the sentence, its readings) as soon as somebody has spoken, or when nobody has in time."""
        if not recorder_made(self.folder):
            make_recorder(self.folder, self.lang)
        end, taken = time.monotonic() + ASKING, None
        while not taken:
            if time.monotonic() > end + 5:
                raise VoiceError(QUESTION)
            if self._asking():
                self.show("asking")
                try:
                    while self._asking():
                        if time.monotonic() > end:
                            raise VoiceError(QUESTION)
                        time.sleep(0.2)
                finally:
                    self.show(None)
            taken = self._take(patience)
        if max(taken[0].levels, default=0) < -90:
            raise VoiceError("the microphone gives no sound at all. Tell the user to look at System Settings, Sound, Input: which microphone is "
                             "chosen, and its volume")
        return taken

    def _take(self, patience):
        """Open the microphone until a sentence has been heard. None if macOS has to ask the user first."""
        mine, sentence, said, taken, told = secrets.token_hex(8), Sentence(patience), [], 0, None
        self._erase(SAID, SOUND)
        write_json(self._path(ASK), {"id": mine, "pid": os.getpid(), "time": time.time(), "seconds": patience + LONGEST + 5, "asked": ASKED})
        try:
            opened = subprocess.run(["/usr/bin/open", "-g", "-n", self._path(RECORDER)], capture_output=True, text=True, timeout=30)
            if opened.returncode:
                raise VoiceError(f"the recorder could not be opened: {opened.stderr.strip()[-200:]}")
            end = time.monotonic() + 15
            while not said and sentence.state != "silence" and told != "done":
                note = read_json(self._path(SAID))
                state = note.get("state") if note.get("id") == mine else None
                if state != told:
                    told, end = state, time.monotonic() + patience + LONGEST + 10
                    if state == "listening":
                        self.show(state)
                        taken = int(note["from"] * RATE) * 2
                if state == "asking":
                    return None
                if state == "denied":
                    raise VoiceError("macOS has not given the microphone to Bolok\u0254ni. Tell the user to open System Settings, Privacy & "
                                     "Security, Microphone, and to turn on Bolok\u0254ni there. Then listen again")
                if state == "failed":
                    raise VoiceError(f"the microphone could not be used: {note.get('why')}")
                if state in ("listening", "done"):
                    pcm = self._sound()[taken:]
                    taken += len(pcm)
                    if sentence.add(pcm) == "heard":
                        said = self.understand(sentence.sound())
                        if not said:  # a cough, a door: the user has not spoken yet
                            sentence.forget()
                            sentence.noise = True
                if time.monotonic() > end:
                    raise VoiceError("the recorder does not answer. Try again")
                time.sleep(0.05)
        finally:  # also when the user presses Esc
            try:
                self._erase(ASK)  # this closes the microphone
                end = time.monotonic() + 2
                while told == "listening" and time.monotonic() < end and read_json(self._path(SAID)).get("state") == told:
                    time.sleep(0.02)
            finally:
                self._erase(SOUND)
                self.show(None)
        return sentence, said

    # ---- the tool
    def listen(self, args):
        patience = max(3.0, min(PATIENCE_MAX, float(args.get("seconds") or PATIENCE)))
        expect = [str(s).strip()[:200] for s in args.get("expect") or [] if letters(str(s))][:40]
        doing = self.installing()
        if doing:
            return f"The voice is being installed ({doing}). Tell the user, and call listen again later."
        size = self.missing()
        if args.get("install") is True and (size or not self.hears()):
            self.start_install()
            return (f"The installation of the voice has started: {size} MB to download. Tell the user, and call listen again later to know where "
                    "it is. Bolokoni can do everything else meanwhile.")
        if size:
            note = read_json(self._path("install.json"))
            failed = f" The last installation failed: {note.get('why')}." if note.get("state") == "failed" else ""
            return (f"The voice is not installed.{failed} It needs a download of {size} MB, once: a model of RobotsMali that understands Bamanankan "
                    "on this Mac, without sending the sound anywhere. Ask the user if they want it; only if they say yes, call listen with "
                    "install=true.")
        try:
            with file_lock(self._path("listen.lock"), 0):
                with self.guard:
                    self._start_ear()  # it gets ready while the user speaks
                sentence, said = self.record(patience)
                if not said:
                    return ("A sound was heard, but no word in it. Ask the user to say it again, closer to the microphone." if sentence.noise else
                            f"Nobody spoke in {patience:g} s.")
                wanted = [(s, s) for s in expect]
                said = best_first(best_first(said, ORDERS), wanted)
                self.show("heard", said[0])
        except TimeoutError:
            raise VoiceError("another agent is already listening") from None
        finally:
            self._rest()
        return self.report(said, wanted)

    @staticmethod
    def report(said, wanted=()):
        lines = [f"Heard in Bamanankan: {said[0]}"] + [f"Another reading of the same sound: {s}" for s in said[1:]]
        for what, orders in (("expected sentence", wanted), ("known order", ORDERS)):
            n, sure = closest(said, orders)
            if n is not None:
                meaning, way = orders[n][0], orders[n][1]
                lines.append(f"Closest {what}: {way}" + (f" ({meaning})" if meaning != way else "")
                             + ("" if sure else ". Not certain: another order may have been meant"))
                break
        lines.append("Letters and words may be wrong, and the microphone may have caught somebody else. Tell the user what you understood. "
                     "If you are not sure, ask again rather than guess. Before sending, paying, publishing or erasing anything, wait for a clear "
                     "yes in the chat.")
        return "\n".join(lines)


TOOL = ("Listen to one sentence that the user says in Bamanankan (Bambara), and get it as text. Use it when they ask you to listen or want to give "
        "their orders by voice. It is understood on this Mac: the sound is not sent or kept. To go on by voice, do what was asked, then listen "
        "again, until they say it is finished ('a banna') or nobody speaks twice in a row. It does not understand other languages yet. "
        "The first time it says what has to be installed.",
        {"seconds": {"type": "number", "description": f"How long to wait for the first word, default {PATIENCE:g}, at most {PATIENCE_MAX:g}"},
         "expect": {"type": "array", "items": {"type": "string"},
                    "description": "Answers you expect, in Bamanankan, such as [\"\u0254w\u0254\", \"ayi\"] for yes and no: tells which one "
                                   "is the closest"},
         "install": {"type": "boolean", "description": "Download and install the voice, or repair it; only once the user has agreed to it"}})

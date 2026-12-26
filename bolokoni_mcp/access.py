"""What macOS lets Bolokoni do, and in whose name it asks.

macOS gives Accessibility and Screen Recording to a program, never to a script: to the program that it holds
responsible for it. Some assistants are responsible for the servers they start. Others, such as Claude Desktop, make
each server responsible for itself: macOS then only sees "python3" or "node", and allowing one of these would allow
everything it ever runs.

So Bolokoni has a small application of its own, "Bolokɔni", made on this Mac the first time it is needed. When the
program above may not both act and see the screen, the server goes on inside this application: macOS asks for
Bolokɔni, and one yes is enough for every assistant. The application starts the command that it finds in its
environment, waits for its end, and does nothing else.
"""
from __future__ import annotations

import ctypes
import functools
import hashlib
import json
import os
import plistlib
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import c_bool, c_char_p, c_int, c_long, c_short, c_uint32, c_void_p

from .agents import OFF, file_lock, replace, state_dir

NAME = "Bolok\u0254ni"
# always here, whatever BOLOKONI_STATE_DIR says: the user allows one application, not one for each folder
FOLDER = os.path.expanduser("~/Library/Application Support/bolokoni")
ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bolokoni.icns")
INSIDE, HOST = "BOLOKONI_INSIDE", "BOLOKONI_HOST"  # the command for the application; the program responsible before it
KEPT = "BOLOKONI_KEPT"  # number of the open file in which a server leaves what it knows to the one that takes its place
SERVE = "import sys; sys.path.insert(0, sys.argv[1]); from bolokoni_mcp.__main__ import main; main()"
LOOK = """import ctypes
f = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
f.AXIsProcessTrusted.restype = f.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
print(int(f.AXIsProcessTrusted()), int(f.CGPreflightScreenCaptureAccess()))"""
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# JavaScript for Automation, which macOS turns into an application. Opened by hand, it does nothing.
SCRIPT = r"""
ObjC.import('Foundation');
ObjC.bindFunction('exit', ['void', ['int']]);

function run() {
  let end = 0;
  try {
    const env = $.NSMutableDictionary.dictionaryWithDictionary($.NSProcessInfo.processInfo.environment);
    const command = ObjC.unwrap(env.objectForKey('BOLOKONI_INSIDE'));
    if (!command) return;
    env.removeObjectForKey('BOLOKONI_INSIDE');
    const [program, ...args] = JSON.parse(command);
    const task = $.NSTask.alloc.init;
    task.launchPath = program;
    task.arguments = args;
    task.environment = env;
    task.launch;
    task.waitUntilExit;
    end = Number(task.terminationStatus) + (Number(task.terminationReason) === 2 ? 128 : 0);  // 2: ended by a signal
  } catch (e) { end = 70; }
  $.exit(end);
}
"""
ABOUT = {"CFBundleIdentifier": "io.github.momoouologuem.bolokoni", "CFBundleName": NAME, "CFBundleDisplayName": NAME,
         "LSBackgroundOnly": True, "LSAppNapIsDisabled": True}


# ------------------------------------------------------------- permissions ----
def _framework(name):
    return ctypes.CDLL(f"/System/Library/Frameworks/{name}.framework/{name}")


def _yes(name):
    f = getattr(_framework("ApplicationServices"), name)
    f.restype, f.argtypes = c_bool, []
    return bool(f())


def may_act():
    """Accessibility: click, type, read the interface. Asking macOS puts the program in its list, switched off."""
    return _yes("AXIsProcessTrusted")


def may_see():
    """Screen Recording. Without it, the image of the screen holds no window, and macOS says nothing."""
    return _yes("CGPreflightScreenCaptureAccess")


@functools.lru_cache(maxsize=None)
def ask():
    """Let macOS ask the user, in its own windows, for what is missing. Once: it is for them to answer."""
    ax, cf = _framework("ApplicationServices"), _framework("CoreFoundation")
    if not may_act():
        cf.CFDictionaryCreate.restype = c_void_p
        cf.CFDictionaryCreate.argtypes = [c_void_p, c_void_p, c_void_p, c_long, c_void_p, c_void_p]
        key, yes = c_void_p.in_dll(ax, "kAXTrustedCheckOptionPrompt"), c_void_p.in_dll(cf, "kCFBooleanTrue")
        same = [ctypes.addressof(ctypes.c_char.in_dll(cf, f"kCFTypeDictionary{k}CallBacks")) for k in ("Key", "Value")]
        ax.AXIsProcessTrustedWithOptions.restype, ax.AXIsProcessTrustedWithOptions.argtypes = c_bool, [c_void_p]
        ax.AXIsProcessTrustedWithOptions(cf.CFDictionaryCreate(None, ctypes.byref(key), ctypes.byref(yes), 1, *same))
    if not may_see():
        _yes("CGRequestScreenCaptureAccess")


def responsible(pid=None):
    """The process that macOS holds responsible for this one, or 0 if it does not say."""
    try:
        f = ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid
    except AttributeError:
        return 0
    f.restype, f.argtypes = c_int, [c_int]
    return max(0, f(os.getpid() if pid is None else pid))


def path_of(pid):
    f, path = ctypes.CDLL(None).proc_pidpath, ctypes.create_string_buffer(4096)
    f.restype, f.argtypes = c_int, [c_int, c_char_p, c_uint32]
    return os.fsdecode(path.value) if f(pid, path, 4096) > 0 else ""


def parent_of(pid):
    f, info = ctypes.CDLL(None).proc_pidinfo, (c_uint32 * 34)()  # struct proc_bsdinfo
    f.restype, f.argtypes = c_int, [c_int, c_int, ctypes.c_uint64, c_void_p, c_int]
    return info[4] if f(pid, 3, 0, info, ctypes.sizeof(info)) == ctypes.sizeof(info) else 0


def program():
    """(name, path) of what macOS allows or refuses: an application, or a file."""
    path = path_of(responsible() or os.getpid()) or sys.executable
    app = path[:path.rfind(".app/") + 4] if ".app/" in path else path
    return os.path.basename(app[:-4] if app.endswith(".app") else app), app


@functools.lru_cache(maxsize=None)
def above():
    """Every program that started this one, and those responsible for it: the assistant is one of them."""
    line, pid = [], parent_of(os.getpid())
    while pid > 1 and pid not in line:
        line.append(pid)
        pid = parent_of(pid)
    return frozenset({*line, responsible(), int(os.environ.get(HOST) or 0)} - {0, os.getpid()})


# ------------------------------------------------------------- application ----
def make_app(path, script, about):
    """Make an application out of a script, with the tools of macOS. It is there only once it is complete."""
    new = os.path.join(os.path.dirname(path), "new.app")
    quietly = lambda *command, **k: subprocess.run(command, check=True, capture_output=True, timeout=60, cwd="/", **k)
    shutil.rmtree(new, ignore_errors=True)
    quietly("/usr/bin/osacompile", "-l", "JavaScript", "-o", new, "-", input=script, text=True, encoding="utf-8")
    inside = os.path.join(new, "Contents")
    shutil.copyfile(ICON, os.path.join(inside, "Resources", "applet.icns"))
    with open(os.path.join(inside, "Info.plist"), "rb") as f:
        info = plistlib.load(f)
    for key in [k for k in info if k.startswith("NS") and k.endswith("UsageDescription")]:
        del info[key]  # a script may ask for everything: this one only for what about says
    info.update(about)
    with open(os.path.join(inside, "Info.plist"), "wb") as f:
        plistlib.dump(info, f)
    # macOS remembers an allowed application by this rule. Without it, it would be this very copy: made again, it would have to be allowed again
    quietly("/usr/bin/codesign", "--force", "--sign", "-", "--requirements", f'=designated => identifier "{about["CFBundleIdentifier"]}"', new)
    quietly("/usr/bin/codesign", "--verify", "--strict", new)
    shutil.rmtree(path, ignore_errors=True)
    os.rename(new, path)


def applet(app):
    return os.path.join(app, "Contents", "MacOS", "applet")


def works(app):
    """Does it start a command here, hand over what comes in and out, and end as the command does?"""
    command = [sys.executable, "-I", "-c", "import sys; print(input()[::-1]); sys.exit(7)"]
    try:
        p = subprocess.run([applet(app)], input="abc\n", capture_output=True, text=True, timeout=45, cwd="/",
                           env={**os.environ, INSIDE: json.dumps(command)})
    except (OSError, subprocess.SubprocessError):
        return False
    return (p.returncode, p.stdout) == (7, "cba\n")


def made():
    """What the application is made of. When it changes, the application is made again."""
    h = hashlib.sha256(json.dumps([SCRIPT, ABOUT]).encode())
    with open(ICON, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def seal(app):
    """A number that changes with anything in the application, and with macOS."""
    h = hashlib.sha256(f"{made()} {os.uname().release}".encode())
    for here, folders, files in os.walk(app):
        folders.sort()
        for name in sorted(files):
            h.update(os.path.relpath(os.path.join(here, name), app).encode() + b"\0")
            with open(os.path.join(here, name), "rb") as f:
                h.update(f.read())
    return h.hexdigest()


def ready(folder=None):
    """The application, made if need be, and tried once on this macOS: the server could not come back from one that fails."""
    folder = folder or FOLDER
    app, note = os.path.join(folder, NAME + ".app"), os.path.join(folder, "app.txt")

    def known():
        """Has this very application been tried here? One that failed is left alone for a day: each trial takes time."""
        try:
            with open(note, encoding="utf-8") as f:
                number, said = f.read().split()
        except (OSError, ValueError):
            return False
        if number != seal(app) or said != "works" and time.time() - os.path.getmtime(note) > 86400:
            return False
        if said != "works":
            raise OSError(f"{app} does not work")
        return True

    if known():
        return app
    os.makedirs(folder, mode=0o700, exist_ok=True)
    with file_lock(os.path.join(folder, "app.lock"), 60):
        if not known():  # another server may just have made it
            about = {**ABOUT, "BolokoniMade": made()}
            try:
                with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
                    fine = plistlib.load(f).get("BolokoniMade") == about["BolokoniMade"]
            except Exception:  # absent or damaged
                fine = False
            fine = fine and subprocess.run(["/usr/bin/codesign", "--verify", "--strict", app], capture_output=True, timeout=60).returncode == 0
            if not fine:
                make_app(app, SCRIPT, about)
            with open(note + ".tmp", "w", encoding="utf-8") as f:
                f.write(f"{seal(app)} {'works' if works(app) else 'fails'}")
            replace(note + ".tmp", note)
            known()
    return app


# --------------------------------------------------------------- moving in ----
def become(path, args, env):
    """Replace this process, which keeps its number and its pipes, by a program responsible for itself. Only comes back with an error."""
    c, attr = ctypes.CDLL(None), c_void_p()
    c.posix_spawnattr_setflags.argtypes = [c_void_p, c_short]
    c.responsibility_spawnattrs_setdisclaim.argtypes = [c_void_p, c_int]
    c.posix_spawn.argtypes = [c_void_p, c_char_p, c_void_p, c_void_p, c_void_p, c_void_p]
    for failed in (c.posix_spawnattr_init(ctypes.byref(attr)), c.posix_spawnattr_setflags(ctypes.byref(attr), 0x40),  # POSIX_SPAWN_SETEXEC
                   c.responsibility_spawnattrs_setdisclaim(ctypes.byref(attr), 1)):
        if failed:
            raise OSError(failed, os.strerror(failed))
    argv = (c_char_p * (len(args) + 1))(*map(os.fsencode, args), None)
    envp = (c_char_p * (len(env) + 1))(*(os.fsencode(f"{k}={v}") for k, v in env.items()), None)
    failed = c.posix_spawn(None, os.fsencode(path), None, ctypes.byref(attr), argv, envp)
    raise OSError(failed, os.strerror(failed))


def leave_with(pid):
    """End when the application does: an assistant that stops its server only knows the application."""
    def watch():
        try:
            select.kqueue().control([select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD, select.KQ_NOTE_EXIT)], 1)
        except ProcessLookupError:  # already
            pass
        os.kill(os.getpid(), signal.SIGTERM)

    if pid > 1:
        threading.Thread(target=watch, daemon=True).start()
    else:
        os.kill(os.getpid(), signal.SIGTERM)


def move_in():
    """Go on inside the application, unless the program that started this one may already do everything."""
    if HOST in os.environ:  # already inside
        return leave_with(os.getppid())
    if KEPT in os.environ or os.environ.get("BOLOKONI_APP", "on").lower() in OFF or may_see() and may_act():
        return None
    try:
        path = applet(ready())
        if "BOLOKONI_STATE_DIR" in os.environ:
            os.environ["BOLOKONI_STATE_DIR"] = os.path.abspath(state_dir())
        os.chdir("/")  # from a folder in Documents, macOS would ask the user for Documents as well, and wait for the answer
        become(path, [path], {**os.environ, INSIDE: json.dumps([sys.executable, "-I", "-c", SERVE, ROOT]), HOST: str(responsible())})
    except Exception as e:  # work all the same, with what the program above may do
        said = getattr(e, "stderr", None)
        print(f"bolokoni: the application {NAME} cannot be used ({(said or str(e)).strip()[-300:]}). macOS will ask for {program()[0]} instead.",
              file=sys.stderr, flush=True)
    return None


# ------------------------------------------------------- once the user has said yes ----
_denied, _until = None, 0.0  # what macOS allowed when something was missing: (act, see); until when to look for a change


def state():
    """(may act, may see). While the user may be turning on what is missing, the next requests look at it again."""
    global _denied, _until
    now = may_act(), may_see()
    if not all(now):
        _denied, _until = now, time.monotonic() + 600
    return now


def allowed_since():
    """Has the user allowed something since then? A process that was refused may never notice: a new one tells."""
    if time.monotonic() > _until:
        return False
    try:
        now = subprocess.run([sys.executable, "-I", "-S", "-c", LOOK], capture_output=True, text=True, timeout=30).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return False
    return any(new == "1" and not old for new, old in zip(now, _denied))


def start_afresh(known):
    """Have a new process take the place of this one, with its number and its pipes. known: what it has to go on with."""
    kept = tempfile.TemporaryFile()  # without a name: nobody else can read it
    kept.write(json.dumps(known).encode())
    kept.seek(0)
    os.set_inheritable(kept.fileno(), True)
    os.execve(sys.executable, [sys.executable, "-I", "-c", SERVE, ROOT], {**os.environ, KEPT: str(kept.fileno())})


def left():
    """What the server whose place this one takes has left, or None."""
    number = os.environ.pop(KEPT, None)
    if not number:
        return None
    with os.fdopen(int(number), "rb") as f:
        return json.load(f)


# -------------------------------------------------------------------- words ----
def refused():
    """Have macOS ask the user for all that is missing, and say to the assistant what to tell them."""
    late = _denied and time.monotonic() > _until  # nobody looked before this request
    ask()
    now, (name, path) = state(), program()
    if all(now) or late and allowed_since():
        return f"macOS has allowed {name} in the meantime. Try again."
    lists = [what for what, yes in zip(("Accessibility", "Screen Recording (its name is Screen & System Audio Recording since macOS 15)"), now) if not yes]
    return (f"macOS has not allowed {name} yet, and may be asking the user in a window on the screen. Tell them to open System Settings, "
            f"Privacy & Security, and to turn on {name} in: {', and in: '.join(lists)}. "
            + ("If macOS wants to quit and reopen it, they choose Later. " if name == NAME else f"If it is not there, they add it with the + button: {path}. ")
            + "Then try again. If it was already on, they restart the assistant. Only the user can do this: never touch these settings yourself.")

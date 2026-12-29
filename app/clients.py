"""The assistants of this computer: which are here, and is Bolokoni in their settings?

Each keeps its servers in a file of its own. Bolokoni only touches its own entry, leaves alone a file that it cannot
read, and keeps a copy of the file as it was just before (.before-bolokoni).
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from bolokoni_mcp.agents import replace  # noqa: E402

NAME = "bolokoni"


class Unreadable(Exception):
    """The settings hold something that would be lost, or that nobody should guess."""


# ---------------------------------------------------------------- command ----
def command(root=ROOT):
    """[program, argument...] with which an assistant starts the server that came with this application."""
    contents = os.path.dirname(root)
    if sys.platform == "darwin" and os.path.basename(contents) == "Contents":
        return [os.path.join(contents, "MacOS", "bolokoni-mcp")]
    if sys.platform == "win32" and os.path.exists(os.path.join(root, "python", "python.exe")):
        return [os.path.join(root, "python", "python.exe"), "-I", os.path.join(root, "bolokoni.py")]
    if root == "/usr/lib/bolokoni":
        return ["/usr/bin/bolokoni-mcp"]
    return [sys.executable, "-I", os.path.join(root, "bolokoni.py")]


def passing(root=ROOT):
    """Is the application in a place that will not last? Its disk image, a temporary folder (macOS runs a downloaded one there), Downloads."""
    return sys.platform == "darwin" and root.startswith(("/Volumes/", "/private/", "/tmp/", "/var/", os.path.expanduser("~/Downloads/")))


# --------------------------------------------------------------- settings ----
class Json:
    """Settings in JSON, with the servers under one key."""

    def __init__(self, key="mcpServers", extra=None):
        self.key, self.extra = key, extra or {}

    def _load(self, text):
        try:
            all_ = json.loads(text) if text.strip() else {}
        except ValueError as e:
            raise Unreadable(str(e)) from None
        if not isinstance(all_, dict) or not isinstance(all_.get(self.key, {}), dict):
            raise Unreadable(self.key)
        return all_

    def get(self, text):
        entry = self._load(text).get(self.key, {}).get(NAME)
        if entry is None:
            return None
        return [entry.get("command"), *(entry.get("args") or [])] if isinstance(entry, dict) else []

    def put(self, text, line):
        all_ = self._load(text)
        servers = all_.setdefault(self.key, {})
        old = servers.get(NAME)
        # what the user has set, such as env, stays
        servers[NAME] = {**(old if isinstance(old, dict) else {}), **self.extra, "command": line[0], "args": line[1:]}
        return self._dump(all_)

    def drop(self, text):
        all_ = self._load(text)
        all_.get(self.key, {}).pop(NAME, None)
        return self._dump(all_)

    @staticmethod
    def _dump(all_):
        return json.dumps(all_, indent=2, ensure_ascii=False) + "\n"


class OpenCodeJson(Json):
    """opencode has the program and its arguments in one list. Since its version 2 the servers may be one level lower, under
    "servers". It still reads the first way, the only one that version 1 knows: that is what a new entry gets, unless the
    file already uses the other."""

    def __init__(self):
        super().__init__("mcp")

    def _places(self, all_):
        """The tables that may hold the entry, the one for a new entry first."""
        mcp = all_.get("mcp", {})
        low = mcp.get("servers")
        if low is None or isinstance(low, dict) and isinstance(low.get("type"), str):  # none, or a server with that name
            return [mcp]
        if not isinstance(low, dict):
            raise Unreadable("mcp.servers")
        return [low, mcp]

    def get(self, text):
        for place in self._places(self._load(text)):
            if NAME in place:
                entry = place[NAME]
                on = isinstance(entry, dict) and entry.get("enabled") is not False and not entry.get("disabled")
                return entry.get("command") if on else []
        return None

    def put(self, text, line):
        all_ = self._load(text)
        all_.setdefault("mcp", {})
        places = self._places(all_)
        place = next((p for p in places if NAME in p), places[0])
        old = place.get(NAME)
        kept = {k: v for k, v in (old if isinstance(old, dict) else {}).items() if k not in ("enabled", "disabled")}
        place[NAME] = {**kept, "type": "local", "command": list(line)}
        return self._dump(all_)

    def drop(self, text):
        all_ = self._load(text)
        for place in self._places(all_):
            place.pop(NAME, None)
        return self._dump(all_)


class Toml:
    """The settings of Codex. Python writes no TOML: only the lines of Bolokoni change, the others stay as they are."""
    HEAD = re.compile(r"""^\s*\[\s*mcp_servers\s*\.\s*["']?bolokoni["']?\s*(\.[^\]]+)?\]\s*(#.*)?$""")
    ANY = re.compile(r"^\s*\[")

    def _split(self, text):
        """(other lines, lines of the entry itself, lines of its sub-tables such as env)"""
        others, own, under, where = [], [], [], None
        where = others
        depth = 0
        for line in text.splitlines():
            if depth == 0 and self.ANY.match(line):
                m = self.HEAD.match(line)
                where = others if not m else under if m.group(1) else own
                where.append(line)
                continue
            where.append(line)
            bare = re.sub(r'"(\\.|[^"\\])*"|\'[^\']*\'', "", line).split("#")[0]
            depth = max(0, depth + bare.count("[") - bare.count("]"))
        return others, own, under

    @staticmethod
    def _parse(text):
        try:
            import tomllib
        except ImportError:  # before Python 3.11
            return None
        try:
            return tomllib.loads(text)
        except tomllib.TOMLDecodeError as e:
            raise Unreadable(str(e)) from None

    @staticmethod
    def _entry(lines):
        """{key: lines} of a table, a list over several lines being one."""
        out, key, depth = {}, None, 0
        for line in lines[1:]:
            m = re.match(r"\s*([\w-]+)\s*=", line)
            if depth == 0:
                key = m.group(1) if m else None
            out.setdefault(key, []).append(line)
            bare = re.sub(r'"(\\.|[^"\\])*"|\'[^\']*\'', "", line).split("#")[0]
            depth = max(0, depth + bare.count("[") - bare.count("]"))
        return out

    def get(self, text):
        all_, own = self._parse(text), self._split(text)[1]
        if all_ is not None:
            entry = all_.get("mcp_servers", {}).get(NAME)
            if entry is not None and not own:
                raise Unreadable("mcp_servers.bolokoni")  # written in a way that _split does not know
            return None if entry is None else [entry.get("command"), *entry.get("args", [])]
        if not own:
            return None
        entry = self._entry(own)
        try:
            read = lambda k, none: json.loads("".join(entry[k]).split("=", 1)[1]) if k in entry else none
            return [read("command", None), *read("args", [])]
        except ValueError:
            return []

    def put(self, text, line):
        self.get(text)
        others, own, under = self._split(text)
        kept = [x for k, v in self._entry(own).items() if k not in ("command", "args") for x in v if x.strip()]
        quoted = [json.dumps(x, ensure_ascii=False) for x in line]  # a JSON string is a TOML string too
        new = ["[mcp_servers.bolokoni]", f"command = {quoted[0]}", f"args = [{', '.join(quoted[1:])}]", *kept]
        return self._join(others, new + ([""] + under if under else []))

    def drop(self, text):
        self.get(text)
        return self._join(self._split(text)[0], [])

    def _join(self, others, ours):
        text = "\n".join(others).rstrip("\n")
        text = "\n\n".join(filter(None, [text, "\n".join(ours)])) + "\n"
        self._parse(text)  # never write what the assistant could not read
        return text


# ------------------------------------------------------------- assistants ----
class Client:
    def __init__(self, name, path, kind, sign=None):
        self.name, self.path, self.kind = name, path, kind
        self.sign = sign or os.path.dirname(path)  # its folder tells that the assistant has been used here

    def here(self):
        return os.path.exists(self.sign) or os.path.exists(self.path)

    def _read(self):
        try:
            with open(self.path, encoding="utf-8-sig") as f:
                return f.read()
        except FileNotFoundError:
            return ""
        except (OSError, UnicodeDecodeError) as e:
            raise Unreadable(str(e)) from None

    def state(self, line=None):
        """"yes", "no", "other" (it starts another copy of Bolokoni) or "unreadable"."""
        try:
            now = self.kind.get(self._read())
        except Unreadable:
            return "unreadable"
        return "no" if now is None else "yes" if now == (line or command()) else "other"

    def _write(self, text):
        path = os.path.realpath(self.path)  # a link to the real file stays a link
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".bolokoni-")  # only for this user
        try:
            with open(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            if os.path.exists(path):
                shutil.copy2(path, path + ".before-bolokoni")
                shutil.copymode(path, tmp)
            replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def connect(self, line=None):
        self._write(self.kind.put(self._read(), line or command()))

    def disconnect(self):
        self._write(self.kind.drop(self._read()))


class OpenCode(Client):
    """It reads opencode.json and opencode.jsonc together, and the second may have comments, which Bolokoni would lose."""
    COMMENT = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.S)

    def __init__(self, folder):
        self.files = [os.path.join(folder, f) for f in ("opencode.json", "opencode.jsonc")]
        super().__init__("opencode", self.files[0], OpenCodeJson(), folder)

    def _choose(self):
        """The file that already names Bolokoni, or else the first that can be changed without loss."""
        fit = []
        for self.path in self.files:
            try:
                text = self._read()
                if re.search(r'"bolokoni"\s*:', self.COMMENT.sub(lambda m: m.group(1) or " ", text)):
                    return
                self.kind.get(text)
                fit.append(self.path)
            except Unreadable:
                pass
        self.path = (fit or self.files)[0]

    def state(self, line=None):
        self._choose()
        return super().state(line)

    def connect(self, line=None):
        self._choose()
        super().connect(line)

    def disconnect(self):
        for _ in self.files:  # it may be in both
            self._choose()
            super().disconnect()
            if self.state() == "no":
                break


def clients(home=None):
    """Every assistant that Bolokoni knows how to connect."""
    home = home or os.path.expanduser("~")
    at = lambda *p: os.path.join(home, *p)
    if sys.platform == "darwin":
        settings = at("Library", "Application Support")
    elif sys.platform == "win32":
        settings = at("AppData", "Roaming")
    else:
        settings = at(".config")
    desktop = os.path.join(settings, "Claude")
    if sys.platform == "win32":  # from the Microsoft Store format, Windows gives Claude a folder of its own
        desktop = next(iter(glob.glob(at("AppData", "Local", "Packages", "Claude_*", "LocalCache", "Roaming", "Claude"))), desktop)
    return [
        Client("Claude Desktop", os.path.join(desktop, "claude_desktop_config.json"), Json()),
        Client("Claude Code", at(".claude.json"), Json(extra={"type": "stdio"}), at(".claude")),
        Client("Codex", at(".codex", "config.toml"), Toml()),
        Client("Cursor", at(".cursor", "mcp.json"), Json()),
        Client("VS Code", os.path.join(settings, "Code", "User", "mcp.json"), Json("servers", {"type": "stdio"})),
        Client("Gemini CLI", at(".gemini", "settings.json"), Json()),
        OpenCode(at(".config", "opencode")),  # the same folder on every system
        Client("Windsurf", at(".codeium", "windsurf", "mcp_config.json"), Json()),
    ]


def forget(line=None, home=None):
    """Take this copy of Bolokoni out of every assistant, before it is removed. Other copies stay."""
    for c in clients(home):
        try:
            if c.here() and c.state(line) == "yes":
                c.disconnect()
        except (OSError, Unreadable) as e:
            print(f"bolokoni: {c.name}: {e}", file=sys.stderr)


# ------------------------------------------------------------------ trial ----
def ask_server(tool="status", line=None, timeout=60):
    """Start the server as an assistant does, and ask it one thing. Returns its answer, a dict. OSError says what went wrong."""
    env = {**os.environ, "BOLOKONI_BORDER": "off"}
    asked = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                  "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "bolokoni-app", "version": "1"}}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": {}}}]
    with tempfile.TemporaryFile() as said:
        p = subprocess.Popen(line or command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=said, env=env, cwd=os.path.expanduser("~"),
                             creationflags=0x08000000 if sys.platform == "win32" else 0)  # CREATE_NO_WINDOW
        late = threading.Timer(timeout, p.kill)
        late.start()
        answer = None
        try:
            p.stdin.write("".join(json.dumps(m) + "\n" for m in asked).encode())
            p.stdin.flush()
            for row in p.stdout:
                try:
                    m = json.loads(row)
                except ValueError:
                    continue
                if m.get("id") == 2:
                    answer = m
                    break
            p.stdin.close()
            p.wait(10)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            late.cancel()
            if p.poll() is None:
                p.kill()
            p.wait()
            p.stdout.close()
        said.seek(0)
        error = said.read().decode("utf-8", "replace").strip()
    if answer is None:
        raise OSError(error[-600:] or "no answer")
    result = answer.get("result") or {}
    text = "".join(c.get("text", "") for c in result.get("content", []))
    if "error" in answer or result.get("isError"):
        raise OSError(text or str(answer.get("error")))
    start = text.find("{")
    try:
        return json.JSONDecoder().raw_decode(text[start:])[0]
    except ValueError:
        raise OSError(text[:300]) from None

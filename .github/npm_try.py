"""Uses the package downloaded from npm as an assistant would: npm_try.py start | npm_try.py desktop APPLICATION"""
import json, os, subprocess, sys, tempfile, time
WINDOWS = sys.platform == "win32"
sys.stdout.reconfigure(encoding="utf-8")
PHRASE = "Le Mali sera au Top de sa technologie. Bolok\u0254ni b\u025b baara k\u025b"
command = (["cmd", "/c"] if WINDOWS else []) + ["npx", "-y", "bolokoni-mcp"]
empty = tempfile.mkdtemp()
env = {**os.environ, "npm_config_cache": tempfile.mkdtemp()}
bad = []


def check(what, ok, more=""):
    print("ok  " if ok else "FAIL", what, f"[{str(more)[:260]}]", flush=True)
    if not ok:
        bad.append(what)


t = time.monotonic()
p = subprocess.Popen(command, cwd=empty, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
n = 0


def ask(method, **params):
    global n
    n += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n")
    p.stdin.flush()
    line = p.stdout.readline()
    if not line:
        sys.exit(f"FAIL the server ended, code {p.wait(20)}")
    return json.loads(line)


def tool(name, /, **arguments):
    r = ask("tools/call", **{"name": name, "arguments": arguments})
    parts = r.get("result", {}).get("content", [])
    if any(c["type"] == "image" for c in parts):
        return "image of %d characters " % len(next(c["data"] for c in parts if c["type"] == "image")) + " ".join(c.get("text", "") for c in parts)
    return " ".join(c.get("text", "") for c in parts) or str(r)


info = ask("initialize")["result"]["serverInfo"]
check("starts from npm", info == {"name": "bolokoni", "version": "0.3.0"}, f"{info}, {time.monotonic() - t:.1f} s")
tools = [x["name"] for x in ask("tools/list")["result"]["tools"]]
check("gives its tools", len(tools) > 25, len(tools))
if sys.argv[1] == "desktop":
    print(tool("status"), flush=True)
    said = tool("screenshot")
    check("sees the screen", said.startswith("image of"), said)
    print(tool("open_application", name=sys.argv[2]), flush=True)
    time.sleep(3)
    print(tool("screenshot")[:200], flush=True)
    print(tool("find_elements")[:400], flush=True)
    said = tool("type_text", text=PHRASE)
    tool("key", keys="ctrl+a")
    tool("key", keys="ctrl+c")
    time.sleep(1)
    got = tool("clipboard_read")
    check("types exactly", PHRASE in got, f"{said} -> {got}")
p.stdin.close()
check("ends by itself", p.wait(20) == 0, p.returncode)
sys.exit(bool(bad))

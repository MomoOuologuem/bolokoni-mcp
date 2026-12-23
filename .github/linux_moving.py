"""Clicks buttons that move while the pointer is on its way: linux_moving.py NAME SERVER..."""
import base64, json, os, subprocess, sys, tempfile, time
here = os.path.dirname(os.path.abspath(__file__))
for gtk in ("3", "4"):
    log = f"/tmp/cible{gtk}.log"
    open(log, "w").close()
    lines = lambda: open(log, encoding="utf-8").read().splitlines()
    p = subprocess.Popen(sys.argv[2:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", env={**os.environ, "BOLOKONI_STATE_DIR": tempfile.mkdtemp()})

    def ask(method, **params):
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}) + "\n")
        p.stdin.flush()
        return json.loads(p.stdout.readline())

    def tool(tool_name, **arguments):
        r = ask("tools/call", **{"name": tool_name, "arguments": arguments})
        return " ".join(c.get("text", "") for c in r.get("result", {}).get("content", [])) or str(r)[:200]
    ask("initialize")
    tool("screenshot")
    print("move", tool("open_application", name=f"Cible {gtk}")[:200], flush=True)
    time.sleep(2)
    if "No application window" in tool("find_elements"):  # GNOME starts on its overview
        tool("key", keys="esc")
        time.sleep(1.5)
    print("move", tool("find_elements")[:400].replace("\n", "; "), flush=True)
    print("move windows:", tool("list_windows")[:300].replace("\n", "; "), flush=True)
    r = ask("tools/call", **{"name": "screenshot", "arguments": {}})
    for c in r.get("result", {}).get("content", []):
        if c["type"] == "image":
            open(f"/tmp/vue-{sys.argv[1]}-{gtk}.jpg", "wb").write(base64.b64decode(c["data"]))
    print("move said:", open(f"/tmp/cible{gtk}.err").read()[-900:].replace("\n", "; ") if os.path.exists(f"/tmp/cible{gtk}.err") else "no .err: never started", flush=True)
    good, times = 0, []
    for name in ("Mopti", "Bamako", "Gao", "S\u00e9gou", "Mopti", "Gao"):
        a = tool("click_element", name="Armer")
        k, t = len(lines()), time.monotonic()
        said = tool("click_element", name=name)
        times.append(time.monotonic() - t)
        time.sleep(0.4)
        got = lines()[k:]
        good += got == [name]
        print("move", sys.argv[1], "GTK", gtk, name, "->", got or "nothing", "" if got == [name] else f"({a[:90]} / {said[:140]})", flush=True)
    print(f"== {sys.argv[1]} GTK {gtk}: {good} of 6, {sum(times) / 6:.2f} s a click", flush=True)
    p.stdin.close()
    p.wait(15)
    subprocess.run(["pkill", "-f", f"cible_gtk.py {gtk}"])
    time.sleep(1)

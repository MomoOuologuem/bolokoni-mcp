"""The npm package: does it hold all of the server, and does its launcher start it? Nothing on the desktop is touched."""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = os.path.join(ROOT, "bin", "bolokoni-mcp.js")
NODE, NPM, NPX = map(shutil.which, ("node", "npm", "npx"))
ASKED = "".join(json.dumps(m) + "\n" for m in ({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}))
sys.path.insert(0, ROOT)
from bolokoni_mcp import __version__  # noqa: E402


class Package(unittest.TestCase):
    def test_same_version(self):
        with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["version"], __version__)

    @unittest.skipUnless(NPM, "npm is not installed")
    def test_holds_the_server_and_nothing_else(self):
        p = subprocess.run([NPM, "pack", "--dry-run", "--json"], cwd=ROOT, capture_output=True, text=True, timeout=60)
        held = {f["path"] for f in json.loads(p.stdout)[0]["files"]}
        modules = {"bolokoni_mcp/" + os.path.basename(f) for f in glob.glob(os.path.join(ROOT, "bolokoni_mcp", "*.py"))}
        self.assertEqual(held, modules | {"bolokoni_mcp/bolokoni.icns", "package.json", "bin/bolokoni-mcp.js", "bolokoni.py", "README.md", "SECURITY.md", "LICENSE"})


@unittest.skipUnless(NODE, "Node.js is not installed")
class Launcher(unittest.TestCase):
    def start(self, asked="", command=(NODE, LAUNCHER), cwd=None, **env):
        return subprocess.run(command, input=asked, capture_output=True, text=True, encoding="utf-8", timeout=100, cwd=cwd, env={**os.environ, "BOLOKONI_APP": "off", **env})

    def answers(self, p):
        got = [json.loads(line) for line in p.stdout.splitlines()]
        self.assertEqual([m["id"] for m in got], [1, 2], p.stderr)
        self.assertEqual(got[0]["result"]["serverInfo"], {"name": "bolokoni", "version": __version__})
        self.assertEqual(p.returncode, 0, p.stderr)  # its input is closed: it ends by itself

    def test_starts_the_server(self):
        self.answers(self.start(ASKED, BOLOKONI_PYTHON=sys.executable))
        if not sys.platform.startswith("linux"):  # there, the Python of the system may miss the libraries of GNOME and KDE
            self.answers(self.start(ASKED))

    @unittest.skipUnless(NPX, "npx is not installed")
    def test_as_an_assistant_starts_it(self):
        """From the package, in an empty folder, with an empty cache."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory() as here:
            subprocess.run([NPM, "pack", "--pack-destination", here], cwd=ROOT, capture_output=True, timeout=60, check=True)
            package = os.path.join(here, f"bolokoni-mcp-{__version__}.tgz")
            os.mkdir(os.path.join(here, "empty"))
            self.answers(self.start(ASKED, (NPX, "-y", "--package=" + package, "bolokoni-mcp"), os.path.join(here, "empty"),
                                    BOLOKONI_PYTHON=sys.executable, npm_config_cache=os.path.join(here, "cache")))

    def test_says_what_is_wrong(self):
        for wrong in (os.path.join(ROOT, "no-such-python"), NODE):
            p = self.start(BOLOKONI_PYTHON=wrong)
            self.assertEqual((p.returncode, p.stdout), (1, ""))
            self.assertIn("does not start Python 3.9 or later", p.stderr)

    def test_where_it_looks(self):
        ask = f"const {{candidates}} = require({json.dumps(LAUNCHER)}); console.log(JSON.stringify(['darwin', 'linux', 'win32'].map((p) => candidates(p, {{}})[0])))"
        p = subprocess.run([NODE, "-e", ask], capture_output=True, text=True, timeout=60)
        self.assertEqual(json.loads(p.stdout), [["python3"], ["/usr/bin/python3"], ["py", "-3"]], p.stderr)


if __name__ == "__main__":
    unittest.main()

"""Start the server and check that it speaks MCP. Nothing on the desktop is touched."""
import json
import os
import subprocess
import sys
import unittest

LAUNCHER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bolokoni.py")


class Protocol(unittest.TestCase):
    def test_session(self):
        asked = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                 {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                 {"jsonrpc": "2.0", "id": 3, "method": "no/such/method"},
                 {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "no_such_tool"}}]
        p = subprocess.run([sys.executable, "-I", LAUNCHER], input="".join(json.dumps(m) + "\n" for m in asked),
                           capture_output=True, text=True, timeout=60, env={**os.environ, "BOLOKONI_APP": "off"})
        got = {m["id"]: m for m in map(json.loads, p.stdout.splitlines())}
        self.assertEqual(sorted(got), [1, 2, 3, 4], p.stderr)
        self.assertEqual(got[1]["result"]["serverInfo"]["name"], "bolokoni")
        names = {t["name"] for t in got[2]["result"]["tools"]}
        self.assertLessEqual({"screenshot", "click", "type_text", "key", "open_application", "batch"}, names)
        self.assertEqual(got[3]["error"]["code"], -32601)
        self.assertTrue(got[4]["result"]["isError"])


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env node
"use strict";
// Starts Bolokoni, which is written in Python: finds a Python that suits it, then leaves the
// assistant and the server together. Nothing they say passes through here.
const { spawn, spawnSync } = require("node:child_process");
const path = require("node:path");

const SERVER = path.join(__dirname, "..", "bolokoni.py");
const SUITS = "import sys; sys.exit(sys.version_info < (3, 9))";

/** Commands that may start Python, the best first. */
function candidates(platform, env) {
  if (env.BOLOKONI_PYTHON) return [[env.BOLOKONI_PYTHON]];
  if (platform === "win32") return [["py", "-3"], ["python"], ["python3"]];
  // only the Python of the system sees the libraries of GNOME and KDE
  if (platform === "linux") return [["/usr/bin/python3"], ["python3"]];
  // an application started from the Dock may not know where Homebrew and python.org put theirs
  return [["python3"], ["/usr/bin/python3"], ["/opt/homebrew/bin/python3"], ["/usr/local/bin/python3"]];
}

function suits([command, ...first]) {
  return spawnSync(command, [...first, "-c", SUITS], { stdio: "ignore", timeout: 15000, windowsHide: true }).status === 0;
}

function main() {
  const python = candidates(process.platform, process.env).find(suits);
  if (!python) {
    console.error(process.env.BOLOKONI_PYTHON
      ? `BOLOKONI_PYTHON is ${JSON.stringify(process.env.BOLOKONI_PYTHON)}, which does not start Python 3.9 or later.`
      : "Bolokoni needs Python 3.9 or later, and none was found. Install it (https://www.python.org/downloads/), or give its path in BOLOKONI_PYTHON.");
    process.exit(1);
  }
  const [command, ...first] = python;
  const server = spawn(command, [...first, SERVER, ...process.argv.slice(2)], { stdio: "inherit", windowsHide: true });
  for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) process.on(signal, () => server.kill(signal));
  server.on("error", (e) => {
    console.error(`Bolokoni could not start ${command}: ${e.message}`);
    process.exit(1);
  });
  server.on("exit", (code) => process.exit(code ?? 1));
}

module.exports = { candidates };
if (require.main === module) main();

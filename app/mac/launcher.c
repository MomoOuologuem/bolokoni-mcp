// The two programs of Bolokoni.app. "Bolokoni" opens the window, with the Python of the application in this very
// process: macOS then shows the name and the icon of Bolokoni. "bolokoni-mcp" becomes the server, for an assistant.
#include <Python.h>
#include <libgen.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv) {
    char raw[PATH_MAX], self[PATH_MAX], name[PATH_MAX], home[PATH_MAX], python[PATH_MAX], script[PATH_MAX];
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size) || !realpath(raw, self)) return 70;
    strcpy(name, basename(self));
    char *end = strstr(self, "/Contents/MacOS/");
    if (!end) return 70;
    *end = 0;
    int server = !strcmp(name, "bolokoni-mcp");
    if (snprintf(home, sizeof home, "%s/Contents/Resources/python", self) >= (int)sizeof home ||
        snprintf(python, sizeof python, "%s/bin/python3", home) >= (int)sizeof python ||
        snprintf(script, sizeof script, "%s/Contents/Resources/%s", self, server ? "bolokoni.py" : "app/window.py") >= (int)sizeof script) return 70;

    char **args = calloc(argc + 3, sizeof *args);
    if (!args) return 70;
    args[0] = python, args[1] = "-I", args[2] = script;
    for (int i = 1; i < argc; i++) args[i + 2] = argv[i];
    if (server) {
        execv(python, args);
        perror(python);
        return 71;
    }
    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.parse_argv = 1;
    config.write_bytecode = 0;  // the application is sealed
    PyStatus status = PyConfig_SetBytesString(&config, &config.home, home);
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesString(&config, &config.program_name, python);
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesString(&config, &config.executable, python);
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesArgv(&config, argc + 2, args);
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) Py_ExitStatusException(status);
    return Py_RunMain();
}

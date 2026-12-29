"""What the packages hold: the server, the window, and a Python of their own (not on Linux, where that of the system knows GNOME and KDE).

    python3 app/build.py mac --python FOLDER [--sign IDENTITY]     dist/Bolokoni-VERSION-mac-ARCH.dmg
    python app/build.py windows --python FOLDER                    dist/windows, for app/windows/bolokoni.iss
    python3 app/build.py linux                                     dist/bolokoni_VERSION_all.deb (needs dpkg-deb)

FOLDER is a Python that can be moved, with tkinter: one that "uv python install 3.14 --install-dir X" puts in X.
"""
import argparse
import glob
import os
import plistlib
import re
import shutil
import subprocess
import sys

APP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(APP)
DIST = os.path.join(ROOT, "dist")
sys.path.insert(0, ROOT)
from bolokoni_mcp import __version__ as VERSION  # noqa: E402

# voice.py makes a venv: ensurepip has to stay
USELESS = ["test", "idlelib", "turtledemo", "lib2to3", "pydoc_data", "config-*", os.path.join("site-packages", "*")]


def run(*command, **k):
    print("+", *command, flush=True)
    return subprocess.run(command, check=True, **k)


def fresh(path):
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path)
    return path


def put_code(where):
    """The server and the window."""
    os.makedirs(os.path.join(where, "bolokoni_mcp"))
    os.makedirs(os.path.join(where, "app"))
    for f in glob.glob(os.path.join(ROOT, "bolokoni_mcp", "*.py")) + [os.path.join(ROOT, "bolokoni_mcp", "bolokoni.icns")]:
        shutil.copy(f, os.path.join(where, "bolokoni_mcp"))
    for f in ("clients.py", "window.py", "icon.png"):
        shutil.copy(os.path.join(APP, f), os.path.join(where, "app"))
    for f in ("bolokoni.py", "LICENSE"):
        shutil.copy(os.path.join(ROOT, f), where)


def put_python(source, where, library):
    """A copy of Python without what nobody uses here."""
    shutil.copytree(source, where, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pdb"))
    for name in ("include", "share", os.path.join("lib", "pkgconfig")):
        shutil.rmtree(os.path.join(where, name), ignore_errors=True)
    for pattern in USELESS:
        for f in glob.glob(os.path.join(where, library, pattern)):
            shutil.rmtree(f) if os.path.isdir(f) and not os.path.islink(f) else os.unlink(f)


def compile_all(python, *folders):
    # never checked against the source: Python then writes nothing in the application, whose seal would break
    run(python, "-I", "-m", "compileall", "-q", "--invalidation-mode", "unchecked-hash", *folders)


def is_code(path):
    """Is it a program or a library of macOS?"""
    if os.path.islink(path) or not os.path.isfile(path):
        return False
    with open(path, "rb") as f:
        return f.read(4) in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


def mac(python, sign):
    arch = subprocess.run(["/usr/bin/lipo", "-archs", os.path.realpath(os.path.join(python, "bin", "python3"))], check=True, capture_output=True, text=True).stdout.strip()
    app = os.path.join(fresh(os.path.join(DIST, "mac-" + arch)), "Bolokoni.app")
    contents = os.path.join(app, "Contents")
    programs, resources = os.path.join(contents, "MacOS"), os.path.join(contents, "Resources")
    os.makedirs(programs)
    os.makedirs(resources)
    put_code(resources)
    inside = os.path.join(resources, "python")
    library = os.path.relpath(glob.glob(os.path.join(python, "lib", "python3.*"))[0], python)
    put_python(python, inside, library)
    for f in glob.glob(os.path.join(inside, "bin", "*")):
        if not re.fullmatch(r"python3(\.\d+)?", os.path.basename(f)):
            os.unlink(f)
    shutil.copy(os.path.join(ROOT, "bolokoni_mcp", "bolokoni.icns"), resources)

    dylib = glob.glob(os.path.join(inside, "lib", "libpython3.*.dylib"))[0]
    run("/usr/bin/install_name_tool", "-id", "@rpath/" + os.path.basename(dylib), dylib)
    headers = glob.glob(os.path.join(python, "include", "python3.*"))[0]
    window = os.path.join(programs, "Bolokoni")
    run("/usr/bin/clang", "-O2", "-Wall", "-Werror", "-arch", arch, "-mmacosx-version-min=11.0", "-I", headers, os.path.join(APP, "mac", "launcher.c"),
        dylib, "-Wl,-rpath,@executable_path/../Resources/python/lib", "-o", window)
    shutil.copy(window, os.path.join(programs, "bolokoni-mcp"))
    with open(os.path.join(contents, "Info.plist"), "wb") as f:
        plistlib.dump({
            "CFBundleIdentifier": "io.github.momoouologuem.bolokoni.window",  # not that of access.py: the user allows the other one
            "CFBundleName": "Bolokoni", "CFBundleDisplayName": "Bolokoni", "CFBundleExecutable": "Bolokoni", "CFBundlePackageType": "APPL",
            "CFBundleIconFile": "bolokoni.icns", "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION, "CFBundleDevelopmentRegion": "en",
            "CFBundleLocalizations": ["en", "fr"], "LSMinimumSystemVersion": "11.0", "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.utilities"}, f)
    # any Python of the same version can prepare it, also for the other kind of processor
    compile_all(sys.executable if sys.version_info[:2] == version_of(library) else os.path.join(inside, "bin", "python3"),
                os.path.join(inside, library), os.path.join(resources, "bolokoni_mcp"), os.path.join(resources, "app"))

    seal = ["/usr/bin/codesign", "--force", "--sign", sign] + ([] if sign == "-" else ["--options", "runtime", "--timestamp", "--entitlements", os.path.join(APP, "mac", "entitlements.plist")])
    code = [os.path.join(here, f) for here, _, files in os.walk(contents) for f in files if is_code(os.path.join(here, f))]
    subprocess.run([*seal, *(c for c in code if c != window)], check=True)
    run(*seal, app)
    run("/usr/bin/codesign", "--verify", "--strict", "--deep", app)

    disk = fresh(os.path.join(DIST, "disk"))
    run("/usr/bin/ditto", app, os.path.join(disk, "Bolokoni.app"))
    os.symlink("/Applications", os.path.join(disk, "Applications"))
    image = os.path.join(DIST, f"Bolokoni-{VERSION}-mac-{'intel' if arch == 'x86_64' else 'apple-silicon'}.dmg")
    run("/usr/bin/hdiutil", "create", "-quiet", "-ov", "-volname", "Bolokoni", "-format", "UDZO", "-srcfolder", disk, image)
    shutil.rmtree(disk)
    if sign != "-":
        run("/usr/bin/codesign", "--sign", sign, "--timestamp", image)
    return image


def version_of(library):
    return tuple(map(int, re.search(r"(\d+)\.(\d+)$", library).groups()))


def windows(python):
    where = fresh(os.path.join(DIST, "windows"))
    put_code(where)
    put_python(python, os.path.join(where, "python"), "Lib")
    shutil.rmtree(os.path.join(where, "python", "Scripts"), ignore_errors=True)
    shutil.copy(os.path.join(APP, "windows", "bolokoni.ico"), where)
    compile_all(os.path.join(where, "python", "python.exe"), os.path.join(where, "python", "Lib"), os.path.join(where, "bolokoni_mcp"), os.path.join(where, "app"))
    return where


def linux():
    root = fresh(os.path.join(DIST, "deb"))
    os.chmod(root, 0o755)
    put_code(os.path.join(root, "usr", "lib", "bolokoni"))
    files = {
        "DEBIAN/control": f"""Package: bolokoni
Version: {VERSION}
Architecture: all
Maintainer: MomoOuologuem <MomoOuologuem@users.noreply.github.com>
Section: utils
Priority: optional
Homepage: https://github.com/MomoOuologuem/bolokoni-mcp
Depends: python3 (>= 3.9), python3-tk, python3-gi, python3-gi-cairo, python3-pil, python3-numpy, gir1.2-atspi-2.0, gir1.2-gtk-3.0, gir1.2-gst-plugins-base-1.0, gstreamer1.0-pipewire, gstreamer1.0-plugins-base
Description: Lets your AI assistant use this computer
 An MCP server with which an assistant such as Claude sees the screen, clicks
 and types, on GNOME and KDE Plasma (Wayland), and a window to connect it.
""",
        "DEBIAN/postinst": "#!/bin/sh\nset -e\nif [ \"$1\" = configure ]; then /usr/bin/python3 -m compileall -q /usr/lib/bolokoni || true; fi\n",
        "DEBIAN/prerm": "#!/bin/sh\nset -e\nfind /usr/lib/bolokoni -name __pycache__ -type d -prune -exec rm -rf {} +\n",
        "usr/bin/bolokoni": "#!/bin/sh\nexec /usr/bin/python3 -I /usr/lib/bolokoni/app/window.py \"$@\"\n",
        "usr/bin/bolokoni-mcp": "#!/bin/sh\nexec /usr/bin/python3 -I /usr/lib/bolokoni/bolokoni.py \"$@\"\n",
        "usr/share/applications/bolokoni.desktop": """[Desktop Entry]
Type=Application
Name=Bolokoni
Comment=Lets your AI assistant use this computer
Comment[fr]=Permet à votre assistant IA d’utiliser cet ordinateur
Exec=bolokoni
Icon=bolokoni
Categories=Utility;
StartupWMClass=Bolokoni
""",
    }
    for name, text in files.items():
        path = os.path.join(root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.chmod(path, 0o755 if text.startswith("#!") else 0o644)
    icons = os.path.join(root, "usr", "share", "icons", "hicolor", "128x128", "apps")
    os.makedirs(icons)
    shutil.copy(os.path.join(APP, "icon.png"), os.path.join(icons, "bolokoni.png"))
    doc = os.path.join(root, "usr", "share", "doc", "bolokoni")
    os.makedirs(doc)
    shutil.move(os.path.join(root, "usr", "lib", "bolokoni", "LICENSE"), os.path.join(doc, "copyright"))
    package = os.path.join(DIST, f"bolokoni_{VERSION}_all.deb")
    run("dpkg-deb", "--root-owner-group", "--build", root, package)
    return package


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("system", choices=["mac", "windows", "linux"])
    p.add_argument("--python")
    p.add_argument("--sign", default="-", help='macOS: a "Developer ID Application" identity. Without it, macOS warns those who download it')
    a = p.parse_args()
    if a.system != "linux" and not a.python:
        p.error("--python is missing")
    python = a.python and os.path.realpath(a.python)
    print(mac(python, a.sign) if a.system == "mac" else windows(python) if a.system == "windows" else linux())

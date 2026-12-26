"""Start the server written for this system."""
import sys

LINUX_HELP = """Bolokoni needs system packages that are missing: {error}
Debian, Ubuntu, Kali:
  sudo apt install python3-gi python3-pil python3-numpy gir1.2-atspi-2.0 gir1.2-gtk-3.0 \\
       gir1.2-gst-plugins-base-1.0 gstreamer1.0-pipewire gstreamer1.0-plugins-base
Run it with the system Python (/usr/bin/python3)."""


def main():
    # MCP is UTF-8 whatever the system uses: Windows would garble \u025b, \u0254 or N'Ko
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    if sys.platform == "darwin":
        from .access import move_in
        move_in()  # where macOS lets it work: may go on in another process, and not come back
        from .macos import main as run
    elif sys.platform == "win32":
        from .windows import main as run
    elif sys.platform.startswith("linux"):
        try:
            from .linux import main as run
        except (ImportError, ValueError) as e:  # ValueError: a GObject library is missing
            sys.exit(LINUX_HELP.format(error=e))
    else:
        sys.exit("Bolokoni runs on macOS, Linux (GNOME or KDE Plasma, on Wayland) and Windows.")
    run()


if __name__ == "__main__":
    main()

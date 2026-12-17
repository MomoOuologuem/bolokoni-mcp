# Bolokɔni

*Bolokɔni* means "finger" in Bambara: it points, clicks and types for your AI assistant.

`bolokoni-mcp` is a [Model Context Protocol](https://modelcontextprotocol.io) server that lets an assistant such as Claude use your own desktop on **macOS**, **GNOME** and **KDE Plasma** (Wayland). It runs locally and talks to the assistant over standard input and output. It opens no network port.

> [!WARNING]
> This gives an AI control of your mouse and keyboard, and lets it see your screen. On Linux it can also run shell commands as your user. An assistant can make mistakes, or be misled by text it reads on a page or in a file. Keep your client's approval prompts on, close what you do not want seen, and prefer a virtual machine to try it. Read [SECURITY.md](SECURITY.md) first.

## What it can do

| | macOS | GNOME | KDE Plasma |
|---|---|---|---|
| Screenshot, zoom | yes | yes | yes |
| Click, drag, scroll, type, shortcuts | yes | yes | yes |
| Open applications and web addresses, clipboard | yes | yes | yes |
| Several actions in one call (`batch`) | yes | yes | yes |
| Click a button, menu or file **by its name** | yes | yes | yes |
| Choose an item of a closed menu (`View > Sort By > Size`) | yes | no | yes |
| List, focus, minimize, maximize, close windows | yes | yes | yes |
| Put a window on the left or right half of the screen | yes | no | yes |
| Wait for a window or text to appear | yes | yes | yes |
| Run shell commands | no | yes | yes |

On Linux the pointer glides to its target, so you can follow what is happening.

## Install

```bash
git clone https://github.com/MomoOuologuem/bolokoni-mcp.git
```

The examples below use `/path/to/bolokoni-mcp` for the folder you get.

### macOS

Nothing else to install: it needs only Python 3.9 or later. Then open **System Settings > Privacy & Security** and allow the application that starts the server (Claude Desktop, for example) in both **Accessibility** and **Screen Recording**. Restart that application.

### Linux

On Debian, Ubuntu or Kali:

```bash
sudo apt install python3-gi python3-pil python3-numpy gir1.2-atspi-2.0 gir1.2-gtk-3.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-pipewire gstreamer1.0-plugins-base
```

Use the system Python (`/usr/bin/python3`), which sees these packages.

- **GNOME** shows its screen sharing indicator while Bolokoni is in use.
- **KDE Plasma** asks for your permission the first time, in a "Remote Control" window. Only you can answer it. Leave "Allow restoring on future sessions" ticked if you do not want to be asked each time. Bolokoni also turns on accessibility support for the session, because Plasma applications do not describe their buttons without it.

## Connect it to Claude Desktop

Add this to `claude_desktop_config.json` (**Settings > Developer > Edit Config**), then restart Claude Desktop:

```json
{
  "mcpServers": {
    "bolokoni": {
      "command": "/usr/bin/python3",
      "args": ["/path/to/bolokoni-mcp/bolokoni.py"]
    }
  }
}
```

Any other MCP client that starts local servers can use the same command. Then ask for what you want, without naming the tool: "Open Files and tell me what is in Downloads."

## Settings

Optional environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `BOLOKONI_MAX_WIDTH` | `1280` | Largest width of screenshots, in pixels |
| `BOLOKONI_JPEG_QUALITY` | `0.6` (macOS), `70` (Linux) | Quality of screenshots: 0 to 1 on macOS, 1 to 100 on Linux |
| `BOLOKONI_SETTLE` | `0.3` (macOS), `0.4` (Linux) | Seconds to wait before the screenshot that follows an action |
| `BOLOKONI_GLIDE` | `0.6` | Linux: longest pointer movement, in seconds; `0` jumps |
| `BOLOKONI_IDLE_CLOSE` | `120` | Linux: seconds without use before screen sharing stops |

## Known limits

- Tested on macOS 15 (Intel), Debian 12 with GNOME 43 and Kali Linux with Plasma 6.7. Other versions may need work.
- Linux: Wayland sessions only, and a single screen has been tested.
- macOS: screenshots show the main screen only.
- macOS: browsers and applications built on Chromium describe their content only when asked. Bolokoni asks them, which can make them slightly slower until they are restarted.
- Clicking by name needs applications that describe their interface to assistive tools. For the others, the assistant uses screenshots and coordinates.
- Folders with hundreds of items can take several seconds per click.

## Test

```bash
python3 tests/test_protocol.py
```

This starts the server and checks its answers. It does not touch your desktop.

## License

[MIT](LICENSE)

This is an independent project, not affiliated with Anthropic, Apple, GNOME or KDE.

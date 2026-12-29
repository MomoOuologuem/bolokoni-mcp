# Security

Bolokoni acts as you. Whatever you can see, click or type, the assistant using it can too. On Linux it can also run any command your user can run.

## What protects you

- **Your MCP client's approval prompts.** Bolokoni has no approval step of its own for each action. On macOS it only pauses for 3 seconds before a button whose name says that it sends, pays or deletes, which many such buttons do not. Do not turn the client's prompts off, and read what you approve.
- **System permissions.** macOS asks for Accessibility and Screen Recording, in the name of a small application, "Bolokɔni", made on your Mac, unless the program that starts Bolokoni already has them. This application runs the command it is given: any program running as you could use it to see your screen, click and type, as it could with a terminal that you have allowed. If you no longer use Bolokoni, turn its two switches off. Deleting the application is not enough: macOS remembers it by its identifier, so that you do not have to allow it again after an update. KDE Plasma asks in its own window, and Bolokoni refuses to answer that window by name. GNOME does not ask: its sharing indicator is the only sign. Windows does not ask either, but keeps programs like Bolokoni away from its permission windows and from anything started as administrator. Do not start the assistant as administrator.
- **The green border.** On every system it shows that Bolokoni is at work. `BOLOKONI_BORDER=off` and `BOLOKONI_OVERLAY=off` hide it.
- **The assistant's own window.** Bolokoni does not type in the Claude window, so that it does not answer for you. `BOLOKONI_ALLOW_SELF=1` removes that protection; it is meant for development.
- **Esc.** On macOS and Windows, pressing Esc while the green border is shown stops Bolokoni. To notice it, Bolokoni listens to the keyboard during that time only; it looks for Esc and neither keeps nor sends any other key. The assistant is told to go on only when you ask, but it is the assistant that says so: to be certain, quit the client. On Linux there is no such key: quit the client.
- **The microphone** (macOS, only if you have installed the [voice](README.md#voice)). The permission goes to another small application, also named "Bolokɔni", and not to the assistant. It records one sentence at a time, a minute at most, and rings when it opens the microphone and when it closes it, while macOS shows its orange dot. Any other program running as you could ask it to record, with the same signs: if you no longer use the voice, delete the folder `~/Library/Application Support/bolokoni/voice`.
- **Background work.** With `background` there is no border, and Esc does not stop it, because the keyboard is yours. The counter in the corner of the screen shows it. It never acts in an application you are using, nor in the one that runs the assistant.
- **Your account.** It never runs as root by itself.

These are safeguards, not a sandbox. An assistant with a shell or a pointer can get around them.

## What leaves your computer

Bolokoni itself sends nothing over the network. Its answers (screenshots, window titles, clipboard, command output, sentences heard) go to your MCP client, which usually sends them to the AI provider you use.

If you ask for the voice, and only then, it downloads two things once: the model from `huggingface.co` and numpy from `pypi.org`. The model is refused if it is not the expected file, and it is read without running anything it could contain. The sound of your voice is never sent, and is erased as soon as it is understood.

On KDE, the permission to reconnect is kept in `~/.local/share/bolokoni/`, readable only by you. Delete that folder and KDE will ask you again.

Agents that share the desktop leave messages and tasks in a file readable only by you, `agents.json` in Bolokoni's folder. Do not have them write passwords there. One agent misled by a page could try to mislead another this way: what they write is marked as information, not as instructions from you. Turns between agents prevent accidents; they are not a protection against a hostile program running as you.

## Good habits

- Try it in a virtual machine first.
- Close password managers, banking pages and private messages before you use it.
- Treat web pages, mails and files as able to mislead the assistant.
- The same goes for what the microphone hears: another person, or a video, can say an order. Do not leave an assistant listening without you.

## Reporting a problem

Use the repository's private vulnerability reporting (Security tab) rather than a public issue.

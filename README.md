# TUI Host

Runs any TUI (Textual, PuiKit, curses, …) — or a shell — in a native window with an
embedded terminal (PuiKit `TerminalView` + libghostty-vt), so it gets a Dock/Taskbar
presence like a desktop app.

```sh
python main.py                                    # your shell in a native window
python main.py --title "F5 Browser" -- f5-browser # a TUI
python main.py --help                             # all options
```

Setup (macOS / Windows):

```sh
pip install -e ".[dev]"
python -m tuihost.fetch_libghostty     # installs libghostty-vt into PuiKit's _bin/
```

Details: [design doc](docs/design/embedded-terminal-host.md).

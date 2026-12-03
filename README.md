# TUI Host

Runs any TUI (Textual, PuiKit, curses, …) — or a shell — in a native window with an
embedded terminal (PuiKit `TerminalView` + libghostty-vt), so it gets a Dock/Taskbar
presence like a desktop app.

```sh
python main.py                                    # your shell in a native window
python main.py --title "F5 Browser" -- f5-browser # a TUI
python main.py --help                             # all options
```

Several sessions in one app: *File ▸ New Window* (Cmd+N / Ctrl+Shift+N) starts another
instance of the program, *New Shell Window* (Cmd+T / Ctrl+Shift+T) a shell. Closing a
window or quitting asks while something still runs.

Setup (macOS / Windows):

```sh
pip install -e ".[dev]"
python -m tuihost.fetch_libghostty     # installs libghostty-vt into PuiKit's _bin/
```

## Packaging a TUI as a desktop app

In the TUI's repo, add a GUI entry script:

```python
from my_tui.__main__ import main


def gui_main() -> None:
    try:
        from tuihost import bundle
    except ImportError:
        main()
        return
    bundle.run(main, title="My TUI", cols=120, rows=48)


if __name__ == "__main__":
    gui_main()
```

Then build it (macOS → `dist/My TUI.app`; Windows → standalone folder):

```sh
pip install "tuihost[build]" -e .          # Nuitka + the app
python -m tuihost.fetch_libghostty
python -m tuihost.build my_tui/gui.py --name "My TUI" --package my_tui --version 1.0
```

Use a python.org Python on macOS: the build checks every binary against `--macos-min`
(default 15.0), and a Homebrew Python targets the macOS it was built on. It also fails
if a binary in the app loads a library from outside it (e.g. from `/opt/homebrew`), which
would break the app on other Macs (`--no-bundle-check` to build anyway).

Every app ships a `THIRD_PARTY_NOTICES.txt` with the license of everything it bundles;
a component without license text stops the build (`--notices-allow-missing`,
`--no-notices`). The build also stops if a dependency in the venv is not from a package
index (e.g. an editable PuiKit checkout) or outside a requirement on it; for a
development build, `TUIHOST_ALLOW_LOCAL=puikit` lets a named one through.

## Without internet access

tuihost is not on PyPI. Either build a wheel (`pip wheel --no-deps -w dist .`), or a full
wheelhouse on a machine with internet and the same OS/Python as the build machine:

```sh
python -m tuihost.wheelhouse ~/wheelhouse --app ~/repos/my-tui
pip install --no-index --find-links ~/wheelhouse "tuihost[build]"
python -m tuihost.fetch_libghostty --zip ~/wheelhouse/ghostty/ghostty-vt-*.zip
```

Details: [design doc](docs/design/embedded-terminal-host.md).

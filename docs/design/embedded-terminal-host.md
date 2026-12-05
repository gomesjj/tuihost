# Embedded Terminal Host — Design Document

## Problem

Python TUIs are our preferred way of shipping utilities, but many users struggle with
Python installs and virtual environments. Nuitka-compiled binaries work on Windows and
macOS, yet integrate poorly with the desktop:

- No Dock/Taskbar presence or app menu once the TUI is running in a terminal.
- `onefile` mode is slow to start, especially on macOS.
- Native terminal emulators give an inconsistent experience (Windows conhost, etc.).
- `standalone` mode (a plain directory of files) feels even less integrated.

---

## Goals / Non-goals

### Goals

- Native window per app (Dock/Taskbar icon, app name, menu) hosting an embedded terminal.
- Framework-agnostic: any TUI (Textual, PuiKit, curses, …) runs unchanged.
- No changes to the hosted TUI's code, look and feel.
- macOS and Windows; Linux keeps the existing terminal-only build.

### Non-goals

- Migrating a hosted TUI from Textual (or any framework) to PuiKit.
- Writing our own GUI toolkit or terminal renderer.
- SwiftUI/Swift host (adds a second language and toolchain for no gain).

---

## Solution

A small **host** package, `tuihost`, built on [PuiKit](https://github.com/crftwr/puikit)
(MIT) as a pinned dependency. It opens one native window with a full-window
`TerminalView` and runs the TUI as a child process on a PTY.

PuiKit already provides every layer required:

| Layer | PuiKit module | Notes |
| --- | --- | --- |
| PTY | `puikit/_pty.py` | `os.forkpty` on POSIX, ConPTY on Windows 10 1809+ |
| VT emulation | `puikit/_ghostty.py` | ctypes binding to libghostty-vt 1.0.1 |
| Terminal widget | `puikit/widgets/terminal_view.py` | `TerminalView(argv, cwd, env, on_title, …)` |
| macOS window | `puikit/backends/macos_backend.py` | PyObjC / AppKit |
| Windows window | `puikit/backends/windows_backend.py` | raw ctypes, Direct2D + DirectWrite |

Because the host only exchanges bytes with the child over the PTY, it is independent of
the TUI framework.

---

## Architecture

```txt
┌──────────────── tuihost (GUI process) ────────────────┐
│ PuiKit GUI backend (AppKit / Win32)                   │
│   └── Panel                                           │
│        └── TerminalView ── libghostty-vt (VT state)   │
│               │  ▲                                    │
│        keys/mouse│  │output bytes                     │
│               ▼  │                                    │
│             PtyProcess (forkpty / ConPTY)             │
└───────────────┬───────────────────────────────────────┘
                │ PTY
        ┌───────▼────────┐
        │ child TUI      │  e.g. a Textual app, unchanged
        └────────────────┘
```

### Repository layout

```txt
tuihost/
  __init__.py               ← public API: HostConfig, run(), __version__
  __main__.py               ← `python -m tuihost`
  cli.py                    ← argparse → (backend, HostConfig)
  config.py                 ← HostConfig dataclass, defaults, exit policy
  app.py                    ← HostApp: sessions (windows), menu, shortcuts, zoom,
                              close/quit confirmation, event loop
  window.py                 ← native window helpers: retitle, cascade, close guard
  state.py                  ← per-app remembered settings (font size), JSON
  fetch_libghostty.py       ← install/download libghostty-vt (adapted from PuiKit, MIT)
  bundle.py                 ← single-executable entry: host window ⇄ TUI child
  build.py                  ← Nuitka wrapper: app bundle / standalone + libghostty-vt,
                              exclusions, minimum-macOS and self-contained checks,
                              dependency check, notices
  deps.py                   ← build venv's runtime closure + provenance/version checks
                              (stdlib only; adapted from an MIT-licensed tool)
  notices.py                ← THIRD_PARTY_NOTICES.txt generator (adapted likewise)
  signing.py                ← macOS Developer ID + notarization, Windows Authenticode
  templates.py              ← copies script_templates/ into an application's repo
  script_templates/         ← build_macos.sh, build_windows.ps1 (generic templates)
  licenses/                 ← license texts not shipped by a dist-info (Ghostty's)
  wheelhouse.py             ← offline wheelhouse: wheels + libghostty-vt zips
  _terminal.py              ← HostTerminalView: TerminalView + size reports (workaround)
tests/
  test_cli.py               ← CLI/config tests + lifecycle tests on MemoryBackend
  test_bundle.py            ← bundle relaunch logic, Nuitka command construction
  test_deps.py              ← closure, markers, exclusions, provenance/version checks
  test_notices.py           ← license text sources, strict mode, rendering
  test_signing.py           ← signing/notarization command construction and validation
  test_templates.py         ← template script copying
  test_wheelhouse.py        ← pip wheel command construction
  manual/mouse_probe.py     ← prints raw mouse bytes (run inside the host)
scripts/release_preflight.py ← checks before tagging a release
docs/design/
```

**Rule:** `tuihost` knows nothing about the apps it hosts; it only receives an `argv`.

### Command line

```txt
tuihost [--backend B] [--title T] [--cols N] [--rows N] [--font-size PT]
        [--fixed-title] [--no-remember] [--cwd DIR] [--env NAME=VALUE]...
        [--keep-open close|on-error|always] [--] [command ...]
```

Equivalent entry points: `python -m tuihost …` and `tuihost …` (console script).

| Option | Default | Notes |
| --- | --- | --- |
| `--backend` | `gui` on macOS/Windows, `tui` elsewhere | Any `puikit.backends.create_backend` name: `gui`, `tui`, `macos`, `windows`, `web`, `memory` |
| `--title` | `TUI Host` | Window title and app name (macOS app menu "Quit <title>"); also the key for remembered settings |
| `--cols` / `--rows` | `120` × `36` | Initial window size in cells (GUI/memory); min 20 × 5. Giving either skips the remembered frame for that run |
| `--font-size` | remembered, else 14 pt | Base monospace font size (GUI/web) |
| `--fixed-title` | off | Don't follow the program's title |
| `--no-remember` | off | Don't restore or save window frame and font size |
| `--no-shell-window` | off | Don't offer *New Shell Window* |
| `--no-confirm-close` | off | Close windows and quit without asking while programs run |
| `--cwd` | current directory | Child working directory |
| `--env` | — | Repeatable; merged over the inherited environment |
| `--keep-open` | `on-error` | After the child exits: `close` always closes; `on-error` stays open on a non-zero exit or a signal; `always` stays open. When open, TerminalView shows the exit status and Enter restarts the child |
| `command` | user's login shell (`$SHELL -l`, `%COMSPEC%` on Windows) | Use `--` before a command that has options of its own |

Examples:

```sh
tuihost                                        # shell in a native window
tuihost --backend tui                          # nested in the current terminal
tuihost --title "My TUI" -- my-tui --debug
tuihost --cols 160 --rows 48 --font-size 13 -- my-other-tui
```

Process exit code: the child's exit code (1 if killed by a signal; 0 if the window was
closed while it was running); 2 if the embedded terminal is unavailable.

### Python API

```python
from tuihost import HostConfig, run

raise SystemExit(run(HostConfig(argv=["my-tui"], title="My TUI"), backend="gui"))
```

### Host behaviour

- Window: one full-window `TerminalView` (`surface: content`, 4 px padding), focused at
  start, so all keys including Tab go to the child.
- Child environment: inherited (+ `--env`). PuiKit adds `TERM=xterm-256color`,
  `COLORTERM=truecolor`, `LANG=en_US.UTF-8` when no locale is set (Finder launches have
  none), and `TERM_PROGRAM=tuihost` / `TERM_PROGRAM_VERSION`.
- Clipboard (PuiKit): Cmd+C/Cmd+V on macOS; Ctrl+Shift+C/V elsewhere; on Windows plain
  Ctrl+C copies a selection and Ctrl+V pastes. Right-click copies/pastes.
- Quit: Cmd+Q / *File ▸ Exit*, closing the last window, or the last child exiting per
  `--keep-open` (see *Multiple windows*). Every child is hung up when the host exits.
- Redraws only on consumed events and resize (no repaint on every mouse move).
- **Menu bar** (`panel.set_menu_bar`; native on macOS, in-window HMENU on Windows; none on
  TUI): *File* New Window / New Shell Window / Close Window (/ Exit) · *Edit* Copy / Paste · *View* Bigger Text / Smaller Text / Actual Size ·
  *Help* About (message box: command, tuihost and PuiKit versions). macOS adds the
  application menu with Quit. Menu shortcuts are display hints only.
- **Host shortcuts**, checked *before* the terminal sees the key (otherwise Ctrl+= would
  reach the program on Windows): Cmd (macOS) / Ctrl (Windows) + `=`/`+` bigger, `-`
  smaller, `0` actual size; window shortcuts (see *Multiple windows*); Cmd+Q quits on
  macOS. Everything else goes to the program.
- **Font zoom**: `backend.set_base_font` at run time, 1 pt steps, 8–36 pt. The window keeps
  its pixel size, so the grid gains/loses cells and the program gets a resize.
- **Title**: follows the program's OSC 0/2 title as `"<title> — <program title>"` (a
  shell's prompt, a Textual app's `title`). PuiKit can't retitle the main window after it
  opens, so `window.py` calls `NSWindow.setTitle_` / `SetWindowTextW` on the backend's
  native handle (private attributes `_window` / `_hwnd`; a no-op elsewhere).
  Alignment is the OS's: macOS 26 (Tahoe) left-aligns every window title; we keep the
  native look rather than draw a custom title.
- **Remembered per app** (keyed by a slug of `--title`):
  - window frame (size + position): PuiKit's `frame_autosave_name="tuihost.<slug>"` —
    NSUserDefaults on macOS, `HKCU` registry on Windows;
  - font size: `state.json` in `~/Library/Application Support/tuihost` (macOS),
    `%APPDATA%\tuihost` (Windows), `~/.config/tuihost` (elsewhere).

### Multiple windows

Users often want several sessions of a tool at once (one per device or server), as
they would by starting it several times in a terminal. tuihost does this in **one
process with one Dock/Taskbar icon**: each window is a *session* — a PuiKit window, a
`Panel` and a `HostTerminalView` running **its own child process**, so sessions are as
independent as separate terminal runs. PuiKit provides the windows
(`backend.create_window()` + `Panel(backend, window=handle)`, capability
`multi_window`, macOS and Windows).

| Action | macOS | Windows | Starts |
| --- | --- | --- | --- |
| *File ▸ New Window* | Cmd+N | Ctrl+Shift+N | another instance of the hosted program (same argv/env) |
| *File ▸ New Shell Window* (only when hosting a program, and unless `--no-shell-window`) | Cmd+T | Ctrl+Shift+T | the user's login shell (in `~`, without the host's `--env`, so a bundle's `TUIHOST_CHILD` marker is not inherited) |
| *File ▸ Close Window* | Cmd+W | Ctrl+Shift+W | — |
| Quit | Cmd+Q, app menu, Dock | *File ▸ Exit* | — |

Windows use Ctrl+**Shift**+letter so plain Ctrl+letter keeps reaching the program.

**Behaviour**

- New windows open at the front window's size, cascaded down-right from it.
- Titles: `<title>` for program windows, `<title> — Shell` for shell windows, each
  followed by its program's own title (`— …`).
- **Confirm on close** (unless `--no-confirm-close`): closing a window asks while its
  hosted program still runs, or while a shell runs a command (a shell idle at its
  prompt closes at once; POSIX reports that via the pty's foreground process group,
  Windows can't, so a Windows shell window always asks). Quitting asks **once** for all
  running sessions ("2 sessions are still running").
- A program window whose program exits follows `--keep-open`. A **shell window always
  closes** when its shell exits: a bare `exit` returns the last command's status, often
  non-zero with prompt themes, which `on-error` would keep open (offering *Enter to
  restart*) — not what `exit` means in a terminal.
- The **main window** is session #1. Closing it while other windows are open hides it
  (PuiKit would otherwise quit); the next *New Window* reuses it, so its remembered
  frame still applies. Closing the **last** window quits.
- Menu actions (Copy, Paste, Close Window, About) act on the front window (the active
  one; else the last one typed or clicked in).
- **Font zoom is app-wide**: PuiKit's secondary windows share the main window's base
  font; each window keeps its pixel size and its grid re-flows.
- Exit code: the first window's program's.

**Close interception** (PuiKit closes secondary windows without asking, and treats the
main window's close button as Quit), in `window.py`:

- macOS: `TuiHostCloseGuard`, an `NSWindowDelegate` put in front of PuiKit's for each
  window: `windowShouldClose:` hands the request to tuihost (which closes or hides the
  window itself after asking) and the other delegate calls are forwarded to PuiKit's.
  It uses the two-argument `objc.super` so it works compiled. Quit requests (menu,
  Cmd+Q, Dock) come through `set_quit_handler`.
- Windows: a secondary's `WM_CLOSE` calls `handle._on_user_close`, which tuihost
  replaces per window; the main window's close button arrives as the quit request.
  *Not yet verified on Windows*, nor whether the menu bar (an HMENU on the main window)
  appears on secondary windows — the shortcuts work regardless.

Not planned: tabs (PuiKit has none; native macOS tabbing is disabled by PuiKit), and
per-window zoom. A general-purpose terminal emulator built on tuihost is a possible
later, separate app.

### Upstream issues & workarounds

| Issue (PuiKit 1.36) | Effect | Workaround in tuihost | Upstream |
| --- | --- | --- | --- |
| libghostty-vt size callback (`GHOSTTY_TERMINAL_OPT_SIZE`) not set, so no XTWINOPS answers or mode 2048 in-band size report | Textual sees mode 2048 as supported, enables SGR-pixel mouse (1016), never gets the pixel/cell ratio and reads pixel coordinates as cells: **no mouse input works** | `tuihost/_terminal.py`: `HostTerminalView` registers the callback, reporting live cols/rows and PuiKit's mouse-encoder cell size (`_MCELL_W` × `_MCELL_H` = 10 × 20) so pixels and size share one scale | To report; remove the subclass once fixed |
| macOS: text input (`begin_text_input`/`end_text_input`) is one app-wide flag that always (de)activates the **main** window's input context | With several windows, a new window's first draw activated the main window's context: typing in window 2 went to window 1, a third window got nothing, until switching windows | `window.route_text_input_to_key_window`: after PuiKit's call, the key window's first responder re-syncs its own context | To report |
| macOS: every mouse move is delivered twice (window `acceptsMouseMovedEvents` + view tracking area) and same-cell moves aren't filtered | Redundant motion reports; harmless | None | To report |

Diagnostics: `tests/manual/mouse_probe.py [--pixels]` enables mouse tracking (as Textual
does) and prints the raw bytes received. Run it *inside* the host:
`tuihost -- python3 tests/manual/mouse_probe.py` (from a checkout).

### Not yet implemented

- App icon / Dock name: comes from the packaged `.app` bundle / Windows exe resources
  (a source run shows Python's icon and name in the Dock).
- *Edit ▸ Copy* is always enabled (PuiKit exposes no public "has selection").
- Restarting the program from the menu (Enter restarts it once it has exited).

### Dependencies

`puikit` is a hard dependency (`pyproject.toml`); it pulls PyObjC on macOS and numpy on
Windows. Dev extra: `pip install -e ".[dev]"` (pytest).

The PyPI wheel ships the Noto fonts (`puikit/fonts/`) but **not** libghostty-vt. Without
it `tuihost` exits with *"embedded terminal unavailable: libghostty-vt not found"*.
The version must match `LIBGHOSTTY_VERSION` in `puikit/_ghostty.py` (currently **1.0.1**):

- macOS: `ghostty-vt-1.0.1.xcframework.zip` → static universal `libghostty-vt.a`, linked
  into `libghostty-vt.dylib` with the system clang (needs Xcode Command Line Tools)
- Windows: `ghostty-vt-1.0.1-x86_64-windows-gnu.zip` → `ghostty-vt.dll` as is
- Linux: no binary published (build from source with zig); not needed for the target
  platforms, so on Linux only the unit tests run.

`python -m tuihost.fetch_libghostty` (console script `tuihost-fetch-libghostty`) installs
it. Adapted from PuiKit's `scripts/fetch_libghostty.py` (MIT), which is not in the wheel
and defaults to a *checkout's* `puikit/_bin/`. Ours:

| Use | Command |
| --- | --- |
| Dev setup / build machine with internet | `python -m tuihost.fetch_libghostty` |
| Test machine without internet: install from a carried zip | `python -m tuihost.fetch_libghostty --zip ghostty-vt-1.0.1-….zip` |
| Prepare an offline bundle (any OS) | `python -m tuihost.fetch_libghostty --download-only DIR --target all` |
| Packaging into another directory | `… --dest build/…/puikit/_bin` (and `--target` when cross-staging Windows) |

- Version: `LIBGHOSTTY_VERSION` from the *installed* `puikit/_ghostty.py` (read without
  importing PuiKit); `--version` overrides.
- Every download and every `--zip` is checked against the SHA-256 in `PINS` (copied from
  PuiKit; a new libghostty version needs a new row).
- macOS links the xcframework's static `.a` into a universal `.dylib` with `clang`
  (needs Xcode CLT, also on an offline build machine); Windows just extracts the DLL.
- After a native install it loads the library and checks the version it reports;
  already-installed matching versions are left alone (`--force` reinstalls).
- `tuihost` prints this command when the library is missing.

PuiKit's `scripts/fetch_fonts.py` is only needed for a PuiKit source checkout (the wheel
already has the fonts).

### Developer setup (macOS / Windows)

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m tuihost.fetch_libghostty
.venv/bin/python -m pytest
.venv/bin/python -m tuihost
```

---

## Packaging

**Model (decided): one app per tool.** Each TUI repo builds its own desktop app
(`My TUI.app`, a `my-tui` installer, …) with tuihost, PuiKit and libghostty-vt
bundled in. tuihost stays a separate package the TUI depends on (`gui` extra); users
install one thing per tool, and each app has its own name, icon, Dock/Taskbar entry
and remembered window settings.

### Single executable: `tuihost.bundle`

The compiled app is both the host window and the TUI it hosts:

```python
# my_tui/gui.py — the script Nuitka compiles
from my_tui.__main__ import main
from tuihost import bundle

bundle.run(main, title="My TUI", cols=160, rows=48)
```

1. Launched normally: opens the host window and runs **itself** again inside the
   embedded terminal with `TUIHOST_CHILD=1`.
2. That child sees the marker, removes it from its environment (so programs the TUI
   starts don't inherit it) and calls `main()`.
3. `TUIHOST_DISABLE=1`, or a platform with no native GUI backend (Linux), calls `main()`
   directly in the current terminal; `TUIHOST_BACKEND` overrides the backend (testing).
   If libghostty-vt is missing it falls back to the current terminal when there is one,
   else exits 2.

Relaunch command: compiled, the binary itself — `__compiled__.original_argv0`
(onefile) or `__compiled__.process_exe`, falling back to `sys.argv[0]`. **Not**
`sys.executable`, which Nuitka points at a non-existent `python` beside the binary.
From source, `sys.orig_argv` (interpreter, flags, script or `-m module`). Nuitka's
fork-bomb guard only reacts to `-c`/`-m` arguments, which the relaunch never passes.
Verified with a compiled build on Linux (binary relaunches itself and the child runs
`main()`). **Verified on macOS (Tahoe):** a test application's `.app` starts from Finder, with
the TUI and all macOS integration working.

### Build: `tuihost.build`

```sh
python -m tuihost.build my_tui/gui.py --name "My TUI" --package my_tui \
    --version 2.0.9 [--icon my-tui.icns|my-tui.ico] [--bundle-id com.example.my-tui] \
    [--macos-min 15.0] [--keep-cjk-fonts] [--output-dir dist] \
    [--windows-console-mode hide] [--no-notices] [--notices-allow-missing] \
    [--no-bundle-check] \
    [--macos-sign-identity ID [--macos-notarize ...]] [--windows-sign-pfx FILE] \
    [--dry-run] [-- <nuitka options>]
```

Requires `pip install "tuihost[build]"` (Nuitka only: `ordered-set` is optional and
`zstandard` is only used by onefile mode, which we don't use) and libghostty-vt in the
installed PuiKit (`python -m tuihost.fetch_libghostty`). Fails early, with a clear
message, if Nuitka is missing.

| | macOS | Windows | Linux |
| --- | --- | --- | --- |
| Nuitka mode | `--mode=app` (app bundle) | `--mode=standalone` | `--mode=standalone` (test only) |
| Output | `<dir>/<Name>.app` | `<dir>/<slug>.dist/<slug>.exe` | `<dir>/<slug>.dist/<slug>` |
| Metadata | `--macos-app-name`, `--macos-signed-app-name` (bundle id), `--macos-app-version`, `--macos-app-icon`, `--macos-app-macos-min-version` | `--product-name`, `--product-version`/`--file-version` (numeric prefix of `--version`), `--windows-icon-from-ico`, `--windows-console-mode` | — |

macOS also gets `--noinclude-custom-mode=objc:bytecode` and `PyObjCTools:bytecode`:
PyObjC's zero-argument `objc.super()` (e.g. `PyObjCTools.AppHelper.callAfter`, which
PuiKit's `call_on_main_thread` uses) finds `self` by inspecting the caller's frame, and
Nuitka-compiled functions have none, so a compiled build fails at the first render with
`RuntimeError: super(): arg[0] deleted` (seen on Python 3.13 and 3.15). Keeping these
packages as bytecode restores normal frames.

#### What is left out of the app

| Left out | Why | Saving |
| --- | --- | --- |
| PuiKit's terminal and web backends (`curses_backend`, `vt_backend`, `_vt*`, `_textgrid`, `_terminal_graphics`, `web_backend`, `_web_server`) and the web client data | The bundle hosts with the native GUI backend, or runs the TUI itself in a terminal | small |
| Other platform's backend (Windows modules on macOS: `windows_backend`, `_win32_*`, `_d3d_shader`; PyObjC and macOS modules on Windows) | Never imported on that platform | small |
| Pillow (`PIL`), and numpy on macOS | Only the terminal backends' inline images use Pillow; macOS decodes images with ImageIO | ~7 MB |
| Noto CJK fonts (`puikit/fonts/*CJK*`; `--keep-cjk-fonts` keeps them) | Optional in PuiKit; the OS's CJK fallback is used | 32 MB |
| pytest / setuptools (`--noinclude-{pytest,setuptools}-mode=nofollow`) | Not runtime dependencies | varies |

Measured on a test application (python.org Python 3.15, offline wheelhouse build): **176 MB → 121.2 MB**, all features working.

Exclusions use `--nofollow-import-to` / `--noinclude-data-files`. A static scan confirms
none of the excluded modules is imported at module level on the macOS path (PuiKit,
`macos_backend`, `TerminalView`, `MessageBox`: 223 modules); they are only imported
inside functions the hosted app never calls. Nuitka's `--report` is written to
`<output-dir>/compilation-report.xml` (what was included and why), and the build prints
the app's size.

#### Minimum macOS (default 15.0)

`--macos-min` sets `LSMinimumSystemVersion`, but **that alone does not make the app
run there**: Nuitka compiles for the deployment target of the *Python interpreter*
(`detectBinaryMinMacOS(sys.executable)`), and every bundled binary (Python, PyObjC,
cryptography, libghostty-vt at 13.0, …) carries its own minimum. So the build:

1. refuses to start if the interpreter's `MACOSX_DEPLOYMENT_TARGET` is newer than
   `--macos-min` — a Homebrew Python is built for the host macOS (26 on Tahoe); python.org
   installer builds target 10.13/11.0, so use those;
2. after the build, reads the minimum of every Mach-O file in the bundle
   (`otool -arch all -l`: `LC_BUILD_VERSION minos` / `LC_VERSION_MIN_MACOSX`) and fails,
   listing them, if any needs a newer macOS.

#### Self-contained check (macOS)

The same `otool -l` listing is then checked for libraries loaded from outside the app:
a `.so`/`.dylib` from a wheel or the interpreter that still names
`/Library/Frameworks/Python.framework`, `/opt/homebrew` or `/usr/local` works on the
build Mac and fails, or loads different code, on a tester's. Each `LC_LOAD_DYLIB`,
`LC_LOAD_WEAK_DYLIB` and `LC_REEXPORT_DYLIB` is resolved as dyld would (`@rpath` through
the binary's `LC_RPATH`s, `@loader_path`, `@executable_path` = `Contents/MacOS`).
macOS's own `/usr/lib/` and `/System/` are fine, and so is a weak dependency that isn't
there. Anything resolving outside the app, or nowhere, is listed and **stops the build**
(`--no-bundle-check` to build anyway). Not reported: a library's own install name
(`LC_ID_DYLIB`, which `otool -L` lists first) and a stale `LC_RPATH` nothing resolves
through. The idea comes from an MIT-licensed bundle checker; found
real build-machine references on the first manual run.

The usual cause is a dependency pip **compiled on the build Mac** because no wheel of
the chosen release matched the interpreter: cryptography's Rust build (`openssl-sys`)
then finds Homebrew's OpenSSL by itself, without any environment variable, even under a
python.org Python. Seen with cryptography (`_rust.abi3t-darwin.so` linking
`/opt/homebrew/opt/openssl@3`); `pip install --force-reinstall --only-binary=:all:
cryptography` fixed it (the official wheels link OpenSSL statically). `tuihost.wheelhouse`
and the template build scripts pass `--prefer-binary`, so pip takes the newest release
*with* a wheel rather than compiling a newer sdist.

#### Always included

`--include-package-data=puikit` (Noto fonts) and each `--package`;
`--include-data-files=<installed puikit/_bin/lib>=puikit/_bin/<lib>`, where PuiKit
looks for it (`__file__`-relative, so standalone layouts work). If Nuitka drops the
library (it may treat a `.dylib` as a DLL rather than data), the build copies it in and
re-signs the bundle ad hoc (see *Signing*). `--output-folder-name` names the `.app`/`.dist` (Nuitka
would otherwise use the script name, e.g. `gui.dist`). `--assume-yes-for-downloads`
lets Nuitka fetch its Windows toolchain unattended (pre-seed it on an offline machine).

#### Dependency check and third-party notices

Before Nuitka runs (also with `--dry-run`), `tuihost.deps` is run by the build
interpreter (`--python`) and resolves, from the installed metadata, the runtime closure
of the app's distributions (`--package` mapped to its distribution, e.g. `my_tui` →
`my-tui`) and tuihost: environment markers evaluated for this machine, extras-only
dependencies left out, and distributions whose every top-level module is excluded from
the build (`NOFOLLOW`: Pillow and numpy on macOS, PyObjC on Windows) left out too. The
app and tuihost are first-party: built from source, so they can be editable or local.

**The build stops** when the venv would ship something no one released or the wrong
version:

- a third-party distribution installed editable, from a local path or VCS URL (PEP 610
  `direct_url.json`), e.g. a PuiKit checkout with uncommitted edits.
  `TUIHOST_ALLOW_LOCAL=puikit` (comma-separated names) lets it through, with a warning,
  for a development build;
- an installed version outside a requirement on it, e.g. puikit 1.37 under tuihost's
  `puikit>=1.36,<1.37` (an allowed editable install is not version-checked: its metadata
  keeps the version from `pip install -e` time);
- `--package` not installed in the venv (its dependencies would be unknown), or a
  required distribution missing.

Then `<output-dir>/THIRD_PARTY_NOTICES.txt` is written by `tuihost.notices` and bundled
(`--include-data-files`: `Contents/MacOS/` on macOS, next to the exe elsewhere). It
lists every third-party distribution of the closure with its license text, plus the
Python interpreter Nuitka embeds (its `LICENSE.txt`), libghostty-vt (Ghostty's MIT
license, in `tuihost/licenses/`: the release zips don't carry it) and PuiKit's Noto
fonts (`OFL.txt`; `OFL-CJK.txt` with `--keep-cjk-fonts`), when bundled. Text comes
from `License-File`/`licenses/` in the dist-info, else a license-looking file there,
else an editable install's checkout, else a same-family sibling (the PyObjC
frameworks), else the standard MIT/ISC/BSD text a distribution declares. **A component
still without text stops the build**; `--notices-allow-missing` leaves it out with a
warning, `--no-notices` skips the file. The notices list the closure, a superset of what
Nuitka actually compiles in (a dependency nothing imports is listed but not bundled).

Both were adapted from an MIT-licensed bundle tooling set (a dependency collector and a
notices generator). Its other job, copying the
closure's files into the bundle, is not needed: Nuitka follows imports and compiles in
only what is reached, which is already finer than whole distributions.

### Per-TUI repo (the "build application")

- `my_tui/gui.py` (above); falls back to `main()` if tuihost isn't installed.
- `pyproject.toml`: `gui = ["tuihost>=0.1.0"]` extra; console script `my-tui-gui`.
- `build_macos.sh` / `build_windows.ps1`: copied from `tuihost/script_templates/`
  (`python -m tuihost.templates`) and edited for the app (name, package, entry, icon).
  They create a venv, install tuihost from PyPI (or from a `WHEELHOUSE`, offline),
  install libghostty-vt (`GHOSTTY_ZIP`, the wheelhouse, or a download), run
  `tuihost.build` with `PYTHONPATH` at the source tree, and pass signing settings
  through environment variables.
- Nothing per-app for the dependency check and notices: they come with tuihost. The
  build venv must have the app installed (`pip install -e .`, as the templates do)
  and PuiKit from an index or wheelhouse.
- Windows: an installer (MSIX, Inno Setup) is not made yet.

### Open: Windows console mode (spike on Windows)

The one executable is also the TUI run under ConPTY, so it must be a **console**
program: a GUI-subsystem child gets no console from the pseudoconsole and the TUI has
no stdin/stdout. Default `--windows-console-mode=hide` (console subsystem; a console
created by an Explorer launch is hidden, likely a brief flash). **Not verified on
Windows.** Test:
1. `hide`: does the host start cleanly from Explorer, and does the TUI run in it?
2. If the flash is unacceptable: the host could detach (`FreeConsole`) at startup, or
   fall back to two executables (GUI host + console TUI) — two Nuitka builds.

### Offline builds: wheelhouse

With internet access the templates need nothing more than PyPI. Without it, build a
wheelhouse on a machine with internet and the *same OS, architecture and Python
version* as the build machine:

```sh
python -m tuihost.wheelhouse ~/wheelhouse --app ~/repos/my-tui [--app …]
```

It runs `pip wheel` for tuihost (`[build]`, so Nuitka; from the checkout tuihost runs
from, else from the package index), each app and their dependencies, plus
pip/setuptools/wheel (to install source checkouts with `--no-build-isolation`), and
saves the libghostty-vt zip(s) under `ghostty/` (`--ghostty-target all` for every
platform). Then `WHEELHOUSE=~/wheelhouse ./build_macos.sh` uses
`pip --no-index --find-links` only.

On macOS Nuitka needs no downloads (it uses the system clang). On Windows it fetches
MinGW64/ccache on first use; that cache must be carried to an offline machine separately.

### Signing

`tuihost.signing` builds the command lines; `tuihost.build` runs them after the checks.

**macOS.** Default: ad-hoc (`codesign --sign -`): runs on the building Mac only,
Gatekeeper blocks it elsewhere. With `--macos-sign-identity "Developer ID Application:
Name (TEAMID)"` (or `TUIHOST_MACOS_SIGN_IDENTITY`) every Mach-O file is signed,
deepest first, then the bundle, with the hardened runtime, a secure timestamp and
entitlements (`--macos-entitlements`, default: `allow-unsigned-executable-memory` for
libffi closures and `disable-library-validation`). `--macos-notarize` then zips the
app (`ditto`), runs `xcrun notarytool submit --wait`, staples (`xcrun stapler staple`)
and validates. Credentials: a keychain profile (`--macos-keychain-profile`, created
once with `xcrun notarytool store-credentials`; recommended), or `--macos-apple-id` +
`--macos-team-id` with the app-specific password in `TUIHOST_NOTARY_PASSWORD`
(notarytool takes it as an argument, so it is visible in the process list while it
runs, and hidden in the build's own output). Needs a paid Apple Developer Program
membership. The entitlements and the notarization flow are **not verified** against
a real Developer ID.

**Windows.** Default: unsigned (SmartScreen warns on other PCs). `--windows-sign-pfx`
(password in `TUIHOST_WINDOWS_SIGN_PASSWORD`), `--windows-sign-thumbprint` (certificate in
the store or on a hardware token) or raw `--windows-sign-args` (e.g. Azure Trusted
Signing's `/dlib`) sign the `.exe` with `signtool sign /fd SHA256` plus a timestamp
(`--windows-timestamp-url`) and verify it. **Not verified** on Windows. Options: an
OV/EV code-signing certificate from a CA (since 2023 the key must be on a hardware
token or HSM; EV builds SmartScreen reputation immediately); Azure Trusted Signing or
SignPath (cloud services); an MSIX package signed with a certificate the user's PCs
trust (an enterprise CA, or a self-signed one installed on them) for internal use.

---

## Development & test workflow

Machines to test on (macOS, Windows) may have no internet or repository access. Code
is developed elsewhere, copied over, then tested. Consequences:

- **Test locally what doesn't need a GUI:** `HostConfig`/CLI parsing, child argv/env
  construction, signing command construction and lifecycle logic, using PuiKit's
  `MemoryBackend` (runs on Linux).
- **Offline bundle**, one per target platform, containing:
  - the source of the application(s) under test;
  - a wheelhouse from `python -m tuihost.wheelhouse` (see above), made on a machine of
    the same OS/architecture/Python;
  - the libghostty-vt release zips from
    `python -m tuihost.fetch_libghostty --download-only bundle/ghostty --target all`
    (any OS); `--zip` installs them, SHA-256-checked (the macOS link runs there, with
    Xcode CLT). The Noto fonts come with the PuiKit wheel.
- **Nuitka downloads on first use:** on Windows it fetches MinGW64/ccache/Dependency Walker,
  and on macOS it needs Xcode Command Line Tools. Pre-install these or copy Nuitka's
  download cache; alternatively, build elsewhere/CI and copy only the built artefacts.
- **Smoke checklist** (manual): launch; title follows the program; menu Copy/Paste and
  About; zoom in/out/reset by menu and keys; resize; size, position and font restored on
  relaunch; mouse click/scroll/hover in Textual; Quit closes child; child exit closes
  window; several test applications.
- **Release:** bump `__version__` in `tuihost/__init__.py`, commit, run
  `python scripts/release_preflight.py X.Y.Z`, tag `vX.Y.Z`, then
  `python -m build && twine check --strict dist/* && twine upload dist/*`.

---

## Alternatives considered

| Option | Framework-agnostic | Effort | Verdict |
| --- | --- | --- | --- |
| PuiKit `TerminalView` host | Yes | Low–Med | **Chosen** |
| pywebview + xterm.js + own PTY | Yes | Med | Fallback if spike fails |
| textual-serve + pywebview | No (Textual only) | Low | Rejected: framework-locked |
| Own toolkit on libghostty-vt | Yes | Very high | Rejected: duplicates PuiKit |
| Bundle/launch a third-party terminal | Yes | Low | Rejected: no Dock/Taskbar integration |
| Migrate the hosted TUIs to PuiKit | n/a | High | Rejected: full rewrite, different look and feel |
| ghostty-textual + pyghostty | No (Textual only) | High | Rejected (re-evaluated after macOS release): no Windows support; a Textual widget with no native windows, menu or Dock, so the GUI layer would still have to be written |

---

## Plan

1. **Spike — done (passed):** three Textual test applications run correctly inside
   `TerminalView`, which confirms the host should stay generic.
2. **Host package — done:** CLI, `HostConfig`, window, lifecycle, mouse fix, menu,
   shortcuts, font zoom, title following, remembered frame/font, libghostty fetcher;
   tests on `MemoryBackend`.
3. **Packaging — macOS done:** one app per tool; `tuihost.bundle` (single executable),
   `tuihost.build` (Nuitka, exclusions, minimum macOS 15 check, signing),
   `tuihost.wheelhouse` (offline), template build scripts. Next: Windows console-mode
   spike + installer, verifying signing with real certificates.
4. **Adoption:** build scripts and a README section in each TUI repo.
5. **Hardening:** CI matrix (macOS arm64/x86_64, Windows x64) with a launch smoke test;
   pin PuiKit and libghostty-vt.

---

## Risks

| Risk | Mitigation |
| --- | --- |
| `TerminalView` / `_ghostty.py` are labelled "prototype" (e.g. no bracketed paste yet) | Spike passed with three apps; report/contribute upstream |
| Test machines have no internet/repo access | Offline bundle (wheelhouse + libghostty + Nuitka caches); see above |
| Single upstream maintainer | Pin version; MIT allows vendoring the pinned release if needed |
| libghostty-vt C ABI changes | Pin to PuiKit's `LIBGHOSTTY_VERSION` (1.0.1); PuiKit checks library version compatibility |
| Windows ConPTY / console-subsystem packaging | Resolve in spike; two-exe fallback |
| Gatekeeper / SmartScreen warnings | Code signing and notarization (see *Signing*) |

---

## Open questions

- Target OS/architectures (macOS arm64 only? Windows ARM64?).
- Windows: does a single console-mode (`hide`) executable work, or are two needed?
  (spike; see Packaging)
- Signing: which Windows route (certificate, cloud service, MSIX)?
- ~~One host per app or a shared launcher?~~ Decided: one app per tool.

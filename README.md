# TUI Host

Runs any TUI (Textual, PuiKit, curses, …) — or a shell — in a native window with an
embedded terminal (PuiKit `TerminalView` + libghostty-vt), so it gets a Dock/Taskbar
presence like a desktop app. It can also package a TUI as a standalone macOS app or
Windows executable.

TUI Host uses Nuitka to compile the Python code and create the executables for packaging
and distribution.

> Status: alpha. macOS is tested; Windows support (host, build and signing) is
> **experimental and not verified on real hardware**.

**Terminology.** Two places are used throughout:

- **tuihost** — where TUI Host is installed (`pip install tuihost`), or its source
  repository when developing TUI Host itself.
- **build application** — the repository of *your* TUI (the program you want to ship as
  an app). Packaging steps run there, with tuihost installed in its build environment.

## 1. Run a TUI in a native window

*Where: any environment with tuihost installed.*

```sh
pip install tuihost
python -m tuihost.fetch_libghostty     # macOS / Windows: installs libghostty-vt into PuiKit's _bin/

tuihost                                # your shell in a native window
tuihost --title "My TUI" -- my-tui     # a TUI
tuihost --help                         # all options
```

Several sessions in one app: *File ▸ New Window* (Cmd+N / Ctrl+Shift+N) starts another
instance of the program, *New Shell Window* (Cmd+T / Ctrl+Shift+T) a shell. Closing a
window or quitting asks while something still runs.

## 2. Package a TUI as a desktop app

### 2.1 Add a GUI entry script

*Where: build application.*

```python
# my_tui/gui.py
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

### 2.2 Build with the template scripts (recommended)

*Where: first command anywhere tuihost is installed; the rest in the build application.*

```sh
pip install tuihost
python -m tuihost.templates all .      # or: tuihost-templates all .
# copies build_macos.sh and build_windows.ps1 into the current directory
```

Edit the "Application" block at the top of the script (name, package, entry script,
bundle id, icon), then run it **in the build application** on the target OS:

```sh
./build_macos.sh                       # macOS  -> dist-macos/My TUI.app
.\build_windows.ps1                    # Windows (PowerShell) -> dist-windows\…
```

The scripts create a build venv, install tuihost (`tuihost[build]`) from PyPI, install
your application, install libghostty-vt, and run `tuihost.build`. They contain no
project-specific code, so keep them in the application's repository.

Settings (environment variables):

| Variable | Script | Meaning |
| --- | --- | --- |
| `PYTHON` | both | Interpreter for the build venv. On macOS use a python.org build |
| `MACOS_MIN` | macOS | Oldest macOS supported (default 15.0), checked after the build |
| `GHOSTTY_ZIP` | both | libghostty-vt release zip (default: wheelhouse, else download) |
| `TUIHOST_VERSION` | both | tuihost requirement, e.g. `tuihost==0.2.0` |
| `WHEELHOUSE` | both | Offline build, see section 4 |
| `SIGN_IDENTITY`, `NOTARIZE`, `NOTARY_*`, `ENTITLEMENTS` | macOS | Signing, see 3.1 |
| `SIGN_PFX`, `SIGN_PASSWORD`, `SIGN_THUMBPRINT`, `SIGNTOOL` | Windows | Signing, see 3.2 |

### 2.3 Build by hand

*Where: build application, in a venv.*

```sh
pip install "tuihost[build]" -e .          # Nuitka + the application
python -m tuihost.fetch_libghostty
python -m tuihost.build my_tui/gui.py --name "My TUI" --package my_tui --version 1.0
```

Result: macOS → `dist/My TUI.app`; Windows → standalone folder.

Use a python.org Python on macOS: the build checks every binary against `--macos-min`
(default 15.0), and a Homebrew Python targets the macOS it was built on. It also fails
if a binary in the app loads a library from outside it (e.g. from `/opt/homebrew`), which
would break the app on other Macs (`--no-bundle-check` to build anyway).

Every app ships a `THIRD_PARTY_NOTICES.txt` with the license of everything it bundles;
a component without license text stops the build (`--notices-allow-missing`,
`--no-notices`). The build also stops if a dependency in the venv is not from a package
index (e.g. an editable local checkout) or outside a requirement on it; for a
development build, `TUIHOST_ALLOW_LOCAL=<name>` lets a named one through.

## 3. Code signing

*Where: build application (the options are passed through the template scripts, or to
`python -m tuihost.build`).* Linux builds are not signed.

### 3.1 macOS

Default: **ad-hoc** signing. The app runs on the Mac that built it; Gatekeeper blocks
it elsewhere.

For distribution you need a paid Apple Developer Program membership and a
"Developer ID Application" certificate in the keychain. Then:

```sh
SIGN_IDENTITY="Developer ID Application: Name (TEAMID)" ./build_macos.sh          # signed
SIGN_IDENTITY="…" NOTARIZE=1 NOTARY_PROFILE=my-profile ./build_macos.sh          # + notarized
```

Create the keychain profile once with
`xcrun notarytool store-credentials my-profile` (recommended). Alternatively set
`NOTARY_APPLE_ID`, `NOTARY_TEAM_ID` and `NOTARY_PASSWORD` (an app-specific password).
`notarytool` only accepts the password as an argument, so it is briefly visible in the
process list (it is redacted from the build output); prefer the profile on shared machines.

The same with `tuihost.build`: `--macos-sign-identity`, `--macos-notarize`,
`--macos-keychain-profile` or `--macos-apple-id` + `--macos-team-id`,
`--macos-entitlements`. Signing is inside-out with the hardened runtime and a secure
timestamp; notarization submits, waits, staples and validates. Defaults can also come
from `TUIHOST_MACOS_SIGN_IDENTITY`, `TUIHOST_NOTARY_PROFILE`, `TUIHOST_NOTARY_APPLE_ID`,
`TUIHOST_NOTARY_TEAM_ID`, `TUIHOST_NOTARY_PASSWORD`. The Developer ID/notarization
path has not been exercised against a real account yet.

### 3.2 Windows (experimental)

Default: unsigned (SmartScreen warns on other PCs). Authenticode signing uses
`signtool` (Windows SDK), with a PFX file or a certificate in the store/on a token:

```powershell
$env:SIGN_PFX = "C:\certs\mycert.pfx"; $env:SIGN_PASSWORD = "…"; .\build_windows.ps1
python -m tuihost.build … --windows-sign-thumbprint <sha1>
```

`tuihost.build` options: `--windows-sign-pfx`, `--windows-sign-thumbprint`,
`--windows-timestamp-url`, `--signtool`, and `--windows-sign-args` (raw extra signtool
arguments, e.g. for a cloud signing service; it takes the rest of the command line, so
put it **last**). The PFX password comes from `TUIHOST_WINDOWS_SIGN_PASSWORD`; like
notarytool, signtool takes it as an argument.

Certificate options (cost and effort vary; check current prices and rules):

- An OV or EV code-signing certificate from a certificate authority. Since 2023 the key
  must live on a hardware token or HSM. EV gives immediate SmartScreen reputation.
- A cloud signing service (Azure Trusted Signing, SignPath, …), via `--windows-sign-args`.
- For internal use: an MSIX package signed with a certificate your PCs trust (enterprise
  CA, or a self-signed one installed on them). tuihost does not make MSIX packages yet.

## 4. Without internet access

*Where: step 1 on a machine with internet and the same OS, architecture and Python as the
build machine; step 2 on the build machine, in the build application.*

```sh
python -m tuihost.wheelhouse ~/wheelhouse --app ~/repos/my-tui         # 1. online machine
WHEELHOUSE=~/wheelhouse ./build_macos.sh                              # 2. build machine
```

Or by hand:

```sh
pip install --no-index --find-links ~/wheelhouse "tuihost[build]"
python -m tuihost.fetch_libghostty --zip ~/wheelhouse/ghostty/ghostty-vt-*.zip
```

On Windows Nuitka downloads MinGW64/ccache on first use; carry its cache over separately.

## 5. Developing and releasing tuihost

*Where: the tuihost source repository.*

```sh
pip install -e ".[dev]"
python -m tuihost.fetch_libghostty
python -m pytest -q

# release: bump __version__ in tuihost/__init__.py, commit, then
python scripts/release_preflight.py X.Y.Z
git tag vX.Y.Z
python -m build && twine check --strict dist/* && twine upload dist/*
```

## Security notes

- libghostty-vt downloads are pinned and SHA-256-verified.
- The hosted program gets the window's environment; run only programs you trust.
- Signing passwords are read from environment variables, never stored by tuihost.

More details: [design document](https://github.com/gomesjj/tuihost/blob/main/docs/design/embedded-terminal-host.md).

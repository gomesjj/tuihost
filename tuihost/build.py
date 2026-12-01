"""Build a hosted TUI into a desktop app with Nuitka.

    python -m tuihost.build f5_browser/gui.py --name "F5 Browser" \\
        --package f5_browser --icon assets/f5-browser.icns --version 2.0.9

macOS: ``<output>/<Name>.app`` (Nuitka ``--mode=app``: an app bundle).
Windows: ``<output>/<slug>.dist/<slug>.exe`` (standalone folder, for an installer).
Linux: a standalone folder, for testing the build only (no GUI host there).

``ENTRY`` is the TUI's GUI entry script, the one calling ``tuihost.bundle.run``.
libghostty-vt is taken from the installed ``puikit/_bin/`` (see
``python -m tuihost.fetch_libghostty``) and placed at ``puikit/_bin/`` inside
the app, where PuiKit looks for it. Arguments after ``--`` go to Nuitka as is.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys

from .fetch_libghostty import host_target, library_name, puikit_dir

#: Windows console mode: the one executable is also the TUI run under ConPTY,
#: so it must be a console program; "hide" hides the console a GUI launch
#: creates. To be confirmed on Windows (see the design doc).
DEFAULT_WINDOWS_CONSOLE_MODE = "hide"

#: Packages kept as bytecode instead of compiled. PyObjC's ``objc.super()``
#: (zero-argument, e.g. in PyObjCTools.AppHelper, used by PuiKit's
#: call_on_main_thread) finds ``self`` by inspecting the caller's frame, which
#: compiled functions don't provide: "RuntimeError: super(): arg[0] deleted".
MACOS_BYTECODE_PACKAGES = ("objc", "PyObjCTools")


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "app"


def numeric_version(version: str) -> str | None:
    """Leading ``2.0.9`` part for Windows version resources (up to 4 numbers)."""
    match = re.match(r"\d+(?:\.\d+){0,3}", version)
    return match.group(0) if match else None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m tuihost.build",
                                description=__doc__.split("\n\n")[0])
    p.add_argument("entry", help="GUI entry script (calls tuihost.bundle.run)")
    p.add_argument("--name", required=True, help='app name, e.g. "F5 Browser"')
    p.add_argument("--package", action="append", default=[],
                   help="package whose data files to include (repeatable)")
    p.add_argument("--icon", help="app icon (.icns on macOS, .ico on Windows)")
    p.add_argument("--version", default="1.0", help="app version (default: %(default)s)")
    p.add_argument("--bundle-id", help="macOS bundle id (default: com.tuihost.<slug>)")
    p.add_argument("--output-dir", default="dist", help="default: %(default)s")
    p.add_argument("--windows-console-mode", default=DEFAULT_WINDOWS_CONSOLE_MODE,
                   choices=("force", "disable", "attach", "hide"))
    p.add_argument("--python", default=sys.executable,
                   help="Python with Nuitka and the app installed (default: this one)")
    p.add_argument("--dry-run", action="store_true", help="print the Nuitka command only")
    return p


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Options, with everything after ``--`` kept as extra Nuitka options."""
    argv = list(sys.argv[1:] if argv is None else argv)
    extra: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, extra = argv[:i], argv[i + 1:]
    args = build_parser().parse_args(argv)
    args.nuitka_args = extra
    return args


def nuitka_command(args: argparse.Namespace, platform: str, ghostty_lib: str | None) -> list[str]:
    name_slug = slug(args.name)
    cmd = [args.python, "-m", "nuitka",
           "--mode=app" if platform == "macos" else "--mode=standalone",
           "--assume-yes-for-downloads",
           f"--output-dir={args.output_dir}",
           f"--output-filename={name_slug}",
           f"--output-folder-name={args.name if platform == 'macos' else name_slug}",
           "--include-package-data=puikit"]
    cmd += [f"--include-package-data={pkg}" for pkg in args.package]
    if ghostty_lib:
        lib = os.path.basename(ghostty_lib)
        cmd.append(f"--include-data-files={ghostty_lib}=puikit/_bin/{lib}")
    if platform == "macos":
        cmd += [f"--noinclude-custom-mode={pkg}:bytecode" for pkg in MACOS_BYTECODE_PACKAGES]
        cmd += [f"--macos-app-name={args.name}",
                f"--macos-signed-app-name={args.bundle_id or 'com.tuihost.' + name_slug}",
                f"--macos-app-version={args.version}"]
        if args.icon:
            cmd.append(f"--macos-app-icon={args.icon}")
    elif platform.startswith("windows"):
        cmd += [f"--windows-console-mode={args.windows_console_mode}",
                f"--product-name={args.name}"]
        number = numeric_version(args.version)
        if number:
            cmd += [f"--product-version={number}", f"--file-version={number}"]
        if args.icon:
            cmd.append(f"--windows-icon-from-ico={args.icon}")
    return [*cmd, *args.nuitka_args, args.entry]


def app_path(args: argparse.Namespace, platform: str) -> str:
    """Where Nuitka puts the app (``--output-folder-name``)."""
    if platform == "macos":
        return os.path.join(args.output_dir, f"{args.name}.app")
    return os.path.join(args.output_dir, f"{slug(args.name)}.dist")


def lib_dir_in_app(app: str, platform: str) -> str:
    if platform == "macos":
        return os.path.join(app, "Contents", "MacOS", "puikit", "_bin")
    return os.path.join(app, "puikit", "_bin")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    platform = host_target() or "linux"
    ghostty_lib = None
    if platform != "linux":
        ghostty_lib = os.path.join(puikit_dir(), "_bin", library_name(platform))
        if not os.path.exists(ghostty_lib):
            raise SystemExit(f"{ghostty_lib} not found; run: python -m tuihost.fetch_libghostty")
    else:
        print("note: Linux build is for testing only (no libghostty-vt, no GUI host)")

    probe = subprocess.run([args.python, "-c", "import nuitka"], capture_output=True)
    if probe.returncode != 0:
        raise SystemExit(f"Nuitka is not installed for {args.python}; "
                         'run: pip install "tuihost[build]"  (or: pip install nuitka ordered-set zstandard)')

    cmd = nuitka_command(args, platform, ghostty_lib)
    print(" ".join(f'"{c}"' if " " in c else c for c in cmd))
    if args.dry_run:
        return 0
    subprocess.run(cmd, check=True)

    app = app_path(args, platform)
    if not os.path.isdir(app):
        raise SystemExit(f"Nuitka finished but {app} was not found")
    if ghostty_lib:
        lib_dir = lib_dir_in_app(app, platform)
        target = os.path.join(lib_dir, os.path.basename(ghostty_lib))
        if not os.path.exists(target):
            # Nuitka may treat the library as a DLL rather than a data file.
            os.makedirs(lib_dir, exist_ok=True)
            shutil.copy2(ghostty_lib, target)
            print(f"copied {ghostty_lib} -> {target}")
            if platform == "macos":
                subprocess.run(["codesign", "--force", "--deep", "--sign", "-", app], check=True)
    print(f"built {app}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

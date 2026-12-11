"""Build a hosted TUI into a desktop app with Nuitka.

    python -m tuihost.build my_tui/gui.py --name "My TUI" \\
        --package my_tui --icon assets/my-tui.icns --version 2.0.9

macOS: ``<output>/<Name>.app`` (Nuitka ``--mode=app``: an app bundle).
Windows: ``<output>/<slug>.dist/<slug>.exe`` (standalone folder, for an installer).
Linux: a standalone folder, for testing the build only (no GUI host there).

``ENTRY`` is the TUI's GUI entry script, the one calling ``tuihost.bundle.run``.
libghostty-vt is taken from the installed ``puikit/_bin/`` (see
``python -m tuihost.fetch_libghostty``) and placed at ``puikit/_bin/`` inside
the app, where PuiKit looks for it. Arguments after ``--`` go to Nuitka as is.

Before Nuitka runs, the build venv is checked (:mod:`tuihost.deps`): a
third-party distribution not from a package index (an editable PuiKit
checkout, say), or at a version outside a requirement on it, stops the build;
``TUIHOST_ALLOW_LOCAL=puikit`` lets a named one through for a development
build. Then ``THIRD_PARTY_NOTICES.txt`` (:mod:`tuihost.notices`) is written
from the app's dependency closure and bundled; a component without license
text (``--notices-allow-missing`` to leave it out).

Signing (:mod:`tuihost.signing`): macOS apps are signed ad hoc by default; with
``--macos-sign-identity`` (Developer ID) every binary is signed with the
hardened runtime, and ``--macos-notarize`` notarizes and staples. Windows apps
are unsigned unless a certificate is given (``--windows-sign-pfx`` ...).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

from . import deps, notices, signing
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

#: Default minimum macOS (Info.plist ``LSMinimumSystemVersion``; every binary
#: in the bundle is checked against it after the build).
DEFAULT_MACOS_MIN = "15.0"

#: PuiKit modules a hosted app never uses: the terminal and web backends (the
#: bundle hosts with the native GUI backend, or runs the TUI itself in a
#: terminal) and Pillow, which only the terminal backends' inline images use.
_PUIKIT_BACKENDS = "puikit.backends."
NOFOLLOW_COMMON = (
    *(_PUIKIT_BACKENDS + m for m in ("curses_backend", "vt_backend", "_vt", "_vt_input",
                                     "_vt_posix", "_textgrid", "_terminal_graphics",
                                     "web_backend", "_web_server")),
)
NOFOLLOW = {
    "macos": (*NOFOLLOW_COMMON, "PIL", "numpy",
              *(_PUIKIT_BACKENDS + m for m in ("windows_backend", "_win32_native",
                                               "_win32_dragdrop", "_win32_ime",
                                               "_win32_keys", "_win32_menu", "_d3d_shader"))),
    "windows": (*NOFOLLOW_COMMON, "PIL", "objc", "PyObjCTools", "AppKit", "Foundation",
                "Quartz",
                *(_PUIKIT_BACKENDS + m for m in ("macos_backend", "_macos_menu",
                                                 "_macos_image_loader", "_metal"))),
}
#: Data files left out: the web backend's client and the optional Noto CJK
#: faces (2 x 16 MB; the OS's own CJK fallback is used instead).
NOINCLUDE_DATA = ("puikit/backends/web/*",)
CJK_FONTS = "puikit/fonts/*CJK*"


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
    p.add_argument("--name", required=True, help='app name, e.g. "My TUI"')
    p.add_argument("--package", action="append", default=[],
                   help="package whose data files to include (repeatable)")
    p.add_argument("--icon", help="app icon (.icns on macOS, .ico on Windows)")
    p.add_argument("--version", default="1.0", help="app version (default: %(default)s)")
    p.add_argument("--bundle-id", help="macOS bundle id (default: com.tuihost.<slug>)")
    p.add_argument("--output-dir", default="dist", help="default: %(default)s")
    p.add_argument("--windows-console-mode", default=DEFAULT_WINDOWS_CONSOLE_MODE,
                   choices=("force", "disable", "attach", "hide"))
    p.add_argument("--macos-min", default=DEFAULT_MACOS_MIN,
                   help="minimum macOS version (default: %(default)s)")
    p.add_argument("--keep-cjk-fonts", action="store_true",
                   help="bundle PuiKit's Noto CJK fonts (+32 MB)")
    p.add_argument("--no-notices", action="store_true",
                   help=f"don't generate and bundle {notices.FILENAME}")
    p.add_argument("--notices-allow-missing", action="store_true",
                   help="leave out, with a warning, components without license text")
    p.add_argument("--no-bundle-check", action="store_true",
                   help="macOS: don't fail when a binary loads a library from outside the app")
    mac = p.add_argument_group("macOS signing",
                               "default: ad-hoc signature (runs on this Mac only)")
    mac.add_argument("--macos-sign-identity", metavar="IDENTITY",
                     help='"Developer ID Application: Name (TEAMID)" or its hash; signs every '
                          f"binary with the hardened runtime (env {signing.ENV_MACOS_IDENTITY})")
    mac.add_argument("--macos-entitlements", metavar="PLIST",
                     help="entitlements for the app (default: allow-unsigned-executable-memory, "
                          "disable-library-validation)")
    mac.add_argument("--macos-notarize", action="store_true",
                     help="submit the signed app to Apple and staple the ticket "
                          "(needs --macos-sign-identity and credentials)")
    mac.add_argument("--macos-keychain-profile", metavar="NAME",
                     help="notarytool keychain profile ('xcrun notarytool store-credentials'; "
                          f"env {signing.ENV_NOTARY_PROFILE})")
    mac.add_argument("--macos-apple-id", metavar="ID",
                     help=f"Apple ID for notarization (env {signing.ENV_NOTARY_APPLE_ID}); the "
                          f"app-specific password is read from ${signing.ENV_NOTARY_PASSWORD}")
    mac.add_argument("--macos-team-id", metavar="ID",
                     help=f"team id for notarization (env {signing.ENV_NOTARY_TEAM_ID})")
    win = p.add_argument_group("Windows signing", "default: unsigned (SmartScreen warns)")
    win.add_argument("--windows-sign-pfx", metavar="FILE",
                     help="Authenticode certificate (.pfx); its password is read from "
                          f"${signing.ENV_WINDOWS_PFX_PASSWORD} (env {signing.ENV_WINDOWS_PFX})")
    win.add_argument("--windows-sign-thumbprint", metavar="SHA1",
                     help="sign with a certificate in the Windows store / on a hardware token")
    win.add_argument("--windows-sign-args", nargs=argparse.REMAINDER, metavar="ARG",
                     help="extra signtool arguments (e.g. /dlib ... for a cloud signing "
                          "service); give last: takes all remaining arguments")
    win.add_argument("--windows-timestamp-url", default=signing.DEFAULT_TIMESTAMP_URL,
                     help="RFC 3161 timestamp server (default: %(default)s; empty: none)")
    win.add_argument("--signtool", default="signtool", metavar="PATH",
                     help="signtool.exe from the Windows SDK (default: from PATH)")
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


def nuitka_command(args: argparse.Namespace, platform: str, ghostty_lib: str | None,
                   notices_file: str | None = None) -> list[str]:
    name_slug = slug(args.name)
    cmd = [args.python, "-m", "nuitka",
           "--mode=app" if platform == "macos" else "--mode=onefile",
           "--assume-yes-for-downloads",
           f"--output-dir={args.output_dir}",
           f"--output-filename={name_slug}",
           f"--output-folder-name={args.name if platform == 'macos' else name_slug}",
           "--include-package-data=puikit",
           "--noinclude-pytest-mode=nofollow",
           "--noinclude-setuptools-mode=nofollow",
           f"--report={os.path.join(args.output_dir, 'compilation-report.xml')}"]
    cmd += [f"--include-package-data={pkg}" for pkg in args.package]
    cmd += [f"--nofollow-import-to={m}" for m in NOFOLLOW.get(platform.split("-")[0], ())]
    cmd += [f"--noinclude-data-files={pat}" for pat in NOINCLUDE_DATA]
    if not args.keep_cjk_fonts:
        cmd.append(f"--noinclude-data-files={CJK_FONTS}")
    if ghostty_lib:
        lib = os.path.basename(ghostty_lib)
        cmd.append(f"--include-data-files={ghostty_lib}=puikit/_bin/{lib}")
    if notices_file:
        cmd.append(f"--include-data-files={notices_file}={notices.FILENAME}")
    if platform == "macos":
        cmd += [f"--noinclude-custom-mode={pkg}:bytecode" for pkg in MACOS_BYTECODE_PACKAGES]
        cmd += [f"--macos-app-name={args.name}",
                f"--macos-signed-app-name={args.bundle_id or 'com.tuihost.' + name_slug}",
                f"--macos-app-version={args.version}",
                f"--macos-app-macos-min-version={args.macos_min}"]
        if args.icon:
            cmd.append(f"--macos-app-icon={args.icon}")
    elif platform.startswith("windows"):
        cmd += [f"--windows-console-mode={args.windows_console_mode}",
                f"--product-name={args.name}",
                f"--mingw64",]
        number = numeric_version(args.version)
        if number:
            cmd += [f"--product-version={number}", f"--file-version={number}"]
        if args.icon:
            cmd.append(f"--windows-icon-from-ico={args.icon}")
    return [*cmd, *args.nuitka_args, args.entry]


def excluded_imports(platform: str) -> list[str]:
    """Top-level modules the build leaves out (their distributions aren't shipped)."""
    return [m for m in NOFOLLOW.get(platform.split("-")[0], ()) if "." not in m]


def dependency_report(args: argparse.Namespace, platform: str) -> dict:
    """:func:`tuihost.deps.report`, run by the build interpreter.

    deps.py is stdlib-only and run as source (``-c``), so the build venv's
    own metadata is read, whichever tuihost runs this.
    """
    with open(deps.__file__, encoding="utf-8") as f:
        source = f.read()
    argv = [f"--package={pkg}" for pkg in args.package]
    argv += [f"--exclude-import={m}" for m in excluded_imports(platform)]
    out = subprocess.run([args.python, "-c", source, *argv],
                         capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(f"could not read the build venv's dependencies:\n{out.stderr}")
    return json.loads(out.stdout)


def check_dependencies(report: dict) -> None:
    for warning in report["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)
    if report["excluded"]:
        print(f"not bundled (excluded from the build): {', '.join(report['excluded'])}")
    if report["problems"]:
        for problem in report["problems"]:
            print(f"  {problem}", file=sys.stderr)
        raise SystemExit("the build venv can't be bundled as it is (see above)")


def notices_extras(args: argparse.Namespace, report: dict,
                   ghostty_lib: str | None) -> list[tuple[str, str]]:
    """Licenses of what isn't a Python distribution: the interpreter Nuitka
    embeds, libghostty-vt and PuiKit's fonts. A missing file is reported."""
    extras = [(f"Python {report['python_version']} interpreter and standard library "
               "(Python Software Foundation License)",
               report["python_license"] or "<Python LICENSE.txt not found>")]
    if ghostty_lib:
        extras.append(("libghostty-vt (Ghostty, MIT License)", str(notices.GHOSTTY_LICENSE)))
    if report["puikit_dir"]:
        fonts = os.path.join(report["puikit_dir"], "fonts")
        names = os.listdir(fonts) if os.path.isdir(fonts) else []
        cjk = [n for n in names if "CJK" in n and n.endswith((".ttf", ".otf"))]
        # A PuiKit checkout has fonts only once scripts/fetch_fonts.py ran.
        if any(n not in cjk and n.endswith((".ttf", ".otf")) for n in names):
            extras.append(("Noto Sans and Noto Sans Mono fonts (SIL Open Font License 1.1)",
                           os.path.join(fonts, "OFL.txt")))
        if args.keep_cjk_fonts and cjk:
            extras.append(("Noto Sans CJK fonts (SIL Open Font License 1.1)",
                           os.path.join(fonts, "OFL-CJK.txt")))
    return extras


def write_app_notices(args: argparse.Namespace, report: dict, ghostty_lib: str | None) -> str:
    path = os.path.join(args.output_dir, notices.FILENAME)
    third = report["third_party"]
    try:
        components, missing = notices.write_notices(
            path, args.name, [d["dist_info"] for d in third if d["dist_info"]],
            notices_extras(args, report, ghostty_lib),
            {d["dist_info"]: d["source_dir"] for d in third if d["source_dir"]},
            allow_missing=args.notices_allow_missing)
    except notices.NoticesError as e:
        for m in e.missing:
            print(f"  no license text: {m}", file=sys.stderr)
        raise SystemExit(f"{notices.FILENAME} would be incomplete (see above); fix the "
                         "packaging, or pass --notices-allow-missing to leave them out")
    for m in missing:
        print(f"warning: no license text, left out of {notices.FILENAME}: {m}", file=sys.stderr)
    print(f"wrote {path} ({len(components)} components)")
    return path


def app_path(args: argparse.Namespace, platform: str) -> str:
    """Where Nuitka puts the app (``--output-folder-name``)."""
    if platform == "macos":
        return os.path.join(args.output_dir, f"{args.name}.app")
    return os.path.join(args.output_dir, f"{slug(args.name)}.dist")


_MACHO_MAGICS = {bytes.fromhex(m) for m in
                 ("feedface", "feedfacf", "cefaedfe", "cffaedfe", "cafebabe", "bebafeca")}


def version_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", version)[:3])


def parse_otool_min(output: str) -> str | None:
    """Highest minimum macOS in ``otool -arch all -l`` output (LC_BUILD_VERSION
    ``minos`` or the older LC_VERSION_MIN_MACOSX ``version``), or None."""
    found, current = [], None
    for line in output.splitlines():
        words = line.split()
        if len(words) < 2:
            continue
        if words[0] == "cmd":
            current = words[1]
        elif current == "LC_BUILD_VERSION" and words[0] == "minos":
            found.append(words[1])
        elif current == "LC_VERSION_MIN_MACOSX" and words[0] == "version":
            found.append(words[1])
    return max(found, key=version_tuple) if found else None


def macho_files(root: str):
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(dirpath, name)
            if os.path.islink(path):
                continue
            try:
                with open(path, "rb") as f:
                    if f.read(4) in _MACHO_MAGICS:
                        yield path
            except OSError:
                pass


def otool_listings(app: str) -> dict[str, str]:
    """``otool -arch all -l`` output of every Mach-O file in ``app``."""
    return {path: subprocess.run(["otool", "-arch", "all", "-l", path],
                                 capture_output=True, text=True).stdout
            for path in macho_files(app)}


def check_macos_min(app: str, minimum: str,
                    listings: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """Binaries in ``app`` that need a newer macOS than ``minimum``."""
    too_new = []
    for path, out in (otool_listings(app) if listings is None else listings).items():
        need = parse_otool_min(out)
        if need and version_tuple(need) > version_tuple(minimum):
            too_new.append((os.path.relpath(path, app), need))
    return too_new


#: Libraries macOS itself provides (many only in the dyld shared cache).
SYSTEM_LIB_PREFIXES = ("/usr/lib/", "/System/")
_DEPENDENCY_COMMANDS = {"LC_LOAD_DYLIB", "LC_LOAD_WEAK_DYLIB", "LC_REEXPORT_DYLIB"}


def _load_command_value(line: str) -> str:
    """``name /a b/libx.dylib (offset 24)`` -> ``/a b/libx.dylib`` (paths may hold spaces)."""
    value = line.split(None, 1)[1] if " " in line else ""
    return re.sub(r"\s+\(offset \d+\)$", "", value)


def parse_load_commands(output: str) -> tuple[dict[str, bool], list[str]]:
    """``({dependency: weak}, rpaths)`` from ``otool -l`` output, all slices.

    Only load commands are dependencies: a library's own LC_ID_DYLIB (first in
    ``otool -L``) is not, nor ``otool -L``'s per-slice header lines.
    """
    dependencies: dict[str, bool] = {}
    rpaths: list[str] = []
    command = None
    for line in output.splitlines():
        line = line.strip()
        if line.startswith("cmd "):
            command = line.split()[1]
        elif line.startswith("name ") and command in _DEPENDENCY_COMMANDS:
            dep = _load_command_value(line)
            weak = command == "LC_LOAD_WEAK_DYLIB"
            dependencies[dep] = dependencies.get(dep, True) and weak
        elif line.startswith("path ") and command == "LC_RPATH":
            rpath = _load_command_value(line)
            if rpath not in rpaths:
                rpaths.append(rpath)
    return dependencies, rpaths


def dyld_candidates(dependency: str, loader: str, rpaths: list[str], exe_dir: str) -> list[str]:
    """Where dyld looks for ``dependency`` of ``loader``, in order."""
    def expand(path: str) -> str | None:
        for token, base in (("@loader_path", os.path.dirname(loader)),
                            ("@executable_path", exe_dir)):
            if path == token or path.startswith(token + "/"):
                return os.path.normpath(base + path[len(token):])
        return None if path.startswith("@") else path

    if dependency.startswith("@rpath/"):
        rest = dependency[len("@rpath/"):]
        return [os.path.join(base, rest) for base in map(expand, rpaths) if base]
    found = expand(dependency)
    return [found] if found else []


def check_self_contained(app: str, listings: dict[str, str]) -> list[tuple[str, str, str | None]]:
    """``(binary, dependency, resolved path or None)`` for every dependency
    that resolves outside ``app`` (e.g. a Homebrew or python.org framework
    library on the build machine) or nowhere: the app would load code from
    the build machine, or not start, on another Mac. A missing weak
    dependency is fine; an rpath that points outside alone is not reported.
    """
    root = os.path.realpath(app)
    exe_dir = os.path.join(root, "Contents", "MacOS")
    problems = []
    for path, out in sorted(listings.items()):
        dependencies, rpaths = parse_load_commands(out)
        loader = os.path.realpath(path)
        for dep, weak in sorted(dependencies.items()):
            if dep.startswith(SYSTEM_LIB_PREFIXES):
                continue
            target = next((os.path.realpath(c) for c in dyld_candidates(dep, loader, rpaths, exe_dir)
                           if os.path.exists(c)), None)
            if target is None and weak:
                continue
            if target is None or not target.startswith(root + os.sep):
                problems.append((os.path.relpath(loader, root), dep, target))
    return problems


def python_macos_target(python: str) -> str | None:
    """The macOS deployment target the interpreter was built for."""
    out = subprocess.run([python, "-c", "import sysconfig; "
                          "print(sysconfig.get_config_var('MACOSX_DEPLOYMENT_TARGET') or '')"],
                         capture_output=True, text=True).stdout.strip()
    return out or None


def tree_size_mb(root: str) -> float:
    total = 0
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(dirpath, name)
            if not os.path.islink(path):
                total += os.path.getsize(path)
    return total / 1e6


def lib_dir_in_app(app: str, platform: str) -> str:
    if platform == "macos":
        return os.path.join(app, "Contents", "MacOS", "puikit", "_bin")
    return os.path.join(app, "puikit", "_bin")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    platform = host_target() or "linux"
    sign = signing.from_args(args)
    problems = signing.validate(sign, platform)
    if problems:
        raise SystemExit("\n".join(problems))
    if platform == "linux" and (sign.windows_enabled or sign.macos_notarize
                                or not sign.macos_ad_hoc):
        print("note: signing options are ignored on Linux", file=sys.stderr)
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
                         'run: pip install "tuihost[build]"  (or: pip install nuitka)')
    if platform == "macos":
        target = python_macos_target(args.python)
        if target and version_tuple(target) > version_tuple(args.macos_min):
            raise SystemExit(
                f"{args.python} was built for macOS {target}, newer than --macos-min "
                f"{args.macos_min}; the app would not run there. Use a python.org "
                "installer build (macOS 10.13+/11+), or raise --macos-min.")

    if not args.package and not args.no_notices:
        raise SystemExit("give the app's --package, so its dependencies are known "
                         "(or --no-notices)")
    report = dependency_report(args, platform)
    check_dependencies(report)
    notices_file = None if args.no_notices else write_app_notices(args, report, ghostty_lib)

    cmd = nuitka_command(args, platform, ghostty_lib, notices_file)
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
            if platform == "macos" and sign.macos_ad_hoc:
                signing.sign_macos_ad_hoc(app)
    if platform == "macos":
        listings = otool_listings(app)
        too_new = check_macos_min(app, args.macos_min, listings)
        if too_new:
            for path, need in sorted(too_new):
                print(f"  needs macOS {need}: {path}", file=sys.stderr)
            raise SystemExit(f"{len(too_new)} binaries need a macOS newer than {args.macos_min}")
        print(f"all binaries run on macOS {args.macos_min} or later")
        outside = check_self_contained(app, listings)
        for binary, dep, target in outside:
            where = f"-> {target}" if target else "-> not found"
            print(f"  {binary}: {dep} {where}", file=sys.stderr)
        if outside and not args.no_bundle_check:
            raise SystemExit(
                f"{len(outside)} dependencies resolve outside the app or nowhere: it would "
                "load code from this Mac, or not start, elsewhere. Usually a package pip "
                "compiled here (no wheel for this Python) linked to e.g. Homebrew's OpenSSL: "
                "reinstall it from a wheel (pip install --force-reinstall --only-binary=:all: "
                "<name>). --no-bundle-check builds anyway.")
        if not outside:
            print(f"all {len(listings)} binaries load only libraries in the app or in macOS")
        if not sign.macos_ad_hoc:
            signing.sign_macos(app, list(listings), sign)
            if sign.macos_notarize:
                signing.notarize_macos(app, sign)
        else:
            print("signed ad hoc: runs on this Mac only (see --macos-sign-identity)")
    elif platform.startswith("windows"):
        if sign.windows_enabled:
            signing.sign_windows(app, slug(args.name), sign)
        else:
            print("not signed (see --windows-sign-pfx); SmartScreen will warn on other PCs")
    print(f"built {app} ({tree_size_mb(app):.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

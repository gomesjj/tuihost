"""Install libghostty-vt where PuiKit looks for it (the installed ``puikit/_bin/``).

Adapted from PuiKit's ``scripts/fetch_libghostty.py`` (MIT License,
Copyright (c) 2026 craftware). Differences: it targets the *installed* PuiKit
rather than a checkout, installs from a local zip (offline lab), and downloads
release zips for any target without installing them (for offline bundles).

    python -m tuihost.fetch_libghostty                          # this machine
    python -m tuihost.fetch_libghostty --zip ghostty-vt-….zip   # offline install
    python -m tuihost.fetch_libghostty --download-only DIR --target all

The version is ``LIBGHOSTTY_VERSION`` from the installed ``puikit/_ghostty.py``;
every download or zip is checked against its SHA-256 in ``PINS``.

- macOS: the xcframework ships only a static universal ``libghostty-vt.a``; it is
  linked into ``libghostty-vt.dylib`` with the system clang (Xcode CLT).
- Windows: the ``*-windows-gnu.zip`` carries ``ghostty-vt.dll`` as is.
- Linux: nothing is published; not a target platform.
"""

from __future__ import annotations

import argparse
import ast
import ctypes
import hashlib
import importlib.util
import io
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

BASE_URL = "https://release.files.ghostty.org/libghostty-vt"

#: version -> target -> (asset, SHA-256). A new LIBGHOSTTY_VERSION needs a row.
PINS = {
    "1.0.1": {
        "macos": ("ghostty-vt-1.0.1.xcframework.zip",
                  "c0f9631277f726154c8f521954d17cdc41aac4626fc0df8cf925a19ee58e829b"),
        "windows-x64": ("ghostty-vt-1.0.1-x86_64-windows-gnu.zip",
                        "8e2eb9e1822e85d786b456c8beb86f49d09c318c91f0c2913f91e7ffa12cda29"),
        "windows-arm64": ("ghostty-vt-1.0.1-aarch64-windows-gnu.zip",
                          "cc61da5f968ea0b08639bdf019c6b7da46bad1d985774fd8a2de57af32862892"),
    },
}
TARGETS = ("macos", "windows-x64", "windows-arm64")

#: Oldest macOS the xcframework's objects were built for; without it clang
#: stamps the host's macOS on the dylib and older systems refuse it.
MACOS_MIN = "13.0"


def puikit_dir() -> str:
    """Directory of the installed puikit package, without importing it."""
    spec = importlib.util.find_spec("puikit")
    if spec is None or not spec.origin:
        raise SystemExit("puikit is not installed in this Python environment")
    return os.path.dirname(spec.origin)


def declared_version(ghostty_py: str) -> str:
    """``LIBGHOSTTY_VERSION`` from ``ghostty_py`` (puikit/_ghostty.py)."""
    with open(ghostty_py, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and getattr(node.targets[0], "id", None) == "LIBGHOSTTY_VERSION"):
            return ast.literal_eval(node.value)
    raise SystemExit(f"LIBGHOSTTY_VERSION not found in {ghostty_py}")


def host_target() -> str | None:
    if sys.platform == "darwin":
        return "macos"
    if sys.platform == "win32":
        arm = platform.machine().lower() in ("arm64", "aarch64")
        return "windows-arm64" if arm else "windows-x64"
    return None


def library_name(tgt: str) -> str:
    return "libghostty-vt.dylib" if tgt == "macos" else "ghostty-vt.dll"


def pin(version: str, tgt: str) -> tuple[str, str]:
    try:
        return PINS[version][tgt]
    except KeyError:
        raise SystemExit(f"No pinned SHA-256 for libghostty-vt {version} ({tgt}); "
                         "add it to PINS.") from None


def verify(data: bytes, sha256: str, what: str) -> bytes:
    got = hashlib.sha256(data).hexdigest()
    if got != sha256:
        raise SystemExit(f"SHA-256 mismatch for {what}\n  expected {sha256}\n  got      {got}")
    return data


def fetch(url: str) -> bytes:
    print(f"fetching {url}")
    # The host refuses urllib's default User-Agent.
    req = urllib.request.Request(url, headers={"User-Agent": "tuihost-fetch-libghostty"})
    with urllib.request.urlopen(req) as resp:
        return resp.read()


def reported_version(path: str) -> str | None:
    """What the library at ``path`` says it is, or None if it does not load."""
    try:
        fn = ctypes.CDLL(path).ghostty_version
    except (OSError, AttributeError):
        return None
    fn.restype = ctypes.c_char_p
    fn.argtypes = []
    return (fn() or b"").decode("utf-8", "replace")


def install(data: bytes, tgt: str, asset: str, dest_dir: str) -> str:
    """Unpack a verified release zip for ``tgt`` into ``dest_dir``; returns the
    library path."""
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, library_name(tgt))
    with zipfile.ZipFile(io.BytesIO(data)) as z, tempfile.TemporaryDirectory() as tmp:
        if tgt == "macos":
            lib = z.extract("ghostty-vt.xcframework/macos-arm64_x86_64/libghostty-vt.a", tmp)
            subprocess.run(["clang", "-dynamiclib", "-arch", "arm64", "-arch", "x86_64",
                            f"-mmacosx-version-min={MACOS_MIN}",
                            "-Wl,-all_load", lib, "-o", dest,
                            "-install_name", "@rpath/libghostty-vt.dylib"], check=True)
        else:
            stem = asset[: -len(".zip")]
            with z.open(f"{stem}/bin/ghostty-vt.dll") as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
    return dest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tuihost.fetch_libghostty",
                                 description=__doc__.split("\n\n")[0])
    ap.add_argument("--target", choices=TARGETS + ("all",), default=None,
                    help="release to use (default: this machine's)")
    ap.add_argument("--version", default=None,
                    help="libghostty-vt version (default: the installed PuiKit's)")
    ap.add_argument("--dest", default=None,
                    help="directory to install into (default: installed puikit/_bin/)")
    ap.add_argument("--zip", default=None, metavar="FILE",
                    help="install from this release zip instead of downloading")
    ap.add_argument("--download-only", default=None, metavar="DIR",
                    help="save verified release zip(s) to DIR; install nothing")
    ap.add_argument("--force", action="store_true", help="install even if already in place")
    args = ap.parse_args(argv)

    version = args.version or declared_version(os.path.join(puikit_dir(), "_ghostty.py"))

    if args.download_only:
        targets = TARGETS if args.target == "all" else (args.target or host_target(),)
        if None in targets:
            raise SystemExit("no default target on this platform; pass --target")
        os.makedirs(args.download_only, exist_ok=True)
        for tgt in targets:
            asset, sha256 = pin(version, tgt)
            data = verify(fetch(f"{BASE_URL}/{version}/{asset}"), sha256, asset)
            path = os.path.join(args.download_only, asset)
            with open(path, "wb") as f:
                f.write(data)
            print(f"saved {path}")
        return 0

    if args.target == "all":
        raise SystemExit("--target all is only valid with --download-only")
    tgt = args.target or host_target()
    if tgt is None:
        print("No prebuilt libghostty-vt for this platform (only macOS and Windows); skipping.")
        return 0
    asset, sha256 = pin(version, tgt)
    dest_dir = args.dest or os.path.join(puikit_dir(), "_bin")
    dest = os.path.join(dest_dir, library_name(tgt))
    native = tgt == host_target()
    if not args.force and native and reported_version(dest) == version:
        print(f"libghostty-vt {version} already in {dest}")
        return 0

    if args.zip:
        with open(args.zip, "rb") as f:
            data = verify(f.read(), sha256, args.zip)
    else:
        data = verify(fetch(f"{BASE_URL}/{version}/{asset}"), sha256, asset)
    install(data, tgt, asset, dest_dir)
    if native:
        got = reported_version(dest)
        if got != version:
            raise SystemExit(f"{dest} reports {got!r}, not libghostty-vt {version}")
    print(f"installed libghostty-vt {version} ({tgt}) in {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Collect everything needed to build a hosted app offline into one directory.

    python -m tuihost.wheelhouse OUT --app ~/repos/my-tui [--app ...]

Run on a machine with internet, on the same OS, architecture and Python
version as the build machine (wheels are platform specific). OUT then holds:

- ``tuihost-<version>-py3-none-any.whl`` and wheels for every dependency of
  tuihost (with the ``build`` extra: Nuitka) and of each ``--app``, plus pip,
  setuptools and wheel to install editable/source checkouts without internet;
- ``ghostty/``: the libghostty-vt release zips (SHA-256 checked) for
  ``python -m tuihost.fetch_libghostty --zip``.

Install from it with ``pip install --no-index --find-links OUT ...``.
"""

from __future__ import annotations

import argparse
import glob
import os
import subprocess
import sys

from . import __version__
from .fetch_libghostty import TARGETS, host_target
from .fetch_libghostty import main as fetch_main


def tuihost_source() -> str | None:
    """The checkout tuihost runs from (editable install or source), if any."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return root if os.path.exists(os.path.join(root, "pyproject.toml")) else None


def pip_wheel_command(out: str, tuihost_src: str | None, apps: list[str],
                      python: str = sys.executable) -> list[str]:
    # No checkout: tuihost, at the version running, from the package index.
    requirement = (f"{tuihost_src}[build]" if tuihost_src
                   else f"tuihost[build]=={__version__}")
    # --prefer-binary: an older release's wheel over compiling a newer sdist,
    # which on a Mac links whatever it finds there (Homebrew OpenSSL for
    # cryptography) and the app then won't run on another Mac.
    return [python, "-m", "pip", "wheel", "--prefer-binary", "--wheel-dir", out,
            requirement, *apps, "pip", "setuptools", "wheel"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tuihost.wheelhouse",
                                 description=__doc__.split("\n\n")[0])
    ap.add_argument("out", help="directory to fill")
    ap.add_argument("--app", action="append", default=[], metavar="PATH",
                    help="app source checkout (pyproject.toml) to include (repeatable)")
    ap.add_argument("--tuihost", default=None, metavar="PATH",
                    help="tuihost source checkout (default: the one running)")
    ap.add_argument("--ghostty-target", choices=TARGETS + ("all",), default=None,
                    help="libghostty-vt zip(s) to include (default: this machine's)")
    args = ap.parse_args(argv)

    src = args.tuihost or tuihost_source()
    for app in args.app:
        if not os.path.exists(os.path.join(app, "pyproject.toml")):
            raise SystemExit(f"{app}: no pyproject.toml")

    os.makedirs(args.out, exist_ok=True)
    subprocess.run(pip_wheel_command(args.out, os.path.abspath(src) if src else None,
                                     [os.path.abspath(a) for a in args.app]), check=True)

    target = args.ghostty_target or host_target()
    if target is not None:
        fetch_main(["--download-only", os.path.join(args.out, "ghostty"), "--target", target])

    wheels = sorted(glob.glob(os.path.join(args.out, "*.whl")))
    print(f"\n{len(wheels)} wheels in {args.out} (tuihost {__version__}); install with:")
    print(f"  pip install --no-index --find-links {args.out} 'tuihost[build]'")
    return 0


if __name__ == "__main__":
    sys.exit(main())

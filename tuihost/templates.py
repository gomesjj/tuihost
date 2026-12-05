"""Copy the build-script templates into an application's repository.

    python -m tuihost.templates [macos|windows|all] [DESTINATION]

``build_macos.sh`` and ``build_windows.ps1`` are starting points: edit the
"Application" block at the top (name, package, entry script, icon) and run
them in the application's repository. Existing files are not overwritten
without ``--force``.
"""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import sys
from importlib import resources

TEMPLATES = {"macos": "build_macos.sh", "windows": "build_windows.ps1"}


def copy_templates(platform: str, dest: str, force: bool = False) -> list[str]:
    names = list(TEMPLATES.values()) if platform == "all" else [TEMPLATES[platform]]
    os.makedirs(dest, exist_ok=True)
    targets = [os.path.join(dest, n) for n in names]
    existing = [t for t in targets if os.path.exists(t)]
    if existing and not force:
        raise SystemExit(f"{', '.join(existing)} exists; use --force to overwrite")
    for name, target in zip(names, targets):
        source = resources.files("tuihost").joinpath("script_templates", name)
        with resources.as_file(source) as path:
            shutil.copyfile(path, target)
        if name.endswith(".sh"):
            os.chmod(target, os.stat(target).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return targets


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tuihost.templates",
                                 description=__doc__.split("\n\n")[0])
    ap.add_argument("platform", nargs="?", choices=(*TEMPLATES, "all"), default="all")
    ap.add_argument("dest", nargs="?", default=".", help="directory (default: current)")
    ap.add_argument("--force", action="store_true", help="overwrite existing files")
    args = ap.parse_args(argv)
    for path in copy_templates(args.platform, args.dest, args.force):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

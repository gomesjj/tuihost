"""Checks to run before tagging and uploading a release to PyPI.

    python scripts/release_preflight.py 0.2.0

Reports every problem at once and exits 1 if there is any. The version lives
in one place, ``tuihost/__init__.py`` (pyproject.toml reads it from there), so
bump it there first, commit, then run this, tag, build and upload:

    python -m build && twine check --strict dist/* && twine upload dist/*
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[.-]?(?:a|b|rc|alpha|beta|post|dev)\d+)?$")


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True, cwd=ROOT)


def current_version() -> str:
    text = (ROOT / "tuihost" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.M)
    if not match:
        raise SystemExit("no __version__ in tuihost/__init__.py")
    return match.group(1)


def core(version: str) -> tuple[int, int, int]:
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)", version)
    return tuple(int(g) for g in match.groups()) if match else (0, 0, 0)


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: release_preflight.py <version>", file=sys.stderr)
        return 2
    new = sys.argv[1]
    problems: list[str] = []

    if not VERSION_RE.match(new):
        problems.append(f"version '{new}' is not X.Y.Z (optionally rc1/.post1/...)")
    if new != current_version():
        problems.append(f"tuihost/__init__.py has {current_version()}, not {new}: bump it there")
    tags = [t for t in git("tag", "--list", "v*").stdout.split() if t.startswith("v")]
    if f"v{new}" in tags:
        problems.append(f"tag v{new} already exists")
    newer = [t for t in tags if core(t[1:]) >= core(new) and t != f"v{new}"]
    if newer:
        problems.append(f"not ahead of existing tag(s): {', '.join(sorted(newer))}")
    if git("status", "--porcelain").stdout.strip():
        problems.append("working tree is not clean (commit or stash first)")
    branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if branch not in ("main", "master"):
        problems.append(f"on branch '{branch}', release from main")
    if git("fetch", "--quiet").returncode == 0:
        behind = git("rev-list", "--count", "HEAD..@{u}").stdout.strip()
        if behind not in ("", "0"):
            problems.append(f"{behind} commit(s) behind the remote: pull first")

    for p in problems:
        print(f"error: {p}", file=sys.stderr)
    if not problems:
        print(f"ok to release {new}: git tag v{new} && git push origin v{new}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

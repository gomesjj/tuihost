"""Command line: ``tuihost [options] [--] [command ...]``."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .config import (DEFAULT_COLS, DEFAULT_ROWS, DEFAULT_TITLE, KEEP_OPEN_CHOICES,
                     HostConfig)


def default_backend() -> str:
    return "gui" if sys.platform in ("darwin", "win32") else "tui"


def _env_pair(text: str) -> tuple[str, str]:
    name, sep, value = text.partition("=")
    if not sep or not name:
        raise argparse.ArgumentTypeError(f"expected NAME=VALUE, got {text!r}")
    return name, value


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tuihost",
        description="Run a TUI (or a shell) in a native window with an embedded terminal.",
        epilog="Use -- before the command when it has options of its own, "
               "e.g. tuihost --title 'F5 Browser' -- f5-browser --debug",
    )
    p.add_argument("--backend", default=default_backend(),
                   help="PuiKit backend: gui, tui, macos, windows, web, memory "
                        "(default: %(default)s)")
    p.add_argument("--title", default=DEFAULT_TITLE, help="window title (default: %(default)s)")
    p.add_argument("--cols", type=int, default=None,
                   help=f"initial width in columns (default: {DEFAULT_COLS}; "
                        "giving --cols or --rows skips the remembered window frame)")
    p.add_argument("--rows", type=int, default=None,
                   help=f"initial height in rows (default: {DEFAULT_ROWS})")
    p.add_argument("--font-size", type=float, default=None,
                   help="font size in points (GUI/web only; default: remembered, else 14)")
    p.add_argument("--fixed-title", action="store_true",
                   help="keep the window title; don't follow the program's title")
    p.add_argument("--no-remember", action="store_true",
                   help="don't restore or save window frame and font size")
    p.add_argument("--no-shell-window", action="store_true",
                   help='don\'t offer "New Shell Window"')
    p.add_argument("--no-confirm-close", action="store_true",
                   help="close windows and quit without asking while programs run")
    p.add_argument("--cwd", default=None, help="working directory for the command")
    p.add_argument("--env", type=_env_pair, action="append", default=[], metavar="NAME=VALUE",
                   help="extra environment variable for the command (repeatable)")
    p.add_argument("--keep-open", choices=KEEP_OPEN_CHOICES, default="on-error",
                   help="keep the window open after the command exits (default: %(default)s)")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("command", nargs=argparse.REMAINDER,
                   help="command to run (default: your login shell)")
    return p


def parse_args(argv: list[str] | None = None) -> tuple[str, HostConfig]:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = list(args.command)
    if command[:1] == ["--"]:
        command = command[1:]
    try:
        config = HostConfig(
            argv=command,
            title=args.title,
            cols=DEFAULT_COLS if args.cols is None else args.cols,
            rows=DEFAULT_ROWS if args.rows is None else args.rows,
            font_size=args.font_size,
            cwd=args.cwd,
            env=dict(args.env),
            keep_open=args.keep_open,
            follow_title=not args.fixed_title,
            remember_window=not args.no_remember,
            remember_frame=args.cols is None and args.rows is None,
            shell_windows=not args.no_shell_window,
            confirm_close=not args.no_confirm_close,
        )
    except ValueError as exc:
        parser.error(str(exc))
    return args.backend.lower(), config


def main(argv: list[str] | None = None) -> int:
    from .app import TerminalUnavailable, run

    backend, config = parse_args(argv)
    try:
        return run(config, backend)
    except TerminalUnavailable as exc:
        print(f"tuihost: {exc}", file=sys.stderr)
        if "libghostty" in str(exc):
            print("tuihost: install it with: python -m tuihost.fetch_libghostty", file=sys.stderr)
        return 2

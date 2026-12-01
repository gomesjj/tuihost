"""One executable that is both the host window and the TUI it hosts.

A TUI's GUI entry point (what Nuitka compiles) calls :func:`run`::

    from tuihost import bundle
    from f5_browser.__main__ import main

    if __name__ == "__main__":
        bundle.run(main, title="F5 Browser")

Launched normally, it opens the host window and runs *itself* again inside the
embedded terminal with ``TUIHOST_CHILD=1`` set; that second process sees the
marker and calls ``main()``. The TUI code is unchanged, and a single compiled
binary serves both roles.

Where there is no native GUI backend (Linux), or with ``TUIHOST_DISABLE=1``, it
just calls ``main()`` in the current terminal.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from typing import Any

#: Set in the child's environment; its presence means "be the TUI".
CHILD_ENV = "TUIHOST_CHILD"
#: Set to 1 to skip the window and run the TUI in the current terminal.
DISABLE_ENV = "TUIHOST_DISABLE"
#: Override the host backend (gui, tui, ...), mainly for testing.
BACKEND_ENV = "TUIHOST_BACKEND"


def is_compiled() -> bool:
    """True inside a Nuitka-compiled program (Nuitka sets ``__compiled__``)."""
    return "__compiled__" in globals()


def compiled_binary() -> str:
    """Path of the running compiled binary. Not ``sys.executable``: Nuitka
    points that at a ``python`` beside the binary, which does not exist.
    ``original_argv0`` is the outer binary of a onefile build, ``process_exe``
    the running one; ``sys.argv[0]`` is the fallback for older Nuitka."""
    info = globals().get("__compiled__")
    for attr in ("original_argv0", "process_exe"):
        path = getattr(info, attr, None)
        if path:
            return os.path.abspath(path)
    return os.path.abspath(sys.argv[0])


def self_command(args: list[str] | None = None) -> list[str]:
    """The command that starts this program again, followed by ``args``
    (default: our own arguments). Compiled, that is the binary itself; from
    source, ``sys.orig_argv`` repeats the interpreter, its flags and the
    script or ``-m module``."""
    if args is None:
        args = sys.argv[1:]
    if is_compiled():
        return [compiled_binary(), *args]
    orig = list(getattr(sys, "orig_argv", []) or [sys.executable, *sys.argv])
    # orig_argv ends with our own arguments; replace them with args.
    own = len(sys.argv) - 1
    base = orig[: len(orig) - own] if own else orig
    return [*base, *args]


def _main_result(result: Any) -> int:
    if result is None:
        return 0
    if isinstance(result, int):
        return result
    return 1


def run(main: Callable[[], Any], *, title: str, exit: bool = True,
        **config: Any) -> int:
    """Host ``main`` (the TUI's entry point) in a native window.

    ``title`` names the window and app; other keyword arguments go to
    :class:`tuihost.HostConfig` (``cols``, ``rows``, ``font_size``,
    ``keep_open`` ...). Returns, or with ``exit`` exits with, the TUI's exit
    code."""
    code = _run(main, title, config)
    if exit:
        sys.exit(code)
    return code


def _run(main: Callable[[], Any], title: str, config: dict[str, Any]) -> int:
    if os.environ.pop(CHILD_ENV, None) is not None:
        # The TUI, inside the host. Popping the marker keeps it from leaking
        # into programs the TUI starts.
        return _main_result(main())
    if os.environ.get(DISABLE_ENV) == "1":
        return _main_result(main())

    from .cli import default_backend

    backend = os.environ.get(BACKEND_ENV)
    if backend is None:
        if default_backend() != "gui":
            return _main_result(main())  # no native window on this platform
        backend = "gui"

    from . import HostConfig
    from . import run as host_run
    from .app import TerminalUnavailable

    host_config = HostConfig(argv=self_command(), title=title,
                             env={**config.pop("env", {}), CHILD_ENV: "1"}, **config)
    try:
        return host_run(host_config, backend)
    except TerminalUnavailable as exc:
        print(f"tuihost: {exc}", file=sys.stderr)
    except Exception:
        # A bug, not a missing terminal: keep the traceback.
        import traceback

        print("tuihost: the host window failed:", file=sys.stderr)
        traceback.print_exc()
    if sys.stdin is not None and sys.stdin.isatty():
        # Started from a terminal: still usable there.
        print("tuihost: running in this terminal instead", file=sys.stderr)
        return _main_result(main())
    return 2

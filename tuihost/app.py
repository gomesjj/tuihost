"""The host window: one full-window TerminalView running the child."""

from __future__ import annotations

import os
from typing import Any

from puikit import EventType, Font, Item, Panel, VSplit
from puikit.backends import create_backend

from . import __version__
from .config import HostConfig

#: Backends that open a native window sized in base units (one cell each).
GUI_BACKENDS = frozenset({"gui", "macos", "windows", "win32"})
#: Backends whose base grid font size can be set.
FONT_BACKENDS = GUI_BACKENDS | {"web", "webbrowser", "browser"}


def backend_kwargs(backend: str, config: HostConfig) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    if backend in GUI_BACKENDS:
        kwargs.update(width=config.cols, height=config.rows, title=config.title)
    elif backend == "memory":
        kwargs.update(width=config.cols, height=config.rows)
    if config.font_size is not None and backend in FONT_BACKENDS:
        kwargs["base_font"] = Font(size=config.font_size, monospace=True)
    return kwargs


def child_env(config: HostConfig) -> dict[str, str] | None:
    """Environment for the child; None inherits ours (PuiKit then adds TERM,
    COLORTERM, LANG and TERM_PROGRAM)."""
    if not config.env:
        return None
    return {**os.environ, **config.env}


def run(config: HostConfig, backend: str = "gui") -> int:
    """Open the host window and run until it closes. Returns the child's exit
    code (0 if it was still running, 1 if it was killed by a signal)."""
    from puikit.widgets.terminal_view import available

    from . import _terminal

    why = available()
    if why is not None:
        raise RuntimeError(f"embedded terminal unavailable: {why}")

    be = create_backend(backend, **backend_kwargs(backend, config))
    result = {"code": 0}

    with be:
        panel = Panel(be)

        def on_exit(code: int | None) -> None:
            result["code"] = 1 if code is None else code
            if config.should_close(code):
                be.quit()

        term = _terminal.HostTerminalView(
            config.argv or None,
            cwd=config.cwd,
            env=child_env(config),
            on_exit=on_exit,
            padding_px=config.padding_px,
            term_program=("tuihost", __version__),
        )
        panel.set_layout(VSplit(Item(term, weight=1, hints={"surface": "content"})))
        panel.focus(term)

        def on_event(event) -> None:
            if panel.dispatch_event(event):
                panel.render()
                return
            # Cmd chords are left to the app by TerminalView.
            if (event.type is EventType.KEY and event.key == "q"
                    and "cmd" in event.modifiers):
                be.quit()
                return
            if event.type is EventType.RESIZE:
                panel.render()

        try:
            panel.render()
            be.run_event_loop(on_event)
        finally:
            term.close()

    return result["code"]

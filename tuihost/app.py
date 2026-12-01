"""The host window: one full-window TerminalView running the child."""

from __future__ import annotations

import dataclasses
import os
import sys
from typing import Any

from puikit import SEPARATOR, EventType, Font, Item, Menu, MenuItem, Panel, VSplit
from puikit.backends import create_backend

from . import __version__, state
from .config import DEFAULT_FONT_SIZE, MAX_FONT_SIZE, MIN_FONT_SIZE, HostConfig
from .window import set_main_title

#: Backends that open a native window sized in base units (one cell each).
GUI_BACKENDS = frozenset({"gui", "macos", "windows", "win32"})
#: Backends whose base grid font size can be set.
FONT_BACKENDS = GUI_BACKENDS | {"web", "webbrowser", "browser"}

IS_MAC = sys.platform == "darwin"
#: Host shortcuts: Cmd on macOS; Ctrl elsewhere (as Windows Terminal zooms).
#: Checked before the terminal sees the key.
_HOST_KEYS = {
    "=": "bigger", "+": "bigger", "-": "smaller", "0": "reset",
}


def host_action(event: Any, mac: bool | None = None) -> str | None:
    """The host command a KEY event triggers, or None if it is the program's."""
    mac = IS_MAC if mac is None else mac
    if event.type is not EventType.KEY:
        return None
    mods = set(event.modifiers) - {"shift"}
    if mods != {"cmd" if mac else "ctrl"}:
        return None
    if mac and event.key == "q":
        return "quit"
    return _HOST_KEYS.get(event.key)


def backend_kwargs(backend: str, config: HostConfig) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    if backend in GUI_BACKENDS:
        kwargs.update(width=config.cols, height=config.rows, title=config.title)
        if config.frame_autosave_name:
            kwargs["frame_autosave_name"] = config.frame_autosave_name
    elif backend == "memory":
        kwargs.update(width=config.cols, height=config.rows)
    if config.font_size is not None and backend in FONT_BACKENDS:
        kwargs["base_font"] = Font(size=config.font_size, monospace=True)
    return kwargs


def resolve_font_size(config: HostConfig, state_directory: str | None = None) -> float | None:
    """Explicit --font-size, else the remembered one, else None (backend default)."""
    if config.font_size is not None:
        return config.font_size
    if config.remember_window:
        saved = state.load(config.app_id, state_directory).get("font_size")
        if isinstance(saved, (int, float)) and MIN_FONT_SIZE <= saved <= MAX_FONT_SIZE:
            return float(saved)
    return None


def child_env(config: HostConfig) -> dict[str, str] | None:
    """Environment for the child; None inherits ours (PuiKit then adds TERM,
    COLORTERM, LANG and TERM_PROGRAM)."""
    if not config.env:
        return None
    return {**os.environ, **config.env}


def build_menu(config: HostConfig, actions: dict[str, Any], mac: bool | None = None) -> Menu:
    """The app menu bar. Shortcuts are display hints; the keys themselves are
    handled by host_action (zoom) and TerminalView (clipboard)."""
    mac = IS_MAC if mac is None else mac
    mod = "Cmd" if mac else "Ctrl"
    clip = "Cmd" if mac else "Ctrl+Shift"
    return Menu(
        MenuItem("Edit", submenu=Menu(
            MenuItem("Copy", on_select=actions["copy"], shortcut=f"{clip}+C"),
            MenuItem("Paste", on_select=actions["paste"], shortcut=f"{clip}+V"),
        )),
        MenuItem("View", submenu=Menu(
            MenuItem("Bigger Text", on_select=actions["bigger"], shortcut=f"{mod}+="),
            MenuItem("Smaller Text", on_select=actions["smaller"], shortcut=f"{mod}+-"),
            SEPARATOR,
            MenuItem("Actual Size", on_select=actions["reset"], shortcut=f"{mod}+0"),
        )),
        MenuItem("Help", submenu=Menu(
            MenuItem(f"About {config.title}", on_select=actions["about"]),
        )),
    )


def about_text(config: HostConfig) -> str:
    import puikit

    command = " ".join(config.argv) if config.argv else "login shell"
    return (f"{config.title}\n\nRunning: {command}\n\n"
            f"tuihost {__version__} · PuiKit {puikit.__version__}")


class TerminalUnavailable(RuntimeError):
    """The embedded terminal cannot run here (libghostty-vt or a pty missing)."""


def run(config: HostConfig, backend: str = "gui") -> int:
    """Open the host window and run until it closes. Returns the child's exit
    code (0 if it was still running, 1 if it was killed by a signal)."""
    from puikit.widgets import show_message_box
    from puikit.widgets.terminal_view import available

    from . import _terminal

    why = available()
    if why is not None:
        raise TerminalUnavailable(f"embedded terminal unavailable: {why}")

    config = dataclasses.replace(config, font_size=resolve_font_size(config))
    be = create_backend(backend, **backend_kwargs(backend, config))
    result = {"code": 0}
    font = {"size": config.font_size}

    with be:
        panel = Panel(be)

        def on_exit(code: int | None) -> None:
            result["code"] = 1 if code is None else code
            if config.should_close(code):
                be.quit()

        def on_title(title: str) -> None:
            set_main_title(be, config.window_title(title))

        term = _terminal.HostTerminalView(
            config.argv or None,
            cwd=config.cwd,
            env=child_env(config),
            on_exit=on_exit,
            on_title=on_title if config.follow_title else None,
            padding_px=config.padding_px,
            term_program=("tuihost", __version__),
        )
        panel.set_layout(VSplit(Item(term, weight=1, hints={"surface": "content"})))
        panel.focus(term)

        def set_font_size(size: float | None) -> None:
            if size is not None:
                size = min(MAX_FONT_SIZE, max(MIN_FONT_SIZE, size))
            if size == font["size"]:
                return
            font["size"] = size
            # Keeps the window's pixel size; the grid gains or loses cells.
            be.set_base_font(Font(size=size or DEFAULT_FONT_SIZE, monospace=True))
            if config.remember_window:
                state.save(config.app_id, font_size=size)
            panel.render()

        def zoom(step: float) -> None:
            set_font_size((font["size"] or DEFAULT_FONT_SIZE) + step)

        def about() -> None:
            show_message_box(panel, about_text(config), title="About",
                             on_result=lambda _b: panel.focus(term))
            panel.render()

        actions = {
            "copy": lambda: term.copy_selection(),
            "paste": lambda: term.paste(),
            "bigger": lambda: zoom(1),
            "smaller": lambda: zoom(-1),
            "reset": lambda: set_font_size(None),
            "about": about,
            "quit": be.quit,
        }
        panel.set_menu_bar(build_menu(config, actions))

        def on_event(event) -> None:
            action = host_action(event)
            if action is not None:
                actions[action]()
                return
            if panel.dispatch_event(event) or event.type is EventType.RESIZE:
                panel.render()

        try:
            panel.render()
            be.run_event_loop(on_event)
        finally:
            term.close()

    return result["code"]

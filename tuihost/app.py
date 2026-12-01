"""The host app: native windows, each a full-window TerminalView running a
session (the hosted program or a shell), in one process with one Dock icon."""

from __future__ import annotations

import dataclasses
import os
import sys
from typing import Any

from puikit import SEPARATOR, EventType, Font, Item, Menu, MenuItem, Panel, VSplit
from puikit.backends import create_backend

from . import __version__, state, window
from .config import DEFAULT_FONT_SIZE, MAX_FONT_SIZE, MIN_FONT_SIZE, HostConfig

#: Backends that open a native window sized in base units (one cell each).
GUI_BACKENDS = frozenset({"gui", "macos", "windows", "win32"})
#: Backends whose base grid font size can be set.
FONT_BACKENDS = GUI_BACKENDS | {"web", "webbrowser", "browser"}

IS_MAC = sys.platform == "darwin"

#: Host shortcuts, checked before the terminal sees the key. Zoom: Cmd (macOS)
#: or Ctrl (elsewhere, as Windows Terminal) + = - 0. Windows: Cmd+N/T/W (macOS)
#: or Ctrl+Shift+N/T/W (elsewhere, so plain Ctrl+letter stays the program's).
_ZOOM_KEYS = {"=": "bigger", "+": "bigger", "-": "smaller", "0": "reset"}
_WINDOW_KEYS = {"n": "new_window", "t": "new_shell", "w": "close_window"}


def host_action(event: Any, mac: bool | None = None) -> str | None:
    """The host command a KEY event triggers, or None if it is the program's."""
    mac = IS_MAC if mac is None else mac
    if event.type is not EventType.KEY:
        return None
    mods = frozenset(event.modifiers)
    primary = "cmd" if mac else "ctrl"
    if event.key in _ZOOM_KEYS and mods - {"shift"} == {primary}:
        return _ZOOM_KEYS[event.key]
    if mac and mods == {"cmd"}:
        return "quit" if event.key == "q" else _WINDOW_KEYS.get(event.key)
    if not mac and mods == {"ctrl", "shift"}:
        return _WINDOW_KEYS.get(event.key)
    return None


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
    handled by host_action (windows, zoom) and TerminalView (clipboard)."""
    mac = IS_MAC if mac is None else mac
    mod = "Cmd" if mac else "Ctrl"
    win = "Cmd" if mac else "Ctrl+Shift"
    clip = "Cmd" if mac else "Ctrl+Shift"
    file_items = [MenuItem("New Window", on_select=actions["new_window"], shortcut=f"{win}+N")]
    if config.shell_windows and config.argv:
        file_items.append(MenuItem("New Shell Window", on_select=actions["new_shell"],
                                   shortcut=f"{win}+T"))
    file_items += [SEPARATOR,
                   MenuItem("Close Window", on_select=actions["close_window"], shortcut=f"{win}+W")]
    if not mac:
        file_items += [SEPARATOR, MenuItem("Exit", on_select=actions["quit"])]
    return Menu(
        MenuItem("File", submenu=Menu(*file_items)),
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


class Session:
    """One window and the program running in it. ``handle`` None is the
    backend's main window."""

    def __init__(self, kind: str, handle: Any, panel: Panel, term: Any) -> None:
        self.kind = kind  # "app" or "shell"
        self.handle = handle
        self.panel = panel
        self.term = term
        self.closed = False

    @property
    def is_main(self) -> bool:
        return self.handle is None

    @property
    def running(self) -> bool:
        term = self.term
        return (getattr(term, "_proc", None) is not None
                and getattr(term, "_exited", False) is False)

    def needs_confirm(self) -> bool:
        """Closing would end something the user may care about: a hosted
        program that still runs, or a shell busy with a command (a shell idle
        at its prompt is not asked about; Windows can't tell, so it asks)."""
        if not self.running:
            return False
        if self.kind == "app":
            return True
        return getattr(self.term, "child_in_foreground", None) is not True

    def is_active(self, backend: Any) -> bool:
        if self.handle is None:
            return bool(backend.is_main_window_active())
        return bool(self.handle.is_active())


class HostApp:
    def __init__(self, config: HostConfig, backend_name: str) -> None:
        self.config = config
        self.backend_name = backend_name
        self.be: Any = None
        self.sessions: list[Session] = []
        self.front: Session | None = None
        self.font_size = config.font_size
        self.result = 0
        self.first: Session | None = None
        self._quitting = False
        self._asking = False

    # --- sessions -------------------------------------------------------------

    def _argv_env(self, kind: str) -> tuple[list[str] | None, dict[str, str] | None]:
        if kind == "app":
            return (self.config.argv or None), child_env(self.config)
        return None, None  # the user's login shell, our own environment

    def _make_term(self, session_ref: list, kind: str) -> Any:
        from . import _terminal

        argv, env = self._argv_env(kind)
        cwd = self.config.cwd if kind == "app" else (self.config.cwd or os.path.expanduser("~"))
        return _terminal.HostTerminalView(
            argv, cwd=cwd, env=env,
            on_exit=lambda code: self._on_exit(session_ref[0], code),
            on_title=(lambda title: self._on_title(session_ref[0], title))
            if self.config.follow_title else None,
            padding_px=self.config.padding_px,
            term_program=("tuihost", __version__),
        )

    def _base_title(self, kind: str) -> str:
        return self.config.title if kind == "app" else f"{self.config.title} — Shell"

    def _attach(self, kind: str, handle: Any, panel: Panel) -> Session:
        ref: list = [None]
        term = self._make_term(ref, kind)
        session = Session(kind, handle, panel, term)
        ref[0] = session
        panel.set_layout(VSplit(Item(term, weight=1, hints={"surface": "content"})))
        panel.focus(term)
        self.sessions.append(session)
        self.front = session
        return session

    def new_window(self, kind: str = "app") -> Session:
        be = self.be
        main_free = not any(s.is_main for s in self.sessions)
        if main_free:
            # Reuse the main window (hidden when its session closed): it keeps
            # its remembered frame.
            session = self._attach(kind, None, self.main_panel)
            window.set_title(be, None, self._base_title(kind))
            be.show_main_window()
        else:
            front = self.front if self.front in self.sessions else None
            cols, rows = (front.panel.backend.size_units if front is None or front.is_main
                          else front.handle.size_units)
            handle = be.create_window(int(cols), int(rows), title=self._base_title(kind))
            session_box: list = [None]
            handle.on_event = lambda event: self._on_event(session_box[0], event)
            handle.on_close = lambda: self._on_closed(session_box[0])
            panel = Panel(be, window=handle)
            session = self._attach(kind, handle, panel)
            session_box[0] = session
            window.install_close_guard(be, handle, lambda: self.request_close(session))
            window.cascade(be, None if front is None else front.handle, handle)
            handle.show()
        session.panel.render()
        return session

    def front_session(self) -> Session | None:
        for session in self.sessions:
            if session.is_active(self.be):
                return session
        return self.front if self.front in self.sessions else (
            self.sessions[-1] if self.sessions else None)

    # --- closing --------------------------------------------------------------

    def _confirm(self, session: Session, message: str, button: str, then) -> None:
        from puikit.widgets import show_message_box

        if self._asking:
            return
        self._asking = True

        def done(choice: str) -> None:
            self._asking = False
            session.panel.focus(session.term)
            if choice == button:
                then()
            else:
                session.panel.render()

        show_message_box(session.panel, message, title=self.config.title,
                         buttons=(button, "Cancel"), icon="warning",
                         default=1, cancel=1, on_result=done)
        session.panel.render()

    def request_close(self, session: Session | None) -> None:
        """The user asked to close a window: ask first if something runs."""
        if session is None or session.closed:
            return
        if self.config.confirm_close and session.needs_confirm():
            what = ("A program is still running" if session.kind == "shell"
                    else f"{self.config.title} is still running")
            self._confirm(session, f"{what} in this window.\n\nClose it?", "Close",
                          lambda: self.close_session(session))
        else:
            self.close_session(session)

    def close_session(self, session: Session) -> None:
        if session.closed:
            return
        session.closed = True
        session.term.close()
        if session in self.sessions:
            self.sessions.remove(session)
        if self.front is session:
            self.front = self.sessions[-1] if self.sessions else None
        if not self.sessions:
            self.be.quit()
            return
        if session.is_main:
            self.be.hide_main_window()
        else:
            window.release_close_guard(self.be, session.handle)
            if not getattr(session.handle, "closed", False):
                session.handle.close()

    def _on_closed(self, session: Session | None) -> None:
        """A secondary window closed without asking us (no close guard)."""
        if session is not None and not session.closed:
            self.close_session(session)

    def request_quit(self) -> None:
        if self._quitting:
            return
        busy = [s for s in self.sessions if s.needs_confirm()] if self.config.confirm_close else []
        if not busy:
            self.quit()
            return
        front = self.front_session() or busy[0]
        n = len(busy)
        message = (f"{n} sessions are still running.\n\nQuit {self.config.title}?" if n > 1
                   else f"A session is still running.\n\nQuit {self.config.title}?")
        self._confirm(front, message, "Quit", self.quit)

    def quit(self) -> None:
        self._quitting = True
        self.be.quit()

    # --- events ---------------------------------------------------------------

    def _on_exit(self, session: Session | None, code: int | None) -> None:
        if session is None:
            return
        if session is self.first:
            self.result = 1 if code is None else code
        # A shell window closes whatever the shell's status (a bare ``exit``
        # returns the last command's); --keep-open is for the hosted program.
        if session.kind == "shell" or self.config.should_close(code):
            self.close_session(session)

    def _on_title(self, session: Session | None, title: str) -> None:
        if session is None or session.closed:
            return
        window.set_title(self.be, session.handle, self._window_title(session, title))

    def _window_title(self, session: Session, program_title: str) -> str:
        base = self._base_title(session.kind)
        if not program_title or program_title == base:
            return base
        return f"{base} — {program_title}"

    def _on_event(self, session: Session | None, event: Any) -> None:
        if session is None or session.closed:
            return
        if event.type in (EventType.KEY, EventType.MOUSE_DOWN, EventType.MOUSE_CLICK):
            self.front = session
        action = host_action(event)
        if action is not None:
            self.actions[action]()
            return
        if session.panel.dispatch_event(event) or event.type is EventType.RESIZE:
            session.panel.render()

    def _main_event(self, event: Any) -> None:
        main = next((s for s in self.sessions if s.is_main), None)
        if main is not None:
            self._on_event(main, event)
        elif event.type is EventType.RESIZE:
            self.main_panel.render()

    # --- zoom, clipboard, about -----------------------------------------------

    def set_font_size(self, size: float | None) -> None:
        if size is not None:
            size = min(MAX_FONT_SIZE, max(MIN_FONT_SIZE, size))
        if size == self.font_size:
            return
        self.font_size = size
        # App-wide: windows share the backend's base font. Each keeps its pixel
        # size, so its grid gains or loses cells and its program gets a resize.
        self.be.set_base_font(Font(size=size or DEFAULT_FONT_SIZE, monospace=True))
        if self.config.remember_window:
            state.save(self.config.app_id, font_size=size)
        for session in self.sessions:
            session.panel.render()

    def zoom(self, step: float) -> None:
        self.set_font_size((self.font_size or DEFAULT_FONT_SIZE) + step)

    def about(self) -> None:
        from puikit.widgets import show_message_box

        session = self.front_session()
        if session is None:
            return
        show_message_box(session.panel, about_text(self.config), title="About",
                         on_result=lambda _b: session.panel.focus(session.term))
        session.panel.render()

    def _with_front(self, fn):
        def run() -> None:
            session = self.front_session()
            if session is not None:
                fn(session)
        return run

    # --- run ------------------------------------------------------------------

    def run(self) -> int:
        from puikit.widgets.terminal_view import available

        why = available()
        if why is not None:
            raise TerminalUnavailable(f"embedded terminal unavailable: {why}")

        config = self.config
        self.be = be = create_backend(self.backend_name, **backend_kwargs(self.backend_name, config))
        self.actions = {
            "new_window": lambda: self.new_window("app"),
            "new_shell": lambda: self.new_window("shell" if config.shell_windows else "app"),
            "close_window": self._with_front(self.request_close),
            "copy": self._with_front(lambda s: s.term.copy_selection()),
            "paste": self._with_front(lambda s: s.term.paste()),
            "bigger": lambda: self.zoom(1),
            "smaller": lambda: self.zoom(-1),
            "reset": lambda: self.set_font_size(None),
            "about": self.about,
            "quit": self.request_quit,
        }
        with be:
            window.route_text_input_to_key_window(be)
            self.main_panel = Panel(be)
            main = self.first = self.new_window("app")
            if IS_MAC:
                # macOS: the main window's close button comes to the guard;
                # Quit (menu, Cmd+Q, Dock) to the quit handler.
                window.install_close_guard(be, None, lambda: self.request_close(
                    next((s for s in self.sessions if s.is_main), None)))
                be.set_quit_handler(self.request_quit, shortcut="Cmd+Q")
            else:
                # Windows: the main window's close button is the quit request.
                be.set_quit_handler(lambda: self.request_close(
                    next((s for s in self.sessions if s.is_main), None)))
            self.main_panel.set_menu_bar(build_menu(config, self.actions))
            try:
                main.panel.render()
                be.run_event_loop(self._main_event)
            finally:
                for session in list(self.sessions):
                    session.closed = True
                    session.term.close()
        return self.result


def run(config: HostConfig, backend: str = "gui") -> int:
    """Open the host window and run until the last window closes. Returns the
    first window's program's exit code (0 if it was still running, 1 if it was
    killed by a signal)."""
    config = dataclasses.replace(config, font_size=resolve_font_size(config))
    return HostApp(config, backend).run()

"""Native window helpers PuiKit (1.36) does not expose publicly.

They reach into the backends' native handles (macOS ``NSWindow``, Win32
``HWND``); each is a no-op where there is no native window (memory/TUI).
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any

#: Close guards must outlive their windows: NSWindow holds its delegate weakly.
_GUARDS: dict[int, Any] = {}
_GUARD_CLASS: Any = None


def _nswindow(backend: Any, handle: Any) -> Any:
    """The NSWindow of ``handle`` (a secondary window) or of the main window."""
    if sys.platform != "darwin":
        return None
    window = getattr(handle, "nswindow", None) if handle is not None else getattr(backend, "_window", None)
    return window if window is not None and hasattr(window, "setTitle_") else None


def set_title(backend: Any, handle: Any, title: str) -> bool:
    """Retitle a window; ``handle`` None is the main window (PuiKit only takes
    its ``title=`` at construction). False where there is no native window."""
    if handle is not None:
        handle.set_title(title)
        return True
    window = _nswindow(backend, None)
    if window is not None:
        window.setTitle_(title)
        return True
    hwnd = getattr(backend, "_hwnd", 0)
    if hwnd and sys.platform == "win32":
        from puikit.backends import _win32_native as native

        native.user32.SetWindowTextW(hwnd, title)
        return True
    return False


def set_main_title(backend: Any, title: str) -> bool:
    return set_title(backend, None, title)


def cascade(backend: Any, front: Any, new: Any, step: float = 24.0) -> None:
    """Place the new secondary window ``new`` down and right of ``front`` (a
    handle, or None for the main window), like a document app's new window."""
    src, dst = _nswindow(backend, front), _nswindow(backend, new)
    if src is not None and dst is not None:
        f = src.frame()  # AppKit: bottom-left origin
        dst.setFrameTopLeftPoint_((f.origin.x + step, f.origin.y + f.size.height - step))
        return
    if front is not None and hasattr(front, "frame_px"):
        frame = front.frame_px()
        if frame is not None:
            new.move_to_px(frame[0] + step, frame[1] + step)


def _guard_class() -> Any:
    """NSWindowDelegate that asks before the close button closes a window and
    forwards everything else to the backend's own delegate."""
    global _GUARD_CLASS
    if _GUARD_CLASS is not None:
        return _GUARD_CLASS
    import objc
    from Foundation import NSObject

    def forward(guard, name, notification):
        inner = guard.inner
        if inner is not None and inner.respondsToSelector_(name.replace("_", ":")):
            getattr(inner, name)(notification)

    class TuiHostCloseGuard(NSObject):
        inner = None
        on_request = None

        def initWithInner_(self, inner):
            # Two-argument objc.super: the zero-argument form needs a frame,
            # which Nuitka-compiled code lacks.
            self = objc.super(TuiHostCloseGuard, self).init()
            if self is None:
                return None
            self.inner = inner
            self.on_request = None
            return self

        def windowShouldClose_(self, sender):
            if self.on_request is not None:
                self.on_request()
                return False  # tuihost closes (or hides) it itself
            return True

        def windowWillClose_(self, notification):
            forward(self, "windowWillClose_", notification)

        def windowDidResize_(self, notification):
            forward(self, "windowDidResize_", notification)

        def windowWillStartLiveResize_(self, notification):
            forward(self, "windowWillStartLiveResize_", notification)

        def windowDidEndLiveResize_(self, notification):
            forward(self, "windowDidEndLiveResize_", notification)

    _GUARD_CLASS = TuiHostCloseGuard
    return _GUARD_CLASS


def install_close_guard(backend: Any, handle: Any, on_request: Callable[[], None]) -> bool:
    """Route the user's close request for a window (``handle`` None: the main
    window) to ``on_request`` instead of closing it; tuihost then closes it
    itself, after asking if needed. Returns False where it can't (then the
    window closes as PuiKit decides).

    - macOS: a delegate in front of PuiKit's (``windowShouldClose:``).
    - Windows: a secondary's WM_CLOSE calls ``handle._on_user_close``; the main
      window's comes as a quit request (``set_quit_handler``), handled by the app.
    """
    window = _nswindow(backend, handle)
    if window is not None:
        guard = _guard_class().alloc().initWithInner_(window.delegate())
        guard.on_request = on_request
        window.setDelegate_(guard)
        _GUARDS[id(window)] = guard
        return True
    if sys.platform == "win32" and handle is not None and hasattr(handle, "_on_user_close"):
        handle._on_user_close = on_request
        return True
    return False


def release_close_guard(backend: Any, handle: Any) -> None:
    window = _nswindow(backend, handle)
    if window is not None:
        guard = _GUARDS.pop(id(window), None)
        if guard is not None:
            window.setDelegate_(guard.inner)


def _key_responder() -> Any:
    from AppKit import NSApp

    key = NSApp.keyWindow()
    return key.firstResponder() if key is not None else None


def route_text_input_to_key_window(backend: Any,
                                   key_responder: Callable[[], Any] | None = None) -> bool:
    """Make PuiKit's text-input switch follow the window that has the keyboard.

    PuiKit (1.36) keeps one app-wide text-input flag and, when a panel turns it
    on, activates the *main* window's input context. With several windows each
    panel does that on its first draw, so typing in the new window went to the
    main window. After PuiKit's call, the key window's view re-syncs its own
    context (activate or deactivate per the flag). macOS only; False elsewhere.
    """
    main_view = getattr(backend, "_view", None)
    if _nswindow(backend, None) is None and key_responder is None:
        return False
    responder_of = key_responder or _key_responder
    begin, end = backend.begin_text_input, backend.end_text_input

    def resync() -> None:
        responder = responder_of()
        if responder is not None and responder is not main_view \
                and hasattr(responder, "_sync_input_context"):
            responder._sync_input_context()

    def begin_text_input() -> None:
        begin()
        resync()

    def end_text_input() -> None:
        end()
        resync()

    backend.begin_text_input = begin_text_input
    backend.end_text_input = end_text_input
    return True

"""Native window helpers PuiKit (1.36) does not expose publicly."""

from __future__ import annotations

import sys
from typing import Any


def set_main_title(backend: Any, title: str) -> bool:
    """Retitle the backend's main window after it opened (PuiKit only takes
    ``title=`` at construction). Returns False where there is no native window."""
    window = getattr(backend, "_window", None)  # MacOSBackend: NSWindow
    if window is not None and hasattr(window, "setTitle_"):
        window.setTitle_(title)
        return True
    hwnd = getattr(backend, "_hwnd", 0)  # WindowsBackend: HWND
    if hwnd and sys.platform == "win32":
        from puikit.backends import _win32_native as native

        native.user32.SetWindowTextW(hwnd, title)
        return True
    return False

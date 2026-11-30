"""Per-app settings remembered between runs (currently the font size).

Stored as JSON, one entry per app id, in the platform's per-user config dir:
macOS ``~/Library/Application Support/tuihost``, Windows ``%APPDATA%\\tuihost``,
elsewhere ``$XDG_CONFIG_HOME/tuihost`` (``~/.config/tuihost``).
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any


def state_dir() -> str:
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    elif sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "tuihost")


def _path(directory: str | None) -> str:
    return os.path.join(directory or state_dir(), "state.json")


def _read(path: str) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load(app_id: str, directory: str | None = None) -> dict[str, Any]:
    entry = _read(_path(directory)).get(app_id)
    return entry if isinstance(entry, dict) else {}


def save(app_id: str, directory: str | None = None, **values: Any) -> None:
    """Merge ``values`` into ``app_id``'s entry. Failures are ignored: losing a
    remembered setting must never stop the app."""
    path = _path(directory)
    data = _read(path)
    entry = data.get(app_id) if isinstance(data.get(app_id), dict) else {}
    entry.update(values)
    data[app_id] = entry
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except OSError:
        pass

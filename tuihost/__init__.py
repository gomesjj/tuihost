"""TUI Host - runs any TUI as a child process on a PTY."""

__version__ = "0.4.3"

from .config import HostConfig  # noqa: E402


def run(config: HostConfig, backend: str = "gui") -> int:
    from .app import run as _run

    return _run(config, backend)


__all__ = ["HostConfig", "run", "__version__"]

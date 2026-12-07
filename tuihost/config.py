"""Host configuration."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

DEFAULT_TITLE = "TUI Host"
DEFAULT_COLS = 120
DEFAULT_ROWS = 36
#: PuiKit's macOS and Windows default base font size (points).
DEFAULT_FONT_SIZE = 12.0
MIN_FONT_SIZE, MAX_FONT_SIZE = 8.0, 36.0

#: What happens to the window when the child exits.
#: ``close``: always close; ``on-error``: stay open on a non-zero exit;
#: ``always``: always stay open (Enter restarts the child).
KEEP_OPEN_CHOICES = ("close", "on-error", "always")


@dataclass
class HostConfig:
    #: Command to run; empty means the user's default shell.
    argv: list[str] = field(default_factory=list)
    title: str = DEFAULT_TITLE
    cols: int = DEFAULT_COLS
    rows: int = DEFAULT_ROWS
    font_size: float | None = None
    cwd: str | None = None
    #: Extra variables merged over the inherited environment.
    env: dict[str, str] = field(default_factory=dict)
    keep_open: str = "on-error"
    padding_px: float = 4.0
    #: Window title follows the program's own (OSC 0/2) title.
    follow_title: bool = True
    #: Restore/save the window frame and font size between runs.
    remember_window: bool = True
    #: Restore/save the window frame (off when a size was given explicitly).
    remember_frame: bool = True
    #: Offer "New Shell Window" (a login shell) next to "New Window".
    shell_windows: bool = True
    #: Ask before closing a window (or quitting) while its program runs.
    confirm_close: bool = True

    def __post_init__(self) -> None:
        if self.cols < 20 or self.rows < 5:
            raise ValueError("window must be at least 20 columns by 5 rows")
        if self.keep_open not in KEEP_OPEN_CHOICES:
            raise ValueError(f"keep_open must be one of {KEEP_OPEN_CHOICES}")

    @property
    def app_id(self) -> str:
        """Key for remembered settings, derived from the title."""
        return re.sub(r"[^a-z0-9]+", "-", self.title.lower()).strip("-") or "tuihost"

    @property
    def frame_autosave_name(self) -> str | None:
        if not (self.remember_window and self.remember_frame):
            return None
        return f"tuihost.{self.app_id}"

    def window_title(self, program_title: str) -> str:
        if not self.follow_title or not program_title or program_title == self.title:
            return self.title
        return f"{self.title} — {program_title}"

    def should_close(self, exit_code: int | None) -> bool:
        """Whether the window closes when the child exits with ``exit_code``
        (None: killed by a signal, treated as an error)."""
        if self.keep_open == "close":
            return True
        if self.keep_open == "always":
            return False
        return exit_code == 0

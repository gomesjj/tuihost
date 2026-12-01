"""TerminalView with terminal size reports.

PuiKit (1.36) does not set libghostty-vt's size callback, so the terminal
never answers XTWINOPS size queries (CSI 14/16/18 t) or sends the in-band
size report (mode 2048). Textual still sees mode 2048 as supported, turns on
SGR-pixel mouse reporting (1016) and waits for the report to learn the
pixel-to-cell ratio; without it every mouse coordinate is read as a cell
number far off-screen, so no mouse input works.

The callback reports PuiKit's mouse-encoder cell size (``_MCELL_W`` x
``_MCELL_H``), so pixel positions and the reported size share one scale.
Remove once PuiKit sets the callback itself.
"""

from __future__ import annotations

import ctypes as C

from puikit import _ghostty as G
from puikit.widgets.terminal_view import TerminalView

# libghostty-vt 1.0.1 include/ghostty/vt/terminal.h
OPT_SIZE = 7          # GHOSTTY_TERMINAL_OPT_SIZE
DATA_COLS = 1         # GHOSTTY_TERMINAL_DATA_COLS (uint16_t)
DATA_ROWS = 2         # GHOSTTY_TERMINAL_DATA_ROWS (uint16_t)


class SizeReportSize(C.Structure):
    """GhosttySizeReportSize (frozen by libghostty-vt)."""

    _fields_ = [("rows", C.c_uint16), ("columns", C.c_uint16),
                ("cell_width", C.c_uint32), ("cell_height", C.c_uint32)]


SizeFn = C.CFUNCTYPE(C.c_bool, C.c_void_p, C.c_void_p, C.POINTER(SizeReportSize))


def install_size_reports(term: G.Terminal) -> None:
    """Make ``term`` answer size queries; no-op if a callback is already set."""
    if getattr(term, "_cb_size", None) is not None:
        return
    lib = term._lib

    def _size(handle, _userdata, out) -> bool:
        if not out:
            return False
        cols, rows = C.c_uint16(), C.c_uint16()
        # Read the live size: during a resize the report is sent before
        # G.Terminal updates its own cols/rows.
        if (lib.ghostty_terminal_get(handle, DATA_COLS, C.byref(cols)) != G.SUCCESS
                or lib.ghostty_terminal_get(handle, DATA_ROWS, C.byref(rows)) != G.SUCCESS):
            cols.value, rows.value = term.cols, term.rows
        size = out.contents
        size.columns, size.rows = cols.value, rows.value
        size.cell_width, size.cell_height = G._MCELL_W, G._MCELL_H
        return True

    # The CFUNCTYPE object must outlive the terminal.
    term._cb_size = SizeFn(_size)
    lib.ghostty_terminal_set(term._h, OPT_SIZE, C.cast(term._cb_size, C.c_void_p))


class HostTerminalView(TerminalView):
    def _start_on(self, panel, theme, cols, rows) -> None:
        # The child is already running when the base call returns, but its output
        # is fed to the terminal later on the UI thread, so no query is missed.
        # Explicit base call: zero-argument super() fails in Nuitka builds on
        # Python 3.15 ("super(): arg[0] deleted").
        TerminalView._start_on(self, panel, theme, cols, rows)
        if self._term is not None:
            install_size_reports(self._term)

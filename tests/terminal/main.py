"""Minimal PuiKit app: a single text label.

Run from the repository root:

    python examples/hello_world/main.py            # TUI (curses)
    python examples/hello_world/main.py --backend gui --font-size 18   # GUI
    python examples/hello_world/main.py --backend memory   # headless smoke test
"""

import argparse
import os

from puikit import EventType, Font, Panel, Item, VSplit, Style, TextAttribute
from puikit.backends import create_backend
from puikit.widgets import Label, LayoutView, Widget

_TERMINAL = None 

DIM = Style(attr=TextAttribute.DIM)
BOLD = Style(attr=TextAttribute.BOLD)

# Pane background colors, following the VS Code Dark+ palette: a dark title
# bar, a slightly lighter sidebar, the near-black editor body, and an accent
# blue status bar. GUI renders the exact RGB; TUI approximates via xterm-256.
TITLE_BG = (60, 60, 60)      # title bar      #3C3C3C
NAV_BG = (37, 37, 38)        # sidebar        #252526
CONTENT_BG = (30, 30, 30)    # editor body    #1E1E1E
STATUS_BG = (0, 122, 204)    # status bar      #007ACC (accent)
STATUS_FG = Style(fg=(255, 255, 255), bg=STATUS_BG)


class _TerminalStats(Widget):
    """One status line under the terminal: title, cwd and the redraw cost the
    prototype is meant to measure (rows rebuilt from libghostty, ms)."""

    def __init__(self, term) -> None:
        self.term = term

    def draw(self, ctx) -> None:
        theme = ctx.theme
        muted = theme.muted_text if theme else None
        st = self.term.stats
        size = (f"{self.term._term.cols}x{self.term._term.rows}"
                if self.term._term is not None else "-")
        text = (f"{size} · rows rebuilt {st['rows_rebuilt']:>3} · "
                f"update {st['last_update_ms']:5.1f} ms · draw {st['last_draw_ms']:5.1f} ms"
                f" · {self.term.title or '-'}")
        ctx.draw_text(0, 0, text[: ctx.width], Style(fg=muted, attr=TextAttribute.DIM))


def build_terminal_page(panel: Panel) -> VSplit:
    # Prototype for xefm#900: libghostty-vt does the emulation, a pty runs the
    # shell, and TerminalView draws the cells through the ordinary DrawContext.
    global _TERMINAL
    from puikit.widgets.terminal_view import TerminalView, available
    if _TERMINAL is None:
        _TERMINAL = TerminalView(cwd=os.path.expanduser("~"))
    why = available()
    intro = Label(
        "Embedded terminal (libghostty-vt + pty) - Tab here or click to type; "
        "Tab stays in the shell, click the list to leave. Cmd-Q quits."
        if why is None else f"Unavailable: {why}",
        DIM,
    )
    return VSplit(
        Item(intro, size="content"),
        Item(_TERMINAL, weight=1, hints={"surface": "content"}),
        Item(_TerminalStats(_TERMINAL), size=1),
        gap=1,
    )

def main() -> None:
    parser = argparse.ArgumentParser(description="PuiKit hello world")
    parser.add_argument("--backend", default="tui", help="backend name (tui, gui, web, memory)")
    parser.add_argument(
        "--font-size",
        type=float,
        default=None,
        help="base font size in points (GUI/web only; sets the base unit grid)",
    )
    args = parser.parse_args()

    kwargs = {}
    if args.font_size is not None and args.backend in (
        "gui", "macos", "windows", "win32", "web", "webbrowser", "browser"
    ):
        kwargs["base_font"] = Font(size=args.font_size, monospace=True)
    backend = create_backend(args.backend, **kwargs)
    with backend:
        panel = Panel(backend)
        content = LayoutView(VSplit(), margin_px=8, margin_units=1)
        content.set_layout(build_terminal_page(panel))
        panel.render()

        def on_event(event) -> None:
            if event.type is EventType.KEY and event.key in ("q", "escape"):
                backend.quit()
                return
            panel.dispatch_event(event)
            panel.render()

        backend.run_event_loop(on_event)

    if args.backend == "memory":
        for line in backend.snapshot()[:5]:
            print(line.rstrip())


if __name__ == "__main__":
    main()

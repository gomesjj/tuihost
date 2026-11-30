"""Run the TUI host from a checkout, like PuiKit's examples:

    python main.py                              # your shell, native window (macOS/Windows)
    python main.py --backend tui                # nested in the current terminal
    python main.py --title "F5 Browser" -- f5-browser
    python main.py --backend memory             # headless smoke test
"""

import sys

from tuihost.cli import main

if __name__ == "__main__":
    sys.exit(main())

"""Mouse probe: run inside tuihost to see which mouse bytes reach a program.

    python -m tuihost -- python3 tests/manual/mouse_probe.py            # SGR cells (1006)
    python -m tuihost -- python3 tests/manual/mouse_probe.py --pixels   # SGR pixels (1016)

Enables click/drag/all-motion tracking like Textual does, then prints each read
from stdin. Click, drag, scroll and move the mouse; press q to quit.
POSIX only (uses termios).
"""

import os
import sys
import termios
import tty

pixels = "--pixels" in sys.argv
modes = ["1000", "1002", "1003", "1006"] + (["1016"] if pixels else [])
on = "".join(f"\x1b[?{m}h" for m in modes)
off = "".join(f"\x1b[?{m}l" for m in reversed(modes))

fd = sys.stdin.fileno()
saved = termios.tcgetattr(fd)
print(f"TERM={os.environ.get('TERM')} TERM_PROGRAM={os.environ.get('TERM_PROGRAM')} "
      f"modes={','.join(modes)} - q quits\r")
try:
    tty.setraw(fd)
    sys.stdout.write(on)
    sys.stdout.flush()
    while True:
        data = os.read(fd, 1024)
        if data == b"q":
            break
        sys.stdout.write(repr(data) + "\r\n")
        sys.stdout.flush()
finally:
    sys.stdout.write(off)
    sys.stdout.flush()
    termios.tcsetattr(fd, termios.TCSADRAIN, saved)

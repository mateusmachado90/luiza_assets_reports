"""Says what a command is doing, so that a slow step doesn't look stuck (issue #71).

The messages come from the code that is slow, so every command that uses it has them. On a terminal, the
count and the seconds are updated in place. Anywhere else, such as a file or a pipe, each step is one line.
Texts must be safe to paste in public: no names or values, only counts.
"""

import sys
import time
from contextlib import contextmanager
from threading import Event, Thread

REDRAW_SECONDS = 0.2


def step(text):
    """For a short step, or one that prints its own messages."""
    print(f"{text}...", flush=True)


@contextmanager
def counter(text, total=None, unit=None):
    """Show the seconds, and the count if there is a unit. Yield a function that adds to the count.

    total is None when it isn't known. Nothing else may be printed inside, as it would break the line.
    """
    if not sys.stdout.isatty():
        step(text if total is None else f"{text} ({total} {unit})")
        yield lambda amount=1: None
        return
    done, start, finished = 0, time.monotonic(), Event()

    def advance(amount=1):
        nonlocal done
        done += amount

    def draw():
        count = "" if unit is None else f"{done:.0f} {unit}, " if total is None else f"{done:.0f} of {total} {unit}, "
        print(f"\r{text}: {count}{time.monotonic() - start:.0f} s", end="", flush=True)

    def redraw():  # In a thread, so the seconds move even while one item takes long.
        while not finished.wait(REDRAW_SECONDS):
            draw()

    draw()
    thread = Thread(target=redraw, daemon=True)
    thread.start()
    try:
        yield advance
    finally:  # Also after an error, so that its message starts on a new line.
        finished.set()
        thread.join()
        draw()
        print(flush=True)


@contextmanager
def track(items, text, unit, total=None):
    """Yield the same items, counting each one when the next is asked for."""
    with counter(text, len(items) if total is None else total, unit) as advance:
        def counted():
            for item in items:
                yield item
                advance()

        yield counted()

"""The progress messages: in place on a terminal, one line per step anywhere else."""

import io
import re
import time
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from luiza_reports import progress


class Terminal(io.StringIO):
    def isatty(self):
        return True


class ProgressTest(unittest.TestCase):
    def test_a_terminal_shows_the_count_in_place(self):
        with redirect_stdout(Terminal()) as output, progress.track(["a", "b"], "Reading", "files") as items:
            self.assertEqual(list(items), ["a", "b"])
        self.assertRegex(output.getvalue(), r"^\rReading: 0 of 2 files, 0 s\r(.*\r)?Reading: 2 of 2 files, \d+ s\n$")

    def test_the_line_moves_during_one_long_item(self):
        with (
            patch.object(progress, "REDRAW_SECONDS", 0.001),
            redirect_stdout(Terminal()) as output,
            progress.counter("Reading"),
        ):
            deadline = time.monotonic() + 5
            while output.getvalue().count("\r") < 4 and time.monotonic() < deadline:
                time.sleep(0.001)
            self.assertGreaterEqual(output.getvalue().count("\r"), 4)
        self.assertTrue(re.search(r"\rReading: \d+ s\n$", output.getvalue()))

    def test_a_pipe_gets_one_line(self):
        with redirect_stdout(io.StringIO()) as output, progress.track(["a", "b"], "Reading", "files") as items:
            self.assertEqual(list(items), ["a", "b"])
        self.assertEqual(output.getvalue(), "Reading (2 files)...\n")

    def test_an_error_starts_on_a_new_line(self):
        with redirect_stdout(Terminal()) as output, self.assertRaises(ValueError):
            with progress.track(["a", "b"], "Reading", "files") as items:
                for _ in items:
                    raise ValueError
        self.assertRegex(output.getvalue(), r"Reading: 0 of 2 files, \d+ s\n$")

    def test_a_download_of_unknown_size(self):
        with redirect_stdout(Terminal()) as output, progress.counter("Downloading", None, "MB") as advance:
            advance(1.0)
            advance(0.6)
        self.assertRegex(output.getvalue(), r"\rDownloading: 2 MB, \d+ s\n$")
        with redirect_stdout(io.StringIO()) as output, progress.counter("Downloading", None, "MB") as advance:
            advance(1.0)
        self.assertEqual(output.getvalue(), "Downloading...\n")


if __name__ == "__main__":
    unittest.main()

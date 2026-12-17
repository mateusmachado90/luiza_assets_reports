"""Read the trading notes and show how many could be parsed.

Prints only counts, so the output is safe to paste in this public repo.

Usage:
  LUIZA_NOTES_DIR=<folder> uv run scripts/check_notes.py

Exit status: 0 everything was read, 2 the check is incomplete.
"""

import argparse
import os
import sys
from collections import Counter

from note_files import NotesError, read_folder
from note_parsers import scan_files


def coverage(scan):
    lines = [
        f"PDF files:        {scan.pdfs}",
        f"Not PDF, unread:  {len(scan.not_read)}",
        f"Duplicate notes:  {len(scan.duplicates)}",
    ]
    for layout, count in sorted(Counter(note.layout for note in scan.notes).items()):
        lines.append(f"  {layout}: {count} notes")
    lines.append(f"Trades read:      {len(scan.trades)}")
    for reason, count in sorted(Counter(reason for _, reason in scan.problems).items()):
        lines.append(f"NOT PARSED:       {count} files, {reason}")
    return "\n".join(lines)


def run(args):
    folder = os.environ.get("LUIZA_NOTES_DIR")
    if not folder:
        raise NotesError("Set LUIZA_NOTES_DIR to the folder of trading notes. See README.md.")
    scan = scan_files(read_folder(folder))
    if not scan.pdfs:
        raise NotesError("The notes folder has no PDF files.")
    print(coverage(scan))
    return 2 if scan.problems else 0


def main(argv=None):
    args = argparse.ArgumentParser(description=__doc__).parse_args(argv)
    try:
        return run(args)
    except NotesError as error:
        print(f"Error: {error}", file=sys.stderr)
    except Exception as error:  # A traceback could show paths or values from the notes.
        print(f"Error: unexpected failure ({type(error).__name__}).", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())

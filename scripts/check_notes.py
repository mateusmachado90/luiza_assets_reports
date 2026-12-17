"""Check the ledger against the trading notes, in both directions. Alert only.

Never writes to the sheet or to the notes folder. The terminal output has only
dates, row numbers, column names and counts. Names and values go to a private
report outside the repo.

Usage:
  uv run scripts/check_notes.py                  check the sheet against the notes
  uv run scripts/check_notes.py --notes-only     only test that the notes can be read
  uv run scripts/check_notes.py --report FILE    write the detailed report to FILE

Exit status: 0 nothing to report, 1 there are findings, 2 the check is incomplete.
"""

import argparse
import os
import sys

from ledger_source import LedgerError, read_sheet
from note_files import NotesError, read_folder
from note_findings import ALERTS, build_findings
from note_ledger import read_ledger
from note_matching import match_all
from note_parsers import scan_files
from note_report import (
    coverage,
    default_report_path,
    details,
    report_destination,
    summary,
    write_private,
)

OK, FINDINGS, INCOMPLETE = 0, 1, 2


def required_setting(name):
    if value := os.environ.get(name):
        return value
    raise NotesError(f"Set {name}. See README.md.")


def run(args):
    folder = required_setting("LUIZA_NOTES_DIR")
    target = url = None
    if not args.notes_only:  # Fail before the slow part.
        url = required_setting("LUIZA_SHEET_URL")
        target = report_destination(args.report or default_report_path(), folder)
    scan = scan_files(read_folder(folder))
    if not scan.pdfs:
        raise NotesError("The notes folder has no PDF files.")
    if args.notes_only:
        print(coverage(scan))
        return INCOMPLETE if scan.problems else OK

    ledger = read_ledger(read_sheet(url))
    result = match_all(scan.notes, ledger.rows)
    findings = build_findings(ledger, result)
    write_private(target, details(scan, findings))
    print(summary(scan, ledger, result, findings))
    print("\nNames and values are in the private report (see README.md).")
    if scan.problems:
        return INCOMPLETE
    return FINDINGS if any(found.category in ALERTS for found in findings) else OK


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--notes-only", action="store_true")
    parser.add_argument("--report", metavar="FILE")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (NotesError, LedgerError) as error:
        print(f"Error: {error}", file=sys.stderr)
    except Exception as error:  # A traceback could show paths or values from the notes.
        print(f"Error: unexpected failure ({type(error).__name__}).", file=sys.stderr)
    return INCOMPLETE


if __name__ == "__main__":
    sys.exit(main())

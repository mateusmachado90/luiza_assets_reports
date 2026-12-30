"""Validate the ledger in the sheet, and print what was found.

The terminal shows counts, row numbers and column names, which are safe to paste in
issues. Tickers and values go to the private report in output/, which git ignores.
Nothing is corrected: rows that can't be used are left out and listed as errors.

Usage:
  uv run check-ledger                 read the sheet in LUIZA_SHEET_URL
  uv run check-ledger --report FILE   write the detailed report to FILE

Exit status: 0 nothing to report, 1 warnings, 2 errors or a ledger that can't be read.
"""

import argparse
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from luiza_reports.ledger.validation import details, summary, validate
from luiza_reports.notes.files import NotesError
from luiza_reports.notes.report import report_destination, write_private
from luiza_reports.paths import OUTPUT
from luiza_reports.settings import setting
from luiza_reports.sources.sheet import LedgerError, read_sheet

OK, WARNINGS, ERRORS = 0, 1, 2


def run(args, rows=None):
    """rows: the sheet's rows, already read by monthly-post. None reads the sheet."""
    url = setting("LUIZA_SHEET_URL")
    if rows is None and not url:
        raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
    target = report_destination(args.report or OUTPUT / "ledger-validation.md")
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ledger = validate(read_sheet(url) if rows is None else rows, today)
    write_private(target, details(ledger))
    print(summary(ledger))
    print("\nNames and values are in the private report (see README.md).")
    return ERRORS if ledger.errors else WARNINGS if ledger.warnings else OK


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--report", metavar="FILE")
    try:
        return run(parser.parse_args(argv))
    except (NotesError, LedgerError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return ERRORS


if __name__ == "__main__":
    sys.exit(main())

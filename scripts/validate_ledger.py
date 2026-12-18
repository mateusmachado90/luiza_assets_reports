"""Validate the ledger in the sheet, and print what was found.

The terminal shows counts, row numbers and column names, which are safe to paste in
issues. Tickers and values go to the private report in output/, which git ignores.
Nothing is corrected: rows that can't be used are left out and listed as errors.

Usage:
  uv run scripts/validate_ledger.py                 read the sheet in LUIZA_SHEET_URL
  uv run scripts/validate_ledger.py --report FILE   write the detailed report to FILE

Exit status: 0 nothing to report, 1 warnings, 2 errors or a ledger that can't be read.
"""

import argparse
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from ledger_source import LedgerError, read_sheet
from ledger_validation import check_ledger, details, summary
from note_files import NotesError
from note_report import REPO, report_destination, write_private

OK, WARNINGS, ERRORS = 0, 1, 2


def run(args):
    url = os.environ.get("LUIZA_SHEET_URL")
    if not url:
        raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
    target = report_destination(args.report or REPO / "output" / "ledger-validation.md")
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ledger = check_ledger(read_sheet(url), today)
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

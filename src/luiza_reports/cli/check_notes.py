"""Check the ledger against the trading notes and the Caixinha statements, in both directions. Alert only.

The notes come from the Google Drive folder in LUIZA_NOTES_DRIVE_URL or, when
that is not set, from the local folder in LUIZA_NOTES_DIR.

Never writes to the sheet or to the notes folder. The terminal output has only
dates, row numbers, column names and counts. Names and values go to a private
report in output/, which git ignores.

Usage:
  uv run check-notes                  check the sheet against the notes
  uv run check-notes --notes-only     only test that the notes can be read
  uv run check-notes --report FILE    write the detailed report to FILE

Optional settings: ~/.config/luiza-reports/notes.json. See README.md.

Exit status: 0 nothing to report, 1 there are findings, 2 the check is incomplete.
"""

import argparse
import sys

from luiza_reports.notes.caixinha_check import check_caixinha
from luiza_reports.notes.config import apply_acknowledgements, assign_ids, config_path, load_config
from luiza_reports.notes.files import NotesError, prefetched
from luiza_reports.notes.findings import ALERTS, build_findings
from luiza_reports.notes.fund_balance import check_fund_balances
from luiza_reports.notes.ledger import read_ledger
from luiza_reports.notes.matching import match_all
from luiza_reports.notes.parsers import scan_files
from luiza_reports.notes.report import (
    coverage,
    default_report_path,
    details,
    report_destination,
    summary,
    write_private,
)
from luiza_reports.progress import track
from luiza_reports.settings import setting
from luiza_reports.sources.notes import notes_source
from luiza_reports.sources.sheet import LedgerError, read_sheet

OK, FINDINGS, INCOMPLETE = 0, 1, 2


def required_setting(name):
    if value := setting(name):
        return value
    raise NotesError(f"Set {name}. See README.md.")


def run(args):
    return check(args)[0]


def check(args, rows=None):
    """(exit status, statements). rows: the sheet's rows, already read by monthly-post, or None to read them.

    statements is (balances, None), or (None, why there are none), as load_balances returns them, so that
    monthly-post can value the Caixinha without downloading the statements again.
    """
    source, folder, read_notes = notes_source()
    target = url = None
    if not args.notes_only:  # Fail before the slow part.
        url = required_setting("LUIZA_SHEET_URL") if rows is None else None
        target = report_destination(args.report or default_report_path(), folder)
    config = load_config(config_path())
    print(f"Notes source:     {source}", flush=True)
    files = read_notes()
    print(f"Files listed:     {len(files)}", flush=True)
    with prefetched(files, config.is_excluded) as files, track(files, "Reading the notes", "files") as tracked:
        scan = scan_files(tracked, config.is_excluded)
    scan.unused_excludes = config.unused_excludes(file.name for file in files)
    if not scan.pdfs:
        raise NotesError("The notes folder has no PDF files.")
    if args.notes_only:
        print(coverage(scan))
        return INCOMPLETE if scan.problems else OK, None

    ledger = read_ledger(read_sheet(url) if rows is None else rows)
    result = match_all(scan.notes, ledger.rows, config.renames)
    findings = build_findings(ledger, result, config.renames, scan.notes, config.split_factor)
    findings += check_fund_balances(scan.notes, ledger.rows)
    if scan.balances:
        found, compared = check_caixinha(scan.balances, ledger.caixinha)
        findings += found
        ledger.uncovered = [number for number in ledger.uncovered if number not in compared]
    assign_ids(findings)
    stale = apply_acknowledgements(findings, config.acknowledged)
    write_private(target, details(scan, findings))
    print(summary(scan, ledger, result, findings, stale))
    print("\nNames and values are in the private report (see README.md).")
    statements = (scan.balances, None) if scan.balances else (None, "no statement in the notes folder")
    if scan.problems:
        return INCOMPLETE, statements
    alerts = any(found.category in ALERTS and not found.acknowledged for found in findings)
    return FINDINGS if alerts or (scan.balances and scan.balances.misnamed) else OK, statements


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

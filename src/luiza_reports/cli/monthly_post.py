"""Runs the monthly routine: the checks a post needs, then the pie, the return chart and the contribution post.

Reads the sheet in LUIZA_SHEET_URL, the notes folder and the B3 prices once each, and gives the same rows to
every step, so they all see the same ledger. Each step prints its usual summary, counts only, and writes its usual
private report to output/. The individual commands still exist, to look into one problem at a time.

Steps, in order:
  1. check-ledger          2. check-notes          3. check-events
  4. check-prices          5. check-fixed-income
  6. report (pie and return chart)                 7. post-contribution
A failure in steps 1 to 3 (exit status 2, such as ledger errors or notes that can't be read) stops the
routine before any image is drawn. Warnings and findings don't stop it, unless --strict is given.
Steps 4 and 5 never stop it: what they find also shows in the report, as positions left out.

Usage:
  uv run monthly-post                   the last month in the ledger
  uv run monthly-post --month 2029-03   another month's contribution post (the charts are always as of
                                        the last day with data)
  uv run monthly-post --skip-prices     skip check-prices (report then loads the B3 prices itself)
  uv run monthly-post --strict          also stop before the images when a check has warnings or findings

Exit status: 0 done and nothing to report, 1 done with warnings or findings, 2 a step failed or the
images were not drawn.
"""

import argparse
import sys
from argparse import Namespace

from luiza_reports.cli import (
    check_events,
    check_fixed_income,
    check_ledger,
    check_notes,
    check_prices,
    post_contribution,
    report,
)
from luiza_reports.cli.post_contribution import year_month
from luiza_reports.ledger.classes import ClassesError
from luiza_reports.ledger.events import EventsError
from luiza_reports.market.types import MarketDataError
from luiza_reports.notes.files import NotesError
from luiza_reports.report.render import RenderError
from luiza_reports.settings import setting
from luiza_reports.sources.sheet import LedgerError, read_sheet

OK, WARNINGS, FAILED = 0, 1, 2  # The same meaning in every step.
BLOCKING = {"check-ledger", "check-notes", "check-events"}  # Their failure stops the routine.
SAFE_ERRORS = (NotesError, LedgerError, MarketDataError, RenderError, EventsError, ClassesError)
WARNING_TEXT = {
    "check-ledger": "warnings",
    "check-notes": "findings",
    "check-events": "events missing",
    "check-prices": "findings",
    "check-fixed-income": "warnings",
    "report": "positions left out",
    "post-contribution": "contribution far from R$ 200",
}
REPORTS = {
    "check-ledger": "output/ledger-validation.md",
    "check-notes": "output/notes-check.md",
    "check-events": "output/events-check.md",
    "check-prices": "output/prices-check.md",
    "check-fixed-income": "output/fixed-income-check.md",
    "report": "output/report-details.md",
    "post-contribution": "output/post-details.md",
}


def guarded(step):
    """Run one step as its own command would, with its exit status. No traceback: it could show private values."""
    try:
        return step()
    except SAFE_ERRORS as error:  # Their messages have no names or values.
        print(f"Error: {error}", file=sys.stderr)
    except Exception as error:
        print(f"Error: unexpected failure ({type(error).__name__}).", file=sys.stderr)
    return FAILED


def blocker(results, strict):
    """The first check that stops the routine before the images, or None when they can be drawn."""
    for name, status in results.items():
        if (status == FAILED and name in BLOCKING) or (strict and status != OK):
            return name
    return None


def run(args):
    url = setting("LUIZA_SHEET_URL")
    if not url:
        raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
    rows = read_sheet(url)  # Once, so every step sees the same ledger.
    # The charts always have the whole history, month by month: only `report` itself can filter them (#85).
    command = Namespace(
        report=None, notes_only=False, month=args.month, start=None, end=None, resolution=report.MONTHLY
    )
    statements = prices = None  # Each is left for the later steps to load if its check fails or is skipped.

    def notes():
        nonlocal statements
        status, statements = check_notes.check(command, rows)
        return status

    def b3_prices():
        nonlocal prices
        status, prices = check_prices.run_and_share(command, rows)
        return status

    checks = [
        ("check-ledger", lambda: check_ledger.run(command, rows)),
        ("check-notes", notes),
        ("check-events", lambda: check_events.run(command, rows)),
        ("check-prices", None if args.skip_prices else b3_prices),
        ("check-fixed-income", lambda: check_fixed_income.run(command, rows, statements)),
    ]
    images = [
        ("report", lambda: report.run(command, rows, statements, prices)),
        ("post-contribution", lambda: post_contribution.run(command, rows)),
    ]
    results = {}
    for name, step in checks:
        if step:
            print(f"\n== {name} ==", flush=True)
            results[name] = guarded(step)
            if name == "check-ledger" and results[name] == FAILED:
                break  # Every other step would fail on the same ledger errors.
    stopped = blocker(results, args.strict)
    if not stopped:
        for name, step in images:
            print(f"\n== {name} ==", flush=True)
            results[name] = guarded(step)

    print("\n== Summary ==")
    for name, step in checks + images:
        if step is None:
            label = "skipped"
        elif name not in results:
            label = "not run"
        else:
            label = {OK: "ok", WARNINGS: WARNING_TEXT[name]}.get(results[name], "FAILED")
        written = results.get(name, FAILED) != FAILED  # A failed step may not have written its report.
        print(f"{name:20} {label:30} {REPORTS[name] if written else ''}".rstrip())
    if stopped:
        print(f"\nNo image was drawn: {stopped} must pass first. Its private report has the details.")
        return FAILED
    return max(results.values())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--month", metavar="YYYY-MM", type=year_month)
    parser.add_argument("--skip-prices", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except LedgerError as error:
        print(f"Error: {error}", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())

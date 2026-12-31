"""Draws the monthly contribution post from the ledger (issue #55).

Two images: the month's contribution, and what moved in the previous month after its
contribution. The split is the rule in ledger/contributions.py.

Everything is written to the ignored output/ folder. The terminal shows counts only.

Usage:
  uv run post-contribution                  the last month in the ledger
  uv run post-contribution --month 2029-03  another month

Exit status: 0 done, 1 done but the contribution is far from R$ 200, 2 failed.
"""

import argparse
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from luiza_reports.ledger.contributions import EXPECTED, split_months
from luiza_reports.ledger.validation import validate
from luiza_reports.notes.files import NotesError
from luiza_reports.notes.report import report_destination, write_private
from luiza_reports.paths import OUTPUT
from luiza_reports.progress import step
from luiza_reports.report.format import brl
from luiza_reports.report.post import contribution_slide, movements_slide
from luiza_reports.report.render import RenderError, render_html, render_png
from luiza_reports.settings import setting
from luiza_reports.sources.sheet import LedgerError, read_sheet

OK, UNUSUAL, FAILED = 0, 1, 2


def year_month(text):
    day = datetime.strptime(text, "%Y-%m")
    return day.year, day.month


def run(args, rows=None):
    """rows: the sheet's rows, already read by monthly-post. None reads the sheet."""
    url = setting("LUIZA_SHEET_URL")
    if rows is None and not url:
        raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ledger = validate(read_sheet(url) if rows is None else rows, today)
    if ledger.errors:
        raise LedgerError("The ledger has errors. Run check-ledger first.")
    months = split_months(ledger.transactions)
    key = args.month or max(months)
    if key not in months:
        raise LedgerError("The ledger has no transactions in that month.")
    month = months[key]
    previous = max((k for k in months if k < key), default=None)

    step("Drawing the images")
    OUTPUT.mkdir(exist_ok=True)
    stem = f"post-{key[0]}-{key[1]:02d}"
    slides = [(f"{stem}-1-contribution.png", "contribution.html", contribution_slide(month))]
    if previous:
        slides.append((f"{stem}-2-movements.png", "movements.html", movements_slide(months[previous])))
    for name, template, data in slides:
        render_png(OUTPUT / name, render_html(template, **data))

    lines = ["# Post details", "", f"Contribution of {key[0]}-{key[1]:02d}: {brl(month.amount)}", ""]
    lines += [f"- row {t.row}, {t.day}: {t.ticker} {brl(t.total)}" for t in month.contribution]
    write_private(report_destination(OUTPUT / "post-details.md"), "\n".join(lines) + "\n")

    print(f"Contribution rows:   {len(month.contribution)}, on {len({t.day for t in month.contribution})} day(s)")
    if month.unusual:
        print(f"WARNING:             the contribution is far from {brl(EXPECTED)}. Check output/post-details.md.")
    print("Wrote " + ", ".join(f"output/{name}" for name, _, _ in slides))
    return UNUSUAL if month.unusual else OK


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--month", metavar="YYYY-MM", type=year_month)
    try:
        return run(parser.parse_args(argv))
    except (NotesError, LedgerError, RenderError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())

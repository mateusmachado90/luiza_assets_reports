"""Check that COTAHIST has a price for everything the ledger holds (issue #9).

Downloads and caches the B3 files the first time (about 100 MB per year, so it takes
a few minutes), then reports:
  - held tickers with no price at all, or with no price in the last 10 days;
  - trades of listed assets on a day with no close in COTAHIST, which usually means
    a rename or an illiquid ticker.
The terminal shows counts by category. Tickers go to the private report in output/.
Nothing is corrected.

Usage:
  uv run check-prices                 read the sheet in LUIZA_SHEET_URL
  uv run check-prices --report FILE   write the detailed report to FILE

Exit status: 0 nothing to report, 1 there are findings, 2 the check failed.
"""

import argparse
import sys
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

from luiza_reports.ledger.events import Events, load_events
from luiza_reports.ledger.model import positions
from luiza_reports.ledger.quantities import build_holdings
from luiza_reports.ledger.validation import validate
from luiza_reports.market.cotahist import load_prices, stale
from luiza_reports.market.types import MarketDataError
from luiza_reports.notes.config import config_path, load_config
from luiza_reports.notes.files import NotesError
from luiza_reports.notes.report import report_destination, write_private
from luiza_reports.paths import OUTPUT
from luiza_reports.settings import setting
from luiza_reports.sources.sheet import LedgerError, read_sheet

OK, FINDINGS, FAILED = 0, 1, 2


def listed(category):
    return category.startswith("RV-")


def check(ledger, book, as_of, events=None):
    """Return (held, missing, old, trades_without_close) for the listed assets.

    The units held come from the ledger and the corporate events: a reverse split, a bonus or an
    exchange can change a position from open to closed, which the ledger's own sum doesn't show.
    A ticker received in an exchange has the category of the one it came from.
    """
    holdings = build_holdings(ledger.transactions, events or Events())
    categories = {t: p.category for t, p in positions(ledger.transactions).items()}
    for ticker in holdings.timelines:
        categories.setdefault(ticker, categories[holdings.origin(ticker)])
    held = {t: categories[t] for t, units in holdings.all_units(as_of).items() if units > 0 and listed(categories[t])}
    missing, old = stale(book, held, as_of)
    gaps = [t for t in ledger.transactions
            if listed(t.category) and not has_close(book, t.ticker, t.day)]
    return held, missing, old, gaps


def has_close(book, ticker, day):
    quote = book.close_on_or_before(ticker, day)
    return quote is not None and quote.day == day


def summary(held, missing, old, gaps, book, as_of):
    by_category = Counter(held.values())
    lines = [
        f"Prices up to:       {book.last_date()} (checked as of {as_of})",
        f"Held listed assets: {len(held)}",
    ]
    for category in sorted(by_category):
        bad = sum(1 for t in (*missing, *old) if held[t] == category)
        lines.append(f"  {category}: {by_category[category]} held, {bad} without a recent price")
    lines += [
        f"No price at all:    {len(missing)}",
        f"Last price over 10 days old: {len(old)}",
        f"Trades with no close on their day: {len(gaps)} "
        f"(rows: {', '.join(str(t.row) for t in gaps[:10])}{', ...' if len(gaps) > 10 else ''})",
    ]
    lines += [f"Warning: {warning}" for warning in book.warnings]
    return "\n".join(lines)


def details(held, missing, old, gaps, book, as_of):
    lines = ["# Prices check", "", "Private: contains tickers.", "", f"## No price at all ({len(missing)})", ""]
    lines += [f"- {t} ({held[t]})" for t in missing]
    lines += ["", f"## Last price over 10 days old ({len(old)})", ""]
    for t in old:
        quote = book.close_on_or_before(t, as_of)
        lines.append(f"- {t} ({held[t]}): last close {quote.day}")
    lines += ["", f"## Trades with no close on their day ({len(gaps)})", ""]
    lines += [f"- row {t.row}, {t.day}: {t.ticker}" for t in gaps]
    return "\n".join(lines) + "\n"


def run(args, rows=None):
    return run_and_share(args, rows)[0]


def run_and_share(args, rows=None):
    """(exit status, price book). rows: the sheet's rows, already read by monthly-post. None reads the sheet.

    The book is for monthly-post, so that report doesn't load the same prices again.
    """
    url = setting("LUIZA_SHEET_URL")
    if rows is None and not url:
        raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
    target = report_destination(args.report or OUTPUT / "prices-check.md")
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ledger = validate(read_sheet(url) if rows is None else rows, today)
    if ledger.errors:
        raise LedgerError("The ledger has errors. Run check-ledger first.")
    renames = load_config(config_path()).renames
    book = load_prices(ledger.transactions[0].day.year, today, renames)
    as_of = min(today, book.last_date())
    found = check(ledger, book, as_of, load_events())
    write_private(target, details(*found, book, as_of))
    print(summary(*found, book, as_of))
    print("\nTickers are in the private report (see README.md).")
    held, missing, old, gaps = found
    return (FINDINGS if missing or old or gaps else OK), book


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--report", metavar="FILE")
    try:
        return run(parser.parse_args(argv))
    except (NotesError, LedgerError, MarketDataError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())

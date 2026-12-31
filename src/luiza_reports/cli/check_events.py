"""Warns about B3 splits and bonus shares of held tickers that config/corporate_events.json lacks.

Reads the ledger from the sheet in LUIZA_SHEET_URL and asks B3 for the events of each issuer
of a held stock, BDR or FII. Tickers go to the private report in output/, which git ignores.
ETFs and infrastructure funds are not checked: B3 has no events page for them. B3's list is
short on old events, so this finds new ones, not the history.

Usage:
  uv run check-events                 check the events of the held tickers
  uv run check-events --report FILE   write the detailed report to FILE

Exit status: 0 nothing to report, 1 events missing, 2 the check was incomplete or failed.
"""

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from luiza_reports.ledger.events import load_events
from luiza_reports.ledger.quantities import build_holdings
from luiza_reports.ledger.validation import validate
from luiza_reports.market.b3_events import affects, fetch_events
from luiza_reports.market.types import MarketDataError
from luiza_reports.notes.files import NotesError
from luiza_reports.notes.report import report_destination, write_private
from luiza_reports.paths import OUTPUT
from luiza_reports.progress import track
from luiza_reports.settings import setting
from luiza_reports.sources.sheet import LedgerError, read_sheet

OK, MISSING, INCOMPLETE = 0, 1, 2
COMPANY, FUND = "RV-Ações", "RV-FII"
CHECKED = {COMPANY, "RV-BDR", FUND}
WINDOW = timedelta(days=7)  # B3 lists the last day with the right, the ex date is the next trading day.


def find_missing(tickers, first_day, holdings, by_issuer, events):
    """New B3 events that change the units of a held ticker and are not in the events file.

    tickers: {ticker: category}. by_issuer: {issuer: [B3Event]}. Returns [(ticker, B3Event, units)].
    """
    known = [(e.ticker, e.ex_date) for e in (*events.splits, *events.bonuses)]
    found = []
    for ticker in sorted(tickers):
        for event in by_issuer.get(ticker[:4], []):
            if event.last_day_with_right < first_day[ticker] or not affects(event.isin, ticker):
                continue
            units = holdings.units(ticker, event.last_day_with_right)
            if units <= 0:
                continue  # Not held when it happened.
            if any(t == ticker and event.last_day_with_right < day <= event.last_day_with_right + WINDOW
                   for t, day in known):  # fmt: skip
                continue
            found.append((ticker, event, units))
    return found


def suggestion(ticker, event):
    """The entry to add to config/corporate_events.json. B3 gives the last day with the right."""
    base = {"ticker": ticker, "ex_date": (event.last_day_with_right + timedelta(days=1)).isoformat()}
    if event.kind == "bonus":
        key, entry = "bonuses", {**base, "percent": f"{event.factor.normalize():f}"}
    elif event.kind == "split":
        key, entry = "splits", {**base, "old": 1, "new": int(1 + event.factor / 100), "ledger_adjusted": False}
    else:
        old = int((Decimal(1) / event.factor).quantize(Decimal(1)))
        key, entry = "splits", {**base, "old": old, "new": 1, "ledger_adjusted": False}
    return f'"{key}": {json.dumps(entry)} (add "source", and check that ex_date is a trading day)'


def run(args, rows=None):
    """rows: the sheet's rows, already read by monthly-post. None reads the sheet."""
    url = setting("LUIZA_SHEET_URL")
    if rows is None and not url:
        raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
    target = report_destination(args.report or OUTPUT / "events-check.md")
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ledger = validate(read_sheet(url) if rows is None else rows, today)
    if ledger.errors:
        raise LedgerError("The ledger has errors. Run check-ledger first.")
    events = load_events()
    holdings = build_holdings(ledger.transactions, events)
    tickers, first_day = {}, {}
    for t in ledger.transactions:
        tickers.setdefault(t.ticker, t.category)
        first_day.setdefault(t.ticker, t.day)
    for ticker, line in holdings.timelines.items():  # Received in an exchange, maybe never traded.
        tickers.setdefault(ticker, tickers[holdings.origin(ticker)])
        first_day[ticker] = min(first_day.get(ticker, line[0][0]), line[0][0])
    held = {t: c for t, c in tickers.items() if c in CHECKED and holdings.timelines.get(t)}
    issuers = sorted({(t[:4], c == FUND) for t, c in held.items()})
    skipped = sum(1 for c in tickers.values() if c.startswith("RV-") and c not in CHECKED)

    def fetch(issuer):
        try:
            return issuer, fetch_events(issuer[0], issuer[1]), None
        except MarketDataError as error:
            return issuer, [], str(error)

    with (
        ThreadPoolExecutor(4) as pool,
        track(pool.map(fetch, issuers), "Asking B3 for events", "issuers", len(issuers)) as answered,
    ):
        answers = list(answered)
    failed = [issuer for issuer, _, error in answers if error]
    by_issuer = {}
    for (code, _), found, _ in answers:
        by_issuer.setdefault(code, []).extend(found)
    missing = find_missing(held, first_day, holdings, by_issuer, events)

    lines = ["# B3 events missing from config/corporate_events.json", ""]
    lines += [f"- {ticker}: {suggestion(ticker, event)}, last day with the right {event.last_day_with_right}, "
              f"{units} units held then" for ticker, event, units in missing]
    lines += [f"- Could not check issuer {code}." for code, _ in failed]
    write_private(target, "\n".join(lines) + "\n")
    print(f"Issuers checked:       {len(issuers) - len(failed)} of {len(issuers)}")
    print(f"Tickers not checked:   {skipped} (ETFs and infrastructure funds)")
    print(f"Events missing:        {len(missing)}")
    print("\nTickers and values are in the private report (see README.md).")
    return INCOMPLETE if failed else MISSING if missing else OK


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", metavar="FILE")
    try:
        return run(parser.parse_args(argv))
    except (NotesError, LedgerError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return INCOMPLETE


if __name__ == "__main__":
    sys.exit(main())

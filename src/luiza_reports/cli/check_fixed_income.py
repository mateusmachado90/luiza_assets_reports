"""Values CDB, Caixinha and Nu Reserva, and checks the estimates.

Reads the ledger from the sheet in LUIZA_SHEET_URL and the CDI and IPCA from the cache (fetched
when needed). The Caixinha comes from its statements in the notes folder, when there are any, and
everything else is estimated from its terms. All values are before tax. The method is checked against
what the ledger recorded, the price of each CDB sale and the Nu Reserva quota price between trades,
and against the Caixinha statements. The terminal shows counts and percentages only. Tickers and
values go to the private report in output/, which git ignores.

Usage:
  uv run check-fixed-income                 value the positions as of the last data date
  uv run check-fixed-income --report FILE   write the detailed report to FILE

Exit status: 0 nothing to report, 1 warnings, 2 the check failed.
"""

import argparse
import sys
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

from luiza_reports.ledger.validation import validate
from luiza_reports.market.data import load_cdi, load_ipca
from luiza_reports.market.types import MarketDataError
from luiza_reports.notes.caixinha import coverage_text
from luiza_reports.notes.files import NotesError
from luiza_reports.notes.report import report_destination, write_private
from luiza_reports.paths import OUTPUT
from luiza_reports.settings import setting
from luiza_reports.sources.notes import load_balances
from luiza_reports.sources.sheet import LedgerError, read_sheet
from luiza_reports.valuation.accrual import Accrual
from luiza_reports.valuation.backtest import backtest, caixinha_checks, summarize
from luiza_reports.valuation.caixinha import interest_lines
from luiza_reports.valuation.fixed_income import value_fixed_income

OK, WARNINGS, FAILED = 0, 1, 2


def run(args, rows=None, statements=None):
    """rows: the sheet's rows, and statements: (balances, why there are none) from check-notes, both
    already read by monthly-post. None reads them again.
    """
    url = setting("LUIZA_SHEET_URL")
    if rows is None and not url:
        raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
    target = report_destination(args.report or OUTPUT / "fixed-income-check.md")
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ledger = validate(read_sheet(url) if rows is None else rows, today)
    if ledger.errors:
        raise LedgerError("The ledger has errors. Run check-ledger first.")
    first = ledger.transactions[0].day
    cdi, ipca = load_cdi(first), load_ipca(first.replace(day=1))  # IPCA months are dated their first day.
    accrual = Accrual(cdi.values, ipca.values)
    balances, no_statement = statements or load_balances()
    valuation = value_fixed_income(ledger.transactions, accrual, today, balances)
    checks = backtest(ledger.transactions, accrual)
    if balances:
        checks += caixinha_checks(ledger.transactions, accrual, balances)

    codes = Counter(w.code for w in valuation.warnings)
    print(f"Data date:         {valuation.data_date} (CDI), IPCA up to {ipca.last_date:%Y-%m}")
    print(f"Positions valued:  {len(valuation.values)}, {len(valuation.estimated_ipca)} with an IPCA still to be published")
    for code, count in sorted(codes.items()):
        print(f"  [warning] {count} x {code}")
    print(f"Caixinha:          {coverage_text(balances, no_statement)}")
    for kind, label in (("cdb-sale", "CDB sales"), ("fund-quota", "Nu Reserva quota prices"),
                        ("caixinha", "Caixinha balance at month-ends")):
        stats = summarize([c for c in checks if c.kind == kind])
        if stats:
            count, median, p90, worst = stats
            print(f"Backtest, {label}: {count} checks, error median {median:.2%}, 90% under {p90:.2%}, worst {worst:.2%}")
    lines = ["# Fixed income values, before tax", ""]
    lines += [f"- {ticker}: R$ {value:.2f}" for ticker, value in sorted(valuation.values.items())]
    lines += ["", "## Estimated with an IPCA not yet published"]
    lines += [f"- {ticker}" for ticker in sorted(valuation.estimated_ipca)]
    lines += ["", "## Warnings"] + [f"- row {w.row}: {w.code}, {w.ticker}: {w.detail}" for w in valuation.warnings]
    lines += ["", "## Backtest, worst first"]
    lines += [f"- row {c.row} {c.kind} {c.ticker} on {c.day}: estimated {c.estimated:.6f}, actual {c.actual}, {c.error:+.2%}"
              for c in sorted(checks, key=lambda c: -abs(c.error))]
    if balances:
        lines += ["", *interest_lines(balances, ledger.transactions)]
    write_private(target, "\n".join(lines) + "\n")
    print("\nTickers and values are in the private report (see README.md).")
    return WARNINGS if codes else OK


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", metavar="FILE")
    try:
        return run(parser.parse_args(argv))
    except (NotesError, LedgerError, MarketDataError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())

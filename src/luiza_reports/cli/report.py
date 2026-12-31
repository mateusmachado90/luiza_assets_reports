"""Draws the allocation pie and the return chart from the real pipeline, with no made-up data.

Reads the ledger from the sheet in LUIZA_SHEET_URL. Prices are B3's (COTAHIST) with the units
rebuilt from the corporate events, the Tesouro prices are the Treasury's, the Caixinha comes from
its statements in the notes folder where they cover, and CDB, Nu Reserva and any later Caixinha days
are estimated from their terms, before tax. A position that can't be valued is left out and listed
in the private report, never replaced by a guess. The benchmarks are the CDI,
the IPCA (only the months already published) and the Ibovespa (a total return index).

Everything is written to the ignored output/ folder. The terminal shows counts only.

Usage:
  uv run report                 charts as of the last day with data
  uv run report --report FILE   write the private details to FILE

Exit status: 0 done, 1 done but positions were left out, 2 failed.
"""

import argparse
import sys
from collections import Counter
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from luiza_reports.ledger.events import load_events
from luiza_reports.ledger.validation import validate
from luiza_reports.market.cotahist import load_prices
from luiza_reports.market.data import load_cdi, load_ibovespa, load_ipca
from luiza_reports.market.tesouro import load_tesouro
from luiza_reports.market.types import MarketDataError
from luiza_reports.metrics.returns import (
    cdi_returns,
    checkpoints,
    ibovespa_returns,
    ipca_returns,
    portfolio_returns,
    start_of_month_returns,
)
from luiza_reports.notes.caixinha import coverage_text
from luiza_reports.notes.files import NotesError
from luiza_reports.notes.report import report_destination, write_private
from luiza_reports.paths import OUTPUT
from luiza_reports.progress import step
from luiza_reports.report.charts import SERIES, allocation_pie, returns_line
from luiza_reports.report.format import long_date
from luiza_reports.report.render import RenderError
from luiza_reports.settings import setting
from luiza_reports.sources.notes import load_balances
from luiza_reports.sources.sheet import LedgerError, read_sheet
from luiza_reports.valuation.accrual import Accrual
from luiza_reports.valuation.caixinha import interest_lines
from luiza_reports.valuation.portfolio import Portfolio

OK, LEFT_OUT, FAILED = 0, 1, 2
MAX_SLICES = len(SERIES)  # One color per slice: past that, the smallest groups share the last slice.
INSTRUMENT_GROUPS = {  # Used until every ticker has a Classe in the sheet.
    "RV-Ações": "Ações", "RV-BDR": "Ações", "RV-FII": "FIIs", "RV-FI-Infra": "FIIs", "RV-ETF": "ETFs",
    "RF-CDB": "Renda fixa", "RF-NTN-B": "Renda fixa", "RF-LTN": "Renda fixa", "RF-RDB": "Renda fixa",
    "RF-Fundo-DI": "Renda fixa",
}  # fmt: skip
OTHERS = "Outros"


def group_values(snapshot):
    """(slices, how, others): by Classe when every position has one, else by instrument.

    Every group has its own slice while the palette has colors for them. Past that, the smallest
    share the last slice, and `others` lists them.
    """
    by_class = all(p.classe for p in snapshot.positions)
    groups = {}
    for p in snapshot.positions:
        name = p.classe if by_class else INSTRUMENT_GROUPS[p.category]
        groups[name] = groups.get(name, Decimal(0)) + p.value
    ranked = sorted(groups.items(), key=lambda item: -item[1])
    others = []
    if len(ranked) > MAX_SLICES:
        others = ranked[MAX_SLICES - 1:]
        ranked = [*ranked[: MAX_SLICES - 1], (OTHERS, sum((value for _, value in others), Decimal(0)))]
    return ranked, "classe" if by_class else "instrumento", others


def run(args, rows=None, statements=None):
    """rows: the sheet's rows, and statements: (balances, why there are none) from check-notes, both
    already read by monthly-post. None reads them again.
    """
    url = setting("LUIZA_SHEET_URL")
    if rows is None and not url:
        raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
    target = report_destination(args.report or OUTPUT / "report-details.md")
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ledger = validate(read_sheet(url) if rows is None else rows, today)
    if ledger.errors:
        raise LedgerError("The ledger has errors. Run check-ledger first.")
    transactions, events = ledger.transactions, load_events()
    first = transactions[0].day
    prices = load_prices(first.year, today, events.renames)
    bonds = load_tesouro()
    cdi, ibovespa = load_cdi(first), load_ibovespa(first)
    ipca = load_ipca(first.replace(day=1))  # IPCA months are dated their first day.
    last = min(prices.last_date(), cdi.last_date, ibovespa.last_date, bonds.last_date)
    balances, no_statement = statements or load_balances()
    portfolio = Portfolio(transactions, events, prices, bonds, Accrual(cdi.values, ipca.values), balances)

    step("Valuing the portfolio, month by month")
    cache = {}

    def value_at(day):
        if day not in cache:
            cache[day] = portfolio.value_at(day)
        return cache[day].total

    days = checkpoints(first, last)
    cumulative, start = portfolio_returns(value_at, transactions, days)
    effect = start_of_month_returns(value_at, days)[-1] - cumulative[-1]
    snapshot = cache[last] if last in cache else portfolio.value_at(last)

    dates = [start, *days]
    ipca_by_day = ipca_returns(ipca.values, start, days)
    series = [
        ("Carteira", dates, [0.0, *map(float, cumulative)]),
        ("CDI", dates, [0.0, *map(float, cdi_returns(cdi.values, start, days))]),
        ("Ibovespa", dates, [0.0, *map(float, ibovespa_returns(ibovespa.values, start, days))]),
        ("IPCA", [start, *ipca_by_day], [0.0, *map(float, ipca_by_day.values())]),
    ]
    slices, how, others = group_values(snapshot)
    left_out = len(snapshot.excluded)
    note = (
        "Valores estimados, antes de impostos: renda fixa calculada pelas condições de cada contrato.\n"
        f"{left_out} posições sem preço recente ficam fora do cálculo.\n"
        f"Dados até {last:%d/%m/%Y}; o IPCA só inclui meses já divulgados. Não é recomendação de investimento."
    )
    step("Drawing the images")
    OUTPUT.mkdir(exist_ok=True)
    allocation_pie(OUTPUT / "pie-allocation.png", slices, snapshot.total, long_date(last), note)
    returns_line(OUTPUT / "returns-vs-benchmarks.png", series, long_date(last), note)

    reasons = Counter(e.reason for e in snapshot.excluded)
    lines = ["# Report details", "", f"Grouped by {how}. Last data date {last}.", "", "## Left out of the value"]
    lines += [f"- {e.ticker} ({e.category}): {e.reason}" for e in snapshot.excluded]
    lines += ["", "## Estimated with an IPCA not yet published"] + [f"- {t}" for t in sorted(snapshot.estimated_ipca)]
    lines += ["", "## Slices"] + [f"- {name}: R$ {value:.2f}" for name, value in slices]
    lines += [f"  - {name}: R$ {value:.2f}" for name, value in others]
    lines += ["", f"Return since the start: {cumulative[-1]:.2f}%. With every contribution on the first day of "
              f"its month instead, it differs by {effect:+.2f} percentage points."]
    if balances:
        lines += ["", *interest_lines(balances, transactions)]
    write_private(target, "\n".join(lines) + "\n")

    print(f"\nData date:           {last} (prices, CDI, Ibovespa, Tesouro)")
    print(f"Positions valued:    {len(snapshot.positions)}, grouped by {how} in {len(slices)} slices")
    print(f"Left out:            {left_out}" + "".join(f", {n} {reason}" for reason, n in sorted(reasons.items())))
    print(f"With a future IPCA:  {len(snapshot.estimated_ipca)} positions use the last published month")
    print(f"Caixinha:            {coverage_text(balances, no_statement)}")
    print(f"Contribution timing: first-of-month rule changes the return by {effect:+.2f} points")
    print("Wrote output/pie-allocation.png and output/returns-vs-benchmarks.png")
    print("\nTickers and values are in the private report (see README.md).")
    return LEFT_OUT if left_out else OK


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", metavar="FILE")
    try:
        return run(parser.parse_args(argv))
    except (NotesError, LedgerError, MarketDataError, RenderError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())

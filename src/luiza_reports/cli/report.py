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
  uv run report --start 2029-01 --end 2029-06   only those months, both included. Either can be left out:
                                the period then starts at the first contribution, or ends at the last
                                day with data. The pie is as of the end of the period
  uv run report --daily         a point per trading day in the return chart. The default up to 12 months
  uv run report --monthly       a point per month. The default for longer periods
  uv run report --report FILE   write the private details to FILE

A filtered or daily run has its own file names, so it never replaces the files of a plain run.

Exit status: 0 done, 1 done but positions were left out, 2 failed.
"""

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from luiza_reports.cli.post_contribution import year_month
from luiza_reports.ledger.events import load_events
from luiza_reports.ledger.validation import validate
from luiza_reports.market.cotahist import load_prices
from luiza_reports.market.data import load_cdi, load_ibovespa, load_ipca
from luiza_reports.market.tesouro import load_tesouro
from luiza_reports.market.types import MarketDataError
from luiza_reports.metrics.returns import (
    NOTABLE,
    cash_moves,
    cdi_returns,
    checkpoints,
    daily_points,
    ibovespa_returns,
    ipca_returns,
    month_end,
    portfolio_returns,
    start_of_month_returns,
)
from luiza_reports.notes.caixinha import coverage_text
from luiza_reports.notes.files import NotesError
from luiza_reports.notes.report import report_destination, write_private
from luiza_reports.paths import OUTPUT
from luiza_reports.progress import step
from luiza_reports.report.charts import SERIES, allocation_pie, returns_line
from luiza_reports.report.format import long_date, month_year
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
DAILY, MONTHLY = "daily", "monthly"  # The points of the return chart.
DAILY_MONTHS = 12  # Up to this many calendar months, the points are daily unless asked otherwise.


@dataclass(frozen=True)
class Period:
    since: date  # The first day included.
    last: date  # The last one, never after the data.
    base: date | None  # The day before `since`, or None when it starts at the first contribution.
    filtered: bool
    notices: list[str] = field(default_factory=list)  # What was asked for and isn't in the data.

    @property
    def suffix(self):
        return f"-{self.since:%Y-%m}-to-{self.last:%Y-%m}" if self.filtered else ""

    @property
    def resolution(self):
        """The default one. The first and the last month count as whole, so a calendar year is 12."""
        months = (self.last.year - self.since.year) * 12 + self.last.month - self.since.month + 1
        return DAILY if months <= DAILY_MONTHS else MONTHLY

    @property
    def text(self):
        """For the chart. None without a filter."""
        first, last = month_year(self.since), month_year(self.last)
        return (first if first == last else f"{first} a {last}") if self.filtered else None


def resolve_period(start, end, first, available):
    """The Period of two optional (year, month), given the first contribution and the last day with data."""
    since, last, base, notices = first, available, None, []
    if start and start > (first.year, first.month):
        since = date(*start, 1)
        base = since - timedelta(days=1)
    elif start and start < (first.year, first.month):
        notices.append(f"--start is before the first contribution: the period starts on {first}.")
    if end:
        last = min(month_end(*end), available)
        if month_end(*end) > available:
            notices.append(f"--end is after the last day with data: the period ends on {available}.")
    if since > last:
        raise LedgerError(f"There is no data in that period. The data goes from {first} to {available}.")
    return Period(since, last, base, bool(start or end), notices)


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


def run(args, rows=None, statements=None, prices=None):
    """rows: the sheet's rows, statements: (balances, why there are none) from check-notes, and prices: the
    B3 price book from check-prices, all already read by monthly-post. None reads them again.
    """
    if args.start and args.end and args.start > args.end:
        raise LedgerError("--start is after --end.")
    url = setting("LUIZA_SHEET_URL")
    if rows is None and not url:
        raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
    if args.report:
        report_destination(args.report)  # Refuse a public place before the slow steps.
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ledger = validate(read_sheet(url) if rows is None else rows, today)
    if ledger.errors:
        raise LedgerError("The ledger has errors. Run check-ledger first.")
    transactions, events = ledger.transactions, load_events()
    first = transactions[0].day
    if prices is None:
        prices = load_prices(first.year, today, events.renames)
    bonds = load_tesouro()
    cdi, ibovespa = load_cdi(first), load_ibovespa(first)
    ipca = load_ipca(first.replace(day=1))  # IPCA months are dated their first day.
    available = min(prices.last_date(), cdi.last_date, ibovespa.last_date, bonds.last_date)
    period = resolve_period(args.start, args.end, first, available)
    last, resolution = period.last, args.resolution or period.resolution
    daily = resolution == DAILY
    ending = "-daily" if daily else ""
    target = report_destination(args.report or OUTPUT / f"report-details{period.suffix}{ending}.md")
    balances, no_statement = statements or load_balances()
    portfolio = Portfolio(transactions, events, prices, bonds, Accrual(cdi.values, ipca.values), balances)

    step(f"Valuing the portfolio, {'day by day' if daily else 'month by month'}")
    cache = {}

    def value_at(day):
        if day not in cache:
            cache[day] = portfolio.value_at(day)
        return cache[day].total

    if period.base and value_at(period.base) <= 0:
        raise LedgerError("The portfolio has no value at the start of that period.")
    months = checkpoints(period.since, last)
    days = daily_points(ibovespa.values, period.base or first, months) if daily else months
    cumulative, start = portfolio_returns(value_at, transactions, days, base=period.base)
    effect = start_of_month_returns(value_at, months, base=period.base)[-1] - cumulative[-1]
    moves = cash_moves(value_at, transactions, period.since, last) if daily else []
    snapshot = cache[last] if last in cache else portfolio.value_at(last)

    dates = [start, *days]
    ipca_by_day = ipca_returns(ipca.values, start, days)
    series = [
        ("Carteira", dates, [0.0, *map(float, cumulative)]),
        ("CDI", dates, [0.0, *map(float, cdi_returns(cdi.values, start, days))]),
        ("Ibovespa", dates, [0.0, *map(float, ibovespa_returns(ibovespa.values, start, days))]),
    ]
    has_ipca = any(day > month_end(start.year, start.month) for day in ipca_by_day)
    if has_ipca:  # Else no month of the period is published, and a line at 0% would be wrong.
        series.append(("IPCA", [start, *ipca_by_day], [0.0, *map(float, ipca_by_day.values())]))
    ipca_note = "o IPCA só inclui meses já divulgados" if has_ipca else "sem IPCA divulgado para o período"
    slices, how, others = group_values(snapshot)
    left_out = len(snapshot.excluded)
    note = (
        "Valores estimados, antes de impostos: renda fixa calculada pelas condições de cada contrato.\n"
        f"{left_out} posições sem preço recente ficam fora do cálculo.\n"
        f"Dados até {last:%d/%m/%Y}; {ipca_note}. Não é recomendação de investimento."
    )
    step("Drawing the images")
    OUTPUT.mkdir(exist_ok=True)
    pie, chart = f"pie-allocation{period.suffix}.png", f"returns-vs-benchmarks{period.suffix}{ending}.png"
    allocation_pie(OUTPUT / pie, slices, snapshot.total, long_date(last), note)
    returns_line(OUTPUT / chart, series, long_date(last), note, period.text)

    reasons = Counter(e.reason for e in snapshot.excluded)
    lines = ["# Report details", "", f"Grouped by {how}. Last data date {last}."]
    if period.filtered:
        lines += ["", f"Period: {period.since} to {last}."]
    lines += ["", "## Left out of the value"]
    lines += [f"- {e.ticker} ({e.category}): {e.reason}" for e in snapshot.excluded]
    lines += ["", "## Estimated with an IPCA not yet published"] + [f"- {t}" for t in sorted(snapshot.estimated_ipca)]
    lines += ["", "## Slices"] + [f"- {name}: R$ {value:.2f}" for name, value in slices]
    lines += [f"  - {name}: R$ {value:.2f}" for name, value in others]
    scope = "in the period" if period.filtered else "since the start"
    lines += ["", f"Return {scope}: {cumulative[-1]:.2f}%. With every contribution on the first day of "
              f"its month instead, it differs by {effect:+.2f} percentage points."]
    if daily:
        lines += ["", "## Days when buying or selling moved the daily line", "",
                  f"Purchases minus sales, beyond the R$ 200 of the month, over {NOTABLE}% of the portfolio. The ledger "
                  "has no cash balance, so these moves are money in transit, not the market.", ""]
        lines += [f"- {m.day}: R$ {m.amount:+.2f}, {m.percent:+.2f}% (rows {', '.join(map(str, m.rows))})" for m in moves]
    if balances:
        lines += ["", *interest_lines(balances, transactions)]
    write_private(target, "\n".join(lines) + "\n")

    print()
    for notice in period.notices:
        print(f"NOTE:                {notice}")
    if period.filtered:
        print(f"Period:              {period.since} to {last}")
    print(f"Data date:           {available} (prices, CDI, Ibovespa, Tesouro)")
    print(f"Positions valued:    {len(snapshot.positions)}, grouped by {how} in {len(slices)} slices")
    print(f"Left out:            {left_out}" + "".join(f", {n} {reason}" for reason, n in sorted(reasons.items())))
    print(f"With a future IPCA:  {len(snapshot.estimated_ipca)} positions use the last published month")
    print(f"Caixinha:            {coverage_text(balances, no_statement)}")
    print(f"Contribution timing: first-of-month rule changes the return by {effect:+.2f} points")
    print(f"Chart points:        {resolution}{'' if args.resolution else ' (default for this period)'}")
    if daily:
        print(f"Money in transit:    {len(moves)} days when buying or selling moved the line by over {NOTABLE}%")
    print(f"Wrote output/{pie} and output/{chart}")
    print("\nTickers and values are in the private report (see README.md).")
    return LEFT_OUT if left_out else OK


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", metavar="YYYY-MM", type=year_month, help="first month of the period")
    parser.add_argument("--end", metavar="YYYY-MM", type=year_month, help="last month of the period")
    points = parser.add_mutually_exclusive_group()
    points.add_argument("--daily", dest="resolution", action="store_const", const=DAILY,
                        help="a point per trading day in the return chart (default up to 12 months)")
    points.add_argument("--monthly", dest="resolution", action="store_const", const=MONTHLY,
                        help="a point per month in the return chart (default for longer periods)")
    parser.add_argument("--report", metavar="FILE")
    try:
        return run(parser.parse_args(argv))
    except (NotesError, LedgerError, MarketDataError, RenderError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())

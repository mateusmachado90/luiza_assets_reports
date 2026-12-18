"""PROTOTYPE: rough allocation pie and return-vs-benchmarks chart, to see the direction.

Values are approximate and NOT for publishing. The real pipeline is split into the
issues in the roadmap (#7, #9, #11, #12, #13, #14). Shortcuts taken here:
  - Stocks, funds and ETFs: Yahoo closes (unofficial, split-adjusted). Tickers without
    Yahoo data use the last price in the ledger.
  - CDB, Tesouro: valued at cost (issue #12 and #10 do the real estimates).
  - Cash funds (Caixinha, Nu Reserva): balance accrued at 100% of the CDI.
  - Contribution: R$ 200 at the start of each month with activity.
  - Rows with errors are left out and oversold positions count as zero. Both are listed by
    check_ledger.py, and the counts are printed here.
Everything is written to the ignored output/ folder. The terminal shows counts only.

Usage:
  uv run rough-report    read the sheet in LUIZA_SHEET_URL
"""

import sys
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal

from luiza_reports.ledger.model import CASH, positions
from luiza_reports.ledger.validation import validate
from luiza_reports.market.data import load_cdi, load_ibovespa
from luiza_reports.market.types import MarketDataError
from luiza_reports.market.yahoo import fetch_closes
from luiza_reports.paths import OUTPUT
from luiza_reports.report.charts import allocation_pie, returns_line
from luiza_reports.settings import setting
from luiza_reports.sources.sheet import LedgerError, read_sheet

CONTRIBUTION = Decimal(200)
STALE_DAYS = 10  # A Yahoo series that ended earlier than this is a ticker that stopped trading.
GROUPS = {  # Ledger category -> pie slice.
    "RV-Ações": "Ações", "RV-FII": "FIIs", "RV-ETF": "ETFs", "RF-CDB": "Renda fixa",
    "RF-NTN-B": "Renda fixa", "RF-LTN": "Renda fixa", "CX-Fundo-CDI": "Caixa",
    "RV-BDR": "Outros", "RV-FI-Infra": "Outros",
}  # fmt: skip
MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
          "setembro", "outubro", "novembro", "dezembro"]  # fmt: skip


class Prices:
    """Close on or before a date, from Yahoo, else the last ledger price."""

    def __init__(self, transactions, end):
        self.ledger = {}
        for t in transactions:
            if t.category.startswith("RV-") and t.price:
                self.ledger.setdefault(t.ticker, []).append((t.day, t.price))
        self.yahoo = {}
        tickers = sorted(self.ledger)
        start = transactions[0].day
        with ThreadPoolExecutor(8) as pool:
            for ticker, closes in zip(tickers, pool.map(lambda t: fetch(t, start, end), tickers)):
                if closes:
                    self.yahoo[ticker] = (sorted(closes), closes)
        self.missing = len(tickers) - len(self.yahoo)

    def at(self, ticker, day):
        if ticker in self.yahoo:
            days, closes = self.yahoo[ticker]
            i = bisect_right(days, day)
            if i and day - days[i - 1] <= timedelta(days=STALE_DAYS):
                return closes[days[i - 1]]
        history = [price for when, price in self.ledger[ticker] if when <= day]
        return history[-1] if history else None


def fetch(ticker, start, end):
    try:
        return fetch_closes(f"{ticker}.SA", start, end)
    except MarketDataError:
        return {}


def month_end(year, month):
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def checkpoints(first, last):
    """Month-ends from the first month, then the last data date."""
    days, year, month = [], first.year, first.month
    while month_end(year, month) < last:
        days.append(month_end(year, month))
        year, month = year + month // 12, month % 12 + 1
    return [*days, last]


def cash_balances(transactions, cdi, days):
    """Balance of the cash funds at each day, accruing the CDI on business days."""
    flows = {}
    for t in transactions:
        if t.category == CASH:
            flows[t.day] = flows.get(t.day, 0) + t.total
    balance, result, day = Decimal(0), {}, min(flows)
    while day <= max(days):
        balance = balance * (1 + cdi.values.get(day, Decimal(0)) / 100) + flows.get(day, 0)
        result[day] = balance
        day += timedelta(days=1)
    return result


def value_at(transactions, prices, cash, day):
    """Value per pie slice at a day."""
    slices = {}
    cost = {}
    for t in transactions:  # Fixed income at cost.
        if t.day <= day and t.category.startswith("RF-"):
            cost[t.category] = cost.get(t.category, 0) + t.total
    for category, amount in cost.items():
        slices[GROUPS[category]] = slices.get(GROUPS[category], 0) + max(amount, 0)
    for ticker, position in positions(transactions, day).items():
        if position.category.startswith("RV-") and position.quantity > 0:  # Oversold: see the validation.
            price = prices.at(ticker, day)
            if price:
                group = GROUPS[position.category]
                slices[group] = slices.get(group, 0) + position.quantity * price
    slices["Caixa"] = slices.get("Caixa", 0) + max(cash.get(day, Decimal(0)), 0)
    return {name: value for name, value in slices.items() if value > 0}


def date_text(day):
    return f"{day.day} de {MONTHS[day.month - 1]} de {day.year}"


def main(args=None):
    args = sys.argv[1:] if args is None else args
    if args:
        sys.exit(__doc__)
    try:
        url = setting("LUIZA_SHEET_URL")
        if not url:
            raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
        ledger = validate(read_sheet(url), datetime.now().date())
        transactions = ledger.transactions
        first = transactions[0].day
        cdi, ibovespa = load_cdi(first), load_ibovespa(first)
        last = min(cdi.last_date, ibovespa.last_date)
        days = checkpoints(first, last)
        prices = Prices(transactions, last)
    except (LedgerError, MarketDataError) as error:
        sys.exit(f"Error: {error}")

    cash = cash_balances(transactions, cdi, days)
    values = {day: sum(value_at(transactions, prices, cash, day).values()) for day in days}
    # Time-weighted return: each month's gain over the previous value, after removing the
    # month's contribution, which is assumed to be invested at the start of the month.
    growth = [Decimal(1)]
    for before, after in zip(days, days[1:]):
        growth.append(growth[-1] * (values[after] - CONTRIBUTION) / values[before])
    portfolio = [float((g - 1) * 100) for g in growth]

    def cumulative_cdi(day):
        factor = Decimal(1)
        for when, rate in cdi.values.items():
            if days[0] < when <= day:
                factor *= 1 + rate / 100
        return float((factor - 1) * 100)

    def ibov(day):
        closes = [close for when, close in sorted(ibovespa.values.items()) if when <= day]
        base = [close for when, close in sorted(ibovespa.values.items()) if when <= days[0]][-1]
        return float((closes[-1] / base - 1) * 100)

    OUTPUT.mkdir(exist_ok=True)
    text = date_text(last)
    note = ("Protótipo com valores aproximados, não é recomendação de investimento.\n"
            "Renda fixa a custo; ações e fundos a preços de mercado; caixa a 100% do CDI.\n"
            f"Ibovespa sem dividendos. Dados do CDI e do Ibovespa até {last:%d/%m/%Y}.")
    current = value_at(transactions, prices, cash, last)
    ranked = sorted(current.items(), key=lambda item: -item[1])
    allocation_pie(OUTPUT / "pie-allocation.png", ranked, sum(current.values()), text, note)
    returns_line(
        OUTPUT / "returns-vs-benchmarks.png", days,
        [("Carteira", portfolio), ("CDI", [cumulative_cdi(d) for d in days]),
         ("Ibovespa", [ibov(d) for d in days])],
        text, note,
    )
    print(f"{len(transactions)} transactions, {len(days)} dates, {last} last data date")
    print(f"Validation: {len(ledger.errors)} errors, {len(ledger.warnings)} warnings (see check-ledger)")
    print(f"{prices.missing} tickers without Yahoo data, valued at their last ledger price")
    print("Wrote output/pie-allocation.png and output/returns-vs-benchmarks.png")


if __name__ == "__main__":
    main()

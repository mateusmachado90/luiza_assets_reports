"""Compares the estimates of fixed_income.py with the prices the ledger itself recorded.

There is no statement for CDBs, but each sale in the ledger has the price the bank paid per
unit. Each one is a real data point for the method: the estimate for that unit on the day of the
sale against what was paid. The same goes for the Nu Reserva quota price between two trades.
The check never changes anything. It measures how far the estimates can be trusted.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from luiza_reports.ledger.categories import DI_FUND
from luiza_reports.valuation.fixed_income import CDB, FULL_CDI, terms_of

ZERO = Decimal(0)


@dataclass(frozen=True)
class Check:
    kind: str  # "cdb-sale" or "fund-quota".
    ticker: str
    row: int
    day: date
    estimated: Decimal  # Price per unit.
    actual: Decimal

    @property
    def error(self):
        """The estimate over the actual price, minus one: +0.01 means 1% too high."""
        return self.estimated / self.actual - 1


def backtest(transactions, accrual):
    """One Check per CDB sale with a price, and per Nu Reserva trade after the first."""
    checks, warnings = [], []
    by_ticker = {}
    for t in transactions:
        if t.category in (CDB, DI_FUND) and t.quantity is not None:
            by_ticker.setdefault(t.ticker, []).append(t)
    for ticker, rows in by_ticker.items():
        if rows[0].category == CDB:
            terms = terms_of(ticker, rows[0].row, warnings)
            if terms:
                checks += cdb_sales(ticker, rows, terms, accrual)
        else:
            checks += fund_quotas(ticker, rows, accrual)
    return checks


def cdb_sales(ticker, rows, terms, accrual):
    lots, checks = [], []  # Open lots as [day, units, price].
    for t in rows:
        if t.side > 0:
            lots.append([t.day, t.quantity, t.price or ZERO])
            continue
        to_sell, worth = -t.quantity, ZERO
        end = min(t.day, terms.maturity) if terms.maturity else t.day
        while to_sell > 0 and lots:
            take = min(to_sell, lots[0][1])
            worth += take * lots[0][2] * accrual.factor(terms, lots[0][0], end)
            lots[0][1] -= take
            to_sell -= take
            if lots[0][1] <= 0:
                lots.pop(0)
        sold = -t.quantity - to_sell
        if sold > 0 and t.price and not to_sell:
            checks.append(Check("cdb-sale", ticker, t.row, t.day, worth / sold, t.price))
    return checks


def fund_quotas(ticker, rows, accrual):
    checks, previous = [], None
    for t in rows:
        if not t.price:
            continue
        if previous and t.day > previous.day:
            estimated = previous.price * accrual.factor(FULL_CDI, previous.day, t.day)
            checks.append(Check("fund-quota", ticker, t.row, t.day, estimated, t.price))
        previous = t
    return checks


def summarize(checks):
    """(count, median absolute error, 90th percentile, largest) of the errors, or None."""
    errors = sorted(abs(check.error) for check in checks)
    if not errors:
        return None
    return len(errors), errors[len(errors) // 2], errors[int(len(errors) * 0.9)], errors[-1]

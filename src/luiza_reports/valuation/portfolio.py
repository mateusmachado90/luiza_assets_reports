"""The value of the whole portfolio on any day, from real data only (issues #13 and #14).

- Stocks, funds, ETFs and BDRs: units held that day (corporate events applied) times the B3
  close on or before that day. COTAHIST is not adjusted, and the units are not either.
- Tesouro Direto: units times the morning base price of the bond.
- CDB, Caixinha and Nu Reserva: the values of fixed_income.py, before tax. Those are estimates, except
  for the Caixinha on the days its statements cover.

Whatever can't be valued is left out and listed with the reason, never replaced by a guess:
a ticker with no recent close (it may have stopped trading, issue #2), a bond with no price,
a position the ledger sold more of than it bought, and fixed income with unknown terms.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from luiza_reports.ledger.categories import DI_FUND, RDB
from luiza_reports.ledger.model import positions
from luiza_reports.ledger.quantities import build_holdings
from luiza_reports.valuation.fixed_income import CDB, value_fixed_income

TESOURO = {"RF-NTN-B", "RF-LTN"}
FIXED_INCOME = {CDB, RDB, DI_FUND}
STALE = timedelta(days=10)  # A close older than this is a ticker that stopped trading.
NO_PRICE, NO_RECENT_PRICE, OVERSOLD, NO_BOND_PRICE, NO_TERMS = (
    "no-price", "no-recent-price", "oversold", "no-bond-price", "unknown-terms",
)


@dataclass(frozen=True)
class Position:
    ticker: str
    category: str
    classe: str | None
    value: Decimal


@dataclass(frozen=True)
class Excluded:
    ticker: str
    category: str
    reason: str


@dataclass
class Snapshot:
    day: date
    positions: list[Position] = field(default_factory=list)
    excluded: list[Excluded] = field(default_factory=list)
    estimated_ipca: set[str] = field(default_factory=set)

    @property
    def total(self):
        return sum((p.value for p in self.positions), Decimal(0))


class Portfolio:
    def __init__(self, transactions, events, prices, bonds, accrual, balances=None):
        self.transactions = transactions
        self.balances = balances  # The Caixinha statements, when there are any.
        self.prices, self.bonds, self.accrual = prices, bonds, accrual
        self.holdings = build_holdings(transactions, events)
        self.info = {}  # ticker -> (category, class), from the first row of each ticker.
        for ticker, position in positions(transactions).items():
            self.info[ticker] = (position.category, position.classe)
        for ticker in self.holdings.timelines:  # Received in an exchange: as the ticker it came from.
            self.info.setdefault(ticker, self.info[self.holdings.origin(ticker)])

    def value_at(self, day):
        snapshot = Snapshot(day)
        fixed = value_fixed_income(self.transactions, self.accrual, day, self.balances)
        snapshot.estimated_ipca = fixed.estimated_ipca
        for ticker, value in fixed.values.items():
            category, classe = self.info[ticker]
            snapshot.positions.append(Position(ticker, category, classe, value))
        for warning in fixed.warnings:
            if warning.code == "unknown-terms":
                snapshot.excluded.append(Excluded(warning.ticker, self.info[warning.ticker][0], NO_TERMS))
        for ticker in self.holdings.timelines:
            category, classe = self.info[ticker]
            if category in FIXED_INCOME:
                continue
            units = self.holdings.units(ticker, day)
            if units == 0:
                continue
            if units < 0:
                snapshot.excluded.append(Excluded(ticker, category, OVERSOLD))
                continue
            price, reason = self.price_of(ticker, category, day)
            if price is None:
                snapshot.excluded.append(Excluded(ticker, category, reason))
            else:
                snapshot.positions.append(Position(ticker, category, classe, price * to_decimal(units)))
        return snapshot

    def price_of(self, ticker, category, day):
        """(price, None), or (None, the reason there is no price)."""
        if category in TESOURO:
            price = self.bonds.price(ticker, day)
            return (price, None) if price is not None else (None, NO_BOND_PRICE)
        quote = self.prices.close_on_or_before(ticker, day)
        if quote is None:
            return None, NO_PRICE
        if day - quote.day > STALE:
            return None, NO_RECENT_PRICE
        return quote.close, None


def to_decimal(units):
    return Decimal(Fraction(units).numerator) / Decimal(Fraction(units).denominator)

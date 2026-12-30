"""The data that parsers produce and the reconciliation consumes."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

EQUITY, CDB, TREASURY, FUND = "equity", "CDB", "Tesouro", "fund"
BUY, SELL, WITHHOLDING = 1, -1, 0  # WITHHOLDING is come-cotas: quotas leave, with no cash.


@dataclass(eq=False)
class Trade:
    kind: str
    day: date
    side: int
    quantity: Decimal
    gross: Decimal
    net: Decimal
    source: str
    symbol: str | None = None  # Ticker, bond title or fund name. Some notes print no ticker.
    description: str = ""
    price: Decimal | None = None
    tax: Decimal = Decimal(0)
    day_trade: bool = False
    code: str | None = None
    issuer: str = ""
    maturity: date | None = None
    rates: tuple[Decimal, ...] = ()


@dataclass(eq=False)
class Note:
    """A note or statement. One PDF can hold several."""

    layout: str
    identity: tuple  # Equal for two downloads of the same note.
    source: str
    trades: list[Trade]
    settlement: Decimal = Decimal(0)
    exchange: Decimal = Decimal(0)  # Emolumentos and asset transfer fee.
    net: Decimal | None = None  # Signed like the ledger: positive is money invested.
    # Fund statements: (fund, last day of the period, balance in reais on that day), per fund.
    balances: list[tuple[str, date, Decimal]] = field(default_factory=list)


@dataclass
class Scan:
    """Everything read from the notes source."""

    notes: list[Note] = field(default_factory=list)
    problems: list[tuple[str, str]] = field(default_factory=list)  # File name, reason.
    not_read: list[str] = field(default_factory=list)  # Not PDFs, or nothing to read.
    excluded: list[str] = field(default_factory=list)
    unused_excludes: list[str] = field(default_factory=list)  # Entries of the config that match no file.
    duplicates: list[str] = field(default_factory=list)
    pdfs: int = 0
    statements: list = field(default_factory=list)  # Caixinha statements, as notes/caixinha.py reads them.
    balances: object | None = None  # The statements merged: notes/caixinha.py's Balances.

    @property
    def trades(self):
        return [trade for note in self.notes for trade in note.trades]

"""The view of the ledger rows that the note checker compares."""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from luiza_reports.ledger.categories import DI_FUND, RDB
from luiza_reports.ledger.model import is_fgc
from luiza_reports.notes.types import BUY, CDB, EQUITY, FUND, SELL, TREASURY, WITHHOLDING

OPERATIONS = {
    "Compra": (BUY, False), "Venda": (SELL, False),
    "Compra DayTrade": (BUY, True), "Venda DayTrade": (SELL, True),
}  # fmt: skip
CASH_BOX = "caixinha"  # Caixinha (RF-RDB) has no notes, only a statement: notes/caixinha.py.
# The owner writes this word in "Descrição" for units bought in a public offer
# (subscrição, or sobras de subscrição). Brokers issue no trading note for them.
SUBSCRIPTION = "SUBSCRICAO"
# And this for the quotas a fund takes to pay income tax: a Venda of RF-Fundo-DI, with the
# quotas in Qtde, the tax in IRRF and 0 in Preço total, as no cash is received (issue #24).
COME_COTAS = "COME COTAS"


@dataclass(eq=False)
class LedgerRow:
    number: int
    day: date
    kind: str
    side: int
    ticker: str
    day_trade: bool
    quantity: Decimal | None  # Signed, as in the sheet.
    price: Decimal | None
    settlement: Decimal
    exchange: Decimal
    total: Decimal | None  # Signed, as in the sheet.
    tax: Decimal
    description: str

    @property
    def size(self):
        return abs(self.quantity or Decimal(0))

    @property
    def gross(self):
        return self.size * (self.price or Decimal(0))

    @property
    def subscription(self):
        return SUBSCRIPTION in words(self.description)

    @property
    def fgc(self):
        return is_fgc(self.description)


def is_come_cotas(description):
    return f" {COME_COTAS} " in f" {' '.join(words(description or ''))} "


@dataclass(frozen=True)
class CaixinhaRow:
    number: int
    day: date
    total: Decimal  # Signed, as in the sheet.


@dataclass
class Ledger:
    rows: list[LedgerRow]
    uncovered: list[int]  # Numbers of the Caixinha rows with no note, until a statement covers them.
    invalid: list[tuple[int, date | None, str]]  # Row number, date, column.
    caixinha: list[CaixinhaRow] = field(default_factory=list)  # Those that can be compared with a statement.


def words(text):
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().upper()
    return re.findall(r"[A-Z0-9]+", plain)


def kind_of(category):
    if category.startswith("RV"):
        return EQUITY
    if category == "RF-CDB":
        return CDB
    if category.startswith(("RF-NTN", "RF-LTN", "RF-LFT")):
        return TREASURY
    if category == DI_FUND:
        return FUND
    return None


def read_ledger(rows):
    ledger = Ledger([], [], [])
    for number, row in enumerate(rows, start=2):  # Row 1 is the header.
        if all(value is None for value in row.values()):
            continue
        ticker, category = (row["Ticker"] or "").strip(), row["Categoria"] or ""
        # A blank category doesn't make a Caixinha row checkable.
        if category == RDB or (not category and ticker.lower().startswith(CASH_BOX)):
            ledger.uncovered.append(number)
            if row["Data"] and row["Preço total"] is not None:
                ledger.caixinha.append(CaixinhaRow(number, row["Data"], row["Preço total"]))
            continue
        kind, operation = kind_of(category), OPERATIONS.get(row["Operação"])
        wrong = {"Data": not row["Data"], "Operação": not operation, "Ticker": not ticker,
                 "Categoria": not kind}  # fmt: skip
        if any(wrong.values()):
            ledger.invalid.append((number, row["Data"], next(c for c in wrong if wrong[c])))
            continue
        side = operation[0]
        if kind == FUND and side == SELL and is_come_cotas(row["Descrição"]):
            side = WITHHOLDING
        ledger.rows.append(LedgerRow(
            number, row["Data"], kind, side, ticker, operation[1],
            row["Qtde"], row["Preço por cota"],
            row["Taxa liquidação"] or Decimal(0), row["Taxa emolumentos"] or Decimal(0),
            row["Preço total"], row["IRRF"] or Decimal(0), row["Descrição"] or "",
        ))  # fmt: skip
    return ledger

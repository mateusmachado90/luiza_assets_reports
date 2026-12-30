"""Typed ledger transactions, built from the plain rows of ledger_source.

Source-independent: it takes rows (dicts with the columns of ledger_source.COLUMNS) and
knows nothing about Google Sheets. It never corrects data silently. A row that can't be
used is left out and reported as an error, and anything it had to infer is reported as a
warning. Findings carry a generic description, safe for terminals and issues, and a
private detail with names and values, which only goes to the ignored output/ folder.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from luiza_reports.ledger.categories import CATEGORIES, RESERVE
from luiza_reports.ledger.classes import derived_class

ZERO = Decimal(0)
OPERATIONS = {  # Operation -> (side, day trade). Sales have negative quantity and total.
    "Compra": (1, False), "Venda": (-1, False),
    "Compra DayTrade": (1, True), "Venda DayTrade": (-1, True),
}  # fmt: skip
ERROR, WARNING = "error", "warning"
SHEET, INHERITED, DERIVED = "sheet", "inherited", "derived"  # Where a class came from.
REQUIRED = ["Data", "Operação", "Ticker", "Preço total"]
# The owner writes this word in "Descrição" for money paid back by the deposit insurance (FGC) after an
# issuer fails. The ledger has the day the money arrived, and the note can have any other day (issue #81).
FGC = re.compile(r"\bFGC\b", re.IGNORECASE)


def is_fgc(description):
    return bool(FGC.search(description or ""))


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    row: int | None  # Row number in the sheet, counting the header as row 1.
    day: date | None
    column: str | None
    detail: str  # Private: may carry tickers and values.


@dataclass(frozen=True)
class Transaction:
    row: int
    day: date
    side: int  # 1 buy, -1 sell.
    day_trade: bool
    ticker: str
    category: str
    quantity: Decimal | None  # Signed, as in the sheet. None only in reserve rows (RDB, DI fund).
    price: Decimal | None
    settlement: Decimal  # Blank fees and IRRF mean zero.
    exchange: Decimal
    total: Decimal  # Signed, as in the sheet.
    tax: Decimal
    description: str | None
    category_inherited: bool = False
    classe: str | None = None  # As in the sheet, even if the taxonomy doesn't know it.
    class_source: str | None = None  # SHEET, INHERITED or DERIVED. None when there is no class.

    @property
    def gross(self):
        return abs(self.quantity) * self.price if self.quantity is not None and self.price else None


@dataclass(frozen=True)
class Position:
    category: str
    quantity: Decimal  # Net units. Cash funds may have none, so look at invested.
    invested: Decimal  # Net cash put in: purchases minus sales, as in the sheet's totals.
    classe: str | None = None


@dataclass
class Ledger:
    transactions: list[Transaction]  # Sorted by date, keeping the sheet's order within a day.
    findings: list[Finding] = field(default_factory=list)

    @property
    def errors(self):
        return [found for found in self.findings if found.severity == ERROR]

    @property
    def warnings(self):
        return [found for found in self.findings if found.severity == WARNING]


def build_ledger(rows):
    """Return the usable transactions, sorted by date, and the findings about the rows."""
    findings = []
    categories = {}
    for row in rows:  # The categories each ticker is recorded with, to fill blanks.
        if row["Ticker"] and row["Categoria"]:
            categories.setdefault(row["Ticker"], set()).add(row["Categoria"])
    explicit = {}  # The classes each ticker is recorded with, to fill blanks.
    for row in rows:
        if row["Ticker"] and row["Classe"]:
            explicit.setdefault(row["Ticker"], set()).add(row["Classe"])
    transactions = []
    for number, row in enumerate(rows, start=2):  # Row 1 is the header.
        found = parse_row(number, row, categories, explicit)
        findings.extend(found[1])
        if found[0]:
            transactions.append(found[0])
    previous = None
    for transaction in transactions:  # In the sheet's order, before sorting.
        if previous and transaction.day < previous.day:
            findings.append(Finding(
                WARNING, "out-of-order", transaction.row, transaction.day, "Data",
                f"{transaction.ticker} is dated {transaction.day}, before row {previous.row} "
                f"({previous.day}). Sorted by date for the calculations.",
            ))
        previous = transaction
    transactions.sort(key=lambda t: t.day)  # Stable: rows of one day keep their order.
    return Ledger(transactions, findings)


def parse_row(number, row, categories, explicit=None):
    """Return (Transaction or None, findings) for one row."""
    day = row["Data"]

    def problem(code, column, detail, severity=ERROR):
        return Finding(severity, code, number, day, column, detail)

    blanks = [column for column in REQUIRED if row[column] is None]
    if blanks:
        return None, [problem("blank-field", column, f"'{column}' is blank.") for column in blanks]
    if row["Operação"] not in OPERATIONS:
        return None, [problem("unknown-operation", "Operação", f"Unknown operation '{row['Operação']}'.")]
    side, day_trade = OPERATIONS[row["Operação"]]

    findings = []
    category, inherited = row["Categoria"], False
    if category is None:
        known = categories.get(row["Ticker"], set())
        if len(known) != 1:
            return None, [problem("unknown-category", "Categoria",
                                  f"Blank category, and {row['Ticker']} has no single category in other rows.")]
        category, inherited = next(iter(known)), True
        findings.append(problem("category-inherited", "Categoria",
                                f"Blank category taken from the other rows of {row['Ticker']}: {category}.",
                                WARNING))
    elif category not in CATEGORIES:
        return None, [problem("unknown-category", "Categoria", f"Unknown category '{category}'.")]

    quantity, total = row["Qtde"], row["Preço total"]
    if quantity is None and category not in RESERVE:
        return None, [problem("blank-quantity", "Qtde", f"{row['Ticker']} has no quantity.")]
    for column, value in (("Qtde", quantity), ("Preço total", total)):
        if value is not None and value * side < 0:
            findings.append(problem("sign", column, f"{row['Operação']} of {row['Ticker']} has {value}; "
                                    "sales must be negative and purchases positive."))
    if any(found.severity == ERROR for found in findings):
        return None, findings

    classe, source = resolve_class(row, category, (explicit or {}).get(row["Ticker"], set()))
    transaction = Transaction(
        number, day, side, day_trade, row["Ticker"], category, quantity, row["Preço por cota"],
        row["Taxa liquidação"] or ZERO, row["Taxa emolumentos"] or ZERO, total, row["IRRF"] or ZERO,
        row["Descrição"], inherited, classe, source,
    )
    return transaction, findings


def resolve_class(row, category, recorded):
    """(class, source) of a row: its own, else the ticker's single recorded one, else derived."""
    if row["Classe"]:
        return row["Classe"], SHEET
    if len(recorded) == 1:
        return next(iter(recorded)), INHERITED
    derived = None if recorded else derived_class(category, row["Ticker"])  # Several recorded: ambiguous.
    return (derived, DERIVED) if derived else (None, None)


def positions(transactions, as_of=None):
    """Net position per ticker at the end of as_of (or of the last transaction)."""
    result = {}
    for t in transactions:
        if as_of is None or t.day <= as_of:
            before = result.get(t.ticker, Position(t.category, ZERO, ZERO))
            result[t.ticker] = Position(
                before.category, before.quantity + (t.quantity or ZERO), before.invested + t.total,
                before.classe or t.classe,
            )
    return result

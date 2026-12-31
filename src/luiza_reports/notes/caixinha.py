"""The Caixinha statement: one row per calendar day, with the balance as of that day.

Nubank's support sends it on request, as a PDF. It has no list of movements, so they come from the
changes in the invested value. The header has the owner's personal data, which is never kept: only
the period, the Caixinha's name and the rows are read. As with the notes, a statement that fails
its own arithmetic is a parsing problem, never a ledger error.

- `Rendimento` is the interest still in the balance, not a running total: it falls on a withdrawal.
- `IR` and `IOF` are what would be due if everything were redeemed that day, not what was paid.
- Income lags by one business day: a row shows the deposits of its day and the interest up to the
  business day before.
- The numbers are printed like 1,234.56, even in this Portuguese version.
"""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import PurePosixPath

from luiza_reports.notes.text import check, day, find

STATEMENT_NAME = re.compile(r"nubank-caixinha-extrato-(\d{4})\.pdf")  # The expected name, without its folders.
# Names worth downloading to see if they are a statement. The fund statements are monthly and also named
# "extrato", so those are skipped, unless the name says Caixinha too (#83).
CANDIDATE = re.compile(r"caixinha|^(?!.*fundo).*extrato", re.IGNORECASE)
TITLE = "Extrato de Rendimentos - Caixinha RDB"
COLUMNS = "Data Valor Investido Rendimento Valor Bruto IR IOF Líquido"
DATE = r"\d{2}/\d{2}/\d{4}"
MONEY = r"R\$ ?(\d{1,3}(?:,\d{3})*\.\d{2})"
ROW = re.compile(rf"({DATE}) {MONEY} {MONEY} {MONEY} {MONEY} {MONEY} {MONEY}")
ONE_DAY = timedelta(days=1)
ZERO = Decimal(0)


@dataclass(frozen=True)
class Balance:
    day: date
    invested: Decimal
    income: Decimal
    gross: Decimal
    tax: Decimal
    iof: Decimal
    net: Decimal
    source: str = field(default="", compare=False)  # Two copies of one day may be in different files.


NOTHING = Balance(date.min, ZERO, ZERO, ZERO, ZERO, ZERO, ZERO)


@dataclass(frozen=True)
class Statement:
    name: str  # The Caixinha's name.
    start: date
    end: date
    rows: tuple[Balance, ...]  # In date order.
    source: str


class Balances:
    """The days of the statements together: continuous, with no conflicting values."""

    def __init__(self, rows, opens_at_zero, sources, misnamed=()):
        self.rows = rows  # {day: Balance}
        self.opens_at_zero = opens_at_zero  # The first row is the first deposit, not the start of a period.
        self.sources = sources
        self.misnamed = misnamed  # Files used, but not named as expected. Private: names can carry details.
        self.first, self.last = min(rows), max(rows)

    def __getitem__(self, when):
        return self.rows[when]

    def before(self, when):
        """The balance of the day before, or None when it isn't known."""
        if when == self.first:
            return NOTHING if self.opens_at_zero else None
        return self.rows[when - ONE_DAY]


def is_statement(pages):
    return TITLE in "\n".join(pages)


def money(text):
    return Decimal(text.replace(",", ""))


def parse_statement(pages, source):
    text = "\n".join(pages)
    check(TITLE in text and COLUMNS in text, "unknown Caixinha statement layout")
    period = find(rf"^Período do extrato ({DATE}) a ({DATE})$", text, "Caixinha statement period")
    name = find(r"^Nome da Caixinha (.+)$", text, "Caixinha name")[1].strip()
    start, end = day(period[1]), day(period[2])
    rows = []
    for line in text.splitlines():
        if re.match(DATE, line):
            found = ROW.fullmatch(line.strip())
            check(found, "unknown row in a Caixinha statement")
            rows.append(Balance(day(found[1]), *map(money, found.groups()[1:]), source=source))
    check(rows, "Caixinha statement without rows")
    rows.sort(key=lambda row: row.day)
    for row in rows:
        check(row.invested + row.income == row.gross, "Caixinha statement: gross differs from invested + income")
        check(row.gross - row.tax - row.iof == row.net, "Caixinha statement: net differs from gross - IR - IOF")
    for earlier, later in zip(rows, rows[1:]):
        check(later.day - earlier.day == ONE_DAY, "Caixinha statement: days are missing or repeated")
    check(start <= rows[0].day and rows[-1].day == end, "Caixinha statement: rows don't fit its period")
    return Statement(name, start, end, tuple(rows), source)


def may_be_statement(source):
    """Whether a file is worth downloading, for the commands that don't read the whole folder."""
    name = PurePosixPath(source).name
    return name.lower().endswith(".pdf") and CANDIDATE.search(name) is not None


def has_expected_name(statement):
    """The name is only a convention: the content decides what a file is, so this only warns."""
    named = STATEMENT_NAME.fullmatch(PurePosixPath(statement.source).name)
    return bool(named) and statement.start.year == statement.end.year == int(named[1])


def coverage_text(balances, reason):
    """One line for the terminal, with no names or values."""
    if not balances:
        return f"estimated, {reason}"
    text = f"statement up to {balances.last}, estimated after it"
    if balances.misnamed:
        text += f". WARNING: {len(balances.misnamed)} files with an unexpected name, see check-notes"
    return text


def merge_statements(statements):
    """Join statements, which may overlap when one replaces part of another. None when there are none."""
    if not statements:
        return None
    check(len({statement.name for statement in statements}) == 1, "Caixinha statements of different Caixinhas")
    ordered = sorted(statements, key=lambda statement: statement.start)
    rows = {}
    for statement in ordered:
        for row in statement.rows:
            check(rows.setdefault(row.day, row) == row, "Caixinha statements disagree about a day")
    days = sorted(rows)
    check(days[-1] - days[0] == ONE_DAY * (len(days) - 1), "Caixinha statements leave a gap between them")
    first = ordered[0]
    misnamed = tuple(statement.source for statement in ordered if not has_expected_name(statement))
    return Balances(rows, first.rows[0].day > first.start, tuple(statement.source for statement in ordered), misnamed)

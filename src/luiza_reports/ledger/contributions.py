"""Separates each month's contribution from the reallocations that follow it (issue #55).

The ledger has no contributions column, so this follows the owner's habit: about R$ 200 is invested
on the month's first trading day, sometimes finishing with a purchase on the next one. Everything
later in the month is reinvested income and redemptions. Rows are never split.

New money is purchases minus sales, so a redemption reinvested on those days doesn't count.
"""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from luiza_reports.ledger.model import Transaction

EXPECTED = Decimal(200)
COMPLETE = Decimal(199)  # Below this, the next trading day is part of the contribution.
NEXT_DAY = timedelta(days=4)  # "Next" may be across a weekend or a holiday, not a week later.
TOLERANCE = Decimal(10)  # Further from EXPECTED than this is worth a warning.


@dataclass(frozen=True)
class Month:
    year: int
    month: int
    number: int  # 1 for the first month with transactions: the post's "#063".
    contribution: list[Transaction]
    later: list[Transaction]  # The rest of the month.

    @property
    def amount(self):
        return sum((t.total for t in self.contribution), Decimal(0))

    @property
    def unusual(self):
        return abs(self.amount - EXPECTED) > TOLERANCE


def split_months(transactions):
    """{(year, month): Month} for the transactions, which must be sorted by date."""
    grouped = {}
    for t in transactions:
        grouped.setdefault((t.day.year, t.day.month), []).append(t)
    months = {}
    for number, (key, rows) in enumerate(grouped.items(), start=1):
        days = sorted({t.day for t in rows})
        window = {days[0]}
        first_amount = sum((t.total for t in rows if t.day == days[0]), Decimal(0))
        if first_amount < COMPLETE and len(days) > 1 and days[1] - days[0] <= NEXT_DAY:
            window.add(days[1])
        months[key] = Month(
            *key, number, [t for t in rows if t.day in window], [t for t in rows if t.day not in window]
        )
    return months

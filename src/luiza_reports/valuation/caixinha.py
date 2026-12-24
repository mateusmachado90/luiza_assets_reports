"""The interest the Caixinha earned, from its statements and the ledger's withdrawals.

The statement's `Rendimento` is the interest still in the balance, which falls when money is
withdrawn, so it can't be read as what was earned. Each day adds its change, plus what a withdrawal
took out: the cash in the ledger beyond the principal that left. That cash is after tax, so the total
is short by the tax paid on withdrawals, which no statement shows.
"""

from dataclasses import dataclass
from decimal import Decimal

from luiza_reports.ledger.categories import RDB

ZERO = Decimal(0)


@dataclass(frozen=True)
class MonthInterest:
    month: str  # YYYY-MM.
    earned: Decimal
    gross: Decimal  # The balance at the end of the period, before tax.
    tax: Decimal  # What would be due if everything were redeemed then: not paid.
    iof: Decimal


def monthly_interest(balances, transactions):
    """One MonthInterest per month of the statements. The first day only counts from a known balance."""
    cash_flows = {}
    for t in transactions:
        if t.category == RDB:
            deposits, withdrawals = cash_flows.get(t.day, (ZERO, ZERO))
            cash_flows[t.day] = (deposits + max(t.total, ZERO), withdrawals - min(t.total, ZERO))
    earned, ends = {}, {}
    for day in sorted(balances.rows):
        today, month = balances[day], f"{day:%Y-%m}"
        previous = balances.before(day)
        change = today.income - previous.income if previous else ZERO
        deposits, withdrawals = cash_flows.get(day, (ZERO, ZERO))
        if previous and withdrawals:
            principal = deposits - (today.invested - previous.invested)
            change += withdrawals - principal
        earned[month] = earned.get(month, ZERO) + change
        ends[month] = today
    return [MonthInterest(month, earned[month], end.gross, end.tax, end.iof) for month, end in ends.items()]


def interest_lines(balances, transactions):
    """The private report's section about the Caixinha's interest."""
    months = monthly_interest(balances, transactions)
    lines = [
        "## Caixinha interest, from the statements",
        "",
        "Earned per month, before the tax that is only due on redemption. IR and IOF are what would be due "
        "if everything were redeemed at the end of the month.",
        "",
        "| Month | Earned | Balance, before tax | IR | IOF |",
        "|---|---|---|---|---|",
    ]
    lines += [f"| {m.month} | {m.earned:.2f} | {m.gross:.2f} | {m.tax:.2f} | {m.iof:.2f} |" for m in months]
    lines += ["", f"Earned in total: R$ {sum((m.earned for m in months), ZERO):.2f}."]
    return lines

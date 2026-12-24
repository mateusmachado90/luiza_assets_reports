"""Compares the ledger's Caixinha rows with the statement, day by day. Alert only.

The statement nets each day, so a deposit and a withdrawal on one day can only be compared together.

- A day with only deposits must change the invested value by exactly what the ledger has.
- A withdrawal in the ledger is the cash received, which includes interest and leaves out tax, so
  it doesn't equal the fall in the invested value. The difference must be no less than zero and no
  more than the interest available that day. The day's interest isn't known to the cent, so it is
  bounded from above by MAX_DAILY_INTEREST, and a small error in a large balance can pass.
- Rows outside the statements' period are not covered, and no alert is raised for them.
"""

from decimal import Decimal

from luiza_reports.notes.findings import CAIXINHA_DIFFERS, CAIXINHA_MISSING, CAIXINHA_NO_MOVEMENT, Finding
from luiza_reports.notes.text import CENT

MAX_DAILY_INTEREST = Decimal("0.001")  # 0.1% a business day is about 28% a year, far above any CDI seen.
KIND = "RDB"
ZERO = Decimal(0)


def check_caixinha(balances, rows):
    """(findings, numbers of the rows that were compared)."""
    by_day = {}
    for row in rows:
        by_day.setdefault(row.day, []).append(row)
    findings, covered = [], set()
    for day, today in balances.rows.items():
        previous = balances.before(day)
        if previous is None:  # The day before isn't in any statement, so the change isn't known.
            continue
        same_day = by_day.get(day, [])
        covered.update(row.number for row in same_day)
        if found := compare_day(previous, today, same_day):
            findings.append(found)
    if balances.opens_at_zero:
        for day, same_day in by_day.items():
            if day < balances.first:
                covered.update(row.number for row in same_day)
                findings.append(finding(CAIXINHA_NO_MOVEMENT, day, same_day, f"before the first deposit in the "
                                        f"statement ({balances.first})", balances.rows[balances.first]))
    return findings, covered


def compare_day(previous, today, rows):
    change = today.invested - previous.invested
    deposits = sum((row.total for row in rows if row.total > 0), ZERO)
    cash = -sum((row.total for row in rows if row.total < 0), ZERO)
    values = f"invested value changed by {change}, ledger has deposits of {deposits} and withdrawals of {cash}"
    if cash:
        interest = cash - (deposits - change)  # The cash beyond the principal that left.
        available = previous.income - today.income + previous.gross * MAX_DAILY_INTEREST + CENT
        if -CENT <= interest <= available:
            return None
        return finding(CAIXINHA_DIFFERS, today.day, rows, f"{values}: {interest} of interest, with at most "
                                                          f"{available:.2f} available", today)
    if change == deposits:
        return None
    if not rows:
        return finding(CAIXINHA_MISSING, today.day, rows, values, today)
    return finding(CAIXINHA_NO_MOVEMENT if not change else CAIXINHA_DIFFERS, today.day, rows, values, today)


def finding(category, day, rows, detail, balance):
    columns = ("Preço total",) if category == CAIXINHA_DIFFERS else ()
    return Finding(category, day, KIND, tuple(row.number for row in rows), columns, f"{day}: {detail}",
                   (balance.source,))

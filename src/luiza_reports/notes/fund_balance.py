"""Compares the fund quotas in the ledger with the closing balance of each fund statement (#24).

A statement prints the balance in reais at the end of the month, not the quotas. The quota price
that day is interpolated from the prices of the fund's own movements around it, in the notes and
statements, as a DI fund's quota grows smoothly with the CDI. Prices from movements too small to
give a precise price are left out. The ledger's quotas times that price must give the balance.

A missing or wrong row shifts the gap from its month on, so a finding is raised only where the gap
changes, in the month of the first statement after the cause. The first statement is compared with
no gap before it, so a row missing before the statements start shows up there.
A month with no price on both sides can't be compared, unless the balance is zero.
"""

from decimal import Decimal

from luiza_reports.notes.findings import FUND_BALANCE, Finding
from luiza_reports.notes.ledger import words
from luiza_reports.notes.text import CENT
from luiza_reports.notes.types import FUND

ZERO = Decimal(0)
MAX_PRICE_ERROR = Decimal("0.001")  # Relative rounding error of a usable price.
# Relative to the balance. The estimated price is off by up to about 0.15% from month to month,
# while a come-cotas takes about 1% of the balance. A smaller error, like a typo in one row, is
# for the comparison of that row with its statement line.
TOLERANCE = Decimal("0.004")


def fund_key(name):
    return tuple(words(name or "")[:3])


def check_fund_balances(notes, rows):
    """Findings for the months where the gap between the ledger and the statements changes."""
    balances = sorted(
        (day, fund_key(fund), value, note.source)
        for note in notes for fund, day, value in note.balances
    )  # fmt: skip
    prices = {}
    for trade in (trade for note in notes for trade in note.trades if trade.kind == FUND):
        if (price := precise_price(trade)) is not None:
            prices.setdefault(fund_key(trade.symbol), {}).setdefault(trade.day, price)
    findings, gaps = [], {}
    for day, key, value, source in balances:
        quotas = sum(
            (row.quantity for row in rows
             if row.kind == FUND and fund_key(row.ticker) == key and row.day <= day and row.quantity),
            ZERO,
        )  # fmt: skip
        price = price_on(prices.get(key, {}), day)
        if price is None and value:
            continue
        gap = quotas - (value / price if value else ZERO)
        previous_day, previous = gaps.get(key, (None, ZERO))
        gaps[key] = (day, gap)
        change = gap - previous
        if abs(change) * (price or 1) <= max(value * TOLERANCE, CENT):
            continue
        estimate = f" x about {price:.6f} = {quotas * price:.2f}" if price else ""
        since = f"since the statement of {previous_day}" if previous_day else "before the first statement"
        findings.append(Finding(
            FUND_BALANCE, day, FUND, columns=("Qtde",), sources=(source,),
            detail=f"{' '.join(key)}: statement balance {value}, ledger {quotas.normalize():f} quotas"
                   f"{estimate}; {change:+.5f} quotas unexplained {since}",
        ))  # fmt: skip
    return findings


def precise_price(trade):
    """The quota price of a movement, or None if its numbers are too rounded to give one."""
    if trade.price:  # Fund notes print it.
        return trade.price
    if trade.quantity <= 0 or trade.gross <= 0:
        return None
    quantity_error = Decimal(1).scaleb(trade.quantity.as_tuple().exponent) / 2 / trade.quantity
    if quantity_error + CENT / 2 / trade.gross > MAX_PRICE_ERROR:
        return None
    return trade.gross / trade.quantity


def price_on(prices, day):
    """The quota price on a day, interpolated between the nearest prices around it."""
    if day in prices:
        return prices[day]
    before = max((known for known in prices if known < day), default=None)
    after = min((known for known in prices if known > day), default=None)
    if before is None or after is None:
        return None
    share = Decimal((day - before).days) / Decimal((after - before).days)
    return prices[before] * (prices[after] / prices[before]) ** share

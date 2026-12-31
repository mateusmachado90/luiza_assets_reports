"""Time-weighted return of the portfolio and the benchmarks over the same period (issue #14).

The owner contributes a fixed R$ 200 a month and reinvests every income, so the money coming
from outside is the contribution only: purchases made with reinvested income are not new money.
The contribution of a month is assumed to be the first transaction day of that month.

For each month the return is the growth up to the contribution day, then from there (with the
contribution added) to the end of the month. Chaining the months gives the return since the
start, which doesn't depend on how much was in the portfolio when each real was added.

A period that starts later (issue #85) is measured from `base`, the last day of the month before it,
so it grows from the real value of the portfolio and not from the first contribution. The points can
be month-ends or every trading day: both give the same return at the month-ends.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

CONTRIBUTION = Decimal(200)
ONE = Decimal(1)
NOTABLE = Decimal("0.5")  # Percent of the portfolio. Money in transit above it is listed for the owner.


@dataclass(frozen=True)
class CashMove:
    """A day when purchases minus sales, beyond the assumed contribution, moved the portfolio's value."""

    day: date
    amount: Decimal  # R$. Negative when money left the assets.
    percent: Decimal  # Of the portfolio just before, with the contribution of that day.
    rows: list[int]


def month_end(year, month):
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def checkpoints(first, last):
    """Month-ends from the month of `first`, then `last` (when it isn't itself a month-end)."""
    days, year, month = [], first.year, first.month
    while month_end(year, month) < last:
        days.append(month_end(year, month))
        year, month = year + month // 12, month % 12 + 1
    return [*days, last]


def daily_points(trading_days, start, month_ends):
    """Every trading day after `start`, plus the monthly points, so both resolutions meet at month-ends."""
    return sorted({day for day in trading_days if start < day <= month_ends[-1]} | set(month_ends))


def contribution_days(transactions):
    """The first transaction day of each month: {(year, month): day}."""
    first = {}
    for t in transactions:
        first.setdefault((t.day.year, t.day.month), t.day)
    return first


def portfolio_returns(value_at, transactions, days, contribution=CONTRIBUTION, base=None):
    """Cumulative return in percent at each of `days`, and the day it is measured from.

    value_at(day) is the portfolio value at the end of that day. `days` has every month-end of the
    period, and may have days between them. Without `base`, days[0] is in the first month, whose return
    starts from the first contribution. With it, the return starts from the value at the end of `base`.
    `transactions` is always the whole ledger: the contribution is the first one of each month.
    """
    contributions = contribution_days(transactions)
    growth, cumulative, previous = ONE, [], base
    for day in days:
        paid_on = contributions.get((day.year, day.month))
        if previous is None:
            growth *= value_at(day) / contribution
        elif paid_on and previous < paid_on <= day:  # Only once a month, whatever the points are.
            before = value_at(paid_on - timedelta(days=1))  # Just before the contribution.
            growth *= before / value_at(previous) * value_at(day) / (before + contribution)
        else:
            growth *= value_at(day) / value_at(previous)
        previous = day
        cumulative.append((growth - ONE) * 100)
    return cumulative, base or min(contributions.values())


def cash_moves(value_at, transactions, since, last, contribution=CONTRIBUTION, threshold=NOTABLE):
    """The days from `since` to `last` when trading itself moved the value by more than `threshold` percent.

    The ledger has no cash balance, so money between a sale and the next purchase is in no asset, and
    reinvested income shows up on the day of the purchase. A contribution split over two days does both.
    On a daily line these look like market moves. Nothing is corrected: they are only listed.
    """
    contributions, by_day = contribution_days(transactions), {}
    for t in transactions:
        if since <= t.day <= last:
            by_day.setdefault(t.day, []).append(t)
    moves = []
    for day, rows in by_day.items():
        expected = contribution if contributions[day.year, day.month] == day else Decimal(0)
        amount = sum((t.total for t in rows), Decimal(0)) - expected
        before = value_at(day - timedelta(days=1)) + expected
        if before and abs(amount / before * 100) > threshold:
            moves.append(CashMove(day, amount, amount / before * 100, [t.row for t in rows]))
    return moves


def start_of_month_returns(value_at, days, contribution=CONTRIBUTION, base=None):
    """The same return with every contribution assumed on the first day of its month.

    It differs from the main rule only when the first transaction of a month isn't the
    contribution, so the gap measures the effect of that assumption. `days` are monthly points only.
    """
    growth, cumulative, previous = ONE, [], base
    for day in days:
        if previous is None:
            growth *= value_at(day) / contribution
        else:
            growth *= (value_at(day) - contribution) / value_at(previous)
        previous = day
        cumulative.append((growth - ONE) * 100)
    return cumulative


def cdi_returns(cdi, start, days):
    """Cumulative CDI in percent from the day after `start` to each of `days`."""
    result, factor, index = [], ONE, 0
    rates = sorted((day, rate) for day, rate in cdi.items() if day > start)
    for day in days:
        while index < len(rates) and rates[index][0] <= day:
            factor *= ONE + rates[index][1] / 100
            index += 1
        result.append((factor - ONE) * 100)
    return result


def ibovespa_returns(closes, start, days):
    """Ibovespa in percent against the close on or before `start`. A total return index."""
    ordered = sorted(closes.items())

    def at(day):
        found = [close for when, close in ordered if when <= day]
        return found[-1] if found else None

    base = at(start)
    return [(at(day) / base - ONE) * 100 for day in days]


def ipca_returns(ipca, start, days):
    """Cumulative IPCA in percent at the month-ends among `days`, as {day: percent}.

    It counts the months after the month of `start`, whole, so it never includes inflation from
    before the first contribution. A month-end whose IPCA isn't published yet is left out: the
    benchmark is never estimated.
    """
    # Easter egg: IPCA is the biggest scam of the century. It says a basket of prices rose 4% while
    # your coffee, rent and chicken rose 40%, and it somehow still ends up as the "benchmark". We
    # compute it faithfully anyway, because this tool never corrects numbers silently, however
    # suspicious they look. (If your portfolio beats it, congratulations: you beat a magic trick.)
    result, factor = {}, ONE
    month = date(start.year + start.month // 12, start.month % 12 + 1, 1)
    for day in days:
        if day != month_end(day.year, day.month):
            continue
        target = date(day.year, day.month, 1)
        while month <= target and month in ipca:
            factor *= ONE + ipca[month] / 100
            month = date(month.year + month.month // 12, month.month % 12 + 1, 1)
        if month > target:
            result[day] = (factor - ONE) * 100
    return result

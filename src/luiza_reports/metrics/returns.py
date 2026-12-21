"""Time-weighted return of the portfolio and the benchmarks over the same period (issue #14).

The owner contributes a fixed R$ 200 a month and reinvests every income, so the money coming
from outside is the contribution only: purchases made with reinvested income are not new money.
The contribution of a month is assumed to be the first transaction day of that month.

For each month the return is the growth up to the contribution day, then from there (with the
contribution added) to the end of the month. Chaining the months gives the return since the
start, which doesn't depend on how much was in the portfolio when each real was added.
"""

from datetime import date, timedelta
from decimal import Decimal

CONTRIBUTION = Decimal(200)
ONE = Decimal(1)


def month_end(year, month):
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def checkpoints(first, last):
    """Month-ends from the month of `first`, then `last` (when it isn't itself a month-end)."""
    days, year, month = [], first.year, first.month
    while month_end(year, month) < last:
        days.append(month_end(year, month))
        year, month = year + month // 12, month % 12 + 1
    return [*days, last]


def contribution_days(transactions):
    """The first transaction day of each month: {(year, month): day}."""
    first = {}
    for t in transactions:
        first.setdefault((t.day.year, t.day.month), t.day)
    return first


def portfolio_returns(value_at, transactions, days, contribution=CONTRIBUTION):
    """Cumulative return in percent at each of `days`, and the day the portfolio started.

    value_at(day) is the portfolio value at the end of that day. days[0] is the end of the first
    month, whose return starts from the first contribution.
    """
    contributions = contribution_days(transactions)
    growth, cumulative = ONE, []
    for index, day in enumerate(days):
        if index == 0:
            growth *= value_at(day) / contribution
        else:
            previous, paid_on = days[index - 1], contributions.get((day.year, day.month))
            if paid_on and paid_on <= day:
                before = value_at(paid_on - timedelta(days=1))  # Just before the contribution.
                growth *= before / value_at(previous) * value_at(day) / (before + contribution)
            else:
                growth *= value_at(day) / value_at(previous)
        cumulative.append((growth - ONE) * 100)
    return cumulative, min(contributions.values())


def start_of_month_returns(value_at, days, contribution=CONTRIBUTION):
    """The same return with every contribution assumed on the first day of its month.

    It differs from the main rule only when the first transaction of a month isn't the
    contribution, so the gap measures the effect of that assumption.
    """
    growth, cumulative = ONE, []
    for index, day in enumerate(days):
        if index == 0:
            growth *= value_at(day) / contribution
        else:
            growth *= (value_at(day) - contribution) / value_at(days[index - 1])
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

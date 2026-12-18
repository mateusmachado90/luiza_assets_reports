"""Units held on any date, in the units B3 quoted on that date (issue #11).

COTAHIST prices are not adjusted for splits or bonus shares, so valuing a past date needs the
units held on that date, not today's. The ledger is a mix: the owner rewrote the quantities of
some splits retroactively (`ledger_adjusted`), and never recorded the bonus shares. This module
turns every trade into the units on its own trade date, then replays the events in order.

- A split multiplies the units by new/old. A reverse split keeps whole units: the fraction is
  paid in cash, as the broker does.
- A bonus adds `percent` % of the units held, whole units only, for the same reason. The owner
  keeps the whole bonus shares and reinvests the cash of the fraction, so that cash is treated
  like a dividend: not tracked, and visible later as a purchase in the ledger.
- An event applies from its ex date on, before the trades of that day.
"""

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction
from math import floor


@dataclass
class Holdings:
    """Units per ticker over time, from the ledger transactions and the corporate events."""

    timelines: dict[str, list[tuple[date, Fraction]]] = field(default_factory=dict)
    fractions: list[tuple[int, str]] = field(default_factory=list)  # (row, ticker) of odd quantities.

    def units(self, ticker, day):
        """Units held at the end of `day`: 0 before the first trade."""
        line = self.timelines.get(ticker, [])
        index = bisect_right([when for when, _ in line], day)
        return line[index - 1][1] if index else Fraction(0)

    def all_units(self, day):
        """{ticker: units} for the tickers with units at the end of `day`."""
        found = {ticker: self.units(ticker, day) for ticker in self.timelines}
        return {ticker: units for ticker, units in found.items() if units}


def build_holdings(transactions, events):
    """Replay each ticker's trades and events. Only transactions with a quantity count."""
    holdings = Holdings()
    steps = {}  # ticker -> [(day, order, kind, payload)]. Events (0) go before trades (1) of a day.
    for t in transactions:
        if t.quantity is not None:
            steps.setdefault(t.ticker, []).append((t.day, 1, "trade", t))
    for split in events.splits:
        if split.ticker in steps:
            steps[split.ticker].append((split.ex_date, 0, "split", split))
    for bonus in events.bonuses:
        if bonus.ticker in steps:
            steps[bonus.ticker].append((bonus.ex_date, 0, "bonus", bonus))
    for ticker, items in steps.items():
        items.sort(key=lambda item: (item[0], item[1]))  # Stable: the ledger order within a day.
        adjusted = [s for s in events.splits if s.ticker == ticker and s.ledger_adjusted]
        units, line = Fraction(0), []
        for day, _, kind, item in items:
            if kind == "trade":
                traded = at_trade_date(item.quantity, day, adjusted)
                if traded.denominator != Fraction(item.quantity).denominator:  # Made odd by a split.
                    holdings.fractions.append((item.row, ticker))
                units += traded
            elif units <= 0:  # Nothing held, or oversold (the validation reports it): nothing to adjust.
                pass
            elif kind == "split":
                units = Fraction(floor(units * item.new / item.old))
            else:
                units += floor(units * Fraction(item.percent) / 100)
            if line and line[-1][0] == day:
                line[-1] = (day, units)
            else:
                line.append((day, units))
        holdings.timelines[ticker] = line
    return holdings


def at_trade_date(quantity, day, adjusted_splits):
    """The quantity of a ledger row in the units of its own date: undo the splits written into it."""
    units = Fraction(quantity)
    for split in adjusted_splits:
        if day < split.ex_date:
            units /= Fraction(split.new, split.old)
    return units

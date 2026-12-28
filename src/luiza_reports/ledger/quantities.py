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
- An exchange (a merger or a share conversion, issue #2) moves the units to another ticker at a
  ratio, whole units only. The fraction and any cash part of the deal are paid in cash, treated
  like the cash of a bonus. The ledger keeps the old ticker for the trades before the exchange.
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
    sources: dict[str, str] = field(default_factory=dict)  # Ticker received in an exchange: the one given.

    def units(self, ticker, day):
        """Units held at the end of `day`: 0 before the first trade."""
        line = self.timelines.get(ticker, [])
        index = bisect_right([when for when, _ in line], day)
        return line[index - 1][1] if index else Fraction(0)

    def all_units(self, day):
        """{ticker: units} for the tickers with units at the end of `day`."""
        found = {ticker: self.units(ticker, day) for ticker in self.timelines}
        return {ticker: units for ticker, units in found.items() if units}

    def origin(self, ticker):
        """The ledger ticker a position comes from: itself, or the first one of its exchanges."""
        seen = {ticker}
        while ticker in self.sources and self.sources[ticker] not in seen:
            ticker = self.sources[ticker]
            seen.add(ticker)
        return ticker


def build_holdings(transactions, events):
    """Replay the trades and events in date order. Only transactions with a quantity count.

    All tickers are replayed together, because an exchange moves units from one to another.
    """
    holdings = Holdings()
    steps = []  # (day, order, sequence, kind, payload). Events (0) go before trades (1) of a day.
    for t in transactions:
        if t.quantity is not None:
            steps.append((t.day, 1, len(steps), "trade", t))
    for kind, items in (("split", events.splits), ("bonus", events.bonuses), ("exchange", events.exchanges)):
        steps += [(item.ex_date, 0, len(steps) + i, kind, item) for i, item in enumerate(items)]
    steps.sort(key=lambda step: step[:3])  # Stable: the ledger order within a day, then the file order.
    adjusted = {}
    for split in events.splits:
        if split.ledger_adjusted:
            adjusted.setdefault(split.ticker, []).append(split)
    units = {}  # Only the tickers traded or received so far.

    def record(ticker, day):
        line = holdings.timelines.setdefault(ticker, [])
        if line and line[-1][0] == day:
            line[-1] = (day, units[ticker])
        else:
            line.append((day, units[ticker]))

    for day, _, _, kind, item in steps:
        if kind == "trade":
            traded = at_trade_date(item.quantity, day, adjusted.get(item.ticker, []))
            if traded.denominator != Fraction(item.quantity).denominator:  # Made odd by a split.
                holdings.fractions.append((item.row, item.ticker))
            units[item.ticker] = units.get(item.ticker, Fraction(0)) + traded
            record(item.ticker, day)
            continue
        if item.ticker not in units:
            continue  # Never held before this event.
        held = units[item.ticker]
        if held > 0:  # Nothing held, or oversold (the validation reports it): nothing to adjust.
            if kind == "split":
                units[item.ticker] = Fraction(floor(held * item.new / item.old))
            elif kind == "bonus":
                units[item.ticker] += floor(held * Fraction(item.percent) / 100)
            else:
                received = floor(held * Fraction(item.ratio))
                units[item.ticker] = Fraction(0)
                if received or item.new_ticker in units:
                    units[item.new_ticker] = units.get(item.new_ticker, Fraction(0)) + received
                    holdings.sources.setdefault(item.new_ticker, item.ticker)
                    record(item.new_ticker, day)
        record(item.ticker, day)
    return holdings


def at_trade_date(quantity, day, adjusted_splits):
    """The quantity of a ledger row in the units of its own date: undo the splits written into it."""
    units = Fraction(quantity)
    for split in adjusted_splits:
        if day < split.ex_date:
            units /= Fraction(split.new, split.old)
    return units

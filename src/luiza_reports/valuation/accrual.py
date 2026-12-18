"""How much 1 real grows between two dates under a contract's terms (issue #12).

Business days are the days the CDI was published, so no holiday calendar is needed. A day's
growth comes from the CDI of that day, and accrual starts the business day after the date of
the money, as in Caixinha. Everything is before tax.

- `X% CDI`: each day grows by X% of that day's CDI.
- `CDI + Y%`: that day's CDI, plus Y% a year over 252 business days.
- `IPCA + Y%`: the month's IPCA spread over its business days, plus Y% a year over 252.
- A fixed rate of Y% a year: Y% over 252 business days.

The IPCA of a month is published after it ends. A month that has none yet is estimated with
the last published one, and `estimated()` says when a growth used it.
"""

from bisect import bisect_right
from calendar import monthrange
from datetime import date
from decimal import Decimal

from luiza_reports.valuation.terms import CDI_PERCENT, CDI_PLUS, FIXED, IPCA_PLUS

YEAR = 252  # Business days in a year, the market convention.
ONE = Decimal(1)


def per_day(yearly_percent):
    """The daily factor of a rate given in percent a year, over 252 business days."""
    return (ONE + Decimal(yearly_percent) / 100) ** (ONE / YEAR)


class Accrual:
    def __init__(self, cdi, ipca=None):
        """cdi: {day: daily rate in percent}. ipca: {first day of the month: percent}."""
        if not cdi:
            raise ValueError("The CDI series is empty.")
        self.cdi = cdi
        self.days = sorted(cdi)
        self.last_day = self.days[-1]
        self.ipca = ipca or {}
        self.last_ipca = max(self.ipca) if self.ipca else None
        self.indices = {}

    def business_days_in(self, year, month):
        """Business days of a month: the CDI days when it is over, else the weekdays."""
        first, last = date(year, month, 1), date(year, month, monthrange(year, month)[1])
        if last <= self.last_day:
            return sum(1 for day in self.days if first <= day <= last)
        return sum(1 for n in range(1, last.day + 1) if date(year, month, n).weekday() < 5)

    def ipca_for(self, day):
        """The IPCA of day's month in percent. A month after the last published one is estimated."""
        month = date(day.year, day.month, 1)
        if month in self.ipca:
            return self.ipca[month]
        if self.last_ipca is not None and month > self.last_ipca:
            return self.ipca[self.last_ipca]
        raise ValueError("The IPCA series has no value for a month the contract covers.")

    def daily(self, terms, day):
        cdi = self.cdi[day] / 100
        if terms.kind == CDI_PERCENT:
            return ONE + cdi * terms.rate / 100
        if terms.kind == CDI_PLUS:
            return (ONE + cdi) * per_day(terms.rate)
        if terms.kind == FIXED:
            return per_day(terms.rate)
        assert terms.kind == IPCA_PLUS
        monthly = self.ipca_for(day)
        spread = (ONE + monthly / 100) ** (ONE / self.business_days_in(day.year, day.month))
        return spread * per_day(terms.rate)

    def index(self, terms):
        """Cumulative growth at the end of each business day, from the first CDI day."""
        key = (terms.kind, terms.rate)
        if key not in self.indices:
            values, running = [], ONE
            for day in self.days:
                running *= self.daily(terms, day)
                values.append(running)
            self.indices[key] = values
        return self.indices[key]

    def at(self, terms, day):
        position = bisect_right(self.days, day)
        return self.index(terms)[position - 1] if position else ONE

    def factor(self, terms, start, end):
        """Growth of 1 over the business days after `start`, up to and including `end`.

        Days after the last CDI day count as no growth: the value is as of that data date.
        """
        if end <= start:
            return ONE
        return self.at(terms, end) / self.at(terms, start)

    def estimated(self, terms, start, end):
        """Whether the growth between two dates used an estimated IPCA."""
        if terms.kind != IPCA_PLUS or end <= start or self.last_ipca is None:
            return False
        last_covered = min(end, self.last_day)
        first_unpublished = date(self.last_ipca.year + self.last_ipca.month // 12,
                                 self.last_ipca.month % 12 + 1, 1)
        return last_covered >= first_unpublished

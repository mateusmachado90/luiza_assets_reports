"""Shared types of the market data modules."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


class MarketDataError(Exception):
    """Market data could not be fetched, or is not usable."""


@dataclass
class Series:
    """A daily series: CDI rates in percent, or Ibovespa closes in points."""

    name: str
    values: dict[date, Decimal]
    # Set when the refresh failed and the cache was used instead.
    warnings: list[str] = field(default_factory=list)

    @property
    def first_date(self):
        return min(self.values)

    @property
    def last_date(self):
        return max(self.values)

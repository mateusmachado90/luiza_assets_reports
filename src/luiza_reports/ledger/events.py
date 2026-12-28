"""Corporate events that change quantities or tickers: renames, splits, bonus shares and exchanges.

They are public market data, tracked in config/corporate_events.json with a source per entry.
Tickers are as in the ledger, after renames. B3 quotes (COTAHIST) are not adjusted for any of
them, so the quantity held on a date has to be rebuilt from these events (issue #11).
"""

import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from luiza_reports.paths import REPO

EVENTS_PATH = REPO / "config" / "corporate_events.json"
FILE_KEYS = {"renames", "splits", "bonuses", "exchanges"}
SPLIT_KEYS = {"ticker", "ex_date", "old", "new", "ledger_adjusted"}  # Plus an optional "source".
BONUS_KEYS = {"ticker", "ex_date", "percent", "source"}
EXCHANGE_KEYS = {"ticker", "new_ticker", "ex_date", "ratio", "source"}


class EventsError(ValueError):
    pass


@dataclass(frozen=True)
class Split:
    """A split or reverse split: `old` units became `new` units from ex_date on.

    ledger_adjusted: the owner already rewrote the ledger quantities of earlier trades in the
    units after the split. Then the trade's quantity is divided back when rebuilding history.
    """

    ticker: str  # As in the ledger, after renames.
    ex_date: date  # First trading day with the new quantities.
    old: int
    new: int
    source: str = ""
    ledger_adjusted: bool = True


@dataclass(frozen=True)
class Bonus:
    """Bonus shares: each position got `percent` % more shares, whole shares only.

    Brokers keep the whole shares and pay the fraction in cash. The owner keeps the whole shares
    and reinvests the cash, which then appears as a purchase, like a dividend. The ledger never
    reflects the bonus itself.
    """

    ticker: str
    ex_date: date
    percent: Decimal
    source: str = ""


@dataclass(frozen=True)
class Exchange:
    """A merger or a share conversion: each unit of `ticker` became `ratio` units of `new_ticker`.

    Unlike a rename, both tickers are different assets with their own quotes (issue #2), so the
    ledger keeps the old ticker for the trades before ex_date. Whole units only: the broker
    sells the fraction and pays it in cash, and any cash part of the deal (redeemable shares) is
    paid too. That cash is treated like a dividend, as with bonus shares: not tracked, and
    visible as a purchase when it's reinvested. The ledger never reflects the exchange itself.
    """

    ticker: str
    new_ticker: str
    ex_date: date  # First day the units are held as new_ticker.
    ratio: Decimal  # New units per old unit.
    source: str = ""


@dataclass
class Events:
    renames: dict[str, str] = field(default_factory=dict)  # Ticker in the notes: in the ledger.
    splits: list[Split] = field(default_factory=list)
    bonuses: list[Bonus] = field(default_factory=list)
    exchanges: list[Exchange] = field(default_factory=list)


def parse_split(item):
    """Return a Split, or None if the entry is invalid."""
    if not isinstance(item, dict) or not SPLIT_KEYS <= item.keys() <= SPLIT_KEYS | {"source"}:
        return None
    ticker, old, new = item["ticker"], item["old"], item["new"]
    source, adjusted = item.get("source", ""), item["ledger_adjusted"]
    if not (isinstance(ticker, str) and isinstance(source, str) and isinstance(adjusted, bool)
            and all(type(n) is int and n > 0 for n in (old, new)) and old != new):  # fmt: skip
        return None
    ex_date = parse_day(item["ex_date"])
    return Split(ticker.upper(), ex_date, old, new, source, adjusted) if ex_date else None


def parse_bonus(item):
    """Return a Bonus, or None if the entry is invalid. The percent is text, never a float."""
    if not isinstance(item, dict) or not BONUS_KEYS <= item.keys() <= BONUS_KEYS:
        return None
    ticker, percent, source = item["ticker"], item["percent"], item["source"]
    if not (isinstance(ticker, str) and isinstance(percent, str) and isinstance(source, str)):
        return None
    try:
        value = Decimal(percent)
    except InvalidOperation:
        return None
    ex_date = parse_day(item["ex_date"])
    return Bonus(ticker.upper(), ex_date, value, source) if ex_date and value.is_finite() and value > 0 else None


def parse_exchange(item):
    """Return an Exchange, or None if the entry is invalid. The ratio is text, never a float."""
    if not isinstance(item, dict) or item.keys() != EXCHANGE_KEYS:
        return None
    ticker, new_ticker, ratio, source = item["ticker"], item["new_ticker"], item["ratio"], item["source"]
    if not all(isinstance(v, str) for v in (ticker, new_ticker, ratio, source)) or ticker.upper() == new_ticker.upper():
        return None
    try:
        value = Decimal(ratio)
    except InvalidOperation:
        return None
    ex_date = parse_day(item["ex_date"])
    if not (ex_date and value.is_finite() and value > 0):
        return None
    return Exchange(ticker.upper(), new_ticker.upper(), ex_date, value, source)


def parse_day(text):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def parse_events(data):
    """Events from the file's contents. Raises EventsError, never with values in the message."""
    if not isinstance(data, dict) or not data.keys() <= FILE_KEYS:
        raise EventsError("config/corporate_events.json has an invalid format. See README.md.")
    renames = data.get("renames", {})
    splits, bonuses = data.get("splits", []), data.get("bonuses", [])
    exchanges = data.get("exchanges", [])
    if not (isinstance(renames, dict) and all(isinstance(v, str) for v in renames.values())
            and isinstance(splits, list) and isinstance(bonuses, list) and isinstance(exchanges, list)):  # fmt: skip
        raise EventsError("config/corporate_events.json has an invalid format. See README.md.")
    events = Events(renames, [parse_split(item) for item in splits], [parse_bonus(item) for item in bonuses],
                    [parse_exchange(item) for item in exchanges])
    if None in events.splits or None in events.bonuses:
        raise EventsError("config/corporate_events.json has an invalid split or bonus entry. See README.md.")
    if None in events.exchanges:
        raise EventsError("config/corporate_events.json has an invalid exchange entry. See README.md.")
    return events


def load_events(path=EVENTS_PATH):
    """The events file, or none at all if it doesn't exist."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Events()
    except (OSError, ValueError):
        raise EventsError("config/corporate_events.json could not be read as JSON.") from None
    return parse_events(data)

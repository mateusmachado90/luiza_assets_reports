"""Stock, fund and ETF closing prices from B3's COTAHIST files (issue #9).

B3 publishes one ZIP per year with a fixed-width record (245 characters, Latin-1) per
ticker, market and day. Only type 01 records of the standard lot market (010) are kept.
Prices are NOT adjusted for splits or bonus shares: see issue #11.

The parser checks the header and the trailer's record count, so a truncated or
corrupted download fails instead of silently losing days. Each year is cached, with all
its tickers, in the XDG cache folder (see market/data.py), so a new ticker in the ledger
needs no new download. Finished years are fetched once. The current year is fetched
at most once a day. Error messages carry only public addresses and statuses.
"""

import gzip
import json
import tempfile
import zipfile
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import requests

from luiza_reports.market.data import default_cache_dir  # Same cache folder as the other series.
from luiza_reports.market.types import MarketDataError
from luiza_reports.progress import counter, step

URL = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_A{year}.ZIP"
HEADERS = {"User-Agent": "luiza-assets-reports"}
STANDARD_LOT = "010"
MEGABYTE = 1 << 20
YEAR_END = (12, 20)  # A year whose last day is after this is complete.


@dataclass
class Year:
    year: int
    prices: dict[str, dict[date, Decimal]]  # Ticker -> day -> close.
    fetched_on: date
    warnings: list[str] = field(default_factory=list)

    @property
    def last_date(self):
        return max((max(days) for days in self.prices.values()), default=None)


@dataclass(frozen=True)
class Quote:
    day: date
    close: Decimal


def parse_cotahist(lines, year):
    """Return {ticker: {day: close}} from the lines of a COTAHIST file, or fail clearly."""
    prices, counted, trailer = {}, 0, None
    for number, line in enumerate(lines, start=1):
        line = line.rstrip("\r\n")
        kind = line[:2]
        if number == 1:
            if kind != "00" or not line.startswith(f"00COTAHIST.{year}"):
                raise MarketDataError(f"The COTAHIST file is not the one of {year}: bad header.")
        elif kind == "01":
            counted += 1
            if line[24:27] == STANDARD_LOT:
                prices.setdefault(line[12:24].strip(), {})[parse_day(line[2:10])] = parse_close(line)
        elif kind == "99":
            trailer = line
    if trailer is None:
        raise MarketDataError(f"The COTAHIST file of {year} is truncated: it has no trailer.")
    try:
        expected = int(trailer[31:42])
    except ValueError:
        raise MarketDataError(f"The COTAHIST file of {year} has a trailer that can't be read.") from None
    # B3 is not consistent: the trailer of 2026 counts only the type 01 records, and the one
    # of 2021 also counts the header and the trailer itself. Both mean a complete file.
    if expected not in (counted, counted + 2):
        raise MarketDataError(
            f"The COTAHIST file of {year} is incomplete: the trailer says {expected} records "
            f"and the file has {counted}."
        )
    return prices


def parse_day(text):
    try:
        return datetime.strptime(text, "%Y%m%d").date()
    except ValueError:
        raise MarketDataError(f"The COTAHIST file has an invalid date '{text}'.") from None


def parse_close(line):
    try:
        return Decimal(int(line[108:121])) / 100  # Last price of the day, in cents.
    except ValueError:
        raise MarketDataError("The COTAHIST file has a close that is not a number.") from None


def download(year, folder, session=None):
    """Download the year's ZIP into folder and return its path, or None if B3 has no such file."""
    session = session or requests
    target = Path(folder) / f"COTAHIST_A{year}.ZIP"
    try:
        with session.get(URL.format(year=year), headers=HEADERS, stream=True, timeout=60) as response:
            if response.status_code == 404:
                return None
            if response.status_code != 200:
                raise MarketDataError(f"B3 returned HTTP {response.status_code} for COTAHIST {year}.")
            size = int(response.headers.get("Content-Length", 0))
            total = round(size / MEGABYTE) or None
            with open(target, "wb") as file, counter(f"  Downloading {year}", total, "MB") as advance:
                for chunk in response.iter_content(MEGABYTE):
                    file.write(chunk)
                    advance(len(chunk) / MEGABYTE)
    except requests.RequestException as error:
        raise MarketDataError(f"Could not download COTAHIST {year} ({type(error).__name__}).") from None
    return target


def read_zip(path, year):
    try:
        with zipfile.ZipFile(path) as archive, archive.open(archive.namelist()[0]) as raw:
            return parse_cotahist((line.decode("latin-1") for line in raw), year)
    except (zipfile.BadZipFile, IndexError, EOFError):
        raise MarketDataError(f"The COTAHIST {year} download is not a valid ZIP file.") from None


def load_year(year, cache_dir, today, fetch=download):
    """Return the Year, from the cache when it is final or was fetched today."""
    path = Path(cache_dir) / f"cotahist-{year}.json.gz"
    cached = read_cache(path)
    if cached and is_fresh(cached, today):
        return cached
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=cache_dir) as folder:  # The ZIP is 100 MB: not in /tmp.
            zipped = fetch(year, folder)
            if zipped is None:  # No file yet: the first days of a new year.
                if year < today.year:
                    raise MarketDataError(f"B3 has no COTAHIST file for {year}.")
                fresh = Year(year, {}, today)
            else:
                with counter(f"  Reading {year}"):
                    fresh = Year(year, read_zip(zipped, year), today)
    except MarketDataError as error:
        if not cached:
            raise
        cached.warnings.append(f"{error} Using the cache, fetched on {cached.fetched_on}.")
        return cached
    write_cache(path, fresh)
    return fresh


def is_fresh(cached, today):
    last = cached.last_date
    final = cached.year < today.year and last is not None and last >= date(cached.year, *YEAR_END)
    return final or cached.fetched_on == today


def read_cache(path):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as file:
            raw = json.load(file)
        return Year(
            raw["year"],
            {t: {date.fromisoformat(d): Decimal(c) for d, c in days.items()}
             for t, days in raw["prices"].items()},
            date.fromisoformat(raw["fetched_on"]),
        )
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
        return None  # No cache, or a broken one: fetch again and overwrite it.


def write_cache(path, year):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = {
        "year": year.year,
        "fetched_on": year.fetched_on.isoformat(),
        "prices": {t: {d.isoformat(): str(c) for d, c in sorted(days.items())}
                   for t, days in sorted(year.prices.items())},
    }
    temporary = path.with_suffix(".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as file:
        json.dump(raw, file)
    temporary.replace(path)  # Never leaves a half-written cache.


class PriceBook:
    """Closes by ticker and day, with the history of renamed tickers joined to the new name.

    The ledger uses the current ticker for trades made before a rename (issue #31), while
    COTAHIST has them under the old one. renames maps old ticker -> new ticker.
    """

    def __init__(self, years, renames=None):
        self.warnings = [warning for year in years for warning in year.warnings]
        merged = {}
        for year in years:
            for ticker, days in year.prices.items():
                merged.setdefault(ticker, {}).update(days)
        for old, new in (renames or {}).items():
            if old in merged:
                merged[new] = {**merged.pop(old), **merged.get(new, {})}
        self.prices = merged
        self.days = {ticker: sorted(days) for ticker, days in merged.items()}

    def __contains__(self, ticker):
        return ticker in self.prices

    def close_on_or_before(self, ticker, day):
        """The close on day, or on the last trading day before it. None if there is none."""
        days = self.days.get(ticker, [])
        index = bisect_right(days, day)
        if not index:
            return None
        return Quote(days[index - 1], self.prices[ticker][days[index - 1]])

    def last_date(self):
        return max((days[-1] for days in self.days.values()), default=None)


def load_prices(first_year, today, renames=None, cache_dir=None, fetch=download):
    """The price book from first_year to the current year."""
    folder = cache_dir or default_cache_dir()
    step(f"Loading the B3 prices of {first_year} to {today.year}")
    years = [load_year(year, folder, today, fetch) for year in range(first_year, today.year + 1)]
    return PriceBook(years, renames)


def stale(book, tickers, as_of, max_age=timedelta(days=10)):
    """Tickers with no close, and tickers whose last close is older than max_age."""
    missing = sorted(t for t in tickers if t not in book)
    old = sorted(
        t for t in tickers
        if t in book and (quote := book.close_on_or_before(t, as_of)) and as_of - quote.day > max_age
    )
    return missing, old

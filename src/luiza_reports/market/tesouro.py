"""Tesouro Direto prices, from the Tesouro Transparente CSV (issue #10).

One file has every bond and day since 2002 (about 15 MB, `;` separated, Latin-1, decimal commas).
The prices wanted are `PU Base Manha`, the morning base price of one bond. Only the bond types
the owner can hold and the days since the start are kept in the cache, which is refreshed at
most once a day. When the source is down, the cache is used with a warning.

The ledger names a bond like "Tesouro IPCA+ 2035": the type and the maturity year.
"""

import csv
import io
import json
import os
import re
from bisect import bisect_right
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import requests

from luiza_reports.market.cache import default_cache_dir
from luiza_reports.market.cache import today as brazil_today
from luiza_reports.market.types import MarketDataError
from luiza_reports.progress import counter

URL = (
    "https://www.tesourotransparente.gov.br/ckan/dataset/df56aa42-484a-4a59-8184-7676580c81e3/"
    "resource/796d2059-14e9-44e3-80c9-2d9e30b405c1/download/PrecoTaxaTesouroDireto.csv"
)
TYPES = {  # Lowercase ledger wording -> the CSV's type.
    "ipca+": "Tesouro IPCA+",
    "ipca+ com juros semestrais": "Tesouro IPCA+ com Juros Semestrais",
    "prefixado": "Tesouro Prefixado",
    "prefixado com juros semestrais": "Tesouro Prefixado com Juros Semestrais",
    "selic": "Tesouro Selic",
}
NAME = re.compile(r"^Tesouro\s+(?P<kind>.+?)\s+(?P<year>\d{4})$", re.IGNORECASE)
COLUMNS = ("Tipo Titulo", "Data Vencimento", "Data Base", "PU Base Manha")
DEFAULT_START = date(2021, 1, 1)


def bond_of(name):
    """(CSV type, maturity year) of a ledger bond name, or None when it isn't one we know."""
    match = NAME.match(name.strip())
    kind = TYPES.get(" ".join(match["kind"].lower().split())) if match else None
    return (kind, int(match["year"])) if kind else None


def parse_csv(text, start=DEFAULT_START):
    """{(type, maturity): {day: price}} for the wanted types, from `start` on."""
    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    if not reader.fieldnames or any(column not in reader.fieldnames for column in COLUMNS):
        raise MarketDataError("The Tesouro file does not have the expected columns.")
    wanted, prices = set(TYPES.values()), {}
    for number, row in enumerate(reader, start=2):
        if row["Tipo Titulo"] not in wanted:
            continue
        try:
            base = datetime.strptime(row["Data Base"], "%d/%m/%Y").date()
            if base < start:
                continue
            maturity = datetime.strptime(row["Data Vencimento"], "%d/%m/%Y").date()
            price = Decimal(row["PU Base Manha"].replace(".", "").replace(",", "."))
        except (TypeError, ValueError, InvalidOperation, AttributeError):
            raise MarketDataError(f"The Tesouro file has a row that could not be read (line {number}).") from None
        if price <= 0:
            raise MarketDataError(f"The Tesouro file has a price that is not positive (line {number}).")
        prices.setdefault((row["Tipo Titulo"], maturity), {})[base] = price
    if not prices:
        raise MarketDataError("The Tesouro file has no prices for the bonds wanted.")
    return prices


def download(session=None):
    session = session or requests
    try:
        with counter("Downloading the Tesouro Direto prices"):
            response = session.get(URL, timeout=120)
    except requests.RequestException as error:
        raise MarketDataError(f"Could not reach Tesouro Transparente ({type(error).__name__}).") from None
    if response.status_code != 200:
        raise MarketDataError(f"Tesouro Transparente returned HTTP {response.status_code}.")
    return response.content.decode("latin-1")


class BondBook:
    """Prices per bond, with a lookup by the ledger's name."""

    def __init__(self, prices, last_date, warnings=()):
        self.prices = prices
        self.last_date = last_date
        self.warnings = list(warnings)
        self.days = {key: sorted(series) for key, series in prices.items()}

    def maturities(self, name):
        """The maturities of a ledger bond name. Empty if the name or the bond is unknown."""
        bond = bond_of(name)
        return sorted(m for kind, m in self.prices if bond and (kind, m.year) == bond)

    def price(self, name, day):
        """The price on or before `day` of the bond named in the ledger, or None.

        None also when the name matches no bond or more than one maturity of the same year,
        because guessing would value the position with the wrong bond.
        """
        found = self.maturities(name)
        if len(found) != 1:
            return None
        key = (bond_of(name)[0], found[0])
        days = self.days[key]
        index = bisect_right(days, day)
        return self.prices[key][days[index - 1]] if index else None


def load_tesouro(start=DEFAULT_START, cache_dir=None, today=None, session=None):
    """Read the cache, refreshing it first when it is from an earlier day."""
    today = today or brazil_today()
    path = Path(cache_dir or default_cache_dir()) / "tesouro.json"
    cached = read_cache(path)
    if cached and cached["fetched_on"] >= today and cached["start"] <= start:
        return BondBook(cached["prices"], max_day(cached["prices"]))
    try:
        prices = parse_csv(download(session), start)
    except MarketDataError as error:
        if not cached or cached["start"] > start:
            raise MarketDataError(f"{error} There is no cache of the Tesouro prices to use instead.") from None
        warning = f"{error} Using the cache, fetched on {cached['fetched_on']}."
        return BondBook(cached["prices"], max_day(cached["prices"]), [warning])
    write_cache(path, today, start, prices)
    return BondBook(prices, max_day(prices))


def max_day(prices):
    return max(max(series) for series in prices.values())


def read_cache(path):
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text())
        return {
            "fetched_on": date.fromisoformat(raw["fetched_on"]),
            "start": date.fromisoformat(raw["start"]),
            "prices": {
                (kind, date.fromisoformat(maturity)): {date.fromisoformat(d): Decimal(v) for d, v in series.items()}
                for kind, maturities in raw["prices"].items()
                for maturity, series in maturities.items()
            },
        }
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError):
        return None  # A broken cache is only a cache: fetch again and overwrite it.


def write_cache(path, fetched_on, start, prices):
    nested = {}
    for (kind, maturity), series in prices.items():
        nested.setdefault(kind, {})[maturity.isoformat()] = {d.isoformat(): str(v) for d, v in sorted(series.items())}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"fetched_on": fetched_on.isoformat(), "start": start.isoformat(), "prices": nested}))
    os.replace(temporary, path)  # Never leaves a half-written cache.

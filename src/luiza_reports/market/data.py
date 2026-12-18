"""CDI and Ibovespa series for the benchmark comparison, cached locally (issue #10).

The cache is public market data that can always be fetched again, so it follows the XDG
convention: `$XDG_CACHE_HOME/luiza-reports/`, which is `~/.cache/luiza-reports/` by default.
It is outside the repo, unlike the reports in `output/`. Each refresh asks only for the days after
the last refresh, with a few days of overlap so that late corrections are picked up.
When a source is down, the cache is used if it covers the period, with a warning.

Usage:
  uv run refresh-market-data [--start YYYY-MM-DD]   refresh the caches and print the data dates
"""

import json
import os
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from luiza_reports.market.bcb import fetch_cdi
from luiza_reports.market.types import MarketDataError, Series
from luiza_reports.market.yahoo import fetch_ibovespa

DEFAULT_START = date(2021, 1, 1)
OVERLAP = timedelta(days=7)  # Refetched on every refresh, to pick up late corrections.
SOURCES = {"cdi": fetch_cdi, "ibovespa": fetch_ibovespa}


def default_cache_dir():
    """$XDG_CACHE_HOME/luiza-reports, or ~/.cache/luiza-reports. Evaluated on every call."""
    base = os.environ.get("XDG_CACHE_HOME")
    return (Path(base) if base and os.path.isabs(base) else Path.home() / ".cache") / "luiza-reports"


def today():
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()


def load_cdi(start=DEFAULT_START, end=None, cache_dir=None, fetch=None):
    """Daily CDI rates in percent. Today's rate is usually not published yet."""
    return load("cdi", start, end, cache_dir, fetch)


def load_ibovespa(start=DEFAULT_START, end=None, cache_dir=None, fetch=None):
    """Daily Ibovespa closes in points, up to the last finished trading day."""
    return load("ibovespa", start, end, cache_dir, fetch)


def load(name, start, end, cache_dir, fetch):
    end = end or today()
    fetch = fetch or SOURCES[name]
    path = Path(cache_dir or default_cache_dir()) / f"{name}.json"
    cached = read_cache(path)
    covered = cached is not None and cached["covered_from"] <= start
    values = dict(cached["values"]) if covered else {}
    # Fetch only what the cache lacks; the whole period when it starts too late.
    since = max(start, cached["covered_to"] - OVERLAP) if covered else start
    warnings = []
    if not covered or cached["covered_to"] < end:
        try:
            values.update(fetch(since, end))
        except MarketDataError as error:
            if not covered:
                raise MarketDataError(f"{error} There is no cache of the {name} to use instead.") from None
            warnings.append(f"{error} Using the cache, last refreshed up to {cached['covered_to']}.")
        else:
            write_cache(path, start if not covered else cached["covered_from"], end, values)
    values = {day: value for day, value in values.items() if start <= day <= end}
    if not values:
        raise MarketDataError(f"There is no {name} data between {start} and {end}.")
    return Series(name, values, warnings)


def read_cache(path):
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text())
        return {
            "covered_from": date.fromisoformat(raw["covered_from"]),
            "covered_to": date.fromisoformat(raw["covered_to"]),
            "values": {date.fromisoformat(d): Decimal(v) for d, v in raw["values"].items()},
        }
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return None  # A broken cache is only a cache: fetch again and overwrite it.


def write_cache(path, covered_from, covered_to, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = {
        "covered_from": covered_from.isoformat(),
        "covered_to": covered_to.isoformat(),
        "values": {day.isoformat(): str(value) for day, value in sorted(values.items())},
    }
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(raw))
    os.replace(temporary, path)  # Never leaves a half-written cache.


def describe(series):
    lines = [
        f"{series.name}: {len(series.values)} days, "
        f"{series.first_date} to {series.last_date} (last data date)"
    ]
    return lines + [f"  Warning: {warning}" for warning in series.warnings]


def main(args=None):
    args = sys.argv[1:] if args is None else args
    start = DEFAULT_START
    if args[:1] == ["--start"] and len(args) == 2:
        try:
            start = date.fromisoformat(args[1])
        except ValueError:
            sys.exit("Error: --start must be a date like 2021-01-31.")
    elif args:
        sys.exit(__doc__)
    try:
        for series in (load_cdi(start), load_ibovespa(start)):
            print("\n".join(describe(series)))
    except MarketDataError as error:
        sys.exit(f"Error: {error}")


if __name__ == "__main__":
    main()

"""Ibovespa daily closes from Yahoo Finance (unofficial API, issue #10).

Asking for `range=max` returns coarse data (issue #9), so the history is requested
with explicit dates and daily interval, and the answer is checked: the granularity
must be daily and there must be no long gaps. The current day is dropped, because
its bar is an intraday value that still changes.
"""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

from luiza_reports.market.types import MarketDataError

URL = "https://query1.finance.yahoo.com/v8/finance/chart/"
IBOVESPA = "^BVSP"
HEADERS = {"User-Agent": "luiza-assets-reports"}
MAX_GAP = timedelta(days=10)  # Longer than any holiday run. Coarse data has bigger gaps.
FLOAT_DECIMALS = 4


def fetch_ibovespa(start, end, today=None, session=None):
    """Return {date: close in points} for start..end, without the current day."""
    return fetch_closes(IBOVESPA, start, end, today, session, check_gaps=True)


def fetch_closes(symbol, start, end, today=None, session=None, check_gaps=False):
    """Return {date: close} of a Yahoo symbol for start..end, without the current day.

    Illiquid tickers legitimately go many days without a close, so only the index
    is checked for gaps.
    """
    session = session or requests
    today = today or datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    params = {
        "interval": "1d",
        "period1": to_timestamp(start),
        "period2": to_timestamp(end + timedelta(days=1)),
    }
    try:
        response = session.get(URL + quote(symbol), params=params, headers=HEADERS, timeout=30)
    except requests.RequestException as error:
        name = type(error).__name__
        raise MarketDataError(f"Could not reach Yahoo Finance ({name}).") from None
    if response.status_code != 200:
        code = response.status_code
        raise MarketDataError(f"Yahoo Finance returned HTTP {code} for {symbol}.")
    try:
        closes = parse_ibovespa(response.json())
    except ValueError:
        raise MarketDataError("Yahoo Finance sent an Ibovespa answer that is not JSON.") from None
    closes = {day: close for day, close in closes.items() if day < today}
    if check_gaps:
        check_daily(closes)
    return closes


def to_timestamp(day):
    return int(datetime.combine(day, time(), UTC).timestamp())


def parse_ibovespa(answer):
    """Turn the chart API's answer into {date: Decimal close}."""
    try:
        result = answer["chart"]["result"][0]
        if result["meta"]["dataGranularity"] != "1d":
            raise MarketDataError(
                f"Yahoo Finance sent {result['meta']['dataGranularity']} data instead of daily."
            )
        offset = timedelta(seconds=result["meta"]["gmtoffset"])
        stamps = result["timestamp"]
        closes = result["indicators"]["quote"][0]["close"]
    except (KeyError, IndexError, TypeError):
        raise MarketDataError("Yahoo Finance sent an Ibovespa answer in an unexpected shape.") from None
    if len(stamps) != len(closes):
        raise MarketDataError("Yahoo Finance sent Ibovespa dates and closes of different sizes.")
    # A bar without a close is a day with no data, not a zero.
    return {
        (datetime.fromtimestamp(stamp, UTC) + offset).date(): to_decimal(close)
        for stamp, close in zip(stamps, closes, strict=True)
        if close is not None
    }


def to_decimal(close):
    return Decimal(repr(round(close, FLOAT_DECIMALS)))


def check_daily(closes):
    if not closes:
        raise MarketDataError("Yahoo Finance sent no Ibovespa closes for the period.")
    days = sorted(closes)
    gaps = [after for before, after in zip(days, days[1:]) if after - before > MAX_GAP]
    if gaps:
        raise MarketDataError(
            f"The Ibovespa data has gaps of more than {MAX_GAP.days} days, such as before "
            f"{gaps[0]}. It is probably coarser than daily."
        )

"""Daily CDI (SGS series 12) and monthly IPCA (SGS series 433) from Banco Central.

The CDI is the daily rate in percent, as published, for business days only. The IPCA is the
month's variation in percent, dated the first day of the month, and published a few days after
the month ends. Error messages carry no private data: only public API addresses and statuses.
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import requests

from luiza_reports.market.types import MarketDataError

URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{series}/dados"
CDI, IPCA = 12, 433


def fetch_cdi(start, end, session=None):
    """Return {date: daily CDI rate in percent} for start..end, as published."""
    return fetch_series(CDI, "CDI", start, end, session)


def fetch_ipca(start, end, session=None):
    """Return {first day of the month: IPCA variation in percent} for the months in start..end."""
    return fetch_series(IPCA, "IPCA", start, end, session, allow_negative=True)  # Deflation happens.


def fetch_series(series, name, start, end, session=None, allow_negative=False):
    """The API limits the window of daily series, so it is asked one year at a time."""
    session = session or requests
    rates = {}
    for year in range(start.year, end.year + 1):
        first, last = max(start, date(year, 1, 1)), min(end, date(year, 12, 31))
        params = {
            "formato": "json",
            "dataInicial": first.strftime("%d/%m/%Y"),
            "dataFinal": last.strftime("%d/%m/%Y"),
        }
        try:
            response = session.get(URL.format(series=series), params=params, timeout=30)
        except requests.RequestException as error:
            raise MarketDataError(f"Could not reach Banco Central ({type(error).__name__}) for the {name}.") from None
        if response.status_code != 200:
            raise MarketDataError(f"Banco Central returned HTTP {response.status_code} for the {name}.")
        try:
            rates.update(parse_series(response.json(), name, allow_negative))
        except ValueError:
            raise MarketDataError(f"Banco Central sent a {name} answer that is not JSON.") from None
    return rates


def parse_series(rows, name, allow_negative=False):
    """Turn the API's [{"data": "dd/mm/yyyy", "valor": "0.05"}] into {date: Decimal}."""
    if not isinstance(rows, list):  # Errors come as an object, such as {"error": ...}.
        raise MarketDataError(f"Banco Central sent an unexpected {name} answer.")
    rates = {}
    for row in rows:
        try:
            day = datetime.strptime(row["data"], "%d/%m/%Y").date()
            value = Decimal(row["valor"])
        except (KeyError, TypeError, ValueError, InvalidOperation):
            raise MarketDataError(f"Banco Central sent a {name} row that could not be read.") from None
        if value < 0 and not allow_negative:
            raise MarketDataError(f"Banco Central sent a negative {name} rate on {day}.")
        rates[day] = value
    return rates


def parse_cdi(rows):
    return parse_series(rows, "CDI")

"""CDI daily rates from Banco Central (SGS series 12).

Values are the daily rate in percent, as published, for business days only.
Error messages carry no private data: only public API addresses and statuses.
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import requests

from luiza_reports.market.types import MarketDataError

URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.12/dados"

def fetch_cdi(start, end, session=None):
    """Return {date: daily CDI rate in percent} for start..end, as published.

    The API limits the window of daily series, so it is asked one year at a time.
    """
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
            response = session.get(URL, params=params, timeout=30)
        except requests.RequestException as error:
            name = type(error).__name__
            raise MarketDataError(f"Could not reach Banco Central ({name}).") from None
        if response.status_code != 200:
            code = response.status_code
            raise MarketDataError(f"Banco Central returned HTTP {code} for the CDI.")
        try:
            rates.update(parse_cdi(response.json()))
        except ValueError:
            raise MarketDataError("Banco Central sent a CDI answer that is not JSON.") from None
    return rates


def parse_cdi(rows):
    """Turn the API's [{"data": "dd/mm/yyyy", "valor": "0.05"}] into {date: Decimal}."""
    if not isinstance(rows, list):  # Errors come as an object, such as {"error": ...}.
        raise MarketDataError("Banco Central sent an unexpected CDI answer.")
    rates = {}
    for row in rows:
        try:
            day = datetime.strptime(row["data"], "%d/%m/%Y").date()
            value = Decimal(row["valor"])
        except (KeyError, TypeError, ValueError, InvalidOperation):
            raise MarketDataError("Banco Central sent a CDI row that could not be read.") from None
        if value < 0:
            raise MarketDataError(f"Banco Central sent a negative CDI rate on {day}.")
        rates[day] = value
    return rates

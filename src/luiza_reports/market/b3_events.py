"""Splits, reverse splits and bonus shares announced by B3 (issue #11).

The listed companies and funds pages of B3 have an undocumented JSON endpoint. It answered on
2026-12-10 and 2026-12-18. It lists the events of each issuer with the last day that still has
the right ("data com"), and the factor in percent. It does not go back as far as the ledger,
so this is for detecting new events of held tickers, not for rebuilding the history.
"""

import base64
import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import requests

from luiza_reports.market.types import MarketDataError

COMPANIES = "https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/GetListedSupplementCompany/"
FUNDS = "https://sistemaswebb3-listados.b3.com.br/fundsProxy/fundsCall/GetListedSupplementFunds/"
LABELS = {"BONIFICACAO": "bonus", "DESDOBRAMENTO": "split", "GRUPAMENTO": "reverse split"}


@dataclass(frozen=True)
class B3Event:
    kind: str  # "bonus", "split" or "reverse split".
    last_day_with_right: date
    factor: Decimal  # In percent for bonus and split (100 = doubles). A ratio for a reverse split.
    isin: str  # The share class is in its ending: "OR" common, "PR" preferred, "CTF" fund quota.


def url_for(issuer, fund=False):
    """The address of an issuer's events. `issuer` is the first four letters of its tickers."""
    if fund:
        payload = {"identifierFund": issuer, "typeFund": 7, "pageNumber": 1, "pageSize": 20}
        base = FUNDS
    else:
        payload = {"issuingCompany": issuer, "language": "pt-br"}
        base = COMPANIES
    return base + base64.b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()


def fetch_events(issuer, fund=False, session=None):
    """The events of one issuer. Empty when B3 has no data for it."""
    session = session or requests
    try:
        response = session.get(url_for(issuer, fund), headers={"User-Agent": "Mozilla/5.0"}, timeout=40)
    except requests.RequestException as error:
        raise MarketDataError(f"Could not reach B3 ({type(error).__name__}).") from None
    if response.status_code != 200:
        raise MarketDataError(f"B3 returned HTTP {response.status_code} for an issuer's events.")
    try:
        return parse_events(response.json())
    except ValueError:
        raise MarketDataError("B3 sent an answer that is not JSON.") from None


def parse_events(payload):
    """The B3Event list of an answer: a list with one company, or an object for a fund."""
    record = payload[0] if isinstance(payload, list) and payload else payload
    if not record:
        return []
    if not isinstance(record, dict):
        raise MarketDataError("B3 sent an unexpected answer.")
    events = []
    for item in record.get("stockDividends") or []:
        kind = LABELS.get(item.get("label"))
        if not kind:
            continue  # Other corporate acts: capital reductions, redemptions, mergers.
        try:
            day = datetime.strptime(item["lastDatePrior"], "%d/%m/%Y").date()
            factor = Decimal(item["factor"].replace(".", "").replace(",", "."))
            events.append(B3Event(kind, day, factor, item.get("isinCode", "")))
        except (KeyError, TypeError, ValueError, InvalidOperation, AttributeError):
            raise MarketDataError("B3 sent an event that could not be read.") from None
    return events


def affects(isin, ticker):
    """Whether an event of this ISIN can be about this ticker's share class. True when unsure."""
    digits = ticker[len(ticker.rstrip("0123456789")):]
    marker = isin[-3:-1]  # "OR" (common) or "PR" (preferred) in an ISIN like BRABCDACNOR0.
    if marker == "OR":
        return digits == "3"
    if marker == "PR":
        return digits in {"4", "5", "6"}
    return True

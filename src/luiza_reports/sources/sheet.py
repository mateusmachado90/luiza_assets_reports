"""Read ledger rows from the Google Sheet through the Sheets API.

The sheet stays private: the tool logs in as a service account with read-only
access, using the key file in GOOGLE_APPLICATION_CREDENTIALS. See README.md.

Error messages never include the sheet URL, its ID or cell values, so they are
safe to paste in this public repo.
"""

import re
from datetime import date, timedelta
from decimal import Decimal

import google.auth
import requests
from google.auth.exceptions import DefaultCredentialsError, GoogleAuthError
from google.auth.transport.requests import AuthorizedSession

from luiza_reports.progress import counter
from luiza_reports.settings import apply_env_file

COLUMNS = [
    "Data", "Operação", "Ticker", "Classe", "Categoria", "Qtde", "Preço por cota",
    "Taxa liquidação", "Taxa emolumentos", "Preço total", "IRRF", "Descrição",
]  # fmt: skip
DATE_COLUMNS = {"Data"}
NUMBER_COLUMNS = {
    "Qtde", "Preço por cota", "Taxa liquidação", "Taxa emolumentos", "Preço total", "IRRF",
}  # fmt: skip

SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
API = "https://sheets.googleapis.com/v4/spreadsheets"
SHEETS_EPOCH = date(1899, 12, 30)  # Day 0 of Google Sheets date serial numbers.
# Formula results arrive as binary floats with noise like 0.30000000000000004.
# Ten decimal places are far more than any real ledger value has.
FLOAT_DECIMALS = 10


class LedgerError(Exception):
    """The ledger could not be read."""


def parse_sheet_url(sheet_url):
    """Return the spreadsheet ID and the tab's gid, or None for the first tab."""
    sheet_id = re.search(r"/spreadsheets/(?:u/\d+/)?d/([\w-]{20,})", sheet_url)
    if not sheet_id:
        raise LedgerError("The sheet URL is not a Google Sheets link.")
    gid = re.search(r"[#?&]gid=(\d+)", sheet_url)
    return sheet_id[1], int(gid[1]) if gid else None


def read_sheet(sheet_url, session=None):
    """Return one dict per ledger row, with dates, Decimals, text or None."""
    with counter("Reading the sheet"):
        return parse_cells(fetch_cells(sheet_url, "UNFORMATTED_VALUE", session))


def fetch_cells(sheet_url, render_option, session=None):
    """Return the tab's cells as the API sends them, header row included.

    render_option is "UNFORMATTED_VALUE" (numbers, and dates as serial numbers)
    or "FORMATTED_VALUE" (the text shown in the sheet).
    """
    sheet_id, gid = parse_sheet_url(sheet_url)
    session = session or authorized_session()
    tabs = get_json(session, f"{API}/{sheet_id}", {"fields": "sheets.properties(sheetId,title)"})
    titles = {tab["properties"]["sheetId"]: tab["properties"]["title"] for tab in tabs["sheets"]}
    if gid is None:
        gid = next(iter(titles))
    if gid not in titles:
        raise LedgerError("The tab in the sheet URL (gid) does not exist. Copy the URL again.")
    quoted = "'" + titles[gid].replace("'", "''") + "'"
    params = {"valueRenderOption": render_option, "dateTimeRenderOption": "SERIAL_NUMBER"}
    return get_json(session, f"{API}/{sheet_id}/values/{quoted}", params).get("values", [])


def authorized_session():
    try:
        apply_env_file()
        credentials, _ = google.auth.default(scopes=SCOPES)
    except DefaultCredentialsError:
        raise LedgerError(
            "No Google credentials found. Set GOOGLE_APPLICATION_CREDENTIALS to the path "
            "of the service account key file. See README.md."
        ) from None
    return AuthorizedSession(credentials)


def get_json(session, url, params):
    # "from None" keeps the original errors, which may carry the URL, out of tracebacks.
    try:
        response = session.get(url, params=params, timeout=30)
    except GoogleAuthError as error:
        raise LedgerError(
            f"Could not log in with the service account key ({type(error).__name__}). "
            "Check that the key file is valid and its key was not deleted."
        ) from None
    except requests.RequestException as error:
        raise LedgerError(f"Could not reach Google Sheets ({type(error).__name__}).") from None
    if response.status_code == 403:
        raise LedgerError(
            "The service account cannot open the sheet. Share the sheet with the "
            "service account's email as a viewer, and check that the Sheets API is enabled."
        )
    if response.status_code == 404:
        raise LedgerError("The sheet was not found. Check LUIZA_SHEET_URL.")
    if response.status_code != 200:
        raise LedgerError(f"The Sheets API returned HTTP {response.status_code}.")
    return response.json()


def parse_cells(cells):
    """Turn raw unformatted cells into typed rows, and check the header."""
    header, *rows = cells or [[]]
    wrong = [column for column in COLUMNS if header.count(column) != 1]
    if wrong:
        raise LedgerError(
            f"Missing or duplicated columns: {', '.join(wrong)}. "
            "If this is the wrong tab, open the ledger tab and copy its URL, including gid."
        )
    while rows and all(cell == "" for cell in rows[-1]):
        rows.pop()
    if not rows:
        raise LedgerError("The ledger has no rows.")
    ledger = []
    for number, row in enumerate(rows, start=2):  # Row 1 is the header.
        row = row + [""] * (len(header) - len(row))  # The API omits trailing blank cells.
        ledger.append({
            column: parse_cell(row[header.index(column)], column, number) for column in COLUMNS
        })
    return ledger


def parse_cell(value, column, number):
    if value == "":
        return None
    if column in DATE_COLUMNS:
        if isinstance(value, int) and not isinstance(value, bool):
            return SHEETS_EPOCH + timedelta(days=value)
        raise LedgerError(f"Row {number}: '{column}' is not a date without time.")
    if column in NUMBER_COLUMNS:
        if isinstance(value, float):
            return Decimal(repr(round(value, FLOAT_DECIMALS)))
        if isinstance(value, int) and not isinstance(value, bool):
            return Decimal(value)
        raise LedgerError(f"Row {number}: '{column}' is not a number.")
    if isinstance(value, str):
        return value
    raise LedgerError(f"Row {number}: '{column}' is not text.")

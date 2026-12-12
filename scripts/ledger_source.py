"""Read raw ledger rows from the Google Sheet, or from a local CSV export.

The sheet is read without credentials, so it must be shared by link. Private
access is tracked in issue #8. Error messages never include the sheet URL or
cell values, so they are safe to paste in this public repo.
"""

import csv
import io
import re
import urllib.error
import urllib.request

COLUMNS = [
    "Data", "Operação", "Ticker", "Categoria", "Qtde", "Preço por cota",
    "Taxa liquidação", "Taxa emolumentos", "Preço total", "IRRF", "Descrição",
]  # fmt: skip


class LedgerError(Exception):
    """The ledger could not be read."""


def export_url(sheet_url):
    """Turn a browser or share link into the CSV export link of the same tab."""
    sheet_id = re.search(r"/spreadsheets/(?:u/\d+/)?d/([\w-]{20,})", sheet_url)
    if not sheet_id:
        raise LedgerError("The sheet URL is not a Google Sheets link.")
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id[1]}/export?format=csv"
    gid = re.search(r"[#?&]gid=(\d+)", sheet_url)
    return f"{url}&gid={gid[1]}" if gid else url  # Without gid: first tab.


def read_sheet(sheet_url):
    url = export_url(sheet_url)
    # "from None" keeps the original error, which may carry the URL, out of tracebacks.
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            content_type = response.headers.get_content_type()
            body = response.read()
    except urllib.error.HTTPError as error:
        raise LedgerError(
            f"Google returned HTTP {error.code}. Check the link, the tab and the sharing."
        ) from None
    except OSError as error:
        raise LedgerError(f"Could not reach Google Sheets ({type(error).__name__}).") from None
    if content_type != "text/csv":  # A private sheet redirects to a login page.
        raise LedgerError("Google did not return CSV. The sheet is probably not shared by link.")
    return parse_rows(body.decode("utf-8-sig"), delimiter=",")


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as file:
        return parse_rows(file.read(), delimiter=";")


def parse_rows(text, delimiter):
    """Return one dict per ledger row, with the cell text unchanged."""
    header, *rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)) or [[]]
    wrong = [column for column in COLUMNS if header.count(column) != 1]
    if wrong:
        raise LedgerError(
            f"Missing or duplicated columns: {', '.join(wrong)}. "
            "If this is the wrong tab, open the ledger tab and copy its URL, including gid."
        )
    while rows and not any(cell.strip() for cell in rows[-1]):
        rows.pop()
    if not rows:
        raise LedgerError("The ledger has no rows.")
    return [dict(zip(header, row)) for row in rows]

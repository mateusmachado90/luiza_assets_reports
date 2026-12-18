"""Offline tests with synthetic data only."""

import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import requests
from google.auth.exceptions import DefaultCredentialsError, RefreshError

from luiza_reports.sources.sheet import COLUMNS, LedgerError, parse_cells, parse_sheet_url, read_sheet

SHEET_ID = "synthetic-sheet-id-0123456789"
URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/edit?gid=42#gid=42"
TABS = {"sheets": [
    {"properties": {"sheetId": 0, "title": "Other"}},
    {"properties": {"sheetId": 42, "title": "Ledger's tab"}},
]}  # fmt: skip
# Unformatted values: 47120 is 02/01/2029. Trailing blank cells are omitted, as the API does.
BUY = [47120, "Compra", "TEST3", "", "RV-Ações", 10, 123.45, 0.05, "", 1234.55]
SELL = [47152, "Venda", "TEST3", "", "RV-Ações", -1, 100, "", "", -100, "", "a, b; c"]


class FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code, self.body = status_code, body

    def json(self):
        return self.body


class FakeSession:
    """Answers the metadata call, then the values call, and records the calls."""

    def __init__(self, values, status_code=200):
        self.values, self.status_code, self.calls = values, status_code, []

    def get(self, url, params, timeout):
        self.calls.append((url, params))
        if self.status_code != 200:
            return FakeResponse(self.status_code)
        if "/values/" in url:
            return FakeResponse(200, {"values": self.values})
        return FakeResponse(200, TABS)


class SheetUrlTest(unittest.TestCase):
    def test_link_formats(self):
        base = "https://docs.google.com/spreadsheets"
        self.assertEqual(parse_sheet_url(URL), (SHEET_ID, 42))
        self.assertEqual(parse_sheet_url(f"{base}/u/0/d/{SHEET_ID}/edit#gid=7"), (SHEET_ID, 7))
        self.assertEqual(parse_sheet_url(f"{base}/d/{SHEET_ID}/edit?usp=sharing"), (SHEET_ID, None))

    def test_rejects_other_links(self):
        with self.assertRaises(LedgerError):
            parse_sheet_url("https://example.com/")


class ReadSheetTest(unittest.TestCase):
    def test_reads_the_tab_in_the_url(self):
        session = FakeSession([COLUMNS, BUY, SELL])
        rows = read_sheet(URL, session)
        values_url, params = session.calls[1]
        self.assertTrue(values_url.endswith(f"/{SHEET_ID}/values/'Ledger''s tab'"))
        self.assertEqual(params["valueRenderOption"], "UNFORMATTED_VALUE")
        self.assertEqual(rows[0]["Data"], date(2029, 1, 2))
        self.assertEqual(rows[0]["Preço por cota"], Decimal("123.45"))
        self.assertIsNone(rows[0]["Descrição"])
        self.assertEqual(rows[1]["Qtde"], Decimal(-1))
        self.assertEqual(rows[1]["Descrição"], "a, b; c")

    def test_first_tab_without_gid(self):
        session = FakeSession([COLUMNS, BUY])
        read_sheet(f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/edit", session)
        self.assertTrue(session.calls[1][0].endswith("/values/'Other'"))

    def test_unknown_gid(self):
        with self.assertRaisesRegex(LedgerError, "gid"):
            read_sheet(URL.replace("42", "99"), FakeSession([COLUMNS, BUY]))

    def test_http_errors(self):
        for status, message in ((403, "Share the sheet"), (404, "not found"), (500, "HTTP 500")):
            with self.subTest(status=status), self.assertRaisesRegex(LedgerError, message):
                read_sheet(URL, FakeSession([], status))

    def test_failures_do_not_leak_the_url(self):
        failures = (requests.ConnectionError(URL), RefreshError(URL), DefaultCredentialsError(URL))
        for failure in failures:
            with self.subTest(failure=type(failure).__name__):
                session = FakeSession([])
                with (
                    patch.object(session, "get", side_effect=failure),
                    patch("google.auth.default", side_effect=failure),
                    self.assertRaises(LedgerError) as caught,
                ):
                    read_sheet(URL, None if isinstance(failure, DefaultCredentialsError) else session)
                self.assertNotIn(SHEET_ID, str(caught.exception))
                self.assertTrue(caught.exception.__suppress_context__)


class ParseCellsTest(unittest.TestCase):
    def test_float_noise_is_removed_but_real_digits_stay(self):
        noisy = [*BUY[:6], 0.1 + 0.2, "", "", 1234.5678]
        row = parse_cells([COLUMNS, noisy])[0]
        self.assertEqual(row["Preço por cota"], Decimal("0.3"))
        self.assertEqual(row["Preço total"], Decimal("1234.5678"))

    def test_wrong_types(self):
        cases = [
            (["02/01/2029", *BUY[1:]], "Row 2: 'Data' is not a date"),
            ([47120.5, *BUY[1:]], "Row 2: 'Data' is not a date"),
            ([*BUY[:9], "1.234,55"], "Row 2: 'Preço total' is not a number"),
            ([*BUY[:2], 3, *BUY[3:]], "Row 2: 'Ticker' is not text"),
        ]
        for row, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(LedgerError, message):
                parse_cells([COLUMNS, row])

    def test_renamed_column(self):
        with self.assertRaisesRegex(LedgerError, "columns: Data"):
            parse_cells([["Date", *COLUMNS[1:]], BUY])

    def test_empty_ledger(self):
        for cells in ([], [COLUMNS], [COLUMNS, [""] * 11], [COLUMNS, []]):
            with self.subTest(cells=cells), self.assertRaises(LedgerError):
                parse_cells(cells)

    def test_trailing_blank_rows_are_ignored(self):
        self.assertEqual(len(parse_cells([COLUMNS, BUY, [], [""] * 3])), 1)


if __name__ == "__main__":
    unittest.main()

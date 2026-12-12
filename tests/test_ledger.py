"""Offline tests with synthetic data only."""

import csv
import io
import sys
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from ledger_source import COLUMNS, LedgerError, export_url, parse_rows, read_sheet
from ledger_summary import summarize

SHEET_ID = "synthetic-sheet-id-0123456789"
URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/edit?gid=42#gid=42"
EXPORT = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=csv"
BUY = ["02/01/2030", "Compra", "TEST3", "RV-Ações", "10", "123,45", "0,05", "", "1.234,55", "", ""]
SELL = ["03/02/2030", "Venda", "TEST3", "RV-Ações", "-1", "100", "", "", "-100", "", "a, b; c"]


def to_csv(rows, delimiter=","):
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=delimiter).writerows(rows)
    return buffer.getvalue()


def fake_response(body, content_type="text/csv; charset=utf-8"):
    response = io.BytesIO(body.encode())
    response.headers = Message()
    response.headers["Content-Type"] = content_type
    return response


class ExportUrlTest(unittest.TestCase):
    def test_link_formats(self):
        base = "https://docs.google.com/spreadsheets"
        self.assertEqual(export_url(URL), f"{EXPORT}&gid=42")
        self.assertEqual(export_url(f"{base}/u/0/d/{SHEET_ID}/edit#gid=7"), f"{EXPORT}&gid=7")
        self.assertEqual(export_url(f"{base}/d/{SHEET_ID}/edit?usp=sharing"), EXPORT)

    def test_rejects_other_links(self):
        with self.assertRaises(LedgerError):
            export_url("https://example.com/")


class ReadSheetTest(unittest.TestCase):
    def test_sheet_and_csv_give_the_same_rows(self):
        table = [COLUMNS, BUY, SELL]
        with patch("urllib.request.urlopen", return_value=fake_response(to_csv(table))) as get:
            rows = read_sheet(URL)
        self.assertEqual(get.call_args.args[0], f"{EXPORT}&gid=42")
        self.assertEqual(rows, parse_rows(to_csv(table, ";"), ";"))
        self.assertEqual(rows[1]["Descrição"], "a, b; c")

    def test_login_page_is_an_error(self):
        with patch("urllib.request.urlopen", return_value=fake_response("<html>", "text/html")):
            with self.assertRaisesRegex(LedgerError, "not shared"):
                read_sheet(URL)

    def test_network_errors_do_not_leak_the_url(self):
        http_error = urllib.error.HTTPError(URL, 404, "Not Found", Message(), io.BytesIO())
        for failure in (http_error, urllib.error.URLError(URL), TimeoutError()):
            with self.subTest(failure=type(failure).__name__):
                with patch("urllib.request.urlopen", side_effect=failure):
                    with self.assertRaises(LedgerError) as caught:
                        read_sheet(URL)
                self.assertNotIn(SHEET_ID, str(caught.exception))
                self.assertTrue(caught.exception.__suppress_context__)


class ParseTest(unittest.TestCase):
    def test_renamed_column(self):
        header = ["Date", *COLUMNS[1:]]
        with self.assertRaisesRegex(LedgerError, "columns: Data"):
            parse_rows(to_csv([header, BUY]), ",")

    def test_empty_ledger(self):
        for text in ("", to_csv([COLUMNS]), to_csv([COLUMNS, [""] * 11])):
            with self.subTest(text=text), self.assertRaises(LedgerError):
                parse_rows(text, ",")

    def test_trailing_blank_rows_are_ignored(self):
        rows = parse_rows(to_csv([COLUMNS, BUY, [""] * 11, [""] * 11]), ",")
        self.assertEqual(len(rows), 1)


class SummaryTest(unittest.TestCase):
    def summarize(self, *rows):
        return summarize(parse_rows(to_csv([COLUMNS, *rows]), ","))

    def test_totals(self):
        summary = self.summarize(BUY, SELL)
        self.assertIn("2030-01 to 2030-02", summary)
        self.assertIn("2 x R$ 200.00 = R$ 400.00", summary)
        self.assertIn("Net cash invested:   R$ 1134.55", summary)
        self.assertIn("Reinvested income:   R$ 734.55", summary)

    def test_blank_row_in_the_middle(self):
        with self.assertRaisesRegex(LedgerError, "Row 3: blank or invalid 'Data'"):
            self.summarize(BUY, [""] * 11, SELL)

    def test_wrong_number_format(self):
        for text in ("1,234.55", "200.00", "R$ 10,00", ""):
            with self.subTest(text=text), self.assertRaisesRegex(LedgerError, "Row 2.*Preço total"):
                self.summarize([*BUY[:8], text, *BUY[9:]])


if __name__ == "__main__":
    unittest.main()

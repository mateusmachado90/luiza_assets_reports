"""Offline tests of the COTAHIST parser, cache, price book and check, with synthetic files."""

import gzip
import tempfile
import unittest
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import requests

import ledger_fixtures as fake
from luiza_reports.cli import check_prices as check_prices
from luiza_reports.ledger.events import Events, Exchange, Split
from luiza_reports.ledger.validation import validate
from luiza_reports.market import cotahist
from luiza_reports.market.cotahist import PriceBook, Quote, Year, download, load_year, parse_cotahist, stale
from luiza_reports.market.types import MarketDataError

TODAY = date(2029, 6, 1)


def header(year=2029):
    return f"00COTAHIST.{year}BOVESPA 20290601".ljust(245)


def record(day, ticker, close, market="010", kind="01"):
    """A 245-character record, with the fields B3 documents at the positions the parser reads."""
    line = list(" " * 245)
    for start, text in ((0, kind), (2, f"{day:%Y%m%d}"), (10, "02"), (12, ticker.ljust(12)),
                        (24, market), (108, f"{round(Decimal(close) * 100):013d}")):
        line[start:start + len(text)] = text
    return "".join(line)


def trailer(count, year=2029):
    return f"99COTAHIST.{year}BOVESPA 20290601{count:011d}".ljust(245)


def lines(*records, year=2029, extra=0):
    return [header(year), *records, trailer(len(records) + extra, year)]


class ParseTest(unittest.TestCase):
    def test_keeps_only_the_standard_lot_market(self):
        got = parse_cotahist(lines(
            record(date(2029, 1, 2), "TEST3", "10.55"),
            record(date(2029, 1, 3), "TEST3", "11"),
            record(date(2029, 1, 2), "TEST3F", "10.5", market="020"),  # Fractional lot.
            record(date(2029, 1, 2), "TEST3C", "9", market="070"),  # Options.
        ), 2029)
        self.assertEqual(got, {"TEST3": {date(2029, 1, 2): Decimal("10.55"), date(2029, 1, 3): Decimal("11")}})

    def test_close_is_in_cents_and_is_exact(self):
        got = parse_cotahist(lines(record(date(2029, 1, 2), "TEST3", "0.07")), 2029)
        self.assertEqual(got["TEST3"][date(2029, 1, 2)], Decimal("0.07"))

    def test_trailer_count_may_include_header_and_trailer(self):
        row = record(date(2029, 1, 2), "TEST3", "10")
        for extra in (0, 2):  # B3 counts both ways, depending on the year.
            self.assertIn("TEST3", parse_cotahist(lines(row, extra=extra), 2029))

    def test_truncated_or_corrupt_files_fail(self):
        row = record(date(2029, 1, 2), "TEST3", "10")
        cases = {
            "no trailer": [header(), row],
            "missing records": [header(), row, trailer(500)],
            "other year": lines(row, year=2028),
            "no header": [row, trailer(1)],
            "bad trailer": [header(), row, "99COTAHIST.2029BOVESPA 20290601" + "x" * 11],
            "bad date": lines(record(date(2029, 1, 2), "TEST3", "10").replace("20290102", "2029xx02")),
            "bad close": lines(record(date(2029, 1, 2), "TEST3", "10")[:108] + "x" * 13 + " " * 124),
        }
        for name, content in cases.items():
            with self.subTest(name), self.assertRaises(MarketDataError):
                parse_cotahist(content, 2029)

    def test_line_endings_are_ignored(self):
        content = [line + "\r\n" for line in lines(record(date(2029, 1, 2), "TEST3", "10"))]
        self.assertIn("TEST3", parse_cotahist(content, 2029))


class FakeResponse:
    def __init__(self, status_code=200, content=b""):
        self.status_code, self.content = status_code, content
        self.headers = {"Content-Length": str(len(content))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_content(self, size):
        yield self.content


class FakeSession:
    def __init__(self, response):
        self.response, self.urls = response, []

    def get(self, url, **kwargs):
        self.urls.append(url)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class DownloadTest(unittest.TestCase):
    def test_downloads_the_year_and_returns_none_for_404(self):
        with tempfile.TemporaryDirectory() as folder:
            session = FakeSession(FakeResponse(content=b"zip bytes"))
            path = download(2029, folder, session)
            self.assertEqual(path.read_bytes(), b"zip bytes")
            self.assertTrue(session.urls[0].endswith("COTAHIST_A2029.ZIP"))
            self.assertIsNone(download(2029, folder, FakeSession(FakeResponse(404))))

    def test_failures_are_clear(self):
        with tempfile.TemporaryDirectory() as folder:
            for response in (FakeResponse(503), requests.ConnectionError("secret")):
                with self.subTest(type(response).__name__), self.assertRaises(MarketDataError) as caught:
                    download(2029, folder, FakeSession(response))
                self.assertNotIn("secret", str(caught.exception))

    def test_reads_a_zip_and_rejects_a_bad_one(self):
        with tempfile.TemporaryDirectory() as folder:
            good = Path(folder, "good.zip")
            content = "\n".join(lines(record(date(2029, 1, 2), "TEST3", "10"))).encode("latin-1")
            with zipfile.ZipFile(good, "w") as archive:
                archive.writestr("COTAHIST_A2029.TXT", content)
            self.assertIn("TEST3", cotahist.read_zip(good, 2029))
            bad = Path(folder, "bad.zip")
            bad.write_bytes(b"not a zip")
            with self.assertRaises(MarketDataError):
                cotahist.read_zip(bad, 2029)


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.fetched = []

    def source(self, prices, fail=False, missing=False):
        def fetch(year, folder):
            self.fetched.append(year)
            if fail:
                raise MarketDataError("B3 is down.")
            if missing:
                return None
            path = Path(folder, "x.zip")
            content = "\n".join(lines(*prices, year=year)).encode("latin-1")
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("x.txt", content)
            return path
        return fetch

    def load(self, year, today, fetch):
        return load_year(year, self.directory.name, today, fetch)

    def test_current_year_is_fetched_once_a_day(self):
        rows = [record(date(2029, 5, 31), "TEST3", "10")]
        self.load(2029, TODAY, self.source(rows))
        self.load(2029, TODAY, self.source(rows))
        self.assertEqual(self.fetched, [2029])
        self.load(2029, TODAY + timedelta(days=1), self.source(rows))
        self.assertEqual(self.fetched, [2029, 2029])

    def test_finished_year_is_fetched_once(self):
        rows = [record(date(2028, 12, 28), "TEST3", "10")]
        self.load(2028, date(2029, 1, 5), self.source(rows))
        self.load(2028, date(2029, 6, 1), self.source(rows))
        self.assertEqual(self.fetched, [2028])

    def test_year_cached_before_it_ended_is_fetched_again(self):
        self.load(2028, date(2028, 12, 1), self.source([record(date(2028, 11, 30), "TEST3", "10")]))
        self.load(2028, date(2029, 1, 5), self.source([record(date(2028, 12, 28), "TEST3", "10")]))
        self.assertEqual(self.fetched, [2028, 2028])

    def test_cache_round_trip_keeps_exact_decimals(self):
        self.load(2029, TODAY, self.source([record(date(2029, 5, 31), "TEST3", "10.07")]))
        cached = cotahist.read_cache(Path(self.directory.name, "cotahist-2029.json.gz"))
        self.assertEqual(cached.prices["TEST3"][date(2029, 5, 31)], Decimal("10.07"))

    def test_source_down_uses_the_cache_with_a_warning(self):
        self.load(2029, TODAY, self.source([record(date(2029, 5, 31), "TEST3", "10")]))
        year = self.load(2029, TODAY + timedelta(days=1), self.source([], fail=True))
        self.assertIn("TEST3", year.prices)
        self.assertIn("Using the cache, fetched on 2029-06-01", year.warnings[0])

    def test_source_down_without_cache_fails(self):
        with self.assertRaises(MarketDataError):
            self.load(2029, TODAY, self.source([], fail=True))

    def test_no_file_yet_is_fine_only_for_the_current_year(self):
        self.assertEqual(self.load(2029, date(2029, 1, 2), self.source([], missing=True)).prices, {})
        with self.assertRaisesRegex(MarketDataError, "no COTAHIST file"):
            self.load(2028, date(2029, 1, 2), self.source([], missing=True))

    def test_broken_cache_is_replaced(self):
        Path(self.directory.name, "cotahist-2029.json.gz").write_bytes(gzip.compress(b"{broken"))
        year = self.load(2029, TODAY, self.source([record(date(2029, 5, 31), "TEST3", "10")]))
        self.assertIn("TEST3", year.prices)


def book(prices, renames=None):
    return PriceBook([Year(2029, {t: {date(2029, *d): Decimal(c) for d, c in days.items()}
                                  for t, days in prices.items()}, TODAY)], renames)


class PriceBookTest(unittest.TestCase):
    PRICES = {"TEST3": {(1, 2): "10", (1, 5): "11"}}

    def test_close_on_or_before(self):
        prices = book(self.PRICES)
        self.assertEqual(prices.close_on_or_before("TEST3", date(2029, 1, 5)), Quote(date(2029, 1, 5), Decimal(11)))
        self.assertEqual(prices.close_on_or_before("TEST3", date(2029, 1, 4)).close, Decimal(10))  # Weekend gap.
        self.assertEqual(prices.close_on_or_before("TEST3", date(2029, 3, 1)).day, date(2029, 1, 5))
        self.assertIsNone(prices.close_on_or_before("TEST3", date(2029, 1, 1)))
        self.assertIsNone(prices.close_on_or_before("NONE3", date(2029, 1, 5)))

    def test_renamed_ticker_joins_the_old_history(self):
        prices = book({"OLDX3": {(1, 2): "10"}, "NEWX3": {(1, 9): "12"}}, {"OLDX3": "NEWX3"})
        self.assertEqual(prices.close_on_or_before("NEWX3", date(2029, 1, 3)).close, Decimal(10))
        self.assertEqual(prices.close_on_or_before("NEWX3", date(2029, 1, 9)).close, Decimal(12))
        self.assertNotIn("OLDX3", prices)

    def test_rename_without_old_history_changes_nothing(self):
        self.assertIn("NEWX3", book({"NEWX3": {(1, 9): "12"}}, {"OLDX3": "NEWX3"}))

    def test_years_are_joined_and_warnings_kept(self):
        first, second = Year(2028, {"TEST3": {date(2028, 12, 28): Decimal(9)}}, TODAY, ["old"]), \
            Year(2029, {"TEST3": {date(2029, 1, 2): Decimal(10)}}, TODAY)
        prices = PriceBook([first, second])
        self.assertEqual(prices.close_on_or_before("TEST3", date(2029, 1, 1)).close, Decimal(9))
        self.assertEqual(prices.warnings, ["old"])
        self.assertEqual(prices.last_date(), date(2029, 1, 2))

    def test_stale_tickers(self):
        prices = book({"FRESH3": {(1, 30): "1"}, "OLD3": {(1, 2): "1"}})
        missing, old = stale(prices, ["FRESH3", "OLD3", "NONE3"], date(2029, 2, 1))
        self.assertEqual((missing, old), (["NONE3"], ["OLD3"]))


class CheckTest(unittest.TestCase):
    def ledger(self):
        return validate([
            fake.row("HELD3", 1, 10, 10, day=date(2029, 1, 2)),
            fake.row("GONE3", 1, 10, 10, day=date(2029, 1, 2)),
            fake.row("SOLD3", 1, 10, 10, day=date(2029, 1, 2)),
            fake.row("SOLD3", -1, 10, -10, day=date(2029, 1, 3), operation="Venda"),
            fake.row("BANK", 50, 1, 50, category="RF-CDB", day=date(2029, 1, 2)),
        ], TODAY)

    def test_check_reports_held_listed_assets_only(self):
        prices = book({"HELD3": {(1, 2): "10", (1, 30): "11"}, "GONE3": {(1, 2): "10"},
                       "SOLD3": {(1, 2): "10"}})
        held, missing, old, gaps = check_prices.check(self.ledger(), prices, date(2029, 2, 1))
        self.assertEqual(set(held), {"HELD3", "GONE3"})  # Sold out and fixed income are not checked.
        self.assertEqual((missing, old), ([], ["GONE3"]))
        self.assertEqual([t.ticker for t in gaps], ["SOLD3"])  # Sold on a day with no close.

    def test_a_position_closed_by_a_reverse_split_is_not_held(self):
        # One unit, and a 5:1 reverse split: the broker pays the 0.2 unit in cash and the position is gone.
        events = Events(splits=[Split("HELD3", date(2029, 1, 20), 5, 1, "", False)])
        prices = book({"HELD3": {(1, 2): "10"}, "GONE3": {(1, 2): "10"}})
        held = check_prices.check(self.ledger(), prices, date(2029, 2, 1), events)[0]
        self.assertEqual(set(held), {"GONE3"})

    def test_an_exchange_moves_the_check_to_the_new_ticker(self):
        events = Events(exchanges=[Exchange("HELD3", "NEWX3", date(2029, 1, 20), Decimal(2), "")])
        prices = book({"NEWX3": {(1, 30): "5"}, "GONE3": {(1, 30): "10"}})
        held, missing, old, _ = check_prices.check(self.ledger(), prices, date(2029, 2, 1), events)
        self.assertEqual(held, {"NEWX3": "RV-Ações", "GONE3": "RV-Ações"})  # The category of HELD3.
        self.assertEqual((missing, old), ([], []))

    def test_terminal_summary_has_no_tickers(self):
        prices = book({"HELD3": {(1, 2): "10"}})
        found = check_prices.check(self.ledger(), prices, date(2029, 2, 1))
        text = check_prices.summary(*found, prices, date(2029, 2, 1))
        self.assertIn("No price at all:    1", text)
        for ticker in ("HELD3", "GONE3", "SOLD3"):
            self.assertNotIn(ticker, text)
        self.assertIn("GONE3", check_prices.details(*found, prices, date(2029, 2, 1)))

    def test_the_loaded_prices_are_shared(self):
        prices = book({"HELD3": {(1, 2): "10"}})
        rows = [fake.row("HELD3", 1, 10, 10, day=date(2029, 1, 2))]
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(check_prices, "load_prices", return_value=prices) as load, \
                patch("builtins.print"):
            args = type("Args", (), {"report": str(Path(folder, "report.md"))})()
            status, shared = check_prices.run_and_share(args, rows)
        self.assertEqual(status, check_prices.OK)
        self.assertIs(shared, prices)
        load.assert_called_once()

    def run_main(self, prices, rows):
        with tempfile.TemporaryDirectory() as folder, \
                patch.dict("os.environ", {"LUIZA_SHEET_URL": "synthetic"}), \
                patch.object(check_prices, "read_sheet", return_value=rows), \
                patch.object(check_prices, "load_config"), \
                patch.object(check_prices, "load_prices", return_value=prices), \
                patch("luiza_reports.notes.report.PRIVATE_FOLDERS", (Path(folder).resolve(),)), \
                patch("builtins.print"):
            return check_prices.main(["--report", str(Path(folder, "report.md"))])

    def test_exit_status(self):
        rows = [fake.row("HELD3", 1, 10, 10, day=date(2029, 1, 2))]
        ok = book({"HELD3": {(1, 2): "10"}})
        ok.last_date = lambda: date(2029, 1, 3)
        self.assertEqual(self.run_main(ok, rows), check_prices.OK)
        self.assertEqual(self.run_main(book({"OTHER3": {(1, 2): "10"}}), rows), check_prices.FINDINGS)
        self.assertEqual(self.run_main(ok, [fake.row(operation="Aluguel")]), check_prices.FAILED)


if __name__ == "__main__":
    unittest.main()

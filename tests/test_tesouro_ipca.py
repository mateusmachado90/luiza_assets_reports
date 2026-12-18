"""IPCA and Tesouro prices (issue #10). Offline, with synthetic data only."""

import json
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import requests

from luiza_reports.market import data, tesouro
from luiza_reports.market.bcb import fetch_ipca, parse_series
from luiza_reports.market.types import MarketDataError

HEADER = ("Tipo Titulo;Data Vencimento;Data Base;Taxa Compra Manha;Taxa Venda Manha;"
          "PU Compra Manha;PU Venda Manha;PU Base Manha")
TODAY = date(2029, 6, 15)


def line(kind, maturity, base, price):
    return f"{kind};{maturity};{base};1,00;1,10;0,00;0,00;{price}"


CSV = "\n".join([
    HEADER,
    line("Tesouro IPCA+", "15/08/2035", "02/01/2029", "1.234,56"),
    line("Tesouro IPCA+", "15/08/2035", "05/01/2029", "1.300,00"),
    line("Tesouro IPCA+", "15/05/2045", "02/01/2029", "900,00"),
    line("Tesouro Prefixado", "01/01/2031", "02/01/2029", "700,10"),
    line("Tesouro IPCA+ com Juros Semestrais", "15/05/2035", "02/01/2029", "4.100,00"),
    line("Tesouro Prefixado", "01/01/2031", "02/01/2015", "400,00"),  # Before the start.
    line("Tesouro Educa+", "01/12/2040", "02/01/2029", "100,00"),  # Not a type wanted.
])


class FakeResponse:
    def __init__(self, status_code=200, body=None, content=b""):
        self.status_code, self.body, self.content = status_code, body, content

    def json(self):
        if self.body is None:
            raise ValueError("no JSON")
        return self.body


class FakeSession:
    def __init__(self, *responses):
        self.responses, self.requests = list(responses), []

    def get(self, url, **kwargs):
        self.requests.append((url, kwargs.get("params")))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def csv_response(text=CSV):
    return FakeResponse(content=text.encode("latin-1"))


class IpcaTest(unittest.TestCase):
    def test_negative_months_are_real_deflation(self):
        rows = [{"data": "01/08/2029", "valor": "-0.14"}, {"data": "01/09/2029", "valor": "0.44"}]
        self.assertEqual(parse_series(rows, "IPCA", allow_negative=True),
                         {date(2029, 8, 1): Decimal("-0.14"), date(2029, 9, 1): Decimal("0.44")})

    def test_a_negative_cdi_is_still_refused(self):
        with self.assertRaises(MarketDataError):
            parse_series([{"data": "02/01/2029", "valor": "-0.1"}], "CDI")

    def test_fetch_asks_series_433(self):
        session = FakeSession(FakeResponse(body=[{"data": "01/01/2029", "valor": "0.5"}]))
        self.assertEqual(fetch_ipca(date(2029, 1, 1), date(2029, 3, 1), session), {date(2029, 1, 1): Decimal("0.5")})
        self.assertIn("sgs.433", session.requests[0][0])

    def test_failures_name_the_series(self):
        with self.assertRaisesRegex(MarketDataError, "IPCA"):
            fetch_ipca(date(2029, 1, 1), date(2029, 3, 1), FakeSession(FakeResponse(500)))
        with self.assertRaisesRegex(MarketDataError, "IPCA"):
            fetch_ipca(date(2029, 1, 1), date(2029, 3, 1), FakeSession(requests.ConnectionError("secret")))

    def test_refresh_looks_back_far_enough_to_find_a_late_month(self):
        # The month dated 2029-05-01 is published in June. A cache refreshed on 2029-05-31
        # must ask again from before it when refreshed on 2029-06-15.
        with tempfile.TemporaryDirectory() as folder:
            asked = []

            def fetch(start, end):
                asked.append(start)
                return {date(2029, 4, 1): Decimal("0.3")} if len(asked) == 1 else {date(2029, 5, 1): Decimal("0.4")}

            data.load("ipca", date(2029, 1, 1), date(2029, 5, 31), folder, fetch)
            series = data.load("ipca", date(2029, 1, 1), date(2029, 6, 15), folder, fetch)
            self.assertLessEqual(asked[1], date(2029, 5, 1))
            self.assertEqual(sorted(series.values), [date(2029, 4, 1), date(2029, 5, 1)])


class TesouroTest(unittest.TestCase):
    def test_names_map_to_types_and_years(self):
        cases = {
            "Tesouro IPCA+ 2035": ("Tesouro IPCA+", 2035),
            "Tesouro Prefixado 2031": ("Tesouro Prefixado", 2031),
            "Tesouro IPCA+ com juros semestrais 2035": ("Tesouro IPCA+ com Juros Semestrais", 2035),
            "Tesouro  Selic  2029": ("Tesouro Selic", 2029),
            "Tesouro Outro 2035": None, "BANCO X 2035": None, "Tesouro IPCA+": None,
        }
        for name, expected in cases.items():
            with self.subTest(name):
                self.assertEqual(tesouro.bond_of(name), expected)

    def test_parse_keeps_wanted_types_since_the_start(self):
        prices = tesouro.parse_csv(CSV, date(2021, 1, 1))
        self.assertEqual(len(prices), 4)
        self.assertEqual(prices[("Tesouro IPCA+", date(2035, 8, 15))],
                         {date(2029, 1, 2): Decimal("1234.56"), date(2029, 1, 5): Decimal("1300.00")})
        self.assertNotIn(date(2015, 1, 2), prices[("Tesouro Prefixado", date(2031, 1, 1))])

    def test_bad_files_fail_clearly(self):
        for text in ("a;b\n1;2", HEADER + "\nTesouro Selic;xx;02/01/2029;1;1;1;1;10,00",
                     HEADER + "\n" + line("Tesouro Selic", "01/03/2030", "02/01/2029", "0,00"),
                     HEADER + "\n" + line("Tesouro Educa+", "01/03/2030", "02/01/2029", "5,00")):
            with self.subTest(text), self.assertRaises(MarketDataError):
                tesouro.parse_csv(text)

    def book(self):
        return tesouro.BondBook(tesouro.parse_csv(CSV), date(2029, 1, 5))

    def test_price_on_or_before_a_day(self):
        book = self.book()
        self.assertEqual(book.price("Tesouro IPCA+ 2035", date(2029, 1, 3)), Decimal("1234.56"))
        self.assertEqual(book.price("Tesouro IPCA+ 2035", date(2029, 2, 1)), Decimal("1300.00"))
        self.assertIsNone(book.price("Tesouro IPCA+ 2035", date(2029, 1, 1)))  # Before the first price.

    def test_unknown_or_ambiguous_names_have_no_price(self):
        book = self.book()
        self.assertIsNone(book.price("Tesouro IPCA+ 2050", date(2029, 2, 1)))
        self.assertIsNone(book.price("Not a bond", date(2029, 2, 1)))
        extra = tesouro.parse_csv(CSV + "\n" + line("Tesouro IPCA+", "15/05/2035", "02/01/2029", "800,00"))
        self.assertIsNone(tesouro.BondBook(extra, date(2029, 1, 5)).price("Tesouro IPCA+ 2035", date(2029, 2, 1)))

    def test_the_cache_is_used_for_the_rest_of_the_day_and_refreshed_the_next(self):
        with tempfile.TemporaryDirectory() as folder:
            session = FakeSession(csv_response(), csv_response())
            first = tesouro.load_tesouro(cache_dir=folder, today=TODAY, session=session)
            self.assertEqual(first.last_date, date(2029, 1, 5))
            tesouro.load_tesouro(cache_dir=folder, today=TODAY, session=session)
            self.assertEqual(len(session.requests), 1)
            again = tesouro.load_tesouro(cache_dir=folder, today=TODAY + timedelta(days=1), session=session)
            self.assertEqual(len(session.requests), 2)
            self.assertEqual(again.price("Tesouro Prefixado 2031", date(2029, 3, 1)), Decimal("700.10"))

    def test_a_source_that_is_down_falls_back_to_the_cache_with_a_warning(self):
        with tempfile.TemporaryDirectory() as folder:
            tesouro.load_tesouro(cache_dir=folder, today=TODAY, session=FakeSession(csv_response()))
            book = tesouro.load_tesouro(cache_dir=folder, today=TODAY + timedelta(days=1),
                                        session=FakeSession(FakeResponse(503)))
            self.assertEqual(len(book.warnings), 1)
            self.assertIn("HTTP 503", book.warnings[0])
            self.assertEqual(book.price("Tesouro IPCA+ 2035", date(2029, 2, 1)), Decimal("1300.00"))

    def test_no_cache_and_no_source_fails(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(MarketDataError, "no cache"):
            tesouro.load_tesouro(cache_dir=folder, today=TODAY, session=FakeSession(requests.ConnectionError("x")))

    def test_a_broken_cache_is_fetched_again(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "tesouro.json").write_text(json.dumps({"fetched_on": "nonsense"}))
            book = tesouro.load_tesouro(cache_dir=folder, today=TODAY, session=FakeSession(csv_response()))
            self.assertEqual(book.last_date, date(2029, 1, 5))


if __name__ == "__main__":
    unittest.main()

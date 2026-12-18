"""Offline tests of the CDI and Ibovespa sources and their cache, with synthetic answers."""

import os
import sys
import tempfile
import unittest
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import requests

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1] / "scripts")]

import market_data
from market_bcb import fetch_cdi, parse_cdi
from market_types import MarketDataError
from market_yahoo import fetch_ibovespa, parse_ibovespa


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code, self.body = status_code, body

    def json(self):
        if self.body is None:
            raise ValueError("no JSON")
        return self.body


class FakeSession:
    """Returns the queued responses in order, and records the requests."""

    def __init__(self, *responses):
        self.responses, self.requests = list(responses), []

    def get(self, url, **kwargs):
        self.requests.append(kwargs.get("params"))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def cdi_row(day, value="0.05"):
    return {"data": day, "valor": value}


def chart(days_and_closes, granularity="1d"):
    """A chart API answer with one bar per (date, close); 10:00 UTC, like the real one."""
    stamps = [int(datetime(d.year, d.month, d.day, 10, tzinfo=UTC).timestamp()) for d, _ in days_and_closes]
    return {"chart": {"result": [{
        "meta": {"dataGranularity": granularity, "gmtoffset": -10800},
        "timestamp": stamps,
        "indicators": {"quote": [{"close": [close for _, close in days_and_closes]}]},
    }]}}


class CdiTest(unittest.TestCase):
    def test_parses_rows(self):
        rates = parse_cdi([cdi_row("02/01/2029", "0.050788"), cdi_row("03/01/2029")])
        self.assertEqual(rates, {date(2029, 1, 2): Decimal("0.050788"), date(2029, 1, 3): Decimal("0.05")})

    def test_asks_one_year_at_a_time(self):
        session = FakeSession(FakeResponse(body=[cdi_row("30/12/2028")]),
                              FakeResponse(body=[cdi_row("02/01/2029")]))
        rates = fetch_cdi(date(2028, 12, 30), date(2029, 1, 5), session)
        self.assertEqual(set(rates), {date(2028, 12, 30), date(2029, 1, 2)})
        self.assertEqual([(p["dataInicial"], p["dataFinal"]) for p in session.requests],
                         [("30/12/2028", "31/12/2028"), ("01/01/2029", "05/01/2029")])

    def test_unavailable_fails_clearly(self):
        cases = {
            "network": FakeSession(requests.ConnectionError("secret detail")),
            "status": FakeSession(FakeResponse(503)),
            "not json": FakeSession(FakeResponse(body=None)),
            "error object": FakeSession(FakeResponse(body={"error": "x"})),
            "bad row": FakeSession(FakeResponse(body=[{"data": "2029-01-02", "valor": "1"}])),
            "negative": FakeSession(FakeResponse(body=[cdi_row("02/01/2029", "-1")])),
        }
        for name, session in cases.items():
            with self.subTest(name), self.assertRaises(MarketDataError) as caught:
                fetch_cdi(date(2029, 1, 1), date(2029, 1, 5), session)
            self.assertNotIn("secret", str(caught.exception))


class IbovespaTest(unittest.TestCase):
    def test_parses_closes_by_local_date_and_skips_missing(self):
        answer = chart([(date(2029, 1, 2), 100000.5), (date(2029, 1, 3), None), (date(2029, 1, 4), 101000.0)])
        self.assertEqual(parse_ibovespa(answer),
                         {date(2029, 1, 2): Decimal("100000.5"), date(2029, 1, 4): Decimal("101000.0")})

    def test_drops_the_current_day(self):
        answer = chart([(date(2029, 1, 2), 100.0), (date(2029, 1, 3), 100.123456)])
        closes = fetch_ibovespa(date(2029, 1, 1), date(2029, 1, 3), date(2029, 1, 3),
                                FakeSession(FakeResponse(body=answer)))
        self.assertEqual(set(closes), {date(2029, 1, 2)})

    def test_coarse_data_is_refused(self):
        monthly = chart([(date(2029, 1, 2), 100.0)], granularity="1mo")
        with self.assertRaisesRegex(MarketDataError, "instead of daily"):
            parse_ibovespa(monthly)
        sparse = chart([(date(2029, 1, 2), 100.0), (date(2029, 3, 1), 101.0)])
        with self.assertRaisesRegex(MarketDataError, "coarser than daily"):
            fetch_ibovespa(date(2029, 1, 1), date(2029, 3, 2), date(2029, 3, 3),
                           FakeSession(FakeResponse(body=sparse)))

    def test_unavailable_fails_clearly(self):
        for name, response in {"network": requests.Timeout(), "status": FakeResponse(429),
                               "not json": FakeResponse(body=None),
                               "shape": FakeResponse(body={"chart": {"result": None}})}.items():
            with self.subTest(name), self.assertRaises(MarketDataError):
                fetch_ibovespa(date(2029, 1, 1), date(2029, 1, 5), date(2029, 1, 6), FakeSession(response))


class CacheLocationTest(unittest.TestCase):
    def test_follows_xdg_cache_home(self):
        with patch.dict("os.environ", {"XDG_CACHE_HOME": "/synthetic/cache"}):
            self.assertEqual(market_data.default_cache_dir(), Path("/synthetic/cache/luiza-reports"))

    def test_defaults_to_home_cache_and_ignores_relative_paths(self):
        for value in (None, "relative/path", ""):
            environ = {} if value is None else {"XDG_CACHE_HOME": value}
            with self.subTest(value), patch.dict("os.environ", environ), \
                    patch.object(Path, "home", return_value=Path("/synthetic/home")):
                if value is None:
                    os.environ.pop("XDG_CACHE_HOME", None)
                self.assertEqual(market_data.default_cache_dir(),
                                 Path("/synthetic/home/.cache/luiza-reports"))


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.calls = []

    def source(self, *days, fail=False):
        def fetch(start, end):
            self.calls.append((start, end))
            if fail:
                raise MarketDataError("The source is down.")
            return {day: Decimal("0.05") for day in days if start <= day <= end}
        return fetch

    def load(self, start, end, fetch):
        return market_data.load("cdi", start, end, self.directory.name, fetch)

    def test_second_run_fetches_only_the_tail(self):
        days = [date(2029, 1, d) for d in (2, 3, 4, 5, 8, 9)]
        first = self.load(date(2029, 1, 1), date(2029, 1, 5), self.source(*days))
        self.assertEqual(first.last_date, date(2029, 1, 5))
        later = self.load(date(2029, 1, 1), date(2029, 1, 9), self.source(*days))
        self.assertEqual(later.last_date, date(2029, 1, 9))
        self.assertEqual(self.calls, [(date(2029, 1, 1), date(2029, 1, 5)),
                                      (date(2029, 1, 1), date(2029, 1, 9))])  # 7-day overlap reaches the start.

    def test_up_to_date_cache_makes_no_request(self):
        days = [date(2029, 1, 2)]
        self.load(date(2029, 1, 1), date(2029, 1, 5), self.source(*days))
        series = self.load(date(2029, 1, 1), date(2029, 1, 5), self.source(*days, fail=True))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(series.warnings, [])

    def test_earlier_start_refetches_everything(self):
        self.load(date(2029, 1, 10), date(2029, 1, 12), self.source(date(2029, 1, 11)))
        self.load(date(2029, 1, 1), date(2029, 1, 12), self.source(date(2029, 1, 2), date(2029, 1, 11)))
        self.assertEqual(self.calls[1], (date(2029, 1, 1), date(2029, 1, 12)))

    def test_source_down_uses_cache_with_warning(self):
        self.load(date(2029, 1, 1), date(2029, 1, 5), self.source(date(2029, 1, 2)))
        series = self.load(date(2029, 1, 1), date(2029, 1, 9), self.source(fail=True))
        self.assertEqual(series.last_date, date(2029, 1, 2))
        self.assertIn("Using the cache, last refreshed up to 2029-01-05", series.warnings[0])

    def test_source_down_without_cache_fails(self):
        with self.assertRaisesRegex(MarketDataError, "no cache"):
            self.load(date(2029, 1, 1), date(2029, 1, 5), self.source(fail=True))

    def test_broken_cache_is_replaced(self):
        (Path(self.directory.name) / "cdi.json").write_text("{not json")
        series = self.load(date(2029, 1, 1), date(2029, 1, 5), self.source(date(2029, 1, 2)))
        self.assertEqual(series.last_date, date(2029, 1, 2))

    def test_no_data_in_the_period_fails(self):
        with self.assertRaisesRegex(MarketDataError, "no cdi data"):
            self.load(date(2029, 1, 1), date(2029, 1, 5), self.source())


if __name__ == "__main__":
    unittest.main()

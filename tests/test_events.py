"""The corporate events file. Offline, synthetic except for the tracked file's shape."""

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from luiza_reports.ledger.events import EVENTS_PATH, Bonus, EventsError, Exchange, Split, load_events, parse_events

SPLIT = {"ticker": "test3", "ex_date": "2029-01-05", "old": 1, "new": 2, "ledger_adjusted": False, "source": "u"}
BONUS = {"ticker": "test3", "ex_date": "2029-01-05", "percent": "12.5", "source": "u"}
EXCHANGE = {"ticker": "oldx3", "new_ticker": "newx3", "ex_date": "2029-01-05", "ratio": "1.5", "source": "u"}


class ParseTest(unittest.TestCase):
    def test_valid_events(self):
        events = parse_events({"renames": {"OLDX3": "TEST3"}, "splits": [SPLIT], "bonuses": [BONUS]})
        self.assertEqual(events.splits, [Split("TEST3", date(2029, 1, 5), 1, 2, "u", False)])
        self.assertEqual(events.bonuses, [Bonus("TEST3", date(2029, 1, 5), Decimal("12.5"), "u")])
        self.assertEqual(events.renames, {"OLDX3": "TEST3"})

    def test_invalid_bonuses(self):
        for change in ({"percent": 12.5}, {"percent": "abc"}, {"percent": "0"}, {"percent": "-5"}, {"percent": "NaN"},
                       {"percent": "Infinity"}, {"ex_date": "05/01/2029"}, {"source": None}, {"extra": 1}):
            with self.subTest(change), self.assertRaises(EventsError):
                parse_events({"bonuses": [{**BONUS, **change}]})
        with self.assertRaises(EventsError):
            parse_events({"bonuses": [{k: v for k, v in BONUS.items() if k != "source"}]})

    def test_valid_exchange(self):
        events = parse_events({"exchanges": [EXCHANGE]})
        self.assertEqual(events.exchanges, [Exchange("OLDX3", "NEWX3", date(2029, 1, 5), Decimal("1.5"), "u")])
        self.assertEqual(parse_events({}).exchanges, [])

    def test_invalid_exchanges(self):
        for change in ({"ratio": 1.5}, {"ratio": "abc"}, {"ratio": "0"}, {"ratio": "-1"}, {"ratio": "NaN"},
                       {"new_ticker": "OLDX3"}, {"new_ticker": None}, {"ex_date": "05/01/2029"}, {"extra": 1}):
            with self.subTest(change), self.assertRaises(EventsError):
                parse_events({"exchanges": [{**EXCHANGE, **change}]})
        with self.assertRaises(EventsError):
            parse_events({"exchanges": [{k: v for k, v in EXCHANGE.items() if k != "source"}]})
        with self.assertRaises(EventsError):
            parse_events({"exchanges": {}})

    def test_invalid_files(self):
        for data in ([], {"other": 1}, {"splits": {}}, {"bonuses": "x"}, {"renames": {"A": 1}}, {"splits": [SPLIT, None]}):
            with self.subTest(data), self.assertRaises(EventsError):
                parse_events(data)

    def test_errors_never_carry_values(self):
        with self.assertRaises(EventsError) as caught:
            parse_events({"bonuses": [{**BONUS, "ticker": "SECRET3", "percent": "secret-value"}]})
        self.assertNotIn("SECRET3", str(caught.exception))
        self.assertNotIn("secret-value", str(caught.exception))

    def test_missing_and_broken_files(self):
        self.assertEqual(load_events(Path("/nonexistent/events.json")).splits, [])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "events.json")
            path.write_text("{")
            with self.assertRaises(EventsError):
                load_events(path)


class TrackedFileTest(unittest.TestCase):
    def test_every_entry_has_a_public_source_and_a_business_day(self):
        events = load_events(EVENTS_PATH)
        self.assertTrue(events.splits and events.bonuses)
        for entry in (*events.splits, *events.bonuses, *events.exchanges):
            with self.subTest(entry.ticker, day=entry.ex_date):
                self.assertTrue(entry.source.startswith("https://"))
                self.assertLess(entry.ex_date.weekday(), 5)
                self.assertEqual(entry.ticker, entry.ticker.upper())

    def test_no_event_is_listed_twice(self):
        events = load_events(EVENTS_PATH)
        keys = [(e.ticker, e.ex_date) for e in (*events.splits, *events.bonuses)]
        self.assertEqual(len(keys), len(set(keys)))
        given = [e.ticker for e in events.exchanges]
        self.assertEqual(len(given), len(set(given)))  # A ticker is exchanged once, then it's gone.
        for exchange in events.exchanges:
            with self.subTest(exchange.ticker):
                self.assertEqual(exchange.new_ticker, exchange.new_ticker.upper())
                self.assertNotIn(exchange.ticker, events.renames)  # The ledger keeps the old ticker.


if __name__ == "__main__":
    unittest.main()

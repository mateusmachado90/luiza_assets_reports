"""B3 events: parsing, and the check of held tickers against the events file. Synthetic data only."""

import base64
import json
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import requests

import ledger_fixtures as fake
from luiza_reports.cli import check_events
from luiza_reports.ledger.events import Bonus, Events, Split
from luiza_reports.ledger.model import build_ledger
from luiza_reports.ledger.quantities import build_holdings
from luiza_reports.market.b3_events import B3Event, affects, fetch_events, parse_events, url_for
from luiza_reports.market.types import MarketDataError

DAY = date(2029, 1, 2)
LAST = date(2029, 3, 1)  # A Thursday: the ex date is the next day.


def item(label="BONIFICACAO", factor="12,50000000000", last="01/03/2029", isin="BRTESTACNOR0"):
    return {"label": label, "factor": factor, "lastDatePrior": last, "isinCode": isin}


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code, self.body = status_code, body

    def json(self):
        if self.body is None:
            raise ValueError("no JSON")
        return self.body


class FakeSession:
    def __init__(self, response):
        self.response, self.urls = response, []

    def get(self, url, **kwargs):
        self.urls.append(url)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class ParseTest(unittest.TestCase):
    def test_company_and_fund_answers(self):
        events = parse_events([{"stockDividends": [item(), item("DESDOBRAMENTO", "100,0"), item("GRUPAMENTO", "0,2"),
                                                   item("RESG TOTAL RV"), item("CIS RED CAP")]}])
        self.assertEqual([e.kind for e in events], ["bonus", "split", "reverse split"])
        self.assertEqual(events[0], B3Event("bonus", LAST, Decimal("12.5"), "BRTESTACNOR0"))
        self.assertEqual(parse_events({"stockDividends": [item()]})[0].factor, Decimal("12.5"))

    def test_empty_answers(self):
        for payload in ([], {}, None, [{"stockDividends": None}], [{}]):
            self.assertEqual(parse_events(payload), [])

    def test_unreadable_answers_fail_without_values(self):
        for payload in ("text", [{"stockDividends": [item(last="2029-03-01")]}], [{"stockDividends": [item(factor="x")]}]):
            with self.subTest(payload), self.assertRaises(MarketDataError):
                parse_events(payload)

    def test_the_address_carries_the_issuer_in_base64_json(self):
        token = url_for("TEST").rsplit("/", 1)[1]
        self.assertEqual(json.loads(base64.b64decode(token)), {"issuingCompany": "TEST", "language": "pt-br"})
        self.assertIn("fundsProxy", url_for("TEST", fund=True))

    def test_fetch_errors(self):
        with self.assertRaisesRegex(MarketDataError, "HTTP 503"):
            fetch_events("TEST", session=FakeSession(FakeResponse(503)))
        with self.assertRaisesRegex(MarketDataError, "ConnectionError"):
            fetch_events("TEST", session=FakeSession(requests.ConnectionError("secret")))
        with self.assertRaisesRegex(MarketDataError, "not JSON"):
            fetch_events("TEST", session=FakeSession(FakeResponse()))
        self.assertEqual(fetch_events("TEST", session=FakeSession(FakeResponse(body=[]))), [])

    def test_share_class_from_the_isin(self):
        self.assertTrue(affects("BRTESTACNOR0", "TEST3"))
        self.assertFalse(affects("BRTESTACNOR0", "TEST4"))
        self.assertTrue(affects("BRTESTACNPR7", "TEST4"))
        self.assertFalse(affects("BRTESTACNPR7", "TEST3"))
        self.assertTrue(affects("BRTESTCTF015", "TEST11"))


def held(rows, events=None):
    ledger = build_ledger(rows)
    events = events or Events()
    holdings = build_holdings(ledger.transactions, events)
    tickers = {t.ticker: t.category for t in ledger.transactions}
    first = {}
    for t in ledger.transactions:
        first.setdefault(t.ticker, t.day)
    return tickers, first, holdings, events


class FindMissingTest(unittest.TestCase):
    def find(self, rows, found, events=None):
        tickers, first, holdings, events = held(rows, events)
        return check_events.find_missing(tickers, first, holdings, {"TEST": found}, events)

    def test_a_new_event_of_a_held_ticker(self):
        bonus = B3Event("bonus", LAST, Decimal(10), "BRTESTACNOR0")
        [(ticker, event, units)] = self.find([fake.row("TEST3", 10, 10, 100, day=DAY)], [bonus])
        self.assertEqual((ticker, event, units), ("TEST3", bonus, 10))

    def test_known_events_are_not_reported(self):
        bonus = B3Event("bonus", LAST, Decimal(10), "BRTESTACNOR0")
        for ex in (date(2029, 3, 2), date(2029, 3, 5)):  # The next trading day, or after a holiday.
            events = Events(bonuses=[Bonus("TEST3", ex, Decimal(10))])
            self.assertEqual(self.find([fake.row("TEST3", 10, 10, 100, day=DAY)], [bonus], events), [])
        events = Events(splits=[Split("TEST3", date(2029, 3, 2), 1, 2, "", False)])
        self.assertEqual(self.find([fake.row("TEST3", 10, 10, 100, day=DAY)], [bonus], events), [])

    def test_an_event_of_another_date_is_not_a_match(self):
        bonus = B3Event("bonus", LAST, Decimal(10), "BRTESTACNOR0")
        events = Events(bonuses=[Bonus("TEST3", date(2029, 6, 4), Decimal(10))])
        self.assertEqual(len(self.find([fake.row("TEST3", 10, 10, 100, day=DAY)], [bonus], events)), 1)

    def test_events_before_the_first_trade_or_without_units_are_ignored(self):
        old = B3Event("bonus", date(2028, 12, 1), Decimal(10), "BRTESTACNOR0")
        sale = fake.row("TEST3", -10, 10, -100, operation="Venda", day=date(2029, 2, 1))
        rows = [fake.row("TEST3", 10, 10, 100, day=DAY), sale]
        before_sale = B3Event("bonus", date(2029, 1, 30), Decimal(10), "BRTESTACNOR0")
        sold = B3Event("bonus", LAST, Decimal(10), "BRTESTACNOR0")
        found = self.find(rows, [old, sold, before_sale])
        self.assertEqual([event for _, event, _ in found], [before_sale])

    def test_another_share_class_is_ignored(self):
        preferred = B3Event("bonus", LAST, Decimal(10), "BRTESTACNPR7")
        self.assertEqual(self.find([fake.row("TEST3", 10, 10, 100, day=DAY)], [preferred]), [])

    def test_suggestions_are_valid_entries(self):
        for kind, factor in (("bonus", Decimal("12.5")), ("split", Decimal(100)), ("reverse split", Decimal("0.2"))):
            text = check_events.suggestion("TEST3", B3Event(kind, LAST, factor, ""))
            entry = json.loads(text[text.index("{"):text.rindex("}") + 1])
            self.assertEqual(entry["ex_date"], "2029-03-02")
        text = check_events.suggestion("TEST3", B3Event("reverse split", LAST, Decimal("0.2"), ""))
        self.assertIn('"old": 5, "new": 1', text)


class CommandTest(unittest.TestCase):
    def run_command(self, answers):
        rows = [fake.row("SECRET3", 10, 10, 100, day=DAY), fake.row("ETFX11", 1, 10, 10, category="RV-ETF", day=DAY)]
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder, "events-check.md")
            patches = (
                patch.dict("os.environ", {"LUIZA_SHEET_URL": "synthetic"}),
                patch.object(check_events, "read_sheet", return_value=rows),
                patch.object(check_events, "fetch_events", side_effect=answers),
                patch.object(check_events, "report_destination", return_value=report.resolve()),
                patch("builtins.print"),
            )
            with patches[0], patches[1], patches[2], patches[3], patches[4] as printed:
                status = check_events.run(type("Args", (), {"report": None})())
            output = "\n".join(str(call.args[0]) for call in printed.call_args_list if call.args)
            return status, output, report.read_text()

    def test_missing_event_is_reported_privately(self):
        status, output, report = self.run_command([[B3Event("bonus", LAST, Decimal(10), "BRSECRACNOR0")]])
        self.assertEqual(status, check_events.MISSING)
        self.assertNotIn("SECRET3", output)
        self.assertIn("Events missing:        1", output)
        self.assertIn("SECRET3", report)

    def test_nothing_to_report(self):
        self.assertEqual(self.run_command([[]])[0], check_events.OK)

    def test_an_issuer_that_cannot_be_read_makes_the_check_incomplete(self):
        status, output, report = self.run_command([MarketDataError("B3 returned HTTP 503 for an issuer's events.")])
        self.assertEqual(status, check_events.INCOMPLETE)
        self.assertIn("0 of 1", output)
        self.assertIn("SECR", report)


if __name__ == "__main__":
    unittest.main()

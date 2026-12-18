"""Offline tests of the field checks and the private settings, with synthetic data only."""

import json
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from ledger_fixtures import cdb, cdb_row, note, row, trade
from luiza_reports.notes.config import Config, Split, apply_acknowledgements, assign_ids, load_config
from luiza_reports.notes.files import NotesError
from luiza_reports.notes.findings import DIFFERS, build_findings
from luiza_reports.notes.ledger import read_ledger
from luiza_reports.notes.matching import match_all
from luiza_reports.notes.types import SELL, TREASURY


def findings(notes, rows, renames=None):
    ledger = read_ledger(rows)
    return build_findings(ledger, match_all(notes, ledger.rows, renames), renames, notes)


def differences(notes, rows):
    return [(found.rows, found.columns) for found in findings(notes, rows) if found.category == DIFFERS]


class NoteTotalsTest(unittest.TestCase):
    def test_fees_can_be_split_between_the_rows_in_any_way(self):
        notes = [note(trade(), trade("FAKE11"), settlement="0.02")]
        rows = [row(settlement="0.02", total="20.02"), row("FAKE11")]
        self.assertEqual(differences(notes, rows), [])

    def test_fee_that_the_note_does_not_have(self):
        found = differences([note(trade())], [row(settlement="0.01", total="20.01")])
        self.assertEqual(found, [((2,), ("Taxa liquidação", "Preço total"))])

    def test_fee_in_the_wrong_column(self):
        found = differences([note(trade(), settlement="0.01")], [row(exchange="0.01", total="20.01")])
        self.assertEqual(found, [((2,), ("Taxa liquidação", "Taxa emolumentos"))])

    def test_notes_of_the_same_day_are_checked_separately(self):
        notes = [
            note(trade(), settlement="0.01", identity="1"),
            note(trade("FAKE11"), exchange="0.01", identity="2"),
        ]
        rows = [row(settlement="0.01", total="20.01"), row("FAKE11")]
        self.assertEqual(differences(notes, rows), [((3,), ("Taxa emolumentos", "Preço total"))])

    def test_notes_that_share_a_row_are_checked_together(self):
        notes = [
            note(trade(quantity=1, gross=10), settlement="0.01", identity="1"),
            note(trade(quantity=1, gross=10), settlement="0.01", identity="2"),
        ]
        self.assertEqual(differences(notes, [row(settlement="0.02", total="20.02")]), [])

    def test_a_note_with_a_missing_trade_is_not_blamed_for_fees(self):
        notes = [note(trade(), trade("FAKE11"), settlement="0.02")]
        self.assertEqual(differences(notes, [row()]), [])

    def test_total_that_does_not_follow_the_columns(self):
        self.assertEqual(differences([note(trade())], [row(total=25)]), [((2,), ("Preço total",))])


class FieldsTest(unittest.TestCase):
    def test_day_trade(self):
        self.assertEqual(
            differences([note(trade(day_trade=True))], [row()]), [((2,), ("Operação",))]
        )

    def test_irrf(self):
        sale = cdb(side=SELL, net=49, tax=Decimal(1))
        right = cdb_row(operation="Venda", quantity=-50, total=-49, tax=1)
        self.assertEqual(differences([note(sale)], [right]), [])
        self.assertEqual(differences([note(sale)], [right | {"IRRF": None}]), [((2,), ("IRRF",))])

    def test_irrf_on_a_purchase(self):
        self.assertEqual(differences([note(trade())], [row(tax="0.001")]), [((2,), ("IRRF",))])

    def test_fee_on_a_row_that_has_none(self):
        found = differences([note(cdb())], [cdb_row(settlement="0.01")])
        self.assertEqual(found, [((2,), ("Taxa liquidação",))])

    def test_treasury_unit_price(self):
        bond = trade("Tesouro Teste 2040", "0.02", "20.01", kind=TREASURY, price=Decimal("1000.5"))
        wrong = row("Tesouro Teste 2040", "0.02", "1000.1", "20.01", category="RF-NTN-B")
        self.assertEqual(differences([note(bond)], [wrong]), [((2,), ("Preço por cota",))])

    def test_cdb_unit_price(self):
        self.assertEqual(differences([note(cdb())], [cdb_row(price=2)]), [((2,), ("Preço por cota",))])

    def test_cdb_maturity(self):
        wrong = cdb_row(ticker="BANCO FICTICIO Venc. 03/01/2031 111% CDI")
        self.assertEqual(differences([note(cdb())], [wrong]), [((2,), ("Ticker",))])

    def test_cdb_issuer_when_the_code_matches(self):
        wrong = cdb_row(ticker="OUTRO EMISSOR", description="CDB1TESTE00")
        self.assertEqual(differences([note(cdb())], [wrong]), [((2,), ("Ticker",))])

    def test_cdb_rate(self):
        found = differences([note(cdb(rates=(Decimal(119),)))], [cdb_row()])
        self.assertEqual(found, [((2,), ("Ticker",))])


class ConfigTest(unittest.TestCase):
    def load(self, text="{}", events="{}"):
        """Load a private config and a corporate events file with these contents."""
        with tempfile.TemporaryDirectory() as folder:
            path, events_path = Path(folder, "notes.json"), Path(folder, "events.json")
            path.write_text(text)
            events_path.write_text(events)
            return load_config(path, events_path)

    def test_no_files_are_fine(self):
        missing = Path("/nonexistent/notes.json")
        self.assertEqual(load_config(missing, missing), Config())

    def test_valid_files(self):
        private = {"exclude": ["a/*"], "acknowledged": ["abc"]}
        events = {"renames": {"OLDX3": "TEST3"}}
        self.assertEqual(self.load(json.dumps(private), json.dumps(events)), Config(**private, **events))

    def test_each_setting_lives_in_its_own_file(self):
        with self.assertRaisesRegex(NotesError, "move renames to config/corporate_events.json"):
            self.load('{"renames": {}}')
        for events in ('{"exclude": []}', '{"acknowledged": []}'):
            with self.subTest(events=events), self.assertRaises(NotesError):
                self.load(events=events)

    def test_the_tracked_corporate_events_are_valid(self):
        config = load_config(Path("/nonexistent/notes.json"))  # The real file in config/.
        self.assertTrue(all(split.source.startswith("https://") for split in config.splits))

    def test_splits(self):
        entry = {"ticker": "test3", "ex_date": "2029-01-05", "old": 1, "new": 10, "ledger_adjusted": True, "source": "url"}
        config = self.load(events=json.dumps({"splits": [entry]}))
        self.assertEqual(config.splits, [Split("TEST3", date(2029, 1, 5), 1, 10, "url", True)])
        self.assertEqual(config.split_factor("TEST3", date(2029, 1, 4)), 10)
        self.assertEqual(config.split_factor("TEST3", date(2029, 1, 5)), 1)
        loose = self.load(events=json.dumps({"splits": [{**entry, "ledger_adjusted": False}]}))
        self.assertEqual(loose.split_factor("TEST3", date(2029, 1, 4)), 1)  # The ledger kept the trade-day units.
        for change in ({"ledger_adjusted": "yes"}, {"old": 0}, {"new": 1}, {"new": "10"}, {"new": 2.5},
                       {"ex_date": "05/01/2029"}, {"ex_date": None}, {"extra": 1}):  # fmt: skip
            with self.subTest(change=change), self.assertRaises(NotesError):
                self.load(events=json.dumps({"splits": [{**entry, **change}]}))
        for key in ("ticker", "ledger_adjusted"):
            missing = {k: v for k, v in entry.items() if k != key}
            with self.subTest(missing=key), self.assertRaises(NotesError):
                self.load(events=json.dumps({"splits": [missing]}))
        for splits in ({"TEST3": entry}, ["TEST3"]):
            with self.subTest(splits=splits), self.assertRaises(NotesError):
                self.load(events=json.dumps({"splits": splits}))

    def test_invalid_files(self):
        for text in ("{", "[]", '{"exclud": []}', '{"exclude": "a.pdf"}'):
            with self.subTest(text=text), self.assertRaises(NotesError):
                self.load(text)
        for events in ("{", "[]", '{"renames": {"A": 1}}', '{"renames": []}'):
            with self.subTest(events=events), self.assertRaises(NotesError):
                self.load(events=events)

    def test_exclusion_of_names_with_brackets(self):
        config = Config(exclude=["2029/note[01].pdf", "other/*"])
        self.assertTrue(config.is_excluded("2029/note[01].pdf"))
        self.assertTrue(config.is_excluded("other/x.pdf"))
        self.assertFalse(config.is_excluded("2029/note[02].pdf"))

    def test_renames(self):
        renamed = [note(trade("OLDX3"))]
        self.assertEqual(findings(renamed, [row()], {"OLDX3": "TEST3"}), [])


class AcknowledgementTest(unittest.TestCase):
    def ids(self, rows):
        found = findings([], rows)
        assign_ids(found)
        return found

    def test_id_survives_moved_rows_but_not_changed_values(self):
        [before] = self.ids([row()])
        [moved] = self.ids([dict.fromkeys(row()), row()])
        [changed] = self.ids([row(quantity=3, total=30)])
        self.assertEqual(before.id, moved.id)
        self.assertNotEqual(before.id, changed.id)

    def test_identical_findings_need_their_own_acknowledgement(self):
        first, second = found = self.ids([row(), row()])
        self.assertEqual(apply_acknowledgements(found, [first.id, "old"]), 1)
        self.assertEqual((first.acknowledged, second.acknowledged), (True, False))


if __name__ == "__main__":
    unittest.main()

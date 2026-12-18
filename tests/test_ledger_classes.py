"""Asset classes (issue #47). Synthetic data only."""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

import ledger_fixtures as fake
from luiza_reports.ledger.categories import CDI_FUND, RDB
from luiza_reports.ledger.classes import ClassesError, derived_class, known_classes, load_classes
from luiza_reports.ledger.model import DERIVED, INHERITED, SHEET, build_ledger, positions
from luiza_reports.ledger.validation import validate

TODAY = date(2029, 6, 1)
DAY2 = date(2029, 1, 3)


def found(rows):
    return [(f.code, f.row) for f in validate(rows, TODAY).findings]


def sources(rows):
    return [(t.classe, t.class_source) for t in build_ledger(rows).transactions]


class TaxonomyTest(unittest.TestCase):
    def test_the_tracked_file_is_valid(self):
        classes = known_classes()
        self.assertIn("Ouro", classes)
        self.assertEqual(classes["Ouro"], {"currency": "USD", "hedges_inflation": True})

    def test_every_derived_class_is_in_the_taxonomy(self):
        derived = {derived_class(c, t) for c, t in (
            (RDB, "Caixinha Teste"), (CDI_FUND, "Fundo Teste"), ("RF-NTN-B", "X"), ("RF-LTN", "X"),
            ("RF-CDB", "Banco 125% CDI"), ("RF-CDB", "Banco IPCA + 8,5%"), ("RF-CDB", "Banco 14,3%"))}
        self.assertLessEqual(derived, set(known_classes()))

    def test_bad_files_fail_clearly(self):
        cases = ["{", "[]", '{"classes": {}}', '{"classes": {"A": {"currency": "BRL"}}}',
                 '{"classes": {"A": {"currency": "BRL", "hedges_inflation": "yes"}}}',
                 '{"classes": {"A": {"currency": "BRL", "hedges_inflation": true, "extra": 1}}}']
        for text in cases:
            with self.subTest(text), tempfile.TemporaryDirectory() as folder:
                path = Path(folder, "classes.json")
                path.write_text(text)
                with self.assertRaises(ClassesError):
                    load_classes(path)
        with self.assertRaises(ClassesError):
            load_classes(Path("/synthetic/missing.json"))

    def test_a_valid_file_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "classes.json")
            path.write_text(json.dumps({"classes": {"A": {"currency": "BRL", "hedges_inflation": False}}}))
            self.assertEqual(list(load_classes(path)), ["A"])


class DerivationTest(unittest.TestCase):
    def test_cdb_indexer_comes_from_the_text(self):
        cases = {
            "BANCO FICTICIO Venc. 02/01/2031 125% CDI": "Pós-fixado",
            "BANCO FICTICIO Venc. 02/01/2031 CDI + 2,05% a.a.": "Pós-fixado",
            "BANCO FICTICIO Venc. 02/01/2031 IPCA + 8,5%": "Inflação",
            "BANCO FICTICIO Venc. 02/01/2031 14,3%": "Prefixado",
            "BANCO FICTICIO Venc. 02/01/2031 15,88% a.a.": "Prefixado",
            "BANCO FICTICIO Venc. 02/01/2031": None,
        }
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(derived_class("RF-CDB", text), expected)

    def test_other_categories(self):
        self.assertEqual(derived_class("RF-NTN-B", "Tesouro Teste 2040"), "Inflação")
        self.assertEqual(derived_class("RF-LTN", "Tesouro Teste 2030"), "Prefixado")
        self.assertEqual(derived_class(RDB, "Caixinha Teste"), "Pós-fixado")
        self.assertEqual(derived_class(CDI_FUND, "Fundo Teste"), "Pós-fixado")
        self.assertIsNone(derived_class("RV-ETF", "TEST11"))


class ResolutionTest(unittest.TestCase):
    def test_blank_class_takes_the_tickers_explicit_one_without_a_warning(self):
        rows = [fake.row("GOLD1", classe="Ouro"), fake.row("GOLD1", 1, 10, 10, classe=None, day=DAY2)]
        self.assertEqual(sources(rows), [("Ouro", SHEET), ("Ouro", INHERITED)])
        self.assertEqual(found(rows), [])

    def test_inheritance_looks_at_later_rows_too(self):
        rows = [fake.row("GOLD1", classe=None), fake.row("GOLD1", 1, 10, 10, classe="Ouro", day=DAY2)]
        self.assertEqual(sources(rows)[0], ("Ouro", INHERITED))

    def test_fixed_income_and_cash_are_derived_and_an_explicit_value_wins(self):
        rows = [fake.cdb_row(classe=None), fake.cdb_row(classe="Prefixado", ticker="OTHER Venc. 02/01/2031 111% CDI"),
                fake.row("Caixinha Teste", None, None, 200, category=RDB, classe=None)]
        self.assertEqual(sources(rows), [("Pós-fixado", DERIVED), ("Prefixado", SHEET), ("Pós-fixado", DERIVED)])
        self.assertEqual(found(rows), [])

    def test_missing_class_is_one_warning_per_ticker_and_the_rows_stay(self):
        rows = [fake.row("NEW3", classe=None), fake.row("OTHER3", classe=None),
                fake.row("NEW3", 1, 10, 10, classe=None, day=DAY2)]
        ledger = validate(rows, TODAY)
        self.assertEqual([(f.code, f.row) for f in ledger.findings], [("class-missing", 2), ("class-missing", 3)])
        self.assertEqual(len(ledger.transactions), 3)
        self.assertTrue(all(f.severity == "warning" for f in ledger.findings))

    def test_unknown_class_is_reported_on_the_row_that_has_it(self):
        rows = [fake.row("NEW3", classe="Nota de lembrete"), fake.row("NEW3", 1, 10, 10, classe=None, day=DAY2)]
        self.assertEqual(found(rows), [("unknown-class", 2)])
        self.assertEqual(build_ledger(rows).transactions[0].classe, "Nota de lembrete")  # Never corrected.

    def test_two_classes_for_one_ticker(self):
        rows = [fake.row("MIX11", classe="Ouro"), fake.row("MIX11", 1, 10, 10, classe="Dólar", day=DAY2),
                fake.row("MIX11", 1, 10, 10, classe=None, day=date(2029, 1, 4))]
        self.assertEqual(found(rows), [("mixed-class", 2)])
        self.assertIsNone(build_ledger(rows).transactions[2].classe)  # Ambiguous: not guessed.

    def test_position_carries_the_class(self):
        rows = [fake.row("GOLD1", classe="Ouro"), fake.row("GOLD1", 1, 10, 10, classe=None, day=DAY2)]
        self.assertEqual(positions(build_ledger(rows).transactions)["GOLD1"].classe, "Ouro")

    def test_the_summary_has_no_ticker_or_class(self):
        from luiza_reports.ledger.validation import summary

        text = summary(validate([fake.row("SECRET3", classe="Nota secreta")], TODAY))
        self.assertIn("class is not in config/asset_classes.json", text)
        self.assertNotIn("SECRET3", text)
        self.assertNotIn("Nota secreta", text)


if __name__ == "__main__":
    unittest.main()

"""Offline tests of the ledger model and validation, with synthetic rows."""

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import ledger_fixtures as fake
from luiza_reports.cli import check_ledger as check_ledger
from luiza_reports.ledger.categories import CATEGORIES, DI_FUND, RDB
from luiza_reports.ledger.model import ERROR, WARNING, build_ledger, positions
from luiza_reports.ledger.validation import CODES, details, summary, validate

TODAY = date(2029, 6, 1)
SATURDAY = date(2029, 1, 6)


def sale(ticker="TEST3", quantity=2, price=10, total=20, **other):
    """A sale row: the operation, and negative quantity and total, as in the sheet."""
    other.setdefault("operation", "Venda")
    return fake.row(ticker, -quantity, price, -total, **other)


def codes(rows, today=TODAY):
    return [(found.code, found.row) for found in validate(rows, today).findings]


class ModelTest(unittest.TestCase):
    def test_every_category_is_accepted_without_findings(self):
        rows = [fake.row(f"T{n}", category=category) for n, category in enumerate(sorted(CATEGORIES))]
        ledger = validate(rows, TODAY)
        self.assertEqual(ledger.findings, [])
        self.assertEqual(len(ledger.transactions), len(CATEGORIES))

    def test_cash_fund_rows_need_only_totals(self):
        rows = [fake.row("CAIXINHA", None, None, 200, category=RDB)]
        self.assertEqual(codes(rows), [])

    def test_both_reserve_categories_need_only_totals(self):
        for category in (RDB, DI_FUND):
            with self.subTest(category):
                self.assertEqual(codes([fake.row("RESERVA", None, None, 200, category=category)]), [])

    def test_the_retired_cash_category_is_an_error(self):
        self.assertEqual(codes([fake.row("CAIXINHA", None, None, 200, category="CX-Fundo-CDI")]),
                         [("unknown-category", 2)])

    def test_blank_fees_and_irrf_mean_zero(self):
        transaction = build_ledger([fake.row()]).transactions[0]
        self.assertEqual((transaction.settlement, transaction.exchange, transaction.tax), (0, 0, 0))

    def test_every_operation_is_read(self):
        rows = [fake.row(operation="Compra"), fake.row(operation="Compra DayTrade"),
                sale(), sale(operation="Venda DayTrade")]
        ledger = build_ledger(rows)
        self.assertEqual([(t.side, t.day_trade) for t in ledger.transactions],
                         [(1, False), (1, True), (-1, False), (-1, True)])
        self.assertEqual(ledger.findings, [])

    def test_net_position_and_invested(self):
        rows = [fake.row("AAAA3", 10, 10, 100), sale("AAAA3", 4, 11, 44),
                fake.row("BBBB3", 1, 5, 5, day=date(2029, 2, 1))]
        held = positions(build_ledger(rows).transactions)
        self.assertEqual((held["AAAA3"].quantity, held["AAAA3"].invested), (6, 56))
        self.assertEqual(positions(build_ledger(rows).transactions, date(2029, 1, 31)).keys(), {"AAAA3"})


class ErrorsTest(unittest.TestCase):
    def test_unusable_rows_are_left_out_and_reported(self):
        cases = {
            "blank-field": fake.row(day=None),
            "unknown-operation": fake.row(operation="Aluguel"),
            "unknown-category": fake.row(category="RV-Outra"),
            "blank-quantity": fake.row(quantity=None),
            "sign": fake.row(quantity=-2, total=-20),  # A purchase with negative signs.
        }
        for code, row in cases.items():
            with self.subTest(code):
                ledger = validate([row], TODAY)
                self.assertEqual(ledger.transactions, [])
                self.assertEqual([found.code for found in ledger.errors], [code] * len(ledger.errors))
                self.assertIn(code, [found.code for found in ledger.errors])

    def test_sale_with_positive_quantity_or_total_fails(self):
        for row in (fake.row(operation="Venda", quantity=2, total=-20),
                    fake.row(operation="Venda", quantity=-2, total=20)):
            self.assertEqual([found.code for found in validate([row], TODAY).errors], ["sign"])

    def test_blank_ticker_and_total(self):
        found = validate([fake.row(ticker=None, total=None)], TODAY).errors
        self.assertEqual({(f.code, f.column) for f in found},
                         {("blank-field", "Ticker"), ("blank-field", "Preço total")})


class WarningsTest(unittest.TestCase):
    def test_blank_category_is_inherited_with_a_warning(self):
        rows = [fake.row("FUND11", category="RV-FII"), fake.row("FUND11", 3, 10, 30, category=None)]
        ledger = validate(rows, TODAY)
        self.assertEqual([(f.code, f.row, f.severity) for f in ledger.findings],
                         [("category-inherited", 3, WARNING)])
        self.assertEqual(ledger.transactions[1].category, "RV-FII")

    def test_blank_category_of_unknown_or_ambiguous_ticker_fails(self):
        self.assertEqual(codes([fake.row(category=None)]), [("unknown-category", 2)])
        rows = [fake.row("MIX11", category="RV-FII"), fake.row("MIX11", category="RV-ETF"),
                fake.row("MIX11", category=None)]
        self.assertIn(("unknown-category", 4), codes(rows))

    def test_ticker_with_two_categories(self):
        rows = [fake.row("MIX11", category="RV-FII"), fake.row("MIX11", 3, 10, 30, category="RV-ETF")]
        self.assertEqual(codes(rows), [("mixed-category", 2)])

    def test_out_of_order_rows_are_sorted_and_reported(self):
        rows = [fake.row("LATE3", day=date(2029, 1, 10)), fake.row("EARLY3", day=date(2029, 1, 9))]
        ledger = validate(rows, TODAY)
        self.assertEqual([t.ticker for t in ledger.transactions], ["EARLY3", "LATE3"])
        self.assertEqual([(f.code, f.row) for f in ledger.findings], [("out-of-order", 3)])

    def test_same_day_rows_keep_the_sheets_order(self):
        rows = [fake.row("BBBB3"), fake.row("AAAA3")]
        self.assertEqual([t.ticker for t in build_ledger(rows).transactions], ["BBBB3", "AAAA3"])

    def test_weekend(self):
        self.assertEqual(codes([fake.row(day=SATURDAY)]), [("non-business-day", 2)])

    def test_duplicates(self):
        self.assertEqual(codes([fake.row(), fake.row(), fake.row(quantity=3, total=30)]),
                         [("possible-duplicate", 3)])

    def test_total_checks_never_change_the_total(self):
        rows = [
            fake.row(),  # Consistent.
            fake.row("FEE3", 2, 10, 20.7, settlement=0.5, exchange=0.2),  # Fees included.
            sale("SOLD3", 2, 10, 19, tax=1),  # Sale net of IRRF, consistent.
            sale("IRRF3", 2, 10, 20, tax=1),  # Sale that leaves out the IRRF.
            fake.row("OFF3", 2, 10, 25),  # Unexplained difference.
        ]
        ledger = validate(rows, TODAY)
        self.assertEqual([(f.code, f.row) for f in ledger.findings if f.code.startswith("total")],
                         [("total-omits-irrf", 5), ("total-differs", 6)])
        self.assertEqual([t.total for t in ledger.transactions],
                         [20, Decimal("20.7"), -19, -20, 25])

    def test_fee_of_a_few_cents_is_not_an_error(self):
        self.assertEqual(codes([fake.row("FII11", 2, 10, 20.04, settlement=0.04)]), [])

    def test_sub_cent_total(self):
        self.assertEqual(codes([fake.row("SUB3", 3, 1.001, 3.003)]), [("sub-cent", 2)])

    def test_negative_position_is_reported_once_per_ticker(self):
        rows = [fake.row("OVER3", 1, 10, 10), sale("OVER3", 3, 10, 30), sale("OVER3", 1, 10, 10)]
        self.assertEqual(codes(rows), [("negative-position", 3)])

    def test_past_maturity(self):
        cdb = "BANCO FICTICIO Venc. 02/01/2029 111% CDI"
        open_position = [fake.cdb_row(ticker=cdb)]
        self.assertEqual(codes(open_position, date(2029, 1, 2)), [])  # Matures today: not past.
        self.assertEqual(codes(open_position, date(2029, 1, 3)), [("past-maturity", 2)])
        redeemed = open_position + [fake.cdb_row(ticker=cdb, quantity=-50, total=-50, operation="Venda")]
        self.assertEqual(codes(redeemed, date(2029, 6, 1)), [])

    def test_only_fixed_income_can_mention_fgc(self):
        for category in sorted(CATEGORIES):
            expected = [("fgc-equity", 2)] if category.startswith("RV") else []
            for description in ("RESGATE VIA FGC", "pago pelo fgc."):
                with self.subTest(category=category, description=description):
                    self.assertEqual(codes([fake.row(category=category, description=description)]), expected)
        for description in (None, "Compra", "FGCX11"):  # Only the exact word.
            with self.subTest(description=description):
                self.assertEqual(codes([fake.row(description=description)]), [])

    def test_fgc_warning_keeps_the_description_private(self):
        ledger = validate([fake.row("SECRET3", description="FGC privado")], TODAY)
        self.assertEqual((len(ledger.errors), len(ledger.warnings), len(ledger.transactions)), (0, 1, 1))
        self.assertNotIn("SECRET3", summary(ledger))
        self.assertNotIn("privado", summary(ledger))
        self.assertIn("FGC privado", details(ledger))

    def test_every_code_is_described(self):
        raised = {code for code, _ in codes([fake.row(category=None)])}
        self.assertLessEqual(raised, set(CODES))


class ReportTest(unittest.TestCase):
    ROWS = [fake.row("SECRET3", category=None), fake.row("OTHER3", 2, 10, 25)]

    def test_terminal_summary_has_no_names_or_values(self):
        text = summary(validate(self.ROWS, TODAY))
        self.assertIn("1 x", text)
        self.assertIn("Rows: 2", text)
        for private in ("SECRET3", "OTHER3", "25"):
            self.assertNotIn(private, text)

    def test_details_have_names_and_values(self):
        text = details(validate(self.ROWS, TODAY))
        self.assertIn("OTHER3", text)
        self.assertIn("expected 20", text)

    def test_severities_are_errors_or_warnings(self):
        for found in validate(self.ROWS, TODAY).findings:
            self.assertIn(found.severity, (ERROR, WARNING))


class CommandTest(unittest.TestCase):
    def run_command(self, rows, *extra):
        with tempfile.TemporaryDirectory() as folder, \
                patch.dict("os.environ", {"LUIZA_SHEET_URL": "synthetic"}), \
                patch.object(check_ledger, "read_sheet", return_value=rows), \
                patch("builtins.print"):
            report = Path(folder, "report.md")
            with patch("luiza_reports.notes.report.PRIVATE_FOLDERS", (Path(folder).resolve(),)):
                status = check_ledger.main(["--report", str(report), *extra])
            return status, report.read_text() if report.exists() else None

    def test_exit_status(self):
        self.assertEqual(self.run_command([fake.row()])[0], check_ledger.OK)
        self.assertEqual(self.run_command([fake.row(day=SATURDAY)])[0], check_ledger.WARNINGS)
        self.assertEqual(self.run_command([fake.row(operation="Aluguel")])[0], check_ledger.ERRORS)

    def test_writes_the_private_report(self):
        _, text = self.run_command([fake.row("SECRET3", 2, 10, 25)])
        self.assertIn("SECRET3", text)


if __name__ == "__main__":
    unittest.main()

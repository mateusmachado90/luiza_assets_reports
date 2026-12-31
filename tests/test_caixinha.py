"""The Caixinha statement: reading it, comparing the ledger, and valuing with it. All synthetic."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import notes_fixtures as fake
from ledger_fixtures import row
from luiza_reports.cli import check_fixed_income, check_notes, report
from luiza_reports.ledger.categories import RDB
from luiza_reports.ledger.events import Events
from luiza_reports.ledger.model import build_ledger
from luiza_reports.notes.caixinha import (
    STATEMENT_NAME,
    Balance,
    coverage_text,
    may_be_statement,
    merge_statements,
    parse_statement,
)
from luiza_reports.notes.caixinha_check import check_caixinha
from luiza_reports.notes.files import NoteFile
from luiza_reports.notes.findings import CAIXINHA_DIFFERS, CAIXINHA_MISSING, CAIXINHA_NO_MOVEMENT
from luiza_reports.notes.ledger import CaixinhaRow, read_ledger
from luiza_reports.notes.parsers import scan_files
from luiza_reports.notes.text import ParseError
from luiza_reports.sources.notes import load_balances
from luiza_reports.valuation.accrual import Accrual
from luiza_reports.valuation.backtest import caixinha_checks
from luiza_reports.valuation.caixinha import interest_lines, monthly_interest
from luiza_reports.valuation.fixed_income import value_fixed_income

D = Decimal
TICKER = "Caixinha Teste 100% CDI"
NAME = "Extra_Data/nubank-caixinha-extrato-2029.pdf"


def jan(day):
    return date(2029, 1, day)


def statement(*rows, **other):
    return parse_statement([fake.caixinha_statement(*rows, **other)], NAME)


def balances(*rows, **other):
    return merge_statements([statement(*rows, **other)])


def caixinha(day, total):
    return row(TICKER, None, None, total, category=RDB, classe=None, day=day,
               operation="Compra" if D(str(total)) > 0 else "Venda")  # fmt: skip


def ledger_rows(*pairs):
    return [CaixinhaRow(number, day, D(total)) for number, (day, total) in enumerate(pairs, start=2)]


class ReadingTest(unittest.TestCase):
    def test_a_statement_with_us_style_numbers(self):
        read = statement()
        self.assertEqual((read.name, read.start, read.end), ("CAIXA TESTE", jan(1), jan(5)))
        self.assertEqual([r.day for r in read.rows], [jan(3), jan(4), jan(5)])
        self.assertEqual(read.rows[-1], Balance(jan(5), D("1234.50"), D("0.50"), D("1235.00"), D(0), D(0), D("1235.00")))

    def test_personal_data_is_not_kept(self):
        self.assertNotIn("00000000000", repr(statement()))
        self.assertNotIn("FICTICIA", repr(statement()))

    def test_what_does_not_add_up_is_a_parsing_problem(self):
        good = fake.caixinha_row("05/01/2029", "10.00", "1.00")
        cases = {
            "gross": good.replace("R$ 11.00 R$ 0.00", "R$ 12.00 R$ 0.00"),
            "net": good[: good.rfind("R$")] + "R$ 10.50",
            "brazilian number": good.replace("10.00", "10,00"),
        }
        for name, line in cases.items():
            with self.subTest(name), self.assertRaises(ParseError):
                statement(line, start="05/01/2029", end="05/01/2029")

    def test_days_must_be_continuous_and_fit_the_period(self):
        first = fake.caixinha_row("03/01/2029", "1.00", "0.00")
        last = fake.caixinha_row("05/01/2029", "1.00", "0.00")
        with self.assertRaises(ParseError):
            statement(last, first)  # The 4th is missing.
        with self.assertRaises(ParseError):
            statement(first, end="04/01/2029")
        with self.assertRaises(ParseError):
            statement(last, start="06/01/2029", end="05/01/2029")

    def test_the_english_version_is_not_a_known_layout(self):
        text = "Income Statement - Fixed Income\nStatement period 2029/01/01 a 2029/01/05"
        scan = scan_files([NoteFile("en.pdf", lambda: fake.make_pdf(text))])
        self.assertEqual(scan.problems, [("en.pdf", "unknown layout")])

    def test_the_expected_file_name_is_strict(self):
        self.assertTrue(STATEMENT_NAME.fullmatch("nubank-caixinha-extrato-2029.pdf"))
        for name in ("Nubank-Extrato CAIXA - pt.pdf", "nubank-caixinha-extrato-2029 (1).pdf",
                     "nubank-caixinha-extrato-29.pdf", "NUBANK-CAIXINHA-EXTRATO-2029.PDF",
                     "x-nubank-caixinha-extrato-2029.pdf", "nubank-caixinha-extrato-2029.pdf.pdf"):
            self.assertFalse(STATEMENT_NAME.fullmatch(name), name)

    def test_a_wrong_name_or_year_is_used_and_listed(self):
        pages = [fake.caixinha_statement()]
        self.assertEqual(merge_statements([parse_statement(pages, NAME)]).misnamed, ())
        for name in ("folder/extrato.pdf", "nubank-caixinha-extrato-2030.pdf"):
            with self.subTest(name):
                merged = merge_statements([parse_statement(pages, name)])
                self.assertEqual((merged.last, merged.misnamed), (jan(5), (name,)))

    def test_a_period_across_two_years_has_no_expected_name(self):
        rows = (fake.caixinha_row("01/01/2029", "1.00", "0.00"), fake.caixinha_row("31/12/2028", "1.00", "0.00"))
        text = fake.caixinha_statement(*rows, start="31/12/2028", end="01/01/2029")
        merged = merge_statements([parse_statement([text], NAME)])
        self.assertEqual(merged.misnamed, (NAME,))

    def test_fund_statements_are_not_even_read(self):
        def refuse():
            raise AssertionError("read a fund statement")

        files = [NoteFile("05/Nubank_Extrato_de_Fundos_2029-05.pdf", refuse),
                 NoteFile(NAME, lambda: fake.make_pdf(fake.caixinha_statement()))]
        with patch("luiza_reports.sources.notes.notes_source", return_value=("test", None, lambda: files)):
            self.assertEqual(load_balances()[0].last, jan(5))

    def test_which_names_are_worth_downloading(self):
        for name in ("a/nubank-caixinha-extrato-2029.pdf", "Caixinha.PDF", "b/EXTRATO final.pdf",
                     "Fundos/extrato.pdf", "fundo-caixinha-extrato.pdf", "extrato caixinha e fundos.pdf"):
            self.assertTrue(may_be_statement(name), name)
        for name in ("a/statement.pdf", "caixinha.docx", "caixinha/nota.pdf", "05/Nubank_Extrato_de_Fundos_2029-05.pdf",
                     "Extrato de Movimentações de Fundos.pdf", "FUNDO extrato.PDF"):
            self.assertFalse(may_be_statement(name), name)


class MergingTest(unittest.TestCase):
    def year_end(self, last="1.00"):
        return statement(fake.caixinha_row("31/12/2028", last, "0.00"), start="31/12/2028", end="31/12/2028")

    def test_statements_join_and_may_overlap(self):
        other = statement(fake.caixinha_row("03/01/2029", "34.50", "0.00"), start="01/01/2029", end="03/01/2029")
        merged = merge_statements([statement(), other])
        self.assertEqual((merged.first, merged.last, len(merged.rows)), (jan(3), jan(5), 3))

    def test_no_statements_is_nothing(self):
        self.assertIsNone(merge_statements([]))

    def test_overlapping_statements_must_agree(self):
        other = statement(fake.caixinha_row("03/01/2029", "99.00", "0.00"), start="01/01/2029", end="03/01/2029")
        with self.assertRaises(ParseError):
            merge_statements([statement(), other])

    def test_a_gap_between_statements_is_a_problem(self):
        with self.assertRaises(ParseError):
            merge_statements([self.year_end(), statement()])

    def test_different_caixinhas_are_a_problem(self):
        with self.assertRaises(ParseError):
            merge_statements([statement(), statement(name="OUTRA")])

    def test_the_balance_before_the_first_row(self):
        self.assertTrue(balances().opens_at_zero)  # The period starts before the first row.
        whole = statement(fake.caixinha_row("01/01/2029", "5.00", "0.00"), start="01/01/2029", end="01/01/2029")
        merged = merge_statements([whole])
        self.assertFalse(merged.opens_at_zero)
        self.assertIsNone(merged.before(jan(1)))


class ComparingTest(unittest.TestCase):
    def compare(self, *pairs, rows=None):
        return check_caixinha(balances(*rows) if rows else balances(), ledger_rows(*pairs))

    def test_deposits_that_match(self):
        findings, covered = self.compare((jan(3), "34.50"), (jan(4), "1200.00"))
        self.assertEqual((findings, covered), ([], {2, 3}))

    def test_a_deposit_that_differs_by_a_cent(self):
        findings, _ = self.compare((jan(3), "34.49"), (jan(4), "1200.00"))
        self.assertEqual([(f.category, f.rows, f.columns) for f in findings],
                         [(CAIXINHA_DIFFERS, (2,), ("Preço total",))])  # fmt: skip

    def test_a_movement_missing_in_the_ledger(self):
        findings, _ = self.compare((jan(3), "34.50"))
        self.assertEqual([(f.category, f.day, f.rows) for f in findings], [(CAIXINHA_MISSING, jan(4), ())])

    def test_a_row_with_no_movement(self):
        findings, _ = self.compare((jan(3), "34.50"), (jan(4), "1200.00"), (jan(5), "7.00"))
        self.assertEqual([(f.category, f.rows) for f in findings], [(CAIXINHA_NO_MOVEMENT, (4,))])

    def test_a_row_before_the_first_deposit(self):
        findings, covered = self.compare((jan(2), "1.00"), (jan(3), "34.50"), (jan(4), "1200.00"))
        self.assertEqual([(f.category, f.rows) for f in findings], [(CAIXINHA_NO_MOVEMENT, (2,))])
        self.assertIn(2, covered)

    def test_rows_after_the_statement_are_not_covered(self):
        findings, covered = self.compare((jan(3), "34.50"), (jan(4), "1200.00"), (jan(6), "5.00"))
        self.assertEqual((findings, covered), ([], {2, 3}))

    def test_rows_before_a_statement_that_starts_mid_history_are_not_covered(self):
        rows = (fake.caixinha_row("02/01/2029", "10.00", "0.00"), fake.caixinha_row("01/01/2029", "5.00", "0.00"))
        merged = balances(*rows, end="02/01/2029")
        moves = ledger_rows((date(2028, 12, 1), "1.00"), (jan(1), "5.00"), (jan(2), "5.00"))
        findings, covered = check_caixinha(merged, moves)
        self.assertEqual((findings, covered), ([], {4}))

    WITHDRAWAL = (
        fake.caixinha_row("04/01/2029", "900.00", "0.00"),
        fake.caixinha_row("03/01/2029", "1000.00", "5.00"),
    )

    def withdraw(self, total, *others):
        return check_caixinha(balances(*self.WITHDRAWAL, end="04/01/2029"),
                              ledger_rows((jan(3), "1000.00"), (jan(4), total), *others))[0]  # fmt: skip

    def test_a_withdrawal_may_carry_interest_after_tax(self):
        self.assertEqual(self.withdraw("-104.20"), [])

    def test_a_withdrawal_below_the_principal(self):
        self.assertEqual([f.category for f in self.withdraw("-99.00")], [CAIXINHA_DIFFERS])

    def test_a_withdrawal_above_the_interest_available(self):
        # At most 5.00 in the balance, plus 1.005 of the day's bound and a cent.
        self.assertEqual(self.withdraw("-106.00"), [])
        self.assertEqual([f.category for f in self.withdraw("-106.03")], [CAIXINHA_DIFFERS])

    def test_a_deposit_and_a_withdrawal_on_one_day_are_netted(self):
        rows = (fake.caixinha_row("04/01/2029", "1050.00", "0.00"),
                fake.caixinha_row("03/01/2029", "1000.00", "5.00"))  # fmt: skip
        merged = balances(*rows, end="04/01/2029")
        pairs = ((jan(3), "1000.00"), (jan(4), "-23.75"), (jan(4), "73.69"))
        self.assertEqual(check_caixinha(merged, ledger_rows(*pairs))[0], [])  # 73.69 - 23.69 of principal.

    def test_read_ledger_keeps_what_can_be_compared(self):
        rows = [caixinha(jan(3), "34.50"), caixinha(None, "1.00")]
        ledger = read_ledger(rows)
        self.assertEqual(ledger.uncovered, [2, 3])
        self.assertEqual(ledger.caixinha, [CaixinhaRow(2, jan(3), D("34.50"))])


CDI = {jan(n): D(1) for n in (2, 3, 4, 5, 8, 9)}  # 1% a day keeps the arithmetic exact.


def transactions(*pairs):
    return build_ledger([caixinha(day, total) for day, total in pairs]).transactions


class ValuingTest(unittest.TestCase):
    def setUp(self):
        self.accrual = Accrual(CDI)
        self.rows = transactions((jan(3), "34.50"), (jan(4), "1200.00"))
        self.balances = balances()

    def value(self, day, rows=None, merged="default"):
        merged = self.balances if merged == "default" else merged
        return value_fixed_income(rows or self.rows, self.accrual, day, merged).values.get(TICKER)

    def test_a_covered_day_is_the_gross_balance_of_the_statement(self):
        self.assertEqual(self.value(jan(5)), D("1235.00"))
        self.assertEqual(self.value(jan(4)), D("1234.50"))

    def test_a_later_day_grows_the_last_balance_from_the_day_before_it(self):
        self.assertAlmostEqual(float(self.value(date(2029, 1, 8))), 1235 * 1.01 ** 2, places=8)  # The 5th and the 8th.

    def test_later_movements_are_added_and_grow(self):
        rows = transactions((jan(3), "34.50"), (jan(4), "1200.00"), (date(2029, 1, 8), "100.00"))
        expected = 1235 * 1.01 ** 3 + 100 * 1.01  # Until the 9th.
        self.assertAlmostEqual(float(self.value(date(2029, 1, 9), rows)), expected, places=8)

    def test_before_the_first_row_or_with_no_statement_it_is_the_estimate(self):
        self.assertEqual(self.value(jan(2), transactions((jan(2), "10.00"))), D(10))
        estimate = 34.5 * 1.01 ** 2 + 1200 * 1.01
        self.assertAlmostEqual(float(self.value(jan(5), merged=None)), estimate, places=8)

    def test_an_empty_balance_is_no_position(self):
        rows = (fake.caixinha_row("03/01/2029", "0.00", "0.00"),)
        merged = balances(*rows, end="03/01/2029")
        self.assertIsNone(self.value(jan(3), merged=merged))

    def test_the_backtest_compares_the_estimate_with_the_statement(self):
        [check] = caixinha_checks(self.rows, self.accrual, self.balances)
        self.assertEqual((check.kind, check.day, check.actual), ("caixinha", jan(5), D("1235.00")))
        self.assertAlmostEqual(float(check.estimated), 34.5 * 1.01 ** 1 + 1200, places=8)  # Up to the 4th: the 4th's CDI.


class InterestTest(unittest.TestCase):
    def test_interest_counts_what_withdrawals_took_out(self):
        rows = (
            fake.caixinha_row("04/02/2029", "900.00", "1.00", tax="0.20"),
            fake.caixinha_row("03/02/2029", "1000.00", "5.00", tax="1.00", iof="0.10"),
        )
        feb = date(2029, 2, 3)
        merged = balances(*rows, start="01/02/2029", end="04/02/2029")
        moves = transactions((feb, "1000.00"), (date(2029, 2, 4), "-104.50"))
        [month] = monthly_interest(merged, moves)
        # 5.00 on the first row, then 1.00 - 5.00 plus the 4.50 of cash beyond the 100.00 of principal.
        self.assertEqual((month.month, month.earned, month.gross, month.tax), ("2029-02", D("5.50"), D("901.00"), D("0.20")))

    def test_months_are_apart_and_the_first_known_day_starts_from_it(self):
        rows = (
            fake.caixinha_row("01/02/2029", "10.00", "3.00"),
            fake.caixinha_row("31/01/2029", "10.00", "2.00"),
        )
        merged = balances(*rows, start="31/01/2029", end="01/02/2029")
        months = monthly_interest(merged, [])
        self.assertEqual([(m.month, m.earned) for m in months], [("2029-01", D(0)), ("2029-02", D(1))])

    def test_the_report_section_has_the_total(self):
        lines = interest_lines(balances(), [])
        self.assertIn("Earned in total: R$ 0.50.", lines)


class CommandTest(unittest.TestCase):
    """From generated PDFs in a folder to the terminal and the private report."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name, "notes")
        self.folder.mkdir()
        self.report = Path(temporary.name, "report.md")
        self.env = {"LUIZA_NOTES_DIR": str(self.folder), "LUIZA_SHEET_URL": "synthetic"}

    def add(self, name="nubank-caixinha-extrato-2029.pdf", text=None):
        (self.folder / name).write_bytes(fake.make_pdf(text or fake.caixinha_statement()))

    def run_command(self, rows):
        output = io.StringIO()
        with (patch.dict(os.environ, self.env), patch.object(check_notes, "read_sheet", return_value=rows),
              redirect_stdout(output), redirect_stderr(output)):  # fmt: skip
            status = check_notes.main(["--report", str(self.report)])
        return status, output.getvalue()

    def test_a_ledger_that_matches(self):
        self.add()
        status, output = self.run_command([caixinha(jan(3), "34.50"), caixinha(jan(4), "1200.00"), caixinha(jan(6), "1.00")])
        self.assertEqual(status, 0, output)
        self.assertIn("compared with the statement (RDB): 2", output)
        self.assertIn("not covered (RDB): 1", output)
        self.assertIn("Caixinha:         1 statements, 2029-01-03 to 2029-01-05", output)

    def test_a_difference_keeps_values_out_of_the_terminal(self):
        self.add()
        status, output = self.run_command([caixinha(jan(3), "34.49"), caixinha(jan(4), "1200.00")])
        self.assertEqual(status, 1)
        self.assertIn("Differs from the Caixinha statement: 1", output)
        self.assertIn("row 2, 2029-01-03 RDB: Preço total", output)
        for private in ("34.49", "34.50", "CAIXA TESTE", "00000000000", "FICTICIA"):
            self.assertNotIn(private, output)
        report = self.report.read_text(encoding="utf-8")
        self.assertIn("34.49", report)
        self.assertNotIn("00000000000", report)

    def test_a_misnamed_statement_is_used_with_a_warning(self):
        self.add("PRIVATE-NAME.pdf")
        status, output = self.run_command([caixinha(jan(3), "34.50"), caixinha(jan(4), "1200.00")])
        self.assertEqual(status, 1)
        self.assertIn("WARNING:          1 Caixinha statements used, but with an unexpected", output)
        self.assertIn("compared with the statement (RDB): 2", output)
        self.assertIn("Differs from the Caixinha statement: 0", output)
        self.assertNotIn("PRIVATE-NAME", output)
        self.assertIn("`PRIVATE-NAME.pdf`", self.report.read_text(encoding="utf-8"))

    def test_a_misnamed_statement_that_does_not_add_up_still_fails(self):
        line = fake.caixinha_row("05/01/2029", "10.00", "1.00").replace("R$ 11.00 R$ 0.00", "R$ 12.00 R$ 0.00")
        self.add("PRIVATE-NAME.pdf", fake.caixinha_statement(line, start="05/01/2029", end="05/01/2029"))
        status, output = self.run_command([])
        self.assertEqual(status, 2)
        self.assertIn("NOT PARSED:       1 files", output)

    def test_two_files_with_one_name_in_drive_are_used_if_they_agree(self):
        pdf = fake.make_pdf(fake.caixinha_statement())
        files = [NoteFile(f"nubank-caixinha-extrato-2029 [{tag}].pdf", lambda: pdf) for tag in ("a", "b")]
        scan = scan_files(files)
        self.assertEqual(scan.problems, [])
        self.assertEqual(len(scan.balances.misnamed), 2)

    def test_without_statements_the_rows_stay_not_covered(self):
        self.add("other.pdf", fake.equity())
        rows = [row("TEST3", 2, 10, "20.01", settlement="0.01"), row("FAKE11", 1, 10, 10, category="RV-FII"),
                caixinha(jan(3), "34.50")]  # fmt: skip
        status, output = self.run_command(rows)
        self.assertEqual(status, 0, output)
        self.assertIn("not covered (RDB): 1", output)


class LoadingTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        environment = patch.dict(os.environ, {"LUIZA_NOTES_DIR": temporary.name})
        environment.start()
        self.addCleanup(environment.stop)

    def test_only_files_that_may_be_statements_are_read(self):
        (self.folder / "sub").mkdir()
        (self.folder / "sub/nubank-caixinha-extrato-2029.pdf").write_bytes(fake.make_pdf(fake.caixinha_statement()))
        (self.folder / "damaged.pdf").write_bytes(b"not a pdf")
        merged, reason = load_balances()
        self.assertEqual((merged.last, merged.misnamed, reason), (jan(5), (), None))

    def test_a_misnamed_statement_is_found_by_a_word_in_its_name(self):
        (self.folder / "Extrato Caixinha (1).pdf").write_bytes(fake.make_pdf(fake.caixinha_statement()))
        merged, reason = load_balances()
        self.assertEqual((merged.last, merged.misnamed, reason), (jan(5), ("Extrato Caixinha (1).pdf",), None))
        self.assertIn("WARNING: 1 files with an unexpected name", coverage_text(merged, reason))
        self.assertNotIn("Extrato Caixinha", coverage_text(merged, reason))

    def test_other_files_with_those_words_are_skipped(self):
        (self.folder / "Nubank_Extrato_de_Fundos.pdf").write_bytes(fake.make_pdf(fake.statement()))
        (self.folder / "extrato-danificado.pdf").write_bytes(b"not a pdf")
        (self.folder / "nubank-caixinha-extrato-2029.pdf").write_bytes(fake.make_pdf(fake.caixinha_statement()))
        self.assertEqual(load_balances()[0].last, jan(5))

    def test_a_statement_that_does_not_add_up_stops_the_statements_whatever_its_name(self):
        line = fake.caixinha_row("05/01/2029", "10.00", "1.00").replace("R$ 11.00 R$ 0.00", "R$ 12.00 R$ 0.00")
        text = fake.caixinha_statement(line, start="05/01/2029", end="05/01/2029")
        (self.folder / "extrato.pdf").write_bytes(fake.make_pdf(text))
        merged, reason = load_balances()
        self.assertIsNone(merged)
        self.assertIn("gross differs", reason)

    def test_no_statement_is_a_reason_not_a_failure(self):
        self.assertEqual(load_balances(), (None, "no statement in the notes folder"))

    def test_a_broken_statement_is_a_reason_without_values(self):
        (self.folder / "nubank-caixinha-extrato-2029.pdf").write_bytes(b"not a pdf")
        merged, reason = load_balances()
        self.assertIsNone(merged)
        self.assertIn("could not be opened", reason)

    def test_no_source_is_a_reason(self):
        with patch.dict(os.environ):
            del os.environ["LUIZA_NOTES_DIR"]
            merged, reason = load_balances()
        self.assertIsNone(merged)
        self.assertIn("LUIZA_NOTES_DIR", reason)


class CommandsThatValueTest(unittest.TestCase):
    """check-fixed-income and report use the statements, and say when they can't."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name, "notes")
        self.folder.mkdir()
        self.target = Path(temporary.name, "details.md")
        self.rows = [caixinha(jan(3), "34.50"), caixinha(jan(4), "1200.00")]
        self.series = SimpleNamespace(values=CDI, last_date=jan(9))
        ipca = SimpleNamespace(values={date(2029, 1, 1): D(0)}, last_date=date(2029, 1, 1))
        self.patches = [
            patch.dict(os.environ, {"LUIZA_NOTES_DIR": str(self.folder), "LUIZA_SHEET_URL": "synthetic"}),
            *(patch.object(command, "load_cdi", return_value=self.series) for command in (check_fixed_income, report)),
            *(patch.object(command, "load_ipca", return_value=ipca) for command in (check_fixed_income, report)),
            *(patch.object(command, "read_sheet", return_value=self.rows) for command in (check_fixed_income, report)),
            patch.object(report, "load_ibovespa", return_value=SimpleNamespace(values=CDI, last_date=jan(9))),
            patch.object(report, "load_prices", return_value=SimpleNamespace(last_date=lambda: jan(9))),
            patch.object(report, "load_tesouro", return_value=SimpleNamespace(last_date=jan(9))),
            patch.object(report, "load_events", return_value=Events()),
            patch.object(report, "allocation_pie"),
            patch.object(report, "returns_line"),
        ]
        for started in self.patches:
            started.start()
            self.addCleanup(started.stop)

    def run_main(self, command):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            status = command.main(["--report", str(self.target)])
        return status, output.getvalue()

    def add_statement(self):
        path = self.folder / "nubank-caixinha-extrato-2029.pdf"
        path.write_bytes(fake.make_pdf(fake.caixinha_statement()))

    def test_check_fixed_income_uses_the_statement(self):
        self.add_statement()
        status, output = self.run_main(check_fixed_income)
        self.assertEqual(status, 0, output)
        self.assertIn("statement up to 2029-01-05, estimated after it", output)
        self.assertIn("Backtest, Caixinha balance at month-ends: 1 checks", output)
        self.assertNotIn("1235", output)
        details = self.target.read_text(encoding="utf-8")
        self.assertIn("Earned in total: R$ 0.50.", details)

    def test_check_fixed_income_says_when_it_only_estimates(self):
        status, output = self.run_main(check_fixed_income)
        self.assertEqual(status, 0, output)
        self.assertIn("estimated, no statement in the notes folder", output)
        self.assertNotIn("Earned in total", self.target.read_text(encoding="utf-8"))

    def test_report_values_the_charts_with_the_statement(self):
        self.add_statement()
        self.assertEqual(self.run_main(report)[0], 0)
        pie = report.allocation_pie.call_args.args
        # Last data day, the 9th: the balance of the 5th grows by the CDI of the 5th, the 8th and the 9th.
        self.assertAlmostEqual(float(pie[2]), 1235 * 1.01 ** 3, places=6)
        details = self.target.read_text(encoding="utf-8")
        self.assertIn("Earned in total: R$ 0.50.", details)

    def test_report_still_works_without_a_statement(self):
        status, output = self.run_main(report)
        self.assertEqual(status, 0, output)
        self.assertIn("estimated, no statement in the notes folder", output)

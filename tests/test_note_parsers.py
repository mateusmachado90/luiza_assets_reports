"""Offline tests of the note parsers, with synthetic notes only."""

import io
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

import pdfplumber

import notes_fixtures as fake
from luiza_reports.notes.files import NoteFile, NotesError, read_folder
from luiza_reports.notes.parsers import extract_pages, parse_pages, scan_files
from luiza_reports.notes.text import ParseError, number
from luiza_reports.notes.types import BUY, SELL, WITHHOLDING


def trades(*pages):
    return [trade for note in parse_pages(list(pages), "x.pdf") for trade in note.trades]


def pdf_file(*pages, name="x.pdf"):
    return NoteFile(name, lambda: fake.make_pdf(*pages))


class NumberTest(unittest.TestCase):
    def test_brazilian_numbers(self):
        for text, value in (("1.234,55", "1234.55"), ("1.000", "1000"), ("-R$ 0,01", "-0.01")):
            self.assertEqual(number(text), Decimal(value))

    def test_rejects_other_formats(self):
        for text in ("1,234.55", "12.5", "", "abc"):
            with self.subTest(text=text), self.assertRaises(ParseError):
                number(text)


class EquityTest(unittest.TestCase):
    def test_note(self):
        [note] = parse_pages([fake.equity()], "x.pdf")
        self.assertEqual([trade.symbol for trade in note.trades], ["TEST3", "FAKE11"])
        self.assertEqual(note.trades[0].day, date(2029, 1, 2))
        self.assertEqual(note.settlement, Decimal("0.01"))
        self.assertEqual(note.net, Decimal("30.01"))

    def test_amounts_with_currency(self):
        text = fake.equity(
            ["BOVESPA C VISTA FAKE11 CI @ 3 R$ 10,00 R$ 30,00 D"],
            buys="R$ 30,00", sells="R$ 0,00", fee="-R$ 0,01", net="-R$ 30,01",
        )  # fmt: skip
        self.assertEqual(trades(text)[0].gross, Decimal("30.00"))

    def test_sale_has_a_negative_net_like_the_ledger(self):
        fill = "BOVESPA V VISTA FAKE11 CI 3 10,00 30,00 C"
        [note] = parse_pages([fake.equity([fill], "0,00", "30,00", "-0,01", "29,99")], "x.pdf")
        self.assertEqual((note.trades[0].side, note.net), (SELL, Decimal("-29.99")))

    def test_thousands_in_the_quantity(self):
        fill = "BOVESPA C VISTA FAKE11 CI 1.000 10,00 10.000,00 D"
        text = fake.equity([fill], buys="10.000,00", fee="0,00", net="-10.000,00")
        self.assertEqual(trades(text)[0].quantity, 1000)

    def test_wrapped_specification(self):
        fills = ["EMPRESA-FICTICIA TEST3F ON", "BOVESPA C 3 10,00 30,00 D", "NM"]
        self.assertEqual(trades(fake.equity(fills))[0].symbol, "TEST3")

    def test_day_trade_mark(self):
        fills = [
            "BOVESPA C FRACIONARIO TEST3F ON NM D 2 10,00 20,00 D",
            "BOVESPA C FRACIONARIO TEST3F ON ED 1 10,00 10,00 D",
        ]
        self.assertEqual([trade.day_trade for trade in trades(fake.equity(fills))], [True, False])

    def test_layout_without_tickers(self):
        [trade] = trades(fake.equity_names())
        self.assertIsNone(trade.symbol)
        self.assertIn("EMPRESA FICTICIA", trade.description)

    def test_several_notes_in_one_pdf(self):
        notes = parse_pages([fake.equity(), fake.equity(note_id="1002")], "x.pdf")
        self.assertEqual([note.identity[2] for note in notes], ["1001", "1002"])

    def test_one_note_over_two_pages(self):
        lines = fake.equity().split("\n")
        first, last = lines[:6], lines[:3] + lines[6:]
        [note] = parse_pages(["\n".join(first), "\n".join(last)], "x.pdf")
        self.assertEqual(len(note.trades), 2)

    def test_numbers_that_do_not_add_up_are_rejected(self):
        cases = {
            "trades do not add up": fake.equity(buys="31,00"),
            "fees and trades": fake.equity(net="-30,02"),
            "not multiply": fake.equity(["BOVESPA C VISTA FAKE11 CI 3 10,00 31,00 D"]),
            "not understood": fake.equity(["BOVESPA C VISTA FAKE11 CI sem valores"]),
        }
        for message, text in cases.items():
            with self.subTest(message=message), self.assertRaisesRegex(ParseError, message):
                trades(text)

    def test_note_cut_short_is_rejected(self):
        with self.assertRaisesRegex(ParseError, "without net total"):
            trades(fake.equity(), "Data Pregão de uma nota sem total")


class FixedIncomeTest(unittest.TestCase):
    def test_treasury(self):
        [trade] = trades(fake.treasury())
        self.assertEqual((trade.symbol, trade.side), ("Tesouro Teste 2040", BUY))
        self.assertEqual((trade.quantity, trade.gross), (Decimal("0.02"), Decimal("20.01")))

    def test_wrapped_bond_title(self):
        text = fake.treasury("Tesouro Teste com", "Juros Semestrais\n2040 ")
        self.assertEqual(trades(text)[0].symbol, "Tesouro Teste com Juros Semestrais 2040")

    def test_nu_purchase(self):
        [trade] = trades(fake.nu_cdb())
        self.assertEqual((trade.side, trade.code), (BUY, "CDB1TESTE00"))
        self.assertEqual((trade.maturity, trade.rates), (date(2031, 1, 2), (Decimal("111.00"),)))

    def test_nu_redemption_without_command_number(self):
        [trade] = trades(fake.nu_cdb("RESGATE", "", "50,40", "0,09", "50,31"))
        self.assertEqual((trade.side, trade.tax), (SELL, Decimal("0.09")))
        self.assertEqual(trade.net, Decimal("50.31"))

    def test_unknown_operation_is_not_guessed(self):
        with self.assertRaises(ParseError):
            trades(fake.nu_cdb("COMPRA FINAL"))

    def test_xp(self):
        [trade] = trades(fake.xp_cdb())
        self.assertEqual((trade.side, trade.code), (BUY, "CDB2TESTE00"))
        self.assertEqual(trade.rates, (Decimal("112.5"),))
        [sale] = trades(fake.xp_cdb("VENDA", "55,55", "1,00", "54,55"))
        self.assertEqual((sale.side, sale.net), (SELL, Decimal("54.55")))

    def test_wrong_totals_are_rejected(self):
        for text in (fake.treasury(total="25,00"), fake.xp_cdb(net="55,00"), fake.nu_cdb(net="49,00")):
            with self.assertRaises(ParseError):
                trades(text)


class FundTest(unittest.TestCase):
    def test_note(self):
        [trade] = trades(fake.fund_note())
        self.assertEqual((trade.symbol, trade.quantity), ("Fundo Teste Ref DI", 10))
        [sale] = trades(fake.fund_note("RESGATE", "0,50", "19,50"))
        self.assertEqual((sale.side, sale.tax), (SELL, Decimal("0.50")))

    def test_statement(self):
        read = trades(fake.statement())
        self.assertEqual([trade.side for trade in read], [BUY, SELL, WITHHOLDING])
        self.assertEqual(read[0].symbol, "FUNDO TESTE REF DI")
        self.assertEqual(read[1].quantity, 5)

    def test_statement_with_the_newer_title(self):
        def read(statement):
            return [(t.day, t.side, t.quantity, t.gross, t.net, t.symbol) for t in trades(statement)]

        newer = fake.statement(title="Extrato de Movimentações de Fundos")
        self.assertEqual(read(newer), read(fake.statement()))

    def test_unknown_movement_is_not_skipped(self):
        line = "02/01/2029 Transferência R$ 20,00 R$ 0,00 R$ 0,00 R$ 20,00 10.00000"
        with self.assertRaisesRegex(ParseError, "not understood"):
            trades(fake.statement(line))

    def test_come_cotas_is_all_tax(self):
        come_cotas = trades(fake.statement())[2]
        self.assertEqual((come_cotas.gross, come_cotas.tax), (Decimal("1.00"), Decimal("1.00")))

    def test_statement_balance(self):
        [note] = parse_pages([fake.statement()], "x.pdf")
        self.assertEqual(note.balances, [("FUNDO TESTE REF DI", date(2029, 1, 31), Decimal("9.00"))])
        closed = fake.statement().replace(" Saldo no final do período: R$ 9,00", "")
        self.assertEqual(parse_pages([closed], "x.pdf")[0].balances, [])


class ScanTest(unittest.TestCase):
    def test_the_text_is_the_same_as_the_library_gives(self):
        # extract_pages only makes the library's own steps faster (#83).
        for twice in (False, True):
            data = fake.make_pdf(fake.equity(), fake.caixinha_statement(), bold_twice=twice)
            with self.subTest(twice=twice), pdfplumber.open(io.BytesIO(data)) as pdf:
                self.assertEqual(extract_pages(data), [page.dedupe_chars().extract_text() for page in pdf.pages])

    def test_real_pdf_with_text_drawn_twice(self):
        pages = extract_pages(fake.make_pdf(fake.equity(), bold_twice=True))
        self.assertEqual(len(trades(*pages)), 2)

    def test_every_file_is_accounted_for(self):
        scan = scan_files([
            pdf_file(fake.equity(), name="a.pdf"),
            pdf_file(fake.equity(), name="a (1).pdf"),
            pdf_file("Outro documento", name="b.pdf"),
            NoteFile("c.pdf", lambda: b"%PDF damaged"),
            NoteFile("d.png", lambda: b"image"),
            pdf_file(fake.treasury(), name="without extension"),
            pdf_file(fake.treasury(), name="skip.pdf"),
        ], lambda name: name == "skip.pdf")
        self.assertEqual(len(scan.notes), 2)
        self.assertEqual(scan.duplicates, ["a (1).pdf"])
        self.assertEqual([name for name, _ in scan.problems], ["b.pdf", "c.pdf"])
        self.assertEqual((scan.not_read, scan.excluded), (["d.png"], ["skip.pdf"]))

    def test_conflicting_copies(self):
        other = fake.equity(["BOVESPA C VISTA FAKE11 CI 3 10,00 30,00 D"])
        scan = scan_files([pdf_file(fake.equity()), pdf_file(other, name="y.pdf")])
        self.assertIn("conflicts", scan.problems[0][1])

    def test_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "2029").mkdir()
            Path(folder, "2029", "a.pdf").write_bytes(b"a")
            Path(folder, "2029", "a.pdf:Zone.Identifier").write_bytes(b"noise")
            [file] = read_folder(folder)
            self.assertEqual((file.name, file.read()), ("2029/a.pdf", b"a"))
            with self.assertRaises(NotesError):
                read_folder(Path(folder, "missing"))


if __name__ == "__main__":
    unittest.main()

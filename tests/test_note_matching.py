"""Offline tests of matching and findings, with synthetic data only."""

import unittest
from datetime import date
from decimal import Decimal

from ledger_fixtures import cdb, cdb_row, note, row, trade
from luiza_reports.ledger.categories import DI_FUND, RDB
from luiza_reports.notes.config import Config, Split
from luiza_reports.notes.findings import (
    AMBIGUOUS,
    BAD_SUBSCRIPTION,
    CONVENTION,
    DIFFERS,
    INVALID,
    MISSING,
    NO_NOTE,
    SUB_CENT,
    SUBSCRIPTION,
    build_findings,
)
from luiza_reports.notes.ledger import read_ledger
from luiza_reports.notes.matching import match_all
from luiza_reports.notes.types import FUND, SELL, TREASURY, WITHHOLDING

LATER = date(2029, 1, 5)
BOND = {"kind": TREASURY, "symbol": "Tesouro Teste 2040", "price": Decimal("1000.33")}
BOND_ROW = {"ticker": "Tesouro Teste 2040", "category": "RF-NTN-B"}
FUND_TRADE = {"kind": FUND, "symbol": "FUNDO TESTE REF DI"}
FUND_ROW = {"ticker": "Fundo Teste Ref DI", "category": DI_FUND, "price": 2}


def check(trades, rows, splits=()):
    ledger = read_ledger(rows)
    notes = [note(*trades)] if trades else []
    factor = Config(splits=list(splits)).split_factor
    found = build_findings(ledger, match_all(notes, ledger.rows), split_factor=factor)
    return [(item.category, item.rows, item.columns) for item in found]


class BothDirectionsTest(unittest.TestCase):
    def test_equal(self):
        self.assertEqual(check([trade()], [row()]), [])

    def test_missing_in_the_ledger(self):
        self.assertEqual(check([trade()], []), [(MISSING, (), ())])

    def test_no_note(self):
        self.assertEqual(check([], [row()]), [(NO_NOTE, (2,), ())])

    def test_a_duplicated_row_is_reported(self):
        self.assertEqual(check([cdb()], [cdb_row(), cdb_row()]), [(NO_NOTE, (3,), ())])
        self.assertEqual(check([trade()], [row(), row()]), [(DIFFERS, (2, 3), ("Qtde",))])

    def test_a_repeated_trade_with_one_row_is_reported(self):
        self.assertEqual(check([cdb(), cdb()], [cdb_row()]), [(MISSING, (), ())])

    def test_come_cotas_is_missing_in_the_ledger(self):
        taken = trade(quantity="0.5", gross=1, side=WITHHOLDING, **FUND_TRADE)
        self.assertEqual(check([taken], []), [(MISSING, (), ("come-cotas",))])


COME_COTAS = trade(quantity="0.5", gross=1, side=WITHHOLDING, tax=Decimal(1), **FUND_TRADE)


def come_cotas_row(quantity="-0.5", total=0, tax=1, description="Come-cotas"):
    return row(quantity=quantity, total=total, tax=tax, operation="Venda", description=description,
               **FUND_ROW)


class ComeCotasTest(unittest.TestCase):
    def test_row_with_the_statement_values(self):
        self.assertEqual(check([COME_COTAS], [come_cotas_row()]), [])
        self.assertEqual(check([COME_COTAS], [come_cotas_row(description="come cotas de maio")]), [])

    def test_wrong_quotas_or_tax(self):
        found = check([COME_COTAS], [come_cotas_row(quantity="-0.6")])
        self.assertEqual(found, [(DIFFERS, (2,), ("Qtde", "Preço por cota"))])
        self.assertEqual(check([COME_COTAS], [come_cotas_row(tax="1.10")]), [(DIFFERS, (2,), ("IRRF",))])

    def test_come_cotas_receives_no_cash(self):
        self.assertEqual(check([COME_COTAS], [come_cotas_row(total=-1)]), [(DIFFERS, (2,), ("Preço total",))])

    def test_without_the_word_it_is_a_sale(self):
        found = check([COME_COTAS], [come_cotas_row(description=None)])
        self.assertEqual(found, [(MISSING, (), ("come-cotas",)), (NO_NOTE, (2,), ())])


class EquityTest(unittest.TestCase):
    def test_partial_fills(self):
        fills = [trade(quantity=1, gross="10.00"), trade(quantity=1, gross="10.02")]
        self.assertEqual(check(fills, [row(price="10.01", total="20.02")]), [])
        self.assertEqual(check([trade()], [row(quantity=1, total=10), row(quantity=1, total=10)]), [])

    def test_split_adjusted_quantity(self):
        adjusted = ([trade(quantity=1, gross=20)], [row(quantity=10, price=2)])
        ten = Split("TEST3", LATER, 1, 10)
        cases = [
            (CONVENTION, [ten]),
            (CONVENTION, [Split("TEST3", LATER, 1, 2), Split("TEST3", date(2030, 1, 1), 1, 5)]),
            (DIFFERS, []),  # A whole multiple, but no known split: it could be a typo.
            (DIFFERS, [Split("TEST3", LATER, 1, 5)]),  # Another ratio.
            (DIFFERS, [Split("TEST3", adjusted[0][0].day, 1, 10)]),  # Before the trade.
            (DIFFERS, [Split("OTHR3", LATER, 1, 10)]),
        ]
        for category, splits in cases:
            with self.subTest(splits=splits):
                self.assertEqual(check(*adjusted, splits), [(category, (2,), ("Qtde",))])

    def test_reverse_split(self):
        found = check([trade(quantity=10, gross=20)], [row(quantity=1, price=20)], [Split("TEST3", LATER, 10, 1)])
        self.assertEqual(found, [(CONVENTION, (2,), ("Qtde",))])

    def test_renamed_ticker(self):
        found = check([trade("OLDX3")], [row()])
        self.assertEqual(found, [(DIFFERS, (2,), ("Ticker",))])
        found = check([trade("OLDX3")], [row(description="ex-OLDX3")])
        self.assertEqual(found, [(CONVENTION, (2,), ("Ticker",))])

    def test_note_without_tickers(self):
        found = check([trade(None, description="EMPRESA FICTICIA ON")], [row()])
        self.assertEqual(found, [(CONVENTION, (2,), ("Ticker",))])  # Matched, but not verifiable.

    def test_note_without_tickers_never_guesses(self):
        fills = [trade(None, description="EMPRESA A ON"), trade(None, description="EMPRESA B ON")]
        found = check(fills, [row("AAAA3"), row("BBBB3")])
        self.assertEqual(found, [(AMBIGUOUS, (2, 3), ())])

    def test_differences(self):
        cases = {
            ("Preço por cota",): row(price="10.01", total="20.02"),
            ("Qtde",): row(quantity=3, total=30),
            ("Data",): row(day=LATER),
            ("Operação",): row(quantity=-2, total=-20, operation="Venda"),
        }
        for columns, ledger_row in cases.items():
            with self.subTest(columns=columns):
                self.assertEqual(check([trade()], [ledger_row]), [(DIFFERS, (2,), columns)])

    def test_sale_with_a_positive_quantity(self):
        found = check([trade(side=SELL)], [row(operation="Venda", total=-20)])
        self.assertEqual(found, [(DIFFERS, (2,), ("Qtde",))])


class FgcTest(unittest.TestCase):
    """Paid back by the deposit insurance: the note's date can be any other (#81)."""

    PAID = cdb(side=SELL, gross=60, net=58, tax=Decimal(2))

    def payout(self, description="RESGATE VIA FGC", **values):
        sale = dict(operation="Venda", quantity=-50, price="1.2", total=-58, tax=2, day=LATER)
        return cdb_row(description=description, **(sale | values))

    def test_any_date_is_accepted(self):
        for day in (LATER, date(2028, 12, 20), date(2027, 1, 4), date(2030, 6, 3)):
            for description in ("RESGATE VIA FGC", "Pago pelo fgc."):
                with self.subTest(day=day, description=description):
                    found = check([self.PAID], [self.payout(description, day=day)])
                    self.assertEqual(found, [(CONVENTION, (2,), ("Data",))])

    def test_the_same_date_has_nothing_to_report(self):
        self.assertEqual(check([self.PAID], [self.payout(day=self.PAID.day)]), [])

    def test_any_asset(self):
        far = date(2030, 6, 3)
        cases = (
            (trade(), row(day=far, description="FGC")),
            (trade(quantity=10, gross=20, **FUND_TRADE),
             row(quantity=10, day=far, description="FGC", **FUND_ROW)),
        )  # fmt: skip
        for note_trade, ledger_row in cases:
            with self.subTest(kind=note_trade.kind):
                self.assertEqual(check([note_trade], [ledger_row]), [(CONVENTION, (2,), ("Data",))])

    def test_other_columns_still_alert(self):
        found = check([self.PAID], [self.payout(tax=1)])
        self.assertCountEqual(found, [(DIFFERS, (2,), ("IRRF",)), (CONVENTION, (2,), ("Data",))])
        # With another total too, nothing ties the row to the note.
        found = check([self.PAID], [self.payout(total=-57)])
        self.assertCountEqual(found, [(MISSING, (), ()), (NO_NOTE, (2,), ())])

    def test_without_the_word_the_date_alerts(self):
        for description in (None, "RESGATE", "FGCX"):  # Only the exact word marks it.
            with self.subTest(description=description):
                self.assertEqual(check([self.PAID], [self.payout(description)]), [(DIFFERS, (2,), ("Data",))])
        found = check([self.PAID], [self.payout(None, day=date(2030, 6, 3))])
        self.assertCountEqual(found, [(MISSING, (), ()), (NO_NOTE, (2,), ())])


class SubscriptionTest(unittest.TestCase):
    def fii(self, description="Subscrição FAKE13", **values):
        return row("FAKE11", **{"category": "RV-FII", "description": description, **values})

    def test_no_note_is_expected(self):
        for description in ("Subscrição FAKE13", "Sobras de subscrição FAKE14", "SUBSCRICAO 3a emissão"):
            with self.subTest(description=description):
                self.assertEqual(check([], [self.fii(description)]), [(SUBSCRIPTION, (2,), ())])

    def test_other_rows_without_a_note_still_alert(self):
        for description in (None, "Compra FAKE11", "Sem subscrições"):  # Only the exact word marks it.
            with self.subTest(description=description):
                self.assertEqual(check([], [self.fii(description)]), [(NO_NOTE, (2,), ())])

    def test_unexpected_values_alert(self):
        cases = {
            ("Taxa liquidação",): self.fii(settlement="0.01", total="20.01"),
            ("Taxa emolumentos",): self.fii(exchange="0.01", total="20.01"),
            ("Preço total",): self.fii(total="20.50"),
            ("Qtde",): self.fii(quantity="2.5", total=25),
            ("Operação", "Qtde"): self.fii(operation="Venda", quantity=-2, total=-20),
        }
        for columns, ledger_row in cases.items():
            with self.subTest(columns=columns):
                self.assertEqual(check([], [ledger_row]), [(BAD_SUBSCRIPTION, (2,), columns)])

    def test_a_marked_row_with_a_note_is_checked_against_it(self):
        self.assertEqual(check([trade("FAKE11")], [self.fii()]), [])
        found = check([trade("FAKE11")], [self.fii(quantity=3, total=30)])
        self.assertEqual(found, [(DIFFERS, (2,), ("Qtde",))])


class OneTradeTest(unittest.TestCase):
    def test_cdb(self):
        self.assertEqual(check([cdb()], [cdb_row()]), [])

    def test_code_in_the_description_decides(self):
        rows = [cdb_row(description="CDB9OUTRO00"), cdb_row(description="CDB1TESTE00")]
        self.assertEqual(check([cdb()], rows), [(NO_NOTE, (2,), ())])

    def test_maturity_breaks_a_tie(self):
        rows = [cdb_row(ticker="BANCO FICTICIO Venc. 09/09/2032 111% CDI"), cdb_row()]
        self.assertEqual(check([cdb()], rows), [(NO_NOTE, (2,), ())])

    def test_units_convention(self):
        found = check([cdb(quantity=100, gross=100)], [cdb_row(quantity=1, price=100, total=100)])
        self.assertEqual(found, [(CONVENTION, (2,), ("Qtde",))])

    def test_other_issuer_is_reported(self):
        found = check([cdb(issuer="BANCO DIVERSO")], [cdb_row()])
        self.assertEqual(found, [(DIFFERS, (2,), ("Ticker",))])

    def test_different_cdb_is_not_swallowed(self):
        found = check([cdb(issuer="BANCO DIVERSO", gross=52)], [cdb_row()])
        self.assertEqual(sorted(found), sorted([(MISSING, (), ()), (NO_NOTE, (2,), ())]))

    def test_bond_one_cent_off(self):
        bond = trade(quantity="0.02", gross="20.01", **BOND)
        found = check([bond], [row(quantity="0.02", price="1000.33", total="20.00", **BOND_ROW)])
        self.assertEqual(found, [(DIFFERS, (2,), ("Preço total",))])

    def test_total_not_rounded_to_cents(self):
        bond = trade(quantity="0.02", gross="20.01", **BOND)
        found = check([bond], [row(quantity="0.02", price="1000.33", total="20.0066", **BOND_ROW)])
        self.assertEqual(found, [(SUB_CENT, (2,), ("Preço total",))])

    def test_bond_quantity_has_no_tolerance(self):
        bond = trade(quantity="0.02", gross=20, **BOND)
        found = check([bond], [row(quantity="0.03", price="1000.33", total=20, **BOND_ROW)])
        self.assertEqual(found, [(DIFFERS, (2,), ("Qtde",))])

    def test_same_fund_trade_on_a_note_and_a_statement(self):
        both = [
            trade(quantity="10.00", gross=20, source="note.pdf", **FUND_TRADE),
            trade(quantity="10.00345", gross=20, source="statement.pdf", **FUND_TRADE),
        ]
        self.assertEqual(check(both, [row(quantity="10.00345", **FUND_ROW)]), [])

    def test_two_equal_fund_trades_in_one_statement(self):
        both = [trade(quantity=10, gross=20, **FUND_TRADE) for _ in range(2)]
        self.assertEqual(check(both, [row(quantity=10, **FUND_ROW)]), [(MISSING, (), ())])


class LedgerTest(unittest.TestCase):
    def test_caixinha_is_not_covered(self):
        box = row("Caixinha Teste", category=RDB)
        ledger = read_ledger([box, box | {"Categoria": None}])
        self.assertEqual((ledger.rows, ledger.uncovered), ([], [2, 3]))

    def test_rows_that_cannot_be_checked(self):
        for column in ("Data", "Operação", "Ticker", "Categoria"):
            with self.subTest(column=column):
                self.assertEqual(check([], [row() | {column: None}]), [(INVALID, (2,), (column,))])

    def test_row_numbers_count_blank_rows(self):
        blank = dict.fromkeys(row())
        self.assertEqual(check([], [blank, row()]), [(NO_NOTE, (3,), ())])


if __name__ == "__main__":
    unittest.main()

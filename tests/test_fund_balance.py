"""Offline tests of the fund statement balance check, with synthetic data only."""

import unittest
from datetime import date
from decimal import Decimal

from ledger_fixtures import row, trade
from luiza_reports.ledger.categories import DI_FUND
from luiza_reports.notes.fund_balance import check_fund_balances, precise_price, price_on
from luiza_reports.notes.ledger import read_ledger
from luiza_reports.notes.types import FUND, SELL, WITHHOLDING, Note

NAME = "FUNDO TESTE REF DI"
JAN, FEB, MAR = date(2029, 1, 31), date(2029, 2, 28), date(2029, 3, 31)


def moved(day, quantity, price, side=1):
    gross = Decimal(quantity) * Decimal(price)
    return trade(NAME, quantity, gross, kind=FUND, side=side, day=day, price=Decimal(price))


def statement(*balances, trades=()):
    values = [(NAME, day, Decimal(value)) for day, value in balances]
    return Note("fund statement", ("statement",), "statement.pdf", list(trades), balances=values)


def ledger(*rows):
    return read_ledger([
        row("Fundo Teste Ref DI", quantity, price, Decimal(quantity) * Decimal(price),
            category=DI_FUND, day=day, operation="Compra" if Decimal(quantity) > 0 else "Venda")
        for day, quantity, price in rows
    ]).rows  # fmt: skip


def check(notes, rows):
    return [(found.day, found.columns) for found in check_fund_balances(notes, rows)]


# 100 quotas bought in January and 10 in February and March, at prices the movements give.
MOVES = [moved(JAN, 100, "2.00"), moved(FEB, 10, "2.02"), moved(MAR, 10, "2.04")]
ROWS = [(JAN, 100, "2.00"), (FEB, 10, "2.02"), (MAR, 10, "2.04")]


class FundBalanceTest(unittest.TestCase):
    def test_ledger_that_explains_every_balance(self):
        notes = [statement((JAN, "200.00"), (FEB, "222.20"), (MAR, "244.80"), trades=MOVES)]
        self.assertEqual(check(notes, ledger(*ROWS)), [])

    def test_missing_come_cotas_is_reported_once_in_its_month(self):
        # One quota taken at the end of February, and not in the ledger.
        notes = [statement((JAN, "200.00"), (FEB, "220.18"), (MAR, "242.76"), trades=MOVES)]
        self.assertEqual(check(notes, ledger(*ROWS)), [(FEB, ("Qtde",))])

    def test_come_cotas_in_the_ledger(self):
        notes = [statement((JAN, "200.00"), (FEB, "220.18"), (MAR, "242.76"), trades=MOVES)]
        self.assertEqual(check(notes, ledger(*ROWS, (FEB, -1, "2.02"))), [])

    def test_gap_from_before_the_first_statement(self):
        notes = [statement((FEB, "222.20"), (MAR, "244.80"), trades=MOVES)]
        found = check_fund_balances(notes, ledger((date(2028, 12, 1), 5, "1.98"), *ROWS))
        self.assertEqual([found.day for found in found], [FEB])
        self.assertIn("before the first statement", found[0].detail)

    def test_closed_fund_with_quotas_left(self):
        # No price after the closing day: a zero balance needs none.
        notes = [statement((JAN, "200.00"), (FEB, "0.00"), trades=MOVES[:1])]
        self.assertEqual(check(notes, ledger(ROWS[0], (date(2029, 2, 1), -90, "2.01"))), [(FEB, ("Qtde",))])
        self.assertEqual(check(notes, ledger(ROWS[0], (date(2029, 2, 1), -100, "2.01"))), [])

    def test_month_with_no_price_after_it_is_not_compared(self):
        notes = [statement((JAN, "200.00"), (FEB, "1.00"), trades=MOVES[:1])]
        self.assertEqual(check(notes, ledger(*ROWS[:1])), [])

    def test_rounding_within_the_tolerance(self):
        notes = [statement((JAN, "200.00"), (FEB, "222.40"), trades=MOVES)]
        self.assertEqual(check(notes, ledger(*ROWS)), [])

    def test_another_fund_is_not_counted(self):
        notes = [statement((JAN, "200.00"), trades=MOVES)]
        other = row("Outro Fundo DI", 50, 1, 50, category=DI_FUND, day=JAN)
        self.assertEqual(check(notes, ledger(*ROWS[:1]) + read_ledger([other]).rows), [])


class PriceTest(unittest.TestCase):
    def test_interpolated_at_a_constant_rate(self):
        prices = {date(2029, 1, 1): Decimal(1), date(2029, 1, 21): Decimal("1.21")}
        self.assertAlmostEqual(price_on(prices, date(2029, 1, 11)), Decimal("1.1"))
        self.assertIsNone(price_on(prices, date(2029, 2, 1)))

    def test_rounded_movements_give_no_price(self):
        small = trade(NAME, "2.76", "3.87", kind=FUND, side=WITHHOLDING)
        self.assertIsNone(precise_price(small))
        large = trade(NAME, "500.12345", "1000.25", kind=FUND, side=SELL)
        self.assertEqual(precise_price(large), Decimal("1000.25") / Decimal("500.12345"))

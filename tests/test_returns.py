"""Portfolio value and returns. Synthetic, hand-calculated."""

import unittest
from datetime import date
from decimal import Decimal

import ledger_fixtures as fake
from luiza_reports.ledger.events import Events, Exchange
from luiza_reports.ledger.model import build_ledger
from luiza_reports.market.cotahist import Quote
from luiza_reports.metrics.returns import (
    cdi_returns,
    checkpoints,
    contribution_days,
    ibovespa_returns,
    ipca_returns,
    month_end,
    portfolio_returns,
    start_of_month_returns,
)
from luiza_reports.valuation.accrual import Accrual
from luiza_reports.valuation.portfolio import NO_BOND_PRICE, NO_PRICE, NO_RECENT_PRICE, OVERSOLD, Portfolio

D = Decimal


class Prices:
    def __init__(self, closes):
        self.closes = closes  # {ticker: {day: close}}

    def close_on_or_before(self, ticker, day):
        found = [(d, c) for d, c in sorted(self.closes.get(ticker, {}).items()) if d <= day]
        return Quote(*found[-1]) if found else None


class Bonds:
    def price(self, name, day):
        return None


def portfolio(rows, closes):
    ledger = build_ledger(rows)
    assert not ledger.findings, ledger.findings
    accrual = Accrual({date(2029, 1, 2): D("0.05")}, {})
    return Portfolio(ledger.transactions, Events(), Prices(closes), Bonds(), accrual), ledger.transactions


def buy(ticker, quantity, day):
    return fake.row(ticker, quantity, 10, 10 * quantity, day=day)


class PortfolioTest(unittest.TestCase):
    def test_units_times_the_close_on_or_before(self):
        closes = {"AAA3": {date(2029, 1, 2): D(10), date(2029, 1, 5): D(12)}}
        book, _ = portfolio([buy("AAA3", 10, date(2029, 1, 2))], closes)
        snapshot = book.value_at(date(2029, 1, 7))
        self.assertEqual(snapshot.total, D(120))
        self.assertEqual(snapshot.excluded, [])

    def test_before_the_first_purchase_there_is_nothing(self):
        book, _ = portfolio([buy("AAA3", 10, date(2029, 1, 2))], {"AAA3": {date(2029, 1, 2): D(10)}})
        self.assertEqual(book.value_at(date(2029, 1, 1)).total, 0)

    def test_what_cannot_be_priced_is_left_out_with_the_reason(self):
        rows = [buy("AAA3", 1, date(2029, 1, 2)), buy("BBB3", 1, date(2029, 1, 2))]
        book, _ = portfolio(rows, {"BBB3": {date(2029, 1, 2): D(10)}})
        snapshot = book.value_at(date(2029, 1, 2))
        self.assertEqual([(e.ticker, e.reason) for e in snapshot.excluded], [("AAA3", NO_PRICE)])
        later = book.value_at(date(2029, 2, 20))
        self.assertEqual({(e.ticker, e.reason) for e in later.excluded}, {("AAA3", NO_PRICE), ("BBB3", NO_RECENT_PRICE)})
        self.assertEqual(later.total, 0)

    def test_a_ticker_received_in_an_exchange_is_valued_with_its_own_close(self):
        ledger = build_ledger([buy("OLD3", 3, date(2029, 1, 2))])
        events = Events(exchanges=[Exchange("OLD3", "NEW3", date(2029, 1, 8), D("1.5"))])
        closes = {"OLD3": {date(2029, 1, 5): D(10)}, "NEW3": {date(2029, 1, 8): D(7)}}
        accrual = Accrual({date(2029, 1, 2): D("0.05")}, {})
        book = Portfolio(ledger.transactions, events, Prices(closes), Bonds(), accrual)
        self.assertEqual(book.value_at(date(2029, 1, 5)).total, D(30))
        snapshot = book.value_at(date(2029, 1, 8))
        self.assertEqual([(p.ticker, p.category, p.value) for p in snapshot.positions], [("NEW3", "RV-Ações", D(28))])
        self.assertEqual(snapshot.excluded, [])

    def test_oversold_is_left_out(self):
        rows = [buy("AAA3", 1, date(2029, 1, 2)), fake.row("AAA3", -3, 10, -30, operation="Venda", day=date(2029, 1, 3))]
        book, _ = portfolio(rows, {"AAA3": {date(2029, 1, 2): D(10)}})
        self.assertEqual([e.reason for e in book.value_at(date(2029, 1, 4)).excluded], [OVERSOLD])

    def test_bond_without_price_is_left_out(self):
        row = fake.row("Tesouro IPCA+ 2035", 1, 100, 100, category="RF-NTN-B", day=date(2029, 1, 2))
        book, _ = portfolio([row], {})
        self.assertEqual([e.reason for e in book.value_at(date(2029, 1, 3)).excluded], [NO_BOND_PRICE])


class ReturnsTest(unittest.TestCase):
    JAN, FEB, MAR = date(2029, 1, 31), date(2029, 2, 28), date(2029, 3, 31)

    def test_month_ends_and_checkpoints(self):
        self.assertEqual(month_end(2028, 2), date(2028, 2, 29))
        self.assertEqual(month_end(2029, 12), date(2029, 12, 31))
        self.assertEqual(checkpoints(date(2029, 1, 15), date(2029, 3, 10)), [self.JAN, self.FEB, date(2029, 3, 10)])
        self.assertEqual(checkpoints(date(2029, 1, 15), self.MAR), [self.JAN, self.FEB, self.MAR])

    def test_contribution_is_the_first_transaction_of_each_month(self):
        rows = [buy("A3", 1, date(2029, 1, 9)), buy("A3", 1, date(2029, 1, 3)), buy("A3", 1, date(2029, 2, 6))]
        days = contribution_days(build_ledger(rows).transactions)
        self.assertEqual(days, {(2029, 1): date(2029, 1, 3), (2029, 2): date(2029, 2, 6)})

    def test_first_month_grows_from_the_first_contribution(self):
        rows = [buy("A3", 1, date(2029, 1, 3))]
        returns, start = portfolio_returns(lambda day: D(210), build_ledger(rows).transactions, [self.JAN])
        self.assertEqual(returns, [D(5)])
        self.assertEqual(start, date(2029, 1, 3))

    def test_later_months_remove_the_contribution_from_the_growth(self):
        # Jan: 200 -> 220 (+10%). Feb: flat at 220 until the contribution on the 1st, then 420 grows
        # to 441 (+5%). Total 1.10 * 1.00 * 1.05 = +15.5%.
        rows = [buy("A3", 1, date(2029, 1, 3)), buy("A3", 1, date(2029, 2, 1))]

        def value_at(day):
            if day < date(2029, 1, 3):
                return D(0)
            if day < date(2029, 2, 1):
                return D(220)
            return D(441) if day >= self.FEB else D(420)

        returns, _ = portfolio_returns(value_at, build_ledger(rows).transactions, [self.JAN, self.FEB])
        self.assertEqual(returns[0], D(10))
        self.assertAlmostEqual(float(returns[1]), 15.5, places=9)

    def test_a_contribution_made_mid_month_is_timed_by_the_ledger(self):
        # Month 2 starts at 200 -> 200. The contribution comes on the 15th, when the value was 220
        # (+10% before it); 420 after, ending at 462 (+10% after). Total month: 1.1 * 1.1.
        rows = [buy("A3", 1, date(2029, 1, 3)), buy("A3", 1, date(2029, 2, 15))]

        def value_at(day):
            if day < date(2029, 1, 3):
                return D(0)
            if day < date(2029, 1, 31):
                return D(200)
            if day < date(2029, 2, 15):
                return D(220) if day > date(2029, 2, 1) else D(200)
            return D(462)

        returns, _ = portfolio_returns(value_at, build_ledger(rows).transactions, [self.JAN, self.FEB])
        self.assertEqual(returns[0], D(0))
        self.assertAlmostEqual(float(returns[1]), 21.0, places=9)
        # Assuming the contribution on the 1st attributes 462-200 = 262 over 200: another answer.
        other = start_of_month_returns(value_at, [self.JAN, self.FEB])
        self.assertAlmostEqual(float(other[1]), 31.0, places=9)
        self.assertNotEqual(returns[1], other[1])

    def test_cdi_counts_the_days_after_the_start(self):
        cdi = {date(2029, 1, 3): D(1), date(2029, 1, 4): D(1), date(2029, 2, 1): D(2)}
        result = cdi_returns(cdi, date(2029, 1, 3), [self.JAN, self.FEB])
        self.assertAlmostEqual(float(result[0]), 1.0, places=9)
        self.assertAlmostEqual(float(result[1]), (1.01 * 1.02 - 1) * 100, places=9)

    def test_ibovespa_is_against_the_close_on_or_before_the_start(self):
        closes = {date(2029, 1, 2): D(100), date(2029, 1, 31): D(110), date(2029, 2, 28): D(90)}
        result = ibovespa_returns(closes, date(2029, 1, 3), [self.JAN, self.FEB])
        self.assertEqual(result, [D(10), D(-10)])

    def test_ipca_skips_the_start_month_and_never_estimates(self):
        ipca = {date(2029, 2, 1): D(1), date(2029, 3, 1): D(2)}
        days = [self.JAN, self.FEB, date(2029, 3, 10), self.MAR, date(2029, 4, 30)]
        result = ipca_returns(ipca, date(2029, 1, 3), days)
        self.assertEqual(set(result), {self.JAN, self.FEB, self.MAR})
        self.assertEqual(result[self.JAN], 0)
        self.assertAlmostEqual(float(result[self.FEB]), 1.0, places=9)
        self.assertAlmostEqual(float(result[self.MAR]), (1.01 * 1.02 - 1) * 100, places=9)


if __name__ == "__main__":
    unittest.main()

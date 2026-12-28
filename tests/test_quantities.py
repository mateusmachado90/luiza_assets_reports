"""Units held on a date, rebuilt from the ledger and the corporate events. Synthetic, hand-calculated."""

import unittest
from datetime import date
from decimal import Decimal

import ledger_fixtures as fake
from luiza_reports.ledger.events import Bonus, Events, Exchange, Split
from luiza_reports.ledger.model import build_ledger
from luiza_reports.ledger.quantities import build_holdings

D1, D2, D3, D4 = date(2029, 1, 2), date(2029, 2, 1), date(2029, 3, 1), date(2029, 4, 2)  # Business days.


def holdings(rows, splits=(), bonuses=(), exchanges=()):
    ledger = build_ledger(rows)
    assert not ledger.findings, ledger.findings
    events = Events(splits=list(splits), bonuses=list(bonuses), exchanges=list(exchanges))
    return build_holdings(ledger.transactions, events)


def buy(quantity, day, ticker="TEST3"):
    return fake.row(ticker, quantity, 10, 10 * quantity, day=day)


def sell(quantity, day, ticker="TEST3"):
    return fake.row(ticker, -quantity, 10, -10 * quantity, operation="Venda", day=day)


class UnitsTest(unittest.TestCase):
    def units(self, held, day, ticker="TEST3"):
        return held.units(ticker, day)

    def test_without_events_it_is_the_running_sum(self):
        held = holdings([buy(10, D1), buy(5, D2), sell(3, D3)])
        self.assertEqual([self.units(held, d) for d in (date(2029, 1, 1), D1, D2, D3)], [0, 10, 15, 12])

    def test_split_the_ledger_was_not_rewritten_for(self):
        split = Split("TEST3", D2, 1, 2, ledger_adjusted=False)
        held = holdings([buy(10, D1), buy(5, D3)], [split])
        self.assertEqual([self.units(held, d) for d in (D1, date(2029, 1, 31), D2, D3)], [10, 10, 20, 25])

    def test_split_the_ledger_was_rewritten_for(self):
        # Bought 10 before the split. The sheet says 20, as if the split had always been there.
        split = Split("TEST3", D2, 1, 2, ledger_adjusted=True)
        held = holdings([buy(20, D1), buy(5, D3)], [split])
        self.assertEqual([self.units(held, d) for d in (D1, date(2029, 1, 31), D2, D3)], [10, 10, 20, 25])

    def test_a_trade_on_the_ex_date_is_in_the_new_units(self):
        split = Split("TEST3", D2, 1, 2, ledger_adjusted=False)
        held = holdings([buy(10, D1), buy(3, D2)], [split])
        self.assertEqual(self.units(held, D2), 23)

    def test_reverse_split_keeps_whole_units(self):
        split = Split("TEST3", D2, 5, 1, ledger_adjusted=False)
        held = holdings([buy(12, D1)], [split])
        self.assertEqual([self.units(held, d) for d in (D1, D2)], [12, 2])  # 12 / 5 = 2.4: the 0.4 is paid in cash.

    def test_reverse_split_the_ledger_was_rewritten_for(self):
        split = Split("TEST3", D2, 5, 1, ledger_adjusted=True)
        held = holdings([buy(2, D1)], [split])  # Really bought 10.
        self.assertEqual([self.units(held, d) for d in (D1, D2)], [10, 2])

    def test_bonus_adds_whole_units_only(self):
        bonus = Bonus("TEST3", D2, Decimal("10"))
        self.assertEqual(self.units(holdings([buy(14, D1)], bonuses=[bonus]), D2), 15)  # 1.4 -> 1.
        self.assertEqual(self.units(holdings([buy(5, D1)], bonuses=[bonus]), D2), 5)  # 0.5 -> 0.

    def test_bonuses_compound_in_order(self):
        bonuses = [Bonus("TEST3", D2, Decimal("5")), Bonus("TEST3", D3, Decimal("10"))]
        held = holdings([buy(20, D1)], bonuses=bonuses)
        self.assertEqual([self.units(held, d) for d in (D1, D2, D3)], [20, 21, 23])  # 21 * 10% = 2.1 -> 2.

    def test_split_and_bonus_together(self):
        held = holdings([buy(10, D1)], [Split("TEST3", D2, 1, 3, ledger_adjusted=False)],
                        [Bonus("TEST3", D3, Decimal("20"))])
        self.assertEqual([self.units(held, d) for d in (D1, D2, D3)], [10, 30, 36])

    def test_sales_and_other_tickers(self):
        split = Split("AAAA3", D2, 1, 2, ledger_adjusted=False)
        held = holdings([buy(10, D1, "AAAA3"), buy(7, D1, "BBBB3"), sell(20, D3, "AAAA3")], [split])
        self.assertEqual(held.all_units(D2), {"AAAA3": 20, "BBBB3": 7})
        self.assertEqual(held.all_units(D3), {"BBBB3": 7})  # All 20 units of AAAA3 were sold.
        self.assertEqual(held.units("NOPE3", D3), 0)

    def test_events_of_a_ticker_never_held_or_before_the_first_trade_change_nothing(self):
        held = holdings([buy(10, D2)], [Split("OTHER3", D1, 1, 2, False), Split("TEST3", D1, 1, 2, False)],
                        [Bonus("TEST3", D1, Decimal("50")), Bonus("NEVER3", D2, Decimal("5"))])
        self.assertEqual(self.units(held, D2), 10)
        self.assertEqual(held.units("NEVER3", D3), 0)

    def test_oversold_positions_are_left_alone(self):
        split = Split("TEST3", D3, 1, 2, ledger_adjusted=False)
        ledger = build_ledger([buy(2, D1), sell(5, D2)])
        held = build_holdings(ledger.transactions, Events(splits=[split]))
        self.assertEqual(self.units(held, D3), -3)

    def test_a_ledger_quantity_that_cannot_come_from_the_split_is_reported(self):
        # 3 units "adjusted" for a 1:2 split would have been 1.5 units at the trade.
        split = Split("TEST3", D2, 1, 2, ledger_adjusted=True)
        held = holdings([buy(3, D1)], [split])
        self.assertEqual(held.fractions, [(2, "TEST3")])

    def test_cash_rows_without_quantity_are_ignored(self):
        rows = [fake.row("RESERVA", None, None, 200, category="RF-RDB")]
        self.assertEqual(holdings(rows).all_units(D3), {})

    def test_rows_of_one_day_keep_the_ledger_order(self):
        held = holdings([buy(10, D1), sell(4, D1), buy(1, D1)])
        self.assertEqual(self.units(held, D1), 7)


class ExchangeTest(unittest.TestCase):
    def test_units_move_to_the_new_ticker_whole_units_only(self):
        # 3 units at 1.5 are 4.5: the 0.5 is sold by the broker and paid in cash.
        held = holdings([buy(3, D1, "OLDX3")], exchanges=[Exchange("OLDX3", "NEWX3", D2, Decimal("1.5"))])
        self.assertEqual(held.all_units(D1), {"OLDX3": 3})
        self.assertEqual(held.all_units(D2), {"NEWX3": 4})
        self.assertEqual(held.origin("NEWX3"), "OLDX3")
        self.assertEqual(held.origin("OLDX3"), "OLDX3")

    def test_received_units_join_the_ones_bought(self):
        rows = [buy(3, D1, "OLDX3"), buy(2, D3, "NEWX3")]
        held = holdings(rows, exchanges=[Exchange("OLDX3", "NEWX3", D2, Decimal("1.5"))])
        self.assertEqual([held.units("NEWX3", d) for d in (D1, D2, D3)], [0, 4, 6])

    def test_an_entitlement_below_one_unit_closes_the_position(self):
        held = holdings([buy(1, D1, "OLDX3")], exchanges=[Exchange("OLDX3", "NEWX3", D2, Decimal("0.8"))])
        self.assertEqual(held.all_units(D2), {})
        self.assertNotIn("NEWX3", held.timelines)

    def test_conversions_chain_and_keep_the_first_ticker_as_origin(self):
        exchanges = [Exchange("AAAA6", "AAAA5", D2, Decimal(1)), Exchange("AAAA5", "AAAA3", D3, Decimal(1))]
        held = holdings([buy(14, D1, "AAAA6")], exchanges=exchanges)
        self.assertEqual([held.all_units(d) for d in (D1, D2, D3)], [{"AAAA6": 14}, {"AAAA5": 14}, {"AAAA3": 14}])
        self.assertEqual(held.origin("AAAA3"), "AAAA6")

    def test_events_before_the_exchange_count_and_later_ones_apply_to_the_new_ticker(self):
        bonuses = [Bonus("OLDX3", D2, Decimal("10")), Bonus("NEWX3", D4, Decimal("50"))]
        held = holdings([buy(10, D1, "OLDX3")], bonuses=bonuses, exchanges=[Exchange("OLDX3", "NEWX3", D3, Decimal(2))])
        self.assertEqual([held.units("NEWX3", d) for d in (D2, D3, D4)], [0, 22, 33])

    def test_an_exchange_of_a_ticker_never_held_or_oversold_changes_nothing(self):
        ledger = build_ledger([buy(2, D1, "OLDX3"), sell(5, D2, "OLDX3")])
        events = Events(exchanges=[Exchange("OLDX3", "NEWX3", D3, Decimal(2)), Exchange("NONE3", "NEWX3", D3, Decimal(2))])
        held = build_holdings(ledger.transactions, events)
        self.assertEqual(held.all_units(D3), {"OLDX3": -3})


if __name__ == "__main__":
    unittest.main()

"""Terms, accrual and values of CDB, Caixinha and Nu Reserva. Synthetic, hand-calculated."""

import unittest
from datetime import date
from decimal import Decimal

import ledger_fixtures as fake
from luiza_reports.ledger.categories import DI_FUND, RDB
from luiza_reports.ledger.model import build_ledger
from luiza_reports.valuation.accrual import Accrual, per_day
from luiza_reports.valuation.backtest import backtest, summarize
from luiza_reports.valuation.fixed_income import value_fixed_income
from luiza_reports.valuation.terms import CDI_PERCENT, CDI_PLUS, FIXED, IPCA_PLUS, Terms, TermsError, parse_terms

D = Decimal
JAN2, JAN3, JAN4, JAN5 = (date(2029, 1, n) for n in (2, 3, 4, 5))  # Tuesday to Friday.
CDI = {day: D(1) for day in (JAN2, JAN3, JAN4, JAN5)}  # 1% a day keeps the arithmetic exact.


def close(test, actual, expected, places=10):
    test.assertAlmostEqual(float(actual), float(expected), places=places)


class TermsTest(unittest.TestCase):
    def test_every_format_of_the_ledger(self):
        cases = {
            "Banco Teste Venc. 02/01/2031 125% CDI": (CDI_PERCENT, "125", date(2031, 1, 2)),
            "Banco Teste Venc. 02/01/2031 111,5% CDI": (CDI_PERCENT, "111.5", date(2031, 1, 2)),
            "Banco Teste Venc. 02/01/2031 CDI + 2,05% a.a.": (CDI_PLUS, "2.05", date(2031, 1, 2)),
            "Banco Teste Venc. 02/01/2031 IPCA+8,5%": (IPCA_PLUS, "8.5", date(2031, 1, 2)),
            "Banco Teste Venc. 02/01/2031 IPCA + 8,5%": (IPCA_PLUS, "8.5", date(2031, 1, 2)),
            "Banco Teste Venc. 02/01/2031 IPCA + 8%": (IPCA_PLUS, "8", date(2031, 1, 2)),
            "Banco Teste Venc. 02/01/2031 14,3%": (FIXED, "14.3", date(2031, 1, 2)),
            "Banco Teste Venc. 02/01/2031 15,88% a.a.": (FIXED, "15.88", date(2031, 1, 2)),
            "Banco Teste Venc. 02/01/2031 12,25% prefixado": (FIXED, "12.25", date(2031, 1, 2)),
            "Banco Teste Liquidez Diaria 100% CDI": (CDI_PERCENT, "100", None),
            "Caixinha Teste 100% CDI": (CDI_PERCENT, "100", None),
        }
        for text, (kind, rate, maturity) in cases.items():
            with self.subTest(text):
                self.assertEqual(parse_terms(text), Terms(kind, D(rate), maturity))

    def test_unknown_formats_fail_without_guessing(self):
        for text in ("Banco Teste Venc. 02/01/2031", "Banco Teste", "Banco Teste Venc. 02/01/2031 IPCA 8%",
                     "Banco Teste Venc. 02/01/2031 CDI 100%", "Banco Teste Venc. 31/02/2031 10%",
                     "Banco Teste Venc. 02/01/2031 abc% CDI", "Banco Teste Venc. 02/01/2031 10% CDI + 2%"):
            with self.subTest(text), self.assertRaises(TermsError) as caught:
                parse_terms(text)
            self.assertNotIn("Banco Teste", str(caught.exception))


class AccrualTest(unittest.TestCase):
    def test_percent_of_the_cdi(self):
        accrual = Accrual(CDI)
        self.assertEqual(accrual.factor(Terms(CDI_PERCENT, D(100), None), JAN2, JAN4), D("1.0201"))
        self.assertEqual(accrual.factor(Terms(CDI_PERCENT, D(120), None), JAN2, JAN4), D("1.012") ** 2)

    def test_accrual_starts_the_next_business_day(self):
        accrual = Accrual(CDI)
        terms = Terms(CDI_PERCENT, D(100), None)
        self.assertEqual(accrual.factor(terms, JAN2, JAN2), 1)
        self.assertEqual(accrual.factor(terms, JAN2, JAN3), D("1.01"))
        weekend = Accrual({**CDI, date(2029, 1, 8): D(1)})  # The Friday money earns on Monday only.
        self.assertEqual(weekend.factor(terms, JAN5, date(2029, 1, 7)), 1)
        self.assertEqual(weekend.factor(terms, JAN5, date(2029, 1, 8)), D("1.01"))

    def test_cdi_plus_and_fixed_rates_use_252_business_days(self):
        accrual = Accrual(CDI)
        close(self, accrual.factor(Terms(CDI_PLUS, D(10), None), JAN2, JAN4), D("1.0201") * D("1.1") ** (D(2) / 252))
        close(self, accrual.factor(Terms(FIXED, D(10), None), JAN2, JAN4), D("1.1") ** (D(2) / 252))
        close(self, per_day(10) ** 252, D("1.1"), places=12)

    def test_no_growth_after_the_last_cdi_day(self):
        accrual = Accrual(CDI)
        terms = Terms(CDI_PERCENT, D(100), None)
        self.assertEqual(accrual.factor(terms, JAN2, date(2029, 3, 1)), accrual.factor(terms, JAN2, JAN5))

    def february(self):
        days = [date(2029, 2, n) for n in range(1, 29) if date(2029, 2, n).weekday() < 5] + [date(2029, 3, 1)]
        return Accrual({day: D(1) for day in days}, {date(2029, 2, 1): D("0.5")})

    def test_ipca_spreads_the_month_over_its_business_days(self):
        accrual = self.february()
        close(self, accrual.factor(Terms(IPCA_PLUS, D(0), None), date(2029, 1, 31), date(2029, 2, 28)), D("1.005"), 12)
        close(self, accrual.factor(Terms(IPCA_PLUS, D(10), None), date(2029, 1, 31), date(2029, 2, 28)),
              D("1.005") * D("1.1") ** (D(20) / 252), 12)

    def test_a_month_without_ipca_is_estimated_and_flagged(self):
        accrual = self.february()
        terms = Terms(IPCA_PLUS, D(0), None)
        self.assertFalse(accrual.estimated(terms, date(2029, 1, 31), date(2029, 2, 28)))
        self.assertTrue(accrual.estimated(terms, date(2029, 1, 31), date(2029, 3, 1)))
        self.assertFalse(accrual.estimated(Terms(FIXED, D(10), None), date(2029, 1, 31), date(2029, 3, 1)))
        self.assertGreater(accrual.factor(terms, date(2029, 2, 28), date(2029, 3, 1)), 1)

    def test_a_gap_before_the_last_published_ipca_is_an_error(self):
        accrual = Accrual({date(2029, 1, 2): D(1), date(2029, 3, 1): D(1)}, {date(2029, 3, 1): D("0.5")})
        with self.assertRaises(ValueError):
            accrual.factor(Terms(IPCA_PLUS, D(0), None), date(2029, 1, 1), date(2029, 3, 1))

    def test_empty_cdi_is_refused(self):
        with self.assertRaises(ValueError):
            Accrual({})


def value(rows, day=JAN5):
    return value_fixed_income(build_ledger(rows).transactions, Accrual(CDI), day)


def cdb(day=JAN2, quantity=50, text="Banco Teste Venc. 02/01/2031 100% CDI", **other):
    return fake.cdb_row(ticker=text, quantity=quantity, total=quantity, day=day, **other)


def cdb_sale(quantity, day, price="1", text="Banco Teste Venc. 02/01/2031 100% CDI"):
    return fake.cdb_row(ticker=text, quantity=-quantity, price=price, total=-quantity * D(price), operation="Venda", day=day)


class CdbTest(unittest.TestCase):
    TICKER = "Banco Teste Venc. 02/01/2031 100% CDI"

    def test_value_grows_from_the_amount_paid(self):
        self.assertEqual(value([cdb()], JAN4).values[self.TICKER], D(50) * D("1.0201"))

    def test_purchase_price_per_unit_counts(self):
        row = fake.cdb_row(ticker=self.TICKER, quantity=5, price=10, total=50, day=JAN2)
        self.assertEqual(value([row], JAN3).values[self.TICKER], D(50) * D("1.01"))

    def test_sales_take_the_oldest_units_first(self):
        rows = [cdb(JAN2, 10), cdb(JAN3, 10), cdb_sale(10, JAN4)]
        self.assertEqual(value(rows, JAN4).values[self.TICKER], D(10) * D("1.01"))  # The January 3 lot is left.

    def test_a_sold_out_position_has_no_value(self):
        rows = [cdb(JAN2, 10), cdb_sale(10, JAN3)]
        self.assertNotIn(self.TICKER, value(rows).values)

    def test_after_maturity_the_value_stops_and_a_warning_says_why(self):
        text = "Banco Teste Venc. 03/01/2029 100% CDI"
        result = value([cdb(JAN2, 50, text)], JAN5)
        self.assertEqual(result.values[text], D(50) * D("1.01"))
        self.assertEqual([w.code for w in result.warnings], ["past-maturity"])

    def test_a_matured_and_redeemed_position_has_no_warning(self):
        text = "Banco Teste Venc. 03/01/2029 100% CDI"
        self.assertEqual(value([cdb(JAN2, 50, text), cdb_sale(50, JAN4, "1.01", text)]).warnings, [])

    def test_unknown_terms_are_listed_and_not_valued(self):
        row = cdb(text="Banco Teste Venc. 02/01/2031")
        result = value([row])
        self.assertEqual(result.values, {})
        self.assertEqual([(w.code, w.row) for w in result.warnings], [("unknown-terms", 2)])
        self.assertNotIn("Banco Teste", result.warnings[0].detail)

    def test_overselling_is_reported(self):
        result = value([cdb(JAN2, 10), cdb_sale(15, JAN3)])
        self.assertIn("oversold", [w.code for w in result.warnings])

    def test_ipca_positions_say_when_they_used_an_estimate(self):
        text = "Banco Teste Venc. 02/01/2031 IPCA + 5%"
        days = [JAN2, JAN3]
        accrual = Accrual({day: D(1) for day in days}, {date(2028, 12, 1): D("0.4"), date(2028, 11, 1): D("0.3")})
        ledger = build_ledger([cdb(JAN2, 50, text)])
        result = value_fixed_income(ledger.transactions, accrual, JAN3)
        self.assertEqual(result.estimated_ipca, {text})


class ReserveTest(unittest.TestCase):
    def test_caixinha_accrues_every_deposit_and_withdrawal(self):
        deposit = lambda day, total: fake.row("Caixinha Teste 100% CDI", None, None, total, category=RDB, day=day)  # noqa: E731
        rows = [deposit(JAN2, 100), deposit(JAN3, 100)]
        self.assertEqual(value(rows, JAN4).values["Caixinha Teste 100% CDI"], D(100) * D("1.0201") + D(100) * D("1.01"))
        withdrawal = fake.row("Caixinha Teste 100% CDI", None, None, -50, category=RDB, operation="Venda", day=JAN4)
        self.assertEqual(value([*rows, withdrawal], JAN5).values["Caixinha Teste 100% CDI"],
                         D(100) * D("1.030301") + D(100) * D("1.0201") - D(50) * D("1.01"))

    def test_a_balance_below_zero_is_zero_with_a_warning(self):
        rows = [fake.row("Caixinha Teste 100% CDI", None, None, 10, category=RDB, day=JAN2),
                fake.row("Caixinha Teste 100% CDI", None, None, -50, category=RDB, operation="Venda", day=JAN3)]
        result = value(rows)
        self.assertEqual(result.values, {})
        self.assertEqual([w.code for w in result.warnings], ["negative-balance"])

    def test_nu_reserva_is_the_quotas_at_the_last_known_price_grown_by_the_cdi(self):
        rows = [fake.row("Fundo Teste", 10, 2, 20, category=DI_FUND, day=JAN2),
                fake.row("Fundo Teste", 10, D("2.02"), D("20.2"), category=DI_FUND, day=JAN3)]
        close(self, value(rows, JAN5).values["Fundo Teste"], D(20) * D("2.02") * D("1.0201"))

    def test_a_fund_with_no_quotas_has_no_value(self):
        rows = [fake.row("Fundo Teste", 10, 2, 20, category=DI_FUND, day=JAN2),
                fake.row("Fundo Teste", -10, 2, -20, category=DI_FUND, operation="Venda", day=JAN3)]
        self.assertEqual(value(rows).values, {})

    def test_values_only_count_transactions_up_to_the_day(self):
        rows = [cdb(JAN2), cdb(JAN4, 50, "Banco Other Venc. 02/01/2031 100% CDI")]
        self.assertEqual(set(value(rows, JAN3).values), {"Banco Teste Venc. 02/01/2031 100% CDI"})

    def test_total_and_data_date(self):
        result = value([cdb()], date(2029, 3, 1))
        self.assertEqual(result.data_date, JAN5)
        self.assertEqual(result.total, D(50) * D("1.01") ** 3)


class BacktestTest(unittest.TestCase):
    def test_a_sale_at_the_estimated_price_has_no_error(self):
        rows = [cdb(JAN2, 10), cdb_sale(10, JAN4, "1.0201")]
        [check] = backtest(build_ledger(rows).transactions, Accrual(CDI))
        self.assertEqual((check.kind, check.row, check.error), ("cdb-sale", 3, 0))

    def test_error_is_the_estimate_over_the_actual_price(self):
        rows = [cdb(JAN2, 10), cdb_sale(10, JAN4, "1.0")]
        [check] = backtest(build_ledger(rows).transactions, Accrual(CDI))
        self.assertEqual(check.error, D("0.0201"))

    def test_partial_sales_of_two_lots(self):
        rows = [cdb(JAN2, 10), cdb(JAN3, 10), cdb_sale(15, JAN4, "1.02")]
        [check] = backtest(build_ledger(rows).transactions, Accrual(CDI))
        estimated = (D(10) * D("1.0201") + D(5) * D("1.01")) / 15
        close(self, check.estimated, estimated)

    def test_oversold_and_priceless_sales_are_skipped(self):
        self.assertEqual(backtest(build_ledger([cdb(JAN2, 10), cdb_sale(15, JAN3)]).transactions, Accrual(CDI)), [])

    def test_quota_price_between_trades(self):
        rows = [fake.row("Fundo Teste", 10, 2, 20, category=DI_FUND, day=JAN2),
                fake.row("Fundo Teste", 10, D("2.0402"), D("20.402"), category=DI_FUND, day=JAN4)]
        [check] = backtest(build_ledger(rows).transactions, Accrual(CDI))
        self.assertEqual((check.kind, check.estimated, check.actual), ("fund-quota", D(2) * D("1.0201"), D("2.0402")))

    def test_summary(self):
        self.assertIsNone(summarize([]))
        rows = [cdb(JAN2, 10), cdb_sale(10, JAN4, "1.0201")]
        count, median, p90, worst = summarize(backtest(build_ledger(rows).transactions, Accrual(CDI)))
        self.assertEqual((count, median, p90, worst), (1, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()

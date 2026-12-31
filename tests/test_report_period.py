"""The period and the daily points of the return chart (#85). Synthetic, hand-calculated."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import ledger_fixtures as fake
from luiza_reports.cli import report
from luiza_reports.cli.report import resolve_period
from luiza_reports.ledger.events import Events
from luiza_reports.ledger.model import build_ledger
from luiza_reports.market.cotahist import Quote
from luiza_reports.metrics.returns import (
    cash_moves,
    checkpoints,
    daily_points,
    portfolio_returns,
    start_of_month_returns,
)
from luiza_reports.sources.sheet import LedgerError

D = Decimal
FIRST, LAST = date(2029, 1, 3), date(2029, 4, 18)
WEEKDAYS = [d for n in range(120) if (d := date(2029, 1, 1) + timedelta(days=n)).weekday() < 5 and d <= LAST]


def trade(quantity, price, day):
    operation = "Compra" if quantity > 0 else "Venda"
    return fake.row("AAA3", quantity, price, quantity * price, operation=operation, day=day)


def close(day):
    """10 in January and February, then a fall to 8 on March 15 that is over by March 20."""
    if day < date(2029, 3, 1):
        return D(10)
    return D(8) if date(2029, 3, 15) <= day < date(2029, 3, 20) else D(11)


ROWS = [
    trade(20, 10, FIRST),
    trade(20, 10, date(2029, 2, 5)),
    trade(20, 10, date(2029, 3, 1)),  # Bought at 10 and closed at 11.
    trade(-12, 11, date(2029, 3, 22)),  # Sold, and bought back 5 days later.
    trade(12, 11, date(2029, 3, 27)),
]


class PeriodTest(unittest.TestCase):
    def resolve(self, start=None, end=None):
        return resolve_period(start, end, FIRST, LAST)

    def test_without_dates_it_is_the_whole_history(self):
        period = self.resolve()
        self.assertEqual((period.since, period.last, period.base), (FIRST, LAST, None))
        self.assertEqual((period.suffix, period.text, period.notices), ("", None, []))

    def test_both_months_are_included(self):
        period = self.resolve((2029, 2), (2029, 3))
        self.assertEqual((period.since, period.last), (date(2029, 2, 1), date(2029, 3, 31)))
        self.assertEqual(period.base, date(2029, 1, 31))
        self.assertEqual((period.suffix, period.text), ("-2029-02-to-2029-03", "fev/2029 a mar/2029"))

    def test_one_date_only(self):
        self.assertEqual(self.resolve(start=(2029, 3)).suffix, "-2029-03-to-2029-04")
        self.assertEqual(self.resolve(end=(2029, 2)).suffix, "-2029-01-to-2029-02")

    def test_a_single_month(self):
        self.assertEqual(self.resolve((2029, 3), (2029, 3)).text, "mar/2029")

    def test_the_first_month_starts_at_the_first_contribution(self):
        period = self.resolve(start=(2029, 1))
        self.assertEqual((period.since, period.base, period.notices), (FIRST, None, []))

    def test_months_out_of_the_data_are_cut_with_a_notice(self):
        period = self.resolve((2028, 5), (2029, 9))
        self.assertEqual((period.since, period.last, period.base), (FIRST, LAST, None))
        self.assertEqual(len(period.notices), 2)

    def test_the_default_is_daily_up_to_twelve_months(self):
        def default(start, end):
            return resolve_period(start, end, date(2026, 5, 4), date(2029, 12, 14)).resolution

        self.assertEqual(default((2028, 1), (2028, 12)), "daily")  # A leap year too.
        self.assertEqual(default((2028, 7), (2029, 6)), "daily")
        self.assertEqual(default((2028, 1), (2029, 1)), "monthly")
        self.assertEqual(default((2029, 1), None), "daily")
        self.assertEqual(default((2029, 1), (2031, 12)), "daily")  # What counts is the period after the cut.
        self.assertEqual(default(None, None), "monthly")

    def test_a_period_without_data_is_an_error(self):
        for start, end in (((2029, 5), None), (None, (2028, 12))):
            with self.subTest(start=start, end=end), self.assertRaises(LedgerError):
                self.resolve(start, end)


class BaseTest(unittest.TestCase):
    """Values at the end of a day: 10000 on Mar 31, 10100 on Apr 4, then R$ 200 on the 5th, 10506 on Apr 30."""

    MAR, APR, MAY = date(2029, 3, 31), date(2029, 4, 30), date(2029, 5, 31)

    def setUp(self):
        rows = [trade(1, 10, date(2029, 1, 3)), trade(1, 10, date(2029, 4, 5)), trade(1, 10, date(2029, 4, 20))]
        self.transactions = build_ledger(rows).transactions

    @staticmethod
    def value_at(day):
        steps = [(date(2029, 4, 4), 10100), (date(2029, 4, 5), 10300), (date(2029, 4, 9), 10403), (date(2029, 4, 30), 10506)]
        return D(max([value for when, value in steps if when <= day], default=10000))

    def test_it_starts_from_the_value_and_not_from_the_contribution(self):
        returns, start = portfolio_returns(self.value_at, self.transactions, [self.APR], base=self.MAR)
        self.assertAlmostEqual(float(returns[0]), 3.02, places=9)  # 1.01 * 1.02.
        self.assertEqual(start, self.MAR)

    def test_daily_points_count_the_contribution_once(self):
        days = daily_points([date(2029, 4, n) for n in range(2, 30)], self.MAR, [self.APR])
        returns, _ = portfolio_returns(self.value_at, self.transactions, days, base=self.MAR)
        by_day = dict(zip(days, map(float, returns)))
        self.assertAlmostEqual(by_day[date(2029, 4, 4)], 1.0, places=9)
        self.assertAlmostEqual(by_day[date(2029, 4, 5)], 1.0, places=9)
        self.assertAlmostEqual(by_day[date(2029, 4, 9)], (1.01 * 1.01 - 1) * 100, places=9)
        self.assertAlmostEqual(by_day[self.APR], 3.02, places=9)

    def test_a_month_without_transactions_is_the_plain_growth(self):
        returns, _ = portfolio_returns(self.value_at, self.transactions, [self.MAY], base=self.APR)
        self.assertEqual(returns, [D(0)])

    def test_the_first_of_month_rule_uses_the_same_base(self):
        returns = start_of_month_returns(self.value_at, [self.APR], base=self.MAR)
        self.assertAlmostEqual(float(returns[0]), 3.06, places=9)  # (10506 - 200) / 10000.


class CashMovesTest(unittest.TestCase):
    def moves(self, rows, since=FIRST):
        found = cash_moves(lambda day: D(1000), build_ledger(rows).transactions, since, LAST)
        return [(m.day, m.amount) for m in found]

    def test_sales_and_later_purchases_are_listed(self):
        rows = [trade(20, 10, date(2029, 2, 1)), trade(-5, 10, date(2029, 2, 8)), trade(5, 10, date(2029, 2, 12))]
        self.assertEqual(self.moves(rows), [(date(2029, 2, 8), D(-50)), (date(2029, 2, 12), D(50))])

    def test_a_split_contribution_is_listed_and_a_whole_one_is_not(self):
        rows = [trade(12, 10, date(2029, 2, 1)), trade(8, 10, date(2029, 2, 2)), trade(20, 10, date(2029, 3, 1))]
        self.assertEqual(self.moves(rows), [(date(2029, 2, 1), D(-80)), (date(2029, 2, 2), D(80))])

    def test_small_moves_and_same_day_swaps_are_not(self):
        day = date(2029, 2, 8)
        rows = [trade(20, 10, date(2029, 2, 1)), trade(-9, 10, day), trade(9, 10, day), trade(1, 5, date(2029, 2, 9))]
        self.assertEqual(self.moves(rows), [])  # R$ 5 is exactly 0.5%, and the limit is above it.

    def test_only_the_period(self):
        rows = [trade(20, 10, date(2029, 2, 1)), trade(-5, 10, date(2029, 2, 8))]
        self.assertEqual(self.moves(rows, since=date(2029, 3, 1)), [])


class ReportCommandTest(unittest.TestCase):
    """The real command on a synthetic ledger and market. Only the sources and the drawing are replaced."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        daily = SimpleNamespace(values={d: D("0.05") for d in WEEKDAYS}, last_date=LAST)
        ibovespa = SimpleNamespace(values={d: D(1000 + n) for n, d in enumerate(WEEKDAYS)}, last_date=LAST)
        ipca = SimpleNamespace(values={date(2029, m, 1): D(1) for m in (1, 2, 3)}, last_date=date(2029, 3, 1))
        prices = SimpleNamespace(last_date=lambda: LAST, close_on_or_before=lambda ticker, day: Quote(day, close(day)))
        for started in (
            patch.dict(os.environ, {"LUIZA_SHEET_URL": "synthetic"}),
            patch.object(report, "OUTPUT", self.output),
            patch.object(report, "read_sheet", return_value=ROWS),
            patch.object(report, "load_events", return_value=Events()),
            patch.object(report, "load_prices", return_value=prices),
            patch.object(report, "load_tesouro", return_value=SimpleNamespace(last_date=LAST)),
            patch.object(report, "load_cdi", return_value=daily),
            patch.object(report, "load_ibovespa", return_value=ibovespa),
            patch.object(report, "load_ipca", return_value=ipca),
            patch.object(report, "load_balances", return_value=(None, "none")),
        ):
            started.start()
            self.addCleanup(started.stop)

    def run_report(self, *argv):
        output = io.StringIO()
        with (
            patch.object(report, "allocation_pie") as self.pie,
            patch.object(report, "returns_line") as self.line,
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            status = report.main(list(argv))
        return status, output.getvalue()

    def series(self):
        return {name: dict(zip(dates, values)) for name, dates, values in self.line.call_args.args[1]}

    def test_a_plain_monthly_run_has_the_usual_names(self):
        status, output = self.run_report("--monthly")
        self.assertEqual(status, 0, output)
        self.assertEqual(self.line.call_args.args[0].name, "returns-vs-benchmarks.png")
        self.assertEqual(self.pie.call_args.args[0].name, "pie-allocation.png")
        self.assertTrue((self.output / "report-details.md").exists())
        self.assertIsNone(self.line.call_args.args[4])
        self.assertEqual(list(self.series()["Carteira"]), [FIRST, *checkpoints(FIRST, LAST)])
        self.assertNotIn("Period:", output)

    def test_given_prices_are_used_and_not_loaded_again(self):
        self.run_report("--monthly")
        expected, prices = self.series(), report.load_prices.return_value
        self.assertEqual(report.load_prices.call_count, 1)
        args = SimpleNamespace(report=None, start=None, end=None, resolution="monthly")
        with (
            patch.object(report, "allocation_pie"),
            patch.object(report, "returns_line") as self.line,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(report.run(args, ROWS, (None, "none"), prices), report.OK)
        self.assertEqual(report.load_prices.call_count, 1)
        self.assertEqual(self.series(), expected)

    def test_every_line_starts_at_zero_on_the_same_day(self):
        status, output = self.run_report("--start", "2029-02", "--end", "2029-03", "--monthly")
        self.assertEqual(status, 0, output)
        series = self.series()
        self.assertEqual(set(series), {"Carteira", "CDI", "Ibovespa", "IPCA"})
        for line in series.values():
            self.assertEqual(list(line), [date(2029, 1, 31), date(2029, 2, 28), date(2029, 3, 31)])
            self.assertEqual(line[date(2029, 1, 31)], 0)
        self.assertAlmostEqual(series["IPCA"][date(2029, 3, 31)], 2.01, places=9)  # February and March, whole.
        self.assertAlmostEqual(series["Carteira"][date(2029, 3, 31)], 10.0, places=9)  # 400 + 200 became 660.

    def test_a_period_is_the_same_stretch_of_the_whole_history(self):
        self.run_report()
        whole = self.series()
        self.run_report("--start", "2029-03")
        for name, line in self.series().items():
            before = 1 + whole[name][date(2029, 2, 28)] / 100
            for day, value in line.items():
                self.assertAlmostEqual((1 + value / 100) * before, 1 + whole[name][day] / 100, places=9, msg=(name, day))

    def test_the_pie_and_the_names_follow_the_period(self):
        _, output = self.run_report("--start", "2029-02", "--end", "2029-02")
        self.assertEqual(self.pie.call_args.args[0].name, "pie-allocation-2029-02-to-2029-02.png")
        self.assertEqual(self.pie.call_args.args[2:4], (D(400), "28 de fevereiro de 2029"))
        self.assertEqual(self.line.call_args.args[4], "fev/2029")
        self.assertEqual([p.name for p in self.output.iterdir()], ["report-details-2029-02-to-2029-02-daily.md"])
        self.assertIn("Period:              2029-02-01 to 2029-02-28", output)

    def test_ipca_is_left_out_when_no_month_is_published(self):
        self.run_report("--start", "2029-04")
        self.assertNotIn("IPCA", self.series())
        self.assertIn("sem IPCA divulgado para o período", self.line.call_args.args[3])

    def test_daily_shows_the_fall_and_meets_the_monthly_line(self):
        self.run_report("--monthly")
        monthly = self.series()
        _, output = self.run_report("--daily")
        daily = self.series()
        self.assertEqual(self.line.call_args.args[0].name, "returns-vs-benchmarks-daily.png")
        for name, line in monthly.items():
            for day, value in line.items():
                self.assertAlmostEqual(daily[name][day], value, places=9, msg=(name, day))
        self.assertAlmostEqual(daily["Carteira"][date(2029, 3, 15)], -20.0, places=9)  # 600 became 480.
        self.assertEqual(len(daily["IPCA"]), len(monthly["IPCA"]))
        self.assertIn("Money in transit:    2 days", output)

    def test_the_default_points_and_the_explicit_ones(self):
        def points(*argv):
            _, output = self.run_report(*argv)
            return self.line.call_args.args[0].name, len(self.series()["Carteira"]) > 10, output

        name, daily, output = points("--start", "2029-02")
        self.assertEqual((name, daily), ("returns-vs-benchmarks-2029-02-to-2029-04-daily.png", True))
        self.assertIn("Chart points:        daily (default for this period)", output)
        name, daily, output = points("--start", "2029-02", "--monthly")
        self.assertEqual((name, daily), ("returns-vs-benchmarks-2029-02-to-2029-04.png", False))
        self.assertNotIn("Money in transit", output)
        with patch.object(report, "DAILY_MONTHS", 2):  # As if the period were too long.
            self.assertFalse(points("--start", "2029-02")[1])
            self.assertTrue(points("--start", "2029-02", "--daily")[1])
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            report.main(["--daily", "--monthly"])

    def test_money_in_transit_is_private(self):
        _, output = self.run_report("--start", "2029-03", "--end", "2029-03", "--daily")
        details = (self.output / "report-details-2029-03-to-2029-03-daily.md").read_text(encoding="utf-8")
        self.assertIn("- 2029-03-22: R$ -132.00, -20.00% (rows 5)", details)
        self.assertIn("- 2029-03-27: R$ +132.00", details)
        self.assertNotIn("132", output)

    def test_bad_periods_draw_nothing(self):
        for argv in (["--start", "2029-03", "--end", "2029-02"], ["--start", "2029-05"], ["--end", "2028-12"]):
            with self.subTest(argv):
                status, output = self.run_report(*argv)
                self.assertEqual(status, report.FAILED)
                self.assertIn("Error: ", output)
                self.line.assert_not_called()
        with self.assertRaises(SystemExit) as stopped, redirect_stderr(io.StringIO()):
            report.main(["--start", "2029-03-10"])
        self.assertEqual(stopped.exception.code, report.FAILED)


if __name__ == "__main__":
    unittest.main()

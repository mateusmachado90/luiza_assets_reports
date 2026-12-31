"""The monthly routine: order of the steps, what stops it, and what it shares between them. Synthetic data only."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import notes_fixtures as fake
from ledger_fixtures import row
from luiza_reports.cli import (
    check_events,
    check_fixed_income,
    check_ledger,
    check_notes,
    check_prices,
    monthly_post,
    post_contribution,
    report,
)
from luiza_reports.sources.sheet import LedgerError

ROWS = [row("SECRET3", 2, 10, 20)]
STATEMENTS = ("synthetic balances", None)
PRICES = "synthetic price book"
SHARED = {"check-notes": STATEMENTS, "check-prices": PRICES}  # What a step returns besides its status.
STEPS = [
    ("check-ledger", check_ledger, "run"),
    ("check-notes", check_notes, "check"),
    ("check-events", check_events, "run"),
    ("check-prices", check_prices, "run_and_share"),
    ("check-fixed-income", check_fixed_income, "run"),
    ("report", report, "run"),
    ("post-contribution", post_contribution, "run"),
]


class RoutineTest(unittest.TestCase):
    """Every step is replaced by a fake that records its call and returns a chosen exit status."""

    def run_routine(self, *argv, statuses=None, errors=None):
        statuses, errors = statuses or {}, errors or {}
        self.calls = []

        def fake_step(name):
            def step(args, rows, *rest):
                self.calls.append((name, args, rows, rest))
                if name in errors:
                    raise errors[name]
                status = statuses.get(name, 0)
                return (status, SHARED[name]) if name in SHARED else status
            return step

        output = io.StringIO()
        with (
            patch.dict(os.environ, {"LUIZA_SHEET_URL": "synthetic"}),
            patch.object(monthly_post, "read_sheet", return_value=ROWS) as read_sheet,
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            patches = [patch.object(module, attribute, fake_step(name)) for name, module, attribute in STEPS]
            for started in patches:
                started.start()
            try:
                status = monthly_post.main(list(argv))
            finally:
                for started in patches:
                    started.stop()
        self.sheet_reads = read_sheet.call_count
        return status, output.getvalue()

    def called(self):
        return [name for name, *_ in self.calls]

    def test_every_step_runs_in_order_on_one_reading_of_the_sheet(self):
        status, output = self.run_routine()
        self.assertEqual(status, monthly_post.OK)
        self.assertEqual(self.called(), [name for name, _, _ in STEPS])
        self.assertEqual(self.sheet_reads, 1)
        self.assertTrue(all(rows is ROWS for _, _, rows, _ in self.calls))
        self.assertIn("== Summary ==", output)

    def test_the_statements_of_check_notes_are_reused(self):
        self.run_routine()
        rest = {name: rest for name, _, _, rest in self.calls}
        self.assertEqual(rest["check-fixed-income"], (STATEMENTS,))
        self.assertEqual(rest["report"][0], STATEMENTS)

    def test_the_prices_of_check_prices_are_reused(self):
        def given(*argv, **options):
            self.run_routine(*argv, **options)
            return next(rest for name, _, _, rest in self.calls if name == "report")[1]

        self.assertEqual(given(), PRICES)
        self.assertEqual(given(statuses={"check-prices": 1}), PRICES)  # Findings don't make them unusable.
        self.assertIsNone(given("--skip-prices"))  # Then report loads them itself.
        self.assertIsNone(given(errors={"check-prices": ValueError()}))

    def test_the_month_reaches_the_post(self):
        self.run_routine("--month", "2029-03")
        args = {name: args for name, args, _, _ in self.calls}
        self.assertEqual(args["post-contribution"].month, (2029, 3))
        self.assertIsNone(args["report"].report)  # Every step writes its usual private report.
        self.assertEqual((args["report"].start, args["report"].end, args["report"].resolution), (None, None, "monthly"))

    def test_a_failed_prerequisite_draws_no_image(self):
        for name in ("check-notes", "check-events"):
            with self.subTest(name):
                status, output = self.run_routine(statuses={name: 2})
                self.assertEqual(status, monthly_post.FAILED)
                self.assertNotIn("report", self.called())
                self.assertNotIn("post-contribution", self.called())
                self.assertIn("check-fixed-income", self.called())  # The other checks still run.
                self.assertIn(f"No image was drawn: {name} must pass first", output)

    def test_ledger_errors_stop_everything(self):
        status, output = self.run_routine(statuses={"check-ledger": 2})
        self.assertEqual(status, monthly_post.FAILED)
        self.assertEqual(self.called(), ["check-ledger"])
        self.assertRegex(output, r"check-notes +not run")

    def test_warnings_still_draw_the_images(self):
        status, output = self.run_routine(statuses={"check-notes": 1, "check-events": 1})
        self.assertEqual(status, monthly_post.WARNINGS)
        self.assertIn("post-contribution", self.called())
        self.assertRegex(output, r"check-events +events missing +output/events-check.md")

    def test_prices_and_fixed_income_never_stop_the_images(self):
        status, output = self.run_routine(statuses={"check-prices": 2, "check-fixed-income": 2})
        self.assertEqual(status, monthly_post.FAILED)
        self.assertIn("post-contribution", self.called())
        self.assertRegex(output, r"check-prices +FAILED\n")  # No report path: it may not have been written.

    def test_strict_stops_on_warnings(self):
        status, output = self.run_routine("--strict", statuses={"check-prices": 1})
        self.assertEqual(status, monthly_post.FAILED)
        self.assertNotIn("report", self.called())
        self.assertIn("check-prices must pass first", output)

    def test_skip_prices(self):
        status, output = self.run_routine("--skip-prices")
        self.assertEqual(status, monthly_post.OK)
        self.assertNotIn("check-prices", self.called())
        self.assertRegex(output, r"check-prices +skipped")

    def test_an_unexpected_error_shows_no_values(self):
        status, output = self.run_routine(errors={"report": ValueError("SECRET3 R$ 1.234,56")})
        self.assertEqual(status, monthly_post.FAILED)
        self.assertNotIn("SECRET3", output)
        self.assertIn("unexpected failure (ValueError)", output)
        self.assertIn("post-contribution", self.called())  # One image failing doesn't stop the other.

    def test_a_known_error_is_shown(self):
        status, output = self.run_routine(errors={"check-events": LedgerError("The ledger has errors.")})
        self.assertEqual(status, monthly_post.FAILED)
        self.assertIn("Error: The ledger has errors.", output)
        self.assertNotIn("report", self.called())

    def test_no_sheet_url(self):
        output = io.StringIO()
        with redirect_stderr(output):
            self.assertEqual(monthly_post.main([]), monthly_post.FAILED)
        self.assertIn("LUIZA_SHEET_URL", output.getvalue())


class NotesStepTest(unittest.TestCase):
    """check-notes itself, given the rows: it must not read the sheet again, and it returns the statements."""

    def test_given_rows_are_used_and_no_statement_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            notes = Path(temporary, "notes")
            notes.mkdir()
            (notes / "note.pdf").write_bytes(fake.make_pdf(fake.equity()))
            environment = {"LUIZA_NOTES_DIR": str(notes), "XDG_CONFIG_HOME": str(Path(temporary, "config"))}
            args = type("Args", (), {"report": str(Path(temporary, "out", "notes.md")), "notes_only": False})()
            rows = [row("TEST3", 2, 10, "20.01", settlement="0.01"), row("FAKE11", 1, 10, 10, category="RV-FII")]
            with (
                patch.dict(os.environ, environment),
                patch.object(check_notes, "read_sheet", side_effect=AssertionError("read the sheet again")),
                redirect_stdout(io.StringIO()),
            ):
                status, statements = check_notes.check(args, rows)
        self.assertEqual(status, check_notes.OK)
        self.assertEqual(statements, (None, "no statement in the notes folder"))


if __name__ == "__main__":
    unittest.main()

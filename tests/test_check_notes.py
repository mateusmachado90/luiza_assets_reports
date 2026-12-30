"""End-to-end tests of the command, from generated PDFs to the report."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import notes_fixtures as fake
from ledger_fixtures import row
from luiza_reports.cli import check_notes as check_notes
from luiza_reports.notes.files import NoteFile
from luiza_reports.notes.report import default_report_path, report_destination
from luiza_reports.paths import REPO
from luiza_reports.sources.sheet import LedgerError

MATCHING = [
    row("TEST3", 2, 10, "20.01", settlement="0.01"),
    row("FAKE11", 1, 10, 10, category="RV-FII"),
]


class CommandTest(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        # The owner's real settings must never be used by these tests.
        for name in ("LUIZA_NOTES_DRIVE_URL", "LUIZA_NOTES_DIR", "LUIZA_SHEET_URL"):
            os.environ.pop(name, None)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.notes = Path(temporary.name, "notes")
        self.notes.mkdir()
        (self.notes / "PRIVATE-NAME.pdf").write_bytes(fake.make_pdf(fake.equity()))
        self.report = Path(temporary.name, "state", "report.md")
        self.env = {
            "LUIZA_NOTES_DIR": str(self.notes),
            "LUIZA_SHEET_URL": "synthetic",
            "XDG_CONFIG_HOME": str(Path(temporary.name, "config")),  # Never the owner's own.
        }

    def run_command(self, rows=MATCHING, *args, error=None):
        output = io.StringIO()
        with (
            patch.dict(os.environ, self.env),
            patch.object(check_notes, "read_sheet", return_value=rows, side_effect=error),
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            status = check_notes.main(["--report", str(self.report), *args])
        return status, output.getvalue()

    def test_nothing_to_report(self):
        self.assertEqual(self.run_command()[0], 0)

    def test_findings_keep_values_out_of_the_terminal(self):
        status, output = self.run_command([row("ZZZZ3", 7, "12.34", "86.38")])
        self.assertEqual(status, 1)
        for private in ("ZZZZ3", "TEST3", "FAKE11", "12.34", "86.38", "PRIVATE-NAME", str(self.notes)):
            self.assertNotIn(private, output)
        report = self.report.read_text()
        self.assertIn("ZZZZ3", report)
        self.assertIn("PRIVATE-NAME.pdf", report)
        self.assertEqual(self.report.stat().st_mode & 0o777, 0o600)

    def write_config(self, text):
        folder = Path(self.env["XDG_CONFIG_HOME"], "luiza-reports")
        folder.mkdir(parents=True)
        (folder / "notes.json").write_text(text)

    def test_acknowledged_findings_do_not_alert(self):
        extra = [*MATCHING, row("ZZZZ3")]
        self.assertEqual(self.run_command(extra)[0], 1)
        finding_id = self.report.read_text().split("[id `")[1].split("`")[0]
        self.write_config(f'{{"acknowledged": ["{finding_id}"]}}')
        self.assertEqual(self.run_command(extra)[0], 0)

    def test_excluded_files_are_not_parsed(self):
        (self.notes / "broken.pdf").write_bytes(b"%PDF broken")
        self.write_config('{"exclude": ["broken.pdf"]}')
        self.assertEqual(self.run_command()[0], 0)

    def test_an_exclude_entry_that_matches_no_file_warns(self):
        # The configured folder is a parent of the notes folder, so the paths have one more level (#78).
        folder = self.notes / "Notas de negociação" / "2029"
        folder.mkdir(parents=True)
        (folder / "broken.pdf").write_bytes(b"%PDF broken")
        self.write_config('{"exclude": ["2029/broken.pdf"]}')
        for args in ((), ("--notes-only",)):
            status, output = self.run_command(MATCHING, *args)
            self.assertEqual(status, 2)
            self.assertIn("1 exclude entries in notes.json match no file", output)
            self.assertNotIn("broken.pdf", output)
        report = self.report.read_text()
        self.assertIn("## Exclude entries that match no file (1)\n\n- `2029/broken.pdf`", report)
        self.assertIn("- `Notas de negociação/2029/broken.pdf`: ", report)

        config = Path(self.env["XDG_CONFIG_HOME"], "luiza-reports", "notes.json")
        for entry in ("Notas de negociação/2029/broken.pdf", "*2029/broken.pdf"):
            config.write_text(f'{{"exclude": ["{entry}"]}}', encoding="utf-8")
            status, output = self.run_command()
            self.assertEqual(status, 0)
            self.assertNotIn("match no file", output)

    def test_invalid_config_is_incomplete(self):
        self.write_config("{")
        self.assertEqual(self.run_command()[0], 2)

    def test_notes_are_never_changed(self):
        before = {path: path.read_bytes() for path in self.notes.iterdir()}
        self.run_command([])
        self.assertEqual({path: path.read_bytes() for path in self.notes.iterdir()}, before)

    def test_an_unparsed_file_makes_the_check_incomplete(self):
        (self.notes / "broken.pdf").write_bytes(b"%PDF broken")
        status, output = self.run_command()
        self.assertEqual(status, 2)
        self.assertIn("INCOMPLETE", output)

    def test_an_empty_folder_is_an_error(self):
        (self.notes / "PRIVATE-NAME.pdf").unlink()
        self.assertEqual(self.run_command()[0], 2)

    def test_failures_exit_2_without_private_details(self):
        self.assertEqual(self.run_command(error=LedgerError("The sheet was not found."))[0], 2)
        status, output = self.run_command(error=ValueError("secret-value"))
        self.assertEqual(status, 2)
        self.assertNotIn("secret-value", output)

    def test_report_goes_to_the_output_folder_by_default(self):
        repo = REPO
        self.assertEqual(default_report_path(), repo / "output" / "notes-check.md")
        for allowed in (repo / "output" / "x.md", repo / "temp" / "x.md", self.report):
            self.assertEqual(report_destination(allowed, self.notes), allowed.resolve())

    def test_report_is_refused_inside_the_repo_and_the_notes_folder(self):
        repo = REPO
        for target in (repo / "never-written.md", repo / "src" / "never-written.md",
                       repo / "outputs" / "never-written.md", self.notes / "never-written.md"):  # fmt: skip
            self.report = target
            self.assertEqual(self.run_command()[0], 2)
            self.assertFalse(target.exists())

    def test_drive_is_used_when_set(self):
        self.env["LUIZA_NOTES_DRIVE_URL"] = "synthetic-drive-folder"
        files = [NoteFile("PRIVATE-NAME.pdf", lambda: fake.make_pdf(fake.equity()))]
        with patch("luiza_reports.sources.notes.read_drive", return_value=files) as read_drive:
            status, output = self.run_command()
        read_drive.assert_called_once_with("synthetic-drive-folder")
        self.assertEqual(status, 0)
        self.assertIn("Notes source:     Google Drive", output)
        self.assertNotIn("synthetic-drive-folder", output)

    def test_local_folder_is_named_in_the_output(self):
        self.assertIn("Notes source:     local folder", self.run_command()[1])

    def test_no_notes_source_is_an_error(self):
        del self.env["LUIZA_NOTES_DIR"]
        status, output = self.run_command()
        self.assertEqual(status, 2)
        self.assertIn("LUIZA_NOTES_DRIVE_URL", output)

    def test_notes_only_does_not_need_the_sheet(self):
        del self.env["LUIZA_SHEET_URL"]
        self.assertEqual(self.run_command([], "--notes-only")[0], 0)
        self.assertFalse(self.report.exists())


if __name__ == "__main__":
    unittest.main()

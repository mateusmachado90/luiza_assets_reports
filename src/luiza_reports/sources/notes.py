"""Where the files of the notes folder come from, and how to reach the Caixinha statements in it."""

from pathlib import PurePosixPath

from luiza_reports.notes.caixinha import STATEMENT_NAME, is_statement, may_be_statement, merge_statements, parse_statement
from luiza_reports.notes.config import config_path, load_config
from luiza_reports.notes.files import NotesError, read_folder
from luiza_reports.notes.parsers import extract_pages
from luiza_reports.notes.text import ParseError
from luiza_reports.progress import counter, track
from luiza_reports.settings import setting
from luiza_reports.sources.drive import read_drive


def notes_source():
    """Return the source's name, its local folder (None for Drive) and its reader."""
    if drive_url := setting("LUIZA_NOTES_DRIVE_URL"):
        return "Google Drive", None, lambda: read_drive(drive_url)
    if folder := setting("LUIZA_NOTES_DIR"):
        return "local folder", folder, lambda: read_folder(folder)
    raise NotesError("Set LUIZA_NOTES_DRIVE_URL (or LUIZA_NOTES_DIR for a local copy). See README.md.")


def load_balances():
    """(Balances, None) from the statements, or (None, why not). The reason has no names or values.

    Only files that may be statements by their name are downloaded, and their content decides. Valuation
    works without them, with an estimate, so a problem here never stops a command: check-notes is what
    reports it in detail.
    """
    try:
        config = load_config(config_path())
        read_notes = notes_source()[2]
        with counter("Listing the notes folder"):
            files = [file for file in read_notes()
                     if may_be_statement(file.name) and file.readable and not config.is_excluded(file.name)]
        statements = []
        with track(files, "Looking for Caixinha statements", "files") as tracked:
            for file in tracked:
                try:
                    pages = extract_pages(file.read())
                except ParseError:
                    if STATEMENT_NAME.fullmatch(PurePosixPath(file.name).name):
                        raise
                    continue  # Some other file, damaged: check-notes reports it.
                if is_statement(pages):
                    statements.append(parse_statement(pages, file.name))
        balances = merge_statements(statements)
    except (NotesError, ParseError, OSError) as error:
        return None, str(error) if not isinstance(error, OSError) else "a statement could not be read"
    return (balances, None) if balances else (None, "no statement in the notes folder")

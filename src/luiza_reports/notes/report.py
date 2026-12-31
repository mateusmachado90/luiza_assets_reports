"""The two outputs of the note checker.

The terminal summary has only dates, row numbers, column names and counts, so it
is safe to paste in this public repo. The detailed report has names and values,
so it is written to the git-ignored output/ folder, readable only by the owner.
"""

import os
from collections import Counter
from pathlib import Path

from luiza_reports.notes.files import NotesError
from luiza_reports.notes.findings import ALERTS, CONVENTION, NO_NOTE, SUB_CENT, SUBSCRIPTION
from luiza_reports.paths import REPO

# The only folders of the repo where private files may be written. Both are in .gitignore.
PRIVATE_FOLDERS = (REPO / "output", REPO / "temp")


def coverage(scan):
    lines = [
        f"PDF files:        {scan.pdfs}",
        f"Not read:         {len(scan.not_read)} (not PDF, or a Drive shortcut or Google file)",
        f"Excluded files:   {len(scan.excluded)}",
        f"Duplicate notes:  {len(scan.duplicates)}",
    ]
    if scan.unused_excludes:
        lines.append(f"WARNING:          {len(scan.unused_excludes)} exclude entries in notes.json match no file. "
                     "Paths start at the configured notes folder. See README.md.")
    for layout, count in sorted(Counter(note.layout for note in scan.notes).items()):
        lines.append(f"  {layout}: {count} notes")
    lines.append(f"Trades read:      {len(scan.trades)}")
    if scan.balances:
        balances = scan.balances
        lines.append(f"Caixinha:         {len(scan.statements)} statements, {balances.first} to {balances.last}")
        if balances.misnamed:
            lines.append(f"WARNING:          {len(balances.misnamed)} Caixinha statements used, but with an unexpected "
                         "file name. The detailed report lists them.")
    for reason, count in sorted(Counter(reason for _, reason in scan.problems).items()):
        lines.append(f"NOT PARSED:       {count} files, {reason}")
    if scan.problems:
        lines.append("The check is INCOMPLETE: rows of those files may show as having no note.")
    return "\n".join(lines)


def summary(scan, ledger, result, findings, stale=0):
    matched = Counter(row.kind for match in result.matches for row in match.rows)
    totals = Counter(row.kind for row in ledger.rows)
    lines = [coverage(scan), "", "Ledger rows matched with a note:"]
    lines += [f"  {kind}: {matched[kind]} of {totals[kind]}" for kind in sorted(totals)]
    lines.append(f"  compared with the statement (RDB): {len(ledger.caixinha) - len(ledger.uncovered)}")
    lines.append(f"  not covered (RDB): {len(ledger.uncovered)}")
    for category in (*ALERTS, SUBSCRIPTION, CONVENTION):
        group = [f for f in findings if f.category == category and not f.acknowledged]
        lines += ["", f"{category}: {len(group)}"]
        if category in (NO_NOTE, SUB_CENT, SUBSCRIPTION):  # Long lists, shown as row numbers per kind.
            for kind in sorted({found.kind for found in group}):
                numbers = ", ".join(str(n) for found in group if found.kind == kind for n in found.rows)
                lines.append(f"  {kind}: rows {numbers}")
        elif category != CONVENTION:  # Conventions are only in the detailed report.
            lines += [f"  {safe_line(found)}" for found in group]
    lines += ["", f"Acknowledged, not alerted: {sum(found.acknowledged for found in findings)}"]
    if stale:
        lines.append(f"Acknowledgements that no longer apply: {stale}")
    return "\n".join(lines)


def safe_line(found):
    rows = ", ".join(map(str, found.rows))
    where = f"{'rows' if len(found.rows) > 1 else 'row'} {rows}, " if rows else ""
    what = f": {', '.join(found.columns)}" if found.columns else ""
    kind = f" {found.kind}" if found.kind else ""
    return f"{where}{found.day or 'no date'}{kind}{what}"


def details(scan, findings):
    lines = [
        "# Trading notes check",
        "",
        "Private: this file has real values. Don't commit or paste it anywhere public.",
    ]
    sections = [
        (category, [f for f in findings if f.category == category and not f.acknowledged])
        for category in (*ALERTS, SUBSCRIPTION, CONVENTION)
    ]
    sections.append(("Acknowledged", [found for found in findings if found.acknowledged]))
    for title, group in sections:
        lines += ["", f"## {title} ({len(group)})", ""]
        for found in group:
            lines.append(f"- {safe_line(found)} [id `{found.id}`]")
            if found.detail:
                lines.append(f"  - {found.detail}")
            lines += [f"  - file: `{source}`" for source in found.sources]
    misnamed = scan.balances.misnamed if scan.balances else ()
    lines += ["", f"## Caixinha statements with an unexpected file name ({len(misnamed)})", ""]
    if misnamed:
        lines += ["They were used. Rename them to `nubank-caixinha-extrato-YYYY.pdf`, with the year of the period: "
                  "`report` and `check-fixed-income` only find a file with `caixinha` in its name, "
                  "or `extrato` without `fundo`.", ""]
    lines += [f"- `{name}`" for name in misnamed]
    lines += ["", f"## Files not parsed ({len(scan.problems)})", ""]
    lines += [f"- `{name}`: {reason}" for name, reason in scan.problems]
    if scan.unused_excludes:
        lines += ["", f"## Exclude entries that match no file ({len(scan.unused_excludes)})", ""]
        lines += [f"- `{item}`" for item in scan.unused_excludes]
    for title, names in (("not read, not PDF", scan.not_read), ("excluded", scan.excluded),
                         ("with a duplicate note", scan.duplicates)):  # fmt: skip
        lines += ["", f"## Files {title} ({len(names)})", ""]
        lines += [f"- `{name}`" for name in names]
    return "\n".join(lines) + "\n"


def default_report_path():
    return REPO / "output" / "notes-check.md"


def report_destination(path, notes_folder=None):
    """notes_folder is the local notes folder, or None when the notes come from Drive."""
    target = Path(path).expanduser().resolve()
    if notes_folder and target.is_relative_to(Path(notes_folder).expanduser().resolve()):
        raise NotesError("The detailed report can't be written inside the notes folder.")
    private = any(target.is_relative_to(folder) for folder in PRIVATE_FOLDERS)
    if target.is_relative_to(REPO) and not private:
        raise NotesError("Inside this repo, the detailed report can only go in output/ or temp/.")
    return target


def write_private(target, text):
    try:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(descriptor, 0o600)  # Also when the file already existed.
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
    except OSError:
        raise NotesError("The detailed report could not be written.") from None

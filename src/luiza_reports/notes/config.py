"""Settings for the note checker, from two files.

- config/corporate_events.json, in this repo: ticker renames and splits. Public
  market data, with a source for each entry. Issue #36 may move it to the sheet.
- ~/.config/luiza-reports/notes.json, private and optional: excluded files and
  acknowledged findings. File names can carry private details, so it stays
  outside the repo.
"""

import fnmatch
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from luiza_reports.ledger.events import EVENTS_PATH, Bonus, EventsError, Split, load_events
from luiza_reports.notes.files import NotesError
from luiza_reports.settings import config_folder


@dataclass
class Config:
    exclude: list[str] = field(default_factory=list)  # File paths or patterns.
    renames: dict[str, str] = field(default_factory=dict)  # Ticker in the notes: in the ledger.
    acknowledged: list[str] = field(default_factory=list)  # IDs from the detailed report.
    splits: list[Split] = field(default_factory=list)
    bonuses: list[Bonus] = field(default_factory=list)

    def is_excluded(self, name):
        return any(matches(name, item) for item in self.exclude)

    def unused_excludes(self, names):
        """The exclude entries that match none of the names, like a path that starts at the wrong folder."""
        names = list(names)
        return [item for item in self.exclude if not any(matches(name, item) for name in names)]

    def split_factor(self, ticker, day):
        """How many units of today one unit traded on `day` is written as in the ledger.

        Only the splits the ledger was rewritten for count: the others leave its quantities
        as they were on the day of the trade, like the notes."""
        factor = Fraction(1)
        for split in self.splits:
            if split.ticker == ticker and split.ledger_adjusted and day < split.ex_date:
                factor *= Fraction(split.new, split.old)
        return factor


def matches(name, item):
    # Exact names first: real file names have brackets, which are pattern syntax.
    return name == item or fnmatch.fnmatchcase(name, item)


def config_path():
    return config_folder() / "notes.json"


def load_config(path, events_path=EVENTS_PATH):
    """Read the private settings in path and the corporate events. Both are optional."""
    private = read_json(path, {"exclude", "acknowledged"}, "The notes config")
    try:
        events = load_events(events_path)
    except EventsError as error:
        raise NotesError(str(error)) from None
    config = Config(
        exclude=private.get("exclude", []),
        acknowledged=private.get("acknowledged", []),
        renames=events.renames,
        splits=events.splits,
        bonuses=events.bonuses,
    )
    valid = all(isinstance(items, list) and all(isinstance(item, str) for item in items)
                for items in (config.exclude, config.acknowledged))  # fmt: skip
    if not valid:
        raise NotesError("The notes config has an invalid format. See README.md.")
    return config


def read_json(path, keys, name):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise NotesError(f"{name} could not be read as JSON.") from None
    if not isinstance(data, dict):
        raise NotesError(f"{name} has an invalid format. See README.md.")
    if moved := data.keys() & {"renames", "splits", "bonuses"} - keys:
        raise NotesError(f"{name}: move {' and '.join(sorted(moved))} to config/corporate_events.json.")
    if not data.keys() <= keys:
        raise NotesError(f"{name} has an invalid format. See README.md.")
    return data


def assign_ids(findings):
    """Give each finding an ID that survives moved rows, but not changed values."""
    seen = Counter()
    for found in findings:
        content = repr((found.category, str(found.day), found.kind, found.columns, found.detail))
        seen[content] += 1  # Identical findings get different IDs.
        found.id = hashlib.sha256(f"{content}{seen[content]}".encode()).hexdigest()[:12]


def apply_acknowledgements(findings, acknowledged):
    """Mark acknowledged findings. Return how many acknowledgements no longer apply."""
    for found in findings:
        found.acknowledged = found.id in acknowledged
    return len(set(acknowledged) - {found.id for found in findings})

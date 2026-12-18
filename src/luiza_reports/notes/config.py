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
from datetime import date
from fractions import Fraction
from pathlib import Path

from luiza_reports.notes.files import NotesError
from luiza_reports.paths import REPO
from luiza_reports.settings import config_folder

EVENTS_PATH = REPO / "config" / "corporate_events.json"

SPLIT_KEYS = {"ticker", "ex_date", "old", "new"}  # Plus an optional "source", for the owner.


@dataclass(frozen=True)
class Split:
    """A split or reverse split: `old` units became `new` units from ex_date on."""

    ticker: str  # As in the ledger, after renames.
    ex_date: date  # First trading day with the new quantities.
    old: int
    new: int
    source: str = ""


@dataclass
class Config:
    exclude: list[str] = field(default_factory=list)  # File paths or patterns.
    renames: dict[str, str] = field(default_factory=dict)  # Ticker in the notes: in the ledger.
    acknowledged: list[str] = field(default_factory=list)  # IDs from the detailed report.
    splits: list[Split] = field(default_factory=list)

    def is_excluded(self, name):
        # Exact names first: real file names have brackets, which are pattern syntax.
        return any(name == item or fnmatch.fnmatchcase(name, item) for item in self.exclude)

    def split_factor(self, ticker, day):
        """How many units of today one unit traded on `day` became."""
        factor = Fraction(1)
        for split in self.splits:
            if split.ticker == ticker and day < split.ex_date:
                factor *= Fraction(split.new, split.old)
        return factor


def config_path():
    return config_folder() / "notes.json"


def load_config(path, events_path=EVENTS_PATH):
    """Read the private settings in path and the corporate events. Both are optional."""
    private = read_json(path, {"exclude", "acknowledged"}, "The notes config")
    events = read_json(events_path, {"renames", "splits"}, "config/corporate_events.json")
    config = Config(
        exclude=private.get("exclude", []),
        acknowledged=private.get("acknowledged", []),
        renames=events.get("renames", {}),
    )
    splits = events.get("splits", [])
    valid = (
        all(isinstance(items, list) and all(isinstance(item, str) for item in items)
            for items in (config.exclude, config.acknowledged))
        and isinstance(config.renames, dict)
        and all(isinstance(value, str) for value in config.renames.values())
        and isinstance(splits, list)
    )  # fmt: skip
    if valid:
        config.splits = [parse_split(item) for item in splits]
        valid = None not in config.splits
    if not valid:
        raise NotesError("The notes config or config/corporate_events.json has an invalid format. See README.md.")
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
    if moved := data.keys() & {"renames", "splits"} - keys:
        raise NotesError(f"{name}: move {' and '.join(sorted(moved))} to config/corporate_events.json.")
    if not data.keys() <= keys:
        raise NotesError(f"{name} has an invalid format. See README.md.")
    return data


def parse_split(item):
    """Return a Split, or None if the entry is invalid."""
    if not isinstance(item, dict) or not SPLIT_KEYS <= item.keys() <= SPLIT_KEYS | {"source"}:
        return None
    ticker, old, new, source = item["ticker"], item["old"], item["new"], item.get("source", "")
    counts = (old, new)
    if not (isinstance(ticker, str) and isinstance(source, str)
            and all(type(n) is int and n > 0 for n in counts) and old != new):  # fmt: skip
        return None
    try:
        ex_date = date.fromisoformat(item["ex_date"])
    except (TypeError, ValueError):
        return None
    return Split(ticker.upper(), ex_date, old, new, source)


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

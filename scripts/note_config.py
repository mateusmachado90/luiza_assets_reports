"""The owner's private settings for the note checker, kept outside the repo."""

import fnmatch
import hashlib
import json
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from note_files import NotesError


@dataclass
class Config:
    exclude: list[str] = field(default_factory=list)  # File paths or patterns.
    renames: dict[str, str] = field(default_factory=dict)  # Ticker in the notes: in the ledger.
    acknowledged: list[str] = field(default_factory=list)  # IDs from the detailed report.

    def is_excluded(self, name):
        # Exact names first: real file names have brackets, which are pattern syntax.
        return any(name == item or fnmatch.fnmatchcase(name, item) for item in self.exclude)


def config_path():
    home = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(home) / "luiza-reports" / "notes.json"


def load_config(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Config()
    except (OSError, ValueError):
        raise NotesError("The notes config could not be read as JSON.") from None
    valid = isinstance(data, dict) and data.keys() <= {"exclude", "renames", "acknowledged"}
    if valid:
        config = Config(**data)
        valid = (
            all(isinstance(items, list) and all(isinstance(item, str) for item in items)
                for items in (config.exclude, config.acknowledged))
            and isinstance(config.renames, dict)
            and all(isinstance(value, str) for value in config.renames.values())
        )  # fmt: skip
    if not valid:
        raise NotesError("The notes config has an invalid format. See README.md.")
    return config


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

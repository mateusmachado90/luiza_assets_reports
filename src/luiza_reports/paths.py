"""Where the project's own folders are. The package is installed from this repo (editable)."""

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUTPUT = REPO / "output"  # Everything the tool generates. Ignored by git, and private.

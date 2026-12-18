"""Settings from environment variables, or from a private file in the home folder.

The file is `~/.config/luiza-reports/env` (`$XDG_CONFIG_HOME/luiza-reports/env`), in the
format of a shell file: `export NAME="value"`. It stays outside the repo, because the sheet
and folder URLs are private. The environment wins, so a variable set for one run overrides
the file. config/env.example lists the names.
"""

import os
import shlex
from pathlib import Path

NAMES = ("LUIZA_SHEET_URL", "GOOGLE_APPLICATION_CREDENTIALS", "LUIZA_NOTES_DRIVE_URL", "LUIZA_NOTES_DIR")


def config_folder():
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base and os.path.isabs(base) else Path.home() / ".config") / "luiza-reports"


def read_env_file(path):
    """The `export NAME=value` lines of a file, for the known names. Anything else is ignored."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return {}
    found = {}
    for line in text.splitlines():
        line = line.strip().removeprefix("export ").strip()
        name, equals, value = line.partition("=")
        if equals and name in NAMES:
            try:
                words = shlex.split(value)
            except ValueError:
                continue
            if len(words) == 1:
                found[name] = os.path.expandvars(words[0])
    return found


def setting(name):
    """The value of one of NAMES from the environment, else from the file, else None."""
    if value := os.environ.get(name):
        return value
    return read_env_file(config_folder() / "env").get(name) or None


def apply_env_file():
    """Put the file's values in os.environ where unset, for libraries that read it (Google auth)."""
    for name, value in read_env_file(config_folder() / "env").items():
        os.environ.setdefault(name, value)

"""Settings come from the environment first, then from the private env file. Synthetic values only."""

import os
from pathlib import Path
from unittest.mock import patch

from luiza_reports import settings

FILE = """\
# A comment
export LUIZA_SHEET_URL="https://example.test/sheet one"
LUIZA_NOTES_DIR='/synthetic/notes'
export UNKNOWN_NAME=ignored
export GOOGLE_APPLICATION_CREDENTIALS="$HOME/key.json"
export LUIZA_NOTES_DRIVE_URL="unterminated
"""


def write_env(folder):
    path = Path(os.environ["XDG_CONFIG_HOME"], "luiza-reports", "env")
    path.parent.mkdir(parents=True)
    path.write_text(FILE)
    return path


def test_the_file_is_read_for_known_names_only(tmp_path):
    found = settings.read_env_file(write_env(tmp_path))
    assert found == {
        "LUIZA_SHEET_URL": "https://example.test/sheet one",
        "LUIZA_NOTES_DIR": "/synthetic/notes",
        "GOOGLE_APPLICATION_CREDENTIALS": os.path.expandvars("$HOME/key.json"),
    }


def test_a_missing_file_is_not_an_error(tmp_path):
    assert settings.read_env_file(tmp_path / "missing") == {}
    assert settings.setting("LUIZA_SHEET_URL") is None


def test_the_environment_wins_over_the_file(tmp_path, monkeypatch):
    write_env(tmp_path)
    assert settings.setting("LUIZA_SHEET_URL") == "https://example.test/sheet one"
    monkeypatch.setenv("LUIZA_SHEET_URL", "from-environment")
    assert settings.setting("LUIZA_SHEET_URL") == "from-environment"


def test_apply_env_file_keeps_values_already_set(tmp_path, monkeypatch):
    write_env(tmp_path)
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/already/set.json")
    with patch.dict(os.environ):  # Restores what apply_env_file adds.
        settings.apply_env_file()
        assert os.environ["GOOGLE_APPLICATION_CREDENTIALS"] == "/already/set.json"
        assert os.environ["LUIZA_NOTES_DIR"] == "/synthetic/notes"

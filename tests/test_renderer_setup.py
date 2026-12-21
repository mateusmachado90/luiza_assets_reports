"""Getting Chromium on a new machine. No browser is started and nothing is installed."""

import pytest
from playwright.sync_api import Error as PlaywrightError

from luiza_reports.cli import setup_renderer
from luiza_reports.report import render


class Chromium:
    def __init__(self, *errors):
        self.errors = list(errors)

    def launch(self):
        if self.errors:
            raise PlaywrightError(self.errors.pop(0))
        return "browser"


class Playwright:
    def __init__(self, *errors):
        self.chromium = Chromium(*errors)


@pytest.fixture
def commands(monkeypatch):
    run = []
    for module in (render, setup_renderer):
        monkeypatch.setattr(module, "playwright_command", lambda *args: run.append(args) or True)
    return run


def test_a_missing_browser_is_downloaded(commands):
    assert render.launch(Playwright("Executable doesn't exist at /nowhere")) == "browser"
    assert commands == [("install", "--only-shell", "chromium")]


def test_other_errors_install_nothing(commands):
    with pytest.raises(PlaywrightError):
        render.launch(Playwright("error while loading shared libraries: libnss3.so"))
    assert commands == []


def test_missing_libraries_point_to_the_setup_command():
    error = PlaywrightError("Launch failed\nerror while loading shared libraries: libnss3.so")
    assert "uv run setup-renderer" in render.launch_problem(error)


@pytest.mark.parametrize("platform, steps", [("linux", ["install", "install-deps"]), ("darwin", ["install"])])
def test_setup_installs_libraries_only_on_linux(commands, monkeypatch, platform, steps):
    monkeypatch.setattr(setup_renderer.sys, "platform", platform)
    assert setup_renderer.main([]) == 0
    assert [args[0] for args in commands] == steps

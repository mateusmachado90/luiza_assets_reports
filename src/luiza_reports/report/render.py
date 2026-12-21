"""HTML templates to 1080x1350 PNG images, with headless Chromium (issue #15).

Fonts are bundled and everything is inline, so rendering needs no network and is reproducible.
"""

import base64
import subprocess
import sys
from functools import cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
ICONS = HERE / "icons"  # One SVG per drawing, named as the templates and post.py call it.
WIDTH, HEIGHT = 1080, 1350  # The 4:5 Instagram size.
WEIGHTS = {400: "Regular", 600: "SemiBold", 800: "ExtraBold"}
INSTALL_BROWSER = ("install", "--only-shell", "chromium")  # Headless rendering needs nothing else.
NO_BROWSER = "Executable doesn't exist"  # Playwright's words for a browser that wasn't downloaded.
NO_LIBRARIES = ("error while loading shared libraries", "missing dependencies")


class RenderError(Exception):
    pass


@cache
def _fonts():
    return {
        weight: base64.b64encode((HERE / "fonts" / f"BarlowCondensed-{name}.ttf").read_bytes()).decode()
        for weight, name in WEIGHTS.items()
    }


def icon(name, width=48):
    """An <img> of icons/<name>.svg. As an image, each file keeps its own gradient names."""
    data = base64.b64encode((ICONS / f"{name}.svg").read_bytes()).decode()
    return Markup('<img class="icon" alt="" width="{}" src="data:image/svg+xml;base64,{}">').format(width, data)


def render_html(template, **data):
    environment = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True, undefined=StrictUndefined)
    environment.globals["icon"] = icon
    return environment.get_template(template).render(fonts=_fonts(), **data)


def playwright_command(*args):
    """Run Playwright's own installer with this environment's Python. True if it succeeded."""
    return subprocess.run([sys.executable, "-m", "playwright", *args]).returncode == 0


def launch(playwright):
    """Headless Chromium, downloaded first if this machine doesn't have it yet."""
    try:
        return playwright.chromium.launch()
    except PlaywrightError as error:
        if NO_BROWSER not in error.message:
            raise
    print("Downloading Chromium to draw the images (once per machine)...", flush=True)
    if not playwright_command(*INSTALL_BROWSER):
        raise RenderError("Chromium could not be downloaded. Check the connection and try again.")
    return playwright.chromium.launch()


def launch_problem(error):
    """What to tell the owner about a PlaywrightError."""
    if any(text in error.message for text in NO_LIBRARIES):
        return "Chromium needs system libraries. Run `uv run setup-renderer` once; it asks for your password."
    return f"Chromium could not render: {error.message.splitlines()[0]}"


def render_png(path, html):
    """Screenshot the page. Raises RenderError if its content doesn't fit the image."""
    try:
        with sync_playwright() as playwright:
            browser = launch(playwright)
            try:
                page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
                page.set_content(html, wait_until="load")
                page.evaluate("document.fonts.ready")
                fits = page.evaluate("fit()")
                page.screenshot(path=str(path))
            finally:
                browser.close()
    except PlaywrightError as error:
        raise RenderError(launch_problem(error)) from None
    if not fits:
        raise RenderError(f"{Path(path).name}: the content doesn't fit the image.")

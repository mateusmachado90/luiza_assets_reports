"""HTML templates to 1080x1350 PNG images, with headless Chromium (issue #15).

Fonts are bundled and everything is inline, so rendering needs no network and is reproducible.
"""

import base64
from functools import cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
WIDTH, HEIGHT = 1080, 1350  # The 4:5 Instagram size.
WEIGHTS = {400: "Regular", 600: "SemiBold", 800: "ExtraBold"}


class RenderError(Exception):
    pass


@cache
def _fonts():
    return {
        weight: base64.b64encode((HERE / "fonts" / f"BarlowCondensed-{name}.ttf").read_bytes()).decode()
        for weight, name in WEIGHTS.items()
    }


def render_html(template, **data):
    environment = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True, undefined=StrictUndefined)
    return environment.get_template(template).render(fonts=_fonts(), **data)


def render_png(path, html):
    """Screenshot the page. Raises RenderError if its content doesn't fit the image."""
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
                page.set_content(html, wait_until="load")
                page.evaluate("document.fonts.ready")
                fits = page.evaluate("fit()")
                page.screenshot(path=str(path))
            finally:
                browser.close()
    except PlaywrightError as error:
        raise RenderError(
            "Chromium could not render. Run `uv run playwright install chromium`, and "
            f"`sudo uv run playwright install-deps chromium` for its system libraries. ({error.message.splitlines()[0]})"
        ) from None
    if not fits:
        raise RenderError(f"{Path(path).name}: the content doesn't fit the image.")

"""Draws every icon on one image, large and at the sizes the post uses, to review edits.

The icons are the SVG files in report/icons/. No ledger or settings are read.

Usage:
  uv run preview-icons        writes output/icon-options.png

Exit status: 0 done, 2 failed.
"""

import argparse
import sys

from luiza_reports.paths import OUTPUT
from luiza_reports.report.render import ICONS, RenderError, render_html, render_png

OK, FAILED = 0, 2
COLUMNS = 3


def main(argv=None):
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    names = sorted(path.stem for path in ICONS.glob("*.svg"))
    OUTPUT.mkdir(exist_ok=True)
    try:
        render_png(OUTPUT / "icon-options.png", render_html("icon_sheet.html", names=names, rows=-(-len(names) // COLUMNS)))
    except RenderError as error:
        print(f"Error: {error}", file=sys.stderr)
        return FAILED
    print(f"Wrote output/icon-options.png with {len(names)} icons")
    return OK


if __name__ == "__main__":
    sys.exit(main())

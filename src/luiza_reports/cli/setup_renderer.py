"""Installs what drawing the images needs: Chromium and, on Linux, its system libraries.

`report` and `post-contribution` download Chromium by themselves. This is for the libraries,
which need your password, so it is never run without being asked.

Usage:
  uv run setup-renderer

Exit status: 0 done, 2 failed.
"""

import argparse
import sys

from luiza_reports.report.render import INSTALL_BROWSER, playwright_command

OK, FAILED = 0, 2


def main(argv=None):
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    steps = [INSTALL_BROWSER]
    if sys.platform == "linux":
        steps.append(("install-deps", "chromium"))  # Playwright calls sudo itself.
    for step in steps:
        if not playwright_command(*step):
            print(f"Error: `playwright {' '.join(step)}` failed. See its messages above.", file=sys.stderr)
            return FAILED
    print("The renderer is ready.")
    return OK


if __name__ == "__main__":
    sys.exit(main())

"""Opt-in check against the real sheet. Skipped unless LUIZA_LIVE_TEST=1.

Compares every typed cell that the tool reads with the text the sheet displays,
which is also what the old CSV export returned. Output lists only row numbers,
column names and counts, never values, so it is safe to paste in issues.

  LUIZA_LIVE_TEST=1 uv run python -m unittest tests.test_live_sheet
"""

import os
import re
import sys
import unittest
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from ledger_source import COLUMNS, fetch_cells, parse_cells

BRAZILIAN_NUMBER = re.compile(r"-?(\d+|\d{1,3}(\.\d{3})+)(,\d+)?")


def matches_text(value, text):
    """Return "same", "rounded" (equal at the displayed precision) or "different"."""
    if value is None:
        return "same" if text == "" else "different"
    if isinstance(value, date):
        return "same" if value.strftime("%d/%m/%Y") == text else "different"
    if isinstance(value, Decimal):
        if not BRAZILIAN_NUMBER.fullmatch(text):
            return "different"
        shown = Decimal(text.replace(".", "").replace(",", "."))
        if value == shown:
            return "same"
        return "rounded" if value.quantize(shown) == shown else "different"
    return "same" if value == text else "different"


@unittest.skipUnless(os.environ.get("LUIZA_LIVE_TEST") == "1", "set LUIZA_LIVE_TEST=1")
class LiveSheetTest(unittest.TestCase):
    def test_typed_values_match_the_displayed_text(self):
        url = os.environ["LUIZA_SHEET_URL"]
        rows = parse_cells(fetch_cells(url, "UNFORMATTED_VALUE"))
        header, *texts = fetch_cells(url, "FORMATTED_VALUE")
        self.assertEqual(len(rows), len(texts), "row count differs between the two reads")

        results, different = Counter(), []
        for number, (row, text_row) in enumerate(zip(rows, texts), start=2):
            text_row = text_row + [""] * (len(header) - len(text_row))
            for column in COLUMNS:
                result = matches_text(row[column], text_row[header.index(column)])
                results[result, column] += 1
                if result == "different":
                    different.append(f"row {number} '{column}'")

        rounded = {column: n for (result, column), n in results.items() if result == "rounded"}
        print(f"\n{len(rows)} rows checked. Cells with digits hidden by the display: {rounded}")
        self.assertEqual(different, [], f"{len(different)} cells differ")


if __name__ == "__main__":
    unittest.main()

"""Proof of concept: read the ledger and sum the contributions.

The ledger has no contributions column. The owner contributes a fixed R$ 200
every month and reinvests all income, so contributions are derived from the
number of months with activity. Net cash above that amount is reinvested income.

Usage:
  uv run scripts/ledger_summary.py    read the sheet in LUIZA_SHEET_URL
"""

import os
import sys
from decimal import Decimal

from ledger_source import LedgerError, read_sheet

MONTHLY_CONTRIBUTION = Decimal("200.00")
CENT = Decimal("0.01")


def required(rows, column):
    values = []
    for number, row in enumerate(rows, start=2):  # Row 1 is the header.
        if row[column] is None:
            raise LedgerError(f"Row {number}: blank '{column}'.")
        values.append(row[column])
    return values


def summarize(rows):
    months = {day.strftime("%Y-%m") for day in required(rows, "Data")}
    contributions = MONTHLY_CONTRIBUTION * len(months)
    totals = required(rows, "Preço total")
    # Each row rounded to cents, as the sheet displays it. Issue #4 decides the final rule.
    net_cash = sum(total.quantize(CENT) for total in totals)
    lines = [
        f"Transactions:        {len(rows)}",
        f"Period:              {min(months)} to {max(months)}",
        f"Contributions:       {len(months)} x R$ {MONTHLY_CONTRIBUTION} = R$ {contributions}",
        f"Net cash invested:   R$ {net_cash}",
        f"Reinvested income:   R$ {net_cash - contributions}",
    ]
    sub_cent = [n for n, total in enumerate(totals, start=2) if total != total.quantize(CENT)]
    if sub_cent:  # Reported, not corrected: the sheet only displays them rounded.
        lines.append(
            f"Warning: {len(sub_cent)} rows have 'Preço total' with digits below one cent, "
            f"shown rounded in the sheet. First rows: {', '.join(map(str, sub_cent[:10]))}."
        )
    return "\n".join(lines)


def main(args):
    if args:
        sys.exit(__doc__)
    try:
        url = os.environ.get("LUIZA_SHEET_URL")
        if not url:
            raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
        print(summarize(read_sheet(url)))
    except LedgerError as error:
        sys.exit(f"Error: {error}")


if __name__ == "__main__":
    main(sys.argv[1:])

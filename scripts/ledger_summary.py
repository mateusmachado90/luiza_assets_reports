"""Proof of concept: read the ledger and sum the contributions.

The ledger has no contributions column. The owner contributes a fixed R$ 200
every month and reinvests all income, so contributions are derived from the
number of months with activity. Net cash above that amount is reinvested income.

Usage:
  python3 scripts/ledger_summary.py                 read the sheet in LUIZA_SHEET_URL
  python3 scripts/ledger_summary.py path/to/export.csv   read a CSV, for comparison
"""

import os
import re
import sys
from datetime import datetime
from decimal import Decimal

from ledger_source import LedgerError, read_csv, read_sheet

MONTHLY_CONTRIBUTION = Decimal("200.00")


def parse_brl(text):
    # Strict, so that a sheet in another locale ("1,234.56") fails instead of being misread.
    if not re.fullmatch(r"-?(\d+|\d{1,3}(\.\d{3})+)(,\d+)?", text):
        raise ValueError("not a Brazilian number")
    return Decimal(text.replace(".", "").replace(",", "."))


def parse_column(rows, column, parse):
    values = []
    for number, row in enumerate(rows, start=2):  # Row 1 is the header.
        try:
            values.append(parse(row[column].strip()))
        except (KeyError, ValueError):
            raise LedgerError(f"Row {number}: blank or invalid '{column}'.") from None
    return values


def summarize(rows):
    dates = parse_column(rows, "Data", lambda text: datetime.strptime(text, "%d/%m/%Y"))
    months = {date.strftime("%Y-%m") for date in dates}
    contributions = MONTHLY_CONTRIBUTION * len(months)
    net_cash = sum(parse_column(rows, "Preço total", parse_brl))
    return "\n".join([
        f"Transactions:        {len(rows)}",
        f"Period:              {min(months)} to {max(months)}",
        f"Contributions:       {len(months)} x R$ {MONTHLY_CONTRIBUTION} = R$ {contributions}",
        f"Net cash invested:   R$ {net_cash}",
        f"Reinvested income:   R$ {net_cash - contributions}",
    ])


def main(args):
    if len(args) > 1:
        sys.exit(__doc__)
    try:
        if args:
            rows = read_csv(args[0])
        elif url := os.environ.get("LUIZA_SHEET_URL"):
            rows = read_sheet(url)
        else:
            raise LedgerError("Set LUIZA_SHEET_URL to the URL of the ledger tab. See README.md.")
        print(summarize(rows))
    except LedgerError as error:
        sys.exit(f"Error: {error}")


if __name__ == "__main__":
    main(sys.argv[1:])

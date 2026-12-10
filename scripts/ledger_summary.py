"""Proof of concept: read a ledger CSV export and sum the contributions.

Temporary: the real program will read the Google Spreadsheet directly.

The ledger has no contributions column. The owner contributes a fixed R$ 200
every month and reinvests all income, so contributions are derived from the
number of months with activity. Net cash above that amount is reinvested income.

Usage: python3 scripts/ledger_summary.py path/to/export.csv
"""

import csv
import sys
from datetime import datetime
from decimal import Decimal

MONTHLY_CONTRIBUTION = Decimal("200.00")


def parse_brl(text):
    return Decimal(text.replace(".", "").replace(",", "."))


def main(path):
    with open(path, encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file, delimiter=";"))

    months = {datetime.strptime(r["Data"], "%d/%m/%Y").strftime("%Y-%m") for r in rows}
    contributions = MONTHLY_CONTRIBUTION * len(months)
    net_cash = sum(parse_brl(r["Preço total"]) for r in rows)

    print(f"Transactions:        {len(rows)}")
    print(f"Period:              {min(months)} to {max(months)}")
    print(f"Contributions:       {len(months)} x R$ {MONTHLY_CONTRIBUTION} = R$ {contributions}")
    print(f"Net cash invested:   R$ {net_cash}")
    print(f"Reinvested income:   R$ {net_cash - contributions}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])

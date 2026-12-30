"""Checks on the ledger transactions, and the two outputs of the validation.

It reports, and never corrects. Rules from issues #4, #7, #31 and #81. B3 holidays are not
known, so only weekends count as non-business days.
"""

import re
from collections import Counter
from datetime import date
from decimal import Decimal

from luiza_reports.ledger.categories import RESERVE
from luiza_reports.ledger.classes import known_classes
from luiza_reports.ledger.model import SHEET, WARNING, Finding, build_ledger, is_fgc, positions

CENT = Decimal("0.01")
MATURITY = re.compile(r"Venc\.?\s*(\d{2})/(\d{2})/(\d{4})", re.IGNORECASE)
CODES = {  # Code -> generic description, safe to print. The severity is set where it is raised.
    "blank-field": "required field is blank, row left out",
    "unknown-operation": "unknown operation, row left out",
    "unknown-category": "blank or unknown category, row left out",
    "blank-quantity": "quantity is blank, row left out",
    "sign": "sign breaks the rule (sales negative, purchases positive), row left out",
    "category-inherited": "blank category taken from the ticker's other rows",
    "out-of-order": "row is out of date order, sorted by date",
    "non-business-day": "dated on a weekend",
    "possible-duplicate": "identical to another row",
    "total-omits-irrf": "sale total leaves out the IRRF",
    "total-differs": "total differs from quantity x price and fees",
    "sub-cent": "total has digits below one cent",
    "mixed-category": "ticker recorded with more than one category",
    "class-missing": "ticker has no class in any row, and none can be derived",
    "unknown-class": "class is not in config/asset_classes.json",
    "mixed-class": "ticker recorded with more than one class",
    "fgc-equity": "equity (RV) row mentions FGC, which only covers fixed income",
    "negative-position": "position went below zero",
    "past-maturity": "position still open after the maturity date in the ticker",
}  # fmt: skip


def validate(rows, today, classes=None):
    """Build the ledger from plain rows and run every check. Returns a Ledger."""
    ledger = build_ledger(rows)
    for check in (weekends, duplicates, totals, mixed_categories, fgc_equity, negative_positions):
        ledger.findings.extend(check(ledger.transactions))
    ledger.findings.extend(past_maturity(ledger.transactions, today))
    ledger.findings.extend(class_findings(ledger.transactions, known_classes() if classes is None else classes))
    ledger.findings.sort(key=lambda found: (found.row or 0, found.code))
    return ledger


def warn(code, t, column, detail):
    return Finding(WARNING, code, t.row, t.day, column, detail)


def weekends(transactions):
    return [warn("non-business-day", t, "Data", f"{t.day} is a {t.day:%A}.")
            for t in transactions if t.day.weekday() >= 5]


def duplicates(transactions):
    seen = {}
    for t in transactions:
        key = (t.day, t.side, t.ticker, t.quantity, t.price, t.total)
        seen.setdefault(key, []).append(t)
    return [warn("possible-duplicate", t, None, f"Same as row {group[0].row}: {t.ticker} on {t.day}.")
            for group in seen.values() for t in group[1:]]


def totals(transactions):
    """Compare each total with quantity x price and the fees. Totals are never changed."""
    found = []
    for t in transactions:
        if t.total != t.total.quantize(CENT):
            found.append(warn("sub-cent", t, "Preço total", f"{t.ticker}: total {t.total}."))
        if t.category in RESERVE or t.gross is None:
            continue
        fees = t.settlement + t.exchange
        expected = t.gross + fees if t.side > 0 else t.gross - fees - t.tax
        gap = abs(t.total) - expected
        if abs(gap) <= CENT:
            continue
        if t.side < 0 and t.tax and abs(abs(t.total) - (t.gross - fees)) <= CENT:
            found.append(warn("total-omits-irrf", t, "Preço total",
                              f"{t.ticker}: total {t.total} does not subtract the IRRF of {t.tax}."))
        else:
            found.append(warn("total-differs", t, "Preço total",
                              f"{t.ticker}: total {t.total}, expected {expected} (difference {gap})."))
    return found


def mixed_categories(transactions):
    categories = {}
    for t in transactions:
        if not t.category_inherited:
            categories.setdefault(t.ticker, {}).setdefault(t.category, t)
    return [warn("mixed-category", next(iter(kinds.values())), "Categoria",
                 f"{ticker} appears as {', '.join(sorted(kinds))}.")
            for ticker, kinds in categories.items() if len(kinds) > 1]


def fgc_equity(transactions):
    """The mark makes check-notes accept any date, so it must not be on a row by mistake."""
    return [warn("fgc-equity", t, "Descrição", f"{t.ticker} is {t.category}: '{t.description}'.")
            for t in transactions if t.category.startswith("RV") and is_fgc(t.description)]


def class_findings(transactions, classes):
    """Rows keep their class even when it is unknown or ambiguous: these only report."""
    recorded, found = {}, []
    for t in transactions:
        recorded.setdefault(t.ticker, {})
        if t.class_source == SHEET:
            recorded[t.ticker].setdefault(t.classe, t)
        if t.class_source == SHEET and t.classe not in classes:
            found.append(warn("unknown-class", t, "Classe", f"{t.ticker}: '{t.classe}' is not a known class."))
    first = {}
    for t in transactions:
        first.setdefault(t.ticker, t)
    for ticker, kinds in recorded.items():
        if len(kinds) > 1:
            found.append(warn("mixed-class", next(iter(kinds.values())), "Classe",
                              f"{ticker} appears as {', '.join(sorted(kinds))}."))
        elif not kinds and first[ticker].class_source is None:
            found.append(warn("class-missing", first[ticker], "Classe", f"{ticker} has no class."))
    return found


def negative_positions(transactions):
    """The first row at which each ticker's net quantity goes below zero."""
    held, reported, found = {}, set(), []
    for t in transactions:
        held[t.ticker] = held.get(t.ticker, Decimal(0)) + (t.quantity or 0)
        if held[t.ticker] < 0 and t.ticker not in reported:
            reported.add(t.ticker)
            found.append(warn("negative-position", t, "Qtde",
                              f"{t.ticker} reaches {held[t.ticker]} units."))
    return found


def past_maturity(transactions, today):
    found = []
    for ticker, position in positions(transactions).items():
        match = MATURITY.search(ticker)
        if not match or position.quantity <= 0:
            continue
        try:
            maturity = date(int(match[3]), int(match[2]), int(match[1]))
        except ValueError:
            continue
        if maturity < today:
            last = max((t for t in transactions if t.ticker == ticker), key=lambda t: t.day)
            found.append(warn("past-maturity", last, "Ticker",
                              f"{ticker} matured on {maturity} and still has {position.quantity} units."))
    return found


def summary(ledger):
    """Safe for the terminal: counts, row numbers and column names, no names or values."""
    months = {t.day.strftime("%Y-%m") for t in ledger.transactions}
    lines = [
        f"Transactions:  {len(ledger.transactions)} over {len(months)} months "
        f"({min(months)} to {max(months)})" if months else "Transactions:  0",
        f"Errors:        {len(ledger.errors)}",
        f"Warnings:      {len(ledger.warnings)}",
    ]
    by_code = Counter(found.code for found in ledger.findings)
    for code, count in sorted(by_code.items(), key=lambda item: (item[0] not in errors_of(ledger), item[0])):
        rows = [str(found.row) for found in ledger.findings if found.code == code]
        shown = ", ".join(rows[:10]) + (", ..." if len(rows) > 10 else "")
        kind = "error" if code in errors_of(ledger) else "warning"
        lines.append(f"  [{kind}] {count} x {CODES[code]}. Rows: {shown}")
    return "\n".join(lines)


def errors_of(ledger):
    return {found.code for found in ledger.errors}


def details(ledger):
    """The private report: every finding, with names and values."""
    lines = ["# Ledger validation", "", "Private: contains tickers and values.", ""]
    for severity, found in (("Errors", ledger.errors), ("Warnings", ledger.warnings)):
        lines.append(f"## {severity} ({len(found)})")
        lines.append("")
        lines += [f"- row {f.row}, {f.day}, {f.column or '-'}: [{f.code}] {f.detail}" for f in found]
        lines.append("")
    return "\n".join(lines)

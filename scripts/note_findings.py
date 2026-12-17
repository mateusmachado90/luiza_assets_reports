"""Turn the matching result into findings for the report."""

import re
from dataclasses import dataclass
from datetime import date

from note_matching import Group, is_multiple, same_instrument, same_quantity
from note_text import CENT
from note_types import CDB, EQUITY, WITHHOLDING

MISSING = "In the notes, missing in the ledger"
DIFFERS = "Differs from the note"
AMBIGUOUS = "Ambiguous, check by hand"
INVALID = "Row can't be checked"
NO_NOTE = "In the ledger, no note found"
SUB_CENT = "Same amount as the note, but not rounded to cents (#4)"
CONVENTION = "Convention only, not an error"
ALERTS = (MISSING, DIFFERS, AMBIGUOUS, INVALID, SUB_CENT, NO_NOTE)


@dataclass
class Finding:
    category: str
    day: date | None
    kind: str
    rows: tuple[int, ...] = ()
    columns: tuple[str, ...] = ()
    detail: str = ""  # Values and names. Only the local detailed report shows it.
    sources: tuple[str, ...] = ()


def plain(value):
    return "blank" if value is None else f"{value.normalize():f}"


def describe_trade(trade):
    name = trade.code or trade.symbol or trade.description
    side = "come-cotas" if trade.side == WITHHOLDING else "buy" if trade.side > 0 else "sell"
    return f"{trade.day} {side} {name}: quantity {plain(trade.quantity)}, net {plain(trade.net)}"


def describe_row(row):
    side = "buy" if row.side > 0 else "sell"
    return f"{row.day} {side} {row.ticker}: quantity {plain(row.quantity)}, total {plain(row.total)}"


def sources_of(trades):
    return tuple(sorted({trade.source for trade in trades}))


def build_findings(ledger, result, renames=None):
    findings = [
        Finding(INVALID, day, "", (number,), (column,), f"'{column}' is blank or unknown")
        for number, day, column in ledger.invalid
    ]
    for trades in result.trades_only:
        columns = ("come-cotas",) if trades[0].side == WITHHOLDING else ()
        findings.append(Finding(
            MISSING, trades[0].day, trades[0].kind, columns=columns,
            detail="; ".join(map(describe_trade, trades)), sources=sources_of(trades),
        ))  # fmt: skip
    for row in result.rows_only:
        findings.append(Finding(NO_NOTE, row.day, row.kind, (row.number,), detail=describe_row(row)))
    for trades, rows in result.ambiguous:
        findings.append(Finding(
            AMBIGUOUS, trades[0].day, trades[0].kind, tuple(row.number for row in rows),
            detail="; ".join([*map(describe_trade, trades), *map(describe_row, rows)]),
            sources=sources_of(trades),
        ))  # fmt: skip
    for match in result.matches:
        compare = compare_equity if match.trades[0].kind == EQUITY else compare_single
        errors, conventions = compare(match, renames or {})
        unrounded = {}
        if len(match.rows) == len(match.trades) == 1 and is_only_unrounded(*match.trades, *match.rows):
            if total := errors.pop("Preço total", None):
                unrounded["Preço total"] = total
        for category, found in ((DIFFERS, errors), (SUB_CENT, unrounded), (CONVENTION, conventions)):
            if found:
                findings.append(Finding(
                    category, match.rows[0].day, match.rows[0].kind,
                    tuple(row.number for row in match.rows), tuple(found),
                    "; ".join([match.rows[0].ticker, *(f"{c}: {text}" for c, text in found.items())]),
                    sources_of(match.trades),
                ))  # fmt: skip
    return sorted(findings, key=lambda found: (found.rows[:1] or (0,), found.day or date.min))


def is_only_unrounded(trade, row):
    total = row.total
    if trade.kind == EQUITY or total is None or total == total.quantize(CENT):
        return False
    return abs(total - trade.side * trade.net) < CENT


def compare_common(trade, rows):
    errors = {}
    if rows[0].day != trade.day:
        errors["Data"] = f"ledger {rows[0].day}, note {trade.day}"
    if rows[0].side != trade.side:
        errors["Operação"] = "buy and sell are swapped"
    if any(row.quantity is not None and row.quantity * row.side < 0 for row in rows):
        errors["Qtde"] = "the sign doesn't follow the operation"
    return errors


def compare_equity(match, renames):
    trade, rows = match.trades[0], match.rows
    note, ledger = Group(match.trades), Group(rows)
    errors, conventions = compare_common(trade, rows), {}
    if trade.symbol and renames.get(trade.symbol, trade.symbol) != ledger.symbol:
        text = f"ledger {ledger.symbol}, note {trade.symbol}"
        # A description like "ex-ABCD11" records a rename.
        renamed = re.search(rf"\bex-{trade.symbol}\b", rows[0].description, re.IGNORECASE)
        (conventions if renamed else errors)["Ticker"] = text
    same_gross = abs(note.gross - ledger.gross) < CENT / 2
    if note.size != ledger.size:
        text = f"ledger {plain(ledger.size)}, note {plain(note.size)}"
        adjusted = same_gross and is_multiple(note.size, ledger.size)
        (conventions if adjusted else errors)["Qtde"] = text
    elif not same_gross:
        errors["Preço por cota"] = f"quantity × price: ledger {plain(ledger.gross)}, note {plain(note.gross)}"
    return errors, conventions


def compare_single(match, renames):
    [trade], [row] = match.trades, match.rows
    errors, conventions = compare_common(trade, [row]), {}
    if not same_instrument(trade, row):
        name = f"{trade.issuer} {trade.code}" if trade.kind == CDB else trade.symbol
        errors["Ticker"] = f"ledger {row.ticker}, note {name}"
    if not same_quantity(trade, row):
        text = f"ledger {plain(row.quantity)}, note {plain(trade.quantity)}"
        # A CDB can be kept as 1 x 100 or as 100 x 1.
        units = trade.kind == CDB and is_multiple(trade.quantity, row.size)
        (conventions if units and abs(row.gross - trade.gross) < CENT else errors)["Qtde"] = text
    expected = trade.side * trade.net
    if row.total != expected:
        errors["Preço total"] = f"ledger {plain(row.total)}, note {plain(expected)}"
    return errors, conventions

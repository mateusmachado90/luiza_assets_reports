"""Turn the matching result into findings for the report."""

import re
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from luiza_reports.notes.fields import check_match, check_note_totals, plain
from luiza_reports.notes.matching import Group, is_multiple, same_instrument, same_quantity
from luiza_reports.notes.text import CENT
from luiza_reports.notes.types import BUY, CDB, EQUITY, WITHHOLDING

MISSING = "In the notes, missing in the ledger"
DIFFERS = "Differs from the note"
AMBIGUOUS = "Ambiguous, check by hand"
INVALID = "Row can't be checked"
NO_NOTE = "In the ledger, no note found"
SUB_CENT = "Same amount as the note, but not rounded to cents (#4)"
CONVENTION = "Convention only, not an error"
SUBSCRIPTION = "Subscription, no note expected"
BAD_SUBSCRIPTION = "Subscription with unexpected values"
CAIXINHA_MISSING = "In the Caixinha statement, missing in the ledger"
CAIXINHA_DIFFERS = "Differs from the Caixinha statement"
CAIXINHA_NO_MOVEMENT = "In the ledger, no movement in the Caixinha statement"
FUND_BALANCE = "Fund quotas differ from the statement balance"
ALERTS = (MISSING, DIFFERS, AMBIGUOUS, INVALID, SUB_CENT, NO_NOTE, BAD_SUBSCRIPTION,
          CAIXINHA_MISSING, CAIXINHA_DIFFERS, CAIXINHA_NO_MOVEMENT, FUND_BALANCE)  # fmt: skip


@dataclass
class Finding:
    category: str
    day: date | None
    kind: str
    rows: tuple[int, ...] = ()
    columns: tuple[str, ...] = ()
    detail: str = ""  # Values and names. Only the local detailed report shows it.
    sources: tuple[str, ...] = ()
    id: str = ""
    acknowledged: bool = False


def describe_trade(trade):
    name = trade.code or trade.symbol or trade.description
    side = "come-cotas" if trade.side == WITHHOLDING else "buy" if trade.side > 0 else "sell"
    return f"{trade.day} {side} {name}: quantity {plain(trade.quantity)}, net {plain(trade.net)}"


def describe_row(row):
    side = "come-cotas" if row.side == WITHHOLDING else "buy" if row.side > 0 else "sell"
    return f"{row.day} {side} {row.ticker}: quantity {plain(row.quantity)}, total {plain(row.total)}"


def sources_of(trades):
    return tuple(sorted({trade.source for trade in trades}))


def no_splits(ticker, day):
    return 1


def build_findings(ledger, result, renames=None, notes=(), split_factor=no_splits):
    """split_factor(ticker, day) is Config.split_factor: units today per unit on that day."""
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
        if row.subscription:
            problems = subscription_problems(row)
            category = BAD_SUBSCRIPTION if problems else SUBSCRIPTION
            detail = "; ".join([describe_row(row), *(f"{c}: {text}" for c, text in problems.items())])
            findings.append(Finding(category, row.day, row.kind, (row.number,), tuple(problems), detail))
        else:
            findings.append(Finding(NO_NOTE, row.day, row.kind, (row.number,), detail=describe_row(row)))
    for trades, rows in result.ambiguous:
        findings.append(Finding(
            AMBIGUOUS, trades[0].day, trades[0].kind, tuple(row.number for row in rows),
            detail="; ".join([*map(describe_trade, trades), *map(describe_row, rows)]),
            sources=sources_of(trades),
        ))  # fmt: skip
    differences = {}  # By rows, so each set of rows gets one finding.
    for match in result.matches:
        if match.trades[0].kind == EQUITY:
            errors, conventions = compare_equity(match, renames or {}, split_factor)
        else:
            errors, conventions = compare_single(match, renames or {})
        for column, text in check_match(match).items():
            errors[column] = f"{errors[column]}; {text}" if column in errors else text
        unrounded = {}
        if len(match.rows) == len(match.trades) == 1 and is_only_unrounded(*match.trades, *match.rows):
            if total := errors.pop("Preço total", None):
                unrounded["Preço total"] = total
        if errors:
            differences[tuple(match.rows)] = (match.trades, errors)
        for category, found in ((SUB_CENT, unrounded), (CONVENTION, conventions)):
            if found:
                findings.append(difference(category, match.trades, match.rows, found))
    for trades, rows, errors in check_note_totals(notes, result.matches):
        known = differences.get(tuple(rows), (trades, {}))[1]
        for column, text in errors.items():
            known[column] = f"{known[column]}; {text}" if column in known else text
        differences[tuple(rows)] = (trades, known)
    for rows, (trades, errors) in differences.items():
        findings.append(difference(DIFFERS, trades, rows, errors))
    return sorted(findings, key=lambda found: (found.rows[:1] or (0,), found.day or date.min))


def subscription_problems(row):
    """Without a note, a subscription can still be checked for the shape of a primary offer."""
    problems = {}
    if row.kind != EQUITY:
        problems["Categoria"] = "subscriptions are of stocks or FIIs"
    if row.side != BUY or row.day_trade:
        problems["Operação"] = "a subscription is a purchase"
    if row.size == 0 or row.size != row.size.to_integral_value() or row.quantity < 0:
        problems["Qtde"] = "not a positive whole number of units"
    for column, fee in (("Taxa liquidação", row.settlement), ("Taxa emolumentos", row.exchange)):
        if fee:
            problems[column] = f"{plain(fee)}, but a public offer has no B3 trading fees"
    # The sheet's own formula: quantity x price + fees + IRRF.
    signed = (row.quantity or 0) * (row.price or 0)
    expected = signed + row.settlement + row.exchange + row.tax
    if row.total is None or abs(row.total - expected) >= CENT / 2:
        problems["Preço total"] = f"{plain(row.total)}, but quantity x price + fees is {plain(expected)}"
    return problems


def difference(category, trades, rows, found):
    tickers = ", ".join(dict.fromkeys(row.ticker for row in rows))
    return Finding(
        category, rows[0].day, rows[0].kind, tuple(row.number for row in rows), tuple(found),
        "; ".join([tickers, *(f"{column}: {text}" for column, text in found.items())]),
        sources_of(trades),
    )  # fmt: skip


def is_only_unrounded(trade, row):
    total = row.total
    if trade.kind == EQUITY or total is None or total == total.quantize(CENT):
        return False
    return abs(total - trade.side * trade.net) < CENT


def compare_common(trade, rows):
    errors, conventions = {}, {}
    if rows[0].day != trade.day:
        text = f"ledger {rows[0].day}, note {trade.day}"
        if all(row.fgc for row in rows):
            conventions["Data"] = f"{text}, accepted because the row is marked FGC"
        else:
            errors["Data"] = text
    if rows[0].side != trade.side:
        errors["Operação"] = "buy and sell are swapped"
    if any(row.quantity is not None and row.quantity * row.side < 0 for row in rows):
        errors["Qtde"] = "the sign doesn't follow the operation"
    return errors, conventions


def compare_equity(match, renames, split_factor=no_splits):
    trade, rows = match.trades[0], match.rows
    note, ledger = Group(match.trades), Group(rows)
    errors, conventions = compare_common(trade, rows)
    if not trade.symbol:
        conventions["Ticker"] = f"not checked, the note only prints a name: {trade.description}"
    if trade.symbol and renames.get(trade.symbol, trade.symbol) != ledger.symbol:
        text = f"ledger {ledger.symbol}, note {trade.symbol}"
        # A description like "ex-ABCD11" records a rename.
        renamed = re.search(rf"\bex-{trade.symbol}\b", rows[0].description, re.IGNORECASE)
        (conventions if renamed else errors)["Ticker"] = text
    same_gross = abs(note.gross - ledger.gross) < CENT / 2
    if note.size != ledger.size:
        text = f"ledger {plain(ledger.size)}, note {plain(note.size)}"
        factor = Fraction(split_factor(ledger.symbol, trade.day))
        if same_gross and factor != 1 and Fraction(note.size) * factor == Fraction(ledger.size):
            conventions["Qtde"] = f"{text}, adjusted for the splits after the trade (x{factor})"
        elif same_gross and is_multiple(note.size, ledger.size):
            # Looks like a split, but none is known. A typo could look the same.
            errors["Qtde"] = f"{text}, a whole multiple, but no known split explains it"
        else:
            errors["Qtde"] = text
    elif not same_gross:
        errors["Preço por cota"] = f"quantity × price: ledger {plain(ledger.gross)}, note {plain(note.gross)}"
    return errors, conventions


def compare_single(match, renames):
    [trade], [row] = match.trades, match.rows
    errors, conventions = compare_common(trade, [row])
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

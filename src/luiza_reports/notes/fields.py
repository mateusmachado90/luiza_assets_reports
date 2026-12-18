"""Checks of the fields that matching doesn't compare: fees, IRRF, prices and CDB terms."""

import re
from decimal import Decimal

from luiza_reports.notes.matching import MATURITY, same_issuer
from luiza_reports.notes.text import CENT
from luiza_reports.notes.types import BUY, CDB, EQUITY, TREASURY

RATE = re.compile(r"(\d+(?:,\d+)?) ?%")


def plain(value):
    return "blank" if value is None else f"{value.normalize():f}"


def versus(ledger, note):
    return f"ledger {plain(ledger)}, note {plain(note)}"


def check_match(match):
    """Return the differences of one match, by column."""
    trade, row = match.trades[0], match.rows[0]
    return check_equity(match) if trade.kind == EQUITY else check_single(trade, row)


def check_equity(match):
    errors = {}
    marked = any(trade.day_trade for trade in match.trades)
    if marked != any(row.day_trade for row in match.rows):
        errors["Operação"] = "day trade on only one side"
    for row in match.rows:
        if row.side == BUY and row.tax:
            errors["IRRF"] = "a purchase has IRRF"
        # The sheet's formula: quantity x price + fees + IRRF.
        expected = row.side * row.gross + row.settlement + row.exchange + row.tax
        if row.total is None or abs(row.total - expected) >= CENT:
            errors["Preço total"] = (
                f"ledger {plain(row.total)}, its own columns add up to {plain(expected)}"
            )
    return errors


def check_single(trade, row):
    errors = {}
    if row.tax != trade.tax:
        errors["IRRF"] = versus(row.tax, trade.tax)
    # Only stock exchange notes charge these fees.
    for column, fee in (("Taxa liquidação", row.settlement), ("Taxa emolumentos", row.exchange)):
        if fee:
            errors[column] = versus(fee, Decimal(0))
    if trade.kind == TREASURY and trade.side == BUY and trade.price is not None:
        if row.price is None or row.price.quantize(CENT) != trade.price.quantize(CENT):
            errors["Preço por cota"] = versus(row.price, trade.price)
    elif abs(row.gross - trade.gross) >= CENT:
        # CDB and fund notes often round the unit price, so compare quantity x price.
        errors["Preço por cota"] = f"quantity × price: {versus(row.gross, trade.gross)}"
    if trade.kind == CDB:
        terms = []
        if not same_issuer(trade, row):  # The code can match while the name is wrong.
            terms.append(f"issuer: ledger {row.ticker}, note {trade.issuer}")
        maturity = trade.maturity and trade.maturity.strftime("%d/%m/%Y")
        if (found := MATURITY.search(row.ticker)) and maturity and found[1] != maturity:
            terms.append(f"maturity: ledger {found[1]}, note {maturity}")
        rates = [Decimal(rate.replace(",", ".")) for rate in RATE.findall(row.ticker)]
        if rates and trade.rates and not set(rates) & set(trade.rates):
            terms.append(f"rate: ledger {plain(rates[0])}, note {plain(trade.rates[0])}")
        if terms:
            errors["Ticker"] = "; ".join(terms)
    return errors


def check_note_totals(notes, matches):
    """Compare fees and net per note, as notes don't split them per trade.

    Notes that share a row are compared together. A note with a trade that has
    no row is skipped, as that trade is already reported.
    Return (trades, rows, differences) for each set that differs.
    """
    match_of = {trade: match for match in matches for trade in match.trades}
    notes = [note for note in notes if note.trades and note.trades[0].kind == EQUITY]
    note_of = {trade: note for note in notes for trade in note.trades}
    done, results = set(), []
    for start in notes:
        if start in done:
            continue
        group, linked, complete = [start], [], True
        done.add(start)
        for note in group:  # The list grows while it's walked.
            for trade in note.trades:
                if trade not in match_of:
                    complete = False
                    continue
                match = match_of[trade]
                if match in linked:
                    continue
                linked.append(match)
                for other in match.trades:
                    if note_of[other] not in done:
                        done.add(note_of[other])
                        group.append(note_of[other])
        if not complete:
            continue
        rows = sorted((row for match in linked for row in match.rows), key=lambda row: row.number)
        if errors := compare_totals(group, rows):
            results.append(([trade for note in group for trade in note.trades], rows, errors))
    return results


def compare_totals(notes, rows):
    columns = {
        "Taxa liquidação": (sum(row.settlement for row in rows), sum(n.settlement for n in notes)),
        "Taxa emolumentos": (sum(row.exchange for row in rows), sum(n.exchange for n in notes)),
        "Preço total": (sum(row.total or Decimal(0) for row in rows), sum(n.net for n in notes)),
    }
    return {
        column: versus(ledger, note)
        for column, (ledger, note) in columns.items()
        if abs(ledger - note) >= CENT / 2
    }

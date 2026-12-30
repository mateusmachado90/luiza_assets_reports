"""Match the trades of the notes with the ledger rows, in both directions."""

import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from luiza_reports.notes.fixed_income import CDB_CODE
from luiza_reports.notes.ledger import LedgerRow, words
from luiza_reports.notes.pairing import pair
from luiza_reports.notes.text import CENT
from luiza_reports.notes.types import CDB, EQUITY, FUND, TREASURY, WITHHOLDING, Trade

# How far apart a note and its row can be and still be reported as a date difference.
DATE_WINDOW_DAYS = 15
HALF_CENT = CENT / 2
GENERIC_ISSUER_WORDS = {"BANCO", "BCO", "CDB", "SA", "DE", "DO", "DA", "FINANCEIRA", "VENC"}
MATURITY = re.compile(r"Venc\.? ?(\d\d/\d\d/\d{4})")


@dataclass(eq=False)
class Group:
    """Trades or rows compared as one: partial fills, or rows that split them."""

    items: list

    def __post_init__(self):
        first = self.items[0]
        self.day, self.side = first.day, first.side
        self.gross = sum(item.gross for item in self.items)
        if isinstance(first, Trade):
            self.symbol = first.symbol
            self.size = sum(item.quantity for item in self.items)
        else:
            self.symbol = first.ticker.upper()
            self.size = sum(item.size for item in self.items)
            self.fgc = all(item.fgc for item in self.items)


@dataclass(eq=False)
class Match:
    trades: list[Trade]
    rows: list[LedgerRow]


@dataclass
class Result:
    matches: list[Match]
    trades_only: list[list[Trade]]  # In the notes, not in the ledger.
    rows_only: list[LedgerRow]  # In the ledger, with no note.
    ambiguous: list[tuple[list[Trade], list[LedgerRow]]]


def match_all(notes, rows, renames=None):
    result = Result([], [], [], [])
    trades = [trade for note in notes for trade in note.trades]
    match_equity(
        [trade for trade in trades if trade.kind == EQUITY],
        [row for row in rows if row.kind == EQUITY],
        renames or {}, result,
    )  # fmt: skip
    for kind in (CDB, TREASURY, FUND):
        found = [trade for trade in trades if trade.kind == kind]
        if kind == FUND:
            found = without_repeated_evidence(found)
        match_single(kind, found, [row for row in rows if row.kind == kind], result)
    result.rows_only.sort(key=lambda row: row.number)
    result.trades_only.sort(key=lambda group: group[0].day)
    return result


def without_repeated_evidence(trades):
    """A fund trade can be both on a note and on a monthly statement. Keep it once."""
    kept, also_in = [], defaultdict(set)
    # The most precise quotas first, so they are the ones that stay.
    for trade in sorted(trades, key=lambda item: item.quantity.as_tuple().exponent):
        for other in kept:
            if (
                (trade.day, trade.side, trade.gross, trade.net)
                == (other.day, other.side, other.gross, other.net)
                and abs(trade.quantity - other.quantity) < CENT
                and trade.source not in {other.source} | also_in[other]
            ):
                also_in[other].add(trade.source)
                break
        else:
            kept.append(trade)
    return kept


def is_multiple(one, other):
    """Whether the quantities differ by a whole factor, as after a split."""
    small, large = sorted((one, other))
    return small > 0 and large != small and large % small == 0


def near(note, row):
    return row.fgc or abs((note.day - row.day).days) <= DATE_WINDOW_DAYS


def match_equity(trades, rows, renames, result):
    note_groups, row_groups = defaultdict(list), defaultdict(list)
    for trade in trades:
        # Notes without tickers: the company name, without the observation marks.
        instrument = trade.symbol or re.sub(r"[\s@#]+$", "", trade.description)
        note_groups[trade.day, trade.side, instrument].append(trade)
    for row in rows:
        row_groups[row.day, row.side, row.ticker.upper()].append(row)

    def same_ticker(note, row):
        return note.symbol is not None and renames.get(note.symbol, note.symbol) == row.symbol

    def same_trade(note, row):
        return (note.day, note.side) == (row.day, row.side)

    def same_gross(note, row):
        return abs(note.gross - row.gross) < HALF_CENT

    rules = (
        lambda n, r: same_trade(n, r) and same_ticker(n, r) and n.size == r.size and same_gross(n, r),
        lambda n, r: same_trade(n, r) and same_ticker(n, r) and same_gross(n, r)
        and is_multiple(n.size, r.size),
        lambda n, r: same_trade(n, r) and n.symbol is None and n.size == r.size and same_gross(n, r),
        # A renamed or wrong ticker.
        lambda n, r: same_trade(n, r) and n.symbol is not None and same_gross(n, r)
        and (n.size == r.size or is_multiple(n.size, r.size)),
        lambda n, r: same_trade(n, r) and same_ticker(n, r),
        lambda n, r: n.day == r.day and same_ticker(n, r) and n.size == r.size and same_gross(n, r),
        lambda n, r: n.side == r.side and near(n, r) and same_ticker(n, r) and n.size == r.size
        and same_gross(n, r),
    )  # fmt: skip
    pairs, notes_left, rows_left, ambiguous = pair(
        [Group(items) for items in note_groups.values()],
        [Group(items) for items in row_groups.values()],
        rules,
        lambda group: (group.day, group.side, group.symbol or group.items[0].description,
                       group.size, group.gross),
        lambda group: (group.day, group.side, group.symbol, group.size, group.gross),
    )  # fmt: skip
    result.matches += [Match(note.items, row.items) for note, row in pairs]
    result.trades_only += [group.items for group in notes_left]
    result.rows_only += [row for group in rows_left for row in group.items]
    result.ambiguous += [
        ([t for group in lefts for t in group.items], [r for group in rights for r in group.items])
        for lefts, rights in ambiguous
    ]


def same_issuer(trade, row):
    issuer = {word for word in words(trade.issuer) if len(word) > 1} - GENERIC_ISSUER_WORDS
    return bool(issuer & set(words(row.ticker)))


def same_instrument(trade, row):
    if trade.kind == CDB:
        if code := CDB_CODE.search(row.description):  # The code decides when the row has it.
            return code[0] == trade.code
        return same_issuer(trade, row)
    if trade.kind == TREASURY:
        return words(trade.symbol) == words(row.ticker)
    return words(trade.symbol or "")[:3] == words(row.ticker)[:3]


def same_quantity(trade, row):
    if row.quantity is None:
        return False
    if trade.kind != FUND:
        return trade.quantity == row.size
    # Fund notes print fewer decimals than the ledger keeps.
    precision = Decimal(1).scaleb(min(trade.quantity.as_tuple().exponent, 0))
    return abs(trade.quantity - row.size) < precision


def same_amount(trade, row):
    if row.side == WITHHOLDING:  # Come-cotas moves no cash: its amount is the tax, in IRRF.
        return abs(row.tax - trade.gross) < CENT
    return row.total is not None and abs(abs(row.total) - trade.net) < CENT


def same_maturity(trade, row):
    found = MATURITY.search(row.ticker)
    return bool(found and trade.maturity and found[1] == trade.maturity.strftime("%d/%m/%Y"))


def match_single(kind, trades, rows, result):
    def on_day(trade, row):
        return trade.side == row.side and trade.day == row.day and same_instrument(trade, row)

    def close(trade, row):
        return trade.side == row.side and near(trade, row) and same_instrument(trade, row)

    rules = [
        lambda t, r: on_day(t, r) and same_quantity(t, r) and same_amount(t, r) and same_maturity(t, r),
        lambda t, r: on_day(t, r) and same_quantity(t, r) and same_amount(t, r),
        lambda t, r: on_day(t, r) and same_amount(t, r),
        lambda t, r: on_day(t, r) and same_quantity(t, r),
        lambda t, r: close(t, r) and same_quantity(t, r) and same_amount(t, r),
        lambda t, r: close(t, r) and same_amount(t, r),
        on_day,
        # A wrong operation.
        lambda t, r: t.day == r.day and t.side not in (r.side, WITHHOLDING) and same_instrument(t, r)
        and same_quantity(t, r) and same_amount(t, r),
    ]  # fmt: skip
    if kind != FUND:  # A wrong name.
        rules.append(
            lambda t, r: (t.day, t.side) == (r.day, r.side) and same_quantity(t, r) and same_amount(t, r)
        )
    pairs, trades_left, rows_left, ambiguous = pair(
        trades, rows, rules,
        lambda trade: (trade.day, trade.side, trade.symbol, trade.code, trade.quantity, trade.net),
        lambda row: (row.day, row.side, row.ticker, row.description, row.quantity, row.total),
    )  # fmt: skip
    result.matches += [Match([trade], [row]) for trade, row in pairs]
    result.trades_only += [[trade] for trade in trades_left]
    result.rows_only += rows_left
    result.ambiguous += ambiguous

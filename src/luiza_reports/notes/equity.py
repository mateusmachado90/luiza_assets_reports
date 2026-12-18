"""Parser of the stock exchange notes (SINACOR and Nu's variants of it)."""

import re
from decimal import Decimal

from luiza_reports.notes.text import check, day, find, number
from luiza_reports.notes.types import BUY, EQUITY, SELL, Note, Trade

MARKET = re.compile(r"^(BOVESPA|B3 RV LISTADO) ")
FILL = re.compile(
    r"^(?P<market>BOVESPA|B3 RV LISTADO) (?P<side>[CV]) (?P<spec>.*?)\s*"
    r"(?P<quantity>[\d.]+) (?:R\$ )?(?P<price>[\d.]+,\d\d) (?:R\$ )?(?P<gross>[\d.]+,\d\d) [DC]$"
)
TICKER = re.compile(r"\b([A-Z][A-Z0-9]{3}\d{1,2})F?\b")
# The observation column is the last word of the specification. D marks a day trade.
DAY_TRADE = re.compile(r"\s[@#28]*D[@#]*$")
AMOUNT = r" (-?(?:R\$ )?-?[\d.]+,\d\d)"
OTHER_CHARGES = (
    r"Taxa de Registro", r"Taxa A\.N\.A\.", r"\bCorretagem", r"\bOutras",
)  # fmt: skip


def parse_equity(pages, source):
    notes, pending = [], []
    for page in pages:
        pending.append(page)
        if "Líquido para" in page:  # Only the last page of each note has the net total.
            notes.append(parse_note(pending, source))
            pending = []
    check(not any("C/V" in page or "Pregão" in page for page in pending), "note without net total")
    check(notes, "note without net total")
    return notes


def header(page):
    found = find(r"Data [Pp]regão[^\n]*\n[^\n]*?(\d\d/\d\d/\d{4})", page, "trade date")
    ids = (
        r"Nr\. Nota Folha Data pregão\n(\d+)",
        r"Número da nota Data Pregão\n.*?(\d+) \d\d/\d\d/\d{4}",
        r"Número da nota\n.*?(\d+)$",
    )
    for pattern in ids:
        if note_id := re.search(pattern, page, re.MULTILINE):
            return day(found[1]), note_id[1]
    check(False, "note number not found")


def charge(label, text):
    found = re.search(label + AMOUNT, text)
    return abs(number(found[1])) if found else Decimal(0)


def parse_note(pages, source):
    when, note_id = header(pages[0])
    # Continuation pages repeat the header, except pages that hold only the footer.
    for page in pages[1:]:
        if re.search(r"Data [Pp]regão", page):
            check(header(page) == (when, note_id), "pages of different notes are mixed")

    trades = []
    for page in pages:
        lines = page.split("\n")
        for index, line in enumerate(lines):
            if MARKET.match(line):
                trades.append(parse_fill(lines, index, when, source))
    check(trades, "note without trades")

    text = "\n".join(pages)
    for side, label in ((BUY, "Compras à vista"), (SELL, "Vendas à vista")):
        printed = abs(number(find(label + AMOUNT, text, label)[1]))
        read = sum(trade.gross for trade in trades if trade.side == side)
        check(read == printed, "trades do not add up to the printed total")

    settlement = charge(r"Taxa de [Ll]iquidação(?:/CCP)?", text)
    exchange = charge("Emolumentos", text) + charge("Taxa de Transferência de Ativos", text)
    others = sum(charge(label, text) for label in OTHER_CHARGES)
    invested = sum(trade.side * trade.gross for trade in trades) + settlement + exchange + others

    found = find(r"Líquido para \S+ (-?(?:R\$ )?-?[\d.]+,\d\d)(?: ([DC]))?", text, "net total")
    net = number(found[1])  # Printed from the client's side: negative or D is money paid.
    if found[2]:
        net = abs(net) * (-1 if found[2] == "D" else 1)
    check(invested == -net, "fees and trades do not add up to the net total")
    return Note("equity", ("equity", when, note_id), source, trades, settlement, exchange, -net)


def parse_fill(lines, index, when, source):
    found = FILL.match(lines[index])
    check(found, "trade line not understood")
    spec = found["spec"]
    if not spec:  # A long specification wraps to the lines above and below the numbers.
        around = lines[max(index - 1, 0):index] + lines[index + 1:index + 2]
        spec = " ".join(line for line in around if not MARKET.match(line))
    quantity, price, gross = (number(found[key]) for key in ("quantity", "price", "gross"))
    check(quantity * price == gross, "trade line does not multiply out")
    # The "B3 RV LISTADO" layout prints company names instead of tickers.
    ticker = TICKER.search(spec) if found["market"] == "BOVESPA" else None
    return Trade(
        EQUITY, when, BUY if found["side"] == "C" else SELL, quantity, gross, gross, source,
        symbol=ticker[1] if ticker else None, description=spec, price=price,
        day_trade=bool(DAY_TRADE.search(spec)),
    )  # fmt: skip

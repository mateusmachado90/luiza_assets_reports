"""Parsers of the investment fund notes and monthly statements."""

import re

from luiza_reports.notes.text import CENT, check, day, dot_number, find, number
from luiza_reports.notes.types import BUY, FUND, SELL, WITHHOLDING, Note, Trade

MOVEMENTS = {"Compra por aplicação": BUY, "Resgate": SELL, "Come cotas": WITHHOLDING}
MOVEMENT = re.compile(
    r"^(\d\d/\d\d/\d{4}) (.+?) R\$ (\S+) R\$ (\S+) R\$ (\S+) R\$ (\S+) ([\d.,]+)$"
)


def parse_fund_note(pages, source):
    text = "\n".join(pages)
    note_id = find(r"^(\d+)\nInvestimento$", text, "note number")[1]
    name = find(r"^Fundo CNPJ Fundo\n(.+) [\d.]+/\d{4}-\d\d$", text, "fund name")[1]
    operation = find(r"^(APLICAÇÃO|RESGATE) (\d\d/\d\d/\d{4})$", text, "operation")
    units = find(r"Valor da Cota\n(\S+) R\$ (\S+)$", text, "quotas")
    gross = number(find(r"Valor da Operação\nR\$ (\S+)$", text, "gross value")[1])
    totals = find(
        r"Valor Líquido\nR\$ (\S+) (?:R\$ )?(\S+) R\$ (\S+) R\$ (\S+)$", text, "net value"
    )
    quantity, price = number(units[1]), number(units[2])
    tax, other, iof, net = (number(value) for value in totals.groups())
    # This layout shows quotas with two decimals only.
    check(abs(quantity * price - gross) <= price * CENT + CENT, "fund does not multiply out")
    check(gross - tax - other - iof == net, "fund taxes do not add up to the net value")
    trade = Trade(
        FUND, day(operation[2]), BUY if operation[1] == "APLICAÇÃO" else SELL,
        quantity, gross, net, source, symbol=name, price=price, tax=tax + other + iof,
    )  # fmt: skip
    return [Note("fund note", ("fund-note", note_id), source, [trade])]


def parse_fund_statement(pages, source):
    text = "\n".join(pages)
    period = find(r"Período: ([A-Z]{3} \d{4})", text, "period")[1]
    trades, fund, completed, sections = [], None, False, 0
    for line in text.split("\n"):
        if line.startswith("Classe: "):
            fund, completed = line.removeprefix("Classe: ").split(" CNPJ:")[0], False
        elif line.startswith("Transações concluídas"):
            completed, sections = True, sections + 1
        elif line.startswith("Transações em processamento"):
            completed = False  # These appear as completed in a later statement.
        elif completed and re.match(r"\d\d/\d\d/\d{4} ", line):
            found = MOVEMENT.match(line)
            check(found and found[2] in MOVEMENTS and fund, "statement line not understood")
            side = MOVEMENTS[found[2]]
            gross, iof, tax, net = (number(found[index]) for index in (3, 4, 5, 6))
            if side != WITHHOLDING:  # Come-cotas prints the tax itself as gross and net.
                check(gross - iof - tax == net, "statement taxes do not add up")
            trades.append(Trade(
                FUND, day(found[1]), side, dot_number(found[7]), gross, net, source,
                symbol=fund, tax=tax + iof,
            ))  # fmt: skip
    check(sections, "statement without a transactions section")
    movements = tuple(sorted(
        (trade.day, trade.side, trade.quantity, trade.gross) for trade in trades
    ))  # fmt: skip
    return [Note("fund statement", ("statement", period, fund, movements), source, trades)]

"""Parsers of the CDB notes (Nu and XP) and the Tesouro Direto notes."""

import re
from decimal import Decimal

from luiza_reports.notes.text import CENT, check, day, find, number, optional_number
from luiza_reports.notes.types import BUY, CDB, SELL, TREASURY, Note, Trade

CDB_CODE = re.compile(r"\bCDB(?=[A-Z]*\d)[A-Z0-9]{8}\b")


def parse_treasury(pages, source):
    text = "\n".join(pages)
    operation = find(
        r"^\S+ (?:Liquidado|Em Liquidação) (Compra|Venda|Resgate) (\d\d/\d\d/\d{4})$",
        text, "operation",
    )  # fmt: skip
    # A long bond title wraps below its row and into the line of the total's label.
    item = find(
        r"^(Tesouro .+?) ([\d.,]+) ([\d.,]+) R\$.*\n((?:.*\n){0,3}?.*?)Valor Total\n([\d.,]+)$",
        text, "bond",
    )  # fmt: skip
    title = " ".join(f"{item[1]} {item[4]}".split())
    protocol = find(r"^protocolo\n(\d+)$", text, "protocol")[1]
    price, quantity = number(item[2]), number(item[3])
    gross = number(item[5])
    # The printed unit price is rounded, so the product can be off by about a cent.
    check(abs(quantity * price - gross) <= quantity * CENT + CENT, "bond does not multiply out")
    trade = Trade(
        TREASURY, day(operation[2]), BUY if operation[1] == "Compra" else SELL,
        quantity, gross, gross, source, symbol=title, price=price,
    )  # fmt: skip
    return [Note("treasury", ("treasury", protocol), source, [trade])]


def parse_nu_cdb(pages, source):
    text = "\n".join(pages)
    # Named from the broker's side: VENDA FINAL is the client buying. Others fail on purpose.
    operation = find(
        r"^Nota de Local Emissor\n(VENDA FINAL|RESGATE) (?:São Paulo )?(.+)$", text, "operation"
    )
    side = BUY if operation[1] == "VENDA FINAL" else SELL
    when = day(find(r"CNPJ Emissor\n(?:\d+ )?(\d\d/\d\d/\d{4})", text, "operation date")[1])
    note_id = find(r"(\d+-\d\d/\d{4})$", text, "note number")[1]
    terms = find(r"^% do Indexador .*\n([\d.]+) % .* (\d\d/\d\d/\d{4})$", text, "terms")
    coupon = find(r"([\d.]+) % (?:CDI|PRÉ|IPC-?A)", text, "rate")[1]
    values = find(r"Rendimentos\n([\d.,]+) R\$ (\S+) R\$ (\S+)", text, "values")
    totals = find(
        r"Especificação/Observação\n(?:R\$ )?(\S+) (?:R\$ )?(\S+) (?:R\$ )?(\S+) R\$ (\S+)",
        text, "net value",
    )  # fmt: skip
    quantity, price, gross = (number(value) for value in values.groups())
    tax, other, iof = (optional_number(value) for value in totals.groups()[:3])
    net = number(totals[4])
    # This layout rounds the unit price to cents.
    check(abs(quantity * price - gross) <= quantity * CENT + CENT, "CDB does not multiply out")
    check(gross - tax - other - iof == net, "CDB taxes do not add up to the net value")
    trade = Trade(
        CDB, when, side, quantity, gross, net, source,
        tax=tax + other + iof, code=find(CDB_CODE, text, "CDB code", 0)[0],
        issuer=operation[2], maturity=day(terms[2]),
        # With a spread or a fixed rate, the coupon is the rate. Otherwise it's the % of the index.
        rates=(Decimal(coupon) or Decimal(terms[1]),),
    )  # fmt: skip
    return [Note("Nu CDB", ("nu-cdb", note_id), source, [trade])]


def parse_xp_cdb(pages, source):
    text = "\n".join(pages)
    operation = find(r"^(COMPRA|VENDA|RESGATE) (\d+) (\d\d/\d\d/\d{4})$", text, "operation")
    issuer = find(
        r"^Emissor Indexador Carência\n(.+) \S+ \d\d/\d\d/\d{4}$", text, "issuer"
    )[1]  # fmt: skip
    maturity = find(
        r"^Ativo Taxa de Emissão Vencimento\n.* (\d\d/\d\d/\d{4})$", text, "maturity"
    )[1]  # fmt: skip
    values = find(r"Valor líquido\n(\S+) (\S+) (\S+) (\S+) (\S+) (\S+)$", text, "values")
    quantity, price, gross, iof, tax, net = (number(value) for value in values.groups())
    rate = find(r"^Taxa do Negócio\n(.+)$", text, "rate")[1]
    check(abs(quantity * price - gross) < CENT, "CDB does not multiply out")
    check(gross - tax - iof == net, "CDB taxes do not add up to the net value")
    trade = Trade(
        CDB, day(operation[3]), BUY if operation[1] == "COMPRA" else SELL,
        quantity, gross, net, source, price=price, tax=tax + iof,
        code=find(CDB_CODE, text, "CDB code", 0)[0], issuer=issuer, maturity=day(maturity),
        rates=tuple(number(value) for value in re.findall(r"(\d+(?:,\d+)?) ?%", rate)),
    )  # fmt: skip
    return [Note("XP CDB", ("xp-cdb", operation[2]), source, [trade])]

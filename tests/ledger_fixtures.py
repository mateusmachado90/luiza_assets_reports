"""Synthetic ledger rows and trades for the note checker tests."""

from datetime import date
from decimal import Decimal

from luiza_reports.notes.types import BUY, CDB, EQUITY, Note, Trade
from luiza_reports.sources.sheet import COLUMNS

DAY = date(2029, 1, 2)


def decimal(value):
    return None if value is None else Decimal(str(value))


def row(ticker="TEST3", quantity=2, price=10, total=20, *, category="RV-Ações", classe="Ações Brasil",
        operation="Compra", day=DAY, settlement=None, exchange=None, tax=None, description=None):
    values = [day, operation, ticker, classe, category, decimal(quantity), decimal(price),
              decimal(settlement), decimal(exchange), decimal(total), decimal(tax), description]
    return dict(zip(COLUMNS, values, strict=True))


def trade(symbol="TEST3", quantity=2, gross=20, *, kind=EQUITY, side=BUY, day=DAY, net=None,
          source="note.pdf", **other):
    net = gross if net is None else net
    return Trade(kind, day, side, decimal(quantity), decimal(gross), decimal(net), source,
                 symbol=symbol, **other)


def cdb(**other):
    values = dict(symbol=None, quantity=50, gross=50, kind=CDB, code="CDB1TESTE00",
                  issuer="BANCO FICTICIO", maturity=date(2031, 1, 2))
    return trade(**(values | other))


def cdb_row(**other):
    values = dict(ticker="BANCO FICTICIO Venc. 02/01/2031 111% CDI", quantity=50, price=1,
                  total=50, category="RF-CDB")
    return row(**(values | other))


def note(*trades, settlement=0, exchange=0, identity="1"):
    net = sum(t.side * t.net for t in trades) + decimal(settlement) + decimal(exchange)
    return Note("equity", (identity,), "note.pdf", list(trades), decimal(settlement),
                decimal(exchange), net)

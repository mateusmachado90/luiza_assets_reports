"""Values of CDBs, Caixinha and Nu Reserva, estimated from their terms (issue #12).

CDBs and Nu Reserva have no statement to compare with, so their values are estimates, before tax,
and must be labeled that way. Nothing is corrected: what can't be valued is listed, with the reason.

- **CDB** (`RF-CDB`): each purchase accrues at the contract's terms from the amount paid, until
  maturity. Sales take the oldest units first. After maturity the value stays at the maturity
  value, and a warning says there is no redemption in the ledger.
- **Caixinha** (`RF-RDB`): the gross balance in its statement, on the days one covers. After the last
  statement, that balance and the ledger's later movements accrue at the CDI percent in its name.
  With no statement, every deposit and withdrawal does. A statement row has the interest up to the
  business day before (notes/caixinha.py), so it is taken as is on its own day, a day of interest behind.
- **Nu Reserva** (`RF-Fundo-DI`): the quotas held, times the last quota price in the ledger,
  grown by the CDI since that price. The quotas are right only if every come-cotas is in the
  ledger (issue #24), as a Venda with total 0 (README, "Fund come-cotas and statements").
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from luiza_reports.ledger.categories import DI_FUND, RDB
from luiza_reports.valuation.terms import CDI_PERCENT, Terms, TermsError, parse_terms

ZERO = Decimal(0)
CDB = "RF-CDB"
FULL_CDI = Terms(CDI_PERCENT, Decimal(100), None)
PAST_MATURITY, NEGATIVE, NO_TERMS, OVERSOLD = "past-maturity", "negative-balance", "unknown-terms", "oversold"


@dataclass(frozen=True)
class FixedIncomeWarning:
    code: str
    ticker: str
    row: int | None
    detail: str


@dataclass
class Valuation:
    day: date
    values: dict[str, Decimal] = field(default_factory=dict)  # Ticker -> value in R$, before tax.
    warnings: list[FixedIncomeWarning] = field(default_factory=list)
    data_date: date | None = None  # The last day with a CDI rate: later days have no growth.
    estimated_ipca: set[str] = field(default_factory=set)  # Tickers that used an IPCA still to be published.

    @property
    def total(self):
        return sum(self.values.values(), ZERO)


def terms_of(ticker, row, warnings):
    """The terms of a ticker, or None with a warning. The text never goes in the warning."""
    try:
        return parse_terms(ticker)
    except TermsError as error:
        warnings.append(FixedIncomeWarning(NO_TERMS, ticker, row, str(error)))
        return None


def value_fixed_income(transactions, accrual, day, balances=None):
    """Value of every CDB, Caixinha and Nu Reserva position at the end of `day`.

    balances has the Caixinha statements (notes/caixinha.py), when there are any.
    """
    result = Valuation(day, data_date=min(day, accrual.last_day))
    by_ticker = {}
    for t in transactions:
        if t.day <= day and t.category in (CDB, RDB, DI_FUND):
            by_ticker.setdefault(t.ticker, []).append(t)
    for ticker, rows in by_ticker.items():
        category = rows[0].category
        terms = FULL_CDI if category == DI_FUND else terms_of(ticker, rows[0].row, result.warnings)
        if terms is None:
            continue
        if category == CDB:
            value = value_cdb(ticker, rows, terms, accrual, day, result)
        elif category == RDB:
            value = value_rdb(ticker, rows, terms, accrual, day, result.warnings, balances)
        else:
            value = value_fund(rows, accrual, day)
        if value:
            result.values[ticker] = value
    return result


def lots_of(rows):
    """Open lots [date, units, price] after the sales, selling the oldest units first.

    Also returns the units that were sold with no lot to take them from.
    """
    lots, oversold = [], ZERO
    for t in rows:
        if t.quantity is None:
            continue
        if t.side > 0:
            lots.append([t.day, t.quantity, t.price or ZERO])
            continue
        to_sell = -t.quantity
        while to_sell > 0 and lots:
            take = min(to_sell, lots[0][1])
            lots[0][1] -= take
            to_sell -= take
            if lots[0][1] <= 0:
                lots.pop(0)
        oversold += to_sell
    return lots, oversold


def value_cdb(ticker, rows, terms, accrual, day, result):
    warnings = result.warnings
    lots, oversold = lots_of(rows)
    if oversold:
        warnings.append(FixedIncomeWarning(OVERSOLD, ticker, rows[-1].row, f"{oversold} units sold with no purchase."))
    total, end = ZERO, day
    if terms.maturity and terms.maturity < day:
        end = terms.maturity
        if lots:
            open_units = sum(units for _, units, _ in lots)
            detail = f"Matured on {terms.maturity}, with {open_units} units still open."
            warnings.append(FixedIncomeWarning(PAST_MATURITY, ticker, rows[-1].row, detail))
    for start, units, price in lots:
        total += units * price * accrual.factor(terms, start, end)
        if accrual.estimated(terms, start, end):
            result.estimated_ipca.add(ticker)
    return total


def value_rdb(ticker, rows, terms, accrual, day, warnings, balances=None):
    total = ZERO
    if balances and balances.first <= day:
        if day <= balances.last:
            return balances[day].gross
        # The last row has the interest up to the business day before it, so growth starts there.
        total = balances[balances.last].gross * accrual.factor(terms, balances.last - timedelta(days=1), day)
        rows = [t for t in rows if t.day > balances.last]
    for t in rows:
        total += t.total * accrual.factor(terms, t.day, day)
    if total < 0:
        detail = "More was withdrawn than deposited, with interest."
        warnings.append(FixedIncomeWarning(NEGATIVE, ticker, rows[-1].row, detail))
        return ZERO
    return total


def value_fund(rows, accrual, day):
    quotas = sum((t.quantity for t in rows if t.quantity is not None), ZERO)
    priced = [t for t in rows if t.price]
    if quotas <= 0 or not priced:
        return ZERO
    last = priced[-1]  # The ledger's last quota price, in the order of the sheet.
    return quotas * last.price * accrual.factor(FULL_CDI, last.day, day)

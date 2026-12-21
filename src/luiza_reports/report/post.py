"""The content of the monthly contribution post: what each slide lists, already summed and formatted.

Two slides: this month's contribution, and what moved in the previous month after its contribution.
Everything is derived from the ledger by fixed rules, with no generated text.
"""

from decimal import Decimal

from luiza_reports.ledger.categories import DI_FUND, RDB
from luiza_reports.report.format import MONTHS, brl
from luiza_reports.valuation.terms import CDI_PERCENT, CDI_PLUS, IPCA_PLUS, TermsError, parse_terms

ZERO = Decimal(0)
MAX_SIDE_BY_SIDE = 7
KINDS = {  # Category -> (icon, subtitle used when the row has no Classe).
    "RV-Ações": ("stock", "Ação"), "RV-BDR": ("bdr", "BDR"), "RV-ETF": ("etf", "ETF"),
    "RV-FII": ("fii", "Fundo imobiliário"), "RV-FI-Infra": ("infra", "Fundo de infraestrutura"),
    "RF-CDB": ("cdb", "CDB"), "RF-NTN-B": ("tesouro", "Tesouro Direto"), "RF-LTN": ("tesouro", "Tesouro Direto"),
    RDB: ("caixinha", "Liquidez diária"), DI_FUND: ("caixinha", "Fundo DI"),
}  # fmt: skip
CLASS_ICONS = {  # A Classe says more than the category. Classes not listed keep the category's icon.
    "Inflação": "inflation", "Cripto": "crypto", "Ouro": "gold", "Dólar": "dollar",
    "Renda fixa internacional": "dollar",
    "Imóveis": "fii", "Ações Brasil": "stock", "Ações EUA": "bdr",
}  # fmt: skip
EQUITY, FIXED_INCOME, CASH = "Renda variável", "Renda fixa", "Caixa / CDI"


def group_of(category):
    if category in (RDB, DI_FUND):
        return CASH
    return EQUITY if category.startswith("RV-") else FIXED_INCOME


def _number(value):
    return f"{value:f}".replace(".", ",")


def rate_text(terms):
    number = _number(terms.rate)
    if terms.kind == CDI_PERCENT:
        return f"{number}% CDI"
    if terms.kind == CDI_PLUS:
        return f"CDI + {number}% a.a."
    if terms.kind == IPCA_PLUS:
        return f"IPCA + {number}% a.a."
    return f"{number}% a.a."


def icon_of(t):
    return CLASS_ICONS.get(t.classe, KINDS[t.category][0])


def describe(t):
    """(name, subtitle) of a transaction's asset."""
    subtitle = t.classe or KINDS[t.category][1]
    if t.category not in ("RF-CDB", RDB):
        return t.ticker, subtitle
    try:
        terms = parse_terms(t.ticker)
    except TermsError:
        return t.ticker, subtitle
    if t.category == RDB:
        name = t.ticker.rsplit(" ", 2)[0]  # Drops "100% CDI", which goes in the subtitle.
        return name, rate_text(terms)
    name = t.ticker.split(" Venc")[0]
    if not name.upper().startswith("CDB"):
        name = f"CDB {name}"
    maturity = f" · venc. {terms.maturity:%d/%m/%Y}" if terms.maturity else ""
    return name, rate_text(terms) + maturity


def summed(transactions):
    """One line per ticker, in order of first appearance, with the signed total and its days."""
    lines = {}
    for t in transactions:
        if t.ticker not in lines:
            name, subtitle = describe(t)
            lines[t.ticker] = {"name": name, "subtitle": subtitle, "icon": icon_of(t),
                               "category": t.category, "group": group_of(t.category),
                               "value": ZERO, "days": set()}  # fmt: skip
        lines[t.ticker]["value"] += t.total
        lines[t.ticker]["days"].add(t.day)
    return list(lines.values())


def _formatted(line):
    days = sorted(line["days"])
    when = f"{days[0]:%d/%m}" if len(days) == 1 else f"{len(days)} datas"
    return {**line, "amount": brl(line["value"]), "when": when}


def contribution_slide(month):
    lines = summed(month.contribution)  # Net per ticker: selling and rebuying is not new money.
    bought = [_formatted(line) for line in lines if line["value"] > 0]
    reinvested = [_formatted(line) for line in lines if line["value"] < 0]
    totals = {name: sum((line["value"] for line in lines if line["group"] == name), ZERO)
              for name in (FIXED_INCOME, EQUITY, CASH)}  # fmt: skip
    days = sorted({t.day for t in month.contribution})
    columns = [
        (title, items)
        for title, items in (
            ("Renda fixa e caixa", [line for line in bought if line["group"] != EQUITY]),
            ("Renda variável", [line for line in bought if line["group"] == EQUITY]),
        )
        if items
    ]
    if reinvested and not columns:
        columns = [("Renda fixa e caixa", [])]  # The deductions still need a panel.
    return {
        "number": f"#{month.number:03d}",
        "period": f"{MONTHS[month.month - 1]}/{month.year}",
        "amount": brl(month.amount),
        # Both days are in the same month: "05 e 06/03/2029" fits in one line.
        "when": " e ".join([*(f"{day:%d}" for day in days[:-1]), f"{days[-1]:%d/%m/%Y}"]),
        "columns": columns,
        # A long list doesn't fit side by side: the panels go one above the other, in one-line rows.
        "stacked": any(len(items) > MAX_SIDE_BY_SIDE for _, items in columns),
        "reinvested": reinvested,
        "totals": [(name, brl(value)) for name, value in totals.items()],
    }


def movements_slide(month):
    """What happened in `month` after its contribution."""
    sales = [_formatted(line) for line in summed([t for t in month.later if t.total < 0])]
    buys = [_formatted(line) for line in summed([t for t in month.later if t.total > 0])]
    redeemed = -sum((line["value"] for line in sales), ZERO)
    invested = sum((line["value"] for line in buys), ZERO)
    return {
        "number": f"#{month.number:03d}",
        "period": MONTHS[month.month - 1],
        "sales": sales,
        "buys": buys,
        "redeemed": brl(redeemed),
        "invested": brl(invested),
        "balance": brl(invested - redeemed),
    }

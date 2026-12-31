"""The contribution rule, the post's content and the chart geometry (issue #55). Synthetic data only."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from xml.etree import ElementTree

import pytest

from luiza_reports.ledger.contributions import split_months
from luiza_reports.ledger.model import Transaction
from luiza_reports.report.charts import (
    CHART_HEIGHT,
    CHART_WIDTH,
    LABEL_HEIGHT,
    LOGO_HEIGHT,
    TOP,
    arrange,
    callouts,
    donut_arcs,
    label_height,
    line_geometry,
    tangles,
    time_labels,
)
from luiza_reports.report.format import brl
from luiza_reports.report.post import CLASS_ICONS, KINDS, contribution_slide, movements_slide
from luiza_reports.report.render import ICONS, render_html

CAIXA = "Caixinha Teste 100% CDI"


def row(day, total, ticker="AAAA3", category="RV-Ações"):
    total = Decimal(total)
    return Transaction(2, date.fromisoformat(day), 1 if total > 0 else -1, False, ticker, category,
                       None, None, Decimal(0), Decimal(0), total, Decimal(0), None)  # fmt: skip


def only_month(*rows):
    (month,) = split_months(list(rows)).values()
    return month


def test_first_day_is_the_whole_contribution():
    month = only_month(row("2029-03-01", "200.37"), row("2029-03-02", "5", CAIXA, "RF-RDB"))
    assert month.amount == Decimal("200.37")
    assert len(month.later) == 1
    assert not month.unusual


def test_a_short_first_day_takes_the_next_one():
    month = only_month(row("2029-03-02", "20"), row("2029-03-05", "180"), row("2029-03-06", "3"))
    assert month.amount == 200
    assert [t.total for t in month.later] == [3]
    assert contribution_slide(month)["when"] == "02 e 05/03/2029"


def test_a_purchase_a_week_later_is_not_the_contribution():
    month = only_month(row("2029-03-01", "150"), row("2029-03-09", "50"))
    assert month.amount == 150
    assert month.unusual


def test_reinvested_redemptions_are_not_new_money():
    month = only_month(
        row("2029-03-01", "-100", CAIXA, "RF-RDB"), row("2029-03-01", "180"), row("2029-03-02", "120")
    )
    assert month.amount == 200
    slide = contribution_slide(month)
    assert slide["amount"] == "R$ 200,00"
    assert [line["amount"] for line in slide["reinvested"]] == ["−R$ 100,00"]


def test_months_are_numbered_in_order():
    months = split_months([row("2029-01-02", "200"), row("2029-03-01", "200")])
    assert [month.number for month in months.values()] == [1, 2]


def test_movements_sum_each_ticker():
    month = only_month(
        row("2029-03-01", "200"),
        row("2029-03-09", "5.29", CAIXA, "RF-RDB"),
        row("2029-03-13", "5.67", CAIXA, "RF-RDB"),
        row("2029-03-20", "-50", "Banco Teste Venc. 20/03/2029 110% CDI", "RF-CDB"),
    )
    slide = movements_slide(month)
    (bought,), (sold,) = slide["buys"], slide["sales"]
    assert (bought["name"], bought["subtitle"], bought["when"], bought["amount"]) == (
        "Caixinha Teste", "100% CDI", "2 datas", "R$ 10,96")  # fmt: skip
    assert (sold["name"], sold["subtitle"]) == ("CDB Banco Teste", "110% CDI · venc. 20/03/2029")
    assert slide["balance"] == "−R$ 39,04"


@pytest.mark.parametrize("count", [1, 9, 16])
def test_templates_render(count):
    month = only_month(*[row("2029-03-01", "20", f"T{i}<3") for i in range(count)])
    html = render_html("contribution.html", **contribution_slide(month))
    assert "T0&lt;3" in html  # Ledger text is escaped.
    render_html("movements.html", **movements_slide(month))


@pytest.mark.parametrize("category, classe, icon", [
    ("RV-ETF", "Ouro", "gold"), ("RV-ETF", "Cripto", "crypto"), ("RF-CDB", "Inflação", "inflation"),
    ("RF-CDB", "Pós-fixado", "cdb"), ("RV-BDR", "Dólar", "dollar"), ("RV-ETF", "Renda fixa internacional", "dollar"),
    ("RV-ETF", None, "etf"),
    ("RF-Fundo-DI", "Pós-fixado", "caixinha"),
])  # fmt: skip
def test_the_class_chooses_the_icon_when_it_has_one(category, classe, icon):
    month = only_month(replace(row("2029-03-01", "200", "Teste", category), classe=classe))
    lines = [line for _, items in contribution_slide(month)["columns"] for line in items]
    assert [line["icon"] for line in lines] == [icon]


def test_every_icon_in_use_has_a_file():
    used = {name for name, _ in KINDS.values()} | set(CLASS_ICONS.values()) | {"piggy_bank", "shopping_cart", "brand"}
    assert used <= {path.stem for path in ICONS.glob("*.svg")}


@pytest.mark.parametrize("path", sorted(ICONS.glob("*.svg")), ids=lambda path: path.stem)
def test_icons_are_standalone_svg(path):
    root = ElementTree.parse(path).getroot()  # A broken file would just leave a blank in the image.
    assert root.tag == "{http://www.w3.org/2000/svg}svg"
    assert "viewBox" in root.attrib


def test_brl():
    assert brl(Decimal("1234.5")) == "R$ 1.234,50"


def test_chart_geometry():
    assert len(donut_arcs([3.0, 1.0])) == 2
    days = [date(2029, 1, 1), date(2030, 6, 1)]
    chart = line_geometry([("Carteira", days, [0.0, 12.0]), ("CDI", days, [0.0, -3.0])])
    assert [label for _, label in chart["times"]] == ["2030"]
    assert [label for _, label, _ in chart["ticks"]][0] == "-5%"
    assert chart["lines"][0]["value"] == "+12,0%"


def test_the_time_axis_always_has_labels():
    def labels(first, last):
        return [text for _, text in time_labels(first, last)]

    assert labels(date(2029, 2, 28), date(2029, 3, 31)) == ["01/03", "08/03", "15/03", "22/03"]
    assert labels(date(2028, 12, 31), date(2029, 6, 30)) == ["jan", "fev", "mar", "abr", "mai", "jun"]
    assert len(labels(date(2028, 12, 31), date(2029, 12, 31))) == 12
    assert labels(date(2027, 5, 3), date(2029, 6, 30)) == ["2028", "2029"]


def test_the_period_is_under_the_title_only_when_filtered():
    chart = line_geometry([("Carteira", [date(2029, 1, 1), date(2029, 6, 1)], [0.0, 1.0])])
    data = {"chart": chart, "names": "CDI", "note": ""}
    assert "jan/2029 a jun/2029" in render_html("returns.html", period="jan/2029 a jun/2029", **data)
    assert render_html("returns.html", period=None, **data).count('class="subtitle"') == 1


SLICES = [
    [40, 36, 14, 10],
    [30, 25, 18, 12, 9, 6],
    [95, 1, 1, 1, 1, 1],
    [100],
    [60, 20, 10, 5, 3, 2],
    [30, 25, 18, 12, 8, 5, 2],
    [40, 20, 15, 10, 8, 4, 2, 1],
    [33, 16, 14, 11, 8, 8, 5, 4, 0.6],  # Several small slices of similar size.
    [25, 20, 15, 12, 9, 7, 5, 4, 2, 1],
]


def arranged(values):
    height = label_height(len(values))
    order, start = arrange(values, height)
    return callouts([values[i] for i in order], height, start), height


@pytest.mark.parametrize("values", [*SLICES, [91, 1, 1, 1, 1, 1, 1, 1, 1, 1]])
def test_pie_labels_stay_inside_and_apart(values):
    labels, height = arranged(values)
    assert all(0 <= label["top"] <= CHART_HEIGHT - height for label in labels)
    on_the_right = [label for label in labels if label["left"] > 0]
    assert all(label["top"] + height <= CHART_HEIGHT - LOGO_HEIGHT for label in on_the_right)
    for side in {label["left"] for label in labels}:
        tops = sorted(label["top"] for label in labels if label["left"] == side)
        assert all(below - above >= height for above, below in zip(tops, tops[1:]))


@pytest.mark.parametrize("values", SLICES)
def test_pie_lines_stay_out_of_the_ring_and_apart(values):
    labels, _ = arranged(values)
    assert tangles(labels) == (0, 0)


def test_pie_tangles_count_what_crosses():
    crossing = [{"points": [(0, 0), (100, 0), (300, 200)]}, {"points": [(0, 200), (100, 200), (300, 0)]}]
    assert tangles(crossing) == (0, 1)
    through = [{"points": [(0, 0), (100, 0), (CHART_WIDTH / 2, CHART_HEIGHT / 2)]}]
    assert tangles(through) == (1, 0)


def test_pie_alternates_large_and_small_and_prefers_the_top():
    order, start = arrange([30, 25, 18, 12, 9, 6])
    assert order == [0, 5, 1, 4, 2, 3]
    assert start == TOP


def test_pie_labels_keep_the_full_size_while_they_fit():
    assert label_height(9) == LABEL_HEIGHT > label_height(10)

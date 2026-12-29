"""The allocation pie's slices: every class has its own, however small (issue #72). Synthetic data only."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from luiza_reports.cli.report import MAX_SLICES, OTHERS, group_values
from luiza_reports.ledger.classes import load_classes
from luiza_reports.report.charts import SERIES, allocation_pie, pie_colors


def snapshot(values):
    """{classe: value} as the valued positions of a portfolio."""
    return SimpleNamespace(
        positions=[SimpleNamespace(classe=name, category="RV-ETF", value=Decimal(value)) for name, value in values.items()]
    )


def test_every_class_has_its_own_slice():
    values = {name: str(1000 - 100 * n) for n, name in enumerate(load_classes())}
    values[next(iter(values))] = "100000"  # One large class, and the others tiny next to it.
    slices, how, others = group_values(snapshot(values))
    assert how == "classe"
    assert len(slices) == len(values) and OTHERS not in dict(slices)
    assert others == []


def test_past_the_palette_the_smallest_share_the_last_slice():
    values = {f"Classe {n}": str(100 - n) for n in range(MAX_SLICES + 2)}
    slices, _, others = group_values(snapshot(values))
    assert len(slices) == MAX_SLICES
    assert [name for name, _ in others] == [f"Classe {n}" for n in range(MAX_SLICES - 1, MAX_SLICES + 2)]
    assert slices[-1] == (OTHERS, sum((value for _, value in others), Decimal(0)))


def test_the_palette_has_a_color_for_every_class():
    assert len(SERIES) == len(set(SERIES)) >= len(load_classes())


@pytest.mark.parametrize("count", range(1, len(SERIES) + 1))
def test_the_pie_has_different_colors_for_every_slice(count):
    colors = pie_colors(count)
    assert len(colors) == len(set(colors)) == count


def test_the_pie_refuses_more_slices_than_colors(tmp_path):
    slices = [(f"Classe {n}", Decimal(1)) for n in range(len(SERIES) + 1)]
    with pytest.raises(ValueError, match="colors"):
        allocation_pie(tmp_path / "pie.png", slices, Decimal(len(slices)), "1 de janeiro de 2029", "")

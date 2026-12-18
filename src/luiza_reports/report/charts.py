"""Charts of the monthly report, drawn from plain data (no ledger access, no calculations).

Colors are the validated reference palette of the dataviz method, light mode:
categorical slots in fixed order, text in text colors and never in series colors.
All text is in Brazilian Portuguese.
"""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

SURFACE, INK, MUTED, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]  # Fixed order.
SIZE = (10.8, 13.5)  # Inches at 100 dpi: 1080x1350, the 4:5 Instagram size.


def pct(value, signed=False):
    text = f"{value:+.1f}".replace(".", ",") if signed else f"{value:.1f}".replace(".", ",")
    return text + "%"


def brl(value):
    return "R$ " + f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def new_figure(title, subtitle):
    figure = plt.figure(figsize=SIZE, facecolor=SURFACE)
    figure.text(0.06, 0.945, title, fontsize=30, fontweight="bold", color=INK, va="top")
    figure.text(0.06, 0.895, subtitle, fontsize=15, color=MUTED, va="top")
    return figure


def footnote(figure, text):
    figure.text(0.06, 0.035, text, fontsize=11, color=MUTED, va="bottom", linespacing=1.5)


def allocation_pie(path, slices, total, date_text, note):
    """slices: [(name, value)] with at most six parts, largest first."""
    slices = [(name, float(value)) for name, value in slices]
    total = float(total)
    figure = new_figure("Onde está o dinheiro", f"Carteira em {date_text} · total {brl(total)}")
    axes = figure.add_axes([0.10, 0.37, 0.80, 0.46])
    names, values = zip(*slices, strict=True)
    wedges, _ = axes.pie(
        values, colors=SERIES[: len(values)], startangle=90, counterclock=False,
        wedgeprops={"edgecolor": SURFACE, "linewidth": 2},  # 2px surface gap between fills.
    )
    axes.set_aspect("equal")
    legend = [f"{name}  {pct(100 * value / total)}  ·  {brl(value)}" for name, value in slices]
    axes.legend(wedges, legend, loc="upper center", bbox_to_anchor=(0.5, -0.03), frameon=False,
                fontsize=15, labelcolor=INK, labelspacing=0.9, handlelength=1.2)
    for wedge, (_, value) in zip(wedges, slices, strict=True):
        share = value / total
        if share >= 0.06:  # Direct label only where it fits.
            import numpy as np
            angle = np.deg2rad((wedge.theta1 + wedge.theta2) / 2)
            axes.text(0.62 * np.cos(angle), 0.62 * np.sin(angle), pct(100 * share), ha="center",
                      va="center", fontsize=18, fontweight="bold", color="#ffffff")
    footnote(figure, note)
    figure.savefig(path, dpi=100, facecolor=SURFACE)
    plt.close(figure)


def returns_line(path, series, date_text, note):
    """series: [(name, dates, cumulative return in percent per date)], the portfolio first.

    Each series has its own dates, so a benchmark that isn't published yet simply stops earlier.
    """
    names = ", ".join(name for name, _, _ in series[1:])
    figure = new_figure("Rentabilidade", f"Carteira vs. {names} · até {date_text}")
    axes = figure.add_axes([0.10, 0.15, 0.80, 0.68], facecolor=SURFACE)
    for index, (name, dates, values) in enumerate(series):
        axes.plot(dates, values, color=SERIES[index], linewidth=2.5 if index == 0 else 2,
                  label=f"{name}  {pct(values[-1], signed=True)}", solid_capstyle="round")
        axes.plot(dates[-1], values[-1], "o", color=SERIES[index], markersize=9,
                  markeredgecolor=SURFACE, markeredgewidth=2)
    axes.axhline(0, color=MUTED, linewidth=1)
    axes.grid(axis="y", color=GRID, linewidth=1)
    axes.set_axisbelow(True)
    axes.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    axes.tick_params(colors=MUTED, labelsize=13, length=0)
    for side in ("top", "right", "left", "bottom"):
        axes.spines[side].set_visible(False)
    axes.margins(x=0.01)
    axes.legend(loc="upper left", frameon=False, fontsize=16, labelcolor=INK, handlelength=1.6)
    footnote(figure, note)
    figure.savefig(path, dpi=100, facecolor=SURFACE)
    plt.close(figure)

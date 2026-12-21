"""Charts of the monthly report, drawn from plain data (no ledger access).

They are SVG in the same theme as the posts. The series colors were checked for color vision
deficiencies and contrast on the dark background, and every series is also named in text.
All text is in Brazilian Portuguese.
"""

import math

from luiza_reports.report.format import brl, pct
from luiza_reports.report.render import render_html, render_png

SERIES = ["#9d5cf0", "#5c9e12", "#1795c4", "#c98500", "#d9489a", "#4a72e8"]  # Fixed order.


def donut_arcs(values, radius=250, inner=165, gap=0.012):
    """SVG path per value, clockwise from the top, centred on (0, 0)."""
    total = sum(values)
    paths, start = [], -math.pi / 2
    for value in values:
        sweep = 2 * math.pi * value / total
        a, b = start + gap / 2, start + max(sweep - gap / 2, gap)
        if len(values) == 1:
            a, b = start, start + 2 * math.pi - 0.0001
        large = int(b - a > math.pi)
        points = [(r * math.cos(t), r * math.sin(t)) for r, t in ((radius, a), (radius, b), (inner, b), (inner, a))]
        p, q, r, s = (f"{x:.2f} {y:.2f}" for x, y in points)
        paths.append(f"M {p} A {radius} {radius} 0 {large} 1 {q} L {r} A {inner} {inner} 0 {large} 0 {s} Z")
        start += sweep
    return paths


def nice_step(span, ticks=5):
    raw = span / ticks
    power = 10 ** math.floor(math.log10(raw))
    return next(step * power for step in (1, 2, 2.5, 5, 10) if step * power >= raw)


def line_geometry(series, width=940, height=640, left=80):
    """Pixel coordinates for [(name, dates, values)], with shared axes."""
    days = [day for _, dates, _ in series for day in dates]
    values = [v for _, _, line in series for v in line]
    first, span = min(days), max((max(days) - min(days)).days, 1)
    low, high = min(0, *values), max(0, *values)
    step = nice_step((high - low) or 1)
    low, high = math.floor(low / step) * step, math.ceil(high / step) * step or step

    def x(day):
        return left + (width - left - 12) * (day - first).days / span

    def y(value):
        return 12 + (height - 24) * (high - value) / (high - low)

    ticks = [low + step * i for i in range(round((high - low) / step) + 1)]
    lines = []
    for index, (name, dates, line) in enumerate(series):
        points = [(x(day), y(v)) for day, v in zip(dates, line)]
        lines.append({"name": name, "color": SERIES[index], "points": " ".join(f"{a:.1f},{b:.1f}" for a, b in points),
                      "end": points[-1], "value": pct(line[-1], signed=True)})  # fmt: skip
    last = max(days)
    years = [(x(first.replace(year=y_, month=1, day=1)), str(y_)) for y_ in range(first.year + 1, last.year + 1)]
    return {"width": width, "height": height, "left": left, "lines": lines, "years": years,
            "ticks": [(y(t), f"{t:g}".replace(".", ",") + "%", abs(t) < 1e-9) for t in ticks]}  # fmt: skip


def allocation_pie(path, slices, total, date_text, note):
    """slices: [(name, value)] with at most six parts, largest first."""
    values = [float(value) for _, value in slices]
    parts = [
        {"name": name, "color": color, "path": arc, "share": pct(100 * value / float(total)), "amount": brl(value)}
        for (name, _), value, color, arc in zip(slices, values, SERIES, donut_arcs(values))
    ]
    render_png(path, render_html("allocation.html", parts=parts, total=brl(total), date=date_text, note=note))


def returns_line(path, series, date_text, note):
    """series: [(name, dates, cumulative return in percent per date)], the portfolio first.

    The data date is part of `note`. Each series has its own dates, so a benchmark that isn't
    published yet simply stops earlier.
    """
    *others, last = [name for name, _, _ in series[1:]]
    names = f"{', '.join(others)} e {last}" if others else last
    chart = line_geometry(series)
    render_png(path, render_html("returns.html", chart=chart, names=names, note=note))

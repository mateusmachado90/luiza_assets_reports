"""Charts of the monthly report, drawn from plain data (no ledger access).

They are SVG in the same theme as the posts. The series colors were checked for color vision
deficiencies and contrast on the dark background, and every series is also named in text.
All text is in Brazilian Portuguese.
"""

import math

from luiza_reports.report.format import brl, pct
from luiza_reports.report.post import CLASS_ICONS
from luiza_reports.report.render import render_html, render_png

SERIES = ["#9d5cf0", "#5c9e12", "#1795c4", "#c98500", "#d9489a", "#4a72e8"]  # Fixed order.
GROUP_ICONS = {  # A pie slice is a Classe or, until every ticker has one, a group of instruments.
    **CLASS_ICONS, "Pós-fixado": "caixinha", "Prefixado": "tesouro",
    "Ações": "stock", "FIIs": "fii", "ETFs": "etf", "Renda fixa": "cdb", "Outros": "etf",
}  # fmt: skip


# The allocation chart, in pixels: the donut in the middle, and a column of labels on each side.
CHART_WIDTH, CHART_HEIGHT = 976, 870
RADIUS, INNER = 236, 152
LABEL_WIDTH, LABEL_HEIGHT = 216, 160
LOGO_HEIGHT = 130  # The logo sits in the bottom-right corner, so the right column ends above it.


def donut_arcs(values, radius=RADIUS, inner=INNER, gap=0.012):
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


def callouts(values):
    """Where each slice's label goes, and the line that joins them.

    A label sits on the side of its slice, as level with it as the others allow. Returns
    {"left": x, "top": y, "line": SVG points, "start": (x, y)} per value, in chart pixels.
    """
    cx, cy, total = CHART_WIDTH / 2, CHART_HEIGHT / 2, sum(values)
    angles, start = [], -math.pi / 2
    for value in values:
        angles.append(start + math.pi * value / total)
        start += 2 * math.pi * value / total

    result = [None] * len(values)
    for right in (False, True):
        side = sorted((i for i, a in enumerate(angles) if (math.cos(a) >= 0) == right), key=lambda i: math.sin(angles[i]))
        tops = []
        for i in side:  # Push down what would overlap the label above.
            wanted = cy + (RADIUS + 40) * math.sin(angles[i]) - LABEL_HEIGHT / 2
            tops.append(max(wanted, tops[-1] + LABEL_HEIGHT + 8 if tops else 0))
        limit = CHART_HEIGHT - LABEL_HEIGHT - (LOGO_HEIGHT if right else 0)
        for n in reversed(range(len(tops))):  # Then up again what went off the bottom.
            tops[n] = min(tops[n], limit)
            limit = tops[n] - LABEL_HEIGHT - 8
        for i, top in zip(side, tops):
            a, level = angles[i], top + LABEL_HEIGHT / 2
            dot = (cx + (RADIUS - 22) * math.cos(a), cy + (RADIUS - 22) * math.sin(a))
            elbow = (cx + (RADIUS + 24) * math.cos(a), cy + (RADIUS + 24) * math.sin(a))
            edge = CHART_WIDTH - LABEL_WIDTH if right else LABEL_WIDTH
            knee = (max(elbow[0], edge - 20) if right else min(elbow[0], edge + 20), level)
            points = [dot, elbow, knee, (edge, level)]
            result[i] = {"left": CHART_WIDTH - LABEL_WIDTH if right else 0, "top": top, "start": dot,
                         "line": " ".join(f"{x:.1f},{y:.1f}" for x, y in points)}  # fmt: skip
    return result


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
        {"name": name, "color": color, "path": arc, "share": pct(100 * value / float(total)), "amount": brl(value),
         "icon": GROUP_ICONS.get(name, "etf"), **label}
        for (name, _), value, color, arc, label in zip(slices, values, SERIES, donut_arcs(values), callouts(values))
    ]
    chart = {"width": CHART_WIDTH, "height": CHART_HEIGHT, "radius": RADIUS, "inner": INNER, "label_width": LABEL_WIDTH,
             "label_height": LABEL_HEIGHT}  # fmt: skip
    render_png(path, render_html("allocation.html", parts=parts, chart=chart, total=brl(total), date=date_text, note=note))


def returns_line(path, series, date_text, note):
    """series: [(name, dates, cumulative return in percent per date)], the portfolio first.

    The data date is part of `note`. Each series has its own dates, so a benchmark that isn't
    published yet simply stops earlier.
    """
    *others, last = [name for name, _, _ in series[1:]]
    names = f"{', '.join(others)} e {last}" if others else last
    chart = line_geometry(series)
    render_png(path, render_html("returns.html", chart=chart, names=names, note=note))

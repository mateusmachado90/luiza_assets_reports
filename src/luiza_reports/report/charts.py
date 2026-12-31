"""Charts of the monthly report, drawn from plain data (no ledger access).

They are SVG in the same theme as the posts. The series colors were checked for color vision
deficiencies and contrast on the dark background, and every series is also named in text.
All text is in Brazilian Portuguese.
"""

import math
from datetime import timedelta

from luiza_reports.report.format import MONTHS, brl, pct
from luiza_reports.report.post import CLASS_ICONS
from luiza_reports.report.render import render_html, render_png

# Fixed order, one color per pie slice, so at least one per class in config/asset_classes.json.
# Checked for color vision deficiencies and contrast on the dark background. Every slice is also named.
SERIES = ["#9d5cf0", "#5c9e12", "#1795c4", "#c98500", "#d9489a", "#4a72e8", "#12a594", "#b7591e", "#1870a1", "#706d06"]
GROUP_ICONS = {  # A pie slice is a Classe or, until every ticker has one, a group of instruments.
    **CLASS_ICONS, "Pós-fixado": "caixinha", "Prefixado": "tesouro",
    "Ações": "stock", "FIIs": "fii", "ETFs": "etf", "Renda fixa": "cdb", "Outros": "etf",
}  # fmt: skip


# The allocation chart, in pixels: the donut in the middle, and a column of labels on each side.
CHART_WIDTH, CHART_HEIGHT = 976, 870
RADIUS, INNER = 236, 152
LABEL_WIDTH, LABEL_HEIGHT = 216, 160
COMPACT_HEIGHT = 126  # The label size when the full one doesn't fit every slice.
LABEL_GAP = 8
LOGO_HEIGHT = 130  # The logo sits in the bottom-right corner, so the right column ends above it.
TOP = -math.pi / 2
TURNS = 36  # Start angles tried for the first slice, evenly spaced, the top first.


def donut_arcs(values, radius=RADIUS, inner=INNER, gap=0.012, start=TOP):
    """SVG path per value, clockwise from the angle `start` (the top by default), centred on (0, 0)."""
    total = sum(values)
    paths = []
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


def pie_colors(count):
    """The first `count` colors, each apart from its neighbours around the ring, the first included.

    Only six slices need a change: the sixth color is too close to the first, so it takes the eighth.
    """
    colors = SERIES[:count]
    if count == 6:
        colors[5] = SERIES[7]
    return colors


def capacity(label_height):
    """How many labels fit in the (left, right) column."""
    step = label_height + LABEL_GAP
    return (CHART_HEIGHT + LABEL_GAP) // step, (CHART_HEIGHT - LOGO_HEIGHT + LABEL_GAP) // step


def label_height(count):
    """The label size for `count` slices: the full one while both columns hold them all."""
    return LABEL_HEIGHT if sum(capacity(LABEL_HEIGHT)) >= count else COMPACT_HEIGHT


def callouts(values, height=LABEL_HEIGHT, start=TOP):
    """Where each slice's label goes, and the line that joins them.

    A label sits on the side of its slice, as level with it as the others allow. When a column is
    full, the labels nearest the top go to the top of the other one. Returns {"left": x, "top": y,
    "line": SVG points, "start": (x, y), "points": [(x, y)]} per value, in chart pixels.
    """
    cx, cy, total = CHART_WIDTH / 2, CHART_HEIGHT / 2, sum(values)
    angles = []
    for value in values:
        angles.append(start + math.pi * value / total)
        start += 2 * math.pi * value / total

    on_right = [math.cos(a) >= 0 for a in angles]
    moved = set()
    for right, room in zip((False, True), capacity(height)):
        side = sorted((i for i in range(len(values)) if on_right[i] == right), key=lambda i: math.sin(angles[i]))
        for i in side[: max(0, len(side) - room)]:
            on_right[i] = not right
            moved.add(i)

    result = [None] * len(values)
    for right in (False, True):

        def place(i, right=right):  # A moved label goes on top, so its line passes above the donut.
            if i in moved:
                return 0, math.cos(angles[i]) if right else -math.cos(angles[i])
            return 1, math.sin(angles[i])

        side = sorted((i for i in range(len(values)) if on_right[i] == right), key=place)
        tops = []
        for i in side:  # Push down what would overlap the label above.
            wanted = 0 if i in moved else cy + (RADIUS + 40) * math.sin(angles[i]) - height / 2
            tops.append(max(wanted, tops[-1] + height + LABEL_GAP if tops else 0))
        limit = CHART_HEIGHT - height - (LOGO_HEIGHT if right else 0)
        for n in reversed(range(len(tops))):  # Then up again what went off the bottom.
            tops[n] = min(tops[n], limit)
            limit = tops[n] - height - LABEL_GAP
        for i, top in zip(side, tops):
            a, level = angles[i], top + height / 2
            dot = (cx + (RADIUS - 22) * math.cos(a), cy + (RADIUS - 22) * math.sin(a))
            elbow = (cx + (RADIUS + 24) * math.cos(a), cy + (RADIUS + 24) * math.sin(a))
            edge = CHART_WIDTH - LABEL_WIDTH if right else LABEL_WIDTH
            knee = (max(elbow[0], edge - 20) if right else min(elbow[0], edge + 20), level)
            points = [dot, elbow, knee, (edge, level)]
            result[i] = {"left": CHART_WIDTH - LABEL_WIDTH if right else 0, "top": top, "start": dot, "points": points,
                         "line": " ".join(f"{x:.1f},{y:.1f}" for x, y in points)}  # fmt: skip
    return result


def _distance(point, a, b):
    """From `point` to the segment a-b."""
    (px, py), (ax, ay), (bx, by) = point, a, b
    length = (bx - ax) ** 2 + (by - ay) ** 2
    t = 0 if not length else max(0, min(1, ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / length))
    return math.dist(point, (ax + t * (bx - ax), ay + t * (by - ay)))


def _cross(a, b, c, d):
    """Whether the segments a-b and c-d cross."""

    def turn(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    return turn(a, b, c) * turn(a, b, d) < 0 and turn(c, d, a) * turn(c, d, b) < 0


def tangles(labels):
    """(lines through the ring, pairs of lines that cross): both are zero in a clean chart."""
    centre = (CHART_WIDTH / 2, CHART_HEIGHT / 2)
    legs = [list(zip(label["points"], label["points"][1:])) for label in labels]
    through = sum(any(_distance(centre, a, b) < RADIUS for a, b in leg[1:]) for leg in legs)  # After the elbow.
    crossing = sum(
        any(_cross(a, b, c, d) for a, b in first for c, d in second)
        for n, first in enumerate(legs)
        for second in legs[n + 1 :]
    )
    return through, crossing


def arrange(values, height=LABEL_HEIGHT):
    """(order, start): where each slice goes around the ring, and the angle where the first begins.

    values are largest first. Largest and smallest alternate, so a small slice sits between larger
    ones, with room for its label, instead of crowding one side with the others. The ring turns to
    the start angle with the fewest tangled lines, the top when there's a tie.
    """
    order, low, high = [], 0, len(values) - 1
    while low <= high:
        order.append(low)
        if low < high:
            order.append(high)
        low, high = low + 1, high - 1
    placed = [values[i] for i in order]
    starts = [TOP + 2 * math.pi * n / TURNS for n in range(TURNS)]
    return order, min(starts, key=lambda start: tangles(callouts(placed, height, start)))


def nice_step(span, ticks=5):
    raw = span / ticks
    power = 10 ** math.floor(math.log10(raw))
    return next(step * power for step in (1, 2, 2.5, 5, 10) if step * power >= raw)


def time_labels(first, last):
    """[(day, text)] for the time axis: weeks up to two months, months up to about a year, else years."""
    span = (last - first).days
    days = [first + timedelta(days=n) for n in range(span + 1)]
    if span <= 62:
        return [(day, f"{day:%d/%m}") for day in days if day.day in (1, 8, 15, 22)]
    if span <= 400:
        return [(day, MONTHS[day.month - 1][:3]) for day in days if day.day == 1]
    return [(first.replace(year=year, month=1, day=1), str(year)) for year in range(first.year + 1, last.year + 1)]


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
    times = [(x(day), text) for day, text in time_labels(first, max(days))]
    return {"width": width, "height": height, "left": left, "lines": lines, "times": times,
            "ticks": [(y(t), f"{t:g}".replace(".", ",") + "%", abs(t) < 1e-9) for t in ticks]}  # fmt: skip


def allocation_pie(path, slices, total, date_text, note):
    """slices: [(name, value)] with at most len(SERIES) parts, largest first. See arrange()."""
    if len(slices) > len(SERIES):
        raise ValueError(f"The pie has {len(slices)} slices and only {len(SERIES)} colors.")
    height = label_height(len(slices))
    order, start = arrange([float(value) for _, value in slices], height)
    slices = [slices[i] for i in order]  # Colors follow the ring, so neighbours always differ.
    values = [float(value) for _, value in slices]
    arcs, labels = donut_arcs(values, start=start), callouts(values, height, start)
    parts = [
        {"name": name, "color": color, "path": arc, "share": pct(100 * value / float(total)), "amount": brl(value),
         "icon": GROUP_ICONS.get(name, "etf"), **label}
        for (name, _), value, color, arc, label in zip(slices, values, pie_colors(len(slices)), arcs, labels)
    ]
    chart = {"width": CHART_WIDTH, "height": CHART_HEIGHT, "radius": RADIUS, "inner": INNER, "label_width": LABEL_WIDTH,
             "label_height": height, "compact": height < LABEL_HEIGHT}  # fmt: skip
    render_png(path, render_html("allocation.html", parts=parts, chart=chart, total=brl(total), date=date_text, note=note))


def returns_line(path, series, date_text, note, period=None):
    """series: [(name, dates, cumulative return in percent per date)], the portfolio first.

    The data date is part of `note`. Each series has its own dates, so a benchmark that isn't
    published yet simply stops earlier. `period` is the text of a filtered period, under the title.
    """
    *others, last = [name for name, _, _ in series[1:]]
    names = f"{', '.join(others)} e {last}" if others else last
    chart = line_geometry(series)
    render_png(path, render_html("returns.html", chart=chart, names=names, note=note, period=period))

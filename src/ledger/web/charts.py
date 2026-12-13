"""Server-drawn SVG chart geometry. Pure functions, no JavaScript, no chart library.

Amounts stay integers (paise) until the last step, where they become pixel
positions. Pixel maths is display only and never feeds back into the ledger.
"""

from dataclasses import dataclass

from ledger.inr import format_inr
from ledger.expenses.spending import month_label

WIDTH, HEIGHT = 720, 260
LEFT, RIGHT, TOP, BOTTOM = 64, 12, 28, 34
PLOT_W, PLOT_H = WIDTH - LEFT - RIGHT, HEIGHT - TOP - BOTTOM
GAP_RATIO = 0.35  # share of each slot left empty between bars


def nice_step(maximum: int, ticks: int = 4) -> int:
    """A round tick step (1, 2, 2.5 or 5 × a power of ten, in whole rupees) covering maximum paise."""
    if maximum <= 0:
        return 100_000  # ₹1,000
    raw = -(-maximum // ticks)  # ceiling division
    magnitude = 100  # ₹1
    while magnitude * 10 <= raw:
        magnitude *= 10
    for factor in (1, 2, 2.5, 5, 10):
        step = int(magnitude * factor)
        if step >= raw:
            return step
    return magnitude * 10


def short_rupees(paise: int) -> str:
    """Axis labels: ₹0, ₹500, ₹5k, ₹1.5L, ₹2Cr (Indian units)."""
    rupees = paise // 100
    for size, unit in ((10_000_000, "Cr"), (100_000, "L"), (1_000, "k")):
        if rupees >= size:
            text = f"{rupees / size:.1f}".rstrip("0").rstrip(".")
            return f"₹{text}{unit}"
    return f"₹{rupees}"


@dataclass(frozen=True)
class Bar:
    month: str
    x: float
    y: float
    width: float
    height: float
    label: str  # month under the bar
    title: str  # tooltip
    value: str  # amount text
    path: str  # rounded-top rectangle


@dataclass(frozen=True)
class Tick:
    y: float
    label: str


@dataclass(frozen=True)
class BarChart:
    width: int
    height: int
    left: int
    right_edge: int
    baseline: float
    bars: tuple[Bar, ...]
    ticks: tuple[Tick, ...]
    highlight: Bar | None  # the bar that gets a direct value label (the latest month)


def _rounded_top(x: float, y: float, w: float, h: float, r: float = 4) -> str:
    if h <= 0:
        return ""
    r = min(r, h, w / 2)
    return (f"M{x:.1f},{y + h:.1f} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} "
            f"H{x + w - r:.1f} Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f} V{y + h:.1f} Z")


def _month_tick_label(month: str, first: bool) -> str:
    name = month_label(month)  # "December 2026"
    short = name[:3]
    return f"{short} '{month[2:4]}" if first or month.endswith("-01") else short


def bar_chart(months: tuple[str, ...], totals: tuple[int, ...]) -> BarChart:
    """Geometry for one bar per month. Negative totals (net refunds) draw no bar."""
    top_value = max([0, *totals])
    step = nice_step(top_value)
    steps = max(1, -(-top_value // step))
    scale_max = step * steps
    baseline = TOP + PLOT_H
    slot = PLOT_W / max(1, len(months))
    bar_w = slot * (1 - GAP_RATIO)
    bars = []
    for i, (month, total) in enumerate(zip(months, totals)):
        h = PLOT_H * max(total, 0) / scale_max
        x = LEFT + i * slot + (slot - bar_w) / 2
        y = baseline - h
        value = format_inr(total)
        bars.append(Bar(month, x, y, bar_w, h, _month_tick_label(month, i == 0),
                        f"{month_label(month)}: {value}", value, _rounded_top(x, y, bar_w, h)))
    ticks = tuple(Tick(baseline - PLOT_H * k / steps, short_rupees(step * k)) for k in range(steps + 1))
    return BarChart(WIDTH, HEIGHT, LEFT, WIDTH - RIGHT, baseline, tuple(bars), ticks, bars[-1] if bars else None)

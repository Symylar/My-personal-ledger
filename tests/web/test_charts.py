"""SVG bar-chart geometry (pure)."""

import pytest

from ledger.web.charts import PLOT_H, TOP, bar_chart, nice_step, short_rupees

MONTHS = tuple(f"2026-{m:02d}" for m in range(1, 13))


@pytest.mark.parametrize(
    "maximum, step",
    [(0, 100_000), (400, 100), (1_000_000, 250_000), (2_300_000, 1_000_000), (523_000, 200_000), (10**10, 2_500_000_000)],
)
def test_nice_step_covers_the_maximum(maximum, step):
    assert nice_step(maximum) == step
    assert step * 4 >= maximum


@pytest.mark.parametrize(
    "paise, text",
    [(0, "₹0"), (50_000, "₹500"), (500_000, "₹5k"), (250_000, "₹2.5k"), (15_000_000, "₹1.5L"),
     (10_000_000, "₹1L"), (2_000_000_000, "₹2Cr")],
)
def test_short_rupees(paise, text):
    assert short_rupees(paise) == text


def test_bars_scale_to_the_tallest_tick():
    totals = (100_000, 0, 0, 0, 0, 400_000, 0, 0, 0, 0, 0, 200_000)
    c = bar_chart(MONTHS, totals)
    assert len(c.bars) == 12 and c.baseline == TOP + PLOT_H
    top = c.ticks[-1]
    assert c.bars[5].y == pytest.approx(top.y)  # the biggest month reaches the top tick (₹4k)
    assert c.bars[0].height == pytest.approx(PLOT_H / 4)
    assert c.bars[1].height == 0 and c.bars[1].path == ""
    assert [t.label for t in c.ticks] == ["₹0", "₹1k", "₹2k", "₹3k", "₹4k"]
    assert c.highlight is c.bars[-1] and c.highlight.value == "₹2,000.00"


def test_bars_do_not_overlap_and_stay_in_the_plot():
    c = bar_chart(MONTHS, tuple(range(1, 13)))
    for a, b in zip(c.bars, c.bars[1:]):
        assert a.x + a.width < b.x
    assert c.bars[0].x >= c.left and c.bars[-1].x + c.bars[-1].width <= c.right_edge


def test_negative_month_draws_no_bar():
    c = bar_chart(MONTHS[:2], (-500, 1000))
    assert c.bars[0].height == 0 and c.bars[0].value == "-₹5.00"


def test_labels_and_tooltips():
    c = bar_chart(("2025-12", "2026-01", "2026-02"), (100, 200, 300))
    assert [b.label for b in c.bars] == ["Dec '25", "Jan '26", "Feb"]
    assert c.bars[2].title == "February 2026: ₹3.00"


def test_rounded_top_path():
    c = bar_chart(MONTHS[:1], (1000,))
    assert c.bars[0].path.startswith("M") and "Q" in c.bars[0].path
